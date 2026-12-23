# -*- coding: utf-8 -*-
"""动作行颜色标记（.macrostyl.json）锚点与隔离性 回归（2026-10-19 新增）。

锁住四条不变式：

1. **锚点跟随动作**：宏里插入/删除别的行后，标记仍指回**原来那个动作**
   （按 fp 指纹定位，而不是傻跟旧行号）；
2. **内容改了也尽量不丢**：动作被改写（fp 认不出）时退回 path 兜底，
   只要该位置还在就仍然标着；
3. **不改宏文件**：写标记只产生隐藏伴生文件，宏文件字节不变；
4. **与测试点互不干扰**：写标记不会创建/改动 `.macrotest.json`
   （否则引擎按 mtime 判缓存过期，改个颜色也会触发重编译）。

运行：`python -m automation.tests.test_marks_anchor`
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

from macro_io import marks as mk

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


def _write_macro(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def test_mark_follows_action_across_edit():
    print("[test_mark_follows_action_across_edit]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_anchor_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "a", 10], ["note", "hi"], ["wait", 100]]
        _write_macro(macro, rows)
        mk.save_marks(macro, [
            {"path": [0], "color": "red", "row": rows[0]},
            {"path": [3], "color": "blue", "row": rows[3]},
        ])

        # 在最前面插一行 → 标记应整体下移，仍指向原来的两个动作
        edited = [["wait", 5]] + rows
        got = {tuple(m["path"]): m["color"] for m in mk.load_marks(macro, edited)}
        _check(got.get((1,)) == "red" and got.get((4,)) == "blue",
               f"插入一行后标记跟着动作走（实得 {sorted(got.items())}）")

        # 删掉中间那行 → 后面的标记上移
        deleted = [rows[0], rows[1], rows[3]]
        got2 = {tuple(m["path"]): m["color"] for m in mk.load_marks(macro, deleted)}
        _check(got2.get((0,)) == "red" and got2.get((2,)) == "blue",
               f"删除一行后标记跟着动作走（实得 {sorted(got2.items())}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_mark_survives_content_change_by_path():
    print("[test_mark_survives_content_change_by_path]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_content_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "a", 10]]
        _write_macro(macro, rows)
        mk.save_marks(macro, [{"path": [1], "color": "green", "row": rows[1]}])

        edited = [rows[0], ["ku", "a", 999]]  # 内容改了 → fp 认不出
        got = mk.load_marks(macro, edited)
        _check([(m["path"], m["color"]) for m in got] == [([1], "green")],
               f"指纹认不出时按 path 兜底（实得 {got}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_mark_never_touches_macro_or_testpoints():
    print("[test_mark_never_touches_macro_or_testpoints]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_isolate_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "a", 10]]
        _write_macro(macro, rows)
        before = macro.read_bytes()

        mk.save_marks(macro, [{"path": [0], "color": "yellow", "row": rows[0]}])

        _check(macro.read_bytes() == before, "宏文件字节未变")
        _check(mk.mark_path_for(macro).exists(), "生成了隐藏伴生文件 .<stem>.macrostyl.json")
        _check(mk.mark_path_for(macro).name.startswith("."), "伴生文件是隐藏文件（宏列表会跳过）")

        tp_path = macro.parent / f".{macro.stem}.macrotest.json"
        _check(not tp_path.exists(), "没有创建/改动测试点伴生文件（互不干扰）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_empty_marks_removes_file():
    print("[test_empty_marks_removes_file]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_empty_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10]]
        _write_macro(macro, rows)
        mk.save_marks(macro, [{"path": [0], "color": "purple", "row": rows[0]}])
        _check(mk.mark_path_for(macro).exists(), "先写入 1 条标记")
        mk.save_marks(macro, [])
        _check(not mk.mark_path_for(macro).exists(), "清空后伴生文件被删除")
        _check(mk.load_marks(macro, rows) == [], "读取返回空列表")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_duplicate_rows_do_not_swap_colors():
    """真实宏里重复动作很多：同 fp 的三条 kd 不能被"最近 path"贴错。"""
    print("[test_duplicate_rows_do_not_swap_colors]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_dup_"))
    try:
        macro = tmp / "m.json"
        rows = [
            ["kd", "a", 10], ["wait", 5], ["kd", "a", 10],
            ["kd", "a", 10], ["mu", "left", 10],
        ]
        _write_macro(macro, rows)
        mk.save_marks(macro, [
            {"path": [2], "color": "red", "row": rows[2]},
            {"path": [3], "color": "blue", "row": rows[3]},
            {"path": [4], "color": "green", "row": rows[4]},
        ])
        edited = [["note", "新加一行"]] + rows   # 整体下移一位
        got = {tuple(m["path"]): m["color"] for m in mk.load_marks(macro, edited)}
        _check(got.get((3,)) == "red" and got.get((4,)) == "blue" and got.get((5,)) == "green",
               f"重复 fp + 插行后三条标记各归各位（实得 {sorted(got.items())}）")
        _check(len(got) == 3, f"重复锚点不静默丢标记（实得 {len(got)} 条）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_content_change_with_big_insert():
    """参数改了 + 顶部插了几行：稳定指纹要赢过旧 path 兜底。"""
    print("[test_content_change_with_big_insert]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_big_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "b", 20], ["wait", 100]]
        _write_macro(macro, rows)
        mk.save_marks(macro, [{"path": [1], "color": "orange", "row": rows[1]}])
        edited = [
            ["note", "a"], ["note", "b"], ["note", "c"],
            ["kd", "a", 10], ["ku", "b", 999], ["wait", 100],
        ]
        got = mk.load_marks(macro, edited)
        _check([(m["path"], m["color"]) for m in got] == [([4], "orange")],
               f"大幅改动后按稳定指纹找回原动作（实得 {got}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_rows_argument_wins_over_disk():
    """编辑器传进来的行才是匹配基准，磁盘原始行不能把锚点带偏。"""
    print("[test_rows_argument_wins_over_disk]")
    tmp = Path(tempfile.mkdtemp(prefix="mk_rows_"))
    try:
        macro = tmp / "m.json"
        disk_rows = [["KD", "A", 10]]      # 外部手写的大小写
        editor_rows = [["kd", "a", 10]]    # 编辑器归一化后的同义行
        _write_macro(macro, disk_rows)
        mk.save_marks(macro, [
            {"path": [0], "color": "purple", "row": editor_rows[0]},
        ], rows=editor_rows)
        raw = json.loads(mk.mark_path_for(macro).read_text(encoding="utf-8"))
        _check(raw["version"] == 2 and raw["marks"][0].get("sfp") == "kd|a",
               f"v2 锚点含稳定指纹（实得 {raw}）")
        got = mk.load_marks(macro, editor_rows)
        _check([m["path"] for m in got] == [[0]], f"按编辑器行匹配成功（实得 {got}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for fn in (test_mark_follows_action_across_edit,
               test_mark_survives_content_change_by_path,
               test_duplicate_rows_do_not_swap_colors,
               test_content_change_with_big_insert,
               test_rows_argument_wins_over_disk,
               test_mark_never_touches_macro_or_testpoints,
               test_empty_marks_removes_file):
        print(f"[{fn.__name__}]")
        fn()
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
