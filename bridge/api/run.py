# -*- coding: utf-8 -*-
"""自动化运行控制（运行/停止/暂停/恢复/状态）与执行日志。"""

import json
import threading
from .common import _ok, _err, _automation_available, parse_graph, execute_graph, PluginRegistry


class RunApiMixin:
    _automation_stop_event = None
    _automation_thread = None
    _automation_graph = None
    _last_log_data = {"runs": [], "enabled": False, "continuous": False, "current_run_id": 0}
    _continuous_log = False

    def get_node_definitions(self):
        if not _automation_available:
            return _err("自动化模块不可用")
        payload = PluginRegistry.get_frontend_payload()
        return _ok(payload)

    def run_automation(self, graph_json, breakpoints=None, log_enabled=False):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            if isinstance(graph_json, str):
                json_data = json.loads(graph_json)
            else:
                json_data = graph_json

            graph = parse_graph(json_data)
            if graph.errors:
                return _err("编译错误: " + "; ".join(str(e) for e in graph.errors))
            if not graph.entry_node_id:
                return _err("未找到入口节点")

            if hasattr(self, 'NODE_RETRY_COUNT'):
                graph.settings.setdefault("node_retry_count", self.NODE_RETRY_COUNT)
            if hasattr(self, 'NODE_RETRY_DELAY_MS'):
                graph.settings.setdefault("node_retry_delay_ms", self.NODE_RETRY_DELAY_MS)
            if hasattr(self, 'CLICK_PRESS_MS'):
                graph.settings.setdefault("click_press_ms", self.CLICK_PRESS_MS)

            old_stop = self._automation_stop_event
            old_thread = self._automation_thread
            if old_stop and old_thread and old_thread.is_alive():
                old_stop.set()
                old_thread.join(timeout=3.0)
                if old_thread.is_alive():
                    return _err("旧任务仍在运行，请稍后重试")

            new_stop = threading.Event()
            self._automation_stop_event = new_stop

            def worker():
                try:
                    execute_graph(graph, new_stop, breakpoints=set(breakpoints or []), log_enabled=log_enabled)
                except Exception as e:
                    print(f"[自动化] 执行出错: {e}")
                finally:
                    if self._automation_graph:
                        ctx = getattr(self._automation_graph, '_exec_ctx', None)
                        if ctx and ctx.node_logger:
                            new_data = ctx.node_logger.get_data()
                            if self._continuous_log:
                                old_runs = self._last_log_data.get("runs", []) if isinstance(self._last_log_data, dict) else []
                                merged_runs = old_runs + new_data.get("runs", [])
                                if len(merged_runs) > 100:
                                    merged_runs = merged_runs[-100:]
                                new_data["runs"] = merged_runs
                            self._last_log_data = new_data
                    if self._automation_stop_event is new_stop:
                        self._automation_stop_event = None
                        self._automation_thread = None
                        self._automation_graph = None

            self._automation_graph = graph
            self._automation_thread = threading.Thread(target=worker, daemon=True)
            self._automation_thread.start()

            if not self._continuous_log:
                self._last_log_data = {"runs": [], "enabled": True, "continuous": False, "current_run_id": 0}

            return _ok({"status": "running"})
        except Exception as e:
            return _err(f"启动失败: {e}")

    def stop_automation(self):
        if not _automation_available:
            return _err("自动化模块不可用")
        if self._automation_stop_event:
            self._automation_stop_event.set()
            if self._automation_thread and self._automation_thread.is_alive():
                self._automation_thread.join(timeout=3.0)
            return _ok({"status": "stopped"})
        return _ok({"status": "idle"})

    def get_automation_status(self):
        if not _automation_available:
            return _err("自动化模块不可用")
        if not self._automation_thread or not self._automation_thread.is_alive():
            if self._automation_graph:
                ctx = getattr(self._automation_graph, '_exec_ctx', None)
                if ctx and ctx.errors:
                    last_err = ctx.errors[-1] if ctx.errors else {}
                    err_msg = last_err.get("message", str(last_err)) if isinstance(last_err, dict) else str(last_err)
                    return _ok({"status": "error", "error": err_msg})
            return _ok({"status": "completed"})
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if ctx and ctx.pause_event.is_set():
                return _ok({
                    "status": "paused",
                    "current_node": ctx._current_executing_node,
                    "breakpoint_hit": ctx._breakpoint_hit_node,
                })
            if ctx:
                return _ok({
                    "status": "running",
                    "current_node": ctx._current_executing_node,
                })
        return _ok({"status": "running"})

    def pause_automation(self, task_id=None):
        if not _automation_available:
            return _err("自动化模块不可用")
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if task_id and ctx:
                ctx.task_pool.pause(task_id)
            elif ctx:
                ctx.pause_event.set()
            return _ok({"status": "paused"})
        return _err("无运行中的自动化任务")

    def resume_automation(self, task_id=None):
        if not _automation_available:
            return _err("自动化模块不可用")
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if task_id and ctx:
                ctx.task_pool.resume(task_id)
            elif ctx:
                ctx.pause_event.clear()
            return _ok({"status": "resumed"})
        return _err("无运行中的自动化任务")

    def enable_execution_log(self, enabled=True):
        if not _automation_available:
            return _err("自动化模块不可用")
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if ctx:
                if enabled:
                    ctx.node_logger.enable()
                else:
                    ctx.node_logger.disable()
                return _ok({"log_enabled": ctx.node_logger._enabled})
        return _ok({"log_enabled": False})

    def set_continuous_log(self, continuous=True):
        if not _automation_available:
            return _err("自动化模块不可用")
        self._continuous_log = continuous
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if ctx:
                ctx.node_logger.set_continuous(continuous)
        return _ok({"continuous": continuous})

    def get_execution_log(self):
        if not _automation_available:
            return _err("自动化模块不可用")
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if ctx:
                data = ctx.node_logger.get_data()
                return _ok(data)
        return _ok(self._last_log_data if isinstance(self._last_log_data, dict) and self._last_log_data else {
            "runs": [], "enabled": False, "continuous": False, "current_run_id": 0
        })

    def clear_execution_log(self):
        if not _automation_available:
            return _err("自动化模块不可用")
        self._last_log_data = {"runs": [], "enabled": False, "continuous": False, "current_run_id": 0}
        if self._automation_graph:
            ctx = getattr(self._automation_graph, '_exec_ctx', None)
            if ctx:
                ctx.node_logger.clear()
        return _ok()
