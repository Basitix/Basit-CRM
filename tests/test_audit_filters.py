"""Backend tests for GET /api/audit progressive filtering (action, actor, Cairo date_from/date_to)."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.extensions import db
from app.models import AuditLog

CAIRO = ZoneInfo("Africa/Cairo")


def test_audit_filters_action_actor_and_cairo_date_range(app, owner):
    with app.app_context():
        db.session.add_all([
            AuditLog(
                actor_code="OWN1",
                action="property.create",
                target_type="property",
                target_id="P-OLD",
                summary={"note": "old"},
                created_at=datetime(2026, 11, 10, 20, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            ),
            AuditLog(
                actor_code="OWN1",
                action="account.create",
                target_type="account",
                target_id="A100",
                summary={"note": "mid"},
                created_at=datetime(2026, 11, 15, 23, 30, tzinfo=CAIRO).astimezone(timezone.utc),
            ),
            AuditLog(
                actor_code="A002",
                action="account.update",
                target_type="account",
                target_id="A002",
                summary={"note": "late"},
                created_at=datetime(2026, 11, 20, 12, 0, tzinfo=CAIRO).astimezone(timezone.utc),
            ),
        ])
        db.session.commit()

    # Cairo boundary: 2026-11-15 23:30 Cairo falls under 2026-11-15 even though UTC is still 21:30 same day,
    # and test date_from..date_to inclusive window [2026-11-15, 2026-11-16].
    r1 = owner.get("/api/audit?date_from=2026-11-15&date_to=2026-11-16")
    assert r1.status_code == 200
    ids1 = {row["target_id"] for row in r1.get_json()["items"]}
    assert "A100" in ids1
    assert "P-OLD" not in ids1
    assert "A002" not in ids1

    r2 = owner.get("/api/audit?action=account.&actor=A002")
    assert r2.status_code == 200
    items2 = r2.get_json()["items"]
    assert len(items2) == 1
    assert items2[0]["target_id"] == "A002"

    r_bad = owner.get("/api/audit?date_from=not-a-date")
    assert r_bad.status_code == 400
