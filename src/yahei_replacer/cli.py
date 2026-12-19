"""CLI entrypoint (`yahei-replacer`) using stdlib argparse."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from yahei_replacer import __version__
from yahei_replacer.constants import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_WARN_OR_DRIFT,
    default_state_dir,
)
from yahei_replacer.errors import YaheiReplacerError
from yahei_replacer.win32 import LiveWindowsPlatform, WindowsPlatform


def _resolve_state_dir(args: argparse.Namespace) -> Path:
    val = getattr(args, "state_dir", None)
    return Path(val) if val else default_state_dir()


def _add_state_dir_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Override the machine-wide State Directory (default: %%ProgramData%%\\MicrosoftYaHeiReplacer).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Construct the argparse parser with the exact 8 ADR-0006 subcommands."""
    parser = argparse.ArgumentParser(
        prog="yahei-replacer",
        description="Non-destructive Windows 11 Microsoft YaHei / Microsoft YaHei UI replacer.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--lang",
        choices=("en", "zh"),
        default=None,
        help="Pre-select interactive language ('en' or 'zh').",
    )
    _add_state_dir_arg(parser)

    sub = parser.add_subparsers(dest="command", required=False)

    # 1. build (unprivileged)
    p_build = sub.add_parser(
        "build",
        help="Compile a Build Recipe, font shortcut flags, or pre-built TTC folder into a Font Bundle.",
    )
    p_build.add_argument("recipe", nargs="?", type=Path, help="Path to TOML Build Recipe.")
    p_build.add_argument("-o", "--out", type=Path, default=None, help="Output Font Bundle directory.")
    p_build.add_argument(
        "--ttc-dir",
        type=Path,
        default=None,
        help="Package a folder containing ready-made msyh.ttc / msyhbd.ttc / msyhl.ttc files.",
    )
    p_build.add_argument("--font", type=Path, default=None, help="Shortcut: single static or variable font file.")
    p_build.add_argument("--regular", type=Path, default=None, help="Shortcut: Regular weight font file.")
    p_build.add_argument("--bold", type=Path, default=None, help="Shortcut: Bold weight font file.")
    p_build.add_argument("--light", type=Path, default=None, help="Shortcut: Light weight font file.")
    p_build.add_argument("--face", type=int, default=None, help="TTC/OTC face index for shortcut inputs.")
    p_build.add_argument("--upm", type=str, default=None, help="Override UPM ('auto' or integer).")
    p_build.add_argument("--hinting", choices=("none", "ttfautohint"), default=None, help="Override hinting mode.")
    p_build.add_argument("--ttfautohint-path", type=Path, default=None, help="Path to external ttfautohint binary.")
    p_build.add_argument("--clipping-guard", choices=("warn", "expand-to-fit"), default=None, help="Override Clipping Guard mode.")
    p_build.add_argument("--backfill", action="store_true", default=None, help="Enable opt-in Stock Backfill.")
    p_build.add_argument("--backfill-source", type=str, default=None, help="Backfill source ('auto' or directory).")
    p_build.add_argument("--allow-partial-weights", action="store_true", help="Allow building fewer than 3 weights.")
    p_build.add_argument("--check", action="store_true", help="Validate, check coverage, and run Clipping Guard without writing .ttc files.")
    p_build.add_argument("--force", action="store_true", help="Override soft-block validation failures.")
    _add_state_dir_arg(p_build)

    # 2. inspect (unprivileged)
    p_inspect = sub.add_parser(
        "inspect",
        help="Read-only probe of TTC face indices, variable axes, UPM, and coverage.",
    )
    p_inspect.add_argument("font", type=Path, help="Path to TTF/OTF/TTC/OTC file.")
    p_inspect.add_argument("--json", action="store_true", help="Emit JSON output.")

    # 3. init-recipe (unprivileged)
    p_init = sub.add_parser(
        "init-recipe",
        help="Generate a starter TOML Build Recipe template.",
    )
    p_init.add_argument(
        "--template",
        choices=("single", "multi"),
        default="single",
        help="Template style (default: single).",
    )
    p_init.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Write template to file instead of stdout.",
    )

    # 4. status (unprivileged)
    p_status = sub.add_parser(
        "status",
        help="Fast summary of deployment lifecycle, pending reboot, bundle digest, and drift.",
    )
    p_status.add_argument("--json", action="store_true", help="Emit JSON output.")
    _add_state_dir_arg(p_status)

    # 5. doctor (unprivileged; marks Admin-only checks skipped)
    p_doctor = sub.add_parser(
        "doctor",
        help="Deep read-only audit of registry, FontLink, WinSxS stock, FontCache, state, and DirectWrite.",
    )
    p_doctor.add_argument("--json", action="store_true", help="Emit JSON output.")
    _add_state_dir_arg(p_doctor)

    # 6. apply (elevated)
    p_apply = sub.add_parser(
        "apply",
        help="Deploy a built Font Bundle via Registry Redirection (requires Administrator).",
    )
    p_apply.add_argument("bundle", type=Path, help="Path to built Font Bundle directory.")
    p_apply.add_argument("--dry-run", action="store_true", help="Preview actions without mutating Windows.")
    p_apply.add_argument("--force", action="store_true", help="Proceed even inside a Pending Reboot Window.")
    _add_state_dir_arg(p_apply)

    # 7. re-apply (elevated)
    p_reapply = sub.add_parser(
        "re-apply",
        help="Re-apply the persisted Font Bundle after Windows Update Font Drift (requires Administrator).",
    )
    p_reapply.add_argument("--dry-run", action="store_true", help="Preview actions without mutating Windows.")
    p_reapply.add_argument("--force", action="store_true", help="Proceed even inside a Pending Reboot Window.")
    _add_state_dir_arg(p_reapply)

    # 8. restore (elevated)
    p_restore = sub.add_parser(
        "restore",
        help="Perform Surgical Rollback to restore pre-deployment registry state (requires Administrator).",
    )
    p_restore.add_argument("--dry-run", action="store_true", help="Preview actions without mutating Windows.")
    p_restore.add_argument("--force", action="store_true", help="Proceed even inside a Pending Reboot Window.")
    p_restore.add_argument(
        "--reset-registry",
        action="store_true",
        help="Emergency reset when state.json is missing or corrupt (requires stock msyh.ttc on disk).",
    )
    _add_state_dir_arg(p_restore)

    return parser


