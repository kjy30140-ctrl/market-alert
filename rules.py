# -*- coding: utf-8 -*-
"""한국거래소 시장경보·단기과열 요건 계산 (순수 계산만, 통신 없음).

기준 문서 (2026-12-23 확인)
- 투자주의/경고/위험: 시장감시규정 제5조의2·제5조의3, 시행세칙 제3조~제3조의4 (moc.krx.co.kr)
- 단기과열: 단기과열완화제도 (regulation.krx.co.kr)
"""
import math

EPS = 1e-9
HIT, NEAR, HIGH, MAYBE, LOW, NO = "해당", "근접", "가능성", "가능성 있음", "가능성 낮음", "미해당"

MIN_PROB = 80       # 예상 확률이 이 값(%) 이상이면 화면과 알림에 나온다. 화면에서 고른다


def tick(p):
    """호가단위"""
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if p < lim:
            return t
    return 1000


def up_tick(p):
    """p 이상인 가장 낮은 호가"""
    t = tick(p)
    return int(math.ceil(p / t - 1e-7) * t)


def over_tick(p):
    """p 를 초과하는 가장 낮은 호가"""
    q = up_tick(p)
    return q if q > p else q + tick(q)


class Stock:
    """d/c/h/l/v: 어제까지의 매매거래일 자료 (오래된 것부터). c 는 KRX 정규장 종가."""
    def __init__(self, code, name, market, d, c, h, l, v):
        self.code, self.name, self.market = code, name, market
        self.d, self.c, self.h, self.l, self.v = d, c, h, l, v

    def upto(self, t):
        return Stock(self.code, self.name, self.market, self.d[:t], self.c[:t], self.h[:t], self.l[:t], self.v[:t])


def rng(h, l):
    return (h - l) / ((h + l) / 2) if h > 0 and l > 0 else 0.0


def level(q, k, th):
    """k일 전 종가 대비 th 상승하는 가격. 자료가 모자라면 None"""
    return q.c[-k] * (1 + th) if len(q.c) >= k and q.c[-k] > 0 else None


def high15(q):
    return max(q.c[-14:]) if q.c else 0


def index_mult(idx, k, mult):
    """같은 기간 지수 상승률의 mult 배 (지수가 내렸으면 0). idx: 어제까지 종가 목록 + 현재값"""
    if len(idx) <= k:
        return 0.0
    return max(0.0, (idx[-1] / idx[-1 - k] - 1) * mult)


def year_excess(q, price, idx):
    """최근 1년(약 245거래일) 지수 초과 상승률. 자료가 1년이 안 되면 None"""
    k = 245
    if len(q.c) < k or len(idx) <= k or q.c[-k] <= 0:
        return None
    return price / q.c[-k] - idx[-1] / idx[-1 - k]


def notice_types(q, price):
    """이 가격이 종가일 때 해당하는 투자경고 지정예고 유형"""
    if price < high15(q):
        return []
    r = []
    for nm, k, th in (("초단기", 3, 1.0), ("단기", 5, .6), ("중장기", 15, 1.0)):
        x = level(q, k, th)
        if x and price >= x - EPS:
            r.append(nm)
    if not r:
        for nm, k, th in (("단기·계좌", 5, .45), ("중장기·계좌", 15, .75)):
            x = level(q, k, th)
            if x and price >= x - EPS:
                r.append(nm)
    return r


def R(kind, status, target=None, why="", sure=True, need=None, prob=None):
    return dict(kind=kind, status=status, target=target, why=why, sure=sure, need=need or [], prob=prob)


def by_prob(r, p):
    """거래소만 아는 계좌 요건이 남은 결과에 예상 확률을 붙인다"""
    r["prob"], r["sure"] = round(p * 100), False
    r["status"] = HIGH if r["prob"] >= MIN_PROB else MAYBE if p >= .2 else LOW
    return r


def _by_price(kind, price, target, why, near, sure=True):
    if price >= target - EPS:
        return R(kind, HIT if sure else MAYBE, target, why, sure)
    return R(kind, NEAR if target / price - 1 <= near else NO, target, why, sure)


