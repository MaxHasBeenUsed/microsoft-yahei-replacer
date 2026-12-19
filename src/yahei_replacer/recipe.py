"""TOML Build Recipe schema parser, CLI shortcuts, overrides, and init templates."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tomllib
from typing import Any

from yahei_replacer.constants import (
    RECIPE_SCHEMA_VERSION,
    WEIGHT_ORDER,
    WEIGHT_SPECS,
)
from yahei_replacer.errors import RecipeValidationError
from yahei_replacer.routing import (
    PRESET_CATEGORIES,
    CompiledRoutingRule,
    normalize_script_name,
    parse_unicode_range,
)


@dataclass
class PipelineConfig:
    """Global font pipeline options."""

    upm: str | int = "auto"
    allow_partial_weights: bool = False
    hinting: str = "none"
    ttfautohint_path: Path | None = None


@dataclass
class ManualMetrics:
    """Explicit manual vertical metrics overrides for one face."""

    ascent: int | None = None
    descent: int | None = None
    line_gap: int | None = None


@dataclass
class MetricsConfig:
    """Vertical metrics and Clipping Guard settings."""

    clipping_guard: str = "warn"
    yahei: ManualMetrics | None = None
    yahei_ui: ManualMetrics | None = None


@dataclass
class BackfillConfig:
    """Opt-in Stock Backfill settings."""

    enabled: bool = False
    source: str | Path = "auto"


@dataclass
class LayerConfig:
    """A single Source Layer contributing glyphs to one or more weights."""

    id: str
    file: Path | None = None
    weights: dict[str, Path] = field(default_factory=dict)
    ui_weights: dict[str, Path] = field(default_factory=dict)
    face: int | None = None
    wght: float | dict[str, float] | None = None
    scale: float = 1.0
    baseline_y: int = 0

    def path_for_weight(self, weight: str) -> Path | None:
        if weight in self.weights:
            return self.weights[weight]
        return self.file

    def ui_path_for_weight(self, weight: str) -> Path | None:
        return self.ui_weights.get(weight)

    def wght_for_weight(self, weight: str) -> float | None:
        if self.wght is None:
            return None
        if isinstance(self.wght, dict):
            return self.wght.get(weight)
        return float(self.wght)


@dataclass
class RoutingRule:
    """Declarative Glyph Routing rule parsed from a Build Recipe."""

    layer: str
    weight: str | None = None
    categories: tuple[str, ...] = ()
    scripts: tuple[str, ...] = ()
    ranges: tuple[str, ...] = ()

    def compile(self) -> CompiledRoutingRule:
        parsed_ranges = tuple(parse_unicode_range(r) for r in self.ranges)
        norm_scripts = tuple(normalize_script_name(s) for s in self.scripts)
        return CompiledRoutingRule(
            layer=self.layer,
            weight=self.weight,
            ranges=parsed_ranges,
            categories=self.categories,
            scripts=norm_scripts,
        )


@dataclass
class BuildRecipe:
    """Complete parsed Build Recipe ready for compilation."""

    schema_version: int = RECIPE_SCHEMA_VERSION
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)
    metrics: MetricsConfig = field(default_factory=MetricsConfig)
    backfill: BackfillConfig = field(default_factory=BackfillConfig)
    layers: list[LayerConfig] = field(default_factory=list)
    routing: list[RoutingRule] = field(default_factory=list)
    fallback: list[str] = field(default_factory=list)
    fallback_by_weight: dict[str, list[str]] = field(default_factory=dict)
    source_path: Path | None = None

    def layer_map(self) -> dict[str, LayerConfig]:
        return {layer.id: layer for layer in self.layers}

    def fallback_for_weight(self, weight: str) -> list[str]:
        if weight in self.fallback_by_weight:
            return list(self.fallback_by_weight[weight])
        return list(self.fallback)

    def summary(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "source_recipe": str(self.source_path) if self.source_path else None,
            "pipeline": {
                "upm": self.pipeline.upm,
                "allow_partial_weights": self.pipeline.allow_partial_weights,
                "hinting": self.pipeline.hinting,
                "ttfautohint_path": (
                    str(self.pipeline.ttfautohint_path)
                    if self.pipeline.ttfautohint_path
                    else None
                ),
            },
            "metrics": {
                "clipping_guard": self.metrics.clipping_guard,
            },
            "backfill": {
                "enabled": self.backfill.enabled,
                "source": str(self.backfill.source),
            },
            "layers": [
                {
                    "id": layer.id,
                    "file": str(layer.file) if layer.file else None,
                    "weights": {k: str(v) for k, v in layer.weights.items()},
                    "ui_weights": {k: str(v) for k, v in layer.ui_weights.items()},
                    "face": layer.face,
                    "scale": layer.scale,
                    "baseline_y": layer.baseline_y,
                }
                for layer in self.layers
            ],
            "routing_rule_count": len(self.routing),
            "fallback": list(self.fallback),
        }


def _resolve_relative(raw_path: str, base_dir: Path) -> Path:
    p = Path(raw_path)
    if p.is_absolute():
        return p
    return (base_dir / p).resolve()


def _parse_manual_metrics(data: Any, label: str) -> ManualMetrics | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise RecipeValidationError(f"[{label}] must be a table.")
    ascent = data.get("ascent")
    descent = data.get("descent")
    line_gap = data.get("line_gap")
    for key, val in (("ascent", ascent), ("descent", descent), ("line_gap", line_gap)):
        if val is not None and (isinstance(val, bool) or not isinstance(val, int)):
            raise RecipeValidationError(f"[{label}].{key} must be an integer.")
    if ascent is not None and ascent <= 0:
        raise RecipeValidationError(f"[{label}].ascent must be positive.")
    return ManualMetrics(ascent=ascent, descent=descent, line_gap=line_gap)


def _validate_weight_name(weight: str, context: str) -> str:
    w = weight.strip().lower()
    if w not in WEIGHT_SPECS:
        raise RecipeValidationError(
            f"Invalid weight {weight!r} in {context}; expected one of {WEIGHT_ORDER}."
        )
    return w


def _validate_recipe(recipe: BuildRecipe) -> None:
    if recipe.schema_version != RECIPE_SCHEMA_VERSION:
        raise RecipeValidationError(
            f"Unsupported recipe schema_version {recipe.schema_version!r}; "
            f"expected {RECIPE_SCHEMA_VERSION}."
        )

    upm = recipe.pipeline.upm
    if upm != "auto":
        if isinstance(upm, bool) or not isinstance(upm, int) or upm < 16 or upm > 16384:
            raise RecipeValidationError(
                f"Invalid pipeline.upm {upm!r}; expected 'auto' or an integer in 16..16384."
            )

    if recipe.pipeline.hinting not in ("none", "ttfautohint"):
        raise RecipeValidationError(
            f"Invalid pipeline.hinting {recipe.pipeline.hinting!r}; "
            "expected 'none' or 'ttfautohint'."
        )

    if recipe.metrics.clipping_guard not in ("warn", "expand-to-fit"):
        raise RecipeValidationError(
            f"Invalid metrics.clipping_guard {recipe.metrics.clipping_guard!r}; "
            "expected 'warn' or 'expand-to-fit'."
        )

    if not recipe.layers:
        raise RecipeValidationError("Recipe must define at least one [[layers]] entry.")

    seen_ids: set[str] = set()
    for layer in recipe.layers:
        if not layer.id or not isinstance(layer.id, str):
            raise RecipeValidationError("Each [[layers]] entry must have a non-empty string id.")
        if layer.id in seen_ids:
            raise RecipeValidationError(f"Duplicate layer id: {layer.id!r}")
        seen_ids.add(layer.id)

        if layer.file is None and not layer.weights:
            raise RecipeValidationError(
                f"Layer {layer.id!r} must specify either 'file' or 'weights'."
            )
        if layer.scale <= 0:
            raise RecipeValidationError(
                f"Layer {layer.id!r} scale must be > 0, got {layer.scale!r}."
            )
        if layer.face is not None and (
            isinstance(layer.face, bool) or not isinstance(layer.face, int) or layer.face < 0
        ):
            raise RecipeValidationError(
                f"Layer {layer.id!r} face must be a non-negative integer."
            )

    for rule in recipe.routing:
        if rule.layer not in seen_ids:
            raise RecipeValidationError(
                f"Routing rule references unknown layer id: {rule.layer!r}"
            )
        if rule.weight is not None:
            _validate_weight_name(rule.weight, "[[routing]]")
        if not (rule.categories or rule.scripts or rule.ranges):
            raise RecipeValidationError(
                f"Routing rule for layer {rule.layer!r} must specify at least one of "
                "'categories', 'scripts', or 'ranges'."
            )
        for cat in rule.categories:
            if cat not in PRESET_CATEGORIES:
                valid = ", ".join(sorted(PRESET_CATEGORIES))
                raise RecipeValidationError(
                    f"Unknown routing category {cat!r}. Valid categories: {valid}"
                )
        # Validate ranges and scripts eagerly.
        rule.compile()

    for fb_id in recipe.fallback:
        if fb_id not in seen_ids:
            raise RecipeValidationError(
                f"fallback references unknown layer id: {fb_id!r}"
            )
    for w, fb_list in recipe.fallback_by_weight.items():
        _validate_weight_name(w, "fallback_by_weight")
        for fb_id in fb_list:
            if fb_id not in seen_ids:
                raise RecipeValidationError(
                    f"fallback_by_weight.{w} references unknown layer id: {fb_id!r}"
                )


def load_recipe(path: Path) -> BuildRecipe:
    """Load and validate a TOML Build Recipe, resolving relative paths against the file dir."""
    resolved = path.resolve()
    if not resolved.exists():
        raise RecipeValidationError(f"Recipe file not found: {resolved}")
    try:
        with resolved.open("rb") as fh:
            raw = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RecipeValidationError(f"Failed to parse recipe {resolved}: {exc}") from exc

    base_dir = resolved.parent
    schema_version = raw.get("schema_version")
    if schema_version is None or isinstance(schema_version, bool) or not isinstance(schema_version, int):
        raise RecipeValidationError("Recipe must specify integer schema_version = 1.")

    pipe_raw = raw.get("pipeline", {})
    if not isinstance(pipe_raw, dict):
        raise RecipeValidationError("[pipeline] must be a table.")
    hint_path_raw = pipe_raw.get("ttfautohint_path")
    pipeline = PipelineConfig(
        upm=pipe_raw.get("upm", "auto"),
        allow_partial_weights=bool(pipe_raw.get("allow_partial_weights", False)),
        hinting=str(pipe_raw.get("hinting", "none")),
        ttfautohint_path=(
            _resolve_relative(str(hint_path_raw), base_dir)
            if hint_path_raw
            else None
        ),
    )

    metrics_raw = raw.get("metrics", {})
    if not isinstance(metrics_raw, dict):
        raise RecipeValidationError("[metrics] must be a table.")
    metrics = MetricsConfig(
        clipping_guard=str(metrics_raw.get("clipping_guard", "warn")),
        yahei=_parse_manual_metrics(metrics_raw.get("yahei"), "metrics.yahei"),
        yahei_ui=_parse_manual_metrics(metrics_raw.get("yahei_ui"), "metrics.yahei_ui"),
    )

    bf_raw = raw.get("backfill", {})
    if not isinstance(bf_raw, dict):
        raise RecipeValidationError("[backfill] must be a table.")
    bf_source_raw = str(bf_raw.get("source", "auto"))
    bf_source: str | Path = (
        "auto" if bf_source_raw == "auto" else _resolve_relative(bf_source_raw, base_dir)
    )
    backfill = BackfillConfig(
        enabled=bool(bf_raw.get("enabled", False)),
        source=bf_source,
    )

    layers_raw = raw.get("layers", [])
    if not isinstance(layers_raw, list):
        raise RecipeValidationError("[[layers]] must be an array of tables.")
    layers: list[LayerConfig] = []
    for item in layers_raw:
        if not isinstance(item, dict):
            raise RecipeValidationError("Each [[layers]] entry must be a table.")
        layer_id = item.get("id", "")
        file_raw = item.get("file")
        file_path = _resolve_relative(str(file_raw), base_dir) if file_raw else None

        weights: dict[str, Path] = {}
        weights_raw = item.get("weights", {})
        if weights_raw:
            if not isinstance(weights_raw, dict):
                raise RecipeValidationError(f"Layer {layer_id!r} 'weights' must be a table.")
            for w_name, w_file in weights_raw.items():
                nw = _validate_weight_name(str(w_name), f"layer {layer_id!r} weights")
                weights[nw] = _resolve_relative(str(w_file), base_dir)

        ui_weights: dict[str, Path] = {}
        ui_raw = item.get("ui_weights", {})
        if ui_raw:
            if not isinstance(ui_raw, dict):
                raise RecipeValidationError(f"Layer {layer_id!r} 'ui_weights' must be a table.")
            for w_name, w_file in ui_raw.items():
                nw = _validate_weight_name(str(w_name), f"layer {layer_id!r} ui_weights")
                ui_weights[nw] = _resolve_relative(str(w_file), base_dir)

        wght_raw = item.get("wght")
        wght: float | dict[str, float] | None = None
        if isinstance(wght_raw, dict):
            wght = {
                _validate_weight_name(str(k), f"layer {layer_id!r} wght"): float(v)
                for k, v in wght_raw.items()
            }
        elif wght_raw is not None:
            if isinstance(wght_raw, bool) or not isinstance(wght_raw, (int, float)):
                raise RecipeValidationError(
                    f"Layer {layer_id!r} 'wght' must be a number or weight table."
                )
            wght = float(wght_raw)

        scale_raw = item.get("scale", 1.0)
        if isinstance(scale_raw, bool) or not isinstance(scale_raw, (int, float)):
            raise RecipeValidationError(f"Layer {layer_id!r} 'scale' must be numeric.")
        baseline_raw = item.get("baseline_y", 0)
        if isinstance(baseline_raw, bool) or not isinstance(baseline_raw, int):
            raise RecipeValidationError(
                f"Layer {layer_id!r} 'baseline_y' must be an integer."
            )

        layers.append(
            LayerConfig(
                id=str(layer_id),
                file=file_path,
                weights=weights,
                ui_weights=ui_weights,
                face=item.get("face"),
                wght=wght,
                scale=float(scale_raw),
                baseline_y=int(baseline_raw),
            )
        )

    routing_raw = raw.get("routing", [])
    if not isinstance(routing_raw, list):
        raise RecipeValidationError("[[routing]] must be an array of tables.")
    routing: list[RoutingRule] = []
    for item in routing_raw:
        if not isinstance(item, dict):
            raise RecipeValidationError("Each [[routing]] entry must be a table.")
        w_val = item.get("weight")
        routing.append(
            RoutingRule(
                layer=str(item.get("layer", "")),
                weight=str(w_val).strip().lower() if w_val is not None else None,
                categories=tuple(str(c) for c in item.get("categories", ())),
                scripts=tuple(str(s) for s in item.get("scripts", ())),
                ranges=tuple(str(r) for r in item.get("ranges", ())),
            )
        )

    fallback_raw = raw.get("fallback", [])
    if not isinstance(fallback_raw, list):
        raise RecipeValidationError("fallback must be a list of layer IDs.")
    fallback = [str(item) for item in fallback_raw]
    if not fallback and layers:
        fallback = [layer.id for layer in layers]

    fb_by_weight_raw = raw.get("fallback_by_weight", {})
    if not isinstance(fb_by_weight_raw, dict):
        raise RecipeValidationError("fallback_by_weight must be a table.")
    fallback_by_weight = {
        str(k).strip().lower(): [str(x) for x in v]
        for k, v in fb_by_weight_raw.items()
    }

    recipe = BuildRecipe(
        schema_version=schema_version,
        pipeline=pipeline,
        metrics=metrics,
        backfill=backfill,
        layers=layers,
        routing=routing,
        fallback=fallback,
        fallback_by_weight=fallback_by_weight,
        source_path=resolved,
    )
    _validate_recipe(recipe)
    return recipe


def recipe_from_cli_shortcuts(
    *,
    font: Path | None = None,
    regular: Path | None = None,
    bold: Path | None = None,
    light: Path | None = None,
    face: int | None = None,
) -> BuildRecipe:
    """Build a minimal BuildRecipe from concise single-font or 3-weight CLI flags."""
    if font is not None and any(x is not None for x in (regular, bold, light)):
        raise RecipeValidationError(
            "Do not combine --font with --regular/--bold/--light."
        )
    if font is None and not any(x is not None for x in (regular, bold, light)):
        raise RecipeValidationError(
            "Provide either a recipe TOML file, --font, or --regular/--bold/--light."
        )

    if font is not None:
        layer = LayerConfig(id="main", file=font.resolve(), face=face)
    else:
        weights: dict[str, Path] = {}
        if regular is not None:
            weights["regular"] = regular.resolve()
        if bold is not None:
            weights["bold"] = bold.resolve()
        if light is not None:
            weights["light"] = light.resolve()
        layer = LayerConfig(id="main", weights=weights, face=face)

    recipe = BuildRecipe(layers=[layer], fallback=["main"])
    _validate_recipe(recipe)
    return recipe


def apply_cli_overrides(
    recipe: BuildRecipe,
    *,
    allow_partial_weights: bool = False,
    upm: str | None = None,
    hinting: str | None = None,
    ttfautohint_path: Path | None = None,
    clipping_guard: str | None = None,
    backfill: bool | None = None,
    backfill_source: str | None = None,
) -> BuildRecipe:
    """Apply CLI flags on top of a loaded or shortcut BuildRecipe non-destructively."""
    if allow_partial_weights:
        recipe.pipeline.allow_partial_weights = True
    if upm is not None:
        if upm == "auto":
            recipe.pipeline.upm = "auto"
        else:
            try:
                recipe.pipeline.upm = int(upm)
            except ValueError as exc:
                raise RecipeValidationError(
                    f"Invalid --upm value {upm!r}; expected 'auto' or an integer."
                ) from exc
    if hinting is not None:
        recipe.pipeline.hinting = hinting
    if ttfautohint_path is not None:
        recipe.pipeline.ttfautohint_path = ttfautohint_path.resolve()
    if clipping_guard is not None:
        recipe.metrics.clipping_guard = clipping_guard
    if backfill is not None:
        recipe.backfill.enabled = backfill
    if backfill_source is not None:
        recipe.backfill.source = (
            "auto" if backfill_source == "auto" else Path(backfill_source).resolve()
        )
    _validate_recipe(recipe)
    return recipe


def render_init_recipe(template: str = "single") -> str:
    """Return a documented starter TOML Build Recipe template."""
    if template == "single":
        return """\
