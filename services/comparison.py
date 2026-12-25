import sys, json, time, threading, traceback, os
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from core.paths import RAW, DIFF
class ComparisonService:

    def __init__(self, old_raw, old_diff, log):
        self.log = log
        self.pairs = [
            (Path(old_raw), RAW),
            (Path(old_diff), DIFF),
        ]

    def run(self):
        import csv, sqlite3, hashlib, inspect
        from collections import Counter
        from concurrent.futures import wait, FIRST_COMPLETED
        from core.paths import ROOT
        folder = ROOT / "diagnostics" / "comparison"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        report = folder / f"details_{stamp}.csv"
        summary = folder / f"summary_{stamp}.txt"
        started = time.perf_counter()
        lines = []
        def say(text):
            lines.append(text)
            self.log.emit(text)
        rule = hashlib.sha256((inspect.getsource(type(self)._compare_one)+pd.__version__+pa.__version__).encode()).hexdigest()
        workers = getattr(self, "workers", 8)
        db = sqlite3.connect(folder / "index.sqlite3", timeout=60)
        try:
            db.execute("CREATE TABLE IF NOT EXISTS results (scope TEXT, name TEXT, sig TEXT, details TEXT, PRIMARY KEY(scope,name))")
            with report.open("w", encoding="utf-8-sig", newline="") as stream, ThreadPoolExecutor(max_workers=workers) as pool:
                writer = csv.writer(stream)
                writer.writerow(["類型", "檔案", "差異"])
                say("ETF：" + (", ".join(sorted(getattr(self,"scope_codes",set()))) or "全部"))
                start, end = getattr(self,"scope_dates",(None,None))
                say(f"日期：{start or '全部'} ~ {end or '全部'}")
                selected = getattr(self,"scope_kind","Raw + Diff")
                say(f"資料類型：{selected}")
                if getattr(self,'exact_pairs',None):
                    say(f"僅比對選取配對 {len(self.exact_pairs)} 筆")
                for old, new in self.pairs:
                    kind = "Raw" if new == getattr(self, "data_raw", RAW) else "Diff"
                    scope = json.dumps([str(old.resolve()), str(new.resolve())])
                    if selected != "Raw + Diff" and selected != kind: continue
                    a = self._scope_files(old, kind)
                    b = self._scope_files(new, kind)
                    say(f"{kind}：預計比對 {len(a.keys() & b.keys()):,} 組；單側檔案 {len(a.keys() ^ b.keys()):,} 份")
                    missing, extra = a.keys()-b.keys(), b.keys()-a.keys()
                    common = sorted(a.keys() & b.keys())
                    for name in sorted(missing): writer.writerow([kind,name,"新快取缺少"])
                    for name in sorted(extra): writer.writerow([kind,name,"新快取多出"])
                    counts = Counter()
                    pending = {}
                    last = time.monotonic()
                    def signature(name):
                        return json.dumps([rule, *[(s.st_size,s.st_mtime_ns,s.st_ctime_ns) for s in (a[name].stat(),b[name].stat())]])
                    def save(name, sig, errors, cached=False, failed=False):
                        counts["done"] += 1
                        counts["different" if errors else "same"] += 1
                        counts["reused"] += int(cached)
                        counts["error"] += int(failed)
                        for detail in errors: writer.writerow([kind,name,detail])
                        if not cached and not failed:
                            db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?)",(scope,name,sig,json.dumps(errors,ensure_ascii=False)))
                        if counts["done"] % 256 == 0:
                            db.commit(); stream.flush()
                    def drain():
                        finished,_ = wait(pending,return_when=FIRST_COMPLETED)
                        for f in finished:
                            name,sig = pending.pop(f)
                            try:
                                errors = f.result()
                                if signature(name)!=sig: raise RuntimeError("比對期間檔案變動")
                                save(name,sig,errors)
                            except Exception:
                                save(name,sig,[traceback.format_exc()],failed=True)
                    for name in common:
                        try:
                            sig = signature(name)
                        except OSError:
                            save(name,"",[traceback.format_exc()],failed=True); continue
                        row = db.execute("SELECT details FROM results WHERE scope=? AND name=? AND sig=?",(scope,name,sig)).fetchone() if getattr(self,"incremental",True) else None
                        if row is not None: save(name,sig,json.loads(row[0]),cached=True)
                        else: pending[pool.submit(self._compare_one,a[name],b[name])] = (name,sig)
                        if len(pending)>=workers*4: drain()
                        if time.monotonic()-last>=1:
                            self.log.emit(f"{kind}：{counts['done']:,}/{len(common):,}")
                            last=time.monotonic()
                    while pending: drain()
                    db.commit(); stream.flush()
                    say(f"{kind}：相同 {counts['same']:,}，不同 {counts['different']:,}（錯誤 {counts['error']:,}），缺少 {len(missing):,}，多出 {len(extra):,}，重用 {counts['reused']:,}")
            say(f"總耗時：{time.perf_counter()-started:.2f} 秒")
        except Exception:
            say("比對失敗，完整錯誤已保存")
            (folder/f"error_{stamp}.txt").write_text(traceback.format_exc(),encoding="utf-8")
        finally:
            db.close()
            say(f"完整明細：{report}")
            self.summary = "\n".join(lines)
            summary.write_text(self.summary,encoding="utf-8-sig")

    @staticmethod
    def _compare_one(old, new):
        left = pq.ParquetFile(old)
        right = pq.ParquetFile(new)

        errors = []

        if not left.schema_arrow.equals(
            right.schema_arrow,
            check_metadata=False,
        ):
            errors.append(f"Schema old: {left.schema_arrow}\nSchema new: {right.schema_arrow}")

        def codecs(p):
            return {
                p.metadata.row_group(i)
                .column(j).compression
                for i in range(p.metadata.num_row_groups)
                for j in range(p.metadata.num_columns)
            }

        if codecs(left) != codecs(right):
            errors.append("壓縮格式不同")

        x = left.read(use_threads=False).to_pandas()
        y = right.read(use_threads=False).to_pandas()

        if "代號" in x and "代號" in y:
            x = x.sort_values("代號").reset_index(drop=True)
            y = y.sort_values("代號").reset_index(drop=True)

        try:
            pd.testing.assert_frame_equal(
                x, y,
                check_dtype=False,
                check_exact=False,
                rtol=0,
                atol=1e-10,
            )
        except AssertionError as exc:
            errors.append(str(exc))

            if (
                "代號" in x
                and "代號" in y
                and not x["代號"].duplicated().any()
                and not y["代號"].duplicated().any()
            ):
                xx = x.set_index("代號")
                yy = y.set_index("代號")

                for code in xx.index.difference(yy.index):
                    errors.append(f"缺少持股：{code}")

                for code in yy.index.difference(xx.index):
                    errors.append(f"多出持股：{code}")

                common = xx.index.intersection(yy.index)
                cols = xx.columns.intersection(yy.columns)
                aa, bb = xx.loc[common, cols], yy.loc[common, cols]
                mask = ~(aa.eq(bb).fillna(False) | (aa.isna() & bb.isna()))
                for i, j in zip(*mask.to_numpy().nonzero()):
                    code, col = common[i], cols[j]
                    errors.append(f"{code} {col}：舊={aa.iat[i,j]} 新={bb.iat[i,j]}")
        return errors



    def _scope_files(self, folder, kind):
        import re
        codes = getattr(self, "scope_codes", set())
        start, end = getattr(self, "scope_dates", (None, None))
        exact = getattr(self,'exact_pairs',None)
        if exact is not None:
            names = (f'{code}_{day:%Y%m%d}_{kind.lower()}.parquet' for code,day in exact)
            return {name:folder/name for name in names if (folder/name).is_file()}
        if not codes and start is None and end is None:
            return {p.name:p for p in folder.glob("*.parquet")}
        result = {}
        for p in folder.glob("*.parquet"):
            match = re.fullmatch(r"([A-Za-z0-9]+)_(\d{8})_(raw|diff)\.parquet", p.name, re.I)
            if not match:
                continue
            code, stamp, file_kind = match.groups()
            if file_kind.lower() != kind.lower(): continue
            if codes and code.upper() not in codes: continue
            if start and stamp < start: continue
            if end and stamp > end: continue
            result[p.name] = p
        return result
