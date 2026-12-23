# -*- coding: utf-8 -*-
"""并发类控制节点：fork 分支、join 汇合、race 竞速（含核亲和分配）。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
"""

import time
import threading
import json
from automation.engine import _resolve_value, _execute_flow, _execute_flow_guarded, _cancel_child_scopes, ExecContext, BranchContext, Scope
from automation.compiler import ExecNode
from engine.precision import set_thread_affinity, clear_thread_affinity


# T3-5a：事件驱动等待的安全超时帽（秒）。正常路径由分支状态变更的
# notify_all 精确唤醒；帽子只为「通知丢失」等极端竞态兜底，到期后重查
# 谓词——行为与旧轮询等价，但常态下零空转（旧实现 fork 100ms / join、
# race 50ms 轮询，深分支场景每个等待线程每秒 10~20 次无谓醒来）。
_WAIT_SAFETY_CAP = 0.5


def _wait_branch_event(ctx: ExecContext, predicate, deadline=None) -> bool:
    """在 ctx._branch_cond 上等待 predicate() 为真（事件驱动，替代轮询）。

    全程持条件锁：谓词求值与 wait 原子完成，通知不会丢。
    返回 True=谓词满足；False=全局停止、所在分支被取消或 deadline 到达。
    嵌套锁序：本函数持 _branch_cond 期间 predicate 可再取 _data_lock /
    _status_lock（全局锁序 _branch_cond → 其余，见
    context.BranchContext._notify_parent 的纪律注释）。

    分支取消检查（fork 的 done 等待线程无分支上下文，天然跳过）：
    race 主循环跑在分支线程里，所在分支被取消时旧实现只查全局 stop_event，
    会干等到 timeout——timeout_ms=0（默认）时永久挂起。
    """
    branch_ctx = ctx._get_current_branch_ctx()
    with ctx._branch_cond:
        while True:
            if predicate():
                return True
            if ctx.stop_event.is_set():
                return False
            if branch_ctx is not None and branch_ctx.stop_event.is_set():
                return False
            if deadline is not None:
                remaining = deadline - time.time()
                if remaining <= 0:
                    return False
                timeout = min(_WAIT_SAFETY_CAP, remaining)
            else:
                timeout = _WAIT_SAFETY_CAP
            ctx._branch_cond.wait(timeout=timeout)


def _parse_affinity_config(param_val):
    if not param_val:
        return None
    if isinstance(param_val, dict):
        return param_val
    try:
        return json.loads(param_val)
    except (json.JSONDecodeError, TypeError):
        return None
def _pick_branch_core(branch_index: int):
    """为并发分支选择一个实际存在的核心。

    原先硬编码 4 + index：4 核机器上 branch0 算出核心 4（不存在），
    6 核机器上 branch2 算出核心 6 越界；SetThreadAffinityMask 失败后被
    except 静默吞掉，用户以为绑了核其实没有。
    改为按实际 CPU 拓扑从末尾倒序分配（末尾核心通常最少被系统中断占用），
    并与旧引擎 _pick_core_for_macro 的倒序策略保持一致，避免两套逻辑抢同一批核。
    """
    import os
    total = int(os.cpu_count() or 4)
    idx = int(branch_index or 0)
    core = total - 1 - idx
    if core < 0:
        core = idx % max(1, total)
    return core
