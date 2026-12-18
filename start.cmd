@echo off
setlocal
set PYTHONUTF8=1
cd /d "%~dp0" || goto incomplete
if not exist "app\bootstrap.py" goto incomplete
if not exist "app\autostart\manifest.json" goto incomplete
if exist ".venv\Scripts\python.exe" goto local
py -3 -V >nul 2>&1
if errorlevel 1 goto system
py -3 app\bootstrap.py %*
goto done

:local
".venv\Scripts\python.exe" app\bootstrap.py %*
goto done

:system
python -V >nul 2>&1
if errorlevel 1 goto missing
python app\bootstrap.py %*
goto done

:incomplete
echo Bluetooth Fix: extract the entire ZIP first, then open start.cmd in the extracted folder.
set "result=1"
goto failed

:missing
echo Bluetooth Fix: install Python 3.10 or newer from https://www.python.org/downloads/windows/
set "result=1"
goto failed

:done
set "result=%errorlevel%"
if "%result%"=="0" exit /b 0

:failed
echo Bluetooth Fix stopped with error %result%. Please save a screenshot of this window.
if "%~1"=="" pause
exit /b %result%
