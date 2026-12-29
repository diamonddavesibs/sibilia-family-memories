#!/usr/bin/env python3
"""Private visitor stats for sibilia.us. Runs on DS-SERVER, every 15 minutes.

1. Copies new lines from the web server's log into access.log, which is kept
   (Docker throws its own log away each time the site is published).
2. Writes index.html, a one-page report on the last 30 days.

Nothing is added to the website and nothing is sent anywhere. Standard library only.
"""
import argparse
import bisect
import gzip
import html
import ipaddress
import os
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
TZ = ZoneInfo("America/New_York")
DAYS = 30
VISIT_GAP = timedelta(minutes=30)
SITE_HOSTS = {"sibilia.us", "www.sibilia.us", "preview.sibilia.us"}

# Docker's timestamp, then nginx's standard "main" format.
LINE = re.compile(
    r'^\S+ (?P<peer>\S+) \S+ .*? \[(?P<time>[^\]]+)\] "(?P<req>[^"]*)" (?P<status>\d{3}) \S+ '
    r'"(?P<ref>[^"]*)" "(?P<ua>[^"]*)" "(?P<xff>[^"]*)"')
BOT = re.compile(
    r"bot|crawl|spider|slurp|uptime|monitor|curl|wget|python|go-http|java/|okhttp|axios|node|ruby|perl|"
    r"headless|phantom|playwright|puppeteer|scan|preview|facebookexternalhit|meta-external|whatsapp|"
    r"fetch|http-?client|libwww|censys|zgrab|lighthouse|archive|feed|claude|gpt|anthropic|check", re.I)
PROBE = re.compile(r"\.(php|env|aspx?|cgi|sql|ya?ml|bak)\b|/wp-|/\.git|/\.aws|/cgi-bin|phpmyadmin", re.I)
PHOTO = re.compile(r"GET /events/[^/ ]+/photos/")
COUNTRIES = {
    "US": "United States", "CA": "Canada", "MX": "Mexico", "GB": "United Kingdom", "IE": "Ireland",
    "IT": "Italy", "FR": "France", "DE": "Germany", "ES": "Spain", "PT": "Portugal", "NL": "Netherlands",
    "BE": "Belgium", "CH": "Switzerland", "AT": "Austria", "SE": "Sweden", "NO": "Norway", "DK": "Denmark",
    "FI": "Finland", "PL": "Poland", "RO": "Romania", "UA": "Ukraine", "RU": "Russia", "TR": "Turkey",
    "GR": "Greece", "IL": "Israel", "IN": "India", "PK": "Pakistan", "CN": "China", "HK": "Hong Kong",
    "TW": "Taiwan", "JP": "Japan", "KR": "South Korea", "SG": "Singapore", "VN": "Vietnam",
    "TH": "Thailand", "PH": "Philippines", "ID": "Indonesia", "MY": "Malaysia", "AU": "Australia",
    "NZ": "New Zealand", "BR": "Brazil", "AR": "Argentina", "CL": "Chile", "CO": "Colombia",
    "PE": "Peru", "ZA": "South Africa", "EG": "Egypt", "NG": "Nigeria", "PR": "Puerto Rico",
    "DO": "Dominican Republic", "CZ": "Czechia", "HU": "Hungary", "BG": "Bulgaria"}


def esc(s):
    return html.escape(str(s), quote=True)


# ---------- collecting ----------

