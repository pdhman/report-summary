# -*- coding: utf-8 -*-
"""
코스피/코스닥/선물 투자자별 매매동향(수급) 일일 수집기

  - 출처: 네이버 금융 투자자별 매매동향 (finance.naver.com/sise/investorDealTrendDay.naver)
          sosok=01 코스피 현물, 02 코스닥 현물, 03 선물(KOSPI200)
  - 지수: 네이버 모바일 API (m.stock.naver.com/api/index/{code}/price)
  - 단위: 순매수 금액, 억원
  - 저장: data/*.csv (마스터) -> 수급동향.xlsx + dashboard_data.js 재생성
  - 실행: python collect.py            # 증분 수집(최근 10거래일 갱신)
          python collect.py --backfill # 2026-01-02부터 전체 수집

주의: 수급동향.xlsx 와 dashboard_data.js 는 매 실행마다 CSV 마스터로부터
      전체 재생성되므로 직접 수정하면 안 된다.
"""
import io
import os
import sys
import time
import json
import logging
from datetime import datetime, date, timedelta

import requests
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
LOG_DIR = os.path.join(BASE, "logs")
XLSX_PATH = os.path.join(BASE, "수급동향.xlsx")
DASH_JS_PATH = os.path.join(BASE, "dashboard_data.js")

BACKFILL_START = date(2026, 1, 2)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
MAX_PAGES = 60          # 안전장치 (10거래일/페이지)
REQ_DELAY = 0.3

# (마켓키, sosok, 한글명, 지수코드)
MARKETS = [
    ("kospi",   "01", "코스피", "KOSPI"),
    ("kosdaq",  "02", "코스닥", "KOSDAQ"),
    ("futures", "03", "선물",   "KPI200"),
]

FLOW_COLS = [
    "individual", "foreign", "inst_total", "fin_invest", "insurance",
    "invest_trust", "bank", "other_fin", "pension", "other_corp",
]
FLOW_COLS_KR = [
    "개인", "외국인", "기관계", "금융투자", "보험",
    "투신(사모)", "은행", "기타금융", "연기금등", "기타법인",
]


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, f"collect_{datetime.now():%Y%m}.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def fetch(url, retries=3):
    last = None
    for i in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"요청 실패: {url} ({last})")


def parse_trend_page(html):
    """investorDealTrendDay 페이지 -> [(date, {flow_col: 억원}), ...]"""
    tables = pd.read_html(io.StringIO(html))
    if not tables:
        return []
    t = tables[0]
    t.columns = ["날짜"] + FLOW_COLS
    rows = []
    for _, row in t.iterrows():
        s = str(row["날짜"])
        if len(s) != 8 or s[2] != "." or s[5] != ".":
            continue
        try:
            d = datetime.strptime(s, "%y.%m.%d").date()
        except ValueError:
            continue
        vals = {}
        ok = True
        for c in FLOW_COLS:
            v = row[c]
            if pd.isna(v):
                ok = False
                break
            vals[c] = int(v)
        if ok:
            rows.append((d, vals))
    return rows


# ---------------------------------------------------------------- 한투 수급
# finance.naver 종료(2026-09-10) 대비: 코스피·코스닥 세부 수급은 한국투자증권
# 공식 API(시장별 투자자매매동향 일별, FHPTJ04040000)로 전환(2026-08-28).
# 네이버 값과 4거래일 전수 대조로 일치 확인(단위: 백만원 → /100 = 억원).
# 선물(sosok=03)은 이 TR 미지원이라 당분간 구형 페이지를 유지한다 — 종료 후
# 대체 소스(한투 선물옵션 TR 또는 KRX) 확정 필요.
_HANTU_ISCD = {"01": ("0001", "KSP"), "02": ("1001", "KSQ")}
# FLOW_COLS → 한투 응답 필드(*_ntby_tr_pbmn, 백만원). 튜플이면 합산 —
# 네이버 분류 기준: 투신 = 투신+사모, 기타금융 = 기타금융+종금
# (2026-08-18 코스피 값으로 잔차 0.2억 이내 정합 확인).
_HANTU_COLMAP = {
    "individual": ("prsn_ntby_tr_pbmn",), "foreign": ("frgn_ntby_tr_pbmn",),
    "inst_total": ("orgn_ntby_tr_pbmn",), "fin_invest": ("scrt_ntby_tr_pbmn",),
    "insurance": ("insu_ntby_tr_pbmn",),
    "invest_trust": ("ivtr_ntby_tr_pbmn", "pe_fund_ntby_tr_pbmn"),
    "bank": ("bank_ntby_tr_pbmn",),
    "other_fin": ("etc_orgt_ntby_tr_pbmn", "mrbn_ntby_tr_pbmn"),
    "pension": ("fund_ntby_tr_pbmn",), "other_corp": ("etc_corp_ntby_tr_pbmn",),
}
_hantu_token_cache = {}


