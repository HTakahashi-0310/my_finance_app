@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment was not found.
    echo Create it first with:
    echo     py -3.13 -m venv .venv
    exit /b 1
)

if not defined FINANCE_DB_PATH (
    set "FINANCE_DB_PATH=%CD%\data\finance.db"
)

if not exist "data" (
    mkdir "data"
)

echo [INFO] Database: %FINANCE_DB_PATH%
echo [INFO] Applying database migrations...

".venv\Scripts\python.exe" -m alembic upgrade head
if errorlevel 1 (
    echo [ERROR] Database migration failed.
    exit /b 1
)

echo [INFO] Starting the application...
".venv\Scripts\python.exe" -m app.main

if errorlevel 1 (
    echo [ERROR] Application terminated with an error.
    exit /b 1
)

endlocal