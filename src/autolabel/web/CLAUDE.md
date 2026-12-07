# src/autolabel/web — 화면(JS·CSS·HTML)에서 지킬 것

이 폴더의 파일을 다룰 때 함께 읽힌다 — 위 폴더의 `src/autolabel/CLAUDE.md`(저장·잠금·'고치면 둘 다' 짝 목록)도 같이 읽힌다. 화면 테스트는
함수를 글자로 떼어 node 로 돌린다 — 이름·선언 모양을 바꾸면 `tests/CLAUDE.md` 의 첫 규칙. 클래스 칸·시작 모델 창의 서버 쪽 규칙은
`docs/rules/classes.md`, 영상 캡처·카메라는 `docs/rules/capture.md`. 사용자 문서·단축키는 README '검수 UI 사용법'.

## 주소·프로젝트

- **웹 UI 의 API 주소는 전부 현재 경로 기준이다**(`app.js` 의 `BASE`·`url()`) — 절대경로 `/api/...` 를 새로 쓰면 `/p/<이름>/` 에서
  깨진다(프로젝트 목록과 새 프로젝트 만들기만 루트의 `/api/projects…` 를 부른다 — `web/project.js` 의 `rootApi`). 프로젝트가 하나면
  상단의 프로젝트 고르기를 그리지 않는다(`renderProjects`).

## 화면 공통

- **보기는 app.js 의 `VIEWS` 표 한 곳에 적는다** — 보기마다 `show`·`hide`·`key`(**없으면 키를 버린다**)·`vToggle`·`full`. `setView`·
  `viewKeydown`·`viewOf` 가 이 표만 본다 — **보기를 더할 때 그 셋과 keydown 을 따로 고치지 말 것**(빠뜨리면 숨은 라벨링에 Space 승인이
  먹는다). 더할 것은 표의 한 줄, index.html 의 단추(`data-view`)와 `<section id="<이름>">`, style.css 의
  `body:not(.view-<이름>) #<이름> { display: none }` 뿐이다(`tests/test_js_views.py`).
- **화면 구성** — 작업 버튼은 상단 `데이터`·`모델` 메뉴(id 는 그대로라 onclick 도 그대로), 왼쪽 필터는 접히는 칸, 태그 필터 상태는
  `S.tagF` 하나(코드로 바꾸면 `tagFilter.render()`·`applyTagFilter()`). 이미지 보기(`gallery.js`)는 같은 페이지의 다른 보기이고 키는
  `galleryKey` 로만 간다(라벨링 단축키가 숨은 이미지에 먹으면 안 된다 — Space 승인). 여러 장 바꾼 뒤 `G.items`·`S.images`·`S.cur` 를 함께
  고친다(`applyToRows`).
- **왼쪽 필터를 통째로 읽고 쓰는 것은 app.js 의 `noFilters`·`filterState`·`setFilters` 다** — 필터 풀기(`clearFilters`)와 데이터 점검의
  눌러 넘기기·되돌리기(`hcOpenFiltered`)가 함께 쓴다. **목록 필터를 새로 만들면 이 세 함수와 `renderFilterSummary`(요약), 빈 화면 안내의
  '다른 필터' 조건(`emptyHint`)에 넣을 것**(안 넣으면 필터 풀기·눌러 넘기기에서 안 풀리고, 실패했을 때 안 돌아오고, 그 필터로 0장이 된 때
  '필터 풀기' 대신 다른 상태를 권한다). 목록 주소는 `listUrl`.
- **저장은 한 번에 하나만 돈다**(`S.saving`·`S.rev`). 저장이 실패하면 이미지를 넘기거나 승인하지 않는다(`saveBeforeLeaving`).
  응답을 기다리는 곳(SAM·예측·이미지 로드·변경 내역)은 **요청한 이미지 id 를 붙잡아 두고 바뀌었으면 결과를 버린다** — 새 비동기
  호출도. 화면의 비동기 응답은 마지막 것만 쓴다(목록 `S.listSeq`, 상태 받기 `S.stateSeq` — 클래스 목록을 서버 응답으로 바꾸는 더하기·
  지우기도 올린다, 상태·태그·도메인으로 넘기기는 지금 이미지가 그대로일 때만, 영상 캡처 폴링은 보일 때만·비우기는 `C.seq` —
  `tests/test_js_ui_races.py`·`tests/test_js_classes.py`).
