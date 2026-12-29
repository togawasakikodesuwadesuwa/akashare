# 项目 Python 环境（Conda）
# 在 PowerShell 中执行：. .\scripts\activate.ps1
# 之后本窗口的 python / pip 均指向 D:\conda\python.exe

$AkqCondaRoot = "D:\conda"
$script:AkqPython = Join-Path $AkqCondaRoot "python.exe"

if (-not (Test-Path $script:AkqPython)) {
    Write-Error "Conda python not found: $script:AkqPython"
    return
}

$env:AKQ_PYTHON = $script:AkqPython
$condaScripts = Join-Path $AkqCondaRoot "Scripts"
$condaLibBin = Join-Path $AkqCondaRoot "Library\bin"
$env:PATH = "$AkqCondaRoot;$condaScripts;$condaLibBin;" + $env:PATH

function global:python {
    & $env:AKQ_PYTHON @args
}

function global:pip {
    & $env:AKQ_PYTHON -m pip @args
}

function global:python3 {
    & $env:AKQ_PYTHON @args
}

Write-Host ("AKQ env: python -> " + $env:AKQ_PYTHON) -ForegroundColor Green
& $env:AKQ_PYTHON --version
