# Calibration capture: one light at a time held on one known colour, every other light off (the bar too), and the
# phone on the tripod photographs it over adb. For matching the Athom bulbs to the bar (lightdesk/colour_profiles.json).
# Each step: the desk holds the light (/api/colour-test, lightdesk/colourtest.py), waits, fires the camera, waits for the
# new JPG and its DNG (same name, in /sdcard/DCIM/Camera; the DNG comes a few seconds later), pulls both once the DNG
# has stopped growing, checks each copy is whole (same size as on the phone), deletes them from the phone and names
# them by light and step. Before the first shot it sets the phone up (Set-UpPhone): keeps the screen on while plugged
# in (put back at the end), opens the Samsung camera, RAW copies on, shutter sound off, PRO mode at ISO 50, the pass's
# SPEED, WB 5000K, focus locked on the centre (MF), then reads it all back. It never unlocks the phone, never changes
# the zoom, and stops with a plain message if anything can't be set. A manifest
# (manifest.csv) lists each shot: light, step, the exact numbers the light's LEDs were sent, the files.
# Steps:  dark          every light off
#         sun_step      what Follows the sun sends that light at that time ("HH:MM"), through its colour profile
#         sun_step full the same colour at full level (brightest channel 255), fine enough to fit a correction from
#         sun_step brightness  that colour at a share (0-1) of it, as the desk's master fader scales the show
#         raw           exact LED levels past the profile: the bar r,g,b; a WLED bulb r,g,b,warm white,cool white
# Two exposure passes. Pass 1 at -Speed: everything at level 16 (or 10%) and up. Then the script turns the camera to
# -SlowSpeed itself, and pass 2 shoots a fresh dark frame and every dim step, 3 shots each, so the dim ones are bright
# enough to measure. Each JPG's EXIF exposure time is checked against its pass: a wrong shutter stops the run. The
# manifest lists the shutter of each shot.
# The desk lets go by itself a minute after the last step; the script also lets go at the end, on an error and on
# Ctrl+C. Refused while music plays or the sun test runs.
# Run:   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\calibration-capture.ps1
#   -DryRun   asks the desk with dry_run (no light changes) and prints the phone commands instead of running them
#   -Sconce   the bulb to shoot next to the bar (default sconceR)
#   -Wait     seconds between the light settling and the shot (default 2)
#   -Speed    pass 1's camera SPEED, as the camera shows it (default 1/15; before 26 Nov it was set by hand at 1/1000)
#   -SlowSpeed  pass 2's SPEED (default 1)
#   -OutDir   where the photos and the manifest go (default data\calibration-<date-time>)
#   -ConfirmRound  the dark-room confirmation round instead (Build-ConfirmRound): dark, the bar and the sconce at each sun
#                  step (real and full), then each alone at 4941 K and 4500 K, then the sconce at 4941 K again; every step
#                  shot twice, all at pass 1, so the shutter never changes
#   -PairRound  the pair round for the camera fit instead (Build-PairRound): the 12 anchor colours on one light per
#               bulb model (the bar and -Sconce; -Bulb too if it is another model), each alone, at full, mid and low
#               level; every step shot twice, all at pass 1
#   -HitRound  the hit round instead (Build-HitRound): the colours of scripts/hit-round.json (lightdesk/hitround.py:
#              six deep favez colours, each as itself and at four shares paler, as a hit lifts it, and the colours of
#              Lavender haze and Neon night) on the bar and -Sconce, each alone, at the file's level; every step twice.
#              The bar, and the sconce wherever its white LEDs are lit, at pass 1; the sconce's colour-only steps
#              (its colour LEDs give a tenth of the bar's light, lost in noise at 1/15) at pass 2, where -SlowSpeed
#              is 1/2 unless given (8x: their brightest reach about the bar's level at pass 1, so nothing clips)
#   -Bulb     a further light for the pair round, only when its model differs from the bar's and the sconce's
#             (default none; the models are read from the desk's own lights.json on the Pi)
# Silent; opens no windows.
param([switch]$DryRun, [switch]$ConfirmRound, [switch]$PairRound, [switch]$HitRound, [string]$PiAddress = "", [string]$Sconce = "sconceR",
      [string]$Bulb = "", [double]$Wait = 2, [string]$OutDir = "", [string]$Speed = "1/15", [string]$SlowSpeed = "1")
$ErrorActionPreference = "Stop"
$ADB = "C:\dev\android-sdk\platform-tools\adb.exe"
$SERIAL = "RFCW90VW5VR"
$CAMERA = "/sdcard/DCIM/Camera"
$HOLD = 60             # seconds the desk holds each step if it hears nothing more
$SHOT_TIMEOUT = 20     # seconds to wait for the phone's new JPG and DNG
$DNG_SETTLE = 30       # seconds, at most, for the DNG to stop growing
$CAMERA_APP = "com.sec.android.app.camera"
$PRO_LABELS = @("ISO", "SPEED")   # words PRO mode shows on screen (uiautomator text/content-desc); all must be there
if ($HitRound -and -not $PSBoundParameters.ContainsKey("SlowSpeed")) { $SlowSpeed = "1/2" }   # see -HitRound
$SHUTTERS = @{ 1 = $Speed; 2 = $SlowSpeed }   # each pass's camera SPEED, as the camera shows it; the setup sets it
# Chosen from test shots (26 Nov, dark room, ISO 50): at 1/15 the brightest wall (the halo around the sconce at full)
# peaks at about 245 of 255 in the JPG without clipping; only the sconce's shade and the bar's LEDs themselves clip.
# Pass 2 at 1 s is 16x: raw level 8 (1/32 of full) then lands at about half of a full shot, so nothing clips; 2 s would.
$PRO_ISO = "50"; $PRO_WB = "5000K"            # fixed for every shot (WB never auto, so shots compare)
$RAW_SETTING = "Pro mode picture format"; $RAW_FORMAT = "RAW and JPEG formats"   # camera settings > Photo format
$SILENT_STREAMS = @(1, 7)                     # system and system-enforced volume: the shutter sound plays on these

