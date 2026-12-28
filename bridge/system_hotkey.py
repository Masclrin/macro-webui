# -*- coding: utf-8 -*-
"""Windows 系统级全局热键（RegisterHotKey）。

为什么需要它
------------
编辑器原来的热键两条路都不可靠：
  · 浏览器 DOM keydown：游戏全屏后 WebView 失焦，根本收不到按键；
  · pynput WH_KEYBOARD_LL：独占全屏 / RawInput / 反作弊 / 权限不同会收不到。

RegisterHotKey 是 Windows 在热键层拦截的组合键，不依赖窗口焦点或键盘钩子，
全屏游戏里也能稳定触发。它只用于**控制类**按键（全局暂停、启动/停止监听），
不参与宏触发键，避免抢走游戏里的普通按键。

组合键会被系统吃掉（不传给游戏），所以默认用 Ctrl+Alt+P / Ctrl+Alt+L 这种
游戏里基本不会用的组合，并加 MOD_NOREPEAT 防止长按连发。

非 Windows 平台全部静默降级为不可用，不影响其它功能。
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable, Dict, Optional, Tuple

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001

_MOD_NAMES = {
    "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN, "super": MOD_WIN, "meta": MOD_WIN,
}

_SPECIAL_KEYS = {
    "esc": 0x1B, "escape": 0x1B, "space": 0x20, "enter": 0x0D, "return": 0x0D,
    "tab": 0x09, "backspace": 0x08, "home": 0x24, "end": 0x23,
    "pgup": 0x21, "pageup": 0x21, "pgdn": 0x22, "pagedown": 0x22,
    "insert": 0x2D, "delete": 0x2E, "del": 0x2E,
    "pause": 0x13, "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
}
for _i in range(1, 25):
    _SPECIAL_KEYS[f"f{_i}"] = 0x6F + _i


def _char_vk(ch: str) -> Optional[int]:
    """单字符 → 虚拟键码；字母数字直接查表，避免依赖 VkKeyScanW 的 ctypes 签名。"""
    upper = ch.upper()
    if "A" <= upper <= "Z" or "0" <= upper <= "9":
        return ord(upper)
    try:
        user32 = ctypes.windll.user32
        user32.VkKeyScanW.restype = ctypes.c_short
        user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
        scanned = user32.VkKeyScanW(ch)
        return scanned & 0xFF if scanned != -1 else None
    except Exception:
        return None


def parse_hotkey(text: str) -> Optional[Tuple[int, int]]:
    """把 "ctrl+alt+p" 解析成 (flags, vk)；不合法返回 None。"""
    if not isinstance(text, str):
        return None
    parts = [p.strip().lower() for p in text.replace(" ", "").split("+") if p.strip()]
    if not parts:
        return None
    mods = MOD_NOREPEAT
    for part in parts[:-1]:
        if part not in _MOD_NAMES:
            return None
        mods |= _MOD_NAMES[part]
    key = parts[-1]
    vk = _SPECIAL_KEYS.get(key)
    if vk is None and len(key) == 1:
        vk = _char_vk(key)
    if not vk:
        return None
    return mods, vk


class SystemHotkeyManager:
    """一条守护线程 + 一个消息窗口 + 一组 WM_HOTKEY 回调。"""

    def __init__(self, callbacks: Dict[str, Callable[[], None]]):
        self.callbacks = dict(callbacks or {})
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._hwnd = None
        self._registered = []          # [(id, action)]
        self._wndproc_ref = None
        self._lock = threading.RLock()
        self._error: Optional[str] = None
        self._fallbacks: Dict[str, list] = {}
        self.active_config: Dict[str, str] = {}   # 实际注册成功的键（可能不是首选）
        self.failed: Dict[str, str] = {}

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def error(self) -> Optional[str]:
        return self._error

    def start(self, config: Dict[str, str], fallbacks: Dict[str, list] = None) -> bool:
        self._fallbacks = dict(fallbacks or {})
        self.active_config = {}
        self.failed = {}
        if not self.running:
            return self._start_thread(config)
        # 已在运行：重新注册（先让旧线程退出）
        self.stop()
        return self._start_thread(config)

    def _start_thread(self, config: Dict[str, str]) -> bool:
        if not self.callbacks:
            return False
        self._stop_event.clear()
        self._error = None
        self._thread = threading.Thread(
            target=self._run, args=(dict(config or {}),),
            name="MacroSystemHotkey", daemon=True,
        )
        self._thread.start()
        # 等窗口建好再返回（注册失败也要能报出来）
        for _ in range(60):
            if self._hwnd or self._error:
                break
            self._stop_event.wait(0.01)
        return bool(self._hwnd)

    def stop(self) -> None:
        self._stop_event.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)
        self._thread = None
        self._hwnd = None
        self._registered = []
        self.active_config = {}
        self.failed = {}

    def _run(self, config: Dict[str, str]) -> None:
        try:
            import platform
            if platform.system() != "Windows":
                self._error = "仅 Windows 支持系统级热键"
                return
            self._message_loop(config)
        except Exception as exc:  # noqa: BLE001
            self._error = f"系统热键线程异常: {exc}"
            print(f"[系统热键] {self._error}")

    def _message_loop(self, config: Dict[str, str]) -> None:
        # 使用独立的 WinDLL 实例：避免本模块给 PeekMessageW 等函数设置 argtypes 时
        # 污染全局 ctypes.windll.user32，导致 pynput 的监听线程报
        # "expected LP_MSG instance instead of pointer to MSG" 而直接退出（打包版必现）。
        user32 = ctypes.WinDLL('user32')
        kernel32 = ctypes.WinDLL('kernel32')
        # 64 位下必须显式声明，否则 HWND 被当成 32 位 int 截断，注册必失败
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.RegisterClassW.restype = ctypes.c_ushort
        user32.RegisterClassW.argtypes = [ctypes.c_void_p]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DefWindowProcW.restype = wintypes.LPARAM
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        user32.VkKeyScanW.restype = ctypes.c_short
        user32.VkKeyScanW.argtypes = [wintypes.WCHAR]

        WNDPROC = ctypes.WINFUNCTYPE(
            wintypes.LPARAM, wintypes.HWND, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM,
        )

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", getattr(wintypes, "HICON", wintypes.HANDLE)),
                ("hCursor", getattr(wintypes, "HCURSOR", wintypes.HANDLE)), ("hbrBackground", getattr(wintypes, "HBRUSH", wintypes.HANDLE)),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
            ]

        def wnd_proc(hwnd, msg, wparam, lparam):  # noqa: ANN001
            if msg == WM_HOTKEY:
                hotkey_id = int(wparam) & 0xFFFF
                with self._lock:
                    action = next((a for i, a in self._registered if i == hotkey_id), None)
                    callback = self.callbacks.get(action) if action else None
                if callback:
                    # 不阻塞消息泵：业务动作（尤其启停监听）可能持锁/等待
                    threading.Thread(
                        target=self._safe_call, args=(action, callback),
                        name=f"SysHotkey-{action}", daemon=True,
                    ).start()
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wnd_proc)  # 防止 GC 回收回调
        class_name = f"MacroSysHotkey_{id(self) & 0xFFFFFFFF}"
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = class_name
        if not user32.RegisterClassW(ctypes.byref(wc)):
            self._error = "注册热键窗口类失败"
            return

        hwnd = user32.CreateWindowExW(
            0, class_name, "Macro System Hotkey", 0,
            0, 0, 0, 0, wintypes.HWND(-3),  # HWND_MESSAGE
            None, wc.hInstance, None,
        )
        if not hwnd:
            self._error = "创建消息窗口失败"
            return
        self._hwnd = hwnd

        registered = []
        next_id = 1
        active = {}
        failed = {}
        for action, hotkey in config.items():
            if action not in self.callbacks:
                continue
            choices = [hotkey] + [x for x in self._fallbacks.get(action, []) if x != hotkey]
            for choice in choices:
                parsed = parse_hotkey(choice)
                if parsed is None:
                    continue
                mods, vk = parsed
                if user32.RegisterHotKey(hwnd, next_id, mods, vk):
                    registered.append((next_id, action))
                    active[action] = choice
                    print(f"[系统热键] 已注册 {action} ← {choice}")
                    next_id += 1
                    break
                print(f"[系统热键] {choice} 被占用，尝试下一个候选")
            else:
                failed[action] = hotkey
                print(f"[系统热键] 注册失败（所有候选都被占用）: {action}")
        with self._lock:
            self._registered = registered
        self.active_config = active
        self.failed = failed

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", wintypes.POINT),
            ]

        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]

        msg = MSG()
        while not self._stop_event.is_set():
            if user32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, PM_REMOVE):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            else:
                self._stop_event.wait(0.05)

        for hotkey_id, _action in registered:
            try:
                user32.UnregisterHotKey(hwnd, hotkey_id)
            except Exception:
                pass
        user32.DestroyWindow(hwnd)
        self._hwnd = None
        with self._lock:
            self._registered = []

    @staticmethod
    def _safe_call(action: str, callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception as exc:  # noqa: BLE001
            print(f"[系统热键] 动作 {action} 执行失败: {exc}")
