# -*- coding: utf-8 -*-
"""프로그램을 창 없이 켜고, 업데이트되면 다시 켠다. 새 버전이 켜지지 않으면 직전 버전으로 되돌린다."""
import os, subprocess, sys, time
import update

RESTART = 3
LOG = update.path("cache", "log.txt")


def hide():
    """Windows: 창 없는 파이썬(pythonw)으로 자신을 다시 켠다. 할 수 없으면 False (지금 창에서 계속 실행)"""
    w = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if os.name != "nt" or "--window" in sys.argv or not os.path.exists(w):
        return False
    try:
        fix_bat()
        subprocess.Popen([w, update.path("run.py"), "--hidden"] + sys.argv[1:], cwd=update.HERE, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        return True
    except OSError:
        return False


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


def main():
    hidden = "--hidden" in sys.argv
    if not hidden and hide():
        print("창 없이 켰습니다. 브라우저 화면에서 쓰고, 끌 때는 화면의 '프로그램 끄기'를 누르세요.")
        return 0
    args, fresh = [a for a in sys.argv[1:] if a not in ("--hidden", "--window")], False
    while True:
        t = time.time()
        r = start(args, hidden)
        if r == RESTART:
            fresh = True
        elif fresh and r and time.time() - t < 60:
            print("새 버전이 켜지지 않아 이전 버전으로 되돌립니다.")
            update.rollback()
            fresh = False
        else:
            if r and hidden and os.name == "nt":
                os.startfile(LOG)               # 창이 없으니 오류 기록을 열어 보여준다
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
