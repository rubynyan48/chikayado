"""宿の注意事項・その他の情報・最終チェックインから、絞り込みに使える項目が何軒で拾えるかを調べる（下調べ用）。"""
import json, re, sys, collections
sys.path.insert(0, "scripts")
from common import venues, polite_get
import fetch_hotels as F
PATS = {
    "荷物預かり": r"荷物.{0,8}(預か|預け|お預)|手荷物.{0,6}預|クローク|ラゲッジ",
    "チェックイン前後の荷物": r"(チェックイン前|チェックアウト後).{0,20}(荷物|預)",
    "24時間フロント": r"24時間.{0,4}(フロント|対応|チェックイン)|フロント.{0,6}24時間",
    "女性専用": r"女性専用|レディース.{0,4}(フロア|ルーム|プラン)",
    "全館禁煙": r"全館禁煙|全室禁煙",
    "喫煙所": r"喫煙(所|室|スペース|ルーム)",
}
out = {"venues": {}, "samples": collections.defaultdict(list)}
for slug in ("tokyo-dome", "tokyo-big-sight", "kyocera-dome-osaka", "makuhari-messe", "vantelin-dome-nagoya"):
    v = [x for x in venues() if x["slug"] == slug][0]
    c = collections.Counter(); late = collections.Counter(); n = 0; keys = collections.Counter()
    for page in (1, 2):
        res = polite_get(F.HOTEL_URL, dict(F.base_params(v), responseType="large", hits=30, page=page), F.headers())
        if res is None: break
        for entry in res.json().get("hotels", []):
            n += 1
            h = F.flatten_hotel(entry)
            if page == 1 and n == 1: out["first_keys"] = sorted(h.keys())
            texts = F.collect_texts(entry, {"note", "otherInformation", "hotelSpecial", "hotelFacilities", "aboutLeisure", "aboutPointAdd"})
            t = " ".join(texts)
            for k in ("note", "otherInformation", "lastCheckinTime"):
                if h.get(k): keys[k] += 1
            lc = str(h.get("lastCheckinTime") or "")
            late[lc[:5]] += 1
            for name, p in PATS.items():
                m = re.search(p, t)
                if m:
                    c[name] += 1
                    if len(out["samples"][name]) < 4:
                        i = m.start(); out["samples"][name].append(f"{h.get('hotelName')}: …{t[max(0,i-40):i+60]}…")
    out["venues"][slug] = {"宿": n, "項目あり": dict(keys), "拾えた": dict(c), "最終チェックイン": dict(late.most_common(8))}
    print(slug, out["venues"][slug])
json.dump(out, open("data/probe/policy.json", "w"), ensure_ascii=False, indent=1)
