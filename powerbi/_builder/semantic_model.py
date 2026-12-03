"""Semantic model definition (tables, relationships, measures) and the TMDL writer.

The model reads the star schema that the pipeline loads into SQL Server (database JobMarketDW, schema gold):
    gold.fact_jobs, gold.fact_job_skills, gold.dim_company, gold.dim_location, gold.dim_skill, gold.dim_date
and exposes it with business-friendly names.  Everything here is plain data so the report generator and the
validator use exactly the same names (a typo in a visual would be caught before the file is ever opened).
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

NS = uuid.UUID("6f0f1d0e-4b52-4a0f-9a7e-3f1d6f4c9a10")     # fixed namespace -> the same GUIDs on every rebuild


def guid(*parts: str) -> str:
    return str(uuid.uuid5(NS, "/".join(parts)))


def q(name: str) -> str:
    """TMDL / DAX identifier quoting: single quotes unless the name is a plain identifier."""
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


# --------------------------------------------------------------------------------------------- model objects
@dataclass
class Column:
    name: str                         # name in the model (also the column name coming out of Power Query)
    dtype: str                        # string | int64 | dateTime | boolean | double
    hidden: bool = False
    fmt: str | None = None
    category: str | None = None       # dataCategory (WebUrl, Country ...)
    sort_by: str | None = None
    key: bool = False
    summarize: str = "none"
    description: str | None = None
    date_only: bool = False           # dateTime column that only carries a date (adds the UnderlyingDateTimeDataType annotation)
    inferred: bool = False            # column of a calculated table whose name / type Desktop infers


@dataclass
class Measure:
    name: str
    expr: str
    fmt: str | None = None
    folder: str | None = None
    description: str | None = None
    hidden: bool = False


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    measures: list[Measure] = field(default_factory=list)
    m: str = ""                       # Power Query (M) partition source
    dax: str = ""                     # calculated-table expression (used instead of m)
    hidden: bool = False
    category: str | None = None       # dataCategory (Time for the date table)
    description: str | None = None

    def col(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


@dataclass
class Relationship:
    from_table: str
    from_col: str
    to_table: str
    to_col: str
    both: bool = False                # bi-directional filtering (bridge table -> fact)


# --------------------------------------------------------------------------------------------- Power Query (M)
def m_source(table: str) -> str:
    return (f'    Source = Sql.Database(ServerName, DatabaseName, [CreateNavigationProperties = false]),\n'
            f'    Raw = Source{{[Schema = "gold", Item = "{table}"]}}[Data]')


def m_steps(first: str, steps: list[tuple[str, str]]) -> str:
    """Chain  name = expression  steps; every step takes the previous step as its first argument."""
    out, prev = [], first
    for name, expr in steps:
        out.append(f"    {name} = {expr.replace('{prev}', prev)}")
        prev = name
    return ",\n".join(out), prev


def m_query(db_table: str, steps: list[tuple[str, str]], pre: str = "") -> str:
    body, last = m_steps("Raw", steps)
    head = m_source(db_table) + ",\n" + (pre + ",\n" if pre else "")
    return f"let\n{head}{body}\nin\n    {last}"


def tx(pairs: list[tuple[str, str]]) -> str:
    return "{" + ", ".join(f'{{"{c}", {t}}}' for c, t in pairs) + "}"


def renames(pairs: list[tuple[str, str]]) -> str:
    return "{" + ", ".join(f'{{"{a}", "{b}"}}' for a, b in pairs) + "}"


SKILL_CATEGORY_FN = '''    Categorize = (s as nullable text) as text =>
        let
            l = Text.Lower(s ?? ""),
            tokens = List.Select(Text.SplitAny(l, " /-_.,()&+#:"), each _ <> ""),
            hasToken = (kw as list) as logical => List.ContainsAny(tokens, kw),
            hasText = (kw as list) as logical => List.AnyTrue(List.Transform(kw, each Text.Contains(l, _))),
            isExact = (kw as list) as logical => List.Contains(kw, l),
            result =
                if hasText({"communication", "leadership", "problem solving", "negotiat", "teamwork", "time management", "presentation", "attention to detail", "interpersonal", "critical thinking", "adaptab", "multitask", "analytical", "collaboration", "organizational", "decision making", "self-motivat", "work under pressure"}) or hasToken({"english", "arabic", "creativity"}) then "Soft Skills"
                else if hasText({"pharma", "medical", "clinical", "hospital", "health", "nursing", "patient", "dental", "laborator"}) then "Healthcare & Pharma"
                else if hasText({"sql", "oracle", "database", "postgres", "mongodb", "redis", "dynamodb", "cassandra", "elasticsearch", "ssis", "ssrs", "ssas"}) then "Databases & SQL"
                else if hasText({"machine learning", "deep learning", "data science", "data analy", "data engineer", "data model", "data warehouse", "data visual", "data mining", "big data", "tensorflow", "pytorch", "scikit", "nlp", "power bi", "tableau", "looker", "business intelligence", "databricks", "snowflake", "spark", "kafka", "etl", "statistic", "analytics", "reporting", "llm", "generative"}) or hasToken({"ai", "bi", "ml", "dax", "hadoop", "airflow", "dbt", "pandas", "numpy"}) or isExact({"analysis", "data"}) then "Data, AI & BI"
                else if hasText({"azure", "aws", "gcp", "cloud", "devops", "docker", "kubernetes", "terraform", "jenkins", "ansible", "linux", "microservice"}) or hasToken({"git", "github", "gitlab", "ci", "cd", "sre"}) then "Cloud & DevOps"
                else if hasText({"python", "java", "typescript", "react", "angular", "vue", "node", "spring", "django", "flask", "laravel", "php", "html", "css", "kotlin", "swift", "flutter", "software", "programming", "full stack", "backend", "frontend", "restful", "oop", "sdlc", "selenium", "agile", "scrum", "jira", "testing", "test automation", "web development", "mobile development", "jquery", "cypress", "postman", "scala", "mvvm", "mvc", "nestjs", "wordpress", "saas", "application support", "bug tracking"}) or hasToken({"c", "net", "go", "rust", "ruby", "qa", "ui", "ux", "api", "apis", "ios", "android", "uat"}) or isExact({"architecture"}) then "Programming & Software"
                else if hasText({"network", "cyber", "security", "system admin", "help desk", "it support", "technical support", "troubleshoot", "ccna", "ccnp", "firewall", "telecom", "infrastructure", "windows", "vmware", "computer", "active directory", "itil", "mcsa", "virtualization", "hardware", "cisco", "system integration", "configuration"}) or hasToken({"it", "lan", "wan", "vpn"}) then "IT & Infrastructure"
                else if hasText({"autocad", "revit", "mechanical", "electrical", "civil", "plc", "scada", "mechatronic", "construction", "maintenance", "boq", "tender", "hvac", "safety", "quality control", "quality assurance", "installation", "structural", "engineering", "manufactur", "production", "industrial", "shop drawing", "electronics", "chemi", "firefighting", "fire alarm", "cctv", "knx", "lighting", "home automation", "control systems", "power systems", "oil", "quantity surveying", "contracting", "agricultur"}) or hasToken({"mep", "bim", "cad", "iso"}) or isExact({"automation", "power"}) then "Engineering & Technical"
                else if hasText({"sales", "marketing", "seo", "social media", "b2b", "b2c", "lead generation", "business development", "customer", "crm", "account management", "commerce", "advertis", "brand", "content", "copywriting", "market research", "market analysis", "retail", "merchandis", "call center", "outbound", "chat support", "client", "public relations", "relationship", "pricing", "fmcg", "distribution", "real estate", "hospitality", "tourism"}) or hasToken({"sem", "pr"}) then "Sales, Marketing & Customer"
                else if hasText({"finance", "financial", "accounting", "accounts", "audit", "tax", "budget", "procurement", "purchasing", "supply chain", "logistics", "inventory", "warehouse", "erp", "sap", "odoo", "project management", "project coordination", "risk", "human resources", "recruit", "talent acquisition", "interviewing", "payroll", "administration", "business analysis", "excel", "office", "management", "planning", "process improvement", "process optimization", "continuous improvement", "six sigma", "cost", "forecasting", "scheduling", "primavera", "compliance", "regulatory", "documentation", "data entry", "banking", "fintech", "export", "import", "freight", "sourcing", "spare parts", "coordination", "root cause", "pmp"}) or hasToken({"cfa", "cma", "mba", "hr", "kpi", "coo"}) then "Business & Operations"
                else if hasText({"design", "photoshop", "illustrator", "figma", "video", "animation", "photograph", "adobe", "creative", "canva", "motion graphics", "graphic"}) then "Design & Media"
                else "Other"
        in
            result'''

# governorate aliases: spelling variants and cities -> the governorate they belong to (done in Power Query so the
# warehouse stays untouched).  Anything unknown is kept as it came.
REGION_ALIASES = {
    "Qalubia": "Qalyubia", "Qalyub": "Qalyubia", "Obour City": "Qalyubia", "Al Obour": "Qalyubia", "Shubra El Kheima": "Qalyubia",
    "Banha": "Qalyubia", "Khanka": "Qalyubia",
    "Monufya": "Monufia", "Menofia": "Monufia", "Alsadat City": "Monufia", "Sadat City": "Monufia", "Shibin El Kom": "Monufia",
    "Asyut": "Assiut", "Mersa Matruh": "Matruh", "Marsa Matrouh": "Matruh", "Marsa Matruh": "Matruh", "North Coast": "Matruh",
    "El Alamein": "Matruh", "New Alamein": "Matruh", "Sidi Abdel Rahman": "Matruh",
    "New Cairo": "Cairo", "Greater Cairo": "Cairo", "Badr": "Cairo", "Badr City": "Cairo", "Nasr City": "Cairo", "Maadi": "Cairo",
    "Heliopolis": "Cairo", "Shorouk City": "Cairo", "El Shorouk": "Cairo", "New Capital": "Cairo", "Administrative Capital": "Cairo",
    "New Administrative Capital": "Cairo", "Mokattam": "Cairo", "Rehab City": "Cairo", "Madinaty": "Cairo", "15th of May City": "Cairo",
    "Sheikh Zayed City": "Giza", "Sheikh Zayed": "Giza", "6th of October City": "Giza", "6th of October": "Giza", "October": "Giza",
    "6 October": "Giza", "Smart Village": "Giza", "Dokki": "Giza", "Mohandessin": "Giza", "Haram": "Giza",
    "Borg El Arab": "Alexandria", "Borg Al Arab": "Alexandria", "Burj Al Arab": "Alexandria",
    "Mansoura": "Dakahlia", "Tanta": "Gharbia", "Mahalla": "Gharbia", "El Mahalla El Kubra": "Gharbia", "Zagazig": "Sharqia",
    "10th of Ramadan City": "Sharqia", "10th of Ramadan": "Sharqia", "Damanhour": "Beheira", "Kafr Elsheikh": "Kafr El Sheikh",
    "Hurghada": "Red Sea", "Safaga": "Red Sea", "Marsa Alam": "Red Sea", "El Gouna": "Red Sea",
    "Sharm El Sheikh": "South Sinai", "Sharm El-Sheikh": "South Sinai", "Dahab": "South Sinai",
    "Ain Sokhna": "Suez", "Ain Al Sokhna": "Suez", "Al Sokhna": "Suez", "Arish": "North Sinai", "El Arish": "North Sinai",
    "Kharga": "New Valley", "Faiyum": "Fayoum", "Beni Sweif": "Beni Suef", "Bani Suef": "Beni Suef", "Minia": "Minya",
    "Port Fouad": "Port Said", "Port Said City": "Port Said", "Asyout": "Assiut",
    "أخرى": "Unknown",
}

# approximate governorate centres (latitude, longitude) used by the schematic map; the positions of the three
# Greater-Cairo governorates are nudged apart so their bubbles do not sit on top of each other.
GOVERNORATE_COORDS = {
    "Cairo": (30.05, 31.40), "Giza": (29.82, 30.95), "Qalyubia": (30.40, 31.28), "Alexandria": (31.20, 29.92),
    "Matruh": (31.00, 27.25), "Beheira": (30.90, 30.40), "Kafr El Sheikh": (31.11, 30.94), "Dakahlia": (31.05, 31.38),
    "Damietta": (31.42, 31.82), "Port Said": (31.27, 32.30), "Gharbia": (30.79, 31.00), "Monufia": (30.55, 30.95),
    "Sharqia": (30.59, 31.55), "Ismailia": (30.60, 32.27), "Suez": (29.97, 32.55), "North Sinai": (31.00, 33.80),
    "South Sinai": (28.50, 33.90), "Red Sea": (26.80, 33.80), "Fayoum": (29.35, 30.75), "Beni Suef": (29.00, 31.15),
    "Minya": (28.11, 30.75), "Assiut": (27.18, 31.18), "Sohag": (26.56, 31.69), "Qena": (26.16, 32.72),
    "Luxor": (25.69, 32.64), "Aswan": (24.09, 32.90), "New Valley": (25.45, 30.55),
}

AREA_GROUPS = [
    ("Greater Cairo", ["Cairo", "Giza", "Qalyubia"]),
    ("Alexandria & North Coast", ["Alexandria", "Matruh"]),
    ("Nile Delta", ["Dakahlia", "Gharbia", "Sharqia", "Beheira", "Monufia", "Damietta", "Kafr El Sheikh"]),
    ("Canal, Sinai & Red Sea", ["Suez", "Port Said", "Ismailia", "North Sinai", "South Sinai", "Red Sea"]),
    ("Upper Egypt", ["Fayoum", "Beni Suef", "Minya", "Assiut", "Sohag", "Qena", "Luxor", "Aswan", "New Valley"]),
]


def m_text(v: str) -> str:
    return '"' + v.replace('"', '""') + '"'


def m_field(v: str) -> str:
    """record field name in M: plain identifier or #"quoted" """
    return v if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", v) else '#"' + v.replace('"', '""') + '"'


