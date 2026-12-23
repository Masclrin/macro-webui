# -*- coding: utf-8 -*-
"""分支跳转与生命周期节点：goto、停止/暂停/恢复分支。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
"""

from automation.engine import _resolve_value, _execute_flow, ExecContext
from automation.compiler import ExecNode
from automation.handlers.control_common import _resolve_target_branch


def _handle_goto(node: ExecNode, ctx: ExecContext):
    target_id = _resolve_value(node.params.get("target_node_id", ""), ctx)
    if target_id:
        ctx._goto_target = target_id
        branch_ctx = ctx._get_current_branch_ctx()
        if branch_ctx:
            branch_ctx._goto_target = target_id
    else:
        print("[新引擎] 跳转节点未指定目标ID")
def _handle_stop_branch(node: ExecNode, ctx: ExecContext):
    target_branch = _resolve_target_branch(node.params.get("target_branch", "all_others"), ctx)
    current_branch_id = ctx._get_branch_id() or ""

    if target_branch == "all_others":
        for bid, bctx in ctx._branches.items():
            if bid != current_branch_id and bctx.status == "running":
                bctx.cancel()
    else:
        bctx = ctx._branches.get(target_branch)
        if bctx and bctx.status == "running":
            bctx.cancel()

    _execute_flow(node.id, "next", ctx)
def _handle_pause_branch(node: ExecNode, ctx: ExecContext):
    target_branch = _resolve_target_branch(node.params.get("target_branch", "all_others"), ctx)
    current_branch_id = ctx._get_branch_id() or ""

    if target_branch == "all_others":
        for bid, bctx in ctx._branches.items():
            if bid != current_branch_id and bctx.status == "running":
                bctx.pause_event.set()
    else:
        bctx = ctx._branches.get(target_branch)
        if bctx and bctx.status == "running":
            bctx.pause_event.set()

    _execute_flow(node.id, "next", ctx)
def _handle_resume_branch(node: ExecNode, ctx: ExecContext):
    target_branch = _resolve_target_branch(node.params.get("target_branch", "all_others"), ctx)
    current_branch_id = ctx._get_branch_id() or ""

    if target_branch == "all_others":
        for bid, bctx in ctx._branches.items():
            if bid != current_branch_id and bctx.status == "running":
                bctx.pause_event.clear()
    else:
        bctx = ctx._branches.get(target_branch)
        if bctx and bctx.status == "running":
            bctx.pause_event.clear()

    _execute_flow(node.id, "next", ctx)
