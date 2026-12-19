---
id: TIX-0001-01
title: Windows YaHei font resolution, replacement risks, and update mechanics
labels: [wayfinder:research]
status: closed
assignee: research-subagent
blocked_by: []
parent: ../map.md
---

## Question

How does Windows 11 (24H2/25H2, build 26200) load and resolve `Microsoft YaHei` and `Microsoft YaHei UI` across GDI, DirectWrite, UWP/WinUI, Chromium/Electron, and boot/recovery UI? Specifically:

1. Why do `msyh_0.ttc` and `msyh_boot.ttc` appear around Windows Updates, and how do `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts`, `FontSubstitutes`, `FontLink`, WinSxS hardlinks, and the Windows Font Cache (`FontCache`) interact with them?
2. What are the real risks, limitations, and failure modes of direct system-file replacement (`C:\Windows\Fonts\msyh*.ttc` via WinRE or TrustedInstaller/`PendingFileRenameOperations`) compared to non-destructive registry redirection (pointing YaHei & YaHei UI registry entries to a custom side-by-side `.ttc`) versus hybrid approaches?
3. Does non-destructive registry redirection achieve full coverage across Win32, DirectWrite, UWP/WinUI, and browsers without triggering `sfc /scannow` corruption or Windows Update `msyh_0.ttc` conflicts, or are there surfaces that still hardcode `msyh*.ttc`?

## Resolution

Research completed; full source-cited report in [01-windows-yahei-resolution-and-update-mechanics.md](../research/01-windows-yahei-resolution-and-update-mechanics.md).

Key findings:

- Non-destructive registry redirection avoids WinSxS hardlink corruption and `sfc /scannow` failures while covering GDI, DirectWrite, UWP/WinUI 3, WPF, and Chromium/Electron — provided all dual-locale `HKLM\...\Fonts` values and all 78 `FontLink\SystemLink` entries (including 15 `Segoe UI Variable*` entries, 5 truncated at 31 chars) are redirected dynamically and font caches are rebuilt.
- Boot fonts are `.ttf` (`C:\Windows\Boot\Fonts\msyh_boot.ttf` and `msyhn_boot.ttf`), not `.ttc`, owned by `TrustedInstaller` and loaded by `bootmgfw.efi` before Windows or the registry starts — completely isolated from desktop font replacement.
- On this host (Windows 11 25H2, build 26200.10075), `msyh.ttc`/`msyhbd.ttc`/`msyhl.ttc` are NTFS hardlinks to WinSxS `10.0.26100.2454` containing a custom `FontCreator` build, proving in-place replacement mutates the WinSxS store directly. Meanwhile `msyh_0.ttc`/`msyhbd_0.ttc`/`msyhl_0.ttc` are non-hardlinked stock copies (`6.25`/`6.23`, `2023/11/22`) registered under Chinese-locale keys.
- Stack split: GDI uses `FontSubstitutes` and `FontLink\SystemLink`; DirectWrite ignores both and uses `FontCache` + `IDWriteFontFallback`; WPF `GlobalUserInterface.CompositeFont` maps Unicode blocks by family name; Chromium/Electron proxy DirectWrite via `dwrite_font_proxy`.
- Remaining empirical verification gaps (recorded in report Section 5): whether `dwrite.dll` scans unregistered stock `msyh.ttc` left in `C:\Windows\Fonts`, whether custom `.ttc` paths outside `C:\Windows\Fonts` satisfy AppContainer ACLs, and whether cumulative updates reset redirected registry values or re-add `msyh_0.ttc`.
