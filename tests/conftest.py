"""Shared pytest fixtures: synthetic fonts and FakeWindowsPlatform."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont, newTable
from fontTools.ttLib.tables._g_l_y_f import table__g_l_y_f
from fontTools.ttLib.tables.TupleVariation import TupleVariation
import pytest


def _draw_rect_tt(width: int, ymin: int, ymax: int):
    pen = TTGlyphPen(None)
    pen.moveTo((50, ymin))
    pen.lineTo((50, ymax))
    pen.lineTo((max(100, width - 50), ymax))
    pen.lineTo((max(100, width - 50), ymin))
    pen.closePath()
    return pen.glyph()


def _draw_rect_cff(width: int, ymin: int, ymax: int):
    pen = T2CharStringPen(width, None)
    pen.moveTo((50, ymin))
    pen.lineTo((50, ymax))
    pen.lineTo((max(100, width - 50), ymax))
    pen.lineTo((max(100, width - 50), ymin))
    pen.closePath()
    return pen.getCharString()


def build_synthetic_ttf(
    path: Path,
    *,
    upm: int = 1000,
    codepoints: list[int] | None = None,
    family: str = "SynthFont",
    subfamily: str = "Regular",
    weight_class: int = 400,
    with_hinting: bool = False,
    ymax: int | None = None,
    ymin: int | None = None,
    copyright_text: str = "Synthetic Test Font",
    version_text: str = "Version 1.000",
    manufacturer_text: str = "Test",
    extra_codepoint_bounds: dict[int, tuple[int, int]] | None = None,
) -> Path:
    """Create a minimal valid TrueType font on disk."""
    if codepoints is None:
        codepoints = list(range(0x0020, 0x007F)) + [0x4E00, 0x4E01, 0x4E2D, 0x6587]

    asc = round(upm * 0.8) if ymax is None else ymax
    desc = -round(upm * 0.2) if ymin is None else ymin

    glyph_order = [".notdef"]
    cmap: dict[int, str] = {}
    for cp in sorted(set(codepoints)):
        gname = f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:05X}"
        glyph_order.append(gname)
        cmap[cp] = gname

    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)

    glyf_map = {".notdef": _draw_rect_tt(round(upm * 0.5), 0, round(upm * 0.7))}
    metrics = {".notdef": (round(upm * 0.5), 50)}
    for cp, gname in cmap.items():
        w = round(upm * 0.6) if cp < 0x2000 else upm
        gy_min, gy_max = desc, asc
        if extra_codepoint_bounds and cp in extra_codepoint_bounds:
            gy_min, gy_max = extra_codepoint_bounds[cp]
        glyf_map[gname] = _draw_rect_tt(w, gy_min, gy_max)
        metrics[gname] = (w, 50)

    fb.setupGlyf(glyf_map)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable(
        {
            "familyName": family,
            "styleName": subfamily,
            "copyright": copyright_text,
            "version": version_text,
            "manufacturer": manufacturer_text,
        }
    )
    fb.setupOS2(usWeightClass=weight_class, sTypoAscender=asc, sTypoDescender=desc, usWinAscent=asc, usWinDescent=abs(desc))
    fb.setupPost()

    if with_hinting:
        fpgm = newTable("fpgm")
        fpgm.program = __import__("fontTools.ttLib.tables.ttProgram", fromlist=["Program"]).Program()
        fpgm.program.fromBytecode(b"\x00")
        fb.font["fpgm"] = fpgm
        prep = newTable("prep")
        prep.program = __import__("fontTools.ttLib.tables.ttProgram", fromlist=["Program"]).Program()
        prep.program.fromBytecode(b"\x00")
        fb.font["prep"] = prep
        cvt = newTable("cvt ")
        from array import array

        cvt.values = array("h", [0, 100])
        fb.font["cvt "] = cvt

    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(path)
    return path


def build_synthetic_cff_otf(
    path: Path,
    *,
    upm: int = 1000,
    codepoints: list[int] | None = None,
    family: str = "SynthCFF",
    subfamily: str = "Regular",
) -> Path:
    """Create a minimal valid OpenType/CFF (.otf) font on disk."""
    if codepoints is None:
        codepoints = list(range(0x0020, 0x007F)) + [0x4E00, 0x4E2D]

    glyph_order = [".notdef"]
    cmap: dict[int, str] = {}
    for cp in sorted(set(codepoints)):
        gname = f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:05X}"
        glyph_order.append(gname)
        cmap[cp] = gname

    fb = FontBuilder(upm, isTTF=False)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)

    charstrings = {".notdef": _draw_rect_cff(500, 0, 700)}
    metrics = {".notdef": (500, 50)}
    for cp, gname in cmap.items():
        w = 600 if cp < 0x2000 else upm
        charstrings[gname] = _draw_rect_cff(w, -150, 800)
        metrics[gname] = (w, 50)

    fb.setupCFF(
        psName=f"{family}-{subfamily}",
        fontInfo={"FullName": f"{family} {subfamily}", "FamilyName": family},
        charStringsDict=charstrings,
        privateDict={"defaultWidthX": 0, "nominalWidthX": 0},
    )
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": family, "styleName": subfamily})
    fb.setupOS2(usWinAscent=800, usWinDescent=200)
    fb.setupPost()

    path.parent.mkdir(parents=True, exist_ok=True)
    fb.save(path)
    return path


def build_synthetic_variable_ttf(path: Path) -> Path:
    """Create a minimal wght variable TTF (200..400..800)."""
    base_path = build_synthetic_ttf(path, upm=1000, family="SynthVF")
    font = TTFont(base_path)

    # Add fvar + gvar so varLib.instancer can instantiate wght=290/400/700.
    fvar = newTable("fvar")
    from fontTools.ttLib.tables._f_v_a_r import Axis, NamedInstance

    axis = Axis()
    axis.axisTag = "wght"
    axis.minValue = 200.0
    axis.defaultValue = 400.0
    axis.maxValue = 800.0
    axis.axisNameID = 256
    font["name"].setName("Weight", 256, 3, 1, 0x0409)
    fvar.axes = [axis]
    fvar.instances = []
    font["fvar"] = fvar

    gvar = newTable("gvar")
    gvar.version = 1
    gvar.reserved = 0
    gvar.variations = {}
    glyf = font["glyf"]
    for gname in font.getGlyphOrder():
        glyph = glyf[gname]
        if glyph.numberOfContours > 0:
            n_pts = len(glyph.coordinates) + 4
            deltas = [(20, 0)] * n_pts
            gvar.variations[gname] = [
                TupleVariation({"wght": (0.0, 1.0, 1.0)}, deltas)
            ]
        else:
            gvar.variations[gname] = []
    font["gvar"] = gvar

    font.save(path)
    return path


def build_synthetic_ttc(
    path: Path,
    *,
    upm: int = 2048,
    fam0: str = "Microsoft YaHei",
    fam1: str = "Microsoft YaHei UI",
    copyright_text: str = "© 2024 Microsoft Corporation / Founder",
    version_text: str = "Version 6.31",
    manufacturer_text: str = "Founder",
    codepoints: list[int] | None = None,
) -> Path:
    """Create a 2-face synthetic TTC on disk."""
    tmp0 = path.with_suffix(".tmp0.ttf")
    tmp1 = path.with_suffix(".tmp1.ttf")
    build_synthetic_ttf(
        tmp0,
        upm=upm,
        family=fam0,
        copyright_text=copyright_text,
        version_text=version_text,
        manufacturer_text=manufacturer_text,
        codepoints=codepoints,
    )
    build_synthetic_ttf(
        tmp1,
        upm=upm,
        family=fam1,
        copyright_text=copyright_text,
        version_text=version_text,
        manufacturer_text=manufacturer_text,
        codepoints=codepoints,
    )
    ttc = TTCollection()
    ttc.fonts = [TTFont(tmp0), TTFont(tmp1)]
    ttc.dsig = None
    path.parent.mkdir(parents=True, exist_ok=True)
    ttc.save(path, shareTables=True)
    tmp0.unlink(missing_ok=True)
    tmp1.unlink(missing_ok=True)
    return path


class FakeWindowsPlatform:
    """In-memory WindowsPlatform implementation for deterministic deployment tests."""

    def __init__(self, tmp_path: Path, *, admin: bool = True) -> None:
        self.fonts_dir = tmp_path / "Windows" / "Fonts"
        self.fonts_dir.mkdir(parents=True, exist_ok=True)
        self.fntcache_dat = tmp_path / "FNTCACHE.DAT"
        self.fntcache_dat.write_bytes(b"cache")
        self.fontcache_dir = tmp_path / "FontCache"
        self.fontcache_dir.mkdir(parents=True, exist_ok=True)
        (self.fontcache_dir / "item.dat").write_bytes(b"x")

        self.admin = admin
        self.boot_id = "100001"
        self.hklm_fonts: dict[str, str] = {
            "Microsoft YaHei & Microsoft YaHei UI (TrueType)": "msyh.ttc",
            "Microsoft YaHei Bold & Microsoft YaHei UI Bold (TrueType)": "msyhbd.ttc",
            "Microsoft YaHei Light & Microsoft YaHei UI Light (TrueType)": "msyhl.ttc",
            "微软雅黑 & Microsoft Yahei UI (TrueType)": "msyh_0.ttc",
            "微软雅黑 Bold & Microsoft Yahei UI Bold (TrueType)": "msyhbd.ttc",
            "微软雅黑 Light & Microsoft Yahei UI Light (TrueType)": "msyhl.ttc",
        }
        self.hkcu_fonts: dict[str, str] = {}
        self.system_link: dict[str, list[str]] = {
            "Segoe UI": [
                "TAHOMA.TTF,Tahoma",
                "MSYH.TTC,Microsoft YaHei UI,128,96",
                "MSYH.TTC,Microsoft YaHei UI",
            ],
            "Segoe UI Variable Display Semil": [
                "MSYHL.TTC,Microsoft YaHei UI Light",
            ],
            "SimSun": [
                "MSYH.TTC,Microsoft YaHei UI",
            ],
        }
        self.hardlink_map: dict[str, list[str]] = {}
        self.cache_cleared_count = 0
        self.scheduled_deletes: list[Path] = []
        self.scheduled_replaces: list[tuple[Path, Path]] = []
        self.allow_schedule_reboot: bool = True

    def is_admin(self) -> bool:
        return self.admin

    def get_boot_session_id(self) -> str:
        return self.boot_id

    def get_os_version(self) -> dict[str, str]:
        return {
            "product_name": "Windows 11 Pro",
            "display_version": "25H2",
            "current_build": "26200",
            "ubr": "10075",
        }

    def get_hardlinks(self, path: Path) -> list[str]:
        return list(self.hardlink_map.get(path.name.lower(), [str(path)]))

    def read_hklm_fonts(self) -> dict[str, str]:
        return dict(self.hklm_fonts)

    def read_hkcu_fonts(self) -> dict[str, str]:
        return dict(self.hkcu_fonts)

    def set_hklm_font_value(self, name: str, value: str) -> None:
        self.hklm_fonts[name] = value

    def delete_hklm_font_value(self, name: str) -> None:
        self.hklm_fonts.pop(name, None)

    def read_system_link(self) -> dict[str, list[str]]:
        return {
            k: list(v)
            for k, v in self.system_link.items()
            if any("msyh" in line.lower() for line in v)
        }

    def read_single_system_link(self, name: str) -> list[str] | None:
        if name not in self.system_link:
            return None
        return list(self.system_link[name])

    def system_link_value_exists(self, name: str) -> bool:
        return name in self.system_link

    def set_system_link_value(self, name: str, lines: list[str]) -> None:
        self.system_link[name] = list(lines)

    def get_font_cache_service_status(self) -> str:
        return "running"

    def list_font_cache_dir(self) -> tuple[list[str] | None, bool]:
        if not self.admin:
            return None, True
        return sorted(p.name for p in self.fontcache_dir.iterdir()), False

    def clear_font_caches(self) -> list[str]:
        self.cache_cleared_count += 1
        return ["Cleared fake font caches", "Broadcast WM_FONTCHANGE"]

    def schedule_delete_on_reboot(self, path: Path) -> bool:
        if not self.allow_schedule_reboot:
            return False
        self.scheduled_deletes.append(path)
        return True

    def schedule_replace_on_reboot(self, src: Path, dst: Path) -> bool:
        if not self.allow_schedule_reboot:
            return False
        self.scheduled_replaces.append((src, dst))
        return True

    def probe_dwrite_gdi(self) -> dict[str, Any]:
        return {"dwrite": {"families": {}}, "gdi_head_revisions": []}


@pytest.fixture
def fake_platform(tmp_path: Path) -> FakeWindowsPlatform:
    plat = FakeWindowsPlatform(tmp_path)
    for fname in ("msyh.ttc", "msyhbd.ttc", "msyhl.ttc"):
        build_synthetic_ttc(plat.fonts_dir / fname)
        plat.hardlink_map[fname] = [
            rf"C:\Windows\Fonts\{fname}",
            rf"C:\Windows\WinSxS\amd64_yahei\{fname}",
        ]
    return plat
