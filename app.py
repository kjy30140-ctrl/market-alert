# -*- coding: utf-8 -*-
"""시장경보 예측기: 장중 시세를 거래소 지정 요건에 대입해 PC 화면(브라우저)과 텔레그램으로 알려준다."""
import json, os, re, socket, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request, webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dart as DT
import owner as OW
import data as D
import capital as C
import engine as G
import plan as P
import rules as K
import update as U

PORT = 8765
CONF = os.path.join(HERE, "settings.json")
CACHE = os.path.join(HERE, "cache")
DEFAULT = dict(token="", chat="", chat_name="", interval=60, near=5, tg_on=True, tg_live=True, tg_1520=True, tg_close=True, tg_notice=True, tg_all=True, tg_plan=True, tg_pre=True, tg_low=False, prob=80, scope="watch", watch=[], my_theme={})

TG = ("tg_on", "tg_live", "tg_1520", "tg_close", "tg_notice", "tg_all", "tg_plan", "tg_pre", "tg_low")      # 텔레그램 알림을 켜고 끄는 설정


def load_conf():
    c = dict(DEFAULT)
    try:
        with open(CONF, encoding="utf-8") as f:
            c.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not re.fullmatch(r"-?\d+", str(c["chat"])):       # 텔레그램 아이디(@이름)로는 보낼 수 없다
        c["chat"] = c["chat_name"] = ""
    if c["prob"] not in range(10, 100, 10):
        c["prob"] = DEFAULT["prob"]
    K.MIN_PROB = c["prob"]
    return c


def save_conf(c):
    with open(CONF + ".tmp", "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
    os.replace(CONF + ".tmp", CONF)


class Telegram:
    def __init__(self, conf):
        self.conf = conf
        self.seen = None                        # 마지막으로 말을 건 대화방 (id, 이름, 받은 시각)
        self.bot, self.err, self.until = "", "", 0      # 봇 아이디, 받기 오류, 연결 대기 마감 시각
        self.kick = threading.Event()           # 오류 뒤 쉬는 중이면 바로 다시 시도
        self.lock = threading.Lock()

    def call(self, method, wait=12, **p):
        u = "https://api.telegram.org/bot%s/%s" % (self.conf["token"], method)
        try:
            with urllib.request.urlopen(u, urllib.parse.urlencode(p).encode(), timeout=wait) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read())
            except ValueError:
                return dict(ok=False, description="HTTP %s" % e.code)
        except Exception as e:          # 오류 문구에 토큰이 섞이지 않게 종류만 남긴다
            return dict(ok=False, description="연결 실패 (%s)" % type(e).__name__)

    def send(self, text):
        if not (self.conf["token"] and self.conf["chat"]):
            return dict(ok=False, description="먼저 봇 토큰을 저장하고 \"텔레그램 연결\"을 누르세요")
        r = dict(ok=True)
        while text:
            cut = text if len(text) <= 3900 else text[:text.rfind("\n", 0, 3900)]
            r = self.call("sendMessage", chat_id=self.conf["chat"], text=cut, disable_web_page_preview="true")
            if not r.get("ok"):
                break
            text = text[len(cut):].lstrip("\n")
        return r

    def link(self):
        """화면에서 연결을 누름: 방금 말을 건 대화가 있으면 바로, 없으면 3분 동안 기다려 연결한다"""
        self.until = time.time() + 180
        self.kick.set()
        self.try_link()

    def try_link(self):
        with self.lock:
            s = self.seen
            if not s or time.time() > self.until or time.time() - s[2] > 600:
                return False
            self.until = 0
            self.conf["chat"], self.conf["chat_name"] = s[0], s[1]
            save_conf(self.conf)
        self.send("시장경보 예측기와 연결되었습니다. 종목명을 보내면 지금 결과를 알려드립니다.")
        return True


def korean(r):
    """텔레그램 오류를 무엇을 해야 하는지로 바꾼다"""
    d = str(r.get("description", "실패"))
    x = d.lower()
    if "webhook" in x:
        return "이 봇은 다른 서비스에 연결돼 있어 메시지를 받을 수 없습니다. @BotFather 에서 새 봇을 만들어 그 토큰을 넣으세요."
    if "conflict" in x:
        return "같은 봇을 쓰는 프로그램이 하나 더 켜져 있습니다. 다른 PC나 다른 폴더에서 켜 둔 프로그램을 끄세요."
    if "unauthorized" in x or x == "not found":
        return "봇 토큰이 맞지 않습니다. @BotFather 가 준 토큰을 다시 넣고 저장하세요."
    if "chat not found" in x:
        return "연결된 대화를 찾을 수 없습니다. \"텔레그램 연결\"을 다시 누르세요."
    if "blocked" in x:
        return "텔레그램에서 봇이 차단돼 있습니다. 봇 대화창에서 차단을 풀고 다시 시도하세요."
    return d


HELP = """종목명이나 종목코드를 보내면 지금 결과를 알려드립니다.
예: 소마젠

자세히 소마젠 - 나머지 요건과 기준가까지
추가 소마젠 - 관심종목에 넣기
빼기 소마젠 - 관심종목에서 빼기
목록 - 관심종목 전체 결과
일정 - 관심종목의 다가오는 일정"""


