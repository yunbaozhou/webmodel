@echo off
rem Full test run (unit + integration, about 5 minutes). Uses its own ports and a temporary data directory:
rem a running webmodel service and its data are not touched. The output is also written to test-report.log.
setlocal EnableExtensions
cd /d "%~dp0..\.."
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" goto notinstalled
".venv\Scripts\python.exe" tests\run_all.py --report test-report.log
set "RC=%ERRORLEVEL%"
echo.
echo == finished with exit code %RC% (0 = all passed). Full output: test-report.log
if not defined WM_NO_PAUSE pause
exit /b %RC%
:notinstalled
echo webmodel is not installed in this folder yet. Run install-and-start.bat first.
if not defined WM_NO_PAUSE pause
exit /b 1
