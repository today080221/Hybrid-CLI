@echo off
setlocal
set "PY=%~dp0.runtime\envs\core\Scripts\python.exe"
if not exist "%PY%" (
  echo Run setup.ps1 with PowerShell 7 first. 1>&2
  exit /b 2
)
"%PY%" -I -B -X utf8 -m hybrid %*
exit /b %errorlevel%
