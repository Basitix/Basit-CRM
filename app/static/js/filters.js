import { esc, debounce } from "./api.js";
import { getPropertyFilterOptions, getFields } from "./dataLayer.js";
import { positionFloatingMenu, closeFloatingMenus, registerFloatingMenu, upgradeSelects } from "./ui.js";
import { currentLanguage, translateText } from "./i18n.js";
import { bindThousandsInput, formatThousands, parseFormattedNumber } from "./number-format.js";
import { partitionFilterControls } from "./routing.js";
import { createDateRangePicker } from "./components/DateRangePicker.js";
import { createIcon, iconMarkup } from "./components/icons.js";

const ARABIC_RE = /[\u0600-\u06FF]/;
const LATIN_RE = /[A-Za-z]/;
const ARABIC_TO_EN_FIELD_LABELS = {
  "كود العمارة / الإعلان": "Building / Ad Code",
  "اسم المالك أو الوسيط": "Owner / Broker Name",
  "رقم المالك أو الوسيط": "Owner / Broker Phone",
  "ملاحظات داخلية / تصوير / عمولة": "Internal Notes",
};

/**
 * Resolve a potentially bilingual field label (e.g. "صافي المساحة (م²) / Net Area"
 * or "اسم المالك أو الوسيط (سري)") into a clean single-language label for the active UI language.
 */
export function localizeFieldLabel(rawLabel, lang = currentLanguage()) {
  const raw = String(rawLabel ?? "").trim();
  if (!raw) return "";
  // Strip inline "(سري)" / "(private)" tags — private fields are marked via lock icon + tint
  const stripped = raw
    .replace(/\s*\(\s*(?:سري|سرّي|private)\s*\)\s*/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!stripped) return raw;

  // Detect bilingual "Arabic / English" or "English / Arabic" pairs separated by " / "
  const slashParts = stripped.split(/\s+\/\s+/);
  if (slashParts.length === 2) {
    const [a, b] = slashParts.map((s) => s.trim());
    const stripUnit = (s) => s.replace(/\(\s*م[²2]?\s*\)/g, "").trim();
    const aClean = stripUnit(a);
    const bClean = stripUnit(b);
    const aHasAr = ARABIC_RE.test(aClean);
    const bHasAr = ARABIC_RE.test(bClean);
    const aHasLat = LATIN_RE.test(aClean);
    const bHasLat = LATIN_RE.test(bClean);
    if (aHasAr && !bHasAr && bHasLat) {
      return lang === "ar" ? a : bClean;
    }
    if (bHasAr && !aHasAr && aHasLat) {
      return lang === "ar" ? b : aClean;
    }
  }

  if (lang !== "ar" && ARABIC_TO_EN_FIELD_LABELS[stripped]) {
    return ARABIC_TO_EN_FIELD_LABELS[stripped];
  }
  return translateText(stripped, lang);
}

const FILTER_SECTIONS = [
  { id: "basics", label: "Basics & Location" },
  { id: "pricing", label: "Pricing & Payment" },
  { id: "specs", label: "Specs & Finishing" },
  { id: "workflow", label: "Assignment & Tracking" },
  { id: "other", label: "More details" },
  { id: "private", label: "Private fields", isPrivate: true },
];

function inferCustomFieldSection(f) {
  if (f.private) return "private";
  const k = String(f.key || "").toLowerCase();
  if (["neighborhood", "district", "address", "location", "compound"].includes(k)) return "basics";
  if (["installment_avail", "dual_transaction", "down_payment", "maintenance_fee", "payment"].includes(k) || f.data_type === "currency") {
    return "pricing";
  }
  if (["added_date", "viewing_date"].includes(k) || f.data_type === "date") return "workflow";
  return "specs";
}

function placeholderForFilter(c, labelTr, lang) {
  const isAr = lang === "ar";
  if (c.placeholder) return translateText(c.placeholder, lang);
  const k = String(c.key || "").toLowerCase();
  if (k === "title") return isAr ? "مثال: شقة 140م..." : "e.g. 140m apartment...";
  if (k === "owner_phone" || k === "phone") return isAr ? "مثال: 010..." : "e.g. 010...";
  if (k === "owner_name" || k === "name") return isAr ? "اكتب الاسم..." : "Enter name...";
  if (k === "build_year") return isAr ? "مثال: 2024" : "e.g. 2024";
  if (k === "street_width") return isAr ? "مثال: 10 متر" : "e.g. 10m";
  if (k === "building_floors") return isAr ? "مثال: 8 أدوار" : "e.g. 8 floors";
  if (k === "building_code") return isAr ? "مثال: A12" : "e.g. A12";
  if (k === "unit_layout") return isAr ? "مثال: 3 غرف وريسبشن..." : "e.g. 3 beds, reception...";
  if (k === "neighborhood") return isAr ? "مثال: تقسيم خطاب..." : "e.g. Khattab...";
  if (k === "internal_notes" || c.dataType === "multiline") return isAr ? "ابحث في الملاحظات..." : "Search notes...";
  if (k === "media_link" || c.dataType === "link") return "https://...";
  return translateText("Type to filter...", lang);
}

const HQ_PROPERTY_SCOPE = "AAA";
const LAST_GOVERNORATE_KEY = "mm.last-egypt-governorate";
let locationsPromise;
let nextLocationId = 0;

const locationLookupCache = { ar: new Map(), en: new Map(), loaded: false };

function normalizeLocationKey(value) {
  return String(value ?? "").trim().replace(/\s+/g, " ").toLocaleLowerCase();
}

function indexLocations(governorates = []) {
  if (locationLookupCache.loaded) return;
  const reg = (enVal, arVal) => {
    const en = String(enVal || "").trim();
    const ar = String(arVal || "").trim();
    if (!en || !ar) return;
    locationLookupCache.ar.set(normalizeLocationKey(en), ar);
    locationLookupCache.ar.set(normalizeLocationKey(ar), ar);
    locationLookupCache.en.set(normalizeLocationKey(ar), en);
    locationLookupCache.en.set(normalizeLocationKey(en), en);
  };
  for (const g of governorates) {
    reg(g.en, g.local);
    for (const d of (g.districts || [])) {
      reg(d.en, d.local);
      for (const a of (d.areas || [])) reg(a.en, a.local);
    }
  }
  reg("Alexandria", "الاسكندرية");
  reg("Behera", "البحيرة");
  reg("Beheira", "البحيرة");
  reg("Assiut", "أسيوط");
  reg("Asyut", "أسيوط");
  reg("Dakahlia", "الدقهلية");
  reg("Daqahlia", "الدقهلية");
  reg("Sharkia", "الشرقية");
  reg("Sharqia", "الشرقية");
  reg("Suhag", "سوهاج");
  reg("Sohag", "سوهاج");
  reg("Menia", "المنيا");
  reg("Minya", "المنيا");
  reg("Menoufia", "المنوفية");
  reg("Monufia", "المنوفية");
  reg("Kalyoubia", "القليوبية");
  reg("Qalyubia", "القليوبية");
  reg("Kafr El-Shikh", "كفر الشيخ");
  reg("Kafr El Sheikh", "كفر الشيخ");
  locationLookupCache.loaded = true;
}

export async function preloadLocationNames() {
  try {
    const govs = await loadLocations();
    indexLocations(govs);
    return govs;
  } catch {
    return [];
  }
}

export function localizeLocationName(value, lang = currentLanguage()) {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  const targetLang = lang === "ar" ? "ar" : "en";
  const map = targetLang === "ar" ? locationLookupCache.ar : locationLookupCache.en;
  const direct = map.get(normalizeLocationKey(raw));
  if (direct) return direct;
  for (const sep of [" — ", ", ", " - ", " / "]) {
    if (raw.includes(sep)) {
      let changed = false;
      const mapped = raw.split(sep).map((part) => {
        const hit = map.get(normalizeLocationKey(part));
        if (hit) {
          changed = true;
          return hit;
        }
        return part.trim();
      });
      if (changed) return mapped.join(sep);
    }
  }
  return raw;
}

