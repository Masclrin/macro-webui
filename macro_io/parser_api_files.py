# -*- coding: utf-8 -*-
"""宏文件 API：列表 / 读取 / 保存 / 增删改复制（2026-10-12 拆出，门面见 parser.py）。"""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any, Dict, List

from core import paths
from macro_io import marks as _mk
from macro_io import testpoints as _tp
from macro_io.parser_paths import ensure_json_suffix, macro_abs_from_rel, safe_rel, bound_executor_items
from macro_io.parser_rows import load_macro_rows_with_notes, save_macro_rows_with_notes
from macro_io.tree import attach_empty_folders, build_macro_tree


class MacroFileApiCoreMixin:
    @staticmethod
    def _migrate_sidecars(old_path: Path, new_path: Path) -> int:
        """把宏的伴生文件（测试点 / 行标记）跟着宏一起改名或移动。

        伴生文件名带宏的 stem（``.<stem>.macrotest.json`` / ``.<stem>.macrostyl.json``），
        只改宏文件名的话伴生文件会留在原地 → 改名后测试点和行标记**静默丢失**。
        """
        moved = 0
        for maker in (_tp.testpoint_path_for, _mk.mark_path_for):
            try:
                old_side = maker(old_path)
                if old_side.exists():
                    new_side = maker(new_path)
                    if not new_side.exists():
                        new_side.parent.mkdir(parents=True, exist_ok=True)
                        old_side.rename(new_side)
                        moved += 1
            except Exception:  # noqa: BLE001 - 伴生文件搬不动不该阻断主流程
                continue
        return moved

    def _list_macro_files(self, query: str = "") -> List[Dict[str, Any]]:
        query_l = query.strip().lower()
        files = []
        if not paths.MACRO_ROOT.exists():
            return files

        for p in paths.MACRO_ROOT.rglob("*.json"):
            # 跳过隐藏/临时文件（如测试点运行产生的 .xxx.__testrun.json）
            if p.name.startswith(".") or p.name.startswith("__"):
                continue
            # 跳过测试点伴生文件（.<stem>.macrotest.json）——它虽然以 . 开头，
            # 这里再显式挡一道，避免将来放宽前缀规则时把它当成宏列出来
            if _tp.is_testpoint_file(p):
                continue
            # 同理跳过行标记伴生文件（.<stem>.macrostyl.json）
            if _mk.is_mark_file(p):
                continue
            rel = p.relative_to(paths.BASE_DIR).as_posix()
            if query_l and query_l not in rel.lower() and query_l not in p.name.lower():
                continue
            files.append(
                {
                    "path": rel,
                    "name": p.name,
                    "folder": p.parent.relative_to(paths.BASE_DIR).as_posix(),
                    "size": p.stat().st_size,
                    "mtime": int(p.stat().st_mtime),
                }
            )

        files.sort(key=lambda x: x["path"])
        return files

    def _list_macro_dirs(self) -> List[str]:
        """宏根目录下所有子目录（相对 BASE_DIR 的 posix 路径）。

        只为"空文件夹也要能看见"服务：树是用宏文件反推的，空目录不在其中。
        隐藏/临时目录（`.`、`__` 开头）跳过，与文件扫描口径保持一致。
        """
        dirs: List[str] = []
        if not paths.MACRO_ROOT.exists():
            return dirs
        for p in paths.MACRO_ROOT.rglob("*"):
            if not p.is_dir():
                continue
            if p.name.startswith(".") or p.name.startswith("__"):
                continue
            try:
                dirs.append(p.relative_to(paths.BASE_DIR).as_posix())
            except ValueError:
                continue
        dirs.sort()
        return dirs

    def list_macros(self, query: str = ""):
        files = self._list_macro_files(query)
        return self._ok(items=files)

    def list_macro_tree(self, query: str = ""):
        files = self._list_macro_files(query)
        tree = build_macro_tree(files)
        # 搜关键字时不补空文件夹：它们没有任何宏，只会把搜索结果搅乱
        if not query.strip():
            tree = attach_empty_folders(tree, self._list_macro_dirs())
        return self._ok(items=files, tree=tree)

    def read_macro(self, rel_path: str):
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")

            rows = load_macro_rows_with_notes(path)
            return self._ok(path=safe_rel(rel_path), rows=rows)
        except Exception as exc:
            return self._fail("读取宏失败", str(exc))

    def save_macro(self, rel_path: str, rows: List[List[Any]]):
        try:
            if not isinstance(rows, list):
                return self._fail("rows 必须是数组")
            path = macro_abs_from_rel(rel_path)
            save_macro_rows_with_notes(path, rows)
            return self._ok(path=safe_rel(rel_path), count=len(rows))
        except Exception as exc:
            return self._fail("保存宏失败", str(exc))

    def create_macro(self, folder_rel: str = "宏", file_name: str = "新建宏.json"):
        try:
            file_name = ensure_json_suffix(file_name)
            folder = macro_abs_from_rel(folder_rel)
            folder.mkdir(parents=True, exist_ok=True)

            target = folder / file_name
            if target.exists():
                stamp = time.strftime("%Y%m%d_%H%M%S")
                target = folder / file_name.replace(".json", f"_{stamp}.json")

            if self.simplify_tool is not None:
                self.simplify_tool.save_macro(str(target), [])
            else:
                save_macro_rows_with_notes(target, [])
            rel = target.relative_to(paths.BASE_DIR).as_posix()
            return self._ok(path=rel)
        except Exception as exc:
            return self._fail("新建宏失败", str(exc))

    def rename_macro(self, old_rel: str, new_file_name: str, fix_refs: bool = False):
        """宏文件改名。

        fix_refs=True 时，连带把**所有引用了该宏的其它宏**里的 import 字符串
        改写成新路径（保持原有书写风格）。前端在检测到有引用时会弹窗让用户选。
        """
        try:
            old_path = macro_abs_from_rel(old_rel)
            if not old_path.exists():
                return self._fail("原文件不存在")

            new_name = ensure_json_suffix(new_file_name)
            new_path = old_path.with_name(new_name)
            if new_path.exists():
                return self._fail("目标文件已存在")

            old_key = safe_rel(old_rel)
            new_key = new_path.relative_to(paths.BASE_DIR).as_posix()

            macro_files: List[str] = []
            refs_before: List[Dict[str, Any]] = []
            if fix_refs:
                from macro_io import import_refs as _refs
                macro_files = self._all_macro_abs()
                refs_before = _refs.scan_references(
                    [{"kind": "file", "abs": str(old_path.resolve())}], macro_files
                )

            old_path.rename(new_path)
            self._migrate_sidecars(old_path, new_path)

            touched_triggers = set()
            for trigger, value in bound_executor_items(self):
                binding_paths = self._normalize_binding_paths(value)
                replaced = False
                for idx, p in enumerate(binding_paths):
                    if safe_rel(p) == old_key:
                        binding_paths[idx] = new_key
                        replaced = True
                if replaced:
                    self.executor.MACRO_BINDINGS[trigger] = binding_paths
                    touched_triggers.add(trigger)

            for trigger in touched_triggers:
                self._refresh_binding_cache(trigger, reason="宏重命名后刷新")

            self._persist_param_config()

            fixed: List[Dict[str, Any]] = []
            if fix_refs:
                from macro_io import import_refs as _refs
                fixed = _refs.rewrite_references(
                    {str(old_path.resolve()): str(new_path.resolve())}, macro_files
                )

            return self._ok(path=new_key, fixed=fixed, references=refs_before)
        except Exception as exc:
            return self._fail("重命名失败", str(exc))

    def move_macro(self, old_rel: str, target_folder_rel: str, fix_refs: bool = False):
        """宏文件移动到另一个文件夹。fix_refs 语义同 rename_macro。"""
        try:
            old_path = macro_abs_from_rel(old_rel)
            if not old_path.exists():
                return self._fail("原文件不存在")

            target_folder = macro_abs_from_rel(target_folder_rel)
            target_folder.mkdir(parents=True, exist_ok=True)

            new_path = target_folder / old_path.name
            if new_path.exists():
                return self._fail("目标位置已存在同名文件")

            old_key = safe_rel(old_rel)
            new_key = new_path.relative_to(paths.BASE_DIR).as_posix()

            macro_files: List[str] = []
            refs_before: List[Dict[str, Any]] = []
            if fix_refs:
                from macro_io import import_refs as _refs
                macro_files = self._all_macro_abs()
                refs_before = _refs.scan_references(
                    [{"kind": "file", "abs": str(old_path.resolve())}], macro_files
                )

            old_path.rename(new_path)
            self._migrate_sidecars(old_path, new_path)

            touched_triggers = set()
            for trigger, value in bound_executor_items(self):
                binding_paths = self._normalize_binding_paths(value)
                replaced = False
                for idx, p in enumerate(binding_paths):
                    if safe_rel(p) == old_key:
                        binding_paths[idx] = new_key
                        replaced = True
                if replaced:
                    self.executor.MACRO_BINDINGS[trigger] = binding_paths
                    touched_triggers.add(trigger)

            for trigger in touched_triggers:
                self._refresh_binding_cache(trigger, reason="宏移动后刷新")

            self._persist_param_config()

            fixed: List[Dict[str, Any]] = []
            if fix_refs:
                from macro_io import import_refs as _refs
                fixed = _refs.rewrite_references(
                    {str(old_path.resolve()): str(new_path.resolve())}, macro_files
                )

            return self._ok(path=new_key, fixed=fixed, references=refs_before)
        except Exception as exc:
            return self._fail("移动宏失败", str(exc))

    def copy_macro(self, src_rel: str, target_folder_rel: str = "", new_file_name: str = ""):
        """复制宏：可选目标目录 / 新文件名，同名自动加「副本」区分。

        与前端「复制宏」按钮的约定一致：
          · 目标目录为空        → 复制到**原目录**；
          · 新文件名为空        → 用「<原名>副本.json」；
          · 目标名已存在（含"新文件名与现有文件同名"）→ 自动改名加「副本」
            （已是「副本」则再补数字 _1/_2…），并在返回值里以 adjusted=True 提示。
        返回：path（新宏相对路径）、name（最终文件名）、adjusted、requested_name。
        """
        try:
            src_path = macro_abs_from_rel(src_rel)
            if not src_path.exists():
                return self._fail("原文件不存在")

            folder_text = str(target_folder_rel or "").strip()
            if folder_text:
                target_folder = macro_abs_from_rel(folder_text)
            else:
                target_folder = src_path.parent
            target_folder.mkdir(parents=True, exist_ok=True)

            raw_name = str(new_file_name or "").strip()
            if raw_name:
                requested_name = ensure_json_suffix(raw_name)
            else:
                requested_name = f"{src_path.stem}副本{src_path.suffix or '.json'}"

            final_name = requested_name
            adjusted = False
            if (target_folder / final_name).exists():
                adjusted = True
                stem = Path(final_name).stem
                ext = Path(final_name).suffix or ".json"
                if not stem.endswith("副本"):
                    stem = f"{stem}副本"
                candidate = target_folder / f"{stem}{ext}"
                counter = 1
                while candidate.exists() and counter <= 999:
                    candidate = target_folder / f"{stem}_{counter}{ext}"
                    counter += 1
                final_name = candidate.name

            target = target_folder / final_name
            shutil.copy2(src_path, target)
            new_key = target.relative_to(paths.BASE_DIR).as_posix()
            return self._ok(path=new_key, name=final_name, adjusted=adjusted,
                            requested_name=requested_name)
        except Exception as exc:
            return self._fail("复制宏失败", str(exc))

    def delete_macro(self, rel_path: str):
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("文件不存在")

            safe_rel_path = path.relative_to(paths.BASE_DIR).as_posix()
            touched_triggers = set()
            for trigger, value in bound_executor_items(self):
                # ⚠️ 局部变量不能叫 paths：会遮蔽模块级 core.paths（拆分切片 2.9 的旧坑，
                #    导致 delete_macro 一调用就 UnboundLocalError，被 except 吞成"删除失败"）
                kept = [p for p in self._normalize_binding_paths(value) if safe_rel(p) != safe_rel_path]
                if len(kept) == len(self._normalize_binding_paths(value)):
                    continue

                if kept:
                    self.executor.MACRO_BINDINGS[trigger] = kept
                    touched_triggers.add(trigger)
                else:
                    self.executor.MACRO_BINDINGS.pop(trigger, None)
                    self.executor.MACRO_RUNTIME_SETTINGS.pop(trigger, None)
                    self._invalidate_binding_cache(trigger)

            path.unlink()

            for trigger in touched_triggers:
                self._refresh_binding_cache(trigger, reason="宏删除后刷新")

            self._persist_param_config()
            return self._ok(path=safe_rel_path)
        except Exception as exc:
            return self._fail("删除失败", str(exc))
