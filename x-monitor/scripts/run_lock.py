# -*- coding: utf-8 -*-
"""X 모니터링 동시 실행 방지 잠금.

  python x-monitor/scripts/run_lock.py acquire   # 시작 직후. 출력 ACQUIRED <토큰> = 진행, BUSY = 중단
  python x-monitor/scripts/run_lock.py check <토큰>    # 저장·발송 직전. OK = 내 잠금, LOST = 중단
  python x-monitor/scripts/run_lock.py release <토큰>  # 끝날 때(실패로 끝낼 때도)

잠금 파일은 '없을 때만 만들기'(O_EXCL)로 생성하므로 두 세션이 같은 순간에 시작해도
한쪽만 성공한다. 중간에 죽은 세션의 잠금은 STALE_MIN 분이 지나면 무시한다.
종료 코드: 0 = 진행 가능, 1 = 중단.
"""
import json
import os
import sys
import time
import uuid

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.environ.get("XMON_LOCK") or os.path.join(BASE, ".run_lock.json")  # 환경변수는 시험용
STALE_MIN = 60  # 정상 실행은 5~20분


def read():
    """잠금 내용. 없으면 None, 막 만들어져 아직 비어 있거나 깨졌으면 빈 dict."""
    try:
        with open(LOCK, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        return {}


def age_min():
    try:
        return (time.time() - os.path.getmtime(LOCK)) / 60
    except OSError:
        return 0.0


def create():
    token = uuid.uuid4().hex[:8]
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except (FileExistsError, PermissionError):
        return None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"token": token, "started": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    return token


def acquire():
    token = create()
    if not token and os.path.exists(LOCK) and age_min() >= STALE_MIN:
        # 오래된 잠금은 이름을 바꿔 치운다. 둘이 동시에 치워도 rename 은 한쪽만 성공한다.
        old = f"{LOCK}.{uuid.uuid4().hex[:8]}.old"
        try:
            os.rename(LOCK, old)
            # 판정과 rename 사이에 남이 새로 잡은 잠금을 치웠다면 되돌리고 물러난다.
            if (time.time() - os.path.getmtime(old)) / 60 < STALE_MIN:
                os.rename(old, LOCK)
            else:
                os.remove(old)
                token = create()
        except OSError:
            pass
    if token:
        print(f"ACQUIRED {token}")
        return 0
    started = (read() or {}).get("started", "?")
    print(f"BUSY 다른 세션이 실행 중 (시작 {started}, {age_min():.0f}분 전)")
    return 1


def check(token):
    if token and (read() or {}).get("token") == token:
        print("OK")
        return 0
    print("LOST 내 잠금이 아님")
    return 1


def release(token):
    if check(token):
        return 1
    os.remove(LOCK)
    print("RELEASED")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    token = sys.argv[2] if len(sys.argv) > 2 else ""
    if cmd == "acquire":
        return acquire()
    if cmd == "check":
        return check(token)
    if cmd == "release":
        return release(token)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
