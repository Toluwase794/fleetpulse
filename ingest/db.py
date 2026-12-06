import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def connect(**kwargs):
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "fleetpulse"),
        user=os.getenv("POSTGRES_USER", "fleetpulse"),
        password=os.getenv("POSTGRES_PASSWORD", "fleetpulse"),
        options="-c timezone=UTC",
        **kwargs,
    )
