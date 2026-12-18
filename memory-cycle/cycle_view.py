# -*- coding: utf-8 -*-
"""메모리 사이클 대시보드 — '현재 결론'(판정 표·항목별 해설·수급 지표) 렌더러.

표준 라이브러리만 쓴다(pandas·matplotlib 불필요). 그래서 두 곳에서 같이 쓴다.
  - cycle_model.py : PC 전체 빌드(차트 포함) — 이 모듈로 결론 부분을 그린다
  - update_view.py : 경량 갱신 — docs/memory.html 의 결론 구역만 다시 그린다.
                     입력 데이터가 없는 클라우드 세션·GitHub Actions 에서도 동작.

결론 구역은 페이지 안에 <!--cv:키--> … <!--/cv:키--> 로 표시해 두고(mark),
경량 갱신은 그 사이만 바꾼다(splice). 키: now·notes·hbm(탭 패널), asof(머리말 기준일).
"""
from __future__ import annotations

import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
VIEW_JSON = os.path.join(BASE, "data", "cycle_view_manual.json")

# 공개판(docs/memory.html)에서 지우는 내부 경로·작업 메모 문구
PUBLIC_REPLACE = (
    (" 새 집계는 data/revenue_consensus_manual.json 에 추가.", ""),
    ("(data/cycle_view_manual.json)", ""),
    ("요약(사용자 제공)", "요약"),
    ("data/asp_manual.json 에 기록하면 표시", "기록 대기"),
)
PANEL_KEYS = (("now", "verdict"), ("notes", "notes"), ("hbm", "gap"))

# 카드 길이 규칙 — 카드는 '지금 판단과 그 이유'만, 이력은 '최근 반영한 신호'가 맡는다.
NOTE_MAX = 3          # 보이는 핵심 줄 수(초과는 오류 → more 로 옮길 것)
NOTE_LINE_MAX = 150   # 보이는 한 줄 길이(초과는 경고)
MORE_MAX = 6          # 접는 근거 줄 수(초과는 경고 — 오래된 근거는 지우거나 합칠 것)
UPD_SHOW = 6          # 신호 로그에서 펼쳐 보이는 최근 건수(나머지는 접기)


def apply_public(html):
    for a_, b_ in PUBLIC_REPLACE:
        html = html.replace(a_, b_)
    return html


def mark(key, html):
    return f"<!--cv:{key}-->{html}<!--/cv:{key}-->"


def splice(page, key, html):
    """page 의 <!--cv:key-->…<!--/cv:key--> 사이를 html 로 교체. 표시가 없으면 None."""
    pat = re.compile(r"(<!--cv:%s-->).*?(<!--/cv:%s-->)" % (key, key), re.S)
    if not pat.search(page):
        return None
    return pat.sub(lambda m: m.group(1) + html + m.group(2), page, count=1)


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------- 현재 결론(수동)
# 상태색은 판정 전용(시리즈 색과 분리) — 항상 점 + 글자 라벨을 같이 쓴다.
CV_COLOR = {"g": "#0ca30c", "y": "#fab219", "o": "#ec835a", "r": "#d03b3b"}
CV_NAME = {"g": "강세", "y": "중립", "o": "약세 조짐", "r": "경고"}


def load_cycle_view(path=None):
    """'현재 결론' 수동 기록(data/cycle_view_manual.json). 없으면 None."""
    path = path or VIEW_JSON
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _cv_dots(spec):
    """'gg' → 녹색 점 2개, 'y/o' → 노랑 / 주황(범위)."""
    out = []
    for part in str(spec).split("/"):
        out.append("".join(
            f'<span class="dot" style="background:{CV_COLOR[c]}" title="{CV_NAME[c]}"></span>'
            for c in part if c in CV_COLOR))
    return '<span class="sep">/</span>'.join(out)


