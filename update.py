# -*- coding: utf-8 -*-
"""새 버전 확인과 교체. settings.json 과 cache 는 건드리지 않는다."""
import hashlib, json, os, re, shutil, subprocess, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "http://127.0.0.1:8765/"
NAME = re.compile(r"[\w가-힣-]+\.(py|html|txt)")      # 이 폴더 바로 아래의 프로그램 파일만


def path(*a):
    return os.path.join(HERE, *a)


def read(p):
    with open(p, "rb") as f:
        return f.read()


def alive():
    """프로그램이 이미 켜져서 화면을 내주고 있으면 그 버전, 아니면 None"""
    try:
        o = urllib.request.build_opener(urllib.request.ProxyHandler({}))        # 회사 프록시를 거치지 않게
        with o.open(URL + "api/state", timeout=3) as r:
            return json.loads(r.read()).get("ver", 0)
    except Exception:
        return None


def local():
    try:
        return json.loads(read(path("version.json")))
    except (OSError, ValueError):
        return dict(version=0, source="", files={})


def skipped():
    """바꿨다가 켜지지 않아 되돌린 버전"""
    try:
        return int(read(path("cache", "bad_version")))
    except (OSError, ValueError):
        return 0


def news():
    """업데이트된 뒤 아직 닫지 않았으면 바뀐 내용"""
    me = local()
    try:
        was = json.loads(read(path("cache", "old", "version.json")))["version"]
    except (OSError, ValueError, KeyError):
        return None
    try:
        seen = int(read(path("cache", "seen_version")))
    except (OSError, ValueError):
        seen = 0
    if not max(was, seen) < me["version"]:
        return None
    log = me.get("log", {})
    return dict(version=me["version"], items=[x for v in sorted(log, key=int, reverse=True) if was < int(v) <= me["version"] for x in log[v]])


def seen():
    os.makedirs(path("cache"), exist_ok=True)
    with open(path("cache", "seen_version"), "w") as f:
        f.write(str(local()["version"]))


def fetch(url, limit=5_000_000):
    if not url.startswith("https://"):
        raise ValueError("https 주소가 아님")
    rq = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(rq, timeout=10) as r:
        b = r.read(limit + 1)
    if len(b) > limit:
        raise ValueError("파일이 너무 큼")
    return b


def check():
    """새 버전이 있으면 그 목록, 없으면 None"""
    me = local()
    if not me.get("source"):
        return None
    new = json.loads(fetch(me["source"] + "version.json"))
    return new if int(new["version"]) > int(me["version"]) and int(new["version"]) != skipped() else None


def apply(new):
    """모두 받아 확인한 뒤에만 바꾼다. 하나라도 틀리면 아무것도 바꾸지 않고 예외를 낸다"""
    src, tmp, old = local()["source"], path("cache", "new"), path("cache", "old")
    for d in (tmp, old):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    names = list(new["files"])
    for n, h in new["files"].items():
        if not NAME.fullmatch(n):
            raise ValueError("허용하지 않는 파일 이름")
        b = read(path(n)) if os.path.exists(path(n)) else b""
        if hashlib.sha256(b).hexdigest() != h:
            b = fetch(src + urllib.parse.quote(n))
            if hashlib.sha256(b).hexdigest() != h:
                raise ValueError("받은 파일이 목록과 다름: " + n)
        with open(os.path.join(tmp, n), "wb") as f:
            f.write(b)
    with open(os.path.join(tmp, "version.json"), "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=1)
    subprocess.run([sys.executable, os.path.join(tmp, "app.py"), "--check"], check=True, timeout=60)      # 켜지는지 먼저 확인
    names.append("version.json")
    for n in names:
        if os.path.exists(path(n)):
            shutil.copy2(path(n), os.path.join(old, n))
    try:
        for n in names:
            os.replace(os.path.join(tmp, n), path(n))
    except OSError:
        restore()
        raise
    shutil.rmtree(tmp, ignore_errors=True)


def restore():
    old = path("cache", "old")
    for n in os.listdir(old):
        shutil.copy2(os.path.join(old, n), path(n))


def rollback():
    """새 버전이 바로 꺼졌을 때: 직전 버전으로 되돌리고 그 버전은 다시 받지 않는다"""
    bad = local()["version"]
    restore()
    with open(path("cache", "bad_version"), "w") as f:
        f.write(str(bad))
