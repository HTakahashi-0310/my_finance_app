@echo off
setlocal

cd /d "%~dp0"

if not defined FINANCE_HOST (
    set "FINANCE_HOST=0.0.0.0"
)
if not defined FINANCE_PORT (
    set "FINANCE_PORT=8080"
)

echo [INFO] LAN mode: listening on %FINANCE_HOST%:%FINANCE_PORT%
echo [INFO] From other devices open: http://^<IP address of this PC^>:%FINANCE_PORT%
echo [WARN] There is NO authentication. Use only on a trusted home LAN.
echo [WARN] Never open a port on the router (no port forwarding).
echo.

call "%~dp0run.bat"
set "EXITCODE=%errorlevel%"

endlocal & exit /b %EXITCODE%
