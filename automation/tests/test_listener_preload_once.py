# -*- coding: utf-8 -*-
"""「启动全局宏监听」不再重复预加载 回归（2026-10-12 改造）。

背景：一次点击「启动全局宏监听」时，绑定宏被**加载/编译了两遍** ——
  · `bridge/listener_api.start_global_listeners()` 自己调了一次 `_reload_all_macro_caches()`；
  · 同时它启动的工作线程里 `executor.start_listeners()` 内部又做了一次「启动阶段预加载」。
日志里表现为 `[宏预编译] 启动监听-全量重载` 与 `开始启动阶段预加载` 各跑一遍，
子宏也随之被重复导入，启动时间白翻一倍。

改造后：**新起监听**时只由 `executor.start_listeners()` 预加载一次；
只有「监听已经在跑」时才走 `_reload_all_macro_caches()`（把期间改过的宏读进来）。

本测试锁住（都带反向断言）：
1. 新起监听：executor 的预加载被调用 1 次，而桥接层**不再**额外全量重载（计数 == 0）；
2. 重复点击（已在跑）：只刷新缓存，**不再**新起监听线程（start 次数恒为 1）。

运行：`python -m automation.tests.test_listener_preload_once`
"""
import sys
import threading
import time

from bridge.listener_api import ListenerApiMixin

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


class _FakeExecutor:
    """最小替代：只实现 listener_api 用到的接口。"""
    MACRO_BINDINGS = {"x": "宏/a.json"}
    RTSS_STARTUP_CHECK_MODE = "off"

    def __init__(self):
        self.start_calls = 0
        self.reload_calls = []          # 桥接层发起的刷新
        self.preload_calls = 0          # 模拟 executor 内部的"启动阶段预加载"
        self.running = False
        self._stop = threading.Event()

    def get_listener_state(self):
        return {"running": self.running}

    def start_listeners(self):
        self.start_calls += 1
        self.preload_calls += 1         # ← 启动阶段预加载（真实实现里在这里）
        self.running = True
        self._stop.wait(3)              # 阻塞，模拟真实监听循环
        self.running = False

    def request_stop_listeners(self):
        self._stop.set()

    def rtss_startup_check(self, mode):
        pass

    def refresh_compiled_cache_for_trigger(self, trigger, reason="绑定更新"):
        self.reload_calls.append((trigger, reason))

    def invalidate_compiled_cache_for_trigger(self, trigger):
        pass


class _FakeConsole:
    def __init__(self):
        self.lines = []

    def push(self, text, stream="stdout"):
        self.lines.append((text, stream))


class _Api(ListenerApiMixin):
    def __init__(self):
        self.executor = _FakeExecutor()
        self._bridge_lock = threading.Lock()
        self._listener_thread = None
        self.console = _FakeConsole()

    def _ok(self, **kw):
        return {"ok": True, **kw}

    def _fail(self, error, detail=""):
        return {"ok": False, "error": error, "detail": detail}

    def _refresh_binding_cache(self, trigger_key, reason="绑定更新"):
        self.executor.refresh_compiled_cache_for_trigger(trigger_key, reason=reason)


def _wait(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def test_fresh_start_preloads_once():
    api = _Api()
    try:
        ret = api.start_global_listeners()
        _check(ret.get("ok") and ret.get("started") is True, f"新起监听返回 started（{ret}）")
        _wait(lambda: api.executor.start_calls == 1)
        _check(api.executor.start_calls == 1, f"start_listeners 只被调 1 次（实得 {api.executor.start_calls}）")
        _check(api.executor.preload_calls == 1, f"启动阶段预加载 1 次（实得 {api.executor.preload_calls}）")
        # ★ 反向断言：桥接层不得再额外全量重载
        _check(api.executor.reload_calls == [],
               f"桥接层不再重复全量重载（实得 {api.executor.reload_calls}）")
    finally:
        api.stop_global_listeners()
        _wait(lambda: not api.executor.running, 2.0)


def test_second_click_only_reloads():
    api = _Api()
    try:
        api.start_global_listeners()
        _wait(lambda: api.executor.start_calls == 1 and api.executor.running)

        ret = api.start_global_listeners()   # 已在跑 → 第二次点击
        _check(ret.get("already_running") is True, f"第二次点击识别为 already_running（{ret}）")
        _check(api.executor.start_calls == 1,
               f"不再新起监听线程，start 次数仍为 1（实得 {api.executor.start_calls}）")
        _check(len(api.executor.reload_calls) == 1,
               f"走了一次缓存刷新（实得 {api.executor.reload_calls}）")
        if api.executor.reload_calls:
            _check(api.executor.reload_calls[0][1] == "启动监听-全量重载",
                   f"刷新 reason 正确（实得 {api.executor.reload_calls[0][1]}）")
    finally:
        api.stop_global_listeners()
        _wait(lambda: not api.executor.running, 2.0)


if __name__ == "__main__":
    for fn in (test_fresh_start_preloads_once, test_second_click_only_reloads):
        print(f"[{fn.__name__}]")
        try:
            fn()
        except AssertionError as exc:
            FAILED += 1
            print(f"  FAIL: {exc}")
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    sys.exit(1 if FAILED else 0)
