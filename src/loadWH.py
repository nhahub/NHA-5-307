import io
import logging
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # must be set before numpy/pandas load: avoids an OpenBLAS thread crash on some Windows PCs
import pandas as pd
import pyodbc
from minio import Minio
from config import get_minio_client, get_sqlserver_conn_str

log = logging.getLogger("loadWH")

GOLD_BUCKET = os.getenv("MINIO_GOLD_BUCKET", "gold")

minio_client = get_minio_client()


def read_gold_table(client: Minio, bucket: str, table_name: str) -> pd.DataFrame:
    obj_name = f"{table_name}/{table_name}.parquet"
    resp = client.get_object(bucket, obj_name)
    try:
        return pd.read_parquet(io.BytesIO(resp.read()), engine="pyarrow")
    finally:
        resp.close()
        resp.release_conn()


def to_py_val(val):
    if pd.isna(val):
        return None
    if isinstance(val, pd.Timestamp):
        return val.to_pydatetime()
    return val.item() if hasattr(val, "item") else val


# Gold is rebuilt from ALL of bronze on every run, so it is a full snapshot. MERGE alone only inserts/updates:
# a job that dropped out of the snapshot (removed as a cross-source duplicate, out of scope, a skill no longer
# matched) would stay in SQL Server forever. Clearing the gold tables first, inside the same transaction as the
# reload, makes SQL Server mirror the snapshot; if anything fails the whole transaction is rolled back.
# Set GOLD_FULL_REFRESH=false to go back to merge-only behaviour.
FULL_REFRESH = os.getenv("GOLD_FULL_REFRESH", "true").lower() == "true"
CLEAR_ORDER = ["fact_job_skills", "fact_jobs", "dim_date", "dim_company", "dim_skill", "dim_location"]  # FK safe


def clear_gold(cursor: pyodbc.Cursor) -> None:
    for table in CLEAR_ORDER:
        cursor.execute(f"DELETE FROM gold.[{table}]")


# Longest value each text column accepts (see sql/create_warehouse.sql). Longer values are cut instead of failing the load.
MAX_LEN = {"link": 2000, "title": 500, "company_name": 400, "skill": 200, "district": 100, "region": 100,
           "country": 100, "field": 100, "seniority": 50, "source": 30, "job_id": 50}


def is_text_column(series: pd.Series) -> bool:
    return pd.api.types.is_string_dtype(series) or series.dtype == object


def merge_placeholders(df: pd.DataFrame, cols: list[str]) -> str:
    """One placeholder per column. Text columns are CAST: in `USING (VALUES (?, ...))` the ODBC driver sizes a text
    parameter from the column's first rows (here 255 characters), so one long value (a percent-encoded Arabic
    URL) later in the load raised 'String data, right truncation'."""
    return ", ".join(["CAST(? AS NVARCHAR(4000))" if is_text_column(df[c]) else "?" for c in cols])


def upsert_rows(cursor: pyodbc.Cursor, table: str, pk_cols: list[str], cols: list[str], df: pd.DataFrame) -> None:
    if df.empty:
        return

    df = df[cols].drop_duplicates(subset=pk_cols, keep="last").copy()
    for col, limit in MAX_LEN.items():
        if col in df.columns and is_text_column(df[col]):
            df[col] = df[col].map(lambda v, n=limit: v[:n] if isinstance(v, str) else v)
    non_pk_cols = [c for c in cols if c not in pk_cols]

    on_clause = " AND ".join([f"target.[{c}] = source.[{c}]" for c in pk_cols])
    placeholders = merge_placeholders(df, cols)
    col_list = ", ".join([f"[{c}]" for c in cols])
    source_col_list = ", ".join([f"source.[{c}]" for c in cols])

    if non_pk_cols:
        update_set = ", ".join([f"target.[{c}] = source.[{c}]" for c in non_pk_cols])
        merge_sql = f"""
        MERGE gold.[{table}] AS target
        USING (VALUES ({placeholders})) AS source ({col_list})
            ON {on_clause}
        WHEN MATCHED THEN
            UPDATE SET {update_set}
        WHEN NOT MATCHED BY TARGET THEN
            INSERT ({col_list})
            VALUES ({source_col_list});
        """
    else:
        merge_sql = f"""
        MERGE gold.[{table}] AS target
        USING (VALUES ({placeholders})) AS source ({col_list})
            ON {on_clause}
        WHEN NOT MATCHED BY TARGET THEN
            INSERT ({col_list})
            VALUES ({source_col_list});
        """

    rows = [tuple(to_py_val(v) for v in row) for row in df.itertuples(index=False, name=None)]
    cursor.executemany(merge_sql, rows)


def main() -> None:
    tables = {
        "dim_date": read_gold_table(minio_client, GOLD_BUCKET, "dim_date"),
        "dim_company": read_gold_table(minio_client, GOLD_BUCKET, "dim_company"),
        "dim_skill": read_gold_table(minio_client, GOLD_BUCKET, "dim_skill"),
        "dim_location": read_gold_table(minio_client, GOLD_BUCKET, "dim_location"),
        "fact_jobs": read_gold_table(minio_client, GOLD_BUCKET, "fact_jobs"),
        "fact_job_skills": read_gold_table(minio_client, GOLD_BUCKET, "fact_job_skills"),
    }

    # لو في job_id في fact_job_skills مش موجود في fact_jobs لتفادي خطأ Foreign Key
    if not tables["fact_jobs"].empty and not tables["fact_job_skills"].empty:
        valid_jobs = set(tables["fact_jobs"]["job_id"].dropna())
        tables["fact_job_skills"] = tables["fact_job_skills"][
            tables["fact_job_skills"]["job_id"].isin(valid_jobs)
        ].copy()

    conn = pyodbc.connect(get_sqlserver_conn_str(), autocommit=False)

    try:
        with conn.cursor() as cur:
            cur.fast_executemany = True  # must be set on the cursor that runs executemany
            if FULL_REFRESH:
                if tables["fact_jobs"].empty:
                    log.warning("Gold fact_jobs is empty; skipping the full refresh so SQL Server is not wiped.")
                else:
                    clear_gold(cur)
            # ترتيب التحميل مهم جداً بسبب Foreign Keys
            upsert_rows(
                cur, "dim_date", ["date_key"],
                ["date_key", "full_date", "year", "month", "month_name", "day", "day_of_week"],
                tables["dim_date"],
            )
            upsert_rows(
                cur, "dim_company", ["company_key"],
                ["company_key", "company_name", "is_confidential"],
                tables["dim_company"],
            )
            upsert_rows(
                cur, "dim_skill", ["skill_key"],
                ["skill_key", "skill"],
                tables["dim_skill"],
            )
            upsert_rows(
                cur, "dim_location", ["location_key"],
                ["location_key", "country", "region", "district"],
                tables["dim_location"],
            )
            upsert_rows(
                cur, "fact_jobs", ["job_id"],
                ["job_id", "title", "field", "seniority", "link", "company_key", "location_key", "date_key", "posted_at", "posted_precision", "last_seen_at", "skills_count", "source", "is_tech"],
                tables["fact_jobs"],
            )
            upsert_rows(
                cur, "fact_job_skills", ["job_id", "skill_key"],
                ["job_id", "skill_key", "company_key", "date_key"],
                tables["fact_job_skills"],
            )
        conn.commit()
        log.info("Loaded Gold layer from MinIO to SQL Server successfully.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()