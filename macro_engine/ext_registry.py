# -*- coding: utf-8 -*-
"""附加宏指令（ext）扩展点 —— 注册表 + 内置/规划中的描述符。

从 `宏执行框架3.2.py` 原 1091–1214 行**原样抽离**（2026-10-10），行为不变。

语法：``["ext", "<域>.<动作>", <参数...>]``

用途：把"本内核不负责、由插件或外部工具执行"的动作（帧率切换 / 联网状态 / 帧数模拟…）
      以内联文本指令的形式写进同一份宏文件，随宏一起读取。

设计约束（务必遵守）：
    1. 命名空间隔离：一律以 "ext" 开头，与核心指令（kd/ku/md/mu/view/move_to/scroll/
       wait/loop/import）**显式区分**，不污染通用内核语义。
    2. **不影响核心时间线**：ext 动作的延时恒为 0，且**不参与随机延迟修正与误差补偿**，
       因此插入任意条 ext 都不会位移 kd/ku 等核心动作的时间线（宏动作保持高精度）。
    3. 不丢数据：handler 未注册时告警并按无副作用跳过；文件层面由 macro_io.parser
       保留原始行，编辑器中可原文修复。
    4. 实现归属：具体动作由插件通过 register_ext_handler() 注册，内核不含任何外部依赖。

⚠️ ext 相关开发**当前处于冻结状态**（见 docs/规范/开发标准与决策约定.md 第九节）。
   本模块只做搬运，**不要新增指令、不要改编译语义**。
   约束 2（ext 零延时）由 automation/tests/test_ext_and_raw_rows.py 守护。

⚠️ 本模块与执行器模块的耦合方式：注册表是**可变字典**，执行器通过
   ``from macro_engine.ext_registry import EXT_HANDLERS`` 拿到**同一个对象**，
   双方都只做原地增删（下标赋值 / pop / items / in），**从不重新绑定**，
   所以共享是安全的。若将来有人写成 ``EXT_HANDLERS = {...}``（重新绑定），
   两边就会分裂 —— 请保持"只改内容不改名字"的写法。
"""

EXT_HANDLERS = {}
# ext 指令的**描述符**表（T2-2）：驱动宏编辑器的可视化参数表单。
# 描述符与处理器分离：插件可只声明描述符（计划中/尚未安装），界面照样能编辑。
EXT_COMMAND_SPECS = {}


def register_ext_command(spec):
    """注册/覆盖一个 ext 指令**描述符**（供宏编辑器可视化）。

    spec 形如::

        {"name": "fps.lock", "label": "锁定帧率", "description": "…",
         "args": [{"name": "fps", "label": "帧率", "type": "number",
                   "default": 30, "min": 1, "max": 240, "step": 1,
                   "description": "目标帧率"}]}
    """
    if not isinstance(spec, dict):
        raise ValueError("register_ext_command 需要 dict")
    name = str(spec.get("name", "")).strip()
    if not name:
        raise ValueError("ext 指令描述符必须包含 name")
    clean = dict(spec)
    clean["name"] = name
    clean.setdefault("label", name)
    clean.setdefault("args", [])
    EXT_COMMAND_SPECS[name] = clean
    return clean


def list_ext_commands():
    """返回已注册的 ext 指令描述符（附带 has_handler 标记）。"""
    out = []
    for name, spec in sorted(EXT_COMMAND_SPECS.items()):
        item = dict(spec)
        item["has_handler"] = name in EXT_HANDLERS
        out.append(item)
    # 有处理器但没描述符的也列出（至少能确认可用）
    for name in sorted(EXT_HANDLERS):
        if name not in EXT_COMMAND_SPECS:
            out.append({"name": name, "label": name, "description": "（该指令未提供描述符）",
                        "args": [], "has_handler": True})
    return out


def register_ext_handler(name, handler, spec=None):
    """注册（或覆盖）一个 ext 指令处理器；可同时声明描述符。

    handler 约定：``handler(args: list) -> Any``，args 为 ["ext", name, ...] 中 name 之后的参数列表。
    插件可在 backend.py 的模块加载期调用本函数完成注册。
    """
    if not name or not callable(handler):
        raise ValueError("register_ext_handler 需要非空 name 与可调用 handler")
    EXT_HANDLERS[str(name)] = handler
    if spec is not None:
        s = dict(spec)
        s.setdefault("name", str(name))
        register_ext_command(s)
    return handler


def unregister_ext_handler(name):
    """注销一个 ext 指令处理器，返回被移除的 handler（无则 None）。"""
    return EXT_HANDLERS.pop(str(name), None)


def list_ext_handlers():
    """返回当前已注册的 ext 指令名列表。"""
    return sorted(EXT_HANDLERS.keys())


# —— 内置 ext 指令（本工程自带，非外部插件）——
# ext.echo 仅用于**验证 ext 通道**（打印参数、无副作用），方便端到端自测。
def _ext_builtin_echo(args):
    print(f"[ext.echo] {args}")


register_ext_handler("ext.echo", _ext_builtin_echo, spec={
    "name": "ext.echo",
    "label": "测试回显（内置）",
    "description": "把参数打印到控制台，用于验证 ext 指令通道；不产生任何副作用。",
    "builtin": True,
    "args": [
        {"name": "text", "label": "文本", "type": "string", "default": "hello"},
        {"name": "count", "label": "次数", "type": "number", "default": 1, "min": 1, "max": 10, "step": 1},
    ],
})

# —— 计划中的外部指令：**只声明描述符、不含处理器** ——
# 目的是让宏编辑器提前具备可视化编辑能力；等专用软件（插件）落地后
# 由插件调用 register_ext_handler(name, handler) 补上处理器即可，界面无需改动。
for _spec in (
    {"name": "fps.lock", "label": "锁定帧率（需插件）", "planned": True,
     "description": "把游戏帧率锁定到指定值（依赖 RTSS / 外部插件）。",
     "args": [{"name": "fps", "label": "目标帧率", "type": "number", "default": 30, "min": 1, "max": 240, "step": 1},
              {"name": "mode", "label": "方式", "type": "enum", "default": "set",
               "options": ["set", "restore"], "description": "set=锁帧, restore=恢复"}]},
    {"name": "net.set", "label": "设置联网状态（需插件）", "planned": True,
     "description": "切换正常/断网/弱网/强网（依赖外部网络整形器）。",
     "args": [{"name": "state", "label": "状态", "type": "enum", "default": "normal",
               "options": ["normal", "offline", "weak", "strong"]}]},
    {"name": "frame.sim", "label": "帧数模拟（需插件）", "planned": True,
     "description": "按目标帧率进行帧步进模拟（实现方式待定）。",
     "args": [{"name": "fps", "label": "目标帧率", "type": "number", "default": 60, "min": 1, "max": 240, "step": 1},
              {"name": "mode", "label": "模式", "type": "enum", "default": "pace", "options": ["pace", "limit"]}]},
):
    register_ext_command(_spec)
