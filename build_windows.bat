@echo off
rem Build bluetti-monitor.exe (console) and bluetti-monitor-silent.exe (no console window) on Windows.
rem Requires Python 3.11+ installed (the "py" launcher from python.org).
rem Output: dist\bluetti-monitor.exe and dist\bluetti-monitor-silent.exe, which need no Python on the target PC.

setlocal
cd /d "%~dp0"

if not exist .venv-build\Scripts\python.exe (
    echo Creating build environment in .venv-build ...
    py -3 -m venv .venv-build
    if errorlevel 1 goto :fail
)

echo Installing dependencies and PyInstaller ...
.venv-build\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :fail
.venv-build\Scripts\python.exe -m pip install -e ".[build]"
if errorlevel 1 goto :fail

echo Building executables ...
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm bluetti-monitor.spec
if errorlevel 1 goto :fail

echo.
echo Done. Executables are in:
echo   %cd%\dist\bluetti-monitor.exe          (console window)
echo   %cd%\dist\bluetti-monitor-silent.exe   (no console window)
endlocal
exit /b 0

:fail
echo.
echo Build failed. Read the messages above.
endlocal
exit /b 1
