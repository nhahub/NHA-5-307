import io
import json
import os
import hashlib
import re
import pandas as pd
from minio import Minio
BRONZE_BUCKET = os.getenv("MINIO_BRONZE_BUCKET", "bronze")
SILVER_BUCKET = os.getenv("MINIO_SILVER_BUCKET", "silver")
minio_client = Minio(
    os.getenv("MINIO_ENDPOINT", "localhost:9000"),
    access_key=os.getenv("MINIO_ACCESS_KEY", "minioadmin"),
    secret_key=os.getenv("MINIO_SECRET_KEY", "minioadmin123"),
    secure=os.getenv("MINIO_SECURE", "false").lower() == "true",
)
def load_bronze_json_records(client, bucket_name):
    records = []
    objects = client.list_objects(bucket_name, recursive=True)
    for obj in objects:
        if not obj.object_name.endswith(".json"):
            continue
        response = client.get_object(bucket_name, obj.object_name)
        try:
            raw_text = response.read().decode("utf-8")
            data = json.loads(raw_text)
            if isinstance(data, list):
                records.extend(data)
            elif isinstance(data, dict):
                records.append(data)
        except json.JSONDecodeError as exc:
            print(f"Warning: invalid JSON in {obj.object_name}: {exc}")
        finally:
            response.close()
            response.release_conn()
    return records
def build_initial_silver_df(records):
    df = pd.DataFrame(records)
    if df.empty:
        return df
    if "link" in df.columns:
        df = df.drop_duplicates(subset=["link"], keep="first")
    df = df.drop_duplicates(keep="first").reset_index(drop=True)
    return df
def add_job_id(df):
    df = df.copy()
    if "link" in df.columns:
        df["job_id"] = df["link"].astype("string").str.extract(r"/(?:jobs/p|internship)/([A-Za-z0-9]+)-")[0]
    else:
        df["job_id"] = pd.NA
    return df
