@echo off
rem Builds dist\SvR2010SaveEditor\SvR2010SaveEditor.exe (+ lib\ and _internal\) and a zip for a release.
setlocal
cd /d "%~dp0"
set "PY="
py -3.13 -c "import sys" >nul 2>nul && set "PY=py -3.13"
if not defined PY py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
    echo Python 3.9+ not found. Run run_from_source.bat once - it offers to install Python 3.13.
    pause
    exit /b 1
)
echo Using: %PY%
%PY% -m pip install --upgrade -r requirements-build.txt || goto fail
echo.
echo Running tests (they skip themselves if tests\samples has no saves)...
%PY% -m unittest discover tests || goto fail
echo.
%PY% -m PyInstaller --noconfirm --clean SvR2010SaveEditor.spec || goto fail
for /f "delims=" %%v in ('%PY% -c "from svr_editor.version import APP_VERSION; print(APP_VERSION)"') do set VER=%%v
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\SvR2010SaveEditor' -DestinationPath 'dist\SvR2010SaveEditor-v%VER%-windows.zip'" || goto fail
echo.
echo Done:
echo   dist\SvR2010SaveEditor\SvR2010SaveEditor.exe
echo   dist\SvR2010SaveEditor-v%VER%-windows.zip   (upload this to a GitHub release)
pause
exit /b 0

:fail
echo.
echo BUILD FAILED - see the messages above.
pause
exit /b 1
