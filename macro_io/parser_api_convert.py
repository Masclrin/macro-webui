# -*- coding: utf-8 -*-
"""宏文件 API：多格式导入 / 导出（2026-10-12 拆出，门面见 parser.py）。"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

from core import paths
from macro_io.parser_paths import macro_abs_from_rel


class MacroConvertApiMixin:
    def import_macros_from_folder(self, folder_path: str):
        try:
            src = Path(folder_path)
            if not src.exists() or not src.is_dir():
                return self._fail("目录不存在")

            copied = []
            for p in src.rglob("*.json"):
                rel_under_src = p.relative_to(src)
                target = paths.MACRO_ROOT / rel_under_src
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    target = target.with_name(target.stem + f"_{stamp}" + target.suffix)
                shutil.copy2(p, target)
                copied.append(target.relative_to(paths.BASE_DIR).as_posix())

            return self._ok(imported=copied, count=len(copied))
        except Exception as exc:
            return self._fail("导入宏失败", str(exc))

    def choose_import_folder(self):
        try:
            if self._window is None:
                return self._fail("窗口未就绪")
            result = self._window.create_file_dialog(self.webview.FOLDER_DIALOG, allow_multiple=False)
            if not result:
                return self._ok(canceled=True)
            return self._ok(path=result[0])
        except Exception as exc:
            return self._fail("打开目录选择器失败", str(exc))

    def choose_multi_format_files(self):
        try:
            if self._window is None:
                return self._fail("窗口未就绪")
            file_types = (
                "宏文件 (*.xml;*.lua;*.ahk;*.xmbcs;*.txt;*.json)",
                "Razer宏 (*.xml)",
                "Logitech宏 (*.lua)",
                "AutoHotkey (*.ahk)",
                "XMouse (*.xmbcs)",
                "文本宏 (*.txt)",
                "JSON宏 (*.json)",
            )
            result = self._window.create_file_dialog(
                self.webview.FileDialog.OPEN,
                allow_multiple=True,
                file_types=file_types,
            )
            if not result:
                return self._ok(canceled=True)
            return self._ok(files=list(result))
        except Exception as exc:
            return self._fail("打开文件选择器失败", str(exc))

    def import_multi_format_macros(self, file_paths: list):
        try:
            from macro_converter import (
                detect_format,
                create_converter,
                save_macro_rows_with_notes,
            )

            if not isinstance(file_paths, list) or not file_paths:
                return self._fail("未选择文件")

            output_dir = paths.MACRO_ROOT / "导入宏"
            output_dir.mkdir(parents=True, exist_ok=True)

            results = []
            for raw_path in file_paths:
                src = Path(raw_path)
                file_result = {
                    "file": src.name,
                    "status": "pending",
                    "message": "",
                    "output": "",
                }

                if not src.exists():
                    file_result["status"] = "failed"
                    file_result["message"] = "文件不存在"
                    results.append(file_result)
                    continue

                try:
                    source_text = src.read_text(encoding="utf-8")
                except Exception as read_err:
                    file_result["status"] = "failed"
                    file_result["message"] = f"读取失败: {read_err}"
                    results.append(file_result)
                    continue

                fmt = detect_format(str(src), source_text)
                if fmt is None:
                    file_result["status"] = "skipped"
                    file_result["message"] = f"无法识别格式 (扩展名: {src.suffix or '无'})"
                    results.append(file_result)
                    continue

                try:
                    converter = create_converter(fmt)
                    rows = converter.convert(source_text)
                except Exception as conv_err:
                    file_result["status"] = "failed"
                    file_result["message"] = f"转换失败({fmt}): {conv_err}"
                    results.append(file_result)
                    continue

                target = output_dir / f"{src.stem}.json"
                if target.exists():
                    stamp = time.strftime("%Y%m%d_%H%M%S")
                    target = output_dir / f"{src.stem}_{stamp}.json"

                try:
                    save_macro_rows_with_notes(target, rows)
                except Exception as save_err:
                    file_result["status"] = "failed"
                    file_result["message"] = f"保存失败: {save_err}"
                    results.append(file_result)
                    continue

                file_result["status"] = "success"
                file_result["message"] = converter.summary()
                file_result["output"] = target.relative_to(paths.BASE_DIR).as_posix()
                results.append(file_result)

            success_count = sum(1 for r in results if r["status"] == "success")
            skipped_count = sum(1 for r in results if r["status"] == "skipped")
            failed_count = sum(1 for r in results if r["status"] == "failed")

            return self._ok(
                results=results,
                success_count=success_count,
                skipped_count=skipped_count,
                failed_count=failed_count,
            )
        except Exception as exc:
            return self._fail("多格式导入失败", str(exc))

    _EXPORT_EXT_TO_FMT: dict[str, str] = {
        ".json": "original",
        ".xml": "razer",
        ".lua": "logitech",
        ".ahk": "ahk",
        ".xmbcs": "xmouse",
    }

    def choose_export_path(self, rel_path: str):
        try:
            if self._window is None:
                return self._fail("窗口未就绪")

            src_path = macro_abs_from_rel(rel_path)
            if not src_path.exists():
                return self._fail("宏文件不存在")

            stem = src_path.stem

            file_types = (
                "原始版 JSON (*.json)",
                "Razer XML (*.xml)",
                "Logitech Lua (*.lua)",
                "AutoHotkey (*.ahk)",
                "XMouse (*.xmbcs)",
            )

            result = self._window.create_file_dialog(
                self.webview.FileDialog.SAVE,
                allow_multiple=False,
                file_types=file_types,
                save_filename=stem + ".json",
            )
            if not result:
                return self._ok(canceled=True)
            # SAVE 对话框返回 str，不是 tuple。原先写 result[0] 会取到路径首字符
            # （例如 "C"），导出时把文件写到工作目录下名为 "C" 的文件，UI 却提示"已导出"。
            # 注意：FOLDER/OPEN 对话框返回的是 tuple，那里的 result[0] 是对的，不要改。
            path = result if isinstance(result, str) else (result[0] if result else "")
            return self._ok(path=path)
        except Exception as exc:
            return self._fail("打开保存对话框失败", str(exc))

    def export_macro(self, rel_path: str, save_path: str, ahk_v2: bool = False, razer_v3: bool = False,
                     logitech_ghub: bool = True, fps: int | None = None):
        try:
            src_path = macro_abs_from_rel(rel_path)
            if not src_path.exists():
                return self._fail("宏文件不存在")

            target = Path(save_path)
            ext = target.suffix.lower()
            fmt = self._EXPORT_EXT_TO_FMT.get(ext, "original")

            if fmt == "original":
                from macro_converter import (
                    _load_json_with_comments,
                    resolve_imports,
                    save_macro_rows_with_notes,
                )

                try:
                    parsed = _load_json_with_comments(src_path)
                except json.JSONDecodeError as exc:
                    return self._fail("无法解析JSON源文件", str(exc))

                if not isinstance(parsed, list):
                    return self._fail("JSON源文件顶层必须是数组")

                import_warnings: list[str] = []
                base_dir = os.path.dirname(str(src_path))
                parsed = resolve_imports(parsed, base_dir, warnings=import_warnings)

                target.parent.mkdir(parents=True, exist_ok=True)
                save_macro_rows_with_notes(target, parsed)

                return self._ok(
                    file=target.name,
                    path=str(target),
                    format="original",
                    warnings=import_warnings,
                )

            from macro_converter import (
                _load_json_with_comments,
                create_exporter,
                resolve_imports,
                _has_frame_delay,
                _count_frame_delays,
            )

            try:
                parsed = _load_json_with_comments(src_path)
            except json.JSONDecodeError as exc:
                return self._fail("无法解析JSON源文件", str(exc))

            if not isinstance(parsed, list):
                return self._fail("JSON源文件顶层必须是数组")

            import_warnings: list[str] = []
            base_dir = os.path.dirname(str(src_path))
            parsed = resolve_imports(parsed, base_dir, warnings=import_warnings)

            # 含 f 帧延迟且未提供 fps → 请求前端弹窗输入帧率
            if fps is None and _has_frame_delay(parsed):
                return self._ok(
                    need_fps=True,
                    f_count=_count_frame_delays(parsed),
                )

            is_v2 = (fmt == "ahk" and ahk_v2)
            synapse_version = 3 if (fmt == "razer" and razer_v3) else 4
            is_ghub = (fmt == "logitech" and logitech_ghub)
            exporter = create_exporter(fmt, parsed, is_v2=is_v2, synapse_version=synapse_version,
                                       logitech_ghub=is_ghub, fps=fps)
            output_text = exporter.export()

            all_warnings = import_warnings + exporter.warnings

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(output_text, encoding="utf-8")

            format_label = fmt
            if is_v2:
                format_label = "ahk_v2"
            elif fmt == "razer" and razer_v3:
                format_label = "razer_v3"
            elif fmt == "logitech":
                format_label = "logitech_ghub" if logitech_ghub else "logitech_lgs"

            return self._ok(
                file=target.name,
                path=str(target),
                format=format_label,
                warnings=all_warnings,
            )
        except Exception as exc:
            return self._fail("导出宏失败", str(exc))
