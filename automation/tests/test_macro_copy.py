# -*- coding: utf-8 -*-
"""「复制宏」命名规则回归（2026-10-12 新增）。

覆盖前端「复制宏」按钮依赖的全部命名约定（后端 `copy_macro`）：

1. 目标目录为空        → 复制到**原目录**；
2. 新文件名为空        → 用「<原名>副本.json」；
3. 新文件名与现有文件同名 → 自动加「副本」并置 adjusted=True 提示；
4. 「副本」也重名      → 继续补数字（_1/_2…），保证不覆盖既有文件；
5. 指定目标目录 + 指定文件名 → 落到该目录并直接用该名字；
6. 源文件不存在        → 明确报错（不静默产出空文件）。

测试把 `core.paths.BASE_DIR` 临时指向一个空目录，**不触碰仓库里的真实宏**。
（2026-10-12 parser.py 拆分后，路径基准改为 core.paths 活引用，打补丁点随之变更；
`macro_io/parser.py` 已只是门面，改它上面的 BASE_DIR 不再影响实现模块。）

运行：`python -m automation.tests.test_macro_copy`
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

from core import paths
from macro_io import parser as P

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


class _Api(P.MacroFileApiMixin):
    """只测文件名/路径逻辑，不需要真执行器。"""
    def _ok(self, **kw):
        return {"ok": True, **kw}

    def _fail(self, error, detail=""):
        return {"ok": False, "error": error, "detail": detail}


def _write(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def _with_tmp_base(fn):
    """把 BASE_DIR 指向一个全新临时目录，跑完即还原。"""
    old_base = paths.BASE_DIR
    old_root = paths.MACRO_ROOT
    # resolve()：临时目录在 Windows 上可能返回 8.3 短路径，而宏路径解析会 resolve，
    # 不统一成同一形态会让 relative_to 报"不在子路径下"。
    tmp = Path(tempfile.mkdtemp(prefix="macopy_")).resolve()
    paths.BASE_DIR = tmp
    paths.MACRO_ROOT = tmp / "宏"
    try:
        return fn(tmp)
    finally:
        paths.BASE_DIR = old_base
        paths.MACRO_ROOT = old_root
        shutil.rmtree(tmp, ignore_errors=True)


def test_copy_same_dir_with_fuuben():
    def run(tmp: Path):
        api = _Api()
        src = tmp / "宏" / "火，组件" / "火-sz.json"
        _write(src, [["kd", "w", 10]])

        ret = api.copy_macro("宏/火，组件/火-sz.json")
        _check(ret.get("ok") is True, f"复制成功（{ret}）")
        _check(ret.get("name") == "火-sz副本.json", f"默认名=火-sz副本.json（实得 {ret.get('name')}）")
        _check(ret.get("path") == "宏/火，组件/火-sz副本.json",
               f"落在原目录（实得 {ret.get('path')}）")
        _check(ret.get("adjusted") is False, "首次复制不触发改名提示")
        _check((tmp / ret["path"]).exists(), "副本文件确实写盘")
        # 副本内容与源一致
        _check(json.loads((tmp / ret["path"]).read_text(encoding="utf-8")) == [["kd", "w", 10]],
               "副本内容与源一致")

    _with_tmp_base(run)


def test_copy_name_conflict_adds_fuuben():
    def run(tmp: Path):
        api = _Api()
        _write(tmp / "宏" / "a.json", [["kd", "a", 1]])
        _write(tmp / "宏" / "b.json", [["kd", "b", 2]])

        # 指定一个已存在的名字 → 自动加「副本」并提示
        ret = api.copy_macro("宏/a.json", "宏", "b.json")
        _check(ret.get("ok") is True, f"复制成功（{ret}）")
        _check(ret.get("adjusted") is True, "同名冲突 → adjusted=True（前端据此提示）")
        _check(ret.get("requested_name") == "b.json", "requested_name 保留用户输入")
        _check(ret.get("name") == "b副本.json", f"改名为 b副本.json（实得 {ret.get('name')}）")
        _check(json.loads((tmp / "宏" / "b.json").read_text(encoding="utf-8")) == [["kd", "b", 2]],
               "原同名文件未被覆盖（仍是 b）")
        _check(json.loads((tmp / "宏" / "b副本.json").read_text(encoding="utf-8")) == [["kd", "a", 1]],
               "副本内容取自源文件 a")

        # 再来一次：b副本.json 也在 → 继续补数字
        ret2 = api.copy_macro("宏/a.json", "宏", "b.json")
        _check(ret2.get("name") in ("b副本_1.json",), f"二次冲突补数字（实得 {ret2.get('name')}）")

    _with_tmp_base(run)


def test_copy_to_target_folder_with_name():
    def run(tmp: Path):
        api = _Api()
        _write(tmp / "宏" / "src.json", [["kd", "x", 1]])

        ret = api.copy_macro("宏/src.json", "宏/目标夹", "新名字")
        _check(ret.get("ok") is True, f"复制成功（{ret}）")
        _check(ret.get("path") == "宏/目标夹/新名字.json",
               f"落到指定目录且自动补 .json（实得 {ret.get('path')}）")
        _check(ret.get("adjusted") is False, "无冲突不加副本")
        _check((tmp / ret["path"]).exists(), "目标目录被自动创建且文件写盘")

    _with_tmp_base(run)


def test_copy_missing_source_fails():
    def run(tmp: Path):
        api = _Api()
        ret = api.copy_macro("宏/不存在.json")
        _check(ret.get("ok") is False, f"源不存在 → 失败（{ret}）")

    _with_tmp_base(run)


def test_copy_method_exposed():
    """桥接面检查：copy_macro 必须挂在 MacroFileApiMixin 上（前端 apiCall 才能调到）。"""
    _check(callable(getattr(P.MacroFileApiMixin, "copy_macro", None)),
           "MacroFileApiMixin.copy_macro 存在且可调用")
    sig = P.MacroFileApiMixin.copy_macro
    params = list(__import__("inspect").signature(sig).parameters)
    _check(params == ["self", "src_rel", "target_folder_rel", "new_file_name"],
           f"签名与前端调用一致（实得 {params}）")


if __name__ == "__main__":
    cases = [
        test_copy_same_dir_with_fuuben,
        test_copy_name_conflict_adds_fuuben,
        test_copy_to_target_folder_with_name,
        test_copy_missing_source_fails,
        test_copy_method_exposed,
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
