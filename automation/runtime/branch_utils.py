# -*- coding: utf-8 -*-
"""分支 / 循环体辅助：fork 活跃后代、循环体重置、子分支取消、暂停事件定位。

2026-10-13 从 `automation/engine.py` 原样搬出。
"""
# 注解里的 ExecContext 定义在 context.py；拆出后本模块不为注解反向 import
# context（会与 scheduler 成环），用延迟求值注解保持 py<3.14 也可用。
from __future__ import annotations

from typing import TYPE_CHECKING

from automation.runtime.flow_graph import _collect_flow_descendants

if TYPE_CHECKING:
    from automation.runtime.context import ExecContext


def _get_active_fork_descendant_nodes(ctx: ExecContext):
    active_nodes = set()
    for scope in ctx._scopes.values():
        if scope.status == "cancelled":
            continue
        fork_node_id = scope.fork_node_id
        has_active = False
        for bid in scope.branch_ids:
            bctx = ctx._branches.get(bid)
            if bctx and bctx.status == "running":
                has_active = True
                break
        if has_active:
            fork_node = ctx.graph.nodes.get(fork_node_id)
            if fork_node:
                for port_name in fork_node.flow_children:
                    descendants = _collect_flow_descendants(ctx.graph, fork_node_id, port_name)
                    active_nodes.update(descendants)
    return active_nodes


def _reset_body_nodes(body_nodes, ctx: ExecContext):
    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
    active_fork_nodes = _get_active_fork_descendant_nodes(ctx)
    with ctx._data_lock:
        executed_set -= body_nodes
        # 原实现为 O(M*B) 的嵌套 startswith 扫描（M=check_results 条目数、B=循环体节点数），
        # 实测 M=5000/B=20 时每轮循环约 3.3ms，是循环体内的最大 CPU 尖峰。
        # check_results 的键格式恒为 "{node_id}.{port}"，取首个 "." 之前的部分即可 O(1) 定位，
        # 整体降为 O(M)。
        keys_to_remove = [
            k for k in ctx.check_results
            if k.split(".", 1)[0] in body_nodes
            and k.split(".", 1)[0] not in active_fork_nodes
        ]
        for k in keys_to_remove:
            del ctx.check_results[k]
        for nid in body_nodes:
            if nid in ctx._join_events:
                ctx._join_events[nid].clear()
            if nid in ctx._join_arrivals:
                ctx._join_arrivals[nid].clear()
            if nid in ctx._join_done_flag:
                ctx._join_done_flag[nid] = False
        # 检测缓存跨循环迭代从不失效：_image_match_cache / last_capture_cache
        # 会让战斗循环持续拿到几十毫秒前（frame_diff 策略下甚至数秒前）的匹配结果。
        # 这里随循环体重置一起清理，保证每轮迭代看到的是当前画面。
        for nid in body_nodes:
            ctx.last_capture_cache.pop(nid, None)
            ctx._image_match_cache.pop(nid, None)
        # 开启新的帧世代：让「一次循环迭代 = 一次截图」成立，
        # 避免循环内 N 个检测节点做 N 次独立截图。
        try:
            cm = ctx._capture_manager
            if cm is not None:
                cm.invalidate_frame_cache()
        except Exception:
            pass


def _cancel_child_scopes(parent_branch_id, ctx: ExecContext):
    for scope in ctx._scopes.values():
        if scope.parent_branch_id == parent_branch_id:
            for bid in scope.branch_ids:
                bctx = ctx._branches.get(bid)
                if bctx and bctx.status == "running":
                    bctx.cancel()
                _cancel_child_scopes(bid, ctx)
            scope.status = "cancelled"


def _get_pause_event(ctx: ExecContext):
    branch_ctx = ctx._get_current_branch_ctx()
    return branch_ctx.pause_event if branch_ctx else ctx.pause_event
