# -*- coding: utf-8 -*-
"""프로그램을 켜고, 업데이트되면 다시 켠다. 새 버전이 켜지지 않으면 직전 버전으로 되돌린다."""
import os, subprocess, sys, time
import update

RESTART = 3


def main():
    args, fresh = sys.argv[1:], False
    while True:
        t = time.time()
        r = subprocess.call([sys.executable, update.path("app.py")] + args, env=dict(os.environ, MARKET_RUN="1"))
        if r == RESTART:
            fresh = True
        elif fresh and r and time.time() - t < 60:
            print("새 버전이 켜지지 않아 이전 버전으로 되돌립니다.")
            update.rollback()
            fresh = False
        else:
            return r
        args = [a for a in args if a != "--no-browser"] + ["--no-browser"]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
