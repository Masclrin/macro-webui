# -*- coding: utf-8 -*-
"""T3-5a：Fork/Join/Race 事件驱动等待回归（50~100ms 轮询 → 条件变量通知）。

行为锁定 + 两处缺陷修复的验收：
  1. fork 的 done 端口：全部分支终态后由 set_status/cancel 的通知驱动，
     且 done 链必须排在所有分支节点之后（旧 100ms 轮询语义不变）；
  2. join：多到达方并发时恰好一个线程放行 done；timeout 放行路径不变；
  3. race「全部分支终态且无胜者」必须放行——旧实现 race_event 永不被
     set，timeout_ms=0（默认）时主循环永久挂起（本用例最尖锐的回归）；
  4. race_win 胜出后胜者分支必须继续跑完——旧实现只认 race_worker 抢登的
     winner_branch[0]，race_win 路径下误走「无胜者」分支把胜者也取消。

运行： python -m automation.tests.test_concurrency_events
"""
import sys
import threading
import time

from automation.compiler import ExecGraph, ExecNode
from automation.engine import ExecContext, _drive_with_goto_trampoline
from automation.handlers import NODE_HANDLERS, register_all_handlers
from automation.nodes.control import register as register_control_nodes
from automation.registry import PluginRegistry

_COUNTS = {}
_SEQ = []
_LOCK = threading.Lock()


def _tick_handler(node, ctx):
    from automation.engine import _execute_flow
    sleep_ms = float(node.params.get("_sleep_ms", 0) or 0)
    if sleep_ms > 0:
        time.sleep(sleep_ms / 1000.0)
    with _LOCK:
        _COUNTS[node.id] = _COUNTS.get(node.id, 0) + 1
        _SEQ.append(node.id)
    _execute_flow(node.id, "next", ctx)


def _setup():
    register_all_handlers()
    if PluginRegistry.get_node("control/fork") is None:
        register_control_nodes(PluginRegistry)
    NODE_HANDLERS["tick"] = _tick_handler
    if PluginRegistry.get_node("test/tick") is None:
        PluginRegistry.register_node({
            "type": "test/tick",
            "category": "test",
            "display_name": "tick",
            "color": "#888",
            "inputs": [],
            "outputs": [{"name": "next"}],
            "params_schema": {},
            "handler": "tick",
        })


def _tick(nid, sleep_ms=0):
    return ExecNode(id=nid, type="test/tick",
                    params={"_sleep_ms": sleep_ms} if sleep_ms else {},
                    position={}, flow_children={"next": []})


def _chain(g, ids, sleep_ms=0):
    for nid in ids:
        g.nodes[nid] = _tick(nid, sleep_ms)
    for i in range(len(ids) - 1):
        g.nodes[ids[i]].flow_children["next"] = [ids[i + 1]]
    return ids[0], ids[-1]


