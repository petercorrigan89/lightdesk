# The house files (room.json, lights.json and house.json): the Pi's copies are the real ones (ADR 0004). The app's room
# editor saves to the Pi, and a deploy never sends them. This computer keeps its own copies beside the repo (HouseFolder,
# in ..\house.ps1; never in git), so tools see what the house runs, and pi-mirror.json there records each file's
# fingerprint (sha256) as it was on the Pi when last pulled.
#
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-config.ps1 -Status
#       Says whether the Pi's copies, this computer's and the last pull's fingerprints agree. Reads only.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-config.ps1 -Pull
#       Copies the Pi's files to this computer, byte for byte, and updates pi-mirror.json. Changes nothing on the Pi.
#       Refuses, changing nothing, if it would overwrite a change made here that the Pi doesn't have yet.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-config.ps1 -Push lights.json
#       Puts this computer's copy of one file onto the Pi. Needs Peter's yes. Refuses, changing nothing, if the desk is
#       busy, if Desk checks haven't passed for main, or if the Pi's copy changed since the last pull (so nothing the
#       room editor saved is lost). The old file is kept on the Pi, and if the desk doesn't come back with the new one,
#       the old one goes back by itself.
param([switch]$Status, [switch]$Pull, [ValidateSet('room.json', 'lights.json', 'house.json')][string]$Push)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pi-common.ps1')

if (@($Status, $Pull, [bool]$Push | Where-Object { $_ }).Count -ne 1) {
    throw 'Say one of: -Status, -Pull, or -Push room.json|lights.json|house.json'
}

if ($Status) {
    RoomFilesDrift | ForEach-Object { Write-Host $_ }
    exit 0
}

if ($Pull) {
    $mirror = MirrorHashes
    $tmp = Join-Path $env:TEMP "lightdesk-pull-$(Get-Date -Format 'yyyyMMddHHmmss')"
    New-Item -ItemType Directory -Force $tmp | Out-Null
    try {
        $hashes = @{}
        $refused = @()
        foreach ($name in $RoomFiles) {
            $pi = PiFileHash $name
            if (-not $pi) { throw "Can't read the Pi's $name." }
            $hashes[$name] = $pi
            if ($pi -eq 'none') { continue }
            PiCopy "${PiHost}:$PiDesk/$name" (Join-Path $tmp $name)
            $bytes = [IO.File]::ReadAllBytes((Join-Path $tmp $name))
            $null = [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json   # stops here if it isn't JSON
            if ((Get-FileHash -Algorithm SHA256 (Join-Path $tmp $name)).Hash.ToLower() -ne $pi) {
                throw "The Pi's $name changed while it was being pulled. Try again."
            }
            $here = LocalFileHash $name
            if ($here -ne 'none' -and $here -ne $pi -and $here -ne $mirror[$name]) { $refused += $name }
        }
        if ($refused) {
            $refused | ForEach-Object { Write-Host "  - ${_}: this computer's copy has a change the Pi doesn't have." }
            Write-Host 'REFUSED: a pull would overwrite them. Push them (with Peter''s yes) or move them aside first.'
            exit 1
        }
        foreach ($name in $RoomFiles) {
            if ($hashes[$name] -ne 'none') { Copy-Item -Force (Join-Path $tmp $name) (HousePath $name) }
        }
        WriteMirror $hashes
    } finally { Remove-Item -Recurse -Force $tmp }
    Write-Host "Pulled the Pi's house files into $(HouseFolder), and updated pi-mirror.json there."
    $RoomFiles | Where-Object { $hashes[$_] -eq 'none' } | ForEach-Object {
        Write-Host "  The Pi has no $_ yet: this computer's copy stays as it is. With Peter's yes: pi-config.ps1 -Push $_"
    }
    exit 0
}

# -Push: this computer's copy. First the shared check every Pi script uses (PiPreflight, in pi-common.ps1): Desk checks
# passed for main, the desk idle, nothing else running on the Pi, the tools here. It gives the very commit it checked,
# and the Pi's release script comes from that commit, not origin/main by name again (a fetch could move it in between).
# Then the fingerprint, this push's own check: the Pi's copy must still be the one last pulled.
if (-not $MainCheckout) { throw "git isn't installed (or isn't on PATH), and pi-config.ps1 -Push needs it." }
if (-not (MainFetched)) { throw "Can't reach GitHub to fetch origin/main." }
$sha = PiPreflight -What 'the room push' -Ref 'origin/main'
$short = $sha.Substring(0, 7)
$expected = (MirrorHashes)[$Push]
if (-not $expected) {
    Write-Host "  - pi-mirror.json has no fingerprint for ${Push}: pull it first."
    Write-Host 'REFUSED: nothing was sent to the Pi.'
    exit 1
}
$source = HousePath $Push
if (-not (Test-Path -LiteralPath $source)) { throw "There's no $source to push." }
$null = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($source)) | ConvertFrom-Json   # stops here if it isn't JSON
$sending = LocalFileHash $Push

$stamp = Get-Date -Format 'yyyyMMddHHmmss'
$script = Join-Path $env:TEMP 'lightdesk-pi-release.sh'
$busy = Join-Path $env:TEMP 'lightdesk-desk_busy.py'
# Byte for byte from git (Set-Content would change the encoding).
& cmd /c "git -C `"$MainCheckout`" show ${sha}:scripts/pi/pi-release.sh > `"$script`""
if ($LASTEXITCODE -ne 0) { throw "git can't read ${sha}:scripts/pi/pi-release.sh" }
# The busy check goes with it: the Pi asks it again right before it stops the desk.
& cmd /c "git -C `"$MainCheckout`" show ${sha}:scripts/pi/desk_busy.py > `"$busy`""
if ($LASTEXITCODE -ne 0) { throw "git can't read ${sha}:scripts/pi/desk_busy.py" }
$piFile = "/tmp/lightdesk-$stamp-$Push"
$piScript = "/tmp/pi-release-$stamp.sh"
$piBusy = "/tmp/desk_busy-$stamp.py"
try {
    PiCopy $source "${PiHost}:$piFile"
    PiCopy $script "${PiHost}:$piScript"
    PiCopy $busy "${PiHost}:$piBusy"
} finally { Remove-Item -Force $script, $busy -ErrorAction SilentlyContinue }
Write-Host "Putting this computer's $Push onto the Pi (release script from main, $short)..."
$code = PiRelease ("LD_BUSY_CHECK=$piBusy bash $piScript follow config $Push $piFile $expected; code=`$?; " +
    "rm -f $piFile $piScript $piBusy; exit `$code")
if ($code -eq 0) {
    $hashes = MirrorHashes
    $hashes[$Push] = $sending
    WriteMirror $hashes
    Write-Host "The Pi has it, and pi-mirror.json records it."
}
exit $code
