@echo off
rem Put real logos on the Cover page: copy the logo files into _builder\assets_src\logos (see the README there), close Power BI, run this.
setlocal
cd /d "%~dp0"
set "PY="
if exist "..\.venv\Scripts\python.exe" set "PY=..\.venv\Scripts\python.exe"
if not defined PY (py -3 --version >nul 2>nul && set "PY=py -3")
if not defined PY (python --version >nul 2>nul && set "PY=python")
if not defined PY (echo Python was not found. Run setup.cmd in the project folder first. & pause & exit /b 1)
%PY% -m pip install --quiet --disable-pip-version-check pillow numpy
if errorlevel 1 (echo Could not install Pillow and numpy. & pause & exit /b 1)
%PY% _builder\apply_logos.py
pause
