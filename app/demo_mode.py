"""Isolated in-memory DEMO mode for Basitix CRM (marketing previews & walkthroughs).

When enabled via `DEMO=1` / `DEMO=true` (or `app.config["DEMO_MODE"] = True`):
- Serves strictly synthetic seeded dummy data (fake names, +201000000xxx phones, fake properties).
- Intercepts all `/api/*` requests before any real PostgreSQL query, disk write, WhatsApp/email call,
  or Gemini API call can run — guaranteeing zero impact on real storage or external services.
- Automatically resets in-memory state on a schedule (default 30 min) or via `POST /api/demo/reset`.
"""
import copy
import os
import time
from datetime import datetime, timedelta, timezone

from flask import jsonify, request

DEMO_RESET_INTERVAL_SECONDS = int(os.environ.get("DEMO_RESET_SECONDS", "1800") or "1800")

_DEMO_STATE = {"loaded_at": 0.0, "data": None}


def is_demo_enabled(app=None):
    if app is not None and "DEMO_MODE" in app.config:
        return bool(app.config["DEMO_MODE"])
    raw = str(os.environ.get("DEMO", "")).strip().lower()
    return raw in ("1", "true", "yes", "on")


def _iso_ago(hours=0, minutes=0):
    dt = datetime.now(timezone.utc) - timedelta(hours=hours, minutes=minutes)
    return dt.isoformat()


def _iso_ahead(hours=2):
    dt = datetime.now(timezone.utc) + timedelta(hours=hours)
    return dt.isoformat()


