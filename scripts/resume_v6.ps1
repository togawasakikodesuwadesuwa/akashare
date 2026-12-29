# v6 回测断点续跑（Windows PowerShell）
# 用法：在系统 PowerShell 中执行 .\scripts\resume_v6.ps1
# 或在 Streamlit 仪表盘「后台任务」页一键启动
# 网络中断后再次执行同一脚本即可续跑。

$ErrorActionPreference = "Continue"
Set-Location "d:\workspace\AkShare"
. "$PSScriptRoot\activate.ps1"
$Python = $env:AKQ_PYTHON

$Start = "20210104"
$End = "20260707"
$Strategy = "v6"
$SignalStep = 5
$MaxBatches = 30
$SkipFactors = $true

Write-Host "=== AKQ v6 断点续跑 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" -ForegroundColor Cyan

& $Python -m jobs.resume_pipeline --start $Start --end $End --strategy $Strategy --signal-step $SignalStep --status-only

& $Python -m jobs.resume_pipeline `
  --start $Start `
  --end $End `
  --strategy $Strategy `
  --signal-step $SignalStep `
  --factor-batch-size 5 `
  --signal-batch-size 10 `
  --max-batches $MaxBatches `
  $(if ($SkipFactors) { "--skip-factors" })

Write-Host "=== 本轮结束 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" -ForegroundColor Cyan
Write-Host "若仍有剩余，请再次运行本脚本。" -ForegroundColor Yellow
