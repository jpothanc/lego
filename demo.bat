@echo off
rem Lego on the small demo data set (schema lego_demo): API :5081, UI :5181.
rem "demo.bat reset" puts the demo data back to how it started.
setlocal
rem Development sign-in (everyone is an admin): this machine only. Never set it on a server.
set LEGO_AUTH_MODE=dev
cd /d "%~dp0"
set LEGO_DB_SCHEMA=lego_demo
set LEGO_API_PROXY=http://127.0.0.1:5081
pushd server
if /i "%~1"=="reset" (.venv\Scripts\python manage.py demo --reset) else (.venv\Scripts\python manage.py demo >nul 2>&1)
popd
start "Lego demo API" cmd /k "cd /d %~dp0server && .venv\Scripts\python manage.py serve --port 5081"
start "Lego demo UI" cmd /k "cd /d %~dp0client && npx vite dev --port 5181 --strictPort"
echo [lego] http://localhost:5181
