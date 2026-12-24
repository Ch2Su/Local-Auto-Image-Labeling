# src/autolabel/web — 화면(JS·CSS·HTML)에서 지킬 것

이 폴더의 파일을 다룰 때 함께 읽힌다 — 위 폴더의 `src/autolabel/CLAUDE.md`(저장·잠금·'고치면 둘 다' 짝 목록)도 같이 읽힌다. **지킬 것만
둔다** — 동작의 순서·까닭은 그 함수 위의 주석에 있다(고치기 전에 읽을 것). 줄이기 전 판은 `git show 33bd00f:src/autolabel/web/CLAUDE.md`.
화면 테스트는 함수를 글자로 떼어 node 로 돌린다 — 이름·선언 모양을 바꾸면 `tests/CLAUDE.md` 의 첫 규칙. 클래스 칸·시작 모델 창의 서버 쪽
규칙은 `docs/rules/classes.md`, 영상 캡처·카메라는 `docs/rules/capture.md`. 사용자 문서·단축키는 README '검수 UI 사용법'.

## 주소·프로젝트

- **웹 UI 의 API 주소는 전부 현재 경로 기준이다**(`app.js` 의 `BASE`·`url()`) — 절대경로 `/api/...` 를 새로 쓰면 `/p/<이름>/` 에서
  깨진다(프로젝트 목록과 새 프로젝트 만들기만 루트의 `/api/projects…` 를 부른다 — `web/project.js` 의 `rootApi`). 프로젝트가 하나면
  상단의 프로젝트 고르기를 그리지 않는다(`renderProjects`).

## 화면 공통

- **보기는 app.js 의 `VIEWS` 표 한 곳에 적는다** — 보기마다 `show`·`hide`·`key`(**없으면 키를 버린다**)·`vToggle`·`full`. `setView`·
  `viewKeydown`·`viewOf` 가 이 표만 본다 — **보기를 더할 때 그 셋과 keydown 을 따로 고치지 말 것**(빠뜨리면 숨은 라벨링에 Space 승인이
  먹는다). 더할 것은 표의 한 줄, index.html 의 단추(`data-view`)와 `<section id="<이름>">`, style.css 의
  `body:not(.view-<이름>) #<이름> { display: none }` 뿐이다(`tests/test_js_views.py`).
- 태그 필터 상태는 `S.tagF` 하나다(코드로 바꾸면 `tagFilter.render()`·`applyTagFilter()`). 이미지 보기(`gallery.js`)의 키는 `galleryKey`
  로만 간다(라벨링 단축키가 숨은 이미지에 먹으면 안 된다). 여러 장 바꾼 뒤에는 `G.items`·`S.images`·`S.cur` 를 함께 고친다(`applyToRows`).
  **이미지 보기의 여러 장 바꾸기는 첫 await 앞에서 `G.busy` 를 쥐고 `finally` 에서 놓는다**(기다리는 사이 또 누른 것이 확인창을 거쳐 한
  번 더 보낸다 — `tests/test_js_ui_races.py`). 이미지 보기·영상 캡처의 Space·Enter 도 Tab 으로 온 단추면 그 단추에 맡긴다(`keyForControl`).
- **왼쪽 필터를 통째로 읽고 쓰는 것은 app.js 의 `noFilters`·`filterState`·`setFilters` 다** — 필터 풀기(`clearFilters`)와 데이터 점검의
  눌러 넘기기·되돌리기(`hcOpenFiltered`)가 함께 쓴다. **목록 필터를 새로 만들면 이 세 함수와 `renderFilterSummary`(요약), 빈 화면 안내의
  '다른 필터' 조건(`emptyHint`)에 넣을 것.** 목록 주소는 `listUrl`.
- **저장은 한 번에 하나만 돈다**(`S.saving`·`S.rev`). 저장이 실패하면 이미지를 넘기거나 승인하지 않는다(`saveBeforeLeaving`).
  응답을 기다리는 곳(SAM·예측·이미지 로드·변경 내역)은 **요청한 이미지 id 를 붙잡아 두고 바뀌었으면 결과를 버린다** — 새 비동기
  호출도. 화면의 비동기 응답은 마지막 것만 쓴다(목록 `S.listSeq` — 밀린 요청의 실패도 버린다, 상태 받기 `S.stateSeq` — 클래스 목록을 서버 응답으로 바꾸는 길도
  올린다, 상태·태그·도메인으로 넘기기는 지금 이미지가 그대로일 때만, 영상 캡처 폴링은 보일 때만·목록을 받는 사이 숨으면 영상을 열지 않고(`captureShow`)·멈추기의 답은 그 영상에만(`capStop`)·비우기는 `C.seq` —
  `tests/test_js_ui_races.py`·`tests/test_js_classes.py`).
