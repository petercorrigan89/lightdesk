# Colour-match test: the bar and the sconce nearest it (the Right sconce, per the Pi's room.json) side by side, every
# other light held off. Part 1: the bar holds the embers red, the sconce steps through deeper reds. Part 2: the bar
# holds the soft white (3200 K), the sconce steps through whites, warmer to cooler. Peter picks the number that
# matches best in each; the answers are saved with the exact numbers sent to the lights (data\colour-match-<date>.json).
# It goes through the desk (/api/colour-test, lightdesk/colourtest.py): the show keeps running underneath and the
# room glides back to it at the end. The desk lets go by itself a minute after the last word from this script, so a
# crash or a closed window can't leave the room stuck. Refused while music plays or the sun test runs.
# Each light's colour profile (lightdesk/colour_profiles.json) applies as in the show: the steps are the desk's colours,
# and the saved "wire" numbers are what each light's LEDs were actually sent, after its profile.
# Run:   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\colour-match-test.ps1
#   -DryRun   every step and every call to the desk, with made-up key presses, changing no light
#   -Sconce   another light to compare against the bar (default sconceR)
# Silent; opens no windows.
param([switch]$DryRun, [string]$PiAddress = "", [string]$Sconce = "sconceR")
$ErrorActionPreference = "Stop"

$KEEPALIVE = 15        # seconds between refreshes of the hold (the desk lets go 60 s after the last one)
$HOLD = 60

. "$PSScriptRoot\desk-common.ps1"   # Find-Desk, Send-Desk, Wait-Back: the desk on the Pi

# What a candidate asks the desk for: rgb (three numbers) or kelvin, and brightness.
function Ask($c) {
    $a = @{ brightness = $c.brightness }
    if ($c.rgb) { $a["rgb"] = @($c.rgb) } else { $a["kelvin"] = $c.kelvin }
    return $a
}

function Show-Pair($bar, $cand) {
    $lights = @{ bar = (Ask $bar) }
    $lights[$Sconce] = (Ask $cand)
    return Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "show"; lights = $lights; others = "off"; seconds = $HOLD }
}

# Big digits, so the number can be read from across the room.
$FONT = @{
    '0' = @(' ### ', '#   #', '#   #', '#   #', ' ### '); '1' = @('  #  ', ' ##  ', '  #  ', '  #  ', ' ### ')
    '2' = @(' ### ', '#   #', '  ## ', ' #   ', '#####'); '3' = @('#### ', '    #', ' ### ', '    #', '#### ')
    '4' = @('#   #', '#   #', '#####', '    #', '    #'); '5' = @('#####', '#    ', '#### ', '    #', '#### ')
    '6' = @(' ### ', '#    ', '#### ', '#   #', ' ### '); '7' = @('#####', '    #', '   # ', '  #  ', '  #  ')
    '8' = @(' ### ', '#   #', ' ### ', '#   #', ' ### '); '9' = @(' ### ', '#   #', ' ####', '    #', ' ### ')
}
function Write-Big([int]$n) {
    $digits = "$n".ToCharArray()
    for ($row = 0; $row -lt 5; $row++) {
        $line = ($digits | ForEach-Object { $FONT["$_"][$row] }) -join '  '
        Write-Host ("        " + ($line -replace '#', [string][char]0x2588))
    }
}

# Key presses: the real keyboard, or (a dry run) a made-up list.
$script:fake = New-Object System.Collections.Queue
function Read-Press {
    if ($DryRun) {
        if ($script:fake.Count -eq 0) { return @{ kind = "quit" } }
        $k = $script:fake.Dequeue()
        Write-Host "  (dry run: pressing $($k.say))"
        return $k
    }
    while (-not [Console]::KeyAvailable) {
        Start-Sleep -Milliseconds 100
        if (((Get-Date) - $script:lastShow).TotalSeconds -ge $KEEPALIVE) { return @{ kind = "refresh" } }
    }
    $k = [Console]::ReadKey($true)
    if ($k.Key -eq "C" -and ($k.Modifiers -band [ConsoleModifiers]::Control)) { return @{ kind = "quit" } }
    if ($k.Key -eq "Enter") { return @{ kind = "enter" } }
    if ($k.Key -eq "Backspace") { return @{ kind = "backspace" } }
    if ($k.Key -eq "B") { return @{ kind = "back" } }
    if ($k.Key -eq "Q" -or $k.Key -eq "Escape") { return @{ kind = "quit" } }
    if ($k.KeyChar -match '^[0-9]$') { return @{ kind = "digit"; digit = "$($k.KeyChar)" } }
    return @{ kind = "other" }
}

function Describe($c) {
    if ($c.rgb) { $col = "red $($c.rgb[0]), green $($c.rgb[1]), blue $($c.rgb[2])" } else { $col = "$($c.kelvin) K white" }
    return "$($c.words) - $col, brightness $($c.brightness)%"
}

