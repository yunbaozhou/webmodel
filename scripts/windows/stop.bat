@echo off
rem Stop the webmodel service and the demo site started by install-and-start.bat.
setlocal EnableExtensions
cd /d "%~dp0..\.."
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" goto notinstalled
".venv\Scripts\python.exe" -m webmodel local stop
goto end
:notinstalled
echo webmodel is not installed in this folder yet. Run install-and-start.bat first.
:end
if not defined WM_NO_PAUSE pause
