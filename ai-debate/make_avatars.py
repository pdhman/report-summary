# -*- coding: utf-8 -*-
"""AI 토론 등장인물 아바타(SVG) 생성 → docs/assets/debate/<키>.svg

사용법:  python ai-debate/make_avatars.py
등장인물을 바꾸거나 늘릴 때 AVATARS 에 한 줄 추가하고 다시 실행한다.
그림은 직접 그린 단순 도형(원·곡선)이라 저작권 걱정이 없다. 얼굴 틀은 같고
머리 모양·소품·배경색으로 구분한다.
"""
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "debate"
INK = "#2b2b33"

# 키: (배경, 옷, 피부, 머리색, 머리 모양, 소품)
AVATARS = {
    "harin":  ("#eadcf7", "#b07cd8", "#f8dcc6", "#3b2f2f", "bob",   "spark"),    # 질문자: 단발 + 반짝(궁금)
    "doyun":  ("#dbe8fd", "#4f8ef7", "#f1c9a5", "#1f2430", "short", "glasses"),  # 실적: 짧은 머리 + 안경
    "seojin": ("#d8f0e6", "#2fa87a", "#f6d3b8", "#5a3d2b", "bun",   "brow"),     # 수급: 올림머리 + 의심하는 눈썹
    "minjae": ("#fbecd0", "#e0a030", "#eec39d", "#2d2a26", "curly", "none"),     # 가격: 곱슬머리
    "yuna":   ("#fadede", "#e06a6a", "#f5d0b5", "#4a2c2a", "long",  "earring"),  # 정책·금리: 긴 머리 + 귀걸이
}

BACK = {   # 얼굴 뒤에 깔리는 머리
    "bob":   '<path d="M16.5 28C16.5 15 24 8.5 32 8.5S47.5 15 47.5 28V39c0 2.5-2 4-4.5 4H21c-2.5 0-4.5-1.5-4.5-4z"/>',
    "long":  '<path d="M16.5 28C16.5 15 24 8.5 32 8.5S47.5 15 47.5 28V54c0 2-2 3-4 3H20.5c-2 0-4-1-4-3z"/>',
    "bun":   '<circle cx="32" cy="8.5" r="5.5"/>',
    "short": "",
    "curly": "",
}
FRONT = {  # 얼굴 위에 얹는 앞머리
    "bob":   '<path d="M19.5 27C19.5 17 25.5 12.5 32 12.5S44.5 17 44.5 27C40.5 22.5 36.5 20.5 32 20.5S23.5 22.5 19.5 27z"/>',
    "long":  '<path d="M32 12.5C25.5 12.5 19.5 17.5 19.5 28.5C24 24.5 29 20.5 32 14.5C35 20.5 40 24.5 44.5 28.5C44.5 17.5 38.5 12.5 32 12.5z"/>',
    "bun":   '<path d="M19.5 27.5C18.5 16.5 25 11.5 32 11.5S45.5 16.5 44.5 27.5C42.5 22.5 40 19.5 36 18.5C32 22.5 26 25 19.5 27.5z"/>',
    "short": '<path d="M19.5 26.5C18.5 15.5 25 10.5 32 10.5S45.5 15.5 44.5 26.5C42.5 21 38 18 32 18S21.5 21 19.5 26.5z"/>',
    "curly": ('<circle cx="21.5" cy="22.5" r="4.5"/><circle cx="24" cy="17" r="5.2"/>'
              '<circle cx="29.5" cy="13.5" r="5.5"/><circle cx="35.5" cy="13.5" r="5.5"/>'
              '<circle cx="40.5" cy="17" r="5.2"/><circle cx="42.8" cy="22.5" r="4.5"/>'),
}
PROPS = {
    "none": "",
    "glasses": (f'<g fill="none" stroke="{INK}" stroke-width="1.3">'
                '<circle cx="27" cy="29.5" r="3.8"/><circle cx="37" cy="29.5" r="3.8"/>'
                '<path d="M30.8 29.5h2.4"/></g>'),
    "brow": (f'<g fill="none" stroke="{INK}" stroke-width="1.3" stroke-linecap="round">'
             '<path d="M24.5 25.8L29.5 24.6"/><path d="M34.5 25.2L39.5 25.2"/></g>'),
    "spark": ('<path d="M51 13l1.3 3.2 3.2 1.3-3.2 1.3L51 22l-1.3-3.2-3.2-1.3 3.2-1.3z" fill="#b07cd8"/>'),
    "earring": '<circle cx="20.3" cy="35" r="1.5" fill="#e9b949"/><circle cx="43.7" cy="35" r="1.5" fill="#e9b949"/>',
}


def svg(key):
    bg, cloth, skin, hair, style, prop = AVATARS[key]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-hidden="true">',
        f'<rect width="64" height="64" fill="{bg}"/>',
        f'<g fill="{hair}">{BACK[style]}</g>',
        f'<path d="M11 64C11 51 21 46.5 32 46.5S53 51 53 64z" fill="{cloth}"/>',
        f'<rect x="28" y="38" width="8" height="10.5" rx="3" fill="{skin}"/>',
        '<path d="M28 43.5c2.5 2 5.5 2 8 0v2.5c-2.5 2-5.5 2-8 0z" fill="#000" opacity=".1"/>',
        f'<ellipse cx="32" cy="28.5" rx="12.2" ry="13" fill="{skin}"/>',
        f'<g fill="{hair}">{FRONT[style]}</g>',
        f'<circle cx="27" cy="29.5" r="1.5" fill="{INK}"/><circle cx="37" cy="29.5" r="1.5" fill="{INK}"/>',
        '<circle cx="23.8" cy="33.5" r="2.2" fill="#f08a8a" opacity=".35"/>'
        '<circle cx="40.2" cy="33.5" r="2.2" fill="#f08a8a" opacity=".35"/>',
        f'<path d="M28.5 35c2 2 5 2 7 0" fill="none" stroke="{INK}" stroke-width="1.3" stroke-linecap="round"/>',
        PROPS[prop],
        "</svg>",
    ]
    return "".join(parts)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for key in AVATARS:
        (OUT / f"{key}.svg").write_text(svg(key), encoding="utf-8")
    print(f"아바타 {len(AVATARS)}개 생성: {OUT}")


if __name__ == "__main__":
    main()