def render_cycle_view(cv):
    rows = "".join(
        f"<tr class='{'b' if r.get('bold') else ''}'><td>{esc(r['area'])}</td>"
        f"<td><span class='dots'>{_cv_dots(r['dots'])}</span>{esc(r.get('label', ''))}</td>"
        f"<td>{esc(r.get('direction', ''))}</td></tr>"
        for r in cv["rows"])
    wc = cv.get("wafer_calc")

    def _note(r):
        # note = 보이는 핵심(최대 NOTE_MAX 줄), more = '근거 더 보기'로 접는 세부 근거.
        # what = 그 영역이 무엇인지 한 줄 풀이.
        n = r["note"]
        body = ("<ul>" + "".join(f"<li>{esc(x)}</li>" for x in n) + "</ul>"
                if isinstance(n, list) else f"<p>{esc(n)}</p>")
        if wc and r.get("area") == wc.get("attach_to"):
            body += render_wafer_calc(wc)  # 범용 D램 카드: HBM 웨이퍼 배율 계산기
        more = r.get("more") or []
        if more:
            body += (f"<details class='cvmore'><summary>근거 더 보기 ({len(more)})</summary><ul>"
                     + "".join(f"<li>{esc(x)}</li>" for x in more) + "</ul></details>")
        what = f"<div class='cvw'>{esc(r['what'])}</div>" if r.get("what") else ""
        return (f"<div class='cvn'><div class='cvh'><span class='dots'>{_cv_dots(r['dots'])}</span>"
                f"<b>{esc(r['area'])}</b> <span class='mut'>{esc(r.get('label', ''))}</span></div>"
                f"{what}{body}</div>")
    notes = "".join(_note(r) for r in cv["rows"] if r.get("note"))

    gap_html = ""
    g = cv.get("hbm_gap")
    pw = cv.get("peak_warning") or {}
    items = pw.get("items", [])
    n_met = sum(1 for i in items if i.get("met"))
    # watch = 충족은 아니지만 첫 신호가 나온 조건('경계'). 충족 개수에는 세지 않는다.
    n_watch = sum(1 for i in items if i.get("watch") and not i.get("met"))
    pw_lv = "r" if n_met >= 3 else ("y" if n_met == 2 else ("g/y" if n_watch else "g"))
    watch_txt = f" <span class='mut' style='white-space:nowrap'>(경계 {n_watch})</span>" if n_watch else ""
    if g:
        gap_html = f"""
<h3>HBM — 수요와 공급, 어느 쪽이 더 빨리 느는가</h3>
<div class="cvgap">
  <div><span class="k">수요 증가</span><b>{esc(g['demand']['arrow'])}</b> {esc(g['demand']['text'])}</div>
  <div><span class="k">공급 증가</span><b>{esc(g['supply']['arrow'])}</b> {esc(g['supply']['text'])}</div>
  <div><span class="k">Gap</span><b>{esc(g['gap'])}</b></div>
  <div><span class="k">공급/수요 비율</span>{esc(g['coverage'])}</div>
  <div><span class="k">Peak Warning</span><span class="dots">{_cv_dots(pw_lv)}</span><b style="white-space:nowrap">{n_met} / {len(items)}</b>{watch_txt}
    <span class="mut">{esc(pw.get('rule', ''))}</span></div>
</div>"""
    if items:
        met_y, met_n = "<b>✓ 충족</b>", "<span class='mut'>✕ 아님</span>"
        met_w = f"<span class='dots'>{_cv_dots('y')}</span>경계"
        gap_html += ("<h3>HBM 정점(Peak) 경고 조건</h3>"
                     "<table class='cvpw'><tr><th>Peak 조건</th><th>현재</th><th>충족</th></tr>"
                     + "".join(
                         f"<tr><td>{'①②③④⑤⑥⑦⑧'[k]} {esc(i['cond'])}</td><td>{esc(i.get('now', ''))}</td>"
                         f"<td>{met_y if i.get('met') else met_w if i.get('watch') else met_n}</td></tr>"
                         for k, i in enumerate(items))
                     + "</table>")
        if n_watch:
            gap_html += ("<p class='note'>'경계' = 아직 충족은 아니지만 첫 신호가 나온 조건. "
                         "충족 개수에는 세지 않는다.</p>")

    # 리드타임(주문→납품 대기 기간) — 기록을 쌓아 '길어짐/짧아짐' 방향까지 본다.
    # 계약 가격보다 먼저 움직이므로 수급이 조이는지 풀리는지를 빨리 보여준다.
    lt = cv.get("lead_times") or {}
    lt_items = [i for i in lt.get("items", []) if i.get("history")]
    if lt_items:
        lt_rows = ""
        for it in lt_items:
            h = sorted(it["history"], key=lambda x: x["date"])
            cur, prev = h[-1], (h[-2] if len(h) > 1 else None)
            norm = it.get("normal")
            ratio = f"{cur['weeks'] / norm:.1f}배" if norm else "—"
            if prev is None:
                lv, way = ("g" if norm and cur["weeks"] >= norm * 1.5 else "y"), "첫 기록"
                prev_txt = "<span class='mut'>—</span>"
            else:
                d = cur["weeks"] - prev["weeks"]
                lv, way = (("g", "▲ 길어짐 (부족 심화)") if d > 0 else
                           ("o", "▼ 짧아짐 (공급이 따라잡는 중)") if d < 0 else
                           ("g" if norm and cur["weeks"] >= norm * 1.5 else "y", "— 유지"))
                prev_txt = f"{prev['weeks']}주 <span class='mut'>({prev['date']})</span>"
            lt_rows += (f"<tr><td>{esc(it['item'])}</td>"
                        f"<td><b>{cur['weeks']}주</b> <span class='mut'>({cur['date']})</span></td>"
                        f"<td>{esc(str(norm) + '주') if norm else '—'}</td><td>{ratio}</td>"
                        f"<td>{prev_txt}</td>"
                        f"<td><span class='dots'>{_cv_dots(lv)}</span>{way}</td></tr>")
        gap_html += ("<h3>주문 대기 기간 (리드타임)</h3>"
                     "<table class='cvpw'><tr><th>품목</th><th>최신</th><th>평상시</th>"
                     "<th>평상시 대비</th><th>직전 기록</th><th>방향</th></tr>"
                     + lt_rows + "</table>")
        if lt.get("note"):
            gap_html += f"<p class='note'>{esc(lt['note'])}</p>"

    def _upd(u):
        return (f"<li><span class='dots'>{_cv_dots(u.get('level', 'y'))}</span>"
                f"<span class='mut'>{esc(u['date'])}</span> <b>{esc(u['title'])}</b><br>{esc(u['impact'])}</li>")
    ups = cv.get("updates", [])
    upd = "".join(_upd(u) for u in ups[:UPD_SHOW])
    old = ups[UPD_SHOW:]
    upd_old = (f"<details class='cvold'><summary>지난 신호 전체 보기 ({len(old)}건)</summary>"
               f"<ul class='cvu'>{''.join(_upd(u) for u in old)}</ul></details>") if old else ""
    upd_html = f"<h3>최근 반영한 신호</h3><ul class='cvu'>{upd}</ul>{upd_old}" if upd else ""

    legend = " · ".join(
        f'<span class="dots"><span class="dot" style="background:{CV_COLOR[c]}"></span></span>{CV_NAME[c]}'
        for c in "gyor")
    asof = f"<span class='mut'>— {esc(cv.get('as_of', ''))} 기준</span>"
    src = (f"<p class='note'>출처: {esc(cv.get('source', ''))}. 수동 요약"
           "(data/cycle_view_manual.json) — 나침반·국면·백테스트 탭의 자동 산출과는 별개의 정성 판단이다.</p>")
    more = ("<p class='note'>각 판단의 근거는 <a href='#notes'>항목별 해설</a>, "
            "정점 경고 조건·리드타임은 <a href='#hbm'>수급 지표</a> 탭에서 본다.</p>")
    return {
        "verdict": f"""<section class="cv">
<h2>현재 결론 {asof}</h2>
<table class="cvt"><tr><th>영역</th><th>현재 판단</th><th>방향</th></tr>{rows}</table>
<p class="note">{legend} &nbsp;(점 2개 = 강도 높음)</p>
{more}
{upd_html}
{src}
</section>""",
        "notes": f"""<section class="cv">
<h2>항목별 해설 {asof}</h2>
<div class="cvnotes">{notes}</div>
{src}
</section>""",
        "gap": (f"""<section class="cv">
<h2>수급 지표 {asof}</h2>
{gap_html}
{src}
</section>""" if gap_html else ""),
    }


