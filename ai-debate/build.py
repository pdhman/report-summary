# -*- coding: utf-8 -*-
"""AI 토론 한 편 만들기: 대본(JSON) 검증 → 채팅 화면(HTML) 생성.

사용법:  python ai-debate/build.py 2026-12-22
  1) debates/<날짜>.json 을 읽는다 (등장인물 · 조사 메모 facts · 대화 messages).
  2) 검증: 말풍선에 나온 숫자가 그 말풍선이 근거로 든 조사 메모에 실제로 있는지 확인한다.
     하나라도 없으면 화면을 만들지 않고 멈춘다(숫자를 지어내는 것을 막는 장치).
  3) out/<날짜>.html 로 채팅 화면을 만든다(파일 하나로 열림).
"""
import io
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent

# 날짜·기간 표기는 숫자 검증에서 뺀다 (12/21, 12월 1~20일, 2027년, 3분기, 1~10일 …)
DATE_PATTERNS = [
    r"\d{1,2}/\d{1,2}",
    r"\d{1,2}:\d{2}",
    r"\d+월(\s*\d+(~\d+)?일)?",
    r"\d+~\d+일",
    r"\d+년",
    r"\d+분기",
]
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers(text, strip_dates):
    if strip_dates:
        for p in DATE_PATTERNS:
            text = re.sub(p, " ", text)
    out = set()
    for tok in NUM.findall(text):
        try:
            out.add(float(tok.replace(",", "")))
        except ValueError:
            pass
    return out


def expand_ranges(text):
    # "33~35%" 같은 범위는 양 끝 숫자를 각각 확인한다
    return text.replace("~", " ")


def previous_topic(day):
    """day 바로 앞 대본의 (날짜, topic). 없으면 (None, None)."""
    prev = sorted(p for p in (BASE / "debates").glob("20??-??-??.json") if p.stem < day)
    if not prev:
        return None, None
    try:
        return prev[-1].stem, json.loads(prev[-1].read_text(encoding="utf-8")).get("topic")
    except Exception:
        return prev[-1].stem, None


def verify(d):
    errors = []
    topic = (d.get("topic") or "").strip()
    if not topic:
        errors.append("topic(분야 꼬리표) 없음 — README '주제 고르기' 4번")
    elif len(topic) > 12:
        errors.append(f"topic '{topic}' 이 12자를 넘음")
    else:
        pday, ptopic = previous_topic(d.get("date", ""))
        if ptopic and ptopic.strip() == topic:
            errors.append(f"topic '{topic}' 이 직전 토론({pday})과 같음 — 다른 분야에서 고른다(README '주제 고르기')")
    facts, people = d["facts"], d["personas"]
    for fid, f in facts.items():
        if f.get("owner") not in people:
            errors.append(f"조사 메모 {fid}: 담당자 '{f.get('owner')}' 가 등장인물에 없음")
        if not f.get("source"):
            errors.append(f"조사 메모 {fid}: 출처 없음")

    def check(label, text, cited):
        missing_ids = [c for c in cited if c not in facts]
        if missing_ids:
            errors.append(f"{label}: 없는 조사 메모 {missing_ids}")
            return
        allowed = set()
        for c in cited:
            allowed |= numbers(facts[c]["text"], strip_dates=False)
        for n in sorted(numbers(expand_ranges(text), strip_dates=True)):
            if n not in allowed:
                errors.append(f"{label}: 숫자 {n:g} 이(가) 근거 {cited} 에 없음 → \"{text[:40]}…\"")

    for i, m in enumerate(d["messages"], 1):
        if m["who"] not in people:
            errors.append(f"말풍선 {i}: 등장인물 '{m['who']}' 없음")
        check(f"말풍선 {i}({m['who']})", m["text"], m.get("facts", []))
    w = d.get("wrapup")
    if w:
        body = " ".join([w.get("clash", ""), w.get("agree", "")] + w.get("watch", []))
        check("정리 카드", body, w.get("facts", []))
    return errors


