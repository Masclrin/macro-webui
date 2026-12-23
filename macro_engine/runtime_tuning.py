# -*- coding: utf-8 -*-
"""运行时调优 —— 进程/线程优先级、MMCSS Pro Audio、系统时钟分辨率、低占用等待。

从 `宏执行框架3.2.py` 原 253–282 与 524–547 行**原样搬运**（2026-10-11），行为不变。

【配置注入】
`LOW_CPU_ENABLE_TIME_PERIOD` 是**用户可调参数**（bridge/metadata.py 注册为
`executor.LOW_CPU_ENABLE_TIME_PERIOD`，bridge/params_api.py 直接 setattr 到
**执行器模块对象**），所以 `apply_low_cpu_timer_period_setting(cfg)` 接收执行器的
**活命名空间**（globals()），用时实时读 —— 不要改成 import 常量副本，否则用户改
参数会静默失效（同 rtss.py 的结论，见 docs/规划/上帝文件拆分方案.md §2.2）。

`_low_cpu_time_period_applied` 是"上次已应用的值"缓存，只在本模块内使用，
执行器侧已无引用。
"""

import ctypes
import os
import sys
import time

_THIS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from engine.precision import set_system_timer_resolution_enabled  # noqa: E402

kernel32 = ctypes.windll.kernel32

# 上次已应用的"系统时钟分辨率"状态（None=未应用过）
_low_cpu_time_period_applied = None


# ==================== 以下为原样搬运的代码 ====================

def apply_realtime_priority(enable_realtime=True):
    """按开关设置进程优先级: True=REALTIME, False=保持当前。"""
    if not enable_realtime:
        return False
    try:
        pid = kernel32.GetCurrentProcessId()
        handle = kernel32.OpenProcess(0x1F0FFF, False, pid)
        if not handle:
            return False
        ok = bool(kernel32.SetPriorityClass(handle, 0x00000100))
        kernel32.CloseHandle(handle)
        return ok
    except Exception:
        return False


def apply_pro_audio(enable_pro_audio=True):
    """按开关注入 MMCSS Pro Audio 调度。"""
    if not enable_pro_audio:
        return False
    try:
        avrt = ctypes.windll.avrt
        task_index = ctypes.c_ulong(0)
        h_task = avrt.AvSetMmThreadCharacteristicsW("Pro Audio", ctypes.byref(task_index))
        if h_task:
            avrt.AvSetMmThreadPriority(h_task, 2)
            return True
        return False
    except Exception:
        return False


def apply_low_cpu_timer_period_setting(cfg):
    """按配置同步系统时钟分辨率。cfg 为执行器模块的活命名空间（globals()）。"""
    global _low_cpu_time_period_applied
    target = bool(cfg.get("LOW_CPU_ENABLE_TIME_PERIOD", True))
    if _low_cpu_time_period_applied is target:
        return
    try:
        set_system_timer_resolution_enabled(target)
        _low_cpu_time_period_applied = target
    except Exception as exc:
        print(f"[低占用模式] 设置系统时钟分辨率失败：{exc}")


def _sleep_low_cpu(seconds, stop_event, chunk_s=0.004):
    """低占用等待：普通sleep分片，确保可响应停止事件。"""
    if seconds <= 0 or stop_event.is_set():
        return

    deadline = time.perf_counter() + float(seconds)
    while not stop_event.is_set():
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            return
        time.sleep(min(max(0.0005, chunk_s), remaining))