def clean_text_columns(df):
    df = df.copy()
    text_cols = ["title", "company", "location", "type", "posted_date"]
    for col in text_cols:

        if col in df.columns:
            df[col] = (
                df[col]
                .fillna("")
                .astype(str)
                .str.replace(r"\s+", " ", regex=True)
                .str.strip()
            )
            df[col] = df[col].replace("", pd.NA)
        if "company" in df.columns:
            df["company"] = (
            df["company"]
            .str.replace(r"\s*[-–—]+\s*$", "", regex=True)
            .str.strip()
            .replace("", pd.NA)
        )
    if "type" in df.columns:
        df["type"] = df["type"].str.title()
    if "title" in df.columns:
        titles_lower = df["title"].fillna("").str.lower()
        df["seniority"] = "Junior"
        rules = [
            (r"\b(chief|cto|ceo|cfo|vp|director|head|manager)\b", "Manager"),
            (r"\b(principal|staff|team\s*lead|teamleader|lead|supervisor)\b", "Supervisor"),
            (r"\b(senior|sr\.?)\b", "Senior"),
            (r"\b(mid(?:dle)?|med(?:ior)?|mid[-\s]?level)\b", "Mid"),
            (r"\b(junior|jr\.?|fresh|intern|internship|trainee|entry[-\s]?level)\b", "Junior"),
        ]
        for pattern, label in rules:
            mask = (df["seniority"] == "Junior") & titles_lower.str.contains(
                pattern, regex=True, na=False
            )
            df.loc[mask, "seniority"] = label
    if "title" in df.columns:
        titles_lower = df["title"].fillna("").str.lower()

        df["field"] = "Other"
        field_rules = [
            (
                r"\b(?:data\s*analyst|data\s*analysis|artificial\s*intelligence|data\s*intelligence|data\s*tester|data\s*scientist|data\s*science|machine\s*learning|\bai\b|\bml\b|\bbi\b|business\s*intelligence|power\s*bi|tableau|research\s*analyst|market\s*research|financial\s*analyst|\bgis\b)\b",
                "Data & Analytics",
            ),
            (
                r"\b(?:data\s*engineer(?:ing)?|data\s*governance|data modeler|etl|data\s*model|elt|sql|warehouse|dwh|database|dba|lakehouse|hadoop|spark|airflow|dbt|snowflake)\b",
                "Data Engineering",
            ),
            (
                r"\b(?:odoo|sap|\bfico\b|oracle|oracle\s*apex|\berp\b|implementor|functional\s*consultant|document\s*controller|tenders?|contracts?|proposal|compliance)\b",
                "ERP & Business Systems",
            ),
            (
                r"\b(?:software\s*engineer(?:ing)?|tester|testing|out\s*systems|software\s*develop(?:er|ment)|\bswe\b|solutions?\s*architect|web\s*develop(?:er|ment)|front\s*end|frontend|back\s*end|backend|full\s*stack|fullstack|mobile\s*develop(?:er|ment)|android|ios|flutter|react(?:\s*native)?|angular|vue|node(?:\s*js)?|nest(?:\s*js)?|django|laravel|asp\.?net|\.net|golang|php|html|css|application\s*support)\b",
                "Software & Web/Mobile",
            ),
            (
                r"\b(?:system\s*administrator|sysadmin|\bit\b|ict|information\s*technology|help\s*desk|technical\s*support|infrastructure|network(?:ing)?|ccna|ccnp|firewall|vpn|routing|switching|cloud|devops|azure|\baws\b|\bgcp\b|security|calibration)\b",
                "IT & Infrastructure",
            ),
            (
                r"\b(?:supply\s*chain|purchasing|material\s*planning|estimation|\bmrp\b|demand\s*planner|supply\s*&\s*demand|vendor\s*registration|procurement|purchasing|logistics|inventory|operations?|planning\s*(?:manager|supervisor|engineer)?|after\s*sales|service\s*advisor|r&d|research\s*and\s*development)\b",
                "Supply Chain & Operations",
            ),
            (
                r"\b(?:accountant|accounting|finance|costing|budgeting|financial|audit(?:or)?|payroll|treasury|bookkeeper)\b",
                "Finance & Accounting",
            ),
            (
                r"\b(?:human\s*resources|\bhr\b|talent\s*management|legal|talent\s*acquisition|recruit(?:er|ment)|admin(?:istration)?|office\s*manager)\b",
                "HR & Administration",
            ),
            (
                r"\b(?:marketing|\bseo\b|product\s*marketing|telesales|logistic|ecommerce|billing|digital\s*marketing|social\s*media|salesforce|brand|sales|business\s*development|customer\s*experience|product\s*manager)\b",
                "Sales, Marketing & Product",
            ),
            (
                r"\b(?:project\s*manager|technical\s*manager|account\s*manager|consultant|technical\s*lead|project\s*control|\btpm\b|\bpmo\b)\b",
                "Project Management",
            ),
            (
                r"\b(?:land\s*surveyor|health|scada|surveying|\bsurveyor\b|mep\s*bim|cad|safety|automation|hse|water\s*treatment|utilities|engineer(?:ing)?|mechanical|electrical|civil|industrial|quality|production|maintenance|process)\b",
                "Engineering",
            ),
        ]
        for pattern, label in field_rules:
            mask = (df["field"] == "Other") & titles_lower.str.contains(
                pattern, regex=True, na=False
            )
            df.loc[mask, "field"] = label
    return df
NOISE_SKILLS = {
    "alexandria",
    "and framing",
    "and software",
    "and switching",
    "all",
    "agent",
    "ai au",
    "awarenece",
    "bloc",
    "buyer app id",
    "ca",
    "call",
    "cd",
    "chat", 
    "company",
    "consistent", 
    "cafe", 
    "charging", 
    "copying", 
    "customer", 
    "courts of appeal",
    "create portfolio",
    "decoration",
    "deploy",
    "developer",
    "development",
    "devices",
    "diagnose",
    "digital",
    "doctor",
    "doctors",
    "drawing",
    "dynamics",
    "egyptian",
    "emails",
    "engineer",
    "environment",
    "environmental",
    "experience",
    "experience in engineering",
    "flows",
    "food",
    "form 4",
    "handling",
    "hard work",
    "hotel",
    "industry",
    "international",
    "law",
    "lawyer",
    "leads",
    "machine",
    "machinery",
    "machines",
    "mail",
    "management",
    "manager",
    "managing",
    "mangos",
    "manual",
    "manufacturing",
    "market",
    "medical",
    "methodology",
    "migration",
    "mobiles",
    "music",
    "news",
    "ngo",
    "noon",
    "oil",
    "on ground",
    "operation", 
    "operations",
    "operator",
    "opportunities",
    "or project-based organizations",
    "performance",
    "personnel",
    "pharma",
    "planning",
    "plastic",
    "plastics",
    "presentation",
    "presentations",
    "printing",
    "process",
    "product",
    "production",
    "project",
    "projects",
    "property",
    "proposals",
    "process improvement",
    "public address",
    "nessues",
    "quality", "requests", "research", "restaurant", "restaurants", "retail",
    "retention", "roads", "sainty", "sales", "satellite", "science", "sciences",
    "screening", "secretarial", "security", "selling", "senior", "service",
    "settlement", "sewer", "shipping", "site", "skills", "sound", "sourcing",
    "startup", "statutory", "steel", "stock", "strategy", "strawberry",
    "subcontractors", "submittals", "substations", "supervision", "suppliers",
    "supply", "support", "surgery", "systems", "target", "tax", "technical",
    "technology", "tenders", "testing", "textile", "ticketing", "tires",
    "tourism", "tours", "trade", "training", "translation", "translators",
    "transportation", "travel", "trucking", "uae", "web", "warehouse",
    "warehousing", "water", "white collar", "workflow", "workforce", "writing",
    "بناء", "تسويق", "تطوير", "مسوق", "برامج المحل و المكروسوت",
    "بكالوريوس حقوق",
}
def is_noise_skill(low: str) -> bool:
    if not low or low in NOISE_SKILLS:
        return True
    if len(low) > 45:
        return True
    if re.search(r"\b\d+\+?\s*years?\b", low):
        return True
    if low.count(" ") > 5:
        return True
    return False


