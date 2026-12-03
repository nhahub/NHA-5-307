"""Small regression tests for the silver/gold rules.  Run:  pip install pytest && pytest -q
No MinIO or SQL Server needed (dummy credentials are set below only so the modules can be imported)."""
import os

os.environ.setdefault("MINIO_ROOT_USER", "test")
os.environ.setdefault("MINIO_ROOT_PASSWORD", "test")

import pandas as pd
import pytest

import gold
import silver

SCRAPED = pd.Timestamp("2026-11-10", tz="UTC")


def _jobs(titles, company="Acme"):
    return silver.clean_text_columns(pd.DataFrame({"title": titles, "company": company}))


# ---------------------------------------------------------------- dates
def test_relative_days():
    assert silver.parse_posted_date("posted 13 days ago", SCRAPED) == pd.Timestamp("2026-10-28", tz="UTC")


def test_month_dates_are_flagged_approximate():
    assert silver.posted_precision("posted 2 months ago") == "month"
    assert silver.posted_precision("posted 1 month ago") == "month"
    assert silver.posted_precision("posted 5 days ago") == "day"
    assert silver.posted_precision("posted 3 hours ago") == "day"
    assert pd.isna(silver.posted_precision("N/A"))


# ---------------------------------------------------------------- field / scope
@pytest.mark.parametrize("title", [
    "Senior Python Developer", "Mobile Application Developer", "WordPress Developer",
    "Odoo Developer", "Senior Integration Developer", "Data Warehouse Engineer",
    "Middle Data Engineer", "Power BI Analyst",
    "Business Analyst", "Analytics Engineer", "Software Tester", "QA Engineer", "Big Data Engineer",
])
def test_tech_titles_are_in_scope(title):
    assert bool(_jobs([title])["in_scope"].iloc[0]), title


@pytest.mark.parametrize("title", [
    "Warehouse Manager", "Warehouse Keeper", "Assistant Warehouse Manager (Finished Goods)",
    "Business Developer", "Real Estate Developer", "Data Entry Clerk",
    "Senior Medical Sales Representative (Genetic Testing)", "AI Creative Designer & Video Editor",
    "Testing Commissioning Engineer", "FP&A Lead",
    "Data Entry Specialist (AI-Assisted)", "Senior Sales Account Manager (ELV / Security Systems)",
])
def test_non_tech_titles_are_out_of_scope(title):
    assert not bool(_jobs([title])["in_scope"].iloc[0]), title


# ---------------------------------------------------------------- skills
def test_category_tags_are_not_skills():
    skills = silver.parse_skills_list("Full Time, Computer Science, Information Technology (IT), Engineering, SQL, Python")
    assert skills == ["SQL", "Python"]


# ---------------------------------------------------------------- confidential employers
def test_confidential_flag_silver_and_gold():
    jobs = _jobs(["A", "B", "C"], company=["Confidential -", "confidential Company -", "Acme -"])
    assert jobs["is_confidential"].tolist() == [True, True, False]
    dim = gold.build_dimensions(
        jobs.assign(posted_at=pd.Timestamp("2026-11-01", tz="UTC"), country="Egypt", region="Cairo", district="Maadi"),
        pd.DataFrame(columns=["job_id", "skill"]),
    )["dim_company"]
    assert dim.set_index("company_name")["is_confidential"].to_dict() == {
        "Acme": False, "Confidential": True, "confidential Company": True,
    }


# ---------------------------------------------------------------- seniority
@pytest.mark.parametrize("title,expected", [
    ("Project Manager", "Unspecified"),
    ("Product Manager", "Unspecified"),
    ("Senior Project Manager", "Senior"),
    ("Data Director", "Manager"),
    ("Engineering Manager", "Manager"),
    ("Junior Data Analyst", "Junior"),
])
def test_seniority_rules(title, expected):
    assert _jobs([title])["seniority"].iloc[0] == expected