def _hantu_cfg():
    import yaml
    root = os.path.dirname(BASE)
    cfg = yaml.safe_load(open(os.path.join(root, "config.yaml"), encoding="utf-8"))
    return cfg["hantu"]


def _hantu_token(cfg):
    """접근토큰 — 파일 캐시(23시간). 한투는 1분당 발급 횟수 제한이 있다."""
    import requests as rq
    cache = os.path.join(BASE, "data", ".hantu_token.json")
    try:
        c = json.load(open(cache, encoding="utf-8"))
        if time.time() - c["ts"] < 23 * 3600:
            return c["token"]
    except Exception:
        pass
    res = rq.post("https://openapi.koreainvestment.com:9443/oauth2/tokenP",
                  json={"grant_type": "client_credentials",
                        "appkey": cfg["api_key"], "appsecret": cfg["secret_key"]},
                  timeout=15).json()
    tok = res["access_token"]
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    json.dump({"token": tok, "ts": time.time()}, open(cache, "w", encoding="utf-8"))
    return tok


def fetch_flows_hantu(sosok, start_date, label):
    """한투 TR 로 start_date~오늘 구간 수급 수집. 실패 시 예외(호출부 폴백)."""
    import requests as rq
    cfg = _hantu_cfg()
    tok = _hantu_token(cfg)
    iscd, tag = _HANTU_ISCD[sosok]
    h = {"authorization": f"Bearer {tok}", "appkey": cfg["api_key"],
         "appsecret": cfg["secret_key"], "tr_id": "FHPTJ04040000", "custtype": "P"}
    # DATE_1 이 '기준일'이고 응답은 그날(포함)부터 과거로 최대 300행 —
    # 기간 파라미터처럼 보이지만 시작일을 넣으면 옛 데이터만 온다(실측).
    today_str = datetime.now().strftime("%Y%m%d")
    params = {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": iscd,
              "FID_INPUT_DATE_1": today_str, "FID_INPUT_DATE_2": today_str,
              "FID_INPUT_ISCD_1": tag, "FID_INPUT_ISCD_2": iscd,
              "FID_COND_SCR_DIV_CODE": "16449"}
    r = rq.get("https://openapi.koreainvestment.com:9443"
               "/uapi/domestic-stock/v1/quotations/inquire-investor-daily-by-market",
               headers=h, params=params, timeout=20)
    d = r.json()
    if d.get("rt_cd") != "0":
        raise RuntimeError(f"한투 수급 조회 실패: {d.get('msg1')}")
    out = {}
    for row in d.get("output") or []:
        try:
            dt_ = datetime.strptime(row["stck_bsop_date"], "%Y%m%d").date()
        except (KeyError, ValueError):
            continue
        if dt_ < start_date:
            continue
        vals, ok = {}, True
        for col, fields in _HANTU_COLMAP.items():
            try:
                vals[col] = int(round(sum(float(row[f]) for f in fields) / 100.0))  # 백만원 → 억원
            except (KeyError, TypeError, ValueError):
                ok = False
                break
        if ok:
            out[dt_] = vals
    logging.info("%s 수급 %d일 수집 — 한투 API (%s ~)", label, len(out), start_date)
    return out


