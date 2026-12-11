# The house's own facts for the laptop's scripts: the one place PowerShell reads them (dot-sourced by desk-common.ps1,
# pi\pi-common.ps1 and install-app.ps1). They live in house.json and lights.json in the desk's folder (or the folder
# $env:LIGHTDESK_HOUSE_DIR names), kept out of git: docs/adr/0004-room-files-are-truth.md. lightdesk/housefiles.py is
# the same for Python.

function HouseFolder {
    if ($env:LIGHTDESK_HOUSE_DIR) { return $env:LIGHTDESK_HOUSE_DIR }
    return (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
}

function HousePath([string]$name) { Join-Path (HouseFolder) $name }

# house.json: the Pi's addresses, the router, the phone, the backup project (house.example.json shows every key).
# A missing file or key stops the script with what to do, never a guess.
function HouseFact([string]$key) {
    $path = HousePath 'house.json'
    if (-not (Test-Path -LiteralPath $path)) {
        throw "$path is missing: this house's addresses live there. Copy house.example.json to it and fill it in " +
              "(the laptop finds the Pi and the phone by these addresses)."
    }
    $value = (Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json).$key
    if (-not $value) { throw "$path has no `"$key`": house.example.json shows it." }
    return [string]$value
}

# The Pi's addresses on the home network: the cable first, the Wi-Fi only a backup route.
$PiAddresses = (HouseFact 'desk_cable'), (HouseFact 'desk_wifi')
