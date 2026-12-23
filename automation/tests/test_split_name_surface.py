# -*- coding: utf-8 -*-
"""拆分「名字面」回归：跨模块引用在拆分后丢失的 NameError 类缺陷。

背景：2026-10-13 的 engine.py 三分（automation/runtime/*）与此前
bridge/automation_api.py 的职责拆分（bridge/api/*）都采用「原样搬出」。
搬出的函数体内引用的**其他模块的名字**没有随 import 一起搬过去——
pyflakes 的 undefined name 全仓扫描发现下列问题（本轮已全部修复）：

  1. bridge/api/editor_hotkey.py 用 common 的 `_pynput_keyboard` 却没 import
     → 全局热键监听启动即 NameError（用户实测：启动失败）；
  2. bridge/api/coord_overlay.py 用 `np` 却没 import numpy；
  3. automation/runtime/context.py 的 `_get_old_engine` 用 `sys` 却没 import；
  4. automation/runtime/plugin_node.py 用 `PluginRegistry` 却没 import
     → 所有插件节点执行即失败（被自身 except 吞成 fail 流）；
  5. automation/runtime/scheduler.py 的 `_run_handler_phase` 用
     `_handle_plugin_node` 却没导入（plugin_node 模块级 import scheduler，
     只能惰性导入，见该函数内注释）；
  6. scheduler.execute_graph 用 `_get_old_engine` 却没 import → 被自己的
     try/except Exception 吞掉，静默忽略旧引擎 Interception 全局开关；
  7. macro_engine/macro_loader.py 用 `json` / `_COMMENT_PATTERN` 却没 import
     → lenient_json 不可用时的兜底解析路径全灭；
  8. macro_io/parser_rows.py 注解用 `Dict` 却没 import（typing）。

防守分两层：
  A. 名字在位（hasattr）：上述名字必须存在于各自模块命名空间；
  B. 行为可达：用假依赖真正走到这些代码路径，确保不只是「import 过」。

运行： python -m automation.tests.test_split_name_surface
"""
import importlib
import pkgutil
import sys
import threading
import types

from automation.compiler import ExecGraph, ExecNode
from automation.registry import PluginRegistry


# ---------------------------------------------------------------- A. 名字在位

def test_names_present_in_modules():
    """每个曾被丢下的名字都必须能在宿主模块命名空间里找到。"""
    import bridge.api.editor_hotkey as eh
    import bridge.api.coord_overlay as co
    import macro_engine.macro_loader as ml
    import macro_io.parser_rows as pr
    from automation.runtime import context as ctx_mod
    from automation.runtime import plugin_node as pn
    from automation.runtime import scheduler as sch

    checks = [
        (eh, "_pynput_keyboard", "editor_hotkey（用户实测报错项）"),
        (co, "np", "coord_overlay BitBlt 区域捕获"),
        (ctx_mod, "sys", "context._get_old_engine"),
        (pn, "PluginRegistry", "plugin_node 插件节点路由"),
        (sch, "_get_old_engine", "scheduler.execute_graph 读旧引擎开关"),
        (ml, "json", "macro_loader 兜底 JSON 解析"),
        (ml, "_COMMENT_PATTERN", "macro_loader.remove_comments"),
        (pr, "Dict", "parser_rows 注解"),
    ]
    missing = [f"{m.__name__}.{n}（{why}）" for m, n, why in checks if not hasattr(m, n)]
    assert not missing, f"模块命名空间缺少名字: {missing}"
    print(f"  OK {len(checks)} 个拆分丢名全部在位")


def test_plugin_handler_importable_from_scheduler():
    """scheduler 里惰性导入的 _handle_plugin_node 必须可导入（不成环）。"""
    from automation.runtime.plugin_node import _handle_plugin_node
    assert callable(_handle_plugin_node)
    print("  OK scheduler → plugin_node 惰性导入可用（无循环导入）")


# ---------------------------------------------------------------- B. 行为可达

class _FakeListener:
    """假 pynput Listener：记录构造参数与启动状态。"""
    instances = []

    def __init__(self, on_press=None, on_release=None):
        self.on_press = on_press
        self.on_release = on_release
        self.daemon = False
        self.started = False
        _FakeListener.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.started = False


