# -*- coding: utf-8 -*-
"""编辑器全局热键：配置读取、按键监听与动作分发。"""

import os
import threading
from .common import _ok, _automation_available, _pynput_available, _pynput_keyboard, _normalize_hotkey_name, _hotkey_str_to_pynput, register_builtin_nodes
from bridge.system_hotkey import SystemHotkeyManager


class EditorHotkeyApiMixin:
    _editor_hotkey_listener = None
    _system_hotkey_manager = None
    # 首选组合被别的软件占用时自动依次尝试（游戏里都很少用）
    _SYS_HOTKEY_FALLBACKS = {
        "global_pause": ["ctrl+alt+f8", "alt+p", "ctrl+shift+p", "ctrl+alt+g"],
        "toggle_listen": ["ctrl+alt+f9", "alt+l", "ctrl+shift+l", "ctrl+alt+j"],
        "stop_all": ["ctrl+alt+f10", "alt+s", "ctrl+shift+s", "ctrl+alt+k"],
    }

    def _init_automation(self):
        if not hasattr(self, '_editor_hotkey_lock'):
            self._editor_hotkey_lock = threading.Lock()
        if not hasattr(self, '_editor_hotkey_pressed_keys'):
            self._editor_hotkey_pressed_keys = set()
        if _automation_available:
            register_builtin_nodes()
        self._start_editor_hotkey_listener()

    def _get_editor_hotkey_config(self):
        enabled = getattr(self, 'HOTKEY_ENABLED', True)
        run_key = str(getattr(self, 'HOTKEY_RUN', 'F6')).strip()
        pause_key = str(getattr(self, 'HOTKEY_PAUSE', 'F7')).strip()
        stop_key = str(getattr(self, 'HOTKEY_STOP', 'F8')).strip()
        fullscreen_key = str(getattr(self, 'HOTKEY_FULLSCREEN', 'F11')).strip()
        return {
            "enabled": enabled,
            "run": run_key,
            "pause": pause_key,
            "stop": stop_key,
            "fullscreen": fullscreen_key,
        }

    def _build_hotkey_action_map(self):
        cfg = self._get_editor_hotkey_config()
        action_map = {}
        if cfg["enabled"]:
            if cfg["run"]:
                key_lower = cfg["run"].lower()
                pk = _hotkey_str_to_pynput(key_lower)
                if pk is not None:
                    action_map[key_lower] = ("run", pk)
            if cfg["pause"]:
                key_lower = cfg["pause"].lower()
                pk = _hotkey_str_to_pynput(key_lower)
                if pk is not None and key_lower not in action_map:
                    action_map[key_lower] = ("pause", pk)
            if cfg["stop"]:
                key_lower = cfg["stop"].lower()
                pk = _hotkey_str_to_pynput(key_lower)
                if pk is not None and key_lower not in action_map:
                    action_map[key_lower] = ("stop", pk)
            if cfg["fullscreen"]:
                key_lower = cfg["fullscreen"].lower()
                pk = _hotkey_str_to_pynput(key_lower)
                if pk is not None and key_lower not in action_map:
                    action_map[key_lower] = ("fullscreen", pk)
        return action_map

    def _is_webview_focused(self):
        try:
            import ctypes
            hwnd_foreground = ctypes.windll.user32.GetForegroundWindow()
            if not hwnd_foreground:
                return False
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd_foreground, ctypes.byref(pid))
            return pid.value == os.getpid()
        except Exception:
            return False

    def _on_editor_hotkey_press(self, key):
        try:
            key_name = _normalize_hotkey_name(key)
            if not key_name:
                return
            with self._editor_hotkey_lock:
                if key_name in self._editor_hotkey_pressed_keys:
                    return
                self._editor_hotkey_pressed_keys.add(key_name)
            focused = self._is_webview_focused()
            action_map = self._build_hotkey_action_map()
            if key_name in action_map:
                action = action_map[key_name][0]
                if focused:
                    return
                print(f"[编辑器热键] 全局按键 {key_name} → 动作 {action} (webview未聚焦，后端派发)")
                self._dispatch_editor_hotkey_action(action)
        except Exception as e:
            print(f"[编辑器热键] 按键处理异常: {e}")

    def _on_editor_hotkey_release(self, key):
        try:
            key_name = _normalize_hotkey_name(key)
            if not key_name:
                return
            with self._editor_hotkey_lock:
                self._editor_hotkey_pressed_keys.discard(key_name)
        except Exception:
            pass

    def _dispatch_editor_hotkey_action(self, action):
        try:
            import webview
            window = None
            if self._window is not None:
                window = self._window
            elif webview.windows:
                window = webview.windows[0]
            if window is None:
                return
            js_code = (
                "if(window._onGlobalEditorHotkey)"
                "{window._onGlobalEditorHotkey('" + action + "');}"
            )
            try:
                window.evaluate_js(js_code)
            except Exception:
                def _retry():
                    try:
                        window.evaluate_js(js_code)
                    except Exception:
                        pass
                threading.Timer(0.1, _retry).start()
        except Exception:
            pass

    def _start_editor_hotkey_listener(self):
        if not _pynput_available:
            print("[编辑器热键] pynput 不可用，全局热键监听未启动")
            return
        with self._editor_hotkey_lock:
            if self._editor_hotkey_listener is not None:
                return
            try:
                listener = _pynput_keyboard.Listener(
                    on_press=self._on_editor_hotkey_press,
                    on_release=self._on_editor_hotkey_release,
                )
                listener.daemon = True
                listener.start()
                self._editor_hotkey_listener = listener
                cfg = self._get_editor_hotkey_config()
                print(f"[编辑器热键] 全局监听已启动: enabled={cfg['enabled']}, run={cfg['run']}, pause={cfg['pause']}, stop={cfg['stop']}, fullscreen={cfg['fullscreen']}")
            except Exception as e:
                self._editor_hotkey_listener = None
                print(f"[编辑器热键] 启动失败: {e}")

    def _stop_editor_hotkey_listener(self):
        with self._editor_hotkey_lock:
            if self._editor_hotkey_listener is not None:
                try:
                    self._editor_hotkey_listener.stop()
                except Exception:
                    pass
                self._editor_hotkey_listener = None
            self._editor_hotkey_pressed_keys.clear()

    def _restart_editor_hotkey_listener(self):
        self._stop_editor_hotkey_listener()
        self._start_editor_hotkey_listener()
        # 系统级热键也要跟着参数改动重新注册
        try:
            self._restart_system_hotkeys()
        except Exception as exc:  # noqa: BLE001
            print(f"[系统热键] 重启失败: {exc}")

    # ── 系统级热键（游戏全屏下唯一可靠的一路）─────────────────
    def _get_system_hotkey_config(self):
        """组合键默认 Ctrl+Alt+P / Ctrl+Alt+L，不抢游戏里的单键。"""
        return {
            "global_pause": str(getattr(self, "SYS_HOTKEY_GLOBAL_PAUSE", "ctrl+alt+p") or "").strip(),
            "toggle_listen": str(getattr(self, "SYS_HOTKEY_TOGGLE_LISTEN", "ctrl+alt+l") or "").strip(),
            "stop_all": str(getattr(self, "SYS_HOTKEY_STOP_ALL", "ctrl+alt+s") or "").strip(),
        }

    def _init_system_hotkeys(self):
        cfg = self._get_system_hotkey_config()
        raw_callbacks = {
            "global_pause": lambda: self.toggle_global_pause() if hasattr(self, "toggle_global_pause") else None,
            "toggle_listen": lambda: self.toggle_global_listeners() if hasattr(self, "toggle_global_listeners") else None,
            "stop_all": lambda: self.stop_all_macros() if hasattr(self, "stop_all_macros") else None,
        }

        def wrapped(action):
            def _run():
                # 同一物理按键也被 pynput 看到时，让执行框架跳过它（避免双触发）
                key_text = ''
                mgr = getattr(self, '_system_hotkey_manager', None)
                if mgr is not None:
                    key_text = mgr.active_config.get(action, '')
                editor = getattr(self, 'executor', None)
                if key_text and editor is not None and hasattr(editor, 'mark_system_hotkey_fired'):
                    try:
                        editor.mark_system_hotkey_fired(key_text)
                    except Exception:
                        pass
                raw_callbacks[action]()
            return _run

        callbacks = {action: wrapped(action) for action in raw_callbacks}
        mgr = SystemHotkeyManager(callbacks)
        try:
            ok = mgr.start(cfg, fallbacks=self._SYS_HOTKEY_FALLBACKS)
            if ok:
                print(f"[系统热键] 已启动: 首选={cfg} 实际={mgr.active_config}")
            else:
                print(f"[系统热键] 未注册任何热键（非 Windows 或配置为空）: {mgr.error or ''}")
        except Exception as exc:  # noqa: BLE001
            print(f"[系统热键] 启动失败: {exc}")
        self._system_hotkey_manager = mgr
        return mgr

    def _restart_system_hotkeys(self):
        if self._system_hotkey_manager is not None:
            try:
                self._system_hotkey_manager.stop()
            except Exception:
                pass
        return self._init_system_hotkeys()

    def sync_editor_hotkeys(self):
        self._restart_system_hotkeys()
        return _ok({"synced": True})

    def get_editor_hotkey_config(self):
        cfg = self._get_editor_hotkey_config()
        cfg.update({
            "sys_global_pause": getattr(self, "SYS_HOTKEY_GLOBAL_PAUSE", "ctrl+alt+p"),
            "sys_toggle_listen": getattr(self, "SYS_HOTKEY_TOGGLE_LISTEN", "ctrl+alt+l"),
            "sys_stop_all": getattr(self, "SYS_HOTKEY_STOP_ALL", "ctrl+alt+s"),
            "sys_running": bool(self._system_hotkey_manager and self._system_hotkey_manager.running),
            "sys_active": (self._system_hotkey_manager.active_config if self._system_hotkey_manager else {}),
            "sys_failed": (self._system_hotkey_manager.failed if self._system_hotkey_manager else {}),
            "sys_error": (self._system_hotkey_manager.error if self._system_hotkey_manager else None),
        })
        return _ok(cfg)
