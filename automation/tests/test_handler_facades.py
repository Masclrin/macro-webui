# -*- coding: utf-8 -*-
"""handler 拆分契约守护（2026-10-11）。

`automation/handlers/control.py`（1161 行）与 `detection.py`（1142 行）已按职责
拆到同级 `control_*.py` / `detection_*.py`，原文件保留为**门面**（仍是模块，
不是包）——这样 `automation.handlers.control` / `.detection` 这两个模块路径、
`register()`、以及别的模块引用的私有符号全部零变化。

本测试锁住三条不变式，防止后续改动把契约弄坏（而且都是**静默**坏法）：

1. **门面重导出**：`monitor.py` / `preset.py` / `automation/engine.py` 引用的
   那些私有符号，必须仍能从门面导入到；
2. **注册表无冲突**：各 handler 模块注册的键**不得重名**——
   重名会被后注册的静默覆盖，节点行为莫名改变；
3. **注册值可调用**：`NODE_HANDLERS` 的每个值都是函数。

运行：`python -m automation.tests.test_handler_facades`
"""
import importlib
import inspect
import sys

# 门面必须继续提供的符号（调用方依赖）
FACADE_CONTRACT = {
    "automation.handlers.control": [
        # automation/engine.py 用到
        "_clear_script_cache",
        # automation/handlers/__init__.py 用到
        "register",
    ],
    "automation.handlers.detection": [
        # monitor.py 用到
        "_parse_target_color",
        "_invalidate_frame",
        # preset.py 用到
        "do_image_match",
        # automation/handlers/__init__.py 用到
        "register",
    ],
}

# 参与注册的 handler 模块（与 handlers/__init__.py 保持一致）
HANDLER_MODULES = [
    "action", "control", "detection", "variable",
    "preset", "utility", "monitor", "flow",
]


def test_facade_contract():
    for mod_name, names in FACADE_CONTRACT.items():
        mod = importlib.import_module(mod_name)
        missing = [n for n in names if not hasattr(mod, n)]
        assert not missing, f"{mod_name} 门面缺少符号: {missing}"
    print("  OK 门面重导出契约完整")


def test_no_registration_collision():
    """逐个模块单独注册，检测键冲突（冲突=静默覆盖）。"""
    owners = {}
    for name in HANDLER_MODULES:
        mod = importlib.import_module(f"automation.handlers.{name}")
        reg = getattr(mod, "register", None)
        if not callable(reg):
            continue
        mine = {}
        reg(mine)
        for k in mine:
            if k in owners:
                raise AssertionError(f"handler 键 '{k}' 被 {owners[k]} 与 {name} 同时注册（后者会静默覆盖）")
            owners[k] = name
    print(f"  OK {len(owners)} 个 handler 键无冲突（覆盖 {len(HANDLER_MODULES)} 个模块）")


def test_all_handlers_callable():
    from automation.handlers import NODE_HANDLERS, register_all_handlers
    register_all_handlers()
    bad = [k for k, v in NODE_HANDLERS.items() if not callable(v)]
    assert not bad, f"非可调用的 handler: {bad}"
    assert len(NODE_HANDLERS) >= 40, f"handler 数量异常偏少: {len(NODE_HANDLERS)}"
    print(f"  OK {len(NODE_HANDLERS)} 个 handler 全部可调用")


def test_split_modules_exist_and_small():
    """拆分后的模块都应存在，且没有谁又长成上帝文件。"""
    mods = [
        "control_common", "control_conditions", "control_loops",
        "control_call_script", "control_concurrency", "control_branch",
        "detection_common", "detection_color_ocr", "detection_image", "detection_digits",
    ]
    for m in mods:
        mod = importlib.import_module(f"automation.handlers.{m}")
        src = inspect.getsource(mod)
        lines = len(src.splitlines())
        assert lines < 800, f"{m} 超过 800 行（{lines}），应考虑继续拆分"
    print(f"  OK {len(mods)} 个拆分模块均存在且 < 800 行")


if __name__ == "__main__":
    failed = 0
    cases = [test_facade_contract, test_no_registration_collision,
             test_all_handlers_callable, test_split_modules_exist_and_small]
    for fn in cases:
        try:
            print(f"[{fn.__name__}]")
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    sys.exit(1 if failed else 0)
