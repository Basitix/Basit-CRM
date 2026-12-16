"""Exhaustive disconnect recovery matrix, zombie-socket detector, and memory watchdog."""
import logging
import random
from datetime import timedelta
from typing import Any, Optional

from config import get_redis, settings
from evolution_client import EvolutionAPIError, EvolutionClient
from instance_manager import InstanceManager, publish_monitor_event
from models import AgentInstance, SyncDiagnosticLog, db, ensure_utc, utcnow

logger = logging.getLogger(__name__)

DISCONNECT_REASON_LABELS: dict[int, str] = {
    401: "loggedOut — Mobile app logged out or expired credentials",
    403: "forbidden — Account restricted or banned by WhatsApp",
    408: "connectionLost / timedOut — Network drop or socket inactivity",
    411: "multideviceMismatch — Linked-device state desynchronized",
    428: "connectionClosed — Precondition required / reconnect storm throttle",
    440: "connectionReplaced — Split-brain session conflict from another client",
    500: "badSession — Corrupted auth/pre-key bundle",
    503: "unavailableService — Meta WhatsApp upstream service outage",
    515: "restartRequired — Stream restart required after handshake",
}

BACKOFF_SCHEDULE_428_SECONDS = [15, 45, 120]


def _extract_status_code(data: dict[str, Any]) -> Optional[int]:
    """Extract Baileys disconnect statusCode from Evolution connection.update payload."""
    for candidate in (
        data.get("statusCode"),
        data.get("reasonCode"),
        (data.get("lastDisconnect") or {}).get("error", {}).get("output", {}).get("statusCode"),
        (data.get("lastDisconnect") or {}).get("error", {}).get("statusCode"),
    ):
        if isinstance(candidate, int):
            return candidate
        if isinstance(candidate, str) and candidate.isdigit():
            return int(candidate)
    return None


