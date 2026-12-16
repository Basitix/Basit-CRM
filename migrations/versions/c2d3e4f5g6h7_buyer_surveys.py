"""Add buyer survey market-intelligence tables, permanent chip registry, and areas seed.

Revision ID: c2d3e4f5g6h7
Revises: b1c2d3e4f5g6
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c2d3e4f5g6h7"
down_revision = "b1c2d3e4f5g6"
branch_labels = None
dependencies = None


SEED_FIELD_CODES = [
    # S1 Positive (4-5 stars) & S3 Positive
    ("GOOD_RESPONSE_SPEED", "s1_pos", 1, "سرعة الرد", 1),
    ("GOOD_STAFF_KNOWLEDGE", "s1_pos", 1, "معرفة الموظف بالعقارات", 2),
    ("GOOD_PROPERTY_MATCH", "s1_pos", 1, "العقارات مناسبة لطلبي", 3),
    ("GOOD_PRICE_CLARITY", "s1_pos", 1, "وضوح الأسعار", 4),
    ("GOOD_STAFF_ATTITUDE", "s1_pos", 1, "أسلوب التعامل", 5),
    ("GOOD_VIEWING_ORG", "s1_pos", 1, "تنظيم المعاينة", 6),
    # S1 Negative (1-3 stars) & S3 Negative
    ("BAD_RESPONSE_DELAY", "s1_neg", 1, "تأخر في الرد", 1),
    ("BAD_STAFF_ATTITUDE", "s1_neg", 1, "أسلوب الموظف", 2),
    ("BAD_INACCURATE_INFO", "s1_neg", 1, "معلومات العقار غير دقيقة", 3),
    ("BAD_PRICE_MISMATCH", "s1_neg", 1, "السعر مختلف عن المعلن", 4),
    ("BAD_NO_PROPERTY_MATCH", "s1_neg", 1, "العقارات مش مطابقة لطلبي", 5),
    ("BAD_NO_AREA_OPTIONS", "s1_neg", 1, "مفيش خيارات في منطقتي", 6),
    ("BAD_OTHER", "s1_neg", 1, "أخرى", 7),
    # S1 Source channel
    ("SRC_FACEBOOK", "source_channel", 1, "فيسبوك", 1),
    ("SRC_WHATSAPP", "source_channel", 1, "واتساب", 2),
    ("SRC_FRIEND", "source_channel", 1, "صديق أو معرفة", 3),
    ("SRC_SIGNBOARD", "source_channel", 1, "لافتة", 4),
    ("SRC_OTHER", "source_channel", 1, "أخرى", 5),
    # S2 Found status
    ("FOUND_WITH_US", "s2_found", 1, "لقيته عند الوكالة", 1),
    ("FOUND_ELSEWHERE", "s2_found", 1, "لقيته عند وكالة أخرى", 2),
    ("STILL_SEARCHING", "s2_found", 1, "لسه بدوّر", 3),
    ("NOT_NEEDED", "s2_found", 1, "مش محتاج دلوقتي", 4),
    # S2 Found elsewhere reasons
    ("ELSEWHERE_BETTER_PRICE", "s2_elsewhere_reason", 1, "سعر أنسب", 1),
    ("ELSEWHERE_BETTER_LOCATION", "s2_elsewhere_reason", 1, "موقع أنسب", 2),
    ("ELSEWHERE_FASTER", "s2_elsewhere_reason", 1, "سرعة", 3),
    ("ELSEWHERE_PERSONAL_CONTACT", "s2_elsewhere_reason", 1, "معرفة شخصية", 4),
    ("ELSEWHERE_OTHER", "s2_elsewhere_reason", 1, "أخرى", 5),
    # S2 Still searching property type
    ("PROP_APARTMENT", "s2_property_type", 1, "شقة", 1),
    ("PROP_VILLA", "s2_property_type", 1, "فيلا", 2),
    ("PROP_LAND", "s2_property_type", 1, "أرض", 3),
    ("PROP_SHOP", "s2_property_type", 1, "محل", 4),
    # S2 Still searching budget band
    ("BUDGET_UNDER_1M", "s2_budget_band", 1, "أقل من ١ مليون", 1),
    ("BUDGET_1M_2M", "s2_budget_band", 1, "١–٢ مليون", 2),
    ("BUDGET_2M_3M", "s2_budget_band", 1, "٢–٣ مليون", 3),
    ("BUDGET_OVER_3M", "s2_budget_band", 1, "أكتر من ٣ مليون", 4),
    # S3 Match with description
    ("MATCH_EXACT", "s3_match", 1, "مطابق", 1),
    ("MATCH_SLIGHT_DIFF", "s3_match", 1, "مختلف شوية", 2),
    ("MATCH_BIG_DIFF", "s3_match", 1, "مختلف كتير", 3),
    # S3 Price opinion
    ("PRICE_BELOW_EXPECTED", "s3_price", 1, "أقل من المتوقع", 1),
    ("PRICE_FAIR", "s3_price", 1, "مناسب", 2),
    ("PRICE_ABOVE_EXPECTED", "s3_price", 1, "أعلى من المتوقع", 3),
    # S3 Next step
    ("NEXT_MAKE_OFFER", "s3_next_step", 1, "ناوي أقدم عرض", 1),
    ("NEXT_NEED_TIME", "s3_next_step", 1, "محتاج وقت أفكر", 2),
    ("NEXT_NOT_SUITABLE", "s3_next_step", 1, "العقار مش مناسب لي", 3),
    # S3 Not suitable reasons
    ("NOT_FIT_PRICE", "s3_not_fit_reason", 1, "السعر", 1),
    ("NOT_FIT_LOCATION", "s3_not_fit_reason", 1, "الموقع", 2),
    ("NOT_FIT_CONDITION", "s3_not_fit_reason", 1, "الحالة", 3),
    ("NOT_FIT_AREA", "s3_not_fit_reason", 1, "المساحة", 4),
    ("NOT_FIT_MISSING_DETAILS", "s3_not_fit_reason", 1, "تفاصيل ناقصة", 5),
]


def _seed_areas(conn):
    loc_path = Path(__file__).resolve().parents[2] / "app" / "static" / "data" / "egypt-locations.json"
    if not loc_path.is_file():
        return
    try:
        data = json.loads(loc_path.read_text(encoding="utf-8"))
    except Exception:
        return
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
            key = (g_en, d_en, d_en)
            if key not in seen:
                seen.add(key)
                rows.append({
                    "governorate_en": g_en,
                    "governorate_ar": g_ar,
                    "district_en": d_en,
                    "district_ar": d_ar,
                    "name_en": d_en[:140],
                    "name_ar": d_ar[:140],
                    "active": True,
                })
    if rows:
        conn.execute(
            sa.text(
                "INSERT INTO areas (governorate_en, governorate_ar, district_en, district_ar, name_en, name_ar, active) "
                "VALUES (:governorate_en, :governorate_ar, :district_en, :district_ar, :name_en, :name_ar, :active) "
                "ON CONFLICT (governorate_en, district_en, name_en) DO NOTHING"
            ),
            rows,
        )


def upgrade():
    now = datetime.now(timezone.utc)

    op.create_table(
        "survey_tenants",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("slug", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("logo_url", sa.String(300), nullable=False, server_default="/static/img/logo-mark.svg"),
        sa.Column("brand_color", sa.String(7), nullable=False, server_default="#0F5C5C"),
        sa.Column("working_hours_start", sa.String(5), nullable=False, server_default="10:00"),
        sa.Column("working_hours_end", sa.String(5), nullable=False, server_default="19:00"),
        sa.Column("holidays", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("hourly_send_limit", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("privacy_policy_url", sa.String(300), nullable=False, server_default="/s/privacy"),
        sa.Column("surveys_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "areas",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("governorate_en", sa.String(80), nullable=False),
        sa.Column("governorate_ar", sa.String(80), nullable=False),
        sa.Column("district_en", sa.String(120), nullable=False),
        sa.Column("district_ar", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(140), nullable=False),
        sa.Column("name_ar", sa.String(140), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.UniqueConstraint("governorate_en", "district_en", "name_en", name="uq_areas_gov_dist_name"),
    )
    op.create_index("ix_areas_governorate_en", "areas", ["governorate_en"])
    op.create_index("ix_areas_district_en", "areas", ["district_en"])

    op.create_table(
        "survey_field_codes",
        sa.Column("code", sa.String(64), primary_key=True),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("label_ar", sa.String(160), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_survey_field_codes_category", "survey_field_codes", ["category"])

    # Enforce permanent non-deletable, non-renamable chip codes at the database level
    op.execute(
        """
        CREATE OR REPLACE FUNCTION survey_field_codes_immutable() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'survey_field_codes entries cannot be deleted';
            END IF;
            IF TG_OP = 'UPDATE' AND NEW.code <> OLD.code THEN
                RAISE EXCEPTION 'survey_field_codes.code cannot be renamed';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER survey_field_codes_no_delete_or_rename
            BEFORE UPDATE OR DELETE ON survey_field_codes
            FOR EACH ROW EXECUTE FUNCTION survey_field_codes_immutable();
        """
    )

    op.create_table(
        "survey_opt_outs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("buyer_hash", sa.String(64), nullable=False),
        sa.Column("opted_out_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "buyer_hash", name="uq_survey_opt_out_tenant_buyer"),
    )
    op.create_index("ix_survey_opt_outs_tenant_id", "survey_opt_outs", ["tenant_id"])
    op.create_index("ix_survey_opt_outs_buyer_hash", "survey_opt_outs", ["buyer_hash"])

    op.create_table(
        "survey_sends",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("type", sa.String(4), nullable=False),
        sa.Column("lead_id", sa.BigInteger(), sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("conversation_id", sa.BigInteger(), sa.ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("viewing_id", sa.BigInteger(), sa.ForeignKey("viewings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_id", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("property_id", sa.BigInteger(), sa.ForeignKey("central_properties.id", ondelete="SET NULL"), nullable=True),
        sa.Column("parent_send_id", sa.String(36), sa.ForeignKey("survey_sends.id", ondelete="SET NULL"), nullable=True),
        sa.Column("buyer_hash", sa.String(64), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True, nullable=True),
        sa.Column("trigger_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="scheduled"),
        sa.Column("opted_out", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("error", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("type IN ('S1','S2','S3')", name="ck_survey_send_type"),
        sa.CheckConstraint(
            "status IN ('scheduled','sending','sent','in_progress','completed','cancelled','skipped','expired','failed')",
            name="ck_survey_send_status",
        ),
    )
    op.create_index("ix_survey_sends_tenant_id", "survey_sends", ["tenant_id"])
    op.create_index("ix_survey_sends_type", "survey_sends", ["type"])
    op.create_index("ix_survey_sends_lead_id", "survey_sends", ["lead_id"])
    op.create_index("ix_survey_sends_conversation_id", "survey_sends", ["conversation_id"])
    op.create_index("ix_survey_sends_viewing_id", "survey_sends", ["viewing_id"])
    op.create_index("ix_survey_sends_agent_id", "survey_sends", ["agent_id"])
    op.create_index("ix_survey_sends_property_id", "survey_sends", ["property_id"])
    op.create_index("ix_survey_sends_parent_send_id", "survey_sends", ["parent_send_id"])
    op.create_index("ix_survey_sends_buyer_hash", "survey_sends", ["buyer_hash"])
    op.create_index("ix_survey_sends_token_hash", "survey_sends", ["token_hash"])
    op.create_index("ix_survey_sends_scheduled_at", "survey_sends", ["scheduled_at"])
    op.create_index("ix_survey_sends_sent_at", "survey_sends", ["sent_at"])
    op.create_index("ix_survey_sends_status", "survey_sends", ["status"])
    op.create_index("ix_survey_sends_tenant_status_sched", "survey_sends", ["tenant_id", "status", "scheduled_at"])
    op.create_index("ix_survey_sends_tenant_buyer_type", "survey_sends", ["tenant_id", "buyer_hash", "type"])

    op.create_table(
        "survey_responses",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), sa.ForeignKey("survey_tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("send_id", sa.String(36), sa.ForeignKey("survey_sends.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("agent_id", sa.BigInteger(), sa.ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("property_id", sa.BigInteger(), sa.ForeignKey("central_properties.id", ondelete="SET NULL"), nullable=True),
        sa.Column("area_id", sa.BigInteger(), sa.ForeignKey("areas.id", ondelete="SET NULL"), nullable=True),
        sa.Column("buyer_hash", sa.String(64), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column("reason_codes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("note", sa.String(140), nullable=False, server_default=""),
        sa.Column("source_channel", sa.String(64), nullable=True),
        sa.Column("found_status", sa.String(64), nullable=True),
        sa.Column("property_type", sa.String(64), nullable=True),
        sa.Column("budget_band", sa.String(64), nullable=True),
        sa.Column("match_with_description", sa.String(64), nullable=True),
        sa.Column("price_opinion", sa.String(64), nullable=True),
        sa.Column("next_step", sa.String(64), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating IS NULL OR (rating >= 1 AND rating <= 5)", name="ck_survey_response_rating"),
    )
    op.create_index("ix_survey_responses_tenant_id", "survey_responses", ["tenant_id"])
    op.create_index("ix_survey_responses_agent_id", "survey_responses", ["agent_id"])
    op.create_index("ix_survey_responses_property_id", "survey_responses", ["property_id"])
    op.create_index("ix_survey_responses_area_id", "survey_responses", ["area_id"])
    op.create_index("ix_survey_responses_buyer_hash", "survey_responses", ["buyer_hash"])
    op.create_index("ix_survey_responses_answered_at", "survey_responses", ["answered_at"])
    op.create_index("ix_survey_responses_tenant_agent_answered", "survey_responses", ["tenant_id", "agent_id", "answered_at"])

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO survey_field_codes (code, category, version, label_ar, sort_order, active, created_at) "
            "VALUES (:code, :category, :version, :label_ar, :sort_order, true, :created_at) "
            "ON CONFLICT (code) DO NOTHING"
        ),
        [
            {"code": c, "category": cat, "version": ver, "label_ar": lbl, "sort_order": order, "created_at": now}
            for c, cat, ver, lbl, order in SEED_FIELD_CODES
        ],
    )
    _seed_areas(conn)


def downgrade():
    op.drop_table("survey_responses")
    op.drop_table("survey_sends")
    op.drop_table("survey_opt_outs")
    op.execute("DROP TRIGGER IF EXISTS survey_field_codes_no_delete_or_rename ON survey_field_codes")
    op.execute("DROP FUNCTION IF EXISTS survey_field_codes_immutable()")
    op.drop_table("survey_field_codes")
    op.drop_table("areas")
    op.drop_table("survey_tenants")
