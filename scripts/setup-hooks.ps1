# Turns on this repository's git hooks (.githooks/pre-commit: ruff and the quick structure tests before every commit).
# Once per checkout; worktrees share the setting. Prints the setting when done.
#   powershell -ExecutionPolicy Bypass -File scripts\setup-hooks.ps1
$ErrorActionPreference = 'Stop'
& git -C $PSScriptRoot config core.hooksPath .githooks
if ($LASTEXITCODE -ne 0) { throw 'git config failed' }
Write-Host "Hooks on: core.hooksPath = $((& git -C $PSScriptRoot config core.hooksPath).Trim())"
