# -*- coding: utf-8 -*-
"""系统级全局热键配置/解析回归（全屏游戏热键链路）。"""
from __future__ import annotations

from bridge.api.editor_hotkey import EditorHotkeyApiMixin
from bridge.system_hotkey import (
    MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, parse_hotkey,
)

FAILED = 0


def _check(cond, msg):
    global FAILED
    if cond:
        print(f"  OK {msg}")
    else:
        FAILED += 1
        print(f"  FAIL {msg}")


def test_parse_hotkey():
    print("[test_parse_hotkey]")
    flags, vk = parse_hotkey("ctrl+alt+p")
    _check(flags == MOD_CONTROL | MOD_ALT | MOD_NOREPEAT and vk == 0x50,
           f"ctrl+alt+p 解析正确（实得 {flags:#x}, {vk:#x}）")
    flags, vk = parse_hotkey("ctrl+shift+f8")
    _check(flags == MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT and vk == 0x77,
           f"ctrl+shift+f8 解析正确（实得 {flags:#x}, {vk:#x}）")
    _check(parse_hotkey("") is None and parse_hotkey("alt+unknown") is None,
           "空值/未知按键被拒绝")


def test_bridge_defaults():
    print("[test_bridge_defaults]")
    bridge = EditorHotkeyApiMixin()
    cfg = bridge._get_system_hotkey_config()
    _check(cfg["global_pause"] == "ctrl+alt+p", f"全局暂停默认不抢 F8（实得 {cfg}）")
    _check(cfg["toggle_listen"] == "ctrl+alt+l", "启动/停止监听有独立默认热键")
    _check(cfg["stop_all"] == "ctrl+alt+s", "停止全部宏有独立默认热键")
    bridge.SYS_HOTKEY_GLOBAL_PAUSE = ""
    _check(bridge._get_system_hotkey_config()["global_pause"] == "", "留空可关闭热键")


if __name__ == "__main__":
    test_parse_hotkey()
    test_bridge_defaults()
    print("\n全部通过" if not FAILED else f"\n{FAILED} 项失败")
    raise SystemExit(1 if FAILED else 0)
