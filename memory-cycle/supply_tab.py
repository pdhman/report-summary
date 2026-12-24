# -*- coding: utf-8 -*-
"""메모리 사이클 대시보드의 '매물 지도' 탭 — 수급 지표 탭 바로 옆.

매물+회전율 지도(supply-map/)를 틀(iframe)로 끼워 넣고 읽는 법을 붙인다.
지도 화면 자체는 supply-map/fetch_data.py 가 docs/supply/ 에 복사해 둔 사본이다.

    python memory-cycle/supply_tab.py     # 이미 만들어진 페이지 두 벌에 탭을 넣거나 문구를 고쳐 넣는다

전체 빌드(cycle_model.py)는 panel_html() 을 불러 같은 탭을 만든다.
경량 갱신(update_view.py)은 <!--cv:…--> 구역만 바꾸므로 이 탭은 그대로 남는다.
"""
from __future__ import annotations

import os
import re
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
KEY, LABEL = "supply", "매물 지도"
TARGETS = [(os.path.join(ROOT, "docs", "memory.html"), True),
           (os.path.join(BASE, "memory_cycle.html"), False)]
_UL = "margin:0;padding-left:18px;font-size:13.5px;line-height:1.75;color:var(--ink2)"
_P = "font-size:14px;line-height:1.7;color:var(--ink2);margin:8px 0 0"


def panel_html(public: bool) -> str:
    src = "supply/index.html" if public else "../supply-map/supply_map.html"
    return f"""<h2>매물 지도 <span class='mut'>— 삼성전자·SK하이닉스, 누가 얼마에 사서 아직 들고 있나</span></h2>
<div class='cv'>
<h3>무엇을 보는 화면인가</h3>
<p style="{_P}">보통의 매물대는 지난 거래량을 가격대별로 쌓기만 한다. 그래서 이미 팔고 나간 물량이나 회사가 자사주로 사들여 없앤 물량까지
아직 남은 매물처럼 보인다. 이 지도는 날마다 <b>손이 바뀐 만큼 옛 물량을 덜어 내고, 자사주 매입분은 아예 빼서</b>
지금 실제로 남아 있을 법한 물량만 가격대별로 보여 준다.</p>
<h3>읽는 법</h3>
<ul style="{_UL}">
<li><b>색 지도</b> — 색이 진할수록 그 가격에 산 주식이 그날 많이 남아 있다. 파란색은 그날 주가보다 비싸게 사서 물려 있는 물량, 빨간색은 이익인 물량이다.</li>
<li><b>오른쪽 막대</b> — 지금 남은 매물이 어느 가격대에 몰려 있는지다. 검은 선은 보통의 매물대로, 막대가 선보다 짧은 가격대는 그만큼 이미 소화됐다는 뜻이다.</li>
<li><b>투자자별 평균 단가</b> — 외국인·기관·개인이 평균 얼마에 들고 있는지 추정한 선이다. 주가가 선 위에 있으면 그 투자자는 평균적으로 이익, 아래면 손해다.</li>
<li><b>가정 바꿔 보기</b> — 거래량 중 진짜 손바뀜 비율과 누가 먼저 팔았는지에 따라 숫자가 꽤 달라진다. 숫자 하나보다 <b>범위</b>와 <b>지난달과 달라진 방향</b>을 본다.</li>
</ul>
</div>
<iframe id="supply-frame" title="매물+회전율 지도" data-src="{src}?embed=1"
 style="display:block;width:100%;height:2600px;border:0;margin-top:14px"></iframe>
<p class='note'>누가 얼마에 사서 들고 있는지는 공개되지 않으므로 모두 <b>추정</b>이다. 사고팔 신호가 아니라 상황을 보는 지도로 쓴다.
자세한 가정과 계산 방법은 지도 맨 아래 ‘읽기 전에 알아둘 점’에 있다. 매주 월요일 아침에 지난주 마지막 거래일 종가까지 갱신하며, 기준일은 지도 제목의 마지막 날짜다.
<a href="{src}" target="_blank" rel="noopener">새 창에서 크게 보기</a></p>
<script>(function(){{var p=document.getElementById('p-{KEY}'),f=document.getElementById('supply-frame');
function go(){{if(!p||f.getAttribute('src'))return;if(!document.documentElement.classList.contains('js')||p.classList.contains('on')){{f.style.opacity=0;f.addEventListener('load',function(){{f.style.opacity=1;}});f.src=f.dataset.src;}}}}
if(p)new MutationObserver(go).observe(p,{{attributes:true,attributeFilter:['class']}});
if(document.readyState!=='loading')go();else document.addEventListener('DOMContentLoaded',go);}})();</script>"""


def button() -> str:
    return (f'<button role="tab" id="t-{KEY}" data-tab="{KEY}" aria-controls="p-{KEY}" '
            f'aria-selected="false" tabindex="-1">{LABEL}</button>')


def panel(public: bool) -> str:
    return (f'<div class="panel" role="tabpanel" id="p-{KEY}" aria-labelledby="t-{KEY}">'
            f'{panel_html(public)}<!--/{KEY}--></div>\n')


def patch(page: str, public: bool) -> str | None:
    """이미 만들어진 페이지에 탭을 넣는다(있으면 새 문구로 교체). 넣을 자리를 못 찾으면 None."""
    page = re.sub(r'<button role="tab" id="t-%s".*?</button>' % KEY, "", page, count=1, flags=re.S)
    page = re.sub(r'<div class="panel" role="tabpanel" id="p-%s".*?<!--/%s--></div>\n' % (KEY, KEY), "", page, count=1, flags=re.S)
    nav_at, panel_at = '<button role="tab" id="t-compass"', '<div class="panel" role="tabpanel" id="p-compass"'
    if page.count(nav_at) != 1 or page.count(panel_at) != 1:
        return None
    return page.replace(nav_at, button() + nav_at).replace(panel_at, panel(public) + panel_at)


def main() -> int:
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    for path, public in TARGETS:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        new = patch(old, public)
        name = os.path.relpath(path, ROOT)
        if new is None:
            print(f"[오류] {name}: 탭을 넣을 자리(나침반 탭)를 찾지 못했습니다")
            return 1
        if new == old:
            print(f"[{name}] 바뀐 것 없음")
            continue
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        print(f"[{name}] '{LABEL}' 탭 반영")
    return 0


if __name__ == "__main__":
    sys.exit(main())
