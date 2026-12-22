# -*- coding: utf-8 -*-
"""AI 토론 게시: 대본 검증 → 공개용 데이터 → 뉴스 '💬 토론' 탭 + 홈 카드 다시 만들기.

사용법:  python ai-debate/publish.py 2026-12-22          # 검증 + 공개 데이터 + 페이지 재생성
        python ai-debate/publish.py 2026-12-22 --check   # 검증만(아무것도 쓰지 않음)

  1) ai-debate/debates/<날짜>.json 검증 (build.verify — 말풍선 숫자가 근거 메모에 있는지).
     실패하면 아무것도 쓰지 않고 종료 코드 1 → 사이트에는 직전 토론이 그대로 남는다.
  2) 공개 금지 항목 점검: PC 안 파일 경로(file)는 빼고, 색상 값·출처 표기를 확인한다.
  3) docs/data/debate/<날짜>.json 저장 → make_brief.build() · make_summary.build().
커밋·푸시는 하지 않는다(부르는 쪽이 한다).
"""
import io
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import build as debate_build   # noqa: E402  (ai-debate/build.py)

# 공개 페이지에 나가면 안 되는 흔적: PC 경로·파일 확장자
_PRIVATE = re.compile(r"[A-Za-z]:\\|\.(?:js|json|csv|xlsx|py)\b|/data/")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def to_public(d):
    """대본 → 공개용. 조사 메모의 file(PC 안 경로)을 뺀다."""
    out = {k: d[k] for k in ("date", "as_of", "topic", "title", "question") if k in d}
    out["personas"] = d["personas"]
    used = {f for m in d["messages"] for f in m.get("facts", [])}
    out["facts"] = {fid: {"owner": f["owner"], "text": f["text"], "source": f["source"]}
                    for fid, f in d["facts"].items() if fid in used}
    out["messages"] = [{"who": m["who"], "text": m["text"], "facts": m.get("facts", [])}
                       for m in d["messages"]]
    if d.get("wrapup"):
        out["wrapup"] = {k: v for k, v in d["wrapup"].items() if k != "facts"}
    return out


def public_errors(pub):
    errors = []
    for key, p in pub["personas"].items():
        if not _COLOR.match(p.get("color", "")):
            errors.append(f"등장인물 {key}: 색상 값이 #RRGGBB 형식이 아님")
        av = p.get("avatar")
        if av and not (ROOT / "docs" / "assets" / "debate" / f"{av}.svg").exists():
            errors.append(f"등장인물 {key}: 아바타 그림 docs/assets/debate/{av}.svg 없음 (ai-debate/make_avatars.py)")
    blob = json.dumps(pub, ensure_ascii=False)
    for m in _PRIVATE.finditer(blob):
        errors.append(f"공개 데이터에 PC 경로·파일명 흔적: …{blob[max(0, m.start() - 25):m.end() + 5]}…")
    return errors


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    check_only = "--check" in sys.argv
    if not args:
        print("사용법: python ai-debate/publish.py <날짜> [--check]")
        return 2
    day = args[0]
    d = json.loads((HERE / "debates" / f"{day}.json").read_text(encoding="utf-8"))
    if d.get("date") != day:
        print(f"검증 실패: 파일 날짜({day})와 대본 date({d.get('date')})가 다름")
        return 1

    errors = debate_build.verify(d)
    pub = to_public(d)
    errors += public_errors(pub)
    if errors:
        print(f"검증 실패 {len(errors)}건 — 게시하지 않았습니다.")
        for e in errors:
            print("  -", e)
        return 1
    print(f"검증 통과: 말풍선 {len(d['messages'])}개, 조사 메모 {len(pub['facts'])}개")
    if check_only:
        return 0

    out = ROOT / "docs" / "data" / "debate" / f"{day}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pub, ensure_ascii=False, indent=1), encoding="utf-8")
    print("공개 데이터:", out.relative_to(ROOT))

    import make_brief
    import make_summary
    make_brief.build()
    make_summary.build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
