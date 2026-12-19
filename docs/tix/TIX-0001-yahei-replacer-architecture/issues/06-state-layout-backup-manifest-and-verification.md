---
id: TIX-0001-06
title: Define state directory layout, backup manifest, and verification checks
labels: [wayfinder:grilling]
status: closed
assignee: user
blocked_by: [03-replacement-and-update-recovery-strategy.md]
parent: ../map.md
---

## Question

Given the locked dual-mode replacement architecture (`Registry Redirection` and `Direct Replace` with a `Restore-First Gate`, persisted built `.ttc` bundle for `re-apply`, `Quarantine Store` for `msyh*_0.ttc`, and `Surgical Rollback` with SHA-256 verification and update-aware stock protection), where should the tool's state directory live (for example, `%ProgramData%` vs `%LOCALAPPDATA%` vs portable), what exact schema must the deployment and backup manifest capture to support both modes cleanly across Windows cumulative and feature updates, and what integrity and drift verification checks should `status`/`doctor`, `re-apply`, and `restore` enforce?

## Resolution

Decisions locked with the user; see [ADR-0004: State Directory Layout, Deployment Manifest, and Verification Contract](../../../adr/ADR-0004-state-directory-manifest-and-verification.md) and [GLOSSARY.md](../../../../GLOSSARY.md) for the architectural record and shared vocabulary.

- **Canonical State Directory:** Store machine-wide state at `%ProgramData%\MicrosoftYaHeiReplacer\` (on `%SystemDrive%` `C:` for `MoveFileExW` same-volume **Direct Replace** staging, readable by unprivileged `status`/`doctor`, writable by Administrator), with an optional `--state-dir` / environment override enforcing same-volume validation for **Direct Replace**.
- **Manifest Format & Layout:** Single versioned JSON **Deployment Manifest** (`state.json` with `schema_version`, atomic temp-file + `os.replace` writes, exclusive lockfile) plus dedicated `bundle/`, `backups/`, `quarantine/`, and `staging/` subdirectories.
- **Pending Reboot Window Lifecycle:** Explicit lifecycle states (`idle`, `pending_reboot_apply`, `active`, `pending_reboot_restore`) verified via Windows boot-session ID and `PendingFileRenameOperations`. Refuse stacking new `apply`, `re-apply`, or `restore` operations before reboot completes unless `--force` is passed or unexecuted pending renames are explicitly canceled.
- **Line-Level `FontLink\SystemLink` Rollback:** Record exact rewritten lines per `REG_MULTI_SZ` value and revert only tool-modified lines during **Surgical Rollback**, preserving new fallback lines appended by Windows Update inside existing keys (such as `Segoe UI`) and never recreating keys Windows Update removed.
- **Quarantine Store Restoration Policy:** Restore a quarantined **Collision Copy** (such as `msyh_0.ttc`) only if baseline `HKLM\...\Fonts` explicitly referenced it so no registry value dangles; keep unregistered orphan **Collision Copies** archived in `quarantine/`.
- **Multi-Signal Stock Verification (`Direct Replace`):** Verify changed `C:\Windows\Fonts\msyh*.ttc` files using NTFS hardlink into `C:\Windows\WinSxS\` plus OpenType `head.fontRevision` / `name` Version and OS `CurrentBuild.UBR` comparison against the backup. Preserve newer-or-equal WinSxS stock on `restore` and refresh the stock backup on `re-apply`; block unrecognized non-WinSxS edits unless `--force`.
- **Idle Retention & Corruption Policy:** On return to `idle` after `restore`, clear `staging/` and copied active `bundle/` (~50 MB reclaimed) while keeping `state.json` (idle + audit/quarantine index), `quarantine/` (never auto-deleted), and latest verified stock `backups/`. Hard-block `re-apply` and `restore` on corrupt/unreadable `state.json` or any SHA-256 mismatch with manual recovery steps, alongside an explicit emergency `restore --reset-registry` flag for lost manifests when stock `msyh*.ttc` exists.
- **`status` vs `doctor` Verification Contract:** Split fast summary `status` (lifecycle state, **Replacement Mode**, pending-reboot status, **Font Bundle** hash, drift count) from deep audit `doctor` (`HKLM`/`HKCU` Fonts, all `FontLink\SystemLink` entries, `C:\Windows\Fonts\msyh*` SHA-256 + WinSxS hardlink check with detect-and-warn `DISM`/`sfc` hints, `PendingFileRenameOperations`, `FontCache` checks with admin-required marker when unprivileged, and **State Directory** SHA-256 checks). Both support `--json` and deterministic exit codes (`0` = clean, `1` = error/corrupt, `2` = drift/pending-reboot/warnings).
