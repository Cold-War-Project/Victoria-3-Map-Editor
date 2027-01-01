@echo off
setlocal
rem Opens the Victoria 3 Map Editor in your web browser.
rem Keep this window open while you work; it closes by itself shortly after you close the browser tab.
set "PYTHONUTF8=1"
cd /d "%~dp0"
python map.py serve --auto-stop %*
if errorlevel 1 pause
