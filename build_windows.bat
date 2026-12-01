@echo off
rem Build ac50b.exe (console) and ac50b-silent.exe (no console window) on Windows.
rem Requires Python 3.11+ installed (the "py" launcher from python.org).
rem Output: dist\ac50b.exe and dist\ac50b-silent.exe, which need no Python on the target PC.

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
.venv-build\Scripts\python.exe -m PyInstaller --noconfirm ac50b.spec
if errorlevel 1 goto :fail

echo.
echo Done. Executables are in:
echo   %cd%\dist\ac50b.exe          (console window)
echo   %cd%\dist\ac50b-silent.exe   (no console window)
endlocal
exit /b 0

:fail
echo.
echo Build failed. Read the messages above.
endlocal
exit /b 1
