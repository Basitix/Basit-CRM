export function formatThousands(value) {
  const raw = String(value ?? "").replaceAll(",", "").replace(/[^\d.-]/g, "");
  const negative = raw.startsWith("-") ? "-" : "";
  const unsigned = raw.replace(/-/g, "");
  const [whole = "", ...fractionParts] = unsigned.split(".");
  const fraction = fractionParts.join("");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative}${grouped}${fractionParts.length ? `.${fraction}` : ""}`;
}

export function parseFormattedNumber(value) {
  const raw = String(value ?? "").replaceAll(",", "").trim();
  if (raw === "") return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : null;
}

export function bindThousandsInput(input) {
  if (!input) return;
  input.type = "text";
  input.inputMode = "decimal";
  input.value = formatThousands(input.value);
  input.addEventListener("input", () => {
    const caret = input.selectionStart;
    const beforeCaret = input.value.slice(0, caret ?? input.value.length).replaceAll(",", "");
    const formatted = formatThousands(input.value);
    if (formatted === input.value) return;
    input.value = formatted;
    if (caret !== null) {
      let nextCaret = 0;
      let retained = 0;
      while (nextCaret < formatted.length && retained < beforeCaret.length) {
        if (formatted[nextCaret] !== ",") retained += 1;
        nextCaret += 1;
      }
      input.setSelectionRange(nextCaret, nextCaret);
    }
  });
}

export function bindThousandsInputs(root) {
  root?.querySelectorAll("[data-thousands]").forEach(bindThousandsInput);
}
