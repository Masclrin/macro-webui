# -*- coding: utf-8 -*-
"""执行上下文与并发原语：Scope / BranchContext / ExecContext / AsyncTask / TaskPool。

2026-10-13 从 `automation/engine.py` 原样搬出（拆分切片，方案 §2.5）。
另从原 engine.py 模块级迁入三样「上下文与调度两侧共用」的东西：
  - `_thread_local`：分支 id / 绑核 / 上游记录 / 派发栈（M6 起）都挂在线程本地上；
  - `_get_old_engine`：TaskPool.worker 与 control_call_script 共用，
    置于此可避免 context ↔ scheduler 循环导入；
  - `PROFILE_PRESETS`：ExecContext 默认 profile 与 execute_graph 共用。
"""
import sys
import threading
import time

from automation.compiler import ExecGraph, ExecNode
from engine.input_sendinput import InterceptionSession
from engine.precision import set_thread_affinity, clear_thread_affinity
from automation.runtime.logging import NodeLogger


_old_engine_module = None
_old_engine_lock = threading.Lock()
_thread_local = threading.local()


def _get_old_engine():
    global _old_engine_module
    if _old_engine_module is not None:
        return _old_engine_module
    with _old_engine_lock:
        if _old_engine_module is not None:
            return _old_engine_module
        for name in ("宏执行框架3_2", "macro_executor_v23"):
            if name in sys.modules:
                _old_engine_module = sys.modules[name]
                return _old_engine_module
        raise ImportError("旧引擎模块尚未加载，请先初始化 MacroBridge")


PROFILE_PRESETS = {
    "lite": {"interception_kb": False, "interception_mouse": False, "boost_priority": False, "affinity": False},
    "standard": {"interception_kb": False, "interception_mouse": False, "boost_priority": True, "affinity": False},
    "precision": {"interception_kb": True, "interception_mouse": True, "boost_priority": True, "affinity": True},
}


class Scope:
    def __init__(self, scope_id, fork_node_id, parent_branch_id=None):
        self.scope_id = scope_id
        self.fork_node_id = fork_node_id
        self.parent_branch_id = parent_branch_id
        self.branch_ids = []
        self.child_scope_ids = []
        self.status = "running"
        self.winner_branch_id = None

    def set_status(self, status):
        self.status = status


class BranchContext:
    def __init__(self, branch_id, parent_ctx, fork_node_id=None, affinity_config=None,
                 parent_branch_id=None, scope_id=None):
        self.branch_id = branch_id
        self.parent_ctx = parent_ctx
        self.fork_node_id = fork_node_id
        self.parent_branch_id = parent_branch_id
        self.scope_id = scope_id
        self.child_scope_ids = []
        self.thread = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self._status_lock = threading.Lock()
        self._status = "running"
        self.affinity_config = affinity_config
        self._executed_nodes = set()
        self._goto_target = None
        self._upstream_outputs = {}
        self._upstream_node_id = None
        self._current_affinity = None

    @property
    def status(self):
        with self._status_lock:
            return self._status

    def set_status(self, status):
        with self._status_lock:
            self._status = status
        self._notify_parent()

    def cancel(self):
        self.stop_event.set()
        with self._status_lock:
            self._status = "cancelled"
        self._notify_parent()

    def _notify_parent(self):
        """终态化后唤醒 fork/join/race 的事件驱动等待方（T3-5a，取代轮询）。

        锁序纪律（防死锁）：本方法在释放 _status_lock 之后才取 _branch_cond，
        且任何调用方都不得持 _data_lock 进入——全局锁序恒为
        _branch_cond → _status_lock / _data_lock，反向嵌套会成环。
        """
        parent = self.parent_ctx
        if parent is None:
            return
        cond = getattr(parent, "_branch_cond", None)
        if cond is not None:
            with cond:
                cond.notify_all()


