"""Run the project-local Zhihu CLI and validate its documented JSON responses."""

import json
import logging
import math
import os
import re
import subprocess
from collections.abc import Mapping
from contextlib import nullcontext
from contextvars import ContextVar
from pathlib import Path
from threading import Event
from time import perf_counter
from urllib.parse import urlsplit

from request_metrics import current_metrics

ROOT = Path(__file__).resolve().parent
CLI = ROOT / ".local" / "zhihu-cli" / "versions" / "0.6.3" / "zhihu-cli.exe"
logger = logging.getLogger(__name__)

COMMANDS = {
    "hot": (("hot", "--limit", "5"), 10),
    "answer": (("answer",), 90),
    "search": (("search", "zhihu", "--count", "5"), 10),
}
DEFAULT_ANSWER_MODEL = "zhida-fast-1p5"
ANSWER_MODELS = (DEFAULT_ANSWER_MODEL, "zhida-thinking-1p5", "zhida-agent")
DEFAULT_VOICE_ANSWER_TIMEOUT = 15
QUOTA_IDS = {"hot": "hot_list", "answer": "zhida_openai", "search": "zhihu_search"}
ERROR_MESSAGES = {
    "auth_required": "请在本机配置知乎 Access Secret。",
    "auth_failed": "知乎鉴权失败。请检查本机 Access Secret 和能力授权。",
    "keychain_unavailable": "知乎 CLI 无法读取系统凭证库。",
    "rate_limited": "知乎接口调用受限，请在开放平台查看频率限制和剩余额度。",
    "quota_exhausted": "该知乎接口今日免费额度已用完，北京时间 00:00 重置。请查看开放平台用量统计。",
    "quota_unavailable": "无法确认该知乎接口的剩余额度，已暂停请求。请查看开放平台用量统计。",
    "quota_storage_error": "无法保存知乎调用统计，已暂停请求。请检查本地统计数据库。",
    "timeout": "等待知乎响应超时。",
    "network_error": "知乎请求连接异常，未能完成。",
    "invalid_request": "知乎 CLI 或服务端拒绝了请求参数。",
    "invalid_json": "知乎 CLI 返回了无法读取的 JSON。",
    "invalid_format": "知乎返回的数据结构与当前接口契约不符。",
    "cli_unavailable": "无法启动项目本地的知乎 CLI 0.6.3。",
    "upstream_error": "知乎接口调用失败。",
}
ERROR_CODES = {
    "AUTH_REQUIRED": "auth_required",
    "AUTH_INVALID": "auth_failed",
    "ENV_SHADOWS_KEYCHAIN": "auth_failed",
    "KEYCHAIN_UNAVAILABLE": "keychain_unavailable",
    "20001": "auth_failed",
    "30001": "rate_limited",
    "30002": "quota_exhausted",
    "NETWORK_ERROR": "network_error",
    "TIMEOUT": "timeout",
    "10001": "invalid_request",
    "401": "auth_failed",
    "403": "auth_failed",
    "429": "rate_limited",
}
EXIT_ERRORS = {
    2: "invalid_request", 3: "auth_failed", 4: "rate_limited",
    5: "network_error", 7: "keychain_unavailable", 8: "cli_unavailable",
}


class ZhihuError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(ERROR_MESSAGES[code])


class VoiceAnswerBudget:
    def __init__(self, seconds: float):
        self.deadline = perf_counter() + seconds
        self.cancelled = Event()


voice_answer_budget: ContextVar[VoiceAnswerBudget | None] = ContextVar("voice_answer_budget", default=None)


def read_mode(settings: Mapping[str, str | None] | None = None) -> str:
    default = "mock" if settings is None else settings.get("ZHIHU_MODE", "mock")
    mode = os.environ.get("ZHIHU_MODE", default)
    if mode not in ("mock", "live"):
        raise ValueError("ZHIHU_MODE 必须为 mock 或 live。")
    return mode


def read_answer_model(settings=None) -> str:
    default = DEFAULT_ANSWER_MODEL if settings is None else settings.get("ZHIHU_ANSWER_MODEL", DEFAULT_ANSWER_MODEL)
    model = os.environ.get("ZHIHU_ANSWER_MODEL", default)
    if model not in ANSWER_MODELS:
        raise ValueError("ZHIHU_ANSWER_MODEL 必须为 zhida-fast-1p5、zhida-thinking-1p5 或 zhida-agent。")
    return model


