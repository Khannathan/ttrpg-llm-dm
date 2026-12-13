@echo off
setlocal
cd /d "%~dp0"
call "%~dp0scripts\setup.bat" || goto :end
set "TTRPG_FAKE_LLM=1"
set "TTRPG_DATA_DIR=%~dp0data\vesperfall-demo"
echo Vesperfall preview on http://127.0.0.1:8014/ -- uses separate demo saves
cd backend
"%~dp0.venv\Scripts\python.exe" -m app.preview
:end
pause
