@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3.11 -m venv .venv
if not errorlevel 1 goto install
py -3.12 -m venv .venv
if not errorlevel 1 goto install
:fallback
python -m venv .venv
if errorlevel 1 goto missingpython
:install
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2] in [(3,11),(3,12)] else 1)"
if errorlevel 1 goto wrongpython
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" scripts\prepare_local_env.py
if errorlevel 1 goto failed
echo.
echo Setup complete. Keep your trained model in backend\models\speciality_biomedbert.
echo Run start_windows.bat to open the local server.
exit /b 0
:missingpython
echo Install 64-bit Python 3.11 or 3.12, then run this script again.
exit /b 1
:wrongpython
echo This virtual environment uses an unsupported Python version.
echo Use Python 3.11 or 3.12. Rename the old .venv folder, then run setup again.
exit /b 1
:failed
echo Setup stopped because an installation step failed. Read the error above.
exit /b 1
