"""Run the whole pipeline: scrape -> bronze -> silver -> gold -> SQL Server.

Usage:
    python run_all.py                       # full run (scrapes first)
    python run_all.py --skip-scrape         # reuse the newest data/wuzzuf_scrape_*.json
    python run_all.py --json data/my_file.json   # load a specific JSON into bronze
    python run_all.py --skip-scrape --json data/wuzzuf_jobs_1.json --date 2026-11-02 --replace
                                            # old file: store it under the day it was really scraped
"""
import argparse
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from config import latest_scrape_path, new_scrape_path  # also loads .env and sets up logging

log = logging.getLogger("run_all")
SRC_DIR = Path(__file__).resolve().parent


def run(step: str, *cmd: str) -> None:
    log.info(f"=== {step} ===")
    start = time.time()
    script, *script_args = cmd
    result = subprocess.run([sys.executable, str(SRC_DIR / script), *script_args])
    if result.returncode != 0:
        sys.exit(f"Step '{step}' failed (exit code {result.returncode}). Pipeline stopped.")
    log.info(f"--- {step} done in {time.time() - start:.1f}s")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-scrape", action="store_true")
    parser.add_argument("--json", default=None, help="JSON to load into bronze (default: this run's scrape, or the newest scrape with --skip-scrape)")
    parser.add_argument("--date", help="real scrape date YYYY-MM-DD for files without scraped_at")
    parser.add_argument("--replace", action="store_true", help="remove older bronze copies of this file")
    args = parser.parse_args()

    if not args.skip_scrape:
        if args.json is None:
            args.json = str(new_scrape_path())      # fresh name: older scrapes in data/ stay untouched
        os.environ["WUZZUF_OUTPUT"] = args.json    # the scraper subprocess writes exactly here
        run("1/5 scrape Wuzzuf", "Scraping.py")
    elif args.json is None:
        latest = latest_scrape_path()
        args.json = str(latest) if latest else None
    if not args.json or not os.path.exists(args.json):
        sys.exit(f"{args.json or 'No data/wuzzuf_scrape_*.json'} not found. Use --json <file>.")
    bronze_args = [args.json]
    if args.date:
        bronze_args += ["--date", args.date]
    if args.replace:
        bronze_args.append("--replace")
    run("2/5 load to bronze", "load_json_to_bronze.py", *bronze_args)
    run("3/5 bronze -> silver", "silver.py")
    run("4/5 silver -> gold", "gold.py")
    run("5/5 gold -> SQL Server", "loadWH.py")
    log.info("Pipeline finished successfully.")


if __name__ == "__main__":
    main()
