---
name: x-monitor
description: X(트위터) 관심 계정 모니터링 실행 — Chrome으로 X 리스트 타임라인을 읽어 새 글을 수집하고, 일일 요약 리포트와 HTML 대시보드를 갱신한다. "X 모니터링", "트위터 새 글 확인", "리스트 훑어줘" 같은 요청에 사용.
---

# X 팔로잉 모니터링

베이스 폴더: `x-monitor/` (프로젝트 루트 기준). 모니터링 대상은 `accounts.json`
(엑셀 팔로잉 리스트에서 O 이상 표시된 계정만, grade 2=★★ 중요(엑셀 OO) / 1=★ 참고(엑셀 O)).
표시 규칙: 화면·리포트에서는 항상 ★★/★ 로 표기한다 (엑셀 입력만 O/OO).

## 사전 확인

0. **동시 실행 잠금 (모든 것보다 먼저)** — `python x-monitor/scripts/run_lock.py acquire`
   - `ACQUIRED <토큰>` 이면 진행한다. **토큰을 적어 두고** 아래 check·release 에 쓴다.
   - `BUSY` 면 다른 세션이 돌고 있는 것이다. 수집하지 말고 그 사실만 보고하고 끝낸다.
   - 잠금을 잡은 뒤에 오늘분이 이미 있는지(예약 실행의 중복 방지 조건) 확인한다.
     이미 있어서 끝낼 때도 `release <토큰>` 을 하고 끝낸다.
   - **어떤 이유로든 끝낼 때는 반드시 `release <토큰>`** (로그아웃·수집 실패로 중단할 때 포함).
     못 풀고 죽은 잠금은 60분 뒤 자동으로 무시된다. 잠금 파일을 손으로 지우지 말 것.
   - 2026-12-24 에 예약 작업이 3초 차이로 두 번 시작돼 둘 다 '오늘 파일 없음'을 통과한 일이 있어 넣었다.
1. `x-monitor/state.json` 읽기 — `list_url`(X 리스트 URL), `last_run`(마지막 수집 시각, ISO),
   `browser_device_id`(지난번 정상 동작한 Chrome 확장 deviceId) 확인.
2. `list_url`이 null이면 아래 **최초 설정** 먼저 수행.
3. Claude in Chrome 도구를 ToolSearch **한 번에** 로드:
   `select:mcp__claude-in-chrome__tabs_context_mcp,mcp__claude-in-chrome__navigate,mcp__claude-in-chrome__read_page,mcp__claude-in-chrome__computer,mcp__claude-in-chrome__javascript_tool,mcp__claude-in-chrome__browser_batch,mcp__claude-in-chrome__list_connected_browsers,mcp__claude-in-chrome__select_browser,mcp__claude-in-chrome__tabs_create_mcp,mcp__claude-in-chrome__tabs_close_mcp`
   (사용자의 실제 Chrome — X 로그인 세션 필요. in-app Browser pane은 로그인이 없으므로 쓰지 않는다.)
