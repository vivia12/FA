# 启动脚本：自动定位 Python，启动服务并打开浏览器
param(
  [int]$Port = 8765,
  [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Resolve-Python {
  $probes = @(
    @{ Cmd = 'python'; Args = @() },
    @{ Cmd = 'py'; Args = @('-3') }
  )
  foreach ($probe in $probes) {
    try {
      $output = & $probe.Cmd @($probe.Args + @('-c', 'import sys;print(sys.version_info[0])')) 2>$null
      if ($LASTEXITCODE -eq 0 -and "$output".Trim() -eq '3') {
        return @{ Cmd = $probe.Cmd; Args = $probe.Args }
      }
    } catch { continue }
  }
  $fallback = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
  if (Test-Path -LiteralPath $fallback) {
    return @{ Cmd = $fallback; Args = @() }
  }
  return $null
}

$python = Resolve-Python
if (-not $python) {
  Write-Host '[错误] 未找到 Python 3.10+。请安装 Python 并加入 PATH，或设置 PYTHON 环境变量。' -ForegroundColor Red
  exit 1
}

if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'data'))) {
  New-Item -ItemType Directory -Path (Join-Path $PSScriptRoot 'data') | Out-Null
}

$url = "http://127.0.0.1:$Port"
Write-Host "正在启动资金分析系统 ..." -ForegroundColor Cyan
Write-Host "  Python : $($python.Cmd) $($python.Args -join ' ')"
Write-Host "  访问地址: $url"
Write-Host '  按 Ctrl+C 停止服务'
Write-Host ''

if (-not $NoBrowser) {
  Start-Process $url | Out-Null
}

& $python.Cmd @($python.Args + @('app/server.py', '--port', "$Port", '--seed-demo'))
