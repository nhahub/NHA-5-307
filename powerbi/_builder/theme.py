"""Colour system + Power BI theme (JobMarketLuxe.json).

The palette is taken from the supplied backgrounds: black / deep navy base, gold light-lines (the 'gold' and 'aurora'
backgrounds), violet + teal + rose accents (the 'multicolor' and 'solar glass' backgrounds).
"""
from __future__ import annotations

# ------------------------------------------------------------------------------------------------ palette
GOLD = "#E3B341"
GOLD_LIGHT = "#F4D27A"
GOLD_DEEP = "#B98A1E"
TEAL = "#2DD4BF"
VIOLET = "#8B7CF6"
ROSE = "#F472B6"
SKY = "#60A5FA"
ORANGE = "#FB923C"
LIME = "#A3E635"
RED = "#F87171"
CYAN = "#22D3EE"
ORCHID = "#C084FC"
YELLOW = "#FACC15"
GREEN = "#34D399"

TEXT = "#F6F1E4"          # warm white
TEXT2 = "#B9B4A6"         # secondary
TEXT3 = "#8A8678"         # tertiary
PANEL = "#0A0F24"         # glass panel base (used with transparency over the background image)
PANEL2 = "#131A3A"
BORDER = "#4A3F1E"        # dim gold hairline
GRID = "#242B4D"
HEAT_MAX = "#8A6A14"      # matrix heat-map high end (readable with warm-white text)
NAVY = "#070B1A"

DATA_COLORS = [GOLD, TEAL, VIOLET, ROSE, SKY, ORANGE, LIME, RED, CYAN, ORCHID, YELLOW, GREEN]
FONT = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
FONT_LIGHT = "Segoe UI Light"


def solid(hex_: str) -> dict:
    return {"solid": {"color": hex_}}