def normalize_skill_name(skill: str) -> str:
    s = re.sub(r"\s+", " ", skill).strip(" \t\n\r.-:|/•●\"'،")
    if not s:
        return ""

    low = s.lower()
    if is_noise_skill(low):
        return ""
    if re.search(r"\b(?:rest\s*api|restful\s*api|web\s*api|apis?|api\s*development|api\s*integration)\b", low):
        return "API"
    if low in {"ai", "artificial intelligence", "artificial intelligence (ai)", "ai/ml", "ai/ml technologies"}:
        return "AI"
    if low in {"ai-assisted development", "ai assisted development"}:
        return "AI-Assisted Development"
    if low in {"amazon aws", "amazon web services", "aws cloud"}:
        return "AWS"
    if low in {"aspnetcore", "asp.net core"}:
        return "ASP.NET Core"
    if low in {"applicant tracking systems", "applicant tracking systems (ats)"}:
        return "ATS"
    if low in {"after-sales", "after sales", "after-sales service"}:
        return "After-Sales Service"
    if low in {"3ds max", "3d max", "autodesk 3ds max"}:
        return "3ds Max"
    if low in {"autodesk autocad", "autocad software", "autocad design"}:
        return "AutoCAD"
    if low == "auditing":
        return "Audit"
    if low in {"accounting skills", "accounting principles"}:
        return "Accounting"
    if low in {"boq", "boqs", "bill of quantities", "bill of quantities (boq)"}:
        return "BOQ"
    if low in {"back-end development", "backend development"}:
        return "Backend Development"
    if low in {"big data", "big data technologies"}:
        return "Big Data"
    if low in {"budgeting & forecasting", "budgeting and forecasting"}:
        return "Budgeting & Forecasting"
    if low in {"business analytics", "business data analysis", "business intelligence", "business intelligence (bi)"}:
        return "Business Intelligence (BI)"
    if low in {"branding", "brand building"}:
        return "Branding"
    if low == "bussiness":
        return "Business"
    if low in {
        "crm", "crm management", "crm proficiency", "crm software", "crm system",
        "customer relationship management", "customer relationship management (crm)",
        "customer relationship management (crm) software",
    }:
        return "CRM"
    if low in {"ci/cd", "ci/cd integration", "ci/cd tools", "ci/cd pipelines"}:
        return "CI/CD"
    if low in {"cyber security", "cybersecurity"}:
        return "Cybersecurity"
    if low in {"capa", "corrective and preventive actions (capa)"}:
        return "CAPA"
    if low in {"customer care", "customercare"}:
        return "Customer Care"
    if low == "capcut":
        return "CapCut"
    typos = {
        "chmeistry": "Chemistry",
        "chmical sales": "Chemical Sales",
        "commercal": "Commercial",
        "continous improvement": "Continuous Improvement",
        "continues integration (ci)": "Continuous Integration (CI)",
        "coprate sales": "Corporate Sales",
        "corss-functional coordination": "Cross-Functional Coordination",
    }
    if low in typos:
        return typos[low]
    # Data, DB, ERP & Frameworks
    if low in {"data analysis", "data analytics"}:
        return "Data Analysis"
    if low in {"data entry", "data entry & accuracy", "data entry & record keeping"}:
        return "Data Entry"
    if low in {"data warehouse", "data warehousing"}:
        return "Data Warehouse"
    if low in {"database management","data management","Data Modeling", "database management system","Database Administration (DBA)","Database Systems"}:
        return "Database Management"
    if low in {"distributed system design", "distributed systems"}:
        return "Distributed Systems"
    if low in {"django", "django framework"}:
        return "Django"
    if low in {"document control", "document & record control", "document control & filing systems"}:
        return "Document Control"
    if low in {"e-commerce", "ecommerce"}:
        return "E-Commerce"
    if low in {
        "erp","erp consulting", "erp consultanting", "erp applications", "erp software", "erp software solutions",
        "erp solutions", "erp system", "erp systems",
    }:
        return "ERP"
    if low in {"express.js", "expressjs"}:
        return "Express.js"

    # Typos in this batch
    typos_d_e = {
        "enterprise softwar": "Enterprise Software",
        "employee refrrals": "Employee Referrals",
        "end to end recruitement": "End-to-End Recruitment",
        "electrical power": "Electrical Power",
        "equipment installation": "Equipment Installation",
    }
    if low in typos_d_e:
        return typos_d_e[low]
    # Frontend, Full Stack, Cloud, GenAI, HR, HSE, ISO, ISTQB, Java
    if low in {"front end", "front-end", "front-end development", "frontend development"}:
        return "Frontend Development"
    if low in {"full stack", "full stack development", "full-stack development", "fullstackdeveloper", "full stack engineer"}:
        return "Full Stack Development"
    if low in {"genai", "genai frameworks", "genai technologies", "generative ai", "generative ai technologies"}:
        return "Generative AI"
    if low in {"gcp", "google cloud platform"}:
        return "GCP"
    if low in {"bigquery", "google bigquery"}:
        return "BigQuery"
    if low in {"hr", "human resources", "human resources (hr)"}:
        return "Human Resources (HR)"
    if low in {"hrm", "human resource management (hrm)", "human resources management"}:
        return "Human Resource Management (HRM)"
    if low in {"hris", "hr information systems (hris)"}:
        return "HRIS"
    if low in {"hse", "health & safety", "health & safety (hse)", "health and safety"}:
        return "Health & Safety (HSE)"
    if low in {"firefighting", "fire fighting system", "fire fighting systems", "firefighting system", "firefighting systems"}:
        return "Firefighting Systems"
    if low in {"fire alarm", "fire alarm systems"}:
        return "Fire Alarm Systems"
    if low in {"help desk", "helpdesk", "it helpdesk", "it help desk support"}:
        return "IT Help Desk"
    if low in {"ifrs", "international financial reporting standards"}:
        return "IFRS"
    if low in {"istqb", "istqb certification", "international software testing qualifications board"}:
        return "ISTQB"
    if low in {"iot", "internet of things (iot)"}:
        return "IoT"
    if low in {"java", "java development", "java software development"}:
        return "Java"
    if low in {"iso 9001", "iso 9001 standards", "iso 9001:2008", "iso 9001:2015"}:
        return "ISO 9001"
    if low in {"iso 22000", "iso 22000 standards"}:
        return "ISO 22000"
    if low in {"iso 14001", "iso 27001", "iso 45001", "iso 17025"}:
        return low.upper()

    # Typos F-K
    typos_f_k = {
        "financial controling": "Financial Controlling",
        "forcasting": "Forecasting",
        "frieght frowarder": "Freight Forwarder",
        "industria maintenance products": "Industrial Maintenance Products",
        "infrastucture": "Infrastructure",
        "integrty": "Integrity",
    }
    if low in typos_f_k:
        return typos_f_k[low]
    # L - P normalization
    if low in {"llm", "llms", "large language models"}:
        return "LLM"
    if low in {"laravel", "laravel framework"}:
        return "Laravel"
    if low in {"learning management system", "learning management systems (lms)", "lms"}:
        return "LMS"
    if low in {"linux", "linux os", "linux operating system", "linux platform"}:
        return "Linux"
    if low in {"low current systems", "low current systems (lc)"}:
        return "Low Current Systems"
    if low in {"low voltage", "low voltage systems"}:
        return "Low Voltage Systems"
    if low in {"machine learning operations", "mlops practices", "mlops"}:
        return "MLOps"
    if low in {"manual test", "manual testers", "manual testing"}:
        return "Manual Testing"
    if low in {"microsoft office","office management", "microsoft office suite", "ms office", "ms office suite"}:
        return "Microsoft Office"
    if low in {"microsoft sql", "microsoft sql server", "ms sql server", "sql server"}:
        return "SQL Server"
    if low in {"mobile test", "mobile testing"}:
        return "Mobile Testing"
    if low in {"next.js", "nextjs"}:
        return "Next.js"
    if low in {"non voice", "non-voice"}:
        return "Non-Voice"
    if low in {"nlp", "natural language processing (nlp)"}:
        return "NLP"
    if low in {"osha", "occupational safety and health administration (osha)"}:
        return "OSHA"
    if low in {"oracle", "orcale"}:
        return "Oracle"
    if low in {"pmp", "project management professional"}:
        return "PMP"
    if low in {"pr", "public relations", "public relations (pr)"}:
        return "Public Relations (PR)"
    if low in {"problem solving", "problem-solving"}:
        return "Problem Solving"
    if low == "production planning":
        return "Production Planning"
    if low == "project management":
        return "Project Management"
    if low in {"python", "python development"}:
        return "Python"

    # Typos L-P
    typos_l_p = {
        "maintanance": "Maintenance",
        "mastersr degree": "Master's Degree",
        "mecatronics": "Mechatronics",
        "mechanial design": "Mechanical Design",
        "mechatronic engineering": "Mechatronics Engineering",
        "mobile applecation": "Mobile Application",
        "mobile accessorise knowledge": "Mobile Accessories Knowledge",
        "productioni planning": "Production Planning",
    }
    if low in typos_l_p:
        return typos_l_p[low]
    # Q - Z normalization
    if low in {"qa", "quality assurance"}:
        return "Quality Assurance (QA)"
    if low in {"qc", "quality control"}:
        return "Quality Control (QC)"
    if low in {"qa qc engineering", "qa qc quality", "quality control & assurance"}:
        return "QA/QC"
    if low in {"qms", "quality management system", "quality management system (qms)"}:
        return "Quality Management System (QMS)"
    if low in {"qs", "quantity surveying"}:
        return "Quantity Surveying"
    if low in {"quantity take-off", "quantity take-offs", "quantity takeoff", "quantity takeoffs"}:
        return "Quantity Takeoff"
    if low in {"r&d", "research & development", "research & development (r&d)", "research development"}:
        return "Research & Development (R&D)"
    if low in {"react", "react js", "react.js", "reactjs"}:
        return "React.js"
    if low == "react native":
        return "React Native"
    if low in {"red hat enterprise linux", "redhat"}:
        return "Red Hat Enterprise Linux"
    if low in {"rest", "restful"}:
        return "RESTful APIs"
    if low == "risk analysis":
        return "Risk Analysis"
    if low == "risk assessment":
        return "Risk Assessment"
    if low == "risk management":
        return "Risk Management"
    if low in {"root cause", "root cause analysis", "root cause analysis (rca)"}:
        return "Root Cause Analysis (RCA)"
    if low in {"sap", "sap program", "sap erp"}:
        return "SAP ERP"
    if low in {"sap fi", "sap fico"}:
        return "SAP FICO"
    if low == "sap abap":
        return "SAP ABAP"
    if low == "sap mm":
        return "SAP MM"
    if low == "sap ps":
        return "SAP PS"
    if low in {"scada", "scada system", "scada systems"}:
        return "SCADA"
    if low in {"sdlc", "sdlc knowledge", "software development life cycle (sdlc)"}:
        return "SDLC"
    if low in {"seo", "seo (search engine optimization)", "search engine optimization"}:
        return "SEO"
    if low == "seo/sem":
        return "SEO/SEM"
    if low in {"siemens", "siemens controls", "siemens plc"}:
        return "Siemens PLC"
    if low in {"software development", "sw development"}:
        return "Software Development"
    if low == "software engineering":
        return "Software Engineering"
    if low in {"software quality", "software quality assurance (sqa)"}:
        return "Software Quality Assurance (SQA)"
    if low == "software testing":
        return "Software Testing"
    if low == "solidworks":
        return "SolidWorks"
    if low in {"sql", "sql database"}:
        return "SQL"
    if low == "t-sql":
        return "T-SQL"
    if low in {"salesforce", "salesforce crm"}:
        return "Salesforce"
    if low in {"scrum", "scrum/kanban"}:
        return "Scrum"
    if low in {"statistical process control", "statistical process control (spc)"}:
        return "Statistical Process Control (SPC)"
    if low in {"scm", "supply chain", "supply chain management"}:
        return "Supply Chain Management"
    if low in {"system admin", "system administration", "system administrator"}:
        return "System Administration"
    if low in {"talent acquisition", "talent aquisition"}:
        return "Talent Acquisition"
    if low in {"team work", "teamwork"}:
        return "Teamwork"
    if low == "team collaboration":
        return "Team Collaboration"
    if low == "team leadership":
        return "Team Leadership"
    if low == "team management":
        return "Team Management"
    if low == "technical documentation":
        return "Technical Documentation"
    if low == "technical reporting":
        return "Technical Reporting"
    if low in {"technical specification", "technical specifications"}:
        return "Technical Specifications"
    if low == "technical support":
        return "Technical Support"
    if low == "technical troubleshooting":
        return "Technical Troubleshooting"
    if low in {"telecom", "telecommunication", "telecommunications", "telecomunication"}:
        return "Telecommunications"
    if low == "time management":
        return "Time Management"
    if low == "typescript":
        return "TypeScript"
    if low in {"ui", "user interface (ui)"}:
        return "UI Design"
    if low in {"ux", "user experience (ux)"}:
        return "UX Design"
    if low == "ui/ux":
        return "UI/UX Design"
    if low in {"unit testing", "unit tests"}:
        return "Unit Testing"
    if low in {"up-selling", "upselling"}:
        return "Upselling"
    if low in {"version control", "version control (git)"}:
        return "Git"
    if low == "vmware":
        return "VMware"
    if low in {"web design", "website design", "websites design"}:
        return "Web Design"
    if low == "web development":
        return "Web Development"
    if low in {"web test", "web testing", "web application testing"}:
        return "Web Application Testing"
    if low in {"windows", "windows os", "windows operating system"}:
        return "Windows"
    if low == "windows server":
        return "Windows Server"
    if low in {"wordpress", "wordpress cms"}:
        return "WordPress"
    if low in {"word", "ms word", "microsoft word"}:
        return "Microsoft Word"

    # Typos Q-Z
    typos_q_z = {
        "recruitement tracker": "Recruitment Tracker",
        "recruitemnet metrics": "Recruitment Metrics",
        "supplier managemet": "Supplier Management",
        "time ro fill": "Time to Fill",
        "utilites": "Utilities",
        "wet comissioning": "Wet Commissioning",
        "written communincation": "Written Communication",
        "fulent english": "Fluent English",
        "linkedinsourcing": "LinkedIn Sourcing",
        "iso 17025": "ISO 17025",
        "iso 22301": "ISO 22301",
    }
    if low in typos_q_z:
        return typos_q_z[low]
    alias_map = {
        "python": "Python",
        "dwh": "Data Warehouse",
        "data warehouse": "Data Warehouse",
        "data modelling": "Data Modeling",
        "data modeling": "Data Modeling",
        "data modelling management": "Data Modeling",
        "etl processes": "ETL",
        "etl": "ETL",
        "bi": "Business Intelligence (BI)",
        "business intelligence": "Business Intelligence (BI)",
        "business intelligence (bi)": "Business Intelligence (BI)",
        "information technology (it)": "Information Technology (IT)",
        "communication skills": "Communication",
        "communication": "Communication",
        "node js": "Node.js",
        "nodejs": "Node.js",
        "nest js": "NestJS",
        "nestjs": "NestJS",
        "angular": "Angular",
        ".net": ".NET",
        "asp.net": "ASP.NET",
        "ms sql": "SQL Server",
        "sql server": "SQL Server",
        "ga4": "Google Analytics (GA4)",
        "google analytics": "Google Analytics (GA4)",
    }
    if low in alias_map:
        return alias_map[low]
    if s.islower() or s.isupper():
        if len(s) <= 4:
            return s.upper()
        return s.title()
    return s
