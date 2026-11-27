@echo off
rem Lego — one-click local start (API :5080, UI :5180).
setlocal
cd /d "%~dp0"

if not exist server\.venv\Scripts\python.exe (
  echo [lego] Creating Python environment...
  py -3 -m venv server\.venv || goto :fail
  server\.venv\Scripts\python -m pip install -q -r server\requirements.txt || goto :fail
)
if not exist client\node_modules (
  echo [lego] Installing client packages...
  pushd client & call npm install --no-audit --no-fund & popd
)

echo [lego] Applying database migrations...
pushd server
.venv\Scripts\python manage.py migrate || (popd & goto :fail)
.venv\Scripts\python manage.py seed >nul 2>&1 && echo [lego] Seeded default configuration and sample data.
popd

start "Lego API" cmd /k "cd /d %~dp0server && .venv\Scripts\python manage.py serve --port 5080"
start "Lego UI" cmd /k "cd /d %~dp0client && npm run dev"
echo [lego] API  http://127.0.0.1:5080/docs
echo [lego] UI   http://localhost:5180
exit /b 0

:fail
echo [lego] Startup failed - see messages above.
exit /b 1
