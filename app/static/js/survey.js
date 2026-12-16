/**
 * Public Buyer Survey Engine (S1, S2, S3) — mobile-first RTL Arabic, one question per screen.
 * Saves star rating on first tap (S1/S3) even if the buyer leaves before submitting.
 */

const body = document.body;
const token = body?.dataset?.surveyToken || "";
const topbarEl = document.getElementById("sv-topbar");
const logoEl = document.getElementById("sv-logo");
const agencyEl = document.getElementById("sv-agency");
const dotsEl = document.getElementById("sv-dots");
const mainEl = document.getElementById("sv-main");
const privacyLinkEl = document.getElementById("sv-privacy-link");

const STAR_SVG = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.4l2.92 5.92 6.53.95-4.72 4.6 1.11 6.5L12 17.3l-5.84 3.07 1.11-6.5-4.72-4.6 6.53-.95L12 2.4z"/></svg>`;

const state = {
  payload: null,
  step: 0,
  submitting: false,
  error: "",
  rating: null,
  reasonCodes: new Set(),
  notFitCodes: new Set(),
  note: "",
  sourceChannel: "",
  foundStatus: "",
  governorate: "",
  district: "",
  areaId: "",
  districts: [],
  neighborhoods: [],
  loadingDistricts: false,
  loadingNeighborhoods: false,
  suggestions: [],
  loadingSuggestions: false,
  suggestionsLoaded: false,
  propertyType: "",
  budgetBand: "",
  matchWithDescription: "",
  priceOpinion: "",
  nextStep: "",
};

let suggestReqSeq = 0;
let suggestTimer = null;

async function loadDistricts(gov) {
  state.districts = [];
  state.neighborhoods = [];
  state.district = "";
  state.areaId = "";
  if (!gov) {
    render();
    scheduleSuggestions();
    return;
  }
  state.loadingDistricts = true;
  render();
  try {
    const res = await apiJson(
      `/api/public/surveys/${encodeURIComponent(token)}/locations?governorate=${encodeURIComponent(gov)}`
    );
    if (state.governorate === gov) {
      state.districts = res.items || [];
    }
  } catch {
    state.districts = [];
  } finally {
    state.loadingDistricts = false;
    render();
    scheduleSuggestions();
  }
}

async function loadNeighborhoods(gov, dist) {
  state.neighborhoods = [];
  state.areaId = "";
  if (!gov || !dist) {
    render();
    scheduleSuggestions();
    return;
  }
  state.loadingNeighborhoods = true;
  render();
  try {
    const res = await apiJson(
      `/api/public/surveys/${encodeURIComponent(token)}/locations?governorate=${encodeURIComponent(gov)}&district=${encodeURIComponent(dist)}`
    );
    if (state.governorate === gov && state.district === dist) {
      state.neighborhoods = res.items || [];
    }
  } catch {
    state.neighborhoods = [];
  } finally {
    state.loadingNeighborhoods = false;
    render();
    scheduleSuggestions();
  }
}

function scheduleSuggestions() {
  if (!state.payload?.s2_live_suggestions_enabled) return;
  if (state.payload?.survey_type !== "S2" || state.foundStatus !== "STILL_SEARCHING") return;
  clearTimeout(suggestTimer);
  suggestTimer = setTimeout(() => { fetchLiveSuggestions(); }, 180);
}

async function fetchLiveSuggestions() {
  if (!state.payload?.s2_live_suggestions_enabled) return;
  const seq = ++suggestReqSeq;
  state.loadingSuggestions = true;
  paintSuggestionsHost();
  const qs = new URLSearchParams();
  if (state.governorate) qs.set("governorate", state.governorate);
  if (state.district) qs.set("district", state.district);
  if (state.areaId) qs.set("area_id", state.areaId);
  if (state.propertyType) qs.set("property_type", state.propertyType);
  if (state.budgetBand) qs.set("budget_band", state.budgetBand);
  try {
    const res = await apiJson(`/api/public/surveys/${encodeURIComponent(token)}/suggestions?${qs.toString()}`);
    if (seq !== suggestReqSeq) return;
    state.suggestions = res.enabled === false ? [] : (res.items || []);
    state.suggestionsLoaded = true;
  } catch {
    if (seq !== suggestReqSeq) return;
    state.suggestions = [];
    state.suggestionsLoaded = true;
  } finally {
    if (seq === suggestReqSeq) {
      state.loadingSuggestions = false;
      paintSuggestionsHost();
    }
  }
}

