# -*- coding: utf-8 -*-
"""调用宏/脚本节点：脚本编译缓存（含失效）与同步/异步调用。

从 `automation/handlers/control.py` **原样搬运**（2026-10-11），行为不变。
"""

import os
import threading
from automation.engine import _resolve_value, _execute_flow, _get_old_engine, _execute_flow_guarded, _get_pause_event, ExecContext
from automation.compiler import ExecNode
from engine.precision import precise_sleep_v5 as precise_sleep


_script_compile_cache = {}
_script_cache_lock = threading.Lock()
def _get_compiled_script(path, oe):
    cache_key = (path, os.path.getmtime(path))
    with _script_cache_lock:
        cached = _script_compile_cache.get(cache_key)
        if cached is not None:
            return cached

    # 测试点切片已由 oe.load_macro_from_file **内部**完成（import 展开之前、按文件独立配对）。
    # ⚠️ 这里**不要**再二次切片：那会拿"展开后的动作列表"去套"本文件行号"，宏里一带 import 就切错段。
    script = oe.load_macro_from_file(path)
    compiled = oe.compile_macro(script)
    compiled = oe.batch_compiled_macro(compiled)

    with _script_cache_lock:
        _script_compile_cache[cache_key] = compiled
    return compiled
def _clear_script_cache():
    with _script_cache_lock:
        _script_compile_cache.clear()
def _handle_call_script_sync(node: ExecNode, ctx: ExecContext):
    path = _resolve_value(node.params.get("path", ""), ctx)
    if not path or not os.path.exists(path):
        print(f"[新引擎] 宏文件不存在: {path}")
        ctx.log_error(f"宏文件不存在: {path}", node_id=node.id, error_type="system")
        ctx.log_warning("宏文件不存在，继续执行后续节点", node_id=node.id)
        _execute_flow(node.id, "next", ctx)
        return

    _oe = _get_old_engine()
    compiled = _get_compiled_script(path, _oe)

    # 节点级 standby/RTSS 覆盖：inherit=读全局; on=强制启用; off=强制关闭
    standby_override = node.params.get("standby_override", "inherit")
    if standby_override not in ("on", "off", "inherit"):
        standby_override = "inherit"
    rtss_override = node.params.get("rtss_override", "inherit")
    if rtss_override not in ("on", "off", "inherit"):
        rtss_override = "inherit"

    opts = {
        "speed_factor": float(node.params.get("speed_factor", 1.0)),
        "timeline_mode": node.params.get("timeline_mode", "absolute"),
        "random_delay": node.params.get("random_delay", False),
        "auto_release_modifiers": False,
        "standby_override": standby_override,
        "rtss_override": rtss_override,
    }

    macro_name = os.path.basename(path)

    # Standby 分支决策：on=强制尝试; inherit=读全局 ENABLE_STANDBY_ENGINE; off=跳过
    use_standby = (standby_override == "on") or (
        standby_override == "inherit" and getattr(_oe, "ENABLE_STANDBY_ENGINE", False)
        and _oe._standby_available())

    if len(compiled) <= 2:
        # 短宏路径同样应用 speed_factor (帧延迟 delay<0 不走 precise_sleep, 由语义保证)
        # 短宏不走 standby（standby 需要 submit_timeline 开销大于收益）
        sf = max(0.05, float(opts.get("speed_factor", 1.0)))
        for func, delay, _, _, _ in compiled:
            if ctx.stop_event.is_set():
                break
            if func:
                try:
                    func()
                except Exception as e:
                    print(f"[新引擎] 同步闭包执行出错: {e}")
            # 仅对 ms 延迟 (delay>0) 应用倍速; 帧延迟 (delay<0) 此路径无法处理, 跳过
            if delay > 0:
                precise_sleep(delay / sf, ctx.stop_event, pause_event=_get_pause_event(ctx))
    elif use_standby:
        try:
            ok = _oe._execute_via_standby(compiled, ctx.stop_event, macro_name, opts)
            if ok:
                _execute_flow(node.id, "next", ctx)
                return
            if not getattr(_oe, "STANDBY_FALLBACK_ON_FAIL", True):
                print(f"[新引擎] standby 执行失败且未启用回退, 终止宏: {macro_name}")
                _execute_flow(node.id, "next", ctx)
                return
            print(f"[新引擎] standby 回退到 Python 路径: {macro_name}")
        except Exception as se:
            if not getattr(_oe, "STANDBY_FALLBACK_ON_FAIL", True):
                raise
            print(f"[新引擎] standby 异常, 回退到 Python 路径: {se}")
        _oe.execute_macro_once(compiled, ctx.stop_event, ctx.pause_event, macro_name=macro_name, options=opts)
    else:
        _oe.execute_macro_once(compiled, ctx.stop_event, ctx.pause_event, macro_name=macro_name, options=opts)

    _execute_flow(node.id, "next", ctx)
def _handle_call_script_async(node: ExecNode, ctx: ExecContext):
    path = _resolve_value(node.params.get("path", ""), ctx)
    if not path or not os.path.exists(path):
        print(f"[新引擎] 宏文件不存在: {path}")
        ctx.log_error(f"宏文件不存在: {path}", node_id=node.id, error_type="system")
        _execute_flow(node.id, "next", ctx)
        return

    _oe = _get_old_engine()
    compiled = _get_compiled_script(path, _oe)

    # 节点级 standby/RTSS 覆盖：inherit=读全局; on=强制启用; off=强制关闭
    standby_override = node.params.get("standby_override", "inherit")
    if standby_override not in ("on", "off", "inherit"):
        standby_override = "inherit"
    rtss_override = node.params.get("rtss_override", "inherit")
    if rtss_override not in ("on", "off", "inherit"):
        rtss_override = "inherit"

    opts = {
        "speed_factor": float(node.params.get("speed_factor", 1.0)),
        "timeline_mode": node.params.get("timeline_mode", "absolute"),
        "random_delay": node.params.get("random_delay", False),
        "auto_release_modifiers": False,
        "standby_override": standby_override,
        "rtss_override": rtss_override,
    }

    async_node_id = node.id

    def on_task_complete(task_id, status):
        if ctx.stop_event.is_set():
            return
        if not hasattr(ctx, 'graph') or ctx.graph is None:
            return
        if not hasattr(ctx, '_branches'):
            return
        try:
            flow_name = "completed" if status == "completed" else "interrupted"
            if hasattr(ctx, '_event_queue') and ctx._event_queue is not None:
                ctx._event_queue.put(("execute_flow", async_node_id, flow_name))
            else:
                # 运行在 TaskPool 工作线程上：goto 信号是 BaseException，
                # 若不用 guarded 版本会把工作线程静默打死。
                _execute_flow_guarded(async_node_id, flow_name, ctx)
        except Exception as e:
            print(f"[异步宏] on_task_complete 执行异常: {e}")

    task_id = ctx.task_pool.start(
        node_id=node.id,
        compiled=compiled,
        macro_name=os.path.basename(path),
        options=opts,
        stop_event_parent=ctx.stop_event,
        on_complete=on_task_complete,
        affinity=ctx._get_current_affinity(),
    )

    _execute_flow(node.id, "next", ctx)
