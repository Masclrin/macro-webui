# -*- coding: utf-8 -*-
"""执行引擎门面（实现已按职责拆到 automation/runtime/，此处仅重导出）。

> 2026-10-13 拆分（engine.py 1427 行 → 本文件），方案见
> `docs/规划/上帝文件拆分方案.md` §2.5 / §2.10。
> M6（T3-6 递归派发改迭代）先行完成后，本拆分才是纯搬运。

拆分结构::

    runtime/logging.py       NodeLogger / BusinessException
    runtime/context.py       Scope / BranchContext / ExecContext / AsyncTask / TaskPool
                             + _thread_local / _get_old_engine / PROFILE_PRESETS
    runtime/values.py        _resolve_value / _BUILTIN_VARIABLES（变量与书签解析）
    runtime/node_support.py  _get_hwnd / const 预注册 / _has_output_port
    runtime/flow_graph.py    流程后代收集 / _GotoSignal / _reset_goto_region
    runtime/branch_utils.py  fork 后代 / _reset_body_nodes / _cancel_child_scopes / _get_pause_event
    runtime/plugin_node.py   _handle_plugin_node（插件节点路由）
    runtime/input_sim.py     键鼠模拟底层
    runtime/scheduler.py     图执行主循环（派发栈 / goto / 节点执行 / execute_graph）

为什么不放 engine.py 同级而用 runtime/ 子包：§2.5 既定目标即该包内的模块；
包内没有任何模块使用 ``dirname(__file__)`` 做定位（§2.8 位置依赖清单不涉及），
提升层级不影响行为。``automation.engine`` 模块路径本身不变，
handlers / tests / bridge / ``automation/__init__`` 全部导入方零改动。

本文件为**门面**：只做重导出，不含任何业务逻辑。
等价性由 ``tools/verify_engine_split.py``（AST 逐字节对比拆分前提交）与
``automation/tests/test_engine_facade.py``（重导出契约 + 真实驱动）锁定。

注意：``_old_engine_module`` 不在此重导出——它会在 ``_get_old_engine`` 里被
**重新绑定**，门面上的快照会过期；需要旧引擎的代码一律走 ``_get_old_engine()``。
"""
from __future__ import annotations

# ── 日志 ────────────────────────────────────────────────
from automation.runtime.logging import (  # noqa: F401
    BusinessException,
    NodeLogger,
    _node_logger_run_counter,
)

# ── 执行上下文 / 并发原语 / 旧引擎桥接 / 执行档案 ──────────
from automation.runtime.context import (  # noqa: F401
    Scope,
    BranchContext,
    ExecContext,
    AsyncTask,
    TaskPool,
    _thread_local,
    _old_engine_lock,
    _get_old_engine,
    PROFILE_PRESETS,
)

# ── 变量与书签解析 ──────────────────────────────────────
from automation.runtime.values import (  # noqa: F401
    _BUILTIN_VARIABLES,
    _resolve_value,
)

# ── 节点辅助 ────────────────────────────────────────────
from automation.runtime.node_support import (  # noqa: F401
    _get_hwnd,
    _predefine_const_nodes,
    _get_const_out_var_name,
    _has_output_port,
)

# ── 流程图 / goto 区域 ──────────────────────────────────
from automation.runtime.flow_graph import (  # noqa: F401
    _collect_flow_descendants,
    _GotoSignal,
    _collect_all_flow_descendants,
    _reset_goto_region,
)

# ── 分支 / 循环体辅助 ───────────────────────────────────
from automation.runtime.branch_utils import (  # noqa: F401
    _get_active_fork_descendant_nodes,
    _reset_body_nodes,
    _cancel_child_scopes,
    _get_pause_event,
)

# ── 插件节点路由 ────────────────────────────────────────
from automation.runtime.plugin_node import _handle_plugin_node  # noqa: F401

# ── 键鼠模拟底层 ────────────────────────────────────────
from automation.runtime.input_sim import (  # noqa: F401
    _send_key,
    _send_click,
    _do_click,
    _interpolated_move,
    _get_cursor_pos,
)

# ── 图执行主循环与调度辅助 ──────────────────────────────
from automation.runtime.scheduler import (  # noqa: F401
    execute_graph,
    _DATA_RECURSION_LIMIT,
    _pending_data_sources,
    _ensure_data_inputs,
    _GOTO_TOP_GUARD,
    _MAX_GOTO_ITERATIONS,
    _FlowFrame,
    _NodeFrame,
    _CallFrame,
    _dispatch_stack,
    _drive_stopped,
    _dispatch_step,
    _drive_dispatch,
    _drive_until_mark,
    _drive_with_goto_trampoline,
    _execute_flow_guarded,
    _execute_flow,
    _restart_from_goto,
    _run_handler_phase,
    _run_node_frame,
    _execute_node_inline,
    _execute_node,
)

# ── 编译期类型（原 engine.py 经 compiler 导入并再导出） ────
from automation.compiler import ExecGraph, ExecNode  # noqa: F401

# ── 原 engine.py 模块级导入的名字（保持命名空间一致） ──────
import os  # noqa: F401
import random  # noqa: F401
import re  # noqa: F401
import sys  # noqa: F401
import time  # noqa: F401
import threading  # noqa: F401
import traceback  # noqa: F401
from engine.precision import (  # noqa: F401
    precise_sleep_v5 as precise_sleep,
    boost_process_priority,
    boost_thread_priority,
    set_thread_affinity,
    clear_thread_affinity,
    get_system_cpu_info,
    auto_warmup,
)
from engine.input_sendinput import (  # noqa: F401
    get_vk,
    set_cursor_pos,
    send_click_sendinput,
    send_key_sendinput,
    send_scroll_sendinput,
    release_all_modifiers,
    InterceptionSession,
)
