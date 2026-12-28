"""앞으로의 일정: 이미 나온 공시와 상장 서류에 적힌 날짜(보호예수 해제, 전환청구 시작, 신주 상장, 권리락 등)를 미리 뽑는다"""
import calendar, re
from datetime import date, timedelta
import capital as C

VER = 3                                         # 읽는 방법을 고치면 올린다. 저장해 둔 결과를 버리고 다시 읽는다
YEARS = 3                                       # 이보다 오래된 공시는 보지 않는다
KIND = re.compile(r"(전환사채|신주인수권부사채|교환사채)권?\s*발행\s*결정|(유무상증자|유상증자|무상증자)\s*결정|추가상장|신주인수권증서.*상장|의무보유|보호예수|((?:전환청구권|신주인수권|매수선택권)\S*\s*행사(?!가액)|보통주\s*전환청구)")
SKIP = re.compile(r"자회사의|종속회사의|주식워런트|상장지수|예외 인정")
TERM = {"전환사채": ("전환청구", "전환가액"), "신주인수권부사채": ("신주인수권 행사", "행사가액"), "교환사채": ("교환청구", "교환가액")}
D8 = r"['’‘]?(\d{4}|\d\d)\s*[년.\-/]\s*(\d{1,2})\s*[월.\-/]\s*(\d{1,2})\s*일?\.?"
SPAN = re.compile(D8 + r"\s*(?:\([^)]{1,6}\))?\s*(?:~|～|∼|부터|-)\s*" + D8)


def want(title):
    return bool(KIND.search(title)) and not SKIP.search(title)


def ymd(y, m, d):
    return C.to_date((int(y) + (2000 if int(y) < 100 else 0), m, d))


def comma(n):
    return format(n, ",")


def money(n):
    return "%s억원" % comma(round(n / 1e8)) if n >= 1e8 else "%s만원" % comma(round(n / 1e4))


def integer(s):
    return int(s.replace(",", "").split(".")[0]) if s else 0


def locks(text, share=0):
    """의무보유(보호예수) 기간 → 풀리는 날은 끝나는 날의 다음 날"""
    out, at = [], 0
    for m in SPAN.finditer(text):
        a, b = ymd(*m.groups()[:3]), ymd(*m.groups()[3:])
        near = text[max(at, m.start() - 260):m.start()]
        at = m.end()
        if not (a and b and a < b) or not re.search(r"(의무\s*보유|보호\s*예수|대상)\s*기간", near[-70:]):
            continue
        n = re.findall(r"([\d,]{3,})\s*주(?!당)", near)
        who = re.search(r"(?:대상자|소유자|보유자)\s*:\s*(.+?)\s*(?:▶|\d\.|-\s|$)", near)
        out.append([b + timedelta(1), "보호예수 해제", "%s%s" % (comma(integer(n[-1])) + "주" if n else "", ", " + who[1][:30] if who else "")])
    return out


OWNER = "최대주주 변경에 따른 1년 의무보유분"


def pledged(text, day):
    """최대주주 변경 뒤 1년 의무보유를 마쳤다는 시장안내. 신주는 적힌 상장일부터, 날짜가 없으면 안내한 날부터 1년"""
    if not re.search(r"의무보유\s*(?:연장\s*)?조치를\s*완료(?:한|하였)", text) or not re.search(r"1년\s*간", text):
        return []
    out = []
    for m in re.finditer(r"\(\s*(?:보통주\s*)?([\d,]{4,})\s*주(?:\s*,\s*(?:상장(?:예정)?일\s*)?" + D8 + r")?\s*\)", text):
        d = m[2] and ymd(*m.groups()[1:])
        out.append([after(d or day, 1), "보호예수 해제", "%s주, %s%s" % (m[1], OWNER, "" if d else " (공시일로 계산해 며칠 다를 수 있음)")])
    return out


SOON = "추가상장 공시 예상"


