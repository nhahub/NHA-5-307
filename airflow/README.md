# Airflow (optional) - جدولة التحديث

**Do you need it?** No. `update.cmd` already does the whole job with one command. Airflow only adds *scheduling* (run every night by itself), *retries*, a *history of runs* and a web page (http://localhost:8080). It is a good "orchestration" slide for the project, but the project works without it.

**بالعربي:** مش لازم. `update.cmd` بيعمل كل حاجة. الـ Airflow بيضيف بس: تشغيل أوتوماتيك كل يوم، إعادة محاولة لو فشل، وصفحة بتوريك تاريخ كل تشغيل.

## Run it

1. In `.env` add a **SQL login** (Airflow runs in Linux, so Windows authentication is not possible):
   ```
   SQLSERVER_USER=your_sql_login
   SQLSERVER_PASSWORD=your_password
   ```
   and enable TCP/IP for SQL Server (SQL Server Configuration Manager > Protocols > TCP/IP, port 1433).
2. From the project folder:
   ```
   docker compose -f docker-compose.yml -f airflow/docker-compose.airflow.yml up -d --build
   ```
3. Open http://localhost:8080 (user `admin`; the password: `docker exec jobmarket-airflow cat /opt/airflow/standalone_admin_password.txt`).
4. Switch the DAG `job_market_daily` on. Run it once by hand with the play button to test.

## What it runs

```
scrape_jooble ----\
                   >--> ingest_bronze --> silver --> gold --> load_warehouse
scrape_browser ---/
```

One task per stage, so each has its own log, its own retry and can be re-run alone from the Airflow page (clear the task):

| Task | What it does |
|---|---|
| `scrape_jooble` | Jooble API. Without `JOOBLE_API_KEY` the source is skipped and the task still succeeds |
| `scrape_browser_sites` | Wuzzuf + Forasna. Only when the Airflow Variable `job_market_browser_scrapers = true` (Chrome is not in the container) |
| `ingest_bronze` | Loads the files of `data/` that are not in MinIO yet. **Nothing new = the task is "skipped" and so are the three after it** |
| `silver`, `gold` | Read and write MinIO only; they never touch SQL Server |
| `load_warehouse` | One SQL Server transaction (clear + MERGE): if it fails the warehouse stays as it was |

To rebuild every layer even when nothing is new: **Trigger DAG w/ config** and set `rebuild` to true.

The stage tasks call `src/run_stage.py` (the scrapers still go through `src/update_all.py`). `update.cmd` keeps doing everything in one
process for people at a desk. Both write to `gold.pipeline_run_stage`, so the **Performance** page fills in for Airflow runs too: the
four tasks of one DAG run share one run id (they appear as one run). Times written by Airflow are UTC, the ones from `update.cmd` are your PC's local time.

> What was checked: the DAG parses on Airflow 2.10.5, the task order and the rendered commands are as above, a task that exits 99 is
> skipped and any other non-zero exit fails it, and `pytest` covers `run_stage.py`. What was **not** checked: the Docker build and a
> real run against your SQL Server. If a step fails, the log of the task in the Airflow web page shows why; the most common causes
> are the SQL login (and "SQL Server and Windows Authentication mode"), TCP/IP being off, the firewall on port 1433, or the MinIO password in `.env`.
