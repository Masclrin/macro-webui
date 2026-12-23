# -*- coding: utf-8 -*-
"""图执行主循环（M6 起为显式栈迭代派发）与节点执行。

2026-10-13 从 `automation/engine.py` 原样搬出（拆分切片，方案 §2.5 第三分）。
搬出前该文件刚完成 M6（递归派发改迭代，§2.10），本模块即改造后的形态。

内容：数据依赖（_pending_data_sources / _ensure_data_inputs）、派发栈与驱动循环
（_FlowFrame/_NodeFrame/_CallFrame、_dispatch_stack、_drive_dispatch、
_drive_with_goto_trampoline、_execute_flow_guarded）、_execute_flow、
节点执行五件套（_restart_from_goto/_run_handler_phase/_run_node_frame/
_execute_node_inline/_execute_node）、execute_graph 入口。

变量解析在 values.py，节点辅助在 node_support.py，流程图/goto 区域在 flow_graph.py，
分支与循环体辅助在 branch_utils.py，插件节点在 plugin_node.py（惰性导入），
键鼠底层在 input_sim.py。
"""
import time
import threading

from engine.precision import (
    boost_process_priority,
    boost_thread_priority,
    set_thread_affinity,
    clear_thread_affinity,
)
from engine.input_sendinput import InterceptionSession, release_all_modifiers
from automation.compiler import ExecGraph, ExecNode
from automation.registry import PluginRegistry
from automation.runtime.logging import BusinessException
from automation.runtime.context import ExecContext, _thread_local, PROFILE_PRESETS, _get_old_engine
from automation.runtime.values import _resolve_value
from automation.runtime.node_support import _has_output_port, _predefine_const_nodes
from automation.runtime.flow_graph import _reset_goto_region


_DATA_RECURSION_LIMIT = 100


def _pending_data_sources(node_id: str, ctx: ExecContext):
    """返回 node_id 直接数据输入中「尚未就绪」的源节点 id 列表（保持声明顺序）。

    「就绪」判据与旧实现一致：结果已在 check_results，或源已执行过。
    驱动循环内的数据展开用本函数拿待执行源（见 _run_node_frame）；
    同步入口的递归展开用 _ensure_data_inputs（判据相同，只是执行方式不同）。
    """
    node = ctx.graph.nodes.get(node_id)
    if node is None:
        return []
    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
    pending = []
    for port_name, sources in node.data_inputs.items():
        for src in sources:
            src_node_id = src["source_node_id"]
            key = f"{src_node_id}.{src['source_port']}"
            if key in ctx.check_results:
                continue
            if src_node_id in executed_set:
                continue
            if ctx.graph.nodes.get(src_node_id) is None:
                continue
            pending.append(src_node_id)
    return pending


def _ensure_data_inputs(node_id: str, ctx: ExecContext, _depth: int = 0):
    """同步路径专用：递归确保数据依赖就绪（深度上限 100，防数据环路）。

    M6 起驱动循环内的数据展开走帧式（_run_node_frame 压源帧），本函数保留给
    _execute_node 同步入口使用——preset 子脚本 / 条件源重算这两个调用方要求
    「返回时源节点已执行完、check_results 已刷新」。深度语义与旧实现一致：
    每层 _execute_node 把 ctx._data_recursion_depth 重置为 0，超限记同一句错误。
    """
    effective_depth = ctx._data_recursion_depth + _depth
    if effective_depth > _DATA_RECURSION_LIMIT:
        ctx.log_error(f"数据依赖递归深度超限(节点 {node_id}，可能存在无限环路)", node_id=node_id, error_type="runtime")
        return
    node = ctx.graph.nodes.get(node_id)
    if node is None:
        return
    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
    for port_name, sources in node.data_inputs.items():
        for src in sources:
            src_node_id = src["source_node_id"]
            src_port = src["source_port"]
            key = f"{src_node_id}.{src_port}"
            if key in ctx.check_results:
                continue
            if src_node_id in executed_set:
                continue
            src_node = ctx.graph.nodes.get(src_node_id)
            if src_node is None:
                continue
            _ensure_data_inputs(src_node_id, ctx, _depth + 1)
            if ctx.stop_event.is_set():
                return
            if branch_ctx and branch_ctx.stop_event.is_set():
                return
            ctx._data_recursion_depth = effective_depth + 1
            _execute_node(src_node_id, ctx)
            ctx._data_recursion_depth = _depth


