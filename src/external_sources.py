"""Turn job data from other sites into the same raw record shape the Wuzzuf scraper writes.

Supported sources:
    jooble   response items of the Jooble REST API (see jooble_fetch.py, which calls this for you)
    bayt     a dataset exported from the Apify "Bayt Scraper" actor (JSON or CSV)
    forasna  search cards read by forasna_fetch.py (Arabic site; locations are translated to English)
    dubizzle job ads read by dubizzle_fetch.py (Dubizzle Egypt / OLX classifieds, Arabic)

Usage (converts a downloaded file, then load it with run_all):
    python src/external_sources.py bayt data/dataset_bayt.json
    python src/run_all.py --skip-scrape --json data/bayt_2026-11-27_0930.json

Every record gets:  title, company, location ("City, Egypt"), type, link, posted_date, skills,
scraped_at, source, external_id.  Silver turns source + external_id into a stable job_id, and the
job is classified / dated / deduplicated with exactly the same rules as Wuzzuf jobs.
"""
import argparse
import html
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from config import DATA_DIR
from rules import extract_skills

log = logging.getLogger("external")

NA = "N/A"


# ---------------------------------------------------------------- helpers
def _text(value) -> str:
    """Plain text from a value that may be None / NaN / contain HTML tags."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    s = html.unescape(str(value))
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _first(item: dict, *keys: str):
    for key in keys:
        value = item.get(key)
        if value is not None and not (isinstance(value, float) and pd.isna(value)) and str(value).strip() != "":
            return value
    return None


def iso_date(value) -> str:
    """'YYYY-MM-DD' for ISO-like dates (also Jooble's 7-digit fractions), else N/A."""
    text = _text(value)
    if not text:
        return NA
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
    if match:
        return match.group(1)
    parsed = pd.to_datetime(text, utc=True, errors="coerce")
    return NA if pd.isna(parsed) else parsed.strftime("%Y-%m-%d")


def egypt_location(location, city=None, country=None) -> str:
    """Wuzzuf style 'District, Region, Egypt' so silver's location split works unchanged."""
    parts = [_text(location)] if _text(location) else []
    if not parts and _text(city):
        parts = [_text(city)]
    loc = ", ".join(parts)
    loc = re.sub(r"\s+Governorate\b", "", loc, flags=re.IGNORECASE)
    if not loc:
        return NA
    if "egypt" not in loc.lower():
        loc = f"{loc}, {_text(country) or 'Egypt'}"
    return loc


def employment_type(value) -> str:
    text = _text(value).replace("-", " ").replace("_", " ")
    return text.title() if text else NA


def skills_string(skills, *texts) -> str:
    """Use a real skills list when the source has one, else match known skills in the text."""
    if isinstance(skills, (list, tuple)):
        found = [str(s).strip() for s in skills if str(s).strip()]
    elif isinstance(skills, str) and skills.strip():
        found = [s.strip() for s in re.split(r"[,;|]", skills) if s.strip()]
    else:
        found = []
    if not found:
        found = extract_skills(" ".join(_text(t) for t in texts))
    return ", ".join(found) if found else NA


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- Jooble
def normalize_jooble(job: dict, scraped_at: str | None = None) -> dict | None:
    """One item of the Jooble API `jobs` array -> raw record (None if it has no title or link)."""
    title, link = _text(job.get("title")), _text(job.get("link"))
    if not title or not link:
        return None
    return {
        "title": title,
        "company": _text(job.get("company")) or NA,
        "location": egypt_location(job.get("location")),
        "type": employment_type(job.get("type")),
        "link": link,
        "posted_date": iso_date(job.get("updated")),
        "skills": skills_string(None, job.get("title"), job.get("snippet")),
        "scraped_at": scraped_at or _now_iso(),
        "source": "jooble",
        "external_id": str(job.get("id") or ""),
    }


# ---------------------------------------------------------------- Bayt (Apify actor output)
def normalize_bayt(item: dict, scraped_at: str | None = None) -> dict | None:
    """One row of the Apify Bayt Scraper dataset -> raw record (None if it has no title or url)."""
    title, link = _text(_first(item, "title", "jobTitle")), _text(_first(item, "url", "jobUrl", "link"))
    if not title or not link:
        return None
    return {
        "title": title,
        "company": _text(_first(item, "company", "companyName")) or NA,
        "location": egypt_location(item.get("location"), item.get("city"), item.get("country")),
        "type": employment_type(_first(item, "employmentType", "jobType")),
        "link": link,
        "posted_date": iso_date(_first(item, "postedAt", "datePosted", "postedAtText")),
        "skills": skills_string(
            item.get("skills"), item.get("title"), item.get("summary"), item.get("description")
        ),
        "scraped_at": _text(_first(item, "scrapedAt")) or scraped_at or _now_iso(),
        "source": "bayt",
        "external_id": str(_first(item, "jobId", "id") or ""),
    }


# ---------------------------------------------------------------- Forasna (Arabic site)
AR_GOVERNORATES = {
    "القاهرة": "Cairo", "الجيزة": "Giza", "الاسكندرية": "Alexandria", "الإسكندرية": "Alexandria",
    "القليوبية": "Qalyubia", "الشرقية": "Sharqia", "الدقهلية": "Dakahlia", "الغربية": "Gharbia",
    "المنوفية": "Monufia", "البحيرة": "Beheira", "كفر الشيخ": "Kafr El Sheikh", "دمياط": "Damietta",
    "بورسعيد": "Port Said", "الاسماعيلية": "Ismailia", "الإسماعيلية": "Ismailia", "السويس": "Suez",
    "شمال سيناء": "North Sinai", "جنوب سيناء": "South Sinai", "البحر الاحمر": "Red Sea",
    "البحر الأحمر": "Red Sea", "مطروح": "Matruh", "الفيوم": "Fayoum", "بني سويف": "Beni Suef",
    "المنيا": "Minya", "اسيوط": "Assiut", "أسيوط": "Assiut", "سوهاج": "Sohag", "قنا": "Qena",
    "الاقصر": "Luxor", "الأقصر": "Luxor", "اسوان": "Aswan", "أسوان": "Aswan", "الوادي الجديد": "New Valley",
}
AR_COUNTRIES = {
    "مصر": "Egypt", "الإمارات العربية المتحدة": "United Arab Emirates", "السعودية": "Saudi Arabia",
    "المملكة العربية السعودية": "Saudi Arabia", "قطر": "Qatar", "الكويت": "Kuwait", "عمان": "Oman",
    "سلطنة عمان": "Oman", "البحرين": "Bahrain", "ليبيا": "Libya", "الأردن": "Jordan",
}
AR_DISTRICTS = {          # districts that silver already knows by an English name
    "مدينة العبور": "Obour City", "العاشر من رمضان": "10th of Ramadan City",
    "السادس من اكتوبر": "6th of October City", "6 اكتوبر": "6th of October City",
    "الشيخ زايد": "Sheikh Zayed City", "التجمع الخامس": "New Cairo", "القاهرة الجديدة": "New Cairo",
    "مدينة نصر": "Nasr City", "مصر الجديدة": "Heliopolis", "المعادي": "Maadi", "الهرم": "Haram",
}
AR_JOB_TYPES = {
    "يوم كامل": "Full Time", "دوام كامل": "Full Time", "دوام جزئي": "Part Time", "عمل من المنزل": "Work From Home",
    "عمل حر": "Freelance", "تدريب": "Internship", "عقد": "Contract", "عمل مؤقت": "Temporary",
}


def arabic_location(raw) -> str:
    """'القاهرة الجديدة، القاهرة، مصر' -> 'New Cairo, Cairo, Egypt' (silver then splits district / region / country)."""
    parts = [p.strip() for p in re.split(r"[،,]", _text(raw)) if p.strip()]
    if not parts:
        return NA
    out = []
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if last:   # Forasna ends with the country, Dubizzle with the governorate
            out.append(AR_COUNTRIES.get(part) or AR_GOVERNORATES.get(part) or AR_DISTRICTS.get(part) or part)
        else:
            out.append(AR_GOVERNORATES.get(part) or AR_DISTRICTS.get(part) or part)
    if out[-1] not in AR_COUNTRIES.values() and out[-1] not in AR_COUNTRIES:
        out.append("Egypt")          # no country at the end: Forasna lists Egyptian places without it
    return ", ".join(out)


def normalize_forasna(item: dict, scraped_at: str | None = None) -> dict | None:
    """One card read by forasna_fetch.parse_cards -> raw record (None if it has no title or link)."""
    title, link = _text(item.get("title")), _text(item.get("url"))
    if not title or not link:
        return None
    match = re.search(r"-(\d+)(?:[/?#].*)?$", link)
    job_type = _text(item.get("jobType"))
    return {
        "title": title,
        "company": _text(item.get("company")) or NA,       # Forasna hides some employers
        "location": arabic_location(item.get("location")),
        "type": AR_JOB_TYPES.get(job_type, job_type.title() if job_type else NA),
        "link": link,
        "posted_date": iso_date(item.get("postedAt")),
        "skills": skills_string(None, title),
        "scraped_at": _text(item.get("scrapedAt")) or scraped_at or _now_iso(),
        "source": "forasna",
        "external_id": match.group(1) if match else "",
        "category": _text(item.get("category")),
    }


# ---------------------------------------------------------------- Dubizzle Egypt (classifieds, Arabic)
_AR_UNITS = [("دقيق", "minutes"), ("ساع", "hours"), ("يوم", "days"), ("ايام", "days"), ("أيام", "days"),
             ("اسبوع", "weeks"), ("أسبوع", "weeks"), ("أسابيع", "weeks"), ("اسابيع", "weeks"),
             ("شهر", "months"), ("اشهر", "months"), ("أشهر", "months"), ("شهور", "months"),
             ("سنة", "years"), ("سنو", "years"), ("سنين", "years")]


def ar_relative_date(text, now: datetime) -> str:
    """'منذ 2 أيام' -> 'YYYY-MM-DD' counted back from `now` (when the page was read), else N/A."""
    t = _text(text)
    if not t:
        return NA
    if "أمس" in t or "امس" in t:
        return (now - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    match = re.search(r"(\d+)?\s*([^\d\s]+)\s*$", re.sub(r"^منذ\s*", "", t))
    if not match:
        return NA
    first = re.search(r"(\d+)", t)
    n = int(first.group(1)) if first else 1
    unit_text = match.group(2)
    if not first and unit_text.endswith(("ين", "ان")) and not unit_text.endswith(("سنين", "شهرين")) or unit_text in {"سنتين", "شهرين"}:
        n = 2                                     # dual forms: يومين، ساعتين، أسبوعين، شهرين، سنتين
    for needle, unit in _AR_UNITS:
        if needle in unit_text:
            return (now - pd.Timedelta(**{unit: n} if unit not in {"months", "years"} else
                                       {"days": n * (30 if unit == "months" else 365)})).strftime("%Y-%m-%d")
    return NA


def normalize_dubizzle(item: dict, scraped_at: str | None = None) -> dict | None:
    """One ad read by dubizzle_fetch.parse_cards -> raw record (None if it has no title or link)."""
    title, link = _text(item.get("title")), _text(item.get("url"))
    if not title or not link:
        return None
    seen = _text(item.get("scrapedAt")) or scraped_at or _now_iso()
    now = pd.to_datetime(seen, utc=True, errors="coerce")
    now = datetime.now(timezone.utc) if pd.isna(now) else now.to_pydatetime()
    match = re.search(r"ID(\d+)", link)
    job_type = _text(item.get("jobType"))
    return {
        "title": title,
        "company": _text(item.get("company")) or NA,       # the poster's name: often a person, not a company
        "location": arabic_location(item.get("location")),
        "type": AR_JOB_TYPES.get(job_type, job_type.title() if job_type else NA),
        "link": link,
        "posted_date": ar_relative_date(item.get("postedText"), now),
        "skills": skills_string(None, title),
        "scraped_at": seen,
        "source": "dubizzle",
        "external_id": match.group(1) if match else "",
        "category": _text(item.get("category")),
    }


NORMALIZERS = {"jooble": normalize_jooble, "bayt": normalize_bayt, "forasna": normalize_forasna,
               "dubizzle": normalize_dubizzle}


def normalize_records(source: str, items: list[dict]) -> list[dict]:
    fn = NORMALIZERS[source]
    out = [r for r in (fn(it) for it in items if isinstance(it, dict)) if r]
    # the same posting can be returned by several searches
    unique = {r["link"]: r for r in out}
    return list(unique.values())


def new_external_path(source: str) -> Path:
    return DATA_DIR / f"{source}_{datetime.now():%Y-%m-%d_%H%M}.json"


def read_items(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path).to_dict("records")
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get("jobs", [data])


def write_records(records: list[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(records, ensure_ascii=False, indent=4), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Convert a downloaded job dataset to the pipeline's raw JSON format.")
    ap.add_argument("source", choices=sorted(NORMALIZERS))
    ap.add_argument("input", type=Path, help="JSON or CSV file exported from the source")
    ap.add_argument("--out", type=Path, default=None, help="default: data/<source>_<date>_<time>.json")
    args = ap.parse_args()

    items = read_items(args.input)
    records = normalize_records(args.source, items)
    if not records:
        sys.exit(f"No usable jobs found in {args.input} ({len(items)} rows read). Check the file and the source name.")
    out = args.out or new_external_path(args.source)
    write_records(records, out)
    with_skills = sum(1 for r in records if r["skills"] != NA)
    log.info(f"{len(records)} jobs from {len(items)} rows ({with_skills} with skills) -> {out}")
    print(f"Next: python src/run_all.py --skip-scrape --json {out}")


if __name__ == "__main__":
    main()
