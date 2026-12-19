"""Bilingual (English / 简体中文) interactive guided CLI using stdlib only."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from yahei_replacer.constants import EXIT_OK, WEIGHT_ORDER, WEIGHT_SPECS
from yahei_replacer.errors import YaheiReplacerError
from yahei_replacer.win32 import WindowsPlatform

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "title": "=== Microsoft YaHei Replacer ===",
        "status_line": "State: {lifecycle} | Pending reboot: {reboot} | Drift: {drift} | Admin: {admin}",
        "yes": "Yes",
        "no": "No",
        "menu_title": "\nWhat would you like to do?",
        "menu_1": "  1. Build / package a Font Bundle",
        "menu_2": "  2. Deploy a Font Bundle (apply)",
        "menu_3": "  3. Check status & diagnostics (status / doctor)",
        "menu_4": "  4. Inspect a font file (inspect)",
        "menu_5": "  5. Re-apply after Windows Update (re-apply)",
        "menu_6": "  6. Restore default Microsoft YaHei (restore)",
        "menu_7": "  7. Switch language / 切换语言",
        "menu_0": "  0. Exit",
        "choose": "Enter choice: ",
        "invalid_choice": "Invalid choice, please try again.",
        "bye": "Goodbye.",
        "cancelled": "Cancelled.",
        "back": "  0. Back",
        "build_title": "\nHow do you want to create the Font Bundle?",
        "build_1": "  1. Ready-made msyh.ttc / msyhbd.ttc / msyhl.ttc folder",
        "build_2": "  2. Single font file (variable or static)",
        "build_3": "  3. Three separate weight files (Regular / Bold / Light)",
        "build_4": "  4. From a TOML recipe file (or generate a starter template)",
        "prompt_ttc_dir": "Folder containing msyh.ttc / msyhbd.ttc / msyhl.ttc: ",
        "detected_files": "Detected files: {files}",
        "no_ttc_found": "No msyh.ttc, msyhbd.ttc, or msyhl.ttc found in that folder.",
        "prompt_out_dir": "Output Font Bundle folder [{default}]: ",
        "prompt_partial": "Only {count}/3 weights found. Build partial weights anyway? [y/N]: ",
        "checking": "Validating fonts...",
        "building": "Packaging Font Bundle...",
        "check_ok": "Validation passed.",
        "bundle_ready": "Font Bundle ready at: {path}",
        "offer_deploy": "Proceed to Deploy preview now? [Y/n]: ",
        "prompt_font": "Font file path: ",
        "prompt_weight_font": "{label} font path (leave blank to skip): ",
        "prompt_face": "Collection has {count} faces. Select face index [0]: ",
        "prompt_recipe_action": "\n  1. Build from existing recipe.toml\n  2. Generate starter single-font template\n  3. Generate starter multi-font template\n  0. Back",
        "prompt_recipe_path": "Path to recipe.toml: ",
        "prompt_template_out": "Save template to [{default}]: ",
        "template_saved": "Template saved to: {path}",
        "prompt_bundle_dir": "Font Bundle folder [{default}]: ",
        "prompt_bundle_dir_empty": "Font Bundle folder: ",
        "looks_like_raw_ttc": "This folder has msyh*.ttc files but no bundle.json. It looks like a ready-made TTC folder, not a Font Bundle.",
        "offer_pack_first": "Validate and package it into a Font Bundle first? [Y/n]: ",
        "dry_run_header": "\n--- Planned Actions (dry-run preview) ---",
        "need_admin": "\nThis step requires Administrator privileges.\nOpen an elevated terminal (or use Windows 11 sudo) and run:\n  {cmd}",
        "confirm_apply": "\nApply these changes now? [y/N]: ",
        "done_reboot": "\nDone. Please reboot Windows manually to finish reloading font caches.",
        "warnings_header": "Warnings ({count}):",
        "error_prefix": "Error: {msg}",
        "status_header": "\n--- Status & Diagnostics ---",
        "hklm_count": "HKLM YaHei registry entries: {count}",
        "hkcu_warn": "Per-user HKCU shadowing detected ({count} entries). This can override HKLM redirection for your user.",
        "syslink_count": "FontLink\\SystemLink entries referencing msyh: {count}",
        "collision_warn": "Collision copies in Fonts dir: {files}",
        "stock_status": "  Stock {file}: clean={clean}, winsxs_hardlinked={linked} ({detail})",
        "fontcache_status": "FontCache service: {svc} | Cache dir check: {cache_state}",
        "dwrite_header": "DirectWrite loaded files:",
        "inspect_hint_prebuilt": "Hint: This looks like a ready-made YaHei TTC. Choose menu 1 -> 1 to package its folder into a Font Bundle.",
        "restore_title": "\nRestore mode:\n  1. Surgical Rollback (recommended)\n  2. Emergency --reset-registry (if state.json is missing or corrupt)\n  0. Back",
        "confirm_restore": "\nExecute restore now? [y/N]: ",
        "confirm_reapply": "\nRe-apply persisted bundle now? [y/N]: ",
    },
    "zh": {
        "title": "=== Microsoft YaHei Replacer（微软雅黑替换工具）===",
        "status_line": "状态：{lifecycle} | 待重启：{reboot} | 漂移：{drift} | 管理员：{admin}",
        "yes": "是",
        "no": "否",
        "menu_title": "\n请选择操作：",
        "menu_1": "  1. 制作 / 打包 Font Bundle（字体包）",
        "menu_2": "  2. 部署 Font Bundle（apply）",
        "menu_3": "  3. 查看状态与体检（status / doctor）",
        "menu_4": "  4. 检查单个字体文件（inspect）",
        "menu_5": "  5. Windows 更新后重新应用（re-apply）",
        "menu_6": "  6. 还原默认微软雅黑（restore）",
        "menu_7": "  7. 切换语言 / Switch language",
        "menu_0": "  0. 退出",
        "choose": "请输入选项：",
        "invalid_choice": "无效选项，请重试。",
        "bye": "已退出。",
        "cancelled": "已取消。",
        "back": "  0. 返回",
        "build_title": "\n请选择字体包制作方式：",
        "build_1": "  1. 已有现成的 msyh.ttc / msyhbd.ttc / msyhl.ttc 文件夹",
        "build_2": "  2. 单个字体文件（可变字体或静态字体）",
        "build_3": "  3. 分别指定三个字重（常规 / 粗体 / 细体）",
        "build_4": "  4. 使用 TOML 配方文件（或生成入门模板）",
        "prompt_ttc_dir": "请输入包含 msyh.ttc / msyhbd.ttc / msyhl.ttc 的文件夹路径：",
        "detected_files": "检测到文件：{files}",
        "no_ttc_found": "该文件夹中未找到 msyh.ttc、msyhbd.ttc 或 msyhl.ttc。",
        "prompt_out_dir": "输出 Font Bundle 目录 [{default}]：",
        "prompt_partial": "仅找到 {count}/3 个字重，是否继续部分打包？[y/N]：",
        "checking": "正在校验字体...",
        "building": "正在打包 Font Bundle...",
        "check_ok": "校验通过。",
        "bundle_ready": "Font Bundle 已生成：{path}",
        "offer_deploy": "是否现在进入部署预览？[Y/n]：",
        "prompt_font": "请输入字体文件路径：",
        "prompt_weight_font": "{label} 字体文件路径（留空跳过）：",
        "prompt_face": "该集合包含 {count} 个子字体，请输入索引 [0]：",
        "prompt_recipe_action": "\n  1. 使用已有 recipe.toml 编译\n  2. 生成单字体模板\n  3. 生成多字体混排模板\n  0. 返回",
        "prompt_recipe_path": "请输入 recipe.toml 路径：",
        "prompt_template_out": "模板保存路径 [{default}]：",
        "template_saved": "模板已保存：{path}",
        "prompt_bundle_dir": "请输入 Font Bundle 目录 [{default}]：",
        "prompt_bundle_dir_empty": "请输入 Font Bundle 目录：",
        "looks_like_raw_ttc": "该目录包含 msyh*.ttc 文件，但缺少 bundle.json，看起来是现成的 TTC 文件夹，而不是已打包的 Font Bundle。",
        "offer_pack_first": "是否先将其校验并打包为 Font Bundle？[Y/n]：",
        "dry_run_header": "\n--- 计划执行的操作（预览模式）---",
        "need_admin": "\n此操作需要管理员权限。\n请在管理员终端（或使用 Windows 11 sudo）执行：\n  {cmd}",
        "confirm_apply": "\n确认立即应用以上更改？[y/N]：",
        "done_reboot": "\n已完成。请手动重启 Windows 以完成字体缓存重载。",
        "warnings_header": "警告（{count} 条）：",
        "error_prefix": "错误：{msg}",
        "status_header": "\n--- 状态与体检 ---",
        "hklm_count": "HKLM 雅黑注册表项：{count}",
        "hkcu_warn": "检测到当前用户 HKCU 字体遮蔽（{count} 项），可能会覆盖 HKLM 重定向。",
        "syslink_count": "引用 msyh 的 FontLink\\SystemLink 项数：{count}",
        "collision_warn": "Fonts 目录中存在冲突副本：{files}",
        "stock_status": "  原版 {file}：干净={clean}，WinSxS硬链接={linked}（{detail}）",
        "fontcache_status": "FontCache 服务：{svc} | 缓存目录检查：{cache_state}",
        "dwrite_header": "DirectWrite 当前加载的文件：",
        "inspect_hint_prebuilt": "提示：这是现成的双面雅黑 TTC。请在主菜单选择 1 -> 1 直接打包其所在文件夹。",
        "restore_title": "\n请选择还原方式：\n  1. 精细回滚（推荐）\n  2. 紧急重置 --reset-registry（用于 state.json 丢失或损坏）\n  0. 返回",
        "confirm_restore": "\n确认立即执行还原？[y/N]：",
        "confirm_reapply": "\n确认立即重新应用已保存的字体包？[y/N]：",
    },
}

_WEIGHT_LABELS = {
    "en": {"regular": "Regular", "bold": "Bold", "light": "Light"},
    "zh": {"regular": "常规 (Regular)", "bold": "粗体 (Bold)", "light": "细体 (Light)"},
}


def _clean_path(raw: str) -> Path:
    stripped = raw.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ('"', "'"):
        stripped = stripped[1:-1].strip()
    return Path(stripped)


def _confirm(input_fn: InputFn, prompt: str, *, default_yes: bool = False) -> bool:
    ans = input_fn(prompt).strip().lower()
    if not ans:
        return default_yes
    return ans in ("y", "yes")


class _InteractiveSession:
    def __init__(
        self,
        state_dir: Path,
        platform: WindowsPlatform,
        *,
        lang: str,
        input_fn: InputFn,
        output_fn: OutputFn,
    ) -> None:
        self.state_dir = state_dir
        self.platform = platform
        self.lang = lang
        self.input_fn = input_fn
        self.output_fn = output_fn
        self.last_bundle_dir: Path | None = None

    def t(self, key: str, **kwargs: object) -> str:
        text = _STRINGS[self.lang][key]
        return text.format(**kwargs) if kwargs else text

    def _print_warnings(self, warnings: list[str]) -> None:
        if not warnings:
            return
        self.output_fn(self.t("warnings_header", count=len(warnings)))
        for w in warnings:
            self.output_fn(f"  - {w}")

    def _ask_face_if_collection(self, font_path: Path) -> int | None:
        from yahei_replacer.font_pipeline import inspect_font

        info = inspect_font(font_path)
        if not info["is_collection"] or info["face_count"] <= 1:
            return None
        for face in info["faces"]:
            self.output_fn(
                f"  [{face['index']}] {face['family']} / {face['subfamily']} "
                f"| {face['outline_format']} UPM={face['units_per_em']}"
            )
        raw = self.input_fn(self.t("prompt_face", count=info["face_count"])).strip()
        if not raw:
            return 0
        try:
            return int(raw)
        except ValueError:
            return 0

    def _handle_pack_ttc_dir(self, prefilled_dir: Path | None = None) -> Path | None:
        from yahei_replacer.font_pipeline import pack_prebuilt_ttc_bundle

        if prefilled_dir is None:
            raw = self.input_fn(self.t("prompt_ttc_dir"))
            if not raw.strip():
                return None
            ttc_dir = _clean_path(raw)
        else:
            ttc_dir = prefilled_dir

        if not ttc_dir.is_dir():
            self.output_fn(self.t("error_prefix", msg=f"Not a directory: {ttc_dir}"))
            return None

        found = [
            WEIGHT_SPECS[w].stock_file
            for w in WEIGHT_ORDER
            if (ttc_dir / WEIGHT_SPECS[w].stock_file).is_file()
        ]
        if not found:
            self.output_fn(self.t("no_ttc_found"))
            return None
        self.output_fn(self.t("detected_files", files=", ".join(found)))

        allow_partial = False
        if len(found) < 3:
            if not _confirm(self.input_fn, self.t("prompt_partial", count=len(found)), default_yes=False):
                self.output_fn(self.t("cancelled"))
                return None
            allow_partial = True

        default_out = str((Path.cwd() / "yahei-bundle").resolve())
        raw_out = self.input_fn(self.t("prompt_out_dir", default=default_out))
        out_dir = _clean_path(raw_out) if raw_out.strip() else Path(default_out)

        self.output_fn(self.t("checking"))
        check_res = pack_prebuilt_ttc_bundle(
            ttc_dir,
            allow_partial_weights=allow_partial,
            check_only=True,
        )
        self._print_warnings(check_res.warnings)
        self.output_fn(self.t("check_ok"))

        self.output_fn(self.t("building"))
        build_res = pack_prebuilt_ttc_bundle(
            ttc_dir,
            out_dir=out_dir,
            allow_partial_weights=allow_partial,
            check_only=False,
        )
        self.last_bundle_dir = build_res.out_dir
        self.output_fn(self.t("bundle_ready", path=build_res.out_dir))
        if _confirm(self.input_fn, self.t("offer_deploy"), default_yes=True):
            self._handle_apply(prefilled_bundle=build_res.out_dir)
        return build_res.out_dir

    def _handle_build_menu(self) -> None:
        from yahei_replacer.font_pipeline import build_bundle
        from yahei_replacer.recipe import (
            apply_cli_overrides,
            load_recipe,
            recipe_from_cli_shortcuts,
            render_init_recipe,
        )

        self.output_fn(self.t("build_title"))
        self.output_fn(self.t("build_1"))
        self.output_fn(self.t("build_2"))
        self.output_fn(self.t("build_3"))
        self.output_fn(self.t("build_4"))
        self.output_fn(self.t("back"))
        choice = self.input_fn(self.t("choose")).strip()

        if choice == "0":
            return
        if choice == "1":
            self._handle_pack_ttc_dir()
            return
        if choice == "2":
            raw = self.input_fn(self.t("prompt_font"))
            if not raw.strip():
                return
            font_path = _clean_path(raw)
            face = self._ask_face_if_collection(font_path)
            recipe = recipe_from_cli_shortcuts(font=font_path, face=face)
        elif choice == "3":
            paths: dict[str, Path | None] = {}
            for w in WEIGHT_ORDER:
                raw = self.input_fn(
                    self.t("prompt_weight_font", label=_WEIGHT_LABELS[self.lang][w])
                )
                paths[w] = _clean_path(raw) if raw.strip() else None
            provided = sum(1 for p in paths.values() if p is not None)
            if provided == 0:
                return
            allow_partial = False
            if provided < 3:
                if not _confirm(
                    self.input_fn, self.t("prompt_partial", count=provided), default_yes=False
                ):
                    self.output_fn(self.t("cancelled"))
                    return
                allow_partial = True
            recipe = recipe_from_cli_shortcuts(
                regular=paths["regular"],
                bold=paths["bold"],
                light=paths["light"],
            )
            apply_cli_overrides(recipe, allow_partial_weights=allow_partial)
        elif choice == "4":
            self.output_fn(self.t("prompt_recipe_action"))
            sub_choice = self.input_fn(self.t("choose")).strip()
            if sub_choice == "0":
                return
            if sub_choice in ("2", "3"):
                template = "single" if sub_choice == "2" else "multi"
                default_file = str((Path.cwd() / "recipe.toml").resolve())
                raw_out = self.input_fn(self.t("prompt_template_out", default=default_file))
                out_file = _clean_path(raw_out) if raw_out.strip() else Path(default_file)
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_text(render_init_recipe(template), encoding="utf-8")
                self.output_fn(self.t("template_saved", path=out_file))
                return
            if sub_choice == "1":
                raw = self.input_fn(self.t("prompt_recipe_path"))
                if not raw.strip():
                    return
                recipe = load_recipe(_clean_path(raw))
            else:
                self.output_fn(self.t("invalid_choice"))
                return
        else:
            self.output_fn(self.t("invalid_choice"))
            return

        default_out = str((Path.cwd() / "yahei-bundle").resolve())
        raw_out = self.input_fn(self.t("prompt_out_dir", default=default_out))
        out_dir = _clean_path(raw_out) if raw_out.strip() else Path(default_out)

        self.output_fn(self.t("checking"))
        check_res = build_bundle(
            recipe,
            check_only=True,
            state_dir=self.state_dir,
            platform=self.platform,
        )
        self._print_warnings(check_res.warnings)
        self.output_fn(self.t("check_ok"))

        self.output_fn(self.t("building"))
        build_res = build_bundle(
            recipe,
            out_dir=out_dir,
            check_only=False,
            state_dir=self.state_dir,
            platform=self.platform,
        )
        self.last_bundle_dir = build_res.out_dir
        self.output_fn(self.t("bundle_ready", path=build_res.out_dir))
        if _confirm(self.input_fn, self.t("offer_deploy"), default_yes=True):
            self._handle_apply(prefilled_bundle=build_res.out_dir)

    def _print_dry_run_actions(self, actions: list[str], warnings: list[str]) -> None:
        self.output_fn(self.t("dry_run_header"))
        for line in actions:
            self.output_fn(f"  - {line}")
        self._print_warnings(warnings)

    def _handle_apply(self, prefilled_bundle: Path | None = None) -> None:
        from yahei_replacer.deploy import apply_bundle

        if prefilled_bundle is not None:
            bundle_dir = prefilled_bundle
        elif self.last_bundle_dir is not None:
            raw = self.input_fn(self.t("prompt_bundle_dir", default=str(self.last_bundle_dir)))
            bundle_dir = _clean_path(raw) if raw.strip() else self.last_bundle_dir
        else:
            raw = self.input_fn(self.t("prompt_bundle_dir_empty"))
            if not raw.strip():
                return
            bundle_dir = _clean_path(raw)

        # Smart hint if user points directly at a raw msyh*.ttc folder.
        has_manifest = (bundle_dir / "bundle.json").is_file()
        has_ttc = any(
            (bundle_dir / WEIGHT_SPECS[w].stock_file).is_file() for w in WEIGHT_ORDER
        )
        if not has_manifest and has_ttc:
            self.output_fn(self.t("looks_like_raw_ttc"))
            if _confirm(self.input_fn, self.t("offer_pack_first"), default_yes=True):
                self._handle_pack_ttc_dir(prefilled_dir=bundle_dir)
            return

        preview = apply_bundle(bundle_dir, self.state_dir, self.platform, dry_run=True)
        self._print_dry_run_actions(preview.planned_actions, preview.warnings)

        if not self.platform.is_admin():
            self.output_fn(
                self.t("need_admin", cmd=f'yahei-replacer apply "{bundle_dir}"')
            )
            return

        if not _confirm(self.input_fn, self.t("confirm_apply"), default_yes=False):
            self.output_fn(self.t("cancelled"))
            return

        result = apply_bundle(bundle_dir, self.state_dir, self.platform, dry_run=False)
        self._print_warnings(result.warnings)
        self.output_fn(self.t("done_reboot"))

    def _handle_status_doctor(self) -> None:
        from yahei_replacer.deploy import get_status, run_doctor

        st = get_status(self.state_dir, self.platform)
        doc = run_doctor(self.state_dir, self.platform)
        self.output_fn(self.t("status_header"))
        self.output_fn(
            self.t(
                "status_line",
                lifecycle=st.lifecycle,
                reboot=self.t("yes") if st.pending_reboot else self.t("no"),
                drift=st.drift_count,
                admin=self.t("yes") if doc.admin else self.t("no"),
            )
        )
        self.output_fn(self.t("hklm_count", count=len(doc.checks.get("hklm_fonts") or {})))
        hkcu = doc.checks.get("hkcu_fonts") or {}
        if hkcu:
            self.output_fn(self.t("hkcu_warn", count=len(hkcu)))
        self.output_fn(
            self.t("syslink_count", count=(doc.checks.get("system_link") or {}).get("count", 0))
        )
        collisions = doc.checks.get("collision_copies") or []
        if collisions:
            self.output_fn(
                self.t("collision_warn", files=", ".join(Path(p).name for p in collisions))
            )
        for entry in doc.checks.get("disk_stock") or []:
            if entry.get("exists"):
                self.output_fn(
                    self.t(
                        "stock_status",
                        file=entry["file"],
                        clean=entry["clean_stock"],
                        linked=entry["winsxs_hardlinked"],
                        detail=entry["detail"],
                    )
                )
        fc = doc.checks.get("font_cache") or {}
        self.output_fn(
            self.t(
                "fontcache_status",
                svc=fc.get("service_status", "unknown"),
                cache_state=(fc.get("cache_dir") or {}).get("status", "unknown"),
            )
        )
        families = ((doc.checks.get("dwrite_gdi") or {}).get("dwrite") or {}).get("families") or {}
        if families:
            self.output_fn(self.t("dwrite_header"))
            for fam, faces in families.items():
                paths = sorted({p for f in faces for p in f.get("file_paths", [])})
                self.output_fn(f"  {fam}: {', '.join(paths)}")
        self._print_warnings(doc.warnings)

    def _handle_inspect(self) -> None:
        from yahei_replacer.font_pipeline import inspect_font

        raw = self.input_fn(self.t("prompt_font"))
        if not raw.strip():
            return
        font_path = _clean_path(raw)
        info = inspect_font(font_path)
        self.output_fn(f"{info['path']} ({info['size_bytes']} B, {info['face_count']} face(s))")
        for face in info["faces"]:
            cov = face["coverage"]
            self.output_fn(
                f"  [{face['index']}] {face['family']} / {face['subfamily']} "
                f"| {face['outline_format']} UPM={face['units_per_em']} "
                f"glyphs={face['num_glyphs']} vert={face['has_gsub_vert']} hint={face['has_hinting']}"
            )
            self.output_fn(
                f"      coverage: total={cov['total']} ascii={cov['printable_ascii']} "
                f"cjk={cov['cjk_unified']} extA={cov['cjk_ext_a']} smp={cov['smp']}"
            )
        if (
            info["is_collection"]
            and info["face_count"] == 2
            and any("microsoft yahei" in f["family"].lower() for f in info["faces"])
        ):
            self.output_fn(self.t("inspect_hint_prebuilt"))

    def _handle_reapply(self) -> None:
        from yahei_replacer.deploy import reapply_deployment

        preview = reapply_deployment(self.state_dir, self.platform, dry_run=True)
        self._print_dry_run_actions(preview.planned_actions, preview.warnings)
        if not self.platform.is_admin():
            self.output_fn(self.t("need_admin", cmd="yahei-replacer re-apply"))
            return
        if not _confirm(self.input_fn, self.t("confirm_reapply"), default_yes=False):
            self.output_fn(self.t("cancelled"))
            return
        result = reapply_deployment(self.state_dir, self.platform, dry_run=False)
        self._print_warnings(result.warnings)
        self.output_fn(self.t("done_reboot"))

    def _handle_restore(self) -> None:
        from yahei_replacer.deploy import restore_deployment

        self.output_fn(self.t("restore_title"))
        choice = self.input_fn(self.t("choose")).strip()
        if choice == "0":
            return
        if choice == "1":
            reset_reg = False
            cmd = "yahei-replacer restore"
        elif choice == "2":
            reset_reg = True
            cmd = "yahei-replacer restore --reset-registry"
        else:
            self.output_fn(self.t("invalid_choice"))
            return

        preview = restore_deployment(
            self.state_dir, self.platform, dry_run=True, reset_registry=reset_reg
        )
        self._print_dry_run_actions(preview.planned_actions, preview.warnings)
        if not self.platform.is_admin():
            self.output_fn(self.t("need_admin", cmd=cmd))
            return
        if not _confirm(self.input_fn, self.t("confirm_restore"), default_yes=False):
            self.output_fn(self.t("cancelled"))
            return
        result = restore_deployment(
            self.state_dir, self.platform, dry_run=False, reset_registry=reset_reg
        )
        self._print_warnings(result.warnings)
        self.output_fn(self.t("done_reboot"))

    def run(self) -> int:
        from yahei_replacer.deploy import get_status

        while True:
            st = get_status(self.state_dir, self.platform)
            self.output_fn("")
            self.output_fn(self.t("title"))
            self.output_fn(
                self.t(
                    "status_line",
                    lifecycle=st.lifecycle,
                    reboot=self.t("yes") if st.pending_reboot else self.t("no"),
                    drift=st.drift_count,
                    admin=self.t("yes") if self.platform.is_admin() else self.t("no"),
                )
            )
            self.output_fn(self.t("menu_title"))
            for i in range(1, 8):
                self.output_fn(self.t(f"menu_{i}"))
            self.output_fn(self.t("menu_0"))
            choice = self.input_fn(self.t("choose")).strip()

            try:
                if choice == "0":
                    self.output_fn(self.t("bye"))
                    return EXIT_OK
                if choice == "1":
                    self._handle_build_menu()
                elif choice == "2":
                    self._handle_apply()
                elif choice == "3":
                    self._handle_status_doctor()
                elif choice == "4":
                    self._handle_inspect()
                elif choice == "5":
                    self._handle_reapply()
                elif choice == "6":
                    self._handle_restore()
                elif choice == "7":
                    new_lang = _prompt_language(self.input_fn, self.output_fn)
                    if new_lang is not None:
                        self.lang = new_lang
                else:
                    self.output_fn(self.t("invalid_choice"))
            except YaheiReplacerError as exc:
                self.output_fn(self.t("error_prefix", msg=exc))


def _prompt_language(input_fn: InputFn, output_fn: OutputFn) -> str | None:
    while True:
        output_fn("=== Microsoft YaHei Replacer ===")
        output_fn("Select language / 请选择语言:")
        output_fn("  1. English")
        output_fn("  2. 简体中文")
        output_fn("  0. Exit / 退出")
        choice = input_fn("> ").strip()
        if choice == "1":
            return "en"
        if choice == "2":
            return "zh"
        if choice == "0":
            return None
        output_fn("Invalid choice / 无效选项，请重试。")


def run_interactive(
    state_dir: Path,
    platform: WindowsPlatform,
    *,
    initial_lang: str | None = None,
    input_fn: InputFn | None = None,
    output_fn: OutputFn | None = None,
) -> int:
    """Launch the bilingual interactive wizard."""
    read_input = input_fn if input_fn is not None else input
    write_output = output_fn if output_fn is not None else print
    try:
        lang = initial_lang
        if lang is None:
            lang = _prompt_language(read_input, write_output)
            if lang is None:
                return EXIT_OK
        session = _InteractiveSession(
            state_dir,
            platform,
            lang=lang,
            input_fn=read_input,
            output_fn=write_output,
        )
        return session.run()
    except (EOFError, KeyboardInterrupt):
        write_output("")
        return EXIT_OK