def theme_json(name: str = "JobMarketLuxe") -> dict:
    star = {
        "background": [{"show": True, "color": solid(PANEL), "transparency": 25}],
        "border": [{"show": True, "color": solid(BORDER), "radius": 14, "width": 1}],
        "dropShadow": [{"show": False}],
        "title": [{"show": True, "fontColor": solid(TEXT), "fontSize": 11, "fontFamily": FONT_SEMI, "alignment": "left", "titleWrap": True}],
        "subTitle": [{"show": True, "fontColor": solid(TEXT2), "fontSize": 9, "fontFamily": FONT, "alignment": "left", "titleWrap": True}],
        "visualHeader": [{"show": True, "foreground": solid(TEXT2), "background": solid(PANEL), "border": solid(BORDER), "transparency": 0}],
        "categoryAxis": [{"fontFamily": FONT, "fontSize": 10, "labelColor": solid(TEXT2), "gridlineColor": solid(GRID), "titleColor": solid(TEXT2)}],
        "valueAxis": [{"fontFamily": FONT, "fontSize": 10, "labelColor": solid(TEXT2), "gridlineShow": False, "gridlineColor": solid(GRID), "titleColor": solid(TEXT2)}],
        "legend": [{"show": True, "position": "Top", "labelColor": solid(TEXT2), "fontSize": 10, "fontFamily": FONT}],
        "labels": [{"color": solid(TEXT), "fontSize": 10, "fontFamily": FONT}],
    }
    nav = {
        "background": [{"show": False}],
        "border": [{"show": False}],
        "text": [
            {"$id": "default", "fontColor": solid(TEXT2), "fontSize": 10, "fontFamily": FONT},
            {"$id": "hover", "fontColor": solid(TEXT)},
            {"$id": "press", "fontColor": solid(TEXT)},
            {"$id": "selected", "fontColor": solid(GOLD), "bold": True},
        ],
        "fill": [
            {"$id": "default", "transparency": 100},
            {"$id": "hover", "fillColor": solid(PANEL2), "transparency": 15},
            {"$id": "press", "fillColor": solid(PANEL2), "transparency": 0},
            {"$id": "selected", "fillColor": solid(PANEL2), "transparency": 30},
        ],
        "accentBar": [{"$id": "selected", "color": solid(GOLD), "show": True}],
    }
    return {
        "name": name,
        "dataColors": DATA_COLORS,
        "tableAccent": GOLD,
        "good": GREEN, "neutral": YELLOW, "bad": RED,
        "maximum": GOLD, "center": "#7A6420", "minimum": "#161D40",
        "null": "#4A4F6B",
        "hyperlink": GOLD_LIGHT, "visitedHyperlink": GOLD_DEEP,
        "foreground": TEXT, "foregroundNeutralSecondary": TEXT2, "foregroundNeutralTertiary": TEXT3, "foregroundNeutralLight": "#3A3F5C",
        "background": PANEL, "backgroundLight": PANEL2, "backgroundNeutral": "#1B2347", "backgroundDark": NAVY,
        "accent": GOLD, "shapeStroke": BORDER, "disabledText": "#6B6F8A",
        "textClasses": {
            "callout": {"fontSize": 24, "fontFace": FONT_SEMI, "color": TEXT},
            "title": {"fontSize": 12, "fontFace": FONT_SEMI, "color": TEXT},
            "header": {"fontSize": 11, "fontFace": FONT_SEMI, "color": TEXT2},
            "label": {"fontSize": 10, "fontFace": FONT, "color": TEXT2},
        },
        "visualStyles": {
            "*": {"*": star},
            "page": {"*": {
                "outspace": [{"color": solid(NAVY), "transparency": 0}],
                "background": [{"color": solid(NAVY), "transparency": 0}],
                "outspacePane": [{"backgroundColor": solid(PANEL), "foregroundColor": solid(TEXT), "inputBoxColor": solid(PANEL2),
                                  "borderColor": solid(BORDER), "checkboxAndApplyColor": solid(GOLD)}],
                "filterCard": [
                    {"$id": "Applied", "backgroundColor": solid(PANEL2), "foregroundColor": solid(TEXT), "inputBoxColor": solid(PANEL), "borderColor": solid(BORDER)},
                    {"$id": "Available", "backgroundColor": solid(PANEL), "foregroundColor": solid(TEXT2), "inputBoxColor": solid(PANEL), "borderColor": solid(BORDER)},
                ],
            }},
            "card": {"*": {
                "background": [{"show": True, "color": solid(PANEL), "transparency": 25}],
            }},
            "cardVisual": {"*": {
                "background": [{"show": True, "color": solid(PANEL), "transparency": 25}],
                "outline": [{"$id": "default", "lineColor": solid(BORDER), "show": False}],
                "divider": [{"$id": "default", "dividerColor": solid(BORDER)}],
                "referenceLabelDetail": [{"$id": "default", "detailBackgroundColor": solid(PANEL)}],
            }},
            "slicer": {"*": {
                "background": [{"show": True, "color": solid(PANEL), "transparency": 25}],
                "border": [{"show": True, "color": solid(BORDER), "radius": 10, "width": 1}],
                "header": [{"show": True, "fontColor": solid(GOLD_LIGHT), "textSize": 9, "fontFamily": FONT_SEMI}],
                "items": [{"fontColor": solid(TEXT), "textSize": 10, "fontFamily": FONT, "background": solid(PANEL2)}],
                "selectionIcon": [{"color": solid(GOLD)}],
            }},
            "donutChart": {"*": {"dataPoint": [{"borderColor": solid(PANEL)}]}},
            "tableEx": {"*": {
                "columnHeaders": [{"fontColor": solid(GOLD), "backColor": solid(PANEL2), "fontFamily": FONT_SEMI, "bold": False, "outlineColor": solid(BORDER)}],
                "values": [{"fontColor": solid(TEXT), "backColor": solid(PANEL), "fontColorPrimary": solid(TEXT), "backColorPrimary": solid(PANEL),
                            "fontColorSecondary": solid(TEXT), "backColorSecondary": solid("#0D1330"), "outlineColor": solid(BORDER), "fontFamily": FONT}],
                "grid": [{"gridHorizontal": True, "gridHorizontalColor": solid(GRID), "gridVertical": False, "outlineColor": solid(BORDER), "textSize": 10, "rowPadding": 3}],
                "total": [{"fontColor": solid(TEXT), "backColor": solid(PANEL2)}],
            }},
            "pivotTable": {"*": {
                "columnHeaders": [{"fontColor": solid(GOLD), "backColor": solid(PANEL2), "fontFamily": FONT_SEMI, "outlineColor": solid(BORDER)}],
                "rowHeaders": [{"fontColor": solid(TEXT), "backColor": solid(PANEL), "fontFamily": FONT, "outlineColor": solid(BORDER)}],
                "values": [{"fontColor": solid(TEXT), "backColor": solid(PANEL), "fontColorPrimary": solid(TEXT), "backColorPrimary": solid(PANEL),
                            "fontColorSecondary": solid(TEXT), "backColorSecondary": solid(PANEL), "outlineColor": solid(BORDER), "fontFamily": FONT}],
                "grid": [{"gridHorizontal": True, "gridHorizontalColor": solid(GRID), "gridVertical": True, "gridVerticalColor": solid(GRID),
                          "outlineColor": solid(BORDER), "textSize": 10, "rowPadding": 3}],
                "rowTotal": [{"fontColor": solid(TEXT), "backColor": solid(PANEL2)}],
                "columnTotal": [{"fontColor": solid(TEXT), "backColor": solid(PANEL2)}],
                "subTotals": [{"fontColor": solid(TEXT), "backColor": solid(PANEL2)}],
            }},
            "pageNavigator": {"*": nav, "Tab": nav},
        },
    }