- **목록을 바꾸는 길도 저장이 먼저다** — `reloadList`(필터·정렬·묶음 크기 칸)·`openIds`·데이터 점검의 `hcOpenFiltered`. 못 하면 목록을
  그대로 두고 칸을 **목록을 받았을 때의 조건**(`S.listAt`)으로 되돌린다(`setListControls`). 목록을 다시 받는 새 길은 `reloadList` 를
  거칠 것. `tests/test_js_filters.py`.
- 필터 칸의 장수 목록(`loadCameras`·`loadDomains`·`loadSplits`·`loadTags`·`loadWorks`)은 마지막에 건 요청의 응답만 쓴다(`listRequest`·
  `listStale` — `await loadWorks()` 뒤에 `S.works` 를 읽는 곳이 있다). **박스 저장 뒤에는 `loadState({ lists: false })`**(박스 저장은
  장수를 바꾸지 않는다), 상태·태그·카메라를 바꾸는 길은 `loadState()`. `tests/test_js_lists.py`.
- '드문 클래스 먼저'·'태그 순' 정렬·클래스·카메라·도메인·분할 필터는 목록과 **같은 WHERE**(`_list_where`·`count_images`)로 센다 —
  어긋나면 목록 묶음이 틀어진다. 희소도(`class_rarity`)·분할이 세는 박스(`approved_class_counts`)·'드문 클래스 먼저' 의 점수
  (`_list_rare`)는 **라벨 파일에 들어갈 박스만** 센다(`masks.drops`). **분할 필터는 보기만 한다 — 웹 UI 에 분할을 바꾸는 길을 넣지
  말 것**(분할은 `split.py` 만 쓴다).
- **목록은 '전체' 로 6천 줄을 펼칠 수 있다** — 이미지를 바꿀 때 목록을 통째로 다시 그리지 말 것(`loadImage` 는 `markCurrent()`, 한 장의
  꼬리표는 `refreshRows()`). `li.item` 의 `content-visibility: auto` 를 빼지 말고, **그 짝으로 `li.item` 의 높이(32px)를 못 박아 둘 것**
  (아니면 다시 그릴 때 같은 스크롤 위치가 다른 줄을 가리킨다). 반복 입력이 겹치지 않게 `S.domainBusy` 가 막는다.
- **Q·W·E·T·태그 칸으로 필터에서 빠진 줄도 목록을 다시 받기 전까지 제자리에 둔다**(사용자 요청). 걷어 내는 것은 목록 위 `↻ 새로 받기`
  (`refreshList`). 태그 이름 바꾸기·지우기도 그 줄만 고친다. 승인 등으로 다시 받을 때는 `keepCurrentRow()` 가 보던 자리를 화면에 그대로
  두고, 다음 이미지는 **다시 받기 전 순서로** 고른다(`advanceFrom(id, before)` — 순번으로 고르면 그새 빠진 줄만큼 건너뛴다). **그런 줄이
  남아 있으면 서버 쪽 묶음(100개씩…) 경계가 밀려 있다** — 묶음을 펼칠 때는 펼친 묶음을 전부 새로 받고(`toggleChunk`), 다시 받은 뒤
  보던·넘어갈 이미지가 닫힌 묶음으로 밀렸으면 `openChunkWith()` 가 그 묶음을 펼친다.
