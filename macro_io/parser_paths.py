# -*- coding: utf-8 -*-
"""宏文件路径助手（2026-10-12 从 macro_io/parser.py 拆出，门面见 parser.py）。

路径基准走 **core.paths 活引用**（`from core import paths`，用时实时读）：
测试打补丁 `core.paths.BASE_DIR` 即可重定向，无需知道本模块的存在。
"""
from __future__ import annotations

import os
from pathlib import Path

from core import paths


def ensure_json_suffix(name: str) -> str:
    text = str(name).strip()
    if not text:
        raise ValueError("文件名不能为空")
    if not text.lower().endswith(".json"):
        text += ".json"
    return text


def safe_rel(path_like: str) -> str:
    text = str(path_like).strip().replace("\\", "/")
    text = text.lstrip("/")
    if not text:
        raise ValueError("路径不能为空")
    norm = os.path.normpath(text)
    if norm.startswith(".."):
        raise ValueError("不允许越界路径")
    return norm.replace("\\", "/")


def macro_abs_from_rel(rel_path: str) -> Path:
    rel = safe_rel(rel_path)
    abs_path = (paths.BASE_DIR / rel).resolve()
    if not str(abs_path).startswith(str(paths.BASE_DIR.resolve())):
        raise ValueError("路径越界")
    return abs_path


def bound_executor_items(owner):
    """安全读取 owner.executor.MACRO_BINDINGS（执行框架未加载时返回空列表）。"""
    ex = getattr(owner, "executor", None)
    if ex is None:
        return []
    try:
        return list(ex.MACRO_BINDINGS.items())
    except Exception:
        return []