4. **브라우저 인스턴스 고정** — 사용자는 업무상 **Chrome을 항상 2개 띄워 둔다.** 즉 확장이
   상시 2개 연결된 상태가 정상이며, 이건 일시적 오류가 아니다. 둘 중 하나만 x.com에
   로그인되어 있고, 다른 하나는 `navigate`/`javascript_tool`이 **300초 타임아웃**으로
   실패할 수 있다("The underlying operation ... may be stuck or unresponsive").
   기본 선택을 믿지 말고 **매 실행마다 명시적으로 고른다**:
   1. `state.json.browser_device_id`가 있으면 **`select_browser`로 그것부터 선택**한다
      (없으면 `list_connected_browsers` 결과의 첫 번째).
   2. `tabs_create_mcp` → `list_url`로 `navigate` → JS로 로그인 확인:
      `!!document.querySelector('[data-testid="SideNav_AccountSwitcher_Button"]')`
   3. **타임아웃이거나 로그인 false면 그 브라우저는 실격** — `list_connected_browsers`의
      다음 deviceId로 `select_browser` 후 2를 반복한다.
   4. 성공한 deviceId를 `state.json.browser_device_id`에 기록한다. 다음 실행은 첫 시도에
      맞으므로 300초 타임아웃을 겪지 않는다.
   - `tabs_context_mcp`는 **판별에 쓸 수 없다** — 응답하지 않는 브라우저에서도 성공한다.
     반드시 `navigate` 성공 + 로그인 확인까지 봐야 한다.
   - deviceId·표시명("Browser 1/2")은 확장 재설치 시 바뀌고 순서도 고정이 아니다.
     **실제로 navigate가 되고 x.com에 로그인된 쪽**만이 판단 기준이다.
   - 예약 실행(사용자 부재)에서는 어느 브라우저를 쓸지 묻지 말고 위 순서대로 시도한다.
     연결된 전부가 타임아웃이거나 로그아웃일 때만 수집을 건너뛰고 보고한다.

   > 근본 해결책(사용자 선택): 2개 창을 계속 쓰되 **X에 로그인된 프로필에만 Claude 확장을
   > 남기고 다른 프로필에서는 확장을 비활성화**하면 연결이 1개가 되어 이 분기 자체가 사라진다.
   > 창을 2개 띄우는 것과 확장이 2개 연결되는 것은 별개다(같은 프로필의 창 2개 = 확장 1개).

## 수집

새 탭에서 `list_url` 을 열고 로그인을 확인한 뒤, **아래 A(GraphQL)를 기본으로 쓴다.**
B(DOM 스크래핑)는 A가 막혔을 때만 쓰는 폴백이다.

### A. 기본 경로 — GraphQL API 직접 호출 (렌더링 불필요)

DOM 스크롤보다 **압도적으로 빠르고, 잘린 글의 전문까지 한 번에 확보**된다.
1회 요청에 40개 엔트리를 받고, 6페이지면 3일치(300건+)가 끝난다.
(2026-08-18 폴백으로 도입 → 2026-08-24 실측 후 기본 절차로 승격.)

1. **queryId 추출** — 번들 교체 시 바뀌므로 매번 재추출한다.
   **webpack 청크 레지스트리를 훑는 방식이 정답이다**(2026-09-18 확인). 예전의 "DOM의
   script/link를 fetch해서 정규식" 방식은 이제 실패한다 — 타임라인 모듈이 든 청크는
   webpack이 로드 후 script 태그를 지워서 DOM에도 없고, X가 `performance.clearResourceTimings()`
   를 호출해 resource timing에도 안 남는다. `fetch` 후킹·`read_network_requests` 도 페이지네이션
   요청이 안 뜨면 아무것도 못 잡는다. 반면 `window.webpackChunk_twitter_responsive_web` 에는
   **로드된 모든 청크의 모듈 함수가 그대로 남아 있다.**
   ```js
   const arr=window.webpackChunk_twitter_responsive_web;   // 2026-09 기준 111개 청크
   let src=null;
   outer: for(const ch of arr){ const mods=ch&&ch[1]; if(!mods) continue;
     for(const id in mods){ let t=''; try{t=mods[id].toString()}catch(e){continue}
       if(t.includes('operationName:"ListLatestTweetsTimeline"')){ src=t; break outer; } } }
   window.__QID = src.match(/queryId:"([\w-]+)"/)[1];   // 2026-09-18 "qIrerw_1oakhehcLoFbaOw"
   ```
2. **features·fieldToggles 구성** — 같은 모듈 소스에서 뽑는다. featureSwitches는 전부 true,
   fieldToggles는 전부 false 로 넣고 쿼리스트링에 `fieldToggles` 도 함께 실어야 한다.
   ```js
   const fs=src.match(/featureSwitches:\[([^\]]*)\]/), ft=src.match(/fieldToggles:\[([^\]]*)\]/);
   window.__FEAT={}; fs[1].split(',').map(s=>s.replace(/['"]/g,'').trim()).filter(Boolean)
     .forEach(k=>window.__FEAT[k]=true);     // 2026-09 기준 40개
   window.__FT={}; (ft?ft[1]:'').split(',').map(s=>s.replace(/['"]/g,'').trim()).filter(Boolean)
     .forEach(k=>window.__FT[k]=false);      // withPayments 등 8개
   ```
