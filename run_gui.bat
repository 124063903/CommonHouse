@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main_gui.py
) else (
    python main_gui.py
)
if errorlevel 1 pause
endlocal
