@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" start.py %*
) else (
    py -3.11 -V >nul 2>&1
    if errorlevel 1 (
        python start.py %*
    ) else (
        py -3.11 start.py %*
    )
)
if errorlevel 1 (
    echo PageVox could not start. Check the message above.
    pause
    exit /b 1
)
