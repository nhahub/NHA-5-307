# Wuzzuf Job Market Pipeline

End-to-end data engineering project: scrape Egyptian job postings from Wuzzuf, clean them through a
medallion architecture on MinIO, and serve a star schema in SQL Server for BI.

```
Wuzzuf / Jooble / Forasna / Bayt --> JSON --> MinIO bronze --> silver (Parquet) --> gold (star schema, Parquet) --> SQL Server (MERGE) --> Power BI
```
## Documentation

<a href="docs/Infographic/job_market_infographic.pdf.pdf">
  <img src="docs/Infographic/job_market_infographic.png" width="800" alt="Project infographic">
</a>

- [Updated documentation](docs/updated/)
## Team quick start (Windows)

**New machine, three steps** (the Arabic / English walk-through with troubleshooting is in [`START_HERE.md`](START_HERE.md)):

1. Install Python 3.12 / 3.13, Docker Desktop, SQL Server (Express is enough) + ODBC Driver 18, Chrome and Power BI Desktop.
2. In PowerShell, in this folder: `.\setup.cmd`
3. Open `powerbi\JobMarket.pbip` in Power BI Desktop and press **Home > Refresh**.

| Command | What it does |
|---|---|
| `.\setup.cmd` | One-time setup, safe to repeat: `.venv` + packages, `.env` (random MinIO password), MinIO via Docker, SQL Server instance + `JobMarketDW` + gold tables, loads all of `data\*.json` through bronze > silver > gold > SQL Server, points the Power BI project at your server |
| `.\update.cmd` | Fresh data: scrapes Wuzzuf, Jooble and Forasna, loads every new file of `data\`, rebuilds silver / gold / SQL Server and prints a summary. Then **Refresh** in Power BI |
| `.\check.cmd` | Reports what is ready or missing (Python packages, MinIO, SQL Server, data, Power BI) with the fix; changes nothing |
| `.\share.cmd` | One zip to send to a teammate, **without** your `.env`, `.venv` or caches; refuses to pack if a secret of your `.env` is found in a shared file |

`update.cmd` options (also `python src/update_all.py ...`): `--sources wuzzuf,jooble,forasna,bayt`, `--with-bayt` (paid Apify scraper, needs `APIFY_TOKEN`),
`--broad` (whole market: Wuzzuf all fields takes hours, Jooble ~90 keywords), `--skip-scrape` (only load new files of `data\`), `--scrape-only`, `--rebuild`.
A site without its key (`JOOBLE_API_KEY`, `APIFY_TOKEN`) is skipped, one failing site never stops the others, and Ctrl+C keeps what was scraped.
To schedule it (Windows Task Scheduler) run `cmd.exe /c "set JOBMARKET_NO_PAUSE=1 && D:\path\update.cmd --sources forasna,jooble"`.

How data files are loaded: every `data\*.json` that is not in the bronze bucket yet (by file name and size) is uploaded, once. Files without `scraped_at`
(the first scrapes) are stored under the day in `data\ingest_dates.json`. To leave a file out, move it out of `data\`.

## Power BI

`powerbi\JobMarket.pbip` is a Power BI Project (12 pages, star-schema model, 85 measures, theme, logos). Every number, ranking and insight sentence is a measure over
SQL Server, so **Refresh updates every page**. How to open it, the page list, the model, customising, regenerating it from code (`powerbi\_builder`),
what was verified and what only Power BI Desktop can confirm, and troubleshooting are in [`powerbi/README_POWERBI.md`](powerbi/README_POWERBI.md).


## Project structure
```
setup.cmd update.cmd check.cmd share.cmd   the four commands of the team quick start
START_HERE.md                              step-by-step guide, Arabic and English
docker-compose.yml                         MinIO (started by setup.cmd)
src/     pipeline code (scrapers, jooble_fetch.py / external_sources.py for other sites, bronze/silver/gold, warehouse loader, run_all.py)
         rules.py holds the editable word lists and regex rules used by silver.py
         bootstrap.py (setup / check), update_all.py (update), ingest_files.py (data/ -> bronze), make_share_zip.py, setup_lib.py (helpers)