# The round, in order. Edit freely: light = a light id, then one of
#   dark = $true  |  sun_step = "HH:MM" (and full = $true for its full-level twin, or brightness = 0-1)  |  raw = @(levels)
#   |  kelvin = n (a white at that colour temperature, brightness 100, through the light's profile as the desk sends it)
#   |  rgb = @(r, g, b) (a colour, brightness 100, through the light's profile likewise); with kelvin or rgb, level = 1-100
#      sets the brightness instead of 100
# and pass = 2 (with shots = 3) for the dim steps shot at the slow shutter. Pass 2 steps come after all pass 1 steps.
$SUN_STEPS = @("17:00", "18:25", "20:00", "22:00", "23:30")
$RAMP = @(128, 64, 32, 16)             # red alone and green alone, pass 1 (255 is raw-R / raw-G)
$DIM_RAMP = @(8, 4, 2, 1)              # pass 2
$DIM_STEP = "23:30"                    # the sun step dimmed by the master
$BRIGHTNESS = @(0.5, 0.25, 0.10)       # pass 1 (100% is sun-2330)
$DIM_BRIGHTNESS = @(0.05, 0.02)        # pass 2
function Get-RawLevels([string]$light, [int]$channel, [int]$v) {   # channel 0 = red, 1 = green
    $levels = if ($light -eq "bar") { @(0, 0, 0) } else { @(0, 0, 0, 0, 0) }
    $levels[$channel] = $v
    return ,$levels
}
function Add-Dimming($lights, $ramp, $shares, [int]$pass, [int]$shots) {
    $out = @()
    foreach ($light in $lights) {
        foreach ($v in $ramp) {
            $out += @{ light = $light; name = "R-$v"; raw = (Get-RawLevels $light 0 $v); pass = $pass; shots = $shots }
            $out += @{ light = $light; name = "G-$v"; raw = (Get-RawLevels $light 1 $v); pass = $pass; shots = $shots }
        }
        foreach ($b in $shares) {
            $out += @{ light = $light; name = ("sun-{0}-{1}pct" -f ($DIM_STEP -replace ':', ''), [math]::Round($b * 100))
                       sun_step = $DIM_STEP; brightness = $b; pass = $pass; shots = $shots }
        }
    }
    return $out
}
function Get-SunSteps {      # the bar, then the sconce, at each sun step, real and at full
    $out = @()
    foreach ($light in @("bar", $Sconce)) {
        foreach ($t in $SUN_STEPS) {
            $name = "sun-" + ($t -replace ':', '')
            $out += @{ light = $light; name = $name; sun_step = $t }
            $out += @{ light = $light; name = "$name-full"; sun_step = $t; full = $true }
        }
    }
    return $out
}
function Build-Round {
    $round = @(@{ name = "dark"; dark = $true })
    $round += Get-SunSteps
    $round += @{ light = "bar"; name = "raw-R"; raw = @(255, 0, 0) }
    $round += @{ light = "bar"; name = "raw-G"; raw = @(0, 255, 0) }
    $round += @{ light = "bar"; name = "raw-B"; raw = @(0, 0, 255) }
    $round += @{ light = "bar"; name = "grey128"; raw = @(128, 128, 128) }
    $round += @{ light = $Sconce; name = "raw-R"; raw = @(255, 0, 0, 0, 0) }
    $round += @{ light = $Sconce; name = "raw-G"; raw = @(0, 255, 0, 0, 0) }
    $round += @{ light = $Sconce; name = "raw-B"; raw = @(0, 0, 255, 0, 0) }
    $round += @{ light = $Sconce; name = "raw-Wwarm"; raw = @(0, 0, 0, 255, 0) }
    $round += @{ light = $Sconce; name = "raw-Wcool"; raw = @(0, 0, 0, 0, 255) }
    $round += @{ light = $Sconce; name = "grey128"; raw = @(128, 128, 128, 0, 0) }
    $round += Add-Dimming @("bar", $Sconce) $RAMP $BRIGHTNESS 1 1
    $round += @{ name = "dark-slow"; dark = $true; pass = 2; shots = 3 }
    $round += Add-Dimming @("bar", $Sconce) $DIM_RAMP $DIM_BRIGHTNESS 2 3
    foreach ($s in $round) { if (-not $s.pass) { $s.pass = 1 }; if (-not $s.shots) { $s.shots = 1 } }
    return $round
}

# The confirmation round (-ConfirmRound): the bar's per-kelvin whites against the sconce, which was on target on 25 Nov.
# The sun steps as Build-Round has them, then the warmth check: the bar and the sconce each alone at 4941 K (the bar
# at the desk's white for that kelvin; the sconce's cool LED alone) and 4500 K (the bar likewise; the sconce 0,0,0,35,255 at dimmer 242), then
# the sconce at 4941 K once more, last, to see that it repeats. Every step twice.
$CONFIRM_KELVINS = @(4941, 4500)
function Build-ConfirmRound {
    $round = @(@{ name = "dark"; dark = $true })
    $round += Get-SunSteps
    foreach ($k in $CONFIRM_KELVINS) {
        foreach ($light in @("bar", $Sconce)) { $round += @{ light = $light; name = "${k}K"; kelvin = $k } }
    }
    $round += @{ light = $Sconce; name = "$($CONFIRM_KELVINS[0])K-again"; kelvin = $CONFIRM_KELVINS[0] }
    foreach ($s in $round) { $s.pass = 1; $s.shots = 2 }
    return $round
}

# The pair round (-PairRound), for the camera fit of each bulb model to the bar (PR 4): the 12 anchor colours
# (lightdesk/anchors.py, read from its copy scripts/pair-anchors.json) on one light per bulb model, each alone, at
# full, mid and low level. Corrections are per model (the colour_profile in the desk's lights.json), so one unit
# stands for its model: the bar and -Sconce by default, -Bulb as well only when it is a model neither of them covers.
# For each anchor and level the lights come straight after one another, so each pair is shot seconds apart; a dark
# frame first and last shows whether the room's own light changed meanwhile. Every step twice, all at pass 1, so the
# shutter never changes.
$PAIR_LEVELS = [ordered]@{ full = 100; mid = 50; low = 10 }
. "$PSScriptRoot\pi\pi-common.ps1"   # $PiKey, $PiDesk: how the Pi scripts read the desk's files (read-only here)
# Each light's model (colour_profile), read from the desk's own lights.json on the Pi: the copy the desk runs on.
function Get-DeskModels([string]$desk) {
    $piHostName = ([uri]$desk).Host
    $json = & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 "peter@$piHostName" "cat $PiDesk/lights.json"
    if ($LASTEXITCODE -ne 0 -or -not $json) { throw "Couldn't read the desk's lights.json on the Pi (ssh ended with $LASTEXITCODE)." }
    $models = @{}
    foreach ($l in (($json -join "`n") | ConvertFrom-Json).lights) { $models[$l.id] = $l.colour_profile }
    return $models
}
# The pair round's lights, one per model: refuses an unknown light, one with no model, or two of the same model.
function Get-PairLights($models) {
    $lights = @("bar", $Sconce) + @($Bulb | Where-Object { $_ })
    $seen = @{}
    foreach ($light in $lights) {
        if (-not $models.ContainsKey($light)) { throw "The desk has no light '$light' (it has $($models.Keys -join ', '))." }
        $model = $models[$light]
        if (-not $model) { throw "'$light' has no colour model in the desk's lights.json, so it can't be paired." }
        if ($seen.ContainsKey($model)) { throw "'$light' is the same model as '$($seen[$model])' ($model); the round covers each model once." }
        $seen[$model] = $light
    }
    return $lights
}
function Build-PairRound($lights) {
    $anchors = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "pair-anchors.json") | ConvertFrom-Json
    $round = @(@{ name = "dark"; dark = $true })
    foreach ($a in $anchors) {
        foreach ($lv in $PAIR_LEVELS.GetEnumerator()) {
            foreach ($light in $lights) {
                $s = @{ light = $light; name = "$($a.id)-$($lv.Key)"; anchor = $a.name; level = $lv.Value }
                if ($a.kelvin) { $s.kelvin = [int]$a.kelvin } else { $s.rgb = @($a.rgb | ForEach-Object { [int]$_ }) }
                $round += $s
            }
        }
    }
    $round += @{ name = "dark-end"; dark = $true }
    foreach ($s in $round) { $s.pass = 1; $s.shots = 2 }
    return $round
}