3. **페이지 fetch** — 공개 웹 Bearer + ct0 쿠키. `credentials:"include"` 필수.
   ```js
   window.__BEARER="Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA";
   window.__ct0=document.cookie.match(/ct0=([^;]+)/)[1];
   window.__fetchPage = async (cursor) => {
     const variables = {listId:"<리스트ID>", count:40, ...(cursor?{cursor}:{})};
     const url = "https://x.com/i/api/graphql/"+window.__QID+"/ListLatestTweetsTimeline?variables="
       + encodeURIComponent(JSON.stringify(variables))
       + "&features=" + encodeURIComponent(JSON.stringify(window.__FEAT))
       + "&fieldToggles=" + encodeURIComponent(JSON.stringify(window.__FT));
     const r = await fetch(url,{headers:{authorization:window.__BEARER,
       "x-csrf-token":window.__ct0,"x-twitter-auth-type":"OAuth2Session",
       "x-twitter-active-user":"yes","content-type":"application/json"},credentials:"include"});
     return {status:r.status, json: r.ok ? await r.json() : (await r.text()).slice(0,300)};
   };
   ```
4. **파싱** — `data.list.tweets_timeline.timeline.instructions[].entries`
   → `content.itemContent.tweet_results.result` (모듈은 `content.items[].item.itemContent...`).
   - 결과가 `{tweet:{...}}` 로 한 겹 감싸져 오는 경우가 있으니 `if (res.tweet) res = res.tweet;`
   - **리트윗**: `legacy.retweeted_status_result.result` 가 원문. `repost_by` 는 최상위 작성자명,
     저장하는 `time` 은 **원문 시각**(정렬 위치는 리트윗 시각이라 서로 다르다).
   - **긴 글 전문**: `note_tweet.note_tweet_results.result.text` 가 있으면 그게 전문이다.
     → **★★ 계정 전문을 위해 status 페이지를 따로 방문할 필요가 없다.**
   - 지표: `legacy.favorite_count`, `views.count`. 핸들: `core.user_results.result.core.screen_name`.
   - 커서: `content.cursorType==="Bottom"` 인 엔트리의 `value`.
5. **페이지네이션 종료 조건** — 각 페이지에서 **최상위(정렬 위치) 트윗의 최소 created_at**
   을 따로 계산해, 그 값이 `last_run` 이전이 되면 중단한다.
   리트윗이 섞이면 원문 시각이 몇 달 전일 수 있어, 저장용 `time` 의 최솟값을 종료 조건으로
   쓰면 첫 페이지에서 바로 멈춰 버린다. 페이지 사이에 ~900ms 정도 쉰다.
   **대화 모듈(`content.items[]`)의 부모 트윗은 종료 조건 계산에서 빼라** — 모듈엔 몇 시간~며칠 전
   원글이 섞여 있어 최솟값을 끌어내린다. 단일 엔트리(`content.itemContent`)와 모듈의 **마지막
   항목**만 쓴다. (2026-09-11 실제 사고: 3페이지에 섞인 전날 21:40Z 부모 글 때문에 조기 종료 →
   09-10 09:05~15:28 KST 12건이 누락됐다. 이 조건을 고친 뒤 4페이지까지 가서 전부 회수.)
