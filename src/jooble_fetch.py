"""Fetch Egypt job postings from the Jooble REST API into data/jooble_<date>_<time>.json.

Setup: register for a key on the Jooble API page of your country (the key arrives by e-mail), then put it in .env:
    JOOBLE_API_KEY=your_key
Optional (.env or environment):
    JOOBLE_QUERIES        comma separated keywords      (default: ~28 data / tech keywords)
    JOOBLE_LOCATION       default "Egypt"; several allowed: "Egypt,Cairo,Giza,Alexandria" (each is its own stream)
    JOOBLE_MAX_PAGES      pages per keyword             (default 5)
    JOOBLE_PAGE_SIZE      jobs per page (ResultOnPage)  (default 50; if the API rejects it, the default size is used)
    JOOBLE_MAX_REQUESTS   hard cap per run              (default 90; the free plan allows about 100 requests a day)
    JOOBLE_DELAY          seconds between API calls     (default 1.0)
    JOOBLE_DETAILS        "true" = open every job link and read the full description (default true)
    JOOBLE_DETAIL_MAX     max job pages to open         (default 1500)
    JOOBLE_DETAIL_DELAY   seconds between job pages     (default 1.5)
    JOOBLE_BROAD          "true" = use ~90 queries covering the whole job market, not only data/tech (default false);
                          the full job pages are still opened only for data/tech titles
    JOOBLE_API_URL        default https://eg.jooble.org/api/  (keys are per country; the Egypt key works on the Egypt server)

Then load the file:  python src/run_all.py --skip-scrape --json data/jooble_<date>_<time>.json

The API returns only a short snippet and no skills list. With JOOBLE_DETAILS=true the script also opens each job
link (no Apify, no cost), reads the full description (JSON-LD JobPosting first, then the page text) and appends it
to the snippet, so rules.extract_skills sees much more text. If Jooble starts blocking the page requests, the
script stops opening pages, keeps everything collected so far, and the jobs simply keep their snippet-only skills.
Optional: pip install beautifulsoup4 (better text extraction when a page has no JSON-LD).

Details only (no API calls, so it works after the daily API limit is used up) on a file you already have:
    python src/jooble_fetch.py --details-only data/jooble_<date>_<time>.json
It opens the job links of that file and merges the skills found in the full descriptions into it.
"""
import json
import logging
import re
import sys
import time
from pathlib import Path

import requests

from config import get_env
from rules import BROAD_QUERIES, is_in_scope_title
from external_sources import NA, _text, new_external_path, normalize_records, write_records

log = logging.getLogger("jooble")

DEFAULT_API_URL = "https://eg.jooble.org/api/"

DEFAULT_QUERIES = [
    "data analyst", "data engineer", "data scientist", "power bi", "business intelligence", "sql",
    "machine learning", "python developer", "business analyst", "etl", "software engineer", "devops",
    "data warehouse", "big data", "analytics engineer", "database administrator", "data architect", "ssis",
    "tableau", "bi developer", "reporting analyst", "sql developer", "ai engineer", "nlp",
    "backend developer", "java developer", "cloud engineer", "azure",
]

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}
BLOCK_MARKERS = ("captcha", "just a moment", "access denied", "unusual traffic", "are you a robot",
                 "verify you are human")
MAX_DESC_CHARS = 6000


# ---------------------------------------------------------------- API (list of jobs)
def fetch_jobs(api_key: str, queries: list[str], location: str, max_pages: int, max_requests: int,
               base_url: str = DEFAULT_API_URL, page_size: int | None = None, delay: float = 1.0) -> list[dict]:
    """Collect jobs page by page. Pages are taken round-robin (page 1 of every keyword, then page 2 ...) so the
    request cap never starves the last keywords."""
    locations = [loc.strip() for loc in str(location).split(",") if loc.strip()] or ["Egypt"]
    active = [(q, loc) for q in queries for loc in locations]
    url = f"{base_url.rstrip('/')}/{api_key}"
    items: list[dict] = []
    seen: set[str] = set()
    fetched: dict[tuple, int] = {}
    requests_made = 0

    def post(payload: dict):
        return requests.post(url, json=payload, timeout=30)

    for page in range(1, max_pages + 1):
        still_active = []
        for query, loc in active:
            if requests_made >= max_requests:
                log.warning(f"Reached the request cap ({max_requests}); stopping.")
                return items
            requests_made += 1
            payload = {"keywords": query, "location": loc, "page": page}
            if page_size:
                payload["ResultOnPage"] = page_size
            resp = post(payload)
            if resp.status_code == 400 and page_size:
                log.warning("Jooble rejected ResultOnPage; continuing with the default page size.")
                page_size = None
                payload.pop("ResultOnPage", None)
                requests_made += 1
                resp = post(payload)
            if resp.status_code == 429:
                log.warning("Daily request limit reached (HTTP 429); stopping with what was collected.")
                return items
            if resp.status_code == 403:
                sys.exit("Jooble answered 403: the key is missing or invalid for this server. Keys are per country; "
                         "for an Egypt key JOOBLE_API_URL must be https://eg.jooble.org/api/")
            resp.raise_for_status()
            data = resp.json()
            jobs = data.get("jobs", [])
            total = data.get("totalCount")
            log.info(f"'{query}' [{loc}] page {page}: {len(jobs)} jobs"
                     + (f" (total {total})" if isinstance(total, int) else ""))
            new = []
            for job in jobs:
                key = str(job.get("id") or job.get("link"))
                if key not in seen:
                    seen.add(key)
                    new.append(job)
            items.extend(new)
            fetched[(query, loc)] = fetched.get((query, loc), 0) + len(jobs)
            exhausted = isinstance(total, int) and fetched[(query, loc)] >= total
            if jobs and not exhausted:
                still_active.append((query, loc))
            time.sleep(delay)
        active = still_active
        if not active:
            break
    log.info(f"{requests_made} API requests used, {len(items)} unique jobs collected.")
    return items