def warn_notice(q, price, caution_days, top100, near, idx=()):
    """투자경고 지정예고 (다음 날 투자주의종목으로 공표)"""
    if top100 or not q.c:
        return []
    hi, out, c = high15(q), [], []
    for nm, k, th in (("3일 100%", 3, 1.0), ("5일 60%", 5, .6), ("15일 100%", 15, 1.0)):
        x = level(q, k, th)
        if x:
            c.append((up_tick(max(x, hi)), nm))
    x = level(q, 15, .75)
    if x and caution_days >= 5:
        c.append((up_tick(max(x, hi)), "15일 75% + 투자주의 5일 이상"))
    if c:
        t, nm = min(c)
        out.append(_by_price("투자경고 지정예고", price, t, nm + " 상승, 15일 최고 종가", near))
    if not out or out[0]["status"] != HIT:
        c = [(up_tick(max(x, hi)), nm) for nm, x in (("5일 45%", level(q, 5, .45)), ("15일 75%", level(q, 15, .75))) if x]
        if c:
            t, nm = min(c)
            r = _by_price("투자경고 지정예고", price, t, nm + " 상승, 15일 최고 종가", 0, sure=False)
            if r["status"] == MAYBE:
                out.append(r)
        y = year_excess(q, price, idx)
        if len(out) < 2 and y is not None and y >= 2 and price >= hi:
            out.append(R("투자경고 지정예고", MAYBE, up_tick(hi), "1년 지수 초과상승 200%, 15일 최고 종가", False))
    return out


def warn_designate(q, price, types, idx, top100, near, risk=False):
    """투자경고(또는 투자위험) 지정: 지정예고 후 10일 이내"""
    if top100 and not risk:
        return []
    kind = "투자위험 지정" if risk else "투자경고 지정"
    hi, c, m = high15(q), [], []
    def add(lst, k, th, mult, nm):
        x = level(q, k, th)
        if x:
            g = max(th, index_mult(idx, k, mult)) if mult else th
            lst.append((up_tick(max(level(q, k, g), hi)), nm))
    if "초단기" in types:
        add(c, 3, .45 if risk else 1.0, 5, "3일 45%" if risk else "3일 100%")
    if "단기" in types or "중장기" in types:
        add(c, 5, .6, 5, "5일 60%")
    if "중장기" in types:
        add(c, 15, 1.0, 3, "15일 100%")
    if "반복" in types:
        add(c, 15, .75, 3, "15일 75%")
    # 단기·중장기 예고는 계좌 요건 예고를 겸하는 경우가 있어 45%/75% 도 함께 본다
    if "단기·계좌" in types or "단기" in types:
        add(m, 5, .45, 0, "5일 45%")
    if "중장기·계좌" in types or "중장기" in types:
        add(m, 15, .75, 0, "15일 75%")
    if "초장기·계좌" in types:
        m.append((up_tick(hi), "1년 초과상승 200% 유지 시"))
    out = []
    if c:
        t, nm = min(c)
        out.append(_by_price(kind, price, t, "예고 후 " + nm + " 상승, 15일 최고 종가, 지수 대비 배수", near))
    if m and not (out and (out[0]["status"] == HIT or min(m)[0] >= out[0]["target"])):
        t, nm = min(m)
        out.append(_by_price(kind, price, t, "예고 후 " + nm + ", 15일 최고 종가", near, sure=False))
    return out


def warn_redesignate(q, price, before_warn, before_release, near):
    """해제 후 10일 이내 재지정"""
    x = level(q, 2, .4)
    if not x:
        return []
    t = max(up_tick(x), over_tick(before_warn), over_tick(before_release))
    return [_by_price("투자경고 재지정", price, t, "해제 후 2일 40% 상승, 지정·해제 전일 종가 초과", near)]


