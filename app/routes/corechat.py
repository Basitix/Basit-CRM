"""CoreChat API Blueprint.

Exposes stateless REST endpoints for the CoreChat Conversational AI Copilot:
- GET  /api/corechat/greeting: Personalized opening message with user's first name and starter chips.
- POST /api/corechat/query: Strictly stateless per-message NLU, tool-calling, and DB execution.
"""
import re
from flask import Blueprint, jsonify, request

from app.auth import current_user, login_required
from app.corechat import (
    DEFAULT_STARTER_QUERIES,
    handle_stateless_query,
)

bp = Blueprint("corechat", __name__, url_prefix="/api/corechat")


def _extract_first_name(user) -> str:
    """Extract a clean, human-friendly first name without raw role strings like 'Owner (المالك)'."""
    raw = (getattr(user, "display_name", None) or getattr(user, "name", None) or "").strip()
    # Strip parenthetical role suffixes if any
    raw = re.sub(r"\s*\([^)]*\)\s*", " ", raw).strip()
    if not raw or raw.lower() in ("owner", "admin", "user", "agent", "المالك", "الوكيل"):
        return ""
    return raw.split()[0]


def _extract_initials(user) -> str:
    first = _extract_first_name(user)
    if first:
        return first[0].upper()
    fallback = (getattr(user, "display_name", None) or getattr(user, "name", None) or "U").strip()
    return fallback[0].upper() if fallback else "U"


def _build_greeting_message(user) -> str:
    first_name = _extract_first_name(user)
    if first_name:
        return f"أهلاً {first_name} 👋 اكتب اللي بتدور عليه في العقارات أو العملاء وهجيبهولك فوراً."
    return "أهلاً بك 👋 اكتب اللي بتدور عليه في العقارات أو العملاء وهجيبهولك فوراً."


@bp.get("/greeting")
@login_required
def get_greeting():
    u = current_user()
    greeting_text = _build_greeting_message(u)
    first_name = _extract_first_name(u)
    initials = _extract_initials(u)

    return jsonify({
        "status": "success",
        "greeting": greeting_text,
        "reply_text": greeting_text,
        "user": {
            "name": u.display_name or u.name,
            "first_name": first_name,
            "initials": initials,
            "role": u.role,
            "account_code": u.account_code,
        },
        "suggested_queries": list(DEFAULT_STARTER_QUERIES),
    })


@bp.post("/query")
@login_required
def process_query():
    """Process a single self-contained user message strictly statelessly.

    Never merges, inherits, or carries over filters or domain state from prior messages.
    """
    u = current_user()
    data = request.get_json(silent=True) or {}

    if data.get("action") == "restart":
        greeting_text = _build_greeting_message(u)
        return jsonify({
            "status": "chat",
            "domain": "general",
            "reply_text": greeting_text,
            "headline": greeting_text,
            "applied_filters": [],
            "cards": [],
            "suggested_queries": list(DEFAULT_STARTER_QUERIES),
        })

    raw_query = (data.get("query") or data.get("message") or "").strip()
    resp = handle_stateless_query(u, raw_query)
    return jsonify(resp.model_dump())
