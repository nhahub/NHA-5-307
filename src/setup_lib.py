"""Helpers shared by bootstrap.py (first setup) and update_all.py (daily update).

Standard library only, on purpose: bootstrap.py imports this file BEFORE the virtual environment and its packages exist.
Keep every message ASCII: some Windows consoles cannot print anything else.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
POWERBI_DIR = ROOT / "powerbi"
TMDL_EXPRESSIONS = POWERBI_DIR / "JobMarket.SemanticModel" / "definition" / "expressions.tmdl"

PLACEHOLDERS = {"", "your_user", "your_password", "change-me", "changeme"}
DRIVER_PREFERENCE = ["ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server"]
DEFAULT_DRIVER = DRIVER_PREFERENCE[0]
ODBC_DOWNLOAD = "https://aka.ms/downloadmsodbcsql"


# ----------------------------------------------------------------------------------------------- console output
def say(tag: str, message: str) -> None:
    print(f"  [{tag}] {message}", flush=True)


def ok(message: str) -> None:
    say(" OK ", message)


def warn(message: str) -> None:
    say(" !! ", message)


def fail(message: str) -> None:
    say("FAIL", message)


def info(message: str) -> None:
    say(" .. ", message)


def step(title: str) -> None:
    print(f"\n=== {title}", flush=True)


def hint(text: str) -> None:
    for line in text.strip().splitlines():
        print("         " + line.rstrip(), flush=True)


def make_console_safe() -> None:
    """A console that cannot print a character must not crash the script."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


# ----------------------------------------------------------------------------------------------- .env file
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def parse_env(text: str) -> dict[str, str]:
    """KEY=value pairs of a .env text (comments and blank lines ignored, simple quotes removed)."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[match.group(1)] = value
    return values


def read_env(path: Path | None = None) -> dict[str, str]:
    path = path or ENV_FILE
    return parse_env(path.read_text(encoding="utf-8")) if path.exists() else {}


def set_env_values(path: Path, values: dict[str, str]) -> None:
    """Set KEY=value lines in a .env file and keep every other line (comments, other keys) exactly as it was."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(values)
    for index, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if match and match.group(1) in remaining:
            lines[index] = f"{match.group(1)}={remaining.pop(match.group(1))}"
    if remaining:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append("# added by setup")
        lines.extend(f"{key}={value}" for key, value in remaining.items())
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def is_placeholder(value: str | None) -> bool:
    return (value or "").strip().lower() in PLACEHOLDERS


def reload_env(path: Path | None = None) -> None:
    """Make this process see the current .env (python-dotenv does not override variables that are already set)."""
    os.environ.update(read_env(path))


# ----------------------------------------------------------------------------------------------- processes
def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for the pipeline scripts: one BLAS thread (avoids an OpenBLAS crash seen on some Windows PCs)."""
    env = dict(os.environ)
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.update(extra or {})
    return env


def run_script(script: str, *args: str, env: dict[str, str] | None = None) -> int:
    """Run src/<script> with the Python that runs us. Returns its exit code."""
    import run_metrics

    process = subprocess.Popen([sys.executable, str(SRC_DIR / script), *args], env=child_env(env), cwd=str(ROOT))
    try:
        return run_metrics.wait_and_sample(process)
    except BaseException:
        process.kill()
        raise


def run_quiet(cmd: list[str], timeout: float = 60, cwd: Path | None = None, env: dict[str, str] | None = None):
    """Run a helper command and capture its output. None when it cannot run at all."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(cwd) if cwd else None, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None


# ----------------------------------------------------------------------------------------------- network checks
def parse_endpoint(endpoint: str | None, default_port: int = 9000) -> tuple[str, int]:
    """'localhost:9000' / 'http://127.0.0.1:9100/' -> (host, port)."""
    text = (endpoint or "").strip() or f"localhost:{default_port}"
    text = re.sub(r"^[a-zA-Z]+://", "", text).split("/")[0]
    host, _, port = text.partition(":")
    try:
        return host or "localhost", int(port) if port else default_port
    except ValueError:
        return host or "localhost", default_port


