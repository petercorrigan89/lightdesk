# Switches the Pi's desk back to the version before. The desk's own files aren't touched, it checks the desk answers,
# and if the version it went to doesn't work it returns to the one it came from. Run it again to return.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-rollback.ps1              (back one version)
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-rollback.ps1 -List        (the versions kept, changes nothing)
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-rollback.ps1 -To <name>   (a kept version, by its name in -List)
#   ... -Emergency   goes back even if the checks refuse (GitHub can't be reached, a colour test running...), except
#                    a missing ssh, scp or git, or another job holding the Pi's lock; says so, and logs it
# Before it changes anything it runs the shared check every Pi script uses (PiPreflight, in pi-common.ps1): the release
# script is GitHub's main's with Desk checks passed, the desk isn't busy (a desk that's down is fine: that's often why
# you're rolling back), nothing else is running on the Pi, and the tools are here.
param([switch]$List, [string]$To = '', [switch]$Emergency)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pi-common.ps1')

$action = 'list'
$sha = $null
if (-not $List) {
    $sha = PiPreflight -What 'the rollback' -Ref 'origin/main' -DeskMayBeDown -Emergency:$Emergency
    $action = "follow back $To"
}
# GitHub's main's copy of the script, from the very commit checked above (not origin/main by name again, which a fetch
# could move in between; for -List, which changes nothing, origin/main as it is), not this folder's (which could be an
# unmerged branch's), and not the Pi's, so a damaged version there can't get in the way of leaving it. Byte for byte
# (Set-Content would change it).
$from = if ($sha) { $sha } else { 'origin/main' }
# The busy check (desk_busy.py) goes with it: the Pi asks it again right before it stops the desk.
$stamp = Get-Date -Format 'yyyyMMddHHmmss'
$local = Join-Path $env:TEMP 'lightdesk-pi-release.sh'
$localBusy = Join-Path $env:TEMP 'lightdesk-desk_busy.py'
& cmd /c "git -C `"$MainCheckout`" show ${from}:scripts/pi/pi-release.sh > `"$local`""
if ($LASTEXITCODE -ne 0) { throw "git can't read ${from}:scripts/pi/pi-release.sh" }
& cmd /c "git -C `"$MainCheckout`" show ${from}:scripts/pi/desk_busy.py > `"$localBusy`""
if ($LASTEXITCODE -ne 0) { throw "git can't read ${from}:scripts/pi/desk_busy.py" }
$piScript = "/tmp/pi-release-$stamp.sh"
$piBusy = "/tmp/desk_busy-$stamp.py"
try {
    PiCopy $local "${PiHost}:$piScript"
    PiCopy $localBusy "${PiHost}:$piBusy"
} finally { Remove-Item -Force $local, $localBusy -ErrorAction SilentlyContinue }
$code = PiRelease "LD_BUSY_CHECK=$piBusy bash $piScript $action; code=`$?; rm -f $piScript $piBusy; exit `$code"
if ($code -ne 0) { exit $code }
