# -*- coding: utf-8 -*-
"""
KRX OpenAPI 일괄 시세로 '전 종목 일봉 이력'을 만든다 — 매일 RS 갱신(rs_daily.py)과 RS 의 ETF 칸용.

- 하루 한 번 호출로 그날 전 종목(유가증권 · 코스닥 · ETF) 종가·시총·거래대금·상장주식수를 받는다.
  종목마다 따로 받는 네이버 방식(약 14분)보다 훨씬 빠르고, 값도 KRX 정규장 기준이다
  (네이버 일봉은 2026-09 부터 NXT 통합 시세).
- 함정 방지: KRX 는 T일 시세를 그날 저녁~다음 영업일 아침에 올린다. 게시 전에 조회하면 빈 목록이 오는데,
  krx_api.fetch 는 어제 이전 날짜의 빈 목록도 '휴장'으로 영구 캐시한다. 그래서 여기서는
  최근 10일 안의 빈 캐시는 믿지 않고 다시 묻고, 빈 응답은 캐시하지 않는다(10일 넘은 빈 날만 휴장으로 저장).
- 원시가(수정주가 아님)다. 분할·병합·감자·무상증자·유상증자 권리락은 KRX 기준가로 보정한다(adjust_by_base):
  KRX 의 전일대비(CMPPREVDD_PRC)는 이벤트 날 조정된 기준가에 대해 계산되므로
  기준가 = 종가 − 전일대비, 조정 배수 = 기준가 ÷ 전날 종가. 평소엔 정확히 1 이다.
  (상장주식 수 방식은 권리락·주식 수 반영 지연을 놓쳐 1년 RS 가 크게 틀린 종목이 있었다 — 뉴로메카 −3% 를 −38% 로)
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os

import pandas as pd

import krx_api as K

RECENT_DAYS = 10


def _cache_path(svc: str, d: dt.date) -> str:
    return os.path.join(K.CACHE_DIR, svc, f"{d:%Y%m%d}.json.gz")


def day_rows(svc: str, d: dt.date) -> list[dict]:
    """한 날짜 전 종목 행. 주말·휴장·미게시는 []."""
    if d.weekday() >= 5:
        return []
    p = _cache_path(svc, d)
    recent = (dt.date.today() - d).days <= RECENT_DAYS
    old_json = p[:-3]
    for path, opener in ((p, lambda x: gzip.open(x, "rt", encoding="utf-8")), (old_json, lambda x: open(x, encoding="utf-8"))):
        if os.path.exists(path):
            with opener(path) as f:
                rows = json.load(f)
            if rows or not recent:
                return rows
    rows = K.fetch(svc, d, use_cache=False)
    if rows or not recent:
        if d < dt.date.today():
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with gzip.open(p, "wt", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
    return rows


def latest_day(lookback: int = 10) -> dt.date | None:
    """유가증권 · 코스닥 · ETF 가 모두 게시된 가장 최근 거래일."""
    d = dt.date.today()
    for _ in range(lookback):
        if d.weekday() < 5 and all(day_rows(s, d) for s in ("stock", "ksq", "etf")):
            return d
        d -= dt.timedelta(days=1)
    return None


def history(svcs: tuple[str, ...], end: dt.date, days: int = 420) -> pd.DataFrame:
    """end 까지 days 달력일 동안의 일봉 → DataFrame[date, code, name, market, close, mktcap, value, shares]."""
    out = []
    d = end - dt.timedelta(days=days)
    while d <= end:
        if d.weekday() < 5:
            for svc in svcs:
                for r in day_rows(svc, d):
                    c = K.num(r.get("TDD_CLSPRC"))
                    if not c:
                        continue
                    out.append((d, str(r.get("ISU_CD", "")).zfill(6), r.get("ISU_NM"),
                                {"stock": "KOSPI", "ksq": "KOSDAQ", "etf": "ETF"}[svc], c,
                                K.num(r.get("MKTCAP")), K.num(r.get("ACC_TRDVAL")), K.num(r.get("LIST_SHRS")),
                                K.num(r.get("CMPPREVDD_PRC"))))
        d += dt.timedelta(days=1)
    df = pd.DataFrame(out, columns=["date", "code", "name", "market", "close", "mktcap", "value", "shares", "chg"])
    df["date"] = pd.to_datetime(df["date"])
    return df


def adjust_by_base(h: pd.DataFrame):
    """KRX 기준가로 기업행사 날을 찾아 그 이전 가격을 소급 조정한다. (조정된 표, 이벤트 수)."""
    h = h.sort_values(["code", "date"]).copy()
    prev = h.groupby("code")["close"].shift(1)
    ratio = (h["close"] - h["chg"]) / prev
    ev = ratio.notna() & h["chg"].notna() & ((ratio - 1).abs() > 0.001)
    h["_f"] = ratio.where(ev, 1.0)
    h["_cum"] = h.iloc[::-1].groupby("code")["_f"].cumprod().iloc[::-1]
    h["_cum"] = h.groupby("code")["_cum"].shift(-1).fillna(1.0)       # 그 날 '이후' 이벤트 배수의 곱
    h["close"] = h["close"] * h["_cum"]
    return h.drop(columns=["_f", "_cum"]), int(ev.sum())
