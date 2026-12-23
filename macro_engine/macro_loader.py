# -*- coding: utf-8 -*-
"""宏文件加载 —— 注释剥离、路径解析、递归 import 展开、延时字段解析。

从 `宏执行框架3.2.py` 原 969–1088 行**原样搬运**（2026-10-11），行为不变。

本模块**不读任何"用户可调参数"常量**（只用 os / lenient_json），
因此自持一份 `_loads_lenient` 即可，无需像 rtss.py 那样注入活配置。
若日后新增读取执行器模块级开关的逻辑，请改走"注入活引用"（见
docs/规划/上帝文件拆分方案.md §2.2 切片 1 的结论）。
"""

import copy
import json
import os
import re
import sys

# 注释/字符串剥离正则（从 `宏执行框架3.2.py` 模块级原样搬入，
# 供 remove_comments 使用；lenient_json 不可用时的兜底解析路径依赖它）
_COMMENT_PATTERN = re.compile(r'//.*?$|/\*.*?\*/|\'(?:\\.|[^\\\'])*\'|"(?:\\.|[^\\"])*"', re.DOTALL | re.MULTILINE)

# 与执行器一致的自举：保证以任意方式加载本模块时都能 import lenient_json
_THIS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
try:
    from lenient_json import loads_lenient as _loads_lenient
except Exception:  # noqa: BLE001 - 极端情况下退回标准解析，绝不阻断启动
    _loads_lenient = None

# 测试点切片：**在 import 展开之前**按本文件自己的顶层行套用（见 load_macro_recursive）。
# 用 try 包住：拿不到也不阻断宏加载（只是退化为"不按测试点切片"）。
try:
    from macro_engine.testpoint_apply import apply_testpoints_to_script as _apply_testpoints
except Exception:  # noqa: BLE001
    try:
        from .testpoint_apply import apply_testpoints_to_script as _apply_testpoints  # type: ignore
    except Exception:  # noqa: BLE001
        _apply_testpoints = None

# 过程性日志闸门（默认安静；MACRO_LOG_VERBOSE=1 时才逐条打印）
# 本模块要能在 sys.path 不完整时独立导入，故保留一个纯 os 的兜底实现。
try:
    from core.log import vlog
except Exception:  # noqa: BLE001
    def vlog(*args, **kwargs):  # type: ignore[misc]
        if str(os.environ.get("MACRO_LOG_VERBOSE", "")).strip().lower() in ("1", "true", "yes", "on"):
            print(*args, **kwargs)


# ==================== 以下为原样搬运的代码 ====================

def remove_comments(json_str):
    """移除JSON中的注释"""
    def replacer(match):
        s = match.group(0)
        return " " if s.startswith("/") else s
    return _COMMENT_PATTERN.sub(replacer, json_str)


def resolve_macro_file_path(path_hint, base_dir):
    """解析宏文件路径：支持当前目录、项目根目录与宏目录。"""
    if os.path.isabs(path_hint):
        return path_hint

    # ⚠️ 项目根 = macro_engine/ 的上一级（等价于本函数原先所在位置）。
    # 原先本函数住在仓库根的 `宏执行框架3.2.py`，`__file__` 的目录就是仓库根；
    # 迁入 `macro_engine/` 后若仍用 dirname(__file__)，搜索路径会丢掉
    # 「仓库根」与「仓库根/宏」两项。后果不是报错，而是**静默失败**：
    # 只要进程工作目录不是仓库根，所有相对路径的宏都解析不到 →
    # 按键绑定后表现为 `[standby] xxx 无可执行事件, 跳过`。
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    search_roots = (
        base_dir, os.getcwd(), os.path.join(os.getcwd(), "宏"),
        project_root, os.path.join(project_root, "宏"),
    )

    for root in search_roots:
        candidate = os.path.abspath(os.path.join(root, path_hint))
        if os.path.exists(candidate):
            return candidate

    return os.path.abspath(os.path.join(base_dir, path_hint))


