# -*- coding: utf-8 -*-
"""空文件夹进树回归（2026-12-12 新增）。

背景：`build_macro_tree` 只用**宏文件**路径反推目录，因此"新建后还没放宏"的
空文件夹根本不在树里 —— 用户建完就找不到它，也无法把它选成粘贴/移动目标。

锁住的不变式：
1. `attach_empty_folders` 把空目录补进树，已有节点不重复、嵌套逐级补齐、同级按名排序；
2. `list_macro_tree()` 真实走盘时能返回空文件夹（files/folders 均为空）；
3. 带关键字搜索**不补**空文件夹（否则搜索结果被无关空目录搅乱）；
4. 隐藏/临时目录（`.`、`__` 开头）不进树；
5. `build_macro_tree` 自身行为不变（拆分等价校验工具依赖它的逐字节稳定性）。

运行：`python -m automation.tests.test_empty_folder_tree`
"""
import shutil
import sys
import tempfile
from pathlib import Path

from core import paths
from macro_io import parser as P
from macro_io.tree import attach_empty_folders, build_macro_tree


FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


class _Api(P.MacroFileApiMixin):
    """最小宿主：只实现 Mixin 依赖的 _ok/_fail。"""

    def _ok(self, **kw):
        return {"ok": True, **kw}

    def _fail(self, error, detail=""):
        return {"ok": False, "error": error, "detail": detail}


def _folder_names(tree):
    return [f["name"] for f in tree.get("folders") or []]


def _find_folder(tree, name):
    for folder in tree.get("folders") or []:
        if folder["name"] == name:
            return folder
        hit = _find_folder(folder, name)
        if hit:
            return hit
    return None


def test_attach_basic():
    print("[test_attach_basic]")
    items = [{"path": "宏/有宏/a.json", "name": "a.json"}]
    tree = build_macro_tree(items)
    _check("空A" not in str(tree), "build_macro_tree 本身不含空目录（行为未变）")

    attach_empty_folders(tree, ["宏/空A"])
    empty = _find_folder(tree, "空A")
    _check(empty is not None, "空文件夹被补进树")
    _check(empty and empty["path"] == "宏/空A", f"路径正确（实得 {empty and empty['path']}）")
    _check(empty and empty["files"] == [] and empty["folders"] == [], "空文件夹确实没有任何子节点")

    # 幂等：重复调用不产生重复节点
    attach_empty_folders(tree, ["宏/空A"])
    names = _folder_names(_find_folder(tree, "宏"))
    _check(names.count("空A") == 1, f"重复补不会产生同名节点（实得 {names}）")


def test_attach_nested_and_sort():
    print("[test_attach_nested_and_sort]")
    tree = build_macro_tree([{"path": "宏/a.json", "name": "a.json"}])
    # 中间层级不存在的深层空目录，要逐级补齐
    attach_empty_folders(tree, ["宏/外层/内层/再内层", "宏/AAA"])
    deep = _find_folder(tree, "再内层")
    _check(deep is not None and deep["path"] == "宏/外层/内层/再内层",
           f"深层空目录逐级补齐（实得 {deep and deep['path']}）")
    names = _folder_names(_find_folder(tree, "宏"))
    _check(names == sorted(names), f"同级按名称排序（实得 {names}）")


def test_list_macro_tree_with_real_disk():
    print("[test_list_macro_tree_with_real_disk]")
    old_base, old_root = paths.BASE_DIR, paths.MACRO_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="emptyfolder_")).resolve()
    try:
        paths.BASE_DIR = tmp
        paths.MACRO_ROOT = tmp / "宏"
        (tmp / "宏" / "有宏").mkdir(parents=True)
        (tmp / "宏" / "有宏" / "a.json").write_text("[]", encoding="utf-8")
        (tmp / "宏" / "空A").mkdir()
        (tmp / "宏" / "空A" / "空B").mkdir()
        (tmp / "宏" / ".hidden").mkdir()
        (tmp / "宏" / "__tmp").mkdir()

        api = _Api()
        ret = api.list_macro_tree("")
        _check(ret.get("ok") is True, "list_macro_tree 正常返回")
        tree = ret.get("tree") or {}

        _check(_find_folder(tree, "空A") is not None, "盘上的空文件夹出现在树里")
        inner = _find_folder(tree, "空B")
        _check(inner is not None and inner["path"] == "宏/空A/空B",
               f"空文件夹里的空子文件夹也在（实得 {inner and inner['path']}）")
        _check(_find_folder(tree, ".hidden") is None, "隐藏目录不进树")
        _check(_find_folder(tree, "__tmp") is None, "下划线临时目录不进树")
        _check(len(_find_folder(tree, "有宏")["files"]) == 1, "有宏的文件夹文件不受影响")

        ret_q = api.list_macro_tree("a.json")
        _check(ret_q.get("ok") is True and _find_folder(ret_q.get("tree") or {}, "空A") is None,
               "带关键字搜索时不补空文件夹")
    finally:
        paths.BASE_DIR = old_base
        paths.MACRO_ROOT = old_root
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for fn in (test_attach_basic,
               test_attach_nested_and_sort,
               test_list_macro_tree_with_real_disk):
        print(f"[{fn.__name__}]")
        fn()
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
