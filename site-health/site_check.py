# -*- coding: utf-8 -*-
"""알파노트 자가 점검 — '눈' 역할. 실제 사이트와 PC 상태를 보고 문제 목록만 낸다(고치지 않는다).

자가 점검 에이전트(Claude 예약 작업 site-health-check, 평일 10:00·18:00)가 이 스크립트를 먼저 돌리고,
문제가 있을 때만 RUNBOOK.md 대로 조치한다. 정상이면 에이전트는 조용히 끝난다.

  python -X utf8 site-health/site_check.py            # 지금 시각 기준 자동(am: 17시 전, pm: 17시 후)
  python -X utf8 site-health/site_check.py --slot pm  # 저녁 기준으로 강제
  python -X utf8 site-health/site_check.py --json     # 기계용 JSON

종료 코드: 0 정상 · 1 문제 있음 · 3 휴장일(점검 생략)

점검 항목
  ① 홈 카드 날짜: 카드마다 '이 시각이면 최소 이 날짜여야 한다'는 기대값과 비교
  ② 주요 페이지: HTTP 200 · 빈 안내문('아직 게시되지 않았습니다') 아님 · 너무 작지 않음
     + 홈 카드가 없는 하위 탭(종목탐색 › SEPA·VCP)은 데이터 파일의 기준일이 기대 날짜 이상인지
     + 폴리마켓 페이지 속 7일 변화·추이 차트가 비어 있지 않은지(날짜는 새로워도 속이 빌 수 있음)
  ③ 오늘 시황 원본 md / 마감시황 md / 시장의 시선 json 이 GitHub 에 있는지
  ④ 작업 스케줄러: 이 폴더의 예약 작업 중 오늘 실행됐는데 결과 코드가 실패인 것
  ⑤ 로컬 git: 리베이스 멈춤 · main 아님 · 푸시 안 된 커밋 · 추적 파일 미커밋 수정(→ 17:30 자동화 실패 원인)
"""
import argparse
import datetime as dt
import html
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent.parent
SITE = "https://pdhman.github.io/report-summary"
STUB = "아직 게시되지 않았습니다"
UA = {"User-Agent": "Mozilla/5.0 (alphanote site-health)"}
KST = dt.timezone(dt.timedelta(hours=9))

# 카드 href → (이름, 담당 예약 작업, 기대 규칙)
#   rule: 'today' 오늘 · 'pm_today' 아침엔 직전 거래일·저녁엔 오늘 · 'prev' 직전 거래일
#         'tdays:N' 최근 N 거래일 안 · 'hours:N' N시간 안 · 'days:N' 달력 N일 안 · None 점검 안 함
CARDS = {
    "briefs.html":     ("오늘의 뉴스(시황)",   None,                      "today"),
    "briefs.html?tab=debate": ("AI 토론",       None,                      "today"),       # Claude 예약 작업 ai-debate-daily(평일 09:10쯤, 12-22~)
    "x.html":          ("X 모니터링",          None,                      None),          # 수동 실행
    "screener.html":   ("오늘의 주도주",       "주도섹터_필터링_매일1530", "pm_today"),
    "strategy.html":   ("마켓 인사이트(블로그)", "(GitHub Actions)",        "tdays:3"),     # 사용자가 글을 올려야 갱신. 12-28 PC 작업(투자전략_1730_수집)에서 Blog Collect 로 이전
    "insights.html":   ("리포트 인사이트",     "(GitHub Actions)",        "today"),
    "market.html":     ("시장 온도계",         "시장건전성_1635_수집",    "pm_today"),
    "flow.html":       ("수급 동향",           "수급동향_1540_수집",      "pm_today"),
    "crypto.html":     ("크립토",              "크립토모니터_1100_수집",  "pm_today"),
    "polymarket.html": ("폴리마켓",            "(GitHub Actions)",        "hours:9"),
    "chart.html":      ("분석 탭",             None,                      None),
    "rs.html":         ("RS 스크리너",         "RS일일_1930_갱신",        "tdays:3"),     # 12-10~ 매일(KRX 종가)
    "leverage.html":   ("시장 레버리지",       "시장레버리지_1730_수집",  "prev"),
}
PAGES = ["index.html", "briefs.html", "screener.html", "market.html", "flow.html",
         "leverage.html", "crypto.html", "insights.html", "strategy.html", "rs.html", "sepa.html"]
MIN_BYTES = 3000

# 홈 카드가 없는 하위 탭: 페이지가 읽는 데이터 파일 안의 기준일("date":"YYYY-MM-DD")로 점검한다.
#   데이터 파일 → (이름, 담당 예약 작업, 기대 규칙(CARDS 와 같은 규칙), 페이지)
DATA_PAGES = {
    "sepa_data.js": ("종목탐색 › SEPA·VCP", "SEPA_1705_게시", "pm_today", "sepa.html"),   # 평일 17:05(재시도 17:50)
    "thesis_data.js": ("분석 › 논리", "RS일일_1930_갱신", "tdays:3", "thesis.html"),   # 평일 09:30 RS 갱신 뒤(12-16~)
}