def _record_testpoint_info(tp_report, filename, info):
    """把某个文件的测试点切片结果记进 tp_report（顶层文件的信息优先保留）。"""
    if tp_report is None or not info or not info.get("used"):
        return
    files = tp_report.setdefault("files", [])
    if filename not in files:
        files.append(filename)
    if not tp_report.get("used"):
        tp_report["used"] = True
        for k in ("lines", "display", "total", "executed"):
            if k in info:
                tp_report[k] = info[k]


def load_macro_recursive(filepath, visited_files=None, apply_tp=True, tp_report=None,
                         expand_cache=None):
    """递归加载宏文件（支持 import 和 loop）。

    **测试点在这里、且只在 import 展开之前套用**（2026-10-11 改造）：
      · 测试点按"本文件顶层行"保存，先切片再展开，行号才对得上
        （以前的顺序是"先展开再切片"，宏里一带 import 就切错段）；
      · 每个文件只按**自己的**测试点切片 → 父子宏**各自独立配对**，
        子宏落单的奇数测试点只执行到**子宏**末尾，不会与父宏测试点凑成一对。

    **同一顶层加载内，同一文件只解析/展开一次**（2026-10-12 改造）：
      子宏被 import 多次时，第二次起复用首次结果（`expand_cache`），
      不再重复「读盘 + JSON 解析 + 递归展开」。展开**次数**不变（该插几次还插几次），
      变的只是"重复解析"这部分开销。
      · 缓存按**绝对路径**取键，命中时返回**深拷贝**，避免多个展开点共享同一批
        可变对象（否则改动其中一处会污染另一处）；
      · 缓存只在单次顶层加载内有效（`load_macro_from_file` 每次新建一份），
        保证 F4 重载 / 按键重载都能读到磁盘上的最新内容。

    apply_tp    : 是否套用测试点（默认 True；试运行/按键触发都应保持 True）
    tp_report   : 可选 dict，回传 {"used","lines","display","total","executed","files"}
    expand_cache: 可选 dict（绝对路径 -> (已展开脚本, 测试点信息)）；由顶层调用方提供
    """
    if visited_files is None:
        visited_files = set()
    if expand_cache is None:
        expand_cache = {}

    abs_path = resolve_macro_file_path(filepath, os.getcwd())
    if abs_path in visited_files:
        print(f"[警告] 检测到宏文件循环引用，跳过：{filepath}")
        return []

    # 命中缓存：同一文件在本轮加载里已解析过 → 只补记测试点信息，直接复用（深拷贝）
    cached = expand_cache.get(abs_path)
    if cached is not None:
        cached_script, cached_tp = cached
        _record_testpoint_info(tp_report, os.path.basename(abs_path), cached_tp)
        vlog(f"[宏加载] 复用已解析子宏（缓存命中）：{abs_path}")
        return copy.deepcopy(cached_script)

    if not os.path.exists(abs_path):
        print(f"[错误] 宏文件不存在：{filepath}")
        return []

    visited_files.add(abs_path)
    base_dir = os.path.dirname(abs_path)
    final_script = []
    _tp_info = {}

    try:
        with open(abs_path, "r", encoding="utf-8") as f:
            raw_content = f.read()
        # 容忍用户手工编辑产生的"多余/缺失逗号"与注释：
        # 标准 json.loads 对结尾多一个逗号、或两条动作之间漏写逗号都会整份报错。
        if _loads_lenient is not None:
            macro_data = _loads_lenient(raw_content)
        else:
            clean_content = remove_comments(raw_content)
            macro_data = json.loads(clean_content)
        if not isinstance(macro_data, list):
            print(f"[错误] 宏文件顶层必须是数组（{filepath}）")
            return final_script

        # ★ 关键顺序：先在**本文件自己的原始行**上套用测试点，再展开 import。
        if apply_tp and _apply_testpoints is not None:
            macro_data, _tp_info = _apply_testpoints(macro_data, abs_path)
            _record_testpoint_info(tp_report, os.path.basename(abs_path), _tp_info)

        # ── 容器动作（loop / pack）内部的 import 也要递归展开 ──
        # pack（动作包）与 loop 结构同形：["pack", "名称", [子动作...]]，
        # 执行语义 = 顺序执行一次；这里只需把块内的 import 展开、容器递归处理。
        def process_block(block):
            processed = []
            for sub_item in block:
                if isinstance(sub_item, list):
                    if len(sub_item) >= 2 and sub_item[0] == "import":
                        sub_file = resolve_macro_file_path(sub_item[1], base_dir)
                        vlog(f"[宏加载] 导入子宏：{sub_file}")
                        processed.extend(load_macro_recursive(sub_file, visited_files,
                                                              apply_tp=apply_tp, tp_report=tp_report,
                                                              expand_cache=expand_cache))
                    elif len(sub_item) >= 3 and sub_item[0] in ("loop", "pack") and isinstance(sub_item[2], list):
                        sub_item[2] = process_block(sub_item[2])
                        processed.append(sub_item)
                    else:
                        processed.append(sub_item)
                else:
                    processed.append(sub_item)
            return processed

        for item in macro_data:
            if isinstance(item, list):
                if len(item) >= 2 and item[0] == "import":
                    sub_file = resolve_macro_file_path(item[1], base_dir)
                    vlog(f"[宏加载] 导入子宏：{sub_file}")
                    final_script.extend(load_macro_recursive(sub_file, visited_files,
                                                             apply_tp=apply_tp, tp_report=tp_report,
                                                             expand_cache=expand_cache))
                elif len(item) >= 3 and item[0] in ("loop", "pack") and isinstance(item[2], list):
                    item[2] = process_block(item[2])
                    final_script.append(item)
                else:
                    final_script.append(item)
            else:
                final_script.append(item)

    except json.JSONDecodeError as e:
        print(f"[错误] 宏文件JSON格式错误（{filepath}）：{e}")
    except Exception as e:
        print(f"[错误] 加载宏文件失败（{filepath}）：{e}")
    finally:
        visited_files.discard(abs_path)

    # 存"母本"进缓存；对外的返回值统一走深拷贝，保证母本不被任何展开点改写。
    expand_cache[abs_path] = (final_script, _tp_info)
    return copy.deepcopy(final_script)


