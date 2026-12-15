@echo off
rem Runs the web version of the save editor on this PC for testing (http://localhost:8000/web/).
setlocal
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3 isn't installed. Run run_from_source.bat once, it offers to install it.
  pause
  exit /b 1
)
%PY% web\serve_local.py %*
pause
