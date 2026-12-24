"use strict";
// Choosing an album's cover photo. Shared by the upload page and David's
// review page; loaded before app.js / admin.js.

/** The "Make cover" button that sits on one photo. */
function coverButton(onPick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "cover";
  b.onclick = onPick;
  return b;
}

/** Show whether this photo is the cover. */
function markCover(fig, btn, on) {
  fig.classList.toggle("is-cover", on);
  btn.textContent = on ? "\u2605 Cover" : "Make cover";
  btn.setAttribute("aria-pressed", String(on));
}

/** A photo, or its name when this browser can't show it (many can't show
 *  iPhone HEIC photos). */
function photoOrName(src, name) {
  const img = document.createElement("img");
  img.alt = name;
  img.loading = "lazy";
  img.onerror = () => {
    const s = document.createElement("span");
    s.textContent = name;
    img.replaceWith(s);
  };
  img.src = src;
  return img;
}

/** Photos already uploaded, with the cover marked.
 *  base: where the photos are, e.g. "/api/albums/<id>/photos/"
 *  onPick(n) is called with the photo's number, or null for "no new cover",
 *  which is only possible for photos being added to an album. If it fails,
 *  the mark goes back to where it was. */
function coverGrid(base, photos, album, onPick) {
  const grid = document.createElement("div");
  grid.className = "picked";
  let chosen = album.cover || null;
  const tiles = photos.map(({ file }) => {
    const fig = document.createElement("figure");
    const btn = coverButton(async () => {
      const before = chosen;
      if (current() === file && !album.addTo) return;
      chosen = current() === file ? null : file;
      paint();
      try { await onPick(chosen && parseInt(chosen, 10)); }
      catch { chosen = before; paint(); }
    });
    fig.append(photoOrName(base + file, "Photo " + parseInt(file, 10)), btn);
    grid.append(fig);
    return { file, fig, btn };
  });
  function current() { return chosen || (album.addTo || !photos.length ? null : photos[0].file); }
  function paint() { for (const t of tiles) markCover(t.fig, t.btn, t.file === current()); }
  paint();
  return grid;
}