# ---------------------------------------------------------------- 입력 검사
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# note 등 화면에 보이는 문구에 들어가면 안 되는 것(내부 경로·작업 안내 노출 방지)
_LEAK = re.compile(r"(data/|\.json|history 에|_comment)")


def validate(cv):
    """형식 오류 목록을 돌려준다(빈 리스트 = 통과). 원격 갱신에서 깨진 페이지가
    올라가지 않도록 update_view.py 가 쓰기 전에 검사한다."""
    errs = []

    def need(obj, key, where):
        if not isinstance(obj, dict) or key not in obj or obj[key] in (None, ""):
            errs.append(f"{where}: '{key}' 없음")
            return False
        return True

    def text(v, where):
        vals = v if isinstance(v, list) else [v]
        for t in vals:
            if not isinstance(t, str):
                errs.append(f"{where}: 문자열이 아님")
            elif _LEAK.search(t):
                errs.append(f"{where}: 내부 경로·작업 안내 문구가 공개 화면에 노출됨 → '{_LEAK.search(t).group(0)}'")

    def dots(v, where):
        if not isinstance(v, str) or not v or any(c not in "gyor/" for c in v):
            errs.append(f"{where}: dots 는 g·y·o·r 과 / 만 가능 (받은 값 {v!r})")

    if need(cv, "as_of", "as_of") and not _DATE.match(str(cv["as_of"])):
        errs.append(f"as_of: YYYY-MM-DD 형식이어야 함 (받은 값 {cv['as_of']!r})")
    rows = cv.get("rows")
    if not isinstance(rows, list) or not rows:
        errs.append("rows: 비어 있음")
    else:
        for i, r in enumerate(rows):
            w = f"rows[{i}]({r.get('area', '?') if isinstance(r, dict) else '?'})"
            for k in ("area", "dots", "label", "direction"):
                need(r, k, w)
            if isinstance(r, dict):
                if "dots" in r:
                    dots(r["dots"], w)
                n = r.get("note")
                if isinstance(n, list) and len(n) > NOTE_MAX:
                    errs.append(f"{w}.note: 보이는 핵심은 최대 {NOTE_MAX}줄 (지금 {len(n)}줄) — "
                                "새 근거는 기존 줄과 합치거나, 세부 근거는 more 로 옮길 것")
                if "more" in r and not isinstance(r["more"], list):
                    errs.append(f"{w}.more: 문장 리스트여야 함")
                for k in ("area", "label", "direction", "what", "note", "more"):
                    if k in r:
                        text(r[k], f"{w}.{k}")
    g = cv.get("hbm_gap")
    if g is not None:
        for k in ("demand", "supply"):
            if need(g, k, "hbm_gap"):
                need(g[k], "arrow", f"hbm_gap.{k}")
                need(g[k], "text", f"hbm_gap.{k}")
        for k in ("gap", "coverage"):
            if need(g, k, "hbm_gap"):
                text(g[k], f"hbm_gap.{k}")
    for i, it in enumerate((cv.get("peak_warning") or {}).get("items", [])):
        w = f"peak_warning.items[{i}]"
        need(it, "cond", w)
        need(it, "now", w)
        if not isinstance(it.get("met"), bool):
            errs.append(f"{w}: met 는 true/false")
        if "watch" in it and not isinstance(it["watch"], bool):
            errs.append(f"{w}: watch 는 true/false")
    lt = cv.get("lead_times") or {}
    if "note" in lt:
        text(lt["note"], "lead_times.note")
    for i, it in enumerate(lt.get("items", [])):
        w = f"lead_times.items[{i}]"
        need(it, "item", w)
        for j, h in enumerate(it.get("history", [])):
            if not _DATE.match(str(h.get("date", ""))):
                errs.append(f"{w}.history[{j}]: date 는 YYYY-MM-DD")
            if not isinstance(h.get("weeks"), (int, float)):
                errs.append(f"{w}.history[{j}]: weeks 는 숫자")
    for i, u in enumerate(cv.get("updates", [])):
        w = f"updates[{i}]"
        for k in ("date", "title", "impact"):
            need(u, k, w)
        if "date" in u and not _DATE.match(str(u["date"])):
            errs.append(f"{w}: date 는 YYYY-MM-DD")
        if u.get("level", "y") not in ("g", "y", "o", "r"):
            errs.append(f"{w}: level 은 g·y·o·r 중 하나")
        for k in ("title", "impact"):
            if k in u:
                text(u[k], f"{w}.{k}")
    wc = cv.get("wafer_calc")
    if wc is not None:
        errs += validate_wafer_calc(wc)
        for k in ("source",):
            if k in wc:
                text(wc[k], f"wafer_calc.{k}")
        if wc.get("attach_to") and wc["attach_to"] not in {r.get("area") for r in rows or [] if isinstance(r, dict)}:
            errs.append(f"wafer_calc.attach_to: '{wc['attach_to']}' 카드가 rows 에 없음")
    return errs


