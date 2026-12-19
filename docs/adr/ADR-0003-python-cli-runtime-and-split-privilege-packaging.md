---
status: accepted
---

# Pure Python CLI Runtime, uv Packaging, and Split-Privilege Boundary

Implementing both the OpenType/TrueType font pipeline (`fontTools`) and Windows 11 deployment logic (registry redirection, `FontLink\SystemLink` rewrites, `FontCache` service control, quarantine moves, and `PendingFileRenameOperations`) requires balancing low maintenance overhead, Unicode-safe Win32 operations, privilege isolation when parsing third-party fonts, and personal power-user ergonomics. We will ship a single-language pure Python `>=3.11` CLI package managed with `uv` (`pyproject.toml` + `uv.lock`, run via `uv tool install` or `uv run`), using stdlib `tomllib`, `fontTools` for font compilation, and stdlib `winreg` plus `ctypes` for Win32 calls—with no `pywin32`, no PowerShell helper scripts, and no standalone `.exe` bundler in scope. The CLI enforces a **Split-Privilege Boundary**: unprivileged `build` compiles source fonts into a standalone **Font Bundle** (warning, not hard-blocking, if invoked as Administrator); elevated `apply`, `re-apply`, and `restore` consume only an already-built **Font Bundle** (never invoking `fontTools` on raw source inputs), fail fast when non-Admin with instructions to re-run from an elevated shell or Windows 11 `sudo` (no automatic `ShellExecuteW("runas")` UAC self-elevation), support first-class `--dry-run` preview of all planned file, registry, `FontLink\SystemLink`, **Quarantine Store**, font-cache, and reboot-rename actions, and execute non-interactively otherwise for scriptability; read-only `status`/`doctor` runs unprivileged and marks Admin-only checks (such as `C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache\*` listing) as skipped/admin-required. **Direct Replace** assumes standard Administrator plus `smss.exe` `PendingFileRenameOperations` first, deferring any isolated `TrustedInstaller` token-impersonation helper unless empirical verification proves `smss.exe` cannot unlink stock `msyh*.ttc` without it. Optional `ttfautohint` (ADR-0002) uses an external bring-your-own binary discovered on `PATH` or via explicit `--ttfautohint-path`, with zero bundled native binaries or automatic downloads and a clear install hint when missing.

Related artifacts: [TIX-0001 map](../tix/TIX-0001-yahei-replacer-architecture/map.md), [Choose runtime, privilege model, and packaging format (script vs exe)](../tix/TIX-0001-yahei-replacer-architecture/issues/05-runtime-and-packaging-architecture.md), [Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink](../tix/TIX-0001-yahei-replacer-architecture/issues/07-build-26200-dwrite-and-smss-unlink-verification.md), and [GLOSSARY.md](../../GLOSSARY.md).

> **Amended by [ADR-0006: Registry-Redirection-Only Replacement and GitHub Actions Verification](ADR-0006-registry-redirection-only-and-ci-verification.md):** The **Direct Replace** `PendingFileRenameOperations` / `TrustedInstaller` token-helper contingency is removed along with **Direct Replace**.

## Considered Options

- **Hybrid Python + PowerShell helper scripts:** Uses PowerShell cmdlets for Windows operations, but splits one personal tool across two languages, two test suites, and fragile profile/quoting boundaries.
- **Compiled host (Rust/C#) calling Python `fontTools`:** Offers native Win32 bindings, but introduces an extra compiler toolchain and IPC complexity without meaningful benefit for a personal CLI.
- **Standalone `.exe` packaging (PyInstaller/Nuitka):** Avoids needing Python on the host, but slows iteration, produces ~30–60 MB binaries, and commonly triggers antivirus false positives on tools touching `HKLM` and `C:\Windows\Fonts`.
- **`pywin32` bindings instead of stdlib `winreg` + `ctypes`:** Wraps Win32 service and ACL calls, but adds a heavy native extension dependency for a small set of well-defined API calls.
- **Auto-UAC `ShellExecuteW("runas")` self-elevation or single-step elevated `build` + `apply`:** Reduces manual elevation steps, but either breaks stdout/stderr capture by spawning a separate console or parses untrusted third-party font files under Administrator privileges.
- **Upfront `TrustedInstaller` token helper or forbidding it before verification:** Either adds high-privilege token-impersonation complexity before proof it is needed or prematurely drops **Direct Replace** before testing `smss.exe` behavior on build 26200.
- **Bundled or auto-downloaded `ttfautohint` binary:** Works out of the box when hinting is enabled, but bloats the repository or adds network download, checksum, and supply-chain maintenance for an opt-in feature.

## Consequences

- One Python codebase and test suite covers both font compilation and Windows deployment, free of PowerShell profile or quoting interference.
- Targeting Python `>=3.11` via `uv` unlocks stdlib `tomllib` for declarative recipe configuration without extra parsing dependencies; `uv` provisions a matching interpreter automatically even when host `python` is 3.10.
- Raw third-party font parsing stays isolated from Administrator privileges, while elevated commands remain inspectable (`--dry-run`) and scriptable without interactive prompts.
- Empirical testing in [Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink](../tix/TIX-0001-yahei-replacer-architecture/issues/07-build-26200-dwrite-and-smss-unlink-verification.md) directly gates whether an isolated `TrustedInstaller` helper is ever added for **Direct Replace**.
- Exact CLI subcommands, flags, bundle handoff, and declarative recipe schema graduate into a dedicated follow-up decision ticket.
