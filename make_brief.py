# -*- coding: utf-8 -*-
"""
시황 브리핑 생성기.

입력: briefs/*.md  (Gemini 등에서 받은 시황 정리글을 마크다운으로 붙여넣은 파일)
      · 파일명에 날짜(YYYY-MM-DD 또는 YYYYMMDD)를 포함시킨다. 예) briefs/2026-07-16.md
출력: docs/brief_YYYYMMDD.html  (날짜별 시황 페이지, 디자인 통일)
      docs/briefs.html          (시황 아카이브 목록)

run_screener / sync_report_summary 파이프라인에서 build_index 앞에 호출된다.
"""
import os
import re
import glob
import datetime
import markdown as md
import site_nav
import market_gaze
import market_close
import market_debate
import format_brief

BASE = os.path.dirname(os.path.abspath(__file__))
BRIEF_DIR = os.path.join(BASE, "briefs")
OUT_DIR = os.path.join(BASE, "docs")

_SHARED_STYLE = """
<style>
  :root { --bg:#f6f7f9; --panel:#ffffff; --ink:#1a1d21; --muted:#6b7280;
    --line:#e6e8eb; --accent:#3b5bdb; --up:#e03131; --down:#1971c2; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0f1216; --panel:#171b21; --ink:#e8eaed; --muted:#9aa2ad;
      --line:#252b33; --accent:#748ffc; --up:#ff6b6b; --down:#4dabf7; } }
  :root[data-theme="dark"] { --bg:#0f1216; --panel:#171b21; --ink:#e8eaed; --muted:#9aa2ad; --line:#252b33; --accent:#748ffc; --up:#ff6b6b; --down:#4dabf7; }
  :root[data-theme="light"] { --bg:#f6f7f9; --panel:#ffffff; --ink:#1a1d21; --muted:#6b7280; --line:#e6e8eb; --accent:#3b5bdb; --up:#e03131; --down:#1971c2; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
    font-family:-apple-system,"Segoe UI","Malgun Gothic",sans-serif; line-height:1.6; }
  .wrap { max-width:820px; margin:0 auto; padding:32px 20px 60px; }
  header { border-bottom:1px solid var(--line); padding-bottom:20px; margin-bottom:24px; }
  .eyebrow { color:var(--accent); font-weight:600; font-size:13px; letter-spacing:.02em; }
  h1 { margin:6px 0 4px; font-size:28px; letter-spacing:-.01em; }
  .date { color:var(--muted); font-size:15px; font-weight:500; }
  .gen { font-size:12px; }
  .topnav { margin-top:10px; font-size:13px; }
  .topnav a { color:var(--accent); text-decoration:none; font-weight:600; }
  .prose { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:22px 24px; }
  .prose h1 { font-size:22px; margin:18px 0 10px; }
  .prose h2 { font-size:18px; margin:22px 0 10px; padding-bottom:6px; border-bottom:1px solid var(--line); }
  .prose h3 { font-size:15px; margin:18px 0 8px; color:var(--accent); }
  .prose p { margin:10px 0; }
  .prose ul, .prose ol { margin:10px 0; padding-left:22px; }
  .prose li { margin:4px 0; }
  .prose strong { font-weight:700; }
  .prose blockquote { margin:12px 0; padding:8px 14px; border-left:3px solid var(--accent);
    background:color-mix(in srgb,var(--accent) 7%,transparent); color:var(--muted); border-radius:0 8px 8px 0; }
  .prose code { background:color-mix(in srgb,var(--line) 60%,transparent); padding:1px 5px; border-radius:5px; font-size:.92em; }
  .prose table { border-collapse:collapse; width:100%; margin:12px 0; font-size:14px; }
  .prose th, .prose td { border:1px solid var(--line); padding:8px 10px; text-align:left; }
  .prose thead th { background:color-mix(in srgb,var(--line) 40%,transparent); }
  .prose a { color:var(--accent); }
  .prose hr { border:none; border-top:1px solid var(--line); margin:18px 0; }
  .list { list-style:none; margin:0; padding:0; }
  .list li { margin-bottom:10px; }
  .list a { display:flex; align-items:center; gap:14px; text-decoration:none; color:var(--ink);
    background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:16px 18px; transition:border-color .15s; }
  .list a:hover { border-color:var(--accent); }
  .d { font-weight:700; font-size:16px; font-variant-numeric:tabular-nums; }
  .go { margin-left:auto; color:var(--accent); font-weight:600; font-size:14px; }
  footer { margin-top:30px; }
  .muted { color:var(--muted); font-size:12px; }
</style>
"""