# 작업 결과 코드 중 실패가 아닌 것: 0 성공 · 267009 실행 중 · 267011 아직 안 돔 · 267014 사용자가 중지
OK_CODES = {0, 267009, 267011, 267014}


def now_kst():
    return dt.datetime.now(KST)


def trading_days(today: dt.date):
    """최근 거래일 목록(오름차순). 네이버 코스피 일봉 — 12자리 날짜 필수(10자리는 2026-10-22부터 빈 배열)."""
    s = (today - dt.timedelta(days=20)).strftime("%Y%m%d")
    e = today.strftime("%Y%m%d")
    u = (f"https://api.stock.naver.com/chart/domestic/index/KOSPI/day"
         f"?startDateTime={s}0000&endDateTime={e}2359")
    r = requests.get(u, headers=UA, timeout=15)
    r.raise_for_status()
    out = []
    for it in r.json():
        d = str(it.get("localDate") or it.get("localTradedAt") or "")[:10].replace("-", "")
        if len(d) == 8:
            out.append(dt.date(int(d[:4]), int(d[4:6]), int(d[6:])))
    return sorted(set(out))


def get(url):
    sep = "&" if "?" in url else "?"
    return requests.get(f"{url}{sep}v={int(time.time())}", headers=UA, timeout=20)


def parse_date(s: str):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:\s+(\d{2}):(\d{2}))?", s.strip())
    if not m:
        return None
    y, mo, d, hh, mm = m.groups()
    return dt.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), tzinfo=KST)


def card_dates(index_html: str):
    out = {}
    for m in re.finditer(r'<a class="scard" href="([^"]+)"(.*?)</a>', index_html, re.S):
        dm = re.search(r'sc-date">([^<]*)<', m.group(2))
        out[m.group(1)] = dm.group(1).strip() if dm else ""
    return out


def expected_min(rule, slot, today, prev, tdays, now):
    """규칙 → (최소 허용 datetime, 사람이 읽는 기대값)."""
    if rule == "today":
        d = today
    elif rule == "pm_today":
        d = today if slot == "pm" else prev
    elif rule == "prev":
        d = prev
    elif rule.startswith("tdays:"):
        n = int(rule.split(":")[1])
        past = [x for x in tdays if x <= today]
        d = past[-n] if len(past) >= n else past[0]
    elif rule.startswith("hours:"):
        t = now - dt.timedelta(hours=int(rule.split(":")[1]))
        return t, t.strftime("%m-%d %H:%M 이후")
    elif rule.startswith("days:"):
        d = today - dt.timedelta(days=int(rule.split(":")[1]))
    else:
        return None, ""
    return dt.datetime(d.year, d.month, d.day, tzinfo=KST), d.isoformat() + " 이상"


def origin_has(path: str) -> bool:
    r = subprocess.run(["git", "-C", str(BASE), "cat-file", "-e", f"origin/main:{path}"],
                       capture_output=True)
    return r.returncode == 0


def git(*args):
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(BASE), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, r.stdout.rstrip()   # 앞 공백 유지(status --porcelain 첫 줄 " M 파일")


def task_failures(today: dt.date):
    """이 폴더를 실행하는 예약 작업 중 오늘 돌았는데 실패 코드인 것."""
    ps = (
        "$OutputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "Get-ScheduledTask | Where-Object { $_.TaskPath -eq '\\' -and $_.State -ne 'Disabled' -and "
        "(($_.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments + ' ' + $_.WorkingDirectory }) -join ' ') -match '클로드코드' } | "
        "ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; "
        "[pscustomobject]@{ n=$_.TaskName; t=$i.LastRunTime.ToString('yyyy-MM-dd HH:mm'); rc=$i.LastTaskResult; s=[string]$_.State } } | "
        "ConvertTo-Json -Compress"
    )
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=90)
    try:
        rows = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        return [{"kind": "task", "what": "작업 스케줄러 조회 실패", "detail": (r.stderr or "")[:200]}]
    if isinstance(rows, dict):
        rows = [rows]
    out = []
    for x in rows:
        if x["t"][:10] == today.isoformat() and int(x["rc"]) not in OK_CODES:
            out.append({"kind": "task", "what": f"예약 작업 실패: {x['n']}",
                        "detail": f"{x['t']} 실행, 결과 코드 {x['rc']}", "task": x["n"]})
    return out


PM_MIN_D7 = 15      # 7일 변화가 계산된 시장 수 하한(정상 60개 안팎 = 거래량 상위 70개 중 1주 이력 있는 것)


