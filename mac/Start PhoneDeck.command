#!/bin/bash
# Double-click this file to start PhoneDeck.
cd "$(dirname "$0")"
clear
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import venv" >/dev/null 2>&1; then
  echo "Python isn't set up yet. A window will ask to install Apple's developer tools."
  echo "Click Install, wait for it to finish, then double-click this file again."
  xcode-select --install 2>/dev/null
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting things up (about a minute)..."
  python3 -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt || {
    echo "Setup failed. Check your internet connection and try again."; rm -rf .venv
    read -n 1 -s -r -p "Press any key to close..."; exit 1; }
fi
exec .venv/bin/python server.py
