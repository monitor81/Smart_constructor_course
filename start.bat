@echo off
setlocal
cd /d "%~dp0"
if not defined GIGACHAT_CA_FILE set "GIGACHAT_CA_FILE=D:\GIT_projects\ii_metodist\certificates\cacert.pem"
if exist ".venv\Scripts\python.exe" goto checkenv
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 goto usepython
py -3 -m venv .venv
if errorlevel 1 goto failed
goto checkenv
:usepython
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if errorlevel 1 goto nopython
python -m venv .venv
if errorlevel 1 goto failed
:checkenv
if exist ".venv\.ready" goto verify
".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if errorlevel 1 ".venv\Scripts\python.exe" -m ensurepip --upgrade
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
type nul > ".venv\.ready"
:verify
".venv\Scripts\python.exe" -c "import PIL, bleach, markdown_it, playwright, yaml, pypdf" >nul 2>nul
if errorlevel 1 goto repair
where codex >nul 2>nul
if errorlevel 1 echo Codex CLI was not found. Viewing and editing remain available.
".venv\Scripts\python.exe" scripts\launch.py
if errorlevel 1 pause
exit /b
:repair
del ".venv\.ready"
goto checkenv
:nopython
echo Python 3.10 or newer is required. Install Python and run start.bat again.
pause
exit /b 1
:failed
echo Could not prepare the Python environment. Check the message above.
pause
exit /b 1