_GOTO_TOP_GUARD = 1000000
_MAX_GOTO_ITERATIONS = 100000


class _FlowFrame:
    """派发栈帧：一个节点某个 flow 端口的 children 循环。

    对应旧实现 `_execute_flow` 里的 `for child_id in children` 循环：
    children 入栈时快照（旧实现也是入口处一次性读取）；branch_ctx 入栈时
    捕获（旧实现入口捕获），子节点间的 stop 检查由驱动循环在弹帧时做。
    """
    __slots__ = ("node_id", "port_name", "children", "idx", "branch_ctx")

    def __init__(self, node_id, port_name, children, branch_ctx):
        self.node_id = node_id
        self.port_name = port_name
        self.children = children
        self.idx = 0
        self.branch_ctx = branch_ctx


class _NodeFrame:
    """派发栈帧：待执行节点。

    phase:
      "init"    —— 首次执行：查 executed_set / 断点 / 展开数据源；
      "restart" —— goto 重启：不重查断点（旧实现原地 continue 在循环外），
                   仍展开数据源（对应旧实现重启路径的 _ensure_data_inputs）；
      "run"     —— 数据源就绪后的执行相位（不再检查、不再展开）。
    data_depth: 数据依赖展开深度（防环路，上限 _DATA_RECURSION_LIMIT）。
    """
    __slots__ = ("node_id", "phase", "data_depth")

    def __init__(self, node_id, phase, data_depth=0):
        self.node_id = node_id
        self.phase = phase
        self.data_depth = data_depth


class _CallFrame:
    """派发栈帧：延续回调（`_execute_flow(..., on_complete=fn)` 的 fn）。

    旧实现里 handler 中 `_execute_flow(...)` 是**同步**的，返回后子流程已跑完，
    因此「flow 之后的后置代码」天然排在子树后面。改迭代后 flow 只入栈，
    需要该语义的 handler 传 on_complete：CallFrame 压在 FlowFrame 之前
    （LIFO → FlowFrame 先弹、子树先跑完，Callback 后弹）。
    """
    __slots__ = ("fn",)

    def __init__(self, fn):
        self.fn = fn


def _dispatch_stack():
    """本线程的派发栈（每个执行线程 / 分支线程各自一套，对应旧的 Python 调用栈）。"""
    stack = getattr(_thread_local, "dispatch_stack", None)
    if stack is None:
        stack = []
        _thread_local.dispatch_stack = stack
    return stack


def _drive_stopped(ctx) -> bool:
    if ctx.stop_event.is_set():
        return True
    branch_ctx = ctx._get_current_branch_ctx()
    return bool(branch_ctx is not None and branch_ctx.stop_event.is_set())


def _dispatch_step(ctx: ExecContext) -> bool:
    """处理派发栈顶一帧。返回 True 表示本帧执行后发生了 goto 重启（护栏计数用）。"""
    stack = _dispatch_stack()
    frame = stack.pop()
    if isinstance(frame, _FlowFrame):
        # 对应旧 _execute_flow 的 children 循环：子节点间的 stop 检查在这里做
        if _drive_stopped(ctx):
            return False
        if frame.idx < len(frame.children):
            child_id = frame.children[frame.idx]
            frame.idx += 1
            stack.append(frame)
            stack.append(_NodeFrame(child_id, "init", 0))
        # idx 耗尽：帧丢弃（对应旧循环自然结束）
        return False
    if isinstance(frame, _CallFrame):
        frame.fn()
        return False
    return _run_node_frame(frame, ctx)


def _drive_dispatch(ctx: ExecContext):
    """线程入口驱动：处理本线程派发栈直到清空。

    栈深度恒定，与流程节点数无关——M6（T3-6）的核心：消除递归派发在
    ~332 节点处的 RecursionError（且该错误会被 _execute_node 的宽泛
    except Exception 吞掉、表现为静默丢节点）。
    goto 重启在 _run_node_frame 内直接解栈重压，无需信号解栈。
    """
    stack = _dispatch_stack()
    total_restarts = 0
    restart_streak = 0
    while stack:
        if _drive_stopped(ctx):
            stack.clear()
            return
        if _dispatch_step(ctx):
            total_restarts += 1
            restart_streak += 1
            if total_restarts > _GOTO_TOP_GUARD or restart_streak > _MAX_GOTO_ITERATIONS:
                print("[新引擎] 警告: goto 循环超过最大迭代次数，已强制结束")
                stack.clear()
                return
        else:
            restart_streak = 0


