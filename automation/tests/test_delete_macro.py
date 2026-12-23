# -*- coding: utf-8 -*-
"""delete_macro 回归（2026-12-12 新增）。

背景：`delete_macro` 里曾经写 `paths = [...]`，把模块级的 `core.paths` 遮蔽成局部变量，
于是同一函数里前面的 `path.relative_to(paths.BASE_DIR)` 触发 `UnboundLocalError`；
`except Exception` 又把它吞成 `{ok:false, error:"删除失败"}` → **界面上删不掉任何宏，
但只显示"删除失败"**，没人往这想。拆分切片 2.9 时就带着这个坑（pyflakes 一直报
`local variable 'paths' referenced before assignment`）。

锁住的不变式：
1. 正常删除：文件真的从磁盘消失，返回 ok；
2. 删宏时同步 prune 触发绑定（只剩它 → 该触发键整条移除；还有别的 → 只剔除这一条）；
3. 不存在的宏返回失败且不抛异常；
4. 文件不叫 paths 的替代品：显式断言返回值 detail 里**不含** UnboundLocalError 字样。

运行：`python -m automation.tests.test_delete_macro`
"""
import shutil
import sys
import tempfile
from pathlib import Path

from core import paths
from macro_io.parser_api_files import MacroFileApiCoreMixin

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


class _Executor:
    def __init__(self, bindings):
        self.MACRO_BINDINGS = dict(bindings)
        self.MACRO_RUNTIME_SETTINGS = {}


class _Api(MacroFileApiCoreMixin):
    """最小宿主：实现 delete_macro 依赖的钩子。"""

    def __init__(self, bindings):
        self.executor = _Executor(bindings)
        self.refreshed = []

    def _ok(self, **kw):
        return {"ok": True, **kw}

    def _fail(self, error, detail=""):
        return {"ok": False, "error": error, "detail": detail}

    def _normalize_binding_paths(self, value):
        return list(value or [])

    def _invalidate_binding_cache(self, trigger):
        self.refreshed.append(("invalidate", trigger))

    def _refresh_binding_cache(self, trigger, reason=""):
        self.refreshed.append(("refresh", trigger))

    def _persist_param_config(self):
        pass


def _make_tree(tmp):
    (tmp / "宏").mkdir(parents=True, exist_ok=True)
    for name in ("x.json", "y.json"):
        (tmp / "宏" / name).write_text("[[]]", encoding="utf-8")


def test_delete_removes_file():
    print("[test_delete_removes_file]")
    api = _Api({"F1": ["宏/x.json"]})
    old_base, old_root = paths.BASE_DIR, paths.MACRO_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="delmacro_")).resolve()
    try:
        paths.BASE_DIR = tmp
        paths.MACRO_ROOT = tmp / "宏"
        _make_tree(tmp)
        ret = api.delete_macro("宏/x.json")
        _check(ret.get("ok") is True, f"删除成功（实得 {ret}）")
        _check(not (tmp / "宏" / "x.json").exists(), "文件已从磁盘消失")
        _check((tmp / "宏" / "y.json").exists(), "旁边的宏没被误删")
        _check("UnboundLocalError" not in str(ret.get("detail", "")),
               f"没有 paths 遮蔽导致的 UnboundLocalError（实得 {ret.get('detail')}）")
    finally:
        paths.BASE_DIR, paths.MACRO_ROOT = old_base, old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_prunes_bindings():
    print("[test_delete_prunes_bindings]")
    api = _Api({"F1": ["宏/x.json", "宏/y.json"], "F2": ["宏/x.json"]})
    old_base, old_root = paths.BASE_DIR, paths.MACRO_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="delmacro_")).resolve()
    try:
        paths.BASE_DIR = tmp
        paths.MACRO_ROOT = tmp / "宏"
        _make_tree(tmp)
        ret = api.delete_macro("宏/x.json")
        _check(ret.get("ok") is True, f"删除成功（实得 {ret}）")
        _check(api.executor.MACRO_BINDINGS.get("F1") == ["宏/y.json"],
               f"F1 只剔除被删的那条（实得 {api.executor.MACRO_BINDINGS.get('F1')}）")
        _check("F2" not in api.executor.MACRO_BINDINGS,
               f"F2 只绑被删的宏 → 整条触发移除（实得 {api.executor.MACRO_BINDINGS}）")
        _check(("invalidate", "F2") in api.refreshed and ("refresh", "F1") in api.refreshed,
               f"缓存随之失效/刷新（实得 {api.refreshed}）")
    finally:
        paths.BASE_DIR, paths.MACRO_ROOT = old_base, old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_delete_missing_file():
    print("[test_delete_missing_file]")
    old_base, old_root = paths.BASE_DIR, paths.MACRO_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="delmacro_")).resolve()
    try:
        paths.BASE_DIR = tmp
        paths.MACRO_ROOT = tmp / "宏"
        (tmp / "宏").mkdir()
        ret = _Api({}).delete_macro("宏/nope.json")
        _check(ret.get("ok") is False and "不存在" in str(ret.get("error")),
               f"不存在的宏正常报错（实得 {ret}）")
    finally:
        paths.BASE_DIR, paths.MACRO_ROOT = old_base, old_root
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for fn in (test_delete_removes_file,
               test_delete_prunes_bindings,
               test_delete_missing_file):
        print(f"[{fn.__name__}]")
        fn()
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
