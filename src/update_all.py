"""Update the whole project with ONE command: scrape the job sites, load what is new, rebuild silver and gold,
refresh SQL Server. Then press Refresh in Power BI and every page shows the new numbers.

    update.cmd                                (Windows)     or     python src/update_all.py

    python src/update_all.py --sources wuzzuf,forasna       only these sites (default: wuzzuf, jooble, forasna)
    python src/update_all.py --with-bayt                    also run the Bayt scraper on Apify (paid; needs APIFY_TOKEN)
    python src/update_all.py --broad                        whole market: Wuzzuf all fields (hours) + Jooble ~90 keywords
    python src/update_all.py --skip-scrape                  no scraping: load the new files in data/ and rebuild
    python src/update_all.py --scrape-only                  only scrape, do not touch the lake or the warehouse
    python src/update_all.py --rebuild                      rebuild silver / gold / SQL Server even if nothing is new

One site failing never stops the others. Press Ctrl+C once while a scraper runs: it saves what it has collected and
the update carries on with loading it (press Ctrl+C again to quit).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import run_metrics
import setup_lib as lib


@dataclass(frozen=True)
class Source:
    name: str
    script: str
    needs: str | None            # key that must be set in .env, or None
    label: str


SOURCES = {s.name: s for s in (
    Source("wuzzuf", "Scraping.py", None, "Wuzzuf (needs Google Chrome)"),
    Source("jooble", "jooble_fetch.py", "JOOBLE_API_KEY", "Jooble (API, about 100 requests a day)"),
    Source("forasna", "forasna_fetch.py", None, "Forasna"),
    Source("bayt", "bayt_fetch.py", "APIFY_TOKEN", "Bayt (Apify, paid)"),
)}
DEFAULT_SOURCES = ("wuzzuf", "jooble", "forasna")


class StopScraping(Exception):
    """The user pressed Ctrl+C while a scraper was running."""


@dataclass
class Outcome:
    name: str
    status: str                  # ok | failed | skipped | stopped
    detail: str = ""
    files: list[str] = field(default_factory=list)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape, load and refresh the whole project in one go.",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("--sources", help=f"comma separated, any of: {', '.join(SOURCES)} (default: {', '.join(DEFAULT_SOURCES)})")
    parser.add_argument("--with-bayt", action="store_true", help="add the paid Bayt scraper to the default list")
    parser.add_argument("--broad", action="store_true", help="whole job market, not only data/tech (Wuzzuf takes hours)")
    parser.add_argument("--skip-scrape", action="store_true", help="do not scrape, only load new files and rebuild")
    parser.add_argument("--scrape-only", action="store_true", help="only scrape; do not load or rebuild anything")
    parser.add_argument("--rebuild", action="store_true", help="rebuild silver/gold/SQL Server even when no new file was found")
    return parser.parse_args(argv)


def resolve_sources(args: argparse.Namespace) -> list[str]:
    names = [n.strip().lower() for n in args.sources.split(",") if n.strip()] if args.sources else list(DEFAULT_SOURCES)
    if args.with_bayt and "bayt" not in names:
        names.append("bayt")
    unknown = [n for n in names if n not in SOURCES]
    if unknown:
        raise SystemExit(f"Unknown source(s): {', '.join(unknown)}. Choose from: {', '.join(SOURCES)}.")
    return list(dict.fromkeys(names))


def source_env(source: Source, broad: bool) -> dict[str, str]:
    """Extra environment variables for one scraper (everything else comes from .env)."""
    extra: dict[str, str] = {}
    if source.name == "wuzzuf":
        from config import new_scrape_path

        extra["WUZZUF_OUTPUT"] = str(new_scrape_path())      # a fresh file name: older scrapes are never overwritten
        if broad:
            extra["WUZZUF_MODE"] = "all"
    elif source.name == "jooble" and broad:
        extra["JOOBLE_BROAD"] = "true"
        extra["JOOBLE_LOCATION"] = "Egypt"
    return extra


def run_source(source: Source, extra_env: dict[str, str]) -> int:
    """Run one scraper as its own process, so that a crash in one site cannot stop the others."""
    process = subprocess.Popen([sys.executable, str(lib.SRC_DIR / source.script)], env=lib.child_env(extra_env), cwd=str(lib.ROOT))
    try:
        return run_metrics.wait_and_sample(process)
    except KeyboardInterrupt:
        # the console sends Ctrl+C to the scraper as well; it saves what it has, so give it time to finish
        lib.info(f"stopping {source.name}: waiting for it to save what it collected ...")
        try:
            process.wait(timeout=120)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        raise StopScraping from None


def scrape_all(names: list[str], broad: bool, run=run_source, list_files=None, recorder=None) -> list[Outcome]:
    """Run the chosen scrapers one after another. `run` and `list_files` can be replaced in tests."""
    import ingest_files

    list_files = list_files or (lambda: {p.name for p in ingest_files.data_files()})
    outcomes: list[Outcome] = []
    for name in names:
        source = SOURCES[name]
        lib.step(f"Scrape: {source.label}")
        if source.needs and lib.is_placeholder(os.environ.get(source.needs) or lib.read_env().get(source.needs)):
            lib.warn(f"{source.needs} is not set in .env, so {name} is skipped (see .env.example)")
            outcomes.append(Outcome(name, "skipped", f"{source.needs} missing"))
            continue
        before = set(list_files())
        started = time.time()
        run_metrics.LAST = run_metrics.Sample()
        try:
            code = run(source, source_env(source, broad))
        except StopScraping:
            new = sorted(set(list_files()) - before)
            if recorder:
                recorder.add(f"scrape {name}", "scrape", "stopped", run_metrics.LAST, time.time() - started)
            outcomes.append(Outcome(name, "stopped", "stopped by you", new))
            lib.warn(f"{name} stopped by you; keeping what it saved ({len(new)} new file(s))")
            break
        new = sorted(set(list_files()) - before)
        minutes = (time.time() - started) / 60
        if recorder:
            recorder.add(f"scrape {name}", "scrape", "ok" if code == 0 else "failed", run_metrics.LAST, time.time() - started)
        if code == 0:
            lib.ok(f"{name} finished in {minutes:.1f} min, {len(new)} new file(s)")
            outcomes.append(Outcome(name, "ok", f"{minutes:.1f} min", new))
        else:
            kept = f"; kept {len(new)} file(s) it saved" if new else ""
            lib.fail(f"{name} stopped with exit code {code} (read the messages above){kept}")
            outcomes.append(Outcome(name, "failed", f"exit code {code}", new))
    return outcomes


def load_and_rebuild(force: bool, recorder=None) -> bool:
    """New files -> bronze, then silver -> gold -> SQL Server. True when the warehouse is up to date."""
    import ingest_files
    from config import get_minio_client

    lib.step("Load new files into the lake (bronze)")
    pending, ignored = ingest_files.find_pending(get_minio_client())
    for path in ignored:
        lib.warn(f"{path.name} is not a job file; ignored")
    for item in pending:
        lib.info(ingest_files.describe(item))
    run_metrics.LAST = run_metrics.Sample()
    began = time.time()
    failed = ingest_files.load_pending(pending) if pending else []
    if recorder and pending:
        recorder.add("bronze load", "load", "failed" if failed else "ok", seconds=time.time() - began)
    if failed:
        lib.fail(f"{len(failed)} file(s) could not be loaded: " + ", ".join(f.path.name for f in failed))
        return False
    if not pending and not force:
        lib.ok("nothing new to load; the warehouse is already up to date (use --rebuild to rebuild anyway)")
        return True
    lib.ok(f"{len(pending)} file(s) loaded" if pending else "rebuilding as requested")
    own = recorder is None
    recorder = recorder or run_metrics.Recorder()
    done = run_pipeline(recorder)
    if own and not recorder.save():
        lib.info("performance log not saved (SQL Server not reachable)")
    return done


def run_pipeline(recorder=None) -> bool:
    for number, (title, script) in enumerate((("bronze -> silver (clean and de-duplicate)", "silver.py"),
                                              ("silver -> gold (star schema)", "gold.py"),
                                              ("gold -> SQL Server", "loadWH.py")), start=1):
        lib.step(f"{number}/3 {title}")
        started = time.time()
        run_metrics.LAST = run_metrics.Sample()
        code = lib.run_script(script)
        if recorder:
            rows_out = None
            if code == 0 and script == "loadWH.py":
                summary = lib.warehouse_summary()
                rows_out = summary["jobs"] if summary else None
            recorder.add(title.split(" (")[0], "transform" if script != "loadWH.py" else "load",
                         "ok" if code == 0 else "failed", run_metrics.LAST, time.time() - started, rows_out)
        if code != 0:
            lib.fail(f"{script} failed (exit code {code}); the warehouse was NOT changed by this step. Read the messages above.")
            return False
        lib.ok(f"{script} done in {time.time() - started:.0f}s")
    return True


def preflight() -> bool:
    """Fail in seconds instead of after hours of scraping: MinIO and SQL Server must answer BEFORE anything starts."""
    lib.step("Checking MinIO and SQL Server before scraping")
    from config import get_minio_client, get_sqlserver_conn_str

    good = True
    host, port = lib.parse_endpoint(os.environ.get("MINIO_ENDPOINT"))
    own_server = os.environ.get("MINIO_SECURE", "").lower() == "true" or not lib.is_local_host(host)
    if not own_server and not lib.minio_alive(host, port) and not lib.tcp_open(host, port):
        lib.info("MinIO is not running; trying to start it")
        lib.start_minio(host, port)
    try:
        get_minio_client().list_buckets()
        lib.ok("MinIO answers")
    except Exception as exc:  # noqa: BLE001
        lib.fail(f"MinIO does not answer or refuses the user / password of .env ({str(exc)[:150]})")
        lib.hint("Start Docker Desktop (container 'minio') or run setup.cmd; check.cmd shows the details.")
        good = False
    try:
        import pyodbc

        pyodbc.connect(get_sqlserver_conn_str(), timeout=10).close()
        lib.ok("SQL Server answers")
    except Exception as exc:  # noqa: BLE001
        lib.fail(f"SQL Server / database does not answer ({str(exc)[:200]})")
        lib.hint("Start the SQL Server service and run setup.cmd once (it creates the database); check.cmd shows the details.")
        good = False
    return good


def print_outcomes(outcomes: list[Outcome]) -> None:
    lib.step("Scraping summary")
    if not outcomes:
        lib.info("no scraping this time")
    for o in outcomes:
        line = f"{o.name:8s} {o.status:8s} {o.detail}"
        (lib.ok if o.status == "ok" else lib.warn)(line.strip())


def main(argv: list[str] | None = None) -> int:
    lib.make_console_safe()
    args = parse_args(argv)
    names = resolve_sources(args)
    started = time.time()
    print("Job market update")
    if not args.scrape_only and not preflight():
        lib.fail("nothing was started. Fix the problem above, or use --scrape-only to just collect data now and load it later "
                 "(update.cmd --skip-scrape).")
        return 1
    outcomes: list[Outcome] = []
    recorder = run_metrics.Recorder()
    if not args.skip_scrape:
        outcomes = scrape_all(names, args.broad, recorder=recorder)
    print_outcomes(outcomes)
    if args.scrape_only:
        lib.info("--scrape-only: nothing was loaded. Run update.cmd --skip-scrape to load the new files.")
        return 0
    try:
        done = load_and_rebuild(args.rebuild, recorder)
    except Exception as exc:  # noqa: BLE001 - MinIO / SQL Server not running etc.
        lib.fail(f"could not load the data: {exc}")
        lib.hint("Is MinIO running (docker desktop > minio) and SQL Server started? Run  check.cmd  to see what is missing.")
        return 1
    if recorder.rows and not recorder.save():
        lib.info("performance log not saved (SQL Server not reachable)")
    if not done:
        return 1
    lib.step("Result")
    lib.print_summary(lib.warehouse_summary())
    lib.ok(f"update finished in {(time.time() - started) / 60:.1f} min. In Power BI press Home > Refresh.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