# The hit round (-HitRound), for setting how much paler a hit makes each light model and checking the calm vibes
# give the same light on every palette, on the real lights (PR 4). The colours come from lightdesk/hitround.py (its
# copy scripts/hit-round.json). Each colour on the bar, then on the sconce, seconds apart. Which pass a sconce step
# takes is read from the desk itself: a dry run of the step says whether its white LEDs are lit (bright: pass 1) or
# only its colour LEDs (dim: pass 2, the longer exposure). Dark frames open and close each pass.
function Test-WhiteLit($desk, [string]$light, $rgb, [int]$level) {
    $st = Send-Desk $desk "colour-test" -DryRun @{ action = "show"; lights = @{ $light = @{ rgb = @($rgb); brightness = $level } }; others = "off"; seconds = $HOLD }
    $l = @($st.lights) | Where-Object { $_.id -eq $light } | Select-Object -First 1
    if (-not $l -or -not $l.wire.channels) { throw "The desk's dry run gave no bulb channels for '$light'; the hit round needs a WLED bulb." }
    $ch = @($l.wire.channels)
    return (([int]$ch[3] + [int]$ch[4]) -gt 0)
}
function Build-HitRound($desk, [string]$bulb) {
    $file = Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "hit-round.json") | ConvertFrom-Json
    $level = [int]$file.level
    $fast = @(@{ name = "dark"; dark = $true; pass = 1 })
    $slow = @(@{ name = "dark-slow"; dark = $true; pass = 2 })
    foreach ($c in $file.colours) {
        $rgb = @($c.rgb | ForEach-Object { [int]$_ })
        $fast += @{ light = "bar"; name = $c.id; anchor = $c.name; rgb = $rgb; level = $level; pass = 1 }
        $s = @{ light = $bulb; name = $c.id; anchor = $c.name; rgb = $rgb; level = $level }
        if (Test-WhiteLit $desk $bulb $rgb $level) { $s.pass = 1; $fast += $s } else { $s.pass = 2; $slow += $s }
    }
    $fast += @{ name = "dark-end"; dark = $true; pass = 1 }
    $slow += @{ name = "dark-slow-end"; dark = $true; pass = 2 }
    $round = if ($slow.Count -gt 2) { $fast + $slow } else { $fast }
    foreach ($s in $round) { $s.shots = 2 }
    return $round
}

. "$PSScriptRoot\desk-common.ps1"   # Find-Desk, Send-Desk, Wait-Back: the desk on the Pi
function Show-Step($step) {
    if ($step.dark) { return Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "show"; dark = $true; seconds = $HOLD } }
    $ask = if ($step.kelvin) { @{ kelvin = $step.kelvin; brightness = 100 } } elseif ($step.rgb) { @{ rgb = @($step.rgb); brightness = 100 } } elseif ($step.raw) { @{ raw = @($step.raw) } } elseif ($step.full) { @{ sun_step = $step.sun_step; full = $true } } else { @{ sun_step = $step.sun_step } }
    if ($step.brightness) { $ask.brightness = $step.brightness }
    if ($step.level) { $ask.brightness = $step.level }
    return Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "show"; lights = @{ $step.light = $ask }; others = "off"; seconds = $HOLD }
}

