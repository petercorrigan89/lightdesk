# Puts the desk's code from git (GitHub's main, or another commit already on it) onto the Pi, safely: the new version
# goes beside the old one, is tried on a spare port with no lights, then the desk is switched over and checked. If it
# doesn't answer it switches back by itself and says so (the work is done by pi-release.sh, on the Pi, so it finishes
# even if the laptop goes away). The desk's own files (state, habits, looks, room, lights...) are never touched.
# See docs/reference/safe-deploys.md. The way back by hand is pi-rollback.ps1.
#
# Before anything reaches the Pi it checks four things, and refuses (changing nothing) unless all are true:
#   1. the commit is on GitHub's main (origin/main), so what runs in the house is what was reviewed and merged;
#   2. GitHub's "Desk checks" passed for that exact commit;
#   3. the desk isn't busy: no colour test or calibration holding the lights, no sun test, no "record tonight".
#      Music playing isn't a reason, only a notice: the lights drop out for a few seconds. If the desk can't be asked,
#      that's a refusal;
#   4. nothing else (a rollback, a room push...) is running on the Pi, and git, gh, ssh and scp are here.
# The checks are the shared ones every Pi script uses: PiPreflight, in pi-common.ps1. And one of its own: the Pi has
# its house.json (the desk won't start without it), which refuses even with -Emergency.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1            (GitHub's main, fetched first)
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1 -Check     (only the checks; changes nothing)
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-deploy.ps1 -Ref some-commit
#   ... -Emergency   deploys even if the checks refuse, except a missing ssh, scp or git, or another job
#                    holding the Pi's lock; says so, and logs it to logs\deploy-guard.log
# Progress prints as it goes; usually about a minute, longer if requirements.txt changed. Leave the window open.
param([string]$Ref = 'origin/main', [switch]$Check, [switch]$Emergency)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pi-common.ps1')

# It fetches GitHub's main first, so origin/main (the default) is GitHub's now, not whatever this laptop last saw.
$sha = PiPreflight -What 'the deploy' -Ref $Ref -CheckOnly:$Check -Emergency:($Emergency -and -not $Check)
# The desk won't start without the Pi's house.json (its addresses; ADR 0004), and a deploy never sends it, so a Pi
# without one is a refusal even in an emergency: put it there first (pi-config.ps1 -Push house.json). Reads only.
$house = PiFileHash 'house.json'
$houseNote = if (-not $house) { "can't ask the Pi whether it has house.json" }
    elseif ($house -eq 'none') { "the Pi has no house.json: put it there first, with Peter's yes (pi-config.ps1 -Push house.json)" }
if ($Check) {
    # Information, not refusals: what the Pi runs (the record and the live desk itself), and whether this computer's
    # copies of the house files still match the Pi's own (ADR 0004; a deploy never sends them either way).
    Write-Host 'What the Pi runs:'
    DeployedReport 'origin/main' | ForEach-Object { Write-Host "  $_" }
    Write-Host 'The service file:'
    Write-Host "  $(ServiceReport)"
    Write-Host 'The room files:'
    RoomFilesDrift | ForEach-Object { Write-Host "  $_" }
    if ($houseNote) { Write-Host "  - $houseNote."; exit 1 }
    if (-not $sha) { exit 1 }
    exit 0
}
if ($houseNote) {
    Write-Host "  - $houseNote."
    Write-Host 'REFUSED: nothing was sent to the Pi.'
    exit 1
}
$commit = (& git -C $MainCheckout rev-parse --short $sha).Trim()

$stamp = Get-Date -Format 'yyyyMMddHHmmss'
$tar = Join-Path $env:TEMP 'lightdesk-deploy.tar'
Write-Host "Packing $Ref ($commit)..."
& git -C $MainCheckout archive --prefix=./ -o $tar $sha
if ($LASTEXITCODE -ne 0) { throw "git archive $Ref failed" }
Write-Host "Copying to the Pi..."
$piTar = "/tmp/lightdesk-deploy-$stamp.tar"
$piScript = "/tmp/pi-release-$stamp.sh"
$piBusy = "/tmp/desk_busy-$stamp.py"
PiCopy $tar "${PiHost}:$piTar"
Remove-Item $tar

# The release script is the commit's own, taken from the copy just sent, not this folder's (which could be an
# unmerged branch's): what runs on the Pi is what was checked above. It gets the whole commit, checks the code says the
# same (git archive wrote it in) and records it in DEPLOYED. The busy check (desk_busy.py) is the commit's own too: the
# Pi asks it again right before it stops the desk.
$code = PiRelease ("if tar -xOf $piTar ./scripts/pi/pi-release.sh > $piScript && " +
    "tar -xOf $piTar ./scripts/pi/desk_busy.py > $piBusy; then LD_BUSY_CHECK=$piBusy bash $piScript follow deploy " +
    "$piTar $sha; code=`$?; else echo '$commit has no scripts/pi/pi-release.sh or scripts/pi/desk_busy.py'; code=1; fi; " +
    "rm -f $piTar $piScript $piBusy; exit `$code")
if ($code -ne 0) { exit $code }
