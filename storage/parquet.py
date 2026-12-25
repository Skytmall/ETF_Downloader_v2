from core.paths import RAW
import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
def cache_path(folder, code, day):
    kind = "raw" if Path(folder).name == RAW.name else "diff"
    return folder / f"{code}_{day:%Y%m%d}_{kind}.parquet"


def read_frame(path):
    return pq.read_table(path).to_pandas()


def write_frame(frame, path, schema):
    table = pa.Table.from_pandas(
        frame[schema.names],
        schema=schema,
        preserve_index=False,
        safe=True,
    )
    temp = path.with_suffix(".tmp")

    try:
        pq.write_table(
            table,
            temp,
            compression="snappy",
            version="2.6",
        )
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