- **목록을 바꾸는 길도 저장이 먼저다** — `reloadList`(필터·정렬·묶음 크기 칸)·`openIds`·데이터 점검의 `hcOpenFiltered`. 못 하면 목록을
  그대로 두고 칸을 **목록을 받았을 때의 조건**(`S.listAt`)으로 되돌린다(`setListControls`). **목록을 다시 받는 새 길은 `reloadList` 를
  거칠 것**(`tests/test_js_filters.py`).
- 필터 칸의 장수 목록(`loadCameras`·`loadDomains`·`loadSplits`·`loadTags`·`loadWorks`)은 마지막에 건 요청의 응답만 쓴다(`listRequest`·
  `listStale`). **박스 저장 뒤에는 `loadState({ lists: false })`**(박스 저장은 장수를 바꾸지 않는다), 상태·태그·카메라를 바꾸는 길은
  `loadState()`(`tests/test_js_lists.py`).
- '드문 클래스 먼저'·'태그 순' 정렬·클래스·카메라·도메인·분할 필터는 목록과 **같은 WHERE**(`_list_where`·`count_images`)로 센다 —
  어긋나면 목록 묶음이 틀어진다. 희소도(`class_rarity`)·분할이 세는 박스(`approved_class_counts`)·'드문 클래스 먼저' 의 점수
  (`_list_rare`)는 **라벨 파일에 들어갈 박스만** 센다(`masks.drops`). **분할 필터는 보기만 한다 — 웹 UI 에 분할을 바꾸는 길을 넣지
  말 것**(분할은 `split.py` 만 쓴다).
- **목록은 '전체' 로 6천 줄을 펼칠 수 있다** — 이미지를 바꿀 때 목록을 통째로 다시 그리지 말 것(`loadImage` 는 `markCurrent()`, 한 장의
  꼬리표는 `refreshRows()`). `li.item` 의 `content-visibility: auto` 를 빼지 말고, **그 짝으로 `li.item` 의 높이(32px)를 못 박아 둘 것**
  (아니면 다시 그릴 때 같은 스크롤 위치가 다른 줄을 가리킨다).
- **Q·W·E·T·태그 칸으로 필터에서 빠진 줄도 목록을 다시 받기 전까지 제자리에 둔다**(사용자 요청) — 걷어 내는 것은 `↻ 새로 고침`
  (`refreshList`)다(태그 이름 바꾸기·지우기도 그 줄만 고친다). 승인 등으로 다시 받을 때는 `keepCurrentRow()` 가 보던 자리를 두고, 다음 이미지는 **다시 받기 전 순서로** 고른다
  (`advanceFrom(id, before)` — 순번으로 고르지 말 것). 그런 줄이 남아 있으면 서버 쪽 묶음 경계가 밀려 있다 — 묶음을 펼칠 때는 펼친
  묶음을 전부 새로 받고(`toggleChunk`), 밀려난 이미지의 묶음은 `openChunkWith()` 가 펼친다.
- **답을 기다리는 대화상자의 요청은 창을 열 때 받은 표(`openModal` 이 돌려주는 값)를 붙잡고 `modalIs(표)` 일 때만 그 창을 닫거나 글을
  넣는다** — '창이 열려 있다'(`modalOpen`)·칸 id 로는 그 창인지 모른다(다시 열면 id 가 같다). 요청 중(busy)은 창을 다시 열어도 풀지 않고,
  다시 연 창은 처음부터 '바꾸는 중…'·'만드는 중…' 으로 그린다. **답을 기다리는 새 대화상자도 그렇게**(`tests/test_js_modal.py`).
- **일괄 수정 되돌리기**(app.js 의 변경 기록 창 — 순서와 까닭은 그 주석): 되돌리는 동안의 꺼짐은 단추가 아니라 묶음 이름으로 든다
  (`AUDIT.reverting`). 묶음은 지금 이미지를 다시 읽은 뒤, 목록을 새로 받기 바로 앞에 뺀다 — **빼기와 새로 받기 사이에 await 를 넣지
  말 것.** 다시 읽지 못한 것은 되돌리기 실패가 아니다(단추를 다시 켜지 않는다).
- **끝난 작업의 알림은 `jobEndNote`(순수 함수) 한 곳이 짓는다** — 학습은 운영 가중치를 바꿨는지까지. 올리지 못한 까닭(`model_problem`)이 다른
  말보다 먼저이고 오류 모양이며 작업 칸에도 남는다(알림은 몇 초 뒤 사라진다). 작업 결과에 사람이 알아야 할 것을 더하면 여기에
  (`tests/test_js_jobs.py`).
