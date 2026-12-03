@echo off
setlocal enabledelayedexpansion
rem ============================================================
rem  BookJudge launcher (ASCII only, safe under any code page)
rem  Picks the single entry .py next to this launcher (skips any
rem  underscore-prefixed scratch files) and runs it with pythonw
rem  (no console window). Real code lives in bookjudge\ package.
rem
rem  The new UI is built on FluentQt, which needs Python 3.11-3.13.
rem  So instead of "whatever pythonw is on PATH" we probe a few
rem  candidates and pick the first one that can actually import it.
rem  NOTE: %~dp0 is expanded at runtime so Chinese folder names
rem  work; never put Chinese literals in this .bat (CP936 issue).
rem ============================================================

set "APP="
set "N=0"
for %%f in ("%~dp0*.py") do (
    set "FN=%%~nxf"
    if not "!FN:~0,1!"=="_" (
        set "APP=%%~ff"
        set /a N+=1
    )
)

if not "!N!"=="1" (
    echo.
    echo   [ERROR] Expected exactly one entry .py file next to this launcher, found !N!.
    echo   Please keep this launcher in the same folder as bookjudge\ .
    echo.
    pause
    exit /b 1
)

rem ---- find an interpreter that has FluentQt installed ----
set "PYW="

rem 1) a venv sitting next to this launcher
for %%d in ("%~dp0.venv" "%~dp0venv" "%~dp0.env") do (
    if not defined PYW if exist "%%~d\Scripts\pythonw.exe" (
        "%%~d\Scripts\python.exe" -c "import fluentqt" >nul 2>nul
        if not errorlevel 1 set "PYW=%%~d\Scripts\pythonw.exe"
    )
)

rem 2) the conda env used during development
if not defined PYW if exist "%USERPROFILE%\.conda\envs\shuping\pythonw.exe" (
    "%USERPROFILE%\.conda\envs\shuping\pythonw.exe" -c "import fluentqt" >nul 2>nul
    if not errorlevel 1 set "PYW=%USERPROFILE%\.conda\envs\shuping\pythonw.exe"
)

rem 3) any pythonw / python on PATH that can import FluentQt
for %%p in (pythonw.exe python.exe) do (
    if not defined PYW (
        for /f "delims=" %%i in ('where %%p 2^>nul') do (
            if not defined PYW (
                "%%i" -c "import fluentqt" >nul 2>nul
                if not errorlevel 1 set "PYW=%%i"
            )
        )
    )
)

if not defined PYW (
    echo.
    echo   [ERROR] No Python with FluentQt was found.
    echo.
    echo   The new UI needs Python 3.11 - 3.13 plus these packages:
    echo       pip install "PySide6>=6.8" FluentQt jieba
    echo.
    echo   Install them, then run this launcher again.
    echo.
    pause
    exit /b 1
)

start "" "%PYW%" "%APP%"
exit /b 0