def parse_skills_list(val):
    if val is None or pd.isna(val):
        return []
    text = str(val).strip()
    if not text or text.lower() in {"n/a", "na", "none", "null", "-"}:
        return []
    protected_phrases = [
        "Cloud Platforms (AWS, Azure, GCP)",
        "Power Platform (Power Automate, Power BI)",
    ]
    alias_map = {
        "python": "Python",
        "dwh": "Data Warehouse",
        "data modelling": "Data Modeling",
        "data modelling management": "Data Modeling",
        "etl processes": "ETL",
        "bi": "Business Intelligence (BI)",
        "information technology (it)": "Information Technology (IT)",
        "communication skills": "Communication",
        "node js": "Node.js",
        "nest js": "NestJS",
        "angular": "Angular",
        ".net": ".NET",
        "asp.net": "ASP.NET",
        "ms sql": "SQL Server",
        "ga4": "Google Analytics (GA4)",
    }
    job_type_tokens = {
        "full time", "part time", "internship", "freelance",
        "freelance project", "shift based",
    }
    for i, phrase in enumerate(protected_phrases):
        text = re.sub(re.escape(phrase), f"__PROTECTED_{i}__", text, flags=re.IGNORECASE)
    raw_parts = re.split(r",(?![^()]*\))", text)
    cleaned = []
    seen = set()
    for part in raw_parts:
        for i, phrase in enumerate(protected_phrases):
            part = part.replace(f"__PROTECTED_{i}__", phrase)
        skill = re.sub(r"\s+", " ", part).strip(" \t\n\r.-:|/")
        if not skill:
            continue
        normalized_type_token = re.sub(r"[\s_/\-]+", " ", skill).strip().lower()
        if normalized_type_token in job_type_tokens:
            continue
        lower_skill = skill.lower()
        if lower_skill in job_type_tokens:
            continue

        skill = normalize_skill_name(skill)
        if not skill:
            continue
        key = skill.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(skill)
    return cleaned
