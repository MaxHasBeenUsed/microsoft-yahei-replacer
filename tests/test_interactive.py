"""Tests for the bilingual (English / 简体中文) interactive guided CLI."""

from __future__ import annotations

from pathlib import Path

from tests.conftest import FakeWindowsPlatform, build_synthetic_ttc
from yahei_replacer.constants import EXIT_OK, LIFECYCLE_PENDING_REBOOT_APPLY
from yahei_replacer.deploy import get_status
from yahei_replacer.interactive import run_interactive


def _make_io(answers: list[str]):
    it = iter(answers)
    lines: list[str] = []

    def fake_input(prompt: str) -> str:
        lines.append(prompt)
        return next(it)

    def fake_output(text: str) -> None:
        lines.append(text)

    return fake_input, fake_output, lines


def test_interactive_language_screen_and_exit(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    inp, out, lines = _make_io(["0"])
    rc = run_interactive(tmp_path / "state", fake_platform, input_fn=inp, output_fn=out)
    assert rc == EXIT_OK
    joined = "\n".join(lines)
    assert "1. English" in joined
    assert "2. 简体中文" in joined


def test_interactive_zh_pack_prebuilt_ttc_and_non_admin_guidance(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    fake_platform.admin = False
    ttc_dir = tmp_path / "替换字体目录"
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        build_synthetic_ttc(ttc_dir / fname, upm=1000)
    bundle_dir = tmp_path / "bundle"
    state_dir = tmp_path / "state"

    inp, out, lines = _make_io(
        [
            "2",  # 简体中文
            "1",  # Build / package
            "1",  # Ready-made TTC folder
            f'"{ttc_dir}"',  # Quoted path with CJK characters
            str(bundle_dir),  # Output bundle dir
            "y",  # Proceed to deploy preview
            "0",  # Exit
        ]
    )
    rc = run_interactive(state_dir, fake_platform, input_fn=inp, output_fn=out)
    assert rc == EXIT_OK
    assert (bundle_dir / "bundle.json").is_file()
    joined = "\n".join(lines)
    assert "此操作需要管理员权限" in joined
    assert f'yahei-replacer apply "{bundle_dir}"' in joined


def test_interactive_en_apply_detects_raw_ttc_and_applies(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    ttc_dir = tmp_path / "PrebuiltTTC"
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        build_synthetic_ttc(ttc_dir / fname, upm=1000)
    bundle_dir = tmp_path / "bundle"
    state_dir = tmp_path / "state"

    inp, out, lines = _make_io(
        [
            "1",  # English
            "2",  # Deploy Font Bundle
            str(ttc_dir),  # User mistakenly points at raw TTC folder
            "y",  # Yes, package first
            str(bundle_dir),  # Bundle output dir
            "y",  # Proceed to deploy preview
            "y",  # Confirm apply
            "0",  # Exit
        ]
    )
    rc = run_interactive(state_dir, fake_platform, input_fn=inp, output_fn=out)
    assert rc == EXIT_OK
    joined = "\n".join(lines)
    assert "looks like a ready-made TTC folder" in joined
    assert get_status(state_dir, fake_platform).lifecycle == LIFECYCLE_PENDING_REBOOT_APPLY


def test_interactive_status_inspect_restore(
    tmp_path: Path, fake_platform: FakeWindowsPlatform
) -> None:
    ttc_file = tmp_path / "sample.ttc"
    build_synthetic_ttc(ttc_file, upm=1000)
    state_dir = tmp_path / "state"

    inp, out, lines = _make_io(
        [
            "1",  # English
            "3",  # Status & diagnostics
            "4",  # Inspect font
            str(ttc_file),
            "6",  # Restore
            "1",  # Surgical rollback (idle -> error message shown, no crash)
            "0",  # Exit
        ]
    )
    rc = run_interactive(state_dir, fake_platform, input_fn=inp, output_fn=out)
    assert rc == EXIT_OK
    joined = "\n".join(lines)
    assert "Status & Diagnostics" in joined
    assert "Choose menu 1 -> 1" in joined or "menu 1 -> 1" in joined
    assert "Error:" in joined
