@echo off
chcp 65001 >nul
cd /d "%~dp0"
title KRX Alert
set "PY=runtime\tools\python.exe"
if exist "%PY%" goto run
py -3 -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>&1
if not errorlevel 1 (
  set "PY=py -3"
  goto run
)
echo Downloading official Python runtime from nuget.org (15MB, first run only)...
curl.exe -fL -o python.zip "https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg"
if errorlevel 1 goto fail
certutil -hashfile python.zip SHA256 | findstr /i "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5" >nul
if errorlevel 1 goto fail
if not exist runtime mkdir runtime
tar.exe -xf python.zip -C runtime
if errorlevel 1 goto fail
del python.zip
:run
%PY% run.py
if errorlevel 1 pause
exit /b
:fail
if exist python.zip del python.zip
echo Download failed. Check the internet connection and run this file again.
pause
