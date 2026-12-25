from datetime import date, timedelta
from collections import defaultdict
from core.calendar import sessions
from storage.parquet import cache_path, read_frame, write_frame
from processing.schema import RAW_SCHEMA, DIFF_SCHEMA
from processing.diff import build_diff
from sources.pocket.client import Cancelled, AccessDenied


def plan(page, pairs, action):
    dates = [d for c,d in pairs]
    days = sessions(min(dates)-timedelta(days=40), max(dates)+timedelta(days=40))
    prev = dict(zip(days[1:],days))
    nxt = dict(zip(days,days[1:]))
    raw, diff, affected = set(), set(), set()
    def exists(folder, pair):
        return cache_path(folder,*pair).is_file()
    for pair in pairs:
        c,d = pair
        if action == 'reload' or (action in ('raw','fill','both','queue') and not exists(page.data_raw,pair)):
            raw.add(pair)
        if action in ('rebuild','both') or (action in ('diff','fill','queue') and not exists(page.data_diff,pair)):
            if d not in prev:
                raise ValueError(f'{d} 無交易日前置日')
            diff.add(pair)
            for key in (pair,(c,prev[d])):
                if not exists(page.data_raw,key):
                    raw.add(key)
    for c,d in (pairs if action == 'deleteRaw' else raw):
        for day in (d,nxt.get(d)):
            key = c,day
            if day and exists(page.data_diff,key) and key not in diff:
                affected.add(key)
    return raw, diff, affected, prev


def run_exact(service):
    s = service
    raw,diff,prev = s.exact
    jobs = defaultdict(lambda: [[],[]])
    for i,group in enumerate((raw,diff)):
        for c,d in sorted(group):
            jobs[c][i].append(d)
    s.remaining = [set(raw),set(diff)]
    try:
        s._sessions = sessions(s.start_date-timedelta(days=40), max(date.today(),s.end_date)+timedelta(days=40))
        for n,(code,(targets,builds)) in enumerate(jobs.items(),1):
            s.checkpoint()
            snapshots = {}
            if targets:
                try:
                    snapshots = s.fetch(code,min(targets))
                except (Cancelled,AccessDenied):
                    raise
                except Exception as exc:
                    s.message(f'{code} 下載失敗 {type(exc).__name__}')
            for day in targets:
                s.checkpoint()
                try:
                    if day not in snapshots:
                        raise ValueError('來源未回傳')
                    write_frame(snapshots[day],cache_path(s.data_raw,code,day),RAW_SCHEMA)
                    s.remaining[0].remove((code,day))
                    s.message(f'{code} {day} Raw 已寫入')
                except Exception as exc:
                    s.message(f'{code} {day} Raw 失敗：{exc}')
            for day in builds:
                s.checkpoint()
                try:
                    def read(d):
                        if (code,d) in s.remaining[0]:
                            raise ValueError(f'{d} Raw 更新失敗')
                        return read_frame(cache_path(s.data_raw,code,d))
                    result = build_diff(read(prev[day]),read(day))
                    write_frame(result,cache_path(s.data_diff,code,day),DIFF_SCHEMA)
                    s.remaining[1].remove((code,day))
                    s.message(f'{code} {day} Diff 已寫入')
                except Exception as exc:
                    s.message(f'{code} {day} Diff 失敗：{exc}')
            s.progress.emit(n,len(jobs))
    except Cancelled:
        s.message('精確任務已取消')
    except Exception as exc:
        s.message(f'精確任務中止：{type(exc).__name__}')
    finally:
        s._browser_authorization = ''
        s.session.close()
        if getattr(s,'_browser',None):
            try: s._browser.quit()
            except Exception as exc: s.message(type(exc).__name__)
        s.completed.emit(sorted({c for c,d in set.union(*s.remaining)}))
