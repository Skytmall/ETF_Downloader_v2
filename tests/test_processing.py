import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from processing.raw import parse_response
from processing.diff import build_diff
from processing.schema import DIFF_SCHEMA
from storage.parquet import write_frame,read_frame
from tempfile import TemporaryDirectory
x=parse_response({'Data':[['2025/01/02','A','','','10','股'],['2025/01/03','A','A','1.5','20','股']]})
a,b=x.values(); d=build_diff(a,b); assert d.iloc[0]['持股增減']==10 and d.iloc[0]['權重增減']==1.5
with TemporaryDirectory() as tmp:
    p=Path(tmp)/'test.parquet'; write_frame(d,p,DIFF_SCHEMA); assert len(read_frame(p))==1
print('Raw / Diff / Parquet: PASS')
