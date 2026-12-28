# 저장소 안내 (Claude 세션용)

- **원칙 문서(먼저 읽기)**: 화면·글을 만들거나 고칠 때, 예약 작업·git 작업을 할 때, 무엇을 공개할지 판단할 때는
  [principles/PRODUCT.md](principles/PRODUCT.md)(공개 범위·일하는 방식) · [principles/DESIGN.md](principles/DESIGN.md)(색·틀·말투) ·
  [principles/SECURITY.md](principles/SECURITY.md)(지킬 것·git 안전 규칙)를 먼저 읽는다. 이 저장소는 공개다.

- **메모리 사이클 업데이트**: 사용자가 "Memory Cycle Watch" 글을 붙여넣고 업데이트를 요청하면
  [memory-cycle/UPDATE.md](memory-cycle/UPDATE.md) 절차를 따른다. 원문 확인 후 반영이 원칙이고,
  PC 가 꺼져 있는 클라우드 세션에서도 판정·해설은 갱신할 수 있다(차트는 PC 전용).
- **종목 리서치 PPT 게시**: 사용자가 "종목 리서치 PPT 올려줘"라고 하면 [종목 리서치/README.md](종목 리서치/README.md) 1절대로
  pptx_to_text → 공개 본문(docs/thesis/<code>.md) + 가격 레벨(docs/thesis/private/, git 제외) → publish_thesis.py → 커밋.
  공시 알림(매일 08:20 DM)을 받고 고칠 때는 README 2절(해당 STEP 만 수정, date·base_* 갱신).
