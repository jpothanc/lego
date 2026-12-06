@echo off
rem Lego on schema lego: API :5081, UI :5181.
rem (The data that used to be lego_demo now lives in lego; the old lego data is in lego_old.)
setlocal
rem Development sign-in (everyone is an admin) when sign-in is off: this machine only. Never set it on a server.
set LEGO_AUTH_MODE=dev
cd /d "%~dp0"
set LEGO_DB_SCHEMA=lego
set LEGO_API_PROXY=http://127.0.0.1:5081
pushd server
.venv\Scripts\python manage.py migrate
popd
start "Lego API" cmd /k "cd /d %~dp0server && .venv\Scripts\python manage.py serve --port 5081"
start "Lego UI" cmd /k "cd /d %~dp0client && npx vite dev --port 5181 --strictPort"
echo [lego] http://localhost:5181
