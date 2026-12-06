@echo off
setlocal DisableDelayedExpansion
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo Install the .NET Framework 4 compiler or use HCDS-Paper-Studio.cmd.
  exit /b 1
)
"%CSC%" /nologo /target:winexe /codepage:65001 /win32icon:"%~dp0packaging\HCDS-Paper-Studio.ico" /out:"%~dp0HCDS-Paper-Studio.exe" "%~dp0packaging\Launcher.cs"
exit /b %ERRORLEVEL%