# ---- 본문 안 탭: 👁 시장의 시선 / 📰 오늘의 뉴스 / 💬 토론 / 📝 마감시황
#      (2026-09-22, 마감시황 2026-10-21, 토론 2026-12-22) ----
# 홈 카드는 둘을 합쳐 보여주고(오늘의 뉴스 · 시장의 시선), 눌러서 들어온 이 페이지에서
# 탭으로 나눈다. 허브는 날짜마다 같은 패널을 반복해 담으므로 패널을 id 로 묶을 수 없다
# — #view 의 data-tab 하나만 바꾸고 CSS 가 그날 보이는 패널에서 골라 숨긴다.
_TABS = ('<nav class="tabs" role="tablist" aria-label="브리핑 섹션">'
         '<button role="tab" data-tab="gaze" aria-selected="true">👁 시장의 시선</button>'
         '<button role="tab" data-tab="brief" aria-selected="false" tabindex="-1">'
         '📰 오늘의 뉴스</button>'
         '<button role="tab" data-tab="debate" aria-selected="false" tabindex="-1">'
         '💬 토론</button>'
         '<button role="tab" data-tab="close" aria-selected="false" tabindex="-1">'
         '📝 마감시황</button></nav>')

_TAB_CSS = """<style>
  .tabs { display:flex; gap:2px; border-bottom:1px solid var(--line); margin:0 0 18px; flex-wrap:wrap; }
  .tabs button { flex:0 0 auto; border:0; border-bottom:2px solid transparent; background:none;
    font:inherit; font-size:14px; color:var(--muted); padding:11px 12px 9px; cursor:pointer; white-space:nowrap; }
  .tabs button:hover { color:var(--ink); }
  .tabs button[aria-selected="true"] { color:var(--ink); font-weight:700; border-bottom-color:var(--accent); }
  .tabs button:focus-visible { outline:2px solid var(--accent); outline-offset:-2px; border-radius:4px; }
  #view[data-tab="gaze"] .pane:not(.pane-gaze), #view[data-tab="brief"] .pane:not(.pane-brief),
  #view[data-tab="debate"] .pane:not(.pane-debate), #view[data-tab="close"] .pane:not(.pane-close) { display:none; }
  .pane-gaze .gaze { margin-bottom:0; }
  @media (max-width:820px) { .tabs button { padding:10px 9px 8px; font-size:13.5px; } }
  /* 탭이 4개라 좁은 휴대폰에서는 두 줄로 넘어간다 — 한 줄로 두고 넘치면 옆으로 민다 (2026-12-22) */
  @media (max-width:480px) { .tabs { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
    .tabs::-webkit-scrollbar { display:none; }
    .tabs button { padding:10px 6px 8px; font-size:13px; } }
</style>
<noscript><style>/* 탭 전환이 안 되므로 전부 펼친다 */
  .tabs { display:none; }
  #view[data-tab] .pane { display:block !important; }
</style></noscript>"""

# 날짜 전환(HUB_JS)이 주소의 #YYYYMMDD 를 쓰므로 탭은 해시를 건드리지 않는다.
_TAB_JS = """<script>
(function(){
  var tabs=[].slice.call(document.querySelectorAll('.tabs [role=tab]'));
  var view=document.getElementById('view');
  if(!tabs.length||!view)return;
  function show(id){
    view.dataset.tab=id;
    tabs.forEach(function(t){var on=t.dataset.tab===id;
      t.setAttribute('aria-selected',on?'true':'false');t.tabIndex=on?0:-1;});
  }
  tabs.forEach(function(t,k){
    t.addEventListener('click',function(){show(t.dataset.tab);});
    t.addEventListener('keydown',function(e){
      var d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0;if(!d)return;
      var n=tabs[(k+d+tabs.length)%tabs.length];n.focus();show(n.dataset.tab);e.preventDefault();});
  });
  // ?tab=close 처럼 주소로 탭을 고를 수 있다(텔레그램 링크용). 날짜는 #YYYYMMDD 가 따로 맡는다.
  var q=/[?&]tab=([a-z]+)/.exec(location.search);
  if(q&&tabs.some(function(t){return t.dataset.tab===q[1];}))show(q[1]);
})();
</script>"""


