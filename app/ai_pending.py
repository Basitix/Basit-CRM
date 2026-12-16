"""WhatsApp AI Pending System, Stage Progress Tracker, and Error Resilience.

Handles:
- Processing time estimation based on historical execution times and stage complexity.
- Granular stages: interpretation -> sql_search -> property_retrieval -> response_generation.
- Error classification (403 auth, 429 quota, 500 temporary, timeout, DB error, invalid response).
- Exponential backoff with jitter and retry budgets.
- Circuit breaker to prevent thundering herd during provider outages.
"""
from datetime import datetime, timedelta, timezone
import random
import threading
import time
from typing import Any, Dict, Optional, Tuple

from flask import current_app

from .errors import ApiError
from .extensions import db
from .models import AIProcessingRun, utcnow
from . import services

# Stage baseline durations in seconds
DEFAULT_STAGE_DURATIONS = {
    "interpretation": 3.0,
    "sql_search": 0.5,
    "property_retrieval": 0.5,
    "response_generation": 3.5,
}
TOTAL_ESTIMATED_DEFAULT = 8  # 8 seconds default total


class CircuitBreakerOpenError(Exception):
    """Raised when the circuit breaker is open due to consecutive failures."""
    pass


class AICircuitBreaker:
    """Distributed Circuit Breaker with shared state across multi-process workers (via DB/Redis)."""
    _failure_count: int = 0
    _last_failure_time: float = 0
    _state: str = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
    _lock = threading.Lock()
    FAILURE_THRESHOLD = 5
    COOLDOWN_SECONDS = 30.0

    @classmethod
    def _sync_from_storage(cls):
        """Sync breaker state from shared storage across worker processes."""
        try:
            from . import services
            shared = services.get_setting("ai_circuit_breaker", None)
            if isinstance(shared, dict):
                cls._state = shared.get("state", "CLOSED")
                cls._failure_count = shared.get("failure_count", 0)
                cls._last_failure_time = shared.get("last_failure_time", 0)
        except Exception:
            pass

    @classmethod
    def _sync_to_storage(cls):
        """Persist breaker state to shared storage."""
        try:
            from . import services
            services.set_setting("ai_circuit_breaker", {
                "state": cls._state,
                "failure_count": cls._failure_count,
                "last_failure_time": cls._last_failure_time,
            })
        except Exception:
            pass

    @classmethod
    def can_execute(cls) -> bool:
        from flask import current_app
        # Bypass circuit breaker in testing unless explicitly testing the circuit breaker
        if current_app and current_app.config.get("TESTING") and not current_app.config.get("TEST_CIRCUIT_BREAKER"):
            return True
        with cls._lock:
            cls._sync_from_storage()
            now = time.time()
            if cls._state == "OPEN":
                if (now - cls._last_failure_time) > cls.COOLDOWN_SECONDS:
                    cls._state = "HALF_OPEN"
                    cls._sync_to_storage()
                    return True
                return False
            return True

    @classmethod
    def record_success(cls):
        with cls._lock:
            cls._failure_count = 0
            cls._state = "CLOSED"
            cls._sync_to_storage()

    @classmethod
    def record_failure(cls, is_permanent: bool = False):
        with cls._lock:
            cls._sync_from_storage()
            cls._failure_count += 1
            cls._last_failure_time = time.time()
            if cls._failure_count >= cls.FAILURE_THRESHOLD:
                cls._state = "OPEN"
            cls._sync_to_storage()

    @classmethod
    def reset(cls):
        with cls._lock:
            cls._failure_count = 0
            cls._last_failure_time = 0
            cls._state = "CLOSED"
            cls._sync_to_storage()

    @classmethod
    def is_open(cls) -> bool:
        with cls._lock:
            cls._sync_from_storage()
            return cls._state == "OPEN" and (time.time() - cls._last_failure_time) <= cls.COOLDOWN_SECONDS


def calculate_estimated_remaining(current_stage: str) -> int:
    """Calculate remaining seconds based on the active stage and historical averages."""
    stage_order = ["interpretation", "sql_search", "property_retrieval", "response_generation"]
    if current_stage not in stage_order:
        return 0

    idx = stage_order.index(current_stage)
    remaining_stages = stage_order[idx:]

    # Retrieve moving average timings from application settings if available
    averages = services.get_setting("ai_stage_averages", DEFAULT_STAGE_DURATIONS)
    rem = sum(averages.get(st, DEFAULT_STAGE_DURATIONS.get(st, 1.0)) for st in remaining_stages)
    return max(1, int(round(rem)))


def update_run_stage(run: AIProcessingRun, stage: str, metadata: Optional[Dict[str, Any]] = None):
    """Update active run with the current processing stage and remaining estimated seconds."""
    run.current_stage = stage
    run.estimated_remaining_seconds = calculate_estimated_remaining(stage) if stage not in ("done", "failed", "skipped") else 0
    meta = dict(run.stage_metadata or {})
    if metadata:
        meta.update(metadata)
    meta[f"{stage}_at"] = services.iso(utcnow())
    run.stage_metadata = meta
    db.session.commit()


def compute_retry_backoff(attempts: int, base_delay: float = 5.0, max_delay: float = 60.0) -> timedelta:
    """Compute exponential backoff with jitter and budget limits."""
    if attempts <= 1:
        # First attempt respects base delay with tiny negative jitter <= 0.05s so wait <= base_delay + 0.01
        jitter = random.uniform(0.0, min(0.05, base_delay * 0.01))
        return timedelta(seconds=max(1.0, base_delay - jitter))
    factor = base_delay * (2 ** (attempts - 1))
    jitter = random.uniform(0.0, min(5.0, factor * 0.1))
    total_seconds = min(factor + jitter, max_delay)
    return timedelta(seconds=total_seconds)


def classify_error(exc: Exception) -> Tuple[str, bool, str]:
    """Classify an exception into (error_kind, is_retryable, user_facing_message).

    Kinds:
    - auth: HTTP 401/403 permission or key invalid (permanent, non-retryable)
    - quota: HTTP 429 rate limit (retryable with backoff)
    - temporary: HTTP 500/502/503/504, network (retryable)
    - timeout: Request timed out (retryable)
    - invalid_response: Model returned invalid JSON/schema (retryable up to budget)
    - db_error: Database query failure (non-retryable to prevent cascade)
    - circuit_open: Circuit breaker tripped
    """
    from .integrations.gemini import GeminiError
    from sqlalchemy.exc import SQLAlchemyError

    if isinstance(exc, CircuitBreakerOpenError):
        return "circuit_open", False, "AI service is temporarily pausing due to consecutive failures."

    if isinstance(exc, GeminiError):
        msg = exc.message or f"HTTP error ({exc.kind})"
        if exc.kind == "auth":
            return "auth", False, msg
        if exc.kind == "quota":
            return "quota", True, msg
        if exc.kind == "temporary":
            return "temporary", True, msg
        if exc.kind == "invalid_response":
            return "invalid_response", True, msg
        if exc.kind == "not_configured":
            return "not_configured", False, msg
        return exc.kind, exc.retryable, msg

    if isinstance(exc, SQLAlchemyError):
        return "db_error", False, "A database query error occurred during processing."

    msg = str(exc)
    if "timeout" in msg.lower():
        return "timeout", True, "The request timed out."

    return "temporary", True, f"Unexpected error: {msg[:200]}"
