# Power BI report - Egypt Job Market Intelligence

12 pages, a star-schema model, 85 measures, the DEPI / Ministry of Communications and IT logos and the gold-and-navy look of the
background pictures. Everything is read from SQL Server (`JobMarketDW`, schema `gold`), so **one click on Refresh updates every page**.

## افتحه في 4 خطوات

1. نزّل **آخر نسخة من Power BI Desktop** (Windows).
2. اضغط مرتين على `JobMarket.pbip`. (لو الملف اتفتح بـ "Open with..." اختار Power BI Desktop.)
3. أول مرة: **Home > Refresh** ← اختار **Windows** ← **Connect**. لو ظهرت رسالة عن "encrypted connection" اضغط **OK** (ده السيرفر المحلي).
4. بعد أي `update.cmd` جديد: **Home > Refresh** بس. كل الصفحات والأرقام والجمل بتتحدّث لوحدها.

> لو `setup.cmd` اتشغّل على جهازك، هو ضبط اسم السيرفر في الملف ده تلقائيًا. لو لسه بتحتاج تغيّره:
> **Home > Transform data > Edit parameters** ← `ServerName` (مثلًا `localhost` أو `localhost\SQLEXPRESS`) و`DatabaseName` ← OK ← **Apply changes**.

## Open it (English)

1. Install the latest **Power BI Desktop** (Windows only).
2. Double-click `JobMarket.pbip`.
   If Desktop says it cannot open a project / enhanced report format: *File > Options and settings > Options > Preview features*, switch on
   **Power BI Project (.pbip) save option**, **Store semantic model using TMDL format** and **Store reports using enhanced metadata format (PBIR)**,
   restart Desktop and open the file again (recent builds have these on by default).
3. First time: **Home > Refresh**, choose **Windows** credentials, **Connect**. Accept the "encrypted connection" prompt for a local SQL Server.
4. Afterwards, after every `update.cmd`: **Home > Refresh**.

## The 12 pages (plus Cover and Performance, see below)

| Page | What it answers |
|---|---|
| **Cover** (first page) | Logos of the partners, the four job sites and the tools. All ten logos are included; to swap one, put the new file in `_builder/assets_src/logos/` (see the README there), close Power BI and run `add_logos.cmd` |
| **Performance** (last page) | Time, CPU, memory and threads of every `update.cmd` stage. It fills after the first `update.cmd` and a Refresh; until then it says so |
| Home | Cover: headline numbers, key insights, where the data comes from, navigation |
| Overview | The market in one screen: postings by field, source, month and the busiest regions |
| Trends | Last 7 / 30 days, daily postings (60 days), weekdays, monthly by source, weekly postings; windows follow the newest posting date |
| Roles | Postings by field, field x seniority matrix, seniority levels, most common job titles |
| Employers | Most active employers, what they hire for (treemap), concentration of the top 15, league table |
| Geography | Egypt bubble map, busiest governorates, postings by area, region table |
| Skills | Most requested skills, skill categories, skills per posting, skill league table |
| Tech Spotlight | Only "Tech & Data" postings: tech skills, roles by field, seniority, top tech employers, monthly trend, share of the whole market |
| Explorer | Filterable table of every posting with a link to the original ad |
| Data & Refresh | Freshness and data-quality KPIs, a sources table, how exact the dates are, the pipeline steps and how to refresh |

Slicers (Field, Region, Source, Segment, Seniority, Posted month) are synced across pages; the page navigator on every page is the same.

## Why every page updates after a Refresh

* No number, ranking or sentence is typed into the report. Cards, "key insight" sentences and the "Report refreshed ..." label are DAX measures.
* Top-N lists (Top 15 skills / employers, Top 12 regions) are measure-based (`RANKX`): a new #1 appears by itself.
* Time windows (last 12 months, 13 weeks, 60 days, "last 7/30 days") are measured from the **newest posting date in the data**, so an old
  posting can never stretch the axes.
* `Calendar` is built in Power Query from the first to the last posting date: no gaps, no manual dates.
* `Refresh Info` stamps the time of each refresh (shown on every page, top right).
* About 1,100 postings only say "2 months ago". They count in monthly charts but never in daily / weekly ones (those use exact dates only).

## Data model

`Jobs` (one row per posting) is the centre. Employers, Locations, Calendar and Skills filter it; `Job Skills` links jobs to skills (many-to-many through
a bridge, the only bi-directional relationship). Auto date/time is off; every measure is explicit.

```
Employers --\
Locations ---+--> Jobs <--(both ways)-- Job Skills --> Skills
Calendar ----/
_Measures  (all 67 measures)        Refresh Info (one row: the last refresh time)
```

