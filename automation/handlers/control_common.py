# -*- coding: utf-8 -*-
"""控制节点的共享叶子工具：条件源重算、分支停止判定、跳转目标解析、条件端口常量。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
"""

from automation.engine import _execute_node, ExecContext


def _re_execute_condition_sources(node, ctx, port="cond"):
    """重新执行某个条件端口的数据源节点，保证读到的是本轮的检测结果。

    port：条件端口名。M3 起状态机可给每个阶段指定不同的条件端口
    （cond / cond1..cond4），所以这里不再是写死的 "cond"。
    """
    data_sources = node.get_data_inputs(port)
    for src in data_sources:
        src_node_id = src["source_node_id"]
        src_node = ctx.graph.nodes.get(src_node_id)
        if src_node:
            if src_node.type.startswith(("detection/", "utility/condition", "utility/bookmark")):
                branch_ctx = ctx._get_current_branch_ctx()
                executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
                with ctx._data_lock:
                    executed_set.discard(src_node_id)
                _execute_node(src_node_id, ctx)
def _branch_stopped(ctx: ExecContext) -> bool:
    """分支是否已被取消。

    stop_branch / Race cancel_on_first / Join cancel_others 都是通过设置
    分支自己的 stop_event 实现的，但 loop_while、wait_cond、seq_check、
    state_machine 等带轮询的节点只检查全局 ctx.stop_event，
    导致取消信号对这些节点完全无效 —— 分支会一直轮转到超时或最大次数。
    """
    if ctx.stop_event.is_set():
        return True
    bctx = ctx._get_current_branch_ctx()
    return bool(bctx is not None and bctx.stop_event.is_set())
# 状态机可用的条件端口（M3 起每阶段可指定其一；为空则用节点级 cond）
COND_PORTS = ("cond", "cond1", "cond2", "cond3", "cond4")
def _resolve_target_branch(target_branch, ctx: ExecContext):
    if not target_branch or target_branch == "all_others":
        return "all_others"
    if target_branch.startswith("${"):
        var_name = target_branch[2:-1]
        resolved = ctx.safe_get_variable(var_name, target_branch)
        return str(resolved)
    return target_branch
