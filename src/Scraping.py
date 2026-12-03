"""Scrape Wuzzuf job postings (Selenium + BeautifulSoup) into a NEW file data/wuzzuf_scrape_<date>_<time>.json
(older files in data/ are never overwritten; set WUZZUF_OUTPUT to choose another path).

Search terms can be overridden without editing the file:
    WUZZUF_QUERIES="data engineer,power bi" python src/Scraping.py
    WUZZUF_MAX_PAGES=3 python src/Scraping.py

Whole market (all fields, not only data/tech), to build a much bigger dataset:
    WUZZUF_MODE=all python src/Scraping.py
In that mode ~90 broad queries are used, every job is kept, and the slow detail page (skills) is opened only for
data/tech titles; other jobs take their posting date from the search card. Expect a few hours; the file is
checkpointed after every page, so you can stop with Ctrl+C at any time and keep what was scraped.
"""
import re
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager

from config import new_scrape_path
from rules import BROAD_QUERIES, is_in_scope_title

log = logging.getLogger("scraper")

# Search terms aimed at data / BI / AI roles
DEFAULT_QUERIES = [
    "data engineer", "data analyst", "data scientist", "data analytics", "business analyst",
    "business intelligence", "bi developer", "power bi", "tableau", "data visualization", "reporting analyst",
    "sql", "etl", "data warehouse", "database", "dba", "data architect", "big data", "analytics engineer",
    "spark", "airflow", "databricks", "azure data", "data governance", "data quality",
    "machine learning", "deep learning", "nlp", "computer vision", "mlops", "AI engineer", "python",
]
MODE_ALL = os.getenv("WUZZUF_MODE", "tech").strip().lower() == "all"
# whole-market mode: the broad (all fields) queries first; the data/tech ones are already well covered by earlier runs
_DEFAULTS = list(dict.fromkeys(BROAD_QUERIES + DEFAULT_QUERIES)) if MODE_ALL else DEFAULT_QUERIES
SEARCH_QUERIES = [q.strip() for q in os.getenv("WUZZUF_QUERIES", "").split(",") if q.strip()] or _DEFAULTS
MAX_PAGES_PER_QUERY = int(os.getenv("WUZZUF_MAX_PAGES", "30" if MODE_ALL else "10"))  # safety cap per query
# Wuzzuf search is loose ("python" also returns sales jobs). By default only titles that the silver rules
# consider data/tech get a detail-page visit, which saves most of the run time. WUZZUF_KEEP_ALL=true keeps everything.
KEEP_ALL = MODE_ALL or os.getenv("WUZZUF_KEEP_ALL", "false").lower() == "true"
# stop paging a query after this many pages in a row without a single in-scope title (results get less relevant)
STOP_AFTER_EMPTY_PAGES = int(os.getenv("WUZZUF_STOP_AFTER_EMPTY_PAGES", "3"))
DETAIL_ATTEMPTS = 2  # tries per job detail page before giving up and storing N/A
PAGE_LOAD_TIMEOUT = int(os.getenv("WUZZUF_PAGE_TIMEOUT", "60"))   # seconds before a page load is abandoned

OUTPUT_JSON = Path(os.getenv("WUZZUF_OUTPUT") or new_scrape_path())  # never reuse an old file name


def build_driver() -> webdriver.Chrome:
    options = Options()
    if os.name != "nt": 
        options.add_argument("--headless=new")
        options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    sys_driver = "/usr/bin/chromedriver"
    if os.path.exists(sys_driver):
        service = Service(sys_driver)
    else:
        service = Service(ChromeDriverManager().install())

    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(PAGE_LOAD_TIMEOUT)
    return driver


def restart_driver(old):
    """Chrome sometimes hangs for hours-long runs (chromedriver read timeouts): start a fresh one and go on."""
    log.warning("Restarting Chrome after a timeout.")
    try:
        old.quit()
    except Exception:
        pass
    time.sleep(5)
    return build_driver()