class Bot(threading.Thread):
    """텔레그램으로 온 질문에 답한다. 설정에 저장된 대화방의 메시지만 처리한다."""
    def __init__(self, mon):
        super().__init__(daemon=True)
        self.m, self.tg, self.offset, self.token = mon, mon.tg, None, ""

    def run(self):
        while True:
            try:
                wait = self.step()
            except Exception:
                traceback.print_exc()
                wait = 10
            self.tg.kick.wait(wait)
            self.tg.kick.clear()

    def step(self):
        c = self.m.conf
        if not c["token"]:
            return 3
        if c["token"] != self.token:
            tok, self.token, self.offset = c["token"], "", None
            self.tg.seen, self.tg.bot = None, ""
            r = self.tg.call("getMe")
            if tok != c["token"]:
                return 0
            if not r.get("ok"):
                return self.fail(r)
            self.token, self.tg.bot = tok, r["result"].get("username", "")
        p = dict(timeout=10, allowed_updates='["message"]')
        if self.offset is not None:
            p["offset"] = self.offset
        r = self.tg.call("getUpdates", wait=25, **p)
        if self.token != c["token"]:            # 기다리는 사이 토큰이 바뀌었으면 버린다
            return 0
        if not r.get("ok"):
            return self.fail(r)
        self.tg.err = ""
        for u in r.get("result", []):
            self.offset = u["update_id"] + 1
            x = u.get("message") or {}
            who = x.get("chat") or {}
            chat, text = str(who.get("id", "")), (x.get("text") or "").strip()
            if not chat:
                continue
            self.tg.seen = (chat, who.get("title") or " ".join(filter(None, (who.get("first_name"), who.get("last_name")))) or chat, x.get("date", 0))
            if self.tg.try_link():
                continue
            if not c["chat"] and time.time() - x.get("date", 0) < 300:
                self.tg.call("sendMessage", chat_id=chat, text="메시지를 받았습니다. PC 화면의 텔레그램 설정에서 \"텔레그램 연결\"을 누르면 연결됩니다.")
                continue
            if chat != str(c["chat"]) or not text or time.time() - x.get("date", 0) > 300:
                continue
            try:
                a = self.answer(text)
            except Exception:
                traceback.print_exc()
                a = "계산하지 못했습니다. 잠시 뒤 다시 보내 주세요."
            self.tg.send(a)
        return 0

    def fail(self, r):
        self.tg.err = korean(r)
        return 15

    def answer(self, text):
        m = self.m
        w = text.lstrip("/").split(None, 1)
        if text.startswith("/start") or w[:1] in (["도움말"], ["help"]) or not w:
            return HELP
        if not m.eng or not m.ix:
            return "자료를 준비하고 있습니다. 잠시 뒤 다시 보내 주세요."
        if text.lstrip("/") in ("목록", "관심종목"):
            L = [("■ %s\n\n" % g if m.themes.ready or g != "테마 없음" else "") + "\n\n".join(self.show(x) for c in cs for x in m.lookup(c)[:1]) for g, cs in m.themes.group(m.conf["watch"])]
            return "\n\n".join(L) or "관심종목이 없습니다. \"추가 종목명\"으로 넣을 수 있습니다."
        if text.lstrip("/") == "일정":
            return m.plan.show()
        cmd, word = (w[0], w[1]) if len(w) == 2 and w[0] in ("추가", "빼기", "삭제", "자세히") else ("", text.lstrip("/"))
        hit = m.search(word)
        if not hit:
            return "\"%s\" 종목을 찾지 못했습니다. 코넥스, ETF 는 지원하지 않습니다." % word[:30]
        key = word.replace(" ", "").upper()
        if len(hit) > 1 and key not in (hit[0], m.L[hit[0]]["name"].replace(" ", "").upper()):
            return "여러 종목이 있습니다. 하나를 골라 보내 주세요.\n" + "\n".join("%s %s" % (m.L[c]["name"], c) for c in hit[:10])
        c, name = hit[0], m.L[hit[0]]["name"]
        if cmd in ("추가", "빼기", "삭제"):
            m.set_watch(c, cmd == "추가")
            return name + (" 관심종목에 넣었습니다." if cmd == "추가" else " 관심종목에서 뺐습니다.")
        return self.show(m.lookup(c)[0], cmd == "자세히")

    def show(self, x, full=False):
        out = ["%s (%s) %s원 %+.2f%%" % (x["name"], x["code"], format(x["px"], ","), x["chg"])]
        t = [n for n, _ in x["themes"]]
        if t:
            out.append("테마: " + ", ".join(t if full else t[:6]) + (" 외 %d개" % (len(t) - 6) if len(t) > 6 and not full else ""))
        elif self.m.themes.ready:
            out.append("테마: 없음")
        if x["now"] is None:
            out.append("이미 지정된 상태: 거래소 공시를 받지 못해 확인하지 못했습니다")
        else:
            out.append("이미 지정된 상태:" + ("".join("\n· " + n + (" (%s)" % t if t else "") + "".join("\n  " + g for g in L) for n, t, L in x["now"]) or " 없음"))
        out.append("오늘 종가 기준 예측:")
        hi = [r for r in x["rows"] if r["status"] in (K.HIT, K.HIGH)]
        lo = [r for r in x["rows"] if r not in hi]
        def line(r):
            t = "[%s%s] %s" % (r["status"], "" if r["prob"] is None else " %d%%" % r["prob"], r["kind"])
            if r["target"]:
                t += "\n  기준가 %s원" % format(r["target"], ",") + (" (%+.1f%%)" % r["gap"] if r["gap"] > 0 else "")
            return t + "".join("\n  " + n for n in r["need"])
        out += [line(r) for r in hi] or ["지금 가격으로는 지정 가능성이 높은 요건이 없습니다."]
        if full:
            out += [line(r) for r in lo]
        elif lo and not hi:
            out.append("기준가를 보려면: 자세히 " + x["name"])
        return "\n".join(out)


def group(kind):
    return "주의" if kind.startswith("투자주의") else "정지" if "정지" in kind else "과열" if "과열" in kind else "경고"