# One part: the bar holds $bar, the sconce steps through $cands. Gives the number picked (0 = none match).
function Run-Part([string]$title, $bar, $cands, $simulated) {
    if ($DryRun) { foreach ($k in $simulated) { $script:fake.Enqueue($k) } }
    $n = $cands.Count
    Write-Host ""
    Write-Host "==================================================================" -ForegroundColor White
    Write-Host "  $title" -ForegroundColor White
    Write-Host "  Bar holds: $(Describe $bar)"
    Write-Host "==================================================================" -ForegroundColor White
    $i = 0
    $typed = ""
    $redraw = $true
    while ($true) {
        if ($redraw) {
            $st = Show-Pair $bar $cands[$i]
            $script:lastShow = Get-Date
            $script:shown[$i] = $st
            Write-Host ""
            Write-Host "  SCONCE NOW SHOWING:  $($i + 1)  of  $n" -ForegroundColor White
            Write-Big ($i + 1)
            Write-Host "  $(Describe $cands[$i])"
            Write-Host ""
            Write-Host "  Enter = next    B = back    type a number then Enter = that one matches    0 then Enter = none match    Q = quit"
            $redraw = $false
        }
        $k = Read-Press
        switch ($k.kind) {
            "refresh" { $null = Show-Pair $bar $cands[$i]; $script:lastShow = Get-Date }
            "quit" { throw "QUIT" }
            "digit" { $typed += $k.digit; Write-Host "  Number so far: $typed   (Enter to pick it, Backspace to undo)" }
            "backspace" { if ($typed) { $typed = $typed.Substring(0, $typed.Length - 1); Write-Host "  Number so far: $(if ($typed) { $typed } else { '(none)' })" } }
            "back" {
                $typed = ""
                if ($i -eq 0) { Write-Host "  Already on the first one." } else { $i--; $redraw = $true }
            }
            "enter" {
                if ($typed -eq "") {
                    if ($i -eq $n - 1) { Write-Host "  That was the last one - back to number 1."; $i = 0 } else { $i++ }
                    $redraw = $true
                } else {
                    $pick = -1; $null = [int]::TryParse($typed, [ref]$pick)
                    $typed = ""
                    if ($pick -ge 0 -and $pick -le $n) { return $pick }
                    Write-Host "  That's not one of the numbers - pick 1 to $n, or 0 for none."
                }
            }
        }
    }
}

# Part 1: the embers red. The sconce goes deeper red (less green), then two at a lower brightness, in case the bar's
# red looks stronger.
$EMBERS = @{ rgb = @(255, 36, 0); brightness = 50; words = "embers red" }
$REDS = @(
    @{ rgb = @(255, 45, 0); brightness = 50; words = "red-orange (what the sconce gets today)" }
    @{ rgb = @(255, 32, 0); brightness = 50; words = "a little deeper red" }
    @{ rgb = @(255, 22, 0); brightness = 50; words = "deeper red" }
    @{ rgb = @(255, 14, 0); brightness = 50; words = "deeper red again" }
    @{ rgb = @(255, 8, 0); brightness = 50; words = "nearly pure red" }
    @{ rgb = @(255, 3, 0); brightness = 50; words = "almost pure red" }
    @{ rgb = @(255, 0, 0); brightness = 50; words = "pure red" }
    @{ rgb = @(255, 14, 0); brightness = 35; words = "deeper red, dimmer" }
    @{ rgb = @(255, 8, 0); brightness = 35; words = "nearly pure red, dimmer" }
)
# Part 2: the soft white. Warmer to cooler; number 4 is 3200 K made from the red, green and blue LEDs only, number 5
# is 3200 K on the white LEDs (what the sconce gets today).
$SOFT = @{ kelvin = 3200; brightness = 50; words = "soft white" }
$WHITES = @(
    @{ kelvin = 2400; brightness = 50; words = "very warm white" }
    @{ kelvin = 2700; brightness = 50; words = "warm white" }
    @{ kelvin = 3000; brightness = 50; words = "soft white, a touch warmer" }
    @{ rgb = @(255, 184, 123); brightness = 50; words = "soft white from red+green+blue only (no white LEDs)" }
    @{ kelvin = 3200; brightness = 50; words = "soft white on the white LEDs (what the sconce gets today)" }
    @{ kelvin = 3500; brightness = 50; words = "a touch cooler white" }
    @{ kelvin = 4000; brightness = 50; words = "cooler white" }
    @{ kelvin = 3000; brightness = 70; words = "soft white, a touch warmer, brighter" }
)

function Fake([string]$kind, [string]$say, [string]$digit = "") { return @{ kind = $kind; say = $say; digit = $digit } }
function Simulate($count, [int]$pick) {
    $keys = @(Fake "refresh" "nothing for 15 s (the keep-alive)")
    for ($j = 1; $j -lt $count; $j++) { $keys += Fake "enter" "Enter" }
    $keys += Fake "back" "B"
    foreach ($d in "$pick".ToCharArray()) { $keys += Fake "digit" "$d" "$d" }
    $keys += Fake "enter" "Enter"
    return $keys
}