# 선물(KOSPI200) 수급: 한투 '시장별 투자자매매동향(시세)' TR FHPTJ04030000,
# FID_INPUT_ISCD=K2I(선물·옵션) / FID_INPUT_ISCD_2=F001(선물). 2026-09-18 finance.naver
# 구형 페이지가 410 으로 종료되어 전환. 단위는 **계약** — 기존 네이버 선물 값도 계약이었다
# (9/18 외국인 5,642계약 = 1.53조원; 과거 |값| 중앙값 2,558·최대 14,821 은 계약 분포와 일치).
# 이 TR 은 '당일 누적'만 준다(날짜 파라미터 없음) → 장 마감 뒤 실행 시 오늘 한 줄만 추가하고,
# 수집을 놓친 날은 사후 보충이 안 된다.
_FUT_COLMAP = {
    "individual": ("prsn",), "foreign": ("frgn",), "inst_total": ("orgn",),
    "fin_invest": ("scrt",), "insurance": ("insu",), "invest_trust": ("ivtr", "pe_fund"),
    "bank": ("bank",), "other_fin": ("etc_orgt", "mrbn"), "pension": ("fund",),
    "other_corp": ("etc_corp",),
}


def fetch_flows_hantu_futures(start_date, label, trading_today=None):
    import requests as rq
    now = datetime.now()
    if now.weekday() >= 5 or (now.hour, now.minute) < (15, 45):
        logging.info("%s: 당일 누적 TR 이라 장 마감(15:45) 전·주말엔 수집하지 않음", label)
        return {}
    # 평일 휴장일(명절·성탄 등)엔 이 TR 이 직전 거래일 값을 그대로 돌려줘 오늘 날짜로
    # 잘못 찍힌다(2026-09-25 추석에 9/23 값으로 보이는 행이 기록됨). 코스피 현물에
    # 오늘 거래일 행이 있을 때만 기록한다.
    if trading_today is False:
        logging.info("%s: 오늘은 현물 거래일 행이 없어(휴장일) 선물 수급을 기록하지 않음", label)
        return {}
    cfg = _hantu_cfg()
    tok = _hantu_token(cfg)
    h = {"authorization": f"Bearer {tok}", "appkey": cfg["api_key"],
         "appsecret": cfg["secret_key"], "tr_id": "FHPTJ04030000", "custtype": "P"}
    d = rq.get("https://openapi.koreainvestment.com:9443"
               "/uapi/domestic-stock/v1/quotations/inquire-investor-time-by-market",
               headers=h, params={"FID_INPUT_ISCD": "K2I", "FID_INPUT_ISCD_2": "F001"},
               timeout=20).json()
    if d.get("rt_cd") != "0":
        raise RuntimeError(f"한투 선물 수급 조회 실패: {d.get('msg1')}")
    out = d.get("output") or []
    row = out[0] if isinstance(out, list) and out else out
    if not row:
        raise RuntimeError("한투 선물 수급 응답이 비어 있음")

    def qty(prefix):
        for suf in ("_ntby_qty", "_ntby_vol"):
            v = row.get(prefix + suf)
            if v not in (None, ""):
                return int(float(v))
        return 0

    vals = {col: sum(qty(p) for p in prefixes) for col, prefixes in _FUT_COLMAP.items()}
    if all(v == 0 for v in vals.values()):
        raise RuntimeError("한투 선물 수급 값이 전부 0 (휴장일 또는 미집계)")
    today = now.date()
    logging.info("%s 수급 1일 수집 — 한투 API 당일 누적(계약) %s 외국인 %+d",
                 label, today, vals["foreign"])
    return {today: vals} if today >= start_date else {}


def fetch_flows(sosok, start_date, label, trading_today=None):
    """start_date까지 수급 수집 — 코스피/코스닥·선물은 한투 API, 실패 시 구형 페이지."""
    if sosok in _HANTU_ISCD:
        try:
            return fetch_flows_hantu(sosok, start_date, label)
        except Exception as e:
            logging.warning("%s 한투 수급 실패(%s) — 구형 페이지 폴백", label, e)
    if sosok == "03":
        return fetch_flows_hantu_futures(start_date, label, trading_today)
    bizdate = datetime.now().strftime("%Y%m%d")
    out = {}
    for page in range(1, MAX_PAGES + 1):
        url = (
            "https://finance.naver.com/sise/investorDealTrendDay.naver"
            f"?bizdate={bizdate}&sosok={sosok}&page={page}"
        )
        r = fetch(url)
        if "charset" not in (r.headers.get("Content-Type") or "").lower():
            r.encoding = "euc-kr"   # 서버가 charset 미제공 시만 (네이버가 UTF-8 전환 중, 2026-08-26)
        rows = parse_trend_page(r.text)
        if not rows:
            break
        for d, vals in rows:
            if d >= start_date:
                out[d] = vals
        if min(d for d, _ in rows) < start_date:
            break
        time.sleep(REQ_DELAY)
    logging.info("%s 수급 %d일 수집 (%s ~)", label, len(out), start_date)
    return out


