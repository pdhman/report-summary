# -*- coding: utf-8 -*-
"""'AI 토론' — 분야별 캐릭터가 조사 메모를 근거로 그날의 쟁점을 토론한다.

데이터: docs/data/debate/YYYY-MM-DD.json  (ai-debate/publish.py 가 대본을 검증한 뒤 쓴다.
        저장소 추적·공개 — PC 안 파일 경로나 보유 종목은 넣지 않는다)
쓰는 곳: make_brief(briefs.html '💬 토론' 탭), make_summary(홈 'AI 토론' 카드).

시선·뉴스·마감시황과 만드는 주체·시각이 달라 데이터는 따로 두고 화면에서만 합친다
(market_close.py 와 같은 방식). 표준 라이브러리만 쓴다 — GitHub Actions 러너에서도 돈다.
"""
import datetime
import glob
import html as _html
import json
import os
import re

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "docs", "data", "debate")
WEEKDAYS = "월화수목금토일"
AVATAR_DIR = os.path.join(BASE, "docs", "assets", "debate")   # ai-debate/make_avatars.py 가 만든다
_AVATAR_KEY = re.compile(r"^[a-z0-9_-]+$")


def esc(s):
    return _html.escape(str(s), quote=False)


def load_all():
    """{날짜: 데이터} (날짜 오름차순). 깨진 파일은 건너뛴다."""
    out = {}
    for f in sorted(glob.glob(os.path.join(DATA_DIR, "20??-??-??.json"))):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
            if d.get("messages") and d.get("personas"):
                out[os.path.basename(f)[:10]] = d
        except Exception as e:
            print(f"[토론] 읽기 실패 — 건너뜀: {os.path.basename(f)} ({e})")
    return out


def latest():
    """가장 최근 토론 (없으면 None)."""
    allg = load_all()
    return allg[sorted(allg)[-1]] if allg else None


def _avatar(p, cls, size):
    """아바타 그림(docs/assets/debate/<avatar>.svg). 그림이 없으면 색 동그라미에 이름 첫 글자."""
    a = p.get("avatar", "")
    if _AVATAR_KEY.match(a) and os.path.exists(os.path.join(AVATAR_DIR, a + ".svg")):
        return (f'<img class="{cls}" src="assets/debate/{a}.svg" alt="" width="{size}" height="{size}" '
                f'loading="lazy" style="background:{esc(p["color"])}">')
    letter = esc(p["name"][:1]) if size >= 30 else ""
    return f'<i class="{cls}" style="background:{esc(p["color"])}">{letter}</i>'


def _facts_html(d, ids):
    """말풍선 아래 '근거' 접이식. 자바스크립트 없이 <details> 로 연다."""
    rows = ""
    for fid in ids:
        f = d["facts"].get(fid)
        if not f:
            continue
        owner = d["personas"].get(f.get("owner"), {}).get("name", "")
        by = f' · 조사 {esc(owner)}' if owner else ""
        rows += (f'<p>{esc(f["text"])}<span class="db-from">출처: {esc(f["source"])}{by}</span></p>')
    if not rows:
        return ""
    return (f'<details class="db-src"><summary>근거 {len(ids)}개</summary>'
            f'<div class="db-facts">{rows}</div></details>')


def _wrapup_html(w):
    if not w:
        return ""
    one = f'<p class="db-one">{esc(w["oneline"])}</p>' if w.get("oneline") else ""
    watch = "".join(f"<li>{esc(t)}</li>" for t in w.get("watch", []))
    return ('<section class="db-wrap"><div class="db-wtitle">오늘 토론 정리</div>' + one
            + (f'<h3>맞선 지점</h3><p>{esc(w["clash"])}</p>' if w.get("clash") else "")
            + (f'<h3>의견이 모인 점</h3><p>{esc(w["agree"])}</p>' if w.get("agree") else "")
            + (f'<h3>다음에 볼 것</h3><ul>{watch}</ul>' if watch else "")
            + '</section>')


def pane_html(date, d):
    y, m, dd = (int(x) for x in date.split("-"))
    wd = WEEKDAYS[datetime.date(y, m, dd).weekday()]
    people = d["personas"]
    cast = "".join(
        f'<span title="{_html.escape(p.get("desc", ""), quote=True)}">'
        f'{_avatar(p, "db-mini", 20)}{esc(p["name"])} · {esc(p["role"])}</span>'
        for p in people.values())
    chat = ""
    for msg in d["messages"]:
        p = people[msg["who"]]
        right = " db-right" if p.get("side") == "right" else ""
        chat += (f'<div class="db-msg{right}">'
                 f'{_avatar(p, "db-av", 36)}'
                 f'<div class="db-body"><div class="db-who">{esc(p["name"])}<em>{esc(p["role"])}</em></div>'
                 f'<div class="db-bubble">{esc(msg["text"])}</div>'
                 f'{_facts_html(d, msg.get("facts") or [])}</div></div>')
    asof = f' · {esc(d["as_of"])}' if d.get("as_of") else ""
    topic = f' · {esc(d["topic"])}' if d.get("topic") else ""
    q = (f'<div class="db-q"><small>오늘의 질문</small>{esc(d["question"])}</div>'
         if d.get("question") else "")
    return (f'<div class="pane pane-debate">\n'
            f'  <header><div class="eyebrow">데일리 · AI 토론{topic}</div><h1>{esc(d["title"])}</h1>'
            f'<div class="date">{date} ({wd}){asof} · 대화 {len(d["messages"])}개</div></header>\n'
            f'  {_wrapup_html(d.get("wrapup"))}\n'
            f'  <article class="prose db-chat">{q}<div class="db-cast">{cast}</div>{chat}</article>\n'
            f'  <footer><p class="muted">AI 가 조사 메모를 바탕으로 쓴 가상의 토론이며, 등장인물은 실제 인물이 아닙니다. '
            f'숫자는 말풍선 아래 \'근거\'에서 확인할 수 있습니다. 참고 자료이며 투자 권유가 아닙니다.</p></footer>\n'
            f'</div>')


