# -*- coding: utf-8 -*-
"""循环类控制节点：计数循环、条件循环。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
M6（2026-10-13）起 `_execute_flow` 改为入栈式，循环逐轮驱动随之改为
on_complete 延续——旧实现里 `_execute_flow(body)` 同步跑完才进入下一轮，
现在把「下一轮」做成子树完成后的回调，逐轮语义（含 _reset_body_nodes /
counter_var / 条件重算的时机）与旧实现完全一致。
"""

from automation.engine import _resolve_value, _execute_flow, _collect_flow_descendants, _reset_body_nodes, ExecContext
from automation.compiler import ExecNode
from automation.handlers.variable import _extract_var_name
from automation.handlers.control_common import (
    _branch_stopped, _re_execute_condition_sources,
)


def _handle_loop_count(node: ExecNode, ctx: ExecContext):
    count = int(_resolve_value(node.params.get("count", 1), ctx))
    counter_var = node.params.get("counter_var", "")
    body_nodes = _collect_flow_descendants(ctx.graph, node.id, "body")

    def _run_iteration(i):
        if _branch_stopped(ctx):
            return
        if i > 0:
            _reset_body_nodes(body_nodes, ctx)
        if counter_var:
            ctx.safe_set_variable(_extract_var_name(counter_var), i)

        def _after_body():
            if i + 1 < count:
                _run_iteration(i + 1)
            else:
                _execute_flow(node.id, "next", ctx)

        _execute_flow(node.id, "body", ctx, on_complete=_after_body)

    if count > 0:
        _run_iteration(0)
    else:
        _execute_flow(node.id, "next", ctx)


def _handle_loop_while(node: ExecNode, ctx: ExecContext):
    max_iter = int(_resolve_value(node.params.get("max_iterations", 10000), ctx))
    check_at = node.params.get("check_at", "start")
    body_nodes = _collect_flow_descendants(ctx.graph, node.id, "body")

    def _cond_met():
        _re_execute_condition_sources(node, ctx)
        data_sources = node.get_data_inputs("cond")
        conditions = [ctx.check_results.get(f"{src['source_node_id']}.{src['source_port']}", False)
                      for src in data_sources]
        return bool(conditions) and all(conditions)

    def _run_iteration(i):
        if _branch_stopped(ctx):
            return
        if check_at == "start" and not _cond_met():
            _execute_flow(node.id, "next", ctx)
            return
        if i > 0:
            _reset_body_nodes(body_nodes, ctx)

        def _after_body():
            if check_at == "end" and not _cond_met():
                _execute_flow(node.id, "next", ctx)
                return
            if i + 1 < max_iter:
                _run_iteration(i + 1)
            else:
                _execute_flow(node.id, "next", ctx)

        _execute_flow(node.id, "body", ctx, on_complete=_after_body)

    if max_iter > 0:
        _run_iteration(0)
    else:
        _execute_flow(node.id, "next", ctx)
