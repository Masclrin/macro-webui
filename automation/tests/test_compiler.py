import unittest
import threading
import time
from automation.compiler import parse_graph, ExecGraph, ExecNode
from automation.engine import ExecContext, TaskPool, _resolve_value


class TestCompilerParseGraph(unittest.TestCase):

    def test_empty_graph(self):
        graph = parse_graph({"graph": {"nodes": [], "connections": []}})
        self.assertIsNone(graph.entry_node_id)
        self.assertEqual(len(graph.nodes), 0)
        # 设计：图必须显式包含 flow/start，空图应报错而不是静默兜底取第一个节点。
        # monitor_entry_ids 已随"监视器不再自动收集为入口"的设计移除，
        # 见下方 test_monitor_nodes_no_longer_auto_collected。
        self.assertTrue(any("缺少开始节点" in e for e in graph.errors), graph.errors)

    def test_start_node_as_entry(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "action/wait", "params": {"duration": 100}, "position": {"x": 200, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "next"}, "to": {"node": "2", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertEqual(graph.entry_node_id, "1")
        self.assertEqual(len(graph.errors), 0)

    def test_multiple_start_nodes_error(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 200}},
                ],
                "connections": [],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("2 个开始节点" in e for e in graph.errors))
        self.assertIsNone(graph.entry_node_id)

    def test_end_node_flow_output_error(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "flow/end", "params": {}, "position": {"x": 200, "y": 0}},
                    {"id": "3", "type": "action/wait", "params": {"duration": 100}, "position": {"x": 400, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "next"}, "to": {"node": "2", "port": "in"}, "type": "flow"},
                    {"from": {"node": "2", "port": "next"}, "to": {"node": "3", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("结束节点" in e and "流程输出" in e for e in graph.errors))

    def test_no_start_node_is_error(self):
        """设计变更：不再"兜底选第一个节点"当入口。

        依据 docs/说明/使用说明书.md「开始节点：每个自动化有且只有一个，是执行的起点」
        与 docs/设计/设计标准/06-前端编辑器规范.md「新建自动化脚本时，画布自动包含一个
        flow/start 节点」。因此缺开始节点属**错误**，入口保持为 None。
        旧测试名为 test_fallback_entry_without_start_node，断言"兜底取 id=1 并给 warning"，
        与现行设计冲突，已于 2026-10-10 按文档更新。
        """
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "action/wait", "params": {"duration": 100}, "position": {"x": 0, "y": 0}},
                ],
                "connections": [],
            }
        }
        graph = parse_graph(data)
        self.assertIsNone(graph.entry_node_id)
        self.assertTrue(any("缺少开始节点" in e for e in graph.errors), graph.errors)

    def test_pure_data_node_not_as_entry(self):
        """纯数据节点永远不能成为入口 —— 入口只能来自 flow/start。"""
        # 场景一：图里只有纯数据节点 + 动作节点，没有 start
        #          → 不兜底、报错、入口为空（旧行为会把 "2" 当入口）
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "utility/const_number", "params": {"value": 42}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "action/wait", "params": {"duration": 100}, "position": {"x": 200, "y": 0}},
                ],
                "connections": [],
            }
        }
        graph = parse_graph(data)
        self.assertIsNone(graph.entry_node_id)

        # 场景二：存在 start 时，入口必须是 start，而不是编号靠前的纯数据节点
        data_with_start = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "utility/const_number", "params": {"value": 42}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 200}},
                    {"id": "3", "type": "action/wait", "params": {"duration": 100}, "position": {"x": 200, "y": 200}},
                ],
                "connections": [
                    {"from": {"node": "2", "port": "next"}, "to": {"node": "3", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph_with_start = parse_graph(data_with_start)
        self.assertEqual(graph_with_start.entry_node_id, "2")

    def test_monitor_nodes_no_longer_auto_collected(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "monitor/monitor_color", "params": {}, "position": {"x": 200, "y": 0}},
                    {"id": "3", "type": "monitor/monitor_timer", "params": {}, "position": {"x": 200, "y": 200}},
                ],
                "connections": [],
            }
        }
        graph = parse_graph(data)
        self.assertFalse(hasattr(graph, 'monitor_entry_ids'))

    def test_goto_target_validation(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "control/goto", "params": {"target_node_id": "999"}, "position": {"x": 200, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "next"}, "to": {"node": "2", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("不存在" in e for e in graph.errors))

    def test_goto_to_start_node_error(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "control/goto", "params": {"target_node_id": "1"}, "position": {"x": 200, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "next"}, "to": {"node": "2", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("开始节点" in e for e in graph.errors))

    def test_goto_in_monitor_warning(self):
        """监视器触发分支里的跳转：由 errors 降级为 warnings。

        当前实现见 automation/compiler.py::_check_goto_in_flow —— 它把
        "监视器中跳转可能导致未定义行为" 追加到 graph.warnings；
        属提示而非硬错误，不阻止运行。旧测试断言它在 errors 中，已按实现更新。
        """
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "monitor/monitor_timer", "params": {}, "position": {"x": 200, "y": 0}},
                    {"id": "3", "type": "control/goto", "params": {"target_node_id": "1"}, "position": {"x": 400, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "2", "port": "trigger"}, "to": {"node": "3", "port": "in"}, "type": "flow"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("监视器" in w and "跳转" in w for w in graph.warnings), graph.warnings)

    def test_loop_while_external_cond_warning(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "flow/start", "params": {}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "detection/check_color", "params": {}, "position": {"x": 200, "y": 0}},
                    {"id": "3", "type": "control/loop_while", "params": {}, "position": {"x": 400, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "next"}, "to": {"node": "3", "port": "in"}, "type": "flow"},
                    {"from": {"node": "2", "port": "result"}, "to": {"node": "3", "port": "cond"}, "type": "data"},
                ],
            }
        }
        graph = parse_graph(data)
        self.assertTrue(any("循环体外部" in w for w in graph.warnings))

    def test_data_inputs_parsed(self):
        data = {
            "graph": {
                "nodes": [
                    {"id": "1", "type": "utility/const_number", "params": {"value": 10}, "position": {"x": 0, "y": 0}},
                    {"id": "2", "type": "control/if_else", "params": {}, "position": {"x": 200, "y": 0}},
                ],
                "connections": [
                    {"from": {"node": "1", "port": "value"}, "to": {"node": "2", "port": "cond"}, "type": "data"},
                ],
            }
        }
        graph = parse_graph(data)
        cond_inputs = graph.nodes["2"].get_data_inputs("cond")
        self.assertEqual(len(cond_inputs), 1)
        self.assertEqual(cond_inputs[0]["source_node_id"], "1")
        self.assertEqual(cond_inputs[0]["source_port"], "value")


