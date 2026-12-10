@echo off
rem webmodel on Windows: install (first run) and start. Safe to run again: finished steps are skipped.
rem Double-click this file. Manual: docs folder, file "Windows" + install manual (.md).
setlocal EnableExtensions
cd /d "%~dp0.."
set "PYTHONUTF8=1"
echo == webmodel install / start in "%CD%"

if exist ".venv\Scripts\python.exe" goto deps

rem ---- 1. Python environment in .venv
rem An installed Python 3.10+ is used if there is one. Otherwise "uv" is installed for the current user (no
rem administrator rights needed); it downloads a private Python 3.12 for this folder.
set "PYCMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3"
if defined PYCMD goto venv_python
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=python"
if defined PYCMD goto venv_python
goto venv_uv

:venv_python
echo == creating the Python environment (.venv)
%PYCMD% -m venv .venv
if errorlevel 1 goto fail
goto deps

:venv_uv
set "UV="
where uv >nul 2>&1
if not errorlevel 1 set "UV=uv"
if defined UV goto uv_make
if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if defined UV goto uv_make
echo == Python 3.10+ was not found. Installing uv, which downloads Python 3.12 for this folder
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if errorlevel 1 goto fail
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not exist "%UV%" goto fail

:uv_make
echo == creating the Python 3.12 environment (.venv)
"%UV%" venv --python 3.12 --seed .venv
if errorlevel 1 goto fail

:deps
rem ---- 2. dependencies (quick when they are already installed)
echo == installing dependencies (the first run takes a few minutes)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -e ".[test]"
if errorlevel 1 goto fail

rem ---- 3. browser check, users and keys.txt on the first run, start the service, open the admin console
".venv\Scripts\python.exe" -m webmodel local start %*
set "RC=%ERRORLEVEL%"
if not defined WM_NO_PAUSE pause
exit /b %RC%

:fail
echo.
echo == FAILED. Read the messages above; the Windows install manual in the docs folder lists common causes.
if not defined WM_NO_PAUSE pause
exit /b 1