def build_job_skills_table(df):
    if "skills" not in df.columns or "job_id" not in df.columns:
        return pd.DataFrame(columns=["job_id", "skill"])

    temp = df[["job_id", "skills"]].copy()
    temp["skill"] = temp["skills"].apply(parse_skills_list)

    job_skills = (
        temp.explode("skill")
        .dropna(subset=["job_id", "skill"])
        .loc[:, ["job_id", "skill"]]
    )
    job_skills["_skill_norm"] = job_skills["skill"].astype(str).str.strip().str.lower()
    job_skills = (
        job_skills[job_skills["_skill_norm"] != ""]
        .drop_duplicates(subset=["job_id", "_skill_norm"])
        .drop(columns=["_skill_norm"])
        .reset_index(drop=True)
    )
    if "surrogate_key" in df.columns:
        sk_map = (
            df.dropna(subset=["job_id"])
            .drop_duplicates(subset=["job_id"])
            .set_index("job_id")["surrogate_key"]
        )
        job_skills["surrogate_key"] = job_skills["job_id"].map(sk_map).astype("Int64")
        job_skills = job_skills[["surrogate_key", "job_id", "skill"]]
    return job_skills
EGYPT_GOVERNORATES = {
    "Cairo", "Giza", "Alexandria", "Qalyubia", "Sharqia", "Dakahlia", "Gharbia",
    "Monufia", "Beheira", "Kafr El Sheikh", "Damietta", "Port Said", "Ismailia",
    "Suez", "North Sinai", "South Sinai", "Red Sea", "Matruh", "Fayoum",
    "Beni Suef", "Minya", "Assiut", "Sohag", "Qena", "Luxor", "Aswan", "New Valley",
}