TEMPLATE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #f3f4f7; --panel: #ffffff; --line: #e1e4ea; --text: #1c2030; --muted: #6b7386;
    --bubble: #ffffff; --ask: #fff4cf; --ask-line: #ecd98a; --chip: #eef1f6; --accent: #c98a00;
    --fact: #f7f8fb;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #101218; --panel: #171a22; --line: #272b37; --text: #e9ebf1; --muted: #8e96a8;
      --bubble: #1d212b; --ask: #2d2a1c; --ask-line: #4d4520; --chip: #222632; --accent: #f2c230;
      --fact: #141720;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text);
    font-family: "Pretendard", "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif;
    font-size: 15px; line-height: 1.6; word-break: keep-all; overflow-wrap: anywhere; }
  .wrap { max-width: 600px; margin: 0 auto; min-height: 100vh; background: var(--panel);
    border-left: 1px solid var(--line); border-right: 1px solid var(--line); }
  header { position: sticky; top: 0; z-index: 5; background: var(--panel);
    border-bottom: 1px solid var(--line); padding: 14px 18px 12px; }
  header h1 { margin: 0; font-size: 17px; line-height: 1.4; }
  header .sub { color: var(--muted); font-size: 12.5px; margin-top: 2px; }
  .question { margin: 14px 16px 0; padding: 11px 14px; border-radius: 12px; background: var(--chip);
    font-weight: 700; }
  .question small { display: block; font-weight: 500; color: var(--muted); font-size: 12px; }
  .cast { display: flex; flex-wrap: wrap; gap: 6px; margin: 12px 16px 0; }
  .cast span { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px 4px 5px;
    border-radius: 999px; background: var(--chip); font-size: 12.5px; }
  .dot { width: 18px; height: 18px; border-radius: 50%; display: inline-block; flex: none; }
  .datechip { text-align: center; margin: 18px 0 6px; }
  .datechip span { background: var(--chip); color: var(--muted); font-size: 12px;
    padding: 3px 12px; border-radius: 999px; }
  .chat { padding: 4px 16px 8px; }
  .msg { display: flex; gap: 10px; margin: 16px 0; align-items: flex-start; }
  .msg.right { flex-direction: row-reverse; }
  .avatar { width: 38px; height: 38px; border-radius: 50%; flex: none; color: #fff; font-weight: 700;
    display: flex; align-items: center; justify-content: center; font-size: 15px; }
  .body { max-width: 82%; min-width: 0; }
  .msg.right .body { display: flex; flex-direction: column; align-items: flex-end; }
  .who { font-size: 13px; font-weight: 700; margin-bottom: 4px; }
  .who em { font-style: normal; font-weight: 500; color: var(--muted); margin-left: 6px; font-size: 12px; }
  .bubble { background: var(--bubble); border: 1px solid var(--line); border-radius: 4px 16px 16px 16px;
    padding: 10px 14px; }
  .msg.right .bubble { background: var(--ask); border-color: var(--ask-line);
    border-radius: 16px 4px 16px 16px; }
  .src { margin-top: 6px; }
  .src button { font: inherit; font-size: 12px; color: var(--accent); background: var(--chip);
    border: 0; border-radius: 999px; padding: 3px 11px; cursor: pointer; font-weight: 700; }
  .src button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .facts { display: none; margin-top: 6px; background: var(--fact); border: 1px dashed var(--line);
    border-radius: 10px; padding: 8px 12px; font-size: 13px; text-align: left; }
  .facts.open { display: block; }
  .facts p { margin: 4px 0; }
  .facts .from { color: var(--muted); font-size: 11.5px; display: block; }
  .wrapup { margin: 20px 16px; padding: 14px 16px; border: 1px solid var(--line); border-radius: 14px;
    background: var(--fact); }
  .wrapup h2 { margin: 0 0 8px; font-size: 15px; }
  .wrapup h3 { margin: 12px 0 2px; font-size: 12.5px; color: var(--muted); font-weight: 700; }
  .wrapup p { margin: 0; }
  .wrapup ul { margin: 2px 0 0; padding-left: 18px; }
  footer { padding: 4px 18px 28px; color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1 id="title"></h1>
    <div class="sub" id="sub"></div>
  </header>
  <div class="question"><small>오늘의 질문</small><span id="question"></span></div>
  <div class="cast" id="cast"></div>
  <div class="datechip"><span id="date"></span></div>
  <div class="chat" id="chat"></div>
  <div class="wrapup" id="wrapup"></div>
  <footer>AI가 조사 메모를 바탕으로 쓴 토론입니다. 숫자는 말풍선 아래 '근거'에서 확인할 수 있습니다.
    투자 권유가 아니며, 판단과 책임은 투자자 본인에게 있습니다.</footer>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  var D = JSON.parse(document.getElementById('data').textContent);
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  document.getElementById('title').textContent = D.title;
  document.getElementById('sub').textContent = '토론 끝 · 대화 ' + D.messages.length + '개 · ' + D.as_of;
  document.getElementById('question').textContent = D.question;
  document.getElementById('date').textContent = D.date.replace(/-/g, '.');

  var cast = document.getElementById('cast');
  Object.keys(D.personas).forEach(function (k) {
    var p = D.personas[k], s = el('span');
    var dot = el('i', 'dot'); dot.style.background = p.color;
    s.appendChild(dot);
    s.appendChild(document.createTextNode(p.name + ' · ' + p.role));
    s.title = p.desc;
    cast.appendChild(s);
  });

  var chat = document.getElementById('chat');
  D.messages.forEach(function (m, i) {
    var p = D.personas[m.who];
    var row = el('div', 'msg' + (p.side === 'right' ? ' right' : ''));
    var av;
    if (p.avatar) {   // 미리보기는 ai-debate/out/ 에서 열리므로 사이트 그림을 상대 경로로 읽는다
      av = el('img', 'avatar'); av.src = '../../docs/assets/debate/' + p.avatar + '.svg'; av.alt = '';
    } else {
      av = el('div', 'avatar', p.name.charAt(0));
    }
    av.style.background = p.color;
    var body = el('div', 'body');
    var who = el('div', 'who', p.name);
    who.appendChild(el('em', null, p.role));
    body.appendChild(who);
    body.appendChild(el('div', 'bubble', m.text));
    if (m.facts && m.facts.length) {
      var src = el('div', 'src');
      var btn = el('button', null, '근거 ' + m.facts.length + '개 보기');
      var box = el('div', 'facts'); box.id = 'facts-' + i;
      btn.setAttribute('aria-expanded', 'false');
      btn.setAttribute('aria-controls', box.id);
      m.facts.forEach(function (id) {
        var f = D.facts[id], line = el('p', null, f.text);
        line.appendChild(el('span', 'from', '출처: ' + f.source + ' · 조사: ' + D.personas[f.owner].name));
        box.appendChild(line);
      });
      btn.addEventListener('click', function () {
        var open = box.classList.toggle('open');
        btn.setAttribute('aria-expanded', open ? 'true' : 'false');
        btn.textContent = open ? '근거 접기' : '근거 ' + m.facts.length + '개 보기';
      });
      src.appendChild(btn);
      body.appendChild(src);
      body.appendChild(box);
    }
    row.appendChild(av); row.appendChild(body);
    chat.appendChild(row);
  });

  var w = D.wrapup, box = document.getElementById('wrapup');
  if (!w) { box.style.display = 'none'; return; }
  box.appendChild(el('h2', null, '오늘 토론 정리'));
  box.appendChild(el('h3', null, '맞선 지점'));
  box.appendChild(el('p', null, w.clash));
  box.appendChild(el('h3', null, '의견이 모인 점'));
  box.appendChild(el('p', null, w.agree));
  box.appendChild(el('h3', null, '다음에 볼 것'));
  var ul = el('ul');
  w.watch.forEach(function (t) { ul.appendChild(el('li', null, t)); });
  box.appendChild(ul);
})();
</script>
</body>
</html>
"""


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    if len(sys.argv) < 2:
        print("사용법: python ai-debate/build.py <날짜>   예) 2026-12-22")
        return 2
    day = sys.argv[1]
    src = BASE / "debates" / f"{day}.json"
    d = json.loads(src.read_text(encoding="utf-8"))

    errors = verify(d)
    if errors:
        print(f"검증 실패 {len(errors)}건 — 화면을 만들지 않았습니다.")
        for e in errors:
            print("  -", e)
        return 1
    cited = sum(1 for m in d["messages"] if m.get("facts"))
    print(f"검증 통과: 말풍선 {len(d['messages'])}개 중 숫자 근거가 붙은 {cited}개 모두 조사 메모와 일치")

    data = json.dumps(d, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.replace("__TITLE__", d["title"]).replace("__DATA__", data)
    out = BASE / "out" / f"{day}.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print("화면 생성:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