function formatPriceAr(price, currency) {
  if (price == null || Number.isNaN(Number(price))) return "السعر عند التواصل";
  const formatted = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(Number(price));
  const cur = currency === "USD" ? "دولار" : "ج.م";
  return `${formatted} ${cur}`;
}

function matchTierLabel(tier) {
  if (tier === "exact") return "مطابق لاختيارك";
  if (tier === "district" || tier === "governorate" || tier === "nearby") return "في نفس المنطقة";
  return "عقار مقترح";
}

function buildSuggestionsNode() {
  if (!state.payload?.s2_live_suggestions_enabled) return null;
  const host = el("div", { className: "sv-suggestions", id: "sv-suggestions-host" });
  fillSuggestionsHost(host);
  return host;
}

function paintSuggestionsHost() {
  const host = document.getElementById("sv-suggestions-host");
  if (host) fillSuggestionsHost(host);
}

function fillSuggestionsHost(host) {
  const children = [
    el("div", { className: "sv-suggestions-head" }, [
      el("p", { className: "sv-section-label", textContent: "عقارات مقترحة لك" }),
      state.loadingSuggestions ? el("span", { className: "sv-suggest-status", textContent: "جارٍ البحث…" }) : null,
    ]),
  ];
  if (state.loadingSuggestions && !state.suggestionsLoaded) {
    children.push(el("p", { className: "sv-suggest-empty", textContent: "جارٍ تحميل العقارات المناسبة…" }));
  } else if (!state.suggestions.length) {
    children.push(el("p", { className: "sv-suggest-empty", textContent: "لا توجد عقارات منشورة حالياً، سنرسل لك فور توفر المناسب." }));
  } else {
    children.push(
      el(
        "div",
        { className: "sv-prop-list" },
        state.suggestions.map((p) => {
          const loc = [p.city, p.address].filter(Boolean).join(" · ");
          const specs = [];
          if (p.area) specs.push(`${p.area} م²`);
          if (p.bedrooms != null) specs.push(`${p.bedrooms} غرف`);
          if (p.bathrooms != null) specs.push(`${p.bathrooms} حمام`);
          return el("article", { className: "sv-prop-card" }, [
            el("div", { className: "sv-prop-top" }, [
              el("strong", { className: "sv-prop-title", textContent: p.title || p.code }),
              el("span", {
                className: `sv-prop-badge${p.match_tier === "exact" ? " is-exact" : ""}`,
                textContent: matchTierLabel(p.match_tier),
              }),
            ]),
            loc ? el("p", { className: "sv-prop-loc", textContent: loc }) : null,
            el("div", { className: "sv-prop-bottom" }, [
              el("span", { className: "sv-prop-price", textContent: formatPriceAr(p.price, p.currency) }),
              specs.length ? el("span", { className: "sv-prop-specs", textContent: specs.join(" · ") }) : null,
            ]),
          ]);
        })
      )
    );
  }
  host.replaceChildren(...children.filter(Boolean));
}

async function apiJson(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data?.error?.message || "حدث خطأ غير متوقع، حاول مرة أخرى.";
    throw new Error(msg);
  }
  return data;
}

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "className") node.className = v;
    else if (k === "textContent") node.textContent = v;
    else if (k === "innerHTML") node.innerHTML = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, String(v));
  }
  for (const ch of children) {
    if (ch !== null && ch !== undefined && ch !== false) node.append(ch);
  }
  return node;
}

function totalSteps() {
  const type = state.payload?.survey_type;
  if (type === "S1") return 2;
  if (type === "S2") return 2;
  if (type === "S3") return state.nextStep === "NEXT_NOT_SUITABLE" ? 6 : 5;
  return 1;
}

function renderDots(activeIndex, total) {
  dotsEl.replaceChildren();
  for (let i = 0; i < total; i++) {
    const cls = i < activeIndex ? "sv-dot is-done" : (i === activeIndex ? "sv-dot is-active" : "sv-dot");
    dotsEl.append(el("span", { className: cls }));
  }
}

function renderStatusCard(title, subtitle, showCheck = true) {
  dotsEl.replaceChildren();
  const card = el("section", { className: "sv-card sv-state-box" }, [
    showCheck ? el("div", { className: "sv-check-badge", textContent: "✓", "aria-hidden": "true" }) : null,
    el("h1", { className: "sv-title", textContent: title }),
    subtitle ? el("p", { className: "sv-sub", textContent: subtitle }) : null,
  ]);
  mainEl.replaceChildren(card);
}

