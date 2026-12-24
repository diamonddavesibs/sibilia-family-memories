import { test } from "node:test";
import assert from "node:assert/strict";
import { handleApi, sniffImage } from "../lib/api.js";
import { FakeR2 } from "./fake-r2.js";

const ORIGIN = "https://sibilia-uploads.pages.dev";
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4]);
const HEIC = new Uint8Array([0, 0, 0, 24, ...new TextEncoder().encode("ftypheic"), 0, 0]);
const EXE = new Uint8Array([0x4d, 0x5a, 0x90, 0, 3, 0, 0, 0]);

function req(method, path, body, headers = {}) {
  const init = { method, headers: { origin: ORIGIN, ...headers } };
  if (body instanceof Uint8Array) {
    init.body = body;
    init.headers["content-length"] = String(body.length);
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers["content-type"] = "application/json";
    init.headers["content-length"] = String(init.body.length);
  }
  return new Request(ORIGIN + "/api/" + path, init);
}

const david = { email: "owner@example.com", admin: true };
const rose = { email: "rose@example.com", admin: false };
const stranger = { email: "x@example.com", admin: false };

async function call(env, user, ...a) {
  const res = await handleApi(req(...a), env, user);
  return { status: res.status, body: await res.json() };
}

test("sniffs photos by their bytes", () => {
  assert.equal(sniffImage(JPEG).ext, "jpg");
  assert.equal(sniffImage(HEIC).ext, "heic");
  assert.equal(sniffImage(EXE), null);
  assert.equal(sniffImage(new TextEncoder().encode("<html><script>")), null);
});

test("full flow: request, approve, upload, review", async () => {
  const env = { UPLOADS: new FakeR2() };

  let r = await call(env, rose, "GET", "me");
  assert.equal(r.body.member, false);
  r = await call(env, rose, "POST", "albums", { label: "x" });
  assert.equal(r.status, 403, "non-members cannot upload");

  r = await call(env, rose, "POST", "request", { name: "Rose <b>S</b>", relation: "cousin" });
  assert.equal(r.status, 200);
  r = await call(env, rose, "GET", "me");
  assert.equal(r.body.requested, true);

  r = await call(env, rose, "GET", "admin/overview");
  assert.equal(r.status, 403, "family cannot reach admin");
  r = await call(env, david, "GET", "admin/overview");
  assert.equal(r.body.requests.length, 1);
  assert.equal(r.body.requests[0].name, "Rose  b S /b".replace(/\s+/g, " "), "angle brackets stripped");
  r = await call(env, david, "POST", "admin/requests", { action: "approve", email: "rose@example.com", name: "Rose" });
  assert.equal(r.status, 200);

  r = await call(env, rose, "POST", "albums", { label: "Rose's 80th", year: "2025", description: "Fun day" });
  assert.equal(r.status, 201);
  const id = r.body.album.id;

  r = await call(env, rose, "PUT", `albums/${id}/photos/1?name=a.jpg`, JPEG);
  assert.equal(r.status, 200);
  r = await call(env, rose, "PUT", `albums/${id}/photos/2?name=evil.jpg`, EXE);
  assert.equal(r.status, 415, "a program renamed .jpg is refused");
  r = await call(env, rose, "PUT", `albums/${id}/photos/2?name=b.heic`, HEIC);
  assert.equal(r.status, 200);

  r = await call(env, stranger, "PUT", `albums/${id}/photos/3`, JPEG);
  assert.equal(r.status, 403, "strangers cannot add to albums");

  r = await call(env, rose, "POST", `albums/${id}/submit`, {});
  assert.equal(r.body.album.status, "pending");
  assert.equal(r.body.album.photoCount, 2);
  r = await call(env, rose, "PUT", `albums/${id}/photos/3`, JPEG);
  assert.equal(r.status, 409, "no changes after sending");

  const stored = env.UPLOADS.store.get(`albums/${id}/photos/001.jpg`);
  assert.equal(stored.opts.httpMetadata.contentType, "application/octet-stream");

  const prev = await handleApi(req("GET", `admin/albums/${id}/photos/001.jpg`), env, david);
  assert.equal(prev.headers.get("content-type"), "image/jpeg");
  assert.match(prev.headers.get("content-security-policy"), /sandbox/);

  r = await call(env, david, "POST", `admin/albums/${id}/review`, { action: "approve", label: "Rose's 80th Birthday", year: 2025 });
  assert.equal(r.body.album.status, "approved");
  assert.equal(r.body.album.label, "Rose's 80th Birthday");

  r = await call(env, rose, "GET", "albums");
  assert.equal(r.body.albums[0].status, "approved");
});

