param(
    [int]$TimeoutSeconds = 180,
    [string]$OutputRoot = "D:\OneUI-8.5-Pacman\logs\first-boot",
    # ramoops survives a reboot but is not re-armed unless it is consumed. A
    # stale dump is byte-identical to a fresh one, so seven runs in a row can
    # silently analyse the same old panic. Clear it once it has been captured.
    [switch]$KeepPstore
)

$ErrorActionPreference = "Continue"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$destination = Join-Path $OutputRoot $stamp
New-Item -ItemType Directory -Force -Path $destination | Out-Null

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
do {
    $state = (& adb get-state 2>$null)
    if ($state -in @("device", "recovery", "sideload")) { break }
    Start-Sleep -Seconds 2
} while ((Get-Date) -lt $deadline)

if ($state -notin @("device", "recovery", "sideload")) {
    "ADB did not become available within $TimeoutSeconds seconds." |
        Set-Content -Encoding utf8 (Join-Path $destination "NO_ADB.txt")
    Write-Error "No ADB device. Boot recovery and re-run to reach pstore/ramoops and nt_log."
    exit 2
}
"adb state: $state" | Set-Content -Encoding utf8 (Join-Path $destination "adb-state.txt")

& adb shell getprop > (Join-Path $destination "getprop.txt")
& adb shell logcat -b all -d -v threadtime > (Join-Path $destination "logcat-all.txt")
& adb shell dmesg > (Join-Path $destination "dmesg.txt") 2>&1
& adb shell ps -A -Z > (Join-Path $destination "ps.txt") 2>&1
& adb shell mount > (Join-Path $destination "mount.txt") 2>&1
& adb shell service list > (Join-Path $destination "services.txt") 2>&1
& adb shell dumpsys activity processes > (Join-Path $destination "activity-processes.txt") 2>&1
& adb shell ls -la /sys/fs/pstore > (Join-Path $destination "pstore-list.txt") 2>&1
& adb shell ls -laR /mnt/vendor/nt_log > (Join-Path $destination "nt-log-list.txt") 2>&1

# Pull each pstore record separately so it can be hashed and compared.
$pstoreDir = Join-Path $destination "pstore"
New-Item -ItemType Directory -Force -Path $pstoreDir | Out-Null
$names = (& adb shell ls /sys/fs/pstore 2>$null) -split "`n" |
    ForEach-Object { $_.Trim() } | Where-Object { $_ }
$hashes = @{}
foreach ($name in $names) {
    $local = Join-Path $pstoreDir $name
    & adb pull "/sys/fs/pstore/$name" $local 2>$null | Out-Null
    if (Test-Path $local) { $hashes[$name] = (Get-FileHash $local -Algorithm SHA256).Hash }
}

if ($hashes.Count -eq 0) {
    "No pstore records. Absence of console-ramoops-0 is not itself an error." |
        Set-Content -Encoding utf8 (Join-Path $pstoreDir "EMPTY.txt")
} else {
    $manifest = Join-Path $destination "pstore-sha256.txt"
    ($hashes.GetEnumerator() | Sort-Object Name |
        ForEach-Object { "$($_.Value)  $($_.Name)" }) |
        Set-Content -Encoding utf8 $manifest

    # Compare against the newest earlier run: identical hashes mean this boot
    # produced no new evidence and any conclusion drawn from it is unfounded.
    $previous = Get-ChildItem $OutputRoot -Directory |
        Where-Object { $_.Name -ne $stamp } |
        Sort-Object Name -Descending |
        ForEach-Object { Join-Path $_.FullName "pstore-sha256.txt" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($previous) {
        $before = Get-Content $previous -Raw
        $now = Get-Content $manifest -Raw
        if ($before -eq $now) {
            $warning = "STALE: pstore is byte-identical to $previous. " +
                "This boot produced no new evidence - do not draw conclusions from it."
            $warning | Set-Content -Encoding utf8 (Join-Path $destination "STALE-PSTORE.txt")
            Write-Warning $warning
        } else {
            Write-Host "pstore differs from the previous run: new evidence captured."
        }
    }

    if (-not $KeepPstore) {
        & adb shell rm -f "/sys/fs/pstore/*" 2>$null | Out-Null
        $remaining = (& adb shell ls /sys/fs/pstore 2>$null) -split "`n" |
            ForEach-Object { $_.Trim() } | Where-Object { $_ }
        if ($remaining) {
            Write-Warning ("pstore not cleared (needs root): " + ($remaining -join ", ") +
                ". The next run may report a stale dump.")
        } else {
            Write-Host "pstore cleared; the next boot will record fresh evidence."
        }
    }
}

Write-Host "First-boot evidence saved to $destination"
