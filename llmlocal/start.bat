@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [商擎AI] 启动本地 Agent ...

rem 1) 检测/创建 .venv 并安装依赖
if not exist ".venv\Scripts\python.exe" (
  echo 未找到虚拟环境，正在创建 .venv ...
  python -m venv .venv
  where uv >nul 2>nul
  if %errorlevel%==0 (
    echo 检测到 uv，使用 uv 加速安装依赖 ...
    uv pip install -r requirements.txt --python .venv\Scripts\python.exe
  ) else (
    call .venv\Scripts\pip install -r requirements.txt
  )
)

rem 2) 首次复制 .env（§20.2）
if not exist ".env" (
  if exist ".env.example" (
    copy /y ".env.example" ".env" >nul
    echo 已创建 .env（默认配置，可按需修改）
  )
)

rem 3) 清理旧进程（扩展桥接仅 5559 生效，勿用 8000）
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":5559.*LISTENING"') do (
  echo 停止旧 Agent(5559) PID=%%a
  taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000.*LISTENING"') do (
  echo 停止旧 Agent(8000) PID=%%a
  taskkill /F /PID %%a >nul 2>&1
)

rem 4) 演示数据首跑（幂等：已有数据自动跳过）
.venv\Scripts\python.exe scripts\seed_demo.py

rem 5) AI 引擎检测（§20.3 三态：就绪 / 缺模型 / 程序兜底）
set "OLLAMA_MODEL=qwen2.5:7b"
if exist ".env" (
  for /f "tokens=1,* delims==" %%a in ('findstr /b "OLLAMA_MAIN_MODEL=" .env') do set "OLLAMA_MODEL=%%b"
)
curl -s -m 3 http://127.0.0.1:11434/api/tags > "%TEMP%\cr_ollama_tags.json" 2>nul
if errorlevel 1 (
  echo [AI 引擎] 程序兜底模式：未检测到本地模型服务（无 LLM，走顺序管线 + 模板报告）
) else (
  findstr /c:"%OLLAMA_MODEL%" "%TEMP%\cr_ollama_tags.json" >nul
  if errorlevel 1 (
    echo [AI 引擎] 缺默认模型 %OLLAMA_MODEL%：打开控制台后界面内引导下载（无需命令行）
  ) else (
    echo [AI 引擎] 就绪：%OLLAMA_MODEL%
  )
)

rem 6) 启动 uvicorn + 打开 AI 控制台
echo 正在启动 uvicorn @ 127.0.0.1:5559 ...
echo 注意: 勿用系统 Python 手动 uvicorn，必须用本脚本 .venv 启动（否则入库/清空仍是旧代码）
start /B cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:5559/"
echo.
echo 地址: http://127.0.0.1:5559/  （AI 控制台）
echo 演示页: http://127.0.0.1:5559/static/mvp-demo.html
echo 扩展桥接仅在此端口生效（勿用 8000 / Live Server）
echo 按 Ctrl+C 停止服务
.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 5559 --reload
