#!/usr/bin/env python3
"""Build the Sibilia Family Memories site.

Reads events.json, takes photos from the old site folder (never changed),
writes web-sized copies and the HTML pages into the output folder.

    python build.py --source "M:/Sibilia.us/sibilia.us" --out dist

Needs Python 3 and Pillow (pip install pillow).
"""
import argparse
import hashlib
import html
import json
import re
import shutil
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
COVER_SIZE = (800, 600)
HERO_SIZE = 640
PHOTO_SIZE = 1600
THUMB_SIZE = (400, 300)
PHOTO_EXT = (".jpg", ".jpeg", ".png")
# Old page titles that are not real captions.
GENERIC_TITLE = re.compile(
    r"^(new page|untitled|page title|this is the page|\d+[-_ ]?\d*|"
    r"(4th|fourth) of july.*|bobby & jenny.*|rose's 40th.*|helen|"
    r"thanksgiving.*|halloween.*|.*picnic.*|baltimore.*|uncle eddie|helen pix\d*)$",
    re.I,
)


OUT = Path("dist")  # set in main()


def v(rel):
    """A ?v= tag from the file's contents, so browsers fetch a photo again when it changes."""
    f = OUT / rel
    if not f.exists():
        return ""
    return "?v=" + hashlib.md5(f.read_bytes()).hexdigest()[:8]


def esc(s):
    return html.escape(str(s), quote=True)


def natural_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


MANIFEST = {}  # output file -> the source photo it was made from


def save_jpeg(src, dest, size, crop=False):
    dest.parent.mkdir(parents=True, exist_ok=True)
    key = dest.as_posix()
    if (MANIFEST.get(key) == str(src) and dest.exists()
            and dest.stat().st_mtime >= src.stat().st_mtime):
        return
    MANIFEST[key] = str(src)
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if crop:
            im = ImageOps.fit(im, size, Image.LANCZOS)
        else:
            im.thumbnail((size, size), Image.LANCZOS)
        im.save(dest, "JPEG", quality=82, optimize=True, progressive=True)


def find_photos(folder, min_size):
    """Full-size photos directly in the folder, in natural order."""
    photos = []
    for f in sorted(folder.iterdir(), key=lambda p: natural_key(p.name)):
        if not f.is_file() or f.suffix.lower() not in PHOTO_EXT:
            continue
        try:
            with Image.open(f) as im:
                if max(im.size) < min_size or min(im.size) < min_size * 0.5:
                    continue
        except Exception:
            continue
        photos.append(f)
    return photos


def find_captions(folder):
    """Captions from the old one-photo-per-page HTML files: {image name: title}."""
    captions = {}
    for page in folder.glob("*.htm*"):
        text = page.read_text(encoding="latin-1", errors="ignore")
        imgs = re.findall(r'<img[^>]+src="([^"]+)"', text, re.I)
        title = re.search(r"<title>([^<]*)", text, re.I)
        if len(imgs) != 1 or not title:
            continue
        cap = html.unescape(title.group(1)).replace("\xa0", " ").strip()
        cap = re.sub(r"\s+", " ", cap)
        cap = re.sub(r",(?=\S)", ", ", cap)
        if cap and not GENERIC_TITLE.match(cap):
            captions[Path(imgs[0]).name.lower()] = cap
    return captions


def event_label(ev):
    return f"{ev['title']} {ev['year']}" if ev.get("year") else ev["title"]


def card(ev, base=""):
    year = f'<span class="card-year">{esc(ev["year"])}</span>' if ev.get("year") else ""
    by = f" &middot; shared by {esc(ev['by'])}" if ev.get("by") else ""
    return f"""
      <a class="card" href="{base}events/{esc(ev['id'])}/">
        <div class="card-photo"><img src="{base}covers/{esc(ev['id'])}.jpg{v(f"covers/{ev['id']}.jpg")}" alt="{esc(event_label(ev))}" loading="lazy" width="800" height="600"></div>
        <div class="card-body">
          {year}
          <h3>{esc(ev['title'])}</h3>
          <p>{esc(ev['photos'])} photos{by}</p>
        </div>
      </a>"""


def sort_key(ev):
    return (ev.get("year") is None, ev.get("year") or 0, ev["title"])


def home_page(data):
    """The landing page's file name: home.html when there is a welcome page in front."""
    return "home.html" if data["site"].get("splash") else ""


