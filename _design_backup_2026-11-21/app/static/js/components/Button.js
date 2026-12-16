/**
 * Button & IconButton components.
 * Enforces >= 44x44 touch targets, touch-action: manipulation, tap feedback,
 * :focus-visible emerald rings, and mandatory aria-label on icon-only buttons.
 */
import { createIcon } from "./icons.js";

export function createButton({
  label = "",
  icon = "",
  trailingIcon = "",
  variant = "ghost", // "primary" | "ghost" | "destructive"
  size = "md",       // "sm" | "md" | "lg"
  className = "",
  type = "button",
  disabled = false,
  loading = false,
  ariaLabel = "",
  flipRtl = false,
  onClick = null,
} = {}) {
  const btn = document.createElement("button");
  btn.type = type;
  btn.className = `m-btn m-btn--${variant} m-btn--${size} ${className}`.trim();
  btn.disabled = Boolean(disabled || loading);
  if (ariaLabel) btn.setAttribute("aria-label", ariaLabel);
  if (loading) btn.setAttribute("aria-busy", "true");

  if (icon) btn.appendChild(createIcon(icon, { flipRtl }));
  if (label) {
    const span = document.createElement("span");
    span.className = "m-btn-label";
    span.textContent = label;
    btn.appendChild(span);
  }
  if (trailingIcon) btn.appendChild(createIcon(trailingIcon, { flipRtl }));

  if (onClick) btn.addEventListener("click", onClick);
  return btn;
}

export function createIconButton({
  icon,
  ariaLabel,
  variant = "ghost",
  size = "md",
  className = "",
  type = "button",
  disabled = false,
  flipRtl = false,
  onClick = null,
} = {}) {
  if (!ariaLabel) {
    console.warn("[IconButton] ariaLabel is required for accessibility on icon-only buttons.");
  }
  const btn = createButton({
    icon,
    variant,
    size,
    className: `m-icon-btn ${className}`.trim(),
    type,
    disabled,
    ariaLabel: ariaLabel || icon || "Action",
    flipRtl,
    onClick,
  });
  return btn;
}
