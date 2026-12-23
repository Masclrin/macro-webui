"""engine 门面拆分契约回归（2026-10-13 拆分配套测试）。

`automation/engine.py` 已拆为门面 + `automation/runtime/*` 实现模块，
本文件锁定三件事：

  1. **重导出契约**：全仓（automation / bridge / core / webui_app）里所有
     `from automation.engine import X` 的 X 必须都能从门面拿到
     ——自动扫描源码提取，列清单不靠手写，新增导入方漏重导出会立刻红。
  2. **门面是纯重导出**：门面自身不得定义任何函数/类（只有 import 语句）。
  3. **每个拆分模块 < 800 行**（项目上帝文件阈值）。

运行： python -m automation.tests.test_engine_facade
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # automation/tests/x.py → 仓库根
FACADE = ROOT / "automation" / "engine.py"
RUNTIME = ROOT / "automation" / "runtime"

# 扫描这些目录下的 .py，收集对 automation.engine 的导入
SCAN_DIRS = ["automation", "bridge", "core"]
SCAN_FILES = ["webui_app.py", "lite/lite_bridge.py"]

MAX_MODULE_LINES = 800


def _iter_py():
    for d in SCAN_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for p in base.rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            yield p
    for rel in SCAN_FILES:
        p = ROOT / rel
        if p.is_file():
            yield p


def _imported_engine_names():
    """收集全仓 `from automation.engine import X, Y`（含多行括号导入）的全部 X。"""
    names = set()
    for p in _iter_py():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "automation.engine":
                for alias in node.names:
                    if alias.name != "*":
                        names.add(alias.name)
    return names


def test_facade_reexports_every_imported_name():
    """全仓用到的每一个名字都必须能从门面拿到（含 Starlette 式多行导入）。"""
    import automation.engine as E
    used = _imported_engine_names()
    print(f"  全仓对 automation.engine 的导入名：{len(used)} 个")
    missing = sorted(n for n in used if not hasattr(E, n))
    assert used, "没扫到任何 `from automation.engine import ...`（扫描逻辑可能坏了）"
    assert not missing, f"门面缺少重导出：{missing}"


def test_facade_is_pure_reexport():
    """门面自身不得定义函数/类——只有 import（拆分后它只是个转发壳）。"""
    tree = ast.parse(FACADE.read_text(encoding="utf-8"))
    defs = [n.name for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    print(f"  门面自身定义：{defs or '无'}；门面 {len(FACADE.read_text(encoding='utf-8').splitlines())} 行")
    assert not defs, f"门面里不应有函数/类定义：{defs}"


def test_runtime_modules_under_threshold():
    """拆分出的每个 runtime 模块都必须低于项目上帝文件阈值 800 行。"""
    mods = sorted(p for p in RUNTIME.glob("*.py"))
    assert mods, "automation/runtime 下没有任何模块"
    over = []
    for p in mods:
        n = len(p.read_text(encoding="utf-8").splitlines())
        print(f"  runtime/{p.name}: {n} 行")
        if n >= MAX_MODULE_LINES:
            over.append(f"{p.name}={n}")
    assert not over, f"以下模块仍 ≥{MAX_MODULE_LINES} 行：{over}"


def test_core_namespace_reaches_handlers():
    """handler 真正依赖的核心名字逐个可从门面导入并可用。"""
    from automation.engine import (
        ExecContext, BranchContext, Scope, TaskPool, AsyncTask, NodeLogger, BusinessException,
        _resolve_value, _execute_flow, _execute_node, _execute_flow_guarded,
        _drive_with_goto_trampoline, _GotoSignal, execute_graph,
        _collect_flow_descendants, _reset_body_nodes, _cancel_child_scopes,
        _get_pause_event, _get_hwnd, _do_click, _interpolated_move, _predefine_const_nodes,
    )
    for obj in (ExecContext, BranchContext, Scope, TaskPool, AsyncTask, NodeLogger,
                BusinessException, _drive_with_goto_trampoline, execute_graph):
        assert obj is not None
    assert callable(_resolve_value) and callable(_execute_flow) and callable(_execute_node)
    assert issubclass(BusinessException, Exception)
    print("  核心名字导入可用")


def test_resolve_value_works_through_facade():
    """门面拿到的 _resolve_value 真的能用（变量内插）。"""
    from automation.engine import _resolve_value

    class _Ctx:
        def safe_get_variable(self, name, default=None):
            return {"n": 42}.get(name, default)
        check_results = {}
        graph = type("G", (), {"nodes": {}})()

    got = _resolve_value("a${n}b", _Ctx())
    print(f"  _resolve_value('a${{n}}b') = {got!r}")
    assert got == "a42b", f"变量内插结果 {got!r} != 'a42b'"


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
