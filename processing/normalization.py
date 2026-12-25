import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
def numeric(value):
    return float(str(value).replace(",", "").replace("%", "").strip() or "0") if value is not None else 0.0


def integer(value):
    from decimal import Decimal

    number = Decimal(str(value).replace(",", "").strip())

    if number != number.to_integral_value():
        raise ValueError(f"非整數持股數：{value}")

    return int(number)


