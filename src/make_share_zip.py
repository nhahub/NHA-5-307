"""Pack the project into ONE zip that is safe to send to a teammate.

    share.cmd                                (Windows)      or      python src/make_share_zip.py
    python src/make_share_zip.py --no-data                  leave data/*.json out (the teammate scrapes his own)
    python src/make_share_zip.py --with-pbix                also include *.pbix files
    python src/make_share_zip.py --out D:\\temp\\jobmarket.zip

Left out on purpose: .env (your passwords and API keys), .venv, caches, Power BI local state, logs.
Before the zip is written, every file that goes into it is searched for the secret values found in your .env;
if one is found, the zip is NOT created and the file is named.
Standard library only.
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import setup_lib as lib

EXCLUDE_DIRS = {".venv", "venv", "__pycache__", ".pytest_cache", ".git", ".idea", ".vscode", "node_modules",
                "silver_preview", "gold_preview", ".pbi"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp", ".bak"}
SECRET_KEY = re.compile(r"(?i)(KEY|TOKEN|PASSWORD|PASSWD|PWD|SECRET)")
MIN_SECRET_LENGTH = 6


def is_excluded(relative: Path, *, with_data: bool = True, with_pbix: bool = False) -> bool:
    parts = relative.parts
    name = relative.name
    if any(part in EXCLUDE_DIRS for part in parts[:-1]):
        return True
    if name.startswith(".env") and name != ".env.example":
        return True                                              # .env, .env.local, .env.production ...
    if name.startswith("~$") or relative.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    if relative.suffix.lower() == ".pbix" and not with_pbix:
        return True
    if not with_data and parts and parts[0] == "data" and relative.suffix.lower() == ".json" and name != "ingest_dates.json":
        return True
    return False


def secret_values(env_file: Path) -> list[str]:
    """Values in .env that must never leave this PC (keys, tokens, passwords, and a password inside a connection string)."""
    if not env_file.exists():
        return []
    values: list[str] = []
    for key, value in lib.parse_env(env_file.read_text(encoding="utf-8", errors="ignore")).items():
        if lib.is_placeholder(value):
            continue
        if SECRET_KEY.search(key) and len(value) >= MIN_SECRET_LENGTH:
            values.append(value)
        for match in re.finditer(r"(?i)(?:PWD|Password)\s*=\s*\{?([^;}]+)", value):      # SQLSERVER_CONN_STR with a password
            if len(match.group(1)) >= MIN_SECRET_LENGTH:
                values.append(match.group(1))
    return list(dict.fromkeys(values))


def collect(root: Path, *, with_data: bool, with_pbix: bool, skip: set[Path] | None = None) -> list[Path]:
    skip = skip or set()
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.resolve() in skip:
            continue
        if not is_excluded(path.relative_to(root), with_data=with_data, with_pbix=with_pbix):
            files.append(path)
    return files


def find_secrets(files: list[Path], secrets_: list[str]) -> list[tuple[Path, str]]:
    """(file, which .env key looks leaked) for every included file that contains a secret value."""
    hits: list[tuple[Path, str]] = []
    needles = [(value, value.encode("utf-8")) for value in secrets_]
    for path in files:
        if path.stat().st_size > 50_000_000:
            continue
        data = path.read_bytes()
        for value, raw in needles:
            if raw in data:
                hits.append((path, value[:2] + "..." + value[-2:]))
    return hits


def build_zip(root: Path, out: Path, *, with_data: bool = True, with_pbix: bool = False) -> int:
    root = root.resolve()
    out = out.resolve()
    files = collect(root, with_data=with_data, with_pbix=with_pbix, skip={out})
    leaks = find_secrets(files, secret_values(root / ".env"))
    if leaks:
        lib.fail("the zip was NOT created: a secret from your .env was found inside files that would be shared:")
        for path, shown in leaks:
            lib.info(f"{path.relative_to(root)}   (contains the value {shown})")
        lib.hint("Remove the secret from that file (keep it only in .env), then run this again.")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            archive.write(path, f"{root.name}/{path.relative_to(root).as_posix()}")
    size = out.stat().st_size / 1_000_000
    lib.ok(f"{len(files)} files, {size:.1f} MB -> {out}")
    lib.info("not included: .env (your keys and passwords), .venv, caches, logs" + ("" if with_data else ", data/*.json"))
    return 0


def main(argv: list[str] | None = None) -> int:
    lib.make_console_safe()
    parser = argparse.ArgumentParser(description="Make a zip of the project that is safe to send to a teammate.",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("--out", type=Path, help="zip file to write (default: next to the project folder)")
    parser.add_argument("--no-data", action="store_true", help="leave data/*.json out")
    parser.add_argument("--with-pbix", action="store_true", help="also include .pbix files")
    args = parser.parse_args(argv)
    root = lib.ROOT
    out = args.out or root.parent / f"{root.name}-share-{date.today():%Y%m%d}.zip"
    lib.step("Packing the project for a teammate")
    return build_zip(root, out, with_data=not args.no_data, with_pbix=args.with_pbix)


if __name__ == "__main__":
    sys.exit(main())
