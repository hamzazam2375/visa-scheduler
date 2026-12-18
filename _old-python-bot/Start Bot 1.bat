@echo off
rem Double-click to open the bot window for browser 1 (uses config.yaml).
cd /d "%~dp0"
if exist "%~dp0venv\Scripts\pythonw.exe" (
    start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0gui.py"
) else (
    start "" pyw -3 "%~dp0gui.py"
)