def _build_seed_data():
    now_iso = _iso_ago(0)
    demo_user = {
        "code": "A001",
        "username": "demo",
        "display_name": "Demo Manager",
        "role": "owner",
        "status": "active",
        "language": "en",
        "must_change_password": False,
        "permissions": [
            "property.view_published", "property.add_hq", "property.edit_permitted",
            "property.delete_hq", "inventory.manage_entries", "whatsapp.view_assigned",
            "whatsapp.send", "clients.manage_all", "agents.view", "ai.review_suggestions",
            "ai.set_mode", "properties.assign",
        ],
    }

    properties = [
        {
            "code": "AAA-000001",
            "title": "Sunlit 3BR Apartment in Fifth Settlement",
            "property_type": "apartment",
            "transaction": "sale",
            "price": 5200000,
            "currency": "EGP",
            "area": 185,
            "area_unit": "m2",
            "price_per_meter": 28108,
            "down_payment": 780000,
            "installments_years": 7,
            "delivery_year": 2027,
            "bedrooms": 3,
            "bathrooms": 2,
            "floor": "3",
            "furnishing": "semi_furnished",
            "availability": "available",
            "city": "Cairo",
            "address": "New Cairo, Fifth Settlement, District 5",
            "description": "Corner 3-bedroom apartment overlooking landscaped park with underground parking.",
            "ad": "For Sale — Sunlit 3BR Apartment in Fifth Settlement (185 m²)\nPrice: 5,200,000 EGP | 15% down payment, 7 years installments.\nRef: AAA-000001",
            "formatted_ad": "For Sale — Sunlit 3BR Apartment in Fifth Settlement (185 m²)\nPrice: 5,200,000 EGP | 15% down payment, 7 years installments.\nRef: AAA-000001",
            "status": "published",
            "source": "Direct",
            "ai_enabled": True,
            "created_by_code": "A001",
            "created_at": _iso_ago(48),
            "updated_at": _iso_ago(6),
            "custom": {},
            "media": [],
            "inventories": [{"code": "AAB", "name": "New Cairo Apartments", "color": "#4B4EFC"}],
        },
        {
            "code": "AAA-000002",
            "title": "Standalone Garden Villa in Sheikh Zayed",
            "property_type": "villa",
            "transaction": "sale",
            "price": 14800000,
            "currency": "EGP",
            "area": 360,
            "area_unit": "m2",
            "price_per_meter": 41111,
            "down_payment": 2200000,
            "installments_years": 8,
            "delivery_year": 2026,
            "bedrooms": 4,
            "bathrooms": 4,
            "floor": "G+1",
            "furnishing": "unfurnished",
            "availability": "available",
            "city": "Giza",
            "address": "Sheikh Zayed, West Compound",
            "description": "Private garden villa with double-height living area and driver room.",
            "ad": "Standalone Villa in Sheikh Zayed — 360 m² built-up + private garden.\n14,800,000 EGP | Ready 2026.\nRef: AAA-000002",
            "formatted_ad": "Standalone Villa in Sheikh Zayed — 360 m² built-up + private garden.\n14,800,000 EGP | Ready 2026.\nRef: AAA-000002",
            "status": "published",
            "source": "Developer",
            "ai_enabled": True,
            "created_by_code": "A001",
            "created_at": _iso_ago(72),
            "updated_at": _iso_ago(12),
            "custom": {},
            "media": [],
            "inventories": [{"code": "AAC", "name": "Featured Villas", "color": "#1f7a5a"}],
        },
        {
            "code": "AAA-000003",
            "title": "Modern 2BR Duplex in Maadi Degla",
            "property_type": "duplex",
            "transaction": "rent",
            "price": 42000,
            "currency": "EGP",
            "area": 160,
            "area_unit": "m2",
            "bedrooms": 2,
            "bathrooms": 2,
            "floor": "1",
            "furnishing": "furnished",
            "availability": "available",
            "city": "Cairo",
            "address": "Maadi, Degla",
            "description": "Fully furnished duplex on a quiet tree-lined street near international schools.",
            "ad": "For Rent in Maadi Degla — Modern 2BR Furnished Duplex (160 m²)\n42,000 EGP / month.\nRef: AAA-000003",
            "formatted_ad": "For Rent in Maadi Degla — Modern 2BR Furnished Duplex (160 m²)\n42,000 EGP / month.\nRef: AAA-000003",
            "status": "published",
            "source": "Owner",
            "ai_enabled": True,
            "created_by_code": "A002",
            "created_at": _iso_ago(96),
            "updated_at": _iso_ago(24),
            "custom": {},
            "media": [],
            "inventories": [],
        },
        {
            "code": "AAA-000004",
            "title": "Administrative Office in Nasr City",
            "property_type": "office",
            "transaction": "sale",
            "price": 3950000,
            "currency": "EGP",
            "area": 115,
            "area_unit": "m2",
            "bedrooms": 0,
            "bathrooms": 1,
            "floor": "5",
            "furnishing": "semi_furnished",
            "availability": "reserved",
            "city": "Cairo",
            "address": "Nasr City, Abbas El Akkad",
            "description": "Finished administrative office with reception and 3 glass-partitioned rooms.",
            "ad": "Administrative Office in Nasr City — 115 m², finished, prime location.\n3,950,000 EGP.\nRef: AAA-000004",
            "formatted_ad": "Administrative Office in Nasr City — 115 m², finished, prime location.\n3,950,000 EGP.\nRef: AAA-000004",
            "status": "published",
            "source": "Direct",
            "ai_enabled": False,
            "created_by_code": "A001",
            "created_at": _iso_ago(120),
            "updated_at": _iso_ago(30),
            "custom": {},
            "media": [],
            "inventories": [],
        },
    ]

    inventories = [
        {"code": "AAB", "name": "New Cairo Apartments", "color": "#4B4EFC", "account": "A001", "status": "active", "entries": 1},
        {"code": "AAC", "name": "Featured Villas", "color": "#1f7a5a", "account": "A001", "status": "active", "entries": 1},
    ]

    agents = [
        {"code": "A001", "name": "Demo Manager", "role": "owner", "count": 3},
        {"code": "A002", "name": "Nadia Mansour", "role": "agent", "count": 2},
        {"code": "A003", "name": "Tarek El-Sayed", "role": "agent", "count": 1},
    ]

    clients = [
        {
            "id": 101,
            "name": "Hossam Fathy",
            "label": "Hossam Fathy",
            "phone": "+201000000101",
            "display_phone": "+20 100 000 0101",
            "owner_agent": {"code": "A001", "name": "Demo Manager"},
            "chat_agent_code": "A001",
            "primary_conversation_id": 501,
            "has_history": True,
            "has_conflict": False,
            "inquiries_count": 2,
            "viewings_count": 1,
            "last_message_at": _iso_ago(0, 18),
            "notes": "Looking for a 3BR in New Cairo before Q3.",
            "can_edit_notes": True,
            "waitlist_summary": {
                "count": 1,
                "fulfilled": True,
                "match_count": 1,
                "top_match": {
                    "code": "AAA-000001",
                    "title": "Sunlit 3BR Apartment in Fifth Settlement",
                    "formatted_ad": properties[0]["formatted_ad"],
                },
            },
            "waitlist": [
                {
                    "id": 901,
                    "governorate": "Cairo",
                    "district": "New Cairo",
                    "budget_min": 4500000,
                    "budget_max": 6000000,
                    "currency": "EGP",
                    "property_type": "apartment",
                    "intent": "buy",
                    "status": "fulfilled",
                    "fulfilled": True,
                    "match_count": 1,
                    "matching_properties": [
                        {
                            "code": "AAA-000001",
                            "title": properties[0]["title"],
                            "city": "Cairo",
                            "address": properties[0]["address"],
                            "price": properties[0]["price"],
                            "currency": "EGP",
                            "ad": properties[0]["ad"],
                            "formatted_ad": properties[0]["formatted_ad"],
                            "href": "#workspace/AAA-000001",
                        }
                    ],
                }
            ],
        },
        {
            "id": 102,
            "name": "Mona Abdelrahman",
            "label": "Mona Abdelrahman",
            "phone": "+201000000102",
            "display_phone": "+20 100 000 0102",
            "owner_agent": {"code": "A002", "name": "Nadia Mansour"},
            "chat_agent_code": "A002",
            "primary_conversation_id": 502,
            "has_history": True,
            "has_conflict": False,
            "inquiries_count": 1,
            "viewings_count": 0,
            "last_message_at": _iso_ago(2),
            "notes": "Interested in Sheikh Zayed standalone villas.",
            "can_edit_notes": True,
            "waitlist_summary": {"count": 1, "fulfilled": False, "match_count": 0, "top_match": None},
            "waitlist": [
                {
                    "id": 902,
                    "governorate": "Giza",
                    "district": "Sheikh Zayed",
                    "budget_min": 8000000,
                    "budget_max": 10000000,
                    "currency": "EGP",
                    "property_type": "villa",
                    "intent": "buy",
                    "status": "confirmed",
                    "fulfilled": False,
                    "match_count": 0,
                    "matching_properties": [],
                }
            ],
        },
        {
            "id": 103,
            "name": "Youssef Nabil",
            "label": "Youssef Nabil",
            "phone": "+201000000103",
            "display_phone": "+20 100 000 0103",
            "owner_agent": {"code": "A001", "name": "Demo Manager"},
            "chat_agent_code": "A001",
            "primary_conversation_id": 503,
            "has_history": True,
            "has_conflict": False,
            "inquiries_count": 1,
            "viewings_count": 0,
            "last_message_at": _iso_ago(5),
            "notes": "",
            "can_edit_notes": True,
            "waitlist_summary": {"count": 0, "fulfilled": False, "match_count": 0, "top_match": None},
            "waitlist": [],
        },
    ]

    conversations = [
        {
            "id": 501,
            "contact_id": 101,
            "contact_name": "Hossam Fathy",
            "contact_phone": "+201000000101",
            "agent_code": "A001",
            "unread_count": 1,
            "last_message_at": _iso_ago(0, 18),
            "last_message_preview": "Is the 3BR in Fifth Settlement still available for viewing?",
            "last_message_direction": "in",
            "messages": [
                {
                    "id": 7001,
                    "direction": "in",
                    "body": "Hello, I saw the Fifth Settlement 3BR apartment.",
                    "created_at": _iso_ago(1),
                    "status": "read",
                },
                {
                    "id": 7002,
                    "direction": "out",
                    "body": "Welcome! Yes, it is available at 5.2M EGP with 7-year installments.",
                    "created_at": _iso_ago(0, 40),
                    "status": "read",
                },
                {
                    "id": 7003,
                    "direction": "in",
                    "body": "Is the 3BR in Fifth Settlement still available for viewing?",
                    "created_at": _iso_ago(0, 18),
                    "status": "received",
                },
            ],
        },
        {
            "id": 502,
            "contact_id": 102,
            "contact_name": "Mona Abdelrahman",
            "contact_phone": "+201000000102",
            "agent_code": "A002",
            "unread_count": 0,
            "last_message_at": _iso_ago(2),
            "last_message_preview": "Thank you, please notify me when a matching villa is listed.",
            "last_message_direction": "in",
            "messages": [
                {
                    "id": 7004,
                    "direction": "in",
                    "body": "Thank you, please notify me when a matching villa is listed.",
                    "created_at": _iso_ago(2),
                    "status": "read",
                },
            ],
        },
    ]

    viewings = [
        {
            "id": 801,
            "client_id": 101,
            "client_name": "Hossam Fathy",
            "client_phone": "+201000000101",
            "agent_code": "A001",
            "agent_name": "Demo Manager",
            "property_code": "AAA-000001",
            "property_title": properties[0]["title"],
            "scheduled_at": _iso_ahead(3),
            "status": "scheduled",
            "feedback_text": "",
        }
    ]

    return {
        "user": demo_user,
        "properties": properties,
        "inventories": inventories,
        "agents": agents,
        "clients": clients,
        "conversations": conversations,
        "viewings": viewings,
        "activity": [
            {
                "id": 3001,
                "type": "waitlist.fulfilled",
                "description": "Waitlist match for Hossam Fathy: Sunlit 3BR Apartment in Fifth Settlement",
                "link": "#clients/101",
                "property_code": "AAA-000001",
                "created_at": now_iso,
                "read": False,
                "meta": {
                    "client_id": 101,
                    "client_name": "Hossam Fathy",
                    "client_phone": "+201000000101",
                    "conversation_id": 501,
                    "agent_code": "A001",
                    "property_code": "AAA-000001",
                    "property_title": properties[0]["title"],
                    "ad_text": properties[0]["ad"],
                },
            }
        ],
    }


