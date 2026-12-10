@echo off
setlocal
set "ROOT=%~dp0..\.."
set "VENV_PY=%ROOT%\.venv\Scripts\python.exe"
if exist "%VENV_PY%" (
    "%VENV_PY%" "%ROOT%\agx.py" %*
) else (
    python "%ROOT%\agx.py" %*
)