def _run(graph, timeout=30.0):
    _COUNTS.clear()
    _SEQ.clear()
    stop = threading.Event()
    ctx = ExecContext(graph, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    t = threading.Thread(target=_drive_with_goto_trampoline, args=(graph.entry_node_id, ctx))
    t.daemon = True
    t.start()
    t.join(timeout)
    return ctx, t


def _wait_count(nid, expected=1, timeout=10.0):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        with _LOCK:
            if _COUNTS.get(nid, 0) >= expected:
                return True
        time.sleep(0.005)
    return False


def _seq_index(nid):
    with _LOCK:
        return _SEQ.index(nid) if nid in _SEQ else -1


def test_fork_done_runs_after_all_branches():
    """fork 的 done 链：事件驱动唤醒，且严格排在所有分支节点之后。"""
    _setup()
    g = ExecGraph()
    g.nodes["F"] = ExecNode(id="F", type="control/fork", params={}, position={},
                            flow_children={"branch1": ["a0"], "branch2": ["b0"],
                                           "next": ["e0"], "done": ["d0"]})
    _chain(g, [f"a{i}" for i in range(5)], sleep_ms=20)
    _chain(g, [f"b{i}" for i in range(5)], sleep_ms=20)
    _chain(g, [f"d{i}" for i in range(3)])
    _chain(g, ["e0"])
    g.entry_node_id = "F"
    ctx, t = _run(g)
    assert _wait_count("d2"), "done 链未在超时内跑完（事件驱动等待失效？）"
    with _LOCK:
        seq = list(_SEQ)
    last_branch = max(i for i, n in enumerate(seq) if n.startswith(("a", "b")) and n != "e0")
    first_done = min(i for i, n in enumerate(seq) if n.startswith("d"))
    print(f"  fork done: {len(seq)} 步, 分支末索引 {last_branch} < done 首索引 {first_done}")
    assert last_branch < first_done, "done 链抢在分支结束前执行"
    assert not t.is_alive(), "主执行线程未结束"


def test_join_all_releases_exactly_once():
    """join(all)：两个分支先后到达，恰好一个线程放行 done，顺序在两者之后。"""
    _setup()
    g = ExecGraph()
    g.nodes["F"] = ExecNode(id="F", type="control/fork", params={}, position={},
                            flow_children={"branch1": ["a0"], "branch2": ["b0"],
                                           "next": ["e0"], "done": []})
    g.nodes["a0"] = _tick("a0", sleep_ms=20)
    g.nodes["a0"].flow_children["next"] = ["J"]
    g.nodes["b0"] = _tick("b0", sleep_ms=200)
    g.nodes["b0"].flow_children["next"] = ["J"]
    g.nodes["J"] = ExecNode(id="J", type="control/join",
                            params={"wait_mode": "all", "timeout_ms": 0,
                                    "target_fork_node_id": "F"},
                            position={}, flow_children={"done": ["j0"]},
                            flow_inputs={"branch1": [{"source_node_id": "a0", "source_port": "next"}],
                                         "branch2": [{"source_node_id": "b0", "source_port": "next"}]})
    _chain(g, ["j0"])
    _chain(g, ["e0"])
    g.entry_node_id = "F"
    ctx, t = _run(g)
    assert _wait_count("j0"), "join(all) 未在超时内放行"
    with _LOCK:
        j0_count = _COUNTS.get("j0", 0)
        seq = list(_SEQ)
    print(f"  join(all): j0 执行 {j0_count} 次, 序列 {seq}")
    assert j0_count == 1, f"join done 被执行 {j0_count} 次（多到达方重复放行）"
    ia, ib, ij = seq.index("a0"), seq.index("b0"), seq.index("j0")
    assert ia < ij and ib < ij, "join done 抢在某个分支到达前执行"
    assert not t.is_alive(), "主执行线程未结束"


def test_join_timeout_fires_without_all_arrivals():
    """join(all) 超时放行：未到达分支不取消、不阻塞 done。"""
    _setup()
    g = ExecGraph()
    g.nodes["F"] = ExecNode(id="F", type="control/fork", params={}, position={},
                            flow_children={"branch1": ["a0"], "branch2": ["b0"],
                                           "next": ["e0"], "done": []})
    g.nodes["a0"] = _tick("a0", sleep_ms=20)
    g.nodes["a0"].flow_children["next"] = ["J"]
    g.nodes["b0"] = _tick("b0", sleep_ms=2000)
    g.nodes["b0"].flow_children["next"] = ["J"]
    g.nodes["J"] = ExecNode(id="J", type="control/join",
                            params={"wait_mode": "all", "timeout_ms": 150,
                                    "target_fork_node_id": "F"},
                            position={}, flow_children={"done": ["j0"]},
                            flow_inputs={"branch1": [{"source_node_id": "a0", "source_port": "next"}],
                                         "branch2": [{"source_node_id": "b0", "source_port": "next"}]})
    _chain(g, ["j0"])
    _chain(g, ["e0"])
    g.entry_node_id = "F"
    t0 = time.perf_counter()
    ctx, t = _run(g)
    assert _wait_count("j0"), "join 超时未放行"
    elapsed = time.perf_counter() - t0
    print(f"  join 超时放行耗时 {elapsed*1000:.0f}ms（timeout_ms=150）")
    assert elapsed < 2.0, f"join 超时放行耗时 {elapsed*1000:.0f}ms，疑似未走 deadline 路径"
    with _LOCK:
        assert _COUNTS.get("j0", 0) == 1, "join done 重复执行"


def test_race_no_winner_branch_cancelled_does_not_hang():
    """所在分支被取消时 race 主循环必须放行（旧实现只查全局 stop → 挂起）。

    场景：fork 分支1 内嵌 race（两个分支都长睡），分支2 用「停止分支」节点
    取消分支1。旧实现：race 主循环只等 race_event，永不被 set → 分支1 线程
    卡死在 race 里（timeout_ms=0 默认无限），fork 的 done 也一起卡住。
    """
    _setup()
    g = ExecGraph()
    g.nodes["F"] = ExecNode(id="F", type="control/fork", params={}, position={},
                            flow_children={"branch1": ["R"], "branch2": ["sb0"],
                                           "next": ["e0"], "done": ["d0"]})
    g.nodes["R"] = ExecNode(id="R", type="control/race",
                            params={"cancel_on_first": True, "timeout_ms": 0},
                            position={},
                            flow_children={"branch1": ["a0"], "branch2": ["b0"]})
    g.nodes["a0"] = _tick("a0", sleep_ms=5000)
    g.nodes["b0"] = _tick("b0", sleep_ms=5000)
    g.nodes["sb0"] = ExecNode(id="sb0", type="control/stop_branch",
                              params={"target_branch": "F_branch1"}, position={},
                              flow_children={"next": ["t0"]})
    _chain(g, ["t0"])
    _chain(g, ["e0"])
    _chain(g, ["d0"])
    g.entry_node_id = "F"

    t0 = time.perf_counter()
    ctx, t = _run(g)
    assert _wait_count("d0"), "fork 的 done 链未跑完（分支1 卡死在 race 里？）"
    # 分支1 线程必须从 race 主循环退出（旧实现永久挂起在其中）
    branch1_thread = ctx._branches.get("F_branch1").thread
    branch1_thread.join(5.0)
    elapsed = time.perf_counter() - t0
    scope = ctx._scopes.get("R_scope")
    print(f"  race 分支取消: 分支1 线程 alive={branch1_thread.is_alive()}, "
          f"winner={scope.winner_branch_id if scope else '?'}, 耗时 {elapsed*1000:.0f}ms")
    assert not branch1_thread.is_alive(), (
        "分支1 线程仍卡在 race 主循环（所在分支被取消时未放行）"
    )
    assert scope is not None and scope.winner_branch_id is None, (
        f"无胜者场景下产生了胜者 {scope.winner_branch_id}（被取消分支抢登）"
    )
    assert elapsed < 3.0, f"场景耗时 {elapsed*1000:.0f}ms，退出不够及时"
    with _LOCK:
        assert _COUNTS.get("t0", 0) == 1, "分支2 的后续节点未执行"
    assert not t.is_alive(), "主执行线程未结束"


def test_race_all_branches_self_cancelled_no_winner():
    """竞速全部分支终态且无胜者：主循环必须放行（旧实现主线程永久挂起）。

    两个分支各自用「停止分支」取消自己：全部终态、无人胜出、race 不在任何
    分支里（顶层）——旧实现 race_event 永不被 set 且无 deadline，
    「while not race_event.is_set()」把主执行线程永久挂死。
    """
    _setup()
    g = ExecGraph()
    g.nodes["R"] = ExecNode(id="R", type="control/race",
                            params={"cancel_on_first": True, "timeout_ms": 0},
                            position={},
                            flow_children={"branch1": ["s1"], "branch2": ["s2"]})
    g.nodes["s1"] = ExecNode(id="s1", type="control/stop_branch",
                             params={"target_branch": "R_race_branch1"}, position={},
                             flow_children={"next": ["c1"]})
    g.nodes["s2"] = ExecNode(id="s2", type="control/stop_branch",
                             params={"target_branch": "R_race_branch2"}, position={},
                             flow_children={"next": ["c2"]})
    _chain(g, ["c1"])
    _chain(g, ["c2"])
    g.entry_node_id = "R"

    t0 = time.perf_counter()
    ctx, t = _run(g, timeout=10.0)
    elapsed = time.perf_counter() - t0
    scope = ctx._scopes.get("R_scope")
    print(f"  race 全部自取消: 主线程 alive={t.is_alive()}, "
          f"winner={scope.winner_branch_id if scope else '?'}, 耗时 {elapsed*1000:.0f}ms")
    assert not t.is_alive(), "主执行线程被 race 主循环永久挂住（无胜出未放行）"
    assert scope is not None and scope.winner_branch_id is None, (
        f"无胜者场景下产生了胜者 {scope.winner_branch_id}"
    )
    assert elapsed < 3.0, f"退出耗时 {elapsed*1000:.0f}ms，不够及时"
    with _LOCK:
        assert _COUNTS.get("c1", 0) == 0 and _COUNTS.get("c2", 0) == 0, (
            "自我取消的分支仍执行了后续节点"
        )


def test_race_win_winner_branch_survives():
    """race_win 胜出：胜者分支必须继续跑完（旧实现把胜者也取消）。"""
    _setup()
    g = ExecGraph()
    g.nodes["R"] = ExecNode(id="R", type="control/race",
                            params={"cancel_on_first": True, "timeout_ms": 0},
                            position={},
                            flow_children={"branch1": ["w0"], "branch2": ["z0"]})
    g.nodes["w0"] = ExecNode(id="w0", type="control/race_win", params={}, position={},
                             flow_children={"next": ["c0"]})
    _chain(g, ["c0", "c1"])
    g.nodes["z0"] = _tick("z0", sleep_ms=300)
    g.nodes["z0"].flow_children["next"] = ["z1"]
    _chain(g, ["z1"])
    g.entry_node_id = "R"

    ctx, t = _run(g)
    assert _wait_count("c1"), "胜者分支未跑完（胜出后被误取消？）"
    time.sleep(0.5)  # 给被取消分支留出"本应执行 z1"的时间窗
    with _LOCK:
        z1_count = _COUNTS.get("z1", 0)
        winner = ctx.check_results.get("w0.winner_branch")
    scope = ctx._scopes.get("R_scope")
    print(f"  race_win: winner={winner}, scope.winner={scope.winner_branch_id if scope else '?'}, "
          f"z1 执行 {z1_count} 次")
    assert winner == "R_race_branch1", f"胜者分支记录错误: {winner}"
    assert z1_count == 0, "被取消的分支仍执行了后续节点"
    assert not t.is_alive(), "主执行线程未结束"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            print(f"[RUN] {name}")
            try:
                fn()
                print("  PASS\n")
            except AssertionError as e:
                failed += 1
                print(f"  FAIL: {e}\n")
            except Exception as e:
                failed += 1
                import traceback
                traceback.print_exc()
                print(f"  ERROR: {e}\n")
    print("全部通过" if failed == 0 else f"{failed} 项失败")
    sys.exit(1 if failed else 0)
