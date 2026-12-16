# Runs the installed Freefall app (C:\Program Files\Freefall) with Claude, using the keys in .env.
param([int]$Port = 8765, [string]$Task, [string]$Provider = 'anthropic:claude-haiku-5-5')

$app = 'C:\Program Files\Freefall'
Get-Content "$PSScriptRoot\.env" | Where-Object { $_ -match '^\s*[^#]\S+=\S+' } | ForEach-Object {
    $k, $v = $_ -split '=', 2
    [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process')
}
$env:FREEFALL_PROVIDER = $Provider

function Test-Brain { [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) }

if (Test-Brain) {
    Write-Host "A brain is already running on port $Port. Close its window (or press Ctrl+C in it), then run this again." -ForegroundColor Yellow
    if (-not $Task) { Read-Host 'Press Enter to close' }
    exit 1
}

$brain = Start-Process cmd.exe -ArgumentList "/c `"`"$app\freefall-brain.cmd`" --port $Port`"" -WindowStyle Minimized -PassThru
try {
    for ($i = 0; $i -lt 60 -and -not (Test-Brain); $i++) { Start-Sleep 1 }
    if (-not (Test-Brain)) { Write-Host 'The brain did not start.' -ForegroundColor Red; exit 1 }

    $client = "$app\bin\freefall-windows.exe"
    $url = "ws://127.0.0.1:$Port/v1/session"
    if ($Task) { & $client --brain $url --text $Task; return }

    Write-Host "Freefall is ready. Dry-run: it shows what it would do and does not click or type."
    while ($true) {
        $line = Read-Host "`nTask (empty to quit)"
        if (-not $line.Trim()) { break }
        & $client --brain $url --text $line
    }
}
finally {
    taskkill /PID $brain.Id /T /F 2>$null | Out-Null
}
