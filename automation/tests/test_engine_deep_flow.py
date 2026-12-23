"""M6（T3-6 递归派发改迭代）验收回归：深节点链 + 嵌套循环 + goto 端到端。

背景（2026-10-12 实证）：递归派发下每节点约 3 个 Python 帧
（`_execute_node` → handler → `_execute_flow` → `_execute_node`），
默认 `recursionlimit=1000` → 约 332 节点后 RecursionError 被
`_execute_node` 的宽泛 `except Exception` 吞掉，表现为
「静默丢节点、驱动函数正常返回、无任何用户可见失败」。

本文件锁定改迭代后的行为：无论链多深，步数必须精确可断言；
同时守住本次改动的两条线程路径（fork 分支线程自驱动 /
preset 子脚本与条件源重算的同步入口）。
（改迭代前纯深链用例失败在 332/期望值——即上述 bug 的再现。）

运行： python -m automation.tests.test_engine_deep_flow
"""
import sys
import threading
import time

from automation.compiler import ExecGraph, ExecNode
from automation.engine import ExecContext, _drive_with_goto_trampoline, _execute_node
from automation.handlers import NODE_HANDLERS, register_all_handlers
from automation.handlers.control_branch import _handle_goto
from automation.nodes.control import register as register_control_nodes
from automation.registry import PluginRegistry

# 计数器：tick 类节点全局执行次数（goto 回跳后会重复执行同一批节点）
_COUNTS = {"tick": 0}
_COUNT_LOCK = threading.Lock()


def _make_tick_handler():
    def _handler(node, ctx):
        from automation.engine import _execute_flow
        with _COUNT_LOCK:
            _COUNTS["tick"] += 1
        # 到达上限后置 stop 让执行优雅结束；链上每个节点都带同一上限，
        # 保证「恰好第 limit 次执行时停止」，步数可精确断言。
        limit = int(node.params.get("_stop_after", 0) or 0)
        if limit and _COUNTS["tick"] >= limit:
            ctx.stop_event.set()
            return
        _execute_flow(node.id, "next", ctx)
    return _handler


def _setup():
    register_all_handlers()
    if PluginRegistry.get_node("control/loop_count") is None:
        register_control_nodes(PluginRegistry)
    NODE_HANDLERS["tick"] = _make_tick_handler()
    # goto 用真实处理器：它只设置 ctx._goto_target（+ 分支上下文）
    NODE_HANDLERS["goto"] = _handle_goto
    for type_name, handler_name in (("test/tick", "tick"), ("test/goto", "goto")):
        if PluginRegistry.get_node(type_name) is None:
            PluginRegistry.register_node({
                "type": type_name,
                "category": "test",
                "display_name": type_name,
                "color": "#888",
                "inputs": [],
                "outputs": [{"name": "next"}],
                "params_schema": {},
                "handler": handler_name,
            })


def _tick(nid, stop_after=0):
    return ExecNode(id=nid, type="test/tick",
                    params={"_stop_after": stop_after} if stop_after else {},
                    position={}, flow_children={"next": []})


def _chain(g, ids, stop_after=0):
    """把 ids 串成 next 链；stop_after 给链上每个节点（用于 goto 回跳场景限步）。"""
    for i, nid in enumerate(ids):
        g.nodes[nid] = _tick(nid, stop_after)
    for i in range(len(ids) - 1):
        g.nodes[ids[i]].flow_children["next"] = [ids[i + 1]]
    return ids[0], ids[-1]


