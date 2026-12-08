"""双模式线程安全定时巡检调度器：支持「按间隔循环」与「每天固定钟点」。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Optional

from .models import normalize_daily_times


def compute_next_daily_timestamp(daily_times: list[str], now_dt: Optional[datetime] = None) -> float:
    """给定 HH:MM 列表，计算下一次最早的触发 Unix 时间戳。"""
    now = now_dt or datetime.now()
    valid = normalize_daily_times(daily_times)
    candidates: list[datetime] = []

    for hm in valid:
        hh, mm = (int(x) for x in hm.split(":"))
        today_slot = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if today_slot > now + timedelta(seconds=5):
            candidates.append(today_slot)
        else:
            candidates.append(today_slot + timedelta(days=1))

    return min(candidates).timestamp()


class CrawlScheduler:
    """后台定时调度器：支持按分钟间隔循环或按每天多个固定钟点触发。"""

    def __init__(self, trigger_fn: Callable[[], None]) -> None:
        self._trigger_fn = trigger_fn
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._enabled = False
        self._mode = "interval"
        self._interval_minutes = 180
        self._daily_times: list[str] = ["09:00", "21:00"]
        self._next_run_ts: Optional[float] = None
        self._thread = threading.Thread(target=self._loop, name="CrawlScheduler", daemon=True)
        self._thread.start()

    def configure(
        self,
        enabled: bool,
        interval_minutes: int = 180,
        mode: str = "interval",
        daily_times: Optional[list[str]] = None,
    ) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._mode = mode if mode in ("interval", "daily_times") else "interval"
            self._interval_minutes = max(15, int(interval_minutes))
            self._daily_times = normalize_daily_times(daily_times if daily_times is not None else self._daily_times)
            self._next_run_ts = self._calc_next_ts_locked() if self._enabled else None
        self._wake_event.set()

    def _calc_next_ts_locked(self) -> float:
        if self._mode == "daily_times":
            return compute_next_daily_timestamp(self._daily_times)
        return time.time() + self._interval_minutes * 60

    def reset_countdown(self) -> None:
        """手动抓取完成后重置下一次定时倒计时（固定钟点模式下自动指向下一个未到时刻）。"""
        with self._lock:
            if self._enabled:
                self._next_run_ts = self._calc_next_ts_locked()
        self._wake_event.set()

    def get_status(self) -> dict[str, object]:
        with self._lock:
            now = time.time()
            remaining = 0
            next_run_str = ""
            if self._enabled and self._next_run_ts:
                remaining = max(0, int(self._next_run_ts - now))
                next_run_str = datetime.fromtimestamp(self._next_run_ts).strftime("%Y-%m-%d %H:%M:%S")
            return {
                "enabled": self._enabled,
                "mode": self._mode,
                "interval_minutes": self._interval_minutes,
                "daily_times": list(self._daily_times),
                "remaining_seconds": remaining,
                "next_run_at": next_run_str,
            }

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.clear()
            with self._lock:
                enabled = self._enabled
                next_ts = self._next_run_ts

            if not enabled or next_ts is None:
                self._wake_event.wait(timeout=30.0)
                continue

            wait_sec = next_ts - time.time()
            if wait_sec > 0:
                self._wake_event.wait(timeout=min(wait_sec, 15.0))
                continue

            # 到点触发抓取，并提前推进下一次计划时刻（至少间隔 65 秒防同一分钟重复触发）
            with self._lock:
                if self._enabled:
                    if self._mode == "daily_times":
                        self._next_run_ts = compute_next_daily_timestamp(
                            self._daily_times,
                            now_dt=datetime.now() + timedelta(seconds=65),
                        )
                    else:
                        self._next_run_ts = time.time() + self._interval_minutes * 60
            try:
                self._trigger_fn()
            except Exception:
                pass
