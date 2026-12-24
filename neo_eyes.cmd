@echo off
setlocal
set "NEO_ROOT=%~dp0"
if exist "%NEO_ROOT%.venv\Scripts\python.exe" goto venv
where py >nul 2>nul
if not errorlevel 1 goto pyl
where python >nul 2>nul
if not errorlevel 1 goto pythonexe
echo neo-eyes: no Python environment found. Run install_windows.cmd once. 1>&2
exit /b 9009

:venv
"%NEO_ROOT%.venv\Scripts\python.exe" "%NEO_ROOT%neo_eyes.py" %*
exit /b %ERRORLEVEL%

:pyl
py -3 "%NEO_ROOT%neo_eyes.py" %*
exit /b %ERRORLEVEL%

:pythonexe
python "%NEO_ROOT%neo_eyes.py" %*
exit /b %ERRORLEVEL%
