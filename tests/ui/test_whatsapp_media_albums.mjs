import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

const ROOT = path.resolve(import.meta.dirname, "../..");
const mediaJs = fs.readFileSync(path.join(ROOT, "app/static/js/media.js"), "utf8");
const mediaCss = fs.readFileSync(path.join(ROOT, "app/static/css/media.css"), "utf8");

function loadMMMedia() {
  const sandbox = {
    window: {},
    addEventListener: () => {},
    document: {
      documentElement: { lang: "en", style: {} },
      createElement: () => ({ addEventListener: () => {}, setAttribute: () => {}, style: {}, append: () => {} }),
      addEventListener: () => {},
    },
    CSS: { escape: (s) => s },
    Intl,
    Date,
    Map,
    Set,
    WeakMap,
    Math,
    Number,
    String,
    Array,
    Object,
    JSON,
    RegExp,
    isFinite,
    isNaN,
    setTimeout,
    clearTimeout,
  };
  sandbox.window = sandbox;
  vm.runInNewContext(mediaJs, sandbox);
  return sandbox.MMMedia;
}

test("groupReactions groups consecutive same-sender photos/videos within 2 min into WhatsApp albums", () => {
  const MMMedia = loadMMMedia();
  const base = Date.parse("2026-12-14T10:00:00Z");
  const iso = (sec) => new Date(base + sec * 1000).toISOString();

  const msgs = [
    { id: 1, direction: "out", type: "image", body: "", timestamp: iso(0), status: "sent", media: { id: 101, status: "stored" } },
    { id: 2, direction: "out", type: "image", body: "", timestamp: iso(10), status: "sent", media: { id: 102, status: "stored" } },
    { id: 3, direction: "out", type: "video", body: "", timestamp: iso(20), status: "delivered", media: { id: 103, status: "stored" } },
    { id: 4, direction: "out", type: "image", body: "Check out this unit", timestamp: iso(30), status: "read", media: { id: 104, status: "stored" } },
    // Different sender -> separate message
    { id: 5, direction: "in", type: "image", body: "", timestamp: iso(40), status: "received", media: { id: 105, status: "stored" } },
    // Same sender but > 2 min later -> separate message
    { id: 6, direction: "in", type: "image", body: "", timestamp: iso(250), status: "received", media: { id: 106, status: "stored" } },
  ];

  const grouped = MMMedia.groupReactions(msgs);
  assert.equal(grouped.length, 3);
  assert.equal(grouped[0].type, "album");
  assert.equal(grouped[0].album_items.length, 4);
  assert.equal(grouped[0].body, "Check out this unit");
  assert.equal(grouped[0].status, "read");
  assert.equal(grouped[1].type, "image");
  assert.equal(grouped[1].id, 5);
  assert.equal(grouped[2].type, "image");
  assert.equal(grouped[2].id, 6);
});

test("media.css enforces WhatsApp media bubble shrink-wrap, album grid, portrait sizing, and flex viewer stage", () => {
  assert.match(mediaCss, /\.mm-bubble\.mm-media-bubble\s*\{[^}]*width:\s*min-content;/s);
  assert.match(mediaCss, /\.mm-photo\.mm-is-portrait/);
  assert.match(mediaCss, /\.mm-video\.mm-is-portrait/);
  assert.match(mediaCss, /\.mm-album\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s);
  assert.match(mediaCss, /\.mm-viewer-stage\s*\{[^}]*display:\s*flex;/s);
  assert.match(mediaCss, /\.mm-viewer-stage\s+img\s*\{[^}]*max-height:\s*100%;[^}]*object-fit:\s*contain;/s);
});
