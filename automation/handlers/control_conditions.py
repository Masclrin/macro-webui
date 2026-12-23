# -*- coding: utf-8 -*-
"""条件类控制节点：if/else 分支、等待条件、多条件检测、状态机（含阶段解析）。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
"""

import time
import json
from automation.engine import _resolve_value, _execute_flow, _get_pause_event, ExecContext
from automation.compiler import ExecNode
from automation.handlers.control_common import (
    COND_PORTS, _branch_stopped, _re_execute_condition_sources,
)
from engine.precision import precise_sleep_v5 as precise_sleep


def _handle_if_else(node: ExecNode, ctx: ExecContext):
    _re_execute_condition_sources(node, ctx)
    data_sources = node.get_data_inputs("cond")
    conditions = []
    for src in data_sources:
        key = f"{src['source_node_id']}.{src['source_port']}"
        conditions.append(ctx.check_results.get(key, False))

    logic = node.params.get("logic", "AND")

    if not conditions:
        result = node.params.get("fallback", "false") == "true"
    elif logic == "AND":
        result = all(conditions)
    elif logic == "OR":
        result = any(conditions)
    elif logic == "NOT":
        result = not conditions[0] if conditions else True
    else:
        result = False

    ctx.check_results[f"{node.id}.result"] = result

    if result:
        _execute_flow(node.id, "true", ctx)
    else:
        _execute_flow(node.id, "false", ctx)
def _handle_wait_cond(node: ExecNode, ctx: ExecContext):
    timeout_ms = float(_resolve_value(node.params.get("timeout", 10000), ctx))
    interval_ms = float(_resolve_value(node.params.get("interval", 100), ctx))

    deadline = time.time() + timeout_ms / 1000.0
    while time.time() < deadline:
        if _branch_stopped(ctx):
            return
        _re_execute_condition_sources(node, ctx)
        data_sources = node.get_data_inputs("cond")
        conditions = [ctx.check_results.get(f"{src['source_node_id']}.{src['source_port']}", False)
                      for src in data_sources]
        if conditions and all(conditions):
            _execute_flow(node.id, "met", ctx)
            return
        precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

    _execute_flow(node.id, "timeout", ctx)
def _handle_seq_check(node: ExecNode, ctx: ExecContext):
    """多条件检测：等所有接入的条件同时为真才走 pass，否则按重试/超时走 fail。

    注意：本节点是"汇合门闸"（AND），不是"按顺序逐个检测"。
    """
    retry = node.params.get("retry", True)
    max_retries = int(_resolve_value(node.params.get("max_retries", 100), ctx))
    poll_interval = max(0.001, int(_resolve_value(node.params.get("poll_interval_ms", 100), ctx)) / 1000.0)
    # timeout_ms > 0 时以其为总超时；否则用"最大重试次数 × 轮询间隔"作为超时
    timeout_ms = float(_resolve_value(node.params.get("timeout_ms", 0), ctx))

    # 没接任何条件时永远不可能满足：直接报错走 fail，避免用户白等 10 秒
    if not node.get_data_inputs("cond"):
        ctx.log_error(
            "多条件检测: 未连接任何条件(cond)端口，已直接判失败。"
            "请把检测节点的 result 连到 cond 端口",
            node_id=node.id, error_type="param",
        )
        _execute_flow(node.id, "fail", ctx)
        return

    deadline = (time.time() + timeout_ms / 1000.0) if timeout_ms > 0 else None
    attempts = 0

    while True:
        if _branch_stopped(ctx):
            return
        _re_execute_condition_sources(node, ctx)
        data_sources = node.get_data_inputs("cond")
        conditions = [ctx.check_results.get(f"{src['source_node_id']}.{src['source_port']}", False)
                      for src in data_sources]
        if conditions and all(conditions):
            _execute_flow(node.id, "pass", ctx)
            return
        attempts += 1
        timed_out = deadline is not None and time.time() >= deadline
        if not retry or attempts >= max_retries or timed_out:
            _execute_flow(node.id, "fail", ctx)
            return
        precise_sleep(poll_interval, ctx.stop_event, pause_event=_get_pause_event(ctx))
