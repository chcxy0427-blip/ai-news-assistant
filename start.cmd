@echo off
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (py bootstrap.py) else (python bootstrap.py)
if errorlevel 1 pause