def _drive_until_mark(ctx: ExecContext, mark: int):
    """同步入口收尾：驱动派发栈直到长度回落到 mark（只消化本次调用压入的帧）。

    用于 _execute_node 同步入口（preset 子脚本 / 条件源重算）：旧实现里
    `_execute_node(x)` 会把 x 的整个 flow 子树同步跑完才返回，现在 flow 改为
    入栈，故入口结束后在此把「本次调用产生的帧」驱动到底。
    stop 时不清理栈（留给外层驱动/调用方决定），与旧实现「子流程刹车、
    外层继续」的语义一致。
    """
    stack = _dispatch_stack()
    restart_streak = 0
    while len(stack) > mark:
        if _drive_stopped(ctx):
            return
        if _dispatch_step(ctx):
            restart_streak += 1
            if restart_streak > _MAX_GOTO_ITERATIONS:
                print("[新引擎] 警告: goto 循环超过最大迭代次数，已强制结束")
                del stack[mark:]
                return
        else:
            restart_streak = 0


def _drive_with_goto_trampoline(start_node_id: str, ctx: ExecContext):
    """顶层驱动入口（名字与签名保持不变：execute_graph 与两个测试文件在用）。

    M6 前：捕获未被任何栈帧消费的 _GotoSignal 并从目标节点重新驱动。
    M6 起：派发改为显式栈 + 循环，goto 在驱动循环内直接解栈重启
    （见 _run_node_frame / _restart_from_goto），本函数退化为
    「压入口帧 + 驱动到栈空」。
    """
    stack = _dispatch_stack()
    stack.clear()  # 防御：入口必须是干净栈
    stack.append(_NodeFrame(start_node_id, "init", 0))
    _drive_dispatch(ctx)


def _execute_flow_guarded(node_id: str, port_name: str, ctx: ExecContext):
    """线程入口版流程执行（fork / race / async 分支线程的目标函数）。

    M6 前：接管逃逸的 _GotoSignal（分支线程的目标函数多写 `except Exception`，
    信号继承 BaseException 会把线程静默打死）。M6 起 goto 不再抛信号，
    分支线程的驱动循环自行处理回跳；本函数保留签名不变，内部 =
    压初始流帧 + 驱动到栈空（TaskPool 的 on_task_complete 也在工作线程用它）。
    """
    _execute_flow(node_id, port_name, ctx)
    _drive_dispatch(ctx)


def _execute_flow(node_id: str, port_name: str, ctx: ExecContext, on_complete=None):
    """流程推进：把 (node_id, port_name) 的 children 压入派发栈（M6 起不再递归）。

    旧实现在此处**同步递归**执行全部子节点，Python 栈深随链长线性增长
    （~332 节点触顶，且 RecursionError 被 _execute_node 宽泛 except 吞掉
    → 静默丢节点）。现在只入栈，由本线程的驱动循环逐个执行，栈深度恒定。
    入口检查（stop / 分支 stop / 节点存在）与旧实现一致；子节点间的 stop
    检查移至驱动循环弹帧时（见 _dispatch_step）。

    on_complete：子树全部完成后的延续回调。供「必须等子树跑完才能做」的
    handler 使用——旧实现里这类代码天然排在同步 flow 之后，现在改为传回调
    （monitor 的 flow_done.set、loop_while 的 check_at="end" 条件重算）。
    """
    _marker = getattr(ctx, '_log_done_marker', None)
    if _marker is not None and _marker[0] == 0:
        _marker[0] = time.perf_counter_ns()
    if ctx.stop_event.is_set():
        return
    branch_ctx = ctx._get_current_branch_ctx()
    if branch_ctx and branch_ctx.stop_event.is_set():
        return
    node = ctx.graph.nodes.get(node_id)
    if node is None:
        return
    # 历史实现在此处对 check_results 做 O(M) 全量扫描以收集上游输出，
    # 但 _get_upstream_outputs() 全仓库无任何消费者，属于纯浪费。
    # 实测 M=5000 时每次流程转移额外消耗 ~150us，是节点间延迟的主要来源之一。
    # 这里仅保留 O(1) 的上游节点记录。
    ctx._set_upstream_node_id(node_id)
    children = node.get_flow_children(port_name)
    if not children and on_complete is None:
        return
    stack = _dispatch_stack()
    if on_complete is not None:
        # 先压 CallFrame：LIFO 保证 FlowFrame（子树）先跑完、回调后跑
        stack.append(_CallFrame(on_complete))
    if children:
        stack.append(_FlowFrame(node_id, port_name, children, branch_ctx))


