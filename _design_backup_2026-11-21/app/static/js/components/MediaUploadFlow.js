/**
 * 3-Step Media Upload Flow:
 * Step 1 (Dropzone): compact square frosted-glass box ("اسحب الصورة") over subtle gradient, click / drag-and-drop / Ctrl+V paste.
 * Step 2 (Queue): square <img>/<video> thumbnails (+ to add, ✕ to remove), inline red validation errors, Cancel & green Upload(N).
 * Step 3 (Uploading): progress state ("جاري الرفع i/N"), circular SVG progress ring per thumb, live cancel,
 *                     green check on done (collapsing back to dropzone), or red border + Retry on failure.
 */
import { currentLanguage } from "../i18n.js";

const IMAGE_MIMES = new Set(["image/jpeg", "image/jpg", "image/png", "image/webp"]);
const VIDEO_MIMES = new Set(["video/mp4", "video/webm"]);
const IMAGE_EXT_RE = /\.(jpe?g|png|webp)$/i;
const VIDEO_EXT_RE = /\.(mp4|webm)$/i;
const LIMIT_IMAGE = 15 * 1024 * 1024;
const LIMIT_VIDEO = 100 * 1024 * 1024;

function copy(lang) {
  const ar = lang === "ar";
  return {
    dropTitle: "اسحب الصورة",
    dropTitleVideoOnly: "اسحب الفيديو",
    tooltipBoth: ar
      ? "JPEG, PNG, WebP (حتى 15 ميجا) · MP4, WebM (حتى 100 ميجا) · يدعم اللصق Ctrl+V"
      : "JPEG, PNG, WebP (max 15 MB) · MP4, WebM (max 100 MB) · Paste with Ctrl+V",
    tooltipImage: ar
      ? "JPEG, PNG, WebP (حتى 15 ميجا) · يدعم اللصق Ctrl+V"
      : "JPEG, PNG, WebP (max 15 MB) · Paste with Ctrl+V",
    tooltipVideo: ar
      ? "MP4, WebM (حتى 100 ميجا)"
      : "MP4, WebM (max 100 MB)",
    cancel: "إلغاء",
    uploadCount: (n) => `رفع (${n})`,
    uploadingCount: (done, total) => `جاري الرفع ${done}/${total}`,
    retry: ar ? "إعادة المحاولة" : "Retry",
    addMore: ar ? "إضافة ملفات أخرى" : "Add more",
    remove: ar ? "إزالة" : "Remove",
    invalidType: ar
      ? "نوع الملف غير مدعوم. المسموح: JPEG, PNG, WebP, MP4, WebM"
      : "Unsupported file type. Allowed: JPEG, PNG, WebP, MP4, WebM",
    invalidImageOnly: ar ? "المسموح صور JPEG, PNG, WebP فقط." : "Only JPEG, PNG, or WebP images are allowed.",
    invalidVideoOnly: ar ? "المسموح فيديو MP4 أو WebM فقط." : "Only MP4 or WebM videos are allowed.",
    tooLarge: (maxMb) => (ar ? `حجم الملف أكبر من الحد الأقصى (${maxMb} ميجا).` : `File exceeds the ${maxMb} MB limit.`),
  };
}

function detectFileKind(file, acceptKinds) {
  const mime = String(file?.type || "").toLowerCase();
  const name = String(file?.name || "");
  let kind = null;
  if (IMAGE_MIMES.has(mime) || (!mime && IMAGE_EXT_RE.test(name))) kind = "image";
  else if (VIDEO_MIMES.has(mime) || (!mime && VIDEO_EXT_RE.test(name))) kind = "video";
  else if (IMAGE_EXT_RE.test(name) && mime.startsWith("image/")) kind = "image";
  else if (VIDEO_EXT_RE.test(name) && mime.startsWith("video/")) kind = "video";

  const c = copy(currentLanguage());
  if (!kind) {
    return { ok: false, kind: "unknown", error: c.invalidType };
  }
  if (!acceptKinds.includes(kind)) {
    return {
      ok: false,
      kind,
      error: acceptKinds.includes("image") && !acceptKinds.includes("video") ? c.invalidImageOnly : c.invalidVideoOnly,
    };
  }
  const limit = kind === "video" ? LIMIT_VIDEO : LIMIT_IMAGE;
  if (Number(file.size) > limit) {
    return { ok: false, kind, error: c.tooLarge(Math.round(limit / 1048576)) };
  }
  return { ok: true, kind, error: "" };
}

