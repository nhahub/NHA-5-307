"""Fetch Egypt jobs from Bayt by running the Apify "Bayt Scraper" actor through the Apify API.

One command does what you did by hand in the Apify console (set the input, press Start, export the dataset):
    python src/bayt_fetch.py
It writes data/bayt_<date>_<time>.json in the pipeline's raw format; then load it:
    python src/run_all.py --skip-scrape --json data/bayt_<date>_<time>.json

Setup: Apify Console > Settings > API & integrations > copy your personal API token into .env:
    APIFY_TOKEN=your_token
Optional (.env or environment):
    BAYT_KEYWORDS        comma separated      (default: 10 NEW keywords, see DEFAULT_KEYWORDS)
    BAYT_MAX_ITEMS       jobs per keyword     (default 50)
    BAYT_COUNTRY         default "egypt"
    BAYT_DETAILS         "true" = open every job page to get real skills (costs more, default true)
    BAYT_BUDGET_USD      hard budget for this whole run (default 2.5)
    BAYT_PRICE_PER_JOB   your estimated price per job in USD (default 0.005 with details, 0.0025 without)
    BAYT_INPUT_FILE      JSON file with the actor input to use as a template (copy it from the actor's
                         Input tab > JSON); "keyword" is replaced for every run
    BAYT_ACTOR           default parseforge~bayt-scraper

Cost: Apify bills per result (the actor page lists about $2.50 per 1,000 jobs, $5 per 1,000 with details).
The script estimates the spend (jobs x price), shrinks or skips keywords so the estimate stays under
BAYT_BUDGET_USD, and also sends the budget to Apify as a per-run cap (maxTotalChargeUsd).
The data is saved after every keyword, so a crash or a stop never loses what you already paid for.
Always confirm the real cost in Apify Console > Billing.
"""
import json
import logging
import math
import sys
import time
from pathlib import Path

import requests

from config import get_env
from external_sources import new_external_path, normalize_records, write_records

log = logging.getLogger("bayt")

API = "https://api.apify.com/v2"
# New keywords: none of these were scraped before (earlier run: data engineer, data scientist,
# power bi, sql, machine learning), so they should return mostly new jobs.
DEFAULT_KEYWORDS = [
    "data analyst",
    "business intelligence",
    "etl developer",
    "python developer",
    "data warehouse",
    "big data",
    "analytics engineer",
    "database administrator",
    "data architect",
    "ssis",
]
FINAL_STATES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
MIN_JOBS_PER_RUN = 5                                    # not worth starting a run for fewer jobs than this


def build_input(keyword: str, country: str, max_items: int, details: bool, template: dict | None = None) -> dict:
    payload = dict(template or {})
    payload.update({"keyword": keyword})
    if not template:                                   # a template file is used exactly as the user set it
        payload.update({"country": country, "maxItems": max_items, "sortBy": "date", "includeDetails": details})
    return payload


def run_actor(token: str, actor: str, payload: dict, poll_seconds: float = 5, timeout: float = 900,
              max_charge: float | None = None) -> list[dict]:
    """Start one actor run, wait for it to finish and return the items of its dataset.

    max_charge (USD) is passed to Apify as maxTotalChargeUsd so the run stops by itself at that cost.
    """
    headers = {"Authorization": f"Bearer {token}"}
    params = {"maxTotalChargeUsd": round(max_charge, 4)} if max_charge else None
    resp = requests.post(f"{API}/acts/{actor}/runs", json=payload, headers=headers, params=params, timeout=60)
    if resp.status_code in (401, 403):
        sys.exit("Apify refused the token (HTTP %s). Check APIFY_TOKEN in .env." % resp.status_code)
    if resp.status_code == 404:
        sys.exit(f"Apify actor '{actor}' not found. Check BAYT_ACTOR.")
    if resp.status_code == 400:
        sys.exit(f"Apify rejected the input: {resp.text[:300]}")
    resp.raise_for_status()
    run = resp.json()["data"]
    run_id, dataset_id = run["id"], run["defaultDatasetId"]

    deadline = time.time() + timeout
    status = run.get("status")
    while status not in FINAL_STATES:
        if time.time() > deadline:
            requests.post(f"{API}/actor-runs/{run_id}/abort", headers=headers, timeout=30)
            log.warning(f"Run {run_id} took longer than {timeout}s and was aborted; using what it collected.")
            break
        time.sleep(poll_seconds)
        info = requests.get(f"{API}/actor-runs/{run_id}", headers=headers, timeout=30)
        info.raise_for_status()
        status = info.json()["data"]["status"]
    if status in {"FAILED"}:
        log.warning(f"Run {run_id} FAILED; check it in the Apify console.")

    items = requests.get(f"{API}/datasets/{dataset_id}/items", params={"clean": "true", "format": "json"},
                         headers=headers, timeout=120)
    items.raise_for_status()
    return items.json()


def main() -> None:
    token = get_env("APIFY_TOKEN")
    if not token:
        sys.exit("APIFY_TOKEN is missing. Add it to .env (Apify Console > Settings > API & integrations).")
    keywords = [k.strip() for k in (get_env("BAYT_KEYWORDS") or "").split(",") if k.strip()] or DEFAULT_KEYWORDS
    template_file = get_env("BAYT_INPUT_FILE")
    template = json.loads(Path(template_file).read_text(encoding="utf-8")) if template_file else None
    country = get_env("BAYT_COUNTRY") or "egypt"
    max_items = int(get_env("BAYT_MAX_ITEMS") or 50)
    details = (get_env("BAYT_DETAILS") or "true").lower() == "true"
    actor = get_env("BAYT_ACTOR") or "parseforge~bayt-scraper"
    timeout = float(get_env("BAYT_TIMEOUT") or 900)
    budget = float(get_env("BAYT_BUDGET_USD") or 2.5)
    price = float(get_env("BAYT_PRICE_PER_JOB") or (0.005 if details else 0.0025))

    planned = len(keywords) * max_items
    log.info(f"Plan: {len(keywords)} keywords x up to {max_items} jobs = {planned} jobs; "
             f"estimated max cost ${planned * price:.2f}, budget ${budget:.2f} "
             f"({'with' if details else 'without'} details, ${price:.4f}/job)")

    out = new_external_path("bayt")
    all_items: list[dict] = []
    spent = 0.0
    for keyword in keywords:
        remaining = budget - spent
        allowed = min(max_items, math.floor(remaining / price)) if price > 0 else max_items
        if allowed < MIN_JOBS_PER_RUN:
            log.warning(f"Budget reached (estimated ${spent:.2f} of ${budget:.2f}); skipping '{keyword}' and the rest.")
            break
        log.info(f"Running '{keyword}' (up to {allowed} jobs) ...")
        items = run_actor(token, actor, build_input(keyword, country, allowed, details, template),
                          timeout=timeout, max_charge=remaining)
        spent += len(items) * price
        log.info(f"'{keyword}': {len(items)} jobs | estimated spend so far ${spent:.2f} of ${budget:.2f}")
        all_items.extend(items)

        records = normalize_records("bayt", all_items)   # save after every keyword: nothing paid for is lost
        if records:
            write_records(records, out)

    records = normalize_records("bayt", all_items)
    if not records:
        sys.exit("Bayt returned no usable jobs. Check the actor run in the Apify console.")
    write_records(records, out)
    with_skills = sum(1 for r in records if r["skills"] != "N/A")
    log.info(f"{len(records)} unique jobs ({with_skills} with skills) saved to {out}; "
             f"estimated spend ${spent:.2f} (check the real cost in Apify > Billing)")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


if __name__ == "__main__":
    main()