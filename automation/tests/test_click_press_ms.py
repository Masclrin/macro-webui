# -*- coding: utf-8 -*-
"""T3-5b：鼠标点击「按下-抬起间隔」可配回归。

背景：旧实现 click/dblclick 硬编码 precise_sleep(0.01)（10ms），部分程序
（尤其游戏/高帧率渲染）能识别出这 10ms 的机械间隔。T3-5b 将其改为可配：
全局 bridge.CLICK_PRESS_MS（默认 1ms，经 graph.settings["click_press_ms"]
注入 ctx.click_press_ms），节点级 press_ms 可覆盖（-1=跟随全局）。

锁定行为：
  1. _do_click：press_ms=None 跟随 ctx.click_press_ms；节点级显式值覆盖全局；
     非法值回退 1ms；0=立即抬起；long_press/press/release 不受影响；
  2. _handle_mouse_click：节点参数 press_ms<0（默认-1）=跟随全局，>=0 覆盖；
     空串等非法值按 -1 处理；
  3. execute_graph：ctx.click_press_ms 来自 graph.settings["click_press_ms"]，
     缺省 1ms。

运行： python -m automation.tests.test_click_press_ms
"""
import sys
import threading

import automation.runtime.input_sim as input_sim
from automation.compiler import ExecGraph, ExecNode
from automation.engine import ExecContext
from automation.handlers.action import _handle_mouse_click
from automation.handlers import NODE_HANDLERS, register_all_handlers
from automation.nodes.action import register as register_action_nodes
from automation.registry import PluginRegistry
from automation.runtime.scheduler import execute_graph

_SLEEPS = []
_EVENTS = []
_LOCK = threading.Lock()


def _fake_sleep(seconds, stop_event=None, pause_event=None):
    with _LOCK:
        _SLEEPS.append(seconds)


def _fake_click_sendinput(left=False, up=False):
    with _LOCK:
        _EVENTS.append(("up" if up else "down", left))


def _noop_handler(node, ctx):
    pass


def _patch():
    """替换键鼠底层与精确睡眠，记录调用序列。"""
    _SLEEPS.clear()
    _EVENTS.clear()
    input_sim.precise_sleep = _fake_sleep
    input_sim.send_click_sendinput = _fake_click_sendinput
    register_all_handlers()
    if PluginRegistry.get_node("action/mouse_click") is None:
        register_action_nodes(PluginRegistry)
    NODE_HANDLERS["noop"] = _noop_handler
    if PluginRegistry.get_node("test/noop") is None:
        PluginRegistry.register_node({
            "type": "test/noop",
            "category": "test",
            "display_name": "noop",
            "color": "#888",
            "inputs": [{"name": "in", "type": "flow"}],
            "outputs": [{"name": "next", "type": "flow"}],
            "params_schema": {},
            "handler": "noop",
        })


def _sleeps():
    with _LOCK:
        return list(_SLEEPS)


def _events():
    with _LOCK:
        return list(_EVENTS)


def _mk_ctx(click_press_ms=1):
    stop = threading.Event()
    ctx = ExecContext(ExecGraph(), stop)
    ctx.click_press_ms = click_press_ms
    return ctx


def _mk_click_node(**params):
    base = {"mode": "current", "button": "left", "click_type": "click",
            "hold_time": 0, "press_ms": -1, "before_delay": 0, "after_delay": 0,
            "move_duration": 0, "store_hwnd_var": ""}
    base.update(params)
    return ExecNode(id="C", type="action/mouse_click", params=base, position={},
                    flow_children={"next": ["E"]})


def test_do_click_follows_ctx_global():
    """press_ms=None（未传）→ 跟随 ctx.click_press_ms。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=5)
    input_sim._do_click("left", "click", 0, ctx.stop_event, ctx)
    assert _sleeps() == [0.005], f"未跟随全局 5ms: {_sleeps()}"
    print(f"  全局 5ms → 睡眠 {[s*1000 for s in _sleeps()]}ms")


def test_do_click_node_override_beats_global():
    """节点级显式 press_ms 覆盖全局。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=5)
    input_sim._do_click("left", "click", 0, ctx.stop_event, ctx, press_ms=20)
    assert _sleeps() == [0.020], f"节点级 20ms 未覆盖全局 5ms: {_sleeps()}"
    print(f"  全局 5ms / 节点 20ms → 睡眠 {[s*1000 for s in _sleeps()]}ms（节点级生效）")