sql/     create_warehouse.sql  (gold schema, safe to re-run)
powerbi/ the Power BI project (JobMarket.pbip) + README_POWERBI.md + _builder (code that generates it)
tests/   pytest regression tests (no MinIO / SQL Server needed)
data/    scraped JSON files (gitignored when you use git; the zip you receive contains them) + ingest_dates.json
```

## Requirements
- Python 3.10+
- MinIO (local or remote; `setup.cmd` starts one with Docker Desktop) and SQL Server
- Microsoft **ODBC Driver 18 for SQL Server** installed on the machine that runs the loader (`pyodbc` needs it; driver 17 also works)
- Chrome (the Wuzzuf and Forasna scrapers use Selenium)
- Power BI Desktop (Windows) for the report

## Layers
| Layer | Script | What happens |
|---|---|---|
| Ingest | `src/Scraping.py`, `src/load_json_to_bronze.py` | Selenium + BeautifulSoup scrape of data/BI/AI queries (32 data/BI/AI queries; override with `WUZZUF_QUERIES`, cap pages with `WUZZUF_MAX_PAGES`; titles outside the tech scope are skipped before the slow detail-page visit, set `WUZZUF_KEEP_ALL=true` to keep everything; a query stops after `WUZZUF_STOP_AFTER_EMPTY_PAGES` (default 3) pages without new in-scope jobs); a failed job page is retried once; raw JSON stored untouched in `bronze/wuzzuf/ingestion_date=YYYY-MM-DD/` |
| Silver | `src/silver.py`, `src/rules.py` | Dedup (newest snapshot per link and job_id), text cleaning, seniority and field classification, `in_scope` flag (data/tech fields, see `TECH_FIELDS` in `rules.py`), skill normalization, location split, relative dates ("13 days ago") converted using `scraped_at`; `posted_precision` marks month/year-level dates as approximate; `is_confidential` flags hidden employers; Wuzzuf category tags (Computer Science, IT, Engineering) are dropped from skills |
| Gold | `src/gold.py` | Keeps every job and flags data/tech ones in `fact_jobs.is_tech` (set `GOLD_INCLUDE_ALL=false` to keep only data/tech). `dim_date`, `dim_company` (with `is_confidential`), `dim_skill`, `dim_location`, `fact_jobs` (with `posted_precision` and `last_seen_at`), `fact_job_skills` with stable hash keys (case-insensitive, one dimension row per key) |
| Warehouse setup | `src/setup_warehouse.py`, `sql/create_warehouse.sql` | Creates the `JobMarketDW` database (if missing) and the `gold` schema: 4 dimensions, 2 facts, primary/foreign keys, join indexes. Safe to re-run, and it upgrades older databases (v5/v6) in place |
| Warehouse | `src/loadWH.py` | Upsert into SQL Server with `MERGE`, FK-safe load order, single transaction |
| Orchestration | `src/run_all.py`, `src/update_all.py`, `src/run_stage.py` + `airflow/` | `run_all.py` / `update_all.py` run all steps in order and stop on the first failure. `run_stage.py` runs one stage and logs it; the optional Airflow DAG (`airflow/README.md`) has one task per stage (ingest_bronze, silver, gold, load_warehouse) with retries and a skip when nothing is new |

## Run (by hand; `setup.cmd` and `update.cmd` do all of this for you)
```bash
pip install -r requirements.txt
cp .env.example .env   # then set MINIO_ENDPOINT, MINIO_ROOT_USER, MINIO_ROOT_PASSWORD (never commit .env)
# every script reads .env through config.py, so each one can also be run on its own
# SQL Server: set SQLSERVER_SERVER / SQLSERVER_DATABASE in .env (Windows auth by default)
python src/setup_warehouse.py   # once: creates the database and gold tables
python src/run_all.py
```
Every scrape is saved to a new file `data/wuzzuf_scrape_<date>_<time>.json`, so older files are never overwritten. `run_all.py --skip-scrape` reuses the newest one (or pass `--json <file>`).

## More job sites (Jooble, Bayt)
Besides Wuzzuf the pipeline can load Jooble (REST API) and Bayt (Apify export). Each record keeps a `source`
(`wuzzuf` / `jooble` / `bayt`) down to `gold.fact_jobs.source`, so Power BI can filter or compare sites.

After upgrading, run `python src/setup_warehouse.py` once (adds `fact_jobs.source`, existing rows become `wuzzuf`).

```bash
# Jooble: put JOOBLE_API_KEY in .env, then
python src/jooble_fetch.py                                   # writes data/jooble_<date>_<time>.json
python src/run_all.py --skip-scrape --json data/jooble_<date>_<time>.json