def expect(d, days, text):
    """새 주식이 d 에 상장될 예정일 때 일정 둘: 상장일과, 거래소가 추가상장을 공시할 날.
    2026-11-16~12-28 추가상장 185건에서 공시는 모두 마감 뒤에 나왔고, 상장 3거래일 전(제3자배정은 1거래일 전)이었다"""
    n = d if C.is_open(d) else C.on(d)
    for _ in range(days):
        n = C.before(n)
    return [[d, "신주 상장", text + " (예정일이라 바뀔 수 있음)"], [n, SOON, "이날 장 마감 뒤에 나올 것으로 계산. %s 상장 예정, %s" % (C.show(d), text)]]


def bond(kind, title, text):
    form = [m.start() for m in re.finditer(r"1\. 사채의 종류", text)]
    t = text[form[-1]:] if form else text
    no = re.search(r"회차\s*(\d+)", t[:80]) or re.search(r"제\s*(\d+)\s*회", title)
    no = no[1] if no else ""
    act, price = TERM[kind]
    m = re.search(r"(?:청구기간|행사기간)\s*시작일\s*" + C.DATE + r"\s*종료일", t)
    if "철회" in title or not m:
        return no, []
    name = "제%s회 %s" % (no, kind) if no else kind
    size, p = integer(C.num(t, r"권면\s*\(전자등록\)\s*총액\s*\(원\)")), C.num(t, price + r"\s*\(원/주\)")
    stock = re.search(r"주식수\s*([\d,]+)\s*(?:주식총수\s*대비\s*비율\s*\(%\)\s*([\d.]+))?", t[t.find(price):m.end()])
    info = [name + (" " + money(size) if size else ""), p and "%s %s원(공시 당시)" % (price, p), stock and "%s주%s" % (stock[1], " (주식 총수의 %s%%)" % stock[2] if stock[2] else "")]
    x = re.search(r"교환대상\s*종류\s*(.{2,40}?)\s*(?:기명식|보통주|주식수)", t)
    if kind == "교환사채" and x:
        info.append("받는 주식: " + x[1])
    out = [[C.to_date(m.groups()), act + " 시작", ", ".join(filter(None, info))]]
    d = C.day(t, r"\d+\. 납입일")
    if d:
        out.append([d, kind + " 발행(납입)", name + (" " + money(size) if size else "")])
    return no, out


def raise_(kind, title, text):
    form = [m.end() for m in re.finditer(r"(?:결정|증자|신고)\s*(?=1\. 신주의 종류와 수)", text)] or [m.start() for m in re.finditer(r"1\. 신주의 종류와 수", text)]
    if "철회" in title or not form or re.search(r"(자회사|종속회사)인\s*.{2,40}?\s*의\s*주요경영사항", text):
        return 0, []
    parts, out, total = [text[a:b] for a, b in zip(form, form[1:] + [len(text)])], [], 0
    both = kind == "유무상증자"
    for i, t in enumerate(parts[-2:] if both else parts[-1:]):
        what = ("무상증자" if i else "유상증자") if both else kind
        n = integer(C.num(t, r"신주의 종류와 수\s*보통주식\s*\(주\)"))
        if not n:
            continue
        total = n
        base, x = C.day(t, r"\d+\. 신주배정기준일"), None
        if base:
            x = C.ex_date(base)
        if x:
            out.append([x, "권리락", "%s, 기준일로 계산한 날짜. 신주를 받으려면 %s까지 매수" % (what, C.show(C.before(x)))])
        own = re.search(r"구주주\s*시작일(.*?)종료일(.*)", t)
        a, b = (C.day(own[1], ""), C.day(own[2], "")) if own else (None, None)
        if a:
            out.append([a, "구주주 청약 시작", "%s, %s까지" % (what, C.show(b)) if b else what])
        d = C.day(t, r"\d+\. 납입일")
        if d and what == "유상증자":
            out.append([d, "유상증자 납입일", comma(n) + "주"])
        d = C.day(t, r"\d+\. 신주의 상장\s*예정일")
        if d:
            third = what == "유상증자" and "소액공모" not in title and re.search(r"\d+\. 증자방식\s*제3자배정", t)
            out += expect(d, 1 if third else 3, "%s %s주" % ("제3자배정 유상증자" if third else what, comma(n)))
    return total, out