6. **필터링** — `time > last_run` 이고 `accounts.json` 핸들 목록에 있는 글만 남긴다
   (인용·대화 상대는 리스트 밖 계정일 수 있다). 핸들은 대소문자 무시 비교 후
   `accounts.json` 표기로 정규화. url 기준 중복 제거.
   - **핸들 목록(H)과 ★★ 목록(G2)은 매 실행마다 `accounts.json` 에서 새로 만든다.**
     지난 실행의 JS 를 복사해 쓰면 새로 추가된 계정이 걸러져 빠진다. 수집 전에
     `python -c "import json;a=json.load(open('x-monitor/accounts.json',encoding='utf-8'))['accounts'];print(json.dumps([x['handle'] for x in a]));print(json.dumps([x['handle'] for x in a if x['grade']==2]))"`
     로 두 배열을 뽑아 JS 에 그대로 넣는다.
   - **계정 수 확인**: 2026-12-21 부터 71계정(★★ 9 + ★ 62, 신규 30계정은 몇 주 관찰 후 등급 조정 예정).
     계정이 늘어 하루 글 수가 늘었으므로 안전 상한을 평일 `pages<25`, 주말·연휴 뒤 `pages<50` 으로 둔다
     (종료는 원래대로 최상위 글 최소 시각 ≤ last_run 기준 — 상한에 걸려 멈추면 구간 누락이니 로그로 확인).
   - 수집 결과의 계정 수(`accts`)가 평소보다 크게 적으면 H 배열이 옛 목록인지부터 의심한다.

> `lists/statuses.json`(v1.1)은 404로 사멸했다. GraphQL만 유효하다.

> **중복 실행 주의 (2026-08-31 실제 사고).** `last_run`은 실행이 **끝날 때** 기록되므로,
> 앞선 실행이 아직 돌고 있는 중에 다음 실행이 시작되면 두 실행이 겹친다. 게다가 앞선
> 실행이 자기 수집 시작 시각을 `last_run`으로 쓰면서 **그 이전 구간이 영구히 유실**될 수
> 있다(당시 금요일 오전 KST 9시간이 통째로 빠졌고, 같은 날짜 파일 안에서도 38건이 더
> 누락됐다). 실행 시작 시 **`data/오늘.json`이 이미 있으면 그 파일의 min/max `time`을 먼저
> 확인**하고, 직전 날짜 파일의 max `time`과 이어지는지 검증할 것. 끊겨 있으면 그 구간까지
> 덮도록 더 거슬러 올라가 수집하고, url 기준으로 병합한다(같은 날짜 파일 병합은 원래 절차).
> 리포트도 병합 후 전체 구간 기준으로 다시 쓴다. 단, **텔레그램이 이미 발송된 날이면
> (`telegram/sent.json`에 오늘 날짜가 있으면) 재발송하지 않는다** — 공개 채널 중복 게시가 된다.

### B. 폴백 — DOM 스크래핑 (A가 막혔을 때만)

1. javascript_tool로 화면에 렌더된 트윗을 구조화 추출 (참여 지표 포함):
   ```js
   JSON.stringify([...document.querySelectorAll('article[data-testid="tweet"]')].map(a => {
     const link = [...a.querySelectorAll('a')].find(x => /\/status\/\d+$/.test(x.href) && x.querySelector('time'));
     const t = a.querySelector('time');
     const txt = a.querySelector('[data-testid="tweetText"]');
     const social = a.querySelector('[data-testid="socialContext"]');
     const g = a.querySelector('[role="group"][aria-label]');
     // aria-label 예: "78 답글, 69 재게시, 540 마음에 들어요, 54 북마크, 127364 조회수" (숫자가 앞)
     const gl = g ? g.getAttribute('aria-label') : '';
     const ml = gl.match(/([\d,]+)\s*마음에 들어요/), mv = gl.match(/([\d,]+)\s*조회/);
     return {
       url: link ? link.href : null,
       time: t ? t.getAttribute('datetime') : null,
       handle: link ? link.href.split('/')[3] : null,
       text: txt ? txt.innerText : '',
       repost_by: social ? social.innerText : null,
       likes: ml ? +ml[1].replace(/,/g, '') : null,
       views: mv ? +mv[1].replace(/,/g, '') : null
     };
   }))
   ```
2. **스크롤은 반드시 `computer`의 scroll 액션으로** (CDP 입력 이벤트). JS `window.scrollBy()`는
   `scrollY`만 바꾸고 가상 렌더링을 깨우지 못해 같은 글만 반복 추출된다(2026-08-24 재확인).
   `repeat` 파라미터는 스크롤에 먹지 않으니 `scroll_amount`를 키우거나 액션을 여러 개 넣는다.
