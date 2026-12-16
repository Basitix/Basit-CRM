"""Add s2_live_suggestions_enabled on survey_tenants and seed 3-level neighborhoods into areas.

Revision ID: d3e4f5g6h7i8
Revises: c2d3e4f5g6h7
Create Date: 2026-12-14
"""
import json
from pathlib import Path

from alembic import op
import sqlalchemy as sa


revision = "d3e4f5g6h7i8"
down_revision = "c2d3e4f5g6h7"
branch_labels = None
depends_on = None


def _load_full_area_rows():
    loc_path = Path(__file__).resolve().parents[2] / "app" / "static" / "data" / "egypt-locations.json"
    if not loc_path.is_file():
        return []
    try:
        data = json.loads(loc_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    rows = []
    seen = set()
    for gov in data.get("governorates", []):
        g_en = str(gov.get("en") or "").strip()[:80]
        g_ar = str(gov.get("local") or g_en).strip()[:80]
        if not g_en:
            continue
        for dist in gov.get("districts", []):
            d_en = str(dist.get("en") or "").strip()[:120]
            d_ar = str(dist.get("local") or d_en).strip()[:120]
            if not d_en:
                continue
            sub_areas = dist.get("areas") or []
            if not sub_areas:
                key = (g_en, d_en, d_en[:140])
                if key not in seen:
                    seen.add(key)
                    rows.append({
                        "governorate_en": g_en,
                        "governorate_ar": g_ar,
                        "district_en": d_en,
                        "district_ar": d_ar,
                        "name_en": d_en[:140],
                        "name_ar": d_ar[:140],
                    })
                continue
            for area in sub_areas:
                n_en = str(area.get("en") or "").strip()[:140]
                n_ar = str(area.get("local") or n_en).strip()[:140]
                if not n_en:
                    continue
                key = (g_en, d_en, n_en)
                if key not in seen:
                    seen.add(key)
                    rows.append({
                        "governorate_en": g_en,
                        "governorate_ar": g_ar,
                        "district_en": d_en,
                        "district_ar": d_ar,
                        "name_en": n_en,
                        "name_ar": n_ar,
                    })
    return rows


def upgrade():
    op.add_column(
        "survey_tenants",
        sa.Column(
            "s2_live_suggestions_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )

    rows = _load_full_area_rows()
    if rows:
        conn = op.get_bind()
        stmt = sa.text(
            "INSERT INTO areas (governorate_en, governorate_ar, district_en, district_ar, name_en, name_ar, active) "
            "VALUES (:governorate_en, :governorate_ar, :district_en, :district_ar, :name_en, :name_ar, true) "
            "ON CONFLICT (governorate_en, district_en, name_en) DO NOTHING"
        )
        # Insert in batches for speed
        batch_size = 500
        for i in range(0, len(rows), batch_size):
            conn.execute(stmt, rows[i : i + batch_size])


def downgrade():
    op.drop_column("survey_tenants", "s2_live_suggestions_enabled")
