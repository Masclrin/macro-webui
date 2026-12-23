# -*- coding: utf-8 -*-
"""控制类节点处理器（门面）。

实现已按职责拆分到**同级模块**（2026-10-11），本文件只做"导入聚合 + 注册"：

    control_common.py       共享叶子：条件源重算 / 分支停止 / 跳转目标解析 / COND_PORTS
    control_conditions.py   if/else、等待条件、多条件检测、状态机
    control_loops.py        计数循环、条件循环
    control_call_script.py  调用宏/脚本（含编译缓存）
    control_concurrency.py  fork / join / race（含核亲和）
    control_branch.py       goto、停止 / 暂停 / 恢复分支

**为什么保留本文件而不是改成包**：`automation.handlers.control` 这个模块路径被
`automation/handlers/__init__.py`（register_control）和 `automation/engine.py`
（`_clear_script_cache`）引用；保持"原路径仍是模块"可让调用方零改动，
也避免文件层级变化带来的路径类隐患。
"""
from automation.handlers.control_common import (  # noqa: F401
    COND_PORTS,
    _branch_stopped,
    _re_execute_condition_sources,
    _resolve_target_branch,
)
from automation.handlers.control_conditions import (  # noqa: F401
    _handle_if_else,
    _handle_seq_check,
    _handle_state_machine,
    _handle_wait_cond,
    parse_stages,
)
from automation.handlers.control_loops import (  # noqa: F401
    _handle_loop_count,
    _handle_loop_while,
)
from automation.handlers.control_call_script import (  # noqa: F401
    _clear_script_cache,
    _get_compiled_script,
    _handle_call_script_async,
    _handle_call_script_sync,
)
from automation.handlers.control_concurrency import (  # noqa: F401
    _cancel_join_targets,
    _handle_fork,
    _handle_join,
    _handle_race,
    _handle_race_win,
    _parse_affinity_config,
    _pick_branch_core,
    _resolve_join_targets,
    _trace_upstream_branches,
)
from automation.handlers.control_branch import (  # noqa: F401
    _handle_goto,
    _handle_pause_branch,
    _handle_resume_branch,
    _handle_stop_branch,
)


def register(handlers: dict):
    handlers["_handle_if_else"] = _handle_if_else
    handlers["_handle_loop_count"] = _handle_loop_count
    handlers["_handle_loop_while"] = _handle_loop_while
    handlers["_handle_call_script_sync"] = _handle_call_script_sync
    handlers["_handle_call_script_async"] = _handle_call_script_async
    handlers["_handle_wait_cond"] = _handle_wait_cond
    handlers["_handle_goto"] = _handle_goto
    handlers["_handle_seq_check"] = _handle_seq_check
    handlers["_handle_state_machine"] = _handle_state_machine
    handlers["_handle_fork"] = _handle_fork
    handlers["_handle_join"] = _handle_join
    handlers["_handle_race"] = _handle_race
    handlers["_handle_race_win"] = _handle_race_win
    handlers["_handle_stop_branch"] = _handle_stop_branch
    handlers["_handle_pause_branch"] = _handle_pause_branch
    handlers["_handle_resume_branch"] = _handle_resume_branch