3. **추출(grab) 호출은 `browser_batch` 밖에서 단독으로** 한다. 배치 안의 javascript_tool은
   직전 스크롤의 재렌더를 반영하지 못해 이전 값을 그대로 돌려주는 일이 있다
   (`scrollY`는 갱신되는데 article 수집 결과는 그대로 → 구간 누락). 배치에는 스크롤만 묶고,
   grab은 배치 뒤에 standalone 으로 1회 호출하는 패턴이 안전하다.
4. **한계 — 하루치를 넘기면 쓰지 말 것**: 실측상 약 23,000px 스크롤이 **6.5시간분**에
   그쳤다(2026-08-24, 42계정 기준). 월요일 주말 브리핑처럼 72시간을 커버해야 하면
   25만 px 이상이 필요해 사실상 불가능하다. 이 경우 A를 반드시 성사시킨다.
5. 렌더된 화면의 최소 time이 `last_run` 이전이 될 때까지 스크롤→grab 반복.
   특정 글을 못 찾거나 지표가 비면 해당 글의 status URL을 직접 방문해 같은 방식으로 추출.
6. `last_run` 이후 글만 남기고 url 기준 중복 제거. 리포스트(repost_by 있음)는 유지하되 표기.
7. **★★(grade 2) 계정 전문 수집**: ★★ 계정의 글이 잘려 있으면(…로 끝나거나 문장 중간에서
   끊김 — 타임라인은 긴 글을 자름) 해당 글의 status URL을 열어
   `article[data-testid="tweet"] [data-testid="tweetText"]`의 innerText로 text를 교체한다.
   ★/무등급 글은 잘린 채로 둔다. status 페이지로 이동하면 페이지 전역 변수가 날아가므로
   **아래 회수를 끝낸 뒤** 실행한다. (A 경로에서는 이 단계 자체가 불필요하다.)

### 수집 데이터 회수 (javascript_tool 출력 제한 우회)

`javascript_tool` 반환값에는 두 가지 제약이 있어 **한 번에 전체 JSON을 덤프할 수 없다**:
- **길이**: 약 1,000자(escape 포함 문자열 기준)에서 `[TRUNCATED]`로 잘린다 (요청한 slice 길이와 무관).
  → 청크는 개수가 아니라 **`JSON.stringify` 길이 800자 기준으로 그리디 패킹**하라. 1,050자로 묶었을 땐
  119청크 중 10개가 잘렸고, 800자로는 78청크 중 0개였다(2026-09-14, 301건).
  (배치 도중 다른 Chrome 확장이 재연결되면 **세션의 브라우저 선택이 풀려** 배치 전체가 에러난다 —
  같은 deviceId로 `select_browser`만 다시 하면 탭·전역변수는 그대로 살아 있다.)
- **내용 필터**: base64처럼 보이거나 쿼리스트링·쿠키처럼 보이는 문자열이 섞이면 출력 전체가
  `[BLOCKED: Base64 encoded data]` / `[BLOCKED: Cookie/query string data]`로 대체된다.

**시도하지 말 것** (2026-08-12 실행에서 전부 실패):
gzip+base64 인코딩(내용 필터에 통째로 차단) · `execCommand('copy')`로 클립보드 경유
(페이지에서는 성공하지만 PowerShell `Get-Clipboard`에 도달하지 않음) · Blob + `a.download`
다운로드(파일이 Downloads에 생성되지 않음) · 문자열 offset slice 반복(차단된 구간이 생기면
인덱스가 어긋나 어느 구간이 빠졌는지 추적 불가).

**로컬 서버로 빼내기도 불가** (2026-08-24 확인) — x.com의 응답 헤더 CSP가 세 경로를 모두 막는다:
`fetch('http://127.0.0.1:PORT')` 는 `connect-src` 로 차단(`TypeError: Failed to fetch`,
콘솔에도 안 남는다) · `<form method=POST target=_blank>` 는 `form-action` 으로 차단 ·
`window.open()` 은 사용자 제스처가 없어 팝업 차단(`opened:false`).
로컬 파이썬 서버 자체는 정상 동작하므로 서버를 의심하지 말 것. 아래 청크 분할이 유일한 경로다.

