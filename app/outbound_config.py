"""Centralized configuration for outbound WhatsApp queue, guard, pacing, variation, and anomaly detection."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from flask import has_app_context

from . import services


def _env_or_setting(setting_key: str, env_key: str, default: Any) -> Any:
    if has_app_context():
        try:
            val = services.get_setting(setting_key, None)
            if val not in (None, ""):
                return val
        except Exception:
            pass
    raw = os.environ.get(env_key)
    if raw not in (None, ""):
        return raw
    return default


def _as_int(setting_key: str, env_key: str, default: int, minimum: int = 0) -> int:
    raw = _env_or_setting(setting_key, env_key, default)
    try:
        return max(minimum, int(raw))
    except (TypeError, ValueError):
        return default


def _as_float(setting_key: str, env_key: str, default: float, minimum: float = 0.0) -> float:
    raw = _env_or_setting(setting_key, env_key, default)
    try:
        return max(minimum, float(raw))
    except (TypeError, ValueError):
        return default


def _as_bool(setting_key: str, env_key: str, default: bool) -> bool:
    raw = _env_or_setting(setting_key, env_key, default)
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _is_testing_ctx() -> bool:
    if not has_app_context():
        return False
    from flask import current_app

    return bool(current_app.config.get("TESTING"))


DEFAULT_OPT_OUT_KEYWORDS = (
    "stop",
    "unsubscribe",
    "cancel",
    "opt out",
    "opt-out",
    "dont message",
    "don't message",
    "do not message",
    "leave me alone",
    "توقف",
    "ايقاف",
    "إيقاف",
    "الغاء",
    "إلغاء",
    "متبعتش",
    "متبعتليش",
    "لا ترسل",
    "بلاش رسائل",
)

DEFAULT_SPAM_ANOMALY_KEYWORDS = (
    "spam",
    "who are you",
    "who is this",
    "block",
    "reported",
    "report you",
    "scam",
    "مين انت",
    "انت مين",
    "مين حضرتك",
    "ازعاج",
    "إزعاج",
    "سبام",
    "بلوك",
    "هعملك بلوك",
)

DEFAULT_INQUIRY_KEYWORDS = (
    "?",
    "؟",
    "price",
    "how much",
    "details",
    "available",
    "location",
    "apartment",
    "villa",
    "chalet",
    "office",
    "clinic",
    "shop",
    "rent",
    "buy",
    "sale",
    "installment",
    "down payment",
    "viewing",
    "سعر",
    "بكـام",
    "بكام",
    "كام",
    "تفاصيل",
    "متاح",
    "فين",
    "شقة",
    "شقه",
    "فيلا",
    "دوبلكس",
    "عيادة",
    "محل",
    "ايجار",
    "إيجار",
    "شراء",
    "للبيع",
    "تقسيط",
    "مقدم",
    "معاينة",
    "معاينه",
    "ممكن",
    "عايز",
    "محتاج",
)


@dataclass(frozen=True)
class OutboundConfig:
    # Queue & Lease
    lease_seconds: int
    reconcile_window_seconds: int
    worker_batch_size: int
    heartbeat_interval_seconds: float

    # Retry & Circuit Breaker
    max_attempts: int
    retry_base_seconds: float
    retry_max_seconds: float
    retry_jitter_seconds: float
    circuit_breaker_threshold: int

    # Sending Guard
    guard_and_anomaly_enabled: bool
    evolution_max_history_days: float
    recency_window_hours: float
    official_window_hours: float
    max_outbound_per_inbound_no_inquiry: int
    hourly_cap: int
    daily_cap: int
    warmup_days: int
    warmup_initial_factor: float
    idle_warmup_reset_hours: float
    number_verify_cache_ttl_seconds: int
    strict_whatsapp_number_check: bool
    opt_out_keywords: tuple[str, ...]
    spam_anomaly_keywords: tuple[str, ...]
    inquiry_keywords: tuple[str, ...]

    # Human-like Pacing
    read_delay_min_s: float
    read_delay_max_s: float
    read_delay_mode_s: float
    typing_seconds_per_char: float
    typing_min_s: float
    typing_max_s: float
    typing_refresh_s: float
    similar_length_ratio: float
    consecutive_extra_delay_base_s: float
    cooldown_enabled: bool
    cooldown_min_s: float
    cooldown_max_s: float
    cooldown_mode_s: float
    backlog_drain_min_gap_s: float
    backlog_drain_max_gap_s: float
    quiet_hours_enabled: bool
    quiet_hours_timezone: str
    quiet_hours_start_hour: int
    quiet_hours_end_hour: int
    quiet_hours_offset_min_s: float
    quiet_hours_offset_max_s: float
    max_links_per_message: int
    pacing_sleep_enabled: bool

    # Content Variation & Similarity
    similarity_threshold: float
    recent_history_per_contact: int
    recent_history_per_session: int
    max_regeneration_attempts: int

    # Anomaly Detection
    anomaly_max_failed_deliveries: int
    anomaly_max_unacked_messages: int
    anomaly_agent_rate_limit: int
    anomaly_agent_rate_window_seconds: int
    anomaly_max_similarity_failures: int
    anomaly_popup_message: str
    reconnect_ui_message: str


def get_config() -> OutboundConfig:
    """Load current outbound configuration from app settings / environment."""
    is_test = _is_testing_ctx()
    return OutboundConfig(
        # Queue & Lease
        lease_seconds=_as_int("outbound_lease_seconds", "OUTBOUND_LEASE_SECONDS", 60, minimum=5),
        reconcile_window_seconds=_as_int("outbound_reconcile_window_seconds", "OUTBOUND_RECONCILE_WINDOW_SECONDS", 120, minimum=1),
        worker_batch_size=_as_int("outbound_worker_batch_size", "OUTBOUND_WORKER_BATCH_SIZE", 10, minimum=1),
        heartbeat_interval_seconds=_as_float("outbound_heartbeat_interval_seconds", "OUTBOUND_HEARTBEAT_INTERVAL_SECONDS", 15.0, minimum=1.0),

        # Retry & Circuit Breaker
        max_attempts=_as_int("outbound_max_attempts", "OUTBOUND_MAX_ATTEMPTS", 4, minimum=1),
        retry_base_seconds=_as_float("outbound_retry_base_seconds", "OUTBOUND_RETRY_BASE_SECONDS", 5.0, minimum=0.1),
        retry_max_seconds=_as_float("outbound_retry_max_seconds", "OUTBOUND_RETRY_MAX_SECONDS", 300.0, minimum=1.0),
        retry_jitter_seconds=_as_float("outbound_retry_jitter_seconds", "OUTBOUND_RETRY_JITTER_SECONDS", 3.0, minimum=0.0),
        circuit_breaker_threshold=_as_int("outbound_circuit_breaker_threshold", "OUTBOUND_CIRCUIT_BREAKER_THRESHOLD", 3, minimum=1),

        # Sending Guard (behavioral guard & anomaly blocking paused by default)
        guard_and_anomaly_enabled=_as_bool("outbound_guard_and_anomaly_enabled", "OUTBOUND_GUARD_AND_ANOMALY_ENABLED", False),
        evolution_max_history_days=_as_float("evolution_max_history_days", "EVOLUTION_MAX_HISTORY_DAYS", 2.0, minimum=0.1),
        recency_window_hours=_as_float("outbound_recency_window_hours", "OUTBOUND_RECENCY_WINDOW_HOURS", 168.0, minimum=1.0),
        official_window_hours=_as_float("outbound_official_window_hours", "OUTBOUND_OFFICIAL_WINDOW_HOURS", 24.0, minimum=1.0),
        max_outbound_per_inbound_no_inquiry=_as_int(
            "outbound_max_outbound_per_inbound_no_inquiry",
            "OUTBOUND_MAX_OUTBOUND_PER_INBOUND_NO_INQUIRY",
            1,
            minimum=1,
        ),
        hourly_cap=_as_int("outbound_hourly_cap", "OUTBOUND_HOURLY_CAP", 25, minimum=1),
        daily_cap=_as_int("outbound_daily_cap", "OUTBOUND_DAILY_CAP", 120, minimum=1),
        warmup_days=_as_int("outbound_warmup_days", "OUTBOUND_WARMUP_DAYS", 7, minimum=1),
        warmup_initial_factor=_as_float("outbound_warmup_initial_factor", "OUTBOUND_WARMUP_INITIAL_FACTOR", 0.25, minimum=0.05),
        idle_warmup_reset_hours=_as_float("outbound_idle_warmup_reset_hours", "OUTBOUND_IDLE_WARMUP_RESET_HOURS", 72.0, minimum=1.0),
        number_verify_cache_ttl_seconds=_as_int(
            "outbound_number_verify_cache_ttl_seconds",
            "OUTBOUND_NUMBER_VERIFY_CACHE_TTL_SECONDS",
            604800,
            minimum=60,
        ),
        strict_whatsapp_number_check=_as_bool(
            "outbound_strict_whatsapp_number_check",
            "OUTBOUND_STRICT_WHATSAPP_NUMBER_CHECK",
            True,
        ),
        opt_out_keywords=DEFAULT_OPT_OUT_KEYWORDS,
        spam_anomaly_keywords=DEFAULT_SPAM_ANOMALY_KEYWORDS,
        inquiry_keywords=DEFAULT_INQUIRY_KEYWORDS,

        # Human-like Pacing (length-based typing indicator; fixed/random post-send cooldown disabled by default)
        read_delay_min_s=_as_float("outbound_read_delay_min_s", "OUTBOUND_READ_DELAY_MIN_S", 0.0, minimum=0.0),
        read_delay_max_s=_as_float("outbound_read_delay_max_s", "OUTBOUND_READ_DELAY_MAX_S", 0.0, minimum=0.0),
        read_delay_mode_s=_as_float("outbound_read_delay_mode_s", "OUTBOUND_READ_DELAY_MODE_S", 0.0, minimum=0.0),
        typing_seconds_per_char=_as_float("outbound_typing_seconds_per_char", "OUTBOUND_TYPING_SECONDS_PER_CHAR", 0.05, minimum=0.005),
        typing_min_s=_as_float("outbound_typing_min_s", "OUTBOUND_TYPING_MIN_S", 0.5, minimum=0.0),
        typing_max_s=_as_float("outbound_typing_max_s", "OUTBOUND_TYPING_MAX_S", 12.0, minimum=0.5),
        typing_refresh_s=_as_float("outbound_typing_refresh_s", "OUTBOUND_TYPING_REFRESH_S", 8.0, minimum=1.0),
        similar_length_ratio=_as_float("outbound_similar_length_ratio", "OUTBOUND_SIMILAR_LENGTH_RATIO", 0.25, minimum=0.05),
        consecutive_extra_delay_base_s=_as_float(
            "outbound_consecutive_extra_delay_base_s",
            "OUTBOUND_CONSECUTIVE_EXTRA_DELAY_BASE_S",
            0.0,
            minimum=0.0,
        ),
        cooldown_enabled=_as_bool("outbound_cooldown_enabled", "OUTBOUND_COOLDOWN_ENABLED", False),
        cooldown_min_s=_as_float("outbound_cooldown_min_s", "OUTBOUND_COOLDOWN_MIN_S", 4.0, minimum=1.1),
        cooldown_max_s=_as_float("outbound_cooldown_max_s", "OUTBOUND_COOLDOWN_MAX_S", 14.0, minimum=1.5),
        cooldown_mode_s=_as_float("outbound_cooldown_mode_s", "OUTBOUND_COOLDOWN_MODE_S", 7.0, minimum=1.1),
        backlog_drain_min_gap_s=_as_float("outbound_backlog_drain_min_gap_s", "OUTBOUND_BACKLOG_DRAIN_MIN_GAP_S", 6.0, minimum=1.5),
        backlog_drain_max_gap_s=_as_float("outbound_backlog_drain_max_gap_s", "OUTBOUND_BACKLOG_DRAIN_MAX_GAP_S", 18.0, minimum=2.0),
        quiet_hours_enabled=_as_bool(
            "outbound_quiet_hours_enabled",
            "OUTBOUND_QUIET_HOURS_ENABLED",
            False,
        ),
        quiet_hours_timezone=str(_env_or_setting("outbound_quiet_hours_timezone", "OUTBOUND_QUIET_HOURS_TIMEZONE", "Africa/Cairo")),
        quiet_hours_start_hour=_as_int("outbound_quiet_hours_start_hour", "OUTBOUND_QUIET_HOURS_START_HOUR", 23, minimum=0) % 24,
        quiet_hours_end_hour=_as_int("outbound_quiet_hours_end_hour", "OUTBOUND_QUIET_HOURS_END_HOUR", 8, minimum=0) % 24,
        quiet_hours_offset_min_s=_as_float("outbound_quiet_hours_offset_min_s", "OUTBOUND_QUIET_HOURS_OFFSET_MIN_S", 60.0, minimum=0.0),
        quiet_hours_offset_max_s=_as_float("outbound_quiet_hours_offset_max_s", "OUTBOUND_QUIET_HOURS_OFFSET_MAX_S", 900.0, minimum=1.0),
        max_links_per_message=_as_int("outbound_max_links_per_message", "OUTBOUND_MAX_LINKS_PER_MESSAGE", 2, minimum=0),
        pacing_sleep_enabled=_as_bool(
            "outbound_pacing_sleep_enabled",
            "OUTBOUND_PACING_SLEEP_ENABLED",
            not is_test,
        ),

        # Content Variation & Similarity
        similarity_threshold=_as_float("outbound_similarity_threshold", "OUTBOUND_SIMILARITY_THRESHOLD", 0.85, minimum=0.1),
        recent_history_per_contact=_as_int("outbound_recent_history_per_contact", "OUTBOUND_RECENT_HISTORY_PER_CONTACT", 10, minimum=1),
        recent_history_per_session=_as_int("outbound_recent_history_per_session", "OUTBOUND_RECENT_HISTORY_PER_SESSION", 25, minimum=1),
        max_regeneration_attempts=_as_int("outbound_max_regeneration_attempts", "OUTBOUND_MAX_REGENERATION_ATTEMPTS", 2, minimum=1),

        # Anomaly Detection
        anomaly_max_failed_deliveries=_as_int("outbound_anomaly_max_failed_deliveries", "OUTBOUND_ANOMALY_MAX_FAILED_DELIVERIES", 2, minimum=1),
        anomaly_max_unacked_messages=_as_int("outbound_anomaly_max_unacked_messages", "OUTBOUND_ANOMALY_MAX_UNACKED_MESSAGES", 4, minimum=1),
        anomaly_agent_rate_limit=_as_int("outbound_anomaly_agent_rate_limit", "OUTBOUND_ANOMALY_AGENT_RATE_LIMIT", 12, minimum=1),
        anomaly_agent_rate_window_seconds=_as_int(
            "outbound_anomaly_agent_rate_window_seconds",
            "OUTBOUND_ANOMALY_AGENT_RATE_WINDOW_SECONDS",
            60,
            minimum=5,
        ),
        anomaly_max_similarity_failures=_as_int("outbound_anomaly_max_similarity_failures", "OUTBOUND_ANOMALY_MAX_SIMILARITY_FAILURES", 2, minimum=1),
        anomaly_popup_message=str(
            _env_or_setting(
                "outbound_anomaly_popup_message",
                "OUTBOUND_ANOMALY_POPUP_MESSAGE",
                "Unusual behavior detected in this chat. Please continue this conversation directly in WhatsApp.",
            )
        ),
        reconnect_ui_message=str(
            _env_or_setting(
                "outbound_reconnect_ui_message",
                "OUTBOUND_RECONNECT_UI_MESSAGE",
                "Reconnect WhatsApp",
            )
        ),
    )
