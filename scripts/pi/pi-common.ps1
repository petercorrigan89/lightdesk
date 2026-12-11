# Shared by the Pi scripts (run from the laptop): where the Pi is, and how to reach it.
. (Join-Path $PSScriptRoot '..\house.ps1')   # $PiAddresses: the cable first, the Wi-Fi a backup route
$PiHost = "peter@$($PiAddresses[0])"
# When the cable can't be reached (its mesh node down, or unplugged), use the Wi-Fi address instead.
$probe = New-Object System.Net.Sockets.TcpClient
try { $cable = $probe.ConnectAsync($PiAddresses[0], 22).Wait(1500) } catch { $cable = $false } finally { $probe.Dispose() }
if (-not $cable) { $PiHost = "peter@$($PiAddresses[1])" }
$PiKey = Join-Path $HOME '.ssh\lightpi_ed25519'
$PiDesk = '/home/peter/lightdesk'
# The laptop's main checkout, where git is asked what to send to the Pi (also when these scripts are run from a
# worktree: the main checkout is the folder holding the shared .git).
# Without git it stays empty, and PiPreflight refuses in words rather than this line crashing.
$MainCheckout = $null
if (Get-Command git -ErrorAction SilentlyContinue) {
    $gitDir = (& git -C $PSScriptRoot rev-parse --path-format=absolute --git-common-dir).Trim()
    $MainCheckout = (Split-Path -Parent $gitDir) -replace '/', '\'
}
# The desk's own files: what Peter has made, chosen and taught it. The backup (pi-backup.ps1) keeps them.
$DataFiles = 'state.json', 'habits.json', 'looks.json', 'room.json', 'addresses.json', 'lights.json',
             'house.json', 'palettes.json', 'votes.json', 'push_tokens.json', 'library.db', 'health.json'

function Pi([string]$command) {
    # Runs a command on the Pi; stops the script if it fails.
    & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost $command
    if ($LASTEXITCODE -ne 0) { throw "The Pi command failed ($LASTEXITCODE): $command" }
}

function PiRuns {
    # The commit the Pi runs: the DEPLOYED record a deploy writes. '' when it can't be read.
    $out = & { $ErrorActionPreference = 'Continue'; & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "cat $PiDesk/DEPLOYED" 2>$null }
    $sha = (@($out) -join '').Trim()
    if ($LASTEXITCODE -eq 0 -and $sha -match '^[0-9a-f]{7,40}$') { return $sha }
    return ''
}

