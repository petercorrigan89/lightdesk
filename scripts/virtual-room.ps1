# The virtual room: Peter's living room on screen, lit by the real desk code on fake lights, playing to music.
# Never touches the real lights, the Pi or the running desk. Run: powershell -File scripts\virtual-room.ps1
#   -B git:main        start with a second desk beside it to compare (or path:<a session's folder>)
#   -Song <files>      add these music files to the song list when the page opens (several: -Song a.mp3,b.mp3,c.flac)
#   -Design <folder>   keep the vine and wall photos here instead (for checks that must not touch Peter's design)
#   -Offline           don't fetch the desk's settings from the Pi's backup
#   -NoBrowser         don't open the page by itself
# Leave the window open while you use it; close it (or press Ctrl+C) to stop.
param([string]$B = "", [string[]]$Song = @(), [string]$Design = "", [int]$Port = 8766, [switch]$Offline, [switch]$NoBrowser)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

# The project's Python (in the main folder's .venv; a session's worktree shares it).
$common = (& git -C $repo rev-parse --path-format=absolute --git-common-dir).Trim()
$candidates = @((Join-Path $repo ".venv\Scripts\python.exe"), (Join-Path (Split-Path $common -Parent) ".venv\Scripts\python.exe"))
$python = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $python) { throw "No .venv found (looked in: $($candidates -join ', ')). Make it with: python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt" }

Write-Host "Virtual room" -ForegroundColor White
Write-Host "  Python: $python"
Write-Host "  Code:   $repo"
$pyArgs = @("-X", "utf8", "-m", "tools.virtual_room", "--port", $Port)
if ($B) { $pyArgs += @("--b", $B) }
if ($Offline) { $pyArgs += "--offline" }
if ($Design) { $pyArgs += @("--design", $Design) }
if ($Song.Count) {
    # Several files: -Song a.mp3,b.mp3 (or "C:\Music\*.mp3"). Run with -File, PowerShell passes a,b as one word, so a
    # name that isn't a file is split at its commas.
    $pyArgs += "--song"
    foreach ($f in $Song) {
        $parts = if (Test-Path -LiteralPath $f) { @($f) } else { $f -split "," }
        foreach ($part in $parts) {
            $part = $part.Trim()
            $found = if (Test-Path -LiteralPath $part) { Resolve-Path -LiteralPath $part } else { Resolve-Path $part }
            foreach ($r in $found) { $pyArgs += $r.Path }
        }
    }
}

if (-not $NoBrowser) {
    # Open the page once the server answers (in the background, so this window shows the server's progress).
    Start-Job -ArgumentList $Port -ScriptBlock {
        param($p)
        for ($i = 0; $i -lt 120; $i++) {
            try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$p/" -TimeoutSec 1 | Out-Null; Start-Process "http://127.0.0.1:$p/"; return } catch { Start-Sleep -Milliseconds 500 }
        }
    } | Out-Null
}
Push-Location $repo
try { & $python @pyArgs }
finally { Pop-Location }
