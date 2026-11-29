"""
Scheduled Dataset Update Service using APScheduler.

Runs periodic Overpass API collection, validation/cleaning/deduplication,
triggers thread-safe SafetyEngine hot-reload, invalidates route caches, and
notifies connected clients over the SSE EventBus.
"""

import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from src.processing.dataset_updater import DatasetUpdater
from src.services.event_bus import EventBus

logger = logging.getLogger(__name__)


class SafetyUpdateScheduler:
    """Manages periodic background dataset updates with APScheduler."""

    def __init__(
        self,
        updater: Optional[DatasetUpdater] = None,
        on_datasets_updated: Optional[Callable[[Dict[str, Any]], None]] = None,
        event_bus: Optional[EventBus] = None,
        interval_minutes: Optional[int] = None,
    ):
        self.updater = updater or DatasetUpdater()
        self.on_datasets_updated = on_datasets_updated
        self.event_bus = event_bus

        env_interval = os.environ.get("SAFEGUARD_UPDATE_INTERVAL_MINUTES")
        if interval_minutes is not None:
            self.interval_minutes = max(1, int(interval_minutes))
        elif env_interval and env_interval.isdigit():
            self.interval_minutes = max(1, int(env_interval))
        else:
            self.interval_minutes = 60

        self._scheduler = BackgroundScheduler(daemon=True)
        self._run_lock = threading.Lock()
        self._started = False
        self._last_result: Optional[Dict[str, Any]] = None
        self._last_run_at: Optional[str] = None

    def run_once(self) -> Dict[str, Any]:
        """Execute one update cycle safely (non-overlapping via lock)."""
        if not self._run_lock.acquire(blocking=False):
            return {"status": "skipped", "reason": "update_already_in_progress"}

        try:
            result = self.updater.run_update()
            self._last_run_at = datetime.now(timezone.utc).isoformat()
            self._last_result = result

            if result.get("updated_datasets"):
                logger.info(
                    "Datasets updated: %s",
                    ", ".join(result["updated_datasets"]),
                )
                if self.on_datasets_updated:
                    try:
                        self.on_datasets_updated(result)
                    except Exception as exc:
                        logger.exception("on_datasets_updated callback failed: %s", exc)

                if self.event_bus:
                    self.event_bus.publish(
                        "dataset_updated",
                        {
                            "updated_datasets": result["updated_datasets"],
                            "timestamp": result["timestamp"],
                            "summary": (
                                "Live map safety data updated ("
                                + ", ".join(result["updated_datasets"])
                                + ")"
                            ),
                        },
                    )
            return result
        except Exception as exc:
            logger.exception("Scheduled dataset update failed: %s", exc)
            err_result = {
                "status": "error",
                "updated_datasets": [],
                "errors": [str(exc)],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            self._last_result = err_result
            return err_result
        finally:
            self._run_lock.release()

    def start(self, run_immediately: bool = False) -> None:
        """Start APScheduler background job if not already running."""
        if self._started:
            return
        self._scheduler.add_job(
            self.run_once,
            trigger=IntervalTrigger(minutes=self.interval_minutes),
            id="safeguard_osm_dataset_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()
        self._started = True
        logger.info(
            "APScheduler started: OSM safety dataset refresh every %d min.",
            self.interval_minutes,
        )
        if run_immediately:
            threading.Thread(target=self.run_once, daemon=True, name="initial-osm-sync").start()

    def stop(self) -> None:
        """Shut down APScheduler cleanly."""
        if not self._started:
            return
        try:
            self._scheduler.shutdown(wait=False)
        except Exception:
            pass
        self._started = False

    def status(self) -> Dict[str, Any]:
        next_run = None
        if self._started:
            job = self._scheduler.get_job("safeguard_osm_dataset_refresh")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()
        return {
            "running": self._started,
            "interval_minutes": self.interval_minutes,
            "last_run_at": self._last_run_at,
            "next_run_at": next_run,
            "last_result": self._last_result,
        }
