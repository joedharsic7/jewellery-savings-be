import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]

load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


APP_NAME: str = os.getenv("APP_NAME", "Personal Jewellery Savings Scheme Tracker")
APP_ENV: str = os.getenv("APP_ENV", "development")
HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "8000"))
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
TIMEZONE: str = os.getenv("TIMEZONE", "Asia/Kolkata")

MONGODB_URI: str = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
MONGODB_DB_NAME: str = os.getenv("MONGODB_DB_NAME", "jewellery_savings")

API_KEY: str = os.getenv("API_KEY", "")

SCHEDULER_ENABLED: bool = _get_bool("SCHEDULER_ENABLED", True)
STATUS_CHECK_HOUR: int = int(os.getenv("STATUS_CHECK_HOUR", "0"))
STATUS_CHECK_MINUTE: int = int(os.getenv("STATUS_CHECK_MINUTE", "5"))

BULLION_API_BASE_URL: str = os.getenv(
    "BULLION_API_BASE_URL", "https://api.dharun.dev/v1/bullion"
).rstrip("/")
BULLION_API_TIMEOUT_SECONDS: float = float(
    os.getenv("BULLION_API_TIMEOUT_SECONDS", "10.0")
)
BULLION_CACHE_TTL_SECONDS: int = int(os.getenv("BULLION_CACHE_TTL_SECONDS", "300"))
