"""Collect Egypt jobs from Dubizzle Egypt (dubizzle.com.eg/jobs, a classifieds site) into data/dubizzle_<date>_<time>.json.

    python src/dubizzle_fetch.py            (or, from pages you saved yourself: python src/dubizzle_fetch.py --html p1.html p2.html ...)
The list pages already hold the title, poster, job type, category, place and age of every ad, so no ad page is opened.
Then load the file:  python src/run_all.py --skip-scrape --json data/dubizzle_<date>_<time>.json

Be aware: this is a classifieds site. The "company" is the poster's account name (often a person), many ads are
work-from-home offers, and there is no skills list. Use it for volume and market size, not for company rankings.

Optional (.env or environment):
    DUBIZZLE_MAX_PAGES   pages to read (default 40; about 45 ads per page)
    DUBIZZLE_DELAY_MIN / DUBIZZLE_DELAY_MAX   seconds between pages (default 4 / 8)
Stops by itself when a page brings nothing new; saved after every page, so Ctrl+C keeps what was read.
"""
import logging
import random
import re
import sys
import time
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from config import get_env
from external_sources import new_external_path, normalize_records, write_records

log = logging.getLogger("dubizzle")

LIST_URL = "https://www.dubizzle.com.eg/jobs/"
JOB_TYPE_WORDS = ("دوام كامل", "دوام جزئي", "عمل حر", "تدريب", "عقد", "عمل مؤقت", "عمل من المنزل")


def parse_cards(html: str, scraped_at: str | None = None) -> list[dict]:
    """Ads of one list page -> items (see external_sources.normalize_dubizzle). The site's CSS class names are
    generated hashes, so cards are found by their stable attributes (aria-label) and the order of their texts."""
    scraped_at = scraped_at or datetime.now(timezone.utc).isoformat()
    soup = BeautifulSoup(html, "lxml")
    items = []
    for card in soup.select('li[aria-label="Listing"]'):
        link, title = card.select_one("a[href]"), card.select_one("h2")
        if not link or not title:
            continue
        texts = [t.strip() for t in card.stripped_strings]
        place = card.select_one('[aria-label="Location"]')
        posted = card.select_one('[aria-label="Creation date"]')
        place_text = place.get_text(" ", strip=True) if place else None
        job_type = next((t for t in texts if t in JOB_TYPE_WORDS), None)
        poster = texts[texts.index("بواسطة") + 1] if "بواسطة" in texts and texts.index("بواسطة") + 1 < len(texts) else None
        category = None
        if job_type in texts and place_text in texts:
            between = texts[texts.index(job_type) + 1:texts.index(place_text)]
            category = " / ".join(between) or None
        items.append({
            "title": title.get_text(" ", strip=True),
            "url": link["href"],
            "company": poster,
            "location": place_text,
            "jobType": job_type,
            "category": category,
            "postedText": posted.get_text(" ", strip=True) if posted else None,
            "scrapedAt": scraped_at,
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
    records = normalize_records("dubizzle", items)
    if not records:
        sys.exit("No job cards found in the saved pages.")
    out = new_external_path("dubizzle")
    write_records(records, out)
    log.info(f"{len(records)} jobs saved to {out}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--html":
        return from_saved_pages(sys.argv[2:])
    from page_reader import Blocked, PageReader

    max_pages = int(get_env("DUBIZZLE_MAX_PAGES") or 40)
    delay_min = float(get_env("DUBIZZLE_DELAY_MIN") or 4)
    delay_max = float(get_env("DUBIZZLE_DELAY_MAX") or 8)
    out = new_external_path("dubizzle")
    reader = PageReader(parse_cards, 'li[aria-label="Listing"]')
    seen: set[str] = set()
    items: list[dict] = []
    empty_in_a_row = 0
    try:
        for page in range(1, max_pages + 1):
            cards = reader.read(LIST_URL if page == 1 else f"{LIST_URL}?page={page}")
            if not cards:
                log.info(f"No ads on page {page}; finished.")
                break
            new = [c for c in cards if c["url"] not in seen]
            seen.update(c["url"] for c in cards)
            items.extend(new)
            log.info(f"page {page}: {len(cards)} ads, {len(new)} new (total {len(items)})")
            records = normalize_records("dubizzle", items)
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

    records = normalize_records("dubizzle", items)
    if not records:
        sys.exit("Dubizzle returned no ads (blocked or the page layout changed).")
    write_records(records, out)
    log.info(f"{len(records)} ads saved to {out}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


if __name__ == "__main__":
    main()