_KRX_INDEX_NAME = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KPI200": "코스피 200"}


def fetch_index(code, start_date):
    """지수 일별 종가/등락률 수집 -> {date: (close, change_pct)}

    네이버 모바일 API 가 실패하면 KRX Open API(quant-data/krx_api.py)로 최근 30일을
    보충한다. 코스닥은 KOSDAQ 시리즈 서비스 승인 전까지 폴백 불가(기존값 유지).
    """
    try:
        return _fetch_index_naver(code, start_date)
    except Exception as e:  # noqa: BLE001
        logging.warning("%s 네이버 지수 실패 → KRX 폴백: %s", code, e)
        sys.path.insert(0, os.path.join(os.path.dirname(BASE), "quant-data"))
        import krx_api
        since = max(start_date, date.today() - timedelta(days=30))
        out = krx_api.index_series(_KRX_INDEX_NAME[code], since)
        if not out:
            raise RuntimeError(f"{code} KRX 폴백도 값 없음") from e
        logging.info("%s KRX 폴백 %d일 수집 (최근 %s)", code, len(out), max(out))
        return out


def _fetch_index_naver(code, start_date):
    out = {}
    for page in range(1, MAX_PAGES + 1):
        url = f"https://m.stock.naver.com/api/index/{code}/price?pageSize=60&page={page}"
        items = fetch(url).json()
        if not items:
            break
        oldest = None
        for it in items:
            d = datetime.strptime(it["localTradedAt"], "%Y-%m-%d").date()
            oldest = d if oldest is None or d < oldest else oldest
            if d >= start_date:
                close = float(it["closePrice"].replace(",", ""))
                pct = float(it["fluctuationsRatio"].replace(",", ""))
                out[d] = (close, pct)
        if oldest is not None and oldest < start_date:
            break
        time.sleep(REQ_DELAY)
    if not out:
        raise RuntimeError(f"{code} 네이버 지수 응답이 비어 있음")
    logging.info("%s 지수 %d일 수집", code, len(out))
    return out


def load_csv(path):
    if os.path.exists(path):
        df = pd.read_csv(path, encoding="utf-8-sig", parse_dates=["date"])
        df["date"] = df["date"].dt.date
        return df
    return pd.DataFrame()


def upsert(old, new_rows, columns):
    """new_rows: {date: dict|tuple} — 같은 날짜는 새 값으로 교체."""
    recs = []
    for d, v in new_rows.items():
        rec = {"date": d}
        if isinstance(v, dict):
            rec.update(v)
        else:
            rec.update(dict(zip(columns, v)))
        recs.append(rec)
    new_df = pd.DataFrame(recs)
    if not old.empty:
        old = old[~old["date"].isin(new_df["date"])]
        new_df = pd.concat([old, new_df], ignore_index=True)
    new_df = new_df.sort_values("date").reset_index(drop=True)
    return new_df