Columns added in Power Query on top of the `gold` tables (see `JobMarket.SemanticModel/definition/tables/*.tmdl`): `Jobs[Segment]` ("Tech & Data" / "Other"),
`Jobs[Date Precision]` (exact date / month only), `Jobs[Skills Band]`, `Jobs[Seniority Order]`, `Employers[Employer Type]` (named / confidential),
`Locations[Area]` (Greater Cairo, Nile Delta, ...), `Locations[Latitude / Longitude]` (governorate centres, for the bubble map) and the whole `Calendar` table.

## Change things

| I want to... | Do this |
|---|---|
| Point the report at another SQL Server | *Transform data > Edit parameters* (or fix `.env` and run `setup.cmd`) |
| Share the report | Send the whole project folder; the other person runs `setup.cmd`. Or *File > Save as* a single `.pbix` (it contains the data loaded at that moment) |
| Schedule refresh in the Power BI service | Needs an on-premises data gateway for a local SQL Server (Pro licence). Without it: refresh in Desktop after `update.cmd` |
| Edit visuals | Edit in Desktop and save as usual (it stays a PBIP). **Then do not regenerate**, regeneration overwrites your edits |
| Change colours, fonts, pages, logos | Edit `_builder/theme.py`, `pages.py`, `assets_src/` and regenerate (below) |

### Regenerate the whole report from code (optional, power users)

Close Power BI Desktop first. The generator rewrites the three project items in this folder.

```
cd powerbi\_builder
pip install -r requirements-builder.txt
python generate_report.py .. --server localhost --database JobMarketDW
python validate_report.py ..
python validate_model.py ..\JobMarket.SemanticModel
```

`validate_report.py` checks every report file against Microsoft's published JSON schemas (`_builder/schemas`, MIT licence), every field reference against
the model, and the page layout. `tools/check_m.js` checks the Power Query code with Microsoft's open-source M parser (`npm install @microsoft/powerquery-parser
@microsoft/powerquery-language-services` in `_builder/tools`, then `node check_m.js m_queries.json`).

## What was checked, and what was not (please read)

This project was generated by code in an environment **without Power BI Desktop**, so it could not be opened there. What was verified:

* all 231 report / model property files validate against Microsoft's published schemas; 256 table / column / measure references in the report exist in the model;
* the Power Query (M) code of all 7 queries parses with Microsoft's M parser; the TMDL / DAX syntax passes a custom checker;
* the measures were re-implemented in Python / pandas and evaluated on the real warehouse data (this produced the numbers in the preview pictures);
  that is a logic check, **not** the DAX engine;
* page layout: nothing outside the canvas, no accidental overlaps, all pictures present.

What only Power BI Desktop can confirm, so look at these first when you open the file: the exact look of every visual (fonts, spacing, label rotation), the
Egypt bubble map (a picture with a transparent scatter chart on top, same rectangle, fixed axis ranges), Arabic names in tooltips, and the first refresh.
The preview pictures that came with the project are **mock-ups drawn from the same specification, not screenshots**.
If Desktop shows an error or something looks wrong, copy the exact message (or a screenshot) and it can be fixed in the generator in minutes.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Desktop cannot open the `.pbip` | Update Power BI Desktop; enable the three preview features listed above; restart |
| Every visual is empty after opening | Normal: the project is saved without data. **Home > Refresh** |
| "We couldn't authenticate / can't connect" on refresh | SQL Server stopped, or wrong `ServerName`. Start the SQL Server service, then *Edit parameters*. SQL login instead of Windows: choose the **Database** tab in the credentials dialog |
| "Login failed for user" | Your Windows user has no login on that SQL Server (SSMS > Security > Logins > New Login), or use SQL authentication |
| Visuals say "Something's wrong with one or more fields" | The warehouse lacks a table / column: run `setup.cmd` (it upgrades `gold` in place), then Refresh |
| Report is empty although refresh worked | `gold.fact_jobs` has no rows: run `check.cmd`, then `update.cmd --skip-scrape` |
| "Information is required about data privacy" | Choose **Ignore privacy level checks** (all data comes from one local SQL Server) |
| Bubbles are not on the right cities | The map is a picture + a scatter chart in the same rectangle. If you resize one, give the other exactly the same size and position |
| `Last Refresh` shows an old time | Refresh did not finish; look for an error in the status bar |

## Navigating between pages

In Power BI **Desktop** the page buttons at the top need **Ctrl + click** (this is how Desktop protects buttons while you can edit). After you publish, or in the Power BI service, a normal click works. The page tabs at the bottom always work.

## Fields: "Other", "Unspecified", "Not disclosed"

Field and seniority come from rules on the job title (`src/rules.py`). Only about 2% of postings stay `Other`. `Unspecified` seniority is genuine: most postings do not state a level. Employers that hide their name show as `Confidential` or `Not disclosed`. After changing the rules run `update.cmd --rebuild`, then Refresh in Power BI.
