@echo off
setlocal enabledelayedexpansion
rem ============================================================
rem  BookJudge dependency installer (ASCII only, safe under any code page)
rem  Installs what requirements.txt lists:
rem    PySide6 + PySide6-Fluent-Widgets  -> the Qt / Fluent UI
rem    zai-sdk                           -> optional online GLM review
rem ============================================================

cd /d "%~dp0"

set "PY="
where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY (
    echo.
    echo   [ERROR] Python was not found on this computer.
    echo   Please install Python 3.8+ and tick "Add Python to PATH".
    echo   Download: https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

echo.
echo   Installing dependencies from requirements.txt ...
echo   (PySide6 is large, about 100-200 MB; please wait)
echo.

%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo   [WARN] Install failed. Try a domestic mirror:
    echo     %PY% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    echo.
    pause
    exit /b 1
)

echo.
echo   Done. PySide6 + Fluent UI should now be available.
echo   You can close this window and double-click the launcher .bat next to this file.
echo.
pause
exit /b 0
