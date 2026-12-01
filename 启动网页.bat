@echo off
chcp 65001 >nul
cd /d "%~dp0"

set PY=tools\python\python.exe

if not exist "%PY%" (
  echo [错误] 找不到内置 Python: %PY%
  pause
  exit /b 1
)

"%PY%" -c "import fastapi, pandas, pyarrow" >nul 2>&1
if errorlevel 1 (
  echo 依赖未安装，请先执行一次：
  echo   %PY% -m pip install pandas pyarrow fastapi uvicorn baostock akshare backtrader pyyaml requests jinja2 python-multipart
  echo.
  pause
  exit /b 1
)

echo 正在启动 Web 控制台： http://127.0.0.1:8000
start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 4; Start-Process 'http://127.0.0.1:8000'"
"%PY%" -m web.server
pause
