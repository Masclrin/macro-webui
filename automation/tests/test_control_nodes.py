"""状态机 / 多条件检测 控制节点回归测试。

覆盖用户层改造中修复的缺陷：
  1. 状态机未连接 cond 时不再无限死等（旧实现会永久 sleep 轮询）
  2. 状态机 cond 为假时的分支不再忙等（旧实现不 sleep，100% 占 CPU）
  3. 状态机新增「单阶段超时」可强制跳出
  4. 多条件检测未连接 cond 时立即 fail 而非白等
  5. 多条件检测 timeout_ms 生效

运行： python -m automation.tests.test_control_nodes
"""
import sys
import threading
import time

from automation.compiler import ExecGraph, ExecNode
from automation.engine import ExecContext, _drive_with_goto_trampoline
from automation.handlers import NODE_HANDLERS, register_all_handlers
from automation.nodes.control import register as register_control_nodes
from automation.registry import PluginRegistry

_REACHED = set()


def _setup():
    register_all_handlers()
    if PluginRegistry.get_node("control/state_machine") is None:
        register_control_nodes(PluginRegistry)

    def _term(node, ctx):
        _REACHED.add(node.id)

    NODE_HANDLERS["_test_term"] = _term
    if PluginRegistry.get_node("test/term") is None:
        PluginRegistry.register_node({
            "type": "test/term",
            "category": "test",
            "display_name": "终止",
            "color": "#888",
            "inputs": [],
            "outputs": [{"name": "next"}],
            "params_schema": {},
            "handler": "_test_term",
        })


def _cond_input(cond_val, has_cond):
    """构造 cond 数据输入；source 节点故意不在图里，直接读预置的 check_results。"""
    if not has_cond:
        return {}
    return {"cond": [{"source_node_id": "src", "source_port": "result"}]}


