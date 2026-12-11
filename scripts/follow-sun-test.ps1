# Follows the sun, sped up on the real bulbs: up to about 5 minutes from the real time, on through sunset into
# firelight and late night, then back to the real time by itself (lightdesk/clock.py). The room plays Living for the
# run (the house holds still) and goes back to what it was doing after. Nothing is set or saved on the desk.
# Needs Follows the sun showing, the lights on and no music playing.
# Run:   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\follow-sun-test.ps1
#   -From 13:00   play it from that hour instead of the real time, at any time of day: the lights glide there first
#                 (up to 30 seconds), then the run is the one that starts then (13:00: the afternoon, sunset, evening)
#   -Stop    stop a run that's going (the lights glide back to the real time in about 20 seconds)
# Ctrl+C stops it too. Silent; opens no windows.
param([switch]$Stop, [string]$PiAddress = "", [string]$From = "")
$ErrorActionPreference = "Stop"

. "$PSScriptRoot\desk-common.ps1"   # Find-Desk, Send-Desk, Wait-Back: the desk on the Pi
function Send-Action([string]$action, [hashtable]$more = @{}) {
    return Send-Desk $desk "follow-sun-test" (@{ action = $action } + $more)
}

# What each light is being sent right now (the desk's own output numbers), one line each.
function Show-Lights($st) {
    foreach ($l in $st.lights) { Write-Host ("      {0,-14} {1}" -f $l.name, $l.shows) }
}

$desk = Find-Desk $PiAddress

if ($Stop) {
    $st = Send-Action "stop"
    if ($st.running) {
        Write-Host "Stopped: gliding back to the real time, about $([int]$st.secondsLeft) s (nothing shows until then)."
        $st = Wait-Back $desk "follow-sun-test"
        if ($st) { Write-Host "Back on real time. The lights now:"; Show-Lights $st }
        else { Write-Host "No answer from the desk: the run ends by itself (a restart also ends it)." }
    } else { Write-Host "No test run was going: the lights are on the real time." }
    exit 0
}

$st = if ($From) { Send-Action "start" @{ from = $From } } else { Send-Action "start" }
Write-Host "Follows the sun test: about $([math]::Ceiling($st.secondsLeft / 60)) minutes. Ctrl+C stops it." -ForegroundColor White
$finished = $false
$lastPart = ""
$missed = 0
try {
    while ($true) {
        if (-not $st.running) { $finished = $true; break }
        if ($missed -eq 0) {
            if ($st.part -ne $lastPart) { Write-Host ""; Write-Host "== $($st.part) ==" -ForegroundColor White; $lastPart = $st.part }
            Write-Host ("  {0}   ({1} s left)" -f $st.clock, [int]$st.secondsLeft)
            Show-Lights $st
        }
        Start-Sleep -Seconds 2
        try { $st = Invoke-RestMethod -Uri "$desk/api/follow-sun-test" -TimeoutSec 10; $missed = 0 }
        catch {
            $missed++
            Write-Host "  (no answer from the desk, trying again)"
            # About a minute of silence: the desk is down or restarting, which puts it back on the real time anyway.
            if ($missed -ge 5) { throw "Lost the desk for about a minute: the run ends by itself (a restart also ends it)." }
        }
    }
} finally {
    if (-not $finished) {
        # Ctrl+C or an error: don't leave the clock running fast.
        # (This runs on Ctrl+C too: the script waits here until the lights are really back.)
        try {
            $null = Send-Action "stop"
            Write-Host "Stopped: the lights glide back to the real time, about 20 seconds (nothing shows until then)."
            $st = Wait-Back $desk "follow-sun-test"
        } catch { $st = $null }
        if (-not $st) {
            Write-Host "Couldn't confirm it stopped: run  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\follow-sun-test.ps1 -Stop  (it also ends by itself)."
        }
    }
    if ($st) {
        Write-Host ""
        Write-Host "Back on real time - test finished. The lights now:" -ForegroundColor White
        Show-Lights $st
    }
}
