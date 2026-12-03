-- JobMarketDW : gold schema (star schema) loaded by loadWH.py
-- Safe to run more than once: every object is created only if it does not exist yet.
-- Run it with:  python setup_warehouse.py   (or paste it into SSMS on an existing JobMarketDW database)

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'gold')
    EXEC('CREATE SCHEMA gold');

-- ---------- dimensions ----------
IF OBJECT_ID('gold.dim_date', 'U') IS NULL
CREATE TABLE gold.dim_date (
    date_key     INT           NOT NULL CONSTRAINT PK_dim_date PRIMARY KEY,   -- yyyymmdd
    full_date    DATE          NOT NULL,
    [year]       INT           NOT NULL,
    [month]      INT           NOT NULL,
    month_name   NVARCHAR(20)  NOT NULL,
    [day]        INT           NOT NULL,
    day_of_week  NVARCHAR(20)  NOT NULL
);

IF OBJECT_ID('gold.dim_company', 'U') IS NULL
CREATE TABLE gold.dim_company (
    company_key   BIGINT         NOT NULL CONSTRAINT PK_dim_company PRIMARY KEY,   -- stable hash of the name
    company_name  NVARCHAR(400)  NOT NULL,
    is_confidential  BIT         NOT NULL CONSTRAINT DF_dim_company_conf DEFAULT 0   -- hidden employer ("Confidential")
);

IF OBJECT_ID('gold.dim_skill', 'U') IS NULL
CREATE TABLE gold.dim_skill (
    skill_key  BIGINT         NOT NULL CONSTRAINT PK_dim_skill PRIMARY KEY,
    skill      NVARCHAR(200)  NOT NULL
);

IF OBJECT_ID('gold.dim_location', 'U') IS NULL
CREATE TABLE gold.dim_location (
    location_key  BIGINT         NOT NULL CONSTRAINT PK_dim_location PRIMARY KEY,
    country       NVARCHAR(100)  NOT NULL,
    region        NVARCHAR(100)  NOT NULL,
    district      NVARCHAR(100)  NOT NULL
);

-- ---------- facts ----------
IF OBJECT_ID('gold.fact_jobs', 'U') IS NULL
CREATE TABLE gold.fact_jobs (
    job_id        NVARCHAR(50)    NOT NULL CONSTRAINT PK_fact_jobs PRIMARY KEY,
    title         NVARCHAR(500)   NOT NULL,
    field         NVARCHAR(100)   NULL,
    seniority     NVARCHAR(50)    NULL,
    link          NVARCHAR(2000)  NULL,
    company_key   BIGINT          NOT NULL CONSTRAINT FK_fact_jobs_company  REFERENCES gold.dim_company (company_key),
    location_key  BIGINT          NOT NULL CONSTRAINT FK_fact_jobs_location REFERENCES gold.dim_location (location_key),
    date_key      INT             NULL     CONSTRAINT FK_fact_jobs_date     REFERENCES gold.dim_date (date_key),
    posted_at     DATETIME2(0)    NULL,
    posted_precision NVARCHAR(10) NULL,   -- 'day' or 'month'/'year' (Wuzzuf only said "2 months ago")
    last_seen_at  DATETIME2(0)    NULL,   -- newest scrape that still listed this job (old values = probably closed)
    skills_count  INT             NOT NULL CONSTRAINT DF_fact_jobs_skills_count DEFAULT 0,
    source        NVARCHAR(30)    NULL,   -- 'wuzzuf', 'jooble', 'bayt'
    is_tech       BIT             NULL    -- 1 = data / tech job (the project's focus), 0 = any other field
);

IF OBJECT_ID('gold.fact_job_skills', 'U') IS NULL
CREATE TABLE gold.fact_job_skills (
    job_id       NVARCHAR(50)  NOT NULL CONSTRAINT FK_fjs_job     REFERENCES gold.fact_jobs (job_id),
    skill_key    BIGINT        NOT NULL CONSTRAINT FK_fjs_skill   REFERENCES gold.dim_skill (skill_key),
    company_key  BIGINT        NULL     CONSTRAINT FK_fjs_company REFERENCES gold.dim_company (company_key),
    date_key     INT           NULL     CONSTRAINT FK_fjs_date    REFERENCES gold.dim_date (date_key),
    CONSTRAINT PK_fact_job_skills PRIMARY KEY (job_id, skill_key)
);

-- ---------- upgrade older databases (v5 -> v6 -> v7) ----------
IF COL_LENGTH('gold.dim_company', 'is_confidential') IS NULL
    EXEC('ALTER TABLE gold.dim_company ADD is_confidential BIT NOT NULL CONSTRAINT DF_dim_company_conf DEFAULT 0');
IF COL_LENGTH('gold.fact_jobs', 'posted_precision') IS NULL
    EXEC('ALTER TABLE gold.fact_jobs ADD posted_precision NVARCHAR(10) NULL');

IF COL_LENGTH('gold.fact_jobs', 'last_seen_at') IS NULL
    EXEC('ALTER TABLE gold.fact_jobs ADD last_seen_at DATETIME2(0) NULL');

IF COL_LENGTH('gold.fact_jobs', 'source') IS NULL
    EXEC('ALTER TABLE gold.fact_jobs ADD source NVARCHAR(30) NULL');
IF COL_LENGTH('gold.fact_jobs', 'source') IS NOT NULL
    EXEC('UPDATE gold.fact_jobs SET source = ''wuzzuf'' WHERE source IS NULL');

IF EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'gold' AND TABLE_NAME = 'fact_jobs'
           AND COLUMN_NAME = 'link' AND CHARACTER_MAXIMUM_LENGTH BETWEEN 1 AND 1999)
    EXEC('ALTER TABLE gold.fact_jobs ALTER COLUMN link NVARCHAR(2000) NULL');   -- Arabic URLs are long once percent-encoded
