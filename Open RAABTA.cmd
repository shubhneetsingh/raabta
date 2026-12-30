@echo off
rem Double-click: opens RAABTA in your browser, signed in.
cd /d "%~dp0"
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul || (echo RAABTA needs Python 3.11 or newer. Install it from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)
python -B owner.py app
if errorlevel 1 pause
