"""Collect Egypt jobs from Forasna (forasna.com, Arabic site) into data/forasna_<date>_<time>.json.

    python src/forasna_fetch.py
Every search result card already holds the title, company, place, job type, category and the exact posting
time, so no detail page is opened (Forasna lists about 2,800 open jobs, 20 per page, all fields).
Then load the file:  python src/run_all.py --skip-scrape --json data/forasna_<date>_<time>.json

Optional (.env or environment):
    FORASNA_MAX_PAGES   pages to read (default 150; 20 jobs per page)
    FORASNA_DELAY_MIN / FORASNA_DELAY_MAX   seconds to wait between pages (default 4 / 8)
Stops by itself when a page brings nothing new. The file is saved after every page, so Ctrl+C keeps what was read.
"""
import logging
import random
import re
import sys
import time

from bs4 import BeautifulSoup

from config import get_env
from external_sources import new_external_path, normalize_records, write_records

log = logging.getLogger("forasna")

SEARCH_URL = "https://forasna.com/job/search"


def parse_cards(html: str) -> list[dict]:
    """Search-result cards of one Forasna page -> items (see external_sources.normalize_forasna)."""
    soup = BeautifulSoup(html, "lxml")
    items = []
    for card in soup.select("div.result-wrp"):
        link = card.select_one("h2.job-title a")
        if not link or not link.get("href"):
            continue
        company = card.select_one("span.company-name a span")
        place = card.select_one("span.location-mobile span.location span")
        posted = card.select_one("time.job-date[datetime]")
        categories = [a.get_text(strip=True) for a in card.select("a.work-field-link")]
        types = [a.get_text(strip=True) for a in card.select('a[onclick*="Job type"]')]
        items.append({
            "title": link.get("title") or link.get_text(strip=True),
            "url": link["href"],
            "company": company.get_text(strip=True) if company else None,
            "location": re.sub(r"\s+", " ", place.get_text(" ", strip=True)) if place else None,
            "jobType": types[0] if types else None,
            "category": " / ".join(categories),
            "postedAt": posted["datetime"] if posted else None,
        })
    return items


def from_saved_pages(paths: list[str]) -> None:
    """Fallback: read list pages you saved yourself in a browser (Ctrl+S > Webpage, HTML only)."""
    from pathlib import Path
    seen: set[str] = set()
    items: list[dict] = []
    for path in paths:
        html = Path(path).read_text(encoding="utf-8", errors="replace")
        cards = parse_cards(html)
        new = [c for c in cards if c["url"] not in seen]
        seen.update(c["url"] for c in cards)
        items.extend(new)
        log.info(f"{path}: {len(cards)} cards, {len(new)} new")
    records = normalize_records("forasna", items)
    if not records:
        sys.exit("No job cards found in the saved pages.")
    out = new_external_path("forasna")
    write_records(records, out)
    log.info(f"{len(records)} jobs saved to {out}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--html":
        return from_saved_pages(sys.argv[2:])
    from page_reader import Blocked, PageReader

    max_pages = int(get_env("FORASNA_MAX_PAGES") or 150)
    delay_min = float(get_env("FORASNA_DELAY_MIN") or 4)
    delay_max = float(get_env("FORASNA_DELAY_MAX") or 8)
    out = new_external_path("forasna")
    reader = PageReader(parse_cards, 'div.result-wrp')
    seen: set[str] = set()
    items: list[dict] = []
    empty_in_a_row = 0
    try:
        for page in range(max_pages):
            cards = reader.read(f"{SEARCH_URL}?start={page * 20}")
            if not cards:
                log.info(f"No jobs on page {page + 1}; finished.")
                break
            new = [c for c in cards if c["url"] not in seen]
            seen.update(c["url"] for c in cards)
            items.extend(new)
            log.info(f"page {page + 1}: {len(cards)} cards, {len(new)} new (total {len(items)})")
            records = normalize_records("forasna", items)
            if records:
                write_records(records, out)
            empty_in_a_row = 0 if new else empty_in_a_row + 1
            if empty_in_a_row >= 2:
                log.info("Two pages in a row without anything new; finished.")
                break
            time.sleep(random.uniform(delay_min, delay_max))
    except Blocked as exc:
        log.warning(f"The site blocked the request ({exc}). Stopping with what was read so far.")
    except KeyboardInterrupt:
        log.warning("Interrupted; keeping what was read so far.")
    finally:
        reader.close()

    records = normalize_records("forasna", items)
    if not records:
        sys.exit("Forasna returned no ads (blocked or the page layout changed).")
    write_records(records, out)
    log.info(f"{len(records)} ads saved to {out}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


if __name__ == "__main__":
    main()
