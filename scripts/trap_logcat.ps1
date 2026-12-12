param(
    [int]$WaitSeconds = 300,
    [int]$CaptureSeconds = 60,
    [string]$OutputRoot = "D:\OneUI-8.5-Pacman\logs\first-boot",
    # Recovery also answers adb but has no logcat, so waiting for "any adb" ends
    # the trap on the wrong target. Only the booted system counts by default.
    [switch]$AcceptRecovery
)

# system_server crash loops are invisible in kmsg: Nothing's kernel logger stops
# at "Boot into system_server". The evidence lives in logcat and tombstones, so
# grab them the moment adbd appears rather than after the device settles.

$ErrorActionPreference = "SilentlyContinue"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$dest = Join-Path $OutputRoot "$stamp-logcat"
New-Item -ItemType Directory -Force -Path $dest | Out-Null

$wanted = if ($AcceptRecovery) { @("device", "recovery") } else { @("device") }
Write-Host "Waiting up to $WaitSeconds s for adb state in: $($wanted -join ', '). Boot the port now."
$start = Get-Date
$state = ""
$sawUnauthorized = $false
while (((Get-Date) - $start).TotalSeconds -lt $WaitSeconds) {
    $state = (& adb get-state 2>$null)
    if ($state -in $wanted) { break }
    # ro.adb.secure=1 with no key in /data/misc/adb: adbd is up but unusable,
    # and the confirmation dialog needs a SystemUI that is not coming.
    if (((& adb devices) -join "`n") -match "unauthorized") {
        $sawUnauthorized = $true
        break
    }
    Start-Sleep -Milliseconds 500
}
if ($sawUnauthorized) {
    Write-Error ("Device is UNAUTHORIZED: adbd runs but will not accept commands, " +
        "and no SystemUI can show the auth prompt. Build the debug variant " +
        "(work/config/critical-overlays-v8.json) instead of waiting.")
    exit 3
}
if ($state -notin $wanted) {
    Write-Error "adbd never reached $($wanted -join '/') within $WaitSeconds s."
    exit 2
}
$elapsed = ((Get-Date) - $start).TotalSeconds
Write-Host ("adb is up after {0:N1}s, state=$state. Capturing..." -f $elapsed)
"state=$state after ${elapsed}s" | Set-Content -Encoding utf8 (Join-Path $dest "adb-state.txt")

# Stream the live log first: a crash loop keeps producing new evidence.
$stream = Start-Process -FilePath "adb" `
    -ArgumentList "logcat","-b","all","-v","threadtime" `
    -RedirectStandardOutput (Join-Path $dest "logcat-stream.txt") `
    -NoNewWindow -PassThru

& adb shell getprop            > (Join-Path $dest "getprop.txt")           2>&1
& adb shell ps -A -Z           > (Join-Path $dest "ps.txt")                2>&1
& adb logcat -b crash -d -v threadtime > (Join-Path $dest "logcat-crash.txt")   2>&1
& adb logcat -b events -d -v threadtime > (Join-Path $dest "logcat-events.txt") 2>&1
& adb logcat -b main,system -d -v threadtime > (Join-Path $dest "logcat-main.txt") 2>&1
& adb shell ls -la /data/tombstones > (Join-Path $dest "tombstones-list.txt") 2>&1
& adb shell ls -la /data/anr        > (Join-Path $dest "anr-list.txt")        2>&1
& adb shell dmesg              > (Join-Path $dest "dmesg.txt")             2>&1

Write-Host "Streaming logcat for $CaptureSeconds s to catch repeated crashes..."
Start-Sleep -Seconds $CaptureSeconds
if ($stream -and -not $stream.HasExited) { Stop-Process -Id $stream.Id -Force }

# Tombstones and ANR traces name the failing component directly.
& adb pull /data/tombstones (Join-Path $dest "tombstones") 2>$null | Out-Null
& adb pull /data/anr        (Join-Path $dest "anr")        2>$null | Out-Null

Get-ChildItem $dest -Recurse -File |
    Select-Object @{n="File";e={$_.FullName.Substring($dest.Length + 1)}}, Length |
    Sort-Object File | Format-Table -AutoSize

Write-Host "Evidence saved to $dest"
