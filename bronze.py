import json
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from minio import Minio

load_dotenv()


def main(path: str, source: str = "wuzzuf") -> None:
    p = Path(path)
    with p.open(encoding="utf-8") as f:
        data = json.load(f) 
    n = len(data) if isinstance(data, list) else 1
    print(f"file_ok{n}")

    client = Minio(
        os.getenv("MINIO_ENDPOINT", "localhost:9000"),
        access_key=os.getenv("MINIO_ROOT_USER"),
        secret_key=os.getenv("MINIO_ROOT_PASSWORD"),
        secure=False, 
    )
    if not client.bucket_exists("bronze"):
      client.make_bucket("bronze")
    key = f"{source}/ingestion_date={date.today()}/{p.name}"
    client.fput_object("bronze", key, str(p), content_type="application/json") 
    print(f"Download successfully: bronze/{key}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("using: python scripts/load_json_to_bronze.py <path-to-json> <source>")
    main(sys.argv[1], sys.argv[2])