async function saveStarTap(stars) {
  state.rating = stars;
  state.reasonCodes.clear();
  state.error = "";
  render();
  try {
    await apiJson(`/api/public/surveys/${encodeURIComponent(token)}/rating`, {
      method: "POST",
      body: JSON.stringify({ rating: stars }),
    });
  } catch (err) {
    state.error = err.message;
    render();
  }
}

async function submitFinal() {
  if (state.submitting) return;
  state.submitting = true;
  state.error = "";
  render();
  const type = state.payload.survey_type;
  const bodyObj = { note: state.note.trim() };
  if (type === "S1") {
    bodyObj.rating = state.rating;
    bodyObj.reason_codes = [...state.reasonCodes];
    if (state.sourceChannel) bodyObj.source_channel = state.sourceChannel;
  } else if (type === "S2") {
    bodyObj.found_status = state.foundStatus;
    if (state.foundStatus === "FOUND_ELSEWHERE") {
      bodyObj.reason_codes = [...state.reasonCodes];
    } else if (state.foundStatus === "STILL_SEARCHING") {
      if (state.areaId) bodyObj.area_id = Number(state.areaId);
      if (state.propertyType) bodyObj.property_type = state.propertyType;
      if (state.budgetBand) bodyObj.budget_band = state.budgetBand;
    }
  } else if (type === "S3") {
    bodyObj.rating = state.rating;
    bodyObj.match_with_description = state.matchWithDescription;
    bodyObj.price_opinion = state.priceOpinion;
    bodyObj.next_step = state.nextStep;
    bodyObj.reason_codes = [...state.reasonCodes, ...state.notFitCodes];
  }
  try {
    await apiJson(`/api/public/surveys/${encodeURIComponent(token)}/submit`, {
      method: "POST",
      body: JSON.stringify(bodyObj),
    });
    state.payload.state = "completed";
    renderStatusCard("شكراً لك، رأيك وصل", "نقدّر وقتك ومشاركتك لتحسين تجربتك معنا.", true);
  } catch (err) {
    state.submitting = false;
    state.error = err.message;
    render();
  }
}

function buildStarsWidget() {
  const btns = [1, 2, 3, 4, 5].map((n) =>
    el("button", {
      type: "button",
      className: `sv-star-btn${state.rating && n <= state.rating ? " is-active" : ""}`,
      "aria-label": `${n} من 5`,
      "aria-pressed": String(state.rating === n),
      innerHTML: STAR_SVG,
      onClick: () => saveStarTap(n),
    })
  );
  return el("div", { className: "sv-stars-wrap" }, [
    el("div", { className: "sv-stars", role: "group", "aria-label": "التقييم بالنجوم" }, btns),
    el("div", { className: "sv-star-labels" }, [
      el("span", { textContent: "سيئة" }),
      el("span", { textContent: "ممتازة" }),
    ]),
  ]);
}

function buildMultiChips(items, selectedSet, { negative = false } = {}) {
  return el(
    "div",
    { className: "sv-chips" },
    (items || []).map((item) =>
      el("button", {
        type: "button",
        className: `sv-chip${negative ? " is-negative" : ""}${selectedSet.has(item.code) ? " is-selected" : ""}`,
        "aria-pressed": String(selectedSet.has(item.code)),
        textContent: item.label,
        onClick: () => {
          if (selectedSet.has(item.code)) selectedSet.delete(item.code);
          else selectedSet.add(item.code);
          render();
        },
      })
    )
  );
}

function buildSingleChips(items, currentVal, onSelect) {
  return el(
    "div",
    { className: "sv-chips" },
    (items || []).map((item) =>
      el("button", {
        type: "button",
        className: `sv-chip${currentVal === item.code ? " is-selected" : ""}`,
        "aria-pressed": String(currentVal === item.code),
        textContent: item.label,
        onClick: () => onSelect(currentVal === item.code ? "" : item.code),
      })
    )
  );
}

function buildChoiceCards(items, currentVal, onSelect) {
  return el(
    "div",
    { className: "sv-cards" },
    (items || []).map((item) =>
      el("button", {
        type: "button",
        className: `sv-choice-card${currentVal === item.code ? " is-selected" : ""}`,
        "aria-pressed": String(currentVal === item.code),
        textContent: item.label,
        onClick: () => onSelect(item.code),
      })
    )
  );
}

