import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from cachetools import TTLCache

from probe_zhihu import sanitize_sample
from run_xiaozhi import server_command
from zhihu_client import CLI, ZhihuClient, ZhihuError, read_mode
from zhihu_mcp import ask_zhihu_zhida, get_zhihu_hot, live_answer, live_hot, live_search, mcp, search_zhihu

FIXTURES = Path(__file__).parent / "fixtures"
OBSERVED_FIXTURES = FIXTURES / "observed_2026-11-27"


def fixture(operation):
    return json.loads((FIXTURES / f"documented_{operation}.json").read_text(encoding="utf-8"))


def observed_fixture(operation):
    return json.loads((OBSERVED_FIXTURES / f"{operation}.json").read_text(encoding="utf-8"))


def completed(payload, code=0):
    return subprocess.CompletedProcess([], code, stdout=json.dumps(payload, ensure_ascii=False))


class ZhihuClientTests(unittest.TestCase):
    def setUp(self):
        self.run_cli = self.enterContext(patch("zhihu_client.subprocess.run"))
        self.enterContext(patch.dict(os.environ, {
            "ZHIHU_ACCESS_SECRET": "secret-test-marker", "ZHIHU_ANSWER_MODEL": "zhida-agent",
        }))
        self.client = ZhihuClient()

    def test_documented_hot_order_empty_summary_and_source(self):
        self.run_cli.return_value = completed(fixture("hot"))
        items = self.client.hot()["items"]
        self.assertEqual([item["rank"] for item in items], [1, 2, 3, 4, 5])
        self.assertEqual(items[0]["summary"], "示例摘要")
        self.assertEqual(items[1]["summary"], "")
        self.assertEqual(items[0]["source"]["url"], "https://www.zhihu.com/question/1")
        self.assertEqual(self.run_cli.call_args.args[0], [str(CLI), "hot", "--limit", "5", "--timeout", "10s"])

    def test_documented_answer_keeps_explanation_and_provided_links(self):
        self.run_cli.return_value = completed(fixture("answer"))
        result = self.client.answer("AI 写作")
        self.assertIn("是否允许用 AI", result["answer"])
        self.assertNotIn("离线测试推理字段", str(result))
        self.assertEqual(result["sources"], [{
            "url": "https://www.zhihu.com/question/321", "type": "zhida_answer_link",
        }])
        args = self.run_cli.call_args.args[0]
        self.assertEqual(args[1:6], ["answer", "--model", "zhida-agent", "--output", "json"])
        self.assertEqual(args[-1], "--query=AI 写作")

    def test_answer_without_links_has_no_invented_citations(self):
        payload = fixture("answer")
        payload["choices"][0]["message"]["content"] = "参见引用 [1]。"
        self.run_cli.return_value = completed(payload)
        self.assertEqual(self.client.answer("写作")["sources"], [])

    def test_fast_answer_model_is_explicit_and_logged(self):
        self.run_cli.return_value = completed(fixture("answer"))
        with (
            patch.dict(os.environ, {"ZHIHU_ANSWER_MODEL": "zhida-fast-1p5"}),
            self.assertLogs("zhihu_client", level="INFO") as logs,
        ):
            result = self.client.answer("AI 写作")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.run_cli.call_args.args[0][1:6], [
            "answer", "--model", "zhida-fast-1p5", "--output", "json",
        ])
        self.assertIn("answer/zhida-fast-1p5", logs.output[0])
        self.run_cli.assert_called_once()

    def test_unknown_answer_model_is_rejected_before_cli_launch(self):
        with patch.dict(os.environ, {"ZHIHU_ANSWER_MODEL": "invalid-model"}), self.assertRaises(ZhihuError):
            self.client.answer("AI 写作")
        self.run_cli.assert_not_called()

    def test_documented_search_keeps_context_as_excerpts(self):
        self.run_cli.return_value = completed(fixture("search"))
        items = self.client.search("AI 写作")["items"]
        self.assertEqual([item["type"] for item in items], ["community_excerpt"] * 2)
        self.assertEqual(items[0]["source"]["author"], "示例作者甲")
        self.assertIn("utm_medium=openapi_platform", items[0]["source"]["url"])
        self.assertIn("作者担心", items[1]["text"])

    def test_observed_hot_preserves_five_ranked_sources(self):
        self.run_cli.return_value = completed(observed_fixture("hot"))
        result = self.client.hot()
        self.assertEqual(result["status"], "ok")
        self.assertEqual([item["rank"] for item in result["items"]], [1, 2, 3, 4, 5])
        self.assertTrue(all(item["source"]["url"] == "https://example.invalid/source" for item in result["items"]))

    def test_observed_answer_supports_a_message_without_reasoning_field(self):
        payload = observed_fixture("answer")
        self.assertNotIn("reasoning_content", payload["choices"][0]["message"])
        self.run_cli.return_value = completed(payload)
        result = self.client.answer("番茄工作法")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["sources"], [
            {"url": "https://example.invalid/source", "type": "zhida_answer_link"},
        ])

    def test_observed_search_preserves_community_context_and_links(self):
        self.run_cli.return_value = completed(observed_fixture("search"))
        result = self.client.search("学生 AI 写作业 观点")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["items"]), 5)
        for item in result["items"]:
            self.assertEqual(item["type"], "community_excerpt")
            self.assertIn("author", item["source"])
            self.assertEqual(item["source"]["url"], "https://example.invalid/source")

    def test_empty_search_is_a_successful_no_match(self):
        payload = fixture("search")
        payload["Data"]["Items"] = []
        payload["Data"]["EmptyReason"] = "无匹配结果"
        self.run_cli.return_value = completed(payload)
        self.assertEqual(self.client.search("example"), {
            "status": "no_match", "items": [], "message": "无匹配结果",
        })

    def test_cli_argument_and_environment_boundaries(self):
        self.run_cli.return_value = completed(fixture("search"))
        query = '--verbose && "示例"'
        with patch.dict(os.environ, {"MCP_ENDPOINT": "wss://example.invalid?token=endpoint-marker"}):
            self.client.search(query)
        command = self.run_cli.call_args.args[0]
        options = self.run_cli.call_args.kwargs
        self.assertFalse(options["shell"])
        self.assertEqual(command[1:5], ["search", "zhihu", "--count", "5"])
        self.assertEqual(command[-1], f"--query={query}")
        self.assertEqual(options["env"]["ZHIHU_ACCESS_SECRET"], "secret-test-marker")
        self.assertNotIn("MCP_ENDPOINT", options["env"])
        self.assertNotIn("secret-test-marker", str(command))
        self.assertEqual(options["stderr"], subprocess.DEVNULL)

    def test_process_and_cli_timeouts_are_not_retried(self):
        self.run_cli.side_effect = subprocess.TimeoutExpired(["cli", "marker"], 13)
        with self.assertRaises(ZhihuError) as caught:
            self.client.hot()
        self.assertEqual(caught.exception.code, "timeout")
        self.assertEqual(self.run_cli.call_args.kwargs["timeout"], 13)
        self.run_cli.assert_called_once()
        self.assertNotIn("marker", str(caught.exception))

    def test_network_auth_rate_and_quota_errors(self):
        cases = [
            ({"ok": False, "error": {"code": "AUTH_REQUIRED"}}, 3, "auth_required"),
            ({"Code": 20001}, 0, "auth_failed"),
            ({"Code": 30001}, 4, "rate_limited"),
            ({"Code": 30002}, 4, "quota_exhausted"),
            ({"ok": False, "error": {"code": "30002"}}, 4, "quota_exhausted"),
            ({"ok": False, "error": {"code": "NETWORK_ERROR"}}, 5, "network_error"),
            ({"ok": False, "error": {"code": "TIMEOUT"}}, 5, "timeout"),
            ({"ok": False, "error": {"code": "KEYCHAIN_UNAVAILABLE"}}, 7, "keychain_unavailable"),
            (fixture("hot"), 6, "upstream_error"),
        ]
        for payload, exit_code, code in cases:
            with self.subTest(code=code):
                self.run_cli.return_value = completed(payload, exit_code)
                with self.assertRaises(ZhihuError) as caught:
                    self.client.hot()
                self.assertEqual(caught.exception.code, code)

    def test_malformed_json_and_mismatched_data_have_distinct_errors(self):
        for raw, code in [
            ("<html>server error</html>", "invalid_json"),
            ('{"Code":NaN}', "invalid_json"),
            ('{"Code":0,"Data":{"Items":null}}', "invalid_format"),
            ('{"Code":0,"Data":{"Items":[{}]}}', "invalid_format"),
        ]:
            with self.subTest(code=code):
                self.run_cli.return_value = subprocess.CompletedProcess([], 0, stdout=raw)
                with self.assertRaises(ZhihuError) as caught:
                    self.client.hot()
                self.assertEqual(caught.exception.code, code)

    def test_error_and_success_responses_protect_credentials(self):
        secret = "secret-test-marker"
        self.run_cli.return_value = completed({
            "ok": False, "error": {"code": "AUTH_INVALID", "message": f"Bearer {secret}"},
        }, 3)
        with self.assertLogs("zhihu_client", level="INFO") as logs:
            with self.assertRaises(ZhihuError) as caught:
                self.client.search("private query marker")
        diagnostics = "\n".join(logs.output)
        self.assertIn("知乎 CLI 请求尝试：search", diagnostics)
        self.assertIn("耗时", diagnostics)
        self.assertIn("退出码 3", diagnostics)
        self.assertNotIn(secret, str(caught.exception) + diagnostics)
        self.assertNotIn("private query marker", diagnostics)
        payload = fixture("hot")
        payload["Data"]["Items"][0]["Summary"] = secret
        self.run_cli.return_value = completed(payload)
        self.assertNotIn(secret, str(self.client.hot()))

    def test_live_probe_sample_removes_text_links_and_unknown_fields(self):
        payload = fixture("search")
        payload["Data"]["VeryPrivateField"] = "secret-test-marker"
        sanitized = sanitize_sample(payload)
        self.assertNotIn("VeryPrivateField", str(sanitized))
        self.assertNotIn("示例作者甲", str(sanitized))
        self.assertNotIn("www.zhihu.com", str(sanitized))
        self.run_cli.return_value = completed(sanitized)
        self.assertEqual(len(self.client.search("示例")["items"]), 2)


class LiveToolTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"ZHIHU_MODE": "live"}))
        self.run_cli = self.enterContext(patch("zhihu_client.subprocess.run"))
        self.now = 0
        for tool in (live_hot, live_answer, live_search):
            cache = TTLCache(maxsize=tool.cache.maxsize, ttl=tool.cache.ttl, timer=lambda: self.now)
            self.enterContext(patch.object(tool, "cache", cache))

    def test_mode_default_precedence_and_launcher_scope(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(read_mode(), "mock")
            self.assertEqual(read_mode({"ZHIHU_MODE": "live"}), "live")
        with patch.dict(os.environ, {
            "ZHIHU_MODE": "live", "MCP_ENDPOINT": "wss://example.invalid",
            "ZHIHU_ACCESS_SECRET": "test-marker",
        }):
            self.assertEqual(read_mode({"ZHIHU_MODE": "mock"}), "live")
            args, env = server_command("ignored", mode="live")
        self.assertEqual(env["ZHIHU_MODE"], "live")
        self.assertEqual(env["ZHIHU_ACCESS_SECRET"], "test-marker")
        self.assertNotIn("MCP_ENDPOINT", env)
        self.assertNotIn("test-marker", str(args))
        with patch.dict(os.environ, {"ZHIHU_MODE": "invalid"}), self.assertRaises(ValueError):
            read_mode()

    def test_mode_switch_does_not_share_cache_or_call_cli_for_mock(self):
        with patch.dict(os.environ, {"ZHIHU_MODE": "mock"}):
            mock = get_zhihu_hot()
        self.run_cli.assert_not_called()
        self.run_cli.return_value = completed(fixture("hot"))
        live = get_zhihu_hot()
        self.assertEqual(mock["mode"], "mock")
        self.assertEqual(live["mode"], "live")
        self.assertEqual(live["data_source"], "知乎热榜")
        self.assertTrue(live["success"])
        self.assertIsNone(live["error"])
        self.assertNotEqual(mock["items"][0]["title"], live["items"][0]["title"])

    def test_fresh_cache_hit_expiry_stale_fallback_and_history_expiry(self):
        self.run_cli.return_value = completed(fixture("hot"))
        first = get_zhihu_hot()
        self.assertTrue(first["realtime"])
        self.now = 299
        hit = get_zhihu_hot()
        self.assertTrue(hit["cached"])
        self.assertFalse(hit["realtime"])
        self.assertEqual(hit["cached_at"], first["fetched_at"])
        self.run_cli.assert_called_once()
        self.now = 300
        self.run_cli.return_value = completed({"Code": 30002}, 4)
        stale = get_zhihu_hot()
        self.assertEqual(self.run_cli.call_count, 2)
        self.assertEqual(stale["status"], "stale")
        self.assertFalse(stale["success"])
        self.assertFalse(stale["realtime"])
        self.assertEqual(stale["cached_at"], first["fetched_at"])
        self.assertEqual(stale["items"], first["items"])
        self.assertEqual(stale["error"]["code"], "quota_exhausted")
        self.now = 1800
        failure = get_zhihu_hot()
        self.assertEqual(failure["status"], "error")
        self.assertEqual(failure["items"], [])
        self.assertIsNone(failure["cached_at"])

    def test_query_caches_use_ten_minute_ttl_and_preserve_case(self):
        for operation, tool in (("answer", ask_zhihu_zhida), ("search", search_zhihu)):
            with self.subTest(tool=tool.__name__):
                self.run_cli.reset_mock()
                self.run_cli.return_value = completed(fixture(operation))
                self.now = 0
                self.assertTrue(tool("AI 写作")["success"])
                self.now = 599
                self.assertTrue(tool("  AI 写作 ")["cached"])
                self.run_cli.assert_called_once()
                self.assertEqual(self.run_cli.call_args.args[0][-1], "--query=AI 写作")
                self.now = 600
                self.assertFalse(tool("AI 写作")["cached"])
                self.assertEqual(self.run_cli.call_count, 2)
                self.assertFalse(tool("ai 写作")["cached"])

    def test_live_failure_never_returns_mock_and_only_logs_static_diagnostics(self):
        marker = "raw-output-secret-marker"
        self.run_cli.return_value = completed({
            "ok": False, "error": {"code": "AUTH_INVALID", "message": marker}
        }, 3)
        with self.assertLogs(level="INFO") as logs:
            results = [get_zhihu_hot(), ask_zhihu_zhida("AI 写作业"), search_zhihu("AI 写作业")]
        for result in results:
            self.assertEqual(result["mode"], "live")
            self.assertEqual(result["status"], "error")
            self.assertFalse(result["success"])
            self.assertEqual(result["error"]["code"], "auth_failed")
        self.assertEqual(results[0]["items"], [])
        self.assertIsNone(results[1]["answer"])
        self.assertEqual(results[1]["sources"], [])
        self.assertEqual(results[2]["items"], [])
        self.assertNotIn(marker, str(results) + str(logs.output))
        self.assertNotIn("AI 写作业", str(logs.output))
        self.assertEqual(self.run_cli.call_count, 3)


class LiveDispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_registered_mcp_tool_executes_live_result_path(self):
        with (
            patch.dict(os.environ, {"ZHIHU_MODE": "live"}),
            patch("zhihu_client.subprocess.run", return_value=completed(fixture("search"))) as run_cli,
        ):
            _, content = await mcp.call_tool("search_zhihu", {"query": "MCP live dispatch fixture"})
        self.assertEqual(content["mode"], "live")
        self.assertTrue(content["success"])
        self.assertEqual(len(content["items"]), 2)
        run_cli.assert_called_once()
