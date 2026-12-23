# -*- coding: utf-8 -*-
"""文件夹级 API + import 引用扫描/修正（2026-12-11）。

前端「宏文件夹」树的交互依赖：
  · ``scan_import_references``  —— 改名前先告诉用户"哪些宏在引用它"；
  · ``create_folder``           —— 新建文件夹；
  · ``rename_folder``           —— 文件夹改名（可选连带修正全部 import 引用）；
  · ``delete_folder``           —— 删除空文件夹。

文件级的重命名 / 移动带引用修正的版本在 ``parser_api_files.py``（``fix_refs`` 参数）。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

from core import paths
from macro_io import import_refs as _refs
from macro_io.parser_paths import macro_abs_from_rel, safe_rel, bound_executor_items


def _rel_of(abs_path: Path) -> str:
    return abs_path.resolve().relative_to(paths.BASE_DIR.resolve()).as_posix()


class MacroFolderApiMixin:
    # ── 工具 ────────────────────────────────────────────────────
    def _all_macro_abs(self) -> List[str]:
        """全部宏文件绝对路径（与 list_macro_files 的过滤口径保持一致）。"""
        from macro_io import marks as _mk
        from macro_io import testpoints as _tp

        out: List[str] = []
        if not paths.MACRO_ROOT.exists():
            return out
        for p in paths.MACRO_ROOT.rglob("*.json"):
            if p.name.startswith(".") or p.name.startswith("__"):
                continue
            if _tp.is_testpoint_file(p) or _mk.is_mark_file(p):
                continue
            out.append(str(p.resolve()))
        return out

    def _rebind_paths(self, old_key: str, new_key: str, reason: str) -> None:
        """把按键绑定里的旧宏路径换成新路径（与 rename_macro / move_macro 同逻辑）。"""
        touched = set()
        for trigger, value in bound_executor_items(self):
            binding_paths = self._normalize_binding_paths(value)
            replaced = False
            for idx, p in enumerate(binding_paths):
                if safe_rel(p) == old_key:
                    binding_paths[idx] = new_key
                    replaced = True
            if replaced:
                self.executor.MACRO_BINDINGS[trigger] = binding_paths
                touched.add(trigger)
        for trigger in touched:
            self._refresh_binding_cache(trigger, reason=reason)
        if touched:
            self._persist_param_config()

    # ── 引用扫描 ────────────────────────────────────────────────
    def scan_import_references(self, rel_path: str, kind: str = "file"):
        """扫描「谁 import 了这个宏 / 这个文件夹里的宏」。

        kind: "file"（默认）| "folder"
        返回：{ok, references: [{macro, count, hits:[{path, raw}]}], total}
        """
        try:
            abs_path = macro_abs_from_rel(rel_path)
            target = {"kind": "folder" if kind == "folder" else "file", "abs": str(abs_path.resolve())}
            refs = _refs.scan_references([target], self._all_macro_abs())
            return self._ok(references=refs, total=sum(r["count"] for r in refs))
        except Exception as exc:  # noqa: BLE001
            return self._fail("扫描引用失败", str(exc))

    # ── 新建文件夹 ──────────────────────────────────────────────
    def create_folder(self, parent_rel: str = "宏", folder_name: str = ""):
        try:
            name = str(folder_name or "").strip().replace("\\", "/").strip("/")
            if not name:
                return self._fail("文件夹名不能为空")
            if "/" in name:
                return self._fail("文件夹名不能包含 / 或 \\")
            parent = macro_abs_from_rel(parent_rel or "宏")
            target = parent / name
            if target.exists():
                return self._fail("同名文件夹已存在")
            target.mkdir(parents=True, exist_ok=False)
            return self._ok(path=_rel_of(target), name=name)
        except Exception as exc:  # noqa: BLE001
            return self._fail("新建文件夹失败", str(exc))

    # ── 文件夹改名 ──────────────────────────────────────────────
    def rename_folder(self, old_rel: str, new_name: str, fix_refs: bool = False):
        """文件夹改名。fix_refs=True 时连带把全部 import 引用改到新路径。"""
        try:
            old_abs = macro_abs_from_rel(old_rel)
            if not old_abs.exists() or not old_abs.is_dir():
                return self._fail("原文件夹不存在")

            name = str(new_name or "").strip().replace("\\", "/").strip("/")
            if not name:
                return self._fail("文件夹名不能为空")
            if "/" in name:
                return self._fail("文件夹名不能包含 / 或 \\")

            new_abs = old_abs.parent / name
            if new_abs.exists():
                return self._fail("目标文件夹已存在")

            old_key = _rel_of(old_abs)
            new_key = _rel_of(new_abs)

            # 改名前先收集"哪些宏引用了旧路径"，改名后再按映射改写
            refs_before: List[Dict[str, Any]] = []
            macro_files = self._all_macro_abs()
            if fix_refs:
                refs_before = _refs.scan_references(
                    [{"kind": "folder", "abs": str(old_abs.resolve())}], macro_files
                )

            old_abs.rename(new_abs)

            touched: List[Dict[str, Any]] = []
            if fix_refs:
                # 旧文件夹下的每个宏 → 新文件夹下的对应位置
                mapping: Dict[str, str] = {}
                for f in macro_files:
                    fp = Path(f)
                    try:
                        rel_inside = fp.resolve().relative_to(old_abs.resolve())
                    except Exception:  # noqa: BLE001 - 不在旧文件夹里
                        continue
                    mapping[str(fp.resolve())] = str((new_abs / rel_inside).resolve())
                # 改名后宏文件已经在新位置 → 用新路径列表扫描
                new_files = []
                for f in macro_files:
                    fp = Path(f)
                    try:
                        rel_inside = fp.resolve().relative_to(old_abs.resolve())
                    except Exception:  # noqa: BLE001
                        new_files.append(f)
                        continue
                    new_files.append(str((new_abs / rel_inside).resolve()))
                touched = _refs.rewrite_references(mapping, new_files)

            # 绑定表里的宏路径同步
            self._rebind_folder_paths(old_key, new_key)

            return self._ok(
                path=new_key,
                old_path=old_key,
                fixed=touched,
                references=refs_before,
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail("文件夹改名失败", str(exc))

    def _rebind_folder_paths(self, old_folder_key: str, new_folder_key: str) -> None:
        """绑定表里指向旧文件夹的宏路径 → 换成新文件夹前缀。"""
        touched = set()
        prefix = old_folder_key.rstrip("/") + "/"
        for trigger, value in bound_executor_items(self):
            binding_paths = self._normalize_binding_paths(value)
            replaced = False
            for idx, p in enumerate(binding_paths):
                sp = safe_rel(p)
                if sp.startswith(prefix):
                    binding_paths[idx] = new_folder_key.rstrip("/") + "/" + sp[len(prefix):]
                    replaced = True
            if replaced:
                self.executor.MACRO_BINDINGS[trigger] = binding_paths
                touched.add(trigger)
        for trigger in touched:
            self._refresh_binding_cache(trigger, reason="文件夹改名后刷新")
        if touched:
            self._persist_param_config()

    # ── 删除空文件夹 ────────────────────────────────────────────
    def delete_folder(self, rel_path: str, recursive: bool = False):
        try:
            target = macro_abs_from_rel(rel_path)
            if not target.exists() or not target.is_dir():
                return self._fail("文件夹不存在")
            if recursive:
                shutil.rmtree(target)
            else:
                # 只删空目录（忽略伴生隐藏文件）
                leftovers = [p for p in target.iterdir() if not p.name.startswith(".")]
                if leftovers:
                    return self._fail("文件夹非空", f"仍有 {len(leftovers)} 个条目")
                shutil.rmtree(target)
            return self._ok(path=_rel_of(target))
        except Exception as exc:  # noqa: BLE001
            return self._fail("删除文件夹失败", str(exc))