class Monitor(threading.Thread):
    def __init__(self, conf):
        super().__init__(daemon=True)
        self.conf, self.tg, self.lock = conf, Telegram(conf), threading.Lock()
        self.pool = ThreadPoolExecutor(12)
        self.eng, self.L, self.live, self.ix = None, {}, {}, {}
        self.alerts, self.now = {}, {}          # 시장경보 표시(하루 한 번 받음), 관심종목의 이미 지정된 상태
        self.rows = []
        self.st = dict(phase="시작하는 중", done=0, total=0, error="", market="", day="", time="", notice=0)
        self.sent, self.tg_err, self.scope = {}, "", conf["scope"]
        self.quiet, self.themes = False, Themes(conf)
        self.plan = Plan(self)
        self.closed = ("", {})                  # 정규장 마감 직후의 가격 (날짜, 종목별 값)
        self.wake = threading.Event()

    def progress(self, phase, done=0, total=0):
        self.st.update(phase=phase, done=done, total=total)

    # -- 준비
    def prepare(self, day):
        self.progress("지수 받는 중")
        idx = D.index_series(day)
        only = self.conf["scope"] == "watch"
        want = {c: self.L[c] for c in self.with_common(self.conf["watch"])} if only else self.L
        H = D.history(want, day, CACHE, self.progress) if want else {}
        H = {c: r for c, r in H.items() if c in want}
        if len(H) < len(want) * .9:
            raise RuntimeError("일봉 자료를 충분히 받지 못했습니다")
        self.progress("요건 계산 중")
        eng = G.Engine(day, dict(self.L), H, idx, self.conf["near"] / 100)
        self.refine(eng, list(eng.Q) if only else eng.candidates())
        self.scope = self.conf["scope"]
        self.eng, self.st["day"] = eng, day
        self.load_sent(day)

    def with_common(self, codes):
        """종류주식은 괴리율 계산에 보통주도 필요하다"""
        return {x for c in codes for x in (c, c[:5] + "0") if x in self.L}

    def ensure(self, eng, c):
        """아직 준비하지 않은 종목을 그 자리에서 준비"""
        for x in sorted(self.with_common([c]), key=lambda x: x == c):
            if x not in eng.Q:
                try:
                    eng.add(x, [r for r in D.fchart(x, 262) if r[0] < eng.day])
                except Exception:
                    continue
            if x not in eng.pr:
                eng.refine(*self.detail(eng, x))

    def designated(self, eng, c):
        k = (eng.day, c)
        if k not in self.alerts:
            try:
                self.alerts[k] = D.alert(c)
            except Exception:
                pass                            # 다음 번에 다시 받는다
        i = self.L[c]
        return eng.designated(c, i["stop"], self.alerts.get(k), eng.levels(c, dict(i, _L=self.L), self.live.get(c), self.ix) if self.ix else None)

    def detail(self, eng, c):
        """한 종목의 정밀 종가와 거래소 공시"""
        pr = it = None
        try:
            pr = D.prices(c)
            it = D.notices(c[:5] + "0" if eng.common(c) else c)
        except Exception:
            pass
        return c, pr, it

    def refine(self, eng, todo):
        bad = 0
        for n, (c, p, it) in enumerate(self.pool.map(lambda c: self.detail(eng, c), todo), 1):
            eng.refine(c, p, it)
            bad += it is None
            if n % 20 == 0:
                self.progress("거래소 공시 확인 중", n, len(todo))
        self.st["notice"] = bad

    # -- 반복
    def run(self):
        while True:
            wait = max(20, int(self.conf["interval"]))
            try:
                wait = self.cycle(wait)
                self.st["error"] = ""
            except Exception as e:
                if type(e).__name__ not in self.st["error"]:      # 같은 오류를 기록에 되풀이하지 않는다
                    traceback.print_exc()
                self.st["error"] = "시세를 받지 못해 다시 시도합니다 (%s)" % type(e).__name__
                wait = 30
            self.wake.wait(wait)
            self.wake.clear()

    def freeze(self, L, status, day, need=None):
        """요건은 15:30 정규장 종가로 따진다. 16시부터 열리는 애프터마켓 가격이 섞이지 않게 정규장 값으로 바꾼다"""
        now = D.now().strftime("%Y%m%d%H:%M")
        if self.closed[0] != day:
            self.closed = (day, {})
        if day == now[:8] and now[8:] < "15:59":
            if status == "CLOSE" and now[8:] >= "15:31":
                self.closed = (day, {c: (i["px"], i["vol"], None) for c, i in L.items()})
            return L, status
        got = self.closed[1]
        def one(c):
            try:
                r = D.regular(c, day)
                return c, r and (r[2], r[3], (r[0], r[1], r[3]))
            except Exception:
                return c, None
        for c, v in self.pool.map(one, [c for c in need or self.conf["watch"] if c in L and c not in got]):     # 마감 뒤에 켰을 때
            if v:
                got[c] = v
        out = {}
        for c, i in L.items():
            v = got.get(c)
            out[c] = dict(i, px=v[0], vol=v[1], cap=i["cap"] * v[0] / i["px"]) if v else i
            if v and v[2]:
                self.live[c] = v[2]
        return out, "CLOSE" if status == "OPEN" else status

    def cycle(self, wait):
        L, status, day = D.listing(self.pool)
        L, status = self.freeze(L, status, day)
        if not self.eng or self.eng.day != day or self.scope != self.conf["scope"]:
            again, _, _ = D.listing(self.pool)      # 순위가 바뀌는 사이 빠진 종목 보충
            self.L, self.live = {**again, **L}, {c: v[2] for c, v in self.closed[1].items() if v[2]}
            self.prepare(day)
            if self.scope == "all":             # 마감 뒤에 켰으면 화면에 나올 종목도 정규장 종가로 바꾼다
                self.L, status = self.freeze(self.L, status, day, list(self.eng.state))
        else:
            self.L.update({c: i for c, i in L.items()})
        eng = self.eng
        eng.near = self.conf["near"] / 100
        self.ix = D.index_now()
        def one(c):
            try:
                f = D.fchart(c, 1)[-1]          # 거래량은 지난 일봉과 같은 기준(KRX)이어야 한다. 넥스트레이드를 합친 값과 섞지 않는다
                return c, (f[2], f[3], f[5]) if f[0] == day else None
            except Exception:
                return c, self.live.get(c)
        only, w = self.scope == "watch", list(self.conf["watch"])
        for c in w:
            if c in self.L:
                if c not in eng.pr:
                    self.ensure(eng, c)
                elif c not in eng.E:            # 공시를 못 받았던 종목은 다시 시도
                    eng.refine(*self.detail(eng, c))
        self.alerts = {k: v for k, v in list(self.alerts.items()) if k[0] == day}
        after = D.now().strftime("%Y%m%d%H:%M") >= day + "15:59"
        for c, v in self.pool.map(one, [] if after else [c for c in eng.watch(self.L) if not only or c in w]):
            if v:
                self.live[c] = v
        self.now = dict(self.pool.map(lambda c: (c, self.designated(eng, c)), [c for c in w if c in self.L]))
        rows = []
        for c in [c for c in w if c in self.L] if only else list(eng.state):
            i = self.L[c]
            rs = eng.evaluate(c, dict(i, _L=self.L), self.live.get(c), self.ix, full=only)
            if only and not rs:
                why = "거래정지 중" if i["stop"] else "자료를 받지 못했습니다" if c not in eng.state else "시가총액 상위 100위 안이라 투자경고 제외" if c in eng.top else ""
                rs = [K.R("걸릴 수 있는 요건 없음", K.NO, None, why)]
            rows += [self.row(c, i, r) for r in rs]
        rank = {K.HIT: 0, K.HIGH: 1, K.NEAR: 2, K.MAYBE: 3, K.LOW: 4, K.NO: 5}
        rows.sort(key=lambda r: (rank[r["status"]], -(r["prob"] or 0), r["gap"] if r["gap"] is not None else 9, r["name"]))
        with self.lock:
            self.rows = rows
        t = D.now()
        self.st.update(phase="감시 중", market=status, time=t.strftime("%H:%M:%S"))
        if status == "PREOPEN":
            return min(wait, 60)
        self.notify(rows, status, day)
        t, left = D.now(), []
        for h, mi in ((15, 20), (15, 32)):          # 정해진 시각의 알림을 늦지 않게
            left.append((t.replace(hour=h, minute=mi, second=2) - t).total_seconds())
        return min([wait if status == "OPEN" else 300] + [x for x in left if x > 0])

    def row(self, c, i, r):
        g = r["target"] / i["px"] - 1 if r["target"] else None
        return dict(r, code=c, name=i["name"], market=i["market"], px=i["px"], chg=round((i["px"] / i["base"] - 1) * 100, 2) if i["base"] else 0,
                    gap=None if g is None else round(g * 100, 2), group=group(r["kind"]))

    # -- 알림: 장중에는 종목과 지정 종류마다, 이미 알린 것보다 확실해졌을 때만. sent 는 텔레그램으로 알린 가장 확실한 단계
    def load_sent(self, day):
        self.sent = {}
        try:
            with open(os.path.join(CACHE, "sent.json"), encoding="utf-8") as f:
                x = json.load(f)
            if x["day"] == day:
                self.sent = {k: v for k, v in x["sent"].items() if self.conf["tg_low"] or v not in (K.NEAR, K.MAYBE)}      # 버전 16까지는 보내지 않은 것도 적었다
        except (OSError, ValueError, KeyError):
            pass

    def notify(self, rows, status, day):
        w = set(self.conf["watch"])
        t = D.now().strftime("%H:%M")
        price = lambda r: "%s원%s" % (format(r["px"], ","), ", 기준가 %s원" % format(r["target"], ",") if r["target"] else "")
        prob = lambda r: ", 예상 확률 %d%%" % r["prob"] if r.get("prob") is not None else ""
        c, today = self.conf, day == D.now().strftime("%Y%m%d")
        mine = [r for r in rows if r["code"] in w]  # 전체 종목을 보고 있어도 텔레그램은 관심종목만
        key, mark = lambda r: r["code"] + "|" + r["kind"], {}
        rank = {K.MAYBE: 1, K.NEAR: 2, K.HIGH: 3, "가능성 높음": 3, K.HIT: 4, "벗어남": 4}      # 벗어남: 버전 16까지 해당으로 알린 뒤 적던 값
        up = lambda k, s: rank.get(s, 0) > rank.get(self.sent.get(k), 0)
        done, msg = "", ""
        if today and w and status == "OPEN" and "15:20" <= t < "15:30" and not self.sent.get("_1520"):
            done = "_1520"
            if c["tg_1520"]:
                now = [r for r in mine if r["status"] in (K.HIT, K.HIGH)]
                L = ["[%s] %s %s\n  현재 %s%s" % (r["status"], r["name"], r["kind"], price(r), prob(r)) for r in now]
                mark = {key(r): r["status"] for r in reversed(now)}     # 같은 종류가 여러 줄이면 앞의 확실한 것
                msg = "[15:20 알림] 지금 가격으로 마감하면 새로 지정될 수 있는 관심종목\n" + ("\n".join(L) or "없음")
        elif today and w and status == "CLOSE" and t >= "15:31" and not self.sent.get("_final"):
            done = "_final"
            if c["tg_close"]:
                L = ["%s %s\n  종가 %s" % (r["name"], r["kind"], price(r)) for r in mine if r["status"] == K.HIT]
                msg = "[마감 알림] 15:30 종가로 공개 요건을 모두 채운 관심종목\n" + ("\n".join(L) + "\n아직 거래소 공시가 나온 것은 아닙니다." if L else "없음")
        quiet, self.quiet = self.quiet, False
        if not msg and c["tg_live"] and status == "OPEN":
            new = {}
            for r in mine:                          # rows 는 확실한 순이라, 같은 종류가 여러 줄이면 가장 확실한 것 하나만
                if up(key(r), r["status"]) and (r["status"] in (K.HIT, K.HIGH) or c["tg_low"] and r["status"] in (K.NEAR, K.MAYBE)):
                    new.setdefault(key(r), r)
            mark = {k: r["status"] for k, r in new.items()}
            L = ["[%s] %s %s\n  현재 %s%s" % (r["status"], r["name"], r["kind"], price(r), prob(r)) for r in new.values() if r["status"] == K.HIT or not quiet]
            if L:
                msg = "%s 현재가로 마감할 경우\n" % t + "\n".join(L)
        good = True
        if not (c["tg_on"] and c["token"] and c["chat"]):
            mark = {}
        elif msg:
            r = self.tg.send(msg)
            good = bool(r.get("ok"))
            self.tg_err = "" if good else korean(r)
        if good:
            if msg and done == "_1520":             # 15:20 알림에 적은 상태를 새 기준으로, 마감까지 더 확실해진 것만 알린다
                self.sent = {}
            self.sent.update({k: s for k, s in mark.items() if up(k, s)})
        if done and good:                       # 못 보냈으면 다음 번에 다시 보낸다
            self.sent[done] = "1"
        os.makedirs(CACHE, exist_ok=True)
        with open(os.path.join(CACHE, "sent.json"), "w", encoding="utf-8") as f:
            json.dump(dict(day=day, sent=self.sent), f, ensure_ascii=False)

    # -- 화면
    def brief(self, c):
        i = self.L.get(c)
        if not i:
            return dict(code=c, name=c, px=None, chg=0, ready=False, now=None)
        return dict(code=c, name=i["name"], px=i["px"], ready=c in self.now, now=self.now.get(c), chg=round((i["px"] / i["base"] - 1) * 100, 2) if i["base"] else 0)

    def search(self, word):
        w = word.replace(" ", "").upper()
        if not w:
            return []
        if w in self.L:
            return [w]
        hit = [c for c, i in list(self.L.items()) if w in i["name"].replace(" ", "").upper()]
        return sorted(hit, key=lambda c: (self.L[c]["name"].replace(" ", "").upper() != w, len(self.L[c]["name"])))

    def set_watch(self, code, on):
        w = [x for x in self.conf["watch"] if x != code]
        if on and code in self.L:
            w.append(code)
        self.conf["watch"] = w
        save_conf(self.conf)
        self.wake.set()

    def lookup(self, word):
        eng = self.eng
        if not eng:
            return []
        hit, out = self.search(word), []
        for c in hit[:8]:
            i = self.L[c]
            if c not in eng.pr:
                self.ensure(eng, c)
            i = self.L[c] = self.freeze({c: i}, "", eng.day, [c])[0][c]
            lv = self.live.get(c)
            if eng.state.get(c, {}).get("oh", ("",))[0] and not lv:
                try:
                    f = D.fchart(c, 1)[-1]
                    if f[0] == eng.day:
                        lv = (f[2], f[3], f[5])
                except Exception:
                    pass
            now = self.designated(eng, c)
            rs = [self.row(c, i, r) for r in eng.evaluate(c, dict(i, _L=self.L), lv, self.ix, full=True)]
            out.append(dict(code=c, name=i["name"], px=i["px"], chg=round((i["px"] / i["base"] - 1) * 100, 2) if i["base"] else 0,
                            now=now, themes=self.themes.get(c), rows=rs, watch=c in self.conf["watch"], top=c in eng.top))
        return out


