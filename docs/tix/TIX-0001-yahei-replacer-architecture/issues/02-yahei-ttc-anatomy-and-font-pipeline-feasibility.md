---
id: TIX-0001-02
title: Stock YaHei TTC anatomy and multi-font merge/conversion feasibility
labels: [wayfinder:research]
status: closed
assignee: research-subagent
blocked_by: []
parent: ../map.md
---

## Question

What is the exact internal structure of Windows 11's stock `msyh.ttc`, `msyhbd.ttc`, and `msyhl.ttc` (subfont count/order, differences between `Microsoft YaHei` and `Microsoft YaHei UI` in `name`, `OS/2`, `hhea`, vertical metrics, `cmap`, GB18030/UI glyph coverage, hinting, and shared TTC tables), and what are the hard technical constraints for building a replacement `.ttc` from arbitrary input font formats (TTF, OTF/CFF, TTC/OTC, variable fonts) and multi-font merges? Specifically:

1. What breaks on Windows (GDI/DirectWrite/ClearType/UI text clipping) if a custom replacement is OTF/CFF vs TrueType TTF, lacks a separate `Microsoft YaHei UI` face inside the `.ttc`, has mismatched UPM/vertical metrics/line-gap, or misses glyphs/encoding tables?
2. What can Python `fontTools` (`TTCollection`, `cu2qu`, `varLib.instancer`, `merge`, `subset`) reliably handle versus where do format conversion (CFF->TTF hinting loss), cross-UPM glyph merging, variable-font instancing, or `OS/2` & `name` table synthesis hit hard limits?

## Resolution

Research completed; full source-cited report in [02-yahei-ttc-anatomy-and-font-pipeline-feasibility.md](../research/02-yahei-ttc-anatomy-and-font-pipeline-feasibility.md).

Key findings:

- Stock `Microsoft YaHei` (subfont 0) and `Microsoft YaHei UI` (subfont 1) share 16/20 tables in v6.25/v6.23 (2048 UPM) with identical glyphs, `cmap`, `hmtx`, hinting, `GSUB`, and `panose`; they differ only in `name` and vertical metrics (`usWinAscent`/`usWinDescent` and `hhea` tightened from `2167/536` to `2080/521` in Regular/Bold). Because `OS/2.fsSelection` bit 7 (`USE_TYPO_METRICS`) is `0`, Windows GDI line height and clipping rely directly on `usWinAscent`/`usWinDescent`.
- Local host inspection uncovered that `C:\Windows\Fonts\msyh*_0.ttc` are intact stock v6.25/v6.23, while `msyh*.ttc` are hybrid TTCs whose subfont 0 is a custom 1000-UPM MiSans replacement (reversed index order, 0 hinted glyphs, zero table sharing) and whose subfont 1 is intact Windows 11 24H2 stock YaHei v6.31/v6.25 (25 tables, +196 GB18030-2022 SMP ideographs across Ext B–E).
- Windows breakage points: OTF/CFF (`OTTO`) risks GDI/ClearType quirks; omitting the `Microsoft YaHei UI` subfont breaks `FontLink\SystemLink`; mismatched `usWin*` clips or stretches UI rows; missing `cmap` `(3,10)` fmt 12 drops GB18030-2022 SMP characters; wrong `usWeightClass`/`fsSelection`/`macStyle`/`name` IDs or missing CP936 bit 18 breaks weight selection, Chinese localization (`微软雅黑`), or fallback.
- `fontTools 4.65.0` capabilities and hard limits: `TTCollection` (`shareTables=True`, TTC v1.0, no `DSIG`) works cleanly; `varLib.instancer` supports `glyf+gvar` and `CFF2` (not `VarComponent`/nested blends, no re-hinting); `cu2qu` strips PostScript hints; `scaleUpem` does not scale TrueType hinting/bitmap tables; `merge` requires equal UPM, fails on CID-keyed `CFF ` (blocking Noto/Source Han CJK OTFs), drops hinting on fonts `1..N`, inflates `OS/2`/`hhea` extremes, keeps metadata only from font 0, requires `GSUB` for duplicate disambiguation, and caps at 65,535 glyphs. `ttfautohint` is TTF-only and cannot match stock hand-tuned ClearType instructions.
- Pipeline requirement: normalize all inputs to static `glyf` at a single uniform UPM, drop stale hinting/bitmap tables on conversion/scaling/merge, synthesize `name`/`OS/2`/`hhea`/`head`/`gasp`/`meta` explicitly, keep `0=Microsoft YaHei` / `1=Microsoft YaHei UI` order, and save TTC v1.0 without `DSIG` with `shareTables=True`.
