# Photo test: the Follows-the-sun / evening firelight looks held still one at a time, so the bulbs and the bar can be
# photographed side by side: about 17:00, 20:00, 22:00 and 23:30, plus today's white-to-firelight handover when it
# falls between them (the desk lists the steps: /api/follow-sun-test "photoSteps", lightdesk/clock.py photo_hours).
# Each step is the desk's own clock held at that hour ({"action": "hold"}), so every light gets exactly what the show
# sends then, through the normal outputs and each light's colour profile. The room plays Living for the test (as the
# sun test does) and goes back to what it was doing after. A step lets go by itself 10 minutes after the last word from
# this script, so a closed laptop can't leave the room stuck. Needs Follows the sun showing, the lights on, no music.
# Run:   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\sun-photo-test.ps1
#   -DryRun   every step and every call to the desk, with made-up key presses, changing no light
# Keys: Enter = next step, B = back a step, Q (or Ctrl+C) = quit. Silent; opens no windows.
param([switch]$DryRun, [string]$PiAddress = "")
$ErrorActionPreference = "Stop"

$SETTLE = 10           # seconds after the clock reaches a step, for the lights' own glides to finish
$CHECK = 5             # seconds between looks at the desk while waiting for a key

. "$PSScriptRoot\desk-common.ps1"   # Find-Desk, Send-Desk, Wait-Back: the desk on the Pi

function Get-Status { return Invoke-RestMethod -Uri "$desk/api/follow-sun-test" -TimeoutSec 10 }

# A key within $seconds: "enter", "back", "quit", or "" (none). A dry run takes the next made-up one.
$script:fake = New-Object System.Collections.Queue
function Wait-Key([double]$seconds) {
    if ($DryRun) {
        if ($script:fake.Count -eq 0) { return "quit" }
        $k = $script:fake.Dequeue()
        Write-Host "  (dry run: pressing $k)"
        return $k
    }
    $until = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $until) {
        if ([Console]::KeyAvailable) {
            $k = [Console]::ReadKey($true)
            if ($k.Key -eq "C" -and ($k.Modifiers -band [ConsoleModifiers]::Control)) { return "quit" }
            if ($k.Key -eq "Q" -or $k.Key -eq "Escape") { return "quit" }
            if ($k.Key -eq "Enter") { return "enter" }
            if ($k.Key -eq "B") { return "back" }
        }
        Start-Sleep -Milliseconds 100
    }
    return ""
}

# Hold the clock at a step and wait until the lights are there. False if Q was pressed while waiting.
function Hold-Step($step) {
    $null = Send-Desk $desk "follow-sun-test" -DryRun:$DryRun @{ action = "hold"; hour = [double]$step.hour }
    if ($DryRun) { return $true }
    for ($t = 0; $t -lt 60; $t++) {
        if ((Wait-Key 1) -eq "quit") { return $false }
        try { $st = Get-Status } catch { $st = $null }
        if ($st -and $st.holding) { return ((Wait-Key $SETTLE) -ne "quit") }
    }
    throw "The desk didn't reach $($step.clock) within a minute."
}

$desk = Find-Desk $PiAddress
$pre = Get-Status
if ($pre.running) { Write-Host "A sun test is already running - wait for it to finish (or stop it), then run this again."; exit 1 }
$steps = @($pre.photoSteps)
$n = $steps.Count
if ($DryRun) {
    # Back on the first step, on, back, then on to the end.
    foreach ($k in @("back", "enter", "back") + @("enter") * $n) { $script:fake.Enqueue($k) }
}

Write-Host ""
Write-Host "SUN PHOTO TEST$(if ($DryRun) { '  (DRY RUN: no light changes)' })" -ForegroundColor White
Write-Host "$n steps: $(($steps | ForEach-Object { $_.clock }) -join ', '). Enter = next, B = back, Q = quit."
if (-not $DryRun) { [Console]::TreatControlCAsInput = $true }    # Ctrl+C read as a key, so the lights always go back
try {
    $i = 0
    $script:gone = $false
    $hold = $true
    while ($i -lt $n) {
        $step = $steps[$i]
        if ($hold) {
            Write-Host "  (going to $($step.clock)...)"
            if (-not (Hold-Step $step)) { break }
            Write-Host "Step $($i + 1) of $n - $($step.clock) look holding. Take your photo, then press Enter." -ForegroundColor White
        }
        $k = Wait-Key $CHECK
        if ($k -eq "quit") { break }
        if ($k -eq "enter") { $hold = $true; if ($script:gone) { $script:gone = $false } else { $i++ }; continue }
        if ($k -eq "back") {
            if ($i -eq 0) { Write-Host "  Already on the first step."; $hold = $script:gone; $script:gone = $false; continue }
            $script:gone = $false; $hold = $true; $i--; continue
        }
        $hold = $false
        if (-not $DryRun -and -not $script:gone) {
            try { $st = Get-Status } catch { $st = $null }
            if ($st -and -not $st.holding) {
                $script:gone = $true
                Write-Host "  The lights went back to normal after 10 minutes. Press Enter to hold $($step.clock) again, or Q to quit."
            }
        }
    }
} catch {
    Write-Host ""
    Write-Host "Stopped: $($_.Exception.Message)"
} finally {
    if (-not $DryRun) { [Console]::TreatControlCAsInput = $false }
    Write-Host ""
    Write-Host "Putting the lights back (about 20 seconds, nothing shows until then)..."
    $back = $false
    try { $null = Send-Desk $desk "follow-sun-test" -DryRun:$DryRun @{ action = "stop" }; $back = $DryRun -or [bool](Wait-Back $desk "follow-sun-test") } catch {}
    if ($back) { Write-Host "Photo test finished - lights back to normal." -ForegroundColor White }
    else { Write-Host "Couldn't confirm the lights went back: run  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\follow-sun-test.ps1 -Stop  (they also go back by themselves within 10 minutes)." }
}
