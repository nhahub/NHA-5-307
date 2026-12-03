"""Daily refresh of the job-market warehouse, one Airflow task per stage.

    scrape_jooble ------\
                         >--> ingest_bronze --> silver --> gold --> load_warehouse
    scrape_browser -----/       (data/ -> MinIO) (clean)   (star)    (SQL Server MERGE)

* scrape_jooble     Jooble API (needs JOOBLE_API_KEY in .env; without it the source is skipped and the task still succeeds).
* scrape_browser    Wuzzuf + Forasna need Google Chrome, which the container does not have. It runs only when the Airflow
                    Variable  job_market_browser_scrapers  is "true" (install Chrome in the image first), otherwise it is skipped.
* ingest_bronze     Loads the files of data/ that are not in the lake yet. When there is nothing new it exits 99, Airflow marks
                    the task "skipped" and silver / gold / load_warehouse are skipped with it. Trigger the DAG with
                    {"rebuild": true} (Trigger DAG w/ config) to rebuild every layer even if nothing is new.
* silver, gold      Read and write MinIO only, so they can be re-run on their own and never touch SQL Server.
* load_warehouse    One SQL Server transaction (clear + MERGE): if it fails, the warehouse is left as it was.

Every stage task calls src/run_stage.py, the same scripts the team runs by hand (update.cmd), and writes its row to
gold.pipeline_run_stage under one run id, so the Performance page of the Power BI report fills in for Airflow runs too.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.models import Variable
from airflow.models.param import Param
from airflow.operators.bash import BashOperator
from airflow.operators.python import ShortCircuitOperator
from airflow.utils.trigger_rule import TriggerRule

PROJECT = os.environ.get("PROJECT_DIR", "/opt/project")
UPDATE = f"cd {PROJECT} && python src/update_all.py"       # scrapers (kept in one script: it already isolates each site)
STAGE = f"cd {PROJECT} && python src/run_stage.py"         # one pipeline stage per task

# every stage task shares one run id / start time, so the report shows them as ONE run
RUN_ENV = {
    "JOBMARKET_RUN_ID": "{{ run_id }}",
    "JOBMARKET_RUN_STARTED": "{{ dag_run.start_date.strftime('%Y-%m-%dT%H:%M:%S') }}",
}

with DAG(
    dag_id="job_market_daily",
    description="Scrape the job sites, then bronze / silver / gold / SQL Server as separate tasks",
    start_date=datetime(2026, 1, 1),
    schedule="0 3 * * *",                 # every day at 03:00 (change here)
    catchup=False,
    max_active_runs=1,
    params={"rebuild": Param(False, type="boolean", description="Rebuild silver / gold / SQL Server even when no file is new")},
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10)},
    tags=["depi", "job-market"],
) as dag:
    scrape_jooble = BashOperator(
        task_id="scrape_jooble",
        bash_command=f"{UPDATE} --sources jooble --scrape-only",
        execution_timeout=timedelta(hours=1),
    )

    browser_enabled = ShortCircuitOperator(
        task_id="browser_scrapers_enabled",
        python_callable=lambda: Variable.get("job_market_browser_scrapers", default_var="false").lower() == "true",
        ignore_downstream_trigger_rules=False,
    )
    scrape_browser = BashOperator(
        task_id="scrape_browser_sites",
        bash_command=f"{UPDATE} --sources wuzzuf,forasna --scrape-only",
        execution_timeout=timedelta(hours=6),
    )
    browser_enabled >> scrape_browser

    ingest_bronze = BashOperator(
        task_id="ingest_bronze",
        bash_command=STAGE + " bronze",
        env=RUN_ENV,
        append_env=True,
        trigger_rule=TriggerRule.NONE_FAILED_MIN_ONE_SUCCESS,
        execution_timeout=timedelta(minutes=30),
    )
    silver = BashOperator(task_id="silver", bash_command=STAGE + " silver", env=RUN_ENV, append_env=True,
                          execution_timeout=timedelta(minutes=30))
    gold = BashOperator(task_id="gold", bash_command=STAGE + " gold", env=RUN_ENV, append_env=True,
                        execution_timeout=timedelta(minutes=30))
    load_warehouse = BashOperator(task_id="load_warehouse", bash_command=STAGE + " warehouse", env=RUN_ENV, append_env=True,
                                  execution_timeout=timedelta(minutes=30))

    [scrape_jooble, scrape_browser] >> ingest_bronze >> silver >> gold >> load_warehouse