function buildNoteField() {
  const maxLen = state.payload?.max_note_length || 140;
  const counter = el("span", { textContent: `${state.note.length}/${maxLen}` });
  const ta = el("textarea", {
    className: "sv-textarea",
    maxlength: String(maxLen),
    placeholder: "أضف ملاحظة قصيرة (اختياري)…",
    onInput: (e) => {
      state.note = e.target.value.slice(0, maxLen);
      counter.textContent = `${state.note.length}/${maxLen}`;
    },
  });
  ta.value = state.note;
  return el("div", { className: "sv-field" }, [
    el("label", { className: "sv-section-label", textContent: "ملاحظة إضافية (اختياري)" }),
    ta,
    el("div", { className: "sv-hint-row" }, [
      el("span", { textContent: "يُرجى عدم كتابة أرقام هواتف" }),
      counter,
    ]),
  ]);
}

function renderS1() {
  const codes = state.payload.codes || {};
  renderDots(state.step, 2);
  if (state.step === 0) {
    const card = el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "قيّم تجربتك" }),
      el("p", { className: "sv-sub", textContent: "رأيك يوصل للوكالة ويساعدنا نحسّن الخدمة" }),
      buildStarsWidget(),
      state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
      el("div", { className: "sv-actions" }, [
        el("button", {
          type: "button",
          className: "sv-btn",
          textContent: "التالي",
          disabled: !state.rating ? "disabled" : null,
          onClick: () => { state.step = 1; render(); },
        }),
      ]),
    ]);
    mainEl.replaceChildren(card);
    return;
  }

  const isPos = state.rating >= 4;
  const title = isPos ? "إيه أكتر حاجة عجبتك؟" : "نأسف إن التجربة مكانتش مناسبة. إيه اللي محتاج يتحسن؟";
  const chips = isPos ? codes.s1_pos : codes.s1_neg;
  const card = el("section", { className: "sv-card" }, [
    el("h1", { className: "sv-title", textContent: title }),
    buildMultiChips(chips, state.reasonCodes, { negative: !isPos }),
    buildNoteField(),
    el("div", { className: "sv-field" }, [
      el("p", { className: "sv-section-label", textContent: "عرفت عنّا منين؟ (اختياري)" }),
      buildSingleChips(codes.source_channel, state.sourceChannel, (val) => {
        state.sourceChannel = val;
        render();
      }),
    ]),
    state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
    el("div", { className: "sv-actions" }, [
      el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step = 0; render(); } }),
      el("button", {
        type: "button",
        className: "sv-btn",
        textContent: state.submitting ? "جارٍ الإرسال…" : "إرسال",
        disabled: state.submitting ? "disabled" : null,
        onClick: submitFinal,
      }),
    ]),
  ]);
  mainEl.replaceChildren(card);
}