def get_demo_store(force_reset=False):
    now = time.monotonic()
    if (
        force_reset
        or _DEMO_STATE["data"] is None
        or (now - _DEMO_STATE["loaded_at"]) >= DEMO_RESET_INTERVAL_SECONDS
    ):
        _DEMO_STATE["data"] = _build_seed_data()
        _DEMO_STATE["loaded_at"] = now
    return _DEMO_STATE["data"]


def _demo_agents_overview(range_key="month"):
    today = datetime.now(timezone.utc).date()
    days = {"week": 7, "month": 30, "6months": 180, "year": 365}.get(range_key, 14)
    start = today - timedelta(days=days - 1)
    return {
        "timezone": "Africa/Cairo",
        "range": range_key,
        "start": start.isoformat(),
        "end": today.isoformat(),
        "kpis": {
            "total_incoming": 148,
            "total_replies": 139,
            "response_rate": 93.9,
            "avg_response_seconds": 195,
            "active_agents": 2,
        },
        "agents": [
            {
                "code": "A002",
                "name": "Nadia Mansour",
                "incoming": 86,
                "replies": 82,
                "response_rate": {"rate": 95.3, "replied": 82, "total": 86, "pending": 1},
                "avg_response_seconds": 165,
                "availability": "full",
            },
            {
                "code": "A003",
                "name": "Tarek El-Sayed",
                "incoming": 62,
                "replies": 57,
                "response_rate": {"rate": 91.9, "replied": 57, "total": 62, "pending": 2},
                "avg_response_seconds": 235,
                "availability": "full",
            },
        ],
    }


