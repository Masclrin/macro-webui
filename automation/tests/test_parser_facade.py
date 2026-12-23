# -*- coding: utf-8 -*-
"""parser.py 门面拆分回归（2026-10-12 新增，拆分切片 2.9）。

锁住的不变式（对应 `docs/规划/上帝文件拆分方案.md` §2.9）：

1. **门面重导出契约**：`macro_io.parser` 仍导出拆分前的全部模块级名字，
   所有调用方（bridge / webui_app / lite / 测试）零改动；
2. **纯组合 + MRO 无遮蔽**：`MacroFileApiMixin` 自身 0 个业务方法，
   23 个 API 方法各自只在唯一一个子 Mixin 中定义
   （项目历史上有过「params_api 5 个方法被 MRO 遮蔽」的前科）；
3. **build_macro_tree 去重**：门面导出的就是 `macro_io.tree` 那一个对象
   （拆分前 parser.py 内有一份逐字节重复的实现，已被本地定义遮蔽）；
4. **路径活引用**：打补丁 `core.paths.BASE_DIR` 后，`macro_abs_from_rel`
   与 Mixin 方法都跟着走（取代原来打补丁 `macro_io.parser.BASE_DIR` 的写法）；
5. **行数阈值**：拆分后每个模块 < 800 行（规范 §10.1）。

运行：`python -m automation.tests.test_parser_facade`
"""
import inspect
import shutil
import sys
import tempfile
from pathlib import Path

from core import paths
from macro_io import parser as P
from macro_io import tree
from macro_io.parser_api_convert import MacroConvertApiMixin
from macro_io.parser_api_files import MacroFileApiCoreMixin
from macro_io.parser_api_folders import MacroFolderApiMixin
from macro_io.parser_api_marks import MacroMarkApiMixin
from macro_io.parser_api_testpoints import MacroTestpointApiMixin

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


# 拆分前 macro_io/parser.py 导出的全部名字（含私有助手与重导出的常量）
_EXPECTED_NAMES = [
    # 路径助手
    "ensure_json_suffix", "safe_rel", "macro_abs_from_rel",
    # 行解析 / 序列化
    "_is_note_row", "_is_raw_row", "_clean_comment_text",
    "_tokenize_macro_top_level", "load_macro_rows_with_notes",
    "_normalize_rows_for_save", "_serialize_rows_with_notes",
    "save_macro_rows_with_notes",
    # 宽松 JSON 引导状态
    "_ROOT_DIR", "_loads_lenient",
    # 试运行临时文件
    "_TESTRUN_SEG_PREFIX", "_testrun_seg_path",
    "_write_segmented_tmp_macro", "_cleanup_tmp_macro",
    # 树构建（去重后来自 macro_io.tree）
    "build_macro_tree",
    # 常量重导出（webui_app.py 按原路径 import MACRO_ROOT）
    "BASE_DIR", "MACRO_ROOT",
    # Mixin 门面
    "MacroFileApiMixin",
]

# API 方法清单（拆分前后完全一致；另有类属性 _EXPORT_EXT_TO_FMT 不计入）
# 2026-10-19：新增行标记三件套 read_marks / save_marks / clear_marks（20 → 23）
_EXPECTED_METHODS = [
    "_list_macro_files", "_list_macro_dirs", "list_macros", "list_macro_tree",
    "read_macro", "save_macro",
    "read_testpoints", "save_testpoints", "clear_testpoints", "run_macro_slice",
    "read_marks", "save_marks", "clear_marks",
    "create_macro", "rename_macro", "move_macro", "copy_macro", "delete_macro",
    "import_macros_from_folder", "choose_import_folder", "choose_multi_format_files",
    "import_multi_format_macros", "choose_export_path", "export_macro",
    # 文件夹 API（2026-12-11 新增 MacroFolderApiMixin：引用扫描 / 建夹 / 改名 / 删夹）
    "scan_import_references", "create_folder", "rename_folder", "delete_folder",
    "_migrate_sidecars", "_all_macro_abs", "_rebind_folder_paths", "_rebind_paths",
]


class _Api(P.MacroFileApiMixin):
    """最小宿主：只实现 Mixin 依赖的 _ok/_fail。"""

    def _ok(self, **kw):
        return {"ok": True, **kw}

    def _fail(self, error, detail=""):
        return {"ok": False, "error": error, "detail": detail}


def test_reexport_contract():
    print("[test_reexport_contract]")
    missing = [n for n in _EXPECTED_NAMES if not hasattr(P, n)]
    _check(not missing, f"门面重导出全部名字（缺失: {missing}）")


def test_facade_is_pure_composition():
    print("[test_facade_is_pure_composition]")
    own = [n for n in P.MacroFileApiMixin.__dict__
           if not n.startswith("__") and callable(getattr(P.MacroFileApiMixin, n, None))]
    _check(own == [], f"MacroFileApiMixin 自身不含业务方法（实得 {own}）")

    bases = [b for b in P.MacroFileApiMixin.__bases__ if b is not object]
    _check(bases == [MacroFileApiCoreMixin, MacroFolderApiMixin,
                     MacroTestpointApiMixin, MacroMarkApiMixin, MacroConvertApiMixin],
           f"五个子 Mixin 组合顺序不变（实得 {[b.__name__ for b in bases]}）")


