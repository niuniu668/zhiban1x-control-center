<#
.SYNOPSIS
  Create or verify the desktop shortcut 智伴控制中心.lnk.
#>
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$lnkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) '智伴控制中心.lnk'

$target = $null
if ($env:ZHIBAN_PYTHONW) {
    $target = $env:ZHIBAN_PYTHONW
}
if (-not $target) {
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd) { $target = $cmd.Source }
}
if (-not $target) {
    $py = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($py) {
        $sibling = Join-Path (Split-Path -Parent $py.Source) 'pythonw.exe'
        if (Test-Path -LiteralPath $sibling) { $target = $sibling }
    }
}
if (-not $target) {
    throw "pythonw.exe not found. Install Python 3.10+ and add it to PATH, or set ZHIBAN_PYTHONW to the full pythonw.exe path."
}

$args = "`"$root\main.py`""
$icon = "$root\assets\zhiban.ico"

if (-not (Test-Path -LiteralPath $target)) { throw "pythonw.exe not found: $target" }
if (-not (Test-Path -LiteralPath "$root\main.py")) { throw "main.py not found" }
if (-not (Test-Path -LiteralPath $icon)) { throw "icon not found: $icon" }

$wsh = New-Object -ComObject WScript.Shell
$lnk = $wsh.CreateShortcut($lnkPath)
$lnk.TargetPath = $target
$lnk.Arguments = $args
$lnk.WorkingDirectory = $root
$lnk.IconLocation = $icon
$lnk.WindowStyle = 1
$lnk.Description = '智伴 1X (GS705B) 控制中心'
$lnk.Save()

$chk = $wsh.CreateShortcut($lnkPath)
Write-Output "Shortcut: $lnkPath"
Write-Output "  TargetPath:       $($chk.TargetPath)"
Write-Output "  Arguments:        $($chk.Arguments)"
Write-Output "  WorkingDirectory: $($chk.WorkingDirectory)"
Write-Output "  IconLocation:     $($chk.IconLocation)"
Write-Output "  WindowStyle:      $($chk.WindowStyle)"
