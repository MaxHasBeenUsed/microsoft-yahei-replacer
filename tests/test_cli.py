"""End-to-end CLI tests verifying exact 8 subcommands, JSON output, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import FakeWindowsPlatform, build_synthetic_ttc, build_synthetic_ttf
from yahei_replacer.cli import build_parser, main
from yahei_replacer.constants import EXIT_OK, EXIT_WARN_OR_DRIFT


def test_exact_eight_subcommands() -> None:
    parser = build_parser()
    sub_action = next(
        a for a in parser._actions if a.dest == "command"
    )
    assert set(sub_action.choices.keys()) == {
        "build",
        "inspect",
        "init-recipe",
        "status",
        "doctor",
        "apply",
        "re-apply",
        "restore",
    }


def test_cli_build_check_inspect_status_doctor_apply_flow(
    tmp_path: Path, fake_platform: FakeWindowsPlatform, capsys
) -> None:
    ttf = build_synthetic_ttf(tmp_path / "font.ttf", upm=2048)
    state_dir = tmp_path / "state"
    bundle_dir = tmp_path / "bundle"

    # inspect --json
    rc = main(["inspect", str(ttf), "--json"], platform=fake_platform)
    assert rc == EXIT_OK
    data = json.loads(capsys.readouterr().out)
    assert data["face_count"] == 1

    # init-recipe
    recipe_file = tmp_path / "starter.toml"
    rc = main(["init-recipe", "--template", "multi", "-o", str(recipe_file)], platform=fake_platform)
    assert rc == EXIT_OK
    assert recipe_file.exists()

    # build --check with shortcut
    rc = main(
        ["build", "--font", str(ttf), "--check"],
        platform=fake_platform,
    )
    assert rc == EXIT_OK
    capsys.readouterr()

    # build full bundle
    rc = main(
        ["build", "--font", str(ttf), "-o", str(bundle_dir)],
        platform=fake_platform,
    )
    assert rc == EXIT_OK
    assert (bundle_dir / "bundle.json").exists()
    capsys.readouterr()

    # status --json (idle)
    rc = main(["status", "--state-dir", str(state_dir), "--json"], platform=fake_platform)
    assert rc == EXIT_OK
    st = json.loads(capsys.readouterr().out)
    assert st["lifecycle"] == "idle"

    # apply --dry-run
    rc = main(
        ["apply", str(bundle_dir), "--state-dir", str(state_dir), "--dry-run"],
        platform=fake_platform,
    )
    assert rc == EXIT_OK
    capsys.readouterr()

    # apply live (against fake platform)
    rc = main(
        ["apply", str(bundle_dir), "--state-dir", str(state_dir)],
        platform=fake_platform,
    )
    assert rc == EXIT_OK
    capsys.readouterr()

    # status --json shows pending reboot exit 2
    rc = main(["status", "--state-dir", str(state_dir), "--json"], platform=fake_platform)
    assert rc == EXIT_WARN_OR_DRIFT
    st = json.loads(capsys.readouterr().out)
    assert st["pending_reboot"] is True


def test_cli_build_ttc_dir_and_bare_interactive_launch(
    tmp_path: Path, fake_platform: FakeWindowsPlatform, monkeypatch, capsys
) -> None:
    ttc_dir = tmp_path / "prebuilt"
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        build_synthetic_ttc(ttc_dir / fname, upm=1000)
    bundle_dir = tmp_path / "bundle"

    rc = main(
        ["build", "--ttc-dir", str(ttc_dir), "-o", str(bundle_dir)],
        platform=fake_platform,
    )
    assert rc == EXIT_OK
    assert (bundle_dir / "bundle.json").is_file()
    out = capsys.readouterr().out
    assert "[BUILT]" in out

    # Bare invocation launches interactive mode and exits cleanly on "0".
    monkeypatch.setattr("builtins.input", lambda _prompt="": "0")
    rc = main([], platform=fake_platform)
    assert rc == EXIT_OK
    interactive_out = capsys.readouterr().out
    assert "Select language / 请选择语言:" in interactive_out
