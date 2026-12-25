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
from core.calendar import sessions as calendar_days
from processing.raw import parse_response
TOKEN_URL = "https://www.pocket.tw/api/cm/identity/token"
DATA_URL = (
    "https://www.pocket.tw/api/cm/"
    "MobileService/ashx/GetDtnoData.ashx"
)

class Cancelled(Exception):
    pass


class AccessDenied(Exception):
    pass


class PocketClient:
    def fetch(self, code, start):
        from DrissionPage import Chromium, ChromiumOptions
        from urllib.parse import (
            quote,
            urlparse,
            parse_qsl,
            urlencode,
            urlunparse,
        )
        from datetime import date
        import re

        self.checkpoint()

        elapsed = time.monotonic() - self.last_request
        self.wait_seconds(
            max(0, self.cooldown - elapsed)
        )

        browser = getattr(self, "_browser", None)
        tab = getattr(self, "_browser_tab", None)

        if browser is None:
            self.message("正在啟動 Chromium 瀏覽器")

            options = ChromiumOptions()
            options.auto_port()

            browser = Chromium(options)
            tab = browser.latest_tab

            self._browser = browser
            self._browser_tab = tab

            self.message("瀏覽器已啟動")

        page_url = (
            "https://www.pocket.tw/etf/tw/"
            + quote(str(code), safe="")
            + "/fundholding"
        )

        def check_status(status, retry_after=None):
            status = int(status)

            if status in (401, 403):
                self.cooldown = max(
                    1, self.cooldown * 2
                )
                raise AccessDenied(
                    f"{code} HTTP {status}，停止本次下載批次"
                )

            if status == 429:
                try:
                    retry_seconds = float(retry_after)
                except (TypeError, ValueError):
                    from email.utils import parsedate_to_datetime
                    from datetime import timezone
                    try:
                        retry_seconds = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        retry_seconds = 0

                self.cooldown = max(
                    1,
                    self.cooldown * 2,
                    retry_seconds,
                )

                self.message(
                    f"HTTP 429，冷卻時間調整為 "
                    f"{self.cooldown:.1f} 秒"
                )

                raise RuntimeError(
                    f"{code} 請求受到限流"
                )

            if status != 200:
                raise RuntimeError(
                    f"{code} HTTP {status}"
                )

        def decode_body(body):
            if isinstance(body, bytes):
                body = body.decode("utf-8")

            if isinstance(body, str):
                body = json.loads(body)

            return body

        initial_snapshots = {}
        if self._request_template is None:
            packet_found = None
            request_url = None
            initial_snapshots = {}

            tab.listen.start("GetDtnoData.ashx")

            try:
                self.message(
                    f"開啟持股頁面：{page_url}"
                )

                self.last_request = time.monotonic()
                tab.get(page_url, timeout=30)

                deadline = time.monotonic() + 60

                while time.monotonic() < deadline:
                    self.checkpoint()

                    packet = tab.listen.wait(
                        timeout=1,
                        raise_err=False,
                    )

                    if not packet:
                        continue

                    candidate = str(packet.url)
                    parsed = urlparse(candidate)

                    query = dict(
                        parse_qsl(
                            parsed.query,
                            keep_blank_values=True,
                        )
                    )

                    if query.get("DtNo") != "59449513":
                        continue

                    params = query.get("ParamStr", "")

                    fields = dict(
                        part.split("=", 1)
                        for part in params.split(";")
                        if "=" in part
                    )

                    if fields.get("AssignID") != str(code):
                        continue

                    response = packet.response
                    status = int(response.status)

                    self.message(
                        f"網頁持股 API HTTP {status}"
                    )

                    check_status(
                        status,
                        response.headers.get("Retry-After"),
                    )

                    initial_snapshots = parse_response(
                        decode_body(response.body)
                    )

                    packet_found = packet
                    request_url = candidate

                    self.message(
                        "網頁預設 DTRange="
                        + fields.get("DTRange", "未知")
                    )

                    break

            finally:
                tab.listen.stop()

            if packet_found is None:
                raise RuntimeError(
                    f"{code} 未取得網頁持股 API 回應"
                )

            if not initial_snapshots:
                raise RuntimeError(
                    f"{code} 網頁未回傳持股資料"
                )

            self._request_template = request_url
            self._browser_authorization = next(
                (str(v) for k, v in packet_found.request.headers.items()
                 if str(k).lower() == "authorization"), ""
            )
        else:
            request_url = self._request_template
            self.message(f"{code} 共用瀏覽器工作階段")

        anchor_date = date.today()
        if initial_snapshots:
            anchor_date = max(anchor_date, max(initial_snapshots))
        if start > anchor_date:
            return initial_snapshots
        dt_range = max(1, bisect_right(self._sessions, anchor_date)
                       - bisect_left(self._sessions, start))
        if initial_snapshots and min(initial_snapshots) <= start:
            return initial_snapshots

        parsed = urlparse(request_url)

        if (
            parsed.scheme != "https"
            or parsed.hostname != "www.pocket.tw"
            or parsed.path
            != "/api/cm/MobileService/ashx/GetDtnoData.ashx"
        ):
            raise RuntimeError(
                "持股 API 來源與預期不符"
            )

        query_items = parse_qsl(
            parsed.query,
            keep_blank_values=True,
        )

        updated_items = []
        range_found = False

        for key, value in query_items:
            if key == "ParamStr":
                value, count = re.subn(
                    r"(?i)(?<=DTRange=)\d+",
                    str(dt_range),
                    value,
                )

                range_found = count == 1
                value, assigned = re.subn(r"(?i)(?<=AssignID=)[^;]+", lambda _: str(code), value)
                if assigned != 1:
                    raise RuntimeError("持股 API 缺少 AssignID")

            updated_items.append((key, value))

        if not range_found:
            raise RuntimeError(
                "持股 API 未包含有效的 DTRange"
            )

        history_url = urlunparse(
            parsed._replace(
                query=urlencode(updated_items)
            )
        )

        # 僅使用正常網頁請求已建立的訪客授權。
        # 不將授權內容寫入日誌、檔案或快取。

        authorization = self._browser_authorization

        elapsed = time.monotonic() - self.last_request

        self.wait_seconds(
            max(0, self.cooldown - elapsed)
        )

        self.checkpoint()

        self.message(
            f"{code} 歷史資料請求 DTRange={dt_range}"
        )

        self.message(
            f"最早目標日期：{start}"
        )

        # 使用瀏覽器原生 fetch。
        # 非同步結果暫存在目前頁面的記憶體，
        # 由 Python 輪詢取得，不依賴 run_js
        # 是否會直接等待 Promise。

        start_js = """
        const url = arguments[0];
        const authorization = arguments[1];

        const headers = {};

        if (authorization) {
            headers.Authorization = authorization;
        }

        const controller = new AbortController();

        window.__etfHistoryRequest = {
            done: false,
            controller: controller,
            result: null
        };

        const state = window.__etfHistoryRequest;

        fetch(url, {
            method: "GET",
            credentials: "same-origin",
            headers: headers,
            signal: controller.signal
        })
        .then(async response => {
            state.result = {
                status: response.status,
                retryAfter:
                    response.headers.get("Retry-After"),
                body: await response.text()
            };
            state.done = true;
        })
        .catch(error => {
            state.result = {
                error: String(error)
            };
            state.done = true;
        });

        return true;
        """

        poll_js = """
        const state = window.__etfHistoryRequest;

        if (!state || !state.done) {
            return null;
        }

        return state.result;
        """

        cleanup_js = """
        const state = window.__etfHistoryRequest;

        if (state && !state.done) {
            state.controller.abort();
        }

        delete window.__etfHistoryRequest;
        return true;
        """

        result = None

        try:
            self.last_request = time.monotonic()

            tab.run_js(
                start_js,
                history_url,
                authorization,
            )

            deadline = time.monotonic() + 120

            while time.monotonic() < deadline:
                self.checkpoint()

                result = tab.run_js(poll_js)

                if result is not None:
                    break

                self.cancel_event.wait(0.2)

            if result is None:
                raise RuntimeError(
                    f"{code} 歷史資料請求逾時"
                )

        finally:
            try:
                tab.run_js(cleanup_js)
            except Exception:
                pass

            authorization = None

        if result.get("error"):
            raise RuntimeError(
                f"{code} 瀏覽器歷史請求失敗"
            )

        status = int(result["status"])

        self.message(
            f"歷史持股 API HTTP {status}"
        )

        check_status(
            status,
            result.get("retryAfter"),
        )

        body = decode_body(result["body"])
        snapshots = parse_response(body)

        if not snapshots:
            raise RuntimeError(
                f"{code} 歷史 API 未回傳有效資料"
            )

        snapshots = {**initial_snapshots, **snapshots}

        self.message(
            f"{code} 實際取得 {len(snapshots)} 個交易日"
        )

        self.message(
            f"實際期間："
            f"{min(snapshots)} ~ {max(snapshots)}"
        )

        if min(snapshots) > start:
            self.message(
                f"警告：最早回傳日期為 "
                f"{min(snapshots)}，"
                f"尚未涵蓋目標日期 {start}"
            )

        return snapshots


