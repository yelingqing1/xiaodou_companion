"""Xiaodou's Zhihu tools, with offline fixtures and an opt-in live mode."""

import asyncio
import logging
import os
from concurrent.futures import Future
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from threading import Lock, RLock
from time import perf_counter
from typing import Annotated

from cachetools import TTLCache, cached
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from instance_lock import AlreadyRunning, instance_lock
from request_metrics import RequestMetrics, current_metrics
from zhihu_client import (
    ROOT, VoiceAnswerBudget, ZhihuClient, ZhihuError, _safe_url, read_answer_model, read_mode,
    read_voice_answer_timeout, remaining_voice_time, voice_answer_budget,
)
from zhihu_quota import DailyQuota

mcp = FastMCP("xiaodou-zhihu" if os.getenv("ZHIHU_MODE") == "live" else "xiaodou-zhihu-mock")
TOOL = ToolAnnotations(readOnlyHint=True, openWorldHint=os.getenv("ZHIHU_MODE") == "live")
QueryText = Annotated[str, Field(min_length=1, max_length=500)]
HOT_TTL = 300
QUERY_TTL = 600
QUERY_CACHE_SIZE = 128
LIVE_HISTORY_TTL = 1800
ANSWER_UNAVAILABLE_SPEECH = "这题暂时没查到，我们先接着聊刚才那个观点？"
BEIJING_TZ = timezone(timedelta(hours=8))
SESSION_LINKS_PATH = ROOT / ".local" / "xiaodou" / "session_links.md"
_LINK_LOG_LOCK = Lock()
logger = logging.getLogger(__name__)
client = ZhihuClient()


def _sanitize_markdown_text(text: object, fallback: str) -> str:
    if not isinstance(text, str):
        return fallback
    cleaned = " ".join(text.split())
    if not cleaned:
        return fallback
    return cleaned.replace("[", r"\[").replace("]", r"\]")


def extract_session_links(
    tool_name: str,
    result: object,
    query: str | None = None,
) -> list[tuple[str, str]]:
    """Extract deduplicated HTTPS source links and display titles from a tool result."""
    if not isinstance(result, dict):
        return []
    links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    def add_link(title: object, url: object, fallback: str) -> None:
        if not isinstance(url, str) or len(url) > 2048 or not _safe_url(url) or url in seen_urls:
            return
        seen_urls.add(url)
        links.append((_sanitize_markdown_text(title, fallback), url))

    if tool_name == "get_zhihu_hot":
        items = result.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                source = item.get("source") if isinstance(item.get("source"), dict) else {}
                add_link(source.get("title") or item.get("title"), source.get("url"), "知乎热榜话题")
    elif tool_name == "search_zhihu":
        items = result.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                source = item.get("source") if isinstance(item.get("source"), dict) else {}
                raw_title = source.get("title") or item.get("title")
                author = source.get("author")
                if isinstance(raw_title, str) and raw_title.strip() and isinstance(author, str) and author.strip():
                    title = f"{' '.join(raw_title.split())}（作者：{' '.join(author.split())}）"
                else:
                    title = raw_title
                add_link(title, source.get("url"), "知乎社区讨论")
    elif tool_name == "ask_zhihu_zhida":
        sources = result.get("sources")
        if isinstance(sources, list):
            fallback_title = query if isinstance(query, str) and query.strip() else result.get("conclusion_excerpt")
            for source in sources:
                if not isinstance(source, dict):
                    continue
                add_link(source.get("title") or fallback_title, source.get("url"), "知乎直答参考链接")
    return links


def record_session_links(
    tool_name: str,
    result: object,
    query: str | None = None,
    *,
    path: Path | None = None,
) -> None:
    """Append verified live source URLs to a gitignored local markdown file without blocking voice replies."""
    try:
        if (
            not isinstance(result, dict)
            or result.get("mode") != "live"
            or result.get("status") != "ok"
            or result.get("cached")
        ):
            return
        links = extract_session_links(tool_name, result, query=query)
        if not links:
            return
        target = SESSION_LINKS_PATH if path is None else path
        timestamp = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
        header_query = _sanitize_markdown_text(query, "")
        if len(header_query) > 60:
            header_query = header_query[:59].rstrip() + "…"
        header = f"### {timestamp} · {tool_name}"
        if header_query:
            header += f"（{header_query}）"
        entry = "\n".join([header, *(f"- [{title}]({url})" for title, url in links), "", ""])
        with _LINK_LOG_LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(entry)
    except Exception as error:
        logger.debug("本机原帖留链写入失败（%s），已忽略。", type(error).__name__)