def _run(graph, cond_key=None, cond_val=None, wait_s=5.0):
    stop = threading.Event()
    ctx = ExecContext(graph, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    if cond_key is not None:
        ctx.check_results[cond_key] = cond_val
    t = threading.Thread(target=_drive_with_goto_trampoline, args=(graph.entry_node_id, ctx))
    t.daemon = True
    t0 = time.perf_counter()
    t.start()
    t.join(wait_s)
    return ctx, (time.perf_counter() - t0), t


def _build_state_machine(states, has_cond=True, fail_state="", stage_timeout_ms=0,
                         poll_interval_ms=10, done_target="20"):
    g = ExecGraph()
    g.nodes["10"] = ExecNode(
        id="10", type="control/state_machine",
        params={"states": states, "fail_state": fail_state,
                "stage_timeout_ms": stage_timeout_ms, "poll_interval_ms": poll_interval_ms},
        position={}, flow_children={"done": [done_target]},
        data_inputs=_cond_input(True, has_cond),
    )
    g.nodes["20"] = ExecNode(id="20", type="test/term", params={}, position={}, flow_children={"next": []})
    g.entry_node_id = "10"
    return g


def _build_seq_check(has_cond=True, retry=True, max_retries=100, poll_interval_ms=10, timeout_ms=0):
    g = ExecGraph()
    g.nodes["10"] = ExecNode(
        id="10", type="control/seq_check",
        params={"retry": retry, "max_retries": max_retries,
                "poll_interval_ms": poll_interval_ms, "timeout_ms": timeout_ms},
        position={}, flow_children={"pass": ["20"], "fail": ["21"]},
        data_inputs=_cond_input(True, has_cond),
    )
    g.nodes["20"] = ExecNode(id="20", type="test/term", params={}, position={}, flow_children={"next": []})
    g.nodes["21"] = ExecNode(id="21", type="test/term", params={}, position={}, flow_children={"next": []})
    g.entry_node_id = "10"
    return g


def test_state_machine_without_cond_does_not_hang():
    """未连接 cond：旧实现永久 sleep 轮询（表现为卡死），现在应报错并放行。"""
    _setup()
    _REACHED.clear()
    ctx, elapsed, t = _run(_build_state_machine("A→B→C", has_cond=False), wait_s=3.0)
    print(f"  未接 cond: 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}, errors={len(ctx.errors)}")
    assert not t.is_alive(), "状态机未接 cond 时仍在运行（死等未修复）"
    assert "20" in _REACHED, "未接 cond 时应直接放行走 done"
    assert len(ctx.errors) >= 1, "未接 cond 时未产生错误日志（用户无从得知）"


def test_state_machine_advances_and_completes():
    """cond 恒真：应逐阶段推进并最终 done。"""
    _setup()
    _REACHED.clear()
    _, elapsed, t = _run(_build_state_machine("A→B→C", has_cond=True),
                         cond_key="src.result", cond_val=True, wait_s=3.0)
    print(f"  cond 恒真: 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "状态机 cond 恒真时未结束"
    assert "20" in _REACHED, "状态机未走到 done"


def test_state_machine_no_busy_spin_when_waiting():
    """cond 恒假 + 失败回退到当前阶段：必须 sleep 轮询，不能忙等 100% CPU。"""
    _setup()
    _REACHED.clear()
    g = _build_state_machine("A→B", has_cond=True, fail_state="A", poll_interval_ms=5)
    stop = threading.Event()
    ctx = ExecContext(g, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    ctx.check_results["src.result"] = False
    t = threading.Thread(target=_drive_with_goto_trampoline, args=(g.entry_node_id, ctx))
    t.daemon = True
    cpu0 = time.process_time()
    t0 = time.perf_counter()
    t.start()
    time.sleep(0.5)
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    stop.set()
    t.join(2.0)
    ratio = cpu / wall if wall > 0 else 1.0
    print(f"  等待 0.5s: CPU占用比={ratio:.3f} (wall={wall:.3f}s, cpu={cpu:.3f}s)")
    assert ratio < 0.5, f"状态机等待时 CPU 占用比 {ratio:.2f}，疑似忙等未修复"


def test_state_machine_stage_timeout_advances():
    """cond 恒假 + 无回退 + 单阶段超时：应按超时=失败（前进）并最终结束。"""
    _setup()
    _REACHED.clear()
    g = _build_state_machine("A→B", has_cond=True, fail_state="", stage_timeout_ms=30, poll_interval_ms=5)
    _, elapsed, t = _run(g, cond_key="src.result", cond_val=False, wait_s=3.0)
    print(f"  阶段超时: 耗时 {elapsed*1000:.1f}ms, alive={t.is_alive()}")
    assert not t.is_alive(), "单阶段超时未生效，状态机仍未结束"
    assert "20" in _REACHED, "阶段超时后未走到 done"


def test_seq_check_without_cond_fails_fast():
    """多条件检测未接 cond：应立刻 fail，而不是白等到超时。"""
    _setup()
    _REACHED.clear()
    ctx, elapsed, t = _run(_build_seq_check(has_cond=False, max_retries=100, poll_interval_ms=10), wait_s=3.0)
    print(f"  未接 cond: 耗时 {elapsed*1000:.1f}ms, 到达={sorted(_REACHED)}, errors={len(ctx.errors)}")
    assert not t.is_alive(), "多条件检测未接 cond 时仍在等待"
    assert "21" in _REACHED and "20" not in _REACHED, "未接 cond 时应走 fail 分支"
    assert len(ctx.errors) >= 1, "未接 cond 时未产生错误日志"


def test_seq_check_passes_when_all_conds_true():
    """所有 cond 为真：应走 pass。"""
    _setup()
    _REACHED.clear()
    _, _, t = _run(_build_seq_check(has_cond=True), cond_key="src.result", cond_val=True, wait_s=3.0)
    print(f"  cond 全真: 到达={sorted(_REACHED)}")
    assert not t.is_alive()
    assert "20" in _REACHED and "21" not in _REACHED, "条件全真时应走 pass 分支"


def test_seq_check_retry_false_fails_immediately():
    """关闭重复检测且 cond 为假：只检测一次即 fail。"""
    _setup()
    _REACHED.clear()
    _, elapsed, t = _run(_build_seq_check(has_cond=True, retry=False),
                         cond_key="src.result", cond_val=False, wait_s=3.0)
    print(f"  不重复检测: 耗时 {elapsed*1000:.1f}ms, 到达={sorted(_REACHED)}")
    assert not t.is_alive()
    assert "21" in _REACHED and "20" not in _REACHED, "关闭重复检测后应一次即 fail"


def test_seq_check_timeout_fails():
    """timeout_ms 生效：cond 恒假时到点即 fail（不等满 max_retries）。"""
    _setup()
    _REACHED.clear()
    _, elapsed, t = _run(_build_seq_check(has_cond=True, retry=True, max_retries=100000,
                                          poll_interval_ms=10, timeout_ms=100),
                         cond_key="src.result", cond_val=False, wait_s=3.0)
    print(f"  总超时100ms: 耗时 {elapsed*1000:.1f}ms, 到达={sorted(_REACHED)}")
    assert not t.is_alive(), "timeout_ms 未生效（仍在等待）"
    assert "21" in _REACHED, "超时后应走 fail 分支"
    assert elapsed < 1.0, f"超时 100ms 但实际耗时 {elapsed*1000:.0f}ms，timeout 未生效"


# ==================== M1（S-A 档）：结构化阶段 ====================

def _build_sm_stages(stages, has_cond=True, fail_state="", stage_timeout_ms=0,
                     poll_interval_ms=5, done_target="20"):
    """构造带结构化 stages 参数的状态机（其余同 _build_state_machine）。"""
    g = ExecGraph()
    g.nodes["10"] = ExecNode(
        id="10", type="control/state_machine",
        params={"stages": stages, "fail_state": fail_state,
                "stage_timeout_ms": stage_timeout_ms, "poll_interval_ms": poll_interval_ms},
        position={}, flow_children={"done": [done_target]},
        data_inputs=_cond_input(True, has_cond),
    )
    g.nodes["20"] = ExecNode(id="20", type="test/term", params={}, position={}, flow_children={"next": []})
    g.entry_node_id = "10"
    return g


def _sm_warnings(ctx):
    return [e["message"] for e in ctx.get_errors() if e["type"] == "warning"]


def test_parse_stages_migrates_legacy_string():
    """旧 states 字符串必须迁移成结构化阶段，且各项字段留空（=继承节点级）。"""
    from automation.handlers.control import parse_stages

    st = parse_stages({"states": "待机 → 攻击 → 冷却"})
    assert [s["name"] for s in st] == ["待机", "攻击", "冷却"], st
    for s in st:
        assert s["cond_ref"] == "" and s["timeout_ms"] == 0.0 and s["fail_state"] == "", s
    assert parse_stages({}) == []
    assert parse_stages({"states": "   "}) == []
    assert [s["name"] for s in parse_stages({"states": "A →  B"})] == ["A", "B"]


def test_parse_stages_accepts_list_and_json_string():
    from automation.handlers.control import parse_stages

    st = parse_stages({"stages": [{"name": "A", "timeout_ms": 100, "fail_state": "B"}, "B"]})
    assert [s["name"] for s in st] == ["A", "B"], st
    assert st[0]["timeout_ms"] == 100.0 and st[0]["fail_state"] == "B"

    # 前端可能以 JSON 字符串形式存下来
    st2 = parse_stages({"stages": '[{"name":"X","timeout_ms":5}]'})
    assert [s["name"] for s in st2] == ["X"] and st2[0]["timeout_ms"] == 5.0

    # stages 非空时优先于旧 states
    st3 = parse_stages({"states": "旧1→旧2", "stages": [{"name": "新"}]})
    assert [s["name"] for s in st3] == ["新"]

    # 无名项丢弃，不产生空阶段
    assert parse_stages({"stages": [{"name": "  "}, {"no_name": 1}]}) == []


def test_state_machine_per_stage_timeout_override():
    """阶段级 timeout_ms 生效：节点级为 0 时，两阶段仍能逐级超时推进到 done。"""
    _REACHED.clear()
    g = _build_sm_stages(
        [{"name": "A", "timeout_ms": 25}, {"name": "B", "timeout_ms": 25}],
        stage_timeout_ms=0, poll_interval_ms=5,
    )
    ctx, elapsed, t = _run(g, cond_key="src.result", cond_val=False, wait_s=3.0)
    assert not t.is_alive(), "阶段级 timeout_ms 未生效（仍在等待）"
    assert "20" in _REACHED, "两阶段均超时后应推进到 done"
    msgs = _sm_warnings(ctx)
    assert any("「A」" in m and "超时" in m for m in msgs), msgs
    assert any("「B」" in m and "超时" in m for m in msgs), msgs


def test_state_machine_per_stage_fail_state_skips_stage():
    """阶段级 fail_state 生效：A 判定为假时立刻回退到 C，跳过中间的 B。

    注意语义：配置了 fail_state 的阶段**不等超时**，cond 一为假就回退；
    因此 A 不应产生"超时"告警，B 根本不该被触达。
    """
    _REACHED.clear()
    g = _build_sm_stages(
        [{"name": "A", "timeout_ms": 25, "fail_state": "C"},
         {"name": "B"},
         {"name": "C", "timeout_ms": 25}],
        stage_timeout_ms=0, poll_interval_ms=5,
    )
    ctx, elapsed, t = _run(g, cond_key="src.result", cond_val=False, wait_s=3.0)
    assert not t.is_alive(), "阶段级 fail_state 未生效（卡住）"
    assert "20" in _REACHED, "A→C 后 C 超时前进，应到达 done"
    msgs = _sm_warnings(ctx)
    assert not any("「A」" in m and "超时" in m for m in msgs), f"A 应立刻回退而不是超时: {msgs}"
    assert any("「C」" in m and "超时" in m for m in msgs), msgs
    assert not any("「B」" in m for m in msgs), f"B 阶段应被跳过，却出现: {msgs}"


def test_state_machine_stage_level_beats_node_level():
    """阶段级配置优先于节点级：节点级 5000ms 不该压过阶段级 25ms。"""
    _REACHED.clear()
    g = _build_sm_stages([{"name": "A", "timeout_ms": 25}],
                         stage_timeout_ms=5000, poll_interval_ms=5)
    ctx, elapsed, t = _run(g, cond_key="src.result", cond_val=False, wait_s=3.0)
    assert not t.is_alive(), "阶段级 25ms 未压过节点级 5000ms"
    assert elapsed < 1.0, f"耗时 {elapsed*1000:.0f}ms，节点级超时疑似压过了阶段级"
    assert "20" in _REACHED


def test_state_machine_legacy_states_behavior_unchanged():
    """迁移路径：只给旧 states 字符串时行为与改造前一致（cond 恒真依次走完）。"""
    _REACHED.clear()
    g = _build_state_machine("A→B→C", has_cond=True)
    _, _, t = _run(g, cond_key="src.result", cond_val=True, wait_s=3.0)
    assert not t.is_alive() and "20" in _REACHED, "旧格式迁移后行为发生变化"


# ==================== M3（S-B 档）：每阶段独立条件 / 状态输出 / 迁移日志 ====================

def _build_sm_multicond(stages, ports, poll_interval_ms=5, done_target="20"):
    """ports: {"cond1": ("src节点id", "端口"), ...} → 映射到 check_results 的 key。"""
    data_inputs = {}
    for pname, src in ports.items():
        data_inputs[pname] = [{"source_node_id": src[0], "source_port": src[1]}]
    g = ExecGraph()
    g.nodes["10"] = ExecNode(
        id="10", type="control/state_machine",
        params={"stages": stages, "poll_interval_ms": poll_interval_ms},
        position={}, flow_children={"done": [done_target]}, data_inputs=data_inputs,
    )
    g.nodes["20"] = ExecNode(id="20", type="test/term", params={}, position={}, flow_children={"next": []})
    g.entry_node_id = "10"
    return g


def _start(graph, preset=None):
    """启动但不等待——便于观察"卡住时"的中间状态。"""
    stop = threading.Event()
    ctx = ExecContext(graph, stop)
    ctx.node_retry_count = 0
    ctx.node_retry_delay_ms = 0
    for k, v in (preset or {}).items():
        ctx.check_results[k] = v
    t = threading.Thread(target=_drive_with_goto_trampoline, args=(graph.entry_node_id, ctx))
    t.daemon = True
    t.start()
    return ctx, t


def _infos(ctx):
    return [e["message"] for e in ctx.get_errors() if e["type"] == "info"]


def test_state_machine_per_stage_condition_routing():
    """★ M3 核心：每个阶段读**自己**的条件端口，A 阶段的判定不受 cond2 影响。"""
    _REACHED.clear()
    stages = [{"name": "A", "cond_ref": "cond1"}, {"name": "B", "cond_ref": "cond2"}]
    g = _build_sm_multicond(stages, {
        "cond1": ("s1", "result"),
        "cond2": ("s2", "result"),
    })
    # cond1 假、cond2 真 → 必须卡在 A（若实现读错端口，会立刻推进到完成）
    ctx, t = _start(g, {"s1.result": False, "s2.result": True})
    t.join(0.4)
    assert t.is_alive(), "A 阶段的条件端口被读错（cond2 为真却推进了）"
    assert "20" not in _REACHED, "cond1 为假却走完了"
    # 现场观察：状态输出必须指向 A
    assert ctx.check_results.get("10.current_stage") == "A", \
        "current_stage 未发布，实际 %r" % ctx.check_results.get("10.current_stage")
    assert ctx.check_results.get("10.stage_index") == "0"

    # 翻转 cond1 → 应当推进到 B 并（cond2 已为真）走完
    ctx.check_results["s1.result"] = True
    t.join(3.0)
    assert not t.is_alive(), "cond1 变真后仍未推进"
    assert "20" in _REACHED, "未走到 done"


def test_state_machine_unknown_cond_ref_falls_back():
    """阶段写错条件端口名 → 回退到 cond 并告警，不炸。"""
    _REACHED.clear()
    stages = [{"name": "A", "cond_ref": "cond99"}]
    g = _build_sm_multicond(stages, {"cond": ("s0", "result")})
    ctx, t = _start(g, {"s0.result": True})
    t.join(3.0)
    assert not t.is_alive() and "20" in _REACHED, "回退到 cond 后应能走完"
    assert any("未知的条件端口" in m for m in _sm_warnings(ctx)), _sm_warnings(ctx)


def test_state_machine_stage_referencing_unconnected_port_is_false():
    """阶段引用的端口没接线 → 条件恒假 + 告警（不能静默当成真）。"""
    _REACHED.clear()
    stages = [{"name": "A", "cond_ref": "cond3"}]
    g = _build_sm_multicond(stages, {"cond": ("s0", "result")})
    ctx, t = _start(g, {"s0.result": True})
    t.join(0.4)
    assert t.is_alive(), "引用了未连接端口却推进了"
    assert any("未连接" in m and "cond3" in m for m in _sm_warnings(ctx)), _sm_warnings(ctx)


def test_state_machine_transition_log():
    """每次状态迁移写一条 info 日志，条数与迁移次数一致。"""
    _REACHED.clear()
    g = _build_sm_multicond(
        [{"name": "A", "cond_ref": "cond1"}, {"name": "B", "cond_ref": "cond1"}],
        {"cond1": ("s1", "result")})
    ctx, t = _start(g, {"s1.result": True})
    t.join(3.0)
    msgs = _infos(ctx)
    assert len(msgs) == 2, "2 个阶段应记录 2 次迁移（A→B、B→完成），实际 %d 条: %s" % (len(msgs), msgs)
    assert "A" in msgs[0] and "B" in msgs[0], msgs[0]
    assert "完成" in msgs[-1], msgs[-1]


def test_state_machine_mixed_cond_and_cond1():
    """阶段留空 = 用节点级 cond；显式写 cond1 = 用 cond1。两者共存互不干扰。"""
    _REACHED.clear()
    stages = [{"name": "A"}, {"name": "B", "cond_ref": "cond1"}]
    g = _build_sm_multicond(stages, {
        "cond": ("s0", "result"),
        "cond1": ("s1", "result"),
    })
    ctx, t = _start(g, {"s0.result": True, "s1.result": True})
    t.join(3.0)
    assert not t.is_alive() and "20" in _REACHED, "混合使用 cond 与 cond1 时未走完"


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
