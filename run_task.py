import argparse
from datetime import date
from core.paths import initialize
from core.config import TaskConfig
from core.callbacks import Callback
from services.download import DownloadService
from services.comparison import ComparisonService

def main():
    p=argparse.ArgumentParser(); p.add_argument('config',nargs='?'); p.add_argument('--compare',nargs=2); a=p.parse_args(); initialize()
    if a.compare: ComparisonService(*a.compare,Callback(print)).run(); return 0
    c=TaskConfig.load(a.config); assert c.etf_codes and c.download_mode in ('missing','rebuild','test')
    failed=[]; s=DownloadService(c.etf_codes,date.fromisoformat(c.start_date),date.fromisoformat(c.end_date),c.download_mode=='rebuild',c.cooldown,Callback(print),Callback(lambda n,t: print(n,t)),Callback(failed.extend)); s.test_download=c.download_mode=='test'; s.run(); return int(bool(failed) or s.cancel_event.is_set())
if __name__=='__main__': raise SystemExit(main())
