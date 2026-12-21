@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is not installed. Install it with: winget install Python.Python.3.12 & pause & exit /b 1)
python hub.py
pause
