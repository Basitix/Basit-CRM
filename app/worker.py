"""Background threads that download media, run AI processing, and execute image lifecycle/maintenance jobs."""
import threading
import time


def process_media_lifecycle():
    """Run one pass of image optimization jobs, pending file deletions, and scheduled/queued maintenance."""
    from . import media_lifecycle as lc, media_maintenance as mm
    from .extensions import db
    completed = 0
    for name, fn in (
        ("media jobs", lc.process_jobs),
        ("media deletions", lc.process_deletions),
        ("maintenance schedule", mm.schedule_due),
        ("maintenance run", mm.process_next),
    ):
        try:
            out = fn()
            if isinstance(out, int):
                completed += out
            elif isinstance(out, dict):
                completed += int(out.get("deleted", 0))
        except Exception:
            db.session.rollback()
            raise
    return completed


class Worker(threading.Thread):
    def __init__(self, app, interval=2.0):
        super().__init__(name="mm-worker", daemon=True)
        self.app, self.interval, self._halt = app, interval, threading.Event()
        self._media_thread = threading.Thread(
            target=self._run_media, name="mm-media-worker", daemon=True
        )

    def start(self):
        super().start()
        self._media_thread.start()

    def run(self):
        from . import agents_data, messaging, outbound_queue
        from .integrations import evolution

        try:
            with self.app.app_context():
                outbound_queue.recover_expired_processing_jobs()
                agents_data.recover_interrupted_checkpoints()
        except Exception:
            self.app.logger.exception("Failed recovering interrupted outbound jobs on worker startup")

        delay, failures = self.interval, 0
        last_evo_sync = 0.0
        last_evo_prune = 0.0
        last_assign_expiry = 0.0
        evo_sync_interval = 30.0
        evo_prune_interval = 3600.0
        assign_expiry_interval = 60.0
        while not self._halt.wait(delay):
            try:
                with self.app.app_context():  # the session is released when the context exits
                    messaging.process_pending()
                    now = time.monotonic()
                    if (now - last_assign_expiry) >= assign_expiry_interval:
                        last_assign_expiry = now
                        from . import assignments, surveys
                        assignments.expire_due_assignments()
                        if surveys.is_survey_auto_send_enabled():
                            try:
                                surveys.process_survey_schedules()
                            except Exception:
                                from .extensions import db
                                db.session.rollback()
                                self.app.logger.exception("Survey schedule pass failed")
                    if (
                        not self.app.config.get("TESTING")
                        and evolution.is_evolution_active()
                        and (now - last_evo_sync) >= evo_sync_interval
                    ):
                        last_evo_sync = now
                        agents_data.recover_interrupted_checkpoints()
                        evolution.retry_failed_webhook_events(limit=20)
                        evolution.archive_pending_media(limit=5)
                        evolution.sync_pending_profile_pictures(limit=15)
                        evolution.sync_connected_lines(max_chats=5, messages_per_chat=10)
                        if (now - last_evo_prune) >= evo_prune_interval:
                            last_evo_prune = now
                            evolution.prune_completed_webhook_events(retention_days=30)
                            evolution.prune_unlinked_contact_avatars()
            except Exception:  # keep the loop alive; the error is logged
                self.app.logger.exception("Background worker error")
                failures += 1
                delay = min(self.interval * (2 ** failures), 60)
            else:
                failures = 0
                delay = self.interval

    def _run_media(self):
        media_interval = max(self.interval, 2.0)
        delay, failures = media_interval, 0
        while not self._halt.wait(delay):
            try:
                with self.app.app_context():
                    process_media_lifecycle()
            except Exception:
                self.app.logger.exception("Background media worker error")
                failures += 1
                delay = min(media_interval * (2 ** failures), 60)
            else:
                failures = 0
                delay = media_interval

    def stop(self):
        from . import media_maintenance as mm
        self._halt.set()
        mm.stop_event.set()
        self.join(timeout=10)
        if self._media_thread.is_alive():
            self._media_thread.join(timeout=10)


def start_worker(app):
    w = Worker(app)
    w.start()
    return w
