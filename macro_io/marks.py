# -*- coding: utf-8 -*-
"""动作行颜色标记（highlight marks）持久化。

设计取向：**和测试点完全同一套思路** ——
    · 不改动宏文件一个字节：标记存在宏同目录的伴生隐藏文件
      ``.<stem>.macrostyl.json``；
    · 按「完整指纹 fp + 稳定指纹 sfp + 上下文 ctx + 同指纹序号 ord」四重锚点定位：
      行被插入/删除/拖动/大面积改写后仍能找回原动作，重复动作也不再错行；
    · 只是视觉辅助，**不参与执行**，删掉伴生文件即等于清空全部标记。

与 ``.macrotest.json`` 分开存的原因：
    1) 测试点会影响执行切片，标记不会 —— 混在一起会让"改个颜色"也把测试点
       缓存标脏（引擎按伴生文件 mtime 判过期），白白触发重编译；
    2) 标记写入远比测试点频繁（随手标色），单独文件便于各自去抖/失败隔离；
    3) 语义清晰：``.macrotest.json`` = 执行配置，``.macrostyl.json`` = 阅读辅助。

文件结构（v1）::

    {
      "version": 1,
      "macro": "连招.json",
      "marks": [
        {"path": [3, 1], "fp": "9f2c…", "color": "red", "label": "kd+w"}
      ]
    }

    path  : 保存时的动作路径（数组，loop 内部为 [i, j, ...]）
    fp    : 该动作内容指纹（与 macro_io.testpoints.row_fingerprint 同算法）
    color : 语义色 id（见 MARK_COLORS），前端负责具体色值
    label : 人类可读摘要，仅供排查时看，不参与匹配

本模块零第三方依赖，可独立导入。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# 伴生文件后缀：.<stem>.macrostyl.json
MARK_SUFFIX = ".macrostyl.json"
MARK_VERSION = 2  # v2：四重锚点（fp + 稳定指纹 + 上下文 + 同指纹序号），兼容读取 v1

# 允许的色板 id（前端 CSS 里一一对应；不在这里塞具体色值，主题切换由 CSS 负责）
MARK_COLORS = ("red", "orange", "yellow", "green", "blue", "purple")


# ── 文件名 ────────────────────────────────────────────────────

def mark_path_for(macro_path: str | os.PathLike[str]) -> Path:
    """返回某宏文件对应的标记伴生文件路径。

    ``宏/录制宏/连招.json`` → ``宏/录制宏/.连招.macrostyl.json``
    """
    p = Path(macro_path)
    return p.parent / f".{p.stem}{MARK_SUFFIX}"


def is_mark_file(path: str | os.PathLike[str]) -> bool:
    return Path(path).name.endswith(MARK_SUFFIX)


# ── 指纹 ──────────────────────────────────────────────────────
#
# 直接复用测试点模块的算法，保证"同一个动作"在两套伴生文件里算出同样的 fp。
# 若拿不到（极端情况下 sys.path 不全），退化为本地实现，公式保持一致。

def _fingerprint(row: Any) -> str:
    try:
        from macro_io.testpoints import row_fingerprint  # 惰性导入，避免循环
        return row_fingerprint(row)
    except Exception:  # noqa: BLE001
        import hashlib
        try:
            canon = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            canon = str(row)
        return hashlib.md5(canon.encode("utf-8")).hexdigest()[:16]


# ── 树遍历：把每行动作连同路径摊平 ────────────────────────────

def iter_rows_with_path(rows: Sequence[Any], parent_path: Optional[List[int]] = None) -> Iterable[tuple]:
    """深度优先摊平动作树：``(path, action)``。

    容器动作（loop / pack）会先产出自身，再下钻它的块（``action[2]``）。
    """
    base = list(parent_path or [])
    for idx, action in enumerate(rows or []):
        path = base + [idx]
        yield path, action
        if (isinstance(action, list) and len(action) >= 3 and action[0] in ("loop", "pack")
                and isinstance(action[2], list)):
            yield from iter_rows_with_path(action[2], path)


def _path_distance(a: Sequence[int], b: Sequence[int]) -> tuple:
    """路径"接近程度"排序键：先比层数差，再逐段比下标差。"""
    a = list(a or [])
    b = list(b or [])
    diff = sum(abs((a[i] if i < len(a) else 0) - (b[i] if i < len(b) else 0)) for i in range(max(len(a), len(b))))
    return (abs(len(a) - len(b)), diff)


def _stable_signature(row: Any) -> str:
    """稳定指纹：只看指令和"身份参数"，忽略延时/次数等随手会改的数字。

    用途：动作内容被编辑后，完整 fp 认不出，但"这行还是 kd a"这件事没变。
    """
    if isinstance(row, dict):
        return "raw:" + str(row.get("__raw", ""))[:80]
    if not isinstance(row, list) or not row:
        return ""
    cmd = str(row[0]).strip().lower()
    args: List[str] = []
    for value in row[1:]:
        if isinstance(value, (list, dict)):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            continue  # 数字几乎都是参数（延时/次数/坐标），不作为身份
        text = str(value).strip()
        if text:
            args.append(text[:40])
        if len(args) >= 2:
            break
    return "|".join([cmd] + args)


def _anchor_index(rows: Sequence[Any]) -> Dict[tuple, Dict[str, Any]]:
    """给当前每一行算好 fp / 稳定指纹 / 上下文 / 同指纹序号。"""
    flat = list(iter_rows_with_path(rows))
    infos: Dict[tuple, Dict[str, Any]] = {}
    groups: Dict[str, List[tuple]] = {}
    for path, action in flat:
        fp = _fingerprint(action)
        infos[tuple(path)] = {
            "action": action,
            "fp": fp,
            "sfp": _stable_signature(action),
        }
        groups.setdefault(fp, []).append(tuple(path))
    for fp, paths in groups.items():
        for i, path in enumerate(paths):
            infos[path]["ord"] = i
            infos[path]["same_fp_count"] = len(paths)
    keys = [tuple(p) for p, _ in flat]
    for i, path in enumerate(keys):
        ctx = []
        for offset in (-2, -1, 1, 2):
            j = i + offset
            ctx.append(infos[keys[j]]["sfp"] if 0 <= j < len(keys) else "")
        infos[path]["ctx"] = ctx
    return infos


def _context_mismatch(saved: Any, current: Sequence[str]) -> int:
    """saved ctx = [前2, 前1, 后1, 后2]；上下文对得上加 0 分，对不上加 1 分。"""
    if not isinstance(saved, (list, tuple)):
        return 2
    saved = list(saved) + [""] * (4 - len(saved))
    return sum(1 for i in range(4) if saved[i] and saved[i] != current[i])


# ── 解析：把 mark 锚点还原成当前 rows 里的路径 ─────────────────

def resolve_marks(rows: Sequence[Any], marks: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把已保存的 mark 锚点解析成**当前 rows** 里的路径（v2 多锚点匹配）。

    v1 只靠「完整 fp + 最近 path」：宏里重复的相同动作极多（实测 .RawInput_蒸火
    里同一条 kd F13 出现 3 次），大幅增删后 fp 命中多个候选就会贴错行；一旦 fp
    认不出又退回旧 path，插删之后必然错行甚至越界丢失。

    v2 用四重锚点联合判定，按强度排序：
      1. 完整 fp 命中（内容没变）——重复时用「同指纹序号 + 上下文学指纹」消歧；
      2. 稳定指纹 sfp 命中（指令/主要参数没变，改的只是延时、次数等）——再用上下文与路径距离打分；
      3. 都没有 → 只接受原路径附近的近距离行，绝不把颜色甩到全表别处；
      4. 每条标记只占一个行；候选被占用时顺延到次优，不再静默 dedup 丢标记。
    """
    infos = _anchor_index(rows)
    all_paths = list(infos.keys())
    out: List[Dict[str, Any]] = []
    used = set()

    for m in marks or []:
        if not isinstance(m, dict):
            continue
        color = str(m.get("color") or "").strip().lower()
        if color not in MARK_COLORS:
            continue
        raw_path = m.get("path")
        try:
            saved_path = [int(x) for x in raw_path] if isinstance(raw_path, list) else []
        except (TypeError, ValueError):
            saved_path = []
        fp = m.get("fp") if isinstance(m.get("fp"), str) else ""
        sfp = str(m.get("sfp") or "")
        saved_ctx = m.get("ctx")
        try:
            saved_ord = int(m.get("ord")) if m.get("ord") is not None else None
        except (TypeError, ValueError):
            saved_ord = None

        candidates = [p for p in all_paths if fp and infos[p]["fp"] == fp]
        stage = 0 if candidates else 1
        if not candidates:
            candidates = [p for p in all_paths if sfp and infos[p]["sfp"] == sfp]
        if not candidates:
            candidates = list(all_paths)
            stage = 2

        def rank(path: tuple) -> tuple:
            info = infos[path]
            if stage == 0:
                ord_pen = 0 if saved_ord is None else min(abs(info["ord"] - saved_ord), 9)
                ctx_pen = _context_mismatch(saved_ctx, info["ctx"])
            elif stage == 1:
                ord_pen = 0
                ctx_pen = _context_mismatch(saved_ctx, info["ctx"])
            else:
                ord_pen = 9
                ctx_pen = 9
            dist = _path_distance(path, saved_path)
            cmd_pen = 0
            if sfp and stage != 0:
                cmd_pen = 0 if info["sfp"].split("|")[0] == sfp.split("|")[0] else 1
            return (stage, ord_pen, ctx_pen, cmd_pen, dist[0], dist[1])

        candidates.sort(key=rank)
        chosen = None
        for path in candidates:
            if path in used:
                continue
            r = rank(path)
            if stage == 2 and (r[4] > 0 or r[5] > 2):
                # 内容全变了还离原位置很远 → 那个动作多半真被删了，不要乱贴色
                break
            chosen = path
            break
        if chosen is None:
            continue
        used.add(chosen)
        info = infos[chosen]
        out.append({
            "path": list(chosen),
            "color": color,
            "label": str(m.get("label") or ""),
            "fp": info["fp"],
            "sfp": info["sfp"],
            "ord": info["ord"],
            "ctx": info["ctx"],
        })
    return out