DISTRICT_ALIASES = {
    "6th of october": "6th of October City",
    "sheikh zayed": "Sheikh Zayed City",
    "10th of ramadan": "10th of Ramadan City",
    "obour": "Obour City",
}

DISTRICT_REGION_OVERRIDE = {
    "10th of ramadan city": "Sharqia",
    "6th of october city": "Giza",
    "sheikh zayed city": "Giza",
    "obour city": "Qalyubia",
}


def split_location(raw):
    if not isinstance(raw, str) or not raw.strip():
        return (pd.NA, pd.NA, pd.NA)

    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return (pd.NA, pd.NA, pd.NA)

    country = parts[-1]
    region = parts[-2] if len(parts) >= 2 else pd.NA
    district = parts[-3] if len(parts) >= 3 else pd.NA

    if country == "Egypt":
        if district is not pd.NA:
            district = DISTRICT_ALIASES.get(district.lower(), district)
        if district is not pd.NA and district.lower() in DISTRICT_REGION_OVERRIDE:
            region = DISTRICT_REGION_OVERRIDE[district.lower()]
        elif region is not pd.NA and region.lower() in DISTRICT_ALIASES:
            district = DISTRICT_ALIASES[region.lower()]
            region = DISTRICT_REGION_OVERRIDE.get(district.lower(), region)

    return (district, region, country)