def lint(cv):
    """막지는 않지만 고치면 좋은 것(길이). update_view.py 가 경고로 출력한다."""
    warns = []
    for r in cv.get("rows", []):
        a = r.get("area", "?")
        for i, t in enumerate(r.get("note") or []):
            if isinstance(t, str) and len(t) > NOTE_LINE_MAX:
                warns.append(f"{a}.note[{i}]: {len(t)}자 — 보이는 줄은 {NOTE_LINE_MAX}자 이내 권장"
                             " (세부 숫자는 more 로)")
        m = r.get("more") or []
        if len(m) > MORE_MAX:
            warns.append(f"{a}.more: {len(m)}줄 — {MORE_MAX}줄 이내 권장 (오래된 근거는 지우거나 합칠 것,"
                         " 이력은 updates 에 남아 있음)")
    return warns


# ---------------------------------------------------------------- HBM 웨이퍼 배율 계산기
# '범용 D램' 카드 안에 붙는 작은 계산기. HBM 은 같은 용량을 만드는 데 일반 D램보다 웨이퍼가
# 몇 배 더 든다(배율). HBM 웨이퍼 비중·세대·웨이퍼 증설을 바꿔 보며 공급이 얼마나 줄어드는지 본다.
# 설정은 cycle_view_manual.json 의 wafer_calc(배율·비중 프리셋·기준점·출처). 표준 라이브러리만 쓴다.
_WCALC_CSS = """<style>
.wcalc{margin:10px 0 4px;padding:10px 12px;border:1px dashed var(--line);border-radius:8px;background:var(--card);font-size:12.5px;color:var(--ink2)}
.wcalc .wt{font-weight:700;font-size:13px;margin-bottom:2px;color:var(--ink)}
.wcalc .wrow{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:7px 0}
.wcalc .wk{flex:0 0 108px;color:var(--muted);white-space:nowrap}
.wcalc button{font:inherit;font-size:12px;padding:3px 9px;border-radius:12px;border:1px solid var(--line);background:var(--card2);color:var(--ink2);cursor:pointer}
.wcalc button[aria-pressed=true]{background:var(--link);border-color:var(--link);color:#fff}
.wcalc input[type=range]{flex:1 1 150px;min-width:120px;accent-color:var(--link)}
.wcalc output{font-weight:700;min-width:44px;color:var(--ink)}
.wcalc .wbar{display:flex;height:16px;border-radius:4px;overflow:hidden;border:1px solid var(--line);flex:1 1 200px;min-width:160px;background:var(--card2)}
.wcalc .wbar span{display:block;height:100%}
.wcalc .wc{background:#8f9bb0}.wcalc .wh{background:var(--link)}
.wcalc .wkey{display:inline-block;width:9px;height:9px;border-radius:2px;margin:0 3px 0 6px;vertical-align:-1px}
.wcalc .wres{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:6px;margin:8px 0 4px}
.wcalc .wres div{background:var(--card2);border:1px solid var(--line);border-radius:6px;padding:6px 8px}
.wcalc .wres b{display:block;font-size:16px;color:var(--ink)}
.wcalc .wres small{color:var(--muted)}
.wcalc .wneg{color:#d03b3b}.wcalc .wpos{color:#0ca30c}
@media (max-width:560px){.wcalc .wk{flex-basis:100%;margin-top:2px}.wcalc .wk:empty{display:none}}
</style>"""

