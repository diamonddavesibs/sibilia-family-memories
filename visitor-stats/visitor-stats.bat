@echo off
rem Run on DS-CAD. Fetches the private visitor stats page from DS-SERVER and opens it.
title sibilia.us visitor stats
set "PAGE=%TEMP%\sibilia-visitor-stats.html"
echo Getting the latest visitor stats. Type your Ubuntu password if asked.
scp.exe -q -P 2222 david@192.168.1.169:/var/lib/sibilia-stats/index.html "%PAGE%"
if errorlevel 1 (
  echo.
  echo Could not get the stats. Is this DS-CAD, and is the server on?
  pause
  exit /b 1
)
start "" "%PAGE%"
