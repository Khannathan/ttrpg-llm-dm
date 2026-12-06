@echo off
rem Command line tools, e.g.:  cli check   |   cli generate "a drowned empire" --size small   |   cli list
setlocal
cd /d "%~dp0"
call "%~dp0scripts\setup.bat" >nul || exit /b 1
cd backend
"%~dp0.venv\Scripts\python.exe" -m app.cli %*
