"""Timing for a single tool call, shared by the tool and its CLI client."""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class RequestMetrics:
    cache: str = "none"
    model: str = "-"
    cli_ms: float = 0
    parse_ms: float = 0
    quota_ms: float = 0


current_metrics: ContextVar[RequestMetrics | None] = ContextVar("request_metrics", default=None)
