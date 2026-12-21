$ErrorActionPreference = 'Stop'
$dataEngineeringRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $dataEngineeringRoot
try {
    $serveArgs = @('-m', 'swarmlink_data', 'serve', '--host', '0.0.0.0', '--with-simulation', '--robots', '1')
    if (Test-Path -LiteralPath '.runtime/robot-keys.json' -PathType Leaf) {
        $serveArgs += @('--keys', '.runtime/robot-keys.json')
    }
    $python = Join-Path $dataEngineeringRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        $python = 'python'
    }
    & $python @serveArgs
} finally {
    Pop-Location
}
