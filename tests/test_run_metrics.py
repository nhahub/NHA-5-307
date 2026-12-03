"""The performance log: sampling a child process and writing the stage rows."""
import subprocess
import sys

import pytest

import run_metrics


def test_wait_and_sample_returns_exit_code_and_records_time():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.2)"])
    assert run_metrics.wait_and_sample(process) == 0
    assert run_metrics.LAST.seconds >= 1.0
    if run_metrics.psutil:
        assert run_metrics.LAST.ram_mb and run_metrics.LAST.threads


def test_wait_and_sample_passes_failure_code():
    assert run_metrics.wait_and_sample(subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])) == 3


def test_stage_context_records_ok_and_failed():
    rec = run_metrics.Recorder()
    with rec.stage("silver", "transform") as st:
        st["rows_out"] = 7
    with pytest.raises(ValueError):
        with rec.stage("gold", "transform"):
            raise ValueError("boom")
    assert [(r["stage"], r["status"], r["rows_out"]) for r in rec.rows] == [("silver", "ok", 7), ("gold", "failed", None)]


def test_save_writes_one_row_per_stage(monkeypatch):
    executed = []

    class Cur:
        def execute(self, sql, *params):
            executed.append((sql, params))

    class Conn:
        def cursor(self):
            return Cur()

        def commit(self):
            executed.append(("commit", ()))

        def close(self):
            pass

    import types

    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(connect=lambda *a, **k: Conn(), Error=Exception))
    monkeypatch.setattr("config.get_sqlserver_conn_str", lambda: "x")
    rec = run_metrics.Recorder()
    rec.add("silver", "transform", "ok", seconds=3.5)
    rec.add("gold", "transform", "ok", seconds=1.5)
    assert rec.save() is True
    inserts = [p for s, p in executed if s.startswith("INSERT")]
    assert len(inserts) == 2 and inserts[0][3] == "silver" and inserts[1][2] == 2


def test_save_never_raises_when_sql_is_down(monkeypatch):
    import types

    def boom(*a, **k):
        raise OSError("down")

    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(connect=boom, Error=Exception))
    monkeypatch.setattr("config.get_sqlserver_conn_str", lambda: "x")
    rec = run_metrics.Recorder()
    rec.add("silver", "transform", "ok", seconds=1)
    assert rec.save() is False
