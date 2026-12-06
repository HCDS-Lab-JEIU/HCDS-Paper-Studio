@echo off
setlocal DisableDelayedExpansion
set "PY=%HCDS_PYTHON%"
if not defined PY if exist "%~dp0python.local.txt" set /p PY=<"%~dp0python.local.txt"
if not defined PY for %%P in (python.exe) do set "PY=%%~$PATH:P"
if not defined PY goto missing
if not exist "%PY%" goto missing
"%PY%" -X utf8 "%~dp0app.py" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" if not "%~1"=="--check" pause
exit /b %RC%

:missing
echo Set HCDS_PYTHON to the full path of your Python interpreter.
if not "%~1"=="--check" pause
exit /b 1
