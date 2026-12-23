# -*- coding: utf-8 -*-
"""节点辅助：hwnd 解析、const 节点预注册、flow 端口查询。

2026-10-13 从 `automation/engine.py` 原样搬出。
"""
# 注解里的 ExecContext 定义在 context.py；延迟求值避免为注解反向 import 成环，
# 同时兼容 py<3.14（否则函数定义时即 NameError）。
from __future__ import annotations

from typing import TYPE_CHECKING

from automation.compiler import ExecGraph
from automation.registry import PluginRegistry

if TYPE_CHECKING:
    from automation.runtime.context import ExecContext


def _get_hwnd(hwnd_var, ctx: ExecContext):
    if not hwnd_var:
        return None
    cached = ctx.safe_get_cache(hwnd_var)
    if cached is not None and hwnd_var in ctx.hwnd_cache:
        return ctx.hwnd_cache[hwnd_var]
    try:
        hwnd = int(hwnd_var)
        ctx.hwnd_cache[hwnd_var] = hwnd
        return hwnd
    except (ValueError, TypeError):
        pass
    var_val = ctx.safe_get_variable(hwnd_var)
    if var_val is not None:
        try:
            hwnd = int(var_val)
            ctx.hwnd_cache[hwnd_var] = hwnd
            return hwnd
        except (ValueError, TypeError):
            pass
    return None


def _predefine_const_nodes(graph: ExecGraph, ctx: ExecContext):
    for nid, node in graph.nodes.items():
        if node.type in ("utility/const_number", "utility/const_string", "utility/const_bool"):
            if node.type == "utility/const_number":
                value = node.params.get("value", 0)
                try:
                    value = float(value)
                    if value == int(value):
                        value = int(value)
                except (ValueError, TypeError):
                    value = 0
                ctx.check_results[f"{node.id}.value"] = value
                ctx.safe_set_variable(_get_const_out_var_name(node), value)
            elif node.type == "utility/const_string":
                value = str(node.params.get("value", ""))
                ctx.check_results[f"{node.id}.value"] = value
                ctx.safe_set_variable(_get_const_out_var_name(node), value)
            elif node.type == "utility/const_bool":
                value = bool(node.params.get("value", True))
                ctx.check_results[f"{node.id}.value"] = value
                ctx.safe_set_variable(_get_const_out_var_name(node), value)


def _get_const_out_var_name(node):
    node_def = PluginRegistry.get_node(node.type)
    if node_def and isinstance(node_def, dict):
        display_name = node_def.get("display_name", "")
        if display_name:
            short_id = node.id[-6:] if len(node.id) > 6 else node.id
            return f"{display_name}_{short_id}_out"
    return node.id + "_out"


def _has_output_port(node, port_name):
    node_def = PluginRegistry.get_node(node.type)
    if node_def and isinstance(node_def, dict):
        for out_port in node_def.get("outputs", []):
            if out_port.get("name") == port_name:
                return True
    return False