def _restart_from_goto(target_id: str, ctx: ExecContext):
    """goto 统一处理：重置跳转区域 → 解栈到目标流帧 → 压重启帧。

    等价覆盖旧实现的两条路径：
      - 目标的 FlowFrame 在当前派发栈上 → 旧：信号被目标所在 _execute_node
        帧**原地消费**（不重查断点）→ 新：丢弃目标流帧及其上的帧，
        压 "restart" 相位帧；
      - 目标不在栈上 → 旧：信号解栈到顶层 trampoline 后**全新驱动**
        （重查断点）→ 新：清空全程，压 "init" 相位帧。
    显式栈可精确部分展开，比旧实现的 Python 栈更保真。
    """
    _reset_goto_region(target_id, ctx)
    stack = _dispatch_stack()
    cut = None
    for i in range(len(stack) - 1, -1, -1):
        f = stack[i]
        if isinstance(f, _FlowFrame) and f.node_id == target_id:
            cut = i
            break
    if cut is None:
        stack.clear()
        stack.append(_NodeFrame(target_id, "init", 0))
    else:
        del stack[cut:]
        stack.append(_NodeFrame(target_id, "restart", 0))


def _run_handler_phase(node_id: str, ctx: ExecContext):
    """执行单个节点的 handler 及后处理（重试 / 日志 / 异常续流）。

    旧 _execute_node for 循环体的单遍化（去掉 goto 原地重启与信号抛出）。
    返回 goto 目标节点 id（由调用方负责解栈重启）或 None。
    """
    from automation.handlers import NODE_HANDLERS
    # 插件节点路由在 plugin_node.py，该模块模块级 import 本模块的 _execute_flow，
    # 故此处必须惰性导入（模块级反向 import 会成环）。
    from automation.runtime.plugin_node import _handle_plugin_node

    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
    if ctx.stop_event.is_set():
        return None
    if branch_ctx and branch_ctx.stop_event.is_set():
        return None

    while (ctx.pause_event.is_set() or (branch_ctx and branch_ctx.pause_event.is_set())) and not ctx.stop_event.is_set() and not (branch_ctx and branch_ctx.stop_event.is_set()):
        time.sleep(0.05)

    if ctx.stop_event.is_set():
        return None
    if branch_ctx and branch_ctx.stop_event.is_set():
        return None

    node = ctx.graph.nodes.get(node_id)
    if node is None:
        print(f"[新引擎] 节点不存在: {node_id}")
        return None

    handler_name = PluginRegistry.get_node(node.type)
    if handler_name is None:
        if node.type.startswith("plugin/"):
            handler = _handle_plugin_node
        else:
            print(f"[新引擎] 未知节点类型: {node.type}")
            ctx.log_error(f"未知节点类型: {node.type}", node_id=node_id, error_type="system")
            return None
    else:
        handler_method_name = handler_name.get("handler")
        if handler_method_name and handler_method_name.startswith("_plugin_"):
            handler = _handle_plugin_node
        else:
            handler = NODE_HANDLERS.get(handler_method_name)
            if handler is None:
                if handler_method_name is None:
                    return None
                print(f"[新引擎] 未注册处理器: {handler_method_name}")
                ctx.log_error(f"未注册处理器: {handler_method_name}", node_id=node_id, error_type="system")
                return None

    handler_name_info = handler_name if isinstance(handler_name, dict) else None
    _original_params = None
    if handler_name_info and node.params:
        schema = handler_name_info.get("params_schema", {})
        if schema:
            _original_params = node.params
            _resolved_params = dict(node.params)
            for key, field_def in schema.items():
                if isinstance(field_def, dict) and field_def.get("varRef") and key in _resolved_params:
                    _resolved_params[key] = _resolve_value(_resolved_params[key], ctx)
            node.params = _resolved_params

    ctx._goto_target = None
    if branch_ctx:
        branch_ctx._goto_target = None

    with ctx._data_lock:
        executed_set.add(node_id)
    ctx._current_executing_node = node_id

    _log_enabled = ctx.node_logger._enabled
    _log_start_ns = 0
    _done_container = [0]
    if _log_enabled:
        _log_start_ns = time.perf_counter_ns()
        ctx._log_done_marker = _done_container

    _last_exception = None
    _retry_count = ctx.node_retry_count
    _retry_delay = ctx.node_retry_delay_ms / 1000.0

    _node_status = "ok"
    try:
        for _attempt in range(_retry_count + 1):
            if ctx.stop_event.is_set():
                return None
            if branch_ctx and branch_ctx.stop_event.is_set():
                return None
            try:
                handler(node, ctx)
                _last_exception = None
                break
            except BusinessException as e:
                _last_exception = e
                if _attempt < _retry_count:
                    print(f"[新引擎] 节点 {node.type}({node_id}) 业务异常(第{_attempt+1}次)，{_retry_delay*1000:.0f}ms后重试: {e}")
                    if _retry_delay > 0:
                        time.sleep(_retry_delay)
                    continue
                else:
                    error_msg = f"节点 {node.type}({node_id}) 业务异常重试{_retry_count}次后仍失败: {e}"
                    print(f"[新引擎] {error_msg}")
                    ctx.log_error(error_msg, node_id=node_id, error_type="business")
                    _node_status = "error"
            except (FileNotFoundError, ImportError, TypeError, ValueError, MemoryError) as e:
                _last_exception = e
                error_msg = f"节点 {node.type}({node_id}) 系统错误: {e}"
                print(f"[新引擎] {error_msg}")
                ctx.log_error(error_msg, node_id=node_id, error_type="system")
                _node_status = "error"
                break
            except Exception as e:
                _last_exception = e
                if _attempt < _retry_count:
                    print(f"[新引擎] 节点 {node.type}({node_id}) 执行异常(第{_attempt+1}次)，{_retry_delay*1000:.0f}ms后重试: {e}")
                    if _retry_delay > 0:
                        time.sleep(_retry_delay)
                    continue
                else:
                    error_msg = f"节点 {node.type}({node_id}) 执行异常重试{_retry_count}次后仍失败: {e}"
                    print(f"[新引擎] {error_msg}")
                    ctx.log_error(error_msg, node_id=node_id, error_type="runtime")
                    _node_status = "error"

        if _log_enabled:
            if _done_container[0] == 0:
                _done_container[0] = time.perf_counter_ns()
            ctx.node_logger.record(str(node_id), node.type, _log_start_ns, _done_container[0], _node_status)

        if _last_exception is not None:
            fail_port = "fail" if _has_output_port(node, "fail") else "next"
            _execute_flow(node_id, fail_port, ctx)
    finally:
        if _original_params is not None:
            node.params = _original_params

    goto_target = branch_ctx._goto_target if (branch_ctx and branch_ctx._goto_target) else ctx._goto_target
    return goto_target


