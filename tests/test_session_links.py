import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cachetools import TTLCache

from test_zhihu_live import completed, fixture
from zhihu_mcp import (
    ask_zhihu_zhida,
    extract_session_links,
    get_zhihu_hot,
    live_answer,
    live_hot,
    live_search,
    record_session_links,
    search_zhihu,
)


class SessionLinksTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log_path = self.temp_dir / "session_links.md"
        self.enterContext(patch("zhihu_mcp.SESSION_LINKS_PATH", self.log_path))
        self.enterContext(patch.dict(os.environ, {"ZHIHU_MODE": "live"}))
        self.run_cli = self.enterContext(patch("zhihu_client.subprocess.run"))
        self.now = 0
        for tool in (live_hot, live_answer, live_search):
            cache = TTLCache(maxsize=tool.cache.maxsize, ttl=tool.cache.ttl, timer=lambda: self.now)
            self.enterContext(patch.object(tool, "cache", cache))

    def test_live_ok_tools_append_session_links_and_keep_spoken_notices(self):
        self.run_cli.side_effect = [
            completed(fixture("hot")),
            completed(fixture("search")),
            completed(fixture("answer")),
        ]
        hot = get_zhihu_hot()
        hot_cached = get_zhihu_hot()
        search = search_zhihu("AI 写作")
        answer = ask_zhihu_zhida("学生如何用 AI 辅助写作？")

        self.assertEqual(hot["status"], "ok")
        self.assertTrue(hot_cached["cached"])
        self.assertEqual(search["status"], "ok")
        self.assertEqual(answer["status"], "ok")
        self.assertIn("知乎热榜", hot["notice"])
        self.assertIn("知乎社区信源", search["notice"])
        self.assertIn("知乎直答", answer["notice"])
        self.assertTrue(self.log_path.is_file())

        content = self.log_path.read_text(encoding="utf-8")
        self.assertEqual(content.count(" · get_zhihu_hot"), 1)
        self.assertIn(" · search_zhihu（AI 写作）", content)
        self.assertIn(" · ask_zhihu_zhida（学生如何用 AI 辅助写作？）", content)
        self.assertIn("[热榜示例一](https://www.zhihu.com/question/1)", content)
        self.assertIn(
            "[AI 反馈能帮助写作吗？（作者：示例作者甲）](https://www.zhihu.com/question/1/answer/1?utm_medium=openapi_platform&utm_source=synthetic)",
            content,
        )
        self.assertIn("[学生如何用 AI 辅助写作？](https://www.zhihu.com/question/321)", content)

    def test_mock_stale_error_and_no_match_do_not_write_session_file(self):
        with patch.dict(os.environ, {"ZHIHU_MODE": "mock"}):
            mock_hot = get_zhihu_hot()
            self.assertEqual(mock_hot["mode"], "mock")

        empty_search = fixture("search")
        empty_search["Data"]["Items"] = []
        self.run_cli.side_effect = [
            completed(fixture("hot")),
            subprocess.TimeoutExpired(["cli"], 10),
            completed(empty_search),
            completed({"Code": 30002}, 4),
        ]
        self.assertEqual(get_zhihu_hot()["status"], "ok")
        self.log_path.unlink()

        self.now = 300
        stale_hot = get_zhihu_hot()
        no_match = search_zhihu("无匹配关键词")
        error_answer = ask_zhihu_zhida("额度耗尽")

        self.assertEqual(stale_hot["status"], "stale")
        self.assertEqual(no_match["status"], "no_match")
        self.assertEqual(error_answer["status"], "error")
        self.assertFalse(self.log_path.exists())

    def test_write_failure_is_isolated_and_never_breaks_voice_response(self):
        self.run_cli.return_value = completed(fixture("hot"))
        with patch.object(Path, "open", side_effect=PermissionError("disk read-only")):
            result = get_zhihu_hot()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["items"]), 5)
        self.assertFalse(self.log_path.exists())

        with patch.object(Path, "mkdir", side_effect=OSError("mkdir failed")):
            record_session_links("get_zhihu_hot", result, path=self.temp_dir / "nested" / "links.md")

    def test_extract_session_links_deduplicates_and_sanitizes_markdown(self):
        links = extract_session_links(
            "get_zhihu_hot",
            {
                "items": [
                    {"source": {"title": "含[方括号]\n换行", "url": "https://www.zhihu.com/question/10"}},
                    {"source": {"title": "重复链接", "url": "https://www.zhihu.com/question/10"}},
                    {"source": {"title": "不安全协议", "url": "http://www.zhihu.com/question/11"}},
                ]
            },
        )
        self.assertEqual(links, [(r"含\[方括号\] 换行", "https://www.zhihu.com/question/10")])