# Bayt: run the Apify "Bayt Scraper" (country=egypt, includeDetails=true gives real skills),
# download the dataset as JSON or CSV into data/, then
python src/external_sources.py bayt data/dataset_bayt.json   # writes data/bayt_<date>_<time>.json
python src/run_all.py --skip-scrape --json data/bayt_<date>_<time>.json
```
How the other sources are treated:
- `job_id` is `<source>-<id>` (a hash of the link when the source gives no id), so ids never clash with Wuzzuf.
- The same job listed on two sites is kept once: matching normalised title + company, Wuzzuf wins over Bayt over Jooble.
  Hidden (Confidential) or missing employers are never matched, and two postings of one site are never merged.
- Jooble gives a snippet, not a skills list: skills are matched from title + snippet with `SKILL_PATTERNS` in `rules.py`
  (technical skills only, so Jooble jobs have fewer skills than Wuzzuf jobs). Bayt has real skills when `includeDetails` is on.
- Jooble / Bayt dates are real dates (`posted_precision = day`). The field/seniority/scope rules are the same for every source.
- The free Jooble plan allows 100 requests a day per key (`JOOBLE_MAX_REQUESTS`, default 90, keeps a run under it).
- The converters follow the documented field names of both sources; check the first file you load (`external_sources.py` prints how many jobs have skills).

### Scheduling
The pipeline is a plain command, so any scheduler works. Examples (run from the project folder):
```bash
# Linux/macOS cron, every day at 06:00
0 6 * * *  cd /path/to/wuzzuf-pipeline && python src/run_all.py >> pipeline.log 2>&1
```
On Windows use Task Scheduler with the program `python` and arguments `src\run_all.py`.

### Upgrading from v5 / v6
Run `python src/setup_warehouse.py` once (adds `dim_company.is_confidential`, `fact_jobs.posted_precision` and `fact_jobs.last_seen_at`), then `python src/silver.py`, `python src/gold.py`, `python src/loadWH.py`.
In Power BI: filter `dim_company[is_confidential] = FALSE` in company rankings, group by month when `posted_precision <> 'day'`, and treat postings whose `last_seen_at` is older than your latest scrape (for example more than 14 days) as probably closed.

### Tests
```bash
pip install -r requirements-dev.txt
pytest -q   # field/scope rules, seniority, date parsing, skill cleaning, confidential flag, dimension keys
```

### Old JSON files without `scraped_at`
Files scraped before `scraped_at` existed are dated from their bronze `ingestion_date`, so load them under the day
they were really scraped, and remove any earlier copy stored under a wrong date:
```bash
python src/load_json_to_bronze.py data/wuzzuf_jobs_1.json --date 2026-11-02 --replace
```
Then re-run `silver.py`, `gold.py`, `loadWH.py`. (`--replace` matches copies by file name, so if you uploaded a file to bronze
under an older name such as `wuzzuf_jobs (1).json`, delete that old object from the `bronze` bucket by hand.)

Debug helpers: `src/silvershow.py` and `src/goldshow.py` export the layers to CSV.

## Known limitations
- Scraper depends on Wuzzuf's generated CSS class names and will break when they change. It checkpoints its output file after every page, so a crash keeps what was scraped.
- About half of the postings only say "N months ago", so their `posted_at` is accurate to about +-15 days (see `posted_precision`).
- Silver re-reads every bronze file on each run (full reload); fine at this scale (~2k raw postings).
- Field classification lives in `classify_field()` in `rules.py` and is shared by the scraper and silver, so changing a rule changes both.
- Seniority and field are regex rules on job titles, so some postings stay `Unspecified` / `Other`. Titles like "Project Manager" are a role, not a level, so they stay `Unspecified` unless the title has another level word.
- Postings that disappear from Wuzzuf are not deleted from the warehouse; use `last_seen_at` to filter them in BI.
- `dim_date` only contains dates that have postings.

## Building a big dataset (whole job market)

The data/tech market in Egypt is only about 1-2 thousand live postings, so a dataset of 10,000+ needs every field
(`is_tech` in `gold.fact_jobs` separates the data/tech jobs, filter on it in Power BI) and several runs over days.

1. `python src/setup_warehouse.py` (adds the `is_tech` column once).
2. Wuzzuf, all fields (hours; checkpointed, Ctrl+C keeps what was collected):
   `$env:WUZZUF_MODE="all"; python src/Scraping.py`  then  `Remove-Item Env:WUZZUF_MODE`
3. Jooble, ~90 queries, one request each (the free plan allows about 100 a day):
   `$env:JOOBLE_BROAD="true"; $env:JOOBLE_LOCATION="Egypt"; python src/jooble_fetch.py`
4. Load each new file: `python src/run_all.py --skip-scrape --json data\<file>.json` (gold is rebuilt from all of bronze).
5. Repeat the scrapes every day or two: new postings accumulate, old ones keep their `last_seen_at`.

### Forasna (Arabic site, about 2,800 open jobs)

`python src/forasna_fetch.py` reads the search result pages with Chrome (20 jobs per page, no detail pages needed) and
writes `data/forasna_<date>_<time>.json`; load it with `run_all.py --skip-scrape --json ...`. Locations are translated
to English (governorates and common districts), Arabic titles are classified by `ARABIC_TITLE_RULES` and by Forasna's
own category (`CATEGORY_FIELD_RULES` in `rules.py`). Forasna jobs have no skills list, so `skills` only holds what is
found in the title.

### Dubizzle Egypt (classifieds, about 1,100 job ads)

`python src/dubizzle_fetch.py` reads the list pages (about 45 ads per page) and writes `data/dubizzle_<date>_<time>.json`.
Ads have a relative age ("منذ 2 أيام") that is converted to a date from the moment the page was read. The "company" is the
poster's account name (often a person) and there is no skills list: use this source for volume, and exclude it from
company rankings in Power BI (filter `fact_jobs[source]`).

### How the HTML scrapers fetch pages (`src/page_reader.py`)

Forasna and Dubizzle are read with a polite client: one fixed, honest User-Agent (`SCRAPER_USER_AGENT`), plain HTTP first,
random pauses between pages, and a limited number of retries with exponential backoff on HTTP 429/503 (a `Retry-After`
header is honoured). If the site still refuses, answers 403 or shows a bot check, the scraper stops cleanly and keeps what
it saved; it never rotates identities, proxies or sessions to get past a block. Chrome is used only when
`SCRAPER_BROWSER_FALLBACK=true` and a page that loaded fine has no cards in its HTML (content built by JavaScript).
Dubizzle currently answers 503 to scripts, so it ends right after the retries.

### SQL Server load notes

Text parameters in the MERGE are cast to `NVARCHAR(4000)` and values are cut to their column size, because percent-encoded
Arabic URLs (Forasna) can be far longer than the first rows the ODBC driver samples. `fact_jobs.link` is `NVARCHAR(2000)`;
`python src/setup_warehouse.py` widens an older column automatically.
