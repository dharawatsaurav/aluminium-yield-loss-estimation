@echo off
title ListenUp
cd /d "%~dp0"
if not exist "data\.installed" (
  echo Installing ListenUp requirements - first run only...
  py -m pip install -r requirements.txt || (echo. & echo Install failed. Is Python installed? & pause & exit /b 1)
  if not exist data mkdir data
  echo done> "data\.installed"
)
echo.
echo Starting ListenUp... keep this window open while listening. Close it to stop.
py main.py
pause
