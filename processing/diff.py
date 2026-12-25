from processing.schema import DIFF_SCHEMA
import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
def build_diff(old, new):
    old = old.set_index("代號")
    new = new.set_index("代號")

    records = []

    for code in new.index.union(old.index, sort=False):
        exists_old = code in old.index
        exists_new = code in new.index

        a = old.loc[code] if exists_old else None
        b = new.loc[code] if exists_new else None

        old_qty = int(a["持有數"]) if exists_old else 0
        new_qty = int(b["持有數"]) if exists_new else 0

        old_weight = float(a["權重"]) if exists_old else 0.0
        new_weight = float(b["權重"]) if exists_new else 0.0

        change = new_qty - old_qty

        if not exists_old:
            status = "建倉"
        elif not exists_new:
            status = "清倉"
        elif change > 0:
            status = "調升"
        elif change < 0:
            status = "調降"
        else:
            status = "維持"

        records.append({
            "代號": str(code),
            "名稱": str(b["名稱"] if exists_new else a["名稱"]),
            "目前權重": new_weight,
            "權重增減": round(new_weight - old_weight, 2),
            "昨日股數": old_qty,
            "今日股數": new_qty,
            "持股增減": change,
            "狀態": status,
        })

    return pd.DataFrame(
        records,
        columns=DIFF_SCHEMA.names
    ).sort_values(
        "目前權重",
        ascending=False,
        kind="stable",
    ).reset_index(drop=True)