def test_editor_hotkey_listener_starts():
    """假 pynput 下 `_start_editor_hotkey_listener` 必须真正起到监听器。

    修复前：line `listener = _pynput_keyboard.Listener(...)` 抛 NameError，
    被 except 吞掉只打印「启动失败」，_editor_hotkey_listener 保持 None。
    """
    import bridge.api.editor_hotkey as eh

    orig_avail = eh._pynput_available
    orig_kb = eh._pynput_keyboard
    _FakeListener.instances.clear()
    eh._pynput_available = True
    eh._pynput_keyboard = types.SimpleNamespace(Listener=_FakeListener)
    try:
        host = eh.EditorHotkeyApiMixin()
        host._init_automation()
        listener = host._editor_hotkey_listener
        assert listener is not None and listener.started, "监听器未启动（名字丢失被 except 吞掉？）"
        assert listener.on_press is not None and listener.on_release is not None
        host._stop_editor_hotkey_listener()
    finally:
        eh._pynput_available = orig_avail
        eh._pynput_keyboard = orig_kb
    print("  OK 全局热键监听器启动（假 pynput）")


def test_get_old_engine_resolves():
    """`_get_old_engine` 经 sys.modules 解析旧引擎；未加载时抛 ImportError。"""
    from automation.runtime.context import _get_old_engine

    fake = types.ModuleType("宏执行框架3_2")
    sentinel = object()
    fake.USE_INTERCEPTION = sentinel
    sys.modules["宏执行框架3_2"] = fake
    try:
        eng = _get_old_engine()
        assert eng is fake, "解析到的旧引擎模块不对"
        assert eng.USE_INTERCEPTION is sentinel
        # 缓存路径：再次调用应返回同一对象
        assert _get_old_engine() is fake
    finally:
        sys.modules.pop("宏执行框架3_2", None)
        # 清掉模块级缓存，避免影响同进程其他测试
        import automation.runtime.context as ctx_mod
        ctx_mod._old_engine_module = None

    sys.modules.pop("宏执行框架3_2", None)
    sys.modules.pop("macro_executor_v23", None)
    import automation.runtime.context as ctx_mod
    ctx_mod._old_engine_module = None
    try:
        _get_old_engine()
        raised = False
    except ImportError:
        raised = True
    assert raised, "旧引擎未加载时应抛 ImportError"
    print("  OK _get_old_engine 解析/缓存/未加载报错")


class _MockPluginManager:
    """记录 execute 调用的假 PluginManager（只碰用到的三个类属性/方法）。"""
    calls = []

    @classmethod
    def _reset(cls):
        cls.calls.clear()

    @classmethod
    def get_manifest(cls, plugin_id):
        return None

    @classmethod
    def execute(cls, plugin_id, action, params=None, context=None):
        cls.calls.append((plugin_id, action, dict(params or {})))
        return {"ok": True, "flow_port": "success"}


def _patch_plugin_manager():
    """把 core.plugin_manager.PluginManager 换成假实现，返回原属性字典。"""
    from core import plugin_manager as pm
    orig = {
        "_plugins": pm.PluginManager._plugins,
        "get_manifest": pm.PluginManager.__dict__.get("get_manifest"),
        "execute": pm.PluginManager.__dict__.get("execute"),
    }
    pm.PluginManager._plugins = {}
    pm.PluginManager.get_manifest = classmethod(lambda cls, pid: None)
    pm.PluginManager.execute = _MockPluginManager.execute
    return pm, orig


def _restore_plugin_manager(pm, orig):
    pm.PluginManager._plugins = orig["_plugins"]
    for name in ("get_manifest", "execute"):
        if orig[name] is None:
            pm.PluginManager.__dict__.pop(name, None)
        else:
            setattr(pm.PluginManager, name, orig[name])


def _plugin_node(node_id="p1", node_type="plugin/demo"):
    return ExecNode(id=node_id, type=node_type, params={},
                    position={}, flow_children={"next": []})


def test_plugin_node_reaches_plugin_manager():
    """直接调 `_handle_plugin_node`：必须到达 PluginManager.execute。

    修复前：`PluginRegistry.get_node` 处 NameError → 自身 except 吞掉 →
    log_error + 走 fail 流，execute 永不被调用。
    """
    from automation.runtime.context import ExecContext
    from automation.runtime.plugin_node import _handle_plugin_node

    pm, orig = _patch_plugin_manager()
    _MockPluginManager._reset()
    try:
        node = _plugin_node()
        ctx = ExecContext(ExecGraph(), threading.Event())
        ctx.node_retry_count = 0
        _handle_plugin_node(node, ctx)
        assert _MockPluginManager.calls, "PluginManager.execute 未被调用（PluginRegistry 名字丢失？）"
        assert not ctx.errors, f"插件节点走了异常分支: {ctx.errors}"
    finally:
        _restore_plugin_manager(pm, orig)
    print(f"  OK 插件节点到达 PluginManager.execute: {_MockPluginManager.calls}")


