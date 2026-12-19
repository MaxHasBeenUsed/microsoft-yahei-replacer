"""Font inspection, normalization, Glyph Routing merge, validation, and Font Bundle writer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

from fontTools.merge import Merger
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.subset import Options as SubsetOptions
from fontTools.subset import Subsetter
from fontTools.ttLib import TTCollection, TTFont, newTable, scaleUpem
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from fontTools.ttLib.tables._g_l_y_f import GlyphCoordinates
from fontTools.ttLib.tables._n_a_m_e import table__n_a_m_e
from fontTools.varLib import instancer

from yahei_replacer.constants import (
    BUNDLE_SCHEMA_VERSION,
    DEFAULT_NORMALIZED_UPM,
    MAX_TTF_GLYPHS,
    OS2_CP936_BIT,
    OS2_FS_SELECTION_USE_TYPO_METRICS,
    TYPO_ASCENT_RATIO,
    TYPO_DESCENT_RATIO,
    TYPO_LINE_GAP_RATIO,
    WEIGHT_ORDER,
    WEIGHT_SPECS,
    WINDOWS_FONTS_DIR,
    YAHEI_UI_WIN_ASCENT_RATIO,
    YAHEI_UI_WIN_DESCENT_RATIO,
    YAHEI_WIN_ASCENT_RATIO,
    YAHEI_WIN_DESCENT_RATIO,
    WeightSpec,
)
from yahei_replacer.errors import HardBlockError, SoftBlockError
from yahei_replacer.recipe import BuildRecipe, LayerConfig, ManualMetrics
from yahei_replacer.routing import resolve_routing

_HINTING_AND_BITMAP_TABLES: tuple[str, ...] = (
    "fpgm",
    "prep",
    "cvt ",
    "VDMX",
    "hdmx",
    "LTSH",
    "EBDT",
    "EBLC",
    "EBSC",
    "CBDT",
    "CBLC",
    "sbix",
    "DSIG",
)

_PRINTABLE_ASCII: frozenset[int] = frozenset(range(0x0020, 0x007F))
_BACKFILL_KEY = "__backfill__"
_CUSTOM_SIGNATURES = ("fontcreator", "yahei-replacer", "misans")


@dataclass
class WeightBuildReport:
    """Summary of one weight build for --check output and Bundle Manifest."""

    weight: str
    filename: str
    custom_filename: str
    upm: int
    glyph_count: int
    mapped_codepoints: int
    hinting_retained: bool
    routing_stats: dict[str, int] = field(default_factory=dict)
    clipping_core_overflows: int = 0
    clipping_outlier_overflows: int = 0
    metrics_yahei: dict[str, int] = field(default_factory=dict)
    metrics_yahei_ui: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


@dataclass
class BuildResult:
    """Result returned by build_bundle."""

    check_only: bool
    out_dir: Path | None
    included_weights: list[str]
    weights: dict[str, WeightBuildReport]
    warnings: list[str]
    bundle_manifest: dict[str, Any] | None = None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_ttc_count(path: Path) -> int:
    with path.open("rb") as fh:
        header = fh.read(12)
    if len(header) >= 12 and header[:4] == b"ttcf":
        return int.from_bytes(header[8:12], "big")
    return 0


def _read_best_name(name_table: table__n_a_m_e | None, name_id: int) -> str:
    if name_table is None:
        return ""
    for lang_id in (0x0409, 0x0804):
        rec = name_table.getName(name_id, 3, 1, lang_id)
        if rec is not None:
            try:
                return rec.toUnicode()
            except Exception:
                continue
    for rec in name_table.names:
        if rec.nameID == name_id:
            try:
                return rec.toUnicode()
            except Exception:
                continue
    return ""


def _has_gsub_vert(font: TTFont) -> bool:
    if "GSUB" not in font:
        return False
    table = font["GSUB"].table
    if not getattr(table, "FeatureList", None):
        return False
    return any(
        rec.FeatureTag == "vert" for rec in table.FeatureList.FeatureRecord
    )


def _describe_ttfont(font: TTFont, face_index: int) -> dict[str, Any]:
    name_tbl = font["name"] if "name" in font else None
    head = font["head"]
    os2 = font["OS/2"] if "OS/2" in font else None
    cmap = font.getBestCmap() or {}
    cps = set(cmap.keys())

    if "CFF2" in font:
        outline = "CFF2"
    elif "CFF " in font:
        outline = "CFF"
    elif "glyf" in font:
        outline = "glyf"
    else:
        outline = "unknown"

    axes: list[dict[str, float | str]] = []
    if "fvar" in font:
        for axis in font["fvar"].axes:
            axes.append(
                {
                    "tag": axis.axisTag,
                    "min": float(axis.minValue),
                    "default": float(axis.defaultValue),
                    "max": float(axis.maxValue),
                }
            )

    ascii_count = sum(1 for cp in cps if 0x0020 <= cp <= 0x007E)
    cjk_count = sum(1 for cp in cps if 0x4E00 <= cp <= 0x9FFF)
    cjk_ext_a_count = sum(1 for cp in cps if 0x3400 <= cp <= 0x4DBF)
    smp_count = sum(1 for cp in cps if cp > 0xFFFF)

    return {
        "index": face_index,
        "family": _read_best_name(name_tbl, 1),
        "subfamily": _read_best_name(name_tbl, 2),
        "full_name": _read_best_name(name_tbl, 4),
        "version": _read_best_name(name_tbl, 5),
        "postscript_name": _read_best_name(name_tbl, 6),
        "copyright": _read_best_name(name_tbl, 0),
        "manufacturer": _read_best_name(name_tbl, 8),
        "outline_format": outline,
        "units_per_em": int(head.unitsPerEm),
        "font_revision": round(float(head.fontRevision), 4),
        "num_glyphs": int(font["maxp"].numGlyphs),
        "has_var_axes": bool(axes),
        "axes": axes,
        "has_varc": "VARC" in font,
        "has_hinting": any(tag in font for tag in ("fpgm", "prep", "cvt ")),
        "has_gsub_vert": _has_gsub_vert(font),
        "os2": (
            {
                "version": int(os2.version),
                "weight_class": int(os2.usWeightClass),
                "fs_selection": int(os2.fsSelection),
                "use_typo_metrics": bool(
                    os2.fsSelection & OS2_FS_SELECTION_USE_TYPO_METRICS
                ),
                "us_win_ascent": int(os2.usWinAscent),
                "us_win_descent": int(os2.usWinDescent),
                "s_typo_ascender": int(os2.sTypoAscender),
                "s_typo_descender": int(os2.sTypoDescender),
                "s_typo_line_gap": int(os2.sTypoLineGap),
                "cp936": bool(os2.ulCodePageRange1 & OS2_CP936_BIT),
            }
            if os2 is not None
            else None
        ),
        "coverage": {
            "total": len(cps),
            "printable_ascii": ascii_count,
            "cjk_unified": cjk_count,
            "cjk_ext_a": cjk_ext_a_count,
            "smp": smp_count,
        },
    }


def inspect_font(path: Path) -> dict[str, Any]:
    """Read-only probe of a font file or TTC/OTC collection."""
    resolved = path.resolve()
    if not resolved.exists():
        raise HardBlockError(f"Font file not found: {resolved}")
    try:
        ttc_count = _detect_ttc_count(resolved)
        faces: list[dict[str, Any]] = []
        if ttc_count > 0:
            for idx in range(ttc_count):
                with TTFont(resolved, fontNumber=idx, lazy=True) as font:
                    faces.append(_describe_ttfont(font, idx))
        else:
            with TTFont(resolved, lazy=True) as font:
                faces.append(_describe_ttfont(font, 0))
    except Exception as exc:
        raise HardBlockError(f"Corrupt or unreadable font file {resolved}: {exc}") from exc

    return {
        "path": str(resolved),
        "size_bytes": resolved.stat().st_size,
        "is_collection": ttc_count > 0,
        "face_count": len(faces),
        "faces": faces,
    }


def is_clean_stock_yahei(
    path: Path, is_winsxs_hardlinked: bool | None = None
) -> tuple[bool, str]:
    """Determine whether a TTC file looks like an unmodified stock Windows YaHei."""
    if not path.exists():
        return False, "file missing"
    try:
        info = inspect_font(path)
    except HardBlockError as exc:
        return False, str(exc)

    if not info["is_collection"] or info["face_count"] != 2:
        return False, f"expected 2-face TTC, got {info['face_count']} face(s)"

    f0, f1 = info["faces"][0], info["faces"][1]
    fam0 = f0["family"].lower()
    fam1 = f1["family"].lower()
    if not fam0.startswith("microsoft yahei") or "ui" in fam0:
        return False, f"unexpected face[0] family {f0['family']!r} (expected Microsoft YaHei)"
    if "microsoft yahei ui" not in fam1:
        return False, f"unexpected face[1] family {f1['family']!r} (expected Microsoft YaHei UI)"
    if f0["units_per_em"] != 2048 or f1["units_per_em"] != 2048:
        return False, f"unexpected UPM {f0['units_per_em']}/{f1['units_per_em']} (expected 2048)"

    combined_meta = " ".join(
        [
            f0["version"],
            f1["version"],
            f0["copyright"],
            f1["copyright"],
            f0["manufacturer"],
            f1["manufacturer"],
        ]
    ).lower()
    for sig in _CUSTOM_SIGNATURES:
        if sig in combined_meta:
            return False, f"custom font signature detected ({sig!r})"

    if "microsoft" not in combined_meta and "founder" not in combined_meta:
        return False, "missing Microsoft/Founder copyright or manufacturer metadata"

    if is_winsxs_hardlinked is False:
        return True, "clean stock OpenType metadata (non-hardlinked copy)"
    return True, "clean stock YaHei verified"


def load_single_face(path: Path, face_index: int | None = None) -> TTFont:
    """Load one face from a font file or collection, blocking ambiguous TTC/OTC inputs."""
    resolved = path.resolve()
    if not resolved.exists():
        raise HardBlockError(f"Font file not found: {resolved}")
    try:
        ttc_count = _detect_ttc_count(resolved)
    except OSError as exc:
        raise HardBlockError(f"Cannot read font file {resolved}: {exc}") from exc

    if ttc_count > 1 and face_index is None:
        raise HardBlockError(
            f"Ambiguous multi-face collection {resolved} ({ttc_count} faces). "
            "Specify 'face = <index>' (run `yahei-replacer inspect` to list faces)."
        )
    if ttc_count > 0:
        idx = 0 if face_index is None else face_index
        if idx < 0 or idx >= ttc_count:
            raise HardBlockError(
                f"Face index {idx} out of range for {resolved} ({ttc_count} faces)."
            )
        try:
            return TTFont(resolved, fontNumber=idx)
        except Exception as exc:
            raise HardBlockError(
                f"Corrupt or unreadable collection face {idx} in {resolved}: {exc}"
            ) from exc

    if face_index not in (None, 0):
        raise HardBlockError(
            f"Face index {face_index} requested for non-collection font {resolved}."
        )
    try:
        return TTFont(resolved)
    except Exception as exc:
        raise HardBlockError(f"Corrupt or unreadable font file {resolved}: {exc}") from exc


def instance_variable_font(
    font: TTFont, target_wght: float, warnings: list[str], label: str
) -> TTFont:
    """Instantiate a variable font to a static face at the requested wght coordinate."""
    if "VARC" in font:
        raise HardBlockError(
            f"Unsupported VarComponent (VARC) variable font table in {label}."
        )
    if "fvar" not in font:
        return font

    axis_coords: dict[str, float] = {}
    for axis in font["fvar"].axes:
        if axis.axisTag == "wght":
            clamped = max(axis.minValue, min(axis.maxValue, target_wght))
            if clamped != target_wght:
                warnings.append(
                    f"{label}: requested wght={target_wght} clamped to axis range "
                    f"[{axis.minValue}, {axis.maxValue}] -> {clamped}."
                )
            axis_coords["wght"] = float(clamped)
        else:
            axis_coords[axis.axisTag] = float(axis.defaultValue)

    try:
        static_font = instancer.instantiateVariableFont(
            font,
            axis_coords,
            inplace=False,
            downgradeCFF2=("CFF2" in font),
            static=True,
        )
    except NotImplementedError as exc:
        raise HardBlockError(
            f"Unsupported variable font feature in {label}: {exc}"
        ) from exc
    except Exception as exc:
        raise HardBlockError(
            f"Failed to instantiate variable font {label}: {exc}"
        ) from exc

    warnings.append(f"{label}: instantiated variable font at {axis_coords}.")
    return static_font


def convert_cff_to_glyf(font: TTFont, warnings: list[str], label: str) -> TTFont:
    """Convert CFF/CFF2 cubic outlines into TrueType quadratic glyf outlines."""
    if "glyf" in font:
        return font
    if "CFF " not in font and "CFF2" not in font:
        raise HardBlockError(
            f"{label}: font has neither TrueType 'glyf' nor CFF/CFF2 outlines."
        )

    upm = int(font["head"].unitsPerEm)
    max_err = max(1.0, upm * 0.001)
    glyph_order = font.getGlyphOrder()
    glyph_set = font.getGlyphSet()

    glyphs: dict[str, Any] = {}
    for gname in glyph_order:
        tt_pen = TTGlyphPen(glyph_set)
        cu2qu_pen = Cu2QuPen(tt_pen, max_err=max_err, reverse_direction=True)
        glyph_set[gname].draw(cu2qu_pen)
        glyphs[gname] = tt_pen.glyph()

    font.sfntVersion = "\x00\x01\x00\x00"
    glyf_table = newTable("glyf")
    glyf_table.glyphs = glyphs
    glyf_table.glyphOrder = list(glyph_order)
    font["glyf"] = glyf_table
    font["loca"] = newTable("loca")

    old_maxp = font["maxp"]
    new_maxp = newTable("maxp")
    new_maxp.tableVersion = 0x00010000
    new_maxp.numGlyphs = len(glyph_order)
    new_maxp.maxPoints = 0
    new_maxp.maxContours = 0
    new_maxp.maxCompositePoints = 0
    new_maxp.maxCompositeContours = 0
    new_maxp.maxZones = 2
    new_maxp.maxTwilightPoints = 0
    new_maxp.maxStorage = 0
    new_maxp.maxFunctionDefs = 0
    new_maxp.maxInstructionDefs = 0
    new_maxp.maxStackElements = 0
    new_maxp.maxSizeOfInstructions = 0
    new_maxp.maxComponentElements = 0
    new_maxp.maxComponentDepth = 0
    _ = old_maxp
    font["maxp"] = new_maxp

    for tag in ("CFF ", "CFF2", "VORG"):
        if tag in font:
            del font[tag]

    if "post" in font:
        font["post"].formatType = 3.0
        font["post"].extraNames = []
        font["post"].mapping = {}

    glyf_table.compile(font)
    warnings.append(
        f"{label}: converted CFF/CFF2 outlines to TrueType glyf (PostScript hints stripped)."
    )
    return font


def strip_hinting_and_bitmaps(font: TTFont) -> bool:
    """Strip TrueType hinting bytecode and stale bitmap/metric tables."""
    stripped = False
    for tag in _HINTING_AND_BITMAP_TABLES:
        if tag in font:
            del font[tag]
            stripped = True

    if "glyf" in font:
        glyf = font["glyf"]
        for gname in list(glyf.glyphs.keys()):
            glyph = glyf[gname]
            if hasattr(glyph, "program") and glyph.program:
                glyph.removeHinting()
                stripped = True

    if "maxp" in font and getattr(font["maxp"], "tableVersion", 0) == 0x00010000:
        maxp = font["maxp"]
        maxp.maxZones = 1
        maxp.maxTwilightPoints = 0
        maxp.maxStorage = 0
        maxp.maxFunctionDefs = 0
        maxp.maxInstructionDefs = 0
        maxp.maxStackElements = 0
        maxp.maxSizeOfInstructions = 0

    return stripped


def transform_glyf_scale_baseline(font: TTFont, scale: float, baseline_y: int) -> None:
    """Scale TrueType glyph outlines/metrics and shift Y coordinates by baseline_y."""
    if scale == 1.0 and baseline_y == 0:
        return
    glyf = font["glyf"]
    hmtx = font["hmtx"]

    for gname in font.getGlyphOrder():
        glyph = glyf[gname]
        if glyph.isComposite():
            for comp in glyph.components:
                comp.x = round(comp.x * scale)
                comp.y = round(comp.y * scale + baseline_y)
        elif glyph.numberOfContours > 0:
            coords = glyph.coordinates
            new_coords = GlyphCoordinates(
                [(round(x * scale), round(y * scale + baseline_y)) for x, y in coords]
            )
            glyph.coordinates = new_coords
            glyph.recalcBounds(glyf)

        adv, lsb = hmtx[gname]
        hmtx[gname] = (round(adv * scale), round(lsb * scale))


def _subset_font_to_codepoints(
    font: TTFont, codepoints: set[int], retain_hinting: bool
) -> TTFont:
    options = SubsetOptions()
    options.layout_features = ["*"]
    options.hinting = retain_hinting
    options.glyph_names = False
    options.notdef_glyph = True
    options.notdef_outline = True
    options.drop_tables = [
        t for t in options.drop_tables if t not in ("meta",)
    ]
    if "DSIG" not in options.drop_tables:
        options.drop_tables.append("DSIG")
    if not retain_hinting:
        for tag in ("fpgm", "prep", "cvt ", "VDMX", "hdmx", "LTSH"):
            if tag not in options.drop_tables:
                options.drop_tables.append(tag)

    subsetter = Subsetter(options=options)
    subsetter.populate(unicodes=sorted(codepoints))
    subsetter.subset(font)
    return font


def _merge_fonts(fonts: list[TTFont]) -> TTFont:
    if len(fonts) == 1:
        return fonts[0]
    with tempfile.TemporaryDirectory(prefix="yahei_merge_") as tmp_dir:
        paths: list[str] = []
        for idx, font in enumerate(fonts):
            out = Path(tmp_dir) / f"layer_{idx}.ttf"
            font.save(out)
            paths.append(str(out))
        merger = Merger()
        return merger.merge(paths)


def _compute_glyph_vertical_extents(font: TTFont) -> tuple[int, int, int, int]:
    """Return (core_ymax, core_ymin, all_ymax, all_ymin) in font units."""
    glyf = font["glyf"]
    cmap = font.getBestCmap() or {}
    core_gnames = {
        gname
        for cp, gname in cmap.items()
        if (0x0020 <= cp <= 0x007E) or (0x4E00 <= cp <= 0x9FFF)
    }

    all_ymax = 0
    all_ymin = 0
    core_ymax = 0
    core_ymin = 0

    for gname in font.getGlyphOrder():
        glyph = glyf[gname]
        if glyph.numberOfContours == 0:
            continue
        if not hasattr(glyph, "yMax"):
            glyph.recalcBounds(glyf)
        ymax = int(getattr(glyph, "yMax", 0))
        ymin = int(getattr(glyph, "yMin", 0))
        all_ymax = max(all_ymax, ymax)
        all_ymin = min(all_ymin, ymin)
        if gname in core_gnames:
            core_ymax = max(core_ymax, ymax)
            core_ymin = min(core_ymin, ymin)

    return core_ymax, core_ymin, all_ymax, all_ymin


def _compute_face_metrics(
    upm: int,
    ascent_ratio: float,
    descent_ratio: float,
    manual: ManualMetrics | None,
    clipping_guard: str,
    core_ymax: int,
    core_ymin: int,
    all_ymax: int,
    all_ymin: int,
    label: str,
    warnings: list[str],
) -> tuple[dict[str, int], int, int]:
    win_asc = round(upm * ascent_ratio)
    win_desc = round(upm * descent_ratio)
    line_gap = 0

    if manual is not None:
        if manual.ascent is not None:
            win_asc = manual.ascent
        if manual.descent is not None:
            win_desc = abs(manual.descent)
        if manual.line_gap is not None:
            line_gap = manual.line_gap

    # Clipping Guard: distinguish core (ASCII/CJK) vs rare outlier overflows.
    core_overflow = (core_ymax > win_asc) or (abs(core_ymin) > win_desc)
    outlier_overflow = (all_ymax > win_asc) or (abs(all_ymin) > win_desc)
    core_count = int(core_ymax > win_asc) + int(abs(core_ymin) > win_desc)
    outlier_count = int(all_ymax > win_asc) + int(abs(all_ymin) > win_desc)

    if core_overflow:
        warnings.append(
            f"Clipping Guard ({label}): core ASCII/CJK bounds [{core_ymin}, {core_ymax}] "
            f"exceed usWin [-{win_desc}, {win_asc}]."
        )
    elif outlier_overflow:
        warnings.append(
            f"Clipping Guard ({label}): rare outlier bounds [{all_ymin}, {all_ymax}] "
            f"exceed usWin [-{win_desc}, {win_asc}]."
        )

    if clipping_guard == "expand-to-fit":
        new_asc = max(win_asc, all_ymax)
        new_desc = max(win_desc, abs(all_ymin))
        if new_asc != win_asc or new_desc != win_desc:
            warnings.append(
                f"Clipping Guard ({label}): expand-to-fit adjusted usWin "
                f"from ({win_asc}, {win_desc}) to ({new_asc}, {new_desc})."
            )
            win_asc, win_desc = new_asc, new_desc

    metrics = {
        "us_win_ascent": int(win_asc),
        "us_win_descent": int(win_desc),
        "hhea_ascent": int(win_asc),
        "hhea_descent": -int(win_desc),
        "hhea_line_gap": int(line_gap),
        "typo_ascender": round(upm * TYPO_ASCENT_RATIO),
        "typo_descender": round(upm * TYPO_DESCENT_RATIO),
        "typo_line_gap": round(upm * TYPO_LINE_GAP_RATIO),
    }
    return metrics, core_count, outlier_count


def _synthesize_cmap(font: TTFont) -> None:
    best = font.getBestCmap() or {}
    if not best:
        return
    bmp = {cp: gname for cp, gname in best.items() if cp <= 0xFFFF}
    has_smp = any(cp > 0xFFFF for cp in best)

    cmap_table = newTable("cmap")
    cmap_table.tableVersion = 0
    tables = []

    fmt4 = CmapSubtable.newSubtable(4)
    fmt4.platformID = 3
    fmt4.platEncID = 1
    fmt4.language = 0
    fmt4.cmap = bmp
    tables.append(fmt4)

    if has_smp:
        fmt12 = CmapSubtable.newSubtable(12)
        fmt12.platformID = 3
        fmt12.platEncID = 10
        fmt12.language = 0
        fmt12.cmap = dict(best)
        tables.append(fmt12)

    cmap_table.tables = tables
    font["cmap"] = cmap_table


def _synthesize_face_metadata(
    font: TTFont,
    spec: WeightSpec,
    *,
    is_ui: bool,
    metrics: dict[str, int],
    shared_modified: int,
    retain_hinting: bool,
) -> None:
    # head
    head = font["head"]
    head.modified = shared_modified
    head.macStyle = (head.macStyle & ~0x0001) | spec.mac_style
    if not retain_hinting:
        head.flags |= 0x2000  # ClearType optimized hint flag

    # OS/2 (version >= 3, CP936 bit 18, USE_TYPO_METRICS = 0)
    os2 = font["OS/2"] if "OS/2" in font else newTable("OS/2")
    if getattr(os2, "version", 0) < 3:
        os2.version = 3
    os2.usWeightClass = spec.weight_class
    os2.fsSelection = spec.fs_selection & ~OS2_FS_SELECTION_USE_TYPO_METRICS
    os2.ulCodePageRange1 = int(getattr(os2, "ulCodePageRange1", 0)) | OS2_CP936_BIT
    os2.usWinAscent = metrics["us_win_ascent"]
    os2.usWinDescent = metrics["us_win_descent"]  # unsigned!
    os2.sTypoAscender = metrics["typo_ascender"]
    os2.sTypoDescender = metrics["typo_descender"]  # signed negative!
    os2.sTypoLineGap = metrics["typo_line_gap"]
    font["OS/2"] = os2

    # hhea
    hhea = font["hhea"]
    hhea.ascent = metrics["hhea_ascent"]
    hhea.descent = metrics["hhea_descent"]  # signed negative!
    hhea.lineGap = metrics["hhea_line_gap"]

    # ClearType gasp
    gasp = newTable("gasp")
    gasp.version = 1
    gasp.gaspRange = {65535: 0x000F}
    font["gasp"] = gasp

    # meta (Simplified Chinese Hans)
    meta = newTable("meta")
    meta.data = {"dlng": "Hans", "slng": "Hans"}
    font["meta"] = meta

    # name (en-US 0x0409 + zh-CN 0x0804)
    name = newTable("name")
    family_en = spec.ui_family if is_ui else spec.yahei_family
    family_zh = spec.ui_family if is_ui else spec.yahei_family_zh
    subfamily = spec.subfamily
    ps_name = spec.ps_ui if is_ui else spec.ps_yahei
    full_en = (
        family_en if subfamily == "Regular" else f"{family_en} {subfamily}"
    )
    full_zh = (
        family_zh if subfamily == "Regular" else f"{family_zh} {subfamily}"
    )
    version_str = f"Version {float(head.fontRevision):.3f};yahei-replacer"
    unique_id = f"{ps_name};yahei-replacer"

    records_en = {
        1: family_en,
        2: subfamily,
        3: unique_id,
        4: full_en,
        5: version_str,
        6: ps_name,
    }
    records_zh = {
        1: family_zh,
        2: subfamily,
        3: unique_id,
        4: full_zh,
        5: version_str,
        6: ps_name,
    }
    if spec.typo_subfamily is not None:
        typo_fam = spec.typo_family_ui if is_ui else spec.typo_family_yahei
        if typo_fam is not None:
            records_en[16] = typo_fam
            records_en[17] = spec.typo_subfamily
            records_zh[16] = typo_fam
            records_zh[17] = spec.typo_subfamily

    for nid, text in records_en.items():
        name.setName(text, nid, 3, 1, 0x0409)
    for nid, text in records_zh.items():
        name.setName(text, nid, 3, 1, 0x0804)
    font["name"] = name

    if "DSIG" in font:
        del font["DSIG"]


def _clone_font_sharing_tables(source: TTFont) -> TTFont:
    """Clone a TTFont so TTCollection.save(shareTables=True) deduplicates identical tables."""
    import io

    buf = io.BytesIO()
    source.save(buf)
    buf.seek(0)
    clone = TTFont(buf, lazy=False)
    # Materialize every table before returning so BytesIO never closes underneath lazy readers.
    for tag in list(clone.keys()):
        if tag != "GlyphOrder":
            _ = clone[tag]
    return clone


def _run_ttfautohint(
    font: TTFont, explicit_path: Path | None, warnings: list[str]
) -> TTFont:
    exe = (
        str(explicit_path)
        if explicit_path is not None
        else shutil.which("ttfautohint")
    )
    if not exe or (explicit_path is not None and not explicit_path.exists()):
        raise HardBlockError(
            "ttfautohint binary not found. Install ttfautohint and add it to PATH, "
            "or pass --ttfautohint-path <path>."
        )
    with tempfile.TemporaryDirectory(prefix="yahei_autohint_") as tmp_dir:
        in_path = Path(tmp_dir) / "in.ttf"
        out_path = Path(tmp_dir) / "out.ttf"
        font.save(in_path)
        proc = subprocess.run(
            [exe, "--adjust-subglyphs", str(in_path), str(out_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not out_path.exists():
            raise HardBlockError(
                f"ttfautohint failed (exit {proc.returncode}): "
                f"{proc.stderr.strip() or proc.stdout.strip()}"
            )
        warnings.append(f"Applied ttfautohint using {exe}.")
        return TTFont(out_path)


def _resolve_backfill_dir(
    recipe: BuildRecipe, state_dir: Path | None, platform: Any | None
) -> Path:
    source = recipe.backfill.source
    if source != "auto":
        bf_dir = Path(source)
        if not bf_dir.is_dir():
            raise HardBlockError(f"Backfill source directory not found: {bf_dir}")
        return bf_dir

    candidates: list[tuple[Path, bool]] = []
    if state_dir is not None:
        candidates.append((state_dir / "backups", False))
    candidates.append((WINDOWS_FONTS_DIR, True))

    reasons: list[str] = []
    for cand_dir, check_winsxs in candidates:
        stock_reg = cand_dir / WEIGHT_SPECS["regular"].stock_file
        if not stock_reg.exists():
            continue
        is_linked: bool | None = None
        if check_winsxs and platform is not None:
            links = platform.get_hardlinks(stock_reg)
            is_linked = any("winsxs" in lnk.lower() for lnk in links)
            if is_linked is False:
                reasons.append(f"{stock_reg}: not WinSxS-hardlinked")
                continue
        ok, reason = is_clean_stock_yahei(stock_reg, is_winsxs_hardlinked=is_linked)
        if ok:
            return cand_dir
        reasons.append(f"{stock_reg}: {reason}")

    detail = "; ".join(reasons) if reasons else "no stock YaHei TTC found"
    raise HardBlockError(
        f"Stock Backfill source='auto' refused mutated or missing stock ({detail}). "
        "Provide an explicit clean directory in [backfill].source."
    )


def _prepare_layer_font(
    layer: LayerConfig,
    weight: str,
    spec: WeightSpec,
    warnings: list[str],
    *,
    is_ui_override: bool = False,
) -> tuple[TTFont, bool, bool] | None:
    path = (
        layer.ui_path_for_weight(weight)
        if is_ui_override
        else layer.path_for_weight(weight)
    )
    if path is None:
        return None
    font = load_single_face(path, layer.face)
    label = f"{layer.id}[{weight}{' ui' if is_ui_override else ''}]"
    was_transformed = False
    was_variable = "fvar" in font

    if was_variable:
        target_wght = layer.wght_for_weight(weight)
        if target_wght is None:
            target_wght = spec.default_wght
        font = instance_variable_font(font, target_wght, warnings, label)
        was_transformed = True

    if "CFF " in font or "CFF2" in font:
        font = convert_cff_to_glyf(font, warnings, label)
        was_transformed = True

    if layer.scale != 1.0 or layer.baseline_y != 0:
        transform_glyf_scale_baseline(font, layer.scale, layer.baseline_y)
        warnings.append(
            f"{label}: applied scale={layer.scale}, baseline_y={layer.baseline_y}."
        )
        was_transformed = True

    return font, was_transformed, was_variable


def build_bundle(
    recipe: BuildRecipe,
    out_dir: Path | None = None,
    *,
    check_only: bool = False,
    force: bool = False,
    state_dir: Path | None = None,
    platform: Any | None = None,
) -> BuildResult:
    """Compile a BuildRecipe into a self-describing Font Bundle (or validate with --check)."""
    if not check_only and out_dir is None:
        raise HardBlockError("Output directory is required unless --check is specified.")

    global_warnings: list[str] = []
    compiled_rules = [rule.compile() for rule in recipe.routing]

    # Determine which weights have at least one participating layer.
    resolved_weights: list[str] = []
    missing_weights: list[str] = []
    for weight in WEIGHT_ORDER:
        if any(layer.path_for_weight(weight) is not None for layer in recipe.layers):
            resolved_weights.append(weight)
        else:
            missing_weights.append(weight)

    if missing_weights and not recipe.pipeline.allow_partial_weights:
        raise HardBlockError(
            f"Missing weights: {', '.join(missing_weights)}. "
            "Provide all 3 weights (regular, bold, light) or enable "
            "allow_partial_weights / --allow-partial-weights."
        )
    if not resolved_weights:
        raise HardBlockError("No weights resolved from the provided recipe or CLI flags.")

    backfill_dir: Path | None = None
    if recipe.backfill.enabled:
        backfill_dir = _resolve_backfill_dir(recipe, state_dir, platform)

    weight_reports: dict[str, WeightBuildReport] = {}
    bundle_files: list[dict[str, Any]] = []
    shared_modified = int(datetime.now(timezone.utc).timestamp()) + 2082844800

    if not check_only and out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)

    for weight in resolved_weights:
        spec = WEIGHT_SPECS[weight]
        w_warnings: list[str] = []

        prepared: dict[str, tuple[TTFont, bool, bool]] = {}
        ui_override: tuple[TTFont, bool, bool] | None = None

        for layer in recipe.layers:
            res = _prepare_layer_font(layer, weight, spec, w_warnings)
            if res is not None:
                prepared[layer.id] = res
            if ui_override is None and layer.ui_path_for_weight(weight) is not None:
                ui_override = _prepare_layer_font(
                    layer, weight, spec, w_warnings, is_ui_override=True
                )

        backfill_font: TTFont | None = None
        if backfill_dir is not None:
            bf_path = backfill_dir / spec.stock_file
            if bf_path.exists():
                backfill_font = load_single_face(bf_path, 0)
            else:
                w_warnings.append(
                    f"{weight}: Stock Backfill file {bf_path} missing; skipping backfill."
                )

        # Adaptive UPM policy (ADR-0002).
        native_upms = {int(font["head"].unitsPerEm) for font, _, _ in prepared.values()}
        if backfill_font is not None:
            native_upms.add(int(backfill_font["head"].unitsPerEm))

        single_untouched = (
            len(prepared) == 1
            and backfill_font is None
            and not next(iter(prepared.values()))[1]
            and recipe.pipeline.upm == "auto"
        )
        if isinstance(recipe.pipeline.upm, int):
            target_upm = recipe.pipeline.upm
        elif single_untouched:
            target_upm = next(iter(native_upms))
        else:
            target_upm = DEFAULT_NORMALIZED_UPM

        retain_hinting = single_untouched
        need_strip_hints = not retain_hinting

        # Normalize UPM and strip stale hinting when required.
        for layer_id, (font, _, _) in list(prepared.items()):
            cur_upm = int(font["head"].unitsPerEm)
            if cur_upm != target_upm:
                scaleUpem.scale_upem(font, target_upm)
                w_warnings.append(
                    f"{layer_id}[{weight}]: rescaled UPM {cur_upm} -> {target_upm}."
                )
                need_strip_hints = True
                retain_hinting = False

        if backfill_font is not None:
            cur_upm = int(backfill_font["head"].unitsPerEm)
            if cur_upm != target_upm:
                scaleUpem.scale_upem(backfill_font, target_upm)
                w_warnings.append(
                    f"backfill[{weight}]: rescaled UPM {cur_upm} -> {target_upm}."
                )

        # Resolve Glyph Routing.
        layer_cmaps: dict[str, set[int]] = {
            lid: set((font.getBestCmap() or {}).keys())
            for lid, (font, _, _) in prepared.items()
        }
        bf_cmap = (
            set((backfill_font.getBestCmap() or {}).keys())
            if backfill_font is not None
            else None
        )
        fallback = [lid for lid in recipe.fallback_for_weight(weight) if lid in prepared]
        for lid in prepared:
            if lid not in fallback:
                fallback.append(lid)

        plan = resolve_routing(weight, layer_cmaps, compiled_rules, fallback, bf_cmap)

        # Pre-subset each participating layer to its winning codepoints.
        fonts_to_merge: list[TTFont] = []
        for lid in [l.id for l in recipe.layers if l.id in plan.layer_codepoints]:
            font, _, _ = prepared[lid]
            cps = plan.layer_codepoints[lid]
            if need_strip_hints and strip_hinting_and_bitmaps(font):
                w_warnings.append(
                    f"{lid}[{weight}]: stripped stale hinting/bitmap tables."
                )
            _subset_font_to_codepoints(font, cps, retain_hinting=retain_hinting)
            fonts_to_merge.append(font)

        if _BACKFILL_KEY in plan.layer_codepoints and backfill_font is not None:
            strip_hinting_and_bitmaps(backfill_font)
            _subset_font_to_codepoints(
                backfill_font,
                plan.layer_codepoints[_BACKFILL_KEY],
                retain_hinting=False,
            )
            fonts_to_merge.append(backfill_font)

        if not fonts_to_merge:
            raise HardBlockError(f"{weight}: Glyph Routing produced zero glyphs.")

        merged = _merge_fonts(fonts_to_merge)
        glyph_count = int(merged["maxp"].numGlyphs)
        if glyph_count > MAX_TTF_GLYPHS:
            raise HardBlockError(
                f"{weight}: merged glyph count {glyph_count} exceeds TrueType limit "
                f"{MAX_TTF_GLYPHS}."
            )

        merged_cmap = merged.getBestCmap() or {}
        mapped_cps = set(merged_cmap.keys())
        cjk_count = sum(1 for cp in mapped_cps if 0x4E00 <= cp <= 0x9FFF)
        missing_ascii = sorted(_PRINTABLE_ASCII - mapped_cps)

        soft_issues: list[str] = []
        if cjk_count == 0:
            soft_issues.append(
                f"{weight}: zero CJK Unified Ideographs (U+4E00-U+9FFF) present."
            )
        if missing_ascii:
            sample = ", ".join(f"U+{cp:04X}" for cp in missing_ascii[:8])
            soft_issues.append(
                f"{weight}: missing {len(missing_ascii)} printable ASCII codepoint(s) ({sample})."
            )
        if soft_issues:
            if not force:
                raise SoftBlockError(
                    "Soft-block validation failed (use --force to override): "
                    + " ".join(soft_issues)
                )
            w_warnings.extend(f"[--force] {msg}" for msg in soft_issues)

        # Coverage & layout warnings.
        if cjk_count < 20902:
            w_warnings.append(
                f"{weight}: partial CJK Unified coverage ({cjk_count}/20992 GB18030-2022 BMP)."
            )
        if not any(cp > 0xFFFF for cp in mapped_cps):
            w_warnings.append(
                f"{weight}: no SMP (>U+FFFF) ideographs present (GB18030-2022 Ext B-E gap)."
            )
        if not _has_gsub_vert(merged):
            w_warnings.append(
                f"{weight}: missing GSUB 'vert' feature (vertical punctuation rotation)."
            )

        # Optional ttfautohint.
        if recipe.pipeline.hinting == "ttfautohint":
            merged = _run_ttfautohint(
                merged, recipe.pipeline.ttfautohint_path, w_warnings
            )
            retain_hinting = True

        # Ensure cmap has (3, 1) fmt 4 + (3, 10) fmt 12 when SMP present.
        _synthesize_cmap(merged)

        # Vertical metrics & Clipping Guard.
        core_ymax, core_ymin, all_ymax, all_ymin = _compute_glyph_vertical_extents(
            merged
        )
        metrics_yahei, core_ov_y, out_ov_y = _compute_face_metrics(
            target_upm,
            YAHEI_WIN_ASCENT_RATIO,
            YAHEI_WIN_DESCENT_RATIO,
            recipe.metrics.yahei,
            recipe.metrics.clipping_guard,
            core_ymax,
            core_ymin,
            all_ymax,
            all_ymin,
            f"{weight}/YaHei",
            w_warnings,
        )
        metrics_ui, core_ov_u, out_ov_u = _compute_face_metrics(
            target_upm,
            YAHEI_UI_WIN_ASCENT_RATIO,
            YAHEI_UI_WIN_DESCENT_RATIO,
            recipe.metrics.yahei_ui,
            recipe.metrics.clipping_guard,
            core_ymax,
            core_ymin,
            all_ymax,
            all_ymin,
            f"{weight}/YaHei UI",
            w_warnings,
        )
        w_warnings.append(
            f"{weight}: synthesized name/OS/2/hhea/head/gasp/meta metadata."
        )

        if not check_only and out_dir is not None:
            _synthesize_face_metadata(
                merged,
                spec,
                is_ui=False,
                metrics=metrics_yahei,
                shared_modified=shared_modified,
                retain_hinting=retain_hinting,
            )

            if ui_override is not None:
                ui_font = ui_override[0]
                if int(ui_font["head"].unitsPerEm) != target_upm:
                    scaleUpem.scale_upem(ui_font, target_upm)
                strip_hinting_and_bitmaps(ui_font)
                _synthesize_cmap(ui_font)
                _synthesize_face_metadata(
                    ui_font,
                    spec,
                    is_ui=True,
                    metrics=metrics_ui,
                    shared_modified=shared_modified,
                    retain_hinting=False,
                )
            else:
                ui_font = _clone_font_sharing_tables(merged)
                _synthesize_face_metadata(
                    ui_font,
                    spec,
                    is_ui=True,
                    metrics=metrics_ui,
                    shared_modified=shared_modified,
                    retain_hinting=retain_hinting,
                )

            collection = TTCollection()
            collection.fonts = [merged, ui_font]
            collection.dsig = None
            out_path = out_dir / spec.stock_file
            collection.save(out_path, shareTables=True)

            bundle_files.append(
                {
                    "weight": weight,
                    "filename": spec.stock_file,
                    "custom_filename": spec.custom_file,
                    "size_bytes": out_path.stat().st_size,
                    "sha256": _sha256_file(out_path),
                    "glyph_count": glyph_count,
                    "upm": target_upm,
                }
            )

        weight_reports[weight] = WeightBuildReport(
            weight=weight,
            filename=spec.stock_file,
            custom_filename=spec.custom_file,
            upm=target_upm,
            glyph_count=glyph_count,
            mapped_codepoints=len(mapped_cps),
            hinting_retained=retain_hinting,
            routing_stats=plan.stats,
            clipping_core_overflows=core_ov_y + core_ov_u,
            clipping_outlier_overflows=out_ov_y + out_ov_u,
            metrics_yahei=metrics_yahei,
            metrics_yahei_ui=metrics_ui,
            warnings=w_warnings,
        )
        global_warnings.extend(w_warnings)

    manifest: dict[str, Any] | None = None
    if not check_only and out_dir is not None:
        manifest = {
            "schema_version": BUNDLE_SCHEMA_VERSION,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "included_weights": resolved_weights,
            "files": bundle_files,
            "recipe_summary": recipe.summary(),
            "warnings": global_warnings,
        }
        import json

        tmp_manifest = out_dir / "bundle.json.tmp"
        target_manifest = out_dir / "bundle.json"
        with tmp_manifest.open("w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_manifest, target_manifest)

    return BuildResult(
        check_only=check_only,
        out_dir=out_dir,
        included_weights=resolved_weights,
        weights=weight_reports,
        warnings=global_warnings,
        bundle_manifest=manifest,
    )


def pack_prebuilt_ttc_bundle(
    ttc_dir: Path,
    out_dir: Path | None = None,
    *,
    allow_partial_weights: bool = False,
    check_only: bool = False,
    force: bool = False,
) -> BuildResult:
    """Validate and package a folder of ready-made msyh*.ttc files into a Font Bundle."""
    if not check_only and out_dir is None:
        raise HardBlockError("Output directory is required unless --check is specified.")

    resolved_dir = ttc_dir.resolve()
    if not resolved_dir.is_dir():
        raise HardBlockError(f"Pre-built TTC directory not found: {resolved_dir}")

    found_weights: list[tuple[str, WeightSpec, Path]] = []
    missing_weights: list[str] = []
    for weight in WEIGHT_ORDER:
        spec = WEIGHT_SPECS[weight]
        candidate = resolved_dir / spec.stock_file
        if candidate.is_file():
            found_weights.append((weight, spec, candidate))
        else:
            missing_weights.append(weight)

    if not found_weights:
        raise HardBlockError(
            f"No msyh.ttc, msyhbd.ttc, or msyhl.ttc files found in {resolved_dir}."
        )
    if missing_weights and not allow_partial_weights:
        raise HardBlockError(
            f"Missing weights in {resolved_dir}: {', '.join(missing_weights)}. "
            "Provide all 3 files (msyh.ttc, msyhbd.ttc, msyhl.ttc) or pass --allow-partial-weights."
        )

    if not check_only and out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)

    global_warnings: list[str] = []
    weight_reports: dict[str, WeightBuildReport] = {}
    bundle_files: list[dict[str, Any]] = []
    included_weights: list[str] = []

    for weight, spec, src_path in found_weights:
        info = inspect_font(src_path)
        w_warnings: list[str] = []

        if not info["is_collection"] or info["face_count"] != 2:
            raise HardBlockError(
                f"{src_path.name}: expected a 2-face TrueType Collection (.ttc), "
                f"got {info['face_count']} face(s)."
            )

        f0, f1 = info["faces"][0], info["faces"][1]
        for face in (f0, f1):
            if face["outline_format"] != "glyf":
                raise HardBlockError(
                    f"{src_path.name} face[{face['index']}]: expected 'glyf' outlines, "
                    f"got {face['outline_format']!r}."
                )
            if face["has_var_axes"]:
                raise HardBlockError(
                    f"{src_path.name} face[{face['index']}]: variable font axes are not "
                    "allowed inside a pre-built TTC bundle."
                )
            if face["num_glyphs"] > MAX_TTF_GLYPHS:
                raise HardBlockError(
                    f"{src_path.name} face[{face['index']}]: glyph count "
                    f"{face['num_glyphs']} exceeds TrueType limit {MAX_TTF_GLYPHS}."
                )

        fam0_l = f0["family"].lower()
        fam1_l = f1["family"].lower()
        if "microsoft yahei" not in fam0_l and "microsoft yahei" not in fam1_l:
            raise HardBlockError(
                f"{src_path.name}: neither face is named 'Microsoft YaHei' "
                f"(got {f0['family']!r} and {f1['family']!r})."
            )
        if "ui" in fam0_l or "microsoft yahei ui" not in fam1_l:
            w_warnings.append(
                f"{src_path.name}: face order differs from stock "
                f"(face[0]={f0['family']!r}, face[1]={f1['family']!r}; "
                "stock order is 0=Microsoft YaHei, 1=Microsoft YaHei UI)."
            )

        for face in (f0, f1):
            os2 = face["os2"]
            if os2 is not None:
                if os2["use_typo_metrics"]:
                    w_warnings.append(
                        f"{src_path.name} face[{face['index']}]: USE_TYPO_METRICS is set "
                        "(stock YaHei leaves it 0)."
                    )
                if not os2["cp936"]:
                    w_warnings.append(
                        f"{src_path.name} face[{face['index']}]: OS/2 CP936 bit 18 is unset."
                    )
            if not face["has_gsub_vert"]:
                w_warnings.append(
                    f"{src_path.name} face[{face['index']}]: missing GSUB 'vert' feature."
                )

        cov = f0["coverage"]
        soft_issues: list[str] = []
        if cov["cjk_unified"] == 0:
            soft_issues.append(
                f"{src_path.name}: zero CJK Unified Ideographs (U+4E00-U+9FFF) present."
            )
        if cov["printable_ascii"] < 95:
            soft_issues.append(
                f"{src_path.name}: missing {95 - cov['printable_ascii']} printable ASCII codepoint(s)."
            )
        if soft_issues:
            if not force:
                raise SoftBlockError(
                    "Soft-block validation failed (use --force to override): "
                    + " ".join(soft_issues)
                )
            w_warnings.extend(f"[--force] {msg}" for msg in soft_issues)

        if not check_only and out_dir is not None:
            dst_path = out_dir / spec.stock_file
            shutil.copy2(src_path, dst_path)
            bundle_files.append(
                {
                    "weight": weight,
                    "filename": spec.stock_file,
                    "custom_filename": spec.custom_file,
                    "size_bytes": dst_path.stat().st_size,
                    "sha256": _sha256_file(dst_path),
                    "glyph_count": f0["num_glyphs"],
                    "upm": f0["units_per_em"],
                }
            )

        included_weights.append(weight)
        os2_0 = f0["os2"] or {}
        os2_1 = f1["os2"] or {}
        weight_reports[weight] = WeightBuildReport(
            weight=weight,
            filename=spec.stock_file,
            custom_filename=spec.custom_file,
            upm=f0["units_per_em"],
            glyph_count=f0["num_glyphs"],
            mapped_codepoints=cov["total"],
            hinting_retained=bool(f0["has_hinting"]),
            routing_stats={"prebuilt": cov["total"]},
            metrics_yahei={
                "us_win_ascent": int(os2_0.get("us_win_ascent", 0)),
                "us_win_descent": int(os2_0.get("us_win_descent", 0)),
            },
            metrics_yahei_ui={
                "us_win_ascent": int(os2_1.get("us_win_ascent", 0)),
                "us_win_descent": int(os2_1.get("us_win_descent", 0)),
            },
            warnings=w_warnings,
        )
        global_warnings.extend(w_warnings)

    manifest: dict[str, Any] | None = None
    if not check_only and out_dir is not None:
        manifest = {
            "schema_version": BUNDLE_SCHEMA_VERSION,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "included_weights": included_weights,
            "files": bundle_files,
            "recipe_summary": {
                "source_mode": "prebuilt_ttc_dir",
                "ttc_dir": str(resolved_dir),
            },
            "warnings": global_warnings,
        }
        import json

        tmp_manifest = out_dir / "bundle.json.tmp"
        target_manifest = out_dir / "bundle.json"
        with tmp_manifest.open("w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_manifest, target_manifest)

    return BuildResult(
        check_only=check_only,
        out_dir=out_dir,
        included_weights=included_weights,
        weights=weight_reports,
        warnings=global_warnings,
        bundle_manifest=manifest,
    )