def add_location_columns(df):
    df = df.copy()
    if "location" not in df.columns:
        df[["district", "region", "country"]] = pd.NA
        return df

    locs = [split_location(x) for x in df["location"]]
    df[["district", "region", "country"]] = pd.DataFrame(
        locs, columns=["district", "region", "country"], index=df.index
    )
    return df


def parse_posted_date(raw, scraped_at):
    if not isinstance(raw, str) or not raw.strip() or pd.isna(scraped_at):
        return pd.NaT
    text = raw.lower().strip()
    if "just now" in text:
        return scraped_at
    if "today" in text:
        return scraped_at.normalize()
    if "yesterday" in text:
        return (scraped_at - pd.Timedelta(days=1)).normalize()
    match = re.search(r"(\d+|an?|one)\s+(minute|hour|day|week|month|year)s?\s+ago", text)
    if not match:
        return pd.NaT
    num_str, unit = match.group(1), match.group(2)
    n = int(num_str) if num_str.isdigit() else 1

    if unit == "minute":
        return scraped_at - pd.Timedelta(minutes=n)
    if unit == "hour":
        return scraped_at - pd.Timedelta(hours=n)
    if unit == "day":
        return (scraped_at - pd.Timedelta(days=n)).normalize()
    if unit == "week":
        return (scraped_at - pd.Timedelta(weeks=n)).normalize()
    if unit == "month":
        return (scraped_at - pd.Timedelta(days=30 * n)).normalize()
    if unit == "year":
        return (scraped_at - pd.Timedelta(days=365 * n)).normalize()
    return pd.NaT
