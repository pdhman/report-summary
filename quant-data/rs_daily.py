# -*- coding: utf-8 -*-
"""
RS 스크리너 매일 갱신 — KRX 일괄 시세로 가격만 새로 받아 docs/rs_data.js 를 다시 만든다(2026-12-10~).

- 가격: KRX OpenAPI 유가증권·코스닥 일별매매정보(하루 2회 호출, 캐시) → 최근 420일 일봉 → 기간 수익률·RS·52주 고점·MA200.
  분할·병합·무상증자·권리락은 KRX 기준가(krx_daily.adjust_by_base)로 보정.
- 분류(섹터·업종·테마)는 주간 퀀트데이터 CSV(금요일 collect.py) 것을 그대로 쓴다 — 소속은 거의 안 바뀐다.
  주간 CSV 에 없는 신규 상장 종목은 분류 없이 종목 표에만 나온다.
- 시가총액·거래대금은 그날 KRX 값.
- 주간 CSV(수강생 배포용 퀀트데이터_latest.csv)는 건드리지 않는다. 합친 표는 cache/rs_daily/ 에만 남긴다.
- 주간 CSV 확정(finalize_weekly): 금요일 16:40 주간 수집은 그날 시세를 목록 스냅샷 종가로 '잠정' 계산한다
  (output/price_status.json 의 provisional). KRX 가 그날을 올리면 여기서 주간 CSV 의 가격 칸
  (주가·1일수익률·시총·거래대금·수익률·RS·52주·MA200·변동성 + PER·PBR 등 가격 기반 배수)을 확정치로 다시 쓴다.
- 이미 그 거래일을 KRX 로 만들었으면(cache/rs_daily/last_krx.txt) 아무것도 안 한다(종료 코드 0, '변경 없음').
  금요일 주간 실행(네이버 일봉)이 같은 날짜로 rs_data.js 를 만들어도, 그날 저녁 이 스크립트가 KRX 값으로 다시 만든다.

실행:  python rs_daily.py            (가장 최근 게시 거래일)
       python rs_daily.py --force    (같은 날짜여도 다시 만든다)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

import pandas as pd

import collect
import krx_daily as KD
import rs_build

BASE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(BASE, "cache", "rs_daily")


LAST = os.path.join(WORK, "last_krx.txt")


def current_asof() -> str | None:
    try:
        with open(LAST, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def finalize_weekly() -> None:
    """주간 CSV 의 잠정 하루를 KRX 확정치로 다시 쓴다(잠정이 없거나 KRX 미게시면 아무것도 안 함)."""
    try:
        with open(collect.PRICE_STATUS, encoding="utf-8") as f:
            st = json.load(f)
    except FileNotFoundError:
        return
    prov = st.get("provisional")
    if not prov:
        return
    d = dt.date.fromisoformat(prov)
    if not (KD.day_rows("stock", d) and KD.day_rows("ksq", d)):
        print(f"주간 CSV 잠정일 {prov}: KRX 아직 미게시 — 다음 실행에서 확정")
        return
    h = KD.history(("stock", "ksq"), d, collect.LOOKBACK_DAYS)
    h, _ = KD.adjust_by_base(h)
    mom = collect.momentum_factors(h[["date", "code", "close"]])
    mom["코드"] = mom["코드"].astype(str).str.zfill(6)
    mom = mom.set_index("코드")
    last = h[h["date"] == pd.Timestamp(d)].set_index("code")

    path = os.path.join(collect.OUT_DIR, "퀀트데이터_latest.csv")
    w = pd.read_csv(path, dtype={"코드": str}, encoding="utf-8-sig")
    w["코드"] = w["코드"].str.zfill(6)
    w = w.set_index("코드")
    ix = w.index.intersection(last.index)
    w.loc[ix, "주가"] = last.loc[ix, "close"]
    w.loc[ix, "1일수익률(%)"] = (last.loc[ix, "chg"] / (last.loc[ix, "close"] - last.loc[ix, "chg"]) * 100).round(2)
    w.loc[ix, "시가총액(억)"] = (last.loc[ix, "mktcap"] / 1e8).round(0)
    w.loc[ix, "거래대금(억)"] = (last.loc[ix, "value"] / 1e8).round(1)
    im = w.index.intersection(mom.index)
    for c in mom.columns:
        if c in w.columns or c in collect.FINAL_COLS:
            w.loc[im, c] = mom.loc[im, c]
    w = collect.derive_factors(w.reset_index())
    w = w.reindex(columns=collect.FINAL_COLS).sort_values("시가총액(억)", ascending=False)
    collect._write_csv(w, path)
    dated = os.path.join(collect.OUT_DIR, f"퀀트데이터_{d:%Y%m%d}.csv")
    if os.path.exists(dated):
        collect._write_csv(w, dated)
    collect.write_price_status(prov, None, f"krx (잠정 {prov} 확정)")
    print(f"주간 CSV 확정: {prov} 가격 칸을 KRX 정규장 종가로 다시 씀 ({len(ix)}종목)")


def main():
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    finalize_weekly()
    end = KD.latest_day()
    if end is None:
        print("KRX 최근 거래일 시세가 아직 없습니다 — 변경 없음")
        return
    if current_asof() == end.isoformat() and not a.force:
        print(f"이미 {end} 기준 RS 입니다 — 변경 없음")
        return

    h = KD.history(("stock", "ksq"), end, collect.LOOKBACK_DAYS)
    h, n_sh = KD.adjust_by_base(h)
    last = h[h["date"] == pd.Timestamp(end)]
    print(f"KRX 일봉: {h['code'].nunique()}종목 · {h['date'].nunique()}거래일 (기준 {end}) · 기준가로 보정한 기업행사 {n_sh}건")

    mom = collect.momentum_factors(h[["date", "code", "close"]])
    mom["코드"] = mom["코드"].astype(str).str.zfill(6)
    info = pd.DataFrame({"코드": last["code"].values, "회사명": last["name"].values, "시장": last["market"].values,
                         "주가": last["close"].values,          # 주가·1일수익률은 thesis-lab 이 읽는다(2026-12-16)
                         "1일수익률(%)": (last["chg"] / (last["close"] - last["chg"]) * 100).round(2).values,
                         "시가총액(억)": (last["mktcap"] / 1e8).round(0).values, "거래대금(억)": (last["value"] / 1e8).round(1).values})
    df = info.merge(mom, on="코드", how="left")

    weekly, wk_asof = rs_build.load_quant_csv(None)
    cls = weekly[["코드", *rs_build.CLASS_COLS]].drop_duplicates("코드")
    df = df.merge(cls, on="코드", how="left")
    print(f"분류: 주간 CSV({wk_asof}) 에서 {df['섹터'].notna().sum()}/{len(df)}종목")

    os.makedirs(WORK, exist_ok=True)
    path = os.path.join(WORK, f"rs_daily_{end:%Y%m%d}.csv")
    df.to_csv(path, index=False, encoding="utf-8-sig")
    for old in sorted(f for f in os.listdir(WORK) if f.startswith("rs_daily_"))[:-10]:     # 최근 10일치만 남긴다
        os.remove(os.path.join(WORK, old))
    rs_build.build(csv_path=path)
    with open(LAST, "w", encoding="utf-8") as f:
        f.write(end.isoformat())


if __name__ == "__main__":
    main()
