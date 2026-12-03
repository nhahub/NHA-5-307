"""Performance log of every update: how long each stage took, CPU, memory, threads. Power BI shows it on the last page.

`update_all.py` records one row per stage in `gold.pipeline_run_stage`. Recording never stops the pipeline: when SQL Server
or `psutil` is missing the stage is simply logged with fewer numbers.
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

try:                                   # psutil gives CPU / RAM / threads of the whole process tree; optional
    import psutil
except ImportError:                    # pragma: no cover - depends on the machine
    psutil = None

POLL_SECONDS = 0.5
TABLE = "gold.pipeline_run_stage"
DDL = f"""
IF OBJECT_ID('{TABLE}', 'U') IS NULL
CREATE TABLE {TABLE} (
    run_id        VARCHAR(36)  NOT NULL,
    run_started   DATETIME2    NOT NULL,
    stage_order   INT          NOT NULL,
    stage         VARCHAR(40)  NOT NULL,
    kind          VARCHAR(20)  NOT NULL,
    status        VARCHAR(12)  NOT NULL,
    seconds       FLOAT        NOT NULL,
    cpu_avg_pct   FLOAT        NULL,
    cpu_peak_pct  FLOAT        NULL,
    peak_ram_mb   FLOAT        NULL,
    peak_threads  INT          NULL,
    rows_out      INT          NULL,
    logical_cores INT          NULL,
    ram_total_mb  INT          NULL,
    os_name       VARCHAR(80)  NULL,
    python_ver    VARCHAR(20)  NULL,
    CONSTRAINT PK_pipeline_run_stage PRIMARY KEY (run_id, stage_order)
)"""


@dataclass
class Sample:
    seconds: float = 0.0
    cpu_avg: float | None = None
    cpu_peak: float | None = None
    ram_mb: float | None = None
    threads: int | None = None


LAST = Sample()                        # the sample of the most recent watched process


def machine() -> dict:
    ram = int(psutil.virtual_memory().total / 1048576) if psutil else None
    return {"logical_cores": os.cpu_count(), "ram_total_mb": ram, "os_name": f"{platform.system()} {platform.release()}"[:80],
            "python_ver": platform.python_version()}


def wait_and_sample(process: subprocess.Popen, timeout: float | None = None) -> int:
    """process.wait() that also records CPU / RAM / threads of the process and all its children into LAST."""
    global LAST
    started = time.time()
    cores = os.cpu_count() or 1
    cpu, ram, thr = [], 0.0, 0
    root = None
    if psutil:
        try:
            root = psutil.Process(process.pid)
        except (psutil.Error, AttributeError):
            root = None
    seen: dict[int, "psutil.Process"] = {}
    deadline = started + timeout if timeout else None
    while True:
        try:
            code = process.wait(timeout=POLL_SECONDS)
            break
        except subprocess.TimeoutExpired:
            if deadline and time.time() > deadline:
                raise
        if root:
            try:
                tree = [root, *root.children(recursive=True)]
                total_cpu, total_ram, total_thr = 0.0, 0.0, 0
                for p in tree:
                    seen.setdefault(p.pid, p)
                    total_cpu += p.cpu_percent(None)
                    total_ram += p.memory_info().rss
                    total_thr += p.num_threads()
                cpu.append(min(100.0, total_cpu / cores))
                ram = max(ram, total_ram / 1048576)
                thr = max(thr, total_thr)
            except psutil.Error:
                pass
    LAST = Sample(time.time() - started, (sum(cpu[1:]) / len(cpu[1:])) if len(cpu) > 1 else None,
                  max(cpu[1:]) if len(cpu) > 1 else None, round(ram, 1) if ram else None, thr or None)
    return code


@dataclass
class Recorder:
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started: datetime = field(default_factory=datetime.now)
    rows: list[dict] = field(default_factory=list)

    def add(self, stage: str, kind: str, status: str, sample: Sample | None = None, seconds: float | None = None, rows_out: int | None = None) -> None:
        s = sample or Sample()
        self.rows.append({"stage": stage, "kind": kind, "status": status, "seconds": round(seconds if seconds is not None else s.seconds, 2),
                          "cpu_avg_pct": None if s.cpu_avg is None else round(s.cpu_avg, 1),
                          "cpu_peak_pct": None if s.cpu_peak is None else round(s.cpu_peak, 1),
                          "peak_ram_mb": s.ram_mb, "peak_threads": s.threads, "rows_out": rows_out})

    @contextmanager
    def stage(self, stage: str, kind: str):
        """with recorder.stage('silver', 'transform') as st: ...   (st['status'] / st['rows_out'] can be set inside)"""
        global LAST
        LAST = Sample()
        info = {"status": "ok", "rows_out": None}
        started = time.time()
        try:
            yield info
        except BaseException:
            info["status"] = "failed"
            raise
        finally:
            self.add(stage, kind, info["status"], LAST, time.time() - started, info["rows_out"])

    def save(self, first_order: int = 1, replace: bool = False) -> bool:
        """Write the rows to SQL Server. Rows get stage_order first_order, first_order + 1, ...
        `replace=True` first deletes a row with the same (run_id, stage_order): an Airflow task that is retried
        records its stage again under the same run, and the last attempt wins."""
        if not self.rows:
            return False
        try:
            import pyodbc
            from config import get_sqlserver_conn_str

            conn = pyodbc.connect(get_sqlserver_conn_str(), timeout=10)
        except Exception:  # noqa: BLE001
            return False
        try:
            cur = conn.cursor()
            cur.execute(DDL)
            m = machine()
            for order, r in enumerate(self.rows, start=first_order):
                if replace:
                    cur.execute(f"DELETE FROM {TABLE} WHERE run_id = ? AND stage_order = ?", self.run_id, order)
                cur.execute(f"INSERT INTO {TABLE} VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", self.run_id, self.started, order, r["stage"], r["kind"],
                            r["status"], r["seconds"], r["cpu_avg_pct"], r["cpu_peak_pct"], r["peak_ram_mb"], r["peak_threads"], r["rows_out"],
                            m["logical_cores"], m["ram_total_mb"], m["os_name"], m["python_ver"])
            conn.commit()
            return True
        except Exception:  # noqa: BLE001
            return False
        finally:
            conn.close()
