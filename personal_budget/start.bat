@echo off
setlocal EnableExtensions
cd /d "%~dp0" || exit /b 1
chcp 65001 >nul
set "PYTHONUTF8=1"
REM Avoid permission errors in the global per-user pip cache.
set "PIP_NO_CACHE_DIR=1"
set "VENV_PY=%CD%\.venv\Scripts\python.exe"
set "WINGET_PY=%LocalAppData%\Programs\Python\Python313\python.exe"

echo.
echo ============================================================
echo   KOPILKA - SISTEMA PLANIROVANIYA I KONTROLYA BYUDZHETA
echo ============================================================
echo.
echo First launch may take a few minutes: the script checks Python,
echo creates an isolated environment and installs required packages.
echo On later launches it starts much faster.
echo.

if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import sys; assert sys.version_info >= (3, 12)" >nul 2>nul
    if not errorlevel 1 goto dependencies
    echo Existing virtual environment uses an older Python version. Recreating it...
    rmdir /s /q ".venv"
)

call :find_python
if not errorlevel 1 goto create_venv

where winget.exe >nul 2>nul
if errorlevel 1 (
    echo Python 3.12 or newer was not found and WinGet is unavailable.
    echo Install Python 3.12+ from https://www.python.org/downloads/windows/
    echo During installation enable: Add python.exe to PATH.
    goto failed
)

echo Python 3.12+ was not found. Installing Python 3.13 for the current user...
winget install --id Python.Python.3.13 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
if errorlevel 1 goto failed
call :find_python
if errorlevel 1 (
    echo Python installation completed, but the interpreter could not be located.
    echo Close this window and double-click start.bat again.
    goto failed
)

:create_venv
echo.
echo [1/4] Creating virtual environment...
"%SYSTEM_PY%" %PY_ARGS% -m venv .venv
if errorlevel 1 goto failed

:dependencies
echo.
echo [2/4] Checking pip...
"%VENV_PY%" -m pip --version >nul 2>nul
if errorlevel 1 (
    "%VENV_PY%" -m ensurepip --upgrade
    if errorlevel 1 goto failed
)

if exist ".venv\.requirements-installed" goto demo_data
echo.
echo [3/4] Installing project dependencies...
"%VENV_PY%" -m pip --disable-pip-version-check --no-cache-dir install -r requirements.txt
if errorlevel 1 goto failed
"%VENV_PY%" -m pip --disable-pip-version-check check
if errorlevel 1 goto failed
echo ready>".venv\.requirements-installed"

:demo_data
echo.
echo [4/4] Preparing sample data...
"%VENV_PY%" seed_demo.py
if errorlevel 1 goto failed

echo.
echo Starting the application. Your browser will open automatically.
echo Keep this window open while you use the site.
echo To stop the application, press Ctrl+C in this window.
echo.
"%VENV_PY%" run.py %*
if errorlevel 1 goto failed
exit /b 0

:find_python
set "SYSTEM_PY=%WINGET_PY%"
set "PY_ARGS="
if exist "%SYSTEM_PY%" (
    "%SYSTEM_PY%" -c "import sys; assert sys.version_info >= (3, 12)" >nul 2>nul
    if not errorlevel 1 exit /b 0
)
set "SYSTEM_PY=py.exe"
set "PY_ARGS=-3"
"%SYSTEM_PY%" %PY_ARGS% -c "import sys; assert sys.version_info >= (3, 12)" >nul 2>nul
if not errorlevel 1 exit /b 0
set "PY_ARGS="
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /v /i "WindowsApps"') do (
    "%%P" -c "import sys; assert sys.version_info >= (3, 12)" >nul 2>nul
    if not errorlevel 1 (
        set "SYSTEM_PY=%%P"
        exit /b 0
    )
)
exit /b 1

:failed
echo.
echo ============================================================
echo Startup failed. Read the error message above.
echo ============================================================
pause
exit /b 1