- **답을 기다리는 대화상자의 요청은 그 창의 표(token)를 붙잡고 `modalIs(표)` 일 때만 그 창을 닫거나 글을 넣는다**(app.js `MODAL`·
  `openModal` 이 돌려주는 값을 창을 열 때 받아 둔다 — 시작 모델 바꾸기 `mcApply`·새 프로젝트 만들기 `npCreate`·같은 자리 일괄 수정의
  미리 보기·적용·변경 기록의 기록 받기·일괄 수정 되돌리기). '창이 열려 있다'(`modalOpen`)·칸이 있다는 것만으로는 그 창인지 모른다 —
  같은 대화상자를 다시 열면 칸 id 가 같다. 요청 중(busy)은 창을 다시 열어도 풀지 않고, 다시 연 창은 처음부터 '바꾸는 중…'·'만드는 중…'
  으로 그린다(모델을 읽기 전에도) — 다시 연 창에서 두 번째 요청을 보내지 않게. 만들기는 넘어가기를 부른 뒤 busy 를 푼다(사람이
  '나가시겠습니까?' 에서 머무르면 다음 프로젝트를 만들 수 있게). **답을 기다리는 새 대화상자도 그렇게**(`tests/test_js_modal.py`).
- **일괄 수정 되돌리기**(app.js 의 변경 기록 창 — 순서와 까닭은 그 주석): 되돌리는 동안의 꺼짐은 단추가 아니라 묶음 이름으로 든다
  (`AUDIT.reverting` — 다시 연 창·다시 그린 목록도 꺼진 채 그린다). 끝난 뒤 목록을 다시 여는 것은 **지금 열린 창이 일괄 수정 묶음
  보기인지**(`AUDIT` — `openAudit` 이 기록을 받기 **전에** 적는다)를 기다린 뒤에 본다. 묶음은 **지금 이미지를 다시 읽은 뒤, 목록을 새로
  받기 바로 앞**에 뺀다 — **빼기와 새로 받기 사이에 await 를 넣지 말 것.** 다시 읽지 못한 것은 되돌리기 실패가 아니다(단추를 다시 켜지 않는다).
- 같은 자리 일괄 수정(G)은 저장을 기다리는 사이 다른 창이 열렸으면 덮지 않고, 다른 이미지로 갔으면 열지 않으며, 그사이 또 누른 G 는
  버린다(`S.samePlaceSaving`).
- **시작 모델 창(`web/project.js`)의 다시 열기·읽기 규칙은 `mcRefresh`·`mcReadChosen`·`mcRead` 의 docstring 에 있다**(`tests/test_js_project.py`
  ·`tests/test_js_modal.py`). 고치기 전에 읽고, 지킬 것만:
  - 창이 든 것은 셋 — 사람이 고른 모델(`MC.chosen`), 고친 줄·지울 별칭(`MC.mine`·`MC.drop`), 경로 칸에 적은 글(`MC.typed` — 목록에서 골라
    채워진 글은 아니다). 코드가 채워 읽은 지금 시작 모델은 사람이 다시 읽어도 고른 것이 아니다(`MC.filled` — 설정의 글 `base`·서버가 그
    파일을 적는 글 `base_path`(`projects.start_model_path`·`shown_path`)·그 글을 읽은 답의 path, 답의 `same` 은 서버의 `os.path.samefile`).
    model.base 가 없으면 `base_path` 는 `MC.filled` 에만 두고 지금 설정 줄(`mcRenderCur`)은 '(설정에 없어 기본)', 미리 보기
    (`plan_change`)는 'None' 이 아니라 그 파일의 글을 적는다. 사람이 먼저 시작한 읽기가 있으면(`MC.seq`) `openModelChange` 는 코드의 읽기를
    넣지 않는다.
  - 고른 것도 고친 것도 없는 창은 새 설정으로 다시 연다. 그 밖은 적은 글·고른 것을 두고 '다시 얹는 읽기'(`mcRead(…, true)` — `MC.keep`)로
    **사람이 고친 줄과 지울 별칭만** 얹는다(번호와 모델 클래스 이름이 둘 다 같은 줄에만 — 못 얹은 줄은 알린다). 실패하면 고친 것을 두고
    그 파일을 `MC.rekeep` 에 적고, 다른 파일을 읽어 버리면 `#mc-info` 에 버린 것을 적는다.
  - 읽는 동안(`MC.reading`)은 미리 보기를 다시 묻지 않는다. **'바꾸기' 는 미리 보기가 답한 본문(`MC.planFor`)이 지금 고른 것(`mcBody()`)과
    같을 때만 켜지고 보낸다**(`mcRenderFoot`·`mcApply`) — 미리 보기의 표(`MC.seq`)는 고친 때 올린다.
