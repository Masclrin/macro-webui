# -*- coding: utf-8 -*-
"""坐标叠加预览：节点规则提取、画布绘制、DXGI 采集与弹窗。"""

import json

import numpy as np

from .common import _ok, _err


class CoordOverlayApiMixin:
    _NODE_COLOR_PALETTE = [
        (0, 255, 128), (255, 200, 0), (128, 128, 255), (0, 200, 255),
        (255, 128, 0), (200, 0, 255), (255, 100, 100), (100, 255, 200),
        (200, 255, 100), (255, 180, 180), (180, 180, 255), (180, 255, 180),
    ]

    _COORD_NODE_RULES = {
        "action/mouse_click": {"points": [("x", "y")], "regions": [], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "action/mouse_move": {"points": [("x", "y")], "regions": [], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "action/mouse_move_rel": {"points": [("dx", "dy")], "regions": [], "mode_key": None, "hwnd_key": None},
        "detection/capture_source": {"points": [], "regions": [], "mode_key": None, "hwnd_key": None},
        "detection/check_color": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "detection/check_ocr": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "detection/check_image": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "detection/check_screen": {"points": [], "regions": ["region"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "detection/check_digits": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "monitor/monitor_color": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "monitor/monitor_ocr": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "preset/preset_click": {"points": [("x", "y")], "regions": [], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "preset/preset_find_click": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "preset/preset_read_text": {"points": [], "regions": ["rect"], "mode_key": "mode", "hwnd_key": "hwnd_var"},
        "utility/bookmark": {"points": [("x", "y")], "regions": [["x", "y", "w", "h"]], "mode_key": "mode", "hwnd_key": "hwnd_var"},
    }
    def _extract_coord_overlays(self, nodes, node_defs=None):
        import logging
        _logger = logging.getLogger("coord_overlay")
        overlays = []
        color_idx = 0
        coord_types = set()
        for node in nodes:
            ntype = node.get("type", "")
            params = node.get("params", {}) or {}
            node_id = node.get("id", "")
            custom_name = node.get("customName", "")

            rules = self._COORD_NODE_RULES.get(ntype)
            if not rules:
                if ntype.startswith("plugin/"):
                    rules = self._extract_plugin_coord_rules(params)
                if not rules:
                    continue

            coord_types.add(ntype)
            mode = params.get(rules.get("mode_key"), "screen") if rules.get("mode_key") else "screen"
            hwnd_var = params.get(rules.get("hwnd_key"), "") if rules.get("hwnd_key") else ""

            display_name = custom_name or ntype.split("/")[-1]
            color = self._NODE_COLOR_PALETTE[color_idx % len(self._NODE_COLOR_PALETTE)]
            color_idx += 1

            for point_keys in rules.get("points", []):
                if isinstance(point_keys, tuple) and len(point_keys) == 2:
                    x_val = params.get(point_keys[0], 0)
                    y_val = params.get(point_keys[1], 0)
                    try:
                        x_val = float(x_val) if str(x_val).strip() else 0
                        y_val = float(y_val) if str(y_val).strip() else 0
                    except (ValueError, TypeError):
                        continue
                    if x_val == 0 and y_val == 0:
                        continue
                    overlays.append({
                        "type": "point",
                        "x": x_val, "y": y_val,
                        "mode": mode, "hwnd_var": hwnd_var,
                        "label": display_name,
                        "color": color,
                        "node_id": node_id,
                    })

            for region_key in rules.get("regions", []):
                rect_val = params.get(region_key, [0, 0, 0, 0])
                if isinstance(region_key, list):
                    try:
                        vals = [float(params.get(k, 0)) for k in region_key]
                        rect_val = vals
                    except (ValueError, TypeError):
                        continue
                if not isinstance(rect_val, (list, tuple)) or len(rect_val) < 4:
                    continue
                try:
                    r = [float(v) for v in rect_val[:4]]
                except (ValueError, TypeError):
                    continue
                if r[2] == 0 and r[3] == 0:
                    continue
                overlays.append({
                    "type": "region",
                    "rect": r,
                    "mode": mode, "hwnd_var": hwnd_var,
                    "label": display_name,
                    "color": color,
                    "node_id": node_id,
                })

        _logger.info("[截图坐标] 匹配的坐标节点类型: %s, 总叠加数: %d", coord_types, len(overlays))
        return overlays

    def _extract_plugin_coord_rules(self, params):
        has_mode = "mode" in params and isinstance(params.get("mode"), str)
        mode_val = params.get("mode", "screen")
        if has_mode and mode_val in ("screen", "window", "relative"):
            points = []
            regions = []
            for k, v in params.items():
                if isinstance(v, (list, tuple)) and len(v) == 4:
                    regions.append(k)
            if regions:
                return {
                    "points": points, "regions": regions,
                    "mode_key": "mode", "hwnd_key": "hwnd_var",
                }
        return None

    def _draw_coord_overlays(self, img, overlays, hwnd=None, origin_x=0, origin_y=0):
        import cv2
        from engine.coordinate import resolve_coords, resolve_region

        if not overlays or img is None or img.size == 0:
            return img

        h, w = img.shape[:2]

        def _resolve_hwnd(ov):
            hv = ov.get("hwnd_var", "")
            if hv:
                try:
                    return int(hv)
                except (ValueError, TypeError):
                    pass
            if hwnd:
                try:
                    return int(hwnd)
                except (ValueError, TypeError):
                    pass
            return None

        try:
            from PIL import Image, ImageDraw, ImageFont
            has_pil = True
        except ImportError:
            has_pil = False

        font_path = None
        if has_pil:
            import os
            for fp in [
                "C:/Windows/Fonts/msyh.ttc",
                "C:/Windows/Fonts/simhei.ttf",
                "C:/Windows/Fonts/simsun.ttc",
            ]:
                if os.path.exists(fp):
                    font_path = fp
                    break

        use_pil = has_pil and font_path is not None
        pil_img = None
        pil_draw = None
        pil_font = None
        has_chinese = any(ord(c) > 127 for ov in overlays for c in str(ov.get("label", "")))

        if use_pil and has_chinese:
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(img_rgb)
            pil_draw = ImageDraw.Draw(pil_img)
            try:
                pil_font = ImageFont.truetype(font_path, 14)
            except Exception:
                pil_font = None
                use_pil = False
        else:
            use_pil = False

        for ov in overlays:
            color = ov.get("color", (0, 255, 128))
            color_rgb = (color[2], color[1], color[0])
            label = ov.get("label", "")
            mode = ov.get("mode", "screen")

            if ov["type"] == "point":
                x, y = ov["x"], ov["y"]
                if mode == "screen":
                    sx, sy = int(x) - origin_x, int(y) - origin_y
                else:
                    ov_hwnd = _resolve_hwnd(ov)
                    abs_x, abs_y = resolve_coords(mode, x, y, ov_hwnd)
                    sx, sy = abs_x - origin_x, abs_y - origin_y

                if -50 <= sx < w + 50 and -50 <= sy < h + 50:
                    cross_len = 15
                    if use_pil:
                        pil_draw.line([(sx - cross_len, sy), (sx + cross_len, sy)], fill=color_rgb, width=2)
                        pil_draw.line([(sx, sy - cross_len), (sx, sy + cross_len)], fill=color_rgb, width=2)
                        pil_draw.ellipse([(sx - 4, sy - 4), (sx + 4, sy + 4)], fill=color_rgb)
                        text = f"{label} ({int(x)},{int(y)})"
                        if pil_font:
                            pil_draw.text((sx + 8, sy - 18), text, fill=color_rgb, font=pil_font)
                    else:
                        cv2.line(img, (sx - cross_len, sy), (sx + cross_len, sy), color, 2)
                        cv2.line(img, (sx, sy - cross_len), (sx, sy + cross_len), color, 2)
                        cv2.circle(img, (sx, sy), 4, color, -1)
                        text = f"({int(x)},{int(y)})"
                        cv2.putText(img, text, (sx + 8, sy - 8),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)

            elif ov["type"] == "region":
                rect = ov["rect"]
                if mode == "screen":
                    rx = int(rect[0]) - origin_x
                    ry = int(rect[1]) - origin_y
                    rw, rh = int(rect[2]), int(rect[3])
                else:
                    ov_hwnd = _resolve_hwnd(ov)
                    abs_x, abs_y, rw, rh = resolve_region(mode, rect, ov_hwnd)
                    rx, ry = abs_x - origin_x, abs_y - origin_y

                if rw > 0 and rh > 0:
                    if use_pil:
                        pil_draw.rectangle([(rx, ry), (rx + rw, ry + rh)], outline=color_rgb, width=2)
                        text = f"{label} [{int(rect[0])},{int(rect[1])},{int(rect[2])},{int(rect[3])}]"
                        if pil_font:
                            pil_draw.text((rx + 4, ry - 18), text, fill=color_rgb, font=pil_font)
                    else:
                        cv2.rectangle(img, (rx, ry), (rx + rw, ry + rh), color, 2)
                        text = f"[{int(rect[0])},{int(rect[1])},{int(rect[2])},{int(rect[3])}]"
                        cv2.putText(img, text, (rx + 4, ry - 8),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1)

        if use_pil and pil_img is not None:
            img_rgb = np.array(pil_img)
            img = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

        return img

    def _capture_bitblt_region(self, left, top, width, height):
        import ctypes
        import ctypes.wintypes
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        w, h = int(width), int(height)
        l, t = int(left), int(top)
        if w <= 0 or h <= 0:
            return None
        hdc = user32.GetDC(0)
        if not hdc:
            return None
        hdc_mem = None
        hbitmap = None
        old_bmp = None
        try:
            hdc_mem = gdi32.CreateCompatibleDC(hdc)
            if not hdc_mem:
                return None
            from ctypes import Structure, c_uint, c_long, sizeof, byref, c_ubyte, c_void_p
            class BITMAPINFOHEADER(Structure):
                _fields_ = [
                    ("biSize", c_uint), ("biWidth", c_long), ("biHeight", c_long),
                    ("biPlanes", ctypes.wintypes.WORD), ("biBitCount", ctypes.wintypes.WORD),
                    ("biCompression", c_uint), ("biSizeImage", c_uint),
                    ("biXPelsPerMeter", c_long), ("biYPelsPerMeter", c_long),
                    ("biClrUsed", c_uint), ("biClrImportant", c_uint),
                ]
            bi = BITMAPINFOHEADER()
            bi.biSize = sizeof(BITMAPINFOHEADER)
            bi.biWidth = w
            bi.biHeight = -h
            bi.biPlanes = 1
            bi.biBitCount = 32
            bi.biCompression = 0
            bi.biSizeImage = w * h * 4
            ppv_bits = c_void_p()
            hbitmap = gdi32.CreateDIBSection(hdc_mem, byref(bi), 0, byref(ppv_bits), None, 0)
            if not hbitmap or not ppv_bits:
                return None
            old_bmp = gdi32.SelectObject(hdc_mem, hbitmap)
            gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc, l, t, 0x00CC0020)
            buf_size = w * h * 4
            pixel_buf = (c_ubyte * buf_size)()
            gdi32.GetDIBits(hdc_mem, hbitmap, 0, h, pixel_buf, byref(bi), 0)
            frame = np.frombuffer(pixel_buf, dtype=np.uint8).reshape((h, w, 4))
            return frame[:, :, :3].copy()
        except Exception:
            return None
        finally:
            if hdc_mem is not None and old_bmp is not None:
                try:
                    gdi32.SelectObject(hdc_mem, old_bmp)
                except Exception:
                    pass
            if hbitmap is not None:
                try:
                    gdi32.DeleteObject(hbitmap)
                except Exception:
                    pass
            if hdc_mem is not None:
                try:
                    gdi32.DeleteDC(hdc_mem)
                except Exception:
                    pass
            try:
                user32.ReleaseDC(0, hdc)
            except Exception:
                pass

    def capture_coordinate_overlay(self, graph_json=None, capture_method="mss", hwnd=None, monitor_index=-1):
        try:
            import cv2
            import base64
            import mss
            import ctypes
            import logging
            from engine.coordinate import get_dpi_scale, get_monitor_dpi_scale

            _logger = logging.getLogger("coord_overlay")

            if graph_json is not None:
                self._last_overlay_graph_json = graph_json
            else:
                graph_json = getattr(self, '_last_overlay_graph_json', None)

            if graph_json and isinstance(graph_json, str):
                graph_data = json.loads(graph_json)
            elif graph_json:
                graph_data = graph_json
            else:
                graph_data = {}

            nodes = graph_data.get("nodes", [])
            if not nodes:
                graph_obj = graph_data.get("graph", {})
                if graph_obj:
                    nodes = graph_obj.get("nodes", [])

            _logger.info("[截图坐标] 收到 %d 个节点, graph_json类型=%s", len(nodes), type(graph_json).__name__)

            overlays = self._extract_coord_overlays(nodes)

            _logger.info("[截图坐标] 提取到 %d 个坐标叠加", len(overlays))

            sct = mss.mss()
            img = None
            actual_method = capture_method
            origin_x, origin_y = 0, 0

            if monitor_index >= 0 and monitor_index < len(sct.monitors) - 1:
                target = sct.monitors[monitor_index + 1]
            else:
                target = sct.monitors[0]
            origin_x = target["left"]
            origin_y = target["top"]

            if capture_method == "dxgi":
                if monitor_index < 0:
                    actual_method = "mss (DXGI不支持全部显示器)"
                else:
                    try:
                        from automation.detection.dxgi_capture import _DXGICaptureImpl
                        from engine.coordinate import mss_index_to_dxgi_output
                        output_idx = mss_index_to_dxgi_output(monitor_index)
                        need_reinit = False
                        if not hasattr(self, '_coord_overlay_dxgi'):
                            self._coord_overlay_dxgi = _DXGICaptureImpl()
                            self._coord_overlay_dxgi_initialized = False
                            self._coord_overlay_dxgi_output_idx = -1
                        dxgi = self._coord_overlay_dxgi
                        if self._coord_overlay_dxgi_output_idx != output_idx:
                            need_reinit = True
                        if need_reinit and self._coord_overlay_dxgi_initialized:
                            if dxgi.is_running():
                                dxgi.stop_background()
                            self._coord_overlay_dxgi_initialized = False
                        if not self._coord_overlay_dxgi_initialized:
                            self._coord_overlay_dxgi_initialized = dxgi.initialize(adapter_idx=0, output_idx=output_idx)
                            if self._coord_overlay_dxgi_initialized:
                                self._coord_overlay_dxgi_output_idx = output_idx
                                _logger.info("[截图坐标] DXGI 初始化 output_idx=%d", output_idx)
                        if self._coord_overlay_dxgi_initialized:
                            if not dxgi.is_running():
                                dxgi.start_background(fps=10)
                            frame = dxgi.get_latest_frame()
                            if frame is not None:
                                img = frame[:, :, :3] if frame.ndim == 3 and frame.shape[2] == 4 else frame
                                actual_method = "dxgi(显示器" + str(output_idx + 1) + ")"
                                dxgi_origin = dxgi.get_output_origin()
                                origin_x, origin_y = dxgi_origin[0], dxgi_origin[1]
                            else:
                                actual_method = "dxgi (无帧,回退mss)"
                    except Exception as e:
                        _logger.warning("[截图坐标] DXGI 异常: %s", e)
                        actual_method = "dxgi (异常,回退mss)"

            elif capture_method == "bitblt":
                bitblt_img = self._capture_bitblt_region(
                    target["left"], target["top"], target["width"], target["height"]
                )
                if bitblt_img is not None:
                    img = bitblt_img
                    actual_method = "bitblt"
                    if monitor_index >= 0:
                        actual_method = "bitblt(显示器" + str(monitor_index + 1) + ")"
                else:
                    actual_method = "bitblt (失败,回退mss)"

            if img is None:
                grab_region = {"left": target["left"], "top": target["top"],
                               "width": target["width"], "height": target["height"]}
                sct_img = sct.grab(grab_region)
                img = np.array(sct_img)
                img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
                if capture_method not in ("dxgi", "bitblt"):
                    actual_method = "mss"
                elif capture_method == "dxgi":
                    actual_method = "mss (dxgi回退)"
                elif capture_method == "bitblt":
                    actual_method = "mss (bitblt回退)"

            is_black = False
            if img is not None and img.size > 0:
                try:
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    mean_val = np.mean(gray)
                    if mean_val < 5:
                        is_black = True
                except cv2.error:
                    is_black = False

            try:
                img = self._draw_coord_overlays(img, overlays, hwnd, origin_x, origin_y)
            except cv2.error as e:
                _logger.warning("[截图坐标] overlay 绘制内存不足，跳过: %s", e)

            img_h, img_w = img.shape[:2]

            _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            img_b64 = base64.b64encode(buf).decode("ascii")

            dpi_scale = get_dpi_scale()
            monitor_dpi = get_monitor_dpi_scale(origin_x, origin_y) if origin_x != 0 or origin_y != 0 else dpi_scale

            return _ok({
                "image": img_b64,
                "width": img_w,
                "height": img_h,
                "dpi_scale": monitor_dpi,
                "capture_method": actual_method,
                "is_black": is_black,
                "overlay_count": len(overlays),
                "origin_x": origin_x,
                "origin_y": origin_y,
                "monitor_count": len(sct.monitors) - 1,
                "node_count": len(nodes),
            })
        except Exception as e:
            import traceback
            traceback.print_exc()
            return _err(f"截图坐标叠加失败: {e}")

    def get_capture_source_status(self):
        try:
            dxgi_available = False
            dxgi_error = None
            try:
                from automation.detection.dxgi_capture import DXGICapture
                test = DXGICapture()
                if test._impl._initialized:
                    dxgi_available = True
                else:
                    dxgi_available = test.initialize()
                    if not dxgi_available:
                        dxgi_error = "DXGI Desktop Duplication 初始化失败"
            except ImportError:
                dxgi_error = "DXGI 模块不可用"
            except Exception as e:
                dxgi_error = f"DXGI 异常: {e}"

            mss_available = False
            mss_error = None
            monitor_info = []
            try:
                import mss
                sct = mss.mss()
                mss_available = True
                for i, mon in enumerate(sct.monitors[1:]):
                    monitor_info.append({
                        "index": i,
                        "left": mon["left"],
                        "top": mon["top"],
                        "width": mon["width"],
                        "height": mon["height"],
                    })
            except Exception as e:
                mss_error = f"mss 异常: {e}"

            bitblt_available = False
            bitblt_error = None
            try:
                import ctypes
                hdc = ctypes.windll.user32.GetDC(0)
                if hdc:
                    ctypes.windll.user32.ReleaseDC(0, hdc)
                    bitblt_available = True
                else:
                    bitblt_error = "GetDC 失败"
            except Exception as e:
                bitblt_error = f"BitBlt 检测异常: {e}"

            from engine.coordinate import get_dpi_scale
            dpi_scale = get_dpi_scale()

            return _ok({
                "dxgi_available": dxgi_available,
                "dxgi_error": dxgi_error,
                "mss_available": mss_available,
                "mss_error": mss_error,
                "bitblt_available": bitblt_available,
                "bitblt_error": bitblt_error,
                "dpi_scale": dpi_scale,
                "monitors": monitor_info,
            })
        except Exception as e:
            return _err(f"获取截图源状态失败: {e}")

    def stop_coord_overlay_dxgi(self):
        try:
            if hasattr(self, '_coord_overlay_dxgi') and self._coord_overlay_dxgi is not None:
                if self._coord_overlay_dxgi.is_running():
                    self._coord_overlay_dxgi.stop_background()
            return _ok({"stopped": True})
        except Exception as e:
            return _err(f"停止DXGI失败: {e}")

    def open_coord_overlay_popout(self):
        """已弃用：坐标浏览器已改回浮动面板模式。保留此API仅作兼容。"""
        return _err("坐标浏览器已改为浮动面板，此API已弃用")

    def cache_overlay_graph_json(self, graph_json=None):
        if graph_json is not None:
            self._last_overlay_graph_json = graph_json
        return _ok({"cached": True})

    def set_coord_overlay_always_on_top(self, pinned=True):
        try:
            import ctypes
            win = getattr(self, '_coord_popout_window', None)
            if win is None:
                return _err("弹出窗口未创建")
            hwnd_val = None
            if hasattr(win, 'gui') and win.gui is not None:
                if hasattr(win.gui, 'hwnd'):
                    hwnd_val = win.gui.hwnd
                elif hasattr(win.gui, '_hwnd'):
                    hwnd_val = win.gui._hwnd
            if hwnd_val is None:
                return _err("无法获取窗口句柄，窗口可能未加载完成")
            HWND_TOPMOST = -1
            HWND_NOTOPMOST = -2
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            ctypes.windll.user32.SetWindowPos(
                int(hwnd_val),
                HWND_TOPMOST if pinned else HWND_NOTOPMOST,
                0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE
            )
            return _ok(pinned=pinned)
        except Exception as e:
            return _err(f"设置置顶失败: {e}")