def polymarket_content():
    """폴리마켓 페이지 속 DATA 를 읽어 7일 변화·추이 차트가 비지 않았는지 본다.
    2026-12-11 CLOB 가격 이력 API 폐지(410) 때 카드 날짜는 매번 새로웠지만 7일 변화·추이가
    일주일 내내 비어 있었다(12-18 사용자가 브리핑 중 발견) → 그 재발 감지용."""
    name, task, page = "폴리마켓 내용", "(GitHub Actions) Polymarket Macro Watch", "polymarket.html"
    try:
        r = get(f"{SITE}/{page}")
        if not r.ok:
            return []                                    # 접속 문제는 ① 홈 카드·② 페이지 점검이 잡는다
        t = r.text
        i = t.find("const DATA = ")
        D, _ = json.JSONDecoder().raw_decode(t[i + 13:])
    except Exception as e:
        return [{"kind": "pm_data", "what": f"{name}: 데이터를 읽지 못함", "detail": str(e)[:150],
                 "card": page, "task": task}]
    rows = [m for g in D.get("groups", []) for e in g.get("events", []) for m in e.get("markets", [])]
    n_d7 = sum(1 for m in rows if m.get("d7") is not None)
    n_series = sum(1 for s in D.get("series", []) if len(s.get("values") or []) >= 2)
    out = []
    if rows and n_d7 < PM_MIN_D7:
        out.append({"kind": "pm_data", "what": f"{name}: 7일 변화가 거의 비어 있음",
                    "detail": f"시장 {len(rows)}개 중 7일 변화 {n_d7}개(정상 60개 안팎), 추이 차트 {n_series}개"
                              " — 가격 이력 수집 실패 의심", "card": page, "task": task, "cause": "history_api"})
    elif n_series == 0:
        out.append({"kind": "pm_data", "what": f"{name}: 추이 차트가 비어 있음",
                    "detail": f"7일 변화는 정상({n_d7}개) — 추이 대상 시장(config.KEY_SERIES)이 모두 끝났을 가능성",
                    "card": page, "task": task, "cause": "key_series"})
    return out


HISTORY = Path(__file__).resolve().parent / "history.jsonl"   # git 제외 · 주간 보고 재료


