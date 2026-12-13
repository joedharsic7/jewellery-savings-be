from src.api.v1.health.router import router as health_router
from src.api.v1.notifications.router import router as notifications_router
from src.api.v1.payments.router import router as payments_router
from src.api.v1.schemes.router import router as schemes_router

__all__ = [
    "health_router",
    "notifications_router",
    "payments_router",
    "schemes_router",
]