def _handle_fork(node: ExecNode, ctx: ExecContext):
    branch_count = int(node.params.get("branch_count", 2))
    max_branches = 8
    branch_ports = ["branch" + str(i + 1) for i in range(max_branches)]

    active_branches = []
    for i, port_name in enumerate(branch_ports):
        children = node.get_flow_children(port_name)
        if children:
            affinity_key = f"branch_affinity_{i + 1}"
            affinity_raw = node.params.get(affinity_key, "")
            affinity_config = _parse_affinity_config(affinity_raw)
            branch_id = f"{node.id}_branch{i + 1}"
            active_branches.append({
                "port_name": port_name,
                "branch_id": branch_id,
                "children": children,
                "affinity_config": affinity_config,
                "index": i,
            })

    if not active_branches:
        return

    scope_id = f"{node.id}_scope"
    parent_branch_id = ctx._get_branch_id()

    scope = Scope(
        scope_id=scope_id,
        fork_node_id=node.id,
        parent_branch_id=parent_branch_id,
    )
    ctx._scopes[scope_id] = scope

    if parent_branch_id:
        parent_bctx = ctx._branches.get(parent_branch_id)
        if parent_bctx:
            parent_bctx.child_scope_ids.append(scope_id)

    # 先把全部 BranchContext 与 scope.branch_ids 注册完毕，最后统一起线程。
    # 旧实现边注册边 start：先启动的分支线程可能读到「半边」scope
    # （branch_ids 尚缺后续分支）——join 的 _resolve_join_targets 会因此
    # 少算期望分支而提前放行。T3-5a 事件化后到达/认领更快，该竞态更易
    # 触发，故在此固化注册顺序。
    for branch_info in active_branches:
        branch_id = branch_info["branch_id"]
        affinity_config = branch_info["affinity_config"]
        scope.branch_ids.append(branch_id)

        branch_ctx = BranchContext(
            branch_id=branch_id,
            parent_ctx=ctx,
            fork_node_id=node.id,
            affinity_config=affinity_config,
            parent_branch_id=parent_branch_id,
            scope_id=scope_id,
        )
        ctx._branches[branch_id] = branch_ctx

        core_index = None
        if affinity_config and affinity_config.get("enabled"):
            core_index = affinity_config.get("core", -1)
            if core_index == -1:
                core_index = _pick_branch_core(branch_info["index"])
        branch_info["core_index"] = core_index

    def branch_worker(bid, bctx, port_name, core_idx):
        if core_idx is not None:
            try:
                with ctx._data_lock:
                    for owner, ocore in ctx._affinity_tracker.items():
                        if ocore == core_idx and owner != bid:
                            print(f"[Fork] 警告: 分支 {bid} 绑核到核心 {core_idx}，与 {owner} 冲突! 建议使用不同核心。")
                    ctx._affinity_tracker[bid] = core_idx
                set_thread_affinity(core_idx)
                bctx._current_affinity = core_idx
            except Exception:
                pass
        try:
            ctx._set_branch_id(bid)
            ctx._set_current_affinity(core_idx)
            _execute_flow_guarded(node.id, port_name, ctx)
            # 被取消的分支不能覆写为 completed：
            # Join 会把已取消分支当成"已到达"而提前放行，
            # Race 里被取消的分支甚至能"赢得"竞赛。
            if bctx.status == "running":
                bctx.set_status("completed")
        except Exception as e:
            print(f"[Fork] 分支 {bid} 执行异常: {e}")
            bctx.set_status("error")
            ctx.log_error(f"分支 {bid} 执行异常: {e}", node_id=node.id, error_type="runtime")
        finally:
            try:
                clear_thread_affinity()
            except Exception:
                pass

    for branch_info in active_branches:
        branch_id = branch_info["branch_id"]
        t = threading.Thread(
            target=branch_worker,
            args=(branch_id, ctx._branches[branch_id],
                  branch_info["port_name"], branch_info["core_index"]),
            daemon=True,
        )
        ctx._branches[branch_id].thread = t
        t.start()

    _execute_flow(node.id, "next", ctx)

    done_children = node.get_flow_children("done")
    if done_children and active_branches:
        def wait_all_branches_done():
            def _all_branches_done():
                for bi in active_branches:
                    bctx = ctx._branches.get(bi["branch_id"])
                    if bctx and bctx.status == "running":
                        return False
                return True

            # T3-5a：事件驱动等待——分支终态由 set_status/cancel 通知，
            # 取代旧实现每 100ms 一轮的全量状态扫描。
            while not ctx.stop_event.is_set():
                if ctx.pause_event and ctx.pause_event.is_set():
                    ctx.pause_event.wait(timeout=0.1)
                    continue
                if _wait_branch_event(ctx, _all_branches_done):
                    break
                # 返回 False 只可能是全局停止（无 deadline）
                break
            if not ctx.stop_event.is_set():
                # M6：本函数跑在独立等待线程上，没有驱动循环——
                # 用 guarded 版（压帧 + 本线程驱动到栈空），等价于旧实现的同步执行。
                _execute_flow_guarded(node.id, "done", ctx)

        wait_t = threading.Thread(target=wait_all_branches_done, daemon=True)
        wait_t.start()