def empty_pane():
    return ('<div class="pane pane-debate"><article class="prose">'
            '<p class="muted">이 날짜의 토론은 없습니다.</p></article></div>')


def card_body(d):
    """홈 카드용: 제목 + 오늘의 한 줄 + 등장인물 점."""
    w = d.get("wrapup") or {}
    dots = "".join(_avatar(p, "db-mini", 22) for p in d["personas"].values())
    one = f'<p class="clamp clamp3">{esc(w["oneline"])}</p>' if w.get("oneline") else ""
    return (f'<div class="sc-lead">{esc(d["title"])}</div>{one}'
            f'<div class="db-dots">{dots}<span>{len(d["personas"])}명 · 대화 {len(d["messages"])}개</span></div>')


# 홈·뉴스 페이지 공용 (사이트 변수 --panel/--line/--accent/--muted/--ink 사용)
DEBATE_CSS = """<style>
  .db-wrap { background:var(--panel); border:1px solid var(--line); border-radius:12px;
    padding:16px 22px 14px; margin-bottom:16px; font-size:14px; }
  .db-wtitle { font-weight:700; font-size:16px; margin-bottom:6px; }
  .db-one { margin:0 0 4px; font-weight:700; color:var(--accent); }
  .db-wrap h3 { margin:12px 0 2px; font-size:12.5px; color:var(--muted); font-weight:700; }
  .db-wrap p { margin:0; }
  .db-wrap ul { margin:2px 0 0; padding-left:18px; }
  .db-chat { padding:16px 18px 10px; word-break:keep-all; overflow-wrap:anywhere; }
  .db-q { background:color-mix(in srgb,var(--line) 45%,transparent); border-radius:10px;
    padding:10px 14px; font-weight:700; }
  .db-q small { display:block; font-weight:500; color:var(--muted); font-size:12px; }
  .db-cast { display:flex; flex-wrap:wrap; gap:6px; margin:10px 0 4px; }
  .db-cast span { display:inline-flex; align-items:center; gap:6px; padding:3px 10px 3px 5px;
    border-radius:999px; border:1px solid var(--line); font-size:12.5px; }
  .db-mini { width:20px; height:20px; border-radius:50%; display:inline-block; flex:none; object-fit:cover; }
  .db-dots .db-mini { width:22px; height:22px; margin-right:-5px; border:1.5px solid var(--panel); }
  .db-msg { display:flex; gap:10px; margin:16px 0; align-items:flex-start; }
  .db-msg.db-right { flex-direction:row-reverse; }
  .db-av { width:36px; height:36px; border-radius:50%; flex:none; color:#fff; font-weight:700; font-style:normal;
    display:flex; align-items:center; justify-content:center; font-size:14.5px; object-fit:cover; }
  .db-body { max-width:84%; min-width:0; }
  .db-right .db-body { display:flex; flex-direction:column; align-items:flex-end; }
  .db-who { font-size:13px; font-weight:700; margin-bottom:4px; }
  .db-who em { font-style:normal; font-weight:500; color:var(--muted); margin-left:6px; font-size:12px; }
  .db-bubble { background:var(--bg); border:1px solid var(--line); border-radius:4px 16px 16px 16px;
    padding:10px 14px; font-size:14.5px; }
  .db-right .db-bubble { border-radius:16px 4px 16px 16px;
    background:color-mix(in srgb,var(--accent) 10%,var(--panel));
    border-color:color-mix(in srgb,var(--accent) 35%,var(--line)); }
  .db-src { margin-top:6px; max-width:100%; }
  .db-src summary { display:inline-block; list-style:none; cursor:pointer; font-size:12px; font-weight:700;
    color:var(--accent); border:1px solid var(--line); border-radius:999px; padding:2px 11px; }
  .db-src summary::-webkit-details-marker { display:none; }
  .db-src summary::after { content:" 보기"; }
  .db-src[open] summary::after { content:" 접기"; }
  .db-src summary:focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .db-facts { margin-top:6px; border:1px dashed var(--line); border-radius:10px; padding:6px 12px;
    font-size:13px; text-align:left; }
  .db-facts p { margin:5px 0; }
  .db-from { display:block; color:var(--muted); font-size:11.5px; }
  .db-dots { display:flex; align-items:center; gap:3px; margin-top:9px; }
  .db-dots span { margin-left:11px; color:var(--muted); font-size:12px; }
</style>"""
