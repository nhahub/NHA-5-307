@echo off
rem Shows what is ready and what is missing (Python packages, MinIO, SQL Server, data, Power BI). Changes nothing.
setlocal
cd /d "%~dp0"
set "OPENBLAS_NUM_THREADS=1"
set "PYTHONIOENCODING=utf-8"
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY set "PY=python"
%PY% src\bootstrap.py --check %*
set "RC=%ERRORLEVEL%"
echo.
if not defined JOBMARKET_NO_PAUSE pause
exit /b %RC%