- 상단 수치(`#counts`)는 한 줄이고 넘치는 칸은 통째로 빠진다 — 수치를 더하면 핵심인지 `.minor`(먼저 빠짐)인지 정할 것. 위 줄
  (`.stage-head`)에 단추를 더하면 1024px 창(가운데 504px)에서 '맞춤' 이 보이는지 볼 것.
- **오른쪽 칸의 높이(style.css `.sec.grow`·`.hist-list`)** — 박스 칸(`.sec.grow`)이 남는 높이를 갖고 편 동안 136px 아래로 안 줄며, 변경
  내역·예측 목록이 먼저 줄어든다. **오른쪽에 칸을 더하면 낮은 창에서 박스 칸이 최소 높이로 가는지 볼 것.** `.sec` 의 몸통에 `display` 를
  주는 줄을 더할 때는 **접힌 것을 빼고 줄 것**(`.sec.grow:not(.collapsed) .sec-body` — 같은 무게로 뒤에 오면 접기를 이긴다). 칸 머리
  (`.sec-head`)는 한 줄(`nowrap`)이다.
- **왼쪽 목록 폭** — 경계 손잡이(`#list-resizer`)를 끌면 app.js 가 `.layout` 의 `--left-w` 를 바꾸고(localStorage `listWidth`), CSS 의
  `--left-eff`(clamp)가 창 폭에 맞춰 줄인다(가운데 420px·오른쪽 칸은 남김, `--left-min`~900px). 창 크기 이벤트에 기대지 말 것(에뮬레이션으로
  창을 줄이면 resize 이벤트가 없다). 이미지 보기에서는 늘 `--left-min` 이다. 좌우 칸 폭을 다른 곳에 숫자로 박지 말 것(목록 끌기의 끝도
  보이는 `.panel-right` 폭으로 잰다).
- **좁은 창(1024px 아래 — 사용자 결정 '좌우 칸 줄이기 + 최소 폭')** — 창 1024 → 760px 사이에서 `--left-min` 250→180px·`--right-w`
  270→220px 로 곧게 줄어 가운데가 360px 아래로 가지 않고, 760px 아래는 `body { min-width: 760px }` + `html { overflow-x: auto }` 로 가로
  스크롤한다. 1024px 아래는 앱 이름(`.brand`)을 뺀다(760px 창에서 상단바가 넘쳤다). 1024px 이상은 그대로 250·270px.
  `tests/test_js_review_layout.py` 끝. 좁은 폭을 브라우저로 볼 때는 창 에뮬레이션을 768px 아래로 하지 말 것(모바일 흉내가 되어
  `innerWidth` 가 내용 폭으로 늘어난다) — 같은 출처 iframe 을 그 폭으로 띄워 재면 된다.

## 라벨링 화면

