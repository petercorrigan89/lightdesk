# Builds the phone app and installs it on the phone over Wi-Fi (paired once with Wireless debugging).
# The phone needs Wireless debugging switched on (Settings > Developer options); some phones turn it off after a restart.
# Falls back to the USB cable if the phone is plugged in. Run: powershell -File scripts\install-app.ps1 [-NoBuild]
param([switch]$NoBuild)
$ErrorActionPreference = "Stop"
# The house's addresses (house.json; ..\house.ps1): the app is built with them, and the phone is found by them.
. (Join-Path $PSScriptRoot "house.ps1")
$phone = HouseFact 'phone_home'
$phoneTailscale = HouseFact 'phone_tailscale'
$adb = "C:\dev\android-sdk\platform-tools\adb.exe"
$app = Join-Path $PSScriptRoot "..\app"
$env:JAVA_HOME = "C:\dev\jdk17"; $env:ANDROID_HOME = "C:\dev\android-sdk"

if (-not $NoBuild) {
    Push-Location $app
    try {
        & C:\dev\flutter\bin\flutter.bat build apk --release "--dart-define-from-file=$(HousePath 'house.json')"
        if ($LASTEXITCODE) { throw "build failed" }
    }
    finally { Pop-Location }
}

# First the fixed port 5555 (opened with `adb tcpip 5555`; lasts until the phone restarts), then the
# Wireless debugging port, which changes each time it's switched on, so it's looked up on the network.
& $adb connect "${phone}:5555" | Out-Host
$serial = (& $adb devices | Select-String "^(\S+)\s+device$" | Select-Object -First 1)
if (-not $serial) {
    $found = & $adb mdns services | Select-String "_adb-tls-connect._tcp\s+(\S+)" | Select-Object -First 1
    if ($found) { & $adb connect $found.Matches[0].Groups[1].Value | Out-Host }
    $serial = (& $adb devices | Select-String "^(\S+)\s+device$" | Select-Object -First 1)
}
# The lookup misses the phone while its Tailscale is on (it announces itself there, 25 Oct), so as a last resort
# knock on the ports Android picks Wireless debugging's from, on the home address and then the Tailscale one.
function Find-AdbPort([string]$ip) {
    for ($from = 32768; $from -le 60999; $from += 1000) {
        $tries = foreach ($p in $from..[Math]::Min($from + 999, 60999)) {
            $c = New-Object System.Net.Sockets.TcpClient
            [pscustomobject]@{ Port = $p; Client = $c; Task = $c.ConnectAsync($ip, $p) }
        }
        try { [void][System.Threading.Tasks.Task]::WaitAll([System.Threading.Tasks.Task[]]@($tries.Task), 400) } catch {}
        $tries | Where-Object { $_.Task.Status -eq "RanToCompletion" } | ForEach-Object { $_.Port }   # (open ones)
        $tries | ForEach-Object { $_.Client.Close() }
    }
}
foreach ($ip in @($phone, $phoneTailscale)) {
    if ($serial) { break }
    foreach ($port in @(Find-AdbPort $ip)) {             # whichever open port answers as adb
        if ((& $adb connect "${ip}:$port") -match "^connected") {
            $serial = (& $adb devices | Select-String "^(\S+)\s+device$" | Select-Object -First 1)
            if ($serial) { break }
        }
    }
}
# Re-open the fixed port while connected, so the next install doesn't depend on the changing one.
if ($serial -and $serial.Matches[0].Groups[1].Value -ne "${phone}:5555") {
    & $adb -s $serial.Matches[0].Groups[1].Value tcpip 5555 | Out-Host
    Start-Sleep -Seconds 3
    & $adb connect "${phone}:5555" | Out-Host
    $serial = (& $adb devices | Select-String "^(\S+)\s+device$" | Select-Object -First 1)
}
if (-not $serial) { throw "Phone not found: switch on Wireless debugging (or plug in the cable)." }
$serial = $serial.Matches[0].Groups[1].Value
& $adb -s $serial install -r (Join-Path $app "build\app\outputs\flutter-apk\app-release.apk")
if ($LASTEXITCODE) { throw "install failed" }
Write-Host "Installed on $serial"
