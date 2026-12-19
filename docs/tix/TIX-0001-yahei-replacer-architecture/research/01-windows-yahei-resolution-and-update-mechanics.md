# Windows 11 YaHei Font Resolution, Replacement Risks, and Update Mechanics

- **Ticket:** `TIX-0001-01` (`../issues/01-windows-yahei-resolution-and-update-mechanics.md`)
- **Target platform:** Windows 11 24H2 / 25H2 (verified locally on `DisplayVersion = 25H2`, `CurrentBuild = 26200`, `UBR = 10075`, `BuildLabEx = 26100.1.amd64fre.ge_release.240331-1435`)
- **Scope:** Primary Microsoft Learn / Windows SDK documentation, Chromium architecture docs, WPF composite font configuration, and read-only local inspection of this build 26200 host.

> **Verification boundary:** All local findings below were collected via read-only PowerShell queries inside the sandbox (`Get-ItemProperty`, `Get-ChildItem`, `fsutil hardlink list`, `Get-Acl`, `Get-Service`, `Select-String`, and a read-only OpenType TTC `name`-table parser). No files, registry keys, boot partitions, or font caches were modified, `sfc /scannow` was not run, and the EFI System Partition (`EFI\Microsoft\Boot\Fonts`) and `C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache` were not readable from the sandbox. Every claim distinguishes between **locally verified** facts and **externally documented** behavior.

---

## Executive Summary

1. **Microsoft YaHei and Microsoft YaHei UI ship as three WinSxS-hardlinked `.ttc` containers** (`msyh.ttc`, `msyhbd.ttc`, `msyhl.ttc`), each holding two faces (`Microsoft YaHei` and `Microsoft YaHei UI` for Regular, Bold, and Light). The boot fonts are **not `.ttc` files** — on build 26200 they are `C:\Windows\Boot\Fonts\msyh_boot.ttf` and `msyhn_boot.ttf`, separate `TrustedInstaller`-owned hardlinks into a different WinSxS package (`amd64_microsoft-windows-b..core-fonts-chs-boot_..._10.0.26100.8655`).
2. **Every modern rendering stack resolves YaHei differently:** GDI consults `FontSubstitutes` and `FontLink\SystemLink` (where **78 entries** reference `MSYH*.TTC` by filename); DirectWrite uses the system font collection built from registered fonts + the `FontCache` service and internal fallback tables (`IDWriteFontFallback`), largely ignoring `FontSubstitutes` and `FontLink\SystemLink`; WPF maps Unicode ranges by family name in `GlobalUserInterface.CompositeFont`; Chromium/Electron route DirectWrite enumeration and fallback through the browser-side `dwrite_font_proxy`.
3. **Why `msyh_0.ttc` exists (and a live local warning):** Windows appends `_0` / `_1` / `_2` when a font file collides with an existing filename in `C:\Windows\Fonts` during installation or repair rather than overwriting a protected file. **This very host is a live case study of the in-place hardlink corruption hazard:** `msyh.ttc`, `msyhbd.ttc`, and `msyhl.ttc` are NTFS hardlinks to WinSxS `10.0.26100.2454` yet currently contain a `FontCreator 15.0.0.2927` (`Version 4.003; January 20, 2025`) build of `Microsoft YaHei UI`, meaning an earlier replacement mutated the WinSxS store payload itself. Meanwhile `msyh_0.ttc`, `msyhbd_0.ttc`, and `msyhl_0.ttc` are non-hardlinked `BUILTIN\Administrators`-owned stock copies (`Version 6.25` / `6.23`, dated `2023/11/22`) still registered under the Chinese-locale keys (`微软雅黑 & Microsoft Yahei UI (TrueType)`).
4. **Non-destructive registry redirection is safer for WinSxS/SFC integrity, but is not zero-friction or automatically universal:** updating *both* English and Chinese `HKLM\...\Fonts` values plus the **78** `FontLink\SystemLink` entries referencing `MSYH*.TTC` avoids touching `TrustedInstaller` hardlinks, avoids corrupting WinSxS, and leaves `msyh_boot.ttf` / `sfc /scannow` untouched. However, Windows Updates can restore stock `HKLM\...\Fonts` or `FontLink` mappings, any leftover registration pointing to `msyh.ttc` / `msyh_0.ttc` causes **duplicate family-name collisions**, and any app or subsystem that loads `C:\Windows\Fonts\msyh*.ttc` by hardcoded path (rather than by family name or registry lookup) will still bypass redirection.

---

## 1. How Windows 11 Loads and Resolves `Microsoft YaHei` and `Microsoft YaHei UI`

### 1.1 Shipping font files and TrueType Collection layout

According to Microsoft's typography documentation for [Microsoft YaHei](https://learn.microsoft.com/en-us/typography/font-list/microsoft-yahei), the family ships in three TrueType Collection files containing six faces:

