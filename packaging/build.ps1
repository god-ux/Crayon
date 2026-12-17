# Builds dist\FreefallSetup.exe: PyInstaller, then Windows' own IExpress.
# The app is built in build\app (not dist\Freefall): a copy that was run once
# can stay locked by other software, e.g. a GPU overlay that loads its DLLs.
# Needs the repo's .venv with the voice and local-stt extras, and pyinstaller.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root

& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --log-level WARN --distpath build\app --workpath build packaging\freefall_float.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

# Older builds left a runnable copy in dist\Freefall; it is easy to start by
# mistake and runs old code. Removed when nothing holds it open.
if (Test-Path "$root\dist\Freefall") {
    Remove-Item "$root\dist\Freefall" -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path "$root\dist\Freefall\Freefall.exe") { Write-Warning 'dist\Freefall is an old copy still in use; close it and delete the folder' }
}

$stage = "$root\build\setup"
New-Item -ItemType Directory -Force $stage | Out-Null
Remove-Item "$stage\*" -Force -ErrorAction SilentlyContinue
foreach ($try in 1..5) {
    tar.exe -a -cf "$stage\app.zip" -C "$root\build\app\Freefall" .
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep 10  # antivirus may still hold a freshly built file
}
if ($LASTEXITCODE -ne 0) { throw 'could not zip the app' }
Copy-Item packaging\install.ps1 $stage

$setup = "$root\dist\FreefallSetup.exe"
Remove-Item $setup -ErrorAction SilentlyContinue
@"
[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=0
UseLongFileName=1
InsideCompressed=0
RebootMode=N
TargetName=$setup
FriendlyName=Crayon
AppLaunched=powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File install.ps1
PostInstallCmd=<None>
SourceFiles=SourceFiles
[SourceFiles]
SourceFiles0=$stage\
[SourceFiles0]
app.zip=
install.ps1=
"@ | Set-Content "$root\build\setup.sed" -Encoding ascii
Start-Process iexpress.exe -ArgumentList '/N', '/Q', "$root\build\setup.sed" -Wait
if (-not (Test-Path $setup)) { throw 'IExpress did not produce the installer' }
"{0}  ({1:N0} MB)" -f $setup, ((Get-Item $setup).Length / 1MB)
