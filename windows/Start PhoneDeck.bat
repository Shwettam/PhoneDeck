@echo off
rem Double-click this file to start PhoneDeck.
cd /d "%~dp0"
title PhoneDeck
chcp 65001 >nul

set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

if exist ".venv\Scripts\python.exe" goto run
echo First run: setting things up. This takes about a minute...
%PY% -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
if errorlevel 1 goto failed

:run
".venv\Scripts\python.exe" server.py
echo.
echo PhoneDeck stopped.
pause
exit /b 0

:nopython
echo Python isn't installed yet.
echo Opening the download page: install it, tick "Add python.exe to PATH",
echo then double-click this file again.
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:failed
echo Setup failed. Check your internet connection and try again.
if exist ".venv" rmdir /s /q ".venv"
pause
exit /b 1