def m_aliases() -> str:
    items = ", ".join(f"{m_field(k)} = {m_text(v)}" for k, v in REGION_ALIASES.items())
    return "    Aliases = [" + items + "]"


def m_coords() -> str:
    items = ", ".join(f"{m_field(k)} = {{{la}, {lo}}}" for k, (la, lo) in GOVERNORATE_COORDS.items())
    return "    Coordinates = [" + items + "]"


def area_rule() -> str:
    lines = ['if [country] = "Unknown" then "Unknown"',
             '            else if [country] <> "Egypt" then "International"',
             '            else if [region_clean] = "Remote" then "Remote"']
    for label, regs in AREA_GROUPS:
        lst = ", ".join(m_text(r) for r in regs)
        lines.append(f'            else if List.Contains({{{lst}}}, [region_clean]) then {m_text(label)}')
    lines.append('            else if [region_clean] = "Unknown" then "Unknown"')
    lines.append('            else "Other Egypt"')
    return "\n".join(lines)


def build_tables() -> list[Table]:
    # ---------------------------------------------------------------- Jobs  (gold.fact_jobs)
    jobs_cols = ["job_id", "title", "field", "seniority", "link", "company_key", "location_key", "date_key", "posted_at",
                 "posted_precision", "last_seen_at", "skills_count", "source", "is_tech"]
    jobs_types = [("job_id", "type text"), ("title", "type text"), ("field", "type text"), ("seniority", "type text"),
                  ("link", "type text"), ("company_key", "Int64.Type"), ("location_key", "Int64.Type"),
                  ("date_key", "Int64.Type"), ("posted_at", "type datetime"), ("posted_precision", "type text"),
                  ("last_seen_at", "type datetime"), ("skills_count", "Int64.Type"), ("source", "type text"),
                  ("is_tech", "type logical")]
    jobs_m = m_query("fact_jobs", [
        ("Selected", f"Table.SelectColumns({{prev}}, {{{', '.join(chr(34) + c + chr(34) for c in jobs_cols)}}}, MissingField.UseNull)"),
        ("Typed", f"Table.TransformColumnTypes({{prev}}, {tx(jobs_types)})"),
        ("Cleaned", 'Table.TransformColumns({prev}, {'
                    '{"field", each if _ = null or _ = "" then "Other" else _, type text}, '
                    '{"seniority", each if _ = null or _ = "" then "Unspecified" else _, type text}, '
                    '{"source", each if _ = null or _ = "" then "Unknown" else Text.Proper(_), type text}, '
                    '{"posted_precision", each if _ = "day" then "Exact date" else if _ = "month" then "Month only (approx.)" else "Unknown", type text}, '
                    '{"skills_count", each if _ = null then 0 else _, Int64.Type}, '
                    '{"is_tech", each _ = true, type logical}})'),
        ("WithPostedDate", 'Table.AddColumn({prev}, "posted_date", each if [posted_at] = null then null else Date.From([posted_at]), type date)'),
        ("WithSegment", 'Table.AddColumn({prev}, "segment", each if [is_tech] then "Tech & Data" else "Other Fields", type text)'),
        ("WithSeniorityOrder", 'Table.AddColumn({prev}, "seniority_order", each if [seniority] = "Junior" then 1 else if [seniority] = "Mid" then 2 else if [seniority] = "Senior" then 3 else if [seniority] = "Supervisor" then 4 else if [seniority] = "Manager" then 5 else 6, Int64.Type)'),
        ("WithSkillsBand", 'Table.AddColumn({prev}, "skills_band", each if [skills_count] = 0 then "No skills listed" else if [skills_count] <= 3 then "1-3 skills" else if [skills_count] <= 6 then "4-6 skills" else if [skills_count] <= 10 then "7-10 skills" else "11+ skills", type text)'),
        ("WithSkillsBandOrder", 'Table.AddColumn({prev}, "skills_band_order", each if [skills_count] = 0 then 0 else if [skills_count] <= 3 then 1 else if [skills_count] <= 6 then 2 else if [skills_count] <= 10 then 3 else 4, Int64.Type)'),
        ("Renamed", "Table.RenameColumns({prev}, " + renames([
            ("job_id", "Job ID"), ("title", "Job Title"), ("field", "Field"), ("seniority", "Seniority"),
            ("link", "Job Link"), ("company_key", "Employer Key"), ("location_key", "Location Key"),
            ("date_key", "Date Key"), ("posted_at", "Posted At"), ("posted_precision", "Date Precision"),
            ("last_seen_at", "Last Seen At"), ("skills_count", "Skills Count"), ("source", "Source"),
            ("is_tech", "Is Tech"), ("posted_date", "Posted Date"), ("segment", "Segment"),
            ("seniority_order", "Seniority Order"), ("skills_band", "Skills Band"),
            ("skills_band_order", "Skills Band Order")]) + ")"),
    ])
    jobs = Table("Jobs", m=jobs_m, description="One row per job posting (gold.fact_jobs).", columns=[
        Column("Job ID", "string"),
        Column("Job Title", "string"),
        Column("Field", "string", description="Job field assigned by the pipeline (Data & Analytics, Engineering, Sales ...)."),
        Column("Seniority", "string", sort_by="Seniority Order"),
        Column("Job Link", "string", category="WebUrl"),
        Column("Employer Key", "int64", hidden=True),
        Column("Location Key", "int64", hidden=True),
        Column("Date Key", "int64", hidden=True),
        Column("Posted At", "dateTime", hidden=True, fmt="dd mmm yyyy hh:nn"),
        Column("Posted Date", "dateTime", fmt="dd mmm yyyy", date_only=True),
        Column("Date Precision", "string", description="Exact date = the site gave a day; Month only = the site only said '2 months ago'."),
        Column("Last Seen At", "dateTime", hidden=True, fmt="dd mmm yyyy hh:nn"),
        Column("Skills Count", "int64", fmt="0"),
        Column("Skills Band", "string", sort_by="Skills Band Order"),
        Column("Skills Band Order", "int64", hidden=True),
        Column("Source", "string"),
        Column("Is Tech", "boolean", hidden=True),
        Column("Segment", "string", description="Tech & Data = data / software / IT roles (the project focus). Other Fields = everything else."),
        Column("Seniority Order", "int64", hidden=True),
    ])

    # ---------------------------------------------------------------- Employers  (gold.dim_company)
    emp_m = m_query("dim_company", [
        ("Selected", 'Table.SelectColumns({prev}, {"company_key", "company_name", "is_confidential"}, MissingField.UseNull)'),
        ("Typed", 'Table.TransformColumnTypes({prev}, {{"company_key", Int64.Type}, {"company_name", type text}, {"is_confidential", type logical}})'),
        ("Cleaned", 'Table.TransformColumns({prev}, {{"is_confidential", each _ = true, type logical}})'),
        ("WithType", 'Table.AddColumn({prev}, "employer_type", each if [is_confidential] then "Confidential" else if List.Contains({"", "n/a", "na", "unknown", "none", "null", "-", "not specified", "not disclosed", "confidential"}, Text.Lower(Text.Trim([company_name] ?? ""))) then "Not disclosed" else "Named employer", type text)'),
        ("Labelled", 'Table.TransformColumns({prev}, {{"company_name", each if _ = null or List.Contains({"", "n/a", "na", "unknown", "none", "null", "-", "not specified"}, Text.Lower(Text.Trim(_))) then "Not disclosed" else _, type text}})'),
        ("Renamed", 'Table.RenameColumns({prev}, {{"company_key", "Employer Key"}, {"company_name", "Employer"}, {"is_confidential", "Is Confidential"}, {"employer_type", "Employer Type"}})'),
    ])
    employers = Table("Employers", m=emp_m, description="Hiring companies (gold.dim_company).", columns=[
        Column("Employer Key", "int64", hidden=True),
        Column("Employer", "string"),
        Column("Is Confidential", "boolean", hidden=True),
        Column("Employer Type", "string", description="Named employer / Confidential (hidden employer) / Not disclosed (N/A). Rankings use named employers only."),
    ])

    # ---------------------------------------------------------------- Locations  (gold.dim_location)
    loc_m = m_query("dim_location", [
        ("Selected", 'Table.SelectColumns({prev}, {"location_key", "country", "region", "district"}, MissingField.UseNull)'),
        ("Typed", 'Table.TransformColumnTypes({prev}, {{"location_key", Int64.Type}, {"country", type text}, {"region", type text}, {"district", type text}})'),
        ("WithRegion", 'Table.AddColumn({prev}, "region_clean", each if [region] = null or Text.Trim([region]) = "" then "Unknown" else Record.FieldOrDefault(Aliases, Text.Trim([region]), Text.Trim([region])), type text)'),
        ("WithLatitude", 'Table.AddColumn({prev}, "latitude", each if [country] = "Egypt" then Record.FieldOrDefault(Coordinates, [region_clean], {null, null}){0} else null, type number)'),
        ("WithLongitude", 'Table.AddColumn({prev}, "longitude", each if [country] = "Egypt" then Record.FieldOrDefault(Coordinates, [region_clean], {null, null}){1} else null, type number)'),
        ("WithArea", 'Table.AddColumn({prev}, "area", each ' + area_rule() + ', type text)'),
        ("Final", 'Table.SelectColumns({prev}, {"location_key", "country", "region_clean", "district", "area", "latitude", "longitude"})'),
        ("Renamed", 'Table.RenameColumns({prev}, {{"location_key", "Location Key"}, {"country", "Country"}, {"region_clean", "Region"}, {"district", "District"}, {"area", "Area"}, {"latitude", "Latitude"}, {"longitude", "Longitude"}})'),
    ], pre=m_aliases() + ",\n" + m_coords())
    locations = Table("Locations", m=loc_m, description="Where the job is (gold.dim_location).", columns=[
        Column("Location Key", "int64", hidden=True),
        Column("Country", "string", category="Country"),
        Column("Region", "string", category="StateOrProvince", description="Governorate for Egypt (Cairo, Giza ...; cities and spelling variants are folded into their governorate), state / city region elsewhere."),
        Column("District", "string"),
        Column("Area", "string", description="Egypt grouped into Greater Cairo, Alexandria & North Coast, Nile Delta, Canal / Sinai / Red Sea, Upper Egypt."),
        Column("Latitude", "double", hidden=True, fmt="0.00", description="Approximate governorate centre (schematic map only)."),
        Column("Longitude", "double", hidden=True, fmt="0.00", description="Approximate governorate centre (schematic map only)."),
    ])

    # ---------------------------------------------------------------- Skills  (gold.dim_skill)
    skills_m = m_query("dim_skill", [
        ("Selected", 'Table.SelectColumns({prev}, {"skill_key", "skill"}, MissingField.UseNull)'),
        ("Typed", 'Table.TransformColumnTypes({prev}, {{"skill_key", Int64.Type}, {"skill", type text}})'),
        ("WithCategory", 'Table.AddColumn({prev}, "skill_category", each Categorize([skill]), type text)'),
        ("Renamed", 'Table.RenameColumns({prev}, {{"skill_key", "Skill Key"}, {"skill", "Skill"}, {"skill_category", "Skill Category"}})'),
    ], pre=SKILL_CATEGORY_FN)
    skills = Table("Skills", m=skills_m, description="Skills mentioned in job postings (gold.dim_skill).", columns=[
        Column("Skill Key", "int64", hidden=True),
        Column("Skill", "string"),
        Column("Skill Category", "string", description="Keyword-based grouping done in Power Query (Programming, Data & AI, Cloud, Soft Skills ...)."),
    ])

    # ---------------------------------------------------------------- Job Skills  (gold.fact_job_skills)
    js_m = m_query("fact_job_skills", [
        ("Selected", 'Table.SelectColumns({prev}, {"job_id", "skill_key"})'),
        ("Typed", 'Table.TransformColumnTypes({prev}, {{"job_id", type text}, {"skill_key", Int64.Type}})'),
        ("Renamed", 'Table.RenameColumns({prev}, {{"job_id", "Job ID"}, {"skill_key", "Skill Key"}})'),
    ])
    job_skills = Table("Job Skills", m=js_m, hidden=True, description="Bridge between jobs and skills (gold.fact_job_skills).", columns=[
        Column("Job ID", "string", hidden=True),
        Column("Skill Key", "int64", hidden=True),
    ])

    # ---------------------------------------------------------------- Calendar (continuous, built from the gold.dim_date range)
    cal_steps = [
        ("DaysOnly", 'Table.SelectColumns({prev}, {"full_date"}, MissingField.UseNull)'),
        ("DaysTyped", 'Table.TransformColumnTypes({prev}, {{"full_date", type date}})'),
    ]
    cal_pre = ('    MinDate = List.Min(DaysTyped[full_date]),\n'
               '    MaxDate = List.Max(DaysTyped[full_date]),\n'
               '    StartDate = if MinDate = null then Date.AddDays(Date.From(DateTime.LocalNow()), -29) else MinDate,\n'
               '    EndDate = if MaxDate = null then Date.From(DateTime.LocalNow()) else MaxDate,\n'
               '    DateList = List.Dates(StartDate, Duration.Days(EndDate - StartDate) + 1, #duration(1, 0, 0, 0)),\n'
               '    AsTable = Table.FromList(DateList, Splitter.SplitByNothing(), {"Date"}, null, ExtraValues.Error)')
    cal_body = [
        ("DateTyped", 'Table.TransformColumnTypes(AsTable, {{"Date", type date}})'),
        ("WithKey", 'Table.AddColumn({prev}, "Date Key", each Date.Year([Date]) * 10000 + Date.Month([Date]) * 100 + Date.Day([Date]), Int64.Type)'),
        ("WithYear", 'Table.AddColumn({prev}, "Year", each Date.Year([Date]), Int64.Type)'),
        ("WithMonthNo", 'Table.AddColumn({prev}, "Month Number", each Date.Month([Date]), Int64.Type)'),
        ("WithMonth", 'Table.AddColumn({prev}, "Month", each Date.ToText([Date], [Format = "MMM", Culture = "en-US"]), type text)'),
        ("WithMonthStart", 'Table.AddColumn({prev}, "Month Start", each Date.StartOfMonth([Date]), type date)'),
        ("WithYearMonth", 'Table.AddColumn({prev}, "Year-Month", each Date.ToText([Date], [Format = "yyyy-MM", Culture = "en-US"]), type text)'),
        ("WithMonthLabel", 'Table.AddColumn({prev}, "Month Label", each Date.ToText([Date], [Format = "MMM yy", Culture = "en-US"]), type text)'),
        ("WithQuarter", 'Table.AddColumn({prev}, "Quarter", each "Q" & Text.From(Date.QuarterOfYear([Date])), type text)'),
        ("WithWeekStart", 'Table.AddColumn({prev}, "Week Start", each Date.StartOfWeek([Date], Day.Monday), type date)'),
        ("WithWeekday", 'Table.AddColumn({prev}, "Weekday", each Date.ToText([Date], [Format = "ddd", Culture = "en-US"]), type text)'),
        ("WithWeekdayNo", 'Table.AddColumn({prev}, "Weekday Number", each Date.DayOfWeek([Date], Day.Monday) + 1, Int64.Type)'),
        ("WithDaysAgo", 'Table.AddColumn({prev}, "Days Ago", each Duration.Days(MaxDate - [Date]), Int64.Type)'),
    ]
    body0, last0 = m_steps("Raw", cal_steps)
    body1, last1 = m_steps("DateTyped", cal_body[1:])
    cal_m = ("let\n" + m_source("dim_date") + ",\n" + body0 + ",\n" + cal_pre + ",\n"
             + f"    {cal_body[0][0]} = {cal_body[0][1]},\n" + body1 + f"\nin\n    {last1}")
    calendar = Table("Calendar", m=cal_m, category="Time", description="Continuous date table from the first to the last posting date.", columns=[
        Column("Date", "dateTime", key=True, fmt="dd mmm yyyy", date_only=True),
        Column("Date Key", "int64", hidden=True),
        Column("Year", "int64", fmt="0"),
        Column("Month Number", "int64", hidden=True),
        Column("Month", "string", sort_by="Month Number"),
        Column("Month Start", "dateTime", fmt="mmm yyyy", date_only=True),
        Column("Year-Month", "string"),
        Column("Month Label", "string", sort_by="Month Start", description="Short month label such as Nov 26 (sorted chronologically)."),
        Column("Quarter", "string"),
        Column("Week Start", "dateTime", fmt="dd mmm yyyy", date_only=True),
        Column("Weekday", "string", sort_by="Weekday Number"),
        Column("Weekday Number", "int64", hidden=True),
        Column("Days Ago", "int64", fmt="0", description="Days between this date and the latest posting date (0 = latest day)."),
    ])

    # ---------------------------------------------------------------- Refresh Info (one row, stamped by Power Query at every refresh)
    ri_m = ('let\n'
            '    Source = #table(type table [#"Refreshed At" = datetime], {{DateTime.LocalNow()}})\n'
            'in\n'
            '    Source')
    refresh = Table("Refresh Info", m=ri_m, hidden=True, description="One row stamped with the time of the last Power BI refresh.", columns=[
        Column("Refreshed At", "dateTime", fmt="dd mmm yyyy hh:nn"),
    ])

    # ---------------------------------------------------------------- Pipeline Runs  (gold.pipeline_run_stage, written by update_all.py)
    perf_cols = [("run_id", "Run ID", "type text"), ("run_started", "Run Started", "type datetime"), ("stage_order", "Stage Order", "Int64.Type"),
                 ("stage", "Stage", "type text"), ("kind", "Kind", "type text"), ("status", "Status", "type text"), ("seconds", "Seconds", "type number"),
                 ("cpu_avg_pct", "CPU Avg %", "type number"), ("cpu_peak_pct", "CPU Peak %", "type number"), ("peak_ram_mb", "Peak RAM MB", "type number"),
                 ("peak_threads", "Peak Threads", "Int64.Type"), ("rows_out", "Rows Out", "Int64.Type"), ("logical_cores", "Logical Cores", "Int64.Type"),
                 ("ram_total_mb", "RAM Total MB", "Int64.Type"), ("os_name", "OS", "type text"), ("python_ver", "Python", "type text")]
    empty = ", ".join(f"{c} = {'text' if t == 'type text' else 'datetime' if t == 'type datetime' else 'number'}" for c, _, t in perf_cols)
    perf_m = ('let\n'
              '    Source = Sql.Database(ServerName, DatabaseName, [CreateNavigationProperties = false]),\n'
              '    Raw = try Source{[Schema = "gold", Item = "pipeline_run_stage"]}[Data] otherwise #table(type table [' + empty + '], {}),\n'
              '    Selected = Table.SelectColumns(Raw, {' + ", ".join('"' + c + '"' for c, _, _ in perf_cols) + '}, MissingField.UseNull),\n'
              '    Typed = Table.TransformColumnTypes(Selected, ' + tx([(c, t) for c, _, t in perf_cols]) + '),\n'
              '    Renamed = Table.RenameColumns(Typed, ' + renames([(c, n) for c, n, _ in perf_cols]) + ')\n'
              'in\n'
              '    Renamed')
    runs = Table("Pipeline Runs", m=perf_m, description="One row per stage of every update.cmd run (gold.pipeline_run_stage): time, CPU, memory, threads.", columns=[
        Column("Run ID", "string", hidden=True),
        Column("Run Started", "dateTime", fmt="dd mmm yyyy hh:nn"),
        Column("Stage Order", "int64", hidden=True),
        Column("Stage", "string", sort_by="Stage Order"),
        Column("Kind", "string", description="scrape / load / transform"),
        Column("Status", "string"),
        Column("Seconds", "double", fmt="#,0.0"),
        Column("CPU Avg %", "double", fmt="0.0"),
        Column("CPU Peak %", "double", fmt="0.0"),
        Column("Peak RAM MB", "double", fmt="#,0"),
        Column("Peak Threads", "int64", fmt="0"),
        Column("Rows Out", "int64", fmt="#,0"),
        Column("Logical Cores", "int64", fmt="0"),
        Column("RAM Total MB", "int64", fmt="#,0"),
        Column("OS", "string"),
        Column("Python", "string"),
    ])

    measures = Table("_Measures", dax="{0}", description="All report measures live here.",
                     columns=[Column("Value", "int64", hidden=True, summarize="sum", fmt="0", inferred=True)],
                     measures=build_measures())
    return [jobs, employers, locations, skills, job_skills, calendar, refresh, runs, measures]


