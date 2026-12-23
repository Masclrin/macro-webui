# -*- coding: utf-8 -*-
"""RTSS 帧同步模块抽离回归测试（macro_engine/rtss.py）。

背景：RTSS 实现于 2026-10-10 从根目录 `宏执行框架3.2.py` 抽离到
`macro_engine/rtss.py`，原文件的 RTSS 块改为转发壳。

本测试锁住两条**最容易静默失效**的不变式：

1. **入口仍在**：`_get_rtss()` / `rtss_startup_check()` 必须仍是执行器模块的属性。
   外部 `bridge/listener_api.py:31-33` 通过 `self.executor.rtss_startup_check(mode)`
   调用；本文件内部多处调用 `_get_rtss()`。少了任何一个都是运行时才炸。

2. **配置必须是"活"的**：RTSS_* 常量同时是用户可调参数
   （`bridge/metadata.py` 注册为 `executor.RTSS_*`，
   `bridge/params_api.py` 直接 `setattr` 到执行器模块对象）。
   所以 RtssSync 必须读执行器模块的**当前**值。
   若有人图省事把它改成 `from ... import RTSS_ENABLED` 之类的常量副本，
   用户改参数就会没反应 —— 本条测试就是用来挡住这种改法的。

运行： python -m automation.tests.test_rtss_sync
"""
import importlib.util
import sys
import threading
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _load_framework():
    """以 importlib 加载 宏执行框架3.2.py（文件名含点号与非 ASCII，无法常规 import）。"""
    p = _ROOT / "宏执行框架3.2.py"
    spec = importlib.util.spec_from_file_location("macro_framework_rtss_test", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["macro_framework_rtss_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_rtss_entry_points_still_exported():
    mod = _load_framework()
    assert hasattr(mod, "_get_rtss"), "执行器模块丢了 _get_rtss（内部多处调用）"
    assert hasattr(mod, "rtss_startup_check"), \
        "执行器模块丢了 rtss_startup_check（bridge/listener_api.py 直接调用）"
    assert hasattr(mod, "_RtssSync"), "执行器模块丢了 _RtssSync 别名"
    sync = mod._get_rtss()
    for m in ("wait_frames", "reset", "set_thread_override",
              "clear_thread_override", "detect_entry_offset"):
        assert hasattr(sync, m), "RtssSync 缺少方法 %s" % m
    # 同一个单例（多次调用不应重建实例）
    assert mod._get_rtss() is sync, "_get_rtss 不是单例"


def test_fallback_forced_off_is_deterministic():
    """线程级 override='off' 必须强制走 fallback 固定 ms 延迟。"""
    mod = _load_framework()
    sync = mod._get_rtss()
    saved = mod.RTSS_FALLBACK_MS_PER_FRAME
    try:
        sync.set_thread_override("off")
        mod.RTSS_FALLBACK_MS_PER_FRAME = 5
        ev = threading.Event()
        t0 = time.perf_counter()
        waited = sync.wait_frames(3, ev)
        dt_ms = (time.perf_counter() - t0) * 1000
        assert waited == 3, "应等到 3 帧，实际 %s" % waited
        assert 10 <= dt_ms <= 60, "3 帧 × 5ms ≈ 15ms，实测 %.1fms 偏离过大" % dt_ms
    finally:
        mod.RTSS_FALLBACK_MS_PER_FRAME = saved
        sync.clear_thread_override()


def test_config_is_read_live_not_copied():
    """★ 核心不变式：改执行器模块的属性后，RtssSync 必须立刻读到新值。

    若实现被改成 import 常量副本，两次耗时都会用同一个旧值，本断言会失败。
    """
    mod = _load_framework()
    sync = mod._get_rtss()
    saved = mod.RTSS_FALLBACK_MS_PER_FRAME
    try:
        sync.set_thread_override("off")   # 确定性走 fallback，与 RTSS 是否安装无关
        ev = threading.Event()

        mod.RTSS_FALLBACK_MS_PER_FRAME = 6
        t0 = time.perf_counter()
        sync.wait_frames(2, ev)
        slow_ms = (time.perf_counter() - t0) * 1000

        mod.RTSS_FALLBACK_MS_PER_FRAME = 1
        t0 = time.perf_counter()
        sync.wait_frames(2, ev)
        fast_ms = (time.perf_counter() - t0) * 1000

        assert slow_ms > fast_ms * 2.0, (
            "配置未实时生效：6ms/帧 用了 %.1fms，1ms/帧 用了 %.1fms —— "
            "RtssSync 疑似持有配置副本而非活引用" % (slow_ms, fast_ms)
        )
    finally:
        mod.RTSS_FALLBACK_MS_PER_FRAME = saved
        sync.clear_thread_override()


def test_rtss_disabled_flag_is_live():
    """RTSS_ENABLED=False 时即使没有线程覆盖也应走 fallback。"""
    mod = _load_framework()
    sync = mod._get_rtss()
    saved_enabled = mod.RTSS_ENABLED
    saved_ms = mod.RTSS_FALLBACK_MS_PER_FRAME
    try:
        sync.clear_thread_override()       # inherit → 读全局开关
        mod.RTSS_ENABLED = False
        mod.RTSS_FALLBACK_MS_PER_FRAME = 2
        ev = threading.Event()
        t0 = time.perf_counter()
        waited = sync.wait_frames(2, ev)
        dt_ms = (time.perf_counter() - t0) * 1000
        assert waited == 2
        assert dt_ms >= 3.0, "RTSS_ENABLED=False 应走 fallback，实测仅 %.1fms" % dt_ms
    finally:
        mod.RTSS_ENABLED = saved_enabled
        mod.RTSS_FALLBACK_MS_PER_FRAME = saved_ms


def test_reset_clears_last_tick():
    mod = _load_framework()
    sync = mod._get_rtss()
    sync._last_tick = ("x", 1, 2)
    sync.reset()
    assert sync._last_tick is None, "reset() 应清空 _last_tick（避免复用旧帧基准漏帧）"


def _main():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print("  PASS  %s" % t.__name__)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("  FAIL  %s -> %s: %s" % (t.__name__, type(exc).__name__, exc))
    if failed:
        print("\n失败 %d / %d" % (failed, len(tests)))
        sys.exit(1)
    print("\n全部通过")


if __name__ == "__main__":
    _main()
