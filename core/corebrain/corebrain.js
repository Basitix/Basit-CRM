/**
 * CoreBrain — Reusable Geometric Neural-Node Activity Indicator (Zero Dependencies)
 * Shared Core product identity module.
 *
 * Regions:
 *   frontal    — planning, building filters, saving records
 *   parietal   — filtering, sorting, organizing lists
 *   occipital  — visuals, media, photos, rendering
 *   temporal   — live typing, reading/understanding queries, DB reads
 *   cerebellum — background sync, WhatsApp polling, import/export
 *   stem       — auth, session, connecting, reconnecting, offline
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export const REGIONS = Object.freeze([
  { key: "frontal",    label: "Frontal",    role: "Planning, building & saving" },
  { key: "parietal",   label: "Parietal",   role: "Filtering, sorting & organizing" },
  { key: "occipital",  label: "Occipital",  role: "Visuals, media & rendering" },
  { key: "temporal",   label: "Temporal",   role: "Listening, reading & database queries" },
  { key: "cerebellum", label: "Cerebellum", role: "Background sync & bulk files" },
  { key: "stem",       label: "Brainstem",  role: "Sign-in & connection status" },
]);

const REGION_SET = new Set(REGIONS.map((r) => r.key));
const REGION_MAP = Object.fromEntries(REGIONS.map((r) => [r.key, r]));

const SIDE_BLUEPRINT = {
  regions: {
    frontal: {
      nodes: [
        [142, 30, false], [178, 38, false], [206, 64, false], [210, 96, false],
        [186, 118, false], [150, 108, false], [146, 72, false], [176, 76, true],
      ],
      facets: [[0, 1, 7], [1, 2, 7], [2, 3, 7], [3, 4, 7], [4, 5, 7], [5, 6, 7], [6, 0, 7]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false],
        [4, 5, false], [5, 6, false], [6, 0, false],
        [0, 7, true], [1, 7, false], [2, 7, true], [3, 7, false],
        [4, 7, true], [5, 7, false], [6, 7, true],
      ],
    },
    parietal: {
      nodes: [
        [84, 34, false], [114, 24, false], [140, 30, false], [142, 70, false],
        [112, 82, false], [82, 72, false], [112, 54, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    occipital: {
      nodes: [
        [52, 54, false], [80, 36, false], [78, 74, false], [72, 112, false],
        [40, 108, false], [32, 80, false], [58, 82, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    temporal: {
      nodes: [
        [82, 78, false], [114, 86, false], [146, 112, false], [136, 134, false],
        [98, 132, false], [76, 114, false], [112, 110, true],
      ],
      facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [0, 6, true], [1, 6, false], [2, 6, true], [3, 6, false], [4, 6, true], [5, 6, false],
      ],
    },
    cerebellum: {
      nodes: [
        [46, 116, false], [76, 118, false], [90, 138, false],
        [74, 156, false], [46, 148, false], [66, 136, true],
      ],
      facets: [[0, 1, 5], [1, 2, 5], [2, 3, 5], [3, 4, 5], [4, 0, 5]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 0, false],
        [0, 5, true], [1, 5, false], [2, 5, true], [3, 5, false], [4, 5, true],
      ],
    },
    stem: {
      nodes: [
        [98, 138, false], [122, 138, false], [116, 164, true],
        [108, 186, false], [92, 184, false], [96, 160, false],
      ],
      facets: [[0, 1, 2, 5], [5, 2, 3, 4]],
      edges: [
        [0, 1, false], [1, 2, false], [2, 3, false], [3, 4, false], [4, 5, false], [5, 0, false],
        [5, 2, false], [0, 2, true], [5, 3, true],
      ],
    },
  },
  bridges: [
    ["frontal",    [146, 72],  "parietal",   [142, 70]],
    ["frontal",    [150, 108], "temporal",   [146, 112]],
    ["parietal",   [82, 72],   "occipital",  [78, 74]],
    ["parietal",   [112, 82],  "temporal",   [114, 86]],
    ["temporal",   [76, 114],  "occipital",  [72, 112]],
    ["occipital",  [58, 82],   "cerebellum", [66, 136]],
    ["temporal",   [98, 132],  "cerebellum", [90, 138]],
    ["temporal",   [112, 110], "stem",       [110, 138]],
    ["cerebellum", [74, 156],  "stem",       [96, 160]],
  ],
};

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    node.setAttribute(k, String(v));
  }
  return node;
}

function buildSVG() {
  const svg = svgEl("svg", {
    viewBox: "0 0 240 200",
    class: "cb-svg",
    role: "img",
    "aria-label": "CoreBrain",
  });

  const bridgesLayer = svgEl("g", { class: "cb-bridges-layer" });
  for (const [fromKey, p1, toKey, p2] of SIDE_BLUEPRINT.bridges) {
    const g = svgEl("g", {
      class: "cb-bridge",
      "data-bridge": `${fromKey}-${toKey}`,
    });
    const d = `M ${p1[0]} ${p1[1]} L ${p2[0]} ${p2[1]}`;
    g.appendChild(svgEl("path", { class: "cb-bridge-line", d }));
    g.appendChild(svgEl("path", { class: "cb-bridge-pulse", d }));
    bridgesLayer.appendChild(g);
  }
  svg.appendChild(bridgesLayer);

  for (const { key } of REGIONS) {
    const data = SIDE_BLUEPRINT.regions[key];
    if (!data) continue;
    const g = svgEl("g", { class: "cb-region", "data-region": key });

    for (const idxs of data.facets) {
      const pts = idxs.map((i) => `${data.nodes[i][0]},${data.nodes[i][1]}`).join(" ");
      g.appendChild(svgEl("polygon", { class: "cb-facet", points: pts }));
    }
    for (const [i, j, isSecondary] of data.edges) {
      const a = data.nodes[i];
      const b = data.nodes[j];
      g.appendChild(svgEl("line", {
        class: isSecondary ? "cb-edge cb-edge-secondary" : "cb-edge",
        x1: a[0], y1: a[1], x2: b[0], y2: b[1],
      }));
    }
    for (const [x, y, isHub] of data.nodes) {
      g.appendChild(svgEl("circle", {
        class: isHub ? "cb-node cb-node-hub" : "cb-node cb-node-sat",
        cx: x, cy: y, r: isHub ? 3.4 : 2.1,
      }));
    }
    svg.appendChild(g);
  }

  return svg;
}

const CONNECTION_LABELS = {
  online: "CoreBrain — Idle",
  connecting: "CoreBrain — Connecting",
  reconnecting: "CoreBrain — Reconnecting",
  offline: "CoreBrain — Offline",
};

// Singleton state (strict single mount, concurrent reference-counted ops)
let mountHost = null;
let svgNode = null;
let nextOpId = 1;
const activeOps = new Map();    // opId -> { regions: Map<region, mode>, label, mode }
const activePulses = new Map(); // region -> { timer, label }
let connectionState = "online"; // 'online' | 'connecting' | 'reconnecting' | 'offline'
let networkBound = false;
let networkAbort = null;

function nowPerf() {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

function isReducedMotion() {
  if (typeof document !== "undefined" && document.documentElement?.getAttribute("data-reduced-motion") === "true") {
    return true;
  }
  try {
    return Boolean(globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  } catch {
    return false;
  }
}

function fireSynapticPulse(fromRegion, toRegion) {
  if (!svgNode || !fromRegion || !toRegion || fromRegion === toRegion || isReducedMotion()) return;
  const forwardKey = `${fromRegion}-${toRegion}`;
  const reverseKey = `${toRegion}-${fromRegion}`;
  const forwardEl = svgNode.querySelector(`.cb-bridge[data-bridge="${forwardKey}"]`);
  const reverseEl = svgNode.querySelector(`.cb-bridge[data-bridge="${reverseKey}"]`);
  const target = forwardEl || reverseEl;
  if (!target) return;

  const cls = forwardEl ? "pulse-forward" : "pulse-reverse";
  target.classList.remove("pulse-forward", "pulse-reverse");
  try { target.getBoundingClientRect?.(); } catch { /* headless */ }
  target.classList.add(cls);
  const t = setTimeout(() => target.classList.remove(cls), 560);
  t?.unref?.();
}

