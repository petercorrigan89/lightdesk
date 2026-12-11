# Copies what can't be rebuilt from git onto the laptop, into a dated folder. Changes nothing on the Pi or the bar:
# it only reads. The desk's own files (what Peter has made, chosen and taught it), the light bar's WLED settings,
# and the backups the Pi's scripts left beside them.
# The Firebase key (secrets/) is left out on purpose: it can be downloaded again from the Firebase console.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-backup.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-backup.ps1 -To D:\somewhere -Keep 60
param(
    [string]$To = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Lighting desk backups'),
    [int]$Keep = 30,                  # dated folders kept; the oldest go first
    [string]$Bar = ''                  # the light bar (WLED); by default its address as the Pi knows it
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pi-common.ps1')

$folder = Join-Path $To (Get-Date -Format 'yyyy-MM-dd-HHmm')
New-Item -ItemType Directory -Force $folder | Out-Null

# The files that exist (votes.json, for one, only appears after the first vote).
$there = (& ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "cd $PiDesk; ls $($DataFiles -join ' ') 2>/dev/null; true") -split "`n" |
    Where-Object { $_.Trim() } | ForEach-Object { "${PiHost}:$PiDesk/$($_.Trim())" }
if (-not $there) { throw "The Pi answered but has none of the desk's files: nothing was backed up" }
PiCopy $there "$folder\"
Pi "cat $PiDesk/DEPLOYED" | Out-File -Encoding ascii (Join-Path $folder 'DEPLOYED.txt')

# The bar's own settings and presets (the current limit, the dark boot preset). Only asked, never set. Its address is
# the Pi's own, from the copies just taken: the one the desk last found it at (addresses.json), else the one it was set
# up with (lights.json).
if (-not $Bar) {
    foreach ($file in 'addresses.json', 'lights.json') {
        $path = Join-Path $folder $file
        if ($Bar -or -not (Test-Path -LiteralPath $path)) { continue }
        $data = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
        $Bar = if ($file -eq 'addresses.json') { $data.bar } else { ($data.lights | Where-Object id -eq 'bar').ip }
    }
}
if (-not $Bar) { Write-Host "  (the Pi's files don't say where the bar is, so its settings weren't backed up)" }
foreach ($name in @('cfg', 'presets') | Where-Object { $Bar }) {
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 "http://$Bar/$name.json" -OutFile (Join-Path $folder "wled-$name.json")
    } catch {
        Write-Host "  (the bar didn't give its $name.json: $($_.Exception.Message))"
    }
}

# Only ever remove folders this script made (named by date).
Get-ChildItem $To -Directory | Where-Object Name -Match '^\d{4}-\d{2}-\d{2}-\d{4}$' | Sort-Object Name -Descending |
    Select-Object -Skip $Keep | Remove-Item -Recurse -Force

Write-Host "Backed up to $folder"
Get-ChildItem $folder | ForEach-Object { Write-Host ("  {0}  {1:N0} bytes" -f $_.Name, $_.Length) }
