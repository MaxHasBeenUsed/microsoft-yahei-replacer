"""Tests for font inspection, normalization, merging, TTC synthesis, validation, and backfill."""

from __future__ import annotations

import json
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont
import pytest

from tests.conftest import (
    build_synthetic_cff_otf,
    build_synthetic_ttc,
    build_synthetic_ttf,
    build_synthetic_variable_ttf,
)
from yahei_replacer.constants import OS2_CP936_BIT, OS2_FS_SELECTION_USE_TYPO_METRICS
from yahei_replacer.errors import HardBlockError, SoftBlockError
from yahei_replacer.font_pipeline import (
    build_bundle,
    inspect_font,
    is_clean_stock_yahei,
    pack_prebuilt_ttc_bundle,
)
from yahei_replacer.recipe import (
    BackfillConfig,
    BuildRecipe,
    LayerConfig,
    MetricsConfig,
    PipelineConfig,
    RoutingRule,
)


def test_inspect_ttc_reports_both_faces(tmp_path: Path) -> None:
    ttc_path = build_synthetic_ttc(tmp_path / "msyh.ttc")
    info = inspect_font(ttc_path)
    assert info["is_collection"] is True
    assert info["face_count"] == 2
    assert info["faces"][0]["family"] == "Microsoft YaHei"
    assert info["faces"][1]["family"] == "Microsoft YaHei UI"
    assert info["faces"][0]["units_per_em"] == 2048


def test_single_untouched_ttf_retains_native_upm_and_hinting(tmp_path: Path) -> None:
    ttf = build_synthetic_ttf(tmp_path / "hinted.ttf", upm=1000, with_hinting=True)
    recipe = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        layers=[LayerConfig(id="main", weights={"regular": ttf})],
        fallback=["main"],
    )
    out = tmp_path / "bundle"
    result = build_bundle(recipe, out_dir=out)
    assert result.weights["regular"].upm == 1000
    assert result.weights["regular"].hinting_retained is True

    ttc = TTCollection(out / "msyh.ttc")
    assert len(ttc.fonts) == 2
    assert ttc.dsig is None

    f0, f1 = ttc.fonts
    assert "fpgm" in f0
    assert f0["name"].getName(1, 3, 1, 0x0409).toUnicode() == "Microsoft YaHei"
    assert f0["name"].getName(1, 3, 1, 0x0804).toUnicode() == "微软雅黑"
    assert f1["name"].getName(1, 3, 1, 0x0409).toUnicode() == "Microsoft YaHei UI"
    assert (f0["OS/2"].fsSelection & OS2_FS_SELECTION_USE_TYPO_METRICS) == 0
    assert (f0["OS/2"].ulCodePageRange1 & OS2_CP936_BIT) != 0
    assert f0["OS/2"].usWinAscent > f1["OS/2"].usWinAscent
    assert f0["OS/2"].usWinDescent > 0
    assert f0["hhea"].descent < 0
    assert f0["meta"].data["dlng"] == "Hans"

    # Verify bundle.json was written cleanly.
    manifest = json.loads((out / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["included_weights"] == ["regular"]


def test_variable_font_auto_instances_all_three_weights(tmp_path: Path) -> None:
    vf = build_synthetic_variable_ttf(tmp_path / "SynthVF.ttf")
    recipe = BuildRecipe(layers=[LayerConfig(id="main", file=vf)], fallback=["main"])
    out = tmp_path / "bundle"
    result = build_bundle(recipe, out_dir=out)
    assert result.included_weights == ["regular", "bold", "light"]
    for w, fname, wclass in (
        ("regular", "msyh.ttc", 400),
        ("bold", "msyhbd.ttc", 700),
        ("light", "msyhl.ttc", 290),
    ):
        ttc = TTCollection(out / fname)
        assert len(ttc.fonts) == 2
        assert ttc.fonts[0]["OS/2"].usWeightClass == wclass
        assert ttc.fonts[0]["head"].unitsPerEm == 2048
        assert "fvar" not in ttc.fonts[0]


def test_cff_and_ttf_merge_normalizes_upm_and_strips_hints(tmp_path: Path) -> None:
    latin_ttf = build_synthetic_ttf(
        tmp_path / "latin.ttf",
        upm=1000,
        codepoints=list(range(0x0020, 0x007F)),
        with_hinting=True,
    )
    cjk_otf = build_synthetic_cff_otf(
        tmp_path / "cjk.otf",
        upm=1000,
        codepoints=[0x4E00, 0x4E2D, 0x6587, 0x20000],  # includes SMP!
    )
    recipe = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        layers=[
            LayerConfig(id="latin", weights={"regular": latin_ttf}, scale=1.05, baseline_y=10),
            LayerConfig(id="cjk", weights={"regular": cjk_otf}),
        ],
        routing=[
            RoutingRule(layer="latin", categories=("ascii",)),
            RoutingRule(layer="cjk", categories=("cjk", "cjk_ext")),
        ],
        fallback=["cjk", "latin"],
    )
    out = tmp_path / "bundle"
    result = build_bundle(recipe, out_dir=out)
    rep = result.weights["regular"]
    assert rep.upm == 2048
    assert rep.hinting_retained is False

    ttc = TTCollection(out / "msyh.ttc")
    f0 = ttc.fonts[0]
    assert "CFF " not in f0 and "glyf" in f0
    assert "fpgm" not in f0
    # SMP codepoint triggers cmap (3,10) format 12.
    cm = f0["cmap"]
    assert cm.getcmap(3, 1) is not None
    assert cm.getcmap(3, 10) is not None
    assert 0x20000 in f0.getBestCmap()


def test_clipping_guard_warns_and_expand_to_fit_adjusts(tmp_path: Path) -> None:
    tall = build_synthetic_ttf(
        tmp_path / "tall.ttf",
        upm=2048,
        extra_codepoint_bounds={0x4E00: (-800, 2600)},
    )
    # Warn mode preserves stock ratio.
    r_warn = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        metrics=MetricsConfig(clipping_guard="warn"),
        layers=[LayerConfig(id="main", weights={"regular": tall})],
        fallback=["main"],
    )
    res_warn = build_bundle(r_warn, check_only=True)
    assert res_warn.weights["regular"].clipping_core_overflows > 0
    assert res_warn.weights["regular"].metrics_yahei["us_win_ascent"] == 2167

    # expand-to-fit enlarges bounds.
    r_exp = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        metrics=MetricsConfig(clipping_guard="expand-to-fit"),
        layers=[LayerConfig(id="main", weights={"regular": tall})],
        fallback=["main"],
    )
    res_exp = build_bundle(r_exp, check_only=True)
    assert res_exp.weights["regular"].metrics_yahei["us_win_ascent"] == 2600
    assert res_exp.weights["regular"].metrics_yahei["us_win_descent"] == 800