- **그리는 중 안내·빈 화면 안내·캔버스 위아래 줄·오른쪽 칸**(`tests/test_js_hints.py`·`tests/test_js_review_layout.py` 가 자리·키·CSS 를 본다).
  - 그리는 중 표시: `drawingKind()` 는 **`panDrawing` 과 같은 때여야 한다**. 표시는 **보이기만 한다** — 막는 것은 그대로 `polyKey`·
    `drawKeyBlocked`·`setStatus`. 표시는 `renderMode` 와 `draw` 가 맞추니 그리는 상태를 바꾸는 새 길을 만들면 둘 중 하나가 뒤따르는지 볼
    것. 띠의 키를 바꾸면 처리기도(테스트가 띠의 `<kbd>` 를 처리기에서 찾는다).
  - 빈 화면 안내 `emptyHint`(순수 함수): 상태 이름 표 `EMPTY_STATUS` 는 상태 칸(`#filter-status`)의 글과 같아야 한다. 안내 글·배치 이름·
    프로젝트 제목은 **글자로만** 넣는다(사람이 적는다).
  - 위 줄(`stage-head`) = 그리는 도구, 아래 두 줄(`stage-foot`) = 한 장을 끝내는 동작. **좁을 때는 창 폭이 아니라 가운데 칸 폭
    (`@container stage`)으로 가른다**(가운데 폭은 끌어 넓히는 왼쪽 목록에도 달렸다). 좁은 칸 규칙은 같은 무게의 바탕 규칙보다 **뒤에**
    있어야 이긴다. **넓이를 바꾸는 단추를 줄에 더하면 1100·1181·1280·1400px 창에서 `scrollWidth` 가 `clientWidth` 를 넘지 않는지 볼 것.**
  - 오른쪽 칸을 숨길 때는 그 칸의 hover 상태를 직접 끈다(템플릿 칸이 숨으면 `S.tplGhost` — 숨는 줄은 mouseleave 를 안 준다). 접힌 태그 칸
    머리의 `#tag-here` 는 1280 창에서 이 이미지의 태그가 보이는 유일한 자리다.
  - **키를 바꾸거나 더하면 단축키 전체 `KEY_SHEET` 도** 고칠 것(테스트가 목록의 키마다 실제 처리기를 찾는다). 클래스 칸 머리
    `.cls-cols` 의 폭은 줄의 `.here`·`.cnt`·`.idx` 와 같아야 한다.
  - 색: 채운 파랑(`--accent-2`)은 주 동작(`.btn-primary` = 승인 후 다음)에만 쓴다 — 토글·걸린 필터는 옅은 파랑, 고른 줄은 회색 바탕 +
    왼쪽 2px 파란 선.
- 라벨링 keydown 의 Space·Enter 는 Tab 으로 온 단추·링크면 그 단추에 맡긴다(`keyForControl`). **단추를 누른 뒤 `blur()` 하는 관례는
  그대로 둘 것**(Space 가 그 단추를 다시 누르지 않게).
- **사람이 보지 않은 것은 승인되지 않게.** 승인·건너뛰기·Q·W·E·T·새로 받기는 서로 겹치지 않는다(`navBusy()` — 도는 중에 들어온 것은
  버린다), Space·Enter·S 는 키 반복(`e.repeat`)을 버린다. 승인은 지금 이미지의 사진이 뜬 뒤에만(`S.imgId` — 로드는 `S.loadSeq` 로 마지막
  것만, 사진이 뜨기 전에는 앞 장 그림을 두고 캔버스 입력도 받지 않는다), 휴지통 이미지는 승인하지 않는다(검수 대기로 먼저). 상태를
  바꾸고 넘어가는 동안 단추는 넘어가는 장의 옛 상태 그대로다 — `S.cur.status` 는 바로 바꾸고(Space 가 휴지통 장을 승인하지 않게), 단추는
  다음 장이면 `loadImage` 가, 그 장에 머물면 `finally` 가 그린다(`tests/test_js_ui_races.py`).
- 자동 라벨링이 도는 중(`S.jobKind`)에는 승인 전에 서버 박스를 다시 보고 다르면 다시 읽는다. 이미지를 바꾸는 작업(`IMAGE_JOBS`)이 끝나면
  `syncCurrentAfterJob` 이 지금 이미지를 맞춘다(404 면 비우고 첫 장, 박스·상태가 같으면 다시 열지 않되 정보 칸 `CUR_META_KEYS` 는
  맞춘다 — `tests/test_js_sync.py`) — **학습·스캔은 넣지 말 것**(긴 학습이 끝날 때 되돌리기·확대가 날아간다). 서버 쪽 `AutoLabeler.run`
  도 시작 때의 (상태, 편집 버전)과 같을 때만 쓴다(`store.apply_prediction`).