export function loadLocations() {
  if (!locationsPromise) {
    locationsPromise = fetch("/static/data/egypt-locations.json", { credentials: "same-origin" })
      .then((response) => {
        if (!response.ok) throw new Error(`Egypt locations could not be loaded (${response.status}).`);
        return response.json();
      })
      .then((data) => {
        if (!Array.isArray(data.governorates) || !data.governorates.length) {
          throw new Error("Egypt location data is empty or invalid.");
        }
        indexLocations(data.governorates);
        return data.governorates;
      })
      .catch((error) => {
        locationsPromise = null;
        throw error;
      });
  }
  return locationsPromise;
}

/**
 * Populate strictly constrained Governorate -> District <select> pair for Waitlist forms
 * (agents can only choose from known Egypt governorates and their districts).
 */
export async function mountWaitlistLocationSelects({
  govEl,
  distEl,
  initialGovernorate = "",
  initialDistrict = "",
  onChange = null,
  onReady = null,
  onError = null,
} = {}) {
  if (!govEl || !distEl) return;
  const curLang = currentLanguage();
  const tr = (text) => translateText(text, curLang);
  govEl.innerHTML = `<option value="">${esc(tr("Loading locations..."))}</option>`;
  govEl.disabled = true;
  distEl.innerHTML = `<option value="">${esc(tr("Choose a governorate first"))}</option>`;
  distEl.disabled = true;

  let governorates = [];
  try {
    governorates = await loadLocations();
  } catch (err) {
    govEl.innerHTML = `<option value="">${esc(tr("Choose a governorate"))}</option>`;
    onError?.(err);
    return;
  }

  const sortedGovs = [...governorates].sort((a, b) => label(a).localeCompare(label(b)));
  govEl.innerHTML = `<option value="">${esc(tr("Choose a governorate"))}</option>`
    + sortedGovs.map((g) => `<option value="${esc(g.en)}">${esc(label(g))}</option>`).join("");
  govEl.disabled = false;

  const populateDistricts = (govVal, presetDistrict = "") => {
    const matchedGov = findLocation(govVal, sortedGovs);
    if (!matchedGov) {
      distEl.innerHTML = `<option value="">${esc(tr("Choose a governorate first"))}</option>`;
      distEl.value = "";
      distEl.disabled = true;
      return;
    }
    const sortedDists = [...(matchedGov.districts || [])].sort((a, b) => label(a).localeCompare(label(b)));
    distEl.innerHTML = `<option value="">${esc(tr("Choose a district"))}</option>`
      + sortedDists.map((d) => `<option value="${esc(d.en)}">${esc(label(d))}</option>`).join("");
    distEl.disabled = sortedDists.length === 0;
    const matchedDist = findLocation(presetDistrict, sortedDists);
    distEl.value = matchedDist ? matchedDist.en : "";
  };

  const matchedInitGov = findLocation(initialGovernorate, sortedGovs);
  govEl.value = matchedInitGov ? matchedInitGov.en : "";
  populateDistricts(govEl.value, initialDistrict);

  govEl.addEventListener("change", () => {
    populateDistricts(govEl.value, "");
    onChange?.();
  });
  distEl.addEventListener("change", () => {
    onChange?.();
  });

  onReady?.({ governorate: govEl.value, district: distEl.value });
}

function label(item) {
  if (currentLanguage() === "ar") {
    return item.local || item.en;
  }
  return item.en;
}

function findLocation(value, items) {
  const search = String(value || "").trim().toLocaleLowerCase();
  return items.find((item) => [item.en, item.local, label(item)]
    .some((candidate) => String(candidate || "").trim().toLocaleLowerCase() === search));
}

// Autocomplete for the Governorate field. It behaves the same in every webview (a native <datalist> does not). `items()` returns
// [{ text, label, search, ...extra }]; `text` goes into the input, `label` is what the list shows.
export function combobox(input, { items, onSelect, limit = 60 }) {
  const host = input.closest(".field") || input.parentElement;
  host.classList.add("combo");
  const list = document.createElement("ul");
  list.className = "combo-list mm-floating-menu hidden";
  list.id = `combo-list-${++nextLocationId}`;
  list.setAttribute("role", "listbox");
  list.setAttribute("data-menu-scroll", "1");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-controls", list.id);
  input.setAttribute("aria-expanded", "false");
  input.autocomplete = "off";
  let shown = [], active = -1;
  const norm = (value) => String(value || "").toLocaleLowerCase();
  const isOpen = () => !list.classList.contains("hidden");
  const reposition = () => {
    if (!input.isConnected) { close(); return; }
    positionFloatingMenu(input, list, { matchWidth: true, minWidth: 220, maxWidth: 440 });
  };
  const close = () => {
    list.classList.add("hidden");
    list.remove();
    window.removeEventListener("resize", reposition);
    window.removeEventListener("scroll", reposition, true);
    input.setAttribute("aria-expanded", "false");
    active = -1;
  };
  const paint = () => {
    list.innerHTML = shown.length
      ? shown.map((item, i) => `<li role="option" data-i="${i}" aria-selected="${i === active}" dir="auto">${esc(item.label)}</li>`).join("")
      : '<li class="combo-empty">No match</li>';
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    if (isOpen()) reposition();
  };
  const open = () => {
    closeFloatingMenus();
    const query = norm(input.value.trim());
    const all = items();
    const hits = query ? all.filter((item) => norm(item.search || item.label).includes(query)) : all;
    const rank = (item) => (norm(item.search || item.label).startsWith(query) ? 0 : 1);
    shown = (query ? [...hits].sort((a, b) => rank(a) - rank(b)) : hits).slice(0, limit);
    active = -1;
    list.classList.remove("hidden");
    paint();
    input.setAttribute("aria-expanded", "true");
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
  };
  const choose = (index) => {
    const item = shown[index];
    if (!item) return;
    input.value = item.text;
    close();
    onSelect(item);
  };
  input.addEventListener("focus", open);
  input.addEventListener("click", () => { if (!isOpen()) open(); });
  input.addEventListener("input", open);
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!isOpen()) open();
      if (!shown.length) return;
      active = (active + (event.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length;
      paint();
    } else if (event.key === "Enter" && isOpen() && active >= 0) {
      event.preventDefault();
      choose(active);
    } else if (event.key === "Escape" && isOpen()) {
      event.preventDefault();
      event.stopPropagation();  // close the list, not the drawer around it
      close();
    }
  });
  list.addEventListener("mousedown", (event) => {
    event.preventDefault();  // keep focus in the input so blur does not close the list first
    const row = event.target.closest("[data-i]");
    if (row) choose(Number(row.dataset.i));
  });
}

export async function countedLocationFilters(counts) {
  const governorates = await loadLocations();
  const cityCounts = counts.city_counts || {};
  const districtCounts = counts.district_counts || {};
  const governorateNames = new Set(governorates.map((item) => item.en));
  const governorateOptions = governorates.map((item) => {
    const count = cityCounts[item.en] || 0;
    return [item.en, `${label(item)} (${count})`, count];
  });
  for (const city of counts.cities || []) {
    if (!governorateNames.has(city)) {
      const count = cityCounts[city] || 0;
      governorateOptions.push([city, `${localizeLocationName(city)} (${count})`, count]);
    }
  }
  governorateOptions.sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
  const districtOptions = governorates.flatMap((governorate) => governorate.districts.map((district) => {
    const key = `${governorate.en}::${district.en}`;
    const count = districtCounts[key] || 0;
    return [key, `${label(district)} — ${label(governorate)} (${count})`, count];
  })).sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
  // Districts of one or more governorates (by English name); every district while none is chosen.
  const districtsFor = (city) => {
    const selected = Array.isArray(city) ? city.filter(Boolean) : (city ? [city] : []);
    if (!selected.length) return districtOptions.map(([value, name]) => [value, name]);
    const selectedSet = new Set(selected);
    const matchingGovs = governorates.filter((item) => selectedSet.has(item.en));
    if (!matchingGovs.length) return [];
    const multiGov = matchingGovs.length > 1;
    return matchingGovs.flatMap((governorate) => governorate.districts.map((district) => {
      const key = `${governorate.en}::${district.en}`;
      const count = districtCounts[key] || 0;
      const lbl = multiGov
        ? `${label(district)} — ${label(governorate)} (${count})`
        : `${label(district)} (${count})`;
      return [key, lbl, count];
    })).sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1])).map(([value, name]) => [value, name]);
  };
  return {
    governorates: governorateOptions.map(([value, name]) => [value, name]),
    districts: districtOptions.map(([value, name]) => [value, name]),
    districtsFor,
  };
}

