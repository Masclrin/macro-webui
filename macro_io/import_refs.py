# -*- coding: utf-8 -*-
"""import 引用扫描与批量修正（重命名 / 移动宏文件、文件夹时用）。

为什么需要
----------
宏与宏之间靠 ``["import", "子宏路径"]`` 关联。路径是**字符串**，改文件名或
文件夹名不会自动跟着变 → 改名后子宏直接失效，而且引擎只在真正执行时才报
"宏文件不存在"，用户很难第一时间发现。

本模块提供两件事：
  1. **扫描**：找出"哪些宏 import 了我要改名的目标"（含 loop / pack 内部、
     含 import 套 import 的间接引用者），供前端弹窗明确提示；
  2. **修正**：把受影响宏里的 import 字符串改写成新路径，**保持原有书写风格**
     （原本写的是「相对项目根」就还写相对项目根，原本写「相对自己所在目录」
     就还写相对自己所在目录），不改变用户的写法习惯。

解析规则与 ``macro_engine.macro_loader.resolve_macro_file_path`` 保持一致：
绝对路径 → 依次尝试「导入方所在目录 / 工作目录 / 工作目录下的宏 / 项目根 /
项目根下的宏」，取第一个存在的。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from core import paths

# 与 macro_loader.resolve_macro_file_path 的搜索顺序保持一致
_CONTAINER_CMDS = ("loop", "pack")


def iter_import_rows(rows: Sequence[Any], parent_path: Tuple[int, ...] = ()) -> Iterable[Tuple[List[int], str]]:
    """深度优先遍历，产出 ``(path, import 原始字符串)``。

    会下钻容器动作（loop / pack）的块；不处理 ``{"__raw": ...}`` 原文行
    （那类行本来就无法解析，不参与引用关系）。
    """
    for idx, row in enumerate(rows or []):
        path = list(parent_path) + [idx]
        if not isinstance(row, list) or not row:
            continue
        cmd = str(row[0]).strip().lower()
        if cmd == "import" and len(row) >= 2:
            yield path, str(row[1])
        elif cmd in _CONTAINER_CMDS and len(row) >= 3 and isinstance(row[2], list):
            yield from iter_import_rows(row[2], tuple(path))


def _search_roots(importing_dir: str, base_dir: str) -> List[str]:
    cwd = os.getcwd()
    return [
        importing_dir,
        cwd,
        os.path.join(cwd, "宏"),
        base_dir,
        os.path.join(base_dir, "宏"),
    ]


def resolve_import(raw: str, importing_dir: str, base_dir: Optional[str] = None,
                   virtual: Optional[set] = None) -> Tuple[Optional[str], int]:
    """把 import 字符串解析成绝对路径。

    返回 ``(abs_path 或 None, 命中的搜索根序号)``；命中序号用于"修正时保持原写法"。
    找不到时返回 ``(按导入方目录拼出的猜测路径, -1)``。

    ``virtual``：一组「视为存在」的规范化绝对路径。改名 / 移动**之后**旧文件已经
    不在了，但此时还要按旧路径把引用改过来 —— 把旧路径与新路径都塞进 virtual，
    解析就能照常命中，并且保留原来的书写风格（相对目录 / 相对项目根）。
    """
    base_dir = base_dir or str(paths.BASE_DIR)
    text = str(raw or "").strip().replace("\\", "/")
    if not text:
        return None, -1
    if os.path.isabs(text):
        return os.path.abspath(text), -1

    for i, root in enumerate(_search_roots(importing_dir, base_dir)):
        candidate = os.path.abspath(os.path.join(root, text))
        if os.path.exists(candidate) or (virtual and _norm(candidate) in virtual):
            return candidate, i
    return os.path.abspath(os.path.join(importing_dir, text)), -1


def _norm(p: str) -> str:
    """统一成「真实长路径 + 小写」，避免 Windows 8.3 短路径与长路径比不相等。"""
    try:
        return os.path.normcase(str(Path(p).resolve()))
    except Exception:  # noqa: BLE001
        return os.path.normcase(os.path.abspath(p))


def _matches(abs_path: str, targets: Sequence[Dict[str, Any]]) -> bool:
    n = _norm(abs_path)
    for t in targets:
        t_abs = _norm(str(t["abs"]))
        if t.get("kind") == "folder":
            if n == t_abs or n.startswith(t_abs + os.sep):
                return True
        else:
            if n == t_abs:
                return True
    return False


def scan_references(targets: Sequence[Dict[str, Any]], macro_files: Sequence[str],
                    base_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """扫描所有宏文件，找出引用了 ``targets`` 的那些。

    ``targets``：``[{"kind": "file"|"folder", "abs": 绝对路径}, ...]``
    ``macro_files``：宏文件的绝对路径列表
    返回：``[{"macro": 相对项目根路径, "count": n, "hits": [{"path": [...], "raw": "..."}]}]``
    """
    from macro_io.parser_rows import load_macro_rows_with_notes

    base_dir = base_dir or str(paths.BASE_DIR)
    out: List[Dict[str, Any]] = []
    for f in macro_files:
        try:
            rows = load_macro_rows_with_notes(Path(f))
        except Exception:  # noqa: BLE001 - 读不到就当它没有引用
            continue
        importing_dir = os.path.dirname(f)
        hits = []
        for path, raw in iter_import_rows(rows):
            abs_path, _root = resolve_import(raw, importing_dir, base_dir)
            if abs_path and _matches(abs_path, targets):
                hits.append({"path": path, "raw": raw})
        if hits:
            try:
                rel = Path(f).resolve().relative_to(Path(base_dir).resolve()).as_posix()
            except Exception:  # noqa: BLE001
                rel = str(f)
            out.append({"macro": rel, "count": len(hits), "hits": hits})
    return out


def _rewrite_row_rows(rows: List[Any], importing_dir: str, base_dir: str,
                      mapping: Dict[str, str], virtual: Optional[set] = None) -> int:
    """原地改写 rows 里的 import 字符串，返回改动条数。"""
    changed = 0
    for idx, row in enumerate(rows or []):
        if not isinstance(row, list) or not row:
            continue
        cmd = str(row[0]).strip().lower()
        if cmd == "import" and len(row) >= 2:
            raw = str(row[1])
            abs_path, root_idx = resolve_import(raw, importing_dir, base_dir, virtual)
            if abs_path:
                key = _norm(abs_path)
                if key in mapping:
                    new_abs = mapping[key]
                    if root_idx >= 0:
                        root = _search_roots(importing_dir, base_dir)[root_idx]
                        new_raw = os.path.relpath(new_abs, root).replace("\\", "/")
                    else:
                        # 原本就是绝对路径（或没解析到任何根）→ 直接写绝对路径
                        new_raw = new_abs.replace("\\", "/")
                    if new_raw != raw:
                        row[1] = new_raw
                        changed += 1
        elif cmd in _CONTAINER_CMDS and len(row) >= 3 and isinstance(row[2], list):
            changed += _rewrite_row_rows(row[2], importing_dir, base_dir, mapping, virtual)
    return changed


def rewrite_references(mapping: Dict[str, str], macro_files: Sequence[str],
                       base_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """按 ``{旧绝对路径: 新绝对路径}`` 批量改写宏文件里的 import。

    返回被改动的文件列表：``[{"macro": 相对路径, "changed": n}]``。
    只在真的改动时才写盘，避免无谓地刷新文件 mtime（引擎按 mtime 判缓存过期）。

    旧路径此时通常**已经不存在**（先改名再修正），所以把「旧路径 + 新路径」
    一并放进 virtual 集合，让解析照常命中并保留原书写风格。
    """
    from macro_io.parser_rows import load_macro_rows_with_notes, save_macro_rows_with_notes

    base_dir = base_dir or str(paths.BASE_DIR)
    norm_mapping = {_norm(k): v for k, v in mapping.items()}
    virtual = set(norm_mapping.keys()) | {_norm(v) for v in norm_mapping.values()}
    touched: List[Dict[str, Any]] = []

    for f in macro_files:
        try:
            rows = load_macro_rows_with_notes(Path(f))
        except Exception:  # noqa: BLE001
            continue
        importing_dir = os.path.dirname(f)
        n = _rewrite_row_rows(rows, importing_dir, base_dir, norm_mapping, virtual)
        if n:
            try:
                save_macro_rows_with_notes(Path(f), rows)
            except Exception:  # noqa: BLE001 - 单个文件写失败不影响其余
                continue
            try:
                rel = Path(f).resolve().relative_to(Path(base_dir).resolve()).as_posix()
            except Exception:  # noqa: BLE001
                rel = str(f)
            touched.append({"macro": rel, "changed": n})
    return touched