def parse_stages(node_params, resolve_value=None):
    """解析状态机的阶段列表，产出结构化阶段。

    返回 ``[{"name": str, "cond_ref": str, "timeout_ms": float, "fail_state": str}, ...]``

    兼容规则（**旧脚本零改动**）：
      - ``stages`` 非空（list，或 JSON 字符串）→ 直接采用
      - ``stages`` 为空但旧 ``states``（"A→B→C"）非空 → **迁移**：按 ``→`` 切分，
        每项的 cond_ref/timeout_ms/fail_state 留空，即**逐项继承节点级配置**，
        行为与改造前完全一致
      - 阶段级字段为空 / 0 → 由调用方回退到节点级 ``cond`` / ``stage_timeout_ms`` /
        ``fail_state``

    ``resolve_value`` 可选：传 ``(v, ctx) => Any`` 的解析器，用于支持 `${变量}`。
    """
    def _rv(v):
        if resolve_value is None:
            return v
        try:
            return resolve_value(v)
        except Exception:  # noqa: BLE001 - 变量解析失败不该让节点崩掉
            return v

    def _mk(name, cond_ref="", timeout_ms=0, fail_state=""):
        return {
            "name": str(name).strip(),
            "cond_ref": str(cond_ref or "").strip(),
            "timeout_ms": float(timeout_ms or 0),
            "fail_state": str(fail_state or "").strip(),
        }

    raw = node_params.get("stages")
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            raw = None

    stages = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                name = str(_rv(item.get("name", ""))).strip()
                if not name:
                    continue
                stages.append(_mk(
                    name,
                    cond_ref=_rv(item.get("cond_ref", "")),
                    timeout_ms=_rv(item.get("timeout_ms", 0)),
                    fail_state=_rv(item.get("fail_state", "")),
                ))
            elif isinstance(item, str) and item.strip():
                stages.append(_mk(item))
    if stages:
        return stages

    # —— 旧格式迁移 ——
    states_str = _rv(node_params.get("states", ""))
    for chunk in str(states_str).split("→"):
        if chunk.strip():
            stages.append(_mk(chunk))
    return stages
