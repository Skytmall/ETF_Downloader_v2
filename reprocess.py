import argparse
from core.calendar import sessions
from core.paths import initialize
from services.reprocess import reprocess
p=argparse.ArgumentParser(); p.add_argument('--codes',nargs='+',required=True); p.add_argument('--start',required=True); p.add_argument('--end',required=True); p.add_argument('--write',action='store_true'); a=p.parse_args(); initialize()
for code in a.codes:
    if not code.isascii() or not code.isalnum(): raise ValueError('Invalid code')
    reprocess(code,sessions(a.start,a.end),a.write)
