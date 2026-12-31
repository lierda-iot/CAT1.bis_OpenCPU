@echo off
setlocal
chcp 65001 >nul
title LSDK Release Board (127.0.0.1)
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "PY_CMD="
set "PACK=%~dp0"

pushd "%PACK%..\..\..\.." >nul 2>nul
if errorlevel 1 goto :bad_root

where python >nul 2>nul
if errorlevel 1 goto :try_py
set "PY_CMD=python"
goto :have_python

:try_py
where py >nul 2>nul
if errorlevel 1 goto :no_python
set "PY_CMD=py -3"

:have_python
%PY_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto :old_python

echo ============================================================
echo   LSDK Release Board - local only (127.0.0.1)
echo   Select STATE, save policy, then generate the offline bundle.
echo   Keep this window open. Press Ctrl+C or close it to stop.
echo ============================================================
%PY_CMD% -B "%PACK%releasectl.py" serve --open %*
set "RC=%ERRORLEVEL%"
popd
if "%RC%"=="0" exit /b 0
if defined RELEASE_BOARD_NO_PAUSE exit /b %RC%
pause
exit /b %RC%

:no_python
echo [ERROR] Python 3.10+ not found. / 未找到 Python 3.10+。
echo         Prepare Python per the repository docs, then retry.
goto :fail

:old_python
echo [ERROR] Python 3.10 or newer is required. / 需要 Python 3.10 或更新版本。
goto :fail

:bad_root
echo [ERROR] Cannot enter the SDK root from this launcher.
pause
exit /b 2

:fail
popd
if not defined RELEASE_BOARD_NO_PAUSE pause
exit /b 2
