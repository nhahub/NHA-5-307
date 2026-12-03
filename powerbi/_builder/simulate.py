"""Pandas re-implementation of the Power Query steps + the key DAX measures.

Used for three things: (1) check the real data against the model assumptions (unique keys, referential integrity),
(2) cross-check measure logic with independent code, (3) feed the preview renderer with real numbers.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

import semantic_model as sm

SPLIT_CHARS = " /-_.,()&+#:"


def _categorizer():
    m = sm.SKILL_CATEGORY_FN
    branches = []
    for line in m.split("\n"):
        mm = re.search(r'(?:if|else if) (.*) then "([^"]+)"', line)
        if mm:
            cond, label = mm.groups()
            parts = []
            for kind, lst in re.findall(r'(hasText|hasToken|isExact)\(\{([^}]*)\}\)', cond):
                words = re.findall(r'"([^"]*)"', lst)
                parts.append((kind, words))
            branches.append((parts, label))
    default = re.search(r'else "([^"]+)"\n\s+in', m).group(1)

    def categorize(s: str | None) -> str:
        l = (s or "").lower()
        tokens = [t for t in re.split("[" + re.escape(SPLIT_CHARS) + "]", l) if t]
        for parts, label in branches:
            for kind, words in parts:
                if kind == "hasText" and any(w in l for w in words):
                    return label
                if kind == "hasToken" and any(w in tokens for w in words):
                    return label
                if kind == "isExact" and l in words:
                    return label
        return default

    return categorize


def load_gold(gold_dir: Path) -> dict[str, pd.DataFrame]:
    return {n: pd.read_parquet(gold_dir / f"{n}.parquet") for n in
            ["fact_jobs", "fact_job_skills", "dim_company", "dim_location", "dim_skill", "dim_date"]}


def build_model(g: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Model tables exactly as the Power Query steps produce them (names as in the TMDL)."""
    # ---- Jobs
    j = g["fact_jobs"].copy()
    j["posted_at"] = pd.to_datetime(j["posted_at"], utc=True).dt.tz_localize(None)
    j["last_seen_at"] = pd.to_datetime(j["last_seen_at"])
    j["field"] = j["field"].fillna("").replace("", "Other")
    j["seniority"] = j["seniority"].fillna("").replace("", "Unspecified")
    j["source"] = j["source"].fillna("").replace("", "Unknown").str.title()
    j["posted_precision"] = j["posted_precision"].map({"day": "Exact date", "month": "Month only (approx.)"}).fillna("Unknown")
    j["skills_count"] = j["skills_count"].fillna(0).astype(int)
    j["is_tech"] = j["is_tech"].fillna(False).astype(bool)
    j["posted_date"] = j["posted_at"].dt.normalize()
    j["segment"] = np.where(j["is_tech"], "Tech & Data", "Other Fields")
    order = {"Junior": 1, "Mid": 2, "Senior": 3, "Supervisor": 4, "Manager": 5}
    j["seniority_order"] = j["seniority"].map(order).fillna(6).astype(int)
    sc = j["skills_count"]
    j["skills_band"] = np.select([sc == 0, sc <= 3, sc <= 6, sc <= 10], ["No skills listed", "1-3 skills", "4-6 skills", "7-10 skills"], "11+ skills")
    j["skills_band_order"] = np.select([sc == 0, sc <= 3, sc <= 6, sc <= 10], [0, 1, 2, 3], 4)
    j = j.rename(columns={"job_id": "Job ID", "title": "Job Title", "field": "Field", "seniority": "Seniority", "link": "Job Link",
                          "company_key": "Employer Key", "location_key": "Location Key", "date_key": "Date Key", "posted_at": "Posted At",
                          "posted_precision": "Date Precision", "last_seen_at": "Last Seen At", "skills_count": "Skills Count",
                          "source": "Source", "is_tech": "Is Tech", "posted_date": "Posted Date", "segment": "Segment",
                          "seniority_order": "Seniority Order", "skills_band": "Skills Band", "skills_band_order": "Skills Band Order"})
    # ---- Employers
    e = g["dim_company"].copy()
    e["is_confidential"] = e["is_confidential"].fillna(False).astype(bool)
    junk = {"", "n/a", "na", "unknown", "none", "null", "-", "not specified", "not disclosed", "confidential"}
    e["employer_type"] = np.where(e["is_confidential"], "Confidential",
                                  np.where(e["company_name"].fillna("").str.strip().str.lower().isin(junk), "Not disclosed", "Named employer"))
    e = e.rename(columns={"company_key": "Employer Key", "company_name": "Employer", "is_confidential": "Is Confidential", "employer_type": "Employer Type"})
    # ---- Locations
    l = g["dim_location"].copy()

    def region_clean(r):
        if r is None or (isinstance(r, float) and np.isnan(r)) or str(r).strip() == "":
            return "Unknown"
        r = str(r).strip()
        return sm.REGION_ALIASES.get(r, r)

    l["region_clean"] = l["region"].map(region_clean)
    coords = sm.GOVERNORATE_COORDS
    l["latitude"] = [coords.get(r, (None, None))[0] if c == "Egypt" else None for r, c in zip(l["region_clean"], l["country"])]
    l["longitude"] = [coords.get(r, (None, None))[1] if c == "Egypt" else None for r, c in zip(l["region_clean"], l["country"])]

    def area(row):
        c, r = row["country"], row["region_clean"]
        if c == "Unknown":
            return "Unknown"
        if c != "Egypt":
            return "International"
        if r == "Remote":
            return "Remote"
        for label, regs in sm.AREA_GROUPS:
            if r in regs:
                return label
        if r == "Unknown":
            return "Unknown"
        return "Other Egypt"

    l["area"] = l.apply(area, axis=1)
    l = l.rename(columns={"location_key": "Location Key", "country": "Country", "region_clean": "Region", "district": "District",
                          "area": "Area", "latitude": "Latitude", "longitude": "Longitude"}).drop(columns=["region"])
    # ---- Skills
    s = g["dim_skill"].copy()
    cat = _categorizer()
    s["Skill Category"] = s["skill"].map(cat)
    s = s.rename(columns={"skill_key": "Skill Key", "skill": "Skill"})
    # ---- Job Skills
    js = g["fact_job_skills"][["job_id", "skill_key"]].rename(columns={"job_id": "Job ID", "skill_key": "Skill Key"})
    # ---- Calendar
    d = pd.to_datetime(g["dim_date"]["full_date"])
    cal = pd.DataFrame({"Date": pd.date_range(d.min(), d.max(), freq="D")})
    cal["Date Key"] = cal["Date"].dt.year * 10000 + cal["Date"].dt.month * 100 + cal["Date"].dt.day
    cal["Year-Month"] = cal["Date"].dt.strftime("%Y-%m")
    cal["Month Start"] = cal["Date"].dt.to_period("M").dt.to_timestamp()
    cal["Month Label"] = cal["Date"].dt.strftime("%b %y")
    cal["Week Start"] = cal["Date"] - pd.to_timedelta(cal["Date"].dt.weekday, unit="D")
    cal["Weekday"] = cal["Date"].dt.strftime("%a")
    cal["Weekday Number"] = cal["Date"].dt.weekday + 1
    cal["Days Ago"] = (cal["Date"].max() - cal["Date"]).dt.days
    return {"Jobs": j, "Employers": e, "Locations": l, "Skills": s, "Job Skills": js, "Calendar": cal}


