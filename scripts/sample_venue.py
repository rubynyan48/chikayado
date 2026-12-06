"""新しい会場の見本用（一時）。場所を入れ、イベントを取り、宿を共有する会場の空室をイベントの夜だけ取る。"""
import sys
from datetime import date, timedelta
sys.path.insert(0, "scripts")
import fetch_events as FE, fetch_hotels as FH
from common import venues
from sources import SOURCES
slug = sys.argv[1]
v = [x for x in venues() if x["slug"] == slug][0]
ev = SOURCES[v["source"]](v)
for e in ev: print(e["start"], e["end"], e["name"])
FE.merge(v, ev)
base = [x for x in venues() if x["slug"] == (v.get("hotel_area") or slug)][0]
today = date.today(); nights = set()
for e in ev:
    s, t = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
    nights |= {s - timedelta(1) + timedelta(i) for i in range((t - s).days + 1)}
for d in sorted(n for n in nights if today <= n <= today + timedelta(days=40)):
    FH.fetch_date(base, d)
