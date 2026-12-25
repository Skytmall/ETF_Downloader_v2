from core.paths import RAW, DIFF
from core.calendar import previous_session
from storage.parquet import cache_path, read_frame, write_frame
from processing.schema import RAW_SCHEMA, DIFF_SCHEMA
from processing.diff import build_diff
from processing.normalization import numeric

def normalize_frame(frame):
    frame=frame.copy(); frame["權重"]=frame["權重"].map(lambda x: numeric(None if x!=x else x)); frame["名稱"]=frame["名稱"].fillna(""); frame["名稱"]=frame["名稱"].where(frame["名稱"].str.strip()!="",frame["代號"]); return frame

def reprocess(code,days,write=False):
    for day in days:
        prior=previous_session(day); a=cache_path(RAW,code,prior); b=cache_path(RAW,code,day)
        if not a.exists() or not b.exists(): print(code,day,"missing Raw"); continue
        old,new=normalize_frame(read_frame(a)),normalize_frame(read_frame(b)); result=build_diff(old,new)
        if write:
            write_frame(old,a,RAW_SCHEMA); write_frame(new,b,RAW_SCHEMA); write_frame(result,cache_path(DIFF,code,day),DIFF_SCHEMA)
        print(code,day,len(result),"written" if write else "preview")
