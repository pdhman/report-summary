#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
 AI 사이클 리스크 모니터  (ai_cycle_monitor.py)
================================================================================
"호황은 어떻게 끝나는가" — 3가지 종료 경로를 무료 데이터로 추적하는 모니터.

  [1] 공급과잉 (1999년형) : GPU 임대가격(500.farm, H100·B200 '임대중' 중앙값),
                            데이터센터 REIT(DLR/EQIX), 공실률(CBRE → 수동 입력)
  [2] 수요둔화 (2022년형) : Hyperscaler(MSFT/GOOGL/AMZN/META) 분기 매출 YoY,
                            클라우드 부문(Azure/AWS/GCP) YoY (실적발표 → 수동 입력)
  [3] 레버리지 (2008년형) : BBB·HY 신용 스프레드(FRED), 네오클라우드 주가
                            (CRWV/NBIS/IREN/APLD), 오라클(ORCL) 낙폭,
                            사모신용/BDC 프록시(BIZD/PBDC)

사용법
------
  pip install yfinance pandas requests

  python ai_cycle_monitor.py            # 실데이터 수집 → dashboard.html 생성
  python ai_cycle_monitor.py --sample   # 네트워크 없이 예시 데이터로 생성(레이아웃 확인용)

  * 최초 실행 시 manual_data.json 이 생성됩니다. 공실률·클라우드 부문 YoY 등
    "무료 API가 없는" 항목은 이 파일에 분기/반기마다 직접 숫자를 채워 넣으세요.
  * GPU 임대가격과 분기 매출은 실행할 때마다 로컬 CSV에 누적 저장되어
    실행 횟수가 쌓일수록 히스토리가 길어집니다. (cron/작업스케줄러로 매일 실행 권장)

