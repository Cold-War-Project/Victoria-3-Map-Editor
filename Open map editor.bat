@echo off
rem Opens the Victoria 3 map editor in your web browser.
rem Keep this black window open while you use it. It closes by itself about
rem 20 seconds after you close the editor's browser tab.
cd /d "%~dp0"
python map.py serve --auto-stop
if errorlevel 1 pause
