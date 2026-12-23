# -*- coding: utf-8 -*-
"""截图源 / 颜色检测 / OCR 检测 / 屏幕状态检测。

从 `automation/handlers/detection.py` **原样搬运**（2026-10-11），行为不变。
"""

import time
import threading

import cv2
import numpy as np

from automation.engine import _resolve_value, _get_hwnd, _execute_flow, ExecContext, _get_pause_event
from automation.compiler import ExecNode
from automation.handlers.variable import _extract_var_name

from automation.handlers.detection_common import (
    _invalidate_frame, _parse_target_color,
)

from engine.precision import precise_sleep_v5 as precise_sleep
from engine.precision import set_thread_affinity, clear_thread_affinity


def _handle_capture_source(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture_manager import CaptureManager

        enabled = params.get("enabled", True)
        monitor_index = int(_resolve_value(params.get("monitor_index", 0), ctx))

        if enabled:
            fps = int(_resolve_value(params.get("fps", 60), ctx))

            with ctx._data_lock:
                if ctx._capture_manager is None:
                    ctx._capture_manager = CaptureManager(ctx)
                cm = ctx._capture_manager

            if cm.config_changed(fps, monitor_index):
                cm.stop_dxgi(output_idx=monitor_index)

            if not cm.is_dxgi_running(output_idx=monitor_index):
                success = cm.start_dxgi(fps=fps, output_idx=monitor_index)
                if not success:
                    ctx.log_error("DXGI 后台截图启动失败，已回退到 BitBlt", node_id=node.id)
        else:
            with ctx._data_lock:
                if ctx._capture_manager is not None:
                    ctx._capture_manager.stop_dxgi(output_idx=monitor_index)
    except Exception as e:
        print(f"[新引擎] 截图源节点出错: {e}")
        ctx.log_error(f"截图源节点出错: {e}", node_id=node.id, error_type="system")

    _execute_flow(node.id, "next", ctx)
def _handle_check_color(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture import capture_screen
        from automation.detection.color import check_color
        from engine.coordinate import resolve_region

        mode = params.get("mode", "screen")
        rect = _resolve_value(params.get("rect", [0, 0, 10, 10]), ctx)
        hwnd = _get_hwnd(params.get("hwnd_var", ""), ctx)
        region = resolve_region(mode, rect, hwnd)

        target_hex = _resolve_value(params.get("target_color", "#FF0000"), ctx)
        target_bgr = _parse_target_color(target_hex)
        if target_bgr is None:
            ctx.log_error(f"颜色值格式无效: '{target_hex}'，需要 #RRGGBB 格式", node_id=node.id, error_type="system")
            ctx.check_results[f"{node.id}.result"] = False
            ctx.check_results[f"{node.id}.color"] = ""
            _execute_flow(node.id, "no", ctx)
            return

        check_mode = params.get("check_mode", "contain")
        area_ratio_threshold = float(_resolve_value(params.get("area_ratio_threshold", 0.5), ctx))

        wait = params.get("wait", False)
        interval_ms = int(_resolve_value(params.get("wait_interval_ms", 16), ctx))
        timeout_ms = int(_resolve_value(params.get("wait_timeout_ms", 5000), ctx))

        def _do_check():
            img = capture_screen(region, ctx=ctx)
            result = check_color(
                img, target_bgr,
                int(_resolve_value(params.get("tolerance", 10), ctx)),
                check_mode,
                params.get("sample_mode", "center"),
                last_image=ctx.safe_get_cache(node.id),
                change_threshold=float(_resolve_value(params.get("change_threshold", 10), ctx)),
                area_ratio_threshold=area_ratio_threshold,
            )
            ctx.safe_set_cache(node.id, img)
            return result

        if not wait:
            result = _do_check()
            if params.get("store_var"):
                ctx.safe_set_variable(_extract_var_name(params["store_var"]), result.get("actual_color", ""))
            ctx.check_results[f"{node.id}.result"] = result["found"]
            ctx.check_results[f"{node.id}.color"] = result.get("actual_color", "")
            if result["found"]:
                _execute_flow(node.id, "match", ctx)
            else:
                _execute_flow(node.id, "no", ctx)
            return

        start_time = time.perf_counter()
        while not ctx.stop_event.is_set():
            _invalidate_frame(ctx)
            result = _do_check()
            if result["found"]:
                if params.get("store_var"):
                    ctx.safe_set_variable(_extract_var_name(params["store_var"]), result.get("actual_color", ""))
                ctx.check_results[f"{node.id}.result"] = True
                ctx.check_results[f"{node.id}.color"] = result.get("actual_color", "")
                _execute_flow(node.id, "match", ctx)
                return
            if timeout_ms > 0 and (time.perf_counter() - start_time) * 1000 > timeout_ms:
                ctx.check_results[f"{node.id}.result"] = False
                ctx.check_results[f"{node.id}.color"] = ""
                _execute_flow(node.id, "no", ctx)
                return
            precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.color"] = ""
        _execute_flow(node.id, "no", ctx)
    except Exception as e:
        print(f"[新引擎] 颜色检测出错: {e}")
        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.color"] = ""
        _execute_flow(node.id, "no", ctx)
def _handle_check_ocr(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture import capture_screen
        from automation.detection.ocr import OCREngine
        from engine.coordinate import resolve_region

        mode = params.get("mode", "screen")
        rect = _resolve_value(params.get("rect", [0, 0, 100, 30]), ctx)
        hwnd = _get_hwnd(params.get("hwnd_var", ""), ctx)
        region = resolve_region(mode, rect, hwnd)

        wait = params.get("wait", False)
        interval_ms = int(_resolve_value(params.get("wait_interval_ms", 16), ctx))
        timeout_ms = int(_resolve_value(params.get("wait_timeout_ms", 5000), ctx))

        def _do_check():
            img = capture_screen(region, ctx=ctx)
            with ctx._data_lock:
                engine = ctx._ocr_engine
            if engine is None:
                engine = OCREngine()
                with ctx._data_lock:
                    if ctx._ocr_engine is None:
                        ctx._ocr_engine = engine
                    else:
                        engine = ctx._ocr_engine
            match_number = None
            if params.get("match_mode", "contain").startswith("number_"):
                match_number = float(_resolve_value(params.get("match_number", 0), ctx))

            detect_args = dict(
                match_text=_resolve_value(params.get("match_text", ""), ctx),
                match_mode=params.get("match_mode", "contain"),
                match_number=match_number,
                cache_key=node.id,
                last_image=ctx.safe_get_cache(node.id),
                cache_strategy=params.get("cache_strategy", "disabled"),
                cache_interval_ms=int(_resolve_value(params.get("cache_interval_ms", 100), ctx)),
            )

            ocr_core = ctx._ocr_affinity_core
            if ocr_core >= 0:
                result_holder = {}
                error_holder = {}

                def _run_ocr():
                    try:
                        set_thread_affinity(ocr_core)
                        result_holder["data"] = engine.detect(img, **detect_args)
                    except Exception as e:
                        error_holder["error"] = e
                    finally:
                        clear_thread_affinity()

                t = threading.Thread(target=_run_ocr, daemon=True)
                t.start()
                t.join(timeout=30)
                if error_holder:
                    raise error_holder["error"]
                result = result_holder.get("data")
                if result is None:
                    raise RuntimeError("OCR thread returned no result")
            else:
                result = engine.detect(img, **detect_args)

            ctx.safe_set_cache(node.id, img)
            return result

        def _store_result(result):
            if params.get("store_var"):
                ctx.safe_set_variable(_extract_var_name(params["store_var"]), result.get("text", ""))
            elif not params.get("match_text", "") and result.get("text", ""):
                ctx.safe_set_variable(node.id + "_ocr_text", result.get("text", ""))
            if params.get("store_number") and result.get("number") is not None:
                ctx.safe_set_variable(_extract_var_name(params["store_number"]), result["number"])
            elif not params.get("match_text", "") and result.get("number") is not None:
                ctx.safe_set_variable(node.id + "_ocr_number", result["number"])
            ctx.check_results[f"{node.id}.result"] = result["found"]
            ctx.check_results[f"{node.id}.text"] = result.get("text", "")
            ocr_number = result.get("number")
            ctx.check_results[f"{node.id}.number"] = ocr_number if ocr_number is not None else 0

        if not wait:
            result = _do_check()
            _store_result(result)
            if result["found"]:
                _execute_flow(node.id, "match", ctx)
            else:
                _execute_flow(node.id, "no", ctx)
            return

        start_time = time.perf_counter()
        while not ctx.stop_event.is_set():
            _invalidate_frame(ctx)
            result = _do_check()
            if result["found"]:
                _store_result(result)
                _execute_flow(node.id, "match", ctx)
                return
            if timeout_ms > 0 and (time.perf_counter() - start_time) * 1000 > timeout_ms:
                _store_result(result)
                _execute_flow(node.id, "no", ctx)
                return
            precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.text"] = ""
        ctx.check_results[f"{node.id}.number"] = 0
        _execute_flow(node.id, "no", ctx)
    except Exception as e:
        print(f"[新引擎] OCR检测出错: {e}")
        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.text"] = ""
        ctx.check_results[f"{node.id}.number"] = 0
        _execute_flow(node.id, "no", ctx)
def _handle_check_screen(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture import capture_screen
        from engine.coordinate import resolve_region

        state = params.get("state", "black")
        threshold = float(_resolve_value(params.get("threshold", 30), ctx))
        frozen_duration_ms = float(_resolve_value(params.get("frozen_duration_ms", 200), ctx))
        region_param = _resolve_value(params.get("region", [0, 0, 0, 0]), ctx)

        mode = params.get("mode", "screen")
        hwnd = _get_hwnd(params.get("hwnd_var", ""), ctx)

        if all(float(v) == 0 for v in region_param):
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            region = (0, 0, sw, sh)
        else:
            region = resolve_region(mode, region_param, hwnd)

        wait = params.get("wait", False)
        interval_ms = int(_resolve_value(params.get("wait_interval_ms", 16), ctx))
        timeout_ms = int(_resolve_value(params.get("wait_timeout_ms", 5000), ctx))

        def _do_check_screen():
            img = capture_screen(region, ctx=ctx)
            if len(img.shape) == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            else:
                gray = img
            mean_brightness = float(np.mean(gray))

            if state == "black":
                found = mean_brightness < threshold
            elif state == "bright":
                found = mean_brightness > (255 - threshold)
            elif state == "frozen":
                last_img = ctx.safe_get_cache(node.id)
                ctx.safe_set_cache(node.id, img)
                if last_img is not None:
                    if len(img.shape) == 3:
                        gray_cur = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    else:
                        gray_cur = img
                    if len(last_img.shape) == 3:
                        gray_last = cv2.cvtColor(last_img, cv2.COLOR_BGR2GRAY)
                    else:
                        gray_last = last_img
                    diff = float(np.mean(np.abs(gray_cur.astype(float) - gray_last.astype(float))))
                    found = diff < threshold
                else:
                    found = False
            else:
                found = False
            return found

        if not wait:
            if state == "frozen":
                frozen_start = time.perf_counter()
                frozen_seconds = frozen_duration_ms / 1000.0
                frozen_ok = True
                prev_img = capture_screen(region, ctx=ctx)
                while not ctx.stop_event.is_set():
                    precise_sleep(0.02, ctx.stop_event, pause_event=_get_pause_event(ctx))
                    cur_img = capture_screen(region, ctx=ctx)
                    if len(prev_img.shape) == 3:
                        gray_prev = cv2.cvtColor(prev_img, cv2.COLOR_BGR2GRAY)
                    else:
                        gray_prev = prev_img
                    if len(cur_img.shape) == 3:
                        gray_cur = cv2.cvtColor(cur_img, cv2.COLOR_BGR2GRAY)
                    else:
                        gray_cur = cur_img
                    diff = float(np.mean(np.abs(gray_cur.astype(float) - gray_prev.astype(float))))
                    if diff >= threshold:
                        frozen_ok = False
                        break
                    prev_img = cur_img
                    if (time.perf_counter() - frozen_start) >= frozen_seconds:
                        break
                found = frozen_ok
            else:
                found = _do_check_screen()
            ctx.check_results[f"{node.id}.result"] = found
            if found:
                _execute_flow(node.id, "match", ctx)
            else:
                _execute_flow(node.id, "no", ctx)
            return

        start_time = time.perf_counter()
        while not ctx.stop_event.is_set():
            _invalidate_frame(ctx)
            found = _do_check_screen()
            if found:
                ctx.check_results[f"{node.id}.result"] = True
                _execute_flow(node.id, "match", ctx)
                return
            if timeout_ms > 0 and (time.perf_counter() - start_time) * 1000 > timeout_ms:
                ctx.check_results[f"{node.id}.result"] = False
                _execute_flow(node.id, "no", ctx)
                return
            precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

        ctx.check_results[f"{node.id}.result"] = False
        _execute_flow(node.id, "no", ctx)
    except Exception as e:
        print(f"[新引擎] 屏幕状态检测出错: {e}")
        ctx.check_results[f"{node.id}.result"] = False
        _execute_flow(node.id, "no", ctx)