class Updater(threading.Thread):
    """켤 때와 한 시간마다 새 버전을 확인해 바꾸고 다시 켠다"""
    def __init__(self):
        super().__init__(daemon=True)
        self.version, self.msg, self.wake = U.local()["version"], "", threading.Event()
        self.news = U.news()
        self.auto = bool(U.local().get("source")) and os.environ.get("MARKET_RUN") == "1"

    def run(self):
        while self.auto:
            now = self.wake.is_set()            # 화면에서 직접 누름
            self.wake.clear()
            if now or not "15:00" <= D.now().strftime("%H:%M") < "15:45":       # 마감 직전 알림을 놓치지 않게
                ok = self.once()
            else:
                ok = False
            self.wake.wait(3600 if ok else 600)

    def once(self):
        try:
            new = U.check()
            if new:
                self.msg = "새 버전으로 바꾸는 중입니다"
                print("새 버전 %s 로 바꿉니다." % new["version"])
                U.apply(new)
                os._exit(3)                     # run.py 가 다시 켠다
            self.msg = "%s 확인, 최신 버전입니다" % D.now().strftime("%H:%M")
            return True
        except Exception as e:
            self.msg = "업데이트를 확인하지 못했습니다 (%s). 지금 버전으로 계속 씁니다." % type(e).__name__