function renderS2() {
  const codes = state.payload.codes || {};
  renderDots(state.step, 2);
  if (state.step === 0) {
    const card = el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "مرّ ١٠ أيام. لقيت اللي بتدوّر عليه؟" }),
      buildChoiceCards(codes.s2_found, state.foundStatus, (code) => {
        state.foundStatus = code;
        state.reasonCodes.clear();
        if (code === "FOUND_WITH_US" || code === "NOT_NEEDED") {
          submitFinal();
        } else {
          state.step = 1;
          render();
          if (code === "STILL_SEARCHING") scheduleSuggestions();
        }
      }),
      state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
    ]);
    mainEl.replaceChildren(card);
    return;
  }

  if (state.foundStatus === "FOUND_ELSEWHERE") {
    const card = el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "إيه السبب إنك اخترت وكالة تانية؟" }),
      buildMultiChips(codes.s2_elsewhere_reason, state.reasonCodes, { negative: true }),
      state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
      el("div", { className: "sv-actions" }, [
        el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step = 0; render(); } }),
        el("button", {
          type: "button",
          className: "sv-btn",
          textContent: state.submitting ? "جارٍ الإرسال…" : "إرسال",
          disabled: state.submitting ? "disabled" : null,
          onClick: submitFinal,
        }),
      ]),
    ]);
    mainEl.replaceChildren(card);
    return;
  }

  // STILL_SEARCHING — 3-level live cascading location picker + live property suggestions
  const govSelect = el(
    "select",
    {
      className: "sv-select",
      "aria-label": "المحافظة",
      onChange: (e) => {
        state.governorate = e.target.value;
        loadDistricts(state.governorate);
      },
    },
    [
      el("option", { value: "", textContent: "اختر المحافظة (اختياري)" }),
      ...(state.payload.governorates || []).map((g) => el("option", { value: g.en, textContent: g.ar })),
    ]
  );
  govSelect.value = state.governorate;

  const distSelect = el(
    "select",
    {
      className: "sv-select",
      "aria-label": "المنطقة أو المركز",
      disabled: !state.governorate || state.loadingDistricts ? "disabled" : null,
      onChange: (e) => {
        state.district = e.target.value;
        loadNeighborhoods(state.governorate, state.district);
      },
    },
    [
      el("option", {
        value: "",
        textContent: state.loadingDistricts
          ? "جارٍ تحميل المناطق…"
          : state.governorate
            ? "اختر المنطقة / المركز"
            : "اختر المحافظة أولاً",
      }),
      ...(state.districts || []).map((d) => el("option", { value: d.en, textContent: d.ar })),
    ]
  );
  distSelect.value = state.district;

  const neighSelect = el(
    "select",
    {
      className: "sv-select",
      "aria-label": "الحي أو المجاورة",
      disabled: !state.district || state.loadingNeighborhoods ? "disabled" : null,
      onChange: (e) => {
        state.areaId = e.target.value;
        scheduleSuggestions();
      },
    },
    [
      el("option", {
        value: "",
        textContent: state.loadingNeighborhoods
          ? "جارٍ تحميل الأحياء…"
          : state.district
            ? "اختر الحي / المجاورة"
            : "اختر المنطقة أولاً",
      }),
      ...(state.neighborhoods || []).map((n) => el("option", { value: String(n.id), textContent: n.ar })),
    ]
  );
  neighSelect.value = state.areaId;

  const card = el("section", { className: "sv-card" }, [
    el("h1", { className: "sv-title", textContent: "ساعدنا نلاقي لك الأنسب" }),
    el("div", { className: "sv-location-grid" }, [
      el("div", { className: "sv-field" }, [
        el("label", { className: "sv-section-label", textContent: "المحافظة" }),
        govSelect,
      ]),
      el("div", { className: "sv-field" }, [
        el("label", { className: "sv-section-label", textContent: "المنطقة / المركز" }),
        distSelect,
      ]),
      el("div", { className: "sv-field" }, [
        el("label", { className: "sv-section-label", textContent: "الحي / المجاورة" }),
        neighSelect,
      ]),
    ]),
    el("div", { className: "sv-field" }, [
      el("p", { className: "sv-section-label", textContent: "نوع العقار" }),
      buildSingleChips(codes.s2_property_type, state.propertyType, (v) => {
        state.propertyType = v;
        render();
        scheduleSuggestions();
      }),
    ]),
    el("div", { className: "sv-field" }, [
      el("p", { className: "sv-section-label", textContent: "الميزانية التقريبية" }),
      buildSingleChips(codes.s2_budget_band, state.budgetBand, (v) => {
        state.budgetBand = v;
        render();
        scheduleSuggestions();
      }),
    ]),
    buildSuggestionsNode(),
    el("p", { className: "sv-privacy-note", textContent: "تُحفظ هذه البيانات دون رقم هاتفك." }),
    state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
    el("div", { className: "sv-actions" }, [
      el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step = 0; render(); } }),
      el("button", {
        type: "button",
        className: "sv-btn",
        textContent: state.submitting ? "جارٍ الإرسال…" : "إرسال",
        disabled: state.submitting ? "disabled" : null,
        onClick: submitFinal,
      }),
    ]),
  ]);
  mainEl.replaceChildren(card);
}

