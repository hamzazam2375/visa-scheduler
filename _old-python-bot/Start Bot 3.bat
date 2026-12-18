@echo off
rem Double-click to open the bot window for browser 3 (uses config3.yaml).
cd /d "%~dp0"
if exist "%~dp0venv\Scripts\pythonw.exe" (
    start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0gui.py" --config config3.yaml
) else (
    start "" pyw -3 "%~dp0gui.py" --config config3.yaml
)
