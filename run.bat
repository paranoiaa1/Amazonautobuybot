@echo off
REM ===================================================================
REM  AmazonAutoBuyBot launcher
REM  Double-click this file to run the bot. It sets everything up the
REM  first time (virtual environment + dependencies) and then starts.
REM ===================================================================
setlocal
cd /d "%~dp0"

REM --- locate Python ---------------------------------------------------
set "PY="
where py >nul 2>&1 && set "PY=py"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python was not found. Install it from https://www.python.org/downloads/
    echo Be sure to tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)

REM --- create the virtual environment on first run ---------------------
if not exist ".venv\Scripts\python.exe" (
    echo Setting up for the first time. This may take a minute...
    %PY% -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

REM --- run -------------------------------------------------------------
".venv\Scripts\python.exe" main.py
echo.
echo Bot has stopped.
pause
endlocal