export function locationFields({ city = "", address = "", cityName = "city", addressName = "address" } = {}) {
  const id = `egypt-location-${++nextLocationId}`;
  const lang = currentLanguage();
  const tr = (text) => translateText(text, lang);
  return `<div class="egypt-location" data-egypt-location data-city-name="${esc(cityName)}" data-address-name="${esc(addressName)}"
      data-city-value="${esc(city)}" data-address-value="${esc(address)}">
    <div class="form-grid">
      <div class="field"><label for="${id}-governorate">${esc(tr("Governorate"))}</label><input id="${id}-governorate" type="text" data-governorate placeholder="${esc(tr("Search governorates"))}" autocomplete="off"></div>
      <div class="field"><label for="${id}-district">${esc(tr("District"))}</label><select id="${id}-district" data-district data-searchable="true" disabled><option value="">${esc(tr("Choose a governorate first"))}</option></select></div>
      <div class="field"><label for="${id}-area">${esc(tr("Locality / neighborhood"))}</label><select id="${id}-area" data-area data-searchable="true" disabled><option value="">${esc(tr("Choose a district first"))}</option></select></div>
      <div class="field"><label for="${id}-street">${esc(tr("Street, building, or additional address"))}</label><input id="${id}-street" data-street type="text" value="${esc(address)}" placeholder="${esc(tr("Optional address details"))}"></div>
    </div>
    <input type="hidden" name="${esc(cityName)}" data-city-value-input value="${esc(city)}">
    <input type="hidden" name="${esc(addressName)}" data-address-value-input value="${esc(address)}">
    <p class="muted small" data-location-hint>${esc(tr("Search in English or Arabic. Your last selected governorate is suggested for the next property."))}</p>
    <p class="notice hidden" data-location-error role="alert"></p>
  </div>`;
}

export async function mountEgyptLocationFields(root) {
  const widgets = [...root.querySelectorAll("[data-egypt-location]:not([data-mounted])")];
  if (!widgets.length) return;
  const [governorates, counts] = await Promise.all([loadLocations(), getPropertyFilterOptions().catch(() => ({}))]);
  const cityCounts = counts.city_counts || {};
  const districtCounts = counts.district_counts || {};
  widgets.forEach((widget) => {
    const governorateInput = widget.querySelector("[data-governorate]");
    const districtInput = widget.querySelector("[data-district]");
    const areaInput = widget.querySelector("[data-area]");
    const streetInput = widget.querySelector("[data-street]");
    const cityOutput = widget.querySelector("[data-city-value-input]");
    const addressOutput = widget.querySelector("[data-address-value-input]");
    const error = widget.querySelector("[data-location-error]");
    let activeGovernorate = null, activeDistrict = null;
    let activeDistricts = [];
    const governorateItems = governorates.map((item) => {
      const count = cityCounts[item.en] || 0;
      return { text: label(item), label: `${label(item)} (${count})`, search: `${item.en} ${item.local || ""}`, count };
    }).sort((a, b) => b.count - a.count || a.text.localeCompare(b.text));
    const savedGovernorate = localStorage.getItem(LAST_GOVERNORATE_KEY);
    const initialCity = widget.dataset.cityValue;
    const initialGovernorate = findLocation(initialCity, governorates)
      || (!initialCity ? governorates.find((item) => item.en === savedGovernorate) : null);

    const resetDistricts = () => {
      districtInput.innerHTML = '<option value="">Choose a district</option>';
      districtInput.disabled = !activeGovernorate;
      areaInput.innerHTML = '<option value="">Choose a locality / neighborhood</option>';
      areaInput.disabled = true;
      activeDistrict = null;
      activeDistricts = [];
    };
    const updateAddress = () => {
      const selectedArea = areaInput.value === "" ? null : activeDistrict?.areas[Number(areaInput.value)];
      const parts = [activeDistrict?.en, selectedArea?.en, streetInput.value.trim()]
        .filter(Boolean);
      addressOutput.value = parts.join(", ") || widget.dataset.addressValue;
    };
    const setGovernorate = (value, { keepDistrict = false, rewrite = true } = {}) => {
      activeGovernorate = findLocation(value, governorates) || null;
      cityOutput.value = activeGovernorate?.en || value.trim() || widget.dataset.cityValue;
      if (activeGovernorate) {
        if (rewrite) governorateInput.value = label(activeGovernorate);
        localStorage.setItem(LAST_GOVERNORATE_KEY, activeGovernorate.en);
      }
      if (!keepDistrict) resetDistricts();
      if (activeGovernorate) {
        activeDistricts = [...activeGovernorate.districts].sort((a, b) => {
          const aCount = districtCounts[`${activeGovernorate.en}::${a.en}`] || 0;
          const bCount = districtCounts[`${activeGovernorate.en}::${b.en}`] || 0;
          return bCount - aCount || label(a).localeCompare(label(b));
        });
        districtInput.innerHTML = '<option value="">Choose a district</option>' +
          activeDistricts.map((item, index) => {
            const count = districtCounts[`${activeGovernorate.en}::${item.en}`] || 0;
            return `<option value="${index}">${esc(label(item))} (${count})</option>`;
          }).join("");
        districtInput.disabled = false;
      }
      updateAddress();
    };
    const setDistrict = (index) => {
      activeDistrict = index === "" ? null : activeDistricts[Number(index)] || null;
      areaInput.innerHTML = '<option value="">Choose a locality / neighborhood</option>' +
        (activeDistrict?.areas || []).map((item, areaIndex) => `<option value="${areaIndex}">${esc(label(item))}</option>`).join("");
      areaInput.disabled = !activeDistrict || !activeDistrict.areas.length;
      updateAddress();
    };

    if (initialGovernorate) {
      governorateInput.value = label(initialGovernorate);
      setGovernorate(governorateInput.value);
      cityOutput.value = initialCity || initialGovernorate.en;
      streetInput.value = widget.dataset.addressValue;
      addressOutput.value = widget.dataset.addressValue;
    } else {
      governorateInput.value = initialCity;
    }

    combobox(governorateInput, { items: () => governorateItems, onSelect: (item) => setGovernorate(item.text) });
    governorateInput.addEventListener("change", () => setGovernorate(governorateInput.value));
    governorateInput.addEventListener("input", () => {
      const match = findLocation(governorateInput.value, governorates);
      if (match) {
        if (match !== activeGovernorate) setGovernorate(governorateInput.value, { rewrite: false });  // districts follow as soon as the name is complete
      } else {
        activeGovernorate = null;
        cityOutput.value = governorateInput.value.trim();
        resetDistricts();
        updateAddress();
      }
    });
    districtInput.addEventListener("change", () => setDistrict(districtInput.value));
    areaInput.addEventListener("change", updateAddress);
    streetInput.addEventListener("input", updateAddress);
    widget.dataset.mounted = "true";
    error.classList.add("hidden");
  });
  return governorates.length;
}

