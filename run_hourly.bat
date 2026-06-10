@echo off
setlocal
set PYTHONIOENCODING=utf-8
set PYTHONUSERBASE=%APPDATA%\Python
set PYTHONPATH=%APPDATA%\Python\Python314\site-packages;%PYTHONPATH%
set SCRIPT_DIR=%~dp0
set LOG_FILE=%SCRIPT_DIR%hourly.log
echo. >> "%LOG_FILE%"
echo === %date% %time% === >> "%LOG_FILE%"
"C:\Program Files\Python314\python.exe" "%SCRIPT_DIR%telegram_notify.py" >> "%LOG_FILE%" 2>&1
endlocal
