# Stock YaHei TTC Anatomy and Multi-Font Merge/Conversion Feasibility

**Ticket:** `TIX-0001-02`
**Date:** 2026-12-19
**Status:** Complete

## Executive Summary

Windows 11 ships Microsoft YaHei in three 2-subfont TrueType Collection (`.ttc`) files—`msyh.ttc`, `msyhbd.ttc`, and `msyhl.ttc`—each containing `Microsoft YaHei` (index `0`) and `Microsoft YaHei UI` (index `1`). Direct local inspection of stock v6.25/v6.23 collections shows that **16 of 20 OpenType tables are byte-for-byte shared** between the two subfonts; the **only functional differences** between the standard and `UI` faces are the `name` table and tightened vertical clipping/line-box metrics in `hhea` and `OS/2`. Critically, stock YaHei leaves `OS/2.fsSelection` bit 7 (`USE_TYPO_METRICS`) **unset**, so Windows GDI and legacy layout paths derive line height and clipping directly from `usWinAscent`/`usWinDescent`.

For building replacement `.ttc` files from arbitrary inputs, Python `fontTools` (`4.65.0` locally) is solid for **TTC packaging (`TTCollection`)**, **static variable-font instancing (`varLib.instancer`)**, **subsetting (`subset`)**, and **explicit table synthesis (`OS/2`, `hhea`, `name`, `head`, `gasp`, `meta`)**, but hits **hard limits** in automated multi-font merging (`fontTools.merge`), cross-UPM normalization (`scaleUpem`), CID-keyed CFF merging (`NotImplementedError`), cubic-to-quadratic conversion (`cu2qu` strips PostScript hints), and hinting (`ttfautohint` cannot process CFF or variable fonts and cannot replicate stock hand-tuned ClearType hinting). Any reliable pipeline must therefore normalize inputs to static **TrueType (`glyf`)** outlines at a common UPM, explicitly drop stale hinting/bitmap tables during conversion or scaling, synthesize `OS/2`, `hhea`, `name`, and `head.flags` explicitly rather than trusting `merge` defaults, and emit a 2-subfont TTC preserving both family names, stock subfont order, and table sharing.

---

## Verification Scope: Local Inspection vs. Primary Docs

Direct read-only checks were performed inside the local Windows environment (Python `3.10.11`, `fontTools 4.65.0`) against `C:\Windows\Fonts\msyh*.ttc` and the Windows registry (`HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` and `FontLink\SystemLink`). An important local finding affects interpretation:

