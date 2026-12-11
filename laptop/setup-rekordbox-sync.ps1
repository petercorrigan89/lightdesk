# Sets up the rekordbox sync on this laptop, once: rekordbox's analysis of every track then reaches the lighting desk by
# itself, every ten minutes while the laptop is on, with nothing to plug in or click (laptop/rekordbox_sync.py).
#
#   powershell -ExecutionPolicy Bypass -File laptop\setup-rekordbox-sync.ps1            set up, or update after a change
#   powershell -ExecutionPolicy Bypass -File laptop\setup-rekordbox-sync.ps1 -Remove    take it away again
#
# What it does: a private Python for the sync in %LOCALAPPDATA%\LightDesk\rekordbox-sync (packages pinned in
# laptop\requirements.txt), a copy of the sync's code there (so switching branches in the repo can't break it), and a
# Windows scheduled task, "LightDesk rekordbox sync", that runs it hidden, at the lowest priority, every
# ten minutes. Then it runs one full sync while you watch. It never writes to rekordbox's files.
param(
    # The desk's addresses, tried in order. Left out: the house's own (house.json, through lightdesk\housefiles.py):
    # the Pi on its cable, then on its Wi-Fi, then over Tailscale. Run this again after house.json changes.
    [string[]]$Desk = @(),
    [switch]$Remove,
    [string]$TaskName = "LightDesk rekordbox sync",
    [switch]$NoFirstRun
)
$ErrorActionPreference = "Stop"
$Folder = Join-Path $env:LOCALAPPDATA "LightDesk\rekordbox-sync"
$Repo = Split-Path -Parent $PSScriptRoot
$DeskArgs = @($Desk | ForEach-Object { "--desk", $_ })

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    foreach ($sub in "venv", "app") {
        $p = Join-Path $Folder $sub
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }
    Write-Host "Removed: the scheduled task and the sync's Python. Its log stays in $Folder."
    exit 0
}

New-Item -ItemType Directory -Force $Folder | Out-Null
Start-Transcript -Path (Join-Path $Folder "setup.log") -Append | Out-Null     # every setup's output and errors, kept

# 1. A private Python with the pinned packages, made again when laptop\requirements.txt changes or it doesn't work
#    (about a minute).
$req = Join-Path $Repo "laptop\requirements.txt"
$want = (Get-FileHash $req -Algorithm SHA256).Hash
$venv = Join-Path $Folder "venv"
$have = Join-Path $venv "requirements.sha256"
$works = $false
if (Test-Path "$venv\Scripts\python.exe") {
    & "$venv\Scripts\python.exe" -c "import sqlcipher3, pyrekordbox.utils" 2>$null
    $works = ($LASTEXITCODE -eq 0)
}
if (-not $works -or -not (Test-Path $have) -or (Get-Content $have -Raw).Trim() -ne $want) {
    Write-Host "Setting up the sync's own Python (about a minute; the window stays quiet while it works)..."
    if (Test-Path $venv) { Remove-Item -Recurse -Force $venv }
    & py -3 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Couldn't make a Python environment (is Python installed? 'py -3' should work)" }
    & "$venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r $req
    if ($LASTEXITCODE -ne 0) { throw "Couldn't install the sync's packages" }
    Set-Content -Path $have -Value $want -Encoding ascii
}

# 2. The sync's code, copied out of the repo.
$app = Join-Path $Folder "app\laptop"
if (Test-Path $app) { Remove-Item -Recurse -Force $app }
New-Item -ItemType Directory -Force $app | Out-Null
Copy-Item (Join-Path $Repo "laptop\*.py") $app

# The task's copy of the sync can't see the repo, so it is handed the desk's addresses, read here from house.json.
if (-not $Desk) {
    $Desk = @(& "$venv\Scripts\python.exe" -c "import sys; sys.path.insert(0, sys.argv[1]); from lightdesk import housefiles; print('\n'.join(housefiles.desk_urls()))" $Repo)
    if ($LASTEXITCODE -ne 0) { throw "Couldn't read the desk's addresses from house.json (the message above says why)" }
    $DeskArgs = @($Desk | ForEach-Object { "--desk", $_ })
}

# 3. The scheduled task: hidden (pythonw), lowest priority, one run at a time, every ten minutes.
$action = New-ScheduledTaskAction -Execute "$venv\Scripts\pythonw.exe" `
    -Argument (@("-m", "laptop.rekordbox_sync") + $DeskArgs -join " ") -WorkingDirectory (Join-Path $Folder "app")
# One trigger, repeating every ten minutes for good. Missed runs (laptop asleep or off, nobody signed in) catch up as
# soon as it can (StartWhenAvailable), so no separate trigger at sign-in is needed: two would run it twice.
$every = New-TimeSpan -Minutes 10
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(10) -RepetitionInterval $every
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -Priority 7
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
    -Settings $settings -Description "Sends rekordbox's beat grids, phrases and cues to the lighting desk (read-only)." `
    -Force | Out-Null
Write-Host "Scheduled task '$TaskName' is set up: every 10 minutes."

# 4. One full sync now, so the desk has the library straight away (the first one reads every audio file's first MB:
#    a few minutes; later ones take seconds).
if (-not $NoFirstRun) {
    Write-Host "First sync: reading rekordbox's library and sending it to the desk (a few minutes; please leave this window open)..."
    Push-Location (Join-Path $Folder "app")
    try {
        & "$venv\Scripts\python.exe" -m laptop.rekordbox_sync @DeskArgs --full
    } finally {
        Pop-Location
    }
    if ($LASTEXITCODE -ne 0) { Write-Host "The first sync didn't finish; the log is $Folder\sync.log. The task tries again in 10 minutes." }
}
Stop-Transcript | Out-Null
