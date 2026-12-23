# -*- coding: utf-8 -*-
"""执行期日志：NodeLogger（节点耗时记录）与 BusinessException（业务异常）。

2026-10-13 从 `automation/engine.py` 原样搬出（拆分切片，方案 §2.5）。
BusinessException 参与 _run_handler_phase 的重试分流（仅业务异常重试），
NodeLogger 由 ExecContext 持有（log_enabled 时按 run 记录节点耗时）。
"""
import threading
import time


class BusinessException(Exception):
    pass


_node_logger_run_counter = [0]

class NodeLogger:
    def __init__(self):
        self._lock = threading.Lock()
        self._enabled = False
        self._continuous = False
        self._run_start_ns = 0
        self._current_run_id = 0
        self._runs = []
        self._max_runs = 50

    def enable(self):
        self._enabled = True

    def disable(self):
        self._enabled = False

    def set_continuous(self, continuous):
        self._continuous = continuous

    def start_run(self):
        with self._lock:
            _node_logger_run_counter[0] += 1
            self._run_start_ns = time.perf_counter_ns()
            self._current_run_id = _node_logger_run_counter[0]
            return self._current_run_id

    def end_run(self):
        pass

    def clear(self):
        with self._lock:
            self._runs.clear()
            self._current_run_id = 0

    def record(self, node_id, node_type, start_ns, end_ns, status):
        if not self._enabled:
            return
        run_offset_ms = (start_ns - self._run_start_ns) / 1_000_000.0 if self._run_start_ns else 0
        duration_ms = (end_ns - start_ns) / 1_000_000.0
        entry = {
            "node_id": str(node_id),
            "node_type": node_type or "",
            "start_ns": start_ns,
            "end_ns": end_ns,
            "duration_ms": round(duration_ms, 3),
            "offset_ms": round(run_offset_ms, 3),
            "status": status,
            "run_id": self._current_run_id,
        }
        with self._lock:
            if not self._runs or self._runs[-1]["run_id"] != self._current_run_id:
                self._runs.append({
                    "run_id": self._current_run_id,
                    "start_ns": self._run_start_ns,
                    "entries": [],
                })
                if len(self._runs) > self._max_runs:
                    self._runs = self._runs[-self._max_runs:]
            self._runs[-1]["entries"].append(entry)

    def get_data(self):
        with self._lock:
            runs_copy = []
            for r in self._runs:
                runs_copy.append({
                    "run_id": r["run_id"],
                    "start_ns": r["start_ns"],
                    "entries": list(r["entries"]),
                })
            return {
                "runs": runs_copy,
                "enabled": self._enabled,
                "continuous": self._continuous,
                "current_run_id": self._current_run_id,
            }