function PiCopy([string[]]$from, [string]$to) {
    # Copies with scp between the laptop and the Pi; every scp goes through here. A path on the Pi (peter@host:...)
    # goes as it is. A laptop path goes in full with forward slashes, which Windows and scp read the same: Windows
    # PowerShell 5.1 hands a tool a path with spaces that ends in \ as "...\", and the tool reads that \" as a quote
    # mark inside the name (pi-backup's "No such file or directory", 1 Dec 2026).
    # A blank source would be read as the current folder, so blanks are dropped, and nothing to copy stops here.
    $sources = @($from | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    if ($sources.Count -eq 0) { throw "Nothing to copy to ${to}: the list of files to copy is empty." }
    $paths = foreach ($path in $sources + $to) {
        if ($path -match '^[^\\/@:]+@[^\\/:]+:') { $path }
        else { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($path) -replace '\\', '/' }
    }
    & scp -q -i $PiKey -o BatchMode=yes @paths
    if ($LASTEXITCODE -ne 0) { throw "Copying failed: $from -> $to" }
}

function PiRelease([string]$command) {
    # Runs pi-release.sh on the Pi, its progress printing as it goes, and says in plain words how it ended.
    & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 $PiHost $command | Out-Host
    $code = $LASTEXITCODE
    switch ($code) {
        0 { }
        1 { Write-Host 'Nothing changed: see above.' }
        2 { Write-Host 'It did not go live: the desk went back to how it was by itself (see above).' }
        3 { Write-Host 'THE DESK IS NOT ANSWERING and needs someone now (see above).' }
        255 { Write-Host 'The connection to the Pi dropped. Whatever was under way carries on on the Pi by itself, and still switches back if it must. To see how it ended, in a minute or two: pi-rollback.ps1 -List' }
        default { Write-Host "It ended unexpectedly ($code). To see where things stand: pi-rollback.ps1 -List" }
    }
    return $code
}

function DeskBusyReasons([Parameter(Mandatory)][string]$From, [switch]$MayBeDown) {
    # Every reason the desk is busy right now, in words; none means idle. It doesn't decide anything itself: it asks
    # desk_busy.py, the one busy check, as it is in commit $From (never the laptop's working tree), and reads its
    # answer. It runs on the Pi, over ssh.
    # -MayBeDown: a desk that doesn't answer at all has nothing to interrupt (desk_busy.py --may-be-down).
    # Only PiPreflight calls it, and only when ssh and git are here.
    $flags = @(); if ($MayBeDown) { $flags += '--may-be-down' }
    $show = { & { $ErrorActionPreference = 'Continue'; & git -C $MainCheckout show "${From}:scripts/pi/desk_busy.py" 2>$null } }
    $check = & $show
    if ($LASTEXITCODE -ne 0 -or -not $check) {
        # PiPreflight has already found the commit (rev-parse), so this is a commit from before the busy check was
        # added on 1 Dec (438f511).
        return @("Can't read the busy check from ${From}: that commit has no scripts/pi/desk_busy.py (it's older than the busy check), so the desk can't be asked whether it's busy.")
    }
    $check = (@($check) -join "`n") + "`n"
    $answer = & {
        $ErrorActionPreference = 'Continue'
        # Sent rather than read from the Pi, so the check is the one in the commit PiPreflight checks.
        $check | & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "python3 -I - $flags" 2>$null
    }
    $code = $LASTEXITCODE
    $why = @()
    foreach ($line in @($answer)) {
        if ($line -like 'busy: *') { $why += $line.Substring(6) }
        elseif ($line -like 'note: *') { Write-Host "  ($($line.Substring(6)))" }
    }
    if ($code -ne 0 -and $why.Count -eq 0) {
        $why += "Can't ask the Pi what the desk is doing (it ended with $code)."
    }
    return $why
}

$script:fetchedMain = $null
function MainFetched {
    # Fetches GitHub's main once per run, so origin/main is GitHub's now; true if that worked.
    if ($null -eq $script:fetchedMain) {
        $script:fetchedMain = & { $ErrorActionPreference = 'Continue'; & git -C $MainCheckout fetch --quiet origin main 2>$null; $LASTEXITCODE -eq 0 }
    }
    return $script:fetchedMain
}

function CiRefusals([string]$sha) {
    # Is $sha on GitHub's main, and did "Desk checks" pass for it? Every reason not, in words.
    $ErrorActionPreference = 'Continue'      # (a tool's own error output is a refusal here, not a crash)
    $short = $sha.Substring(0, 7)
    $why = @()
    if (-not (MainFetched)) {
        $why += "Can't reach GitHub to check origin/main."
    } else {
        & git -C $MainCheckout merge-base --is-ancestor $sha origin/main 2>$null
        if ($LASTEXITCODE -ne 0) { $why += "$short isn't on origin/main: merge it to main on GitHub first." }
    }
    Push-Location $MainCheckout
    try {
        $runs = & gh run list --workflow 'Desk checks' --commit $sha --json conclusion,status --limit 20 2>$null
        $asked = $LASTEXITCODE -eq 0
    } finally { Pop-Location }
    if (-not $asked) {
        $why += "Can't ask GitHub whether Desk checks passed for $short (is gh up to date and logged in?)."
    } elseif (-not (@($runs | ConvertFrom-Json) | Where-Object { $_.conclusion -eq 'success' })) {
        $why += "Desk checks haven't passed for $short on GitHub (none ran, still running, or failed)."
    }
    return $why
}

$LockBusy = 75     # flock's exit code (-E) when the Pi's release lock is held
$LockHeld = 'Another deploy, rollback, room push or service install is running on the Pi right now.'

function PiLockRefusals {
    # Is the Pi's release lock free? Every Pi job that changes the desk takes it (pi-release.sh, the service
    # install, PiLocked), so at most one runs at a time. Asks only: takes it for an instant and lets go.
    $null = & { $ErrorActionPreference = 'Continue'; & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "flock -n -E $LockBusy $PiDesk/.release.lock true" 2>$null }
    if ($LASTEXITCODE -eq $LockBusy) { return @($LockHeld) }
    if ($LASTEXITCODE -ne 0) { return @("Can't reach the Pi to check nothing else is running there (ssh ended with $LASTEXITCODE).") }
    return @()
}

function PiPreflight {
    # The one check before anything changes the desk on the Pi (deploy, rollback, room push, service install). Every
    # reason not to go, in words; then it refuses, changing nothing, and stops the script (exit 1), or with -Emergency
    # says so, logs it and goes on, except a missing ssh, scp or git, or another job holding the Pi's lock (those still
    # refuse: see below).
    #   -Ref        the commit going onto the Pi: it must be on GitHub's main, with Desk checks passed (needs gh).
    #               The busy check is desk_busy.py from that commit, never the laptop's working tree.
    #   -DeskMayBeDown   a desk that doesn't answer at all isn't a refusal (see DeskBusyReasons)
    #   -CheckOnly  only says whether it would go: a refusal returns nothing instead of stopping the script
    # Always: the tools it needs are there, the desk isn't busy, and the Pi's release lock is free.
    # Returns the commit's full sha.
    param([Parameter(Mandatory)][string]$What, [Parameter(Mandatory)][string]$Ref, [switch]$DeskMayBeDown,
          [switch]$CheckOnly, [switch]$Emergency)
    Write-Host "Checking before $What..."
    $why = @()
    $missing = @('ssh', 'scp', 'git', 'gh' | Where-Object { -not (Get-Command $_ -ErrorAction SilentlyContinue) })
    foreach ($tool in $missing) { $why += "$tool isn't installed (or isn't on PATH), and $What needs it." }

    $sha = $null
    if ($missing -notcontains 'git') {
        $null = MainFetched
        $sha = & { $ErrorActionPreference = 'Continue'; & git -C $MainCheckout rev-parse --verify --quiet "$Ref^{commit}" 2>$null }
    }
    if (-not $sha) {
        # Without a commit there's nothing to send, emergency or not.
        if ($missing -notcontains 'git') { $why += "git can't find $Ref." }
        $why | ForEach-Object { Write-Host "  - $_" }
        Write-Host 'REFUSED: nothing was sent to the Pi.'
        exit 1
    }
    $sha = "$sha".Trim()
    if ($missing -notcontains 'gh') { $why += @(CiRefusals $sha) }
    # (Without ssh there's no asking the Pi; that's refused above already. git is here, or it stopped above.)
    if ($missing -notcontains 'ssh') { $why += @(DeskBusyReasons -From $sha -MayBeDown:$DeskMayBeDown) }
    if ($missing -notcontains 'ssh') { $why += @(PiLockRefusals) }

    if ($why.Count -eq 0) {
        Write-Host "Checks passed for $What."
        return $sha
    }
    $why | ForEach-Object { Write-Host "  - $_" }
    # Some refusals no emergency can go past, because the script would fail partway after changing something: a tool
    # it needs to reach or copy to the Pi is missing (gh only checks CI, which an emergency may skip), or another job
    # holds the Pi's lock (PiLocked and pi-release.sh would refuse anyway). Not logged as a bypass: there isn't one.
    $hard = @($missing | Where-Object { $_ -ne 'gh' }) + @($why | Where-Object { $_ -eq $LockHeld })
    if ($Emergency -and -not $CheckOnly -and $hard.Count) {
        Write-Host 'REFUSED, even as an emergency (a missing tool or another job on the Pi can''t be gone past): nothing was sent to the Pi.'
        exit 1
    }
    if ($CheckOnly) {
        Write-Host "A check only: $What now would be REFUSED (above)."
        return $null
    }
    if (-not $Emergency) {
        Write-Host 'REFUSED: nothing was sent to the Pi.'
        exit 1
    }
    $root = if ($MainCheckout) { $MainCheckout } else { Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }
    $log = Join-Path $root 'logs\deploy-guard.log'
    New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') EMERGENCY $What of $Ref ($sha) by $env:USERNAME past: $($why -join ' ')"
    Add-Content -Path $log -Value $line -Encoding utf8
    Write-Host "EMERGENCY: going ahead anyway. Logged to $log"
    return $sha
}

function PiLocked([string]$command) {
    # Runs a command on the Pi holding the release lock, so it can't overlap a deploy, rollback, room push or
    # service install; refuses in words if one is running. Stops the script if it fails.
    # (-c runs it through the Pi's shell, so the whole of a command with ; or a loop is inside the lock.)
    $quoted = "'" + ($command -replace "'", "'\''") + "'"
    & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "flock -n -E $LockBusy $PiDesk/.release.lock -c $quoted"
    if ($LASTEXITCODE -eq $LockBusy) { throw "$LockHeld Not done: $command" }
    if ($LASTEXITCODE -ne 0) { throw "The Pi command failed ($LASTEXITCODE): $command" }
}

# The house files: the Pi's copies are the real ones (ADR 0004). This computer keeps its own copies beside the repo
# (HouseFolder, in ..\house.ps1; never in git), and pi-mirror.json there records the fingerprint (sha256) of each as it
# was on the Pi when last pulled ('none': the Pi had no copy).
$RoomFiles = 'room.json', 'lights.json', 'house.json'

function PiFileHash([string]$name) {
    # The sha256 of one of the Pi's house files, 'none' if the Pi has no copy, or $null if it can't be asked.
    $out = & { $ErrorActionPreference = 'Continue'; & ssh -i $PiKey -o BatchMode=yes -o ConnectTimeout=8 $PiHost "if [ -e $PiDesk/$name ]; then sha256sum $PiDesk/$name; else echo none; fi" 2>$null }
    if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
    return ("$out" -split '\s+')[0]
}

function LocalFileHash([string]$name) {
    # The sha256 of this computer's copy of a house file, byte for byte; 'none' if there isn't one.
    $path = HousePath $name
    if (-not (Test-Path -LiteralPath $path)) { return 'none' }
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower()
}

function MirrorHashes {
    # The fingerprints in this computer's pi-mirror.json, as a hashtable; empty if there is none yet.
    $path = HousePath 'pi-mirror.json'
    $hashes = @{}
    if (Test-Path -LiteralPath $path) {
        $files = (Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json).files
        foreach ($p in $files.PSObject.Properties) { $hashes[$p.Name] = $p.Value }
    }
    return $hashes
}

function WriteMirror([hashtable]$hashes) {
    # Writes pi-mirror.json, the house files in $RoomFiles' order. By hand: Windows PowerShell's ConvertTo-Json spreads
    # it oddly and escapes apostrophes.
    $lines = @('{',
        '  "_note": "Fingerprints (sha256) of the Pi''s house files as they were last pulled to (or pushed from) this computer with scripts/pi/pi-config.ps1; none: the Pi had no copy. The Pi''s copies are the real ones (docs/adr/0004).",',
        "  `"pulled`": `"$(Get-Date -Format 'yyyy-MM-dd HH:mm')`",",
        '  "files": {',
        (($RoomFiles | Where-Object { $hashes[$_] } | ForEach-Object { "    `"$_`": `"$($hashes[$_])`"" }) -join ",`n"),
        '  }',
        '}')
    [IO.File]::WriteAllText((HousePath 'pi-mirror.json'), ($lines -join "`n") + "`n")
}

function DeployedReport([string]$ref) {
    # What the Pi runs, seen two ways: the DEPLOYED record a deploy writes, and what the live desk itself answers
    # (/api/version, from the commit git archive wrote into its code). Then where that stands against $ref. Reads only.
    $ErrorActionPreference = 'Continue'      # (a tool's own error output is a line below, not a crash)
    $recorded = $null
    try { $recorded = ((Pi "cat $PiDesk/DEPLOYED") -join '').Trim() } catch { }
    $live = $null
    $desk = "http://$($PiHost -replace '^.*@', ''):8000"
    try {
        $live = (Invoke-RestMethod "$desk/api/version" -TimeoutSec 8).commit
        if (-not $live) { $liveSays = "the desk doesn't know its commit (its code wasn't sent by a deploy)" }
    } catch {
        $response = $_.Exception.Response
        if ($response -and [int]$response.StatusCode -eq 404) { $liveSays = 'the desk is from before it could say its commit' }
        else { $liveSays = "can't ask the desk ($($_.Exception.Message))" }
    }
    if ($recorded) { "The deploy record says: $($recorded.Substring(0, [Math]::Min(7, $recorded.Length)))" }
    else { "The deploy record: can't read $PiDesk/DEPLOYED on the Pi." }
    if ($live) { "The desk says it runs: $($live.Substring(0, 7))" } else { "The desk says it runs: $liveSays." }
    if ($live -and $recorded -and -not ($live.StartsWith($recorded) -or $recorded.StartsWith($live))) {
        "THE RECORD AND THE DESK DISAGREE: the desk is what counts. Deploy again from main to put them back in step."
    }

    $running = if ($live) { $live } else { $recorded }
    if (-not $running) { return }
    if (-not $live) { "(Only the record says so: the desk can't confirm it, and the record has been wrong before.)" }
    $known = & git -C $MainCheckout rev-parse --verify --quiet "$running^{commit}" 2>$null
    $target = & git -C $MainCheckout rev-parse --verify --quiet "$ref^{commit}" 2>$null
    if (-not $known -or -not $target) { "$($running.Substring(0, [Math]::Min(7, $running.Length))) isn't a commit this laptop's git knows, so it can't be compared with $ref."; return }
    $known = $known.Trim(); $target = $target.Trim()
    $ahead = & git -C $MainCheckout rev-list --count "$target..$known"
    $behind = & git -C $MainCheckout rev-list --count "$known..$target"
    if ($known -eq $target) { "That's ${ref}: up to date." }
    elseif ([int]$ahead -eq 0) { "That's $behind commit(s) behind $ref." }
    else { "That commit isn't on $ref (the Pi runs code that was never merged)." }
}

function ServiceReport {
    # The service file the Pi's systemd runs the desk under, and whether systemd has been restarting it. Reads only.
    # Type=notify with a watchdog is the file from the watchdog onwards; Type=simple is the one from before it.
    $ErrorActionPreference = 'Continue'      # (a tool's own error output is a line below, not a crash)
    $show = @{}
    try {
        Pi 'systemctl show lightdesk -p Type -p WatchdogUSec -p ActiveState -p NRestarts' | ForEach-Object {
            $key, $value = "$_" -split '=', 2
            if ($key) { $show[$key.Trim()] = "$value".Trim() }
        }
    } catch { }
    if (-not $show.Type) { return "Can't ask the Pi's systemd about the desk's service." }
    $file = if ($show.Type -eq 'notify') { "Type=notify, watchdog $($show.WatchdogUSec): the watchdog's file" }
            else { "Type=$($show.Type): the file from before the watchdog" }
    "$file. The desk is $($show.ActiveState); systemd restarted it $($show.NRestarts) time(s) since it was last started."
}

function RoomFilesDrift {
    # One line per house file: do the Pi's copy, this computer's copy and the last pull's fingerprint agree? Reads only.
    $mirror = MirrorHashes
    foreach ($name in $RoomFiles) {
        $pi = PiFileHash $name
        $here = LocalFileHash $name
        $was = $mirror[$name]
        if (-not $pi) { "${name}: can't read the Pi's copy." }
        elseif (-not $was) { "${name}: not pulled to this computer yet (pi-config.ps1 -Pull)." }
        elseif ($pi -eq $was -and $here -eq $was) { "${name}: this computer's copy matches the Pi." }
        elseif ($pi -eq $was) { "${name}: this computer's copy has a change the Pi doesn't have yet. With Peter's yes: pi-config.ps1 -Push $name" }
        elseif ($pi -eq $here) { "${name}: the Pi has this computer's copy, but the fingerprint is old. Run pi-config.ps1 -Pull." }
        elseif ($here -eq $was) { "${name}: the Pi's copy has changed since the last pull (the room editor, probably). Run pi-config.ps1 -Pull." }
        else { "${name}: both the Pi's copy and this computer's changed since the last pull. Pull first (after moving this computer's copy aside), then make the change again on top." }
    }
}
