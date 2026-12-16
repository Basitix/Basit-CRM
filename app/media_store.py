"""Files and images for WhatsApp media: safe paths, atomic writes, image variants and their verification.
No database access here; media_lifecycle.py decides what to do and records it."""
import hashlib
import logging
import os
import uuid
from pathlib import Path

from flask import current_app
from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError, features

log = logging.getLogger("mm.media")
SUBDIRS = ("optimized", "thumbnails", "previews", "avatars")  # the received originals stay in the folder root
IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}
FORMATS = {"jpeg": ("image/jpeg", ".jpg"), "png": ("image/png", ".png"), "webp": ("image/webp", ".webp"),
           "avif": ("image/avif", ".avif")}
MAX_PIXELS = 80_000_000  # larger images are left alone rather than risking the host's memory
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

# purpose -> (longest side, quality for lossy WebP/JPEG, quality for AVIF)
PROFILES = {"thumb": (320, 70, 55), "preview": (1280, 75, 55), "initial": (1920, 82, 60),
            "monthly": (1600, 80, 55), "yearly": (1280, 70, 45)}


class MediaError(Exception):
    pass


def base_dir():
    p = Path(current_app.config["MEDIA_DIR"]) / "whatsapp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def path_of(rel):
    """Absolute path of a stored file; refuses anything that would leave the media folder."""
    base = base_dir().resolve()
    full = (base / rel).resolve()
    if base not in full.parents:
        raise MediaError("Path is outside the media folder.")
    return full


def exists(rel):
    try:
        return bool(rel) and path_of(rel).is_file()
    except MediaError:
        return False


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_name(subdir, ext):
    (base_dir() / subdir).mkdir(parents=True, exist_ok=True)
    return f"{subdir}/{uuid.uuid4().hex}{ext}"


def delete_file(rel):
    """Delete and verify. Returns (True, '') when the file is gone, else (False, reason)."""
    try:
        path = path_of(rel)
        path.unlink(missing_ok=True)
        if path.exists():
            return False, "The file still exists after deletion."
        return True, ""
    except (OSError, MediaError) as exc:
        return False, f"{exc.__class__.__name__}: {exc}"[:300]


def avif_available():
    return features.check("avif")


def pick_format(preference="auto"):
    if preference in ("auto", "avif") and avif_available():
        return "avif"
    return "webp"


def inspect(path):
    """(width, height, format) or raises MediaError. Decodes the whole image, so a truncated file fails."""
    try:
        with Image.open(path) as im:
            fmt = (im.format or "").lower()
            w, h = im.size
            im.load()
        if w < 1 or h < 1:
            raise MediaError("Image has no pixels.")
        return w, h, "jpeg" if fmt == "mpo" else fmt
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise MediaError(f"Cannot decode image: {exc.__class__.__name__}") from exc


def is_animated(path):
    try:
        with Image.open(path) as im:
            return bool(getattr(im, "is_animated", False)) and getattr(im, "n_frames", 1) > 1
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise MediaError(f"Cannot decode image: {exc.__class__.__name__}") from exc


def _prepared(src):
    """Opened, orientation-normalised copy. Metadata is dropped later by not passing it to save()."""
    im = Image.open(src)
    if im.width * im.height > MAX_PIXELS:
        raise MediaError("Image is too large to process safely.")
    im.load()
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)  # normalise orientation before the EXIF block (and its GPS data) is discarded
    return im, icc


def _has_alpha(im):
    return im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)


def _few_colours(im):
    small = im.convert("RGBA") if _has_alpha(im) else im.convert("RGB")
    return small.getcolors(maxcolors=4096) is not None  # screenshots / flat graphics


def _save(im, dest, fmt, quality, icc, lossless=False):
    kw = {}
    if icc and fmt in ("jpeg", "webp", "png", "avif"):
        kw["icc_profile"] = icc
    if fmt == "jpeg":
        im = im.convert("RGB")
        im.save(dest, "JPEG", quality=quality, optimize=True, progressive=True, **kw)
    elif fmt == "png":
        im.save(dest, "PNG", optimize=True, **kw)
    elif fmt == "webp":
        im.save(dest, "WEBP", quality=quality if not lossless else 100, lossless=lossless, method=4, **kw)
    elif fmt == "avif":
        im.save(dest, "AVIF", quality=quality, speed=7, **kw)
    else:
        raise MediaError(f"Unsupported output format {fmt}.")


