@echo off
rem ============================================================
rem  Team Task Manager - one-command launcher for Windows
rem  Serves on http://localhost:5005  (set PORT to change)
rem ============================================================
chcp 65001 >nul
setlocal EnableExtensions
set PYTHONUTF8=1
if "%PORT%"=="" set PORT=5005
cd /d "%~dp0"

rem --- Find a Python 3 launcher: py -3 first, then python ---
set "PYCMD="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
    python --version >nul 2>nul
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
    echo [ERROR] Python 3 was not found. Install it from https://python.org
    echo         and check "Add python.exe to PATH" during install.
    pause
    exit /b 1
)

rem --- Skip pip if Flask is already installed (works offline) ---
%PYCMD% -c "import flask" >nul 2>nul
if errorlevel 1 (
    echo [1/2] Installing dependencies...
    %PYCMD% -m pip install -r requirements.txt --quiet --disable-pip-version-check
    if errorlevel 1 (
        echo [ERROR] pip install failed. Check your internet connection once,
        echo         or pre-install: %PYCMD% -m pip install Flask
        pause
        exit /b 1
    )
) else (
    echo [1/2] Dependencies already installed - skipping pip.
)

echo [2/2] Starting server on http://localhost:%PORT%
echo       Admin login: admin / abcd/1234   (change it after first login!)
echo       Press Ctrl+C to stop.
%PYCMD% app.py
pause
