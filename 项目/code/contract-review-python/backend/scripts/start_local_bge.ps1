# 启动本地 BGE Embedding 服务（独立进程）。
# 默认权重：D:\AI02-就业\B-大模型项目\2-rag项目\models\bge-m3
# 优先使用 VLM 项目已装 torch/sentence-transformers 的 venv。

$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$ModelsRoot = if ($env:BGE_MODELS_ROOT) { $env:BGE_MODELS_ROOT } else { "D:\AI02-就业\B-大模型项目\2-rag项目\models" }
$VlmPy = "D:\AI02-就业\B-大模型项目\2-rag项目\vlm-rag项目\localGPT-Vision-main\.venv\Scripts\python.exe"
$BackendPy = Join-Path $Backend ".venv\Scripts\python.exe"
$Script = Join-Path $PSScriptRoot "serve_local_bge.py"

$py = $null
if (Test-Path $VlmPy) { $py = $VlmPy }
elseif (Test-Path $BackendPy) { $py = $BackendPy }
else { throw "找不到可用 Python（需要 sentence_transformers + torch）" }

if (-not $env:BGE_DEVICE) { $env:BGE_DEVICE = "cuda" }

Write-Host "ModelsRoot = $ModelsRoot"
Write-Host "Python     = $py"
Write-Host "BGE_DEVICE = $($env:BGE_DEVICE)"
Write-Host "Starting BGE on :8001 ..."

& $py -u $Script --models-root $ModelsRoot --port 8001 --api-key local-bge-key --preload --no-rerank
