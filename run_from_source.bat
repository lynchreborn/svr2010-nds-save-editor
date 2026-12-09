@echo off
rem Runs the editor from the source code (no build needed). Checks for Python 3.9+ (3.13 recommended)
rem and offers to install Python 3.13 if it's missing.
setlocal
cd /d "%~dp0"
call :findpython
if not defined PY goto nopython
%PY% -c "import tkinter" >nul 2>nul || goto notk
%PY% main.py %*
if errorlevel 1 pause
exit /b

:findpython
set "PY="
py -3.13 -c "import sys" >nul 2>nul && set "PY=py -3.13" && exit /b
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=py -3" && exit /b
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=python" && exit /b
exit /b

:nopython
echo.
echo  Python 3.9 or newer wasn't found. The editor is tested with Python 3.13.
echo  (The released .exe doesn't need Python - this is only for running from source.)
echo.
echo    [W] Install Python 3.13 with winget (Windows 10/11, needs internet)
echo    [B] Open the Python 3.13 download page in your browser
echo    [C] Cancel
choice /c WBC /n /m "  Choose W, B or C: "
if errorlevel 3 exit /b 1
if errorlevel 2 (
    start "" "https://www.python.org/downloads/release/python-3130/"
    echo  Install it with "Add python.exe to PATH" ticked, then run this file again.
    pause
    exit /b 1
)
winget install -e --id Python.Python.3.13 --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
    echo  winget couldn't install it. Use the download page instead: https://www.python.org/downloads/
    pause
    exit /b 1
)
echo  Python 3.13 installed. Close this window and run this file again.
pause
exit /b 0

:notk
echo  Your Python has no Tkinter. Reinstall Python from python.org and keep "tcl/tk and IDLE" ticked.
pause
exit /b 1
