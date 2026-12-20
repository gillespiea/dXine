@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title dXine Tax Document Sorter v4
echo Save any open work first. This launcher never force-closes applications.
echo Python 3.10 or newer is required. Internet access is needed on first run.
where py >nul 2>nul
if not errorlevel 1 (
    set "PY=py -3"
) else (
    where python >nul 2>nul
    if errorlevel 1 goto :missing
    set "PY=python"
)
%PY% -c "import sys; assert sys.version_info >= (3,10)" || goto :missing
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv ".venv" || goto :failed
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :failed
echo.
echo Close any PDF viewers or Outlook windows holding files before processing.
choice /C YN /N /M "Request normal window closure for classic Outlook and Adobe PDF viewers? [Y/N] "
if errorlevel 2 goto :run
powershell -NoProfile -Command "Get-Process OUTLOOK,Acrobat,AcroRd32 -ErrorAction SilentlyContinue | Where-Object MainWindowHandle | ForEach-Object { [void]$_.CloseMainWindow() }"
echo Complete any save prompts before continuing. Locked files will be reported, not forced closed.
pause
:run
".venv\Scripts\python.exe" tax_sorter.py
set "RC=%ERRORLEVEL%"
echo Exit code: %RC%
pause
exit /b %RC%
:missing
echo Python 3.10 or newer not detected. Install from https://www.python.org/downloads/windows/ then rerun.
pause
exit /b 1
:failed
echo Dependency installation failed. Check internet access and Python installation.
pause
exit /b 1