def build_welcome(data, src, out):
    """Front door: the original Sibilia Family Album artwork, linking to the landing page."""
    site = data["site"]
    art = src / site["splash"]
    name = "welcome" + art.suffix.lower()
    (out / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(art, out / "assets" / name)
    with Image.open(art) as im:
        w, h = im.size
    page = (ROOT / "templates" / "welcome.html").read_text(encoding="utf-8")
    page = page.replace("{{css_v}}", v("assets/style.css"))
    page = (page.replace("{{title}}", esc(site["title"]))
                .replace("{{tagline}}", esc(site["tagline"]))
                .replace("{{splash}}", name)
                .replace("{{splash_w}}", str(w))
                .replace("{{splash_h}}", str(h))
                .replace("{{since}}", esc(site.get("since", ""))))
    (out / "index.html").write_text(page, encoding="utf-8")


def upload_link(site):
    """Footer link to the family upload page, once site.uploadUrl is set in events.json."""
    url = site.get("uploadUrl", "")
    if not url.startswith("https://"):
        return ""
    return f'<p><a href="{esc(url)}">Family members: share your photos</a></p>'


def upload_banner(site):
    """Banner across the top of the landing page inviting family to make an album."""
    url = site.get("uploadUrl", "")
    if not url.startswith("https://"):
        return ""
    return (f'<a class="upload-banner" href="{esc(url)}">'
            '<span>Have photos from a family gathering?</span> '
            '<strong>Click here to upload and make your own album &rarr;</strong></a>')


def build_index(data, out):
    site = data["site"]
    hero = "".join(
        f'<img class="polaroid p{i}" src="hero/{i}.jpg{v(f"hero/{i}.jpg")}" alt="" width="{HERO_SIZE}">'
        for i in range(len(data["hero"]))
    )
    nav = "".join(
        f'<a href="{esc(c["page"]) + "/" if c.get("page") else "#" + esc(c["id"])}">{esc(c["title"].replace("The Sibilia 21st Century ", ""))}</a>'
        for c in data["categories"]
        if any(e["category"] == c["id"] for e in data["events"])
    )
    sections = []
    for cat in data["categories"]:
        evs = sorted((e for e in data["events"] if e["category"] == cat["id"]), key=sort_key)
        if not evs:
            continue
        if cat.get("page"):
            build_category(cat, evs, data, out)
            continue
        sections.append(f"""
    <section class="category" id="{esc(cat['id'])}">
      <h2>{esc(cat['title'])}</h2>
      <div class="grid">{''.join(card(e) for e in evs)}
      </div>
    </section>""")
    total = sum(e["photos"] for e in data["events"])
    page = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    page = page.replace("{{css_v}}", v("assets/style.css"))
    page = (page.replace("{{title}}", esc(site["title"]))
                .replace("{{tagline}}", esc(site["tagline"]))
                .replace("{{hero}}", hero)
                .replace("{{nav}}", nav)
                .replace("{{sections}}", "".join(sections))
                .replace("{{upload_link}}", upload_link(site))
                .replace("{{upload_banner}}", upload_banner(site))
                .replace("{{events_count}}", str(len(data["events"])))
                .replace("{{photos_count}}", f"{total:,}"))
    (out / (home_page(data) or "index.html")).write_text(page, encoding="utf-8")


def build_category(cat, evs, data, out):
    """A category with a "page" gets its own page, opened from the menu, not a landing page section."""
    albums, photos = len(evs), sum(e["photos"] for e in evs)
    page = (ROOT / "templates" / "category.html").read_text(encoding="utf-8")
    page = (page.replace("{{css_v}}", v("assets/style.css"))
                .replace("{{site_title}}", esc(data["site"]["title"]))
                .replace("{{title}}", esc(cat["title"]))
                .replace("{{count}}", f"{albums} album{'s' if albums != 1 else ''} &middot; {photos:,} photos")
                .replace("{{home}}", home_page(data))
                .replace("{{cards}}", "".join(card(e, "../") for e in evs)))
    dest = out / cat["page"]
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "index.html").write_text(page, encoding="utf-8")