class ExecContext:
    def __init__(self, graph: ExecGraph, stop_event: threading.Event):
        self.graph = graph
        self.stop_event = stop_event
        self.pause_event = threading.Event()
        self.variables: dict = {}
        self.check_results: dict = {}
        self.task_pool = TaskPool()
        self.monitors: list = []
        self.pending_branches: list = []
        self.last_capture_cache: dict = {}
        self._image_match_cache: dict = {}
        self._image_match_cache_lock = threading.RLock()
        self.hwnd_cache: dict = {}
        self.interception_session: InterceptionSession = None
        self._profile = PROFILE_PRESETS.get("standard", PROFILE_PRESETS["lite"])
        self._goto_target = None
        # goto 目标 -> 该跳转需重置的节点集合（目标自身 + 全部后代）。图在执行期不变，可安全缓存。
        self._goto_region_cache: dict = {}
        self._ocr_engine = None
        self._ocr_affinity_core = -1
        self._digit_template_cache = {}
        self._capture_manager = None
        self._data_lock = threading.RLock()
        self.errors: list = []
        self._executed_nodes: set = set()
        self._branches: dict = {}
        self._scopes: dict = {}
        self._join_events: dict = {}
        self._join_arrivals: dict = {}
        self._join_done_flag: dict = {}
        self._affinity_tracker: dict = {}
        self._race_events: dict = {}
        # T3-5a：fork/join/race 的事件驱动等待原语（取代 50~100ms 轮询）。
        # 分支状态变更（BranchContext.set_status/cancel）、join 到达认领、
        # race 胜出/无胜出都会 notify_all；等待方以「谓词 + deadline +
        # 安全超时帽」在此条件变量上等待，常态零空转。
        self._branch_cond = threading.Condition()
        self.node_retry_count: int = 3
        self.node_retry_delay_ms: int = 500
        # T3-5b：单击/双击「按下→抬起」间隔（毫秒），由 graph.settings 的
        # click_press_ms 注入；节点级 press_ms 可覆盖。
        self.click_press_ms: int = 1
        self._reached_end: bool = False
        self._nesting_depth: int = 0
        self._data_recursion_depth: int = 0
        self._sub_script_contexts: dict = {}
        self.node_logger = NodeLogger()
        self.breakpoints: set = set()
        self._breakpoint_hit_node = None
        self._current_executing_node = None
        self._last_node_status = "ok"

        for var_name, var_def in graph.variables.items():
            self.variables[var_name] = var_def.get("init")

    def safe_set_variable(self, key, value):
        with self._data_lock:
            self.variables[key] = value

    def safe_get_variable(self, key, default=None):
        with self._data_lock:
            return self.variables.get(key, default)

    def safe_set_check_result(self, key, value):
        with self._data_lock:
            self.check_results[key] = value

    def safe_get_check_result(self, key, default=None):
        with self._data_lock:
            return self.check_results.get(key, default)

    def safe_set_cache(self, key, value):
        with self._data_lock:
            self.last_capture_cache[key] = value

    def safe_get_cache(self, key, default=None):
        with self._data_lock:
            return self.last_capture_cache.get(key, default)

    def log_error(self, message, node_id=None, error_type="system"):
        with self._data_lock:
            self.errors.append({
                "message": message,
                "node_id": node_id,
                "type": error_type,
                "time": time.time(),
            })

    def log_warning(self, message, node_id=None):
        with self._data_lock:
            self.errors.append({
                "message": message,
                "node_id": node_id,
                "type": "warning",
                "time": time.time(),
            })

    def log_info(self, message, node_id=None):
        with self._data_lock:
            self.errors.append({
                "message": message,
                "node_id": node_id,
                "type": "info",
                "time": time.time(),
            })

    def get_errors(self):
        with self._data_lock:
            return list(self.errors)

    def clear_errors(self):
        with self._data_lock:
            self.errors.clear()

    def notify_branch_change(self):
        """手动唤醒分支等待方（join 认领放行 / race 胜出声明等非状态变更信号）。

        调用方不得持 _data_lock（锁序纪律见 BranchContext._notify_parent）。
        """
        with self._branch_cond:
            self._branch_cond.notify_all()

    @staticmethod
    def _get_branch_id():
        return getattr(_thread_local, 'branch_id', None)

    @staticmethod
    def _set_branch_id(bid):
        _thread_local.branch_id = bid

    @staticmethod
    def _get_current_affinity():
        return getattr(_thread_local, 'current_affinity', None)

    @staticmethod
    def _set_current_affinity(affinity):
        _thread_local.current_affinity = affinity

    @staticmethod
    def _get_upstream_outputs():
        if not hasattr(_thread_local, 'upstream_outputs'):
            _thread_local.upstream_outputs = {}
        return _thread_local.upstream_outputs

    @staticmethod
    def _set_upstream_outputs(val):
        _thread_local.upstream_outputs = val

    @staticmethod
    def _get_upstream_node_id():
        return getattr(_thread_local, 'upstream_node_id', None)

    @staticmethod
    def _set_upstream_node_id(val):
        _thread_local.upstream_node_id = val

    def _get_current_branch_ctx(self):
        bid = self._get_branch_id()
        return self._branches.get(bid) if bid else None


