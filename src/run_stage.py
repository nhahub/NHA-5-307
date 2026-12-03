"""Run ONE stage of the pipeline and log it in the performance table (what Airflow calls, one task per stage).

    python src/run_stage.py bronze                          # data/*.json -> MinIO bronze (only files that are not there yet)
    python src/run_stage.py bronze --skip-if-nothing-new    # same, but exit 99 when there is nothing new (Airflow: skipped)
    python src/run_stage.py silver                          # bronze -> silver
    python src/run_stage.py gold                            # silver -> gold (star schema)
    python src/run_stage.py warehouse                       # gold -> SQL Server

`update_all.py` (update.cmd) still runs every stage in one process for people at a desk. Airflow runs the stages as
separate tasks, so each one has its own log, its own retries and can be re-run on its own. Both write the same rows
to gold.pipeline_run_stage, so the Performance page of the report fills in either way.

The tasks of one DAG run share a run id, so the page shows them as one run:
    JOBMARKET_RUN_ID        any text (Airflow passes its run_id); turned into a stable uuid. Default: a new uuid.
    JOBMARKET_RUN_STARTED   ISO time of the start of the run. Default: now.
A stage that fails is logged as failed and the exit code is passed on, so the task fails. Recording never stops a stage.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from datetime import datetime

import run_metrics
import setup_lib as lib

# stage -> (name in the performance table, kind, script, position in the run).  Names match update_all.py.
STAGES = {
    "bronze": ("bronze load", "load", "ingest_files.py", 1),
    "silver": ("bronze -> silver", "transform", "silver.py", 2),
    "gold": ("silver -> gold", "transform", "gold.py", 3),
    "warehouse": ("gold -> SQL Server", "load", "loadWH.py", 4),
}
_RUN_NAMESPACE = uuid.UUID("6f1c2a9e-5b1d-4a53-9a0e-1d7c0b6f4e11")


def run_id_from_env(env=None) -> str:
    """Same text -> same id, so every task of one Airflow run lands in one run. VARCHAR(36) fits a uuid."""
    text = (env if env is not None else os.environ).get("JOBMARKET_RUN_ID", "").strip()
    return str(uuid.uuid5(_RUN_NAMESPACE, text)) if text else str(uuid.uuid4())


def started_from_env(env=None) -> datetime:
    text = (env if env is not None else os.environ).get("JOBMARKET_RUN_STARTED", "").strip()
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None) if text else datetime.now()
    except ValueError:
        return datetime.now()


def run_stage(stage: str, extra_args: list[str] | None = None, recorder: run_metrics.Recorder | None = None) -> int:
    name, kind, script, order = STAGES[stage]
    recorder = recorder or run_metrics.Recorder(run_id=run_id_from_env(), started=started_from_env())
    lib.step(f"{order}/{len(STAGES)} {name}")
    started = time.time()
    run_metrics.LAST = run_metrics.Sample()
    code = lib.run_script(script, *(extra_args or []))
    if code == 99 and stage == "bronze":
        lib.info("nothing new to load; the stages after this one have nothing to do")
        return code                                    # not recorded: nothing ran
    rows_out = None
    if code == 0 and stage == "warehouse":
        summary = lib.warehouse_summary()
        rows_out = summary["jobs"] if summary else None
    recorder.add(name, kind, "ok" if code == 0 else "failed", run_metrics.LAST, time.time() - started, rows_out)
    if not recorder.save(first_order=order, replace=True):
        lib.info("performance log not saved (SQL Server not reachable)")
    if code != 0:
        lib.fail(f"{script} failed (exit code {code}); read the messages above")
    else:
        lib.ok(f"{script} done in {time.time() - started:.0f}s")
    return code


def main(argv: list[str] | None = None) -> int:
    lib.make_console_safe()
    parser = argparse.ArgumentParser(description="Run one pipeline stage and log it.")
    parser.add_argument("stage", choices=list(STAGES))
    parser.add_argument("--skip-if-nothing-new", action="store_true", help="bronze only: exit 99 when no new file is waiting")
    args = parser.parse_args(argv)
    extra = ["--skip-if-nothing-new"] if args.skip_if_nothing_new and args.stage == "bronze" else []
    return run_stage(args.stage, extra)


if __name__ == "__main__":
    sys.exit(main())