def _resolve_join_targets(join_node, graph, ctx):
    targets = set()
    visited = set()
    target_fork_node_id = join_node.params.get("target_fork_node_id", "")
    if target_fork_node_id:
        scope = ctx._scopes.get(f"{target_fork_node_id}_scope")
        if scope:
            targets.update(scope.branch_ids)
            for child_scope_id in scope.child_scope_ids:
                child_scope = ctx._scopes.get(child_scope_id)
                if child_scope:
                    targets.update(child_scope.branch_ids)
        return targets

    max_branches = 8
    branch_ports = ["branch" + str(i + 1) for i in range(max_branches)]
    for port_name in branch_ports:
        sources = join_node.get_flow_inputs(port_name)
        if not sources:
            continue
        for src in sources:
            upstream_node_id = src["source_node_id"]
            _trace_upstream_branches(upstream_node_id, graph, ctx, targets, visited)

    return targets
def _trace_upstream_branches(node_id, graph, ctx, targets, visited):
    if node_id in visited:
        return
    visited.add(node_id)

    node = graph.nodes.get(node_id)
    if not node:
        return

    if node.type in ("control/fork", "control/race"):
        scope = ctx._scopes.get(f"{node.id}_scope")
        if scope:
            targets.update(scope.branch_ids)
            for child_scope_id in scope.child_scope_ids:
                child_scope = ctx._scopes.get(child_scope_id)
                if child_scope:
                    targets.update(child_scope.branch_ids)
        return

    for port_name, sources in node.flow_inputs.items():
        for src in sources:
            _trace_upstream_branches(src["source_node_id"], graph, ctx, targets, visited)
def _cancel_join_targets(ctx, arrived_branches, expected_branches):
    to_cancel = expected_branches - arrived_branches
    for branch_id in to_cancel:
        bctx = ctx._branches.get(branch_id)
        if bctx and bctx.status == "running":
            bctx.cancel()
        _cancel_child_scopes(branch_id, ctx)
