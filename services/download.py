import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from core.paths import RAW, DIFF
from core.calendar import sessions as calendar_days
from storage.parquet import cache_path, read_frame, write_frame
from processing.schema import RAW_SCHEMA, DIFF_SCHEMA
from processing.diff import build_diff
from sources.pocket.client import PocketClient, Cancelled, AccessDenied
class DownloadService(PocketClient):
    def __init__(self, codes, start, end, rebuild, cooldown, log, progress, completed):
        self.data_raw, self.data_diff = RAW, DIFF
        self.log = log
        self.progress = progress
        self.completed = completed

        self.codes = codes
        self.start_date = start
        self.end_date = end
        self.rebuild = rebuild
        self.base_cooldown = cooldown
        self.cooldown = cooldown

        self.cancel_event = threading.Event()
        self.pause_event = threading.Event()

        self.session = requests.Session()
        self.token = None
        self.last_request = 0.0
        self.failed = []
        self._request_template = None
        self._browser_authorization = ""


    def message(self, text):
        self.log.emit(f"[{datetime.now():%H:%M:%S}] {text}")


    def checkpoint(self):
        while self.pause_event.is_set():
            if self.cancel_event.wait(0.1):
                raise Cancelled()

        if self.cancel_event.is_set():
            raise Cancelled()


    def wait_seconds(self, seconds):
        end = time.monotonic() + seconds

        while time.monotonic() < end:
            self.checkpoint()
            self.cancel_event.wait(
                min(0.1, max(0, end - time.monotonic()))
            )


    def process_test_download(self, code, targets, snapshots):
        tick = time.monotonic()
        present = [d for d in targets if d in snapshots]
        missing = [d for d in targets if d not in snapshots]
        diff_missing = []
        generated = 0
        for day in self._days:
            self.checkpoint()
            prior = self._previous.get(day)
            if prior not in snapshots or day not in snapshots:
                diff_missing.append(day)
                continue
            build_diff(snapshots[prior], snapshots[day])
            generated += 1
        self.message(f"{code} 測試：取得 Raw {len(present)}/{len(targets)} 日（含前置日），持股 {sum(len(snapshots[d]) for d in present)} 筆，記憶體 Diff {generated}/{len(self._days)} 日，計算耗時 {time.monotonic()-tick:.2f}s，快取寫入 0 個")
        if missing:
            self.message("未取得 Raw：" + ", ".join(map(str, missing)))
        if diff_missing:
            self.message("無法計算 Diff：" + ", ".join(map(str, diff_missing)))
        return bool(missing or diff_missing)

    def process(self, code, targets, snapshots):
        days = self._days
        changed = set()
        started = time.monotonic()
        def save_raw(day):
            self.checkpoint()
            write_frame(snapshots[day], cache_path(self.data_raw, code, day), RAW_SCHEMA)
            return day
        # Finish Raw before computing any dependent Diff.
        with ThreadPoolExecutor(max_workers=self._io_workers) as pool:
            for day in pool.map(save_raw, (d for d in targets if d in snapshots)):
                changed.add(day)
        raw_elapsed = time.monotonic() - started
        started = time.monotonic()
        affected = set(days)
        for day in changed:
            following = self._next.get(day)
            if following and cache_path(self.data_raw, code, following).exists():
                affected.add(following)
        generated = 0
        # Only use downloaded frames actually committed to disk; existing Raw
        # in fill mode remains authoritative. Keep one previous frame in memory.
        @lru_cache(maxsize=2)
        def frame(day):
            if day in changed:
                return snapshots[day]
            return read_frame(cache_path(self.data_raw, code, day))
        for day in sorted(affected):
            self.checkpoint()
            prior = self._previous.get(day)
            if prior is None:
                continue
            diff_path = cache_path(self.data_diff, code, day)
            if not (self.rebuild or not diff_path.exists() or day in changed or prior in changed):
                continue
            if not cache_path(self.data_raw, code, prior).exists() or not cache_path(self.data_raw, code, day).exists():
                continue
            result = build_diff(frame(prior), frame(day))
            write_frame(result, diff_path, DIFF_SCHEMA)
            generated += 1
        diff_elapsed = time.monotonic() - started
        raw_missing = sum(not cache_path(self.data_raw, code, d).exists() for d in days)
        diff_missing = sum(not cache_path(self.data_diff, code, d).exists() for d in days)
        unrefreshed = len(set(targets) - changed)
        self.message(f"{code} Raw 寫入 {len(changed)} 日 ({raw_elapsed:.2f}s)，Diff 寫入 {generated} 日 ({diff_elapsed:.2f}s)，Raw 未取得 {raw_missing} 日，Diff 缺少 {diff_missing} 日，未完成更新 {unrefreshed} 日")
        for label, folder in [("Raw", self.data_raw), ("Diff", self.data_diff)]:
            missing = [str(d) for d in days if not cache_path(folder, code, d).exists()]
            if missing: self.message(label + " missing: " + ", ".join(missing))
        return bool(raw_missing or diff_missing or unrefreshed)


    def run(self):
        if hasattr(self,'exact'):
            from services.exact import run_exact
            return run_exact(self)
        pending = None
        completed = 0
        started = time.monotonic()
        self._io_workers = min(4, os.cpu_count() or 1)
        def finish_pending():
            nonlocal pending, completed
            if pending is None:
                return
            code, future = pending
            pending = None
            try:
                if future.result():
                    self.failed.append(code)
            except Cancelled:
                self.failed.append(code)
            except Exception as exc:
                self.failed.append(code)
                self.message(f"{code} 快取處理失敗：{type(exc).__name__}: {exc}")
            completed += 1
            self.progress.emit(completed, len(self.codes))
        try:
            self._sessions = calendar_days(self.start_date - timedelta(days=40), max(self.end_date, date.today()) + timedelta(days=40))
            self._previous = dict(zip(self._sessions[1:], self._sessions[:-1]))
            self._next = dict(zip(self._sessions[:-1], self._sessions[1:]))
            self._days = [d for d in self._sessions if self.start_date <= d <= self.end_date]
            if not self._days:
                self.message("指定期間無交易日")
                return
            boundary = self._previous.get(self._days[0])
            required = ([boundary] if boundary else []) + self._days
            self.message(f"交易日曆已建立，Raw 寫入執行緒：{self._io_workers}")
            with ThreadPoolExecutor(max_workers=1) as pipeline:
                try:
                    for index, code in enumerate(self.codes):
                        self.checkpoint()
                        self.message(f"開始下載 {code}")
                        targets = required if self.rebuild or getattr(self, "test_download", False) else [d for d in required if not cache_path(self.data_raw, code, d).exists()]
                        try:
                            tick = time.monotonic()
                            snapshots = self.fetch(code, min(targets)) if targets else {}
                            self.message(f"{code} 下載及解析耗時 {time.monotonic()-tick:.2f}s")
                        except Cancelled:
                            raise
                        except AccessDenied as exc:
                            self.failed.extend(self.codes[index:])
                            self.message(str(exc))
                            break
                        except Exception as exc:
                            self.failed.append(code)
                            # Do not print browser exception contents that may contain credentials.
                            detail = traceback.format_exc() if isinstance(exc, (ValueError, ArithmeticError)) else (str(exc) if type(exc) is RuntimeError else type(exc).__name__)
                            if self._browser_authorization:
                                detail = detail.replace(self._browser_authorization, "[REDACTED]")
                            self.message(f"{code} 下載失敗：{detail}")
                            completed += 1
                            self.progress.emit(completed, len(self.codes))
                            continue
                        finish_pending()
                        self.checkpoint()
                        pending = (code, pipeline.submit(self.process_test_download if getattr(self, "test_download", False) else self.process, code, targets, snapshots))
                finally:
                    finish_pending()
        except Cancelled:
            self.message("任務已取消，保留已完成資料")
        except Exception as exc:
            self.failed.extend(self.codes)
            self.message(f"任務失敗：{type(exc).__name__}")
        finally:
            self._browser_authorization = ""
            self.session.close()
            if getattr(self, "_browser", None):
                try: self._browser.quit()
                except Exception: pass
            self.message(f"批次總耗時 {time.monotonic()-started:.2f}s")
            self.completed.emit(list(dict.fromkeys(self.failed)))