def _print_deploy_result(result) -> None:
    label = "DRY RUN" if result.dry_run else "EXECUTED"
    print(f"[{label}] {result.operation} -> lifecycle={result.lifecycle}")
    items = result.planned_actions if result.dry_run else result.executed_actions
    for line in items:
        print(f"  - {line}")
    for warn in result.warnings:
        print(f"Warning: {warn}", file=sys.stderr)
    if result.pending_reboot and not result.dry_run:
        print("Reboot Windows manually to complete font cache reload.")


def _dispatch(args: argparse.Namespace, platform: WindowsPlatform) -> int:
    state_dir = _resolve_state_dir(args)
    cmd = args.command

    if cmd is None:
        from yahei_replacer.interactive import run_interactive

        return run_interactive(state_dir, platform, initial_lang=args.lang)

    if cmd == "build":
        from yahei_replacer.errors import RecipeValidationError
        from yahei_replacer.font_pipeline import build_bundle, pack_prebuilt_ttc_bundle
        from yahei_replacer.recipe import (
            apply_cli_overrides,
            load_recipe,
            recipe_from_cli_shortcuts,
        )

        if platform.is_admin():
            print(
                "Warning: `build` is running as Administrator. "
                "Prefer running unprivileged `build` to honor the Split-Privilege Boundary.",
                file=sys.stderr,
            )

        if args.ttc_dir is not None:
            if any(
                x is not None
                for x in (args.recipe, args.font, args.regular, args.bold, args.light)
            ):
                raise RecipeValidationError(
                    "Do not combine --ttc-dir with a recipe file, --font, or --regular/--bold/--light."
                )
            result = pack_prebuilt_ttc_bundle(
                args.ttc_dir,
                out_dir=args.out,
                allow_partial_weights=args.allow_partial_weights,
                check_only=args.check,
                force=args.force,
            )
        else:
            if args.recipe is not None:
                recipe = load_recipe(args.recipe)
            else:
                recipe = recipe_from_cli_shortcuts(
                    font=args.font,
                    regular=args.regular,
                    bold=args.bold,
                    light=args.light,
                    face=args.face,
                )

            recipe = apply_cli_overrides(
                recipe,
                allow_partial_weights=args.allow_partial_weights,
                upm=args.upm,
                hinting=args.hinting,
                ttfautohint_path=args.ttfautohint_path,
                clipping_guard=args.clipping_guard,
                backfill=True if args.backfill else None,
                backfill_source=args.backfill_source,
            )

            result = build_bundle(
                recipe,
                out_dir=args.out,
                check_only=args.check,
                force=args.force,
                state_dir=state_dir,
                platform=platform,
            )
        mode_lbl = "CHECK" if result.check_only else "BUILT"
        print(f"[{mode_lbl}] weights={', '.join(result.included_weights)}")
        for w_name, rep in result.weights.items():
            print(
                f"  {w_name}: glyphs={rep.glyph_count}, mapped={rep.mapped_codepoints}, "
                f"upm={rep.upm}, hinting_retained={rep.hinting_retained}, "
                f"clipping_core={rep.clipping_core_overflows}, "
                f"clipping_outliers={rep.clipping_outlier_overflows}"
            )
        if not result.check_only and result.out_dir is not None:
            print(f"Bundle written to: {result.out_dir}")
        for warn in result.warnings:
            print(f"Warning: {warn}", file=sys.stderr)
        return EXIT_OK

    if cmd == "inspect":
        from yahei_replacer.font_pipeline import inspect_font

        info = inspect_font(args.font)
        if args.json:
            print(json.dumps(info, indent=2, ensure_ascii=False))
        else:
            print(f"{info['path']} ({info['size_bytes']} B, {info['face_count']} face(s))")
            for face in info["faces"]:
                axes_str = ", ".join(
                    f"{a['tag']}[{a['min']}..{a['default']}..{a['max']}]"
                    for a in face["axes"]
                )
                print(
                    f"  [{face['index']}] {face['family']} / {face['subfamily']} "
                    f"| {face['outline_format']} UPM={face['units_per_em']} "
                    f"glyphs={face['num_glyphs']} vert={face['has_gsub_vert']} "
                    f"hint={face['has_hinting']}"
                    + (f" axes=({axes_str})" if axes_str else "")
                )
                cov = face["coverage"]
                print(
                    f"      coverage: total={cov['total']} ascii={cov['printable_ascii']} "
                    f"cjk={cov['cjk_unified']} extA={cov['cjk_ext_a']} smp={cov['smp']}"
                )
        return EXIT_OK

    if cmd == "init-recipe":
        from yahei_replacer.recipe import render_init_recipe

        content = render_init_recipe(args.template)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(content, encoding="utf-8")
            print(f"Wrote {args.template} recipe template to {args.out}")
        else:
            print(content, end="")
        return EXIT_OK

    if cmd == "status":
        from yahei_replacer.deploy import get_status

        report = get_status(state_dir, platform)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"State: {report.lifecycle} (strategy={report.strategy}, "
                f"pending_reboot={report.pending_reboot}, drift={report.drift_count})"
            )
            if report.included_weights:
                print(f"Weights: {', '.join(report.included_weights)}")
            if report.bundle_sha256:
                print(f"Bundle digest: {report.bundle_sha256}")
            for warn in report.warnings:
                print(f"Warning: {warn}")
        return report.exit_code

    if cmd == "doctor":
        from yahei_replacer.deploy import run_doctor

        report = run_doctor(state_dir, platform)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(
                f"Doctor: lifecycle={report.lifecycle}, pending_reboot={report.pending_reboot}, "
                f"admin={report.admin}, warnings={len(report.warnings)}, errors={len(report.errors)}"
            )
            for err in report.errors:
                print(f"ERROR: {err}", file=sys.stderr)
            for warn in report.warnings:
                print(f"Warning: {warn}")
        return report.exit_code

    if cmd == "apply":
        from yahei_replacer.deploy import apply_bundle

        result = apply_bundle(
            args.bundle,
            state_dir,
            platform,
            dry_run=args.dry_run,
            force=args.force,
        )
        _print_deploy_result(result)
        return EXIT_WARN_OR_DRIFT if result.warnings else EXIT_OK

    if cmd == "re-apply":
        from yahei_replacer.deploy import reapply_deployment

        result = reapply_deployment(
            state_dir,
            platform,
            dry_run=args.dry_run,
            force=args.force,
        )
        _print_deploy_result(result)
        return EXIT_WARN_OR_DRIFT if result.warnings else EXIT_OK

    if cmd == "restore":
        from yahei_replacer.deploy import restore_deployment

        result = restore_deployment(
            state_dir,
            platform,
            dry_run=args.dry_run,
            force=args.force,
            reset_registry=args.reset_registry,
        )
        _print_deploy_result(result)
        return EXIT_WARN_OR_DRIFT if result.warnings else EXIT_OK

    print(f"Unknown command: {cmd}", file=sys.stderr)
    return EXIT_ERROR


def main(
    argv: Sequence[str] | None = None,
    platform: WindowsPlatform | None = None,
) -> int:
    """CLI main entry returning deterministic exit code 0/1/2."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        return _dispatch(args, platform or LiveWindowsPlatform())
    except YaheiReplacerError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_ERROR
        return code


if __name__ == "__main__":
    raise SystemExit(main())
