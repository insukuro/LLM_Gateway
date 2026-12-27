@echo off
setlocal
cd /d "%~dp0lk\frontend" || goto failed
node -e "fetch('http://127.0.0.1:5173/',{signal:AbortSignal.timeout(1200),redirect:'error'}).then(r=>r.text()).then(html=>process.exit(html.includes('<title>LLM Gateway</title>')?0:1)).catch(()=>process.exit(1))"
if not errorlevel 1 (
  echo LLM Gateway is running at http://127.0.0.1:5173/
  if /i not "%BROWSER%"=="none" start "" "http://127.0.0.1:5173/"
  exit /b 0
)
if not exist "node_modules\.bin\vite.cmd" (
  call npm.cmd ci --no-fund --no-audit
  if errorlevel 1 goto failed
)
call npm.cmd run dev -- --open
if errorlevel 1 goto failed
exit /b 0

:failed
echo Could not start LLM Gateway. Check Node.js 24, npm and the messages above.
pause
exit /b 1
