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
                               for i in r["items"]))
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


def _sector_files():
    return sorted(glob.glob(os.path.join(ROOT, "sector-report", "data", "20??-??-??.json")))


def sectors():
    """업종별 등락 — 주도섹터 리포트가 장 마감 뒤 모아 둔 자료(다음금융, 거래대금 가중 평균)."""
    files = _sector_files()
    days = [json.load(open(f, encoding="utf-8")) for f in files[-5:]]
    cur = days[-1]
    age = (datetime.date.today() - datetime.date.fromisoformat(cur["date"])).days
    P(f"기준일 {cur['date']} 종가" + (f"  ※ {age}일 전 자료 — 낡았으면 업종 주제는 피한다" if age > 4 else ""))
    for k in ("kospi", "kosdaq"):
        i = cur["index"][k]
        P(f"  {i['name']} {i['close']:,.2f} ({i['chg']:+.2f}%) · 오른 종목 {i['rise']} / 내린 종목 {i['fall']}"
          f" · 상한가 {i['upper']} / 하한가 {i['lower']}")
    top30 = {c["code"] for c in cur["caps"]["kospi"]}

    def line(s):
        return f"{s['name']} {s['chg']:+.2f}% (거래대금 {s['amt']:,}억)"

    P("  큰 업종 10개: " + " · ".join(line(s) for s in sorted(cur["large"], key=lambda s: -s["chg"])))
    mid = sorted(cur["mid"], key=lambda s: -s["chg"])
    P("  중간 업종 강한 순 7: " + " · ".join(line(s) for s in mid[:7]))
    P("  중간 업종 약한 순 7: " + " · ".join(line(s) for s in mid[:-8:-1]))
    P("  거래대금 많은 중간 업종 6: " + " · ".join(line(s) for s in sorted(cur["mid"], key=lambda s: -s["amt"])[:6]))

    def sub_line(s):
        big = [f"{t['name']} {t['chg']:+.2f}%" for t in s.get("tops", []) if t["code"] in top30]
        return f"    {s['name']}({s['mid']}) {s['chg']:+.2f}% · 거래대금 {s['amt']:,}억 · {s['n']}종목" + \
               (f" · 대표 대형주 {', '.join(big)}" if big else "")

    sub = sorted((s for s in cur["sub"] if s["amt"] >= 300), key=lambda s: -s["chg"])
    P("  작은 업종 강한 순 8 (거래대금 300억 이상만):")
    for s in sub[:8]:
        P(sub_line(s))
    P("  작은 업종 약한 순 8 (거래대금 300억 이상만):")
    for s in sub[:-9:-1]:
        P(sub_line(s))

    if len(days) >= 3:
        P(f"  최근 {len(days)}거래일 흐름 ({days[0]['date']}~{cur['date']}) — 누적은 날마다의 등락률을 이어 곱한 근사치다."
          " 인용할 때 '약'을 붙이고 출처 끝에 '일별 등락률 누적 계산'이라고 적는다.")
        for label, key in (("큰 업종", "large"), ("중간 업종", "mid")):
            acc = {}
            for d in days:
                for s in d[key]:
                    a = acc.setdefault(s["name"], [1.0, 0, 0])
                    a[0] *= 1 + s["chg"] / 100
                    a[1] += s["chg"] > 0
                    a[2] += 1
            rank = sorted(acc.items(), key=lambda kv: -kv[1][0])
            show = rank if key == "large" else rank[:6] + rank[-6:]
            P(f"    {label}: " + " · ".join(f"{n} 약 {100 * (v[0] - 1):+.1f}%({v[2]}일 중 {v[1]}일 상승)" for n, v in show))


def caps():
    cur = json.load(open(_sector_files()[-1], encoding="utf-8"))
    P(f"기준일 {cur['date']} 종가. 토론에서 이름을 들 수 있는 개별 종목은 이 30개까지다.")
    c = cur["caps"]["kospi"]
    for i in range(0, len(c), 6):
        P("  " + " · ".join(f"{x['rank']}.{x['name']} {x['chg']:+.2f}%" for x in c[i:i + 6]))
    up = sum(x["chg"] > 0 for x in c)
    P(f"  30개 중 오른 종목 {up} · 내린 종목 {sum(x['chg'] < 0 for x in c)}")


