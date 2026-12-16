import { api, esc, fmtDate, toast, showFieldErrors, input, drawer, confirmDialog, withButtonLoading } from "./api.js";
import { t, translateText } from "./i18n.js";
import { isMobileViewport, onViewportChange } from "./components/state.js";
import { createAppearanceControl, createLanguageControl } from "./components/AppearanceControl.js";
import { createInstallAppControl } from "./pwa.js";
import { createNotificationSettingsSection } from "./notifications.js";
import { mountCost } from "./cost.js";
import { getOfflineDevices, revokeOfflineDevice } from "./dataLayer.js";
import { hasOwnerPinConfigured, setupOwnerPin } from "./offlineStore.js";
import { getOrCreateDeviceId } from "./ownerCrypto.js";

// The owner's Settings: the WhatsApp setup wizard for every account line, and the sign-in password.
export async function renderSettings(el, ctx) {
  if (isMobileViewport()) {
    const { renderMobileSettings } = await import("./components/SettingsPage.js");
    if (!el.isConnected) return;
    await renderMobileSettings(el, ctx, { openWizard });
    const stopVp = onViewportChange((mobile) => {
      if (!el.isConnected) { stopVp(); return; }
      if (!mobile) { stopVp(); renderSettings(el, ctx); }
    });
    return;
  }
  const stopDesktopVp = onViewportChange((mobile) => {
    if (!el.isConnected) { stopDesktopVp(); return; }
    if (mobile) { stopDesktopVp(); renderSettings(el, ctx); }
  });
  const lang = ctx.state.user?.language || "en";
  const user = ctx.state.user || {};
  const isOwner = user.role === "owner";
  const canManageSurveys =
    user.role === "owner" ||
    user.role === "developer" ||
    (Array.isArray(user.permissions) && user.permissions.includes("surveys.manage"));
  el.innerHTML = `<div class="settings-stack"><div id="desktop-lang-host"></div>
    <div id="desktop-appearance-host"></div>
    <div id="desktop-notif-host"></div>
    <div id="desktop-install-host"></div>
    ${canManageSurveys ? `<div class="card" id="survey-settings-card">
      <h2>${esc(translateText("Buyer Surveys", lang))}</h2>
      <p class="muted small">${esc(translateText("Control live property suggestions shown to buyers who are still searching in the 10-day survey.", lang))}</p>
      <label class="check">
        <input type="checkbox" id="survey-s2-suggestions-toggle" disabled />
        <span>${esc(translateText("Live property suggestions in 10-day survey (S2)", lang))}</span>
      </label>
    </div>` : ""}
    ${isOwner ? `<div class="card"><h2>${t("whatsapp_line_setup", lang)}</h2>
    <p class="muted small">${t("whatsapp_line_notice", lang)}</p>
    <div class="table-wrap" id="wa-lines"><div class="empty">${t("loading", lang)}</div></div></div>
    <div id="settings-cost-host" class="hidden"></div>
    <div class="card"><h2>${t("password_heading", lang)}</h2><p class="muted small">${t("password_change_hint", lang)}</p>
    <form id="pw" novalidate class="form-narrow">${input("current_password", t("current_password", lang), "", { type: "password" })}${input("new_password", t("new_password", lang), "", { type: "password" })}${input("confirm", t("repeat_new_password", lang), "", { type: "password" })}
    <button class="btn primary">${t("change_password_button", lang)}</button></form></div>
    <div class="card" id="owner-offline-security">
      <h2>${esc(translateText("Offline Security", lang))}</h2>
      <p class="muted small">${esc(translateText("Protect encrypted offline owner data with a PIN.", lang))}</p>
      <p id="owner-pin-status" class="small muted"></p>
      <form id="owner-pin-form" novalidate class="form-narrow">${input("pin", translateText("Offline PIN", lang), "", { type: "password" })}${input("pin_confirm", translateText("Confirm Offline PIN", lang), "", { type: "password" })}<button class="btn primary">${esc(translateText("Save Offline PIN", lang))}</button></form>
    </div>` : `<div class="card"><h2>${esc(translateText("Account", lang))}</h2><p class="muted small">${esc(user.display_name || user.username || "")} <bdi class="code muted">${esc(user.code || "")}</bdi></p></div>`}
    <div class="card settings-signout-card">
      <div class="page-head">
        <div>
          <h2>${t("sign_out", lang)}</h2>
          <p class="muted small">${esc(translateText("Sign out of your account?", lang))}</p>
        </div>
        <button class="btn danger" type="button" id="desktop-signout-btn">${t("sign_out", lang)}</button>
      </div>
    </div></div>`;

  const box = el.querySelector("#wa-lines");
  const costHost = el.querySelector("#settings-cost-host");
  async function loadLines() {
    if (!box) return;
    try {
      const { lines, whatsapp_provider: provider } = await api("/dev/whatsapp/lines");
      if (costHost) {
        if (provider === "official") {
          costHost.classList.remove("hidden");
          costHost.style.display = "";
          mountCost(costHost);
        } else {
          costHost.innerHTML = "";
          costHost.classList.add("hidden");
          costHost.style.display = "none";
        }
      }
      const activeLines = lines.filter((line) => line.agent.status !== "deleted");
      const isEvo = provider === "evolution";
      box.innerHTML = activeLines.length ? `<table><thead><tr><th>${t("account", lang)}</th><th>${t("line", lang)}</th><th>${t("last_message_received", lang)}</th><th></th></tr></thead><tbody>${activeLines.map((l) =>
        `<tr><td>${esc(l.agent.name)} <span class="code muted">${esc(l.agent.code)}</span>${l.agent.status !== "active" ? ` <span class="badge disabled">${esc(l.agent.status)}</span>` : ""}</td>
          <td>${l.complete ? `<span class="badge with-dot active">${t("connected", lang)}</span>${l.sleep_state === "sleeping" ? ' <span class="badge">Sleeping (Idle)</span>' : ""}` : isEvo ? `<span class="badge with-dot disabled">${l.instance_name ? "Waiting QR scan" : "No Evolution QR"}</span>` : l.has_line ? `<span class="badge disabled">${t("setup_unfinished", lang)}</span>` : `<span class="badge disabled">${t("no_line_yet", lang)}</span>`}</td>
          <td class="muted small">${l.last_webhook_at ? esc(fmtDate(l.last_webhook_at)) : t("date_never", lang)}</td>
          <td class="right"><button class="btn${isEvo ? (l.complete ? "" : " primary") : (l.has_line ? "" : " primary")}" data-line="${esc(l.agent.code)}" data-name="${esc(l.agent.name)}">${isEvo ? (l.complete ? "QR / Manage line" : "Scan QR") : (l.has_line ? t("manage_line", lang) : t("set_up_line", lang))}</button></td></tr>`).join("")}</tbody></table>`
        : `<div class="empty">${t("no_accounts_for_whatsapp", lang)}</div>`;
      box.querySelectorAll("[data-line]").forEach((button) => (button.onclick = async () => {
        try { await openWizard(ctx, loadLines, `/dev/whatsapp/lines/${button.dataset.line}`, button.dataset.name); }
        catch (error) { if (!ctx.fail(error)) toast(error.message || t("could_not_open_whatsapp_setup", lang)); }
      }));
    } catch (e) { if (!ctx.fail(e)) box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  }
  if (isOwner) {
    await loadLines();
    const pinStatusEl = el.querySelector("#owner-pin-status");
    const pinForm = el.querySelector("#owner-pin-form");
    const refreshPinStatus = async () => {
      if (!pinStatusEl) return;
      const configured = await hasOwnerPinConfigured();
      pinStatusEl.innerHTML = configured
        ? `<span class="badge active">${esc(translateText("Encrypted offline cache enabled", lang))}</span>`
        : `<span class="badge disabled">${esc(translateText("Set a PIN to enable encrypted offline cache", lang))}</span>`;
    };
    pinForm?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const pinVal = pinForm.pin.value.trim();
      const confVal = pinForm.pin_confirm.value.trim();
      if (pinVal.length < 4) return toast(translateText("PIN must be at least 4 characters.", lang));
      if (pinVal !== confVal) return toast(translateText("PINs do not match.", lang));
      try {
        await setupOwnerPin(pinVal, ctx.state.user);
        pinForm.reset();
        toast(translateText("Offline PIN saved and local data encrypted.", lang));
        await refreshPinStatus();
      } catch (e) { toast(e.message); }
    });
    await refreshPinStatus();
  }

  if (canManageSurveys) {
    const s2Toggle = el.querySelector("#survey-s2-suggestions-toggle");
    if (s2Toggle) {
      api("/surveys/settings")
        .then((res) => {
          s2Toggle.checked = Boolean(res?.s2_live_suggestions_enabled);
          s2Toggle.disabled = false;
        })
        .catch(() => {
          s2Toggle.disabled = false;
        });
      s2Toggle.addEventListener("change", async () => {
        const nextVal = s2Toggle.checked;
        s2Toggle.disabled = true;
        try {
          const res = await api("/surveys/settings", {
            method: "PUT",
            body: { s2_live_suggestions_enabled: nextVal },
          });
          s2Toggle.checked = Boolean(res?.s2_live_suggestions_enabled);
          toast(translateText("Survey settings saved.", lang));
        } catch (err) {
          s2Toggle.checked = !nextVal;
          toast(err?.message || translateText("Could not update survey settings.", lang));
        } finally {
          s2Toggle.disabled = false;
        }
      });
    }
  }

  const f = el.querySelector("#pw");
  el.querySelector("#desktop-lang-host")?.replaceWith(
    createLanguageControl({
      variant: "desktop",
      lang,
      current: lang,
      onSelect: async (nextLang) => {
        if (nextLang === (ctx.state.user?.language || "en")) return true;
        try {
          const res = await api("/auth/language", { method: "PATCH", body: { language: nextLang } });
          ctx.state.user = { ...ctx.state.user, ...res.user };
          toast(t("language_saved", nextLang));
          window.dispatchEvent(new CustomEvent("mm:language-apply", { detail: { language: nextLang } }));
          return true;
        } catch (e) {
          toast(e.message || t("could_not_change_language", lang));
          return false;
        }
      },
    }),
  );
  el.querySelector("#desktop-appearance-host")?.replaceWith(
    createAppearanceControl({
      variant: "desktop",
      lang,
      onChanged: () => toast(t("appearance_saved", lang)),
    }),
  );
  el.querySelector("#desktop-notif-host")?.replaceWith(
    createNotificationSettingsSection({ variant: "desktop", lang }),
  );
  el.querySelector("#desktop-install-host")?.replaceWith(
    createInstallAppControl({ variant: "desktop", lang }),
  );
  el.querySelector("#desktop-signout-btn")?.addEventListener("click", () => {
    window.dispatchEvent(new CustomEvent("mm:sign-out-requested"));
  });
  if (f) {
    const pendingPwNote = document.createElement("p");
    pendingPwNote.className = "muted small";
    pendingPwNote.hidden = true;
    f.before(pendingPwNote);
    const refreshPendingOwnerPw = async () => {
      if (ctx.state.user?.role !== "owner") return;
      try {
        const info = await api("/accounts/change-requests");
        const hasPendingPw = Array.isArray(info?.requests) && info.requests.some((r) => r.change_type === "password");
        pendingPwNote.hidden = !hasPendingPw;
        pendingPwNote.textContent = hasPendingPw
          ? translateText("A password change request is pending developer approval.", lang)
          : "";
      } catch {}
    };
    refreshPendingOwnerPw();
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      if (f.new_password.value !== f.confirm.value) return showFieldErrors(f, { fields: { confirm: t("passwords_do_not_match", lang) } });
      const btn = f.querySelector('button[type="submit"], button:not([type])');
      await withButtonLoading(btn, async () => {
        try {
          const res = await api("/auth/owner-password", { method: "POST", body: { current_password: f.current_password.value, new_password: f.new_password.value } });
          f.reset();
          if (res?.status === "pending") {
            toast(translateText("Password change sent to the developer for approval.", lang));
            refreshPendingOwnerPw();
          } else {
            toast(t("password_changed", lang));
          }
        } catch (e) { showFieldErrors(f, e); }
      });
    };
  }
}

