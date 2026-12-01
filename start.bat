@echo off
rem Lego - one-click local start (API :5080, UI :5180) on the small data set
rem (schema lego_demo).  "start.bat full" uses the schema in
rem server\config\app.yaml, with the risk register's screens.
setlocal
rem Development sign-in (everyone is an admin): this machine only. Never set it on a server.
set LEGO_AUTH_MODE=dev
cd /d "%~dp0"
if /i "%~1"=="full" (set LEGO_DB_SCHEMA=& set LEGO_RISKS=true) else (set LEGO_DB_SCHEMA=lego_demo)

if not exist server\.venv\Scripts\python.exe (
  echo [lego] Creating Python environment...
  py -3 -m venv server\.venv || goto :fail
  server\.venv\Scripts\python -m pip install -q -r server\requirements.txt || goto :fail
)
if not exist client\node_modules (
  echo [lego] Installing client packages...
  pushd client & call npm install --no-audit --no-fund & popd
)

pushd server
if defined LEGO_DB_SCHEMA .venv\Scripts\python manage.py demo >nul 2>&1 && echo [lego] Created the small data set.
echo [lego] Applying database migrations...
.venv\Scripts\python manage.py migrate || (popd & goto :fail)
if not defined LEGO_DB_SCHEMA .venv\Scripts\python manage.py seed >nul 2>&1 && echo [lego] Seeded default configuration and sample data.
popd

start "Lego API" cmd /k "cd /d %~dp0server && .venv\Scripts\python manage.py serve --port 5080"
start "Lego UI" cmd /k "cd /d %~dp0client && npm run dev"
echo [lego] API  http://127.0.0.1:5080/docs
echo [lego] UI   http://localhost:5180
exit /b 0

:fail
echo [lego] Startup failed - see messages above.
exit /b 1
