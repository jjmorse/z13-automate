# Instructions for AI agents

**This repository is PUBLIC.** Everything here, including the git history, branch names, commit messages, pull request titles and bodies, and review comments, is visible to anyone.

## Never write personal details

Never name or address any of the owner's resources, in any file, comment, test, plan, commit message, branch name or pull request text:

- People: names of the owner or their family, usernames, email addresses.
- Machines and services: hostnames, device names, NAS, share, VPN or Tailscale node names, Wi-Fi network names, domains the owner runs.
- Addresses and identifiers: IP addresses, MAC addresses, serial numbers, account IDs.
- Places: home locations, cities, personal file paths (`/home/<name>`, `C:\Users\<name>`).

Use placeholders instead:

- Host: `<nas-host>`, `<device-name>`.
- IPv4: `192.0.2.10` (RFC 5737 documentation range).
- MAC: `00:00:5E:00:53:01` (RFC 7042 documentation range).
- Paths: `/home/user`, `%USERPROFILE%`.

Real values belong in git-ignored local config (for example `local-settings.json`, copied from `local-settings.example.json`), passed as install arguments, or in the owner's private repository, never here.

## Before every commit and push

1. Scan the staged diff and the commit message for anything in the list above.
2. Fix anything found before committing. If something already pushed contains personal details, stop and tell the owner; do not try to rewrite history on your own.
3. Tell any subagent that works in this repository the same rules.
