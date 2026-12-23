# -*- coding: utf-8 -*-
"""变量 / 坐标书签 / 内置变量解析（_resolve_value 与 _BUILTIN_VARIABLES）。

2026-10-13 从 `automation/engine.py` 原样搬出。被绝大多数 handler 经门面导入；
只依赖 PluginRegistry（const 节点兜底）与 ctx 的变量/检查结果读写。
"""
# 注解里的 ExecContext 定义在 context.py；延迟求值避免为注解反向 import 成环，
# 同时兼容 py<3.14（否则函数定义时即 NameError）。
from __future__ import annotations

import os
import random
import re
import time
from typing import TYPE_CHECKING

from automation.registry import PluginRegistry

if TYPE_CHECKING:
    from automation.runtime.context import ExecContext


_BUILTIN_VARIABLES = {
    "timestamp": lambda: str(int(time.time() * 1000)),
    "timestamp_s": lambda: str(int(time.time())),
    "date": lambda: time.strftime("%Y-%m-%d"),
    "time": lambda: time.strftime("%H:%M:%S"),
    "datetime": lambda: time.strftime("%Y-%m-%d %H:%M:%S"),
    "datetime_compact": lambda: time.strftime("%Y%m%d_%H%M%S"),
    "random": lambda: str(int(time.time() * 1000) % 100000),
    "random_int": lambda: str(random.randint(0, 999999)),
    "year": lambda: time.strftime("%Y"),
    "month": lambda: time.strftime("%m"),
    "day": lambda: time.strftime("%d"),
    "hour": lambda: time.strftime("%H"),
    "minute": lambda: time.strftime("%M"),
    "second": lambda: time.strftime("%S"),
    "weekday": lambda: str(time.localtime().tm_wday),
    "pid": lambda: str(os.getpid()),
}


def _resolve_value(value, ctx: ExecContext):
    if isinstance(value, list):
        return [_resolve_value(item, ctx) for item in value]
    if not isinstance(value, str):
        return value
    bookmark_pattern = re.compile(r'@([\w\u4e00-\u9fff]+)\.(x|y|w|h|mode|hwnd_var|remark|name)')
    bookmark_matches = bookmark_pattern.findall(value)
    if bookmark_matches:
        result = value
        for bm_name, bm_param in bookmark_matches:
            found = False
            for nid, node in ctx.graph.nodes.items():
                if node.type == "utility/bookmark" and node.params.get("name") == bm_name:
                    bm_val = node.params.get(bm_param, 0)
                    result = result.replace(f"@{bm_name}.{bm_param}", str(bm_val))
                    found = True
                    break
            if not found:
                print(f"[新引擎] 错误：坐标书签 '@{bm_name}' 未找到")
                result = result.replace(f"@{bm_name}.{bm_param}", "0")
        try:
            if '.' in result or result.replace('-', '').replace('.', '').isdigit():
                num_val = float(result)
                if num_val == int(num_val):
                    return int(num_val)
                return num_val
        except (ValueError, TypeError):
            pass
        return result
    pattern = re.compile(r'\$\{([^}]+)\}')
    matches = pattern.findall(value)
    if not matches:
        return value
    if len(matches) == 1 and value == f"${{{matches[0]}}}":
        var_name = matches[0]
        if var_name in _BUILTIN_VARIABLES:
            return _BUILTIN_VARIABLES[var_name]()
        var_val = ctx.safe_get_variable(var_name)
        if var_val is not None:
            if isinstance(var_val, float) and var_val == int(var_val):
                return int(var_val)
            return var_val
        if '.' in var_name:
            parts = var_name.split('.', 1)
            if len(parts) == 2:
                bm_first, bm_second = parts
                for nid, node in ctx.graph.nodes.items():
                    if node.type == "utility/bookmark" and node.params.get("name") == bm_first:
                        return node.params.get(bm_second, 0)
                const_node = ctx.graph.nodes.get(bm_first)
                if const_node and const_node.type.startswith("utility/"):
                    try:
                        from automation.handlers import NODE_HANDLERS
                        handler_name = PluginRegistry.get_node(const_node.type)
                        if handler_name and isinstance(handler_name, dict):
                            h = NODE_HANDLERS.get(handler_name.get("handler"))
                            if h:
                                h(const_node, ctx)
                    except Exception:
                        pass
                cr_key = f"{bm_first}.{bm_second}"
                cr_val = ctx.check_results.get(cr_key)
                if cr_val is not None:
                    return cr_val
        if var_name in ctx.check_results:
            return ctx.check_results[var_name]
        print(f"[新引擎] 警告：变量 '{var_name}' 未定义")
        return ""
    result = value
    for var_name in matches:
        if var_name in _BUILTIN_VARIABLES:
            builtin_val = _BUILTIN_VARIABLES[var_name]()
            result = result.replace(f"${{{var_name}}}", builtin_val)
            continue
        var_val = ctx.safe_get_variable(var_name)
        if var_val is not None:
            display_val = int(var_val) if isinstance(var_val, float) and var_val == int(var_val) else var_val
            result = result.replace(f"${{{var_name}}}", str(display_val))
        elif '.' in var_name:
            parts = var_name.split('.', 1)
            if len(parts) == 2:
                bm_first, bm_second = parts
                bm_found = False
                for nid, node in ctx.graph.nodes.items():
                    if node.type == "utility/bookmark" and node.params.get("name") == bm_first:
                        bm_val = node.params.get(bm_second, 0)
                        result = result.replace(f"${{{var_name}}}", str(bm_val))
                        bm_found = True
                        break
                if not bm_found:
                    const_node2 = ctx.graph.nodes.get(bm_first)
                    if const_node2 and const_node2.type.startswith("utility/"):
                        try:
                            from automation.handlers import NODE_HANDLERS
                            hname = PluginRegistry.get_node(const_node2.type)
                            if hname and isinstance(hname, dict):
                                h2 = NODE_HANDLERS.get(hname.get("handler"))
                                if h2:
                                    h2(const_node2, ctx)
                        except Exception:
                            pass
                    cr_key = f"{bm_first}.{bm_second}"
                    cr_val = ctx.check_results.get(cr_key)
                    if cr_val is not None:
                        result = result.replace(f"${{{var_name}}}", str(cr_val))
                    else:
                        print(f"[新引擎] 警告：引用 '{var_name}' 未定义")
                        result = result.replace(f"${{{var_name}}}", "")
        elif var_name in ctx.check_results:
            result = result.replace(f"${{{var_name}}}", str(ctx.check_results[var_name]))
        else:
            print(f"[新引擎] 警告：变量 '{var_name}' 未定义")
            result = result.replace(f"${{{var_name}}}", "")
    try:
        if '.' in result or result.replace('-', '').replace('.', '').isdigit():
            num_val = float(result)
            if num_val == int(num_val):
                return int(num_val)
            return num_val
    except (ValueError, TypeError):
        pass
    return result
