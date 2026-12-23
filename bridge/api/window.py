# -*- coding: utf-8 -*-
"""屏幕与窗口信息、抓图、鼠标处窗口。"""

from .common import _ok, _err


class WindowApiMixin:
    def get_screen_info(self):
        try:
            import ctypes
            from engine.coordinate import get_dpi_scale
            user32 = ctypes.windll.user32
            width = user32.GetSystemMetrics(0)
            height = user32.GetSystemMetrics(1)
            dpi_scale = get_dpi_scale()
            return _ok({
                "width": width, "height": height,
                "dpi": int(dpi_scale * 96), "dpi_scale": dpi_scale,
            })
        except Exception as e:
            return _err(f"获取屏幕信息失败: {e}")

    @staticmethod
    def _clean_window_text(text):
        """清掉代理字符与控制字符。

        某些进程（输入法/IME 宿主、UWP 壳）的窗口标题可能含孤立代理字符，
        json.dumps 会直接抛 UnicodeEncodeError，导致整个 get_window_list 调用失败 ——
        前端只会看到一个「未找到可见窗口」的提示，表现为“窗口选择栏打不开”。
        这里统一做一次清洗，保证结果一定能被 pywebview 序列化。
        """
        if not text:
            return ""
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            text = text.encode("utf-8", "replace").decode("utf-8", "replace")
        return "".join(ch for ch in text if ch == "\t" or ord(ch) >= 32)

    def get_window_list(self, include_untitled=False):
        try:
            import ctypes

            user32 = ctypes.windll.user32

            def _collect(allow_untitled):
                result = []
                seen = set()

                def enum_callback(hwnd, _):
                    # 关键：无论走哪条分支都必须 return True（非零），
                    # 否则 EnumWindows 会在第一个不可见/无标题窗口处提前结束枚举。
                    try:
                        if not hwnd or hwnd in seen:
                            return True
                        seen.add(hwnd)
                        if not user32.IsWindowVisible(hwnd):
                            return True

                        length = user32.GetWindowTextLengthW(hwnd)
                        title = ""
                        if length and length > 0:
                            buf = ctypes.create_unicode_buffer(length + 1)
                            user32.GetWindowTextW(hwnd, buf, length + 1)
                            title = buf.value or ""

                        cls_buf = ctypes.create_unicode_buffer(256)
                        user32.GetClassNameW(hwnd, cls_buf, 256)
                        class_name = cls_buf.value or ""

                        title = self._clean_window_text(title)
                        class_name = self._clean_window_text(class_name)

                        if not title and not allow_untitled:
                            return True

                        result.append({
                            "title": title or class_name,
                            "hwnd": int(hwnd),
                            "class_name": class_name,
                        })
                    except Exception as exc:
                        print(f"[窗口枚举] 跳过异常窗口: {exc}")
                    return True

                # 句柄用 c_void_p 传递，避免 32 位截断
                WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                user32.EnumWindows(WNDENUMPROC(enum_callback), 0)
                return result

            windows = _collect(include_untitled)
            if not windows:
                # 放宽条件重试一次：部分全屏/独占程序标题为空，仅靠 IsWindowVisible 也需兜底
                windows = _collect(True)
            print(f"[窗口枚举] 共发现 {len(windows)} 个可选窗口")
            return _ok(windows)
        except Exception as e:
            print(f"[窗口枚举] 失败: {e}")
            return _err(f"获取窗口列表失败: {e}")

    def capture_monitor_at_mouse(self):
        try:
            import mss
            import ctypes
            import numpy as np
            import cv2
            import base64
            from engine.coordinate import get_monitor_dpi_scale

            user32 = ctypes.windll.user32
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))

            sct = mss.mss()
            target_monitor = None
            for mon in sct.monitors[1:]:
                if (mon["left"] <= pt.x < mon["left"] + mon["width"] and
                        mon["top"] <= pt.y < mon["top"] + mon["height"]):
                    target_monitor = mon
                    break

            if target_monitor is None:
                target_monitor = sct.monitors[1]

            abs_x = target_monitor["left"]
            abs_y = target_monitor["top"]
            abs_w = target_monitor["width"]
            abs_h = target_monitor["height"]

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
            })
        except Exception as e:
            return _err(f"截图失败: {e}")

    def capture_window(self, hwnd=None):
        try:
            import ctypes
            import mss
            import numpy as np
            import cv2
            import base64
            from engine.coordinate import get_monitor_dpi_scale

            if not hwnd:
                return _err("缺少窗口句柄")
            hwnd = int(hwnd)

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                             ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            rect = RECT()
            ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect))
            pt = POINT()
            pt.x = rect.left
            pt.y = rect.top
            ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt))

            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w <= 0 or h <= 0:
                return _err("窗口尺寸无效")

            abs_x = pt.x
            abs_y = pt.y
            grab_region = {"left": abs_x, "top": abs_y, "width": w, "height": h}
            sct = mss.mss()
            sct_img = sct.grab(grab_region)

            img = np.array(sct_img)
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

            img_h, img_w = img.shape[:2]

            _, buf = cv2.imencode(".png", img)
            img_b64 = base64.b64encode(buf).decode("ascii")

            window_dpi = get_monitor_dpi_scale(abs_x, abs_y)
            return _ok({
                "image": img_b64,
                "origin_x": abs_x,
                "origin_y": abs_y,
                "width": img_w,
                "height": img_h,
                "dpi_scale": window_dpi,
                "hwnd": hwnd,
            })
        except Exception as e:
            return _err(f"窗口截图失败: {e}")

    def get_window_at_mouse(self):
        try:
            import ctypes
            user32 = ctypes.windll.user32

            cursor_pt = ctypes.Structure()
            cursor_pt._fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            user32.GetCursorPos(ctypes.byref(cursor_pt))

            hwnd = user32.WindowFromPoint(cursor_pt)
            if hwnd:
                root_hwnd = user32.GetAncestor(hwnd, 2)
                if root_hwnd:
                    hwnd = root_hwnd

            if not hwnd or not user32.IsWindowVisible(hwnd):
                return _ok({"hwnd": None, "title": "", "class_name": "", "rect": [0, 0, 0, 0]})

            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

            cls_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls_buf, 256)

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                             ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
            rect = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))

            return _ok({
                "hwnd": hwnd,
                "title": title,
                "class_name": cls_buf.value,
                "rect": [rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top],
            })
        except Exception as e:
            return _err(f"获取窗口信息失败: {e}")