def test_validation_hard_blocks_and_soft_blocks(tmp_path: Path) -> None:
    # 1. Corrupt font
    corrupt = tmp_path / "bad.ttf"
    corrupt.write_bytes(b"not a font")
    with pytest.raises(HardBlockError, match="Corrupt or unreadable"):
        build_bundle(
            BuildRecipe(
                pipeline=PipelineConfig(allow_partial_weights=True),
                layers=[LayerConfig(id="main", weights={"regular": corrupt})],
            ),
            check_only=True,
        )

    # 2. Ambiguous multi-face TTC without face selection
    ttc = build_synthetic_ttc(tmp_path / "multi.ttc")
    with pytest.raises(HardBlockError, match="Ambiguous multi-face collection"):
        build_bundle(
            BuildRecipe(
                pipeline=PipelineConfig(allow_partial_weights=True),
                layers=[LayerConfig(id="main", weights={"regular": ttc})],
            ),
            check_only=True,
        )

    # 3. Missing weights without allow_partial_weights
    ttf = build_synthetic_ttf(tmp_path / "one.ttf")
    with pytest.raises(HardBlockError, match="Missing weights"):
        build_bundle(
            BuildRecipe(layers=[LayerConfig(id="main", weights={"regular": ttf})]),
            check_only=True,
        )

    # 4. Soft-block on zero CJK, overridable with --force
    latin_only = build_synthetic_ttf(
        tmp_path / "latin_only.ttf", codepoints=list(range(0x0020, 0x007F))
    )
    recipe_latin = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        layers=[LayerConfig(id="main", weights={"regular": latin_only})],
    )
    with pytest.raises(SoftBlockError):
        build_bundle(recipe_latin, check_only=True)
    res_forced = build_bundle(recipe_latin, check_only=True, force=True)
    assert any("[--force]" in w for w in res_forced.warnings)


