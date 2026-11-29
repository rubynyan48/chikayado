"""一時的な確かめ（gsc-check ブランチだけ）。11/27の表示回数の落ち込みを、日・ページ・キーワード・端末ごとに見る。"""
import json
from seo_report import SITE_URL, session
from urllib.parse import quote
s = session()
api = f"https://www.googleapis.com/webmasters/v3/sites/{quote(SITE_URL, safe='')}/searchAnalytics/query"
out = {}
for name, dims in (("date", ["date"]), ("date_page", ["date", "page"]), ("date_query", ["date", "query"]), ("date_device", ["date", "device"]), ("date_country", ["date", "country"])):
    for state in ("final", "all"):
        body = {"startDate": "2026-11-18", "endDate": "2026-11-29", "dimensions": dims, "rowLimit": 25000, "dataState": state}
        r = s.post(api, json=body, timeout=60)
        out[f"{name}_{state}"] = r.json().get("rows", []) if r.ok else {"error": r.status_code, "text": r.text[:300]}
        print(name, state, len(out[f"{name}_{state}"]) if isinstance(out[f"{name}_{state}"], list) else out[f"{name}_{state}"])
import pathlib
pathlib.Path("../data/probe").mkdir(parents=True, exist_ok=True)
json.dump(out, open("../data/probe/gsc_check.json", "w"), ensure_ascii=False)
for r in out["date_all"]: print(r["keys"][0], r["impressions"], r["clicks"], round(r["position"], 1))