def _run_node_frame(frame: "_NodeFrame", ctx: ExecContext) -> bool:
    """驱动循环内的单帧处理。返回 True 表示发生了 goto 重启（护栏计数用）。"""
    node_id = frame.node_id
    if frame.phase != "run":
        branch_ctx = ctx._get_current_branch_ctx()
        executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes
        with ctx._data_lock:
            if node_id in executed_set:
                return False
        if frame.phase == "init" and node_id in ctx.breakpoints:
            # 断点只在首次进入时命中；goto 原地重启（restart 相位）不重查
            ctx._breakpoint_hit_node = node_id
            ctx.pause_event.set()
            if branch_ctx:
                branch_ctx.pause_event.set()
        # 数据输入展开：源逆序压栈 + 自身以 run 相位重压。求值顺序与旧实现一致：
        # src1 子树 → src2 子树 → … → 消费者 handler（LIFO + 逆序压栈）。
        # 源帧一律 "init"（旧实现里它们也走完整 _execute_node，含断点检查）。
        pending = _pending_data_sources(node_id, ctx)
        if pending:
            if frame.data_depth >= _DATA_RECURSION_LIMIT:
                ctx.log_error(f"数据依赖递归深度超限(节点 {node_id}，可能存在无限环路)",
                              node_id=node_id, error_type="runtime")
            else:
                stack = _dispatch_stack()
                stack.append(_NodeFrame(node_id, "run", 0))
                for src in reversed(pending):
                    stack.append(_NodeFrame(src, "init", frame.data_depth + 1))
                return False

    goto_target = _run_handler_phase(node_id, ctx)
    if goto_target:
        _restart_from_goto(goto_target, ctx)
        return True
    return False


