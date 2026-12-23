"""自动化引擎测试包。

运行方式（在仓库根目录执行）：
    python -m automation.tests.test_control_nodes
    python -m automation.tests.test_engine_realtime
    python -m automation.tests.test_compiler
    python -m automation.tests.test_handlers
    python -m automation.tests.test_lenient_macro_json
    python -m automation.tests.test_ext_and_raw_rows

注意：本文件只做包标记，**不要在这里写测试代码**。
历史上这里曾误放了一份 test_compiler.py 的完整副本（300 行，逐字节相同），
导致测试代码重复且极易漂移，已于 2026-10-10 清理。
"""
