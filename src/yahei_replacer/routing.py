"""Glyph Routing engine: preset categories, Unicode scripts, range parsing, and precedence."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from fontTools import unicodedata as ft_unicodedata

from yahei_replacer.errors import RecipeValidationError

# All 12 ADR-0005 built-in preset categories mapping to inclusive (start, end) ranges.
PRESET_CATEGORIES: dict[str, tuple[tuple[int, int], ...]] = {
    "ascii": ((0x0020, 0x007E),),
    "latin": (
        (0x0080, 0x024F),
        (0x1E00, 0x1EFF),
        (0x2C60, 0x2C7F),
        (0xA720, 0xA7FF),
        (0xAB30, 0xAB6F),
    ),
    "cjk": (
        (0x4E00, 0x9FFF),  # CJK Unified Ideographs
        (0x3400, 0x4DBF),  # CJK Unified Ideographs Extension A
        (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
        (0x2E80, 0x2EFF),  # CJK Radicals Supplement
        (0x2F00, 0x2FDF),  # Kangxi Radicals
        (0x3100, 0x312F),  # Bopomofo
        (0x31A0, 0x31BF),  # Bopomofo Extended
    ),
    "cjk_ext": (
        (0x20000, 0x2A6DF),  # Ext B
        (0x2A700, 0x2B73F),  # Ext C
        (0x2B740, 0x2B81F),  # Ext D
        (0x2B820, 0x2CEAF),  # Ext E
        (0x2CEB0, 0x2EBEF),  # Ext F
        (0x2F800, 0x2FA1F),  # Compatibility Supplement
        (0x30000, 0x3134F),  # Ext G
        (0x31350, 0x323AF),  # Ext H
        (0x2EBF0, 0x2EE5F),  # Ext I
    ),
    "cjk_punct": (
        (0x3000, 0x303F),  # CJK Symbols and Punctuation
        (0xFE10, 0xFE1F),  # Vertical Forms
        (0xFE30, 0xFE4F),  # CJK Compatibility Forms
        (0xFE50, 0xFE6F),  # Small Form Variants
    ),
    "fullwidth": ((0xFF00, 0xFFEF),),
    "kana": (
        (0x3040, 0x309F),  # Hiragana
        (0x30A0, 0x30FF),  # Katakana
        (0x31F0, 0x31FF),  # Katakana Phonetic Extensions
        (0x1B000, 0x1B16F),  # Kana Supplement / Extended
    ),
    "hangul": (
        (0x1100, 0x11FF),  # Hangul Jamo
        (0x3130, 0x318F),  # Hangul Compatibility Jamo
        (0xA960, 0xA97F),  # Hangul Jamo Extended-A
        (0xAC00, 0xD7AF),  # Hangul Syllables
        (0xD7B0, 0xD7FF),  # Hangul Jamo Extended-B
    ),
    "symbols": (
        (0x2000, 0x206F),  # General Punctuation
        (0x2070, 0x209F),  # Superscripts and Subscripts
        (0x20A0, 0x20CF),  # Currency Symbols
        (0x2100, 0x214F),  # Letterlike Symbols
        (0x2150, 0x218F),  # Number Forms
        (0x2190, 0x21FF),  # Arrows
        (0x2200, 0x22FF),  # Mathematical Operators
        (0x2300, 0x23FF),  # Miscellaneous Technical
        (0x2460, 0x24FF),  # Enclosed Alphanumerics
        (0x2600, 0x26FF),  # Miscellaneous Symbols
        (0x2700, 0x27BF),  # Dingbats
        (0x27C0, 0x27EF),  # Misc Mathematical Symbols-A
        (0x2900, 0x297F),  # Supplemental Arrows-B
        (0x2980, 0x29FF),  # Misc Mathematical Symbols-B
        (0x2A00, 0x2AFF),  # Supplemental Math Operators
    ),
    "box_drawing": (
        (0x2500, 0x257F),  # Box Drawing
        (0x2580, 0x259F),  # Block Elements
        (0x25A0, 0x25FF),  # Geometric Shapes
    ),
    "emoji": (
        (0x2600, 0x26FF),
        (0x2700, 0x27BF),
        (0x1F000, 0x1FAFF),
    ),
    "private_use": (
        (0xE000, 0xF8FF),
        (0xF0000, 0xFFFFD),
        (0x100000, 0x10FFFD),
    ),
}

_SCRIPT_ALIASES: dict[str, str] = {
    "latin": "Latn",
    "latn": "Latn",
    "han": "Hani",
    "hani": "Hani",
    "cjk": "Hani",
    "hiragana": "Hira",
    "hira": "Hira",
    "katakana": "Kana",
    "kana": "Kana",
    "hangul": "Hang",
    "hang": "Hang",
    "greek": "Grek",
    "grek": "Grek",
    "cyrillic": "Cyrl",
    "cyrl": "Cyrl",
    "common": "Zyyy",
    "zyyy": "Zyyy",
    "inherited": "Zinh",
    "zinh": "Zinh",
    "unknown": "Zzzz",
    "zzzz": "Zzzz",
    "bopomofo": "Bopo",
    "bopo": "Bopo",
    "arabic": "Arab",
    "arab": "Arab",
    "hebrew": "Hebr",
    "hebr": "Hebr",
    "thai": "Thai",
    "devanagari": "Deva",
    "deva": "Deva",
}

_RANGE_TOKEN_RE = re.compile(r"^(?:U\+|0x|0X)?([0-9A-Fa-f]{1,6})$")
_BACKFILL_KEY = "__backfill__"


def parse_unicode_range(spec: str) -> tuple[int, int]:
    """Parse a Unicode range string such as 'U+4E00-U+9FFF' or 'U+2014'."""
    cleaned = spec.strip().replace("\u2013", "-").replace("\u2014", "-")
    if not cleaned:
        raise RecipeValidationError("Empty Unicode range specification.")

    parts = [part.strip() for part in cleaned.split("-")]
    if len(parts) == 1:
        start_s = end_s = parts[0]
    elif len(parts) == 2:
        start_s, end_s = parts
    else:
        raise RecipeValidationError(f"Invalid Unicode range: {spec!r}")

    m_start = _RANGE_TOKEN_RE.match(start_s)
    m_end = _RANGE_TOKEN_RE.match(end_s)
    if not m_start or not m_end:
        raise RecipeValidationError(f"Invalid Unicode range: {spec!r}")

    start = int(m_start.group(1), 16)
    end = int(m_end.group(1), 16)
    if start > end or end > 0x10FFFF:
        raise RecipeValidationError(
            f"Unicode range out of bounds or inverted: {spec!r}"
        )
    return (start, end)


def normalize_script_name(name: str) -> str:
    """Normalize a Unicode script name or 4-letter ISO 15924 code."""
    key = name.strip().lower().replace(" ", "_")
    if key in _SCRIPT_ALIASES:
        return _SCRIPT_ALIASES[key]
    if len(name.strip()) == 4 and name.strip().isalpha():
        return name.strip().capitalize()
    # Try matching fontTools' script names dynamically.
    try:
        from fontTools.unicodedata import Scripts

        for code, long_name in Scripts.NAMES.items():
            if long_name.lower().replace(" ", "_") == key:
                return code
    except Exception:
        pass
    raise RecipeValidationError(f"Unknown Unicode script name: {name!r}")


def _codepoint_in_ranges(cp: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    for start, end in ranges:
        if start <= cp <= end:
            return True
    return False


@dataclass
class CompiledRoutingRule:
    """Routing rule with pre-parsed ranges, categories, and normalized script codes."""

    layer: str
    weight: str | None = None
    ranges: tuple[tuple[int, int], ...] = ()
    categories: tuple[str, ...] = ()
    scripts: tuple[str, ...] = ()

    def matches_range(self, cp: int) -> bool:
        return _codepoint_in_ranges(cp, self.ranges)

    def matches_category_or_script(self, cp: int, script_code: str) -> bool:
        for cat in self.categories:
            if _codepoint_in_ranges(cp, PRESET_CATEGORIES[cat]):
                return True
        if self.scripts and script_code in self.scripts:
            return True
        return False


@dataclass
class RoutingPlan:
    """Resolved per-layer codepoint assignment for a single weight build."""

    weight: str
    layer_codepoints: dict[str, set[int]] = field(default_factory=dict)
    total_codepoints: int = 0
    unmatched_count: int = 0
    stats: dict[str, int] = field(default_factory=dict)


def resolve_routing(
    weight: str,
    layer_cmaps: dict[str, set[int]],
    rules: list[CompiledRoutingRule],
    fallback: list[str],
    backfill_cmap: set[int] | None = None,
) -> RoutingPlan:
    """Resolve Glyph Routing for one weight build.

    Precedence (ADR-0005):
      1. Explicit `ranges` rules (later rule wins).
      2. Preset `categories` / Unicode `scripts` rules (later rule wins).
      3. User-ordered `fallback` chain.
      4. Opt-in Stock Backfill (`__backfill__`), if provided.
    """
    active_rules = [r for r in rules if r.weight is None or r.weight == weight]

    all_cps: set[int] = set()
    for cps in layer_cmaps.values():
        all_cps.update(cps)
    if backfill_cmap:
        all_cps.update(backfill_cmap)

    assigned: dict[str, set[int]] = {layer_id: set() for layer_id in layer_cmaps}
    if backfill_cmap is not None:
        assigned[_BACKFILL_KEY] = set()

    has_any_rule = bool(active_rules)
    unmatched = 0

    for cp in sorted(all_cps):
        if cp < 0 or cp > 0x10FFFF:
            continue

        chosen_layer: str | None = None
        if has_any_rule:
            # Tier 1: explicit ranges (later rule wins).
            tier1: str | None = None
            tier2: str | None = None
            script_code: str | None = None

            for rule in active_rules:
                if rule.ranges and rule.matches_range(cp):
                    tier1 = rule.layer
                if rule.categories or rule.scripts:
                    if rule.scripts and script_code is None:
                        script_code = ft_unicodedata.script(cp)
                    if rule.matches_category_or_script(cp, script_code or ""):
                        tier2 = rule.layer

            target = tier1 if tier1 is not None else tier2
            if target is not None and cp in layer_cmaps.get(target, ()):
                chosen_layer = target

        if chosen_layer is None:
            for fb_id in fallback:
                if cp in layer_cmaps.get(fb_id, ()):
                    chosen_layer = fb_id
                    break

        if chosen_layer is None and backfill_cmap and cp in backfill_cmap:
            chosen_layer = _BACKFILL_KEY

        if chosen_layer is not None:
            assigned.setdefault(chosen_layer, set()).add(cp)
        else:
            unmatched += 1

    # Prune empty layer entries from final assignment.
    non_empty = {k: v for k, v in assigned.items() if v}
    total = sum(len(v) for v in non_empty.values())
    stats = {k: len(v) for k, v in non_empty.items()}

    return RoutingPlan(
        weight=weight,
        layer_codepoints=non_empty,
        total_codepoints=total,
        unmatched_count=unmatched,
        stats=stats,
    )