export function showLocationLoadError(root, error) {
  root.querySelectorAll("[data-egypt-location]").forEach((widget) => {
    const message = widget.querySelector("[data-location-error]");
    message.textContent = `Egypt location suggestions are unavailable: ${error.message}`;
    message.classList.remove("hidden");
    const governorate = widget.querySelector("[data-governorate]");
    const districtSelect = widget.querySelector("[data-district]");
    const areaSelect = widget.querySelector("[data-area]");
    const district = document.createElement("input");
    district.type = "text";
    district.dataset.district = "";
    district.placeholder = "Enter district";
    districtSelect.replaceWith(district);
    const area = document.createElement("input");
    area.type = "text";
    area.dataset.area = "";
    area.placeholder = "Enter locality or neighborhood";
    areaSelect.replaceWith(area);
    const street = widget.querySelector("[data-street]");
    const cityOutput = widget.querySelector("[data-city-value-input]");
    const addressOutput = widget.querySelector("[data-address-value-input]");
    const update = () => {
      cityOutput.value = governorate.value.trim();
      addressOutput.value = [district.value, area.value, street.value].map((value) => value.trim()).filter(Boolean).join(", ");
    };
    [governorate, district, area, street].forEach((input) => input.addEventListener("input", update));
  });
}

// One filter bar for every list. A page describes its controls; this draws them, keeps the values, shows each active
// filter as a chip that can be removed, and offers "Reset all". Nothing here is page-specific.
//   control: { key, label, type: "text" | "select" | "multiselect" | "multipills" | "combo" | "range" | "daterange" | "bool", options?: [[value, label]], minKey?, maxKey? }
export function mountFilters(host, controls, onChange, sortCtx = null, opts = {}) {
  const { maxInline = 4, inlineHostEl = null, initialParams = null } = opts || {};
  const state = {};
  const isMultiType = (c) => c && (c.type === "multiselect" || c.type === "multipills");
  const keysOf = (c) => (c.type === "range" || c.type === "daterange" ? [c.minKey || c.key + "_min", c.maxKey || c.key + "_max"] : [c.key]);
  const change = debounce(() => onChange(), 300);
  const optionsOf = (c) => (typeof c.options === "function" ? c.options(state) : c.options || []);
  const val = (k) => state[k] ?? "";
  const arrVal = (k) => {
    const v = state[k];
    if (Array.isArray(v)) return v.filter((x) => x !== "" && x != null).map(String);
    return v !== "" && v != null ? [String(v)] : [];
  };
  const hasVal = (k) => {
    const v = state[k];
    return Array.isArray(v) ? v.length > 0 : (v !== "" && v != null);
  };

  let primaryControls = [];
  let secondaryControls = [];
  let pickers = [];
  let secondaryExpanded = false;

  const repartition = () => {
    const part = partitionFilterControls(controls, maxInline);
    primaryControls = part.primary;
    secondaryControls = part.secondary;
  };
  repartition();

  const destroyPickers = () => {
    pickers.forEach((p) => p.destroy?.());
    pickers = [];
    closeFloatingMenus();
  };

  function hydrateFromParams(paramsInput) {
    Object.keys(state).forEach((k) => delete state[k]);
    if (!paramsInput) return;
    const rawMap = new Map();
    const pushRaw = (k, v) => {
      if (v === "" || v == null) return;
      const list = rawMap.get(k) || [];
      if (Array.isArray(v)) {
        v.forEach((item) => { if (item !== "" && item != null) list.push(String(item)); });
      } else {
        list.push(String(v));
      }
      rawMap.set(k, list);
    };
    if (paramsInput instanceof URLSearchParams) {
      for (const [k, v] of paramsInput.entries()) pushRaw(k, v);
    } else if (typeof paramsInput === "object") {
      for (const [k, v] of Object.entries(paramsInput)) pushRaw(k, v);
    }
    const ordered = [
      ...controls.filter((c) => !c.dependsOn),
      ...controls.filter((c) => Boolean(c.dependsOn)),
    ];
    for (const c of ordered) {
      if (c.type === "range" || c.type === "daterange") {
        for (const k of keysOf(c)) {
          const rawList = rawMap.get(k);
          if (rawList?.length) {
            const value = rawList[rawList.length - 1];
            state[k] = c.formatThousands ? (parseFormattedNumber(value) ?? "") : value;
          }
        }
        continue;
      }
      const rawList = rawMap.get(c.key);
      if (!rawList?.length) continue;
      if (isMultiType(c)) {
        const optList = optionsOf(c);
        const expanded = rawList.flatMap((item) => String(item).split(",").map((s) => s.trim()).filter(Boolean));
        const resolved = [];
        const seen = new Set();
        for (const raw of expanded) {
          const low = raw.toLowerCase();
          const hit = optList.find(([v, l]) => String(v) === raw || String(v).toLowerCase() === low || String(l ?? "").toLowerCase() === low);
          const finalVal = hit ? String(hit[0]) : raw;
          if (!seen.has(finalVal)) {
            seen.add(finalVal);
            resolved.push(finalVal);
          }
        }
        if (resolved.length) state[c.key] = resolved;
        continue;
      }
      const raw = rawList[rawList.length - 1];
      if (c.type === "bool") {
        const low = raw.toLowerCase();
        if (low === "true" || low === "1") state[c.key] = "true";
        else if (low === "false" || low === "0") state[c.key] = "false";
      } else if (c.type === "select" || c.type === "combo") {
        const optList = optionsOf(c);
        const low = raw.toLowerCase();
        const hit = optList.find(([v, l]) => String(v) === raw || String(v).toLowerCase() === low || String(l ?? "").toLowerCase() === low);
        state[c.key] = hit ? String(hit[0]) : raw;
      } else {
        state[c.key] = raw;
      }
    }
  }

  if (initialParams) hydrateFromParams(initialParams);

  const fieldHtml = (c, compactInline = false) => {
    const [key] = keysOf(c);
    const id = `filter-${host.id || "list"}-${key.replace(/\W/g, "_")}`;
    const lang = currentLanguage();
    const labelTr = localizeFieldLabel(c.label, lang);
    if (compactInline) {
      return `<div class="field dt-inline-field" data-field="${esc(c.key)}" data-inline="1" data-type="${esc(c.type)}">${control(c, id, true)}</div>`;
    }
    const isPriv = Boolean(c.private);
    const lockHtml = isPriv ? iconMarkup("lock", { className: "m-icon flt-lock-icon" }) : "";
    return `<div class="field${isPriv ? " is-private" : ""}" data-field="${esc(c.key)}" data-type="${esc(c.type)}"${isPriv ? ' data-private="1"' : ""}><label for="${id}" dir="auto">${lockHtml}<span class="flt-label-text">${esc(labelTr)}</span></label>${control(c, id, false)}</div>`;
  };

  function multiTriggerSummary(c, compactInline) {
    const lang = currentLanguage();
    const labelTr = localizeFieldLabel(c.label, lang);
    const selected = arrVal(c.key);
    const optsList = optionsOf(c);
    if (!selected.length) {
      return {
        text: c.emptyLabel ? translateText(c.emptyLabel, lang) : (compactInline ? labelTr : translateText("Any", lang)),
        count: 0,
      };
    }
    if (selected.length === 1) {
      const hit = optsList.find(([v]) => String(v) === selected[0]);
      return { text: translateText(String(hit ? hit[1] : selected[0]), lang), count: 1 };
    }
    const firstHit = optsList.find(([v]) => String(v) === selected[0]);
    const firstLbl = translateText(String(firstHit ? firstHit[1] : selected[0]), lang);
    return {
      text: compactInline ? `${labelTr} (${selected.length})` : `${firstLbl} +${selected.length - 1}`,
      count: selected.length,
    };
  }

  function control(c, id, compactInline = false) {
    const [a, b] = keysOf(c);
    const lang = currentLanguage(), isAr = lang === "ar";
    const labelTr = localizeFieldLabel(c.label, lang);
    const searchPh = compactInline ? labelTr : placeholderForFilter(c, labelTr, lang);
    if (c.type === "daterange") {
      return `<div class="drp-slot" data-drp-key="${esc(c.key)}" data-drp-id="${esc(id)}" data-drp-compact="${compactInline ? "1" : "0"}"></div>`;
    }
    if (c.type === "multiselect") {
      const summary = multiTriggerSummary(c, compactInline);
      return `<button type="button" id="${id}" class="mm-ms-dd-btn${summary.count ? " is-active" : " is-placeholder"}${compactInline ? " is-compact" : ""}" data-ms-trigger="${esc(c.key)}" data-compact="${compactInline ? "1" : "0"}" aria-haspopup="listbox" aria-expanded="false" aria-label="${esc(labelTr)}">
        <span class="mm-ms-dd-label">${esc(summary.text)}</span>
        ${summary.count > 1 ? `<span class="mm-ms-dd-count">${summary.count}</span>` : ""}
        ${iconMarkup("chevronDown", { className: "m-icon mm-ms-dd-chev" })}
      </button>`;
    }
    if (c.type === "multipills") {
      const optsList = optionsOf(c);
      const selSet = new Set(arrVal(a));
      return `<div id="${id}" class="mm-filter-pills${compactInline ? " is-compact" : ""}" data-mp-group="${esc(c.key)}" role="group" aria-label="${esc(labelTr)}">
        ${optsList.map(([v, l]) => {
          const active = selSet.has(String(v));
          return `<button type="button" class="mm-filter-pill${active ? " is-active" : ""}" data-mp-val="${esc(v)}" aria-pressed="${active ? "true" : "false"}">${esc(translateText(String(l), lang))}</button>`;
        }).join("")}
      </div>`;
    }
    if (c.type === "combo") {
      const current = optionsOf(c).find(([v]) => String(v) === val(a))?.[1] ?? "";
      return `<input id="${id}" type="text" data-combo="${esc(c.key)}" value="${esc(translateText(current, lang))}" placeholder="${esc(searchPh)}" aria-label="${esc(labelTr)}" autocomplete="off">`;
    }
    if (c.searchable) {
      return `<input id="${id}" type="search" data-k="${esc(a)}" data-searchable-combo="${esc(c.key)}" value="${esc(val(a))}" placeholder="${esc(searchPh)}" aria-label="${esc(labelTr)}" autocomplete="off">`;
    }
    if (c.type === "select" || c.type === "bool") {
      const optsList = c.type === "bool" ? [["true", "Yes"], ["false", "No"]] : optionsOf(c);
      const searchAttr = c.key === "district" || optsList.length >= 6 ? ' data-searchable="true"' : "";
      const emptyText = c.emptyLabel ? translateText(c.emptyLabel, lang) : (compactInline ? labelTr : translateText("Any", lang));
      return `<select id="${id}" data-k="${esc(a)}" aria-label="${esc(labelTr)}"${searchAttr}><option value="">${esc(emptyText)}</option>${optsList.map(([v, l]) => `<option value="${esc(v)}" ${val(a) === String(v) ? "selected" : ""}>${esc(translateText(String(l), lang))}</option>`).join("")}</select>`;
    }
    if (c.type === "range") {
      const fromPh = translateText("From", lang), toPh = translateText("To", lang);
      const fromAria = isAr ? `${labelTr} من` : `${labelTr} from`;
      const toAria = isAr ? `${labelTr} إلى` : `${labelTr} to`;
      const thousands = c.formatThousands ? ' data-thousands inputmode="decimal"' : ' inputmode="decimal"';
      const inputType = c.formatThousands ? "text" : "number";
      const formatValue = (value) => c.formatThousands ? formatThousands(value) : value;
      return `<div class="pair"><input id="${id}" type="${inputType}"${thousands} data-k="${esc(a)}" value="${esc(formatValue(val(a)))}" placeholder="${esc(fromPh)}" aria-label="${esc(fromAria)}"><input id="${id}-to" type="${inputType}"${thousands} data-k="${esc(b)}" value="${esc(formatValue(val(b)))}" placeholder="${esc(toPh)}" aria-label="${esc(toAria)}"></div>`;
    }
    return `<input id="${id}" type="search" data-k="${esc(a)}" value="${esc(val(a))}" placeholder="${esc(searchPh)}" aria-label="${esc(labelTr)}">`;
  }

  function updateStandaloneMoreBtn() {
    const btn = host.querySelector("[data-more-filters-toggle]");
    if (!btn) return;
    const lang = currentLanguage();
    const secCount = secondaryControls.filter((c) => keysOf(c).some((k) => hasVal(k))).length;
    btn.setAttribute("aria-expanded", secondaryExpanded ? "true" : "false");
    btn.classList.toggle("is-expanded", Boolean(secondaryExpanded));
    btn.classList.toggle("is-active", secCount > 0);
    btn.replaceChildren(
      createIcon("sliders", { className: "m-icon" }),
      document.createTextNode(translateText("More Filters", lang)),
    );
    if (secCount > 0) {
      const dot = document.createElement("span");
      dot.className = "m-filter-count-dot";
      dot.textContent = String(secCount);
      btn.appendChild(dot);
    }
    btn.appendChild(createIcon("chevronDown", { className: "m-icon dt-more-chev" }));
  }

  function renderControlCollection(list, gridClass = "filter-grid") {
    const hasSections = list.some((c) => Boolean(c.section || c.private));
    if (!hasSections) {
      return `<div class="${gridClass}">${list.map((c) => fieldHtml(c, false)).join("")}</div>`;
    }
    const lang = currentLanguage();
    const buckets = new Map();
    for (const c of list) {
      const secId = c.private ? "private" : (c.section || "other");
      if (!buckets.has(secId)) buckets.set(secId, []);
      buckets.get(secId).push(c);
    }
    const rendered = [];
    for (const sec of FILTER_SECTIONS) {
      const items = buckets.get(sec.id);
      if (!items?.length) continue;
      const heading = translateText(sec.label, lang);
      const lockIcon = sec.isPrivate ? iconMarkup("lock", { className: "m-icon flt-section-lock" }) : "";
      rendered.push(`<section class="flt-section${sec.isPrivate ? " is-private-section" : ""}" data-filter-section="${esc(sec.id)}">
        <div class="flt-section-head">
          <h4 class="flt-section-title">${lockIcon}<span>${esc(heading)}</span></h4>
        </div>
        <div class="flt-section-grid ${gridClass}">${items.map((c) => fieldHtml(c, false)).join("")}</div>
      </section>`);
      buckets.delete(sec.id);
    }
    for (const [secId, items] of buckets.entries()) {
      if (!items?.length) continue;
      rendered.push(`<section class="flt-section" data-filter-section="${esc(secId)}">
        <div class="flt-section-head"><h4 class="flt-section-title"><span>${esc(translateText(secId, lang))}</span></h4></div>
        <div class="flt-section-grid ${gridClass}">${items.map((c) => fieldHtml(c, false)).join("")}</div>
      </section>`);
    }
    return `<div class="flt-sections">${rendered.join("")}</div>`;
  }

  function draw() {
    destroyPickers();
    if (inlineHostEl) {
      inlineHostEl.innerHTML = primaryControls.length
        ? `<div class="dt-inline-controls">${primaryControls.map((c) => fieldHtml(c, true)).join("")}</div>`
        : "";
      inlineHostEl.hidden = primaryControls.length === 0;
      host.innerHTML = `${renderControlCollection(secondaryControls, "filter-grid dt-drawer-grid")}<div class="chips" id="chips"></div>`;
      bind(inlineHostEl);
      bind(host);
    } else if (secondaryControls.length > 0) {
      host.innerHTML = `<div class="filter-grid is-inline-cap">${primaryControls.map((c) => fieldHtml(c, false)).join("")}</div>
        <div class="filter-more-row"><button type="button" class="dt-more-filters-btn filter-more-btn" data-more-filters-toggle aria-expanded="${secondaryExpanded ? "true" : "false"}"></button></div>
        <div class="filter-secondary-panel" data-secondary-panel${secondaryExpanded ? "" : " hidden"}>${renderControlCollection(secondaryControls, "filter-grid")}</div>
        <div class="chips" id="chips"></div>`;
      updateStandaloneMoreBtn();
      bind(host);
    } else {
      host.innerHTML = `${renderControlCollection(controls, "filter-grid")}<div class="chips" id="chips"></div>`;
      bind(host);
    }
    chips();
  }

  function refreshMultiTrigger(btn, c) {
    if (!btn) return;
    const summary = multiTriggerSummary(c, btn.dataset.compact === "1");
    btn.classList.toggle("is-active", summary.count > 0);
    btn.classList.toggle("is-placeholder", summary.count === 0);
    btn.innerHTML = `<span class="mm-ms-dd-label">${esc(summary.text)}</span>${summary.count > 1 ? `<span class="mm-ms-dd-count">${summary.count}</span>` : ""}${iconMarkup("chevronDown", { className: "m-icon mm-ms-dd-chev" })}`;
  }

  function bindMultiSelect(triggerBtn) {
    const c = controls.find((x) => x.key === triggerBtn.dataset.msTrigger);
    if (!c) return;
    triggerBtn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const existing = document.querySelector(`.mm-ms-dd-menu[data-ms-menu="${CSS.escape(c.key)}"]`);
      if (existing) {
        closeFloatingMenus();
        triggerBtn.setAttribute("aria-expanded", "false");
        return;
      }
      closeFloatingMenus();
      const lang = currentLanguage(), isAr = lang === "ar";
      const allOpts = optionsOf(c).map(([v, l]) => ({
        value: String(v),
        label: translateText(String(l), lang),
        rawLabel: String(l),
      }));
      const menu = document.createElement("div");
      menu.className = "mm-floating-menu mm-ms-dd-menu";
      menu.dataset.msMenu = c.key;
      menu.setAttribute("role", "listbox");
      menu.setAttribute("aria-multiselectable", "true");

      let query = "";
      const showSearch = allOpts.length >= 6 || c.searchable === true;
      menu.innerHTML = `${showSearch ? `<div class="mm-ms-dd-search-wrap"><input type="search" class="mm-ms-dd-search" placeholder="${esc(isAr ? "بحث..." : "Search...")}" autocomplete="off"></div>` : ""}
        <div class="mm-ms-dd-head">
          <button type="button" class="linkish small" data-ms-all>${esc(isAr ? "تحديد الكل" : "Select all")}</button>
          <button type="button" class="linkish small" data-ms-clear>${esc(isAr ? "مسح" : "Clear")}</button>
        </div>
        <div class="mm-ms-dd-list" data-menu-scroll></div>`;

      const listEl = menu.querySelector(".mm-ms-dd-list");
      const searchInput = menu.querySelector(".mm-ms-dd-search");

      const visibleOpts = () => {
        const q = query.trim().toLowerCase();
        if (!q) return allOpts;
        return allOpts.filter((o) => o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q) || o.rawLabel.toLowerCase().includes(q));
      };

      const commitMulti = (nextArr) => {
        if (nextArr.length) state[c.key] = nextArr;
        else delete state[c.key];
        refreshMultiTrigger(triggerBtn, c);
        refreshDependents(c.key);
        chips();
        change.cancel();
        onChange();
      };

      const renderOptions = () => {
        const selSet = new Set(arrVal(c.key));
        const items = visibleOpts();
        if (!items.length) {
          listEl.innerHTML = `<div class="mm-ms-dd-empty muted small">${esc(isAr ? "لا توجد نتائج" : "No options")}</div>`;
          return;
        }
        listEl.innerHTML = items.map((o) => {
          const checked = selSet.has(o.value);
          return `<label class="mm-ms-dd-opt${checked ? " is-checked" : ""}" role="option" aria-selected="${checked ? "true" : "false"}">
            <input type="checkbox" value="${esc(o.value)}"${checked ? " checked" : ""}>
            <span>${esc(o.label)}</span>
          </label>`;
        }).join("");
      };

      listEl.addEventListener("change", (e) => {
        const cb = e.target.closest('input[type="checkbox"]');
        if (!cb) return;
        const cur = new Set(arrVal(c.key));
        if (cb.checked) cur.add(cb.value);
        else cur.delete(cb.value);
        commitMulti([...cur]);
        cb.closest(".mm-ms-dd-opt")?.classList.toggle("is-checked", cb.checked);
        cb.closest(".mm-ms-dd-opt")?.setAttribute("aria-selected", cb.checked ? "true" : "false");
      });

      menu.querySelector("[data-ms-all]")?.addEventListener("click", (e) => {
        e.stopPropagation();
        const cur = new Set(arrVal(c.key));
        visibleOpts().forEach((o) => cur.add(o.value));
        commitMulti([...cur]);
        renderOptions();
      });

      menu.querySelector("[data-ms-clear]")?.addEventListener("click", (e) => {
        e.stopPropagation();
        commitMulti([]);
        renderOptions();
      });

      searchInput?.addEventListener("input", () => {
        query = searchInput.value;
        renderOptions();
      });
      menu.addEventListener("click", (e) => e.stopPropagation());

      renderOptions();
      const rect = triggerBtn.getBoundingClientRect();
      positionFloatingMenu(triggerBtn, menu, { minWidth: Math.max(240, Math.round(rect.width)), maxWidth: 360 });
      triggerBtn.setAttribute("aria-expanded", "true");
      triggerBtn.classList.add("is-open");

      let closed = false;
      let unregister = () => {};
      const closeMenu = ({ focusTrigger = false } = {}) => {
        if (closed) return;
        closed = true;
        unregister();
        document.removeEventListener("pointerdown", onOutside, true);
        document.removeEventListener("keydown", onKeydown, true);
        window.removeEventListener("resize", onReposition);
        window.removeEventListener("scroll", onReposition, true);
        window.removeEventListener("mm:before-route-leave", onRouteLeave);
        menu.remove();
        triggerBtn.setAttribute("aria-expanded", "false");
        triggerBtn.classList.remove("is-open");
        if (focusTrigger && triggerBtn.isConnected) triggerBtn.focus();
      };
      const onOutside = (e) => {
        if (menu.contains(e.target) || triggerBtn.contains(e.target)) return;
        closeMenu();
      };
      const onKeydown = (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeMenu({ focusTrigger: true });
        }
      };
      const onReposition = (e) => {
        if (e?.type === "scroll" && menu.contains(e.target)) return;
        if (!triggerBtn.isConnected) return closeMenu();
        const r = triggerBtn.getBoundingClientRect();
        positionFloatingMenu(triggerBtn, menu, { minWidth: Math.max(240, Math.round(r.width)), maxWidth: 360 });
      };
      const onRouteLeave = () => closeMenu();

      unregister = registerFloatingMenu(() => closeMenu());
      document.addEventListener("pointerdown", onOutside, true);
      document.addEventListener("keydown", onKeydown, true);
      window.addEventListener("resize", onReposition);
      window.addEventListener("scroll", onReposition, true);
      window.addEventListener("mm:before-route-leave", onRouteLeave);
      searchInput?.focus();
    };
  }

  function bindMultiPills(groupEl) {
    const c = controls.find((x) => x.key === groupEl.dataset.mpGroup);
    if (!c) return;
    groupEl.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-mp-val]");
      if (!btn) return;
      const v = btn.dataset.mpVal;
      const cur = new Set(arrVal(c.key));
      if (cur.has(v)) cur.delete(v);
      else cur.add(v);
      const next = [...cur];
      if (next.length) state[c.key] = next;
      else delete state[c.key];
      const active = cur.has(v);
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
      refreshDependents(c.key);
      chips();
      change.cancel();
      onChange();
    });
  }

  function bind(root) {
    if (!root) return;
    root.querySelectorAll("[data-k]").forEach((n) => {
      const commitVal = () => {
        state[n.dataset.k] = n.hasAttribute("data-thousands")
          ? (parseFormattedNumber(n.value) ?? "")
          : n.value;
        refreshDependents(n.dataset.k);
        chips();
      };
      if (n.hasAttribute("data-thousands")) bindThousandsInput(n);
      if (n.tagName === "SELECT") {
        n.onchange = () => { commitVal(); change.cancel(); onChange(); };
      } else {
        n.oninput = () => { commitVal(); change(); };
        n.onchange = () => { commitVal(); change.cancel(); onChange(); };
      }
    });

    root.querySelectorAll("[data-ms-trigger]").forEach(bindMultiSelect);
    root.querySelectorAll("[data-mp-group]").forEach(bindMultiPills);

    root.querySelectorAll(".drp-slot[data-drp-key]").forEach((slot) => {
      const c = controls.find((x) => x.key === slot.dataset.drpKey);
      if (!c) return;
      const [minKey, maxKey] = keysOf(c);
      const picker = createDateRangePicker({
        id: slot.dataset.drpId || "",
        label: localizeFieldLabel(c.label, currentLanguage()),
        emptyLabel: slot.dataset.drpCompact === "1" ? "" : "Select date range",
        from: val(minKey),
        to: val(maxKey),
        compact: slot.dataset.drpCompact === "1",
        onChange: ({ from, to }) => {
          if (from) state[minKey] = from; else delete state[minKey];
          if (to) state[maxKey] = to; else delete state[maxKey];
          refreshDependents(c.key);
          chips();
          change.cancel();
          onChange();
        },
      });
      slot.replaceChildren(picker.el);
      pickers.push(picker);
    });

    root.querySelectorAll("[data-searchable-combo]").forEach((inputEl) => {
      const c = controls.find((x) => x.key === inputEl.dataset.searchableCombo);
      if (!c) return;
      combobox(inputEl, {
        items: () => optionsOf(c).map(([value, lbl]) => ({ value, text: String(value), label: lbl || String(value) })),
        onSelect: (item) => {
          state[inputEl.dataset.k] = item.value;
          refreshDependents(inputEl.dataset.k);
          chips();
          change.cancel();
          onChange();
        },
      });
    });

    root.querySelectorAll("[data-combo]").forEach(bindCombo);
    const moreToggle = root.querySelector("[data-more-filters-toggle]");
    if (moreToggle) {
      moreToggle.onclick = () => {
        secondaryExpanded = !secondaryExpanded;
        const secPanel = host.querySelector("[data-secondary-panel]");
        if (secPanel) secPanel.hidden = !secondaryExpanded;
        moreToggle.setAttribute("aria-expanded", secondaryExpanded ? "true" : "false");
        moreToggle.classList.toggle("is-expanded", secondaryExpanded);
      };
    }
    upgradeSelects(root);
  }

  // A combo stores the chosen option's value, not the text typed, so half-typed words never filter the list.
  function bindCombo(input) {
    const c = controls.find((x) => x.key === input.dataset.combo);
    if (!c) return;
    const shown = () => translateText(optionsOf(c).find(([v]) => String(v) === val(c.key))?.[1] ?? "", currentLanguage());
    const choose = (value) => {
      if (value) state[c.key] = value; else delete state[c.key];
      refreshDependents(c.key);
      chips();
      change.cancel();
      onChange();
    };
    combobox(input, {
      items: () => optionsOf(c).map(([value, lbl]) => ({ value, text: translateText(lbl, currentLanguage()), label: translateText(lbl, currentLanguage()) })),
      onSelect: (item) => choose(item.value),
    });
    input.addEventListener("input", () => { if (!input.value.trim() && state[c.key]) choose(""); });
    input.addEventListener("blur", () => { input.value = shown(); });
  }

  // A control with dependsOn updates its valid options whenever its parent changes (retaining still-valid selections).
  function refreshDependents(parentKey) {
    controls.filter((c) => c.dependsOn === parentKey).forEach((c) => {
      if (isMultiType(c)) {
        const validSet = new Set(optionsOf(c).map(([v]) => String(v)));
        const kept = arrVal(c.key).filter((v) => validSet.has(v));
        if (kept.length) state[c.key] = kept;
        else delete state[c.key];
      } else {
        keysOf(c).forEach((k) => delete state[k]);
      }
      const sel = `[data-field="${CSS.escape(c.key)}"]`;
      const old = inlineHostEl?.querySelector(sel) || host.querySelector(sel);
      if (!old) return;
      const wasInline = old.dataset.inline === "1";
      const wrap = document.createElement("div");
      wrap.innerHTML = fieldHtml(c, wasInline);
      const nextEl = wrap.firstElementChild;
      if (!nextEl) return;
      old.replaceWith(nextEl);
      bind(nextEl);
    });
  }

  function chips() {
    const out = [];
    const lang = currentLanguage(), isAr = lang === "ar";
    for (const c of controls) {
      const labelTr = localizeFieldLabel(c.label, lang);
      if (isMultiType(c)) {
        const selected = arrVal(c.key);
        const optsList = optionsOf(c);
        for (const sv of selected) {
          const hit = optsList.find(([v]) => String(v) === sv);
          const shown = translateText(String(hit ? hit[1] : sv), lang);
          out.push(`<button type="button" class="chip" data-clear="${esc(c.key)}" data-clear-val="${esc(sv)}">${esc(labelTr)}: ${esc(shown)} &times;</button>`);
        }
        continue;
      }
      const keys = keysOf(c), vals = keys.map(val);
      if (vals.some((v) => v !== "")) {
        const rawShown = keys.length === 2 ? `${vals[0] || "…"} – ${vals[1] || "…"}` : (c.type === "bool" ? (vals[0] === "true" ? "Yes" : "No") : (optionsOf(c).find(([v]) => String(v) === vals[0])?.[1] ?? vals[0]));
        const shown = keys.length === 2 ? rawShown : translateText(String(rawShown), lang);
        out.push(`<button type="button" class="chip" data-clear="${esc(c.key)}">${esc(labelTr)}: ${esc(shown)} &times;</button>`);
      }
    }
    const sorts = sortCtx?.q?.sorts || [];
    sorts.forEach((s, i) => {
      const lbl = translateText(sortCtx.labels?.[s.col] || s.col, lang);
      const prefix = sorts.length > 1 ? (isAr ? `ترتيب ${i + 1}` : `Sort ${i + 1}`) : translateText("Sort", lang);
      out.push(`<button type="button" class="chip" data-clear-sort="${esc(s.col)}">${esc(prefix)}: ${esc(lbl)} ${s.dir === "asc" ? "&uarr;" : "&darr;"} &times;</button>`);
    });
    const box = host.querySelector("#chips");
    if (box) {
      box.innerHTML = out.length ? out.join("") + `<button type="button" class="linkish small" data-reset>${esc(translateText("Reset all", lang))}</button>` : "";
      box.onclick = (e) => {
        const one = e.target.closest("[data-clear]");
        const oneSort = e.target.closest("[data-clear-sort]");
        const all = e.target.closest("[data-reset]");
        if (one) {
          const ctrl = controls.find((c) => c.key === one.dataset.clear);
          if (ctrl && isMultiType(ctrl) && one.dataset.clearVal != null) {
            const next = arrVal(ctrl.key).filter((v) => v !== one.dataset.clearVal);
            if (next.length) state[ctrl.key] = next;
            else delete state[ctrl.key];
          } else if (ctrl) {
            keysOf(ctrl).forEach((k) => delete state[k]);
          }
        }
        if (oneSort && sortCtx?.q?.sorts) sortCtx.q.sorts = sortCtx.q.sorts.filter((s) => s.col !== oneSort.dataset.clearSort);
        if (all) {
          Object.keys(state).forEach((k) => delete state[k]);
          if (sortCtx?.q) sortCtx.q.sorts = [];
        }
        if (one || oneSort || all) {
          change.cancel();
          draw();
          onChange();
        }
      };
    }
    updateStandaloneMoreBtn();
    host.dispatchEvent(new CustomEvent("mm:filters-updated"));
  }

  const getCounts = () => {
    const isAct = (c) => keysOf(c).some((k) => hasVal(k));
    const primary = primaryControls.filter(isAct).length;
    const secondary = secondaryControls.filter(isAct).length;
    return { primary, secondary, total: primary + secondary };
  };

  draw();

  return {
    params() {
      const p = new URLSearchParams();
      Object.entries(state).forEach(([k, v]) => {
        if (Array.isArray(v)) {
          v.forEach((item) => { if (item !== "" && item != null) p.append(k, String(item)); });
        } else if (v !== "" && v != null) {
          p.set(k, String(v));
        }
      });
      return p;
    },
    getCounts,
    hasSecondary: () => secondaryControls.length > 0,
    setParams(nextParams, { silent = false } = {}) {
      change.cancel();
      hydrateFromParams(nextParams);
      draw();
      if (!silent) onChange();
    },
    clearAll({ silent = false } = {}) {
      change.cancel();
      Object.keys(state).forEach((k) => delete state[k]);
      if (sortCtx?.q) sortCtx.q.sorts = [];
      draw();
      if (!silent) onChange();
    },
    refreshChips: chips,
    // rebuild with a fresh control list (e.g. a custom field was added or deleted); filters on fields that no longer exist are dropped
    rebuild(next) {
      controls = next;
      repartition();
      const live = new Set(next.flatMap(keysOf));
      Object.keys(state).forEach((k) => { if (!live.has(k)) delete state[k]; });
      draw();
    },
    destroy() {
      change.cancel();
      destroyPickers();
    },
  };
}