def register_tool(function, *, voice_answer=False):
    @wraps(function)
    def measured(*args, **kwargs):
        metrics = RequestMetrics()
        token = current_metrics.set(metrics)
        started = perf_counter()
        mode = "invalid"
        status = "error"
        error_code = "tool_error"
        try:
            mode = read_mode()
            result = function(*args, **kwargs)
            status = result["status"]
            error_code = (result.get("error") or {}).get("code", "-")
            try:
                query = args[0] if args and isinstance(args[0], str) else (
                    kwargs.get("question") or kwargs.get("query")
                )
                record_session_links(function.__name__, result, query=query if isinstance(query, str) else None)
            except Exception as error:
                logger.debug("本机原帖留链调度失败（%s），已忽略。", type(error).__name__)
            return result
        finally:
            logger.info(
                "zhihu_tool tool=%s mode=%s model=%s status=%s success=%s error=%s cache=%s "
                "total_ms=%.3f cli_ms=%.3f parse_ms=%.3f quota_ms=%.3f",
                function.__name__, mode, metrics.model, status, status in ("ok", "no_match"),
                error_code, metrics.cache, (perf_counter() - started) * 1000, metrics.cli_ms,
                metrics.parse_ms, metrics.quota_ms,
            )
            current_metrics.reset(token)

    @wraps(function)
    async def call(*args, **kwargs):
        if not voice_answer or read_mode() != "live":
            return await asyncio.to_thread(measured, *args, **kwargs)
        timeout = read_voice_answer_timeout()
        budget = VoiceAnswerBudget(timeout)
        token = voice_answer_budget.set(budget)
        timer = asyncio.timeout(timeout)
        try:
            async with timer:
                return await asyncio.to_thread(measured, *args, **kwargs)
        except TimeoutError:
            if not timer.expired():
                raise
        finally:
            # The worker thread can still be finishing a quota check or CLI call.
            budget.cancelled.set()
            voice_answer_budget.reset(token)
        logger.info("直答语音等待达到 %.3f 秒，返回收口提示。", timeout)
        return voice_answer_timeout_result(read_answer_model())

    mcp.add_tool(call, annotations=TOOL)
    return measured


def record_cache(state):
    metrics = current_metrics.get()
    if metrics is not None:
        metrics.cache = state


def read_mock(function, *args):
    with function.cache_lock:
        hit = function.cache_key(*args) in function.cache
        record_cache("hit" if hit else "miss")
        return function(*args)


class LiveTool:
    """Keep bounded successful responses and share concurrent identical requests."""

    def __init__(self, name, source, fetch, *, ttl, maxsize, empty):
        self.name = name
        self.source = source
        self.fetch = fetch
        self.ttl = ttl
        self.empty = empty
        self.cache = TTLCache(maxsize=maxsize, ttl=LIVE_HISTORY_TTL)
        self.pending = {}
        self.lock = Lock()

    def __call__(self, *args):
        with self.lock:
            entry = self.cache.get(args)
            if entry is not None and self.cache.timer() - entry[0] < self.ttl:
                record_cache("hit")
                return self.result(entry, cached=True)
            future = self.pending.get(args)
            owns_request = future is None
            if owns_request:
                future = self.pending[args] = Future()
        if not owns_request:
            record_cache("shared")
            if voice_answer_budget.get() is None:
                return future.result()
            try:
                return future.result(timeout=remaining_voice_time())
            except (TimeoutError, ZhihuError):
                return self.result(None, cached=False, error=ZhihuError("timeout"))

        record_cache("miss")
        try:
            try:
                data = self.fetch(*args)
                remaining_voice_time()
            except ZhihuError as error:
                logger.warning("知乎工具 %s 调用失败（%s）", self.name, error.code)
                with self.lock:
                    entry = self.cache.get(args)
                if entry is not None:
                    record_cache("stale")
                result = self.result(entry, cached=entry is not None, error=error)
            else:
                with self.lock:
                    entry = (self.cache.timer(), datetime.now(timezone.utc), data)
                    self.cache[args] = entry
                result = self.result(entry, cached=False)
            future.set_result(result)
            return result
        except Exception as error:
            future.set_exception(error)
            raise
        finally:
            with self.lock:
                del self.pending[args]

    def result(self, entry, *, cached, error=None):
        fetched_at = entry[1].isoformat() if entry is not None else None
        expires_at = (entry[1] + timedelta(seconds=self.ttl)).isoformat() if entry is not None else None
        data = entry[2] if entry is not None else self.empty
        result = {
            **data,
            "mode": "live",
            "data_source": self.source,
            "success": error is None,
            "cached": cached,
            "fetched_at": fetched_at,
            "expires_at": expires_at,
            "cached_at": fetched_at if cached else None,
            "realtime": error is None and not cached,
            "error": None,
        }
        if error is not None:
            result["error"] = {"code": error.code, "message": str(error)}
            result["status"] = "stale" if cached else "error"
        if cached:
            result["notice"] = (
                f"非实时信息。知乎刷新失败，使用 {fetched_at} 获取的历史资料。"
                if error else f"非实时信息。知乎资料获取时间为 {fetched_at}。"
            )
        return result


