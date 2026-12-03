"""Small library that turns a page / visual *specification* into Power BI report (PBIR) JSON.

The same specification is used by the preview renderer, so what is previewed is what is generated.
Every field a visual uses is recorded (fields_used) so the generator can check them against the semantic model.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import theme as T

PAGE_W, PAGE_H = 1280, 720
VISUAL_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.8.0/schema.json"
PAGE_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json"
PAGES_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json"
REPORT_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json"
VERSION_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json"
MEASURES = "_Measures"


def hid(*parts: str) -> str:
    return hashlib.sha1("/".join(parts).encode("utf-8")).hexdigest()[:20]


# ------------------------------------------------------------------------------------------------ literals
def L(value: str) -> dict:
    return {"expr": {"Literal": {"Value": value}}}


def S(text: str) -> dict:
    return L("'" + text.replace("'", "''") + "'")


def N(n: float) -> dict:
    return L(f"{n:g}D")


def B(flag: bool) -> dict:
    return L("true" if flag else "false")


def C(hex_: str) -> dict:
    return {"solid": {"color": S(hex_)}}


def col_field(table: str, name: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def mea_field(name: str, table: str = MEASURES) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def projection(kind: str, table: str, name: str, display: str | None = None, active: bool = False) -> dict:
    f = col_field(table, name) if kind == "c" else mea_field(name, table)
    p: dict[str, Any] = {"field": f, "queryRef": f"{table}.{name}", "nativeQueryRef": name}
    if display:
        p["displayName"] = display
    if active:
        p["active"] = True
    return p


# ------------------------------------------------------------------------------------------------ specification
@dataclass
class Vis:
    kind: str                         # card bar column stackedbar stackedcolumn line area combo donut treemap scatter table matrix slicer text image nav shape
    name: str
    x: float
    y: float
    w: float
    h: float
    title: str | None = None
    subtitle: str | None = None
    subtitle_measure: str | None = None
    alt: str = ""
    cat: tuple[str, str] | None = None            # (table, column) category / rows
    series: tuple[str, str] | None = None         # legend / columns (matrix)
    vals: list[str] = field(default_factory=list)     # measures (primary)
    vals2: list[str] = field(default_factory=list)    # measures (secondary axis)
    cols: list[tuple] = field(default_factory=list)   # table columns: (kind, table, name, display, width)
    x_m: str | None = None
    y_m: str | None = None
    size_m: str | None = None
    sort: tuple | None = None                     # ("m"|"c", table, name, "Ascending"|"Descending")
    color: str | None = None                      # main data colour
    colors: dict[str, str] = field(default_factory=dict)   # measure -> colour
    paragraphs: list[list[dict]] = field(default_factory=list)   # textbox: list of paragraphs, each a list of runs
    image: str | None = None
    link_page: str | None = None                  # page key to navigate to (resolved when writing)
    sync: str | None = None
    panel: bool = True
    panel_transparency: float = 25
    header: bool = False                          # show the visual header (hover icons)
    opts: dict = field(default_factory=dict)
    hidden_filters: list = field(default_factory=list)    # visual level filterConfig items
    z: int | None = None

    def fields_used(self) -> list[tuple[str, str, str]]:
        """(table, name, 'c'|'m') for every model field the visual touches."""
        out: list[tuple[str, str, str]] = []
        if self.cat:
            out.append((self.cat[0], self.cat[1], "c"))
        if self.series:
            out.append((self.series[0], self.series[1], "c"))
        for m in self.vals + self.vals2:
            out.append((MEASURES, m, "m"))
        for m in (self.x_m, self.y_m, self.size_m):
            if m:
                out.append((MEASURES, m, "m"))
        if self.subtitle_measure:
            out.append((MEASURES, self.subtitle_measure, "m"))
        for c in self.cols:
            out.append((c[1], c[2], c[0]))
        if self.sort:
            out.append((self.sort[1], self.sort[2], self.sort[0]))
        return out


@dataclass
class Page:
    key: str
    title: str                # display name (tab text)
    bg: str                   # resource name of the background picture
    visuals: list[Vis] = field(default_factory=list)
    filters: list[dict] = field(default_factory=list)   # page level filters (already PBIR filterConfig items)
    description: str = ""

    @property
    def pid(self) -> str:
        return hid("page", self.key)


# ------------------------------------------------------------------------------------------------ container formatting
def container_objects(v: Vis, page_ids: dict[str, str]) -> dict:
    o: dict[str, Any] = {}
    # title
    if v.title:
        small = v.kind == "card"
        o["title"] = [{"properties": {"show": B(True), "text": S(v.title),
                                      "fontColor": C(v.opts.get("title_color", T.TEXT2 if small else T.TEXT)),
                                      "fontSize": N(v.opts.get("title_size", 9 if small else 11)),
                                      "fontFamily": S(T.FONT_SEMI), "alignment": S("left"), "titleWrap": B(True)}}]
    else:
        o["title"] = [{"properties": {"show": B(False)}}]
    # subtitle
    if v.subtitle_measure:
        o["subTitle"] = [{"properties": {"show": B(True), "text": {"expr": {"Measure": {"Expression": {"SourceRef": {"Entity": MEASURES}}, "Property": v.subtitle_measure}}},
                                         "fontColor": C(T.TEXT2), "fontSize": N(9), "fontFamily": S(T.FONT), "alignment": S("left"), "titleWrap": B(True)}}]
    elif v.subtitle:
        o["subTitle"] = [{"properties": {"show": B(True), "text": S(v.subtitle), "fontColor": C(T.TEXT2), "fontSize": N(9),
                                         "fontFamily": S(T.FONT), "alignment": S("left"), "titleWrap": B(True)}}]
    else:
        o["subTitle"] = [{"properties": {"show": B(False)}}]
    # header (hover icons)
    if v.header:
        o["visualHeader"] = [{"properties": {"show": B(True), "foreground": C(T.TEXT2), "background": C(T.PANEL), "border": C(T.BORDER), "transparency": N(0)}}]
    else:
        o["visualHeader"] = [{"properties": {"show": B(False)}}]
    # panel
    if v.panel:
        o["background"] = [{"properties": {"show": B(True), "color": C(T.PANEL), "transparency": N(v.panel_transparency)}}]
        o["border"] = [{"properties": {"show": B(True), "color": C(T.BORDER), "radius": N(14), "width": N(1)}}]
    else:
        o["background"] = [{"properties": {"show": B(False)}}]
        o["border"] = [{"properties": {"show": B(False)}}]
    o["dropShadow"] = [{"properties": {"show": B(False)}}]
    alt = v.alt or v.title or ""
    if alt:
        o["general"] = [{"properties": {"altText": S(alt)}}]
    if v.kind == "nav":
        o["stylePreset"] = [{"properties": {"name": S("Tab")}}]
    if v.opts.get("no_padding"):
        o["padding"] = [{"properties": {"top": N(0), "bottom": N(0), "left": N(0), "right": N(0)}}]
    if v.link_page:
        o["visualLink"] = [{"properties": {"show": B(True), "type": S("PageNavigation"), "navigationSection": S(page_ids[v.link_page])}}]
    return o


# ------------------------------------------------------------------------------------------------ per-kind formatting
def _axis_common(fontsize: float = 9) -> dict:
    return {"fontFamily": S(T.FONT), "fontSize": N(fontsize), "labelColor": C(T.TEXT2)}


def _labels(show: bool = True, size: float = 9, position: str | None = None, units: float = 1) -> list:
    p: dict[str, Any] = {"show": B(show), "color": C(T.TEXT), "fontSize": N(size), "fontFamily": S(T.FONT), "labelDisplayUnits": N(units)}
    if position:
        p["labelPosition"] = S(position)
    return [{"properties": p}]


def objects_for(v: Vis) -> dict:
    k = v.kind
    o: dict[str, Any] = {}
    color = v.color or T.GOLD
    if k == "card":
        # classic card: reliable for numbers and for text measures, no inner padding that could clip the value
        size = v.opts.get("size", 26)
        vcolor = v.opts.get("value_color") or (color if v.opts.get("accent", True) and not v.opts.get("wrap") else T.TEXT)
        o["labels"] = [{"properties": {"fontSize": N(size), "color": C(vcolor), "fontFamily": S(T.FONT_SEMI),
                                       "labelDisplayUnits": N(v.opts.get("units", 1))}}]
        o["categoryLabels"] = [{"properties": {"show": B(False)}}]
        o["wordWrap"] = [{"properties": {"show": B(bool(v.opts.get("wrap", False)))}}]
    elif k in ("bar", "column", "stackedbar", "stackedcolumn"):
        o["labels"] = _labels(v.opts.get("labels", True), v.opts.get("label_size", 9), "OutsideEnd" if k in ("bar", "column") and not v.series else None)
        o["legend"] = [{"properties": {"show": B(bool(v.series) or v.opts.get("legend", False)), "position": S("Top"), "labelColor": C(T.TEXT2), "fontSize": N(9)}}]
        o["valueAxis"] = [{"properties": {"show": B(False), "showAxisTitle": B(False), "gridlineShow": B(False)}}]
        o["categoryAxis"] = [{"properties": {**_axis_common(v.opts.get("cat_size", 9)), "showAxisTitle": B(False), "show": B(True)}}]
        if not v.series:
            o["dataPoint"] = [{"properties": {"fill": C(color)}, "selector": {"id": "default"}}]
    elif k in ("line", "area", "combo"):
        o["labels"] = _labels(v.opts.get("labels", False), 9)
        o["legend"] = [{"properties": {"show": B(bool(v.series) or len(v.vals) + len(v.vals2) > 1), "position": S("Top"), "labelColor": C(T.TEXT2), "fontSize": N(9)}}]
        o["valueAxis"] = [{"properties": {**_axis_common(9), "show": B(True), "showAxisTitle": B(False), "gridlineShow": B(True), "gridlineColor": C(T.GRID)}}]
        o["categoryAxis"] = [{"properties": {**_axis_common(9), "showAxisTitle": B(False), "show": B(True)}}]
        if k == "line":
            o["lineStyles"] = [{"properties": {"strokeWidth": N(3), "showMarker": B(False)}}]
        if not v.series:
            if v.colors:
                o["dataPoint"] = [{"properties": {"fill": C(c)}, "selector": {"metadata": f"{MEASURES}.{m}"}} for m, c in v.colors.items()]
            else:
                o["dataPoint"] = [{"properties": {"fill": C(color)}, "selector": {"id": "default"}}]
        if k == "line" and not v.series and v.colors:
            o["lineStyles"] = [{"properties": {"strokeWidth": N(3), "showMarker": B(False)}}]
    elif k == "donut":
        o["legend"] = [{"properties": {"show": B(True), "position": S(v.opts.get("legend_pos", "Right")), "labelColor": C(T.TEXT2), "fontSize": N(9)}}]
        o["labels"] = [{"properties": {"show": B(True), "color": C(T.TEXT), "fontSize": N(9), "labelStyle": S("Percent of total")}}]
        o["slices"] = [{"properties": {"innerRadiusRatio": N(60)}}]
    elif k == "treemap":
        o["legend"] = [{"properties": {"show": B(False)}}]
        o["labels"] = [{"properties": {"show": B(True), "color": C("#0A0F24"), "fontSize": N(10), "fontFamily": S(T.FONT_SEMI)}}]
    elif k == "scatter":
        o["categoryAxis"] = [{"properties": {"show": B(False), "start": N(v.opts.get("x_min", 24.5)), "end": N(v.opts.get("x_max", 37)), "showAxisTitle": B(False)}}]
        o["valueAxis"] = [{"properties": {"show": B(False), "start": N(v.opts.get("y_min", 21.5)), "end": N(v.opts.get("y_max", 32)), "showAxisTitle": B(False), "gridlineShow": B(False)}}]
        o["categoryLabels"] = [{"properties": {"show": B(bool(v.opts.get("labels", False))), "color": C(T.TEXT2), "fontSize": N(8), "fontFamily": S(T.FONT)}}]
        o["legend"] = [{"properties": {"show": B(False)}}]
        o["dataPoint"] = [{"properties": {"fill": C(color)}, "selector": {"id": "default"}}]
    elif k == "slicer":
        o["data"] = [{"properties": {"mode": S("Dropdown")}}]
        o["header"] = [{"properties": {"show": B(True), "text": S(v.title or ""), "fontColor": C(T.GOLD_LIGHT), "textSize": N(9), "fontFamily": S(T.FONT_SEMI)}}]
        o["selection"] = [{"properties": {"selectAllCheckboxEnabled": B(True)}}]
        o["items"] = [{"properties": {"fontColor": C(T.TEXT), "textSize": N(10), "fontFamily": S(T.FONT), "background": C(T.PANEL2)}}]
    elif k == "table":
        o["total"] = [{"properties": {"totals": B(False)}}]
        o["grid"] = [{"properties": {"textSize": N(v.opts.get("text_size", 9)), "rowPadding": N(v.opts.get("row_padding", 2)),
                                     "gridHorizontal": B(True), "gridHorizontalColor": C(T.GRID), "gridVertical": B(False)}}]
        o["columnHeaders"] = [{"properties": {"fontColor": C(T.GOLD), "backColor": C(T.PANEL2), "fontFamily": S(T.FONT_SEMI), "fontSize": N(9)}}]
        o["values"] = [{"properties": {"fontColor": C(T.TEXT), "backColor": C(T.PANEL), "fontColorPrimary": C(T.TEXT), "backColorPrimary": C(T.PANEL),
                                       "fontColorSecondary": C(T.TEXT), "backColorSecondary": C("#0D1330"), "fontFamily": S(T.FONT)}}]
        widths = [{"properties": {"value": N(c[4])}, "selector": {"metadata": f"{c[1]}.{c[2]}"}} for c in v.cols if len(c) > 4 and c[4]]
        if widths:
            o["columnWidth"] = widths
    elif k == "matrix":
        m = v.vals[0]
        o["grid"] = [{"properties": {"textSize": N(9), "rowPadding": N(2), "gridHorizontal": B(True), "gridHorizontalColor": C(T.GRID),
                                     "gridVertical": B(True), "gridVerticalColor": C(T.GRID)}}]
        o["columnHeaders"] = [{"properties": {"fontColor": C(T.GOLD), "backColor": C(T.PANEL2), "fontFamily": S(T.FONT_SEMI), "fontSize": N(9)}}]
        o["rowHeaders"] = [{"properties": {"fontColor": C(T.TEXT), "backColor": C(T.PANEL), "fontFamily": S(T.FONT), "fontSize": N(9)}}]
        # heat map: low = dark navy, high = deep gold (text stays readable on both ends)
        o["values"] = [{"properties": {"fontColor": C(T.TEXT), "backColor": {"solid": {"color": {"expr": {"FillRule": {
            "Input": mea_field(m),
            "FillRule": {"linearGradient2": {"min": {"color": {"Literal": {"Value": "'" + T.PANEL + "'"}}},
                                             "max": {"color": {"Literal": {"Value": "'" + T.HEAT_MAX + "'"}}},
                                             "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}}}}}}}},
            "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": f"{MEASURES}.{m}"}}]
    elif k == "text":
        paras = []
        for p in (v.paragraphs or [[{"value": ""}]]):
            if isinstance(p, dict):
                d = {"textRuns": p["runs"]}
                if p.get("align"):
                    d["horizontalTextAlignment"] = p["align"]
                paras.append(d)
            else:
                paras.append({"textRuns": p})
        o["general"] = [{"properties": {"paragraphs": paras}}]
    elif k == "image":
        o["general"] = [{"properties": {"imageUrl": {"expr": {"ResourcePackageItem": {"PackageName": "RegisteredResources", "PackageType": 1, "ItemName": v.image}}}}}]
        o["imageScaling"] = [{"properties": {"imageScalingType": S(v.opts.get("scaling", "Fit"))}}]
    # pageNavigator: formatting comes from the report theme (JobMarketLuxe.json -> pageNavigator), like a Desktop-authored file
    return o


def run(text: str, size: float = 11, color: str = T.TEXT, bold: bool = False, font: str | None = None) -> dict:
    """A text run for a textbox paragraph."""
    st: dict[str, Any] = {"fontFamily": font or (T.FONT_SEMI if bold else T.FONT), "fontSize": f"{size:g}pt", "color": color}
    if bold:
        st["fontWeight"] = "bold"
    return {"value": text, "textStyle": st}


def para(*runs: dict, align: str | None = None) -> dict:
    return {"runs": list(runs), "align": align}


def query_for(v: Vis) -> dict | None:
    k = v.kind
    qs: dict[str, Any] = {}
    sort_field = None
    if k == "card":
        qs["Values"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
    elif k in ("bar", "column", "stackedbar", "stackedcolumn", "line", "area", "combo"):
        qs["Category"] = {"projections": [projection("c", *v.cat, active=True)]}
        if v.series:
            qs["Series"] = {"projections": [projection("c", *v.series, active=True)]}
        qs["Y"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
        if v.vals2:
            qs["Y2"] = {"projections": [projection("m", MEASURES, m) for m in v.vals2]}
    elif k == "donut":
        qs["Category"] = {"projections": [projection("c", *v.cat, active=True)]}
        qs["Y"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
    elif k == "treemap":
        qs["Group"] = {"projections": [projection("c", *v.cat, active=True)]}
        qs["Values"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
    elif k == "scatter":
        qs["Category"] = {"projections": [projection("c", *v.cat, active=True)]}
        qs["X"] = {"projections": [projection("m", MEASURES, v.x_m)]}
        qs["Y"] = {"projections": [projection("m", MEASURES, v.y_m)]}
        qs["Size"] = {"projections": [projection("m", MEASURES, v.size_m)]}
        if v.vals:
            qs["Tooltips"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
    elif k == "slicer":
        qs["Values"] = {"projections": [projection("c", *v.cat, active=True)]}
    elif k == "table":
        qs["Values"] = {"projections": [projection(c[0], c[1], c[2], c[3] if len(c) > 3 else None) for c in v.cols]}
    elif k == "matrix":
        qs["Rows"] = {"projections": [projection("c", *v.cat, active=True)]}
        if v.series:
            qs["Columns"] = {"projections": [projection("c", *v.series, active=True)]}
        qs["Values"] = {"projections": [projection("m", MEASURES, m) for m in v.vals]}
    else:
        return None
    q: dict[str, Any] = {"queryState": qs}
    if v.sort:
        kind, table, name, direction = v.sort
        f = col_field(table, name) if kind == "c" else mea_field(name, table)
        q["sortDefinition"] = {"sort": [{"field": f, "direction": direction}]}
    elif k in ("bar", "column", "stackedbar", "donut", "treemap") and v.vals:
        q["sortDefinition"] = {"sort": [{"field": mea_field(v.vals[0]), "direction": "Descending"}]}
    return q


VISUAL_TYPE = {"card": "card", "bar": "clusteredBarChart", "column": "clusteredColumnChart", "stackedbar": "barChart",
               "stackedcolumn": "columnChart", "line": "lineChart", "area": "areaChart", "combo": "lineClusteredColumnComboChart",
               "donut": "donutChart", "treemap": "treemap", "scatter": "scatterChart", "table": "tableEx", "matrix": "pivotTable",
               "slicer": "slicer", "text": "textbox", "image": "image", "nav": "pageNavigator"}


def visual_json(v: Vis, z: int, tab: int, page_ids: dict[str, str], page_key: str) -> dict:
    vis: dict[str, Any] = {"visualType": VISUAL_TYPE[v.kind]}
    q = query_for(v)
    if q:
        vis["query"] = q
    obj = objects_for(v)
    if obj:
        vis["objects"] = obj
    vis["visualContainerObjects"] = container_objects(v, page_ids)
    vis["drillFilterOtherVisuals"] = True
    if v.kind == "slicer" and v.sync:
        vis["syncGroup"] = {"groupName": v.sync, "fieldChanges": True, "filterChanges": True}
    out = {
        "$schema": VISUAL_SCHEMA,
        "name": hid("visual", page_key, v.name),
        "position": {"x": round(v.x, 2), "y": round(v.y, 2), "z": z, "height": round(v.h, 2), "width": round(v.w, 2), "tabOrder": tab},
        "visual": vis,
    }
    if v.hidden_filters:
        out["filterConfig"] = {"filters": v.hidden_filters}
    return out


def page_json(p: Page) -> dict:
    d: dict[str, Any] = {
        "$schema": PAGE_SCHEMA, "name": p.pid, "displayName": p.title, "displayOption": "FitToPage", "height": PAGE_H, "width": PAGE_W,
        "objects": {
            "background": [{"properties": {"color": C(T.NAVY), "transparency": N(0)}}],
            "outspace": [{"properties": {"color": C(T.NAVY), "transparency": N(0)}}],
        },
    }
    if p.filters:
        d["filterConfig"] = {"filters": p.filters}
    return d


def categorical_filter(name: str, table: str, column: str, values: list[str]) -> dict:
    """Page / visual level 'column is one of values' filter (string values)."""
    src = table[0].lower()
    return {
        "name": name,
        "field": col_field(table, column),
        "type": "Categorical",
        "filter": {
            "Version": 2,
            "From": [{"Name": src, "Entity": table, "Type": 0}],
            "Where": [{"Condition": {"In": {
                "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": src}}, "Property": column}}],
                "Values": [[{"Literal": {"Value": "'" + x.replace("'", "''") + "'"}}] for x in values]}}}],
        },
        "howCreated": "User",
    }


def not_blank_filter(name: str, table: str, column: str) -> dict:
    """Visual level 'column is not blank' (hides the (Blank) member that undated postings would create)."""
    src = table[0].lower()
    return {
        "name": name,
        "field": col_field(table, column),
        "type": "Advanced",
        "filter": {
            "Version": 2,
            "From": [{"Name": src, "Entity": table, "Type": 0}],
            "Where": [{"Condition": {"Not": {"Expression": {"Comparison": {
                "ComparisonKind": 0,
                "Left": {"Column": {"Expression": {"SourceRef": {"Source": src}}, "Property": column}},
                "Right": {"Literal": {"Value": "null"}}}}}}}],
        },
        "howCreated": "User",
    }