def warn_halt(q, price, before_warn, days, done, near):
    """투자경고 종목의 매매거래정지 예고와 1일 정지. days: 오늘이 지정 며칠째인지, done: 이미 1회 정지됨"""
    if done or not q.c:
        return []
    out, floor = [], max(over_tick(before_warn), over_tick(q.c[-1]))
    x = level(q, 2, .4)
    if days >= 2 and x:                      # 지정 전일 종가부터 2일을 센다
        out.append(_by_price("매매정지", price, max(up_tick(x), floor), "투자경고 중 2일 40% 상승 → 다음 날 1일 정지", near))
    if not out or out[0]["status"] != HIT:   # 내일 상한가면 2일 40% 가 되는 가격
        out.append(_by_price("매매정지 예고", price, max(up_tick(q.c[-1] * 1.4 / 1.3), floor),
                             "내일 더 오르면 2일 40%가 될 수 있음 → 정지 예고 공시", near))
    return out


def risk_halt(q, price, before_risk, days_since, near):
    """투자위험 종목: 3일 연속 지정 전일·직전일보다 높으면 1일 정지"""
    if len(q.c) < 3 or days_since < 2:
        return []
    ok = lambda i: q.c[i] > before_risk and q.c[i] > q.c[i - 1]
    if ok(-1) and ok(-2):
        t = over_tick(max(before_risk, q.c[-1]))
        return [_by_price("매매정지", price, t, "투자위험 중 3일 연속 상승 → 다음 날 1일 정지", near)]
    return []


def risk_notice(q, price, days_since_warn, near):
    """투자경고 종목의 투자위험 지정예고. days_since_warn: 오늘이 지정일부터 며칠째인지"""
    hi, c = high15(q), []
    for nm, k, th, mn in (("3일 45%", 3, .45, 3), ("5일 60%", 5, .6, 5), ("15일 100%", 15, 1.0, 15)):
        x = level(q, k, th)
        if x and days_since_warn >= mn:
            c.append((up_tick(max(x, hi)), nm))
    if not c:
        return []
    t, nm = min(c)
    return [_by_price("투자위험 지정예고", price, t, nm + " 상승, 15일 최고 종가", near)]


# ---------------------------------------------------------------- 단기과열
def oh_base(q):
    """직전 40거래일 평균 (종가, 거래량, 변동성)"""
    if len(q.c) < 40:
        return None
    return (sum(q.c[-40:]) / 40, sum(q.v[-40:]) / 40,
            sum(rng(h, l) for h, l in zip(q.h[-40:], q.l[-40:])) / 40)


def oh_met(q, price, high, low, vol):
    """단기과열 ①주가 ②회전율 ③변동성. 회전율은 상장주식수가 같다고 보고 거래량 비율로 계산"""
    b = oh_base(q)
    if not b or not b[0] or not b[1] or not b[2]:
        return None
    pr = price / b[0]
    tv = (vol + q.v[-1]) / 2 / b[1]
    vr = (rng(high, low) + rng(q.h[-1], q.l[-1])) / 2 / b[2]
    return pr, tv, vr


def oh_ok(m):
    return bool(m) and m[0] >= 1.3 - EPS and m[1] >= 6 - EPS and m[2] >= 1.5 - EPS


