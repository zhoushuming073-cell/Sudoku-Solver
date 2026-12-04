@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto run

where py >nul 2>nul
if errorlevel 1 goto python_path
py -3.12 -c "import tkinter" >nul 2>nul
if not errorlevel 1 goto python312
py -3.11 -c "import tkinter" >nul 2>nul
if not errorlevel 1 goto python311
goto python_path

:python312
py -3.12 -m venv .venv
if errorlevel 1 goto failure
goto install

:python311
py -3.11 -m venv .venv
if errorlevel 1 goto failure
goto install

:python_path
python -m venv .venv
if errorlevel 1 goto failure

:run
if not exist ".venv\.quiz-installed" goto install
goto launch

:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failure
type nul > ".venv\.quiz-installed"

:launch
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto failure
exit /b 0

:failure
echo.
echo Setup or launch failed. Install 64-bit Python 3.11 or 3.12 with Tkinter.
echo See README.md for manual setup.
pause
exit /b 1
