@echo off
rem Starts the TTRPG LLM DM server. First run sets up a Python environment (needs Python 3.11+).
setlocal
cd /d "%~dp0"
call "%~dp0scripts\setup.bat" || goto :end
echo.
echo Starting the game server at http://127.0.0.1:8000  (close this window to stop it)
echo Make sure LM Studio is open with its local server started.
start "" "http://127.0.0.1:8000/docs"
cd backend
"%~dp0.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
:end
pause
