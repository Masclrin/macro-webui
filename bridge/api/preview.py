# -*- coding: utf-8 -*-
"""检测预览：颜色 / OCR / 图像匹配 / 读文本 / 数字识别。"""

import json
import os
from .common import _ok, _err, _automation_available


class PreviewApiMixin:
    _preview_ocr_engine = None

    def preview_color(self, mode="screen", rect=None, hwnd_var="",
                      target_color="#FF0000", tolerance=10,
                      check_mode="contain", sample_mode="center",
                      area_ratio_threshold=0.5):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            from automation.detection.capture import capture_screen
            from automation.detection.color import check_color
            from engine.coordinate import resolve_region

            if rect is None:
                rect = [0, 0, 10, 10]
            if isinstance(rect, str):
                try:
                    rect = json.loads(rect)
                except (json.JSONDecodeError, ValueError):
                    rect = [0, 0, 10, 10]
            rect = [float(v) for v in rect]
            hwnd = None
            if hwnd_var:
                try:
                    hwnd = int(hwnd_var)
                except (ValueError, TypeError):
                    pass
            region = resolve_region(mode, rect, hwnd)
            img = capture_screen(region)
            h, w = img.shape[:2]
            center_pixel = img[h // 2, w // 2]
            mean_color = img.mean(axis=(0, 1))
            center_hex = "#{:02X}{:02X}{:02X}".format(
                int(center_pixel[2]), int(center_pixel[1]), int(center_pixel[0]))
            mean_hex = "#{:02X}{:02X}{:02X}".format(
                int(mean_color[2]), int(mean_color[1]), int(mean_color[0]))

            result = {"center_color": center_hex, "mean_color": mean_hex}

            if target_color and target_color.startswith("#") and len(target_color) == 7:
                r = int(target_color[1:3], 16)
                g = int(target_color[3:5], 16)
                b = int(target_color[5:7], 16)
                target_bgr = (b, g, r)

                if check_mode == "change":
                    import time
                    img1 = img.copy()
                    time.sleep(0.5)
                    img2 = capture_screen(region)
                    check_result = check_color(
                        img2, target_bgr, tolerance,
                        mode=check_mode, sample=sample_mode,
                        last_image=img1,
                        area_ratio_threshold=area_ratio_threshold
                    )
                else:
                    check_result = check_color(
                        img, target_bgr, tolerance,
                        mode=check_mode, sample=sample_mode,
                        area_ratio_threshold=area_ratio_threshold
                    )
                result["check_found"] = check_result["found"]
                result["actual_color"] = check_result["actual_color"]
                result["diff"] = round(check_result["diff"], 2)
                result["check_mode"] = check_mode

            return _ok(result)
        except Exception as e:
            return _err(f"预览颜色失败: {e}")

    def preview_ocr(self, mode="screen", rect=None, hwnd_var="", engine="rapidocr"):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            from automation.detection.capture import capture_screen
            from automation.detection.ocr import OCREngine
            from engine.coordinate import resolve_region

            if rect is None:
                rect = [0, 0, 100, 30]
            if isinstance(rect, str):
                try:
                    rect = json.loads(rect)
                except (json.JSONDecodeError, ValueError):
                    rect = [0, 0, 100, 30]
            rect = [float(v) for v in rect]
            hwnd = None
            if hwnd_var:
                try:
                    hwnd = int(hwnd_var)
                except (ValueError, TypeError):
                    pass
            region = resolve_region(mode, rect, hwnd)
            img = capture_screen(region)
            if self._preview_ocr_engine is None:
                from automation.detection.ocr import OCREngine
                self._preview_ocr_engine = OCREngine()
            result = self._preview_ocr_engine.detect(img)
            return _ok({
                "text": result.get("text", ""),
                "confidence": result.get("confidence", 0),
                "cost_ms": result.get("cost_ms", 0),
            })
        except Exception as e:
            return _err(f"预览OCR失败: {e}")

    def preview_image_match(self, mode="screen", rect=None, hwnd_var="",
                            template_path="", threshold=0.8, method="tm_ccoeff_normed",
                            multi_match=False, pyramid_levels=2):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            from automation.detection.capture import capture_screen
            from automation.handlers.detection import do_image_match
            from engine.coordinate import resolve_region
            import ctypes

            if not template_path:
                return _err("请先选择模板图片")

            if rect is None:
                rect = [0, 0, 0, 0]
            if isinstance(rect, str):
                try:
                    rect = json.loads(rect)
                except (json.JSONDecodeError, ValueError):
                    rect = [0, 0, 0, 0]
            rect = [float(v) for v in rect]
            hwnd = None
            if hwnd_var:
                try:
                    hwnd = int(hwnd_var)
                except (ValueError, TypeError):
                    pass

            if all(float(v) == 0 for v in rect):
                sw = ctypes.windll.user32.GetSystemMetrics(0)
                sh = ctypes.windll.user32.GetSystemMetrics(1)
                region = (0, 0, sw, sh)
            else:
                region = resolve_region(mode, rect, hwnd)

            img = capture_screen(region)

            method_map = {
                "tm_ccoeff_normed": 0,
                "tm_ccorr_normed": 1,
                "tm_sqdiff_normed": 2,
            }
            cv_method = method_map.get(method, 0)

            result = do_image_match(
                img, template_path, threshold=threshold,
                method=cv_method, multi_match=multi_match,
                pyramid_levels=int(pyramid_levels)
            )
            return _ok({
                "found": result["found"],
                "score": round(result.get("confidence", result.get("score", 0)), 4),
                "match_x": result.get("match_x", 0),
                "match_y": result.get("match_y", 0),
                "match_count": result.get("match_count", 0),
                "threshold": threshold,
            })
        except Exception as e:
            return _err(f"预览图像匹配失败: {e}")

    def preview_read_text(self, mode="screen", rect=None, hwnd_var="", read_mode="all"):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            from automation.detection.capture import capture_screen
            from automation.detection.ocr import OCREngine
            from engine.coordinate import resolve_region

            if rect is None:
                rect = [0, 0, 100, 30]
            if isinstance(rect, str):
                try:
                    rect = json.loads(rect)
                except (json.JSONDecodeError, ValueError):
                    rect = [0, 0, 100, 30]
            rect = [float(v) for v in rect]
            hwnd = None
            if hwnd_var:
                try:
                    hwnd = int(hwnd_var)
                except (ValueError, TypeError):
                    pass
            region = resolve_region(mode, rect, hwnd)
            img = capture_screen(region)
            if self._preview_ocr_engine is None:
                self._preview_ocr_engine = OCREngine()
            result = self._preview_ocr_engine.detect(img)
            raw_text = result.get("text", "")
            raw_number = result.get("number", "")
            if read_mode == "number":
                display_text = raw_number or "(未识别到数字)"
            elif read_mode == "text":
                display_text = raw_text or "(未识别到文本)"
            else:
                display_text = raw_text or "(空)"
            return _ok({
                "text": display_text,
                "raw_text": raw_text,
                "raw_number": raw_number,
                "confidence": result.get("confidence", 0),
            })
        except Exception as e:
            return _err(f"预览读取文字失败: {e}")
    def preview_digits(self, mode="screen", rect=None, hwnd_var="",
                       binary_method="otsu", split_method="contour", split_width=0,
                       template_folder="", template_sets="", match_method="auto", threshold=0.8):
        if not _automation_available:
            return _err("自动化模块不可用")
        try:
            from automation.detection.capture import capture_screen
            from engine.coordinate import resolve_region
            import numpy as np
            import cv2
            import base64

            if rect is None:
                rect = [0, 0, 0, 0]
            if isinstance(rect, str):
                try:
                    rect = json.loads(rect)
                except (json.JSONDecodeError, ValueError):
                    rect = [0, 0, 0, 0]
            rect = [float(v) for v in rect]
            hwnd = None
            if hwnd_var:
                try:
                    hwnd = int(hwnd_var)
                except (ValueError, TypeError):
                    pass
            import ctypes
            if all(float(v) == 0 for v in rect):
                sw = ctypes.windll.user32.GetSystemMetrics(0)
                sh = ctypes.windll.user32.GetSystemMetrics(1)
                region = (0, 0, sw, sh)
            else:
                region = resolve_region(mode, rect, hwnd)

            img = capture_screen(region)
            if img is None:
                return _err("截图失败")

            if len(img.shape) == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            else:
                gray = img

            if binary_method == "adaptive_gaussian":
                binary = cv2.adaptiveThreshold(
                    gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                    cv2.THRESH_BINARY, 15, 5
                )
            else:
                _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

            if np.mean(binary > 127) > 0.5:
                binary = 255 - binary

            rois = []
            split_info = []
            h = binary.shape[0]

            if split_method == "fixed_width":
                w = int(split_width) if split_width > 0 else max(1, binary.shape[1] // 5)
                num_segments = binary.shape[1] // w
                for i in range(num_segments):
                    x1 = i * w
                    x2 = (i + 1) * w
                    roi = binary[:, x1:x2]
                    rois.append(roi)
                    split_info.append({"x": x1, "w": w, "index": i})
            elif split_method == "projection":
                min_char_width = int(split_width) if split_width > 0 else 2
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
                                split_info.append({"x": start, "w": end - start, "index": len(rois) - 1})
                            in_char = False
                if in_char:
                    end = binary.shape[1]
                    if end - start >= min_char_width:
                        roi = binary[:, start:end]
                        rois.append(roi)
                        split_info.append({"x": start, "w": end - start, "index": len(rois) - 1})
            else:
                contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                valid_contours = []
                for c in contours:
                    xc, yc, wc, hc = cv2.boundingRect(c)
                    if wc > 1 and hc > 3:
                        valid_contours.append((c, xc))
                valid_contours.sort(key=lambda t: t[1])
                for c, xc in valid_contours:
                    cx, cy, cw, ch = cv2.boundingRect(c)
                    roi = binary[cy:cy + ch, cx:cx + cw]
                    rois.append(roi)
                    split_info.append({"x": cx, "w": cw, "index": len(rois) - 1})

            digit_matches = []
            templates_loaded = False
            template_error = None
            templates = None
            templates_bin = {}
            tpl_h = tpl_w = 0

            if template_folder and os.path.isdir(template_folder):
                try:
                    from automation.handlers.detection import _load_digit_templates
                    templates = _load_digit_templates(template_folder)
                    if templates:
                        sets_raw = str(template_sets) if template_sets else ""
                        selected_sets = [s.strip() for s in sets_raw.split(',') if s.strip()]
                        if selected_sets:
                            filtered = {}
                            for sname in selected_sets:
                                if sname in templates:
                                    filtered[sname] = templates[sname]
                            if filtered:
                                templates = filtered
                        first_template = None
                        for ft in templates.values():
                            for tpl in ft.values():
                                first_template = tpl
                                break
                            if first_template is not None:
                                break
                        tpl_h, tpl_w = (first_template.shape[0], first_template.shape[1]) if first_template is not None else (0, 0)
                        for name, ft in templates.items():
                            templates_bin[name] = {}
                            for digit_val, tpl in ft.items():
                                templates_bin[name][digit_val] = (tpl > 127).astype(np.uint8)
                        templates_loaded = True
                    else:
                        template_error = "模板文件夹中未找到数字模板(需0-9.png)"
                except Exception as e:
                    template_error = f"加载模板失败: {e}"
            else:
                if template_folder:
                    template_error = "模板文件夹路径无效"

            use_hamming = False
            if templates_loaded:
                if match_method == "hamming":
                    use_hamming = True
                elif match_method == "auto" and tpl_h > 0:
                    use_hamming = all(
                        roi.shape[0] == tpl_h and roi.shape[1] == tpl_w
                        for roi in rois
                    ) if rois else False

            for i, roi in enumerate(rois):
                best_digit = -1
                best_score = 0.0
                best_font = ""
                if templates_loaded:
                    if roi.shape[0] < 2 or roi.shape[1] < 1:
                        digit_matches.append({"index": i, "digit": -1, "score": 0, "font": "", "note": "ROI太小"})
                        continue
                    if use_hamming:
                        for name, ft_bin in templates_bin.items():
                            for digit_val, tpl_bin in ft_bin.items():
                                diff = np.count_nonzero(
                                    (cv2.resize(roi, (tpl_bin.shape[1], tpl_bin.shape[0]),
                                                interpolation=cv2.INTER_NEAREST) if roi.shape != tpl_bin.shape else roi) > 127
                                    .astype(np.uint8) != tpl_bin
                                )
                                total = tpl_bin.shape[0] * tpl_bin.shape[1]
                                score = 1.0 - diff / max(total, 1)
                                if score > best_score:
                                    best_score = score
                                    best_digit = digit_val
                                    best_font = name
                    else:
                        for name, ft in templates.items():
                            for digit_val, template in ft.items():
                                try:
                                    if template.shape[0] > roi.shape[0] or template.shape[1] > roi.shape[1]:
                                        roi_resized = cv2.resize(roi, (template.shape[1], template.shape[0]),
                                                                 interpolation=cv2.INTER_NEAREST)
                                    else:
                                        roi_resized = roi
                                    result = cv2.matchTemplate(roi_resized, template, cv2.TM_CCOEFF_NORMED)
                                    _, max_val, _, _ = cv2.minMaxLoc(result)
                                    if max_val > best_score:
                                        best_score = max_val
                                        best_digit = digit_val
                                        best_font = name
                                except Exception:
                                    continue
                    if best_score < threshold:
                        best_digit = -1
                    digit_matches.append({"index": i, "digit": int(best_digit), "score": round(best_score, 4),
                                          "font": best_font, "note": "" if best_digit >= 0 else "低于阈值"})
                else:
                    digit_matches.append({"index": i, "digit": -1, "score": 0, "font": "", "note": template_error or "无模板"})

            digit_str = "".join(str(m["digit"]) if m["digit"] >= 0 else "?" for m in digit_matches)

            vis_img = img.copy()
            for si in split_info:
                sx = si["x"]
                sw = si["w"]
                cv2.rectangle(vis_img, (sx, 0), (sx + sw, h - 1), (0, 255, 0), 1)
                label = str(si["index"])
                if si["index"] < len(digit_matches):
                    dm = digit_matches[si["index"]]
                    if dm["digit"] >= 0:
                        label = str(dm["digit"])
                cv2.putText(vis_img, label, (sx + 2, h - 4),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)

            _, buffer = cv2.imencode('.jpg', vis_img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            vis_b64 = base64.b64encode(buffer).decode('utf-8')

            bin_rgb = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
            _, bin_buffer = cv2.imencode('.jpg', bin_rgb, [cv2.IMWRITE_JPEG_QUALITY, 80])
            bin_b64 = base64.b64encode(bin_buffer).decode('utf-8')

            return _ok({
                "segment_count": len(split_info),
                "segments": split_info,
                "digit_string": digit_str,
                "digit_matches": digit_matches,
                "templates_loaded": templates_loaded,
                "template_error": template_error,
                "image_width": binary.shape[1],
                "image_height": h,
                "visualization_b64": vis_b64,
                "binary_b64": bin_b64,
            })
        except Exception as e:
            return _err(f"预览数字分割失败: {e}")
