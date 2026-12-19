# Microsoft YaHei Replacer

Domain vocabulary for replacing, recovering, and restoring the `Microsoft YaHei` and `Microsoft YaHei UI` font families on Windows 11.

## Language

**Registry Redirection**:
The non-destructive replacement strategy that registers side-by-side custom font collections in Windows registry font and font-link tables without modifying stock system font files.
_Avoid_: soft replace, registry hack, font substitution

**Active Deployment**:
The currently applied **Registry Redirection** configuration together with its persisted **Font Bundle** and recorded baseline state.
_Avoid_: active profile, current install, session state

**Collision Copy**:
A suffixed non-hardlinked YaHei font file (such as `msyh_0.ttc`) created by Windows when a font installation or repair collides with an existing filename in the Windows Fonts directory.
_Avoid_: duplicate font, leftover file, orphan copy

**Quarantine Store**:
A managed archive holding displaced **Collision Copy** files removed from the Windows Fonts directory so they cannot conflict with font resolution while remaining recoverable.
_Avoid_: trash, staging folder, backup dump

**Font Drift**:
Post-deployment divergence introduced by Windows Updates or OS repair, such as reset registry mappings, restored stock font registrations, or newly created **Collision Copy** files.
_Avoid_: update breakage, desync, regression

**Surgical Rollback**:
A restore operation that reverts only tool-modified registry entries and custom font artifacts while preserving unrelated Windows Update additions and leaving stock system font files untouched.
_Avoid_: full snapshot restore, factory reset, uninstall

**Font Bundle**:
The set of built replacement `.ttc` collections (Regular, Bold, and Light—each pairing `Microsoft YaHei` and `Microsoft YaHei UI`) produced by the font pipeline and persisted for deployment and `re-apply`.
_Avoid_: output fonts, compiled fonts, font pack

**Source Layer**:
An individual input font face (with optional face selection, variable-weight coordinates, and visual alignment overrides) contributing glyphs to a weight build.
_Avoid_: input file, base font, donor font

**Glyph Routing**:
The merge model that lets the user freely assign glyph categories, scripts, or Unicode ranges to chosen **Source Layers**, falling through a user-ordered fallback chain when an assigned layer lacks a glyph.
_Avoid_: font stacking, range filter, glyph mapping

**Stock Backfill**:
An opt-in lowest-priority **Source Layer** drawn from a clean stock Windows YaHei face to fill missing codepoints inside a **Font Bundle** rather than relying on Windows font fallback.
_Avoid_: YaHei fallback, auto-fill, stock merge

**UI Face Synthesis**:
Automatic derivation of the `Microsoft YaHei UI` subfont inside a replacement `.ttc` by sharing glyph outlines with `Microsoft YaHei` while applying tightened UI vertical metrics and UI family names.
_Avoid_: UI clone, dual-face hack, metric shrink

**Clipping Guard**:
The validation check comparing merged glyph vertical bounds against normalized Windows ascent and descent metrics, distinguishing everyday core characters from rare outlier glyphs before applying optional overrides.
_Avoid_: bounds check, line-height clamp, overflow fix

**Split-Privilege Boundary**:
The separation enforcing that unprivileged font compilation produces a standalone **Font Bundle**, while Administrator-elevated deployment commands consume only a built **Font Bundle** and never parse raw input fonts.
_Avoid_: admin build, one-step install, auto-elevation

**State Directory**:
The machine-wide managed directory holding the tool's **Deployment Manifest**, persisted **Font Bundle**, verified stock font backups, and **Quarantine Store**.
_Avoid_: data folder, cache dir, config dir

**Deployment Manifest**:
The versioned, atomically updated record of lifecycle state, baseline registry diffs, per-file integrity fingerprints, and **Quarantine Store** entries.
_Avoid_: lockfile, state cache, backup log

**Pending Reboot Window**:
The tracked lifecycle period after a deployment or rollback clears Windows font caches and before Windows completes a reboot into the updated font state.
_Avoid_: dirty state, half-applied, stale lock

**Build Recipe**:
A declarative specification describing **Source Layers**, weight mappings, **Glyph Routing** rules, alignment overrides, **Stock Backfill**, and **Clipping Guard** settings used to compile a **Font Bundle**.
_Avoid_: build script, font profile, preset file

**Bundle Manifest**:
The self-describing integrity and provenance record shipped alongside the compiled font collections inside a **Font Bundle** and verified before deployment.
_Avoid_: build log, checksum file, package metadata
