# -*- coding: utf-8 -*-
"""RTSS 帧同步 —— 通过 RTSSSharedMemoryV2 共享内存等待游戏帧更新信号。

从 `宏执行框架3.2.py` 原第 1988–2223 行**原样抽离**（2026-10-10），行为不变。

--------------------------------------------------------------------------
【为什么配置是"注入活引用"而不是在本模块 import 常量】

`RTSS_*` 这组常量**同时是用户可调参数**：
  - `bridge/metadata.py` 把它们注册成 `executor.RTSS_ENABLED` 等参数项，
    用户可在控制台「执行配置」里改；
  - `bridge/params_api.py::_set_schema_value` 用
    `setattr(executor_module, "RTSS_ENABLED", ...)` 直接改**执行器模块对象**的属性；
  - `core/precision_profile.py` 的精度档位也会改 `RTSS_ENABLED`。

所以本模块**不能**自己 import 一份常量副本 —— 那样会与用户设置脱钩，
表现为"改了参数没反应"的静默失效。必须持有执行器模块命名空间的**活引用**
（`宏执行框架3.2.py` 里传 `globals()`），每次使用时实时读取。
--------------------------------------------------------------------------
"""

import ctypes
import threading
import time


class RtssSync:
    """通过 RTSS RTSSSharedMemoryV2 共享内存等待游戏帧更新信号。

    宏中用 "Nf" 格式表示帧延迟（如 ["kd","e","2f"]），引擎解析后调用
    wait_frames(N, stop_event) 等待 N 个帧信号再继续执行。

    RTSS 不可用时自动回退为 RTSS_FALLBACK_MS_PER_FRAME ms/帧 的固定延迟。
    """

    _SIGNATURE = 0x52545353      # 'RTSS'
    _MIN_VER   = 0x00020000
    _FILE_MAP_READ = 0x0004

    def __init__(self, config):
        """config: 提供 RTSS_* 配置的**活映射**（传入执行器模块的 globals()）。

        不要传副本 / dict(...) 拷贝，否则用户改参数后本实例读不到新值。
        """
        self._config = config
        import ctypes.wintypes as _wt
        k32 = ctypes.windll.kernel32
        self._open_map = k32.OpenFileMappingW
        self._open_map.restype  = _wt.HANDLE
        self._open_map.argtypes = [_wt.DWORD, _wt.BOOL, _wt.LPCWSTR]
        self._map_view = k32.MapViewOfFile
        self._map_view.restype  = ctypes.c_void_p
        self._map_view.argtypes = [_wt.HANDLE, _wt.DWORD, _wt.DWORD, _wt.DWORD, ctypes.c_size_t]
        self._unmap  = k32.UnmapViewOfFile
        self._hclose = k32.CloseHandle
        self._hmap   = None
        self._view   = None
        self._last_tick       = None
        self._warned_fallback = False
        # 每线程覆盖：'on' / 'off' / 'inherit' (默认 None ≡ inherit)
        # 用于"调用宏"节点按节点级 rtss_override 决策，不污染全局开关。
        self._local = threading.local()

    # ---- 活配置读取 ----

    def _cfg(self, name, default=None):
        """实时读取配置项。用户改参数后无需重启即可生效。"""
        try:
            return self._config[name]
        except (KeyError, TypeError):
            return default

    # ---- 线程级覆盖 ----

    def set_thread_override(self, override):
        """设置当前线程的 RTSS 覆盖策略。
        override: 'on' / 'off' / 'inherit' / None
          - 'on'      : 强制尝试 RTSS 路径（无视全局 RTSS_ENABLED=False）；
                        若 RTSS 共享内存仍不可用则回退 fallback。
          - 'off'     : 强制走 fallback 固定 ms 延迟。
          - 'inherit' : 使用全局 RTSS_ENABLED 开关（默认行为）。
        """
        if override in ('on', 'off', 'inherit', None):
            self._local.rtss_override = override
        else:
            self._local.rtss_override = 'inherit'

    def clear_thread_override(self):
        """清除当前线程的覆盖，回到 inherit 语义。"""
        self._local.rtss_override = 'inherit'

    def _get_thread_override(self):
        return getattr(self._local, 'rtss_override', 'inherit')

    # ---- 共享内存底层 ----

    def _ensure_open(self):
        if self._view:
            return True
        self._hmap = self._open_map(self._FILE_MAP_READ, False, "RTSSSharedMemoryV2")
        if not self._hmap:
            return False
        self._view = self._map_view(self._hmap, self._FILE_MAP_READ, 0, 0, 0)
        if not self._view:
            self._hclose(self._hmap); self._hmap = None
            return False
        return True

    def _u32(self, off):
        v = ctypes.c_uint32()
        ctypes.memmove(ctypes.byref(v), self._view + off, 4)
        return v.value

    def _bytes_at(self, off, n):
        b = (ctypes.c_uint8 * n)()
        ctypes.memmove(b, self._view + off, n)
        return bytes(b)

    def _current_tick(self):
        """读取当前最优帧 tick。返回 (t1,frames,frametime) 或 None。"""
        try:
            if self._u32(0) != self._SIGNATURE or self._u32(4) < self._MIN_VER:
                return None
            entry_sz = self._u32(8)
            arr_off  = self._u32(0x0C)
            arr_cnt  = self._u32(0x10)
            target_games = self._cfg("RTSS_TARGET_GAMES", []) or []
            best, best_ft = None, 0xFFFFFFFF
            for i in range(arr_cnt):
                base = arr_off + i * entry_sz
                if self._u32(base) == 0:
                    continue
                name = self._bytes_at(base + 4, 260).split(b'\x00')[0].decode('ascii', 'ignore').lower()
                t1 = self._u32(base + 0x110)
                fr = self._u32(base + 0x114)
                ft = self._u32(base + 0x118)
                if ft == 0:
                    continue
                for g in target_games:
                    if g in name:
                        return (t1, fr, ft)  # 优先返回目标游戏
                if ft < best_ft:
                    best_ft, best = ft, (t1, fr, ft)
            return best
        except Exception:
            return None

    def reset(self):
        """宏开始前重置帧基准（避免复用上次的 tick 导致漏帧）。"""
        self._last_tick = None

    def detect_entry_offset(self):
        """侦测目标游戏 entry, 返回该 entry 在共享内存内的起始偏移 (entry base)。
        供 C 层 set_rtss_config 使用: C 层从该偏移读取 (t1, fr, ft) 三字段指纹,
        与 RtssSync._wait_one_frame 完全对齐 (单比较 t1 会漏帧)。
        匹配优先级: RTSS_TARGET_GAMES > ft 最小且非 0 的 entry。
        返回 0 表示未找到 (C 层走 fallback ms 自旋)。"""
        if not self._ensure_open():
            return 0
        try:
            if self._u32(0) != self._SIGNATURE or self._u32(4) < self._MIN_VER:
                return 0
            entry_sz = self._u32(8)
            arr_off  = self._u32(0x0C)
            arr_cnt  = self._u32(0x10)
            target_games = self._cfg("RTSS_TARGET_GAMES", []) or []
            best_off, best_ft = 0, 0xFFFFFFFF
            for i in range(arr_cnt):
                base = arr_off + i * entry_sz
                if self._u32(base) == 0:
                    continue
                name = self._bytes_at(base + 4, 260).split(b'\x00')[0].decode('ascii', 'ignore').lower()
                ft = self._u32(base + 0x118)
                if ft == 0:
                    continue
                for g in target_games:
                    if g in name:
                        return base   # 返回 entry base, C 层自加 0x110/0x114/0x118
                if ft < best_ft:
                    best_ft, best_off = ft, base
            return best_off
        except Exception:
            return 0

    def _wait_one_frame(self, stop_event, timeout_s):
        """等待一帧更新信号。返回 True=检测到新帧，False=超时或stop。"""
        if not self._ensure_open():
            return False
        deadline = time.perf_counter() + timeout_s
        spin = 0
        if self._last_tick is None:
            self._last_tick = self._current_tick()
        while time.perf_counter() < deadline:
            if stop_event.is_set():
                return False
            curr = self._current_tick()
            if curr is not None and curr != self._last_tick:
                self._last_tick = curr
                return True
            if spin < 128:
                spin += 1
            else:
                spin = 0
                time.sleep(0)  # yield，让出 CPU 片段
        return False  # 超时

    def wait_frames(self, n, stop_event, timeout_s=None):
        """等待 n 帧，stop_event 被置位时提前返回。返回实际等到的帧数。"""
        if n <= 0:
            return 0
        frame_timeout = self._cfg("RTSS_FRAME_TIMEOUT_S", 0.05)
        fallback_ms   = self._cfg("RTSS_FALLBACK_MS_PER_FRAME", 16)
        to = timeout_s if timeout_s is not None else frame_timeout
        # 解析 thread-local 覆盖：on=强制尝试 RTSS; off=强制 fallback; inherit=读全局开关
        override = self._get_thread_override()
        if override == 'off':
            use_rtss = False
        elif override == 'on':
            use_rtss = self._ensure_open()
        else:  # inherit / None
            use_rtss = bool(self._cfg("RTSS_ENABLED", True)) and self._ensure_open()
        if not use_rtss:
            if not self._warned_fallback:
                self._warned_fallback = True
                print(f"[RTSS] 未检测到 RTSS，帧延迟回退为 {fallback_ms}ms/帧")
            waited = 0
            for _ in range(n):
                if stop_event.is_set():
                    break
                time.sleep(fallback_ms / 1000.0)
                waited += 1
            return waited
        self._warned_fallback = False
        waited = 0
        for _ in range(n):
            if stop_event.is_set():
                break
            self._wait_one_frame(stop_event, to)
            waited += 1  # 超时也计为一帧通过（游戏可能暂停，不能永久卡住）
        return waited


