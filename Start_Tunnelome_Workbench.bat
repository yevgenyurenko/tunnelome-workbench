@echo off
setlocal EnableExtensions
rem Tunnelome Workbench v0.1.0-alpha.3 - Windows launcher
rem Usage:  Start_Tunnelome_Workbench.bat [tunnelome_gui options, e.g. --port 8010]
rem         Start_Tunnelome_Workbench.bat --cyp3a4-root C:\path\to\authorized_fixtures
rem Set TUNNELOME_NO_BROWSER=1 to skip automatic browser opening.

cd /d "%~dp0"

set "PYEXE="
set "PYLAUNCHER="

if exist "%~dp0runtime\python\python.exe" (
  set "PYEXE=%~dp0runtime\python\python.exe"
  goto :launch
)

where py >nul 2>nul
if not errorlevel 1 (
  for %%V in (3.14 3.13 3.12 3.11 3) do (
    if not defined PYEXE (
      py -%%V -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
      if not errorlevel 1 (
        set "PYEXE=py"
        set "PYLAUNCHER=-%%V"
      )
    )
  )
)

if not defined PYEXE (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
  )
)

if not defined PYEXE (
  echo.
  echo Tunnelome Workbench needs Python 3.11 or newer for Windows ^(64-bit^).
  echo The bundled runtime\python folder was not found and no suitable system Python is available.
  echo Install Python 3.11+ from https://www.python.org/downloads/ ^(enable "Add python.exe to PATH"^)
  echo or extract the complete demonstrator ZIP including its runtime\ folder.
  echo.
  pause
  exit /b 1
)

:launch
echo Starting Tunnelome Workbench with: "%PYEXE%" %PYLAUNCHER%
echo Press Ctrl+C or close this window to stop the local server.
if "%TUNNELOME_NO_BROWSER%"=="1" goto :launch_headless
"%PYEXE%" %PYLAUNCHER% -m tunnelome_gui --open-browser %*
set "RC=%ERRORLEVEL%"
goto :done

:launch_headless
"%PYEXE%" %PYLAUNCHER% -m tunnelome_gui %*
set "RC=%ERRORLEVEL%"

:done
if not "%RC%"=="0" (
  echo.
  echo Tunnelome Workbench exited with code %RC%.
  echo See docs\TROUBLESHOOTING.md for common causes ^(for example, port 8000 already in use^).
  echo.
  pause
)
exit /b %RC%