class AsyncTask:
    def __init__(self, task_id, thread, stop_event, pause_event, node_id, macro_name):
        self.task_id = task_id
        self.thread = thread
        self.stop_event = stop_event
        self.pause_event = pause_event
        self.node_id = node_id
        self.macro_name = macro_name
        self.status = "running"
        self.start_time = time.perf_counter()


class TaskPool:
    def __init__(self):
        self.tasks: dict = {}
        self._lock = threading.Lock()
        self._seed = 0

    def start(self, node_id, compiled, macro_name, options, stop_event_parent, on_complete=None, affinity=None) -> str:
        with self._lock:
            self._seed += 1
            task_id = f"task_{self._seed}"

        stop_event = threading.Event()
        pause_event = threading.Event()

        def worker():
            if affinity is not None:
                try:
                    set_thread_affinity(affinity)
                except Exception:
                    pass
            _oe = _get_old_engine()
            try:
                # 节点级 standby 覆盖：on=强制尝试 standby; off=强制 Python; inherit=读全局开关
                _standby_ov = (options or {}).get("standby_override", "inherit")
                if _standby_ov not in ("on", "off", "inherit"):
                    _standby_ov = "inherit"
                _use_standby = (_standby_ov == "on") or (
                    _standby_ov == "inherit" and getattr(_oe, "ENABLE_STANDBY_ENGINE", False)
                    and _oe._standby_available())
                if _use_standby:
                    try:
                        ok = _oe._execute_via_standby(compiled, stop_event, macro_name, options)
                        if ok:
                            with self._lock:
                                if task_id in self.tasks:
                                    self.tasks[task_id].status = "completed"
                            if on_complete:
                                on_complete(task_id, "completed")
                            return
                        if not getattr(_oe, "STANDBY_FALLBACK_ON_FAIL", True):
                            print(f"[TaskPool] standby 执行失败且未启用回退: {macro_name}")
                            with self._lock:
                                if task_id in self.tasks:
                                    self.tasks[task_id].status = "completed"
                            if on_complete:
                                on_complete(task_id, "completed")
                            return
                        print(f"[TaskPool] standby 回退到 Python 路径: {macro_name}")
                    except Exception as se:
                        if not getattr(_oe, "STANDBY_FALLBACK_ON_FAIL", True):
                            raise
                        print(f"[TaskPool] standby 异常, 回退到 Python 路径: {se}")
                _oe.execute_macro_once(compiled, stop_event, pause_event,
                                   macro_name=macro_name, options=options)
                with self._lock:
                    if task_id in self.tasks:
                        self.tasks[task_id].status = "completed"
                if on_complete:
                    on_complete(task_id, "completed")
            except Exception as e:
                print(f"[TaskPool] 异步任务 {task_id} 执行出错: {e}")
                with self._lock:
                    if task_id in self.tasks:
                        self.tasks[task_id].status = "error"
                if on_complete:
                    on_complete(task_id, "error")
            finally:
                try:
                    clear_thread_affinity()
                except Exception:
                    pass

        def _propagate_stop():
            while not stop_event_parent.is_set():
                if stop_event.wait(timeout=0.05):
                    break
            stop_event.set()

        t = threading.Thread(target=worker, daemon=True)
        propagate_t = threading.Thread(target=_propagate_stop, daemon=True)
        task = AsyncTask(task_id, t, stop_event, pause_event, node_id, macro_name)
        with self._lock:
            self.tasks[task_id] = task
        propagate_t.start()
        t.start()
        return task_id

    def _resolve_task_id(self, task_or_node_id):
        with self._lock:
            if task_or_node_id in self.tasks:
                return task_or_node_id
            for tid, t in self.tasks.items():
                if t.node_id == task_or_node_id:
                    return tid
        return task_or_node_id

    def stop(self, task_id) -> bool:
        task_id = self._resolve_task_id(task_id)
        with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status == "running":
                task.stop_event.set()
                task.status = "interrupted"
                return True
        return False

    def stop_all(self):
        with self._lock:
            task_ids = list(self.tasks.keys())
        for tid in task_ids:
            self.stop(tid)

    def pause(self, task_id) -> bool:
        task_id = self._resolve_task_id(task_id)
        with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status == "running":
                task.pause_event.set()
                return True
        return False

    def resume(self, task_id) -> bool:
        task_id = self._resolve_task_id(task_id)
        with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status == "running":
                task.pause_event.clear()
                return True
        return False

    def get_status(self, task_id) -> str:
        with self._lock:
            task = self.tasks.get(task_id)
        return task.status if task else "unknown"

    def get_completed_or_interrupted(self):
        result = []
        with self._lock:
            for tid, task in self.tasks.items():
                if task.status in ("completed", "interrupted"):
                    result.append(task)
        return result
