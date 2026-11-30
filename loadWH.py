import io
import os
import pandas as pd
import pyodbc
from minio import Minio

GOLD_BUCKET = os.getenv("MINIO_GOLD_BUCKET", "gold")

minio_client = Minio(
    os.getenv("MINIO_ENDPOINT", "localhost:9000"),
    access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
    secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin123"),
    secure=os.getenv("MINIO_SECURE", "false").lower() == "true",
)

SQLSERVER_CONN_STR = os.getenv(
    "SQLSERVER_CONN_STR",
    "DRIVER={ODBC Driver 18 for SQL Server};"
    "SERVER=LENOVO;"
    "DATABASE=JobMarketDW_Analytics;"
    "Trusted_Connection=yes;"
    "TrustServerCertificate=yes;",
)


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


def upsert_rows(cursor: pyodbc.Cursor, table: str, pk_cols: list[str], cols: list[str], df: pd.DataFrame) -> None:
    if df.empty:
        return

    df = df[cols].drop_duplicates(subset=pk_cols, keep="last").copy()
    non_pk_cols = [c for c in cols if c not in pk_cols]

    on_clause = " AND ".join([f"target.[{c}] = source.[{c}]" for c in pk_cols])
    placeholders = ", ".join(["?" for _ in cols])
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

    if not tables["fact_jobs"].empty and "job_id" in tables["fact_jobs"].columns:
        before_cnt = len(tables["fact_jobs"])
        tables["fact_jobs"] = tables["fact_jobs"][
            tables["fact_jobs"]["job_id"].notna()
            & (tables["fact_jobs"]["job_id"].astype(str).str.strip() != "")
        ].copy()
        dropped_cnt = before_cnt - len(tables["fact_jobs"])
        if dropped_cnt > 0:
            print(f"Skipped {dropped_cnt} row(s) with null/empty job_id in fact_jobs.")

    if not tables["fact_jobs"].empty and not tables["fact_job_skills"].empty:
        valid_jobs = set(tables["fact_jobs"]["job_id"].dropna())
        tables["fact_job_skills"] = tables["fact_job_skills"][
            tables["fact_job_skills"]["job_id"].isin(valid_jobs)
        ].copy()

    conn = pyodbc.connect(SQLSERVER_CONN_STR, autocommit=False)

    try:
        with conn.cursor() as cur:
            cur.fast_executemany = True

            upsert_rows(
                cur, "dim_date", ["date_key"],
                ["date_key", "full_date", "year", "month", "month_name", "day", "day_of_week"],
                tables["dim_date"],
            )
            upsert_rows(
                cur, "dim_company", ["company_key"],
                ["company_key", "company_name"],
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
                [
                    "surrogate_key", "job_id", "title", "field", "is_tech",
                    "seniority", "link", "company_key", "location_key",
                    "date_key", "posted_at", "skills_count"
                ],
                tables["fact_jobs"],
            )
            upsert_rows(
                cur, "fact_job_skills", ["job_id", "skill_key"],
                ["surrogate_key", "job_id", "skill_key", "company_key", "date_key"],
                tables["fact_job_skills"],
            )
        conn.commit()
        print("Loaded Gold layer from MinIO to SQL Server successfully.")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()