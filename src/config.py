"""Shared settings: one place that loads .env and builds the MinIO client.

Every script (bronze / silver / gold / warehouse loader) imports from here, so
running any of them on its own reads the same .env as run_all.py does.

.env keys:
    MINIO_ENDPOINT, MINIO_ROOT_USER, MINIO_ROOT_PASSWORD   (MINIO_SECURE optional)
The old names MINIO_ACCESS_KEY / MINIO_SECRET_KEY are still accepted as a fallback.
"""
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from minio import Minio

# One BLAS thread: some Windows PCs crash in OpenBLAS ("pthread_create failed") when numpy starts many threads.
# Scripts that import config before pandas get this for free; the others set it themselves.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"          # scraped JSON files live here (gitignored)
SQL_DIR = PROJECT_ROOT / "sql"


def new_scrape_path() -> Path:
    """A fresh file name per scrape, so a new run can never overwrite older scraped data."""
    return DATA_DIR / f"wuzzuf_scrape_{datetime.now():%Y-%m-%d_%H%M}.json"


def latest_scrape_path() -> Path | None:
    """Newest data/wuzzuf_scrape_*.json (names sort by date), or None if there is none."""
    files = sorted(DATA_DIR.glob("wuzzuf_scrape_*.json"))
    return files[-1] if files else None


def _env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


def get_env(*names: str, default: str | None = None) -> str | None:
    """First non-empty environment variable among `names` (reads .env too)."""
    return _env(*names, default=default)


def get_minio_client() -> Minio:
    access_key = _env("MINIO_ROOT_USER", "MINIO_ACCESS_KEY")
    secret_key = _env("MINIO_ROOT_PASSWORD", "MINIO_SECRET_KEY")
    if not access_key or not secret_key:
        raise RuntimeError(
            "MinIO credentials are missing. Copy .env.example to .env and set "
            "MINIO_ROOT_USER and MINIO_ROOT_PASSWORD."
        )
    return Minio(
        _env("MINIO_ENDPOINT", default="localhost:9000"),
        access_key=access_key,
        secret_key=secret_key,
        secure=_env("MINIO_SECURE", default="false").lower() == "true",
    )


# ---------------------------------------------------------------- SQL Server
def get_database_name() -> str:
    full = os.getenv("SQLSERVER_CONN_STR")
    if full:
        match = re.search(r"(?i)(?:DATABASE|Initial Catalog)=([^;]+)", full)
        if match:
            return match.group(1).strip()
    return _env("SQLSERVER_DATABASE", default="JobMarketDW")


def get_sqlserver_conn_str(database: str | None = None) -> str:
    """Connection string for the warehouse (pass database="master" to create the DB itself).

    Either set SQLSERVER_CONN_STR to a full ODBC string, or set the parts:
    SQLSERVER_SERVER, SQLSERVER_DATABASE, and optionally SQLSERVER_USER / SQLSERVER_PASSWORD
    (without them Windows authentication is used).
    """
    full = os.getenv("SQLSERVER_CONN_STR")
    if full:
        if not database:
            return full
        if re.search(r"(?i)(?:DATABASE|Initial Catalog)=", full):
            return re.sub(r"(?i)(?:DATABASE|Initial Catalog)=[^;]*", f"DATABASE={database}", full)
        return full.rstrip(";") + f";DATABASE={database};"

    driver = _env("SQLSERVER_DRIVER", default="ODBC Driver 18 for SQL Server")
    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={_env('SQLSERVER_SERVER', default='localhost')}",
        f"DATABASE={database or get_database_name()}",
    ]
    user = _env("SQLSERVER_USER")
    if user:
        password = (_env("SQLSERVER_PASSWORD", default="") or "").replace("}", "}}")
        parts += [f"UID={user}", f"PWD={{{password}}}"]
    else:
        parts.append("Trusted_Connection=yes")
    parts.append("TrustServerCertificate=yes")
    return ";".join(parts) + ";"
