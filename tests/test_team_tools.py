"""Tests of the setup / update tooling (bootstrap.py, update_all.py, ingest_files.py, setup_lib.py).
Everything runs without MinIO, SQL Server, Docker or Chrome: they are replaced by small fakes."""
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import types
from datetime import date
from pathlib import Path

os.environ.setdefault("MINIO_ROOT_USER", "test")
os.environ.setdefault("MINIO_ROOT_PASSWORD", "test")

import pytest

import bootstrap
import ingest_files
import setup_lib as lib
import update_all

ROOT = Path(__file__).resolve().parent.parent


# ============================================================================== fakes
class FakeObject:
    def __init__(self, name, size):
        self.object_name, self.size = name, size


class FakeMinio:
    """Just enough of the MinIO client for ingest_files / load_json_to_bronze."""

    def __init__(self, objects=None):
        self.objects = dict(objects or {})               # object name -> size
        self.buckets = {"bronze"} if objects else set()

    def bucket_exists(self, name):
        return name in self.buckets

    def make_bucket(self, name):
        self.buckets.add(name)

    def list_objects(self, bucket, prefix="", recursive=False):
        return [FakeObject(n, s) for n, s in sorted(self.objects.items()) if n.startswith(prefix)]

    def fput_object(self, bucket, key, path, content_type=None):
        self.objects[key] = Path(path).stat().st_size

    def remove_object(self, bucket, key):
        self.objects.pop(key, None)


