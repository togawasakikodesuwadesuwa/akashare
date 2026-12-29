# 供其他 .ps1 脚本 dot-source，统一解析 Python 路径
$script:AkqPython = $env:AKQ_PYTHON

if (-not $script:AkqPython -or -not (Test-Path $script:AkqPython)) {
    $script:AkqPython = "D:\conda\python.exe"
}

if (-not (Test-Path $script:AkqPython)) {
    throw "未找到 Python：$script:AkqPython"
}

function Get-AkqPython {
    return $script:AkqPython
}