def test_do_click_zero_and_invalid():
    """press_ms=0 立即抬起；非法值回退 1ms；ctx 缺失时默认 1ms。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=5)
    input_sim._do_click("left", "click", 0, ctx.stop_event, ctx, press_ms=0)
    assert _sleeps() == [0.0], f"0ms 未生效: {_sleeps()}"
    _SLEEPS.clear()
    input_sim._do_click("left", "click", 0, ctx.stop_event, ctx, press_ms="abc")
    assert _sleeps() == [0.001], f"非法值未回退 1ms: {_sleeps()}"
    _SLEEPS.clear()
    input_sim._do_click("left", "click", 0, threading.Event())
    assert _sleeps() == [0.001], f"ctx=None 未回退默认 1ms: {_sleeps()}"
    print("  0ms / 非法值 / ctx=None 均正确（0 / 1ms / 1ms）")


def test_do_click_dblclick_double_interval():
    """dblclick：两轮按下-抬起，每轮两次 press_s 睡眠。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=10)
    input_sim._do_click("left", "dblclick", 0, ctx.stop_event, ctx)
    assert _sleeps() == [0.01, 0.01, 0.01, 0.01], f"dblclick 睡眠序列错误: {_sleeps()}"
    assert len(_events()) == 4, f"dblclick 应有 4 次键鼠事件: {_events()}"
    print(f"  dblclick 10ms → 睡眠 {[s*1000 for s in _sleeps()]}ms，事件 {len(_events())} 次")


def test_do_click_other_types_unaffected():
    """press/release 单事件无睡眠；long_press 用 hold_time 而非 press_ms。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=10)
    input_sim._do_click("left", "press", 0, ctx.stop_event, ctx)
    assert _sleeps() == [], f"press 不应有 press_s 睡眠: {_sleeps()}"
    _SLEEPS.clear()
    input_sim._do_click("left", "release", 0, ctx.stop_event, ctx)
    assert _sleeps() == [], f"release 不应有 press_s 睡眠: {_sleeps()}"
    _SLEEPS.clear()
    input_sim._do_click("left", "long_press", 50, ctx.stop_event, ctx, press_ms=99)
    assert _sleeps() == [0.05], f"long_press 应只用 hold_time=50ms: {_sleeps()}"
    print("  press/release 无睡眠；long_press 仅 hold_time=50ms（不受 press_ms 影响）")


def test_handler_default_follows_global():
    """handler：press_ms=-1（默认）→ 跟随 ctx.click_press_ms。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=7)
    _handle_mouse_click(_mk_click_node(press_ms=-1), ctx)
    assert _sleeps() == [0.007], f"默认值未跟随全局 7ms: {_sleeps()}"
    print("  节点 press_ms=-1 → 跟随全局 7ms")


def test_handler_node_override():
    """handler：press_ms>=0 覆盖全局；空串/None 按 -1 处理。"""
    _patch()
    ctx = _mk_ctx(click_press_ms=7)
    _handle_mouse_click(_mk_click_node(press_ms=30), ctx)
    assert _sleeps() == [0.030], f"节点级 30ms 未覆盖: {_sleeps()}"
    _SLEEPS.clear()
    _handle_mouse_click(_mk_click_node(press_ms=""), ctx)
    assert _sleeps() == [0.007], f"空串应按 -1 跟随全局 7ms: {_sleeps()}"
    _SLEEPS.clear()
    _handle_mouse_click(_mk_click_node(press_ms=None), ctx)
    assert _sleeps() == [0.007], f"None 应按 -1 跟随全局 7ms: {_sleeps()}"
    print("  节点 30ms 覆盖全局；空串/None 回落跟随全局")


def test_execute_graph_injects_settings():
    """execute_graph：graph.settings.click_press_ms → ctx.click_press_ms → 实际睡眠。"""
    _patch()
    g = ExecGraph()
    g.nodes["C"] = _mk_click_node(press_ms=-1)
    g.nodes["E"] = ExecNode(id="E", type="test/noop", params={}, position={},
                            flow_children={})
    g.entry_node_id = "C"
    g.settings = {"click_press_ms": 12}
    execute_graph(g, threading.Event())
    assert _sleeps() == [0.012], f"settings 注入失败: {_sleeps()}"
    print("  settings.click_press_ms=12 → 实际睡眠 12ms")

    # 缺省时应为 1ms（bridge.CLICK_PRESS_MS 默认值的镜像）
    _SLEEPS.clear()
    g.settings = {}
    execute_graph(g, threading.Event())
    assert _sleeps() == [0.001], f"缺省值应为 1ms: {_sleeps()}"
    print("  settings 缺省 → 1ms")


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
