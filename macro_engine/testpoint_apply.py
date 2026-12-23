# -*- coding: utf-8 -*-
"""测试点（断点）执行切片。

来源：`宏执行框架3.2.py` 原 2899-2978 行搬运（2026-10-11），
**2026-10-11 晚按"测试点绑定动作"改造**（见下）。

# 执行器在真正加载宏动作**之前**先读测试点伴生文件（.<stem>.macrotest.json，
# 由宏编辑器"试运行"维护），有测试点则只执行规定动作段，无则原样全量执行。
#
# ⚠️ 两个关键语义（2026-10-11 修）：
#
# 1) **切片对象必须是"本文件自己的顶层行"**，不能是 import 展开后的动作列表。
#    测试点存的是本文件顶层行的下标/动作锚点；以前的实现是
#    `load_macro_from_file()`（已展开 import）之后再切片，导致
#    下载入的行号与存的行号错位 —— 宏里一带 import 就切错段。
#    现在改为**在 macro_loader 里、每个文件读出来之后立刻切**，切完再展开 import。
#
# 2) **父子宏各自独立配对**。每个文件只按**自己的**测试点切片，
#    因此子宏落单的奇数测试点只会"执行到子宏末尾"，
#    不会跑去和父宏的测试点凑成一对（那是错误匹配）。
#
# 性能：按键触发路径是高频调用，故用 (路径, mtime, size) 做缓存。
#
# 依赖：只用 threading + 局部 import（os / macro_io.testpoints），
# 不读任何"用户可调参数"常量，因此无需活配置注入。
"""

import threading

# ==================== 以下为搬运 + 按锚点改造的代码 ====================

_TESTPOINT_CACHE = {}
_TESTPOINT_CACHE_LOCK = threading.Lock()


def _load_engine_testpoints(filepath, rows):
    """解析**本文件自己的**测试点 → 当前 ``rows`` 的行下标（0 基，升序）。

    v2 伴生文件按**动作指纹**定位：宏被插行 / 删行 / 动作挪位后，
    只要该动作内容还在，测试点仍指回原动作（而不是傻跟着旧行号）。

    读不到返回 []。带缓存，且 **缓存 key 同时含宏文件与测试点伴生文件的
    (mtime, size)** —— 只盯宏文件是不够的：在编辑器里改测试点并不会动宏文件，
    那样按键触发会一直用旧测试点（改了没反应）。
    """
    try:
        import os as _os
        try:
            st = _os.stat(filepath)
            macro_sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            macro_sig = (0, 0)

        try:
            from macro_io import testpoints as _tpmod
            tp_path = _tpmod.testpoint_path_for(filepath)
            try:
                st_tp = _os.stat(tp_path)
                tp_sig = (st_tp.st_mtime_ns, st_tp.st_size)
            except OSError:
                tp_sig = (0, 0)
        except Exception:  # noqa: BLE001
            _tpmod = None
            tp_sig = (0, 0)

        cache_key_path = _os.path.abspath(filepath)
        sig = macro_sig + tp_sig
        with _TESTPOINT_CACHE_LOCK:
            hit = _TESTPOINT_CACHE.get(cache_key_path)
            if hit is not None and hit[0] == sig:
                return hit[1]

        lines = []
        if _tpmod is not None:
            try:
                lines = _tpmod.resolve_lines(filepath, rows)
            except Exception:  # noqa: BLE001 - 读不到视为无测试点
                lines = []

        with _TESTPOINT_CACHE_LOCK:
            _TESTPOINT_CACHE[cache_key_path] = (sig, lines)
        return lines
    except Exception:  # noqa: BLE001
        return []


def apply_testpoints_to_script(rows, filepath):
    """按测试点把**本文件自己的顶层行**切成"只跑必要段"的结果。

    **两两配对**：第 1 个是起点、第 2 个是终点……成对区间**两端都执行**，
    两对之间的中间部分被跳过。例：测试点 5,19,40 → 执行 5~19 + 40~末尾（跳过 20~39）。

    ⚠️ ``rows`` 必须是**该宏文件自己的顶层行**（**不要**先展开 import）：
      · 测试点按本文件的行空间保存，拿展开后的动作列表来切会整体错位；
      · 父子宏各用各的行空间，配对才不会串档（子宏落单的起点只到**子宏**末尾）。

    返回 (rows_out, info)：
      info = {"used": bool, "lines": [...1基...], "display": "5~19 + 40~末尾（跳过 20~39）", "total": n}
    无测试点时原样返回并 used=False。
    """
    n = len(rows or [])
    bps = _load_engine_testpoints(filepath, rows)
    if not bps or n <= 0:
        return rows, {"used": False, "lines": [], "display": "全部", "total": n}

    try:
        from macro_io import testpoints as _tpmod
        segs = _tpmod.build_segments(bps, total=n)
    except Exception:  # noqa: BLE001
        segs = []
    if not segs:
        return rows, {"used": False, "lines": [], "display": "全部", "total": n}

    sliced = []
    for start, end in segs:
        # build_segments 返回**闭区间** → 切片需 +1
        stop = n if end is None else min(end + 1, n)
        sliced.extend(rows[start:stop])

    try:
        from macro_io import testpoints as _tpmod
        display = _tpmod.format_segments_display(segs)
    except Exception:  # noqa: BLE001
        display = "测试点分段"

    # 每次按键触发都会走到这里 → 过程性日志，默认安静（MACRO_LOG_VERBOSE=1 可开）
    try:
        from core.log import vlog
    except Exception:  # noqa: BLE001
        vlog = lambda *a, **k: None  # noqa: E731
    vlog(f"[测试点] 检测到测试点 {[b + 1 for b in bps]}（共 {n} 段）→ 仅运行必要的测试部分：{display}"
         f"（{len(sliced)}/{n} 步）")
    return sliced, {
        "used": True,
        "lines": [b + 1 for b in bps],
        "display": display,
        "total": n,
        "executed": len(sliced),
    }
