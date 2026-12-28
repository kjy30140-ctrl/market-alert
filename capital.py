"""유상증자·무상증자 공시에서 매매에 필요한 날짜와 금액을 뽑는다"""
import re
from datetime import date, timedelta

# 한국거래소 휴장일 (주말 제외). 이 표가 끝나는 해까지만 권리락일을 계산한다. 임시공휴일은 들어 있지 않다
CLOSED = set("""20261225 20261231 20270101 20270208 20270209 20270301 20270503 20270505 20270513 20270719 20270816
20270914 20270915 20270916 20271004 20271011 20271227 20271231""".split())
LAST = 2027
DATE = r"(20\d\d)\s*[년.\-]\s*(\d{1,2})\s*[월.\-]\s*(\d{1,2})\s*일?"
WEEK = "월화수목금토일"
PREF = r"신주의 종류와 수\s*보통주식\s*\(주\)\s*\S+\s*(?:기타|종류)주식\s*\(주\)"
CAPITAL = re.compile(r"유상증자|무상증자|유무상증자|권리락|신주인수권증서")


def is_open(d):
    return d.weekday() < 5 and d.strftime("%Y%m%d") not in CLOSED


def before(d):
    """d 바로 앞 거래일"""
    d -= timedelta(1)
    while not is_open(d):
        d -= timedelta(1)
    return d


def on(d):
    """d 가 휴장일이면 그다음 거래일"""
    while not is_open(d):
        d += timedelta(1)
    return d


def ex_date(base):
    """신주배정기준일로 계산한 권리락일. 기준일이 휴장일이면 그 앞 마지막 거래일의 주주가 받는다"""
    if base.year > LAST or base < date(2026, 12, 1):
        return None
    return before(base if is_open(base) else before(base))


def show(d):
    return "%d/%d(%s)" % (d.month, d.day, WEEK[d.weekday()]) if d.year == date.today().year else "%d/%d/%d(%s)" % (d.year, d.month, d.day, WEEK[d.weekday()])


def to_date(m):
    try:
        return date(*map(int, m)) if m else None
    except ValueError:
        return None


def day(text, label):
    """'이름 값' 꼴에서 이름 바로 뒤의 날짜. '-' 로 비어 있으면 None"""
    m = re.search("(?:%s)" % label + r"\s*:?\s*" + DATE, text)
    return to_date(m.groups()) if m else None


def num(text, label):
    m = re.search(label + r"\s*:?\s*([\d,]*\d(?:\.\d+)?)", text)
    return m[1] if m else ""


def span(a, b):
    return "" if not a else show(a) if not b or a == b else "%s ~ %s" % (show(a), show(b))


def decision(t, free):
    """유상증자(free=False) 또는 무상증자 결정 서식 하나"""
    out = []
    add = lambda k, v: v and out.append("%s: %s" % (k, v))
    way = re.search(r"\d+\. 증자방식\s*(\S.*?)\s*(?:※|\[|\d+\.)", t)
    if way:
        way = re.match(r"주주배정\s*후 실권주 일반공모|\S+", way[1])[0]
        add("방식", way)
    n, old = num(t, r"신주의 종류와 수\s*보통주식\s*\(주\)"), num(t, r"증자전 발행주식총수\s*(?:\(주\))?\s*보통주식\s*\(주\)")
    if n:
        a, b = int(n.replace(",", "")), int(old.replace(",", "")) if old else 0
        add("새 주식", n + "주" + (" (지금 주식 수의 %.1f%%)" % (a / b * 100) if b else ""))
    elif num(t, PREF):
        add("새 주식", "우선주 등 기타주식 %s주" % num(t, PREF))
    else:                                       # 철회나 재검토로 서식을 비워 낸 정정
        return out + ["수량과 일정이 비어 있습니다. 철회되거나 바뀌었을 수 있으니 원문을 확인하세요."]
    if not free:
        p = num(t, r"신주\s*발행가액\s*보통주식\s*\(원\)") or num(t, r"확정발행가\s*보통주식\s*\(원\)")
        if p:
            add("발행가", p + "원")
        else:
            p = num(t, r"예정발행가\s*보통주식\s*\(원\)")
            d = day(t, r"예정발행가\s*보통주식\s*\(원\)\s*[\d,.]+\s*확정\s*예정일")
            add("발행가", p and p + "원 (예정" + (", %s 확정" % show(d) if d else "") + ")")
    base = day(t, r"\d+\. 신주배정기준일")
    if base:
        x = ex_date(base)
        add("권리락일", show(x) + " (기준일로 계산한 날짜)" if x else "신주배정기준일의 바로 앞 거래일")
        if x:
            add("신주를 받으려면", show(before(x)) + "까지 매수")
        add("신주배정기준일", show(base))
    elif free or way and "주주" in way:
        add("권리락일·신주배정기준일", "아직 정해지지 않음")
    elif way and re.match("제3자배정|일반공모", way):
        add("권리락", "없음 (기존 주주에게 배정하는 증자가 아님)")
    r = num(t, r"1주당 신주배정\s*주식수\s*(?:\(주\)\s*)?(?:보통주식\s*\(주\))?")
    add("1주당 배정", r and r + "주")
    if not free:
        s = re.search(r"청약예정일(.*?)\d+\. 납입일", t)
        if s:
            own = re.search(r"구주주\s*시작일(.*?)종료일(.*)", s[1])
            if own:
                add("구주주 청약", span(day(own[1], ""), day(own[2], "")))
            else:
                add("청약", span(day(s[1], "시작일") or day(s[1], ""), day(s[1], "종료일")))
        d = day(t, r"\d+\. 납입일")
        add("납입일", d and show(d))
        if re.search(r"신주인수권증서의 상장여부\s*예", t):
            add("신주인수권증서", "상장 예정")
    d = day(t, r"\d+\. 신주권교부\s*예정일")
    add("신주권 교부 예정일", d and show(d))
    d = day(t, r"\d+\. 신주의 상장\s*예정일")
    add("신주 상장 예정일", d and show(d))
    return out