def test_execute_graph_plugin_node_dispatch():
    """execute_graph 跑插件节点：覆盖 scheduler 的两条 _handle_plugin_node 路径。

    路径一：节点已注册且 handler 以 `_plugin_` 开头（scheduler 377 行附近）；
    路径二：节点类型 `plugin/*` 未注册（get_node 返回 None，369 行附近）。
    修复前两条都抛 NameError: _handle_plugin_node。
    """
    from automation.runtime.scheduler import execute_graph

    registered_def = {
        "type": "plugin/registered",
        "category": "plugin",
        "display_name": "已注册插件",
        "color": "#888888",
        "inputs": [{"name": "in", "type": "flow"}],
        "outputs": [{"name": "next", "type": "flow"}],
        "params_schema": {},
        "handler": "_plugin_registered",
    }
    had_registered = PluginRegistry.get_node("plugin/registered") is not None
    if not had_registered:
        PluginRegistry.register_node(registered_def)

    pm, orig = _patch_plugin_manager()
    try:
        for node_id, node_type in (("p_reg", "plugin/registered"), ("p_unreg", "plugin/unregistered")):
            _MockPluginManager._reset()
            g = ExecGraph()
            node = _plugin_node(node_id, node_type)
            g.nodes[node_id] = node
            g.entry_node_id = node_id
            execute_graph(g, threading.Event())
            assert _MockPluginManager.calls, \
                f"{node_type}: execute_graph 未到达 PluginManager.execute（_handle_plugin_node 惰性导入丢失？）"
            print(f"  OK execute_graph 插件派发 {node_type} → {_MockPluginManager.calls[0][:2]}")
    finally:
        _restore_plugin_manager(pm, orig)
        if not had_registered:
            PluginRegistry._node_types.pop("plugin/registered", None)


def test_macro_loader_comment_stripping():
    """remove_comments 必须真的剥掉注释（_COMMENT_PATTERN 在位）。"""
    from macro_engine.macro_loader import remove_comments

    raw = '[["key", "a"], // 行注释\n ["delay", 100] /* 块注释 */]'
    cleaned = remove_comments(raw)
    assert "//" not in cleaned and "/*" not in cleaned, f"注释未剥净: {cleaned}"
    assert '["key", "a"]' in cleaned and '["delay", 100]' in cleaned
    print("  OK remove_comments 注释剥离正常")


def test_all_modules_import_cleanly():
    """import 清扫：受拆分影响的四个包的全部子模块都必须可导入。

    在 py<3.14 上，这一条能直接抓住「注解引用未 import 的名字」
    （函数定义时即 NameError）；在 3.14 上是 import 期副作用的烟雾测试。
    """
    packages = ["automation", "bridge.api", "macro_engine", "macro_io"]
    failed = []
    count = 0
    for pkg_name in packages:
        pkg = importlib.import_module(pkg_name)
        for info in pkgutil.walk_packages(pkg.__path__, prefix=pkg_name + "."):
            if "test" in info.name.split("."):
                continue  # 测试模块由各套件自己负责
            try:
                importlib.import_module(info.name)
                count += 1
            except Exception as e:
                failed.append(f"{info.name}: {type(e).__name__}: {e}")
    assert count > 40, f"清扫数量异常偏少（{count}），walk_packages 可能坏了"
    assert not failed, f"模块导入失败: {failed}"
    print(f"  OK {count} 个模块全部导入通过")


if __name__ == "__main__":
    _tests = [
        test_names_present_in_modules,
        test_plugin_handler_importable_from_scheduler,
        test_editor_hotkey_listener_starts,
        test_get_old_engine_resolves,
        test_plugin_node_reaches_plugin_manager,
        test_execute_graph_plugin_node_dispatch,
        test_macro_loader_comment_stripping,
        test_all_modules_import_cleanly,
    ]
    failed = 0
    for fn in _tests:
        try:
            print(f"[{fn.__name__}]")
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL: {exc}")
        except Exception as exc:
            failed += 1
            print(f"  ERROR: {type(exc).__name__}: {exc}")
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    raise SystemExit(1 if failed else 0)