# ── 读写 ──────────────────────────────────────────────────────

def load_raw(macro_path: str | os.PathLike[str]) -> Dict[str, Any]:
    tp = mark_path_for(macro_path)
    try:
        if not tp.exists():
            return {"version": MARK_VERSION, "marks": []}
        data = json.loads(tp.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"version": MARK_VERSION, "marks": []}
        return data
    except Exception:  # noqa: BLE001
        return {"version": MARK_VERSION, "marks": []}


def load_marks(macro_path: str | os.PathLike[str], rows: Sequence[Any]) -> List[Dict[str, Any]]:
    """读取并解析某宏的标记（rows 必须是该宏自己的顶层行）。"""
    return resolve_marks(rows, load_raw(macro_path).get("marks") or [])


def _row_label(action: Any) -> str:
    """给标记存一份人类可读摘要，方便直接看 json 排查。"""
    try:
        if isinstance(action, list) and action:
            return " ".join(str(x) for x in action[:3])[:60]
        return str(action)[:60]
    except Exception:  # noqa: BLE001
        return ""


def save_marks(macro_path: str | os.PathLike[str], entries: Sequence[Dict[str, Any]],
               rows: Optional[Sequence[Any]] = None) -> Path:
    """写入标记（v2 四重锚点）。

    ``entries``：``[{"path": [...], "color": "...", "row": 该行动作内容(可选)}]``。
    ``rows``：编辑器当前完整行（含未保存改动）。强烈建议传入 —— 这样写盘和
    读盘用的是同一份数据，彻底消除「内存归一化 vs 磁盘原始行」的指纹漂移。
    ``entries`` 为空 → 删除伴生文件。
    """
    tp = mark_path_for(macro_path)

    disk_rows: Optional[List[Any]] = None
    disk_flat: Optional[Dict[tuple, Any]] = None

    def _disk_action(path: Sequence[int]) -> Any:
        nonlocal disk_rows, disk_flat
        if disk_flat is None:
            from macro_io.parser_rows import load_macro_rows_with_notes
            disk_rows = list(load_macro_rows_with_notes(macro_path))
            disk_flat = {tuple(p): a for p, a in iter_rows_with_path(disk_rows)}
        return disk_flat.get(tuple(path))

    index_rows = list(rows) if rows is not None else None
    if index_rows is None:
        if disk_rows is None:
            from macro_io.parser_rows import load_macro_rows_with_notes
            try:
                disk_rows = list(load_macro_rows_with_notes(macro_path))
            except Exception:  # noqa: BLE001
                disk_rows = []
        index_rows = disk_rows
    anchor_index = _anchor_index(index_rows)

    marks: List[Dict[str, Any]] = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        color = str(e.get("color") or "").strip().lower()
        if color not in MARK_COLORS:
            continue
        raw_path = e.get("path")
        if not isinstance(raw_path, list) or not raw_path:
            continue
        try:
            path = [int(x) for x in raw_path]
        except (TypeError, ValueError):
            continue
        if any(i < 0 for i in path):
            continue

        row = e.get("row", None)
        if row is None:
            try:
                row = _disk_action(path)
            except Exception:  # noqa: BLE001
                row = None
        item: Dict[str, Any] = {"path": path, "color": color}
        if row is not None:
            try:
                item["fp"] = _fingerprint(row)
                item["sfp"] = _stable_signature(row)
                item["label"] = _row_label(row)
            except Exception:  # noqa: BLE001
                pass
        anchor = anchor_index.get(tuple(path))
        if anchor:
            item["ord"] = anchor["ord"]
            item["ctx"] = anchor["ctx"]
        marks.append(item)

    if not marks:
        try:
            if tp.exists():
                tp.unlink()
        except Exception:  # noqa: BLE001
            pass
        return tp

    payload = {
        "version": MARK_VERSION,
        "macro": Path(macro_path).name,
        "comment": (
            "本文件由宏编辑器「行标记」功能自动维护：仅用于阅读辅助，不参与宏执行。"
            "marks 每项 path=保存时路径、fp=完整内容指纹、sfp=稳定指纹（忽略延时等易变数字）、"
            "ord=同指纹内的序号、ctx=上下文学指纹；读取时四重锚点联合定位，大幅改动也不易错行。"
            "color=语义色 id。删除本文件即清除该宏的所有行标记。"
        ),
        "marks": marks,
    }
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return tp


def clear(macro_path: str | os.PathLike[str]) -> bool:
    tp = mark_path_for(macro_path)
    try:
        if tp.exists():
            tp.unlink()
            return True
    except Exception:  # noqa: BLE001
        pass
    return False
