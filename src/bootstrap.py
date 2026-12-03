"""Set up this project on a new machine with ONE command (safe to run again at any time).

    setup.cmd                          (Windows: double-click it, or type it in PowerShell)
    python src/bootstrap.py            (the same thing)

What it does, in this order:
  1. creates the .venv folder and installs requirements.txt (skipped when you already run inside a virtualenv)
  2. creates .env from .env.example (a random MinIO password is generated for a new machine)
  3. finds the Microsoft ODBC driver and the SQL Server instance that answers on this PC
  4. starts MinIO with Docker when it is not running yet
  5. creates the JobMarketDW database and the gold tables
  6. loads every file of data/ into the lake, then bronze -> silver -> gold -> SQL Server
  7. points powerbi/JobMarket.pbip at your SQL Server

Options:
  --check        only report what is ready and what is missing; changes nothing (check.cmd)
  --skip-data    do everything except step 6
  --rebuild      run silver -> gold -> SQL Server again even when nothing is new
  --no-docker    never try to start MinIO yourself
  --no-venv      use the Python that runs this script (you manage the packages)
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import secrets
import subprocess
import sys
import time
import venv
from pathlib import Path

import setup_lib as lib

# import name -> pip package (kept in sync with requirements.txt by a test)
REQUIRED_MODULES = {
    "selenium": "selenium", "webdriver_manager": "webdriver-manager", "bs4": "beautifulsoup4", "lxml": "lxml",
    "pandas": "pandas", "pyarrow": "pyarrow", "minio": "minio", "dotenv": "python-dotenv", "pyodbc": "pyodbc",
    "requests": "requests", "psutil": "psutil",
}
MIN_PYTHON = (3, 10)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Set up the job market project on this machine.",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("--check", action="store_true", help="only report, change nothing")
    parser.add_argument("--skip-data", action="store_true", help="do not load data/ into the lake and the warehouse")
    parser.add_argument("--rebuild", action="store_true", help="rebuild silver/gold/SQL Server even if nothing is new")
    parser.add_argument("--no-docker", action="store_true", help="never try to start MinIO with Docker")
    parser.add_argument("--no-venv", action="store_true", help="use the current Python, do not create .venv")
    return parser.parse_args(argv)


# ----------------------------------------------------------------------------------------------- python + packages
def in_virtualenv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def venv_python(root: Path = lib.ROOT) -> Path:
    return root / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


def missing_modules() -> list[str]:
    return [package for module, package in REQUIRED_MODULES.items() if importlib.util.find_spec(module) is None]


PIP_HELP = """If the error mentions 'pyodbc' or 'Microsoft Visual C++', your Python version has no ready-made package yet:
install Python 3.12 or 3.13 from python.org (tick 'Add python.exe to PATH'), delete the .venv folder and run setup.cmd again.
If the error is a network error, check the internet connection / proxy and run setup.cmd again.
A .venv folder copied from another computer cannot work: delete it and run setup.cmd again."""


def pip_install(python: str | Path) -> int:
    return subprocess.call([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(lib.ROOT / "requirements.txt")],
                           cwd=str(lib.ROOT))


def ensure_venv(args: argparse.Namespace) -> int | None:
    """Re-run this script inside .venv (creating it and installing the packages first). Returns the exit code of that
    re-run, or None when this process already is where it should be."""
    if args.no_venv or in_virtualenv() or os.environ.get("JOBMARKET_IN_VENV"):
        return None
    py = venv_python()
    if not py.exists():
        lib.step("Creating the Python virtual environment (.venv), one time")
        try:
            venv.EnvBuilder(with_pip=True).create(str(lib.ROOT / ".venv"))
        except Exception as exc:  # noqa: BLE001
            lib.fail(f"could not create .venv: {exc}")
            return 1
        lib.ok(".venv created")
    probe = lib.run_quiet([str(py), "-c", "import " + ", ".join(REQUIRED_MODULES)], timeout=180)
    if not (probe and probe.returncode == 0):
        lib.step("Installing the Python packages (a few minutes the first time)")
        if pip_install(py) != 0:
            lib.fail("pip could not install the packages (read the messages above)")
            lib.hint(PIP_HELP)
            return 1
        lib.ok("packages installed")
    return subprocess.call([str(py), str(Path(__file__).resolve()), *sys.argv[1:]],
                           env={**os.environ, "JOBMARKET_IN_VENV": "1"}, cwd=str(lib.ROOT))


IMPORT_HELP = """A package is installed but does not start. pyodbc on Windows:  .venv\\Scripts\\python.exe -m pip install --force-reinstall pyodbc
(Linux / macOS need unixODBC first).  Any other package: delete the .venv folder and run setup.cmd again."""


def import_errors() -> dict[str, str]:
    """module -> reason, for every required module that is installed but cannot be imported (a broken install)."""
    problems: dict[str, str] = {}
    for module in REQUIRED_MODULES:
        if importlib.util.find_spec(module) is None:
            continue
        try:
            importlib.import_module(module)
        except Exception as exc:  # noqa: BLE001 - whatever the import raises is the answer
            problems[module] = f"{type(exc).__name__}: {exc}"
    return problems


def step_python(args: argparse.Namespace) -> bool:
    lib.step("Python")
    version = ".".join(str(n) for n in sys.version_info[:3])
    if sys.version_info < MIN_PYTHON:
        lib.fail(f"Python {version} is too old; this project needs {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer")
        return False
    lib.ok(f"Python {version}")
    missing = missing_modules()
    if not missing:
        problems = import_errors()
        if problems:
            for module, reason in problems.items():
                lib.fail(f"package '{module}' is installed but cannot start ({reason[:200]})")
            lib.hint(IMPORT_HELP)
            return False
        lib.ok("all required packages are installed")
        return True
    if args.check:
        lib.fail("missing packages: " + ", ".join(missing) + "  (setup.cmd installs them)")
        return False
    lib.info("installing missing packages: " + ", ".join(missing))
    if pip_install(sys.executable) != 0:
        lib.fail("pip could not install the packages")
        lib.hint(PIP_HELP)
        return False
    lib.ok("packages installed")
    problems = import_errors()
    if problems:
        for module, reason in problems.items():
            lib.fail(f"package '{module}' is installed but cannot start ({reason[:200]})")
        lib.hint(IMPORT_HELP)
        return False
    return True


# ----------------------------------------------------------------------------------------------- settings
def step_env(args: argparse.Namespace) -> bool:
    lib.step("Settings (.env)")
    if not lib.ENV_FILE.exists():
        if args.check:
            lib.fail(".env does not exist yet (setup.cmd creates it from .env.example)")
            return False
        if not lib.ENV_EXAMPLE.exists():
            lib.fail(".env.example is missing: the project folder looks incomplete, unzip it again")
            return False
        lib.ENV_FILE.write_text(lib.ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
        lib.ok("created .env from .env.example")
    values = lib.read_env()
    changes: dict[str, str] = {}
    if lib.is_placeholder(values.get("MINIO_ROOT_USER")):
        changes["MINIO_ROOT_USER"] = "jobmarket"
    if lib.is_placeholder(values.get("MINIO_ROOT_PASSWORD")):
        changes["MINIO_ROOT_PASSWORD"] = secrets.token_urlsafe(12)
    if changes:
        if args.check:
            lib.warn("MINIO_ROOT_USER / MINIO_ROOT_PASSWORD are still placeholders in .env (setup.cmd generates them)")
        else:
            lib.set_env_values(lib.ENV_FILE, changes)
            lib.ok("MinIO user and password were empty: generated them (they are stored in .env only)")
    lib.reload_env()
    lib.ok(".env is ready")
    for key, what in (("JOOBLE_API_KEY", "Jooble"), ("APIFY_TOKEN", "Bayt (Apify)")):
        if lib.is_placeholder(os.environ.get(key)):
            lib.info(f"{key} is not set: the update skips {what}. That is fine, see .env.example if you want it")
    return True


# ----------------------------------------------------------------------------------------------- SQL Server
def step_driver(args: argparse.Namespace) -> bool:
    lib.step("SQL Server ODBC driver")
    if os.environ.get("SQLSERVER_CONN_STR"):
        lib.ok("SQLSERVER_CONN_STR is set in .env: driver and server come from it")
        return True
    import pyodbc

    installed = list(pyodbc.drivers())
    wanted = os.environ.get("SQLSERVER_DRIVER") or lib.DEFAULT_DRIVER
    if wanted in installed:
        lib.ok(f"'{wanted}' is installed")
        return True
    best = lib.choose_driver(installed)
    if not best:
        lib.fail("no Microsoft ODBC driver for SQL Server is installed")
        lib.hint(f"Install 'ODBC Driver 18 for SQL Server' (free): {lib.ODBC_DOWNLOAD}\nThen run setup.cmd again.")
        return False
    if args.check:
        lib.warn(f"'{wanted}' is not installed but '{best}' is; setup.cmd will use it")
        return True
    lib.set_env_values(lib.ENV_FILE, {"SQLSERVER_DRIVER": best})
    os.environ["SQLSERVER_DRIVER"] = best
    lib.ok(f"'{wanted}' is not installed; using '{best}' (saved in .env)")
    return True


SQL_HELP = """Is SQL Server installed and started?  Windows: Start > Services > 'SQL Server (MSSQLSERVER)' or '(SQLEXPRESS)' > Start.
No SQL Server yet?  SQL Server Express / Developer is free: https://www.microsoft.com/sql-server/sql-server-downloads
Another instance name?  Put it in .env, for example:   SQLSERVER_SERVER=localhost\\SQLEXPRESS
A SQL login instead of your Windows account?  Add SQLSERVER_USER= and SQLSERVER_PASSWORD= to .env."""


def step_sql(args: argparse.Namespace) -> bool:
    lib.step("SQL Server")
    import pyodbc
    from config import get_sqlserver_conn_str

    configured = os.environ.get("SQLSERVER_SERVER") or "localhost"
    names: list[str | None] = [None] if os.environ.get("SQLSERVER_CONN_STR") else list(lib.server_candidates(configured))
    last_error = ""
    for name in names:
        if name is not None:
            os.environ["SQLSERVER_SERVER"] = name
        try:
            pyodbc.connect(get_sqlserver_conn_str(database="master"), timeout=5).close()
        except pyodbc.Error as exc:
            last_error = str(exc)
            if "login failed" in last_error.lower():
                break                                   # the server is there; another name will not fix the login
            continue
        shown = name or "the server from SQLSERVER_CONN_STR"
        if name is not None and name != configured:
            if args.check:
                lib.warn(f"SQL Server answers at '{shown}' but .env says '{configured}'; setup.cmd will fix .env")
            else:
                lib.set_env_values(lib.ENV_FILE, {"SQLSERVER_SERVER": name})
                lib.ok(f"SQL Server found at '{shown}' (saved in .env)")
        else:
            lib.ok(f"SQL Server answers at '{shown}'")
        if args.check:
            os.environ["SQLSERVER_SERVER"] = configured
        return True
    os.environ["SQLSERVER_SERVER"] = configured
    lib.fail("could not connect to SQL Server")
    lib.info("tried: " + ", ".join(str(n) for n in names if n))
    if last_error:
        lib.info("last error: " + last_error.replace("\n", " ")[:300])
    if "login failed" in last_error.lower():
        lib.hint("The server answers but refuses this login. Windows login: your Windows user needs a login on the server\n"
                 "(SSMS > Security > Logins > New Login). SQL login: set SQLSERVER_USER / SQLSERVER_PASSWORD in .env.")
    else:
        lib.hint(SQL_HELP)
    return False


def step_warehouse(args: argparse.Namespace) -> bool:
    lib.step("Warehouse (database JobMarketDW, schema gold)")
    from config import get_database_name

    if args.check:
        summary = lib.warehouse_summary()
        if summary is None:
            lib.warn(f"database '{get_database_name()}' or its gold tables do not exist yet (setup.cmd creates them)")
            return True
        lib.ok(f"gold tables exist, {summary['jobs']:,} jobs loaded")
        return True
    import setup_warehouse

    try:
        setup_warehouse.main()
    except Exception as exc:  # noqa: BLE001
        lib.fail(f"could not create the database / tables: {exc}")
        lib.hint("The login needs the right to create a database (sysadmin / dbcreator), or create an empty database\n"
                 "named like SQLSERVER_DATABASE yourself and run setup.cmd again.")
        return False
    lib.ok(f"database '{get_database_name()}' and the gold tables are ready")
    return True


# ----------------------------------------------------------------------------------------------- MinIO
MINIO_CREDENTIALS = """MinIO answers but refused the user/password of .env.
 - your own MinIO container: put its real MINIO_ROOT_USER / MINIO_ROOT_PASSWORD in .env
 - a container made earlier by this project with other passwords: 'docker compose down -v' deletes it with its stored data
   (the lake is rebuilt from data/ by setup.cmd), then run setup.cmd again"""


def step_minio(args: argparse.Namespace) -> bool:
    lib.step("MinIO (the data lake)")
    from config import get_minio_client

    host, port = lib.parse_endpoint(os.environ.get("MINIO_ENDPOINT"))
    own_server = os.environ.get("MINIO_SECURE", "").lower() == "true" or not lib.is_local_host(host)
    if own_server:
        lib.info(f"MinIO endpoint {host}:{port} is not a plain local one: it is only tested, never started by this script")
    elif lib.minio_alive(host, port):
        lib.ok(f"MinIO answers at {host}:{port}")
    elif lib.tcp_open(host, port):
        lib.fail(f"something answers on {host}:{port}, but it is not MinIO (Portainer uses the same port)")
        lib.hint("Pick another port: set MINIO_ENDPOINT=localhost:9100 in .env and run setup.cmd again.")
        return False
    elif args.check:
        lib.fail(f"MinIO is not running at {host}:{port} (setup.cmd starts it; it needs Docker Desktop)")
        return False
    elif not lib.start_minio(host, port, no_docker=args.no_docker):
        return False
    try:
        buckets = [b.name for b in get_minio_client().list_buckets()]
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", "")
        if code in ("InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied") or "Access Key" in str(exc):
            lib.fail("MinIO refused the user / password of .env")
            lib.hint(MINIO_CREDENTIALS)
        else:
            lib.fail(f"MinIO is not usable: {exc}")
        return False
    lib.ok("MinIO accepted the user / password" + (f"; buckets: {', '.join(buckets)}" if buckets else "; no buckets yet"))
    return True


# ----------------------------------------------------------------------------------------------- data
def step_data(args: argparse.Namespace, ready: bool) -> bool:
    lib.step("Data (data/*.json -> lake -> warehouse)")
    import ingest_files
    import update_all
    from config import get_minio_client

    files = ingest_files.data_files()
    if not files:
        lib.info("data/ is empty: nothing to load yet. Run update.cmd to scrape the job sites.")
        return True
    if not ready:
        lib.warn(f"{len(files)} data file(s) wait, but MinIO and SQL Server must both work first")
        return False
    if args.check:
        pending, ignored = ingest_files.find_pending(get_minio_client())
        lib.ok(f"{len(files)} data file(s); {len(pending)} not in the lake yet" + (f", {len(ignored)} ignored" if ignored else ""))
        lib.print_summary(lib.warehouse_summary())
        return True
    summary = lib.warehouse_summary()
    force = args.rebuild or not summary or summary["jobs"] == 0
    if not update_all.load_and_rebuild(force):
        return False
    lib.print_summary(lib.warehouse_summary())
    return True


# ----------------------------------------------------------------------------------------------- Power BI
def step_powerbi(args: argparse.Namespace) -> bool:
    lib.step("Power BI project")
    if not (lib.POWERBI_DIR / "JobMarket.pbip").exists():
        lib.warn("powerbi/JobMarket.pbip was not found (this copy has no Power BI folder)")
        return True
    server, database = lib.configured_server_database()
    current = lib.read_pbip_parameters()
    if current.get("ServerName") == server and current.get("DatabaseName") == database:
        lib.ok(f"the report already points at '{server}' / '{database}'")
        return True
    if args.check:
        lib.warn(f"the report points at '{current.get('ServerName')}' / '{current.get('DatabaseName')}' but .env says "
                 f"'{server}' / '{database}' (setup.cmd fixes it)")
        return True
    state = lib.patch_pbip_parameters(server, database)
    if state == "missing":
        lib.warn("powerbi/JobMarket.SemanticModel/definition/expressions.tmdl was not found; set the parameters in Power BI instead")
        return True
    lib.ok(f"the report now points at '{server}' / '{database}'")
    return True


# ----------------------------------------------------------------------------------------------- main
NEXT_STEPS = """Next:
  1. Open  powerbi\\JobMarket.pbip  in Power BI Desktop (first time: choose 'Windows' credentials and Connect).
  2. Home > Refresh.  All pages fill with the data.
  3. Whenever you want fresh jobs:  update.cmd   and then Refresh again in Power BI."""


def main(argv: list[str] | None = None) -> int:
    lib.make_console_safe()
    args = parse_args(argv)
    print("Job market project - " + ("check" if args.check else "setup"))
    if sys.version_info < MIN_PYTHON:
        lib.fail(f"Python {sys.version.split()[0]} is too old; install Python 3.12 or 3.13 from https://www.python.org/downloads/")
        return 1
    if not args.check:
        code = ensure_venv(args)
        if code is not None:
            return code

    results: list[tuple[str, bool]] = []

    def record(name: str, good: bool) -> bool:
        results.append((name, good))
        return good

    packages = record("python packages", step_python(args))
    if not packages and not args.check:
        lib.step("Result")
        lib.fail("the Python packages are missing; fix the error above and run setup.cmd again")
        return 1
    env_ready = record("settings (.env)", step_env(args))
    if not (packages and env_ready):
        lib.warn("the remaining checks need the packages and .env, so they are skipped")
    else:
        record("ODBC driver", step_driver(args))
        minio_ready = record("MinIO", step_minio(args))
        sql_ready = record("SQL Server", step_sql(args))
        if sql_ready:
            record("warehouse", step_warehouse(args))
        if not args.skip_data:
            record("data", step_data(args, minio_ready and sql_ready))
        record("Power BI project", step_powerbi(args))

    failed = [name for name, good in results if not good]
    lib.step("Result")
    if failed:
        lib.fail("not ready yet: " + ", ".join(failed) + ". Fix the first item above, then run " + ("check.cmd" if args.check else "setup.cmd") + " again.")
        return 1
    if args.check:
        lib.ok("everything the project needs is in place")
    else:
        lib.ok("setup finished")
        lib.hint(NEXT_STEPS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
