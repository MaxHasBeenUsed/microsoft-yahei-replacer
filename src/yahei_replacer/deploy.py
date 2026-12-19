"""Registry-Redirection deployment, recovery, Surgical Rollback, status, and doctor.

Preserves the Split-Privilege Boundary (ADR-0003): `apply`, `re-apply`, and `restore`
never import `fontTools` and consume only verified Font Bundle `.ttc` files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
from typing import Any

from yahei_replacer.constants import (
    CUSTOM_TO_STOCK,
    DEPLOYMENT_STRATEGY_REGISTRY,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_WARN_OR_DRIFT,
    LIFECYCLE_ACTIVE,
    LIFECYCLE_IDLE,
    LIFECYCLE_PENDING_REBOOT_APPLY,
    LIFECYCLE_PENDING_REBOOT_RESTORE,
    STATE_SCHEMA_VERSION,
    STOCK_TO_CUSTOM,
    WEIGHT_SPECS,
)
from yahei_replacer.errors import (
    PendingRebootError,
    PrivilegeError,
    StateCorruptionError,
    YaheiReplacerError,
)
from yahei_replacer.state import (
    BACKUPS_DIR_NAME,
    BUNDLE_DIR_NAME,
    MANIFEST_NAME,
    QUARANTINE_DIR_NAME,
    load_state,
    resolve_effective_lifecycle,
    save_state_atomic,
    sha256_file,
    state_lock,
    verify_bundle,
    verify_state_artifacts,
)
from yahei_replacer.win32 import WindowsPlatform

_COLLISION_RE = re.compile(r"^(msyh|msyhbd|msyhl)_\d+\.ttc$", re.IGNORECASE)
_SYMLINK_FILE_RE = re.compile(r"^(msyh(?:bd|l)?)(?:_\d+|_custom)?\.ttc$", re.IGNORECASE)
_STOCK_FILES_LOWER = {spec.stock_file.lower() for spec in WEIGHT_SPECS.values()}
_CUSTOM_FILES_LOWER = {spec.custom_file.lower() for spec in WEIGHT_SPECS.values()}


@dataclass
class DeployResult:
    """Outcome of apply, re-apply, or restore."""

    operation: str
    dry_run: bool
    lifecycle: str
    planned_actions: list[str] = field(default_factory=list)
    executed_actions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    pending_reboot: bool = False


@dataclass
class StatusReport:
    """Fast summary returned by `status`."""

    state_dir: str
    lifecycle: str
    raw_lifecycle: str
    strategy: str
    pending_reboot: bool
    bundle_sha256: str | None
    included_weights: list[str]
    drift_count: int
    warnings: list[str]
    exit_code: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_dir": self.state_dir,
            "lifecycle": self.lifecycle,
            "raw_lifecycle": self.raw_lifecycle,
            "strategy": self.strategy,
            "pending_reboot": self.pending_reboot,
            "bundle_sha256": self.bundle_sha256,
            "included_weights": self.included_weights,
            "drift_count": self.drift_count,
            "warnings": self.warnings,
            "exit_code": self.exit_code,
        }


@dataclass
class DoctorReport:
    """Deep audit returned by `doctor`."""

    state_dir: str
    lifecycle: str
    pending_reboot: bool
    admin: bool
    checks: dict[str, Any]
    warnings: list[str]
    errors: list[str]
    exit_code: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_dir": self.state_dir,
            "lifecycle": self.lifecycle,
            "pending_reboot": self.pending_reboot,
            "admin": self.admin,
            "checks": self.checks,
            "warnings": self.warnings,
            "errors": self.errors,
            "exit_code": self.exit_code,
        }


def _require_admin(platform: WindowsPlatform, operation: str, dry_run: bool) -> None:
    if dry_run:
        return
    if not platform.is_admin():
        raise PrivilegeError(
            f"`{operation}` requires Administrator privileges. "
            "Re-run from an elevated terminal or use Windows 11 `sudo` "
            "(or pass --dry-run to preview actions)."
        )


def _match_weight_for_reg_entry(reg_name: str, reg_value: str) -> str | None:
    name_l = reg_name.lower()
    val_l = Path(reg_value).name.lower()
    if "bold" in name_l or val_l.startswith("msyhbd"):
        return "bold"
    if "light" in name_l or val_l.startswith("msyhl"):
        return "light"
    if "yahei" in name_l or "雅黑" in reg_name or val_l.startswith("msyh"):
        return "regular"
    return None


def _rewrite_system_link_line(line: str, active_weights: set[str]) -> str | None:
    parts = line.split(",", 1)
    if len(parts) < 2:
        return None
    filename = parts[0].strip()
    rest = parts[1]
    fname_l = filename.lower()

    m = _SYMLINK_FILE_RE.match(fname_l)
    if not m:
        return None
    stem = m.group(1)
    stock_name = f"{stem}.ttc"
    if stock_name not in STOCK_TO_CUSTOM:
        return None

    weight_key = {
        "msyh.ttc": "regular",
        "msyhbd.ttc": "bold",
        "msyhl.ttc": "light",
    }[stock_name]
    if weight_key not in active_weights:
        return None

    custom_name = STOCK_TO_CUSTOM[stock_name]
    target = f"{custom_name},{rest}"
    return target if target != line else None


def _revert_system_link_line_to_stock(line: str) -> str | None:
    parts = line.split(",", 1)
    if len(parts) < 2:
        return None
    fname_l = parts[0].strip().lower()
    if fname_l not in CUSTOM_TO_STOCK:
        return None
    stock_name = CUSTOM_TO_STOCK[fname_l]
    return f"{stock_name},{parts[1]}"


def _find_collision_copies(platform: WindowsPlatform) -> list[Path]:
    if not platform.fonts_dir.exists():
        return []
    found: list[Path] = []
    for item in sorted(platform.fonts_dir.iterdir()):
        if not item.is_file():
            continue
        name_l = item.name.lower()
        if name_l in _STOCK_FILES_LOWER or name_l in _CUSTOM_FILES_LOWER:
            continue
        if not _COLLISION_RE.match(name_l):
            continue
        links = platform.get_hardlinks(item)
        if any("winsxs" in lnk.lower() for lnk in links):
            continue
        found.append(item)
    return found


def _bundle_digest(files: list[dict[str, Any]]) -> str:
    joined = "|".join(
        f"{f['filename']}:{f['sha256']}" for f in sorted(files, key=lambda x: x["filename"])
    )
    import hashlib

    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _detect_registry_drift(
    state: dict[str, Any],
    platform: WindowsPlatform,
    *,
    pending_reboot: bool = False,
) -> list[str]:
    drift: list[str] = []
    bundle_info = state.get("bundle") or {}
    included = set(bundle_info.get("included_weights") or [])
    hklm_fonts = platform.read_hklm_fonts()
    for w in included:
        spec = WEIGHT_SPECS[w]
        custom_l = spec.custom_file.lower()
        for key_name, val in hklm_fonts.items():
            if _match_weight_for_reg_entry(key_name, val) == w:
                if Path(val).name.lower() != custom_l:
                    drift.append(
                        f"HKLM Fonts '{key_name}' points to '{val}' (expected '{spec.custom_file}')"
                    )
        if spec.en_reg_key not in hklm_fonts:
            drift.append(f"HKLM Fonts missing '{spec.en_reg_key}'")
        if not (platform.fonts_dir / spec.custom_file).exists():
            drift.append(f"Missing custom font file {platform.fonts_dir / spec.custom_file}")

    deferred_collisions: set[str] = set()
    if pending_reboot:
        deferred_collisions = {
            str(r.get("original_name", "")).lower()
            for r in (state.get("quarantine") or [])
            if not r.get("restored") and r.get("delete_deferred_to_reboot")
        }

    for item in _find_collision_copies(platform):
        if item.name.lower() in deferred_collisions:
            continue
        drift.append(f"Collision Copy present in Fonts directory: {item.name}")

    sys_link = platform.read_system_link()
    for name, lines in sys_link.items():
        for line in lines:
            rewritten = _rewrite_system_link_line(line, included)
            if rewritten is not None:
                drift.append(f"FontLink\\SystemLink '{name}' has unredirected line: {line}")
    return drift


def _execute_redirection(
    *,
    bundle_dir: Path,
    manifest: dict[str, Any],
    state_dir: Path,
    platform: WindowsPlatform,
    existing_state: dict[str, Any] | None,
    operation: str,
    dry_run: bool,
    is_reapply: bool,
) -> DeployResult:
    included_weights = list(manifest["included_weights"])
    active_weight_set = set(included_weights)
    files_meta = list(manifest["files"])
    planned: list[str] = []
    executed: list[str] = []
    warnings: list[str] = []

    current_hklm = platform.read_hklm_fonts()
    current_hkcu = platform.read_hkcu_fonts()
    current_syslink = platform.read_system_link()
    collisions = _find_collision_copies(platform)

    if current_hkcu:
        warnings.append(
            f"Per-user HKCU shadowing detected ({len(current_hkcu)} YaHei entry/entries); "
            "may override HKLM redirection for this user."
        )

    for col in collisions:
        planned.append(f"Quarantine Collision Copy: {col} -> {state_dir / QUARANTINE_DIR_NAME / col.name}")

    for entry in files_meta:
        src = bundle_dir / entry["filename"]
        dst = platform.fonts_dir / entry["custom_filename"]
        if not is_reapply:
            planned.append(f"Persist bundle file: {src} -> {state_dir / BUNDLE_DIR_NAME / entry['filename']}")
        planned.append(f"Install side-by-side font: {dst}")

    target_hklm_updates: dict[str, str] = {}
    for reg_name, reg_val in current_hklm.items():
        matched_w = _match_weight_for_reg_entry(reg_name, reg_val)
        if matched_w in active_weight_set:
            custom_name = WEIGHT_SPECS[matched_w].custom_file
            if reg_val != custom_name:
                target_hklm_updates[reg_name] = custom_name
                planned.append(f"Redirect HKLM Fonts '{reg_name}': '{reg_val}' -> '{custom_name}'")

    for w in included_weights:
        spec = WEIGHT_SPECS[w]
        if current_hklm.get(spec.en_reg_key) != spec.custom_file:
            target_hklm_updates[spec.en_reg_key] = spec.custom_file
            if spec.en_reg_key not in current_hklm:
                planned.append(f"Set HKLM Fonts '{spec.en_reg_key}' = '{spec.custom_file}'")

    syslink_updates: dict[str, list[str]] = {}
    syslink_diffs: dict[str, list[dict[str, str]]] = {}
    for name, lines in current_syslink.items():
        new_lines: list[str] = []
        diffs: list[dict[str, str]] = []
        changed = False
        for line in lines:
            rewritten = _rewrite_system_link_line(line, active_weight_set)
            if rewritten is not None:
                new_lines.append(rewritten)
                diffs.append({"original_line": line, "custom_line": rewritten})
                changed = True
            else:
                new_lines.append(line)
        if changed:
            syslink_updates[name] = new_lines
            syslink_diffs[name] = diffs
            planned.append(f"Redirect FontLink\\SystemLink '{name}' ({len(diffs)} line(s))")

    planned.append("Stop FontCache, clear FNTCACHE.DAT and FontCache\\*, restart FontCache, broadcast WM_FONTCHANGE")

    if dry_run:
        return DeployResult(
            operation=operation,
            dry_run=True,
            lifecycle=LIFECYCLE_PENDING_REBOOT_APPLY,
            planned_actions=planned,
            warnings=warnings,
            pending_reboot=True,
        )

    # Preserve original baseline when already tracking an active deployment.
    effective_prev, _ = resolve_effective_lifecycle(
        existing_state, platform.get_boot_session_id()
    )
    if existing_state is not None and effective_prev != LIFECYCLE_IDLE:
        baseline = existing_state.get("baseline") or {"hklm_fonts": dict(current_hklm)}
        quarantine_records = list(existing_state.get("quarantine") or [])
        prev_syslink_diffs: dict[str, list[dict[str, str]]] = {
            k: list(v) for k, v in (existing_state.get("system_link_diffs") or {}).items()
        }
        backups = list(existing_state.get("backups") or [])
    else:
        baseline = {"hklm_fonts": dict(current_hklm)}
        quarantine_records = list((existing_state or {}).get("quarantine") or [])
        prev_syslink_diffs = {}
        backups = list((existing_state or {}).get("backups") or [])

    baseline_values_lower = {
        Path(v).name.lower() for v in (baseline.get("hklm_fonts") or {}).values()
    }

    # Ensure State Directory subdirectories exist.
    quarantine_dir = state_dir / QUARANTINE_DIR_NAME
    persisted_bundle_dir = state_dir / BUNDLE_DIR_NAME
    backups_dir = state_dir / BACKUPS_DIR_NAME
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    persisted_bundle_dir.mkdir(parents=True, exist_ok=True)
    backups_dir.mkdir(parents=True, exist_ok=True)

    # 1. Quarantine Collision Copies.
    for col in collisions:
        digest = sha256_file(col)
        dst = quarantine_dir / col.name
        if dst.exists() and sha256_file(dst).lower() == digest.lower():
            pass  # Reuse identical quarantined copy from prior interrupted run.
        else:
            if dst.exists():
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                candidate = quarantine_dir / f"{col.stem}_{stamp}{col.suffix}"
                counter = 1
                while candidate.exists():
                    candidate = quarantine_dir / f"{col.stem}_{stamp}_{counter}{col.suffix}"
                    counter += 1
                dst = candidate
            shutil.copy2(col, dst)

        referenced = col.name.lower() in baseline_values_lower
        now_utc = datetime.now(timezone.utc).isoformat()
        try:
            col.unlink()
            delete_deferred = False
            executed.append(f"Quarantined {col.name} -> {dst.name} (baseline_ref={referenced})")
        except OSError as exc:
            if platform.schedule_delete_on_reboot(col):
                delete_deferred = True
                executed.append(
                    f"Quarantined {col.name} -> {dst.name} (baseline_ref={referenced}; "
                    "locked in use, scheduled removal on reboot)"
                )
            else:
                delete_deferred = False
                warnings.append(
                    f"Copied {col.name} to quarantine ({dst.name}), but could not delete "
                    f"or schedule reboot removal of {col}: {exc}"
                )

        existing_rec = next(
            (
                rec
                for rec in quarantine_records
                if not rec.get("restored")
                and str(rec.get("original_name", "")).lower() == col.name.lower()
                and str(rec.get("sha256", "")).lower() == digest.lower()
            ),
            None,
        )
        if existing_rec is not None:
            existing_rec["quarantined_name"] = dst.name
            existing_rec["delete_deferred_to_reboot"] = delete_deferred
            existing_rec["quarantined_utc"] = now_utc
        else:
            quarantine_records.append(
                {
                    "original_name": col.name,
                    "quarantined_name": dst.name,
                    "sha256": digest,
                    "referenced_by_baseline": referenced,
                    "restored": False,
                    "delete_deferred_to_reboot": delete_deferred,
                    "quarantined_utc": now_utc,
                }
            )

    # 2. Persist bundle (on apply) and copy side-by-side custom TTCs.
    if not is_reapply:
        shutil.copy2(bundle_dir / "bundle.json", persisted_bundle_dir / "bundle.json")
        for entry in files_meta:
            src = bundle_dir / entry["filename"]
            shutil.copy2(src, persisted_bundle_dir / entry["filename"])
        executed.append(f"Persisted verified bundle to {persisted_bundle_dir}")

    platform.fonts_dir.mkdir(parents=True, exist_ok=True)
    for entry in files_meta:
        src = (persisted_bundle_dir if not is_reapply else bundle_dir) / entry["filename"]
        dst = platform.fonts_dir / entry["custom_filename"]
        if dst.exists() and sha256_file(dst).lower() == str(entry["sha256"]).lower():
            executed.append(f"Verified existing {dst} (unchanged)")
            continue
        try:
            shutil.copy2(src, dst)
            executed.append(f"Copied {entry['filename']} -> {dst}")
        except OSError as exc:
            pending_dst = dst.with_name(f"{dst.name}.pending")
            shutil.copy2(src, pending_dst)
            if platform.schedule_replace_on_reboot(pending_dst, dst):
                executed.append(
                    f"Staged {entry['filename']} -> {pending_dst.name} "
                    f"(locked {dst.name} scheduled for replacement on reboot)"
                )
            else:
                pending_dst.unlink(missing_ok=True)
                raise YaheiReplacerError(
                    f"Could not write {dst} or schedule replacement on reboot: {exc}"
                ) from exc

    # 3. Redirect HKLM\...\Fonts.
    for reg_name, custom_val in target_hklm_updates.items():
        platform.set_hklm_font_value(reg_name, custom_val)
        executed.append(f"Set HKLM Fonts '{reg_name}' = '{custom_val}'")

    # 4. Redirect FontLink\SystemLink lines dynamically and merge diff log.
    for name, new_lines in syslink_updates.items():
        platform.set_system_link_value(name, new_lines)
        existing_pairs = {
            (d["original_line"], d["custom_line"]) for d in prev_syslink_diffs.get(name, [])
        }
        merged_diffs = list(prev_syslink_diffs.get(name, []))
        for diff in syslink_diffs[name]:
            pair = (diff["original_line"], diff["custom_line"])
            if pair not in existing_pairs:
                merged_diffs.append(diff)
                existing_pairs.add(pair)
        prev_syslink_diffs[name] = merged_diffs
        executed.append(f"Updated FontLink\\SystemLink '{name}'")

    # 5. Clear font caches & broadcast WM_FONTCHANGE.
    cache_actions = platform.clear_font_caches()
    executed.extend(cache_actions)

    # 6. Atomically persist Deployment Manifest.
    boot_id = platform.get_boot_session_id()
    new_state: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSION,
        "strategy": DEPLOYMENT_STRATEGY_REGISTRY,
        "lifecycle": LIFECYCLE_PENDING_REBOOT_APPLY,
        "pending_boot_session_id": boot_id,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "os_version": platform.get_os_version(),
        "bundle": {
            "included_weights": included_weights,
            "digest_sha256": _bundle_digest(files_meta),
            "files": files_meta,
        },
        "baseline": baseline,
        "modified_hklm_keys": sorted(
            set((existing_state or {}).get("modified_hklm_keys") or [])
            | set(target_hklm_updates.keys())
        ),
        "system_link_diffs": prev_syslink_diffs,
        "quarantine": quarantine_records,
        "backups": backups,
    }
    save_state_atomic(state_dir, new_state)
    executed.append(f"Saved {state_dir / MANIFEST_NAME} (lifecycle=pending_reboot_apply)")

    return DeployResult(
        operation=operation,
        dry_run=False,
        lifecycle=LIFECYCLE_PENDING_REBOOT_APPLY,
        planned_actions=planned,
        executed_actions=executed,
        warnings=warnings,
        pending_reboot=True,
    )


def apply_bundle(
    bundle_dir: Path,
    state_dir: Path,
    platform: WindowsPlatform,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> DeployResult:
    """Deploy a verified Font Bundle using Registry Redirection."""
    _require_admin(platform, "apply", dry_run)
    manifest = verify_bundle(bundle_dir)

    if dry_run:
        existing_state = load_state(state_dir)
        _, pending = resolve_effective_lifecycle(
            existing_state, platform.get_boot_session_id()
        )
        if pending and not force:
            raise PendingRebootError(
                "A Pending Reboot Window is active. Reboot Windows first or pass --force."
            )
        return _execute_redirection(
            bundle_dir=bundle_dir.resolve(),
            manifest=manifest,
            state_dir=state_dir,
            platform=platform,
            existing_state=existing_state,
            operation="apply",
            dry_run=True,
            is_reapply=False,
        )

    with state_lock(state_dir):
        existing_state = load_state(state_dir)
        _, pending = resolve_effective_lifecycle(
            existing_state, platform.get_boot_session_id()
        )
        if pending and not force:
            raise PendingRebootError(
                "A Pending Reboot Window is active. Reboot Windows first or pass --force."
            )
        return _execute_redirection(
            bundle_dir=bundle_dir.resolve(),
            manifest=manifest,
            state_dir=state_dir,
            platform=platform,
            existing_state=existing_state,
            operation="apply",
            dry_run=False,
            is_reapply=False,
        )


def reapply_deployment(
    state_dir: Path,
    platform: WindowsPlatform,
    *,
    dry_run: bool = False,
    force: bool = False,
) -> DeployResult:
    """Re-apply the persisted Font Bundle after Windows Update Font Drift."""
    _require_admin(platform, "re-apply", dry_run)

    def _run() -> DeployResult:
        existing_state = load_state(state_dir)
        if existing_state is None:
            raise StateCorruptionError(
                f"No state manifest found in {state_dir}. Run `yahei-replacer apply <bundle>` first."
            )
        effective, pending = resolve_effective_lifecycle(
            existing_state, platform.get_boot_session_id()
        )
        if pending and not force:
            raise PendingRebootError(
                "A Pending Reboot Window is active. Reboot Windows first or pass --force."
            )
        if effective == LIFECYCLE_IDLE:
            raise StateCorruptionError(
                "Deployment lifecycle is idle; no persisted bundle to re-apply. "
                "Run `yahei-replacer apply <bundle>` instead."
            )
        artifact_errors = verify_state_artifacts(state_dir, existing_state)
        if artifact_errors:
            raise StateCorruptionError(
                "Persisted state integrity check failed: " + "; ".join(artifact_errors)
            )
        bundle_dir = state_dir / BUNDLE_DIR_NAME
        manifest = verify_bundle(bundle_dir)
        return _execute_redirection(
            bundle_dir=bundle_dir,
            manifest=manifest,
            state_dir=state_dir,
            platform=platform,
            existing_state=existing_state,
            operation="re-apply",
            dry_run=dry_run,
            is_reapply=True,
        )

    if dry_run:
        return _run()
    with state_lock(state_dir):
        return _run()


def _emergency_reset_registry(
    state_dir: Path, platform: WindowsPlatform, dry_run: bool
) -> DeployResult:
    stock_reg = platform.fonts_dir / WEIGHT_SPECS["regular"].stock_file
    if not stock_reg.exists():
        raise YaheiReplacerError(
            f"Stock font {stock_reg} missing; refusing emergency --reset-registry. "
            "Run `DISM /Online /Cleanup-Image /RestoreHealth` and `sfc /scannow` first."
        )

    planned: list[str] = []
    executed: list[str] = []
    warnings: list[str] = []

    current_hklm = platform.read_hklm_fonts()
    hklm_resets: dict[str, str] = {}
    for name, val in current_hklm.items():
        fname_l = Path(val).name.lower()
        if fname_l in CUSTOM_TO_STOCK:
            target = CUSTOM_TO_STOCK[fname_l]
            hklm_resets[name] = target
            planned.append(f"Reset HKLM Fonts '{name}': '{val}' -> '{target}'")

    current_syslink = platform.read_system_link()
    syslink_resets: dict[str, list[str]] = {}
    for name, lines in current_syslink.items():
        changed = False
        new_lines: list[str] = []
        for line in lines:
            reverted = _revert_system_link_line_to_stock(line)
            if reverted is not None:
                new_lines.append(reverted)
                changed = True
            else:
                new_lines.append(line)
        if changed:
            syslink_resets[name] = new_lines
            planned.append(f"Reset FontLink\\SystemLink '{name}'")

    custom_files = [
        platform.fonts_dir / spec.custom_file
        for spec in WEIGHT_SPECS.values()
        if (platform.fonts_dir / spec.custom_file).exists()
    ]
    for cf in custom_files:
        planned.append(f"Remove custom font file: {cf}")
    planned.append("Clear font caches and broadcast WM_FONTCHANGE")

    if dry_run:
        return DeployResult(
            operation="restore --reset-registry",
            dry_run=True,
            lifecycle=LIFECYCLE_PENDING_REBOOT_RESTORE,
            planned_actions=planned,
            warnings=warnings,
            pending_reboot=True,
        )

    manifest_path = state_dir / MANIFEST_NAME
    if manifest_path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        backup_manifest = state_dir / f"{MANIFEST_NAME}.corrupt.{stamp}"
        shutil.copy2(manifest_path, backup_manifest)
        warnings.append(f"Backed up previous manifest to {backup_manifest}")

    for name, target in hklm_resets.items():
        platform.set_hklm_font_value(name, target)
        executed.append(f"Reset HKLM Fonts '{name}' = '{target}'")

    for name, new_lines in syslink_resets.items():
        platform.set_system_link_value(name, new_lines)
        executed.append(f"Reset FontLink\\SystemLink '{name}'")

    for cf in custom_files:
        try:
            cf.unlink()
            executed.append(f"Deleted {cf}")
        except OSError as exc:
            if platform.schedule_delete_on_reboot(cf):
                executed.append(f"Scheduled locked custom font for removal on reboot: {cf}")
            else:
                warnings.append(f"Could not delete {cf} (likely locked until reboot): {exc}")
    for spec in WEIGHT_SPECS.values():
        (platform.fonts_dir / f"{spec.custom_file}.pending").unlink(missing_ok=True)

    executed.extend(platform.clear_font_caches())

    new_state: dict[str, Any] = {
        "schema_version": STATE_SCHEMA_VERSION,
        "strategy": DEPLOYMENT_STRATEGY_REGISTRY,
        "lifecycle": LIFECYCLE_PENDING_REBOOT_RESTORE,
        "pending_boot_session_id": platform.get_boot_session_id(),
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "os_version": platform.get_os_version(),
        "bundle": None,
        "baseline": None,
        "modified_hklm_keys": [],
        "system_link_diffs": {},
        "quarantine": [],
        "backups": [],
    }
    save_state_atomic(state_dir, new_state)
    executed.append(f"Saved clean reset manifest to {manifest_path}")

    return DeployResult(
        operation="restore --reset-registry",
        dry_run=False,
        lifecycle=LIFECYCLE_PENDING_REBOOT_RESTORE,
        planned_actions=planned,
        executed_actions=executed,
        warnings=warnings,
        pending_reboot=True,
    )


def restore_deployment(
    state_dir: Path,
    platform: WindowsPlatform,
    *,
    dry_run: bool = False,
    force: bool = False,
    reset_registry: bool = False,
) -> DeployResult:
    """Perform Surgical Rollback (or emergency --reset-registry)."""
    _require_admin(platform, "restore", dry_run)

    if reset_registry:
        if dry_run:
            return _emergency_reset_registry(state_dir, platform, True)
        with state_lock(state_dir):
            return _emergency_reset_registry(state_dir, platform, False)

    def _run() -> DeployResult:
        state = load_state(state_dir)
        if state is None:
            raise StateCorruptionError(
                f"No state manifest found in {state_dir}. "
                "If custom font redirection exists without a manifest, use `restore --reset-registry`."
            )
        effective, pending = resolve_effective_lifecycle(
            state, platform.get_boot_session_id()
        )
        if pending and not force:
            raise PendingRebootError(
                "A Pending Reboot Window is active. Reboot Windows first or pass --force."
            )
        if effective == LIFECYCLE_IDLE:
            return DeployResult(
                operation="restore",
                dry_run=dry_run,
                lifecycle=LIFECYCLE_IDLE,
                warnings=["Deployment is already idle; nothing to restore."],
                pending_reboot=False,
            )

        artifact_errors = verify_state_artifacts(state_dir, state)
        if artifact_errors:
            raise StateCorruptionError(
                "State integrity verification failed: " + "; ".join(artifact_errors)
            )

        planned: list[str] = []
        executed: list[str] = []
        warnings: list[str] = []

        baseline_hklm: dict[str, str] = (state.get("baseline") or {}).get("hklm_fonts") or {}
        modified_keys: list[str] = list(state.get("modified_hklm_keys") or [])
        current_hklm = platform.read_hklm_fonts()
        quarantine_records: list[dict[str, Any]] = list(state.get("quarantine") or [])
        syslink_diffs: dict[str, list[dict[str, str]]] = state.get("system_link_diffs") or {}

        # Plan Collision Copy restoration (only baseline-referenced entries).
        quarantine_dir = state_dir / QUARANTINE_DIR_NAME
        q_to_restore: list[dict[str, Any]] = []
        for rec in quarantine_records:
            if rec.get("restored"):
                continue
            if not rec.get("referenced_by_baseline"):
                planned.append(
                    f"Keep unregistered orphan Collision Copy in quarantine: {rec['quarantined_name']}"
                )
                continue
            q_path = quarantine_dir / str(rec["quarantined_name"])
            if not q_path.exists():
                warnings.append(f"Quarantined file missing: {q_path}")
                continue
            if sha256_file(q_path).lower() != str(rec["sha256"]).lower():
                raise StateCorruptionError(
                    f"Quarantined Collision Copy SHA-256 mismatch: {q_path}"
                )
            q_to_restore.append(rec)
            planned.append(
                f"Restore baseline-referenced Collision Copy: {q_path.name} -> {platform.fonts_dir / rec['original_name']}"
            )

        # Plan HKLM Fonts rollback (only tool-modified keys).
        hklm_restore: dict[str, str | None] = {}
        for key_name in modified_keys:
            if key_name in baseline_hklm:
                if current_hklm.get(key_name) != baseline_hklm[key_name]:
                    hklm_restore[key_name] = baseline_hklm[key_name]
                    planned.append(
                        f"Restore HKLM Fonts '{key_name}' -> '{baseline_hklm[key_name]}'"
                    )
            elif key_name in current_hklm:
                # Key was created by tool; delete only if it still points to custom file.
                if Path(current_hklm[key_name]).name.lower() in _CUSTOM_FILES_LOWER:
                    hklm_restore[key_name] = None
                    planned.append(f"Delete tool-added HKLM Fonts '{key_name}'")

        # Plan line-level FontLink\SystemLink rollback (never recreate deleted keys).
        syslink_restore: dict[str, list[str]] = {}
        for name, diffs in syslink_diffs.items():
            cur_lines = platform.read_single_system_link(name)
            if cur_lines is None:
                warnings.append(
                    f"FontLink\\SystemLink '{name}' was removed externally; leaving deleted."
                )
                continue
            replace_map = {d["custom_line"]: d["original_line"] for d in diffs}
            new_lines = [replace_map.get(line, line) for line in cur_lines]
            if new_lines != cur_lines:
                syslink_restore[name] = new_lines
                planned.append(f"Line-level revert FontLink\\SystemLink '{name}'")

        custom_files = [
            platform.fonts_dir / spec.custom_file
            for spec in WEIGHT_SPECS.values()
            if (platform.fonts_dir / spec.custom_file).exists()
        ]
        for cf in custom_files:
            planned.append(f"Delete custom font file: {cf}")

        bundle_dir = state_dir / BUNDLE_DIR_NAME
        if bundle_dir.exists():
            planned.append(f"Clear persisted active bundle directory: {bundle_dir}")
        planned.append("Clear font caches and broadcast WM_FONTCHANGE")

        if dry_run:
            return DeployResult(
                operation="restore",
                dry_run=True,
                lifecycle=LIFECYCLE_PENDING_REBOOT_RESTORE,
                planned_actions=planned,
                warnings=warnings,
                pending_reboot=True,
            )

        # Execute Surgical Rollback.
        for rec in q_to_restore:
            src = quarantine_dir / str(rec["quarantined_name"])
            dst = platform.fonts_dir / str(rec["original_name"])
            if dst.exists() and sha256_file(dst).lower() == str(rec["sha256"]).lower():
                if rec.get("delete_deferred_to_reboot"):
                    warnings.append(
                        f"{dst} already matches baseline copy, but had a pending reboot delete queued; "
                        "verify after reboot."
                    )
                executed.append(f"Verified existing baseline {dst} (unchanged)")
            else:
                shutil.copy2(src, dst)
                executed.append(f"Restored {src.name} -> {dst}")
            rec["restored"] = True

        for key_name, target_val in hklm_restore.items():
            if target_val is None:
                platform.delete_hklm_font_value(key_name)
                executed.append(f"Deleted HKLM Fonts '{key_name}'")
            else:
                platform.set_hklm_font_value(key_name, target_val)
                executed.append(f"Restored HKLM Fonts '{key_name}' = '{target_val}'")

        for name, new_lines in syslink_restore.items():
            platform.set_system_link_value(name, new_lines)
            executed.append(f"Reverted FontLink\\SystemLink '{name}'")

        for cf in custom_files:
            try:
                cf.unlink()
                executed.append(f"Deleted {cf}")
            except OSError as exc:
                if platform.schedule_delete_on_reboot(cf):
                    executed.append(f"Scheduled locked custom font for removal on reboot: {cf}")
                else:
                    warnings.append(
                        f"Could not delete {cf} (likely locked until reboot): {exc}"
                    )
        for spec in WEIGHT_SPECS.values():
            (platform.fonts_dir / f"{spec.custom_file}.pending").unlink(missing_ok=True)

        executed.extend(platform.clear_font_caches())

        if bundle_dir.exists():
            shutil.rmtree(bundle_dir)
            executed.append(f"Cleared {bundle_dir}")

        updated_state: dict[str, Any] = {
            "schema_version": STATE_SCHEMA_VERSION,
            "strategy": DEPLOYMENT_STRATEGY_REGISTRY,
            "lifecycle": LIFECYCLE_PENDING_REBOOT_RESTORE,
            "pending_boot_session_id": platform.get_boot_session_id(),
            "updated_utc": datetime.now(timezone.utc).isoformat(),
            "os_version": platform.get_os_version(),
            "bundle": None,
            "baseline": None,
            "modified_hklm_keys": [],
            "system_link_diffs": {},
            "quarantine": quarantine_records,
            "backups": list(state.get("backups") or []),
        }
        save_state_atomic(state_dir, updated_state)
        executed.append(f"Saved {state_dir / MANIFEST_NAME} (lifecycle=pending_reboot_restore)")

        return DeployResult(
            operation="restore",
            dry_run=False,
            lifecycle=LIFECYCLE_PENDING_REBOOT_RESTORE,
            planned_actions=planned,
            executed_actions=executed,
            warnings=warnings,
            pending_reboot=True,
        )

    if dry_run:
        return _run()
    with state_lock(state_dir):
        return _run()


def get_status(state_dir: Path, platform: WindowsPlatform) -> StatusReport:
    """Fast unprivileged summary of deployment lifecycle and drift."""
    warnings: list[str] = []
    try:
        state = load_state(state_dir)
    except StateCorruptionError as exc:
        return StatusReport(
            state_dir=str(state_dir),
            lifecycle="corrupt",
            raw_lifecycle="corrupt",
            strategy="unknown",
            pending_reboot=False,
            bundle_sha256=None,
            included_weights=[],
            drift_count=0,
            warnings=[str(exc)],
            exit_code=EXIT_ERROR,
        )

    boot_id = platform.get_boot_session_id()
    effective, pending = resolve_effective_lifecycle(state, boot_id)
    if state is None:
        return StatusReport(
            state_dir=str(state_dir),
            lifecycle=LIFECYCLE_IDLE,
            raw_lifecycle=LIFECYCLE_IDLE,
            strategy="none",
            pending_reboot=False,
            bundle_sha256=None,
            included_weights=[],
            drift_count=0,
            warnings=[],
            exit_code=EXIT_OK,
        )

    raw_lifecycle = str(state.get("lifecycle", LIFECYCLE_IDLE))
    bundle = state.get("bundle") or {}
    included = list(bundle.get("included_weights") or [])
    digest = bundle.get("digest_sha256")
    drift_count = 0

    if effective in (LIFECYCLE_ACTIVE, LIFECYCLE_PENDING_REBOOT_APPLY):
        drift = _detect_registry_drift(state, platform, pending_reboot=pending)
        drift_count = len(drift)
        warnings.extend(drift)

    if pending:
        warnings.append(
            f"Pending Reboot Window active ({raw_lifecycle}); reboot Windows to complete transition."
        )

    exit_code = EXIT_WARN_OR_DRIFT if (pending or drift_count > 0) else EXIT_OK
    return StatusReport(
        state_dir=str(state_dir),
        lifecycle=effective,
        raw_lifecycle=raw_lifecycle,
        strategy=str(state.get("strategy", DEPLOYMENT_STRATEGY_REGISTRY)),
        pending_reboot=pending,
        bundle_sha256=digest,
        included_weights=included,
        drift_count=drift_count,
        warnings=warnings,
        exit_code=exit_code,
    )


def run_doctor(state_dir: Path, platform: WindowsPlatform) -> DoctorReport:
    """Deep audit of registry, FontLink, WinSxS stock integrity, FontCache, state, and DirectWrite."""
    warnings: list[str] = []
    errors: list[str] = []
    checks: dict[str, Any] = {}
    is_admin = platform.is_admin()

    # 1. State Directory & manifest verification.
    state: dict[str, Any] | None = None
    try:
        state = load_state(state_dir)
    except StateCorruptionError as exc:
        errors.append(str(exc))
        checks["state"] = {"status": "corrupt", "error": str(exc)}

    boot_id = platform.get_boot_session_id()
    effective, pending = resolve_effective_lifecycle(state, boot_id)
    if state is not None:
        artifact_errors = verify_state_artifacts(state_dir, state)
        if artifact_errors:
            errors.extend(artifact_errors)
        checks["state"] = {
            "status": "error" if artifact_errors else "ok",
            "lifecycle": effective,
            "raw_lifecycle": state.get("lifecycle"),
            "pending_reboot": pending,
            "artifact_errors": artifact_errors,
        }
    elif "state" not in checks:
        checks["state"] = {"status": "ok", "lifecycle": LIFECYCLE_IDLE, "pending_reboot": False}

    if pending:
        warnings.append(
            f"Pending Reboot Window active ({effective}); reboot Windows to finish applying font cache changes."
        )

    # 2. HKLM / HKCU Fonts audit.
    hklm_fonts = platform.read_hklm_fonts()
    hkcu_fonts = platform.read_hkcu_fonts()
    checks["hklm_fonts"] = hklm_fonts
    checks["hkcu_fonts"] = hkcu_fonts
    if hkcu_fonts:
        warnings.append(
            f"Per-user HKCU shadowing detected: {sorted(hkcu_fonts.keys())}"
        )

    # 3. FontLink\SystemLink audit.
    sys_link = platform.read_system_link()
    checks["system_link"] = {
        "count": len(sys_link),
        "sample_keys": sorted(sys_link.keys())[:10],
    }

    # 4. Active drift check.
    if state is not None and effective in (LIFECYCLE_ACTIVE, LIFECYCLE_PENDING_REBOOT_APPLY):
        drift = _detect_registry_drift(state, platform, pending_reboot=pending)
        checks["drift"] = drift
        warnings.extend(drift)
    else:
        checks["drift"] = []

    # 5. Stock C:\Windows\Fonts\msyh* WinSxS hardlink & metadata check (detect-and-warn only).
    from yahei_replacer.font_pipeline import is_clean_stock_yahei

    disk_entries: list[dict[str, Any]] = []
    for spec in WEIGHT_SPECS.values():
        p = platform.fonts_dir / spec.stock_file
        if not p.exists():
            warnings.append(
                f"Stock font missing: {p}. Consider `DISM /Online /Cleanup-Image /RestoreHealth` and `sfc /scannow`."
            )
            disk_entries.append({"file": spec.stock_file, "exists": False})
            continue
        links = platform.get_hardlinks(p)
        winsxs_linked = any("winsxs" in lnk.lower() for lnk in links)
        clean, reason = is_clean_stock_yahei(p, is_winsxs_hardlinked=winsxs_linked)
        if not clean:
            warnings.append(
                f"Stock {p.name} appears modified ({reason}). "
                "Detect-and-warn only: run `DISM /Online /Cleanup-Image /RestoreHealth` and `sfc /scannow` if desired."
            )
        disk_entries.append(
            {
                "file": spec.stock_file,
                "exists": True,
                "winsxs_hardlinked": winsxs_linked,
                "clean_stock": clean,
                "detail": reason,
            }
        )

    collisions = _find_collision_copies(platform)
    if collisions:
        warnings.append(
            f"Collision Copy file(s) in {platform.fonts_dir}: {[c.name for c in collisions]}"
        )
    checks["disk_stock"] = disk_entries
    checks["collision_copies"] = [str(c) for c in collisions]

    # 6. FontCache checks (marks admin-required when unprivileged).
    svc_status = platform.get_font_cache_service_status()
    cache_entries, admin_required = platform.list_font_cache_dir()
    checks["font_cache"] = {
        "service_status": svc_status,
        "fntcache_dat_exists": platform.fntcache_dat.exists(),
        "cache_dir": (
            {"status": "skipped_admin_required", "admin_required": True}
            if admin_required
            else {"status": "ok", "file_count": len(cache_entries or []), "admin_required": False}
        ),
    }

    # 7. Live DirectWrite / GDI probe.
    checks["dwrite_gdi"] = platform.probe_dwrite_gdi()

    if errors:
        exit_code = EXIT_ERROR
    elif warnings:
        exit_code = EXIT_WARN_OR_DRIFT
    else:
        exit_code = EXIT_OK

    return DoctorReport(
        state_dir=str(state_dir),
        lifecycle=effective,
        pending_reboot=pending,
        admin=is_admin,
        checks=checks,
        warnings=warnings,
        errors=errors,
        exit_code=exit_code,
    )
