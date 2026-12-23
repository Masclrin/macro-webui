# -*- coding: utf-8 -*-
"""检测节点的共享叶子工具：目标颜色解析、共享帧缓存失效。

从 `automation/handlers/detection.py` **原样搬运**（2026-10-11），行为不变。
"""

import re

from automation.engine import ExecContext


def _parse_target_color(target_hex):
    if not target_hex or not isinstance(target_hex, str):
        return None
    m = re.match(r'^#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})$', target_hex.strip())
    if not m:
        return None
    r = int(m.group(1), 16)
    g = int(m.group(2), 16)
    b = int(m.group(3), 16)
    return (b, g, r)
def _invalidate_frame(ctx: ExecContext):
    """在"持续等待/轮询检测"的每一轮强制失效共享帧缓存。

    共享帧缓存的本意是：**同一次流程遍历里**的多个检测节点复用一次截图
    （它们看到的是同一瞬间的画面，安全且省 CPU）。

    但一个开了"持续等待"的检测节点，其内部 while 轮询在逻辑上是**不同瞬间**：
    它必须能看到战斗画面的实时变化。若轮询间隔(默认 16ms)小于帧缓存 TTL，
    轮询就会连续命中同一帧，"实时检测"退化成"盯着旧画面"，从而漏掉快速跃迁
    的血条/技能 CD 等状态。所以轮询每轮都显式作废缓存，强制抓新帧。
    """
    try:
        with ctx._data_lock:
            cm = getattr(ctx, "_capture_manager", None)
    except Exception:
        cm = getattr(ctx, "_capture_manager", None)
    if cm is not None:
        try:
            cm.invalidate_frame_cache()
        except Exception:
            pass
