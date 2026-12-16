/**
 * Skeleton loading placeholders (row + generic block, calm surface step without looping animation).
 */

export function createSkeletonBlock({ width = "100%", height = "16px", rounded = false, className = "" } = {}) {
  const el = document.createElement("div");
  el.className = `m-skeleton ${rounded ? "is-round" : ""} ${className}`.trim();
  el.style.width = width;
  el.style.height = height;
  el.setAttribute("aria-hidden", "true");
  return el;
}

export function createSkeletonRow() {
  const row = document.createElement("div");
  row.className = "m-skeleton-row";
  row.setAttribute("aria-hidden", "true");

  const avatar = createSkeletonBlock({ width: "40px", height: "40px", rounded: true, className: "m-skeleton-av" });
  const body = document.createElement("div");
  body.className = "m-skeleton-body";
  const line1 = createSkeletonBlock({ width: "52%", height: "14px" });
  const line2 = createSkeletonBlock({ width: "78%", height: "12px" });
  body.append(line1, line2);

  const time = createSkeletonBlock({ width: "40px", height: "12px", className: "m-skeleton-time" });
  row.append(avatar, body, time);
  return row;
}

export function createSkeletonList(count = 6) {
  const wrap = document.createElement("div");
  wrap.className = "m-skeleton-list";
  wrap.setAttribute("role", "status");
  wrap.setAttribute("aria-label", "Loading");
  for (let i = 0; i < count; i += 1) {
    wrap.appendChild(createSkeletonRow());
  }
  return wrap;
}
