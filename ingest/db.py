import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def connect(*, dbname=None, **kwargs):
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=dbname if dbname is not None else os.getenv("POSTGRES_DB", "station_pulse"),
        user=os.getenv("POSTGRES_USER", "station_pulse"),
        password=os.getenv("POSTGRES_PASSWORD", "station_pulse"),
        options="-c timezone=UTC",
        **kwargs,
    )
