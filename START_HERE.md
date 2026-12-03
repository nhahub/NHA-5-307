# START HERE - ابدأ من هنا

**Egypt Job Market Intelligence** - مشروع DEPI (رواد مصر الرقمية)

```
Wuzzuf / Jooble / Forasna / Bayt  -->  MinIO (bronze > silver > gold)  -->  SQL Server  -->  Power BI
```

---

## بالعربي

### 1) اللي لازم يكون عندك (مرة واحدة بس)

| البرنامج | ليه | ملاحظة |
|---|---|---|
| **Python 3.12 أو 3.13** | بيشغّل المشروع | وانت بتنزّله علّم على **Add python.exe to PATH** (python.org/downloads) |
| **Docker Desktop** | بيشغّل MinIO (مخزن الداتا) بضغطة | لازم يكون شغّال (أيقونة الحوت خضرا) وقت الـ setup |
| **SQL Server** (نسخة Express المجانية كفاية) + **ODBC Driver 18** | قاعدة البيانات اللي Power BI بيقرا منها | لو معاك SQL Server بالفعل مش محتاج تعمل حاجة |
| **Google Chrome** | سكرابينج Wuzzuf وForasna | Jooble وBayt مش محتاجينه |
| **Power BI Desktop** (آخر نسخة) | التقرير | |

### 2) أول تشغيل - 3 خطوات

1. فك الضغط في فولدر قصير **اسمه ومساره بالإنجليزي**، مثلًا `D:\DEPI\jobmarket`.
2. افتح **PowerShell** جوه الفولدر (كليك يمين على مساحة فاضية جوه الفولدر ثم *Open in Terminal*) واكتب:

   ```powershell
   .\setup.cmd
   ```

   ده بيعمل كل حاجة لوحده (5 - 10 دقايق أول مرة):
   - يجهّز Python والمكتبات (فولدر `.venv`)
   - يعمل ملف `.env` ويحط فيه باسورد MinIO عشوائي (مش هتكتب حاجة)
   - يشغّل MinIO بـ Docker
   - يلاقي SQL Server عندك ويعمل قاعدة `JobMarketDW` والجداول
   - يحمّل ملفات `data\*.json` ويبني bronze > silver > gold > SQL Server
   - يظبط ملف Power BI على السيرفر بتاعك

   لما يخلص هيكتب `setup finished`. لو وقف عند حاجة هيقولك إيه المشكلة وإزاي تحلها.
3. افتح `powerbi\JobMarket.pbip` بـ Power BI Desktop > **Home > Refresh** > اختار **Windows** > **Connect**.
   (لو ظهرت رسالة "encrypted connection" اضغط **OK**.) خلاص، كل الصفحات اتملت.

### 3) كل ما تحب داتا جديدة

```powershell
.\update.cmd
```

ثم في Power BI: **Home > Refresh**. كل الأرقام والرسومات والجمل بتتحدّث لوحدها.

