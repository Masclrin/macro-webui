# -*- coding: utf-8 -*-
from __future__ import annotations

import ctypes
import os
import sys

# 打包为无控制台 exe 时 stdout/stderr 可能为 None：重定向到程序目录 logs/app.log，便于排查启动问题
if getattr(sys, "frozen", False) and (sys.stdout is None or sys.stderr is None):
    try:
        _log_dir = os.path.join(os.path.dirname(sys.executable), "logs")
        os.makedirs(_log_dir, exist_ok=True)
        _log_file = open(os.path.join(_log_dir, "app.log"), "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _log_file
        if sys.stderr is None:
            sys.stderr = _log_file
    except Exception:
        pass

APP_VERSION = "3.3.0"
APP_NAME = "MacroDriver WebUI"


def _print_banner():
    print()
    print("=" * 56)
    print(f"  {APP_NAME} v{APP_VERSION}")
    print("  高精度宏驱动控制台")
    print("=" * 56)
    print(f"  Python:  {sys.version.split()[0]}")
    print(f"  平台:    {sys.platform}")
    print(f"  工作目录: {sys.path[0] if sys.path else '.'}")
    print("=" * 56)
    print()


def _init_per_monitor_dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        print("[DPI] SetProcessDpiAwareness(2) - PerMonitorV2")
        return True
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        print("[DPI] SetProcessDPIAware() - System DPI Aware")
        return True
    except Exception:
        pass
    print("[DPI] WARNING: Could not set DPI awareness")
    return False

_init_per_monitor_dpi()

# 本地页面不依赖浏览器沙箱；部分受限/远程/管理员环境下 WebView2 沙箱会导致白屏，默认关闭（可用环境变量覆盖）
os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--no-sandbox")

import webview

from bridge.base import MacroBridgeBase
from bridge.metadata import PARAM_DOCS, PARAM_SCHEMA, SECTION_META
from bridge.params_api import ParamsApiMixin
from bridge.recorder_api import RecorderApiMixin
from bridge.macro_binding_api import MacroBindingApiMixin
from bridge.listener_api import ListenerApiMixin
from bridge.macro_simplify_api import MacroSimplifyApiMixin
from bridge.extra_api import ExtraApiMixin
from bridge.editor_record_api import EditorRecordApiMixin
from bridge.converter_api import ConverterApiMixin

try:
    from bridge.automation_api import AutomationApiMixin
    _has_automation = True
except ImportError:
    _has_automation = False
    class AutomationApiMixin:
        pass

try:
    from bridge.plugin_api import PluginApiMixin
    _has_plugins = True
except ImportError:
    _has_plugins = False
    class PluginApiMixin:
        pass

try:
    from macro_io.parser import MacroFileApiMixin, MACRO_ROOT
    _has_macro_io = True
except ImportError:
    _has_macro_io = False
    class MacroFileApiMixin:
        pass
    from core.paths import MACRO_ROOT

from core.paths import BASE_DIR, RESOURCE_DIR


class MacroBridge(
    MacroBridgeBase,
    ParamsApiMixin,
    RecorderApiMixin,
    MacroFileApiMixin,
    MacroBindingApiMixin,
    ListenerApiMixin,
    MacroSimplifyApiMixin,
    ExtraApiMixin,
    AutomationApiMixin,
    PluginApiMixin,
    EditorRecordApiMixin,
    ConverterApiMixin,
):
    webview = webview

    def __init__(self):
        super().__init__()
        EditorRecordApiMixin.__init__(self)
        if _has_plugins:
            self._init_plugins()
        if _has_automation:
            self._init_automation()
        # 系统级热键（Ctrl+Alt+P/L/S）：游戏全屏、WebView 失焦时依然可用。
        # 不放在 _init_automation 里 —— 即使执行框架不可用，启停监听/暂停也应能注册。
        try:
            self._init_system_hotkeys()
        except Exception as exc:
            print(f"[系统热键] 初始化失败: {exc}")


def run_ui() -> None:
    _print_banner()

    if not MACRO_ROOT.exists():
        MACRO_ROOT.mkdir(parents=True, exist_ok=True)

    bridge = MacroBridge()

    html_path = (RESOURCE_DIR / "webui" / "index.html").resolve()
    if not html_path.exists():
        raise FileNotFoundError("前端页面不存在: webui/index.html")

    window = webview.create_window(
        title="宏驱动控制台",
        url=html_path.as_uri(),
        js_api=bridge,
        width=1200,
        height=900,
        min_size=(800, 600),
        text_select=True,
    )

    bridge.set_window(window)

    def _on_closing(*_args):
        bridge.shutdown()

    window.events.closing += _on_closing

    webview.start(debug=True)


if __name__ == "__main__":
    run_ui()