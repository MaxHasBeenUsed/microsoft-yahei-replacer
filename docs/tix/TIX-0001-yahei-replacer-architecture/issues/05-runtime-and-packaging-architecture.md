---
id: TIX-0001-05
title: Choose runtime, privilege model, and packaging format (script vs exe)
labels: [wayfinder:grilling]
status: closed
assignee: user
blocked_by: [03-replacement-and-update-recovery-strategy.md, 04-font-validation-autofix-and-merge-policy.md]
parent: ../map.md
---

## Question

Given the locked replacement mechanism (registry/FontCache/elevation requirements) and font-processing toolchain (`fontTools`, etc.), what runtime and packaging architecture best fits a personal power-user workflow (e.g., Python CLI + PowerShell elevation helper, pure Python script, or bundled `.exe`)?

## Resolution

Decisions locked with the user; see [ADR-0003: Pure Python CLI Runtime, uv Packaging, and Split-Privilege Boundary](../../../adr/ADR-0003-python-cli-runtime-and-split-privilege-packaging.md) and [GLOSSARY.md](../../../../GLOSSARY.md) for the architectural record and shared vocabulary.

- **Pure Python `>=3.11` CLI Runtime:** Single-language codebase using `fontTools` for font compilation and stdlib `winreg` + `ctypes` for Win32 operations (plus stdlib `tomllib`), avoiding `pywin32`, PowerShell helper scripts, and compiled host wrappers.
- **`uv`-Managed Package (No `.exe` Bundler):** Ship as a `uv`-managed Python CLI package (`pyproject.toml` + `uv.lock`, run via `uv tool install` / `uv run`). Standalone `.exe` packaging (PyInstaller/Nuitka) is ruled out of scope for this personal tool.
- **Split-Privilege Boundary & Fail-Fast Admin Check:** Unprivileged `build` compiles source fonts into a standalone **Font Bundle** (warns, does not hard-block, if invoked as Administrator). Elevated `apply`, `re-apply`, and `restore` strictly consume an already-built **Font Bundle** (never running `fontTools` on raw inputs) and refuse cleanly when non-Admin with instructions to re-run from an elevated shell or Windows 11 `sudo` (no auto-UAC `ShellExecuteW("runas")` self-elevation). Read-only `status`/`doctor` runs unprivileged and marks Admin-only checks (such as `FontCache` directory listing) as skipped/admin-required.
- **First-Class `--dry-run` & Non-Interactive Execution:** Elevated commands (`apply`, `re-apply`, `restore`) provide `--dry-run` to preview all planned file, registry, `FontLink\SystemLink`, **Quarantine Store**, font-cache, and reboot-rename actions without mutating, and execute non-interactively otherwise for scriptability.
- **Deferred `TrustedInstaller` Helper:** **Direct Replace** assumes standard Administrator plus `smss.exe` `PendingFileRenameOperations` first; an isolated `TrustedInstaller` token helper is added only if [Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink](07-build-26200-dwrite-and-smss-unlink-verification.md) proves `smss.exe` cannot unlink stock `msyh*.ttc`.
- **External BYO `ttfautohint`:** Locate opt-in `ttfautohint` via `PATH` or explicit `--ttfautohint-path` with zero bundled binaries or auto-downloads and a clear install hint when missing.
- **Map Fog Cleared:** Graduated CLI syntax and multi-font recipe schema from `map.md` `Not yet specified` into [Define CLI command surface and multi-font recipe config schema](08-cli-and-recipe-config-schema.md).