def rtss_startup_check(rtss, config, mode=None):
    """启动全局宏监听时调用：检测 RTSS 连接状态并报告结果到控制台。

    参数（由薄壳从执行器模块注入）：
        rtss   : RtssSync 实例（薄壳的 `_get_rtss()` 单例）
        config : 执行器模块的**活**命名空间（globals()），用于读 RTSS_* 配置
        mode   : "off" / "detect_only" / "detect_and_wait_2_frames"
    被自动化编辑器调用时不必调用本函数。
    """
    def _cfg(name, default=None):
        try:
            return config[name]
        except (KeyError, TypeError):
            return default

    if mode is None:
        mode = _cfg("RTSS_STARTUP_CHECK_MODE", "detect_only")
    if mode == "off" or not _cfg("RTSS_ENABLED", True):
        return
    try:
        if not rtss._ensure_open():
            print(f"[RTSS] 未检测到 RTSS，帧延迟将回退 {_cfg('RTSS_FALLBACK_MS_PER_FRAME', 16)}ms/帧")
            return
        tick = rtss._current_tick()
        if tick is None:
            print("[RTSS] 已连接但未检测到目标游戏进程，帧延迟将回退为固定 ms/帧")
            return
        ft = tick[2]
        fps = 1e6 / ft if ft > 0 else 0.0
        print(f"[RTSS] 已连接: 帧间隔 {ft}µs ≈ {fps:.1f}fps")
        if mode == "detect_and_wait_2_frames":
            ev = threading.Event()
            t0 = time.perf_counter()
            rtss.wait_frames(2, ev)
            dt_ms = (time.perf_counter() - t0) * 1000
            print(f"[RTSS] 测试等待2帧实耗 {dt_ms:.1f}ms，工作正常")
    except Exception as exc:
        print(f"[RTSS] 启动检测异常: {exc}")
