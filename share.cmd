@echo off
rem Makes ONE zip of the project that is safe to send to a teammate. Your .env (keys and passwords) is NOT included.
rem Options:  .\share.cmd --no-data   (leave the big data files out)      .\share.cmd --out D:\temp\jobmarket.zip
setlocal
cd /d "%~dp0"
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY set "PY=python"
%PY% src\make_share_zip.py %*
set "RC=%ERRORLEVEL%"
echo.
if not defined JOBMARKET_NO_PAUSE pause
exit /b %RC%
