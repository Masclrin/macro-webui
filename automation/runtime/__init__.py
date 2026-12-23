# -*- coding: utf-8 -*-
"""执行引擎运行时（2026-10-13 从 automation/engine.py 按 §2.5 拆出）。

拆分方案：`docs/规划/上帝文件拆分方案.md` §2.5 / §2.10
（M6 递归派发改迭代先行完成，本拆分才是纯搬运）。
本包内没有任何模块使用 `dirname(__file__)` 做定位，提升层级不影响行为；
`automation.engine` 保留为门面（重导出），全部导入方零改动。

模块依赖方向（无环）::

    logging ─┬─ values ─────────────┐
             ├─ context ─┬─ node_support ─┬─ plugin_node ─┐
             │           └─ branch_utils  │               ├─ scheduler
             └─ flow_graph ──────────────-┘               │
    input_sim（独立叶子）────────────────────────────────--┘
"""