| File in `C:\Windows\Fonts\` | Size (bytes) | Actual Contents Identified on Disk |
|---|---|---|
| `msyh_0.ttc` | 24,762,284 | **Intact stock Microsoft YaHei v6.25** (subfont 0 = `Microsoft YaHei`, subfont 1 = `Microsoft YaHei UI`; `© 2017 Microsoft / Founder`; `head.modified` = `2023-03-20`; 16/20 tables shared). |
| `msyhbd_0.ttc` | 25,565,176 | **Intact stock Microsoft YaHei Bold v6.25** (`head.modified` = `2023-03-20`; 16/20 tables shared). |
| `msyhl_0.ttc` | 26,654,752 | **Intact stock Microsoft YaHei Light v6.23** (`head.modified` = `2023-03-21`; 16/20 tables shared). |
| `msyh.ttc` | 27,546,548 | **Hybrid user-replaced TTC**: subfont 0 is a custom 1000-UPM Xiaomi/MiSans font renamed to `Microsoft YaHei UI` (`FontCreator 15.0.0.2927`, Jan 20, 2025); **subfont 1 is intact stock Windows 11 24H2 `Microsoft YaHei` v6.31** (`© 2024 Microsoft / Founder`; `head.modified` = `2024-02-20`). |
| `msyhbd.ttc` | 24,609,012 | **Hybrid user-replaced TTC**: subfont 0 is custom MiSans Bold (`Microsoft YaHei UI Bold`); **subfont 1 is intact stock Windows 11 24H2 `Microsoft YaHei Bold` v6.31** (`head.modified` = `2024-02-20`). |
| `msyhl.ttc` | 20,193,632 | **Hybrid user-replaced TTC**: subfont 0 is custom MiSans Light (`Microsoft YaHei UI Light`); **subfont 1 is intact stock Windows 11 24H2 `Microsoft YaHei Light` v6.25** (`head.modified` = `2024-02-20`). |

Because the Windows 11 24H2 `Microsoft YaHei UI` subfonts had been replaced on this host, v6.31 `UI` metrics and table sharing were **not** directly read; they are inferred from intact stock v6.25/v6.23 anatomy plus Microsoft documentation and explicitly noted as such below.

---

## 1. Internal Structure of Stock Windows 11 YaHei TTCs

### 1.1 TTC Header, Subfont Count, Order, and Table Sharing

All three stock collections (`msyh_0.ttc`, `msyhbd_0.ttc`, `msyhl_0.ttc`) use:
- **TTC Header:** `tag = b'ttcf'`, **version `1.0`** (no `DSIG` table in header), `numFonts = 2`, table directory offsets `['0x14', '0x160']`.
- **SFNT Version:** `0x00010000` (TrueType `glyf`/`loca` outlines, not `OTTO`/CFF).
- **Subfont order:**
  - `index 0`: `Microsoft YaHei` (`Microsoft YaHei Bold`, `Microsoft YaHei Light`)
  - `index 1`: `Microsoft YaHei UI` (`Microsoft YaHei UI Bold`, `Microsoft YaHei UI Light`)
  *(Matches documented TTC indexing in Microsoft/FreeType ecosystem references; note that the hybrid `msyh.ttc` on disk reversed this order.)*
- **Table sharing in stock v6.25/v6.23 (`msyh*_0.ttc`):**
  - **16 byte-for-byte shared tables** (identical offset and length): `BASE`, `GDEF`, `GSUB`, `VDMX`, `cmap`, `cvt `, `fpgm`, `gasp`, `glyf`, `hmtx`, `loca`, `maxp`, `post`, `prep`, `vhea`, `vmtx`.
  - **4 unshared tables**: `head`, `hhea`, `OS/2`, `name`.
  - Even within `head`, programmatic diffing confirms **zero field differences** other than `modified` and `checkSumAdjustment`. Within `OS/2`, `panose` is also byte-equal between subfont 0 and subfont 1.

Per the [OpenType Font File / TTC Header specification](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGBQCZR4v9aM2tEBPxSz5_iubmlYfWxlY68934YND3ICR3NBfGSP6QFw1Nkn7aV3aGzHc8kLIauzsLEeU953hC4aI4VpvViM24Cve-lMluczk882TtW24cFaT9ygkx5JprMdatI-4v9hAooHaJ0q4Kzl9geDw=) (version 1.0 vs. 2.0), a version 2.0 header is required only when carrying a collection-level `DSIG` table placed at the end of the file; any individual-font signature is invalidated by packaging into a TTC ([OpenType DSIG spec](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQG8U7eS26JGNjJ8DUZwTcD_2GW0v0XU6SVLNiIHmuKg0vxup6Znx4luDlQzoaCRf4TWnP99QvIBWbDHygeHOXRjgEbZq1vtRfc49IVhWhzYpHQI3-8m5OoVqPTFGS3McnOZ6YqRx0FnFODH2Axlc1wYN7LJ_RE=)).

### 1.2 Table Evolution: Stock v6.25/v6.23 vs. Windows 11 24H2 v6.31/v6.25

Direct inspection of `msyh.ttc`, `msyhbd.ttc`, and `msyhl.ttc` subfont 1 reveals significant structural updates in Windows 11 24H2 (supporting **GB18030-2022**):

| Feature / Table | Stock v6.25 / v6.23 (`msyh*_0.ttc`) | Stock Win11 24H2 v6.31 / v6.25 (`msyh*.ttc` subfont 1) |
|---|---|---|
| Table count | 20 tables | **25 tables** |
| Tables removed | — | `BASE` |
| Tables added | — | `GPOS`, `LTSH`, `MERG`, `hdmx`, `kern`, `meta` (`dlng`/`slng`: `'Hans'`) |
| `unitsPerEm` | 2048 | 2048 |
| `numGlyphs` (Reg / Bold / Light) | 28,793 / 28,793 / 28,793 | 30,209 / 29,956 / 29,859 |
| Composite glyphs (`glyf`) | 0 (all simple) | **507 / 298 / 686** |
| Hinted glyphs (`glyf` instructions) | 28,766 (Reg) | 29,394 (Reg) / 29,372 (Bold) / 29,162 (Light) |
| `head.flags` | `0x201b` (bits 0,1,3,4,13) Reg/Bold; `0x200f` Light | `0x201b` (bits 0,1,3,4,13) Reg/Bold; `0x1b` (bit 13 ClearType **unset**) Light |
| `gasp` | `{65535: 15}` | `{8: 14, 21: 7, 65535: 11}` (Reg); `{8: 14, 16: 7, 65535: 11}` (Bold); `{7: 10, 65535: 15}` (Light) |
| `post.formatType` | `3.0` (Reg/Bold), `2.0` (Light) | `3.0` (all three weights) |
| `GSUB` scripts / features | `['hani']` / `['vert']` | Reg/Light: `['hani','kana','latn']` / `['ccmp','vert']`; Bold: `['hani']` / `['vert']` |
| `GPOS` scripts / features | *(absent)* | Reg/Light: `['hani','kana','latn']` / `['mark']`; Bold: `['hani']` / `[]` |
| `fpgm` / `prep` / `cvt ` | 3596 B / 203 B / 400 vals | Reg: 2566 B / 754 B / 507; Bold: 2566 B / 965 B / 507; Light: 1984 B / 353 B / 150 |
| `VDMX` | version 1, 1 ratio, 1 group | version 1, 1 ratio, 1 group |
| `MERG` | *(absent)* | Present (12 bytes raw) |
| `meta` | *(absent)* | `{'dlng': 'Hans', 'slng': 'Hans'}` |

Notice that `v6.31` introduced composite glyphs (`507` in Regular, `686` in Light) and `GPOS` `mark` positioning, plus `meta` script tags (`Hans`) and `MERG` (used in Windows glyph merging/fallback metadata), while dropping `BASE`.

### 1.3 Exact Differences Between `Microsoft YaHei` and `Microsoft YaHei UI`

Across all three stock `msyh*_0.ttc` files, `cmap`, `hmtx`, `glyf`, hinting tables, `GSUB`, `GDEF`, and `BASE` are **100% identical and shared** between the standard and `UI` subfonts. There are **no UI-specific glyphs**—only different `name` records and vertical metrics:

| Weight & Face | UPM | `usWeightClass` | `fsSelection` | `sTypoAsc` / `Desc` / `LineGap` | `usWinAsc` / `usWinDesc` | `hhea` `asc` / `desc` / `gap` | Win Total / UPM |
|---|---:|---:|---:|---|---|---|---:|
| Reg `Microsoft YaHei` (v6.25 & v6.31) | 2048 | 400 | `0x40` (`REGULAR`) | `1663 / -519 / 9` | `2167 / 536` | `2167 / -536 / 0` | `1.320×` |
| Reg `Microsoft YaHei UI` (v6.25) | 2048 | 400 | `0x40` (`REGULAR`) | `1663 / -519 / 9` | **`2080 / 521`** | **`2080 / -521 / 0`** | **`1.270×`** |
| Bold `Microsoft YaHei` (v6.25 & v6.31) | 2048 | 700 | `0x20` (`BOLD`) | `1663 / -519 / 9` | `2167 / 536` | `2167 / -536 / 0` | `1.320×` |
| Bold `Microsoft YaHei UI` (v6.25) | 2048 | 700 | `0x20` (`BOLD`) | `1663 / -519 / 9` | **`2080 / 521`** | **`2080 / -521 / 0`** | **`1.270×`** |
| Light `Microsoft YaHei` (v6.23 & v6.25) | 2048 | 290 | `0x100` (`WWS`) | `1655 / -519 / 9` | `2080 / 536` | `2210 / -514 / 0` | `1.277×` |
| Light `Microsoft YaHei UI` (v6.23) | 2048 | 290 | `0x100` (`WWS`) | **`1655 / -431 / 9`** | **`2167 / 521`** | **`2080 / -521 / 0`** | **`1.313×`** |
| *Hybrid MiSans→UI in `msyh.ttc` sub0* | *1000* | *330* | *`0x140`* | *`890 / -110 / 326`* | *`1044 / 282`* | *`1044 / -282 / 0`* | *`1.326×`* |

Key observations from the table:
1. **`USE_TYPO_METRICS` (`fsSelection` bit 7, `0x0080`) is `0` in every stock YaHei face.** All Windows layout/clipping decisions therefore fall back to `usWinAscent`/`usWinDescent` (and `hhea` on Apple/some cross-platform engines).
2. In Regular and Bold, the `UI` face tightens total `usWin` / `hhea` height by **`102` units** (`2703` → `2601` out of `2048`, **−3.8%**) to better fit Windows chrome and controls.
3. In Light (v6.23), `Microsoft YaHei UI Light` has an unusual quirk: `hhea` is tightened (`2210/-514` → `2080/-521`), while `usWinAscent` is actually *larger* (`2080` → `2167`) and `sTypoDescender` is raised (`-519` → `-431`).
4. `OS/2.version` is `3` across all stock faces, with `sxHeight=1106`, `sCapHeight=1549`, `usDefaultChar=0x0`, `usBreakChar=0x20`, `ulCodePageRange=(0x4001f, 0x0)` (bits 0–4 Latin/EE/Cyrillic/Greek/Turkish + bit 18 CP936/GBK), and `fsType=0x8` (Editable Embedding).

### 1.4 `name` Table Structure and Localization

Stock YaHei carries **26 Windows platform (`3/1`) language IDs** in Regular and Bold (including `0x0409` en-US and `0x0804` zh-CN), and **2 languages** (`0x0409`, `0x0804`) in Light:

| Weight / Face | `nameID 1` (en-US) | `nameID 2` (en-US) | `nameID 6` (PS) | `nameID 16 / 17` | `nameID 1` (zh-CN `0x0804`) |
|---|---|---|---|---|---|
| Reg Standard | `Microsoft YaHei` | `Regular` | `MicrosoftYaHei` | *(omitted)* | `微软雅黑` |
| Reg UI | `Microsoft YaHei UI` | `Regular` | `MicrosoftYaHeiUI` | *(omitted)* | `Microsoft YaHei UI` |
| Bold Standard | `Microsoft YaHei` | `Bold` | `MicrosoftYaHei-Bold` | *(omitted)* | `微软雅黑` |
| Bold UI | `Microsoft YaHei UI` | `Bold` | `MicrosoftYaHeiUI-Bold` | *(omitted)* | `Microsoft YaHei UI` |
| Light Standard | `Microsoft YaHei Light` | `Regular` | `MicrosoftYaHeiLight` | `Microsoft YaHei` / `Light` | `微软雅黑 Light` |
| Light UI | `Microsoft YaHei UI Light` | `Regular` | `MicrosoftYaHeiUILight` | `Microsoft YaHei UI` / `Light` | `Microsoft YaHei UI Light` |

Notice how GDI's 4-style family limit (Regular/Italic/Bold/Bold Italic) is respected: `Light` sets `nameID 1 = "Microsoft YaHei Light"` and `nameID 2 = "Regular"`, while linking to the extended family via `nameID 16/17` (`"Microsoft YaHei"` / `"Light"`) plus `OS/2.fsSelection` bit 8 (`WWS`). Also note a genuine Microsoft quirk in v6.25 zh-CN: `nameID 4` reads `"Microsoft Yahei UI"` (lowercase `h`).

### 1.5 `cmap` and GB18030 Glyph Coverage

Per [Microsoft Typography documentation](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFHXz5zPPmsBN38a-MauODsEb7ONE2Lc3Kjwz5_2BUeXxCRnfprYBh6mtmnSBXiOhViuBDzzEs6DZvmIBWA0zHCT5TJzs_-1fhGaAlYUNa4tnVRX0L8c1y3CMXfjZ7J-IOBtfEJHwyR681W6UpqXVD6iD43MEbzQBDo8fmP) and [Microsoft GB18030-2022 documentation](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQErlXi9qZV-04YxhKkEEhvZs7w1AcjHbWoHZSc6TwwPF9loSsD9wLFivKfjlThNMP0M8mSbFo8ZmjtsivG2VMNDOqkslR1Fe3AYVSpeH-w30KmaOhJePTcxKzjqkWwkny7FZP4R8mu0_ZY1spWWDWpHbHj912QQiw==), Microsoft updated YaHei (Regular, Bold, Light) from GB18030-2000 to **GB18030-2022 Level 2** (with Level 3 covered via SimSun-ExtB). Local `cmap` inspection quantifies the exact shift:

| Block / Subtable | Stock v6.25 (`msyh_0.ttc`) | Stock Win11 24H2 v6.31 (`msyh.ttc` sub1) | Stock Win11 24H2 Light v6.25 (`msyhl.ttc` sub1) |
|---|---|---|---|
| `cmap` subtables | `(0,3)` fmt 4, `(3,1)` fmt 4, `(3,10)` fmt 12 *(Light adds `(0,4)` fmt 12)* | `(0,3)` fmt 4, `(3,1)` fmt 4, `(3,10)` fmt 12 | `(0,3)` fmt 4, `(3,1)` fmt 4, `(3,10)` fmt 12 |
| Total mapped codepoints | 28,737 | **29,905** (Bold: 29,888) | 29,444 |
| CJK Unified (`U+4E00–9FFF`) | 20,933 | **20,992** | **20,992** |
| CJK Ext A (`U+3400–4DBF`) | 6,582 | **6,592** | **6,592** |
| BMP PUA (`U+E000–F8FF`) | 106 | **0** *(migrated to standard codepoints)* | **0** |
| SMP (`> U+FFFF`) | **0** | **196** (Ext B: 36, C: 44, D: 8, E: 108) | **196** (Ext B: 36, C: 44, D: 8, E: 108) |
| Latin Ext-A / Greek / Cyrillic | 13 / 48 / 66 | 122 / 117 / 94 | 122 / 117 / 94 |
| Half/Fullwidth (`U+FF00–FFEF`) | 100 | 224 | 224 |

### 1.6 Windows Registry Integration and `FontLink\SystemLink`

Direct read-only inspection of `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` shows:
- `Microsoft YaHei & Microsoft YaHei UI (TrueType) => msyh.ttc`
- `Microsoft YaHei Bold & Microsoft YaHei UI Bold (TrueType) => msyhbd.ttc`
- `Microsoft YaHei Light & Microsoft YaHei UI Light (TrueType) => msyhl.ttc`

In `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink`, **numerous system fonts explicitly link to `Microsoft YaHei UI` by filename and face name**, including `Segoe UI` (via system fallback/links), `Microsoft JhengHei UI`, `Nirmala UI`, `Leelawadee UI`, `SimSun`, `NSimSun`, `SimSun-ExtB`, `SimSun-ExtG`, `MingLiU`, `PMingLiU`, and `Yu Gothic UI` (`MSYH.TTC,Microsoft YaHei UI`, `MSYHBD.TTC,Microsoft YaHei UI Bold`, `MSYHL.TTC,Microsoft YaHei UI Light`).

*(Note: this host also retains the hybrid replacement's stale `msyh_0.ttc` registration under localized key `微软雅黑 & Microsoft Yahei UI (TrueType)`—an instructive real-world artifact of in-place font swapping.)*

---

## 2. What Breaks on Windows When Replacement Fonts Violate Stock Contracts

### 2.1 OTF/CFF (or CFF2) vs. TrueType (`glyf`)

Per the OpenType specification, standalone CFF fonts use `sfntVersion = "OTTO"` (`0x4F54544F`) and `.otf`, whereas `.ttc` is traditionally reserved for TrueType (`glyf`) collections and `.otc` for CFF/CFF2 collections ([OpenType File Extensions](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGjxEn_du62xGbqKWhFAgxaYIMPiB3dBAsAzDXGwZn2fAfIXje_jQydosR1-aR-nh-9q6Fop6Gh7FWG2f6x0MwY128_ERbI0P82UNfmrXpJaL2gWosaKsvMKbX_TKZ4-8_GuY5sRC1oJ3g==), [OTTO/CFF collections](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQG5hm0MYA4Xw3PraDTUjUvxvZGmjt-LIXGHBFLGHYv0cW2IQwEArjZ0OevaInGA10X9mtjijRYk1w0sASQxRupUQSExgrYmy2wY1iGwU9HXyB7yhQ6iNfrt9jym_FRw4-7T5Sdm_HF4IvIqTbboE89ewMsrnnfBls=)).

If you place CFF (`OTTO`) or CFF2 outlines inside `msyh.ttc`:
- **GDI / Legacy Driver Constraints:** Although Windows GDI historically supports CFF via `ATMFD.DLL`, GDI's CFF driver omits certain legacy behaviors—for example, ignoring `'kern'` table pair kerning in specific GDI paths ([OpenType GDI/CFF note](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGxWpVvaNKnU3QHdRj3o94ed7_GC6lWljliVToFVyeCOZfUXSqnrCAVoypzZc6LXXu2mbrBY709RAW4ONhBFcvmHrU9hWb1OOX5hx8kMXHevCLNj4IC6J2VZ8NkigXRPCmQEip2PPoe_Z44IsZATxbYZ8FFBz0=)). The registry entry itself declares `(TrueType)`, and some Win32/third-party apps assume `msyh.ttc` contains `glyf`/`loca` tables when parsing fonts directly via `GetFontData` or FreeType.
- **ClearType & Hinting Mismatch:** The `gasp` table's ClearType symmetric flags (`GASP_SYMMETRIC_GRIDFIT = 0x0004`, `GASP_SYMMETRIC_SMOOTHING = 0x0008`) and TrueType bytecode instructions (`fpgm`/`prep`/`cvt `/`glyf`) apply only to TrueType outlines ([OpenType `gasp` spec](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHLf1FvjteH8F6uQUn-CgL-nFIIwsUsy8pVKjO0if4h0aY1iF32hZFp8gxwRpLu6cMfuwSrhOiAIMyr8A9L1IvasDb_rLSaOHuGpdqAP1GJtATpLZrm2F6ilZECiqLRnhtZMHtMT923itsATyvnTQRq4_rmtg==)). Unhinted or poorly hinted CFF outlines render noticeably fuzzier or heavier under GDI/legacy ClearType paths compared to stock Founder ClearType-tuned `glyf` bytecode.
- **CFF2 Compatibility:** `CFF2` was designed for variable fonts ([OpenType CFF2 spec](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHnVZ0eKcTAxVwUHYUXx1QdyNRUFVE79WGtpMqtMwFIe57-pGDXHqtYtVu5-Gef5PnlB6SOihDW_pWXfXh6d3tEU3GO_DXOqfEUW26cBXFMzhONiSY1xUCOSqFh6rcEUaCqHwXUPlqLRV4ILSMjL8_mC71d6E=)); DirectWrite supports CFF2 variable fonts, but legacy GDI and older software stacks expecting static TrueType `msyh.ttc` subfonts are incompatible.

### 2.2 Missing `Microsoft YaHei UI` Face (or Wrong Subfont Order)

- **Broken `SystemLink` chains:** Because `FontLink\SystemLink` explicitly names `MSYH.TTC,Microsoft YaHei UI` (and Bold/Light equivalents) across more than a dozen system UI fonts, omitting the `Microsoft YaHei UI` subfont breaks font linking in GDI ([Microsoft Font Linking & Fallback](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFJ3s9uT8emDjWbRnoul624ka_HwxbsUd_grZkcY8GM3stut_HIDnffZ03IEwj3t3wR7qOjSnrFtQ63Y0REg8U0BtBAHCsH-IfmiTp9Cn_3b79vbGsJxRVpTh-IQt1e077u--XMPEmLPHz-d0RWrjpnczE-Iqzlxlg=))—causing unexpected fallback to `SimSun` (bitmap/aliased at small sizes) or tofu in Explorer, Settings dialogs, and legacy Win32 controls.
- **Reversed subfont order:** Although DirectWrite and `SystemLink` match by family name, legacy callers or scripts that hardcode `fontNumber=0` for `Microsoft YaHei` and `fontNumber=1` for `Microsoft YaHei UI` silently select the wrong face if indices are swapped (as seen in the hybrid `msyh.ttc` on disk).

### 2.3 Mismatched UPM, Vertical Metrics, and Line-Gap

Because stock YaHei does **not** set `USE_TYPO_METRICS` (`OS/2.fsSelection` bit 7 = `0`):
- **Clipping in Windows GDI:** GDI uses `OS/2.usWinAscent` and `OS/2.usWinDescent` for both default line spacing and hard vertical clipping bounds ([OpenType `OS/2` spec](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFwTQtVIyouNhAqxfyRzPs6NRGy5_krAJmQI3sGVhxeX1ysR_aopb4dSD2JGAWHsjNT6LAWhoUdeP5u9nbVkGwblI5GJE_QTk6kwZ1gH2wqpHW-rjHCXtGW-ISGR5ozCiTLW-E8PyBOfE4TMRMG2mcvwaRg)). If `usWinAscent`/`usWinDescent` are smaller than glyph `yMax`/`|yMin|`, diacritics, tall CJK strokes, underlines, or descenders get sheared off in buttons, menus, and tooltips.
- **Inflated line spacing & misaligned baselines:** If a replacement font imports unscaled or oversized metrics (or sets `sTypoLineGap`/`hhea.lineGap` too large on engines using `sTypo*`/`hhea`), Windows UI rows stretch, Electron/browser line boxes diverge from native Win32 dialogs, and mixed Latin+CJK lines shift vertically against `Segoe UI`.
- **Note on `usWinDescent` sign:** `OS/2.usWinDescent` is unsigned (`UFWORD`), whereas `sTypoDescender` and `hhea.descent` are signed (`FWORD`, negative below baseline) ([OpenType `OS/2` data types](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGbuMJfFCTU7BD2LqcgaLR6tcvdTPQiDeoClf85tn_oAUlg8egnXyhKwi9kASNmxeHTp17Wnd9KR3FvoHWgB220LkysER-wb3C33-MOdVy18J3nW2BwmjWpi5dB3YYiu2shxMnDiMjH5hIzu7xoKz9efbdqVA==)). Sign mistakes silently flip or collapse line height.
- **UPM mismatch inside a TTC:** While different subfonts in a TTC *technically* parse with different UPMs (as demonstrated by the hybrid `msyh.ttc` on disk: `1000` vs. `2048`), mixing UPMs defeats `TTCollection` table sharing, prevents `fontTools.merge`, and produces subtle size/line-height drift (`1.326×` vs. `1.270×` UI height).

### 2.4 Missing Glyphs, `cmap` Subtables, Metadata Flags, and Layout Tables

- **`cmap` format 4 vs. format 12:** Omitting `(3, 1)` format 4 breaks BMP lookup on Windows; omitting `(3, 10)` format 12 drops **all 196 GB18030-2022 SMP ideographs** (Ext B/C/D/E) and any emoji/rare-hanzi coverage, forcing fallback to `SimSun-ExtB` or tofu.
- **`OS/2.ulCodePageRange1` bit 18 (CP 936 / GBK):** Signals Simplified Chinese PRC/Singapore coverage to Windows font matching and legacy GDI enumeration ([OpenType `OS/2` spec](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQE5yDBi2VAfAJMLbdfGBbCEomHVCjFg0VZVU8fK_XqDykfYUekkn_3vzM9qLqAfAbTQsuYTHXpsn36PvFLTiiJFR_KTJjuYeIV770PISCPfY0BJSPNOQhMmILJiazhQeJhdheN-N9e9nBO4wd-GqmzHHggfsA==)). Leaving it cleared can exclude the font from CJK fallback selection in older apps.
- **Weight/style selection & faux bolding:** Setting wrong `name` IDs (`1`, `2`, `4`, `6`, `16`, `17`), `OS/2.usWeightClass` (e.g., the local hybrid uses `330`/`630`/`250` instead of `400`/`700`/`290`), `OS/2.fsSelection` (`BOLD` bit 5, `REGULAR` bit 6, `WWS` bit 8), or `head.macStyle` (bit 0 = Bold) causes GDI/DirectWrite to drop `Bold` or `Light` from the family or apply synthetic faux-bolding.
- **Vertical layout & localized names:** Dropping `GSUB` `vert` breaks vertical CJK punctuation rotation in Office/Word/printing; dropping `zh-CN` (`0x0804`) `name` records removes `"微软雅黑"` from Chinese-locale font pickers (breaking apps that request the localized family name explicitly).

---

## 3. Python `fontTools` (`4.65.0`) Capabilities vs. Hard Limits

All claims below were verified directly against the installed `fontTools 4.65.0` source tree (`C:\Users\PC\AppData\Local\Programs\Python\Python310\lib\site-packages\fontTools\`) and official docs.

### 3.1 Module Capability Matrix

| Module / Tool | Reliable For | Hard Limits & Gotchas (Verified in Source) |
|---|---|---|
| **`TTCollection`** (`ttLib/ttCollection.py`) | Reading/writing TTC v1.0 & v2.0; automatic byte-identical table deduplication (`save(..., shareTables=True)`); deterministic `_sharedModifiedTimestamp` pinning so `head` timestamps do not break sharing (issue #4110). | Warns that `shareTables=True` during *load* can surprise/corrupt fonts with differing `GlyphOrder`. Writing `self.dsig` triggers TTC v2.0; **omit `self.dsig`** for modified collections (v1.0 matches stock Windows YaHei). |
| **`cu2qu` / `cu2quPen`** (`cu2qu/cu2qu.py`, `cu2qu/ufo.py`, `pens/cu2quPen.py`) | Converting cubic Bézier outlines (`CFF`) to TrueType quadratic splines (`glyf`) within a configurable tolerance (`DEFAULT_MAX_ERR = 0.001` of EM). | **Strips all PostScript/CFF hints**—output `glyf` is completely unhinted. `cu2qu.ufo` targets UFO source models, not binary `.otf`→`.ttf` directly; binary conversion requires a pen wrapper (`TTGlyphPen` + `Cu2QuPen`) or `otf2ttf`-style script. |
| **`varLib.instancer`** (`varLib/instancer/__init__.py`) | Full (static, `static=True`) or partial instancing (L1–L4) of **both `glyf`+`gvar` and `CFF2`** variable fonts, including `cvar` deltas applied to `cvt ` (L1030). | Hard `NotImplementedError` on **`VarComponent` axes** (L535–548) and **nested blend lists** (L733–751). Open `TODO`s: `HVAR`/`VVAR` in CFF2 (L1115), partial `JSTF` instancing (L1361), `VARC` `MultiVarStore` culling (L2186). Does **not** re-hint instantiated outlines; `cffLib/CFF2ToCFF.py` rejects variable CFF2 (L30). |
| **`scaleUpem`** (`ttLib/scaleUpem.py`) | Rescaling outlines and metric tables (`head`, `hhea`, `vhea`, `OS/2`, `GPOS`, `GDEF`, `BASE`, `VORG`, `MATH`, `post`); de-subroutinizes CFF/CFF2. | **No AAT or Graphite support.** **Does NOT touch TrueType hinting tables** (`fpgm`, `prep`, `cvt `, `glyf` instructions, `VDMX`, `hdmx`, `LTSH`). Scaling a hinted TTF leaves coordinates and bytecode/CVT mismatched—hints **must** be stripped afterward. |
| **`merge`** (`merge/__init__.py`, `merge/tables.py`, `merge/layout.py`, `merge/cmap.py`) | Combining static, same-UPM TrueType fonts with disjoint Unicode coverage; `OS/2.ulUnicodeRange`/`ulCodePageRange` bitwise-OR; recalculating `xAvgCharWidth`; BMP fmt 4 + SMP fmt 12 + UVS fmt 14 `cmap` merging. | **Strict hard limits** (detailed in §3.2 below): requires equal UPM; **crashes on CID-keyed `CFF `**; **drops hinting** on fonts `1..N`; keeps `name`/`fpgm`/`prep`/`cvt `/`gasp`/`fsSelection` from font `0` only; blows up metrics to `max`/`min` extremes; 65,535-glyph uint16 cap. |
| **`subset`** (`subset/__init__.py`) | Pruning unused glyphs/features and dropping unwanted tables; retains hinting by default (`hinting=True`). | Default `drop_tables` removes `JSTF`, `DSIG`, `EBDT`, `EBLC`, `EBSC`, `PCLT`, `LTSH`, `Feat`, `Glat`, `Gloc`, `Silf`, `Sill`—so `LTSH` and `DSIG` are stripped automatically unless overridden. |
| **`ttfautohint`** (external FreeType tool) | Automated TrueType hinting targeting Windows ClearType; supports `--adjust-subglyphs` for legacy CJK composite scaling bytecode. | **TTF-only** (cannot read or output CFF/OTF). **No variable-font support.** Historically Latin-centric heuristics cannot match hand-tuned Founder/Microsoft ClearType hinting on ~29k CJK glyphs ([ttfautohint docs](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFjGBgX5tgjTbd4i0kVSWXbRnQMmF1SYMxqalRt50kBXIEE07QLtrz8RkbUvMJT0UFcDngfhza6tNprvoJ72udX1-2pvvH2Fm1PHNtNUgaSK59Wf7e7NRbYQAj0tpuTEHUr_H6yHc5FUdk3B), [ClearType notes](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQEDkklEMshYNSD5zr115ed3X37YAkQRaYmugD9mkRumP5Qvfw4kUAxetb35QghuJH_QUiPs-ccBre_AgC_z_Ja_jeag404u3Mj99S6ciEw5-Bj6xhK4v_FhML4iOafTmyp6NmHmNWVwKPg=), [variable-font limit](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFhbM8XHgV0Ac91ZH0shrIdUq9-Q-yn0SfUpELVjqW-CnU2NJHllVhDTiRaARb-Dw400uuQtGU5Bt0zyokYuxjhfmhzAPiXtu1p-ILVx2vvQ_Oj9QcxQ==)). |

### 3.2 Specific Hard Limits in `fontTools.merge` (Verified in Source)

Reading `fontTools/merge/tables.py`, `layout.py`, and `cmap.py` directly surfaces six deal-breakers if a pipeline naively calls `fonttools merge`:

1. **Equal `unitsPerEm` enforced (`merge/tables.py:48`):** `"unitsPerEm": equal`. Merging a 1000-UPM font (e.g., MiSans, Source Han Sans, Noto CJK) with a 2048-UPM font (e.g., stock YaHei or Segoe-derived Latin) fails unless normalized first.
2. **CID-keyed CFF fonts throw `NotImplementedError` (`merge/tables.py:242–243`):**
   ```python
   if any(hasattr(table.cff[0], "FDSelect") for table in tables):
       raise NotImplementedError("Merging CID-keyed CFF tables is not supported yet")
   ```
   Nearly all large CJK OpenType/CFF fonts (Source Han Sans/Serif, Noto Sans/Serif CJK OTFs) are CID-keyed—so `merge` **cannot merge them in CFF form**; they must be converted to `glyf` first. Even for non-CID CFF, `merge/tables.py:282–283` notes a bug if width is added by a subroutine (`"Ouch!"`).
3. **Hinting corruption/loss (`merge/tables.py:22–26, 217–238`):** `glyf.merge()` explicitly calls `g.removeHinting()` for every font after index `0` (`"since we don't map functions / CVT values"`). Meanwhile `prep`, `fpgm`, `cvt `, and `gasp` keep only `first(lst)` (`# FIXME? Appears irreconcilable`), and `maxp.maxStorage`/`maxFunctionDefs`/`maxInstructionDefs` keep `first` without recalculating.
4. **Metadata blindness (`merge/tables.py:135–160, 198–201`):**
   - `name` keeps **only font `0`** (`"names": first`).
   - `OS/2` sets `sTypoAscender=max`, `sTypoDescender=min`, `sTypoLineGap=max`, `usWinAscent=max`, `usWinDescent=max`, which inflates vertical metrics to the worst-case union of inputs.
   - `OS/2.fsSelection`, `usWeightClass`, `usWidthClass`, and `panose` keep only font `0`.
   - `head.flags` bitwise-ANDs bit 13 (`Optimized for ClearType`), silently clearing it if any secondary font lacks the bit (`merge/tables.py:37`).
