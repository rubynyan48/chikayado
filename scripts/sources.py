"""東京ビッグサイト以外の会場の、公式サイトのスケジュールを読み取る。

会場ごとにページの作りが違うので、読み取り方を1つずつ書いている。
どれも「name, start, end, hall, hours, audience, fee, content, organizer, url」を持つ辞書のリストを返す。
"""
import re
import time
import unicodedata
from datetime import date, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def clean(text):
    s = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"\s+", " ", s).strip()


def get_html(url):
    time.sleep(1.5)  # 相手のサイトに負担をかけないよう間をあける
    res = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "ja"}, timeout=40)
    res.raise_for_status()
    if res.encoding in (None, "ISO-8859-1"):
        res.encoding = res.apparent_encoding
    return BeautifulSoup(res.text, "html.parser")


def months_ahead(n, today=None):
    """今月からn か月分の (年, 月)。"""
    today = today or date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def guess_year(month, today=None):
    """年が書かれていない日付の年を決める。今より3か月以上前の月なら来年とみなす。"""
    today = today or date.today()
    return today.year + 1 if month < today.month - 3 else today.year


def event(name, start, end=None, **kw):
    e = {"name": clean(name), "start": start, "end": end or start, "hall": "", "hours": "", "audience": "一般",
         "fee": "", "content": "", "organizer": "", "url": ""}
    e.update({k: clean(v) if isinstance(v, str) else v for k, v in kw.items() if v})
    return e


def join_days(items):
    """1日ずつ並んだ同じ名前の公演を、続いている日ごとに1つのイベントにまとめる。"""
    items = sorted(items, key=lambda x: (x["name"], x["start"]))
    out = []
    for it in items:
        last = out[-1] if out else None
        if last and last["name"] == it["name"] and \
                date.fromisoformat(it["start"]) - date.fromisoformat(last["end"]) <= timedelta(days=1):
            last["end"] = max(last["end"], it["end"])
            for k in ("hours",):
                if it.get(k) and it[k] not in last.get(k, ""):
                    last[k] = (last[k] + " " + it[k]).strip()
            continue
        out.append(dict(it))
    return sorted(out, key=lambda x: x["start"])


def title_with_artist(artist, title):
    artist, title = clean(artist), clean(title)
    if "備考" in title:
        title = ""
    if not title:
        return artist
    if not artist or artist.lower() in title.lower() or len(artist) > 40 or "備考" in artist:
        return title
    return f"{artist} {title}"


# ---- 東京ドーム -------------------------------------------------------------
SKIP_DOME = re.compile(r"TOKYO DOME TOUR|ドームツアー")


def tokyo_dome(venue):
    items = []
    for y, m in months_ahead(5):
        soup = get_html(f"https://www.tokyo-dome.co.jp/dome/event?date={y}-{m:02d}")
        for li in soup.select("li.m-link-event__item"):
            dt = li.select_one(".m-link-event__dateText")
            md = re.search(r"(\d{1,2})月(\d{1,2})日", dt.get_text() if dt else "")
            if not md:
                continue
            d = date(guess_year(int(md.group(1))), int(md.group(1)), int(md.group(2))).isoformat()
            for c in li.select(".m-link-event__contentItem"):
                cat = clean(c.select_one(".m-badge").get_text()) if c.select_one(".m-badge") else ""
                t = c.select_one(".m-link-event__titleText")
                if not t:
                    continue
                name = clean(t.get_text())
                # 野球の公式戦は地元のファンが中心なので載せない
                if cat == "野球" or SKIP_DOME.search(name):
                    continue
                a = c.select_one("a.m-link-event__title")
                tm = c.select_one(".m-link-event__time")
                contact = c.select_one(".m-widget-accordionBox__content")
                items.append(event(name, d, hours=tm.get_text() if tm else "", content=cat,
                                   url=a["href"] if a and a.get("href", "").startswith("http") else "",
                                   organizer=contact.get_text(" ") if contact else ""))
    return join_days(items)