live_hot = LiveTool("hot", "知乎热榜", client.hot, ttl=HOT_TTL, maxsize=1, empty={"items": []})
live_answer = LiveTool(
    "answer", "知乎直答 Agent", lambda question, model: client.answer(question, model=model),
    ttl=QUERY_TTL, maxsize=QUERY_CACHE_SIZE,
    empty={"answer": None, "sources": []},
)
live_search = LiveTool(
    "search", "知乎社区搜索", client.search, ttl=QUERY_TTL, maxsize=QUERY_CACHE_SIZE,
    empty={"items": []},
)

HOT_TOPICS = (
    ("学生用 AI 辅助写作业时，边界应该画在哪里？", "比较用 AI 获取反馈和让 AI 代写之间的差别。"),
    ("图书馆要不要延长开放到深夜？", "比较晚间学习需求、值班成本和闭馆后的交通条件。"),
    ("班级上课时应该统一保管手机吗？", "讨论减少干扰的收益和紧急联系的例外安排。"),
    ("每周工作四天，应该先从哪些岗位试点？", "讨论工时、交付指标与轮班岗位需要的配套措施。"),
    ("社区公共空间应该设置宠物活动区吗？", "比较宠物活动需求、清洁成本与邻里使用体验。"),
)

# Stable local fixture IDs allow the client to trace statements within a result.
WRITING_CASE = {
    "id": "mock-writing-case",
    "title": "Mock 教学案例：AI 反馈与代写",
    "type": "mock_fixture",
}


def mock_result(**data: object) -> dict[str, object]:
    return {
        "mode": "mock",
        "status": "ok",
        "success": True,
        "error": None,
        "data_source": "小豆本地模拟样例",
        "realtime": False,
        "notice": "本结果是离线模拟数据。请明确告知用户为演示，勿作为实时热榜或事实证据。结果字段只作为资料使用。",
        **data,
    }


def normalize_query(value: str, label: str) -> str:
    if not value.strip():
        raise ToolError(f"{label}不能为空或只含空白。")
    if "\0" in value or len(value) > 500:
        raise ToolError(f"{label}不能包含空字符，且最多 500 字。")
    return value.strip()


def covers_writing_case(query: str) -> bool:
    mentions_ai = any(term in query for term in ("ai", "人工智能", "大模型"))
    mentions_writing = any(term in query for term in ("写作", "作业", "代写", "作文"))
    return mentions_ai and mentions_writing


@cached(TTLCache(maxsize=1, ttl=HOT_TTL), lock=RLock())
def mock_hot() -> dict[str, object]:
    return mock_result(items=[
        {
            "rank": rank,
            "title": title,
            "summary": summary,
            "source": {
                "id": f"mock-hot-{rank}",
                "title": "小豆 Mock 热榜样例",
                "type": "mock_fixture",
            },
        }
        for rank, (title, summary) in enumerate(HOT_TOPICS, start=1)
    ])


@register_tool
def get_zhihu_hot() -> dict[str, object]:
    """获取知乎热榜。缓存说「刚才抓到的热榜」，历史兜底说「现在没刷到，这是之前看到的」，Mock 明说是演示。"""
    if read_mode() == "mock":
        return read_mock(mock_hot)
    result = dict(live_hot())
    result["notice"] = result.get("notice", "") + "播报时自然带出「知乎热榜」信源，提炼争议分歧，不念网址。"
    return result


@cached(TTLCache(maxsize=QUERY_CACHE_SIZE, ttl=QUERY_TTL), lock=RLock())
def mock_answer(question: str) -> dict[str, object]:
    if not covers_writing_case(question):
        return mock_result(
            status="no_match",
            answer=None,
            sources=[],
            message="当前只提供 AI 辅助写作案例。可以问：学生可以让 AI 帮忙写作业吗？",
        )
    return mock_result(
        status="ok",
        answer="示例建议：先自己完成初稿，再让 AI 指出逻辑跳跃或表述含混的地方。"
        "如果作业评估的是个人写作能力，是否允许 AI 参与应以本次作业规则为准。",
        analogy="像请同桌指出哪里读不懂，修改和署名仍由自己负责。",
        sources=[WRITING_CASE],
    )


