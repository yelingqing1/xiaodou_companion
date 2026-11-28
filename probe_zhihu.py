"""Run one explicitly requested live CLI probe per capability and save safe samples."""

import argparse
import json
import logging
import os
from datetime import datetime, timezone

from instance_lock import AlreadyRunning, instance_lock
from zhihu_client import ANSWER_MODELS, ROOT, ZhihuError, parse_answer, parse_hot, parse_search

PARSERS = {"hot": parse_hot, "answer": parse_answer, "search": parse_search}
QUERIES = {
    "answer": "学生如何使用 AI 获得写作反馈？请保留可核查的原文链接（如有）。",
    "search": "学生 AI 写作业 观点",
}
SHARED_ERRORS = {"auth_required", "auth_failed", "keychain_unavailable", "cli_unavailable", "quota_storage_error"}
# Only known field names and invariant values may be written to disk.
FIELDS = frozenset("""
    Code Message Data Total Items Title Url ThumbnailUrl Summary
    HasMore SearchHashId EmptyReason ContentType ContentID ContentText
    CommentCount VoteUpCount AuthorName AuthorAvatar AuthorBadge AuthorBadgeText
    EditTime CommentInfoList AuthorityLevel RankingScore Content
    id object created model choices index message role reasoning_content content finish_reason
""".split())
PUBLIC_VALUES = {
    "role": {"assistant"},
    "finish_reason": {"stop"},
    "object": {"chat.completion"},
}


def sanitize_sample(value, field=""):
    if isinstance(value, dict):
        return {key: sanitize_sample(item, key) for key, item in value.items() if key in FIELDS}
    if isinstance(value, list):
        return [sanitize_sample(item, field) for item in value]
    if isinstance(value, str):
        if value in PUBLIC_VALUES.get(field, ()):
            return value
        if not value.strip():
            return ""
        if field == "Url" and value.startswith("https://"):
            return "https://example.invalid/source"
        return "脱敏样例"
    if type(value) in (int, float):
        return type(value)(0)
    return value


def measure(operations, compare_models):
    from zhihu_mcp import ask_zhihu_zhida, get_zhihu_hot, search_zhihu

    tools = {"hot": get_zhihu_hot, "answer": ask_zhihu_zhida, "search": search_zhihu}
    os.environ["ZHIHU_MODE"] = "live"
    failed = False
    for operation in operations:
        models = ANSWER_MODELS if operation == "answer" and compare_models else (None,)
        for model in models:
            if model is not None:
                os.environ["ZHIHU_ANSWER_MODEL"] = model
            query = (QUERIES[operation],) if operation in QUERIES else ()
            result = tools[operation](*query)
            if result["success"]:
                tools[operation](*query)  # The same request should be a free cache hit.
            else:
                failed = True
                if result["error"]["code"] in SHARED_ERRORS:
                    return 1
    return int(failed)


def capture(operations, client):
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = ROOT / ".local" / "zhihu-live-fixtures" / timestamp
    failed = False
    for count, operation in enumerate(operations, 1):
        print(f"知乎 CLI 请求尝试 {count}：{operation}", flush=True)
        try:
            payload = client.request(operation, QUERIES.get(operation))
        except ZhihuError as error:
            print(f"{operation} 失败（{error.code}）：{error}")
            failed = True
            if error.code in SHARED_ERRORS:
                break
            continue
        destination.mkdir(parents=True, exist_ok=True)
        sample = destination / f"{operation}.json"
        sample.write_text(
            json.dumps(sanitize_sample(payload), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            parsed = PARSERS[operation](payload)
        except ZhihuError as error:
            print(f"{operation} 结构校验失败（{error.code}）。脱敏结构样本：{sample}")
            failed = True
        else:
            size = len(parsed.get("items", parsed.get("sources", [])))
            label = "回答内链接" if operation == "answer" else "条目"
            print(f"{operation} 结构校验通过，{label} {size}。脱敏结构样本：{sample}")
    print(f"合计处理 {count} 项探测。CLI 启动与实际业务用量分别见 stderr 和开放平台用量统计。")
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description="实际调用知乎，保存脱敏样本或记录工具耗时。")
    parser.add_argument("operation", choices=[*PARSERS, "all"])
    parser.add_argument("--measure", action="store_true", help="调用工具并记录耗时，成功后测一次缓存命中")
    parser.add_argument("--compare-models", action="store_true", help="用同一道题各测一次直答三个档位")
    args = parser.parse_args()
    if args.compare_models and (not args.measure or args.operation not in {"all", "answer"}):
        parser.error("--compare-models 需要与 all 或 answer 的 --measure 一起使用。")
    operations = ("hot", "search", "answer") if args.operation == "all" else (args.operation,)
    from zhihu_mcp import client, configure_live_client

    logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
    try:
        with instance_lock(ROOT / ".local" / "xiaodou" / "live.lock"):
            configure_live_client()
            if args.measure:
                return measure(operations, args.compare_models)
            return capture(operations, client)
    except AlreadyRunning:
        logging.error("请先停止项目内正在运行的 Live MCP 服务。")
        return 1
    except ValueError:
        logging.error("请检查 ZHIHU_ANSWER_MODEL 配置。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