def init_demo_mode(app):
    """Register the isolated in-memory DEMO interceptor when DEMO mode is active."""
    if not is_demo_enabled(app):
        return

    @app.before_request
    def _demo_api_guard():
        path = request.path or ""
        if not path.startswith("/api/"):
            return None

        store = get_demo_store(force_reset=(request.args.get("demo_reset") == "1"))
        method = request.method.upper()

        if path == "/api/demo/reset" and method == "POST":
            get_demo_store(force_reset=True)
            return jsonify(ok=True, demo_mode=True, reset=True)

        # Auth & session
        if path == "/api/auth/me":
            return jsonify(
                user=store["user"],
                csrf="demo-csrf-token",
                app_name="بسيط CRM",
                demo_mode=True,
            )
        if path in ("/api/auth/login", "/api/auth/logout"):
            return jsonify(ok=True, user=store["user"], csrf="demo-csrf-token", demo_mode=True)
        if path == "/api/auth/language" and method == "PATCH":
            body = request.get_json(silent=True) or {}
            if body.get("language") in ("en", "ar"):
                store["user"]["language"] = body["language"]
            return jsonify(ok=True, user=store["user"], demo_mode=True)
        if path == "/api/auth/notifications":
            return jsonify(ok=True, notifications={}, demo_mode=True)

        # Dashboard & Activity
        if path == "/api/dashboard":
            return jsonify(
                account=store["user"],
                permissions=store["user"]["permissions"],
                overview={
                    "published_properties": len(store["properties"]),
                    "total_clients": len(store["clients"]),
                    "unread_messages": sum(c["unread_count"] for c in store["conversations"]),
                    "upcoming_viewings": len(store["viewings"]),
                },
                owner={"active_agents": 2, "open_conflicts": 0},
                demo_mode=True,
            )
        if path == "/api/activity":
            unread = sum(1 for a in store["activity"] if not a["read"])
            return jsonify(
                items=store["activity"],
                unread=unread,
                whatsapp_unread=sum(c["unread_count"] for c in store["conversations"]),
                incoming_messages=[],
                unread_conversation_ids=[c["id"] for c in store["conversations"] if c["unread_count"] > 0],
                demo_mode=True,
            )
        if path == "/api/activity/read" and method == "POST":
            body = request.get_json(silent=True) or {}
            ids = set(body.get("ids") or [])
            for a in store["activity"]:
                if not ids or a["id"] in ids:
                    a["read"] = True
            return jsonify(ok=True, demo_mode=True)

        # Properties & Fields & Inventories
        if path == "/api/properties/filter-options":
            return jsonify(
                cities=["Cairo", "Giza"],
                city_counts={"Cairo": 3, "Giza": 1},
                district_counts={"Cairo::New Cairo": 1, "Cairo::Maadi": 1, "Cairo::Nasr City": 1, "Giza::Sheikh Zayed": 1},
                sources=["Direct", "Developer", "Owner"],
                availability=["available", "reserved", "sold"],
                property_types=["apartment", "villa", "duplex", "office"],
            )
        if path == "/api/fields":
            return jsonify(fields=[], types=["text", "number", "select"], scope="AAA", core=[], core_fields=[])
        if path == "/api/properties" and method == "GET":
            q = (request.args.get("q") or "").strip().lower()
            items = store["properties"]
            if q:
                items = [p for p in items if q in p["title"].lower() or q in p["address"].lower() or q in p["code"].lower()]
            return jsonify(items=items, page=1, per_page=25, total=len(items), demo_mode=True)
        if path == "/api/properties" and method == "POST":
            body = request.get_json(silent=True) or {}
            code = f"AAA-{len(store['properties']) + 1:06d}"
            item = {
                "code": code,
                "title": (body.get("title") or "Demo Property").strip(),
                "property_type": body.get("property_type") or "apartment",
                "transaction": body.get("transaction") or "sale",
                "price": body.get("price") or 0,
                "currency": "EGP",
                "city": body.get("city") or "Cairo",
                "address": body.get("address") or "",
                "availability": body.get("availability") or "available",
                "description": body.get("description") or "",
                "ad": body.get("ad") or "",
                "formatted_ad": body.get("ad") or f"{body.get('title') or 'Demo Property'}\nRef: {code}",
                "status": "published",
                "created_by_code": "A001",
                "created_at": _iso_ago(0),
                "updated_at": _iso_ago(0),
                "custom": {},
                "media": [],
                "inventories": [],
            }
            store["properties"].insert(0, item)
            return jsonify(property=item, demo_mode=True), 201
        if path.startswith("/api/properties/"):
            parts = path.split("/")
            code = parts[3] if len(parts) > 3 else ""
            prop = next((p for p in store["properties"] if p["code"] == code), None)
            if prop:
                return jsonify(property=prop, items=[], demo_mode=True)
        if path == "/api/inventories" and method == "GET":
            return jsonify(inventories=store["inventories"], demo_mode=True)

        # Clients, Conflicts & Viewings
        if path == "/api/clients/agents":
            return jsonify(
                agents=store["agents"],
                owner_inbox={"code": "A001", "name": "Demo Manager", "count": 2},
                all_count=len(store["clients"]),
                unassigned_count=0,
                open_conflicts_count=0,
                selected_inbox="all",
                demo_mode=True,
            )
        if path == "/api/clients/forward-targets":
            q = (request.args.get("q") or "").strip().lower()
            rows = store["clients"]
            if q:
                rows = [c for c in rows if q in c["name"].lower() or q in c["phone"].lower()]
            return jsonify(clients=[
                {
                    "id": c["id"], "label": c["label"], "name": c["name"],
                    "phone": c["phone"], "display_phone": c["display_phone"],
                    "conversation_id": c["primary_conversation_id"],
                    "agent_code": c["chat_agent_code"], "owner_agent": c["owner_agent"],
                }
                for c in rows
            ], demo_mode=True)
        if path == "/api/clients" and method == "GET":
            tab = (request.args.get("tab") or "all").lower()
            q = (request.args.get("q") or "").strip().lower()
            rows = store["clients"]
            if tab == "waitlist":
                rows = [c for c in rows if c["waitlist_summary"]["count"] > 0]
            elif tab == "assigned":
                rows = [c for c in rows if c["has_history"]]
            if q:
                rows = [c for c in rows if q in c["name"].lower() or q in c["phone"].lower()]
            return jsonify(items=rows, total=len(rows), page=1, per_page=25, demo_mode=True)
        if path.startswith("/api/clients/"):
            parts = path.split("/")
            if len(parts) >= 4 and parts[3].isdigit():
                cid = int(parts[3])
                cl = next((c for c in store["clients"] if c["id"] == cid), None)
                if cl:
                    if path.endswith("/chat"):
                        conv = next((x for x in store["conversations"] if x["contact_id"] == cid), None)
                        return jsonify(
                            client_id=cid, is_lid_scoped=False, single_session_only=False,
                            chat_link=f"#whatsapp/{conv['id']}" if conv else "",
                            messages=conv["messages"] if conv else [],
                            markers=[], has_more=False, next_before=None, demo_mode=True,
                        )
                    return jsonify(client=cl, waitlist=cl["waitlist"], demo_mode=True)
        if path == "/api/conflicts":
            return jsonify(items=[], demo_mode=True)
        if path == "/api/viewings/bubble":
            return jsonify(
                server_now=_iso_ago(0),
                cairo_today=datetime.now(timezone.utc).date().isoformat(),
                items=store["viewings"],
                nearest=store["viewings"][0] if store["viewings"] else None,
                awaiting_feedback_count=0,
                upcoming_today_count=len(store["viewings"]),
                total_count=len(store["viewings"]),
                demo_mode=True,
            )
        if path == "/api/viewings":
            return jsonify(items=store["viewings"], demo_mode=True)

        # Agents Analytics
        if path == "/api/agents/overview":
            return jsonify(_demo_agents_overview(request.args.get("range", "month")))

        # Assignments & Phase 5 Assigned Reach (DEMO synthetic data)
        if path == "/api/assignments/presets":
            return jsonify(
                presets=[
                    {"id": 1, "label": "Day", "kind": "fixed", "duration": 86400, "is_system": True},
                    {"id": 2, "label": "Week", "kind": "fixed", "duration": 604800, "is_system": True},
                    {"id": 3, "label": "Month", "kind": "fixed", "duration": 2592000, "is_system": True},
                    {"id": 4, "label": "Until next assignment", "kind": "until_next", "duration": None, "is_system": True},
                ],
                demo_mode=True,
            )
        if path == "/api/assignments/agents":
            return jsonify(
                agents=[{"id": i + 1, "code": a["code"], "name": a["name"], "role": a["role"]} for i, a in enumerate(store["agents"])],
                demo_mode=True,
            )
        if path == "/api/assignments/reach" and method == "GET":
            today = datetime.now(timezone.utc).date()
            dates = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
            b1_pts = [
                {"date": d, "unique_clients": c, "inquiries": q}
                for d, c, q in zip(dates, [2, 3, 2, 4, 3, 5, 3], [2, 4, 3, 5, 4, 6, 4])
            ]
            b2_pts = [
                {"date": d, "unique_clients": c, "inquiries": q}
                for d, c, q in zip(dates, [1, 2, 3, 2, 4, 2, 2], [1, 2, 4, 2, 5, 3, 2])
            ]
            tot_pts = [
                {"date": d, "unique_clients": b1["unique_clients"] + b2["unique_clients"], "inquiries": b1["inquiries"] + b2["inquiries"]}
                for d, b1, b2 in zip(dates, b1_pts, b2_pts)
            ]
            return jsonify(
                scope=request.args.get("scope") or "time",
                bucket="day",
                **{"from": dates[0], "to": dates[-1]},
                agent_id=None,
                can_view_all=True,
                can_export_csv=True,
                max_series=6,
                series_capped=False,
                total_categories_with_data=2,
                dates=dates,
                series=[
                    {"batch_id": 101, "name": "New Cairo Campaign", "total_unique_clients": 14, "total_inquiries": 28, "points": b1_pts},
                    {"batch_id": 102, "name": "Sheikh Zayed Villas", "total_unique_clients": 11, "total_inquiries": 19, "points": b2_pts},
                ],
                total={"total_unique_clients": 22, "total_inquiries": 47, "points": tot_pts},
                by_property=[
                    {"property_id": 1, "code": "AAA-000001", "title_snapshot": "Sunlit 3BR Apartment in Fifth Settlement", "unique_clients": 14, "inquiries": 28, "first_contact": _iso_ago(144), "last_contact": _iso_ago(2)},
                    {"property_id": 2, "code": "AAA-000002", "title_snapshot": "Standalone Garden Villa in Sheikh Zayed", "unique_clients": 11, "inquiries": 19, "first_contact": _iso_ago(136), "last_contact": _iso_ago(4)},
                ],
                records={
                    "items": [
                        {"id": 1, "client_id": 101, "client_name": "Hossam Fathy", "client_phone": "+201000000101", "property_id": 1, "property_code": "AAA-000001", "property_title": "Sunlit 3BR Apartment in Fifth Settlement", "batch_id": 101, "category": "New Cairo Campaign", "agent_id": 2, "agent_code": "A002", "agent_name": "Nadia Mansour", "channel": "whatsapp", "occurred_at": _iso_ago(2), "backfilled": False},
                        {"id": 2, "client_id": 102, "client_name": "Salma Karim", "client_phone": "+201000000102", "property_id": 2, "property_code": "AAA-000002", "property_title": "Standalone Garden Villa in Sheikh Zayed", "batch_id": 102, "category": "Sheikh Zayed Villas", "agent_id": 3, "agent_code": "A003", "agent_name": "Tarek El-Sayed", "channel": "whatsapp", "occurred_at": _iso_ago(4), "backfilled": False},
                    ],
                    "page": 1,
                    "per_page": 25,
                    "total": 2,
                    "total_pages": 1,
                },
                categories=[
                    {"id": 101, "name": "New Cairo Campaign", "starts_at": _iso_ago(150), "ends_at": _iso_ahead(24), "status": "active"},
                    {"id": 102, "name": "Sheikh Zayed Villas", "starts_at": _iso_ago(160), "ends_at": _iso_ahead(72), "status": "active"},
                ],
                demo_mode=True,
            )

        # WhatsApp (strictly in-memory, NO outbound calls!)
        if path == "/api/whatsapp/status":
            return jsonify(setup_complete=True, own_line={"connected": True, "provider": "demo"}, demo_mode=True)
        if path == "/api/whatsapp/agents":
            return jsonify(
                agents=store["agents"],
                owner_inbox={"code": "A001", "name": "Demo Manager", "unread": 1},
                unassigned_unread=0,
                selected_inbox="A001",
                demo_mode=True,
            )
        if path == "/api/whatsapp/conversations" and method == "GET":
            return jsonify(
                conversations=[{k: v for k, v in c.items() if k != "messages"} for c in store["conversations"]],
                page=1, per_page=50, total=len(store["conversations"]), has_more=False, demo_mode=True,
            )
        if path.startswith("/api/whatsapp/conversations/"):
            parts = path.split("/")
            cid = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0
            conv = next((c for c in store["conversations"] if c["id"] == cid), None)
            if conv:
                if path.endswith("/messages") and method == "POST":
                    body = request.get_json(silent=True) or {}
                    msg = {
                        "id": 7000 + len(conv["messages"]) + 1,
                        "direction": "out",
                        "body": str(body.get("text") or ""),
                        "created_at": _iso_ago(0),
                        "status": "sent",
                        "demo_simulated": True,
                    }
                    conv["messages"].append(msg)
                    conv["last_message_preview"] = msg["body"]
                    conv["last_message_at"] = msg["created_at"]
                    conv["unread_count"] = 0
                    return jsonify(message=msg, demo_simulated=True, demo_mode=True), 201
                if path.endswith("/read") and method == "POST":
                    conv["unread_count"] = 0
                    return jsonify(ok=True, unread=0, marked_provider_ids=[], demo_mode=True)
                cl = next((c for c in store["clients"] if c["id"] == conv["contact_id"]), None)
                return jsonify(
                    conversation={k: v for k, v in conv.items() if k != "messages"},
                    can_send=True,
                    lead=None,
                    waitlist=cl["waitlist"] if cl else [],
                    client_properties=[],
                    messages=copy.deepcopy(conv["messages"]),
                    has_older=False,
                    demo_mode=True,
                )

        # AI & CoreChat (strictly disabled external Gemini calls!)
        if path.startswith("/api/corechat/"):
            return jsonify(
                status="ok",
                greeting="Demo Assistant — external Gemini calls are disabled in Demo mode.",
                reply_text="Demo mode: external Gemini API calls are disabled. Showing seeded Basitix CRM data only.",
                suggested_queries=[],
                demo_simulated=True,
                demo_mode=True,
            )
        if path.startswith("/api/ai/"):
            return jsonify(
                key_set=False, enabled=False, model="demo-disabled",
                decisions=[], runs=[], demo_simulated=True, demo_mode=True,
            )

        # Safe fallback for any other API request in DEMO mode (never hits DB or external services)
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            return jsonify(ok=True, demo_simulated=True, demo_mode=True)
        return jsonify(items=[], ok=True, demo_mode=True)
