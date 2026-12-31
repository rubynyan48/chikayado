"""data/ と templates/ から dist/ にサイトを書き出す。

固定ページ（道順や展示棟の案内）と、イベントごとのページを作る。
写真は static/images/ に日本語ファイル名で置くと、本文の決まった場所に入る。
"""
import json
from urllib.parse import quote
import math
import re
from urllib.parse import parse_qs, urlparse
import unicodedata
import shutil
from datetime import date, timedelta
from html import escape, unescape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from common import DATA, ROOT, SITE, clinics, distance_m, exam_nights, exams, read_json, venues
from hero import make_hero
from PIL import Image

DIST = ROOT / "dist"
IMAGES = ROOT / "static" / "images"
WEEKDAYS = "月火水木金土日"
TODAY = date.today()


# ---- 表示の部品 -------------------------------------------------------

def jdate(iso, weekday=True):
    d = date.fromisoformat(iso)
    s = f"{d.month}月{d.day}日"
    return f"{s}（{WEEKDAYS[d.weekday()]}）" if weekday else s


def period(e, br=False):
    runs = e.get("runs") or []
    if len(runs) > 1:
        # 同じ公演が日をあけて何度かあるとき。3日程までは全部、それより多ければ最初の2つと数
        one = lambda a, b: jdate(a) if a == b else f"{jdate(a)}〜{jdate(b)}"
        texts = [one(a, b) for a, b in runs]
        return "、".join(texts)
    if e["start"] == e["end"]:
        return jdate(e["start"])
    sep = "<br>〜" if br else "〜"
    return f'{jdate(e["start"])}{sep}{jdate(e["end"])}'


def dist_label(m):
    return f"{m / 1000:.1f}km" if m >= 1000 else f"{m}m"


def walk_min(m):
    """直線距離から歩く時間の目安を出す（道のりは直線の約1.25倍、分速80mで計算）。"""
    return max(1, math.ceil(m * 1.25 / 80))


def yen(v):
    try:
        return f"{int(v):,}円"
    except (TypeError, ValueError):
        return ""


def stars(v, count=None):
    """評価を★で見せる。5点満点のうち塗られた割合で表す。"""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return Markup('<span class="sub">評価なし</span>')
    c = f'<span class="rate-count">（{int(count):,}件）</span>' if count else ""
    return Markup(f'<span class="stars" style="--r:{v / 5 * 100:.0f}%" role="img" aria-label="5点中{v:.2f}点">★★★★★</span>'
                  f'<span class="rate-num">{v:.2f}</span>{c}')


def bath_label(h):
    """大浴場の有無。温泉の大浴場ならそれも書く。"""
    if h.get("onsen"):
        return "あり（温泉）"
    if h.get("daiyoku"):
        return "あり"
    return "なし"


def smoke_label(h):
    if h.get("smoking"):
        return h["smoking"]
    return "要確認"


def chips(h):
    out = []
    if h.get("onsen"):
        out.append('<span class="chip chip-on">温泉</span>')
    elif h.get("daiyoku"):
        out.append('<span class="chip chip-on">大浴場</span>')
    if h.get("kinen_room"):
        out.append('<span class="chip">禁煙ルーム</span>')
    if h.get("smoking") == "喫煙できる場所あり":
        out.append('<span class="chip">喫煙できる場所あり</span>')
    elif h.get("smoking") == "全館禁煙":
        out.append('<span class="chip">全館禁煙</span>')
    return Markup(f'<span class="chips">{"".join(out)}</span>' if out else "")


CHIKA = {"wave": "ちかちゃん手を振る.webp", "check": "ちかちゃんチェック.webp", "food": "ちかちゃん食事処案内.webp", "ok": "ちかちゃんOK.webp"}


def chika(pose, text):
    """案内係のちかちゃんが一言そえる吹き出し。"""
    return Markup(f'<div class="chika"><img src="/images/{CHIKA[pose]}" alt="ちか宿の案内係" width="80" height="100" loading="lazy">'
                  f'<p class="chika-say">{text}</p></div>')


def banner(filename, alt):
    """見出しのすぐ下に置くバナー画像。"""
    return Markup(f'<figure class="banner"><img src="/images/{escape(filename)}" alt="{escape(alt)}" width="1000" height="333" loading="lazy"></figure>')


def photo(filename, alt):
    if (IMAGES / filename).exists():
        with Image.open(IMAGES / filename) as im:
            w, h = im.size
        return Markup(f'<figure><img src="/images/{escape(filename)}" alt="{escape(alt)}" loading="lazy" width="{w}" height="{h}"></figure>')
    return Markup("")


def badge(m):
    if m <= 1000:
        return f'<span class="walk">徒歩約{walk_min(m)}分</span>'
    if m <= 1600:
        return f'<span class="walk far">徒歩約{walk_min(m)}分</span>'
    if m > 3000:  # 周りに宿が少ない会場で、少し離れた場所から足した宿（extra_areas）
        return f'<span class="walk far">会場から約{m / 1000:.1f}km</span>'
    return '<span class="walk far">電車で1〜2駅</span>'


def plan_url(no, d1, d2, adults):
    """楽天トラベルの宿のプラン一覧を、泊まる日と人数を入れた状態で開くURL（11/16〜）。
    宿のトップに飛ばすと楽天側で日付と人数を入れ直す必要があり、そこで離れる人が多いため。"""
    a, b = date.fromisoformat(d1), date.fromisoformat(d2)
    return (f"https://hotel.travel.rakuten.co.jp/hotelinfo/plan/{no}?f_nen1={a.year}&f_tuki1={a.month}&f_hi1={a.day}"
            f"&f_nen2={b.year}&f_tuki2={b.month}&f_hi2={b.day}&f_heya_su=1&f_otona_su={adults}"
            "&f_s1=0&f_s2=0&f_y1=0&f_y2=0&f_y3=0&f_y4=0")


def book_url(h, vac=None):
    """予約ボタンのリンク先。もしもアフィリエイトの設定があれば、楽天トラベルの宿のページへの「どこでもリンク」にする。
    空室のデータ（泊まる日と人数がわかる）から押したときは、その日と人数を入れたプラン一覧に飛ばす。"""
    m = SITE.get("moshimo") or {}
    if m.get("a_id") and h.get("hotelNo"):
        no = h["hotelNo"]
        url = f"https://travel.rakuten.co.jp/HOTEL/{no}/{no}.html"
        q = parse_qs(urlparse((vac or {}).get("reserve_url") or "").query)
        if q.get("f_hi1") and q.get("f_hi2"):
            url = plan_url(no, q["f_hi1"][0], q["f_hi2"][0], (q.get("f_otona_su") or ["1"])[0])
        from urllib.parse import quote
        return (f"https://af.moshimo.com/af/c/click?a_id={m['a_id']}&p_id={m['p_id']}&pc_id={m['pc_id']}"
                f"&pl_id={m['pl_id']}&url={quote(url, safe='')}")
    if vac and vac.get("reserve_url"):
        return vac["reserve_url"]
    return h.get("plan_url") or h.get("info_url") or "#"


JALAN_MYLINK = "https://ck.jp.ap.valuecommerce.com/servlet/referral?sid=3785673&pid=892755184&vc_url="


def jalan_kw(name):
    """じゃらんの宿名検索はShift_JISで受け取るので、宿名をShift_JIS（cp932）でURLにする（UTF-8だと文字化けする）。"""
    return quote(name.encode("cp932", "ignore"))


def jalan_url(name, d1=None, adults=1, nights=1):
    """じゃらんの同じ宿を、宿名で検索した結果に日付と人数を入れて開く（11/23〜、バリューコマースのMyLink）。
    楽天の宿番号とじゃらんの宿番号はつながっていないので、宿名で探す。"""
    url = "https://www.jalan.net/uw/uwp2011/uww2011init.do?keyword=" + jalan_kw(name)
    if d1:
        d = date.fromisoformat(d1) if isinstance(d1, str) else d1
        url += f"&stayYear={d.year}&stayMonth={d.month}&stayDay={d.day}&stayCount={nights}&roomCount=1&adultNum={adults}"
    return JALAN_MYLINK + quote(url, safe="")


def jalan_for(h, vac=None):
    q = parse_qs(urlparse((vac or {}).get("reserve_url") or "").query)
    if q.get("f_hi1") and re.match(r"\d{4}-\d{2}-\d{2}$", q["f_hi1"][0]):
        return jalan_url(h["name"], q["f_hi1"][0], (q.get("f_otona_su") or ["1"])[0])
    return jalan_url(h["name"])


def book_pair(h, vac=None):
    """楽天トラベルとじゃらんを同じ形・同じ大きさで並べる（どちらかを推して見えないように、11/23〜）。"""
    a = 'rel="nofollow sponsored noopener" target="_blank"'
    return (f'<div class="book2"><a class="b2 b2-r" href="{escape(book_url(h, vac))}" {a}>楽天トラベルで見る</a>'
            f'<a class="b2 b2-j" href="{escape(jalan_for(h, vac))}" {a}>じゃらんで見る</a></div>')


def jalan_btn(h, vac=None, cls="qc-jalan"):
    return (f'<a class="{cls}" href="{escape(jalan_for(h, vac))}" rel="nofollow sponsored noopener" target="_blank">'
            "じゃらんで空室と料金を見る</a>")


def moshimo(url):
    """楽天トラベルのページへの「どこでもリンク」。"""
    m = SITE.get("moshimo") or {}
    if not m.get("a_id"):
        return url
    return (f"https://af.moshimo.com/af/c/click?a_id={m['a_id']}&p_id={m['p_id']}&pc_id={m['pc_id']}"
            f"&pl_id={m['pl_id']}&url={quote(url, safe='')}")


# 楽天トラベルの高速バスで使う都道府県の書き方と、会場ごとに遠くから来る人の多い出発地
PREF_CODE = {"東京都": "tokyo", "千葉県": "tiba", "神奈川県": "kanagawa", "埼玉県": "saitama", "大阪府": "osaka"}
BUS_FROM = {
    "kanto": [("大阪", "osaka"), ("名古屋", "aichi"), ("京都", "kyoto"), ("仙台", "miyagi"), ("新潟", "niigata")],
    "osaka": [("東京", "tokyo"), ("名古屋", "aichi"), ("広島", "hiroshima"), ("福岡", "hukuoka")],
}


def bus_rows(e, venue):
    """遠くから来る人向けに、楽天トラベルの高速バスの空席を、前日発と当日発で探すリンクを作る。"""
    pref = next((name for name in PREF_CODE if venue.get("address", "").startswith(name)), None)
    if not pref or not e or e["start"] < TODAY.isoformat():
        return []
    dest = PREF_CODE[pref]
    origins = BUS_FROM["osaka" if dest == "osaka" else "kanto"]
    start = date.fromisoformat(e["start"])

    def link(code, d):
        url = ("https://bus.travel.rakuten.co.jp/bus/SearchOpenSeatAction.do?f_teikei=&f_sky=price&f_prcsq=0"
               f"&f_dpcpcd={code}&f_dpctcd=ALL&f_dscpcd={dest}&f_dsctcd=ALL"
               f"&startDay={d.day:02d}&startMonth={d.month:02d}&startYear={d.year}&adult=1&child=0")
        return moshimo(url)
    rows = []
    for name, code in origins:
        before = start - timedelta(days=1)
        rows.append({"from": name, "to": pref.rstrip("都府県"),
                     "before": (jdate(before.isoformat(), False), link(code, before)) if before >= TODAY else None,
                     "same": (jdate(start.isoformat(), False), link(code, start)) if start >= TODAY else None})
    return rows


def hotel_table(hotels, limit=None):
    if not hotels:
        return Markup('<p class="note">宿の情報を取得しています。しばらくしてからもう一度ご覧ください。</p>')
    rows = []
    for h in hotels[:limit] if limit else hotels:
        station = f'<span class="sub">{escape(h["station"])}駅</span>' if h.get("station") else ""
        rows.append(
            f'<tr><td><a href="{escape(book_url(h))}" rel="nofollow sponsored noopener" target="_blank">{escape(h["name"])}</a>{station}</td>'
            f'<td class="num">{dist_label(h["distance_m"])}</td><td class="tag">{badge(h["distance_m"])}</td></tr>'
        )
    return Markup(
        '<div class="table-wrap"><table class="t-hotels"><thead><tr><th>ホテル</th>'
        '<th class="num">直線距離</th><th class="tag">会場まで</th></tr></thead><tbody>'
        + "".join(rows) + "</tbody></table></div>"
    )


def late_ok(h):
    """最終チェックインが24時以降か（楽天の "29:00" は翌朝5時）。終演後に入れる宿を選ぶため（12/5〜）。"""
    m = re.match(r"(\d{1,2}):(\d{2})", h.get("last_checkin") or "")
    return bool(m) and int(m.group(1)) >= 24


def last_label(h):
    """最終チェックインの時刻を読みやすくする（29:00 → 翌5:00、24:00 はそのまま）。"""
    m = re.match(r"(\d{1,2}):(\d{2})", h.get("last_checkin") or "")
    if not m:
        return ""
    hh, mm = int(m.group(1)), m.group(2)
    return f"翌{hh - 24}:{mm}" if hh > 24 or (hh == 24 and mm != "00") else f"{hh}:{mm}"


def hotel_cards(hotels, limit=6, vacancy=None, checkin=None, numbered=False):
    """宿を1軒ずつ、大きな写真と予約ボタンで見せる。"""
    out = []
    for i, h in enumerate(hotels[:limit], 1):
        vac = (vacancy or {}).get(h["hotelNo"]) or h.get("offer")
        rows = [f'<tr><th>会場まで</th><td>直線{dist_label(h["distance_m"])}（{badge(h["distance_m"])}）</td></tr>']
        if h.get("station"):
            rows.append(f'<tr><th>最寄り駅</th><td>{escape(h["station"])}駅</td></tr>')
        if vac:
            rows.append(f'<tr><th>{jdate(checkin, False)}の料金</th><td>{price_cond(vac)}{yen(vac.get("per_person") or vac["total"])}から{f"（1室{yen(vac['total'])}）" if adults_of(vac) > 1 else ""}<span class="sub">{escape(vac.get("room") or "")}</span></td></tr>')
        elif h.get("min_charge"):
            rows.append(f'<tr><th>料金の目安</th><td>{yen(h["min_charge"])}から</td></tr>')
        if h.get("review_avg"):
            rows.append(f'<tr><th>口コミ評価</th><td>{stars(h["review_avg"], h.get("review_count"))}</td></tr>')
        rows.append(f'<tr><th>大浴場</th><td>{bath_label(h)}</td></tr>')
        rows.append(f'<tr><th>たばこ</th><td>{smoke_label(h)}{"（禁煙ルームあり）" if h.get("kinen_room") and h.get("smoking") != "全館禁煙" else ""}</td></tr>')
        if h.get("checkin"):
            out_time = f'（チェックアウト{escape(h["checkout"])}）' if h.get("checkout") else ""
            last = f'<span class="sub">最終チェックイン{last_label(h)}</span>' if last_label(h) else ""
            rows.append(f'<tr><th>チェックイン</th><td>{escape(h["checkin"])}から{out_time}{last}</td></tr>')
        img = f'<img src="{escape(h["image"])}" alt="{escape(h["name"])}" loading="lazy">' if h.get("image") else ""
        access = f'<p class="hotel-access">{escape(h["access"])}</p>' if h.get("access") else ""
        out.append(
            f'<section class="hotel"><h3>{f"<span class=pin-no>{i}</span>" if numbered else ""}{escape(h["name"])}</h3>{img}'
            f'<table class="hotel-facts"><tbody>{"".join(rows)}</tbody></table>{access}'
            f'<div class="book"><p>空室と料金を見る</p>{book_pair(h, vac)}</div></section>'
        )
    return Markup("".join(out))


def adults_of(offer):
    """空室の料金が何人で1部屋に泊まるときのものか（合計と1人あたりから出す）。"""
    try:
        return max(1, round(offer["total"] / offer["per_person"]))
    except (KeyError, TypeError, ZeroDivisionError):
        return 1


def price_cond(offer):
    """楽天の決まりに合わせて、料金の前に人数の条件を付ける。"""
    n = adults_of(offer)
    return "1人1室で" if n == 1 else f"{n}人1室で1人あたり"


def price_of(h):
    """表示する料金。空室データがあれば1人あたりの料金、なければ最安料金の目安。"""
    if h.get("offer"):
        return h["offer"]["per_person"]
    try:
        return int(h.get("min_charge") or 0) or None
    except (TypeError, ValueError):
        return None


def with_offers(hotels, offers):
    """宿の一覧に、その日・その人数の空室料金を付ける。offersがNoneなら全件をそのまま返す。"""
    if offers is None:
        return [dict(h, offer=None) for h in hotels]
    return [dict(h, offer=offers[h["hotelNo"]]) for h in hotels if h["hotelNo"] in offers]


def best_picks(items):
    """目的別のおすすめを選ぶ。同じ宿がなるべく重ならないようにする。"""
    picks, used = [], set()

    def take(label, reason_fn, candidates, key, reverse=False):
        cands = [h for h in candidates if key(h) is not None]
        cands.sort(key=key, reverse=reverse)
        # いちばん条件に合う宿がすでにほかのおすすめに入っていたら、この項目は出さない
        if cands and cands[0]["hotelNo"] not in used:
            h = cands[0]
            used.add(h["hotelNo"])
            picks.append({"label": label, "reason": reason_fn(h), "hotel": h})

    near = [h for h in items if h["distance_m"] <= 1000]
    rated = [h for h in items if (h.get("review_count") or 0) >= 30]
    take("会場にいちばん近い", lambda h: f"会場まで徒歩約{walk_min(h['distance_m'])}分", items, lambda h: h["distance_m"])
    def price_reason(h):
        return f"{price_cond(h['offer'])}{yen(price_of(h))}から" if h.get("offer") else f"最安{yen(price_of(h))}から"
    take("歩いて行けて安い", price_reason, near, price_of)
    take("口コミの評価が高い", lambda h: f"評価{float(h['review_avg']):.2f}（{int(h['review_count']):,}件）", rated,
         lambda h: float(h["review_avg"]) if h.get("review_avg") else None, reverse=True)
    take("大浴場でくつろげる", lambda h: f"{'温泉の大浴場' if h.get('onsen') else '大浴場'}あり　会場まで{dist_label(h['distance_m'])}",
         [h for h in items if h.get("daiyoku") or h.get("onsen")], lambda h: h["distance_m"])
    take("食事の評価が高い", lambda h: f"食事の評価{float(h['ratings']['meal']):.2f}", rated,
         lambda h: float(h["ratings"]["meal"]) if h.get("ratings", {}).get("meal") else None, reverse=True)
    take("とにかく安く泊まる", price_reason, items, price_of)
    return picks