def listing(title, text):
    d = C.day(text, r"(?:⑥|5\.)\s*상장일")
    way = re.search(r"추가상장\s*\((.+)\)\s*$", title) or re.search(r"증자방법\s*:\s*(.{2,30}?)\s*⑥", text)
    n = re.findall(r"보통주\s*A\w{6}\s*([\d,]+)", text) or re.findall(r"(?:보통주|우선주|종류주)\S*\s*(?:총\s*)?([\d,]+)\s*주\s*\(제\s*\d+\s*회", text) or re.findall(r"주식의 종류와 수\s*:?\s*\S*\s*\S*?([\d,]{2,})\s*주", text)
    n = sum(map(integer, n))
    p = re.search(r"1주의 발행가액\s*(?:\(액면가[^)]*\))?\s*:\s*([\d,]+)원", text) or re.search(r"주권종류 추가사유.*?\s[\d,]+\s+([\d,]+)\s+제\d+회", text)
    many = len(set(re.findall(r"제\s*(\d+)\s*회", text))) > 1
    out = [[d, "신주 상장", ", ".join(filter(None, (n and comma(n) + "주", way and way[1], p and not many and "1주에 %s원" % p[1])))]] if d else []
    return n, out + locks(text)


def exercise(title, text):
    """전환청구권·신주인수권·주식매수선택권 행사 공시에 적힌 새 주식의 상장 예정일. 추가상장 공시보다 먼저 나온다"""
    what = "주식매수선택권 행사" if "매수선택권" in title else "전환우선주 전환" if "전환주식" in title or "우선주" in title else "신주인수권 행사" if "신주인수권" in title and "전환청구권" not in title else "전환청구권 행사"
    rows, at = [], text.rfind("일별")
    t = text[at:] if at >= 0 else ""
    t = t[:t.find("잔액")] if "잔액" in t else t
    if re.search(r"상장\s*(?:일|예정일)", t[:200]):         # 교환청구처럼 새 주식이 없으면 상장일 칸이 없다
        for m in re.finditer(D8 + r"\s+(?:" + D8 + r"\s+)?((?:(?!20\d\d-\d\d).){3,160}?)\s([\d,]+|-)\s+" + D8, t):
            a, d = ymd(*m.groups()[:3]), ymd(*m.groups()[8:])
            if a and d and d > a:
                rows.append((d, integer(m[8].strip("-"))))
    if not rows:
        d = C.day(text, r"(?:신주|추가)\s*상장\s*예정일")
        n = re.search(r"차액보상\s*주식수\s*합계\s*[\d,]+\s+([\d,]+)\s", text) or re.search(r"(?:증가\s*주식\s*수|발행될\s*보통주식\s*수)\s*:\s*([\d,]+)\s*주", text)
        if d and n:
            rows.append((d, integer(n[1])))
    total = {}
    for d, n in rows:
        total[d] = total.get(d, 0) + n
    return sum(total.values()), [e for d, n in total.items() for e in expect(d, 3, "%s %s" % (what, comma(n) + "주" if n else "(주식 수는 공시에 없음)"))], [n for _, n in rows if n]


