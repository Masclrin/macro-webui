# -*- coding: utf-8 -*-
"""数字识别检测：模板加载、二值化、汉明匹配与节点处理器。

从 `automation/handlers/detection.py` **原样搬运**（2026-10-11），行为不变。
"""

import os
import time

import cv2
import numpy as np

from automation.engine import _resolve_value, _get_hwnd, _execute_flow, ExecContext, _get_pause_event
from automation.compiler import ExecNode
from automation.handlers.variable import _extract_var_name

from automation.handlers.detection_common import _invalidate_frame

from engine.precision import precise_sleep_v5 as precise_sleep


def _load_digit_templates(root_folder):
    result = {}
    try:
        for font_dir in os.listdir(root_folder):
            font_path = os.path.join(root_folder, font_dir)
            if not os.path.isdir(font_path):
                continue
            font_templates = {}
            for digit in range(10):
                img_path = os.path.join(font_path, f"{digit}.png")
                if os.path.exists(img_path):
                    template = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
                    if template is not None:
                        font_templates[digit] = template
            if font_templates:
                result[font_dir] = font_templates
    except Exception:
        pass
    return result
def _binarize_image(gray, method="otsu"):
    if method == "adaptive_gaussian":
        return cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 15, 5
        )
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary
def _hamming_match(roi, template_bin):
    if roi.shape != template_bin.shape:
        roi_resized = cv2.resize(roi, (template_bin.shape[1], template_bin.shape[0]),
                                 interpolation=cv2.INTER_NEAREST)
    else:
        roi_resized = roi
    roi_bin = (roi_resized > 127).astype(np.uint8)
    total_pixels = roi_bin.size
    if total_pixels == 0:
        return 0.0
    diff = np.count_nonzero(roi_bin != template_bin)
    return 1.0 - diff / total_pixels