schema_version = 1

[pipeline]
upm = "auto"
allow_partial_weights = false
hinting = "none"
# ttfautohint_path = "C:/tools/ttfautohint.exe"

[metrics]
clipping_guard = "warn" # "warn" | "expand-to-fit"

[backfill]
enabled = false
source = "auto" # "auto" | path to clean stock .ttc directory

[[layers]]
id = "main"
scale = 1.0
baseline_y = 0
# Option A: single variable font (auto-instances wght 400/700/290)
file = "./fonts/MyFont-VF.ttf"
# Option B: static per-weight files
# face = 0
# [layers.weights]
# regular = "./fonts/MyFont-Regular.ttf"
# bold = "./fonts/MyFont-Bold.ttf"
# light = "./fonts/MyFont-Light.ttf"

fallback = ["main"]
"""
    if template == "multi":
        return """\
schema_version = 1

[pipeline]
upm = "auto"
allow_partial_weights = false
hinting = "none"

[metrics]
clipping_guard = "warn" # "warn" | "expand-to-fit"

# Optional manual metric overrides:
# [metrics.yahei]
# ascent = 2167
# descent = -536
# line_gap = 0
# [metrics.yahei_ui]
# ascent = 2080
# descent = -521
# line_gap = 0

[backfill]
enabled = false
source = "auto"

[[layers]]
id = "latin"
scale = 1.0
baseline_y = 0
[layers.weights]
regular = "./fonts/Latin-Regular.ttf"
bold = "./fonts/Latin-Bold.ttf"
light = "./fonts/Latin-Light.ttf"

[[layers]]
id = "cjk"
scale = 1.0
baseline_y = 0
[layers.weights]
regular = "./fonts/CJK-Regular.otf"
bold = "./fonts/CJK-Bold.otf"
light = "./fonts/CJK-Light.otf"

[[routing]]
layer = "latin"
categories = ["ascii", "latin"]

[[routing]]
layer = "cjk"
categories = ["cjk", "cjk_ext", "cjk_punct", "fullwidth", "kana", "hangul"]

[[routing]]
layer = "latin"
ranges = ["U+2014", "U+2026"]

fallback = ["cjk", "latin"]
"""
    raise RecipeValidationError(
        f"Unknown template {template!r}; expected 'single' or 'multi'."
    )