def log_history(phase, now, slot, status, issues):
    if not phase:
        return
    rec = {"at": now.strftime("%Y-%m-%d %H:%M"), "phase": phase, "slot": slot, "status": status,
           "issues": [{"kind": x["kind"], "what": x["what"], "detail": x.get("detail", "")} for x in issues]}
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", choices=["am", "pm"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--log", choices=["first", "final"],
                    help="점검 결과를 history.jsonl 에 남긴다(주간 보고용). 에이전트는 처음=first, 조치 후=final")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    now = now_kst()
    today = now.date()
    slot = a.slot or ("am" if now.hour < 17 else "pm")   # 저녁 기준은 장 마감 작업이 다 끝난 17시 이후
    issues = []

    try:
        tdays = trading_days(today)
    except Exception as e:
        tdays = []
        issues.append({"kind": "env", "what": "거래일 조회 실패(네이버)", "detail": str(e)[:200]})
    if tdays and today not in tdays:
        res = {"slot": slot, "status": "holiday", "issues": []}
        log_history(a.log, now, slot, "holiday", [])
        print(json.dumps(res, ensure_ascii=False) if a.json else f"{today} 휴장일 — 점검 생략")
        return 3
    past = [d for d in tdays if d < today]
    prev = past[-1] if past else today - dt.timedelta(days=1)

    # ① 홈 카드
    try:
        r = get(f"{SITE}/index.html")
        cards = card_dates(r.text) if r.ok else {}
        if not r.ok:
            issues.append({"kind": "page", "what": "홈 접속 실패", "detail": f"HTTP {r.status_code}"})
    except Exception as e:
        cards = {}
        issues.append({"kind": "page", "what": "홈 접속 실패", "detail": str(e)[:200]})
    for href, (name, task, rule) in CARDS.items():
        if not rule or not cards:
            continue
        if href not in cards:
            issues.append({"kind": "card", "what": f"홈 카드 없음: {name}", "card": href, "task": task})
            continue
        got = parse_date(cards[href])
        need, label = expected_min(rule, slot, today, prev, tdays, now)
        if got is None or (need and got < need):
            issues.append({"kind": "card", "what": f"홈 카드 날짜 오래됨: {name}",
                           "detail": f"카드 '{cards[href] or '없음'}' · 기대 {label}",
                           "card": href, "task": task})

    # ② 주요 페이지
    for p in PAGES:
        try:
            r = get(f"{SITE}/{p}")
            body = r.text if r.ok else ""
            bad = (not r.ok and f"HTTP {r.status_code}") or (len(body.encode()) < MIN_BYTES and "내용이 거의 없음") \
                or (STUB in body and p != "briefs.html" and "빈 안내문")
            if bad:
                issues.append({"kind": "page", "what": f"페이지 이상: {p}", "detail": bad, "card": p})
        except Exception as e:
            issues.append({"kind": "page", "what": f"페이지 접속 실패: {p}", "detail": str(e)[:150], "card": p})
    # ②-b 하위 탭 데이터 기준일
    for js, (name, task, rule, page) in DATA_PAGES.items():
        try:
            r = get(f"{SITE}/{js}")
            m = re.search(r'"(?:date|asof)":"(\d{4}-\d{2}-\d{2})"', r.text[:500]) if r.ok else None
            if not m:
                issues.append({"kind": "data", "what": f"데이터 파일 이상: {name}",
                               "detail": f"{js} " + (f"HTTP {r.status_code}" if not r.ok else "기준일을 읽지 못함"),
                               "card": page, "task": task})
                continue
            need, label = expected_min(rule, slot, today, prev, tdays, now)
            if need and parse_date(m.group(1)) < need:
                issues.append({"kind": "data", "what": f"페이지 기준일 오래됨: {name}",
                               "detail": f"기준일 '{m.group(1)}' · 기대 {label}", "card": page, "task": task})
        except Exception as e:
            issues.append({"kind": "data", "what": f"데이터 파일 접속 실패: {name}", "detail": str(e)[:150],
                           "card": page, "task": task})

    # ②-c 폴리마켓 내용(날짜는 홈 카드가 보지만, 수집 API 가 바뀌면 날짜는 새로운데 속이 빈다)
    issues += polymarket_content()

    ymd = today.strftime("%Y%m%d")
    try:
        r = get(f"{SITE}/brief_{ymd}.html")
        if not r.ok or STUB in r.text:
            issues.append({"kind": "brief", "what": "오늘 시황 페이지가 비어 있음",
                           "detail": f"brief_{ymd}.html " + (f"HTTP {r.status_code}" if not r.ok else "안내문")})
    except Exception as e:
        issues.append({"kind": "brief", "what": "오늘 시황 페이지 접속 실패", "detail": str(e)[:150]})

    # ③ GitHub 원본 파일
    git("fetch", "-q", "origin", "main")
    d = today.isoformat()
    need_files = [(f"briefs/{d}.md", "오늘 시황 원본(md)", "brief"),
                  (f"docs/data/gaze/{d}.json", "시장의 시선", "gaze")]
    if slot == "pm":
        need_files.append((f"docs/data/close/{d}.md", "마감시황 요약", "close"))
    for path, name, kind in need_files:
        if not origin_has(path):
            local = (BASE / path).exists()
            issues.append({"kind": kind, "what": f"GitHub 에 없음: {name}",
                           "detail": f"{path} (PC 에는 {'있음 — 커밋·푸시 누락' if local else '없음'})",
                           "path": path, "local": local})

    # ④ 예약 작업
    try:
        issues += task_failures(today)
    except Exception as e:
        issues.append({"kind": "task", "what": "작업 스케줄러 조회 실패", "detail": str(e)[:200]})

    # ⑤ 로컬 git
    if (BASE / ".git" / "rebase-merge").exists() or (BASE / ".git" / "rebase-apply").exists():
        issues.append({"kind": "git", "what": "git 리베이스가 멈춰 있음", "detail": ".git/rebase-merge 존재"})
    _, br = git("rev-parse", "--abbrev-ref", "HEAD")
    if br != "main":
        issues.append({"kind": "git", "what": f"현재 브랜치가 main 아님: {br}"})
    _, ahead = git("rev-list", "--count", "origin/main..HEAD")
    if ahead.isdigit() and int(ahead) > 0:
        issues.append({"kind": "git", "what": f"푸시 안 된 커밋 {ahead}개"})
    _, dirty = git("status", "--porcelain", "--untracked-files=no")
    if dirty:
        files = [ln[3:] for ln in dirty.splitlines() if ln.strip()]
        issues.append({"kind": "git", "what": f"추적 파일 미커밋 수정 {len(files)}개",
                       "detail": ", ".join(files[:8]), "files": files})

    res = {"checked_at": now.strftime("%Y-%m-%d %H:%M"), "slot": slot, "today": d,
           "prev_trading_day": prev.isoformat(), "status": "issues" if issues else "ok",
           "cards": cards, "issues": issues}
    log_history(a.log, now, slot, res["status"], issues)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"[자가 점검] {res['checked_at']} ({'아침' if slot == 'am' else '저녁'} 기준, 직전 거래일 {prev})")
        if not issues:
            print("이상 없음")
        for i, x in enumerate(issues, 1):
            print(f"{i}. [{x['kind']}] {x['what']}" + (f" — {x['detail']}" if x.get("detail") else ""))
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
