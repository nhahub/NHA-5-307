"""Load the raw JSON files of data/ into the MinIO bronze bucket, only the ones that are not there yet.

Used by bootstrap.py (new machine: rebuild the whole lake from data/) and by update_all.py (after a scrape).

    python src/ingest_files.py --list      # show what would be loaded
    python src/ingest_files.py             # load it

A file counts as "not there yet" when no object with its name exists in bronze, or when the object has another size
(for example a Jooble file that was enriched with jooble_fetch.py --details-only after it was loaded).

Which day a file is stored under (bronze/wuzzuf/ingestion_date=<day>/): silver dates records that have no scraped_at
from this day, so it matters only for old files. The day is taken from, in this order:
  1. data/ingest_dates.json   {"wuzzuf_jobs_1.json": "2026-11-02", ...}   (edit it if you know the real day)
  2. the newest scraped_at inside the file
  3. a yyyy-mm-dd in the file name
  4. the file's modified date
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from config import DATA_DIR, get_minio_client

log = logging.getLogger("ingest")

BRONZE_BUCKET = "bronze"
BRONZE_PREFIX = "wuzzuf/"             # every source is stored under this prefix; silver reads the whole bucket
EXIT_NOTHING_NEW = 99                 # --skip-if-nothing-new: Airflow's BashOperator marks a task that exits 99 as "skipped"
OVERRIDES_FILE = "ingest_dates.json"
_DATE_IN_NAME = re.compile(r"(20\d{2}-\d{2}-\d{2})")


@dataclass
class Pending:
    path: Path
    day: date
    records: int
    reason: str                       # "new" or "changed"


def read_jobs(path: Path) -> list[dict] | None:
    """The job records of a raw file, or None when it is not a job file (broken JSON, some other kind of JSON)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    items = data if isinstance(data, list) else [data]
    jobs = [r for r in items if isinstance(r, dict)]
    if not any(r.get("title") and (r.get("link") or r.get("job_id")) for r in jobs):
        return None
    return jobs


def load_overrides(data_dir: Path) -> dict[str, str]:
    path = data_dir / OVERRIDES_FILE
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning(f"{OVERRIDES_FILE} is not valid JSON; ignored.")
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and not k.startswith("_") and isinstance(v, str)}


def _as_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def bronze_date_for(path: Path, jobs: list[dict], overrides: dict[str, str]) -> date:
    """The ingestion day a file is stored under (see the module docstring for the order of the rules)."""
    if path.name in overrides:
        found = _as_date(overrides[path.name])
        if found:
            return found
        log.warning(f"{OVERRIDES_FILE}: '{overrides[path.name]}' is not a date (yyyy-mm-dd); ignored for {path.name}.")
    stamps = [d for d in (_as_date(str(r["scraped_at"])) for r in jobs if r.get("scraped_at")) if d]
    if stamps:
        return max(stamps)
    match = _DATE_IN_NAME.search(path.name)
    if match:
        found = _as_date(match.group(1))
        if found:
            return found
    return datetime.fromtimestamp(path.stat().st_mtime).date()


def data_files(data_dir: Path | None = None) -> list[Path]:
    data_dir = data_dir or DATA_DIR
    return sorted(p for p in data_dir.glob("*.json") if p.name != OVERRIDES_FILE and not p.name.startswith("_"))


def bronze_sizes(client) -> dict[str, int]:
    """File name -> size of every object already in bronze (all ingestion days)."""
    if not client.bucket_exists(BRONZE_BUCKET):
        return {}
    return {obj.object_name.rsplit("/", 1)[-1]: obj.size
            for obj in client.list_objects(BRONZE_BUCKET, prefix=BRONZE_PREFIX, recursive=True)}


def find_pending(client, data_dir: Path | None = None) -> tuple[list[Pending], list[Path]]:
    """(files that must be loaded, files ignored because they are not job files)."""
    data_dir = data_dir or DATA_DIR
    known = bronze_sizes(client)
    overrides = load_overrides(data_dir)
    pending: list[Pending] = []
    ignored: list[Path] = []
    for path in data_files(data_dir):
        jobs = read_jobs(path)
        if jobs is None:
            ignored.append(path)
            continue
        if path.name not in known:
            reason = "new"
        elif known[path.name] != path.stat().st_size:
            reason = "changed"
        else:
            continue
        pending.append(Pending(path, bronze_date_for(path, jobs, overrides), len(jobs), reason))
    return pending, ignored


def load_pending(pending: list[Pending]) -> list[Pending]:
    """Upload the files to bronze. Returns the ones that failed (the rest are loaded)."""
    import load_json_to_bronze

    failed: list[Pending] = []
    for item in pending:
        try:
            # replace=True removes older copies of the same file name stored under another day
            load_json_to_bronze.main(str(item.path), item.day, True)
        except Exception as exc:  # noqa: BLE001 - report and carry on with the other files
            log.error(f"{item.path.name}: could not be loaded ({exc})")
            failed.append(item)
    return failed


def describe(item: Pending) -> str:
    return f"{item.path.name} ({item.records:,} records, stored under {item.day}, {item.reason})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the JSON files of data/ that are not in the bronze bucket yet.")
    parser.add_argument("--list", action="store_true", help="only show what would be loaded")
    parser.add_argument("--skip-if-nothing-new", action="store_true",
                        help=f"exit with code {EXIT_NOTHING_NEW} when there is no new file (Airflow then skips the stages after it)")
    args = parser.parse_args(argv)
    client = get_minio_client()
    pending, ignored = find_pending(client)
    for path in ignored:
        print(f"ignored (not a job file): {path.name}")
    if not pending:
        print("bronze already holds every file in data/")
        return EXIT_NOTHING_NEW if args.skip_if_nothing_new and not args.list else 0
    for item in pending:
        print(("would load: " if args.list else "loading: ") + describe(item))
    if args.list:
        return 0
    failed = load_pending(pending)
    print(f"{len(pending) - len(failed)} of {len(pending)} files loaded")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
