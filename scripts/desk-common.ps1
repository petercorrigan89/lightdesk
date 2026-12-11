# Shared by the laptop scripts that talk to the desk on the Pi over its web page (dot-sourced:
# . "$PSScriptRoot\desk-common.ps1").
. (Join-Path $PSScriptRoot 'house.ps1')   # HouseFact, HousePath, $PiAddresses

# The desk's web address: $address if one is given, else the Pi's cable address, else its Wi-Fi backup.
function Find-Desk([string]$address = "") {
    if ($address) { return "http://${address}:8000" }
    foreach ($ip in $PiAddresses) {
        $probe = New-Object System.Net.Sockets.TcpClient
        try { $up = $probe.ConnectAsync($ip, 8000).Wait(1500) } catch { $up = $false } finally { $probe.Dispose() }
        if ($up) { return "http://${ip}:8000" }
    }
    throw "Can't reach the desk on the Pi (tried $($PiAddresses -join ' and '), port 8000)."
}

# Posts $body to the desk's /api/$api (colour-test, follow-sun-test) and returns its answer; a refusal stops the
# script with the desk's own reason. -DryRun asks the desk to check the request and change nothing.
function Send-Desk([string]$desk, [string]$api, [hashtable]$body, [switch]$DryRun) {
    if ($DryRun) { $body["dry_run"] = $true }
    $json = $body | ConvertTo-Json -Depth 6 -Compress
    try {
        return Invoke-RestMethod -Method Post -Uri "$desk/api/$api" -Body $json -ContentType "application/json" -TimeoutSec 10
    } catch {
        $msg = $_.ErrorDetails.Message
        if ($msg) { try { $msg = ($msg | ConvertFrom-Json).error } catch {} } else { $msg = $_.Exception.Message }
        throw "The desk said no: $msg"
    }
}

# After a stop the desk still glides back for a while: wait until /api/$api says it's no longer running, so "back"
# is true when it shows. Its last answer, or $null if it was still running (or not answering) after all the tries.
function Wait-Back([string]$desk, [string]$api, [int]$tries = 30, [int]$everyMs = 2000) {
    for ($t = 0; $t -lt $tries; $t++) {
        try { $now = Invoke-RestMethod -Uri "$desk/api/$api" -TimeoutSec 10 } catch { $now = $null }
        if ($now -and -not $now.running) { return $now }
        Start-Sleep -Milliseconds $everyMs
    }
    return $null
}