_WCALC_JS = r"""<script>(function(){
var C=__CFG__,el=document.getElementById('wcalc');if(!el)return;
var q=function(s){return el.querySelector(s)};
var st={s:C.default_share,x:null,g:0};
C.ratios.forEach(function(r){if(r.name===C.default_gen)st.x=r.x;});if(st.x===null)st.x=C.ratios[0].x;
var b0=C.baseline,x0=null;C.ratios.forEach(function(r){if(r.name===b0.gen)x0=r.x;});
function tot(s,x){return (1-s/100)+(s/100)/x;}
function pct(v){var t=(v*100).toFixed(1);return (v>0?'+':'')+t+'%';}
function cls(v){return v<-0.0005?'wneg':(v>0.0005?'wpos':'');}
function draw(){
  var s=st.s,x=st.x,g=st.g/100,T=tot(s,x),T0=tot(b0.share,x0);
  q('#wc-s').value=s;q('#wc-so').textContent=s+'%';q('#wc-g').value=st.g;q('#wc-go').textContent='+'+st.g+'%';
  el.querySelectorAll('[data-x]').forEach(function(b){b.setAttribute('aria-pressed',String(+b.dataset.x===x));});
  el.querySelectorAll('[data-s]').forEach(function(b){b.setAttribute('aria-pressed',String(+b.dataset.s===s));});
  q('#wc-w1').style.width=(100-s)+'%';q('#wc-w2').style.width=s+'%';
  q('#wc-b1').style.width=((1-s/100)/1*100)+'%';q('#wc-b2').style.width=((s/100)/x*100)+'%';
  var conv=(1+g)*(1-s/100)/(1-b0.share/100)-1, all=(1+g)*T/T0-1, need=(1-b0.share/100)/(1-s/100)-1;
  q('#wc-r1').innerHTML='<b class="'+cls(T-1)+'">'+(T*100).toFixed(1)+'</b><small>전체 환산 용량 (일반 D램만 만들 때 100 · '+pct(T-1)+')</small>';
  q('#wc-r2').innerHTML='<b class="'+cls(conv)+'">'+pct(conv)+'</b><small>일반 D램 용량 — 기준 대비</small>';
  q('#wc-r3').innerHTML='<b class="'+cls(all)+'">'+pct(all)+'</b><small>전체 환산 용량 — 기준 대비</small>';
  q('#wc-r4').innerHTML='<b>'+(need>0?'+':'')+(need*100).toFixed(1)+'%</b><small>기준만큼 일반 D램을 지키는 데 필요한 웨이퍼 증설</small>';
  q('#wc-cmp').textContent='같은 '+s+'%라도 세대별 전체 환산 용량: '+C.ratios.map(function(r){return r.name+' '+(tot(s,r.x)*100).toFixed(1);}).join(' · ');
}
el.addEventListener('click',function(e){var b=e.target.closest('button');if(!b)return;
  if(b.dataset.x)st.x=+b.dataset.x;if(b.dataset.s)st.s=+b.dataset.s;draw();});
q('#wc-s').addEventListener('input',function(e){st.s=+e.target.value;draw();});
q('#wc-g').addEventListener('input',function(e){st.g=+e.target.value;draw();});
draw();
})();</script>"""


