import pyarrow as pa
RAW_SCHEMA = pa.schema([
    ("代號", pa.large_string()),
    ("名稱", pa.large_string()),
    ("權重", pa.float64()),
    ("持有數", pa.int64()),
    ("持股增減", pa.int64()),
])

DIFF_SCHEMA = pa.schema([
    ("代號", pa.large_string()),
    ("名稱", pa.large_string()),
    ("目前權重", pa.float64()),
    ("權重增減", pa.float64()),
    ("昨日股數", pa.int64()),
    ("今日股數", pa.int64()),
    ("持股增減", pa.int64()),
    ("狀態", pa.large_string()),
])