def build_relationships() -> list[Relationship]:
    return [
        Relationship("Jobs", "Employer Key", "Employers", "Employer Key"),
        Relationship("Jobs", "Location Key", "Locations", "Location Key"),
        Relationship("Jobs", "Date Key", "Calendar", "Date Key"),
        Relationship("Job Skills", "Job ID", "Jobs", "Job ID", both=True),
        Relationship("Job Skills", "Skill Key", "Skills", "Skill Key"),
    ]


# --------------------------------------------------------------------------------------------- measures (DAX)
TOP_SKILLS, TOP_EMPLOYERS, TOP_REGIONS = 15, 15, 12


def build_measures() -> list[Measure]:
    M = Measure
    INT, PCT, DEC, DATE = "#,0", "0.0%", "0.0", "dd mmm yyyy"
    vol, tim, ski, hea, ins, geo = "1 Volume", "2 Time", "3 Skills", "4 Health", "5 Insights", "6 Rankings and map"
    prf = "7 Performance"
    EXACT = 'Jobs[Date Precision] = "Exact date"'

    def window(days: int) -> str:
        return ("VAR anchor = [Latest Posted Date]\nRETURN\n"
                f"    CALCULATE([Total Jobs], REMOVEFILTERS(Calendar), {EXACT}, Calendar[Date] > anchor - {days}, Calendar[Date] <= anchor)")

    return [
        # ---- volume
        M("Total Jobs", "COUNTROWS(Jobs)", INT, vol, "Number of job postings in the current selection."),
        M("Tech Jobs", "CALCULATE([Total Jobs], Jobs[Is Tech] = TRUE())", INT, vol, "Data / software / IT postings (Is Tech = true)."),
        M("Other Jobs", "[Total Jobs] - [Tech Jobs]", INT, vol),
        M("Tech Share", "DIVIDE(COALESCE([Tech Jobs], 0), [Total Jobs])", PCT, vol, "Tech & Data postings as a share of all postings."),
        M("Named Employer Jobs", 'CALCULATE([Total Jobs], Employers[Employer Type] = "Named employer")', INT, vol, "Postings by employers that disclose their name (no Confidential / N/A)."),
        M("Hiring Employers", 'CALCULATE(DISTINCTCOUNT(Jobs[Employer Key]), Employers[Employer Type] = "Named employer")', INT, vol, "Distinct named employers with at least one posting."),
        M("Tech Employers", "CALCULATE([Hiring Employers], Jobs[Is Tech] = TRUE())", INT, vol),
        M("Avg Jobs per Employer", "DIVIDE([Named Employer Jobs], [Hiring Employers])", DEC, vol),
        M("Governorates Covered",
          'COUNTROWS(\n    FILTER(\n        CALCULATETABLE(VALUES(Locations[Region]), Locations[Country] = "Egypt"),\n'
          '        NOT(Locations[Region] IN {"Unknown", "Remote"}) && [Total Jobs] > 0\n    )\n)', INT, vol,
          "Egyptian governorates with at least one posting (Unknown and Remote excluded)."),
        M("Fields Covered", "DISTINCTCOUNT(Jobs[Field])", INT, vol),
        M("Sources Active", "DISTINCTCOUNT(Jobs[Source])", INT, vol),
        M("Share of Jobs", "DIVIDE([Total Jobs], CALCULATE([Total Jobs], ALLSELECTED()))", PCT, vol, "Share of the jobs in the current selection."),
        M("Egypt Jobs", 'CALCULATE([Total Jobs], Locations[Country] = "Egypt")', INT, vol),
        M("Remote Jobs", 'CALCULATE([Total Jobs], Locations[Region] = "Remote")', INT, vol),
        M("Tech Share of Market", "DIVIDE([Tech Jobs], CALCULATE([Total Jobs], REMOVEFILTERS(Jobs[Segment])))", PCT, vol, "Tech & Data postings as a share of ALL postings (ignores a Segment filter, so it also works on the Tech page)."),
        # ---- time
        M("Latest Posted Date", "CALCULATE(MAX(Jobs[Posted Date]), REMOVEFILTERS())", DATE, tim, "Newest posting date in the warehouse (ignores slicers)."),
        M("Newest Scrape Date", "CALCULATE(MAX(Jobs[Last Seen At]), REMOVEFILTERS())", DATE, tim, "Day of the newest scrape that is loaded in the warehouse."),
        M("Last Refresh", "MAX('Refresh Info'[Refreshed At])", "dd mmm yyyy hh:nn", tim, "Time of the last Power BI refresh (stamped by Power Query)."),
        M("Last Refresh Label", 'IF(ISBLANK([Last Refresh]), "Not refreshed yet", "Report refreshed " & FORMAT([Last Refresh], "dd mmm yyyy, HH:mm"))', None, tim),
        M("Data Through Label", 'IF(ISBLANK([Latest Posted Date]), "No postings loaded yet", "Postings up to " & FORMAT([Latest Posted Date], "dd mmm yyyy"))', None, tim),
        M("Jobs Last 7 Days", window(7), INT, tim, "Postings with an exact date in the 7 days up to the latest posting date (ignores the date slicer)."),
        M("Jobs Last 30 Days", window(30), INT, tim, "Postings with an exact date in the 30 days up to the latest posting date (ignores the date slicer)."),
        M("Tech Jobs Last 30 Days", "CALCULATE([Jobs Last 30 Days], Jobs[Is Tech] = TRUE())", INT, tim),
        M("Avg Daily Postings (30D)", "DIVIDE([Jobs Last 30 Days], 30)", DEC, tim),
        M("Jobs Latest Day", f"VAR anchor = [Latest Posted Date]\nRETURN\n    CALCULATE([Total Jobs], REMOVEFILTERS(Calendar), {EXACT}, Calendar[Date] = anchor)", INT, tim),
        M("Exact Date Jobs", f"CALCULATE([Total Jobs], {EXACT})", INT, tim, "Postings that carry an exact posting date (month-only dates are excluded). Use it on week / weekday axes."),
        M("Monthly Jobs", "VAR anchor = [Latest Posted Date]\nVAR firstMonth = EDATE(DATE(YEAR(anchor), MONTH(anchor), 1), -11)\nRETURN\n    IF(MIN(Calendar[Month Start]) >= firstMonth, [Total Jobs])", INT, tim, "Postings per month for the last 12 months (use on a month axis; older months stay blank so the axis is not squashed by stale postings)."),
        M("Weekly Jobs", "VAR anchor = [Latest Posted Date]\nVAR thisWeek = anchor - WEEKDAY(anchor, 2) + 1\nVAR firstWeek = thisWeek - 7 * 12\nRETURN\n    IF(MIN(Calendar[Week Start]) >= firstWeek, [Exact Date Jobs])", INT, tim, "Exact-date postings per week for the last 13 weeks (use on a week axis)."),
        M("Daily Jobs", f"IF(\n    MAX(Calendar[Days Ago]) <= 59,\n    CALCULATE([Total Jobs], {EXACT})\n)", INT, tim,
          "Exact-date postings per day for the last 60 days (use on a daily axis)."),
        M("Daily Jobs 7D Avg",
          f"VAR lastDay = MAX(Calendar[Date])\nVAR inWindow = MAX(Calendar[Days Ago]) <= 59\nRETURN\n    IF(\n        inWindow,\n"
          f"        DIVIDE(CALCULATE([Total Jobs], {EXACT}, DATESINPERIOD(Calendar[Date], lastDay, -7, DAY)), 7)\n    )", DEC, tim,
          "7-day moving average of the daily postings."),
        M("Active Listings", "VAR newest = [Newest Scrape Date]\nRETURN\n    CALCULATE([Total Jobs], Jobs[Last Seen At] >= newest - 7)", INT, tim, "Postings still seen by a scrape in the 7 days before the newest scrape."),
        M("Last Seen", "MAX(Jobs[Last Seen At])", DATE, tim),
        # ---- skills
        M("Skills Tracked", "DISTINCTCOUNT('Job Skills'[Skill Key])", INT, ski),
        M("Skill Mentions", "COUNTROWS('Job Skills')", INT, ski, "Number of (job, skill) pairs. For one skill this is the number of jobs that ask for it."),
        M("Tech Skill Mentions", "CALCULATE([Skill Mentions], Jobs[Is Tech] = TRUE())", INT, ski),
        M("Jobs With Skills", "CALCULATE([Total Jobs], Jobs[Skills Count] > 0)", INT, ski, "Postings that list at least one skill (Wuzzuf, Jooble and Bayt provide skills)."),
        M("Skills Coverage", "DIVIDE([Jobs With Skills], [Total Jobs])", PCT, ski, "Share of postings with a skills list."),
        M("Avg Skills per Job", "DIVIDE([Skill Mentions], [Jobs With Skills])", DEC, ski, "Average number of skills on postings that list skills."),
        M("Skill Demand %", "DIVIDE([Skill Mentions], CALCULATE([Jobs With Skills], REMOVEFILTERS(Skills)))", PCT, ski, "Per skill: share of skill-listing jobs that ask for it."),
        # ---- rankings (measure based Top N: blank outside the top, so charts drop those rows)
        M("Skill Rank", "IF([Skill Mentions] > 0, RANKX(ALLSELECTED(Skills[Skill]), [Skill Mentions], , DESC, Skip))", "0", geo, hidden=True),
        M(f"Top {TOP_SKILLS} Skills", f"IF([Skill Rank] <= {TOP_SKILLS}, [Skill Mentions])", INT, geo, f"Skill mentions for the {TOP_SKILLS} most requested skills in the current selection."),
        M("Employer Rank", "IF([Named Employer Jobs] > 0, RANKX(ALLSELECTED(Employers[Employer]), [Named Employer Jobs], , DESC, Skip))", "0", geo, hidden=True),
        M(f"Top {TOP_EMPLOYERS} Employers", f"IF([Employer Rank] <= {TOP_EMPLOYERS}, [Named Employer Jobs])", INT, geo, f"Postings of the {TOP_EMPLOYERS} most active named employers."),
        M("Region Rank", 'IF(\n    [Total Jobs] > 0,\n    RANKX(FILTER(ALLSELECTED(Locations[Region]), NOT(Locations[Region] IN {"Unknown", "Remote"})), [Total Jobs], , DESC, Skip)\n)', "0", geo, hidden=True),
        M(f"Top {TOP_REGIONS} Regions", f'VAR r = SELECTEDVALUE(Locations[Region], "")\nRETURN\n    IF(NOT(r IN {{"Unknown", "Remote"}}) && [Region Rank] <= {TOP_REGIONS}, [Total Jobs])', INT, geo, f"Postings of the {TOP_REGIONS} busiest regions (Unknown and Remote excluded)."),
        M("Map Latitude", "AVERAGE(Locations[Latitude])", "0.00", geo, hidden=True),
        M("Map Longitude", "AVERAGE(Locations[Longitude])", "0.00", geo, hidden=True),
        M("Bubble Size", "IF([Total Jobs] > 0, SQRT([Total Jobs]))", "0.0", geo, "Square root of the postings, so small governorates stay visible next to Cairo on the bubble map.", hidden=True),
        M(f"Top {TOP_EMPLOYERS} Employers Share", f"VAR topEmployers = TOPN({TOP_EMPLOYERS}, ALLSELECTED(Employers[Employer]), [Named Employer Jobs], DESC)\nRETURN\n    DIVIDE(SUMX(topEmployers, [Named Employer Jobs]), [Named Employer Jobs])", PCT, geo, f"Share of named-employer postings that belong to the {TOP_EMPLOYERS} most active employers."),
        # ---- seniority
        M("Jobs With Seniority", 'CALCULATE([Total Jobs], Jobs[Seniority] <> "Unspecified")', INT, vol, "Postings that state a seniority level."),
        M("% Seniority Stated", "DIVIDE([Jobs With Seniority], [Total Jobs])", PCT, hea),
        # ---- health
        M("% With Posted Date", "DIVIDE(CALCULATE([Total Jobs], NOT(ISBLANK(Jobs[Posted Date]))), [Total Jobs])", PCT, hea),
        M("% Exact Posted Date", 'DIVIDE(CALCULATE([Total Jobs], Jobs[Date Precision] = "Exact date"), [Total Jobs])', PCT, hea),
        M("% Named Employer", "DIVIDE([Named Employer Jobs], [Total Jobs])", PCT, hea),
        M("% Known Region", 'DIVIDE(CALCULATE([Total Jobs], Locations[Region] <> "Unknown"), [Total Jobs])', PCT, hea),
        # ---- insights (text that follows the selection)
        M("Top Field", "MAXX(TOPN(1, ALLSELECTED(Jobs[Field]), [Total Jobs], DESC, Jobs[Field], ASC), Jobs[Field])", None, ins),
        M("Top Region", 'MAXX(TOPN(1, FILTER(ALLSELECTED(Locations[Region]), NOT(Locations[Region] IN {"Unknown", "Remote"})), [Total Jobs], DESC, Locations[Region], ASC), Locations[Region])', None, ins),
        M("Top Employer", "IF([Hiring Employers] = 0, BLANK(), MAXX(TOPN(1, ALLSELECTED(Employers[Employer]), [Named Employer Jobs], DESC, Employers[Employer], ASC), Employers[Employer]))", None, ins),
        M("Top Skill", "IF([Skill Mentions] = 0, BLANK(), MAXX(TOPN(1, ALLSELECTED(Skills[Skill]), [Skill Mentions], DESC, Skills[Skill], ASC), Skills[Skill]))", None, ins),
        M("Insight Tech", 'IF([Total Jobs] = 0, "No jobs in the current selection", "Tech & Data roles are " & FORMAT([Tech Share], "0.0%") & " of listings (" & FORMAT(COALESCE([Tech Jobs], 0), "#,0") & " of " & FORMAT([Total Jobs], "#,0") & ")")', None, ins),
        M("Insight Tech Market", 'IF([Total Jobs] = 0, "No jobs in the current selection", "Tech & Data roles are " & FORMAT([Tech Share of Market], "0.0%") & " of all listings (" & FORMAT(COALESCE([Tech Jobs], 0), "#,0") & " of " & FORMAT(CALCULATE([Total Jobs], REMOVEFILTERS(Jobs[Segment])), "#,0") & ")")', None, ins),
        M("Insight Field", 'VAR f = [Top Field]\nVAR n = CALCULATE([Total Jobs], Jobs[Field] = f)\nRETURN\n    IF(ISBLANK(f), "No jobs in the current selection", f & " leads with " & FORMAT(n, "#,0") & " openings (" & FORMAT(DIVIDE(n, [Total Jobs]), "0.0%") & ")")', None, ins),
        M("Insight Region", 'VAR r = [Top Region]\nVAR n = CALCULATE([Total Jobs], Locations[Region] = r)\nRETURN\n    IF(ISBLANK(r), "No located jobs in the current selection", r & " is the hottest market with " & FORMAT(n, "#,0") & " openings (" & FORMAT(DIVIDE(n, [Total Jobs]), "0.0%") & ")")', None, ins),
        M("Insight Employer", 'VAR e = [Top Employer]\nVAR n = CALCULATE([Named Employer Jobs], Employers[Employer] = e)\nRETURN\n    IF(ISBLANK(e), "No named employers in the current selection", e & " is hiring the most with " & FORMAT(n, "#,0") & " open roles")', None, ins),
        M("Insight Skill", 'VAR k = [Top Skill]\nVAR n = CALCULATE([Skill Mentions], Skills[Skill] = k)\nRETURN\n    IF(ISBLANK(k), "No skills listed in the current selection", k & " is the most requested skill (" & FORMAT(n, "#,0") & " jobs)")', None, ins),
        M("Insight Recent", 'IF(ISBLANK([Latest Posted Date]), "No dated postings yet", FORMAT(COALESCE([Jobs Last 7 Days], 0), "#,0") & " postings in the last 7 days, " & FORMAT(COALESCE([Jobs Last 30 Days], 0), "#,0") & " in the last 30 days")', None, ins),

        # ---- performance (Pipeline Runs)
        M("Latest Run Started", "CALCULATE(MAX('Pipeline Runs'[Run Started]), REMOVEFILTERS('Pipeline Runs'))", "dd mmm yyyy hh:nn", prf, "Start time of the newest logged update."),
        M("Runs Logged", "DISTINCTCOUNT('Pipeline Runs'[Run ID])", INT, prf, "Number of updates in the performance log."),
        M("Last Run Seconds", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(SUM('Pipeline Runs'[Seconds]), 'Pipeline Runs'[Run Started] = t)", "#,0", prf, "Total seconds of the newest update."),
        M("Last Run Minutes", "DIVIDE([Last Run Seconds], 60)", "0.0", prf),
        M("Last Run Avg CPU", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(AVERAGE('Pipeline Runs'[CPU Avg %]), 'Pipeline Runs'[Run Started] = t)", "0.0", prf, "Average CPU use (all cores = 100) while the stages of the newest update ran."),
        M("Last Run Peak RAM", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Peak RAM MB]), 'Pipeline Runs'[Run Started] = t)", "#,0", prf, "Highest memory (MB) used by any stage of the newest update."),
        M("Last Run Peak Threads", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Peak Threads]), 'Pipeline Runs'[Run Started] = t)", "0", prf, "Highest number of threads of any stage (the process and its children)."),
        M("Machine Cores", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Logical Cores]), 'Pipeline Runs'[Run Started] = t)", "0", prf, "Logical CPU cores of the machine that ran the update."),
        M("Machine RAM GB", "VAR t = [Latest Run Started]\nRETURN\n    DIVIDE(CALCULATE(MAX('Pipeline Runs'[RAM Total MB]), 'Pipeline Runs'[Run Started] = t), 1024)", "0.0", prf),
        M("Jobs Loaded Last Run", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Rows Out]), 'Pipeline Runs'[Run Started] = t)", INT, prf, "Rows in the warehouse after the newest update."),
        M("Avg Run Minutes", "DIVIDE(AVERAGEX(VALUES('Pipeline Runs'[Run ID]), CALCULATE(SUM('Pipeline Runs'[Seconds]))), 60)", "0.0", prf, "Average duration of a logged update."),
        M("Stage Seconds Last Run", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(SUM('Pipeline Runs'[Seconds]), 'Pipeline Runs'[Run Started] = t)", "#,0.0", prf),
        M("Stage CPU Last Run", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(AVERAGE('Pipeline Runs'[CPU Avg %]), 'Pipeline Runs'[Run Started] = t)", "0.0", prf),
        M("Stage RAM Last Run", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Peak RAM MB]), 'Pipeline Runs'[Run Started] = t)", "#,0", prf),
        M("Stage Threads Last Run", "VAR t = [Latest Run Started]\nRETURN\n    CALCULATE(MAX('Pipeline Runs'[Peak Threads]), 'Pipeline Runs'[Run Started] = t)", "0", prf),
        M("Run Seconds", "SUM('Pipeline Runs'[Seconds])", "#,0", prf, "Seconds of every stage in the current selection (one point per run on the trend chart)."),
        M("Failed Stages", "CALCULATE(COUNTROWS('Pipeline Runs'), 'Pipeline Runs'[Status] <> \"ok\")", INT, prf, "Stages that failed or were stopped."),
        M("Insight Performance", 'IF([Runs Logged] = 0, "No runs logged yet. Run update.cmd once and press Refresh.", "Last update took " & FORMAT([Last Run Minutes], "0.0") & " min on " & FORMAT([Machine Cores], "0") & " cores, peak memory " & FORMAT([Last Run Peak RAM], "#,0") & " MB, up to " & FORMAT([Last Run Peak Threads], "0") & " threads")', None, prf),
        M("Selection Label", '"Showing " & FORMAT(COALESCE([Total Jobs], 0), "#,0") & " of " & FORMAT(CALCULATE(COUNTROWS(Jobs), REMOVEFILTERS()), "#,0") & " postings"', None, ins),
    ]