class TestExecContext(unittest.TestCase):

    def test_thread_safe_variables(self):
        stop_event = threading.Event()
        graph = ExecGraph()
        ctx = ExecContext(graph, stop_event)

        results = []
        errors = []

        def writer():
            try:
                for i in range(100):
                    ctx.safe_set_variable("counter", i)
                    time.sleep(0.0001)
                results.append("writer_done")
            except Exception as e:
                errors.append(str(e))

        def reader():
            try:
                for i in range(100):
                    val = ctx.safe_get_variable("counter")
                    time.sleep(0.0001)
                results.append("reader_done")
            except Exception as e:
                errors.append(str(e))

        t1 = threading.Thread(target=writer)
        t2 = threading.Thread(target=reader)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)
        self.assertEqual(len(errors), 0)
        self.assertIn("writer_done", results)
        self.assertIn("reader_done", results)

    def test_error_tracking(self):
        stop_event = threading.Event()
        graph = ExecGraph()
        ctx = ExecContext(graph, stop_event)

        ctx.log_error("test error", node_id="n1", error_type="system")
        errors = ctx.get_errors()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["message"], "test error")
        self.assertEqual(errors[0]["node_id"], "n1")
        self.assertEqual(errors[0]["type"], "system")

        ctx.clear_errors()
        self.assertEqual(len(ctx.get_errors()), 0)

    def test_variable_init_from_graph(self):
        graph = ExecGraph()
        graph.variables = {"count": {"init": 0}, "name": {"init": "hello"}}
        stop_event = threading.Event()
        ctx = ExecContext(graph, stop_event)
        self.assertEqual(ctx.variables.get("count"), 0)
        self.assertEqual(ctx.variables.get("name"), "hello")


class TestTaskPool(unittest.TestCase):

    def test_task_status_unknown(self):
        pool = TaskPool()
        self.assertEqual(pool.get_status("nonexistent"), "unknown")

    def test_stop_nonexistent_task(self):
        pool = TaskPool()
        self.assertFalse(pool.stop("nonexistent"))


class TestResolveValue(unittest.TestCase):

    def test_plain_number(self):
        stop_event = threading.Event()
        graph = ExecGraph()
        ctx = ExecContext(graph, stop_event)
        self.assertEqual(_resolve_value(42, ctx), 42)

    def test_variable_substitution(self):
        stop_event = threading.Event()
        graph = ExecGraph()
        ctx = ExecContext(graph, stop_event)
        ctx.variables["x"] = 10
        result = _resolve_value("${x}", ctx)
        self.assertEqual(result, 10)

    def test_no_substitution(self):
        stop_event = threading.Event()
        graph = ExecGraph()
        ctx = ExecContext(graph, stop_event)
        result = _resolve_value("hello", ctx)
        self.assertEqual(result, "hello")


class TestExecNode(unittest.TestCase):

    def test_get_data_inputs(self):
        node = ExecNode(id="1", type="test", params={}, position={})
        node.data_inputs = {
            "cond": [{"source_node_id": "2", "source_port": "result"}],
        }
        result = node.get_data_inputs("cond")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["source_node_id"], "2")

    def test_get_data_inputs_empty(self):
        node = ExecNode(id="1", type="test", params={}, position={})
        result = node.get_data_inputs("nonexistent")
        self.assertEqual(len(result), 0)


if __name__ == "__main__":
    unittest.main()
