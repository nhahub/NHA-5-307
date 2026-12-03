"""Polite page fetching for the HTML scrapers (Forasna, Dubizzle). The fetch layer only returns HTML (or raises
Blocked); parsing and saving live in the scrapers.

Rules this module follows:
  * One fixed, honest User-Agent that says what the script is (override with SCRAPER_USER_AGENT). No rotation of
    identities, proxies or sessions.
  * A plain HTTP request first. A browser (Selenium) is only used when SCRAPER_BROWSER_FALLBACK=true AND a page
    that loaded fine contains no cards, i.e. the content really is built by JavaScript. It is never used to get
    past a block.
  * HTTP 429 / 503 / network errors are retried a limited number of times with exponential backoff and jitter,
    honouring a Retry-After header. If the site is still refusing, or answers 403 or shows a bot check, the reader
    raises Blocked at once and the scraper stops cleanly with what it already saved. Nothing tries to get around it.

Settings (.env or environment):
    SCRAPER_USER_AGENT          default: JobMarketResearch/1.0 (Depi graduation project; polite crawler)
    SCRAPER_TIMEOUT             seconds per request (default 30)
    SCRAPER_MAX_RETRIES         retries after 429/503 (default 3)
    SCRAPER_BACKOFF_BASE        first wait in seconds, doubled each retry (default 5)
    SCRAPER_BACKOFF_CAP         longest single wait; a bigger Retry-After stops the run instead (default 120)
    SCRAPER_BROWSER_FALLBACK    "true" to let Chrome read pages that come back without cards (default false)
"""
import email.utils
import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

import requests

from config import get_env

log = logging.getLogger("page_reader")

DEFAULT_USER_AGENT = "JobMarketResearch/1.0 (Depi graduation project; polite crawler)"
BLOCK_MARKERS = ("captcha", "just a moment", "access denied", "unusual traffic", "are you a robot", "verify you are human")
RETRY_STATUSES = {429, 503}


class Blocked(Exception):
    """The site refuses automated access (or keeps rate limiting): stop reading it."""


@dataclass
class FetchPolicy:
    user_agent: str = DEFAULT_USER_AGENT
    timeout: float = 30
    max_retries: int = 3
    backoff_base: float = 5
    backoff_cap: float = 120
    browser_fallback: bool = False

    @classmethod
    def from_env(cls) -> "FetchPolicy":
        return cls(
            user_agent=get_env("SCRAPER_USER_AGENT") or DEFAULT_USER_AGENT,
            timeout=float(get_env("SCRAPER_TIMEOUT") or 30),
            max_retries=int(get_env("SCRAPER_MAX_RETRIES") or 3),
            backoff_base=float(get_env("SCRAPER_BACKOFF_BASE") or 5),
            backoff_cap=float(get_env("SCRAPER_BACKOFF_CAP") or 120),
            browser_fallback=(get_env("SCRAPER_BROWSER_FALLBACK") or "false").lower() == "true",
        )


def parse_retry_after(value: str | None) -> float | None:
    """Retry-After is either seconds or an HTTP date."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def backoff_seconds(attempt: int, policy: FetchPolicy, retry_after: float | None) -> float:
    """Exponential backoff with jitter; a Retry-After from the server is never shortened."""
    wait = policy.backoff_base * (2 ** attempt) + random.uniform(0, policy.backoff_base)
    if retry_after is not None:
        wait = max(wait, retry_after)
    return wait


def looks_like_bot_check(body: str) -> bool:
    return len(body) < 20000 and any(m in body[:3000].lower() for m in BLOCK_MARKERS)


def fetch_html(session: requests.Session, url: str, policy: FetchPolicy, sleep: Callable[[float], None] = time.sleep) -> str:
    """HTML of `url` ("" for a 404). Retries 429/503/network errors with backoff; raises Blocked when refused."""
    for attempt in range(policy.max_retries + 1):
        try:
            resp = session.get(url, timeout=policy.timeout)
        except requests.RequestException as exc:
            status, retry_after, body = None, None, ""
            log.warning(f"{url}: request failed ({type(exc).__name__}), attempt {attempt + 1}/{policy.max_retries + 1}")
        else:
            status = resp.status_code
            retry_after = parse_retry_after(getattr(resp, "headers", {}).get("Retry-After") if getattr(resp, "headers", None) else None)
            body = resp.text if status == 200 else ""
            log.info(f"{url}: HTTP {status}")
            if status == 200:
                if looks_like_bot_check(body):
                    raise Blocked(f"bot check page from {url}")
                return body
            if status == 404:
                return ""
            if status not in RETRY_STATUSES and status < 500:
                raise Blocked(f"HTTP {status} from {url}")          # 403 and the like: do not retry
        if attempt == policy.max_retries:
            raise Blocked(f"still refused after {policy.max_retries} retries (last status: {status}) at {url}")
        wait = backoff_seconds(attempt, policy, retry_after)
        if wait > policy.backoff_cap:
            raise Blocked(f"the site asked to wait {wait:.0f}s (limit {policy.backoff_cap:.0f}s) at {url}")
        log.warning(f"HTTP {status}: waiting {wait:.1f}s before retry {attempt + 1}/{policy.max_retries}")
        sleep(wait)
    raise Blocked(f"no usable answer from {url}")                     # unreachable, keeps the type checker calm


class PageReader:
    def __init__(self, parse: Callable[[str], list], wait_selector: str, policy: FetchPolicy | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.parse = parse
        self.wait_selector = wait_selector
        self.policy = policy or FetchPolicy.from_env()
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.policy.user_agent,                       # one fixed identity for the whole run
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ar,en;q=0.8",
        })
        self.driver = None

    def read(self, url: str) -> list:
        """Cards of one page ([] when it has none). Raises Blocked when the site refuses."""
        html = fetch_html(self.session, url, self.policy, self.sleep)
        cards = self.parse(html) if html else []
        if cards or not html or not self.policy.browser_fallback:
            return cards
        log.info("The page loaded but has no cards in its HTML; letting Chrome render it (JavaScript page).")
        return self.parse(self._browser(url))

    def _browser(self, url: str) -> str:
        if self.driver is None:
            from Scraping import build_driver
            self.driver = build_driver()
        self.driver.get(url)
        try:
            from selenium.webdriver.support.ui import WebDriverWait
            WebDriverWait(self.driver, 25).until(lambda d: d.find_elements("css selector", self.wait_selector))
        except Exception:
            log.warning(f"Chrome rendered no cards either. Page title: {self.driver.title!r}")
        html = self.driver.page_source
        if looks_like_bot_check(html):
            raise Blocked(f"bot check page in Chrome at {url}")
        return html

    def close(self) -> None:
        if self.driver is not None:
            self.driver.quit()
            self.driver = None
