# -*- coding: utf-8 -*-
"""프로그램을 창 없이 켜고, 업데이트되면 다시 켠다. 새 버전이 켜지지 않으면 직전 버전으로 되돌린다."""
import os, subprocess, sys, time, webbrowser
import update

RESTART = 3
LOG = update.path("cache", "log.txt")


def tail():
    try:
        return update.read(LOG)[-3000:].decode("utf-8", "replace").strip()
    except OSError:
        return "(기록 없음)"


def hide():
    """Windows: 창 없는 파이썬(pythonw)으로 다시 켜고, 정말 켜졌는지 확인한다. 안 되면 False (지금 창에서 실행)"""
    w = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if os.name != "nt" or "--window" in sys.argv or not os.path.exists(w):
        return False
    print("시장경보 예측기를 켜는 중입니다. 잠시 기다려 주세요...", flush=True)
    try:
        fix_bat()
        p = subprocess.Popen([w, update.path("run.py"), "--hidden"] + sys.argv[1:], cwd=update.HERE, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    except OSError as e:
        print("창 없이 켜지 못했습니다:", e)
        return False
    for _ in range(200):
        if update.alive() is not None:
            return True
        if p.poll() is not None:
            print("창 없이 켜지 못해 이 창에서 켭니다. 기록:\n" + tail(), flush=True)
            return False
        time.sleep(1)
    print("켜지지 않았습니다. 아래 내용을 보내 주세요.\n" + tail())
    sys.exit(1)


def fix_bat():
    """예전 실행.bat 은 끝날 때 창을 붙잡아 둔다. 그 줄만 바꾼다 (앞부분이 같아 실행 중에 바꿔도 된다)"""
    p = update.path("실행.bat")
    try:
        b = update.read(p)
        n = b.replace(b"%PY% run.py\r\npause\r\n", b"%PY% run.py\r\nif errorlevel 1 pause\r\n")
        if n != b:
            with open(p, "wb") as f:
                f.write(n)
    except OSError:
        pass


def start(args, hidden):
    env = dict(os.environ, MARKET_RUN="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    cmd = [sys.executable, update.path("app.py")] + args
    if not hidden:
        return subprocess.call(cmd, env=env)
    os.makedirs(update.path("cache"), exist_ok=True)
    big = os.path.exists(LOG) and os.path.getsize(LOG) > 1_000_000
    with open(LOG, "w" if big else "a", encoding="utf-8") as f:
        f.write(time.strftime("\n[%Y-%m-%d %H:%M:%S] 시작\n"))
        f.flush()
        return subprocess.call(cmd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=f)


def heal():
    try:
        new = update.check()
        if new:
            update.apply(new)
        return bool(new)
    except Exception:
        return False


def main():
    hidden = "--hidden" in sys.argv
    if not hidden:
        if update.alive() is not None:
            print("이미 켜져 있어 화면만 엽니다. 안 열리면 브라우저 주소창에 %s 를 넣으세요." % update.URL)
            if "--no-browser" not in sys.argv:
                webbrowser.open(update.URL)
                time.sleep(4)
            return 0
        if hide():
            print("켜졌습니다. 이 창은 곧 닫힙니다. 화면이 안 열리면 브라우저 주소창에 %s 를 넣으세요." % update.URL)
            time.sleep(4)
            return 0
    args, fresh = [a for a in sys.argv[1:] if a not in ("--hidden", "--window")], False
    healed = False
    while True:
        t = time.time()
        r = start(args, hidden)
        if r == RESTART:
            fresh = True
        elif fresh and r and time.time() - t < 60:
            print("새 버전이 켜지지 않아 이전 버전으로 되돌립니다.")
            update.rollback()
            fresh = False
        elif r and not healed and time.time() - t < 60 and heal():
            healed = fresh = True               # 켜지지 않는 버전이면 고친 새 버전이 있는지 본다
        else:
            return r
        args = [a for a in args if a != "--no-browser"] + ["--no-browser"]


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        if f:                                   # 창이 없으면 None. 한글을 못 쓰는 창에서도 멈추지 않게
            f.reconfigure(errors="replace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
