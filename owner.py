"""임원·주요주주 소유상황보고서와 대량보유(5%)보고서의 핵심 내용: 누가, 몇 주를, 왜, 얼마에 사고팔았나"""
import re
import dart as DT

KIND = re.compile(r"소유상황보고서|대량보유상황보고서")
DATE = re.compile(r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
PLAIN = re.compile(r"^(보통주|보통주식|주권|의결권\s*있는\s*주식|-|)$")


def num(s):
    """'-60,000', '△60,000', '2,470(취득)' → 수. 없으면 None"""
    m = re.search(r"([-△▲(]?)\s*(\d[\d,]*(?:\.\d+)?)", s)
    if not m:
        return None
    v = float(m[2].replace(",", ""))
    return -v if m[1] in ("-", "△", "▲") else v


def won(v):
    """금액을 억·만원으로"""
    return "%s억원" % format(v / 1e8, ",.1f" if v < 1e10 else ",.0f") if v >= 1e8 else "%s만원" % format(round(v / 1e4), ",") if v >= 1e4 else "%s원" % format(round(v), ",")


def held(tables):
    """직전·이번 보고서의 (주식 수, 비율). 주식 수는 전환사채 등을 더한 '특정증권등'·'주식등' 기준"""
    out = {}
    for t in tables:
        for r in t:
            if r and re.sub(r"\s", "", r[0]) in ("직전보고서", "이번보고서") and len(r) >= 6:
                # 뒤에서부터: 소유상황 [수, 비율, 주권 수, 비율], 대량보유는 끝에 발행주식 총수가 하나 더 있고 앞에 이름과 특별관계자 수가 있다
                a = r[2:4] if len(r) < 9 else r[4:6]
                out.setdefault(r[0][:2], (num(a[0]) or 0, num(a[1]) or 0))
    return out


def trades(tables, many):
    """변동 내역 [(이름, 날짜, 사유, 증권 종류, 증감, 단가)]. many: 대량보유 보고서(이름이 줄마다 있고 칸 순서가 다름)"""
    out, name = [], ""
    for t in tables:
        if not any("변동일" in c for r in t for c in r):
            continue
        for r in t:
            i = next((i for i, c in enumerate(r) if DATE.fullmatch(c.strip(" .일"))), None)
            if i is None or len(r) < i + 6 or not many and i < 1:
                continue
            why, sort, step, price = (r[i + 1], r[i + 2], r[i + 4], r[i + 6] if len(r) > i + 6 else "") if many else (r[i - 1], r[i + 1], r[i + 3], r[i + 5])
            if many and i:
                name = r[0]
            n = num(step)
            if not n:
                continue
            if "(-)" in why:
                n = -abs(n)
            d = DATE.match(r[i])
            out.append((name, "%s%02d%02d" % (d[1], int(d[2]), int(d[3])), re.sub(r"\s*\([+-]\)\s*", "", why), sort, int(n), num(price)))
    return out


def day(d):
    return "%d/%d" % (int(d[4:6]), int(d[6:8]))


def moves(tr, who=""):
    """같은 사람이 같은 사유로 여러 번 사고판 것은 한 줄로 더한다"""
    g = {}
    for name, d, why, sort, n, p in tr:
        g.setdefault((name, why, sort, n > 0), []).append((d, n, p))
    out = []
    for (name, why, sort, up), a in g.items():
        ds, cost = sorted(x[0] for x in a), [(abs(n), p) for _, n, p in a if p]
        s = "%s %s주" % (why, format(sum(x[1] for x in a), "+,"))
        if name and name != who:
            s = name + ": " + s
        if not PLAIN.match(sort):
            s += " [%s]" % sort
        s += ", " + day(ds[0]) + ("~" + day(ds[-1]) if ds[0] != ds[-1] else "")
        if cost:
            q, v = sum(x[0] for x in cost), sum(x[0] * x[1] for x in cost)
            s += ", %s%s원" % ("평균 " if len({x[1] for x in cost}) > 1 else "", format(round(v / q), ","))
            s += " (약 %s)" % won(v) if q == sum(abs(x[1]) for x in a) else " (단가가 적힌 %s주만)" % format(int(q), ",")
        out.append((abs(sum(x[1] for x in a)), s))
    return [s for _, s in sorted(out, key=lambda x: -x[0])]


def cell(tables, name):
    """표에서 name 칸 바로 오른쪽 값"""
    for t in tables:
        for r in t:
            for a, b in zip(r, r[1:]):
                if re.sub(r"\s", "", a) == name:
                    return "" if b == "-" else b
    return ""


def read(title, parts):
    """parts: [(목차 이름, 표들)] → dict(who, held, moves, extra)"""
    many = "대량보유" in title
    all_ = [t for _, ts in parts for t in ts]
    who = cell(all_, "한글")
    tr, h, extra, role = trades(all_, many), held(all_), [], ""
    if many:
        role = cell(all_, "발행회사와의관계").replace("기타", "")
        goal = next((r[0] for t in all_ for r in t if len(r) == 1 and re.fullmatch(r"경영권\s*영향|단순\s*투자|일반\s*투자", r[0].strip())), "")
        why = [x for x in (cell(all_, "변동방법"), cell(all_, "변동사유"), cell(all_, "변경사유")) if x]
        if goal:
            extra.append("보유 목적: " + goal)
        if why:
            extra.append("사유: " + (lambda s: s[:100] + ("…" if len(s) > 100 else ""))(" / ".join(dict.fromkeys(why))))
    else:
        role = ", ".join(x for x in (cell(all_, "직위명"), cell(all_, "임원(등기여부)"), cell(all_, "주요주주")) if x)
        if DATE.match(cell(all_, "퇴임일")):
            role += ", 퇴임 " + cell(all_, "퇴임일")
    return dict(who=who, role=role, many=many, held=h, moves=moves(tr, who), extra=extra)


def text(x, deep=True):
    """요약 글. deep 이 아니면 여러 건을 늘어놓을 때 쓰는 한 줄"""
    a, b = x["held"].get("직전", (0, 0)), x["held"].get("이번")
    if not b:
        return ""
    who = x["who"] + (" (%s)" % x["role"] if x["role"] else "") + (" 등" if x["many"] else "")
    n = int(b[0] - a[0])
    many = lambda v: "%s주 (%s)" % (format(int(v[0]), ","), "0.01% 미만" if v[0] and v[1] < .01 else "%.2f%%" % v[1])
    now = many(b)
    diff = "새로 보고" if not a[0] else "%s주 %s" % (format(abs(n), ","), "늘어남" if n > 0 else "줄어듦") if n else "주식 수 변동 없음"
    was = many(a) + " → " if a[0] else ""
    if not deep:
        return "%s: %s%s" % (who, x["moves"][0] if len(x["moves"]) == 1 else diff, ", 현재 " + now)
    L = [who, "보유 %s%s, %s" % (was, now, diff)] + ["· " + m for m in x["moves"][:6]]
    if len(x["moves"]) > 6:
        L.append("· 그 밖에 %d가지" % (len(x["moves"]) - 6))
    return "\n".join("  " + s for s in L + x["extra"])


def summary(no, title):
    """접수번호 → read() 결과. 읽지 못하면 None"""
    want = r"^제1부|세부변동내역" if "대량보유" in title else r"보고자에 관한|소유상황$"
    x = read(title, [(n["text"], DT.grid(DT.view(n))) for n in DT.nodes(no) if re.search(want, n["text"]) and "보고서" not in n["text"] and n.get("dcmNo")])
    return x if x["who"] and x["held"].get("이번") else None
