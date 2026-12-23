# -*- coding: utf-8 -*-
"""自动化编辑器桥接 API —— 共享基础设施。

集中原 `bridge/automation_api.py` 的模块级状态与工具函数，
供 `bridge/api/` 下各职责 Mixin 复用。
"""
import json
import os
import threading
import time

import numpy as np

from core.paths import BASE_DIR, MACRO_ROOT

_automation_available = True
try:
    from automation.compiler import parse_graph, serialize_graph
    from automation.engine import execute_graph
    from automation.registry import PluginRegistry, register_builtin_nodes
except ImportError:
    # 兜底为 None：让 `from .common import <name>` 永远可用，
    # 尚未就绪时各 API 方法会依据 _automation_available 提前返回错误。
    parse_graph = None
    serialize_graph = None
    execute_graph = None
    PluginRegistry = None
    register_builtin_nodes = None
    _automation_available = False

_pynput_available = True
try:
    from pynput import keyboard as _pynput_keyboard
except ImportError:
    _pynput_keyboard = None
    _pynput_available = False


def _ok(data=None):
    return {"ok": True, "data": data, "error": None}


def _err(msg):
    return {"ok": False, "data": None, "error": str(msg)}


_PYNPUT_KEY_MAP = {
    "f1": _pynput_keyboard.Key.f1 if _pynput_available else None,
    "f2": _pynput_keyboard.Key.f2 if _pynput_available else None,
    "f3": _pynput_keyboard.Key.f3 if _pynput_available else None,
    "f4": _pynput_keyboard.Key.f4 if _pynput_available else None,
    "f5": _pynput_keyboard.Key.f5 if _pynput_available else None,
    "f6": _pynput_keyboard.Key.f6 if _pynput_available else None,
    "f7": _pynput_keyboard.Key.f7 if _pynput_available else None,
    "f8": _pynput_keyboard.Key.f8 if _pynput_available else None,
    "f9": _pynput_keyboard.Key.f9 if _pynput_available else None,
    "f10": _pynput_keyboard.Key.f10 if _pynput_available else None,
    "f11": _pynput_keyboard.Key.f11 if _pynput_available else None,
    "f12": _pynput_keyboard.Key.f12 if _pynput_available else None,
    "esc": _pynput_keyboard.Key.esc if _pynput_available else None,
    "space": _pynput_keyboard.Key.space if _pynput_available else None,
    "tab": _pynput_keyboard.Key.tab if _pynput_available else None,
    "enter": _pynput_keyboard.Key.enter if _pynput_available else None,
    "caps_lock": _pynput_keyboard.Key.caps_lock if _pynput_available else None,
    "home": _pynput_keyboard.Key.home if _pynput_available else None,
    "end": _pynput_keyboard.Key.end if _pynput_available else None,
    "page_up": _pynput_keyboard.Key.page_up if _pynput_available else None,
    "page_down": _pynput_keyboard.Key.page_down if _pynput_available else None,
    "insert": _pynput_keyboard.Key.insert if _pynput_available else None,
    "delete": _pynput_keyboard.Key.delete if _pynput_available else None,
    "up": _pynput_keyboard.Key.up if _pynput_available else None,
    "down": _pynput_keyboard.Key.down if _pynput_available else None,
    "left": _pynput_keyboard.Key.left if _pynput_available else None,
    "right": _pynput_keyboard.Key.right if _pynput_available else None,
}


def _normalize_hotkey_name(key_obj):
    if not _pynput_available:
        return None
    if isinstance(key_obj, _pynput_keyboard.Key):
        return key_obj.name
    if isinstance(key_obj, _pynput_keyboard.KeyCode):
        if key_obj.char:
            return key_obj.char.lower()
        if key_obj.vk:
            for name, vk_val in vars(_pynput_keyboard.Key).items():
                if not name.startswith('_') and vk_val is key_obj:
                    return name
        return None
    return None


def _hotkey_str_to_pynput(hotkey_str):
    if not hotkey_str or not _pynput_available:
        return None
    name = str(hotkey_str).strip().lower()
    if not name:
        return None
    if name in _PYNPUT_KEY_MAP:
        return _PYNPUT_KEY_MAP[name]
    if len(name) == 1:
        return _pynput_keyboard.KeyCode.from_char(name)
    return None
