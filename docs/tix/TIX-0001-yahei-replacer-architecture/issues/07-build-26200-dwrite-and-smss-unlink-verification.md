---
id: TIX-0001-07
title: Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink
labels: [wayfinder:task]
status: closed
assignee: user
blocked_by: [03-replacement-and-update-recovery-strategy.md]
parent: ../map.md
---

## Question

Before implementing the two replacement modes on Windows 11 25H2 (build 26200), run two empirical verification checks (ideally in a disposable Windows 11 build 26200 VM or controlled test environment) and record the observed facts:

1. **Registry Redirection — DirectWrite unregistered-file check:** With all 6 English and Chinese `HKLM\...\Fonts` YaHei values and all dynamic `FontLink\SystemLink` entries redirected to side-by-side `C:\Windows\Fonts\msyh*_custom.ttc` (leaving stock `msyh*.ttc` untouched on disk), font caches cleared, and rebooted, verify across GDI, DirectWrite (`GetSystemFontCollection` and `IDWriteFontFallback`), WinUI 3, WPF, and Chromium/Electron whether `dwrite.dll` resolves strictly from `msyh*_custom.ttc` or ever loads the unregistered stock `msyh*.ttc`.
2. **Direct Replace — `smss.exe` vs `TrustedInstaller` hardlink unlink check:** Because `C:\Windows\Fonts\msyh*.ttc` grants `NT AUTHORITY\SYSTEM` only `ReadAndExecute, Synchronize` while `NT SERVICE\TrustedInstaller` owns `FullControl` on the WinSxS-hardlinked MFT record, verify whether `MoveFileExW(..., MOVEFILE_DELAY_UNTIL_REBOOT)` processed by `smss.exe` cleanly unlinks `msyh*.ttc` via `SeRestorePrivilege` without mutating the WinSxS file's content or security descriptor (owner/DACL), or whether a `TrustedInstaller` elevation/token step is required (directly informing the privilege architecture).

## Resolution

Ruled out of scope and superseded by [ADR-0006: Registry-Redirection-Only Replacement and GitHub Actions Verification](../../../adr/ADR-0006-registry-redirection-only-and-ci-verification.md). Because no disposable local Windows 11 VM is available and standard GitHub-hosted Windows runners cannot reboot mid-job or run nested virtualization, **Direct Replace** (`smss.exe` / `PendingFileRenameOperations` / `TrustedInstaller`) and local VM verification were moved to `Out of scope`, and the **Registry Redirection** DirectWrite isolation check was replaced by [Verify Registry Redirection DirectWrite isolation on GitHub Actions windows-11-arm](09-github-actions-dwrite-verification.md).
