"""Checks a generated PBIP project without Power BI Desktop.

  1. every PBIR json file validates against Microsoft's published JSON schema (local copy of microsoft/json-schemas)
  2. every table / column / measure a visual or filter touches exists in the semantic model
  3. layout: nothing outside the 1280x720 canvas, no accidental overlaps, unique names, resources exist, navigation covers all pages

    python3 validate_report.py <powerbi_dir> [schemas_dir]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

import pages as P
import semantic_model as SM

PREFIX = "https://developer.microsoft.com/json-schemas/fabric/"
_HERE = Path(__file__).resolve().parent
DEFAULT_SCHEMAS = (_HERE / "schemas" / "fabric") if (_HERE / "schemas" / "fabric").is_dir() \
    else _HERE.parents[1] / "ghs" / "json-schemas" / "fabric"
ALLOWED_OVERLAP = {frozenset(p) for p in [("map_panel", "map_picture"), ("map_panel", "map_bubbles"), ("map_picture", "map_bubbles"),
                                          ("scrim", "hero"), ("scrim", "badge_big")]} | {frozenset(("scrim", n)) for n in (
    "badge_cover", "cover_text", "lbl_sources", "lbl_tech", "cover_tip", *[f"src_{k}" for k in ("wuzzuf", "jooble", "forasna", "bayt")],
    *[f"tech_{k}" for k in ("python", "docker", "minio", "sqlserver", "powerbi", "airflow")])}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.checked = 0

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def make_registry(schemas: Path) -> Registry:
    def retrieve(uri: str):
        if not uri.startswith(PREFIX):
            raise KeyError(uri)
        path = schemas / uri[len(PREFIX):]
        return Resource.from_contents(json.loads(path.read_text(encoding="utf-8")), default_specification=DRAFT7)
    return Registry(retrieve=retrieve)


def check_schemas(proj: Path, schemas: Path, rep: Report) -> None:
    registry = make_registry(schemas)
    files = sorted(list(proj.rglob("*.json")) + list(proj.rglob("*.pbir")) + list(proj.rglob("*.pbism")) + list(proj.rglob(".platform")))
    for f in files:
        if "StaticResources" in f.parts or ".pbi" in f.parts:
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            rep.err(f"{f.relative_to(proj)}: not valid JSON ({e})")
            continue
        url = data.get("$schema") if isinstance(data, dict) else None
        if not url:
            continue
        if not url.startswith(PREFIX) or not (schemas / url[len(PREFIX):]).exists():
            rep.warn(f"{f.relative_to(proj)}: schema {url} is not in the local copy, skipped")
            continue
        schema = json.loads((schemas / url[len(PREFIX):]).read_text(encoding="utf-8"))
        validator = jsonschema.Draft7Validator(schema, registry=registry)
        errs = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
        rep.checked += 1
        for e in errs[:6]:
            loc = "/".join(str(p) for p in e.absolute_path)
            rep.err(f"{f.relative_to(proj)} at {loc}: {e.message[:200]}")
        if len(errs) > 6:
            rep.err(f"{f.relative_to(proj)}: ... and {len(errs) - 6} more schema errors")


def model_index() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    cols: dict[str, set[str]] = {}
    meas: dict[str, set[str]] = {}
    for t in SM.build_tables():
        cols[t.name] = {c.name for c in t.columns}
        meas.setdefault(t.name, set())
    meas.setdefault("_Measures", set())
    for m in SM.build_measures():
        meas["_Measures"].add(m.name)
    return cols, meas


def walk(node, visit) -> None:
    if isinstance(node, dict):
        visit(node)
        for v in node.values():
            walk(v, visit)
    elif isinstance(node, list):
        for v in node:
            walk(v, visit)


def check_model_refs(proj: Path, rep: Report) -> int:
    cols, meas = model_index()
    n = 0

    def table_of(d: dict) -> str | None:
        e = d.get("Expression", {}).get("SourceRef", {})
        return e.get("Entity") or e.get("Source")

    for f in sorted((proj / "JobMarket.Report" / "definition").rglob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        # filter 'From' aliases:  Source -> Entity
        aliases: dict[str, str] = {}

        def collect(d: dict) -> None:
            if "From" in d and isinstance(d["From"], list):
                for item in d["From"]:
                    aliases[item["Name"]] = item["Entity"]
        walk(data, collect)

        def visit(d: dict) -> None:
            nonlocal n
            for kind in ("Column", "Measure"):
                if kind in d and isinstance(d[kind], dict) and "Property" in d[kind]:
                    inner = d[kind]
                    t = table_of(inner)
                    t = aliases.get(t, t)
                    prop = inner["Property"]
                    n += 1
                    if t not in cols:
                        rep.err(f"{f.name}: unknown table {t!r}")
                    elif kind == "Column" and prop not in cols[t]:
                        rep.err(f"{f.name}: {t}[{prop}] is not a column")
                    elif kind == "Measure" and prop not in meas.get(t, set()):
                        rep.err(f"{f.name}: [{prop}] is not a measure of {t}")
            if "queryRef" in d and "nativeQueryRef" in d and not d["queryRef"].endswith("." + d["nativeQueryRef"]):
                rep.err(f"{f.name}: queryRef {d['queryRef']} does not match nativeQueryRef {d['nativeQueryRef']}")
            md = d.get("metadata")
            if isinstance(md, str) and "." in md:
                t, _, name = md.partition(".")
                if t == "_Measures" and name not in meas["_Measures"]:
                    rep.err(f"{f.name}: selector metadata {md} does not exist")
                elif t in cols and t != "_Measures" and name not in cols[t] and name not in meas.get(t, set()):
                    rep.err(f"{f.name}: selector metadata {md} does not exist")
        walk(data, visit)
    return n


def check_layout(proj: Path, rep: Report) -> None:
    rdir = proj / "JobMarket.Report"
    pj = json.loads((rdir / "definition" / "pages" / "pages.json").read_text(encoding="utf-8"))
    order = pj["pageOrder"]
    rep.checked += 0
    names = []
    for pid in order:
        page = json.loads((rdir / "definition" / "pages" / pid / "page.json").read_text(encoding="utf-8"))
        names.append(page["displayName"])
        vis = []
        for vf in sorted((rdir / "definition" / "pages" / pid / "visuals").glob("*/visual.json")):
            vis.append(json.loads(vf.read_text(encoding="utf-8")))
        seen = set()
        for v in vis:
            if v["name"] in seen:
                rep.err(f"{page['displayName']}: duplicate visual id {v['name']}")
            seen.add(v["name"])
        boxes = []
        for v in vis:
            pos = v["position"]
            x, y, w, h = pos["x"], pos["y"], pos["width"], pos["height"]
            label = v["visual"]["visualContainerObjects"].get("general", [{}])[0].get("properties", {}).get("altText", {}).get("expr", {}).get("Literal", {}).get("Value", "")
            label = label.strip("'") or v["visual"]["visualType"]
            if x < -0.01 or y < -0.01 or x + w > 1280.01 or y + h > 720.01:
                rep.err(f"{page['displayName']}: '{label}' is outside the page ({x},{y},{w},{h})")
            if w < 20 or h < 20:
                rep.err(f"{page['displayName']}: '{label}' is too small")
            boxes.append((v, x, y, w, h, label))
        # overlaps (ignore the full-page background picture)
        content = [b for b in boxes if not (b[1] == 0 and b[2] == 0 and b[3] == 1280 and b[4] == 720)]
        key = {v["name"]: n for v, n in [(b[0], P_name(b[0], pid, rdir)) for b in content]}
        for i in range(len(content)):
            for j in range(i + 1, len(content)):
                a, b = content[i], content[j]
                ox = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
                oy = min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
                if ox > 0.5 and oy > 0.5:
                    cap = [t for t, c in ((a, b), (b, a)) if t[0]["visual"]["visualType"] == "textbox" and c[0]["visual"]["visualType"] == "card"
                           and t[4] == 22 and t[1] >= c[1] and t[2] >= c[2] and t[1] + t[3] <= c[1] + c[3] and t[2] + t[4] <= c[2] + c[4]]
                    if cap:
                        continue                       # caption text box laid over its own card (see generate_report.expand_cards)
                    pair = frozenset((key.get(a[0]["name"], "?"), key.get(b[0]["name"], "?")))
                    if pair not in ALLOWED_OVERLAP:
                        rep.err(f"{page['displayName']}: '{a[5]}' overlaps '{b[5]}' by {ox:.0f}x{oy:.0f}px")
        # resource references
        for v in vis:
            for item in find_resource_items(v):
                if not (rdir / "StaticResources" / "RegisteredResources" / item).exists():
                    rep.err(f"{page['displayName']}: missing picture {item}")
    expected = [t for _, t in P.TABS]
    if names != expected:
        rep.err(f"page order/names differ from the navigation list: {names} vs {expected}")


def P_name(v: dict, pid: str, rdir: Path) -> str:
    """Spec name of a visual (reverse of the hashed id) - looked up from the page spec."""
    for pg in P.build_pages():
        if pg.pid == pid:
            import pbir
            for sv in pg.visuals:
                if pbir.hid("visual", pg.key, sv.name) == v["name"]:
                    return sv.name
    return "?"


def find_resource_items(v: dict) -> list[str]:
    out: list[str] = []

    def visit(d: dict) -> None:
        r = d.get("ResourcePackageItem")
        if r:
            out.append(r["ItemName"])
    walk(v, visit)
    return out


def check_project_files(proj: Path, rep: Report) -> None:
    for rel in ("JobMarket.pbip", "JobMarket.Report/definition.pbir", "JobMarket.Report/.platform", "JobMarket.SemanticModel/.platform",
                "JobMarket.SemanticModel/definition.pbism", "JobMarket.SemanticModel/definition/expressions.tmdl",
                "JobMarket.Report/StaticResources/RegisteredResources/JobMarketLuxe.json",
                "JobMarket.Report/StaticResources/SharedResources/BaseThemes/CY26SU07.json"):
        if not (proj / rel).exists():
            rep.err(f"missing file {rel}")
    big = [p for p in proj.rglob("*") if p.is_file() and p.stat().st_size > 2_000_000]
    for p in big:
        rep.warn(f"large file {p.relative_to(proj)} ({p.stat().st_size // 1024} KB)")


def main(proj: Path, schemas: Path) -> int:
    rep = Report()
    check_project_files(proj, rep)
    check_schemas(proj, schemas, rep)
    n = check_model_refs(proj, rep)
    check_layout(proj, rep)
    for w in rep.warnings:
        print("WARN ", w)
    for e in rep.errors:
        print("ERROR", e)
    nvis = len(list((proj / "JobMarket.Report" / "definition" / "pages").rglob("visual.json")))
    print(f"{rep.checked} json files validated against Microsoft schemas, {nvis} visuals, {n} model references checked, "
          f"{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_SCHEMAS))
