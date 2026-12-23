# -*- coding: utf-8 -*-
"""取点 / 取区域：坐标、区域、屏幕 / 窗口 / 相对框选。"""

import threading
from .common import _ok, _err


class PickerApiMixin:
    def pick_coordinate(self, mode="screen"):
        try:
            from threading import Event
            from pynput import mouse

            done = Event()
            result = {}

            def on_click(x, y, button, pressed):
                if button == mouse.Button.left and pressed:
                    import ctypes
                    user32 = ctypes.windll.user32
                    class POINT(ctypes.Structure):
                        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
                    pt = POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    result["phys_x"] = pt.x
                    result["phys_y"] = pt.y

                    if mode == "window":
                        try:
                            pt2 = POINT(pt.x, pt.y)
                            hwnd = user32.WindowFromPoint(pt2)
                            if hwnd:
                                root = user32.GetAncestor(hwnd, 2)
                                if root:
                                    hwnd = root
                                result["hwnd"] = hwnd
                                result["mode"] = "window"
                        except Exception:
                            pass

                    done.set()
                    return False

            listener = mouse.Listener(on_click=on_click)
            listener.start()

            def wait_and_respond():
                done.wait(timeout=30)
                listener.stop()
                if not result:
                    self._pending_pick_result = _err("坐标拾取超时")
                else:
                    self._pending_pick_result = _ok(result)

            self._pending_pick_result = None
            t = threading.Thread(target=wait_and_respond, daemon=True)
            t.start()

            return _ok({"status": "picking"})
        except Exception as e:
            return _err(f"坐标拾取失败: {e}")

    def get_pick_result(self):
        if hasattr(self, '_pending_pick_result') and self._pending_pick_result is not None:
            result = self._pending_pick_result
            self._pending_pick_result = None
            return result
        return _ok({"status": "picking"})

    def pick_region(self, mode="screen"):
        try:
            from threading import Event
            from pynput import mouse

            done = Event()
            start = {"x": None, "y": None}
            end = {"x": None, "y": None}

            def _get_cursor_pos():
                import ctypes
                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
                pt = POINT()
                ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                return pt.x, pt.y

            def on_click(x, y, button, pressed):
                if button != mouse.Button.left:
                    return
                cx, cy = _get_cursor_pos()
                if pressed:
                    start["x"] = cx
                    start["y"] = cy
                else:
                    end["x"] = cx
                    end["y"] = cy
                    done.set()
                    return False

            listener = mouse.Listener(on_click=on_click)
            listener.start()

            def wait_and_respond():
                done.wait(timeout=30)
                listener.stop()
                if start["x"] is None or end["x"] is None:
                    self._pending_region_result = _err("区域拾取超时")
                    return
                x = min(start["x"], end["x"])
                y = min(start["y"], end["y"])
                w = abs(end["x"] - start["x"])
                h = abs(end["y"] - start["y"])
                self._pending_region_result = _ok({
                    "phys_rect": [x, y, w, h],
                    "rect": [x, y, w, h],
                })

            self._pending_region_result = None
            t = threading.Thread(target=wait_and_respond, daemon=True)
            t.start()

            return _ok({"status": "picking"})
        except Exception as e:
            return _err(f"区域拾取失败: {e}")

    def get_region_result(self):
        if hasattr(self, '_pending_region_result') and self._pending_region_result is not None:
            result = self._pending_region_result
            self._pending_region_result = None
            return result
        return _ok({"status": "picking"})

    def screen_capture_pick(self):
        try:
            import mss
            import ctypes
            import numpy as np
            import base64
            import cv2
            from engine.coordinate import get_monitor_dpi_scale

            user32 = ctypes.windll.user32
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))

            sct = mss.mss()
            target = None
            for mon in sct.monitors[1:]:
                if (mon["left"] <= pt.x < mon["left"] + mon["width"] and
                        mon["top"] <= pt.y < mon["top"] + mon["height"]):
                    target = mon
                    break
            if target is None:
                target = sct.monitors[1]

            abs_x = target["left"]
            abs_y = target["top"]
            abs_w = target["width"]
            abs_h = target["height"]

            grab_region = {"left": abs_x, "top": abs_y, "width": abs_w, "height": abs_h}
            sct_img = sct.grab(grab_region)

            img = np.array(sct_img)
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

            img_h, img_w = img.shape[:2]

            _, buf = cv2.imencode(".png", img)
            img_b64 = base64.b64encode(buf).decode("ascii")

            monitor_dpi = get_monitor_dpi_scale(abs_x, abs_y)
            return _ok({
                "image": img_b64,
                "origin_x": abs_x,
                "origin_y": abs_y,
                "width": img_w,
                "height": img_h,
                "dpi_scale": monitor_dpi,
                "mode": "screen",
            })
        except Exception as e:
            return _err(f"屏幕截图拾取失败: {e}")

    def window_capture_pick(self, hwnd=None):
        try:
            import ctypes
            import mss
            import numpy as np
            import base64
            import cv2
            from engine.coordinate import get_monitor_dpi_scale

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                             ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            if not hwnd:
                user32 = ctypes.windll.user32
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                hwnd = user32.WindowFromPoint(pt)
                if hwnd:
                    root = user32.GetAncestor(hwnd, 2)
                    if root:
                        hwnd = root

            if not hwnd:
                return _err("未找到目标窗口")
            hwnd = int(hwnd)

            rect = RECT()
            ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect))
            pt2 = POINT()
            pt2.x = rect.left
            pt2.y = rect.top
            ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt2))

            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w <= 0 or h <= 0:
                return _err("窗口尺寸无效")

            abs_x = pt2.x
            abs_y = pt2.y
            grab_region = {"left": abs_x, "top": abs_y, "width": w, "height": h}
            sct = mss.mss()
            sct_img = sct.grab(grab_region)

            img = np.array(sct_img)
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

            img_h, img_w = img.shape[:2]

            _, buf = cv2.imencode(".png", img)
            img_b64 = base64.b64encode(buf).decode("ascii")

            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buf_title = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf_title, length + 1)

            cls_buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetClassNameW(hwnd, cls_buf, 256)

            window_dpi = get_monitor_dpi_scale(abs_x, abs_y)
            return _ok({
                "image": img_b64,
                "origin_x": abs_x,
                "origin_y": abs_y,
                "width": img_w,
                "height": img_h,
                "dpi_scale": window_dpi,
                "mode": "window",
                "hwnd": hwnd,
                "title": buf_title.value,
                "class_name": cls_buf.value,
            })
        except Exception as e:
            return _err(f"窗口截图拾取失败: {e}")

    def relative_capture_pick(self, hwnd=None):
        try:
            import ctypes
            import mss
            import numpy as np
            import base64
            import cv2
            from engine.coordinate import get_monitor_dpi_scale

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                             ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            if not hwnd:
                user32 = ctypes.windll.user32
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                hwnd = user32.WindowFromPoint(pt)
                if hwnd:
                    root = user32.GetAncestor(hwnd, 2)
                    if root:
                        hwnd = root

            if not hwnd:
                return _err("未找到目标窗口")
            hwnd = int(hwnd)

            rect = RECT()
            ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect))
            pt2 = POINT()
            pt2.x = rect.left
            pt2.y = rect.top
            ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt2))

            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w <= 0 or h <= 0:
                return _err("窗口尺寸无效")

            abs_x = pt2.x
            abs_y = pt2.y
            grab_region = {"left": abs_x, "top": abs_y, "width": w, "height": h}
            sct = mss.mss()
            sct_img = sct.grab(grab_region)

            img_arr = np.array(sct_img)
            img_arr = cv2.cvtColor(img_arr, cv2.COLOR_BGRA2BGR)

            img_h, img_w = img_arr.shape[:2]

            _, buf = cv2.imencode(".png", img_arr)
            img_b64 = base64.b64encode(buf).decode("ascii")

            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            buf_title = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf_title, length + 1)

            cls_buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetClassNameW(hwnd, cls_buf, 256)

            window_dpi = get_monitor_dpi_scale(abs_x, abs_y)
            return _ok({
                "image": img_b64,
                "origin_x": abs_x,
                "origin_y": abs_y,
                "width": img_w,
                "height": img_h,
                "window_width": img_w,
                "window_height": img_h,
                "dpi_scale": window_dpi,
                "mode": "relative",
                "hwnd": hwnd,
                "title": buf_title.value,
                "class_name": cls_buf.value,
            })
        except Exception as e:
            return _err(f"相对坐标截图拾取失败: {e}")