- **↑·↓ 는 누르고 있으면 계속 넘어간다**(Space·Enter·S 와 달리 키 반복을 받는다) — 반복 입력은 앞 장이 다 뜬 뒤에만 넘긴다
  (`imageLoading()` — `S.loading`·`S.imgPending`). **입력이 올 때만 움직인다** — '누르고 있음' 을 따로 기억해 타이머로 넘기지 말 것(keyup
  을 놓치면 혼자 계속 넘어간다). `loadImage` 는 `loadImageNow` 를 감싸 어느 길로 끝나든 `S.loading` 을 내리고, `S.imgPending` 은
  onload·onerror 가 내린다 — **새 끝내기 길을 만들면 둘 다 볼 것**. 목록 끝에서 반복 입력은 같은 장을 다시 열지 않는다. `tests/test_js_nav.py`.
- **건너뛰기와 '검수 대기로' 는 한 번 묻는다(사용자 요청).** `skipOrAdvance` 는 건너뜀으로 내릴 때만 `confirm` 한다(상태를 바꾸지 않는
  '다음' 은 묻지 않는다). 아래 줄의 `검수 대기로`(`#btn-to-pending` → `backToPending`)는 승인됨·검수 끝·건너뜀·휴지통에서 보이고
  (`BACK_TO_PENDING`), 상태만 pending 으로 바꾸고 다음으로 간다. 둘 다 묻기 전에 `navBusy()` 를 보고, 답한 뒤 지금 이미지가 그대로인지
  다시 본다. 서버의 `/status` 는 어느 상태로든 받는다 — 막는 것은 화면뿐이다. pending 으로 돌린 승인 이미지는 `label --all` 이 예측으로
  덮는다(이력은 남는다, README).
- 끄는 박스는 `drag.box` 로 붙잡고 되돌리기는 처음 바꿀 때 쌓는다(`editDragBox`), 그 박스가 없어지면 끌기를 끝낸다(`dragLost`).
  크기 조절·새 박스는 1px 아래로 만들지 않는다(`tooSmall` — 서버는 w·h 0 을 422, 1e-4 이하를 조용히 버린다). 예측(P) 요청은
  200ms 미뤄 마지막 장만 보내고(`S.predSeq`) 이미지 보기에서는 보내지 않는다.
- **박스·영역을 고르려고 누른 손의 떨림은 옮기기가 아니다** — 옮기기·크기 조절·꼭짓점 끌기는 누른 자리에서 `CLICK_SLOP`(6 화면 px,
  곧은 거리 — `pastClickSlop`)을 넘어야 시작한다(이유·실측은 app.js 의 그 주석). 화면 끌기·다각형 첫 점의 4px 판정은 따로다. **mouseup 을
  놓쳐도 끌기는 끝난다** — 글자 선택을 끌어 옮기기는 `stopNativeDrag`(document 캡처 dragstart)가 막고, 놓친 mouseup 은 `onMouseMove` 가
  `e.buttons === 0` 이면 `onMouseUp` 으로 끝낸다. 마우스 처리기는 `tests/test_js_drag.py` 가 글자로 떼어 돌리니 이름·모양을 바꾸면 그
  `PARTS`·`OLD` 도 맞출 것. **끌기를 끝내는 새 길도 `onMouseUp` 을 거칠 것**(origin human·자동 저장이 거기 있다).