- 같은 자리 일괄 수정(G)은 저장을 기다리는 사이 다른 창이 열렸으면 덮지 않고, 다른 이미지로 갔으면 열지 않으며, 그사이 또 누른 G 는
  버린다(`S.samePlaceSaving`).
- **시작 모델 창(`web/project.js`)의 다시 열기·읽기 규칙은 `mcRefresh`·`mcReadChosen`·`mcRead` 위의 주석에 있다 — 고치기 전에 읽을 것**
  (`tests/test_js_project.py`·`tests/test_js_modal.py`). 요점: 코드가 채워 읽은 지금 시작 모델은 사람이 다시 읽어도 고른 것이 아니다
  (`MC.filled`), 바꾸기가 끝난 뒤 다시 여는 창에는 **사람이 고친 줄과 지울 별칭만** 다시 얹는다(`mcRead(…, true)`), **'바꾸기' 는 미리
  보기가 답한 본문(`MC.planFor`)이 지금 고른 것(`mcBody()`)과 같을 때만 켜지고 보낸다**(`mcRenderFoot`·`mcApply`). 새 프로젝트·시작 모델
  창은 클래스를 읽은 답의 `sha256` 을 `NP.sha`·`MC.sha` 에 두고 만들기·바꾸기에 싣는다(읽기가 실패하거나 창을 새로 열면 비운다 — 서버는
  지금 파일이 다르면 409. `MC.sha` 는 `mcBody` 에 넣지 않는다 — 미리 보기 본문 견주기와 상관없게, 3차 리뷰 P1-03). **409 에
  `weights_changed` 가 있으면 같은 옛 지문으로 다시 누르지 않게 한다**(4차 리뷰): 만들기는 읽은 것(`NP.names`·`sel`·`weights`·`sha`)을
  다 버려 '만들기' 를 끄고(지문만 비우면 지문 없는 옛 길로 간다), 바꾸기는 그 파일을 다시 읽는다(`mcRead(MC.weights, true)`). 루트
  `rootApi` 도 `err.data` 를 싣는다. **새 프로젝트 창의 '클래스 읽기' 는 만드는 중(`NP.busy`)에 하지 않고**(Enter·목록 고르기도 —
  `npRead` 머리), 단추는 `npReadBtn` 이 정한다(만드는 중이거나 마지막 읽기 `NP.reading` 이 답을 기다릴 때만 끈다 — 409 가 도는 읽기를
  버리면 바로 켜진다, Gemini 묶음 21 P2).
- 상단 수치(`#counts`)는 한 줄이고 넘치는 칸은 통째로 빠진다 — 수치를 더하면 핵심인지 `.minor`(먼저 빠짐)인지 정할 것. 위 줄
  (`.stage-head`)에 단추를 더하면 1024px 창(가운데 504px)에서 '맞춤' 이 보이는지 볼 것.
- **오른쪽 칸의 높이(style.css `.sec.grow`·`.hist-list`)** — 박스 칸이 남는 높이를 갖고 변경 내역·예측 목록이 먼저 줄어든다. **오른쪽에
  칸을 더하면 낮은 창에서 박스 칸이 최소 높이(136px)로 가는지 볼 것.** `.sec` 의 몸통에 `display` 를 주는 줄을 더할 때는 **접힌 것을
  빼고 줄 것**(`.sec.grow:not(.collapsed) .sec-body` — 같은 무게로 뒤에 오면 접기를 이긴다). 칸 머리(`.sec-head`)는 한 줄(`nowrap`)이다.
- **왼쪽 목록 폭**은 `.layout` 의 `--left-w`(끌어서 바꾼 값, localStorage `listWidth`)를 CSS 의 `--left-eff`(clamp)가 창 폭에 맞춰
  줄인다. 창 크기 이벤트에 기대지 말 것(에뮬레이션으로 창을 줄이면 resize 이벤트가 없다). **좌우 칸 폭을 다른 곳에 숫자로 박지 말 것**
  (목록 끌기의 끝도 보이는 `.panel-right` 폭으로 잰다).
- **좁은 창(1024px 아래 — 사용자 결정 '좌우 칸 줄이기 + 최소 폭')**: 좌우 칸이 줄고 760px 아래는 가로 스크롤한다(수치는 style.css,
  `tests/test_js_review_layout.py` 끝). 좁은 폭을 브라우저로 볼 때는 창 에뮬레이션을 768px 아래로 하지 말 것(모바일 흉내가 되어
  `innerWidth` 가 내용 폭으로 늘어난다) — 같은 출처 iframe 을 그 폭으로 띄워 잰다.

