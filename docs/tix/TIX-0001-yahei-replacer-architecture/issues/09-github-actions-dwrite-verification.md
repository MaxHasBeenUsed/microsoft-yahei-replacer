---
id: TIX-0001-09
title: Verify Registry Redirection DirectWrite isolation on GitHub Actions windows-11-arm
labels: [wayfinder:task]
status: closed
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

## Resolution

Empirically verified on GitHub Actions `windows-11-arm` (`DisplayVersion=25H2`, `Build=26200.10251`, `ARM64`, OS reported as `Windows 10 Enterprise` in registry `ProductName`).

- **Initial run ([`50505808858`](https://github.com/MaxHasBeenUsed/microsoft-yahei-replacer/actions/runs/50505808858), commit `7e693c4`):**
  - Baseline probe confirmed 3 WinSxS-hardlinked stock files (`msyh.ttc` / `msyhbd.ttc` / `msyhl.ttc`, `Version 6.31` / `6.31` / `6.25`), 3 English `HKLM\...\Fonts` values, and 78 `FontLink\SystemLink` entries referencing `MSYH*.TTC`.
  - After stopping `FontCache`, deleting 14 cache entries (`FNTCACHE.DAT` + `FontCache\*`), placing `msyh*_custom.ttc` (`Version 99.125-CI-PROBE`, `head.fontRevision = 99.125`) side-by-side, redirecting 3 English + 3 simulated Chinese-locale `HKLM\...\Fonts` values and all 78 `FontLink\SystemLink` entries, and restarting `FontCache`:
    - **DirectWrite `GetSystemFontCollection`:** 12/12 faces (`Microsoft YaHei` 6/6, `Microsoft YaHei UI` 6/6) resolved strictly to `C:\WINDOWS\FONTS\MSYH*_CUSTOM.TTC` (`Version 99.125-CI-PROBE`); unregistered stock `msyh*.ttc` files on disk were **not** loaded.
    - **DirectWrite `IDWriteFontFallback::MapCharacters("中文测试")`:** `zh-CN` mapped both `Segoe UI` and `Segoe UI Variable` to `Microsoft YaHei UI` in `C:\WINDOWS\FONTS\MSYH_CUSTOM.TTC` (`Version 99.125-CI-PROBE`); `en-US` mapped to `Yu Gothic UI` (`C:\WINDOWS\FONTS\YUGOTHM.TTC`, `Version 1.95`).
    - **GDI `GetFontData('head')` (no reboot, no session refresh):** returned stock `6.310` for all 6 queries because `win32kfull.sys` retains session font tables until reboot or explicit `RemoveFontResourceW`/`AddFontResourceW`.
    - **`sfc /verifyfile=C:\Windows\Fonts\msyh.ttc`:** `Windows Resource Protection did not find any integrity violations.`
- **Fixed passing run ([`50506144317`](https://github.com/MaxHasBeenUsed/microsoft-yahei-replacer/actions/runs/50506144317), commit `bfee02f`, 42s):**
  - Added `RemoveFontResourceW` (stock `msyh*.ttc` returned `True`, `err=0`), `AddFontResourceW` (`msyh*_custom.ttc` returned `4`, `err=0`), and `SendMessageTimeoutW(WM_FONTCHANGE)` (`1`) to the workflow's non-reboot redirection step.
  - DirectWrite `GetSystemFontCollection` (12/12 faces), DirectWrite `IDWriteFontFallback` (`zh-CN` -> `MSYH_CUSTOM.TTC`), and GDI `GetFontData('head')` (6/6 queries -> `99.125`) all passed with zero stock leakage, and `sfc /verifyfile=C:\Windows\Fonts\msyh.ttc` reported no integrity violations.
  - Artifact uploaded: `dwrite-redirection-probes` (`baseline-probe.json`, `post-redirect-probe.json`, artifact ID `17316398953`).

**Architecture takeaway:** `dwrite.dll` on Windows 11 25H2 build `26200.10251` strictly honors `HKLM\...\Fonts` registration and ignores unregistered stock `msyh*.ttc` left in `C:\Windows\Fonts\`. **Registry Redirection** (ADR-0006) requires zero stock binary edits and passes `sfc /verifyfile`.