5. **Duplicate-glyph disambiguation requires `GSUB` (`merge/__init__.py:42–44`):** When two inputs map the same Unicode codepoint to differing glyph outlines/widths, `merge` injects a `locl` substitution lookup—which fails cleanly only if a `GSUB` table is present.
6. **`GSUB`/`GPOS` limits & 65,535-glyph ceiling:** Open `TODO`s exist in `merge/layout.py` for `ReqFeatureIndex` (L51), `ScriptCount`/`BaseScriptCount` (L111–115), duplicate entries (L116), and `FeatureParams nameIDs` (L456, L525). Large merged CJK fonts easily hit `maxp.numGlyphs` (`uint16` max **65,535** glyphs) or 16-bit layout subtable offset overflows during compilation ([OpenType limit / fontTools docs](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHyWNA0NLiKu-muoV5aWLnq82yTGGfB086lIdtgyK6mpL71kVPYGSTOGnQ019xtrOZKnrwJ06Gx8qjFF9-qdclbw4w5ZUCTz-0tj4a33ATkDQQa0ccwWGaeyMfO9ObsbHbIENXE6K0TFcBmxr9g674ADDUthJFKJJHJG-ay-_c=), [65k glyph overflow issue](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQEfvEAlc1DiflB5jnzV2OUb3YAHu5kQnsKvlcH1kE-IvIy6ldBqOkezgp5b1oFpVe06dUBZpbAiUiOJuXCMwmSE4ZZYum_1wAzkgB_Yx_-NnDvH9ZMH4scTcbOHnEXjAiL8Dp56wl82pQ==)).

