"""Tests for TOML Build Recipe parsing, CLI shortcuts/overrides, and Glyph Routing."""

from __future__ import annotations

from pathlib import Path

import pytest

from yahei_replacer.errors import RecipeValidationError
from yahei_replacer.recipe import (
    apply_cli_overrides,
    load_recipe,
    recipe_from_cli_shortcuts,
    render_init_recipe,
)
from yahei_replacer.routing import (
    PRESET_CATEGORIES,
    CompiledRoutingRule,
    normalize_script_name,
    parse_unicode_range,
    resolve_routing,
)


def test_init_recipe_templates_parse_cleanly(tmp_path: Path) -> None:
    expected_fallback = {"single": ["main"], "multi": ["cjk", "latin"]}
    for template in ("single", "multi"):
        text = render_init_recipe(template)
        recipe_path = tmp_path / f"{template}.toml"
        recipe_path.write_text(text, encoding="utf-8")
        recipe = load_recipe(recipe_path)
        assert recipe.schema_version == 1
        assert recipe.layers
        assert recipe.fallback == expected_fallback[template]


def test_recipe_example_toml_parses_cleanly() -> None:
    example_path = Path(__file__).resolve().parent.parent / "recipe.example.toml"
    recipe = load_recipe(example_path)
    assert recipe.schema_version == 1
    assert recipe.fallback == ["cjk", "latin"]
    assert len(recipe.layers) == 2
    assert len(recipe.routing) == 4


def test_recipe_relative_paths_resolve_against_recipe_dir(tmp_path: Path) -> None:
    sub = tmp_path / "recipes"
    sub.mkdir()
    recipe_path = sub / "build.toml"
    recipe_path.write_text(
        """
schema_version = 1

[backfill]
enabled = true
source = "./stock"

[[layers]]
id = "main"
file = "./fonts/MyFont.ttf"

fallback = ["main"]
""",
        encoding="utf-8",
    )
    recipe = load_recipe(recipe_path)
    assert recipe.layers[0].file == (sub / "fonts" / "MyFont.ttf").resolve()
    assert recipe.backfill.source == (sub / "stock").resolve()


def test_cli_overrides_are_nondestructive() -> None:
    recipe = recipe_from_cli_shortcuts(font=Path("demo.ttf"))
    assert recipe.pipeline.allow_partial_weights is False
    assert recipe.pipeline.upm == "auto"

    apply_cli_overrides(
        recipe,
        allow_partial_weights=True,
        upm="2048",
        clipping_guard="expand-to-fit",
        backfill=True,
        backfill_source="auto",
    )
    assert recipe.pipeline.allow_partial_weights is True
    assert recipe.pipeline.upm == 2048
    assert recipe.metrics.clipping_guard == "expand-to-fit"
    assert recipe.backfill.enabled is True
    assert recipe.backfill.source == "auto"


def test_invalid_recipe_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text(
        """
schema_version = 1
[[layers]]
id = "a"
file = "a.ttf"
[[routing]]
layer = "missing"
categories = ["ascii"]
""",
        encoding="utf-8",
    )
    with pytest.raises(RecipeValidationError, match="unknown layer id"):
        load_recipe(bad)


def test_all_12_preset_categories_exist() -> None:
    expected = {
        "ascii",
        "latin",
        "cjk",
        "cjk_ext",
        "cjk_punct",
        "fullwidth",
        "kana",
        "hangul",
        "symbols",
        "box_drawing",
        "emoji",
        "private_use",
    }
    assert set(PRESET_CATEGORIES.keys()) == expected


def test_parse_unicode_range_variants() -> None:
    assert parse_unicode_range("U+4E00-U+9FFF") == (0x4E00, 0x9FFF)
    assert parse_unicode_range("U+4E00-9FFF") == (0x4E00, 0x9FFF)
    assert parse_unicode_range("0x20-0x7E") == (0x20, 0x7E)
    assert parse_unicode_range("U+2014") == (0x2014, 0x2014)
    with pytest.raises(RecipeValidationError):
        parse_unicode_range("U+9FFF-U+4E00")


def test_normalize_script_name() -> None:
    assert normalize_script_name("Latin") == "Latn"
    assert normalize_script_name("CJK") == "Hani"
    assert normalize_script_name("hiragana") == "Hira"
    assert normalize_script_name("Cyrl") == "Cyrl"
    with pytest.raises(RecipeValidationError):
        normalize_script_name("NotAScriptAtAll")


def test_routing_precedence_ranges_over_categories_later_wins_and_fallback() -> None:
    layer_cmaps = {
        "latin": {0x0041, 0x0042, 0x2014},
        "cjk": {0x0041, 0x2014, 0x4E00, 0x4E01},
        "override": {0x4E01},
    }
    rules = [
        # Category rule assigns CJK to cjk.
        CompiledRoutingRule(layer="cjk", categories=("cjk",)),
        # Later category rule overrides ascii to latin.
        CompiledRoutingRule(layer="latin", categories=("ascii",)),
        # Range rule beats category rule even if declared earlier than another category rule!
        CompiledRoutingRule(layer="override", ranges=((0x4E01, 0x4E01),)),
        CompiledRoutingRule(layer="cjk", categories=("cjk",)),
        # Later range rule overrides earlier range rule on U+2014.
        CompiledRoutingRule(layer="cjk", ranges=((0x2014, 0x2014),)),
        CompiledRoutingRule(layer="latin", ranges=((0x2014, 0x2014),)),
        # Rule targets missing glyph in override (0x4E02) -> falls back to backfill.
        CompiledRoutingRule(layer="override", ranges=((0x4E02, 0x4E02),)),
    ]
    backfill = {0x4E02, 0x4E03}

    plan = resolve_routing(
        "regular",
        layer_cmaps,
        rules,
        fallback=["cjk", "latin"],
        backfill_cmap=backfill,
    )
    assert 0x0041 in plan.layer_codepoints["latin"]
    assert 0x2014 in plan.layer_codepoints["latin"]
    assert 0x4E00 in plan.layer_codepoints["cjk"]
    assert 0x4E01 in plan.layer_codepoints["override"]
    assert 0x4E02 in plan.layer_codepoints["__backfill__"]
    assert 0x4E03 in plan.layer_codepoints["__backfill__"]
