# -*- coding: utf-8 -*-
"""宏文件路径解析回归。

背景（2026-10-11 真实故障）：拆分切片 3 把 `resolve_macro_file_path`
从仓库根的 `宏执行框架3.2.py` 搬进 `macro_engine/macro_loader.py` 后，
`script_dir = dirname(__file__)` 由「仓库根」变成「macro_engine/」，
搜索路径**丢掉**了「仓库根」与「仓库根/宏」两项。

后果是**静默失败**（不报错、不中断）：
只要进程工作目录不是仓库根，所有相对路径的宏都解析不到 →
`load_macro_from_file` 返回空 → 按键绑定后表现为
`[standby] <宏名> 无可执行事件, 跳过`，用户完全看不出原因。

本测试锁住「解析结果与当前工作目录无关」这条不变式。
运行：`python -m automation.tests.test_macro_loader_paths`
"""
import os
import sys
from pathlib import Path

from macro_engine.macro_loader import resolve_macro_file_path

PROJECT_ROOT = Path(__file__).resolve().parents[2]  # .../rin webui

# 选一个真实存在的宏做探针（避免依赖具体业务文件名）
PROBES = [
    "宏/导入宏/2P5Z.json",
    "宏/预设宏/测试.json",
]


def _pick_probe() -> str:
    for rel in PROBES:
        if (PROJECT_ROOT / rel).exists():
            return rel
    # 兜底：仓库里任意一个非隐藏的 json 宏
    for p in sorted((PROJECT_ROOT / "宏").rglob("*.json")):
        if not p.name.startswith("."):
            return str(p.relative_to(PROJECT_ROOT)).replace("\\", "/")
    raise AssertionError("找不到可用于测试的宏文件")


def test_resolves_from_cwd_equals_project_root():
    rel = _pick_probe()
    os.chdir(PROJECT_ROOT)
    got = resolve_macro_file_path(rel, os.getcwd())
    assert os.path.exists(got), f"仓库根下未解析到: {got}"
    print(f"  OK cwd=仓库根 -> {got}")


def test_resolves_from_unrelated_cwd():
    """核心不变式：工作目录不是仓库根时，仍必须解析到真实文件。"""
    rel = _pick_probe()
    original = os.getcwd()
    try:
        for weird in ("C:/", "C:/Users", os.path.expanduser("~")):
            if not os.path.isdir(weird):
                continue
            os.chdir(weird)
            got = resolve_macro_file_path(rel, os.getcwd())
            assert os.path.exists(got), (
                f"cwd={weird} 时解析失败（这正是「无可执行事件」的根因）: {got}"
            )
            print(f"  OK cwd={weird} -> {got}")
    finally:
        os.chdir(original)


def test_resolves_without_macro_prefix():
    """绑定里也可能只写 '子目录/名字.json'（不带 '宏/' 前缀）。"""
    rel = _pick_probe()
    stripped = rel.split("/", 1)[1] if rel.startswith("宏/") else rel
    original = os.getcwd()
    try:
        os.chdir("C:/")
        got = resolve_macro_file_path(stripped, os.getcwd())
        assert os.path.exists(got), f"无 '宏/' 前缀时解析失败: {got}"
        print(f"  OK 无前缀 -> {got}")
    finally:
        os.chdir(original)


def test_absolute_path_passthrough():
    rel = _pick_probe()
    abs_path = str((PROJECT_ROOT / rel).resolve())
    assert resolve_macro_file_path(abs_path, "C:/") == abs_path
    print("  OK 绝对路径原样返回")


if __name__ == "__main__":
    failed = 0
    cases = [
        test_resolves_from_cwd_equals_project_root,
        test_resolves_from_unrelated_cwd,
        test_resolves_without_macro_prefix,
        test_absolute_path_passthrough,
    ]
    for fn in cases:
        try:
            print(f"[{fn.__name__}]")
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    sys.exit(1 if failed else 0)