# ---------------------------------------------------------------- gold keys
def _gold_input(companies, districts):
    n = len(companies)
    jobs = pd.DataFrame({
        "job_id": [f"j{i}" for i in range(n)],
        "title": ["Data Engineer"] * n,
        "company": companies,
        "country": "Egypt", "region": "Cairo", "district": districts,
        "posted_at": pd.Timestamp("2026-11-01", tz="UTC"),
        "scraped_at": pd.Timestamp("2026-11-10 08:30:15", tz="UTC"),
    })
    return jobs, pd.DataFrame({"job_id": jobs["job_id"], "skill": "SQL"})


def test_case_variants_share_one_dimension_row():
    jobs, skills = _gold_input(["Acme", "ACME", "acme "], ["Maadi", "MAADI", "maadi"])
    dims = gold.build_dimensions(jobs, skills)
    assert dims["dim_company"]["company_key"].is_unique and len(dims["dim_company"]) == 1
    assert dims["dim_location"]["location_key"].is_unique and len(dims["dim_location"]) == 1
    facts = gold.build_facts(jobs, skills, dims)["fact_jobs"]
    assert facts["company_key"].nunique() == 1
    assert set(facts["company_key"]) <= set(dims["dim_company"]["company_key"])
    assert set(facts["location_key"]) <= set(dims["dim_location"]["location_key"])


def test_fact_jobs_has_last_seen_at():
    jobs, skills = _gold_input(["Acme"], ["Maadi"])
    dims = gold.build_dimensions(jobs, skills)
    fact = gold.build_facts(jobs, skills, dims)["fact_jobs"]
    assert fact["last_seen_at"].iloc[0] == pd.Timestamp("2026-11-10 08:30:15")


# ---------------------------------------------------------------- classify_field (shared by scraper and silver)
def test_classify_field_matches_silver():
    import rules
    titles = ["Data Analyst", "FP&A Lead", "Sales Manager", "Medical Data Analyst", "Graphic Designer"]
    assert _jobs(titles)["field"].tolist() == [rules.classify_field(t) for t in titles]
    assert rules.classify_field("FP&A Lead") == "Finance & Accounting"
    assert rules.is_in_scope_title("Medical Data Analyst")  # data keyword beats the healthcare override
    assert not rules.is_in_scope_title("Graphic Designer")


