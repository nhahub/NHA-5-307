import hashlib
import io
import logging
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # must be set before numpy/pandas load: avoids an OpenBLAS thread crash on some Windows PCs
import pandas as pd
from minio import Minio
from config import get_minio_client

log = logging.getLogger("gold")

SILVER_BUCKET = os.getenv("MINIO_SILVER_BUCKET", "silver")
GOLD_BUCKET = os.getenv("MINIO_GOLD_BUCKET", "gold")

minio_client = get_minio_client()


def read_parquet_from_minio(client, bucket, object_name):
    response = client.get_object(bucket, object_name)
    try:
        data = io.BytesIO(response.read())
        return pd.read_parquet(data, engine="pyarrow")
    finally:
        response.close()
        response.release_conn()
def _stable_key(value: str) -> int:
    normalized = str(value).strip().lower()
    digest = hashlib.md5(normalized.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _get_company_series(jobs_df: pd.DataFrame) -> pd.Series:
    for col in ["company", "company_name", "companyName"]:
        if col in jobs_df.columns:
            return jobs_df[col].fillna("Unknown").astype(str).str.strip().replace("", "Unknown")
    return pd.Series(["Unknown"] * len(jobs_df), index=jobs_df.index)


def build_dimensions(jobs_df: pd.DataFrame, skills_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    dims: dict[str, pd.DataFrame] = {}

    # 1. dim_date
    posted_dt = pd.to_datetime(jobs_df.get("posted_at"), errors="coerce", utc=True).dt.tz_convert(None)
    valid_dates = pd.Series(posted_dt.dropna().dt.normalize().unique()).sort_values().reset_index(drop=True)
    dim_date = pd.DataFrame({
        "date_key": valid_dates.dt.strftime("%Y%m%d").astype(int),
        "full_date": valid_dates,
        "year": valid_dates.dt.year,
        "month": valid_dates.dt.month,
        "month_name": valid_dates.dt.month_name(),
        "day": valid_dates.dt.day,
        "day_of_week": valid_dates.dt.day_name(),
    })
    dims["dim_date"] = dim_date

    # 2. dim_company
    companies = _get_company_series(jobs_df).unique()
    companies = sorted([c for c in companies if c]) or ["Unknown"]
    dim_company = pd.DataFrame({"company_name": companies})
    dim_company.insert(0, "company_key", dim_company["company_name"].map(_stable_key))
    # keys ignore case ("Acme" == "ACME"), so keep one row per key or the primary key would repeat
    dim_company = dim_company.drop_duplicates(subset="company_key", keep="first").reset_index(drop=True)
    # "Confidential" is many hidden employers, not one company: flag it so BI can exclude it from rankings
    confidential = dim_company["company_name"].str.lower().str.match(r"^confidential(?:\s+company)?$")
    dim_company["is_confidential"] = confidential.astype(bool)
    dims["dim_company"] = dim_company

    # 3. dim_skill
    if not skills_df.empty and "skill" in skills_df.columns:
        skills = skills_df["skill"].dropna().astype(str).str.strip()
        skills = sorted(skills[skills != ""].unique())
        dim_skill = pd.DataFrame({"skill": skills})
        dim_skill.insert(0, "skill_key", dim_skill["skill"].map(_stable_key))
        # "SQL" and "sql" hash to the same key -> keep one row per key
        dim_skill = dim_skill.drop_duplicates(subset="skill_key", keep="first").reset_index(drop=True)
    else:
        dim_skill = pd.DataFrame(columns=["skill_key", "skill"])
    dims["dim_skill"] = dim_skill

    # 4. dim_location
    loc_cols = [c for c in ["country", "region", "district"] if c in jobs_df.columns]
    if loc_cols:
        dim_location = jobs_df[loc_cols].copy()
        for col in loc_cols:
            dim_location[col] = dim_location[col].fillna("Unknown").astype(str).str.strip().replace("", "Unknown")
        dim_location = dim_location.drop_duplicates().reset_index(drop=True)
    else:
        dim_location = pd.DataFrame({"location": ["Unknown"]})
        loc_cols = ["location"]

    dim_location["location_key"] = dim_location[loc_cols].agg("|".join, axis=1).map(_stable_key)
    dim_location = dim_location.drop_duplicates(subset="location_key", keep="first")  # same case-insensitive key rule
    dim_location = dim_location[["location_key"] + loc_cols].sort_values("location_key").reset_index(drop=True)
    dims["dim_location"] = dim_location

    return dims
def build_facts(
    jobs_df: pd.DataFrame,
    skills_df: pd.DataFrame,
    dims: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    facts: dict[str, pd.DataFrame] = {}
    df = jobs_df.copy()

    # company_key
    company_series = _get_company_series(df)
    df["company_key"] = company_series.map(_stable_key).astype("int64")  # same rule as dim_company

    # location_key
    loc_cols = [c for c in ["country", "region", "district"] if c in df.columns]
    if loc_cols:
        for col in loc_cols:
            df[col] = df[col].fillna("Unknown").astype(str).str.strip().replace("", "Unknown")
        df["location_key"] = df[loc_cols].agg("|".join, axis=1).map(_stable_key).astype("int64")
    else:
        df["location_key"] = int(_stable_key("Unknown"))

    # date_key
    posted_dt = pd.to_datetime(df.get("posted_at"), errors="coerce", utc=True).dt.tz_convert(None)
    df["date_key"] = pd.to_numeric(posted_dt.dt.strftime("%Y%m%d"), errors="coerce").astype("Int64")

    # last_seen_at: when the newest scrape saw this posting (lets BI treat old postings as probably closed)
    if "scraped_at" in df.columns:
        df["last_seen_at"] = pd.to_datetime(df["scraped_at"], errors="coerce", utc=True).dt.tz_convert(None).dt.floor("s")

    # skills_count لكل job_id
    if not skills_df.empty and {"job_id", "skill"}.issubset(skills_df.columns):
        skill_counts = (
            skills_df.dropna(subset=["skill"])
            .assign(skill_clean=lambda x: x["skill"].astype(str).str.strip())
            .query("skill_clean != ''")
            .groupby("job_id")["skill_clean"]
            .nunique()
            .rename("skills_count")
        )
        df = df.merge(skill_counts, on="job_id", how="left")
        df["skills_count"] = df["skills_count"].fillna(0).astype("int64")
    else:
        df["skills_count"] = 0

    if "in_scope" in df.columns:
        df["is_tech"] = df["in_scope"].fillna(False).astype(bool)
    fact_job_cols = [
        col
        for col in [
            "job_id",
            "title",
            "field",
            "seniority",
            "link",
            "company_key",
            "location_key",
            "date_key",
            "posted_at",
            "posted_precision",
            "last_seen_at",
            "skills_count",
            "source",
            "is_tech",
        ]
        if col in df.columns
    ]
    fact_jobs = df[fact_job_cols].drop_duplicates(subset=["job_id"]).reset_index(drop=True)
    facts["fact_jobs"] = fact_jobs

    # fact_job_skills
    if not skills_df.empty and {"job_id", "skill"}.issubset(skills_df.columns):
        fjs = skills_df[["job_id", "skill"]].dropna(subset=["skill"]).copy()
        fjs["skill_clean"] = fjs["skill"].astype(str).str.strip()
        fjs = fjs[fjs["skill_clean"] != ""]
        fjs["skill_key"] = fjs["skill_clean"].map(_stable_key).astype("int64")

        job_meta = fact_jobs[[c for c in ["job_id", "company_key", "date_key"] if c in fact_jobs.columns]]
        fjs = fjs.merge(job_meta, on="job_id", how="left")
        fjs = fjs[["job_id", "skill_key"] + [c for c in ["company_key", "date_key"] if c in fjs.columns]]
        fjs = fjs.drop_duplicates().reset_index(drop=True)
    else:
        fjs = pd.DataFrame(columns=["job_id", "skill_key", "company_key", "date_key"])

    facts["fact_job_skills"] = fjs
    return facts
def write_parquet_to_minio(client, bucket: str, object_name: str, df: pd.DataFrame) -> None:
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)

    buffer = io.BytesIO()
    df.to_parquet(buffer, engine="pyarrow", index=False)
    buffer.seek(0)
    data_bytes = buffer.getvalue()

    client.put_object(
        bucket_name=bucket,
        object_name=object_name,
        data=io.BytesIO(data_bytes),
        length=len(data_bytes),
        content_type="application/octet-stream",
    )


def apply_scope(jobs_df: pd.DataFrame, skills_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep every job by default (fact_jobs.is_tech tells data/tech jobs apart, so Power BI filters on it).
    Set GOLD_INCLUDE_ALL=false to keep only data/tech jobs (silver's in_scope flag) as before."""
    if os.getenv("GOLD_INCLUDE_ALL", "true").lower() == "true" or "in_scope" not in jobs_df.columns:
        return jobs_df, skills_df
    before = len(jobs_df)
    jobs_df = jobs_df[jobs_df["in_scope"].fillna(False)].reset_index(drop=True)
    skills_df = skills_df[skills_df["job_id"].isin(jobs_df["job_id"])].reset_index(drop=True)
    log.info(f"Scope filter: kept {len(jobs_df)} of {before} jobs ({len(skills_df)} job-skill rows)")
    return jobs_df, skills_df


def main() -> None:
    jobs_df = read_parquet_from_minio(minio_client, SILVER_BUCKET, "jobs/jobs.parquet")
    skills_df = read_parquet_from_minio(minio_client, SILVER_BUCKET, "job_skills/job_skills.parquet")
    jobs_df, skills_df = apply_scope(jobs_df, skills_df)

    dims = build_dimensions(jobs_df, skills_df)
    facts = build_facts(jobs_df, skills_df, dims)

    all_tables = {**dims, **facts}
    for table_name, table_df in all_tables.items():
        object_path = f"{table_name}/{table_name}.parquet"
        write_parquet_to_minio(minio_client, GOLD_BUCKET, object_path, table_df)
        log.info(f"Uploaded {GOLD_BUCKET}/{object_path} -> rows: {len(table_df)}")


if __name__ == "__main__":
    main()