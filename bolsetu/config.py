"""Settings, read from the environment or the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "").strip()

# "live" calls Sarvam and spends credits. "practice" never does: typing works, voice does not.
MODE = os.environ.get("BOLSETU_MODE", "").strip() or ("live" if SARVAM_API_KEY else "practice")
if MODE not in ("live", "practice"):
    raise SystemExit("BOLSETU_MODE must be live or practice.")

# Sarvam calls stop for the day once this many rupees of credits are used.
DAILY_CREDIT_LIMIT = float(os.environ.get("DAILY_CREDIT_LIMIT") or 50)

DATABASE_URL = os.environ.get("DATABASE_URL") or f"sqlite:///{(ROOT / 'shop.db').as_posix()}"
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(prefix):]

SPEECH_CACHE = ROOT / ".speech-cache"
SECURE_COOKIE = os.environ.get("SECURE_COOKIE") == "1"
HOST = os.environ.get("HOST") or "127.0.0.1"
PORT = int(os.environ.get("PORT") or 8000)