function fmtBytes(b) {
  const n = Number(b) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1048576).toFixed(1)} MB`;
}

function makeUploadIconSvg() {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("class", "mm-dropzone-icon-svg");
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "1.8");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = `<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>`;
  return s;
}

function makeProgressRingSvg(progress = 0) {
  const r = 13;
  const circ = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, Number(progress) || 0));
  const offset = circ - (pct / 100) * circ;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 34 34");
  svg.setAttribute("class", "mm-ring-svg");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<circle class="mm-ring-track" cx="17" cy="17" r="${r}"/><circle class="mm-ring-fill" cx="17" cy="17" r="${r}" stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"/>`;
  return { svg, circ };
}

export function createMediaUploadFlow({
  id = "",
  multiple = true,
  acceptKinds = ["image", "video"],
  compact = false,
  onUploadFile = null,
  onItemUploaded = null,
  onDeferredUploadClick = null,
} = {}) {
  const c = copy(currentLanguage());
  const acceptParts = [];
  if (acceptKinds.includes("image")) acceptParts.push("image/jpeg", "image/png", "image/webp");
  if (acceptKinds.includes("video")) acceptParts.push("video/mp4", "video/webm");

  const root = document.createElement("div");
  root.className = `mm-upload-flow${compact ? " is-compact" : ""}`;
  root.tabIndex = -1;

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.className = "mm-flow-file-input";
  if (id) fileInput.id = id;
  if (multiple) fileInput.multiple = true;
  if (acceptParts.length) fileInput.accept = acceptParts.join(",");
  fileInput.setAttribute("aria-hidden", "true");
  fileInput.tabIndex = -1;

  let items = []; // { id, file, kind, objectUrl, error, status: 'pending'|'uploading'|'done'|'error', progress, uploadError }
  let uploading = false;
  let activeAbortCtrl = null;
  let dragDepth = 0;
  let itemSeq = 0;
  let destroyed = false;

  // Step 1: Compact Square Dropzone
  const dropzone = document.createElement("div");
  dropzone.className = "mm-dropzone";
  dropzone.setAttribute("role", "button");
  dropzone.tabIndex = 0;
  const videoOnly = acceptKinds.includes("video") && !acceptKinds.includes("image");
  const dzTitle = videoOnly ? c.dropTitleVideoOnly : c.dropTitle;
  const dzTooltip = acceptKinds.includes("image") && acceptKinds.includes("video")
    ? c.tooltipBoth
    : videoOnly ? c.tooltipVideo : c.tooltipImage;
  dropzone.title = `${dzTitle} · ${dzTooltip}`;
  dropzone.setAttribute("aria-label", `${dzTitle} (${dzTooltip})`);

  const iconBox = document.createElement("div");
  iconBox.className = "mm-dropzone-icon";
  iconBox.appendChild(makeUploadIconSvg());

  const titleEl = document.createElement("div");
  titleEl.className = "mm-dropzone-title";
  titleEl.dir = "rtl";
  titleEl.textContent = dzTitle;

  dropzone.append(iconBox, titleEl);

  // Step 2 & 3: Square Thumbnails + Upload Actions
  const previewPanel = document.createElement("div");
  previewPanel.className = "mm-flow-preview";
  previewPanel.hidden = true;

  const stripEl = document.createElement("div");
  stripEl.className = "mm-flow-strip";

  const errorBanner = document.createElement("div");
  errorBanner.className = "mm-flow-error";
  errorBanner.setAttribute("role", "alert");
  errorBanner.hidden = true;

  const actionsBar = document.createElement("div");
  actionsBar.className = "mm-flow-actions";

  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn mm-flow-cancel-btn";
  cancelBtn.textContent = c.cancel;

  const uploadBtn = document.createElement("button");
  uploadBtn.type = "button";
  uploadBtn.className = "btn mm-flow-upload-btn";

  actionsBar.append(cancelBtn, uploadBtn);
  previewPanel.append(stripEl, errorBanner, actionsBar);
  root.append(fileInput, dropzone, previewPanel);

  function revokeItemUrl(it) {
    if (it?.objectUrl) {
      try { URL.revokeObjectURL(it.objectUrl); } catch { /* ignore */ }
      it.objectUrl = "";
    }
  }

  function clearQueue() {
    items.forEach(revokeItemUrl);
    items = [];
    fileInput.value = "";
    syncView();
  }

  function addFiles(fileList) {
    if (destroyed) return;
    const incoming = [...(fileList || [])].filter(Boolean);
    if (!incoming.length) return;
    if (!multiple) {
      items.forEach(revokeItemUrl);
      items = [];
    }
    const toProcess = multiple ? incoming : [incoming[0]];
    for (const file of toProcess) {
      const check = detectFileKind(file, acceptKinds);
      const itemId = `mfi-${++itemSeq}`;
      const objectUrl = check.kind === "image" || check.kind === "video" ? URL.createObjectURL(file) : "";
      items.push({
        id: itemId,
        file,
        kind: check.kind,
        objectUrl,
        error: check.ok ? "" : check.error,
        status: "pending",
        progress: 0,
        uploadError: "",
      });
    }
    fileInput.value = "";
    syncView();
  }

  function removeItem(itemId) {
    const idx = items.findIndex((x) => x.id === itemId);
    if (idx === -1) return;
    const [removed] = items.splice(idx, 1);
    revokeItemUrl(removed);
    syncView();
  }

  function syncStrip() {
    stripEl.replaceChildren();
    stripEl.hidden = !items.length;

    for (const it of items) {
      const card = document.createElement("div");
      card.className = [
        "mm-flow-thumb",
        it.error ? "is-invalid" : "",
        it.status === "uploading" ? "is-uploading" : "",
        it.status === "done" ? "is-done" : "",
        it.status === "error" ? "is-failed" : "",
      ].filter(Boolean).join(" ");
      card.dataset.thumbId = it.id;
      card.title = `${it.file.name || (it.kind === "video" ? "video" : "image")} (${fmtBytes(it.file.size)})`;

      if (it.kind === "image" && it.objectUrl) {
        const img = document.createElement("img");
        img.src = it.objectUrl;
        img.alt = it.file.name || "Photo";
        card.appendChild(img);
      } else if (it.kind === "video" && it.objectUrl) {
        const vid = document.createElement("video");
        vid.src = it.objectUrl;
        vid.muted = true;
        vid.playsInline = true;
        vid.preload = "metadata";
        const badge = document.createElement("span");
        badge.className = "mm-thumb-vid-tag";
        badge.textContent = "▶";
        card.append(vid, badge);
      } else {
        const unk = document.createElement("span");
        unk.className = "mm-thumb-unk";
        unk.textContent = "!";
        card.appendChild(unk);
      }

      if (it.status === "uploading") {
        const progOverlay = document.createElement("div");
        progOverlay.className = "mm-thumb-progress";
        const { svg } = makeProgressRingSvg(it.progress);
        progOverlay.appendChild(svg);
        card.appendChild(progOverlay);
      } else if (it.status === "done") {
        const check = document.createElement("span");
        check.className = "mm-thumb-check";
        check.textContent = "✓";
        check.setAttribute("aria-label", "Uploaded");
        card.appendChild(check);
      } else if (it.status === "error") {
        const retryOverlay = document.createElement("div");
        retryOverlay.className = "mm-thumb-retry-wrap";
        const retryBtn = document.createElement("button");
        retryBtn.type = "button";
        retryBtn.className = "mm-thumb-retry-btn";
        retryBtn.textContent = c.retry;
        retryBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          retryItem(it.id);
        });
        retryOverlay.appendChild(retryBtn);
        card.appendChild(retryOverlay);
      }

      if (!uploading && it.status !== "done") {
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "mm-thumb-rm";
        rm.textContent = "×";
        rm.title = c.remove;
        rm.setAttribute("aria-label", `${c.remove} ${it.file.name || "file"}`);
        rm.addEventListener("click", (ev) => {
          ev.stopPropagation();
          removeItem(it.id);
        });
        card.appendChild(rm);
      }

      stripEl.appendChild(card);
    }

    if (multiple && !uploading) {
      const addTile = document.createElement("button");
      addTile.type = "button";
      addTile.className = "mm-flow-add-thumb";
      addTile.textContent = "+";
      addTile.title = c.addMore;
      addTile.setAttribute("aria-label", c.addMore);
      addTile.addEventListener("click", () => fileInput.click());
      stripEl.appendChild(addTile);
    }
  }

  function updateThumbProgressDom(itemId, progress) {
    const thumb = stripEl.querySelector(`.mm-flow-thumb[data-thumb-id="${CSS.escape(itemId)}"]`);
    const fill = thumb?.querySelector(".mm-ring-fill");
    if (!fill) return;
    const r = 13;
    const circ = 2 * Math.PI * r;
    const pct = Math.max(0, Math.min(100, Number(progress) || 0));
    fill.setAttribute("stroke-dashoffset", (circ - (pct / 100) * circ).toFixed(2));
  }

  function syncActionsAndError() {
    const firstInvalid = items.find((x) => Boolean(x.error));
    const firstFailed = items.find((x) => x.status === "error" && x.uploadError);
    const errText = firstInvalid?.error || firstFailed?.uploadError || "";
    errorBanner.hidden = !errText;
    errorBanner.textContent = errText;

    const remainingCount = items.filter((x) => x.status !== "done").length;
    const failedCount = items.filter((x) => x.status === "error").length;

    cancelBtn.disabled = false;

    if (uploading) {
      const total = items.filter((x) => x.status === "uploading" || x.status === "done" || x.status === "pending").length;
      const doneSoFar = items.filter((x) => x.status === "done").length;
      const currentNum = Math.min(total, doneSoFar + 1);
      uploadBtn.classList.add("is-loading");
      uploadBtn.disabled = true;
      uploadBtn.textContent = c.uploadingCount(currentNum, Math.max(1, total));
    } else {
      uploadBtn.classList.remove("is-loading");
      if (failedCount > 0 && !firstInvalid) {
        uploadBtn.disabled = false;
        uploadBtn.textContent = `${c.retry} (${failedCount})`;
      } else {
        uploadBtn.disabled = Boolean(firstInvalid) || remainingCount === 0;
        uploadBtn.textContent = c.uploadCount(remainingCount || items.length);
      }
    }
  }

  function syncView() {
    const hasItems = items.length > 0;
    dropzone.hidden = hasItems;
    previewPanel.hidden = !hasItems;
    if (!hasItems) return;
    syncStrip();
    syncActionsAndError();
  }

  async function runUploadTargets(targets, uploaderFn) {
    const fn = uploaderFn || onUploadFile;
    if (!fn || !targets.length) return { uploaded: 0, failed: 0, aborted: false };
    if (items.some((x) => x.error)) return { uploaded: 0, failed: targets.length, aborted: false };

    uploading = true;
    activeAbortCtrl = new AbortController();
    let uploaded = 0;
    let failed = 0;
    let aborted = false;

    syncView();
    for (const it of targets) {
      if (activeAbortCtrl.signal.aborted || destroyed) {
        aborted = true;
        break;
      }
      it.status = "uploading";
      it.progress = 4;
      it.uploadError = "";
      syncStrip();
      syncActionsAndError();
      try {
        const res = await fn(it.file, {
          signal: activeAbortCtrl.signal,
          onProgress: (pct) => {
            it.progress = pct;
            updateThumbProgressDom(it.id, pct);
          },
        });
        it.status = "done";
        it.progress = 100;
        uploaded += 1;
        onItemUploaded?.(res, it);
      } catch (err) {
        if (err?.name === "AbortError" || activeAbortCtrl.signal.aborted) {
          aborted = true;
          break;
        }
        it.status = "error";
        it.uploadError = err?.message || "Upload failed.";
        failed += 1;
      }
    }

    uploading = false;
    activeAbortCtrl = null;
    if (aborted || destroyed) {
      return { uploaded, failed, aborted: true };
    }

    const anyRemainingError = items.some((x) => x.status === "error");
    syncStrip();
    syncActionsAndError();
    if (!anyRemainingError && items.every((x) => x.status === "done")) {
      setTimeout(() => {
        if (!destroyed && !uploading && items.length && items.every((x) => x.status === "done")) {
          clearQueue();
        }
      }, 450);
    }
    return { uploaded, failed, aborted: false };
  }

  async function retryItem(itemId) {
    if (uploading || !onUploadFile) return;
    const target = items.find((x) => x.id === itemId && x.status === "error" && !x.error);
    if (!target) return;
    await runUploadTargets([target], onUploadFile);
  }

  // Click to choose
  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => addFiles(fileInput.files));

  // Drag and drop on both dropzone and preview panel
  const onDragEnter = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragDepth += 1;
    dropzone.classList.add("is-dragover");
  };
  const onDragOver = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
    dropzone.classList.add("is-dragover");
  };
  const onDragLeave = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) dropzone.classList.remove("is-dragover");
  };
  const onDrop = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    dragDepth = 0;
    dropzone.classList.remove("is-dragover");
    if (uploading) return;
    addFiles(ev.dataTransfer?.files);
  };
  [dropzone, previewPanel].forEach((zone) => {
    zone.addEventListener("dragenter", onDragEnter);
    zone.addEventListener("dragover", onDragOver);
    zone.addEventListener("dragleave", onDragLeave);
    zone.addEventListener("drop", onDrop);
  });

  // Paste (Ctrl+V) support
  const handleClipboardPaste = (ev, fromDocument = false) => {
    if (destroyed) {
      document.removeEventListener("paste", docPasteHandler);
      return;
    }
    if (!root.isConnected || uploading) return;
    if (fromDocument) {
      const ae = document.activeElement;
      // Don't hijack pasting inside text inputs unless clipboard specifically holds media files
      const clipFiles = [...(ev.clipboardData?.files || [])];
      if (!clipFiles.length) return;
      if (ae && ae !== document.body && !root.contains(ae)) {
        const holder = root.closest(".drawer-holder, .m-sheet, .m-overlay, dialog") || document;
        if (!holder.contains(ae) && holder !== document) return;
      }
      if (!clipFiles.some((f) => f.type?.startsWith("image/") || f.type?.startsWith("video/"))) return;
      ev.preventDefault();
      addFiles(clipFiles);
      return;
    }
    const clipItems = [...(ev.clipboardData?.files || [])];
    if (clipItems.length) {
      ev.preventDefault();
      addFiles(clipItems);
    }
  };
  const docPasteHandler = (ev) => handleClipboardPaste(ev, true);
  root.addEventListener("paste", (ev) => handleClipboardPaste(ev, false));
  document.addEventListener("paste", docPasteHandler);

  cancelBtn.addEventListener("click", () => {
    if (uploading) {
      activeAbortCtrl?.abort();
      uploading = false;
    }
    clearQueue();
  });

  uploadBtn.addEventListener("click", async () => {
    if (uploading || items.some((x) => x.error)) return;
    const targets = items.filter((x) => x.status === "pending" || x.status === "error");
    if (!targets.length) return;
    if (onUploadFile) {
      await runUploadTargets(targets, onUploadFile);
    } else if (onDeferredUploadClick) {
      onDeferredUploadClick();
    }
  });

  // Cleanup when drawer closes or element detaches
  queueMicrotask(() => {
    const holder = root.closest(".drawer-holder, .m-overlay");
    if (holder) {
      holder.addEventListener("mm:drawer-close", destroy, { once: true });
    }
  });

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    document.removeEventListener("paste", docPasteHandler);
    activeAbortCtrl?.abort();
    items.forEach(revokeItemUrl);
    items = [];
  }

  return {
    el: root,
    hasFiles: () => items.length > 0,
    hasErrors: () => items.some((x) => Boolean(x.error)),
    getValidFiles: () => items.filter((x) => !x.error && x.status !== "done").map((x) => ({ file: x.file, kind: x.kind })),
    getPendingCount: () => items.filter((x) => !x.error && x.status !== "done").length,
    setUploader(fn) { onUploadFile = fn; },
    addFiles,
    clear: clearQueue,
    destroy,
    async uploadAll(uploaderFn) {
      const fn = uploaderFn || onUploadFile;
      if (fn) onUploadFile = fn;
      const targets = items.filter((x) => !x.error && (x.status === "pending" || x.status === "error"));
      if (!targets.length) return { uploaded: 0, failed: 0, aborted: false };
      return runUploadTargets(targets, fn);
    },
  };
}
