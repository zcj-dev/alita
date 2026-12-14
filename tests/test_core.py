"""Offline unit tests for MONENG's core pieces.

No network, no API key, no third-party test runner — plain ``unittest`` and a
shallow ``requests`` stub so the suite runs even on a machine where the
runtime dependencies are not installed yet (CI installs them for real).
"""
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

# The runtime depends on `requests` only for live LLM / web calls. Stub it so
# importing the package never requires the wheel to be present.
try:  # pragma: no cover - depends on the environment
    import requests  # noqa: F401
except ImportError:  # pragma: no cover
    _stub = types.ModuleType("requests")
    _stub.get = None  # type: ignore[attr-defined]
    _stub.post = None  # type: ignore[attr-defined]
    sys.modules["requests"] = _stub

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alita.core.agent import ReActAgent  # noqa: E402
from alita.core.session import Session  # noqa: E402
from alita.core.tools import Tool, ToolRegistry  # noqa: E402
from alita.modules.memory import MemoryModule, MemoryStore  # noqa: E402
from alita.modules.planning import Planner  # noqa: E402
from alita.tools.builtin import _safe_eval, calc  # noqa: E402
from alita.tools.knowledge import search_docs  # noqa: E402


class FakeLLM:
    """Minimal LLM stand-in: returns a scripted sequence of replies."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def chat(self, messages, **kwargs):
        self.calls += 1
        if not self.replies:
            return "Final Answer: done"
        return self.replies.pop(0)


class TestToolRegistry(unittest.TestCase):
    def test_register_and_call(self):
        reg = ToolRegistry()
        reg.register(Tool(name="echo", description="echo it", func=lambda a: "echo:" + a))
        self.assertEqual(reg.call("echo", "hi"), "echo:hi")

    def test_unknown_tool_returns_message_not_exception(self):
        reg = ToolRegistry()
        self.assertIn("没有名为", reg.call("missing", "x"))

    def test_tool_exception_is_swallowed(self):
        reg = ToolRegistry()

        def boom(arg):
            raise RuntimeError("bad arg")

        reg.register(Tool(name="boom", description="always fails", func=boom))
        out = reg.call("boom", "x")
        self.assertIn("工具执行出错", out)
        self.assertIn("bad arg", out)

    def test_format_prompt_lists_every_tool(self):
        reg = ToolRegistry()
        reg.register(Tool(name="a", description="first", func=lambda _: ""))
        reg.register(Tool(name="b", description="second", func=lambda _: ""))
        text = reg.format_prompt()
        self.assertIn("- a: first", text)
        self.assertIn("- b: second", text)


class TestReActParsing(unittest.TestCase):
    def test_extract_action_simple(self):
        self.assertEqual(
            ReActAgent._extract_action("Thought: need math\nAction: calculator[1+2]"),
            ("calculator", "1+2"),
        )

    def test_extract_action_multiline_arg(self):
        text = "Action: search_web[Python\n装饰器]"
        self.assertEqual(ReActAgent._extract_action(text), ("search_web", "Python\n装饰器"))

    def test_extract_action_returns_none_without_action(self):
        self.assertIsNone(ReActAgent._extract_action("Thought: nothing to do"))

    def test_extract_final_takes_text_after_marker(self):
        text = "Thought: OK\nFinal Answer: 42 是答案"
        self.assertEqual(ReActAgent._extract_final(text), "42 是答案")


class TestReActLoop(unittest.TestCase):
    def _agent(self, replies):
        reg = ToolRegistry()
        reg.register(Tool(name="calculator", description="calc", func=lambda a: calc(a)))
        return ReActAgent(FakeLLM(replies), reg)

    def test_final_answer_is_returned_immediately(self):
        agent = self._agent(["Thought: easy\nFinal Answer: hello"])
        out = agent.run([{"role": "user", "content": "hi"}], verbose=False)
        self.assertEqual(out, "hello")

    def test_action_then_final_answer(self):
        agent = self._agent([
            "Thought: compute\nAction: calculator[2+2]",
            "Thought: got it\nFinal Answer: 4",
        ])
        out = agent.run([{"role": "user", "content": "2+2?"}], verbose=False)
        self.assertEqual(out, "4")

    def test_prompt_nudges_when_neither_action_nor_final(self):
        agent = self._agent(["Thought: hmm", "Final Answer: ok"])
        out = agent.run([{"role": "user", "content": "x"}], verbose=False)
        self.assertEqual(out, "ok")

    def test_max_steps_falls_back_to_message(self):
        agent = self._agent(["Action: calculator[1+1]"] * 20)
        out = agent.run([{"role": "user", "content": "loop"}], verbose=False)
        self.assertIn("最大步数", out)

    def test_build_system_prompt_contains_all_sections(self):
        agent = self._agent([])
        prompt = agent.build_system_prompt(persona="人设段", memory="记忆段")
        self.assertIn("人设段", prompt)
        self.assertIn("记忆段", prompt)
        self.assertIn("calculator", prompt)


class TestSession(unittest.TestCase):
    def test_add_and_get_copy(self):
        s = Session("system prompt", max_history=10)
        s.add("user", "hi")
        s.add("assistant", "hello")
        msgs = s.get()
        self.assertEqual(len(msgs), 3)
        msgs.append({"role": "user", "content": "mutated"})
        self.assertEqual(len(s.get()), 3)  # get() returns a copy

    def test_trim_keeps_system_and_newest(self):
        s = Session("sys", max_history=2)
        for i in range(5):
            s.add("user", f"u{i}")
        msgs = s.get()
        self.assertEqual(msgs[0]["role"], "system")
        self.assertEqual([m["content"] for m in msgs[1:]], ["u3", "u4"])

    def test_set_system_preserves_history(self):
        s = Session("old", max_history=10)
        s.add("user", "hi")
        s.set_system("new")
        self.assertEqual(s.get()[0]["content"], "new")
        self.assertEqual(len(s.get()), 2)

    def test_clear_keeps_system(self):
        s = Session("sys", max_history=10)
        s.add("user", "hi")
        s.clear()
        self.assertEqual(s.get(), [{"role": "system", "content": "sys"}])


class TestMemory(unittest.TestCase):
    def test_add_search_recent_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.json")
            store.add("用户叫小张，喜欢喝咖啡")
            store.add("用户正在学 Python")
            self.assertEqual(len(store), 2)

            hits = store.search("咖啡")
            self.assertTrue(hits)
            self.assertIn("咖啡", hits[0].content)

            recent = store.recent(1)
            self.assertEqual(len(recent), 1)
            self.assertIn("Python", recent[0].content)

            removed = store.delete(0)
            self.assertIsNotNone(removed)
            self.assertEqual(len(store), 1)

    def test_persistence_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.json"
            MemoryStore(path).add("persisted fact")
            again = MemoryStore(path)
            self.assertEqual(len(again), 1)
            self.assertEqual(again.items[0].content, "persisted fact")

    def test_render_empty_without_memories(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = MemoryModule(MemoryStore(Path(tmp) / "m.json"))
            self.assertEqual(module.render(), "")

    def test_memory_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = MemoryModule(MemoryStore(Path(tmp) / "m.json"))
            tools = {t.name: t for t in module.make_tools()}
            out = tools["save_memory"].func("喜欢看科幻电影")
            self.assertIn("已记住", out)
            recalled = tools["recall_memory"].func("电影")
            self.assertIn("科幻", recalled)


class TestPlanner(unittest.TestCase):
    def test_parse_numbered_steps(self):
        text = "1. 第一步\n2. 第二步\n3. 第三步"
        self.assertEqual(
            Planner._parse_steps(text), ["第一步", "第二步", "第三步"]
        )

    def test_parse_falls_back_to_lines(self):
        text = "- 先查天气\n- 再定行程"
        self.assertEqual(Planner._parse_steps(text), ["先查天气", "再定行程"])

    def test_parse_accepts_chinese_punctuation(self):
        text = "1、做A\n2）做B"
        self.assertEqual(Planner._parse_steps(text), ["做A", "做B"])


class TestBuiltinTools(unittest.TestCase):
    def test_safe_eval_basic(self):
        self.assertEqual(_safe_eval("3*(4+5)"), 27)
        self.assertEqual(_safe_eval("2**10"), 1024)

    def test_safe_eval_strips_dangerous_chars(self):
        # letters, quotes and ';' are stripped: this reduces to "1+2", never an import
        self.assertEqual(_safe_eval("import os; 1+2"), 3)

    def test_calc_formats_expression_and_result(self):
        self.assertEqual(calc("6*7"), "6*7 = 42")

    def test_safe_eval_rejects_non_arithmetic(self):
        with self.assertRaises(Exception):
            _safe_eval("1 if 2 else 3")


class TestKnowledgeSearch(unittest.TestCase):
    def test_search_docs_finds_relevant_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a.md").write_text("如何配置 API\n\n请把密钥写进 .env 文件", encoding="utf-8")
            (d / "b.md").write_text("完全无关的内容", encoding="utf-8")
            out = search_docs("配置 API", docs_dir=d, top_k=1)
            self.assertIn("a.md", out)
            self.assertIn("API", out)

    def test_search_docs_reports_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = search_docs("anything", docs_dir=Path(tmp) / "missing")
            self.assertIn("docs/ 目录为空", out)

    def test_search_docs_reports_no_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a.md").write_text("hello world", encoding="utf-8")
            out = search_docs("绝对不存在的词", docs_dir=d)
            self.assertIn("没有找到", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