def _handle_state_machine(node: ExecNode, ctx: ExecContext):
    """状态机：按阶段列表逐个推进，每个阶段用**自己的条件**判定能否前进。

    语义（M1 + M3）：
      - 阶段有效条件端口 = stages[i].cond_ref（空 → 节点级 ``cond``；非法名 → 回退 cond 并告警）
      - cond 为真 → 下一阶段；为假 → 有有效 fail_state 则回退，否则停在当前阶段等待
      - 阶段有效超时 = 阶段级 timeout_ms（>0）否则节点级 stage_timeout_ms
      - 未连接**任何**条件端口（cond / cond1..cond4）→ 明确报错并放行 done，不再死等
      - 每次状态迁移写一条 info 日志（排障不再只能靠猜卡在哪）
      - 对外发布 current_stage / stage_index，供其它节点读取"现在处于哪一阶段"

    M1（S-A 档）提供每阶段独立 timeout / fail_state；
    M3（S-B 档）新增每阶段独立条件 + 状态输出 + 迁移日志。
    """
    stages = parse_stages(node.params, lambda v: _resolve_value(v, ctx))
    poll_interval = max(0.001, int(_resolve_value(node.params.get("poll_interval_ms", 100), ctx)) / 1000.0)
    node_stage_timeout_ms = float(_resolve_value(node.params.get("stage_timeout_ms", 0), ctx))
    node_fail_state = _resolve_value(node.params.get("fail_state", ""), ctx)

    if not stages:
        ctx.log_warning("状态机: 状态列表为空，已直接放行", node_id=node.id)
        _execute_flow(node.id, "done", ctx)
        return

    if not any(node.get_data_inputs(p) for p in COND_PORTS):
        ctx.log_error(
            "状态机: 未连接任何条件端口（cond / cond1..cond4），已直接跳过。"
            "请把检测节点的 result 连到条件端口",
            node_id=node.id, error_type="param",
        )
        _execute_flow(node.id, "done", ctx)
        return

    stage_names = [s["name"] for s in stages]

    # —— 每阶段的有效条件端口 ——
    _warned_bad_port = set()
    stage_port = []
    for st in stages:
        raw = str(st.get("cond_ref") or "").strip()
        if not raw:
            stage_port.append("cond")
        elif raw in COND_PORTS:
            stage_port.append(raw)
        else:
            if raw not in _warned_bad_port:
                _warned_bad_port.add(raw)
                ctx.log_warning(
                    f"状态机: 未知的条件端口「{raw}」，已回退为 cond", node_id=node.id)
            stage_port.append("cond")

    _warned_fail_states = set()
    _warned_empty_port = set()

    def _resolve_fail_idx(stage_index):
        """阶段有效失败回退目标索引；未配置/填错返回 None。"""
        fail_state = stages[stage_index]["fail_state"] or str(node_fail_state or "")
        if not fail_state:
            return None
        try:
            idx = stage_names.index(fail_state)
        except ValueError:
            if fail_state not in _warned_fail_states:
                _warned_fail_states.add(fail_state)
                ctx.log_warning(
                    f"状态机: 失败回退阶段「{fail_state}」不在状态列表中，该设置已被忽略",
                    node_id=node.id,
                )
            return None
        return None if idx == stage_index else idx

    def _stage_timeout_ms(stage_index):
        t = stages[stage_index]["timeout_ms"]
        return t if t > 0 else node_stage_timeout_ms

    def _reset_deadline(stage_index):
        t = _stage_timeout_ms(stage_index)
        return (time.time() + t / 1000.0) if t > 0 else None

    def _publish(idx):
        """发布当前阶段。idx == len(stages) 表示已走完。"""
        name = stage_names[idx] if idx < len(stages) else ""
        ctx.safe_set_check_result(f"{node.id}.current_stage", name)
        ctx.safe_set_check_result(f"{node.id}.stage_index", str(idx))

    def _eval_cond(idx):
        """求当前阶段的条件值（该阶段引用的端口上所有条件取 AND）。"""
        port = stage_port[idx]
        if not node.get_data_inputs(port):
            if port not in _warned_empty_port:
                _warned_empty_port.add(port)
                ctx.log_warning(
                    f"状态机: 阶段「{stage_names[idx]}」引用的条件端口 {port} 未连接，"
                    f"该阶段条件恒为假",
                    node_id=node.id,
                )
            return False
        _re_execute_condition_sources(node, ctx, port)
        srcs = node.get_data_inputs(port)
        conds = [ctx.check_results.get(f"{s['source_node_id']}.{s['source_port']}", False)
                 for s in srcs]
        return all(conds) if conds else False

    def _label(idx):
        return stage_names[idx] if idx < len(stages) else "完成"

    current = 0
    stage_deadline = _reset_deadline(current)
    _publish(current)

    while current < len(stages):
        if _branch_stopped(ctx):
            return

        if _eval_cond(current):
            prev = current
            current += 1
            _publish(current)
            ctx.log_info(
                f"状态机: 「{stage_names[prev]}」→「{_label(current)}」（条件满足）",
                node_id=node.id,
            )
            if current < len(stages):
                stage_deadline = _reset_deadline(current)
            continue

        fail_idx = _resolve_fail_idx(current)

        if stage_deadline is not None and time.time() >= stage_deadline:
            # 阶段超时按"失败"处理：能回退就回退，否则前进 —— 保证一定取得进展
            prev = current
            ctx.log_warning(
                f"状态机: 阶段「{stage_names[current]}」等待超时", node_id=node.id)
            current = fail_idx if fail_idx is not None else current + 1
            _publish(current)
            ctx.log_info(
                f"状态机: 「{stage_names[prev]}」→「{_label(current)}」（阶段超时）",
                node_id=node.id,
            )
            if current < len(stages):
                stage_deadline = _reset_deadline(current)
        elif fail_idx is not None:
            prev = current
            current = fail_idx
            stage_deadline = _reset_deadline(current)
            _publish(current)
            ctx.log_info(
                f"状态机: 「{stage_names[prev]}」→「{stage_names[current]}」（条件不满足·回退）",
                node_id=node.id,
            )
        # else: 条件不满足且无有效回退 → 停在当前阶段继续等待（保留 deadline）

        # 固定步进式轮询：等待类分支一律 sleep，杜绝忙等 100% CPU
        if current < len(stages) and not _branch_stopped(ctx):
            precise_sleep(poll_interval, ctx.stop_event, pause_event=_get_pause_event(ctx))

    _execute_flow(node.id, "done", ctx)
