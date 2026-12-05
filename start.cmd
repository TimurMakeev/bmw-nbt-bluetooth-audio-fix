@echo off
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python bootstrap.py %*
) else (
    py -3 bootstrap.py %*
)
exit /b %errorlevel%