# --------------------------------------------------------------------------------------------- TMDL writer
def _prop(lines: list[str], indent: int, key: str, value: str | None = None) -> None:
    lines.append("\t" * indent + (f"{key}: {value}" if value is not None else key))


def _expr_block(lines: list[str], indent: int, head: str, expr: str) -> None:
    """`head = expr` : one line when the expression is a single line, else an indented block (indent+2 tabs)."""
    parts = expr.split("\n")
    if len(parts) == 1:
        lines.append("\t" * indent + f"{head} = {expr}")
    else:
        lines.append("\t" * indent + f"{head} =")
        for p in parts:
            lines.append(("\t" * (indent + 2) + p) if p.strip() else "")


def _desc(lines: list[str], indent: int, text: str | None) -> None:
    for ln in (text or "").splitlines():
        lines.append("\t" * indent + "/// " + ln)


def table_tmdl(t: Table) -> str:
    L: list[str] = []
    _desc(L, 0, t.description)
    L.append(f"table {q(t.name)}")
    if t.hidden:
        _prop(L, 1, "isHidden")
    if t.category:
        _prop(L, 1, "dataCategory", t.category)
    _prop(L, 1, "lineageTag", guid(t.name))
    for c in t.columns:
        L.append("")
        _desc(L, 1, c.description)
        L.append(f"\tcolumn {q(c.name)}")
        if not c.inferred:
            _prop(L, 2, "dataType", c.dtype)
        if c.hidden:
            _prop(L, 2, "isHidden")
        if c.key:
            _prop(L, 2, "isKey")
        if c.fmt:
            _prop(L, 2, "formatString", c.fmt)
        _prop(L, 2, "lineageTag", guid(t.name, c.name))
        if c.category:
            _prop(L, 2, "dataCategory", c.category)
        _prop(L, 2, "summarizeBy", c.summarize)
        if c.inferred:
            _prop(L, 2, "isNameInferred")
        _prop(L, 2, "sourceColumn", f"[{c.name}]" if t.dax else c.name)
        if c.sort_by:
            _prop(L, 2, "sortByColumn", q(c.sort_by))
        L.append("")
        L.append("\t\tannotation SummarizationSetBy = Automatic")
        if c.date_only:
            L.append("")
            L.append("\t\tannotation UnderlyingDateTimeDataType = Date")
    for m in t.measures:
        L.append("")
        _desc(L, 1, m.description)
        _expr_block(L, 1, f"measure {q(m.name)}", m.expr)
        if m.fmt:
            _prop(L, 2, "formatString", m.fmt)
        if m.folder:
            _prop(L, 2, "displayFolder", m.folder)
        if m.hidden:
            _prop(L, 2, "isHidden")
        _prop(L, 2, "lineageTag", guid(t.name, "measure", m.name))
    L.append("")
    if t.dax:
        L.append(f"\tpartition {q(t.name)} = calculated")
        _prop(L, 2, "mode", "import")
        _expr_block(L, 2, "source", t.dax)
    else:
        L.append(f"\tpartition {q(t.name)} = m")
        _prop(L, 2, "mode", "import")
        _expr_block(L, 2, "source", t.m)
    L.append("")
    L.append("\tannotation PBI_ResultType = Table")
    return "\n".join(L) + "\n"


