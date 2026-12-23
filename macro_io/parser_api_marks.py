# -*- coding: utf-8 -*-
"""宏文件 API：动作行颜色标记（highlight marks）读写。

与测试点 API 同构：不改动宏文件，标记落在宏同目录的隐藏伴生文件
``.<stem>.macrostyl.json``（见 ``macro_io.marks``）。

前端约定
--------
read_marks(rel_path) → ``{"marks": [{"path": [..], "color": "red", "label": ".."}]}``
    path 已按**当前磁盘行**解析过（fp 锚点优先，行号兜底）。

save_marks(rel_path, entries) → 整体覆盖写
    entries = ``[{"path": [..], "color": "red", "row": 该行动作内容}]``
    ``row`` 由编辑器给出（可能含未保存改动），用于计算 fp 锚点。
"""
from __future__ import annotations

from typing import Any, Dict, List

from macro_io import marks as _mk
from macro_io.parser_paths import macro_abs_from_rel, safe_rel
from macro_io.parser_rows import load_macro_rows_with_notes


class MacroMarkApiMixin:
    def read_marks(self, rel_path: str, rows: List[Any] = None):
        """读取某宏的动作行标记。

        ``rows`` 由编辑器传入当前（可能含未保存改动、已归一化的）行，用它做锚点匹配，
        避免拿磁盘原始行算指纹导致误匹配；不传才退回读磁盘。
        """
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            if rows is None:
                rows = load_macro_rows_with_notes(path)
            found = _mk.load_marks(path, rows)
            mk_path = _mk.mark_path_for(path)
            return self._ok(
                path=safe_rel(rel_path),
                marks=found,
                colors=list(_mk.MARK_COLORS),
                exists=mk_path.exists(),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail("读取行标记失败", str(exc))

    def save_marks(self, rel_path: str, entries: List[Dict[str, Any]] = None, rows: List[Any] = None):
        """整体覆盖保存某宏的动作行标记；entries 为空 → 删除伴生文件。

        ``rows`` = 编辑器当前完整行，用来算 sfp/ord/ctx 锚点；缺省退回磁盘行。
        """
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            if entries is not None and not isinstance(entries, (list, tuple)):
                return self._fail("entries 必须是数组")
            if rows is not None and not isinstance(rows, (list, tuple)):
                return self._fail("rows 必须是数组")
            _mk.save_marks(path, list(entries or []), rows=list(rows) if rows is not None else None)
            mk_path = _mk.mark_path_for(path)
            return self._ok(
                path=safe_rel(rel_path),
                count=0 if not entries else len(entries),
                exists=mk_path.exists(),
            )
        except Exception as exc:  # noqa: BLE001
            return self._fail("保存行标记失败", str(exc))

    def clear_marks(self, rel_path: str):
        """清除某宏的全部动作行标记。"""
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            removed = _mk.clear(path)
            return self._ok(path=safe_rel(rel_path), removed=removed)
        except Exception as exc:  # noqa: BLE001
            return self._fail("清除行标记失败", str(exc))
