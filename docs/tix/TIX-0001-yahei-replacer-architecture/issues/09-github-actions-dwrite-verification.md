---
id: TIX-0001-09
title: Verify Registry Redirection DirectWrite isolation on GitHub Actions windows-11-arm
labels: [wayfinder:task]
status: open
assignee: user
blocked_by: [03-replacement-and-update-recovery-strategy.md, 05-runtime-and-packaging-architecture.md]
parent: ../map.md
---

## Question

Run a non-reboot empirical verification workflow on GitHub Actions (`runs-on: windows-11-arm`, Windows 11 Desktop ARM64) and record the observed facts:

1. Inspect stock `C:\Windows\Fonts\msyh*.ttc`, `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` YaHei values, and `FontLink\SystemLink` entries referencing `MSYH*.TTC` on the `windows-11-arm` runner.
2. Stop `FontCache`, clear `C:\Windows\System32\FNTCACHE.DAT` and `C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache\*`, place distinguishable test `msyh_custom.ttc` (and `msyhbd_custom.ttc` / `msyhl_custom.ttc`) files side-by-side in `C:\Windows\Fonts\` while leaving stock `msyh*.ttc` untouched on disk, redirect all YaHei `HKLM\...\Fonts` values and matching `FontLink\SystemLink` entries to `msyh*_custom.ttc`, and restart `FontCache`.
3. Query DirectWrite (`IDWriteFactory::GetSystemFontCollection` and `IDWriteFontFallback::MapCharacters`) and GDI in a fresh process to verify whether `dwrite.dll` resolves `Microsoft YaHei` and `Microsoft YaHei UI` strictly from `msyh*_custom.ttc` or ever loads the unregistered stock `msyh*.ttc` sitting in `C:\Windows\Fonts\`.

## Verification Assets

- Workflow: [verify-dwrite-redirection.yml](../../../../.github/workflows/verify-dwrite-redirection.yml)
- Read-only DirectWrite + GDI probe: [probe_dwrite_gdi.ps1](../verification/probe_dwrite_gdi.ps1)
- Distinguishable TTC generator: [make_test_custom_ttc.py](../verification/make_test_custom_ttc.py)