def read(title, when, text):
    """공시 하나 → 저장할 결과. kind 는 정정 공시와 짝을 맞추는 묶음"""
    m = KIND.search(title)
    kind = m[1] or m[2] or ("상장" if "추가상장" in title else "행사" if m[3] else "")
    each = []                                   # 상장 공시와 행사 공시를 맞춰 볼 주식 수들
    fix = re.search(r"최초\s*제출일\s*:?\s*" + C.DATE, text[:600]) or re.search(r"공시서류\s*제출일\s*:?\s*" + C.DATE, text[:600]) if "정정" in title else None
    first = C.to_date(fix.groups()) if fix else None
    if m[1]:
        no, ev = bond(kind, title, text)
    elif m[2]:
        no, ev = raise_(kind, title, text)
        each = [no] if no else []
    elif kind == "상장":
        no, ev = listing(title, text)
        each = sorted({integer(x) for x in re.findall(r"(?<![\d.])\d[\d,]{2,}(?![\d.])", text)})
    elif kind == "행사":
        no, ev, each = exercise(title, text)
    elif "신주인수권증서" in title:
        a, b = C.day(text, r"\d+\. 상장일"), C.day(text, r"\d+\. 상장폐지일")
        no, ev = "", [e for e in ([a, "신주인수권증서 상장", ""], [b, "신주인수권증서 상장폐지", "이날부터 거래할 수 없음"]) if e[0]]
    else:
        no, ev = "", locks(text) or pledged(text, date(*map(int, when[:10].split("-"))))
    bad = bool(m[1] or m[2]) and not ev and "철회" not in title + text[:1500]
    return dict(kind=kind, fix="정정" in title, first=(first or date(*map(int, when[:10].split("-")))).isoformat(), no=no, each=each, bad=bad, ev=[[d.strftime("%Y%m%d"), k, t] for d, k, t in ev])


def merge(recs):
    """오래된 것부터 놓인 결과들 → 일정. 정정 공시는 먼저 나온 같은 공시를 대신한다"""
    live = []
    gap = lambda a, b: abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    for r in recs:
        if r["bad"] and r["fix"]:               # 읽지 못한 정정이 먼저 것을 지우지 않게
            continue
        if r["fix"]:
            same = [x for x in live if x["kind"] == r["kind"] and gap(x["first"], r["first"]) <= 3]
            if not same and r["kind"] in TERM and r["no"]:
                same = [x for x in live if x["kind"] == r["kind"] and x["no"] == r["no"]]
            if same:
                old = ([x for x in same if x["no"] == r["no"]] or same)[-1]
                live.remove(old)
        live.append(r)
    real, out = [r for r in live if r["kind"] == "상장"], set()

    def listed(r, e):
        """예정으로 적힌 상장이 그 뒤 추가상장 공시로 확정됐는가. 날짜가 같거나, 공시에 같은 주식 수가 있으면 그렇게 본다"""
        return any(x["at"] >= r["at"] and (set(r["each"]) & set(x["each"]) or any(y[:2] == e[:2] for y in x["ev"])) for x in real)
    for r in live:
        gone = False
        for e in r["ev"]:                       # 공시 예상일은 늘 그 상장일 바로 뒤에 놓인다
            if e[1] == "신주 상장":
                gone = r["kind"] != "상장" and listed(r, e)
            if not (gone and e[1] in ("신주 상장", SOON)):
                out.add(tuple(e))
    # 추가상장 공시와 시장안내에 같은 주식이 함께 나오면 기간이 적힌 추가상장 쪽만
    exact = {e[2].split("주")[0] for e in out if e[1] == "보호예수 해제" and OWNER not in e[2]}
    return {e for e in out if OWNER not in e[2] or e[2].split("주")[0] not in exact}


# ------------------------------------------------------------- 새로 상장한 종목의 보호예수 (DART 투자설명서, 증권발행실적보고서)
FIRST = re.compile(r"상장\s*(?:당\s*)?일\s*(?:당일|기준)?\s*유통\s*가능\s*(?:주식\s*수|주식|물량)?\s*([\d,]{5,})\s*주?\s*([\d.]+)?")
LATER = re.compile(r"상장\s*(?:일\s*)?(?:이?후|로부터)?\s*(?:(\d+)\s*년\s*)?(?:(\d+)\s*(개월|일|주))?\s*(?:후|뒤|이후|경과)?\s*(?:시점)?\s*(?:추가\s*)?유통\s*가능\s*(?:주식\s*수|주식|물량)?\s*([\d,]{4,})\s*주?\s*([\d.]+)?")


