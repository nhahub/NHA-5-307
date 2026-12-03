import argparse
import json
import logging
import os
from datetime import date
from pathlib import Path

from config import get_minio_client

log = logging.getLogger("bronze")


def main(path: str, ingestion_date: date | None = None, replace: bool = False) -> None:
    p = Path(path)

    # 1) اتأكد إن الملف JSON سليم (من غير ما نعدّل عليه)
    with p.open(encoding="utf-8") as f:
        data = json.load(f)
    items = data if isinstance(data, list) else [data]
    log.info(f"file_ok {len(items)} records")

    # 2) تاريخ الـ scrape: silver بيستخدمه لتحويل "13 days ago" لتاريخ حقيقي
    missing = sum(1 for r in items if isinstance(r, dict) and not r.get("scraped_at"))
    if missing and ingestion_date is None:
        log.warning(
            f" {missing} records have no scraped_at. silver will date them from today's "
            f"ingestion_date, which is wrong if you scraped earlier. "
            f"Re-run with --date YYYY-MM-DD (the day you actually scraped this file)."
        )
    day = ingestion_date or date.today()

    # 3) اتصل بـ MinIO
    client = get_minio_client()
    if not client.bucket_exists("bronze"):
        client.make_bucket("bronze")

    # 4) ارفع الملف زي ما هو
    key = f"wuzzuf/ingestion_date={day}/{p.name}"
    client.fput_object("bronze", key, str(p), content_type="application/json")
    log.info(f"Uploaded: bronze/{key}")

    # 5) (اختياري) امسح نسخ نفس الملف المرفوعة قبل كده تحت تواريخ تانية
    #    ضروري لو رفعته قبل كده بتاريخ غلط: النسخة الغلط (الأحدث) كانت هتكسب في الـ dedup.
    if replace:
        for obj in client.list_objects("bronze", prefix="wuzzuf/", recursive=True):
            if obj.object_name != key and obj.object_name.rsplit("/", 1)[-1] == p.name:
                client.remove_object("bronze", obj.object_name)
                log.info(f"Removed old copy: bronze/{obj.object_name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Upload a scraped Wuzzuf JSON file to the bronze bucket.")
    ap.add_argument("path", help="path to the JSON file")
    ap.add_argument("--date", type=date.fromisoformat, default=None,
                    help="real scrape date (YYYY-MM-DD). Default: today")
    ap.add_argument("--replace", action="store_true",
                    help="delete earlier copies of this file name stored under other ingestion dates")
    a = ap.parse_args()
    main(a.path, a.date, a.replace)
