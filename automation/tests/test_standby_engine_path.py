# -*- coding: utf-8 -*-
"""standby C 扩展探测路径回归（engine/ 部署形态 vs import 可达性）。

背景：`docs/设计/standby引擎工业级精度执行方案.md》规定产物部署在
`engine/_standby_engine.*.pyd`，探测代码是 plain `import _standby_engine`。
但**全仓没有任何地方把 engine/ 插入 sys.path**（只有仓库根）——
即便正确编译并 --inplace，plain import 也找不到产物，只会打印
"No module named '_standby_engine'"，分不清「没编译」与「为别的 Python
版本编译过」（cp313 的 pyd 对 3.14 解释器不可见，报错同样是裸名）。

本测试锁两件事：
  1. 探测时必须把 engine/ 补进 sys.path（幂等），让 inplace 产物可被导入；
  2. 不可用时的日志必须带**当前解释器 ABI 标签 + 构建命令**（可操作，
     而不是一条分不清原因的裸 ModuleNotFoundError）。

运行： python -m automation.tests.test_standby_engine_path
"""
import builtins
import contextlib
import importlib.util
import io
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_ENGINE_DIR = _ROOT / "engine"


def _load_framework():
    """以 importlib 加载 宏执行框架3.2.py（文件名含点号与非 ASCII，无法常规 import）。"""
    p = _ROOT / "宏执行框架3.2.py"
    spec = importlib.util.spec_from_file_location("macro_framework_standby_test", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["macro_framework_standby_test"] = mod
    spec.loader.exec_module(mod)
    return mod


class _probe_ctx:
    """强制探测走「扩展不可用」分支的上下文：patch __import__ + 捕获 stdout。

    不依赖机器上有没有 pyd——有真产物的机器上也能确定性地走到 except 分支。
    """

    def __enter__(self):
        self._real = builtins.__import__
        self.buf = io.StringIO()

        def _fake(name, *a, **k):
            if name == "_standby_engine":
                raise ImportError("No module named '_standby_engine'（测试强制）")
            return self._real(name, *a, **k)

        builtins.__import__ = _fake
        self._stdout = contextlib.redirect_stdout(self.buf)
        self._stdout.__enter__()
        return self

    def __exit__(self, *exc):
        self._stdout.__exit__(*exc)
        builtins.__import__ = self._real
        return False

    @property
    def out(self):
        return self.buf.getvalue()


def test_probe_adds_engine_dir_to_syspath():
    """探测时必须把 engine/ 补进 sys.path（inplace 产物否则永远 import 不到）。"""
    mod = _load_framework()
    engine_dir = str(_ENGINE_DIR)
    saved_module = mod._standby_engine_module
    saved_path = list(sys.path)
    try:
        sys.path[:] = [p for p in sys.path
                       if os.path.abspath(p) != os.path.abspath(engine_dir)]
        mod._standby_engine_module = None
        with _probe_ctx():
            ok = mod._standby_available()
        assert ok is False
        on_path = [p for p in sys.path if os.path.abspath(p) == os.path.abspath(engine_dir)]
        assert on_path, "engine/ 未加入 sys.path——按设计文档部署的 pyd 将无法导入"
    finally:
        sys.path[:] = saved_path
        mod._standby_engine_module = saved_module
    print("  OK 探测时 engine/ 已补进 sys.path")


def test_unavailable_message_is_actionable():
    """不可用时的日志必须带当前解释器 ABI 标签与构建命令（可操作）。"""
    mod = _load_framework()
    saved_module = mod._standby_engine_module
    try:
        mod._standby_engine_module = None
        with _probe_ctx() as pc:
            mod._standby_available()
        out = pc.out
        tag = f"cp{sys.version_info.major}{sys.version_info.minor}-win_amd64"
        assert tag in out, f"日志缺少当前解释器 ABI 标签 {tag}: {out!r}"
        assert "setup_standby.py" in out, f"日志缺少构建脚本指引: {out!r}"
        assert "build_ext --inplace" in out, f"日志缺少构建命令: {out!r}"
        assert "回退到 Python 路径" in out, f"日志丢失原有降级说明: {out!r}"
    finally:
        mod._standby_engine_module = saved_module
    print(f"  OK 不可用日志含 ABI 标签 {tag} 与构建命令")


def test_probe_is_cached_and_silent():
    """幂等：已判定不可用后不重复探测、不重复打印。"""
    mod = _load_framework()
    saved_module = mod._standby_engine_module
    try:
        mod._standby_engine_module = False
        with _probe_ctx() as pc:
            assert mod._standby_available() is False
            assert mod._standby_available() is False
        assert pc.out == "", f"缓存命中后仍有输出: {pc.out!r}"
    finally:
        mod._standby_engine_module = saved_module
    print("  OK 探测结果缓存，命中不重复打印")


if __name__ == "__main__":
    _tests = [
        test_probe_adds_engine_dir_to_syspath,
        test_unavailable_message_is_actionable,
        test_probe_is_cached_and_silent,
    ]
    failed = 0
    for fn in _tests:
        try:
            print(f"[{fn.__name__}]")
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {exc}")
        except Exception as exc:
            failed += 1
            print(f"  ERROR: {type(exc).__name__}: {exc}")
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    raise SystemExit(1 if failed else 0)
