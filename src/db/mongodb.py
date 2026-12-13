import logging
from typing import Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, IndexModel

from src import settings
from src.db.collections import (
    DETECTED_TRANSACTIONS_COLLECTION,
    NOTIFICATION_SETTINGS_COLLECTION,
    PAYMENTS_COLLECTION,
    SCHEMES_COLLECTION,
)

logger = logging.getLogger(__name__)


async def ensure_indexes(db: AsyncIOMotorDatabase) -> None:
    """Create required MongoDB indexes idempotently to enforce data integrity."""
    await db[SCHEMES_COLLECTION].create_indexes(
        [
            IndexModel([("is_active", ASCENDING)], name="idx_schemes_is_active"),
        ]
    )

    await db[PAYMENTS_COLLECTION].create_indexes(
        [
            IndexModel(
                [("scheme_id", ASCENDING), ("installment_number", ASCENDING)],
                unique=True,
                name="uq_payments_scheme_installment",
            ),
            IndexModel(
                [("scheme_id", ASCENDING), ("billing_month", ASCENDING)],
                unique=True,
                name="uq_payments_scheme_month",
            ),
            IndexModel(
                [("transaction_reference", ASCENDING)],
                unique=True,
                partialFilterExpression={"transaction_reference": {"$type": "string"}},
                name="uq_payments_transaction_reference",
            ),
            IndexModel(
                [("scheme_id", ASCENDING), ("status", ASCENDING), ("due_date", ASCENDING)],
                name="idx_payments_scheme_status_due",
            ),
        ]
    )

    await db[NOTIFICATION_SETTINGS_COLLECTION].create_indexes(
        [
            IndexModel(
                [("scheme_id", ASCENDING)],
                unique=True,
                name="uq_notification_settings_scheme",
            ),
        ]
    )

    await db[DETECTED_TRANSACTIONS_COLLECTION].create_indexes(
        [
            IndexModel(
                [("raw_hash", ASCENDING)],
                unique=True,
                name="uq_detected_tx_raw_hash",
            ),
            IndexModel(
                [("verification_status", ASCENDING), ("created_at", DESCENDING)],
                name="idx_detected_tx_status_created",
            ),
        ]
    )


class MongoDBManager:
    """Manages lifecycle of the local Motor MongoDB client and database."""

    def __init__(self) -> None:
        self.client: Optional[AsyncIOMotorClient] = None
        self.db: Optional[AsyncIOMotorDatabase] = None

    async def connect(self) -> None:
        """Connect to local MongoDB Community Edition and initialize indexes."""
        logger.info(
            "Connecting to local MongoDB at %s (db=%s)",
            settings.MONGODB_URI,
            settings.MONGODB_DB_NAME,
        )
        self.client = AsyncIOMotorClient(
            settings.MONGODB_URI,
            serverSelectionTimeoutMS=5000,
        )
        self.db = self.client[settings.MONGODB_DB_NAME]
        await self.client.admin.command("ping")
        await ensure_indexes(self.db)
        logger.info("MongoDB connected and indexes verified.")

    async def close(self) -> None:
        """Close the MongoDB client connection."""
        if self.client is not None:
            self.client.close()
            self.client = None
            self.db = None
            logger.info("MongoDB connection closed.")

    async def ping(self) -> bool:
        """Check whether MongoDB is currently reachable."""
        if self.client is None:
            return False
        try:
            await self.client.admin.command("ping")
            return True
        except Exception as exc:
            logger.warning("MongoDB ping failed: %s", exc)
            return False


db_manager = MongoDBManager()