def _handle_join(node: ExecNode, ctx: ExecContext):
    wait_mode = node.params.get("wait_mode", "all")
    timeout_ms = float(_resolve_value(node.params.get("timeout_ms", 30000), ctx))
    cancel_others_raw = node.params.get("cancel_others", False)
    cancel_others = cancel_others_raw if isinstance(cancel_others_raw, bool) else str(cancel_others_raw).lower() == "true"

    max_branches = 8
    branch_ports = ["branch" + str(i + 1) for i in range(max_branches)]

    connected_ports = set()
    for port_name in branch_ports:
        if node.get_flow_inputs(port_name):
            connected_ports.add(port_name)

    if not connected_ports:
        _execute_flow(node.id, "done", ctx)
        return

    expected_branches = _resolve_join_targets(node, ctx.graph, ctx)

    required_branches = set()
    if wait_mode == "all":
        required_branches = set(expected_branches)
    elif wait_mode == "any":
        required_branches = set()
    elif wait_mode == "custom":
        for port_name in connected_ports:
            idx = branch_ports.index(port_name) + 1
            required_key = f"branch_required_{idx}"
            req_val = node.params.get(required_key, True)
            req_bool = req_val if isinstance(req_val, bool) else str(req_val).lower() != "false"
            if req_bool:
                for bid in expected_branches:
                    if bid.endswith(f"_branch{idx}"):
                        required_branches.add(bid)
        if not required_branches:
            required_branches = set()

    current_branch_id = ctx._get_branch_id()
    arrived_branch = current_branch_id

    join_key = node.id
    with ctx._data_lock:
        if join_key not in ctx._join_events:
            ctx._join_events[join_key] = threading.Event()
            ctx._join_arrivals[join_key] = set()
            ctx._join_done_flag[join_key] = False
        elif ctx._join_events[join_key].is_set():
            ctx._join_events[join_key].clear()
            ctx._join_arrivals[join_key].clear()
            ctx._join_done_flag[join_key] = False

        if arrived_branch:
            bctx = ctx._branches.get(arrived_branch)
            if bctx and bctx.status != "cancelled":
                ctx._join_arrivals[join_key].add(arrived_branch)
            elif not bctx:
                ctx._join_arrivals[join_key].add(arrived_branch)

    join_event = ctx._join_events[join_key]

    def check_condition(arrivals_snapshot):
        if wait_mode == "all":
            return expected_branches.issubset(arrivals_snapshot) if expected_branches else len(arrivals_snapshot) > 0
        elif wait_mode == "any":
            return len(arrivals_snapshot) > 0
        elif wait_mode == "custom":
            if required_branches:
                return required_branches.issubset(arrivals_snapshot)
            return len(arrivals_snapshot) > 0
        return False

    deadline = time.time() + timeout_ms / 1000.0 if timeout_ms > 0 else None

    # T3-5a：事件驱动等待（旧实现每 50ms 轮询 join_event + 重扫分支状态）。
    # 全程持 ctx._branch_cond：谓词（含 _data_lock 内的扫描与认领）与 wait
    # 原子完成，分支终态通知不会丢。多个到达方并发时由 done_flag 保证
    # 恰好一个线程执行 done 流（与旧实现相同）。
    should_execute = False
    with ctx._branch_cond:
        while True:
            with ctx._data_lock:
                # 已终态（completed/error）的期望分支计入到达；
                # cancelled 不计数——取消即放弃，与旧实现一致。
                for bid in list(expected_branches):
                    bctx = ctx._branches.get(bid)
                    if bctx and bctx.status in ("completed", "error") and bid not in ctx._join_arrivals[join_key]:
                        ctx._join_arrivals[join_key].add(bid)
                if not ctx._join_done_flag.get(join_key, False) and check_condition(set(ctx._join_arrivals[join_key])):
                    ctx._join_done_flag[join_key] = True
                    should_execute = True
            if should_execute:
                break
            if join_event.is_set() or ctx._join_done_flag.get(join_key, False):
                break  # 其他到达方已认领放行，本线程只等结果
            if ctx.stop_event.is_set():
                break
            if deadline is not None:
                remaining = deadline - time.time()
                if remaining <= 0:
                    # 超时放行：无人认领则本线程认领（与旧实现一致）
                    with ctx._data_lock:
                        if not ctx._join_done_flag.get(join_key, False):
                            ctx._join_done_flag[join_key] = True
                            should_execute = True
                    break
                timeout = min(_WAIT_SAFETY_CAP, remaining)
            else:
                timeout = _WAIT_SAFETY_CAP
            ctx._branch_cond.wait(timeout=timeout)

    if should_execute:
        with ctx._data_lock:
            arrivals_snapshot = set(ctx._join_arrivals[join_key])
        if cancel_others:
            _cancel_join_targets(ctx, arrivals_snapshot, expected_branches)
        join_event.set()
        # 唤醒同 join 的其他等待方：让它们看到 done_flag 后直接退出，
        # 不必等安全超时帽（旧实现靠 50ms 轮询兜底）。
        ctx.notify_branch_change()
        _execute_flow(node.id, "done", ctx)