test("refuses requests from other websites", async () => {
  const env = { UPLOADS: new FakeR2() };
  const res = await handleApi(req("POST", "request", { name: "a" }, { origin: "https://evil.example" }), env, rose);
  assert.equal(res.status, 403);
});

test("denied people cannot ask again", async () => {
  const env = { UPLOADS: new FakeR2() };
  await call(env, stranger, "POST", "request", { name: "Spam" });
  await call(env, david, "POST", "admin/requests", { action: "deny", email: stranger.email });
  const r = await call(env, stranger, "POST", "request", { name: "Spam" });
  assert.equal(r.status, 403);
});

test("caps open albums per person", async () => {
  const env = { UPLOADS: new FakeR2() };
  await call(env, david, "POST", "admin/requests", { action: "approve", email: rose.email, name: "Rose" });
  for (let i = 0; i < 5; i++) assert.equal((await call(env, rose, "POST", "albums", { label: "A" + i })).status, 201);
  assert.equal((await call(env, rose, "POST", "albums", { label: "too many" })).status, 429);
});

test("adding photos to your own album", async () => {
  const env = { UPLOADS: new FakeR2() };
  await call(env, david, "POST", "admin/requests", { action: "approve", email: rose.email, name: "Rose" });
  await call(env, david, "POST", "admin/requests", { action: "approve", email: stranger.email, name: "X" });
  const { body: { album } } = await call(env, rose, "POST", "albums", { label: "Picnic", year: 2024 });
  let r = await call(env, rose, "POST", "albums", { addTo: album.id });
  assert.equal(r.status, 409, "not before the album is sent");
  await call(env, rose, "PUT", `albums/${album.id}/photos/1`, JPEG);
  await call(env, rose, "POST", `albums/${album.id}/submit`, {});
  r = await call(env, stranger, "POST", "albums", { addTo: album.id });
  assert.equal(r.status, 404, "only the owner can add");
  r = await call(env, rose, "POST", "albums", { addTo: album.id, label: "ignored" });
  assert.equal(r.status, 201);
  assert.equal(r.body.album.addTo, album.id);
  assert.equal(r.body.album.label, "Picnic");
  assert.equal(r.body.album.year, 2024);
  const extra = r.body.album.id;
  r = await call(env, rose, "POST", "albums", { addTo: extra });
  assert.equal(r.status, 404, "no add-ons of add-ons");
  await call(env, rose, "PUT", `albums/${extra}/photos/1`, JPEG);
  r = await call(env, rose, "POST", `albums/${extra}/submit`, {});
  assert.equal(r.body.album.status, "pending");
});

test("emails David about new requests and albums", async (t) => {
  const sent = [];
  t.mock.method(globalThis, "fetch", async (url, init) => {
    sent.push({ url, auth: init.headers.authorization, ...JSON.parse(init.body) });
    return new Response("{}");
  });
  const env = {
    UPLOADS: new FakeR2(), ADMIN_EMAILS: "owner@example.com",
    RESEND_API_KEY: "k", NOTIFY_FROM: "Photos <a@example.com>",
  };
  const go = async (user, ...a) => {
    const jobs = [];
    const res = await handleApi(req(...a), env, user, (p) => jobs.push(p));
    await Promise.all(jobs);
    return res.json();
  };
  await go(rose, "POST", "request", { name: "Rose", relation: "cousin" });
  await go(rose, "POST", "request", { name: "Rose" });
  assert.equal(sent.length, 1, "asking twice sends one alert");
  assert.equal(sent[0].url, "https://api.resend.com/emails");
  assert.equal(sent[0].auth, "Bearer k");
  assert.deepEqual(sent[0].to, ["owner@example.com"]);
  assert.match(sent[0].text, /rose@example\.com[\s\S]*cousin[\s\S]*\/admin\.html/);

  await go(david, "POST", "admin/requests", { action: "approve", email: rose.email, name: "Rose" });
  const { album } = await go(rose, "POST", "albums", { label: "Picnic" });
  await go(rose, "PUT", `albums/${album.id}/photos/1`, JPEG);
  assert.equal(sent.length, 1, "no alert until the album is sent");
  await go(rose, "POST", `albums/${album.id}/submit`, {});
  assert.equal(sent[1].subject, 'Rose sent a new album, "Picnic" (1 photo)');
});

