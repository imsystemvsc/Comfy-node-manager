@echo off
setlocal enabledelayedexpansion
title Stability Matrix Smart Update Launcher
color 0B

:: --- CONFIGURATION ---
cd /d "%~dp0"
set "VENV_PYTHON=Data\Packages\ComfyUI\venv\Scripts\python.exe"

:: --- CHECKS ---
if not exist "%VENV_PYTHON%" (
    color 0C
    echo [ERROR] Could not find Python at:
    echo %VENV_PYTHON%
    echo.
    echo Please make sure this file is inside your Stability Matrix folder.
    pause
    exit /b
)

:: --- DEPENDENCY CHECK ---
echo Checking libraries...
"%VENV_PYTHON%" -c "import customtkinter, packaging, requests" >nul 2>&1
if %errorlevel% NEQ 0 (
    echo [INFO] Missing libraries detected. Installing...
    echo.
    "%VENV_PYTHON%" -m pip install customtkinter packaging requests
    echo.
    echo [OK] Installation complete. Launching...
)

:: --- LAUNCH ---
color 0A
"%VENV_PYTHON%" smart_update_gui.py

:: --- CRASH HANDLER ---
if %errorlevel% NEQ 0 (
    color 0C
    echo.
    echo [CRASH] The application closed unexpectedly.
    echo Read the error message above.
    pause
)