class Themes(threading.Thread):
    """네이버 증권 테마 분류. 일주일에 한 번 받아 저장해 둔다"""
    PATH = os.path.join(CACHE, "themes.json")
    WIDE = re.compile("지수|대표주|S7")          # 업종을 가리지 않는 묶음. 다른 테마가 있으면 묶는 기준으로 쓰지 않는다

    def __init__(self, conf):
        super().__init__(daemon=True)
        self.conf = conf                        # conf["my_theme"]: 종목코드 -> 직접 입력한 테마
        self.of, self.size, self.member, self.ready = {}, {}, {}, False      # of: 종목코드 -> [(테마, 이유)] 좁은 테마부터
        self.last = (None, None)

    def run(self):
        at = 0
        try:
            x = json.loads(U.read(self.PATH))
            at = x["at"]
            self.load(x["themes"])
        except (OSError, ValueError, KeyError):
            pass
        while True:
            if time.time() - at > 7 * 86400:
                try:
                    t = D.themes()
                    at = time.time()
                    self.load(t)
                    os.makedirs(CACHE, exist_ok=True)
                    with open(self.PATH, "w", encoding="utf-8") as f:
                        json.dump(dict(at=at, themes=t), f, ensure_ascii=False)
                except Exception as e:
                    print("테마를 받지 못했습니다:", type(e).__name__)
            time.sleep(1800)

    def load(self, t):
        of = {}
        for n, m in sorted(t, key=lambda x: len(x[1])):
            for c, why in m.items():
                of.setdefault(c, []).append((n, why))
        self.size, self.member, self.of, self.ready, self.last = {n: len(m) for n, m in t}, {n: list(m) for n, m in t}, of, True, (None, None)

    def get(self, c):
        auto = self.of.get(c) or self.of.get(c[:5] + "0") or []      # 종류주식은 보통주의 테마
        my = self.conf["my_theme"].get(c)
        if not my:
            return auto
        my = self.match(my, [n for n, _ in auto])
        return [(my, dict(auto).get(my) or "직접 입력한 테마")] + [a for a in auto if a[0] != my]

    def match(self, word, own=()):
        """입력한 이름과 같은 테마가 있으면 그 이름. 띄어쓰기·대소문자는 무시하고, 괄호 앞부분만 같아도 같은 것으로 본다"""
        k = lambda t: re.sub(r"\s", "", t).lower()
        base = lambda t: k(re.sub(r"\(.*?\)", "", t))
        w = k(word)
        same = [t for t in self.size if k(t) == w] or [t for t in self.size if base(t) == w]
        if len(same) > 1:                       # "보안주"처럼 여럿이면 그 종목이 든 테마, 없으면 관심종목이 가장 많이 든 테마
            used = [n for c in self.conf["watch"] for n, _ in self.of.get(c) or self.of.get(c[:5] + "0") or []]
            same = [t for t in same if t in own][:1] or sorted((t for t in same if t in used), key=lambda t: -used.count(t))[:1]
        if same:
            return same[0]
        mine = [t for t in self.conf["my_theme"].values() if k(t) == w]      # 내가 만든 테마끼리는 먼저 쓴 표기로
        return mine[0] if mine else word

    def set(self, code, word):
        word = re.sub(r"\s+", " ", word).strip()[:30]
        my = dict(self.conf["my_theme"])
        my.pop(code, None)
        if word:
            my[code] = word
        self.conf["my_theme"] = my
        save_conf(self.conf)
        self.last = (None, None)

    def rate(self, t, mine, L):
        """테마 등락률(%): 테마에 든 종목 등락률의 단순 평균으로, 네이버 증권에 나오는 값과 같은 방식. 내가 만든 테마는 거기 넣은 관심종목의 평균"""
        a = [L[c]["px"] / L[c]["base"] - 1 for c in self.member.get(t) or mine if c in L and L[c]["base"]]
        return round(sum(a) / len(a) * 100, 2) if a and t != "테마 없음" else None

    def group(self, codes):
        """관심종목을 테마별로 묶는다: 가장 많이 겹치는 테마부터, 같으면 좁은 테마부터. 종목은 한 번만 나온다"""
        key = tuple(codes)
        if self.last[0] == key:
            return self.last[1]
        names = {}
        for c in codes:
            n = [t for t, _ in self.get(c)][:1 if self.conf["my_theme"].get(c) else None]
            names[c] = [t for t in n if not self.WIDE.search(t)] or n
        left, out = list(codes), []
        while left:
            count = {}
            for c in left:
                for t in names[c]:
                    count.setdefault(t, []).append(c)
            if not count:
                out.append(("테마 없음", left))
                break
            t = min(count, key=lambda t: (-len(count[t]), self.size.get(t, 0), t))
            out.append((t, count[t]))
            left = [c for c in left if c not in count[t]]
        if self.ready:
            self.last = (key, out)
        return out


