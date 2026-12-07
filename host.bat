@echo off
rem Starts the game so friends on your Tailscale network can join. Needs Tailscale running.
setlocal
cd /d "%~dp0"
call "%~dp0scripts\setup.bat" || goto :end

set "TS_EXE=tailscale"
where tailscale >nul 2>nul || set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
set "TS_IP="
for /f "usebackq delims=" %%i in (`"%TS_EXE%" ip -4 2^>nul`) do if not defined TS_IP set "TS_IP=%%i"
if not defined TS_IP (
  echo.
  echo Tailscale isn't running, or isn't installed. Install it from https://tailscale.com/download,
  echo sign in, and run this again. To play alone, use start.bat instead.
  goto :end
)

set "TTRPG_SHARE_URL=http://%TS_IP%:8000"
echo.
echo Hosting the game.
echo   You:      http://127.0.0.1:8000
echo   Friends:  %TTRPG_SHARE_URL%   (they need to be on your Tailscale network)
echo.
echo Make an invite code in a world's Players tab and send it to a friend.
echo If Windows asks whether Python may use the network, allow it. Only this PC and
echo Tailscale addresses are let in, whatever you tick.
echo Close this window to stop the game. The world sleeps until you start it again.
echo.
start "" "http://127.0.0.1:8000/"
cd backend
"%~dp0.venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
:end
pause