def load_macro_from_file(filepath, apply_tp=True, tp_report=None, loaded_files=None):
    """加载宏文件入口。

    apply_tp / tp_report 同 load_macro_recursive：测试点在本函数链条内、
    import 展开之前按文件套用（调用方**不要**再对返回结果二次切片）。

    ``loaded_files``：可选 list，回填**本次加载实际读过的所有文件**（绝对路径，
    含递归 import 的子宏）。执行器用它给预编译缓存做"源文件签名"，
    从而在宏文件 / 测试点伴生文件变化后自动判定缓存过期（见 ``宏执行框架3.2.py``
    的 ``_macro_source_signature``）。不传则忽略，行为与旧版完全一致。
    """
    vlog(f"[宏加载] 开始加载宏文件：{filepath}")
    # 每次顶层加载都新建一份解析缓存：同一文件在本轮只解析一次，
    # 但跨次加载（F4 / 按键重载）绝不复用旧内容，保证拿到磁盘最新数据。
    expand_cache = {}
    macro_script = load_macro_recursive(filepath, apply_tp=apply_tp, tp_report=tp_report,
                                        expand_cache=expand_cache)
    if isinstance(loaded_files, list):
        for abs_path in expand_cache.keys():
            if abs_path not in loaded_files:
                loaded_files.append(abs_path)
    vlog(f"[宏加载] 加载完成，总指令数：{len(macro_script)}")
    return macro_script


def _parse_delay_field(raw):
    """解析宏延迟字段。
    - int/float          → ms 延迟，返回正秒数
    - str "Nf" / "nF"   → N 帧延迟，返回 -N（负值编码帧数，由执行层解释）
    """
    if isinstance(raw, str):
        s = raw.strip()
        if s.lower().endswith('f'):
            try:
                n = int(s[:-1])
                return float(-max(0, n))
            except ValueError:
                pass
    return max(0.0, float(raw) / 1000.0)