def read_voice_answer_timeout(settings=None) -> float:
    default = DEFAULT_VOICE_ANSWER_TIMEOUT if settings is None else settings.get(
        "ZHIHU_VOICE_ANSWER_TIMEOUT", DEFAULT_VOICE_ANSWER_TIMEOUT,
    )
    try:
        seconds = float(os.environ.get("ZHIHU_VOICE_ANSWER_TIMEOUT", default))
    except (TypeError, ValueError):
        seconds = 0
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("ZHIHU_VOICE_ANSWER_TIMEOUT 必须为有限的正秒数。")
    return seconds


def remaining_voice_time() -> float | None:
    budget = voice_answer_budget.get()
    if budget is None:
        return None
    remaining = budget.deadline - perf_counter()
    if budget.cancelled.is_set() or remaining <= 0:
        raise ZhihuError("timeout")
    return remaining


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ZhihuError("invalid_format")
    return value


def _array(value: object) -> list:
    if not isinstance(value, list):
        raise ZhihuError("invalid_format")
    return value


def _text(value: object, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ZhihuError("invalid_format")
    return value


def _safe_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return bool(
            url.scheme == "https" and url.hostname and url.username is None and url.port != 0
            and not any(char.isspace() or ord(char) < 32 for char in value)
        )
    except ValueError:
        return False


def _source_url(value: object) -> str:
    url = _text(value)
    if len(url) > 2048 or not _safe_url(url):
        raise ZhihuError("invalid_format")
    return url


def _content_data(payload: dict) -> dict:
    code = payload.get("Code")
    if type(code) is not int or code != 0:
        raise ZhihuError("invalid_format")
    return _object(payload.get("Data"))


def _excerpt(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def parse_hot(payload: dict) -> dict:
    data = _content_data(payload)
    items = []
    for rank, raw in enumerate(_array(data.get("Items"))[:5], start=1):
        item = _object(raw)
        title = _excerpt(_text(item.get("Title")), 160)
        items.append({
            "rank": rank,
            "title": title,
            "summary": _excerpt(_text(item.get("Summary"), allow_empty=True), 140),
            "source": {"title": title, "url": _source_url(item.get("Url")), "type": "zhihu_hot"},
        })
    return {"status": "ok" if items else "no_match", "items": items}


def parse_answer(payload: dict) -> dict:
    choices = _array(payload.get("choices"))
    if not choices:
        raise ZhihuError("invalid_format")
    choice = _object(choices[0])
    message = _object(choice.get("message"))
    if message.get("role") != "assistant" or choice.get("finish_reason") != "stop":
        raise ZhihuError("invalid_format")
    answer = _text(message.get("content")).strip()
    # Keep links supplied by Zhida, including links after the display excerpt.
    urls = dict.fromkeys(re.findall(r"""https://[^\s<>()\[\]"'`，。；、]+""", answer))
    links = [url for url in urls if len(url) <= 2048 and _safe_url(url)][:8]
    conclusion = next(line.strip() for line in answer.splitlines() if line.strip())
    return {
        "status": "ok",
        "answer": answer if len(answer) <= 2400 else answer[:2399].rstrip() + "…",
        "conclusion_excerpt": _excerpt(conclusion, 220),
        "truncated": len(answer) > 2400,
        "sources": [{"url": url, "type": "zhida_answer_link"} for url in links],
    }


def parse_search(payload: dict) -> dict:
    data = _content_data(payload)
    items = []
    for raw in _array(data.get("Items"))[:5]:
        item = _object(raw)
        items.append({
            "type": "community_excerpt",
            "text": _excerpt(_text(item.get("ContentText"), allow_empty=True), 420),
            "source": {
                "id": _text(item.get("ContentID")),
                "title": _excerpt(_text(item.get("Title")), 160),
                "type": _text(item.get("ContentType")),
                "author": _excerpt(_text(item.get("AuthorName"), allow_empty=True), 100),
                "url": _source_url(item.get("Url")),
            },
        })
    result = {"status": "ok" if items else "no_match", "items": items}
    if not items:
        result["message"] = _text(
            data.get("EmptyReason", ""), allow_empty=True
        ) or "知乎搜索没有返回匹配内容。"
    return result


def _error_code(payload: dict, exit_code: int) -> str | None:
    code = payload.get("Code")
    error = payload.get("error")
    if isinstance(error, dict):
        nested_code = error.get("code")
        if isinstance(nested_code, (int, str)) and str(nested_code) in ERROR_CODES:
            return ERROR_CODES[str(nested_code)]
    if isinstance(code, (int, str)) and str(code) in ERROR_CODES:
        return ERROR_CODES[str(code)]
    if exit_code or code not in (None, 0) or payload.get("ok") is False or error is not None:
        return EXIT_ERRORS.get(exit_code, "upstream_error")
    return None


def _redact(value: object, secret: str) -> object:
    if isinstance(value, str):
        return value.replace(secret, "[redacted]")
    if isinstance(value, list):
        return [_redact(item, secret) for item in value]
    if isinstance(value, dict):
        return {key: _redact(item, secret) for key, item in value.items()}
    return value


def _reject_json_constant(_value: str):
    raise ValueError("Invalid JSON constant")


class ZhihuClient:
    quota = None

    def hot(self) -> dict:
        return self.fetch("hot", parse_hot)

    def answer(self, question: str, *, model: str | None = None) -> dict:
        return self.fetch("answer", parse_answer, question, model=model)

    def search(self, query: str) -> dict:
        return self.fetch("search", parse_search, query)

    def fetch(self, operation, parser, query=None, *, model=None):
        payload = self.request(operation, query, model=model)
        metrics = current_metrics.get()
        started = perf_counter()
        try:
            return parser(payload)
        finally:
            if metrics is not None:
                metrics.parse_ms += (perf_counter() - started) * 1000

    def request(self, operation: str, query: str | None = None, *, model: str | None = None) -> dict:
        guard = self.quota.reserve(operation) if self.quota is not None and operation != "quota" else nullcontext()
        with guard:
            return self._request(operation, query, model=model)

    def _request(self, operation, query, *, model):
        if operation == "quota":
            args = ["quota"]
            for api_id in QUOTA_IDS.values():
                args.extend(("--api-id", api_id))
            timeout = 5
        else:
            args, timeout = COMMANDS[operation]
        command = [str(CLI), *args]
        label = operation
        if operation == "answer":
            try:
                model = read_answer_model() if model is None else model
                if model not in ANSWER_MODELS:
                    raise ValueError
            except ValueError:
                raise ZhihuError("invalid_request") from None
            command.extend(("--model", model, "--output", "json"))
            label = f"{operation}/{model}"
            if model == DEFAULT_ANSWER_MODEL:
                timeout = 25
        env = os.environ.copy()
        env.pop("MCP_ENDPOINT", None)
        remaining = remaining_voice_time()
        process_timeout = timeout + 3
        if remaining is not None:
            process_timeout = min(process_timeout, remaining)
            timeout = min(timeout, max(1, int(remaining)))
        command.extend(("--timeout", f"{timeout}s"))
        if query is not None:
            command.append(f"--query={query}")
        started = perf_counter()
        metrics = current_metrics.get()
        exit_code = None
        try:
            process = subprocess.run(
                command, cwd=ROOT, env=env, shell=False, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                encoding="utf-8-sig", timeout=process_timeout,
            )
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            raise ZhihuError("timeout") from None
        except UnicodeError:
            raise ZhihuError("invalid_json") from None
        except OSError:
            raise ZhihuError("cli_unavailable") from None
        finally:
            elapsed = perf_counter() - started
            if metrics is not None and operation != "quota":
                metrics.cli_ms += elapsed * 1000
            logger.info(
                "知乎 CLI 请求尝试：%s（耗时 %.1f 秒，退出码 %s）",
                label, elapsed, exit_code if exit_code is not None else "未取得",
            )
        started = perf_counter()
        try:
            return self.decode(process, env.get("ZHIHU_ACCESS_SECRET"))
        finally:
            if metrics is not None and operation != "quota":
                metrics.parse_ms += (perf_counter() - started) * 1000

    @staticmethod
    def decode(process, secret):
        try:
            payload = json.loads(process.stdout, parse_constant=_reject_json_constant)
        except (ValueError, RecursionError):
            fallback = EXIT_ERRORS.get(process.returncode, "invalid_json")
            raise ZhihuError(fallback) from None
        if not isinstance(payload, dict) and process.returncode:
            raise ZhihuError(EXIT_ERRORS.get(process.returncode, "upstream_error"))
        payload = _object(payload)
        code = _error_code(payload, process.returncode)
        if code:
            raise ZhihuError(code)
        return _redact(payload, secret) if secret else payload