| File | Documented Families / Weights | Local Size (build 26200) | Local `LinkType` & Owner | Local `Font[0]` / `Font[1]` (`name` table) |
| --- | --- | --- | --- | --- |
| `msyh.ttc` | Microsoft YaHei & Microsoft YaHei UI (Regular) | 27,546,548 B | `HardLink`, `NT SERVICE\TrustedInstaller` | `Font[0]`: YaHei UI `4.003` (`FontCreator 15.0.0.2927`); `Font[1]`: YaHei `6.31` |
| `msyhbd.ttc` | Microsoft YaHei Bold & Microsoft YaHei UI Bold | 24,609,012 B | `HardLink`, `NT SERVICE\TrustedInstaller` | `Font[0]`: YaHei UI Bold `4.003` (`FontCreator 15.0.0.2927`); `Font[1]`: YaHei Bold `6.31` |
| `msyhl.ttc` | Microsoft YaHei Light & Microsoft YaHei UI Light | 20,193,632 B | `HardLink`, `NT SERVICE\TrustedInstaller` | `Font[0]`: YaHei UI Light `4.003` (`FontCreator 15.0.0.2927`); `Font[1]`: YaHei Light `6.25` |
| `msyh_0.ttc` | *(side-by-side non-hardlinked copy)* | 24,762,284 B | *(none)*, `BUILTIN\Administrators` | `Font[0]`: YaHei `6.25`; `Font[1]`: YaHei UI `6.25` |
| `msyhbd_0.ttc` | *(side-by-side non-hardlinked copy)* | 25,565,176 B | *(none)*, `BUILTIN\Administrators` | `Font[0]`: YaHei Bold `6.25`; `Font[1]`: YaHei UI Bold `6.25` |
| `msyhl_0.ttc` | *(side-by-side non-hardlinked copy)* | 26,654,752 B | *(none)*, `BUILTIN\Administrators` | `Font[0]`: YaHei Light `6.23`; `Font[1]`: YaHei UI Light `6.23` |

*(Local verification note: the stock face order in `msyh*_0.ttc` puts `Microsoft YaHei` at `Font[0]` and `Microsoft YaHei UI` at `Font[1]`, and `name` ID 4 for locale `0x0804` in `msyh_0.ttc` / `msyhbd_0.ttc` literally reads `Microsoft Yahei UI` with a lowercase `h`. The `FontCreator`-rebuilt `msyh*.ttc` files on this host reversed the TTC slot order so `Microsoft YaHei UI` sits at `Font[0]`.)*

### 1.2 Resolution across rendering surfaces

