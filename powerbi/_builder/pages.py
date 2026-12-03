"""The twelve report pages (layout + fields). 1280 x 720, every number is a model measure, so a Refresh updates everything."""
from __future__ import annotations

import math

import theme as T
from pbir import Page, Vis, categorical_filter, para, run

W, H = 1280, 720
M, G = 24, 12                      # outer margin, gutter
CW = W - 2 * M                     # content width 1232

# ---- field shortcuts (table, column)
FIELD, SENIORITY, SOURCE, SEGMENT = ("Jobs", "Field"), ("Jobs", "Seniority"), ("Jobs", "Source"), ("Jobs", "Segment")
SKILLBAND, TITLE, JOBID, LINK = ("Jobs", "Skills Band"), ("Jobs", "Job Title"), ("Jobs", "Job ID"), ("Jobs", "Job Link")
REGION, AREA = ("Locations", "Region"), ("Locations", "Area")
EMPLOYER = ("Employers", "Employer")
SKILL, SKILLCAT = ("Skills", "Skill"), ("Skills", "Skill Category")
MONTH, MLABEL = ("Calendar", "Year-Month"), ("Calendar", "Month Label")
DATE, WEEK, WEEKDAY = ("Calendar", "Date"), ("Calendar", "Week Start"), ("Calendar", "Weekday")

# ---- bubble map geometry (the Egypt picture is drawn for exactly this rectangle and these axes)
MAP_X, MAP_Y, MAP_W, MAP_H = 32, 302, 454, 394
_LON0, _LON1 = 24.2, 37.4
_span = (_LON1 - _LON0) * math.cos(math.radians(27)) * MAP_H / MAP_W
_mid = 26.85
MAP_AXES = (_LON0, _LON1, round(_mid - _span / 2, 2), round(_mid + _span / 2, 2))

TABS = [("cover", "Cover"), ("home", "Home"), ("overview", "Overview"), ("trends", "Trends"), ("roles", "Roles"), ("employers", "Employers"),
        ("geography", "Geography"), ("skills", "Skills"), ("tech", "Tech Spotlight"), ("explorer", "Explorer"), ("data", "Data & Refresh"), ("performance", "Performance")]

STRIP_Y, STRIP_H = 112, 46
Y_STRIP = 168          # content top when the filter strip is shown
Y_PLAIN = 118          # content top when it is not


# ------------------------------------------------------------------------------------------------ building blocks
def kpi(name, x, y, w, h, label, measure, color, size=22, **opts) -> Vis:
    return Vis("card", name, x, y, w, h, title=label, vals=[measure], color=color, opts={"size": size, **opts},
              alt=f"{label} (KPI card)")


def insight(name, x, y, w, h, measure, color, label="KEY INSIGHT", size=12) -> Vis:
    return Vis("card", name, x, y, w, h, title=label, vals=[measure], color=color,
               opts={"size": size, "wrap": True, "title_color": T.GOLD_LIGHT}, alt=label)


def row(n: int, x: float, w: float, gap: float = G) -> list[tuple[float, float]]:
    """n equal columns inside [x, x+w] -> list of (x, width)."""
    cw = (w - gap * (n - 1)) / n
    return [(x + i * (cw + gap), cw) for i in range(n)]


def chrome(key: str, title: str, kicker: str, bg: str, strip: list | None, badge: bool = True) -> list[Vis]:
    v: list[Vis] = [Vis("image", "bg", 0, 0, W, H, image=bg, panel=False, alt="Background", opts={"scaling": "Fill"})]
    v.append(Vis("text", "title", M, 10, 700, 60, panel=False, alt=title,
                 paragraphs=[para(run(kicker, 8.5, T.GOLD, bold=True)), para(run(title, 22, T.TEXT, bold=True))]))
    lx, lw = (740, 310) if badge else (946, 310)
    v.append(Vis("card", "lbl_data", lx, 12, lw, 26, vals=["Data Through Label"], panel=False,
                 opts={"size": 10, "accent": False, "value_color": T.TEXT2, "align": "right"}, alt="Latest posting date"))
    v.append(Vis("card", "lbl_refresh", lx, 38, lw, 26, vals=["Last Refresh Label"], panel=False,
                 opts={"size": 10, "accent": False, "value_color": T.GOLD_LIGHT, "align": "right"}, alt="Last refresh time"))
    if badge:
        v.append(Vis("image", "badge", 1068, 8, 188, 60, image="badge_partners.png", panel=False, alt="Rowad Misr Digital and Ministry of Communications and IT",
                     opts={"scaling": "Fit"}))
    v.append(Vis("nav", "nav", M, 74, CW, 32, panel=False, alt="Page navigation"))
    if strip:
        for (x, w), (label, col, sync) in zip(row(len(strip), M, CW, 10), strip):
            v.append(Vis("slicer", f"slc_{label}", x, STRIP_Y, w, STRIP_H, title=label, cat=col, sync=sync, alt=f"{label} filter"))
    return v