def _page(pretty, gaze_html, brief_html, close_html, debate_html):
    """날짜별 페이지 본문: 시선 패널 + 뉴스 패널 + 토론 패널 + 마감시황 패널.

    탭 바는 허브(briefs.html)에만 둔다 — 날짜별 페이지에 넣으면 허브가 날짜마다
    탭 바를 하나씩 담게 된다. 이 파일을 직접 열면 두 패널이 이어서 보인다.
    """
    return f"""<div class="wrap">
  {gaze_html}
  <div class="pane pane-brief">
    <header>
      <div class="eyebrow">데일리 · 뉴스 브리핑</div>
      <h1>뉴스 브리핑</h1>
      <div class="date">{pretty}</div>
    </header>
    {brief_html}
    <footer><p class="muted">본 뉴스 브리핑은 AI로 생성한 참고 자료이며 투자 권유가 아닙니다.</p></footer>
  </div>
  {debate_html}
  {close_html}
</div>"""


def _parse_date(name):
    m = re.search(r"(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})", name)
    return "".join(m.groups()) if m else None


# 개인 호칭 등 게시 전 제거할 문구(정확 일치, 콤마/공백 변형 포함)
_STRIP_PHRASES = ["박동현 님, ", "박동현 님,", "박동현 님 ", "박동현 님",
                  "펀드매니저용 ", "펀드매니저용"]


def _clean(text):
    """게시 전 자동 정리:
    1) '데일리 브리핑' 제목 줄 이전의 서두(인삿말·머리말)를 제거.
       (해당 문구가 없으면 원문 유지 — 안전 장치)
    2) 개인 호칭('박동현 님') 제거.
    3) 말미 후속 질문(Q1/Q2/Q3) 제거 — format_brief 를 거치지 않았거나 구조 인식에
       실패한 md 도 게시 단계에서 한 번 더 거른다(2026-09-21 실사고).
    """
    lines = text.splitlines()
    # '데일리 브리핑'이 든 제목(#) 줄을 먼저 찾는다. 2026-11-19 부터 머리말에
    # "오늘 아침 점검하셔야 할 글로벌 매크로 데일리 브리핑 …과 라파엔투자자문 운용 전략 제언을
    # 보고드립니다." 문장이 붙어 그 줄부터 게시됐다(2026-12-22 사용자 요청으로 제거).
    # 제목 줄이 없으면 예전처럼 처음 나오는 '데일리 브리핑' 줄부터.
    cut = next((i for i, l in enumerate(lines) if "데일리 브리핑" in l and l.lstrip().startswith("#")), None)
    if cut is None:
        cut = next((i for i, l in enumerate(lines) if "데일리 브리핑" in l), None)
    if cut is not None:
        lines = lines[cut:]
    text = format_brief._strip_followups("\n".join(lines))
    for p in _STRIP_PHRASES:
        text = text.replace(p, "")
    return text.strip()


def _wrap(title, body):
    return ("<!doctype html><html lang='ko'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{title}</title></head><body>{body}"
            f"{site_nav.nav_html('brief')}{_SHARED_STYLE}{market_gaze.GAZE_CSS}{market_debate.DEBATE_CSS}"
            f"{site_nav.NAV_CSS}</body></html>")


