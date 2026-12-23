# -*- coding: utf-8 -*-
"""检测类节点处理器（门面）。

实现已按职责拆分到**同级模块**（2026-10-11），本文件只做"导入聚合 + 注册"：

    detection_common.py   共享叶子：目标颜色解析、共享帧缓存失效
    detection_color_ocr.py 截图源 / 颜色 / OCR / 屏幕状态
    detection_image.py     图像匹配（模板金字塔 + 帧差）
    detection_digits.py    数字识别（模板 + 汉明距离）

**为什么保留本文件而不是改成包**：`automation.handlers.detection` 这个模块路径被
`automation/handlers/__init__.py`、`monitor.py`（`_parse_target_color` /
`_invalidate_frame`）和 `preset.py`（`do_image_match`）引用；保持"原路径仍是模块"
可让调用方零改动，也避免文件层级变化带来的路径类隐患。
"""
from automation.handlers.detection_common import (  # noqa: F401
    _invalidate_frame,
    _parse_target_color,
)
from automation.handlers.detection_color_ocr import (  # noqa: F401
    _handle_capture_source,
    _handle_check_color,
    _handle_check_ocr,
    _handle_check_screen,
)
from automation.handlers.detection_image import (  # noqa: F401
    _frame_diff_threshold,
    _handle_check_image,
    _match_template_pyramid,
    do_image_match,
)
from automation.handlers.detection_digits import (  # noqa: F401
    _binarize_image,
    _handle_check_digits,
    _hamming_match,
    _load_digit_templates,
)


def register(handlers: dict):
    handlers["_handle_capture_source"] = _handle_capture_source
    handlers["_handle_check_color"] = _handle_check_color
    handlers["_handle_check_ocr"] = _handle_check_ocr
    handlers["_handle_check_image"] = _handle_check_image
    handlers["_handle_check_screen"] = _handle_check_screen
    handlers["_handle_check_digits"] = _handle_check_digits
