"""Generate distinguishable msyh*_custom.ttc test collections for CI probing.

Copies stock Microsoft YaHei TTC collections from --src-dir, bumps head.fontRevision
and name ID 5 (Version), strips DSIG if present, and writes *_custom.ttc outputs
with shared tables preserved.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fontTools.ttLib import TTCollection

FONT_PAIRS = (
    ("msyh.ttc", "msyh_custom.ttc"),
    ("msyhbd.ttc", "msyhbd_custom.ttc"),
    ("msyhl.ttc", "msyhl_custom.ttc"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build distinguishable msyh*_custom.ttc files for DirectWrite/GDI isolation tests."
    )
    parser.add_argument(
        "--src-dir",
        type=Path,
        default=Path(r"C:\Windows\Fonts"),
        help="Directory containing stock msyh*.ttc files (default: C:\\Windows\\Fonts).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="Output directory for generated msyh*_custom.ttc files.",
    )
    parser.add_argument(
        "--version-tag",
        default="99.125-CI-PROBE",
        help="Version string written to name ID 5 as 'Version <tag>' (default: 99.125-CI-PROBE).",
    )
    parser.add_argument(
        "--font-revision",
        type=float,
        default=99.125,
        help="head.fontRevision value (16.16 fixed point) written to each subfont (default: 99.125).",
    )
    return parser.parse_args()


def stamp_collection(src: Path, dst: Path, version_tag: str, font_revision: float) -> dict:
    ttc = TTCollection(str(src), lazy=False)
    version_text = f"Version {version_tag}"

    for font in ttc.fonts:
        font["head"].fontRevision = font_revision
        name_table = font["name"]
        updated_records = 0
        for rec in name_table.names:
            if rec.nameID == 5:
                name_table.setName(
                    version_text,
                    5,
                    rec.platformID,
                    rec.platEncID,
                    rec.langID,
                )
                updated_records += 1
        if updated_records == 0:
            name_table.setName(version_text, 5, 3, 1, 0x0409)
        if "DSIG" in font:
            del font["DSIG"]

    dst.parent.mkdir(parents=True, exist_ok=True)
    ttc.save(str(dst), shareTables=True)
    return {
        "source": str(src),
        "output": str(dst),
        "subfonts": len(ttc.fonts),
        "size_bytes": dst.stat().st_size,
        "version_string": version_text,
        "head_font_revision": font_revision,
    }


def main() -> int:
    args = parse_args()
    primary = args.src_dir / "msyh.ttc"
    if not primary.is_file():
        raise SystemExit(f"ERROR: Required stock font not found: {primary}")

    generated = []
    for src_name, dst_name in FONT_PAIRS:
        src_path = args.src_dir / src_name
        if not src_path.is_file():
            print(f"WARN: Skipping missing optional file: {src_path}")
            continue
        dst_path = args.out_dir / dst_name
        info = stamp_collection(src_path, dst_path, args.version_tag, args.font_revision)
        generated.append(info)
        print(f"Generated {dst_name} ({info['subfonts']} subfonts, {info['size_bytes']} B)")

    print(json.dumps(generated, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