const STEPS = ["Create the Meta app", "Number and access token", "App secret and App ID", "Webhook verify token", "Connect the webhook", "Subscribe your account", "Test and diagnose", "Finish"];

export async function openWizard(ctx, reload, base, agentName, opts = {}) {
  const lang = ctx.state.user?.language || "en";
  let step = 0, st = await api(base);
  const L = (key) => t(key, lang);
  let forceOfficialWizard = false;
  let pollTimer = null;
  let currentQr = "";
  let currentEvoStatus = (st.evolution_connected && st.instance_name) ? "OPEN" : (st.instance_name ? "CONNECTING" : "UNCONFIGURED");
  let autoCheckedQr = currentEvoStatus === "OPEN";

  const stopPolling = () => {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const d = drawer({
    title: `WhatsApp line for ${esc(agentName)}`,
    wide: true,
    body: "",
    footer: `<button class="btn" id="back">${L("back")}</button><button class="btn primary" id="next">${L("next")}</button>`,
  });
  d.el.addEventListener("mm:drawer-close", () => {
    stopPolling();
    if (currentEvoStatus !== "OPEN") opts.onDismiss?.();
  }, { once: true });
  const link = (u, t) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`;
  const copy = (id) => `<button class="btn" type="button" data-copy="${id}">${L("copy_text")}</button>`;

  async function renderEvolutionDrawer() {
    d.el.querySelector("#back").style.display = "none";
    const nextBtn = d.el.querySelector("#next");
    nextBtn.textContent = L("close");
    nextBtn.onclick = () => { stopPolling(); d.close(); reload?.(); };

    const isConnected = currentEvoStatus === "OPEN";
    const badgeClass = isConnected ? "active" : "disabled";
    const badgeLabel = isConnected
      ? "Connected (OPEN)"
      : (currentQr ? "Scan QR Code" : (currentEvoStatus === "CLOSE" ? "Disconnected" : currentEvoStatus));
    const canDisconnect = Boolean(st.instance_name || st.evolution_connected || st.complete || st.provisioned);
    const evoIntroHtml = lang === "ar"
      ? `اربط هاتف واتساب الخاص بـ <b>${esc(agentName)}</b> عبر مسح رمز الاستجابة السريعة (QR). المزامنة السلبية مفعّلة (<span class="code">readMessages=false</span>، <span class="code">alwaysOnline=false</span>) ولا توجد رسوم لكل رسالة عبر واتساب.`
      : `Connect <b>${esc(agentName)}</b>'s WhatsApp phone by scanning a QR code. Passive mirroring is enabled (<span class="code">readMessages=false</span>, <span class="code">alwaysOnline=false</span>) and there are no per-message WhatsApp fees.`;

    d.body.innerHTML = `
      <div class="card evo-card-mb">
        <div class="page-head">
          <div>
            <h3>Evolution API &middot; WhatsApp QR Connection</h3>
            <p class="muted small">${evoIntroHtml}</p>
          </div>
          <span class="badge ${badgeClass}" id="evo-status-badge">${esc(badgeLabel)}</span>
        </div>
        <form id="evo-provision-form" novalidate class="form-narrow wa-form-mt">
          ${input("phone_number", "Phone Number (optional for QR)", st.display_number || "", { hint: "Leave as-is or blank to scan any WhatsApp phone via QR (e.g. 01020889951)." })}
          <div class="wa-btn-row">
            <button class="btn primary" type="submit" id="btn-evo-provision">
              ${st.instance_name ? "Generate / Refresh QR Code" : "Generate QR Code"}
            </button>
            ${st.instance_name || st.display_number ? `<button class="btn" type="button" id="btn-evo-sync">Sync Chats Now</button>` : ""}
            ${canDisconnect ? `<button class="btn danger" type="button" id="btn-evo-logout">Disconnect / Logout</button>` : ""}
          </div>
        </form>
        <div id="evo-feedback" class="small wa-form-mt" role="status"></div>
      </div>

      <div id="evo-qr-box" class="card evo-qr-box ${currentQr && !isConnected ? "" : "hidden"}">
        <h4>${lang === "ar" ? `امسح الرمز عبر واتساب على هاتف ${esc(agentName)}` : `Scan with WhatsApp on ${esc(agentName)}'s Phone`}</h4>
        <p class="muted small">${lang === "ar" ? "افتح واتساب &rsaquo; الأجهزة المرتبطة &rsaquo; ربط جهاز، ثم وجّه الكاميرا نحو رمز الاستجابة السريعة هذا:" : "Open WhatsApp &rsaquo; Linked Devices &rsaquo; Link a Device, then point the camera at this QR code:"}</p>
        <div class="evo-qr-frame">
          <img id="evo-qr-img" src="${esc(currentQr)}" alt="WhatsApp QR Code" class="evo-qr-img">
        </div>
        <p class="muted small" id="evo-qr-hint">Waiting for scan… status updates automatically every 4 seconds.</p>
      </div>

      <div class="card">
        <h4>Line Details</h4>
        <ul class="list">
          <li><span>Provider</span><span class="badge active">Evolution API (No WhatsApp Cost)</span></li>
          <li><span>Evolution Instance</span><span class="code">${esc(st.instance_name || "Not created yet")}</span></li>
          <li><span>Phone Number</span><span class="code">${esc(st.display_number || "—")}</span></li>
          <li><span>Verified / Connected At</span><span>${st.verified_at ? esc(fmtDate(st.verified_at)) : "Not connected yet"}</span></li>
          <li><span>Last Activity Received</span><span>${st.last_webhook_at ? esc(fmtDate(st.last_webhook_at)) : "Never"}</span></li>
        </ul>
        ${ctx.state.user?.role === "owner" || ctx.state.user?.role === "developer" ? `
        <div class="evo-drawer-foot">
          <button class="btn small" type="button" id="btn-switch-meta-wizard">Open Meta Cloud API Wizard Instead</button>
        </div>` : ""}
      </div>
    `;

    const setFeedback = (msg, isErr = false) => {
      const fb = d.body.querySelector("#evo-feedback");
      if (!fb) return;
      fb.className = "small " + (isErr ? "err" : "ok");
      fb.textContent = msg;
    };

    const startPolling = () => {
      stopPolling();
      pollTimer = setInterval(async () => {
        if (!document.body.contains(d.el)) {
          stopPolling();
          return;
        }
        try {
          const r = await api(base + "/evolution/qr");
          if (r.line) st = r.line;
          currentEvoStatus = r.status || currentEvoStatus;
          if (r.qr_code) currentQr = r.qr_code;
          if (r.status === "OPEN" || r.connected) {
            currentQr = "";
            currentEvoStatus = "OPEN";
            stopPolling();
            renderEvolutionDrawer();
            setFeedback("WhatsApp connected! Syncing recent chats into CRM…", false);
            reload?.();
            try {
              const syncRes = await api(base + "/evolution/sync", { method: "POST", body: {} });
              if (syncRes.line) st = syncRes.line;
              setFeedback(`Connected and synced (${syncRes.ingested || 0} new message(s) imported).`, false);
              reload?.();
            } catch { /* ignore background sync error */ }
          } else if (r.qr_code) {
            const img = d.body.querySelector("#evo-qr-img");
            const box = d.body.querySelector("#evo-qr-box");
            const badge = d.body.querySelector("#evo-status-badge");
            if (img) img.src = r.qr_code;
            if (box) box.classList.remove("hidden");
            if (badge) badge.textContent = "Scan QR Code";
            setFeedback("QR code ready. Scan it from WhatsApp on the phone.", false);
          }
        } catch {
          // ignore transient poll errors
        }
      }, 4000);
    };

    d.body.querySelector("#evo-provision-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const form = ev.target;
      const phone = form.phone_number.value.trim();
      const btn = d.body.querySelector("#btn-evo-provision");
      btn.disabled = true;
      setFeedback("Contacting Evolution API…", false);
      try {
        const r = await api(base + "/evolution/provision", { method: "POST", body: { phone_number: phone } });
        if (r.line) st = r.line;
        currentEvoStatus = r.status || "CONNECTING";
        currentQr = r.qr_code || "";
        await renderEvolutionDrawer();
        reload?.();
        if (currentEvoStatus === "OPEN") {
          setFeedback(`Connected to instance ${r.instance_name}!`, false);
        } else if (currentQr) {
          setFeedback("QR code generated. Scan it from WhatsApp on the agent's phone.", false);
          startPolling();
        } else {
          setFeedback(`Instance ${r.instance_name} ready (status: ${currentEvoStatus}).`, false);
          startPolling();
        }
      } catch (e) {
        btn.disabled = false;
        setFeedback(e.message || "Could not provision Evolution instance.", true);
      }
    };

    d.body.querySelector("#btn-evo-sync")?.addEventListener("click", async () => {
      setFeedback("Syncing messages from Evolution API…", false);
      try {
        const r = await api(base + "/evolution/sync", { method: "POST", body: {} });
        if (r.line) st = r.line;
        await renderEvolutionDrawer();
        setFeedback(`Synced ${r.fetched_records || 0} record(s), imported ${r.ingested || 0} new message(s).`, false);
        reload?.();
      } catch (e) {
        setFeedback(e.message || "Sync failed.", true);
      }
    });

    d.body.querySelector("#btn-evo-logout")?.addEventListener("click", async (ev) => {
      if (!await confirmDialog("Disconnect this WhatsApp session from Evolution API?", "Disconnect")) return;
      stopPolling();
      autoCheckedQr = true;
      const logoutBtn = ev.currentTarget;
      await withButtonLoading(logoutBtn, async () => {
        try {
          const r = await api(base + "/evolution/logout", { method: "POST", body: {} });
          if (r.line) st = r.line;
          currentQr = "";
          currentEvoStatus = "CLOSE";
          await renderEvolutionDrawer();
          setFeedback("Disconnected WhatsApp session.", false);
          reload?.();
        } catch (e) {
          setFeedback(e.message || "Could not disconnect.", true);
        }
      });
    });

    d.body.querySelector("#btn-switch-meta-wizard")?.addEventListener("click", () => {
      stopPolling();
      forceOfficialWizard = true;
      d.el.querySelector("#back").style.display = "";
      body();
    });

    if (!autoCheckedQr && !currentQr && !isConnected) {
      autoCheckedQr = true;
      setFeedback("Generating WhatsApp QR code…", false);
      api(base + "/evolution/provision", { method: "POST", body: {} }).then((r) => {
        if (!document.body.contains(d.el)) return;
        if (r.line) st = r.line;
        currentEvoStatus = r.status || "CONNECTING";
        currentQr = r.qr_code || "";
        renderEvolutionDrawer();
        if (currentEvoStatus === "OPEN" || r.connected) {
          currentQr = "";
          setFeedback(`Connected to instance ${r.instance_name}!`, false);
          reload?.();
        } else if (currentQr) {
          setFeedback("QR code ready. Scan it from WhatsApp on the phone.", false);
          startPolling();
        } else {
          setFeedback(`Instance ${r.instance_name} ready (status: ${currentEvoStatus}). Checking for QR…`, false);
          startPolling();
        }
      }).catch((e) => {
        if (!document.body.contains(d.el)) return;
        setFeedback(e.message || "Could not auto-generate QR. Click Generate QR Code to retry.", true);
      });
    }
  }

  function body() {
    if (!forceOfficialWizard && (st.provider === "evolution" || st.whatsapp_provider === "evolution")) {
      renderEvolutionDrawer();
      return;
    }
    const c = st.credentials;
    const isAr = lang === "ar";
    const panes = isAr ? [
      `<p>تدير شركة Meta منصة واتساب للأعمال الرسمية (WhatsApp Business Platform). يتم إنشاء حساب واتساب بواسطتك أولاً ثم ربطه هنا.${agentName ? ` يخص هذا الخط الوكيل <b>${esc(agentName)}</b> فقط: رقمه وبيانات اعتماده منفصلة؛ ويوجّه عنوان الاسترجاع المشترك الأحداث بأمان إلى الحساب المطابق.` : ""}</p><ol class="steps">
        <li>سجّل الدخول إلى ${link("https://developers.facebook.com", "developers.facebook.com")} وأنشئ تطبيقاً من نوع <b>Business</b>.</li>
        <li>في التطبيق، أضف منتج <b>WhatsApp</b> واربط حساب واتساب للأعمال (أو أنشئ حساباً جديداً).</li>
        <li>أضف رقم هاتف العمل. وللاختبار، توفّر Meta رقم اختبار مخصصاً.</li>
        <li>افتح <b>WhatsApp &rsaquo; API Setup</b>. ستنسخ قيمتين من هناك في الخطوة التالية.</li></ol>`,
      `<p>من قسم <b>WhatsApp &rsaquo; API Setup</b> انسخ <b>معرّف رقم الهاتف (Phone number ID)</b> (أرقام فقط، وليس رقم الهاتف) و<b>رمز الوصول (Access token)</b>. تنتهي صلاحية الرموز المؤقتة بعد نحو يوم واحد؛ وللحصول على اتصال دائم أنشئ رمز System User مع أذونات واتساب.</p>
        <form id="s2" novalidate>${input("phone_number_id", "Phone number ID", st.phone_number_id)}${input("access_token", c.access_token ? "Access token (saved; paste to replace)" : "Access token", "", { type: "password" })}<button class="btn primary">Save</button></form>`,
      `<p>افتح <b>App settings &rsaquo; Basic</b> في لوحة تحكم Meta وانسخ <b>سر التطبيق (App secret)</b>. يستخدم التطبيق هذا السر للتحقق من أن كل طلب Webhook وارد يأتي حقاً من Meta. وإذا كان لهذا الخط تطبيق Meta خاص به، فاستخدم سر ذلك التطبيق.</p>
        <form id="s3" novalidate>${input("app_secret", c.app_secret ? "App secret (saved; paste to replace)" : "App secret", "", { type: "password" })}${input("app_id", "App ID (optional, lets this wizard check Meta's settings)", st.app_id, { hint: "Shown at the top of App settings > Basic." })}<button class="btn primary">Save</button></form>`,
      `<p>تطلب Meta رمز تحقق (Verify token) عند تسجيل الـ Webhook. أنشئ رمزاً هنا والصقه في Meta في الخطوة التالية.</p>
        <div class="row"><div class="field"><label for="vt">Verify token</label><input id="vt" readonly value="${esc(st.verify_token)}" placeholder="not generated yet"></div>${st.verify_token ? copy("vt") : ""}<button class="btn primary" id="gen">${st.verify_token ? "Generate a new one" : "Generate"}</button></div>
        ${st.verify_token ? '<p class="muted small">إنشاء رمز جديد يعني ضرورة تحديثه في Meta أيضاً.</p>' : ""}`,
      `<p>في <b>WhatsApp &rsaquo; Configuration &rsaquo; Webhook</b> انقر على <b>Edit</b> وأدخل عنوان الاسترجاع المشترك هذا ورمز التحقق الخاص بهذا الخط:</p>
        <div class="field"><label for="cb">Callback URL</label><div class="row"><input id="cb" readonly value="${esc(st.callback_url)}">${copy("cb")}</div></div>
        <div class="field"><label for="vt2">Verify token</label><div class="row"><input id="vt2" readonly value="${esc(st.verify_token)}">${copy("vt2")}</div></div>
        <ol class="steps"><li>يمكن لكل تطبيق في Meta استخدام عنوان الاسترجاع نفسه. يتحقق الخادم من كل طلب باستخدام السر المحفوظ لمعرّف رقم الهاتف الوارد في الحدث ثم يوجّهه إلى ذلك الحساب. ويجب أن تتمكن Meta من الوصول إلى هذا العنوان عبر الإنترنت. وأثناء التطوير على جهازك، شغّل نفقاً (راجع <span class="code">docs/whatsapp-setup.md</span>) واستبدل المضيف أعلاه بعنوان النفق مع الإبقاء على <span class="code">${esc(st.callback_path)}</span>.</li>
        <li>انقر على <b>Verify and save</b>.</li><li>ضمن <b>Webhook fields</b>، اشترك في <b>messages</b>.</li></ol>
        <h4 class="mini">Check what Meta has registered</h4><p class="muted small">Needs the App ID and App secret from step 3.</p><button class="btn" id="chkhook">Check Meta's webhook settings</button><div id="chkres" class="small" role="status"></div>`,
      `<p>لا ترسل Meta الرسائل <b>الفعلية</b> إلا بعد <b>اشتراك تطبيقك في حساب واتساب للأعمال (WhatsApp Business Account)</b>. وإذا نجح اختبار الاتصال ولكن الرسائل لا تصل أبداً، فهذا هو السبب الأكثر شيوعاً.</p>
        <form id="s6" novalidate>${input("waba_id", "WhatsApp Business Account ID", st.waba_id, { hint: "WhatsApp > API Setup, next to the phone number." })}<button class="btn primary">Save</button></form>
        <div class="row"><button class="btn" id="chksub" type="button">Check subscription</button><button class="btn primary" id="dosub" type="button">Subscribe this app</button></div><div id="subres" class="small" role="status"></div>
        <p class="muted small">يتطلب رمز الوصول إذن <span class="code">whatsapp_business_management</span> لتنفيذ ذلك.</p>`,
      `<p>This asks Meta for your business number using the saved token and phone number ID.</p><button class="btn primary" id="test" ${c.access_token && c.phone_number_id ? "" : "disabled"}>Test connection</button>
        <p id="testresult" class="small" role="status">${st.verified_at ? "نجح آخر اختبار في " + esc(fmtDate(st.verified_at)) + "." : ""}</p>
        <h4 class="mini">Recent webhook problems</h4>${(st.issues || []).length ? `<ul class="list issues">${st.issues.map((i) => `<li class="stack"><div><b>${esc(i.reason.replace(/_/g, " "))}</b> &times;${i.count} <span class="muted small">${esc(fmtDate(i.at))}</span><br><span class="small">${esc(i.detail)}</span></div></li>`).join("")}</ul>` : '<p class="muted small">None recorded. If Meta never reaches this app nothing appears here, so check the callback URL and that the tunnel is running.</p>'}
        <p class="small">آخر رسالة واردة من Meta: <b>${st.last_webhook_at ? esc(fmtDate(st.last_webhook_at)) : "لم يُسجَّل"}</b></p>${c.access_token && c.phone_number_id ? "" : '<p class="muted small">Save the token and phone number ID first (step 2).</p>'}`,
      `<ul class="list">${[["Access token", c.access_token], ["Phone number ID", c.phone_number_id], ["App secret", c.app_secret], ["Verify token", c.verify_token], ["Connection test", !!st.verified_at]].map(([l, v]) => `<li><span>${esc(translateText(l, lang))}</span><span class="badge ${v ? "active" : "disabled"}">${esc(translateText(v ? "Done" : "Missing", lang))}</span></li>`).join("")}
        <li><span>Webhook received from Meta</span><span class="badge ${st.last_webhook_at ? "active" : "disabled"}">${st.last_webhook_at ? esc(fmtDate(st.last_webhook_at)) : esc(translateText("Not yet", lang))}</span></li></ul>
        <p>${st.complete ? (agentName ? `<b>اكتمل الإعداد.</b> تصل الرسائل المرسلة إلى هذا الرقم الآن مباشرةً إلى ${esc(agentName)}.` : "<b>اكتمل الإعداد.</b> تعرض صفحة واتساب الخاصة بالمالك المحادثات الآن.") : "أكمل العناصر الناقصة أعلاه. وحتى ذلك الحين تعرض صفحة واتساب إشعار «غير متصل»."}</p>
        ${st.last_webhook_at ? "" : '<p class="muted small">Send a WhatsApp message to the business number; the line above turns green when Meta reaches the webhook.</p>'}
        <button class="btn danger" id="clear">Clear saved WhatsApp credentials</button>`
    ] : [
      `<p>Meta runs the official WhatsApp Business Platform. The WhatsApp account is created by you first, then connected here.${agentName ? ` This line belongs to <b>${esc(agentName)}</b> only: its number and credentials are separate; the shared callback securely routes events to the matching account.` : ""}</p><ol class="steps">
        <li>Sign in at ${link("https://developers.facebook.com", "developers.facebook.com")} and create an app of type <b>Business</b>.</li>
        <li>In the app, add the <b>WhatsApp</b> product and attach (or create) a WhatsApp Business account.</li>
        <li>Add the business phone number. For testing, Meta provides a test number.</li>
        <li>Open <b>WhatsApp &rsaquo; API Setup</b>. You will copy two values from there in the next step.</li></ol>`,
      `<p>From <b>WhatsApp &rsaquo; API Setup</b> copy the <b>Phone number ID</b> (digits, not the phone number) and an <b>access token</b>. Temporary tokens expire after about a day; for a lasting connection create a System User token with WhatsApp permissions.</p>
        <form id="s2" novalidate>${input("phone_number_id", "Phone number ID", st.phone_number_id)}${input("access_token", c.access_token ? "Access token (saved; paste to replace)" : "Access token", "", { type: "password" })}<button class="btn primary">Save</button></form>`,
      `<p>Open <b>App settings &rsaquo; Basic</b> in the Meta dashboard and copy the <b>App secret</b>. The app uses it to check that every webhook request really comes from Meta. If this line has its own Meta app, use that app's secret.</p>
        <form id="s3" novalidate>${input("app_secret", c.app_secret ? "App secret (saved; paste to replace)" : "App secret", "", { type: "password" })}${input("app_id", "App ID (optional, lets this wizard check Meta's settings)", st.app_id, { hint: "Shown at the top of App settings > Basic." })}<button class="btn primary">Save</button></form>`,
      `<p>Meta asks for a verify token when you register the webhook. Generate one here and paste it into Meta in the next step.</p>
        <div class="row"><div class="field"><label for="vt">Verify token</label><input id="vt" readonly value="${esc(st.verify_token)}" placeholder="not generated yet"></div>${st.verify_token ? copy("vt") : ""}<button class="btn primary" id="gen">${st.verify_token ? "Generate a new one" : "Generate"}</button></div>
        ${st.verify_token ? '<p class="muted small">Generating a new token means updating it in Meta too.</p>' : ""}`,
      `<p>In <b>WhatsApp &rsaquo; Configuration &rsaquo; Webhook</b> click <b>Edit</b> and enter this shared callback URL and this line's verify token:</p>
        <div class="field"><label for="cb">Callback URL</label><div class="row"><input id="cb" readonly value="${esc(st.callback_url)}">${copy("cb")}</div></div>
        <div class="field"><label for="vt2">Verify token</label><div class="row"><input id="vt2" readonly value="${esc(st.verify_token)}">${copy("vt2")}</div></div>
        <ol class="steps"><li>Each Meta app may use this same callback. The server verifies each request with the secret saved for the phone number ID in the event and routes it to that account. Meta must reach this address from the internet. While developing on a computer, run a tunnel (see <span class="code">docs/whatsapp-setup.md</span>) and replace the host above with the tunnel's address, keeping <span class="code">${esc(st.callback_path)}</span>.</li>
        <li>Click <b>Verify and save</b>.</li><li>Under <b>Webhook fields</b>, subscribe to <b>messages</b>.</li></ol>
        <h4 class="mini">Check what Meta has registered</h4><p class="muted small">Needs the App ID and App secret from step 3.</p><button class="btn" id="chkhook">Check Meta's webhook settings</button><div id="chkres" class="small" role="status"></div>`,
      `<p>Meta only delivers <b>real</b> messages once your app is <b>subscribed to your WhatsApp Business Account</b>. If the connection test passes but messages never arrive, this is a very common cause.</p>
        <form id="s6" novalidate>${input("waba_id", "WhatsApp Business Account ID", st.waba_id, { hint: "WhatsApp > API Setup, next to the phone number." })}<button class="btn primary">Save</button></form>
        <div class="row"><button class="btn" id="chksub" type="button">Check subscription</button><button class="btn primary" id="dosub" type="button">Subscribe this app</button></div><div id="subres" class="small" role="status"></div>
        <p class="muted small">The access token needs the <span class="code">whatsapp_business_management</span> permission for this.</p>`,
      `<p>This asks Meta for your business number using the saved token and phone number ID.</p><button class="btn primary" id="test" ${c.access_token && c.phone_number_id ? "" : "disabled"}>Test connection</button>
        <p id="testresult" class="small" role="status">${st.verified_at ? "Last test passed " + esc(fmtDate(st.verified_at)) + "." : ""}</p>
        <h4 class="mini">Recent webhook problems</h4>${(st.issues || []).length ? `<ul class="list issues">${st.issues.map((i) => `<li class="stack"><div><b>${esc(i.reason.replace(/_/g, " "))}</b> &times;${i.count} <span class="muted small">${esc(fmtDate(i.at))}</span><br><span class="small">${esc(i.detail)}</span></div></li>`).join("")}</ul>` : '<p class="muted small">None recorded. If Meta never reaches this app nothing appears here, so check the callback URL and that the tunnel is running.</p>'}
        <p class="small">Last message received from Meta: <b>${st.last_webhook_at ? esc(fmtDate(st.last_webhook_at)) : "never"}</b></p>${c.access_token && c.phone_number_id ? "" : '<p class="muted small">Save the token and phone number ID first (step 2).</p>'}`,
      `<ul class="list">${[["Access token", c.access_token], ["Phone number ID", c.phone_number_id], ["App secret", c.app_secret], ["Verify token", c.verify_token], ["Connection test", !!st.verified_at]].map(([l, v]) => `<li><span>${l}</span><span class="badge ${v ? "active" : "disabled"}">${v ? "Done" : "Missing"}</span></li>`).join("")}
        <li><span>Webhook received from Meta</span><span class="badge ${st.last_webhook_at ? "active" : "disabled"}">${st.last_webhook_at ? esc(fmtDate(st.last_webhook_at)) : "Not yet"}</span></li></ul>
        <p>${st.complete ? (agentName ? `<b>Setup is complete.</b> Messages sent to this number now go straight to ${esc(agentName)}.` : "<b>Setup is complete.</b> The owner's WhatsApp page now shows conversations.") : "Finish the missing items above. Until then the WhatsApp page shows a &ldquo;not connected&rdquo; notice."}</p>
        ${st.last_webhook_at ? "" : '<p class="muted small">Send a WhatsApp message to the business number; the line above turns green when Meta reaches the webhook.</p>'}
        <button class="btn danger" id="clear">Clear saved WhatsApp credentials</button>`];
    d.body.innerHTML = `<div class="stepper" aria-label="Progress">${STEPS.map((s, i) => `<button class="btn" data-step="${i}" aria-pressed="${i === step}">${i + 1}. ${esc(translateText(s, lang))}</button>`).join("")}</div><h3>${esc(translateText(STEPS[step], lang))}</h3>${panes[step]}`;
    d.el.querySelector("#back").disabled = step === 0;
    d.el.querySelector("#next").textContent = step === STEPS.length - 1 ? L("close") : L("next");
    d.body.querySelectorAll("[data-step]").forEach((b) => (b.onclick = () => { step = Number(b.dataset.step); body(); }));
    d.body.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = async () => { try { await navigator.clipboard.writeText(d.body.querySelector("#" + b.dataset.copy).value); toast(L("copied")); } catch { toast(L("select_text_to_copy")); } }));
    const save = (id, fields) => { const f = d.body.querySelector(id); if (!f) return; f.onsubmit = async (ev) => { ev.preventDefault();
      const payload = Object.fromEntries(fields.map((k) => [k, f[k].value.trim()]).filter(([, v]) => v));
      try { st = await api(base, { method: "PUT", body: payload }); toast(L("save_short")); body(); reload?.(); } catch (e) { showFieldErrors(f, e); } }; };
    save("#s2", ["phone_number_id", "access_token"]); save("#s3", ["app_secret", "app_id"]); save("#s6", ["waba_id"]);
    const show = (sel, lines, good) => { const o = d.body.querySelector(sel); o.className = "small " + (good ? "ok" : "err"); o.innerHTML = lines.map((l) => `<p>${esc(l)}</p>`).join(""); };
    d.body.querySelector("#chkhook")?.addEventListener("click", async () => {
      show("#chkres", ["Asking Meta…"], true);
      try { const r = await api(base + "/check-webhook", { method: "POST", body: {} }); show("#chkres", [...r.verdict, ...(r.registered.length ? ["Registered with Meta: " + r.registered.map((x) => x.callback_url).join(", ")] : [])], r.ok); }
      catch (e) { show("#chkres", [e.message], false); }
    });
    const subscription = async (method) => { show("#subres", ["Asking Meta…"], true);
      try { const r = await api(base + "/subscription", { method, ...(method === "POST" ? { body: {} } : {}) }); show("#subres", [r.verdict, r.apps.length ? "Subscribed apps: " + r.apps.map((a) => a.name || a.id).join(", ") : "No apps are subscribed."], r.subscribed); }
      catch (e) { show("#subres", [e.message], false); } };
    d.body.querySelector("#chksub")?.addEventListener("click", () => subscription("GET"));
    d.body.querySelector("#dosub")?.addEventListener("click", () => subscription("POST"));
    d.body.querySelector("#gen")?.addEventListener("click", async () => { try { st = await api(base + "/verify-token", { method: "POST", body: {} }); body(); reload?.(); } catch (e) { toast(e.message); } });
    d.body.querySelector("#test")?.addEventListener("click", async () => {
      const out = d.body.querySelector("#testresult"); out.textContent = "Checking with Meta…";
      try { const r = await api(base + "/test", { method: "POST", body: {} }); st = r; body(); reload?.(); d.body.querySelector("#testresult").textContent = `Connected: ${r.verified_name || "business"} (${r.display_phone_number}).`; }
      catch (e) { out.textContent = e.message; out.className = "small err"; }
    });
    d.body.querySelector("#clear")?.addEventListener("click", async () => { if (!await confirmDialog(L("clear_credentials_confirm"), L("clear_credentials"))) return; try { st = await api(base, { method: "DELETE", body: {} }); step = 1; body(); reload?.(); } catch (e) { toast(e.message); } });
  }
  d.el.querySelector("#back").onclick = () => { step = Math.max(0, step - 1); body(); };
  d.el.querySelector("#next").onclick = () => { if (step === STEPS.length - 1) { stopPolling(); d.close(); reload(); } else { step += 1; body(); } };
  d.el.querySelector("[data-close]").addEventListener("click", () => { stopPolling(); reload(); });
  body();
}
