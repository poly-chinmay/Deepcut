@echo off
rem Starts the Deepcut server on Windows.
cd /d "%~dp0"
set "CHECK=import sys; sys.exit(sys.version_info < (3, 9))"
set "PY=py -3"
%PY% -c "%CHECK%" >nul 2>nul && goto run
set "PY=python"
%PY% -c "%CHECK%" >nul 2>nul && goto run
echo Deepcut needs Python 3.9 or newer. Install it from https://www.python.org/downloads/ and run this again.
pause
exit /b 1
:run
%PY% server\server.py
pause
