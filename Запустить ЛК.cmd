@echo off
setlocal
cd /d "%~dp0lk" || goto failed
set "COMPOSE_PROJECT_NAME=lk_integration"
set "PUBLIC_ORIGIN=https://localhost:5443"
set "MSYS_NO_PATHCONV=1"
docker info >nul 2>&1 || docker desktop start
if errorlevel 1 goto failed
if exist ".tls\cert.pem" (
  node -e "require('https').get('https://127.0.0.1:5443/api/v1/auth/me',{ca:require('fs').readFileSync('.tls/cert.pem'),timeout:2000},r=>process.exit([401,200].includes(r.statusCode)?0:1)).on('error',()=>process.exit(1)).on('timeout',()=>process.exit(1))"
  if not errorlevel 1 (
    if /i not "%BROWSER%"=="none" start "" "https://localhost:5443/"
    exit /b 0
  )
)
"%ProgramFiles%\Git\bin\bash.exe" start.sh
if errorlevel 1 goto failed
cd frontend || goto failed
if not exist "node_modules\.bin\vite.cmd" (
  call npm.cmd ci --no-fund --no-audit
  if errorlevel 1 goto failed
)
echo Open https://localhost:5443/
call npm.cmd run dev -- --open https://localhost:5443/
if errorlevel 1 goto failed
exit /b 0
:failed
echo Check Docker Desktop, Node.js 24, Git for Windows and the messages above.
pause
exit /b 1