WORLD = [
    ("_GSPC", "S&P500"), ("_NDX", "나스닥100"), ("IWM", "미국 중소형주(러셀2000 ETF)"),
    ("SOXX", "미국 반도체 ETF(SOXX)"), ("EWY", "한국 ETF(EWY, 달러 기준)"), ("EWJ", "일본 ETF(EWJ)"),
    ("MCHI", "중국 ETF(MCHI)"), ("TLT", "미국 장기 국채 ETF(TLT)"), ("HYG", "미국 하이일드 채권 ETF(HYG)"),
    ("GLD", "금 ETF(GLD)"), ("USO", "원유 ETF(USO)"), ("BTC-USD", "비트코인"),
]
US_SECTORS = [
    ("XLK", "기술"), ("XLC", "통신서비스"), ("XLY", "경기소비재"), ("XLF", "금융"), ("XLI", "산업재"),
    ("XLV", "헬스케어"), ("XLE", "에너지"), ("XLB", "소재"), ("XLP", "필수소비재"), ("XLU", "유틸리티"), ("XLRE", "리츠"),
]


def _bars(sym):
    return json.load(open(os.path.join(ROOT, "docs", "data", f"{sym}.json"), encoding="utf-8"))["bars"]


def _chg(b, n):
    """등락률은 배당·분배금을 반영한 수정 종가(7번째 칸)로 잰다 — ETF 는 분배락 날 종가만 보면 급락처럼 보인다."""
    k = 6 if len(b[-1]) > 6 else 4
    return 100 * (b[-1][k] / b[-1 - n][k] - 1)


def world():
    P("종가와 1일 / 5거래일 / 20거래일 등락률(분배금 반영). 날짜를 꼭 확인한다 — 간밤 미국장이 아직 안 들어와 하루 늦을 수 있다"
      "(간밤 움직임은 시장의 시선 쪽이 더 새롭다). ETF 하루 등락이 지수와 동떨어지게 크면 분배락일 수 있으니 쓰지 않는다."
      " 달러는 위 '환율' 구역의 원/달러를 쓴다.")
    for sym, name in WORLD:
        try:
            b = _bars(sym)
            P(f"  {name} {b[-1][0]} 종가 {b[-1][4]:,.2f}  {_chg(b, 1):+.2f}% / {_chg(b, 5):+.1f}% / {_chg(b, 20):+.1f}%")
        except Exception as e:
            P(f"  {name}: 읽지 못함 ({type(e).__name__})")
    rows = []
    for sym, name in US_SECTORS:
        try:
            b = _bars(sym)
            rows.append((name, sym, b[-1][0], _chg(b, 1), _chg(b, 5), _chg(b, 20)))
        except Exception:
            pass
    if rows:
        P(f"  미국 업종 ETF ({rows[0][2]} 종가, 20거래일 등락률 순):")
        P("    " + " · ".join(f"{n}({s}) {c1:+.2f}% / {c5:+.1f}% / {c20:+.1f}%"
                              for n, s, _, c1, c5, c20 in sorted(rows, key=lambda r: -r[5])))


