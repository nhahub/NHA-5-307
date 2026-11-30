import io
import os
import pandas as pd
from minio import Minio

SILVER_BUCKET = os.getenv("MINIO_SILVER_BUCKET", "silver")

minio_client = Minio(
    os.getenv("MINIO_ENDPOINT", "localhost:9000"),
    access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
    secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin123"),
    secure=os.getenv("MINIO_SECURE", "false").lower() == "true",
)


def read_parquet_from_minio(client, bucket, object_name):
    response = client.get_object(bucket, object_name)
    try:
        data = io.BytesIO(response.read())
        return pd.read_parquet(data, engine="pyarrow")
    finally:
        response.close()
        response.release_conn()


os.makedirs("silver_preview", exist_ok=True)

jobs_df = read_parquet_from_minio(minio_client, SILVER_BUCKET, "jobs/jobs.parquet")
skills_df = read_parquet_from_minio(minio_client, SILVER_BUCKET, "job_skills/job_skills.parquet")

jobs_df.to_csv("silver_preview/jobs_silver.csv", index=False, encoding="utf-8-sig")
skills_df.to_csv("silver_preview/job_skills_silver.csv", index=False, encoding="utf-8-sig")

print("Saved silver_preview/jobs_silver.csv and silver_preview/job_skills_silver.csv")