IF COL_LENGTH('gold.fact_jobs', 'is_tech') IS NULL
    EXEC('ALTER TABLE gold.fact_jobs ADD is_tech BIT NULL');
IF COL_LENGTH('gold.fact_jobs', 'is_tech') IS NOT NULL
    EXEC('UPDATE gold.fact_jobs SET is_tech = 1 WHERE is_tech IS NULL');   -- v7 gold only held tech jobs

-- ---------- indexes on the join columns Power BI will use ----------
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_fact_jobs_company' AND object_id = OBJECT_ID('gold.fact_jobs'))
    CREATE INDEX IX_fact_jobs_company  ON gold.fact_jobs (company_key);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_fact_jobs_location' AND object_id = OBJECT_ID('gold.fact_jobs'))
    CREATE INDEX IX_fact_jobs_location ON gold.fact_jobs (location_key);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_fact_jobs_date' AND object_id = OBJECT_ID('gold.fact_jobs'))
    CREATE INDEX IX_fact_jobs_date     ON gold.fact_jobs (date_key);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_fjs_skill' AND object_id = OBJECT_ID('gold.fact_job_skills'))
    CREATE INDEX IX_fjs_skill          ON gold.fact_job_skills (skill_key);

-- ---------- performance log (written by update_all.py, shown on the last Power BI page) ----------
IF OBJECT_ID('gold.pipeline_run_stage', 'U') IS NULL
CREATE TABLE gold.pipeline_run_stage (
    run_id        VARCHAR(36)  NOT NULL,
    run_started   DATETIME2    NOT NULL,
    stage_order   INT          NOT NULL,
    stage         VARCHAR(40)  NOT NULL,
    kind          VARCHAR(20)  NOT NULL,
    status        VARCHAR(12)  NOT NULL,
    seconds       FLOAT        NOT NULL,
    cpu_avg_pct   FLOAT        NULL,
    cpu_peak_pct  FLOAT        NULL,
    peak_ram_mb   FLOAT        NULL,
    peak_threads  INT          NULL,
    rows_out      INT          NULL,
    logical_cores INT          NULL,
    ram_total_mb  INT          NULL,
    os_name       VARCHAR(80)  NULL,
    python_ver    VARCHAR(20)  NULL,
    CONSTRAINT PK_pipeline_run_stage PRIMARY KEY (run_id, stage_order)
);
