# -*- coding: utf-8 -*-
"""自动化编辑器桥接 API 子包。

原 `bridge/automation_api.py` 的单体 Mixin 按职责拆分至此；
`AutomationApiMixin`（见上级 `bridge/automation_api.py`）把它们组合回一个类，
对外契约（方法集合）保持不变。
"""
from .editor_hotkey import EditorHotkeyApiMixin
from .run import RunApiMixin
from .preview import PreviewApiMixin
from .window import WindowApiMixin
from .picker import PickerApiMixin
from .assets import AssetsApiMixin
from .coord_overlay import CoordOverlayApiMixin

__all__ = [
    "EditorHotkeyApiMixin",
    "RunApiMixin",
    "PreviewApiMixin",
    "WindowApiMixin",
    "PickerApiMixin",
    "AssetsApiMixin",
    "CoordOverlayApiMixin",
]