# The phone. A dry run prints each command instead of running it.
function Invoke-Adb([string[]]$a) {
    if ($DryRun) { Write-Host "    (dry run) adb $($a -join ' ')"; return @() }
    # adb prints progress on stderr; Windows PowerShell 5.1 wraps that as an
    # error record, which "Stop" would turn fatal. Success is the exit code.
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $out = & $ADB -s $SERIAL @a 2>&1 } finally { $ErrorActionPreference = $prev }
    if ($LASTEXITCODE -ne 0) { throw "adb $($a -join ' ') failed: $out" }
    return @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
}
function Get-Shots {
    $found = Invoke-Adb @("shell", "find $CAMERA -type f \( -iname '*.jpg' -o -iname '*.dng' \)")
    return @($found | Where-Object { $_ -like "$CAMERA/*" })
}
# Deletes one of our shots from the phone. Only ever called with a file this run took and has copied whole.
# /sdcard goes through the media provider, so the Gallery's index drops it too (checked 26 Nov: no blank tiles,
# nothing lands in the Gallery's recycle bin).
function Remove-PhoneShot([string]$path) {
    Invoke-Adb @("shell", "rm -f '$path'") | Out-Null
}
function Get-Size([string]$path) {
    $s = @(Invoke-Adb @("shell", "stat -c %s '$path'"))    # @(): one line comes back as a bare string, and [0] of that is its first character
    if ($s) { return [long]$s[0] } else { return -1 }
}
# The phone check: screen on, unlocked, the camera in front, in PRO mode. Returns what's wrong, or "" when all is well.
function Get-LockProblem([string]$power, [string]$window) {
    if ($power -notmatch 'mWakefulness=Awake') { return "The phone's screen is off. Wake it up and unlock it, then run again." }
    if ($window -match '(mDreamingLockscreen|isKeyguardShowing|mShowingLockscreen|isStatusBarKeyguard)=true') {
        return "The phone is locked. Unlock it, then run again." }
    return ""
}
function Get-PhoneProblem([string]$power, [string]$window, [string]$screen) {
    $lock = Get-LockProblem $power $window
    if ($lock) { return $lock }
    $focus = ([regex]::Match($window, 'mCurrentFocus=[^\r\n]*')).Value
    if ($focus -notmatch [regex]::Escape($CAMERA_APP)) { return "The camera isn't in front on the phone ($focus). Leave the camera open and run again." }
    if ($screen -notmatch '<hierarchy') { return "Couldn't read the camera screen (uiautomator dump gave nothing). Check the phone and run again." }
    foreach ($w in $PRO_LABELS) {
        if ($screen -notmatch "(text|content-desc)=`"[^`"]*\b$w\b") { return "The camera isn't in PRO mode any more (no '$w' on screen). Leave the camera alone and run again." }
    }
    return ""
}
function Get-PowerState { return (Invoke-Adb @("shell", "dumpsys power | grep mWakefulness= || true")) -join "`n" }
function Get-WindowState { return (Invoke-Adb @("shell", "dumpsys window | grep -E 'mCurrentFocus|Lockscreen|Keyguard' || true")) -join "`n" }
# The screen layout (uiautomator, dumped to stdout) as text; "" if the dump keeps missing (it can while the preview is busy).
function Get-ScreenText {
    for ($i = 0; $i -lt 5; $i++) {
        try { $s = (Invoke-Adb @("exec-out", "uiautomator dump /dev/tty")) -join "`n" } catch { $s = "" }
        $at = $s.IndexOf('<?xml'); $end = $s.LastIndexOf('</hierarchy>')
        if ($at -ge 0 -and $end -gt $at) { return $s.Substring($at, $end - $at + '</hierarchy>'.Length) }
        Start-Sleep -Milliseconds 500
    }
    return ""
}
# Reads only; the setup (Set-UpPhone) is what changes things.
function Assert-Phone {
    if ($DryRun) { Write-Host "    (dry run) phone check: screen on, unlocked, $CAMERA_APP in front, PRO labels $($PRO_LABELS -join ', ')"; return }
    $problem = Get-PhoneProblem (Get-PowerState) (Get-WindowState) (Get-ScreenText)
    if ($problem) { throw "Phone check: $problem" }
}

# The phone setup, before the first shot: everything the camera needs, found on screen by uiautomator (resource id,
# content-desc, text), never by fixed spots, so it works in either orientation. Each part reads first and changes
# only what isn't set yet, so running it again changes nothing. Stops with what to do if a part doesn't take.
function Get-Screen {
    $s = Get-ScreenText
    if (-not $s) { throw "Phone setup: couldn't read the phone's screen. Check the phone and run again." }
    return [xml]$s
}
function Find-Node($screen, [string]$id = "", [string]$desc = "", [string]$text = "", [string]$where = "") {
    $c = @()
    if ($id) { $c += "@resource-id='$(if ($id -match ':') { $id } else { "$CAMERA_APP`:id/$id" })'" }
    if ($desc) { $c += "@content-desc='$desc'" }
    if ($text) { $c += "@text='$text'" }
    if ($where) { $c += "($where)" }
    return @($screen.SelectNodes("//node[$($c -join ' and ')]"))
}
# Waits up to $seconds for a node (hashtable of Find-Node's id / desc / text) and returns it, else throws $why.
function Need-Node([hashtable]$q, [string]$why, [double]$seconds = 6) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        $n = @(Find-Node (Get-Screen) @q) | Select-Object -First 1
        if ($n) { return $n }
        if ((Get-Date) -gt $deadline) { throw "Phone setup: $why" }
        Start-Sleep -Milliseconds 400
    }
}
function Get-Bounds($node) { return @([regex]::Matches($node.bounds, '\d+') | ForEach-Object { [int]$_.Value }) }
function Invoke-Tap($node, [int]$settleMs = 900) {
    $b = Get-Bounds $node
    Invoke-Adb @("shell", "input", "tap", [string][int](($b[0] + $b[2]) / 2), [string][int](($b[1] + $b[3]) / 2)) | Out-Null
    Start-Sleep -Milliseconds $settleMs
}
function Get-Focus { return ([regex]::Match((Get-WindowState), 'mCurrentFocus=[^\r\n]*')).Value }
function Assert-Unlocked {
    $lock = Get-LockProblem (Get-PowerState) (Get-WindowState)
    if ($lock) { throw "Phone setup: $lock" }
}
# Phone settings the run changes and puts back at the end (Restore-Phone, in the main finally: on the end, a stop,
# Ctrl+C or a crash): "stay awake" while plugged in, so the screen can't time out and lock mid-capture, and the system
# volumes, so the shutter is silent. The old values are read first and kept in a file until they're put back, so if a
# run's window is closed mid-way, the next run puts back the phone's own values instead of taking the run's as them.
# Lock screen and security settings are never touched.
$PHONE_WAS_FILE = Join-Path $env:TEMP "calibration-capture-phone-was.json"
$script:phoneWas = $null
function Save-PhoneWas([string]$key, [string]$now) {
    if ($null -eq $script:phoneWas) {
        $script:phoneWas = [ordered]@{}
        if (Test-Path $PHONE_WAS_FILE) {     # an earlier run didn't get to put these back
            (Get-Content $PHONE_WAS_FILE -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $script:phoneWas[$_.Name] = "$($_.Value)" }
        }
    }
    if (-not $script:phoneWas.Contains($key)) { $script:phoneWas[$key] = $now }
    $script:phoneWas | ConvertTo-Json | Set-Content -Encoding UTF8 $PHONE_WAS_FILE
    return $script:phoneWas[$key]
}
function Restore-Phone {
    if ($null -eq $script:phoneWas) { return }
    $put = foreach ($key in @($script:phoneWas.Keys)) {
        $v = $script:phoneWas[$key]
        if ($key -eq "stay") { Invoke-Adb @("shell", "settings put global stay_on_while_plugged_in $v") | Out-Null; "stay-awake setting $v" }
        else {
            $stream = $key -replace '^volume', ''
            Invoke-Adb @("shell", "cmd media_session volume --stream $stream --set $v 2>&1") | Out-Null; "volume stream $stream at $v"
        }
    }
    Remove-Item $PHONE_WAS_FILE -ErrorAction SilentlyContinue
    Write-Host "Phone: put back $($put -join ', ')."
    $script:phoneWas = $null
}
function Set-StayAwake {
    $now = ((Invoke-Adb @("shell", "settings get global stay_on_while_plugged_in")) -join "").Trim()
    if ($now -notmatch '^\d+$') { throw "Phone setup: couldn't read the phone's stay-awake setting ('$now')." }
    $was = Save-PhoneWas "stay" $now
    Invoke-Adb @("shell", "svc power stayon true") | Out-Null   # "usb" does nothing on a phone charging from the wall (AC)
    Write-Host "  Screen: stays on while plugged in to anything (was setting $was; put back at the end)."
}
# The camera's main screen in front: start it, and step back out of its settings if they're open.
function Open-Camera {
    for ($i = 0; $i -lt 4; $i++) {
        Assert-Unlocked
        $focus = Get-Focus
        if ($focus -match "$([regex]::Escape($CAMERA_APP))\.Camera\}") {
            Need-Node @{ desc = "Take picture" } "the camera opened but its shutter button isn't showing. Check the phone and run again." 8 | Out-Null
            return
        }
        if ($focus -match [regex]::Escape($CAMERA_APP)) { Invoke-Adb @("shell", "input", "keyevent", "4") | Out-Null }   # its settings: back out
        else {
            # something on top of the camera (its gallery preview, say) stays on top of am start: back out of it first.
            # Never the home screen or nothing in focus: that's the camera still starting, and BACK would close it.
            if ($i -gt 0 -and $focus -match 'Window\{' -and $focus -notmatch 'launcher') {
                Invoke-Adb @("shell", "input", "keyevent", "4") | Out-Null; Start-Sleep -Seconds 1
            }
            Invoke-Adb @("shell", "am start -n $CAMERA_APP/.Camera") | Out-Null
            $until = (Get-Date).AddSeconds(8)    # a cold start takes a few seconds
            while ((Get-Date) -lt $until -and (Get-Focus) -notmatch [regex]::Escape($CAMERA_APP)) { Start-Sleep -Milliseconds 500 }
        }
        Start-Sleep -Seconds 2
    }
    throw "Phone setup: couldn't bring the camera to the front ($(Get-Focus)). Open the Camera app on the phone and run again."
}
# Camera settings > Photo format > Pro mode picture format = RAW and JPEG formats (a JPG plus a DNG for every PRO shot).
function Get-RawSummary {
    $title = (Get-Screen).SelectSingleNode("//node[@resource-id='android:id/title' and @text='$RAW_SETTING']")
    if (-not $title) { return $null }
    # the nearest row around the title that also holds its summary (the title sits in its own title_layout)
    $summary = $title.SelectSingleNode("ancestor::node[.//node[@resource-id='android:id/summary']][1]//node[@resource-id='android:id/summary']")
    if ($summary) { return $summary.text } else { return $null }
}
function Set-RawCopies {
    Close-ProItem                     # an open PRO dial hides Quick controls
    $go = @(Find-Node (Get-Screen) -desc "Go to Settings") | Select-Object -First 1
    if (-not $go) {
        Invoke-Tap (Need-Node @{ id = "quick_setting_entry_button" } "the camera's Quick controls button isn't on screen.")
        $go = Need-Node @{ desc = "Go to Settings" } "the camera's Settings button isn't in Quick controls."
    }
    Invoke-Tap $go 1500
    Invoke-Tap (Need-Node @{ id = "android:id/title"; text = "Photo format" } "'Photo format' isn't in the camera settings.") 1200
    $now = Get-RawSummary
    if ($now -ne $RAW_FORMAT) {
        Invoke-Tap (Need-Node @{ id = "android:id/title"; text = $RAW_SETTING } "'$RAW_SETTING' isn't under Photo format.") 1200
        Invoke-Tap (Need-Node @{ id = "android:id/title"; text = $RAW_FORMAT } "'$RAW_FORMAT' isn't offered under $RAW_SETTING.") 1200
        if (@(Find-Node (Get-Screen) -text $RAW_FORMAT).Count -gt 0 -and -not (Get-RawSummary)) {   # still on the choices
            Invoke-Adb @("shell", "input", "keyevent", "4") | Out-Null; Start-Sleep -Seconds 1
        }
        $now = Get-RawSummary
        if ($now -ne $RAW_FORMAT) { throw "Phone setup: $RAW_SETTING didn't change to '$RAW_FORMAT' (it says '$now'). Set it on the phone (camera settings, Photo format) and run again." }
        Write-Host "  RAW: $RAW_SETTING set to '$RAW_FORMAT'."
    } else { Write-Host "  RAW: already '$RAW_FORMAT'." }
    Open-Camera
}
# The shutter sound. This phone has no Shutter sound switch in the camera settings (Canadian firmware, camera
# 17.0): the sound isn't forced (mCameraSoundForced=false), so it plays on the phone's system volume. Both system
# streams go to 0 (the camera's shutter can use either), and are read back.
function Get-StreamVolume([int]$stream) {
    $out = (Invoke-Adb @("shell", "cmd media_session volume --stream $stream --get 2>&1")) -join "`n"
    $m = [regex]::Match($out, 'volume is (\d+)')
    if ($m.Success) { return [int]$m.Groups[1].Value } else { return -1 }
}
function Set-ShutterSilent {
    $forced = (Invoke-Adb @("shell", "dumpsys audio | grep -m1 mCameraSoundForced= || true")) -join ""
    if ($forced -match 'mCameraSoundForced=true') {
        throw "Phone setup: this phone forces the camera's shutter sound, so the shots would make a noise. No photos taken." }
    if ($forced -notmatch 'mCameraSoundForced=false') {
        throw "Phone setup: couldn't tell whether this phone forces the camera's shutter sound, so the shots might make a noise. No photos taken." }
    foreach ($stream in $SILENT_STREAMS) {
        $now = Get-StreamVolume $stream
        if ($now -lt 0) { throw "Phone setup: couldn't read the phone's system volume (stream $stream), so the shutter might make a noise. No photos taken." }
        Save-PhoneWas "volume$stream" "$now" | Out-Null
        if ($now -ne 0) { Invoke-Adb @("shell", "cmd media_session volume --stream $stream --set 0 2>&1") | Out-Null }
        $v = Get-StreamVolume $stream
        if ($v -ne 0) { throw "Phone setup: couldn't turn the shutter sound off (system volume stream $stream is at $v). No photos taken." }
    }
    Write-Host "  Shutter sound: off (system volumes at 0; put back at the end)."
}
function Set-ProMode {
    if (@(Find-Node (Get-Screen) -id "instant_mode_title" -text "PRO").Count -gt 0) { Write-Host "  PRO mode: already on."; return }
    Invoke-Tap (Need-Node @{ id = "shooting_mode_item_button"; text = "MORE" } "the camera's MORE modes button isn't on screen.") 1500
    Invoke-Tap (Need-Node @{ id = "more_grid_list_text"; text = "PRO" } "PRO isn't among the camera's modes under MORE.") 2500
    Need-Node @{ id = "instant_mode_title"; text = "PRO" } "the camera didn't switch to PRO mode." 6 | Out-Null
    Write-Host "  PRO mode: switched on."
}
# PRO's controls along the screen (content-desc ISO, SPEED, FOCUS, WB) each open a dial. The dial's left button
# switches it between auto and manual (ISO, SPEED, WB), or opens the focus list (CENTRE, MULTI, MANUAL).
# (the camera's gallery thumbnail is a left_button too, with no content-desc)
$DIAL_LEFT = @{ id = "left_button"; where = "starts-with(@content-desc,'Manual') or starts-with(@content-desc,'Auto')" }
function Open-ProItem([string]$item) {
    Close-ProItem                     # the last dial: its buttons and value would otherwise be read as this one's
    Invoke-Tap (Need-Node @{ id = "pro_collapsed_item"; desc = $item } "PRO's $item control isn't on screen.")
    return Need-Node $DIAL_LEFT "PRO's $item dial didn't open."
}
function Close-ProItem {
    $close = @(Find-Node (Get-Screen) -id "right_button" -desc "Close") | Select-Object -First 1
    if ($close) { Invoke-Tap $close }
}
# A dial value as a number that moves evenly with the dial: ISO and SPEED in third-stops, WB in 100 K.
function Convert-ProValue([string]$item, [string]$v) {
    $v = "$v".Trim() -replace 's$', ''
    switch ($item) {
        "ISO"   { if ($v -match '^\d+$') { return 3 * [math]::Log([double]$v, 2) } }
        "SPEED" { if ($v -match '^1/(\d+(\.\d+)?)$') { return -3 * [math]::Log([double]$Matches[1], 2) }
                  if ($v -match '^(\d+(\.\d+)?)"?$') { return 3 * [math]::Log([double]$Matches[1], 2) } }
        "WB"    { if ($v -match '^(\d+)K$') { return [double]$Matches[1] / 100 } }
    }
    return $null
}
# Turns a dial to a value, reading it back after each move. Far off: a drag along the dial, held still before letting
# go so it doesn't fling. Within two steps: a tap just beside the dial's centre, which moves it one step that way (a
# move shorter than a drag counts as a tap); ticks are spaced differently on each dial, so a tap that does nothing
# reaches a little further next time. Learns which way each goes and how far a drag turns it, so it doesn't
# depend on how the phone is turned. One step = a third of a stop (ISO, SPEED) or 100 K (WB).
function Get-DialValue([string]$item) {
    $shown = (@(Find-Node (Get-Screen) -id "dialer_level") | Select-Object -First 1).text
    $v = Convert-ProValue $item $shown
    if ($null -eq $v) { throw "Phone setup: can't read PRO's $item dial ('$shown')." }
    return @{ shown = $shown; value = $v }
}
function Set-ProDial([string]$item, [string]$want) {
    $left = Open-ProItem $item
    if ($left.'content-desc' -like "Auto*") { Invoke-Tap $left }      # auto: make it manual
    $target = Convert-ProValue $item $want
    $node = @(Find-Node (Get-Screen) -id "dialer_scroll_view") | Select-Object -First 1
    if (-not $node) { throw "Phone setup: PRO's $item dial didn't open." }
    $view = Get-Bounds $node
    $vertical = ($view[3] - $view[1]) -gt ($view[2] - $view[0])
    $cx = [int](($view[0] + $view[2]) / 2); $cy = [int](($view[1] + $view[3]) / 2)
    $reach = [int](0.4 * [math]::Max($view[3] - $view[1], $view[2] - $view[0]))
    $dragSign = 1; $tapSign = 1; $tapPx = 25; $perPx = 1 / 40.0; $dragKnown = $false; $still = 0
    $at = Get-DialValue $item
    for ($i = 0; $i -lt 40; $i++) {
        $gap = $target - $at.value
        if ([math]::Abs($gap) -lt 0.3) { return }
        $fine = [math]::Abs($gap) -lt 2.5
        if ($fine) {
            $d = $tapSign * [math]::Sign($gap) * $tapPx
            $p = if ($vertical) { @($cx, ($cy + $d)) } else { @(($cx + $d), $cy) }
            Invoke-Adb @("shell", "input", "tap", "$($p[0])", "$($p[1])") | Out-Null
        } else {
            $px = [int][math]::Min($reach, [math]::Max(60, [math]::Abs($gap) / $perPx))
            $d = $dragSign * [math]::Sign($gap) * $px
            $moves = foreach ($k in 1..8) {
                $o = [int]($d * $k / 8)
                if ($vertical) { "input motionevent MOVE $cx $($cy + $o)" } else { "input motionevent MOVE $($cx + $o) $cy" }
            }
            $end = if ($vertical) { "$cx $($cy + $d)" } else { "$($cx + $d) $cy" }
            Invoke-Adb @("shell", "input motionevent DOWN $cx $cy; $($moves -join '; '); sleep 0.4; input motionevent UP $end") | Out-Null
        }
        Start-Sleep -Milliseconds 700
        $was = $at.value
        $at = Get-DialValue $item
        $moved = $at.value - $was
        if ([math]::Abs($moved) -lt 0.3) {
            if ($fine) { $tapPx = [math]::Min(120, [int]($tapPx * 1.5)) }            # tap landed on the current tick: reach further
            elseif (-not $dragKnown) { $dragSign = -$dragSign; $dragKnown = $true }   # pushed against its end
            if (++$still -ge 6) { break }
            continue
        }
        $still = 0
        if ([math]::Sign($moved) -ne [math]::Sign($gap)) { if ($fine) { $tapSign = -$tapSign } else { $dragSign = -$dragSign } }
        if (-not $fine) { $dragKnown = $true; $perPx = [math]::Max(1 / 200.0, [math]::Abs($moved) / $px) }
    }
    throw "Phone setup: couldn't turn PRO's $item to $want (it shows '$($at.shown)'). Set it on the phone and run again."
}
# Focus: the desk lights the wall (the bar and the sconce at 4941 K, full), the camera focuses on the centre of the
# frame (CENTRE), then MANUAL holds the lens where that left it, so it can't hunt between shots or in the dark.
function Lock-Focus {
    Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "show"; lights = @{ bar = @{ kelvin = 4941; brightness = 100 }; $Sconce = @{ kelvin = 4941; brightness = 100 } }
                 others = "off"; seconds = $HOLD } | Out-Null
    Start-Sleep -Seconds 2.5                       # the hold glides in, then settles
    Invoke-Tap (Open-ProItem "FOCUS")
    Invoke-Tap (Need-Node @{ id = "pro_item_button"; desc = "CENTRE" } "PRO's focus list (CENTRE) didn't open.") 3500
    Invoke-Tap (Need-Node $DIAL_LEFT "PRO's focus dial closed.")
    Invoke-Tap (Need-Node @{ id = "pro_item_button"; desc = "MANUAL" } "PRO's focus list (MANUAL) didn't open.")
    $at = (Need-Node @{ id = "dialer_level" } "PRO's manual focus dial didn't open.").text
    Write-Host "  Focus: on the centre of the frame, then held there (manual focus $at)."
}
# What PRO's controls show, read back from the screen.
function Get-ProValues {
    $screen = Get-Screen
    $out = @{}
    foreach ($item in @("ISO", "SPEED", "FOCUS", "WB")) {
        $n = @(Find-Node $screen -id "pro_collapsed_item" -desc $item) | Select-Object -First 1
        $out[$item] = if ($n) { $n.SelectSingleNode(".//node[@resource-id='$CAMERA_APP`:id/collapsed_item_value']").text } else { "" }
    }
    return $out
}
function Assert-ProValues([string]$speed) {
    $got = Get-ProValues
    $want = @{ ISO = $PRO_ISO; SPEED = $speed; WB = $PRO_WB }
    $wrong = @(foreach ($item in $want.Keys) {
        $g = Convert-ProValue $item $got[$item]
        if ($null -eq $g -or [math]::Abs($g - (Convert-ProValue $item $want[$item])) -gt 0.05) { "$item shows '$($got[$item])', not $($want[$item])" }
    })
    if ($got.FOCUS -ne "MF") { $wrong += "FOCUS shows '$($got.FOCUS)', not MF" }
    if ($wrong) { throw "Phone setup: $($wrong -join '; '). Run again; if it repeats, set it on the phone." }
    Write-Host "  Read back: ISO $($got.ISO), SPEED $($got.SPEED), WB $($got.WB), FOCUS $($got.FOCUS)."
}
function Set-Speed([string]$speed) {
    Set-ProDial "SPEED" $speed
    Close-ProItem
    Assert-ProValues $speed
    $script:cameraLeft = $speed
}
function Set-UpPhone([string]$speed) {
    if ($DryRun) { Write-Host "    (dry run) phone setup: wake, unlock check, camera, $RAW_SETTING = $RAW_FORMAT, shutter sound off, PRO, ISO $PRO_ISO, SPEED $speed, WB $PRO_WB, focus centre then MF"; return }
    Write-Host "Setting up the phone..."
    if ((Get-PowerState) -notmatch 'mWakefulness=Awake') { Invoke-Adb @("shell", "input", "keyevent", "224") | Out-Null; Start-Sleep -Seconds 1 }   # wake
    Assert-Unlocked
    Set-StayAwake
    Set-ShutterSilent
    Open-Camera
    Set-RawCopies
    Set-ProMode
    Set-ProDial "ISO" $PRO_ISO
    Set-ProDial "SPEED" $speed
    Set-ProDial "WB" $PRO_WB
    Lock-Focus
    Close-ProItem
    Assert-ProValues $speed
    $script:cameraLeft = $speed
}

# Fire the camera, then wait for the new JPG and its DNG (same name), and for the DNG to stop growing.
function Take-Shot([string]$base) {
    $before = @{}
    foreach ($f in (Get-Shots)) { $before[$f] = $true }
    Invoke-Adb @("shell", "input", "keyevent", "27") | Out-Null
    if ($DryRun) {
        Write-Host "    (dry run) wait for a new .jpg and .dng under $CAMERA, pull them as $base.jpg / $base.dng"
        return @{ jpg = "$base.jpg"; dng = "$base.dng" }
    }
    $deadline = (Get-Date).AddSeconds($SHOT_TIMEOUT)
    $files = @{}
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $new = @(Get-Shots | Where-Object { -not $before.ContainsKey($_) })
        if (-not $files.jpg) { $files.jpg = $new | Where-Object { $_ -match '\.jpg$' } | Select-Object -First 1 }
        if ($files.jpg) {
            $stem = $files.jpg -replace '\.[^.]+$', ''
            $files.dng = $new | Where-Object { $_ -ieq "$stem.dng" } | Select-Object -First 1
        }
        if ($files.jpg -and $files.dng) { break }
    }
    foreach ($ext in @("jpg", "dng")) {
        if (-not $files[$ext]) {
            Assert-Phone      # a locked phone, or the camera out of PRO mode, stops here with what to fix
            throw "No new .$ext from the phone within $SHOT_TIMEOUT s, though the phone check passes (is RAW on?)"
        }
    }
    # The DNG is written after the JPG: wait until its size holds still for a second.
    $last = -2; $settle = (Get-Date).AddSeconds($DNG_SETTLE)
    while ($true) {
        $size = Get-Size $files.dng
        if ($size -gt 0 -and $size -eq $last) { break }
        if ((Get-Date) -gt $settle) { throw "The DNG $($files.dng) was still growing after $DNG_SETTLE s" }
        $last = $size
        Start-Sleep -Seconds 1
    }
    # Pull both, check each arrived whole (same size as on the phone), then delete them from the phone. A copy that
    # didn't arrive whole stops the run and stays on the phone.
    $saved = @{}
    foreach ($ext in @("jpg", "dng")) {
        $local = Join-Path $OutDir "$base.$ext"
        Invoke-Adb @("pull", $files[$ext], $local) | Out-Null
        $phoneSize = Get-Size $files[$ext]
        if (-not (Test-Path $local) -or (Get-Item $local).Length -ne $phoneSize) {
            throw "$base.$ext didn't copy whole to the PC (phone $phoneSize bytes); it's still on the phone as $($files[$ext])."
        }
        $saved[$ext] = "$base.$ext"
    }
    foreach ($ext in @("jpg", "dng")) { Remove-PhoneShot $files[$ext] }
    return $saved
}
# The shot's exposure time from its JPG's EXIF (ExposureTime, tag 0x829A), in seconds. Reads the header only.
Add-Type -AssemblyName System.Drawing
function Get-Exposure([string]$path) {
    $fs = [System.IO.File]::OpenRead($path)
    try {
        $img = [System.Drawing.Image]::FromStream($fs, $false, $false)
        try {
            if ($img.PropertyIdList -notcontains 0x829A) { throw "$path has no EXIF exposure time" }
            $v = $img.GetPropertyItem(0x829A).Value
            return [BitConverter]::ToUInt32($v, 0) / [double][BitConverter]::ToUInt32($v, 4)
        } finally { $img.Dispose() }
    } finally { $fs.Dispose() }
}
function Format-Shutter([double]$s) { if ($s -lt 1) { return "1/" + [math]::Round(1 / $s) } else { return "$s" } }
# Stops the run when a shot's shutter isn't its pass's SPEED (within 10%). Returns the measured one.
function Assert-Shutter([string]$jpg, [string]$want) {
    if ($DryRun) { Write-Host "    (dry run) check $jpg's EXIF exposure time is $want s"; return $want }
    $got = Get-Exposure (Join-Path $OutDir $jpg)
    $wantS = [math]::Pow(2, (Convert-ProValue "SPEED" $want) / 3)      # "1/15" or "1" (seconds)
    if ([math]::Abs($got / $wantS - 1) -gt 0.1) {
        throw "$jpg was shot at $(Format-Shutter $got) s, not $want. Run again: the setup turns SPEED back to $want."
    }
    return (Format-Shutter $got)
}
# The numbers each light's LEDs were sent, from the desk's answer ("wire"), as one line.
function Format-Wire($status, $id) {
    $l = @($status.lights) | Where-Object { $_.id -eq $id } | Select-Object -First 1
    if (-not $l) { return "" }
    $w = $l.wire
    $parts = foreach ($p in $w.PSObject.Properties) { "$($p.Name)=" + (@($p.Value) -join ' ') }
    return ($parts -join '; ')
}

if (-not $OutDir) { $OutDir = Join-Path $PSScriptRoot ("..\data\calibration-" + (Get-Date -Format "yyyyMMdd-HHmm")) }
foreach ($sp in @($Speed, $SlowSpeed)) {
    if ($null -eq (Convert-ProValue "SPEED" $sp)) { throw "'$sp' isn't a SPEED the camera shows (like 1/15, 0.5 or 1)." }
}
# One capture at a time on this PC: two at once drive the same phone and lights, tap over each other's camera
# setup, share the minute's photo folder and put the phone's settings back under each other (26 Nov: two runs
# started together failed at random setup steps). A run whose window was closed leaves the lock abandoned: free.
$runLock = New-Object System.Threading.Mutex($false, "Global\GoveeCalibrationCapture")
$haveLock = $false
if (-not $DryRun) {
    try { $haveLock = $runLock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $haveLock = $true }
    if (-not $haveLock) {
        $runLock.Dispose()
        throw "Another calibration capture is already running on this PC (same phone, same lights). Let it finish or stop it (Ctrl+C in its window), then run again." }
}
# The lock is let go however the run ends, even when it stops before the phone is touched (desk not found,
# phone unplugged) or the clean-up below fails; otherwise this window keeps it and every other run is refused.
try {
    $desk = Find-Desk $PiAddress
    if (@($ConfirmRound, $PairRound, $HitRound | Where-Object { $_ }).Count -gt 1) { throw "Choose one of -ConfirmRound, -PairRound and -HitRound." }
    if ($PairRound) {
        $models = Get-DeskModels $desk
        $pairLights = Get-PairLights $models
        Write-Host "Pair round lights, one per model: $(($pairLights | ForEach-Object { "$_ ($($models[$_]))" }) -join ', ')"
    }
    $round = if ($ConfirmRound) { Build-ConfirmRound } elseif ($PairRound) { Build-PairRound $pairLights }
             elseif ($HitRound) { Build-HitRound $desk $Sconce } else { Build-Round }
    if ($HitRound) { Write-Host "Hit round: bar and $Sconce; $(@($round | Where-Object { $_.pass -eq 2 }).Count) slow steps at SPEED $($SHUTTERS[2])." }
    $total = ($round | ForEach-Object { $_.shots } | Measure-Object -Sum).Sum
    Write-Host "Calibration capture: $total shots ($($round.Count) steps), $desk$(if ($DryRun) { ' (dry run: no light or phone changes)' })"
    Write-Host "Photos and manifest: $OutDir"
    if (-not $DryRun) {
        New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
        Invoke-Adb @("get-state") | Out-Null
    }
    $rows = @()
    $pass = 1
    $script:cameraLeft = $null
    try {
        Set-UpPhone $SHUTTERS[1]      # lights the wall to focus, so inside the try: the desk lets go on any stop
        Assert-Phone
        Write-Host "Pass 1: SPEED $($SHUTTERS[1])."
        $n = 0
        foreach ($step in $round) {
            $n++
            if ($step.pass -ne $pass) {
                $pass = $step.pass
                Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "stop" } | Out-Null
                if ($DryRun) { Write-Host "    (dry run) pass $pass`: turn SPEED to $($SHUTTERS[$pass]) and read it back" }
                else { Write-Host "Pass $pass`: SPEED $($SHUTTERS[$pass])."; Set-Speed $SHUTTERS[$pass] }
                Assert-Phone
            }
            $light = if ($step.dark) { "all" } else { $step.light }
            $base = "{0:D2}-{1}-{2}" -f $n, $light, $step.name
            $st = Show-Step $step
            $wire = if ($step.dark) { "all off" } else { Format-Wire $st $step.light }
            $shows = if ($step.dark) { "dark" } else { (@($st.lights) | Where-Object { $_.id -eq $step.light }).shows }
            Write-Host ("[{0}/{1}] {2} {3}: {4} | sent {5}" -f $n, $round.Count, $light, $step.name, $shows, $wire)
            if (-not $DryRun) { Start-Sleep -Seconds ($Wait + 1.5) }   # the hold glides in (1 s), then settles
            else { Write-Host "    (dry run) wait $Wait s after the glide, then shoot" }
            $asked = if ($step.dark) { "dark" } elseif ($step.kelvin) { "$($step.kelvin) K" } elseif ($step.rgb) { "rgb $($step.rgb -join ' ')" } elseif ($step.raw) { $step.raw -join ' ' } elseif ($step.full) { "$($step.sun_step) full" }
                     elseif ($step.brightness) { "$($step.sun_step) x$($step.brightness)" } else { $step.sun_step }
            if ($step.level) { $asked = "$($step.anchor): $asked at $($step.level)%" }
            for ($k = 1; $k -le $step.shots; $k++) {
                $name = if ($step.shots -gt 1) { "$base-$k" } else { $base }
                $files = Take-Shot $name
                $measured = Assert-Shutter $files.jpg $SHUTTERS[$pass]
                $rows += [pscustomobject]@{ n = $n; shot = $k; light = $light; step = $step.name; asked = $asked; shows = $shows; sent = $wire
                                            shutter = $SHUTTERS[$pass]; exposure = $measured; jpg = $files.jpg; dng = $files.dng }
            }
        }
    } finally {
        try { Restore-Phone } catch { Write-Host "Couldn't put the phone's settings back ($_); the next run does. They were: $($script:phoneWas | ConvertTo-Json -Compress)" }
        if ($script:cameraLeft) { Write-Host "Camera: left in PRO at ISO $PRO_ISO, SPEED $($script:cameraLeft), WB $PRO_WB, MF, RAW copies on (its other modes are unchanged)." }
        try { Send-Desk $desk "colour-test" -DryRun:$DryRun @{ action = "stop" } | Out-Null; Write-Host "Let go: the room glides back to the show." }
        catch { Write-Host "Couldn't tell the desk to let go ($_); it lets go by itself within a minute." }
        if ($rows.Count -gt 0) {
            if ($DryRun) {
                Write-Host "(dry run) manifest.csv would hold:"
                $rows | Format-Table n, shot, light, step, asked, shutter, sent -AutoSize | Out-String -Width 200 | Write-Host
            } else {
                $rows | Export-Csv -NoTypeInformation -Encoding UTF8 -Path (Join-Path $OutDir "manifest.csv")
                Write-Host "Manifest: $(Join-Path $OutDir 'manifest.csv') ($($rows.Count) shots)"
            }
        }
    }
} finally {
    if ($haveLock) { $runLock.ReleaseMutex() }
    $runLock.Dispose()
}