def relationships_tmdl(rels: list[Relationship]) -> str:
    L: list[str] = []
    for r in rels:
        L.append(f"relationship {guid('rel', r.from_table, r.from_col, r.to_table, r.to_col)}")
        if r.both:
            _prop(L, 1, "crossFilteringBehavior", "bothDirections")
        _prop(L, 1, "fromColumn", f"{q(r.from_table)}.{q(r.from_col)}")
        _prop(L, 1, "toColumn", f"{q(r.to_table)}.{q(r.to_col)}")
        L.append("")
    return "\n".join(L)


def expressions_tmdl(server: str = "localhost", database: str = "JobMarketDW") -> str:
    out = []
    for name, value in (("ServerName", server), ("DatabaseName", database)):
        out.append(f'expression {name} = "{value}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
                   f"\tlineageTag: {guid('param', name)}\n\n"
                   f"\tannotation PBI_ResultType = Text\n")
    return "\n".join(out)


def model_tmdl(tables: list[Table]) -> str:
    refs = "\n".join(f"ref table {q(t.name)}" for t in tables)
    order = ["ServerName", "DatabaseName"] + [t.name for t in tables if t.m]
    query_order = "[" + ",".join('"' + n + '"' for n in order) + "]"
    return ("model Model\n"
            "\tculture: en-US\n"
            "\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
            "\tdiscourageImplicitMeasures\n"
            "\tsourceQueryCulture: en-US\n"
            "\tdataAccessOptions\n"
            "\t\tlegacyRedirects\n"
            "\t\treturnErrorValuesAsNull\n\n"
            "annotation __PBI_TimeIntelligenceEnabled = 0\n\n"
            f"annotation PBI_QueryOrder = {query_order}\n\n"
            f"{refs}\n\n"
            "ref cultureInfo en-US\n")