---

## 4. Concrete Architecture Constraints for the Replacer Pipeline

1. **Standardize on static TrueType (`glyf`/`loca`) at a single UPM (prefer `2048` or `1000`, uniform across all merged sources):** Convert any `CFF`/`CFF2` inputs via `varLib.instancer(..., static=True)` → `cu2qu` (`TTGlyphPen`) and rescale mismatched UPMs via `scaleUpem`.
2. **Treat hinting explicitly:** Strip TrueType hinting (`fpgm`, `prep`, `cvt `, `glyf` bytecode, `VDMX`, `hdmx`, `LTSH`) whenever scaling UPM, converting from CFF, or merging multiple fonts—unless the font is a single unmodified hinted TTF. Document clearly that ClearType crispness at small sizes will differ from stock Founder-hinted YaHei; optionally offer `ttfautohint` (TTF-only) as an opt-in step.
3. **Never trust `fontTools.merge` for metadata:** Synthesize `name` (en-US + `0x0804` zh-CN, IDs 1/2/3/4/5/6 and 16/17 for Light), `OS/2` (`version >= 3`, `usWeightClass` 400/700/290, `fsSelection` bits 5/6/8 with bit 7 `USE_TYPO_METRICS` explicitly decided, `ulCodePageRange1` bit 18 set, accurate `usWinAscent`/`usWinDescent`), `hhea` (matching `usWin*` or intentionally tightened for `UI`), `head` (`macStyle` bit 0 for Bold), `gasp`, and `meta` (`dlng`/`slng` = `Hans`) explicitly after merging.
4. **Always emit 2-subfont TTC v1.0 files in stock order (`0 = Microsoft YaHei`, `1 = Microsoft YaHei UI`) with no `DSIG`:** Keep `glyf`, `hmtx`, `cmap`, `GSUB`, `GPOS`, `loca`, `maxp`, `post`, `vhea`, `vmtx`, `gasp`, `meta` byte-for-byte identical between both subfonts so `TTCollection.save(..., shareTables=True)` deduplicates ~99% of the file size, leaving only `name`, `OS/2`, `hhea`, and `head` distinct.
5. **Enforce encoding and coverage guardrails:** Always emit both `cmap` `(3, 1)` format 4 and `(3, 10)` format 12 (when SMP codepoints exist), preserve `GSUB` `vert` if present, validate total glyph count `< 65,535`, and warn users when an input misses BMP/GB18030-2022 glyphs.

