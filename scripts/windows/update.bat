@echo off
rem Update this folder to the latest version on GitHub, then restart the service.
rem Your data (wm_data), keys.txt and config.env are not touched.
setlocal EnableExtensions
cd /d "%~dp0..\.."
git rev-parse --git-dir >nul 2>&1
if errorlevel 1 goto nogit
for /f "delims=" %%i in ('git status --porcelain --untracked-files^=no') do goto dirty
echo == pulling the latest version from GitHub
git pull --ff-only
if errorlevel 1 goto failed
call "%~dp0install-and-start.bat" %*
exit /b %ERRORLEVEL%

:nogit
echo This folder was not obtained with git, so it cannot update itself. Download the new version and copy
echo wm_data, keys.txt and config.env into it.
goto end
:dirty
echo Some files were changed on this machine, so nothing was updated (your changes would be overwritten):
git status --short --untracked-files=no
goto end
:failed
echo == Update failed. No file was changed.
:end
if not defined WM_NO_PAUSE pause
exit /b 1
