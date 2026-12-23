# -*- coding: utf-8 -*-
"""宏文件 API 门面（实现已按职责拆到 macro_io/parser_*.py，此处仅组合与重导出）。

> 2026-10-12 拆分（1141 行 → 本文件），方案见 `docs/规划/上帝文件拆分方案.md` §2.9。
> 采用「门面 + 同级模块」模式（沿用 §2.7 handlers 拆法）：**不建包**，
> 模块路径与 `__file__` 深度不变，所有调用方零改动。

拆分结构::

    parser_paths.py          路径助手（ensure_json_suffix / safe_rel / macro_abs_from_rel）
    parser_rows.py           宏文件行解析 / 序列化（含宽松 JSON 引导）
    parser_testrun.py        试运行分段临时文件
    parser_api_files.py      MacroFileApiCoreMixin   列表/读取/保存/增删改复制
    parser_api_testpoints.py MacroTestpointApiMixin  测试点读写 + 试运行切片
    parser_api_convert.py    MacroConvertApiMixin    多格式导入/导出

路径基准（BASE_DIR / MACRO_ROOT）由各实现模块经 ``core.paths`` **活引用**读取，
测试打补丁 ``core.paths.BASE_DIR`` 即可整体重定向。
"""
from __future__ import annotations

# ── 模块级函数重导出（调用方零改动） ──────────────────────────
from macro_io.parser_paths import (  # noqa: F401
    ensure_json_suffix,
    safe_rel,
    macro_abs_from_rel,
)
from macro_io.parser_rows import (  # noqa: F401
    _ROOT_DIR,
    _loads_lenient,
    _is_note_row,
    _is_raw_row,
    _clean_comment_text,
    _tokenize_macro_top_level,
    load_macro_rows_with_notes,
    _normalize_rows_for_save,
    _serialize_rows_with_notes,
    save_macro_rows_with_notes,
)
from macro_io.parser_testrun import (  # noqa: F401
    _TESTRUN_SEG_PREFIX,
    _testrun_seg_path,
    _write_segmented_tmp_macro,
    _cleanup_tmp_macro,
)
from macro_io.tree import build_macro_tree  # noqa: F401  （与 macro_io.tree 同一对象，去重）
from core.paths import BASE_DIR, MACRO_ROOT  # noqa: F401  （webui_app.py 等按原路径导入）

# ── Mixin 组合（外部仍认 MacroFileApiMixin 这一个名字） ───────
from macro_io.parser_api_convert import MacroConvertApiMixin
from macro_io.parser_api_files import MacroFileApiCoreMixin
from macro_io.parser_api_folders import MacroFolderApiMixin
from macro_io.parser_api_marks import MacroMarkApiMixin
from macro_io.parser_api_testpoints import MacroTestpointApiMixin


class MacroFileApiMixin(
    MacroFileApiCoreMixin,
    MacroFolderApiMixin,
    MacroTestpointApiMixin,
    MacroMarkApiMixin,
    MacroConvertApiMixin,
):
    """宏文件 API：各职责 Mixin 的纯组合（自身不含业务方法）。

    方法各自只在唯一一个子 Mixin 中定义（无 MRO 遮蔽），
    由 ``automation/tests/test_parser_facade.py`` 断言锁住。
    """