function computeEffectiveStates() {
  const effective = {};

  if (connectionState === "connecting") effective.stem = "connecting";
  else if (connectionState === "reconnecting") effective.stem = "reconnecting";
  else if (connectionState === "offline") effective.stem = "offline";

  for (const regionKey of activePulses.keys()) {
    if (!effective[regionKey]) effective[regionKey] = "pulse";
  }

  for (const op of activeOps.values()) {
    for (const [regionKey, mode] of op.regions.entries()) {
      const prev = effective[regionKey];
      if (mode === "error" || prev === "error") {
        effective[regionKey] = "error";
      } else if (mode === "active" || prev === "active") {
        effective[regionKey] = "active";
      } else if (mode === "done" && prev !== "active" && prev !== "error") {
        effective[regionKey] = "done";
      }
    }
  }
  return effective;
}

function currentTooltipLabel() {
  if (activeOps.size > 0) {
    const ops = Array.from(activeOps.values());
    return ops[ops.length - 1].label || "CoreBrain — Working";
  }
  if (activePulses.size > 0) {
    const pulses = Array.from(activePulses.values());
    return pulses[pulses.length - 1].label || "CoreBrain — Listening";
  }
  return CONNECTION_LABELS[connectionState] || "CoreBrain";
}

function syncDOM() {
  if (!svgNode) return;
  const effective = computeEffectiveStates();
  const isOffline = connectionState === "offline";
  svgNode.classList.toggle("is-offline", isOffline);

  const label = currentTooltipLabel();
  svgNode.setAttribute("aria-label", label);
  if (mountHost) mountHost.title = label;

  svgNode.querySelectorAll(".cb-region").forEach((g) => {
    const key = g.dataset.region;
    const st = effective[key];
    g.classList.toggle("is-active",       st === "active");
    g.classList.toggle("is-done",         st === "done");
    g.classList.toggle("is-error",        st === "error");
    g.classList.toggle("is-pulse",        st === "pulse");
    g.classList.toggle("is-connecting",   st === "connecting");
    g.classList.toggle("is-reconnecting", st === "reconnecting");
    g.classList.toggle("is-offline-stem", st === "offline");
  });
}

