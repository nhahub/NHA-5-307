import io
import os
import pandas as pd
from minio import Minio

GOLD_BUCKET = os.getenv("MINIO_GOLD_BUCKET", "gold")

minio_client = Minio(
    os.getenv("MINIO_ENDPOINT", "localhost:9000"),
    access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
    secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin123"),
    secure=os.getenv("MINIO_SECURE", "false").lower() == "true",
)

GOLD_TABLES = [
    "dim_date",
    "dim_company",
    "dim_skill",
    "dim_location",
    "fact_jobs",
    "fact_job_skills",
]


def read_parquet_from_minio(client: Minio, bucket: str, object_name: str) -> pd.DataFrame:
    response = client.get_object(bucket, object_name)
    try:
        data = io.BytesIO(response.read())
        return pd.read_parquet(data, engine="pyarrow")
    finally:
        response.close()
        response.release_conn()


def main() -> None:
    output_dir = "gold_preview"
    os.makedirs(output_dir, exist_ok=True)

    for table_name in GOLD_TABLES:
        object_path = f"{table_name}/{table_name}.parquet"
        df = read_parquet_from_minio(minio_client, GOLD_BUCKET, object_path)

        csv_path = os.path.join(output_dir, f"{table_name}.csv")
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        print(f"Saved {csv_path} ({len(df)} rows, {len(df.columns)} cols)")


if __name__ == "__main__":
    main()