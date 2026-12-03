"""Classification rules and word lists used by silver.py.

Edit the data here (scope, regex rules, noise skills, locations) without touching the pipeline logic.
"""
import re

# Fields that count as "data / tech" for this project. Edit this set to change the scope.
TECH_FIELDS = {"Data & Analytics", "Data Engineering", "Software & Web/Mobile", "IT & Infrastructure"}

NOISE_SKILLS = {
    # Wuzzuf category tags (shown next to skills on the job page, not real skills)
    "computer science",
    "information technology",
    "information technology (it)",
    "engineering",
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

SENIORITY_RULES = [
    # "manager" alone is a role, not a level: Project / Product / Account / Program Manager stay Unspecified
    # (a "Senior Project Manager" still becomes Senior through the later rules).
    (r"\b(?:chief|cto|ceo|cfo|vp|director|head|(?<!project\s)(?<!product\s)(?<!account\s)(?<!program\s)manager)\b", "Manager"),
    (r"\b(?:principal|staff|team\s*lead|teamleader|lead|supervisor)\b", "Supervisor"),
    (r"\b(?:senior|sr\.?)\b", "Senior"),
    (r"\b(?:mid(?:dle)?|med(?:ior)?|mid[-\s]?level)\b", "Mid"),
    (r"\b(?:junior|jr\.?|fresh|intern|internship|trainee|entry[-\s]?level)\b", "Junior"),
    # Arabic titles (checked after the English rules)
    (r"مدير|مديرة|رئيس\s*قسم", "Manager"),
    (r"مشرف|قائد\s*فريق|سوبرفايزر", "Supervisor"),
    (r"سينيور|سنيور|خبير", "Senior"),
    (r"حديث\s*التخرج|حديثي\s*التخرج|متدرب|تدريب|جونيور", "Junior"),
    # numbered grades: "Engineer II" is mid level, "Engineer III" senior
    (r"\b(?:ii|level\s*2|l2)\b", "Mid"),
    (r"\b(?:iii|iv|level\s*[34]|l[34])\b", "Senior"),
    (r"\b(?:fresh\s*grad\w*|graduate\s*program|returnship|apprentice)\b", "Junior"),
]

FIELD_RULES = [
    # Non-tech roles that merely contain a tech word ("AI Creative Designer", "Genetic Testing sales rep").
    # They are skipped when the title also has a real data keyword (data / BI / analyst / SQL ...).
    (
        r"^(?!.*\b(?:data|bi|power\s*bi|analyst|analytics|sql)\b).*\b(?:designer|video\s*editor|content\s*creator|graphic|animator|photographer|copywriter|motion)\b",
        "Design & Media",
    ),
    (r"\bdata\s*entry\b", "HR & Administration"),
    (
        r"^(?!.*\b(?:data|bi|power\s*bi|analyst|analytics|sql)\b).*\bsales\b",
        "Sales, Marketing & Product",
    ),
    (
        r"^(?!.*\b(?:data|bi|power\s*bi|analyst|analytics|sql)\b).*\b(?:medical|pharma\w*|nurse|doctor|clinical|hospital|dental|physician)\b",
        "Healthcare & Pharma",
    ),
    (
        r"\b(?:data\s*analyst|data\s*analysis|artificial\s*intelligence|data\s*intelligence|data\s*tester|data\s*scientist|data\s*science|machine\s*learning|\bai\b|\bml\b|\bbi\b|business\s*intelligence|power\s*bi|tableau|\bgis\b|analytics|business\s*analyst|reporting\s*analyst|insights?\s*analyst|data\s*visuali[sz]ation|statistician|\bnlp\b|deep\s*learning|computer\s*vision|mlops|\bllm\b|generative\s*ai)\b",
        "Data & Analytics",
    ),
    (
        r"\b(?:data\s*engineer(?:ing)?|data\s*manag(?:er|ement)|data\s*governance|etl|data\s*model|elt|sql|data\s*warehouse|dwh|database|dba|lakehouse|hadoop|spark|airflow|dbt|snowflake|data\s*architect|big\s*data|data\s*platform|data\s*pipeline|data\s*quality|bigquery|databricks|kafka|power\s*query)\b",
        "Data Engineering",
    ),
    (
        r"\b(?:software\s*engineer(?:ing)?|software\s*tester|cod(?:ing|er)|qa|(?:software|qa|manual|automation|performance)\s*testing|test\s*(?:engineer|automation)|out\s*systems|software\s*develop(?:er|ment)|\bswe\b|solutions?\s*architect|web\s*develop(?:er|ment)|front\s*end|frontend|back\s*end|backend|full\s*stack|fullstack|mobile\s*develop(?:er|ment)|android|ios|flutter|react(?:\s*native)?|angular|vue|node(?:\s*js)?|nest(?:\s*js)?|django|laravel|asp\.?net|\.net|golang|php|html|css|application\s*support|(?<!business\s)(?<!sales\s)(?<!estate\s)(?<!property\s)developer|programmer|programming)\b",
        "Software & Web/Mobile",
    ),
    (
        r"\b(?:odoo|sap|\bfico\b|oracle|oracle\s*apex|\berp\b|implementor|functional\s*consultant|document\s*controller|tenders?|contracts?|proposal|compliance)\b",
        "ERP & Business Systems",
    ),
    # Civil / BIM "infrastructure" jobs are not IT (unless the title also has an IT word).
    (
        r"^(?!.*\b(?:it|ict|software|network(?:ing)?|cloud|devops|system|data|procurement|estimation|tender\w*|supply)\b).*\b(?:civil|bim|structural|geotechnical)\b",
        "Engineering",
    ),
    (
        r"\b(?:system\s*administrator|sysadmin|cyber\s*security|information\s*security|infosec|pen(?:etration)?\s*test(?:er|ing)?|vulnerability|\bit\b|ict|information\s*technology|help\s*desk|technical\s*support|infrastructure|network(?:ing)?|ccna|ccnp|firewall|vpn|routing|switching|cloud|devops|azure|\baws\b|\bgcp\b|security|calibration)\b",
        "IT & Infrastructure",
    ),
    (
        r"\b(?:supply\s*chain|purchasing|material\s*planning|estimation|\bmrp\b|demand\s*planner|supply\s*&\s*demand|vendor\s*registration|procurement|purchasing|logistics|inventory|operations?|planning\s*(?:manager|supervisor|engineer)?|after\s*sales|service\s*advisor|r&d|research\s*and\s*development)\b",
        "Supply Chain & Operations",
    ),
    (
        r"\b(?:accountant|accounting|finance|costing|budgeting|financial|audit(?:or)?|payroll|treasury|bookkeeper|fp&a|fpa)\b",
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

def _compile_rules(rules):
    return [(re.compile(pattern), label) for pattern, label in rules]


_FIELD_RULES_COMPILED = _compile_rules(FIELD_RULES)

# Last chance before "Other": everyday roles the main rules do not cover (Arabic and English).
EXTRA_FIELD_RULES = [
    (r"cost\s*control|controller|banking|bank\b|investment|portfolio|insurance|credit|loan|tax|fraud|فوري|بنك|تأمين|ائتمان", "Finance & Accounting"),
    (r"customer\s*(?:service|support|care|success)|call\s*cent(?:er|re)|contact\s*cent(?:er|re)|receptionist|front\s*desk|help\s*desk\s*agent|\bcx\b|"
     r"خدمة\s*عملاء|خدمه\s*عملاء|كول\s*سنتر|موظف\s*استقبال|استقبال|سكرتير", "Customer Service & Support"),
    (r"restaurant|barista|\bchef\b|\bcook\b|waiter|waitress|cashier|housekeeping|hotel|hospitality|steward|kitchen|retail|store\s*(?:manager|keeper)|barman|bartender|"
     r"باريستا|مطعم|بوفيه|شيف|طباخ|كاشير|مطبخ|فندق|هاوس\s*كيبينج|استيوارد|جرسون|ويتر", "Hospitality, Retail & Food"),
    (r"teacher|tutor|instructor|trainer|teaching|lecturer|professor|nursery|school|\bgcse\b|\bsat\b|curriculum|"
     r"معلم|مدرس|تدريس|مدرب|حضانة|مدرسة", "Education & Training"),
    (r"driver|security|guard|cleaner|janitor|carpenter|painter|plumber|electrician|welder|mechanic|technician|operator|worker|labou?r|loader|packer|helper|"
     r"عامل|عمال|نظافة|سواق|سائق|امن|أمن|نجار|دهان|سباك|كهربائي|لحام|فني|فنى|مشغل|مشغّل|مساعد|تعبئة|تغليف|حارس|دليفري|توصيل", "Labor, Trades & Security"),
    (r"e[-\s]?commerce|media\s*buy(?:er|ing)|content|community|google\s*ads|youtube|influencer|social|digital|copy|editor|presenter|model\b|"
     r"محتوى|ميديا|إعلان|اعلان", "Sales, Marketing & Product"),
    (r"\bbuyer\b|merchandis|warehouse|logistic|shipping|dispatch|fleet|store\b|مخزن|شحن", "Supply Chain & Operations"),
    (r"lawyer|attorney|paralegal|legal|محامي|قانوني|مستشار\s*قانوني", "HR & Administration"),
    (r"architect|interior|draft(?:sman|er)|site\s*(?:engineer|manager|supervisor)|construction|foreman|quantity\s*surveyor|"
     r"معماري|ديكور|رسام|موقع|تشطيب|جودة|مراقب|مفتش|انتاج|إنتاج|مصنع|كيميائي|سمكري|\\bquality\\b", "Engineering"),
    (r"stock\\s*keeper|مخزن|امين\\s*مخزن", "Supply Chain & Operations"),
    (r"pharmac|physio|dentist|veterinar|laborator|lab\s*tech|صيدلي|اسنان|أسنان|علاج\s*طبيعي|معمل|ممرض", "Healthcare & Pharma"),
    (r"\b(?:lead|expert|sme|risk|mgr|avp|captain|agent|executive|coordinator|assistant|officer|specialist|analyst|associate|representative|consultant|supervisor|head\s*of|director|manager|"
     r"intern(?:ship)?|trainee|program)\b|مدير|مسئول|مسؤول|موظف|اخصائي|أخصائي|منسق|مساعد", "General Business & Management"),
]
_EXTRA_FIELD_COMPILED = _compile_rules(EXTRA_FIELD_RULES)

# Arabic job titles (Forasna). Checked only when no English rule matched.
ARABIC_TITLE_RULES = [
    (r"محلل(?:ة)?\s*(?:ال)?(?:بيانات|اعمال|أعمال)|تحليل\s*(?:ال)?بيانات|ذكاء\s*(?:ال)?(?:اصطناعي|الاصطناعي|اعمال|أعمال)|علوم?\s*(?:ال)?بيانات|تعلم\s*(?:ال)?آلة",
     "Data & Analytics"),
    (r"مهندس(?:ة)?\s*(?:ال)?بيانات|قواعد\s*(?:ال)?بيانات", "Data Engineering"),
    (r"مبرمج|برمجة|مهندس(?:ة)?\s*برمجيات|تطوير\s*(?:تطبيقات|مواقع|ويب)|مطور(?:ة)?(?!\s*(?:عقار|اعمال|أعمال))",
     "Software & Web/Mobile"),
    (r"شبكات|امن\s*(?:ال)?معلومات|تكنولوجيا\s*(?:ال)?معلومات|ادارة\s*نظم|مسؤول\s*نظم|مسئول\s*نظم|دعم\s*فني\s*(?:it|تقني)|صيانة\s*(?:كمبيوتر|حاسب)",
     "IT & Infrastructure"),
    # non-tech Arabic titles (tech rules above win first)
    (r"محاسب|مراجع\s*حسابات|ضرائب", "Finance & Accounting"),
    (r"مبيعات|مندوب|تسويق|كاشير|خدمة\s*عملاء|خدمه\s*عملاء", "Sales, Marketing & Product"),
    (r"موارد\s*بشرية|سكرتير|مسئول\s*مكتب|مسؤول\s*مكتب", "HR & Administration"),
    (r"مشتريات|مخزن|امين\s*مخزن|سائق|لوجست|حركة", "Supply Chain & Operations"),
    (r"مهندس|فني|فنى|ميكانيكا|كهرباء|صيانة", "Engineering"),
]
_ARABIC_TITLE_COMPILED = _compile_rules(ARABIC_TITLE_RULES)

# Forasna's own job category text (main + sub category), used when the title says nothing.
# (substring, field) - first match wins.
CATEGORY_FIELD_RULES = [
    ("حاسبات", "IT & Infrastructure"), ("تكنولوجيا المعلومات", "IT & Infrastructure"),
    ("برمج", "Software & Web/Mobile"),
    ("تسويق", "Sales, Marketing & Product"), ("مبيعات", "Sales, Marketing & Product"),
    ("محاسبة", "Finance & Accounting"), ("مالي", "Finance & Accounting"), ("بنوك", "Finance & Accounting"),
    ("موارد بشرية", "HR & Administration"), ("اعمال ادارية", "HR & Administration"),
    ("لوجيست", "Supply Chain & Operations"), ("مشتريات", "Supply Chain & Operations"),
    ("مخازن", "Supply Chain & Operations"),
    ("هندس", "Engineering"),
    ("طب", "Healthcare & Pharma"), ("صيدل", "Healthcare & Pharma"), ("تمريض", "Healthcare & Pharma"),
    ("تصميم", "Design & Media"), ("اعلام", "Design & Media"),
]


def classify_field(title, category=None) -> str:
    """First matching FIELD_RULES label for a job title (English, then Arabic), then the site's category, else "Other"."""
    low = str(title or "").lower()
    for pattern, label in _FIELD_RULES_COMPILED:
        if pattern.search(low):
            return label
    for pattern, label in _ARABIC_TITLE_COMPILED:
        if pattern.search(low):
            return label
    cat = str(category or "")
    if cat and cat.lower() not in {"nan", "none", "<na>", "n/a"}:
        for needle, label in CATEGORY_FIELD_RULES:
            if needle in cat:
                return label
    for pattern, label in _EXTRA_FIELD_COMPILED:
        if pattern.search(low):
            return label
    return "Other"


def is_in_scope_title(title) -> bool:
    return classify_field(title) in TECH_FIELDS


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


# ---------------------------------------------------------------- skills from free text
# Jooble (and Bayt without detail pages) give a text snippet instead of a skills list.
# Only unambiguous technical skills are matched; names equal the canonical names used in silver.
# (canonical name, regex searched case-insensitively with word boundaries)
SKILL_PATTERNS = [
    ("SQL", r"sql"), ("Python", r"python"), ("Power BI", r"power\s*bi"), ("Tableau", r"tableau"),
    ("Microsoft Excel", r"(?:microsoft\s+)?excel"), ("ETL", r"etl"), ("Data Warehouse", r"data\s+warehous\w*"),
    ("Data Modeling", r"data\s+model(?:l)?ing"), ("Data Analysis", r"data\s+analy(?:sis|tics)"),
    ("Data Science", r"data\s+science"), ("Machine Learning", r"machine\s+learning"),
    ("Deep Learning", r"deep\s+learning"), ("NLP", r"nlp|natural\s+language\s+processing"),
    ("Computer Vision", r"computer\s+vision"), ("Statistics", r"statistic(?:s|al)"),
    ("Spark", r"(?:apache\s+)?spark|pyspark"), ("Hadoop", r"hadoop"), ("Airflow", r"airflow"),
    ("Kafka", r"kafka"), ("Databricks", r"databricks"), ("Snowflake", r"snowflake"),
    ("MongoDB", r"mongo\s*db"), ("PostgreSQL", r"postgres(?:ql)?"), ("MySQL", r"mysql"),
    ("Oracle", r"oracle"), ("SQL Server", r"(?:ms|microsoft)?\s*sql\s+server|t-sql"),
    ("SSIS", r"ssis"), ("SSRS", r"ssrs"), ("DAX", r"dax"), ("Looker", r"looker"), ("Qlik", r"qlik\w*"),
    ("TensorFlow", r"tensorflow"), ("PyTorch", r"pytorch"), ("Pandas", r"pandas"), ("NumPy", r"numpy"),
    ("Scikit-learn", r"scikit[-\s]?learn|sklearn"),
    ("Java", r"java"), ("JavaScript", r"javascript"), ("TypeScript", r"typescript"), ("C#", r"c#"),
    (".Net", r"\.net|dotnet|asp\.net"), ("Node.js", r"node(?:\.js|js)"), ("React", r"react(?:\.js|js)?"),
    ("Angular", r"angular"), ("Django", r"django"), ("Flask", r"flask"), ("Spring Boot", r"spring\s*boot"),
    ("Docker", r"docker"), ("Kubernetes", r"kubernetes|k8s"), ("AWS", r"aws|amazon\s+web\s+services"),
    ("Azure", r"azure"), ("GCP", r"gcp|google\s+cloud"), ("Git", r"git(?:hub|lab)?"), ("Linux", r"linux"),
    ("CI/CD", r"ci\s*/\s*cd"), ("DevOps", r"devops"), ("REST", r"rest(?:ful)?\s+apis?"),
    ("Selenium", r"selenium"), ("JIRA", r"jira"), ("Agile", r"agile|scrum"),
]
_SKILL_REGEXES = [
    (name, re.compile(r"(?<![A-Za-z0-9])(?:" + pat + r")(?![A-Za-z0-9])", re.IGNORECASE))
    for name, pat in SKILL_PATTERNS
]


def extract_skills(text) -> list[str]:
    """Technical skills mentioned in free text, in the order of SKILL_PATTERNS, without repeats."""
    if not isinstance(text, str) or not text.strip():
        return []
    return [name for name, rx in _SKILL_REGEXES if rx.search(text)]


# Search terms that cover the whole Egyptian job market (used by WUZZUF_MODE=all and JOOBLE_BROAD=true).
# Roles are grouped by field so every field in FIELD_RULES gets plenty of results.
BROAD_QUERIES = [
    # sales, marketing, customer
    "sales", "sales representative", "sales manager", "telesales", "business development", "account manager",
    "marketing", "digital marketing", "social media", "content writer", "graphic designer", "ui ux designer",
    "customer service", "call center", "customer support", "customer success", "e-commerce", "brand manager",
    # finance, hr, admin
    "accountant", "accounting", "finance", "auditor", "financial analyst", "payroll", "treasury", "tax",
    "human resources", "hr specialist", "recruiter", "talent acquisition", "administrator", "office manager",
    "secretary", "receptionist", "legal", "lawyer", "legal counsel", "compliance",
    # engineering, operations, supply chain
    "engineer", "mechanical engineer", "electrical engineer", "civil engineer", "site engineer", "quality engineer",
    "production engineer", "maintenance engineer", "hse", "architect", "quantity surveyor", "project engineer",
    "supply chain", "logistics", "procurement", "purchasing", "warehouse", "inventory", "operations manager",
    "driver", "technician", "planning engineer", "quality control", "production",
    # management and consulting
    "project manager", "product manager", "general manager", "consultant", "team leader", "supervisor",
    # other fields people hire for
    "teacher", "instructor", "translator", "pharmacist", "medical representative", "doctor", "nurse", "dentist",
    "chef", "waiter", "hotel", "tourism", "fashion", "real estate", "media", "video editor", "photographer",
    "security", "cashier", "store manager", "merchandiser", "banking", "insurance", "fresh graduate", "internship",
]