STRIP_STD = [("Field", FIELD, "g_field"), ("Region", REGION, "g_region"), ("Source", SOURCE, "g_source"),
             ("Segment", SEGMENT, "g_segment"), ("Seniority", SENIORITY, "g_seniority"), ("Posted month", MONTH, "g_month")]
STRIP_TECH = STRIP_STD[:3] + [("Skill category", SKILLCAT, None)] + STRIP_STD[4:]
STRIP_EXPLORER = STRIP_STD[:3] + [("Job title", TITLE, None)] + STRIP_STD[4:]


# ------------------------------------------------------------------------------------------------ pages
def home() -> Page:
    p = Page("home", "Home", "bg_aurora.jpg")
    p.visuals = chrome("home", "Job Market Intelligence", "DEPI GRADUATION PROJECT  |  EGYPT", "bg_aurora.jpg", None, badge=False)
    v = p.visuals
    v.append(Vis("text", "scrim", M, 118, CW, 134, panel_transparency=38, alt="Welcome panel"))
    v.append(Vis("text", "hero", M + 10, 122, 880, 138, panel=False, alt="Know where Egypt is hiring", paragraphs=[
        para(run("Know where Egypt is hiring.", 34, T.TEXT, bold=True)),
        para(run("Live analytics across Wuzzuf, Jooble, Forasna and Bayt, from scrape to dashboard in a single refresh.", 12, T.TEXT2)),
        para(run(" ", 5)),
        para(run("PYTHON  |  MINIO  |  SQL SERVER  |  POWER BI", 9, T.GOLD, bold=True)),
    ]))
    v.append(Vis("image", "badge_big", 956, 132, 288, 92, image="badge_partners.png", panel=False, opts={"scaling": "Fit"},
                 alt="Rowad Misr Digital and Ministry of Communications and IT"))
    cols = row(4, M, CW)
    for (x, w), (label, m, c) in zip(cols, [("JOB POSTINGS", "Total Jobs", T.GOLD), ("HIRING EMPLOYERS", "Hiring Employers", T.TEAL),
                                             ("TECH & DATA SHARE", "Tech Share", T.VIOLET), ("POSTED IN THE LAST 30 DAYS", "Jobs Last 30 Days", T.ROSE)]):
        v.append(kpi(f"kpi_{m}", x, 264, w, 100, label, m, c, size=30, title_size=10))
    ins = ["Insight Recent", "Insight Tech", "Insight Field", "Insight Region", "Insight Employer", "Insight Skill"]
    ih = 46
    gap = (328 - 6 * ih) / 5
    colors = [T.ROSE, T.TEAL, T.GOLD, T.ORANGE, T.SKY, T.VIOLET]
    for i, (m, c) in enumerate(zip(ins, colors)):
        v.append(Vis("card", f"ins_{i}", M, 376 + i * (ih + gap), 600, ih, vals=[m], color=c, opts={"size": 11, "wrap": True}, alt="Market insight"))
    v.append(Vis("donut", "donut_source", 636, 376, 300, 328, title="Postings by source", cat=SOURCE, vals=["Total Jobs"], alt="Postings by source",
                 opts={"legend_pos": "Bottom"}))
    pages_help = [("Overview", "headline numbers and mix"), ("Trends", "daily, weekly and monthly activity"), ("Roles", "fields, seniority, common titles"),
                  ("Employers", "who hires and how concentrated"), ("Geography", "bubble map of the governorates"), ("Skills", "most requested skills"),
                  ("Tech Spotlight", "data, software and IT roles"), ("Explorer", "search every posting"), ("Data & Refresh", "quality and how to refresh"), ("Performance", "time, CPU and memory per update")]
    v.append(Vis("text", "inside", 948, 376, 308, 328, alt="What is inside this report", paragraphs=[
        para(run("WHAT IS INSIDE", 9, T.GOLD, bold=True)), para(run(" ", 4)),
        *[para(run(a, 10, T.TEXT, bold=True), run("   " + b, 9.5, T.TEXT2)) for a, b in pages_help],
        para(run(" ", 6)),
        para(run("TIP", 9, T.GOLD, bold=True)),
        para(run("Every page has a filter bar. Your selection follows you from page to page.", 9.5, T.TEXT2)),
    ]))
    return p