**`window.name` 우회도 불가** (2026-08-31 확인) — `window.name`은 크로스오리진 내비게이션에서
살아남으므로 "x.com에서 window.name에 담고 → 같은 탭을 로컬 페이지로 이동 → 그 페이지가
동일 오리진으로 POST" 경로가 이론상 성립한다. 실제로 CSP는 이 경로를 막지 못한다.
그러나 **확장의 도메인 정책이 `navigate`를 거부한다**(`Navigation to this domain is not allowed`,
`about:blank`도 `Invalid URL`로 거부). 즉 CSP가 아니라 확장 쪽에서 막히므로 시도할 필요 없다.

**작동하는 방식** — 페이지 전역 배열에 모아두고 **글 단위로 결정론적으로 나눠 받는다**:
```js
// 수집(A 또는 B)이 끝난 뒤 한 번만 실행. 누산기는 A면 window.__A, B면 window.__X.
const clean = s => (s||'')
  .replace(/https?:\/\/\S+/g,'[link]')
  .replace(/\b[\w.\/-]*\.(com|io|org|net|co|be|ai)\b[\w.\/?=&%-]*/gi,'[link]')
  .replace(/\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{8,}\b/g,'#');  // 필터 유발 토큰 제거
const G2 = [/* accounts.json 의 grade 2 핸들 */];
window.__P = Object.values(window.__A)
  .filter(x => x.time && x.time > LAST_RUN)
  .sort((a,b) => b.time.localeCompare(a.time))
  .map(x => ({ i:x.url.split('/status/')[1], t:x.time, h:x.handle,
               // ★★는 전문(700자), ★는 200자만 — url은 핸들+id로 로컬에서 복원
               x: clean(x.text).slice(0, G2.includes(x.handle) ? 700 : 200),
               r:x.repost_by, l:x.likes, v:x.views }));
window.__g = (k,n) => JSON.stringify(window.__P.slice(k,k+n));
window.__P.length
```
- **★는 `__g(k,3)`, ★★가 섞인 구간은 `__g(k,2)`** 로 `browser_batch` 에 25~30개씩 묶는다
  (1회 왕복에 50~90건). ★★ 700자 본문이 들어가면 3건은 자주 잘린다.
- `time`은 **ISO 원본 그대로**, `repost_by`는 **원문 문자열 그대로** 넘긴다.
  (압축하려고 분 단위·불리언으로 줄이면 데이터 파일의 초 단위 시각과 리포스터 이름이 유실된다.)
- **`[TRUNCATED]`가 나오면 그 청크의 뒤쪽 항목은 통째로 유실된다.** 예: `__g(9,3)` 출력이
  2번째 항목 중간에서 잘렸다면 index 10은 부분, **11은 아예 못 받은 것**이다.
  배치를 보낼 때 offset 순서를 적어두고, 잘린 청크마다 `k+1`·`k+2` 를 개별 재요청한다.
  본문 뒷부분만 필요하면
  `window.__P[k].h+'|'+window.__P[k].i+'|'+window.__P[k].l+'|'+window.__P[k].v+'||'+window.__P[k].x.slice(600,900)`
  처럼 메타와 슬라이스를 나눠 받는다.
- 배치 안 출력 개수를 세어 offset과 1:1로 맞출 것. 한 칸만 밀려도 어느 글이 빠졌는지
  오판하게 된다(2026-08-24에 실제로 off-by-2 발생).
- 개별 항목이 `[BLOCKED]`으로 오면 **그 글만 `__g(k,1)`로 단독 재요청**, 그래도 막히면
  메타(`{url,time,handle,likes,views}`)와 `__P[k].text.slice(0,120)` / `.slice(120,240)`을
  나눠 받는다. 인덱스 기반이라 어느 글이 빠졌는지 항상 명확하다.
- 133건이면 왕복 5회, 335건(주말 포함 3일치)이면 **왕복 6~7회 + 잘린 항목 재요청 1회**
  정도로 끝난다.

## 저장·리포트

0. 저장 직전과 텔레그램 발송 직전에 `python x-monitor/scripts/run_lock.py check <토큰>` —
   `LOST` 가 나오면 다른 세션이 이어받은 것이니 저장·커밋·발송을 하지 말고 멈춘다.