function renderS3() {
  const codes = state.payload.codes || {};
  const needsNotFitStep = state.nextStep === "NEXT_NOT_SUITABLE";
  const steps = needsNotFitStep
    ? ["stars", "match", "price", "next", "not_fit", "chips"]
    : ["stars", "match", "price", "next", "chips"];
  const cur = steps[state.step] || "stars";
  renderDots(state.step, steps.length);

  if (cur === "stars") {
    mainEl.replaceChildren(el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "قيّم المعاينة" }),
      el("p", { className: "sv-sub", textContent: "رأيك يوصل للوكالة ويساعدنا نحسّن الخدمة" }),
      buildStarsWidget(),
      state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
      el("div", { className: "sv-actions" }, [
        el("button", {
          type: "button",
          className: "sv-btn",
          textContent: "التالي",
          disabled: !state.rating ? "disabled" : null,
          onClick: () => { state.step = 1; render(); },
        }),
      ]),
    ]));
    return;
  }

  if (cur === "match") {
    mainEl.replaceChildren(el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "العقار كان مطابق للوصف؟" }),
      buildChoiceCards(codes.s3_match, state.matchWithDescription, (val) => {
        state.matchWithDescription = val;
        state.step += 1;
        render();
      }),
      el("div", { className: "sv-actions" }, [
        el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step -= 1; render(); } }),
      ]),
    ]));
    return;
  }

  if (cur === "price") {
    mainEl.replaceChildren(el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "السعر مقارنة بالمنطقة؟" }),
      buildChoiceCards(codes.s3_price, state.priceOpinion, (val) => {
        state.priceOpinion = val;
        state.step += 1;
        render();
      }),
      el("div", { className: "sv-actions" }, [
        el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step -= 1; render(); } }),
      ]),
    ]));
    return;
  }

  if (cur === "next") {
    mainEl.replaceChildren(el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "خطوتك الجاية؟" }),
      buildChoiceCards(codes.s3_next_step, state.nextStep, (val) => {
        state.nextStep = val;
        if (val !== "NEXT_NOT_SUITABLE") state.notFitCodes.clear();
        state.step += 1;
        render();
      }),
      el("div", { className: "sv-actions" }, [
        el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step -= 1; render(); } }),
      ]),
    ]));
    return;
  }

  if (cur === "not_fit") {
    mainEl.replaceChildren(el("section", { className: "sv-card" }, [
      el("h1", { className: "sv-title", textContent: "إيه اللي خلّى العقار مش مناسب لك؟" }),
      buildMultiChips(codes.s3_not_fit_reason, state.notFitCodes, { negative: true }),
      el("div", { className: "sv-actions" }, [
        el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step -= 1; render(); } }),
        el("button", { type: "button", className: "sv-btn", textContent: "التالي", onClick: () => { state.step += 1; render(); } }),
      ]),
    ]));
    return;
  }

  const isPos = state.rating >= 4;
  const title = isPos ? "إيه أكتر حاجة عجبتك؟" : "نأسف إن التجربة مكانتش مناسبة. إيه اللي محتاج يتحسن؟";
  mainEl.replaceChildren(el("section", { className: "sv-card" }, [
    el("h1", { className: "sv-title", textContent: title }),
    buildMultiChips(isPos ? codes.s1_pos : codes.s1_neg, state.reasonCodes, { negative: !isPos }),
    buildNoteField(),
    state.error ? el("p", { className: "sv-error", textContent: state.error }) : null,
    el("div", { className: "sv-actions" }, [
      el("button", { type: "button", className: "sv-btn sv-btn-ghost", textContent: "رجوع", onClick: () => { state.step -= 1; render(); } }),
      el("button", {
        type: "button",
        className: "sv-btn",
        textContent: state.submitting ? "جارٍ الإرسال…" : "إرسال",
        disabled: state.submitting ? "disabled" : null,
        onClick: submitFinal,
      }),
    ]),
  ]));
}

function render() {
  if (!state.payload) return;
  if (state.payload.state === "completed") {
    renderStatusCard("شكراً لك، رأيك وصل", "تم استلام تقييمك بالفعل.", true);
    return;
  }
  if (state.payload.state === "expired") {
    renderStatusCard("انتهت صلاحية الرابط", "لم يعد رابط التقييم هذا متاحاً.", false);
    return;
  }
  const type = state.payload.survey_type;
  if (type === "S1") renderS1();
  else if (type === "S2") renderS2();
  else if (type === "S3") renderS3();
}

async function boot() {
  if (!token) {
    renderStatusCard("رابط غير صالح", "تأكد من فتح الرابط المرسل عبر واتساب.", false);
    return;
  }
  try {
    const data = await apiJson(`/api/public/surveys/${encodeURIComponent(token)}`);
    state.payload = data;
    if (data.saved_rating) state.rating = data.saved_rating;
    if (data.tenant) {
      agencyEl.textContent = data.tenant.name || "";
      if (data.tenant.logo_url) logoEl.src = data.tenant.logo_url;
      if (data.tenant.privacy_policy_url) privacyLinkEl.href = data.tenant.privacy_policy_url;
      topbarEl.hidden = false;
    }
    render();
  } catch (err) {
    renderStatusCard("رابط غير صالح", err.message, false);
  }
}

boot();