def tcp_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_ok(url: str, timeout: float = 3.0) -> bool:
    """True when the URL answers 2xx. Proxies are ignored on purpose: this is always a local service."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as response:
            return 200 <= response.status < 300
    except Exception:  # noqa: BLE001 - any failure simply means "not alive"
        return False


def minio_alive(host: str, port: int) -> bool:
    return http_ok(f"http://{host}:{port}/minio/health/live")


def is_local_host(host: str) -> bool:
    return host.lower() in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


# ----------------------------------------------------------------------------------------------- docker
def docker_ready() -> bool:
    if not shutil.which("docker"):
        return False
    result = run_quiet(["docker", "info"], timeout=40)
    return bool(result and result.returncode == 0)


def start_minio_container(root: Path, port: int) -> str:
    """Start MinIO with Docker and say what was done. Raises RuntimeError (with a readable reason) when it fails."""
    listing = run_quiet(["docker", "ps", "-a", "--filter", "name=^/minio$", "--format", "{{.Names}}"], timeout=40)
    if listing and listing.returncode == 0 and listing.stdout.strip() == "minio":
        started = run_quiet(["docker", "start", "minio"], timeout=90)
        if started and started.returncode == 0:
            return "started the existing 'minio' container"
        reason = (started.stderr or started.stdout).strip()[-300:] if started else "no answer from docker"
        raise RuntimeError(f"'docker start minio' failed: {reason}")
    env = child_env({"MINIO_PORT": str(port)})
    last = "docker compose is not available"
    for cmd in (["docker", "compose", "up", "-d", "minio"], ["docker-compose", "up", "-d", "minio"]):
        if cmd[0] == "docker-compose" and not shutil.which("docker-compose"):
            continue
        result = run_quiet(cmd, timeout=900, cwd=root, env=env)       # the first run downloads the image
        if result and result.returncode == 0:
            return "started MinIO with docker compose"
        if result:
            last = (result.stderr or result.stdout).strip()[-400:]
    raise RuntimeError(last)


MINIO_MANUAL = """No Docker? Run MinIO yourself (https://min.io/download) on the same address and keep the user/password of .env.
With Docker Desktop installed, just start it and run the command again."""


def start_minio(host: str, port: int, no_docker: bool = False) -> bool:
    """Start MinIO with Docker (existing 'minio' container first, then docker compose) and wait until it answers."""
    if no_docker:
        fail("MinIO is not running (and --no-docker was given)")
        hint(MINIO_MANUAL)
        return False
    if not is_local_host(host):
        fail(f"MinIO should run on '{host}', which is another computer: start it there")
        return False
    if not docker_ready():
        fail("MinIO is not running, and Docker is not installed or not started")
        hint(MINIO_MANUAL)
        return False
    try:
        what = start_minio_container(ROOT, port)
    except RuntimeError as exc:
        fail(f"could not start MinIO: {exc}")
        hint("Something else may use the port: set MINIO_ENDPOINT=localhost:9100 in .env and run setup.cmd again.")
        return False
    info(f"{what}; waiting for it to answer ...")
    for _ in range(60):
        if minio_alive(host, port):
            ok("MinIO is running")
            return True
        time.sleep(2)
    fail("MinIO did not answer within two minutes (Docker Desktop > Containers > minio > Logs shows why)")
    return False


# ----------------------------------------------------------------------------------------------- SQL Server
def choose_driver(installed: list[str]) -> str | None:
    """Best SQL Server ODBC driver among the installed ones (18 before 17), or None."""
    for name in DRIVER_PREFERENCE:
        if name in installed:
            return name
    return None


def server_candidates(current: str | None) -> list[str]:
    """Server names to try, the one in .env first (a local default install, Express and LocalDB are the usual ones)."""
    names = [current or "", "localhost", r".\SQLEXPRESS", r"localhost\SQLEXPRESS", r"(localdb)\MSSQLLocalDB", "127.0.0.1"]
    seen: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.append(name)
    return seen


def server_database_from_conn_str(conn_str: str) -> tuple[str | None, str | None]:
    server = re.search(r"(?i)(?:^|;)\s*(?:SERVER|Data Source|Address)\s*=\s*([^;]+)", conn_str)
    database = re.search(r"(?i)(?:^|;)\s*(?:DATABASE|Initial Catalog)\s*=\s*([^;]+)", conn_str)
    return (server.group(1).strip() if server else None, database.group(1).strip() if database else None)


def configured_server_database(env: dict[str, str] | None = None) -> tuple[str, str]:
    """(server, database) the pipeline will use, from SQLSERVER_CONN_STR or SQLSERVER_SERVER / SQLSERVER_DATABASE."""
    env = env if env is not None else {**read_env(), **{k: v for k, v in os.environ.items() if k.startswith("SQLSERVER_")}}
    conn = env.get("SQLSERVER_CONN_STR")
    if conn:
        server, database = server_database_from_conn_str(conn)
        return server or "localhost", database or "JobMarketDW"
    return env.get("SQLSERVER_SERVER") or "localhost", env.get("SQLSERVER_DATABASE") or "JobMarketDW"


# ----------------------------------------------------------------------------------------------- Power BI project
_PARAM = r'(?m)^(expression {name} = )"((?:[^"]|"")*)"'


def read_pbip_parameters(tmdl: Path | None = None) -> dict[str, str]:
    """Current default values of the ServerName / DatabaseName parameters inside the Power BI project."""
    tmdl = tmdl or TMDL_EXPRESSIONS
    if not tmdl.exists():
        return {}
    text = tmdl.read_text(encoding="utf-8")
    found: dict[str, str] = {}
    for name in ("ServerName", "DatabaseName"):
        match = re.search(_PARAM.format(name=name), text)
        if match:
            found[name] = match.group(2).replace('""', '"')
    return found


def patch_pbip_parameters(server: str, database: str, tmdl: Path | None = None) -> str:
    """Point the Power BI project at this machine's SQL Server. Returns 'missing', 'unchanged' or 'updated'."""
    tmdl = tmdl or TMDL_EXPRESSIONS
    if not tmdl.exists():
        return "missing"
    before = tmdl.read_text(encoding="utf-8")
    text = before
    for name, value in (("ServerName", server), ("DatabaseName", database)):
        quoted = value.replace('"', '""')                      # M text literal: a quote is written twice
        text = re.sub(_PARAM.format(name=name), lambda m, q=quoted: m.group(1) + '"' + q + '"', text)   # lambda: keep backslashes literal
    if text == before:
        return "unchanged"
    tmdl.write_text(text, encoding="utf-8")
    return "updated"


# ----------------------------------------------------------------------------------------------- misc
def find_chrome() -> str | None:
    """Path of Google Chrome (needed by the Wuzzuf and Forasna scrapers), or None."""
    candidates: list[Path] = []
    if os.name == "nt":
        for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    for name in ("google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def warehouse_summary() -> dict | None:
    """Row counts read straight from SQL Server, or None when it cannot be reached or the tables are missing."""
    try:
        import pyodbc
        from config import get_sqlserver_conn_str

        conn = pyodbc.connect(get_sqlserver_conn_str(), timeout=10)
    except Exception:  # noqa: BLE001
        return None
    try:
        cur = conn.cursor()
        total, tech, seen, posted = cur.execute(
            "SELECT COUNT(*), SUM(CASE WHEN is_tech = 1 THEN 1 ELSE 0 END), MAX(last_seen_at), "
            "MAX(CASE WHEN posted_precision = 'day' THEN posted_at END) FROM gold.fact_jobs").fetchone()
        sources = cur.execute("SELECT COALESCE(source, '?'), COUNT(*) FROM gold.fact_jobs GROUP BY source ORDER BY COUNT(*) DESC").fetchall()
        employers = cur.execute("SELECT COUNT(*) FROM gold.dim_company").fetchone()[0]
        skills = cur.execute("SELECT COUNT(*) FROM gold.dim_skill").fetchone()[0]
        return {"jobs": int(total or 0), "tech": int(tech or 0), "employers": int(employers or 0), "skills": int(skills or 0),
                "sources": [(str(name), int(count)) for name, count in sources], "last_seen": seen, "last_posted": posted}
    except Exception:  # noqa: BLE001
        return None
    finally:
        conn.close()


def print_summary(summary: dict | None) -> None:
    if not summary:
        warn("could not read the warehouse to print a summary (the load itself may still be fine)")
        return
    ok(f"warehouse holds {summary['jobs']:,} jobs ({summary['tech']:,} tech), {summary['employers']:,} employers, {summary['skills']:,} skills")
    if summary["sources"]:
        info("by source: " + " | ".join(f"{name} {count:,}" for name, count in summary["sources"]))
    if summary["last_seen"]:
        info(f"newest scrape in the warehouse: {summary['last_seen']:%Y-%m-%d %H:%M}")
    if summary["last_posted"]:
        info(f"newest exact posting date: {summary['last_posted']:%Y-%m-%d}")
