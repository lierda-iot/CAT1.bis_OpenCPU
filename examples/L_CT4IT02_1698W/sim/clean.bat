@echo off
rem Remove host build products of the simulator.
setlocal
cd /d "%~dp0"
python tools\build.py --clean
exit /b %ERRORLEVEL%