- **`미라벨로`(`#btn-unlabel` → `unlabelCurrent`)는 검수 대기에서만 보이고 한 번 묻는다.** 승인과 같이 `S.statusBusy`(`navBusy`)를 쥐고,
  저장이 먼저, 이 화면의 rev 를 싣고(409 면 다시 읽기), 보낸 뒤 `S.cur.status` 를 바로 unlabeled 로 둔다. 답에 rev 가 없어 그 장에 머물면
  다시 읽는다. 이미지 보기의 `bulkUnlabel` 은 고른 것 가운데 검수 대기만 보낸다. `tests/test_js_unlabel.py`. 이 단추가 보이면 1024px 창
  (가운데 501px)에서 윗줄(`foot-meta`)이 20px 모자라 둘째 줄로 간다(1100px 이상은 그대로 — 2026-12-07 잼). 일괄 수정을 되돌린 뒤 이미지
  보기면 칸을 새로 받는다(`renderBatches` → `galleryLoad`).

## 편집 버전·저장 충돌

- **편집 버전 `images.rev` 로 두 탭·작업의 저장이 서로를 덮지 않게 한다**(DB 트리거 `store._REV_TRIGGERS` 가 올린다 — 같은지만 본다).
  화면은 `S.cur.rev` 를 박스 저장·상태 바꾸기에 싣고 다르면 409(아무것도 안 씀). 박스 저장의 409 는 그린 것을 화면에 둔 채 사람이 고를
  때까지 다시 보내지 않고, 상태의 409 는 다시 읽고 다시 누르게 한다(보지 않은 것을 승인하지 않게). rev 를 안 보내는 옛 화면·도구는 덮는다.
  **서버가 지금 이미지를 바꾼 뒤 그 화면에 머무는 새 길은 응답·다시 읽은 `rev` 를 `S.cur.rev` 로 받을 것**(지금 받는 곳: `saveBoxes`·
  `restoreEntry`·`reloadCurrentBoxes`·`syncCurrentAfterJob`·`setStatusNow`). **자동 라벨링의 대상 고르기와 '시작 때 본 값' 은
  `store.predict_snapshot` 한 읽기다** — 부르는 쪽이 id 를 먼저 고르지 말고 `run(statuses=, work_batch=)` 로.
  `tests/test_edit_version.py`·`tests/test_js_conflict.py`.

## 가릴 영역 (화면)

- 저장(PUT boxes)의 `masks` 는 **그 화면에서 영역을 손댄 뒤로만** 싣는다(`S.masksTouched` — 안 실으면 서버가 그대로 둔다).
- 화면은 다각형 꼭짓점을 받은 값 그대로 든다({cx, cy, w, h} 로 오가지 않는다). 옮기기는 처음 꼭짓점(`drag.p0`)에서 옮긴 만큼으로
  센다(끝자리 잡음이 안 쌓이게).
- **그리는 동안(다각형 `S.poly`·영역 사각형 끌기 — `panDrawing`) 승인·넘기기는 막는다**(`polyKey`·`rectKey`·`setStatus` — 덮으려던
  자리 없이 학습에 들어가지 않게). Q·E·T 는 **키만** 막는다(버튼은 그대로). 다른 이미지·모드로 가면 그리던 다각형을 버린다
  (`polyCancel`). `polyTooSmall` 은 서버 `clean` 보다 넉넉하다(화면에 남은 것이 저장에서 조용히 빠지지 않게).
- 그리는 중의 W·A·S·D 화면 이동(`panKeyDown`·`panFrame`): 누르기 시작한 키는 뗄 때까지 `PAN.keys` 에 남아 반복 입력을 버린다(닫은
  뒤 W·A·D 로 새지 않게). 누르고 있음을 기억하므로 **keyup(`panKeyUp`)과 창 blur(`panStop`) 둘 다** 놓는다 — 그 처리기를 고치면 이
  둘을 지킬 것. 사각형 미리 보기는 화면만 옮겨도 다시 그려야 해서 `draw()` 안의 `drawRectDraft` 가 그린다. 새 박스(B)·SAM 범위(C)
  끌기에는 넣지 않았다(넣으려면 `rectDrawing` 의 `drag.mask` 조건). `tests/test_js_pan.py`.
- 서버를 다시 켜기 전에 페이지만 새로 고치면 새 app.js 가 옛 서버에 붙는다 — 다각형은 `/api/images/{id}` 의 `mask_poly` 가 참일 때만 쓴다.

