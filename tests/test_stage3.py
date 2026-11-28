import asyncio
import os
import sqlite3
import subprocess
import tempfile
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from time import perf_counter
from unittest.mock import Mock, patch

from cachetools import TTLCache

from instance_lock import AlreadyRunning, instance_lock
from test_zhihu_live import completed, fixture
from zhihu_client import ZhihuClient, ZhihuError, parse_answer, parse_hot, parse_search
from zhihu_mcp import LiveTool, ask_zhihu_zhida, client, get_zhihu_hot, live_answer, live_hot, mcp
from zhihu_quota import DailyQuota, parse_quota


def quota_payload(hot=2, answer=1):
    return {
        "Code": 0,
        "Data": [
            {"APIID": api_id, "TotalQuota": 100, "TotalUsed": 100 - remaining, "RemainingQuota": remaining}
            for api_id, remaining in (("hot_list", hot), ("zhida_openai", answer))
        ],
    }


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "quota.sqlite3"
        self.now = 10
        self.day = "2026-11-27"
        self.fetch = Mock(return_value=quota_payload())
        self.guard = self.new_guard()

    def new_guard(self):
        return DailyQuota(self.path, self.fetch, day=lambda: self.day, clock=lambda: self.now)

    def consume(self, operation, guard=None):
        with (guard or self.guard).reserve(operation):
            pass

    def test_separate_budget_beijing_reset_and_persistent_attempts(self):
        self.consume("hot")
        self.consume("answer")
        with self.assertRaisesRegex(ZhihuError, "北京时间 00:00"):
            self.consume("answer")
        with self.assertRaisesRegex(ZhihuError, "无法确认"):
            self.consume("search")
        self.consume("hot")
        self.fetch.assert_called_once()
        restarted = self.new_guard()
        self.fetch.return_value = quota_payload(hot=0)
        with self.assertRaises(ZhihuError):
            self.consume("hot", restarted)
        self.day = "2026-11-28"
        self.fetch.return_value = quota_payload()
        self.consume("hot", restarted)
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT * FROM daily_calls ORDER BY day, api_id").fetchall()
        self.assertEqual(rows, [
            ("2026-11-27", "hot_list", 2), ("2026-11-27", "zhida_openai", 1),
            ("2026-11-28", "hot_list", 1),
        ])

    def test_concurrent_distinct_requests_respect_one_remaining_slot(self):
        started, done = Event(), Event()

        def hold_slot():
            with self.guard.reserve("answer"):
                started.set()
                self.assertTrue(done.wait(5))

        with ThreadPoolExecutor(1) as threads:
            holder = threads.submit(hold_slot)
            try:
                self.assertTrue(started.wait(5))
                with self.assertRaisesRegex(ZhihuError, "今日免费额度已用完"):
                    self.consume("answer")
                self.consume("hot")
            finally:
                done.set()
            holder.result(timeout=5)

    def test_rate_limit_cooldown_and_quota_network_recovery(self):
        with self.assertRaises(ZhihuError):
            with self.guard.reserve("hot"):
                raise ZhihuError("rate_limited")
        with self.assertRaisesRegex(ZhihuError, "调用受限"):
            self.consume("hot")
        self.now += 31
        self.consume("hot")
        self.now += 300
        self.fetch.side_effect = [ZhihuError("network_error"), quota_payload()]
        for _ in range(2):
            with self.assertRaisesRegex(ZhihuError, "连接异常"):
                self.consume("hot")
        self.now += 10
        self.consume("hot")
        self.assertEqual(self.fetch.call_count, 3)

    def test_malformed_and_missing_quota_fails_closed(self):
        payload = quota_payload()
        payload["Data"][0]["RemainingQuota"] = True
        with self.assertRaises(ZhihuError):
            parse_quota(payload)
        self.fetch.return_value = payload
        with self.assertRaisesRegex(ZhihuError, "无法确认"):
            self.consume("hot")
        self.assertFalse(self.path.exists())


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"ZHIHU_MODE": "live"}))
        self.run_cli = self.enterContext(patch("zhihu_client.subprocess.run"))
        self.now = 0
        for tool in (live_hot, live_answer):
            cache = TTLCache(maxsize=tool.cache.maxsize, ttl=tool.cache.ttl, timer=lambda: self.now)
            self.enterContext(patch.object(tool, "cache", cache))

    def test_metrics_miss_hit_stale_and_secret_omission(self):
        self.run_cli.side_effect = [completed(fixture("hot")), subprocess.TimeoutExpired(["marker"], 13)]
        with self.assertLogs("zhihu_mcp", level="INFO") as logs:
            first = get_zhihu_hot()
            hit = get_zhihu_hot()
            self.now = 300
            stale = get_zhihu_hot()
        self.assertEqual(first["expires_at"], hit["expires_at"])
        self.assertEqual(stale["status"], "stale")
        self.assertIn("非实时", stale["notice"])
        for cache, line in zip(("miss", "hit", "stale"), [line for line in logs.output if "zhihu_tool " in line]):
            self.assertIn(f"cache={cache}", line)
            self.assertRegex(line, r"total_ms=\d+\.\d+ cli_ms=\d+\.\d+ parse_ms=\d+\.\d+ quota_ms=\d+\.\d+")
        self.assertIn("success=False error=timeout", logs.output[-1])
        self.assertNotIn("marker", str(logs.output))

    def test_mode_and_model_boundaries_and_fresh_hits_skip_quota(self):
        self.run_cli.side_effect = [completed(quota_payload(answer=2)), *[completed(fixture("answer"))] * 2]
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "quota.sqlite3"
        self.enterContext(patch.object(client, "quota", DailyQuota(path, lambda: client.request("quota"))))
        with patch.dict(os.environ, {"ZHIHU_ANSWER_MODEL": "zhida-fast-1p5"}):
            self.assertFalse(ask_zhihu_zhida("AI 写作")["cached"])
            self.assertTrue(ask_zhihu_zhida("AI 写作")["cached"])
        with patch.dict(os.environ, {"ZHIHU_MODE": "mock"}):
            self.assertEqual(ask_zhihu_zhida("AI 写作")["mode"], "mock")
        with patch.dict(os.environ, {"ZHIHU_ANSWER_MODEL": "zhida-thinking-1p5"}):
            self.assertFalse(ask_zhihu_zhida("AI 写作")["cached"])
            self.assertTrue(ask_zhihu_zhida("AI 写作")["cached"])
        self.assertEqual(self.run_cli.call_count, 3)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT api_id, attempts FROM daily_calls").fetchall(), [("zhida_openai", 2)])

    def test_identical_overlap_is_shared_and_failure_can_recover(self):
        started, waiting, release = Event(), Event(), Event()

        class ObservedFuture(Future):
            def result(self):
                waiting.set()
                return super().result(timeout=5)

        def fail_then_recover():
            started.set()
            self.assertTrue(release.wait(5))
            raise ZhihuError("network_error")

        fetch = Mock(side_effect=fail_then_recover)
        tool = LiveTool("hot", "test", fetch, ttl=300, maxsize=1, empty={"items": []})
        with patch("zhihu_mcp.Future", ObservedFuture), ThreadPoolExecutor(2) as threads:
            first = threads.submit(tool)
            try:
                self.assertTrue(started.wait(5))
                second = threads.submit(tool)
                self.assertTrue(waiting.wait(5))
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5), second.result(timeout=5))
        fetch.assert_called_once()
        fetch.side_effect = None
        fetch.return_value = {"status": "ok", "items": [1]}
        self.assertTrue(tool()["success"])
        self.assertEqual(fetch.call_count, 2)

    def test_fast_default_and_bounded_outputs_keep_sources(self):
        self.run_cli.return_value = completed(fixture("answer"))
        with patch.dict(os.environ, clear=True):
            ZhihuClient().answer("test")
        self.assertIn("zhida-fast-1p5", self.run_cli.call_args.args[0])
        self.assertEqual(self.run_cli.call_args.kwargs["timeout"], 28)
        hot, answer, search = (fixture(name) for name in ("hot", "answer", "search"))
        hot["Data"]["Items"][0]["Summary"] = "长" * 300
        answer["choices"][0]["message"]["content"] = "依据" * 1300 + " https://example.invalid/source"
        search["Data"]["Items"][0]["ContentText"] = "观点" * 300
        self.assertEqual(len(parse_hot(hot)["items"][0]["summary"]), 140)
        self.assertEqual(len(parse_search(search)["items"][0]["text"]), 420)
        result = parse_answer(answer)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["answer"]), 2400)
        self.assertEqual(result["sources"][0]["url"], "https://example.invalid/source")

    def test_duplicate_instance_lock_is_released(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "instance.lock"
        with instance_lock(path), self.assertRaises(AlreadyRunning):
            with instance_lock(path):
                self.fail("accepted a second bridge")
        with instance_lock(path):
            self.assertTrue(path.is_file())


class VoiceAnswerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "quota.sqlite3"
        self.quota = DailyQuota(path, lambda: client.request("quota"))
        self.enterContext(patch.object(client, "quota", self.quota))
        self.enterContext(patch.object(live_answer, "cache", TTLCache(maxsize=128, ttl=1800)))
        self.enterContext(patch.dict(os.environ, {
            "ZHIHU_MODE": "live",
            "ZHIHU_ANSWER_MODEL": "zhida-fast-1p5",
            "ZHIHU_VOICE_ANSWER_TIMEOUT": "15",
        }))
        self.run_cli = self.enterContext(patch("zhihu_client.subprocess.run"))

    async def test_cold_quota_and_answer_share_one_budget_and_cache_still_works(self):
        quota_elapsed = 0

        def run_cli(command, **kwargs):
            nonlocal quota_elapsed
            if command[1] == "quota":
                self.assertEqual(kwargs["timeout"], 8)
                quota_elapsed = 5
                return completed(quota_payload())
            self.assertEqual(command[1], "answer")
            self.assertGreater(kwargs["timeout"], 0)
            self.assertLessEqual(kwargs["timeout"], 10)
            return completed(fixture("answer"))

        self.run_cli.side_effect = run_cli
        with patch("zhihu_client.perf_counter", side_effect=lambda: perf_counter() + quota_elapsed):
            _, first = await mcp.call_tool("ask_zhihu_zhida", {"question": "预算测试"})
            _, second = await mcp.call_tool("ask_zhihu_zhida", {"question": "预算测试"})
        self.assertTrue(first["success"])
        self.assertIn("answer", first)
        self.assertTrue(second["cached"])
        self.assertEqual(self.run_cli.call_count, 2)

    async def test_timeout_returns_speech_before_quota_finishes_and_skips_answer(self):
        started = Event()
        release = Event()
        quota_finished = Event()

        def slow_quota():
            started.set()
            release.wait(5)
            quota_finished.set()
            return quota_payload()

        self.quota.fetch = slow_quota
        try:
            with patch.dict(os.environ, {"ZHIHU_VOICE_ANSWER_TIMEOUT": "0.5"}):
                _, result = await mcp.call_tool("ask_zhihu_zhida", {"question": "额度查询慢"})
            self.assertTrue(started.is_set())
            self.assertFalse(quota_finished.is_set())
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["error"]["code"], "timeout")
            self.assertEqual(result["speech"], "这题暂时没查到，我们先接着聊刚才那个观点？")
        finally:
            release.set()
            await asyncio.get_running_loop().shutdown_default_executor()
        self.run_cli.assert_not_called()
        self.assertFalse(self.quota.path.exists())
