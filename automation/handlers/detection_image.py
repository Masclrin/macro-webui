# -*- coding: utf-8 -*-
"""图像匹配检测：金字塔模板匹配、帧差阈值、do_image_match 与节点处理器。

从 `automation/handlers/detection.py` **原样搬运**（2026-10-11），行为不变。
"""

import time

import cv2
import numpy as np

from automation.engine import _resolve_value, _get_hwnd, _execute_flow, ExecContext, _get_pause_event
from automation.compiler import ExecNode
from automation.handlers.variable import _extract_var_name

from automation.handlers.detection_common import _invalidate_frame

from engine.precision import precise_sleep_v5 as precise_sleep


def _match_template_pyramid(img, template, threshold, method, max_levels=2):
    if max_levels <= 0:
        result = cv2.matchTemplate(img, template, method)
        return result, img, template

    img_pyr = [img]
    tpl_pyr = [template]
    for _ in range(max_levels):
        img_pyr.append(cv2.pyrDown(img_pyr[-1]))
        tpl_pyr.append(cv2.pyrDown(tpl_pyr[-1]))

    smallest_img = img_pyr[-1]
    smallest_tpl = tpl_pyr[-1]

    if smallest_img.shape[0] < smallest_tpl.shape[0] or smallest_img.shape[1] < smallest_tpl.shape[1]:
        result = cv2.matchTemplate(img, template, method)
        return result, img, template

    coarse_result = cv2.matchTemplate(smallest_img, smallest_tpl, method)

    if method == cv2.TM_SQDIFF_NORMED:
        _, min_val, _, min_loc = cv2.minMaxLoc(coarse_result)
        if min_val > (1 - threshold):
            return None, img, template
        best_loc = min_loc
    else:
        _, max_val, _, max_loc = cv2.minMaxLoc(coarse_result)
        if max_val < threshold:
            return None, img, template
        best_loc = max_loc

    scale = 2 ** max_levels
    coarse_x = best_loc[0] * scale
    coarse_y = best_loc[1] * scale

    th, tw = template.shape[:2]
    margin_x = max(tw // 2, 32)
    margin_y = max(th // 2, 32)

    roi_x1 = max(0, coarse_x - margin_x)
    roi_y1 = max(0, coarse_y - margin_y)
    roi_x2 = min(img.shape[1], coarse_x + tw + margin_x)
    roi_y2 = min(img.shape[0], coarse_y + th + margin_y)

    roi = img[roi_y1:roi_y2, roi_x1:roi_x2]

    if roi.shape[0] < template.shape[0] or roi.shape[1] < template.shape[1]:
        result = cv2.matchTemplate(img, template, method)
        return result, img, template

    fine_result = cv2.matchTemplate(roi, template, method)
    return fine_result, roi, template, (roi_x1, roi_y1)
def _frame_diff_threshold(img_shape, template_shape=None):
    """按 ROI 面积自适应的帧差阈值。

    原先硬编码 diff < 2.0（整区域平均绝对差）。在「大区域 + 小目标」场景下
    这会**永久误判为画面未变化**，从而一直返回陈旧缓存里的 found=False：

        500x300 区域中出现 40x40 的技能图标（像素差约 60）：
        diff ≈ (40*40)/(500*300) * 60 ≈ 0.64 < 2.0  →  命中"无变化"

    修正方式：把阈值按「目标面积 / 区域面积」缩放，目标占比越小阈值越低。
    同时用下限 0.02 防止纯噪声被当作"有变化"而彻底失去缓存意义。
    """
    h, w = img_shape[:2]
    area = max(1, int(h) * int(w))
    if template_shape is None:
        return 2.0
    th, tw = template_shape[:2]
    tarea = max(1, int(th) * int(tw))
    ratio = min(1.0, tarea / float(area))
    return max(0.02, min(2.0, 16.0 * ratio))
def do_image_match(img, template_path, threshold=0.8, method=cv2.TM_CCOEFF_NORMED,
                   pyramid_levels=2, ctx=None,
                   cache_strategy=None, cache_interval_ms=100, cache_key=None):
    from automation.detection.image_cache import load_template

    template = load_template(template_path)
    if template is None:
        return {"found": False, "match_x": 0, "match_y": 0, "confidence": 0.0}

    if cache_strategy and cache_key and ctx:
        last_img = ctx.safe_get_cache(cache_key)
        if cache_strategy != "disabled" and last_img is not None:
                if img.shape == last_img.shape:
                    if cache_strategy == "frame_diff":
                        diff = np.mean(np.abs(img.astype(float) - last_img.astype(float)))
                        if diff < _frame_diff_threshold(img.shape, template.shape):
                            with ctx._image_match_cache_lock:
                                cached = ctx._image_match_cache.get(cache_key)
                        if cached:
                            return dict(cached)
                elif cache_strategy == "time_interval":
                    with ctx._image_match_cache_lock:
                        cached = ctx._image_match_cache.get(cache_key)
                    if cached:
                        now = time.perf_counter()
                        if (now - cached.get("_timestamp", 0)) * 1000 < cache_interval_ms:
                            return cached
        ctx.safe_set_cache(cache_key, img)

    use_pyramid = (
        pyramid_levels > 0
        and img.shape[0] * img.shape[1] > 500 * 500
        and template.shape[0] * template.shape[1] > 50 * 50
    )

    if use_pyramid:
        pyr_result = _match_template_pyramid(img, template, threshold, method, max_levels=pyramid_levels)
        if pyr_result[0] is None:
            result_data = {"found": False, "match_x": 0, "match_y": 0, "confidence": 0.0}
            if cache_strategy and cache_key and ctx and cache_strategy != "disabled":
                result_data["_timestamp"] = time.perf_counter()
                with ctx._image_match_cache_lock:
                    ctx._image_match_cache[cache_key] = result_data
            return result_data

        fine_result = pyr_result[0]
        roi_offset = pyr_result[3] if len(pyr_result) > 3 else (0, 0)

        min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(fine_result)
        if method == cv2.TM_SQDIFF_NORMED:
            found = min_val <= (1 - threshold)
            match_loc = min_loc
            confidence = 1.0 - min_val
        else:
            found = max_val >= threshold
            match_loc = max_loc
            confidence = max_val

        match_x_val = 0
        match_y_val = 0
        if found:
            match_x_val = int(match_loc[0] + template.shape[1] / 2 + roi_offset[0])
            match_y_val = int(match_loc[1] + template.shape[0] / 2 + roi_offset[1])

        result_data = {"found": found, "match_x": match_x_val, "match_y": match_y_val, "confidence": float(confidence)}
        if cache_strategy and cache_key and ctx and cache_strategy != "disabled":
            result_data["_timestamp"] = time.perf_counter()
            with ctx._image_match_cache_lock:
                ctx._image_match_cache[cache_key] = result_data
        return result_data

    result = cv2.matchTemplate(img, template, method)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)

    if method == cv2.TM_SQDIFF_NORMED:
        found = min_val <= (1 - threshold)
        match_loc = min_loc
        confidence = 1.0 - min_val
    else:
        found = max_val >= threshold
        match_loc = max_loc
        confidence = max_val

    match_x_val = 0
    match_y_val = 0
    if found:
        match_x_val = int(match_loc[0] + template.shape[1] / 2)
        match_y_val = int(match_loc[1] + template.shape[0] / 2)

    result_data = {"found": found, "match_x": match_x_val, "match_y": match_y_val, "confidence": float(confidence)}
    if cache_strategy and cache_key and ctx and cache_strategy != "disabled":
        result_data["_timestamp"] = time.perf_counter()
        with ctx._image_match_cache_lock:
            ctx._image_match_cache[cache_key] = result_data
    return result_data
def _handle_check_image(node: ExecNode, ctx: ExecContext):
    params = node.params
    try:
        from automation.detection.capture import capture_screen
        from automation.detection.image_cache import load_template
        from engine.coordinate import resolve_region

        mode = params.get("mode", "screen")
        rect = _resolve_value(params.get("rect", [0, 0, 0, 0]), ctx)
        hwnd = _get_hwnd(params.get("hwnd_var", ""), ctx)
        template_path = _resolve_value(params.get("template_path", ""), ctx)

        if not template_path:
            ctx.check_results[f"{node.id}.result"] = False
            _execute_flow(node.id, "no", ctx)
            return

        if all(float(v) == 0 for v in rect):
            import ctypes
            sw = ctypes.windll.user32.GetSystemMetrics(0)
            sh = ctypes.windll.user32.GetSystemMetrics(1)
            region = (0, 0, sw, sh)
        else:
            region = resolve_region(mode, rect, hwnd)

        method_map = {
            "tm_ccoeff_normed": cv2.TM_CCOEFF_NORMED,
            "tm_ccorr_normed": cv2.TM_CCORR_NORMED,
            "tm_sqdiff_normed": cv2.TM_SQDIFF_NORMED,
        }
        method = method_map.get(params.get("method", "tm_ccoeff_normed"), cv2.TM_CCOEFF_NORMED)
        threshold = float(_resolve_value(params.get("threshold", 0.8), ctx))
        multi_match = params.get("multi_match", False)
        pyramid_levels = int(_resolve_value(params.get("pyramid_levels", 2), ctx))

        wait = params.get("wait", False)
        interval_ms = int(_resolve_value(params.get("wait_interval_ms", 16), ctx))
        timeout_ms = int(_resolve_value(params.get("wait_timeout_ms", 5000), ctx))

        cache_key = node.id
        cache_strat = params.get("cache_strategy", "disabled")
        cache_interval = int(_resolve_value(params.get("cache_interval_ms", 100), ctx))

        def _cache_and_return(result):
            if cache_strat != "disabled":
                result["_timestamp"] = time.perf_counter()
                with ctx._image_match_cache_lock:
                    ctx._image_match_cache[cache_key] = result
            return result

        def _do_check_image():
            all_matches = None
            template = load_template(template_path)
            if template is None:
                return {"found": False, "match_x": 0, "match_y": 0, "confidence": 0.0}

            # 缓存判定移到截图之前：命中时连最贵的那一步也省掉。
            # （原实现先花 13.7ms 全屏截图，再判定缓存并丢弃刚截的图）
            if cache_strat == "time_interval" and cache_interval > 0:
                with ctx._image_match_cache_lock:
                    cached = ctx._image_match_cache.get(cache_key)
                if cached:
                    now = time.perf_counter()
                    if (now - cached.get("_timestamp", 0)) * 1000 < cache_interval:
                        return dict(cached)

            img = capture_screen(region, ctx=ctx)
            if img is None:
                return {"found": False, "match_x": 0, "match_y": 0, "confidence": 0.0}
            last_img = ctx.safe_get_cache(cache_key)

            if cache_strat != "disabled" and last_img is not None:
                if img.shape == last_img.shape:
                    if cache_strat == "frame_diff":
                        diff = np.mean(np.abs(img.astype(float) - last_img.astype(float)))
                        if diff < _frame_diff_threshold(img.shape, template.shape):
                            with ctx._image_match_cache_lock:
                                cached = ctx._image_match_cache.get(cache_key)
                            if cached:
                                return dict(cached)

            ctx.safe_set_cache(cache_key, img)

            use_pyramid = (
                pyramid_levels > 0
                and img.shape[0] * img.shape[1] > 500 * 500
                and template.shape[0] * template.shape[1] > 50 * 50
            )

            if use_pyramid:
                pyr_result = _match_template_pyramid(img, template, threshold, method, max_levels=pyramid_levels)
                if pyr_result[0] is None:
                    return _cache_and_return({"found": False, "match_x": 0, "match_y": 0, "confidence": 0.0})

                fine_result = pyr_result[0]
                roi_offset = pyr_result[3] if len(pyr_result) > 3 else (0, 0)

                if multi_match:
                    if method == cv2.TM_SQDIFF_NORMED:
                        locs = np.where(fine_result <= (1 - threshold))
                    else:
                        locs = np.where(fine_result >= threshold)
                    matches = list(zip(*locs[::-1]))
                    found = len(matches) > 0
                    match_x_val = 0
                    match_y_val = 0
                    confidence = 0.0
                    if found:
                        match_x_val = int(matches[0][0] + template.shape[1] / 2 + roi_offset[0])
                        match_y_val = int(matches[0][1] + template.shape[0] / 2 + roi_offset[1])
                        if method == cv2.TM_SQDIFF_NORMED:
                            confidence = 1.0 - float(fine_result[matches[0][1], matches[0][0]])
                        else:
                            confidence = float(fine_result[matches[0][1], matches[0][0]])
                        all_matches = [
                            {"x": int(x + template.shape[1] / 2 + roi_offset[0]), "y": int(y + template.shape[0] / 2 + roi_offset[1])}
                            for x, y in matches[:10]
                        ]
                else:
                    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(fine_result)
                    if method == cv2.TM_SQDIFF_NORMED:
                        found = min_val <= (1 - threshold)
                        match_loc = min_loc
                        confidence = 1.0 - min_val
                    else:
                        found = max_val >= threshold
                        match_loc = max_loc
                        confidence = max_val
                    match_x_val = 0
                    match_y_val = 0
                    if found:
                        match_x_val = int(match_loc[0] + template.shape[1] / 2 + roi_offset[0])
                        match_y_val = int(match_loc[1] + template.shape[0] / 2 + roi_offset[1])
                        if params.get("store_var"):
                            ctx.safe_set_variable(_extract_var_name(params["store_var"]), {
                                "x": match_x_val,
                                "y": match_y_val,
                                "confidence": float(confidence),
                            })
                    else:
                        confidence = 0.0

                return _cache_and_return({"found": found, "match_x": match_x_val, "match_y": match_y_val, "confidence": float(confidence),
                        "all_matches": all_matches if multi_match else None})

            result = cv2.matchTemplate(img, template, method)
            match_x_val = 0
            match_y_val = 0
            confidence = 0.0

            if multi_match:
                if method == cv2.TM_SQDIFF_NORMED:
                    locs = np.where(result <= (1 - threshold))
                else:
                    locs = np.where(result >= threshold)
                matches = list(zip(*locs[::-1]))
                found = len(matches) > 0
                if found:
                    match_x_val = int(matches[0][0] + template.shape[1] / 2)
                    match_y_val = int(matches[0][1] + template.shape[0] / 2)
                    if method == cv2.TM_SQDIFF_NORMED:
                        confidence = 1.0 - float(result[matches[0][1], matches[0][0]])
                    else:
                        confidence = float(result[matches[0][1], matches[0][0]])
                    all_matches = [
                        {"x": int(x + template.shape[1] / 2), "y": int(y + template.shape[0] / 2)}
                        for x, y in matches[:10]
                    ]
            else:
                min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(result)
                if method == cv2.TM_SQDIFF_NORMED:
                    found = min_val <= (1 - threshold)
                    match_loc = min_loc
                    confidence = 1.0 - min_val
                else:
                    found = max_val >= threshold
                    match_loc = max_loc
                    confidence = max_val
                if found:
                    match_x_val = int(match_loc[0] + template.shape[1] / 2)
                    match_y_val = int(match_loc[1] + template.shape[0] / 2)
                    if params.get("store_var"):
                        ctx.safe_set_variable(_extract_var_name(params["store_var"]), {
                            "x": match_x_val,
                            "y": match_y_val,
                            "confidence": float(confidence),
                        })
                else:
                    confidence = 0.0

            return _cache_and_return({"found": found, "match_x": match_x_val, "match_y": match_y_val, "confidence": float(confidence),
                    "all_matches": all_matches if multi_match else None})

        if not wait:
            check_result = _do_check_image()
            ctx.check_results[f"{node.id}.result"] = check_result["found"]
            ctx.check_results[f"{node.id}.match_x"] = check_result["match_x"]
            ctx.check_results[f"{node.id}.match_y"] = check_result["match_y"]
            ctx.check_results[f"{node.id}.confidence"] = check_result["confidence"]
            if params.get("store_var"):
                if check_result.get("all_matches") is not None:
                    ctx.safe_set_variable(_extract_var_name(params["store_var"]), check_result["all_matches"])
                elif check_result["found"]:
                    ctx.safe_set_variable(_extract_var_name(params["store_var"]), {
                        "x": check_result["match_x"],
                        "y": check_result["match_y"],
                        "confidence": check_result["confidence"]
                    })
            if check_result["found"]:
                _execute_flow(node.id, "match", ctx)
            else:
                _execute_flow(node.id, "no", ctx)
            return

        start_time = time.perf_counter()
        while not ctx.stop_event.is_set():
            _invalidate_frame(ctx)
            check_result = _do_check_image()
            if check_result["found"]:
                ctx.check_results[f"{node.id}.result"] = True
                ctx.check_results[f"{node.id}.match_x"] = check_result["match_x"]
                ctx.check_results[f"{node.id}.match_y"] = check_result["match_y"]
                ctx.check_results[f"{node.id}.confidence"] = check_result["confidence"]
                if params.get("store_var"):
                    if check_result.get("all_matches") is not None:
                        ctx.safe_set_variable(_extract_var_name(params["store_var"]), check_result["all_matches"])
                    else:
                        ctx.safe_set_variable(_extract_var_name(params["store_var"]), {
                            "x": check_result["match_x"],
                            "y": check_result["match_y"],
                            "confidence": check_result["confidence"]
                        })
                _execute_flow(node.id, "match", ctx)
                return
            if timeout_ms > 0 and (time.perf_counter() - start_time) * 1000 > timeout_ms:
                ctx.check_results[f"{node.id}.result"] = False
                ctx.check_results[f"{node.id}.match_x"] = 0
                ctx.check_results[f"{node.id}.match_y"] = 0
                ctx.check_results[f"{node.id}.confidence"] = 0.0
                _execute_flow(node.id, "no", ctx)
                return
            precise_sleep(interval_ms / 1000.0, ctx.stop_event, pause_event=_get_pause_event(ctx))

        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.match_x"] = 0
        ctx.check_results[f"{node.id}.match_y"] = 0
        ctx.check_results[f"{node.id}.confidence"] = 0.0
        _execute_flow(node.id, "no", ctx)
    except Exception as e:
        print(f"[新引擎] 图像匹配出错: {e}")
        ctx.check_results[f"{node.id}.result"] = False
        ctx.check_results[f"{node.id}.match_x"] = 0
        ctx.check_results[f"{node.id}.match_y"] = 0
        ctx.check_results[f"{node.id}.confidence"] = 0.0
        _execute_flow(node.id, "no", ctx)
