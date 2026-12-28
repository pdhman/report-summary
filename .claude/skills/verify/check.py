# -*- coding: utf-8 -*-
"""verify 스킬의 기계 점검. 고치지 않고 보기만 한다.

  python -X utf8 .claude/skills/verify/check.py git                 # 저장소 상태
  python -X utf8 .claude/skills/verify/check.py page docs/market.html [더...]   # 공개 화면 파일
  python -X utf8 .claude/skills/verify/check.py ps1 run_market.ps1 [더...]     # 예약 작업 래퍼

줄 머리: OK 통과 · WARN 사람이 판단 · FAIL 고쳐야 함.  종료 코드: FAIL 이 하나라도 있으면 1.
규칙의 근거는 principles/SECURITY.md 와 principles/DESIGN.md 에 있다.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
fails = 0


def say(level, msg):
    global fails
    if level == "FAIL":
        fails += 1
    print(f"{level:4} {msg}")


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip()


def check_git():
    branch = git("branch", "--show-current")
    say("OK" if branch == "main" else "WARN", f"현재 가지: {branch or '(분리된 HEAD)'}")

    gitdir = Path(git("rev-parse", "--absolute-git-dir"))
    stuck = [n for n in ("rebase-merge", "rebase-apply", "MERGE_HEAD") if (gitdir / n).exists()]
    say("FAIL" if stuck else "OK", f"멈춘 리베이스·병합: {', '.join(stuck) or '없음'}")
    if (gitdir / "index.lock").exists():
        say("WARN", "index.lock 있음 - 다른 git 작업이 도는 중일 수 있다. 기다렸다가 다시 볼 것")

    dirty = [l for l in git("status", "--short", "--untracked-files=no").splitlines() if l.strip()]
    if dirty:
        say("FAIL", f"커밋 안 된 추적 파일 {len(dirty)}개 - 저녁 자동화의 가져오기가 실패한다")
        for l in dirty[:10]:
            print("       " + l)
    else:
        say("OK", "커밋 안 된 추적 파일 없음")

    staged = git("diff", "--cached", "--name-only").splitlines()
    risky = [f for f in staged if re.search(r"(secrets|config\.ya?ml|token|holdings|/private/|매매일지|prop-dashboard)", f, re.I)]
    say("FAIL" if risky else "OK", f"올리려는 파일 중 민감해 보이는 것: {', '.join(risky) or '없음'}")

    marks = git("grep", "-lE", "^<<<<<<< ", "--", "docs").splitlines()
    say("FAIL" if marks else "OK", f"docs 의 충돌 표시: {', '.join(marks[:5]) or '없음'}")

    ahead = git("rev-list", "--count", "origin/main..HEAD")
    say("OK" if ahead == "0" else "WARN", f"올리지 않은 커밋: {ahead}개")


NEED = [("bottomnav", "아래 고정 메뉴"), ("embed-hide", "끼워 넣기 숨김"), ("gc-cfg", "방문자 통계")]


def check_page(path):
    p = (ROOT / path) if not Path(path).is_absolute() else Path(path)
    print(f"--- {path}")
    if not p.exists():
        say("FAIL", "파일 없음")
        return
    raw = p.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    say("OK" if len(raw) >= 3000 else "FAIL", f"크기 {len(raw):,} 바이트")
    if "아직 게시되지 않았습니다" in text:
        say("FAIL", "빈 안내문('아직 게시되지 않았습니다')이 들어 있다")
    if re.search(r"^<<<<<<< ", text, re.M):
        say("FAIL", "충돌 표시가 남아 있다")

    for key, name in NEED:
        say("OK" if key in text else "WARN", f"{name}({key}) {'있음' if key in text else '없음 - site_nav.nav_html() 을 썼는지 확인'}")
    dark = ("data-theme" in text) or ("prefers-color-scheme" in text)
    say("OK" if dark else "WARN", f"어두운 화면 대응 {'있음' if dark else '흔적 없음'}")

    # 숫자를 따로 둔 데이터 파일(<script src="xxx_data.js">)이 있으면 그 안의 날짜도 함께 본다
    data_text, data_names = "", []
    for src in re.findall(r'<script[^>]*\ssrc="([^"]+)"', text):
        if src.startswith(("http", "//")):
            continue
        dp = p.parent / src.split("?")[0]
        if dp.exists():
            data_names.append(dp.name)
            data_text += dp.read_text(encoding="utf-8", errors="replace")
    dates = re.findall(r"20\d\d[-./]\d\d[-./]\d\d", text + data_text)
    if dates:
        latest = max(d.replace(".", "-").replace("/", "-") for d in dates)
        where = f" (데이터 파일 {', '.join(data_names)} 포함)" if data_names else ""
        say("OK", f"가장 최근 날짜: {latest}{where} - 오늘 또는 마지막 거래일인지 사람이 확인")
    else:
        say("WARN", "날짜를 찾지 못함 - 기준일이 화면에 보이는지 확인")

    hits = [m.start() for m in re.finditer("보유", text)]
    if hits:
        say("WARN", f"'보유' {len(hits)}곳 - 보유 여부가 드러나는 표현인지 확인(지분율 같은 일반 용어면 괜찮다)")
        for i in hits[:5]:
            print("       ..." + re.sub(r"\s+", " ", text[max(0, i - 25): i + 25]) + "...")
    else:
        say("OK", "'보유' 표현 없음")


BAD = [
    (r"checkout\s+-f", "checkout -f"),
    (r"checkout\s+--\s+docs", "checkout -- docs"),
    (r"reset\s+--hard", "reset --hard"),
    (r"git\s+clean", "git clean"),
    # 'add -A -- "한 경로"' 처럼 경로를 못박은 것은 괜찮다. 경로 없는 -A 와 'add .' 만 잡는다
    (r"add\s+(-A|--all)(?!\s+--\s+\S)|add\s+\.(\s|$)", "넓은 add(-A / .)"),
]


def check_ps1(path):
    p = (ROOT / path) if not Path(path).is_absolute() else Path(path)
    print(f"--- {path}")
    if not p.exists():
        say("FAIL", "파일 없음")
        return
    raw = p.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        say("OK", "UTF-8 BOM 있음")
    elif all(b < 128 for b in raw):
        say("OK", "UTF-8 BOM 없음 - 영문·숫자뿐이라 괜찮다(한글을 넣게 되면 BOM 으로 저장)")
    else:
        say("FAIL", "UTF-8 BOM 없음 - 예약 실행에서 한글이 깨진다")
    lines = raw.decode("utf-8-sig", errors="replace").splitlines()
    code = [(n, l) for n, l in enumerate(lines, 1) if not l.lstrip().startswith("#")]
    for pat, name in BAD:
        found = [n for n, l in code if re.search(pat, l)]
        say("FAIL" if found else "OK", f"{name}: {('줄 ' + ', '.join(map(str, found[:6]))) if found else '없음'}")
    direct = [n for n, l in code if re.search(r"\bgit\b.*\b(pull|push)\b", l)]
    uses = any("Sync-Push" in l for _, l in code)
    if direct and not uses:
        say("WARN", f"git pull/push 를 직접 씀(줄 {', '.join(map(str, direct[:6]))}) - git_sync.ps1 의 Sync-Push 로 바꿀지 확인")
    else:
        say("OK", "가져오기·올리기: " + ("Sync-Push 사용" if uses else "git 을 쓰지 않음"))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("git", "page", "ps1"):
        print(__doc__)
        return 2
    mode, rest = sys.argv[1], sys.argv[2:]
    if mode == "git":
        check_git()
    elif not rest:
        print("점검할 파일 경로를 적어 주세요.")
        return 2
    else:
        for f in rest:
            (check_page if mode == "page" else check_ps1)(f)
    print(f"\n결과: FAIL {fails}개")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