def best_cards(items, per_person_note=""):
    picks = best_picks(items)
    if not picks:
        return Markup("")
    out = []
    for p in picks:
        h = p["hotel"]
        img = f'<img src="{escape(h["image"])}" alt="{escape(h["name"])}" loading="lazy">' if h.get("image") else '<span class="noimg"></span>'
        out.append(
            f'<div class="pick">'
            f'<span class="pick-label">{p["label"]}</span>{img}'
            f'<span class="pick-name">{escape(h["name"])}</span><span class="pick-reason">{escape(p["reason"])}</span>'
            f'<span class="pick-meta">{stars(h.get("review_avg"))}</span><span class="pick-meta">{chips(h)}</span>'
            f'{book_pair(h, h.get("offer"))}</div>'
        )
    note = f'<p class="note">{per_person_note}</p>' if per_person_note else ""
    return Markup(f'<div class="picks">{"".join(out)}</div>{note}')


def compare_table(items, price_label="料金の目安"):
    """写真つきの比較表。ボタンで近い順・安い順・評価順に並べ替えられる。"""
    if not items:
        return Markup('<p class="note">条件に合う宿が見つかりませんでした。</p>')
    rows = []
    for h in items:
        r = h.get("ratings", {})
        price = price_of(h)
        thumb = f'<img src="{escape(h["image"])}" alt="{escape(h["name"])}の外観" loading="lazy">' if h.get("image") else ""
        rate = stars(h.get("review_avg"))
        names = {"location": "立地", "room": "部屋", "meal": "食事"}
        subs = "".join(f'<td class="num" data-label="{names[k]}の評価">{float(r[k]):.1f}</td>' if r.get(k)
                       else f'<td class="num" data-label="{names[k]}の評価">ー</td>' for k in ("location", "room", "meal"))
        rows.append(
            f'<tr data-dist="{h["distance_m"]}" data-price="{price or 999999}" data-rate="{h.get("review_avg") or 0}" '
            f'data-bath="{1 if h.get("daiyoku") or h.get("onsen") else 0}" data-smoke="{1 if h.get("smoking") == "喫煙できる場所あり" else 0}" '
            f'data-walk="{1 if h["distance_m"] <= 1000 else 0}" data-late="{1 if late_ok(h) else 0}">'
            f'<th scope="row"><a href="{escape(book_url(h, h.get("offer")))}" rel="nofollow sponsored noopener" target="_blank">'
            f'{thumb}<span>{escape(h["name"])}</span></a></th>'
            f'<td class="num" data-label="会場まで">{dist_label(h["distance_m"])}<span class="sub">徒歩約{walk_min(h["distance_m"])}分</span></td>'
            f'<td class="num" data-label="{price_label}">{yen(price) or "なし"}</td><td class="rate" data-label="口コミ評価">{rate}</td>'
            f'<td data-label="大浴場">{bath_label(h)}</td><td data-label="たばこ">{smoke_label(h)}</td>'
            f'<td class="num" data-label="最終チェックイン">{last_label(h) or "ー"}</td>{subs}</tr>'
        )
    return Markup(
        '<div class="compare-block"><div class="sorter" role="group" aria-label="並べ替え"><button type="button" data-sort="dist" aria-pressed="true">近い順</button>'
        '<button type="button" data-sort="price" aria-pressed="false">安い順</button>'
        '<button type="button" data-sort="rate" aria-pressed="false">評価が高い順</button></div>'
        '<div class="filters" role="group" aria-label="絞り込み">'
        '<label><input type="checkbox" data-filter="walk">歩いて行ける</label>'
        + ('<label><input type="checkbox" data-filter="late">最終チェックインが24時以降</label>'
           if any(late_ok(h) for h in items) else "")
        + '<label><input type="checkbox" data-filter="bath">大浴場・温泉あり</label>'
        + ('<label><input type="checkbox" data-filter="smoke">喫煙できる場所あり</label>'
           if any(h.get("smoking") == "喫煙できる場所あり" for h in items) else "") + '</div>'
        '<div class="table-wrap compare-wrap"><table class="compare"><thead><tr><th scope="col">ホテル</th>'
        f'<th class="num">会場まで</th><th class="num">{price_label}</th><th>口コミ評価</th><th>大浴場</th><th>たばこ</th><th class="num">最終チェックイン</th>'
        '<th class="num">立地</th><th class="num">部屋</th><th class="num">食事</th></tr></thead><tbody>'
        + "".join(rows) + "</tbody></table></div></div>"
    )


def hotel_map(items, venue, limit=20):
    """会場とホテルの位置を地図に出す（OpenStreetMapの地図）。"""
    pins = [{"n": i, "name": h["name"], "lat": h["lat"], "lng": h["lng"], "d": dist_label(h["distance_m"]),
             "p": yen(price_of(h)), "url": book_url(h, h.get("offer"))} for i, h in enumerate(items[:limit], 1)]
    data = json.dumps({"venue": {"name": venue["name"], "lat": venue["lat"], "lng": venue["lng"]}, "pins": pins},
                      ensure_ascii=False).replace("</", "<\\/")
    return Markup(f'<div class="map" data-map=\'{escape(data)}\'></div>'
                  '<p class="note">地図の番号は下の一覧の番号と同じです。地図はOpenStreetMapを使っています。</p>')


