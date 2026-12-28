# -*- coding: utf-8 -*-
"""시세와 거래소 공시 수집 (네이버 증권). 표준 라이브러리만 사용."""
import json, os, pickle, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import capital
import rules as K

KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def now():
    return datetime.now(KST)


def get(url, data=None, tries=3, headers=None, timeout=12):
    err = None
    for k in range(tries):
        try:
            rq = urllib.request.Request(url, data=data, headers=dict(UA, **(headers or {})))
            with urllib.request.urlopen(rq, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(.5 + k)
    raise err


def num(x):
    x = str(x if x is not None else 0).replace(",", "")
    try:
        return int(float(x))
    except ValueError:
        return 0


# ------------------------------------------------------------- 네이버
def _page(m, p):
    return json.loads(get("https://m.stock.naver.com/api/stocks/marketValue/%s?page=%d&pageSize=100" % (m, p)))


def listing(pool):
    """전 종목 현재가. base 는 KRX 전일 종가(기준가)"""
    out, status, day = {}, "", ""
    first = {m: _page(m, 1) for m in ("KOSPI", "KOSDAQ")}
    jobs = [(m, p) for m, f in first.items() for p in range(2, (f["totalCount"] + 99) // 100 + 1)]
    pages = [(m, f) for m, f in first.items()] + list(zip([j[0] for j in jobs], pool.map(lambda j: _page(*j), jobs)))
    for m, f in pages:
        status = f.get("marketStatus") or status
        for s in f["stocks"]:
            if s.get("stockEndType") != "stock":
                continue
            px = num(s.get("closePriceRaw"))
            if not px:
                continue
            day = max(day, (s.get("localTradedAt") or "")[:10].replace("-", ""))
            out[s["itemCode"]] = dict(name=s["stockName"], market=m, px=px, base=px - num(s.get("compareToPreviousClosePriceRaw")),
                                      vol=num(s.get("accumulatedTradingVolumeRaw")), cap=num(s.get("marketValueRaw")),
                                      stop=(s.get("tradeStopType") or {}).get("code") != "1")
    return out, status, day


def fchart(code, count):
    t = get("https://fchart.stock.naver.com/sise.nhn?symbol=%s&timeframe=day&count=%d&requestType=0" % (code, count)).decode("euc-kr", "ignore")
    return [(a[0],) + tuple(map(int, a[1:])) for a in re.findall(r'data="(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)"', t)]


def prices(code, size=60):
    """[(날짜, 종가, 전일대비, 거래량)] 오래된 것부터"""
    x = json.loads(get("https://m.stock.naver.com/api/stock/%s/price?pageSize=%d&page=1" % (code, size)))
    return [(a["localTradedAt"].replace("-", ""), num(a["closePrice"]), num(a["compareToPreviousClosePrice"]), num(a["accumulatedTradingVolume"])) for a in x][::-1]


def index_series(day):
    a = (datetime.strptime(day, "%Y%m%d") - timedelta(days=420)).strftime("%Y%m%d")
    r = {}
    for m in ("KOSPI", "KOSDAQ"):
        x = json.loads(get("https://api.stock.naver.com/chart/domestic/index/%s/day?startDateTime=%s&endDateTime=%s" % (m, a, day)))
        r[m] = [(i["localDate"], i["closePrice"]) for i in x if i["localDate"] < day]
    return r


def index_now():
    r = {}
    for m in ("KOSPI", "KOSDAQ"):
        r[m] = float(str(json.loads(get("https://m.stock.naver.com/api/index/%s/basic" % m))["closePrice"]).replace(",", ""))
    return r


def regular(code, day):
    """그날 정규장(09:00~15:30)만의 (고가, 저가, 종가, 거래량). 일봉과 현재가에는 16시 이후 거래가 섞인다"""
    x = json.loads(get("https://api.stock.naver.com/chart/domestic/item/%s/minute5?startDateTime=%s0000&endDateTime=%s2359" % (code, day, day)))
    r = [i for i in x if "0900" <= i["localDateTime"][8:12] <= "1530"]
    if not r or not r[-1]["currentPrice"]:
        return None
    return (int(max(i["highPrice"] for i in r)), int(min(i["lowPrice"] for i in r)), int(r[-1]["currentPrice"]), int(sum(i["accumulatedTradingVolume"] for i in r)))


def krx_closes(rows, pr, base):
    """네이버 일봉의 과거 종가는 넥스트레이드 체결이 섞인 값이라, 다음 날의 '종가-전일대비'로 KRX 종가를 되살린다.
    rows: fchart 일봉, pr: prices() 결과, base: 오늘의 기준가(=마지막 날 KRX 종가)"""
    fix, pd = {}, {p[0]: p for p in pr}
    for i, p in enumerate(pr[:-1]):
        fix[p[0]] = pr[i + 1][1] - pr[i + 1][2]
    if rows:
        fix[rows[-1][0]] = base
    c = []
    for r in rows:
        x = fix.get(r[0])
        if x and r[4]:
            if abs(x / r[4] - 1) > .31 and r[0] in pd and pd[r[0]][1]:
                x = x * r[4] / pd[r[0]][1]          # 액면병합·감자 등 수정주가 보정
            if abs(x / r[4] - 1) > .31:
                x = r[4]
        c.append(x or r[4])
    return c


def to_stock(code, info, rows, pr):
    c = krx_closes(rows, pr, info["base"])
    k = [i for i, r in enumerate(rows) if r[5] > 0]          # 매매거래일만 (정지일 제외)
    return K.Stock(code, info["name"], info["market"], [rows[i][0] for i in k], [c[i] for i in k],
                   [rows[i][2] for i in k], [rows[i][3] for i in k], [rows[i][5] for i in k])


def history(L, day, cache_dir, progress, workers=12):
    """전 종목 1년 일봉. 하루 한 번만 받고 저장해 둔다"""
    path = os.path.join(cache_dir, "history_%s.pkl" % day)
    H = {}
    if os.path.exists(path):
        try:
            with open(path, "rb") as f:
                H = pickle.load(f)
        except Exception:
            H = {}
    todo = [c for c in L if c not in H]
    done = len(L) - len(todo)
    def one(c):
        try:
            return c, [r for r in fchart(c, 262) if r[0] < day]
        except Exception:
            return c, None
    if todo:
        with ThreadPoolExecutor(workers) as ex:
            for c, r in ex.map(one, todo):
                done += 1
                if r is not None:
                    H[c] = r
                if done % 25 == 0:
                    progress("일봉 자료 받는 중", done, len(L))
        os.makedirs(cache_dir, exist_ok=True)
        for f in os.listdir(cache_dir):
            if re.fullmatch(r"(history|prices)_\d{8}\.pkl", f) and day not in f:
                os.remove(os.path.join(cache_dir, f))
        with open(path + ".tmp", "wb") as f:
            pickle.dump(H, f)
        os.replace(path + ".tmp", path)
    return H


# ------------------------------------------------------------- 테마 (네이버 증권 분류)
def themes(workers=4):
    """[[테마, {종목코드: 편입 이유}]]"""
    url = "https://m.stock.naver.com/api/stocks/theme%s?page=%d&pageSize=100"
    def pages(path, key):
        out, p = [], 1
        while True:
            x = json.loads(get(url % (path, p)))
            out.append(x)
            if p * 100 >= x["totalCount"] or not x[key]:
                return out
            p += 1
    names = {g["no"]: g["name"].strip() for x in pages("", "groups") for g in x["groups"]}
    def one(no):
        m = {}
        for x in pages("/%s" % no, "stocks"):
            why = x.get("themeItemInfoMap") or {}
            m.update({s["itemCode"]: (why.get(s["itemCode"]) or "").strip() for s in x["stocks"]})
        return m
    with ThreadPoolExecutor(workers) as ex:
        return [[n, m] for n, m in zip(names.values(), ex.map(one, names)) if m]


# ------------------------------------------------------------- 거래소 공시 (코스콤 제공, 네이버 증권 경유)
MARKET = re.compile(r"투자주의\]|투자(경고|위험)종목|단기과열종목|매매거래정지\s*예고|정지\s*및\s*재개")


def notice_text(code, no):
    """공시 본문 (태그와 표 선을 뺀 글)"""
    t = json.loads(get("https://m.stock.naver.com/api/stock/%s/disclosure/%s" % (code, no)))["disclosure"]["contents"]
    return re.sub(r"[\s|]+", " ", re.sub(r"<style.*?</style>|<!--.*?-->|<[^>]+>|&nbsp;", "", t, flags=re.S | re.I))


def is_cancel(title, text):
    """(정정) 공시가 지정·예고를 없던 일로 하는 것인지. 문구만 고친 정정이면 False"""
    head = text.split("다음 종목은")[0]             # 정정 내용. 그 뒤에는 원래 공시가 그대로 붙어 있다
    return bool(re.search(r"예고\s*(에서\s*)?제외|취소|철회", head) or ("단기과열" in title and re.search(r"지정\s*해제", head)))


def year_ban(text):
    """투자경고 해제 공시에 적힌, 1년 초과상승(초장기) 유형으로는 다시 예고하지 않는 마지막 날"""
    m = re.search(r"(\d{4})년\s*(\d+)월\s*(\d+)일\s*\)?\s*까지\s*초장기상승[^.]{0,20}지정예고\s*되지\s*않", text)
    return "%s%02d%02d" % (m[1], int(m[2]), int(m[3])) if m else ""


HALT = re.compile(r"(주권)?매매거래\s*정지")
TITLE = re.compile(r"(\((정정|취소)\))?(\[투자주의\].*|투자(경고|위험)종목.*|(\(예고\))?단기과열종목.*|(주권)?매매거래\s*정지.*)")
WHEN = re.compile(r"(?:지정일|예고일|정지일|정지일시|해제일시|해제 및|해제되어|다음 종목은|있어)[^\d]{0,6}(20\d\d)[년.\-]\s*(\d+)[월.\-]\s*(\d+)")


def disclosures(code):
    """알림용 공시 목록 [(번호, 일시, 제목, 종류주식 이름, 시장경보인지)]. 시장경보는 시장경보, 단기과열, 매매거래정지 (code 는 보통주)"""
    x = json.loads(get("https://m.stock.naver.com/api/stock/%s/disclosure?pageSize=50&page=1" % code))
    out = []
    for a in x:
        t = a["title"].strip()
        m = re.search(r"\(([^()]*우[A-C]?)\s*\)$", t)
        out.append((a["disclosureId"], a["datetime"], t, re.sub(r"\s", "", m[1]) if m else "",
                    bool(MARKET.search(t) or HALT.search(t)) and "공매도" not in t and "채권" not in t))
    return out


def notice_list(code, since):
    """since('YYYY-MM-DD') 이후의 공시 [(번호, 일시, 제목)] 최신 것부터"""
    out = []
    for p in range(1, 16):
        x = json.loads(get("https://m.stock.naver.com/api/stock/%s/disclosure?pageSize=100&page=%d" % (code, p)))
        out += [(str(a["disclosureId"]), a["datetime"], a["title"].strip()) for a in x if a["datetime"] >= since]
        if len(x) < 100 or x[-1]["datetime"] < since:
            break
    return out


def other_line(code, no, when, title, name):
    """시장경보가 아닌 공시를 알림 문장으로. 증자 공시에는 날짜 요약을 붙인다"""
    t = re.sub(r"^\(정정\)\s*", "[정정] ", re.sub(r"^(주식회사|\(주\))?\s*%s\s*(주식회사|\(주\))?\s*" % re.escape(name), "", title))
    t = re.sub(r"^(?:(?:주식회사|\(주\))\s*[^\s(]+|[^\s(]+?(?:\(주\)|주식회사))\s+(?:\(정정\)\s*)?", lambda m: "[정정] " if "(정정)" in m[0] else "", t)
    out = "%s\n  공시 %d/%d %s" % (t, int(when[5:7]), int(when[8:10]), when[11:16])
    if capital.CAPITAL.search(title):
        try:
            out += "".join("\n  · " + x for x in capital.summary(title, notice_text(code, no)))
        except Exception:                       # 요약을 못 해도 공시는 알린다
            out += "\n  · 날짜를 요약하지 못했습니다. 원문을 확인하세요"
    return out + "\n  https://m.stock.naver.com/domestic/stock/%s/notice/%s" % (code, no)


def notice_line(code, no, when, title):
    """공시 하나를 알림 문장으로. 정정이면 취소인지 단순 정정인지 본문으로 가린다"""
    text, head, tail = notice_text(code, no), "", ""
    m = TITLE.search(title)
    t = m[0] if m else title
    if t.startswith("(정정)"):
        t = t[4:]
        head, tail = ("[취소] ", "\n  앞서 나온 지정·예고가 취소됐습니다") if is_cancel(title, text) else ("[정정] ", "\n  내용만 고친 것이고 지정·예고는 그대로입니다")
    d = WHEN.search(text)
    return "%s%s\n  공시 %d/%d %s%s%s" % (head, t, int(when[5:7]), int(when[8:10]), when[11:16],
                                      ", 적용일 %d/%d" % (int(d[2]), int(d[3])) if d and not tail else "", tail)


def notices(code):
    """[(공시일, 제목)] 최신 것부터. 정정 공시는 본문을 읽어 취소면 제목의 (정정)을 (취소)로 바꾼다"""
    x = json.loads(get("https://m.stock.naver.com/api/stock/%s/disclosure?pageSize=50&page=1" % code))
    since, out = (now() - timedelta(days=100)).strftime("%Y%m%d"), []
    for a in x:
        day, title = a["datetime"][:10].replace("-", ""), a["title"].strip()
        if day >= since and MARKET.search(title) and "공매도" not in title:
            if "(정정)" in title:
                if is_cancel(title, notice_text(code, a["disclosureId"])):
                    title = title.replace("(정정)", "(취소)")
            elif "투자경고종목 지정해제" in title:
                ban = year_ban(notice_text(code, a["disclosureId"]))
                if ban:
                    m = re.search(r"\([^()]*우[A-C]?\)$", title)
                    out.append((day, "초장기예고제외 " + ban + (m[0] if m else "")))
        out.append((day, title))
    return out


def alert(code):
    """거래소가 지금 붙여 둔 시장경보: '투자주의' | '투자경고' | '투자위험' | ''"""
    x = json.loads(get("https://m.stock.naver.com/api/stock/%s/basic" % code))
    return (x.get("marketAlertType") or {}).get("text") or ""


def parse_notices(items, pref_name, next_day):
    """한 종목의 지정 이력. 공시는 장 마감 뒤에 나오고 효력은 다음 거래일부터다.
    pref_name: 종류주식이면 그 종목명 (보통주 공시 목록에 '...(종목명)' 으로 섞여 나온다)"""
    e = dict(notice=set(), caution=set(), release=set(), warn=[], risk=[], halt=set(), oh={}, ohgap={}, acct=[], why={}, haltnotice=set(), yearban="")
    norm = lambda s: re.sub(r"\s", "", s)
    for day, title in sorted(items, key=lambda x: x[0]):
        m = re.search(r"\(([^()]*우[A-C]?)\)$", title)
        if (norm(m.group(1)) if m else None) != (norm(pref_name) if pref_name else None):
            continue
        eff, t = next_day(day), norm(title)
        def close(k):
            e[k] = [(a, eff if b == "99999999" else b) for a, b in e[k]]
        def start(k):
            if not any(a == eff and b == "99999999" for a, b in e[k]):
                close(k)
                e[k].append((eff, "99999999"))
        if "공매도" in t or "(정정)" in t:         # 문구만 고친 정정은 원래 공시가 그대로 유효하다
            continue
        if t.startswith("초장기예고제외"):
            e["yearban"] = max(e["yearban"], t[7:15])
            continue
        if "(취소)" in t:                       # 바로 앞의 같은 공시를 없던 일로 한다
            if "단기과열종목" in t:
                g = e["ohgap" if "괴리율" in t else "oh"]
                g.pop(max(g, default=""), None)
            elif "매매거래정지예고" in t:
                e["haltnotice"].discard(max(e["haltnotice"], default=""))
            elif "지정예고" in t:
                k = e.setdefault("risknotice", set()) if "투자위험" in t else e["notice"]
                k.discard(max(k, default=""))
            elif "해제" not in t:
                k = "risk" if "투자위험" in t else "warn"
                e[k] = [s for s in e[k] if s[1] != "99999999"]
            continue
        if "단기과열종목" in t:
            e["ohgap" if "괴리율" in t else "oh"][day] = "연장" if "연장" in t else "예고" if "지정예고" in t else "지정"
        elif "[투자주의]" in t:
            e["caution"].add(eff)
            e["why"].setdefault(eff, []).append(re.sub(r"\s*\([^()]*우[A-C]?\)$", "", title.split("]", 1)[1]).strip())
            if re.search("소수계좌|특정계좌|단일계좌|상한가잔량", t):
                e["acct"].append(day)
            if "지정해제" in t:
                e["release"].add(eff)
                close("warn")
            elif "투자경고종목지정예고" in t:
                e["notice"].add(eff)
        elif "매매거래정지예고" in t:
            e["haltnotice"].add(eff)
        elif "정지및재개" in t and "투자" in t:
            e["halt"].add(eff)
        elif "투자위험종목지정해제" in t or "투자위험종목해제" in t:
            close("risk")
            start("warn")
        elif "투자위험종목지정예고" in t:
            e.setdefault("risknotice", set()).add(eff)
        elif "투자위험종목지정" in t:
            close("warn")
            start("risk")
        elif "투자경고종목지정" in t:
            close("risk")
            start("warn")
    return e
