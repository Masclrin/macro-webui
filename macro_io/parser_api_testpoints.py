# -*- coding: utf-8 -*-
"""宏文件 API：测试点读写 + 试运行切片（2026-10-12 拆出，门面见 parser.py）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from core import paths
from macro_io import testpoints as _tp
from macro_io.parser_paths import macro_abs_from_rel, safe_rel
from macro_io.parser_rows import load_macro_rows_with_notes, save_macro_rows_with_notes
from macro_io.parser_testrun import _cleanup_tmp_macro, _write_segmented_tmp_macro


class MacroTestpointApiMixin:
    # ── 测试点（test points）──────────────────────────────────
    # 测试点不改动原宏文件：存在宏同目录的 .<stem>.macrotest.json 伴生文件里，
    # 因此「本机可重复使用」——重新打开程序、重新绑定宏都还在。

    def read_testpoints(self, rel_path: str):
        """读取某宏的测试点（0 基顶层动作行下标，升序）。

        伴生文件是 v2（含动作指纹）时会**按指纹重新定位**：宏被插行/删行后，
        只要动作还在就仍指向原动作，而不是傻跟着旧行号。
        """
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            # 用本文件自己的顶层行做锚点解析（不做 import 展开）
            rows = load_macro_rows_with_notes(path)
            lines = _tp.resolve_lines(path, rows)
            tp_path = _tp.testpoint_path_for(path)
            return self._ok(
                path=safe_rel(rel_path),
                lines=lines,
                exists=tp_path.exists(),
                testpoint_file=tp_path.relative_to(paths.BASE_DIR).as_posix() if tp_path.exists() else "",
            )
        except Exception as exc:
            return self._fail("读取测试点失败", str(exc))

    def save_testpoints(self, rel_path: str, lines: List[int], point_rows: Dict[str, Any] = None):
        """保存某宏的测试点。lines 为空数组 → 删除伴生文件（等于清除测试点）。

        ``point_rows``：``{行下标: 该行动作内容}``，由前端把"被标记的那几行当时的内容"
        一起发过来。**这是首选来源** —— 编辑器里有未保存改动时，磁盘上的行内容
        与用户眼前看到的并不一致；用磁盘内容算指纹会把测试点锚到错误的动作上。
        前端未提供时退回读磁盘行（老调用方/程序化调用仍可用）。
        """
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            if not isinstance(lines, (list, tuple, set)):
                return self._fail("lines 必须是数组")

            norm = _tp.normalize_indices(lines)

            # 只接受落在 norm 里的键（前端传来的键是字符串）
            provided: Dict[int, Any] = {}
            if isinstance(point_rows, dict) and point_rows:
                want = set(norm)
                for k, v in point_rows.items():
                    try:
                        ik = int(k)
                    except (TypeError, ValueError):
                        continue
                    if ik in want:
                        provided[ik] = v

            rows = None
            if not provided:
                try:
                    rows = load_macro_rows_with_notes(path)
                except Exception:  # noqa: BLE001 - 读不到行内容就退化为只存行号
                    rows = None

            _tp.save_lines(path, norm, rows=rows, point_rows=provided or None)
            tp_path = _tp.testpoint_path_for(path)
            return self._ok(
                path=safe_rel(rel_path),
                lines=norm,
                cleared=not norm,
                testpoint_file=tp_path.relative_to(paths.BASE_DIR).as_posix() if tp_path.exists() else "",
            )
        except Exception as exc:
            return self._fail("保存测试点失败", str(exc))

    def clear_testpoints(self, rel_path: str):
        """清除某宏的全部测试点。"""
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")
            removed = _tp.clear(path)
            return self._ok(path=safe_rel(rel_path), removed=removed)
        except Exception as exc:
            return self._fail("清除测试点失败", str(exc))

    def run_macro_slice(self, rel_path: str, from_index: int = 0, to_index: int = None,
                        macro_label: str = "", use_testpoints: bool = True,
                        segments: List[List[int]] = None, countdown_ms: int = 0):
        """试运行宏（宏编辑器"试运行"按钮）。

        语义（**两两配对**，与前端 / 引擎一致）：
          · 有测试点 → 第 1 个是起点、第 2 个是终点……成对区间**两端都执行**，
            两对之间的中间部分**被跳过**
            例：测试点 5,19,40（1 基行号）→ 执行 5~19 + 40~末尾（跳过 20~39）
                测试点 5,19,40,60        → 执行 5~19 + 40~60（跳过 20~39）
          · 无测试点 → 全量运行当前宏

        参数
        ----
        from_index / to_index : 兼容旧调用（单区间，**闭区间**），当 use_testpoints=False 时生效
        use_testpoints        : True 时优先按测试点文件切片；False 强制按 from/to 单区间
        segments              : 显式指定区间（0 基、**闭区间**、可含 None 表示到末尾），
                                优先级最高（前端已推导好的情况）
        countdown_ms          : 仅用于日志/提示（延时由前端控制），不影响执行

        实现：把分段内容写到源文件同目录的临时宏
        （保证 import 的相对路径仍可解析），交给旧引擎执行后立刻删除。
        """
        try:
            path = macro_abs_from_rel(rel_path)
            if not path.exists():
                return self._fail("宏文件不存在")

            # 引擎侧会自己再读一次测试点文件；为避免"前端已按测试点切片、引擎又二次切片"，
            # 这里用显式的 segments 传下去，并在临时文件上不带测试点语义
            # （临时文件是隐藏文件，其伴生文件不存在，引擎读不到测试点，天然安全）。
            rows = load_macro_rows_with_notes(path)
            total = len(rows)

            seg_list: List[tuple] = []

            if segments:
                # 显式区间（前端推导结果）
                for seg in segments:
                    if not isinstance(seg, (list, tuple)) or not seg:
                        continue
                    try:
                        s = int(seg[0])
                    except (TypeError, ValueError):
                        continue
                    e_raw = seg[1] if len(seg) > 1 else None
                    if e_raw is None:
                        e = None
                    else:
                        try:
                            e = int(e_raw)
                        except (TypeError, ValueError):
                            e = None
                    s = max(0, min(s, total))
                    if e is not None:
                        e = max(0, min(e, total))
                    if e is not None and e < s:
                        continue
                    seg_list.append((s, e))
            elif use_testpoints:
                # 从测试点文件推导（build_segments 返回**闭区间**）。
                # 用本文件自己的顶层行做锚点解析：宏被插行/删行后测试点仍指向原动作。
                bps = _tp.resolve_lines(path, rows)
                seg_list = _tp.build_segments(bps, total=total)
                if seg_list:
                    print(f"[试运行] 检测到测试点 {[b + 1 for b in bps]} → "
                          f"{_tp.format_segments_display(seg_list)}（仅运行必要的测试部分）")
            else:
                # 旧的单区间调用（**闭区间**）
                try:
                    start = int(from_index)
                except (TypeError, ValueError):
                    start = 0
                start = max(0, min(start, total))
                if to_index is None:
                    end = total - 1 if total > 0 else 0
                else:
                    try:
                        end = int(to_index)
                    except (TypeError, ValueError):
                        end = total - 1
                    end = max(0, min(end, total - 1)) if total > 0 else 0
                if end >= start:
                    seg_list.append((start, end))

            if not seg_list:
                # 无测试点且未给区间 → 全量
                seg_list = [(0, max(0, total - 1))]

            if total <= 0:
                return self._fail("宏为空，没有可执行动作")

            runner = getattr(self.executor, "run_macro_file_once", None)
            if not callable(runner):
                return self._fail("当前引擎版本不支持直接运行宏切片")

            # 闭区间 → 步数 = e - s + 1
            executed = sum(((e - s + 1) if e is not None else (total - s)) for s, e in seg_list)
            if executed <= 0:
                return self._fail("测试区间为空（结束点需在起点之后）")

            # 单区间且覆盖全量 → 直接跑原文件，省一次临时文件读写
            if len(seg_list) == 1 and seg_list[0][0] == 0 and (seg_list[0][1] is None or seg_list[0][1] >= total - 1):
                label = macro_label or f"{path.name} [全量]"
                ok, msg = runner(str(path), options=None, macro_name=label)
                if not ok:
                    return self._fail(msg)
                return self._ok(
                    message=msg, from_index=0, to_index=total, total=total,
                    executed_rows=total, segments=[[0, total - 1]] if total else [],
                    display="全部", used_testpoints=False,
                )

            tmp_path = path.parent / f".{path.stem}.__testrun.json"
            try:
                if len(seg_list) == 1:
                    s, e = seg_list[0]
                    stop = total if e is None else min(e + 1, total)
                    save_macro_rows_with_notes(tmp_path, rows[s:stop])
                else:
                    # 多区间：写成「按顺序 import 各分段」的组合宏，
                    # 分段文件与组合宏同目录，相对 import 路径可正常解析。
                    _write_segmented_tmp_macro(path, rows, seg_list)
                display = _tp.format_segments_display(seg_list)
                label = macro_label or f"{path.name} [试运行 {display}]"
                ok, msg = runner(str(tmp_path), options=None, macro_name=label)
            finally:
                _cleanup_tmp_macro(path)

            if not ok:
                return self._fail(msg)

            return self._ok(
                message=msg,
                from_index=seg_list[0][0],
                to_index=(seg_list[0][1] + 1 if seg_list[0][1] is not None else total),
                total=total,
                executed_rows=executed,
                # 对外仍给出「左闭右开」的区间（便于老前端/日志理解）
                segments=[[s, (e + 1 if e is not None else total)] for s, e in seg_list],
                display=display,
                used_testpoints=True,
            )
        except Exception as exc:
            return self._fail("试运行失败", str(exc))
