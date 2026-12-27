@echo off
setlocal EnableExtensions
title RYNIS - Personal AI Assistant

REM Always run from the project root directory (where this .bat file lives)
pushd "%~dp0" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Could not switch to project directory: "%~dp0"
    pause
    exit /b 1
)

set "VENV_ACTIVATE=%~dp0.venv\Scripts\activate.bat"
set "VENV_PYTHON=%~dp0.venv\Scripts\python.exe"
set "ENTRY_POINT=%~dp0src\rynis\app.py"
set "LOG_FILE=%~dp0data\logs\rynis.log"

echo ==================================================
echo   RYNIS - Windows 11 Personal AI Assistant
echo ==================================================
echo.

if not exist "%VENV_ACTIVATE%" (
    echo [ERROR] Virtual environment activation script not found:
    echo         "%VENV_ACTIVATE%"
    echo.
    echo Recreate the virtual environment from this folder:
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    popd >nul 2>&1
    pause
    exit /b 1
)

if not exist "%VENV_PYTHON%" (
    echo [ERROR] Virtual environment Python executable not found:
    echo         "%VENV_PYTHON%"
    echo.
    popd >nul 2>&1
    pause
    exit /b 1
)

if not exist "%ENTRY_POINT%" (
    echo [ERROR] RYNIS entry point not found:
    echo         "%ENTRY_POINT%"
    echo.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo Activating virtual environment (.venv)...
call "%VENV_ACTIVATE%"
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to activate the virtual environment.
    echo.
    popd >nul 2>&1
    pause
    exit /b 1
)

echo Launching RYNIS (%ENTRY_POINT%)...
echo.
"%VENV_PYTHON%" "%ENTRY_POINT%"
set "EXIT_CODE=%errorlevel%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo ==================================================
    echo [ERROR] RYNIS exited with error code %EXIT_CODE%.
    echo Check the log file for details:
    echo   "%LOG_FILE%"
    echo ==================================================
    echo.
    popd >nul 2>&1
    pause
    exit /b %EXIT_CODE%
)

echo RYNIS closed normally.
popd >nul 2>&1
exit /b 0