# ---------------------------------------------------------------- scrape output path
def test_new_scrape_path_never_reuses_old_file_name(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    p = config.new_scrape_path()
    assert p.parent == tmp_path
    assert p.name.startswith("wuzzuf_scrape_") and p.suffix == ".json"
    assert p.name != "wuzzuf_jobs.json"


def test_latest_scrape_path_picks_newest(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert config.latest_scrape_path() is None
    (tmp_path / "wuzzuf_jobs.json").write_text("[]")           # old file must be ignored
    (tmp_path / "wuzzuf_scrape_2026-11-26_2100.json").write_text("[]")
    (tmp_path / "wuzzuf_scrape_2026-12-03_0900.json").write_text("[]")
    assert config.latest_scrape_path().name == "wuzzuf_scrape_2026-12-03_0900.json"


# ---------------------------------------------------------------- mixed scraped_at formats
def test_old_and_new_scraped_at_formats_both_survive():
    """Old files get 'T00:00:00+00:00', new scrapes have microseconds; neither may turn into NaT."""
    recs = [
        {"title": "Data Analyst", "company": "A", "location": "Cairo, Egypt", "type": "Full Time",
         "link": "https://wuzzuf.net/jobs/p/aaa111-Data-Analyst-Cairo-Egypt",
         "posted_date": "2 days ago", "skills": "SQL", "scraped_at": "2026-11-21T00:00:00+00:00"},
        {"title": "Data Engineer", "company": "B", "location": "Cairo, Egypt", "type": "Full Time",
         "link": "https://wuzzuf.net/jobs/p/bbb222-Data-Engineer-Cairo-Egypt",
         "posted_date": "3 days ago", "skills": "Python", "scraped_at": "2026-11-26T19:26:33.123456+00:00"},
    ]
    jobs, _ = silver.build_silver_tables(recs)
    assert jobs["posted_at"].notna().all()
    assert jobs["scraped_at"].notna().all()


def test_new_scrape_beats_old_snapshot_of_same_job():
    link = "https://wuzzuf.net/jobs/p/ccc333-Data-Analyst-Cairo-Egypt"
    base = {"title": "Data Analyst", "company": "A", "location": "Cairo, Egypt", "type": "Full Time",
            "link": link, "skills": "SQL"}
    recs = [
        dict(base, posted_date="2 months ago", scraped_at="2026-11-08T00:00:00+00:00"),
        dict(base, posted_date="5 days ago", scraped_at="2026-11-26T19:26:33.123456+00:00"),
    ]
    jobs, _ = silver.build_silver_tables(recs)
    assert len(jobs) == 1
    assert jobs.loc[0, "posted_date"] == "5 days ago"      # the newest snapshot must win


# ---------------------------------------------------------------- other job sites
import external_sources as ext
from rules import extract_skills


def test_extract_skills_matches_only_whole_technical_words():
    found = extract_skills("Data analyst: SQL, Power BI, python (pandas). Reactive systems, javascript. Git")
    assert {"SQL", "Power BI", "Python", "Pandas", "JavaScript", "Git"} <= set(found)
    assert "React" not in found and "Java" not in found      # "Reactive" / "javascript" are not those skills
    assert extract_skills("") == [] and extract_skills(None) == []


def test_iso_date_handles_jooble_fractions_and_garbage():
    assert ext.iso_date("2026-11-20T10:11:12.4500000") == "2026-11-20"
    assert ext.iso_date("2026-11-20") == "2026-11-20"
    assert ext.iso_date(None) == "N/A" and ext.iso_date("n/a") == "N/A"


def test_normalize_jooble_job():
    rec = ext.normalize_jooble({
        "id": 987654321, "title": "Senior <b>Data</b> Analyst", "location": "Nasr City, Cairo Governorate",
        "snippet": "Strong SQL and <b>Power BI</b> skills", "company": "Acme", "type": "Full-time",
        "link": "https://jooble.org/desc/987654321", "updated": "2026-11-20T10:11:12.4500000",
    })
    assert rec["title"] == "Senior Data Analyst"
    assert rec["location"] == "Nasr City, Cairo, Egypt"
    assert rec["type"] == "Full Time" and rec["posted_date"] == "2026-11-20"
    assert rec["skills"] == "SQL, Power BI"
    assert rec["source"] == "jooble" and rec["external_id"] == "987654321"
    assert ext.normalize_jooble({"title": "", "link": "x"}) is None


def test_normalize_bayt_item_with_and_without_detail_skills():
    base = {"jobId": 5551, "title": "BI Developer", "company": "Foo", "city": "Giza", "country": "Egypt",
            "url": "https://www.bayt.com/en/egypt/jobs/bi-developer-5551/", "postedAt": "2026-11-18T08:00:00Z",
            "summary": "Build dashboards in Tableau", "scrapedAt": "2026-11-26T10:00:00.123456+00:00"}
    no_detail = ext.normalize_bayt(base)
    assert no_detail["location"] == "Giza, Egypt" and no_detail["skills"] == "Tableau"
    detailed = ext.normalize_bayt({**base, "skills": ["DAX", "SQL"]})
    assert detailed["skills"] == "DAX, SQL" and detailed["source"] == "bayt" and detailed["external_id"] == "5551"


def _wuzzuf(title, company, jid="aaa111", scraped="2026-11-21T00:00:00+00:00"):
    return {"title": title, "company": company, "location": "Maadi, Cairo, Egypt", "type": "Full Time",
            "link": f"https://wuzzuf.net/jobs/p/{jid}-x-Cairo-Egypt", "posted_date": "2 days ago",
            "skills": "SQL", "scraped_at": scraped}


def test_multi_source_records_get_ids_dates_and_source():
    recs = [
        _wuzzuf("Data Analyst", "Acme"),
        ext.normalize_jooble({"id": 1, "title": "Data Engineer", "company": "Beta", "location": "Cairo",
                              "link": "https://jooble.org/desc/1", "updated": "2026-11-20T10:00:00.0000000"}),
        ext.normalize_bayt({"jobId": 2, "title": "BI Developer", "company": "Gamma", "city": "Cairo",
                            "url": "https://www.bayt.com/en/egypt/jobs/bi-2/", "postedAt": "2026-11-19"}),
    ]
    jobs, _ = silver.build_silver_tables(recs)
    assert set(jobs["source"]) == {"wuzzuf", "jooble", "bayt"}
    assert set(jobs["job_id"]) == {"aaa111", "jooble-1", "bayt-2"}
    assert jobs["posted_at"].notna().all() and jobs["scraped_at"].notna().all()
    assert (jobs["country"] == "Egypt").all()


def test_old_records_without_source_default_to_wuzzuf():
    jobs, _ = silver.build_silver_tables([_wuzzuf("Data Analyst", "Acme")])
    assert jobs["source"].tolist() == ["wuzzuf"]


def test_cross_source_duplicate_keeps_the_wuzzuf_posting():
    recs = [
        ext.normalize_jooble({"id": 9, "title": "Data Analyst", "company": "ACME", "location": "Cairo",
                              "link": "https://jooble.org/desc/9", "updated": "2026-11-20"}),
        _wuzzuf("Data  Analyst", "Acme"),
    ]
    jobs, _ = silver.build_silver_tables(recs)
    assert jobs["source"].tolist() == ["wuzzuf"]


def test_same_source_same_title_is_not_merged_and_hidden_employers_never_match():
    recs = [
        _wuzzuf("Data Analyst", "Acme", jid="aaa111"),
        _wuzzuf("Data Analyst", "Acme", jid="bbb222"),                  # two real postings at one company
        ext.normalize_jooble({"id": 3, "title": "Data Analyst", "company": "Confidential", "location": "Cairo",
                              "link": "https://jooble.org/desc/3", "updated": "2026-11-20"}),
        _wuzzuf("Data Analyst", "Confidential", jid="ccc333"),
    ]
    jobs, _ = silver.build_silver_tables(recs)
    assert len(jobs) == 4


def test_gold_fact_jobs_carries_source():
    recs = [_wuzzuf("Data Analyst", "Acme"),
            ext.normalize_jooble({"id": 4, "title": "Data Engineer", "company": "Beta", "location": "Cairo",
                                  "link": "https://jooble.org/desc/4", "updated": "2026-11-20", "snippet": "SQL"})]
    jobs, skills = silver.build_silver_tables(recs)
    dims = gold.build_dimensions(jobs, skills)
    facts = gold.build_facts(jobs, skills, dims)
    assert dict(zip(facts["fact_jobs"]["job_id"], facts["fact_jobs"]["source"])) == {"aaa111": "wuzzuf", "jooble-4": "jooble"}


def test_gold_keeps_all_jobs_by_default_and_flags_tech(monkeypatch):
    monkeypatch.delenv("GOLD_INCLUDE_ALL", raising=False)
    jobs, skills = silver.build_silver_tables([_wuzzuf("Data Analyst", "Acme", jid="aaa111"),
                                               _wuzzuf("Sales Representative", "Beta", jid="bbb222")])
    kept, _ = gold.apply_scope(jobs, skills)
    assert len(kept) == 2
    dims = gold.build_dimensions(kept, skills)
    facts = gold.build_facts(kept, skills, dims)
    assert dict(zip(facts["fact_jobs"]["job_id"], facts["fact_jobs"]["is_tech"])) == {"aaa111": True, "bbb222": False}


def test_gold_can_still_keep_tech_only(monkeypatch):
    monkeypatch.setenv("GOLD_INCLUDE_ALL", "false")
    jobs, skills = silver.build_silver_tables([_wuzzuf("Data Analyst", "Acme", jid="aaa111"),
                                               _wuzzuf("Sales Representative", "Beta", jid="bbb222")])
    kept, _ = gold.apply_scope(jobs, skills)
    assert list(kept["job_id"]) == ["aaa111"]


def test_card_posted_date_reads_relative_dates_from_card_text():
    import Scraping
    assert Scraping.card_posted_date("Accountant Cairo 3 days ago Full Time") == "3 days ago"
    assert Scraping.card_posted_date("Sales  an hour ago") == "an hour ago"
    assert Scraping.card_posted_date("Driver yesterday") == "yesterday"
    assert Scraping.card_posted_date("No date here") == "N/A"


def test_broad_queries_are_unique_and_wide():
    from rules import BROAD_QUERIES
    assert len(BROAD_QUERIES) == len(set(BROAD_QUERIES)) >= 80


# --------------- Forasna (Arabic site)
FORASNA_CARD = """
<div class="result-wrp"><div class="item-details">
 <div class="job-title-container"><h2 class="job-title"><a title="محلل بيانات" href="https://forasna.com/job/p/%D9%85%D8%AD%D9%84%D9%84-%D8%AF%D8%A7%D8%AA%D8%A7-449100"><span>محلل بيانات</span></a></h2></div>
 <div class="company-meta"><span class="company-name"><a href="https://forasna.com/company/x-1"><span>شركة النور</span></a></span>
  <span class="location-mobile"><span class="location"><span> التجمع الخامس، القاهرة، مصر </span></span></span></div>
 <div class="job-details"><a onclick="gtagFN('SearchPage', 'Search Result Job Card Job type - Clicked', 1);">يوم كامل</a>
  <a class="work-field-link">حاسبات وشبكات</a><a class="work-field-link">تحليل بيانات</a>
  <time class="time1 job-date" datetime="2026-11-28 12:18:51">منذ ساعة</time></div>
</div></div>
<div class="result-wrp"><div class="item-details"><h2 class="job-title"><a title="سائق" href="https://forasna.com/job/p/x-449101"><span>سائق</span></a></h2>
 <span class="location-mobile"><span class="location"><span>أخرى، أبوظبي، الإمارات العربية المتحدة</span></span></span>
 <time class="job-date" datetime="2026-11-27 08:00:00">أمس</time></div></div>
"""


def test_forasna_cards_are_parsed_translated_and_classified():
    import forasna_fetch
    items = forasna_fetch.parse_cards(FORASNA_CARD)
    assert [i["title"] for i in items] == ["محلل بيانات", "سائق"]
    recs = ext.normalize_records("forasna", items)
    first, second = recs
    assert first["location"] == "New Cairo, Cairo, Egypt"
    assert first["type"] == "Full Time" and first["posted_date"] == "2026-11-28"
    assert first["external_id"] == "449100" and first["source"] == "forasna"
    assert second["company"] == "N/A" and second["location"].endswith("United Arab Emirates")
    jobs, _ = silver.build_silver_tables(recs)
    by_id = jobs.set_index("job_id")
    assert by_id.loc["forasna-449100", "field"] == "Data & Analytics" and bool(by_id.loc["forasna-449100", "in_scope"])
    assert by_id.loc["forasna-449100", "region"] == "Cairo" and by_id.loc["forasna-449100", "country"] == "Egypt"
    assert by_id.loc["forasna-449101", "field"] == "Supply Chain & Operations"
    assert not bool(by_id.loc["forasna-449101", "in_scope"])


@pytest.mark.parametrize("title,category,field", [
    ("مبرمج بايثون", "", "Software & Web/Mobile"),
    ("مهندس بيانات", "", "Data Engineering"),
    ("مطور عقاري", "", "Other"),
    ("فني صيانة", "", "Engineering"),
    ("موظف", "حاسبات وشبكات / دعم فني", "IT & Infrastructure"),
    ("محاسب عام", "اعمال ادارية", "Finance & Accounting"),
])
def test_arabic_titles_and_categories_classify(title, category, field):
    import rules
    assert rules.classify_field(title, category) == field


# --------------- Dubizzle Egypt (classifieds)
DUBIZZLE_CARD = """
<ul><li aria-label="Listing"><article><h2>مطلوب محاسب خبرة للتعيين الفوري</h2><span>بواسطة <b>amr</b></span>
 <span>5-10 سنوات الخبرة</span><span>دوام كامل</span><span>حسابات موردين</span>
 <span aria-label="Location">العمرانية، الجيزة</span><span>(في الموقع)</span>
 <span aria-label="Creation date">منذ 2 أيام</span><a href="https://www.dubizzle.com.eg/ad/x-ID209508105.html">فتح</a></article></li></ul>
"""


def test_dubizzle_ad_is_parsed_with_relative_date_and_translated_place():
    import dubizzle_fetch
    items = dubizzle_fetch.parse_cards(DUBIZZLE_CARD, "2026-11-28T11:00:00+00:00")
    assert len(items) == 1 and items[0]["company"] == "amr" and items[0]["category"] == "حسابات موردين"
    rec = ext.normalize_records("dubizzle", items)[0]
    assert rec["posted_date"] == "2026-11-26" and rec["external_id"] == "209508105"
    assert rec["location"] == "العمرانية, Giza, Egypt" and rec["type"] == "Full Time"
    jobs, _ = silver.build_silver_tables([rec])
    assert jobs.loc[0, "job_id"] == "dubizzle-209508105" and jobs.loc[0, "field"] == "Finance & Accounting"


@pytest.mark.parametrize("text,expected", [
    ("منذ 2 أيام", "2026-11-26"), ("منذ 23 ساعات", "2026-11-27"), ("منذ 1 يوم", "2026-11-27"),
    ("منذ يومين", "2026-11-26"), ("منذ أسبوعين", "2026-11-14"), ("منذ 3 أسابيع", "2026-11-07"),
    ("أمس", "2026-11-27"), ("", "N/A"),
])
def test_arabic_relative_dates(text, expected):
    from datetime import datetime, timezone
    assert ext.ar_relative_date(text, datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)) == expected


# --------------- page reader (polite client, no bot-check workarounds)
class _HttpResp:
    def __init__(self, status=200, body="", headers=None):
        self.status_code, self.text, self.headers = status, body, headers or {}


class _FakeSession:
    """Answers with a scripted list of responses (the last one repeats) and counts the requests."""
    def __init__(self, *responses):
        self.responses, self.calls, self.headers = list(responses), 0, {}

    def get(self, url, timeout=30):
        resp = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return resp


def _reader(session, **policy):
    import dubizzle_fetch
    from page_reader import FetchPolicy, PageReader
    waits = []
    reader = PageReader(dubizzle_fetch.parse_cards, 'li[aria-label="Listing"]',
                        policy=FetchPolicy(backoff_base=1, **policy), sleep=waits.append)
    reader.session = session
    return reader, waits


def test_reader_returns_cards_from_plain_http_with_one_fixed_user_agent():
    from page_reader import DEFAULT_USER_AGENT, PageReader
    reader, _ = _reader(_FakeSession(_HttpResp(200, DUBIZZLE_CARD)))
    assert len(reader.read("https://x/jobs/")) == 1
    fresh = PageReader(lambda h: [], "x")
    assert fresh.session.headers["User-Agent"] == DEFAULT_USER_AGENT


def test_reader_retries_503_with_backoff_then_succeeds():
    session = _FakeSession(_HttpResp(503), _HttpResp(503), _HttpResp(200, DUBIZZLE_CARD))
    reader, waits = _reader(session, max_retries=3)
    assert len(reader.read("https://x/jobs/")) == 1
    assert session.calls == 3 and len(waits) == 2 and waits[1] > waits[0]      # exponential: 1st wait < 2nd wait


def test_reader_stops_cleanly_when_503_persists():
    from page_reader import Blocked
    session = _FakeSession(_HttpResp(503))
    reader, waits = _reader(session, max_retries=2)
    with pytest.raises(Blocked):
        reader.read("https://x/jobs/")
    assert session.calls == 3 and len(waits) == 2                              # 1 try + 2 retries, then it gives up


def test_reader_honours_retry_after_and_stops_if_it_is_too_long():
    from page_reader import Blocked
    reader, waits = _reader(_FakeSession(_HttpResp(429, headers={"Retry-After": "40"}), _HttpResp(200, DUBIZZLE_CARD)),
                            backoff_cap=120)
    assert len(reader.read("https://x/jobs/")) == 1 and waits[0] >= 40
    reader, _ = _reader(_FakeSession(_HttpResp(429, headers={"Retry-After": "900"})), backoff_cap=120)
    with pytest.raises(Blocked):
        reader.read("https://x/jobs/")


@pytest.mark.parametrize("response", [_HttpResp(403), _HttpResp(200, "<html>Just a moment... captcha</html>")])
def test_reader_does_not_retry_or_work_around_403_and_bot_checks(response):
    from page_reader import Blocked
    session = _FakeSession(response)
    reader, waits = _reader(session, max_retries=3)
    with pytest.raises(Blocked):
        reader.read("https://x/jobs/")
    assert session.calls == 1 and waits == []


def test_browser_is_not_used_unless_enabled_and_never_after_a_block():
    session = _FakeSession(_HttpResp(200, "<html><body>no cards</body></html>"))
    reader, _ = _reader(session)                                               # browser_fallback is off by default
    reader._browser = lambda url: pytest.fail("Chrome must not be started")
    assert reader.read("https://x/jobs/") == []


# --------------- SQL Server load
def test_load_casts_text_parameters_and_cuts_overlong_values():
    pytest.importorskip("pyodbc", exc_type=ImportError)
    import loadWH
    df = pd.DataFrame({"job_id": ["a", "b"], "link": ["x" * 3000, "y"], "date_key": [20261128, 20261127], "is_tech": [True, False]})
    assert loadWH.merge_placeholders(df, ["job_id", "link", "date_key", "is_tech"]) == \
        "CAST(? AS NVARCHAR(4000)), CAST(? AS NVARCHAR(4000)), ?, ?"

    class _Cursor:
        def executemany(self, sql, rows):
            self.sql, self.rows = sql, rows
    cur = _Cursor()
    loadWH.upsert_rows(cur, "fact_jobs", ["job_id"], ["job_id", "link", "date_key", "is_tech"], df)
    assert len(cur.rows[0][1]) == 2000 and "CAST(? AS NVARCHAR(4000))" in cur.sql


# --------------- Bayt through the Apify API
import bayt_fetch


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def test_bayt_input_uses_template_exactly_but_swaps_keyword():
    default = bayt_fetch.build_input("power bi", "egypt", 50, True)
    assert default == {"keyword": "power bi", "country": "egypt", "maxItems": 50, "sortBy": "date", "includeDetails": True}
    templ = {"keyword": "x", "country": "egypt", "maxItems": 7, "city": "Cairo"}
    assert bayt_fetch.build_input("sql", "egypt", 50, True, templ) == {"keyword": "sql", "country": "egypt", "maxItems": 7, "city": "Cairo"}


def test_bayt_run_actor_waits_for_success_then_reads_dataset(monkeypatch):
    calls = []
    states = iter(["RUNNING", "SUCCEEDED"])

    def fake_post(url, **kw):
        calls.append(("POST", url, kw.get("json")))
        return _Resp(201, {"data": {"id": "run1", "defaultDatasetId": "ds1", "status": "READY"}})

    def fake_get(url, **kw):
        calls.append(("GET", url))
        if "actor-runs" in url:
            return _Resp(200, {"data": {"status": next(states)}})
        return _Resp(200, [{"jobId": "1", "title": "BI Developer", "url": "https://www.bayt.com/x/1/"}])

    monkeypatch.setattr(bayt_fetch.requests, "post", fake_post)
    monkeypatch.setattr(bayt_fetch.requests, "get", fake_get)
    monkeypatch.setattr(bayt_fetch.time, "sleep", lambda s: None)
    items = bayt_fetch.run_actor("tok", "parseforge~bayt-scraper", {"keyword": "power bi"})
    assert items[0]["title"] == "BI Developer"
    assert calls[0][:2] == ("POST", "https://api.apify.com/v2/acts/parseforge~bayt-scraper/runs")
    assert calls[0][2] == {"keyword": "power bi"}
    assert sum(1 for c in calls if "actor-runs" in c[1]) == 2          # polled until SUCCEEDED


def test_bayt_bad_token_stops_with_a_clear_message(monkeypatch):
    monkeypatch.setattr(bayt_fetch.requests, "post", lambda url, **kw: _Resp(401, {}))
    with pytest.raises(SystemExit) as exc:
        bayt_fetch.run_actor("bad", "parseforge~bayt-scraper", {})
    assert "APIFY_TOKEN" in str(exc.value)