def overview() -> Page:
    p = Page("overview", "Overview", "bg_gold.jpg")
    p.visuals = chrome("overview", "Market Overview", "EGYPT JOB MARKET INTELLIGENCE", "bg_gold.jpg", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    specs = [("JOB POSTINGS", "Total Jobs", T.GOLD), ("HIRING EMPLOYERS", "Hiring Employers", T.TEAL), ("TECH & DATA SHARE", "Tech Share", T.VIOLET),
             ("GOVERNORATES COVERED", "Governorates Covered", T.ROSE), ("LAST 30 DAYS", "Jobs Last 30 Days", T.SKY), ("SKILLS TRACKED", "Skills Tracked", T.ORANGE)]
    for (x, w), (label, m, c) in zip(row(6, M, CW), specs):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    top = y0 + 76 + G                      # 256
    full = 704 - top                       # 448
    half = (full - G) / 2
    v.append(Vis("bar", "bar_field", M, top, 420, full, title="Postings by field", cat=FIELD, vals=["Total Jobs"], color=T.GOLD))
    v.append(Vis("donut", "donut_source", 456, top, 400, half, title="Postings by source", cat=SOURCE, vals=["Total Jobs"]))
    v.append(Vis("column", "col_month", 456, top + half + G, 400, half, title="Postings by month", subtitle="Last 12 months", cat=MLABEL, vals=["Monthly Jobs"], color=T.GOLD,
                 sort=("c", "Calendar", "Month Label", "Ascending"), opts={"cat_size": 8}))
    v.append(Vis("bar", "bar_region", 868, top, 388, full, title="Busiest regions", subtitle="Top 12 by postings", cat=REGION, vals=["Top 12 Regions"], color=T.ROSE))
    return p


def trends() -> Page:
    p = Page("trends", "Trends", "bg_multicolor.jpg")
    p.visuals = chrome("trends", "Hiring Trends", "EGYPT JOB MARKET INTELLIGENCE", "bg_multicolor.jpg", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    cards = [("LAST 7 DAYS", "Jobs Last 7 Days", T.ROSE), ("LAST 30 DAYS", "Jobs Last 30 Days", T.GOLD),
             ("AVG PER DAY (30D)", "Avg Daily Postings (30D)", T.TEAL), ("POSTED ON THE LATEST DAY", "Jobs Latest Day", T.VIOLET)]
    cx = row(4, M, 4 * 190 + 3 * G, G)
    for (x, w), (label, m, c) in zip(cx, cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_recent", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Recent", T.GOLD))
    top = y0 + 76 + G
    h = (704 - top - G) / 2
    v.append(Vis("combo", "combo_daily", M, top, 760, h, title="Daily postings, last 60 days", subtitle="Exact-date postings with a 7-day average",
                 cat=DATE, vals=["Daily Jobs"], vals2=["Daily Jobs 7D Avg"], colors={"Daily Jobs": T.ROSE, "Daily Jobs 7D Avg": T.GOLD_LIGHT}))
    v.append(Vis("column", "col_weekday", 796, top, 460, h, title="Which weekday do postings appear?", cat=WEEKDAY, vals=["Exact Date Jobs"], color=T.TEAL,
                 sort=("c", "Calendar", "Weekday", "Ascending")))
    v.append(Vis("stackedcolumn", "col_month_source", M, top + h + G, 600, h, title="Postings by month and source", subtitle="Last 12 months", cat=MLABEL, series=SOURCE,
                 vals=["Monthly Jobs"], sort=("c", "Calendar", "Month Label", "Ascending"), opts={"labels": False, "cat_size": 8}))
    v.append(Vis("area", "area_week", 636, top + h + G, 620, h, title="Weekly postings", subtitle="Exact-date postings, last 13 weeks", cat=WEEK, vals=["Weekly Jobs"], color=T.VIOLET))
    return p


def roles() -> Page:
    p = Page("roles", "Roles", "bg_gold.jpg")
    p.visuals = chrome("roles", "Roles & Seniority", "EGYPT JOB MARKET INTELLIGENCE", "bg_gold.jpg", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    cards = [("FIELDS COVERED", "Fields Covered", T.GOLD), ("POSTINGS WITH A LEVEL", "Jobs With Seniority", T.ORANGE),
             ("LEVEL STATED", "% Seniority Stated", T.TEAL), ("TECH & DATA SHARE", "Tech Share", T.VIOLET)]
    for (x, w), (label, m, c) in zip(row(4, M, 4 * 190 + 3 * G, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_field", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Field", T.GOLD))
    top = y0 + 76 + G
    full = 704 - top
    half = (full - G) / 2
    v.append(Vis("bar", "bar_field", M, top, 400, full, title="Postings by field", cat=FIELD, vals=["Total Jobs"], color=T.ORANGE))
    v.append(Vis("matrix", "mx_field_seniority", 436, top, 480, full, title="Field x seniority", subtitle="Postings that state a level (heat map)", cat=FIELD,
                 series=SENIORITY, vals=["Jobs With Seniority"]))
    v.append(Vis("column", "col_seniority", 928, top, 328, half, title="Seniority levels", subtitle="Only postings that state a level", cat=SENIORITY,
                 vals=["Jobs With Seniority"], color=T.GOLD, sort=("c", "Jobs", "Seniority", "Ascending")))
    v.append(Vis("table", "tbl_titles", 928, top + half + G, 328, half, title="Most common job titles",
                 cols=[("c", "Jobs", "Job Title", "Job title", 220), ("m", "_Measures", "Total Jobs", "Postings", 70)],
                 sort=("m", "_Measures", "Total Jobs", "Descending")))
    return p


def employers() -> Page:
    p = Page("employers", "Employers", "bg_navy.png")
    p.visuals = chrome("employers", "Employers", "EGYPT JOB MARKET INTELLIGENCE", "bg_navy.png", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    cards = [("HIRING EMPLOYERS", "Hiring Employers", T.SKY), ("AVG POSTINGS / EMPLOYER", "Avg Jobs per Employer", T.GOLD),
             ("TECH EMPLOYERS", "Tech Employers", T.TEAL), ("TOP 15 SHARE", "Top 15 Employers Share", T.ROSE)]
    for (x, w), (label, m, c) in zip(row(4, M, 4 * 190 + 3 * G, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_employer", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Employer", T.SKY))
    top = y0 + 76 + G
    full = 704 - top
    half = (full - G) / 2
    v.append(Vis("bar", "bar_employers", M, top, 520, full, title="Most active employers", subtitle="Top 15 named employers by postings", cat=EMPLOYER,
                 vals=["Top 15 Employers"], color=T.SKY))
    v.append(Vis("treemap", "tree_field", 556, top, 700, half, title="What employers hire for", subtitle="Named-employer postings by field", cat=FIELD,
                 vals=["Named Employer Jobs"]))
    v.append(Vis("table", "tbl_employers", 556, top + half + G, 700, half, title="Employer league table",
                 cols=[("c", "Employers", "Employer", "Employer", 250), ("m", "_Measures", "Named Employer Jobs", "Postings", 80),
                       ("m", "_Measures", "Tech Jobs", "Tech", 70), ("m", "_Measures", "Tech Share", "Tech %", 70),
                       ("m", "_Measures", "Share of Jobs", "Share", 70), ("m", "_Measures", "Last Seen", "Last seen", 110)],
                 sort=("m", "_Measures", "Named Employer Jobs", "Descending")))
    return p


def geography() -> Page:
    p = Page("geography", "Geography", "bg_navy.png")
    p.visuals = chrome("geography", "Geography", "EGYPT JOB MARKET INTELLIGENCE", "bg_navy.png", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    cards = [("GOVERNORATES COVERED", "Governorates Covered", T.GOLD), ("POSTINGS IN EGYPT", "Egypt Jobs", T.ROSE),
             ("REMOTE POSTINGS", "Remote Jobs", T.TEAL), ("REGION KNOWN", "% Known Region", T.VIOLET)]
    for (x, w), (label, m, c) in zip(row(4, M, 4 * 190 + 3 * G, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_region", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Region", T.ORANGE))
    top = y0 + 76 + G
    full = 704 - top
    half = (full - G) / 2
    # map: panel + Egypt picture + transparent bubble chart in exactly the same rectangle
    v.append(Vis("text", "map_panel", M, top, 470, full, title="Where the jobs are", subtitle="Bubble size = postings. Hover a bubble for details", alt="Map panel"))
    v.append(Vis("image", "map_picture", MAP_X, MAP_Y, MAP_W, MAP_H, image="egypt_map.png", panel=False, opts={"scaling": "Fill"}, alt="Outline of Egypt"))
    v.append(Vis("scatter", "map_bubbles", MAP_X, MAP_Y, MAP_W, MAP_H, cat=REGION, x_m="Map Longitude", y_m="Map Latitude", size_m="Bubble Size",
                 vals=["Total Jobs", "Tech Share", "Hiring Employers"], panel=False, color=T.GOLD,
                 opts={"x_min": MAP_AXES[0], "x_max": MAP_AXES[1], "y_min": MAP_AXES[2], "y_max": MAP_AXES[3], "no_padding": True},
                 alt="Bubble map of postings by governorate"))
    v.append(Vis("bar", "bar_region", 506, top, 360, full, title="Busiest regions", subtitle="Top 12 by postings", cat=REGION, vals=["Top 12 Regions"], color=T.ORANGE))
    v.append(Vis("donut", "donut_area", 878, top, 378, half, title="Postings by area", cat=AREA, vals=["Total Jobs"]))
    v.append(Vis("table", "tbl_regions", 878, top + half + G, 378, half, title="Region table",
                 cols=[("c", "Locations", "Region", "Region", 130), ("m", "_Measures", "Total Jobs", "Postings", 70),
                       ("m", "_Measures", "Tech Share", "Tech %", 60), ("m", "_Measures", "Hiring Employers", "Employers", 80)],
                 sort=("m", "_Measures", "Total Jobs", "Descending")))
    return p


def skills() -> Page:
    p = Page("skills", "Skills", "bg_multicolor.jpg")
    p.visuals = chrome("skills", "Skills Demand", "EGYPT JOB MARKET INTELLIGENCE", "bg_multicolor.jpg", STRIP_STD)
    v, y0 = p.visuals, Y_STRIP
    cards = [("SKILLS TRACKED", "Skills Tracked", T.VIOLET), ("SKILL MENTIONS", "Skill Mentions", T.GOLD),
             ("POSTINGS WITH SKILLS", "Skills Coverage", T.TEAL), ("AVG SKILLS / POSTING", "Avg Skills per Job", T.ROSE)]
    for (x, w), (label, m, c) in zip(row(4, M, 4 * 190 + 3 * G, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_skill", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Skill", T.VIOLET))
    top = y0 + 76 + G
    full = 704 - top
    half = (full - G) / 2
    v.append(Vis("bar", "bar_skills", M, top, 470, full, title="Most requested skills", subtitle="Top 15 by number of postings", cat=SKILL, vals=["Top 15 Skills"], color=T.VIOLET))
    v.append(Vis("donut", "donut_skillcat", 506, top, 360, half, title="Skill categories", subtitle="Share of skill mentions", cat=SKILLCAT, vals=["Skill Mentions"]))
    v.append(Vis("column", "col_band", 506, top + half + G, 360, half, title="How many skills per posting?", subtitle="Postings that list skills", cat=SKILLBAND, vals=["Jobs With Skills"], color=T.TEAL,
                 sort=("c", "Jobs", "Skills Band", "Ascending")))
    v.append(Vis("table", "tbl_skills", 878, top, 378, full, title="Skill league table",
                 cols=[("c", "Skills", "Skill", "Skill", 150), ("m", "_Measures", "Skill Mentions", "Postings", 80), ("m", "_Measures", "Skill Demand %", "Demand", 80)],
                 sort=("m", "_Measures", "Skill Mentions", "Descending")))
    return p


def tech() -> Page:
    p = Page("tech", "Tech Spotlight", "bg_solar.jpg")
    p.visuals = chrome("tech", "Tech Spotlight", "DATA, SOFTWARE AND IT ROLES", "bg_solar.jpg", STRIP_TECH)
    p.filters = [categorical_filter("a1b2c3d4e5f60718293a", "Jobs", "Segment", ["Tech & Data"])]
    v, y0 = p.visuals, Y_STRIP
    cards = [("TECH & DATA POSTINGS", "Total Jobs", T.TEAL), ("SHARE OF THE MARKET", "Tech Share of Market", T.GOLD),
             ("TECH EMPLOYERS", "Hiring Employers", T.SKY), ("LAST 30 DAYS", "Jobs Last 30 Days", T.ROSE)]
    for (x, w), (label, m, c) in zip(row(4, M, 4 * 190 + 3 * G, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 76, label, m, c))
    v.append(insight("ins_tech", M + 4 * 190 + 4 * G, y0, CW - (4 * 190 + 4 * G), 76, "Insight Tech Market", T.TEAL))
    top = y0 + 76 + G
    full = 704 - top
    half = (full - G) / 2
    v.append(Vis("bar", "bar_techskills", M, top, 400, full, title="Most requested tech skills", subtitle="Top 15 in tech postings", cat=SKILL, vals=["Top 15 Skills"], color=T.TEAL))
    v.append(Vis("bar", "bar_techfield", 436, top, 400, half, title="Tech roles by field", cat=FIELD, vals=["Total Jobs"], color=T.TEAL))
    v.append(Vis("column", "col_techsen", 436, top + half + G, 400, half, title="Seniority of tech roles", subtitle="Only postings that state a level", cat=SENIORITY,
                 vals=["Jobs With Seniority"], color=T.GOLD, sort=("c", "Jobs", "Seniority", "Ascending")))
    v.append(Vis("table", "tbl_techemp", 848, top, 408, half, title="Top tech employers",
                 cols=[("c", "Employers", "Employer", "Employer", 250), ("m", "_Measures", "Named Employer Jobs", "Postings", 80)],
                 sort=("m", "_Measures", "Named Employer Jobs", "Descending")))
    v.append(Vis("column", "col_techmonth", 848, top + half + G, 408, half, title="Tech postings by month", subtitle="Last 12 months", cat=MLABEL, vals=["Monthly Jobs"], color=T.ROSE,
                 sort=("c", "Calendar", "Month Label", "Ascending"), opts={"cat_size": 8}))
    return p


def explorer() -> Page:
    p = Page("explorer", "Explorer", "bg_navy.png")
    p.visuals = chrome("explorer", "Job Explorer", "EVERY POSTING, ONE TABLE", "bg_navy.png", STRIP_EXPLORER)
    v, y0 = p.visuals, Y_STRIP
    v.append(Vis("card", "lbl_selection", M, y0, 560, 56, vals=["Selection Label"], color=T.GOLD, title="CURRENT SELECTION", opts={"size": 14}))
    cards = [("EMPLOYERS", "Hiring Employers", T.SKY), ("TECH & DATA", "Tech Jobs", T.TEAL), ("WITH SKILLS", "Jobs With Skills", T.VIOLET)]
    for (x, w), (label, m, c) in zip(row(3, M + 572, CW - 572, G), cards):
        v.append(kpi(f"kpi_{m}", x, y0, w, 56, label, m, c, size=18))
    top = y0 + 56 + G
    v.append(Vis("table", "tbl_jobs", M, top, CW, 704 - top, title="All postings", subtitle="Click the link column to open the original advert",
                 cols=[("c", "Jobs", "Job ID", "ID", 90), ("c", "Jobs", "Job Title", "Job title", 270), ("c", "Employers", "Employer", "Employer", 190),
                       ("c", "Jobs", "Field", "Field", 170), ("c", "Jobs", "Seniority", "Level", 80), ("c", "Locations", "Region", "Region", 100),
                       ("c", "Jobs", "Source", "Source", 70), ("c", "Jobs", "Posted Date", "Posted", 90), ("c", "Jobs", "Skills Count", "Skills", 50),
                       ("c", "Jobs", "Job Link", "Link", 120)],
                 sort=("c", "Jobs", "Posted Date", "Descending"), opts={"text_size": 9, "row_padding": 3}))
    return p


def data() -> Page:
    p = Page("data", "Data & Refresh", "bg_gold.jpg")
    p.visuals = chrome("data", "Data & Refresh", "HEALTH OF THE PIPELINE", "bg_gold.jpg", None)
    v = p.visuals
    y = Y_PLAIN
    fresh = [("JOB POSTINGS", "Total Jobs", T.GOLD, 22), ("SOURCES ACTIVE", "Sources Active", T.TEAL, 22), ("NEWEST SCRAPE", "Newest Scrape Date", T.VIOLET, 17),
             ("NEWEST POSTING", "Latest Posted Date", T.ROSE, 17), ("LAST POWER BI REFRESH", "Last Refresh", T.SKY, 13), ("STILL LISTED (7D)", "Active Listings", T.ORANGE, 22)]
    for (x, w), (label, m, c, s) in zip(row(6, M, CW), fresh):
        v.append(kpi(f"kpi_{m}", x, y, w, 76, label, m, c, size=s))
    quality = [("HAS A POSTING DATE", "% With Posted Date", T.GOLD), ("EXACT DATE", "% Exact Posted Date", T.TEAL), ("NAMED EMPLOYER", "% Named Employer", T.SKY),
               ("REGION KNOWN", "% Known Region", T.ORANGE), ("SENIORITY STATED", "% Seniority Stated", T.VIOLET), ("SKILLS LISTED", "Skills Coverage", T.ROSE)]
    for (x, w), (label, m, c) in zip(row(6, M, CW), quality):
        v.append(kpi(f"kpi_{m}", x, y + 88, w, 76, label, m, c))
    t3 = y + 176                                   # 294
    v.append(Vis("table", "tbl_sources", M, t3, 650, 180, title="Sources at a glance",
                 cols=[("c", "Jobs", "Source", "Source", 90), ("m", "_Measures", "Total Jobs", "Postings", 80), ("m", "_Measures", "Last Seen", "Last scraped", 100),
                       ("m", "_Measures", "% Exact Posted Date", "Exact date", 80), ("m", "_Measures", "% Named Employer", "Named employer", 115),
                       ("m", "_Measures", "Skills Coverage", "Skills listed", 95), ("m", "_Measures", "Avg Skills per Job", "Skills / job", 80)],
                 sort=("m", "_Measures", "Total Jobs", "Descending")))
    v.append(Vis("donut", "donut_source", 686, t3, 280, 180, title="Postings by source", cat=SOURCE, vals=["Total Jobs"], opts={"legend_pos": "Right"}))
    v.append(Vis("donut", "donut_precision", 978, t3, 278, 180, title="How exact are the dates?", cat=("Jobs", "Date Precision"), vals=["Total Jobs"], opts={"legend_pos": "Right"}))
    t4 = t3 + 180 + G                              # 486
    steps = [("1  SCRAPE", "Wuzzuf, Jooble,\nForasna, Bayt"), ("2  BRONZE", "Raw JSON files\nin MinIO"), ("3  SILVER", "Cleaned and\nde-duplicated"),
             ("4  GOLD", "Star schema\n(Parquet files)"), ("5  SQL SERVER", "JobMarketDW,\nschema gold"), ("6  POWER BI", "This report.\nPress Refresh")]
    for i, ((x, w), (head, body)) in enumerate(zip(row(6, M, CW, 10), steps)):
        lines = body.split("\n")
        v.append(Vis("text", f"step_{i}", x, t4, w, 104, alt=head, paragraphs=[
            para(run(head, 10, T.GOLD, bold=True)), para(run(" ", 5)), *[para(run(t, 9.5, T.TEXT2)) for t in lines]]))
    t5 = t4 + 104 + G                              # 602
    hw = (CW - G) / 2
    v.append(Vis("text", "howto_1", M, t5, hw, 102, alt="Step 1: update the data", paragraphs=[
        para(run("1  UPDATE THE DATA", 10, T.GOLD, bold=True)), para(run(" ", 4)),
        para(run("Run update.cmd (or python src/update_all.py). It scrapes the sources, loads the warehouse and prints a short summary.", 10, T.TEXT2)),
    ]))
    v.append(Vis("text", "howto_2", M + hw + G, t5, hw, 102, alt="Step 2: refresh this report", paragraphs=[
        para(run("2  REFRESH THIS REPORT", 10, T.GOLD, bold=True)), para(run(" ", 4)),
        para(run("Home tab > Refresh. Every page, number, ranking and insight sentence updates straight from the warehouse.", 10, T.TEXT2)),
    ]))
    return p


def cover() -> Page:
    """The luxury cover: background, glow and circuit lines are drawn in the colours of the two logos (make_assets.make_cover_bg)."""
    p = Page("cover", "Cover", "bg_cover.jpg")
    L, R = 48, 1232                                   # content edges
    v = [Vis("image", "bg", 0, 0, W, H, image="bg_cover.jpg", panel=False, alt="Background", opts={"scaling": "Fill"})]
    v.append(Vis("nav", "nav", L, 22, R - L, 32, panel=False, alt="Page navigation"))
    # ---- left: the title
    v.append(Vis("text", "cover_title", L, 74, 620, 186, panel=False, alt="Egypt Job Market Intelligence", paragraphs=[
        para(run("DEPI GRADUATION PROJECT  |  ROWAD MISR DIGITAL", 9, T.GOLD, bold=True)),
        para(run(" ", 4)),
        para(run("Egypt Job Market", 44, T.TEXT, bold=True)),
        para(run("Intelligence", 44, T.GOLD_LIGHT, bold=True)),
    ]))
    v.append(Vis("text", "cover_sub", L, 262, 600, 44, panel=False, alt="Subtitle", paragraphs=[
        para(run("From scraped job ads to a live dashboard: four sites, one lake, one warehouse, one refresh.", 11.5, T.TEXT2)),
    ]))
    # ---- left: live numbers (they follow the data)
    for (x, w), (label, m, c) in zip(row(3, L, 620, 14), [("JOB POSTINGS", "Total Jobs", T.GOLD), ("HIRING EMPLOYERS", "Hiring Employers", T.TEAL),
                                                          ("TECH AND DATA SHARE", "Tech Share", T.SKY)]):
        v.append(kpi(f"kpi_{m}", x, 326, w, 84, label, m, c, size=24, title_size=8))
    # ---- right: the partners
    v.append(Vis("text", "lbl_partners", 700, 72, 532, 22, panel=False, alt="In partnership with",
                 paragraphs=[para(run("IN PARTNERSHIP WITH", 9, T.GOLD, bold=True))]))
    v.append(Vis("image", "plate_mcit", 690, 96, 292, 198, image="cover_mcit.png", panel=False, opts={"scaling": "Fit"},
                 alt="Ministry of Communications and Information Technology"))
    v.append(Vis("image", "plate_rowad", 984, 96, 248, 198, image="cover_rowad.png", panel=False, opts={"scaling": "Fit"},
                 alt="Rowad Misr Digital"))
    v.append(Vis("text", "cover_cta", 700, 326, 532, 84, alt="Open the report", link_page="home", paragraphs=[
        para(run("ENTER THE REPORT  \u2192", 15, T.GOLD, bold=True)),
        para(run("Click here, or use the page buttons above (in Power BI Desktop hold Ctrl and click).", 9, T.TEXT2)),
    ]))
    # ---- bottom: data sources and tools
    v.append(Vis("text", "lbl_sources", L, 438, 400, 20, panel=False, alt="Data sources",
                 paragraphs=[para(run("DATA SOURCES", 9, T.GOLD, bold=True))]))
    for (x, w), (k, name) in zip(row(4, L, R - L, 16), [("wuzzuf", "Wuzzuf"), ("jooble", "Jooble"), ("forasna", "Forasna"), ("bayt", "Bayt")]):
        v.append(Vis("image", f"src_{k}", x, 462, w, w * 150 / 480, image=f"src_{k}.png", panel=False, opts={"scaling": "Fit"}, alt=f"{name} logo"))
    v.append(Vis("text", "lbl_tech", L, 566, 400, 20, panel=False, alt="Built with",
                 paragraphs=[para(run("BUILT WITH", 9, T.GOLD, bold=True))]))
    for (x, w), (k, name) in zip(row(6, L, R - L, 12), [("python", "Python"), ("docker", "Docker"), ("minio", "MinIO"), ("sqlserver", "SQL Server"),
                                                         ("powerbi", "Power BI"), ("airflow", "Airflow")]):
        v.append(Vis("image", f"tech_{k}", x, 590, w, w * 150 / 480, image=f"tech_{k}.png", panel=False, opts={"scaling": "Fit"}, alt=f"{name} logo"))
    p.visuals = v
    return p


def performance() -> Page:
    p = Page("performance", "Performance", "bg_solar.jpg")
    p.visuals = chrome("performance", "Pipeline Performance", "HOW HARD THE LAST UPDATE WORKED", "bg_solar.jpg", None)
    v = p.visuals
    y = Y_PLAIN
    specs = [("LAST UPDATE (MIN)", "Last Run Minutes", T.GOLD, 22), ("AVG CPU (%)", "Last Run Avg CPU", T.TEAL, 22), ("PEAK MEMORY (MB)", "Last Run Peak RAM", T.VIOLET, 22),
             ("PEAK THREADS", "Last Run Peak Threads", T.ROSE, 22), ("CPU CORES", "Machine Cores", T.SKY, 22), ("UPDATES LOGGED", "Runs Logged", T.ORANGE, 22)]
    for (x, w), (label, m, c, s) in zip(row(6, M, CW), specs):
        v.append(kpi(f"kpi_{m}", x, y, w, 70, label, m, c, size=s))
    v.append(insight("ins_perf", M, y + 80, CW, 46, "Insight Performance", T.GOLD, label="WHAT THE LOG SAYS", size=11))
    sy = y + 80 + 46 + 8                          # logo strip: the tools whose work is measured here
    v.append(Vis("text", "lbl_stack", M, sy + 14, 150, 22, panel=False, alt="Measured stack",
                 paragraphs=[para(run("MEASURED STACK", 9, T.GOLD, bold=True))]))
    for (x, w), k in zip(row(6, M + 170, CW - 170, 10), ["python", "minio", "sqlserver", "docker", "airflow", "powerbi"]):
        v.append(Vis("image", f"tech_{k}", x, sy, w, w * 150 / 480, image=f"tech_{k}.png", panel=False, opts={"scaling": "Fit"}, alt=f"{k} logo"))
    top = sy + (CW - 170 - 50) / 6 * 150 / 480 + G
    h = (704 - top - G) / 2
    v.append(Vis("bar", "bar_stage_time", M, top, 400, h, title="Seconds per stage", subtitle="Newest update", cat=("Pipeline Runs", "Stage"),
                 vals=["Stage Seconds Last Run"], color=T.GOLD, sort=("c", "Pipeline Runs", "Stage", "Ascending")))
    v.append(Vis("bar", "bar_stage_cpu", M + 412, top, 400, h, title="Average CPU per stage (%)", subtitle="All cores = 100", cat=("Pipeline Runs", "Stage"),
                 vals=["Stage CPU Last Run"], color=T.TEAL, sort=("c", "Pipeline Runs", "Stage", "Ascending")))
    v.append(Vis("bar", "bar_stage_ram", M + 824, top, 408, h, title="Peak memory per stage (MB)", subtitle="Newest update", cat=("Pipeline Runs", "Stage"),
                 vals=["Stage RAM Last Run"], color=T.VIOLET, sort=("c", "Pipeline Runs", "Stage", "Ascending")))
    t2 = top + h + G
    v.append(Vis("line", "line_runs", M, t2, 520, h, title="Update duration over time", subtitle="Seconds per update", cat=("Pipeline Runs", "Run Started"),
                 vals=["Run Seconds"], color=T.ROSE))
    v.append(Vis("table", "tbl_stages", 556, t2, 700, h, title="Every stage of the newest update",
                 cols=[("c", "Pipeline Runs", "Stage", "Stage", 150), ("c", "Pipeline Runs", "Status", "Status", 70), ("m", "_Measures", "Stage Seconds Last Run", "Seconds", 80),
                       ("m", "_Measures", "Stage CPU Last Run", "CPU %", 70), ("m", "_Measures", "Stage RAM Last Run", "Peak MB", 80),
                       ("m", "_Measures", "Stage Threads Last Run", "Threads", 75)],
                 opts={"text_size": 9}))
    return p


def build_pages() -> list[Page]:
    return [cover(), home(), overview(), trends(), roles(), employers(), geography(), skills(), tech(), explorer(), data(), performance()]


if __name__ == "__main__":
    for pg in build_pages():
        print(pg.key, len(pg.visuals), "visuals")
    print("map axes", MAP_AXES)
