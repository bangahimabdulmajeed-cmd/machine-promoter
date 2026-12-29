@echo off
cd /d "%~dp0"
python -m file_manager
if errorlevel 1 (
    echo.
    echo The file manager could not start. Check the error above.
    pause
)
