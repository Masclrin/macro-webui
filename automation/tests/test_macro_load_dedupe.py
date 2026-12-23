# -*- coding: utf-8 -*-
"""宏加载「单次解析 + 多次复用」回归（2026-10-12 改造）。

背景：一次顶层加载里，同一子宏被 import 多次时，原先每次都**完整重来**
（读盘 → JSON 解析 → 递归展开）。宏里同一个组件子宏出现两三次很常见，
日志里表现为同一条 `[宏加载] 导入子宏：…\\火-sz.json` 反复出现、
每次都要重新解析一遍。

改造后：单次顶层加载内按**绝对路径**缓存已展开的结果，重复 import 直接复用。

本测试锁住四条不变式（都带**反向断言**——错误方向也会 FAIL）：

1. **只解析一次**：同一子宏在同一次加载内读盘次数 == 1（>1 即失败）；
2. **展开次数不变**：重复 import 该插几次还插几次（指令条数不能因缓存而变少）；
3. **对象不共享**：复用走的是深拷贝 —— 改其中一个展开点不能影响另一个；
4. **跨次加载不复用**：改文件后再次加载必须读到新内容
   （防止"永久缓存"把 F4 / 按键重载变成读到旧宏）。

运行：`python -m automation.tests.test_macro_load_dedupe`
"""
import json
import os
import sys
import tempfile
from pathlib import Path

from macro_engine import macro_loader as ml
from macro_engine.macro_loader import load_macro_from_file

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


def _write(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def _count_opens(target: Path):
    """临时替换 macro_loader 模块内的 open，统计对 target 的读盘次数。"""
    had_attr = hasattr(ml, "open")
    real_open = getattr(ml, "open", open)
    counter = {"n": 0}
    tgt = os.path.normcase(os.path.abspath(str(target)))

    def counting_open(file, *args, **kwargs):
        try:
            if os.path.normcase(os.path.abspath(str(file))) == tgt:
                counter["n"] += 1
        except Exception:
            pass
        return real_open(file, *args, **kwargs)

    def restore():
        if had_attr:
            ml.open = real_open
        else:
            try:
                del ml.open
            except AttributeError:
                pass

    ml.open = counting_open
    return counter, restore


def test_child_parsed_once_per_load():
    tmp = Path(tempfile.mkdtemp(prefix="ml_dedupe_"))
    child = tmp / "child.json"
    parent = tmp / "parent.json"
    _write(child, [["kd", "w", 50], ["ku", "w", 60]])
    _write(parent, [["import", "child.json"], ["md", "left", 10],
                    ["import", "child.json"], ["loop", 2, [["import", "child.json"]]]])

    counter, restore = _count_opens(child)
    try:
        rows = load_macro_from_file(str(parent))
    finally:
        restore()

    # 1) 只解析一次（模块内读盘次数）
    _check(counter["n"] == 1, f"同一子宏只读盘一次（实得 {counter['n']}）")

    # 2) 展开次数不变：两次 import 各 2 条 + 中间 1 条 + 顶层 loop 1 条 = 6 条
    _check(len(rows) == 6, f"顶层条目数=6（实得 {len(rows)}）")

    # 3a) 两次 import 展开的动作本体一致（下标 0/1 = 第一次，3/4 = 第二次）
    _check(rows[0] == ["kd", "w", 50] and rows[3] == ["kd", "w", 50],
           f"两次 import 展开内容一致（{rows[0]} / {rows[3]}）")

    # 3b) 复用是深拷贝：改一处不影响另一处
    rows[0][2] = 999
    _check(rows[3][2] == 50, f"修改一个展开点不影响另一个（深拷贝生效，实得 {rows[3][2]}）")


def test_no_cross_load_cache():
    tmp = Path(tempfile.mkdtemp(prefix="ml_fresh_"))
    child = tmp / "c.json"
    parent = tmp / "p.json"
    _write(child, [["kd", "a", 10]])
    _write(parent, [["import", "c.json"]])

    first = load_macro_from_file(str(parent))
    _check(first[0][1] == "a", f"首次加载读到 a（实得 {first[0][1]}）")

    # 改文件 → 再次加载必须读到新内容（缓存不能跨次存活）
    _write(child, [["kd", "b", 10]])
    second = load_macro_from_file(str(parent))
    _check(second[0][1] == "b", f"二次加载读到改动后的 b（实得 {second[0][1]}）")


def test_cycle_still_blocked():
    tmp = Path(tempfile.mkdtemp(prefix="ml_cycle_"))
    a = tmp / "a.json"
    b = tmp / "b.json"
    _write(a, [["import", "b.json"]])
    _write(b, [["import", "a.json"], ["kd", "x", 10]])

    rows = load_macro_from_file(str(a))
    # 循环在第 2 次回到 a 时被拦下，不应无限递归、也不应抛异常
    _check(isinstance(rows, list), "循环引用被拦截且返回列表（未死循环/未抛异常）")
    _check(any(isinstance(r, list) and r and r[0] == "kd" for r in rows),
           "循环内的正常动作仍被保留")


if __name__ == "__main__":
    cases = [
        test_child_parsed_once_per_load,
        test_no_cross_load_cache,
        test_cycle_still_blocked,
    ]
    for fn in cases:
        print(f"[{fn.__name__}]")
        try:
            fn()
        except AssertionError as exc:
            FAILED += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