function normalizeSteps(steps) {
  if (typeof steps === "string") {
    return REGION_SET.has(steps) ? [[steps, REGION_MAP[steps].role]] : [];
  }
  if (!Array.isArray(steps)) return [];
  return steps
    .map((item) => {
      if (typeof item === "string") return REGION_SET.has(item) ? [item, REGION_MAP[item].role] : null;
      if (Array.isArray(item) && REGION_SET.has(item[0])) return [item[0], item[1] || REGION_MAP[item[0]].role];
      return null;
    })
    .filter(Boolean);
}

/**
 * Mount CoreBrain in EXACTLY ONE place. Any previous mount is cleanly cleared.
 */
export function mount(hostEl) {
  unmount();
  if (!hostEl || typeof document === "undefined") return null;
  mountHost = hostEl;
  mountHost.classList.add("cb-mount");
  mountHost.replaceChildren();
  svgNode = buildSVG();
  mountHost.appendChild(svgNode);
  syncDOM();
  return svgNode;
}

export function unmount() {
  if (svgNode) svgNode.remove();
  svgNode = null;
  mountHost = null;
}

/**
 * Track a Promise with flicker guard (>=250ms), min show (>=600ms),
 * sequential multi-step sparks, concurrent reference counting, and done/error flashes.
 */
