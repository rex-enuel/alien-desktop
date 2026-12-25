@echo off
REM AlienBot MT5 Trading Application - Windows Executable Packager
REM Run this script to build the Windows .exe application

echo ============================================
echo AlienBot Windows Application Build
echo ============================================
echo.

cd /d "%~dp0"

echo Using Python from Hermes agent environment...
set PYTHON_EXE="C:\Users\Hp extra\AppData\Local\hermes\hermes-agent\venv\Scripts\python.exe"

echo Building executable with PyInstaller...
%PYTHON_EXE% -m PyInstaller ^
    --name "AlienBot" ^
    --onefile ^
    --windowed ^
    --console ^
    --add-data "source;source" ^
    --add-data "logs;logs" ^
    --hidden-import "MetaTrader5" ^
    --hidden-import "market_data_collector" ^
    --hidden-import "market_analysis_engine" ^
    --hidden-import "position_monitor" ^
    --hidden-import "alien_safety" ^
    --exclude-module "tkinter" ^
    --exclude-module "test" ^
    --exclude-module "unittest" ^
    --exclude-module "email" ^
    --exclude-module "http" ^
    --exclude-module "urllib" ^
    --exclude-module "xml" ^
    source\alien_operational_app.py

echo.
echo Build complete. Executable location:
echo %~dp0dist\AlienBot.exe
echo.
pause