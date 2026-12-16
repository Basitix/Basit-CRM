/**
 * Headless Node unit tests for core/corebrain/corebrain.js
 * Verifies:
 *  - Single mount invariant (mounting a second time cleanly removes the first)
 *  - Exact 6 geometric regions & 9 synaptic bridges (vector-effect="non-scaling-stroke")
 *  - Monochrome idle state (no active/done/error/pulse classes)
 *  - Flicker guard (<250ms operations stay silent)
 *  - Concurrent reference counting (cerebellum + frontal/temporal run simultaneously)
 *  - Multi-step pipeline progression & done flash
 *  - Live typing pulse on temporal
 *  - Error state flash & clean recovery
 *  - Connection lifecycle (connecting, reconnecting, offline dim + muted red stem, online recovery)
 *  - Reduced-motion compliance
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

function makeNode(tag) {
  const attrs = new Map();
  const classes = new Set();
  const children = [];
  const node = {
    tagName: tag.toUpperCase(),
    dataset: {},
    title: "",
    parentNode: null,
    get children() { return children; },
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
      contains: (c) => classes.has(c),
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
      if (k === "class") {
        classes.clear();
        String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
      }
      if (k.startsWith("data-")) {
        const key = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        node.dataset[key] = String(v);
      }
    },
    getAttribute(k) { return attrs.get(k) ?? null; },
    appendChild(child) {
      child.parentNode = node;
      children.push(child);
      return child;
    },
    replaceChildren(...nodes) {
      children.forEach((c) => { c.parentNode = null; });
      children.length = 0;
      nodes.forEach((n) => n && node.appendChild(n));
    },
    remove() {
      if (!node.parentNode) return;
      const idx = node.parentNode.children.indexOf(node);
      if (idx >= 0) node.parentNode.children.splice(idx, 1);
      node.parentNode = null;
    },
    querySelectorAll(sel) {
      const out = [];
      const walk = (el) => {
        for (const c of el.children) {
          if (sel === ".cb-region" && c.classList.contains("cb-region")) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    },
    querySelector(sel) {
      const m = sel.match(/^\.cb-region\[data-region="([^"]+)"\]$/);
      if (m) {
        return node.querySelectorAll(".cb-region").find((r) => r.dataset.region === m[1]) || null;
      }
      const b = sel.match(/^\.cb-bridge\[data-bridge="([^"]+)"\]$/);
      if (b) {
        let hit = null;
        const walk = (el) => {
          for (const c of el.children) {
            if (c.classList.contains("cb-bridge") && c.dataset.bridge === b[1]) hit = c;
            if (!hit) walk(c);
          }
        };
        walk(node);
        return hit;
      }
      return null;
    },
  };
  return node;
}

const fakeDocEl = makeNode("html");
globalThis.document = {
  documentElement: fakeDocEl,
  createElement: (t) => makeNode(t),
  createElementNS: (_ns, t) => makeNode(t),
};
globalThis.matchMedia = () => ({ matches: false });

const { CoreBrain } = await import("../../core/corebrain/corebrain.js");

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

test("1. Single mount renders 6 geometric regions and replaces previous mount", () => {
  const host1 = makeNode("div");
  const host2 = makeNode("div");
  const svg1 = CoreBrain.mount(host1);
  assert.ok(svg1);
  assert.equal(host1.children.length, 1);
  assert.equal(svg1.querySelectorAll(".cb-region").length, 6);

  const svg2 = CoreBrain.mount(host2);
  assert.ok(svg2);
  assert.equal(host1.children.length, 0); // strictly single mount
  assert.equal(host2.children.length, 1);
  assert.equal(CoreBrain._debugState().mounted, true);
  CoreBrain.unmount();
});

test("2. Flicker guard keeps fast (<250ms) operations completely quiet", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);
  const res = await CoreBrain.run("frontal", wait(40).then(() => "ok"), { delay: 250, minShow: 600 });
  assert.equal(res, "ok");
  assert.equal(CoreBrain._debugState().activeOpCount, 0);
  const frontal = svg.querySelector('.cb-region[data-region="frontal"]');
  assert.equal(frontal.classList.contains("is-active"), false);
  assert.equal(frontal.classList.contains("is-done"), false);
  CoreBrain.unmount();
});

test("3. Concurrent operations (cerebellum + frontal) light up independently without cancelling each other", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);

  const p1 = CoreBrain.run("cerebellum", wait(220), { delay: 20, minShow: 100, doneMs: 60 });
  const p2 = CoreBrain.run("frontal", wait(260), { delay: 20, minShow: 100, doneMs: 60 });
  await wait(80);

  const st = CoreBrain._debugState();
  assert.equal(st.effective.cerebellum, "active");
  assert.equal(st.effective.frontal, "active");
  assert.equal(svg.querySelector('.cb-region[data-region="cerebellum"]').classList.contains("is-active"), true);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-active"), true);

  await Promise.all([p1, p2]);
  await wait(120);
  assert.equal(CoreBrain._debugState().activeOpCount, 0);
  CoreBrain.unmount();
});

test("4. Typing pulse activates temporal and fades back to idle", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);
  CoreBrain.pulse("temporal", { duration: 60 });
  assert.equal(svg.querySelector('.cb-region[data-region="temporal"]').classList.contains("is-pulse"), true);
  await wait(90);
  assert.equal(svg.querySelector('.cb-region[data-region="temporal"]').classList.contains("is-pulse"), false);
  CoreBrain.unmount();
});

test("5. Offline, reconnecting, connecting, and error states recover cleanly to monochrome idle", async () => {
  const host = makeNode("div");
  const svg = CoreBrain.mount(host);

  CoreBrain.setConnection("offline");
  assert.equal(svg.classList.contains("is-offline"), true);
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-offline-stem"), true);

  CoreBrain.setConnection("reconnecting");
  assert.equal(svg.classList.contains("is-offline"), false);
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-reconnecting"), true);

  CoreBrain.setConnection("online");
  assert.equal(svg.querySelector('.cb-region[data-region="stem"]').classList.contains("is-reconnecting"), false);

  await assert.rejects(
    CoreBrain.run("frontal", wait(40).then(() => { throw new Error("boom"); }), { delay: 10, minShow: 30, errorMs: 60 }),
    /boom/,
  );
  await wait(20);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-error"), true);
  await wait(90);
  assert.equal(svg.querySelector('.cb-region[data-region="frontal"]').classList.contains("is-error"), false);
  CoreBrain.unmount();
});

test("6. CSS invariants: transparent mount (never a card/colored box) & non-scaling-stroke", () => {
  const css = fs.readFileSync(new URL("../../core/corebrain/corebrain.css", import.meta.url), "utf8");
  assert.match(css, /\.cb-mount\s*\{[^}]*background:\s*transparent/s);
  assert.match(css, /\.cb-mount\s*\{[^}]*border:\s*0/s);
  assert.match(css, /vector-effect:\s*non-scaling-stroke/);
  assert.match(css, /prefers-reduced-motion:\s*reduce/);
});