def summary(title, text):
    """공시 제목과 본문 → 요약 줄 목록. 증자와 관계없는 공시면 빈 목록"""
    if not CAPITAL.search(title):
        return []
    out = []
    add = lambda k, v: v and out.append("%s: %s" % (k, v))
    if re.search("철회", title):
        return ["이 증자는 철회됐습니다. 앞서 알린 일정은 없어집니다."]
    form = [m.start() for m in re.finditer(r"1\. 신주의 종류와 수", text)]
    if "결정" in title and form:
        other = re.search(r"(자회사|종속회사)인\s*(.{2,40}?)\s*의\s*주요경영사항", text)
        # 정정 공시는 앞에 고친 내용 표가 붙으므로, 회사가 낸 결정 서식(제목 바로 뒤 1번 항목)부터 읽는다
        form = [m.end() for m in re.finditer(r"(?:결정|증자|신고)\s*(?=1\. 신주의 종류와 수)", text)] or form
        parts = [text[a:b] for a, b in zip(form, form[1:] + [len(text)])]
        if other:
            out.append("%s %s의 증자입니다. 이 종목의 권리락은 없습니다." % (other[1], other[2]))
            return out
        both = "유무상" in title
        for i, p in enumerate(parts[-2:] if both else parts[-1:]):
            free = i == 1 if both else "무상증자" in title
            if both:
                out.append("[무상증자]" if free else "[유상증자]")
            out += decision(p, free)
        return out
    if "신주인수권증서" in title and "상장" in title:
        a, b = day(text, r"\d+\. 상장일"), day(text, r"\d+\. 상장폐지일")
        add("신주인수권증서 상장일", a and show(a))
        add("상장폐지일", b and show(b) + " (이날부터 거래할 수 없음)")
        p = num(text, r"발행가액\s*(?:\(원\))?")
        add("발행가", p and p + "원")
        a, b = day(text, r"청약일 시작일|청약개시일"), day(text, r"만료일|청약종료일")
        add("청약", span(a, b))
    elif "권리락" in title:
        d = day(text, r"적용일") or day(text[text.find("6. 사유"):] if "권리락 실시일" in text else "", r".*?[\d,]+")
        add("권리락일", d and show(d))
        p = num(text, r"기준가격\s*\(원\)\s*보통주식") or num(text, r"6\. 사유 .*?A\w{6}")
        add("기준가", p and p + "원")
        m = re.search(r"(유무상증자|유상증자|무상증자)", text + title)
        add("사유", m and m[1])
    elif "발행가액" in title:
        first = num(text, r"1차발행가액\s*\(1주당\)")
        p = num(text, r"확정가액\s*\(원\)")
        add("1차 발행가", first and first + "원")
        add("확정 발행가", p and p + "원")
    elif "추가상장" in title or "신규상장" in title:
        text = re.sub(r"\(액면가[^)]*\)", "", text)
        p = num(text, r"1주의 발행가액")
        add("새 주식", (lambda n: n and n + "주")(num(text, r"주식의 종류와 수\s*:\s*\S*\s*\S*?")))
        add("발행가", "유상증자" in title and p and p + "원")
        for k, l in (("신주 발행일", "발행일"), ("신주 상장일", "상장일")):
            d = day(text, l)
            add(k, d and show(d))
    elif "청약결과" in title:
        add("발행 예정", (lambda n: n and n + "주")(num(text, r"발행예정주식수\s*\(주\)")))
        add("청약률", (lambda n: n and n + "%")(num(text, r"청약률\s*\(%\)")))
    return out
