"""State Directory layout, lockfile, atomic Deployment Manifest, and Font Bundle verification."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterator

from yahei_replacer.constants import (
    BUNDLE_SCHEMA_VERSION,
    LIFECYCLE_ACTIVE,
    LIFECYCLE_IDLE,
    LIFECYCLE_PENDING_REBOOT_APPLY,
    LIFECYCLE_PENDING_REBOOT_RESTORE,
    STATE_SCHEMA_VERSION,
    WEIGHT_SPECS,
)
from yahei_replacer.errors import BundleVerificationError, StateCorruptionError

MANIFEST_NAME = "state.json"
LOCK_NAME = "state.lock"
BUNDLE_DIR_NAME = "bundle"
BACKUPS_DIR_NAME = "backups"
QUARANTINE_DIR_NAME = "quarantine"


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@contextmanager
def state_lock(state_dir: Path) -> Iterator[None]:
    """Acquire an exclusive non-blocking lock inside the State Directory."""
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / LOCK_NAME
    fh = lock_path.open("a+b")
    try:
        fh.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise StateCorruptionError(
                    f"Another yahei-replacer process holds {lock_path}."
                ) from exc
            try:
                yield
            finally:
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            yield
    finally:
        fh.close()


def verify_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Verify a Font Bundle directory and its bundle.json SHA-256 fingerprints."""
    resolved = bundle_dir.resolve()
    manifest_path = resolved / "bundle.json"
    if not manifest_path.exists():
        raise BundleVerificationError(
            f"Bundle manifest missing: {manifest_path}. "
            "Build a valid Font Bundle with `yahei-replacer build`."
        )
    try:
        with manifest_path.open("r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise BundleVerificationError(
            f"Bundle manifest unreadable or invalid JSON ({manifest_path}): {exc}"
        ) from exc

    if not isinstance(manifest, dict):
        raise BundleVerificationError("bundle.json root must be a JSON object.")
    if manifest.get("schema_version") != BUNDLE_SCHEMA_VERSION:
        raise BundleVerificationError(
            f"Unsupported bundle schema_version {manifest.get('schema_version')!r}; "
            f"expected {BUNDLE_SCHEMA_VERSION}."
        )

    included = manifest.get("included_weights")
    files = manifest.get("files")
    if not isinstance(included, list) or not included:
        raise BundleVerificationError("bundle.json must list non-empty included_weights.")
    if not isinstance(files, list) or not files:
        raise BundleVerificationError("bundle.json must list non-empty files.")

    seen_weights: set[str] = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise BundleVerificationError("Invalid file entry in bundle.json.")
        weight = entry.get("weight")
        filename = entry.get("filename")
        expected_sha = entry.get("sha256")
        if weight not in WEIGHT_SPECS or not filename or not expected_sha:
            raise BundleVerificationError(f"Incomplete file entry in bundle.json: {entry!r}")
        file_path = resolved / str(filename)
        if not file_path.exists():
            raise BundleVerificationError(f"Bundle font file missing: {file_path}")
        actual_sha = sha256_file(file_path)
        if actual_sha.lower() != str(expected_sha).lower():
            raise BundleVerificationError(
                f"SHA-256 mismatch for {file_path}: expected {expected_sha}, got {actual_sha}."
            )
        seen_weights.add(weight)

    missing = set(included) - seen_weights
    if missing:
        raise BundleVerificationError(
            f"bundle.json included_weights {sorted(missing)} missing from files list."
        )
    return manifest


def load_state(state_dir: Path) -> dict[str, Any] | None:
    """Load state.json, returning None if absent and raising StateCorruptionError if corrupt."""
    manifest_path = state_dir / MANIFEST_NAME
    if not manifest_path.exists():
        return None
    recovery_hint = (
        "Manual recovery: run a fresh `yahei-replacer apply <bundle>`, "
        "emergency `yahei-replacer restore --reset-registry`, or inspect "
        "`DISM /Online /Cleanup-Image /RestoreHealth` and `sfc /scannow`."
    )
    try:
        with manifest_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise StateCorruptionError(
            f"State manifest {manifest_path} is unreadable or corrupt: {exc}. {recovery_hint}"
        ) from exc

    if not isinstance(data, dict) or data.get("schema_version") != STATE_SCHEMA_VERSION:
        raise StateCorruptionError(
            f"State manifest {manifest_path} has unsupported schema_version "
            f"{data.get('schema_version') if isinstance(data, dict) else type(data).__name__!r}. "
            f"{recovery_hint}"
        )
    return data


def save_state_atomic(state_dir: Path, state: dict[str, Any]) -> None:
    """Write state.json atomically via temp file, fsync, and os.replace."""
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = state_dir / f"{MANIFEST_NAME}.tmp"
    target_path = state_dir / MANIFEST_NAME
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, target_path)


def resolve_effective_lifecycle(
    state: dict[str, Any] | None, current_boot_id: str
) -> tuple[str, bool]:
    """Compute (effective_lifecycle, pending_reboot) from state.json and current boot ID."""
    if state is None:
        return LIFECYCLE_IDLE, False
    raw = str(state.get("lifecycle", LIFECYCLE_IDLE))
    pending_boot = state.get("pending_boot_session_id")

    if raw == LIFECYCLE_PENDING_REBOOT_APPLY:
        if pending_boot and current_boot_id != "unknown" and pending_boot == current_boot_id:
            return LIFECYCLE_PENDING_REBOOT_APPLY, True
        return LIFECYCLE_ACTIVE, False

    if raw == LIFECYCLE_PENDING_REBOOT_RESTORE:
        if pending_boot and current_boot_id != "unknown" and pending_boot == current_boot_id:
            return LIFECYCLE_PENDING_REBOOT_RESTORE, True
        return LIFECYCLE_IDLE, False

    return raw, False


def verify_state_artifacts(state_dir: Path, state: dict[str, Any]) -> list[str]:
    """Verify SHA-256 integrity of persisted bundle/ and backups/ files listed in state.json."""
    errors: list[str] = []
    lifecycle = str(state.get("lifecycle", LIFECYCLE_IDLE))

    if lifecycle in (LIFECYCLE_ACTIVE, LIFECYCLE_PENDING_REBOOT_APPLY):
        bundle_info = state.get("bundle")
        if not isinstance(bundle_info, dict) or not bundle_info.get("files"):
            errors.append("Active state.json is missing persisted bundle file metadata.")
        else:
            bundle_dir = state_dir / BUNDLE_DIR_NAME
            for entry in bundle_info["files"]:
                fname = entry.get("filename")
                expected = entry.get("sha256")
                fpath = bundle_dir / str(fname)
                if not fpath.exists():
                    errors.append(f"Persisted bundle file missing: {fpath}")
                elif expected and sha256_file(fpath).lower() != str(expected).lower():
                    errors.append(
                        f"Persisted bundle SHA-256 mismatch: {fpath} "
                        f"(expected {expected})"
                    )

    for entry in state.get("backups", []):
        if not isinstance(entry, dict):
            continue
        fname = entry.get("filename")
        expected = entry.get("sha256")
        if not fname or not expected:
            continue
        fpath = state_dir / BACKUPS_DIR_NAME / str(fname)
        if not fpath.exists():
            errors.append(f"Backup file missing: {fpath}")
        elif sha256_file(fpath).lower() != str(expected).lower():
            errors.append(f"Backup SHA-256 mismatch: {fpath} (expected {expected})")

    return errors