def _run(graph, timeout=120.0):
    _COUNTS["tick"] = 0
    stop = threading.Event()
    ctx = ExecContext(graph, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    t = threading.Thread(target=_drive_with_goto_trampoline, args=(graph.entry_node_id, ctx))
    t.daemon = True
    t0 = time.perf_counter()
    t.start()
    t.join(timeout)
    return ctx, (time.perf_counter() - t0), t


def test_deep_linear_chain_1000_nodes():
    """1000 节点线性链必须 1000/1000 全执行（改迭代前只执行 332 个）。"""
    _setup()
    g = ExecGraph()
    ids = [f"n{i}" for i in range(1000)]
    _chain(g, ids)
    g.entry_node_id = ids[0]
    ctx, elapsed, t = _run(g)
    n = _COUNTS["tick"]
    print(f"  1000 节点链: 执行 {n}/1000, 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 1000, f"深链只执行了 {n}/1000 个节点（递归派发栈溢出的静默丢失）"


def test_nested_loops_rerun_deep_chain():
    """嵌套循环（5×10）每轮重跑 60 节点链：断言 3000 步，且循环体重置生效。"""
    _setup()
    g = ExecGraph()
    g.nodes["L1"] = ExecNode(id="L1", type="control/loop_count",
                             params={"count": 5}, position={},
                             flow_children={"body": ["L2"], "next": []})
    g.nodes["L2"] = ExecNode(id="L2", type="control/loop_count",
                             params={"count": 10}, position={},
                             flow_children={"body": ["c0"], "next": []})
    _chain(g, [f"c{i}" for i in range(60)])
    g.entry_node_id = "L1"
    ctx, elapsed, t = _run(g)
    n = _COUNTS["tick"]
    print(f"  嵌套循环 5×10×60: 执行 {n}/3000, 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 3000, f"嵌套循环步数 {n} != 3000（循环体未按预期重跑）"


def test_deep_chain_with_goto_backjump():
    """300 节点链 + goto 回跳到链首：回跳后必须能重跑（步数=上限 2000）。"""
    _setup()
    g = ExecGraph()
    ids = [f"n{i}" for i in range(300)]
    _chain(g, ids, stop_after=2000)
    g.nodes["g"] = ExecNode(id="g", type="test/goto",
                            params={"target_node_id": ids[0]},
                            position={}, flow_children={"next": []})
    g.nodes[ids[-1]].flow_children["next"] = ["g"]
    g.entry_node_id = ids[0]
    ctx, elapsed, t = _run(g)
    n = _COUNTS["tick"]
    print(f"  深链+goto 回跳: 执行 {n}/2000, 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 2000, f"goto 回跳步数 {n} != 2000（回跳后重跑不完整）"


def test_nested_loops_with_deep_body_chain():
    """嵌套循环(4×2)的循环体是 400 节点深链：断言 3200 步。

    这是最贴近真实"大流程"的形状——循环体本身超过递归深度上限。
    （递归派发下第一轮循环体就会在 ~332 节点处静默截断。）
    """
    _setup()
    g = ExecGraph()
    g.nodes["L1"] = ExecNode(id="L1", type="control/loop_count",
                             params={"count": 4}, position={},
                             flow_children={"body": ["L2"], "next": []})
    g.nodes["L2"] = ExecNode(id="L2", type="control/loop_count",
                             params={"count": 2}, position={},
                             flow_children={"body": ["c0"], "next": []})
    _chain(g, [f"c{i}" for i in range(400)])
    g.entry_node_id = "L1"
    ctx, elapsed, t = _run(g)
    n = _COUNTS["tick"]
    print(f"  嵌套循环 4×2×400 深链体: 执行 {n}/3200, 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 3200, f"深链循环体步数 {n} != 3200（循环体被递归深度静默截断）"


def test_nested_loops_with_goto_combined():
    """M6 验收组合：嵌套循环(3×5) + 300 节点链 + goto 回跳，断言 2000 步。"""
    _setup()
    g = ExecGraph()
    g.nodes["L1"] = ExecNode(id="L1", type="control/loop_count",
                             params={"count": 3}, position={},
                             flow_children={"body": ["L2"], "next": []})
    g.nodes["L2"] = ExecNode(id="L2", type="control/loop_count",
                             params={"count": 5}, position={},
                             flow_children={"body": ["n0"], "next": []})
    ids = [f"n{i}" for i in range(300)]
    _chain(g, ids, stop_after=2000)
    g.nodes["g"] = ExecNode(id="g", type="test/goto",
                            params={"target_node_id": "n0"},
                            position={}, flow_children={"next": []})
    g.nodes[ids[-1]].flow_children["next"] = ["g"]
    g.entry_node_id = "L1"
    ctx, elapsed, t = _run(g)
    n = _COUNTS["tick"]
    print(f"  嵌套循环+goto+深链: 执行 {n}/2000, 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 2000, f"组合场景步数 {n} != 2000"


def _wait_counts(expected, timeout=30.0):
    """轮询等待计数达到 expected（fork 的分支/等待线程在主驱动结束后仍要跑完）。"""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        with _COUNT_LOCK:
            if _COUNTS["tick"] >= expected:
                return True
        time.sleep(0.01)
    return False


def test_fork_branches_run_deep_chains():
    """fork 两个分支各跑 400 节点深链 + done 等待线程续跑 10 节点。

    覆盖 M6 改动的两条线程路径：
      - 分支线程经 _execute_flow_guarded 自驱动（旧实现同步执行）；
      - fork 的 done 端口由独立等待线程驱动（_execute_flow_guarded）。
    断言 811 步全跑完，防「分支线程里 flow 只入栈无人驱动」类回归。
    """
    _setup()
    g = ExecGraph()
    g.nodes["F"] = ExecNode(id="F", type="control/fork", params={}, position={},
                            flow_children={"branch1": ["a0"], "branch2": ["b0"],
                                           "next": ["e0"], "done": ["d0"]})
    _chain(g, [f"a{i}" for i in range(400)])
    _chain(g, [f"b{i}" for i in range(400)])
    _chain(g, [f"d{i}" for i in range(10)])
    _chain(g, ["e0"])
    g.entry_node_id = "F"
    ctx, elapsed, t = _run(g)
    ok = _wait_counts(400 + 400 + 10 + 1)
    n = _COUNTS["tick"]
    print(f"  fork 双分支深链: 执行 {n}/811, 主线程 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert ok, f"fork 分支/done 线程未跑完: {n}/811"


def test_loop_while_condition_source_rerun():
    """loop_while(check_at=start) 每轮重算条件源：覆盖同步 _execute_node 入口。

    条件源类型须为 detection/utility/condition/bookmark 之一才会被
    _re_execute_condition_sources 重跑（这里注册 utility/condition）。
    preset 子脚本与条件源重算都依赖「_execute_node 返回时已执行完」的
    同步语义——M6 起由 _drive_until_mark 保证。3 轮 × (350 深链体 + 1 次源重算)
    = 1053 步，新旧实现应完全一致（纯回归保护）。
    """
    _setup()
    # 条件源类型须匹配 _re_execute_condition_sources 的前缀过滤
    # （detection/ / utility/condition / utility/bookmark）——前两者已被真实
    # 节点占用，这里注册一个未占用的 detection/ 测试类型。
    if PluginRegistry.get_node("detection/test_cond_src") is None:
        PluginRegistry.register_node({
            "type": "detection/test_cond_src",
            "category": "test",
            "display_name": "条件源",
            "color": "#888",
            "inputs": [],
            "outputs": [{"name": "result"}],
            "params_schema": {},
            "handler": "tick",
        })
    g = ExecGraph()
    g.nodes["W"] = ExecNode(id="W", type="control/loop_while",
                            params={"max_iterations": 3, "check_at": "start"},
                            position={},
                            flow_children={"body": ["c0"], "next": []},
                            data_inputs={"cond": [{"source_node_id": "src", "source_port": "result"}]})
    _chain(g, [f"c{i}" for i in range(350)])
    g.nodes["src"] = ExecNode(id="src", type="detection/test_cond_src",
                              params={}, position={}, flow_children={"next": []})
    g.entry_node_id = "W"
    _COUNTS["tick"] = 0
    stop = threading.Event()
    ctx = ExecContext(g, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    ctx.check_results["src.result"] = True  # 预置条件为真，展开时不抢跑
    t = threading.Thread(target=_drive_with_goto_trampoline, args=("W", ctx))
    t.daemon = True
    t0 = time.perf_counter()
    t.start()
    t.join(60.0)
    n = _COUNTS["tick"]
    print(f"  loop_while 条件源重算: 执行 {n}/1053, 耗时 {(time.perf_counter()-t0)*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "执行线程未在超时内结束"
    assert n == 1053, f"loop_while 步数 {n} != 1053（条件源未按轮重算或循环体异常）"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            print(f"[RUN] {name}")
            try:
                fn()
                print(f"  PASS\n")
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