def add_posted_at_column(df, scraped_col="_scraped_at"):
    df = df.copy()
    if "posted_date" not in df.columns:
        df["posted_at"] = pd.NaT
        return df
    if scraped_col in df.columns:
        scraped_series = pd.to_datetime(df[scraped_col], utc=True, errors="coerce")
    else:
        scraped_series = pd.Series(pd.Timestamp.now(tz="UTC"), index=df.index)

    df["posted_at"] = pd.to_datetime(
        [parse_posted_date(r, s) for r, s in zip(df["posted_date"], scraped_series)],
        utc=True,
    )
    return df
TECH_FIELDS = {
    "Data & Analytics",
    "Data Engineering",
    "ERP & Business Systems",
    "Software & Web/Mobile",
    "IT & Infrastructure",
}


def add_is_tech_column(df):
    df = df.copy()
    if "field" in df.columns:
        df["is_tech"] = df["field"].isin(TECH_FIELDS)
    else:
        df["is_tech"] = False
    return df


def add_surrogate_key(df, col_name="surrogate_key"):
    df = df.copy().reset_index(drop=True)
    df[col_name] = pd.Series(range(1, len(df) + 1), index=df.index, dtype="int64")
    return df
def write_parquet_to_minio(client, df, bucket, key):
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    buf = io.BytesIO()
    df.to_parquet(buf, engine="pyarrow", index=False)
    size = buf.getbuffer().nbytes
    buf.seek(0)
    client.put_object(bucket, key, buf, length=size, content_type="application/octet-stream")
def run_quality_checks(jobs_df, job_skills_df):
    total_jobs = len(jobs_df)
    total_skills = len(job_skills_df)

    null_job_ids = int(jobs_df["job_id"].isna().sum()) if "job_id" in jobs_df.columns else total_jobs
    dup_job_ids = int(jobs_df["job_id"].duplicated().sum()) if "job_id" in jobs_df.columns else 0

    other_field_pct = (
        round((jobs_df["field"] == "Other").mean() * 100, 2)
        if total_jobs > 0 and "field" in jobs_df.columns
        else 0.0
    )
    missing_posted_pct = (
        round(jobs_df["posted_at"].isna().mean() * 100, 2)
        if total_jobs > 0 and "posted_at" in jobs_df.columns
        else 0.0
    )
    dup_job_skills = (
        int(job_skills_df.duplicated(subset=["job_id", "skill"]).sum())
        if total_skills > 0
        else 0
    )

    print(f"Jobs count: {total_jobs} | Job-Skills rows: {total_skills}")
    print(f"Null job_id: {null_job_ids} | Duplicate job_id: {dup_job_ids}")
    print(f"Field 'Other': {other_field_pct}% | Missing posted_at: {missing_posted_pct}%")
    print(f"Duplicate (job_id, skill): {dup_job_skills}")
def build_silver_tables(records):
    df = build_initial_silver_df(records)
    if df.empty:
        return df, pd.DataFrame(columns=["surrogate_key", "job_id", "skill"])
    df = add_job_id(df)
    df = clean_text_columns(df)
    df = add_location_columns(df)
    df = add_posted_at_column(df)
    df = add_is_tech_column(df)
    df = add_surrogate_key(df, col_name="surrogate_key")
    job_skills = build_job_skills_table(df)
    jobs = df.drop(columns=["skills"], errors="ignore").reset_index(drop=True)
    return jobs, job_skills
def main():
    records = load_bronze_json_records(minio_client, BRONZE_BUCKET)
    jobs_df, job_skills_df = build_silver_tables(records)

    if jobs_df.empty:
        print("No records found in Bronze bucket.")
        return

    run_quality_checks(jobs_df, job_skills_df)

    write_parquet_to_minio(minio_client, jobs_df, SILVER_BUCKET, "jobs/jobs.parquet")
    write_parquet_to_minio(minio_client, job_skills_df, SILVER_BUCKET, "job_skills/job_skills.parquet")


if __name__ == "__main__":
    main()