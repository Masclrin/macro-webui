# -*- coding: utf-8 -*-
"""
JS Bridge API — 前端与后端的通信接口

实现已按职责拆分至 `bridge/api/` 子包（编辑器热键 / 运行控制 / 执行日志 /
检测预览 / 窗口与屏幕 / 取点取区域 / 资源与文件 / 坐标叠加）。
本文件只做组合：`AutomationApiMixin` 与原文件方法集合完全一致，
`webui_app.py` 的 `from bridge.automation_api import AutomationApiMixin` 保持不变。
"""
from bridge.api import (
    EditorHotkeyApiMixin,
    RunApiMixin,
    PreviewApiMixin,
    WindowApiMixin,
    PickerApiMixin,
    AssetsApiMixin,
    CoordOverlayApiMixin,
)


class AutomationApiMixin(
    EditorHotkeyApiMixin,
    RunApiMixin,
    PreviewApiMixin,
    WindowApiMixin,
    PickerApiMixin,
    AssetsApiMixin,
    CoordOverlayApiMixin,
):
    """自动化编辑器桥接 API（由多个职责 Mixin 组合而成）。"""
