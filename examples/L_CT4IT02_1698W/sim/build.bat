@echo off
rem Host build of the PC simulator.  The real work lives in tools\build.py so
rem that the same flags reach make, CI and this wrapper.  No make required.
setlocal
cd /d "%~dp0"
python tools\build.py %*
exit /b %ERRORLEVEL%
