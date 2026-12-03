"""Create the SQL Server database (if missing) and the gold schema/tables.

Usage:  python setup_warehouse.py
Connection settings come from .env (see .env.example). Safe to re-run.
"""
import logging

import pyodbc

from config import SQL_DIR, get_database_name, get_sqlserver_conn_str

log = logging.getLogger("setup")
DDL_FILE = SQL_DIR / "create_warehouse.sql"


def main() -> None:
    db = get_database_name()

    # 1) database (CREATE DATABASE cannot run inside a transaction -> autocommit)
    master = pyodbc.connect(get_sqlserver_conn_str(database="master"), autocommit=True)
    try:
        safe = db.replace("]", "]]")
        master.cursor().execute(f"IF DB_ID(N'{db.replace(chr(39), chr(39) * 2)}') IS NULL CREATE DATABASE [{safe}]")
    finally:
        master.close()
    log.info(f"Database '{db}' is ready.")

    # 2) schema + tables
    conn = pyodbc.connect(get_sqlserver_conn_str(), autocommit=False)
    try:
        conn.cursor().execute(DDL_FILE.read_text(encoding="utf-8"))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    log.info("gold schema and tables are ready. Now run: python run_all.py")


if __name__ == "__main__":
    main()
