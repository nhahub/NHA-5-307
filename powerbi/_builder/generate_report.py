"""Generates the whole Power BI project (PBIP): semantic model (TMDL) + report (PBIR) + theme + pictures.

    python3 generate_report.py <powerbi_dir> [--server localhost] [--database JobMarketDW]

Result:  <powerbi_dir>/JobMarket.pbip
         <powerbi_dir>/JobMarket.SemanticModel/   (tables, relationships, measures, Power Query)
         <powerbi_dir>/JobMarket.Report/          (10 pages, theme, backgrounds, logos)
"""
from __future__ import annotations

import argparse
import json
import shutil
import uuid
from pathlib import Path

import make_map
import pages as P
import pbir
import semantic_model as SM
import theme as T

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets_out" if (HERE / "assets_out").is_dir() else HERE.parent / "assets_out"
BASE_THEME = ASSETS / "BaseThemes" / "CY26SU07.json"
THEME_FILE = "JobMarketLuxe.json"
IMAGES = ["bg_cover.jpg", "cover_mcit.png", "cover_rowad.png", "bg_aurora.jpg", "bg_gold.jpg", "bg_multicolor.jpg", "bg_solar.jpg", "bg_navy.png", "badge_partners.png", "egypt_map.png",
          *[f"{p}_{k}.png" for k, (_, p) in __import__("make_assets").TILES.items()]]


def jdump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def guid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "jobmarket-wuzzuf-depi/" + name))


def report_json() -> dict:
    ver = {"visual": "2.11.0", "report": "3.4.0", "page": "2.3.1"}
    return {
        "$schema": pbir.REPORT_SCHEMA,
        "themeCollection": {
            "baseTheme": {"name": "CY26SU07", "reportVersionAtImport": ver, "type": "SharedResources"},
            "customTheme": {"name": THEME_FILE, "reportVersionAtImport": ver, "type": "RegisteredResources"},
        },
        "objects": {
            "section": [{"properties": {"verticalAlignment": pbir.S("Top")}}],
            "outspacePane": [{"properties": {"expanded": pbir.B(False)}}],
        },
        "resourcePackages": [
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": THEME_FILE, "path": THEME_FILE, "type": "CustomTheme"}] +
                      [{"name": n, "path": n, "type": "Image"} for n in IMAGES]},
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": "CY26SU07", "path": "BaseThemes/CY26SU07.json", "type": "BaseTheme"}]},
        ],
        "settings": {
            "useStylableVisualContainerHeader": True,
            "exportDataMode": "AllowSummarized",
            "defaultDrillFilterOtherVisuals": True,
            "allowChangeFilterTypes": True,
            "useEnhancedTooltips": True,
            "useDefaultAggregateDisplayName": True,
        },
    }


def expand_cards(visuals):
    """A card with a caption becomes a caption-free card plus a small text box on top of it.
    The card then centres its value in the whole panel, so nothing is clipped by a caption area."""
    import dataclasses
    out = []
    for v in visuals:
        if v.kind == "card" and v.title:
            label_color = v.opts.get("title_color", T.TEXT2)
            out.append(dataclasses.replace(v, title=None, alt=v.alt or v.title))
            out.append(pbir.Vis("text", v.name + "_cap", v.x + 8, v.y + 4, v.w - 16, 22, panel=False, alt=v.title,
                                paragraphs=[pbir.para(pbir.run(v.title.upper(), v.opts.get("title_size", 9), label_color, bold=True))]))
        else:
            out.append(v)
    return out


def write_report(root: Path) -> list[pbir.Page]:
    rep = root / "JobMarket.Report"
    if rep.exists():
        shutil.rmtree(rep)
    defn = rep / "definition"
    pages = P.build_pages()
    keys = [p.key for p in pages]
    assert len(set(keys)) == len(keys)
    page_ids = {p.key: p.pid for p in pages}

    jdump(rep / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": "JobMarket"},
        "config": {"version": "2.0", "logicalId": guid("report")}})
    jdump(rep / "definition.pbir", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json",
        "version": "4.0",
        "datasetReference": {"byPath": {"path": "../JobMarket.SemanticModel"}, "byConnection": None}})
    jdump(defn / "version.json", {"$schema": pbir.VERSION_SCHEMA, "version": "2.0.0"})
    jdump(defn / "report.json", report_json())
    jdump(defn / "pages" / "pages.json", {"$schema": pbir.PAGES_SCHEMA, "pageOrder": [p.pid for p in pages],
                                          "activePageName": pages[0].pid})
    for p in pages:
        pdir = defn / "pages" / p.pid
        jdump(pdir / "page.json", pbir.page_json(p))
        names = set()
        for i, v in enumerate(expand_cards(p.visuals)):
            assert v.name not in names, f"duplicate visual name {v.name} on {p.key}"
            names.add(v.name)
            if i == 0:                                           # background picture
                z, tab = 0, -1
            else:
                z, tab = 1000 + i * 10, i * 10
            vj = pbir.visual_json(v, z, tab, page_ids, p.key)
            jdump(pdir / "visuals" / vj["name"] / "visual.json", vj)

    res = rep / "StaticResources"
    jdump(res / "RegisteredResources" / THEME_FILE, T.theme_json("JobMarketLuxe"))
    (res / "SharedResources" / "BaseThemes").mkdir(parents=True, exist_ok=True)
    shutil.copy(BASE_THEME, res / "SharedResources" / "BaseThemes" / "CY26SU07.json")
    make_map.main(ASSETS / "egypt_map.png", int(P.MAP_W), int(P.MAP_H), *P.MAP_AXES)
    for n in IMAGES:
        shutil.copy(ASSETS / n, res / "RegisteredResources" / n)
    return pages


def write_project(root: Path, server: str, database: str) -> list[pbir.Page]:
    root.mkdir(parents=True, exist_ok=True)
    sem = root / "JobMarket.SemanticModel"
    if sem.exists():
        shutil.rmtree(sem)
    SM.write_semantic_model(root, name="JobMarket")
    # connection defaults (the user can still change them in Power BI: Transform data > Edit parameters)
    exp = sem / "definition" / "expressions.tmdl"
    txt = exp.read_text(encoding="utf-8")
    txt = txt.replace('expression ServerName = "localhost"', f'expression ServerName = "{server}"')
    txt = txt.replace('expression DatabaseName = "JobMarketDW"', f'expression DatabaseName = "{database}"')
    exp.write_text(txt, encoding="utf-8")
    pages = write_report(root)
    jdump(root / "JobMarket.pbip", {"version": "1.0", "artifacts": [{"report": {"path": "JobMarket.Report"}}], "settings": {"enableAutoRecovery": True}})
    (root / ".gitignore").write_text("# Power BI local state (per user, never commit)\n**/.pbi/localSettings.json\n**/.pbi/cache.abf\n", encoding="utf-8")
    return pages


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--server", default="localhost")
    ap.add_argument("--database", default="JobMarketDW")
    a = ap.parse_args()
    pgs = write_project(a.out, a.server, a.database)
    n = sum(len(p.visuals) for p in pgs)
    print(f"project written to {a.out}  ({len(pgs)} pages, {n} visuals)")