def build():
    if not os.path.isdir(BRIEF_DIR):
        print("[시황] briefs 폴더 없음 — 건너뜀")
        return
    files = [f for f in glob.glob(os.path.join(BRIEF_DIR, "*.md"))
             if not os.path.basename(f).startswith("_")]  # _TEMPLATE.md 등 제외
    # 시장의 시선(docs/data/gaze/)은 같은 날짜 브리핑과 한 페이지에서 탭으로 갈린다.
    gazes = market_gaze.load_all()
    gaze_days = sorted(gazes)
    # 마감시황 요약(docs/data/close/)도 같은 페이지의 세 번째 탭이다 (2026-10-21).
    closes = market_close.load_all()
    # AI 토론(docs/data/debate/)은 네 번째 탭이다 (2026-12-22). 없는 날은 안내문만 나온다.
    debates = market_debate.load_all()

    def gaze_pane(pretty):
        if pretty not in gazes:
            return ('<div class="pane pane-gaze"><article class="prose">'
                    '<p class="muted">이 날짜의 시장의 시선은 없습니다.</p></article></div>')
        i = gaze_days.index(pretty)
        block = market_gaze.block_html(gazes[pretty], gazes[gaze_days[i - 1]] if i else None)
        return f'<div class="pane pane-gaze">{block}</div>'

    def close_pane(pretty):
        return market_close.pane_html(pretty, closes[pretty]) if pretty in closes else market_close.empty_pane()

    def debate_pane(pretty):
        return market_debate.pane_html(pretty, debates[pretty]) if pretty in debates else market_debate.empty_pane()

    briefs = []
    for f in files:
        ymd = _parse_date(os.path.basename(f))
        if not ymd:
            print(f"[시황] 날짜 인식 실패 — 건너뜀: {os.path.basename(f)}")
            continue
        with open(f, encoding="utf-8") as fh:
            text = fh.read().strip()
        if not text:
            continue
        text = _clean(text)
        body_html = md.markdown(text, extensions=["extra", "sane_lists", "nl2br"])
        pretty = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        page = _page(pretty, gaze_pane(pretty), f'<article class="prose">{body_html}</article>',
                     close_pane(pretty), debate_pane(pretty))
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, f"brief_{ymd}.html"), "w", encoding="utf-8") as fh:
            fh.write(_wrap(f"뉴스 브리핑 {pretty}", page))
        briefs.append(ymd)

    # 시선(08:30)·마감시황(16:45)은 자동, 브리핑은 수동 게시라 시선·마감만 먼저 나온 날이 있다. 그날도
    # 페이지를 만들어 허브 최신 날짜가 어긋나지 않게 한다(브리핑이 올라오면 위 루프가 덮어쓴다).
    for pretty in sorted(set(gaze_days) | set(closes) | set(debates)):
        ymd = pretty.replace("-", "")
        if ymd in briefs:
            continue
        brief_html = ('<article class="prose"><p class="muted">'
                      '이 날짜의 뉴스 브리핑은 아직 게시되지 않았습니다.</p></article>')
        # 2026-10-22: 원본 md 가 아직 원격에 없는 상태(로컬에서 게시 중)에서 GitHub Actions 가 이 루프를 돌아,
        # 다른 자동 작업이 먼저 올려둔 '본문 있는 페이지'를 빈 안내문으로 덮어썼다. 기존 페이지에 본문이
        # 있으면 그 브리핑 본문은 그대로 살리고 시선·마감시황 패널만 새로 만든다.
        path = os.path.join(OUT_DIR, f"brief_{ymd}.html")
        if os.path.exists(path):
            old = open(path, encoding="utf-8").read()
            m = re.search(r'</header>\s*(<article class="prose">.*?</article>)\s*<footer>', old, re.S)
            if m and "아직 게시되지 않았습니다" not in m.group(1):
                brief_html = m.group(1)
                print(f"[시황] {pretty} 원본 md 없음 — 기존 페이지의 브리핑 본문 유지")
        page = _page(pretty, gaze_pane(pretty), brief_html, close_pane(pretty), debate_pane(pretty))
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, f"brief_{ymd}.html"), "w", encoding="utf-8") as fh:
            fh.write(_wrap(f"뉴스 브리핑 {pretty}", page))
        briefs.append(ymd)

    briefs = sorted(set(briefs), reverse=True)
    if not briefs:
        print("[시황] 생성할 브리핑 없음")
        return

    # 시황 허브(briefs.html): 상단 날짜 바 + 본문 안 탭(시선·뉴스), 날짜 클릭 시 전환.
    site_nav.build_hub(
        os.path.join(OUT_DIR, "briefs.html"), "뉴스 브리핑", "brief",
        "brief_*.html", r"brief_(\d{8})\.html$",
        fallback_style=_SHARED_STYLE + market_gaze.GAZE_CSS + market_debate.DEBATE_CSS,   # 허브는 날짜별 페이지의 CSS 를 가져오지 않는다
        tabs=_TABS, view_attr=' data-tab="gaze"', extra=_TAB_CSS + _TAB_JS,
    )
    print(f"[시황] 생성 완료: {len(briefs)}건 (최신 {briefs[0]})")


if __name__ == "__main__":
    build()
    try:
        import make_summary
        make_summary.build()
    except Exception as e:
        print(f"[경고] 요약 페이지 생성 건너뜀: {e}")

