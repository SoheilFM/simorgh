@echo off
rem Simorgh launcher — always uses the project venv, no activation needed.
rem Usage:  simorgh "<task>"  |  simorgh demo  |  simorgh doctor  |  simorgh guide "<task>"  |  simorgh setkey
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [Simorgh] venv not found at %PY%
    echo Run:  python -m venv .venv  then  .venv\Scripts\python -m pip install -r requirements.txt
    exit /b 2
)
chcp 65001 >nul
"%PY%" -u -X utf8 -m simorgh %*
endlocal