def collect(archive, container):
    """Append log lines newer than the last saved one. Returns a warning, or ''."""
    last = ""
    if archive.exists() and archive.stat().st_size:
        with open(archive, "rb") as f:
            f.seek(max(0, archive.stat().st_size - 65536))
            last = f.read().splitlines()[-1].split(b" ", 1)[0].decode("ascii", "replace")
    cmd = ["docker", "logs", "--timestamps"] + (["--since", last] if last else []) + [container]
    try:
        run = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"could not read the web server's log ({type(e).__name__})"
    if run.returncode:
        return "could not read the web server's log (is the site's container running?)"
    new = []
    for line in run.stdout.decode("utf-8", "replace").split("\n"):
        parts = line.split(" ", 2)
        # Skip the container's own health check, once a minute from 127.0.0.1.
        if len(parts) == 3 and parts[0][:2] == "20" and parts[0] > last and parts[1] != "127.0.0.1":
            new.append(line)
    if new:
        with open(os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")
    return ""


# ---------- reading ----------

def visitor_address(xff):
    """The address Cloudflare saw: the last entry (earlier ones can be made up by the visitor)."""
    try:
        ip = ipaddress.ip_address(xff.split(",")[-1].strip())
    except ValueError:
        return None
    # One home or phone moves around inside its IPv6 /64, so count the /64 as one.
    if ip.version == 6:
        return ipaddress.ip_address(int(ip) >> 64 << 64)
    return ip


def load_geo(path):
    geo = {4: ([], []), 6: ([], [])}
    if path.exists():
        with gzip.open(path, "rt") as f:
            for line in f:
                ver, start, cc = line.rstrip("\n").split(",")
                geo[int(ver)][0].append(int(start, 16))
                geo[int(ver)][1].append(cc)
    return geo


def country(ip, geo):
    starts, codes = geo[ip.version]
    i = bisect.bisect_right(starts, int(ip) >> (64 if ip.version == 6 else 0)) - 1
    cc = codes[i] if i >= 0 else ""
    return COUNTRIES.get(cc, cc) or "Unknown"


def device(ua):
    if re.search(r"ipad|tablet|kindle|silk|android(?!.*mobile)", ua, re.I):
        return "Tablet"
    if re.search(r"iphone|ipod|android|mobile", ua, re.I):
        return "Phone"
    return "Computer"


def on_site(ref):
    try:
        return (urlsplit(ref).hostname or "").lower() in SITE_HOSTS
    except ValueError:
        return False


def source(ref):
    """Where a visit came from: 'Direct' when the browser didn't say."""
    try:
        host = (urlsplit(ref).hostname or "").lower()
    except ValueError:
        host = ""
    if not host or host in SITE_HOSTS:
        return "Direct"
    for word, name in (("google", "Google"), ("bing", "Bing"), ("facebook", "Facebook"), ("yahoo", "Yahoo"),
                       ("duckduckgo", "DuckDuckGo"), ("instagram", "Instagram"),
                       ("sibilia-uploads", "Family upload page")):
        if word in host:
            return name
    return host.removeprefix("www.")


def page_path(req):
    """'/events/x/' for a page request, None for photos, styles and so on."""
    parts = req.split(" ")
    if len(parts) != 3 or parts[0] != "GET":
        return None
    path = unquote(parts[1].split("?", 1)[0])
    if path.endswith("/index.html"):
        path = path[:-len("index.html")]
    return path if path.endswith("/") or path.endswith(".html") else None


def read_views(archive):
    """Page views by likely people, oldest first; robot page loads; first log time; views with no click.

    Many robots pretend to be a phone or a browser, load a page or two and leave. A real browser
    names the page it came from when someone clicks, so a visitor only counts once they have
    clicked through to another page of the site, or opened a photo in an album."""
    rows, probers, clicked, bots = [], set(), set(), 0
    if not archive.exists():
        return [], 0, None, []
    first = None
    with open(archive, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE.match(line)
            if not m:
                continue
            when = datetime.strptime(m["time"], "%d/%b/%Y:%H:%M:%S %z").astimezone(TZ)
            first = first or when
            ip = visitor_address(m["xff"])
            if ip is None:
                continue  # did not come through Cloudflare: something on the server itself
            if PROBE.search(m["req"]):
                probers.add(ip)
            path = page_path(m["req"])
            # Some robots claim to come from the very page they are loading; a click leads elsewhere.
            if (path or PHOTO.match(m["req"])) and on_site(m["ref"]) and page_path(f'GET {urlsplit(m["ref"]).path or "/"} -') != path:
                clicked.add((ip, m["ua"]))
            if path is None or m["status"] not in ("200", "304"):
                continue
            rows.append((when, ip, m["ua"], m["ref"], path))
    views = []
    for r in rows:
        if r[1] in probers or not r[2].startswith("Mozilla/") or BOT.search(r[2]):
            bots += 1
        else:
            views.append(r)
    views.sort(key=lambda r: r[0])
    no_click = [r for r in views if (r[1], r[2]) not in clicked]
    return [r for r in views if (r[1], r[2]) in clicked], bots, first, no_click


def group_visits(views):
    """A visit is one visitor's page views with no gap over 30 minutes."""
    visits, latest = [], {}
    for when, ip, ua, ref, path in views:
        key = (ip, ua)
        v = latest.get(key)
        if v is None or when - v["end"] > VISIT_GAP:
            v = latest[key] = {"start": when, "ip": ip, "ua": ua, "from": source(ref), "pages": []}
            visits.append(v)
        v["end"] = when
        if not v["pages"] or v["pages"][-1] != path:
            v["pages"].append(path)
    return visits


def page_names(site):
    names = {}

    def name(path):
        if path not in names:
            if path == "/":
                names[path] = "Welcome page"
            elif path == "/home.html":
                names[path] = "Main page"
            else:
                names[path] = path
                f = site / path.lstrip("/")
                f = f / "index.html" if path.endswith("/") else f
                try:
                    if f.resolve().is_relative_to(site.resolve()):
                        t = re.search(r"<title>([^<]*)", f.read_text(encoding="utf-8", errors="replace"))
                        if t and t[1].strip():
                            names[path] = re.split(r"\s+\u00b7\s+Sibilia", html.unescape(t[1]))[0].strip()
                except (OSError, ValueError):
                    pass
        return names[path]
    return name


# ---------- writing ----------

def clock(t):
    return t.strftime("%I:%M %p").lstrip("0")


def day_label(d):
    return f"{d:%b} {d.day}"


def bars(title, note, head, counts, limit=12):
    """A ranked list with bars. The numbers are printed, so it doubles as its own table."""
    if not counts:
        return f'<section class="card"><h2>{esc(title)}</h2><p class="note">Nothing yet.</p></section>'
    top = max(counts.values())
    rows = "".join(
        f'<tr><th scope="row">{esc(k)}</th><td class="bar"><i style="width:{n / top * 100:.1f}%"></i></td><td class="n">{n:,}</td></tr>'
        for k, n in counts.most_common(limit))
    more = f'<p class="note">and {len(counts) - limit} more</p>' if len(counts) > limit else ""
    return (f'<section class="card"><h2>{esc(title)}</h2><p class="note">{esc(note)}</p>'
            f'<table class="bars"><thead class="sr"><tr><th>{esc(title)}</th><th></th><th>{esc(head)}</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>{more}</section>')


def day_chart(days, visitors, views):
    """Visitors per day, one column each."""
    top = max([visitors[d] for d in days] + [1])
    step = next(s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 5000, 10**6) if top <= s * 4)
    ceil = -(-top // step) * step
    grid = "".join(f'<div class="grid" style="bottom:{t / ceil * 100:.2f}%"><span>{t:,}</span></div>'
                   for t in range(0, ceil + 1, step))
    cols = "".join(
        f'<div class="col" tabindex="0" data-d="{d:%a}, {day_label(d)}" data-n="{visitors[d]}" data-v="{views[d]}" '
        f'aria-label="{day_label(d)}: {visitors[d]} visitors, {views[d]} pages">'
        f'<i style="height:{visitors[d] / ceil * 100:.2f}%"></i></div>' for d in days)
    n = len(days)
    every = max(1, -(-n // 6))
    ticks = "".join(f'<span>{day_label(d) if (n - 1 - i) % every == 0 else ""}</span>' for i, d in enumerate(days))
    table = "".join(f'<tr><th scope="row">{d:%a}, {day_label(d)}</th><td class="n">{visitors[d]:,}</td><td class="n">{views[d]:,}</td></tr>'
                    for d in reversed(days))
    return (f'<section class="card wide"><h2>Visitors each day</h2><p class="note">Point at a day for its numbers.</p>'
            f'<div class="chart"><div class="plot">{grid}<div class="cols">{cols}</div></div><div class="ticks">{ticks}</div></div>'
            f'<details><summary>Show as a table</summary><table class="plain"><thead><tr><th>Day</th><th class="n">Visitors</th>'
            f'<th class="n">Pages</th></tr></thead><tbody>{table}</tbody></table></details></section>')


def recent(visits, name, geo, limit=25):
    if not visits:
        return ""
    rows = ""
    for v in reversed(visits[-limit:]):
        pages = [name(p) for p in v["pages"]]
        shown = ", ".join(pages[:4]) + (f" and {len(pages) - 4} more" if len(pages) > 4 else "")
        rows += (f'<tr><td class="when">{day_label(v["start"])}, {clock(v["start"])}</td>'
                 f'<td>{esc(country(v["ip"], geo))}<small>{v["ip"]}</small></td>'
                 f'<td>{device(v["ua"])}</td><td>{esc(v["from"])}</td><td>{esc(shown)}</td></tr>')
    return ('<section class="card wide"><h2>Latest visits</h2><p class="note">Newest first. The address is the visitor\'s '
            'internet connection, so you can spot repeat visits, including your own.</p><div class="scroll"><table class="plain">'
            '<thead><tr><th>When</th><th>Country</th><th>Device</th><th>Came from</th><th>Pages</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div></section>')


CSS = """
:root{--paper:#faf6ef;--card:#fff;--ink:#2b2420;--muted:#74675c;--accent:#9b2c2c;--line:#e7dccd}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 20px 48px}h1{font:600 32px/1.15 Georgia,serif;margin:0}
h2{font-size:17px;margin:0}.note{color:var(--muted);font-size:14px;margin:2px 0 14px}.sub{color:var(--muted);margin:6px 0 24px}
.warn{background:#fff4d6;border:1px solid #e2c36b;border-radius:8px;padding:10px 14px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:16px}
.tile,.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;min-width:0}
.tile span{color:var(--muted);font-size:14px}.tile b{display:block;font-size:32px;font-weight:600;line-height:1.25}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}.stack{display:grid;gap:16px;min-width:0}.wide{grid-column:1/-1}
table{border-collapse:collapse;width:100%}th{font-weight:400;text-align:left}.n{text-align:right;font-variant-numeric:tabular-nums}
.bars th{padding:5px 12px 5px 0;width:46%;overflow-wrap:anywhere}.bars .n{width:3.5em;font-weight:600}
.bar i{display:block;height:14px;min-width:3px;background:var(--accent);border-radius:0 4px 4px 0}
.plain{font-size:15px}.plain td,.plain th{padding:8px 14px 8px 0;border-top:1px solid var(--line);vertical-align:top}
.plain thead th{color:var(--muted);font-size:13px;border:0}.plain .n{padding-right:0}.when{white-space:nowrap}
.plain small{display:block;color:var(--muted);font-size:12px;white-space:nowrap}.scroll{overflow-x:auto}.scroll table{min-width:760px}
.chart{padding:8px 0 0 34px}.plot{position:relative;height:190px}.grid{position:absolute;left:0;right:0;border-top:1px solid var(--line)}
.grid span{position:absolute;right:100%;top:-10px;margin-right:8px;font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
.cols{position:absolute;inset:0;display:flex}.col{flex:1;display:flex;align-items:flex-end;justify-content:center;padding:0 1px;outline:0}
.col i{display:block;width:100%;max-width:24px;background:var(--accent);border-radius:4px 4px 0 0}
.col:hover,.col:focus-visible{background:rgba(155,44,44,.08)}
.ticks{display:flex;font-size:12px;color:var(--muted);height:22px;padding-top:4px}.ticks span{flex:1;display:flex;justify-content:center;white-space:nowrap;min-width:0}
details{margin-top:12px;font-size:14px}summary{cursor:pointer;color:var(--accent)}
#tip{position:fixed;pointer-events:none;background:var(--ink);color:#fff;border-radius:6px;padding:7px 11px;font-size:13px;line-height:1.4}
#tip b{font-size:15px;display:block}.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
footer{color:var(--muted);font-size:13px;margin-top:24px}
@media(max-width:760px){.tiles{grid-template-columns:1fr 1fr}.cards{grid-template-columns:minmax(0,1fr)}}
"""
JS = """
const tip=document.getElementById('tip');
const show=c=>{const r=c.getBoundingClientRect(),b=document.createElement('b'),n=+c.dataset.n,v=+c.dataset.v;
b.textContent=n+(n===1?' visitor':' visitors');tip.replaceChildren(b,v+(v===1?' page, ':' pages, ')+c.dataset.d);tip.hidden=false;
tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-8,r.left+r.width/2-tip.offsetWidth/2))+'px';
tip.style.top=Math.max(8,r.top-tip.offsetHeight-6)+'px'};
document.querySelectorAll('.col').forEach(c=>{c.onpointerenter=c.onfocus=()=>show(c);c.onpointerleave=c.onblur=()=>tip.hidden=true});
"""


def plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def report(archive, site, geo, now, warning):
    views, bots, first, no_click = read_views(archive)
    visits = group_visits(views)
    name = page_names(site)
    today = now.date()
    start = today - timedelta(days=DAYS - 1)
    if first:
        start = max(start, min(first.date(), today))
    days = [start + timedelta(days=i) for i in range((today - start).days + 1)]
    recent_views = [v for v in views if v[0].date() >= start]
    recent_visits = [v for v in visits if v["start"].date() >= start]

    per_day, seen = Counter(), defaultdict(set)
    for v in recent_views:
        per_day[v[0].date()] += 1
        seen[v[0].date()].add((v[1], v[2]))
    visitors = Counter({d: len(s) for d, s in seen.items()})
    people = {(v[1], v[2]) for v in recent_views}
    places = Counter(country(ip, geo) for ip, _ in people)
    devices = Counter(device(ua) for _, ua in people)

    skipped = len({(v[1], v[2]) for v in no_click if v[0].date() >= start})
    tiles = "".join(f'<div class="tile"><span>{a}</span><b>{n:,}</b></div>' for a, n in (
        ("Visitors today", visitors[today]), ("Visitors", len(people)),
        ("Visits", len(recent_visits)), ("Pages opened", len(recent_views))))
    since = f"{day_label(start)} to {day_label(today)}"
    warn = f'<p class="warn">Heads up: {esc(warning)}. These numbers may be behind.</p>' if warning else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>sibilia.us visitors</title><style>{CSS}</style></head><body><main>
<h1>sibilia.us visitors</h1>
<p class="sub">{since}. Updated {day_label(now)} at {clock(now)} Eastern.
Not counted: {plural(skipped, "visitor")} who loaded a page but never clicked anything, most of them probably robots.</p>{warn}
<div class="tiles">{tiles}</div>
<div class="cards">{day_chart(days, visitors, per_day)}
<div class="stack">{bars("Most viewed pages", "Times each page was opened", "Views", Counter(name(v[4]) for v in recent_views))}
{bars("How they got here", "Visits. Direct means typed in, bookmarked, or tapped in a text or email", "Visits", Counter(v["from"] for v in recent_visits), 8)}</div>
<div class="stack">{bars("Where visitors are", "Visitors by country, estimated", "Visitors", places, 8)}
{bars("What they use", "Visitors by device", "Visitors", devices)}</div>
{recent(recent_visits, name, geo)}</div>
<footer>A visitor is one browser on one internet connection, so the same person on a phone and a computer counts twice.
Search engines, monitors and other robots are left out ({plural(bots, "page load")} since counting began{f" on {day_label(first)}" if first else ""}).
Photos opened inside an album aren't counted. Country data: NRO, CC BY 4.0.</footer>
</main><div id="tip" hidden></div><script>{JS}</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("/var/lib/sibilia-stats"))
    ap.add_argument("--site", type=Path, default=Path("/srv/sibilia/dist"))
    ap.add_argument("--container", default="sibilia-web")
    ap.add_argument("--no-collect", action="store_true", help="only rebuild the page from access.log")
    args = ap.parse_args()
    archive = args.data / "access.log"
    warning = "" if args.no_collect else collect(archive, args.container)
    page = report(archive, args.site, load_geo(HERE / "geo.csv.gz"), datetime.now(TZ), warning)
    tmp = args.data / "index.html.new"
    tmp.write_text(page, encoding="utf-8")
    os.chmod(tmp, 0o640)
    if os.geteuid() == 0:
        os.chown(tmp, 0, args.data.stat().st_gid)  # readable by the folder's group: David only
    os.replace(tmp, args.data / "index.html")
    print(warning or "Visitor stats updated.")


if __name__ == "__main__":
    main()