# ---- 有明アリーナ ------------------------------------------------------------
def ariake_arena(venue):
    items = []
    for tab in ("", "next/", "two/", "three/", "last/"):
        soup = get_html(f"https://ariake-arena.tokyo/event/{tab}")
        for li in soup.select("ul.event_detail_list > li"):
            days = [clean(s.get_text()) for s in li.select(".event_day span") if clean(s.get_text())]
            dates = []
            for s in days:
                md = re.match(r"(\d{1,2})\.(\d{1,2})", s)
                if md:
                    mo, d = int(md.group(1)), int(md.group(2))
                    dates.append(date(guess_year(mo), mo, d).isoformat())
            if not dates:
                continue
            artist = li.select_one(".event_name").get_text() if li.select_one(".event_name") else ""
            sub = li.select_one(".sub_title").get_text() if li.select_one(".sub_title") else ""
            info = {}
            for tr in li.select("table.detail_table tr"):
                th, td = tr.find("th"), tr.find("td")
                if th and td:
                    info[clean(th.get_text())] = td
            url = ""
            if "公式サイト" in info and info["公式サイト"].find("a"):
                url = info["公式サイト"].find("a").get("href", "")
            items.append(event(title_with_artist(artist, sub), min(dates), max(dates), hall="メインアリーナ",
                               hours=info["公演時間"].get_text(" ") if "公演時間" in info else "",
                               fee=info["料金"].get_text(" ") if "料金" in info else "",
                               organizer=info["お問合せ先"].get_text(" ") if "お問合せ先" in info else "",
                               url=url if url.startswith("http") else ""))
    # 同じ公演が2つのタブに出ることがあるので重ねない
    seen, out = set(), []
    for e in sorted(items, key=lambda x: x["start"]):
        k = (e["name"], e["start"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


# ---- 東京ガーデンシアター ----------------------------------------------------
def garden_theater(venue):
    base = "https://www.shopping-sumitomo-rd.com/tokyo_garden_theater/schedule/"
    items = []
    for y, m in months_ahead(6):
        soup = get_html(f"{base}?date={y}-{m:02d}")
        for li in soup.select("ul.list_schedule > li"):
            dates = []
            for ymd in li.select(".ymd"):
                mo, d = ymd.select_one(".m"), ymd.select_one(".d")
                if mo and d and mo.get_text().strip().isdigit() and d.get_text().strip().isdigit():
                    mo_i = int(mo.get_text())
                    # 年をまたぐ公演（12月の一覧に1月の日付など）に合わせて年を直す
                    yy = y + 1 if mo_i < m - 6 else y - 1 if mo_i > m + 6 else y
                    dates.append(date(yy, mo_i, int(d.get_text())).isoformat())
            if not dates:
                continue
            if re.fullmatch(r"(?i)private|非公開", clean(li.select_one(".title").get_text() if li.select_one(".title") else "")):
                continue  # 貸切の非公開イベント
            player = li.select_one(".player").get_text() if li.select_one(".player") else ""
            title = li.select_one(".title").get_text() if li.select_one(".title") else ""
            tag = li.select_one(".tag").get_text() if li.select_one(".tag") else ""
            a = li.find("a")
            name = title_with_artist(player, title)
            if re.fullmatch(r"(?i)private|非公開|貸切", name):
                continue
            items.append(event(name, min(dates), max(dates), content=tag,
                               url=a["href"] if a and a.get("href") else ""))
    seen, out = set(), []
    for e in sorted(items, key=lambda x: x["start"]):
        k = (e["name"], e["start"])
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out


# ---- 国立代々木競技場 --------------------------------------------------------
def yoyogi(venue):
    items = []
    for tab, hall in ((59, "第一体育館"), (60, "第二体育館")):
        soup = get_html(f"https://www.jpnsport.go.jp/yoyogi/event/tabid/{tab}/Default.aspx")
        for tr in soup.select("table.event-calendar tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            md = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", tds[0].get_text())
            a = tds[1].find("a")
            if not md or not a:
                continue
            d = date(*map(int, md.groups())).isoformat()
            name = clean(a.get_text(" "))
            # 会員限定公演の注記は名前から外す
            name = re.sub(r"\s*\[[^\]]*\]\s*ファンクラブ会員限定公演$", "", name)
            items.append(event(name, d, hall=hall))
    return join_days(items)


# ---- NHKホール ---------------------------------------------------------------
def nhk_hall(venue):
    soup = get_html("https://www.nhk-fdn.or.jp/nhk_hall/event.html")
    items = []
    for box in soup.select("div.eventBox"):
        img = box.find("img", alt=re.compile(r"\d{4}年\d{1,2}月"))
        if not img:
            continue
        y, m = map(int, re.match(r"(\d{4})年(\d{1,2})月", img["alt"]).groups())
        for t in box.find_all("table"):
            rows = t.find_all("tr")
            if not rows or "日・曜日" in rows[0].get_text():
                continue
            cells = rows[0].find_all(["td", "th"])
            if len(cells) < 3:
                continue
            text = t.get_text(" ", strip=True)
            if "関係者" in text:
                continue  # 招待客だけの式典や大会
            days = []
            for r in rows:
                c = r.find(["td", "th"])
                md = re.match(r"\s*(\d{1,2})日", c.get_text() if c else "")
                if md:
                    days.append(date(y, m, int(md.group(1))).isoformat())
            if not days:
                continue
            name = clean(cells[1].get_text(" "))
            # 今月と来月の表は「開場・開演・終演」、それより先は「開演」だけ
            if len(cells) >= 6:
                hours = f"開場 {clean(cells[2].get_text(' '))} 開演 {clean(cells[3].get_text(' '))}"
            else:
                hours = f"開演 {clean(cells[2].get_text(' '))}"
            if max(days) < date.today().isoformat():
                continue
            items.append(event(name, min(days), max(days), hours=hours, content="整理券が必要な公開番組" if "整理券" in text else ""))
    return items


# ---- 国立競技場（MUFGスタジアム） -------------------------------------------
def national_stadium(venue):
    base = "https://jns-e.com/calendar/"
    pages = [base] + [f"{base}page/{y}{m:02d}/" for y, m in months_ahead(8)[1:]]
    items, seen = [], set()
    for url in pages:
        soup = get_html(url)
        for a in soup.find_all("a", href=re.compile(r"^/calendar/\d{8}-\d+/")):
            if a["href"] in seen:
                continue
            seen.add(a["href"])
            t = a.select_one(".p-schedule-calendar-list__title")
            if not t:
                continue
            cat = a.select_one(".p-schedule-calendar-list__category-label")
            meta = {}
            for row in a.select(".p-schedule-calendar-list__meta-row"):
                k, v = row.find("dt"), row.find("dd")
                if k and v:
                    meta[clean(k.get_text())] = v.get_text(" ", strip=True)
            dates = [date(int(y), int(mo), int(d)).isoformat()
                     for y, mo, d in re.findall(r"(\d{4})\s*(\d{1,2})/(\d{1,2})", meta.get("日程", ""))]
            if not dates or max(dates) < date.today().isoformat():
                continue
            items.append(event(t.get_text(" "), min(dates), max(dates), hours=meta.get("開始時間", ""),
                               organizer=meta.get("主催者", ""), content=cat.get_text() if cat else "",
                               url="https://jns-e.com" + a["href"]))
    return sorted(items, key=lambda e: e["start"])


# ---- トヨタアリーナ東京 ------------------------------------------------------
# Bリーグ・Dリーグの公式戦は地元のファンが中心なので載せない（チャンピオンシップなどは載せる）
SKIP_TOYOTA = re.compile(r"^(設営日|撤去日|PRIVATE|非公開)$|公演中止|開催中止|B\.LEAGUE 20\d\d-\d\d .+ vs |D\.LEAGUE .*REGULAR SEASON", re.I)


def toyota_arena(venue):
    base = "https://www.toyota-arena-tokyo.jp"
    items = []
    for y, m in months_ahead(6):
        soup = get_html(f"{base}/events/?year={y}&month={m}")
        for li in soup.select("li.bg-gray-f5"):
            spans = [clean(s.get_text()) for s in li.select("div.font-bold span")]
            md = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", spans[0] if spans else "")
            p = li.select_one("p.font-bold")
            if not md or not p:
                continue
            sub = p.find("span")
            artist = clean(sub.get_text()).replace("アーティスト:", "").strip() if sub else ""
            artist = re.sub(r"[、,]\s*(ゲストあり|ほか|他)$", "", artist)
            if sub:
                sub.extract()
            title = clean(p.get_text(" "))
            if SKIP_TOYOTA.search(title):
                continue
            info = li.select("p")[1:] if len(li.select("p")) > 1 else []
            hours, organizer = "", ""
            if info:
                parts = info[0].find_all("span", recursive=False)
                hours = clean(parts[0].get_text(" ")) if parts else ""
                organizer = clean(parts[1].get_text(" ")) if len(parts) > 1 else ""
            a = li.find("a", href=True)
            d = date(*map(int, md.groups())).isoformat()
            # 出演者が多いフェスは名前に入れない
            name = title if len(artist) > 40 else title_with_artist(artist, title)
            items.append(event(name, d, hall={"MAIN ARENA": "メインアリーナ", "SUB ARENA": "サブアリーナ"}.get(spans[1], spans[1]) if len(spans) > 1 else "", hours=hours,
                               organizer=organizer, content="バスケットボール" if re.search(r"B\.LEAGUE|バスケ", title) else "",
                               url=base + a["href"] if a else ""))
    return join_days(items)


# ---- 幕張メッセ --------------------------------------------------------------
def makuhari_messe(venue):
    base = "https://www.m-messe.co.jp"
    found = {}
    for y, m in months_ahead(7):
        for page in range(1, 8):
            soup = get_html(f"{base}/event/?month={y}{m:02d}&page={page}")
            lis = soup.select("li.eventInr")
            new = 0
            for li in lis:
                a = li.find("a", href=True)
                if not a or a["href"] in found:
                    continue
                dates = re.findall(r"(\d{4})\.(\d{2})\.(\d{2})", li.select_one(".date").get_text() if li.select_one(".date") else "")
                if not dates:
                    continue
                dates = [date(*map(int, x)).isoformat() for x in dates]
                if max(dates) < date.today().isoformat():
                    continue
                t = li.select_one(".eventTit")
                tg = li.select_one(".target")
                cat = li.select_one(".category")
                found[a["href"]] = event(t.get_text(" ") if t else "", min(dates), max(dates),
                                         audience=clean(tg.get_text()).replace("対象", "").strip() if tg else "",
                                         content=cat.get_text() if cat else "", url=base + a["href"])
                new += 1
            if not new or not soup.find("a", href=f"javascript:pager({page + 1})"):
                break
    items = []
    for href, e in found.items():
        # 詳しいページから時間、会場のホール、料金、主催者、公式サイトを読む
        try:
            soup = get_html(e["url"])
        except Exception:
            items.append(e)
            continue
        def pick(sel):
            el = soup.select_one(sel)
            return el.get_text(" ") if el else ""
        hall = " ".join(clean(h.get_text(" ")) for h in soup.select("dl.facility .hall"))
        site = soup.select_one("dl.url a[href^=http]")
        e.update(event(e["name"], e["start"], e["end"], hall=hall, hours=pick("dl.time .main"),
                       audience=e["audience"], fee=pick("dl.person .price"), content=e["content"],
                       organizer=pick("dl.organizer dd"), url=site["href"] if site else e["url"]))
        items.append(e)
    return sorted(items, key=lambda x: (x["start"], x["name"]))


# ---- Kアリーナ横浜 -----------------------------------------------------------
def k_arena(venue):
    items = []
    for y, m in months_ahead(7):
        soup = get_html(f"https://k-arena.com/schedule/?y={y}&m={m}")
        for li in soup.select("li.schedule-list-item"):
            md = re.match(r"(\d{4})\.(\d{2})\.(\d{2})", clean(li.select_one(".schedule-list-item__date").get_text()) if li.select_one(".schedule-list-item__date") else "")
            t = li.select_one(".schedule-list-item__title")
            if not md or not t:
                continue
            title = clean(t.get_text())
            if re.search(r"(?i)^private$|公演中止|開催中止|公演延期", title):
                continue
            artist = li.select_one(".schedule-list-item__artist")
            artist = clean(artist.get_text()) if artist else ""
            hours = li.select_one(".schedule-list-item__open-start")
            a = li.find("a", href=re.compile(r"/schedule/\d{8}"))
            name = title if len(artist) > 40 else title_with_artist(artist, title)
            items.append(event(name, date(*map(int, md.groups())).isoformat(), hours=hours.get_text(" ") if hours else "",
                               url=a["href"] if a else ""))
    seen, out = set(), []
    for e in items:
        if (e["name"], e["start"]) not in seen:
            seen.add((e["name"], e["start"]))
            out.append(e)
    return join_days(out)


# ---- 横浜アリーナ -------------------------------------------------------------
def yokohama_arena(venue):
    items = []
    for y, m in months_ahead(7):
        time.sleep(1.5)
        res = requests.get(f"https://www.yokohama-arena.co.jp/event/{y}{m:02d}?_format=json",
                           headers={"User-Agent": UA}, timeout=40)
        res.raise_for_status()
        data = res.json()
        for x in data if isinstance(data, list) else []:
            title = x.get("title") or ""
            if not x.get("date1") or re.search(r"(?i)^private$|公演中止|開催中止", title):
                continue
            hours = " ".join(f"開場 {o} 開演 {s}" for o, s in zip(x.get("ev_open") or [], x.get("ev_start") or []))
            if not hours and x.get("ev_start"):
                hours = "開演 " + " ".join(x["ev_start"])
            url = x.get("url") or ""
            items.append(event(title_with_artist(x.get("artist") or "", title), x["date1"], x.get("date2") or x["date1"],
                               hours=hours, organizer=x.get("company") or "",
                               url=url if url.startswith("http") else "https://www.yokohama-arena.co.jp" + (x.get("path") or "")))
    return join_days(items)


# ---- ぴあアリーナMM ----------------------------------------------------------
def pia_arena(venue):
    items = []
    for y, m in months_ahead(7):
        soup = get_html(f"https://pia-arena-mm.jp/event@p1={y}&p2={m:02d}.html")
        for a in soup.select("a"):
            dt = a.select_one(".event-list__date p")
            if not dt:
                continue
            md = re.match(r"(\d{1,2})\.(\d{1,2})", clean(dt.get_text()))
            parts = [clean(x.get_text()) for x in a.select(".title > *")]
            if not md or not parts or re.fullmatch(r"(?i)private|", parts[0]):
                continue
            mo, d = int(md.group(1)), int(md.group(2))
            yy = y + 1 if mo < m - 6 else y
            artist, title = (parts + [""])[:2]
            if re.search(r"公演中止|開催中止", artist + title):
                continue
            items.append(event(title_with_artist(artist, title) if title else artist, date(yy, mo, d).isoformat(),
                               url="https://pia-arena-mm.jp/" + a["href"].lstrip("./") if a.get("href") else ""))
    seen, out = set(), []
    for e in items:
        if (e["name"], e["start"]) not in seen:
            seen.add((e["name"], e["start"]))
            out.append(e)
    return join_days(out)


# ---- パシフィコ横浜（公式のGoogleカレンダー） ----------------------------------
PACIFICO_CALENDARS = [
    ("230f1639b8d54499f15caa874711a36b626933721072c1f9182d1282e4ddc586", "学会・会議", "関係者"),
    ("9e043fe7408716fce55f5f54f484074002eb939a192acdb50237cfb3ffac54fb", "大会・式典", "関係者"),
    ("78a66c66587ef8c39d987a3eb014082df0eff54f2445e9f837f94404fa0304e6", "イベント・コンサート", "一般"),
    ("6804e72a022c5b213349f94093988a11b91248a693afc0a30328b839ea2ed120", "展示会・見本市", "関係者"),
    ("737b19946fd8b839a17aaaa8ddc15f64af59045e36622b78fb50dcc31959992e", "物販・展示即売会", "一般"),
    ("1d7858363ffb40c9c82e272fc18b92528e0db30df3d6e159dfc503eeee6464a5", "公開講座", "一般"),
]


def read_gcal(cal, cat, aud, days=240):
    """公開されているGoogleカレンダー（iCal）から、これからの予定を読む。"""
    today = date.today()
    limit = today + timedelta(days=days)
    time.sleep(1.5)
    if "@" not in cal:
        cal += "@group.calendar.google.com"
    res = requests.get(f"https://calendar.google.com/calendar/ical/{cal.replace('@', '%40')}/public/basic.ics",
                       headers={"User-Agent": UA}, timeout=40)
    res.raise_for_status()
    text = res.content.decode("utf-8").replace("\r\n ", "").replace("\n ", "")
    items = []
    for block in text.split("BEGIN:VEVENT")[1:]:
        def field(k):
            mm = re.search(rf"^{k}[^:\n]*:(.*)$", block, re.M)
            return mm.group(1).strip() if mm else ""
        ds, de = field("DTSTART")[:8], field("DTEND")[:8]
        if not ds.isdigit():
            continue
        start = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
        end = date(int(de[:4]), int(de[4:6]), int(de[6:8])) if de.isdigit() else start
        if len(field("DTEND")) == 8:
            end = end - timedelta(days=1)  # 終日の予定は終わりの日が翌日になっている
        end = max(start, end)
        if end < today or start > limit or field("STATUS") == "CANCELLED":
            continue
        name = field("SUMMARY").replace("\\,", ",").replace("\\;", ";")
        if not name or re.search(r"(?i)^private$|中止", name):
            continue
        desc = field("DESCRIPTION").replace("\\", "")
        url = re.search(r'href="([^"]+)"', desc)
        note = clean(re.sub(r"<[^>]+>", " ", desc.split("<br")[0]))
        items.append(event(name, start.isoformat(), end.isoformat(), content=note if note and not re.match(r"(?i)http|event website|website$|公式サイト$", note) else cat,
                           audience=aud, url=url.group(1) if url else ""))
    return items


def unique(items):
    seen, out = set(), []
    for e in sorted(items, key=lambda x: (x["start"], x["name"])):
        if (e["name"], e["start"]) not in seen:
            seen.add((e["name"], e["start"]))
            out.append(e)
    return out


def pacifico(venue):
    return unique([e for cal, cat, aud in PACIFICO_CALENDARS for e in read_gcal(cal, cat, aud)])


def gcal(venue):
    """会場の設定にあるGoogleカレンダーから読む（インテックス大阪、ポートメッセなごや）。"""
    return unique([e for cal, cat, aud in venue["calendars"] for e in read_gcal(cal, cat, aud)])


# ---- 東京流通センター（イベンターノートの会場ページ） ---------------------------
def eventernote(venue):
    items = []
    for page in (1, 2):
        soup = get_html(f"https://www.eventernote.com/places/{venue['eventernote_id']}/events?limit=30&page={page}")
        lis = soup.select(".gb_event_list li")
        for li in lis:
            if "past" in (li.get("class") or []):
                continue
            d = re.search(r"(\d{4})-(\d{2})-(\d{2})", li.select_one(".date").get_text() if li.select_one(".date") else "")
            a = li.select_one("h4 a")
            if not d or not a or "重複削除" in a.get_text():
                continue
            hours = li.select(".place")
            name = a.get_text()
            if venue.get("strip_day"):
                # 「DAY1」「2日目」「千葉公演 DAY2」のような日ごとの名前をそろえて、続く日を1つの公演にまとめる
                name = re.sub(r"(?i)[\s　]*(?:[^\s　]+公演[\s　]*)?(?:day[\s.]*\d+|\d+日目)[\s　]*$", "", clean(name))
                name = re.sub(r"[\s　]*【[^】]{1,6}】[\s　]*\d{1,2}/\d{1,2}$", "", name)  # 「【広島】7/24」のような会場と日付の尻尾
            items.append(event(name, date(*map(int, d.groups())).isoformat(),
                               hours=hours[1].get_text(" ") if len(hours) > 1 else "",
                               url="https://www.eventernote.com" + a["href"]))
        if not lis or all("past" in (li.get("class") or []) for li in lis):
            break
    return join_days(unique(items))


# ---- サンシャインシティ（展示ホールと文化会館のイベント） -------------------------
def sunshine(venue):
    import json as _json
    time.sleep(1.5)
    res = requests.get("https://sunshinecity.jp/js/event.js", headers={"User-Agent": UA}, timeout=40)
    res.raise_for_status()
    text = res.content.decode("utf-8")
    data = _json.loads(text[text.index("["):text.rindex("]") + 1])
    today = date.today().isoformat()
    items = []
    for x in data:
        places = [p for p in x.get("venue") or [] if p]
        halls = [p for p in places if re.search(r"展示ホール|文化会館|ワールドインポートマート|コンファレンスルーム", p)]
        if not halls:
            continue
        start, end = x.get("startdate") or "", x.get("openenddate") or x.get("enddate") or x.get("startdate") or ""
        if not re.match(r"\d{4}-\d{2}-\d{2}$", start) or end.startswith("9999") or end < today:
            continue
        # 何か月も続く展示は宿のページにしない
        if (date.fromisoformat(end) - date.fromisoformat(start)).days > 14:
            continue
        cats = [c for c in x.get("category") or [] if c]
        hours = f"{x.get('time_start') or ''}〜{x.get('time_end') or ''}" if x.get("time_start") else ""
        items.append(event(x["title"], start, end, hall="・".join(halls), hours=hours, content="・".join(cats),
                           audience="商談" if "展示商談会・ビジネスショー" in cats else "一般", url=x.get("url") or ""))
    return unique(items)


# ---- 横浜BUNTAI（月ごとのイベント一覧） ------------------------------------------
def yokohama_buntai(venue):
    items = []
    for y, m in months_ahead(7):
        soup = get_html(f"https://yokohama-buntai.jp/event/?y={y}&m={m}")
        for ev in soup.select("div.event"):
            dates = [clean(d.get_text()) for d in ev.select(".event-date .date")]
            ds = []
            for d in dates:
                md = re.match(r"(\d{1,2})\.(\d{1,2})$", d)
                if md:
                    mm, dd = int(md.group(1)), int(md.group(2))
                    ds.append(date(y + (1 if mm < m else 0), mm, dd))
            t = ev.select_one(".info-title")
            if not ds or not t:
                continue
            title = clean(t.get_text(" "))
            # 地元チームのリーグ戦は試合ごとのページにしない（トヨタアリーナ東京と同じ扱い）
            if re.search(r"(?i)^private$|公演中止|開催中止|公演延期|B\.LEAGUE.*(SEASON|HOMEGAME)", title):
                continue
            hours, url = "", ""
            for info in ev.select(".info"):
                left = info.select_one(".info-left")
                right = info.select_one(".info-right")
                if not left or not right:
                    continue
                if "公演時間" in left.get_text():
                    hours = clean(right.get_text(" "))[:120]
                if "公式サイト" in left.get_text() and right.find("a"):
                    url = right.find("a")["href"]
            items.append(event(title, min(ds).isoformat(), max(ds).isoformat(), hours=hours, url=url))
    return unique(items)


# ---- 京セラドーム大阪 --------------------------------------------------------
def kyocera_dome(venue):
    """公式サイトのスケジュール欄（コンサート）を読む。野球は地元のファンが中心なので載せない。"""
    soup = get_html("https://www.kyoceradome-osaka.jp/event/")
    items = []
    for a in soup.select('ul.ul-dotted li a[href*="schedule/?"]'):
        if "cat=concert" not in a["href"]:
            continue
        par, ch = a.select_one("p.parent"), a.select_one("p.children")
        ds = re.findall(r"(\d{4})/(\d{1,2})/(\d{1,2})", par.get_text() if par else "")
        if not ds or not ch:
            continue
        ds = [date(int(y), int(m), int(d)).isoformat() for y, m, d in ds]
        name = clean(ch.get_text())
        if re.search(r"公演中止|開催中止|公演延期", name):
            continue
        items.append(event(name, ds[0], ds[-1], content="コンサート", url=urljoin("https://www.kyoceradome-osaka.jp/", a["href"])))
    return unique(items)


# ---- 大阪城ホール ------------------------------------------------------------
def osaka_johall(venue):
    items = []
    for y, m in months_ahead(6):
        soup = get_html(f"https://www.osaka-johall.com/event?ym={y}{m:02d}")
        for li in soup.select("li.event-detail"):
            day = li.select_one(".date-num")
            t = li.select_one(".event-ttl")
            if not day or not t or not day.get_text(strip=True).isdigit():
                continue
            name = clean(t.get_text(" "))
            if re.search(r"公演中止|開催中止|公演延期", name):
                continue
            d = date(y, m, int(day.get_text(strip=True))).isoformat()
            info = {}
            for dd in li.select("dd.event-schedule"):
                for row in dd.select("li") or [dd]:
                    k, v = row.select_one(".d-ttl"), row.select_one(".d-txt")
                    if k and v:
                        info[clean(k.get_text())] = clean(v.get_text(" "))
            hours = " ".join(f"{k} {info[k]}" for k in ("開場", "開演", "開始") if info.get(k))
            genre = li.select_one(".event-genre")
            place = li.select_one(".event-place")
            a = t.find("a")
            items.append(event(name, d, hours=hours, fee=info.get("座席", "")[:200], organizer=info.get("主催", ""),
                               content=clean(genre.get_text()) if genre else "", hall=clean(place.get_text()) if place else "",
                               url=a["href"] if a and a.get("href", "").startswith("http") else ""))
    return join_days(items)


# ---- マイドームおおさか ----------------------------------------------------------
def mydome(venue):
    """公式サイトのトップに並ぶ「イベント」（3週間ほど先まで）と、イベンターノートに載るリリースイベントなどを合わせる。"""
    from difflib import SequenceMatcher
    soup = get_html("https://www.mydome.jp/")
    items = []
    for li in soup.select("li.splide__slide"):
        a, txt = li.find("a"), li.select_one("p.-txt")
        tm = txt.find("time") if txt else None
        ctg = txt.select_one(".c-txt-ctg") if txt else None
        if not tm or not ctg or clean(ctg.get_text()) != "イベント":
            continue
        m = re.match(r"(\d{4})\.(\d{1,2})\.(\d{1,2})(?:\s*〜\s*(\d{1,2})\.(\d{1,2}))?", clean(tm.get_text()))
        if not m:
            continue
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        start = date(y, mo, d)
        end = start
        if m.group(4):
            em, ed = int(m.group(4)), int(m.group(5))
            end = date(y + (1 if em < mo else 0), em, ed)
        tm.extract()
        ctg.extract()
        name = clean(txt.get_text(" "))
        if not name or re.search(r"開催中止|公演中止|延期", name):
            continue
        href = a.get("href", "") if a else ""
        items.append(event(name, start.isoformat(), end.isoformat(), url=href if href.startswith("http") else ""))
    try:
        extra = eventernote(venue)
    except Exception as exc:  # イベンターノートが取れなくても公式の分は使う
        print(f"{venue['name']}: イベンターノートの取得に失敗 {exc}")
        extra = []
    for e in extra:
        # 同じ日に名前のよく似たイベントが公式にあれば、公式の方を使う
        if any(o["start"] == e["start"] and SequenceMatcher(None, o["name"], e["name"]).ratio() > 0.6 for o in items):
            continue
        items.append(e)
    return unique(items)


# ---- バンテリンドーム ナゴヤ ---------------------------------------------------
SKIP_NAGOYA = re.compile(r"中日\s*vs|vs\s*中日|オープン戦|ドラゴンズ|ファーム|公演中止|開催中止|公演延期|設営|撤去|非公開", re.I)


def nagoya_dome(venue):
    """公式のイベントカレンダー。3年分（前年・今年・来年）の月ごとのタブが1ページに入っている。野球は地元のファンが中心なので載せない。"""
    soup = get_html("https://www.nagoya-dome.co.jp/enjoy/index.php")
    html = str(soup)
    m = re.search(r"(\d{4})年\s*<span class=\"\w*YearComment", html)
    first_year = int(m.group(1)) if m else date.today().year - 1
    today = date.today().isoformat()
    items = []
    for tab in soup.select('div.events[id^="tabs-"]'):
        idx = int(tab["id"].split("-")[1])
        y, mon = first_year + idx // 12, idx % 12 + 1
        for tr in tab.select("tr"):
            tds = tr.find_all("td", recursive=False)
            name_p = tr.select_one("p.eventname")
            if not name_p or len(tds) < 4:
                continue
            md = re.match(r"(\d{1,2})/(\d{1,2})", clean(tds[0].get_text()))
            if not md:
                continue
            d = date(y, int(md.group(1)), int(md.group(2))).isoformat()
            name = clean(name_p.get_text(" "))
            if d < today or not name or SKIP_NAGOYA.search(name):
                continue
            nxt = tr.find_next_sibling("tr")
            link = nxt.find("a") if nxt else None
            if link and "dragons.jp" in link.get("href", ""):
                continue
            opens, starts = clean(tds[1].get_text()), clean(tds[2].get_text())
            hours = " ".join(x for x in (f"開場 {opens}" if opens else "", f"開始 {starts}" if starts else "") if x)
            url = link["href"] if link and link.get("href", "").startswith("http") else ""
            items.append(event(name, d, hours=hours, url=url))
    return join_days(items)


# ---- みずほPayPayドーム福岡 ------------------------------------------------------
def fukuoka_dome(venue):
    """球場の「イベント日程」（ホークス戦以外）を今年と来年の2ページ分読む。"""
    today = date.today()
    items, got = [], 0
    for y in (today.year, today.year + 1):
        try:
            soup = get_html(f"https://www.softbankhawks.co.jp/stadium/event_schedule/{y}/")
        except Exception as exc:
            print(f"{venue['name']}: {y}年の日程が取れない {exc}")
            continue
        if not soup.select("dl.temp_calendarList"):  # メンテナンス中は別のページに飛ばされる（11/6に起きた）
            print(f"{venue['name']}: {y}年の日程のページが開けない（メンテナンス中かもしれない）")
            continue
        got += 1
        for dt in soup.select("dl.temp_calendarList > dt"):
            m = re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", clean(dt.get_text()))
            dd = dt.find_next_sibling("dd")
            if not m or not dd:
                continue
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if d < today:
                continue
            info, url = {}, ""
            for tr in dd.select("tr"):
                th, td = tr.find("th"), tr.find("td")
                if th and td:
                    info[clean(th.get_text())] = clean(td.get_text(" "))
                    if clean(th.get_text()) == "イベント" and td.find("a"):
                        url = td.find("a").get("href", "")
            name = info.get("イベント", "")
            if not name or re.search(r"公演中止|開催中止|公演延期|無料開放", name):
                continue
            hours = info.get("開演時間") or info.get("開催時間") or ""
            items.append(event(name, d.isoformat(), hours=hours, url=url if url.startswith("http") else ""))
    if not got:
        raise RuntimeError("日程のページが1つも開けなかった")  # 前に取ったイベントはそのまま残る
    return join_days(items)


# ---- 大和ハウス プレミストドーム（札幌ドーム） --------------------------------------
SKIP_SAPPORO = re.compile(r"対象者限定|お別れの会|偲ぶ会|防災訓練|一般利用|草野球|設営|撤去|中止|延期")


def sapporo_dome(venue):
    """公式の「イベントリスト」（半年ほど先まで）。サッカー（コンサドーレの試合）は野球と同じく地元のファンが中心なので載せない。"""
    soup = get_html("https://www.sapporo-dome.co.jp/eventlist/")
    today = date.today().isoformat()
    items = []
    for li in soup.select("li.js_eventItem"):
        if li.get("data-event-cat") == "soccer":
            continue
        day = li.get("data-event-day", "")
        title = li.select_one(".un_eventlist_ttl__main") or li.select_one(".un_eventlist_ttl")
        if not re.fullmatch(r"\d{8}", day) or not title:
            continue
        d = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        name = clean(title.get_text(" "))
        if d < today or not name or SKIP_SAPPORO.search(name):
            continue
        a = li.select_one("a.js_eventItemLink")
        items.append(event(name, d, url=a["href"] if a and a.get("href", "").startswith("http") else ""))
    return join_days(items)


# ---- マリンメッセ福岡（A館・B館） ----------------------------------------------------
def marine_messe_parse(html, today=None):
    """イベント情報のページ（ブラウザで表示したあとのHTML）から、カードを読み取る。"""
    today = today or date.today()
    soup = BeautifulSoup(html, "html.parser")
    items = []
    for a in soup.find_all("a", href=True):
        texts = [clean(p.get_text("\n")) for p in a.find_all("p")]
        if "日程" not in texts:
            continue
        i = texts.index("日程")
        if i < 1 or i + 1 >= len(texts):
            continue
        name, when = texts[i - 1], texts[i + 1]
        audience = next((x for x in texts[:i] if x in ("一般", "関係者")), "一般")
        days = []
        for mo, dd in re.findall(r"(\d{1,2})\.(\d{1,2})\(", when):
            mo, dd = int(mo), int(dd)
            y = today.year + (1 if mo < today.month - 1 else 0)  # 載っているのは今月から1年先まで
            days.append(date(y, mo, dd))
        if not days or not name or re.search(r"中止|延期", name):
            continue
        if re.search(r"(SV\.LEAGUE|B\.LEAGUE).*第\d+節", name):  # リーグ戦は載せない（IGアリーナ・クロコくんホールと同じ）
            continue
        start, end = min(days), max(days)
        if end < today:
            continue
        t = re.search(r"(\d{1,2}:\d{2})", when)
        href = a["href"]
        items.append(event(name, start.isoformat(), end.isoformat(), hours=f"開始 {t.group(1)}" if t else "",
                           url=href if href.startswith("http") else "", audience=audience))
    return items


def marine_messe(venue):
    """A館とB館のイベント情報。STUDIOで作られたページで、ブラウザで表示しないと中身が出ない。
    「さらに10件を読み込む」を押し切ってから読み取る。両館にまたがるイベントは1つにまとめる。"""
    from playwright.sync_api import sync_playwright
    items = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for url in ("https://www.marinemesse.or.jp/messe/event", "https://www.marinemesse.or.jp/messe-b/event"):
            page.goto(url, wait_until="networkidle", timeout=60000)
            for _ in range(30):
                more = page.get_by_text("さらに10件を読み込む")
                if not more.count():
                    break
                more.first.click()
                page.wait_for_timeout(1500)
            items += marine_messe_parse(page.content())
        browser.close()
    return unique(items)


# ---- IGアリーナ ------------------------------------------------------------------
def ig_arena_parse(soup, today=None):
    """月ごとのイベント一覧（/events/?month=YYYY-MM）。カードの日付は「2026 11.21（土）・11.22（日）」の形。"""
    today = today or date.today()
    items, seen = [], set()
    for a in soup.select('a[href*="returnTo"]'):
        m = re.match(r"/?(?:events/)?(\d+)\?", a.get("href", ""))
        h3 = a.select_one("h3")
        if not m or not h3 or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        name = clean(h3.get_text(" "))
        if not name or SKIP_TOYOTA.search(name):
            continue
        spans = [clean(x.get_text()) for x in a.select("div.efont span")]
        year = next((int(x) for x in spans if re.fullmatch(r"20\d\d", x)), today.year)
        days, last = [], None
        for x in spans:
            d = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", x)
            if not d:
                continue
            mo, dy = int(d.group(1)), int(d.group(2))
            if last and mo < last[0]:
                year += 1
            last = (mo, dy)
            days.append(date(year, mo, dy))
        url = f"https://www.ig-arena.jp/events/{m.group(1)}"
        if "〜" in "".join(spans) or "~" in "".join(spans):
            if days:
                items.append(event(name, days[0].isoformat(), days[-1].isoformat(), url=url))
            continue
        items += [event(name, d.isoformat(), url=url) for d in days]
    return [e for e in items if e["end"] >= today.isoformat()]


def ig_arena_detail(soup):
    """イベントの詳しいページの「アーティスト」「日時」「公式サイト」の欄。"""
    rows = {}
    for val in soup.select("div.event-line-html"):
        label = val.find_previous_sibling("div")
        if label:
            rows[clean(label.get_text())] = val
    artist = clean(rows["アーティスト"].get_text(" ")) if "アーティスト" in rows else ""
    times = re.findall(r"\d{1,2}:\d{2}", clean(rows["日時"].get_text("")).replace("：", ":")) if "日時" in rows else []
    hours = f"開場 {times[0]} 開演 {times[1]}" if len(times) >= 2 else ""
    link = next((a["href"] for k, v in rows.items() if "公式" in k for a in v.select("a[href^=http]")), "")
    return artist, hours, link


def ig_arena(venue):
    """公式のイベント一覧を今月から月ごとに読み、イベントごとの詳しいページでアーティスト名と時間を足す。
    B.LEAGUEのリーグ戦は地元のファンが中心なので載せない。"""
    items = []
    for y, mo in months_ahead(9):
        soup = get_html(f"https://www.ig-arena.jp/events/?month={y}-{mo:02d}")
        got = ig_arena_parse(soup)
        if not got and "Coming soon" in soup.get_text():
            break
        items += got
    details = {}
    for e in items:
        if e["url"] not in details:
            try:
                details[e["url"]] = ig_arena_detail(get_html(e["url"]))
            except Exception as exc:
                print(f"{venue['name']}: 詳しいページが開けない {e['url']} {exc}")
                details[e["url"]] = ("", "", "")
        artist, hours, link = details[e["url"]]
        e["name"] = title_with_artist(artist, e["name"])
        e["hours"] = hours
        e["url"] = link or e["url"]
    return join_days(unique(items))


# ---- 神戸ワールド記念ホール ------------------------------------------------------
def kobe_world_parse(soup, y, mo, today=None):
    """月ごとのイベントカレンダー（cal_event?ym=YYYYMM）。1行に1公演で、開催日と開演時間が日ごとに並ぶ。"""
    today = today or date.today()
    items = []
    for li in soup.select("#cal_event ul > li"):
        cols = li.find_all("span", recursive=False)
        if len(cols) < 2:
            continue
        name = clean(cols[0].get_text(" "))
        if not name or re.search(r"中止|延期|設営|撤去|関係者", name):
            continue
        links = [a["href"] for a in li.select("a[href^=http]")]
        url = next((h for h in links if "オフィシャル" in (li.find("a", href=h).get_text() or "")), links[0] if links else "")
        for day in cols[1].find_all("span", recursive=False):
            d = re.search(r"(\d{1,2})月(\d{1,2})日", day.get_text())
            if not d:
                continue
            m, dy = int(d.group(1)), int(d.group(2))
            yy = y - 1 if m - mo > 6 else (y + 1 if mo - m > 6 else y)
            t = re.search(r"\d{1,2}:\d{2}", day.get_text())
            items.append(event(name, date(yy, m, dy).isoformat(), hours=f"開演 {t.group(0)}" if t else "", url=url))
    return [e for e in items if e["end"] >= today.isoformat()]


def kobe_world(venue):
    """公式のイベントカレンダーを今月から月ごとに読む（4か月ほど先まで載る）。"""
    items = []
    for y, mo in months_ahead(6):
        items += kobe_world_parse(get_html(f"https://www.kobe-spokyo.jp/world-kobe/cal_event?ym={y}{mo:02d}"), y, mo)
    return join_days(unique(items))


def kuroko_hall_parse(soup, today=None):
    """クロコくんホール（旧 日本ガイシホール）のコンサート等イベント情報。月の見出しの下に1日1行の表が並ぶ（12か月ほど先まで）。"""
    today = today or date.today()
    items = []
    for sec in soup.select("section.concert"):
        h = re.search(r"(\d{4})年(\d{1,2})月", sec.find("h2").get_text() if sec.find("h2") else "")
        if not h:
            continue
        y, mo = int(h.group(1)), int(h.group(2))
        for tr in sec.select("tbody tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            d = re.search(r"(\d{1,2})日", tds[0].get_text())
            a = tds[1].find("a")
            if not d or not a:
                continue
            title = clean(a.get_text(" "))
            if not title or re.search(r"中止|延期|設営|撤去|関係者", title):
                continue
            if re.search(r"B\.LEAGUE.*第\d+節", title):  # Bリーグのリーグ戦は載せない（IGアリーナと同じ）
                continue
            m = re.search(r"\(([^)]+)\)\s*$", clean(tds[1].get_text(" ")))
            artist = re.sub(r"ほか$", "", m.group(1)) if m else ""
            # 大会のかっこ書き（〇〇の部・選手・参加者）は出演者ではないので付けない
            name = title_with_artist("" if re.search(r"部|選手|参加者|出場", artist) else artist, title)
            t = re.search(r"開演[:：]\s*(\d{1,2})時(\d{2})分", tds[0].get_text())
            url = "https://www.nespa.or.jp/sports-plaza/hall/event-schedule/" + a["href"].lstrip("./") if a.get("href", "").startswith("./") else a.get("href", "")
            items.append(event(name, date(y, mo, int(d.group(1))).isoformat(), hours=f"開演 {int(t.group(1))}:{t.group(2)}" if t else "", url=url))
    return [e for e in items if e["end"] >= today.isoformat()]


def kuroko_hall(venue):
    """公式の1ページに12か月分が載る。"""
    return join_days(unique(kuroko_hall_parse(get_html("https://www.nespa.or.jp/sports-plaza/hall/event-schedule/concert.html"))))


def sekisui_parse_list(soup, today=None):
    """セキスイハイムスーパーアリーナ（グランディ・21）のイベント情報の一覧。名前・種類・題名（途中で切れる）・期間の表。"""
    today = today or date.today()
    out = []
    for tr in soup.select("tbody tr"):
        tds = tr.find_all("td")
        a = tds[0].find("a") if tds else None
        if len(tds) < 4 or not a:
            continue
        ds = re.findall(r"(\d{4})\.(\d{2})/(\d{2})", tds[3].get_text())
        if not ds:
            continue
        start = date(*map(int, ds[0])).isoformat()
        end = date(*map(int, ds[-1])).isoformat()
        if end < today.isoformat():
            continue
        out.append({"title": clean(a.get_text(" ")), "start": start, "end": end,
                    "detail": "https://www.mspf.jp/grande21/" + a["href"].lstrip("./")})
    return out


def sekisui_parse_detail(soup):
    """詳細ページから、内容の1行目（ツアー名）・開演時間・公式サイトを取る。"""
    def cell(label):
        th = soup.find("th", string=lambda x: x and x.strip() == label)
        return th.find_next_sibling("td") if th else None
    body = cell("内容")
    tour = clean(body.get_text("\n").split("\n")[0]) if body else ""
    note = cell("開催期間補足")
    t = re.search(r"開演\s*(\d{1,2})[:：](\d{2})", unicodedata.normalize("NFKC", note.get_text()) if note else "")
    link = cell("関連URL1")
    a = link.find("a") if link else None
    return tour, (f"開演 {int(t.group(1))}:{t.group(2)}" if t else ""), (a["href"] if a and a.get("href", "").startswith("http") else "")


def get_html_eucjp(url):
    """mspf.jp はEUC-JPで書かれているので、文字コードを決めて読む（自動判定だと文字化けする）。"""
    time.sleep(1.5)
    res = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "ja"}, timeout=40)
    res.raise_for_status()
    raw = res.content
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("euc_jis_2004", "replace")
    return BeautifulSoup(text, "html.parser")


def sekisui(venue):
    """公式のイベント情報の一覧（コンサートなど、4か月ほど先まで）と、イベントごとの詳細ページ。"""
    items = []
    for it in sekisui_parse_list(get_html_eucjp("https://www.mspf.jp/grande21/index.php?action=event_show_list&target=event")):
        tour, hours, url = sekisui_parse_detail(get_html_eucjp(it["detail"]))
        artist = re.sub(r"[\s　]*コンサート$", "", it["title"])
        name = title_with_artist(artist, tour) if tour and artist != it["title"] else (tour or it["title"])
        # EUC-JPにない記号（ハートなど）が化けて残るので消す。化けたほうは名前の頭が同じ別の行としてまとまる
        name = clean(re.sub(r"[\ue000-\uf8ff\U000e0000-\U0010ffff\ufffd]", "", name))
        e = event(name, it["start"], it["end"], hours=hours, url=url or it["detail"])
        items.append(e)
    # 同じ公演が「Travis Japan♥」（詳細なし）と「Travis Japan Concert Tour 2027 …」の2行で載ることがあるので、
    # 日程が重なり、名前がもう一方の頭と同じだけの行は外す
    items = [e for e in items if not any(o is not e and o["start"] <= e["end"] and e["start"] <= o["end"]
                                         and len(o["name"]) > len(e["name"]) and o["name"].startswith(e["name"]) for o in items)]
    return unique(items)


# ---- 京王アリーナTOKYO（旧 武蔵野の森総合スポーツプラザ、11/26〜） ----------------
SKIP_KEIO = re.compile(r"スポーツ体験|文化プログラム|教室|スクール|講座|観望会|休館|貸切|中止|延期")


def keio_arena_parse(soup, y, mo, today=None):
    """公式のイベントスケジュール（1か月1ページ）。コンサート・イベント・大会を取り、教室や体験会は外す。"""
    today = today or date.today()
    out = []
    for box in soup.select("div.scheduleBox"):
        d = re.search(r"(\d{1,2})\.(\d{1,2})", box.select_one(".columnBlock01").get_text() if box.select_one(".columnBlock01") else "")
        h3 = box.find("h3")
        if not d or not h3:
            continue
        cat = clean(box.select_one("li.iconA").get_text()) if box.select_one("li.iconA") else ""
        name = clean(re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF]", "", h3.get_text(" ")))
        if not name or SKIP_KEIO.search(cat + " " + name):
            continue
        day = date(y, int(d.group(1)), int(d.group(2)))
        if day < today:
            continue
        txt = unicodedata.normalize("NFKC", box.get_text(" "))
        t = re.search(r"開演\s*(\d{1,2}):(\d{2})", txt) or re.search(r"開場\s*(\d{1,2}):(\d{2})", txt)
        a = box.select_one(".linkWaku a")
        out.append(event(name, day.isoformat(), hours=(("開演 " if "開演" in t.group(0) else "開場 ") + f"{int(t.group(1))}:{t.group(2)}") if t else "",
                         url=("https://keio-arena.tokyo" + a["href"]) if a and a.get("href", "").startswith("/") else ""))
    return out


def keio_arena(venue):
    """公式は1〜2か月先までなので、イベンターノート（place 8574）で先の日程を補う。"""
    from difflib import SequenceMatcher
    items = []
    for y, mo in months_ahead(4):
        try:
            items += keio_arena_parse(get_html(f"https://keio-arena.tokyo/schedule/{y}/{mo:02d}/"), y, mo)
        except requests.HTTPError:
            break  # まだ作られていない月
    items = join_days(unique(items))
    try:
        extra = eventernote(venue)
    except Exception as exc:
        print(f"{venue['name']}: イベンターノートの取得に失敗 {exc}")
        extra = []
    for e in extra:
        if any(o["start"] <= e["start"] <= o["end"] and SequenceMatcher(None, o["name"], e["name"]).ratio() > 0.5 for o in items):
            continue
        items.append(e)
    return unique(items)


# ---- Aichi Sky Expo（愛知県国際展示場、11/26〜） -------------------------------
def aichi_sky_expo_parse(soup, today=None):
    """公式のイベント一覧（?ym=YYYYMM で1か月分）。展示会・コンサート・スポーツ・ゲーム大会など。非公開の催しは外す。"""
    today = today or date.today()
    out = []
    for art in soup.select("article.evrow"):
        ds = re.findall(r"(\d{4})\.(\d{2})\.(\d{2})", art.select_one(".evrow__date").get_text() if art.select_one(".evrow__date") else "")
        h3 = art.select_one(".evrow__title")
        if not ds or not h3:
            continue
        name = clean(h3.get_text(" "))
        if not name or re.search(r"プライベートイベント|非公開|関係者のみ|中止|延期", name):
            continue
        start, end = date(*map(int, ds[0])).isoformat(), date(*map(int, ds[-1])).isoformat()
        if end < today.isoformat():
            continue
        cats = " ".join(clean(c.get_text()) for c in art.select(".evrow__cats .evchip"))
        hall = clean(art.select_one(".evrow__place-name").get_text()) if art.select_one(".evrow__place-name") else ""
        a = art.select_one("a.evrow__cta")
        aud = "関係者" if re.search(r"展示会|セミナー|シンポジウム", cats) and not re.search(r"フェア|フェス|EXPO 20\d\d$|マーケット", name) else "一般"
        out.append(event(name, start, end, hall=hall, url=a["href"] if a and a.get("href", "").startswith("http") else "", audience=aud,
                         content=cats))
    return out


def aichi_sky_expo(venue):
    items = []
    for y, mo in months_ahead(6):
        items += aichi_sky_expo_parse(get_html(f"https://www.aichiskyexpo.com/ase-event/?ym={y}{mo:02d}"))
    return unique(items)


# ---- ベルーナドーム（11/26〜） --------------------------------------------------
SKIP_BELLUNA = re.compile(r"^(貸切|メンテナンス|休場|設営|撤去)$|ライオンズ|LIONS|西武\s*vs|vs\s*西武|オープン戦|ファーム|公式戦|中止|延期", re.I)


def belluna_dome_parse(soup, today=None):
    """公式のスケジュール（1か月1ページ、1日1枠）。コンサートなどを取り、貸切・メンテナンス・野球は外す。"""
    today = today or date.today()
    out = []
    for item in soup.select("div.event-item"):
        m = re.match(r"event_(\d+)_(\d{4})(\d{2})(\d{2})", item.get("id", ""))
        info = item.select_one(".event-info")
        if not m or not info:
            continue
        label = info.select_one(".news-label")
        lab = clean(label.get_text()) if label else ""
        if label:
            label.extract()
        a = info.find("a")
        if a:
            a.extract()
        name = clean(info.get_text(" "))
        if not name or SKIP_BELLUNA.search(name) or "野球" in lab:
            continue
        day = date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
        if day < today:
            continue
        out.append(event(name, day.isoformat(), url=a["href"] if a and a.get("href", "").startswith("http") else ""))
    return out


def belluna_dome(venue):
    """月ごとのページを12か月分見る（先の月は日付の枠だけで空のことが多い）。"""
    items = []
    for y, mo in months_ahead(12):
        items += belluna_dome_parse(get_html(f"https://bellunadome.seibulions.co.jp/schedule/{y}{mo:02d}/all/index.html"))
    return join_days(unique(items))


def tokyo_taiikukan_parse(soup, today=None):
    """東京体育館の「イベントを観戦したい」の表（メインアリーナの大会・公演、1ページ10件）。
    日程は「2027年1月4日（月）～7日（木）／9日（土）～10日（日）」のように書かれるので、最初の日と最後の日を取る。"""
    today = today or date.today()
    out = []
    for tr in soup.select("table.event-table tbody tr"):
        tds = tr.find_all("td")
        if len(tds) < 3 or "メインアリーナ" not in tds[0].get_text():
            continue
        days, y, mo = [], None, None
        for m in re.finditer(r"(?:(\d{4})年)?(?:(\d{1,2})月)?(\d{1,2})日", clean(tds[1].get_text())):
            y = int(m.group(1)) if m.group(1) else y
            mo = int(m.group(2)) if m.group(2) else mo
            if y and mo:
                d = date(y, mo, int(m.group(3)))
                if days and d < days[-1]:  # 12月30日～1月2日のように年をまたぐとき
                    d = date(y + 1, mo, int(m.group(3))) if not m.group(1) else d
                days.append(d)
        name = clean(tds[2].get_text(" "))
        if not days or not name or re.search(r"中止|延期", name):
            continue
        if re.search(r"(SV\.LEAGUE|B\.LEAGUE).*第\d+節", name):  # リーグ戦は載せない（IGアリーナ・クロコくんホールと同じ）
            continue
        a = tds[5].find("a") if len(tds) > 5 else None
        organizer = clean(tds[4].get_text()) if len(tds) > 4 else ""
        out.append(event(name, days[0].isoformat(), days[-1].isoformat(), organizer=organizer,
                         url=a["href"] if a and a.get("href", "").startswith("http") else ""))
    return [e for e in out if e["end"] >= today.isoformat()]


def tokyo_taiikukan(venue):
    """公式のトップの表は10件ずつで、2ページ目からはフォームの送信（同じURLへのPOST）で読み込む。"""
    url = "https://www.tef.or.jp/tmg/"
    first = get_html(url)
    items = tokyo_taiikukan_parse(first)
    pager = first.select_one("#te-pager li[data-total]")
    total = int(pager["data-total"]) if pager and pager.get("data-total", "").isdigit() else 1
    for page in range(2, min(total, 6) + 1):
        time.sleep(1.5)
        res = requests.post(url, data={"h_te_startDate": "false", "h_te_endDate": "false", "h_te_category": "75,90",
                                       "h_te_current_page": str(page), "h_process_type": "te"},
                            headers={"User-Agent": UA, "Accept-Language": "ja", "Referer": url}, timeout=40)
        res.raise_for_status()
        items += tokyo_taiikukan_parse(BeautifulSoup(res.text, "html.parser"))
    return unique(items)


# ---- 広島グリーンアリーナ（広島県立総合体育館の大アリーナ、1/1〜） -------------------
def hiroshima_green_parse(text, today=None):
    """月ごとの行事案内（PDF）を文字にしたものから、大アリーナの催しを取る。
    1行は「日 曜 行事名 [9日～10日]  主催者  電話  利用施設  備考」。日と曜は、その日の1件目にだけ付く。
    載せるのは、備考に○の付く催し（入場できる公演・大会）と、全国・全日本・全関西などの大会。練習・点検・教室は外す。"""
    today = today or date.today()
    text = unicodedata.normalize("NFKC", text)
    m = re.search(r"令和\s*(\d+)\s*年\s*(\d+)\s*月\s*行事案内", text)
    if not m:
        return []
    y, mo = 2018 + int(m.group(1)), int(m.group(2))
    out, day = [], None
    for line in text.splitlines():
        d = re.match(r"\s*(\d{1,2})\s+[月火水木金土日](\s|$)", line)
        if d:
            day = int(d.group(1))
            line = line[d.end():]
        cols = [c for c in re.split(r"\s{2,}", line.strip()) if c]
        if day is None or len(cols) < 2:
            continue
        public = cols[-1] in ("○", "〇", "O")
        if public:
            cols = cols[:-1]
        if not re.fullmatch(r"大(・小)?", cols[-1]):
            continue
        name = cols[0]
        r = re.search(r"\[(\d{1,2})日(?:[～~-](\d{1,2})日)?\]", name)
        d1, d2 = (int(r.group(1)), int(r.group(2) or r.group(1))) if r else (day, day)
        name = clean(re.sub(r"\[\d{1,2}日(?:[～~-]\d{1,2}日)?\]|【[^】]*振替[^】]*】", "", name).lstrip("☆"))
        if not name or re.search(r"練習|点検|教室|HOME\s*GAME|B\.LEAGUE.*ｼｰｽﾞﾝ|B\.LEAGUE.*シーズン", name):
            continue
        if not (public or re.search(r"全国|全日本|全関西|西日本|中国地区|中国大会", name)):
            continue
        try:
            start, end = date(y, mo, d1), date(y, mo, d2)
        except ValueError:
            continue
        organizer = cols[1] if len(cols) > 2 and not re.fullmatch(r"[\d-]+", cols[1]) else ""
        out.append(event(name, start.isoformat(), end.isoformat(), organizer=organizer))
    return [e for e in out if e["end"] >= today.isoformat()]


def hiroshima_green(venue):
    """公式の行事案内は今月と来月の2か月分（center-month1・2 がその月のPDFへ転送される）。先の公演はイベンターノートで補う。"""
    import io
    from difflib import SequenceMatcher
    from pypdf import PdfReader
    items, got = [], 0
    for n in (1, 2):
        res = requests.get(f"https://h-jigyoudan.or.jp/center/center-month{n}/", headers={"User-Agent": UA}, timeout=40)
        if not res.ok or not res.content.startswith(b"%PDF"):
            continue
        got += 1
        text = "\n".join(pg.extract_text(extraction_mode="layout") or "" for pg in PdfReader(io.BytesIO(res.content)).pages)
        items += hiroshima_green_parse(text)
        time.sleep(1.5)
    if not got:
        raise RuntimeError("行事案内のPDFが開けません")
    items = join_days(unique(items))
    if venue.get("eventernote_id"):
        try:
            extra = eventernote(venue)
        except Exception as exc:
            print(f"{venue['name']}: イベンターノートの取得に失敗 {exc}")
            extra = []
        for e in extra:
            if not any(o["start"] <= e["start"] <= o["end"] and SequenceMatcher(None, o["name"], e["name"]).ratio() > 0.3 for o in items):
                items.append(e)
    return unique(items)


SOURCES = {"manual": lambda venue: [],  # 日程は config/manual_events.json に手で足す（コスプレイベントの街の会場、11/16〜）
           "ig_arena": ig_arena, "kobe_world": kobe_world, "kuroko_hall": kuroko_hall, "tokyo_taiikukan": tokyo_taiikukan, "hiroshima_green": hiroshima_green, "sekisui": sekisui,
           "keio_arena": keio_arena, "aichi_sky_expo": aichi_sky_expo, "belluna_dome": belluna_dome,
    "sapporo_dome": sapporo_dome,
    "marine_messe": marine_messe,
    "nagoya_dome": nagoya_dome,
    "fukuoka_dome": fukuoka_dome,
    "mydome": mydome,
    "kyocera_dome": kyocera_dome,
    "osaka_johall": osaka_johall,
    "gcal": gcal,
    "eventernote": eventernote,
    "yokohama_buntai": yokohama_buntai,
    "sunshine": sunshine,
    "k_arena": k_arena,
    "yokohama_arena": yokohama_arena,
    "pia_arena": pia_arena,
    "pacifico": pacifico,
    "toyota_arena": toyota_arena,
    "makuhari_messe": makuhari_messe,
    "national_stadium": national_stadium,
    "nhk_hall": nhk_hall,
    "tokyo_dome": tokyo_dome,
    "ariake_arena": ariake_arena,
    "garden_theater": garden_theater,
    "yoyogi": yoyogi,
}