def _handle_race_win(node: ExecNode, ctx: ExecContext):
    branch_id = ctx._get_branch_id()
    branch_ctx = ctx._branches.get(branch_id) if branch_id else None

    if branch_ctx and branch_ctx.scope_id:
        scope = ctx._scopes.get(branch_ctx.scope_id)
        if scope:
            with ctx._data_lock:
                if scope.winner_branch_id is None:
                    scope.winner_branch_id = branch_id
                    race_event = ctx._race_events.get(scope.scope_id)
                    if race_event:
                        race_event.set()
                    claimed = True
                else:
                    claimed = False
            if claimed:
                # T3-5a：唤醒 race 主循环的事件驱动等待（旧实现 50ms 轮询）
                ctx.notify_branch_change()

            for bid in scope.branch_ids:
                if bid != branch_id:
                    bctx = ctx._branches.get(bid)
                    if bctx and bctx.status == "running":
                        bctx.cancel()
                    _cancel_child_scopes(bid, ctx)

    ctx.check_results[f"{node.id}.winner_branch"] = branch_id or ""
    _execute_flow(node.id, "next", ctx)
def _handle_race(node: ExecNode, ctx: ExecContext):
    max_branches = 8
    branch_ports = ["branch" + str(i + 1) for i in range(max_branches)]
    cancel_on_first_raw = node.params.get("cancel_on_first", True)
    cancel_on_first = cancel_on_first_raw if isinstance(cancel_on_first_raw, bool) else str(cancel_on_first_raw).lower() == "true"
    timeout_ms = float(_resolve_value(node.params.get("timeout_ms", 0), ctx))

    active_branches = []
    for i, port_name in enumerate(branch_ports):
        children = node.get_flow_children(port_name)
        if children:
            affinity_key = f"branch_affinity_{i + 1}"
            affinity_raw = node.params.get(affinity_key, "")
            affinity_config = _parse_affinity_config(affinity_raw)
            branch_id = f"{node.id}_race_branch{i + 1}"
            active_branches.append({
                "port_name": port_name,
                "branch_id": branch_id,
                "children": children,
                "affinity_config": affinity_config,
                "index": i,
            })

    if not active_branches:
        return

    scope_id = f"{node.id}_scope"
    parent_branch_id = ctx._get_branch_id()

    scope = Scope(
        scope_id=scope_id,
        fork_node_id=node.id,
        parent_branch_id=parent_branch_id,
    )
    ctx._scopes[scope_id] = scope

    if parent_branch_id:
        parent_bctx = ctx._branches.get(parent_branch_id)
        if parent_bctx:
            parent_bctx.child_scope_ids.append(scope_id)

    race_event = threading.Event()
    winner_branch = [None]
    race_lock = threading.Lock()
    ctx._race_events[scope_id] = race_event

    # 与 fork 相同：先注册完全部分支再统一起线程，避免分支线程读到
    # 「半边」scope（race_win 的取消循环会漏掉未注册分支）。
    for branch_info in active_branches:
        branch_id = branch_info["branch_id"]
        affinity_config = branch_info["affinity_config"]
        scope.branch_ids.append(branch_id)

        branch_ctx = BranchContext(
            branch_id=branch_id,
            parent_ctx=ctx,
            fork_node_id=node.id,
            affinity_config=affinity_config,
            parent_branch_id=parent_branch_id,
            scope_id=scope_id,
        )
        ctx._branches[branch_id] = branch_ctx

        core_index = None
        if affinity_config and affinity_config.get("enabled"):
            core_index = affinity_config.get("core", -1)
            if core_index == -1:
                core_index = _pick_branch_core(branch_info["index"])
        branch_info["core_index"] = core_index

    def race_worker(bid, bctx, port_name, core_idx):
        if core_idx is not None:
            try:
                with ctx._data_lock:
                    for owner, ocore in ctx._affinity_tracker.items():
                        if ocore == core_idx and owner != bid:
                            print(f"[Race] 警告: 分支 {bid} 绑核到核心 {core_idx}，与 {owner} 冲突! 建议使用不同核心。")
                    ctx._affinity_tracker[bid] = core_idx
                set_thread_affinity(core_idx)
                bctx._current_affinity = core_idx
            except Exception:
                pass
        try:
            ctx._set_branch_id(bid)
            ctx._set_current_affinity(core_idx)
            _execute_flow_guarded(node.id, port_name, ctx)
            # 与 fork 相同：被取消的分支不能覆写为 completed，
            # 否则 Join 会把已取消分支当成"已到达"而提前放行，
            # Race 里被取消的分支甚至能"赢得"竞赛。
            if bctx.status == "running":
                bctx.set_status("completed")
        except Exception as e:
            print(f"[Race] 分支 {bid} 执行异常: {e}")
            bctx.set_status("error")
        finally:
            try:
                clear_thread_affinity()
            except Exception:
                pass
            scope_obj = ctx._scopes.get(scope_id)
            if scope_obj and scope_obj.winner_branch_id is None and bctx.status == "completed":
                with race_lock:
                    if winner_branch[0] is None:
                        winner_branch[0] = bid
                        scope_obj.winner_branch_id = bid
                        race_event.set()
                        claimed = True
                    else:
                        claimed = False
                if claimed:
                    # T3-5a：唤醒 race 主循环的事件驱动等待
                    ctx.notify_branch_change()
                if cancel_on_first:
                    for other_bid in scope_obj.branch_ids:
                        if other_bid != bid:
                            other_bctx = ctx._branches.get(other_bid)
                            if other_bctx and other_bctx.status == "running":
                                other_bctx.cancel()

    for branch_info in active_branches:
        branch_id = branch_info["branch_id"]
        t = threading.Thread(
            target=race_worker,
            args=(branch_id, ctx._branches[branch_id],
                  branch_info["port_name"], branch_info["core_index"]),
            daemon=True,
        )
        ctx._branches[branch_id].thread = t
        t.start()

    def _race_settled():
        if winner_branch[0] is not None or race_event.is_set():
            return True
        # 全部分支终态仍无胜者（全部 error / 被取消）：放行去做无胜者清理。
        # 旧实现在此场景下 race_event 永不被 set，timeout_ms=0（默认不超时）
        # 时主循环永久挂起——T3-5a 修复的死等缺陷。
        for bi in active_branches:
            bctx = ctx._branches.get(bi["branch_id"])
            if bctx is None or bctx.status == "running":
                return False
        return True

    deadline = time.time() + timeout_ms / 1000.0 if timeout_ms > 0 else None
    # T3-5a：事件驱动等待（旧实现每 50ms 轮询 race_event）。
    _wait_branch_event(ctx, _race_settled, deadline=deadline)

    scope_obj = ctx._scopes.get(scope_id)
    if scope_obj:
        # 胜者真相源：race_worker 抢登（winner_branch[0]）或分支内 race_win
        # 节点声明（scope.winner_branch_id）。旧实现只认前者，race_win 胜出时
        # winner_branch[0] 仍为 None → 误走「无胜者」分支把胜者分支也取消掉。
        winner = winner_branch[0] or scope_obj.winner_branch_id
        # cancel_on_first=False 且胜者来自 race_worker：显式保留其他分支
        # 让其自然结束（旧行为）；race_win 胜出时其余分支已在 race_win 内
        # 取消，这里再走一遍取消只是兜底（不再碰胜者自身）。
        keep_others = (winner is not None and winner_branch[0] is not None
                       and not cancel_on_first)
        for bid in scope_obj.branch_ids:
            if winner is not None and bid == winner:
                continue  # 胜者分支永不取消
            if keep_others:
                continue
            bctx = ctx._branches.get(bid)
            if bctx and bctx.status == "running":
                bctx.cancel()
            _cancel_child_scopes(bid, ctx)