def build_excel(flow_dfs, index_dfs):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)

    f_base = Font(name="맑은 고딕", size=10)
    f_head = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
    fill_head = PatternFill("solid", fgColor="2F5597")
    thin = Side(style="thin", color="D9D9D9")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center")

    fmt_flow = "[Red]#,##0;[Blue]-#,##0;0"
    fmt_cum = "#,##0;-#,##0;0"
    fmt_idx = "#,##0.00"
    fmt_pct = "+0.00;-0.00;0.00"

    for mkey, _, mname, icode in MARKETS:
        df = flow_dfs[mkey].copy()
        idx = index_dfs[mkey]
        if not idx.empty:
            df = df.merge(idx, on="date", how="left")
        else:
            df["close"] = None
            df["change_pct"] = None
        # 연초 누적(YTD): 해가 바뀌면 0 부터 다시 쌓는다(2026-12-21, 전체 합산 버그 수정).
        yr = pd.to_datetime(df["date"]).dt.year
        for c in ["individual", "foreign", "inst_total"]:
            df[f"cum_{c}"] = df.groupby(yr)[c].cumsum()

        idx_name = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KPI200": "K200"}[icode]
        headers = (
            ["날짜"] + FLOW_COLS_KR
            + ["개인 누적", "외국인 누적", "기관 누적",
               f"{idx_name} 종가", "등락률(%)"]
        )
        cols = (
            ["date"] + FLOW_COLS
            + ["cum_individual", "cum_foreign", "cum_inst_total", "close", "change_pct"]
        )

        ws = wb.create_sheet(mname)
        for j, h in enumerate(headers, start=1):
            c = ws.cell(row=1, column=j, value=h)
            c.font = f_head
            c.fill = fill_head
            c.alignment = center
            c.border = border
        for i, (_, row) in enumerate(df.iterrows(), start=2):
            for j, col in enumerate(cols, start=1):
                v = row[col]
                if col == "date":
                    c = ws.cell(row=i, column=j, value=row["date"].strftime("%Y-%m-%d"))
                    c.alignment = center
                elif pd.isna(v):
                    c = ws.cell(row=i, column=j, value=None)
                else:
                    c = ws.cell(row=i, column=j, value=float(v) if col in ("close", "change_pct") else int(v))
                    if col in FLOW_COLS:
                        c.number_format = fmt_flow
                    elif col.startswith("cum_"):
                        c.number_format = fmt_cum
                    elif col == "close":
                        c.number_format = fmt_idx
                    else:
                        c.number_format = fmt_pct
                c.font = f_base
                c.border = border
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(df) + 1}"
        ws.column_dimensions["A"].width = 11
        for j in range(2, len(headers) + 1):
            ws.column_dimensions[get_column_letter(j)].width = 10.5

    # 안내 시트
    ws = wb.create_sheet("안내", 0)
    info = [
        ("파일 설명", "코스피/코스닥 현물, 선물(KOSPI200) 투자자별 순매수 동향 일일 트래킹"),
        ("단위", "순매수 금액, 억원 (지수 종가 제외)"),
        ("출처", "네이버 금융 투자자별 매매동향 (finance.naver.com)"),
        ("수집 시작일", BACKFILL_START.strftime("%Y-%m-%d")),
        ("누적 컬럼", "그해 첫 거래일부터의 연초 누적 순매수 (YTD, 해마다 0 부터 다시)"),
        ("마지막 갱신", datetime.now().strftime("%Y-%m-%d %H:%M")),
        ("주의", "이 파일은 collect.py 가 매일 자동 재생성 — 직접 편집 금지"),
        ("색상", "빨강 = 순매수(+), 파랑 = 순매도(-)"),
    ]
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 70
    for i, (k, v) in enumerate(info, start=2):
        a = ws.cell(row=i, column=1, value=k)
        b = ws.cell(row=i, column=2, value=v)
        a.font = Font(name="맑은 고딕", size=10, bold=True)
        b.font = f_base

    wb.save(XLSX_PATH)
    logging.info("엑셀 저장: %s", XLSX_PATH)


def build_dashboard_data(flow_dfs, index_dfs):
    payload = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "unit": "억원",
        "markets": {},
    }
    for mkey, _, mname, icode in MARKETS:
        df = flow_dfs[mkey].copy()
        idx = index_dfs[mkey]
        if not idx.empty:
            df = df.merge(idx, on="date", how="left")
        else:
            df["close"] = None
        m = {
            "name": mname,
            "indexName": {"KOSPI": "코스피", "KOSDAQ": "코스닥", "KPI200": "KOSPI200"}[icode],
            "dates": [d.strftime("%Y-%m-%d") for d in df["date"]],
            "close": [None if pd.isna(v) else round(float(v), 2) for v in df["close"]],
        }
        for c in FLOW_COLS:
            m[c] = [int(v) for v in df[c]]
        payload["markets"][mkey] = m
    js = "window.FLOW_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n"
    with open(DASH_JS_PATH, "w", encoding="utf-8") as f:
        f.write(js)
    logging.info("대시보드 데이터 저장: %s", DASH_JS_PATH)


