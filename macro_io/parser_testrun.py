# -*- coding: utf-8 -*-
"""试运行分段临时文件（2026-10-12 从 macro_io/parser.py 拆出，门面见 parser.py）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, List

from macro_io.parser_rows import save_macro_rows_with_notes


# ── 试运行临时文件（多区间）──────────────────────────────────
# 多区间无法用「单文件切片」表达（区间之间需要跳跃），因此：
#   .<stem>.__testrun.json          组合宏：按顺序 import 各分段
#   .<stem>.__testrun.<i>.json      第 i 个分段（i 从 0 起）
# 分段文件与组合宏同目录，所以 import 的相对路径仍能正确解析
# （相对的是"宏源文件所在目录"，与分段文件所在目录一致）。
_TESTRUN_SEG_PREFIX = ".__testrun."


def _testrun_seg_path(original: Path, index: int) -> Path:
    return original.parent / f".{original.stem}{_TESTRUN_SEG_PREFIX}{index}.json"


def _write_segmented_tmp_macro(original: Path, rows: List[List[Any]],
                               segments: List[tuple]) -> Path:
    """按区间写分段文件 + 组合宏（组合宏用 import 顺序拼接）。返回组合宏路径。

    ``segments`` 为 **闭区间** ``(start, end)``（``end=None`` 表示到末尾），
    因此切片用 ``rows[start : end+1]``。
    """
    total = len(rows)
    import_rows: List[List[Any]] = []

    for i, (start, end) in enumerate(segments):
        stop = total if end is None else min(end + 1, total)
        seg_rows = rows[start:stop]
        seg_path = _testrun_seg_path(original, i)
        save_macro_rows_with_notes(seg_path, seg_rows)
        # import 只认相对路径字符串 → 用文件名即可（同目录）
        import_rows.append(["import", seg_path.name])

    tmp_path = original.parent / f".{original.stem}.__testrun.json"
    save_macro_rows_with_notes(tmp_path, import_rows)
    return tmp_path


def _cleanup_tmp_macro(original: Path) -> None:
    """删除试运行产生的全部临时文件（组合宏 + 全部分段）。"""
    try:
        tmp_path = original.parent / f".{original.stem}.__testrun.json"
        if tmp_path.exists():
            tmp_path.unlink()
    except Exception:  # noqa: BLE001
        pass
    try:
        for p in original.parent.glob(f".{original.stem}{_TESTRUN_SEG_PREFIX}*.json"):
            try:
                p.unlink()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
