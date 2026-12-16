import { api, esc, debounce } from "./api.js";
import { positionFloatingMenu, closeFloatingMenus, upgradeSelects } from "./ui.js";
import { currentLanguage, translateText } from "./i18n.js";

const HQ_PROPERTY_SCOPE = "AAA";
const LAST_GOVERNORATE_KEY = "mm.last-egypt-governorate";
let locationsPromise;
let nextLocationId = 0;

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
      governorateOptions.push([city, `${city} (${count})`, count]);
    }
  }
  governorateOptions.sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
  const districtOptions = governorates.flatMap((governorate) => governorate.districts.map((district) => {
    const key = `${governorate.en}::${district.en}`;
    const count = districtCounts[key] || 0;
    return [key, `${label(district)} — ${label(governorate)} (${count})`, count];
  })).sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
  // Districts of one governorate (by its English name); every district while none is chosen.
  const districtsFor = (city) => {
    if (!city) return districtOptions.map(([value, name]) => [value, name]);
    const governorate = governorates.find((item) => item.en === city);
    if (!governorate) return [];
    return governorate.districts.map((district) => {
      const key = `${governorate.en}::${district.en}`;
      return [key, `${label(district)} (${districtCounts[key] || 0})`, districtCounts[key] || 0];
    }).sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1])).map(([value, name]) => [value, name]);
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
  const [governorates, counts] = await Promise.all([loadLocations(), api("/properties/filter-options").catch(() => ({}))]);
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
//   control: { key, label, type: "text" | "select" | "range" | "daterange" | "bool", options?: [[value, label]], minKey?, maxKey? }
export function mountFilters(host, controls, onChange, sortCtx = null) {
  const state = {};
  const keysOf = (c) => (c.type === "range" || c.type === "daterange" ? [c.minKey || c.key + "_min", c.maxKey || c.key + "_max"] : [c.key]);
  const change = debounce(() => onChange(), 300);
  const optionsOf = (c) => (typeof c.options === "function" ? c.options(state) : c.options || []);

  const fieldHtml = (c) => {
    const [key] = keysOf(c), id = `filter-${host.id || "list"}-${key.replace(/\W/g, "_")}`;
    const lang = currentLanguage();
    return `<div class="field" data-field="${esc(c.key)}"><label for="${id}">${esc(translateText(c.label, lang))}</label>${control(c, id)}</div>`;
  };
  function draw() {
    host.innerHTML = `<div class="filter-grid">${controls.map(fieldHtml).join("")}</div>
      <div class="chips" id="chips"></div>`;
    bind(host);
    chips();
  }
  function bind(root) {
    root.querySelectorAll("[data-k]").forEach((n) => {
      n.oninput = n.onchange = () => { state[n.dataset.k] = n.value; refreshDependents(n.dataset.k); chips(); change(); };
    });
    root.querySelectorAll("[data-searchable-combo]").forEach((inputEl) => {
      const c = controls.find((x) => x.key === inputEl.dataset.searchableCombo);
      combobox(inputEl, {
        items: () => optionsOf(c).map(([value, label]) => ({ value, text: String(value), label: label || String(value) })),
        onSelect: (item) => {
          state[inputEl.dataset.k] = item.value;
          refreshDependents(inputEl.dataset.k);
          chips();
          change();
        },
      });
    });
    root.querySelectorAll("[data-combo]").forEach(bindCombo);
    upgradeSelects(root);
  }
  // A combo stores the chosen option's value, not the text typed, so half-typed words never filter the list.
  function bindCombo(input) {
    const c = controls.find((x) => x.key === input.dataset.combo);
    const shown = () => translateText(optionsOf(c).find(([v]) => String(v) === val(c.key))?.[1] ?? "", currentLanguage());
    const choose = (value) => {
      if (value) state[c.key] = value; else delete state[c.key];
      refreshDependents(c.key); chips(); change();
    };
    combobox(input, { items: () => optionsOf(c).map(([value, label]) => ({ value, text: translateText(label, currentLanguage()), label: translateText(label, currentLanguage()) })), onSelect: (item) => choose(item.value) });
    input.addEventListener("input", () => { if (!input.value.trim() && state[c.key]) choose(""); });
    input.addEventListener("blur", () => { input.value = shown(); });
  }
  // A control with dependsOn starts over (and offers only matching options) whenever its parent changes.
  function refreshDependents(parentKey) {
    controls.filter((c) => c.dependsOn === parentKey).forEach((c) => {
      keysOf(c).forEach((k) => delete state[k]);
      const old = host.querySelector(`[data-field="${CSS.escape(c.key)}"]`);
      if (!old) return;
      old.outerHTML = fieldHtml(c);
      bind(host.querySelector(`[data-field="${CSS.escape(c.key)}"]`));
    });
  }
  const val = (k) => state[k] ?? "";
  function control(c, id) {
    const [a, b] = keysOf(c);
    const lang = currentLanguage(), isAr = lang === "ar";
    const labelTr = translateText(c.label, lang);
    const searchPh = isAr ? `ابحث في ${labelTr}` : `Search ${labelTr.toLowerCase()}`;
    if (c.type === "combo") {
      const current = optionsOf(c).find(([v]) => String(v) === val(a))?.[1] ?? "";
      return `<input id="${id}" type="text" data-combo="${esc(c.key)}" value="${esc(translateText(current, lang))}" placeholder="${esc(searchPh)}" autocomplete="off">`;
    }
    if (c.searchable) {
      return `<input id="${id}" type="search" data-k="${esc(a)}" data-searchable-combo="${esc(c.key)}" value="${esc(val(a))}" placeholder="${esc(searchPh)}" autocomplete="off">`;
    }
    if (c.type === "select" || c.type === "bool") {
      const opts = c.type === "bool" ? [["true", "Yes"], ["false", "No"]] : optionsOf(c);
      const searchAttr = c.key === "district" || opts.length >= 6 ? ' data-searchable="true"' : "";
      return `<select id="${id}" data-k="${esc(a)}"${searchAttr}><option value="">${esc(translateText("Any", lang))}</option>${opts.map(([v, l]) => `<option value="${esc(v)}" ${val(a) === String(v) ? "selected" : ""}>${esc(translateText(String(l), lang))}</option>`).join("")}</select>`;
    }
    if (c.type === "range" || c.type === "daterange") {
      const t = c.type === "range" ? "number" : "date";
      const fromPh = translateText("From", lang), toPh = translateText("To", lang);
      const fromAria = isAr ? `${labelTr} من` : `${c.label} from`;
      const toAria = isAr ? `${labelTr} إلى` : `${c.label} to`;
      return `<div class="pair"><input id="${id}" type="${t}" data-k="${esc(a)}" value="${esc(val(a))}" placeholder="${esc(fromPh)}" aria-label="${esc(fromAria)}"><input id="${id}-to" type="${t}" data-k="${esc(b)}" value="${esc(val(b))}" placeholder="${esc(toPh)}" aria-label="${esc(toAria)}"></div>`;
    }
    return `<input id="${id}" type="search" data-k="${esc(a)}" value="${esc(val(a))}" placeholder="${esc(labelTr)}">`;
  }
  function chips() {
    const out = [];
    const lang = currentLanguage(), isAr = lang === "ar";
    for (const c of controls) {
      const keys = keysOf(c), vals = keys.map(val);
      if (vals.some((v) => v !== "")) {
        const rawShown = keys.length === 2 ? `${vals[0] || "…"} – ${vals[1] || "…"}` : (c.type === "bool" ? (vals[0] === "true" ? "Yes" : "No") : (optionsOf(c).find(([v]) => String(v) === vals[0])?.[1] ?? vals[0]));
        const shown = keys.length === 2 ? rawShown : translateText(String(rawShown), lang);
        const labelTr = translateText(c.label, lang);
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
    if (!box) return;
    box.innerHTML = out.length ? out.join("") + `<button type="button" class="linkish small" data-reset>${esc(translateText("Reset all", lang))}</button>` : "";
    box.onclick = (e) => {
      const one = e.target.closest("[data-clear]"), oneSort = e.target.closest("[data-clear-sort]"), all = e.target.closest("[data-reset]");
      if (one) keysOf(controls.find((c) => c.key === one.dataset.clear)).forEach((k) => delete state[k]);
      if (oneSort && sortCtx?.q?.sorts) sortCtx.q.sorts = sortCtx.q.sorts.filter((s) => s.col !== oneSort.dataset.clearSort);
      if (all) {
        Object.keys(state).forEach((k) => delete state[k]);
        if (sortCtx?.q) sortCtx.q.sorts = [];
      }
      if (one || oneSort || all) { change.cancel(); draw(); onChange(); }
    };
    host.dispatchEvent(new CustomEvent("mm:filters-updated"));
  }
  draw();
  return {
    params() { const p = new URLSearchParams(); Object.entries(state).forEach(([k, v]) => { if (v !== "") p.set(k, v); }); return p; },
    refreshChips: chips,
    // rebuild with a fresh control list (e.g. a custom field was added or deleted); filters on fields that no longer exist are dropped
    rebuild(next) { controls = next; const live = new Set(next.flatMap(keysOf)); Object.keys(state).forEach((k) => { if (!live.has(k)) delete state[k]; }); draw(); },
  };
}

// The permanent property filters, then one control per live custom field (deleted or archived fields never appear).
export async function propertyControls({ custom = true, status = false } = {}) {
  const [opt, fields] = await Promise.all([api("/properties/filter-options"), api(`/fields?scope=${HQ_PROPERTY_SCOPE}`).catch(() => ({ fields: [], core_fields: [] }))]);
  const pair = (a) => a.map((v) => [v, v]);
  const locations = await countedLocationFilters(opt);
  const coreList = Array.isArray(fields?.core_fields) ? fields.core_fields : [];
  const coreActive = (key) => {
    if (!coreList.length) return true;
    const found = coreList.find((cf) => cf.key === key);
    return Boolean(found && found.active !== false);
  };
  const coreLabel = (key, fallback) => coreList.find((cf) => cf.key === key)?.label || fallback;
  const fixed = [
    ...(coreActive("title") ? [{ key: "title", label: coreLabel("title", "Title"), type: "text" }] : []),
    ...(coreActive("city") ? [
      { key: "city", label: "Governorate", type: "combo", options: locations.governorates },
      { key: "district", label: "District", type: "select", dependsOn: "city", options: (filters) => locations.districtsFor(filters.city) },
    ] : []),
    ...(coreActive("price") ? [{ key: "price", label: coreLabel("price", "Price"), type: "range", minKey: "min_price", maxKey: "max_price" }] : []),
    ...(coreActive("availability") ? [{ key: "availability", label: coreLabel("availability", "Availability"), type: "select", options: pair(opt.availability) }] : []),
    { key: "date", label: "Date added", type: "daterange", minKey: "date_from", maxKey: "date_to" },
  ];
  if (status) fixed.push({ key: "status", label: "Status", type: "select", options: [["draft", "Draft"], ["published", "Published"], ["unpublished", "Unpublished"]] });
  const reserved = new Set([
    "sort", "dir", "page", "per_page", "q",
    ...fixed.flatMap((f) => [f.key, ...(f.type === "range" || f.type === "daterange"
      ? [f.minKey || f.key + "_min", f.maxKey || f.key + "_max"] : [])]),
  ]);
  const dyn = custom ? (fields.fields || []).filter((f) => !reserved.has(f.key)).map((f) => {
    const t = f.data_type;
    if (t === "number" || t === "currency") return { key: f.key, label: f.label, type: "range" };
    if (t === "date") return { key: f.key, label: f.label, type: "daterange" };
    if (t === "boolean") return { key: f.key, label: f.label, type: "bool" };
    if (t === "select" || t === "multiselect") return { key: f.key, label: f.label, type: "select", options: (f.options || []).map((o) => [o, o]) };
    return { key: f.key, label: f.label, type: "text" };
  }) : [];
  return [...fixed, ...dyn];
}