def oh_state(q, blocked=lambda d: False, known=None):
    """어제까지의 자료로 단기과열 진행 단계를 재현.
    반환: (단계, 기준 종가, 남은 거래일)  단계: '' | '적출' | '예고' | '지정'
    known: {날짜: '예고'|'지정'|'연장'} 거래소 공시가 있으면 계산값보다 우선"""
    first = notice = None
    desig_until = -1
    n = len(q.d)
    log = []
    for t in range(max(40, n - 45), n):
        d = q.d[t]
        k = known.get(d) if known is not None else None
        if k == "예고":
            notice, first = t, None
            log.append((d, "예고"))
            continue
        if k in ("지정", "연장"):
            desig_until, notice, first = t + 3, None, None
            log.append((d, k))
            continue
        if t <= desig_until or blocked(d):
            if blocked(d):
                first = notice = None
            continue
        if notice is not None and t - notice > 10:
            notice = None
        if first is not None and t - first > 10:
            first = None
        p = q.upto(t)
        if not oh_ok(oh_met(p, q.c[t], q.h[t], q.l[t], q.v[t])):
            continue
        up = q.c[t] > q.c[t - 1]
        if notice is not None:
            if up and q.c[t] > q.c[notice] and known is None:
                desig_until, notice, first = t + 3, None, None
                log.append((d, "지정"))
        elif first is not None:
            if up and q.c[t] > q.c[first] and known is None:
                notice, first = t, None
                log.append((d, "예고"))
        else:
            first = t
    if n <= desig_until:                       # 0 이면 오늘이 지정 종료일
        return "지정", q.c[desig_until - 3], desig_until - n, log
    if notice is not None and n - notice <= 10:
        return "예고", q.c[notice], 10 - (n - notice), log
    if first is not None and n - first <= 10:
        return "적출", q.c[first], 10 - (n - first), log
    return "", 0, 0, log


def overheat(q, price, high, low, vol, stage, ref, top100, near):
    """단기과열 예고/지정. 거래량·변동성은 장중 누적이라 한 번 채우면 유지되고, 가격만 되돌 수 있다"""
    if stage not in ("적출", "예고"):
        return []
    if stage == "예고" and top100:
        return []
    m = oh_met(q, price, high, low, vol)
    if not m:
        return []
    kind = "단기과열 지정예고" if stage == "적출" else "단기과열 지정"
    b = oh_base(q)
    t = max(up_tick(b[0] * 1.3), over_tick(q.c[-1]), over_tick(ref))
    need = []
    if m[1] < 6 - EPS:
        need.append("거래량 %s주 더 필요" % format(int(math.ceil(12 * b[1] - q.v[-1] - vol)), ","))
    if m[2] < 1.5 - EPS:
        need.append("일중 변동폭 %.1f%%까지 필요 (현재 %.1f%%)" % ((3 * b[2] - rng(q.h[-1], q.l[-1])) * 100, rng(high, low) * 100))
    why = "주가 %.0f%%/130%%, 회전율 %.0f%%/600%%, 변동성 %.0f%%/150%%" % (m[0] * 100, m[1] * 100, m[2] * 100)
    r = _by_price(kind, price, t, why, near)
    r["need"] = need
    if need and r["status"] == HIT:
        r["status"] = NEAR if m[1] >= 4.5 and m[2] >= 1.2 else NO
    elif need and r["status"] == NEAR and (m[1] < 4.5 or m[2] < 1.2):
        r["status"] = NO
    return [r]


def overheat_extend(price, before, near):
    """지정 종료일 종가가 지정 전일보다 20% 이상 높으면 3일 연장"""
    return [_by_price("단기과열 연장", price, up_tick(before * 1.2), "지정 전일 종가 대비 20% 이상", near)] if before else []


def gap(pref, common):
    return pref / common - 1 if common else 0


def overheat_gap(price, common, stage, near):
    """종류주식 괴리율 50% 초과"""
    kind = {"": "단기과열(괴리율) 적출", "적출": "단기과열(괴리율) 지정예고", "예고": "단기과열(괴리율) 지정", "종료일": "단기과열(괴리율) 연장"}.get(stage)
    if not kind or not common:
        return []
    return [_by_price(kind, price, over_tick(common * 1.5), "보통주 대비 괴리율 %.0f%%/50%%" % (gap(price, common) * 100), near)]