def test_no_mro_shadowing():
    print("[test_no_mro_shadowing]")
    subs = [MacroFileApiCoreMixin, MacroFolderApiMixin, MacroTestpointApiMixin,
            MacroMarkApiMixin, MacroConvertApiMixin]
    # 只数可调用方法（_EXPORT_EXT_TO_FMT 是类属性 dict，不算 API 面）
    actual = sorted(m for m in dir(P.MacroFileApiMixin)
                    if not m.startswith("__") and callable(getattr(P.MacroFileApiMixin, m)))
    _check(actual == sorted(_EXPECTED_METHODS),
           f"API 方法面 32 个且一致（实得 {len(actual)} 个）")
    shadow = [m for m in _EXPECTED_METHODS
              if sum(1 for s in subs if m in s.__dict__) != 1]
    _check(not shadow, f"每个方法只在唯一一个子 Mixin 定义（冲突: {shadow}）")


def test_signatures_unchanged():
    print("[test_signatures_unchanged]")
    cases = {
        "copy_macro": ["self", "src_rel", "target_folder_rel", "new_file_name"],
        "run_macro_slice": ["self", "rel_path", "from_index", "to_index",
                            "macro_label", "use_testpoints", "segments", "countdown_ms"],
        "export_macro": ["self", "rel_path", "save_path", "ahk_v2", "razer_v3",
                         "logitech_ghub", "fps"],
        "save_testpoints": ["self", "rel_path", "lines", "point_rows"],
    }
    for name, want in cases.items():
        got = list(inspect.signature(getattr(P.MacroFileApiMixin, name)).parameters)
        _check(got == want, f"{name} 签名与前端契约一致（实得 {got}）")


def test_build_macro_tree_dedup():
    print("[test_build_macro_tree_dedup]")
    _check(P.build_macro_tree is tree.build_macro_tree,
           "parser.build_macro_tree 与 macro_io.tree 是同一对象（去重生效）")
    items = [{"path": "宏/a.json", "name": "a.json"},
             {"path": "宏/子/b.json", "name": "b.json"}]
    t = P.build_macro_tree(items)
    # 行为与拆分前逐字节一致（含「宏/ 开头会多一层同名文件夹」这一既有形态）
    _check(t["name"] == "宏" and t["files"] == [], "根节点形态不变")
    top = t["folders"][0]
    _check(top["name"] == "宏" and [f["name"] for f in top["files"]] == ["a.json"],
           "顶层文件归类不变")
    _check([f["name"] for f in top["folders"][0]["files"]] == ["b.json"],
           "子文件夹文件归类不变")


def test_paths_live_reference():
    print("[test_paths_live_reference]")
    old_base, old_root = paths.BASE_DIR, paths.MACRO_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="parserfac_")).resolve()
    try:
        paths.BASE_DIR = tmp
        paths.MACRO_ROOT = tmp / "宏"
        # 1) 路径助手跟随
        p = P.macro_abs_from_rel("宏/x.json")
        _check(str(p).startswith(str(tmp)), "macro_abs_from_rel 跟随 core.paths.BASE_DIR")
        # 2) Mixin 方法跟随（read_macro 用不存在文件走 _fail 分支，验证不抛异常）
        api = _Api()
        ret = api.read_macro("宏/x.json")
        _check(ret.get("ok") is False and "不存在" in ret.get("error", ""),
               f"read_macro 跟随活引用且正常报错（实得 {ret}）")
        # 3) 还原后回到真实基准
    finally:
        paths.BASE_DIR = old_base
        paths.MACRO_ROOT = old_root
        shutil.rmtree(tmp, ignore_errors=True)
    p2 = P.macro_abs_from_rel("宏/x.json")
    _check(not str(p2).startswith(str(tmp)), "还原后回到真实 BASE_DIR")


def test_module_line_counts():
    print("[test_module_line_counts]")
    root = Path(__file__).resolve().parent.parent.parent / "macro_io"
    files = ["parser.py", "parser_paths.py", "parser_rows.py", "parser_testrun.py",
             "parser_api_files.py", "parser_api_testpoints.py", "parser_api_convert.py"]
    over = []
    for f in files:
        n = len((root / f).read_text(encoding="utf-8").splitlines())
        if n >= 800:
            over.append((f, n))
    _check(not over, f"所有模块 < 800 行（超标: {over}）")


if __name__ == "__main__":
    cases = [
        test_reexport_contract,
        test_facade_is_pure_composition,
        test_no_mro_shadowing,
        test_signatures_unchanged,
        test_build_macro_tree_dedup,
        test_paths_live_reference,
        test_module_line_counts,
    ]
    for fn in cases:
        try:
            fn()
        except AssertionError as exc:
            FAILED += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