class Model:
    """Tiny star-schema 'engine' so measures can be evaluated with arbitrary group-bys and filters."""

    def __init__(self, gold_dir: Path) -> None:
        self.t = build_model(load_gold(gold_dir))
        j = self.t["Jobs"]
        self.flat = (j.merge(self.t["Employers"], on="Employer Key", how="left")
                      .merge(self.t["Locations"], on="Location Key", how="left")
                      .merge(self.t["Calendar"][["Date Key", "Date", "Year-Month", "Month Label", "Month Start", "Week Start", "Weekday", "Weekday Number", "Days Ago"]],
                             on="Date Key", how="left"))
        self.pairs = (self.t["Job Skills"].merge(self.flat, on="Job ID", how="inner")
                      .merge(self.t["Skills"], on="Skill Key", how="left"))

    # ---- measures on a (filtered) flat frame
    @staticmethod
    def total_jobs(f: pd.DataFrame) -> int:
        return len(f)

    @staticmethod
    def tech_jobs(f: pd.DataFrame) -> int:
        return int(f["Is Tech"].sum())

    @staticmethod
    def named_jobs(f: pd.DataFrame) -> int:
        return int((f["Employer Type"] == "Named employer").sum())

    def latest_posted(self) -> pd.Timestamp:
        return self.t["Jobs"]["Posted Date"].max()

    def jobs_window(self, f: pd.DataFrame, days: int) -> int:
        anchor = self.latest_posted()
        ok = (f["Date Precision"] == "Exact date") & (f["Posted Date"] > anchor - pd.Timedelta(days=days)) & (f["Posted Date"] <= anchor)
        return int(ok.sum())
