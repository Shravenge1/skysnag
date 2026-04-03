"""
scheduler.py — Background deal scanning with APScheduler

Runs deal_finder.run_full_scan() every SCAN_INTERVAL_HOURS.
Also runs a quick cleanup job every hour.
"""

import logging
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

import config
import database as db
import deal_finder as finder

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def _scan_job():
    logger.info("⏰ Scheduled scan triggered")
    try:
        n = finder.run_full_scan()
        logger.info(f"✅ Scheduled scan done — {n} deals found")
    except Exception as e:
        logger.error(f"Scan job error: {e}", exc_info=True)


def _cleanup_job():
    try:
        db.expire_old_deals(max_age_hours=config.DEAL_EXPIRY_HOURS)
    except Exception as e:
        logger.error(f"Cleanup job error: {e}")


def start(run_immediately: bool = False):
    global _scheduler

    _scheduler = BackgroundScheduler(timezone="UTC")

    # Main deal scan
    _scheduler.add_job(
        _scan_job,
        trigger=IntervalTrigger(hours=config.SCAN_INTERVAL_HOURS),
        id="deal_scan",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # Cleanup expired deals every hour
    _scheduler.add_job(
        _cleanup_job,
        trigger=IntervalTrigger(hours=1),
        id="deal_cleanup",
        replace_existing=True,
    )

    _scheduler.start()
    logger.info(f"✅ Scheduler started — scanning every {config.SCAN_INTERVAL_HOURS}h")

    if run_immediately:
        import threading
        t = threading.Thread(target=_scan_job, daemon=True)
        t.start()


def stop():
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
