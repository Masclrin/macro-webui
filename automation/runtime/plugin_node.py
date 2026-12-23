# -*- coding: utf-8 -*-
"""插件节点路由：_handle_plugin_node（plugin/* 与 _plugin_* handler 的执行与续流）。

2026-10-13 从 `automation/engine.py` 原样搬出。
对 scheduler 的依赖是单向的（_execute_flow）；scheduler 侧惰性导入本模块，
因此这里可以模块级 import scheduler 而不成环。
"""
from automation.compiler import ExecNode
from automation.registry import PluginRegistry
from automation.runtime.context import ExecContext
from automation.runtime.node_support import _has_output_port
from automation.runtime.scheduler import _execute_flow
from automation.runtime.values import _resolve_value


def _handle_plugin_node(node, ctx: ExecContext):
    try:
        from core.plugin_manager import PluginManager
        from core.plugin_context import PluginContext
        from automation.detection.capture import capture_screen

        node_def = PluginRegistry.get_node(node.type)
        plugin_id = None
        action = node.type.split("/", 1)[-1]
        if node_def and isinstance(node_def, dict):
            plugin_id = node_def.get("_plugin_id")
            action = node_def.get("backendAction", action)
        if not plugin_id:
            for pid in PluginManager._plugins:
                manifest = PluginManager.get_manifest(pid)
                if manifest and action in manifest.get("nodes", []):
                    plugin_id = pid
                    break
        if not plugin_id:
            plugin_id = node.type.split("/", 1)[-1]
        params = dict(node.params) if node.params else {}

        if node_def and isinstance(node_def, dict):
            schema = node_def.get("params_schema", {})
            for key, field_def in schema.items():
                if isinstance(field_def, dict) and field_def.get("varRef") and key in params:
                    params[key] = _resolve_value(params[key], ctx)

        # 创建带有执行期能力的 PluginContext
        # 让插件可以使用DXGI截图、读写变量等能力
        def _capture_fn(region):
            return capture_screen(region, ctx)

        plugin_ctx = PluginContext(
            emit_fn=PluginManager._emit_to_window,
            capture_fn=_capture_fn,
            var_get_fn=lambda name, default=None: ctx.safe_get_variable(name, default),
            var_set_fn=lambda name, value: ctx.safe_set_variable(name, value),
            ctx_ref=ctx,
        )

        result = PluginManager.execute(plugin_id, action, params, context=plugin_ctx)
        if result and isinstance(result, dict):
            for k, v in result.get("set_variables", {}).items():
                ctx.safe_set_variable(k, v)
            for k, v in result.get("check_results", {}).items():
                ctx.safe_set_check_result(f"{node.id}.{k}", v)
            if not result.get("ok"):
                ctx.log_error(
                    result.get("error", "插件执行失败"),
                    node_id=str(node.id),
                    error_type="plugin",
                )
    except Exception as e:
        ctx.log_error(f"插件节点异常 {node.type}: {e}", node_id=str(node.id), error_type="plugin")
        _execute_flow(node.id, "fail" if _has_output_port(node, "fail") else "next", ctx)
        return

    ok = result.get("ok", True) if result and isinstance(result, dict) else True
    if result and isinstance(result, dict) and "flow_port" in result:
        fp = result["flow_port"]
        if _has_output_port(node, fp):
            flow_port = fp
        else:
            flow_port = "next"
    elif ok:
        flow_port = "success" if _has_output_port(node, "success") else "next"
    else:
        flow_port = "fail" if _has_output_port(node, "fail") else "next"
    _execute_flow(node.id, flow_port, ctx)
