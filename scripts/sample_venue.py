"""新しい会場の見本用（一時）。イベンターノートの場所の番号を探し、イベントと宿と、イベントの夜の空室を取る。"""
import json, re, sys
from datetime import date, timedelta
sys.path.insert(0, "scripts")
import fetch_events as FE, fetch_hotels as FH
from common import venues, CONFIG
from sources import SOURCES, get_html
slug = sys.argv[1]
p = CONFIG / "venues" / f"{slug}.json"
cfg = json.loads(p.read_text())
try:
    soup = get_html("https://www.eventernote.com/places/search?keyword=" + __import__("urllib.parse").parse.quote("広島グリーンアリーナ"))
    for a in soup.select("a[href^='/places/']"):
        m = re.fullmatch(r"/places/(\d+)", a["href"])
        if m and "グリーンアリーナ" in a.get_text():
            print("イベンターノート", m.group(1), a.get_text(strip=True))
            cfg.setdefault("eventernote_id", int(m.group(1)))
            break
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
except Exception as exc:
    print("イベンターノートの検索に失敗", exc)
v = [x for x in venues() if x["slug"] == slug][0]
ev = SOURCES[v["source"]](v)
for e in ev: print(e["start"], e["end"], e["name"])
FE.merge(v, ev)
FH.fetch_hotels(v)
today = date.today(); nights = set()
for e in ev:
    s, t = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
    nights |= {s - timedelta(1) + timedelta(i) for i in range((t - s).days + 1)}
for d in sorted(n for n in nights if today <= n <= today + timedelta(days=45))[:14]:
    FH.fetch_date(v, d)
