"""Protect the three business endpoints using the official daily quota API."""

import logging
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic, perf_counter

from request_metrics import current_metrics
from zhihu_client import QUOTA_IDS, ZhihuError, remaining_voice_time

BEIJING = timezone(timedelta(hours=8))
logger = logging.getLogger(__name__)


def beijing_day():
    return datetime.now(BEIJING).date().isoformat()


def parse_quota(payload):
    rows = payload.get("Data")
    if type(payload.get("Code")) is not int or payload["Code"] != 0 or not isinstance(rows, list):
        raise ZhihuError("quota_unavailable")
    quotas = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ZhihuError("quota_unavailable")
        api_id = row.get("APIID")
        if api_id not in QUOTA_IDS.values():
            continue
        total, used, remaining = (row.get(key) for key in ("TotalQuota", "TotalUsed", "RemainingQuota"))
        if (
            any(type(value) is not int or value < 0 for value in (total, used, remaining))
            or remaining > total or api_id in quotas
        ):
            raise ZhihuError("quota_unavailable")
        quotas[api_id] = (total, used, remaining)
    return quotas


class DailyQuota:
    def __init__(self, path, fetch, *, day=beijing_day, clock=monotonic):
        self.path = path
        self.fetch = fetch
        self.day = day
        self.clock = clock
        self.lock = Lock()
        self.snapshot_day = None
        self.refresh_at = 0
        self.error = None
        self.remaining = {}
        self.inflight = dict.fromkeys(QUOTA_IDS.values(), 0)
        self.backoff = {}

    def refresh(self, day):
        if day == self.snapshot_day and self.clock() < self.refresh_at:
            return
        try:
            quotas = parse_quota(self.fetch())
            if self.day() != day:
                raise ZhihuError("quota_unavailable")
            remaining_voice_time()
        except ZhihuError as error:
            remaining_voice_time()
            self.snapshot_day = day
            self.remaining.clear()
            self.error = error.code
            self.refresh_at = self.clock() + 10
            return
        self.snapshot_day = day
        self.remaining.clear()
        self.error = None
        for api_id, (total, used, remaining) in quotas.items():
            # A concurrent business call may not be reflected by the snapshot yet.
            self.remaining[api_id] = max(0, remaining - self.inflight[api_id])
            logger.info("zhihu_quota api_id=%s day=%s total=%d used=%d remaining=%d",
                        api_id, day, total, used, remaining)
        self.refresh_at = self.clock() + 300

    def record(self, day, api_id):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            remaining = remaining_voice_time()
            busy_timeout = 2 if remaining is None else min(2, remaining)
            with closing(sqlite3.connect(self.path, timeout=busy_timeout)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS daily_calls (
                    day TEXT NOT NULL, api_id TEXT NOT NULL, attempts INTEGER NOT NULL,
                    PRIMARY KEY (day, api_id)
                )""")
                db.execute("""INSERT INTO daily_calls VALUES (?, ?, 1)
                    ON CONFLICT(day, api_id) DO UPDATE SET attempts=attempts+1""", (day, api_id))
                db.execute("DELETE FROM daily_calls WHERE day < date(?, '-30 days')", (day,))
                attempts = db.execute(
                    "SELECT attempts FROM daily_calls WHERE day=? AND api_id=?", (day, api_id)
                ).fetchone()[0]
                remaining_voice_time()
        except (OSError, sqlite3.Error):
            remaining_voice_time()
            raise ZhihuError("quota_storage_error") from None
        logger.info("zhihu_attempt api_id=%s day=%s local_attempts=%d", api_id, day, attempts)

    @contextmanager
    def reserve(self, operation):
        api_id = QUOTA_IDS[operation]
        started = perf_counter()
        metrics = current_metrics.get()
        try:
            with self.lock:
                remaining_voice_time()
                day = self.day()
                if self.clock() < self.backoff.get(api_id, 0):
                    raise ZhihuError("rate_limited")
                self.refresh(day)
                if self.error:
                    raise ZhihuError(self.error)
                if api_id not in self.remaining:
                    raise ZhihuError("quota_unavailable")
                if self.remaining[api_id] <= 0:
                    raise ZhihuError("quota_exhausted")
                self.record(day, api_id)
                self.remaining[api_id] -= 1
                self.inflight[api_id] += 1
        finally:
            if metrics is not None:
                metrics.quota_ms += (perf_counter() - started) * 1000
        try:
            yield
        except ZhihuError as error:
            with self.lock:
                if error.code == "rate_limited":
                    self.backoff[api_id] = self.clock() + 30
                if error.code == "quota_exhausted" and self.snapshot_day == day:
                    self.remaining[api_id] = 0
                if error.code in {"auth_failed", "auth_required", "keychain_unavailable"}:
                    self.error = error.code
                    self.refresh_at = self.clock() + 10
            raise
        finally:
            with self.lock:
                self.inflight[api_id] -= 1
