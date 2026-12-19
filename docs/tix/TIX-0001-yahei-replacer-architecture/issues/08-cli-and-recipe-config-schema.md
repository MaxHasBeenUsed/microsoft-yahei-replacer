---
id: TIX-0001-08
title: Define CLI command surface and multi-font recipe config schema
labels: [wayfinder:grilling]
status: closed
assignee: user
blocked_by: [04-font-validation-autofix-and-merge-policy.md, 05-runtime-and-packaging-architecture.md]
parent: ../map.md
---

## Question

Given the locked pure Python `>=3.11` `uv`-managed CLI, **Split-Privilege Boundary** (`build` separate from elevated `apply`/`re-apply`/`restore`), and **Font Bundle** pipeline policy, what exact CLI command surface and declarative recipe configuration schema (for example, TOML parsed via stdlib `tomllib`) should the tool expose? Specifically:

1. What subcommands, flags, and **Font Bundle** path handoff contract should `build`, `apply`, `re-apply`, `restore`, and `status`/`doctor` support (including `--mode`, `--dry-run`, `--force`, `--ttfautohint-path`, and output/exit behavior)?
2. What declarative recipe schema should express N **Source Layers**, **Glyph Routing** rules (glyph categories, scripts, Unicode ranges, overlap precedence, and fallback order), optional per-layer scale and baseline-Y offset overrides, weight mappings (`Regular 400`, `Bold 700`, `Light 290`, variable `wght` coordinates, explicit weight reuse, and partial-weight opt-in), opt-in **Stock Backfill**, UPM override, explicit separate `Microsoft YaHei UI` face input, and **Clipping Guard** overrides (`expand-to-fit` or manual metrics)?
3. Should simple single-font builds also support concise CLI flag shortcuts without authoring a recipe file, or should all builds go through a recipe file (with an optional generator/template)?

## Resolution

Decisions locked with the user; see [ADR-0005: CLI Command Surface, Self-Describing Font Bundle, and TOML Recipe Schema](../../../adr/ADR-0005-cli-surface-and-recipe-schema.md) and [GLOSSARY.md](../../../../GLOSSARY.md) for the architectural record and shared vocabulary.

- **Binary, Parser & Exit Codes:** Expose `yahei-replacer` (with optional short alias `myhr`) on stdlib `argparse` (zero extra CLI dependencies), using uniform exit codes across all commands (`0` = success/clean, `1` = error/hard-block/corrupt/missing-elevation, `2` = soft-block/drift/pending-reboot/**Restore-First Gate** refusal).
- **Subcommand Surface:** Unprivileged `build`, `inspect` (read-only TTC face/axis/UPM/coverage probe), `init-recipe`, `status`, and `doctor`; elevated `apply` (`--mode registry|direct`), `re-apply`, `restore` (with emergency `--reset-registry`), and `cancel-pending`. Support `--json` on `status`, `doctor`, and `inspect`; `--dry-run` on `apply`, `re-apply`, and `restore`; `build --check` for dry validation without writing `.ttc` files; and `--state-dir` / env override for **State Directory** selection.
- **Self-Describing Font Bundle Handoff:** `build` writes a directory containing compiled `.ttc` files (`msyh.ttc`, `msyhbd.ttc`, `msyhl.ttc` or partial subset) plus a **Bundle Manifest** (`bundle.json` with `schema_version`, per-file SHA-256, included weights, recipe/provenance summary, and validation warnings); elevated `apply` verifies `bundle.json` hashes before mutating Windows.
- **Build Inputs & Overrides:** Declarative TOML **Build Recipe** (`build recipe.toml`, parsed via stdlib `tomllib`) is primary for multi-font merges, paired with concise CLI shortcuts (`build --font Variable.ttf -o ./bundle` or `--regular`/`--bold`/`--light`) and `init-recipe` templates. CLI flags (`--out`, `--force`, `--ttfautohint-path`, `--allow-partial-weights`) override recipe defaults non-destructively. Relative font paths resolve against the recipe file's directory.
- **Weight-Aware TOML Recipe Schema & Routing Precedence:** Top-level `schema_version`, `[pipeline]`, `[metrics]`, and `[backfill]` (`source = "auto"` prefers verified clean stock in **State Directory** `backups/`, then verified clean WinSxS `C:\Windows\Fonts\msyh*.ttc`, refusing mutated stock unless an explicit clean path is given); weight-aware `[[layers]]` (shared/variable `file` or per-weight `weights.*`, `face`, `wght`, `scale`, `baseline_y`, optional `ui_weights`); and shared top-level `[[routing]]` rules plus `fallback = [...]` (with optional per-weight override). Rules support preset categories (`ascii`, `latin`, `cjk`, `cjk_ext`, `cjk_punct`, `fullwidth`, `kana`, `hangul`, `symbols`, `box_drawing`, `emoji`, `private_use`), Unicode script names, and explicit `ranges`; precedence is `ranges > categories/scripts`, later rule wins within the same tier, then `fallback`, then opt-in **Stock Backfill**.
