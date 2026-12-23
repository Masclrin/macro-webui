# -*- coding: utf-8 -*-
"""统一日志闸门（零第三方依赖，可被任何模块安全导入）。

背景（2026-10-19）
------------------
引擎的热路径（按键触发 → 加载宏 → 编译 → 执行）原本每一轮都会 print 好几行
`[宏加载] ...` / `[宏触发] ...` / `[宏执行] 开始执行 ...`。因为 `TeeStream`
会把 stdout 同时写进"Python 终端"和"WebUI 控制台"，高频按键时两处都会被刷屏，
真正有用的错误反而被埋掉。

这里给"过程性日志"一个开关：

    MACRO_LOG_VERBOSE=1    # 打开：恢复逐条过程日志（排查问题时用）
    未设置 / 0             # 关闭（默认）：只留一次性启动信息、用户动作结果与错误

用法::

    from core.log import vlog
    vlog("[宏加载] ...")        # 只有 verbose 才输出

⚠️ 本模块**只读环境变量**，不依赖任何配置系统，避免拖累被测模块的导入链。
"""

from __future__ import annotations

import os

_TRUE_WORDS = {"1", "true", "yes", "on", "y"}

_verbose_cache: bool | None = None


def verbose_enabled() -> bool:
    """是否输出过程性日志（环境变量 MACRO_LOG_VERBOSE 控制，进程内缓存一次）。"""
    global _verbose_cache
    if _verbose_cache is None:
        raw = str(os.environ.get("MACRO_LOG_VERBOSE", "")).strip().lower()
        _verbose_cache = raw in _TRUE_WORDS
    return _verbose_cache


def vlog(*args, **kwargs) -> None:
    """过程性日志：默认不打印，MACRO_LOG_VERBOSE=1 时才打印。"""
    if verbose_enabled():
        print(*args, **kwargs)