def render_wafer_calc(wc):
    """wafer_calc 설정 → 계산기 HTML(+스타일·스크립트). 설정이 없으면 빈 문자열."""
    if not wc:
        return ""
    gens = "".join(f"<button type='button' data-x='{r['x']}' title='{esc(r.get('label', ''))}'>"
                   f"{esc(r['name'])} <span class='mut'>×{esc(r.get('label', r['x']))}</span></button>"
                   for r in wc["ratios"])
    presets = "".join(f"<button type='button' data-s='{p['share']}'>{esc(p['label'])} {p['share']}%</button>"
                      for p in wc.get("presets", []))
    b = wc["baseline"]
    cfg = json.dumps({k: wc[k] for k in ("ratios", "default_share", "default_gen", "baseline")},
                     ensure_ascii=False).replace("</", "<\\/")
    html = f"""<div class="wcalc" id="wcalc">
<div class="wt">계산해 보기 — HBM이 웨이퍼를 얼마나 먹나</div>
<div class="mut">전체 웨이퍼를 100으로 놓고, 그중 일부를 HBM에 쓰면 만들 수 있는 D램 용량이 얼마나 줄어드는지 봅니다.</div>
<div class="wrow"><span class="wk">HBM 세대</span>{gens}</div>
<div class="wrow"><span class="wk">HBM 웨이퍼 비중</span><input type="range" id="wc-s" min="0" max="60" step="1" aria-label="HBM 웨이퍼 비중"><output id="wc-so"></output></div>
<div class="wrow"><span class="wk"></span><span class="mut">업계 추정:</span>{presets}</div>
<div class="wrow"><span class="wk">웨이퍼 증설</span><input type="range" id="wc-g" min="0" max="40" step="1" aria-label="기준 대비 웨이퍼 증설"><output id="wc-go"></output><span class="mut">기준 대비</span></div>
<div class="wrow"><span class="wk">웨이퍼 배분</span><div class="wbar"><span class="wc" id="wc-w1"></span><span class="wh" id="wc-w2"></span></div></div>
<div class="wrow"><span class="wk">만든 용량</span><div class="wbar"><span class="wc" id="wc-b1"></span><span class="wh" id="wc-b2"></span></div></div>
<div class="mut"><span class="wkey wc"></span>일반 D램 <span class="wkey wh"></span>HBM — 아래 막대가 짧아진 만큼이 'HBM이 먹은' 용량입니다.</div>
<div class="wres"><div id="wc-r1"></div><div id="wc-r2"></div><div id="wc-r3"></div><div id="wc-r4"></div></div>
<div class="mut" id="wc-cmp"></div>
<div class="mut" style="margin-top:4px">기준 = {esc(b['label'])}. 공정 미세화·수율·HBM 다이 크기 차이를 뺀 단순 민감도 계산이라 실제 생산량 전망은 아닙니다. {esc(wc.get('source', ''))}</div>
</div>"""
    return _WCALC_CSS + html + _WCALC_JS.replace("__CFG__", cfg)