test("a failed or unset email alert never blocks the request", async (t) => {
  t.mock.method(console, "error", () => {});
  t.mock.method(console, "warn", () => {});
  const f = t.mock.method(globalThis, "fetch", async () => { throw new Error("down"); });
  for (const extra of [{}, { RESEND_API_KEY: "k", NOTIFY_FROM: "a@example.com" }]) {
    const env = { UPLOADS: new FakeR2(), ADMIN_EMAILS: "owner@example.com", ...extra };
    const jobs = [];
    const res = await handleApi(req("POST", "request", { name: "Rose" }), env, rose, (p) => jobs.push(p));
    assert.equal(res.status, 200);
    await Promise.all(jobs);
  }
  assert.equal(f.mock.callCount(), 1);
});

test("choosing the cover photo", async () => {
  const env = { UPLOADS: new FakeR2() };
  await call(env, david, "POST", "admin/requests", { action: "approve", email: rose.email, name: "Rose" });
  await call(env, david, "POST", "admin/requests", { action: "approve", email: stranger.email, name: "X" });
  const send = async (cover) => {
    const { body: { album } } = await call(env, rose, "POST", "albums", { label: "Picnic" });
    await call(env, rose, "PUT", `albums/${album.id}/photos/1`, JPEG);
    await call(env, rose, "PUT", `albums/${album.id}/photos/2`, HEIC);
    return (await call(env, rose, "POST", `albums/${album.id}/submit`, { cover })).body.album;
  };
  assert.equal((await send(undefined)).cover, null);
  assert.equal((await send(7)).cover, null, "a photo that never arrived is not the cover");
  const { id, cover } = await send(2);
  assert.equal(cover, "002.heic");

  let r = await call(env, rose, "GET", `albums/${id}/photos`);
  assert.deepEqual(r.body.photos.map((p) => p.file), ["001.jpg", "002.heic"]);
  const pic = await handleApi(req("GET", `albums/${id}/photos/001.jpg`), env, rose);
  assert.equal(pic.headers.get("content-type"), "image/jpeg");
  for (const path of [`albums/${id}/photos`, `albums/${id}/photos/001.jpg`]) {
    assert.equal((await call(env, stranger, "GET", path)).status, 404, "only the owner sees the photos");
  }
  assert.equal((await call(env, stranger, "POST", `albums/${id}/cover`, { cover: 1 })).status, 404);

  r = await call(env, rose, "POST", `albums/${id}/cover`, { cover: 1 });
  assert.equal(r.body.album.cover, "001.jpg");
  assert.equal((await call(env, rose, "POST", `albums/${id}/cover`, { cover: 9 })).status, 400);

  r = await call(env, david, "POST", `admin/albums/${id}/review`, { action: "approve" });
  assert.equal(r.body.album.cover, "001.jpg", "approving keeps their choice");
  r = await call(env, rose, "POST", `albums/${id}/cover`, { cover: 2 });
  assert.equal(r.body.album.cover, "002.heic");
  assert.equal(r.body.album.status, "approved");

  // The import publishes the album while a cover change is on its way.
  const k = `albums/${id}/album.json`;
  const list = env.UPLOADS.list.bind(env.UPLOADS);
  env.UPLOADS.list = async (o) => {
    await env.UPLOADS.put(k, JSON.stringify({ ...r.body.album, owner: rose.email, status: "published" }));
    return list(o);
  };
  assert.equal((await call(env, rose, "POST", `albums/${id}/cover`, { cover: 1 })).status, 409);
  env.UPLOADS.list = list;
  assert.equal((await (await env.UPLOADS.get(k)).json()).status, "published", "never put back to approved");
  assert.equal((await call(env, rose, "POST", `albums/${id}/cover`, { cover: 1 })).status, 409);
});

test("David can set the cover when approving", async () => {
  const env = { UPLOADS: new FakeR2() };
  const { body: { album } } = await call(env, david, "POST", "albums", { label: "Picnic" });
  await call(env, david, "PUT", `albums/${album.id}/photos/1`, JPEG);
  await call(env, david, "PUT", `albums/${album.id}/photos/2`, JPEG);
  await call(env, david, "POST", `albums/${album.id}/submit`, {});
  const review = (cover) => call(env, david, "POST", `admin/albums/${album.id}/review`, { action: "approve", cover });
  assert.equal((await review(5)).status, 400);
  assert.equal((await review(2)).body.album.cover, "002.jpg");
});