def open_time(hours):
    """「10:00-17:00」のような書き方から開始時刻を取り出す。"""
    m = re.search(r"(\d{1,2})[:：](\d{2})", hours or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def move_min(m):
    """宿から会場の入口までにかかる時間の目安（分）。歩ける距離は歩き、それより遠い宿は電車を使う想定。"""
    if m <= 1600:
        return walk_min(m)
    return 35  # 駅まで歩き、ゆりかもめかりんかい線で1〜2駅、駅から会場まで歩く想定


def depart_table(items, hours, limit=10):
    """開場時刻に間に合う、宿を出る時刻の目安。入場の列や手荷物の確認に15分の余裕を見る。"""
    t = open_time(hours)
    if not t or not items:
        return Markup("")
    start = t[0] * 60 + t[1]
    rows = []
    # 3kmより遠い宿（extra_areas で足した宿）は電車の時間が読めないので、出る時刻の表に入れない
    for h in [x for x in items if x["distance_m"] <= 3000][:limit]:
        mv = move_min(h["distance_m"])
        dep = start - mv - 15
        how = f"徒歩約{mv}分" if h["distance_m"] <= 1600 else "電車で約35分"
        rows.append(f'<tr><td>{escape(h["name"])}</td><td>{how}</td><td class="num"><strong>{dep // 60}:{dep % 60:02d}</strong>ごろ</td></tr>')
    return Markup(
        f'<div class="table-wrap"><table><thead><tr><th>ホテル</th><th>会場まで</th><th class="num">宿を出る時刻</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def audience_label(text):
    if not text:
        return ""
    if ("商談" in text or "関係者" in text) and "一般" in text:
        return "業界関係者が中心（一般の人も入場できます。事前登録が必要なことが多いので公式サイトで確認してください）"
    if "商談" in text or "関係者" in text:
        return "業界関係者向け（商談や研究発表が目的です）"
    if "一般" in text:
        return "一般の方も来場できます"
    return text


def route_map(venue, station_page, hotels, goal_step, via=None, via_step=None):
    """駅から会場の正面までの道のりを地図に描く。viaに宿名の一部を入れると、その宿の前を通る。"""
    st = next(x for x in venue["stations"] if x.get("page") == station_page)
    pts = [{"n": 1, "name": f"{st['name']}の{st.get('exit', '改札')}", "lat": st["lat"], "lng": st["lng"]}]
    if via:
        h = next((x for x in hotels if via in x["name"]), None)
        if h:
            pts.append({"n": via_step, "name": f"{h['name']}の前", "lat": h["lat"], "lng": h["lng"]})
    f = venue["front"]
    pts.append({"n": goal_step, "name": f["name"], "lat": f["lat"], "lng": f["lng"]})
    data = json.dumps({"route": pts}, ensure_ascii=False).replace("</", "<\\/")
    return Markup(f'<div class="map map-route" data-map=\'{escape(data)}\'></div>'
                  '<p class="note">地図の番号は下の道順の番号と同じです。線は道のりのおおよその向きを示した目安です。実際は歩道や階段に沿って進みます。地図はOpenStreetMapを使っています。</p>')


def walk_chip(m):
    w = walk_min(m)
    if m > 3000:
        return f'<span class="walk far">会場から約{m / 1000:.1f}km</span>'
    return f'<span class="walk">徒歩{w}分</span>' if w <= 20 else '<span class="walk far">電車で1〜2駅</span>'


def quick_cards(items, limit=5, labels=None):
    """スマホで一目で選べる横長のカード。写真、名前、徒歩、評価、料金、予約ボタン。"""
    if not items:
        return Markup('<p class="empty">この条件で空いている宿は見つかりませんでした。日付か人数を変えて探してみてください。</p>')
    out = []
    for i, h in enumerate(items[:limit]):
        price = price_of(h)
        label = f'<span class="qc-label">{escape(labels[i])}</span>' if labels else ""
        img = f'<img src="{escape(h["image"])}" alt="{escape(h["name"])}の外観" loading="lazy">' if h.get("image") else '<span class="qc-noimg"></span>'
        bath = '<span class="chip chip-on">大浴場</span>' if h.get("daiyoku") or h.get("onsen") else ""
        price_html = (f'<span class="qc-price">{price_cond(h["offer"]) if h.get("offer") else "最安"}<strong>{yen(price)}</strong>から</span>'
                      if price else "")
        out.append(
            f'<div class="qc">'
            f'{label}<span class="qc-row">{img}<span class="qc-body"><span class="qc-name">{escape(h["name"])}</span>'
            f'<span class="qc-meta">{walk_chip(h["distance_m"])}{bath}</span>'
            f'<span class="qc-rate">{stars(h.get("review_avg"))}</span>{price_html}</span></span>'
            f'{book_pair(h, h.get("offer"))}</div>'
        )
    return Markup(f'<div class="qcs">{"".join(out)}</div>')


# 誰でも使えるわけではないプラン（fetch_cheap.py の RESTRICTED と同じ）
CHEAP_RESTRICTED = re.compile(r"歳以上|才以上|歳以下|限定.*身分証|身分証.*限定|会員限定|会員様限定|学生|女性限定|男性限定|レディース|カップル|ご夫婦|連泊|[2-9２-９]泊以上|シニア|誕生日|記念日")
CHEAP_MAX_KM = 12  # 安い宿を探す範囲（会場からの直線距離）。電車で30分前後で着く目安


def cheap_picks(venue, d, hotels):
    """会場の近く（3km以内の40軒）より外で、その夜に大人1人で安く泊まれる宿。fetch_cheap.py のデータから選ぶ。"""
    near = {h["hotelNo"] for h in hotels}
    rows, checked = {}, None
    for folder in sorted((DATA / "cheap").glob("*")):
        data = read_json(folder / f"{d}.json")
        if not data:
            continue
        checked = max(checked or "", data["checked"])
        for h in data["hotels"]:
            if h["hotelNo"] in near or h["price"] <= 2500 or CHEAP_RESTRICTED.search(h.get("plan") or ""):
                continue
            m = distance_m(venue["lat"], venue["lng"], h["lat"], h["lng"])
            if m > CHEAP_MAX_KM * 1000:
                continue
            if h["hotelNo"] not in rows or h["price"] < rows[h["hotelNo"]]["price"]:
                rows[h["hotelNo"]] = dict(h, distance_m=m)
    if not rows:
        return None
    items = sorted(rows.values(), key=lambda h: h["price"])
    private = [h for h in items if not h["dorm"]]
    dorm = [h for h in items if h["dorm"]]
    return {"private": private[:5], "dorm": dorm[:2], "checked": checked, "count": len(items),
            "min": private[0]["price"] if private else None}


def cheap_cards(items):
    """少し離れた安い宿のカード。会場からの直線距離と最寄り駅を出す（徒歩の分数は出さない）。"""
    out = []
    for h in items:
        img = f'<img src="{escape(h["image"])}" alt="{escape(h["name"])}の外観" loading="lazy">' if h.get("image") else '<span class="qc-noimg"></span>'
        st = f'<span class="chip">最寄り {escape(h["station"])}</span>' if h.get("station") else ""
        kind = '<span class="chip">相部屋・カプセル</span>' if h.get("dorm") else ""
        out.append(
            f'<div class="qc">'
            f'<span class="qc-row">{img}<span class="qc-body"><span class="qc-name">{escape(h["name"])}</span>'
            f'<span class="qc-meta"><span class="walk far">会場から約{h["distance_m"] / 1000:.1f}km</span>{st}{kind}</span>'
            f'<span class="qc-rate">{stars(h.get("review_avg"))}</span>'
            f'<span class="qc-price">{"ベッド1台" if h.get("dorm") else "1人1室"}で<strong>{yen(h["price"])}</strong>から</span></span></span>'
            f'{book_pair(h, h)}</div>'
        )
    return Markup(f'<div class="qcs">{"".join(out)}</div>')


def rank_tabs(items, limit=5, key="rk"):
    """近さ・レビュー・安さのボタンで、簡易ランキングを切り替える。"""
    def rate(h):
        try:
            return float(h.get("review_avg") or 0)
        except (TypeError, ValueError):
            return 0.0
    orders = [
        ("近さ", sorted(items, key=lambda h: h["distance_m"])),
        ("レビュー", sorted([h for h in items if rate(h) > 0], key=lambda h: (-rate(h), -(h.get("review_count") or 0)))),
        ("安さ", sorted([h for h in items if price_of(h)], key=lambda h: price_of(h))),
    ]
    tabs, panels = [], []
    for i, (name, lst) in enumerate(orders):
        tabs.append(f'<button type="button" role="tab" aria-selected="{"true" if i == 0 else "false"}" data-tab="{key}{i}">{name}</button>')
        labels = [f"{name}で{r + 1}位" for r in range(limit)]
        panels.append(f'<div role="tabpanel" id="{key}{i}"{"" if i == 0 else " hidden"}>{quick_cards(lst, limit, labels)}</div>')
    return Markup(f'<div class="tabs"><div class="tablist tablist-big" role="tablist" aria-label="並べ方">{"".join(tabs)}</div>{"".join(panels)}</div>')


def api_item(h):
    """画面の中で並べ替えるための、宿1軒分の情報（空室検索の返事と同じ形）。"""
    return {"name": h["name"], "jk": jalan_kw(h["name"]), "walk": walk_min(h["distance_m"]), "distance": dist_label(h["distance_m"]), "image": h.get("image", ""),
            "rate": h.get("review_avg"), "bath": bool(h.get("daiyoku") or h.get("onsen")),
            "per_person": price_of(h), "adults": adults_of(h["offer"]) if h.get("offer") else 0,
            "url": book_url(h, h.get("offer"))}


def stay_nights(e, venue):
    """泊まる日のボタンに出す夜。展示会は設営や前泊のある前日の夜から、会期の最終日の前夜まで。"""
    if not e:
        return []
    if len(e.get("runs") or []) > 1:
        # 日程ごとの夜をつなげる（同じ公演の別の日もここで選べる）
        out = []
        for a, b in e["runs"]:
            out += stay_nights(dict(e, start=a, end=b, runs=None), venue) or [
                (a, f"{date.fromisoformat(a).month}/{date.fromisoformat(a).day}", "当日")] if a >= TODAY.isoformat() else []
        # 日程が複数あると「初日」「2日目」が何度も並んで紛らわしいので、曜日を出す
        out = [(d, m, l if "前日" in l else WEEKDAYS[date.fromisoformat(d).weekday()] + "曜") for d, m, l in out]
        return out[:12] if len(out) > 1 else []
    start, end = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
    trade = is_trade(e)
    out = []
    md = lambda d: f"{d.month}/{d.day}"
    if venue.get("kind") == "exam":
        # 共通テストは試験の前の夜と1日目の夜（11/24〜）
        return [(d.isoformat(), md(d), "試験の前の夜" if i == 0 else f"{i}日目の夜") for i, d in enumerate(exam_nights()) if d >= TODAY]
    if venue.get("kind") == "exhibition" or trade:
        d = start - timedelta(days=1)
        if d >= TODAY:
            out.append((d.isoformat(), md(d), "前日・設営" if trade else "前日"))
    days = (end - start).days
    # 展示会は最終日の夜は泊まらない。ライブや大会は公演のあった夜に泊まるので最終日の夜まで
    count = max(days, 1) if (venue.get("kind") == "exhibition" or trade) else days + 1
    for i in range(count):
        d = start + timedelta(days=i)
        if d >= TODAY:
            out.append((d.isoformat(), md(d), ("初日" if i == 0 else f"{i + 1}日目") if days else "当日"))
    return out[:6] if len(out) > 1 else []


def stay_from(e):
    """宿を探す最初の夜。開催中のイベントは、もう過ぎた初日ではなく今日の夜から。"""
    return max(e["start"], TODAY.isoformat())


def is_trade(e):
    """業界関係者が中心のイベント（商談の展示会、学会など）。"""
    a = e.get("audience") or ""
    return "商談" in a or "関係者" in a


def rec_box(venue, hotels, by_people, default_date, adults="1", limit=6, nights=None, people=("1", "2", "3", "4")):
    """近いおすすめ宿。日付・人数・並べ方（距離・値段・レビュー）を選ぶと、その場で並べ替えて出し直す。"""
    adults = str(adults)
    preset = {n: [api_item(h) for h in with_offers(hotels, by_people.get(n, {}))] for n in ("1", "2", "3", "4")} if by_people else {}
    first = with_offers(hotels, by_people.get(adults, {})) if by_people else with_offers(hotels, None)
    data = json.dumps({"date": default_date if by_people else "", "people": preset}, ensure_ascii=False).replace("</", "<\\/")
    ppl = "".join(f'<label class="pp"><input type="radio" name="adults" value="{n}"{" checked" if n == adults else ""}><span>{n}人</span></label>'
                  for n in people)
    sorts = "".join(f'<label class="pp"><input type="radio" name="sort" value="{k}"{" checked" if k == "walk" else ""}><span>{v}</span></label>'
                    for k, v in (("walk", "距離"), ("price", "値段"), ("rate", "レビュー")))
    hint = (f'{jdate(default_date)}の夜に{adults}人で1部屋に泊まれる宿が{len(first)}軒あります。会場に近い順です。' if by_people
            else "日付と人数を選ぶと、空いている宿に切り替わります。")
    return Markup(
        f'<form class="search rec" data-venue="{venue["slug"]}" data-limit="{limit}">'
        + (f'<p class="rec-label">泊まる夜</p><div class="search-people rec-nights" role="group" aria-label="泊まる夜">'
           + "".join(f'<label class="pp"><input type="radio" name="night" value="{d}"{" checked" if d == default_date else ""}><span>{md}の夜<small>{escape(l)}</small></span></label>' for d, md, l in nights)
           + '</div>' if nights else '') +
        f'<label class="search-date"><span>{"ほかの日" if nights else "泊まる日"}</span><input type="date" name="date" value="{default_date}" min="{TODAY.isoformat()}"></label>'
        f'<p class="rec-label">人数</p><div class="search-people" role="group" aria-label="人数">{ppl}</div>'
        f'<p class="rec-label">並べ方</p><div class="search-people rec-sort" role="group" aria-label="並べ方">{sorts}</div>'
        f'<script type="application/json" class="rec-data">{data}</script></form>'
        f'<div class="rec-result" aria-live="polite"><p class="hint">{hint}</p>{quick_cards(first, limit)}</div>'
        + ('<button type="button" class="btn btn-sign btn-block rec-live">いまの空室で調べ直す</button>'
           '<p class="search-note">空室は毎朝調べています。大きなイベントの日は数時間で埋まる宿もあるので、予約の前にこのボタンで楽天トラベルの今の空室に切り替えてください。</p>' if by_people else '') +
        '<p class="search-note">会場から' + km(venue) + '以内の宿を楽天トラベルの空室から出しています。料金は1部屋に泊まるときの1人あたりの最安値です。</p>'
    )


def food_map(venue, spots, stays=None):
    """飲食店の位置を地図に出す。spotsの番号は表の番号と同じ。staysは宿の位置。"""
    pins = [{"n": i, "name": s["name"], "lat": s["lat"], "lng": s["lng"], "sub": f'{s.get("genre", "")}　{s.get("budget", "")}',
             "url": hp_url(s)} for i, s in enumerate(spots, 1) if s.get("lat") and s.get("lng")]
    if not pins:
        return Markup("")
    data = json.dumps({"venue": {"name": venue["name"], "lat": venue["lat"], "lng": venue["lng"]}, "spots": pins,
                       "stays": [{"name": h["name"], "lat": h["lat"], "lng": h["lng"]} for h in (stays or [])]},
                      ensure_ascii=False).replace("</", "<\\/")
    return Markup(f'<div class="map map-food" data-map=\'{escape(data)}\'></div>')


def people_switch(hotels, by_people, limit=5):
    """人数のボタンを押すと、その人数で泊まれる近い宿に切り替わる。"""
    tabs, panels = [], []
    for i, n in enumerate(("1", "2", "3", "4")):
        items = with_offers(hotels, by_people.get(n, {}))
        tabs.append(f'<button type="button" role="tab" aria-selected="{"true" if i == 0 else "false"}" data-tab="ps{n}">{n}人</button>')
        panels.append(f'<div role="tabpanel" id="ps{n}"{"" if i == 0 else " hidden"}>{quick_cards(items, limit)}</div>')
    return Markup(f'<div class="tabs"><div class="tablist tablist-big" role="tablist" aria-label="泊まる人数">{"".join(tabs)}</div>{"".join(panels)}</div>')


def search_box(venue, default_date, adults="1"):
    """日付と人数を選んで、その場で空室を探すフォーム。結果はサーバーのPHPが楽天に問い合わせて返す。"""
    btns = "".join(f'<label class="pp"><input type="radio" name="adults" value="{n}"{" checked" if str(n) == str(adults) else ""}><span>{n}人</span></label>'
                   for n in (1, 2, 3, 4))
    return Markup(
        f'<form class="search" data-venue="{venue["slug"]}"><label class="search-date"><span>泊まる日</span>'
        f'<input type="date" name="date" value="{default_date}" min="{TODAY.isoformat()}" required></label>'
        f'<div class="search-people" role="group" aria-label="人数">{btns}</div>'
        '<button type="submit" class="btn btn-primary btn-block">空いている宿を探す</button>'
        '<p class="search-note">会場から' + km(venue) + '以内の宿を、楽天トラベルの空室から近い順に出します。料金は1人あたりの最安値です。</p>'
        '<div class="search-result" aria-live="polite"></div></form>'
    )


def more_buttons(items):
    """詳しいページへの大きなボタン。items は (リンク先, 見出し, 説明) の並び。"""
    return Markup('<div class="more">' + "".join(
        f'<a class="more-btn" href="{escape(href)}"><strong>{escape(t)}</strong><span>{escape(d)}</span></a>' for href, t, d in items
    ) + "</div>")


def median(xs):
    xs = sorted(x for x in xs if x)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2


def event_stats(hotels, vacancy, base, history):
    """その日だけの数字。空いている宿の数、ふだんの土曜日と比べた料金、空室の減り方。"""
    if not vacancy:
        return None
    total = len(hotels)
    ids = {h["hotelNo"] for h in hotels}
    near = {h["hotelNo"] for h in hotels if h["distance_m"] <= 1000}
    rows = []
    for n in ("1", "2", "3", "4"):
        v = {k: o for k, o in vacancy["by_people"].get(n, {}).items() if k in ids}
        rows.append({"n": n, "open": len(v), "near": len(set(v) & near),
                     "min": min((o["per_person"] for o in v.values()), default=None),
                     "median": median(o["per_person"] for o in v.values())})
    stats = {"total": total, "near_total": len(near), "rows": rows, "one": rows[0]}
    if base and base.get("checkin") != vacancy.get("checkin"):
        ev, bs = vacancy["by_people"].get("1", {}), base["by_people"].get("1", {})
        common = [k for k in ev if k in bs and k in ids]
        if len(common) >= 3:
            ratio = median(ev[k]["per_person"] for k in common) / median(bs[k]["per_person"] for k in common)
            stats.update(ratio=round(ratio, 1), base_date=base["checkin"], compared=len(common))
    log = (history or {}).get("log", [])
    if len(log) >= 2:
        first, last = log[0], log[-1]
        stats.update(hist_from=first["checked"], hist_open_from=first.get("open1"), hist_open_now=last.get("open1"))
    return stats


def people_tabs(hotels, by_people, checkin):
    """人数を切り替えて、その人数で泊まれる宿の比較表を見せる。"""
    if not by_people:
        return Markup("")
    tabs, panels = [], []
    for i, n in enumerate(("1", "2", "3", "4")):
        items = with_offers(hotels, by_people.get(n, {}))
        tabs.append(f'<button type="button" role="tab" aria-selected="{"true" if i == 0 else "false"}" data-tab="p{n}">{n}人</button>')
        head = f'<p class="note">{jdate(checkin)}に大人{n}人が1部屋に泊まれる宿は{len(items)}軒です。料金は1人あたりの最安値です。</p>'
        panels.append(f'<div role="tabpanel" id="p{n}"{"" if i == 0 else " hidden"}>{head}{compare_table(items, f"{n}人1室で1人あたり")}</div>')
    return Markup(f'<div class="tabs"><div class="tablist" role="tablist" aria-label="人数">{"".join(tabs)}</div>{"".join(panels)}</div>')


# ---- イベントごとに違う中身を、毎日のデータから作る --------------------------
def _hist_at(history, days_ago, key="open1"):
    """履歴から、だいたいdays_ago日前の値を返す（その日がなければいちばん近い古い日）。"""
    log = (history or {}).get("log", [])
    target = (TODAY - timedelta(days=days_ago)).isoformat()
    older = [x for x in log if x["checked"] <= target]
    if not older:
        return None
    return older[-1].get(key)


def run_labels(e):
    """開催日の欄に1行ずつ出す日程（例 2/20（土）〜2/21（日））。"""
    def md(iso):
        d = date.fromisoformat(iso)
        return f"{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）"
    return [md(a) if a == b else f"{md(a)}〜{md(b)}" for a, b in (e.get("runs") or [])]


def run_rows(e, venue, hotels):
    """同じ公演の日程ごとに、その夜に空いている宿の数、歩いて行ける宿の空き、いちばん近い空いている宿と料金を出す。"""
    if len(e.get("runs") or []) < 2:
        return []
    near = {h["hotelNo"] for h in hotels if h["distance_m"] <= 1000}
    order = {h["hotelNo"]: h for h in hotels}
    rows = []
    for d, md, label in stay_nights(e, venue):
        vac = read_json(DATA / "vacancy" / vslug(venue) / f"{d}.json")
        one = ((vac or {}).get("by_people") or {}).get("1") or {}
        two = ((vac or {}).get("by_people") or {}).get("2") or {}
        open_h = [order[k] for k in one if k in order]
        first = min(open_h, key=lambda h: h["distance_m"]) if open_h else None
        price = lambda h: one[h["hotelNo"]]["per_person"]
        cheap = min(open_h, key=price) if open_h else None
        rated = [h for h in open_h if h.get("review_avg")]
        best = max(rated, key=lambda h: (float(h["review_avg"]), -h["distance_m"])) if rated else None
        picks = {"walk": first, "price": cheap, "rate": best}
        rows.append({"date": d, "label": f"{jdate(d)}の夜", "checked": bool(vac), "open": len(open_h), "near": len(set(one) & near),
                     "picks": {k: ({"h": h, "price": price(h)} if h else None) for k, h in picks.items()},
                     "min1": min((o["per_person"] for o in one.values()), default=None),
                     "min2": min((o["per_person"] for o in two.values()), default=None),
                     "first": first, "first_price": one[first["hotelNo"]]["per_person"] if first else None})
    return rows


def night_rows(e, venue, hotels):
    """泊まる夜ごとの空き具合。歩ける宿の空き、全体の空き、1人1室と2人1室の最安、1週間前との差。"""
    out = []
    ids = {h["hotelNo"] for h in hotels}
    near = {h["hotelNo"] for h in hotels if h["distance_m"] <= 1000}
    sd = stay_from(e)
    for d, md, label in stay_nights(e, venue) or [(sd, f"{int(sd[5:7])}/{int(sd[8:10])}", "当日")]:
        vac = read_json(DATA / "vacancy" / vslug(venue) / f"{d}.json")
        if not vac:
            continue
        hist = read_json(DATA / "vacancy_history" / vslug(venue) / f"{d}.json")
        one = {k: o for k, o in vac["by_people"].get("1", {}).items() if k in ids}
        two = {k: o for k, o in vac["by_people"].get("2", {}).items() if k in ids}
        week = _hist_at(hist, 7)
        out.append({"date": d, "label": label, "open": len(one), "near_open": len(set(one) & near),
                    "min1": min((o["per_person"] for o in one.values()), default=None),
                    "min2": min((o["per_person"] for o in two.values()), default=None),
                    "week_ago": week, "diff": (len(one) - week) if week is not None else None,
                    "checked": vac.get("checked")})
    return out


def fill_pace(venue):
    """この会場で、空きが1週間にどれくらい減っているか（記録のある全日付の中央値）。"""
    rates = []
    for f in (DATA / "vacancy_history" / vslug(venue)).glob("*.json"):
        h = read_json(f)
        log = (h or {}).get("log", [])
        if len(log) < 2 or h["checkin"] < TODAY.isoformat():
            continue
        first, last = log[0], log[-1]
        days = (date.fromisoformat(last["checked"]) - date.fromisoformat(first["checked"])).days
        if days >= 5 and first.get("open1"):
            rates.append((first["open1"] - last["open1"]) / days * 7)
    if len(rates) < 3:
        return None
    # 空きが減っていない日（0）も数に入れる。共通のmedianは0を外すので、ここでは使わない
    rates.sort()
    m = len(rates) // 2
    mid = rates[m] if len(rates) % 2 else (rates[m - 1] + rates[m]) / 2
    return {"per_week": round(mid, 1), "dates": len(rates)}


def pair_saving(e, venue, hotels):
    """2人で来るとき、1室にすると1人あたりいくら安いか（両方の料金がある宿の中央値）。"""
    vac = read_json(DATA / "vacancy" / vslug(venue) / f"{stay_from(e)}.json")
    if not vac:
        return None
    ids = {h["hotelNo"] for h in hotels}
    one, two = vac["by_people"].get("1", {}), vac["by_people"].get("2", {})
    both = [k for k in one if k in two and k in ids]
    if len(both) < 3:
        return None
    diff = median(one[k]["per_person"] - two[k]["per_person"] for k in both)
    return {"saving": int(diff), "hotels": len(both), "two_open": len([k for k in two if k in ids])}


def entrance_for(e, venue):
    """このイベントが使うホールの入口。会場の設定に入口の場所があるときだけ。"""
    for ent in venue.get("entrances", []):
        if re.search(ent["match"], e.get("hall") or ""):
            return ent
    return None


def hotels_from_entrance(hotels, ent, limit=5):
    """ホールの入口から近い順に宿を並べ直す。"""
    out = []
    for h in hotels:
        m = round(math.hypot((h["lat"] - ent["lat"]) * 111000, (h["lng"] - ent["lng"]) * 111000 * math.cos(math.radians(ent["lat"]))))
        out.append(dict(h, entrance_m=m))
    return sorted(out, key=lambda h: h["entrance_m"])[:limit]


def lunch_split(lunch):
    """ランチを、一人で手早く済ませる店と、打ち合わせや会食に使える店に分ける（予算から）。"""
    def low(b):
        m = re.search(r"(\d+)", (b or "").replace(",", ""))
        return int(m.group(1)) if m else 0
    quick = [s for s in lunch if low(s.get("budget")) <= 1501 and "居酒屋" not in (s.get("genre") or "")]
    meet = [s for s in lunch if low(s.get("budget")) >= 2001]
    return quick[:5], meet[:5]


def far_links(e, venue):
    """新幹線や飛行機で帰る人向けに、ターミナル駅の周りの宿を楽天で日付入りで探すリンク。"""
    out = []
    d = date.fromisoformat(stay_from(e))
    d2 = d + timedelta(days=1)
    for a in venue.get("far_areas", []):
        url = ("https://search.travel.rakuten.co.jp/ds/vacant/searchVacant/?f_teikei=&f_dai=japan"
               f"&f_chu={a['chu']}&f_shou={a['shou']}&f_sai={a.get('sai', '')}"
               f"&f_nen1={d.year}&f_tuki1={d.month}&f_hi1={d.day}&f_nen2={d2.year}&f_tuki2={d2.month}&f_hi2={d2.day}"
               "&f_otona_su=1&f_heya_su=1&f_hyoji=30&f_image=1&f_sort=hotel&f_layout=list&f_ptn=jd&f_cd=02")
        out.append({"name": a["name"], "why": a.get("why", ""), "url": moshimo(url)})
    return out


REDIRECTS = []


def price_label(r):
    """料金の上がり方を言葉にする。1.5倍以上は高い日、1.1倍以下はまだふだんの料金の日。"""
    if r is None:
        return None
    if r >= 1.5:
        return ("hot", f"料金はふだんの約{r}倍")
    if r <= 1.1:
        return ("calm", "料金はふだんとほぼ同じ")
    return ("mid", f"料金はふだんの約{r}倍")


def price_badge(e):
    lb = price_label(e.get("price_ratio")) if e["end"] >= TODAY.isoformat() else None
    return f'<span class="price-badge {lb[0]}">{escape(lb[1])}</span>' if lb else ""


def event_table(events, venue_slug, limit=None):
    rows = events[:limit] if limit else events
    if not rows:
        return Markup('<p class="note">これから開催されるイベントの情報を取得しています。</p>')
    cells = []
    for e in rows:
        hall = f'<span class="sub">{escape(e["hall"])}</span>' if e.get("hall") else ""
        name = (escape(e["name"]) if e["end"] < TODAY.isoformat()
                else f'<a href="/{venue_slug}/{escape(e["slug"])}/">{escape(e["name"])}</a>')
        cells.append(f'<tr><td class="date">{period(e, br=True)}</td><td>{name}{hall}{price_badge(e)}</td></tr>')
    body = "".join(cells)
    return Markup('<div class="table-wrap"><table class="t-events"><thead><tr><th class="date">開催日</th><th>イベント</th></tr>'
                  f"</thead><tbody>{body}</tbody></table></div>")


def shop_img(s):
    if not s.get("photo"):
        return ""
    return (f'<a class="shop-img" href="{escape(hp_url(s))}" rel="nofollow sponsored noopener" target="_blank" tabindex="-1">'
            f'<img src="{escape(s["photo"])}" alt="{escape(s["name"])}の料理" width="64" height="64" loading="lazy"></a>')


def hp_url(s):
    """ホットペッパーの店のページへのリンク。バリューコマースの設定があれば、報酬の付くMyLinkの形にする（予約完了で報酬）。"""
    url = s.get("url") or ""
    vc = SITE.get("valuecommerce_hotpepper") or {}
    if not (vc.get("sid") and url.startswith("https://www.hotpepper.jp/")):
        return url
    from urllib.parse import quote
    base = url.split("?")[0]
    return (f"https://ck.jp.ap.valuecommerce.com/servlet/referral?sid={vc['sid']}&pid={vc['pid']}"
            f"&vc_url={quote(base + '?vos=' + vc['vos'], safe='')}")


def restaurant_table(shops, limit=3, base="宿から", start=1, budget="予算"):
    rows = "".join(
        f'<tr><td><div class="shop">{shop_img(s)}<div><span class="no">{start + i}</span><a href="{escape(hp_url(s))}" rel="nofollow sponsored noopener" target="_blank">{escape(s["name"])}</a>'
        f'<span class="sub">{escape(s["genre"])}</span>'
        f'<a class="btn btn-sign btn-small shop-btn" href="{escape(hp_url(s))}" rel="nofollow sponsored noopener" target="_blank">空席を見て予約する</a></div></div></td><td>{escape(s["budget"])}</td><td class="num">{dist_label(s["distance_m"])}</td></tr>'
        for i, s in enumerate(shops[:limit])
    )
    return Markup(f'<div class="table-wrap"><table><thead><tr><th>店</th><th>{budget}</th><th class="num">{base}</th></tr></thead>'
                  f"<tbody>{rows}</tbody></table></div>")


def buildings(hall):
    """会場ホールの書き方から、どの展示棟かを読み取る。"""
    found = []
    for key, name in (("東", "東展示棟"), ("西", "西展示棟"), ("南", "南展示棟"), ("会議", "会議棟"), ("GYM", "有明GYM-EX")):
        if key in (hall or ""):
            found.append(name)
    return found


# ---- ページの組み立て -------------------------------------------------

H2_RE = re.compile(r'<h2(?: id="([^"]+)")?>(.*?)</h2>', re.S)


def add_toc(body):
    toc = []

    def repl(m):
        n = len(toc) + 1
        hid = m.group(1) or f"s{n}"
        toc.append({"id": hid, "text": unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()})
        return f'<h2 id="{hid}">{m.group(2)}</h2>'

    return H2_RE.sub(repl, body), toc


def breadcrumb_ld(crumbs):
    return json.dumps({
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": c["name"], "item": SITE["base_url"] + c["path"]}
                            for i, c in enumerate(crumbs)],
    }, ensure_ascii=False)


HERO_DIR = "images/hero"


def short_name(n):
    """タイトルに並べるための短い展示会名。回数、会場の注記、副題を落とす。"""
    m = re.match(r"【(.+?)】", n)  # 【AI-PAX 2026 冬】のような頭の略称はそれを使う
    if m:
        n = m.group(1)
    n = re.sub(r"\(.*?\)|（.*?）|～.*?～|~.*?~|【.*?】", " ", n)
    n = re.sub(r"\s*\[(BREX関西)\].*$", r" \1", n)
    n = re.sub(r"^第\d+回\s*|\s*\[東京\]|\s+-\s*.*$|-Mas-$|\s+第\d+回.*$|\s*&\s*Building Show|\s+20\d\d\s*$", "", n)
    n = re.sub(r"\s+", " ", n).strip(" -")
    # 長い英語名は最初の3語まで
    if re.fullmatch(r"[A-Za-z0-9 .&'’-]+", n) and len(n) > 18:
        n = " ".join(n.split()[:3])
    return n[:24]


def group_title(e):
    """同時開催をまとめたページの名前。検索される名前（lead）を先頭に、2〜3展まで並べる。"""
    members = [e] + list(e.get("members", []))
    names, seen = [], set()
    for pat in e.get("group_lead", []):
        for m in members:
            if re.search(pat, m["name"]):
                x = short_name(m["name"])
                if x and x not in seen:
                    seen.add(x)
                    names.append(x)
                break
    for m in members:
        x = short_name(m["name"])
        if x and x not in seen:
            seen.add(x)
            names.append(x)
    shown = names[:3]
    rest = len(names) - len(shown)
    if len(shown) == 1:
        return shown[0]
    return "・".join(shown) + (f"ほか{rest}展" if rest > 0 else "")


def hero_tiles(stats, hotels, near):
    if stats:
        tiles = [("空いている宿", str(stats["one"]["open"]), f"/{stats['total']}軒"),
                 ("歩いて行ける宿の空き", str(stats["one"]["near"]), f"/{stats['near_total']}軒")]
        if stats.get("ratio"):
            tiles.append(("料金はイベントのない日の", f"{stats['ratio']}", "倍"))
        elif stats["one"].get("min"):
            tiles.append(("いちばん安い宿", f"{stats['one']['min']:,}", "円"))
        return tiles
    tiles = [("近くの宿", str(len(hotels)), "軒"), ("歩いて行ける宿", str(len(near)), "軒")]
    if hotels:
        tiles.append(("近い宿まで徒歩", str(walk_min(hotels[0]["distance_m"])), "分"))
    return tiles


A_TAG = re.compile(r'<a\b[^>]*>', re.S)


def nofollow_external(html):
    """サイトの外へ出るリンクには、すべて rel="nofollow" を付ける。"""
    def fix(m):
        tag = m.group(0)
        href = re.search(r'href=["\']([^"\']*)', tag)
        if not href or not href.group(1).startswith(("http://", "https://", "//")) or href.group(1).startswith(SITE["base_url"]):
            return tag
        rel = re.search(r'rel=(["\'])([^"\']*)\1', tag)
        if rel:
            if "nofollow" in rel.group(2).split():
                return tag
            return tag[:rel.start()] + f'rel="nofollow {rel.group(2)}"' + tag[rel.end():]
        return tag[:-1] + ' rel="nofollow">'
    return A_TAG.sub(fix, html)


def km(venue):
    r = venue.get("search_radius_km", 3.0)
    return f"{r:g}km"


# ---- クリニックの近くの宿 ---------------------------------------------------
# 美容医療を連想させる茶色系（イベントのページとは色を分ける）
CLINIC_COLORS = {"key": "clinic", "color": "#7A5440", "soft": "#F6EFE9", "mark": "#E3B873", "mark_deep": "#A97B35"}

def stay_points(h):
    """術後に部屋で過ごす時間が長い人が見ておきたい点を、楽天の施設情報から拾う。医療の説明はしない。"""
    texts = " ".join((h.get("facilities") or []) + (h.get("room_facilities") or []) + [h.get("special") or ""])
    out = []
    if "ルームサービス" in texts:
        out.append("ルームサービス")
    if "電子レンジ" in texts:
        out.append("電子レンジ")
    elif "キッチン" in texts:
        out.append("キッチン")
    if "コインランドリー" in texts:
        out.append("コインランドリー")
    if "加湿器" in texts:
        out.append("加湿器")
    if re.search(r"女性|レディース|ルームキーがないと客室階", texts):
        out.append("女性向けの配慮")
    return out


def stay_table(items, limit=15):
    rows = []
    for h in items[:limit]:
        pts = stay_points(h)
        rows.append(f'<tr><td><a href="{escape(book_url(h, h.get("offer")))}" rel="nofollow sponsored noopener" target="_blank">{escape(h["name"])}</a></td>'
                    f'<td class="num">{dist_label(h["distance_m"])}<span class="sub">徒歩約{walk_min(h["distance_m"])}分</span></td>'
                    f'<td>{("<span class=chips>" + "".join(f"<span class=chip>{escape(x)}</span>" for x in pts) + "</span>") if pts else "-"}</td></tr>')
    return Markup('<div class="table-wrap"><table class="t-stay"><thead><tr><th>ホテル</th><th class="num">クリニックまで</th>'
                  f'<th>嬉しい設備</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def clinic_pages(clinic, ctx, all_clinics):
    path = f"/clinic/{clinic['slug']}/"
    near = ctx["hotels"][0] if ctx["hotels"] else None
    shots = read_json(DATA / "shots" / "clinics.json", {}) or {}
    s = shots.get(clinic.get("shot_url") or "")
    shot = {"src": "/images/shots/" + quote(s["file"].split("/", 1)[1]), "alt": f"{clinic['group']}の公式サイトの画面"} if s else None
    return [{
        "path": path, "template": "clinic.html", "has_map": True, "place_word": "クリニック",
        # 美容医療を連想させる茶色系（イベントのページとは色を分ける）
        "genre": CLINIC_COLORS,
        "clinic": clinic,
        "title": f"{clinic['name']}に近いホテル 手術の前後に泊まれる宿{len(ctx['hotels'])}軒",
        "description": (f"{clinic['name']}（{clinic['address'].split(' ')[0]}）から近い順に、泊まれるホテルを{len(ctx['hotels'])}軒まとめました。"
                        + (f"いちばん近いのは{near['name']}で歩いて約{walk_min(near['distance_m'])}分です。" if near else "")
                        + "チェックアウトの時刻やルームサービスなど、部屋で過ごしやすい設備も比べられます。"),
        "breadcrumbs": [{"name": "トップ", "path": "/"}, {"name": "美容医療クリニック近くのホテル", "path": "/clinic/"}, {"name": clinic["name"], "path": path}],
        "shot": shot,
        "float_cta": {"href": "#hotels", "label": "空いている近い宿を見る"},
    }]


def clinic_hub(all_clinics, ctxs):
    return {"path": "/clinic/", "template": "clinics.html", "place_word": "クリニック", "clinics": all_clinics, "clinic_ctx": ctxs,
            "genre": CLINIC_COLORS,
            "title": f"美容医療クリニック近くのホテル 遠方から手術を受ける人の宿{len(all_clinics)}院分",
            "description": "美容外科の手術を受けるために遠方からクリニックへ行く人に向けて、院ごとに歩いて行けるホテルを近い順にまとめました。部屋で過ごしやすい設備や、診療時間と駅からのアクセスも確かめられます。",
            "breadcrumbs": [{"name": "トップ", "path": "/"}, {"name": "美容医療クリニック近くのホテル", "path": "/clinic/"}]}


def station_table(venue):
    rows = "".join(f"<tr><th>{escape(s['name'])}</th><td>{escape(s.get('line', ''))}</td><td>{escape(s.get('access') or f"徒歩約{s['walk_min']}分")}</td></tr>"
                   for s in sorted(venue.get("stations", []), key=lambda s: s["walk_min"]))
    return Markup(f'<div class="table-wrap"><table><thead><tr><th>駅</th><th>路線</th><th>{venue.get("place_word", "会場")}まで</th></tr></thead><tbody>{rows}</tbody></table></div>')


def hero_name(text):
    return re.sub(r'[\\/:*?"<>|#%&\s]+', "", text)[:60] + ".jpg"


def vslug(venue):
    """宿と空室のデータを置いている会場（有明アリーナなどはビッグサイトのものを使う）。"""
    return venue.get("hotel_area") or venue["slug"]


def load_hotels(venue):
    hotels = read_json(DATA / "hotels" / f"{vslug(venue)}.json", {"hotels": []})["hotels"]
    if venue.get("hotel_area"):
        # 距離をこの会場から測り直す
        hotels = [dict(h, distance_m=distance_m(venue["lat"], venue["lng"], h["lat"], h["lng"])) for h in hotels]
        hotels = sorted((h for h in hotels if h["distance_m"] <= venue.get("search_radius_km", 3.0) * 1000),
                        key=lambda h: h["distance_m"])[:venue.get("max_hotels", 200)]
    if venue.get("hub"):
        # 会場へ歩いて行かず、駅からシャトルバスで行く会場（セキスイハイムスーパーアリーナ）は、距離をその駅から測る（11/22〜）
        hb = venue["hub"]
        hotels = sorted((dict(h, venue_m=h["distance_m"], distance_m=distance_m(hb["lat"], hb["lng"], h["lat"], h["lng"])) for h in hotels),
                        key=lambda h: h["distance_m"])
    return hotels


def hub_text(s, venue):
    """駅から行く会場では、「会場まで徒歩」などの言い方をその駅を起点に直す。"""
    hb = (venue or {}).get("hub")
    if not hb or not s:
        return s
    n = hb["name"]
    for a, b in (("会場まで徒歩", f"{n}から徒歩"), ("会場にいちばん近い", f"{n}にいちばん近い"), ("会場から近い順", f"{n}から近い順"),
                 ("会場まで歩ける", f"{n}から歩ける"), ("会場まで歩いて行ける", f"{n}から歩いて行ける"), ("歩いて行ける宿", f"{n}から歩ける宿"),
                 ("近い宿まで徒歩", f"{n}から徒歩"), ("会場から約", f"{n}から約"), ("会場に近い順", f"{n}に近い順")):
        s = s.replace(a, b)
    return s


def venue_summary(venue):
    hotels = load_hotels(venue)
    return {"slug": venue["slug"], "name": venue["name"], "area_label": venue.get("area_label", ""),
            "hotels": len(hotels), "near": sum(1 for h in hotels if h["distance_m"] <= 1000),
            "stations": venue.get("stations", [])}


AREA_GROUPS = [
    ("有明・お台場エリア", ["tokyo-big-sight", "ariake-arena", "tokyo-garden-theater", "toyota-arena-tokyo"]),
    ("水道橋・九段下エリア", ["tokyo-dome", "nippon-budokan"]),
    ("有楽町・東京駅エリア", ["tokyo-international-forum"]),
    ("両国エリア", ["ryogoku-kokugikan"]),
    ("原宿・渋谷エリア", ["yoyogi-national-gymnasium", "nhk-hall"]),
    ("千駄ヶ谷・青山エリア", ["japan-national-stadium", "tokyo-taiikukan"]),
    ("池袋エリア", ["sunshine-city"]),
    ("平和島・大森エリア", ["trc-tokyo"]),
    ("横浜・みなとみらいエリア", ["pacifico-yokohama", "k-arena-yokohama", "pia-arena-mm", "yokohama-buntai"]),
    ("新横浜エリア", ["yokohama-arena"]),
    ("調布・府中エリア", ["keio-arena-tokyo"]),
    ("埼玉・所沢エリア", ["belluna-dome"]),
    ("千葉・幕張エリア", ["makuhari-messe", "lala-arena-tokyo-bay"]),
    ("大阪エリア", ["kyocera-dome-osaka", "osaka-jo-hall", "mydome-osaka", "intex-osaka"]),
    ("神戸エリア", ["kobe-world-hall"]),
    ("名古屋エリア", ["vantelin-dome-nagoya", "ig-arena", "nippon-gaishi-hall", "oasis21", "portmesse-nagoya"]),
    ("セントレア・常滑エリア", ["aichi-sky-expo"]),
    ("広島エリア", ["hiroshima-green-arena"]),
    ("四国エリア", ["aibahama-park"]),
    ("福岡エリア", ["mizuho-paypay-dome", "marine-messe-fukuoka"]),
    ("北海道エリア", ["sapporo-dome"]),
    ("東北エリア", ["sekisui-heim-super-arena"]),
]
VENUE_TAGS = {
    "tokyo-big-sight": ["展示会", "同人誌即売会", "アート"], "ariake-arena": ["ライブ", "スポーツ"],
    "tokyo-garden-theater": ["ライブ"], "tokyo-dome": ["ライブ", "大型イベント"], "nippon-budokan": ["ライブ"],
    "tokyo-international-forum": ["コンサート", "舞台"], "ryogoku-kokugikan": ["大相撲"],
    "yoyogi-national-gymnasium": ["ライブ", "スポーツ"], "nhk-hall": ["コンサート", "公開番組"],
    "japan-national-stadium": ["サッカー", "ライブ", "陸上"], "tokyo-taiikukan": ["スポーツ", "ライブ"],
    "toyota-arena-tokyo": ["ライブ", "バスケットボール"], "makuhari-messe": ["展示会", "ライブ", "ゲーム"],
    "pacifico-yokohama": ["学会", "展示会", "コンサート"], "k-arena-yokohama": ["ライブ"], "pia-arena-mm": ["ライブ"],
    "yokohama-arena": ["ライブ", "スポーツ"],
    "trc-tokyo": ["同人誌即売会", "ファンイベント"], "sunshine-city": ["展示会", "アニメ・ゲーム"],
    "intex-osaka": ["展示会"], "kyocera-dome-osaka": ["ライブ", "大型イベント"], "osaka-jo-hall": ["ライブ", "コンサート"], "mydome-osaka": ["展示会", "即売会"], "vantelin-dome-nagoya": ["ライブ", "大型イベント"], "mizuho-paypay-dome": ["ライブ", "大型イベント"], "portmesse-nagoya": ["展示会"], "sapporo-dome": ["ライブ", "大型イベント"], "marine-messe-fukuoka": ["ライブ", "展示会"], "ig-arena": ["ライブ", "スポーツ"], "kobe-world-hall": ["ライブ", "コンサート"], "aibahama-park": ["コスプレ", "アニメ"], "oasis21": ["コスプレ", "イベント広場"], "sekisui-heim-super-arena": ["ライブ", "コンサート"], "keio-arena-tokyo": ["ライブ", "スポーツ"], "belluna-dome": ["ライブ", "大型イベント"], "aichi-sky-expo": ["展示会", "ライブ"], "hiroshima-green-arena": ["ライブ", "スポーツ"],
    "lala-arena-tokyo-bay": ["ライブ", "バスケットボール"], "yokohama-buntai": ["ライブ", "スポーツ"],
}
SPORTS = re.compile(r"サッカー|Jリーグ|J1|マラソン|ラグビー|陸上|大相撲|リーグ|選手権|大会|試合|ホームゲーム|開幕戦|vs|VS|BOXING|ボクシング|ONE |格闘|バスケ|バレー|フィギュア|Championship|GAME\.|太極拳")


# ---- イベントのジャンル（検索結果の文言と色を変える） ------------------------
# 同じ日に展示会とライブが重なっても、タイトル・説明文・色・最初の一文が変わる。
GENRES = {
    "trade": {"label": "展示会・商談会", "tail": "前泊と連泊ができる宿", "color": "#12507A", "soft": "#E8F1F7",
              "lead": "出展や出張で泊まる人向けに、設営のある前日の夜から会期中まで、1人1室の料金と空室を並べています。"},
    "academic": {"label": "学会・試験", "tail": "前日入りして泊まる宿", "color": "#4A5D73", "soft": "#EDF0F4",
                 "lead": "前日の夜に入って朝ゆっくり会場に着けるよう、会場から近い順に、前日の空室と朝食つきのプランを見つけやすくしています。"},
    "sports": {"label": "スポーツ・格闘技", "tail": "試合の後に泊まる宿", "color": "#1F6B4A", "soft": "#E7F3EC",
               "lead": "試合が終わってから歩いて戻れる距離を基準に、2人で1室にしたときの1人あたりの料金もあわせて出しています。"},
    "pop": {"label": "即売会・ファンイベント", "tail": "朝いちばんに会場へ着ける宿", "color": "#C2561B", "soft": "#FBEFE6",
            "lead": "始発より早く並びたい人向けに、会場まで歩ける宿と、宿を出る時刻の目安を先に出しています。"},
    "live": {"label": "ライブ・公演", "tail": "終演後に歩いて帰れる宿", "color": "#2B2F4A", "soft": "#ECEDF3",
             "lead": "終演後に電車に乗らずに戻れる距離の宿を先に並べ、1人でも2人でも泊まれる料金を出しています。"},
    "cosplay": {"label": "コスプレイベント", "tail": "着替えや荷物置きに戻れる近い宿", "color": "#7A3E8C", "soft": "#F3ECF6",
                "lead": "衣装やキャリーで荷物が多い人向けに、会場まで歩いて戻れる宿を近い順に並べ、開催日の空室と1人あたりの料金を出しています。"},
    "general": {"label": "一般向けイベント", "tail": "開催日に空いている宿", "color": "#13697A", "soft": "#E6F2F4",
                "lead": "開催日の夜に空いている宿を会場から近い順に並べ、人数を選ぶだけで1人あたりの料金がわかります。"},
}
GENRE_RULES = [
    ("cosplay", re.compile(r"コスプレ|池ハロ|マチ★アソビ|マチアソビ|ストリートフェスタ|ホココス|acosta|アコスタ", re.I)),
    ("academic", re.compile(r"学会|学術|研究会|研究大会|入学試験|入試|試験|検定|審査|カンファレンス|Conference|シンポジウム", re.I)),
    ("general", re.compile(r"就活|就職|インターン|キャリア|セミナー|説明会|合同企業|コンテスト|学校選び|相談会|ビアフェス|ビールフェス|BEER ?FES|オクトーバーフェスト|婚活|街コン|出会いの祭典|農林水産FEST|就農|わんにゃん|ペット博|トミカ博|MLBx|講座|講習|食べる・たいせつ|ふわふわアドベンチャー|モノ ?ヴィレッジ|スポーツパーク|縁結び|ナイトヨガ|はたちのつどい|成人の日|EDIX|ウェルディング", re.I)),
    ("pop", re.compile(r"デュエル・マスターズ|コミックマーケット|コミケ|COMIC|コミコン|即売会|同人|ゲームショウ|ホビー|ワンダーフェスティバル|ワンフェス|カードゲーム|ポケモン|デザインフェスタ|ハンドメイド|謎解|ファンフェスティバル|ファンフェス|AnimeJapan|アニメ|超会議|フリマ|フリーマーケット|バザール|ふるさと納税", re.I)),
    ("sports", re.compile(r"拳法|トライアウト|ソフトボール|SPECIAL MATCH|サッカー|Jリーグ|J1|マラソン|EKIDEN|駅伝|ラグビー|陸上|大相撲|B\.LEAGUE|リーグ|選手権|試合|ホームゲーム|開幕戦|\bvs\b|BOXING|ボクシング|RIZIN|K-1|格闘|プロレス|バスケ|バレー|フィギュアスケート|Championship|カップ|Cup|天皇杯|皇后杯|体操|ダンス|バトン|ZUMBA|SLS", re.I)),
    ("live", re.compile(r"LIVE|ライブ|TOUR|ツアー|コンサート|CONCERT|公演|フェス|FES|FESTIVAL|歌合戦|ミュージカル|ファンミ|FAN-?CON|Fan Event|ファンイベント|感謝祭|ワンマン|Anniversary|定期演奏|リサイタル|舞台|Day ?\d", re.I)),
    ("trade", re.compile(r"EXPO|展|フェア|WEEK|ウィーク|見本市|SEMICON|JIMTOF|メッセ|総合展|技術展|Japan ?20\d\d|ショー|Show", re.I)),
]


def genre_key(e, venue=None):
    text = f"{e.get('name', '')} {e.get('content', '')}"
    content = e.get("content") or ""
    # 技能や作品を競う大会は、出場者が前の日に入って泊まるので学会・試験と同じ型にする（11/26〜、技能五輪など）
    if re.search(r"技能五輪|アビリンピック|技能競技|ロボット.{0,12}競技会|創造コンテスト|ロボコン", text):
        return "academic"
    if "即売会" in content:
        return "pop"
    if "スポーツ" in content:
        return "sports"
    if "音楽" in content:
        return "live"
    if "学会" in content or "試験" in content:
        return "academic"
    for key, pat in GENRE_RULES:
        if pat.search(text):
            return key
    if is_trade(e) or "展示会" in content:
        return "trade"
    if (venue or {}).get("kind") == "arena" or (e.get("venue_kind") == "arena"):
        return "live"
    return "general"


def genre(e, venue=None):
    """会場の周りに歩いて行ける宿がない会場（札幌ドーム）は、会場の設定の genre_text で文言を差し替える。"""
    key = genre_key(e, venue)
    return dict(GENRES[key], key=key, **((venue or {}).get("genre_text", {}).get(key, {})))


def short_period(e):
    a, b = date.fromisoformat(e["start"]), date.fromisoformat(e["end"])
    if len(e.get("runs") or []) > 1:
        return f"{a.month}/{a.day}ほか"
    return f"{a.month}/{a.day}" if a == b else f"{a.month}/{a.day}〜{b.month}/{b.day}"


# 公式サイトの画面がないとき、開催概要に入れるジャンルの写真（ファイル名, 説明）
GENRE_PHOTOS = [
    (re.compile(r"バスケ|B\.LEAGUE|BASKETBALL", re.I), "バスケットボールの試合.jpg", "バスケットボールの試合のイメージ"),
]


def genre_photo(e):
    text = f"{e.get('name', '')} {e.get('content', '')}"
    for pattern, file, alt in GENRE_PHOTOS:
        if pattern.search(text):
            out = DIST / "images" / "photos" / file
            if not out.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / "assets" / "photos" / file, out)
            return {"src": "/images/photos/" + quote(file), "alt": alt}
    return None


def card_image(v):
    """トップの会場カードに使う写真。会場の写真があれば切り抜いて使い、なければファーストビューの画像。"""
    src = v.get("hero_photos", {}).get("venue")
    path = ROOT / "assets" / "photos" / src if src else None
    if not path or not path.exists():
        return f"/{HERO_DIR}/{hero_name(v['name'] + 'に近いホテル')}"
    out = DIST / "images" / "venues" / f"{v['name']}の外観.jpg"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as im:
            im = im.convert("RGB")
            W, H = 640, 336
            r = max(W / im.width, H / im.height)
            im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
            x, y = (im.width - W) // 2, (im.height - H) // 2
            im.crop((x, y, x + W, y + H)).save(out, "JPEG", quality=80, optimize=True, progressive=True)
    return f"/images/venues/{v['name']}の外観.jpg"


def home_data(ctxs):
    """トップページ用に、全会場をまとめた情報を作る。"""
    today = TODAY.isoformat()
    cards, all_up = {}, []
    for ctx in ctxs:
        v = ctx["venue"]
        offers = (ctx["sat_vacancy"] or {}).get("by_people", {}).get("1") or {}
        prices = [o["per_person"] for o in offers.values() if o.get("per_person")]
        nxt = next((e for e in ctx["events"] if e.get("public")), ctx["events"][0] if ctx["events"] else None)
        cards[v["slug"]] = {
            "slug": v["slug"], "name": v["name"], "area_label": v.get("area_label", ""), "tags": VENUE_TAGS.get(v["slug"], []),
            "hotels": len(ctx["hotels"]), "near": len(ctx["near_hotels"]),
            "nearest": walk_min(ctx["hotels"][0]["distance_m"]) if ctx["hotels"] else None,
            "stations": sorted(v.get("stations", []), key=lambda s: s["walk_min"])[:2],
            "min_price": min(prices) if prices else None, "next": nxt, "count": len(ctx["events"]),
            "img": card_image(v),
        }
        for e in ctx["events"]:
            all_up.append(dict(e, venue_slug=v["slug"], venue_name=v["name"], venue_kind=v.get("kind")))
    all_up.sort(key=lambda e: (e["start"], e["name"]))
    soon_end = (TODAY + timedelta(days=21)).isoformat()
    public = [e for e in all_up if e.get("public")]
    genres = [
        ("展示会・見本市", [e for e in all_up if e["venue_kind"] == "exhibition" and not e.get("public")]),
        ("同人誌・アート・ファンイベント", [e for e in all_up if e["venue_kind"] == "exhibition" and e.get("public")]),
        ("ライブ・コンサート", [e for e in all_up if e["venue_kind"] == "arena" and not SPORTS.search(e["name"])]),
        ("スポーツ・格闘技・相撲", [e for e in all_up if e["venue_kind"] == "arena" and SPORTS.search(e["name"])]),
    ]
    groups = [(g, [cards[s] for s in slugs if s in cards]) for g, slugs in AREA_GROUPS]
    groups = [(g, cs) for g, cs in groups if cs]
    all_series = [dict(sr, venue_slug=c["venue"]["slug"], venue_name=c["venue"]["name"]) for c in ctxs for sr in c["series"]]
    return {"series_public": [x for x in all_series if not x.get("trade")], "series_trade": [x for x in all_series if x.get("trade")],
            "groups": groups, "soon": [e for e in public if e["start"] <= soon_end][:15], "genres": genres,
            "total_events": len(all_up), "total_venues": len(cards), "saturday": ctxs[0]["saturday"]}


def by_month(events, months=3):
    """トップのジャンル別の欄で、今月から3か月分（11月なら1月末まで）を月ごとに分ける（11/15に持ち主の要望）。"""
    keys = []
    y, m = TODAY.year, TODAY.month
    for _ in range(months):
        keys.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out = []
    for y, m in keys:
        evs = [e for e in events if date.fromisoformat(max(e["start"], TODAY.isoformat())).timetuple()[:2] == (y, m)]
        if evs:
            out.append((f"{y}年{m}月" if y != TODAY.year else f"{m}月", evs))
    return out


def multi_event_table(events, limit=None):
    """いくつかの会場のイベントをまとめた表。会場の列を付ける。"""
    rows = events[:limit] if limit else events
    if not rows:
        return Markup('<p class="note">これから開催されるイベントの情報を取得しています。</p>')
    body = "".join(
        f'<tr><td class="date">{period(e, br=True)}</td><td><a href="/{e["venue_slug"]}/{escape(e["slug"])}/">{escape(e["name"])}</a>'
        f'<span class="sub">{escape(e["venue_name"])}</span></td></tr>' for e in rows)
    return Markup('<div class="table-wrap"><table class="t-events"><thead><tr><th class="date">開催日</th><th>イベントと会場</th></tr>'
                  f"</thead><tbody>{body}</tbody></table></div>")


def find_box(default_date):
    """トップのいちばん上の検索。イベント名・アーティスト名・会場名で、載っているかをその場で確かめる（11/23〜）。
    載っていなければ、その場所の近くで空いている宿を楽天トラベルから出す（api/near.php）。"""
    ppl = "".join(f'<label class="pp"><input type="radio" name="adults" value="{n}"{" checked" if n == "1" else ""}><span>{n}人</span></label>'
                  for n in ("1", "2", "3", "4"))
    return Markup(
        '<form class="find" autocomplete="off" role="search">'
        '<label class="find-label" for="find-q">行くイベントや会場の名前で探す</label>'
        '<div class="find-row"><input id="find-q" type="search" name="q" placeholder="例　米津玄師、コミケ、東京ドーム" enterkeyhint="search">'
        '<button type="submit" class="btn btn-primary">探す</button></div>'
        '<div class="find-result" aria-live="polite"></div>'
        f'<div class="find-near" hidden><p class="find-near-q"></p><label class="search-date"><span>泊まる日</span><input type="date" name="date" value="{default_date}" min="{TODAY.isoformat()}"></label>'
        f'<div class="search-people" role="group" aria-label="人数">{ppl}</div>'
        '<button type="button" class="btn btn-primary btn-block find-near-go">この場所の近くで空いている宿を探す</button><div class="find-near-result" aria-live="polite"></div></div>'
        '</form>'
    )


def top_search(cards, default_date):
    """トップページの検索。会場・日付・人数・並べ方を選ぶと、その場で空いている宿を出す。"""
    opts = "".join(f'<option value="{c["slug"]}">{escape(c["name"])}</option>' for _, cs in cards for c in cs)
    ppl = "".join(f'<label class="pp"><input type="radio" name="adults" value="{n}"{" checked" if n == "1" else ""}><span>{n}人</span></label>'
                  for n in ("1", "2", "3", "4"))
    sorts = "".join(f'<label class="pp"><input type="radio" name="sort" value="{k}"{" checked" if k == "walk" else ""}><span>{v}</span></label>'
                    for k, v in (("walk", "距離"), ("price", "値段"), ("rate", "レビュー")))
    return Markup(
        '<form class="search rec rec-top" data-limit="6">'
        f'<label class="search-date"><span>会場</span><select name="venue"><option value="">会場を選ぶ</option>{opts}</select></label>'
        f'<label class="search-date"><span>泊まる日</span><input type="date" name="date" value="{default_date}" min="{TODAY.isoformat()}"></label>'
        f'<p class="rec-label">人数</p><div class="search-people" role="group" aria-label="人数">{ppl}</div>'
        f'<p class="rec-label">並べ方</p><div class="search-people rec-sort" role="group" aria-label="並べ方">{sorts}</div>'
        '<script type="application/json" class="rec-data">{"date":"","people":{}}</script>'
        '<button type="submit" class="btn btn-primary btn-block">空いている宿を探す</button></form>'
        '<div class="rec-result" aria-live="polite"></div>'
        '<p class="search-note">楽天トラベルの空室から、会場の近くで泊まれる宿を出します。料金は1部屋に泊まるときの1人あたりの最安値です。</p>'
    )


def group_events(venue, events):
    """同じ会期の同時開催展（JAPAN BUILD TOKYOの構成展など）に、お互いへのリンクを持たせる。

    ページは展示会ごとに1枚ずつ残す。検索する人は自分の行く展示会の名前で探すので、
    まとめページにするとタイトルから名前が消えて弱くなる。代わりに各ページから同時開催の
    展示会へ行き来できるようにする。
    """
    rules = read_json(ROOT / "config" / "groups" / f"{venue['slug']}.json", []) or []
    for rule in rules:
        pat = re.compile(rule["match"])
        hits = [e for e in events if pat.search(e["name"])]
        by_start = {}
        for e in hits:
            by_start.setdefault(e["start"], []).append(e)
        for start, members in by_start.items():
            if len(members) < 2:
                continue
            for e in members:
                e["group_label"] = rule["label"]
                e["siblings"] = [{"name": m["name"], "slug": m["slug"], "hall": m.get("hall", "")} for m in members if m is not e]
    return events


def event_key(e):
    """同じイベントかどうかをイベント名で見るための形。空白や記号、全角半角の違いをなくす。"""
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", e["name"]).lower())


def same_titled(a, b):
    if not (a["start"] <= b["end"] and b["start"] <= a["end"]) or not a.get("url") or a.get("url") != b.get("url"):
        return False
    # 「超特急」と「超特急『BULLET TRAIN 1st DOME LIVE Signal』」のように、片方の名前がもう片方の頭と同じなら同じ公演（11/22〜）
    ka, kb = sorted((event_key(a), event_key(b)), key=len)
    if len(ka) >= 2 and kb.startswith(ka):
        return True
    q = [re.search(r"[「『]([^」』]+)[」』]", unicodedata.normalize("NFKC", x["name"])) for x in (a, b)]
    return bool(q[0] and q[1]) and event_key({"name": q[0].group(1)}) == event_key({"name": q[1].group(1)})


def merge_runs(venue, events):
    """同じ会場で同じ名前の公演が日をあけて何度かあるとき、1つのページにまとめる。
    URLは日付の付いていない最初のものを使い、ほかの日程のURLはそこへ転送する。"""
    by = {}
    for e in events:
        key = event_key(e)
        # 書き方の違う同じ公演（UNICORNとユニコーンなど）は、会期が重なり、公式サイトと「」の中の題名が同じなら同じものとみなす
        for k, es in by.items():
            if any(same_titled(e, x) for x in es):
                key = k
                break
        by.setdefault(key, []).append(e)
    out = []
    for name, es in by.items():
        if len(es) == 1:
            out.append(es[0])
            continue
        es = sorted(es, key=lambda x: x["start"])
        base = next((x for x in es if not re.search(r"-\d{8}$", x["slug"])), es[0])
        up = [x for x in es if x["end"] >= TODAY.isoformat()]
        main = dict(up[0] if up else es[-1])
        main["slug"] = base["slug"]
        # 名前は前のまま。ただし「超特急」と「超特急『…』」のように、かっこや空白でツアー名が続く長いほうがあればそちらを使う（URLは前のまま）
        main["name"] = base["name"]
        for x in es:
            rest = x["name"][len(main["name"]):]
            if x["name"].startswith(main["name"]) and rest[:1] in "「『(（ 　":
                main["name"] = x["name"]
        # 公式で「2日間の公演」と「その中の1日」が別々に載っていると日付が重なって出るので、重なる日程・続いた日程は1つにする（11/15）
        runs = []
        for a, b in sorted({(x["start"], x["end"]) for x in (up or es)}):
            if runs and a <= (date.fromisoformat(runs[-1][1]) + timedelta(days=1)).isoformat():
                runs[-1] = (runs[-1][0], max(runs[-1][1], b))
            else:
                runs.append((a, b))
        main["runs"] = runs
        out.append(main)
        for x in es:
            if x["slug"] != base["slug"]:
                REDIRECTS.append((f"/{venue['slug']}/{x['slug']}/", f"/{venue['slug']}/{base['slug']}/"))
    return sorted(out, key=lambda x: (x["start"], x["name"]))


def venue_context(venue):
    hotels = load_hotels(venue)
    events = read_json(DATA / "events" / f"{venue['slug']}.json", {"events": []})["events"]
    restaurants = read_json(DATA / "restaurants" / f"{vslug(venue)}.json", {"by_hotel": {}})["by_hotel"]
    lunch = (read_json(DATA / "restaurants" / f"{venue['slug']}.json", {}) or {}).get("lunch", [])
    # ランチは居酒屋より食堂やカフェなどを先に出す（居酒屋のランチは数が足りないときだけ）
    pub = [s for s in lunch if "居酒屋" in (s.get("genre") or "")]
    lunch = sorted([s for s in lunch if s not in pub], key=lambda s: s["distance_m"])[:8]
    lunch += sorted(pub, key=lambda s: s["distance_m"])[:max(0, 8 - len(lunch))]
    events = group_events(venue, merge_runs(venue, events))
    upcoming = [e for e in events if e["end"] >= TODAY.isoformat()]
    sat = TODAY + timedelta(days=(5 - TODAY.weekday()) % 7 or 7)
    series = []
    for sr in read_json(ROOT / "config" / "series" / f"{venue['slug']}.json", []) or []:
        pat = re.compile(sr["match"])
        matched = [e for e in events if pat.search(e["name"])]
        nxt = next((e for e in matched if e["end"] >= TODAY.isoformat()), None)
        series.append(dict(sr, events=matched, next=nxt))
    for e in events:
        e["series"] = next((sr["slug"] for sr in series if e in sr["events"]), None)
        # 一般の人が来られるイベント（泊まりで来る人が多い）
        trade_series = any(sr.get("trade") for sr in series if sr["slug"] == e["series"])
        e["public"] = (bool(e["series"]) and not trade_series) or "一般" in (e.get("audience") or "")
    # イベントの夜の料金が、イベントのない同じ曜日の種類の日の何倍か（一覧で高い日と穴場の日を見分けるため。11/21〜）
    for e in upcoming:
        sd = stay_from(e)
        vac = read_json(DATA / "vacancy" / vslug(venue) / f"{sd}.json")
        if not vac:
            continue
        kind = "weekend" if date.fromisoformat(sd).weekday() in (4, 5) else "weekday"
        bd = (read_json(DATA / "baseline" / f"{vslug(venue)}.json", {}) or {}).get(kind)
        bv = read_json(DATA / "vacancy" / vslug(venue) / f"{bd}.json") if bd else None
        st = event_stats(hotels, vac, bv, None)
        if st and st.get("ratio"):
            e["price_ratio"] = st["ratio"]
        if st:
            e["my"] = {"night": sd, "min": st["one"]["min"], "open": st["one"]["open"], "near": st["one"]["near"],
                       "near_total": st["near_total"], "ratio": st.get("ratio")}
    return {
        "series": series,
        "venue": venue,
        "hotels": hotels,
        "near_hotels": [h for h in hotels if h["distance_m"] <= 1000],
        "nights": calendar_nights(venue, hotels, upcoming),
        "all_events": events,
        "events": upcoming,
        "public_events": [e for e in upcoming if e.get("public")],
        "trade_events": [e for e in upcoming if not e.get("public")],
        "restaurants": restaurants,
        "lunch": lunch,
        "shots": read_json(DATA / "shots" / f"{venue['slug']}.json", {}) or {},
        "saturday": sat.isoformat(),
        "sat_vacancy": read_json(DATA / "vacancy" / vslug(venue) / f"{sat.isoformat()}.json"),
    }


PEOPLE_PAGES = [
    ("hitori", "1", "1人"), ("futari", "2", "2人"), ("3nin", "3", "3人"), ("4nin", "4", "4人"),
]


def md(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.month}/{d.day}"


# 検索結果でクリックされるよう、タイトルと説明文にそのページでしか分からない数字を入れる（11/12に持ち主OK）
ALIASES = (read_json(ROOT / "config" / "aliases.json", {}) or {}).get("artists", {})


def vtitle(venue):
    """タイトル用の会場名。検索で使われている旧名や愛称を添える（ナゴヤドームなど、11/28〜）。"""
    return f"{venue['name']}（{venue['title_alias']}）" if venue.get("title_alias") else venue["name"]


def etitle(name):
    """タイトル用のイベント名。検索で使われている呼び名を添える（トラジャなど、11/28〜）。"""
    name = name.replace("、", " ").replace("｜", " ")
    for full, short in ALIASES.items():
        if full in name and short not in name:
            return name.replace(full, f"{full}（{short}）", 1)
    return name


def cheap_nights(venue, hotels, n, days=14):
    """これから2週間のうち、空室を調べてある夜ごとの最安値（人数別ページ、11/28〜）。
    土曜の夜はイベントで高いことが多く、「安い」で探す人にタイトルの値段が合わなかったため。"""
    byno = {h["hotelNo"]: h for h in hotels}
    out = []
    for i in range(days):
        d = TODAY + timedelta(days=i)
        vac = read_json(DATA / "vacancy" / vslug(venue) / f"{d.isoformat()}.json")
        if not vac:
            continue
        offers = {k: o for k, o in vac["by_people"].get(n, {}).items() if k in byno}
        row = {"date": d.isoformat(), "open": len(offers), "min": None}
        if offers:
            k = min(offers, key=lambda k: offers[k]["per_person"])
            row.update(min=offers[k]["per_person"], hotel=dict(byno[k], offer=offers[k]),
                       near=sum(1 for x in offers if byno[x]["distance_m"] <= 1000))
        out.append(row)
    return out


def cheapest_night(nights):
    rows = [r for r in nights if r["min"]]
    return min(rows, key=lambda r: (r["min"], r["date"])) if rows else None


def people_title(venue, label, n, st, nights=None):
    row = st["rows"][int(n) - 1] if st else None
    best = cheapest_night(nights or [])
    if best and (not row or not row["min"] or best["min"] < row["min"]):
        price = f"{best['min']:,}円から" if n == "1" else f"1人{best['min']:,}円から"
        return f"{vtitle(venue)}近くの{label}で泊まれる安いホテル {md(best['date'])}の夜なら{price}"
    if not row or not row["min"]:
        return f"{vtitle(venue)}近くのホテルに{label}で泊まる 1人あたりの料金と空室"
    price = f"{row['min']:,}円から" if n == "1" else f"1人{row['min']:,}円から"
    return f"{vtitle(venue)}近くの{label}で泊まれる安いホテル {price}{row['open']}軒空き"


def people_lead(venue, label, n, st, saturday, nights=None):
    row = st["rows"][int(n) - 1] if st else None
    best = cheapest_night(nights or [])
    out = ""
    if best and (not row or not row["min"] or best["min"] < row["min"]):
        who = "1人1室" if n == "1" else f"{label}で1人あたり"
        out = f"{md(best['date'])}（{'月火水木金土日'[date.fromisoformat(best['date']).weekday()]}）の夜なら、{who}{best['min']:,}円から泊まれます。"
    if row and row["min"]:
        out += f"{md(saturday)}（土）の夜に{label}で泊まれる空室は{row['open']}軒、1人あたり{row['min']:,}円からです。"
    return out


def events_title(venue, events):
    months = []
    for e in events:
        d = date.fromisoformat(max(e["start"], TODAY.isoformat()))
        if (d.year, d.month) not in months:
            months.append((d.year, d.month))
        if len(months) == 2:
            break
    if not months:
        return f"{vtitle(venue)}の開催予定イベント一覧"
    if len(months) == 1 or months[0][0] == months[1][0]:
        span = f"{months[0][0]}年" + "・".join(f"{m}月" for _, m in months)
    else:
        span = "・".join(f"{y}年{m}月" for y, m in months)
    return f"{vtitle(venue)}のイベント予定 {span}の全{len(events)}件と近いホテル"


def events_desc(venue, events):
    soon = [f"{md(max(e['start'], TODAY.isoformat()))}の{e['name']}" for e in events[:3]]
    head = f"{venue['name']}でこれから開催されるイベントは全{len(events)}件です。" + (f"次は{'、'.join(soon)}。" if soon else "")
    return head + "イベントごとに会場に近いホテルと開催日の空室を確かめられます。"


def event_lead(e, st, sd):
    if not st:
        return ""
    one = st["one"]
    if not one["open"]:
        return f"{md(sd)}の夜は会場の近くの{st['total']}軒が1人1室ではすべて満室です（{md(TODAY)}時点）。"
    return f"{md(sd)}の夜に1人で泊まれる空室は{one['open']}軒、最安{one['min']:,}円です（{md(TODAY)}時点）。"


# ChatGPTなどが答えにそのまま引けるよう、その日の泊まり方を言い切りの文で書く（11/17〜）
def stay_advice(hotels, vacancy, stay_date, label=None, event=None, venue=None, st=None, people_page=None):
    bp = (vacancy or {}).get("by_people") or {}
    n = people_page or "1"
    items = with_offers(hotels, bp.get(n)) if bp.get(n) else []
    if not items:
        return Markup("")
    near = min(items, key=lambda h: h["distance_m"])
    cheap = min(items, key=lambda h: h["offer"]["per_person"])
    def fact(h):
        where = f"会場から約{dist_label(h['distance_m'])}" if h["distance_m"] > 3000 else f"会場まで徒歩約{walk_min(h['distance_m'])}分"
        return f"{where}、{price_cond(h['offer'])}{h['offer']['per_person']:,}円から"
    night = f"{md(stay_date)}の夜"
    out = []
    if event:
        out.append(f"{event['name']}で{night}に{venue['name']}の近くに泊まるなら、空いている中で会場にいちばん近いのは{near['name']}（{fact(near)}）です。")
    else:
        out.append(f"{venue['name']}の近くに{label}で泊まるなら、{night}に空いている中で会場にいちばん近いのは{near['name']}（{fact(near)}）です。")
    if cheap["hotelNo"] != near["hotelNo"]:
        out.append(f"安さを優先するなら{cheap['name']}（{fact(cheap)}）です。")
    if event and bp.get("2"):
        two = with_offers(hotels, bp["2"])
        if two:
            t = min(two, key=lambda h: h["distance_m"])
            out.append(f"2人で1室に泊まるなら、{t['name']}が1人あたり{t['offer']['per_person']:,}円からです。")
    if event and st and st.get("ratio"):
        r = st["ratio"]
        base = f"イベントのない{'週末' if date.fromisoformat(st['base_date']).weekday() in (4, 5) else '平日'}"
        if r >= 1.5:
            line = f"この日の料金は{base}の約{r}倍まで上がっています。"
            if venue.get("far_areas") and not venue.get("hub"):
                fa = venue["far_areas"][0]
                line += f"近くが高すぎるときは、{fa['name']}に泊まる手もあります（{fa['why']}）。"
            out.append(line)
        elif r <= 1.1:
            out.append(f"料金はまだ{base}とほぼ同じで、イベントによる値上がりは出ていません。")
    # 歩いて行ける宿の残りの数と日ごとの空きは文に書かず、ページで見てもらう（11/20〜。ChatGPTが答えだけ持ち帰らないように）
    if event:
        shrink = st and st.get("hist_open_from") and st.get("hist_open_now") is not None and st["hist_open_now"] < st["hist_open_from"]
        few = st and st.get("near_total") and st["one"]["near"] * 3 <= st["near_total"]
        what = "開催日ごとの空きと、歩いて行ける宿があと何軒空いているか" if len(event.get("runs") or []) > 1 else "歩いて行ける宿があと何軒空いているか"
        if shrink or few:
            out.append(f"歩いて行ける宿は{md(st['hist_from']) + 'に調べたときより' if shrink else ''}空きが減っています。{what}は、このページの「近いおすすめ宿」で人数を選ぶと宿の名前と料金つきで見られます。")
        else:
            out.append(f"{what}は、このページの「近いおすすめ宿」で人数を選ぶと宿の名前と料金つきで見られます。")
    if event:
        out.append(f"空室と料金は{md(TODAY)}の朝に楽天トラベルで調べたものです。いまの空きは、このページの「いまの空室で調べ直す」で楽天トラベルに問い合わせ直して確かめられます。")
    else:
        out.append(f"空室と料金は{md(TODAY)}の朝に楽天トラベルで調べたものです。ほかの日の空きは、このページの「日付を変えて探す」でその場で調べられます。イベントの日は料金が上がるので、行くイベントが決まっていればイベントのページで開催日の空室を確かめてください。")
    return Markup('<div class="advice"><p class="advice-h">' + ("この日の泊まり方" if event else f"{label}で泊まるときの選び方") + "</p><p>" + "".join(str(Markup.escape(x)) for x in out) + "</p></div>")


# 会場ごとの宿の料金カレンダー（11/22〜）。毎朝取っている空室と料金から、夜ごとに「ふだんの何倍か」と歩いて行ける宿の空きを並べる
def calendar_nights(venue, hotels, events):
    vdir = DATA / "vacancy" / vslug(venue)
    base = read_json(DATA / "baseline" / f"{vslug(venue)}.json", {}) or {}
    bvac = {k: read_json(vdir / f"{d}.json") for k, d in base.items() if d}
    nights = {}
    for f in sorted(vdir.glob("*.json")) if vdir.exists() else []:
        d = f.stem
        if d < TODAY.isoformat() or (TODAY + timedelta(days=100)).isoformat() < d:
            continue
        vac = read_json(f)
        if not vac:
            continue
        kind = "weekend" if date.fromisoformat(d).weekday() in (4, 5) else "weekday"
        st = event_stats(hotels, vac, bvac.get(kind), None)
        if not st:
            continue
        evs = [e for e in events if e["start"] <= d <= e["end"]]
        nights[d] = {"date": d, "ratio": st.get("ratio"), "min": st["one"]["min"], "near": st["one"]["near"],
                     "near_total": st["near_total"], "events": evs, "is_base": d in base.values()}
    # イベントがあるのにまだ空室を取れていない夜（翌朝に回った分）は「調べ中」として出す
    end = (TODAY + timedelta(days=100)).isoformat()
    for e in events:
        d = max(e["start"], TODAY.isoformat())
        while d <= min(e["end"], end):
            if d not in nights:
                nights[d] = {"date": d, "pending": True, "events": [x for x in events if x["start"] <= d <= x["end"]]}
            d = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
    return nights


def price_calendar(venue, nights):
    """3か月分の月ごとの表。調べていない夜は灰色のまま。"""
    out = []
    first = TODAY.replace(day=1)
    for i in range(3):
        y, m = first.year + (first.month - 1 + i) // 12, (first.month - 1 + i) % 12 + 1
        cells = ['<span class="cal-h">' + w + "</span>" for w in "月火水木金土日"]
        d0 = date(y, m, 1)
        cells += ['<span class="cal-d cal-x"></span>'] * d0.weekday()
        d = d0
        while d.month == m:
            n = nights.get(d.isoformat())
            past = d < TODAY
            ev = n["events"][0] if n and n["events"] else None
            evl = (f'<a href="/{venue["slug"]}/{ev["slug"]}/">{escape(ev["name"] if len(ev["name"]) <= 7 else ev["name"][:6] + "…")}</a>' if ev else "")
            if n and not past and n.get("pending"):
                cells.append(f'<span class="cal-d cal-pend"><b>{d.day}</b><span class="cal-r">調べ中</span><span class="cal-n">順に調べます</span>{evl}</span>')
            elif n and not past:
                lb = price_label(n["ratio"]) if n["ratio"] is not None and not n["is_base"] else ("calm", "")
                cls = lb[0] if lb else "calm"
                r = ("ふだん" if n["is_base"] or (n["ratio"] or 0) <= 1.1 else f"{n['ratio']}倍")
                price = (f"{n['min'] / 10000:.1f}万円〜" if n["min"] >= 10000 else f"{n['min']:,}円〜") if n["min"] else "満室"
                more = f'<span class="cal-more">他{len(n["events"]) - 1}件</span>' if len(n["events"]) > 1 else ""
                cells.append(f'<span class="cal-d {cls}"><b>{d.day}</b><span class="cal-r">{r}</span>'
                             f'<span class="cal-p">{price}</span><span class="cal-n">空き{n["near"]}軒</span>{evl}{more}</span>')
            elif past:
                cells.append(f'<span class="cal-d cal-none cal-past"><b>{d.day}</b></span>')
            else:
                # イベントのない夜は宿の料金もふだんどおりなので、「調べていない」ではなく「イベントなし」と出す（11/22〜）
                cells.append(f'<span class="cal-d cal-free"><b>{d.day}</b><span class="cal-n">イベントなし</span></span>')
            d += timedelta(days=1)
        out.append(f'<h3>{y}年{m}月</h3><div class="cal">{"".join(cells)}</div>')
    return Markup("".join(out))


def calendar_summary(venue, nights):
    """そのカレンダーからわかることを言い切りの文で書く。"""
    ev = [n for n in nights.values() if n["events"] and n.get("ratio") is not None and not n.get("is_base")]
    if not ev:
        return ""
    top = max(ev, key=lambda n: n["ratio"])
    calm = [n for n in ev if n["ratio"] <= 1.1]
    hot = [n for n in ev if n["ratio"] >= 1.5]
    s = (f"これから3か月で{venue['name']}の近くの宿がいちばん高くなるのは{md(top['date'])}の夜で、"
         f"{top['events'][0]['name']}の日です。1人1室の料金はイベントのない日の約{top['ratio']}倍になっています。")
    if hot:
        s += f"ふだんの1.5倍以上になる夜は{len(hot)}日あります。"
    if calm:
        s += f"一方で、イベントがあってもふだんとほぼ同じ料金で泊まれる夜が{len(calm)}日あります（{'、'.join(md(n['date']) for n in sorted(calm, key=lambda n: n['date'])[:4])}など）。"
    return s


def pages_for(venue, ctx):
    v = f"/{venue['slug']}/"
    home = {"name": "トップ", "path": "/"}
    hub = {"name": venue["name"], "path": v}
    cta = {"href": v + "#hotels", "label": "会場に近いホテルを見る"}
    n = len(ctx["hotels"])
    nearest = ctx["hotels"][0] if ctx["hotels"] else None
    sat_st = event_stats(ctx["hotels"], ctx["sat_vacancy"], None, None)
    pages = [
        {"path": v, "template": "venue.html",
         "title": f"{vtitle(venue)}に近いホテル 会場から近い順に{n}軒" if n else f"{vtitle(venue)}に近いホテル",
         "description": (f"{venue['name']}にいちばん近いホテルは{nearest['name']}で会場から直線で約{dist_label(nearest['distance_m'])}です。"
                         f"徒歩圏の{len(ctx['near_hotels'])}軒と周辺のホテルを会場から近い順にまとめました。") if nearest
         else f"{venue['name']}の周辺にあるホテルを会場から近い順にまとめています。",
         "breadcrumbs": [home, hub], "float_cta": {"href": "#search", "label": "日付と人数で空室を探す"},
         "hero": {"file": hero_name(f"{venue['name']}に近いホテル"), "title": venue.get("hero_name", venue["name"]), "lead": "に近いホテル",
                  "photo": venue.get("hero_photos", {}).get("venue"),
                  "sub": venue["address"], "tiles": hero_tiles(None, ctx["hotels"], ctx["near_hotels"]),
                  "alt": f"{venue['name']}に近いホテルの数と会場までの徒歩時間"}},
        {"path": v + "hotels/", "template": "hotels.html",
         "title": f"{vtitle(venue)}周辺のホテルを地図と比較表で選ぶ",
         "description": f"{venue['name']}から{km(venue)}以内のホテルを、地図と比較表で並べました。距離、料金、口コミの評価、大浴場の有無で並べ替えや絞り込みができます。",
         "breadcrumbs": [home, hub, {"name": "ホテルの比較", "path": v + "hotels/"}],
         "float_cta": {"href": v, "label": "おすすめのホテルを見る"}, "has_map": True},
        *[{"path": f"{v}{slug}/", "template": "people.html", "people": n, "people_label": label,
           "nights": cheap_nights(venue, ctx["hotels"], n),
           "title": people_title(venue, label, n, sat_st, cheap_nights(venue, ctx["hotels"], n)),
           "h1": f"{venue['name']}近くのホテルに{label}で泊まる 1人あたりの料金と空室",
           "description": people_lead(venue, label, n, sat_st, ctx["saturday"], cheap_nights(venue, ctx["hotels"], n))
                          + f"{venue['name']}の近くで{label}で1部屋に泊まれるホテルを、会場からの距離と1人あたりの料金で比べました。近い宿、安い宿、評価の高い宿のおすすめもまとめています。",
           "breadcrumbs": [home, hub, {"name": f"{label}で泊まる", "path": f"{v}{slug}/"}],
           "float_cta": {"href": "#best", "label": f"{label}で泊まれるおすすめを見る"}, "has_map": True}
          for slug, n, label in PEOPLE_PAGES],
        *[{"path": f"{v}{sr['slug']}/", "template": "series.html", "series": sr,
           "vacancy": read_json(DATA / "vacancy" / vslug(venue) / f"{stay_from(sr['next'])}.json") if sr["next"] else None,
           "title": f"{sr['name']}（{sr['short']}）の会場に近いホテル {venue['name']}周辺で空いている宿",
           "description": (event_lead(sr["next"], event_stats(ctx["hotels"], read_json(DATA / "vacancy" / vslug(venue) / f"{stay_from(sr['next'])}.json"), None, None), stay_from(sr["next"]))
                           + f"次の{sr['name']}（{sr['next']['name']}）は{period(sr['next'])}に{venue['name']}で開かれます。" if sr["next"]
                           else f"{sr['name']}は{venue['name']}で開かれるイベントです。")
                          + "会場に近いホテルの空室と1人あたりの料金を、人数を選ぶだけで確かめられます。",
           "hero": {"file": hero_name(f"{sr['short']}の会場に近いホテル"), "title": sr["name"], "photo": sr.get("hero_photo") or venue.get("hero_photos", {}).get("venue"),
                    "sub": (f"次回 {period(sr['next'])}　{venue['name']}" if sr["next"] else venue["name"]),
                    "tiles": hero_tiles(event_stats(ctx["hotels"], read_json(DATA / "vacancy" / vslug(venue) / f"{stay_from(sr['next'])}.json"), None, None)
                                        if sr["next"] else None, ctx["hotels"], ctx["near_hotels"]),
                    "alt": f"{sr['name']}の会場に近いホテルの空き具合"},
           "breadcrumbs": [home, hub, {"name": f"{sr['short']}の宿", "path": f"{v}{sr['slug']}/"}],
           "float_cta": {"href": "#hotels", "label": "空いている近い宿を見る"}}
          for sr in ctx["series"]],
        {"path": v + "calendar/", "template": "calendar.html",
         "title": f"{vtitle(venue)}近くのホテル料金カレンダー 高い日と空いている日",
         "h1": f"{venue['name']}近くのホテル料金カレンダー",
         "description": (calendar_summary(venue, ctx["nights"]) or f"{venue['name']}の近くの宿の料金を、イベントのある夜ごとにイベントのない日と比べました。")
                        + "毎朝の空室と料金から、夜ごとの料金の上がり方と歩いて行ける宿の空きをカレンダーで見られます。",
         "breadcrumbs": [home, hub, {"name": "料金カレンダー", "path": v + "calendar/"}], "float_cta": {"href": v + "#search", "label": "日付と人数で空室を探す"}},
        {"path": v + "events/", "template": "events.html",
         "title": events_title(venue, ctx["events"]),
         "h1": f"{venue['name']}の開催予定イベント一覧",
         "description": events_desc(venue, ctx["events"]),
         "breadcrumbs": [home, hub, {"name": "開催予定イベント", "path": v + "events/"}], "float_cta": cta},
    ]
    for rp in venue.get("route_pages", []):  # 持ち主が歩いて撮った写真で作る駅からの道順（11/15〜、マイドームおおさか）
        pages.append({"path": f"{v}{rp['slug']}/", "template": rp["template"], "title": rp["title"],
                      "description": rp["description"], "has_map": True,
                      "breadcrumbs": [home, hub, {"name": rp["name"], "path": f"{v}{rp['slug']}/"}], "float_cta": cta})
    if venue.get("guides"):
        pages += [
        {"path": v + "yurikamome/", "template": "yurikamome.html",
         "title": "ゆりかもめ東京ビッグサイト駅から会場までの道順",
         "description": "ゆりかもめの東京ビッグサイト駅から会場までは徒歩約3分です。改札を出てから会議棟の前に着くまでと、東展示棟・西展示棟・南展示棟への進み方を順番に案内します。",
         "breadcrumbs": [home, hub, {"name": "ゆりかもめからの道順", "path": v + "yurikamome/"}], "float_cta": cta},
        {"path": v + "rinkai/", "template": "rinkai.html",
         "title": "りんかい線国際展示場駅から東京ビッグサイトまでの道順",
         "description": "りんかい線の国際展示場駅から東京ビッグサイトまでは徒歩約7分です。改札は1か所で、駅を出て右へ進み、ワシントンホテルの前を通って会場の正面へ出ます。",
         "breadcrumbs": [home, hub, {"name": "りんかい線からの道順", "path": v + "rinkai/"}], "float_cta": cta},
        {"path": v + "halls/", "template": "halls.html",
         "title": "東京ビッグサイトの東展示棟と西展示棟と南展示棟の違い",
         "description": "東京ビッグサイトには東・西・南の3つの展示棟と会議棟があります。ホールの番号、広さ、駅からの近さの違いと、イベントの棟に合わせた宿の選び方をまとめました。",
         "breadcrumbs": [home, hub, {"name": "展示棟の違い", "path": v + "halls/"}], "float_cta": cta},
        {"path": v + "area/", "template": "area.html",
         "title": "東京ビッグサイトに行くなら泊まるエリアは有明か豊洲か台場か",
         "description": "東京ビッグサイトに泊まりで行くなら、朝ゆっくりできるのは歩いて行ける有明、選択肢が多いのは豊洲、観光も楽しむなら台場です。りんかい線や新橋も含めて比べました。",
         "breadcrumbs": [home, hub, {"name": "泊まるエリアの選び方", "path": v + "area/"}], "float_cta": cta},
        {"path": v + "access/", "template": "access.html",
         "title": "東京駅や新宿駅や羽田空港から東京ビッグサイトへの行き方",
         "description": "東京ビッグサイトへは新橋駅からゆりかもめ、大崎駅や新宿駅からりんかい線で乗り換えなしで行けます。東京駅や品川駅、羽田空港や成田空港からの行き方と時間の目安をまとめました。",
         "breadcrumbs": [home, hub, {"name": "主な駅と空港からの行き方", "path": v + "access/"}], "float_cta": cta},
        {"path": v + "exhibitor/", "template": "exhibitor.html",
         "title": "東京ビッグサイトの展示会に出展するときの宿の選び方",
         "description": "東京ビッグサイトの展示会に出展するなら、宿は会場まで歩ける有明がいちばん楽です。前日入りの押さえ方や荷物の預け方、近くが取れなかったときの探し方をまとめました。",
         "breadcrumbs": [home, hub, {"name": "出展者の宿の選び方", "path": v + "exhibitor/"}], "float_cta": cta},
        ]
    for e in ctx["all_events"]:
        path = f"{v}{e['slug']}/"
        # 終わった回はページを作らず、まとめページ（なければ会場のイベント一覧）へ転送する
        if e["end"] < TODAY.isoformat():
            REDIRECTS.append((path, f"{v}{e['series']}/" if e.get("series") else f"{v}events/"))
            continue
        concurrent = [o for o in ctx["all_events"] if o is not e and o["start"] <= e["end"] and o["end"] >= e["start"]]
        days = (date.fromisoformat(e["end"]) - date.fromisoformat(e["start"])).days + 1
        sd = stay_from(e)
        vac = read_json(DATA / "vacancy" / vslug(venue) / f"{sd}.json") if e["end"] >= TODAY.isoformat() else None
        text = read_json(DATA / "texts" / venue["slug"] / f"{e['slug']}.json")
        hist = read_json(DATA / "vacancy_history" / vslug(venue) / f"{sd}.json")
        # 比べる相手は、同じ曜日の種類（金土の夜は週末、それ以外は平日）でイベントのない日
        kind = "weekend" if date.fromisoformat(sd).weekday() in (4, 5) else "weekday"
        base_date = (read_json(DATA / "baseline" / f"{vslug(venue)}.json", {}) or {}).get(kind)
        base_vac = read_json(DATA / "vacancy" / vslug(venue) / f"{base_date}.json") if base_date else None
        st = event_stats(ctx["hotels"], vac, base_vac, hist) if vac else None
        g = genre(e, venue)
        common = {"event": e, "vacancy": vac, "text": text, "concurrent": concurrent[:12], "days": days, "credit_events": True,
                  "history": hist, "base_vacancy": base_vac, "base_kind": kind, "stay_date": sd,
                  "hero": {"file": hero_name(f"{e['name']}の会場に近いホテル"), "title": e["name"], "photo": next((s.get("hero_photo") for s in ctx["series"] if s["slug"] == e.get("series") and s.get("hero_photo")), None) or venue.get("hero_photos", {}).get("event"),
                           "sub": (f"{run_labels(e)[0]}ほか全{len(e['runs'])}日程　{venue['name']}" if len(e.get("runs") or []) > 1
                                   else f"{period(e)}　{venue['name']}"), "tiles": hero_tiles(st, ctx["hotels"], ctx["near_hotels"]),
                           "alt": f"{e['name']}の会場に近いホテルの空き具合"}}
        pages.append(dict(common, **{
            "path": path, "template": "event.html", "noindex": bool(e.get("noindex")), "has_map": True,
            "genre": g,
            "title": f"{etitle(e['name'])}の会場に近いホテル {venue['name']}周辺で{g['tail']}【{short_period(e)}】",
            "h1": f"{e['name']}の会場に近いホテル {venue['name']}周辺で{g['tail']}",
            "description": event_lead(e, st, sd) + (f"{e['name']}（{period(e)} {venue['name']}）の会場に近いホテルを、"
                            + (g["desc"] if g.get("desc") else "設営や前泊のある前日の夜から会期中の夜まで、空室と1人1室の料金で選べます。出張で何泊かするときの宿の取り方もまとめています。" if g["key"] == "trade" else
                               "前日の夜の空室と1人あたりの料金で選べます。前日入りして朝ゆっくり会場に着ける宿をまとめています。" if g["key"] == "academic" else
                               "試合の後に歩いて戻れる距離と、2人で1室にしたときの1人あたりの料金で選べます。" if g["key"] == "sports" else
                               "朝いちばんに会場へ着ける距離と、宿を出る時刻の目安で選べます。開催日の空室も見られます。" if g["key"] == "pop" else
                               "終演後に歩いて帰れる距離と、開催日の空室と1人あたりの料金で選べます。人数を選ぶだけで泊まれる宿がわかります。" if g["key"] == "live" else
                               "開催日の空室と1人あたりの料金で選べます。人数を選ぶだけで泊まれる宿がわかり、日付を変えて空室を探すこともできます。")),
            "breadcrumbs": [home, hub, {"name": "開催予定イベント", "path": v + "events/"}, {"name": e["name"], "path": path}],
            "float_cta": {"href": "#hotels", "label": "空いている近い宿を見る"},
        }))
    return pages


# ---- 大学入学共通テストの試験場（11/24〜） ------------------------------------
# 試験場は大学のキャンパスなので、イベント会場とは別のまとまりにする（/kyotsu-test/試験場/）。
# URLは毎年同じにして、日程と空室だけを差し替える。
KYOTSU = read_json(ROOT / "config" / "kyotsu_test.json", {}) or {}
EXAM_COLORS = {"key": "exam", "label": "大学入学共通テスト", "color": "#1F4E8C", "soft": "#E9F0F9",
               "lead": "試験の前の夜に泊まって朝は歩いて試験場へ行けるよう、試験場から近い順に、試験の前の夜と1日目の夜の空室と1人1室の料金を並べています。"}
EXAM_WORDS = (("イベントのない", "ふだんの"), ("イベントによる値上がり", "試験による値上がり"), ("イベントの影響", "試験の影響"))


def exam_event():
    return {"name": KYOTSU.get("name", ""), "start": KYOTSU["dates"][0], "end": KYOTSU["dates"][-1], "slug": "kyotsu-test"} if KYOTSU else None


def exam_path(exam):
    return f"/kyotsu-test/{exam['path']}/"


def exam_context(exam):
    hotels = load_hotels(exam)
    e = exam_event()
    vdir = DATA / "vacancy" / exam["slug"]
    base_date = (read_json(DATA / "baseline" / f"{exam['slug']}.json", {}) or {}).get("weekend")
    base_vac = read_json(vdir / f"{base_date}.json") if base_date else None
    per = []
    for d, _, label in stay_nights(e, exam):
        vac = read_json(vdir / f"{d}.json")
        hist = read_json(DATA / "vacancy_history" / exam["slug"] / f"{d}.json")
        per.append({"date": d, "label": label, "vacancy": vac, "st": event_stats(hotels, vac, base_vac, hist) if vac else None})
    # 受験生向けのプランがある宿（夜ごと。1人で泊まるプラン）
    plans = []
    byno = {h["hotelNo"]: h for h in hotels}
    for n in per:
        for no, o in ((n["vacancy"] or {}).get("by_people", {}).get("1") or {}).items():
            if o.get("exam_plan") and no in byno:
                plans.append({"h": byno[no], "date": n["date"], "label": n["label"], **o["exam_plan"]})
    plans.sort(key=lambda p: (p["date"], p["h"]["distance_m"]))
    # 試験の前の夜と1日目の夜の両方に1人で泊まれる宿（荷物を置いたまま2泊できる）
    opens = [set(((n["vacancy"] or {}).get("by_people", {}).get("1") or {})) for n in per]
    both = [h for h in hotels if opens and all(h["hotelNo"] in o for o in opens)] if len(per) > 1 else []
    return {"venue": exam, "hotels": hotels, "near_hotels": [h for h in hotels if h["distance_m"] <= 1000], "event": e,
            "nights_info": per, "exam_plans": plans, "both_nights": both, "base_vacancy": base_vac, "base_date": base_date,
            "series": [], "public_events": [], "trade_events": [], "events": [], "restaurants": {}, "lunch": [], "shots": {},
            "saturday": None, "sat_vacancy": None, "nights": {}}


def exam_pages(exam, ctx, kyotsu_hub_path="/kyotsu-test/"):
    path = exam_path(exam)
    first = ctx["nights_info"][0] if ctx["nights_info"] else None
    st = first["st"] if first else None
    sd = first["date"] if first else KYOTSU["dates"][0]
    days = "・".join(f"{int(d[5:7])}/{int(d[8:10])}" for d in KYOTSU["dates"])
    n_open = st["one"]["open"] if st else None
    title = (f"{exam['name']}に近いホテル 共通テストの前の夜{md(sd)}に泊まれる宿{n_open}軒【{KYOTSU['year']}年{days}】" if n_open
             else f"{exam['name']}に近いホテル 共通テストの前の夜に泊まる宿【{KYOTSU['year']}年{days}】")
    return [{
        "path": path, "template": "exam.html", "has_map": True, "place_word": "試験場", "replace_words": EXAM_WORDS,
        "genre": EXAM_COLORS, "exam": exam, "kyotsu": KYOTSU, "stay_date": sd, "st": st,
        "title": title,
        "h1": f"{exam['name']}に近いホテル 共通テストの前の夜に泊まる宿",
        "description": event_lead(ctx["event"], st, sd)
                       + f"{KYOTSU['name']}（{KYOTSU['year']}年{days}）の{exam['name']}に近いホテルを、試験の前の夜と1日目の夜の空室と、試験場まで歩く時間で選べます。",
        "breadcrumbs": [{"name": "トップ", "path": "/"}, {"name": "共通テストの試験場に近いホテル", "path": kyotsu_hub_path},
                        {"name": exam["name"], "path": path}],
        "hero": {"file": hero_name(f"{exam['name']}に近いホテル"), "title": exam["name"], "lead": "に近いホテル", "photo": exam.get("photo"),
                 "sub": f"{KYOTSU['name']}　{period(ctx['event'])}",
                 "tiles": [tuple(x.replace("イベントのない日の", "ふだんの金曜の") if isinstance(x, str) else x for x in t)
                           for t in hero_tiles(st, ctx["hotels"], ctx["near_hotels"])
                           if not (st and not st["near_total"] and t[0] == "歩いて行ける宿の空き")]
                          + ([("いちばん安い宿", f"{st['one']['min']:,}", "円")] if st and not st["near_total"] and st.get("ratio") and st["one"].get("min") else []),
                 "alt": f"{exam['name']}に近いホテルの空き具合"},
        "float_cta": {"href": "#hotels", "label": "空いている近い宿を見る"},
    }]


def kyotsu_hub(all_exams, ctxs):
    return {"path": "/kyotsu-test/", "template": "kyotsu.html", "place_word": "試験場", "replace_words": EXAM_WORDS,
            "genre": EXAM_COLORS, "exams": all_exams, "exam_ctx": ctxs, "kyotsu": KYOTSU, "first_night": exam_nights()[0].isoformat(),
            "title": f"共通テストの試験場に近いホテル {KYOTSU['year']}年1月の試験の前の夜に泊まる宿{len(all_exams)}か所",
            "description": f"{KYOTSU['name']}（{KYOTSU['year']}年{period(exam_event())}）の試験場ごとに、試験の前の夜に泊まれる近いホテルの空室と料金をまとめました。毎朝、楽天トラベルの空室を調べ直しています。",
            "breadcrumbs": [{"name": "トップ", "path": "/"}, {"name": "共通テストの試験場に近いホテル", "path": "/kyotsu-test/"}]}


def common_pages():
    home = {"name": "トップ", "path": "/"}
    return [
        {"path": "/", "template": "home.html", "is_home": True,
         "title": "ちか宿 イベント会場に近いホテルが見つかる", "h1": "イベント会場に近いホテルが見つかる",
         "description": "東京ビッグサイト、東京ドーム、日本武道館、幕張メッセ、インテックス大阪など首都圏と大阪・名古屋の大型イベント会場に近いホテルを、会場からの距離と開催日の空室で探せます。展示会、ライブ、同人誌即売会、スポーツのイベントごとに宿をまとめています。",
         "breadcrumbs": []},
        {"path": "/my/", "template": "my.html", "no_toc": True, "no_sitemap": True, "title": "行くイベント",
         "description": "行くイベントを登録しておくと、その夜に会場の近くで空いている宿の数と料金を毎朝の最新で見られます。ホーム画面に追加すればアプリのように開けます。",
         "breadcrumbs": [home, {"name": "行くイベント", "path": "/my/"}]},
        {"path": "/about/", "template": "about.html", "no_toc": True, "title": "運営者情報",
         "description": "ちか宿の運営者情報と、サイトに載せている情報の集め方についてです。",
         "breadcrumbs": [home, {"name": "運営者情報", "path": "/about/"}]},
        {"path": "/contact/", "template": "contact.html", "no_toc": True, "title": "お問い合わせ",
         "description": "ちか宿へのお問い合わせ方法です。掲載内容の誤りのご指摘や、会場周辺の情報提供も受け付けています。",
         "breadcrumbs": [home, {"name": "お問い合わせ", "path": "/contact/"}]},
        {"path": "/privacy/", "template": "privacy.html", "no_toc": True, "title": "プライバシーポリシー",
         "description": "ちか宿のプライバシーポリシーです。アクセス解析ツールや広告の取り扱いについて説明しています。",
         "breadcrumbs": [home, {"name": "プライバシーポリシー", "path": "/privacy/"}]},
    ]


def css_version():
    import hashlib
    return hashlib.md5((ROOT / "static" / "style.css").read_bytes()).hexdigest()[:8]


def main():
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    helpers = {"night_rows": night_rows, "run_rows": run_rows, "run_labels": run_labels, "fill_pace": fill_pace, "pair_saving": pair_saving, "entrance_for": entrance_for, "hotels_from_entrance": hotels_from_entrance, "lunch_split": lunch_split, "far_links": far_links, "group_title": group_title, "bus_rows": bus_rows, "price_cond": price_cond, "stay_nights": stay_nights, "stay_from": stay_from, "cheap_picks": cheap_picks, "cheap_max_km": CHEAP_MAX_KM, "cheap_cards": cheap_cards, "is_trade": is_trade, "genre": genre, "genre_photo": genre_photo, "photo": photo, "hotel_table": hotel_table, "hotel_cards": hotel_cards, "best_cards": best_cards,
               "compare_table": compare_table, "hotel_map": hotel_map, "people_tabs": people_tabs,
               "with_offers": with_offers, "cheapest_night": cheapest_night, "book_pair": lambda h, v=None: Markup(book_pair(h, v)), "stay_advice": stay_advice, "find_box": find_box, "price_calendar": price_calendar, "calendar_summary": calendar_summary, "price_label": price_label, "price_of": price_of, "event_stats": event_stats, "best_picks": best_picks, "depart_table": depart_table,
               "open_time": open_time, "audience_label": audience_label,
               "event_table": event_table, "restaurant_table": restaurant_table, "dist_label": dist_label,
               "walk_min": walk_min, "yen": yen, "quick_cards": quick_cards, "people_switch": people_switch,
               "search_box": search_box, "chika": chika, "multi_event_table": multi_event_table, "by_month": by_month, "today_iso": TODAY.isoformat(), "top_search": top_search, "PEOPLE_PAGES": PEOPLE_PAGES, "banner": banner, "rec_box": rec_box, "stay_table": stay_table, "stay_points": stay_points, "food_map": food_map, "rank_tabs": rank_tabs, "station_table": station_table, "km": km, "more_buttons": more_buttons, "route_map": route_map, "book_url": book_url, "stars": stars, "chips": chips, "jdate": jdate, "period": period, "buildings": buildings,
               "site": SITE, "today": TODAY.isoformat(), "css_v": css_version()}
    all_venues = [v for v in venues() if v.get("publish", True)]
    main_venue = all_venues[0]
    main_ctx = venue_context(main_venue)
    venue_list = [venue_summary(v) for v in all_venues]
    helpers["venue_list"] = venue_list
    helpers["clinic_list"] = clinics()

    jobs = [(p, main_ctx) for p in common_pages()]
    my_events = {}
    hot_nights = []  # トップの「料金が上がっている夜」（11/22〜）
    find_index = {"v": [], "e": []}  # トップの「イベント名・アーティスト名・会場名で探す」（11/23〜）
    for venue in all_venues:
        ctx = venue_context(venue)
        jobs += [(p, ctx) for p in pages_for(venue, ctx)]
        for n in ctx["nights"].values():
            if n.get("ratio") and n["ratio"] >= 1.5 and n.get("events") and not n.get("is_base"):
                hot_nights.append({**n, "venue": venue})
        find_index["v"].append({"n": venue["name"], "f": venue.get("formal_name", ""), "a": venue.get("area_label", ""), "p": f"/{venue['slug']}/"})
        for e in ctx["events"]:
            if e["end"] >= TODAY.isoformat():
                find_index["e"].append({"n": e["name"], "v": venue["name"], "d": period(e), "s": e["start"], "p": f"/{venue['slug']}/{e['slug']}/"})
        for e in ctx["events"]:
            my_events[f"{venue['slug']}/{e['slug']}"] = {"name": e["name"], "venue": venue["name"], "period": period(e),
                                                       "start": e["start"], "end": e["end"], "path": f"/{venue['slug']}/{e['slug']}/", **(e.get("my") or {})}

    # クリニックの近くの宿（イベントとは別のまとまり）
    all_clinics = clinics()
    clinic_ctxs = {}
    for clinic in all_clinics:
        ctx = venue_context(clinic)
        # 手術の前後に泊まるので、相部屋や共同のシャワーになりやすいカプセルやホステルは外す
        shared = re.compile(r"(?i)カプセル|キャビン|cabin|ドミトリー|ゲストハウス|ホステル|hostel|ネットカフェ|サウナ")
        ctx["hotels"] = [h for h in ctx["hotels"] if not shared.search(h["name"])]
        ctx["near_hotels"] = [h for h in ctx["hotels"] if h["distance_m"] <= 1000]
        clinic_ctxs[clinic["slug"]] = ctx
        jobs += [(p, ctx) for p in clinic_pages(clinic, ctx, all_clinics)]
    # 共通テストの試験場（11/24〜）。試験が終わったら次の年の日程と一覧に差し替えるまで作らない
    all_exams = exams() if exam_event() and exam_event()["end"] >= TODAY.isoformat() else []
    exam_ctxs = {}
    for exam in all_exams:
        ctx = exam_context(exam)
        exam_ctxs[exam["slug"]] = ctx
        for nm in [exam["name"]] + [a["name"] for a in exam.get("also", []) if a["name"] != exam["name"]]:
            find_index["v"].append({"n": nm, "f": f"{exam['university']} 共通テスト", "a": exam["pref"], "p": exam_path(exam)})
        jobs += [(p, ctx) for p in exam_pages(exam, ctx)]
    if all_exams:
        jobs.append((kyotsu_hub(all_exams, exam_ctxs), main_ctx))
    if all_clinics:
        jobs.append((clinic_hub(all_clinics, {k: {"hotels": len(c["hotels"]), "nearest": c["hotels"][0] if c["hotels"] else None}
                                              for k, c in clinic_ctxs.items()}), main_ctx))

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    helpers["home"] = home_data([venue_context(v) for v in all_venues])
    helpers["home"]["kyotsu"] = {"count": len(all_exams), "prefs": list(dict.fromkeys(x["pref"] for x in all_exams)),
                                 "dates": KYOTSU.get("dates", []), "night": exam_nights()[0].isoformat(),
                                 # 県ごとの試験場へ直接のリンク（一覧の下のほうの県がGoogleに読まれていなかったため、12/18〜）
                                 "by_pref": [(pf, [{"name": re.sub(r"の?試験場$", "", x["name"]), "path": exam_path(x)} for x in all_exams if x["pref"] == pf])
                                             for pf in dict.fromkeys(x["pref"] for x in all_exams)]} if all_exams else None
    updated = f"{TODAY.year}年{TODAY.month}月{TODAY.day}日"
    uses_hotpepper = False

    # 3週間以内で、ふだんの1.5倍以上に上がっている夜を、倍率の高い順に（同じイベントは1つだけ）
    soon = (TODAY + timedelta(days=21)).isoformat()
    seen, picks = set(), []
    for n in sorted((n for n in hot_nights if n["date"] <= soon), key=lambda n: -n["ratio"]):
        k = (n["venue"]["slug"], n["events"][0]["slug"])
        if k not in seen:
            seen.add(k)
            picks.append(n)
    helpers["hot_nights"] = picks[:8]
    for page, ctx in jobs:
        page = dict(page)
        raw = env.get_template("pages/" + page["template"]).render(page=page, **ctx, **helpers)
        lead, _, body = raw.partition("<!--body-->")
        if page.get("place_word"):
            # 共通の部品の「会場」を、このページの場所の呼び方に置き換える
            lead, body = (x.replace("会場", page["place_word"]) for x in (lead, body))
        for a, b in page.get("replace_words", ()):
            lead, body = lead.replace(a, b), body.replace(a, b)
        body, toc = add_toc(body)
        page.update(lead=lead, body=body, toc=None if page.get("no_toc") else toc,
                    updated=None if page.get("no_toc") else updated,
                    breadcrumb_ld=breadcrumb_ld(page["breadcrumbs"]) if page["breadcrumbs"] else "",
                    events_credit=ctx["venue"] if page.get("credit_events") or page["template"] == "events.html" else None,
                    hotpepper="hotpepper.jp" in body)
        uses_hotpepper |= page["hotpepper"]
        if page.get("hero"):
            hr = page["hero"]
            if ctx["venue"] and ctx["venue"].get("hub"):
                hr["tiles"] = [tuple(hub_text(x, ctx["venue"]) if isinstance(x, str) else x for x in t) for t in hr["tiles"]]
            make_hero(DIST / HERO_DIR / hr["file"], hr["title"], hr["sub"], hr["tiles"], lead=hr.get("lead", "の会場に近いホテル"),
                      photo=next((d / hr["photo"] for d in (ROOT / "assets" / "photos", IMAGES) if hr.get("photo") and (d / hr["photo"]).exists()), None))
            hr["src"] = f"/{HERO_DIR}/{hr['file']}"
        side = {"venue": ctx["venue"], "events": (ctx["public_events"] + ctx["trade_events"])[:6], "people": PEOPLE_PAGES,
                "series": ctx["series"], "venues": venue_list}
        if page.get("clinic") or page.get("clinics") or page.get("exam") or page.get("exams"):
            side = dict(side, venue=None, events=[], people=[], series=[], home=True)
        if page.get("is_home"):
            side = dict(side, events=helpers["home"]["soon"][:6], people=[], home=True)
        html = env.get_template("base.html").render(page=page, has_hotels=bool(ctx["hotels"]), side=side, **helpers)
        out = DIST / page["path"].lstrip("/") / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(nofollow_external(hub_text(html, ctx["venue"]) if not (page.get("clinic") or page.get("clinics")) else html), encoding="utf-8")

    side = {"venue": main_ctx["venue"], "events": (main_ctx["public_events"] + main_ctx["trade_events"])[:6], "people": PEOPLE_PAGES,
            "series": main_ctx["series"], "venues": venue_list}
    nf = {"path": "/404.html", "title": "ページが見つかりません", "description": "", "breadcrumbs": [],
          "lead": '<p>お探しのページは移動したか、開催が終わって削除された可能性があります。</p>',
          "body": '<p><a class="btn btn-primary" href="/">トップへ戻る</a></p>'}
    (DIST / "404.html").write_text(env.get_template("base.html").render(page=nf, has_hotels=False, side=side, **helpers),
                                   encoding="utf-8")
    shutil.copy(ROOT / "static" / "style.css", DIST / "style.css")
    for extra in sorted((ROOT / "static").iterdir()):
        if extra.is_file() and extra.name != "style.css":
            shutil.copy(extra, DIST / extra.name)  # Search Consoleの確認ファイルなど
    if IMAGES.exists():
        shutil.copytree(IMAGES, DIST / "images", dirs_exist_ok=True)
    # 公式サイトの画面の画像
    for d in (DATA / "shots").glob("*/"):
        shutil.copytree(d, DIST / "images" / "shots", dirs_exist_ok=True)
    # 空室検索（PHP）が使う宿の一覧
    shutil.copytree(ROOT / "static" / "api", DIST / "api")
    # 「行くイベント」（/my/）が読む、イベントごとのその夜の空きと料金（毎朝の更新で作り直す）
    find_index["e"].sort(key=lambda x: x["s"])
    (DIST / "api" / "find-index.json").write_text(json.dumps(find_index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (DIST / "api" / "my-events.json").write_text(json.dumps({"checked": TODAY.isoformat(), "events": my_events}, ensure_ascii=False), encoding="utf-8")
    for venue in all_venues + all_clinics + all_exams:
        ctx = clinic_ctxs.get(venue["slug"]) or exam_ctxs.get(venue["slug"]) or venue_context(venue)
        (DIST / "api" / f"hotels-{venue['slug']}.json").write_text(json.dumps({
            "lat": venue["lat"], "lng": venue["lng"], "radius": venue.get("search_radius_km", 3.0), "moshimo": SITE.get("moshimo"),
            "hotels": [{"hotelNo": h["hotelNo"], "name": h["name"], "jk": jalan_kw(h["name"]), "walk": walk_min(h["distance_m"]),
                        "distance": dist_label(h["distance_m"]), "image": h.get("image", ""),
                        "rate": h.get("review_avg"), "bath": bool(h.get("daiyoku") or h.get("onsen"))} for h in ctx["hotels"]],
        }, ensure_ascii=False), encoding="utf-8")

    # サイトマップに載せるのは、会場・まとめ・案内のページと、開催45日以内のイベント。
    # ドーム・アリーナ・ホールなどライブの会場（kind が arena）のイベントは150日以内。
    # 人気のツアーは公演の4か月前ごろに宿が予約されるため（11/6、予約の入ったページのログから分かった）。
    # 遠い回のページも作って内部リンクでたどれるが、検索エンジンに先に見てほしいのは予約が始まる回なので絞る。
    def in_sitemap(p, ctx):
        if p.get("noindex") or p.get("no_sitemap"):
            return False
        ev = p.get("event")
        if not ev:
            return True
        arena = (ctx.get("venue") or {}).get("kind") == "arena"
        return (date.fromisoformat(ev["start"]) - TODAY).days <= (150 if arena else 45)
    urls = "".join(f"<url><loc>{SITE['base_url']}{quote(p['path'])}</loc><lastmod>{TODAY.isoformat()}</lastmod></url>" for p, ctx in jobs if in_sitemap(p, ctx))
    # 終わったイベントの転送先を .htaccess に足す
    ht = DIST / ".htaccess"
    rules = "".join(f'Redirect 301 "{src}" "{dst}"\n' for src, dst in sorted(set(REDIRECTS)))
    ht.write_text((ht.read_text(encoding="utf-8") if ht.exists() else "")
                  + "\n# 終わったイベントのページは、まとめページか会場のイベント一覧へ\n" + rules, encoding="utf-8")
    (DIST / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', encoding="utf-8")
    write_feed([p for p, _ in jobs if p.get("event") and not p.get("noindex")])
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE['base_url']}/sitemap.xml\n", encoding="utf-8")
    print(f"{len(jobs)}ページを書き出しました")


def write_feed(pages, limit=100):
    """新しく載せたイベントのページを新しい順に並べたRSS。Search Consoleにサイトマップとしても登録できる。"""
    from email.utils import format_datetime
    from datetime import datetime, timezone
    jst = timezone(timedelta(hours=9))
    pages = sorted(pages, key=lambda p: (p["event"].get("first_seen") or "", p["event"]["start"]), reverse=True)[:limit]
    items = []
    for p in pages:
        e = p["event"]
        seen = datetime.fromisoformat((e.get("first_seen") or TODAY.isoformat()) + "T06:00:00").replace(tzinfo=jst)
        link = f"{SITE['base_url']}{quote(p['path'])}"
        items.append(f"<item><title>{escape(p['title'])}</title><link>{link}</link><guid isPermaLink=\"true\">{link}</guid>"
                     f"<pubDate>{format_datetime(seen)}</pubDate><description>{escape(p['description'])}</description></item>")
    now = format_datetime(datetime.now(jst).replace(microsecond=0))
    (DIST / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{escape(SITE.get('name', 'ちか宿'))} 新しく載せたイベント</title><link>{SITE['base_url']}/</link>"
        f'<atom:link href="{SITE["base_url"]}/feed.xml" rel="self" type="application/rss+xml"/>'
        "<description>イベント会場に近いホテルのページを、新しく載せた順にお知らせします。</description>"
        f"<language>ja</language><lastBuildDate>{now}</lastBuildDate>{''.join(items)}</channel></rss>", encoding="utf-8")


if __name__ == "__main__":
    main()
