@echo off
rem Creates .venv and installs dependencies when requirements change.
setlocal
cd /d "%~dp0.."
set "PY=python"
where py >nul 2>nul
if %errorlevel%==0 set "PY=py -3"
if not exist ".venv\Scripts\python.exe" (
    %PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if errorlevel 1 (
        echo Python 3.11 or newer is needed. Get it from https://www.python.org/downloads/
        echo and tick "Add python.exe to PATH" during install.
        exit /b 1
    )
    echo Setting up Python environment...
    %PY% -m venv .venv || exit /b 1
)
fc /b "backend\requirements.txt" ".venv\installed-requirements.txt" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r backend\requirements.txt || exit /b 1
    copy /y "backend\requirements.txt" ".venv\installed-requirements.txt" >nul
)
exit /b 0
