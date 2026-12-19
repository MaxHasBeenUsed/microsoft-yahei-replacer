---
status: superseded by ADR-0006
---

# Dual-Mode YaHei Replacement With Restore-First Gate and Collision Quarantine

Personal desktop replacement of `Microsoft YaHei` and `Microsoft YaHei UI` on Windows 11 faces a real trade-off between preserving WinSxS/`sfc /scannow` integrity and covering rare apps that open `C:\Windows\Fonts\msyh*.ttc` by hardcoded path, while hosts already mutated by earlier tools can contain damaged WinSxS hardlinks and surviving stock copies only as `msyh*_0.ttc`. We will support two parallel first-class **Replacement Modes**—**Registry Redirection** (side-by-side `C:\Windows\Fonts\msyh*_custom.ttc`, all English/Chinese `HKLM\...\Fonts` values, and dynamic `FontLink\SystemLink` rewrites) and **Direct Replace** (`PendingFileRenameOperations` unlink-and-swap on reboot, never in-place overwrite, no WinRE)—with no default mode and no automatic fallback, guarded by an explicit **Restore-First Gate** that refuses switching modes until **Surgical Rollback** restores the current deployment. Orphaned `msyh*_0.ttc` **Collision Copies** are moved into a **Quarantine Store** instead of deleted, WinSxS/SFC integrity is detect-and-warn only (never invoking `DISM` or `sfc`), and boot/WinRE subset fonts (`msyh_boot.ttf`, `msyhn_boot.ttf`) are ruled out of scope.

Related artifacts: [TIX-0001 map](../tix/TIX-0001-yahei-replacer-architecture/map.md), [Choose Windows replacement mechanism, WinRE avoidance, and update-recovery flow](../tix/TIX-0001-yahei-replacer-architecture/issues/03-replacement-and-update-recovery-strategy.md), and [GLOSSARY.md](../../GLOSSARY.md).

> **Superseded by [ADR-0006: Registry-Redirection-Only Replacement and GitHub Actions Verification](ADR-0006-registry-redirection-only-and-ci-verification.md):** **Registry Redirection**, **Quarantine Store**, **Surgical Rollback**, `FontCache` clear + manual reboot, and detect-and-warn WinSxS checks remain active; **Direct Replace** and **Restore-First Gate** are moved out of scope because no disposable local VM is available and GitHub-hosted runners cannot reboot mid-job.

## Considered Options

- **Registry Redirection only:** Lowest system risk and clean `sfc /scannow`, but leaves hardcoded-path loaders on stock YaHei with no supported alternative.
- **Registry Redirection default with Direct Replace opt-in fallback:** Implies a preferred default and encourages hybrid transition logic when the user wants two explicit, peer choices.
- **Direct Replace only:** Simplifies `FontLink\SystemLink` handling, but forces `sfc /scannow` divergence and `TrustedInstaller`/ACL mechanics even for users who prefer non-destructive redirection.
- **WinRE offline replacement:** Poor ergonomics for manual post-update re-apply and still fails to avoid SFC rollback or WinSxS hardlink mutation if written in place.
- **Permanent deletion of `msyh*_0.ttc`:** Removes duplicate registrations, but irreversibly destroys clean stock backups on hosts where `msyh*.ttc` was previously overwritten in place.

## Consequences

- Both deployment backends must be implemented, manifested, and tested, including a **Surgical Rollback** contract that preserves Windows Update additions and refuses to downgrade newer stock binaries.
- The **Restore-First Gate** keeps the state machine simple by forbidding mixed active states and implicit mode transitions at the cost of one extra manual `restore` command when switching modes.
- Quarantining `msyh*_0.ttc` prevents duplicate family-name collisions while keeping surviving clean stock binaries recoverable on previously mutated hosts.
- Two build-26200 runtime behaviors remain to be verified empirically before implementation (DirectWrite unregistered-file scanning and `smss.exe` `TrustedInstaller` hardlink unlink ACL semantics), tracked in [Verify build-26200 DirectWrite unregistered-file scanning and smss.exe TrustedInstaller unlink](../tix/TIX-0001-yahei-replacer-architecture/issues/07-build-26200-dwrite-and-smss-unlink-verification.md).