def build_event(ev, src, out, data):
    folder = src / ev["folder"]
    if not folder.is_dir():
        print(f"missing folder for {ev['id']}: {folder}")
        return
    photos = find_photos(folder, ev.get("minSize", 400))
    captions = find_captions(folder)
    dest = out / "events" / ev["id"]
    items = []
    for i, f in enumerate(photos, 1):
        name = f"{i:03d}.jpg"
        save_jpeg(f, dest / "photos" / name, PHOTO_SIZE)
        save_jpeg(f, dest / "thumbs" / name, THUMB_SIZE, crop=True)
        cap = captions.get(f.name.lower(), "")
        items.append((name, cap))
    ev["photos"] = len(items)

    tiles = "".join(
        f'''
      <a class="tile" href="photos/{n}{v(f"events/{ev['id']}/photos/{n}")}" data-caption="{esc(c)}"><img src="thumbs/{n}{v(f"events/{ev['id']}/thumbs/{n}")}" alt="{esc(c or event_label(ev))}" loading="lazy" width="400" height="300"></a>'''
        for n, c in items
    )
    year = f'<p class="event-year">{esc(ev["year"])}</p>' if ev.get("year") else ""
    cat = next((c for c in data["categories"] if c["id"] == ev["category"]), {})
    if cat.get("page"):
        back, back_label = f'{cat["page"]}/', cat["title"]
    else:
        back, back_label = home_page(data), "All memories"
    page = (ROOT / "templates" / "event.html").read_text(encoding="utf-8")
    page = page.replace("{{css_v}}", v("assets/style.css")).replace("{{js_v}}", v("assets/gallery.js"))
    page = (page.replace("{{site_title}}", esc(data["site"]["title"]))
                .replace("{{title}}", esc(ev["title"]))
                .replace("{{label}}", esc(event_label(ev)))
                .replace("{{year}}", year)
                .replace("{{count}}", str(len(items)))
                .replace("{{back}}", esc(back))
                .replace("{{back_label}}", esc(back_label))
                .replace("{{home}}", home_page(data))
                .replace("{{tiles}}", tiles))
    (dest / "index.html").write_text(page, encoding="utf-8")


def add_family_uploads(data, uploads):
    """Albums family members shared through the upload page (see import_uploads.py).
    They live in their own folder, outside git, with their own events.json."""
    listing = uploads / "events.json"
    if not listing.exists():
        return
    extra = json.loads(listing.read_text(encoding="utf-8"))
    for ev in extra:
        ev["folder"] = str((uploads / ev["folder"]).resolve())
    data["events"] += extra
    if any(e["category"] == "family" for e in extra) and not any(c["id"] == "family" for c in data["categories"]):
        data["categories"].append({"id": "family", "title": "Shared by the Family"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="the old sibilia.us folder")
    ap.add_argument("--out", default="dist")
    ap.add_argument("--uploads", help="folder of family uploads (default: family-uploads next to --source)")
    args = ap.parse_args()
    global OUT
    src, out = Path(args.source), Path(args.out)
    OUT = out
    data = json.loads((ROOT / "events.json").read_text(encoding="utf-8"))
    add_family_uploads(data, Path(args.uploads) if args.uploads else src.resolve().parent / "family-uploads")

    out.mkdir(parents=True, exist_ok=True)
    # Kept next to the output folder, not inside it, so it never gets uploaded.
    manifest_file = out.resolve().parent / f".{out.resolve().name}-manifest.json"
    if manifest_file.exists():
        MANIFEST.update(json.loads(manifest_file.read_text(encoding="utf-8")))
    shutil.copytree(ROOT / "assets", out / "assets", dirs_exist_ok=True)

    for i, rel in enumerate(data["hero"]):
        save_jpeg(src / rel, out / "hero" / f"{i}.jpg", HERO_SIZE)
    for ev in data["events"]:
        cover = src / ev["folder"] / ev["cover"]
        if cover.exists():
            save_jpeg(cover, out / "covers" / f"{ev['id']}.jpg", COVER_SIZE, crop=True)
        else:
            print(f"missing cover for {ev['id']}: {cover}")
    # Remove pages for events that were taken out of events.json.
    keep = {ev["id"] for ev in data["events"]}
    events_dir = out / "events"
    if events_dir.is_dir():
        for old in events_dir.iterdir():
            if old.is_dir() and old.name not in keep:
                try:
                    shutil.rmtree(old)
                    print(f"removed old event {old.name}")
                except OSError:
                    print(f"could not remove old event folder {old} (it is no longer linked; delete it by hand)")
    for ev in data["events"]:
        build_event(ev, src, out, data)
    build_index(data, out)
    if data["site"].get("splash"):
        build_welcome(data, src, out)
    manifest_file.write_text(json.dumps(MANIFEST, indent=0), encoding="utf-8")
    print(f"Built {len(data['events'])} events into {out}")


if __name__ == "__main__":
    main()