class Notices(threading.Thread):
    """관심종목에 공시가 새로 뜨면 바로 텔레그램으로 알린다. 본 공시 번호를 저장해, 꺼져 있던 동안의 공시도 켤 때 알린다"""
    PATH = os.path.join(CACHE, "notices.json")

    DART = os.path.join(CACHE, "dart.json")

    def __init__(self, mon):
        super().__init__(daemon=True)
        self.m, self.next, self.sums = mon, 0, {}
        try:
            self.d = json.loads(U.read(self.DART))
            self.d["corp"] = {k: v for k, v in self.d["corp"].items() if v}      # 못 찾은 종목은 켤 때마다 다시 찾는다
        except (OSError, ValueError):
            self.d = dict(since="", done=[], corp={}, start={})
        try:
            self.seen = json.loads(U.read(self.PATH))
        except (OSError, ValueError):
            self.seen = {}

    def run(self):
        while True:
            try:
                self.step()
            except Exception as e:
                print("공시 확인 실패:", type(e).__name__)
            try:
                if time.time() >= self.next:
                    self.dart()
            except Exception as e:
                print("DART 확인 실패:", type(e).__name__)
            t = D.now().strftime("%H:%M")       # 지정 공시는 대부분 저녁 8시 무렵에 나온다
            time.sleep(30 if "19:55" <= t < "20:30" else 60 if "06:30" <= t < "22:00" else 600)

    def dart(self):
        """DART 에만 올라오는 공시. since 이후 접수분을 보고, done 에 있는 것은 이미 처리한 것"""
        m, c, d, now = self.m, self.m.conf, self.d, D.now()
        self.next = time.time() + (55 if "07:00" <= now.strftime("%H:%M") < "19:30" else 590)
        stamp = now.strftime("%Y%m%d%H%M")
        if not (c["tg_on"] and c["tg_all"] and c["token"] and c["chat"]):
            d.update(since="", done=[], start={})       # 꺼 둔 동안의 공시는 다시 켜도 보내지 않는다
        elif m.L:
            codes = {}
            for x in list(c["watch"]):              # 우선주는 보통주와 같은 회사
                k = x[:5] + "0" if x[:5] + "0" in m.L else x
                if x in m.L and (k == x or k not in c["watch"]):
                    codes.setdefault(k, x)
            d["since"] = d["since"] or stamp
            for k in codes:
                d["start"].setdefault(k, stamp if d["done"] or d["start"] else d["since"])       # 새로 넣은 종목은 넣은 뒤의 공시부터
                if k not in d["corp"]:
                    try:
                        d["corp"][k] = DT.corp(k)
                    except OSError:
                        pass                        # 다음 번에 다시
            d["start"] = {k: v for k, v in d["start"].items() if k in codes}
            who = {d["corp"][k]: k for k in codes if d["corp"].get(k)}
            rows, done, groups = DT.recent(d["since"], now), set(d["done"]), {}
            for r in rows:
                k = who.get(r[2])
                if k and r[0] not in done and r[1] >= d["start"][k] and DT.wanted(r[0], r[3]):
                    groups.setdefault((k, r[3]), []).append(r)
            if groups:
                r = m.tg.send("[공시]\n" + "\n\n".join("%s: %s" % (m.L[codes[k]]["name"], s) for (k, _), g in groups.items() for s in self.owner(g)))
                m.tg_err = "" if r.get("ok") else korean(r)
                if not r.get("ok"):                 # 못 보냈으면 다음 번에 다시
                    return
            d["since"] = max(d["since"], (now - D.timedelta(minutes=30)).strftime("%Y%m%d%H%M"))      # 목록에 늦게 올라오는 것까지 본다
            d["done"] = [r[0] for r in rows if r[1] >= d["since"]]
        os.makedirs(CACHE, exist_ok=True)
        with open(self.DART, "w", encoding="utf-8") as f:
            json.dump(d, f)

    def owner(self, g):
        """한 회사의 같은 제목 공시들 → 알림 글들. 소유상황·대량보유 보고서는 원문을 읽어 핵심 내용을 넣고, 못 읽으면 링크만 보낸다"""
        if not OW.KIND.search(g[0][3]):
            return [DT.line(g)]
        got, end = [], time.time() + 60         # 요약 때문에 알림이 늦어지지 않게 1분까지만
        for r in g[:12]:
            if self.sums.get(r[0]) is None and time.time() < end:
                try:
                    self.sums[r[0]] = OW.summary(r[0], r[3])
                except Exception as e:
                    print("보고서 요약 실패:", type(e).__name__)
            got.append(self.sums.get(r[0]))
        if len(g) <= 3:
            return [DT.line([r], x and OW.text(x)) for r, x in zip(g, got)]
        some = ["  · " + OW.text(x, False) for x in got if x]
        if some and len(g) > len(some):
            some.append("  · 그 밖에 %d건" % (len(g) - len(some)))
        return [DT.line(g, "\n".join(some))]

    def step(self):
        m, c = self.m, self.m.conf
        codes, new = [x for x in list(c["watch"]) if x in m.L], []
        lists = {}
        for x in codes:
            k = x[:5] + "0" if x[:5] + "0" in m.L else x
            try:
                lists[k] = lists.get(k) or D.disclosures(k)
            except Exception:
                continue
            name = re.sub(r"\s", "", m.L[x]["name"])
            # 시장경보 공시는 보통주와 우선주가 따로 나온다. 나머지는 회사 공시라, 둘 다 관심종목이면 보통주로 한 번만
            mine = [a for a in lists[k] if (a[3] == (name if x[-1] != "0" else "") if a[4] else x == k or k not in codes)]
            old = self.seen.get(x)
            if old is not None and x not in self.seen.get("_all", []):      # 시장경보만 보던 버전에서 온 기록이면 지금까지의 다른 공시는 본 것으로 둔다
                old = old + [a[0] for a in mine if not a[4]]
            self.seen["_all"] = sorted(set(self.seen.get("_all", [])) | {x})
            if old is not None:                 # 처음 보는 종목은 지금까지의 공시를 알리지 않는다
                since = (D.now() - D.timedelta(days=4)).strftime("%Y-%m-%d")
                new += [(x, k, a) for a in mine if a[0] not in old and a[1] >= since]
            self.seen[x] = [a[0] for a in reversed(mine)] if old is None or not [1 for a in mine if a[0] not in old] else old
        for x in [x for x in self.seen if x != "_all" and x not in c["watch"]]:
            del self.seen[x]
        self.seen["_all"] = [x for x in self.seen.get("_all", []) if x in self.seen]
        if new:
            out = [n for n in new if c["tg_all"] or n[2][4] and c["tg_notice"]] if c["tg_on"] and c["token"] and c["chat"] else []
            good = True
            if out:
                out.sort(key=lambda n: n[2][1])
                r = m.tg.send("[공시]\n" + "\n\n".join("%s: %s" % (m.L[x]["name"], D.notice_line(k, a[0], a[1], a[2]) if a[4] else D.other_line(k, a[0], a[1], a[2], m.L[k]["name"] if k in m.L else m.L[x]["name"])) for x, k, a in out))
                good = bool(r.get("ok"))
                m.tg_err = "" if good else korean(r)
            if good:                            # 못 보냈으면 다음 번에 다시
                for x, k, a in new:
                    self.seen[x] = self.seen[x] + [a[0]]
        os.makedirs(CACHE, exist_ok=True)
        with open(self.PATH, "w", encoding="utf-8") as f:
            json.dump({x: v[-120:] for x, v in self.seen.items()}, f)