| Surface / Stack | Primary Lookup Mechanism | How It Uses Registry Keys | CJK Fallback Mechanism | Hardcoded `msyh*.ttc` Filename Risk |
| --- | --- | --- | --- | --- |
| **GDI / Win32** (classic dialogs, menus, legacy controls) | Logical font (`LOGFONT`) matched against loaded font table (`HKLM\...\Fonts` + `HKCU\...\Fonts` + `AddFontResource`) | Uses **`FontSubstitutes`** for family redirection and **`FontLink\SystemLink`** for missing glyphs ([Microsoft Globalization docs](https://learn.microsoft.com/en-us/globalization/fonts-layout/fonts)) | Walks `FontLink\SystemLink` multi-string list (`file,family[,scaleX,scaleY]`). On this host, **78** entries reference `MSYH*.TTC` by filename. | **High for `SystemLink`** (78 entries explicitly name `MSYH.TTC`, `MSYHBD.TTC`, or `MSYHL.TTC` before the comma). |
| **DirectWrite** (`dwrite.dll`) | [`IDWriteFactory::GetSystemFontCollection`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite/nf-dwrite-idwritefactory-getsystemfontcollection) backed by the `FontCache` service ([DirectWrite portal](https://learn.microsoft.com/en-us/windows/win32/directwrite/directwrite-portal)) | Reads registered font file paths (system `HKLM` and per-user `HKCU` since Win10 1809); **does not use `FontSubstitutes`**, and uses its own fallback API rather than GDI `FontLink` | [`IDWriteFontFallback::MapCharacters`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite_2/nf-dwrite_2-idwritefontfallback-mapcharacters) via `IDWriteFactory2::GetSystemFontFallback` ([`IDWriteFontFallback`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite_2/nn-dwrite_2-idwritefontfallback)) | Low-to-moderate: resolves via the system font collection/family names, **but** duplicate family names across two registered `.ttc` files cause ambiguous selection; internal fallback tables in `dwrite.dll` are not user-editable via `FontSubstitutes`. |
| **UWP / WinUI 3 / XAML** | DirectWrite + system font collection; default Latin UI font is `Segoe UI Variable` with CJK fallback to `Microsoft YaHei UI` | Same as DirectWrite (ignores `FontSubstitutes` and GDI `FontLink\SystemLink`) | DirectWrite system fallback (`IDWriteFontFallback`), matching by OpenType weight/style (`fsSelection` / `usWeightClass` — e.g., WinUI 3 titles request SemiBold `600`, which falls through to Bold `700` if no `600` face exists) | Low for filename (uses family names), **high for metadata fidelity** (requires matching `Microsoft YaHei` + `Microsoft YaHei UI` names, weights, and `fsSelection` flags; see [chunxiaoyi/yahei-sarasa-go](https://github.com/chunxiaoyi/yahei-sarasa-go)). |
| **WPF** (.NET Framework / .NET) | DirectWrite / WPF text stack + composite fonts | Resolves physical targets from the system font collection by **family name** | `GlobalUserInterface.CompositeFont` maps Unicode blocks to target **family names**, starting with `Microsoft YaHei UI, Microsoft YaHei, ...` for Simplified Chinese (verified locally at lines 408–466 of `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF\Fonts\GlobalUserInterface.CompositeFont`) | None for filename in the composite font itself; sensitive to duplicate family registrations. |
| **Chromium / Electron** (Chrome, Edge, VS Code, Slack, etc.) | Sandboxed renderer cannot talk directly to the Windows Font Cache Service over ALPC; uses **DirectWrite Font Proxy** (`dwrite_font_proxy`) so the browser process enumerates fonts and sends file handles/IPC to the renderer ([Chromium Design Doc](https://www.chromium.org/developers/design-documents/directwrite-font-proxy/)) | Inherits whatever DirectWrite exposes from `GetSystemFontCollection` in the browser process | `ui/gfx/font_fallback_win.cc` queries `IDWriteFactory2::GetSystemFontFallback` via IPC/proxy ([Chromium Font Fallback source](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQF2Fqt--IkDbYaBS8tZLmsNWBzM7mm7qQBFrStJE_m1VfEKrxDx_MsMhuDi-FAlDV-kEytxhYvIeA7rO5yktlJvCdGwLG1AXDnUmKZGzWMW4ooRFnIisAqwNNV_VQHUevt7YxIoZjsqv82I2Vih3MTwN2bjatI3iitg6CVz2wjMc8n-gN2G2CecqdJGCTXY1LF8T0AMCcOYsfsQnltYTp_CMkx0eTjXsHalaWY=)) | None in the proxy itself; CSS/app stylesheets may name `"Microsoft YaHei"` or `"Microsoft YaHei UI"`, which resolves through DirectWrite family names. |
| **Boot Manager / WinRE** | UEFI Boot Manager (`bootmgfw.efi`) loads lightweight subset fonts from `EFI\Microsoft\Boot\Fonts` on the ESP before OS font drivers exist | **None** — no registry or `FontCache` is loaded | Stripped-down boot fonts (`msyh_boot.ttf`, `msyhn_boot.ttf`, `chs_boot.ttf`) | **Total separation:** desktop `msyh*.ttc` changes (whether replaced or registry-redirected) never affect `bootmgfw.efi` or pre-boot recovery screens. |

### 1.3 Locally verified `FontLink\SystemLink` quirks on Windows 11 25H2

Querying `HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink` on this build 26200 machine shows **78** entries referencing `MSYH.TTC`, `MSYHBD.TTC`, or `MSYHL.TTC`, including:

- `Segoe UI` (5 weights), `Microsoft Sans Serif`, `Tahoma`, `Lucida Sans Unicode`
- `SimSun`, `SimSun-ExtB`, `NSimSun`, `SimSun-ExtG`
- `Microsoft JhengHei*`, `MingLiU*`, `Yu Gothic UI*`, `Meiryo*`, `MS Gothic*`, `MS Mincho*`, `Batang*`, `Dotum*`, `Gulim*`, `Gungsuh*`, `Malgun Gothic*`
- `Ebrima*`, `Gadugi*`, `Khmer UI*`, `Lao UI*`, `Leelawadee*`, `Nirmala UI*`
- All 15 **`Segoe UI Variable*`** entries — and notably, **7 of them hit the 31-character GDI `LF_FACESIZE - 1` limit**, with **5 truncated mid-word**:
  - `Segoe UI Variable Small Semilig` *(truncated)*
  - `Segoe UI Variable Small Semibol` *(truncated)*
  - `Segoe UI Variable Text Semiligh` *(truncated)*
  - `Segoe UI Variable Text Semibold` *(exactly 31 chars)*
  - `Segoe UI Variable Display Light` *(exactly 31 chars)*
  - `Segoe UI Variable Display Semil` *(truncated)*
  - `Segoe UI Variable Display Semib` *(truncated)*

Any tool that updates `FontLink\SystemLink` by hardcoded string matching rather than scanning all values for `MSYH*.TTC` will miss those truncated names or mis-target them.

---

## 2. `msyh_0.ttc`, `msyh_boot.ttf`, WinSxS Hardlinks, Registry Keys, and `FontCache`

### 2.1 Why `msyh_0.ttc` appears (and the local build 26200 evidence)

`msyh_0.ttc` is **not** a standard Windows 11 font filename — it is an automatically suffixed collision copy (`_0`, `_1`, `_2`, ...) created when a font installer, manual copy, or update/repair path places a file into `C:\Windows\Fonts` while a file with the canonical name (`msyh.ttc`) already exists and is locked or protected.

On this build 26200 host, **both** `msyh*_0.ttc` and `simsun*_0/_1/_2.ttc` + `simsunbd_0.ttc` are present:

- **Canonical hardlinks (owner `NT SERVICE\TrustedInstaller`):**
  - `C:\Windows\Fonts\msyh.ttc` ↔ `C:\Windows\WinSxS\amd64_microsoft-windows-f..type-microsoftyahei_31bf3856ad364e35_10.0.26100.2454_none_d699c9a8e01bea9a\msyh.ttc`
  - `C:\Windows\Fonts\msyhbd.ttc` ↔ `C:\Windows\WinSxS\amd64_microsoft-windows-f..-microsoftyaheibold_31bf3856ad364e35_10.0.26100.2454_none_aa8c1ae063f58493\msyhbd.ttc`
  - `C:\Windows\Fonts\msyhl.ttc` ↔ `C:\Windows\WinSxS\amd64_microsoft-windows-f..microsoftyaheilight_31bf3856ad364e35_10.0.26100.2454_none_f1e8ab3a2323f424\msyhl.ttc`
  - *(Superseded `10.0.26100.1` component directories for all three packages also remain in `C:\Windows\WinSxS`.)*
- **Non-hardlinked `_0` copies (owner `BUILTIN\Administrators`, dated `2023/11/22`):**
  - `msyh_0.ttc`, `msyhbd_0.ttc`, `msyhl_0.ttc` exist **only** in `C:\Windows\Fonts\` (verified via `fsutil hardlink list`).
- **Dual-language registry entries in `HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` (verified locally):**
  ```text
  Microsoft YaHei & Microsoft YaHei UI (TrueType)       = msyh.ttc
  Microsoft YaHei Bold & Microsoft YaHei UI Bold (TrueType)  = msyhbd.ttc
  Microsoft YaHei Light & Microsoft YaHei UI Light (TrueType) = msyhl.ttc
  微软雅黑 & Microsoft Yahei UI (TrueType)              = msyh_0.ttc
  微软雅黑 Bold & Microsoft Yahei UI Bold (TrueType)    = msyhbd_0.ttc
  微软雅黑 Light & Microsoft YaHei UI Light (TrueType)  = msyhl_0.ttc
  ```
  *(Note: `宋体 Bold & 新宋体 Bold (TrueType) = simsunbd_0.ttc` shows the same `_0` suffixing pattern in `HKLM\...\Fonts`.)*

**Key implication:** On a Chinese-locale Windows 11 system (or one upgraded across locales/builds), `HKLM\...\Fonts` can hold **six** YaHei-related values (both English and Chinese display keys), and updates or prior font installs can bind half of them to `msyh_0.ttc` while the other half point to `msyh.ttc`. Leaving *any* of those six values pointing to a stock file while redirecting the others registers **two distinct TTC files containing the same OpenType family names** (`Microsoft YaHei` and `Microsoft YaHei UI`).

### 2.2 `msyh_boot.ttf` / `msyhn_boot.ttf` (Boot Manager & WinRE fonts)

The ticket asks about `msyh_boot.ttc`; locally verified on Windows 11 25H2 build 26200, the actual files in `C:\Windows\Boot\Fonts\` are **`.ttf`**, not `.ttc`:

- `C:\Windows\Boot\Fonts\msyh_boot.ttf` (190,044 bytes, `2026/8/3`)
- `C:\Windows\Boot\Fonts\msyhn_boot.ttf` (187,988 bytes, `2026/8/3`)

Both are `NT SERVICE\TrustedInstaller`-owned NTFS hardlinks pointing to:
`C:\Windows\WinSxS\amd64_microsoft-windows-b..core-fonts-chs-boot_31bf3856ad364e35_10.0.26100.8655_none_70949a3bbf8811d0\`

During UEFI startup and feature updates, Windows stages matching subset boot fonts into `EFI\Microsoft\Boot\Fonts` on the EFI System Partition ([Microsoft Q&A on `EFI\Microsoft\Boot\Fonts`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGBm2gQMgK4TMzfJPiF2rW_XPM_TApBuHRh26orbImUz37qGkx83u4ZxmBl45ijVnnxyh_MZ2nQRq9K1kaQSKEDIMf6anD8UzzSbZsg0uH9uOqEDz1c7qgTHhS-R1BxkJHwYewfJfUIwxB-bQlCFqfXKTyIdTsO5uuLEFtqWbZZMiyuBqKVqPvhiU7Z7MzgO7Uhd9S7bZ4ffvo_lck-xY1dVb5U)). These files are intentionally tiny (<200 KB) subsets used solely by `bootmgfw.efi` and recovery menus; modifying them carries real boot/recovery legibility risk (especially on a small 100 MB ESP) and is unrelated to desktop typography.

### 2.3 WinSxS hardlinks, CBS, WRP/SFC, and `PendingFileRenameOperations`

- **WinSxS hardlinks:** Windows stores canonical system files in `C:\Windows\WinSxS` and projects them into `C:\Windows\Fonts`, `C:\Windows\System32`, and `C:\Windows\Boot\Fonts` via **NTFS hardlinks** — two directory entries pointing to the same MFT record and data clusters ([Microsoft Docs on WinSxS](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFQRZpzz9yNnef1bJvbLUswZhJEW8CQLAJDxgb-M176wzxFWu3h_1kI9icLwNP6REEEtrVEbhLa28v-HrJE3xJ0hHQbDspb58yEQWeW2tFRi2vb1BICuAr3eqCaCmLqtRsS4bY5TB7m5k-6Ufge7DI-tz7WK0hwJKhvQbX3HcGo2wUnoQ4Pv9a2emnJDkCBtQHSERYr8D2)).
- **Why in-place writes corrupt the component store:** Writing directly into `C:\Windows\Fonts\msyh.ttc` without unlinking first modifies the shared MFT clusters, **simultaneously mutating the WinSxS backup payload**. That is exactly what happened historically on this host (`msyh.ttc` inside WinSxS `10.0.26100.2454` now contains the `FontCreator`-modified file). In that state, Windows Resource Protection (`sfc /scannow`) sees a hash mismatch against the CBS manifest; if the WinSxS copy itself is damaged, `sfc` cannot self-repair until `DISM /Online /Cleanup-Image /RestoreHealth` downloads clean payloads from Windows Update ([Microsoft Docs on CBS/SFC/DISM](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFU0DyIE-JrtfL8wqZSU1rsZACda3ybuCcLKSkVL4uDconZG3K8u0NHxHMZO78VAxbhoTKWiw5dxH6paeprkelrSzMMbQrsZh3r0XLHvLq10mPMWSKA_1Cx2cqxIy_SvaIP1aBMkZ2TBUuIIbVjbCWOI14g7c4u9g6R3PjMQkNlLUzljbfcgxMKs0fg5wjFvxINmXTTcvn2CfN27wngT4HocGEH22NGpHIEETYGDNLj)).
- **Unlink-and-replace vs. overwrite:** Using `MoveFileExW(..., MOVEFILE_DELAY_UNTIL_REBOOT)` queues paired entries in `HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\PendingFileRenameOperations`, which **`smss.exe`** executes early during the next boot before fonts are locked ([`MoveFileExW` docs](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw)). Replacing via rename breaks the hardlink (leaving the WinSxS copy untouched), **but** `msyh.ttc` then still diverges from the CBS manifest, so `sfc /scannow` flags and reverts it, and the next cumulative update touching the `microsoftyahei` package re-projects a new hardlink from WinSxS.

### 2.4 Windows Font Cache (`FontCache` + `FNTCACHE.DAT`)

Windows maintains two overlapping font cache layers:
1. **Legacy GDI cache:** `C:\Windows\System32\FNTCACHE.DAT` (verified locally: running/present, 6,320,056 bytes, last updated `2026/12/16 22:17:19`).
2. **Windows Font Cache Service (`FontCache`):** verified locally `Status = Running`, `StartType = Automatic`. It caches parsed font metadata and metrics for DirectWrite and GDI under `C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache\` (directory ACL-denied inside the sandbox, documented path on [Microsoft Q&A](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQER6EG3B8g_1JzZZqZwCNG6OphGNSI3wzi-m84MdU2mvk0v4KugHJMnz58bfpJC27sHg4UY8XCHFlgLmiMNqKOJD3tquNMoF1JXDwvc6NVpwTxpUSUtDmCgbcyLuNE4bujSYK1UFKV4YxhZ2d6CnrV4LT1qdKlNhobA_HOk8DRwUA4hLtNgy7nws2qanekNPY0Evilz9JiHUp02s0c5QoA=)).

When font files or `HKLM\...\Fonts` mappings change without stopping `FontCache`, deleting `FNTCACHE.DAT`, clearing `FontCache\*`, and rebooting (or calling `AddFontResourceW` + broadcasting `WM_FONTCHANGE` via `SendMessage(HWND_BROADCAST, WM_FONTCHANGE, 0, 0)` per [`AddFontResourceW` docs](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFgQtXpYXLweV857BIFJz8XJpctpaxqzA8SnJWtgghvdVY_IKUXf_nmXIghLyqJTHHHrQMX3iM9XVjkRJU-gd2BCvykOaN59pcOs3aXdcNPhrh6i5Cr7nS9ppMQgqfrOekwgj7qBHy9lB0PYmVY1oiqcXx3v76pZdLe86ym9h6iPJNEQMoeDVE437c)), DirectWrite and GDI can serve stale glyphs, wrong metrics, or corrupted line heights. Note that for **system** font replacements, a full reboot after cache clearing is the reliable way to clear locked in-memory font handles in `dwm.exe`, `explorer.exe`, and `FontCache`.

---

## 3. Comparison of Replacement Strategies

| Dimension | A. Direct File Replacement (WinRE or TrustedInstaller + `PendingFileRenameOperations`) | B. Non-Destructive Registry Redirection (side-by-side `.ttc` + `HKLM\...\Fonts` + `FontLink\SystemLink`) | C. Hybrid (Side-by-side custom `.ttc` + Registry Redirection + Update Watcher/Re-applier, optional WinRE fallback) |
| --- | --- | --- | --- |
| **Writes to `C:\Windows\Fonts\msyh*.ttc`?** | Yes (takes ownership / replaces or renames) | **No** — leaves stock `msyh*.ttc` and WinSxS hardlinks untouched | No for normal operation; only falls back if user explicitly opts in |
| **WinSxS corruption risk** | **Critical** if overwritten in place (mutates shared NTFS hardlink, proven on this host); low if unlinked first via rename | **None** | **None** (in registry mode) |
| **`sfc /scannow` & DISM behavior** | Fails integrity check; SFC reverts `msyh*.ttc` from WinSxS (or fails if WinSxS was mutated) | **Passes cleanly** — protected font payloads remain untouched | **Passes cleanly** (in registry mode) |
| **Windows Update survival** | Cumulative/feature updates touching `microsoftyahei` overwrite `msyh*.ttc` and re-link WinSxS | Stock `msyh*.ttc` updates cleanly without conflict; **however**, feature updates (and some font repair tasks) can reset `HKLM\...\Fonts` or `FontLink\SystemLink` entries | Same as B, **plus** startup/post-update drift detection automatically restores registry pointers |
| **Duplicate family-name risk** | Low if only one `msyh.ttc` exists, **high** if `msyh_0.ttc` is also registered in `HKLM\...\Fonts` (as on this host!) | **High unless ALL YaHei registry values** (both English and Chinese names, including any pointing to `msyh_0.ttc`) are redirected together | Mitigated by auditing & redirecting all YaHei registry entries + verifying no stale `msyh*.ttc` registration remains |
| **GDI `FontLink\SystemLink` coverage** | Automatic (all 78 entries already say `MSYH*.TTC`) | **Must update all 78 entries** referencing `MSYH.TTC` / `MSYHBD.TTC` / `MSYHL.TTC` (including 31-char truncated `Segoe UI Variable*` value names) | Handled automatically with backup/restore snapshot |
| **DirectWrite / WinUI 3 / UWP / WPF / Chromium** | Full coverage (assuming OpenType `name`, weights, `fsSelection` match) | Full coverage **provided** stock `msyh*.ttc` is unregistered from `HKLM\...\Fonts` and custom `.ttc` carries identical family names & weights | Same as B; clean rollback |
| **Rollback & safety** | Requires backup of original files, ownership/ACL restoration, or `DISM /RestoreHealth` | Instant: restore backed-up `HKLM\...\Fonts` + `FontLink\SystemLink` values, clear font cache, reboot | Instant & auditable (single state snapshot + hash check) |
| **Operational complexity** | High (requires WinRE/TrustedInstaller, risk of locking system out of CJK glyphs if a bad file is written) | Medium (requires Admin, careful handling of dual-locale keys, 78 `SystemLink` values, cache clear, reboot) | Medium (adds read-only drift detector / repair command) |

### Key technical notes on `PendingFileRenameOperations` vs. WinRE

- **`PendingFileRenameOperations` (`smss.exe`)** requires `Administrators` or `LocalSystem` and **cannot cross volumes** (`MOVEFILE_COPY_ALLOWED` is invalid with `MOVEFILE_DELAY_UNTIL_REBOOT` per [`MoveFileExW` docs](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw)). Furthermore, `TrustedInstaller` owns `msyh*.ttc`, so a normal Admin process cannot unlink them without taking ownership/modifying DACLs — and modifying system file ACLs breaks WRP expectations.
- **WinRE** bypasses file locks and `TrustedInstaller` runtime enforcement, which is why legacy replacement guides favor it, but it still does not protect against in-place hardlink corruption, SFC rollback, or Windows Update overwriting the files later.

---

## 4. Does Non-Destructive Registry Redirection Achieve Full Coverage?

**Short answer:** It achieves **near-complete coverage** across Win32/GDI, DirectWrite, UWP/WinUI 3, WPF, and Chromium/Electron **without** triggering `sfc /scannow` corruption or WinSxS damage — **if and only if** four specific preconditions are met:

1. **Redirect *every* YaHei registry value in `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts`**, including both English and Chinese display names and any values currently pointing at `msyh_0.ttc` / `msyhbd_0.ttc` / `msyhl_0.ttc`. Missing even one entry leaves both the stock and custom files registered under identical OpenType family names.
2. **Update *all* `FontLink\SystemLink` entries referencing `MSYH*.TTC`** (all 78 entries on build 26200, dynamically discovered rather than hardcoded, to catch the 31-character truncated `Segoe UI Variable*` keys). Keep the OpenType family name after the comma (`Microsoft YaHei UI`, `Microsoft YaHei`, etc.) identical.
3. **Clear both font caches and reboot** (stop `FontCache`, remove `FNTCACHE.DAT` and `ServiceProfiles\LocalService\AppData\Local\FontCache\*`, reboot) so neither GDI nor DirectWrite serves cached tables from the old file.
4. **Match stock OpenType metadata** inside the custom `.ttc` (family names, localized `0x0409`/`0x0804` names, `usWeightClass` including `600` SemiBold considerations for WinUI 3, and `fsSelection` flags).

### Known gaps and surfaces that can still bypass registry redirection

| Surface / Scenario | Why It Bypasses Registry Redirection | Practical Severity |
| --- | --- | --- |
| **Boot Manager (`bootmgfw.efi`) & pre-boot WinRE** | Uses `EFI\Microsoft\Boot\Fonts\msyh_boot.ttf` / `msyhn_boot.ttf` before Windows or the registry loads | Expected / negligible (only affects boot/recovery menus) |
| **Hardcoded file-path loaders** (some games, embedded FreeType/Skia/libass subtitle renderers, custom DirectWrite `CreateFontFileReference` callers, legacy installers) | Directly open `C:\Windows\Fonts\msyh.ttc` via Win32 path instead of querying `GetSystemFontCollection` or `HKLM\...\Fonts` | Low-to-moderate (app-specific; desktop shells, WinUI 3, WPF, Chrome, Edge, Electron all use family/collection APIs) |
| **DirectWrite directory scanning edge case** | Some older DirectWrite/third-party font scanners inspect `C:\Windows\Fonts` directly rather than strictly honoring `HKLM\...\Fonts` — **unverified on build 26200** whether `dwrite.dll` ignores an unregistered `msyh.ttc` still sitting in `C:\Windows\Fonts` | **Must verify empirically** in a follow-up test (see Section 5) |
| **Per-user `HKCU` shadowing** | Per-user installs under `HKCU\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` (`%LOCALAPPDATA%\Microsoft\Windows\Fonts`) can introduce a duplicate YaHei family name for a single user | Low, easy to check and warn about |
| **Windows Update / CBS repair drift** | Feature updates (or `FontLink`/`Fonts` servicing manifests) can re-add stock `msyh.ttc` / `msyh_0.ttc` values to `HKLM\...\Fonts` or reset `FontLink\SystemLink` | Moderate — solved cleanly by a lightweight drift check / re-apply command |
| **GDI `FontSubstitutes` expectations** | Redirecting `Microsoft YaHei` via `FontSubstitutes` alone does **not** affect DirectWrite, UWP/WinUI 3, WPF, or Chromium | Already avoided when redirecting `HKLM\...\Fonts` + `FontLink\SystemLink` instead of relying on `FontSubstitutes` |

---

## 5. Recommended Verification Gaps to Close Before Locking Architecture

Because this research ran read-only inside the sandbox, three concrete runtime behaviors on Windows 11 25H2 (build 26200) should be verified in a disposable VM or controlled test before finalizing the replacer's design:

1. **DirectWrite behavior with unregistered stock `msyh.ttc` still on disk:** Point all six `HKLM\...\Fonts` values and all 78 `FontLink\SystemLink` values to a side-by-side custom `.ttc` (e.g., `custom_msyh.ttc`) while leaving the stock `msyh.ttc` file untouched in `C:\Windows\Fonts`. After clearing `FontCache` + `FNTCACHE.DAT` and rebooting, verify with a small DirectWrite + GDI + WinUI 3 + Chromium probe whether `dwrite.dll` resolves strictly from the registry-registered `custom_msyh.ttc` or ever falls back to reading the unregistered `msyh.ttc` on disk.
2. **File location flexibility:** Test whether `HKLM\...\Fonts` accepts a custom file *inside* `C:\Windows\Fonts\` (unique filename like `msyh_custom.ttc` — zero WinSxS collision) versus an absolute path outside `C:\Windows\Fonts\` (e.g., `%ProgramData%\...`), and check sandboxed Chromium/UWP `AppContainer` read ACLs in both cases. (Inside `C:\Windows\Fonts\` inherits `ALL APPLICATION PACKAGES` read permissions automatically.)
3. **`sfc /scannow` & `DISM` check after registry redirection:** Confirm that registry redirection produces zero CBS warnings, and check how a cumulative Windows Update interacts with redirected `HKLM\...\Fonts` and `FontLink\SystemLink` entries (whether it leaves them intact, overwrites them, or creates a duplicate `微软雅黑 ... = msyh_0.ttc` entry).

---

## Sources

### Primary documentation
- Microsoft Learn — [Microsoft YaHei & Microsoft YaHei UI font list](https://learn.microsoft.com/en-us/typography/font-list/microsoft-yahei)
- Microsoft Learn — [Customize font selection with font fallback and font linking](https://learn.microsoft.com/en-us/globalization/fonts-layout/fonts)
- Microsoft Learn — [DirectWrite portal](https://learn.microsoft.com/en-us/windows/win32/directwrite/directwrite-portal)
- Microsoft Learn — [`IDWriteFactory::GetSystemFontCollection`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite/nf-dwrite-idwritefactory-getsystemfontcollection)
- Microsoft Learn — [`IDWriteFontCollection`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite/nn-dwrite-idwritefontcollection)
- Microsoft Learn — [`IDWriteFontFallback`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite_2/nn-dwrite_2-idwritefontfallback)
- Microsoft Learn — [`IDWriteFontFallback::MapCharacters`](https://learn.microsoft.com/en-us/windows/win32/api/dwrite_2/nf-dwrite_2-idwritefontfallback-mapcharacters)
- Microsoft Learn — [`MoveFileExW` (`MOVEFILE_DELAY_UNTIL_REBOOT`)](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw)
- Microsoft Learn — [`AddFontResourceW` & `WM_FONTCHANGE`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFgQtXpYXLweV857BIFJz8XJpctpaxqzA8SnJWtgghvdVY_IKUXf_nmXIghLyqJTHHHrQMX3iM9XVjkRJU-gd2BCvykOaN59pcOs3aXdcNPhrh6i5Cr7nS9ppMQgqfrOekwgj7qBHy9lB0PYmVY1oiqcXx3v76pZdLe86ym9h6iPJNEQMoeDVE437c)
- Microsoft Learn — [WinSxS hard links / component store](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFQRZpzz9yNnef1bJvbLUswZhJEW8CQLAJDxgb-M176wzxFWu3h_1kI9icLwNP6REEEtrVEbhLa28v-HrJE3xJ0hHQbDspb58yEQWeW2tFRi2vb1BICuAr3eqCaCmLqtRsS4bY5TB7m5k-6Ufge7DI-tz7WK0hwJKhvQbX3HcGo2wUnoQ4Pv9a2emnJDkCBtQHSERYr8D2)
- Microsoft Learn — [SFC / DISM / CBS repair workflow](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFU0DyIE-JrtfL8wqZSU1rsZACda3ybuCcLKSkVL4uDconZG3K8u0NHxHMZO78VAxbhoTKWiw5dxH6paeprkelrSzMMbQrsZh3r0XLHvLq10mPMWSKA_1Cx2cqxIy_SvaIP1aBMkZ2TBUuIIbVjbCWOI14g7c4u9g6R3PjMQkNlLUzljbfcgxMKs0fg5wjFvxINmXTTcvn2CfN27wngT4HocGEH22NGpHIEETYGDNLj)
- Microsoft Q&A — [Windows Font Cache Service & `FNTCACHE.DAT` rebuild](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQER6EG3B8g_1JzZZqZwCNG6OphGNSI3wzi-m84MdU2mvk0v4KugHJMnz58bfpJC27sHg4UY8XCHFlgLmiMNqKOJD3tquNMoF1JXDwvc6NVpwTxpUSUtDmCgbcyLuNE4bujSYK1UFKV4YxhZ2d6CnrV4LT1qdKlNhobA_HOk8DRwUA4hLtNgy7nws2qanekNPY0Evilz9JiHUp02s0c5QoA=)
- Microsoft Q&A — [`EFI\Microsoft\Boot\Fonts` and UEFI boot fonts](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGBm2gQMgK4TMzfJPiF2rW_XPM_TApBuHRh26orbImUz37qGkx83u4ZxmBl45ijVnnxyh_MZ2nQRq9K1kaQSKEDIMf6anD8UzzSbZsg0uH9uOqEDz1c7qgTHhS-R1BxkJHwYewfJfUIwxB-bQlCFqfXKTyIdTsO5uuLEFtqWbZZMiyuBqKVqPvhiU7Z7MzgO7Uhd9S7bZ4ffvo_lck-xY1dVb5U)
- Chromium Projects — [DirectWrite Font Proxy](https://www.chromium.org/developers/design-documents/directwrite-font-proxy/)
- Chromium Source — [`ui/gfx/font_fallback_win.cc`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQF2Fqt--IkDbYaBS8tZLmsNWBzM7mm7qQBFrStJE_m1VfEKrxDx_MsMhuDi-FAlDV-kEytxhYvIeA7rO5yktlJvCdGwLG1AXDnUmKZGzWMW4ooRFnIisAqwNNV_VQHUevt7YxIoZjsqv82I2Vih3MTwN2bjatI3iitg6CVz2wjMc8n-gN2G2CecqdJGCTXY1LF8T0AMCcOYsfsQnltYTp_CMkx0eTjXsHalaWY=)
- Community reference (WinUI 3 SemiBold 600 & `fsSelection` metadata): [chunxiaoyi/yahei-sarasa-go](https://github.com/chunxiaoyi/yahei-sarasa-go)

### Locally verified host evidence (Windows 11 25H2 build 26200.10075)
- `Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'` → `DisplayVersion = 25H2`, `CurrentBuild = 26200`, `UBR = 10075`, `BuildLabEx = 26100.1.amd64fre.ge_release.240331-1435`
- `Get-ChildItem 'C:\Windows\Fonts\msyh*'` + `fsutil hardlink list` + `Get-Acl` + TTC `name`-table dump → confirmed `msyh*.ttc` WinSxS hardlinks (`10.0.26100.2454`, overwritten in place with `FontCreator 15.0.0.2927` `4.003`) vs. standalone `msyh*_0.ttc` (`6.25` / `6.23`, `BUILTIN\Administrators`)
- `Get-ChildItem 'C:\Windows\Boot\Fonts\msyh*'` + `fsutil hardlink list` + `Get-Acl` → confirmed `msyh_boot.ttf` & `msyhn_boot.ttf` (`.ttf`, not `.ttc`), `TrustedInstaller` hardlinks to `WinSxS\amd64_microsoft-windows-b..core-fonts-chs-boot_..._10.0.26100.8655`
- `Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'` → confirmed 6 YaHei values (3 English → `msyh*.ttc`, 3 Chinese → `msyh*_0.ttc`) and `宋体 Bold & 新宋体 Bold (TrueType) = simsunbd_0.ttc`
- `Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink'` → confirmed 78 entries referencing `MSYH*.TTC` and 31-character truncated `Segoe UI Variable*` value names
- `Get-Service FontCache` + `Get-Item 'C:\Windows\System32\FNTCACHE.DAT'` → confirmed `FontCache` running (`Automatic`) and `FNTCACHE.DAT` present (6,320,056 bytes)
- `Select-String` on `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF\Fonts\GlobalUserInterface.CompositeFont` → confirmed family-name mapping (`Microsoft YaHei UI, Microsoft YaHei, ...`) at lines 408–466