def main():
    setup_logging()
    backfill = "--backfill" in sys.argv
    expect_today = "--expect-today" in sys.argv   # run_flows.ps1 이 '오늘은 거래일·장 마감 뒤'로 확인했을 때 붙인다
    today = date.today()
    os.makedirs(DATA_DIR, exist_ok=True)

    flow_dfs, index_dfs = {}, {}
    for mkey, sosok, mname, icode in MARKETS:
        csv_path = os.path.join(DATA_DIR, f"{mkey}.csv")
        old = load_csv(csv_path)
        if backfill or old.empty:
            start = BACKFILL_START
        else:
            start = max(old["date"]) - timedelta(days=14)  # 최근 잠정치 갱신
        trading_today = None
        if mkey == "futures" and "kospi" in flow_dfs and not flow_dfs["kospi"].empty:
            # 현물 수급에 오늘 행이 없어도 지수에 오늘 행이 있으면 거래일이다. 2026-12-22: 한투 키 만료로
            # 현물 수급이 실패한 날 '휴장일'로 잘못 보고 선물까지 건너뛰었다(선물은 당일에만 받을 수 있다).
            trading_today = (today in set(flow_dfs["kospi"]["date"]) or expect_today
                             or ("kospi" in index_dfs and today in set(index_dfs["kospi"]["date"])))
        try:
            new_rows = fetch_flows(sosok, start, mname, trading_today)
        except Exception as e:  # noqa: BLE001
            # 2026-09-18: finance.naver 구형 선물 수급 페이지가 410(Gone)으로 종료되며
            # 예외 하나에 코스피·코스닥까지 저장되지 않았다. 한 시장이 실패해도
            # 기존 값을 유지하고 나머지는 계속 진행한다.
            logging.warning("%s 수급 수집 실패(기존 값 유지): %s", mname, e)
            new_rows = {}
        df = upsert(old, new_rows, FLOW_COLS) if new_rows else old
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        flow_dfs[mkey] = df

        icsv = os.path.join(DATA_DIR, f"index_{mkey}.csv")
        iold = load_csv(icsv)
        istart = BACKFILL_START if (backfill or iold.empty) else max(iold["date"]) - timedelta(days=14)
        try:
            idx_rows = fetch_index(icode, istart)
            idf = upsert(iold, idx_rows, ["close", "change_pct"])
            idf.to_csv(icsv, index=False, encoding="utf-8-sig")
        except Exception as e:  # noqa: BLE001
            logging.warning("%s 지수 수집 실패(수급만 저장): %s", icode, e)
            idf = iold
        index_dfs[mkey] = idf

    build_excel(flow_dfs, index_dfs)
    build_dashboard_data(flow_dfs, index_dfs)

    last = max(flow_dfs["kospi"]["date"])
    logging.info("완료 — 최신 거래일 %s, 코스피 %d일 / 코스닥 %d일 / 선물 %d일",
                 last, len(flow_dfs["kospi"]), len(flow_dfs["kosdaq"]), len(flow_dfs["futures"]))

    # 거래일 장 마감 뒤인데 오늘 수급 행이 없으면 실패로 끝낸다(종료 코드 3). 2026-12-22: 한투 키 만료로
    # 지수만 받고 수급은 전날 값 그대로였는데 '성공'으로 끝나 그대로 게시됐다. 저장·화면 재생성은 위에서
    # 이미 했으므로 받은 것(지수 등)은 남는다. 수동으로 장중·휴일에 돌릴 때는 해당 없음.
    now = datetime.now()
    after_close = now.weekday() < 5 and (now.hour, now.minute) >= (15, 30)
    trading = expect_today or (after_close and today in set(index_dfs["kospi"]["date"]))
    if trading:
        need = ["kospi", "kosdaq"] + (["futures"] if (now.hour, now.minute) >= (15, 45) else [])
        names = {mkey: mname for mkey, _, mname, _ in MARKETS}
        missing = [names[k] for k in need if today not in set(flow_dfs[k]["date"])]
        if missing:
            logging.error("오늘(%s) 수급 누락: %s — 거래일인데 당일 행이 없음(한투 접속 키·응답 확인)",
                          today, ", ".join(missing))
            sys.exit(3)


if __name__ == "__main__":
    main()
