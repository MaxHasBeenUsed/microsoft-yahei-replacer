"""Tests for Split-Privilege Boundary, apply/re-apply/restore lifecycle, Surgical Rollback, and status/doctor."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from tests.conftest import FakeWindowsPlatform, build_synthetic_ttc, build_synthetic_ttf
from yahei_replacer.constants import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_WARN_OR_DRIFT,
    LIFECYCLE_ACTIVE,
    LIFECYCLE_IDLE,
    LIFECYCLE_PENDING_REBOOT_APPLY,
    LIFECYCLE_PENDING_REBOOT_RESTORE,
)
from yahei_replacer.deploy import (
    apply_bundle,
    get_status,
    reapply_deployment,
    restore_deployment,
    run_doctor,
)
from yahei_replacer.errors import (
    BundleVerificationError,
    PendingRebootError,
    PrivilegeError,
    StateCorruptionError,
)
from yahei_replacer.font_pipeline import build_bundle
from yahei_replacer.recipe import BuildRecipe, LayerConfig


def _make_bundle(tmp_path: Path) -> Path:
    ttf = build_synthetic_ttf(tmp_path / "source.ttf", upm=2048)
    recipe = BuildRecipe(layers=[LayerConfig(id="main", file=ttf)], fallback=["main"])
    bundle_dir = tmp_path / "bundle"
    build_bundle(recipe, out_dir=bundle_dir)
    return bundle_dir


def test_deploy_module_never_imports_fonttools() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, yahei_replacer.deploy; assert not any(m.startswith('fontTools') for m in sys.modules)",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_split_privilege_non_admin_fail_fast_and_dry_run(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    bundle = _make_bundle(tmp_path)
    state_dir = tmp_path / "state"
    fake_platform.admin = False

    with pytest.raises(PrivilegeError, match="Administrator"):
        apply_bundle(bundle, state_dir, fake_platform)

    # --dry-run works unprivileged and mutates nothing.
    preview = apply_bundle(bundle, state_dir, fake_platform, dry_run=True)
    assert preview.dry_run is True
    assert preview.planned_actions
    assert not (state_dir / "state.json").exists()
    assert fake_platform.cache_cleared_count == 0


def test_bundle_tamper_rejected(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    bundle = _make_bundle(tmp_path)
    (bundle / "msyh.ttc").write_bytes(b"tampered")
    with pytest.raises(BundleVerificationError, match="SHA-256 mismatch"):
        apply_bundle(bundle, tmp_path / "state", fake_platform)


def test_full_apply_reboot_drift_reapply_surgical_rollback_lifecycle(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    bundle = _make_bundle(tmp_path)
    state_dir = tmp_path / "state"

    # Place two Collision Copies:
    # - msyh_0.ttc IS referenced by baseline HKLM Chinese key
    # - msyhbd_0.ttc is an unregistered orphan
    build_synthetic_ttc(fake_platform.fonts_dir / "msyh_0.ttc")
    build_synthetic_ttc(fake_platform.fonts_dir / "msyhbd_0.ttc")

    # 1. apply
    res = apply_bundle(bundle, state_dir, fake_platform)
    assert res.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    assert res.pending_reboot is True
    assert (fake_platform.fonts_dir / "msyh_custom.ttc").exists()
    assert not (fake_platform.fonts_dir / "msyh_0.ttc").exists()
    assert not (fake_platform.fonts_dir / "msyhbd_0.ttc").exists()
    assert (state_dir / "quarantine" / "msyh_0.ttc").exists()
    assert (state_dir / "quarantine" / "msyhbd_0.ttc").exists()
    assert fake_platform.hklm_fonts["微软雅黑 & Microsoft Yahei UI (TrueType)"] == "msyh_custom.ttc"
    assert (
        fake_platform.system_link["Segoe UI Variable Display Semil"]
        == ["msyhl_custom.ttc,Microsoft YaHei UI Light"]
    )

    # 2. Pending Reboot Window refuses stacking without --force.
    st_pending = get_status(state_dir, fake_platform)
    assert st_pending.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    assert st_pending.pending_reboot is True
    assert st_pending.exit_code == EXIT_WARN_OR_DRIFT
    with pytest.raises(PendingRebootError):
        reapply_deployment(state_dir, fake_platform)

    # 3. Simulate Windows reboot (boot session ID changes -> effective lifecycle = active).
    fake_platform.boot_id = "200002"
    st_active = get_status(state_dir, fake_platform)
    assert st_active.lifecycle == LIFECYCLE_ACTIVE
    assert st_active.pending_reboot is False
    assert st_active.drift_count == 0
    assert st_active.exit_code == EXIT_OK

    # 4. Simulate Windows Update drift + appended SystemLink line + deleted SimSun key.
    fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"] = "msyh.ttc"
    fake_platform.system_link["Segoe UI"].append("SIMSUN.TTC,SimSun")
    del fake_platform.system_link["SimSun"]

    st_drift = get_status(state_dir, fake_platform)
    assert st_drift.drift_count >= 1
    assert st_drift.exit_code == EXIT_WARN_OR_DRIFT

    # 5. re-apply repairs drift using persisted bundle.
    re_res = reapply_deployment(state_dir, fake_platform)
    assert re_res.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    assert (
        fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"]
        == "msyh_custom.ttc"
    )

    # Reboot again and perform Surgical Rollback restore.
    fake_platform.boot_id = "300003"
    rest_res = restore_deployment(state_dir, fake_platform)
    assert rest_res.lifecycle == LIFECYCLE_PENDING_REBOOT_RESTORE
    # Baseline-referenced msyh_0.ttc restored; orphan msyhbd_0.ttc kept in quarantine.
    assert (fake_platform.fonts_dir / "msyh_0.ttc").exists()
    assert not (fake_platform.fonts_dir / "msyhbd_0.ttc").exists()
    assert (state_dir / "quarantine" / "msyhbd_0.ttc").exists()
    # Original baseline Chinese key restored to msyh_0.ttc.
    assert fake_platform.hklm_fonts["微软雅黑 & Microsoft Yahei UI (TrueType)"] == "msyh_0.ttc"
    # Windows Update appended line preserved inside Segoe UI!
    assert "SIMSUN.TTC,SimSun" in fake_platform.system_link["Segoe UI"]
    assert "MSYH.TTC,Microsoft YaHei UI" in fake_platform.system_link["Segoe UI"]
    # Externally deleted SimSun key is NOT recreated.
    assert "SimSun" not in fake_platform.system_link
    # Active bundle/ cleared to reclaim space; quarantine/ & state.json remain.
    assert not (state_dir / "bundle").exists()
    assert (state_dir / "state.json").exists()
    assert (state_dir / "quarantine").exists()

    # After final reboot, lifecycle returns to idle (exit 0).
    fake_platform.boot_id = "400004"
    st_idle = get_status(state_dir, fake_platform)
    assert st_idle.lifecycle == LIFECYCLE_IDLE
    assert st_idle.exit_code == EXIT_OK


def test_corrupt_state_blocks_and_reset_registry_recovers(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / "state.json").write_text("{not valid json", encoding="utf-8")

    st = get_status(state_dir, fake_platform)
    assert st.exit_code == EXIT_ERROR
    assert st.lifecycle == "corrupt"

    with pytest.raises(StateCorruptionError, match="corrupt"):
        restore_deployment(state_dir, fake_platform)

    # Emergency --reset-registry works when stock msyh.ttc exists.
    fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"] = "msyh_custom.ttc"
    fake_platform.system_link["Segoe UI"] = ["msyh_custom.ttc,Microsoft YaHei UI"]
    res = restore_deployment(state_dir, fake_platform, reset_registry=True)
    assert res.lifecycle == LIFECYCLE_PENDING_REBOOT_RESTORE
    assert fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"] == "msyh.ttc"
    assert fake_platform.system_link["Segoe UI"] == ["msyh.ttc,Microsoft YaHei UI"]


def test_doctor_reports_hkcu_shadowing_and_unprivileged_fontcache(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    fake_platform.admin = False
    fake_platform.hkcu_fonts["Microsoft YaHei (TrueType)"] = r"C:\Users\me\msyh.ttc"
    report = run_doctor(tmp_path / "state", fake_platform)
    assert report.exit_code == EXIT_WARN_OR_DRIFT
    assert report.checks["font_cache"]["cache_dir"]["admin_required"] is True
    assert any("HKCU shadowing" in w for w in report.warnings)


def _open_read_only_deny_write(path: Path):
    """Hold a Windows handle with FILE_SHARE_READ only so writes/overwrites fail with WinError 32."""
    from contextlib import contextmanager
    import ctypes
    from ctypes import wintypes

    @contextmanager
    def _ctx():
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        GENERIC_READ = 0x80000000
        FILE_SHARE_READ = 0x00000001
        OPEN_EXISTING = 3
        FILE_ATTRIBUTE_NORMAL = 0x80
        INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
        handle = kernel32.CreateFileW(
            str(path),
            GENERIC_READ,
            FILE_SHARE_READ,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        if handle == INVALID_HANDLE_VALUE:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel32.CloseHandle(handle)

    return _ctx()


def test_apply_quarantines_locked_collision_copy_via_reboot_delete(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    bundle = _make_bundle(tmp_path)
    state_dir = tmp_path / "state"
    col = fake_platform.fonts_dir / "msyh_0.ttc"
    build_synthetic_ttc(col)
    from yahei_replacer.state import sha256_file

    orig_sha = sha256_file(col)

    with col.open("rb"):
        res = apply_bundle(bundle, state_dir, fake_platform)

    assert res.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    q_dst = state_dir / "quarantine" / "msyh_0.ttc"
    assert q_dst.exists()
    assert sha256_file(q_dst) == orig_sha
    assert col in fake_platform.scheduled_deletes
    assert (
        fake_platform.hklm_fonts["微软雅黑 & Microsoft Yahei UI (TrueType)"]
        == "msyh_custom.ttc"
    )
    assert (
        fake_platform.system_link["Segoe UI Variable Display Semil"]
        == ["msyhl_custom.ttc,Microsoft YaHei UI Light"]
    )
    state = json.loads((state_dir / "state.json").read_text(encoding="utf-8"))
    assert len(state["quarantine"]) == 1
    assert state["quarantine"][0]["delete_deferred_to_reboot"] is True

    # Pending reboot ignores deferred collision copy from drift count.
    st_pending = get_status(state_dir, fake_platform)
    assert st_pending.drift_count == 0

    # After reboot, surviving collision copy IS reported as drift.
    fake_platform.boot_id = "200002"
    st_after_failed_delete = get_status(state_dir, fake_platform)
    assert st_after_failed_delete.drift_count == 1

    # Once smss.exe removes it on reboot, status is clean active.
    col.unlink()
    st_active = get_status(state_dir, fake_platform)
    assert st_active.lifecycle == LIFECYCLE_ACTIVE
    assert st_active.drift_count == 0
    assert st_active.exit_code == EXIT_OK


def test_apply_reuses_existing_identical_quarantine_and_skips_unchanged_locked_custom(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    import shutil

    bundle = _make_bundle(tmp_path)
    state_dir = tmp_path / "state"
    col = fake_platform.fonts_dir / "msyh_0.ttc"
    build_synthetic_ttc(col)
    quarantine_dir = state_dir / "quarantine"
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(col, quarantine_dir / "msyh_0.ttc")

    with col.open("rb"):
        apply_bundle(bundle, state_dir, fake_platform)

    assert sorted(p.name for p in quarantine_dir.iterdir()) == ["msyh_0.ttc"]

    # Lock msyh_custom.ttc deny-write, simulate reboot + HKLM drift, re-apply must succeed.
    custom_dst = fake_platform.fonts_dir / "msyh_custom.ttc"
    fake_platform.boot_id = "200002"
    fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"] = "msyh.ttc"
    col.unlink()

    with _open_read_only_deny_write(custom_dst):
        re_res = reapply_deployment(state_dir, fake_platform)

    assert re_res.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    assert (
        fake_platform.hklm_fonts["Microsoft YaHei & Microsoft YaHei UI (TrueType)"]
        == "msyh_custom.ttc"
    )
    assert fake_platform.scheduled_replaces == []


def test_apply_stages_locked_custom_replacement_and_restore_schedules_delete(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    bundle_a = _make_bundle(tmp_path / "a")
    ttf_b = build_synthetic_ttf(
        tmp_path / "b" / "source.ttf", upm=2048, ymax=1500
    )
    recipe_b = BuildRecipe(layers=[LayerConfig(id="main", file=ttf_b)], fallback=["main"])
    bundle_b = tmp_path / "b" / "bundle"
    build_bundle(recipe_b, out_dir=bundle_b)

    state_dir = tmp_path / "state"
    apply_bundle(bundle_a, state_dir, fake_platform)
    fake_platform.boot_id = "200002"

    custom_dst = fake_platform.fonts_dir / "msyh_custom.ttc"
    pending_dst = fake_platform.fonts_dir / "msyh_custom.ttc.pending"

    with _open_read_only_deny_write(custom_dst):
        res_b = apply_bundle(bundle_b, state_dir, fake_platform)

    assert res_b.lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY
    assert pending_dst.exists()
    assert (pending_dst, custom_dst) in fake_platform.scheduled_replaces

    # Simulate reboot replacement then lock custom font during restore.
    pending_dst.replace(custom_dst)
    fake_platform.boot_id = "300003"
    fake_platform.scheduled_deletes.clear()

    with custom_dst.open("rb"):
        rest_res = restore_deployment(state_dir, fake_platform)

    assert rest_res.lifecycle == LIFECYCLE_PENDING_REBOOT_RESTORE
    assert custom_dst in fake_platform.scheduled_deletes
    assert custom_dst.exists()
