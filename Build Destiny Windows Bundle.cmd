@echo off
cd /d "%~dp0"
py -3 "%~dp0build_windows_bundle.py"
pause
