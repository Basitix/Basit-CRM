import { api, esc, fmtDate, toast, confirmDialog } from "./api.js";

const KINDS = [
  ["monthly", "Run Monthly Maintenance Now"], ["yearly", "Run Yearly Maintenance Now"], ["full", "Run Full Maintenance Now"],
  ["optimize", "Run Media Optimization Now"], ["retry_deletions", "Retry Pending Deletions"],
  ["clean_pfps", "Clean Client Profile Pictures"], ["clean_temp", "Clean Temporary Files"], ["integrity", "Run Storage Integrity Check"],
];
const KIND_LABEL = Object.fromEntries(KINDS.map(([k, l]) => [k, l.replace(/^Run | Now$/g, "")]));
const COUNTS = [["checked", "Checked"], ["processed", "Processed"], ["replaced", "Replaced"], ["deleted", "Deleted"],
  ["skipped", "Skipped"], ["failed", "Failed"], ["postponed", "Postponed"]];
const STEP = { backfill: "Queuing older images", deletions: "Deleting replaced files", optimize: "Optimizing queued images",
  monthly: "First-month replacement", yearly: "One-year optimization", retry_jobs: "Retrying failed jobs",
  clean_pfps: "Cleaning deleted/seasonal client PFPs", clean_temp: "Cleaning temporary files", integrity: "Checking file integrity", report: "Writing the report" };