def _execute_node_inline(node_id: str, ctx: ExecContext):
    """同步单节点执行：保持旧 _execute_node 的完整语义（数据依赖递归就绪 +
    handler + goto 原地重启循环）。flow 子节点入栈，由 _drive_until_mark 收尾。

    只被 _execute_node 同步入口使用（preset 子脚本 / 条件源重算）。
    """
    branch_ctx = ctx._get_current_branch_ctx()
    executed_set = branch_ctx._executed_nodes if branch_ctx else ctx._executed_nodes

    with ctx._data_lock:
        if node_id in executed_set:
            return

    current_id = node_id

    if current_id in ctx.breakpoints:
        ctx._breakpoint_hit_node = current_id
        ctx.pause_event.set()
        if branch_ctx:
            branch_ctx.pause_event.set()

    _saved_depth = ctx._data_recursion_depth
    ctx._data_recursion_depth = 0
    _ensure_data_inputs(current_id, ctx)
    ctx._data_recursion_depth = _saved_depth
    if ctx.stop_event.is_set():
        return

    for _ in range(_MAX_GOTO_ITERATIONS):
        goto_target = _run_handler_phase(current_id, ctx)
        if not goto_target:
            return
        if goto_target == node_id or goto_target == current_id:
            # 本帧即为跳转目标：原地重启，语义与旧实现一致
            _reset_goto_region(goto_target, ctx)
            _ensure_data_inputs(goto_target, ctx)
            current_id = goto_target
            continue
        # 目标在更外层或不在当前栈上：旧实现抛 _GotoSignal 解栈；
        # 现在压重启帧，由同步入口的收尾驱动处理（_drive_until_mark）
        _restart_from_goto(goto_target, ctx)
        return

    print("[新引擎] 警告: goto 循环超过最大迭代次数")


def _execute_node(node_id: str, ctx: ExecContext):
    """同步单节点执行入口（外部调用方使用，整体语义与旧 _execute_node 一致）。

    使用方：
      - preset._handle_preset_sub_script：全新 sub_ctx 驱动整个子图，
        要求返回时子图已跑完；
      - control_common._re_execute_condition_sources：重算条件源，
        要求返回时 check_results 已刷新。
    M6 起 flow 推进改为入栈，故入口结束后把「本次调用压入的帧」驱动到底
    （_drive_until_mark 只消化 mark 以上的帧，不会波及外层流程）。
    """
    mark = len(_dispatch_stack())
    _execute_node_inline(node_id, ctx)
    _drive_until_mark(ctx, mark)