def encode_variant(src_rel, purpose, subdir, preference="auto"):
    """Write a resized, metadata-free copy under `subdir`. Returns a dict, or None when no candidate is smaller than the
    source. Never upscales. Candidates are written beside their final name and renamed, so a crash leaves no half file."""
    longest, q_lossy, q_avif = PROFILES[purpose]
    src = path_of(src_rel)
    src_size = src.stat().st_size
    im, icc = _prepared(src)
    try:
        alpha = _has_alpha(im)
        flat = purpose not in ("thumb", "preview") and _few_colours(im)
        if max(im.size) > longest:
            scale = longest / max(im.size)
            im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if alpha else "RGB")
        if purpose in ("thumb", "preview"):
            plans = [("webp", q_lossy, False)]
        elif flat:  # screenshots keep their sharp edges: lossless WebP or optimised PNG
            plans = [("webp", 100, True), ("png", 0, False)]
        else:
            first = pick_format(preference)
            plans = [(first, q_avif if first == "avif" else q_lossy, False)]
            plans.append(("png", 0, False) if alpha else ("jpeg", q_lossy, False))
        best = None
        for fmt, quality, lossless in plans:
            mime, ext = FORMATS[fmt]
            rel = new_name(subdir, ext)
            final, tmp = path_of(rel), path_of(rel + ".part")
            try:
                _save(im, tmp, fmt, quality, icc, lossless)
            except Exception:  # an encoder that is missing or fails just means this candidate is not available
                tmp.unlink(missing_ok=True)
                continue
            size = tmp.stat().st_size
            if best and size >= best["size"]:
                tmp.unlink(missing_ok=True)
                continue
            os.replace(tmp, final)
            if best:
                path_of(best["rel"]).unlink(missing_ok=True)
            best = {"rel": rel, "size": size, "format": fmt, "mime": mime, "width": im.width, "height": im.height}
            if purpose in ("thumb", "preview") or size < src_size * 0.6:
                break  # clearly good enough; skip the slower fallback encoders
        if best:
            best["sha256"] = sha256_file(path_of(best["rel"]))
            log.debug("encoded %s of %s: %s -> %d bytes (%s)", purpose, src_rel, src_size, best["size"], best["format"])
        return best
    finally:
        im.close()


def verify_variant(rel, source_rel, max_side=None):
    """The candidate must decode, keep the aspect ratio, not exceed `max_side`, and look like the source.
    Returns (width, height). Raises MediaError otherwise."""
    path = path_of(rel)
    if not path.is_file() or path.stat().st_size == 0:
        raise MediaError("Optimized file is missing or empty.")
    w, h, _ = inspect(path)
    with Image.open(path_of(source_rel)) as src:
        src = ImageOps.exif_transpose(src)
        sw, sh = src.size
        if max_side and max(w, h) > max_side:
            raise MediaError("Optimized image exceeds its size limit.")
        if max(w, h) > max(sw, sh):
            raise MediaError("Optimized image was upscaled.")
        if abs(w / h - sw / sh) > 0.02 * (sw / sh) + 0.01:
            raise MediaError("Aspect ratio changed.")
        a = src.convert("RGB").resize((48, 48), Image.BILINEAR)
    with Image.open(path) as dst:
        b = dst.convert("RGBA")
        bg = Image.new("RGBA", b.size, (255, 255, 255, 255))  # transparency is compared against white on both sides
        b = Image.alpha_composite(bg, b).convert("RGB").resize((48, 48), Image.BILINEAR)
    diff = ImageChops.difference(a, b).convert("L")
    mean = sum(i * n for i, n in enumerate(diff.histogram())) / (48 * 48)
    if mean > 14:
        raise MediaError(f"Optimized image differs too much from the original (mean difference {mean:.0f}/255).")
    return w, h
