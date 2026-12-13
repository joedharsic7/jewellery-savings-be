from contextlib import asynccontextmanager
import logging
from typing import Optional

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from src.api.v1 import (
    gold_rates_router,
    health_router,
    notifications_router,
    payments_router,
    schemes_router,
)
from src import settings
from src.core.logging import setup_logging
from src.db.mongodb import db_manager
from src.scheduler.status_updater import PaymentStatusScheduler
from src.service.payments.payment_service import sync_payment_statuses

logger = logging.getLogger(__name__)


def create_app(
    db_override: Optional[AsyncIOMotorDatabase] = None,
    start_scheduler: bool = True,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    setup_logging()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        scheduler: Optional[PaymentStatusScheduler] = None
        if db_override is not None:
            app_instance.state.db = db_override
        else:
            await db_manager.connect()
            app_instance.state.db = db_manager.db

        await sync_payment_statuses(app_instance.state.db)

        if start_scheduler:
            scheduler = PaymentStatusScheduler(app_instance.state.db)
            scheduler.start()

        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown()
            if db_override is None:
                await db_manager.close()

    app = FastAPI(
        title=settings.APP_NAME,
        description=(
            "Local-first REST API for tracking monthly jewellery savings schemes, "
            "automatic payment schedules, missed payments, and reminders."
        ),
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal server error occurred."},
        )

    app.include_router(health_router)
    app.include_router(gold_rates_router)
    app.include_router(schemes_router)
    app.include_router(payments_router)
    app.include_router(notifications_router)

    @app.get("/", tags=["Health"])
    async def root() -> dict:
        return {
            "app": settings.APP_NAME,
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_app()
