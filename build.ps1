# Builds dist2\PoECraftHelper.exe: icon, mod database and all languages included.
# Close the running helper from dist2 first, otherwise the file is locked.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$root = $PSScriptRoot
$work = Join-Path $env:TEMP 'PoECraftHelper-build'
foreach ($f in 'assets\icon.ico', 'poe_mods_db.json', 'locales\en.json') {
    if (-not (Test-Path (Join-Path $root $f))) { throw "Missing file: $f" }
}
# Mode icons are optional: PyInstaller fails on an empty or missing folder
$modes = @()
if (Test-Path "$root\assets\modes\*.png") { $modes = @('--add-data', "$root\assets\modes;assets\modes") }
python -m PyInstaller --noconfirm --onefile --noconsole --name PoECraftHelper `
    --icon "$root\assets\icon.ico" `
    --add-data "$root\assets\icon.ico;assets" `
    @modes `
    --add-data "$root\poe_mods_db.json;." `
    --add-data "$root\locales;locales" `
    --collect-all customtkinter --exclude-module numpy `
    --distpath "$root\dist2" --workpath $work --specpath $work --log-level ERROR `
    "$root\poe_craft_helper.py"
if ($LASTEXITCODE -ne 0) { throw "Build failed: $LASTEXITCODE" }
Get-Item "$root\dist2\PoECraftHelper.exe" | Select-Object FullName, Length, LastWriteTime
