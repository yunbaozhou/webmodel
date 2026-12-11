@echo off
rem Demo with the operator key from keys.txt: sign in, open an order, ask for a refund (stops at the approval).
rem The service must be running (install-and-start.bat).
setlocal EnableExtensions
cd /d "%~dp0..\.."
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" goto notinstalled
".venv\Scripts\python.exe" examples\quick_demo.py
goto end
:notinstalled
echo webmodel is not installed in this folder yet. Run install-and-start.bat first.
:end
if not defined WM_NO_PAUSE pause