class Plan(threading.Thread):
    """관심종목의 다가오는 일정. 공시마다 한 번만 읽어 저장하고, 30분마다 새 공시를 확인한다"""
    PATH = os.path.join(CACHE, "plan.json")

    def __init__(self, mon):
        super().__init__(daemon=True)
        self.m, self.ev = mon, {}               # ev: 보통주 코드 -> [(날, 구분, 내용)]
        try:
            self.d = json.loads(U.read(self.PATH))
        except (OSError, ValueError):
            self.d = {}
        if self.d.get("ver") != P.VER:          # 보낸 기록은 남긴다
            self.d = dict(ver=P.VER, stock={}, sent=self.d.get("sent", {}))
        for k in self.d["stock"]:
            self.collect(k)

    def run(self):
        while True:
            try:
                self.step()
                self.notify()
            except Exception as e:
                print("일정 확인 실패:", type(e).__name__)
            time.sleep(20)

    def codes(self):
        """{보통주 코드: 화면에 쓸 관심종목 코드}"""
        L, out = self.m.L, {}
        for x in list(self.m.conf["watch"]):
            if x in L:
                k = x[:5] + "0" if x[:5] + "0" in L else x
                if k not in out or x == k:
                    out[k] = x
        return out

    def step(self):
        codes = self.codes()
        if not codes:
            return
        S = self.d["stock"]
        for k in [k for k in S if k not in codes]:
            del S[k]
            self.ev.pop(k, None)
        now = D.now()
        cut = now.replace(hour=15, minute=0, second=0).timestamp()      # 15:10 알림 전에 모두 한 번 더 확인한다
        due = [k for k in codes if time.time() >= S.get(k, {}).get("next", 0) or now.strftime("%H:%M") >= "15:00" and S.get(k, {}).get("got", 0) < cut]
        for k in sorted(due, key=lambda k: k in S):
            if k not in self.codes():           # 받는 사이에 뺀 종목
                continue
            try:
                self.refresh(k)
            except Exception as e:
                print("일정을 받지 못함:", k, type(e).__name__)
                S.setdefault(k, dict(recs={}, ipo=None)).update(next=time.time() + 300, got=time.time(), ok=False)
            self.collect(k)
            self.save()

    def refresh(self, k):
        s = self.d["stock"].setdefault(k, dict(recs={}, ipo=None, next=0))
        since = (D.now() - D.timedelta(days=P.YEARS * 366)).strftime("%Y-%m-%d")
        rows, ok = [r for r in D.notice_list(k, since) if P.want(r[2])], True
        def one(r):
            try:
                return r[0], dict(P.read(r[2], r[1], D.notice_text(k, r[0])), at=r[1])
            except Exception:
                return r[0], None
        with ThreadPoolExecutor(4) as ex:
            for no, x in ex.map(one, [r for r in rows if r[0] not in s["recs"]]):
                if x:
                    s["recs"][no] = x
                ok = ok and bool(x)
        ids = {r[0] for r in rows}
        s["recs"] = {no: x for no, x in s["recs"].items() if no in ids}
        if s["ipo"] is None:                    # 상장한 지 얼마 안 된 종목은 상장 서류에서
            bars = D.fchart(k, 1300)
            day = bars[0][0]
            first = C.date(int(day[:4]), int(day[4:6]), int(day[6:]))
            new = len(bars) < 1290 and (D.now().date() - first).days < 5 * 365
            try:
                s["ipo"] = P.ipo(DT, k, first) if new else []
            except Exception as e:
                print("상장 서류를 받지 못함:", k, type(e).__name__)
                ok = False
        s["next"] = time.time() + (1800 if ok else 300)
        s["ok"], s["got"] = ok, time.time()

    def collect(self, k):
        s = self.d["stock"].get(k) or dict(recs={}, ipo=None)
        out = set()
        for d, kind, text in P.merge(sorted(s["recs"].values(), key=lambda r: r["at"])) | {tuple(e) for e in s["ipo"] or []}:
            d = C.date(int(d[:4]), int(d[4:6]), int(d[6:]))
            if kind == "보호예수 해제":           # 쉬는 날이면 다음 거래일부터 팔 수 있다
                d = C.on(d)
            out.add((d, kind, text))
        self.ev[k] = sorted(out)

    def save(self):
        os.makedirs(CACHE, exist_ok=True)
        with open(self.PATH + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False)
        os.replace(self.PATH + ".tmp", self.PATH)

    def coming(self):
        """오늘부터의 일정 [(날, 화면 코드, 구분, 내용)]"""
        today = D.now().date()
        return sorted((d, x, kind, text) for k, x in self.codes().items() for d, kind, text in list(self.ev.get(k, [])) if d >= today)

    def left(self, d):
        t = D.now().date()
        return "오늘" if d == t else "다음 거래일" if d <= C.on(t + D.timedelta(days=1)) else "%d일 뒤" % (d - t).days

    def view(self):
        codes, S = self.codes(), self.d["stock"]
        return dict(wait=sum(1 for k in codes if "ok" not in S.get(k, {})) if self.m.L else len(self.m.conf["watch"]), bad=sum(1 for k in codes if S.get(k, {}).get("ok") is False),
                    items=[dict(code=x, name=self.m.L[x]["name"], date=C.show(d), days=(d - D.now().date()).days, left=self.left(d), kind=kind, text=text) for d, x, kind, text in self.coming()])

    def lines(self, ev):
        by = {}
        for d, x, kind, text in ev:
            by.setdefault(x, {}).setdefault((d, kind), []).append(text)
        return "\n\n".join(self.m.L[x]["name"] + "".join("\n  %s %s (%s)%s" % (C.show(d), kind, self.left(d), "".join("\n  · " + t for t in ts if t)) for (d, kind), ts in g.items()) for x, g in by.items())

    def show(self):
        ev = [e for e in self.coming() if (e[0] - D.now().date()).days <= 90]
        w = self.view()["wait"]
        return "관심종목의 90일 안 일정\n\n" + (self.lines(ev) or "없음") + ("\n\n아직 %d개 종목을 확인하는 중입니다." % w if w else "")

    def notify(self):
        """일주일 전에 한 번(아침 8시부터), 보호예수 해제는 3거래일 전에 한 번 더. 15:10 에는 추가상장 공시 예상과 다음 거래일 일정을 모아서"""
        c, now, sent = self.m.conf, D.now(), self.d["sent"]
        t, hm = now.date(), now.strftime("%H:%M")
        if not (c["tg_on"] and c["token"] and c["chat"]) or not "08:00" <= hm < "22:00" or not self.codes():
            return
        v = self.view()
        if v["wait"]:                           # 켠 직후에는 다 모아서 한 번에
            return
        key = lambda e: "|".join([e[0].isoformat()] + list(e[1:]))
        ev, eve, third = self.coming(), C.on(t + D.timedelta(days=1)), t
        for _ in range(3):
            third = C.on(third + D.timedelta(days=1))
        once = t.isoformat() + "|_1510"
        if c["tg_pre"] and C.is_open(t) and hm >= "15:10" and once not in sent:
            soon = [e for e in ev if e[2] == P.SOON and e[0] == t] if hm < "15:30" else []
            next_ = [e for e in ev if e[2] != P.SOON and t < e[0] <= eve]
            msg = ""
            if hm < "15:30":
                msg = "[15:10 종가 전 알림]\n■ 오늘 장 마감 뒤 추가상장 공시가 나올 것으로 예상되는 관심종목\n" + (self.lines(soon) or "없음") + "\n\n"
            if msg or next_:
                msg += "■ 다음 거래일 %s 일정\n" % C.show(eve) + (self.lines(next_) or "없음") + "\n\n지금까지 나온 공시로 확인한 것입니다."
                if v["bad"]:
                    msg += " %d개 종목은 일부 공시를 받지 못했습니다." % v["bad"]
                if not self.send(msg):
                    return
            sent.update({key(e): 2 for e in soon + next_})
            sent[once] = 1
            self.keep(t)
        out = []
        for e in ev if c["tg_plan"] else []:
            days = (e[0] - t).days
            if e[2] == P.SOON:
                continue
            if e[2] == "보호예수 해제":
                step = 2 if e[0] <= third else 1 if days <= 7 else 0
            elif e[0] <= eve:                   # 내일 일정은 15:10 알림에 넣는다. 그 뒤에 새로 나온 것은 바로
                step = 0 if days and c["tg_pre"] and C.is_open(t) and once not in sent else 2
            else:
                step = 1 if days <= 7 else 0
            if step > sent.get(key(e), 0):
                out.append((e, step))
        if out and self.send("[다가오는 일정]\n" + self.lines([e for e, _ in out])):
            sent.update({key(e): step for e, step in out})
            self.keep(t)

    def send(self, msg):
        r = self.m.tg.send(msg)
        self.m.tg_err = "" if r.get("ok") else korean(r)
        return bool(r.get("ok"))

    def keep(self, t):
        self.d["sent"] = {k: v for k, v in self.d["sent"].items() if k[:10] >= t.isoformat()}
        self.save()


