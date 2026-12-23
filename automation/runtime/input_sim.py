# -*- coding: utf-8 -*-
"""键鼠模拟底层：_send_key / _send_click / _do_click / _interpolated_move / _get_cursor_pos。

2026-10-13 从 `automation/engine.py` 原样搬出。被 action / preset 等 handler
经门面导入；Interception 会话可用时走会话，否则回退 SendInput。
"""
from engine.input_sendinput import send_key_sendinput, send_click_sendinput, set_cursor_pos
from engine.precision import precise_sleep_v5 as precise_sleep
from automation.runtime.context import ExecContext


def _send_key(vk, up, ctx: ExecContext):
    if ctx.interception_session:
        ctx.interception_session.send_key(vk, up)
    else:
        send_key_sendinput(vk, up)


def _send_click(left, up, ctx: ExecContext):
    if ctx.interception_session:
        ctx.interception_session.send_click(left=left, up=up)
    else:
        send_click_sendinput(left=left, up=up)


def _do_click(button, click_type, hold_time, stop_event, ctx: ExecContext = None, pause_event=None, press_ms=None):
    """发出一次点击。

    press_ms：按下到抬起的间隔（毫秒）。None=跟随 ctx.click_press_ms
    （全局设置，默认 1ms）；旧实现硬编码 10ms（T3-5b 改为可配）。
    仅 click / dblclick 两类有该间隔；press/release 是单次事件，
    long_press 用 hold_time，均不受影响。
    """
    if press_ms is None:
        press_ms = getattr(ctx, "click_press_ms", 1) if ctx is not None else 1
    try:
        press_s = max(0, int(press_ms)) / 1000.0
    except (TypeError, ValueError):
        press_s = 0.001
    if button == "middle":
        left = None
    else:
        left = (button == "left")
    if click_type == "press":
        _send_click(left, False, ctx) if ctx else send_click_sendinput(left=left, up=False)
        return
    if click_type == "release":
        _send_click(left, True, ctx) if ctx else send_click_sendinput(left=left, up=True)
        return
    if click_type == "long_press":
        _send_click(left, False, ctx) if ctx else send_click_sendinput(left=left, up=False)
        if hold_time > 0:
            precise_sleep(hold_time / 1000.0, stop_event, pause_event=pause_event)
        _send_click(left, True, ctx) if ctx else send_click_sendinput(left=left, up=True)
        return
    if click_type == "dblclick":
        for _ in range(2):
            _send_click(left, False, ctx) if ctx else send_click_sendinput(left=left, up=False)
            precise_sleep(press_s, stop_event, pause_event=pause_event)
            _send_click(left, True, ctx) if ctx else send_click_sendinput(left=left, up=True)
            precise_sleep(press_s, stop_event, pause_event=pause_event)
        return
    _send_click(left, False, ctx) if ctx else send_click_sendinput(left=left, up=False)
    precise_sleep(press_s, stop_event, pause_event=pause_event)
    _send_click(left, True, ctx) if ctx else send_click_sendinput(left=left, up=True)


def _interpolated_move(phys_x, phys_y, duration_ms, stop_event, pause_event=None):
    steps = max(1, min(int(duration_ms / 10), 100))
    step_delay = duration_ms / 1000.0 / steps
    cx, cy = _get_cursor_pos()
    for i in range(1, steps + 1):
        if stop_event.is_set():
            return
        t = i / steps
        x = int(cx + (phys_x - cx) * t)
        y = int(cy + (phys_y - cy) * t)
        set_cursor_pos(x, y)
        if i < steps:
            precise_sleep(step_delay, stop_event, pause_event=pause_event)


def _get_cursor_pos():
    import ctypes
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y
