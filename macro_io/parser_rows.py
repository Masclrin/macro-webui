# -*- coding: utf-8 -*-
"""宏文件行解析 / 序列化（2026-10-12 从 macro_io/parser.py 拆出，门面见 parser.py）。

含宽松 JSON 引导：把仓库根目录插入 sys.path 后导入 lenient_json
（容忍宏文件里多余的结尾逗号 / 缺失的逗号 / 注释）。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List


# 宽松 JSON（容忍宏文件里多余的结尾逗号 / 缺失的逗号 / 注释）
_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)
try:
    from lenient_json import loads_lenient as _loads_lenient
except Exception:  # noqa: BLE001
    _loads_lenient = None


def _is_note_row(row: Any) -> bool:
    return isinstance(row, list) and len(row) >= 1 and str(row[0]).strip().lower() == "note"


def _is_raw_row(row: Any) -> bool:
    """未被识别的原始行：以 {"__raw": "<原始文本>"} 形式保留，保存时原样写回。"""
    return isinstance(row, dict) and isinstance(row.get("__raw"), str)


def _clean_comment_text(token: str) -> str:
    text = str(token)
    if text.startswith("//"):
        return text[2:].strip()
    if text.startswith("/*") and text.endswith("*/"):
        inner = text[2:-2]
        lines = [ln.strip() for ln in inner.splitlines()]
        return " ".join([ln for ln in lines if ln]).strip()
    return text.strip()


def _tokenize_macro_top_level(raw: str) -> List[Dict[str, str]]:
    tokens: List[Dict[str, str]] = []
    n = len(raw)
    start = raw.find("[")
    if start < 0:
        return tokens

    i = start + 1
    while i < n:
        while i < n and raw[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if raw[i] == "]":
            break

        if raw.startswith("//", i):
            j = raw.find("\n", i)
            if j < 0:
                j = n
            tokens.append({"kind": "comment", "text": raw[i:j]})
            i = j
            continue

        if raw.startswith("/*", i):
            j = raw.find("*/", i + 2)
            if j < 0:
                j = n - 2
            tokens.append({"kind": "comment", "text": raw[i:j + 2]})
            i = j + 2
            continue

        value_start = i
        in_string = False
        escaped = False
        quote = '"'
        depth = 0

        while i < n:
            ch = raw[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    in_string = False
                i += 1
                continue

            if ch in ('"', "'"):
                in_string = True
                quote = ch
                i += 1
                continue

            if depth == 0 and (raw.startswith("//", i) or raw.startswith("/*", i)):
                break

            if ch in "[{":
                depth += 1
                i += 1
                continue

            if ch in "]}":
                if depth > 0:
                    depth -= 1
                    i += 1
                    # 顶层值（数组/对象）配对闭合即结束本 token。
                    # 这样即使两条动作之间漏写逗号，也不会被合并成同一个 token。
                    if depth == 0:
                        break
                    continue
                break

            if ch == "," and depth == 0:
                break

            i += 1

        value_text = raw[value_start:i].strip()
        if value_text:
            tokens.append({"kind": "value", "text": value_text})

        while i < n and raw[i] in " \t\r\n":
            i += 1

        while i < n and (raw.startswith("//", i) or raw.startswith("/*", i)):
            if raw.startswith("//", i):
                j = raw.find("\n", i)
                if j < 0:
                    j = n
                tokens.append({"kind": "comment", "text": raw[i:j]})
                i = j
            else:
                j = raw.find("*/", i + 2)
                if j < 0:
                    j = n - 2
                tokens.append({"kind": "comment", "text": raw[i:j + 2]})
                i = j + 2

            while i < n and raw[i] in " \t\r\n":
                i += 1

        if i < n and raw[i] == ",":
            i += 1

    return tokens


def load_macro_rows_with_notes(path: Path) -> List[List[Any]]:
    raw = path.read_text(encoding="utf-8")
    rows: List[List[Any]] = []
    for token in _tokenize_macro_top_level(raw):
        if token["kind"] == "comment":
            text = _clean_comment_text(token["text"])
            if text:
                rows.append(["note", text])
            continue

        if token["kind"] != "value":
            continue

        try:
            parsed = _loads_lenient(token["text"]) if _loads_lenient is not None else json.loads(token["text"])
        except Exception:
            # 解析失败不再静默丢弃：保留原始文本，前端可原文编辑，避免保存时丢数据
            rows.append({"__raw": token["text"]})
            continue

        if isinstance(parsed, list):
            rows.append(parsed)
        else:
            # 顶层不是数组（宏只接受数组指令）→ 同样保留原文而非丢弃
            rows.append({"__raw": token["text"]})

    return rows


def _normalize_rows_for_save(rows: List[List[Any]]) -> List[List[Any]]:
    normalized: List[List[Any]] = []
    for row in rows:
        if _is_raw_row(row):
            text = str(row.get("__raw", "")).strip()
            if text:
                normalized.append({"__raw": text})
            continue
        if not isinstance(row, list) or not row:
            continue

        cmd = str(row[0]).strip().lower()
        if cmd == "note":
            text = str(row[1]).strip() if len(row) >= 2 else ""
            if text:
                normalized.append(["note", text])
            continue

        if cmd == "loop" and len(row) >= 3 and isinstance(row[2], list):
            count = max(1, int(float(row[1])) if len(row) >= 2 else 1)
            block = _normalize_rows_for_save(row[2])
            normalized.append(["loop", count, block])
            continue

        # 动作包：["pack", "名称", [子动作...]] —— 结构与 loop 同形，名称原样保留
        if cmd == "pack" and len(row) >= 3 and isinstance(row[2], list):
            name = str(row[1]) if len(row) >= 2 else ""
            block = _normalize_rows_for_save(row[2])
            normalized.append(["pack", name, block])
            continue

        normalized.append(row)

    return normalized


def _serialize_rows_with_notes(rows: List[List[Any]], indent_level: int = 1) -> List[str]:
    pad = "    " * indent_level
    lines: List[str] = []
    action_rows = [row for row in rows if not _is_note_row(row)]
    action_index = 0

    for row in rows:
        if _is_note_row(row):
            text = str(row[1]).strip() if len(row) >= 2 else ""
            if text:
                lines.append(f"{pad}// {text}")
            continue

        action_index += 1
        comma = "," if action_index < len(action_rows) else ""

        if _is_raw_row(row):
            # 原文行：原样写回（去掉可能残留的行尾逗号，统一由序列化补逗号）
            raw_text = str(row.get("__raw", "")).strip().rstrip(",").rstrip()
            if raw_text:
                lines.append(f"{pad}{raw_text}{comma}")
            continue

        cmd = str(row[0]).strip().lower() if row else ""
        if cmd == "loop" and len(row) >= 3 and isinstance(row[2], list):
            count = max(1, int(float(row[1])) if len(row) >= 2 else 1)
            block = row[2]
            if not block:
                lines.append(f"{pad}[\"loop\",{count},[]]{comma}")
            else:
                lines.append(f"{pad}[\"loop\",{count},[")
                lines.extend(_serialize_rows_with_notes(block, indent_level + 1))
                lines.append(f"{pad}]]{comma}")
            continue

        if cmd == "pack" and len(row) >= 3 and isinstance(row[2], list):
            name_json = json.dumps(str(row[1]) if len(row) >= 2 else "", ensure_ascii=False)
            block = row[2]
            if not block:
                lines.append(f"{pad}[\"pack\",{name_json},[]]{comma}")
            else:
                lines.append(f"{pad}[\"pack\",{name_json},[")
                lines.extend(_serialize_rows_with_notes(block, indent_level + 1))
                lines.append(f"{pad}]]{comma}")
            continue

        lines.append(f"{pad}{json.dumps(row, ensure_ascii=False, separators=(',', ':'))}{comma}")

    return lines


def save_macro_rows_with_notes(path: Path, rows: List[List[Any]]) -> None:
    normalized = _normalize_rows_for_save(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["["]
    lines.extend(_serialize_rows_with_notes(normalized, indent_level=1))
    lines.append("]")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
