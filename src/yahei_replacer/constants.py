"""Domain constants, Windows paths, registry keys, and stock YaHei specifications."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

# Uniform exit codes across all CLI subcommands (ADR-0004, ADR-0005).
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_WARN_OR_DRIFT = 2

# Versioned schema identifiers.
RECIPE_SCHEMA_VERSION = 1
BUNDLE_SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 1

# State Directory override environment variable.
STATE_DIR_ENV_VAR = "YAHEI_REPLACER_STATE_DIR"

# Canonical Windows filesystem paths.
WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")
WINDOWS_WINSXS_DIR = Path(r"C:\Windows\WinSxS")
FNTCACHE_DAT_PATH = Path(r"C:\Windows\System32\FNTCACHE.DAT")
FONTCACHE_SERVICE_DIR = Path(
    r"C:\Windows\ServiceProfiles\LocalService\AppData\Local\FontCache"
)

# Canonical Windows registry keys.
REG_HKLM_FONTS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
REG_HKCU_FONTS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
REG_SYSTEM_LINK = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink"
REG_CURRENT_VERSION = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"

# Stock vertical metric ratios relative to unitsPerEm (ADR-0002).
# Stock Microsoft YaHei: 2167 + 536 = 2703 / 2048 ≈ 1.320x
# Stock Microsoft YaHei UI: 2080 + 521 = 2601 / 2048 ≈ 1.270x
YAHEI_WIN_ASCENT_RATIO = 2167 / 2048
YAHEI_WIN_DESCENT_RATIO = 536 / 2048
YAHEI_UI_WIN_ASCENT_RATIO = 2080 / 2048
YAHEI_UI_WIN_DESCENT_RATIO = 521 / 2048
TYPO_ASCENT_RATIO = 1663 / 2048
TYPO_DESCENT_RATIO = -519 / 2048
TYPO_LINE_GAP_RATIO = 9 / 2048

# OS/2 flags and codepage bits.
OS2_FS_SELECTION_BOLD = 0x0020
OS2_FS_SELECTION_REGULAR = 0x0040
OS2_FS_SELECTION_USE_TYPO_METRICS = 0x0080
OS2_FS_SELECTION_WWS = 0x0100
OS2_CP936_BIT = 1 << 18

# Validation thresholds.
MAX_TTF_GLYPHS = 65535
DEFAULT_NORMALIZED_UPM = 2048

# Built-in lifecycle states (ADR-0004, ADR-0006).
LIFECYCLE_IDLE = "idle"
LIFECYCLE_PENDING_REBOOT_APPLY = "pending_reboot_apply"
LIFECYCLE_ACTIVE = "active"
LIFECYCLE_PENDING_REBOOT_RESTORE = "pending_reboot_restore"

DEPLOYMENT_STRATEGY_REGISTRY = "registry_redirection"

WEIGHT_ORDER: tuple[str, ...] = ("regular", "bold", "light")


@dataclass(frozen=True)
class WeightSpec:
    """Static OpenType and Windows registry metadata for a YaHei weight."""

    name: str
    weight_class: int
    default_wght: float
    stock_file: str
    custom_file: str
    fs_selection: int
    mac_style: int
    en_reg_key: str
    zh_reg_key: str
    yahei_family: str
    yahei_family_zh: str
    ui_family: str
    subfamily: str
    ps_yahei: str
    ps_ui: str
    typo_family_yahei: str | None
    typo_family_ui: str | None
    typo_subfamily: str | None


WEIGHT_SPECS: dict[str, WeightSpec] = {
    "regular": WeightSpec(
        name="regular",
        weight_class=400,
        default_wght=400.0,
        stock_file="msyh.ttc",
        custom_file="msyh_custom.ttc",
        fs_selection=0x0040,
        mac_style=0x0000,
        en_reg_key="Microsoft YaHei & Microsoft YaHei UI (TrueType)",
        zh_reg_key="微软雅黑 & Microsoft Yahei UI (TrueType)",
        yahei_family="Microsoft YaHei",
        yahei_family_zh="微软雅黑",
        ui_family="Microsoft YaHei UI",
        subfamily="Regular",
        ps_yahei="MicrosoftYaHei",
        ps_ui="MicrosoftYaHeiUI",
        typo_family_yahei=None,
        typo_family_ui=None,
        typo_subfamily=None,
    ),
    "bold": WeightSpec(
        name="bold",
        weight_class=700,
        default_wght=700.0,
        stock_file="msyhbd.ttc",
        custom_file="msyhbd_custom.ttc",
        fs_selection=0x0020,
        mac_style=0x0001,
        en_reg_key="Microsoft YaHei Bold & Microsoft YaHei UI Bold (TrueType)",
        zh_reg_key="微软雅黑 Bold & Microsoft Yahei UI Bold (TrueType)",
        yahei_family="Microsoft YaHei",
        yahei_family_zh="微软雅黑",
        ui_family="Microsoft YaHei UI",
        subfamily="Bold",
        ps_yahei="MicrosoftYaHei-Bold",
        ps_ui="MicrosoftYaHeiUI-Bold",
        typo_family_yahei=None,
        typo_family_ui=None,
        typo_subfamily=None,
    ),
    "light": WeightSpec(
        name="light",
        weight_class=290,
        default_wght=290.0,
        stock_file="msyhl.ttc",
        custom_file="msyhl_custom.ttc",
        fs_selection=0x0100,
        mac_style=0x0000,
        en_reg_key="Microsoft YaHei Light & Microsoft YaHei UI Light (TrueType)",
        zh_reg_key="微软雅黑 Light & Microsoft Yahei UI Light (TrueType)",
        yahei_family="Microsoft YaHei Light",
        yahei_family_zh="微软雅黑 Light",
        ui_family="Microsoft YaHei UI Light",
        subfamily="Regular",
        ps_yahei="MicrosoftYaHeiLight",
        ps_ui="MicrosoftYaHeiUILight",
        typo_family_yahei="Microsoft YaHei",
        typo_family_ui="Microsoft YaHei UI",
        typo_subfamily="Light",
    ),
}

STOCK_TO_CUSTOM: dict[str, str] = {
    spec.stock_file.lower(): spec.custom_file for spec in WEIGHT_SPECS.values()
}
CUSTOM_TO_STOCK: dict[str, str] = {
    spec.custom_file.lower(): spec.stock_file for spec in WEIGHT_SPECS.values()
}


def default_state_dir() -> Path:
    """Return the canonical machine-wide State Directory path."""
    override = os.environ.get(STATE_DIR_ENV_VAR)
    if override:
        return Path(override)
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    return Path(program_data) / "MicrosoftYaHeiReplacer"