## 라벨링 화면

- **그리는 중 안내·빈 화면 안내·캔버스 위아래 줄·오른쪽 칸**(`tests/test_js_hints.py`·`tests/test_js_review_layout.py` 가 자리·키·CSS 를 본다).
  - 그리는 중 표시: `drawingKind()` 는 **`panDrawing` 과 같은 때여야 한다**. 표시는 보이기만 한다(막는 것은 `polyKey`·`drawKeyBlocked`·
    `setStatus`). 그리는 상태를 바꾸는 새 길을 만들면 `renderMode` 나 `draw` 가 뒤따르는지 볼 것. 띠의 키를 바꾸면 처리기도.
  - 빈 화면 안내 `emptyHint`(순수 함수): 상태 이름 표 `EMPTY_STATUS` 는 상태 칸(`#filter-status`)의 글과 같아야 한다. 안내 글·배치 이름·
    프로젝트 제목은 **글자로만** 넣는다(사람이 적는다).
  - 위 줄(`stage-head`) = 그리는 도구, 아래 두 줄(`stage-foot`) = 한 장을 끝내는 동작. **좁을 때는 창 폭이 아니라 가운데 칸 폭
    (`@container stage`)으로 가른다.** 좁은 칸 규칙은 같은 무게의 바탕 규칙보다 **뒤에** 있어야 이긴다. **넓이를 바꾸는 단추를 줄에
    더하면 1100·1181·1280·1400px 창에서 `scrollWidth` 가 `clientWidth` 를 넘지 않는지 볼 것.**
  - 오른쪽 칸을 숨길 때는 그 칸의 hover 상태를 직접 끈다(템플릿 칸이 숨으면 `S.tplGhost` — 숨는 줄은 mouseleave 를 안 준다). 접힌 태그 칸
    머리의 `#tag-here` 는 1280 창에서 이 이미지의 태그가 보이는 유일한 자리다.
  - **집중 모드(`` ` `` — `setFocusMode`, body 클래스 `focus-mode`)는 라벨링의 왼쪽 목록·오른쪽 칸을 숨긴다** — 그 칸에만 보이는 것을
    더하면 집중 모드에서도 알 길(키·캔버스 위 줄 `#focus-info`)이 있는지 볼 것. 열린 이미지가 없을 때 아래 줄 단추를 끄는 것은
    `renderFootDisabled` 한 곳이다(끝내는 단추를 더하면 거기에).
  - 알림의 단추(`toast` 의 action — 클래스 변경 알림의 `되돌리기`)로 편집을 되돌리는 길은 그 편집이 아직 맨 위인지 이미지 id 와
    `S.undoN`(쌓기·되돌리기마다 는다)으로 본다 — 되돌리기 칸의 길이·맨 위 글로 보지 말 것(60장 한도·같은 상태를 다시 쌓은 것과 못 가른다).
  - **키를 바꾸거나 더하면 단축키 전체 `KEY_SHEET` 도** 고칠 것. 클래스 칸 머리 `.cls-cols` 의 폭은 줄의 `.here`·`.cnt`·`.idx` 와
    같아야 한다.
  - 색: 채운 파랑(`--accent-2`)은 주 동작(`.btn-primary` = 승인 후 다음)에만 쓴다 — 토글·걸린 필터는 옅은 파랑, 고른 줄은 회색 바탕 +
    왼쪽 2px 파란 선.
- **휴지통 비우기(`purgeTrash`)는 확인창을 열기 전에 `GET /api/trash` 로 받은 (id, rev) 만 싣는다** — 서버는 목록 없는 요청을 400 으로
  막는다(그 사이 들어온 장을 보지 않고 지우지 않게 — `tests/test_js_purge.py`). 목록을 받기 전에 `purgeAsking` 을 쥐고 끝나면 놓는다
  (또 누른 것은 버린다 — 확인창·작업 요청이 두 번 갔다).
- 라벨링 keydown 의 Space·Enter 는 Tab 으로 온 단추·링크면 그 단추에 맡긴다(`keyForControl`). **단추를 누른 뒤 `blur()` 하는 관례는
  그대로 둘 것**(Space 가 그 단추를 다시 누르지 않게).
- **사람이 보지 않은 것은 승인되지 않게.** 승인·건너뛰기·Q·W·E·T·새로 고침은 서로 겹치지 않는다(`navBusy()` — 도는 중에 들어온 것은
  버린다), Space·Enter·S 는 키 반복(`e.repeat`)을 버린다. 승인은 지금 이미지의 사진이 뜬 뒤에만(`S.imgId`, 로드는 `S.loadSeq` 로 마지막
  것만), 휴지통 이미지는 승인하지 않는다(검수 대기로 먼저). 상태를 바꾸면 `S.cur.status` 는 바로 바꾼다(Space 가 휴지통 장을 승인하지
  않게 — `tests/test_js_ui_races.py`). 예측 비교의 항목 받기(A·✓ — `acceptFinding`)도 사진이 뜬 뒤에만. 상태를 보내기 전에 멈추는 길은
  제 글로 알리고 돌아간다(`setStatus` 의 '상태는 바꿨지만 …' 은 보낸 뒤의 실패만 — `tests/test_js_work.py`).
- 자동 라벨링이 도는 중(`S.jobKind`)에는 승인 전에 서버 박스를 다시 보고 다르면 다시 읽는다. 이미지를 바꾸는 작업(`IMAGE_JOBS`)이 끝나면
  `syncCurrentAfterJob` 이 지금 이미지를 맞춘다(`tests/test_js_sync.py`) — **`IMAGE_JOBS` 에 학습·스캔은 넣지 말 것**(긴 학습이 끝날 때
  되돌리기·확대가 날아간다).
- **↑·↓ 는 누르고 있으면 계속 넘어간다**(Space·Enter·S 와 달리 키 반복을 받는다) — 반복 입력은 앞 장이 다 뜬 뒤에만 넘긴다
  (`imageLoading()` — `S.loading`·`S.imgPending`). **입력이 올 때만 움직인다** — '누르고 있음' 을 따로 기억해 타이머로 넘기지 말 것(keyup
  을 놓치면 혼자 계속 넘어간다). `S.loading` 은 `loadImage` 가, `S.imgPending` 은 onload·onerror 가 내린다 — **새 끝내기 길을 만들면 둘 다
  볼 것**(`tests/test_js_nav.py`).
- **건너뛰기와 '검수 대기로' 는 한 번 묻는다(사용자 요청).** `skipOrAdvance` 는 건너뜀으로 내릴 때만 `confirm` 한다(상태를 바꾸지 않는
  '다음' 은 묻지 않는다). `검수 대기로`(`#btn-to-pending` → `backToPending`)는 승인됨·검수 끝·건너뜀·휴지통에서 보인다(`BACK_TO_PENDING`).
  둘 다 묻기 전에 `navBusy()` 를 보고, 답한 뒤 지금 이미지가 그대로인지 다시 본다. 서버의 `/status` 는 어느 상태로든 받는다 — 막는
  것은 화면뿐이다('모아서 한꺼번에' 배치의 장을 곧바로 승인하는 것만 서버가 409(`hold: true`)로 막고, 화면은 다시 읽어 '검수 끝' 으로
  누르게 한다 — `setStatusNow`). pending 으로 돌린 승인 이미지는 `label --all` 이 예측으로 덮는다(이력은 남는다).
- 끄는 박스는 `drag.box` 로 붙잡고 되돌리기는 처음 바꿀 때 쌓는다(`editDragBox`), 그 박스가 없어지면 끌기를 끝낸다(`dragLost`).
  크기 조절·새 박스는 1px 아래로 만들지 않는다(`tooSmall` — 서버는 w·h 0 이나 이미지와 겹치지 않는 박스를 422, 1e-4 이하를 조용히
  버린다. 화면은 `clipRect`·`rectToBox` 로 이미지 안으로 잘라 보낸다). 예측(P) 요청은
  200ms 미뤄 마지막 장만 보내고(`S.predSeq`) 이미지 보기에서는 보내지 않는다.
- **박스·영역을 고르려고 누른 손의 떨림은 옮기기가 아니다** — 옮기기·크기 조절·꼭짓점 끌기는 누른 자리에서 `CLICK_SLOP`(6 화면 px —
  `pastClickSlop`)을 넘어야 시작한다(이유·실측은 그 주석 — 화면 끌기·다각형 첫 점의 4px 판정은 따로다). **mouseup 을 놓쳐도 끌기는 끝난다**(`stopNativeDrag`, `onMouseMove` 의
  `e.buttons === 0`). 마우스 처리기는 `tests/test_js_drag.py` 가 글자로 떼어 돌리니 이름·모양을 바꾸면 그 `PARTS`·`OLD` 도 맞출 것.
  **끌기를 끝내는 새 길도 `onMouseUp` 을 거칠 것**(origin human·자동 저장이 거기 있다). **라벨링을 떠나면 끌던 것을 놓는다** — 끄는 중·
  다각형을 그리는 중의 V 는 막고(`viewSwitchBlock`), 다른 길로 떠나면 `setView` 가 `dropDrag`(옮기기·크기 조절은 onMouseUp 으로, 새 박스·
  영역·화면 끌기는 버린다)를 부른다 — 숨은 캔버스에서 끌기를 잇지 말 것(`tests/test_js_views.py`·`test_js_drag.py`).
- **`미라벨로`(`#btn-unlabel` → `unlabelCurrent`)는 검수 대기에서만 보이고 한 번 묻는다.** 승인과 같이 `S.statusBusy`(`navBusy`)를 쥐고,
  저장이 먼저, 이 화면의 rev 를 싣고(409 면 다시 읽기), 보낸 뒤 `S.cur.status` 를 바로 unlabeled 로 둔다. 이미지 보기의 `bulkUnlabel` 은
  고른 것 가운데 검수 대기만, **목록이 보인 `rev` 를 실어** 보낸다(`tests/test_js_unlabel.py`) — 이 화면이 스스로 올린 버전은 `gTakeRevs`·
  `gSaveFirst` 로 목록에 맞춘다(남이 바꾼 줄은 올리지 말 것 — 409 가 보지 못한 박스를 지킨다). 이 단추가 보이면 1024px 창에서 윗줄(`foot-meta`)이 둘째 줄로 간다
  (12-07 에 잰 것 — 1100px 이상은 그대로).

## 편집 버전·저장 충돌

- **편집 버전 `images.rev` 로 두 탭·작업의 저장이 서로를 덮지 않게 한다.** 화면은 `S.cur.rev` 를 박스 저장·상태 바꾸기에 싣고 다르면
  409(아무것도 안 씀). 박스 저장의 409 는 그린 것을 화면에 둔 채 사람이 고를 때까지 다시 보내지 않고, 상태의 409 는 다시 읽고 다시
  누르게 한다(보지 않은 것을 승인하지 않게). **서버가 지금 이미지를 바꾼 뒤 그 화면에 머무는 새 길은 응답·다시 읽은 `rev` 를
  `S.cur.rev` 로 받을 것**(지금 받는 곳: `saveBoxes`·`restoreEntry`·`reloadCurrentBoxes`·`syncCurrentAfterJob`·`setStatusNow`). 상태도
  바뀌었을 수 있으면 `S.cur.status`·단추·정보 줄·목록의 그 줄까지(`reloadCurrentBoxes` — 되돌리기가 미라벨을 검수 대기로 돌린다.
  `restoreEntry` 는 답의 `status` 로).
  `restoreEntry` 가 상태를 바꾸면 정보 줄은 `refreshCurMeta` 로 다시 받는다(그 줄은 서버의 원시 크기로 그린다 — `S.cur` 의 가로·세로는
  사진이 뜬 뒤 화면 크기다). 서버가 막은(409) 뒤 다시 읽는 길은 **다시 읽기의 실패를 잡아 '다시 읽지도 못했습니다' 로 알린다**
  (`setStatusNow`·`unlabelCurrent`·`restoreEntry` — 그 실패가 '상태는 바꿨지만 …' 이나 처리 안 된 거부로 새지 않게. '다시 읽었으니' 는
  다시 읽은 뒤에만, 다른 이미지로 갔으면 읽지 않는다).
  **다만 기다리는 사이 또 고쳤으면(`S.rev` 가 요청할 때와 다르면) `S.boxes`·`S.masks`·`S.cur.rev` 를 덮지 않는다** — 옛 버전을 둔 채
  저장 충돌로 사람이 고르게 한다(`reloadCurrentBoxes`·`restoreEntry`, 2026-12-18). 지금 이미지의 박스를 서버 것으로 바꾸는 새 길도.
  다시 읽기가 세 번 겹쳐도 옛 응답을 쓰지 않는다(`loadImageNow` — 세 번째도 그사이 고쳤으면 그대로 두고 저장에 맡긴다, 4차 전체 리뷰 P3-02).
  `tests/test_edit_version.py`·`tests/test_js_conflict.py`.
- **박스 저장은 연 때의 원시 크기 `S.cur.rawSize` 를 `size` 로 싣는다**(`loadImageNow` 가 `S.cur = meta` 바로 뒤에 둔다 — 사진이 뜨면
  `S.cur` 의 가로·세로는 화면 크기로 바뀐다). 409 `file_changed`(`isFileChange` — 그사이 잘라 냈다)는 `S.conflict.file` 로 두고 **다시
  읽기만** 고르게 한다(이 화면 것으로 덮기는 없다 — 옛 좌표다). 작업이 끝난 뒤 맞추기(`syncCurrentAfterJob`)도 박스가 같아도 크기가
  다르면 다시 연다(4차 전체 리뷰 P1-03).
- **저장이 거절될 때 보낸 클래스 목록은 그 편집 때의 것이다** — 고친 것이 남은 채(`S.dirty`) 클래스 목록이 바뀌면 그 전 목록을
  `S.dirtyClasses` 에 붙잡아(`dropGoneClasses`) 저장이 `usedClassNames` 로 싣는다(서버가 `classes_changed` 로 묻게). 저장·다시 읽기·충돌
  고르기·이미지 열기에서 비운다(4차 전체 리뷰 P2-04). 충돌의 '다시 읽기' 가 실패해 충돌로 돌아오면 그 목록도 되살린다(`resolveConflict` —
  안 그러면 이어서 고른 '덮기' 가 새 이름으로 보내 클래스 검사를 지났다, Gemini 묶음 21 P2).
- **끄는 중에도 박스는 human 이다** — `editDragBox` 가 옮기기·크기 조절의 첫 바꿈에서 `origin`·`conf` 를 바꾼다(끄는 사이 자동 저장이
  가도 auto 로 남지 않게, P1-02).

## 가릴 영역 (화면)

- 저장(PUT boxes)의 `masks` 는 **그 화면에서 영역을 손댄 뒤로만** 싣는다(`S.masksTouched` — 안 실으면 서버가 그대로 둔다).
- 화면은 다각형 꼭짓점을 받은 값 그대로 든다({cx, cy, w, h} 로 오가지 않는다). 옮기기는 처음 꼭짓점(`drag.p0`)에서 옮긴 만큼으로
  센다(끝자리 잡음이 안 쌓이게).
- **그리는 동안(다각형 `S.poly`·영역 사각형 끌기 — `panDrawing`) 승인·넘기기는 막는다**(`polyKey`·`rectKey`·`setStatus` — 덮으려던
  자리 없이 학습에 들어가지 않게). Q·E·T 는 **키만** 막는다(버튼은 그대로). 다른 이미지·모드로 가면 그리던 다각형을 버린다
  (`polyCancel`). `polyTooSmall` 은 서버 `clean` 보다 넉넉하다(화면에 남은 것이 저장에서 조용히 빠지지 않게).
- 그리는 중의 W·A·S·D 화면 이동(`panKeyDown`·`panFrame`)은 누르고 있음을 기억하므로 **keyup(`panKeyUp`)과 창 blur(`panStop`) 둘 다**
  놓는다 — 그 처리기를 고치면 이 둘을 지킬 것. 사각형 미리 보기는 `draw()` 안의 `drawRectDraft` 가 그린다. 새 박스(B)·SAM 범위(C)
  끌기에는 넣지 않았다(`tests/test_js_pan.py`).
- 서버를 다시 켜기 전에 페이지만 새로 고치면 새 app.js 가 옛 서버에 붙는다 — 다각형은 `/api/images/{id}` 의 `mask_poly` 가 참일 때만 쓴다.

## 클래스 칸

- 지우기는 다시 누른 것을 버리고(`S.classRemoving`) 서버가 준 새 목록을 바로 그린다. **`S.classes` 를 바꾸는 곳은 바꾸기 전 목록을
  넘겨 `dropGoneClasses(old)`** — 없어진 번호(이름이 바뀐 번호도 — 이 탭이 몰랐던 번호는 그대로)를 클래스 필터와 `S.listAt` 에서 함께
  뺀다(규칙은 `classGone` 하나, `liveFilters` 도 쓴다). 자동으로 뺀 때는 알리기만 하고 목록은 다시 받지 않는다(`noteGoneClasses`). 앞
  필터로 되돌리는 길(`hcOpenFiltered`·`workOpen`)은 `liveFilters(prev, 그때의 S.classes)` 로(`setFilters` 는 빼지 않는다 — 데이터 점검이
  건, 이 탭이 모르는 번호가 있다). 목록 밖 클래스는 박스를 골라도
  고른 클래스가 되지 않는다(`selectBox`). `×` 는 `opacity`·`pointer-events` 로 숨긴다(`visibility: hidden` 이면 Tab 이 안 닿는다).

## 영상 캡처 화면

- **영상 캡처에서 키는 `captureKey` 로만 간다 — V 도**(숨은 라벨링에 Space 승인·S·Q 가 먹으면 안 된다). 크게 보기는 `#cap-preview`.
- **뽑은 프레임은 끌지 않는다**(크롬은 페이지 안 `<img>` 를 끌어도 파일로 실어 끌어다 놓기가 영상으로 받는다). 끌기가 없으면 끌었다
  놓은 것이 클릭이 되므로 칸 클릭에 새 처리를 더하면 `capWasDrag` 검사 뒤에 둘 것.
- 화면 `capReset` 은 타이머와 `C.startPending` 을 함께 버린다(`tests/test_js_capture.py`).
- '캡처 시작'(`capRun`)은 답을 기다리는 동안 다시 보내지 않는다(`C.starting` — 그 영상의 `C.seq` 일 때만 막는다). 둘째 요청이 `C.seq` 를
  올리면 첫 요청의 성공한 답을 버려 화면이 진행을 받지 않는다.
- **칸의 Enter 로 부르는 함수(`capRun`·`capCamSave`)와 넣기(`capCommit`)는 그 단추가 꺼진 때와 같은 때 스스로 막는다** — Enter 는 꺼진
  단추를 거치지 않는다(2026-12-18). 단추를 끄는 조건을 바꾸면 그 함수 머리의 막기도(`tests/test_js_capture.py`).
- **빼기 남기기(`capFlushKeep`)·넣기(`capCommit`)는 고른 뽑기 `C.cur.run` 을 싣고, 그림 주소는 `?r=<run>`** — 다른 탭이 그사이 다시 뽑았으면
  서버가 409(`run`)로 막고 `capRunChanged` 가 그 영상을 다시 연다(옛 번호로 고른 것은 버린다, 5차 전체 리뷰 P1-04). 캡처 상태를 보내는
  새 길도 run 을 실을 것. **빼기 남기기는 그 영상의 '캡처 시작' 이 답을 기다리는 동안 보내지 않는다**(`C.startReq` — 옛 run 으로 뒤따라가 혼자
  쓰는데도 409 를 받았다): 시작되면 버리고, 시작하지 못했을 때만 보낸다.
- 카메라 고치기의 비고(`#cc-note`)는 채운 값(`C.camNote`)과 다를 때만 보낸다 — 손으로 적은 긴 글·여러 줄 글이 다른 칸을 고칠 때 막히거나 한
  줄로 바뀌지 않게. 화면이 모르는 글(자동 카메라의 `영상 지문 …`)이 들어 있으니 비워 두지 말고 그대로 보일 것.

## 데이터 점검·작업 배치 화면

- **화면에 서버의 값을 따로 적지 말 것** — 박스 크기 칸 이름·'32px 미만' 도 `size_bins.edges` 로 만든다. 수치의 뜻·'눈여겨볼 것' 의
  규칙은 위 폴더 CLAUDE.md '데이터 점검'.
- 눌러 넘기기의 상태 칸은 서버가 준 `list_status`(범위 all → 목록의 `live`, `all` 이 아니다)로 맞춘다. 넘기는 길은 기다리는 동안 다른
  보기로 갔거나 다시 받기 시작했으면 버리고, 목록을 못 받으면 필터를 되돌린다(`tests/test_js_health.py`). 넘길 카메라·분할·태그가 필터 칸에
  아직 없으면 그 목록(`loadCameras`·`loadSplits`·`loadTags`)부터 받는다(없는 값은 다음 목록 받기가 풀어 버린다).
- 데이터 점검은 키를 쓰지 않는다(`VIEWS` 표에 `key` 없음).
- `setStatus` 는 승인 전 확인을 **먼저** 하고 그 뒤에 `approveTarget` 으로 갈 상태를 정한다(순서를 바꾸면 `tests/test_js_work.py` 가
  실패한다 — reviewed 는 위 폴더 CLAUDE.md '작업 배치').
- 이미지 넣기는 넣는 중(`W.up.sending`)에 창을 닫으려 하면 한 번 묻는다(`workLeaving` — 닫으면 올린 것은 서버에 넣지 않은 묶음으로
  남는다. 닫을 때 버리는 코드는 없다).
- 배치 열기(`workOpen`)는 `hcOpenFiltered` 와 같은 약속이다(저장 먼저 · 못 받으면 필터 되돌리기 · 받는 사이 다른 보기로 갔으면 끌고
  오지 않기). 남은 올린 묶음 넣기·버리기(`workLeft`)는 `W.leftBusy` 로 한 번만 돌고, 넣은 것이 있으면 라벨링 목록도 다시 받는다.
