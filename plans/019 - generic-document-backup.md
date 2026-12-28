# 019 - Generic document backup

## Problem

The weekly backup scripts are named after one specific document (a personal file name), which means nothing to other readers of this public repository. They should be generic.

## Decision (owner, 2026-12-13)

Rename to generic names. No history rewrite.

## Design

- The backup script becomes `Backup-Document.ps1` and its register script `Register-DocumentBackup.ps1` (use `git mv`).
- The source file is no longer hard-coded: new `local-settings.json` key `DocumentBackupSource` (full path to the file). The destination key becomes `DocumentBackupDestination`. The backup copies are named `<source base name> YYYY.MM.DD<source extension>`, and the "newest copy" lookup matches only names that are exactly `<source base name> YYYY.MM.DD<source extension>` (case-insensitive, both parts regex-escaped, so `Report Summary 2026.12.09.pdf` is not a copy of `Report.pdf`), and picks the largest `YYYY.MM.DD` stamp, not the file time.
- Scheduled task name: `Weekly Document Backup`; description generic. Log folder `%LOCALAPPDATA%\DocumentBackup`.
- Missing or empty keys stop the script with a clear message, as today.
- `local-settings.example.json`, `README.md`, and every plan that mentions the old name use the generic names. Plan 002 is renamed to `plans/002 - weekly-document-backup.md`.
- After the change, `git grep -i` for the old name returns nothing.
- The code never mentions the old key or task name. The owner migrates by hand on Windows (steps given in chat, not in the repo).
- Public repository: no personal names, hostnames, addresses or paths.

## Test plan

1. PowerShell parse check of both scripts if `pwsh` is available; otherwise careful review.
2. Owner on Windows: update `local-settings.json`, remove the old task, run the new register script, run `Backup-Document.ps1 -DryRun`.