// The permanent property filters, then one control per live custom field (deleted or archived fields never appear).
export async function propertyControls({ custom = true, status = false } = {}) {
  const [opt, fields] = await Promise.all([getPropertyFilterOptions(), getFields({ scope: HQ_PROPERTY_SCOPE }).catch(() => ({ fields: [], core_fields: [] }))]);
  const coreList = Array.isArray(fields?.core_fields) ? fields.core_fields : [];
  const coreActive = (key) => {
    if (!coreList.length) return true;
    const found = coreList.find((cf) => cf.key === key);
    return Boolean(found && found.active !== false);
  };
  const coreLabel = (key, fallback) => coreList.find((cf) => cf.key === key)?.label || fallback;
  const pair = (a) => a.map((v) => [v, v]);
  const basePropertyTypes = [
    ["apartment", "Apartment"],
    ["house", "House"],
    ["basement", "Basement"],
    ["studio", "Studio"],
    ["office", "Administrative office"],
    ["villa", "Villa"],
    ["duplex", "Duplex"],
    ["penthouse", "Penthouse"],
    ["chalet", "Chalet"],
    ["townhouse", "Townhouse"],
    ["twin_house", "Twin house"],
    ["commercial", "Commercial shop"],
    ["clinic", "Clinic"],
    ["building", "Building"],
    ["land", "Land"],
    ["warehouse", "Warehouse"],
  ];
  const seenPtypes = new Set(basePropertyTypes.map(([val]) => val.toLowerCase()));
  const extraPtypes = (Array.isArray(opt.property_types) ? opt.property_types : [])
    .filter((pt) => pt && !seenPtypes.has(String(pt).trim().toLowerCase()))
    .map((pt) => [pt, pt]);
  const customPtypes = (coreList.find((cf) => cf.key === "property_type")?.options || [])
    .filter((pt) => pt && !seenPtypes.has(String(pt).trim().toLowerCase()) && !extraPtypes.some(([v]) => String(v).toLowerCase() === String(pt).trim().toLowerCase()))
    .map((pt) => [pt, pt]);
  const propertyTypeOptions = [...basePropertyTypes, ...customPtypes, ...extraPtypes];
  const locations = await countedLocationFilters(opt);

  // Strictly 4 primary controls inline above the table; remaining filters grouped cleanly into sections
  const fixed = [
    ...(status ? [{ key: "status", label: "Status", type: "multiselect", primary: true, section: "basics", options: [["draft", "Draft"], ["published", "Published"], ["unpublished", "Unpublished"]] }] : []),
    ...(coreActive("city") ? [{ key: "city", label: "Governorate", type: "multiselect", primary: true, section: "basics", options: locations.governorates }] : []),
    ...(coreActive("property_type") ? [{ key: "property_type", label: coreLabel("property_type", "Type"), type: "multiselect", primary: true, section: "basics", options: propertyTypeOptions }] : []),
    ...(!status && coreActive("availability") ? [{ key: "availability", label: coreLabel("availability", "Availability"), type: "multiselect", primary: true, section: "basics", options: pair(opt.availability) }] : []),
    { key: "date", label: "Date added", type: "daterange", minKey: "date_from", maxKey: "date_to", primary: true, section: "workflow" },
    ...(coreActive("title") ? [{ key: "title", label: coreLabel("title", "Title"), type: "text", primary: false, section: "basics" }] : []),
    ...(coreActive("city") ? [{ key: "district", label: "District", type: "multiselect", primary: false, section: "basics", dependsOn: "city", options: (filters) => locations.districtsFor(filters.city) }] : []),
    ...(status && coreActive("availability") ? [{ key: "availability", label: coreLabel("availability", "Availability"), type: "multipills", primary: false, section: "basics", options: pair(opt.availability) }] : []),
    ...(coreActive("price") ? [{ key: "price", label: coreLabel("price", "Price"), type: "range", minKey: "min_price", maxKey: "max_price", formatThousands: true, primary: false, section: "pricing" }] : []),
    { key: "assigned", label: "Assigned", type: "select", primary: false, section: "workflow", options: [["assigned", "Assigned"], ["unassigned", "Not assigned"]] },
    ...(Array.isArray(opt.assigned_agents) && opt.assigned_agents.length ? [{ key: "assigned_agent", label: "Assigned agent", type: "multiselect", primary: false, section: "workflow", options: opt.assigned_agents.map((a) => [a.code, a.name]) }] : []),
  ];

  const reserved = new Set([
    "sort", "dir", "page", "per_page", "q",
    ...fixed.flatMap((f) => [f.key, ...(f.type === "range" || f.type === "daterange"
      ? [f.minKey || f.key + "_min", f.maxKey || f.key + "_max"] : [])]),
  ]);
  const dyn = custom ? (fields.fields || []).filter((f) => !reserved.has(f.key)).map((f) => {
    const t = f.data_type;
    const isPrivate = Boolean(f.private);
    const section = inferCustomFieldSection(f);
    if (t === "number" || t === "currency") return { key: f.key, label: f.label, type: "range", dataType: t, formatThousands: t === "currency", private: isPrivate, section, primary: false };
    if (t === "date") return { key: f.key, label: f.label, type: "daterange", dataType: t, private: isPrivate, section, primary: false };
    if (t === "boolean") return { key: f.key, label: f.label, type: "bool", dataType: t, private: isPrivate, section, primary: false };
    if (t === "select" || t === "multiselect") return { key: f.key, label: f.label, type: "multiselect", dataType: t, private: isPrivate, section, primary: false, options: (f.options || []).map((o) => [o, o]) };
    return { key: f.key, label: f.label, type: "text", dataType: t, private: isPrivate, section, primary: false };
  }) : [];
  return [...fixed, ...dyn];
}
