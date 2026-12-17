@echo off
cd /d "%~dp0"
python -B demo.py
if errorlevel 1 pause