def validate_wafer_calc(wc):
    errs = []
    if wc is None:
        return errs
    rs = wc.get("ratios")
    if not isinstance(rs, list) or not rs or not all(
            isinstance(r, dict) and r.get("name") and isinstance(r.get("x"), (int, float)) and r["x"] >= 1
            for r in rs):
        errs.append("wafer_calc.ratios: [{name, x(1 이상 숫자)}] 목록이어야 함")
    names = {r.get("name") for r in rs or [] if isinstance(r, dict)}
    s = wc.get("default_share")
    if not isinstance(s, (int, float)) or not 0 <= s <= 60:
        errs.append("wafer_calc.default_share: 0~60 숫자")
    if wc.get("default_gen") not in names:
        errs.append("wafer_calc.default_gen: ratios 의 name 중 하나")
    b = wc.get("baseline") or {}
    if b.get("gen") not in names or not isinstance(b.get("share"), (int, float)) or not 0 <= b["share"] < 100:
        errs.append("wafer_calc.baseline: {gen(ratios 의 name), share(0~99), label}")
    for i, p in enumerate(wc.get("presets", [])):
        if not isinstance(p.get("share"), (int, float)) or not 0 <= p["share"] <= 60:
            errs.append(f"wafer_calc.presets[{i}].share: 0~60 숫자")
    if not wc.get("attach_to"):
        errs.append("wafer_calc.attach_to: 붙일 카드의 area 이름")
    return errs