출력: dashboard.html (단일 파일, 브라우저로 열면 됨)
================================================================================
"""

import argparse
import csv
import io
import json
import math
import os
import random
import sys
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MANUAL_JSON = os.path.join(BASE_DIR, "manual_data.json")
GPU_HISTORY_CSV = os.path.join(BASE_DIR, "gpu_rental_history.csv")
REVENUE_CACHE_CSV = os.path.join(BASE_DIR, "revenue_history.csv")
CRWV_CAPEX_CSV = os.path.join(BASE_DIR, "crwv_capex_history.csv")
HS_CAPEX_CSV = os.path.join(BASE_DIR, "hyperscaler_capex_history.csv")
ORCL_RPO_CSV = os.path.join(BASE_DIR, "orcl_rpo_history.csv")
TOKEN_PXQ_CSV = os.path.join(BASE_DIR, "token_pxq_history.csv")   # date,tokens,spend_usd,price_per_1m,coverage
OR_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
COMPUTE_TASK_CSV = os.path.join(BASE_DIR, "compute_task_history.csv")
# date,requests,tok_per_req,frontier_price,tier_gap,cn_share,gpu_util_h100,gpu_util_b200
CN_MODEL_RE = r"^(qwen|deepseek|moonshotai|z-ai|zhipu|baidu|minimax|bytedance|tencent|stepfun|01-ai|alibaba)/"
CAPEX_CIK = {"GOOGL": "0001652044", "MSFT": "0000789019", "AMZN": "0001018724",
             "META": "0001326801", "ORCL": "0001341439",
             "SPCX": "0001181412"}   # 스페이스X(2026-06 상장, xAI 포함) — Bloomberg 집계 2026-10월부터 6사
CAPEX_CORE = ["GOOGL", "MSFT", "AMZN", "META", "ORCL"]   # 연간 실적 인정에 반드시 필요한 5사
CAPEX_CONCEPTS = ["PaymentsToAcquirePropertyPlantAndEquipment",
                  "PaymentsToAcquireProductiveAssets",
                  "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets"]
OUTPUT_HTML = os.path.join(BASE_DIR, "dashboard.html")

# ──────────────────────────────────────────────────────────────────────────────
# 설정
# ──────────────────────────────────────────────────────────────────────────────
NEOCLOUD = ["CRWV", "NBIS", "IREN", "APLD"]       # 네오클라우드 (GPU 클라우드)
GPU_MODELS = ["H100 SXM", "B200"]                  # 임대가 추적 대상 (구세대 + 최신세대)
DC_REIT = ["DLR", "EQIX"]                          # 데이터센터 REIT
PRIVATE_CREDIT = ["BIZD", "PBDC"]                  # BDC/사모신용 상장 프록시
HYPERSCALER = ["MSFT", "GOOGL", "AMZN", "META"]
ORACLE = "ORCL"
MEMORY_TICKER = "MU"                               # HBM 주문 프록시 (회계분기 2·5·8·11월 — 조기 신호)
FRED_SERIES = {
    "AA_OAS": "BAMLC0A2CAA",      # ICE BofA AA 회사채 OAS (MSFT/GOOGL/AMZN/META=AA급 프록시)
    "BBB_OAS": "BAMLC0A4CBBB",    # ICE BofA BBB 회사채 OAS (오라클=BBB 프록시)
    "HY_OAS": "BAMLH0A0HYM2",     # ICE BofA 하이일드 OAS
    "CCC_OAS": "BAMLH0A3HYC",     # ICE BofA CCC 이하 OAS (최약체 차입 창구 — 저신용 조달 용이성)
}
PRICE_LOOKBACK = "2y"

# 경계 임계값 (신호등 판정 기준 — 취향에 맞게 조정)
TH = {
    "gpu_rent_chg_90d": -20.0,     # GPU 임대중 중앙값 90일 변화율(%) — H100·B200 공통 임계값
    "dc_reit_chg_180d": -15.0,     # DC REIT 6개월 수익률(%) 이 값 이하 → 경계
    "vacancy_pct": 5.0,            # 데이터센터 공실률(%) 이 값 이상 → 경계
    "hs_yoy_consec_slowdown": 2,   # 합산 매출 YoY 연속 둔화 분기 수 → 경계
    "cloud_yoy_floor": 20.0,       # 클라우드 부문 YoY(%) 이 값 미만 → 경계
    "nvda_dc_yoy_floor": 20.0,     # NVIDIA DC 매출 YoY(%) 이 값 미만 → 경계 (국면 악화 확정)
    "nvda_dc_qoq": 0.0,            # NVIDIA DC 매출 QoQ(%) 이 값 이하 → 경계 (성장 정지 조기 경보)
    "capex_runrate_vs_ttm": 0.0,   # 6사 capex 런레이트(최근2Q×2)가 직전 4분기 합 이하(가속 멈춤) → 경계
    "capex_consensus_rev": -5.0,   # 6사 capex 내년 컨센서스가 직전 집계 대비 이 % 이하(하향 수정) → 경계
    "ocf_consensus_rev": -5.0,     # 6사 영업현금흐름 내년 컨센서스가 직전 집계 대비 이 % 이하 → 경계(돈을 덜 버는 신호)
    "bbb_oas_level": 200.0,        # BBB OAS(bp) 이 값 이상 → 경계
    "bbb_oas_chg_90d": 50.0,       # BBB OAS 90일 상승폭(bp) 이 값 이상 → 경계
    "aa_oas_chg_90d": 30.0,        # AA OAS 90일 상승폭(bp) 이 값 이상 → 경계 (하이퍼스케일러급)
    "orcl_cds_level": 200.0,       # 오라클 5Y CDS(bp, 수동 스냅샷) 이 값 이상 → 경계
    "crwv_cds_level": 1000.0,      # 코어위브 5Y CDS(bp, 수동) 이 값 이상 → 경계 (S&P Global MI: 1,000bp+ = 신용 디스트레스)
    "hy_oas_level": 450.0,         # 하이일드 OAS(bp) 이 값 이상 → 경계 (신용시장 전반 스트레스)
    "ccc_oas_chg_90d": 150.0,      # CCC OAS 90일 상승폭(bp) 이 값 이상 → 경계 (최약체 조달창구 경색)
    "orcl_rpo_qoq": 0.0,           # 오라클 RPO QoQ(%) 이 값 이하 → 경계 (계약 취소/전환 실패)
    "mu_slowdown_q": 2,            # 마이크론 매출 YoY 연속 둔화 분기 이상 → 경계 (HBM 주문 프록시)
    "pxq_chg_13w": 0.0,            # AI 토큰 지출(P×Q) 13주 변화(%) 이 값 이하 → 경계 (제번스 역전)
    "ct_requests_chg_13w": 0.0,    # AI 요청 수 13주 변화(%) 이 값 이하 → 경계 (작업 수 정체)
    "lab_rev_growth_ann": 50.0,    # 오픈AI+앤트로픽 연환산 매출의 최근 6개월 증가 속도(연율 %) 이 값 이하 → 경계
    "gpu_util_floor": 60.0,        # GPU 가동률 프록시(임대중 비율 %) 이 값 미만 → 경계 (유휴 GPU 증가)
    "neocloud_drawdown": -50.0,    # 네오클라우드 평균 52주 낙폭(%) → 경계
    "crwv_capex_yoy": 0.0,         # CRWV 분기 capex YoY(%) 이 값 이하(감소 전환) → 경계
    "crwv_op_consensus_rev": -10.0,  # 코어위브 내년 영업이익 컨센서스가 직전 집계 대비 이 % 이하 → 경계
    "orcl_drawdown": -40.0,        # 오라클 52주 낙폭(%) → 경계
    "bdc_chg_180d": -15.0,         # BDC 프록시 6개월 수익률(%) → 경계
}


# ──────────────────────────────────────────────────────────────────────────────
# 유틸
# ──────────────────────────────────────────────────────────────────────────────
def log(msg):
    print(f"[monitor] {msg}")


def pct(a, b):
    """b 대비 a 의 % 변화"""
    if a is None or b is None or b == 0:
        return None
    return round((a / b - 1.0) * 100.0, 1)


def series_to_lists(s):
    """pandas Series(DatetimeIndex) → (dates[], values[])"""
    s = s.dropna()
    return [d.strftime("%Y-%m-%d") for d in s.index], [round(float(v), 2) for v in s.values]


def change_over_days(s, days):
    """일별 Series 에서 최근값 vs days일 전 값의 % 변화"""
    s = s.dropna()
    if len(s) < 2:
        return None
    last = s.iloc[-1]
    cutoff = s.index[-1] - timedelta(days=days)
    past = s[s.index <= cutoff]
    if past.empty:
        return None
    return pct(float(last), float(past.iloc[-1]))


def drawdown_from_52w_high(s):
    s = s.dropna()
    if s.empty:
        return None
    recent = s[s.index >= s.index[-1] - timedelta(days=365)]
    return pct(float(s.iloc[-1]), float(recent.max()))


# ──────────────────────────────────────────────────────────────────────────────
# 수동 입력 파일 (무료 API가 없는 데이터)
# ──────────────────────────────────────────────────────────────────────────────
MANUAL_TEMPLATE = {
    "_설명": {
        "datacenter_vacancy": "CBRE 'North America Data Center Trends' 반기 보고서(무료 공개)에서 공실률을 옮겨 적으세요. https://www.cbre.com/insights",
        "cloud_segment_yoy": "분기 실적발표에서 Azure/AWS/Google Cloud 매출 YoY(%)를 옮겨 적으세요. 각사 IR 페이지 또는 실적 기사.",
        "notes": "값을 채우면 대시보드의 해당 차트가 자동으로 갱신됩니다. 비워두면 '수동 입력 대기'로 표시됩니다.",
    },
    "datacenter_vacancy": [
        # {"date": "2025-H2", "region": "북미 1차 시장", "vacancy_pct": 1.6, "source": "CBRE"},
    ],
    "cloud_segment_yoy": {
        # "2025Q4": {"Azure": 31.0, "AWS": 17.0, "Google Cloud": 30.0},
    },
}


def load_manual():
    if not os.path.exists(MANUAL_JSON):
        with open(MANUAL_JSON, "w", encoding="utf-8") as f:
            json.dump(MANUAL_TEMPLATE, f, ensure_ascii=False, indent=2)
        log(f"수동 입력 템플릿 생성: {MANUAL_JSON} (공실률/클라우드 YoY를 채워 넣으세요)")
    with open(MANUAL_JSON, encoding="utf-8") as f:
        return json.load(f)


# ──────────────────────────────────────────────────────────────────────────────
# 데이터 수집 (실데이터 모드)
# ──────────────────────────────────────────────────────────────────────────────
def fetch_prices(tickers):
    import yfinance as yf
    log(f"주가 수집: {', '.join(tickers)}")
    df = yf.download(tickers, period=PRICE_LOOKBACK, interval="1d",
                     auto_adjust=True, progress=False)["Close"]
    if hasattr(df, "columns") and df.__class__.__name__ == "Series":
        df = df.to_frame(tickers[0])
    return df


_FRED_DIRECT_OK = True  # 직접 접속이 한 번 실패하면 이후 시리즈는 바로 프록시로


def _fred_csv_text(series_id, cosd=None):
    """FRED fredgraph.csv — 직접 접속이 막힌 네트워크(해외 IP 차단)에서는
    미국 경유 공개 프록시(allorigins.win)로 폴백.
    cosd(시작일)를 주면 그 이후 구간만 요청 — 프록시가 전체 히스토리(수십 년치)
    응답에서 520/522를 자주 내므로, 캐시가 있을 땐 최근분만 받아 병합한다."""
    global _FRED_DIRECT_OK
    import requests
    import urllib.parse
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    if cosd:
        url += f"&cosd={cosd}"
    if _FRED_DIRECT_OK:
        try:
            r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            return r.text
        except Exception as e:
            _FRED_DIRECT_OK = False
            log(f"FRED 직접 접속 실패({type(e).__name__}) → r.jina.ai 프록시 폴백")
    # 1순위 r.jina.ai — /data/<id>.txt 를 마크다운 표로 돌려준다(최근 약 3년).
    # fredgraph.csv 는 jina 가 content-type(application/csv)을 거부해 못 쓴다.
    # allorigins 가 520/522 를 연달아 낼 때(2026-11-04) 이 경로는 됐다.
    import re
    import time
    for attempt in range(3):
        try:
            r = requests.get(f"https://r.jina.ai/https://fred.stlouisfed.org/data/{series_id}.txt",
                             timeout=90, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            # 휴장일 값은 "." 이라 숫자로 시작하는 칸만 잡는다
            rows = re.findall(r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*(\d+(?:\.\d+)?)\s*\|", r.text)
            rows = [(d, v) for d, v in rows if not cosd or d >= cosd]
            if len(rows) < 5:
                raise ValueError(f"jina 응답에 관측값이 없음: {r.text[:80]!r}")
            return "observation_date," + series_id + "\n" + "\n".join(f"{d},{v}" for d, v in rows)
        except Exception as e:
            log(f"jina {series_id} 실패 {attempt + 1}/3 ({type(e).__name__}) → 재시도")
            time.sleep(5 * (attempt + 1))
    log(f"jina {series_id} 실패 → allorigins 프록시 폴백")
    # allorigins는 간헐적으로 5xx를 반환 → 백오프를 두고 raw/get 엔드포인트 교차 재시도
    import time
    q = urllib.parse.quote(url, safe="")
    last = None
    # 시리즈당 최대 ~2.5분(45초×3회+백오프) — 실패해도 로컬 캐시로 폴백되므로 오래 붙들지 않음
    for attempt, endpoint in enumerate(["raw", "get", "raw"]):
        try:
            r = requests.get(f"https://api.allorigins.win/{endpoint}?url={q}",
                             timeout=45, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            text = r.json().get("contents", "") if endpoint == "get" else r.text
            if text.startswith("data:"):  # /get은 base64 데이터 URI로 감싸서 반환
                import base64
                text = base64.b64decode(text.split(",", 1)[1]).decode("utf-8")
            if not text or "," not in text.splitlines()[0] or text.lstrip().startswith("<"):
                raise ValueError(f"프록시 응답이 CSV가 아님: {text[:80]!r}")
            return text
        except Exception as e:
            last = e
            time.sleep(5 * (attempt + 1))
    raise last


def fetch_fred(series_id, cached=None):
    """FRED — API 키 불필요한 fredgraph.csv 엔드포인트 (+프록시 폴백).
    cached(기존 캐시 Series, % 단위)가 있으면 마지막 날짜 30일 전부터만 받아 병합."""
    import pandas as pd
    cosd = None
    if cached is not None and len(cached) > 200:
        cosd = (cached.index[-1] - timedelta(days=30)).date().isoformat()
    df = pd.read_csv(io.StringIO(_fred_csv_text(series_id, cosd)))
    df.columns = ["date", "value"]
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"])
    s = df.set_index("date")["value"].dropna()
    if cosd:
        s = pd.concat([cached[cached.index < s.index[0]], s]) if len(s) else cached
    cutoff = s.index[-1] - timedelta(days=365 * 2)
    return s[s.index >= cutoff]


def _gpu_stats_500farm():
    """500.farm(vast.ai 통계 미러) — 모델별 verified 중앙값($/GPU/hr).
    '임대중(rented)'이 체결가 근사(1차 지표), '가용(available)'은 잔존 매물 호가(참고).
    vast.ai 직접 API는 로컬·GitHub 러너 모두 403이라 미러가 기본 소스."""
    import requests
    r = requests.get("https://500.farm/vastai-exporter/gpu-stats", timeout=30,
                     headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out = {}
    for m in r.json().get("models", []):
        if m.get("name") in GPU_MODELS:
            st = m.get("stats", {})

            def med(sec):
                for k in ("verified", "all", "unverified"):
                    rows = st.get(sec, {}).get(k) or []
                    # 표본 5건 미만 버킷은 노이즈 — 건너뜀 (얇은 P2P 시장의 순간 스냅샷 방어)
                    if rows and rows[0].get("price_median") and (rows[0].get("count") or 0) >= 5:
                        return round(float(rows[0]["price_median"]), 3)
                return None

            out[m["name"]] = (med("rented"), med("available"))
    if not out:
        raise ValueError("대상 GPU 모델을 찾지 못함")
    return out


def fetch_gpu_rental():
    """모델별(H100 SXM·B200) 임대중/가용 중앙값을 CSV에 누적.
    같은 날짜·모델 행은 최신 값으로 덮어쓴다. 수집 실패 시 기존 히스토리만 사용."""
    hist = read_gpu_history()
    try:
        stats = _gpu_stats_500farm()
        today = date.today().isoformat()
        for model, vals in stats.items():
            hist[(today, model)] = list(vals)
        with open(GPU_HISTORY_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for (d, model), (rented, avail) in sorted(hist.items()):
                w.writerow([d, model,
                            "" if rented is None else rented,
                            "" if avail is None else avail])
        log("GPU 임대가(500.farm): " + ", ".join(
            f"{m} 임대중 ${r:.2f}/가용 ${a:.2f}" if r is not None and a is not None
            else f"{m} 일부 누락" for m, (r, a) in stats.items()))
    except Exception as e:
        log(f"500.farm 수집 실패(기존 히스토리 사용): {e}")
    return hist


def read_gpu_history():
    """CSV(date,model,rented,avail) → {(date, model): [rented, avail]}"""
    out = {}
    if not os.path.exists(GPU_HISTORY_CSV):
        return out
    with open(GPU_HISTORY_CSV, encoding="utf-8") as f:
        for row in csv.reader(f):
            if len(row) >= 4:
                out[(row[0], row[1])] = [float(row[2]) if row[2] else None,
                                         float(row[3]) if row[3] else None]
    return out


def fetch_hyperscaler_revenue():
    """yfinance 분기 손익계산서에서 Total Revenue를 뽑아 로컬 CSV에 누적.
    (yfinance는 최근 5~6개 분기만 주므로, 누적 캐시로 히스토리를 길게 유지)"""
    import yfinance as yf
    cache = {}  # {(ticker, quarter_end): revenue}
    if os.path.exists(REVENUE_CACHE_CSV):
        with open(REVENUE_CACHE_CSV, encoding="utf-8") as f:
            for t, q, v in csv.reader(f):
                cache[(t, q)] = float(v)
    for t in HYPERSCALER + [MEMORY_TICKER]:
        try:
            inc = yf.Ticker(t).quarterly_income_stmt
            if inc is None or inc.empty or "Total Revenue" not in inc.index:
                continue
            for col, val in inc.loc["Total Revenue"].items():
                if val == val and val is not None:  # not NaN
                    cache[(t, col.strftime("%Y-%m-%d"))] = float(val)
        except Exception as e:
            log(f"{t} 분기매출 수집 실패: {e}")
    with open(REVENUE_CACHE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for (t, q), v in sorted(cache.items()):
            w.writerow([t, q, v])
    return cache


def _sec_quarterly_series(cik, concepts):
    """SEC XBRL 현금흐름 항목 → {분기말: 분기값}.
    10-Q 현금흐름은 회계연도 시작 기점 YTD 누적이라, 같은 시작일을 가진 값들 중
    분기말이 한 분기 간격인 쌍의 차분으로 분기값을 복원한다
    (회계연도가 1월 시작이 아닌 MSFT·ORCL 도 동일하게 처리됨)."""
    import requests
    entries = []
    for c in concepts:  # 태그를 갈아탄 회사(예: AMZN 2017)를 위해 전부 병합
        r = requests.get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{c}.json",
                         timeout=30, headers={"User-Agent": "aicyclemonitor personal research"})
        if r.status_code == 200:
            entries += r.json().get("units", {}).get("USD", [])
    best = {}  # (start, end) -> (filed, val) — 같은 기간은 최신 공시 우선
    for e in entries:
        if e.get("start") and e.get("end") and e.get("val") is not None:
            k = (e["start"], e["end"])
            if k not in best or e.get("filed", "") > best[k][0]:
                best[k] = (e.get("filed", ""), float(e["val"]))
    by_start = {}
    for (s, en), (_, v) in best.items():
        by_start.setdefault(s, {})[en] = v
    q = {}
    for s, ends in by_start.items():
        es = sorted(ends)
        for i, en in enumerate(es):
            dur = (date.fromisoformat(en) - date.fromisoformat(s)).days
            if 80 <= dur <= 100:  # 분기 단독값
                q[en] = ends[en]
            elif i > 0 and 80 <= (date.fromisoformat(en) - date.fromisoformat(es[i - 1])).days <= 100:
                q[en] = ends[en] - ends[es[i - 1]]  # YTD 차분
    return q


def fetch_crwv_capex():
    """CoreWeave 분기 capex를 SEC XBRL에서 수집해 CSV 누적. 실패 시 기존 캐시 사용."""
    cache = {}
    if os.path.exists(CRWV_CAPEX_CSV):
        with open(CRWV_CAPEX_CSV, encoding="utf-8") as f:
            for d, v in csv.reader(f):
                cache[d] = float(v)
    try:
        cache.update(_sec_quarterly_series("0001769628", CAPEX_CONCEPTS[:1]))
        with open(CRWV_CAPEX_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for d, v in sorted(cache.items()):
                w.writerow([d, v])
        if cache:
            last = sorted(cache)[-1]
            log(f"CRWV capex(SEC): 최근 {last} ${cache[last]/1e9:.1f}B, 총 {len(cache)}개 분기")
    except Exception as e:
        log(f"CRWV capex 수집 실패(기존 캐시 사용): {e}")
    return cache


def fetch_hyperscaler_capex():
    """5대 하이퍼스케일러 분기 capex(SEC)를 CSV에 누적 → {(ticker, 분기말): 값}"""
    cache = {}
    if os.path.exists(HS_CAPEX_CSV):
        with open(HS_CAPEX_CSV, encoding="utf-8") as f:
            for t, d, v in csv.reader(f):
                cache[(t, d)] = float(v)
    for t, cik in CAPEX_CIK.items():
        try:
            for en, v in _sec_quarterly_series(cik, CAPEX_CONCEPTS).items():
                if en >= "2023-01-01":
                    cache[(t, en)] = v
        except Exception as e:
            log(f"{t} capex 수집 실패(캐시 사용): {e}")
    with open(HS_CAPEX_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for (t, d), v in sorted(cache.items()):
            w.writerow([t, d, v])
    return cache


def fetch_orcl_rpo():
    """오라클 RPO(잔여수행의무 잔고, 시점값)를 SEC XBRL에서 수집해 CSV 누적.
    장기 컴퓨팅 계약의 총량 — 증가 정체·감소 전환이 '계약 취소/사용률 하락'의 정량 프록시."""
    cache = {}
    if os.path.exists(ORCL_RPO_CSV):
        with open(ORCL_RPO_CSV, encoding="utf-8") as f:
            for d, v in csv.reader(f):
                cache[d] = float(v)
    try:
        import requests
        r = requests.get("https://data.sec.gov/api/xbrl/companyconcept/CIK0001341439"
                         "/us-gaap/RevenueRemainingPerformanceObligation.json",
                         timeout=30, headers={"User-Agent": "aicyclemonitor personal research"})
        r.raise_for_status()
        best = {}  # end(시점) -> (filed, val)
        for e in r.json().get("units", {}).get("USD", []):
            en = e.get("end")
            if en and e.get("val") is not None and (not e.get("start") or e["start"] == en):
                if en not in best or e.get("filed", "") > best[en][0]:
                    best[en] = (e.get("filed", ""), float(e["val"]))
        for en, (_, v) in best.items():
            if en >= "2023-01-01":
                cache[en] = v
        with open(ORCL_RPO_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for d, v in sorted(cache.items()):
                w.writerow([d, v])
        if cache:
            last = sorted(cache)[-1]
            log(f"ORCL RPO(SEC): 최근 {last} ${cache[last]/1e9:.0f}B, 총 {len(cache)}개 분기")
    except Exception as e:
        log(f"ORCL RPO 수집 실패(기존 캐시 사용): {e}")
    return cache


OR_METHOD = 2  # 가격 계산 방식 버전 — 2: 변형(standard·batch·tee·free) 구분 (2026-12-08 주부터)
OR_SNAPSHOT_DIR = os.path.join(BASE_DIR, "openrouter_weekly")  # 주간 모델별 기록 (원인 추적용)


def _or_price_map(models):
    """OpenRouter models → {(slug, 변형): (prompt $/token, completion $/token)}
    같은 모델이라도 변형(standard·batch·tee·free …)마다 가격이 달라 변형까지 키에 넣는다.
    (v1 은 slug 하나에 마지막 변형 가격이 덮어써져 딥시크 V4.1 Flash 1017 이 TEE 가격(약 15배),
    Opus·Gemini 등 비싼 모델은 batch 가격(절반), 무료판은 유료 가격으로 잡혔다 — 2026-12-09 수정)
    slug 는 canonical_slug 우선, 변형 접미를 뗀 id 는 보조 키."""
    price, alias = {}, {}
    for m in models:
        base_id, _, var = (m.get("id") or "").partition(":")
        var = var or "standard"
        p = m.get("pricing") or {}
        try:
            pi, po = float(p.get("prompt") or 0), float(p.get("completion") or 0)
        except (TypeError, ValueError):
            continue
        if pi < 0 or po < 0:  # 가변 가격(자동 라우터 등)
            continue
        if pi <= 0 and po <= 0 and var != "free":
            continue
        if m.get("canonical_slug"):
            price[(m["canonical_slug"], var)] = (pi, po)
        if base_id:
            alias.setdefault((base_id, var), (pi, po))
    for k, v in alias.items():
        price.setdefault(k, v)
    return price


def _or_lookup(price, slug, variant="standard"):
    """permaslug(끝에 -YYYYMMDD 버전 접미)+변형 → 정가: 정확 일치 → 날짜 접미 제거 → 접두 일치.
    batch·tee 등 변형 가격이 없으면 standard 가격, 무료판은 0원."""
    import re
    var = variant or "standard"
    base = re.sub(r"-\d{8}$", "", slug)
    for v in ((var,) if var in ("standard", "free") else (var, "standard")):
        if (slug, v) in price:
            return price[(slug, v)]
        if (base, v) in price:
            return price[(base, v)]
        for (k, kv), pv in price.items():
            if kv == v and k.startswith(base):
                return pv
    return (0.0, 0.0) if var == "free" else None


def _or_save_snapshot(wk, rows, price):
    """주간 모델별 토큰·요청·적용 단가를 CSV 로 저장 — P·Q 급변 시 어느 모델 때문인지 바로 확인"""
    os.makedirs(OR_SNAPSHOT_DIR, exist_ok=True)
    out = []
    for r in rows:
        pt = float(r.get("total_prompt_tokens") or 0)
        ct = float(r.get("total_completion_tokens") or 0)
        if pt + ct <= 0:
            continue
        pr = _or_lookup(price, r.get("model_permaslug") or "", r.get("variant"))
        out.append([r.get("model_permaslug") or "", r.get("variant") or "standard", round(pt), round(ct),
                    int(float(r.get("count") or 0)),
                    "" if pr is None else round(pr[0] * 1e6, 4), "" if pr is None else round(pr[1] * 1e6, 4)])
    out.sort(key=lambda x: -(x[2] + x[3]))
    with open(os.path.join(OR_SNAPSHOT_DIR, f"{wk}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "variant", "prompt_tokens", "completion_tokens", "requests",
                    "price_in_per_1m", "price_out_per_1m"])
        w.writerows(out)


def _or_week_stats(rows, price):
    """주간 랭킹 행 → (주 기준일, 총토큰, 추정지출$, 가중단가 $/1M, 가격매핑 커버리지)
    가중단가 = Σ(토큰×정가)/Σ매핑토큰, 지출 = 가중단가 × 총토큰(미매핑분은 외삽)"""
    tot = mapped = spend = 0.0
    for r in rows:
        pt = float(r.get("total_prompt_tokens") or 0)
        ct = float(r.get("total_completion_tokens") or 0)
        tot += pt + ct
        pr = _or_lookup(price, r.get("model_permaslug") or "", r.get("variant"))
        if pr:
            mapped += pt + ct
            spend += pt * pr[0] + ct * pr[1]
    if tot < 1e12 or mapped / tot < 0.5:  # 부분 응답(아카이브 잘림 등)·매핑 붕괴 방어
        raise ValueError(f"주간 데이터 불완전: {tot/1e12:.2f}T 토큰, 매핑 {mapped/max(tot,1)*100:.0f}%")
    p1m = spend / mapped * 1e6
    return str(rows[0].get("date", ""))[:10], tot, p1m * tot / 1e6, p1m, mapped / tot


def read_token_pxq():
    hist = {}
    if os.path.exists(TOKEN_PXQ_CSV):
        with open(TOKEN_PXQ_CSV, encoding="utf-8") as f:
            for row in csv.reader(f):
                if len(row) >= 5:  # 6번째 열 = 가격 계산 방식 버전(없으면 1)
                    hist[row[0]] = [float(x) for x in row[1:5]] + [int(row[5]) if len(row) > 5 and row[5] else 1]
    return hist


LAB_NAMES = {"OpenAI": "오픈AI", "Anthropic": "앤트로픽"}
LAB_TARGET_BIL = 1000.0  # 강세 체크리스트 목표: 두 회사 연환산 매출 1조 달러
LAB_TARGET_DATE = "2028-12-31"


def _lab_value_at(dates, values, when):
    """연환산 매출 시계열 → when 시점 값(로그 선형 보간). when 이 첫 점보다 이르면 None"""
    import math
    t = date.fromisoformat(when)
    ds = [date.fromisoformat(d) for d in dates]
    if not ds or t < ds[0]:
        return None
    for i in range(len(ds) - 1):
        if ds[i] <= t <= ds[i + 1]:
            span = (ds[i + 1] - ds[i]).days or 1
            w = (t - ds[i]).days / span
            return math.exp(math.log(values[i]) * (1 - w) + math.log(values[i + 1]) * w)
    return values[-1]


def lab_revenue_view(manual):
    """AI 연구소(오픈AI·앤트로픽) 연환산 매출 vs 연산 약정 — manual_data.json 의 lab_revenue(확인된 값만 수동 기록).
    반환: (대시보드 데이터, 지표 dict)
    - 증가 속도: 회사별 최근 값과 182일 전(보간) 값으로 연율 환산, 합계도 같은 방식
    - 약정 배수: 연산 약정 총액 ÷ 최근 연환산 매출 = '매출 몇 년 치'"""
    lr = manual.get("lab_revenue") or {}
    comps, met = {}, {}
    last_sum = past_sum = 0.0
    n_ok = 0
    parts = []
    for key, pts in (lr.get("series") or {}).items():
        pts = sorted((p for p in pts if p.get("runrate_bil")), key=lambda p: p["date"])
        if not pts:
            continue
        dates = [p["date"] for p in pts]
        vals = [float(p["runrate_bil"]) for p in pts]
        comps[key] = {"name": LAB_NAMES.get(key, key), "dates": dates, "values": vals,
                      "sources": [p.get("source", "") for p in pts]}
        last_d = date.fromisoformat(dates[-1])
        past = _lab_value_at(dates, vals, (last_d - timedelta(days=182)).isoformat())
        g = None
        if past:
            g = ((vals[-1] / past) ** (365 / 182) - 1) * 100
            last_sum += vals[-1]
            past_sum += past
            n_ok += 1
        comps[key]["growth_ann"] = None if g is None else round(g, 0)
        cm = (lr.get("commitments") or {}).get(key) or {}
        yrs = round(cm["bil"] / vals[-1], 1) if cm.get("bil") else None
        comps[key]["commit_years"] = yrs
        parts.append(f"{LAB_NAMES.get(key, key)} ${vals[-1]:,.0f}B({dates[-1][:7]}"
                     + (f", 6개월 속도 연 {g:+.0f}%" if g is not None else "") + ")"
                     + (f" · {cm.get('label', '연산 약정')} ${cm['bil']:,.0f}B = 매출 {yrs}년 치" if yrs else ""))
    total = sum(c["values"][-1] for c in comps.values()) if comps else None
    g_all = ((last_sum / past_sum) ** (365 / 182) - 1) * 100 if n_ok == len(comps) and past_sum else None
    need = None  # 2028년 말 1조 달러에 닿으려면 필요한 연 증가율(%)
    if total:
        latest = max(c["dates"][-1] for c in comps.values())
        yrs_left = (date.fromisoformat(LAB_TARGET_DATE) - date.fromisoformat(latest)).days / 365
        if yrs_left > 0.1:
            need = ((LAB_TARGET_BIL / total) ** (1 / yrs_left) - 1) * 100
    met["lab_rev_total_bil"] = round(total, 1) if total else None
    met["lab_rev_growth_ann"] = None if g_all is None else round(g_all, 1)
    met["lab_rev_need_ann"] = None if need is None else round(need, 0)
    note = ""
    if comps:
        note = ("최근 연환산 매출: " + " · ".join(parts)
                + (f" — 두 회사 합계 ${total:,.0f}B, 최근 6개월 속도 연 {g_all:+.0f}%" if g_all is not None else f" — 두 회사 합계 ${total:,.0f}B")
                + (f" (2028년 말 1조 달러에 닿으려면 연 {need:+.0f}% 필요)" if need is not None else "") + ". ")
        if lr.get("caveat"):
            note += lr["caveat"].rstrip() + " "
    return {"companies": comps, "note": note, "as_of": lr.get("as_of")}, met


def fetch_token_pxq():
    """OpenRouter 주간 토큰 처리량(Q)·사용량 가중 단가(P)·지출(P×Q)을 CSV에 누적 — 제번스 모니터.
    P 는 Silicon Data 토큰 지수와 같은 '사용량 가중' 방식(단, 정가·OpenRouter 표본 기준).
    실패 시 기존 히스토리 사용."""
    hist = read_token_pxq()
    try:
        import requests
        models = requests.get("https://openrouter.ai/api/v1/models", timeout=30,
                              headers=OR_HEADERS).json()["data"]
        rows = requests.get("https://openrouter.ai/api/frontend/v1/rankings/models?view=week",
                            timeout=30, headers=OR_HEADERS).json()["data"]
        price_map = _or_price_map(models)
        wk, tot, spend, p1m, cov = _or_week_stats(rows, price_map)
        hist[wk] = [tot, spend, p1m, cov, OR_METHOD]
        with open(TOKEN_PXQ_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for d, v in sorted(hist.items()):
                w.writerow([d, round(v[0]), round(v[1], 2), round(v[2], 4), round(v[3], 3), int(v[4])])
        try:
            _or_save_snapshot(wk, rows, price_map)
        except Exception as e:
            log(f"OpenRouter 모델별 기록 저장 실패: {e}")
        log(f"토큰 P×Q(OpenRouter {wk}): {tot/1e12:.1f}T 토큰/주 · 단가 ${p1m:.3f}/1M · "
            f"지출 ${spend/1e6:.1f}M/주 (가격 매핑 {cov*100:.0f}%)")
        # Compute/Task 프록시 — 같은 응답에서 산출, GPU 가동률은 500.farm 에서 보조 수집
        try:
            ct = _or_compute_task_stats(rows, price_map)
            try:
                util = _gpu_util_500farm()
            except Exception:
                util = {}
            ct_hist = read_compute_task()
            ct_hist[wk] = [ct["requests"], ct["tok_per_req"], ct["frontier_price"],
                           ct["tier_gap"], ct["cn_share"], util.get("H100 SXM"), util.get("B200"), OR_METHOD]
            _write_compute_task(ct_hist)
            u_txt = " · ".join(f"{k} {v*100:.0f}%" for k, v in util.items()) or "—"
            log(f"Compute/Task({wk}): 요청 {ct['requests']/1e9:.1f}B/주 · 요청당 {ct['tok_per_req']:,.0f}토큰 · "
                f"프론티어 ${ct['frontier_price']:.2f}/1M(격차 {ct['tier_gap']:.1f}x) · "
                f"중국계 {ct['cn_share']*100:.0f}% · GPU 가동률 {u_txt}")
        except Exception as e:
            log(f"Compute/Task 산출 실패(기존 히스토리 사용): {e}")
    except Exception as e:
        log(f"OpenRouter 토큰 수집 실패(기존 히스토리 사용): {e}")
    return hist


def _or_compute_task_stats(rows, price):
    """주간 랭킹 → Compute/Task 프록시: 요청 수, 요청당 토큰(작업 무게), 프론티어 티어 단가
    (사용량 상위 100개 모델 중 실효단가 상위 5개의 사용량 가중 단가 — 랩이 매긴 compute 원가의
    그림자), 티어 격차(프론티어÷전체 가중단가), 중국계 모델 토큰 점유율"""
    import re
    tot = reqs = cn = 0.0
    per_model = []  # (tokens, spend)
    for r in rows:
        pt = float(r.get("total_prompt_tokens") or 0)
        ct = float(r.get("total_completion_tokens") or 0)
        t = pt + ct
        tot += t
        reqs += float(r.get("count") or 0)
        slug = r.get("model_permaslug") or ""
        if re.match(CN_MODEL_RE, slug):
            cn += t
        pr = _or_lookup(price, slug, r.get("variant"))
        if pr and t > 0:
            per_model.append((t, pt * pr[0] + ct * pr[1]))
    if tot < 1e12 or reqs <= 0 or len(per_model) < 20:
        raise ValueError("compute/task 산출 불가(데이터 불완전)")
    per_model.sort(key=lambda x: -x[0])
    overall = sum(s for _, s in per_model) / sum(t for t, _ in per_model) * 1e6
    frontier = sorted(per_model[:100], key=lambda x: -(x[1] / x[0]))[:5]
    f_price = sum(s for _, s in frontier) / sum(t for t, _ in frontier) * 1e6
    return {"requests": reqs, "tok_per_req": tot / reqs, "frontier_price": f_price,
            "tier_gap": f_price / overall if overall else None, "cn_share": cn / tot}


def _gpu_util_500farm():
    """500.farm — 모델별 GPU 가동률 프록시 = 임대중 ÷ (임대중+가용).
    표본이 큰 전체(all=검증+미검증) 우선, 30대 이상일 때만 채택 (얇은 표본의 0/100% 튐 방어)"""
    import requests
    r = requests.get("https://500.farm/vastai-exporter/gpu-stats", timeout=30,
                     headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out = {}
    for m in r.json().get("models", []):
        if m.get("name") in GPU_MODELS:
            st = m.get("stats", {})
            for k in ("all", "verified"):
                rc = ((st.get("rented", {}).get(k) or [{}])[0]).get("count") or 0
                ac = ((st.get("available", {}).get(k) or [{}])[0]).get("count") or 0
                if rc + ac >= 30:
                    out[m["name"]] = rc / (rc + ac)
                    break
    return out


def read_compute_task():
    """CSV → {date: [requests, tok_per_req, frontier_price, tier_gap, cn_share, util_h100, util_b200, 방식]}
    방식 = 가격 계산 방식 버전(9번째 열, 없으면 1) — frontier_price·tier_gap 만 영향"""
    hist = {}
    if os.path.exists(COMPUTE_TASK_CSV):
        with open(COMPUTE_TASK_CSV, encoding="utf-8") as f:
            for row in csv.reader(f):
                if len(row) >= 6:
                    vals = [float(x) if x not in ("", None) else None for x in row[1:8]]
                    meth = int(row[8]) if len(row) > 8 and row[8] else 1
                    hist[row[0]] = vals + [None] * (7 - len(vals)) + [meth]
    return hist


def _write_compute_task(hist):
    with open(COMPUTE_TASK_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for d, v in sorted(hist.items()):
            vals = list(v[:7]) + [None] * (7 - len(v[:7]))
            meth = int(v[7]) if len(v) > 7 and v[7] else 1
            w.writerow([d] + ["" if x is None else round(x, 4) for x in vals] + [meth])


def revenue_yoy_series(cache, tickers=HYPERSCALER):
    """분기 매출 캐시 → 티커별 YoY 시계열 {ticker: {"quarters":[...], "yoy":[...]}}"""
    out = {}
    for t in tickers:
        items = sorted((q, v) for (tk, q), v in cache.items() if tk == t)
        yoy_q, yoy_v = [], []
        bydate = dict(items)
        for q, v in items:
            d = datetime.strptime(q, "%Y-%m-%d").date()
            # 4분기(약 1년) 전 분기말을 ±20일 오차로 탐색
            prev = [pv for pq, pv in items
                    if abs((d - datetime.strptime(pq, "%Y-%m-%d").date()).days - 365) <= 20]
            if prev:
                lb = f"{d.year}Q{(d.month - 1)//3 + 1}"
                # yfinance 가 같은 분기를 실제 마감일(5-28)과 월말(5-31) 두 키로 줄 때가 있어
                # 라벨이 겹치면 나중 날짜로 덮는다 — 중복이 남으면 '연속 둔화' 집계가 끊긴다
                if yoy_q and yoy_q[-1] == lb:
                    yoy_v[-1] = pct(v, prev[0])
                    continue
                yoy_q.append(lb)
                yoy_v.append(pct(v, prev[0]))
        out[t] = {"quarters": yoy_q, "yoy": yoy_v}
    return out


def collect_live():
    import pandas as pd
    manual = load_manual()
    all_tickers = NEOCLOUD + DC_REIT + PRIVATE_CREDIT + [ORACLE]
    px = fetch_prices(all_tickers)

    # ── 레버리지: 신용 스프레드 (성공 시 로컬 캐시 저장, 실패 시 캐시 사용) ──
    spreads = {}
    for name, sid in FRED_SERIES.items():
        cache_path = os.path.join(BASE_DIR, f"fred_{name.lower()}_history.csv")
        rows = []
        if os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as f:
                rows = [r for r in csv.reader(f) if r]
        try:
            cached = None
            if rows:
                import pandas as pd
                cached = pd.Series([float(r[1]) / 100 for r in rows],  # 캐시는 bp → %
                                   index=pd.to_datetime([r[0] for r in rows]))
            s = fetch_fred(sid, cached)
            d, v = series_to_lists(s * 100)  # % → bp
            spreads[name] = {"dates": d, "values": v}
            with open(cache_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(zip(d, v))
            log(f"FRED {sid}: 최근 {v[-1]:.0f}bp")
        except Exception as e:
            log(f"FRED {sid} 실패: {e}")
            if rows:
                spreads[name] = {"dates": [r[0] for r in rows],
                                 "values": [float(r[1]) for r in rows]}
                log(f"FRED {sid}: 지난 캐시 사용 (마지막 {rows[-1][0]})")

    # ── 공급과잉: GPU 임대가(모델별 임대중/가용) + DC REIT ──
    gpu_hist = fetch_gpu_rental()
    gpu = {}
    for model in GPU_MODELS:
        items = sorted((d, v) for (d, mo), v in gpu_hist.items() if mo == model)
        if items:
            gpu[model] = {"dates": [d for d, _ in items],
                          "rented": [v[0] for _, v in items],
                          "avail": [v[1] for _, v in items]}

    def indexed(df_cols):
        """여러 종목을 시작=100으로 지수화 (이중축 회피)"""
        out = {}
        sub = px[df_cols].dropna(how="all")
        for c in df_cols:
            s = sub[c].dropna()
            if s.empty:
                continue
            d, v = series_to_lists(s / s.iloc[0] * 100)
            out[c] = {"dates": d, "values": v}
        return out

    # ── 수요: 분기 매출 YoY (+메모리 MU = HBM 주문 프록시) ──
    rev_cache = fetch_hyperscaler_revenue()
    rev_yoy = revenue_yoy_series(rev_cache)
    mu_yoy = revenue_yoy_series(rev_cache, [MEMORY_TICKER]).get(
        MEMORY_TICKER, {"quarters": [], "yoy": []})

    # ── 수요(공급자 프록시): NVIDIA DC 부문 매출 — 세그먼트라 XBRL에 없어 수동 입력 ──
    nv = manual.get("nvda_dc_revenue_bil", {}) or {}

    def _prev_q(k):  # 회계분기 말월(1·4·7·10) 기준 직전 분기 키
        y, mth = int(k[:4]), int(k[5:7])
        return f"{y - 1}-10" if mth == 1 else f"{y}-{mth - 3:02d}"

    nvda_dc = {"labels": [], "yoy": [], "qoq": [], "values": []}
    for k in sorted(nv.keys()):
        y, mth = k.split("-")
        prev = f"{int(y) - 1}-{mth}"
        if nv.get(prev):
            nvda_dc["labels"].append(k)
            nvda_dc["yoy"].append(pct(nv[k], nv[prev]))
            nvda_dc["qoq"].append(pct(nv[k], nv[_prev_q(k)]) if nv.get(_prev_q(k)) else None)
            nvda_dc["values"].append(nv[k])
    for kk in nvda_dc:  # 초기 하이퍼성장(+400%대)이 축을 짓누르지 않게 최근 8개 분기만
        nvda_dc[kk] = nvda_dc[kk][-8:]

    # ── 수요: 5대 하이퍼스케일러 연간 capex — 컨센서스(수동) vs 실적·런레이트(SEC 자동) ──
    cap = manual.get("hyperscaler_capex_total_bil", {}) or {}
    capex_total = {"labels": [], "values": []}
    for k in sorted(cap.keys()):
        if k[:4] >= "2025":
            capex_total["labels"].append(k)
            capex_total["values"].append(cap[k])
    hs_cx = fetch_hyperscaler_capex()
    # SEC 10-Q 로 분기 분리가 안 되는 분기(상장 전 반기 누적 등)는 수동 보충 — SEC 값이 있으면 SEC 우선
    for t, qs in (manual.get("capex_quarter_manual_mil", {}) or {}).items():
        if isinstance(qs, dict):
            for en, v in qs.items():
                hs_cx.setdefault((t, en), float(v) * 1e6)
    # 역년(분기말 기준) 합산: 핵심 5사가 모두 4개 분기를 갖춘 해만 '실적'(스페이스X는 있으면 4개 분기 모두 있어야)
    peryear = {}
    for (t, en), v in hs_cx.items():
        peryear.setdefault(en[:4], {}).setdefault(t, []).append(v)
    annual = {y: round(sum(sum(vs) for vs in d.values()) / 1e9, 1)
              for y, d in peryear.items()
              if all(len(d.get(t, [])) == 4 for t in CAPEX_CORE) and all(len(vs) == 4 for vs in d.values())}
    # 런레이트: 6사 각자 최근 2개 분기 합 ×2 (당해 실행 속도의 연율화)
    runrate = None
    latest2 = [sorted(en for (tk, en) in hs_cx if tk == t)[-2:] for t in CAPEX_CIK]
    if all(len(qs) == 2 for qs in latest2):
        runrate = round(sum(hs_cx[(t, en)] for t, qs in zip(CAPEX_CIK, latest2)
                            for en in qs) * 2 / 1e9, 1)
    this_year = str(date.today().year)
    capex_total["actual"] = [annual.get(lb[:4]) if lb[:4] != this_year
                             else (runrate if runrate else annual.get(lb[:4]))
                             for lb in capex_total["labels"]]
    if annual or runrate:
        log(f"6사 capex(SEC): 연간 실적 {annual}, 런레이트 ${runrate}B/yr")
    # 컨센서스 집계 이력: 최신 vs 직전 집계 — 내년(E) 전망치가 하향 수정되면 수요 조기 경보
    vint = manual.get("hyperscaler_capex_consensus_vintages", {}) or {}
    vdates = sorted(vint)
    capex_total["vintage"] = vdates[-1] if vdates else None
    capex_total["prev_vintage"] = vdates[-2] if len(vdates) >= 2 else None
    prev_v = vint.get(capex_total["prev_vintage"], {}) if capex_total["prev_vintage"] else {}
    cur_basis = (vint.get(vdates[-1], {}) or {}).get("_basis", "5사") if vdates else "5사"
    if prev_v and prev_v.get("_basis", "5사") != cur_basis:   # 집계 대상이 바뀐 달은 직전 집계와 비교하지 않음
        prev_v = {}
    capex_total["prev_consensus"] = [prev_v.get(lb) for lb in capex_total["labels"]]
    consensus_rev = None
    if len(vdates) >= 2:
        key = f"{int(this_year) + 1}E"
        cur_v = vint[vdates[-1]]
        if cur_v.get(key) and prev_v.get(key):
            consensus_rev = pct(cur_v[key], prev_v[key])

    # ── 수요: 6사 영업현금흐름 vs capex 컨센서스 (Bloomberg 차트 판독, 수동) ──
    cfm = manual.get("hyperscaler_cashflow_consensus_bil", {}) or {}
    capex_cf = {}
    if cfm.get("OCF") and cfm.get("CAPEX"):
        lbs = sorted(set(cfm["OCF"]) & set(cfm["CAPEX"]))
        capex_cf = {"labels": lbs, "ocf": [cfm["OCF"][k] for k in lbs],
                    "capex": [cfm["CAPEX"][k] for k in lbs],
                    "fcf": [round(cfm["OCF"][k] - cfm["CAPEX"][k], 1) for k in lbs],
                    "vintage": cfm.get("vintage")}
    ocf_rev = None
    ov = manual.get("hyperscaler_ocf_consensus_vintages", {}) or {}
    ovd = sorted(ov)
    if len(ovd) >= 2:
        key = f"{int(this_year) + 1}E"
        if ov[ovd[-1]].get(key) and ov[ovd[-2]].get(key):
            ocf_rev = pct(ov[ovd[-1]][key], ov[ovd[-2]][key])

    # ── 수요: AI 연구소 매출 vs 연산 약정 (수동 — 확인된 발표·보도만) ──
    lab_rev, lab_met = lab_revenue_view(manual)

    # ── 수요: AI 토큰 P×Q — 제번스 모니터 (OpenRouter 주간, 자동) ──
    tok = sorted(fetch_token_pxq().items())
    token_pxq = {"labels": [d for d, _ in tok],
                 "tokens_t": [round(v[0] / 1e12, 2) for _, v in tok],
                 "price": [round(v[2], 3) for _, v in tok],
                 "spend_m": [round(v[1] / 1e6, 1) for _, v in tok],
                 "method": [int(v[4]) for _, v in tok]}
    # 가격 계산 방식이 바뀐 첫 주 — 이전 P·지출과 섞어 비교하지 않는다
    token_pxq["break"] = next((d for (d, v), (_, pv) in zip(tok[1:], tok[:-1])
                               if int(v[4]) != int(pv[4])), None)

    # ── 수요: Compute/Task 프록시 (fetch_token_pxq 가 같은 응답에서 산출해 CSV 누적) ──
    ctk = sorted(read_compute_task().items())

    def _ct_col(i, scale=1.0, nd=3):
        return [None if v[i] is None else round(v[i] * scale, nd) for _, v in ctk]

    compute_task = {"labels": [d for d, _ in ctk],
                    "requests_b": _ct_col(0, 1e-9, 2), "tok_per_req": _ct_col(1, 1, 0),
                    "frontier_price": _ct_col(2, 1, 3), "tier_gap": _ct_col(3, 1, 2),
                    "cn_share": _ct_col(4, 100, 1),
                    "gpu_util_h100": _ct_col(5, 100, 1), "gpu_util_b200": _ct_col(6, 100, 1),
                    "method": [int(v[7]) for _, v in ctk]}
    compute_task["break"] = next((d for (d, v), (_, pv) in zip(ctk[1:], ctk[:-1])
                                  if int(v[7]) != int(pv[7])), None)

    # ── 레버리지: CoreWeave 분기 capex (GPU 담보부채로 조달하는 buildout) ──
    crwv_cx = sorted(fetch_crwv_capex().items())
    crwv_capex = {"labels": [f"{d[:4]}Q{(int(d[5:7]) - 1) // 3 + 1}" for d, _ in crwv_cx],
                  "values": [round(v / 1e9, 2) for _, v in crwv_cx]}

    # ── 레버리지: CoreWeave 영업이익 vs 이자비용·수주잔고 (실적 + Bloomberg 컨센서스, 수동) ──
    cfin = manual.get("crwv_financials_bil", {}) or {}
    crwv_fin = {}
    if cfin.get("labels"):
        fe = cfin.get("first_estimate") or "9999"
        crwv_fin = {"labels": [lb + ("E" if lb >= fe else "") for lb in cfin["labels"]],
                    "op": cfin["op_ttm"], "interest": cfin["interest_ttm"],
                    "spread": [round(o - i, 2) for o, i in zip(cfin["op_ttm"], cfin["interest_ttm"])],
                    "backlog": cfin["backlog"], "vintage": cfin.get("vintage"),
                    "latest": cfin.get("latest", {})}
    crwv_op_rev = None
    cv = {k: v for k, v in (manual.get("crwv_op_consensus_vintages", {}) or {}).items() if not k.startswith("_")}
    cvd = sorted(cv)
    if len(cvd) >= 2:
        key = str(int(this_year) + 1)
        if cv[cvd[-1]].get(key) and cv[cvd[-2]].get(key):
            crwv_op_rev = pct(cv[cvd[-1]][key], cv[cvd[-2]][key])

    # ── 레버리지: 오라클 RPO (장기 계약 잔고 — 취소/사용률 하락의 정량 프록시) ──
    rp = sorted(fetch_orcl_rpo().items())
    orcl_rpo = {"labels": [d[:7] for d, _ in rp],
                "values": [round(v / 1e9, 0) for _, v in rp]}

    # ── 지표 계산 ──
    metrics = {}
    for model, key in [("H100 SXM", "gpu"), ("B200", "b200")]:
        obj = gpu.get(model, {})
        pts = [(d, r) for d, r in zip(obj.get("dates", []), obj.get("rented", []))
               if r is not None]
        if pts:
            s = pd.Series([r for _, r in pts],
                          index=pd.to_datetime([d for d, _ in pts]))
            # 얇은 P2P 시장의 스냅샷 노이즈 완화: 양 끝 모두 인접 3개 관측의 중앙값으로 비교
            cur = float(s.tail(3).median())
            past = s[s.index <= s.index[-1] - timedelta(days=90)]
            metrics[f"{key}_rent_chg_90d"] = (pct(cur, float(past.tail(3).median()))
                                              if len(past) else None)
            metrics[f"{key}_last"] = pts[-1][1]
    for t in DC_REIT + PRIVATE_CREDIT:
        metrics[f"{t}_chg_180d"] = change_over_days(px[t], 180)
    dd = {t: drawdown_from_52w_high(px[t]) for t in NEOCLOUD + [ORACLE]}
    metrics["neocloud_dd_avg"] = round(
        sum(v for v in [dd[t] for t in NEOCLOUD] if v is not None)
        / max(1, len([1 for t in NEOCLOUD if dd[t] is not None])), 1)
    metrics["orcl_dd"] = dd.get(ORACLE)
    for name, key in [("BBB_OAS", "bbb"), ("AA_OAS", "aa"), ("CCC_OAS", "ccc")]:
        if name in spreads:
            s = pd.Series(spreads[name]["values"],
                          index=pd.to_datetime(spreads[name]["dates"]))
            metrics[f"{key}_last"] = float(s.iloc[-1])
            past = s[s.index <= s.index[-1] - timedelta(days=90)]
            metrics[f"{key}_chg_90d_bp"] = (round(float(s.iloc[-1]) - float(past.iloc[-1]), 0)
                                            if not past.empty else None)
    metrics["nvda_dc_yoy_last"] = nvda_dc["yoy"][-1] if nvda_dc["yoy"] else None
    metrics["nvda_dc_qoq_last"] = nvda_dc["qoq"][-1] if nvda_dc["qoq"] else None
    metrics["nvda_dc_last_bil"] = nvda_dc["values"][-1] if nvda_dc["values"] else None
    metrics["capex_runrate_bil"] = runrate
    metrics["capex_consensus_rev"] = consensus_rev
    metrics["ocf_consensus_rev"] = ocf_rev
    if tok:
        def _tok_chg(idx, weeks, same_method=False):  # 최근 주 vs weeks주 전(이하 가장 가까운 주)
            # same_method: 가격이 들어간 값(P·지출)은 계산 방식이 같은 주끼리만 비교
            ser = [(d, v) for d, v in tok if not same_method or v[4] == tok[-1][1][4]]
            last_d = date.fromisoformat(ser[-1][0])
            cutoff = last_d - timedelta(days=7 * weeks)
            past = [v[idx] for d, v in ser if date.fromisoformat(d) <= cutoff]
            if not past and (last_d - date.fromisoformat(ser[0][0])).days >= 56:
                past = [ser[0][1][idx]]  # 히스토리 13주 미만·8주 이상이면 최초 시점 대비
            return pct(ser[-1][1][idx], past[-1]) if past else None
        metrics["pxq_chg_13w"] = _tok_chg(1, 13, True)
        metrics["q_chg_13w"] = _tok_chg(0, 13)
        metrics["p_chg_13w"] = _tok_chg(2, 13, True)
        metrics["pxq_rebase_since"] = token_pxq.get("break")
        metrics["token_q_last_t"] = round(tok[-1][1][0] / 1e12, 1)
        metrics["token_p_last"] = round(tok[-1][1][2], 3)
        metrics["token_spend_last_m"] = round(tok[-1][1][1] / 1e6, 1)
    if ctk:
        last = ctk[-1][1]
        metrics["ct_tok_per_req"] = round(last[1]) if last[1] else None
        metrics["ct_requests_b"] = round(last[0] / 1e9, 2) if last[0] else None
        metrics["ct_frontier_price"] = round(last[2], 2) if last[2] else None
        metrics["ct_tier_gap"] = round(last[3], 1) if last[3] else None
        metrics["ct_cn_share"] = round(last[4] * 100, 1) if last[4] is not None else None
        # 주별 H100·B200 평균 → 최근 3주 중앙값 (얇은 표본 스냅샷 노이즈 완화)
        def _row_util(v):
            us = [u for u in (v[5], v[6]) if u is not None]
            return sum(us) / len(us) * 100 if us else None
        recent = sorted(x for x in (_row_util(v) for _, v in ctk[-3:]) if x is not None)
        metrics["gpu_util_pct"] = round(recent[len(recent) // 2], 1) if recent else None

        def _ct_chg(i, weeks=13):
            ld = date.fromisoformat(ctk[-1][0])
            cutoff = ld - timedelta(days=7 * weeks)
            past = [v[i] for d, v in ctk if date.fromisoformat(d) <= cutoff and v[i]]
            if not past and (ld - date.fromisoformat(ctk[0][0])).days >= 56 and ctk[0][1][i]:
                past = [ctk[0][1][i]]
            return pct(last[i], past[-1]) if past and last[i] else None
        metrics["ct_requests_chg_13w"] = _ct_chg(0)
        metrics["ct_tok_per_req_chg_13w"] = _ct_chg(1)
    # 같은 SEC 기준끼리 비교: 런레이트 vs 직전 4분기 합 — 가속이 멈추면(≤0%) 경계.
    # (컨센서스와의 직접 비교는 집계 정의 차이·램프업 편향으로 가짜 신호가 남)
    ttm4 = [sorted(en for (tk, en) in hs_cx if tk == t)[-4:] for t in CAPEX_CIK]
    if runrate and all(len(qs) == 4 for qs in ttm4):
        ttm = sum(hs_cx[(t, en)] for t, qs in zip(CAPEX_CIK, ttm4) for en in qs) / 1e9
        metrics["capex_runrate_vs_ttm"] = pct(runrate, ttm)
    if crwv_cx:
        last_d, last_v = crwv_cx[-1]
        prev = [v for d, v in crwv_cx
                if d[:4] == str(int(last_d[:4]) - 1) and d[5:7] == last_d[5:7]]
        metrics["crwv_capex_yoy"] = pct(last_v, prev[0]) if prev else None
        metrics["crwv_capex_last_bil"] = round(last_v / 1e9, 1)
    metrics["crwv_op_consensus_rev"] = crwv_op_rev
    metrics.update(lab_met)
    if len(rp) >= 2:
        metrics["orcl_rpo_qoq"] = pct(rp[-1][1], rp[-2][1])
        metrics["orcl_rpo_last_bil"] = round(rp[-1][1] / 1e9, 0)
    mu_vals = [v for v in mu_yoy["yoy"] if v is not None]
    if mu_vals:
        k = 0
        for i in range(len(mu_vals) - 1, 0, -1):
            if mu_vals[i] < mu_vals[i - 1]:
                k += 1
            else:
                break
        metrics["mu_slowdown_q"] = k
        metrics["mu_yoy_last"] = mu_vals[-1]

    data = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": "live",
        "scenario_manual": manual.get("scenario_manual", {}),
        "checklists_manual": manual.get("scenario_checklists", {}),
        "supply": {
            "gpu_rental": gpu,
            "dc_reit_indexed": indexed(DC_REIT),
            "vacancy": manual.get("datacenter_vacancy", []),
        },
        "demand": {
            "revenue_yoy": rev_yoy,
            "cloud_yoy": manual.get("cloud_segment_yoy", {}),
            "nvda_dc": nvda_dc,
            "capex_total": capex_total,
            "capex_cf": capex_cf,
            "mu_yoy": mu_yoy,
            "lab_revenue": lab_rev,
            "token_pxq": token_pxq,
            "compute_task": compute_task,
        },
        "leverage": {
            "spreads": spreads,
            "neocloud_indexed": indexed(NEOCLOUD),
            "private_credit_indexed": indexed(PRIVATE_CREDIT),
            "orcl_indexed": indexed([ORACLE]),
            "drawdowns": dd,
            "crwv_capex": crwv_capex,
            "crwv_fin": crwv_fin,
            "cds": manual.get("bigtech_cds_5y_bp", {}),
            "orcl_rpo": orcl_rpo,
        },
        "metrics": metrics,
    }
    return data


# ──────────────────────────────────────────────────────────────────────────────
# 예시 데이터 (--sample) : 네트워크 없이 레이아웃 확인용
# ──────────────────────────────────────────────────────────────────────────────
def collect_sample():
    rng = random.Random(42)
    n = 500  # 약 2년 일별
    end = date(2026, 7, 22)
    dates = [(end - timedelta(days=n - 1 - i)).isoformat() for i in range(n)]

    def walk(start, drift, vol, floor=0.1):
        v, out = start, []
        for i in range(n):
            v = max(floor, v * (1 + drift + rng.gauss(0, vol)))
            out.append(round(v, 2))
        return out

    def peaked(start, peak_i, peak, endv, vol):
        out = []
        for i in range(n):
            base = (start + (peak - start) * i / peak_i if i <= peak_i
                    else peak + (endv - peak) * (i - peak_i) / (n - peak_i))
            out.append(round(max(0.5, base * (1 + rng.gauss(0, vol))), 2))
        return out

    def idx(vals):
        return [round(v / vals[0] * 100, 2) for v in vals]

    # 공급: GPU 임대중 가격 — H100 완만한 하락, B200 고점 후 소폭 하락. DC REIT 횡보 후 하락
    gpu_vals = peaked(2.4, 250, 2.6, 1.55, 0.008)
    b200_vals = peaked(6.6, 300, 6.9, 5.8, 0.006)
    dlr = peaked(100, 300, 118, 96, 0.006)
    eqix = peaked(100, 280, 112, 90, 0.006)

    # 수요: 매출 YoY 서서히 둔화
    quarters = ["2024Q3", "2024Q4", "2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1", "2026Q2"]
    rev_yoy = {
        "MSFT": [16.0, 12.3, 13.3, 18.1, 17.5, 16.2, 14.8, 13.1],
        "GOOGL": [15.1, 11.8, 12.0, 13.8, 14.5, 13.6, 12.1, 10.9],
        "AMZN": [11.0, 10.5, 8.6, 13.3, 12.8, 11.9, 10.4, 9.2],
        "META": [18.9, 20.6, 16.1, 21.6, 20.2, 18.4, 15.9, 13.5],
    }
    cloud_yoy = {
        "2025Q3": {"Azure": 33.0, "AWS": 19.0, "Google Cloud": 32.0, "OCI": 52.0},
        "2025Q4": {"Azure": 31.0, "AWS": 17.5, "Google Cloud": 30.0, "OCI": 47.0},
        "2026Q1": {"Azure": 28.0, "AWS": 16.0, "Google Cloud": 27.0, "OCI": 41.0},
        "2026Q2": {"Azure": 25.5, "AWS": 14.5, "Google Cloud": 24.0, "OCI": 34.0},
    }

    # 레버리지: 스프레드 저점 후 확대, 네오클라우드 급락
    aa = peaked(58, 260, 50, 95, 0.01)
    bbb = peaked(105, 260, 92, 168, 0.01)
    hy = peaked(300, 260, 262, 445, 0.012)
    ccc = peaked(680, 260, 590, 1050, 0.012)
    crwv = peaked(60, 270, 187, 62, 0.03)
    nbis = peaked(30, 300, 130, 55, 0.03)
    iren = peaked(9, 310, 75, 33, 0.03)
    apld = peaked(5, 300, 38, 15, 0.03)
    orcl = peaked(120, 290, 345, 148, 0.015)
    bizd = peaked(100, 250, 104, 87, 0.004)
    pbdc = peaked(100, 250, 103, 85, 0.004)

    import statistics
    neo = {"CRWV": crwv, "NBIS": nbis, "IREN": iren, "APLD": apld}
    dd = {}
    for t, vals in {**neo, "ORCL": orcl}.items():
        hi = max(vals[-365:] if len(vals) >= 365 else vals)
        dd[t] = round((vals[-1] / hi - 1) * 100, 1)

    monthly = list(range(0, n, 7))  # 주간 샘플링으로 용량 축소

    def sub(vals):
        return [vals[i] for i in monthly]

    sdates = [dates[i] for i in monthly]

    def pack(vals):
        return {"dates": sdates, "values": sub(vals)}

    data = {
        "generated_at": "2026-07-22 (예시 데이터)",
        "mode": "sample",
        "supply": {
            "gpu_rental": {
                "H100 SXM": {"dates": sdates, "rented": sub(gpu_vals),
                             "avail": sub([round(v * 1.35, 2) for v in gpu_vals])},
                "B200": {"dates": sdates, "rented": sub(b200_vals),
                         "avail": sub([round(v * 1.02, 2) for v in b200_vals])},
            },
            "dc_reit_indexed": {"DLR": pack(idx(dlr)), "EQIX": pack(idx(eqix))},
            "vacancy": [
                {"date": "2024-H2", "region": "북미 1차 시장", "vacancy_pct": 1.9, "source": "CBRE(예시)"},
                {"date": "2025-H1", "region": "북미 1차 시장", "vacancy_pct": 1.6, "source": "CBRE(예시)"},
                {"date": "2025-H2", "region": "북미 1차 시장", "vacancy_pct": 2.4, "source": "CBRE(예시)"},
                {"date": "2026-H1", "region": "북미 1차 시장", "vacancy_pct": 3.8, "source": "CBRE(예시)"},
            ],
        },
        "demand": {
            "revenue_yoy": {t: {"quarters": quarters, "yoy": v} for t, v in rev_yoy.items()},
            "cloud_yoy": cloud_yoy,
            "nvda_dc": {"labels": ["2024-10", "2025-01", "2025-04", "2025-07", "2025-10", "2026-01", "2026-04"],
                        "yoy": [112.0, 93.4, 73.1, 56.5, 66.5, 75.1, 92.3],
                        "qoq": [None, 15.6, 9.8, 5.1, 24.6, 21.7, 20.7],
                        "values": [30.8, 35.6, 39.1, 41.1, 51.2, 62.3, 75.2]},
            "capex_total": {"labels": ["2025", "2026E", "2027E", "2028E"],
                            "values": [446.4, 815.5, 1138.4, 1266.4],
                            "actual": [446.4, 802.0, None, None],
                            "prev_consensus": [None, 813.1, 1119.6, 1267.1],
                            "vintage": "2026-08-31", "prev_vintage": "2026-07-31"},
            "mu_yoy": {"quarters": ["2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1", "2026Q2"],
                       "yoy": [38.3, 36.6, 30.3, 46.1, 44.0, 40.2]},
            "token_pxq": {"labels": [f"2026-{mo:02d}-{dd:02d}" for mo, dd in
                                     [(6, 7), (6, 14), (6, 21), (6, 28), (7, 5), (7, 12), (7, 19),
                                      (7, 26), (8, 2), (8, 9), (8, 16), (8, 23), (8, 30), (9, 6)]],
                          "tokens_t": [52, 55, 58, 61, 65, 70, 74, 79, 85, 90, 96, 103, 109, 115],
                          "price": [0.95, 0.93, 0.90, 0.88, 0.84, 0.80, 0.77, 0.73, 0.70, 0.66,
                                    0.63, 0.60, 0.58, 0.56],
                          "spend_m": [49.4, 51.2, 52.2, 53.7, 54.6, 56.0, 57.0, 57.7, 59.5, 59.4,
                                      60.5, 61.8, 63.2, 64.4]},
            "compute_task": {"labels": [f"2026-{mo:02d}-{dd:02d}" for mo, dd in
                                        [(6, 7), (6, 14), (6, 21), (6, 28), (7, 5), (7, 12), (7, 19),
                                         (7, 26), (8, 2), (8, 9), (8, 16), (8, 23), (8, 30), (9, 6)]],
                             "requests_b": [3.1, 3.2, 3.3, 3.5, 3.6, 3.8, 3.9, 4.1, 4.4, 4.6, 4.9, 5.1, 5.3, 5.5],
                             "tok_per_req": [16800, 17200, 17600, 17400, 18100, 18400, 19000, 19300,
                                             19300, 19600, 19600, 20200, 20600, 20900],
                             "frontier_price": [12.5, 12.5, 12.5, 12.8, 12.8, 13.0, 13.0, 13.0, 13.5, 13.5,
                                                13.5, 14.0, 14.0, 14.0],
                             "tier_gap": [13.2, 13.4, 13.9, 14.5, 15.2, 16.3, 16.9, 17.8, 19.3, 20.5,
                                          21.4, 23.3, 24.1, 25.0],
                             "cn_share": [41, 42, 44, 45, 47, 48, 50, 51, 53, 55, 56, 57, 59, 60],
                             "gpu_util_h100": [78, 79, 80, 80, 81, 82, 82, 83, 84, 84, 85, 85, 86, 86],
                             "gpu_util_b200": [70, 72, 74, 75, 76, 78, 79, 80, 82, 83, 84, 85, 85, 86]},
        },
        "leverage": {
            "spreads": {"AA_OAS": pack(aa), "BBB_OAS": pack(bbb),
                        "HY_OAS": pack(hy), "CCC_OAS": pack(ccc)},
            "neocloud_indexed": {t: pack(idx(v)) for t, v in neo.items()},
            "private_credit_indexed": {"BIZD": pack(idx(bizd)), "PBDC": pack(idx(pbdc))},
            "orcl_indexed": {"ORCL": pack(idx(orcl))},
            "drawdowns": dd,
            "crwv_capex": {"labels": ["2024Q1", "2024Q2", "2024Q3", "2024Q4",
                                      "2025Q1", "2025Q2", "2025Q3", "2025Q4", "2026Q1"],
                           "values": [1.7, 2.0, 2.2, 2.8, 1.4, 2.5, 2.4, 4.1, 7.7]},
            "cds": {"date": "2026-07-29", "source": "S&P Global MI (예시)",
                    "ytd_chg": {"ORCL": 70, "AVGO": 48, "META": 39, "NVDA": 32, "AMZN": 30, "GOOGL": 29},
                    "level": {"ORCL": 215, "META": 95, "NVDA": 82}},
            "orcl_rpo": {"labels": ["2025-05", "2025-08", "2025-11", "2026-02", "2026-05"],
                         "values": [138, 455, 523, 553, 638]},
        },
        "metrics": {
            "gpu_rent_chg_90d": round((gpu_vals[-1] / gpu_vals[-90] - 1) * 100, 1),
            "gpu_last": gpu_vals[-1],
            "b200_rent_chg_90d": round((b200_vals[-1] / b200_vals[-90] - 1) * 100, 1),
            "b200_last": b200_vals[-1],
            "DLR_chg_180d": round((dlr[-1] / dlr[-180] - 1) * 100, 1),
            "EQIX_chg_180d": round((eqix[-1] / eqix[-180] - 1) * 100, 1),
            "BIZD_chg_180d": round((bizd[-1] / bizd[-180] - 1) * 100, 1),
            "PBDC_chg_180d": round((pbdc[-1] / pbdc[-180] - 1) * 100, 1),
            "neocloud_dd_avg": round(statistics.mean([dd[t] for t in neo]), 1),
            "orcl_dd": dd["ORCL"],
            "nvda_dc_yoy_last": 92.3,
            "nvda_dc_qoq_last": 20.7,
            "nvda_dc_last_bil": 75.2,
            "crwv_capex_yoy": 449.3,
            "crwv_capex_last_bil": 7.7,
            "capex_runrate_bil": 802.0,
            "capex_runrate_vs_ttm": 16.0,
            "capex_consensus_rev": 1.7,
            "bbb_last": bbb[-1],
            "bbb_chg_90d_bp": round(bbb[-1] - bbb[-90], 0),
            "aa_last": aa[-1],
            "aa_chg_90d_bp": round(aa[-1] - aa[-90], 0),
            "ccc_last": ccc[-1],
            "ccc_chg_90d_bp": round(ccc[-1] - ccc[-90], 0),
            "orcl_rpo_qoq": 15.4,
            "orcl_rpo_last_bil": 638,
            "mu_slowdown_q": 2,
            "mu_yoy_last": 40.2,
            "pxq_chg_13w": 30.4, "q_chg_13w": 121.2, "p_chg_13w": -41.1,
            "token_q_last_t": 115.0, "token_p_last": 0.56, "token_spend_last_m": 64.4,
            "ct_tok_per_req": 20900, "ct_requests_b": 5.5, "ct_frontier_price": 14.0,
            "ct_tier_gap": 25.0, "ct_cn_share": 60.0, "gpu_util_pct": 86.0,
            "ct_requests_chg_13w": 77.4, "ct_tok_per_req_chg_13w": 24.4,
        },
    }
    return data


# ──────────────────────────────────────────────────────────────────────────────
# 신호 판정
# ──────────────────────────────────────────────────────────────────────────────
def judge(data):
    """지표 → 알림 리스트 + 축별 종합 상태(good/warning/serious)"""
    m = data["metrics"]
    alerts = []

    def add(pillar, name, value, unit, threshold_desc, bad):
        alerts.append({
            "pillar": pillar, "name": name,
            "value": (f"{value:+.1f}{unit}" if isinstance(value, (int, float)) and unit == "%"
                      else (f"{value:.0f}{unit}" if isinstance(value, (int, float)) else "—")),
            "threshold": threshold_desc,
            "status": "serious" if bad else "good",
            "known": value is not None,
        })

    v = m.get("gpu_rent_chg_90d")
    add("공급", "H100 임대가(임대중) 90일 변화 (500.farm)", v, "%",
        f"{TH['gpu_rent_chg_90d']}% 이하", v is not None and v <= TH["gpu_rent_chg_90d"])
    v = m.get("b200_rent_chg_90d")
    add("공급", "B200 임대가(임대중) 90일 변화 (500.farm)", v, "%",
        f"{TH['gpu_rent_chg_90d']}% 이하", v is not None and v <= TH["gpu_rent_chg_90d"])
    for t in DC_REIT:
        v = m.get(f"{t}_chg_180d")
        add("공급", f"{t} 6개월 수익률 (DC REIT)", v, "%",
            f"{TH['dc_reit_chg_180d']}% 이하", v is not None and v <= TH["dc_reit_chg_180d"])
    vac = data["supply"]["vacancy"]
    vv = vac[-1]["vacancy_pct"] if vac else None
    add("공급", "데이터센터 공실률 (CBRE, 수동)", vv, "%",
        f"{TH['vacancy_pct']}% 이상", vv is not None and vv >= TH["vacancy_pct"])
    v = m.get("gpu_util_pct")
    add("공급", "GPU 가동률 프록시 (임대중 비율, H100·B200 평균, 500.farm)", v, "%",
        f"{TH['gpu_util_floor']:.0f}% 미만 (유휴 증가)", v is not None and v < TH["gpu_util_floor"])

    # 수요: 합산 YoY 연속 둔화
    ry = data["demand"]["revenue_yoy"]
    common = None
    for t, obj in ry.items():
        qs = obj["quarters"]
        common = qs if common is None else [q for q in common if q in qs]
    slow = None
    if common and len(common) >= TH["hs_yoy_consec_slowdown"] + 1:
        totals = []
        for q in common:
            vals = [obj["yoy"][obj["quarters"].index(q)] for obj in ry.values()
                    if q in obj["quarters"] and obj["yoy"][obj["quarters"].index(q)] is not None]
            totals.append(sum(vals) / len(vals) if vals else None)
        k = 0
        for i in range(len(totals) - 1, 0, -1):
            if totals[i] is not None and totals[i - 1] is not None and totals[i] < totals[i - 1]:
                k += 1
            else:
                break
        slow = k
    m["hs_slowdown_q"] = slow
    add("수요", "Hyperscaler 평균 매출 YoY 연속 둔화 분기", slow, "개",
        f"{TH['hs_yoy_consec_slowdown']}분기 이상", slow is not None and slow >= TH["hs_yoy_consec_slowdown"])
    cy = data["demand"]["cloud_yoy"]
    if cy:
        # 각사 최신 분기 기준 — 오라클만 먼저 발표된 부분 분기에 OCI 하나로 판정하지 않도록
        latest = {}
        for q in sorted(cy.keys()):
            for nm, val in cy[q].items():
                if val is not None:
                    latest[nm] = (q, val)
        nm_w, (q_w, worst) = min(latest.items(), key=lambda kv: kv[1][1])
        add("수요", f"클라우드 부문 최저 YoY ({nm_w} {q_w}, 수동)", worst, "%",
            f"{TH['cloud_yoy_floor']}% 미만", worst < TH["cloud_yoy_floor"])
    else:
        add("수요", "클라우드 부문 YoY (수동 입력 대기)", None, "%", f"{TH['cloud_yoy_floor']}% 미만", False)
    v = m.get("nvda_dc_yoy_last")
    add("수요", "NVIDIA DC 매출 YoY (공급자 프록시, 수동)", v, "%",
        f"{TH['nvda_dc_yoy_floor']}% 미만", v is not None and v < TH["nvda_dc_yoy_floor"])
    v = m.get("nvda_dc_qoq_last")
    add("수요", "NVIDIA DC 매출 QoQ (성장 정지 조기 경보)", v, "%",
        f"{TH['nvda_dc_qoq']:.0f}% 이하", v is not None and v <= TH["nvda_dc_qoq"])
    v = m.get("capex_runrate_vs_ttm")
    add("수요", "6사 capex 런레이트 vs 직전 4분기 (SEC 자동)", v, "%",
        f"{TH['capex_runrate_vs_ttm']:.0f}% 이하 (가속 멈춤)", v is not None and v <= TH["capex_runrate_vs_ttm"])
    v = m.get("capex_consensus_rev")
    add("수요", "6사 capex 내년 컨센서스 수정폭 (직전 집계 대비, 수동)", v, "%",
        f"{TH['capex_consensus_rev']:.0f}% 이하 (하향 수정)", v is not None and v <= TH["capex_consensus_rev"])
    v = m.get("ocf_consensus_rev")
    add("수요", "6사 영업현금흐름 내년 컨센서스 수정폭 (직전 집계 대비, 수동)", v, "%",
        f"{TH['ocf_consensus_rev']:.0f}% 이하 (하향 수정)", v is not None and v <= TH["ocf_consensus_rev"])
    v = m.get("mu_slowdown_q")
    add("수요", "메모리(MU) 매출 YoY 연속 둔화 — HBM 주문 프록시", v, "개",
        f"{TH['mu_slowdown_q']}분기 이상", v is not None and v >= TH["mu_slowdown_q"])
    v = m.get("lab_rev_growth_ann")
    add("수요", "AI 연구소 매출 증가 속도 (오픈AI+앤트로픽 연환산, 최근 6개월 연율, 수동)", v, "%",
        f"{TH['lab_rev_growth_ann']:.0f}% 이하 (최종 수요 둔화)", v is not None and v <= TH["lab_rev_growth_ann"])
    v = m.get("pxq_chg_13w")
    nm = "AI 토큰 지출 P×Q 13주 변화 (OpenRouter, 제번스 모니터)"
    if v is None and m.get("pxq_rebase_since"):
        nm += f" — {m['pxq_rebase_since'][5:].replace('-', '/')} 가격 계산 방식 변경, 새 기준 쌓는 중"
    add("수요", nm, v, "%",
        f"{TH['pxq_chg_13w']:.0f}% 이하 (Q 증가 < P 하락)", v is not None and v <= TH["pxq_chg_13w"])
    v = m.get("ct_requests_chg_13w")
    add("수요", "AI 요청 수 13주 변화 (OpenRouter, 작업 수 프록시)", v, "%",
        f"{TH['ct_requests_chg_13w']:.0f}% 이하 (작업 수 정체)", v is not None and v <= TH["ct_requests_chg_13w"])

    v = m.get("bbb_last")
    add("레버리지", "BBB 회사채 OAS 수준 (오라클·브로드컴급)", v, "bp",
        f"{TH['bbb_oas_level']:.0f}bp 이상", v is not None and v >= TH["bbb_oas_level"])
    v = m.get("bbb_chg_90d_bp")
    add("레버리지", "BBB OAS 90일 상승폭", v, "bp",
        f"+{TH['bbb_oas_chg_90d']:.0f}bp 이상", v is not None and v >= TH["bbb_oas_chg_90d"])
    v = m.get("aa_chg_90d_bp")
    add("레버리지", "AA OAS 90일 상승폭 (하이퍼스케일러·NVIDIA급)", v, "bp",
        f"+{TH['aa_oas_chg_90d']:.0f}bp 이상", v is not None and v >= TH["aa_oas_chg_90d"])
    hy = (data["leverage"].get("spreads") or {}).get("HY_OAS") or {}
    v = hy["values"][-1] if hy.get("values") else None
    add("레버리지", "하이일드 OAS 수준 (신용시장 전반)", v, "bp",
        f"{TH['hy_oas_level']:.0f}bp 이상", v is not None and v >= TH["hy_oas_level"])
    v = m.get("ccc_chg_90d_bp")
    add("레버리지", "CCC OAS 90일 상승폭 (최약체 조달창구)", v, "bp",
        f"+{TH['ccc_oas_chg_90d']:.0f}bp 이상", v is not None and v >= TH["ccc_oas_chg_90d"])
    v = m.get("orcl_rpo_qoq")
    add("레버리지", "오라클 RPO QoQ (계약 취소·전환 프록시, SEC)", v, "%",
        f"{TH['orcl_rpo_qoq']:.0f}% 이하 (감소 전환)", v is not None and v <= TH["orcl_rpo_qoq"])
    v = m.get("neocloud_dd_avg")
    add("레버리지", "네오클라우드 평균 52주 낙폭", v, "%",
        f"{TH['neocloud_drawdown']}% 이하", v is not None and v <= TH["neocloud_drawdown"])
    v = m.get("orcl_dd")
    add("레버리지", "오라클(ORCL) 52주 낙폭", v, "%",
        f"{TH['orcl_drawdown']}% 이하", v is not None and v <= TH["orcl_drawdown"])
    for t in PRIVATE_CREDIT:
        v = m.get(f"{t}_chg_180d")
        add("레버리지", f"{t} 6개월 수익률 (BDC/사모신용 프록시)", v, "%",
            f"{TH['bdc_chg_180d']}% 이하", v is not None and v <= TH["bdc_chg_180d"])
    v = m.get("crwv_capex_yoy")
    add("레버리지", "CoreWeave 분기 capex YoY (SEC)", v, "%",
        f"{TH['crwv_capex_yoy']:.0f}% 이하 (감소 전환)", v is not None and v <= TH["crwv_capex_yoy"])
    v = m.get("crwv_op_consensus_rev")
    add("레버리지", "코어위브 내년 조정 영업이익 컨센서스 수정폭 (직전 집계 대비, 수동)", v, "%",
        f"{TH['crwv_op_consensus_rev']:.0f}% 이하 (하향 수정)", v is not None and v <= TH["crwv_op_consensus_rev"])
    cds = data["leverage"].get("cds") or {}
    v = (cds.get("level") or {}).get("ORCL")
    add("레버리지", f"오라클 5Y CDS (수동 스냅샷 {cds.get('date', '')})", v, "bp",
        f"{TH['orcl_cds_level']:.0f}bp 이상", v is not None and v >= TH["orcl_cds_level"])
    v = (cds.get("level") or {}).get("CRWV")
    add("레버리지", f"코어위브 5Y CDS (수동 스냅샷 {cds.get('date', '')})", v, "bp",
        f"{TH['crwv_cds_level']:.0f}bp 이상 (신용 디스트레스)", v is not None and v >= TH["crwv_cds_level"])

    pillar_status = {}
    for p in ["공급", "수요", "레버리지"]:
        rows = [a for a in alerts if a["pillar"] == p and a["known"]]
        n_bad = sum(1 for a in rows if a["status"] == "serious")
        pillar_status[p] = ("serious" if n_bad >= 2 else "warning" if n_bad == 1 else "good")
    data["alerts"] = alerts
    data["pillar_status"] = pillar_status
    return data


# ──────────────────────────────────────────────────────────────────────────────
# AI 투자 시나리오 확률 (신호 기반 추정)
#   지표 → 경로별 스트레스(0 평온 ~ 100 위험) → 가중 평균 종합 점수 S → 확률
#   시나리오 = 6사 내년 capex 컨센서스가 12개월 뒤 유지(지속) / 5~20% 하향(지연·감속) / 20% 초과 하향(축소)
#   가중치·기준값은 처음 정한 값 — scenario_history.csv 에 쌓이는 기록과 실제 결과를 비교해 고친다.
# ──────────────────────────────────────────────────────────────────────────────
SCENARIO_CSV = os.path.join(BASE_DIR, "scenario_history.csv")
POLYMARKET_JSON = os.path.join(BASE_DIR, "..", "docs", "data", "polymarket_summary.json")
SCN_ORDER = ["hyper", "neo", "demand", "macro", "policy"]
# 숫자 데이터가 없는 '정책·이벤트'는 수동 판단이라 가중치를 낮게 둔다
SCN_WEIGHTS = {"hyper": 0.30, "neo": 0.25, "demand": 0.20, "macro": 0.15, "policy": 0.10}
SCN_NAMES = {"hyper": "빅테크 투자 여력", "neo": "네오클라우드 신용", "demand": "실제 수요 (칩 주문·AI 사용량)",
             "macro": "신용시장·금리", "policy": "정책·이벤트 (수동)"}
# 종합 점수 → 확률: P(지연 이상) = σ((S−50)/10), P(축소) = σ((S−75)/10)
SCN_MID_DELAY, SCN_MID_CUT, SCN_SCALE = 50.0, 75.0, 10.0


def _scn_item(name, v, calm, bad, w, unit="", nd=0, sign=False):
    """지표 하나 → 0(평온 calm) ~ 100(위험 bad) 점수. 값이 없으면 None(계산에서 빠짐)."""
    if v is None:
        return None
    x = (float(v) - calm) / (bad - calm)
    num = f"{float(v):+,.{nd}f}" if sign else f"{float(v):,.{nd}f}"
    return {"name": name, "text": num + unit, "score": round(max(0.0, min(1.0, x)) * 100.0), "w": w}


def build_scenario(data):
    m = data.get("metrics", {}) or {}
    lev, dem = data.get("leverage", {}) or {}, data.get("demand", {}) or {}
    cds = (lev.get("cds") or {}).get("level") or {}

    def avg(*keys):
        vs = [m.get(k) for k in keys if m.get(k) is not None]
        return sum(vs) / len(vs) if vs else None

    # 클라우드 평균 성장률의 전 분기 대비 변화(%p) — 두 분기 모두 있는 회사만
    cloud_d = None
    cy = dem.get("cloud_yoy") or {}
    qs = sorted(cy)
    if len(qs) >= 2:
        common = [k for k in cy[qs[-1]] if k in cy[qs[-2]]]
        if common:
            cloud_d = (sum(cy[qs[-1]][k] for k in common) - sum(cy[qs[-2]][k] for k in common)) / len(common)

    # 코어위브: 최근 실적 분기 기준 영업이익이 이자비용의 몇 %인지(최근 4분기 합)
    cover = None
    cf = lev.get("crwv_fin") or {}
    act = [i for i, lb in enumerate(cf.get("labels", [])) if not lb.endswith("E")]
    if act and cf.get("interest") and cf["interest"][act[-1]]:
        cover = cf["op"][act[-1]] / cf["interest"][act[-1]] * 100.0

    # 하이일드 OAS 수준·90일 변화
    hy_last = hy_d90 = None
    hy = (lev.get("spreads") or {}).get("HY_OAS") or {}
    if hy.get("values"):
        hy_last = hy["values"][-1]
        try:
            cut = (datetime.strptime(hy["dates"][-1], "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
            past = [v for dd, v in zip(hy["dates"], hy["values"]) if dd <= cut and v is not None]
            if past and hy_last is not None:
                hy_d90 = hy_last - past[-1]
        except (ValueError, TypeError):
            pass

    # 폴리마켓: 다음 연준 회의의 금리 변화 기대값(bp) — 폴리마켓 워치가 4시간마다 갱신하는 요약 파일
    fomc_bp = None
    try:
        with open(POLYMARKET_JSON, encoding="utf-8") as f:
            fomc_bp = (json.load(f).get("fomc") or {}).get("mean")
    except (OSError, ValueError):
        pass

    I = _scn_item
    groups = {
        "hyper": [
            I("내년 설비투자 예상 수정폭", m.get("capex_consensus_rev"), 5, -10, 3, "%", 1, True),
            I("내년 영업현금흐름 예상 수정폭", m.get("ocf_consensus_rev"), 5, -10, 3, "%", 1, True),
            I("설비투자 집행 속도(직전 1년 대비)", m.get("capex_runrate_vs_ttm"), 15, -5, 3, "%", 1, True),
            I("클라우드 성장률 변화(전 분기 대비)", cloud_d, 3, -8, 2, "%p", 1, True),
            I("빅테크 매출 성장 연속 둔화", m.get("hs_slowdown_q"), 0, 3, 1, "분기"),
            I("오라클 부도 보험료(CDS)", cds.get("ORCL"), 120, 320, 2, "bp"),
            I("우량 회사채(AA) 스프레드 90일 변화", m.get("aa_chg_90d_bp"), 0, 40, 1, "bp", 0, True),
            I("오라클 수주잔고 증가율(전 분기 대비)", m.get("orcl_rpo_qoq"), 5, -5, 1, "%", 1, True),
            I("오라클 주가 낙폭(1년 고점 대비)", m.get("orcl_dd"), -15, -55, 1, "%", 1),
        ],
        "neo": [
            I("코어위브 부도 보험료(CDS)", cds.get("CRWV"), 400, 1200, 3, "bp"),
            I("코어위브 조정 영업이익/이자비용", cover, 150, 30, 2, "%"),
            I("코어위브 내년 영업이익 예상 수정폭", m.get("crwv_op_consensus_rev"), 5, -15, 2, "%", 1, True),
            I("코어위브 설비투자 증가율(1년 전 대비)", m.get("crwv_capex_yoy"), 50, -20, 1, "%", 0, True),
            I("네오클라우드 주가 낙폭(1년 고점 대비)", m.get("neocloud_dd_avg"), -20, -70, 2, "%", 1),
            I("최저 등급(CCC) 스프레드 90일 변화", m.get("ccc_chg_90d_bp"), 0, 250, 2, "bp", 0, True),
        ],
        "demand": [
            I("엔비디아 데이터센터 매출(전 분기 대비)", m.get("nvda_dc_qoq_last"), 12, -3, 3, "%", 1, True),
            I("AI 연구소 매출 증가 속도(연율)", m.get("lab_rev_growth_ann"), 150, 30, 3, "%", 0, True),
            I("마이크론 매출 성장 연속 둔화", m.get("mu_slowdown_q"), 0, 3, 2, "분기"),
            I("AI 토큰 지출 13주 변화", m.get("pxq_chg_13w"), 20, -10, 2, "%", 1, True),
            I("최신 GPU(B200) 임대가 90일 변화", m.get("b200_rent_chg_90d"), 0, -30, 2, "%", 1, True),
            I("GPU 가동률", m.get("gpu_util_pct"), 80, 55, 2, "%", 1),
            I("데이터센터 리츠 6개월 수익률", avg("DLR_chg_180d", "EQIX_chg_180d"), 0, -20, 1, "%", 1, True),
        ],
        "macro": [
            I("하이일드 스프레드 수준", hy_last, 280, 500, 3, "bp"),
            I("하이일드 스프레드 90일 변화", hy_d90, 0, 120, 2, "bp", 0, True),
            I("BBB 스프레드 90일 변화", m.get("bbb_chg_90d_bp"), 0, 60, 2, "bp", 0, True),
            I("사모대출(BDC) 6개월 수익률", avg("BIZD_chg_180d", "PBDC_chg_180d"), 0, -20, 1, "%", 1, True),
            I("다음 연준 회의 금리 변화 예상(폴리마켓)", fomc_bp, -25, 40, 2, "bp", 0, True),
        ],
        "policy": [
            {"name": it.get("name", ""), "text": it.get("note", ""), "score": round(float(it["score"])), "w": 1}
            for it in ((data.get("scenario_manual") or {}).get("items") or []) if it.get("score") is not None
        ],
    }

    channels, tot_w, tot = [], 0.0, 0.0
    for key in SCN_ORDER:
        items = [x for x in groups[key] if x]
        if not items:
            continue
        score = sum(x["score"] * x["w"] for x in items) / sum(x["w"] for x in items)
        hot = sorted([x for x in items if x["score"] >= 50], key=lambda x: -x["score"] * x["w"])[:3]
        channels.append({
            "key": key, "name": SCN_NAMES[key], "weight": SCN_WEIGHTS[key], "score": round(score, 1),
            "level": "낮음" if score < 35 else ("보통" if score < 60 else "높음"), "manual": key == "policy",
            "drivers": [(f"{x['name']} {x['score']}점" if key == "policy" else f"{x['name']} {x['text']}") for x in hot],
            "items": items})
        tot_w += SCN_WEIGHTS[key]
        tot += SCN_WEIGHTS[key] * score
    if not channels:
        return data
    stress = tot / tot_w

    def sig(x):
        return 1.0 / (1.0 + math.exp(-x))
    keep = round((1.0 - sig((stress - SCN_MID_DELAY) / SCN_SCALE)) * 100)
    cut = round(sig((stress - SCN_MID_CUT) / SCN_SCALE) * 100)
    probs = {"keep": keep, "delay": 100 - keep - cut, "cut": cut}

    # 기록: 같은 날짜는 덮어쓰고, 직전 날짜 기록과 비교한다
    fields = ["date", "stress", "keep", "delay", "cut"] + SCN_ORDER
    today = date.today().isoformat()
    rows = []
    if os.path.exists(SCENARIO_CSV):
        with open(SCENARIO_CSV, encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if r.get("date")]
    prev_row = next((r for r in reversed(rows) if r["date"] < today), None)
    row = {"date": today, "stress": f"{stress:.1f}", **{k: probs[k] for k in ("keep", "delay", "cut")},
           **{k: "" for k in SCN_ORDER}, **{c["key"]: c["score"] for c in channels}}
    rows = [r for r in rows if r["date"] != today] + [row]
    if data.get("mode") == "live":
        with open(SCENARIO_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    prev = None
    if prev_row:
        prev = {"date": prev_row["date"], "stress": num(prev_row.get("stress")),
                **{k: (int(num(prev_row.get(k))) if num(prev_row.get(k)) is not None else None)
                   for k in ("keep", "delay", "cut")},
                "ch": {k: num(prev_row.get(k)) for k in SCN_ORDER}}
    data["scenario"] = {
        "horizon": "12개월", "stress": round(stress, 1), "probs": probs, "prev": prev, "channels": channels,
        "history": {"dates": [r["date"] for r in rows],
                    **{k: [num(r.get(k)) for r in rows] for k in ("keep", "delay", "cut")}},
    }
    log(f"시나리오: 종합 {stress:.1f} → 지속 {probs['keep']}% · 지연 {probs['delay']}% · 축소 {probs['cut']}% "
        + " / ".join(f"{c['name']} {c['score']:.0f}" for c in channels))
    return data


# ──────────────────────────────────────────────────────────────────────────────
# 강세·약세 시나리오 체크리스트 (표시 전용 — 시나리오 확률 계산에는 넣지 않는다)
#   강세: Situational Awareness 3Q26 서한 요약 영상의 논리 / 약세: TrendForce 11/27 D램 기본·비관 시나리오의 근거
#   상태: met(충족·확인됨) / mixed(엇갈림·조짐) / no(반대·아직 아님) / unknown(미확인)
#   자동 판정 = 이 대시보드 지표 + 메모리 대시보드 판정 JSON(memory-cycle/data/cycle_view_manual.json)
# ──────────────────────────────────────────────────────────────────────────────
CHECKLIST_MEMORY_JSON = os.path.join(BASE_DIR, "..", "memory-cycle", "data", "cycle_view_manual.json")


def build_checklists(data):
    man = data.get("checklists_manual") or {}
    if not man.get("bull") and not man.get("bear"):
        return data
    m = data.get("metrics", {}) or {}
    sc = data.get("scenario") or {}
    mem = {}
    try:
        with open(CHECKLIST_MEMORY_JSON, encoding="utf-8") as f:
            mem = json.load(f)
    except (OSError, ValueError):
        pass
    rows = {r.get("area"): r for r in mem.get("rows", [])}
    peak = (mem.get("peak_warning") or {}).get("items") or []

    def dots(area):
        """메모리 대시보드 판정 → 'g' 강세 / 'y' 중립 / 'b' 약세 / None(없음)"""
        dd = (rows.get(area) or {}).get("dots")
        if not dd:
            return None
        return "b" if ("o" in dd or "r" in dd) else ("y" if "y" in dd else "g")

    def pk(i):
        """HBM 정점 경고 조건 i → 'met' 충족 / 'watch' 경계 / 'no' 아님 / None"""
        if i >= len(peak):
            return None
        return "met" if peak[i].get("met") else ("watch" if peak[i].get("watch") else "no")

    def pct(v, nd=1):
        return "—" if v is None else f"{v:+.{nd}f}%"

    def row_txt(area):
        r = rows.get(area) or {}
        return f"{r.get('label', '—')} — {r.get('direction', '')}" if r else "메모리 대시보드 판정을 읽지 못함"

    def make(side, key, name, measure, status=None, now=None):
        """status 가 None 이면 수동 값(없으면 unknown). now 는 자동 문구 + 수동 문구를 이어 붙인다."""
        mm = (man.get(side) or {}).get(key) or {}
        auto = status is not None
        txt = " · ".join(x for x in (now, mm.get("now")) if x)
        return {"name": name, "measure": measure, "status": status if auto else mm.get("status", "unknown"),
                "now": txt or "—", "auto": auto}

    # ── 강세 ──
    lt, lg, ln = m.get("lab_rev_total_bil"), m.get("lab_rev_growth_ann"), m.get("lab_rev_need_ann")
    # 지금 속도(최근 6개월 연율)가 '2028년 말 1조 달러'에 필요한 속도 이상이면 충족, 절반 이상이면 부분
    st_lab = None if lg is None or ln is None else ("met" if lg >= ln else ("mixed" if lg >= ln / 2 else "no"))
    lab_txt = (None if lt is None else
               f"두 회사 연환산 합계 약 ${lt:,.0f}B" + (f", 최근 6개월 속도 연 {lg:+.0f}%" if lg is not None else "")
               + (f" — 2028년 말 1조 달러에 필요한 속도 연 {ln:+.0f}%" if ln is not None else ""))
    a, b = m.get("ct_tok_per_req_chg_13w"), m.get("ct_requests_chg_13w")
    st_agent = None if a is None or b is None else ("met" if a > 0 and b > 0 else ("mixed" if a > 0 or b > 0 else "no"))
    p3, p4 = pk(2), pk(3)
    st_orders = None if p3 is None or p4 is None else ("no" if "met" in (p3, p4) else ("mixed" if "watch" in (p3, p4) else "met"))
    dsv = dots("Server DDR5")
    st_price = {"g": "met", "y": "mixed", "b": "no"}.get(dsv)
    st_disc = {"no": "met", "watch": "mixed", "met": "no"}.get(pk(0))
    de, dc = dots("Enterprise SSD"), dots("Consumer NAND")
    st_nand = None if de is None or dc is None else ("no" if "b" in (de, dc) else ("met" if de == dc == "g" else "mixed"))
    keep = (sc.get("probs") or {}).get("keep")
    st_capex = None if keep is None else ("met" if keep >= 70 else ("mixed" if keep >= 50 else "no"))
    bull = [
        make("bull", "lab_revenue", "AI 연구소 매출이 폭발적으로 늘어난다 (오픈AI+앤트로픽 연환산 매출 1조 달러)",
             "두 회사의 연환산 매출(발표·보도) — 2028년 말 도달 속도", st_lab, lab_txt),
        make("bull", "agent", "AI 에이전트 작업이 길고 무거워진다", "요청당 토큰 · 요청 수(OpenRouter)", st_agent,
             f"요청당 토큰 13주 {pct(a)} · 요청 수 {pct(b)}"),
        make("bull", "hbm_per_chip", "칩 하나에 들어가는 메모리가 늘어난다", "가속기당 HBM 용량·대역폭"),
        make("bull", "orders", "2027년 이후 주문이 이미 확보돼 있다", "장기계약 · 물량 배정(메모리 대시보드 정점 조건 ③④)", st_orders),
        make("bull", "price", "고객이 더 비싼 메모리 값을 낸다", "서버 D램 판정(메모리 대시보드)", st_price, row_txt("Server DDR5")),
        make("bull", "discipline", "메모리 업체가 증설에 신중하다", "HBM 공급 vs 주문 속도(메모리 대시보드 정점 조건 ①)", st_disc),
        make("bull", "nand", "낸드도 계속 모자란다", "기업용 SSD·소비자 낸드 판정(메모리 대시보드)", st_nand,
             f"기업용 SSD: {(rows.get('Enterprise SSD') or {}).get('label', '—')} · 소비자 낸드: {(rows.get('Consumer NAND') or {}).get('label', '—')}"),
        make("bull", "op2028", "2028년 이익 예상이 올라간다", "삼성전자·SK하이닉스 2028년 영업이익 컨센서스"),
        make("bull", "capex", "빅테크가 투자를 줄이지 않는다", "위 시나리오의 '투자 지속' 확률", st_capex,
             None if keep is None else f"투자 지속 {keep}% · 지연·감속 {sc['probs']['delay']}% · 축소 {sc['probs']['cut']}%"),
    ]

    # ── 약세 ──
    dcv = dots("Conventional DRAM")
    st_dprice = "met" if "b" in (dsv, dcv) else None          # 판정이 약세로 내려가면 확인됨, 아니면 수동
    dpc = dots("Mobile/PC DRAM")
    st_cons = {"b": "met", "y": "mixed", "g": "no"}.get(dpc)
    st_sup = {"met": "met", "watch": "mixed", "no": "no"}.get(pk(0))
    reg = next((it for it in ((data.get("scenario_manual") or {}).get("items") or []) if "규제" in it.get("name", "")), None)
    st_reg = None if not reg or reg.get("score") is None else ("met" if reg["score"] >= 70 else ("mixed" if reg["score"] >= 40 else "no"))
    neo = next((c["score"] for c in sc.get("channels", []) if c.get("key") == "neo"), None)
    cy = m.get("crwv_capex_yoy")
    st_neo = None if neo is None else ("met" if neo >= 60 and cy is not None and cy <= 0 else ("mixed" if neo >= 60 else "no"))
    rent, util = m.get("b200_rent_chg_90d"), m.get("gpu_util_pct")
    st_gpu = None if rent is None and util is None else (
        "met" if (rent is not None and rent <= -20) or (util is not None and util < 60)
        else ("mixed" if (rent is not None and rent < 0) or (util is not None and util < 75) else "no"))
    bear = [
        make("bear", "dram_buying", "D램을 사들이는 속도가 느려진다", "공급망 구매 동향 · 중국 클라우드 주문(TrendForce)"),
        make("bear", "dram_price", "D램 계약가 오름폭이 줄다가 하락으로 돌아선다", "일반·서버 D램 계약가(TrendForce) · 메모리 대시보드 판정",
             st_dprice, row_txt("Conventional DRAM") if st_dprice else None),
        make("bear", "consumer", "비싼 메모리 때문에 PC·스마트폰 수요가 줄어든다", "Mobile/PC D램 판정(메모리 대시보드)", st_cons, row_txt("Mobile/PC DRAM")),
        make("bear", "supply", "메모리 공급이 크게 늘어난다", "HBM 공급 vs 주문 속도(메모리 대시보드 정점 조건 ①) · 설비투자 예상", st_sup),
        make("bear", "regulation", "미국 데이터센터 규제가 현실이 된다", "정책·이벤트 경로의 규제 점수(수동 판단)", st_reg,
             None if not reg else f"규제 점수 {reg['score']:.0f}/100 — {reg.get('note', '')}"),
        make("bear", "neocloud", "네오클라우드의 돈줄이 막히고 투자가 줄어든다", "네오클라우드 신용 경로 점수 · 코어위브 설비투자", st_neo,
             None if neo is None else f"신용 스트레스 {neo:.0f}/100 · 코어위브 설비투자 1년 전 대비 {pct(cy, 0)}(아직 줄지 않음)"
             if cy is not None and cy > 0 else (None if neo is None else f"신용 스트레스 {neo:.0f}/100 · 코어위브 설비투자 1년 전 대비 {pct(cy, 0)}")),
        make("bear", "export", "첨단 칩 수출 통제가 더 강해진다", "미국 상무부 규제 발표"),
        make("bear", "server_destock", "서버 업체가 구매를 줄이고 재고를 줄인다 (비관 시나리오)", "서버 출하 · D램 납품 대기 기간"),
        make("bear", "gpu_rent", "GPU 임대가와 가동률이 떨어진다", "최신 GPU(B200) 임대가 90일 변화 · GPU 가동률", st_gpu,
             f"B200 임대가 90일 {pct(rent)} · 가동률 {'—' if util is None else f'{util:.1f}%'}"),
    ]
    for lst in (bull, bear):
        for it in lst:
            if it["status"] not in ("met", "mixed", "no", "unknown"):
                it["status"] = "unknown"
    data["checklists"] = {"bull": {"items": bull}, "bear": {"items": bear},
                          "as_of": man.get("as_of"), "memory_as_of": mem.get("as_of")}
    log("체크리스트: 강세 충족 %d/%d · 약세 확인 %d/%d" % (
        sum(i["status"] == "met" for i in bull), len(bull), sum(i["status"] == "met" for i in bear), len(bear)))
    return data


# ──────────────────────────────────────────────────────────────────────────────
# HTML 렌더링
# ──────────────────────────────────────────────────────────────────────────────
def render(data):
    tpl_path = os.path.join(BASE_DIR, "dashboard_template.html")
    if os.path.exists(tpl_path):
        with open(tpl_path, encoding="utf-8") as f:
            tpl = f.read()
    else:
        tpl = TEMPLATE
    html = tpl.replace("__DATA_JSON__", json.dumps(data, ensure_ascii=False))
    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)
    log(f"대시보드 생성 완료 → {OUTPUT_HTML}")


def main():
    ap = argparse.ArgumentParser(description="AI 사이클 리스크 모니터")
    ap.add_argument("--sample", action="store_true", help="네트워크 없이 예시 데이터로 생성")
    args = ap.parse_args()
    if args.sample:
        data = collect_sample()
    else:
        try:
            data = collect_live()
        except ModuleNotFoundError as e:
            log(f"필요 패키지 없음: {e}. → pip install yfinance pandas requests")
            sys.exit(1)
    data = judge(data)
    data = build_scenario(data)
    data = build_checklists(data)
    render(data)


# 템플릿은 파일 하단에 정의 (단일 파일 배포용)
TEMPLATE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI 사이클 리스크 모니터 — 호황은 어떻게 끝나는가</title>
<style>
  .viz-root{
    color-scheme: light;
    --page:#f9f9f7; --surface-1:#fcfcfb;
    --text-primary:#0b0b0b; --text-secondary:#52514e; --text-muted:#898781;
    --grid:#e1e0d9; --baseline:#c3c2b7; --border:rgba(11,11,11,0.10);
    --s1:#2a78d6; --s2:#eb6834; --s3:#1baf7a; --s4:#eda100;
    --good:#0ca30c; --warning:#fab219; --serious:#ec835a; --critical:#d03b3b;
    --good-text:#006300;
  }
  @media (prefers-color-scheme: dark){
    :root:where(:not([data-theme="light"])) .viz-root{
      color-scheme: dark;
      --page:#0d0d0d; --surface-1:#1a1a19;
      --text-primary:#ffffff; --text-secondary:#c3c2b7; --text-muted:#898781;
      --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
      --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500;
      --good-text:#0ca30c;
    }
  }
  :root[data-theme="dark"] .viz-root{
    color-scheme: dark;
    --page:#0d0d0d; --surface-1:#1a1a19;
    --text-primary:#ffffff; --text-secondary:#c3c2b7; --text-muted:#898781;
    --grid:#2c2c2a; --baseline:#383835; --border:rgba(255,255,255,0.10);
    --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500;
    --good-text:#0ca30c;
  }
  *{box-sizing:border-box}
  body{margin:0;font-family:system-ui,-apple-system,"Segoe UI","Malgun Gothic",sans-serif;
       background:#f9f9f7;color:#0b0b0b;}
  @media (prefers-color-scheme: dark){
    :root:where(:not([data-theme="light"])) body{background:#0d0d0d;color:#ffffff;}
  }
  :root[data-theme="dark"] body{background:#0d0d0d;color:#ffffff;}
  .viz-root{max-width:1080px;margin:0 auto;padding:28px 20px 60px;}
  header h1{font-size:22px;margin:0 0 4px;}
  header .sub{color:var(--text-secondary);font-size:13px;}
  .banner{margin:14px 0 0;padding:10px 14px;border:1px solid var(--border);border-radius:8px;
          background:var(--surface-1);color:var(--text-secondary);font-size:13px;}
  .tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:20px 0 8px;}
  .tile{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px;}
  .tile .label{font-size:13px;color:var(--text-secondary);}
  .tile .value{font-size:30px;font-weight:600;margin:2px 0;}
  .tile .delta{font-size:12px;color:var(--text-muted);}
  .status{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;
          padding:2px 8px;border-radius:999px;border:1px solid var(--border);}
  .status .ic{font-size:11px;}
  .status.good{color:var(--good-text);} .status.warning{color:var(--text-primary);}
  .status.serious{color:var(--critical);}
  section{margin-top:34px;}
  section>h2{font-size:16px;margin:0 0 2px;}
  section>.desc{display:none;} /* 2026-11 사용자 요청: 제목 아래 설명 숨김(문구는 남겨 둠) */
  .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:14px;}
  @media(max-width:920px){.cards{grid-template-columns:1fr;}}
  .card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px 10px;}
  .card h3{font-size:13.5px;margin:0 0 2px;font-weight:600;}
  .card .note{display:none;} /* 2026-11 사용자 요청: 카드 설명 숨김 — 다시 보이려면 이 줄을 원래 스타일로 */
  .card .subhead{font-size:12.5px;font-weight:600;margin:14px 0 2px;}
  /* 탭: 주소 끝이 #scenario 면 시나리오만, 아니면 나머지만 보인다 */
  .viz-root[data-view="scn"]>.tiles,.viz-root[data-view="scn"]>section:not(#sec-scn){display:none;}
  .viz-root:not([data-view="scn"]):not([data-view="all"])>#sec-scn{display:none;}
  .viz-root[data-view="scn"]>#sec-scn{margin-top:22px;}
  .scn-bar{display:flex;height:34px;border-radius:8px;overflow:hidden;margin:10px 0 8px;gap:2px;}
  .scn-bar div{display:flex;align-items:center;justify-content:center;font-size:12.5px;font-weight:600;
    min-width:0;white-space:nowrap;overflow:hidden;}
  .scn-leg{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12.5px;color:var(--text-secondary);margin:4px 0 6px;}
  .scn-leg b{color:var(--text-primary);font-size:16px;font-weight:600;}
  .scn-leg .sw{width:10px;height:10px;border-radius:3px;display:inline-block;margin-right:5px;}
  .scn-leg .d{color:var(--text-muted);font-size:11.5px;}
  .scn-meta{font-size:12px;color:var(--text-muted);margin:2px 0 6px;}
  .scn-row{margin:10px 0 12px;}
  .scn-row .top{display:flex;justify-content:space-between;align-items:baseline;font-size:12.5px;gap:8px;}
  .scn-row .nm{font-weight:600;}
  .scn-row .sc{color:var(--text-secondary);white-space:nowrap;}
  .scn-track{height:8px;border-radius:999px;background:var(--grid);margin:5px 0 4px;overflow:hidden;}
  .scn-track i{display:block;height:100%;border-radius:999px;}
  .scn-row .dr{font-size:11.5px;color:var(--text-muted);line-height:1.45;}
  #scn-tbl td:nth-child(2),#scn-tbl th:nth-child(2){text-align:left;}
  .ck-row{display:grid;grid-template-columns:76px 1fr;gap:8px;padding:9px 0;border-top:1px solid var(--grid);}
  .ck-row .nm{font-size:12.5px;font-weight:600;}
  .ck-row .dr{font-size:12px;color:var(--text-secondary);line-height:1.5;margin-top:2px;}
  .ck-row .ms{font-size:11px;color:var(--text-muted);margin-top:2px;}
  .ck-b{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:600;white-space:nowrap;
    align-self:start;margin-top:1px;}
  .ck-b i{width:9px;height:9px;border-radius:50%;display:inline-block;flex:none;}
  .info-btn{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;
    margin-left:6px;padding:0;border-radius:50%;border:1px solid var(--baseline);background:transparent;
    color:var(--text-muted);font:600 10.5px/1 Georgia,serif;font-style:italic;cursor:pointer;vertical-align:1px;}
  .info-btn:hover,.info-btn[aria-expanded="true"]{color:var(--text-primary);border-color:var(--text-muted);}
  .info-pop{position:absolute;z-index:30;max-width:min(420px,calc(100vw - 32px));background:var(--surface-1);
    border:1px solid var(--border);border-radius:8px;padding:9px 12px;font-size:12px;line-height:1.55;
    color:var(--text-secondary);box-shadow:0 6px 20px rgba(0,0,0,.18);}
  .info-pop p{margin:0;} .info-pop p+p{margin-top:6px;}
  .legend{display:flex;flex-wrap:wrap;gap:12px;margin:6px 0 4px;font-size:12px;color:var(--text-secondary);}
  .legend .key{display:inline-flex;align-items:center;gap:5px;}
  .legend .sw{width:10px;height:10px;border-radius:3px;display:inline-block;}
  .chart{position:relative;}
  .chart svg{display:block;width:100%;}
  .tooltip{position:absolute;pointer-events:none;background:var(--surface-1);border:1px solid var(--border);
           border-radius:8px;padding:7px 10px;font-size:12px;box-shadow:0 3px 12px rgba(0,0,0,.12);
           display:none;z-index:5;min-width:120px;}
  .tooltip .tx{color:var(--text-muted);margin-bottom:3px;}
  .tooltip .row{display:flex;align-items:center;gap:6px;justify-content:space-between;color:var(--text-secondary);}
  .tooltip .row b{color:var(--text-primary);font-weight:600;font-variant-numeric:tabular-nums;}
  details.tbl{margin:4px 0 6px;}
  /* 최근 값 표 + 기간 버튼 (제번스 모니터·Compute/Task) */
  .recentwrap{overflow-x:auto;}
  table.recent{margin:2px 0 4px;}
  table.recent th{font-size:11px;line-height:1.25;vertical-align:bottom;}
  table.recent td{font-variant-numeric:tabular-nums;white-space:nowrap;line-height:1.25;}
  table.recent .chg{display:block;font-size:10.5px;color:var(--text-muted);}
  table.recent td:first-child .chg{display:inline;margin-left:3px;}
  table.recent td.old{color:var(--text-muted);}
  .rng{display:flex;gap:4px;justify-content:flex-end;margin:6px 0 0;}
  .rng button{font-size:11px;padding:2px 9px;border:1px solid var(--grid);background:none;color:var(--text-muted);border-radius:10px;cursor:pointer;}
  .rng button.on{border-color:var(--text-muted);color:var(--text-primary);font-weight:600;}
  details.tbl summary{font-size:12px;color:var(--text-muted);cursor:pointer;}
  table{border-collapse:collapse;width:100%;font-size:12px;margin-top:6px;}
  th,td{text-align:right;padding:4px 8px;border-bottom:1px solid var(--grid);
        font-variant-numeric:tabular-nums;color:var(--text-secondary);}
  th{color:var(--text-muted);font-weight:600;} th:first-child,td:first-child{text-align:left;}
  .alerts td:first-child,.alerts th:first-child{text-align:left;}
  .empty{padding:26px 10px;text-align:center;color:var(--text-muted);font-size:13px;
         border:1px dashed var(--grid);border-radius:8px;margin:8px 0;}
  footer{margin-top:40px;font-size:12px;color:var(--text-muted);line-height:1.7;}
  footer a{color:var(--text-secondary);}
</style>
</head>
<body>
<div class="viz-root">
  <header>
    <h1>AI 사이클 리스크 모니터</h1>
    <div class="sub">호황이 끝나는 3가지 경로 — <b>공급과잉(1999)</b> · <b>수요둔화(2022)</b> · <b>레버리지(2008)</b> · 생성: <span id="genAt"></span></div>
    <div class="banner" id="sampleBanner" style="display:none">
      ⚠ 지금 보이는 것은 <b>예시 데이터</b>입니다. <code>python ai_cycle_monitor.py</code> 를 실행하면 실제 데이터로 갱신됩니다.
    </div>
  </header>

  <div class="tiles" id="tiles"></div>

  <section id="sec-scn">
    <h2>AI 투자 시나리오 — 앞으로 12개월</h2>
    <p class="desc">이 대시보드의 지표들을 다섯 가지 우려 경로로 묶어, 앞으로 12개월 동안 빅테크의 AI 시설 투자가 이어질지 줄어들지를 확률로 나타낸 것입니다. 미래를 맞히는 예측이 아니라 '지금 신호들이 어느 쪽을 가리키는지'를 한 숫자로 요약한 추정치입니다.</p>
    <div class="cards">
      <div class="card"><h3>시나리오 확률 (신호 기반 추정)</h3>
        <p class="note">세 시나리오는 6대 하이퍼스케일러의 내년 설비투자 예상(증권가 컨센서스)이 12개월 뒤 어떻게 바뀌는지로 나눕니다. 투자 지속 = 유지 또는 상향(5% 넘게 깎이지 않음) · 지연·감속 = 5~20% 하향, 또는 실제 집행 속도가 직전 1년 합계 아래로 · 축소 = 20% 넘게 하향 또는 주요 회사의 감축 발표.
          확률은 오른쪽 경로별 점수를 가중 평균한 종합 스트레스(0~100)에서 계산합니다. 종합 50이면 '투자 지속' 확률이 50%, 75면 '축소' 확률이 50%가 되도록 맞췄습니다. 가중치와 기준은 처음 정한 값이라, 쌓이는 기록을 실제 결과와 비교하며 고쳐 갑니다. 괄호는 직전 기록 대비 변화입니다.</p>
        <div id="scn-bar"></div>
        <div id="scn-hist"></div></div>
      <div class="card"><h3>우려 경로별 스트레스 (0~100)</h3>
        <p class="note">점수가 높을수록 그 경로의 걱정이 크다는 뜻입니다(35 미만 낮음 · 35~60 보통 · 60 이상 높음). 지표마다 '평온한 수준 = 0점, 위험한 수준 = 100점'으로 바꿔 경로별로 평균했습니다.
          종합 점수에 들어가는 비중: 빅테크 투자 여력 30% · 네오클라우드 신용 25% · 실제 수요 20% · 신용시장·금리 15% · 정책·이벤트 10%. '정책·이벤트'는 숫자 데이터가 없어 사람이 판단해 넣은 점수(수동)입니다. 막대 아래에는 점수를 끌어올린 지표를 적었고, '지표 전체 보기'에서 모든 지표의 값과 점수를 볼 수 있습니다.</p>
        <div id="scn-ch"></div></div>
      <div class="card"><h3>강세 시나리오 체크리스트</h3>
        <p class="note">AI 강세론이 맞다면 확인돼야 할 9가지입니다. Situational Awareness 펀드의 2026년 3분기 투자 서한을 요약한 영상(내일은 투자왕 - 김단테, 11/28)의 논리를 바탕으로 만들었고, 서한 원문은 확인하지 않았습니다. 이 펀드는 메모리 주식을 많이 들고 있는 이해관계자라, 주장을 믿는 용도가 아니라 맞는지 시험하는 용도입니다.
          '충족'은 지금 데이터가 그 주장과 같은 방향이라는 뜻입니다. '자동' 항목은 이 대시보드와 메모리 대시보드의 지표로 판정하고, '수동' 항목은 실적·보도를 반영할 때 사람이 고칩니다. 위의 시나리오 확률 계산에는 들어가지 않습니다.</p>
        <div id="ck-bull"></div></div>
      <div class="card"><h3>보수·약세 시나리오 체크리스트</h3>
        <p class="note">AI 투자가 꺾이는 쪽이 맞다면 확인될 9가지입니다. TrendForce(11/27)가 내놓은 D램 가격 기본·비관 시나리오의 근거를 바탕으로 만들었습니다(같은 채널의 11/28 영상에서 소개). TrendForce 기본 시나리오는 2027년 하반기 D램 가격 횡보 뒤 2028년 1분기부터 하락, 비관 시나리오는 2027년 4분기부터 하락입니다.
          '확인됨'이 늘어날수록 약세 쪽에 무게가 실립니다. '조짐'은 첫 신호는 있지만 숫자로 확인되지는 않은 상태입니다. '자동'·'수동'의 뜻은 강세 체크리스트와 같고, 시나리오 확률 계산에는 들어가지 않습니다.</p>
        <div id="ck-bear"></div></div>
    </div>
  </section>

  <section id="sec-supply">
    <h2>① 공급과잉 — 1999년형</h2>
    <p class="desc">AI 시설이 실제로 쓰이는 것보다 너무 많이 지어지고 있는지 봅니다. 1999년 인터넷 거품 때 광케이블이 남아돈 것과 같은 위험입니다. GPU를 빌려 쓰는 값, 데이터센터 회사 주가, 비어 있는 데이터센터 비율로 확인합니다.</p>
    <div class="cards">
      <div class="card"><h3>GPU 시간당 임대가 ($/hr, 임대중 중앙값)</h3>
        <p class="note">GPU를 시간 단위로 빌려 쓰는 장터(vast.ai)에서 실제로 빌려 간 가격의 중간값입니다. 가격 수준보다 최근 90일 동안 얼마나 변했는지를 봅니다. 최신 칩(B200) 값이 떨어지면 GPU가 남아돈다는 신호입니다.</p>
        <div id="ch-gpu"></div></div>
      <div class="card"><h3>데이터센터 REIT 주가 (시작=100)</h3>
        <p class="note">데이터센터를 지어 빌려주는 회사(디지털리얼티·에퀴닉스)의 주가입니다. 주가는 앞으로 임대가 잘될지를 먼저 반영하므로, 빈 데이터센터가 늘어날 조짐을 미리 보여 줍니다.</p>
        <div id="ch-reit"></div></div>
      <div class="card"><h3>데이터센터 공실률 (%)</h3>
        <p class="note" id="vacNote">북미 데이터센터 중 비어 있는 비율입니다(CBRE, 반기마다 발표). 낮을수록 공간이 모자란다는 뜻이고, 오르기 시작하면 너무 많이 지었다는 신호입니다.</p>
        <div id="ch-vac"></div></div>
    </div>
  </section>

  <section id="sec-demand">
    <h2>② 수요둔화 — 2022년형</h2>
    <p class="desc">AI에 돈을 쓰는 큰 회사들의 성장이 꺾이는지 봅니다. 2022년처럼 수요가 갑자기 식는 위험입니다. 빅테크 매출, 클라우드 성장률, 시설 투자액, AI 사용량으로 확인합니다.</p>
    <div class="cards">
      <div class="card"><h3>Hyperscaler 전사 매출 YoY (%)</h3>
        <p class="note">마이크로소프트·구글·아마존·메타의 회사 전체 매출이 1년 전보다 몇 % 늘었는지입니다. 광고·쇼핑 등 AI 밖의 사업도 모두 들어 있습니다. 함께 꺾이면 AI에 쓸 돈도 줄어들 수 있습니다.</p>
        <div id="ch-rev"></div></div>
      <div class="card"><h3>클라우드 부문 매출 YoY (%)</h3>
        <p class="note">클라우드 사업만 떼어 본 매출 성장률(1년 전 대비)입니다. AI 수요가 가장 먼저 숫자로 나타나는 곳입니다. 회사마다 범위가 조금 다릅니다 — 구글 클라우드는 업무용 소프트웨어(Workspace) 포함, Azure는 금액 없이 성장률만 공개, 오라클(OCI)은 결산 시기가 한 달 빠릅니다. 메타는 클라우드 사업이 없습니다.</p>
        <div id="ch-cloud"></div></div>
      <div class="card"><h3>NVIDIA 데이터센터 매출 성장률 (%)</h3>
        <p class="note">엔비디아 데이터센터(AI 칩) 매출 성장률로, AI 시설에 들어가는 돈 전체를 가늠하는 지표입니다. 1년 전 대비(YoY)는 큰 흐름을, 직전 분기 대비(QoQ)는 최근 속도를 보여 줍니다. 직전 분기 대비가 0% 아래로 내려가면 성장이 멈췄다는 경고입니다. 날짜는 엔비디아 결산 분기의 마지막 달입니다.</p>
        <div id="ch-nvda"></div></div>
      <div class="card"><h3>6대 Hyperscaler 연간 capex ($B)</h3>
        <p class="note">구글·마이크로소프트·아마존·메타·오라클·스페이스X가 1년에 시설(데이터센터·서버 등)에 쓰는 돈입니다(스페이스X는 2026년 10월 집계부터 포함). 파란 선은 증권가 예상(Bloomberg 집계), 주황 점은 공시된 실제 지출로 최근 두 분기 속도를 1년으로 환산한 값입니다. 실제 속도가 직전 1년 합계보다 낮아지거나, 내년 예상이 지난달보다 5% 넘게 깎이면 경계입니다. 아래 차트는 영업으로 버는 현금(영업현금흐름)과 투자액을 비교합니다 — 남는 현금(FCF)이 마이너스인 이유가 투자가 더 빨라서인지, 돈을 덜 벌어서인지 구분할 수 있습니다.</p>
        <div id="ch-capex"></div>
        <p class="subhead" id="capexcf-note">영업현금흐름 vs capex 컨센서스 ($B)</p>
        <div id="ch-capexcf"></div></div>
      <div class="card"><h3>AI 연구소 연환산 매출 — 오픈AI·앤트로픽 ($B)</h3>
        <p class="note" id="labNote">AI에 실제로 돈을 내는 쪽에 가장 가까운 숫자입니다. 기업·개인이 오픈AI·앤트로픽에 낸 돈이 클라우드 → 칩 → 메모리로 흘러가므로, 이 매출이 늘어야 위쪽의 큰 투자가 정당화됩니다. 연환산 매출은 최근 한 달 매출 × 12이고, 회사 발표나 주요 언론 보도로 확인된 값만 넣습니다. 매출보다 연산 약정(클라우드·칩을 몇 년간 쓰기로 한 금액)이 훨씬 빨리 늘면 빚과 공급사 금융으로 버티는 구조라 위험이 커집니다. 클라우드 매출과 일부 겹치므로(연구소가 낸 돈이 클라우드 매출에도 잡힘) 다른 지표와 더해서 보면 안 됩니다.</p>
        <div id="ch-labrev"></div></div>
      <div class="card"><h3>메모리(MU) 매출 YoY (%)</h3>
        <p class="note">마이크론 매출 성장률(1년 전 대비)입니다. 마이크론은 결산이 빅테크·엔비디아보다 한두 달 빨라, AI 메모리(HBM) 주문 변화가 가장 먼저 보이는 곳입니다. 주문이 줄면 매출 성장 둔화로 나타납니다.</p>
        <div id="ch-mu"></div></div>
      <div class="card"><h3>AI 토큰 P×Q — 제번스 모니터 (OpenRouter, 기준 주=100)</h3>
        <p class="note" id="pxqNote">AI 서비스 중개 사이트(OpenRouter)에서 1주일 동안 쓰인 AI 사용량(토큰 수, Q)과 평균 가격(P), 둘을 곱한 지출(P×Q)입니다. 처음 주를 100으로 맞췄습니다. 가격이 내려가는데 지출이 늘면 '싸지니까 더 많이 쓰는' 국면(제번스 효과)이고, 지출이 줄면 효율 개선이 수요를 앞지르기 시작했다는 뜻입니다.</p>
        <div id="ch-pxq"></div></div>
      <div class="card"><h3>Compute/Task 프록시 (OpenRouter·500.farm, 시작=100)</h3>
        <p class="note" id="ctNote">AI 작업 하나에 계산이 얼마나 드는지를 간접적으로 봅니다. 요청 한 번에 쓰는 토큰(작업 크기), 요청 횟수(작업 수), 최고 성능 모델의 가격, 중국 모델 점유율을 함께 그렸습니다. 토큰으로 잡히지 않는 계산은 GPU가 얼마나 바쁘게 도는지(가동률)로만 알 수 있어 같이 봐야 합니다.</p>
        <div id="ch-ct"></div></div>
    </div>
  </section>

  <section id="sec-leverage">
    <h2>③ 레버리지 — 2008년형</h2>
    <p class="desc">AI 시설을 빚으로 짓는 회사들이 돈 빌리기 어려워지는지 봅니다. 2008년 금융위기처럼 빚이 문제를 키우는 위험입니다. 회사채 금리 차이(스프레드), 빚이 많은 AI 클라우드 회사 주가, 부도 보험료(CDS)로 확인합니다.</p>
    <div class="cards">
      <div class="card"><h3>투자등급 신용 스프레드 (bp)</h3>
        <p class="note">회사채 금리가 같은 만기 국채보다 얼마나 높은지(스프레드, 1bp = 0.01%p)입니다. 높을수록 돈 빌리기가 비쌉니다. AA는 빅테크·엔비디아 같은 우량 회사, BBB는 오라클·브로드컴 같은 투자등급 맨 아래 회사의 대표값입니다(회사별 값은 유료라 등급 평균으로 봅니다).</p>
        <div id="ch-spread"></div></div>
      <div class="card"><h3>하이일드(HY) OAS (bp)</h3>
        <p class="note">신용등급이 낮은(투기등급) 회사채의 스프레드입니다. 신용시장 전체가 위험을 얼마나 꺼리는지 보여 주는 온도계입니다. 숫자가 투자등급보다 3~5배 커서 따로 그렸습니다. 급하게 오르면 2008년형 신용 경색의 신호입니다.</p>
        <div id="ch-hy"></div></div>
      <div class="card"><h3>CCC 등급 OAS (bp)</h3>
        <p class="note">가장 위험한 등급(CCC 이하) 회사채의 스프레드입니다. 신용이 약한 AI 회사도 쉽게 돈을 빌릴 수 있는지 보여 줍니다. 이상할 만큼 낮으면 과열, 90일 동안 150bp 넘게 뛰면 돈줄이 막히기 시작했다는 신호입니다.</p>
        <div id="ch-ccc"></div></div>
      <div class="card"><h3>네오클라우드 주가 (시작=100)</h3>
        <p class="note">GPU를 담보로 빚을 내 AI 클라우드를 짓는 신생 회사들(코어위브·네비우스·IREN·어플라이드디지털)의 주가입니다. 빚에 기댄 AI 투자의 건강 상태를 보여 줍니다.</p>
        <div id="ch-neo"></div></div>
      <div class="card"><h3>52주 고점 대비 낙폭 (%)</h3>
        <p class="note">신생 AI 클라우드 회사들과 오라클의 주가가 최근 1년 최고가보다 몇 % 내려와 있는지입니다. 낙폭이 깊을수록 시장이 이들의 빚 부담을 걱정한다는 뜻입니다.</p>
        <div id="ch-dd"></div></div>
      <div class="card"><h3>사모신용/BDC 프록시 (시작=100)</h3>
        <p class="note">사모대출(은행 밖에서 기업에 돈을 빌려주는 펀드) 시장을 대신 보여 주는 상장 상품(BIZD·PBDC)입니다. AI 시설 자금의 상당 부분이 이런 곳에서 나오므로, 하락하면 자금줄이 조여진다는 신호입니다.</p>
        <div id="ch-bdc"></div></div>
      <div class="card"><h3>CoreWeave 분기 capex ($B)</h3>
        <p class="note">코어위브가 분기마다 시설에 쓰는 돈입니다(공시 기준). 코어위브는 GPU를 담보로 빌린 돈으로 데이터센터를 짓기 때문에, 이 금액이 갑자기 줄면 돈줄이 막혔다는 신호입니다.</p>
        <div id="ch-crwv"></div></div>
      <div class="card"><h3>CoreWeave 조정 영업이익 vs 이자비용 ($B, 최근 4분기 합계)</h3>
        <p class="note" id="crwvFinNote">코어위브가 1년 동안 영업으로 버는 돈(조정 영업이익)과 빚에 내는 이자를 비교합니다. 날짜 뒤에 E가 붙은 분기는 증권가 예상(Bloomberg)입니다.
          점선(조정 영업이익−이자비용)이 0 아래면 영업으로 번 돈으로 이자도 다 못 낸다는 뜻이고, 0 위로 올라오면 이자를 감당하기 시작한다는 뜻입니다.
          조정 영업이익은 회사가 발표하는 수치로, 주식으로 주는 보상비 등을 뺀 것이라 회계 기준 영업이익보다 큽니다. 아래 차트는 앞으로 받기로 계약된 금액(수주잔고)입니다.
          내년 영업이익 예상이 지난 집계보다 10% 넘게 깎이면 경계입니다.</p>
        <div id="ch-crwvfin"></div>
        <p class="subhead" id="crwvbl-head">수주잔고 ($B)</p>
        <div id="ch-crwvbl"></div></div>
      <div class="card"><h3>빅테크·AI 인프라 5Y CDS 레벨 (bp)</h3>
        <p class="note" id="cdsNote">회사가 부도날 경우에 대비한 보험료(5년 CDS, 1bp = 0.01%p)입니다. 높을수록 시장이 부도 위험을 크게 봅니다. 유료 데이터라 기사·증권사 자료에 나온 값을 직접 기록하며, 괄호는 직전 기록 대비 변화입니다.</p>
        <div id="ch-cds"></div></div>
      <div class="card"><h3>오라클 RPO 수주잔고 ($B)</h3>
        <p class="note">오라클이 고객과 맺은 장기 클라우드 계약 중 아직 매출로 잡히지 않은 금액(수주잔고)입니다. 늘다가 멈추거나 줄기 시작하면 AI 회사들이 계약을 취소하거나 덜 쓰기 시작했다는 뜻으로, AI 계약 위험이 가장 먼저 숫자로 나타나는 곳입니다.</p>
        <div id="ch-rpo"></div></div>
    </div>
  </section>

  <section>
    <h2>경계 신호 체크리스트</h2>
    <p class="desc">각 지표가 미리 정해 둔 기준을 넘으면 '경계'로 표시합니다.</p>
    <div class="card"><div class="alerts" id="alertTable"></div></div>
  </section>

  <footer>
    데이터: Yahoo Finance(주가·분기매출) · FRED(신용 스프레드, 직접 차단 시 r.jina.ai·allorigins 프록시 폴백) ·
    500.farm=vast.ai 통계 미러(GPU 임대중/가용 중앙값) ·
    CBRE 반기 보고서(공실률, 수동) · 각사 실적발표(클라우드 부문 YoY, 수동)<br>
    개별 회사채 스프레드(오라클 CDS/채권)와 사모신용 실측 데이터는 무료 소스가 없어 BBB OAS·BDC 프록시로 대체.
  </footer>
</div>

<script>
const DATA = __DATA_JSON__;

/* ── 팔레트 슬롯(고정 순서: 순환 금지) ── */
const css = s => getComputedStyle(document.querySelector('.viz-root')).getPropertyValue(s).trim();
let SLOT = [], INK = {};
function refreshColors(){
  SLOT = ['--s1','--s2','--s3','--s4'].map(css);
  INK = {primary:css('--text-primary'), secondary:css('--text-secondary'), muted:css('--text-muted'),
         grid:css('--grid'), baseline:css('--baseline'), surface:css('--surface-1'),
         good:css('--good-text'), critical:css('--critical')};
}

/* ── 유틸 ── */
const fmt = (v,d=1) => v==null ? '—' : Number(v).toLocaleString('en-US',{maximumFractionDigits:d,minimumFractionDigits:0});
function niceTicks(min,max,n=5){
  if(min===max){min-=1;max+=1;}
  const span=max-min, step0=span/n, mag=Math.pow(10,Math.floor(Math.log10(step0)));
  const step=[1,2,2.5,5,10].map(m=>m*mag).find(s=>span/s<=n+1)||mag*10;
  const lo=Math.floor(min/step)*step, hi=Math.ceil(max/step)*step, out=[];
  for(let v=lo;v<=hi+1e-9;v+=step) out.push(+v.toFixed(10));
  return out;
}
const svgEl=(t,a)=>{const e=document.createElementNS('http://www.w3.org/2000/svg',t);
  for(const k in a) e.setAttribute(k,a[k]); return e;};

/* ── 라인 차트: 2px 라인, r4 엔드도트+서피스 링, 크로스헤어 툴팁, 표 보기 ── */
// 최근 값 표 — 차트 위에 최근 n회 수집값(실제 단위)과 직전 수집 대비 변화
// cols: [{h:머리글, vals:배열, nd:소수 자리, dep:가격 계산 방식에 따라 달라지는 값, pp:%p 변화}]
function recentTable(elId, labels, cols, method, n=4){
  const host=document.getElementById(elId); if(!host||!labels||!labels.length) return;
  let box=document.getElementById(elId+'-recent');
  if(!box){box=document.createElement('div');box.id=elId+'-recent';box.className='recentwrap';host.parentNode.insertBefore(box,host);}
  const L=labels.length-1, from=Math.max(0,L-n+1), oldM=i=>method&&method[i]!==method[L];
  const chg=(c,i)=>{const a=c.vals;
    if(i<1||a[i]==null||a[i-1]==null) return '';
    if(c.dep&&method&&method[i]!==method[i-1]) return '<span class="chg">계산 변경</span>';
    if(c.pp){const d=a[i]-a[i-1];return `<span class="chg">${d>=0?'+':''}${d.toFixed(1)}%p</span>`;}
    if(!a[i-1]) return '';
    const p=(a[i]/a[i-1]-1)*100;return `<span class="chg">${p>=0?'+':''}${p.toFixed(1)}%</span>`;};
  let h='<table class="recent"><tr><th>수집일</th>'+cols.map(c=>`<th>${c.h}</th>`).join('')+'</tr>';
  for(let i=L;i>=from;i--){
    h+=`<tr><td>${String(labels[i]).slice(5).replace('-','/')}${oldM(i)?' <span class="chg">옛 계산</span>':''}</td>`+
      cols.map(c=>`<td${c.dep&&oldM(i)?' class="old"':''}>${fmt(c.vals[i],c.nd)}${chg(c,i)}</td>`).join('')+'</tr>';
  }
  box.innerHTML=h+'</table>';
}
// 기간 버튼 — 고른 기간만 잘라 다시 그림(세로축도 그 구간에 맞춰짐). 고른 값은 화면 크기 변경 후에도 유지
const RNG={};
function rangeButtons(elId, labels, draw, defDays=84){
  const host=document.getElementById(elId); if(!host||!labels||!labels.length) return;
  let bar=document.getElementById(elId+'-rng');
  if(!bar){bar=document.createElement('div');bar.id=elId+'-rng';bar.className='rng';host.parentNode.insertBefore(bar,host);}
  const last=Date.parse(String(labels[labels.length-1]).slice(0,10));
  const fromOf=d=>{if(!d) return 0;const t=last-d*864e5;const i=labels.findIndex(l=>Date.parse(String(l).slice(0,10))>=t);return Math.max(0,i);};
  const set=d=>{RNG[elId]=d;bar.querySelectorAll('button').forEach(b=>b.classList.toggle('on',+b.dataset.d===d));draw(fromOf(d));};
  bar.innerHTML=[['최근 12주',84],['전체',0]].map(([t,d])=>`<button type="button" data-d="${d}">${t}</button>`).join('');
  bar.querySelectorAll('button').forEach(b=>b.onclick=()=>set(+b.dataset.d));
  set(RNG[elId]!==undefined?RNG[elId]:defDays);
}
const sliceSeries=(series,f)=>series.map(s=>({...s,dates:s.dates.slice(f),values:s.values.slice(f)}));
function lineChart(elId, series, opts={}){
  const host=document.getElementById(elId); if(!host) return;
  host.innerHTML='';
  series=series.filter(s=>s&&s.values&&s.values.length);
  if(!series.length){host.innerHTML='<div class="empty">데이터 없음 — 스크립트 실행 또는 manual_data.json 입력 필요</div>';return;}
  // 시리즈별 기간이 다르면(상장 시점 차이 등) 날짜 합집합 축으로 재정렬
  // — 첫 시리즈가 짧을 때 나머지가 플롯 영역 밖까지 그려지는 문제 방지
  if(!opts.labels&&series.length>1){
    const d0=series[0].dates;
    if(series.some(s=>s.dates.length!==d0.length||s.dates[0]!==d0[0]||s.dates[s.dates.length-1]!==d0[d0.length-1])){
      const all=[...new Set([].concat(...series.map(s=>s.dates)))].sort();
      series=series.map(s=>{const idx={};s.dates.forEach((d,i)=>idx[d]=s.values[i]);
        return {name:s.name,dates:all,values:all.map(d=>idx[d]??null)};});
    }
  }
  const labels=opts.labels||series[0].dates;
  const unit=opts.unit||'';
  // 범례 (2개 이상 시리즈면 항상)
  if(series.length>1){
    const lg=document.createElement('div');lg.className='legend';
    series.forEach((s,i)=>{lg.insertAdjacentHTML('beforeend',
      `<span class="key"><span class="sw" style="${s.dash?`background:none;border-top:2px dashed ${s.color||SLOT[i]};border-radius:0;height:0;width:14px`:`background:${s.color||SLOT[i]}`}"></span>${s.name}</span>`);});
    host.appendChild(lg);
  }
  const wrap=document.createElement('div');wrap.className='chart';host.appendChild(wrap);
  const W=Math.max(320,host.clientWidth||430), H=opts.h||210;
  const M={t:14,r:56,b:26,l:44};
  const svg=svgEl('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H});
  wrap.appendChild(svg);
  const tip=document.createElement('div');tip.className='tooltip';wrap.appendChild(tip);

  const n=labels.length;
  const allV=series.flatMap(s=>s.values).filter(v=>v!=null);
  let ticks=niceTicks(Math.min(...allV),Math.max(...allV),4);
  const ymin=ticks[0], ymax=ticks[ticks.length-1];
  const tstep=ticks.length>1?ticks[1]-ticks[0]:1, tdec=tstep>=1?0:(tstep>=0.1?1:2);
  // opts.time: 날짜 라벨을 실제 시간 간격대로 배치 — 관측 간격이 고르지 않은 시계열(월말 백필 + 일별 수집 등)
  const tms=opts.time?labels.map(l=>Date.parse(String(l).slice(0,10))):null;
  const t0=tms?Math.min(...tms):0, t1=tms?Math.max(...tms):0;
  const XT=t=>M.l+(W-M.l-M.r)*(t-t0)/((t1-t0)||1);
  const X=i=>tms?XT(tms[i]):M.l+(n<=1?0:(W-M.l-M.r)*i/(n-1));
  const Y=v=>M.t+(H-M.t-M.b)*(1-(v-ymin)/(ymax-ymin));
  // 그리드 + y축 눈금 (헤어라인, 점선 금지)
  ticks.forEach(t=>{
    svg.appendChild(svgEl('line',{x1:M.l,x2:W-M.r,y1:Y(t),y2:Y(t),stroke:INK.grid,'stroke-width':1}));
    const tx=svgEl('text',{x:M.l-6,y:Y(t)+4,'text-anchor':'end','font-size':10.5,fill:INK.muted,
      style:'font-variant-numeric:tabular-nums'});
    tx.textContent=fmt(t,tdec); svg.appendChild(tx);
  });
  svg.appendChild(svgEl('line',{x1:M.l,x2:W-M.r,y1:Y(ymin),y2:Y(ymin),stroke:INK.baseline,'stroke-width':1}));
  // x축 눈금 ~6개 (time 모드는 매월 1일 위치)
  const xLabel=(x,txt)=>{const t=svgEl('text',{x,y:H-8,'text-anchor':'middle','font-size':10.5,fill:INK.muted});
    t.textContent=txt; svg.appendChild(t);};
  if(tms){
    const a=new Date(t0), b=new Date(t1);
    const months=(b.getUTCFullYear()-a.getUTCFullYear())*12+b.getUTCMonth()-a.getUTCMonth();
    const mstep=Math.max(1,Math.ceil(months/6));
    for(let k=0;k<=months;k+=mstep){
      const d=Date.UTC(a.getUTCFullYear(),a.getUTCMonth()+k,1);
      if(d<t0) continue;
      const dd=new Date(d);
      xLabel(XT(d),dd.getUTCFullYear()+'-'+String(dd.getUTCMonth()+1).padStart(2,'0'));
    }
  }else{
    const xtick=Math.max(1,Math.round(n/6));
    // 짧은 기간(약 6개월 이하 날짜 축)은 월이 겹치지 않게 월-일로 표시
    const dspan=(Date.parse(String(labels[n-1]).slice(0,10))-Date.parse(String(labels[0]).slice(0,10)))/864e5;
    const md=dspan>0&&dspan<190;
    for(let i=0;i<n;i+=xtick) xLabel(X(i),md?String(labels[i]).slice(5,10):String(labels[i]).slice(0,7));
  }
  // 세로 표시선 (opts.vline={label, text}) — 계산 방식 변경 등
  if(opts.vline){const vi=labels.indexOf(opts.vline.label);
    if(vi>=0){svg.appendChild(svgEl('line',{x1:X(vi),x2:X(vi),y1:M.t,y2:H-M.b,stroke:INK.muted,'stroke-width':1,'stroke-dasharray':'3 3'}));
      if(opts.vline.text){const vt=svgEl('text',{x:X(vi)-4,y:M.t+10,'text-anchor':'end','font-size':10.5,fill:INK.muted});
        vt.textContent=opts.vline.text;svg.appendChild(vt);}}}
  // 시리즈 (끝 레이블: 겹치면 생략 — 범례·툴팁이 대신함 / 넘치면 생략)
  const usedLabelY=[];
  series.forEach((s,si)=>{
    const col=s.color||SLOT[si];
    // 값 undefined = 이 시리즈에 없는 날짜(다른 시리즈의 관측일) → 건너뛰고 잇는다 / null = 값 없음 → 선을 끊는다
    const pts=s.values.map((v,i)=>v===undefined?undefined:v==null?null:[X(i),Y(v)]);
    let d='', pen=false;
    pts.forEach(p=>{if(p===undefined) return; if(p===null){pen=false;return;}
      d+=(pen?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1); pen=true;});
    const pa={d,fill:'none',stroke:col,'stroke-width':s.dash?1.5:2,'stroke-linejoin':'round','stroke-linecap':'round'};
    if(s.dash) pa['stroke-dasharray']='5 4';
    svg.appendChild(svgEl('path',pa));
    if(s.dots) pts.forEach(p=>{if(p) svg.appendChild(svgEl('circle',{cx:p[0],cy:p[1],r:2.5,fill:col}));});
    const last=pts.filter(Boolean).pop();
    if(last){
      svg.appendChild(svgEl('circle',{cx:last[0],cy:last[1],r:4,fill:col,stroke:INK.surface,'stroke-width':2}));
      const lv=s.values.filter(v=>v!=null).pop();
      const txt=(series.length<=2?fmt(lv):s.name);
      const estW=String(txt).length*6.6;
      const collide=usedLabelY.some(y=>Math.abs(y-last[1])<12);
      if(!collide && last[0]+8+estW<=W-2){
        const t=svgEl('text',{x:last[0]+8,y:last[1]+4,'font-size':11,fill:INK.secondary,
          style:'font-variant-numeric:tabular-nums'});
        t.textContent=txt; svg.appendChild(t);
        usedLabelY.push(last[1]);
      }
    }
  });
  // 크로스헤어 + 툴팁
  const cross=svgEl('line',{y1:M.t,y2:H-M.b,stroke:INK.baseline,'stroke-width':1,visibility:'hidden'});
  svg.appendChild(cross);
  svg.addEventListener('mousemove',ev=>{
    const r=svg.getBoundingClientRect();
    const x=(ev.clientX-r.left)*W/r.width;
    let i=0; for(let k=1;k<n;k++) if(Math.abs(X(k)-x)<Math.abs(X(i)-x)) i=k;
    cross.setAttribute('x1',X(i));cross.setAttribute('x2',X(i));cross.setAttribute('visibility','visible');
    tip.style.display='block';
    tip.innerHTML=`<div class="tx">${labels[i]}</div>`+series.map((s,si)=>s.values[i]===undefined?'':
      `<div class="row"><span class="key"><span class="sw" style="background:${s.color||SLOT[si]};width:8px;height:8px;border-radius:2px;display:inline-block;margin-right:4px"></span>${s.name}</span><b>${fmt(s.values[i])}${unit}</b></div>`).join('');
    const px=X(i)*r.width/W;
    tip.style.left=(px>r.width*0.6?px-tip.offsetWidth-12:px+12)+'px';
    tip.style.top='14px';
  });
  svg.addEventListener('mouseleave',()=>{tip.style.display='none';cross.setAttribute('visibility','hidden');});
  // 표 보기 (접근성 릴리프)
  const det=document.createElement('details');det.className='tbl';
  det.innerHTML='<summary>표 보기</summary>';
  const tb=document.createElement('table');
  tb.innerHTML='<tr><th>구분</th>'+series.map(s=>`<th>${s.name}</th>`).join('')+'</tr>';
  const step=Math.max(1,Math.round(n/12));
  for(let i=0;i<n;i+=step){
    tb.insertAdjacentHTML('beforeend',`<tr><td>${labels[i]}</td>`+
      series.map(s=>`<td>${fmt(s.values[i])}${unit}</td>`).join('')+'</tr>');
  }
  det.appendChild(tb);host.appendChild(det);
}

/* ── 가로 막대(낙폭): ≤24px 두께, 데이터 끝 4px 라운드, 팁 값 라벨 ── */
function hbarChart(elId, items, unit='%'){
  const host=document.getElementById(elId); if(!host) return;
  host.innerHTML='';
  items=items.filter(it=>it.value!=null);
  if(!items.length){host.innerHTML='<div class="empty">데이터 없음</div>';return;}
  const W=Math.max(320,host.clientWidth||430), rowH=34;
  // 왼쪽 여백은 가장 긴 라벨에 맞춰 동적으로 (괄호 라벨 잘림 방지)
  const lw=Math.max(...items.map(it=>String(it.label).length))*6.6+12;
  const M={t:8,r:56,b:22,l:Math.max(56,Math.ceil(lw))};
  const H=M.t+M.b+rowH*items.length;
  const wrap=document.createElement('div');wrap.className='chart';host.appendChild(wrap);
  const svg=svgEl('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H});
  wrap.appendChild(svg);
  const minV=Math.min(...items.map(i=>i.value),0);
  const maxV=Math.max(...items.map(i=>i.value),0);
  const ticks=niceTicks(minV,maxV,4);
  const t0=ticks[0], tn=ticks[ticks.length-1];
  const X=v=>M.l+(W-M.l-M.r)*(v-t0)/((tn-t0)||1);
  ticks.forEach(t=>{
    svg.appendChild(svgEl('line',{x1:X(t),x2:X(t),y1:M.t,y2:H-M.b,stroke:INK.grid,'stroke-width':1}));
    const tx=svgEl('text',{x:X(t),y:H-6,'text-anchor':'middle','font-size':10.5,fill:INK.muted});
    tx.textContent=fmt(t,0);svg.appendChild(tx);
  });
  svg.appendChild(svgEl('line',{x1:X(0),x2:X(0),y1:M.t,y2:H-M.b,stroke:INK.baseline,'stroke-width':1}));
  items.forEach((it,i)=>{
    const y=M.t+rowH*i+(rowH-22)/2, x0=X(0), xv=X(it.value), neg=it.value<0;
    // 베이스라인(0) 쪽 직각, 데이터 끝 4px 라운드 (음수=왼쪽, 양수=오른쪽)
    const p=neg
      ?`M ${x0} ${y} L ${xv+4} ${y} Q ${xv} ${y} ${xv} ${y+4} L ${xv} ${y+18} Q ${xv} ${y+22} ${xv+4} ${y+22} L ${x0} ${y+22} Z`
      :`M ${x0} ${y} L ${xv-4} ${y} Q ${xv} ${y} ${xv} ${y+4} L ${xv} ${y+18} Q ${xv} ${y+22} ${xv-4} ${y+22} L ${x0} ${y+22} Z`;
    svg.appendChild(svgEl('path',{d:p,fill:SLOT[0]}));
    const lb=svgEl('text',{x:M.l-6,y:y+15,'text-anchor':'end','font-size':11.5,fill:INK.secondary});
    lb.textContent=it.label;svg.appendChild(lb);
    // 값 라벨은 막대 끝 바깥, 공간이 없으면 안쪽에 표시
    let inside,vx,anchor;
    if(neg){inside=(xv-6)<(M.l+44);vx=inside?xv+6:xv-6;anchor=inside?'start':'end';}
    else{inside=(xv+6)>(W-M.r-4);vx=inside?xv-6:xv+6;anchor=inside?'end':'start';}
    const vl=svgEl('text',{x:vx,y:y+15,'text-anchor':anchor,'font-size':11,
      fill:inside?INK.surface:INK.secondary,style:'font-variant-numeric:tabular-nums'});
    vl.textContent=fmt(it.value)+unit;svg.appendChild(vl);
  });
}

/* ── 상태 배지 ── */
const STATUS_META={good:{ic:'●',t:'정상'},warning:{ic:'▲',t:'주의'},serious:{ic:'■',t:'경계'}};
function badge(st){const m=STATUS_META[st]||STATUS_META.good;
  return `<span class="status ${st}"><span class="ic">${m.ic}</span>${m.t}</span>`;}

/* ── 렌더 ── */
function renderAll(){
  refreshColors();
  document.getElementById('genAt').textContent=DATA.generated_at;
  if(DATA.mode==='sample') document.getElementById('sampleBanner').style.display='block';

  // 축별 상태 타일
  const m=DATA.metrics, ps=DATA.pillar_status||{};
  const tiles=[
    {label:'① 공급과잉 신호', st:ps['공급'],
     value:m.gpu_rent_chg_90d!=null?fmt(m.gpu_rent_chg_90d)+'%':'—',
     delta:'H100 임대중 90일 변화'+(m.b200_rent_chg_90d!=null?' · B200 '+fmt(m.b200_rent_chg_90d)+'%':'')},
    {label:'② 수요둔화 신호', st:ps['수요'],
     value:(()=>{const ry=DATA.demand.revenue_yoy;const vs=Object.values(ry).map(o=>o.yoy[o.yoy.length-1]).filter(v=>v!=null);
       return vs.length?fmt(vs.reduce((a,b)=>a+b,0)/vs.length)+'%':'—';})(),
     delta:'Hyperscaler 평균 매출 YoY'+(m.nvda_dc_yoy_last!=null?' · NVDA DC +'+fmt(m.nvda_dc_yoy_last)+'% ($'+fmt(m.nvda_dc_last_bil)+'B)':'')},
    {label:'③ 레버리지 신호', st:ps['레버리지'],
     value:m.bbb_last!=null?fmt(m.bbb_last,0)+'bp':'—',
     delta:`BBB OAS · 90일 ${m.bbb_chg_90d_bp>=0?'+':''}${fmt(m.bbb_chg_90d_bp,0)}bp · 네오클라우드 낙폭 ${fmt(m.neocloud_dd_avg)}%`},
  ];
  document.getElementById('tiles').innerHTML=tiles.map(t=>
    `<div class="tile"><div class="label">${t.label} ${badge(t.st)}</div>
     <div class="value">${t.value}</div><div class="delta">${t.delta}</div></div>`).join('');

  // AI 투자 시나리오 — 확률 막대 + 경로별 스트레스
  const sc=DATA.scenario, secS=document.getElementById('sec-scn');
  if(!sc||!sc.probs){ if(secS) secS.style.display='none'; }
  else {
    const P=sc.probs, pv=sc.prev;
    const segs=[['keep','투자 지속','var(--good)','#fff'],['delay','지연·감속','var(--warning)','#1a1a19'],
                ['cut','축소','var(--critical)','#fff']];
    const dl=k=>{ if(!pv||pv[k]==null) return ''; const d=P[k]-pv[k];
      return `<span class="d"> (${d===0?'변화 없음':(d>0?'+':'')+d+'%p'})</span>`; };
    document.getElementById('scn-bar').innerHTML=
      '<div class="scn-bar">'+segs.map(s=>`<div style="flex:${Math.max(P[s[0]],0.5)} 1 0;background:${s[2]};color:${s[3]}" title="${s[1]} ${P[s[0]]}%">${P[s[0]]>=9?P[s[0]]+'%':''}</div>`).join('')+'</div>'+
      '<div class="scn-leg">'+segs.map(s=>`<span><span class="sw" style="background:${s[2]}"></span>${s[1]} <b>${P[s[0]]}%</b>${dl(s[0])}</span>`).join('')+'</div>'+
      `<div class="scn-meta">종합 스트레스 ${fmt(sc.stress,0)} / 100`+(pv?` · 직전 기록(${pv.date}) ${fmt(pv.stress,0)}`:' · 첫 기록')+'</div>';
    const lvC={'낮음':'var(--good)','보통':'var(--warning)','높음':'var(--critical)'};
    document.getElementById('scn-ch').innerHTML=sc.channels.map(c=>{
      const d=(pv&&pv.ch&&pv.ch[c.key]!=null)?Math.round(c.score-pv.ch[c.key]):0;
      return `<div class="scn-row"><div class="top"><span class="nm">${c.name}</span>`+
        `<span class="sc">${fmt(c.score,0)} · ${c.level}${d?` (${d>0?'+':''}${d})`:''}</span></div>`+
        `<div class="scn-track"><i style="width:${Math.max(c.score,1)}%;background:${lvC[c.level]}"></i></div>`+
        `<div class="dr">${c.drivers.length?c.drivers.join(' · '):'점수를 끌어올린 지표 없음'}</div></div>`;}).join('')+
      '<details class="tbl" id="scn-tbl"><summary>지표 전체 보기</summary><table><tr><th>경로</th><th>지표</th><th>현재 값</th><th>점수</th></tr>'+
      sc.channels.map(c=>c.items.map((it,i)=>`<tr><td>${i?'':c.name}</td><td>${it.name}</td><td>${it.text}</td><td>${it.score}</td></tr>`).join('')).join('')+
      '</table></details>';
    const hh=sc.history||{};
    if(hh.dates&&hh.dates.length>=2){
      lineChart('scn-hist',[
        {name:'투자 지속',dates:hh.dates,values:hh.keep,color:css('--good')},
        {name:'지연·감속',dates:hh.dates,values:hh.delay,color:css('--warning')},
        {name:'축소',dates:hh.dates,values:hh.cut,color:css('--critical')}],{unit:'%',h:150});
    }
    // 강세·약세 체크리스트 (표시 전용)
    const ck=DATA.checklists||{};
    const CKL={bull:{met:['충족','var(--good)'],mixed:['엇갈림','var(--warning)'],no:['반대','var(--critical)'],unknown:['미확인','var(--baseline)']},
               bear:{met:['확인됨','var(--critical)'],mixed:['조짐','var(--warning)'],no:['아직 아님','var(--good)'],unknown:['미확인','var(--baseline)']}};
    ['bull','bear'].forEach(k=>{
      const host=document.getElementById('ck-'+k), c=ck[k];
      if(!host) return;
      if(!c||!c.items||!c.items.length){ host.closest('.card').style.display='none'; return; }
      const L=CKL[k], cnt=st=>c.items.filter(i=>i.status===st).length;
      host.innerHTML='<div class="scn-leg">'+['met','mixed','no','unknown'].map(st=>
          `<span><span class="sw" style="background:${L[st][1]}"></span>${L[st][0]} <b>${cnt(st)}</b></span>`).join('')+
        `<span class="d">전체 ${c.items.length}개</span></div>`+
        c.items.map((it,i)=>{const l=L[it.status]||L.unknown;
          return `<div class="ck-row"><span class="ck-b"><i style="background:${l[1]}"></i>${l[0]}</span>`+
            `<div><div class="nm">${i+1}. ${it.name}</div><div class="dr">${it.now}</div>`+
            `<div class="ms">${it.measure} · ${it.auto?'자동':'수동'}</div></div></div>`;}).join('');
    });
  }

  // ① 공급 — 모델별 임대중 중앙값 (공통 날짜축 정렬, H100 가용 호가는 참고선)
  const g=DATA.supply.gpu_rental||{};
  const gDates=[...new Set([].concat(...Object.keys(g).map(mo=>g[mo].dates)))].sort();
  // 그 시리즈에 없는 날짜는 undefined(선을 잇고 건너뜀), 있는데 값이 비면 null(선을 끊음)
  const gAlign=(mo,key)=>{const idx={};g[mo].dates.forEach((d,i)=>idx[d]=g[mo][key][i]??null);
    return gDates.map(d=>idx[d]);};
  const gSeries=[];
  Object.keys(g).forEach(mo=>{
    if((g[mo].rented||[]).some(v=>v!=null))
      gSeries.push({name:mo+' 임대중',dates:gDates,values:gAlign(mo,'rented')});
  });
  if(g['H100 SXM']&&(g['H100 SXM'].avail||[]).some(v=>v!=null))
    gSeries.push({name:'H100 가용 호가',dates:gDates,values:gAlign('H100 SXM','avail')});
  lineChart('ch-gpu',gSeries,{labels:gDates,unit:'$',time:true});
  const reit=DATA.supply.dc_reit_indexed||{};
  lineChart('ch-reit', Object.keys(reit).map(k=>({name:k,dates:reit[k].dates,values:reit[k].values})));
  const vac=DATA.supply.vacancy||[];
  if(vac.length){
    lineChart('ch-vac',[{name:'공실률',dates:vac.map(v=>v.date),values:vac.map(v=>v.vacancy_pct)}],
      {labels:vac.map(v=>v.date),unit:'%',h:180});
    const vl=vac[vac.length-1], vp=vac.length>1?vac[vac.length-2]:null;
    document.getElementById('vacNote').textContent=
      `최신 ${vl.date} ${fmt(vl.vacancy_pct)}%`+(vp?` · 직전 ${vp.date} ${fmt(vp.vacancy_pct)}%`:'')+
      ` — 데이터센터 중 비어 있는 비율입니다(CBRE${vl.region?', '+vl.region:''}, 반기마다 발표). 낮을수록 공간이 모자란다는 뜻이고, `+
      `오르기 시작하면 너무 많이 지었다는 신호입니다. 다음 발표는 이듬해 2~3월(하반기분)입니다.`;
  } else {
    document.getElementById('ch-vac').innerHTML=
      '<div class="empty">manual_data.json 의 datacenter_vacancy 에 CBRE 공실률을 입력하세요</div>';
  }

  // ② 수요
  const ry=DATA.demand.revenue_yoy||{};
  const rSeries=Object.keys(ry).filter(t=>ry[t].yoy.length).map(t=>({name:t,dates:ry[t].quarters,values:ry[t].yoy}));
  // 공통 분기축으로 정렬
  if(rSeries.length){
    const qs=[...new Set(rSeries.flatMap(s=>s.dates))].sort();
    rSeries.forEach(s=>{s.values=qs.map(q=>{const i=s.dates.indexOf(q);return i<0?null:s.values[i];});s.dates=qs;});
    lineChart('ch-rev',rSeries,{labels:qs,unit:'%'});
  } else lineChart('ch-rev',[]);
  const cy=DATA.demand.cloud_yoy||{};
  const cqs=Object.keys(cy).sort();
  if(cqs.length){
    const names=[...new Set(cqs.flatMap(q=>Object.keys(cy[q])))];
    lineChart('ch-cloud',names.map(nm=>({name:nm,dates:cqs,values:cqs.map(q=>cy[q][nm]??null)})),
      {labels:cqs,unit:'%'});
  } else {
    document.getElementById('ch-cloud').innerHTML=
      '<div class="empty">manual_data.json 의 cloud_segment_yoy 에 분기 실적을 입력하세요</div>';
  }
  const nv=DATA.demand.nvda_dc||{};
  if(nv.labels&&nv.labels.length){
    const nvSeries=[{name:'YoY',dates:nv.labels,values:nv.yoy}];
    if(nv.qoq&&nv.qoq.some(v=>v!=null)) nvSeries.push({name:'QoQ',dates:nv.labels,values:nv.qoq});
    lineChart('ch-nvda',nvSeries,{labels:nv.labels,unit:'%'});
  } else {
    document.getElementById('ch-nvda').innerHTML=
      '<div class="empty">manual_data.json 의 nvda_dc_revenue_bil 에 분기 매출($B)을 입력하세요</div>';
  }
  const lrv=DATA.demand.lab_revenue||{}, lrc=lrv.companies||{};
  const lrk=Object.keys(lrc).filter(k=>lrc[k].dates&&lrc[k].dates.length);
  if(lrk.length){
    const L=[...new Set([].concat(...lrk.map(k=>lrc[k].dates)))].sort();
    const mk=c=>{const mp={};c.dates.forEach((d,i)=>mp[d]=c.values[i]);return L.map(d=>d in mp?mp[d]:undefined);};
    const ln=document.getElementById('labNote');
    if(ln&&lrv.note&&!ln.dataset.base){ln.dataset.base=ln.textContent;ln.textContent=lrv.note+ln.dataset.base;}
    lineChart('ch-labrev',lrk.map(k=>({name:lrc[k].name,dates:L,values:mk(lrc[k]),dots:true})),{labels:L,unit:'B',time:true,h:200});
  } else {
    document.getElementById('ch-labrev').innerHTML='<div class="empty">확인된 매출 자료 입력 대기</div>';
  }
  const mu=DATA.demand.mu_yoy||{};
  if(mu.quarters&&mu.quarters.length){
    lineChart('ch-mu',[{name:'MU',dates:mu.quarters,values:mu.yoy}],{labels:mu.quarters,unit:'%',h:190});
  } else {
    document.getElementById('ch-mu').innerHTML='<div class="empty">수집 대기</div>';
  }
  const tk=DATA.demand.token_pxq||{};
  if(tk.labels&&tk.labels.length){
    const idx=a=>{const b=a.find(v=>v!=null);return a.map(v=>v==null?null:+(v/b*100).toFixed(1));};
    const L=tk.labels.length-1;
    const B=tk.break?tk.labels.indexOf(tk.break):-1, bd=B>0?tk.labels[B].slice(5).replace('-','/'):'';
    document.getElementById('pxqNote').textContent=
      `최근 주(${tk.labels[L]}): 사용량 ${fmt(tk.tokens_t[L])}조 토큰 · 평균 가격 100만 토큰당 $${fmt(tk.price[L],3)} · 지출 $${fmt(tk.spend_m[L])}M(백만 달러) — `+
      `AI 서비스 중개 사이트(OpenRouter)에서 1주일 동안 쓰인 사용량(Q)과 평균 가격(P), 둘을 곱한 지출(P×Q)입니다. `+
      (B>0?`${bd} 주부터 가격 계산 방식을 고쳐(같은 모델의 할인판·보안 서버판·무료판 가격을 구분) 그 주를 100으로 맞췄습니다. 점선은 옛 계산이라 참고만 하세요. `:`처음 주를 100으로 맞췄습니다. `)+
      `가격이 내려가는데 지출이 늘면 '싸지니까 더 많이 쓰는' 국면(제번스 효과)이고, 지출이 줄면 효율 개선이 수요를 앞지르기 시작했다는 뜻입니다.`;
    recentTable('ch-pxq',tk.labels,[
      {h:'처리량<br>조 토큰/주',vals:tk.tokens_t,nd:1},
      {h:'단가<br>$/100만 토큰',vals:tk.price,nd:3,dep:true},
      {h:'지출<br>$M/주',vals:tk.spend_m,nd:1,dep:true}],tk.method);
    if(B>0){
      const ix=(a,b)=>a.map(v=>v==null||!b?null:+(v/b*100).toFixed(1));
      const pre=a=>a.map((v,i)=>i<B?v:null), post=a=>a.map((v,i)=>i>=B?v:null);
      const lastPre=a=>{for(let i=B-1;i>=0;i--) if(a[i]!=null) return a[i]; return null;};
      const S=[
        {name:'Q 처리량',dates:tk.labels,values:ix(tk.tokens_t,tk.tokens_t[B])},
        {name:'P 단가',dates:tk.labels,values:ix(post(tk.price),tk.price[B])},
        {name:'P×Q 지출',dates:tk.labels,values:ix(post(tk.spend_m),tk.spend_m[B])},
        {name:'P 단가(옛 계산)',dates:tk.labels,values:ix(pre(tk.price),lastPre(tk.price)),dash:true,color:SLOT[1]},
        {name:'P×Q 지출(옛 계산)',dates:tk.labels,values:ix(pre(tk.spend_m),lastPre(tk.spend_m)),dash:true,color:SLOT[2]}];
      rangeButtons('ch-pxq',tk.labels,f=>lineChart('ch-pxq',sliceSeries(S,f),
        {labels:tk.labels.slice(f),unit:'',vline:{label:tk.labels[B],text:'계산 방식 변경'}}));
    } else {
      const S=[
        {name:'Q 처리량',dates:tk.labels,values:idx(tk.tokens_t)},
        {name:'P 단가',dates:tk.labels,values:idx(tk.price)},
        {name:'P×Q 지출',dates:tk.labels,values:idx(tk.spend_m)}];
      rangeButtons('ch-pxq',tk.labels,f=>lineChart('ch-pxq',sliceSeries(S,f),{labels:tk.labels.slice(f),unit:''}));
    }
  } else {
    document.getElementById('ch-pxq').innerHTML='<div class="empty">OpenRouter 수집 대기</div>';
  }
  const ct=DATA.demand.compute_task||{};
  if(ct.labels&&ct.labels.length){
    const idx=a=>{const b=a.find(v=>v!=null);return b?a.map(v=>v==null?null:+(v/b*100).toFixed(1)):a;};
    const L=ct.labels.length-1, mm=DATA.metrics||{};
    document.getElementById('ctNote').textContent=
      `최근 주(${ct.labels[L]}): 요청당 ${fmt(ct.tok_per_req[L],0)}토큰 · 요청 ${fmt(ct.requests_b[L])}B(10억 번)/주 · `+
      `최고 성능 모델 가격 100만 토큰당 $${fmt(ct.frontier_price[L],2)}(평균의 ${fmt(ct.tier_gap[L])}배) · 중국 모델 점유율 ${fmt(ct.cn_share[L])}% · `+
      `GPU 가동률 ${mm.gpu_util_pct!=null?fmt(mm.gpu_util_pct)+'%':'—'} — AI 작업 하나에 계산이 얼마나 드는지를 간접적으로 봅니다. `+
      `요청당 토큰은 작업 크기, 요청 수는 작업 수입니다. 토큰으로 잡히지 않는 계산은 GPU 가동률로만 알 수 있어 같이 봐야 합니다.`;
    recentTable('ch-ct',ct.labels,[
      {h:'요청당 토큰',vals:ct.tok_per_req,nd:0},
      {h:'요청 수<br>10억/주',vals:ct.requests_b,nd:2},
      {h:'프론티어 단가<br>$/100만 토큰',vals:ct.frontier_price,nd:2,dep:true},
      {h:'중국계<br>점유율 %',vals:ct.cn_share,nd:1,pp:true}],ct.method);
    const S=[
      {name:'요청당 토큰',dates:ct.labels,values:idx(ct.tok_per_req)},
      {name:'요청 수',dates:ct.labels,values:idx(ct.requests_b)},
      ...(()=>{const B=ct.break?ct.labels.indexOf(ct.break):-1;
        if(B<=0) return [{name:'프론티어 단가',dates:ct.labels,values:idx(ct.frontier_price)}];
        const f=ct.frontier_price, b0=f.find(v=>v!=null);
        // 옛 계산 구간은 기존 기준(첫 주=100), 새 계산 구간은 전환 주를 직전 옛 값 위치에서 시작하지 않고 따로 100 기준
        return [{name:'프론티어 단가(옛 계산)',dates:ct.labels,values:f.map((v,i)=>i<B&&v!=null?+(v/b0*100).toFixed(1):null),dash:true,color:SLOT[2]},
                {name:'프론티어 단가(새 계산, 전환 주=100)',dates:ct.labels,values:f.map((v,i)=>i>=B&&v!=null&&f[B]?+(v/f[B]*100).toFixed(1):null),color:SLOT[2]}];})(),
      {name:'중국계 점유율(%)',dates:ct.labels,values:ct.cn_share}];
    rangeButtons('ch-ct',ct.labels,f=>lineChart('ch-ct',sliceSeries(S,f),
      {labels:ct.labels.slice(f),unit:'',vline:ct.break?{label:ct.break,text:'가격 계산 방식 변경'}:null}));
  } else {
    document.getElementById('ch-ct').innerHTML='<div class="empty">OpenRouter 수집 대기</div>';
  }
  const cap=DATA.demand.capex_total||{};
  if(cap.labels&&cap.labels.length){
    const capSeries=[{name:'컨센서스'+(cap.vintage?` (${cap.vintage.slice(5)})`:''),dates:cap.labels,values:cap.values}];
    if(cap.prev_consensus&&cap.prev_consensus.some(v=>v!=null))
      capSeries.push({name:'직전 컨센서스'+(cap.prev_vintage?` (${cap.prev_vintage.slice(5)})`:''),dates:cap.labels,values:cap.prev_consensus});
    if(cap.actual&&cap.actual.some(v=>v!=null))
      capSeries.push({name:'실적·런레이트(SEC)',dates:cap.labels,values:cap.actual});
    lineChart('ch-capex',capSeries,{labels:cap.labels,unit:'B',h:190});
  } else {
    document.getElementById('ch-capex').innerHTML=
      '<div class="empty">manual_data.json 의 hyperscaler_capex_total_bil 에 연간 capex($B)를 입력하세요</div>';
  }
  const ccf=DATA.demand.capex_cf||{};
  if(ccf.labels&&ccf.labels.length){
    lineChart('ch-capexcf',[
      {name:'영업현금흐름',dates:ccf.labels,values:ccf.ocf},
      {name:'capex',dates:ccf.labels,values:ccf.capex},
      {name:'FCF',dates:ccf.labels,values:ccf.fcf,dash:true}],{labels:ccf.labels,unit:'B',h:170});
  } else {
    document.getElementById('ch-capexcf').style.display='none';
    document.getElementById('capexcf-note').style.display='none';
  }

  // ③ 레버리지
  const sp=DATA.leverage.spreads||{};
  lineChart('ch-spread',[
    sp.AA_OAS?{name:'AA OAS',dates:sp.AA_OAS.dates,values:sp.AA_OAS.values}:null,
    sp.BBB_OAS?{name:'BBB OAS',dates:sp.BBB_OAS.dates,values:sp.BBB_OAS.values}:null,
  ].filter(Boolean),{unit:'bp'});
  lineChart('ch-hy',
    sp.HY_OAS?[{name:'HY OAS',dates:sp.HY_OAS.dates,values:sp.HY_OAS.values}]:[],
    {unit:'bp',h:180});
  lineChart('ch-ccc',
    sp.CCC_OAS?[{name:'CCC OAS',dates:sp.CCC_OAS.dates,values:sp.CCC_OAS.values}]:[],
    {unit:'bp',h:180});
  const neo=DATA.leverage.neocloud_indexed||{};
  lineChart('ch-neo',Object.keys(neo).map(k=>({name:k,dates:neo[k].dates,values:neo[k].values})));
  const dd=DATA.leverage.drawdowns||{};
  hbarChart('ch-dd',Object.keys(dd).map(k=>({label:k,value:dd[k]})).sort((a,b)=>a.value-b.value));
  const bdc=DATA.leverage.private_credit_indexed||{};
  lineChart('ch-bdc',Object.keys(bdc).map(k=>({name:k,dates:bdc[k].dates,values:bdc[k].values})));
  const cwc=DATA.leverage.crwv_capex||{};
  if(cwc.labels&&cwc.labels.length){
    lineChart('ch-crwv',[{name:'CRWV capex',dates:cwc.labels,values:cwc.values}],{labels:cwc.labels,unit:'B',h:190});
  } else {
    document.getElementById('ch-crwv').innerHTML='<div class="empty">SEC 수집 대기</div>';
  }
  const cfn=DATA.leverage.crwv_fin||{};
  if(cfn.labels&&cfn.labels.length){
    lineChart('ch-crwvfin',[
      {name:'조정 영업이익',dates:cfn.labels,values:cfn.op},
      {name:'이자비용',dates:cfn.labels,values:cfn.interest},
      {name:'조정 영업이익−이자비용',dates:cfn.labels,values:cfn.spread,dash:true}],{labels:cfn.labels,unit:'B',h:190});
    lineChart('ch-crwvbl',[{name:'수주잔고',dates:cfn.labels,values:cfn.backlog}],{labels:cfn.labels,unit:'B',h:160});
    const lt=cfn.latest||{}, nt=document.getElementById('crwvFinNote');
    if(lt.quarter&&nt){
      const aop=lt.adj_op!=null?lt.adj_op:lt.op;
      nt.textContent=`최근 분기(${lt.quarter}, 회사 발표): 매출 $${fmt(lt.revenue,2)}B · 조정 영업이익 $${fmt(aop,2)}B`+
        (lt.adj_op!=null?`(회계 기준 $${fmt(lt.op,2)}B)`:'')+` · `+
        `순이자비용 $${fmt(lt.interest,2)}B(조정 영업이익의 ${fmt(lt.interest/aop,1)}배) · 수주잔고 $${fmt(lt.backlog)}B(1년 전보다 +${fmt(lt.backlog_yoy_pct,0)}%). `+
        `예상치는 Bloomberg ${cfn.vintage||''} 집계 — `+nt.textContent.trim().replace(/\s+/g,' ');
    }
  } else {
    ['ch-crwvfin','ch-crwvbl','crwvbl-head'].forEach(id=>document.getElementById(id).style.display='none');
  }
  const cds=DATA.leverage.cds||{}, cchg=cds.ytd_chg||{}, clvl=cds.level||{};
  const cprev=(cds.prev||{}).level||{}, hasPrev=Object.keys(cprev).length>0;
  // stale = 이번 스냅샷에 새 수치가 없어 직전 값을 둔 이름 → 변화(+0)로 보이지 않게 '직전 날짜 값'으로 표시
  const cstale=new Set(cds.stale||[]);
  if(Object.keys(clvl).length||Object.keys(cchg).length){
    document.getElementById('cdsNote').textContent=
      `${cds.date||''} 기준 · ${cds.source||''} — 회사가 부도날 경우에 대비한 보험료(5년 CDS, 1bp = 0.01%p)로, 높을수록 시장이 부도 위험을 크게 봅니다. `
      +`유료 데이터라 기사·증권사 자료에 나온 값을 직접 기록합니다. `
      +(hasPrev?`괄호는 직전 기록(${cds.prev.date||''}) 대비 변화(bp)입니다.`:'괄호는 연초 대비 변화(bp)입니다.');
    // 레벨 막대 + 괄호: 직전 스냅샷이 있으면 그 대비 변화(직전 레벨이 없던 이름은 '첫 기록'), 없으면 연초 대비.
    // 레벨이 없으면 연초 대비 변화 막대로 폴백.
    const sgn=v=>(v>=0?'+':'')+v;
    const items=Object.keys(clvl).length
      ?Object.keys(clvl).map(k=>({value:clvl[k], label:k+(cstale.has(k)
          ?` (${(cds.prev||{}).date||'직전'} 값)`
          :hasPrev
          ?(cprev[k]!=null?` (${sgn(clvl[k]-cprev[k])})`:' (첫 기록)')
          :(cchg[k]!=null?` (+${cchg[k]})`:''))}))
      :Object.keys(cchg).map(k=>({label:k,value:cchg[k]}));
    hbarChart('ch-cds',items.sort((a,b)=>b.value-a.value),'bp');
  } else {
    document.getElementById('ch-cds').innerHTML=
      '<div class="empty">manual_data.json 의 bigtech_cds_5y_bp 입력 대기</div>';
  }
  const rpo=DATA.leverage.orcl_rpo||{};
  if(rpo.labels&&rpo.labels.length){
    lineChart('ch-rpo',[{name:'ORCL RPO',dates:rpo.labels,values:rpo.values}],{labels:rpo.labels,unit:'B',h:180});
  } else {
    document.getElementById('ch-rpo').innerHTML='<div class="empty">SEC 수집 대기</div>';
  }

  // 경계 신호 표
  const rows=(DATA.alerts||[]).map(a=>
    `<tr><td>${a.pillar}</td><td style="text-align:left">${a.name}</td>
     <td>${a.known?a.value:'—'}</td><td>${a.threshold}</td>
     <td style="text-align:left">${a.known?badge(a.status):'<span class="status">입력 대기</span>'}</td></tr>`).join('');
  document.getElementById('alertTable').innerHTML=
    `<table><tr><th>축</th><th style="text-align:left">지표</th><th>현재</th><th>경계 기준</th><th style="text-align:left">상태</th></tr>${rows}</table>`;
}
/* 탭 전환(#scenario) — 숨겨진 상태로 그린 차트는 폭을 못 재므로 전환할 때마다 다시 그린다 */
function applyView(){
  const has=!!(DATA.scenario&&DATA.scenario.probs), scn=has&&location.hash==='#scenario';
  const root=document.querySelector('.viz-root');
  if(scn) root.dataset.view='scn'; else delete root.dataset.view;
  const a=document.getElementById('tab-main'), b=document.getElementById('tab-scn');
  if(!a||!b){ root.dataset.view='all'; return; }   // 탭 줄이 없는 사본: 한 화면에 모두
  if(!has){ b.style.display='none'; return; }
  a.classList.toggle('active',!scn); b.classList.toggle('active',scn);
  (scn?a:b).removeAttribute('aria-current'); (scn?b:a).setAttribute('aria-current','page');
}
applyView();
renderAll();
window.addEventListener('hashchange',()=>{applyView();renderAll();window.scrollTo(0,0);});
let rsz;window.addEventListener('resize',()=>{clearTimeout(rsz);rsz=setTimeout(renderAll,200);});
if(window.matchMedia) window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change',renderAll);
</script>
<script id="info-tips">
/* 제목 옆 ⓘ: 숨겨 둔 설명(.card .note · section>.desc)을 마우스를 올리면 잠깐, 누르면 고정해서 보여 준다.
   설명 문구는 다른 스크립트가 채우기도 하므로 열 때마다 새로 읽는다. */
(function(){
  var pop=null, owner=null, pinned=false;
  function close(){ if(pop){pop.remove();pop=null;} if(owner){owner.setAttribute('aria-expanded','false');} owner=null; pinned=false; }
  function open(btn){
    close();
    var html=btn._notes().map(function(n){return '<p>'+n.innerHTML+'</p>';}).join('');
    if(!html) return;
    pop=document.createElement('div'); pop.className='info-pop'; pop.setAttribute('role','tooltip');
    pop.innerHTML=html;
    var root=btn.closest('.viz-root')||document.body; root.appendChild(pop);
    var r=btn.getBoundingClientRect(), w=pop.offsetWidth;
    var left=Math.max(16, Math.min(r.left+window.scrollX-8, window.scrollX+document.documentElement.clientWidth-w-16));
    pop.style.left=left+'px'; pop.style.top=(r.bottom+window.scrollY+6)+'px';
    owner=btn; btn.setAttribute('aria-expanded','true');
  }
  function addBtn(head, getNotes){
    if(!getNotes().some(function(n){return n.textContent.trim();})) return;
    var b=document.createElement('button');
    b.type='button'; b.className='info-btn'; b.textContent='i';
    b.setAttribute('aria-label','설명 보기'); b.setAttribute('aria-expanded','false');
    b._notes=getNotes;
    b.addEventListener('mouseenter',function(){ if(!pinned) open(b); });
    b.addEventListener('mouseleave',function(){ if(!pinned && owner===b) close(); });
    b.addEventListener('click',function(e){
      e.stopPropagation();
      if(pinned && owner===b){ close(); return; }
      open(b); pinned=true;
    });
    head.appendChild(b);
  }
  document.querySelectorAll('.card').forEach(function(c){
    var h=c.querySelector('h3'); if(h) addBtn(h,function(){return [].slice.call(c.querySelectorAll('.note'));});
  });
  document.querySelectorAll('section>h2').forEach(function(h){
    var d=h.parentNode.querySelector(':scope>.desc'); if(d) addBtn(h,function(){return [d];});
  });
  document.addEventListener('click',function(e){ if(pop && !pop.contains(e.target)) close(); });
  document.addEventListener('keydown',function(e){ if(e.key==='Escape') close(); });
  window.addEventListener('resize',close);
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
