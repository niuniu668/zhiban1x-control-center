<#
.SYNOPSIS
  Safe adb helper for the GS705B robot (PC side).

.DESCRIPTION
  Lessons learnt from 2026-12-24:
  * Windows PowerShell / adb.exe strips unescaped double quotes, so an inline
    pattern such as  dmesg | grep -iE "oom|killed process|watchdog|reboot|thermal"
    is split by the device /bin/sh and the bare word `reboot` is executed.
  * `ps w` may hang the device shell for minutes.

  Therefore this helper only sends commands from a fixed read-only whitelist:
  no pipes, no double quotes, no `ps w`, no `reboot`/`kill`/`rm`/writes.
  Output is filtered on the PC side.

  -Reboot is intentionally separate and requires -IUnderstandReboot.
#>
param(
    [switch]$Check,
    [switch]$Reboot,
    [switch]$IUnderstandReboot,
    [string]$AdbPath = $(if ($env:ZHIBAN_ADB) { $env:ZHIBAN_ADB } else { 'adb' }),
    [string]$LogPath = ''
)

$ErrorActionPreference = 'Continue'

$ReadOnlyCommands = @(
    'cat /proc/uptime',
    'grep MemFree /proc/meminfo',
    'cat /var/upgrade/.boot_crash_count',
    'ls -l /var/upgrade/.boot_happened /var/upgrade/.boot_alive_marker /var/upgrade/.boot_crash_count',
    'cat /tmp/sair_state.json',
    'pidof dsh_disp sair audio_service',
    'cat /sys/class/power_supply/battery/voltage_now',
    'cat /sys/class/power_supply/atc260x-usb/voltage_now',
    'tail -n 8 /tmp/dsh_disp.log',
    'tail -n 5 /var/upgrade/xiaozhi.log',
    'md5sum /var/upgrade/test.sh',
    'ls -l /var/upgrade/sair',
    'df /var/upgrade',
    'free',
    'ls /var/upgrade/DISABLE_SAIR_PATCH /var/upgrade/sair_wrapper.log /var/upgrade/sair_new /var/upgrade/sair_backup /var/upgrade/sair_old /var/upgrade/.boot_recovery_log /var/upgrade/.watchdog_triggered'
)

$ForbiddenPattern = '(?i)\breboot\b|\bpoweroff\b|\bhalt\b|\bshutdown\b|\bps\s+w\b|\bkill\b|\brm\b|\bmv\b|\bcp\b|\btouch\b|\bchmod\b|\bchown\b|\bsync\b|[>|`$]|"'

function Write-Log([string]$text) {
    Write-Output $text
    if ($LogPath -ne '') {
        Add-Content -Path $LogPath -Value $text -Encoding UTF8
    }
}

function Assert-CommandAllowed([string]$cmd) {
    if ($ReadOnlyCommands -notcontains $cmd) {
        throw "REFUSED: not in read-only whitelist: $cmd"
    }
    if ($cmd -match $ForbiddenPattern) {
        throw "REFUSED: command matches forbidden pattern: $cmd"
    }
}

if (Test-Path -LiteralPath $AdbPath) {
    $adbExe = $AdbPath
} else {
    $resolved = Get-Command $AdbPath -ErrorAction SilentlyContinue
    if (-not $resolved) {
        throw "adb not found: $AdbPath (install Android Platform Tools or set ZHIBAN_ADB / -AdbPath)"
    }
    $adbExe = $resolved.Source
}

if ($Reboot) {
    if (-not $IUnderstandReboot) {
        throw 'REFUSED: -Reboot requires -IUnderstandReboot. This reboots the real robot.'
    }
    Write-Log ("[{0}] PRE-REBOOT: uptime/marker/crash_count" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
    foreach ($cmd in @('cat /proc/uptime', 'ls -l /var/upgrade/.boot_happened /var/upgrade/.boot_alive_marker /var/upgrade/.boot_crash_count', 'cat /var/upgrade/.boot_crash_count')) {
        Assert-CommandAllowed $cmd
        Write-Log ("[{0}] CMD: {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $cmd)
        Write-Log ((& $adbExe shell $cmd 2>&1 | Out-String).TrimEnd())
        Start-Sleep -Seconds 10
    }
    Write-Log ("[{0}] CMD: sync && reboot (controlled, explicit)" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
    & $adbExe shell 'sync && reboot' 2>&1 | Out-String | Write-Output
    exit 0
}

if (-not $Check) {
    Write-Output 'Usage: safe_robot.ps1 -Check [-LogPath <file>] | -Reboot -IUnderstandReboot'
    exit 2
}

Write-Log ("[{0}] SAFE READ-ONLY CHECK START" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
foreach ($cmd in $ReadOnlyCommands) {
    Assert-CommandAllowed $cmd
    Write-Log ("[{0}] CMD: {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $cmd)
    $out = & $adbExe shell $cmd 2>&1 | Out-String
    if ($out.Trim().Length -gt 0) {
        Write-Log $out.TrimEnd()
    } else {
        Write-Log '(no output)'
    }
    Start-Sleep -Seconds 10
}
Write-Log ("[{0}] SAFE READ-ONLY CHECK END" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
