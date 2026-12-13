import logging
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from motor.motor_asyncio import AsyncIOMotorDatabase

from src import settings
from src.core.timezone import get_app_tz
from src.service.payments.payment_service import sync_payment_statuses

logger = logging.getLogger(__name__)


class PaymentStatusScheduler:
    """Lightweight daily IST scheduler for evaluating due-today and overdue payments."""

    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self.db = db
        self.scheduler: Optional[AsyncIOScheduler] = None

    async def _run_status_check(self) -> None:
        try:
            updated_count = await sync_payment_statuses(self.db)
            logger.info("Scheduled status evaluation finished (updated=%d).", updated_count)
        except Exception:
            logger.exception("Scheduled payment status evaluation failed.")

    def start(self) -> None:
        """Start the daily cron job if enabled in settings."""
        if not settings.SCHEDULER_ENABLED:
            logger.info("Payment status scheduler is disabled via config.")
            return

        tz = get_app_tz()
        self.scheduler = AsyncIOScheduler(timezone=tz)
        self.scheduler.add_job(
            self._run_status_check,
            trigger=CronTrigger(
                hour=settings.STATUS_CHECK_HOUR,
                minute=settings.STATUS_CHECK_MINUTE,
                timezone=tz,
            ),
            id="daily_payment_status_sync",
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=3600,
        )
        self.scheduler.start()
        logger.info(
            "Payment status scheduler started (daily at %02d:%02d %s).",
            settings.STATUS_CHECK_HOUR,
            settings.STATUS_CHECK_MINUTE,
            settings.TIMEZONE,
        )

    def shutdown(self) -> None:
        """Shut down the scheduler gracefully."""
        if self.scheduler is not None and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            logger.info("Payment status scheduler stopped.")