# ---------------------------------------------------------------- job pages (full description)
def _ld_json_description(html_text: str) -> str:
    """Description from a schema.org JobPosting block, the most reliable source when the page has one."""
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                         html_text, re.S | re.I):
        try:
            data = json.loads(m.group(1).strip())
        except ValueError:
            continue
        if isinstance(data, dict):
            nodes = data.get("@graph") or [data]
        elif isinstance(data, list):
            nodes = data
        else:
            continue
        for node in nodes:
            if isinstance(node, dict) and "JobPosting" in str(node.get("@type")) and node.get("description"):
                return str(node["description"])
    return ""


def _page_text(html_text: str) -> str:
    ld = _ld_json_description(html_text)
    if ld:
        return _text(ld)
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        BeautifulSoup = None
    if BeautifulSoup:
        soup = BeautifulSoup(html_text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
            tag.decompose()
        node = soup.select_one('[class*="description" i]') or soup.select_one("article") \
            or soup.select_one("main") or soup.body
        return _text(node.get_text(" ")) if node else ""
    cleaned = re.sub(r"(?is)<(script|style|nav|header|footer|aside|form|noscript)\b.*?</\1>", " ", html_text)
    return _text(cleaned)


def fetch_description(session: requests.Session, link: str, timeout: float = 20) -> tuple[str, str, str]:
    """Return (status, text, reason): status is 'ok', 'blocked' or 'error'; reason explains a failure."""
    try:
        resp = session.get(link, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return "error", "", f"{type(exc).__name__}: {str(exc)[:100]}"
    if resp.status_code in (403, 429, 503):
        return "blocked", "", f"HTTP {resp.status_code} from {resp.url}"
    if resp.status_code != 200:
        return "error", "", f"HTTP {resp.status_code} from {resp.url}"
    body = resp.text
    if len(body) < 20000:
        low = body[:3000].lower()
        for marker in BLOCK_MARKERS:
            if marker in low:
                return "blocked", "", f"page looks like a bot check ('{marker}', {len(body)} bytes) at {resp.url}"
    return "ok", _page_text(body)[:MAX_DESC_CHARS], ""


def _detail_loop(entries: list[tuple[str, object]], max_details: int, delay: float, stop_after_blocks: int = 5,
                 progress_cb=None) -> tuple[int, int]:
    """entries = [(link, apply_fn)]; apply_fn(text) is called for every page that was read.
    Returns (enriched, failed) and stops early when Jooble keeps blocking."""
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    enriched = failed = blocked_in_a_row = 0
    for link, apply_fn in entries:
        if enriched + failed >= max_details:
            break
        status, text, reason = fetch_description(session, link)
        if status == "ok" and len(text) > 80:
            apply_fn(text)
            enriched += 1
            blocked_in_a_row = 0
        else:
            failed += 1
            if failed <= 3:
                log.warning(f"details failed [{status}]: {reason or 'description too short'} | {link}")
            blocked_in_a_row = blocked_in_a_row + 1 if status == "blocked" else 0
            if blocked_in_a_row >= stop_after_blocks:
                log.warning(f"Jooble blocked {stop_after_blocks} page requests in a row; stopping the detail step "
                            f"and keeping the current skills for the remaining jobs.")
                break
        done = enriched + failed
        if done % 25 == 0:
            log.info(f"details: {enriched} read, {failed} failed of {min(len(entries), max_details)}")
            if progress_cb:
                progress_cb()
        time.sleep(delay)
    return enriched, failed


def enrich_with_details(items: list[dict], max_details: int, delay: float, stop_after_blocks: int = 5,
                        progress_cb=None) -> tuple[int, int]:
    """Append each job page's full description to item['snippet'] (what normalize_jooble reads skills from)."""
    def make_apply(item: dict):
        def apply(text: str) -> None:
            item["snippet"] = f"{item.get('snippet') or ''} {text}".strip()
        return apply
    # skills only matter for data/tech jobs, so other jobs never cost a page request
    entries = [(it["link"], make_apply(it)) for it in items if it.get("link") and is_in_scope_title(it.get("title"))]
    return _detail_loop(entries, max_details, delay, stop_after_blocks, progress_cb)


def enrich_file(path: Path, max_details: int, delay: float) -> None:
    """Details-only mode: read a saved jooble_*.json, open its job links and merge in the skills found there."""
    from rules import extract_skills
    records = json.loads(path.read_text(encoding="utf-8"))
    before = sum(1 for r in records if r.get("skills") not in (None, "", NA))

    def make_apply(rec: dict):
        def apply(text: str) -> None:
            known = [s.strip() for s in str(rec.get("skills") or "").split(",") if s.strip() and s.strip() != NA]
            found = extract_skills(f"{rec.get('title', '')} {text}")
            merged = list(dict.fromkeys(known + list(found)))
            rec["skills"] = ", ".join(merged) if merged else NA
        return apply

    todo = sorted((r for r in records if r.get("link") and is_in_scope_title(r.get("title"))), key=lambda r: r.get("skills") not in (None, "", NA))
    entries = [(r["link"], make_apply(r)) for r in todo]          # jobs with no skills yet go first
    ok, bad = _detail_loop(entries, max_details, delay, progress_cb=lambda: write_records(records, path))
    write_records(records, path)
    after = sum(1 for r in records if r.get("skills") not in (None, "", NA))
    log.info(f"details: {ok} pages read, {bad} failed | jobs with skills {before} -> {after} of {len(records)}")
    print(f"Next: python src/run_all.py --skip-scrape --json {path}")


# ---------------------------------------------------------------- main
def main() -> None:
    api_key = get_env("JOOBLE_API_KEY")
    if not api_key:
        sys.exit("JOOBLE_API_KEY is missing. Add it to .env (see .env.example).")
    broad = (get_env("JOOBLE_BROAD") or "false").lower() == "true"
    default_queries = list(dict.fromkeys(DEFAULT_QUERIES + BROAD_QUERIES)) if broad else DEFAULT_QUERIES
    queries = [q.strip() for q in (get_env("JOOBLE_QUERIES") or "").split(",") if q.strip()] or default_queries
    details = (get_env("JOOBLE_DETAILS") or "true").lower() == "true"
    items = fetch_jobs(
        api_key,
        queries,
        location=get_env("JOOBLE_LOCATION") or "Egypt",
        max_pages=int(get_env("JOOBLE_MAX_PAGES") or 5),
        max_requests=int(get_env("JOOBLE_MAX_REQUESTS") or 90),
        base_url=get_env("JOOBLE_API_URL") or DEFAULT_API_URL,
        page_size=int(get_env("JOOBLE_PAGE_SIZE") or 50),
        delay=float(get_env("JOOBLE_DELAY") or 1.0),
    )
    records = normalize_records("jooble", items)
    if not records:
        sys.exit("Jooble returned no usable jobs. Check the key, the location and the keywords.")
    out = new_external_path("jooble")
    write_records(records, out)                         # snippet-only version first: nothing is lost if a later step fails
    before = sum(1 for r in records if r["skills"] != NA)
    log.info(f"{len(records)} unique jobs saved to {out} ({before} with skills from the snippet)")

    if details:
        def save() -> None:
            write_records(normalize_records("jooble", items), out)
        try:
            ok, bad = enrich_with_details(items, int(get_env("JOOBLE_DETAIL_MAX") or 1500),
                                          float(get_env("JOOBLE_DETAIL_DELAY") or 1.5), progress_cb=save)
        except KeyboardInterrupt:
            ok, bad = 0, 0
            log.warning("Interrupted; saving what was enriched so far.")
        records = normalize_records("jooble", items)
        write_records(records, out)
        after = sum(1 for r in records if r["skills"] != NA)
        log.info(f"details: {ok} pages read, {bad} failed | jobs with skills {before} -> {after} of {len(records)}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--details-only":
        enrich_file(Path(sys.argv[2]), int(get_env("JOOBLE_DETAIL_MAX") or 1500),
                    float(get_env("JOOBLE_DETAIL_DELAY") or 1.5))
    else:
        main()