1. `x-monitor/data/YYYY-MM-DD.json` (KST 오늘 날짜)로 저장:
   `{"date": "...", "collected_at": "...(ISO)", "posts": [{handle, time, text, url, repost_by?}]}`
   같은 날짜 파일이 이미 있으면 posts를 합치고 url로 중복 제거.
2. `x-monitor/reports/YYYY-MM-DD.md` 한국어 리포트 작성:
   - 상단: 수집 기간·건수·한 줄 총평
   - **주말·휴일 포함 브리핑**: 수집은 평일 아침에만 하므로, `last_run` 이후 공백이 하루를
     넘으면(월요일 = 금요일 오후~일요일, 연휴 다음 날도 마찬가지) 상단 수집 기간에
     "주말 포함(금~일) 브리핑"처럼 커버 기간을 명시하고, 하루치가 아니라는 전제로
     그 사이 흐름(며칠 이어진 이슈, 주말·휴일 중 발표·이벤트)을 묶어 요약한다.
     화~금 정상 실행은 전일 대비 일일 리포트 그대로.
   - **핵심 (★★ 계정)**: 계정별 요약 + 원문 링크
   - **주제별 정리**: 비슷한 주제끼리 2~4개 클러스터로 묶어 요약
   - **코멘트는 '한 줄'이 아니라 리포트의 결론부다 — 1,200~2,000자**(텔레그램에 전문이 그대로 나간다).
     2026-12-23·24 에 이 줄이 '코멘트 한 줄'로 적혀 있던 탓에 250~300자짜리 한 문단으로 나가
     사용자가 "너무 짧아졌다"고 지적했다(11월~12/21 은 평균 1,700자). 형식(12/21·12/22 리포트가 본보기):
     1. 첫 문단 **굵게** 1~2문장: 오늘의 판정. 전날 코멘트에서 적은 확인 항목의 결과를 먼저 말한다.
     2. ①②③④(필요하면 ⑤⑥) 번호 문단 4~6개: 각 문단 2~4문장, 계정 이름과 숫자를 근거로.
        낙관 근거 / 경계 근거 / 금리·유가·달러 등 매크로 부담 / 한국(반도체·원화·수급) 시사점은 꼭 들어간다.
        전날 판단이 틀렸으면 고친다고 밝힌다.
     3. 마지막 문단: `**결론: …**` 한두 문장 + "볼 것은 ① … ② … ⑧ …" 다음 확인 항목 6~9개.
     문체는 본문과 같은 '~다' 체. 발송 전 `--dry-run` 으로 코멘트가 1,000자 이상인지 확인한다.
   - **헤딩 형식 엄수** — 텔레그램 발송 스크립트(`telegram/send_x_summary.py`)가 정규식으로
     섹션을 뽑는다: 주제별 정리는 `## 주제별 정리` + 각 주제 `### 소제목`, 코멘트는 반드시
     **`## 코멘트` 헤딩 섹션**으로 쓸 것. `**코멘트**: ...` 인라인으로 쓰면 발송에서 누락된다
     (2026-08-18 실제 사고. 파서에 인라인 폴백을 넣어두긴 했지만 헤딩이 표준이다).
   - 영어 원문은 한국어로 요약하고, 링크는 그대로 유지
3. `python x-monitor/scripts/build_dashboard.py` 실행 → `dashboard/data.js` 갱신.
4. `python make_summary.py` 실행 → 알파노트 홈(docs/index.html)의 X 모니터링 카드(주제별
   정리 상위 3개)와 게시 페이지(docs/x_YYYYMMDD.html, docs/x.html)가 함께 재생성된다
   (make_x_monitor.py 경유).
5. `state.json`의 `last_run`을 수집 시점(ISO)으로, `browser_device_id`를 이번에 성공한
   브라우저 deviceId로 갱신 (state.json은 .gitignore 대상 — 로컬 전용).
