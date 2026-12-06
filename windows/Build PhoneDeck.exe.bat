@echo off
rem Double-click to build ..\PhoneDeck.exe: one file to share. Double-clicking it runs PhoneDeck, nothing to install.
cd /d "%~dp0"
title Building PhoneDeck.exe
chcp 65001 >nul

set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

if exist ".venv\Scripts\python.exe" goto build
echo Setting up Python packages. This takes about a minute...
%PY% -m venv .venv
if errorlevel 1 goto failed

:build
echo Installing what's needed to build...
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt pyinstaller
if errorlevel 1 goto failed
echo Building PhoneDeck.exe...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --name PhoneDeck ^
  --distpath .. --workpath "%TEMP%\phonedeck-build" --specpath "%TEMP%\phonedeck-build" ^
  --icon "%CD%\phonedeck.ico" --add-data "%CD%\..\web;web" --add-data "%CD%\config.json;." ^
  --collect-submodules screen_brightness_control --collect-submodules pycaw server.py
if errorlevel 1 goto failed
echo.
echo Done: PhoneDeck.exe is in the PhoneDeck folder
if not defined CI explorer ..
if not defined CI pause
exit /b 0

:nopython
echo Python isn't installed yet. It's only needed to BUILD the exe, not to run it.
echo Opening the download page: install it, tick "Add python.exe to PATH",
echo then double-click this file again.
start "" "https://www.python.org/downloads/windows/"
if not defined CI pause
exit /b 1

:failed
echo Build failed. Check your internet connection and try again.
if not defined CI pause
exit /b 1
