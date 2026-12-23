# -*- coding: utf-8 -*-
"""编译时序回归 —— 为拆分执行内核（切片 6）提供安全网。

**为什么需要这个文件**
`docs/规范/开发标准与决策约定.md` 第二节要求：涉及执行内核的改动"必须先有回归再动手"。
而在此之前，`compile_macro`（约 190 行）与它的产物形态**几乎没有测试覆盖**
（`test_ext_and_raw_rows` 只覆盖 ext 分支与零延时不变式）。
后果会是"静默劣化"：拆分后宏的时序/展开/合并没有变化看不出来，只有玩家手感变差才发现。

**本文件怎么当安全网**
把当前**已实测确认**的编译产物固化成"黄金签名"：每条动作压成
`[是否可调用, 延迟(秒), 种类标签]`。任何重构只要改变了时序或展开结果，签名就会不等 → 立刻红。

注意：只断言"编译产物"，**不执行任何按键**（`compile_macro` 是纯函数，安全）。
`execute_macro_once` 会真的发送输入，不适合在单测里跑，因此其安全性依赖
`compile_to_timeline` 的产物断言（见 `test_compile_to_timeline_requires_standby`）。

运行： python -m automation.tests.test_compiler_timing
"""
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _load_framework():
    """以 importlib 加载 宏执行框架3.2.py（文件名含点号与非 ASCII，无法常规 import）。"""
    p = _ROOT / "宏执行框架3.2.py"
    spec = importlib.util.spec_from_file_location("macro_framework_timing_test", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["macro_framework_timing_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def _sig(compiled):
    """把编译产物压成可断言的签名：(可调用? , 延迟秒, 种类标签)。"""
    out = []
    for it in compiled:
        func = it[0]
        delay = round(float(it[1]), 4)
        kind = it[2] if len(it) > 2 and isinstance(it[2], str) else ""
        out.append(["C" if callable(func) else "-", delay, kind])
    return out


# 黄金签名：2026-10-11 实测确认后固化。重构后必须逐字一致。
GOLDEN = {
    "simple": (
        [["kd", "a", 50], ["ku", "a", 0]],
        [["C", 0.05, "kd"], ["C", 0.0, "ku"]],
    ),
    "wait": (
        [["wait", 100], ["kd", "b", 10]],
        [["-", 0.1, "wait"], ["C", 0.01, "kd"]],
    ),
    "loop3": (
        [["loop", 3, [["kd", "c", 10], ["ku", "c", 0]]]],
        [["C", 0.01, "kd"], ["C", 0.0, "ku"],
         ["C", 0.01, "kd"], ["C", 0.0, "ku"],
         ["C", 0.01, "kd"], ["C", 0.0, "ku"]],
    ),
    "nested_loop": (
        [["loop", 2, [["loop", 2, [["kd", "d", 5]]], ["ku", "d", 0]]]],
        [["C", 0.005, "kd"], ["C", 0.005, "kd"], ["C", 0.0, "ku"],
         ["C", 0.005, "kd"], ["C", 0.005, "kd"], ["C", 0.0, "ku"]],
    ),
    "move_scroll": (
        [["move_to", 800, 600, 30], ["scroll", -3, 20]],
        [["C", 0.01, "move_to"], ["C", 0.01, "move_to"], ["C", 0.01, "move_to"],
         ["C", 0.0, "scroll"]],
    ),
    "batchable": (
        [["kd", "e", 0], ["kd", "f", 0], ["kd", "g", 0], ["ku", "e", 0]],
        [["C", 0.0, "kd"], ["C", 0.0, "kd"], ["C", 0.0, "kd"], ["C", 0.0, "ku"]],
    ),
    "ext": (
        [["ext", "ext.echo", "hi"], ["kd", "h", 10]],
        [["C", 0.0, "ext"], ["C", 0.01, "kd"]],
    ),
}


def test_golden_compile_signatures():
    """编译产物签名必须与固化基线逐字一致（时序/展开/种类的总闸）。"""
    mod = _load_framework()
    for name, (script, expected) in GOLDEN.items():
        got = _sig(mod.compile_macro(script))
        assert got == expected, "%s 签名变化:\n  期望 %s\n  实际 %s" % (
            name, json.dumps(expected), json.dumps(got))


def test_empty_and_falsy_script():
    mod = _load_framework()
    assert mod.compile_macro([]) == []
    assert mod.compile_macro(None) == []


def test_ext_delay_is_always_zero():
    """★ ext 冻结期不变式：插入任意条 ext 都不位移核心动作时间线。

    断言方式：在同一段宏里插入不同数量的 ext，核心动作的 (延迟, 种类) 序列必须不变。
    """
    mod = _load_framework()
    core = [["kd", "z", 30], ["ku", "z", 0]]
    base = _sig(mod.compile_macro(core))
    for n in (1, 3, 5):
        with_ext = [["ext", "ext.echo", "x"]] * n + core
        got = [x for x in _sig(mod.compile_macro(with_ext)) if x[2] != "ext"]
        assert got == base, "插入 %d 条 ext 后核心时间线被位移：%s" % (n, got)


def test_move_to_expands_to_fixed_steps():
    """move_to 会插值成固定步数——步数变化会直接改变手感，必须锁住。"""
    mod = _load_framework()
    steps = [x for x in _sig(mod.compile_macro([["move_to", 0, 0, 30]]))
             if x[2] == "move_to"]
    assert len(steps) == 3, "move_to 插值步数由 3 变为 %d" % len(steps)


def test_max_actions_guard_raises():
    """超过 MAX_COMPILED_ACTIONS 必须抛 ValueError，而不是静默截断。"""
    mod = _load_framework()
    saved = mod.MAX_COMPILED_ACTIONS
    try:
        mod.MAX_COMPILED_ACTIONS = 5
        try:
            mod.compile_macro([["loop", 100, [["kd", "q", 1]]]])
        except ValueError as exc:
            assert "超过上限" in str(exc), str(exc)
        else:
            raise AssertionError("超限未抛 ValueError（静默截断会更危险）")
    finally:
        mod.MAX_COMPILED_ACTIONS = saved


def test_recursive_import_flatten_order_and_timing():
    """递归 import 的展平顺序与延迟必须正确（这是拆分最容易搬错的地方）。"""
    mod = _load_framework()
    tmp = Path(tempfile.mkdtemp(prefix="macro_import_regress_"))
    sub = tmp / "sub.json"
    main = tmp / "main.json"
    sub.write_text(json.dumps([["kd", "b", 20], ["ku", "b", 0]]), encoding="utf-8")
    main.write_text(json.dumps([["kd", "a", 50], ["import", "sub.json"], ["ku", "a", 0]]),
                    encoding="utf-8")

    rows = mod.load_macro_from_file(str(main))
    assert len(rows) == 4, "展平后应有 4 条动作，实际 %d: %s" % (len(rows), rows)
    assert [r[0] for r in rows] == ["kd", "kd", "ku", "ku"], rows

    got = _sig(mod.compile_macro(rows))
    expected = [["C", 0.05, "kd"], ["C", 0.02, "kd"], ["C", 0.0, "ku"], ["C", 0.0, "ku"]]
    assert got == expected, "递归 import 后时序变化:\n  期望 %s\n  实际 %s" % (expected, got)


def test_compile_to_timeline_requires_standby():
    """记录 compile_to_timeline 的前置条件：未初始化 standby 引擎时应明确报错。

    这条不是"功能断言"，而是把**已知前置条件**写成可执行文档——
    将来若有人改成静默返回空时间线（会导致宏不动），这里会红。
    """
    mod = _load_framework()
    mod._standby_engine_module = False      # 强制视为不可用
    try:
        mod.compile_to_timeline(mod.compile_macro([["kd", "a", 10]]), mode="normal")
    except RuntimeError as exc:
        assert "standby" in str(exc).lower(), str(exc)
    else:
        raise AssertionError("standby 不可用时 compile_to_timeline 应抛 RuntimeError")


def test_module_line_count_baseline():
    """记录执行器当前规模，便于拆分进度可视化（非功能断言，不会误伤重构）。"""
    n = len((_ROOT / "宏执行框架3.2.py").read_text(encoding="utf-8").splitlines())
    print("  [信息] 宏执行框架3.2.py 当前 %d 行" % n)
    assert n > 0


def main():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except AssertionError as exc:
            failed += 1
            print("  FAIL  %s\n        %s" % (t.__name__, exc))
        except Exception as exc:  # noqa: BLE001
            failed += 1
            import traceback
            traceback.print_exc()
            print("  ERROR %s: %s" % (t.__name__, exc))
    if failed:
        print("\n失败 %d / %d" % (failed, len(tests)))
        sys.exit(1)
    print("\n全部通过（%d 项）" % len(tests))


if __name__ == "__main__":
    main()
