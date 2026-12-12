@echo off
cd /d "%~dp0"
if not exist .env copy .env.example .env
set "PY=python"
py -3.12 -V >nul 2>&1
if not errorlevel 1 set "PY=py -3.12"
%PY% -c "import sys; assert sys.version_info >= (3,12)"
if errorlevel 1 goto fail
%PY% -m pip install -r requirements.txt
if errorlevel 1 goto fail
%PY% https_test.py
:stop
pause
exit /b
:fail
echo Install Python 3.12 with pip and check your internet connection.
pause
exit /b 1