def save_json(jobs: list) -> None:
    """Write atomically (temp file then rename) so a crash never leaves a half-written JSON."""
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_JSON.with_name(OUTPUT_JSON.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as json_file:
        json.dump(jobs, json_file, ensure_ascii=False, indent=4)
    os.replace(tmp, OUTPUT_JSON)


POSTED_RX = re.compile(r"(just now|today|yesterday|(?:\d+|an?|one)\s+(?:minute|hour|day|week|month|year)s?\s+ago)", re.I)


def card_posted_date(card_text: str) -> str:
    """'3 days ago' style text from a search result card (so no detail page is needed for the date), else N/A."""
    match = POSTED_RX.search(card_text or "")
    return match.group(1) if match else "N/A"


def parse_job_cards(soup: BeautifulSoup) -> list[dict]:
    jobs = []
    for job in soup.find_all("div", class_="css-pkv5jc"):
        title_tag = job.find("h2", class_="css-s5fwzh")
        link_tag = title_tag.find("a") if title_tag else None
        company_tag = job.find("a", class_="css-ipsyv7")
        location_tag = job.find("span", class_="css-16x61xq")
        type_tag = job.find("span", class_="css-uc9rga")
        card_text = job.get_text(" ", strip=True)
        jobs.append({
            "title": title_tag.text.strip() if title_tag else "N/A",
            "company": company_tag.text.strip() if company_tag else "N/A",
            "location": location_tag.text.strip() if location_tag else "N/A",
            "type": type_tag.text.strip() if type_tag else "N/A",
            "link": "https://wuzzuf.net" + link_tag["href"] if link_tag else "N/A",
            "posted_date": card_posted_date(card_text),
        })
    return jobs


def scrape_job_details(driver, item: dict) -> bool:
    """Fill posted_date / skills / scraped_at on `item`; retries once, then stores N/A. False = the page never loaded."""
    for attempt in range(1, DETAIL_ATTEMPTS + 1):
        try:
            driver.get(item["link"])
            time.sleep(random.uniform(3, 5))
            detail_soup = BeautifulSoup(driver.page_source, "lxml")

            date_tag = detail_soup.find("span", class_="css-154erwh")
            skills = [s.text.strip() for s in detail_soup.find_all("a", class_="css-g65o95")]
            item["posted_date"] = date_tag.text.strip() if date_tag else (item.get("posted_date") or "N/A")
            item["skills"] = ", ".join(skills) if skills else "N/A"
            # when we actually saw the page -> needed to turn "13 days ago" into a real date
            item["scraped_at"] = datetime.now(timezone.utc).isoformat()
            log.info("got date and skills")
            return True
        except Exception as e:
            log.warning(f"detail page failed (attempt {attempt}/{DETAIL_ATTEMPTS}): {e}")
            time.sleep(random.uniform(3, 5))
    item["posted_date"] = item.get("posted_date") or "N/A"   # keep the date read from the search card, if any
    item["skills"] = "N/A"
    item["scraped_at"] = datetime.now(timezone.utc).isoformat()
    return False


def main() -> None:
    driver = build_driver()
    all_jobs: list[dict] = []
    seen_links: set[str] = set()  # overlapping queries return the same job; scrape each link once per run
    try:
        for query in SEARCH_QUERIES:
            formatted_query = query.replace(" ", "%20")
            page = 0
            empty_pages = 0
            while True:
                if page >= MAX_PAGES_PER_QUERY:
                    log.info(f"Reached page cap ({MAX_PAGES_PER_QUERY}) for {query}")
                    break
                url = f"https://wuzzuf.net/search/jobs?q={formatted_query}&start={page}&a=hpb"
                cards = None
                for attempt in range(1, 4):
                    try:
                        driver.get(url)
                        log.info(f"Loading page {page} for '{query}'")
                        time.sleep(random.uniform(13, 20))
                        driver.execute_script("window.scrollTo(0, 400);")
                        time.sleep(2)
                        cards = parse_job_cards(BeautifulSoup(driver.page_source, "lxml"))
                        break
                    except Exception as exc:               # hung Chrome / chromedriver timeout
                        log.warning(f"page {page} of '{query}' failed (attempt {attempt}/3): {type(exc).__name__}")
                        driver = restart_driver(driver)
                if cards is None:
                    log.warning(f"Giving up on '{query}' at page {page}; moving to the next query.")
                    break
                log.info(f"found {len(cards)} jobs")
                if not cards:
                    log.info(f"Finished all pages for '{query}'")
                    break

                in_scope_on_page = 0
                new_on_page = 0
                for item in cards:
                    if item["link"] == "N/A" or item["link"] in seen_links:
                        continue
                    seen_links.add(item["link"])
                    new_on_page += 1
                    is_tech = is_in_scope_title(item["title"])
                    if not KEEP_ALL and not is_tech:
                        continue
                    in_scope_on_page += 1
                    if is_tech:
                        if not scrape_job_details(driver, item):   # skills + exact date: only for data/tech jobs
                            driver = restart_driver(driver)
                    else:
                        item["skills"] = "N/A"
                        item["scraped_at"] = datetime.now(timezone.utc).isoformat()
                    all_jobs.append(item)
                log.info(f"kept {in_scope_on_page} new jobs from this page, {new_on_page} not seen before in this run "
                         f"(total {len(all_jobs)})")
                if KEEP_ALL:
                    # whole-market mode: stop a query when its pages only repeat jobs already collected
                    empty_pages = 0 if new_on_page else empty_pages + 1
                    limit = 2
                else:
                    empty_pages = 0 if in_scope_on_page else empty_pages + 1
                    limit = STOP_AFTER_EMPTY_PAGES
                if empty_pages >= limit:
                    log.info(f"{empty_pages} pages in a row without anything new, moving on from '{query}'")
                    break

                save_json(all_jobs)  # checkpoint after every page: a crash keeps everything scraped so far
                page += 1
            log.info("Pause between queries to avoid getting banned")
            time.sleep(random.uniform(13, 20))
        log.info("Saved successfully")
    finally:
        if all_jobs:
            save_json(all_jobs)  # also runs on Ctrl+C / errors
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
