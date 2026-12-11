# Installs the watchdog's service file on the Pi, once, after the deploy that puts the Pi on main
# (docs/reference/pi-onto-main.md). It runs scripts/pi/lightdesk-service-install.sh on the Pi with sudo, so the Pi asks
# for its password. Safe to run again: an unchanged file is left alone, and code from before the watchdog is refused.
# First the shared checks every Pi script uses (PiPreflight, in pi-common.ps1): the version the Pi runs (whose service
# file this installs) is on GitHub's main with Desk checks passed, the desk isn't busy (it gets restarted), nothing
# else is running on the Pi, and ssh is here. Any refusal changes nothing. The Pi asks the desk again right before the
# restart (a test may start while sudo waits for the password). Both ask the one busy check: scripts/pi/desk_busy.py.
# The install runs by itself on the Pi: if the connection drops it carries on, and still puts the old file back if
# the desk doesn't come up. -Result shows how the last install ended.
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-install-service.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\pi\pi-install-service.ps1 -Result    (reads only)
param([switch]$Result)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'pi-common.ps1')

$Logs = "$PiDesk/deploy-logs"

if ($Result) {
    # Reads only: the newest install log on the Pi, when it started, and the exit code it ended with.
    if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) { Write-Host "ssh isn't installed (or isn't on PATH), and -Result needs it to read the Pi."; exit 1 }
    $log =((Pi "ls -1 $Logs/*-service-install.log 2>/dev/null | sort | tail -n 1; true") -join '').Trim()
    if (-not $log) { Write-Host "No service install has run on the Pi yet (nothing in $Logs)."; exit 1 }
    $started = if ($log -match '(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)-service-install\.log$') {
        "$($Matches[1])-$($Matches[2])-$($Matches[3]) $($Matches[4]):$($Matches[5]):$($Matches[6])" } else { 'an unknown time' }
    Write-Host "The last service install started at $started (the Pi's clock). If that's before you ran it, yours never started."
    Write-Host "Its log: $log"
    Pi "cat '$log'" | ForEach-Object { Write-Host "  $_" }
    $code = ((Pi "cat '$log.result' 2>/dev/null; true") -join '').Trim()
    if ($code -eq '') { Write-Host 'It has no result yet: still running, or it was cut off. Look again in a minute.'; exit 4 }
    Write-Host "It ended with exit code $code (0 is a pass; the others: docs/reference/pi-onto-main.md)."
    exit [int]$code
}

# The service file comes from the version the Pi runs, so that's the commit to check: its DEPLOYED record.
$live = if (Get-Command ssh -ErrorAction SilentlyContinue) { PiRuns } else { '' }
if (-not $live) {
    Write-Host "Checking before the service install..."
    Write-Host "  - Can't read which commit the Pi runs ($PiDesk/DEPLOYED), so can't check it passed Desk checks."
    Write-Host '    Is the Pi on, and ssh installed? Was it deployed with pi-deploy.ps1 from main?'
    Write-Host 'REFUSED: nothing was sent to the Pi.'
    exit 1
}
$null = PiPreflight -What 'the service install' -Ref $live

Write-Host "Installing the service file from $($live.Substring(0, 7)), the version the Pi runs..."
# -t gives the Pi a terminal, so sudo can ask for the password here. "follow" runs the install by itself on the Pi
# and prints its log as it goes; the commit makes it refuse if the Pi runs something else by then.
& ssh -t -i $PiKey -o ConnectTimeout=8 -o ServerAliveInterval=15 $PiHost `
    "sudo bash ~/lightdesk/scripts/pi/lightdesk-service-install.sh follow $live"
$code = $LASTEXITCODE
switch ($code) {
    0 { }
    1 { Write-Host 'Not installed: see above. The desk runs as before, on its old service file.' }
    2 { Write-Host 'THE OLD SERVICE FILE COULDN''T BE PUT BACK. It needs someone now: docs/reference/pi-onto-main.md, "If something goes wrong".' }
    3 { Write-Host 'THE DESK ISN''T RUNNING. It needs someone now: docs/reference/pi-onto-main.md, "If something goes wrong".' }
    4 { Write-Host 'It ended without saying how. To see where it got to: pi-install-service.ps1 -Result' }
    255 { Write-Host 'The connection to the Pi dropped. If the install had started, it carries on on the Pi by itself, and still puts the old file back if it must. To see how it ended, in a minute or two: pi-install-service.ps1 -Result' }
    default { Write-Host "It ended unexpectedly ($code). To see how it ended: pi-install-service.ps1 -Result" }
}
exit $code