def write_jobs(path: Path, n=3, scraped_at=None, source=None):
    rows = []
    for i in range(n):
        row = {"title": f"Data Analyst {i}", "link": f"https://example.com/{path.stem}/{i}", "company": "Acme"}
        if scraped_at:
            row["scraped_at"] = scraped_at
        if source:
            row["source"] = source
        rows.append(row)
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A throw-away project folder: .env.example, data/, powerbi/ - the real ones are never touched."""
    (tmp_path / "data").mkdir()
    (tmp_path / ".env.example").write_text("MINIO_ENDPOINT=localhost:9000\nMINIO_ROOT_USER=your_user\nMINIO_ROOT_PASSWORD=your_password\n"
                                           "# SQLSERVER_USER=\nSQLSERVER_SERVER=localhost\n", encoding="utf-8")
    tmdl = tmp_path / "powerbi" / "JobMarket.SemanticModel" / "definition" / "expressions.tmdl"
    tmdl.parent.mkdir(parents=True)
    tmdl.write_text('expression ServerName = "localhost" meta [IsParameterQuery=true, Type="Text"]\n\tlineageTag: x\n\n'
                    'expression DatabaseName = "JobMarketDW" meta [IsParameterQuery=true, Type="Text"]\n', encoding="utf-8")
    (tmp_path / "powerbi" / "JobMarket.pbip").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(lib, "ROOT", tmp_path)
    monkeypatch.setattr(lib, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(lib, "ENV_EXAMPLE", tmp_path / ".env.example")
    monkeypatch.setattr(lib, "POWERBI_DIR", tmp_path / "powerbi")
    monkeypatch.setattr(lib, "TMDL_EXPRESSIONS", tmdl)
    monkeypatch.setattr(ingest_files, "DATA_DIR", tmp_path / "data")
    for key in ("SQLSERVER_SERVER", "SQLSERVER_DATABASE", "SQLSERVER_CONN_STR", "SQLSERVER_DRIVER", "SQLSERVER_USER",
                "MINIO_ENDPOINT", "MINIO_SECURE", "JOOBLE_API_KEY", "APIFY_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path


# ============================================================================== setup_lib: .env
def test_parse_env_ignores_comments_and_strips_quotes():
    text = "# comment\nA=1\n  B = two \nC=\"quoted value\"\n#D=4\nexport E='x'\n\nnot a pair\n"
    assert lib.parse_env(text) == {"A": "1", "B": "two", "C": "quoted value", "E": "x"}


def test_set_env_values_replaces_and_appends_but_keeps_everything_else(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# my notes\nMINIO_ROOT_USER=old\nJOOBLE_API_KEY=keep-me\n# SQLSERVER_USER=\n", encoding="utf-8")
    lib.set_env_values(f, {"MINIO_ROOT_USER": "new", "SQLSERVER_SERVER": r".\SQLEXPRESS"})
    lines = f.read_text(encoding="utf-8").splitlines()
    assert "# my notes" in lines and "JOOBLE_API_KEY=keep-me" in lines and "# SQLSERVER_USER=" in lines
    assert "MINIO_ROOT_USER=new" in lines and "MINIO_ROOT_USER=old" not in lines
    assert r"SQLSERVER_SERVER=.\SQLEXPRESS" in lines


def test_dotenv_reads_back_a_windows_instance_name_unchanged(tmp_path):
    from dotenv import dotenv_values

    f = tmp_path / ".env"
    lib.set_env_values(f, {"SQLSERVER_SERVER": r"localhost\SQLEXPRESS", "MINIO_ROOT_PASSWORD": "a-b_c9"})
    values = dotenv_values(f)
    assert values["SQLSERVER_SERVER"] == r"localhost\SQLEXPRESS"
    assert values["MINIO_ROOT_PASSWORD"] == "a-b_c9"


@pytest.mark.parametrize("value,expected", [(None, True), ("", True), ("your_user", True), ("YOUR_PASSWORD", True), ("  ", True),
                                            ("jobmarket", False), ("s3cret", False)])
def test_is_placeholder(value, expected):
    assert lib.is_placeholder(value) is expected


# ============================================================================== setup_lib: network / sql helpers
@pytest.mark.parametrize("text,expected", [
    ("localhost:9000", ("localhost", 9000)), ("http://127.0.0.1:9100/", ("127.0.0.1", 9100)), ("minio.local", ("minio.local", 9000)),
    ("", ("localhost", 9000)), (None, ("localhost", 9000)), ("host:abc", ("host", 9000)),
])
def test_parse_endpoint(text, expected):
    assert lib.parse_endpoint(text) == expected


def test_choose_driver_prefers_18_then_17_and_ignores_the_old_driver():
    assert lib.choose_driver(["SQL Server", "ODBC Driver 17 for SQL Server", "ODBC Driver 18 for SQL Server"]) == "ODBC Driver 18 for SQL Server"
    assert lib.choose_driver(["SQL Server", "ODBC Driver 17 for SQL Server"]) == "ODBC Driver 17 for SQL Server"
    assert lib.choose_driver(["SQL Server", "SQL Server Native Client 11.0"]) is None
    assert lib.choose_driver([]) is None


def test_server_candidates_start_with_the_configured_one_without_duplicates():
    names = lib.server_candidates(r"localhost\SQLEXPRESS")
    assert names[0] == r"localhost\SQLEXPRESS"
    assert len(names) == len(set(names))
    assert "localhost" in names and r"(localdb)\MSSQLLocalDB" in names
    assert lib.server_candidates(None)[0] == "localhost"


def test_server_database_from_connection_string():
    s = "DRIVER={ODBC Driver 18 for SQL Server};SERVER=PC1\\SQL;DATABASE=Jobs;Trusted_Connection=yes;"
    assert lib.server_database_from_conn_str(s) == ("PC1\\SQL", "Jobs")
    assert lib.server_database_from_conn_str("Data Source=db1;Initial Catalog=X") == ("db1", "X")
    assert lib.server_database_from_conn_str("nothing here") == (None, None)


def test_configured_server_database_defaults_and_overrides():
    assert lib.configured_server_database({}) == ("localhost", "JobMarketDW")
    assert lib.configured_server_database({"SQLSERVER_SERVER": "pc", "SQLSERVER_DATABASE": "D"}) == ("pc", "D")
    assert lib.configured_server_database({"SQLSERVER_CONN_STR": "SERVER=a;DATABASE=b;", "SQLSERVER_SERVER": "ignored"}) == ("a", "b")


def test_http_ok_and_minio_alive_against_a_local_server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/minio/health/live" else 404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert lib.minio_alive("127.0.0.1", port)
        assert not lib.http_ok(f"http://127.0.0.1:{port}/nothing")
        assert lib.tcp_open("127.0.0.1", port)
    finally:
        server.shutdown()
        server.server_close()
    assert not lib.tcp_open("127.0.0.1", port)
    assert not lib.minio_alive("127.0.0.1", port)


def test_child_env_limits_blas_threads_and_keeps_extras(monkeypatch):
    monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
    env = lib.child_env({"WUZZUF_MODE": "all"})
    assert env["OPENBLAS_NUM_THREADS"] == "1" and env["WUZZUF_MODE"] == "all"
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "4")
    assert lib.child_env()["OPENBLAS_NUM_THREADS"] == "4"            # an explicit choice of the user wins


# ============================================================================== setup_lib: Power BI parameters
def test_patch_pbip_parameters_is_exact_and_idempotent(project):
    assert lib.read_pbip_parameters() == {"ServerName": "localhost", "DatabaseName": "JobMarketDW"}
    assert lib.patch_pbip_parameters(r"PC-1\SQLEXPRESS", "MyDW") == "updated"
    assert lib.read_pbip_parameters() == {"ServerName": r"PC-1\SQLEXPRESS", "DatabaseName": "MyDW"}
    text = lib.TMDL_EXPRESSIONS.read_text(encoding="utf-8")
    assert 'expression ServerName = "PC-1\\SQLEXPRESS" meta [IsParameterQuery=true' in text        # the backslash survives
    assert "lineageTag: x" in text                                                                # the rest of the file is untouched
    assert lib.patch_pbip_parameters(r"PC-1\SQLEXPRESS", "MyDW") == "unchanged"


def test_patch_pbip_parameters_escapes_quotes_like_m_does(project):
    lib.patch_pbip_parameters('we"ird', "db")
    assert 'expression ServerName = "we""ird"' in lib.TMDL_EXPRESSIONS.read_text(encoding="utf-8")
    assert lib.read_pbip_parameters()["ServerName"] == 'we"ird'


def test_patch_pbip_parameters_without_a_project(tmp_path):
    assert lib.patch_pbip_parameters("a", "b", tmp_path / "nope.tmdl") == "missing"
    assert lib.read_pbip_parameters(tmp_path / "nope.tmdl") == {}


def test_the_real_power_bi_project_has_the_two_parameters_if_it_is_shipped():
    tmdl = ROOT / "powerbi" / "JobMarket.SemanticModel" / "definition" / "expressions.tmdl"
    if not tmdl.exists():
        pytest.skip("this copy has no powerbi folder")
    assert set(lib.read_pbip_parameters(tmdl)) == {"ServerName", "DatabaseName"}


# ============================================================================== ingest_files
def test_read_jobs_accepts_job_files_only(tmp_path):
    good = write_jobs(tmp_path / "a.json")
    assert len(ingest_files.read_jobs(good)) == 3
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "other.json").write_text(json.dumps({"keyword": "x", "maxItems": 5}), encoding="utf-8")
    (tmp_path / "empty.json").write_text("[]", encoding="utf-8")
    assert ingest_files.read_jobs(tmp_path / "broken.json") is None
    assert ingest_files.read_jobs(tmp_path / "other.json") is None
    assert ingest_files.read_jobs(tmp_path / "empty.json") is None
    assert ingest_files.read_jobs(tmp_path / "missing.json") is None


def test_bronze_date_rules_in_order(tmp_path):
    undated = write_jobs(tmp_path / "wuzzuf_jobs_1.json")
    jobs = ingest_files.read_jobs(undated)
    assert ingest_files.bronze_date_for(undated, jobs, {"wuzzuf_jobs_1.json": "2026-11-02"}) == date(2026, 11, 2)      # 1 override
    stamped = write_jobs(tmp_path / "x.json", scraped_at="2026-11-27T09:00:00+00:00")
    assert ingest_files.bronze_date_for(stamped, ingest_files.read_jobs(stamped), {}) == date(2026, 11, 27)              # 2 scraped_at
    named = write_jobs(tmp_path / "wuzzuf_scrape_2026-11-26_2131.json")
    assert ingest_files.bronze_date_for(named, ingest_files.read_jobs(named), {}) == date(2026, 11, 26)                  # 3 file name
    os.utime(undated, (1_700_000_000, 1_700_000_000))
    assert ingest_files.bronze_date_for(undated, jobs, {}) == date.fromtimestamp(1_700_000_000)                          # 4 modified date
    assert ingest_files.bronze_date_for(undated, jobs, {"wuzzuf_jobs_1.json": "not a date"}) == date.fromtimestamp(1_700_000_000)


def test_find_pending_new_changed_unchanged_and_ignored(project):
    data = project / "data"
    a = write_jobs(data / "wuzzuf_scrape_2026-11-26_2131.json", 4, "2026-11-26T10:00:00+00:00")
    b = write_jobs(data / "jooble_2026-11-27_0905.json", 5, "2026-11-27T10:00:00+00:00")
    c = write_jobs(data / "bayt_2026-11-27_0928.json", 2, "2026-11-27T11:00:00+00:00")
    (data / "bayt_input.json").write_text(json.dumps({"keyword": "x"}), encoding="utf-8")
    (data / "ingest_dates.json").write_text(json.dumps({"_comment": "x"}), encoding="utf-8")
    client = FakeMinio({
        "wuzzuf/ingestion_date=2026-11-26/wuzzuf_scrape_2026-11-26_2131.json": a.stat().st_size,        # same size -> loaded already
        "wuzzuf/ingestion_date=2026-11-27/jooble_2026-11-27_0905.json": b.stat().st_size + 10,          # other size -> changed
    })
    pending, ignored = ingest_files.find_pending(client, data)
    assert {p.path.name: p.reason for p in pending} == {"jooble_2026-11-27_0905.json": "changed", "bayt_2026-11-27_0928.json": "new"}
    assert [p.name for p in ignored] == ["bayt_input.json"]
    assert {p.path.name: p.records for p in pending}["bayt_2026-11-27_0928.json"] == 2


def test_find_pending_with_an_empty_lake_lists_every_job_file(project):
    data = project / "data"
    for i in range(3):
        write_jobs(data / f"f{i}.json", 2)
    pending, ignored = ingest_files.find_pending(FakeMinio(), data)
    assert len(pending) == 3 and not ignored


def test_load_pending_uploads_under_the_day_and_replaces_older_copies(project, monkeypatch):
    import load_json_to_bronze

    data = project / "data"
    f = write_jobs(data / "wuzzuf_jobs_1.json", 3)
    (data / "ingest_dates.json").write_text(json.dumps({"wuzzuf_jobs_1.json": "2026-11-02"}), encoding="utf-8")
    client = FakeMinio({"wuzzuf/ingestion_date=2026-11-20/wuzzuf_jobs_1.json": 1})          # an older copy under another day
    monkeypatch.setattr(load_json_to_bronze, "get_minio_client", lambda: client)
    pending, _ = ingest_files.find_pending(client, data)
    assert [p.reason for p in pending] == ["changed"]
    assert ingest_files.load_pending(pending) == []
    assert list(client.objects) == ["wuzzuf/ingestion_date=2026-11-02/wuzzuf_jobs_1.json"]
    assert client.objects["wuzzuf/ingestion_date=2026-11-02/wuzzuf_jobs_1.json"] == f.stat().st_size
    assert ingest_files.find_pending(client, data)[0] == []                                  # nothing pending any more


def test_load_pending_reports_a_failing_file_and_continues(project, monkeypatch):
    import load_json_to_bronze

    data = project / "data"
    for name in ("a.json", "b.json"):
        write_jobs(data / name, 1)
    client = FakeMinio()
    real = load_json_to_bronze.main

    def flaky(path, day=None, replace=False):
        if path.endswith("a.json"):
            raise OSError("disk full")
        return real(path, day, replace)

    monkeypatch.setattr(load_json_to_bronze, "get_minio_client", lambda: client)
    monkeypatch.setattr(load_json_to_bronze, "main", flaky)
    pending, _ = ingest_files.find_pending(client, data)
    failed = ingest_files.load_pending(pending)
    assert [f.path.name for f in failed] == ["a.json"]
    assert any(k.endswith("/b.json") for k in client.objects)


def test_shipped_ingest_dates_file_is_valid_json_with_real_dates():
    f = ROOT / "data" / ingest_files.OVERRIDES_FILE
    if not f.exists():
        pytest.skip("no overrides file in this copy")
    raw = json.loads(f.read_text(encoding="utf-8"))
    for name, day in raw.items():
        if not name.startswith("_"):
            date.fromisoformat(day)


# ============================================================================== update_all
def parse(*argv):
    return update_all.parse_args(list(argv))


def test_resolve_sources_default_bayt_and_errors():
    assert update_all.resolve_sources(parse()) == ["wuzzuf", "jooble", "forasna"]
    assert update_all.resolve_sources(parse("--with-bayt")) == ["wuzzuf", "jooble", "forasna", "bayt"]
    assert update_all.resolve_sources(parse("--sources", "forasna, Wuzzuf,forasna")) == ["forasna", "wuzzuf"]
    assert update_all.resolve_sources(parse("--sources", "bayt", "--with-bayt")) == ["bayt"]
    with pytest.raises(SystemExit):
        update_all.resolve_sources(parse("--sources", "wuzzuf,indeed"))


def test_source_env_gives_wuzzuf_a_fresh_file_and_the_broad_switches():
    env = update_all.source_env(update_all.SOURCES["wuzzuf"], broad=False)
    assert Path(env["WUZZUF_OUTPUT"]).name.startswith("wuzzuf_scrape_") and "WUZZUF_MODE" not in env
    assert update_all.source_env(update_all.SOURCES["wuzzuf"], broad=True)["WUZZUF_MODE"] == "all"
    assert update_all.source_env(update_all.SOURCES["jooble"], broad=True) == {"JOOBLE_BROAD": "true", "JOOBLE_LOCATION": "Egypt"}
    assert update_all.source_env(update_all.SOURCES["jooble"], broad=False) == {}
    assert update_all.source_env(update_all.SOURCES["forasna"], broad=True) == {}


class Disk:
    """A fake data/ folder for scrape_all: scrapers 'write' files into it."""

    def __init__(self):
        self.files = {"old.json"}
        self.calls = []

    def run(self, source, env):
        self.calls.append(source.name)
        behaviour = self.behaviour.get(source.name, ("ok", []))
        kind, new = behaviour
        self.files.update(new)
        if kind == "stop":
            raise update_all.StopScraping
        return 0 if kind == "ok" else 1

    def listing(self):
        return set(self.files)


def test_one_failing_site_never_stops_the_others(project, monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "k")
    disk = Disk()
    disk.behaviour = {"wuzzuf": ("ok", ["w.json"]), "jooble": ("fail", ["j_partial.json"]), "forasna": ("ok", ["f.json"])}
    out = update_all.scrape_all(["wuzzuf", "jooble", "forasna"], False, run=disk.run, list_files=disk.listing)
    assert disk.calls == ["wuzzuf", "jooble", "forasna"]
    assert [(o.name, o.status) for o in out] == [("wuzzuf", "ok"), ("jooble", "failed"), ("forasna", "ok")]
    assert out[1].files == ["j_partial.json"]                         # what a failed scraper saved is still kept and loaded later


def test_a_site_without_its_key_is_skipped_not_failed(project):
    disk = Disk()
    disk.behaviour = {}
    out = update_all.scrape_all(["jooble", "bayt", "forasna"], False, run=disk.run, list_files=disk.listing)
    assert disk.calls == ["forasna"]
    assert [(o.name, o.status) for o in out] == [("jooble", "skipped"), ("bayt", "skipped"), ("forasna", "ok")]


def test_ctrl_c_stops_scraping_but_keeps_the_files(project, monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "k")
    disk = Disk()
    disk.behaviour = {"wuzzuf": ("stop", ["w_partial.json"])}
    out = update_all.scrape_all(["wuzzuf", "jooble", "forasna"], False, run=disk.run, list_files=disk.listing)
    assert disk.calls == ["wuzzuf"]                                    # nothing after the stop
    assert out[0].status == "stopped" and out[0].files == ["w_partial.json"]


def test_run_pipeline_runs_three_steps_and_stops_at_the_first_failure(monkeypatch):
    ran = []

    def fake(script, *args, env=None):
        ran.append(script)
        return 1 if script == "gold.py" else 0

    monkeypatch.setattr(lib, "run_script", fake)
    assert update_all.run_pipeline() is False
    assert ran == ["silver.py", "gold.py"]                              # loadWH.py (the only step that writes SQL Server) never ran
    ran.clear()
    monkeypatch.setattr(lib, "run_script", lambda s, *a, env=None: ran.append(s) or 0)
    assert update_all.run_pipeline() is True
    assert ran == ["silver.py", "gold.py", "loadWH.py"]


def test_load_and_rebuild_decisions(project, monkeypatch):
    import config
    import load_json_to_bronze

    client = FakeMinio()
    monkeypatch.setattr(config, "get_minio_client", lambda: client)
    monkeypatch.setattr(load_json_to_bronze, "get_minio_client", lambda: client)
    monkeypatch.setattr(ingest_files, "get_minio_client", lambda: client)
    steps = []
    monkeypatch.setattr(update_all, "run_pipeline", lambda recorder=None: steps.append("pipeline") or True)

    # a new file: loaded, then the pipeline runs
    write_jobs(project / "data" / "a.json", 2, "2026-11-28T10:00:00+00:00")
    assert update_all.load_and_rebuild(False) is True and steps == ["pipeline"]
    assert any(k.endswith("/a.json") for k in client.objects)
    # nothing new: no pipeline unless forced
    steps.clear()
    assert update_all.load_and_rebuild(False) is True and steps == []
    assert update_all.load_and_rebuild(True) is True and steps == ["pipeline"]


def test_main_exit_codes_and_modes(monkeypatch):
    calls = []
    monkeypatch.setattr(update_all, "preflight", lambda: calls.append("preflight") or True)
    monkeypatch.setattr(update_all, "scrape_all", lambda names, broad, **k: calls.append(("scrape", names, broad)) or [])
    monkeypatch.setattr(update_all, "load_and_rebuild", lambda force, recorder=None: calls.append(("load", force)) or True)
    monkeypatch.setattr(lib, "warehouse_summary", lambda: None)
    assert update_all.main(["--sources", "forasna", "--broad"]) == 0
    assert calls == ["preflight", ("scrape", ["forasna"], True), ("load", False)]
    calls.clear()
    assert update_all.main(["--skip-scrape", "--rebuild"]) == 0
    assert calls == ["preflight", ("load", True)]
    calls.clear()
    assert update_all.main(["--scrape-only"]) == 0
    assert calls == [("scrape", ["wuzzuf", "jooble", "forasna"], False)]   # --scrape-only needs neither MinIO nor SQL Server
    monkeypatch.setattr(update_all, "load_and_rebuild", lambda force: False)
    assert update_all.main(["--skip-scrape"]) == 1                      # the warehouse step failed -> non-zero exit code
    monkeypatch.setattr(update_all, "load_and_rebuild", lambda force: (_ for _ in ()).throw(RuntimeError("MinIO down")))
    assert update_all.main(["--skip-scrape"]) == 1


# ============================================================================== bootstrap
def test_required_modules_match_requirements_txt():
    packages = {re.split(r"[<>=!~\[ ]", line.strip(), maxsplit=1)[0].lower() for line in (ROOT / "requirements.txt").read_text().splitlines()
                if line.strip() and not line.startswith(("#", "-"))}
    assert {p.lower() for p in bootstrap.REQUIRED_MODULES.values()} == packages


def args(*argv):
    return bootstrap.parse_args(list(argv))


def test_step_python_reports_an_installed_package_that_cannot_start(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "missing_modules", lambda: [])
    real = bootstrap.importlib.import_module

    def broken(name, *a, **k):
        if name == "pyodbc":
            raise ImportError("libodbc.so.2: cannot open shared object file")
        return real(name, *a, **k)

    monkeypatch.setattr(bootstrap.importlib, "import_module", broken)
    assert bootstrap.step_python(args("--check")) is False
    out = capsys.readouterr().out
    assert "pyodbc" in out and "cannot start" in out and "force-reinstall" in out


def test_step_python_is_happy_when_everything_imports(monkeypatch):
    monkeypatch.setattr(bootstrap, "missing_modules", lambda: [])
    monkeypatch.setattr(bootstrap, "import_errors", lambda: {})
    assert bootstrap.step_python(args("--check")) is True


def test_step_python_installs_what_is_missing(monkeypatch):
    state = {"missing": ["minio"], "pip": 0}
    monkeypatch.setattr(bootstrap, "missing_modules", lambda: state["missing"])
    monkeypatch.setattr(bootstrap, "import_errors", lambda: {})
    monkeypatch.setattr(bootstrap, "pip_install", lambda python: state.__setitem__("pip", state["pip"] + 1) or 0)
    assert bootstrap.step_python(args("--check")) is False          # --check never installs
    assert state["pip"] == 0
    assert bootstrap.step_python(args()) is True
    assert state["pip"] == 1
    monkeypatch.setattr(bootstrap, "pip_install", lambda python: 1)
    assert bootstrap.step_python(args()) is False


def test_step_env_creates_env_with_generated_minio_credentials_once(project):
    assert bootstrap.step_env(args()) is True
    values = lib.read_env()
    assert values["MINIO_ROOT_USER"] == "jobmarket" and len(values["MINIO_ROOT_PASSWORD"]) >= 12
    assert not lib.is_placeholder(values["MINIO_ROOT_PASSWORD"])
    first = values["MINIO_ROOT_PASSWORD"]
    assert bootstrap.step_env(args()) is True                         # running setup again keeps the same password
    assert lib.read_env()["MINIO_ROOT_PASSWORD"] == first
    assert "SQLSERVER_SERVER=localhost" in (project / ".env").read_text(encoding="utf-8")


def test_step_env_keeps_the_users_own_values(project):
    (project / ".env").write_text("MINIO_ROOT_USER=me\nMINIO_ROOT_PASSWORD=my-own-pass\nJOOBLE_API_KEY=abc\n", encoding="utf-8")
    assert bootstrap.step_env(args()) is True
    assert (project / ".env").read_text(encoding="utf-8") == "MINIO_ROOT_USER=me\nMINIO_ROOT_PASSWORD=my-own-pass\nJOOBLE_API_KEY=abc\n"


def test_check_mode_never_writes(project):
    assert bootstrap.step_env(args("--check")) is False               # no .env and --check: reported, not created
    assert not (project / ".env").exists()
    (project / ".env").write_text("MINIO_ROOT_USER=your_user\nMINIO_ROOT_PASSWORD=your_password\n", encoding="utf-8")
    before = (project / ".env").read_text(encoding="utf-8")
    assert bootstrap.step_env(args("--check")) is True
    assert (project / ".env").read_text(encoding="utf-8") == before


def test_step_env_without_example_fails_clearly(project):
    (project / ".env.example").unlink()
    assert bootstrap.step_env(args()) is False


def fake_pyodbc(monkeypatch, drivers=(), behaviour=None):
    """A stand-in for pyodbc: `behaviour(conn_str)` raises or returns."""
    module = types.ModuleType("pyodbc")

    class Error(Exception):
        pass

    class Conn:
        def close(self):
            pass

    def connect(conn_str, timeout=0, **kw):
        module.attempts.append(conn_str)
        if behaviour:
            behaviour(conn_str, Error)
        return Conn()

    module.Error, module.connect, module.drivers, module.attempts = Error, connect, (lambda: list(drivers)), []
    monkeypatch.setitem(sys.modules, "pyodbc", module)
    return module


def test_step_driver_switches_to_an_installed_driver(project, monkeypatch):
    fake_pyodbc(monkeypatch, drivers=["ODBC Driver 17 for SQL Server"])
    assert bootstrap.step_driver(args()) is True
    assert lib.read_env()["SQLSERVER_DRIVER"] == "ODBC Driver 17 for SQL Server"
    monkeypatch.delenv("SQLSERVER_DRIVER")


def test_step_driver_fails_with_a_download_hint_when_none_is_installed(project, monkeypatch, capsys):
    fake_pyodbc(monkeypatch, drivers=["SQL Server"])
    assert bootstrap.step_driver(args()) is False
    assert lib.ODBC_DOWNLOAD in capsys.readouterr().out


def test_step_driver_is_happy_with_driver_18(project, monkeypatch):
    fake_pyodbc(monkeypatch, drivers=["ODBC Driver 18 for SQL Server"])
    assert bootstrap.step_driver(args()) is True
    assert not (project / ".env").exists()                             # nothing needed to be written


def test_step_sql_finds_the_instance_that_answers_and_saves_it(project, monkeypatch):
    (project / ".env").write_text("SQLSERVER_SERVER=localhost\n", encoding="utf-8")
    monkeypatch.setenv("SQLSERVER_SERVER", "localhost")

    def behaviour(conn_str, Error):
        if "SERVER=.\\SQLEXPRESS;" not in conn_str:
            raise Error("08001 server not found")

    module = fake_pyodbc(monkeypatch, behaviour=behaviour)
    assert bootstrap.step_sql(args()) is True
    assert lib.read_env()["SQLSERVER_SERVER"] == r".\SQLEXPRESS"
    assert os.environ["SQLSERVER_SERVER"] == r".\SQLEXPRESS"
    assert len(module.attempts) == 2                                    # localhost failed, .\SQLEXPRESS answered
    assert all("DATABASE=master" in a for a in module.attempts)         # the database may not exist yet
    monkeypatch.delenv("SQLSERVER_SERVER")


def test_step_sql_check_mode_does_not_rewrite_env(project, monkeypatch):
    (project / ".env").write_text("SQLSERVER_SERVER=localhost\n", encoding="utf-8")
    monkeypatch.setenv("SQLSERVER_SERVER", "localhost")
    fake_pyodbc(monkeypatch, behaviour=lambda c, Error: (_ for _ in ()).throw(Error("nope")) if "SERVER=.\\SQLEXPRESS;" not in c else None)
    assert bootstrap.step_sql(args("--check")) is True
    assert lib.read_env()["SQLSERVER_SERVER"] == "localhost"
    assert os.environ["SQLSERVER_SERVER"] == "localhost"


def test_step_sql_login_failure_stops_the_search_and_explains(project, monkeypatch, capsys):
    monkeypatch.setenv("SQLSERVER_SERVER", "localhost")

    def behaviour(conn_str, Error):
        raise Error("28000 Login failed for user 'PC\\me'")

    module = fake_pyodbc(monkeypatch, behaviour=behaviour)
    assert bootstrap.step_sql(args()) is False
    assert len(module.attempts) == 1                                    # the server is there, other names would not help
    assert "Logins" in capsys.readouterr().out


def test_step_sql_failure_lists_what_to_do(project, monkeypatch, capsys):
    monkeypatch.setenv("SQLSERVER_SERVER", "localhost")
    module = fake_pyodbc(monkeypatch, behaviour=lambda c, Error: (_ for _ in ()).throw(Error("08001 cannot open")))
    assert bootstrap.step_sql(args()) is False
    out = capsys.readouterr().out
    assert "SQLEXPRESS" in out and len(module.attempts) == len(lib.server_candidates("localhost"))
    assert os.environ["SQLSERVER_SERVER"] == "localhost"                # the configured name is restored


def test_step_sql_uses_a_full_connection_string_as_it_is(project, monkeypatch):
    monkeypatch.setenv("SQLSERVER_CONN_STR", "DRIVER={X};SERVER=db1;DATABASE=D;Trusted_Connection=yes;")
    module = fake_pyodbc(monkeypatch)
    assert bootstrap.step_sql(args()) is True
    assert len(module.attempts) == 1 and "SERVER=db1" in module.attempts[0]


class FakeBuckets:
    def __init__(self, error=None):
        self.error = error

    def list_buckets(self):
        if self.error:
            raise self.error
        return [types.SimpleNamespace(name="bronze")]


def patch_minio(monkeypatch, client):
    import config

    monkeypatch.setattr(config, "get_minio_client", lambda: client)


def test_step_minio_running_and_credentials_ok(project, monkeypatch):
    patch_minio(monkeypatch, FakeBuckets())
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: True)
    assert bootstrap.step_minio(args()) is True


def test_step_minio_starts_docker_when_it_is_not_running(project, monkeypatch):
    patch_minio(monkeypatch, FakeBuckets())
    state = {"up": False, "started": None}
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: state["up"])
    monkeypatch.setattr(lib, "tcp_open", lambda h, p, timeout=2: False)
    monkeypatch.setattr(lib, "docker_ready", lambda: True)

    def start(root, port):
        state["up"], state["started"] = True, port
        return "started MinIO with docker compose"

    monkeypatch.setattr(lib, "start_minio_container", start)
    monkeypatch.setattr(bootstrap.time, "sleep", lambda s: None)
    monkeypatch.setenv("MINIO_ENDPOINT", "localhost:9100")
    assert bootstrap.step_minio(args()) is True
    assert state["started"] == 9100                                     # the port of .env is the port the container gets


def test_step_minio_without_docker_or_with_no_docker_flag_explains(project, monkeypatch, capsys):
    patch_minio(monkeypatch, FakeBuckets())
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: False)
    monkeypatch.setattr(lib, "tcp_open", lambda h, p, timeout=2: False)
    monkeypatch.setattr(lib, "docker_ready", lambda: False)
    assert bootstrap.step_minio(args()) is False
    assert "Docker" in capsys.readouterr().out
    assert bootstrap.step_minio(args("--no-docker")) is False
    assert bootstrap.step_minio(args("--check")) is False


def test_step_minio_port_taken_by_something_else(project, monkeypatch, capsys):
    patch_minio(monkeypatch, FakeBuckets())
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: False)
    monkeypatch.setattr(lib, "tcp_open", lambda h, p, timeout=2: True)
    assert bootstrap.step_minio(args()) is False
    assert "not MinIO" in capsys.readouterr().out


def test_step_minio_wrong_credentials_gets_a_clear_message(project, monkeypatch, capsys):
    error = Exception("The Access Key Id you provided does not exist")
    error.code = "InvalidAccessKeyId"
    patch_minio(monkeypatch, FakeBuckets(error))
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: True)
    assert bootstrap.step_minio(args()) is False
    assert "refused the user / password" in capsys.readouterr().out


def test_step_minio_remote_endpoint_is_tested_never_started(project, monkeypatch):
    patch_minio(monkeypatch, FakeBuckets())
    monkeypatch.setenv("MINIO_ENDPOINT", "lake.example.org:9000")
    monkeypatch.setattr(lib, "start_minio_container", lambda *a: pytest.fail("must not start docker for a remote endpoint"))
    assert bootstrap.step_minio(args()) is True


def test_step_powerbi_points_the_report_at_the_configured_server(project, monkeypatch):
    monkeypatch.setenv("SQLSERVER_SERVER", r"PC\SQL2022")
    monkeypatch.setenv("SQLSERVER_DATABASE", "JobsDW")
    assert bootstrap.step_powerbi(args("--check")) is True
    assert lib.read_pbip_parameters()["ServerName"] == "localhost"       # --check changes nothing
    assert bootstrap.step_powerbi(args()) is True
    assert lib.read_pbip_parameters() == {"ServerName": r"PC\SQL2022", "DatabaseName": "JobsDW"}


def test_step_powerbi_without_the_folder_is_only_a_warning(project, monkeypatch):
    (project / "powerbi" / "JobMarket.pbip").unlink()
    assert bootstrap.step_powerbi(args()) is True


def test_step_data_with_an_empty_data_folder_is_fine(project):
    assert bootstrap.step_data(args(), ready=False) is True


def test_step_data_waits_when_minio_or_sql_are_not_ready(project):
    write_jobs(project / "data" / "a.json")
    assert bootstrap.step_data(args(), ready=False) is False


def test_step_data_forces_the_pipeline_when_the_warehouse_is_empty(project, monkeypatch):
    write_jobs(project / "data" / "a.json")
    seen = []
    monkeypatch.setattr(update_all, "load_and_rebuild", lambda force: seen.append(force) or True)
    monkeypatch.setattr(lib, "warehouse_summary", lambda: {"jobs": 0, "tech": 0, "employers": 0, "skills": 0, "sources": [], "last_seen": None, "last_posted": None})
    assert bootstrap.step_data(args(), ready=True) is True
    monkeypatch.setattr(lib, "warehouse_summary", lambda: {"jobs": 5, "tech": 1, "employers": 2, "skills": 3, "sources": [("wuzzuf", 5)], "last_seen": None, "last_posted": None})
    assert bootstrap.step_data(args(), ready=True) is True
    assert bootstrap.step_data(args("--rebuild"), ready=True) is True
    assert seen == [True, False, True]


def test_main_check_reports_failures_with_exit_code_1(project, monkeypatch):
    names = ["step_python", "step_env", "step_driver", "step_minio", "step_sql", "step_warehouse", "step_data", "step_powerbi"]
    for name in names:
        monkeypatch.setattr(bootstrap, name, lambda *a, **k: True)
    assert bootstrap.main(["--check"]) == 0
    monkeypatch.setattr(bootstrap, "step_minio", lambda *a, **k: False)
    assert bootstrap.main(["--check"]) == 1


def test_main_stops_early_when_the_packages_cannot_be_installed(project, monkeypatch):
    monkeypatch.setattr(bootstrap, "ensure_venv", lambda a: None)
    monkeypatch.setattr(bootstrap, "step_python", lambda a: False)
    monkeypatch.setattr(bootstrap, "step_env", lambda a: pytest.fail("must stop before the next step"))
    assert bootstrap.main([]) == 1


def test_ensure_venv_is_skipped_inside_a_venv_or_with_no_venv(monkeypatch):
    assert bootstrap.ensure_venv(args("--no-venv")) is None
    monkeypatch.setenv("JOBMARKET_IN_VENV", "1")
    assert bootstrap.ensure_venv(args()) is None


def test_venv_python_path_per_platform(tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap.os, "name", "nt")
    assert bootstrap.venv_python(tmp_path).parts[-3:] == (".venv", "Scripts", "python.exe")
    monkeypatch.setattr(bootstrap.os, "name", "posix")
    assert bootstrap.venv_python(tmp_path).parts[-3:] == (".venv", "bin", "python")


# ============================================================================== the files that ship
@pytest.mark.parametrize("name", ["setup_lib.py", "bootstrap.py", "update_all.py", "ingest_files.py", "make_share_zip.py"])
def test_console_output_is_ascii_only(name):
    text = (ROOT / "src" / name).read_text(encoding="utf-8")
    assert all(ord(ch) < 128 for ch in text), [ch for ch in text if ord(ch) >= 128][:5]


@pytest.mark.parametrize("script", ["bootstrap.py", "update_all.py", "ingest_files.py", "make_share_zip.py"])
def test_scripts_start_and_print_help(script):
    result = subprocess.run([sys.executable, str(ROOT / "src" / script), "--help"], capture_output=True, text=True, timeout=120,
                            env={**os.environ, "MINIO_ROOT_USER": "x", "MINIO_ROOT_PASSWORD": "y"})
    assert result.returncode == 0, result.stderr
    assert "usage" in result.stdout.lower()


def test_windows_launchers_exist_and_use_crlf_line_endings():
    for name in ("setup.cmd", "update.cmd", "check.cmd", "share.cmd"):
        f = ROOT / name
        if not f.exists():
            pytest.skip("launchers are not part of this copy")
        raw = f.read_bytes()
        assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""), name
        assert all(b < 128 for b in raw), name


def test_docker_compose_and_env_example_agree():
    compose = ROOT / "docker-compose.yml"
    if not compose.exists():
        pytest.skip("no compose file in this copy")
    text = compose.read_text(encoding="utf-8")
    example = lib.parse_env((ROOT / ".env.example").read_text(encoding="utf-8"))
    assert "MINIO_ROOT_USER" in text and "MINIO_ROOT_PASSWORD" in text
    assert "127.0.0.1:${MINIO_PORT:-9000}:9000" in text                  # only this PC can reach the lake
    assert lib.is_placeholder(example["MINIO_ROOT_USER"]) and lib.is_placeholder(example["MINIO_ROOT_PASSWORD"])   # no secret ships


def test_no_secret_looks_real_in_the_shipped_files():
    secret = re.compile(r"(?i)(apify_api_[A-Za-z0-9]{10,}|JOOBLE_API_KEY\s*=\s*[0-9a-f]{8}-[0-9a-f]{4})")
    for path in list(ROOT.glob("*.md")) + list(ROOT.glob(".env*")) + list((ROOT / "src").glob("*.py")) + list(ROOT.glob("*.yml")):
        if path.name == ".env":
            continue
        assert not secret.search(path.read_text(encoding="utf-8", errors="ignore")), path.name


# ============================================================================== make_share_zip
import zipfile  # noqa: E402

import make_share_zip  # noqa: E402


def make_project(root: Path) -> Path:
    (root / "src").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "powerbi" / "JobMarket.Report" / ".pbi").mkdir(parents=True)
    (root / ".venv" / "Lib").mkdir(parents=True)
    (root / "src" / "__pycache__").mkdir()
    files = {
        "README.md": "hello", ".env.example": "MINIO_ROOT_PASSWORD=your_password\n", "src/app.py": "print(1)\n",
        "src/__pycache__/app.cpython-313.pyc": "x", ".venv/Lib/site.py": "x", "data/a.json": "[]", "data/ingest_dates.json": "{}",
        "powerbi/JobMarket.pbip": "{}", "powerbi/JobMarket.Report/.pbi/localSettings.json": "{}", "powerbi/Report.pbix": "binary",
        "pipeline.log": "log", ".env.local": "JOOBLE_API_KEY=other-secret-value",
    }
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8")
    (root / ".env").write_text("JOOBLE_API_KEY=abcd1234-secret-key\nAPIFY_TOKEN=apify_api_XYZ987654\nMINIO_ROOT_USER=jobmarket\n"
                               "MINIO_ROOT_PASSWORD=your_password\nSQLSERVER_CONN_STR=DRIVER={X};SERVER=s;PWD=sqlpass-123;\n", encoding="utf-8")
    return root


def names_in(zip_path: Path) -> set[str]:
    with zipfile.ZipFile(zip_path) as z:
        return set(z.namelist())


def test_zip_leaves_out_secrets_caches_and_machine_files(tmp_path):
    root = make_project(tmp_path / "proj")
    out = tmp_path / "share.zip"
    assert make_share_zip.build_zip(root, out) == 0
    assert names_in(out) == {"proj/README.md", "proj/.env.example", "proj/src/app.py", "proj/data/a.json", "proj/data/ingest_dates.json",
                             "proj/powerbi/JobMarket.pbip"}


def test_zip_options_for_data_and_pbix(tmp_path):
    root = make_project(tmp_path / "proj")
    out = tmp_path / "s.zip"
    assert make_share_zip.build_zip(root, out, with_data=False, with_pbix=True) == 0
    names = names_in(out)
    assert "proj/data/a.json" not in names and "proj/data/ingest_dates.json" in names and "proj/powerbi/Report.pbix" in names


def test_zip_is_refused_when_a_secret_from_env_is_inside_a_shared_file(tmp_path, capsys):
    root = make_project(tmp_path / "proj")
    (root / "src" / "app.py").write_text("KEY = 'abcd1234-secret-key'\n", encoding="utf-8")
    out = tmp_path / "share.zip"
    assert make_share_zip.build_zip(root, out) == 1
    assert not out.exists()
    shown = capsys.readouterr().out
    assert "app.py" in shown and "abcd1234-secret-key" not in shown          # the file is named, the secret is not printed in full


@pytest.mark.parametrize("planted", ["apify_api_XYZ987654", "sqlpass-123"])
def test_every_kind_of_secret_is_detected(tmp_path, planted):
    root = make_project(tmp_path / "proj")
    (root / "README.md").write_text(f"my token is {planted}", encoding="utf-8")
    assert make_share_zip.build_zip(root, tmp_path / "x.zip") == 1


def test_placeholders_and_short_values_are_not_treated_as_secrets(tmp_path):
    env = tmp_path / ".env"
    env.write_text("MINIO_ROOT_PASSWORD=your_password\nJOOBLE_API_KEY=\nAPIFY_TOKEN=abc\nMINIO_ROOT_USER=jobmarket\n", encoding="utf-8")
    assert make_share_zip.secret_values(env) == []
    assert make_share_zip.secret_values(tmp_path / "missing.env") == []


def test_the_zip_does_not_contain_itself(tmp_path):
    root = make_project(tmp_path / "proj")
    out = root / "inside.zip"                                                  # output inside the project folder
    assert make_share_zip.build_zip(root, out) == 0
    assert "proj/inside.zip" not in names_in(out)


# ============================================================================== run_source (real subprocesses, stub scrapers)
def test_run_source_returns_the_exit_code_of_the_script(tmp_path, monkeypatch):
    (tmp_path / "stub_ok.py").write_text("import os, sys; open(os.environ['STUB_OUT'], 'w').write('x'); sys.exit(0)\n", encoding="utf-8")
    (tmp_path / "stub_bad.py").write_text("import sys; sys.exit(3)\n", encoding="utf-8")
    monkeypatch.setattr(lib, "SRC_DIR", tmp_path)
    monkeypatch.setattr(lib, "ROOT", tmp_path)
    out = tmp_path / "made.txt"
    assert update_all.run_source(update_all.Source("a", "stub_ok.py", None, "a"), {"STUB_OUT": str(out)}) == 0
    assert out.read_text() == "x"
    assert update_all.run_source(update_all.Source("b", "stub_bad.py", None, "b"), {}) == 3


def test_ctrl_c_during_a_scraper_waits_for_it_and_raises_stop(monkeypatch):
    events = []

    class FakeProcess:
        def __init__(self, *a, **k):
            self.calls = 0

        def wait(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise KeyboardInterrupt                                   # the user pressed Ctrl+C
            events.append(("waited", timeout))                            # the scraper is given time to save its file
            return 0

        def kill(self):
            events.append("killed")

    monkeypatch.setattr(update_all.subprocess, "Popen", FakeProcess)
    with pytest.raises(update_all.StopScraping):
        update_all.run_source(update_all.SOURCES["forasna"], {})
    assert events == [("waited", 120)]                                    # waited, did not kill a scraper that was still saving


def test_a_second_ctrl_c_kills_the_scraper(monkeypatch):
    events = []

    class FakeProcess:
        def __init__(self, *a, **k):
            self.calls = 0

        def wait(self, timeout=None):
            self.calls += 1
            if self.calls <= 2:
                raise KeyboardInterrupt
            events.append("reaped")
            return -9

        def kill(self):
            events.append("killed")

    monkeypatch.setattr(update_all.subprocess, "Popen", FakeProcess)
    with pytest.raises(update_all.StopScraping):
        update_all.run_source(update_all.SOURCES["forasna"], {})
    assert events == ["killed", "reaped"]


def test_nothing_is_scraped_when_minio_or_sql_server_is_down(monkeypatch):
    monkeypatch.setattr(update_all, "preflight", lambda: False)
    monkeypatch.setattr(update_all, "scrape_all", lambda *a, **k: pytest.fail("must not scrape when the warehouse cannot be reached"))
    assert update_all.main([]) == 1
    assert update_all.main(["--skip-scrape"]) == 1


def test_preflight_reports_both_services(monkeypatch, capsys):
    import config

    host_alive = {"up": True}
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: host_alive["up"])
    monkeypatch.setattr(lib, "tcp_open", lambda h, p, timeout=2: host_alive["up"])
    monkeypatch.setattr(config, "get_minio_client", lambda: FakeBuckets())
    fake_pyodbc_module = types.ModuleType("pyodbc")
    fake_pyodbc_module.connect = lambda conn_str, timeout=0: types.SimpleNamespace(close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyodbc", fake_pyodbc_module)
    assert update_all.preflight() is True
    fake_pyodbc_module.connect = lambda conn_str, timeout=0: (_ for _ in ()).throw(RuntimeError("Cannot open database"))
    assert update_all.preflight() is False
    assert "SQL Server" in capsys.readouterr().out


def test_preflight_tries_to_start_a_stopped_minio(monkeypatch):
    import config

    started = []
    monkeypatch.setattr(lib, "minio_alive", lambda h, p: False)
    monkeypatch.setattr(lib, "tcp_open", lambda h, p, timeout=2: False)
    monkeypatch.setattr(lib, "start_minio", lambda h, p, no_docker=False: started.append((h, p)) or True)
    monkeypatch.setattr(config, "get_minio_client", lambda: FakeBuckets())
    fake = types.ModuleType("pyodbc")
    fake.connect = lambda conn_str, timeout=0: types.SimpleNamespace(close=lambda: None)
    monkeypatch.setitem(sys.modules, "pyodbc", fake)
    monkeypatch.setenv("MINIO_ENDPOINT", "localhost:9100")
    assert update_all.preflight() is True
    assert started == [("localhost", 9100)]