`update.cmd` بيسكرب Wuzzuf وJooble وForasna، وبيحمّل أي ملف جديد في `data\`، وبيبني كل الطبقات، وفي الآخر بيكتب ملخص بالأرقام.
موقع واحد لو فشل مش بيوقّف الباقي. اضغط **Ctrl+C** مرة واحدة لو عايز توقّف السكرابينج: اللي اتجمّع بيتحفظ وبيتحمّل.

| عايز | اكتب |
|---|---|
| مواقع معيّنة بس | `.\update.cmd --sources forasna,jooble` |
| تضيف Bayt (Apify، بفلوس، محتاج `APIFY_TOKEN`) | `.\update.cmd --with-bayt` |
| سوق العمل كله مش التكنولوجيا بس (Wuzzuf بياخد ساعات) | `.\update.cmd --broad` |
| من غير سكرابينج، بس تحمّل ملفات جديدة حطّيتها في `data\` | `.\update.cmd --skip-scrape` |
| تعيد بناء الطبقات حتى لو مفيش جديد | `.\update.cmd --rebuild` |

### 3.5) صفحة الأداء

كل `update.cmd` بيسجّل زمن كل مرحلة والـ CPU والـ RAM والـ threads في SQL، وآخر صفحة في Power BI (**Performance**) بتعرضهم. أول صفحة (**Cover**) فيها لوجوهات الشركاء والمواقع. كل اللوجوهات (المواقع الأربعة والأدوات الستة) موجودة في `powerbi\_builder\assets_src\logos\`. لو عايز تبدّل أي لوجو بنسخة أحسن: حط الملف بنفس الاسم (`wuzzuf.png` وغيره)، اقفل Power BI، وشغّل **`powerbi\add_logos.cmd`**، وافتح الملف تاني. الخلفية بتاخد ألوانها من اللوجوهات.

### 4) لو حاجة مش شغّالة

```powershell
.\check.cmd
```

بيعرض قايمة بالأخضر والأحمر: Python والمكتبات، MinIO، SQL Server، الداتا، ملف Power BI، ومعاه الحل لكل حاجة ناقصة. (بيتفحص بس، مش بيغيّر حاجة.)

| المشكلة | الحل |
|---|---|
| `Python was not found` | نزّل Python وعلّم **Add to PATH**، وافتح PowerShell جديد |
| `Docker is not installed or not started` | شغّل Docker Desktop، استنى الأيقونة تبقى خضرا، وكرّر `.\setup.cmd` |
| `could not connect to SQL Server` | شغّل خدمة SQL Server (Services > SQL Server > Start) أو اكتب اسم الـ instance في `.env` مثل `SQLSERVER_SERVER=localhost\SQLEXPRESS` |
| `no Microsoft ODBC driver` | نزّل **ODBC Driver 18 for SQL Server** من https://aka.ms/downloadmsodbcsql وكرّر |
| MinIO رفض اليوزر/الباسورد | اقرا الرسالة: لو عندك MinIO قديم اكتب بياناته في `.env`، أو `docker compose down -v` وكرّر |
| Power BI مش قادر يتصل | **Transform data > Edit parameters**: `ServerName` و`DatabaseName` |
| Power BI فاضي بعد الفتح | طبيعي: **Home > Refresh** |

### 5) شغل الفريق

- **كل واحد عنده قاعدة بياناته وMinIO على جهازه** وملف `.env` الخاص به. ماتبعتش `.env` لحد أبدًا (فيه مفاتيحك)، ولا تحط مفاتيح في أي ملف تاني.
- لتبعت المشروع لحد: شغّل **`.\share.cmd`**. بيعمل zip واحد جاهز من غير `.env` ولا `.venv` ولا ملفات جهازك، وبيفحص إن مفيش أي مفتاح اتسرّب جواه.
- لما حد يسكرب داتا جديدة ويحب الباقي ياخدها: يبعتوا ملفات `data\*.json` الجديدة بس، والتاني يحطها في فولدر `data\` عنده ويكتب `.\update.cmd --skip-scrape` ثم Refresh.
- مفتاح **Jooble** (`JOOBLE_API_KEY`) و**Apify** (`APIFY_TOKEN`) اختياريين، ومكانهم الوحيد ملف `.env`. من غيرهم `update.cmd` بيتخطّى الموقع ده ويكمّل.

---

## In English

**Prerequisites (once):** Python 3.12 or 3.13 (tick *Add python.exe to PATH*), Docker Desktop (runs MinIO), SQL Server (Express is enough) with
*ODBC Driver 18 for SQL Server* (https://aka.ms/downloadmsodbcsql), Google Chrome, Power BI Desktop (latest).

**First run**

1. Unzip into a short path with English letters, for example `D:\DEPI\jobmarket`.
2. Open PowerShell in that folder and run `.\setup.cmd`. It creates `.venv`, installs the packages, creates `.env` with a random MinIO password, starts MinIO
   with Docker, finds your SQL Server, creates the `JobMarketDW` database, loads every file of `data\` through bronze > silver > gold into SQL Server, and points the
   Power BI project at your server. It is safe to run again.
3. Open `powerbi\JobMarket.pbip` in Power BI Desktop, **Home > Refresh**, choose *Windows* credentials, *Connect*.

**Fresh data any time:** `.\update.cmd`, then **Home > Refresh** in Power BI. Options: `--sources wuzzuf,jooble,forasna`, `--with-bayt`, `--broad`, `--skip-scrape`,
`--scrape-only`, `--rebuild`. One failing site never stops the others; Ctrl+C once keeps what was scraped and carries on with loading it.

**Something wrong?** `.\check.cmd` lists what is ready and what is missing, with the fix. **Send the project to a teammate:** `.\share.cmd` (a zip without your `.env`).

Everything about the Power BI file (pages, model, troubleshooting, what was verified) is in `powerbi\README_POWERBI.md`.
The pipeline itself (layers, rules, big-dataset runs, SQL notes) is in `README.md`.

---

## What is in this folder

| Path | What |
|---|---|
| `setup.cmd`, `update.cmd`, `check.cmd`, `share.cmd` | The four commands you need |
| `powerbi\JobMarket.pbip` | The Power BI report (open this) |
| `powerbi\README_POWERBI.md` | Power BI guide and troubleshooting |
| `powerbi\_builder\` | Code that generates the report (optional) |
| `data\` | Raw scraped files (JSON). `ingest_dates.json` says on which day the old undated files were scraped |
| `src\` | The pipeline: scrapers, bronze > silver > gold, SQL loader, setup / update tools |
| `sql\create_warehouse.sql` | The warehouse tables (created by `setup.cmd`) |
| `docker-compose.yml` | MinIO (started by `setup.cmd`) |
| `airflow\` | Optional: run `update` every night with Apache Airflow (see `airflow\README.md`) |
| `.env.example` | Settings template. `.env` is created from it and is **never** shared |
| `tests\` | `pytest -q` (needs `pip install -r requirements-dev.txt`) |