# ---------------------------------------------------------------- 계좌 요건이 있는 유형의 예상 확률
# 2026-08-11 ~ 12-22 의 실제 공시로 맞춘 로지스틱 회귀 계수.
# 투자주의: 가격·거래량 요건을 채운 13,991건(지정 1,584건). 11/16 이후를 빼고 맞춰 그 기간으로 시험했을 때 AUC 0.93
# 투자경고 지정예고(계좌형): 412건(예고 68건), 같은 방식의 시험에서 AUC 0.77
W_CAUTION = [5.66591, 2.41085, 5.26338, -0.52797, -1.6264, -2.89111, -0.31299, 4.17517, -0.64117, -0.07958, -0.41172, -0.19215, 0.07717, -1.1883, 1.75836, 0.54473, 1.75953, 0.28487, -8.05261, -1.28291, -0.07147]
W_WARN = [-5.30616, 4.7815, -1.32857, -0.04913, -0.21566, 8.38841, 0.15194, 0.72714, -6.10271, -0.07811]
# 예고 중인 종목이 계좌 요건만 남겼을 때 실제로 지정된 비율 (2026-08-11 ~ 12-22)
P_YEAR_DESIGNATE = .70      # 1년 초과상승 유형: 53건 중 37건
P_ACCT_DESIGNATE = .32      # 예고도 계좌 요건으로 받은 경우: 31건 중 10건
P_PRICE_DESIGNATE = .10     # 예고는 가격 요건으로 받은 경우: 29건 중 2건


def _logit(w, x):
    z = sum(a * float(b) for a, b in zip(w, x))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def _lg(x):
    return math.log(max(x, 1e-9))


def caution(q, price, high, low, vol, idx, shares, y1, y5):
    """투자주의(소수계좌·특정계좌·15일 상승·단일계좌·상한가잔량) 지정 확률.
    shares 상장주식수, y1/y5: 어제/최근 5일에 같은 부류로 지정된 횟수"""
    if len(q.c) < 20 or not shares or min(q.c[-15:]) <= 0:
        return []
    r1, r3, r15 = price / q.c[-1] - 1, price / q.c[-3] - 1, price / q.c[-15] - 1
    mk = idx[-1] / idx[-4] - 1 if len(idx) > 3 else 0
    av = (vol + sum(q.v[-2:])) / 3
    need = .25 if (mk >= .08 and r3 > 0) or (mk <= -.08 and r3 < 0) else .15
    a, b, c, d = abs(r3) >= need - EPS and av >= 30000, r15 >= .75 - EPS, abs(r1) >= .05 - EPS and vol >= .02 * shares, r1 >= .29
    if not (a or b or c or d):
        t = up_tick(q.c[-3] * (1 + need))
        return [R("투자주의", NO, t if t > price else None, "3일 %+.1f%%, 15일 %+.1f%%. 가격·거래량 요건 전" % (r3 * 100, r15 * 100), False)]
    x = [1, a, b, c, d, min(abs(r3), 1.5), r3 < 0, min(abs(r1), .3), _lg(av / shares), _lg(vol / shares) - _lg(av / shares), _lg(av * price),
         _lg(shares * price), _lg((av + 1) / (sum(q.v[-20:]) / 20 + 1)), min(rng(high, low), .6), price / high if high else 1,
         price >= high15(q), y1 > 0, min(y5, 5), 0, max(-.5, min(r15, 2)), q.market == "KOSPI"]
    why = [n for n, k in (("소수계좌: 3일 %+.0f%%" % (r3 * 100), a), ("15일 상승: %+.0f%%" % (r15 * 100), b),
                          ("단일계좌: 당일 %+.0f%%" % (r1 * 100), c), ("상한가 잔량", d)) if k]
    if y1:
        why.append("어제도 지정")
    return [by_prob(R("투자주의", MAYBE, None, ", ".join(why)), _logit(W_CAUTION, x))]


def warn_prob(q, price, high, vol, shares, y1, y5):
    """투자경고 지정예고 중 계좌 요건이 있는 유형(5일 45%, 15일 75%)의 확률"""
    if len(q.c) < 15 or not shares:
        return .16
    av = (vol + sum(q.v[-2:])) / 3
    return _logit(W_WARN, [1, min(price / q.c[-5] - 1, 1), min(price / q.c[-15] - 1, 1.2), _lg(av / shares), _lg(shares * price),
                           price / high if high else 1, y1 > 0, min(y5, 5), min(price / q.c[-1] - 1, .3), q.market == "KOSPI"])
