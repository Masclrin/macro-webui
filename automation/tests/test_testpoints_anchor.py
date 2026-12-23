# -*- coding: utf-8 -*-
"""测试点「绑定动作」+ 父子宏独立配对 回归（2026-10-11 改造）。

锁住四条不变式：

1. **锚点重定位**：宏里插入/删除其它动作后，测试点仍指向**原来那个动作**
   （而不是傻跟着旧行号）；
2. **v1 → v2 兼容**：旧的"只有 lines"伴生文件照常可用，无需迁移即可读；
3. **切片先于 import 展开**：测试点行号永远对应**本文件**的行，
   宏里带 import 也不会切错段；
4. **父子宏独立配对**：子宏落单的奇数测试点只执行到**子宏**末尾，
   绝不与父宏的测试点凑成一对（那是错误匹配）。

运行：`python -m automation.tests.test_testpoints_anchor`
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

from macro_io import testpoints as tp
from macro_engine.macro_loader import load_macro_from_file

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


def _row_sig(rows):
    """把加载结果压成可比较的签名（只取动作本体）。"""
    out = []
    for r in rows:
        if isinstance(r, list) and r:
            out.append(str(r[0]))
        else:
            out.append(str(r))
    return out


# ─────────────────────────────────────────────────────────────
# 1. 锚点重定位
# ─────────────────────────────────────────────────────────────

def test_anchor_follows_action_across_edit():
    tmp = Path(tempfile.mkdtemp(prefix="tp_anchor_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "a", 10], ["kd", "b", 10], ["ku", "b", 10]]
        _write_macro(macro, rows)

        # 在第 2 行（0 基 index=2，kd b）设一个测试点
        tp.save_lines(macro, [2], rows=rows)

        data = json.loads(tp.testpoint_path_for(macro).read_text(encoding="utf-8"))
        _check(data.get("version") == 2, "写入的是 v2 格式")
        _check(data.get("lines") == [2], "lines 兼容字段同步写入")
        _check(bool(data.get("points")) and data["points"][0].get("fp"), "points 带动作指纹")

        # 在开头插入一行 → 原动作整体下移到 index=3
        rows2 = [["wait", 50]] + rows
        got = tp.resolve_lines(macro, rows2)
        _check(got == [3], f"头部插入一行后测试点跟到 index=3（实得 {got}）")

        # 删掉原来 index=2 之后的一行 → 原动作保持 index=2
        rows3 = [rows[0], rows[1], rows[2]]
        got = tp.resolve_lines(macro, rows3)
        _check(got == [2], f"尾部删除后测试点仍在 index=2（实得 {got}）")

        # 动作内容被改得认不出来 → 退回旧行号兜底
        rows4 = [["kd", "z", 10], ["ku", "z", 10], ["kd", "y", 10], ["ku", "y", 10]]
        got = tp.resolve_lines(macro, rows4)
        _check(got == [2], f"内容全改后按旧行号兜底（实得 {got}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ─────────────────────────────────────────────────────────────
# 2. v1 兼容 / 越界夹取
# ─────────────────────────────────────────────────────────────

def test_v1_companion_still_readable():
    tmp = Path(tempfile.mkdtemp(prefix="tp_v1_"))
    try:
        macro = tmp / "m.json"
        rows = [["kd", "a", 10], ["ku", "a", 10], ["kd", "b", 10]]
        _write_macro(macro, rows)
        # 手写一个 v1（只有 lines）伴生文件
        tp.testpoint_path_for(macro).write_text(
            json.dumps({"version": 1, "macro": "m.json", "lines": [0, 2]}),
            encoding="utf-8",
        )
        got = tp.resolve_lines(macro, rows)
        _check(got == [0, 2], f"v1 文件按行号读取（实得 {got}）")
        _check(tp.load_lines(macro) == [0, 2], "load_lines 仍能读到 v1 行号")

        # 越界的行号被夹取掉
        rows_short = rows[:2]
        got2 = tp.resolve_lines(macro, rows_short)
        _check(got2 == [0], f"越界行号被忽略（实得 {got2}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ─────────────────────────────────────────────────────────────
# 3+4. 切片先于 import 展开 + 父子独立配对
# ─────────────────────────────────────────────────────────────

def test_parent_child_independent_pairing():
    tmp = Path(tempfile.mkdtemp(prefix="tp_family_"))
    try:
        sub = tmp / "sub.json"
        _write_macro(sub, [["kd", "s0", 10], ["ku", "s0", 10],
                           ["kd", "s1", 10], ["ku", "s1", 10],
                           ["kd", "s2", 10], ["ku", "s2", 10]])

        parent = tmp / "parent.json"
        # 父：5 行；第 1 行（0 基 index=1）是 import
        _write_macro(parent, [["kd", "A", 10], ["import", "sub.json"],
                              ["kd", "B", 10], ["kd", "C", 10], ["kd", "D", 10]])

        # 无测试点 → 全量：1 + 6 + 3 = 10
        rows = load_macro_from_file(str(parent))
        _check(len(rows) == 10, f"无测试点时全量展开为 10 行（实得 {len(rows)}）")

        # 子宏设一个**落单**（奇数）测试点 index=4（kd s2）
        sub_rows = json.loads(sub.read_text(encoding="utf-8"))
        tp.save_lines(sub, [4], rows=sub_rows)

        # 父宏设一个**落单**测试点 index=1（import 行）
        parent_rows = json.loads(parent.read_text(encoding="utf-8"))
        tp.save_lines(parent, [1], rows=parent_rows)

        rep = {}
        rows = load_macro_from_file(str(parent), tp_report=rep)
        sig = _row_sig(rows)

        # 父：从 index=1 到父末尾 → [import, B, C, D]
        # 子：从 index=4 到**子**末尾 → [kd s2, ku s2]  ← 只到子宏末尾！
        _check(sig == ["kd", "ku", "kd", "kd", "kd"],
               f"父子各自独立配对、落单只到本文件末尾（实得 {sig}）")
        _check("s0" not in [r[1] for r in rows if isinstance(r, list) and len(r) > 1],
               "子宏被跳过的部分没有出现")
        _check(rep.get("used") is True, "tp_report 标记用了测试点")
        _check(len(rep.get("files", [])) == 2, f"报告里记录了父+子两个文件（实得 {rep.get('files')}）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ─────────────────────────────────────────────────────────────
# 5. 切片行号对得上（先切片后展开）
# ─────────────────────────────────────────────────────────────

def test_slice_uses_raw_file_indices_not_expanded():
    tmp = Path(tempfile.mkdtemp(prefix="tp_raw_"))
    try:
        sub = tmp / "big.json"
        # 子宏很长（20 行），若"先展开后切片"就会整体错位
        _write_macro(sub, [["kd", f"x{i}", 10] for i in range(20)])

        parent = tmp / "p.json"
        _write_macro(parent, [["kd", "head", 10], ["import", "big.json"], ["kd", "tail", 10]])

        # 父宏顶层只有 3 行：给 index=2（kd tail）设测试点 → 应只跑最后一行
        parent_rows = json.loads(parent.read_text(encoding="utf-8"))
        tp.save_lines(parent, [2], rows=parent_rows)

        rows = load_macro_from_file(str(parent))
        sig = _row_sig(rows)
        _check(sig == ["kd"], f"只跑了父宏自己的最后一行（实得 {len(sig)} 行）")
        _check(len(rows) == 1 and rows[0][1] == "tail",
               "切的是父宏 index=2 这一行（不是展开后的第 2 行）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for fn in (test_anchor_follows_action_across_edit,
               test_v1_companion_still_readable,
               test_parent_child_independent_pairing,
               test_slice_uses_raw_file_indices_not_expanded):
        print(f"[{fn.__name__}]")
        fn()
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
