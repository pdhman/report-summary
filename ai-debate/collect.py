# -*- coding: utf-8 -*-
"""AI 토론 재료 모으기: PC 에 이미 있는 자료에서 오늘 토론에 쓸 숫자를 한 번에 뽑아 출력한다.

사용법:  python -X utf8 ai-debate/collect.py
읽기만 한다(아무 파일도 쓰지 않는다). 한 구역이 실패해도 나머지는 계속 나온다.
여기 나온 숫자만 조사 메모(facts)에 옮겨 적으면 되고, 출처 표기는 각 구역 제목의
'출처:' 를 그대로 쓴다. 계산한 값(비중·배수 등)은 출처 끝에 계산식을 붙인다.
"""
import csv
import datetime
import glob
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def P(*a):
    print(*a)


def section(title, fn):
    P(f"\n===== {title} =====")
    try:
        fn()
    except Exception as e:
        P(f"(이 구역은 읽지 못함: {type(e).__name__}: {e})")


def rows_of(path):
    with open(os.path.join(ROOT, path), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def won(v):
    """억원 → '1조 2,345억' 표기."""
    v = int(v)
    s, a = ("-" if v < 0 else "+"), abs(v)
    return f"{s}{a // 10000}조 {a % 10000:,}억" if a >= 10000 else f"{s}{a:,}억"


def gaze():
    files = sorted(glob.glob(os.path.join(ROOT, "docs", "data", "gaze", "20??-??-??.json")))
    cur = json.load(open(files[-1], encoding="utf-8"))
    today = datetime.date.today().isoformat()
    P(f"기준일 {cur['date']}" + ("" if cur["date"] == today else f"  ※ 오늘({today}) 것이 아님"))
    P("요약:", cur.get("summary", ""))
    for c in cur.get("changes", []):
        P("  *", c)
    for it in sorted(cur["items"], key=lambda i: i["rank"]):
        P(f"  {it['rank']}. {it['name']}  웨이트 {it['weight']}  {it.get('direction', '')}")
        for pt in it.get("points", []):
            P("      -", pt)
        if it.get("trigger"):
            P("      다음 트리거:", it["trigger"])
    for i in cur.get("indicators", []):
        P(f"  지표 {i['name']}: {i['value']} (기준 {i.get('line', '')})")
    for w in cur.get("watch", []):
        P("  관찰:", w)


def flows(name, path):
    def run():
        rows = rows_of(path)
        P("단위 억원. 최근 8거래일 (개인 / 외국인 / 기관 / 기타법인)")
        for r in rows[-8:]:
            P(f"  {r['date']}  {int(r['individual']):>8,} / {int(r['foreign']):>8,} / "
              f"{int(r['inst_total']):>8,} / {int(r['other_corp']):>8,}"
              f"   (금융투자 {int(r['fin_invest']):,} · 투신 {int(r['invest_trust']):,} · 연기금 {int(r['pension']):,})")
        sign = 1 if int(rows[-1]["foreign"]) > 0 else -1
        streak, acc = 0, {"foreign": 0, "inst_total": 0, "individual": 0, "other_corp": 0}
        for r in reversed(rows):
            if int(r["foreign"]) * sign <= 0:
                break
            streak += 1
            for k in acc:
                acc[k] += int(r[k])
        start = rows[-streak]["date"]
        P(f"외국인 {streak}거래일 연속 {'순매수' if sign > 0 else '순매도'} ({start}~{rows[-1]['date']}), 합계 {won(acc['foreign'])}")
        P(f"  같은 기간 기관 {won(acc['inst_total'])} · 개인 {won(acc['individual'])} · 기타법인 {won(acc['other_corp'])}")
    return run


def index(name, path):
    def run():
        c = [(r["date"], float(r["close"]), r.get("change_pct", "")) for r in rows_of(path)]
        d, v, chg = c[-1]
        P(f"{name} {d} 종가 {v:,.2f} ({chg}%)")
        P("  최근 6거래일:", ", ".join(f"{x[0][5:]} {x[1]:,.2f}({x[2]}%)" for x in c[-6:]))
        for n in (20, 60, 250):
            w = c[-n:]
            if len(w) < n:
                continue
            hi, lo = max(w, key=lambda x: x[1]), min(w, key=lambda x: x[1])
            P(f"  {n}거래일 고점 {hi[1]:,.2f}({hi[0]}) 대비 {100 * (v / hi[1] - 1):+.1f}% · "
              f"저점 {lo[1]:,.2f}({lo[0]}) 대비 {100 * (v / lo[1] - 1):+.1f}%")
    return run


def stock(code, name):
    def run():
        b = json.load(open(os.path.join(ROOT, "docs", "data", f"{code}.json"), encoding="utf-8"))["bars"]
        last = b[-1]
        P(f"{name} {last[0]} 종가 {last[4]:,.0f}원 (전일 대비 {100 * (last[4] / b[-2][4] - 1):+.2f}%)"
          "  ※ 이 파일은 하루 늦을 수 있음 — 날짜를 확인하고, 더 최신 종가는 시장의 시선 지표를 쓴다")
        for n in (20, 60, 250):
            w = b[-n:]
            hi = max(w, key=lambda x: x[4])
            lo = min(w, key=lambda x: x[4])
            P(f"  {n}거래일 종가 고점 {hi[4]:,.0f}({hi[0]}) 대비 {100 * (last[4] / hi[4] - 1):+.1f}% · "
              f"저점 {lo[4]:,.0f}({lo[0]}) 대비 {100 * (last[4] / lo[4] - 1):+.1f}%")
    return run


def export_flash():
    t = open(os.path.join(ROOT, "export-alpha", "export_flash.js"), encoding="utf-8").read()
    j = json.loads(t[t.index("{"):t.rindex("}") + 1])
    for r in j["releases"][:2]:
        e = r["exp"]
        P(f"{r['title']} (발표 {r.get('released', '')})")
        P(f"  전체 수출 {e['usd'] / 100:,.1f}억 달러 ({e['yoy']:+.1f}%)"
          + (f", 일평균 {r['dailyYoy']:+.1f}%" if r.get("dailyYoy") is not None else ""))
        P("  품목: " + " · ".join(f"{i['name']} {i['usd'] / 100:,.1f}억달러({i['yoy']:+.1f}%, 일평균 {i['adj']:+.1f}%)"
                               for i in r["items"][:6]))
        if r.get("countries"):
            P("  국가: " + " · ".join(f"{c['name']} {c['usd'] / 100:,.1f}억달러({c['yoy']:+.1f}%)"
                                   for c in r["countries"][:5]))


def thermo():
    m = json.load(open(os.path.join(ROOT, "docs", "data", "market_summary.json"), encoding="utf-8"))
    P(f"기준일 {m['date']}  종합 {m['overall']}점 · 추세(폭) {m['trend']} · 투기 {m['spec']} · 쏠림 {m['conc']} · "
      f"레버리지 {m['lev']} · 공포탐욕 {m['fg']}")
    P(f"  200일선 위 종목 {m['ma200']}% · 신고가 {m['nh']} / 신저가 {m['nl']} · 상승 {m['adv']} / 하락 {m['dec']}")
    if m.get("trdval") is not None:
        P(f"  코스피 거래대금 {m['trdval']}조 원 (20일 평균 대비 {m.get('trdval_vs20')}%"
          + (", 잠정" if m.get("trdval_prov") else "") + ")")
    P("  해석:", m.get("interp", {}).get("main", ""))
    P("       ", m.get("interp", {}).get("summary", ""))


def polymarket():
    j = json.load(open(os.path.join(ROOT, "docs", "data", "polymarket_summary.json"), encoding="utf-8"))
    P(f"기준 {j['date']}  국면 {j.get('regime_name', '')}")
    f = j.get("fomc") or {}
    if f.get("top"):
        P(f"  {f.get('title', 'FOMC')}: {f['top']['label']} 확률 {100 * f['top']['prob']:.1f}%")
    r = j.get("recession") or {}
    if r.get("prob") is not None:
        P(f"  미국 침체({r.get('year', '')}년 말까지) 확률 {100 * r['prob']:.1f}%")


def memory():
    j = json.load(open(os.path.join(ROOT, "memory-cycle", "data", "cycle_view_manual.json"), encoding="utf-8"))
    P(f"기준 {j.get('as_of', '')}")
    for r in j["rows"]:
        P(f"  {r['area']}: {r['label']}")
        for n in (r.get("note") or [])[:2]:
            P("      -", n)


def recent_debates():
    files = sorted(glob.glob(os.path.join(ROOT, "docs", "data", "debate", "20??-??-??.json")))[-5:]
    if not files:
        P("(아직 없음)")
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        w = d.get("wrapup") or {}
        P(f"  {d['date']}  {d['title']}")
        P(f"      한 줄: {w.get('oneline', '')}")
        for t in w.get("watch", []):
            P(f"      다음에 볼 것: {t}")


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    now = datetime.datetime.now()
    P(f"AI 토론 재료 — {now:%Y-%m-%d %H:%M} 수집. 국내 숫자는 대부분 직전 거래일 종가 기준이다.")
    section("최근 토론 (같은 주제 반복 금지, '다음에 볼 것'의 결과는 오늘 토론에서 되짚는다)", recent_debates)
    section("시장의 시선 — 출처: 시장의 시선 M/D", gaze)
    section("코스피 수급 — 출처: 알파노트 수급 동향 (KRX 정규장 기준)", flows("코스피", "수급모니터링/data/kospi.csv"))
    section("코스닥 수급 — 출처: 알파노트 수급 동향 (KRX 정규장 기준)", flows("코스닥", "수급모니터링/data/kosdaq.csv"))
    section("코스피 지수 — 출처: 알파노트 수급 동향 지수 종가", index("코스피", "수급모니터링/data/index_kospi.csv"))
    section("코스닥 지수 — 출처: 알파노트 수급 동향 지수 종가", index("코스닥", "수급모니터링/data/index_kosdaq.csv"))
    section("삼성전자 — 출처: 알파노트 차트 데이터", stock("005930.KS", "삼성전자"))
    section("SK하이닉스 — 출처: 알파노트 차트 데이터", stock("000660.KS", "SK하이닉스"))
    section("관세청 수출 속보 — 출처: 관세청 M/D 잠정치", export_flash)
    section("시장 온도계 — 출처: 알파노트 시장 온도계 M/D", thermo)
    section("폴리마켓 — 출처: 폴리마켓 (알파노트 폴리마켓 탭)", polymarket)
    section("메모리 사이클 — 출처: 알파노트 메모리 탭", memory)


if __name__ == "__main__":
    main()
