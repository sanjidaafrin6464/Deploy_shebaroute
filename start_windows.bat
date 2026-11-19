@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup_windows.bat first.
  exit /b 1
)
if not exist ".env" copy /y ".env.example" ".env" >nul
echo Open http://127.0.0.1:8000/symptoms in your browser.
echo First startup downloads public translation and speech models. Keep this terminal open.
".venv\Scripts\python.exe" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --env-file .env
