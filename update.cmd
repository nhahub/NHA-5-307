@echo off
rem Get fresh jobs: scrape the sites, load them, rebuild the warehouse.  Then press Refresh in Power BI.
rem Double-click it, or in PowerShell type:   .\update.cmd      Options:  .\update.cmd --sources wuzzuf,forasna   (see README)
setlocal
cd /d "%~dp0"
set "OPENBLAS_NUM_THREADS=1"
set "PYTHONIOENCODING=utf-8"
if not exist ".venv\Scripts\python.exe" goto :nosetup
".venv\Scripts\python.exe" src\update_all.py %*
set "RC=%ERRORLEVEL%"
goto :done

:nosetup
echo.
echo This project is not set up on this PC yet. Run setup.cmd first.
set "RC=1"

:done
echo.
if not defined JOBMARKET_NO_PAUSE pause
exit /b %RC%