def test_backfill_auto_refuses_mutated_stock(tmp_path: Path, fake_platform) -> None:
    mutated = build_synthetic_ttc(
        fake_platform.fonts_dir / "msyh.ttc",
        copyright_text="Modified",
        version_text="Version 4.003;FontCreator 15.0",
        manufacturer_text="FontCreator",
    )
    ok, reason = is_clean_stock_yahei(mutated)
    assert ok is False
    assert "fontcreator" in reason.lower()

    latin_only = build_synthetic_ttf(
        tmp_path / "latin.ttf", codepoints=list(range(0x0020, 0x007F))
    )
    recipe = BuildRecipe(
        pipeline=PipelineConfig(allow_partial_weights=True),
        backfill=BackfillConfig(enabled=True, source="auto"),
        layers=[LayerConfig(id="latin", weights={"regular": latin_only})],
    )
    # Patch WINDOWS_FONTS_DIR via explicit state_dir backups check with mutated stock.
    state_dir = tmp_path / "state"
    backups_dir = state_dir / "backups"
    backups_dir.mkdir(parents=True)
    build_synthetic_ttc(
        backups_dir / "msyh.ttc",
        copyright_text="Custom",
        version_text="Version 4.003;FontCreator 15.0",
        manufacturer_text="FontCreator",
    )
    import yahei_replacer.font_pipeline as fp

    orig = fp.WINDOWS_FONTS_DIR
    fp.WINDOWS_FONTS_DIR = fake_platform.fonts_dir
    try:
        with pytest.raises(HardBlockError, match="refused mutated"):
            build_bundle(
                recipe, check_only=True, state_dir=state_dir, platform=fake_platform
            )
    finally:
        fp.WINDOWS_FONTS_DIR = orig


def test_pack_prebuilt_ttc_bundle_valid_and_check(tmp_path: Path) -> None:
    src_dir = tmp_path / "prebuilt"
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        build_synthetic_ttc(src_dir / fname, upm=1000)

    check_res = pack_prebuilt_ttc_bundle(src_dir, check_only=True)
    assert check_res.check_only is True
    assert check_res.included_weights == ["regular", "bold", "light"]

    out_dir = tmp_path / "bundle"
    res = pack_prebuilt_ttc_bundle(src_dir, out_dir=out_dir)
    assert res.included_weights == ["regular", "bold", "light"]
    manifest = json.loads((out_dir / "bundle.json").read_text(encoding="utf-8"))
    assert manifest["recipe_summary"]["source_mode"] == "prebuilt_ttc_dir"
    assert len(manifest["files"]) == 3
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        assert (out_dir / fname).read_bytes() == (src_dir / fname).read_bytes()


def test_pack_prebuilt_ttc_bundle_validation_and_warnings(tmp_path: Path) -> None:
    # Missing weights hard-blocks unless allow_partial_weights=True
    partial_dir = tmp_path / "partial"
    build_synthetic_ttc(partial_dir / "msyh.ttc", upm=1000)
    with pytest.raises(HardBlockError, match="Missing weights"):
        pack_prebuilt_ttc_bundle(partial_dir, check_only=True)
    res_partial = pack_prebuilt_ttc_bundle(
        partial_dir, check_only=True, allow_partial_weights=True
    )
    assert res_partial.included_weights == ["regular"]

    # Reversed face order warns (does not block)
    rev_dir = tmp_path / "reversed"
    build_synthetic_ttc(
        rev_dir / "msyh.ttc",
        upm=1000,
        fam0="Microsoft YaHei UI",
        fam1="Microsoft YaHei",
    )
    res_rev = pack_prebuilt_ttc_bundle(
        rev_dir, check_only=True, allow_partial_weights=True
    )
    assert any("face order differs" in w for w in res_rev.warnings)

    # Single TTF (not 2-face TTC) hard-blocks
    not_ttc_dir = tmp_path / "not_ttc"
    build_synthetic_ttf(not_ttc_dir / "msyh.ttc", family="Microsoft YaHei")
    with pytest.raises(HardBlockError, match="2-face TrueType Collection"):
        pack_prebuilt_ttc_bundle(
            not_ttc_dir, check_only=True, allow_partial_weights=True
        )

    # Zero CJK soft-blocks unless force=True
    latin_dir = tmp_path / "latin"
    build_synthetic_ttc(
        latin_dir / "msyh.ttc",
        upm=1000,
        codepoints=list(range(0x0020, 0x007F)),
    )
    with pytest.raises(SoftBlockError):
        pack_prebuilt_ttc_bundle(
            latin_dir, check_only=True, allow_partial_weights=True
        )
    res_forced = pack_prebuilt_ttc_bundle(
        latin_dir, check_only=True, allow_partial_weights=True, force=True
    )
    assert any("[--force]" in w for w in res_forced.warnings)
