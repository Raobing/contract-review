# 以生产策略在 3001 端口启动后端，供 smoke_prod_api.py 验收。
# 用法（backend 目录）:
#   powershell -ExecutionPolicy Bypass -File scripts\start_prod_smoke_server.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$env:APP_ENV = "production"
$env:JWT_AUTH_ENABLED = "true"
$env:JWT_SECRET = "ProdJwtKey7f3a9c2e8b1d4e6a0f5c7b"
$env:ONLYOFFICE_JWT_SECRET = "ProdOoKey9d2e4f6a8b0c1d3e5f7a"
$env:CORS_ORIGINS = "http://127.0.0.1:8080,http://localhost:8080"
$env:ALLOW_LLM_MOCK = "false"
$env:ALLOW_DEFAULT_ADMIN_PASSWORD = "false"
$env:BOOTSTRAP_ADMIN_PASSWORD = "ProdBootAa26Xy!"
$env:LOGIN_CAPTCHA_ENABLED = "true"
$env:AUTO_CREATE_SCHEMA = "false"
# 复用开发库连接（从 .env 读取 DATABASE_URL 时勿覆盖弱 secret）
if (-not $env:DATABASE_URL) {
  # 留给 pydantic 读 .env
}

$py = Join-Path $Root ".venv\Scripts\python.exe"
Write-Host "Starting production smoke server on :3001 ..."
& $py -m uvicorn app.main:socket_app --host 127.0.0.1 --port 3001
