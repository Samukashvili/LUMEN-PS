@echo off
setlocal EnableExtensions
rem LUMEN-PS: double-click to start. The first start sets everything up.
cd /d "%~dp0"
title LUMEN-PS
set "VENV=.venv"
set "PY=%VENV%\Scripts\python.exe"
set "STAMP=%VENV%\installed.txt"

rem A Python upgrade or a reset PC leaves an environment that no longer starts.
if exist "%VENV%" (
  "%PY%" -c "import sys" >nul 2>nul || (
    echo The Python environment no longer works. Making a new one...
    rmdir /s /q "%VENV%"
  )
)
if not exist "%PY%" call :create || goto :failed

rem Packages are installed again only when the list changes, so later starts work offline.
fc /b requirements.txt "%STAMP%" >nul 2>nul || (
  echo Installing packages. This takes a few minutes the first time...
  "%PY%" -m pip install --disable-pip-version-check --quiet -r requirements.txt || goto :failed
  copy /y requirements.txt "%STAMP%" >nul
)

if not exist ".lumen-ps\shortcuts-made" call :shortcuts

"%PY%" -m lumenps %*
if errorlevel 1 goto :failed
exit /b 0

:create
set "FIND="
for %%C in ("py -3" "python") do if not defined FIND (
  %%~C -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "FIND=%%~C"
)
if not defined FIND (
  echo Python 3.11 or newer was not found. Install it from python.org, then run this again.
  exit /b 1
)
echo Setting up Python...
%FIND% -m venv "%VENV%"
exit /b %errorlevel%

:shortcuts
rem Desktop and Start menu, once. Delete them freely; they are not made again.
if not exist ".lumen-ps" mkdir ".lumen-ps"
set "HERE=%~dp0"
powershell -NoProfile -Command "$s=New-Object -ComObject WScript.Shell; foreach($d in [Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs')){ $l=$s.CreateShortcut((Join-Path $d 'LUMEN-PS.lnk')); $l.TargetPath=$env:HERE+'run.bat'; $l.WorkingDirectory=$env:HERE; $l.IconLocation=$env:HERE+'lumenps\static\brand\favicon.ico'; $l.Description='Surface maps from a flatbed scanner'; $l.Save() }" >nul 2>nul
type nul > ".lumen-ps\shortcuts-made"
exit /b 0

:failed
echo.
echo LUMEN-PS stopped because of the problem above.
pause
exit /b 1