export function run(stepsInput, task, { delay = 250, minShow = 600, stepMs = 700, doneMs = 680, errorMs = 1100 } = {}) {
  const steps = normalizeSteps(stepsInput);
  const promise = typeof task === "function" ? Promise.resolve().then(task) : Promise.resolve(task);
  if (!steps.length) return promise;

  const opId = nextOpId++;
  let shown = false;
  let finished = false;
  let startedAt = 0;
  let stepIdx = 0;
  let stepTimer = null;
  let currentRegion = steps[0][0];

  const record = {
    regions: new Map(),
    label: steps[0][1] || "Working...",
    mode: "active",
  };

  const advance = () => {
    if (finished) return;
    const prevRegion = stepIdx > 0 ? currentRegion : null;
    const [regionKey, text] = steps[stepIdx % steps.length];
    currentRegion = regionKey;
    record.regions.clear();
    record.regions.set(regionKey, "active");
    record.label = text || REGION_MAP[regionKey]?.role || "Working...";
    record.mode = "active";
    activeOps.set(opId, record);

    if (prevRegion && prevRegion !== regionKey) {
      fireSynapticPulse(prevRegion, regionKey);
    }
    syncDOM();

    stepIdx += 1;
    if (steps.length > 1) {
      stepTimer = setTimeout(advance, stepMs);
      stepTimer?.unref?.();
    }
  };

  const delayTimer = setTimeout(() => {
    if (finished) return;
    shown = true;
    startedAt = nowPerf();
    advance();
  }, delay);
  delayTimer?.unref?.();

  const finish = async (outcome) => {
    finished = true;
    clearTimeout(delayTimer);
    clearTimeout(stepTimer);
    if (!shown) {
      // Even fast errors should flash the failing region briefly so users see failures
      if (outcome !== "error") return;
      shown = true;
      startedAt = nowPerf();
    } else {
      const elapsed = nowPerf() - startedAt;
      if (elapsed < minShow) {
        await new Promise((r) => {
          const t = setTimeout(r, minShow - elapsed);
          t?.unref?.();
        });
      }
    }

    record.regions.clear();
    if (outcome === "error") {
      record.regions.set(currentRegion, "error");
      record.label = "Error";
      record.mode = "error";
    } else {
      steps.forEach(([rk]) => record.regions.set(rk, "done"));
      record.label = "Done";
      record.mode = "done";
    }
    activeOps.set(opId, record);
    syncDOM();

    const clearTimer = setTimeout(() => {
      activeOps.delete(opId);
      syncDOM();
    }, outcome === "error" ? errorMs : doneMs);
    clearTimer?.unref?.();
  };

  return promise.then(
    (value) => { finish("done"); return value; },
    (err) => {
      if (err?.name === "AbortError") {
        finished = true;
        clearTimeout(delayTimer);
        clearTimeout(stepTimer);
        activeOps.delete(opId);
        syncDOM();
      } else {
        finish("error");
      }
      throw err;
    },
  );
}

/**
 * Manual start/stop tracker for non-Promise tasks (e.g., image loads, XHR uploads).
 */
export function track(stepsInput, opts = {}) {
  let resolveFn;
  let rejectFn;
  const p = new Promise((res, rej) => { resolveFn = res; rejectFn = rej; });
  run(stepsInput, p, opts).catch(() => {});
  let settled = false;
  return (outcome = "done") => {
    if (settled) return;
    settled = true;
    if (outcome === "error") rejectFn(new Error("CoreBrain tracked error"));
    else resolveFn();
  };
}

/**
 * Gentle typing / listening pulse on a region (typically 'temporal').
 */
export function pulse(regionKey, { label = "Listening...", duration = 420 } = {}) {
  if (!REGION_SET.has(regionKey)) return;
  const existing = activePulses.get(regionKey);
  if (existing) clearTimeout(existing.timer);

  const timer = setTimeout(() => {
    activePulses.delete(regionKey);
    syncDOM();
  }, duration);
  timer?.unref?.();

  activePulses.set(regionKey, { timer, label });
  syncDOM();

  if (svgNode && !isReducedMotion()) {
    const regionEl = svgNode.querySelector(`.cb-region[data-region="${regionKey}"]`);
    if (regionEl && !regionEl.classList.contains("is-active")) {
      regionEl.classList.remove("is-pulse");
      try { regionEl.getBoundingClientRect?.(); } catch { /* headless */ }
      regionEl.classList.add("is-pulse");
    }
  }
}

export function setConnection(nextState) {
  if (!CONNECTION_LABELS[nextState]) return;
  connectionState = nextState;
  syncDOM();
}

export function getConnection() {
  return connectionState;
}

export function bindNetworkEvents() {
  if (networkBound || typeof window === "undefined") return;
  networkBound = true;
  networkAbort = new AbortController();
  const { signal } = networkAbort;
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    setConnection("offline");
  }
  window.addEventListener("offline", () => setConnection("offline"), { signal });
  window.addEventListener("online", () => setConnection("reconnecting"), { signal });
}

export function reset() {
  for (const p of activePulses.values()) clearTimeout(p.timer);
  activePulses.clear();
  activeOps.clear();
  connectionState = (typeof navigator !== "undefined" && navigator.onLine === false) ? "offline" : "online";
  syncDOM();
}

export function _debugState() {
  return {
    mounted: Boolean(svgNode && mountHost),
    activeOpCount: activeOps.size,
    pulseCount: activePulses.size,
    connectionState,
    effective: computeEffectiveStates(),
  };
}

export const CoreBrain = {
  REGIONS,
  mount,
  unmount,
  run,
  track,
  pulse,
  setConnection,
  getConnection,
  bindNetworkEvents,
  reset,
  _debugState,
};

if (typeof window !== "undefined") {
  window.CoreBrain = CoreBrain;
}

export default CoreBrain;
