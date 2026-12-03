"""run_stage.py (one Airflow task = one stage), the exit-99 skip of ingest_files, and the Airflow DAG layout."""
import types
from pathlib import Path

import pytest

import ingest_files
import run_metrics
import run_stage


# ------------------------------------------------------------------------------ run id / start time
def test_same_airflow_run_id_gives_the_same_uuid_and_fits_the_column():
    env = {"JOBMARKET_RUN_ID": "scheduled__2026-12-02T03:00:00+00:00"}
    first, second = run_stage.run_id_from_env(env), run_stage.run_id_from_env(env)
    assert first == second and len(first) == 36
    assert run_stage.run_id_from_env({"JOBMARKET_RUN_ID": "manual__2026-12-02T10:00:00+00:00"}) != first


def test_without_a_run_id_every_call_is_a_new_run():
    assert run_stage.run_id_from_env({}) != run_stage.run_id_from_env({})


def test_started_is_read_from_env_and_never_raises():
    assert run_stage.started_from_env({"JOBMARKET_RUN_STARTED": "2026-12-02T03:00:05"}).hour == 3
    assert run_stage.started_from_env({"JOBMARKET_RUN_STARTED": "2026-12-02T03:00:05+00:00"}).tzinfo is None
    assert run_stage.started_from_env({"JOBMARKET_RUN_STARTED": "garbage"}) is not None


# ------------------------------------------------------------------------------ one stage
@pytest.fixture
def fake_env(monkeypatch):
    calls = {"scripts": [], "saved": []}
    codes = {}

    def fake_run_script(script, *args, env=None):
        calls["scripts"].append((script, args))
        return codes.get(script, 0)

    monkeypatch.setattr(run_stage.lib, "run_script", fake_run_script)
    monkeypatch.setattr(run_stage.lib, "warehouse_summary", lambda: {"jobs": 7010})
    monkeypatch.setattr(run_metrics.Recorder, "save",
                        lambda self, first_order=1, replace=False: calls["saved"].append((first_order, replace, [dict(r) for r in self.rows])) or True)
    return calls, codes


def test_stage_runs_its_script_and_records_one_row_in_its_slot(fake_env):
    calls, _ = fake_env
    assert run_stage.run_stage("silver") == 0
    assert calls["scripts"] == [("silver.py", ())]
    order, replace, rows = calls["saved"][0]
    assert (order, replace) == (2, True)                      # silver is always slot 2, a retry replaces the row
    assert [(r["stage"], r["kind"], r["status"]) for r in rows] == [("bronze -> silver", "transform", "ok")]


def test_warehouse_stage_records_the_job_count(fake_env):
    calls, _ = fake_env
    run_stage.run_stage("warehouse")
    assert calls["saved"][0][0] == 4 and calls["saved"][0][2][0]["rows_out"] == 7010


def test_a_failed_stage_is_recorded_as_failed_and_the_exit_code_is_passed_on(fake_env):
    calls, codes = fake_env
    codes["gold.py"] = 1
    assert run_stage.run_stage("gold") == 1
    assert calls["saved"][0][2][0]["status"] == "failed"


def test_nothing_new_exits_99_and_logs_nothing(fake_env):
    calls, codes = fake_env
    codes["ingest_files.py"] = 99
    assert run_stage.main(["bronze", "--skip-if-nothing-new"]) == 99
    assert calls["scripts"] == [("ingest_files.py", ("--skip-if-nothing-new",))]
    assert calls["saved"] == []


def test_skip_flag_is_only_passed_to_bronze(fake_env):
    calls, _ = fake_env
    run_stage.main(["silver", "--skip-if-nothing-new"])
    assert calls["scripts"] == [("silver.py", ())]


def test_stage_names_match_update_all_so_the_report_groups_them_together():
    import update_all
    # update_all labels its stages "bronze -> silver", "silver -> gold", "gold -> SQL Server" and "bronze load"
    names = {v[0] for v in run_stage.STAGES.values()}
    assert names == {"bronze load", "bronze -> silver", "silver -> gold", "gold -> SQL Server"}
    assert sorted(v[3] for v in run_stage.STAGES.values()) == [1, 2, 3, 4]
    assert update_all.run_pipeline  # still there: update.cmd keeps working in one process


# ------------------------------------------------------------------------------ recorder.save(first_order, replace)
def _fake_sql(monkeypatch):
    executed = []

    class Cur:
        def execute(self, sql, *params):
            executed.append((sql.split()[0], params))

    class Conn:
        cursor = lambda self: Cur()
        commit = lambda self: None
        close = lambda self: None

    monkeypatch.setitem(__import__("sys").modules, "pyodbc", types.SimpleNamespace(connect=lambda *a, **k: Conn(), Error=Exception))
    monkeypatch.setattr("config.get_sqlserver_conn_str", lambda: "x")
    return executed


def test_save_with_first_order_and_replace_deletes_before_insert(monkeypatch):
    executed = _fake_sql(monkeypatch)
    rec = run_metrics.Recorder()
    rec.add("silver", "transform", "ok", seconds=1)
    assert rec.save(first_order=3, replace=True) is True
    verbs = [v for v, _ in executed if v in ("DELETE", "INSERT")]
    assert verbs == ["DELETE", "INSERT"]
    assert [p for v, p in executed if v == "DELETE"][0][1] == 3


def test_save_default_does_not_delete(monkeypatch):
    executed = _fake_sql(monkeypatch)
    rec = run_metrics.Recorder()
    rec.add("silver", "transform", "ok", seconds=1)
    rec.save()
    assert not [v for v, _ in executed if v == "DELETE"]


# ------------------------------------------------------------------------------ ingest_files exit code 99
class _Empty:
    def bucket_exists(self, name):
        return True

    def list_objects(self, *a, **k):
        return []


def test_ingest_exits_99_when_nothing_is_new_and_the_flag_is_set(monkeypatch, capsys):
    monkeypatch.setattr(ingest_files, "get_minio_client", lambda: _Empty())
    monkeypatch.setattr(ingest_files, "find_pending", lambda client: ([], []))
    assert ingest_files.main(["--skip-if-nothing-new"]) == ingest_files.EXIT_NOTHING_NEW == 99
    assert ingest_files.main([]) == 0                         # default behaviour is unchanged
    assert ingest_files.main(["--list", "--skip-if-nothing-new"]) == 0


# ------------------------------------------------------------------------------ the DAG (needs Airflow installed)
DAG_FILE = Path(__file__).resolve().parents[1] / "airflow" / "dags" / "job_market_dag.py"


def test_dag_has_one_task_per_stage_in_the_right_order():
    pytest.importorskip("airflow.models")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAG_FILE.parent), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    dag = bag.dags["job_market_daily"]
    assert {t.task_id for t in dag.tasks} == {"scrape_jooble", "browser_scrapers_enabled", "scrape_browser_sites",
                                              "ingest_bronze", "silver", "gold", "load_warehouse"}
    assert set(dag.get_task("ingest_bronze").upstream_task_ids) == {"scrape_jooble", "scrape_browser_sites"}
    assert dag.get_task("silver").upstream_task_ids == {"ingest_bronze"}
    assert dag.get_task("gold").upstream_task_ids == {"silver"}
    assert dag.get_task("load_warehouse").upstream_task_ids == {"gold"}
    for task_id in ("ingest_bronze", "silver", "gold", "load_warehouse"):
        task = dag.get_task(task_id)
        assert task.append_env is True and "JOBMARKET_RUN_ID" in task.env     # no task may lose PATH
        assert "run_stage.py" in task.bash_command