class ConnectionRecoveryManager:
    """State-machine controller for all Baileys / Evolution API disconnect failure modes."""

    def __init__(self, client: Optional[EvolutionClient] = None):
        self.client = client or EvolutionClient()
        self.instance_manager = InstanceManager(client=self.client)

    def _record_diag(
        self,
        instance: Optional[AgentInstance],
        event_type: str,
        message: str,
        severity: str = "INFO",
        status_code: Optional[int] = None,
        payload: Optional[dict] = None,
    ) -> None:
        log = SyncDiagnosticLog(
            instance_id=instance.id if instance else None,
            event_type=event_type,
            source="RECOVERY",
            severity=severity,
            status_code=status_code,
            message=message,
            payload=payload,
        )
        db.session.add(log)

    def handle_connection_update(
        self,
        instance: AgentInstance,
        data: dict[str, Any],
        celery_sender: Any = None,
    ) -> dict[str, Any]:
        """Process a CONNECTION_UPDATE webhook payload and apply deterministic recovery."""
        raw_state = str(data.get("state") or data.get("connection") or "").lower()
        prev_status = instance.socket_status
        now = utcnow()
        instance.last_heartbeat_at = now

        if raw_state == "open":
            instance.socket_status = "OPEN"
            instance.phone_online = True
            instance.reconnect_attempts = 0
            instance.next_retry_at = None
            instance.qr_code_base64 = None
            instance.pairing_code = None

            # Re-enforce passive mirroring flags on open handshake
            try:
                self.instance_manager.enforce_mirror_settings(instance)
            except EvolutionAPIError as exc:
                logger.warning("Could not re-enforce mirror settings on %s: %s", instance.instance_name, exc)

            if prev_status != "OPEN":
                self._record_diag(
                    instance,
                    "SOCKET_OPEN",
                    f"Instance {instance.instance_name} is OPEN (previous={prev_status}).",
                    severity="INFO",
                )
            db.session.commit()
            publish_monitor_event("instance_updated", instance.to_dict())

            # Immediately trigger Full Gap Scan when recovering from close/connecting/qr
            if prev_status in ("CLOSE", "CONNECTING", "QR_REQUIRED", "SERVICE_PAUSED", "CREATED"):
                self._trigger_gap_scan(instance.id, trigger="RECONNECT_RECOVERY", celery_sender=celery_sender)
            return {"action": "OPEN_RECONCILE", "status": "OPEN"}

        if raw_state == "connecting":
            instance.socket_status = "CONNECTING"
            db.session.commit()
            publish_monitor_event("instance_updated", instance.to_dict())
            return {"action": "CONNECTING", "status": "CONNECTING"}

        if raw_state == "close":
            status_code = _extract_status_code(data)
            reason = DISCONNECT_REASON_LABELS.get(status_code or 0, data.get("reason") or "Unknown socket close")
            instance.last_disconnect_code = status_code
            instance.last_disconnect_reason = reason
            instance.phone_online = False

            action_taken = self._apply_disconnect_matrix(instance, status_code, data, celery_sender=celery_sender)
            db.session.commit()
            publish_monitor_event("instance_updated", instance.to_dict())
            return {"action": action_taken, "status_code": status_code, "reason": reason}

        return {"action": "IGNORED", "raw_state": raw_state}

    def _apply_disconnect_matrix(
        self,
        instance: AgentInstance,
        status_code: Optional[int],
        data: dict[str, Any],
        celery_sender: Any = None,
    ) -> str:
        now = utcnow()

        # 440: connectionReplaced (split-brain) -> STOP RECONNECTING IMMEDIATELY
        if status_code == 440:
            instance.socket_status = "CONFLICT"
            instance.next_retry_at = None
            self._record_diag(
                instance,
                "CONFLICT_440",
                "Code 440 (connectionReplaced): Split-brain conflict detected. Reconnects halted to prevent ban.",
                severity="CRITICAL",
                status_code=440,
                payload=data,
            )
            publish_monitor_event(
                "urgent_alert",
                {
                    "instance_id": instance.id,
                    "instance_name": instance.instance_name,
                    "code": 440,
                    "message": "Split-brain conflict (440): Another session logged in. Reconnect halted.",
                },
            )
            return "LOCKED_CONFLICT_440"

        # 401: loggedOut -> Halt retries, wipe session, require fresh QR
        if status_code == 401:
            self.instance_manager.logout_and_wipe_instance(instance)
            instance.socket_status = "QR_REQUIRED"
            instance.last_disconnect_code = 401
            instance.last_disconnect_reason = DISCONNECT_REASON_LABELS[401]
            self._record_diag(
                instance,
                "LOGGED_OUT_401",
                "Code 401 (loggedOut): Stale session wiped. Fresh QR scan required.",
                severity="CRITICAL",
                status_code=401,
                payload=data,
            )
            publish_monitor_event(
                "urgent_alert",
                {
                    "instance_id": instance.id,
                    "instance_name": instance.instance_name,
                    "code": 401,
                    "message": f"Agent {instance.agent_name} logged out (401). QR scan required.",
                },
            )
            return "WIPED_QR_REQUIRED_401"

        # 403: forbidden / banned -> Trip hard circuit breaker
        if status_code == 403:
            instance.socket_status = "BANNED_OR_RESTRICTED"
            instance.next_retry_at = None
            self._record_diag(
                instance,
                "RESTRICTED_403",
                "Code 403 (forbidden): Account restricted or banned. Hard circuit breaker tripped.",
                severity="CRITICAL",
                status_code=403,
                payload=data,
            )
            publish_monitor_event(
                "urgent_alert",
                {
                    "instance_id": instance.id,
                    "instance_name": instance.instance_name,
                    "code": 403,
                    "message": f"Line {instance.phone_number} returned 403 Forbidden / Restricted.",
                },
            )
            return "CIRCUIT_OPEN_403"

        # 411: multideviceMismatch -> Purge auth & request fresh QR
        if status_code == 411:
            self.instance_manager.logout_and_wipe_instance(instance)
            instance.socket_status = "QR_REQUIRED"
            instance.last_disconnect_code = 411
            self._record_diag(
                instance,
                "MULTIDEVICE_MISMATCH_411",
                "Code 411 (multideviceMismatch): Auth purged; fresh QR pairing required.",
                severity="ERROR",
                status_code=411,
            )
            return "WIPED_QR_REQUIRED_411"

        # 500: badSession -> One soft restart; if repeated within 60s, purge & require QR
        if status_code == 500:
            last_500 = ensure_utc(instance.last_bad_session_at)
            if last_500 and (now - last_500) <= timedelta(seconds=60):
                self.instance_manager.logout_and_wipe_instance(instance)
                instance.socket_status = "QR_REQUIRED"
                instance.last_bad_session_at = None
                self._record_diag(
                    instance,
                    "BAD_SESSION_PURGED_500",
                    "Repeated Code 500 within 60s: Purged corrupted session; QR scan required.",
                    severity="ERROR",
                    status_code=500,
                )
                return "WIPED_QR_REQUIRED_500"

            instance.last_bad_session_at = now
            instance.socket_status = "CLOSE"
            self._schedule_reconnect(instance, delay_seconds=5, celery_sender=celery_sender, mode="restart")
            self._record_diag(
                instance,
                "BAD_SESSION_SOFT_RESTART_500",
                "First Code 500 (badSession): Attempting single soft restart.",
                severity="WARN",
                status_code=500,
            )
            return "SOFT_RESTART_500"

        # 515: restartRequired -> Soft restart socket without wiping creds
        if status_code == 515:
            instance.socket_status = "CONNECTING"
            self._schedule_reconnect(instance, delay_seconds=3, celery_sender=celery_sender, mode="restart")
            self._record_diag(
                instance,
                "RESTART_REQUIRED_515",
                "Code 515 (restartRequired): Scheduling clean socket restart preserving auth creds.",
                severity="WARN",
                status_code=515,
            )
            return "RESTART_REQUIRED_515"

        # 428: connectionClosed / reconnect storm -> Exponential backoff 15s -> 45s -> 120s + jitter
        if status_code == 428:
            idx = min(instance.reconnect_attempts, len(BACKOFF_SCHEDULE_428_SECONDS) - 1)
            base_delay = BACKOFF_SCHEDULE_428_SECONDS[idx]
            jitter = random.uniform(1.0, 5.0)
            delay = int(base_delay + jitter)
            instance.socket_status = "CLOSE"
            instance.reconnect_attempts += 1
            instance.next_retry_at = now + timedelta(seconds=delay)
            self._schedule_reconnect(instance, delay_seconds=delay, celery_sender=celery_sender, mode="connect")
            self._record_diag(
                instance,
                "BACKOFF_428",
                f"Code 428 (connectionClosed): Backoff attempt #{instance.reconnect_attempts} scheduled in {delay}s.",
                severity="WARN",
                status_code=428,
            )
            return f"BACKOFF_428_{delay}S"

        # 408: connectionLost / timedOut -> Wait 10s then reconnect
        if status_code == 408:
            instance.socket_status = "CLOSE"
            instance.reconnect_attempts += 1
            instance.next_retry_at = now + timedelta(seconds=10)
            self._schedule_reconnect(instance, delay_seconds=10, celery_sender=celery_sender, mode="connect")
            self._record_diag(
                instance,
                "TIMEOUT_408",
                "Code 408 (timedOut): Reconnect scheduled in 10s.",
                severity="WARN",
                status_code=408,
            )
            return "RETRY_408_10S"

        # 503: unavailableService -> Global pause & 3-minute jittered poll
        if status_code == 503:
            delay = int(180 + random.uniform(5.0, 25.0))
            instance.socket_status = "SERVICE_PAUSED"
            instance.next_retry_at = now + timedelta(seconds=delay)
            self._schedule_reconnect(instance, delay_seconds=delay, celery_sender=celery_sender, mode="connect")
            self._record_diag(
                instance,
                "UPSTREAM_OUTAGE_503",
                f"Code 503 (unavailableService): Pausing and polling reconnect in {delay}s.",
                severity="ERROR",
                status_code=503,
            )
            return f"GLOBAL_PAUSE_503_{delay}S"

        # Silent close / undefined lastDisconnect -> probe & soft reconnect
        instance.socket_status = "CLOSE"
        instance.reconnect_attempts += 1
        delay = min(15 * instance.reconnect_attempts, 90)
        instance.next_retry_at = now + timedelta(seconds=delay)
        self._schedule_reconnect(instance, delay_seconds=delay, celery_sender=celery_sender, mode="restart")
        self._record_diag(
            instance,
            "UNDEFINED_CLOSE",
            f"Socket closed without statusCode (possible zombie close). Scheduling restart in {delay}s.",
            severity="WARN",
            status_code=status_code,
            payload=data,
        )
        return f"ZOMBIE_CLOSE_RETRY_{delay}S"

    def _schedule_reconnect(
        self,
        instance: AgentInstance,
        delay_seconds: int,
        celery_sender: Any = None,
        mode: str = "connect",
    ) -> None:
        if celery_sender is not None:
            celery_sender.send_task(
                "tasks.reconnect_instance_task",
                args=[instance.id, mode],
                countdown=delay_seconds,
                queue="recovery_queue",
            )

    def _trigger_gap_scan(self, instance_id: int, trigger: str, celery_sender: Any = None) -> None:
        if celery_sender is not None:
            celery_sender.send_task(
                "tasks.scan_instance_gaps",
                args=[instance_id, trigger],
                queue="gap_scan_queue",
            )

    def execute_scheduled_reconnect(self, instance_id: int, mode: str = "connect") -> dict[str, Any]:
        instance = db.session.get(AgentInstance, instance_id)
        if not instance:
            return {"skipped": "instance_not_found"}
        if instance.socket_status in ("OPEN", "CONFLICT", "QR_REQUIRED", "BANNED_OR_RESTRICTED"):
            return {"skipped": f"status_{instance.socket_status}"}

        try:
            if mode == "restart":
                resp = self.client.restart_instance(instance.instance_name)
            else:
                resp = self.client.connect_instance(instance.instance_name)
            self._record_diag(
                instance,
                "RECONNECT_EXECUTED",
                f"Executed scheduled {mode} for {instance.instance_name}.",
            )
            db.session.commit()
            return {"status": "triggered", "mode": mode, "response": resp}
        except EvolutionAPIError as exc:
            self._record_diag(
                instance,
                "RECONNECT_ERROR",
                f"Scheduled {mode} failed: {exc.message}",
                severity="ERROR",
                status_code=exc.status_code,
            )
            db.session.commit()
            return {"status": "error", "error": exc.message}

    def check_zombie_sockets(self, celery_sender: Any = None) -> list[dict[str, Any]]:
        """
        Active Watchdog: probe OPEN instances whose heartbeat or state appears stale
        and force socket restart + gap scan if wedged.
        """
        results = []
        open_instances = AgentInstance.query.filter_by(socket_status="OPEN").all()
        if not open_instances:
            return results
        from config import get_instance_sleep_state
        now = utcnow()
        for inst in open_instances:
            sleep_st = get_instance_sleep_state(inst.id, inst.last_message_at, inst.socket_status)
            if sleep_st == "sleeping" and inst.last_heartbeat_at:
                hb = inst.last_heartbeat_at if inst.last_heartbeat_at.tzinfo else inst.last_heartbeat_at.replace(tzinfo=now.tzinfo)
                if (now - hb).total_seconds() < settings.sleeping_scan_interval_seconds:
                    results.append({"instance": inst.instance_name, "action": "sleeping_skip"})
                    continue
            try:
                state_resp = self.client.connection_state(inst.instance_name)
                api_state = (
                    (state_resp.get("instance") or {}).get("state")
                    or state_resp.get("state")
                    or ""
                ).lower()
                if api_state != "open":
                    self._record_diag(
                        inst,
                        "ZOMBIE_SOCKET_DETECTED",
                        f"DB reported OPEN but Evolution connectionState returned '{api_state}'. Restarting socket.",
                        severity="WARN",
                    )
                    try:
                        self.client.restart_instance(inst.instance_name)
                    except EvolutionAPIError:
                        try:
                            self.client.connect_instance(inst.instance_name)
                        except EvolutionAPIError:
                            pass
                    inst.socket_status = "CONNECTING"
                    self._trigger_gap_scan(inst.id, trigger="ZOMBIE_RECOVERY", celery_sender=celery_sender)
                    results.append({"instance": inst.instance_name, "action": "restarted_zombie", "api_state": api_state})
                else:
                    inst.last_heartbeat_at = now
                    results.append({"instance": inst.instance_name, "action": "healthy"})
            except EvolutionAPIError as exc:
                if exc.status_code == 404:
                    # Instance no longer exists in Evolution API -> stop 404 probe & restart loops cleanly.
                    inst.socket_status = "CREATED"
                    inst.phone_online = False
                    self._record_diag(
                        inst,
                        "INSTANCE_NOT_FOUND",
                        f"Instance {inst.instance_name} returned 404 on Evolution API; paused zombie probes until reprovisioned.",
                        severity="WARN",
                        status_code=404,
                    )
                    results.append({"instance": inst.instance_name, "action": "missing_on_evolution", "status_code": 404})
                    continue
                self._record_diag(
                    inst,
                    "ZOMBIE_PROBE_FAILED",
                    f"Connection probe failed ({exc.status_code}): {exc.message}. Triggering restart.",
                    severity="ERROR",
                    status_code=exc.status_code,
                )
                try:
                    self.client.restart_instance(inst.instance_name)
                except EvolutionAPIError:
                    pass
                inst.socket_status = "CONNECTING"
                results.append({"instance": inst.instance_name, "action": "probe_failed", "error": exc.message})
        db.session.commit()
        for inst in open_instances:
            if inst.socket_status != "OPEN":
                publish_monitor_event("instance_updated", inst.to_dict())
        return results

    def check_evolution_memory_and_rotate(self, force_rotate: bool = False) -> dict[str, Any]:
        """
        Inspect Evolution API container RAM via Docker socket; if usage >= 80% of cap
        or during off-peak rotation, pause outbound queue briefly and perform graceful restart.
        """
        redis_client = get_redis()
        try:
            import docker

            docker_client = docker.from_env()
            container = docker_client.containers.get(settings.evolution_container_name)
            stats = container.stats(stream=False)
            mem_usage = stats.get("memory_stats", {}).get("usage", 0)
            mem_cache = stats.get("memory_stats", {}).get("stats", {}).get("cache", 0)
            working_mb = max(0, (mem_usage - mem_cache)) / (1024 * 1024)
            pct = (working_mb / max(1, settings.evolution_mem_cap_mb)) * 100.0
        except Exception as exc:
            return {"status": "docker_unavailable", "error": str(exc)}

        if force_rotate or pct >= settings.evolution_mem_threshold_pct:
            redis_client.set("wa_mirror:pause_queue", "true", ex=120)
            try:
                container.restart(timeout=15)
                log = SyncDiagnosticLog(
                    event_type="EVOLUTION_GRACEFUL_ROTATION",
                    source="MEMORY_WATCHDOG",
                    severity="WARN",
                    message=f"Gracefully restarted {settings.evolution_container_name} at {working_mb:.1f} MB ({pct:.1f}%).",
                    payload={"working_mb": round(working_mb, 2), "pct": round(pct, 2), "forced": force_rotate},
                )
                db.session.add(log)
                db.session.commit()
            finally:
                redis_client.delete("wa_mirror:pause_queue")
            return {"status": "restarted", "working_mb": round(working_mb, 2), "pct": round(pct, 2)}

        return {"status": "healthy", "working_mb": round(working_mb, 2), "pct": round(pct, 2)}
