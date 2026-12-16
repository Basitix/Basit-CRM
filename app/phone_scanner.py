"""Egyptian phone-number scanner for offline snapshot privacy filtering.

Normalizes Arabic-Indic/Persian digits and common separators, then checks for
Egyptian mobile numbers (010/011/012/015 in local, +20, 0020, or 20 prefix form)
and Egyptian landlines (02, 03, and 04x-09x governorate codes).

Known gaps (fail-closed structural mitigation):
- Numbers spelled in words (e.g., "زيرو عشرة ...")
- Numbers split across multiple consecutive messages
- Numbers embedded inside images, documents, or voice notes
For roles with policy `filter:no_phone`, client metadata and non-text media
attachments are excluded structurally from offline snapshots, and this scanner
acts as an automated safety net for message text.
"""
from __future__ import annotations

import re

SCANNER_VERSION = 1

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_SEPARATORS = re.compile(r"[\s.\-()_/\\|\u200e\u200f\u202a-\u202e\u2066-\u2069]+")

_MOBILE = re.compile(r"(?<!\d)(?:(?:\+?20|0020)1|01)[0125]\d{8}(?!\d)")
_LANDLINE = re.compile(r"(?<!\d)(?:(?:\+?20|0020)(?:2\d{8}|3\d{7}|[4-9]\d{8})|0(?:2\d{8}|3\d{7}|[4-9]\d{8}))(?!\d)")


def normalize_for_phone_scan(text: str | None) -> str:
    if not text or not isinstance(text, str):
        return ""
    return _SEPARATORS.sub("", text.translate(_ARABIC_DIGITS))


def has_phone(text: str | None) -> bool:
    """Return True if text appears to contain an Egyptian mobile or landline phone number."""
    if not text or not isinstance(text, str):
        return False
    normalized = normalize_for_phone_scan(text)
    if not normalized:
        return False
    return bool(_MOBILE.search(normalized) or _LANDLINE.search(normalized))


def scan_message_row(msg) -> bool:
    """Evaluate and set has_phone + scanner_version on a Message instance in-place."""
    flagged = has_phone(getattr(msg, "body", "") or "")
    msg.has_phone = bool(flagged)
    msg.scanner_version = SCANNER_VERSION
    return msg.has_phone


def rescan_messages(*, batch_size: int = 500, force: bool = False) -> dict[str, int]:
    """Re-scan stored Message rows whose scanner_version is outdated (or all rows if force=True)."""
    from .extensions import db
    from .models import Message

    scanned = 0
    flagged = 0
    updated = 0
    last_id = 0

    while True:
        q = Message.query.filter(Message.id > last_id)
        if not force:
            q = q.filter(Message.scanner_version != SCANNER_VERSION)
        rows = q.order_by(Message.id.asc()).limit(max(1, int(batch_size))).all()
        if not rows:
            break
        for row in rows:
            last_id = row.id
            old_flag = bool(row.has_phone)
            old_ver = int(row.scanner_version or 0)
            new_flag = scan_message_row(row)
            scanned += 1
            if new_flag:
                flagged += 1
            if old_flag != new_flag or old_ver != SCANNER_VERSION:
                updated += 1
        db.session.commit()

    return {
        "scanner_version": SCANNER_VERSION,
        "scanned": scanned,
        "flagged": flagged,
        "updated": updated,
    }