## 클래스 칸

- **화면의 클래스 목록**: 지우기는 다시 누른 것을 버리고(`S.classRemoving`) 서버가 준 새 목록을 바로 그린다. 없어진 번호는 클래스 필터와
  `S.listAt` 에서 함께 뺀다(`dropGoneClasses` — `loadState` 와 지운 뒤 다시 받기 실패 둘 다). **`S.classes` 를 바꾸는 곳은 바꾸기 전 목록을
  넘겨 `dropGoneClasses(old)`**(이름이 바뀐 번호도 없어진 것, 이 탭이 몰랐던 번호는 그대로 — 규칙은 `classGone` 하나, `liveFilters` 도
  쓴다). 자동으로 뺀 때는 알리기만 하고 목록은 다시 받지 않는다(`noteGoneClasses`). 앞 필터로 되돌리는 길(`hcOpenFiltered`·`workOpen`)은
  `liveFilters(prev, 그때의 S.classes)` 로(`setFilters` 는 빼지 않는다 — 데이터 점검이 건 이 탭이 모르는 번호). 목록 밖 클래스는 박스를
  골라도 고른 클래스가 되지 않는다(`selectBox`). `×` 는 `opacity`·`pointer-events` 로 숨긴다(`visibility: hidden` 이면 Tab 이 안 닿는다) —
  줄 hover·고른 줄·`:focus-within` 에서 보인다.

## 영상 캡처 화면

- **영상 캡처에서 키는 `captureKey` 로만 간다 — V 도**(숨은 라벨링에 Space 승인·S·Q 가 먹으면 안 된다). 크게 보기는 `#cap-preview`.
- **뽑은 프레임은 끌지 않는다** — 크롬은 페이지 안 `<img>` 를 끌어도 파일로 실어 `#capture` 의 끌어다 놓기가 영상으로 받았다. 끌기가
  없으면 끌었다 놓은 것이 클릭이 되므로 칸 클릭에 새 처리를 더하면 `capWasDrag` 검사 뒤에 둘 것.
- 화면 `capReset` 은 타이머와 `C.startPending` 을 함께 버린다(`tests/test_js_capture.py`).

## 데이터 점검·작업 배치 화면

- **화면에 서버의 값을 따로 적지 말 것** — 박스 크기 칸 이름·'32px 미만' 도 `size_bins.edges` 로 만든다. '눈여겨볼 것'(`_notes`)에는
  숫자로 확인되는 것만 넣는다(많다·적다 같은 판단은 넣지 말 것).
- 눌러 넘기기의 상태 칸은 서버가 준 `list_status`(범위 all → 목록의 `live`, `all` 이 아니다)로 맞춘다. **`_list_where` 와
  `health_snapshot` 의 WHERE 는 같은 이미지를 줘야 한다**(`tests/test_health.py`). 넘기는 길은 기다리는 동안 다른 보기로 갔거나 다시
  받기 시작했으면 버리고, 목록을 못 받으면 필터를 되돌린다(`tests/test_js_health.py`).
- 데이터 점검은 키를 쓰지 않는다(`VIEWS` 표에 `key` 없음). **수치의 뜻을 바꾸면 health.py 머리말·README·화면 문구(index.html 의
  `title`)를 함께 고칠 것.**
- `setStatus` 는 승인 전 확인을 **먼저** 하고 그 뒤에 `approveTarget` 으로 갈 상태를 정한다(순서를 바꾸면 `tests/test_js_work.py` 가
  실패한다 — reviewed 는 `src/autolabel/CLAUDE.md` '작업 배치').
- 배치 열기(`workOpen`)는 `hcOpenFiltered` 와 같은 약속이다(저장 먼저 · 못 받으면 필터 되돌리기 · 받는 사이 다른 보기로 갔으면 끌고
  오지 않기). `/api/images/{id}` 의 `work` 는 `store.work_batch_brief`(장수를 세지 않는다 — 이미지를 열 때마다 부른다).
