/**
 * Avatar component: fixed 40px circle (9999px), lazy image with explicit width/height,
 * or initials fallback using the exact CoreCRM desktop palette (.av-0..av-5).
 */

function computeInitials(name) {
  const words = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "#";
  const a = [...words[0]][0] || "";
  const b = words[1] ? ([...words[1]][0] || "") : "";
  return (a + b).toUpperCase();
}

export function createAvatar({ name = "", phone = "", src = "", size = 40, className = "" } = {}) {
  const paletteIdx = phone ? (Number(String(phone).replace(/\D/g, "").slice(-2)) % 6 || 0) : (String(name).length % 6);
  const el = document.createElement("span");
  el.className = `av av-${paletteIdx} m-avatar m-avatar--c${paletteIdx} ${className}`.trim();
  el.style.width = `${size}px`;
  el.style.height = `${size}px`;
  el.setAttribute("aria-hidden", "true");

  if (src) {
    const img = document.createElement("img");
    img.src = src;
    img.alt = "";
    img.width = size;
    img.height = size;
    img.loading = "lazy";
    img.decoding = "async";
    img.onload = () => img.classList.add("is-loaded");
    img.onerror = () => {
      img.remove();
      el.textContent = computeInitials(name);
    };
    el.appendChild(img);
    if (img.complete && img.naturalWidth > 0) img.classList.add("is-loaded");
  } else {
    el.textContent = computeInitials(name);
  }

  return el;
}
