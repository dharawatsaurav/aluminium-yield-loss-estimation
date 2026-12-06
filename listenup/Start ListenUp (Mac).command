#!/bin/bash
cd "$(dirname "$0")"
if [ ! -f data/.installed ]; then
  echo "Installing ListenUp requirements - first run only..."
  python3 -m pip install -r requirements.txt || { echo "Install failed. Is Python installed?"; read -r; exit 1; }
  mkdir -p data && touch data/.installed
fi
echo "Starting ListenUp... keep this window open while listening."
python3 main.py
