import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from processing.normalization import numeric, integer
def parse_response(payload):
    if not isinstance(payload, dict):
        raise ValueError("API 回傳並非 JSON 物件")

    rows = payload.get("Data")

    if not isinstance(rows, list):
        raise ValueError("API 回傳缺少有效 Data 欄位")

    grouped = {}

    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            raise ValueError(f"無法辨識持股資料列：{row}")

        day = pd.to_datetime(row[0]).date()

        record = {
            "代號": str(row[1]).strip(),
            "名稱": (str(row[2]).strip() if row[2] is not None else "") or str(row[1]).strip(),
            "權重": numeric(row[3]),
            "持有數": integer(row[4]),
            "持股增減": 0,
        }

        grouped.setdefault(day, []).append(record)

    result = {}

    for day, records in grouped.items():
        frame = pd.DataFrame(records)

        if frame["代號"].duplicated().any():
            raise ValueError(f"{day} 存在重複持股代號")

        frame = frame.sort_values(
            "權重",
            ascending=False,
            kind="stable",
        ).reset_index(drop=True)

        result[day] = frame

    return result


