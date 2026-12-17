# Installs Crayon (the floating Freefall app) for this user (no administrator needed) and starts it.
#
# Each install unpacks into a new folder (app-<time>) and the shortcuts move to
# it. Older folders are removed when they can be: other software (a GPU
# overlay, antivirus) can hold a DLL of a copy open, and a locked old copy
# must never leave Crayon half-installed. Locked ones go next time.
param([string]$Root = "$env:LOCALAPPDATA\Programs\FreefallFloat", [switch]$NoStart, [switch]$NoShortcuts)
$ErrorActionPreference = 'Stop'
$root = $Root
$log = "$env:TEMP\CrayonSetup.log"

function Show-Failure([string]$message) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show("Crayon could not be installed:`n`n$message`n`nDetails: $log", 'Crayon setup',
        'OK', 'Error') | Out-Null
}

try {
    Start-Transcript $log -Force | Out-Null

    # Close running copies of Crayon from this install (any version folder).
    Get-Process Freefall, FreefallWorker -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -like "$root\*" } | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 800

    $target = Join-Path $root ("app-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    New-Item -ItemType Directory -Force $target | Out-Null
    tar.exe -xf "$PSScriptRoot\app.zip" -C $target
    if ($LASTEXITCODE -ne 0) { throw 'could not unpack the app' }
    foreach ($needed in 'Freefall.exe', 'FreefallWorker.exe', '_internal\python313.dll') {
        if (-not (Test-Path "$target\$needed")) { throw "the unpacked app is missing $needed" }
    }

    # Old copies: earlier installs put the app straight in $root; later ones in app-* folders.
    foreach ($old in Get-ChildItem $root -Force | Where-Object { $_.FullName -ne $target }) {
        if ($old.Name -eq 'uninstall.ps1') { continue }
        Remove-Item $old.FullName -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path $old.FullName) { Write-Output "kept for now (in use): $($old.FullName)" }
    }

    # The app is called Crayon now: drop the old "Freefall Float" shortcuts.
    foreach ($old in "$([Environment]::GetFolderPath('Programs'))\Freefall Float.lnk",
                     "$([Environment]::GetFolderPath('Desktop'))\Freefall Float.lnk") {
        Remove-Item $old -ErrorAction SilentlyContinue
    }
    $links = "$([Environment]::GetFolderPath('Programs'))\Crayon.lnk",
             "$([Environment]::GetFolderPath('Desktop'))\Crayon.lnk"
    if ($NoShortcuts) { Write-Output "test install in $target"; return }  # tests: no shortcuts, no Apps entry
    $shell = New-Object -ComObject WScript.Shell
    foreach ($link in $links) {
        $shortcut = $shell.CreateShortcut($link)
        $shortcut.TargetPath = "$target\Freefall.exe"
        $shortcut.WorkingDirectory = $target
        $shortcut.Save()
    }

    # Listed under Settings > Apps, with an uninstaller. Keys and logs in ~\.freefall stay.
    $uninstall = @"
Get-Process Freefall, FreefallWorker -ErrorAction SilentlyContinue | Where-Object { `$_.Path -like '$root\*' } | Stop-Process -Force
Start-Sleep -Milliseconds 800
Remove-Item '$($links[0])', '$($links[1])' -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FreefallFloat' -Recurse -ErrorAction SilentlyContinue
Set-Location `$env:TEMP
Remove-Item '$root' -Recurse -Force -ErrorAction SilentlyContinue
"@
    Set-Content "$root\uninstall.ps1" $uninstall -Encoding utf8
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FreefallFloat'
    New-Item $key -Force | Out-Null
    Set-ItemProperty $key DisplayName 'Crayon'
    Set-ItemProperty $key DisplayIcon "$target\Freefall.exe"
    Set-ItemProperty $key UninstallString "powershell -NoProfile -ExecutionPolicy Bypass -File `"$root\uninstall.ps1`""

    if (-not $NoStart) { Start-Process "$target\Freefall.exe" -WorkingDirectory $target }
    Stop-Transcript | Out-Null
} catch {
    try { Stop-Transcript | Out-Null } catch {}
    Show-Failure $_.Exception.Message
    exit 1
}
