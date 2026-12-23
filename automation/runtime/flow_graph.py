# -*- coding: utf-8 -*-
"""流程图遍历与 goto 区域：后代收集 / _GotoSignal / _reset_goto_region。

2026-10-13 从 `automation/engine.py` 原样搬出。
注意：M6 起 _GotoSignal 只作导入兼容保留，内部不再抛（见 scheduler）。
"""
# 注解里的 ExecContext 定义在 context.py；延迟求值避免为注解反向 import 成环，
# 同时兼容 py<3.14（否则函数定义时即 NameError）。
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from automation.runtime.context import ExecContext


def _collect_flow_descendants(graph, node_id, port_name):
    visited = set()
    result = set()
    visited.add(node_id)
    node = graph.nodes.get(node_id)
    if node is None:
        return result
    children = node.get_flow_children(port_name)
    stack = list(children)
    while stack:
        child_id = stack.pop()
        if child_id in visited:
            continue
        visited.add(child_id)
        result.add(child_id)
        child_node = graph.nodes.get(child_id)
        if child_node is None:
            continue
        for pn in child_node.flow_children:
            for grandchild_id in child_node.get_flow_children(pn):
                if grandchild_id not in visited:
                    stack.append(grandchild_id)
    return result


class _GotoSignal(BaseException):
    """内部跳转信号。

    goto 原先通过 ctx._goto_target 在**触发点所在帧**原地 continue 实现，
    而 goto 节点通常是循环体的最后一个节点（位于更深的栈帧），于是：
      1. 只有 goto 目标节点被移出 executed_set，目标→goto 之间的中间节点仍被标记，
         第二圈走到第一个中间节点就 return，循环实际只能执行一圈；
      2. 每次跳转都在更深的栈帧继续，递归深度随循环次数线性增长，
         约 500 圈后直接 RecursionError（战斗循环几分钟必然触发）。

    改为抛出信号解栈：由**目标节点所在帧**（或顶层 trampoline）消费并重新驱动，
    栈深度保持恒定。继承 BaseException 以避开各处的 `except Exception` 重试逻辑。

    ⚠️ M6（T3-6，2026-10-13）起派发改为**显式栈 + 驱动循环**，goto 在
    _restart_from_goto 内直接解栈重压帧，**不再抛出本信号**。本类仅为
    导入兼容保留（automation/tests/test_engine_realtime.py 等引用），
    新代码不得依赖它。
    """

    def __init__(self, target_id: str):
        super().__init__(target_id)
        self.target_id = target_id


def _collect_all_flow_descendants(graph, node_id):
    """收集 node_id 沿所有 flow 端口可达的后代节点（不含自身）。"""
    result = set()
    node = graph.nodes.get(node_id)
    if node is None:
        return result
    visited = {node_id}
    stack = []
    for pn in node.flow_children:
        stack.extend(node.get_flow_children(pn))
    while stack:
        child_id = stack.pop()
        if child_id in visited:
            continue
        visited.add(child_id)
        result.add(child_id)
        child_node = graph.nodes.get(child_id)
        if child_node is None:
            continue
        for pn in child_node.flow_children:
            stack.extend(child_node.get_flow_children(pn))
    return result


def _reset_goto_region(target_id: str, ctx: ExecContext):
    """跳转前把「目标节点 + 其全部后代」重新标记为未执行，并清理其陈旧检测结果。

    仅 discard 目标节点是不够的 —— 目标之后的中间节点仍带着 executed 标记，
    会导致循环第二圈立刻终止。
    """
    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
    region = ctx._goto_region_cache.get(target_id)
    if region is None:
        region = _collect_all_flow_descendants(ctx.graph, target_id)
        region.add(target_id)
        ctx._goto_region_cache[target_id] = region
    with ctx._data_lock:
        executed_set -= region
        for k in [k for k in ctx.check_results if k.split(".", 1)[0] in region]:
            del ctx.check_results[k]