def breadth():
    rows = rows_of("docs/data/market_history.csv")

    def last(col):
        """그 칸에 값이 있는 가장 최근 줄과 5거래일 전 줄."""
        filled = [r for r in rows if r.get(col)]
        return filled[-1], (filled[-6] if len(filled) >= 6 else None)

    def show(label, col, fmt="{:,.2f}", unit=""):
        cur, prev = last(col)
        v = float(cur[col])
        s = f"  {label} {cur['date']} " + fmt.format(v) + unit
        if prev:
            s += f" (5거래일 전 {prev['date']} " + fmt.format(float(prev[col])) + unit + ")"
        P(s)

    show("원/달러 환율", "usdkrw", "{:,.1f}", "원")
    show("VKOSPI(코스피 변동성 지수)", "vkospi")
    show("풋콜비율", "putcall", "{:.3f}")
    show("시가총액 상위 10종목 거래대금 비중", "top10_share", "{:.1f}", "%")
    show("200일선 위 종목 비율(전 종목)", "all_ma200", "{:.1f}", "%")
    cur, _ = last("ew_close")
    filled = [r for r in rows if r.get("ew_close") and r.get("kospi_close")]
    if len(filled) > 20:
        a, b = filled[-1], filled[-21]
        ew = 100 * (float(a["ew_close"]) / float(b["ew_close"]) - 1)
        ks = 100 * (float(a["kospi_close"]) / float(b["kospi_close"]) - 1)
        P(f"  20거래일({b['date']}→{a['date']}) 등락률: 코스피 {ks:+.1f}% vs 동일가중 지수 {ew:+.1f}%"
          "  (동일가중 = 모든 종목을 같은 비중으로 본 지수. 코스피보다 많이 뒤지면 대형주만 오른 장)")
    P(f"  신고가 {cur['all_nh']} / 신저가 {cur['all_nl']} 종목 ({cur['date']})")


def crypto():
    j = json.load(open(os.path.join(ROOT, "docs", "data", "crypto_summary.json"), encoding="utf-8"))
    P(f"기준 {j['date']}  비트코인 {j['btc_price']:,.0f}달러 (24시간 {j['btc_chg_24h']:+.2f}%) · RSI14 {j['rsi14']:.1f}"
      f" · MVRV {j['mvrv']:.2f}")
    P(f"  비트코인 현물 ETF 순유입 {j['etf_last_date']} {j['etf_last_flow']:+,.1f}백만 달러 · 최근 5일 합계 {j['etf_5d_sum']:+,.1f}백만 달러")
    P(f"  이더리움 현물 ETF 순유입 {j['eth_etf_last_date']} {j['eth_etf_last_flow']:+,.1f}백만 달러 · 최근 5일 합계 {j['eth_etf_5d_sum']:+,.1f}백만 달러")


def recent_debates():
    files = sorted(glob.glob(os.path.join(ROOT, "docs", "data", "debate", "20??-??-??.json")))[-5:]
    if not files:
        P("(아직 없음)")
    topics = []
    for f in files:
        d = json.load(open(f, encoding="utf-8"))
        w = d.get("wrapup") or {}
        topics.append(d.get("topic", "분야 미기록"))
        P(f"  {d['date']}  [{topics[-1]}]  {d['title']}")
        P(f"      한 줄: {w.get('oneline', '')}")
        for t in w.get("watch", []):
            P(f"      다음에 볼 것: {t}")
    if topics:
        P("  최근 분야 순서: " + " → ".join(topics))
        P(f"  ※ 오늘은 '{topics[-1]}' 과 다른 분야에서 고른다(README '주제 고르기').")


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    now = datetime.datetime.now()
    P(f"AI 토론 재료 — {now:%Y-%m-%d %H:%M} 수집. 국내 숫자는 대부분 직전 거래일 종가 기준이다.")
    section("최근 토론 (같은 분야를 이틀 잇지 않는다. '다음에 볼 것'의 결과는 오늘 토론에서 되짚는다)", recent_debates)
    section("시장의 시선 — 출처: 시장의 시선 M/D", gaze)
    section("업종별 등락 — 출처: 다음금융 업종 시세 M/D (거래대금 가중 평균)", sectors)
    section("코스피 시가총액 상위 30 — 출처: 다음금융 M/D 종가", caps)
    section("환율·변동성·쏠림 — 출처: 알파노트 시장 온도계 M/D", breadth)
    section("세계 자산·미국 업종 — 출처: 알파노트 차트 데이터 M/D 종가", world)
    section("크립토 — 출처: 알파노트 크립토 대시보드 M/D", crypto)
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