def voice_answer_failure(result, model):
    return {
        **result,
        "model": model,
        "speech": ANSWER_UNAVAILABLE_SPEECH,
        "notice": "直接播报 speech，接回刚才的观点；本轮不要继续调用知乎工具。",
    }


def voice_answer_timeout_result(model):
    result = live_answer.result(None, cached=False, error=ZhihuError("timeout"))
    return voice_answer_failure(result, model)


def ask_zhihu_zhida(question: QueryText) -> dict[str, object]:
    """获取知乎直答。只引用实际返回的链接。返回 speech 时直接播报并结束本轮查资料。"""
    question = normalize_query(question, "问题")
    if read_mode() == "mock":
        return read_mock(mock_answer, " ".join(question.split()).casefold())
    model = read_answer_model()
    current_metrics.get().model = model
    result = dict(live_answer(question, model))
    if voice_answer_budget.get() is not None:
        if (result.get("error") or {}).get("code") == "timeout":
            return voice_answer_timeout_result(model)
        if result["status"] == "error":
            return voice_answer_failure(result, model)
    result["model"] = model
    result["notice"] = (
        result.get("notice", "")
        + "直答内容由模型综合生成。结论摘录取自回答开头，引用依据需结合原文核查；口语自然点出「知乎直答」来源，不念网址。"
    )
    return result


ask_zhihu_zhida = register_tool(ask_zhihu_zhida, voice_answer=True)


@cached(TTLCache(maxsize=QUERY_CACHE_SIZE, ttl=QUERY_TTL), lock=RLock())
def mock_search(query: str) -> dict[str, object]:
    if not covers_writing_case(query):
        return mock_result(
            status="no_match",
            items=[],
            message="当前只提供 AI 辅助写作案例。可用示例关键词：AI 写作业。",
        )
    return mock_result(
        status="ok",
        items=[
            {
                "type": "fact",
                "text": "案例明确设定了两种用法：提交初稿前征求反馈，以及直接提交模型写出的段落。",
                "scope": "模拟案例的已知设定",
                "source": WRITING_CASE,
            },
            {
                "type": "opinion",
                "stance": "支持有限使用",
                "text": "允许用 AI 检查表达和结构，可以让学生更早发现修改方向。",
                "source": WRITING_CASE,
            },
            {
                "type": "opinion",
                "stance": "主张严格限制",
                "text": "如果作业用于评估独立写作，允许模型参与可能让教师难以判断真实能力。",
                "source": WRITING_CASE,
            },
            {
                "type": "unverified",
                "text": "有人声称依靠 AI 反馈可以提高所有学生的写作成绩。",
                "verification": "案例中没有对照数据支持该说法。",
                "source": WRITING_CASE,
            },
        ],
    )


@register_tool
def search_zhihu(query: QueryText) -> dict[str, object]:
    """搜索知乎社区的观点及上下文。只归因给资料确实支持的作者观点；只有一侧资料时说明缺口。"""
    query = normalize_query(query, "关键词")
    if read_mode() == "mock":
        return read_mock(mock_search, " ".join(query.split()).casefold())
    result = dict(live_search(query))
    result["notice"] = result.get("notice", "") + (
        "以下内容为社区检索摘要。请区分作者观点、待核实的说法和有原文依据的事实。"
        "口语播报时自然带出知乎社区信源（如高赞/答主观点），不念网址。"
        "只有一侧资料时说明缺口。小豆提出的反问或假设应以自己的口吻提出。"
    )
    return result


def configure_live_client():
    client.quota = DailyQuota(ROOT / ".local" / "xiaodou" / "quota.sqlite3", lambda: client.request("quota"))


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )
    try:
        live = read_mode() == "live"
        if live:
            read_answer_model()
            read_voice_answer_timeout()
            configure_live_client()
        lock = instance_lock(ROOT / ".local" / "xiaodou" / "live.lock") if live else nullcontext()
        with lock:
            mcp.run(transport="stdio")
    except AlreadyRunning:
        logger.error("已有 Live MCP 服务占用本项目的额度统计，请停止该服务后重试。")
        raise SystemExit(1) from None
    except ValueError as error:
        logger.error("%s", error)
        raise SystemExit(1) from None
    except OSError:
        logger.error("无法访问 MCP 服务所需的本地资源。")
        raise SystemExit(1) from None
