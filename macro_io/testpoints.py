# -*- coding: utf-8 -*-
"""测试点（test points）持久化。

设计要点
--------
1. **不改动原宏文件**：测试点存在宏文件同目录下的隐藏伴生文件里，
   命名规则为 ``.<宏文件名>.macrotest.json``（隐藏文件，宏列表会跳过 ``.`` 开头）。
2. **本机可重复使用**：按宏的相对路径（相对 BASE_DIR）索引，
   与宏文件一一对应；移动/重命名宏后旧测试点文件不会自动跟随，
   由读取侧做「找不到就视为无测试点」的容错。
3. **语义（两两配对）**：测试点是一组**顶层动作行下标**（0 基，指向动作行而非注释行）。
   测试点**两两配对**：第 1 个是「起点」、第 2 个是「终点」，第 3 个是下一个起点……
   成对的区间**两端都执行（闭区间）**，**两个配对之间的中间部分被跳过**：

      测试点 5, 19, 40, 60（行号，1 基，共 4 个 = 2 对）
      → 执行 5~19 + 40~60      （跳过 20~39）

   配对规则：
     · 个数为偶数 → 全部成对，无「落单」区间；
     · 个数为奇数 → 最后**落单**的测试点单独成段，从它执行到**末尾**。

   例：
     5, 19, 40        → 5~19 + 40~末尾          （第 3 个落单 → 到末尾）; 跳过 20~39
     5, 19, 40, 60    → 5~19 + 40~60            （正好两对，60 之后不执行）; 跳过 20~39
     5                → 5~末尾                  （只有起点，落单）

   这样做的目的：**便于跳过中间不必测试的动作**——
   只想验证"开头一段 + 结尾一段"时，4 个测试点即可跳过中间整块。

本模块只负责存取与区间推导，不涉及具体的执行实现，
供 webui 后端（macro_io.parser）、旧引擎（宏执行框架3.2.py）与
自动化执行器（automation.handlers.control）共同引用。

**锚点（v2，2026-10-11）——"绑定动作"而不是"绑定行号"**
    可视化编辑时行号会实时变化（上面插一行，下面全体 +1）。若测试点只记行号，
    编辑几次就会指到别的动作上。故 v2 里每个测试点同时记：

      · ``fp``    : 该动作内容的指纹（规范化 JSON 的 md5 前 16 位）
      · ``index`` : 保存时的顶层行下标（0 基），仅作定位提示与兜底

    打开宏时用 :func:`resolve_lines` 按 ``fp`` 在当前行里**找回该动作**；
    只有内容被改得认不出来时才退回 ``index``。同时仍写 ``lines`` 字段，
    让只认行号的旧读取方照常工作。v1 文件无需迁移即可继续用（读到即按
    ``lines`` 处理），下次保存时自动升为 v2。

    注意：``resolve_lines`` 的 ``rows`` 必须是**该宏文件自己的顶层行**
    （不做 import 展开）—— 这样父子宏的测试点各自独立配对，不会串档。

注意：本文件必须保持**零第三方依赖**且可独立导入
（旧引擎在启动早期就 import 它，此时 sys.path 可能尚未补齐）。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# 伴生文件后缀：.<stem>.macrotest.json
TESTPOINT_SUFFIX = ".macrotest.json"
TESTPOINT_VERSION = 2      # v2：每个测试点存「动作指纹 + 行号」
TESTPOINT_VERSION_LEGACY = 1  # v1：只存行号（读到会自动按 v2 语义使用）


# ── 文件名 ────────────────────────────────────────────────────


def testpoint_path_for(macro_path: str | os.PathLike[str]) -> Path:
    """返回某宏文件对应的测试点伴生文件路径。

    ``宏/录制宏/连招.json`` → ``宏/录制宏/.连招.macrotest.json``
    """
    p = Path(macro_path)
    return p.parent / f".{p.stem}{TESTPOINT_SUFFIX}"


def is_testpoint_file(path: str | os.PathLike[str]) -> bool:
    """判断某路径是否为测试点伴生文件（用于从宏列表中排除）。"""
    name = Path(path).name
    return name.endswith(TESTPOINT_SUFFIX)


# ── 区间推导（纯函数，前后端共用同一套语义）────────────────────


def normalize_indices(indices: Iterable[Any]) -> List[int]:
    """把任意形态的测试点集合规整为「升序、去重、非负整数」列表。"""
    out: set[int] = set()
    for raw in indices or []:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            # 兼容 "3.0" / "3,4" 之类的脏数据
            try:
                n = int(float(str(raw).strip()))
            except (TypeError, ValueError):
                continue
        if n >= 0:
            out.add(n)
    return sorted(out)


def build_segments(indices: Sequence[Any], total: Optional[int] = None) -> List[Tuple[int, Optional[int]]]:
    """由测试点行号推导出要执行的区间列表（**左闭右闭，含两端**）。

    **两两配对**：第 1 个是「起点」、第 2 个是「终点」，第 3 个是下一个起点……
    成对的区间**两端都执行**，两条配对之间的中间部分**被跳过**。

    - 无测试点 → ``[]``（由调用方决定「全量运行」）
    - ``[5, 19, 40]``（0 基）→ ``[(5, 19), (40, None)]``   ← 执行 6~20 + 41~末尾
    - ``[5, 19, 40, 60]``    → ``[(5, 19), (40, 60)]``     ← 执行 6~20 + 41~61
    - ``[5]``                → ``[(5, None)]``             ← 落单 → 执行到末尾
    - ``total`` 为 None 时，末尾用 ``None`` 表示「到文件末尾」

    区间端点都是 **0 基行下标**且**包含在区间内**；这样"终点测试点"所在那一行
    本身也会被执行（测试点 19 → 1 基第 20 行会被执行到）。

    ``total`` 给定时会把测试点**夹取到 [0, total)**：宏被删短后遗留的越界
    测试点不会产生空区间或越界切片（等于自动忽略）。

    注意：Python 侧这里是 **0 基下标**；前端展示的行号是 1 基。
    引擎读文件时拿到的就是 0 基下标，因此本函数不做 +1/-1 换算。
    """
    bps = normalize_indices(indices)
    if not bps:
        return []

    if total is not None:
        total = max(0, int(total))
        bps = [b for b in bps if 0 <= b < total]
        if not bps:
            return []

    segments: List[Tuple[int, Optional[int]]] = []
    i = 0
    n = len(bps)
    while i < n:
        start = bps[i]
        if i + 1 < n:
            # 成对：终点 = 下一个测试点（**含**）
            end: Optional[int] = bps[i + 1]
            i += 2
        else:
            # 落单：从该点执行到末尾
            end = None
            i += 1
        if end is not None and end < start:
            # 理论上去重排序后不会出现；防御性跳过空区间
            continue
        segments.append((start, end))
    return segments


def format_segments_display(segments: Sequence[Sequence[Optional[int]]]) -> str:
    """把区间列表格式化成 1 基行号的展示文本。

    如 ``5~19 + 40~末尾``；若两段之间存在被跳过的部分，
    再追加提示：``5~19 + 40~末尾（跳过 20~39）``。
    """
    if not segments:
        return "全部"
    norm: List[Tuple[int, Optional[int]]] = []
    for seg in segments:
        start = seg[0] if len(seg) > 0 else None
        if start is None:
            continue
        end = seg[1] if len(seg) > 1 else None
        norm.append((int(start), int(end) if end is not None else None))
    if not norm:
        return "全部"

    parts: List[str] = []
    skipped: List[str] = []
    for i, (start, end) in enumerate(norm):
        s = start + 1                    # 0 基 → 1 基
        if end is None:
            parts.append(f"{s}~末尾")
        else:
            e = end + 1                  # 0 基 → 1 基；闭区间，终点测试点行含在内
            parts.append(f"{s}~{e}")
            if i + 1 < len(norm):
                # 本段终点 e 之后、下一段起点（1 基）之前即为跳过部分
                gap_start = e + 1
                gap_end = norm[i + 1][0]   # 下一段起点是 0 基 → 1 基即为其值
                if gap_end >= gap_start:
                    skipped.append(f"{gap_start}~{gap_end}")

    text = " + ".join(parts)
    if skipped:
        text += f"（跳过 {'、'.join(skipped)}）"
    return text


# ── 动作指纹（锚点）──────────────────────────────────────────
#
# 见模块 docstring「锚点（v2）」一节。要点：测试点记的是**动作**，行号只是提示。


def row_fingerprint(row: Any) -> str:
    """一行动作的稳定指纹（内容规范化后取 md5 前 16 位）。

    对同样的动作行一定得到同样的值；行被插到别处、整体平移都不影响。
    """
    try:
        canon = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        canon = str(row)
    return hashlib.md5(canon.encode("utf-8")).hexdigest()[:16]


def _resolve_one(point: Dict[str, Any], rows: Sequence[Any]) -> Optional[int]:
    """把一个测试点锚点解析成当前 ``rows`` 里的行下标；认不出返回 None。"""
    if not isinstance(point, dict):
        return None
    try:
        idx = int(point.get("index"))
    except (TypeError, ValueError):
        idx = -1

    fp = point.get("fp")
    if isinstance(fp, str) and fp:
        matches = [i for i, row in enumerate(rows) if row_fingerprint(row) == fp]
        if matches:
            # 同一动作重复出现时，取离原行号最近的那个：
            # 插入/删除会让行号整体平移，"最近"比"第 N 个"更稳。
            return min(matches, key=lambda i: abs(i - idx))

    if 0 <= idx < len(rows):
        return idx
    return None


def resolve_lines(macro_path: str | os.PathLike[str], rows: Sequence[Any]) -> List[int]:
    """按**锚点**把测试点解析成当前 ``rows`` 的行下标（0 基、升序去重）。

    这是"测试点绑定动作"的真正入口：宏被插入行 / 删除行 / 动作被挪位之后，
    只要该动作内容还在，就能重新找回它，而不是傻跟着旧行号。

    - v2 伴生文件（有 ``points``）→ 按 ``fp`` 定位，认不出才退回 ``index``；
    - v1 伴生文件（只有 ``lines``）→ 按行号处理（并夹取到合法范围）。

    ``rows`` 必须是**该宏文件自己的顶层行**（不做 import 展开）：
    这样父子宏各用各的行空间，配对不会串档。
    """
    data = load_raw(macro_path)
    total = len(rows)
    points = data.get("points")
    if isinstance(points, list) and points:
        out: set[int] = set()
        for p in points:
            idx = _resolve_one(p, rows)
            if idx is not None and 0 <= idx < total:
                out.add(idx)
        return sorted(out)
    return [i for i in load_lines(macro_path) if 0 <= i < total]


# ── 读写 ──────────────────────────────────────────────────────


def _empty_payload() -> Dict[str, Any]:
    return {"version": TESTPOINT_VERSION, "points": [], "lines": []}


def load_raw(macro_path: str | os.PathLike[str]) -> Dict[str, Any]:
    """读取原始 payload；文件不存在/损坏时返回空结构（不抛异常）。"""
    tp = testpoint_path_for(macro_path)
    try:
        if not tp.exists():
            return _empty_payload()
        text = tp.read_text(encoding="utf-8")
        data = json.loads(text)
        if not isinstance(data, dict):
            return _empty_payload()
        return data
    except Exception:  # noqa: BLE001
        return _empty_payload()


def load_lines(macro_path: str | os.PathLike[str]) -> List[int]:
    """读取测试点行号（0 基、升序去重）。文件不存在 → ``[]``。"""
    data = load_raw(macro_path)
    return normalize_indices(data.get("lines") or [])


def has_testpoints(macro_path: str | os.PathLike[str]) -> bool:
    return bool(load_lines(macro_path))


def save_lines(macro_path: str | os.PathLike[str], lines: Iterable[Any],
               rows: Optional[Sequence[Any]] = None,
               point_rows: Optional[Dict[Any, Any]] = None) -> Path:
    """写入测试点；``lines`` 为空则删除伴生文件。返回伴生文件路径。

    锚点（``points``）的指纹来源按优先级：

    1. ``point_rows``：``{行下标: 该行动作}`` —— **首选**。前端把"被标记的那几行
       当前内容"一起发过来，因此即便宏还没保存（内存与磁盘不一致），指纹也是对的。
    2. ``rows``：整个文件的顶层行列表，按行下标取指纹 —— 供程序化调用/测试使用。
    3. 两者都没有 → 只写 ``lines``（v2 但无锚点），仍等价于旧行为。

    ``lines`` 字段**始终同步写入**，供只认行号的旧读取方使用。
    """
    tp = testpoint_path_for(macro_path)
    norm = normalize_indices(lines)

    if not norm:
        try:
            if tp.exists():
                tp.unlink()
        except Exception:  # noqa: BLE001
            pass
        return tp

    payload: Dict[str, Any] = {
        "version": TESTPOINT_VERSION,
        "macro": Path(macro_path).name,
        "lines": norm,
        "comment": (
            "本文件由宏编辑器「测试点」功能自动维护。"
            "points 为测试点锚点：fp=动作内容指纹、index=保存时行号（0 基）；"
            "lines 为同一批行号，供旧版本兼容读取。"
            "执行语义：测试点两两配对（起点→终点），两对之间的部分被跳过；"
            "落单的最后一个起点执行到本文件末尾。"
            "删除本文件即等于清除该宏的所有测试点。"
        ),
    }

    points: List[Dict[str, Any]] = []
    if isinstance(point_rows, dict) and point_rows:
        # 键可能是 int 或 str（走 JSON 桥接时一定是 str）
        for i in norm:
            row = point_rows.get(i, point_rows.get(str(i)))
            if row is not None:
                points.append({"fp": row_fingerprint(row), "index": i})
    elif rows is not None:
        seq = list(rows)
        for i in norm:
            if 0 <= i < len(seq):
                points.append({"fp": row_fingerprint(seq[i]), "index": i})
    if points:
        payload["points"] = points

    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return tp


def clear(macro_path: str | os.PathLike[str]) -> bool:
    """删除测试点伴生文件。返回是否真的删除了。"""
    tp = testpoint_path_for(macro_path)
    try:
        if tp.exists():
            tp.unlink()
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


# ── 切片（供执行侧使用）──────────────────────────────────────


def slice_rows_by_testpoints(rows: Sequence[Any], testpoints: Sequence[Any]) -> Tuple[List[Any], List[Tuple[int, Optional[int]]]]:
    """按测试点把顶层行切成分段并拼接。

    区间为**左闭右闭**（含两端），故切片用 ``rows[start : end+1]``。

    返回 ``(拼接后的行列表, 实际区间列表)``。
    无测试点时原样返回 ``(list(rows), [])``。
    """
    segments = build_segments(testpoints, total=len(rows))
    if not segments:
        return list(rows), []

    sliced: List[Any] = []
    for start, end in segments:
        stop = len(rows) if end is None else min(end + 1, len(rows))
        sliced.extend(rows[start:stop])
    return sliced, segments
