@echo off
rem One-time setup of this project on a new PC.  Double-click it, or in PowerShell type:   .\setup.cmd
rem Safe to run again at any time. Add --check to only look (same as check.cmd).
setlocal
cd /d "%~dp0"
set "OPENBLAS_NUM_THREADS=1"
set "PYTHONIOENCODING=utf-8"
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY goto :nopython
%PY% src\bootstrap.py %*
set "RC=%ERRORLEVEL%"
goto :done

:nopython
echo.
echo Python was not found on this PC.
echo Install Python 3.12 or 3.13 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
echo Then run setup.cmd again.
set "RC=1"

:done
echo.
if not defined JOBMARKET_NO_PAUSE pause
exit /b %RC%