def execute_graph(graph: ExecGraph, stop_event: threading.Event, breakpoints: set = None, log_enabled: bool = False):
    from automation.handlers import register_all_handlers
    register_all_handlers()

    from automation.handlers.control import _clear_script_cache
    _clear_script_cache()

    ctx = ExecContext(graph, stop_event)
    graph._exec_ctx = ctx

    profile_name = graph.settings.get("execution_profile", "standard")
    profile = PROFILE_PRESETS.get(profile_name, PROFILE_PRESETS["standard"])
    ctx._profile = profile

    ctx.node_retry_count = graph.settings.get("node_retry_count", 3)
    ctx.node_retry_delay_ms = graph.settings.get("node_retry_delay_ms", 500)
    ctx.click_press_ms = graph.settings.get("click_press_ms", 1)

    if breakpoints:
        ctx.breakpoints = set(str(b) for b in breakpoints)

    if log_enabled:
        ctx.node_logger.enable()

    if profile.get("interception_kb") or profile.get("interception_mouse"):
        # 全局参数优先级高于执行档案: 总开关关闭时, 无论 profile 如何, 都不使用 Interception
        # 总开关 AND 键盘/鼠标分开关 AND profile 设置, 三者同时为真才启用
        try:
            _old_eng = _get_old_engine()
            g_use_ic = bool(getattr(_old_eng, "USE_INTERCEPTION", True))
            g_use_ic_kb = g_use_ic and bool(getattr(_old_eng, "USE_INTERCEPTION_KEYBOARD", True))
            g_use_ic_mouse = g_use_ic and bool(getattr(_old_eng, "USE_INTERCEPTION_MOUSE", True))
        except Exception as _e:
            print(f"[新引擎] 读取旧引擎 Interception 全局参数失败, 仅按 profile 决策: {_e}")
            g_use_ic = True
            g_use_ic_kb = True
            g_use_ic_mouse = True

        use_kb = bool(profile.get("interception_kb", False)) and g_use_ic_kb
        use_mouse = bool(profile.get("interception_mouse", False)) and g_use_ic_mouse

        if not g_use_ic:
            print("[新引擎] Interception 总开关已关闭, 键鼠均使用 SendInput")

        if use_kb or use_mouse:
            try:
                ctx.interception_session = InterceptionSession(
                    use_keyboard=use_kb,
                    use_mouse=use_mouse,
                )
            except Exception as e:
                print(f"[新引擎] InterceptionSession 初始化失败，回退 SendInput: {e}")
                ctx.interception_session = None

    if not graph.entry_node_id:
        print("[新引擎] 错误：未找到入口节点")
        return

    _predefine_const_nodes(graph, ctx)

    start_node = graph.nodes.get(graph.entry_node_id) if graph.entry_node_id else None
    start_params = start_node.params if start_node else {}

    _should_boost = start_params.get("boost_priority", profile.get("boost_priority", True))
    if _should_boost:
        try:
            boost_process_priority()
            boost_thread_priority()
            print("[新引擎] 进程/线程优先级已提升")
        except Exception as e:
            print(f"[新引擎] 优先级提升失败: {e}")

    _should_affinity = start_params.get("affinity_enabled", profile.get("affinity", False))
    _affinity_core = start_params.get("affinity_core", -1)

    if _should_affinity:
        import os as _os
        try:
            total_cores = _os.cpu_count() or 4
        except Exception:
            total_cores = 4

        if _affinity_core < 0 or _affinity_core >= total_cores:
            _affinity_core = total_cores - 1

        try:
            set_thread_affinity(_affinity_core)
            with ctx._data_lock:
                ctx._affinity_tracker["main"] = _affinity_core
            print(f"[新引擎] 主执行线程已绑定到核心 {_affinity_core}")
        except Exception as e:
            print(f"[新引擎] 主线程绑核失败: {e}")

    _ocr_preload_needed = False
    _ocr_affinity_core_collect = -1
    for nid, node in graph.nodes.items():
        if node.type in ("detection/check_ocr", "monitor/monitor_ocr"):
            if node.params.get("ocr_preload", True):
                _ocr_preload_needed = True
            core_val = node.params.get("ocr_affinity_core", -1)
            if isinstance(core_val, (int, float)) and int(core_val) >= 0:
                _ocr_affinity_core_collect = int(core_val)

    if _ocr_preload_needed:
        try:
            from automation.detection.ocr import OCREngine
            engine = OCREngine()
            engine._get_rapidocr()
            with ctx._data_lock:
                ctx._ocr_engine = engine
            if _should_affinity and _ocr_affinity_core_collect >= 0:
                ctx._ocr_affinity_core = _ocr_affinity_core_collect
                ctx._affinity_tracker["ocr"] = _ocr_affinity_core_collect
            else:
                ctx._ocr_affinity_core = -1
            print("[新引擎] OCR 引擎已预加载")
        except Exception as e:
            print(f"[新引擎] OCR 预加载失败: {e}")

    if ctx.node_logger._enabled:
        ctx.node_logger.start_run()

    try:
        _drive_with_goto_trampoline(graph.entry_node_id, ctx)
    finally:
        if ctx.node_logger._enabled and not ctx.node_logger._continuous:
            ctx.node_logger.end_run()
        try:
            clear_thread_affinity()
        except Exception:
            pass
        release_all_modifiers()
        ctx.task_pool.stop_all()
        ctx.stop_event.set()
        for bid, bctx in ctx._branches.items():
            bctx.stop_event.set()
            if bctx.thread and bctx.thread.is_alive():
                bctx.thread.join(timeout=3.0)
        if ctx._capture_manager is not None:
            ctx._capture_manager.stop_all()