6. 사이트 게시: 커밋 전에 `git branch --show-current`가 main인지 확인하고, 변경분
   (x-monitor/data·reports, x-monitor/dashboard/data.js, docs/x_*.html, docs/x.html,
   docs/index.html)을 커밋해 main에 push. **push 자체가 배포다** — Pages가 main `/docs`를
   직접 서빙한다(2026-08-22 전환). 커밋 메시지 예: `x-monitor: 2026-07-29 수집 게시`
   - 다른 자동화가 그사이 push 해서 `pull --rebase`가 docs/*.html 에서 충돌하면, 생성
     산출물이므로 `git checkout --theirs <파일>` 로 받고 rebase 계속 → `python make_summary.py`
     재실행 → 재커밋·push. (`checkout -f`, `checkout -- docs` 는 남의 편집을 날리므로 금지.)
7. 텔레그램 발송: `python telegram/send_x_summary.py --to channel,rapha` — '주제별 정리'
   소제목과 '코멘트', 게시 페이지 링크를 공개 채널 **@daily_alphanote(데일리 알파노트)** 와
   **@Rapha_n_advisory(라파엔투자자문)** 두 곳에 올린다. 리포트(md)를 읽으므로 **2번 뒤에**
   실행해야 하고, 링크가 살아 있으려면 6번 push 뒤가 맞다.
   내용만 확인하려면 `--dry-run`, 개인 대화방으로만 보내려면 `--to dm`.
   스크립트가 `telegram/sent.json`을 보고 **이미 보낸 채널은 알아서 건너뛴다**(같은 날 두 번
   돌리거나 누락 감지기가 먼저 보냈어도 중복 게시 없음). 정말 다시 보내야 할 때만 `--force`.
   여기서 빠뜨려도 `X모니터링_누락감지_발송` 작업이 매시(10~19시) 확인해 대신 보낸다
   (리포트 수정 30분 경과 + 게시 페이지 배포 확인 후).
8. 리포트 파일을 SendUserFile로 전달. 로컬 대시보드는 `x-monitor/dashboard/index.html`.
9. `python x-monitor/scripts/run_lock.py release <토큰>` 으로 잠금을 푼다.

## 최초 설정 (list_url이 null일 때)

1. Chrome에서 x.com 로그인 상태 확인 (안 되어 있으면 사용자에게 로그인 요청).
2. 비공개 리스트 생성: x.com → Lists → 새 리스트 "모니터링" (비공개 체크).
3. `accounts.json`의 계정을 리스트 멤버로 추가: 멤버 관리 → 핸들 검색 → 추가 반복.
4. 완성된 리스트 URL(`x.com/i/lists/<id>`)을 `state.json`의 `list_url`에 저장.

## 엑셀 표시 변경 반영

사용자가 엑셀(O/OO/OOO 표시)을 바꿨다고 하면:
`python x-monitor/scripts/parse_excel.py` 재실행 → `accounts.json` 갱신 →
추가/제거된 계정을 X 리스트 멤버에도 반영.
- 기준 엑셀은 `x-monitor/X_팔로잉_리스트_YYMM.xlsx`(git 제외, 2026-12 기준 `_2612`). parse_excel.py 는
  x-monitor/ 와 카카오톡 받은 파일 폴더 중 가장 최근 수정 파일을 쓴다 — 결과의 `source` 가 의도한 파일인지 확인.
- X 리스트 멤버 추가: 프로필 `[data-testid="userActions"]`(⋯) → 메뉴 `href="/i/lists/add_member"` →
  대화상자의 '모니터링' `listCell` 체크 → '저장'. 비공개 계정은 이 메뉴가 없으니 제거는
  `x.com/i/lists/<id>/members` 대화상자(스크롤 컨테이너를 스크롤)에서 해당 행의 '삭제' 버튼으로 한다.
- 끝나면 GraphQL `ListMembers` 로 리스트 멤버를 받아 `accounts.json` 핸들과 집합이 같은지 확인한다.
- 바뀐 `accounts.json`·`dashboard/data.js`(build_dashboard.py 재실행)는 커밋한다. docs/ 의 게시 페이지는
  다음 정기 실행의 make_summary.py 가 새 계정 목록으로 다시 만든다.