export function bytes(n) {
  if (n == null) return "Unavailable";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0, v = Number(n);
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${u[i]}`;
}
const stat = (label, value, hint = "") => `<div class="stat"><b>${esc(String(value))}</b><span class="muted small">${esc(label)}${hint ? ` &middot; ${esc(hint)}` : ""}</span></div>`;
const active = (r) => r && (r.status === "queued" || r.status === "running");

function runSummary(r) {
  const mode = r.dry_run ? "Dry run (nothing changed)" : "Executed";
  const c = r.counters || {};
  const errors = (r.report?.errors || []).length;
  const state = r.status === "running" ? `Running: ${esc(STEP[r.step] || r.step || "starting")}` : r.status === "queued" ? "Waiting to start" :
    r.status === "failed" ? `Failed: ${esc(r.error)}` : errors ? `Finished with ${errors} problem${errors === 1 ? "" : "s"}` : "Finished";
  const bytesLine = r.dry_run
    ? (r.report?.bytes_in_scope != null ? `<p class="muted small">Images in scope hold ${bytes(r.report.bytes_in_scope)}. The real saving is only known once they are encoded.</p>` : "")
    : (c.saved_bytes ? `<p class="small">Space recovered: <b>${bytes(c.saved_bytes)}</b></p>` : "");
  const notes = (r.report?.notes || []).map((n) => `<p class="small">${esc(n)}</p>`).join("");
  const errs = errors ? `<details><summary class="small">Problems (${errors})</summary><ul class="small">${r.report.errors.map((e) => `<li><b>${esc(e.where)}</b>: ${esc(e.error)}</li>`).join("")}</ul></details>` : "";
  const integ = r.report?.integrity ? `<details><summary class="small">Integrity: ${r.report.integrity.problems.length} problem(s), ${r.report.integrity.orphan_count} unreferenced file(s) in the received folder, ${r.report.integrity.duplicate_groups} duplicate group(s)</summary><ul class="small">${r.report.integrity.problems.map((p) => `<li>Attachment #${p.media_id}: ${esc(p.problem)}</li>`).join("") || "<li>No problems found.</li>"}</ul><p class="muted small">Unreferenced files are only reported, never deleted automatically.</p></details>` : "";
  return `<div><b>${esc(KIND_LABEL[r.kind] || r.kind)}</b> <span class="badge ${r.status === "done" ? "active" : "disabled"}">${esc(mode)}</span>
    <span class="muted small">${esc(fmtDate(r.created_at))} &middot; ${r.trigger === "schedule" ? "scheduled" : "manual"}</span>
    <p class="small">${state}</p>
    <p class="small">${COUNTS.map(([k, l]) => `${l} ${c[k] ?? 0}`).join(" &middot; ")}</p>${bytesLine}${notes}${errs}${integ}</div>`;
}

export async function renderMediaSection(el, ctx) {
  let poll = null;
  const stop = () => { if (poll) clearTimeout(poll); poll = null; };
  async function load() {
    stop();
    let ov;
    try { ov = await api("/dev/media/overview"); } catch (e) { el.innerHTML = `<h2>Media &amp; Maintenance</h2><p class="muted">${esc(e.message || "Could not load.")}</p>`; return; }
    paint(ov);
    if (active(ov.runs[0])) poll = setTimeout(() => { if (el.isConnected) load(); }, 2500);
  }
  function paint(ov) {
    const s = ov.stats, cur = ov.runs[0], busy = active(cur), st = ov.settings;
    const pend = ov.pending_deletions, failed = ov.failed_jobs;
    el.innerHTML = `<h2>Media &amp; Maintenance</h2>
      <p class="muted small">Received images are optimized in the background; originals are replaced after 30 days and every replaced file is verified deleted. Maintenance keeps running if you leave this page or the app restarts.</p>
      ${s.failed_deletions ? `<div class="banner" role="status">${s.failed_deletions} replaced file(s) could not be deleted yet. They stay visible below and are retried automatically.</div>` : ""}
      <h3 class="section-title">Media storage</h3>
      <div class="grid">${[
        stat("WhatsApp media on disk", bytes(s.total_bytes)), stat("Originals", bytes(s.originals_bytes)), stat("Optimized", bytes(s.optimized_bytes)),
        stat("Thumbnails", bytes(s.thumbnail_bytes)), stat("Previews", bytes(s.preview_bytes)), stat("Client PFPs", bytes(s.avatars_bytes ?? 0)), stat("Temporary", bytes(s.temp_bytes)),
        stat("Images", bytes(s.image_bytes)), stat("Videos", bytes(s.video_bytes)), stat("Voice & audio", bytes(s.audio_bytes)), stat("Documents", bytes(s.document_bytes)),
        stat("Saved by optimization", bytes(s.saved_bytes), "vs. as received"), stat("Originals still kept", bytes(s.retained_originals_bytes), "during their first month"),
        stat("Optimized files", s.optimized_files), stat("Waiting for processing", s.awaiting), stat("Failed jobs", s.failed_jobs),
        stat("Due for first-month replacement", s.eligible_monthly), stat("Due for one-year optimization", s.eligible_yearly), stat("Protected", s.protected),
        stat("Originals deleted", s.deleted_originals), stat("Pending deletions", s.pending_deletions), stat("Failed deletions", s.failed_deletions),
      ].join("")}</div>
      <p class="muted small">Before optimization these images would use ${bytes((s.image_bytes || 0) + (s.saved_bytes || 0))}; now ${bytes(s.image_bytes)}. Image formats here: ${ov.formats.avif ? "AVIF and WebP" : "WebP only (AVIF encoder not available)"}. Videos, voice notes and documents are stored as received for now.</p>

      <h3 class="section-title">Maintenance</h3>
      <form id="mm-run" class="form-narrow" novalidate>
        <label class="check"><input type="radio" name="mode" value="dry" checked> <span>Dry run &mdash; show what would happen, change nothing</span></label>
        <label class="check"><input type="radio" name="mode" value="exec"> <span>Execute &mdash; do it for real</span></label>
        <div class="chips">${KINDS.map(([k, l]) => `<button class="btn ${k === "full" ? "primary" : ""}" type="button" data-kind="${k}" ${busy ? "disabled" : ""}>${esc(k === "retry_deletions" ? l : l)}</button>`).join("")}</div>
        ${busy ? '<p class="muted small">A cycle is running; start another when it finishes.</p>' : ""}
      </form>
      <p class="muted small">Automatic: monthly${ov.schedule.last_monthly_at ? ` (last ${esc(fmtDate(ov.schedule.last_monthly_at))})` : " (clock starts now)"}, yearly${ov.schedule.last_yearly_at ? ` (last ${esc(fmtDate(ov.schedule.last_yearly_at))})` : " (clock starts now)"}.</p>
      <div id="mm-current">${cur ? runSummary(cur) : '<p class="muted small">No maintenance has run yet.</p>'}</div>
      ${ov.runs.length > 1 ? `<details><summary class="small">Earlier runs (${ov.runs.length - 1})</summary>${ov.runs.slice(1).map((r) => `<div class="note">${runSummary(r)}</div>`).join("")}</details>` : ""}

      <h3 class="section-title">Pending deletions</h3>
      ${pend.length ? `<div class="table-wrap"><table><thead><tr><th>File</th><th>Why</th><th>Size</th><th>Tries</th><th>Last error</th></tr></thead><tbody>${pend.map((p) => `<tr><td class="code small">${esc(p.path)}</td><td>${esc(p.reason.replace(/_/g, " "))}</td><td>${bytes(p.bytes)}</td><td>${p.attempts}</td><td class="small">${esc(p.error || "waiting for its first attempt")}</td></tr>`).join("")}</tbody></table></div>
        <button class="btn" data-kind="retry_deletions" type="button" ${busy ? "disabled" : ""}>Retry now</button>` : '<p class="muted small">Nothing is waiting to be deleted.</p>'}

      <h3 class="section-title">Failed jobs</h3>
      ${failed.length ? `<div class="table-wrap"><table><thead><tr><th>Attachment</th><th>Stage</th><th>Tries</th><th>Reason</th><th></th></tr></thead><tbody>${failed.map((j) => `<tr><td>#${j.media_id}</td><td>${esc(j.kind)}</td><td>${j.attempts}</td><td class="small">${esc(j.error)}</td><td class="right"><button class="btn" data-retry-job="${j.id}" type="button">Retry</button></td></tr>`).join("")}</tbody></table></div>` : '<p class="muted small">No failed jobs. The currently shown version of every image stays available when a job fails.</p>'}

      <h3 class="section-title">Settings</h3>
      <form id="mm-settings" class="form-narrow" novalidate>
        <label class="field"><span>Image format</span><select name="image_format">${[["auto", "Automatic (AVIF when available, else WebP)"], ["avif", "AVIF"], ["webp", "WebP"]].map(([v, l]) => `<option value="${v}" ${st.image_format === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        ${[["min_savings_pct", "Smallest saving worth replacing a file (%)"], ["min_savings_kb", "Smallest saving worth replacing a file (KB)"], ["monthly_days", "First-month replacement after (days)"], ["yearly_days", "One-year optimization after (days)"], ["pfp_retention_days", "Client PFP seasonal retention (days)"], ["max_job_attempts", "Attempts before a job is marked failed"], ["pressure_cpu", "Postpone deep work above CPU (%)"], ["pressure_ram", "Postpone deep work above memory (%)"], ["job_batch", "Images processed per cycle of the media worker"]].map(([k, l]) => `<label class="field"><span>${l}</span><input type="number" name="${k}" value="${st[k]}"></label>`).join("")}
        <button class="btn primary">Save settings</button></form>`;

    const mode = () => el.querySelector('[name="mode"]:checked').value;
    el.querySelectorAll("[data-kind]").forEach((b) => (b.onclick = async () => {
      const kind = b.dataset.kind, dry = mode() === "dry";
      if (!dry) {
        const what = { monthly: `replace ${s.eligible_monthly} image(s) older than ${st.monthly_days} days with optimized versions and permanently delete the originals`,
          yearly: `compress ${s.eligible_yearly} image(s) older than one year further and delete their previous versions`,
          full: `run every maintenance stage: replace ${s.eligible_monthly} first-month image(s), optimize ${s.eligible_yearly} one-year image(s), delete the replaced files, clean seasonal client PFPs and temporary files, and check integrity`,
          optimize: "process every image still waiting for optimization", retry_deletions: `retry deleting ${s.pending_deletions} replaced file(s)`,
          clean_pfps: `remove cached client PFPs for deleted chats or conversations inactive for ${st.pfp_retention_days} days`,
          clean_temp: "delete seasonal expired client PFPs, abandoned temporary files and unreferenced by-products older than a day", integrity: "read every stored file and check it (read-only)" }[kind];
        if (!await confirmDialog(`This will ${what}. Deleted files cannot be recovered. Continue?`, "Execute")) return;
      }
      try { await api("/dev/media/maintenance", { method: "POST", body: { kind, dry_run: dry } }); toast(dry ? "Dry run started." : "Maintenance started."); load(); }
      catch (e) { toast(e.message || "Could not start."); }
    }));
    el.querySelectorAll("[data-retry-job]").forEach((b) => (b.onclick = async () => {
      try { await api(`/dev/media/jobs/${b.dataset.retryJob}/retry`, { method: "POST", body: {} }); toast("Queued again."); load(); } catch (e) { toast(e.message); }
    }));
    const f = el.querySelector("#mm-settings");
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      const body = { image_format: f.image_format.value };
      for (const k of ["min_savings_pct", "min_savings_kb", "monthly_days", "yearly_days", "pfp_retention_days", "max_job_attempts", "pressure_cpu", "pressure_ram", "job_batch"]) body[k] = f[k].value === "" ? NaN : Number(f[k].value);
      try { await api("/dev/media/settings", { method: "PUT", body }); toast("Saved."); load(); }
      catch (e) { const fields = e.fields || {}; toast(Object.values(fields)[0] || e.message || "Could not save."); }
    };
  }
  await load();
}
