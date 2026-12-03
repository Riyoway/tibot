param(
    [ValidateSet("run", "preview", "status", "check", "test-alert")]
    [string]$Action = "run"
)

$ErrorActionPreference = "Stop"
$trackerDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
$trackerExitCode = 1

Push-Location $trackerDirectory
try {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m tibot $Action
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m tibot $Action
    } else {
        throw "Python 3.11 or newer is required. Install Python, then run this script again."
    }
    $trackerExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}

exit $trackerExitCode
