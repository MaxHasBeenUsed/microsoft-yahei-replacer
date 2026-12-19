---
id: TIX-0001-04
title: Define font check, auto-fix aggressiveness, and multi-font merge policy
labels: [wayfinder:grilling]
status: closed
assignee: user
blocked_by: [02-yahei-ttc-anatomy-and-font-pipeline-feasibility.md]
parent: ../map.md
---

## Question

Given the technical limits of OTF-to-TTF conversion, hinting, `Microsoft YaHei` vs `Microsoft YaHei UI` vertical metrics, and multi-font glyph merging, which validation checks should block vs warn, which auto-fixes should run automatically (metrics normalization, `YaHei UI` face synthesis, CFF->TTF conversion, fallback merge from stock YaHei vs Windows `FontLink`), and how should multi-font priority/layering work?

## Resolution

Decisions locked with the user; see [ADR-0002: Font Pipeline Normalization, Glyph Routing, and Validation Policy](../../../adr/ADR-0002-font-pipeline-validation-and-merge-policy.md) and [GLOSSARY.md](../../../../GLOSSARY.md) for the architectural record and shared vocabulary.

- **Free Glyph Routing & Pre-Subsetted Merge:** Allow N user-chosen Source Layers with arbitrary glyph-category, script, or Unicode-range assignments (more specific or later rule wins on overlap). When an assigned Source Layer lacks a glyph, fall through a user-ordered fallback chain. Pre-subset each Source Layer to its winning codepoints before merging so duplicate-glyph `locl` hacks are avoided and glyph count stays minimal. Support optional per-layer scale and baseline-Y offset overrides (default `1.0` / `0`, never auto-guessed).
- **Opt-In Stock Backfill:** Stock Backfill from clean stock YaHei is off by default (builds rely on user fonts plus Windows `FontLink`/DirectWrite fallback with a missing-coverage warning). Users can opt in to Stock Backfill as the lowest-priority Source Layer when self-contained GB18030 coverage is desired.
- **Vertical Metrics, UI Face Synthesis & Clipping Guard:** Normalize to stock `Microsoft YaHei` (`1.320×` UPM) and tightened `Microsoft YaHei UI` (`1.270×` UPM) `usWin*`/`hhea` ratios with `USE_TYPO_METRICS = 0`, auto-synthesizing `Microsoft YaHei UI` as shared subfont 1 (`index 0 = Microsoft YaHei`, `index 1 = Microsoft YaHei UI`, ~99% shared TTC v1.0 tables, no `DSIG`; explicit separate UI face input remains supported). Clipping Guard warns whenever glyphs exceed normalized `usWin*` bounds (distinguishing core ASCII/CJK from rare outliers) and offers opt-in `expand-to-fit` or manual metric/scale overrides.
- **Weight Completeness (`Regular 400`, `Bold 700`, `Light 290`):** Require all 3 weights to resolve via static files, variable `wght` auto-instancing (400/700/290, overridable), or explicit user reuse. Allow partial-weight replacement only via explicit opt-in, and forbid synthetic outline emboldening or thinning.
- **Format Normalization, Adaptive UPM & Hinting:** Auto-convert OTF/CFF, TTC/OTC extracts, and variable fonts to static TrueType (`glyf`). Adaptive UPM preserves native UPM on a single untouched TTF (retaining valid TrueType hinting) and normalizes to `2048` UPM on CFF/OTF conversion, UPM mismatch across merged Source Layers, or Stock Backfill (with optional UPM override). Auto-strip stale hinting/bitmap tables (`fpgm`, `prep`, `cvt `, `glyf` bytecode, `VDMX`, `hdmx`, `LTSH`) whenever converted, scaled, or merged. Explicitly synthesize `name` (en-US plus `0x0804` zh-CN `"微软雅黑"`), `OS/2` (version 3+, CP936 bit 18), `hhea`, `head`, ClearType `gasp`, `meta` (`Hans`), and `cmap` (`(3, 1)` format 4 plus `(3, 10)` format 12). Keep `ttfautohint` opt-in (off by default).
- **Validation Gate (Hard-Block vs Soft-Block vs Warn):**
  - *Hard-block (non-overridable):* corrupt or unreadable font, unsupported `VarComponent` or nested CFF2 blends, merged glyph count `> 65,535`, ambiguous multi-face input TTC/OTC without explicit face selection, and unresolved weight set without partial-weight opt-in.
  - *Soft-block (overridable via `--force`):* zero CJK Unified Ideographs (`U+4E00–U+9FFF`) or missing printable ASCII (`U+0020–U+007E`).
  - *Warn (auto-fix proceeds):* CFF-to-TTF conversion, UPM rescaling, hinting stripped (or `ttfautohint` skipped), partial GB18030-2022/SMP coverage gaps, missing `GSUB` `vert`, Clipping Guard overflows, and rewritten metadata.
- **Map Fog Cleared:** Resolved and removed the `Hinting and ClearType rendering quality` item from `map.md` `Not yet specified` (opt-in `ttfautohint` plus synthesized stock-style ClearType `gasp` flags locked; no visual prototype ticket required).
