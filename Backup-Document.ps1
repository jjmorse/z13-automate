<#
Backup-Document.ps1
Weekly snapshot of one document to the NAS, dated the previous Wednesday.

Copies the file set as DocumentBackupSource in local-settings.json to the folder set as DocumentBackupDestination in the same file, as <base name> YYYY.MM.DD<extension>, ONLY if its contents (SHA-256) differ from the newest "<base name> YYYY.MM.DD<extension>" already there (exact name match). Never overwrites an existing file. Run by the "Weekly Document Backup" task (Thursdays 09:00, see Register-DocumentBackup.ps1). -DryRun reports only.

local-settings.json sits next to this script and is git-ignored. Copy local-settings.example.json to local-settings.json and set DocumentBackupSource and DocumentBackupDestination. The script stops with an error in its log if the file or either key is missing.
#>
param([switch]$DryRun)

$ErrorActionPreference = 'Stop'

$logDir = Join-Path $env:LOCALAPPDATA 'DocumentBackup'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'backup.log'
# Out-File -Encoding utf8, not Tee-Object: PS 5.1's Tee -Append writes UTF-16 and garbles a mixed log.
function Note($m){ $line = ('{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m); $line | Out-File -FilePath $log -Append -Encoding utf8; $line }

# Source and destination come from local-settings.json next to this script (git-ignored).
$cfgFile = Join-Path $PSScriptRoot 'local-settings.json'
$cfgHelp = 'Copy local-settings.example.json to local-settings.json next to this script and set DocumentBackupSource and DocumentBackupDestination.'
if (-not (Test-Path -LiteralPath $cfgFile)) { Note "ABORT: settings file not found: $cfgFile. $cfgHelp"; exit 1 }
try { $cfg = Get-Content -LiteralPath $cfgFile -Raw | ConvertFrom-Json } catch { Note "ABORT: cannot read $cfgFile ($($_.Exception.Message)). $cfgHelp"; exit 1 }
$src    = $cfg.DocumentBackupSource
$dstDir = $cfg.DocumentBackupDestination
if ([string]::IsNullOrWhiteSpace($src)) { Note "ABORT: DocumentBackupSource is missing or empty in $cfgFile. $cfgHelp"; exit 1 }
if ([string]::IsNullOrWhiteSpace($dstDir)) { Note "ABORT: DocumentBackupDestination is missing or empty in $cfgFile. $cfgHelp"; exit 1 }

$srcName = Split-Path -Leaf $src
$base    = [System.IO.Path]::GetFileNameWithoutExtension($src)
$ext     = [System.IO.Path]::GetExtension($src)

if ($DryRun) { Note 'DRY RUN - nothing will be copied.' }

# Most recent Wednesday strictly before today (Thursday run -> yesterday).
$today = (Get-Date).Date
$back  = ([int]$today.DayOfWeek - [int][DayOfWeek]::Wednesday + 7) % 7
if ($back -eq 0) { $back = 7 }
$stamp  = $today.AddDays(-$back).ToString('yyyy.MM.dd')
$target = Join-Path $dstDir ("$base $stamp$ext")

# SAFETY 1: local document must exist.
if (-not (Test-Path -LiteralPath $src)) { Note "ABORT: source not found: $src"; exit 1 }

# SAFETY 2: NAS must be reachable. Retry for up to 8 h (asleep, away, NordVPN, NAS offline);
# Task Scheduler's restart-on-failure does not trigger on a non-zero exit code.
$tries = 0
while (-not (Test-Path -LiteralPath $dstDir)) {
  $tries++
  if ($tries -gt 32) { Note "ABORT: NAS unreachable after 8 h ($dstDir)."; exit 1 }
  Note "NAS unreachable ($dstDir); retry $tries/32 in 15 min."
  Start-Sleep -Seconds 900
}

$srcHash = (Get-FileHash -LiteralPath $src -Algorithm SHA256).Hash

# Newest existing copy: only names that are exactly "<base name> YYYY.MM.DD<extension>" (case-insensitive, as Windows names are), picked by the date stamp in the name, not by file time. A wildcard would also match other documents whose names start the same way.
$nameRx = '^' + [regex]::Escape($base) + ' (\d{4}\.\d{2}\.\d{2})' + [regex]::Escape($ext) + '$'
$newest = Get-ChildItem -LiteralPath $dstDir -File |
  Where-Object { $_.Name -imatch $nameRx } |
  Sort-Object @{ Expression = { [regex]::Match($_.Name, $nameRx, [System.Text.RegularExpressions.RegexOptions]::IgnoreCase).Groups[1].Value } } -Descending |
  Select-Object -First 1

if ($newest -and (Get-FileHash -LiteralPath $newest.FullName -Algorithm SHA256).Hash -eq $srcHash) {
  Note "UNCHANGED: $srcName matches newest NAS copy '$($newest.Name)'; nothing to do."
  exit 0
}

if (Test-Path -LiteralPath $target) {
  Note "SKIP: '$target' already exists with different contents; not overwriting."
  exit 0
}

$prev = if ($newest) { $newest.Name } else { '(none)' }
if ($DryRun) { Note "WOULD COPY: $srcName -> '$target' (changed since '$prev')."; exit 0 }

Copy-Item -LiteralPath $src -Destination $target
if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $srcHash) {
  Note "FAILED: hash mismatch after copy to '$target'."
  exit 1
}
Note "COPIED: $srcName -> '$target' (changed since '$prev'), hash verified."
exit 0