class Handler(BaseHTTPRequestHandler):
    mon = upd = None

    def log_message(self, *a):
        pass

    def reply(self, body, ctype="application/json; charset=utf-8", code=200):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def local(self):
        return self.headers.get("Host") in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT)

    def do_GET(self):
        if not self.local():
            return self.reply(dict(error="거부"), code=403)
        u, m = urllib.parse.urlparse(self.path), self.mon
        if u.path == "/":
            with open(os.path.join(HERE, "screen.html"), "rb") as f:
                return self.reply(f.read(), "text/html; charset=utf-8")
        if u.path == "/api/state":
            c = m.conf
            with m.lock:
                gs = m.themes.group(c["watch"])
                return self.reply(dict(st=m.st, rows=m.rows, total=len(m.L), tg_err=m.tg_err, plan=m.plan.view(), ver=self.upd.version, upd=dict(news=self.upd.news, auto=self.upd.auto, msg=self.upd.msg, stale=U.local()["version"] != self.upd.version),
                                       tg=dict(bot=m.tg.bot, err=m.tg.err if c["token"] else "", left=max(0, int(m.tg.until - time.time()))),
                                       conf=dict(has_token=bool(c["token"]), chat=c["chat"], chat_name=c["chat_name"], interval=c["interval"], near=c["near"], prob=c["prob"],
                                                 **{k: c[k] for k in TG}, scope=c["scope"],
                                                 watch=[dict(m.brief(x), group=g, my=c["my_theme"].get(x, ""), themes=[t for t, _ in m.themes.get(x)]) for g, L in gs for x in L],
                                                 theme_rate={g: m.themes.rate(g, L, m.L) for g, L in gs}, theme_own=[g for g, _ in gs if g not in m.themes.size],
                                                 themes_ready=m.themes.ready)))
        if u.path == "/api/themes":
            return self.reply(sorted(set(m.themes.size) | set(m.conf["my_theme"].values())))
        if u.path == "/api/log":
            try:
                t = U.read(os.path.join(CACHE, "log.txt"))[-30000:].decode("utf-8", "ignore")
            except OSError:
                t = "기록이 없습니다."
            return self.reply(t.encode(), "text/plain; charset=utf-8")
        if u.path == "/api/find":
            return self.reply(m.lookup(urllib.parse.parse_qs(u.query).get("q", [""])[0].strip()))
        self.reply(dict(error="없음"), code=404)

    def do_POST(self):
        # 다른 웹사이트가 이 주소로 몰래 요청하지 못하게 전용 헤더를 확인
        if not self.local() or self.headers.get("X-Local") != "1":
            return self.reply(dict(error="거부"), code=403)
        m = self.mon
        try:
            p = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 65536)) or b"{}")
        except ValueError:
            return self.reply(dict(error="형식 오류"), code=400)
        if self.path == "/api/conf":
            c = m.conf
            if p.get("token"):                  # BotFather 글을 통째로 붙여 넣어도 토큰만 골라낸다
                t = re.search(r"\d{5,}:[A-Za-z0-9_-]{30,}", str(p["token"]))
                if not t:
                    return self.reply(dict(ok=False, error="봇 토큰 형식이 아닙니다. 123456789:ABC... 모양의 토큰을 넣으세요."))
                if t[0] != c["token"]:
                    if t[0].split(":")[0] != c["token"].split(":")[0]:      # 다른 봇이면 대화도 다시 연결
                        c["chat"] = c["chat_name"] = ""
                    c["token"], m.tg.bot, m.tg.err, m.tg.seen, m.tg_err = t[0], "", "", None, ""
                m.tg.kick.set()
            for k, lo, hi in (("interval", 20, 600), ("near", 1, 20)):
                if k in p:
                    c[k] = max(lo, min(hi, D.num(p[k])))
            for k in TG:
                if k in p:
                    c[k] = bool(p[k])
            if p.get("prob") in range(10, 100, 10) and p["prob"] != c["prob"]:
                c["prob"] = K.MIN_PROB = p["prob"]
                m.quiet = True                  # 기준을 바꿔서 새로 보이는 것은 실시간 알림을 보내지 않는다
                m.wake.set()
            if p.get("scope") in ("watch", "all") and p["scope"] != c["scope"]:
                c["scope"] = p["scope"]
                m.wake.set()
            save_conf(c)
            return self.reply(dict(ok=True))
        if self.path == "/api/watch":
            m.set_watch(p.get("code"), bool(p.get("on")))
            return self.reply(dict(ok=True))
        if self.path == "/api/theme":
            if re.fullmatch(r"[0-9A-Z]{6}", str(p.get("code"))):
                m.themes.set(p["code"], str(p.get("name") or ""))
            return self.reply(dict(ok=True))
        if self.path == "/api/chat":
            if not m.conf["token"]:
                return self.reply(dict(ok=False, error="먼저 봇 토큰을 넣으세요."))
            m.tg_err = ""
            m.tg.link()
            return self.reply(dict(ok=True))
        if self.path == "/api/quit":
            self.reply(dict(ok=True))
            print("화면에서 껐습니다.")
            threading.Timer(.5, os._exit, (0,)).start()
            return
        if self.path == "/api/seen":
            U.seen()
            self.upd.news = None
            return self.reply(dict(ok=True))
        if self.path == "/api/update":
            self.upd.msg = "확인하는 중입니다"
            self.upd.wake.set()
            return self.reply(dict(ok=True))
        if self.path == "/api/test":
            r = m.tg.send("시장경보 예측기 연결 확인")
            m.tg_err = "" if r.get("ok") else korean(r)
            return self.reply(dict(ok=bool(r.get("ok")), error=m.tg_err))
        self.reply(dict(error="없음"), code=404)


class Server(ThreadingHTTPServer):
    # Windows 에서는 재사용을 켜 두면 같은 포트로 두 개가 함께 켜진다
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    if "--check" in sys.argv:                   # 업데이트 전에 새 파일이 문제없이 읽히는지만 확인
        return
    url = "http://127.0.0.1:%d/" % PORT
    srv = None
    for k in range(90):
        try:
            srv = Server(("127.0.0.1", PORT), Handler)
            break
        except OSError as e:
            if U.alive() is not None:
                print("프로그램이 이미 켜져 있습니다. 화면만 엽니다:", url)
                if "--no-browser" not in sys.argv:
                    webbrowser.open(url)
                return
            if k == 0:                          # 방금 끈 프로그램의 연결이 정리될 때까지 Windows 가 잠시 막는다
                print("주소가 아직 비지 않아 기다립니다 (%s)" % e)
            time.sleep(2)
    if not srv:
        print("다른 프로그램이 %d 번 포트를 쓰고 있어 켜지 못했습니다. PC를 다시 시작한 뒤 켜 보세요." % PORT)
        sys.exit(1)
    Handler.mon, Handler.upd = Monitor(load_conf()), Updater()
    Handler.upd.start()
    Handler.mon.start()
    Handler.mon.themes.start()
    Bot(Handler.mon).start()
    Notices(Handler.mon).start()
    Handler.mon.plan.start()
    print("시장경보 예측기가 켜졌습니다:", url)
    print("화면의 '프로그램 끄기'를 누르거나 이 프로그램이 꺼지면 감시와 알림이 멈춥니다.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
