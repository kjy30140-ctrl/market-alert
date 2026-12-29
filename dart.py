"""금융감독원 DART 의 최근 공시 목록에서, 네이버 증권(거래소 공시)에 없는 관심종목 공시를 찾는다. 인증키가 필요 없다"""
import html, re, time, urllib.parse, urllib.request
from datetime import timedelta

HOST = "https://dart.fss.or.kr"
# 거래소에도 함께 내는 주요사항보고서는 네이버로 이미 온다. 아래 종류만 DART 에만 있다 (2026-12-09~23 공시로 확인)
ONLY = re.compile(r"자본으로인정되는|매수선택권행사|중요한자산양수도")
KRX_ONLY_DART = re.compile(r"소유주식변동신고서|기업지배구조보고서")        # 거래소 소관이지만 네이버에 없는 것
NOISE = re.compile(r"일괄신고|파생결합")          # 증권사가 하루에도 수십 건 내는 ELS 등 상품 서류


def post(path, **data):
    rq = urllib.request.Request(HOST + path, urllib.parse.urlencode(data).encode(), {"User-Agent": "Mozilla/5.0"})
    for k in range(3):                          # 접속이 가끔 끊긴다
        try:
            with urllib.request.urlopen(rq, timeout=15) as r:
                return r.read().decode("utf-8", "ignore")
        except OSError:
            if k == 2:
                raise
            time.sleep(1 + k)


def get(path):
    rq = urllib.request.Request(HOST + path, headers={"User-Agent": "Mozilla/5.0"})
    for k in range(4):
        time.sleep(.4)                          # 연달아 부르면 접속을 끊는다
        try:
            with urllib.request.urlopen(rq, timeout=30) as r:
                return r.read().decode("utf-8", "ignore")
        except OSError:
            if k == 3:
                raise
            time.sleep(2 + 3 * k)


def files(corp_no, code, start, end):
    """한 회사의 기간 안 공시 [(접수번호, 제목이 든 한 줄)] 최신 것부터. 날짜는 'YYYYMMDD'"""
    t = post("/dsab007/detailSearch.ax", currentPage=1, maxResults=100, maxLinks=10, sort="date", series="desc", textCrpCik=corp_no, textCrpNm=code, startDate=start, endDate=end, finalReport="recent")
    return [(a[1], clean(r)) for r in re.findall(r"<tr.*?</tr>", t, re.S) for a in [re.search(r"rcpNo=(\d{14})", r)] if a]


def nodes(no):
    """공시 서류의 목차"""
    cur, found = {}, []
    for k, v in re.findall(r"node\d+\['(\w+)'\]\s*=\s*\"([^\"]*)\"", get("/dsaf001/main.do?rcpNo=" + no)):
        if k == "text":
            cur = {}
            found.append(cur)
        cur[k] = v
    return found


def view(n):
    """목차 한 칸의 본문 HTML"""
    t = get("/report/viewer.do?" + urllib.parse.urlencode({k: n[k] for k in ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd")}))
    return re.sub(r"<style.*?</style>", "", t, flags=re.S)


def section(no, name):
    """공시 서류에서 목차 이름이 name(정규식)에 맞는 부분의 글"""
    for n in nodes(no):
        if re.search(name, n["text"]) and n.get("dcmNo"):
            return clean(view(n))
    return ""


def grid(t):
    """HTML 의 표들 [[[칸, ...], ...], ...]"""
    return [[[clean(re.sub(r"<br\s*/?>", " ", c)) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", r, re.S | re.I)] for r in re.findall(r"<tr.*?</tr>", tb, re.S | re.I)]
            for tb in re.findall(r"<table.*?</table>", t, re.S | re.I)]


def corp(code):
    """종목코드 → DART 회사 번호. 없으면 빈 문자열"""
    t = post("/corp/searchExistAll.ax", textCrpNm=code).strip()
    return t if re.fullmatch(r"\d{8}", t) else ""


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def page(day, n, group):
    """하루치 목록의 한 쪽 [(접수번호, 'YYYYMMDDHHMM', 회사 번호, 제목, 제출인)] 과 전체 쪽수. group 은 '' 전체 또는 'O' 지분 보고"""
    t = post("/dsac001/search.ax", currentPage=n, maxResults=100, maxLinks=10, sort="", series="", pageGrouping=group, mdayCnt=0, selectDate=day, textCrpCik="")
    out = []
    for r in re.findall(r"<tr.*?</tr>", t, re.S):
        a, c = re.search(r'rcpNo=(\d{14})".*?>(.*?)</a>', r, re.S), re.search(r"openCorpInfoNew\('(\d{8})'", r)
        h, w = re.search(r"(\d\d):(\d\d)", r), re.search(r'<td class="tL ellipsis"[^>]*>(.*?)</td>', r, re.S)
        if a and c and h:
            out.append((a[1], day + h[1] + h[2], c[1], clean(a[2]), clean(w[1]) if w else ""))
    p = re.search(r"\[\d+/(\d+)\]", t)
    if not out and "no_data" not in t:
        raise ValueError("DART 목록을 읽지 못함")
    return out, int(p[1]) if p else 1


def recent(since, now):
    """since('YYYYMMDDHHMM') 이후에 접수된 공시 전부. 오래 꺼져 있었으면 4일 전까지만"""
    out, d = {}, max((now - timedelta(days=4)).strftime("%Y%m%d"), since[:8])
    for k in range(5):
        day = (now - timedelta(days=4 - k)).strftime("%Y%m%d")
        if day < d:
            continue
        for g in ("", "O"):
            n = last = 1
            while n <= last:
                rows, last = page(day, n, g)
                out.update((r[0], r) for r in rows if r[1] >= since)
                if rows and rows[-1][1] < since:
                    break
                n += 1
    return sorted(out.values(), key=lambda r: (r[1], r[0]))


def wanted(no, title):
    """네이버로 오지 않는 공시인가. 접수번호 9번째 자리 8, 9 는 거래소 소관"""
    if NOISE.search(title):
        return False
    if no[8] in "89":
        return bool(KRX_ONLY_DART.search(title))
    return not ("주요사항보고서" in title and not ONLY.search(title)) and "[첨부정정]" not in title


def line(rows, body=""):
    """같은 제목으로 여러 건이면 한 줄로 묶는다. body: 핵심 내용 요약(있으면 제출인 대신)"""
    no, when, _, title, who = rows[0]
    t = re.sub(r"^\[(기재)?정정\]\s*", "[정정] ", title)
    names = list(dict.fromkeys(r[4] for r in rows))
    by = "\n" + body if body else "\n  제출: %s%s" % (names[0], " 외 %d" % (len(names) - 1) if len(names) > 1 else "") if re.search("소유상황|대량보유|거래계획|공개매수|의결권대리", title) else ""
    return "%s%s%s\n  공시 %d/%d %s (DART)\n  %s/dsaf001/main.do?rcpNo=%s" % (
        t, " (%d건)" % len(rows) if len(rows) > 1 else "", by, int(when[4:6]), int(when[6:8]), when[8:10] + ":" + when[10:], HOST, no)
