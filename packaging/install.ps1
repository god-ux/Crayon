# Installs Crayon (the floating Freefall app) for this user (no administrator needed) and starts it.
$ErrorActionPreference = 'Stop'
$target = "$env:LOCALAPPDATA\Programs\FreefallFloat"

# Only copies running from the install folder are closed.
Get-Process Freefall, FreefallWorker -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -like "$target\*" } | Stop-Process -Force
Start-Sleep -Milliseconds 500
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Force $target | Out-Null
tar.exe -xf "$PSScriptRoot\app.zip" -C $target
if ($LASTEXITCODE -ne 0) { throw 'could not unpack the app' }

# The app is called Crayon now: drop the old "Freefall Float" shortcuts.
foreach ($old in "$([Environment]::GetFolderPath('Programs'))\Freefall Float.lnk",
                 "$([Environment]::GetFolderPath('Desktop'))\Freefall Float.lnk") {
    Remove-Item $old -ErrorAction SilentlyContinue
}
$links = "$([Environment]::GetFolderPath('Programs'))\Crayon.lnk",
         "$([Environment]::GetFolderPath('Desktop'))\Crayon.lnk"
$shell = New-Object -ComObject WScript.Shell
foreach ($link in $links) {
    $shortcut = $shell.CreateShortcut($link)
    $shortcut.TargetPath = "$target\Freefall.exe"
    $shortcut.WorkingDirectory = $target
    $shortcut.Save()
}

# Listed under Settings > Apps, with an uninstaller. Keys and logs in ~\.freefall stay.
$uninstall = @"
Get-Process Freefall, FreefallWorker -ErrorAction SilentlyContinue | Where-Object { `$_.Path -like '$target\*' } | Stop-Process -Force
Start-Sleep -Milliseconds 500
Remove-Item '$($links[0])', '$($links[1])' -ErrorAction SilentlyContinue
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FreefallFloat' -Recurse -ErrorAction SilentlyContinue
Set-Location `$env:TEMP
Remove-Item '$target' -Recurse -Force
"@
Set-Content "$target\uninstall.ps1" $uninstall -Encoding utf8
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\FreefallFloat'
New-Item $key -Force | Out-Null
Set-ItemProperty $key DisplayName 'Crayon'
Set-ItemProperty $key DisplayIcon "$target\Freefall.exe"
Set-ItemProperty $key UninstallString "powershell -NoProfile -ExecutionPolicy Bypass -File `"$target\uninstall.ps1`""

Start-Process "$target\Freefall.exe" -WorkingDirectory $target