CULTURE_TMDL = ('cultureInfo en-US\n\n'
                '\tlinguisticMetadata =\n'
                '\t\t\t{\n'
                '\t\t\t  "Version": "1.0.0",\n'
                '\t\t\t  "Language": "en-US"\n'
                '\t\t\t}\n'
                '\t\tcontentType: json\n')


def write_semantic_model(root: Path, name: str = "JobMarket") -> list[Table]:
    sm = root / f"{name}.SemanticModel"
    d = sm / "definition"
    (d / "tables").mkdir(parents=True, exist_ok=True)
    (d / "cultures").mkdir(parents=True, exist_ok=True)
    tables = build_tables()
    for t in tables:
        (d / "tables" / f"{t.name}.tmdl").write_text(table_tmdl(t), encoding="utf-8", newline="\n")
    (d / "relationships.tmdl").write_text(relationships_tmdl(build_relationships()), encoding="utf-8", newline="\n")
    (d / "expressions.tmdl").write_text(expressions_tmdl(), encoding="utf-8", newline="\n")
    (d / "model.tmdl").write_text(model_tmdl(tables), encoding="utf-8", newline="\n")
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1567\n", encoding="utf-8", newline="\n")
    (d / "cultures" / "en-US.tmdl").write_text(CULTURE_TMDL, encoding="utf-8", newline="\n")
    (sm / "definition.pbism").write_text(
        '{\n  "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",\n'
        '  "version": "4.1",\n  "settings": {}\n}\n', encoding="utf-8", newline="\n")
    (sm / ".platform").write_text(
        '{\n  "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",\n'
        f'  "metadata": {{\n    "type": "SemanticModel",\n    "displayName": "{name}"\n  }},\n'
        f'  "config": {{\n    "version": "2.0",\n    "logicalId": "{guid("semanticmodel", name)}"\n  }}\n}}\n',
        encoding="utf-8", newline="\n")
    return tables


if __name__ == "__main__":
    import sys
    write_semantic_model(Path(sys.argv[1]))
    print("semantic model written")