---

## Sources

### Local Primary Inspections (Verified on Host)
- `C:\Windows\Fonts\msyh_0.ttc`, `msyhbd_0.ttc`, `msyhl_0.ttc` (stock v6.25/v6.23, modified `2023-03-20`/`21`)
- `C:\Windows\Fonts\msyh.ttc`, `msyhbd.ttc`, `msyhl.ttc` (hybrid custom MiSans subfont 0 + stock Win11 24H2 v6.31/v6.25 subfont 1, modified `2024-02-20`)
- Windows Registry: `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts` and `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink`
- `fontTools 4.65.0` source: `ttLib/ttCollection.py`, `merge/__init__.py`, `merge/tables.py`, `merge/layout.py`, `merge/cmap.py`, `varLib/instancer/__init__.py`, `cffLib/CFF2ToCFF.py`, `ttLib/scaleUpem.py`, `cu2qu/ufo.py`, `subset/__init__.py`

### Primary Web Specifications & Documentation
- Microsoft Typography — Microsoft YaHei font list: [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFHXz5zPPmsBN38a-MauODsEb7ONE2Lc3Kjwz5_2BUeXxCRnfprYBh6mtmnSBXiOhViuBDzzEs6DZvmIBWA0zHCT5TJzs_-1fhGaAlYUNa4tnVRX0L8c1y3CMXfjZ7J-IOBtfEJHwyR681W6UpqXVD6iD43MEbzQBDo8fmP)
- Microsoft Learn — GB18030-2022 font updates in Windows: [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQErlXi9qZV-04YxhKkEEhvZs7w1AcjHbWoHZSc6TwwPF9loSsD9wLFivKfjlThNMP0M8mSbFo8ZmjtsivG2VMNDOqkslR1Fe3AYVSpeH-w30KmaOhJePTcxKzjqkWwkny7FZP4R8mu0_ZY1spWWDWpHbHj912QQiw==)
- OpenType Spec — Font File / TTC Header v1.0 & v2.0: [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGBQCZR4v9aM2tEBPxSz5_iubmlYfWxlY68934YND3ICR3NBfGSP6QFw1Nkn7aV3aGzHc8kLIauzsLEeU953hC4aI4VpvViM24Cve-lMluczk882TtW24cFaT9ygkx5JprMdatI-4v9hAooHaJ0q4Kzl9geDw==)
- OpenType Spec — `DSIG` table for TTC collections: [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQG8U7eS26JGNjJ8DUZwTcD_2GW0v0XU6SVLNiIHmuKg0vxup6Znx4luDlQzoaCRf4TWnP99QvIBWbDHygeHOXRjgEbZq1vtRfc49IVhWhzYpHQI3-8m5OoVqPTFGS3McnOZ6YqRx0FnFODH2Axlc1wYN7LJ_RE=)
- OpenType Spec — `OS/2` metrics, `USE_TYPO_METRICS`, `ulCodePageRange`, `WWS`: [sTypo/usWin](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFwTQtVIyouNhAqxfyRzPs6NRGy5_krAJmQI3sGVhxeX1ysR_aopb4dSD2JGAWHsjNT6LAWhoUdeP5u9nbVkGwblI5GJE_QTk6kwZ1gH2wqpHW-rjHCXtGW-ISGR5ozCiTLW-E8PyBOfE4TMRMG2mcvwaRg), [data types](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGbuMJfFCTU7BD2LqcgaLR6tcvdTPQiDeoClf85tn_oAUlg8egnXyhKwi9kASNmxeHTp17Wnd9KR3FvoHWgB220LkysER-wb3C33-MOdVy18J3nW2BwmjWpi5dB3YYiu2shxMnDiMjH5hIzu7xoKz9efbdqVA==), [CP936](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQE5yDBi2VAfAJMLbdfGBbCEomHVCjFg0VZVU8fK_XqDykfYUekkn_3vzM9qLqAfAbTQsuYTHXpsn36PvFLTiiJFR_KTJjuYeIV770PISCPfY0BJSPNOQhMmILJiazhQeJhdheN-N9e9nBO4wd-GqmzHHggfsA==), [fsSelection WWS](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGIEGTZjxN3eM0mFezsaDas06nosOsStg4YuFF7v2ln-zk3R0XeuQBcokC86PF2fwiGKNLSNOJncyTxsJMSr3XTSKBHwuqG9Hq_CGAjG6aWSjltEb1yTP4oGP7QB0BPUvejySOccR-QJs9gn0YKmHKGAGCUA==)
- OpenType Spec — `name` table (ID 1/2/16/17/21/22 & GDI 4-style model): [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFAh9rivt1wh4-oaKwvyYvtb1nX2BVb4urnnk8oVOAjqGcZF8YYK75gQH3Ak5guKc5rwB_mBLLI32nCqWEkKFCKXz-VhDQqod1jGTzC2LQMf-YZCHFHfbu7W3FglNWFyvCgMxYpYPXFzhP5jW7sAv0cThRHg0bPznl3_g==)
- OpenType Spec — `CFF`, `CFF2`, `OTTO`, `.ttc`/`.otc`, `gasp`: [CFF2](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHnVZ0eKcTAxVwUHYUXx1QdyNRUFVE79WGtpMqtMwFIe57-pGDXHqtYtVu5-Gef5PnlB6SOihDW_pWXfXh6d3tEU3GO_DXOqfEUW26cBXFMzhONiSY1xUCOSqFh6rcEUaCqHwXUPlqLRV4ILSMjL8_mC71d6E=), [file extensions](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGjxEn_du62xGbqKWhFAgxaYIMPiB3dBAsAzDXGwZn2fAfIXje_jQydosR1-aR-nh-9q6Fop6Gh7FWG2f6x0MwY128_ERbI0P82UNfmrXpJaL2gWosaKsvMKbX_TKZ4-8_GuY5sRC1oJ3g==), [GDI/CFF kern note](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQGxWpVvaNKnU3QHdRj3o94ed7_GC6lWljliVToFVyeCOZfUXSqnrCAVoypzZc6LXXu2mbrBY709RAW4ONhBFcvmHrU9hWb1OOX5hx8kMXHevCLNj4IC6J2VZ8NkigXRPCmQEip2PPoe_Z44IsZATxbYZ8FFBz0=), [gasp](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHLf1FvjteH8F6uQUn-CgL-nFIIwsUsy8pVKjO0if4h0aY1iF32hZFp8gxwRpLu6cMfuwSrhOiAIMyr8A9L1IvasDb_rLSaOHuGpdqAP1GJtATpLZrm2F6ilZECiqLRnhtZMHtMT923itsATyvnTQRq4_rmtg==)
- Microsoft Globalization — Font Linking (`SystemLink`) & Fallback: [learn.microsoft.com](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFJ3s9uT8emDjWbRnoul624ka_HwxbsUd_grZkcY8GM3stut_HIDnffZ03IEwj3t3wR7qOjSnrFtQ63Y0REg8U0BtBAHCsH-IfmiTp9Cn_3b79vbGsJxRVpTh-IQt1e077u--XMPEmLPHz-d0RWrjpnczE-Iqzlxlg=)
- `fontTools` ReadTheDocs: [`TTCollection`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQElCrQ9pHs5TvuSd15JxCEvWzg_8wUF8yBE3ZhbBcWNykGxnjaiAEEfMlTFJtoyJpirFWz9LaB6jLcYR72oKwaEVT46pxYYtUaw3YJBR3OPOxdVdc1llnqAZvWcvHglzGZJKQFYGHskOal_P88XUlkqm19DNtmdLpU=), [`merge`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQHyWNA0NLiKu-muoV5aWLnq82yTGGfB086lIdtgyK6mpL71kVPYGSTOGnQ019xtrOZKnrwJ06Gx8qjFF9-qdclbw4w5ZUCTz-0tj4a33ATkDQQa0ccwWGaeyMfO9ObsbHbIENXE6K0TFcBmxr9g674ADDUthJFKJJHJG-ay-_c=), [`varLib.instancer`](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFGMfU1M4gphbp2Z5mMxWCL3pyO8yd9LGz9EWwCoFuXRcqEae2rEIeg6XnZoHqd3uHkoPm-hzASRIwiCS__0NZBGn9npKxCoo7l-aWhKdJPxYv-mAZ5y6UuL2msgp4gBoGo7uPrf5XQEe-NWrUuS_j59M8nIQQS)
- `fontTools` GitHub — 65k glyph uint16 limit issue: [github.com/fonttools/fonttools](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQEfvEAlc1DiflB5jnzV2OUb3YAHu5kQnsKvlcH1kE-IvIy6ldBqOkezgp5b1oFpVe06dUBZpbAiUiOJuXCMwmSE4ZZYum_1wAzkgB_Yx_-NnDvH9ZMH4scTcbOHnEXjAiL8Dp56wl82pQ==)
- FreeType `ttfautohint` documentation & limitations: [adjust-subglyphs](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFjGBgX5tgjTbd4i0kVSWXbRnQMmF1SYMxqalRt50kBXIEE07QLtrz8RkbUvMJT0UFcDngfhza6tNprvoJ72udX1-2pvvH2Fm1PHNtNUgaSK59Wf7e7NRbYQAj0tpuTEHUr_H6yHc5FUdk3B), [ClearType](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQEDkklEMshYNSD5zr115ed3X37YAkQRaYmugD9mkRumP5Qvfw4kUAxetb35QghuJH_QUiPs-ccBre_AgC_z_Ja_jeag404u3Mj99S6ciEw5-Bj6xhK4v_FhML4iOafTmyp6NmHmNWVwKPg=), [variable fonts](https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQFhbM8XHgV0Ac91ZH0shrIdUq9-Q-yn0SfUpELVjqW-CnU2NJHllVhDTiRaARb-Dw400uuQtGU5Bt0zyokYuxjhfmhzAPiXtu1p-ILVx2vvQ_Oj9QcxQ==)
