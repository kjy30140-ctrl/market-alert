# -*- coding: utf-8 -*-
"""수집한 자료를 규정에 대입해 종목별 결과를 만든다."""
import bisect
import rules as K
import data as D

NONE = dict(notice=set(), caution=set(), release=set(), warn=[], risk=[], halt=set(), oh={}, ohgap={}, acct=[], yearban="")

P_YEAR = .15       # 1년 초과상승 200% 유형이 가격을 채웠을 때 지정예고된 대략의 비율 (최근 8거래일 17건 중 3건)


class Engine:
    """하루 동안 변하지 않는 준비 자료 + 장중 현재가 평가"""
    def __init__(self, day, L, H, idx, near):
        self.day, self.L, self.H, self.idx, self.near = day, L, H, idx, near
        self.pr, self.E, self.state = {}, {}, {}
        self.Q = {c: D.to_stock(c, L[c], H[c], []) for c in L if H.get(c)}
        self.cal = [d for d, _ in idx["KOSPI"]] + [day]
        self.top = set(sorted(L, key=lambda c: -L[c]["cap"])[:100])

    def add(self, c, rows):
        self.H[c] = rows
        self.Q[c] = D.to_stock(c, self.L[c], rows, [])

    def next_day(self, d):
        """d 다음 거래일. 오늘 이후는 달력을 모르므로 항상 오늘보다 큰 값을 준다"""
        i = bisect.bisect_right(self.cal, d)
        return self.cal[i] if i < len(self.cal) else "99990101"

    # -- 날짜
    def ago(self, d):
        """d 가 오늘로부터 몇 거래일 전인지 (오늘 0)"""
        return len(self.cal) - 1 - bisect.bisect_left(self.cal, d)

    def prev_close(self, q, d):
        """d 전 거래일의 종가"""
        j = bisect.bisect_left(q.d, d) - 1
        return q.c[j] if j >= 0 else 0

    def active(self, spans):
        for a, b in spans or []:
            if a <= self.day < b:
                return a
        return None

    # -- 공시 상태
    def _state(self, c, q):
        E = self.E.get(c)
        known, E = E is not None, E or NONE      # 공시를 못 받은 종목은 종가로 재계산한 추정 상태를 쓴다
        s = dict(warn=self.active(E["warn"]), risk=self.active(E["risk"]), types=set(), release=None, cdays=0, oh=("", 0, 0), gap="",
                 halt=E["halt"], known=known, yearban=E["yearban"],
                 y1=E["acct"].count(q.d[-1]) if q.d else 0, y5=sum(E["acct"].count(d) for d in q.d[-5:]))
        spans = E["warn"] + E["risk"]
        # 투자경고 지정예고 (최근 10거래일)
        if known:
            nd = [d for d in E["notice"] if d <= self.day and self.ago(d) <= 9]
        else:
            nd = []
            for t in range(max(16, len(q.d) - 10), len(q.d)):
                if K.notice_types(q.upto(t), q.c[t]) and c not in self.top:
                    nd.append(q.d[t + 1] if t + 1 < len(q.d) else self.day)
        for d in nd:
            j = bisect.bisect_left(q.d, d) - 1
            if j > 0:
                s["types"] |= set(K.notice_types(q.upto(j), q.c[j]) or ["초장기·계좌"])
        s["cdays"] = sum(1 for d in E["caution"] if d <= self.day and self.ago(d) <= 14)
        rel = [d for d in E["release"] if d <= self.day and self.ago(d) <= 9]
        if rel and not s["warn"]:
            r = max(rel)
            st = [a for a, b in E["warn"] if a < r]
            if st:
                s["release"] = (self.prev_close(q, max(st)), self.prev_close(q, r))
        # 단기과열
        nxt = {self.cal[i]: self.cal[i + 1] for i in range(len(self.cal) - 1)}
        blocked = lambda d: any(a <= d < b or a <= nxt.get(d, d) < b for a, b in spans)
        s["oh"] = K.oh_state(q, blocked, E["oh"] if known else None)[:3]
        g = E["ohgap"]
        if q.code[-1] != "0":
            s["gap"] = self._gapstate(c, q, g)
        return s

    # -- 이미 지정된 상태 (예측이 아니라 거래소가 공시한 것만)
    def designated(self, c, stop, alert):
        """[[상태, 설명]]. 공시와 시장경보 표시를 둘 다 못 받았으면 None. alert: D.alert() 결과, 못 받았으면 None"""
        E, s, r = self.E.get(c), self.state.get(c), []
        md = lambda d: "%d/%d" % (int(d[4:6]), int(d[6:]))
        left = lambda n: "오늘까지" if n <= 0 else "오늘 빼고 %d거래일 남음" % n
        if stop:
            r.append(["거래정지 중", ""])
        if E is None or not s:
            if alert is None:
                return r or None
            return r + ([[alert + " 종목", ""]] if alert else [])
        recent = lambda k: max([d for d in E.get(k, ()) if d <= self.day and self.ago(d) <= 9], default="")
        level = alert if alert in ("투자경고", "투자위험") else "" if alert is not None else "투자위험" if s["risk"] else "투자경고" if s["warn"] else ""
        since = s["risk"] if level == "투자위험" else s["warn"]
        if level:
            r.append([level + " 종목", md(since) + "부터" if since else ""])
        why = E["why"].get(self.day)
        if why or alert == "투자주의":
            r.append(["투자주의 종목", "오늘 하루" + (": " + ", ".join(dict.fromkeys(why)) if why else "")])
        if level == "투자경고" and recent("risknotice") >= (since or "") and recent("risknotice"):
            r.append(["투자위험 지정예고", md(recent("risknotice"))])
        if not level and recent("notice"):
            r.append(["투자경고 지정예고", "%s 예고, %s" % (md(recent("notice")), left(9 - self.ago(recent("notice"))))])
        if not level and recent("release"):
            r.append(["투자경고 해제", md(recent("release")) + ", 다시 오르면 재지정될 수 있음"])
        if self.day in E["haltnotice"]:
            r.append(["매매거래정지 예고", "오늘 종가가 기준을 넘으면 다음 거래일 하루 정지"])
        if s["oh"][0] in ("예고", "지정") and not level:
            r.append(["단기과열 지정예고" if s["oh"][0] == "예고" else "단기과열 지정 중", left(s["oh"][2])])
        if s["gap"] in ("예고", "지정", "종료일"):
            r.append(["단기과열 지정예고" if s["gap"] == "예고" else "단기과열 지정 중", "우선주 가격 괴리율"])
        return r

    def common(self, c):
        x = c[:5] + "0"
        return x if x != c and x in self.L else None

    def _gapstate(self, c, q, g):
        k = self.common(c)
        if not k or k not in self.Q:
            return None
        if g:
            d = max(g)
            n = self.ago(d)
            if g[d] == "예고":
                return "예고" if n <= 10 else ""
            if n <= 3:
                return "종료일" if n == 3 else "지정"
        o = dict(zip(self.Q[k].d, self.Q[k].c))
        over = [d in o and K.gap(q.c[i], o[d]) > .5 for i, d in enumerate(q.d)][-10:]
        if (not g or self.ago(max(g)) > 10) and (sum(over) >= 3 or all(over[-2:])):
            return None        # 오래 초과했는데도 공시가 없으면 거래소가 제외한 종목(저유동성 등)으로 본다
        return "적출" if any(over) else ""

    # -- 공시와 정밀 종가가 필요한 종목 (오늘 상한가까지 올라도 아무 요건도 못 채우는 종목은 뺀다)
    def candidates(self):
        r = []
        for c, q in self.Q.items():
            if len(q.c) < 3:
                continue
            up = self.L[c]["base"] * 1.3
            f = lambda k, m: len(q.c) >= k and up >= q.c[-k] * m
            if c[-1] != "0" or f(2, 1.38) or f(3, 1.42) or f(5, 1.42) or f(15, 1.7) or up >= min(q.c[-45:]) * 2.2:
                r.append(c)
                continue
            b = K.oh_base(q)
            if b and b[1] and up >= b[0] * 1.28 and any((q.v[-i] + q.v[-i - 1]) / 2 >= b[1] * 4 for i in range(1, 11)):
                r.append(c)
        return r

    def refine(self, c, pr, items):
        """pr: 정밀 종가 자료, items: 공시 목록 (둘 다 못 받았으면 None)"""
        self.pr[c] = pr or []
        if pr:
            self.Q[c] = D.to_stock(c, self.L[c], self.H[c], pr)
        if items is not None:
            self.E[c] = D.parse_notices(items, self.L[c]["name"] if c[-1] != "0" else None, self.next_day)
        self.state[c] = self._state(c, self.Q[c])

    # -- 장중 고저가가 필요한 종목
    def watch(self, L):
        r = []
        for c in list(self.state):
            q = self.Q[c]
            if c in L and self.state[c]["oh"][0] in ("적출", "예고") and not self.state[c]["warn"] and not self.state[c]["risk"]:
                b = K.oh_base(q)
                if b and L[c]["px"] >= b[0] * 1.15:
                    r.append(c)
        return r

    # -- 평가
    def evaluate(self, c, info, live, ixnow, full=False):
        q, s = self.Q.get(c), self.state.get(c)
        if not q or len(q.c) < 3 or info["stop"]:
            return []
        px, near = info["px"], self.near
        idx = [x for _, x in self.idx[q.market]] + [ixnow[q.market]]
        top = c in self.top
        h, l, v = live or (max(px, info["base"]), min(px, info["base"]), info["vol"])
        shares = info["cap"] / px if px else 0
        out = []
        if s["risk"]:
            i = bisect.bisect_left(q.d, s["risk"])
            out += K.risk_halt(q, px, self.prev_close(q, s["risk"]), len(q.d) - i, near)
        elif s["warn"]:
            before = self.prev_close(q, s["warn"])
            n = len(q.d) - bisect.bisect_left(q.d, s["warn"]) + 1
            done = any(x >= s["warn"] and x <= self.day for x in s["halt"])
            out += K.warn_halt(q, px, before, n, done, near)
            out += K.risk_notice(q, px, n, near)
            t = self._risk_types(q, s["warn"])
            if t:
                out += K.warn_designate(q, px, t, idx, top, near, risk=True)
        else:
            des = K.warn_designate(q, px, s["types"], idx, top, near) if s["types"] else []
            if s["release"]:                    # 해제 뒤 10일 안에도 새로 지정예고가 나오면 예고에 따른 지정이 함께 살아 있다
                des = des + K.warn_redesignate(q, px, *s["release"], near)
                des = [r for r in des if r["status"] == K.HIT][:1] or des
            out += des
            if not any(r["status"] == K.HIT for r in des):
                n = K.warn_notice(q, px, s["cdays"], top, near, () if self.day <= s["yearban"] else idx)
                if s["types"]:        # 이미 예고 중이면 새로운 유형으로 다시 예고될 때만
                    n = [r for r in n if r["status"] == K.HIT and set(K.notice_types(q, px)) - s["types"]]
                out += n
            if not any(r["kind"].startswith("투자경고 ") and "예고" not in r["kind"] and r["status"] == K.HIT for r in des):
                out += K.overheat(q, px, h, l, v, *s["oh"][:2], top, near)
                if s["oh"][0] == "지정" and s["oh"][2] == 0:
                    out += K.overheat_extend(px, s["oh"][1], near)
                k = self.common(c)
                if s["gap"] and k and k in info["_L"]:
                    out += K.overheat_gap(px, info["_L"][k]["px"], s["gap"], near)
            out += K.caution(q, px, h, l, v, idx, shares, s["y1"], s["y5"])
        for r in out:
            if r["status"] == K.MAYBE and r["prob"] is None:
                if r["kind"] == "투자경고 지정예고" and "1년" not in r["why"]:
                    K.by_prob(r, K.warn_prob(q, px, h, v, shares, s["y1"], s["y5"]))
                elif r["kind"] == "투자경고 지정예고":
                    K.by_prob(r, P_YEAR)
                else:
                    K.by_prob(r, K.P_YEAR_DESIGNATE if "1년" in r["why"] else
                              K.P_ACCT_DESIGNATE if s["types"] & {"단기·계좌", "중장기·계좌"} else K.P_PRICE_DESIGNATE)
        return out if full else [r for r in out if r["status"] not in (K.NO, K.LOW)]

    def _risk_types(self, q, since):
        """투자경고 상태에서 최근 10일 안에 투자위험 예고 요건을 채웠는지 (종가로 재계산)"""
        r = set()
        i0 = bisect.bisect_left(q.d, since)
        for t in range(max(i0, len(q.d) - 10), len(q.d)):
            for x in K.risk_notice(q.upto(t), q.c[t], t - i0 + 1, 0):
                if x["status"] == K.HIT:
                    r.add({"3": "초단기", "5": "단기", "1": "중장기"}[x["why"][0]])
        return r