function Answer([string]$part, $bar, $cands, [int]$pick) {
    $a = [ordered]@{ part = $part; bar = (Ask $bar); barWords = $bar.words; picked = $pick }
    if ($pick -eq 0) { $a["match"] = "none of them" } else {
        $c = $cands[$pick - 1]
        $a["match"] = Describe $c
        $a["sconce"] = (Ask $c)
    }
    # The exact numbers that went to each light for the pick (the desk's own wire numbers).
    $st = $script:shown[[math]::Max(0, $pick - 1)]
    if ($pick -gt 0 -and $st) {
        $a["wire"] = [ordered]@{}
        foreach ($l in $st.lights) { $a["wire"][$l.id] = [ordered]@{ name = $l.name; shows = $l.shows; wire = $l.wire } }
    }
    return $a
}

if ($Sconce -eq "bar") { Write-Host "Pick a light other than the bar to compare against it (-Sconce)."; exit 1 }
$SconceName = @{ sconceR = "Right sconce"; sconceL = "Left sconce" }[$Sconce]
if (-not $SconceName) { $SconceName = $Sconce }
$desk = Find-Desk $PiAddress
$pre = Invoke-RestMethod -Uri "$desk/api/colour-test" -TimeoutSec 10
if ($pre.refusal) { Write-Host "Can't start the colour test: $($pre.refusal)." -ForegroundColor White; exit 1 }
if ($pre.running) { Write-Host "A colour test is already holding the lights - wait a minute for it to let go, then run this again."; exit 1 }

Write-Host ""
Write-Host "COLOUR-MATCH TEST$(if ($DryRun) { '  (DRY RUN: no light changes)' })" -ForegroundColor White
Write-Host "The bar and the $SconceName stay on; every other light goes off until the end. About 5-10 minutes."
Write-Host "Look at the bar and the sconce together. Q or Ctrl+C stops at any time and puts the lights back."

if (-not $DryRun) { [Console]::TreatControlCAsInput = $true }    # Ctrl+C read as a key, so the lights always go back
$answers = @()
$quit = $false
$script:lastShow = Get-Date
try {
    $script:shown = @{}
    $p1 = Run-Part "PART 1 of 2: RED - which sconce red matches the bar's red?" $EMBERS $REDS (Simulate $REDS.Count 3)
    $answers += Answer "red" $EMBERS $REDS $p1
    Write-Host ""
    Write-Host "  Part 1 answer: $(if ($p1 -eq 0) { 'none match' } else { "number $p1" })" -ForegroundColor White

    $script:shown = @{}
    $p2 = Run-Part "PART 2 of 2: WHITE - which sconce white matches the bar's white?" $SOFT $WHITES (Simulate $WHITES.Count 5)
    $answers += Answer "white" $SOFT $WHITES $p2
    Write-Host ""
    Write-Host "  Part 2 answer: $(if ($p2 -eq 0) { 'none match' } else { "number $p2" })" -ForegroundColor White
} catch {
    if ($_.Exception.Message -eq "QUIT") { $quit = $true } else { Write-Host ""; Write-Host "Stopped: $($_.Exception.Message)" }
} finally {
    if (-not $DryRun) { [Console]::TreatControlCAsInput = $false }
    Write-Host ""
    Write-Host "Putting the lights back (about 3 seconds)..."
    try { $null = Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "stop" } } catch { Write-Host "  (the desk didn't answer the stop: it lets go by itself within a minute)" }
    if (-not $DryRun) { $null = Wait-Back $desk "colour-test" 20 500 }
}

if ($quit) { Write-Host "Stopped before the end - nothing saved." }
if ($answers.Count -gt 0) {
    $stamp = Get-Date -Format "yyyy-MM-dd"
    if ($DryRun) { $file = Join-Path $env:TEMP "colour-match-$stamp-dryrun.json" }
    else {
        $dir = Join-Path $PSScriptRoot "..\data"
        if (-not (Test-Path $dir)) { $null = New-Item -ItemType Directory -Path $dir }
        $file = Join-Path $dir "colour-match-$stamp.json"
        if (Test-Path $file) { $file = Join-Path $dir "colour-match-$(Get-Date -Format 'yyyy-MM-dd-HHmm').json" }
    }
    $saved = [ordered]@{ when = (Get-Date -Format "yyyy-MM-dd HH:mm"); dryRun = [bool]$DryRun; sconce = $Sconce; answers = $answers }
    [System.IO.File]::WriteAllText($file, ($saved | ConvertTo-Json -Depth 8))
    Write-Host ""
    Write-Host "YOUR ANSWERS (saved to $((Resolve-Path $file).Path)):" -ForegroundColor White
    foreach ($a in $answers) { Write-Host "  $($a.part): picked $($a.picked) - $($a.match)   (bar: $($a.barWords))" }
}
Write-Host ""
Write-Host "Colour test finished - lights back to normal." -ForegroundColor White
