"""Evaluates the report's measures with pandas (independent re-implementation of the DAX) so the preview shows real numbers.

A *context* is (F, Pp): F = job rows currently visible, Pp = job-skill rows currently visible.
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd

import semantic_model as SM
from simulate import Model

FMT = {m.name: m.fmt for m in SM.build_measures()}
NAN = float("nan")


def isnan(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NaT


def fmt_value(name: str, v) -> str:
    if isnan(v):
        return ""
    f = FMT.get(name)
    if isinstance(v, str):
        return v
    if f == "0.0%":
        return f"{v * 100:.1f}%"
    if f in ("#,0", "0"):
        return f"{int(round(v)):,}" if f == "#,0" else f"{int(round(v))}"
    if f == "0.0":
        return f"{v:.1f}"
    if f == "0.00":
        return f"{v:.2f}"
    if f == "dd mmm yyyy":
        return pd.Timestamp(v).strftime("%d %b %Y")
    if f == "dd mmm yyyy hh:nn":
        return pd.Timestamp(v).strftime("%d %b %Y %H:%M")
    return str(v)


class Ev:
    def __init__(self, model: Model, refreshed: dt.datetime | None = None) -> None:
        self.m = model
        self.flat = model.flat
        self.pairs = model.pairs
        self.anchor = model.latest_posted()
        self.newest = model.t["Jobs"]["Last Seen At"].max()
        self.refreshed = refreshed or dt.datetime(2026, 11, 28, 20, 41)

    # ---- contexts ----------------------------------------------------------------------------------
    def root(self, segment: str | None = None):
        F, Pp = self.flat, self.pairs
        if segment:
            F, Pp = F[F["Segment"] == segment], Pp[Pp["Segment"] == segment]
        return F, Pp

    def groups(self, F, Pp, cat: tuple[str, str]):
        """Split a context by a category column -> list of (key, F_g, Pp_g)."""
        table, col = cat
        out = []
        if table == "Skills":
            for key, g in Pp.groupby(col, dropna=True):
                ids = g["Job ID"].unique()
                out.append((key, F[F["Job ID"].isin(ids)], g))
            return out
        for key, g in F.groupby(col, dropna=True, observed=True):
            out.append((key, g, Pp[Pp["Job ID"].isin(g["Job ID"])]))
        return out

    # ---- measures ----------------------------------------------------------------------------------
    def val(self, name: str, F: pd.DataFrame, Pp: pd.DataFrame, parent=None):  # noqa: C901 - one big switch on purpose
        n = len(F)
        named = F[F["Employer Type"] == "Named employer"]
        tech = F[F["Is Tech"]]
        exact = F[F["Date Precision"] == "Exact date"]
        if name == "Total Jobs":
            return n if n else NAN
        if name == "Tech Jobs":
            return len(tech) if len(tech) else NAN
        if name == "Other Jobs":
            return n - len(tech)
        if name == "Tech Share":
            return len(tech) / n if n else NAN
        if name == "Tech Share of Market":
            base = self.flat                                   # REMOVEFILTERS(Jobs[Segment])
            return len(tech) / len(base) if len(base) else NAN
        if name == "Monthly Jobs":
            first = (self.anchor.replace(day=1) - pd.DateOffset(months=11))
            ms = F["Month Start"].min()
            return n if (n and pd.notna(ms) and ms >= first) else NAN
        if name == "Weekly Jobs":
            first = self.anchor - pd.Timedelta(days=self.anchor.weekday()) - pd.Timedelta(days=84)
            ws = F["Week Start"].min()
            return len(exact) if (len(exact) and pd.notna(ws) and ws >= first) else NAN
        if name == "Named Employer Jobs":
            return len(named) if len(named) else NAN
        if name == "Hiring Employers":
            return named["Employer Key"].nunique() if len(named) else NAN
        if name == "Tech Employers":
            t = named[named["Is Tech"]]
            return t["Employer Key"].nunique() if len(t) else NAN
        if name == "Avg Jobs per Employer":
            h = named["Employer Key"].nunique()
            return len(named) / h if h else NAN
        if name == "Governorates Covered":
            e = F[(F["Country"] == "Egypt") & ~F["Region"].isin(["Unknown", "Remote"])]
            return e["Region"].nunique()
        if name == "Fields Covered":
            return F["Field"].nunique()
        if name == "Sources Active":
            return F["Source"].nunique()
        if name == "Share of Jobs":
            base = parent[0] if parent else F
            return n / len(base) if len(base) else NAN
        if name == "Egypt Jobs":
            k = (F["Country"] == "Egypt").sum()
            return int(k) if k else NAN
        if name == "Remote Jobs":
            k = (F["Region"] == "Remote").sum()
            return int(k) if k else NAN
        if name == "Latest Posted Date":
            return self.anchor
        if name == "Newest Scrape Date":
            return self.newest
        if name == "Last Refresh":
            return pd.Timestamp(self.refreshed)
        if name in ("Jobs Last 7 Days", "Jobs Last 30 Days"):
            d = 7 if "7" in name else 30
            k = ((exact["Posted Date"] > self.anchor - pd.Timedelta(days=d)) & (exact["Posted Date"] <= self.anchor)).sum()
            return int(k) if k else NAN
        if name == "Tech Jobs Last 30 Days":
            return self.val("Jobs Last 30 Days", tech, Pp)
        if name == "Avg Daily Postings (30D)":
            k = self.val("Jobs Last 30 Days", F, Pp)
            return NAN if isnan(k) else k / 30
        if name == "Jobs Latest Day":
            k = (exact["Posted Date"] == self.anchor).sum()
            return int(k) if k else NAN
        if name == "Exact Date Jobs":
            return len(exact) if len(exact) else NAN
        if name == "Daily Jobs":                              # evaluated per Calendar[Date] group by the caller
            return len(exact) if len(exact) else NAN
        if name == "Active Listings":
            k = (F["Last Seen At"] >= self.newest - pd.Timedelta(days=7)).sum()
            return int(k) if k else NAN
        if name == "Last Seen":
            return F["Last Seen At"].max() if n else NAN
        if name == "Skills Tracked":
            return Pp["Skill Key"].nunique() if len(Pp) else NAN
        if name == "Skill Mentions":
            return len(Pp) if len(Pp) else NAN
        if name == "Jobs With Skills":
            k = (F["Skills Count"] > 0).sum()
            return int(k) if k else NAN
        if name == "Skills Coverage":
            return (F["Skills Count"] > 0).sum() / n if n else NAN
        if name == "Avg Skills per Job":
            k = (F["Skills Count"] > 0).sum()
            return len(Pp) / k if k else NAN
        if name == "Skill Demand %":
            base = parent[0] if parent else F
            k = (base["Skills Count"] > 0).sum()
            return len(Pp) / k if k else NAN
        if name == "Jobs With Seniority":
            k = (F["Seniority"] != "Unspecified").sum()
            return int(k) if k else NAN
        if name == "% Seniority Stated":
            return (F["Seniority"] != "Unspecified").sum() / n if n else NAN
        if name == "% With Posted Date":
            return F["Posted Date"].notna().sum() / n if n else NAN
        if name == "% Exact Posted Date":
            return len(exact) / n if n else NAN
        if name == "% Named Employer":
            return len(named) / n if n else NAN
        if name == "% Known Region":
            return (F["Region"] != "Unknown").sum() / n if n else NAN
        if name == "Map Latitude":
            return F["Latitude"].mean() if F["Latitude"].notna().any() else NAN
        if name == "Map Longitude":
            return F["Longitude"].mean() if F["Longitude"].notna().any() else NAN
        if name == "Bubble Size":
            return math.sqrt(n) if n else NAN
        if name == "Top 15 Employers Share":
            if not len(named):
                return NAN
            top = named.groupby("Employer Key").size().sort_values(ascending=False).head(15).sum()
            return top / len(named)
        # ---- text
        if name == "Data Through Label":
            return "Postings up to " + self.anchor.strftime("%d %b %Y")
        if name == "Last Refresh Label":
            return "Report refreshed " + self.refreshed.strftime("%d %b %Y, %H:%M")
        if name == "Selection Label":
            return f"Showing {n:,} of {len(self.flat):,} postings"
        if name == "Insight Recent":
            return f"{self.val('Jobs Last 7 Days', F, Pp) or 0:,.0f} postings in the last 7 days, {self.val('Jobs Last 30 Days', F, Pp) or 0:,.0f} in the last 30 days"
        if name in ("Insight Tech", "Insight Tech Market"):
            if name == "Insight Tech":
                return f"Tech & Data roles are {len(tech) / n * 100:.1f}% of listings ({len(tech):,} of {n:,})"
            base = self.flat
            return f"Tech & Data roles are {len(tech) / len(base) * 100:.1f}% of all listings ({len(tech):,} of {len(base):,})"
        if name == "Insight Field":
            vc = F["Field"].value_counts()
            top = sorted(vc.items(), key=lambda kv: (-kv[1], kv[0]))[0]
            return f"{top[0]} leads with {top[1]:,} openings ({top[1] / n * 100:.1f}%)"
        if name == "Insight Region":
            e = F[~F["Region"].isin(["Unknown", "Remote"])]
            top = sorted(e["Region"].value_counts().items(), key=lambda kv: (-kv[1], kv[0]))[0]
            return f"{top[0]} is the hottest market with {top[1]:,} openings ({top[1] / n * 100:.1f}%)"
        if name == "Insight Employer":
            top = sorted(named["Employer"].value_counts().items(), key=lambda kv: (-kv[1], kv[0]))[0]
            return f"{top[0]} is hiring the most with {top[1]:,} open roles"
        if name == "Insight Skill":
            top = sorted(Pp["Skill"].value_counts().items(), key=lambda kv: (-kv[1], kv[0]))[0]
            return f"{top[0]} is the most requested skill ({top[1]:,} jobs)"
        raise KeyError(f"measure {name} is not implemented in the preview evaluator")

    # ---- ranked measures (Top N) -------------------------------------------------------------------
    TOPN = {"Top 15 Skills": ("Skill Mentions", 15), "Top 15 Employers": ("Named Employer Jobs", 15), "Top 12 Regions": ("Total Jobs", 12)}

    def table(self, F, Pp, cat: tuple[str, str], measures: list[str], sort=None, parent=None) -> pd.DataFrame:
        """One row per category member, one column per measure (NaN rows dropped like a Power BI visual does)."""
        rows = []
        grp = self.groups(F, Pp, cat)
        parent = parent or (F, Pp)
        for key, Fg, Pg in grp:
            rec = {"key": key}
            for mname in measures:
                if mname in self.TOPN:
                    base, _ = self.TOPN[mname]
                    rec[mname] = self.val(base, Fg, Pg, parent)
                    if mname == "Top 12 Regions" and key in ("Unknown", "Remote"):
                        rec[mname] = NAN
                else:
                    rec[mname] = self.val(mname, Fg, Pg, parent)
            rows.append(rec)
        df = pd.DataFrame(rows)
        if df.empty:
            return df
        for mname in measures:
            if mname in self.TOPN:
                n = self.TOPN[mname][1]
                ranked = df[mname].rank(ascending=False, method="min")
                df.loc[ranked > n, mname] = NAN
        df = df.dropna(subset=measures, how="all") if measures else df
        return df