def _handle_check_digits(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture import capture_screen
        from engine.coordinate import resolve_region

        mode = params.get("mode", "screen")
        rect = _resolve_value(params.get("rect", [0, 0, 0, 0]), ctx)
        hwnd = _get_hwnd(params.get("hwnd_var", ""), ctx)
        template_folder = _resolve_value(params.get("template_folder", ""), ctx)

        if not template_folder or not os.path.isdir(template_folder):
            ctx.check_results[f"{node.id}.digit_value"] = -1
            ctx.check_results[f"{node.id}.match_conf"] = 0.0
            _execute_flow(node.id, "fail", ctx)
            return

        template_sets_raw = str(_resolve_value(params.get("template_sets", ""), ctx))
        selected_sets = [s.strip() for s in template_sets_raw.split(',') if s.strip()] if template_sets_raw else []
        match_method = params.get("match_method", "auto")
        binary_method = params.get("binary_method", "otsu")
        threshold = float(_resolve_value(params.get("threshold", 0.8), ctx))
        split_method = params.get("split_method", "contour")
        split_width = int(_resolve_value(params.get("split_width", 0), ctx))
        compare_op = params.get("compare_op", "none")
        compare_value = float(_resolve_value(params.get("compare_value", 0), ctx))
        store_var = params.get("store_var", "")
        wait = params.get("wait", False)
        interval_ms = int(_resolve_value(params.get("wait_interval_ms", 50), ctx))
        timeout_ms = int(_resolve_value(params.get("wait_timeout_ms", 5000), ctx))

        if all(float(v) == 0 for v in rect):
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            region = (0, 0, sw, sh)
        else:
            region = resolve_region(mode, rect, hwnd)

        cache_key = f"digits_{abs(hash(template_folder))}"
        with ctx._data_lock:
            templates = ctx._digit_template_cache.get(cache_key)
        if not templates:
            templates = _load_digit_templates(template_folder)
            with ctx._data_lock:
                ctx._digit_template_cache[cache_key] = templates

        if not templates:
            ctx.log_error("数字匹配: 模板文件夹中未找到有效的 0-9.png 数字模板", node_id=node.id, error_type="param")
            ctx.check_results[f"{node.id}.digit_value"] = -1
            ctx.check_results[f"{node.id}.match_conf"] = 0.0
            _execute_flow(node.id, "fail", ctx)
            return

        if selected_sets:
            filtered = {}
            for name in selected_sets:
                if name in templates:
                    filtered[name] = templates[name]
            if filtered:
                templates = filtered

        first_template = None
        for ft in templates.values():
            for tpl in ft.values():
                first_template = tpl
                break
            if first_template is not None:
                break

        templates_bin = {}
        for name, ft in templates.items():
            templates_bin[name] = {}
            for digit_val, tpl in ft.items():
                templates_bin[name][digit_val] = (tpl > 127).astype(np.uint8)

        tpl_h, tpl_w = (first_template.shape[0], first_template.shape[1]) if first_template is not None else (0, 0)

        def _do_check():
            img = capture_screen(region, ctx=ctx)
            if img is None:
                return None, 0.0
            if len(img.shape) == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            else:
                gray = img
            binary = _binarize_image(gray, binary_method)

            if np.mean(binary > 127) > 0.5:
                binary = 255 - binary

            rois = []
            if split_method == "fixed_width":
                w = split_width if split_width > 0 else max(1, binary.shape[1] // 5)
                h = binary.shape[0]
                num_segments = binary.shape[1] // w
                for i in range(num_segments):
                    roi = binary[:, i * w:(i + 1) * w]
                    rois.append(roi)
            elif split_method == "projection":
                min_char_width = split_width if split_width > 0 else 2
                proj = np.sum(binary > 127, axis=0)
                max_proj = np.max(proj) if proj.size > 0 else 1
                gap_threshold = max_proj * 0.1
                in_char = False
                start = 0
                for col in range(binary.shape[1]):
                    if proj[col] > gap_threshold:
                        if not in_char:
                            start = col
                            in_char = True
                    else:
                        if in_char:
                            end = col
                            if end - start >= min_char_width:
                                roi = binary[:, start:end]
                                rois.append(roi)
                            in_char = False
                if in_char:
                    end = binary.shape[1]
                    if end - start >= min_char_width:
                        roi = binary[:, start:end]
                        rois.append(roi)
            else:
                contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                valid_contours = []
                for c in contours:
                    xc, yc, wc, hc = cv2.boundingRect(c)
                    if wc > 1 and hc > 3:
                        valid_contours.append(c)
                valid_contours.sort(key=lambda c: cv2.boundingRect(c)[0])
                for c in valid_contours:
                    xc, yc, wc, hc = cv2.boundingRect(c)
                    roi = binary[yc:yc + hc, xc:xc + wc]
                    rois.append(roi)

            if not rois:
                return None, 0.0

            use_hamming = False
            if match_method == "hamming":
                use_hamming = True
            elif match_method == "auto":
                if first_template is not None:
                    all_same_size = all(
                        roi.shape[0] == tpl_h and roi.shape[1] == tpl_w
                        for roi in rois
                    )
                    use_hamming = all_same_size

            digit_str = ""
            total_conf = 0.0
            for roi in rois:
                if roi.shape[0] < 2 or roi.shape[1] < 1:
                    continue
                best_digit = -1
                best_score = 0.0

                if use_hamming:
                    for name, ft_bin in templates_bin.items():
                        for digit_val, tpl_bin in ft_bin.items():
                            score = _hamming_match(roi, tpl_bin)
                            if score > best_score:
                                best_score = score
                                best_digit = digit_val
                else:
                    for name, ft in templates.items():
                        for digit_val, template in ft.items():
                            if template.shape[0] > roi.shape[0] or template.shape[1] > roi.shape[1]:
                                roi_resized = cv2.resize(roi, (template.shape[1], template.shape[0]),
                                                         interpolation=cv2.INTER_NEAREST)
                            else:
                                roi_resized = roi
                            try:
                                result = cv2.matchTemplate(roi_resized, template, cv2.TM_CCOEFF_NORMED)
                                _, max_val, _, _ = cv2.minMaxLoc(result)
                                if max_val > best_score:
                                    best_score = max_val
                                    best_digit = digit_val
                            except Exception:
                                continue

                if best_score >= threshold and best_digit >= 0:
                    digit_str += str(best_digit)
                    total_conf += best_score
                else:
                    return None, 0.0

            avg_conf = total_conf / len(digit_str) if digit_str else 0.0
            return digit_str, avg_conf

        def _check_compare(digit_str_val):
            if compare_op == "none":
                return True
            try:
                digit_val = int(digit_str_val)
            except (ValueError, TypeError):
                return False
            cv = compare_value
            if compare_op == "eq":
                return digit_val == cv
            elif compare_op == "ne":
                return digit_val != cv
            elif compare_op == "gt":
                return digit_val > cv
            elif compare_op == "gte":
                return digit_val >= cv
            elif compare_op == "lt":
                return digit_val < cv
            elif compare_op == "lte":
                return digit_val <= cv
            return True

        if not wait:
            digit_str, avg_conf = _do_check()
            if digit_str is not None and _check_compare(digit_str):
                val = int(digit_str)
                ctx.check_results[f"{node.id}.digit_value"] = val
                ctx.check_results[f"{node.id}.match_conf"] = avg_conf
                if store_var:
                    ctx.safe_set_variable(_extract_var_name(store_var), val)
                _execute_flow(node.id, "pass", ctx)
            else:
                ctx.check_results[f"{node.id}.digit_value"] = -1
                ctx.check_results[f"{node.id}.match_conf"] = 0.0
                _execute_flow(node.id, "fail", ctx)
            return

        start_time = time.perf_counter()
        while not ctx.stop_event.is_set():
            _invalidate_frame(ctx)
            digit_str, avg_conf = _do_check()
            if digit_str is not None and _check_compare(digit_str):
                val = int(digit_str)
                ctx.check_results[f"{node.id}.digit_value"] = val
                ctx.check_results[f"{node.id}.match_conf"] = avg_conf
                if store_var:
                    ctx.safe_set_variable(_extract_var_name(store_var), val)
                _execute_flow(node.id, "pass", ctx)
                return
            if timeout_ms > 0 and (time.perf_counter() - start_time) * 1000 > timeout_ms:
                ctx.check_results[f"{node.id}.digit_value"] = -1
                ctx.check_results[f"{node.id}.match_conf"] = 0.0
                _execute_flow(node.id, "fail", ctx)
                return
            precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

        ctx.check_results[f"{node.id}.digit_value"] = -1
        ctx.check_results[f"{node.id}.match_conf"] = 0.0
        _execute_flow(node.id, "fail", ctx)
    except Exception as e:
        print(f"[新引擎] 数字匹配出错: {e}")
        ctx.check_results[f"{node.id}.digit_value"] = -1
        ctx.check_results[f"{node.id}.match_conf"] = 0.0
        _execute_flow(node.id, "fail", ctx)