def after(d, years=0, n=0, unit="개월"):
    if unit in ("일", "주"):
        return d + timedelta(n * (7 if unit == "주" else 1))
    m = d.month - 1 + years * 12 + (n if unit == "개월" else 0)
    y, m = d.year + m // 12, m % 12 + 1
    last = calendar.monthrange(y, m)[1]          # 3/31 상장 1개월이면 4/30 까지 묶이고 5/1 에 풀린다 (예탁결제원 반환일과 대조)
    return date(y, m, d.day) if d.day <= last else date(y, m, last) + timedelta(1)


def float_table(text, day):
    """투자설명서의 '상장 후 시점별 유통가능 주식수' 표 → [(풀리는 날, 주식수, 비율)]"""
    for m in FIRST.finditer(text):
        rows, at = [], m.end()
        while True:
            r = LATER.search(text, at, at + 160)
            if not r or not (r[1] or r[2]):
                break
            rows.append((after(day, int(r[1] or 0), int(r[2] or 0), r[3] or "개월"), integer(r[4]), float(r[5].strip(".") or 0) if r[5] else 0))
            at = r.end()
        if not rows:
            continue
        n0, p0 = integer(m[1]), float(m[2].strip(".") or 0) if m[2] else 0
        if p0 and abs(p0 + sum(r[2] for r in rows) - 100) < 1.5:        # 시점마다 새로 풀리는 수를 적은 표
            got = rows
        elif all(a[1] <= b[1] for a, b in zip([(0, n0)] + rows, rows)):  # 누적으로 적은 표
            got = [(b[0], b[1] - a[1], b[2] - a[2]) for a, b in zip([(0, n0, p0)] + rows, rows)]
        else:
            continue
        return [r for r in got if r[1] > 0]
    return []


def pledges(text, day):
    """증권발행실적보고서의 기관 의무보유확약 기간별 배정 → [(풀리는 날, 주식수)]"""
    m = re.search(r"확약\s*기간", text)
    if not m:
        return []
    t, out = text[m.end():m.end() + 2500], []
    lab = list(re.finditer(r"(?<![\d,.])(\d+)\s*(개월|일|주|년)(?:\s*확약)?(?=\s+(?:[\d,.]+|-)\s)|미확약|\s계\s", t))
    for a, b in zip(lab, lab[1:]):
        v = re.findall(r"[\d,]+(?:\.\d+)?|-", t[a.end():b.start()])
        if a[1] and len(v) > 1 and v[-2] != "-" and integer(v[-2]):
            out.append((after(day, int(a[1]) if a[2] == "년" else 0, int(a[1]), a[2]), integer(v[-2])))
    return out


def ipo(dart, code, first):
    """상장일이 first 인 종목의 보호예수 해제 일정. 신규상장 서류가 없으면 빈 목록"""
    corp = dart.corp(code)
    if not corp:
        return []
    rows = dart.files(corp, code, (first - timedelta(150)).strftime("%Y%m%d"), (first + timedelta(5)).strftime("%Y%m%d"))
    pick = lambda w: next((no for no, t in rows if w in t and "예비" not in t and "일괄" not in t), None)
    book, rep = pick("투자설명서"), pick("증권발행실적보고서")
    out = []
    if book:
        for d, n, p in float_table(dart.section(book, "투자위험요소"), first):
            out.append([d.strftime("%Y%m%d"), "보호예수 해제", "%s주%s, 신규상장 때 의무보유분" % (comma(n), " (상장 주식의 %.1f%%)" % p if p >= .05 else "")])
    if rep:
        for d, n in pledges(dart.section(rep, "청약.*배정"), first):
            out.append([d.strftime("%Y%m%d"), "보호예수 해제", "%s주, 공모 때 기관이 약속한 의무보유확약분" % comma(n)])
    return out
