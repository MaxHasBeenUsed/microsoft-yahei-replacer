---
id: TIX-0001-03
title: Choose Windows replacement mechanism, WinRE avoidance, and update-recovery flow
labels: [wayfinder:grilling]
status: closed
assignee: user
blocked_by: [01-windows-yahei-resolution-and-update-mechanics.md]
parent: ../map.md
---

## Question

Based on the researched coverage and risk tradeoffs of registry redirection, live TrustedInstaller/pending-rename replacement, and WinRE replacement, which replacement mechanism should we lock? How should manual post-update re-apply detect and clean up `msyh_0.ttc`, restored stock files, and stale Windows Font Cache state, and what guarantees must manual rollback/restore provide?

## Resolution

Decisions locked with the user; see [ADR-0001: Dual-Mode YaHei Replacement](../../../adr/ADR-0001-dual-mode-yahei-replacement.md) and [GLOSSARY.md](../../../../GLOSSARY.md) for the architectural record and shared vocabulary.

- **Two parallel first-class Replacement Modes (no default, no automatic fallback, no WinRE):**
  1. **Registry Redirection:** Place generated custom `.ttc` files side-by-side inside `C:\Windows\Fonts\` using dedicated non-stock filenames (for example, `msyh_custom.ttc`, `msyhbd_custom.ttc`, and `msyhl_custom.ttc`) so `ALL APPLICATION PACKAGES` read ACLs are inherited automatically and relative-filename conventions match stock Windows entries. Redirect all YaHei `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` values (both English and Chinese display names) and dynamically rewrite all `FontLink\SystemLink` entries referencing `MSYH*.TTC` (including the 31-character truncated `Segoe UI Variable*` value names). Stock `msyh*.ttc` files and WinSxS hardlinks remain untouched (`sfc /scannow` passes).
  2. **Direct Replace (`PendingFileRenameOperations`):** Perform safe unlink-and-swap of `C:\Windows\Fonts\msyh*.ttc` via `smss.exe` delayed rename on reboot. Never overwrite a stock file in place: the NTFS hardlink must be broken first so the WinSxS store payload is never mutated. This mode covers hardcoded-path loaders and avoids `FontLink\SystemLink` rewrites, accepting `sfc /scannow` divergence and `TrustedInstaller`/ACL handling. WinRE offline replacement is explicitly excluded.
- **Restore-First Gate:** Only one Replacement Mode may be active at a time. Attempting to apply a different mode while an Active Deployment exists is refused until the user runs `restore` first.
- **Collision Copies (`msyh*_0.ttc` / `_1` / `_2`) and Per-User `HKCU` Conflicts:** In both modes, redirect every YaHei `HKLM\...\Fonts` entry (English and Chinese) to the active target so zero duplicate family registrations remain. Quarantine orphaned `msyh*_0.ttc` files out of `C:\Windows\Fonts\` into the Quarantine Store rather than permanently deleting them (preserving clean stock copies on previously mutated hosts where `msyh_0.ttc` may be the only surviving stock binary). Detect conflicting `HKCU\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` YaHei entries and warn/block until cleared.
- **Font Cache Rebuild and Reboot Contract:** On `apply`, `re-apply`, and `restore`, always stop the `FontCache` service, delete `C:\Windows\System32\FNTCACHE.DAT` and `C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache\*`, and require a manual reboot. Never auto-reboot and do not promise live `WM_FONTCHANGE` hot-reload consistency.
- **Manual Post-Update `re-apply` Flow:** Persist the last-applied built `.ttc` bundle and deployment state manifest inside the tool's state directory. Manual `re-apply` audits Font Drift (reset `HKLM\...\Fonts`, reset `FontLink\SystemLink`, newly created `msyh*_0.ttc`, or Windows Update restoring `msyh*.ttc` in Direct Replace mode), refreshes the stock backup when a newer Windows Update stock binary appears, quarantines any new Collision Copies, clears font caches, and re-applies the active mode idempotently without needing the original source fonts.
- **Manual `restore` / Surgical Rollback Guarantees:** Restore only the specific registry values and entries modified by the tool (preserving newly added Windows Update `FontLink\SystemLink` entries), verify SHA-256 hashes, remove custom `.ttc` files, restore quarantined files where appropriate, and in Direct Replace mode skip downgrading `msyh*.ttc` if Windows Update already restored a newer stock binary while still cleaning up tool state cleanly.
- **WinSxS / SFC Integrity Boundary:** Detect and warn only. Inspect WinSxS hardlink status and print exact manual `DISM /RestoreHealth` and `sfc /scannow` commands if pre-existing corruption is detected; never invoke `DISM` or `sfc` or mutate WinSxS directly.
- **Boot / WinRE Fonts Ruled Out of Scope:** Desktop replacement only. `C:\Windows\Boot\Fonts\msyh_boot.ttf`, `msyhn_boot.ttf`, and EFI System Partition boot fonts are explicitly excluded from scope.
- **Follow-up Tickets Surfaced:**
  - Graduated state directory layout, backup manifest schema, and verification checks from map fog into [Define state directory layout, backup manifest, and verification checks](06-state-layout-backup-manifest-and-verification.md).
  - Added empirical verification task [Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink](07-build-26200-dwrite-and-smss-unlink-verification.md) to validate both modes on Windows 11 25H2 build 26200 before implementation.
