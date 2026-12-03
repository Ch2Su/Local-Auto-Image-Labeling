# tests/ — 테스트 파일마다 지키는 것

2026-11-17 에 저장소 루트 CLAUDE.md '회귀 테스트' 의 뒤쪽 항목을 낱말 그대로 옮겨 왔다(그 파일이 매 세션 읽혀 크기를
줄이느라). 이 파일은 `tests/` 아래 파일을 다룰 때만 읽힌다. 돌리는 법·node 찾기·'버그를 고치면 테스트로 남긴다'·`cfg`
규칙은 루트에 남겼다. 테스트를 더하면 여기와 `tests/README.md` 의 표에 적을 것(2026-12-03 에 README 에서 옮겼다).

- `tests/test_js_parity.py` 가 '고치면 둘 다' 인 식(`maskCover`·`maskSlabs`·`sameRect`·`applyMaskTemplate`·`capNoTimeName`·`capName`·
  `MASK_MAX`·`MASK_DROP`·`MASK_SAME`·`MASK_MAX_PTS`)을 node 로 돌려 Python 과 견주고, 화면 스크립트(app·gallery·capture·health·work)의 문법도 본다. JS 선언을 글자로
  떼므로(맨 왼쪽 `function 이름(` … 맨 왼쪽 `}`, 한 줄 `const`) 그 모양을 바꾸면 테스트의 규칙도 맞춘다. 짝이 새로 생기면 거기에 더할 것.
  다각형 영역(2026-11-19)은 꼬이지 않은·꼬인·픽셀에 맞춘 다각형과 사각형을 섞은 708건을 끝자리까지 견준다(`poly_cover_cases`,
  다각형 입력은 `helpers.random_poly`) — 화면 쪽은 `ptsBox`·`polyMask`·`maskFromWire`·`maskToWire` 를 함께 뗀다.
- **다각형이 없는 박스의 덮는 몫이 그대로인지**는 `tests/test_masks.py` 의 `old_rect_cover`(다각형 전의 식을 옮겨 둔 것)로 본다 —
  사각형 식을 고치면 그 함수도 함께 고칠 것(그대로 두면 '옛 값과 같다' 가 틀린 기준이 된다).
- `tests/test_js_nav.py`(11-12)는 같은 규칙으로 app.js 의 이미지 넘기기(`step`·`imageLoading`·`openImage`·`loadImage`·
  `loadImageNow`)를 떼어 `tests/nav_harness.js` 에서 **그대로** 돌린다 — 키 반복·서버 응답·사진 도착만 가짜 시계로 일으키고,
  이 함수들이 부르는 그 밖의 화면 함수는 아무것도 안 하는 대역이 받는다. ↑·↓ 를 누르고 있으면 계속 넘어가는지(src/autolabel/CLAUDE.md)
  를 지킨다. 이 다섯 함수의 이름을 바꾸면 테스트의 `PARTS` 도 맞춘다.
- `tests/test_js_health.py`(11-15)는 같은 방식으로 health.js 의 화면 열기·이미지 보기로 넘기기(`hcLoad`·`hcLoadHeat`·
  `hcOpenCell`·`hcOpenIds`·`hcOpenFiltered` 와 그것들이 쓰는 함수 — 테스트의 `PARTS`)와 app.js 의 `noFilters`·`filterState`·
  `setFilters`(`APP_PARTS`)를 `tests/health_harness.js` 에서 돌린다 — 기다리는 일(서버 응답·목록 받기)에 단계마다 답하며 그
  사이에 '다른 보기로 감'·'조절 칸을 바꿈' 을 끼워 넣는다. 이름을 바꾸면 그 목록도 맞춘다.
- `tests/test_js_views.py`(11-15)는 app.js 의 보기 표 `VIEWS`(맨 왼쪽 `const VIEWS = {` … `};`)와 `viewOf`·`setView`·
  `viewKeydown` 을 돌린다 — 표에 `key` 없는 보기를 하나 더 넣어 Space·S·V 가 숨은 라벨링으로 새지 않는지, 표의 이름이
  index.html 의 단추·style.css 와 같은지 본다(src/autolabel/CLAUDE.md '보기는 `VIEWS` 표 한 곳').
- 11-16 에 더한 것(Gemini 리뷰 묶음 5): `tests/test_js_filters.py`(app.js `reloadList`·`clearFilters` 와 `listControls`·
  `setListControls` — 목록을 다시 받기 전에 저장하고, 못 하면 필터 칸을 되돌리는가), `tests/test_js_capture.py`(capture.js
  `capReset`·`capFlushStart`·`captureHide`, 11-17 부터 카메라 고르는 칸의 `키 · 장소` — app.js `camLabel` 과 `capRenderCameras`·`capCamEditOpen`·`capCamDelRender`), `tests/test_capture_commit.py`(넣는 도중 죽은 서버 — 손으로 만든 세션 폴더로),
  `tests/test_label_qa.py`(가릴 영역·모델이 모르는 클래스 — 써 둔 `preds.jsonl` 을 `--reuse` 로). JS 쪽은 함수를 글자로
  떼니 이름을 바꾸면 그 파일의 `PARTS` 도 맞춘다.
- `tests/test_health_dataset.py`(11-15)는 **진짜 학습 세트(`trainer.build_dataset`)와 내보내기(`export_yolo`)를 임시 폴더에
  만들어** 라벨 줄 수를 분할·클래스별로 `health.report` 와 견준다 — 가릴 영역이 빼는 박스의 판정(`masks.drops` — 11-24 부터 test 도)과
  칠하는가(`masks.paints`)를 셋 중 하나가 따로 적기 시작하면 여기서 어긋난다. test 장의 `ignore/` 그림이 칠할 바로 그 픽셀(`paint_array`)
  이고 평가 도구가 찾는 자리(`eval_test.ignore_path`)에 있는지도 본다. 그림 파일을 실제로 쓰는 몇 안 되는 테스트다(작은 JPEG 넉 장).
- **좌표가 '같은 자리' 인지는 반올림한 값을 견주지 말고 `masks.same_rect`(화면 `sameRect`)로 본다** — 네 좌표의 차가 모두
  `SAME`(7.5e-8) 이하. 11-12 에 테스트로 찾아 고쳤다: 소수 7자리 반올림 키는 픽셀에 딱 맞춘 좌표(2560·1280 폭)가 반올림 경계에
  자주 걸려, 화면이 영역을 {cx, cy, w, h} 로 들었다 되돌리는 끝자리 잡음만으로 다른 자리가 됐다(같은 템플릿을 두 번 더하면 겹쳐
  들어가고 빼기가 남겼다 — 손으로 그린 영역은 0건). 이유·수치는 `masks.py` 의 `SAME`. 좌표를 견주는 새 코드에서도 반올림 키를 만들지 말 것.
- `tests/test_js_pan.py`(11-20)는 같은 규칙으로 app.js 의 라벨링 keydown 처리기(`onKeydown`)와 다각형을 그리는 중의 W·A·S·D 화면
  이동(`panCode`·`panKeyDown`·`panKeyUp`·`panStop`·`panFrame`·`panBy`·`panClamp`, 상수 `PAN_DIR`·`PAN_KEY`·`PAN_SPEED`·`PAN_FAST`·`PAN`)과
  `polyKey`·`clampImg`·`toImage` 를 `tests/pan_harness.js` 에서 **그대로** 돌린다 — 시계·프레임(60fps)·키 입력(500ms 뒤 33ms 마다
  반복)만 가짜다. keyup 은 `panKeyUp`, blur 는 `panStop` 으로 보낸다(app.js 의 keyup·blur 처리기는 이름 없는 함수라 떼지 않는다 —
  연결은 브라우저로만 봤다). 대조로 onKeydown 에서 `PAN_LINE`(W·A·S·D 를 받는 줄)을 뺀 꼴도 돌려, 그리는 중의 W·A·S·D 가 도메인·
  예측 받기·건너뛰기·화면 끌기 모드로 새는 것을 이 모의가 실제로 가르는지 본다. 이름이나 그 줄을 바꾸면 `PARTS`·`CONSTS`·
  `PAN_LINE` 도 맞춘다. 그리는 동안 Q·E·T 를 막는 것(`polyKey`)도 여기서 본다 — 그리는 중이 아닐 때 원래 뜻으로 가는 대조와 함께.
  **2026-11-29 — 가릴 영역 사각형을 끄는 동안(사용자 요청 '사각형 모드에서도')**: `rectDrawing`·`panDrawing`·`drawKeyBlocked` 를
  함께 떼고, 장면의 `rect` 가 mousedown 이 두는 drag 모양(`mode: "new"`, `mask`)을, 'mouseup' 이 놓기를 흉내 낸다. 대조는 셋째 꼴
  `norect.js`(`rectDrawing` 몸통을 `return false` 로 — `RECT_BODY`·`RECT_OLD`, 고치기 전의 처리기)로 W·A·S·D 가 원래 뜻으로 새는
  것을 본다. 새 박스(mask 없음)·다른 이미지의 끌기는 원래 뜻 그대로인지도.
- `tests/test_tiling.py`(11-17)는 타일 추론의 합치기(`tiling.merge_cross`)를 검출 배열만으로 본다 — 차량 클래스끼리는 클래스가
  달라도 겹치면 하나만 남고, 사람과 탈것·덜 겹친 차는 남는가. 모델·GPU 를 쓰지 않는다. 11-20 부터 통째 자동 라벨링의 같은 정리
  (`cross_class_keep`·`plain_class_iou`)도 본다 — 같은 클래스는 건드리지 않고, 차량 규칙은 merge_cross 에 같은 클래스가 겹칠 수
  없는 문턱(1.1)을 준 것과 무작위 400벌에서 남는 것이 같아야 한다(지워지는 박스가 수백 개인 표본이다 — 표본을 바꾸면 그 수를 볼 것).
- `tests/test_predictor.py`(11-20)는 `AutoLabeler.run`(통째)을 가짜 모델로 돌려 DB 에 저장된 박스를 본다 — 모델은 정해 둔 검출을
  Ultralytics 의 `Boxes` 로 돌려준다(`.xyxy`·`.xywhn`·`.cls`·`.conf` 를 진짜와 같게). `labeler._model` 에 넣어 YOLO 를 올리지 않고,
  run 이 파일이 있는지만 보므로 빈 파일을 둔다. 2026-11-20 에 정리를 뺀 꼴로 돌려 실패하는 것을 봤다. 2026-12-02 에 입력 크기
  (통째 `predict.imgsz` 1280 · 타일 모드 `predict.tiles.imgsz` 640 · 안 적으면 predict.imgsz · 틀린 값은 모델 전에 멈춤)를 더했다 —
  가짜 모델이 받은 imgsz(`sizes`)와 `tiling.run_component` 대역이 받은 값을 본다. 고치기 전 코드로 여섯이 실패하는 것을 봤다
  ('안 적으면' 은 고치기 전에도 통과하는 지킴 테스트). **같은 날 타일 모드를 '통째 1280 + 조각의 작은 박스만'(사용자 '문턱 32')으로
  바꿨다** — 통째 성분은 predict.imgsz, 조각만 tiles.imgsz, 조각 박스는 긴 변(통째 입력 기준)이 `small_px` 미만만. test_predictor 는
  2000×1000 한 장으로 저장된 박스·`+tiles2s32`·기본 32·`small_px: 0`(옛 합치기 — 지킴), test_tiling 은 `detect` 의 문턱 배율(통째
  입력이지 조각 입력이 아님)·잘린 작은 박스·성분별 크기·설정 검사를 본다. HEAD 를 임시 worktree 로 떠 새 테스트를 돌려 일곱이
  실패하는 것을 봤다. 진짜 모델로 같은 길인지는 `runs/tile_size_1202/tile_size_eval.py --check`(T 와 G1280_32 대조)가 본다.
  **같은 날 조각 박스의 확대 확인(사용자 '조각 박스만 확인')** — test_tiling 은 `zoom_crop`(가운데·구석에서 밀기·32px 바닥·짧은 변
  한도), `zoom_conf`(`ZoomModel` — 크롭마다 정해 둔 검출을 torch 텐서 `boxes.data` 로: 같은 자리면 클래스 무관 최고값, 다른 자리·
  빈 결과·IoU 0.25 는 0, 16개씩 순서대로), `detect` 의 확인(`verify_detect` — `run_component`·`zoom_conf` 를 대역으로 갈아, 묻는
  것이 문턱을 지나고 잘리지 않은 conf 이상의 조각 박스뿐이고 통째 박스는 묻지 않는가 · 남은 박스의 conf 가 조각 것 그대로인가 ·
  `verify_px 0` 이면 안 묻는가 · `stats`), 설정 검사를 본다. test_predictor 의 타일 테스트는 `tiling.zoom_conf` 를 대역으로 간다
  (`small_tile_run(again=, asked=)` — **가짜 모델은 어떤 입력에도 정해 둔 검출을 돌려줘서, 안 갈면 확대 확인이 그 검출을 크롭
  좌표로 읽어 조각 박스를 버린다**): 기본 설정이 `+tiles2s32v64`·물어 온 박스·(본 수, 뺀 수)·요약 줄, 다시 안 나온 조각 박스는
  저장 안 함, `verify_px: 0` 이면 `+tiles2s32`. HEAD(37cf137)를 임시 worktree 로 떠 새 테스트를 돌리면 열이 실패하는데 함수가 없어서라
  (약한 확인), 고친 코드의 사본에서 규칙 열여덟(통째에도 확인·conf 미만도 묻기·잘린 박스 묻기·문턱과 같은 값·같은 자리 IoU·다른
  자리의 검출·정사각형 밀기·묶음 크기·크롭 좌표·32px 바닥·conf 바꾸기·뺀 수·0 을 없는 값으로·검사 둘·버전 표시·보고·요약 줄)을
  하나씩 깨뜨려 전부 실패하는 것을 봤다.
  진짜 모델로는 `runs/tile_size_1202/photos_variants.py --check`(제품 `detect` ↔ 측정의 `T2+V64@0.25`).
- `tests/test_server.py` 의 하루 사본(11-21)은 `server.datetime`·`store.datetime` 을 naive `now()` 만 바꾸는 가짜 시계(`_Clock` —
  UTC 기록은 진짜 시각)로 갈아 날짜를 넘긴다: 켤 때·같은 날·읽기 요청·날이 바뀐 뒤 첫 변경(사본이 그 변경 **앞**의 상태인지 박스 수로)·
  keep 0·사본을 못 떠도 저장되고 그날은 다시 안 함·동시 요청에 하나만(`_DailyBackup` 을 스레드 여덟로)·프로젝트 탭(`create_multi_app`)으로
  띄운 서버. store 쪽 시계도 갈아 두어
  고치기 전 코드(켤 때만 뜨던)로 돌리면 '날이 바뀐 뒤 첫 변경' 에서만 실패한다 — 2026-11-21 에 그렇게 실패하는 것을 봤다.
  **11-23 Gemini 리뷰:** 사본을 뜨는 동안 들어온 변경 요청이 기다리는지는 미들웨어(`_BackupOnWrite`)를 두 요청으로 불러 본다
  (사본 대역이 Event 로 멈춰 있는 사이 둘째 요청이 쓰지 않는가) — 위의 '스레드 여덟' 은 `run` 만 불러 `due()` 길을 지나지 않아,
  `day` 를 뜨기 전에 바꾸던 경합을 못 잡았다. 뜨다 실패한 사본이 파일을 남기지 않고 그날 다시 뜨는지는 `tests/test_store.py`
  (원본 쪽 연결을, 사본에 조금 쓰고 예외를 내는 대역으로 간다 — `store.copy_db`). 둘 다 고치기 전 코드에서 실패하는 것을 봤다.
- `tests/test_import_aihub_pm.py`(11-22)는 `tools/import_aihub_pm.py` 를 본다 — PM 줄 거르기(`clean_pm`: NaN·화면 밖·같은 물체에
  또 하나), **PM 박스를 단서로만 쓰는 규칙**(`plan_hints`: 탈것·탄 사람 후보의 자리, 모델 클래스를 AI Hub 종류로, 코드 15 는
  그대로, 모델 박스 하나는 PM 박스 하나에만, PM 박스 밖의 세워 둔 탈것은 그대로), 같은 카메라 자리 판정(`same_camera` —
  밝기 상관으로는 다른 화면인 주간·야간을 특징점 정합으로, 특징점도 안 맞는 것을 윤곽 무늬로), 그리고 임시 폴더의 작은 가짜
  AI Hub 폴더(연출 그림은 zip 안에)와 가짜 모델로 색인 → 고르기 → 넣기(파일 바이트·카메라 등록·검수 대기 행·scan 이 건너뛰는지·
  다시 돌리면 이어지는 번호)와 실패했을 때 되돌리기를 끝까지 돌린다. 가짜 프레임은 장면 번호로 정해지는 다각형·선 무늬다 —
  **칸 무늬(가로·세로 변뿐)로 만들면 윤곽 방향 무늬가 장면마다 같아져 전부 같은 자리가 된다**(11-22 에 겪음). 왼쪽 위 16×16
  칸의 밝기가 가짜 모델이 낼 차 수다. 2026-11-22 에 규칙 여섯(코드 15·특징점 정합·윤곽 무늬·같은 물체 중복·후보 자리·
  '모양만 다름')을 하나씩 끄고 돌려 해당 테스트가 실패하는 것을 봤다. 목록 파일은 `ah.resolve` 를 갈아 임시 폴더에 쓴다
  (안 갈면 저장소의 `runs/aihub_pm/` 에 남는다). **11-23 — AI Hub 는 전부 train(11-27 에 풀었다 — 지금은 넣을 때 새 카메라에 고정이 **안** 적히는가, 넣는 실행이 고정 안 된
  카메라를 알리지 않는가를 본다):** 그때는 넣을 때 새 카메라에 `split: train` 이
  적히는가, `pin_plan`·`pin_train`(`--pin-train`)이 고정이 빈 `ah-NNNN` 만 고치는가(사람이 test 로 적은 것·이미지가 이미 val 에
  든 카메라·`hw-01`·키 꼴이 다른 `ah-x` 는 그대로, 이미 train 에 든 것은 막지 않는다), 보기만일 때 안 쓰는가, AI Hub 폴더 없이
  도는가(`main()` 을 `sys.argv` 로). 여러 카메라를 한 번에 고치는 `provenance.set_splits` 는 `tests/test_provenance.py` 가
  본다 — 그 줄만 바뀌는가(LF·CRLF), `edit_camera` 를 하나씩 부른 것과 바이트까지 같은가, 쓰기 전 파일 하나, 없는 키·못 고치는
  한 줄 꼴 항목이 하나라도 있으면 아무것도 안 쓰는가, 다시 읽어 확인하는 그물(`_edit_camera_text` 를 다른 카메라까지 건드리게
  갈아 끼워 본다). 그날 규칙 열세 가지를 메모리에서만 끄고 돌려 전부 실패하는 것을 봤다. **같은 날 — 손으로 고른 그림 점검
  (`--check`):** DB 에 도구가 넣은 둘·사람이 `ah-0101` 로 넣은 하나·직접 모은 카메라의 하나를 두고(`put` — 파일과 행을 함께),
  고른 폴더 13장이 같은 그림·같은 영상·같은 자리(주간·야간)·준 것끼리(영상·자리·바이트)·못 읽음·새 것으로 갈리는지, 직접 모은
  카메라와는 자리를 견주지 않고 바이트만 견주는지, `main()` 이 DB·등록 파일·그림을 그대로 두고 목록만 쓰는지 본다. 그리고
  사람이 `ah-NNNN` 으로 손으로 넣은 영상을 넣는 실행이 다시 고르지 않는지(`known`). **파일 이름은 전부 `T…`·`zz_…` 로 지었다 —
  Windows 는 경로를 대소문자 없이 정렬해서, 소문자로 시작하는 이름을 섞으면 '앞의 파일' 이 OS 마다 달라진다.** 장면 번호는
  서로 다른 것으로 확인된 것(1·2·22–27)만 썼다. 그날 규칙 열한 가지를 메모리에서만 끄고 돌려 전부 실패하는 것을 봤다.
  **같은 날 Gemini 리뷰:** 이름만 바꾼 사본(`zz_a`·`zz_b`)이 앞의 파일의 판정(같은 자리·같은 영상)을 받는가, 깨진 파일과 그 사본이
  둘 다 '못 읽음' 이고 같은 영상의 읽히는 파일을 겹침으로 만들지 않는가(제 폴더를 쓴다 — `picked` 는 두 테스트가 장수까지
  단언해서 건드리지 않았다), DB 가 없으면 네 실행 모두 멈추고 아무것도 만들지 않는가, 보기만 하는 실행이 다각형 열을 뺀 옛 DB
  (`ALTER TABLE … DROP COLUMN` 으로 만든다)에 열을 더하지 않는가, 꼴이 다른 `ah-x` 를 알리는가. 고치기 전 도구로 돌려 넷 다
  실패하는 것을 봤다. 따옴표 없이 쓴 숫자 키(`101:`)의 고정·고치기·빼기는 `tests/test_provenance.py`.
- `tests/test_import_aihub_mv.py`(11-30)는 `tools/import_aihub_mv.py`(AI Hub 다각도 CCTV — 장소 하나 = 카메라 키 하나)를 본다. 가짜
  AI Hub 폴더는 모듈에 한 번 만든다 — 부분마다 원천 zip(OpenCV `mp4v` 로 만든 320×184·12프레임 mp4)과 라벨 zip(사건 Json), 깨진
  Json·영상이 없는 사건·라벨의 화면 크기가 영상과 다른 사건. 프레임의 왼쪽 위 32×32 칸이 가짜 모델이 낼 차 수(× 20), 오른쪽 위
  칸이 프레임 번호(× 20 — mp4v 의 뭉개짐이 ±3 쯤이라 20 간격)다. 장면 무늬는 PM 테스트와 같은 다각형·선(1·22–25). 본다: 탈것 종류
  (사건 종류·CoT 낱말 하나), 박스 자르기·버리기, 두 부분을 다 읽기, zip 안 영상에서 **그 프레임**을 읽고 푼 파일을 지우기, 사건
  종류를 번갈아(종류 둘이 사건 둘씩 — 씨앗 여섯에서), 가져간 사건·종류 모름·작은 박스 빼기, 붐빔·영상 없음·크기 다름, 다른 AI Hub
  그림(PM)과 같은 자리 건너뛰기, 장소가 다른데 같은 자리인 짝(같은 장소끼리는 안 견줌), 넣기(장소째 카메라 셋·검수 대기 행·바이트·
  촬영 시각·scan 이 건너뜀·밖으로 안 보냄)와 다시 돌리면 같은 장소는 같은 키·넣은 사건은 다시 안 고름, 되돌리기, 보기만이 DB·등록
  파일을 그대로 두는가(`main()` 을 `sys.argv` 로 — `pm.Labeler` 를 가짜 모델로 갈아). 그날 규칙 열넷을 저장소 사본이 아니라 그
  자리에서 하나씩 깨뜨려(스크래치 스크립트가 바이트로 되돌림) 전부 실패하는 것을 봤다 — 처음에 '번갈아'·'화면 크기 확인' 둘이
  살아남아 사건(es_e0007·0008, P5)을 더했다.
- `tests/test_label_qa_claude.py`(11-23)는 `tools/label_qa_claude.py` 가 **밖으로 보내면 안 되는 그림(AI Hub — 출처 `aihub_pm`
  이거나 카메라 키가 `ah-` 로 시작)을 요청에 싣지 않는지**를 본다(같은 날 리뷰 뒤로 대조군·클래스 설명도 조금 — 끝에). `anthropic` 모듈을 가짜로 갈아 끼우고(`sys.modules`) 키 읽기
  (`load_api_key`)도 갈아 `main()` 을 끝까지 돌린다 — 보내도 되는 그림은 회색, 안 되는 그림은 자홍색 JPEG 이라 **요청에 실린
  그림의 평균 색**으로 어디서 왔는지 안다. 본다: 후보·양성·음성 대조군 어디에도 안 들어가는가, `--dry-run` 이 그 크롭을 안
  만드는가, 이 규칙 전에 남긴 `items.json` 의 항목도 빼는가(그리고 '지운 이미지' 로 잘못 알리지 않는가), 그 그림의 후보뿐이면
  아무것도 안 보내고 멈추는가, 카메라 열이 없는 옛 DB, 규칙이 `import_aihub_pm` 의 `SOURCE` 와 같고 키는 그 도구의 `KEY_RE` 를
  전부 덮으며 더 넓은가(`ah-12`·`ah-0101a` 도 막는다 — 같은 날 Gemini 리뷰: 전에는 `ah-NNNN` 만 막았다). 2026-11-23 에
  규칙 일곱 가지(전체·출처만·키만·그릴 수 있는 그림에 넣기·후보 안 빼기·남은 목록 안 빼기·뒤의 둘을 함께)를 메모리에서만 끄고
  돌려 실패하는 것을 봤다 — 그림이 실제로 나가는 두 경우는 색 단언에서 걸렸다. **대조군과 가릴 영역(같은 날 리뷰):** 보내도 되는
  그림마다 오른쪽 라벨을 통째로 덮는 영역을 두고 씨앗 여덟 개로 뽑아, 양성이 반 넘게 덮인 라벨이 아니고 음성이 영역 밖인지 본다
  (고치기 전에는 씨앗 0 의 음성 대조가 영역 한가운데였다). responder·cone 에 설명이 있고 판정 문구가 라바콘을 말하는지도.
- **작업 배치 (2026-11-23)** — `tests/test_workbatch.py`(store·workbatch·서버 API·스캔 작업·`labeler.py scan`·영상 캡처의 넣기를
  서버째로), `tests/test_upload.py`(웹 이미지 넣기 — 서버 API 와 `UploadManager` 를 따로), `tests/test_js_work.py`(app.js `approveTarget`·
  `approveText`·`workLabel`·`workTodo`·`setStatus`·`setStatusNow`·`nextAfter`·`listUrl`·`tagQuery`, work.js `workFirstStatus`·`workOpen`·
  `upExtOk` — `APP_PARTS`·`OPEN_APP_PARTS`·`WORK_PARTS`), `tests/test_work_batch_tool.py`(`tools/work_batch.py` 를 `sys.argv` 로).
  그림은 작은 진짜 JPEG 이다(스캔·올리기가 열어 본다 — 색이 다르면 바이트가 달라 중복 검사에 걸리지 않는다). 옛 DB 는
  `test_workbatch.OLD_IMAGES`(work_batch 열이 없는 images 표)로 만든다. 2026-11-23 에 규칙 스물일곱 가지를 하나씩 끄고 돌려 전부
  실패하는 것을 봤다(하나는 원래 코드와 뜻이 같은 변형이라 그 대신 '승인 전 확인보다 먼저 갈 상태를 정하는' 변형을 돌려 봤다).
  `test_js_filters.py`·`test_js_health.py`(+`health_harness.js`)·`test_js_views.py` 도 배치 필터·보기에 맞춰 늘렸다.
- **테스트는 `YOLO_AUTOINSTALL=false` 로 돈다**(conftest, 2026-11-23) — Ultralytics 가 올라온 프로세스에서 못 알아보는 그림을
  열면 `pi-heif` 를 이 `.venv` 에 설치하려 들었다(올리기 테스트가 전체 실행에서만 그렇게 실패했다 — 앞선 테스트가 Ultralytics 를
  올려 둔다). `tests/test_yolo_io.py` 가 `image_size` 는 원래의 `Image.open` 으로 여는지 본다(갈아 끼운 것을 흉내 낸 대역으로).
- `tests/test_ignore_regions.py`(11-24)는 **test 의 가릴 영역 = 채점에서 뺄 자리**(사용자 결정 — masks.py 'test 의 영역')를 본다:
  쓰는 곳(`masks.write_ignore` — 학습 세트·내보내기·`test_baseline.build_split`)과 찾는 곳(`wsl/eval_test.ignore_path`)이 같은가,
  박스 안 픽셀 몫(`covered_px`·`drop_ignored`), 그리고 `IgnoreValidator.update_metrics` 가 레터박스 입력 좌표(배율 0.5·위아래 여백
  140)를 원본으로 되돌려 그 자리에 반 넘게 든 예측만 빼는가 — 검증기는 `__new__` 로 만들고 부모 `DetectionValidator.update_metrics`
  를 받아 적는 대역으로 간다(모델·데이터 없이). 그날 `ops.scale_boxes` 줄을 빼고 돌려 이 테스트가 실패하는 것을 봤고, 진짜
  `model.val`(yolo26n·Ultralytics 예제 그림 bus.jpg·CPU)로도 돌려 영역이 없으면 mAP50 0.995, 왼쪽 반을 덮으면 그 자리의 예측이
  빠지는 것을 봤다(스크래치 스크립트 — 모델이 필요해 테스트로 두지 않았다). **Ultralytics 를 올리면 이 테스트도 볼 것** —
  `update_metrics`·예측 사전 꼴·`scale_boxes` 에 기댄다(꼴이 다르면 검증기가 멈춘다).
- `tests/test_its_incident_clips.py`(11-24)는 `tools/its_incident_clips.py` 의 고르기를 네트워크·키 없이 본다 — 반경 안 가장
  가까운 카메라, 칸(약 2km)보다 넓은 반경, 돌발과 같은 도로 유형의 카메라만, 드문 유형 → 차로 돌발 → 최근 것 순서, 기본 반경 200m(11-30), 같은 카메라는 한 번,
  끝난 돌발·현장이 없는 돌발(정체·이동 작업) 빼기, 좌표·주소 없는 줄 버리기, 오류 글에서 키 지우기, mp4 가 아닌 응답은 파일을
  남기지 않기(`urlopen` 을 대역으로).
- `tests/test_segmenter.py`(11-25)는 SAM 클릭의 '작게 나오면 주변만 잘라 다시'(`segmenter._ask_crop`)를 가짜 predictor 로 본다 —
  set_image 에 들어온 것(경로 = 통째, 배열 = 잘라 낸 칸)과 프롬프트에 따라 원본 픽셀 좌표의 사각형 하나를 마스크로 돌려준다
  (잘라 낸 칸이 원본의 어디였는지는 `_image_array` 를 감싸 배열에 붙인다). 본다: 큰 결과는 다시 묻지 않음, 작은 결과·마스크 없음은
  칸으로 다시 묻고 칸 좌표로 옮긴 프롬프트를 넘김, 칸을 그림 안으로 밂, 칸 가장자리에 닿은 결과는 버리고 통째 결과, 좌표를
  원본으로 되돌림, 잘라 넣은 뒤 다음 클릭은 통째 그림을 다시 인코딩, `crop_below: 0` 이면 끔, 잘라 낼 그림을 Ultralytics 와
  같은 함수로 읽음(EXIF 회전 사진). 2026-11-25 에 규칙 여섯을 하나씩 빼고 돌려 전부 실패하는 것을 봤다. 진짜 모델로는
  `runs/sam_click_bench/check_segmenter.py` 가 측정(thybrid 64)과 같은 IoU 가 나오는지 본다(테스트 아님 — 모델·DB 가 필요하다).
- `tests/test_eval_test.py`(11-15)는 `wsl/eval_test.py` 의 `at_conf`(놓침·헛 박스)가 conf 0.25·IoU 0.45 로 세어지는지 본다 —
  Ultralytics 8.4.212 의 검증기는 혼동 행렬을 val 의 conf 0.001·IoU 0.5 로 세서, 같은 119장에서 헛 박스가 에러 없이 20 → 988 이
  됐다(mAP 는 8.4.142 와 같았다 — docs/experiments.md '새 풀 프레임 데이터'). **Ultralytics 를 올리면 이 테스트부터 볼 것.** val 에
  `conf=0.25` 를 넘겨 고치지 말 것(mAP 까지 0.25 위에서만 센다) — 혼동 행렬이 받는 값만 바꾼다(`pin_confusion_thresholds`).
  11-28 에 IoU 문턱별 AP(`ap_iou`, Ultralytics `box.all_ap` — 행은 `ap_class_index` 순서)를 더했다: 클래스마다·전체 평균이 맞는가,
  `all_ap` 가 비면 칸만 빼는가. 같은 날 더한 `--heads`(one2many+NMS·one2one)는 모델이 필요해 테스트가 없다 — 헤드마다 모델을
  새로 읽는 이유(`Detect.fuse` 가 안 쓰는 헤드를 지운다)는 yolo26n 으로 손으로 봤다(docs/experiments.md 11-28 절).
  12-02 에 `at_conf` 에 혼동 행렬 그대로(`matrix` — [예측][정답], 끝 = 배경 · `matrix_names`)를 더했다 — 같은 테스트가 줄·칸을 본다
  (고치기 전 코드로 KeyError 실패를 봤다).
- **Gemini 리뷰 묶음 6 (2026-11-25)** — 전부 고치기 전 코드로 돌려 실패하는 것을 봤다. `tests/test_workbatch.py` 의 꺼진 넣기
  다시 하기(`cut_short_session` — 프레임의 일부·전부를 unlabeled 로 옮겨 두고 상태가 `committing` 인 세션을 손으로 만든다:
  전부 옮긴 때도 스캔하는가, `registered`·`other_new`·배치 장수, 이미 등록된 이름뿐이면 스캔하지 않는가), `tests/test_js_capture.py`
  의 `capShowResult`(옮겨 둔 프레임을 등록한 결과를 '넣은 것이 없습니다' 로 적지 않는가), `tests/test_upload.py` 의 받는 중인
  파일(넣기 409 · 확인하는 사이에 다 받은 파일이 묶음에 드는가 · 늦게 닿은 파일의 이름 예약 · 도중에 죽은 요청),
  `tests/test_capture_commit.py` 의 영상 올리기 상한, `tests/test_store.py`·`tests/test_split.py` 의 '라벨에 남는 박스로 세기'
  (분할 쪽은 가려진 박스 20개짜리 장이 라벨 있는 두 장을 한 분할로 모는 네 장짜리 경우 — 라벨에 남는 수는 테스트가
  `masks.split_boxes` 로 따로 센다), `tests/test_health.py` 의 고정 분할 카메라, `tests/test_predictor.py` 의 타일 모드
  (`tiling.run_component` 만 정해 둔 검출로 갈아 끼운다), `tests/test_yolo_io.py` 의 그림 열기(패키지에 `Image.open` 을 직접
  부르는 줄이 없는가 — **주석·문서 글에도 그 글자를 여는 괄호까지 쓰면 걸린다**, 그리고 새 프로세스로 `import autolabel` 의
  `YOLO_AUTOINSTALL` 기본값), `tests/test_its_incident_clips.py` 의 번호·주소 거르기. **본문을 그대로 받는 처리 함수는
  `helpers.post_endpoint` 로 꺼내 `helpers.StreamBody` 를 넘겨 직접 부른다** — TestClient 는 본문을 한 번에 줘서 '몇 조각째에서
  멈췄나'·'도중에 취소됐다' 를 만들 수 없다. `wsl/sync_dataset.sh` 의 `ignore/` 맞추기는 테스트가 없다(WSL 의 임시 폴더에서
  손으로 돌려 봤다 — 복사 · 지운 그림 걷기 · 원본에 폴더가 없을 때 비우기).
- **Gemini 리뷰 묶음 7 (2026-11-27)** — 전부 고치기 전 코드로 돌려 실패하는 것을 봤다. `tests/test_store.py` 의 '드문 클래스 먼저'
  점수(덮인 자리의 pickup 0.99 가 통째로·꼭 반(다각형)·40% 덮인 세 장과 다 덮인 한 장), `tests/test_health_dataset.py` 의 내보내기
  (라벨만 내보낸 요약 문구 · 영역이 있는 train·test 그림을 깨뜨리면 그 id 를 말하고 멈추는가 · 너무 큰 그림 예외는 `write_masked`
  를 갈아 끼워), `tests/test_jobs.py`(진짜 `JobManager` — 조각은 `_install_tees()` 가 준 tee 에 직접 쓴다: pytest 가 테스트마다
  sys.stdout 을 갈아서 print 는 첫 테스트에서만 로그에 닿는다. CR·LF 는 `chr()` 로 적었다 — 함정 6), `tests/test_js_sync.py`
  (`syncCurrentAfterJob`·`sameBoxes`·한 줄 `const CUR_META_KEYS` — 이름·모양을 바꾸면 `PARTS` 도), `tests/test_yolo_io.py` 의
  모델을 올리는 도구 목록(`import_aihub_pm`·`label_qa`·`import_virat`·`legacy_groups`·`wsl/eval_test.py` — 모델을 올리는 도구를
  더하면 그 목록에 넣을 것).
- **Gemini 리뷰 묶음 8 (2026-11-27)** — 전부 고치기 전 코드로 돌려 실패하는 것을 봤다. `tests/test_tidy.py`('도는 사이' 는 진행
  알림 `progress` 에서 만든다 — 장마다 그 장을 다루기 직전에 불린다. DB 실패는 `autolabel.store._now` 를 예외로 갈아, 파일을
  옮긴 뒤 경로를 고치는 자리에서 낸다), `tests/test_upload.py` 의 카메라 키 바꾸기·지우기, `tests/test_crop_images.py`(원시
  100×60 에 Orientation 6 을 적은 진짜 JPEG — 화면 60×100), `tests/test_workbatch.py` 의 등록 파일 읽는 횟수
  (`server.load_cameras` 를 세는 것으로 갈아), `tests/test_js_lists.py`(`loadState`·`loadSplits`·`listRequest`·`listStale`·
  한 줄 `const LIST_LAST` — 요청마다 풀어 줄 손잡이를 쥐고 응답 순서를 뒤집는다), `tests/test_server.py` 의 목록 상한,
  `tests/test_yolo_io.py` 의 '모델을 올리는 도구의 함수를 가져다 쓰는 도구'(가져오는 줄로 찾는다 — `domain_review.py`).
- **Gemini 리뷰 묶음 9 (2026-11-29)** — 고친 것 열여섯을 저장소 사본에서 하나씩 되돌려 전부 실패하는 것을 봤다(P1 은 고치기 전
  `_rel_target` 꼴로도 — 그때 둘이 DB 폴더 밖 파일로 고쳐졌다). `tests/test_image_relpath.py` 의 밖을 가리키는 rel 아홉 가지(`../`·절대·
  드라이브·`\`·`.`·빈 조각·NTFS 스트림 `:`)와 DB 폴더 안의 링크가 밖으로 이어지는 것 — **링크는 심볼릭 링크를 못 만드는 Windows 에서
  정션으로 만든다(`dir_link` — 건너뛰지 않게, CI 는 건너뜀을 실패로 친다)**. `tests/test_upload.py` 끝의 넷(넣기 전에 생긴 폴더 파일·
  기다리는 새 키를 피하는 자동 번호 — 영상 캡처의 `_auto_camera` 는 `SimpleNamespace(video=…)` 세션으로 직접 부른다 — ·받다가 멈추기
  둘, 디스크는 `shutil.disk_usage` 를 갈아). `tests/test_js_pan.py` 의 사각형 끄는 중 Space·Enter·↑·↓·Esc(`rectKey` 를 PARTS 에)와
  대조(`norect`), `tests/test_js_work.py` 의 `hold_rect`(`rectDrawing` 대역은 `sc.rect`), `tests/test_js_hints.py` 의 띠 키는 다각형
  `polyKey`·사각형 `rectKey` 로 따로. `tests/test_refiner.py` 의 클래스 순서가 다른 두 실행·`--overwrite`, `tests/test_wsl_optional.py`
  의 동기화 스크립트.
- `tests/test_wsl_paths.py`(11-28)는 WSL 스크립트가 저장소 자리를 제 위치에서 구하는지 본다 — 파이썬은 ast 로 문서 글(docstring)을 뺀
  문자열에, 셸은 `#` 로 시작하지 않는 줄에 `/mnt/<글자>/` 가 있으면 실패한다(주석·머리말의 노트북 예시는 괜찮다). `train_wsl.main()` 을
  없는 데이터로 불러 안내가 `REPO` 경로를 찍는지도. 셸 스크립트를 실제로 돌리지는 않는다(돌리면 데이터셋이 있는 PC 에서 WSL 홈으로
  복사한다) — 11-28 에 WSL 에서 손으로 돌려 데스크탑의 `/mnt/c/…` 를 찍는 것을 봤다. 고치기 전 코드로 돌려 셋 다 실패하는 것을 봤다.
- `tests/test_paths.py`(11-28, 포터블 앱 1단계)는 `paths.AppPaths` 를 본다 — 개발 모드의 값이 그 전의 `ROOT` 와 같은가(설정 파일·
  상대경로·`weights/`·`web/`), 패키지에서 `__file__` 로 자리를 구하는 곳이 `paths.py`(와 2단계에서 옮길 `wsl_train.py`)뿐인가,
  `LAL_USER_DATA`, 배포판(얼린 실행)의 포터블 표식·OS 기본 자리 — 실행 파일·번들·OS·환경 변수는 `discover()` 인자로 흉내 낸다.
  고치기 전 코드로 돌리면 `__file__` 검사와 `.gitignore` 검사 둘만 실패한다(나머지는 값이 같아서 — 이 단계는 동작을 바꾸지 않는다).
- `tests/test_wsl_optional.py`(11-28, 포터블 앱 2단계)는 WSL 학습이 Windows 의 선택 기능인지 본다 — 새 프로세스로 `import autolabel.server`
  뒤 `autolabel.wsl_train` 이 올라오지 않았는가, `sys.platform` 을 `linux` 로 갈아 `check()`·`/api/wsl`·작업 요청이 WSL 을 부르지
  않는가(`subprocess.run` 을 부르면 실패하는 대역), 작업이 GPU 를 잡지 않는가(`jobs._gpu_owner`), 화면의 `refreshWslButtons`(node —
  `supported: false` 면 감춤, 옛 서버·오류면 보이되 꺼짐). 다른 OS 에서 실제로 돌려 본 것은 아니다. 고치기 전 코드로는 따로 만든
  worktree 에서 돌려 다섯 다 실패하는 것을 봤다(작업 트리를 되돌리는 동안 다른 세션의 자동 커밋이 옛 코드를 담지 않게).
- `tests/test_devices.py`(11-28, 포터블 앱 3단계)는 `devices.resolve_device`·`Config.device` 를 본다 — `torch.cuda.is_available`·
  `torch.backends.mps.is_available` 을 갈아 CUDA·MPS 가 있고 없는 PC 를 흉내 낸다(실제 GPU 없는 PC·macOS 는 아니다). 새 프로세스로
  `import autolabel.config, autolabel.server` 뒤 `torch` 가 올라오지 않았는지도. 고치기 전 config.py 로는 worktree 에서 '키가 없으면
  auto' 테스트가 실패하는 것을 봤다(`devices.py` 만 옮겨 놓고). **같은 날 사용자 결정으로 auto 가 MPS 를 고르지 않게 바꿨다** — MPS 가
  있어도 CPU 이고 MPS 를 묻지도 않는가(`is_available` 을 세는 대역), `sys.platform` 을 `darwin` 으로 갈면 `MAC_NOTE` 를 한 번만 찍는가,
  `mps` 를 적으면 그대로인가, `autolabel._set_env_defaults` 가 macOS 에서만 `PYTORCH_ENABLE_MPS_FALLBACK=1` 을 두고 정해 둔 값은 그대로
  두는가. 규칙 다섯(MPS 고르기·알림 없음·알림 매번·폴백을 모든 OS 에·정해 둔 값 덮기)을 사본에서 하나씩 끄고 돌려 전부 실패하는 것을 봤다.
- `tests/test_build_vehicle_crops.py`(11-28)는 `tools/build_vehicle_crops.py`(VehicleRefiner 크롭 — docs/vehicle-refiner.md)를
  `main()` 으로 돌린다: 가릴 영역이 반 넘게 덮은 박스는 빼고 세는가(원본 DB 바이트는 그대로), Orientation 6 사진(원시 100×60 → 화면
  60×100, 빨간 자리)을 화면 기준으로 잘라 크롭 평균색이 빨강인가, 넓히기(15%)가 그림 안에서 멈추고 가장자리 표시, 그림 크기가 DB 와
  다르면 건너뛰기, 기준 세트(`images/<분할>/<이름>__<해시>.jpg`)의 test 에 든 카메라의 다른 장까지 `fold=test`, 같은 자리 짝은 한
  그룹·한 fold·`local_only=1`, `assign_folds` 가 그룹을 쪼개지 않고 responder 하나짜리 그룹 다섯을 fold 다섯에 하나씩, 표식 없는
  폴더는 안 쓰고 표식 있는 폴더는 지난 크롭을 지움, 보기만이면 폴더를 안 만듦. 그날 규칙 여덟(가려짐 빼기·EXIF·test 빼기·짝·
  local_only·드문 클래스 먼저·표식·크기 확인)을 메모리에서만 끄고 돌려 전부 실패하는 것을 봤다.
- `tests/test_dataset_swap.py`(11-28, 포터블 앱 4단계)는 `build_dataset` 의 '검사 → 옆 폴더(`dataset.building`)에 만들기 → 바꿔
  끼우기' 를 본다 — 진짜 작은 JPEG 세 장으로 한 번 만들어 둔 뒤, 가릴 영역이 있는 그림을 깨뜨려 멈추게 하거나·승인을 풀거나·
  두 번째 이름 바꾸기(`Path.rename` 을 `.building` 에서만 실패하는 대역으로)를 막아도 옛 세트의 파일 목록이 그대로이고 옆 폴더가
  안 남는지, 옛 세트의 `.npy`·`.cache` 만 먼저 지우는지, 지난번 잔재(`.building`·`.old`)를 치우는지. 고치기 전 코드로는 worktree 에서
  여섯 중 다섯이 실패하는 것을 봤다('다시 만들면 바뀐다' 는 전에도 됐다).
- `tests/test_schema_version.py`(11-28, 포터블 앱 5단계)는 `store.SCHEMA_VERSION`·`schema_version` 을 본다 — 새 DB·번호 0 인 DB·작업
  배치 열이 없는 옛 DB(`test_workbatch.old_db` — 작업 배치·상대경로를 사본 하나로)를 열면 지금 번호가 되고 행 수가 그대로인가, 더 새 번호의
  DB 는 파일 바이트를 그대로 두고 거절하는가(사본도 안 뜬다), `copy_db` 가 번호를 옮기는가. 1 → 2(6단계): `rel` 열을 지운(`DROP COLUMN`)
  번호 1 의 DB 가 `_before_relpath_` 사본 뒤 rel 을 채우는가(DB 폴더 밖은 NULL). 2 → 3(11-29): 트리거와 `rev` 열을 지운 번호 2 의 DB 가
  `_before_rev_` 사본 뒤 rev 0 에서 시작하고, 같은 초의 세 저장·상태 바꾸기가 다 다른 버전이며, 작업 배치는 버전을 안 올리는가.
  **스키마를 바꾸는 새 마이그레이션은 번호를 올리고 여기에 'N-1 → N' 을 더할 것.**
- **2026-11-29 GPT-6.2 Astra 리뷰 9건**의 테스트(전부 고치기 전 코드로 돌려 실패를 봤다 — 2번의 작업 배치 경로는 Astra 재현 그대로
  `skipped_changed 0 == 1`, 승인 이미지를 빈 검출로 덮음):
  - `test_edit_version.py`(1·2번) — 두 탭의 박스 저장(나중 것 409·같은 초·상태·영역만 바꾼 것도·버전 없는 옛 화면은 덮음·되돌리기의 rev),
    자동 라벨링이 대상을 고른 바로 뒤 승인한 이미지(작업 배치 둘·전체 미라벨·검수 대기 포함)·추론 중 같은 초의 박스 수정을 덮지 않는가.
    '고른 바로 뒤' 는 `Store.predict_snapshot`(고치기 전은 `work_batch_image_ids`)을 감싸 돌려주기 직전에 끼어든다. 모델은 검출이 없는 가짜.
    `test_js_conflict.py`(1번 화면) — 두 탭을 `S` 두 벌로 번갈아 `saveBoxes` 를 돌린다(가짜 서버는 버전이 다르면 409).
  - 3번 `test_server.py::test_original_and_thumb_refuse_files_outside_the_project`·`test_tidy.py` 끝 둘 — 프로젝트 밖·`..` 로 밖·설정에 적은
    바깥 폴더. **`add_image` 의 기본 자리(tmp/img)는 프로젝트 밖이다** — 원본·썸네일을 받아 보는 테스트는 `folder=cfg.db.parent` 로.
  - 4·9번 `test_build_vehicle_crops.py` 끝 넷 · 5·6번 `test_project_classes.py` 끝 둘 · 7·8번 `test_refiner.py` 의 `test_knn_low_temperature…`·
    `test_knn_rejects…`·`test_ensemble_overwrite…`.
- `tests/test_image_relpath.py`(11-28, 포터블 앱 6단계)는 이미지 경로의 DB 폴더 기준 상대경로(`images.rel`)를 본다 — 진짜 파일 셋을
  `root/data/unlabeled/cam-01/` 에 두고 DB 폴더째 `shutil.move`·`copytree` 한다(그림 내용은 안 본다). 본다: `rel_path`(DB 폴더 밖·이름만
  같은 옆 폴더·다른 OS 꼴은 None), 경로를 쓰는 길마다(`move_row`·`update_path`·카메라 키 바꾸기와 되돌리기·몇 장 옮기기·`replace_file`)
  rel 이 함께 바뀌는가, **패키지의 SQL 가운데 images 에 넣거나 `SET path` 하는 문자열은 rel 도 적는가**(ast 로 문자열을 모은다 — 새로
  path 를 쓰는 SQL 을 만들면 rel 도), 옛 코드가 path 만 바꾼 행을 다음에 열 때 맞추는가, 옮긴 DB 를 열면 파일이 없는 행만 고치고
  (이름·상태·updated_at·박스·영역·이력 그대로, 사본은 고치기 전 경로) 다시 열면 할 일이 없는가, DB 폴더가 옛 DB 폴더의 위가 된 때
  (다시 찾기가 rel 맞추기보다 먼저), 복사만 해 옛 파일이 남은 때·DB 파일만 옮긴 때 그대로인가, 일부만 옮긴 때(찾은 것만 · 마저 옮기고
  다시 열면 · 같은 초의 사본 둘이 서로 안 덮음), 아무것도 못 찾으면 DB 바이트 그대로, 이미 다른 행이 쓰는 자리는 건너뜀(UNIQUE),
  다른 OS 꼴의 경로, 사본을 못 뜨면 아무것도 안 바꿈. 2026-11-28 에 규칙 일곱(파일이 있는 행 건드리지 않기·자리 겹침·다시 찾기가
  먼저·사본 이름 겹침·넣기의 rel·사본 먼저·못 찾은 수)을 하나씩 끄고 돌려 전부 실패하는 것을 봤다.
- `tests/test_refiner.py`(11-28)는 `tools/train_refiner.py`·`tools/eval_refiner.py`(VehicleRefiner 1단계)를 본다 — 학습 쪽: 목록 거르기·
  주변 사각형이 크롭 안(흔들려 밖으로 나간 박스도 1px)·'1280 시야' 배율·평가 표본이 rng 와 무관·클래스 가중 평균 1·**torchvision 가중치가
  캐시에 없으면 `load_state_dict_from_url` 을 부르지 않고 멈춤**·`tinycnn` 으로 CPU 교차 검증 끝까지(test fold 는 학습·OOF 밖, final 만 예측)·
  크롭보다 넓은 `--pad` 멈춤·있는 결과 폴더 안 덮음. 평가 쪽: 1:1 짝짓기·정확 McNemar(6:0 → 0.03125)·β 맞추기가 참값 0.5 근처(4,000 표본)·
  ECE·**cross-fit 보정에서 fold 0 의 logits 를 바꿔도 fold 0 의 β 는 그대로**·A0 대비 통과 기준(고친 경우 통과, car 재현율을 깎으면 미달,
  A0 놓침은 안 견줌)·`a0` 를 가짜 YOLO(`sys.modules['ultralytics']` 를 갈아 끼움)로 — 크기 다른 그림 건너뛰기, 겹친 car·pickup 을 차량 정리로
  car 하나만(정리를 끄면 앞의 pickup 과 짝이 되게 순서를 두었다)·`report` 끝까지(jsonl 한 줄). 그날 규칙 아홉(test 새기·내려받기 막기·pad
  막기·cross-fit·McNemar 양쪽·1:1·차량 정리·크기 확인·car 기준)을 메모리에서만 끄고 돌려 전부 실패하는 것을 봤다. 두 도구는 YOLO 를
  올리므로 `tests/test_yolo_io.py` 의 모델 도구 목록에 넣었다. 같은 날 A0b 용 `a0 --only-fold`·`--tag`·`merge` 도 본다(그 fold 의 크롭만,
  없는 fold 는 멈춤, 합칠 때 같은 크롭 두 번이면 멈춤, 견줄 클래스는 조각들의 교집합). 11-29 의 B5(DINOv2)용: kNN 머리 — 특징을 평균 색으로
  바꾼 백본(`mean_color_backbone`)으로 은행을 손으로 정해 '유사도 1 한 표 대 0.9 두 표' 가 T 0.07 이면 한 표·T 1 이면 두 표 쪽, 은행보다 큰
  k, 교차 검증·final 끝까지 · `dino:` — `sys.modules['timm']` 을 None(없음)·가짜로 갈아 끼워 멈춤 문구·`HF_HUB_OFFLINE=1`·[CLS ; 패치
  평균](앞 토큰 수만큼 뺌)을 본다(진짜 timm·가중치는 안 쓴다) · `report` 기록에 kNN 의 head·k·T. 규칙 넷(온도·앞 토큰·오프라인·k 자르기)을
  사본에서 하나씩 끄고 돌려 전부 실패하는 것을 봤다. 같은 날 `ensemble`: logits 가 아니라 softmax 를 평균하는가(둘이 갈리는 입력),
  클래스 순서가 거꾸로인 실행을 이름으로 맞추는가, report 가 읽는가, 크롭 세트·빠진 크롭·바뀐 fold·하나뿐인 실행·있는 폴더에서 멈추고
  폴더를 안 만드는가 — 규칙 일곱을 사본에서 끄면 전부 실패.
- `tests/test_deps.py`(11-28, 포터블 앱 7단계)는 `pyproject.toml`·`locks/*.txt`·`requirements.txt` 를 읽어 견주기만 한다(네트워크·설치
  없음 — `tomllib`·`packaging`, `packaging` 이 없으면 건너뛴다). 패키지(src/autolabel)·tests·wsl·tools 의 바깥 import 를 ast 로 모아 범위에
  있는지 보는데, import 이름과 배포 이름이 다른 것은 `DIST`(PIL→pillow 등), 일부러 뺀 것은 `ELSEWHERE`(transformers — ovd_propose 의 다른
  venv)에 적는다. **바깥 패키지를 새로 import 하면 pyproject 에 넣고 잠금을 다시 만들 것**(`python locks/compile.py`). 2026-11-28 에 열
  가지(의존성 빠짐·도구 묶음 빠짐·Ultralytics 위쪽 없음·범위 밖 잠금·잠금에서 빠짐·cpu 인덱스 줄 없음·PC 자리·개발과 다른 판·노트북 판이
  범위 밖·화면 파일이 package-data 밖)를 저장소 사본에서 하나씩 망가뜨려 전부 실패하는 것을 봤다.
- `tests/test_ci_workflow.py`(11-28, 포터블 앱 8단계)는 `.github/workflows/tests.yml` 을 PyYAML 로 읽어 본다(push 해야 도는 CI 를 그 전에) —
  배포용 잠금(`locks/*-py314.txt`)마다 그 OS 러너, Python 판, 액션의 40자리 커밋 해시, `permissions: contents: read`·`shell: bash`·체크아웃 전
  `core.autocrlf false`·`persist-credentials: false`, 건너뜀을 실패로 치는 줄. PyYAML 은 키 `on` 을 True 로 읽는다.
- **테스트는 세 OS 의 CI 에서 돈다 — Windows 를 가정하지 말 것 (11-28).** WSL 의 새 venv(Python 3.14 · `locks/linux-cpu-py314.txt`)로 돌려
  셋이 깨졌다: `test_promote` 의 WSL 학습 두 개(`wsl_train.to_linux` 가 드라이브 없는 `/tmp/…` 에서 IndexError — 테스트에서 갈아 끼웠다,
  실제로는 Windows 에서만 도는 길이다), `test_workbatch` 의 `A.JPG`(Windows 만 대소문자를 안 가린다 — `os.path.normcase` 로 기대를 가른다).
  `test_workbatch.wait_job` 은 10초 → 60초(작업이 처음 torch 를 불러 오면 느린 디스크에서 넘쳐, GPU 자리를 쥔 채 다음 테스트까지 409 로 깼다).
  macOS 는 그 PC 가 없어 CI 에서 처음 돈다. **11-30 에 처음 실패했다** — macOS 의 기본 디스크는 대소문자를 안 가리는데 `normcase`·
  `resolve` 는 글자를 그대로 두어, `eval_refiner ensemble --tag A --overwrite` 가 합칠 실행 `a` 를 갈아 끼웠다(테스트도 `normcase` 로
  기대를 갈라 '다른 폴더' 를 기대했다). 고친 뒤로 '같은 폴더인가' 는 있는 것끼리 `samefile`(`config.inside`·`eval_refiner._same_dir`)이고,
  테스트의 기대는 다른 대소문자 경로가 `exists()` 인지로 가른다. macOS 흉내(`os.path.normcase` 를 글자 그대로 두는 함수로, `Path.resolve`
  를 `os.path.abspath` 로 갈기)로 Windows 에서도 그 길을 돈다(`test_refiner.py`·`test_export_guards.py` 끝 — 옛 코드로 둘 다 실패).
- `tests/test_train_ignore.py`(11-28)는 `wsl/train_ignore.py`(Stage 1 — 가릴 영역을 칠하지 않고 그 자리의 배경 손실만 뺌,
  docs/ignore-loss.md)를 본다: 영역 파일 자리(`images` → `ignore_boxes`, 마지막 `images` 만), 영역을 클래스 −1 로 붙이기(꼴이 다르면 멈춤),
  **가중 0 은 영역 안이고 그 그림의 진짜 박스 밖인 앵커뿐**(다른 그림의 영역은 안 먹는다), RandomPerspective 를 지나도 −1 박스가 따라감,
  yolo26n(가중치 없이 `yolo26n.yaml`, CPU)의 E2E 손실로 **−1 줄이 배정기에 안 감**(배정기를 엿본다)·같은 예측에서 영역이 있으면 분류
  손실이 작고 박스 손실은 그대로·호출 뒤 `class_weights` 를 되돌림, 학습 세트만 바꿔 끼움, `--hyp` 읽기. 그날 규칙 넷(진짜 박스 안
  지키기·−1 걸러내기·훅 되돌리기·학습 세트만)을 하나씩 깨뜨려 전부 실패하는 것을 봤다. **Ultralytics 를 올리면 이 테스트도 볼 것**.
- **GPT-6.2 Astra 리뷰 (2026-11-29)** — `tests/test_upload.py` 의 옮기다 멈춘 넣기 다시 하기: 앞에서 옮긴 a 와 바이트가 같은 b 가
  다시 넣을 때도 걸러지는가(`dup_rows` 를 준 관리자 — 안 주면 중복 검사를 안 한다), 등록 되돌리기가 실패하면(`upload.remove_cameras`
  를 실패하는 대역으로) 묶음이 키를 들고 있다가 다시 넣을 때 그 키를 쓰는가(자동·적은 키 둘 다, `using` 이 1)·결과를 'dropped'
  로 적지 않는가. 고치기 전 코드로 돌려 넷 다 실패하는 것을 봤다.
- `tests/test_js_hints.py`(11-29, GPT-6.2 Astra 제안)는 app.js 의 그리는 중 안내(`rectDrawing`·`panDrawing`·`drawingKind`·`renderDrawState`
  — body 의 classList 는 가짜)와 빈 화면 안내(`EMPTY_STATUS`·`workLabel`·`workTodo`·`emptyHint`·`renderEmptyHint`·`emptyHintNodes`·
  `emptyAction` — `$`·`document.createElement` 는 가짜 마디)를 node 로 돌린다. 그리는 것이 `panDrawing` 과 같은 때인가(열한 장면),
  같은 상태로 다시 불러도 DOM 을 다시 쓰지 않는가, 띠(index.html `#hints-poly`·`#hints-rect`)의 `<kbd>` 가 실제 처리기에 있는가,
  CSS 규칙(셋 중 하나만·입력을 막지 않음·승인 흐리게), 빈 화면 열일곱 경우, 보던 이미지가 남으면 목록의 줄로 가는가, 배치 이름 `<b>`
  가 글자로 남는가. 같은 날의 재배치(위 줄 = 그리는 도구, 아래 줄 = 끝내는 동작)도 본다 — 두 줄의 단추 자리와 순서(index.html 을
  글자로), 도구 단추의 `data-mode`·`<kbd>` 가 keydown 의 같은 모드인가, 누르면 그 모드로(포커스를 놓고), `renderMode` 가 지금 도구에
  on·Ctrl 반전 temp·SAM busy·`aria-pressed` 를 다는가(가짜 단추 넷), 다각형 꼭짓점 수가 띠로 갔는가, 좁은 창 CSS. 그날 규칙 스물여섯을
  화면 파일 사본에서 하나씩 깨뜨려 전부 실패하는 것을 봤고, 합성 그림 사본 서버에서 브라우저로(진짜 클릭·키와 DOM 이벤트로) 다각형·
  사각형·빈 DB·폴더 스캔 단추·상태 단추·작업 배치 필터의 빈 목록·필터 풀기·도구 단추·B·Ctrl·아래 줄의 도메인 단추와 1100·1400·
  1920px 창의 두 줄 넓이를 봤다. **같은 날 Astra 제안 1·2번:** 위쪽 메뉴의 자동 라벨링 글(`predictMenuText` — 전체 미라벨 N장)·
  작업 칸 제목(`jobTitle` — 서버의 `scope`)·작업 배치 카드의 주 단추(`workOpenLabel`·`workCard` 를 가짜 마디로 — 글과 `data-status`
  가 `workFirstStatus` 와 같은가). 서버의 `scope` 는 `tests/test_workbatch.py` 의 배치 자동 라벨링 테스트가 본다. 규칙 다섯을 더
  깨뜨려(모두 서른하나) 전부 실패하는 것을 봤고, 사본 서버에서 메뉴 글·카드 단추·배치 자동 라벨링(CPU, 운영 가중치)의 작업 칸
  제목·끝난 뒤 카드가 `검수 대기 4장 열기` 로 바뀌고 누르면 그 상태로 열리는 것을 봤다.
- `tests/test_js_review_layout.py`(11-30, GPT-6.2 Astra 비평 2단계 — 사용자 '넷 다 진행')는 라벨링 화면의 배치를 본다: 오른쪽 칸 순서
  (index.html 을 글자로)·박스 칸 최소 높이, `renderMode` 가 템플릿 칸(`#sec-mtpl`)을 `S.mode` 로 가르는가(Ctrl 반전·미리 보기 끄기·사진이 안
  뜬 때 그리지 않기 — 가짜 마디), `openAddRow`(가짜 마디·`localStorage` — 접힌 칸 펴기·닫으면 비우기), 단축키 전체의 키마다 실제 처리기가
  있는가(`KEY_SHEET` 를 묶음별로 읽어 — 그리는 동안의 W·A·S·D 는 `PAN_DIR`, 평소 S·W 는 건너뛰기·비CCTV)·단추에 적힌 키가 목록에 있는가,
  `keySheetHtml` 의 이스케이프, `onKeydown` 을 그대로(이름 모를 화면 함수는 부른 이름만 적는 대역 — test_js_pan 의 하네스와 같은 `with`
  Proxy)로 `?` 열기·단축키 목록만 `?` 로 닫기, `renderProjects`(가짜 마디 — `innerHTML` 에 글을 넣으면 던진다), 상단바 CSS. 아래 두 줄의
  자리는 test_js_hints.py 의 `test_tools_sit_above…` 가 본다(아랫줄에 id 없는 마디가 끼어도 실패). 그날 규칙 열일곱(칸 순서·템플릿 숨기기·
  Ctrl 깜박임·미리 보기·접힌 칸·값 비우기·목록에 없는 키·`?` 처리·아무 대화상자나 닫기·이스케이프·제목 innerHTML·하나일 때 숨기기·
  aria-current·아랫줄의 도메인·칠한 보기 탭·`createTag` 의 true·'지정 후 다음' 글)을 저장소 사본에서 하나씩 깨뜨려 전부 실패하는 것을 봤다.
  **12-01** 접힌 태그 칸 머리(`imageTagSummary` — 좁은 것부터·'태그 없음'·모르는 id)와 처음 접힌 칸(`secStartsClosed`·`SEC_DEFAULT_CLOSED` —
  고른 것이 먼저, 물려받은 이름 `toString` 은 고른 것이 아님)을 node 로, 연결(머리의 `#tag-here`·CSS·`renderTagList`·칸 초기화)은 글자로.
  규칙 여덟을 사본에서 하나씩 깨뜨려 전부 실패하는 것을 봤다. 같은 날 클래스 줄 여백(3px — `test_class_rows_are_compact`, CSS 글자).
- `tests/test_project_classes.py`(11-29 — 새 프로젝트를 시작 모델에서 만들기, `classmap.py`·`projects.create_project`)는 가짜 모델(정해 둔
  names 와 검출을 Ultralytics `Boxes` 로 — test_predictor 와 같은 방식)로 `AutoLabeler.run`·`LiveDetector.predict` 를 돌려 DB 에 저장된 클래스
  번호를 본다: 모델의 일부만 고른 경우(모델 번호 ≠ 프로젝트 번호, 고르지 않은 것은 버림), `traffic cone` → `cone` 으로 만든 프로젝트를
  **설정 파일에서 다시 읽어** 예측, 같은 프로젝트에서 출력 순서가 다른 모델·프로젝트로 학습한 모델로 바꿔 예측(옛 번호를 쓰지 않음, 앞서
  저장한 박스·승인 박스는 그대로), `class_map` 없는 기존 설정. 체크포인트 읽기는 `classmap.read_model_info` 를 가짜로 바꾸고(모듈 속성을
  부를 때 찾으므로 monkeypatch 가 먹는다), **사용자 데이터 자리는 `autolabel.config.ROOT` 를 임시 폴더로 갈아** 만든 설정의 상대경로가 거기로
  풀리게 한다(안 갈면 저장소의 `data/` 에 쓴다 — 픽스처 `root`). 마지막 테스트만 아주 작은 진짜 `DetectionModel`(무작위 가중치 —
  `yolo26n.yaml`)·`SegmentationModel` 을 `torch.save` 해 safe_only 읽기를 본다. 2026-11-29 에 규칙 열셋(별칭 안 넘김 둘·차량 묶음을 모델 이름으로·
  모델 번호 그대로·만들 때 규칙 둘·class_map 안 씀·시드 따라옴·밖의 가중치 안 복사·되돌리기 없음·별칭 키 클래스 허용·목록 파일 안 읽음·
  안 붙임)을 저장소 사본에서 하나씩 깨뜨려 전부 실패하는 것을 봤다. `tests/test_js_project.py` 는 화면 `npPlan`·`npNameProblem`·
  `npProjectNameProblem` 과 상수를 node 로 돌려 서버와 같은 클래스·`class_map`·문제 글인지 본다(`PARTS`·`CONSTS` — 이름을 바꾸면 맞출 것).
  **같은 파일 끝은 시작 모델 바꾸기(같은 날 — `classmap.plan_model_change`·`projects.plan_change`·`change_model`·서버 `/api/model`)** 다:
  COCO 에서 person → walker 로 만든 프로젝트를 O365 로 바꿔 번호 그대로·cone 뒤에 붙음·다시 열어 예측·앞의 박스 그대로·같은 파일은 다시
  복사 안 함·weights/ 로 돌아가면 그 자리를 적고 O365 에만 있던 별칭은 남김, 그리고 아무것도 쓰지 않아야 하는 때(틀린 고르기·없는 파일·
  서버를 켠 뒤 손으로 고친 설정·손으로 쓰는 config.yaml·설정과 DB 의 클래스가 앞에서부터 다름·작업 중 — 작업 중은 `JobManager.busy` 를
  property 로 갈아 본다). 픽스처 `coco_project` 는 `projects._info_cache` 를 비운다(체크포인트 읽기 캐시 — 가짜 읽기 함수가 키에 들어
  있어 테스트끼리 섞이지는 않지만 비워 둔다). 2026-11-29 에 규칙 열아홉(잠긴 클래스 보내기·새 클래스로 새기 둘·옛 별칭 남기기·지우기·
  옛 별칭 충돌·이어지는 것 없음·새 클래스를 앞에·처음 고른 것·손 설정 쓰기·바뀐 설정 덮기·문제 무시·메모리 안 바꿈·늘 복사·weights/ 복사·
  DB 안 붙임·클래스 어긋남·기록·작업 중)을 사본에서 하나씩 깨뜨려 전부 실패하는 것을 봤다. 화면은 규칙을 옮겨 두지 않고 서버의 plan 을
  그리므로 `test_js_project.py` 는 보낼 고른 것(`mcPicks`)과 미리 보기 줄(`mcGroups`)만 서버 plan 과 견준다.
- `tests/test_embed_overlap.py`(11-29)는 `tools/embed_overlap.py`(옛 학습 데이터와 새 데이터의 같은 장소)를 본다 — 지도 줄이기
  (global·grid, 칸보다 작은 지도), 그림을 키우지 않고 배수로 맞추기, 합친 평균을 빼는 정규화, 가장 가까운 짝(뺄 짝), **문턱을 같은 카메라·
  다른 카메라로 재기**(`ah-*`·`vid-*`·한 장뿐인 카메라 빼기, 모자라면 문턱 없음, 같은 카메라가 제각각이면 '가를 수 없다'), 카메라별
  집계, 옛 DB 의 approved·train 만 고르고 같은 id·이름의 경로를 다른 DB 에서 찾기, 휴지통 빼기, 가중치 없는 `yolo26n.yaml`(CPU)로
  끝까지(DB 셋 바이트 그대로 · 짝 목록 · 요약 · `--anon` 의 번호 사본과 대응 · AI Hub 없으면 그 시트 없음 · 다시 돌면 캐시만).
  `anonymize` 는 새 카메라 키(지명의 줄임말 — git 에 넣지 않는다)만 `cNN` 으로 바꾸고 `ah-`·`vid-`·`virat-`·`hw-` 와 '(출처 없음)' 은
  그대로 두는지, 대응을 이어 쓰는지. DINOv2 쪽은 timm 이 `.venv` 에 없어 돌리지 않는다(건너뛰는 테스트를 두지 않으려고 — CI 는
  건너뜀을 실패로 친다).
- `tests/test_track_eval.py`(12-02)는 `tools/track_eval.py`(추적기를 돌려 정답 없이 트랙 끊김을 재기 — docs/tracking.md 1단계)의 수치
  함수만 본다 — 검출 목록(`Det`)을 손으로 만들어: `vid_stride`·`track_buffer` 를 처리 fps 로(같은 초), 입력 크기로 줄인 짧은 변 구간,
  같은 길 위의 틈은 끊김 하나·멀거나 크기가 다르거나 2초 넘게 뒤면 아님·화면 가장자리와 영상 처음·끝은 뺌·시작 하나에 끝 하나(가까운
  쪽), 클래스 흔들림(1초 넘는 트랙만), 겹친 차량의 두 클래스 트랙(사람·같은 클래스는 아님), 서 있는 트랙, 영상 요약·합계, 검수 표·카메라
  폴더로 묶기, 추적기 yaml 사본이 `track_buffer` 만 바꾸는지(`--set` 의 키는 이름으로 바꾸고 없는 키·`track_buffer`·이상한 값은 멈춤), 추적 몫(conf 0.25 이상만·센 적 없는 실행은 비움), 추적기 앞 콜백
  `before_tracker` 가 진짜 Ultralytics `Results` 에서 클래스가 다른 차량 겹침만 지우고(사람은 남김) 확실한 검출을 프레임마다 세는지.
  모델·영상·lap 없이 돈다(추적을 실제로 돌리는 쪽은 테스트가 없다 — 콜백이 추적기보다 먼저 도는 것은 12-02 에 한 영상으로 `dual` 이 9 → 0
  인 것을 봤다).
- `tests/test_track_compare.py`(12-02)는 `tools/track_compare.py`(두 추적 실행을 맞대어 ID 바뀜 후보 찾기)를 본다 — 같은 프레임의 박스를
  IoU 큰 것부터 1:1(먼 것은 짝 없음), 기준의 끊김을 이은 것은 repair(사이의 기준이 못 잡은 검출은 건너뜀), 기준이 내내 따로 잡던 두 차를
  건너뛰면 cross(두 방향 다), 기준이 잃었다 다시 찾은 트랙 사이는 'A 가 b 뒤에도 보인다' 여도 repair, 한 프레임만 이웃에 붙었다 돌아오면
  `lasting` 아님, 같은 기준 트랙이거나 짝 없는 검출만이면 이은 곳 없음, 합계·크기 칸(작은 쪽), 시트 줄 고르기(종류별 수·씨앗·섞기),
  자를 영역, 트랙 CSV 다시 읽기(`track_eval.read_tracks`). 영상·모델 없이 돈다.
- **Gemini 4 Neon 리뷰 (2026-11-29·30)** — 고친 것마다 테스트를 남겼고 전부 고치기 전 코드(`git stash` 로 그 파일만 되돌려)로 돌려
  실패하는 것을 봤다(몇은 고치기 전에도 통과하는 지킴 테스트다 — 사각형 끄기 대조처럼). 새 파일: `test_export_guards.py`·
  `test_coco_seed.py`·`test_trainer_edges.py`·`test_tools_edges.py`·`test_js_domain.py`·`test_js_jobs.py`·`test_js_ui_races.py`·
  `test_camera_rename.py`·`test_dupcheck.py`·`test_one_model_in_memory.py`, 나머지는 기존 파일 끝에 더했다. 지킬 것:
  - `cfg` 는 `data.image_roots` 에 tmp/img 를 등록한다(`add_image` 의 기본 자리). 원본·썸네일을 받아 보는 테스트는 `add_image(folder=…)`
    로 DB 폴더 안에, 밖의 파일을 시험하면 tmp/secret 같은 다른 자리를 쓴다.
  - **경합은 틈을 넓혀 정해진 순서로 만든다** — 무작위 반복으로 잡지 말 것. 느린 가짜(`time.sleep` 하는 `ultralytics` 대역을
    `sys.modules` 에, pop 이 느린 사전 `SlowDict`)와 스레드 둘, `join(timeout=…)` 뒤 '멈췄다' 단언. 서버 경합은 대역이 Event 로
    멈춰 있는 사이 둘째 요청을 보낸다.
  - 폴더 링크는 `test_image_relpath.dir_link`(Windows 는 정션 — 건너뛰지 않게)를 가져다 쓴다(`test_camera_move.py`).
  - 화면 함수를 새로 떼면 그 파일의 `PARTS`·하네스의 대역도 맞춘다 — `polyAreaPx` 는 이제 `ptsBox`·`maskSlabs` 를 부른다
    (`test_js_parity.py` 의 하네스에 함께 뗐다).
- `tests/test_js_ui_races.py` 끝(2026-12-01 사용자 — 휴지통을 누르면 다음 장이 뜰 때까지 그 자리에 '휴지통 비우기' 가 보였다)은
  `setStatus`·`setStatusNow` 를 진짜 `renderStatusButtons`(가짜 마디)와 돌려, 서버 응답 뒤 상태판·목록을 다시 받는 동안 보이는 단추를
  적는다: 휴지통·승인 뒤 넘어가는 장의 단추는 그대로, `S.cur.status` 는 바로 바뀜, 그 장에 머물면(묶음의 마지막·다음 장 못 받음)
  새 상태의 단추. 고치기 전 코드로 돌려 둘(휴지통·승인)이 실패하는 것을 봤다. `advanceFrom` 대역이 다음 장이면 `S.cur` 를 바꾸고
  단추를 그린다(`loadImage` 흉내).
- **GPT-6.2 Astra 리뷰 (2026-12-01)** — 전부 고치기 전 코드(그 파일만 `git stash`)로 돌려 실패하는 것을 봤다(화면 쪽은 옛 app.js 에 `keyForControl` 이 없어 오류로). `test_store.py` 끝의 `ingest_batch(adopt=True)`(폴더 스캔이 넣은 빈 행을 채움 · 승인·박스·영역이 있는 행은 `IngestConflict` 로 같은 묶음의 새 그림까지 안 씀 · adopt 없이는 전과 같음 — 이것만 고치기 전에도 통과하는 지킴 · 도메인을 행과 함께), `test_import_aihub_mv.py` 의 넣기 중 폴더 스캔(`scan_first` — `ingest_batch` 를 감싸 진짜 스캔을 먼저 돌린다. **스캔 자신도 `ingest_batch` 를 부르니 다시 들어오면 그대로 넘길 것** — 안 그러면 끝없이 돈다)·손댄 행이면 멈추고 그 그림·카메라 등록을 남김·`set_domain` 이 실패해도 도메인이 들어감, `test_build_aihub014.py` 끝 셋(표본 뒤 전체로 이어 쓰기 · 끊긴 첫 변환 — `write_yaml` 을 KeyboardInterrupt 로 · data.yaml path 의 `#`·`&`·`'`), `test_js_review_layout.py` 의 `FOCUS_CASES`(onKeydown·`keyForControl` 을 그대로 — 가짜 target 의 `closest` 는 맞는 선택자만 안다. `test_js_pan.py` 의 PARTS 에도 `keyForControl`). `wsl/pretrain_014.sh` 는 테스트가 없다(rsync·GNU realpath 가 CI 세 OS 에 없다) — WSL 의 `/tmp` 버리는 폴더·가짜 HOME·`PY=/bin/echo` 로 16가지를 손으로 돌렸고 옛 스크립트는 11가지에서 틀렸다.
- **Gemini 리뷰 묶음 10 (2026-12-01)** — 고친 것마다 그 파일만 `git stash` 로 되돌려 실패하는 것을 봤다. `test_image_relpath.py` 의 그림
  이름 링크(`picture_link_to_non_picture` — `evil.jpg` → `cameras.yaml` 파일 링크, **못 만드는 Windows 에서는 그림 아닌 이름의 폴더
  `notes.yaml/` 로 가는 정션**으로 같은 길 — 건너뛰지 않게)와 `thumbs/`·`backups/`·`capture/`(대소문자 무시) rel, `test_server.py` 의 같은
  링크를 원본·썸네일로 안 내주기(위 함수를 가져다 쓴다)·클래스 이름(`#`·줄바꿈·대소문자만 다름 → 400, 거절하면 classes.txt 를 안 씀)·
  클래스 검사와 쓰기가 한 잠금(목록 바꾸기를 `Store.max_class_id` 대역에서 멈춰 두고 더하기가 기다리는가 — **서버는 제 Store 를 따로
  여니 대역은 클래스에 건다**, 스레드는 daemon 이고 `finally` 에서 풀어 준다: 안 풀면 실패할 때 TestClient 를 닫다 멈췄다),
  `test_project_classes.py` 의 빈 모델 이름(`plan_model_change`)·목록 꼴 names 의 예측 비교, `test_js_project.py` 의 `CASES` 셋(빈 이름·
  대소문자만 다른 모델 이름 둘), `test_embed_overlap.py`(경로의 `#`·시트 가르기 `sheet_part`·새 그림이 늘 때 캐시 다시 쓰기·견줄 것이
  없을 때 멈춤), `test_refiner.py`(`--name`·`--tag` 가 runs/ 밖 — `train_refiner.run_dir_under`), `test_store.py` 의 손댄 행(그렸다 지움·
  상태를 바꿨다 되돌림·도메인·태그), `test_js_review_layout.py` 의 `notePointer`·`noteFocus`·`noteFocusKey`(가짜 시계 — 누른 뒤 Tab·화살표),
  `test_wsl_paths.py` 의 상대 DST(sync_dataset.sh 블록의 시작 줄이 `dst_abs="$DST"` 로 바뀌었다). `wsl/pretrain_014.sh` 는 여전히 테스트가
  없다 — WSL `/tmp` 의 가짜 세트·가짜 HOME 으로 상대 DST 가 절대경로로 적히는 것을 손으로 봤다.
  **같은 날 두 번째 리뷰**(역시 고치기 전 파일로 실패를 봤다): `test_build_aihub014.py` 의 `--fresh` 가 남의 폴더를 안 비우기(다른 도구의 표식·
  깨진 표식·이 도구 폴더에 사람이 둔 파일 — 비우기와 이어 쓰기 둘 다), `test_embed_overlap.py` 의 WAL(쓰는 연결을 열어 두고 자동 체크포인트를
  끈 채 — 대조로 `immutable=1` 이 그 줄을 못 보는 것도), 모델이 바뀐 캐시(`yolo_maps` 를 부른 횟수를 세는 대역), 짝 시트 가르기, 한 줄의
  두 유사도(`embed_all`·`sheet` 를 대역으로 갈고 정해 둔 난수 임베딩 — 두 특징이 다른 옛 그림을 고르는 줄이 있는지도 단언), `test_store.py`
  의 늦게 끝난 스캔(출처·상태·박스·도메인 그대로)과 adopt 아닌 넣기가 출처를 안 바꾸기. `runs/a0b_1128/train_folds.sh` 는 테스트가 없다
  (WSL `/tmp` 대역 — STOPPED=1 을 내는 가짜 python 으로 손으로 봤다).
  그 뒤 같은 꼴을 더 찾아 `test_tools_edges.py` 에: `build_split`(test_baseline·test_tiles)이 남의 폴더·다른 도구의 표식·기본 자리 그 자체(기록이
  있다)는 안 비우고, 없는·빈·표식 있는·기본 자리 아래 폴더만 비우는가(기본 자리는 `OWN_ROOTS` 를 임시 폴더로 갈아 — 저장소 runs/ 를 안 건드리게),
  `#` 경로의 DB 를 test_baseline·legacy_groups 가 읽기 전용으로 읽는가, 그리고 sqlite 주소를 `f"file:{…}` 로 이어 붙이는 줄이 tools·패키지·wsl
  어디에도 없는가(글자로 — 주석에 그 꼴을 예로 쓰면 걸린다).
- **Gemini 리뷰 묶음 11 (2026-12-02)** — 고친 파일만 되돌려 새 테스트가 실패하는 것을 봤다. `test_project_classes.py` 의 이름만 적은 가중치
  (`weights_path("yolo26n.pt")` → `weights/` · 서버 미리 보기 200), `test_js_review_layout.py` 끝의 일곱(상단 수치 `.minor`·title, 위 줄 620px
  감기, `:focus-visible` 링, `classFilterKey`·`closeClassFilter` 를 가짜 마디로, `placeFindLabel`(아래·위·비키기·오른쪽 끝·캔버스 안)과 '못 봄'
  꼬리표 글, `capRenderCameras` 의 카메라 0개 단추와 title 되돌리기, 짧은 빈 칸 글). 화면 배치는 테스트가 글자로만 보니 **합성 데이터 사본
  서버**(사용자 데이터를 `LAL_USER_DATA` 로 임시 폴더에 — 프로젝트 둘·그림 12장씩·`backup.keep: 0`, `.claude/launch.json` 은 잠깐 그 서버로
  바꿨다 되돌림)에서 1024×768·1100·1280×720·1280×480·1400×900 으로 잘린 수치 칸·위 줄 넘침·'맞춤' 위치·클래스 칸 높이·Tab 포커스 링·시작 모델
  바꾸기 미리 보기·예측 비교 꼬리표를 브라우저로 봤다.
- **학습 남은 시간 (2026-12-02, `test_eta.py`)** — 시계는 가짜(`EpochClock(clock=…, now=…)`, epoch 끝마다 몇 초 지났는지 준다).
  Windows 콜백은 `trainer.EpochClock` 을 monkeypatch 로 갈고 `add_callback` 만 받는 대역 모델로 `on_fit_epoch_end` 를 일으킨다(최종
  검증의 `epoch+1` 호출까지). WSL 표식은 두 쪽을 맞물려 본다 — `train_wsl.py` 의 `mark_epochs` 가 찍은 줄을 `eta.parse_mark` 로 읽고,
  진짜 `JobManager` 에서 `wsl_train.epoch_marks` 를 `job.on_line` 에 걸어 표식 줄이 로그에 안 남는지. 화면 `jobEtaText` 는 `test_js_jobs.py`.
- `tests/test_js_drag.py`(2026-12-03 — 사용자 보고 '클릭만 했는데 박스가 이동')는 같은 규칙으로 app.js 의 캔버스 마우스 처리기
  (`onCanvasMouseDown`·`onMouseMove`·`onMouseUp`·`stopNativeDrag`)와 그것들이 부르는 함수(`pastClickSlop`·`editDragBox`·`hitBox`·
  `hitHandle`·`hitMask` 등 — 테스트의 `PARTS`, 상수는 `CONSTS`)를 node 로 **그대로** 돌린다. 캔버스는 (0,0) 에 놓인 가짜, 그림
  1920×1080·배율 0.5, 박스 둘과 영역 하나. 다각형·SAM 함수는 부르면 던지는 대역이다(누르기만으로 그쪽으로 새면 실패). 본다: 클릭과
  떨림 여섯((2,1)·(3,0)·(0,−4)·(4,4)·(−5,3)·(5,−3) — 곧은 거리 6px 미만)은 고르기만 하고 박스·`markDirty`·되돌리기가 그대로, 6px 이상
  끌면 누른 자리부터 전부 옮김(문턱 안으로 되돌아와도), 손잡이 떨림·크기 조절, 영역도 같은 규칙, mouseup 을 놓친 뒤 `buttons: 0` 인
  mousemove 가 끌기를 끝내고 그 움직임은 받지 않음(`buttons` 가 없는 이벤트는 전처럼 끌기), 가운데 버튼 화면 끌기도, `dragstart` 는
  끌기가 있을 때만 막음. 마지막 테스트는 대조 — `OLD` 세 가지(곧은 거리 → 가로+세로 3px, `buttons` 확인 줄 빼기, dragstart 막기 빼기)로
  바꾼 꼴에서 보고된 경우가 실제로 틀린다. 그날 HEAD(`a7cff15`)의 app.js 에 **이름만** 붙인 사본(동작은 그대로)으로 돌려 12개 실패·4개
  통과(진짜 끌기는 전에도 됐다)를 봤고, 고친 것 여섯(문턱을 가로+세로 3px · 가로+세로 6px · 버튼 확인 없음 · 확인하되 그 움직임도 받음 ·
  dragstart 막기 없음 · 늘 막기)을 하나씩 되돌려 전부 실패하는 것을 봤다. 처리기의 이름·모양(맨 왼쪽 `function onMouseMove(e) {` … 맨
  왼쪽 `}`, 그 뒤 줄의 `addEventListener`)을 바꾸면 `PARTS`·`OLD` 도 맞출 것. 연결(`addEventListener`)은 테스트가 보지 않는다 — 합성
  그림 사본 서버에서 브라우저로 봤다(떨린 클릭·진짜 끌기·글자가 선택된 채 끌기, dragstart 막기를 떼고 놓친 mouseup).
- **클래스 칸 (2026-12-03 사용자 요청 — 빈 클래스 지우기·가려진 박스 빼고 세기).** `tests/test_class_remove.py` 는 store·서버를 본다:
  `class_box_counts` 가 가려진 박스를 `masked` 로 빼는가(판정이 `masks.drops` 와 같은가 — 60%·40%·다각형 75%·25%·겹친 둘의 합집합),
  `drop_masked=False` 는 전부, 이미지별 캐시가 상태·영역·박스·**다른 Store 의 쓰기**·이미지 지우기를 따라가고 바뀌지 않은 장은 다시 재지
  않는가(`store._masked_out` 을 세는 대역으로), `remove_last_class`(맨 끝·이름·박스 — 휴지통·가려진 박스도), `class_history_refs`, 그리고
  `POST /api/classes/remove`(설정 파일·class_map·틀린 class_map 잠금, 맨 끝 아님, 다른 탭, 범위 밖 404, 박스 수, dry_run 은 안 지움, 지운 뒤
  classes.txt, 작업 중 409, 설정 파일이 짧으면 그 뒤만)와 `/api/state` 의 `class_boxes`·`class_locked`. `tests/test_js_classes.py` 는 app.js 의
  `classRowInfo`·`renderClassList`(가짜 마디 — innerHTML 에 든 class 이름만 querySelector 가 찾는다)·`removeClass`(저장·api·confirm·
  loadState 는 부른 것을 적는 대역)를 진짜 `maskCover` 와 돌린다 — '현재' 에서 가려진 박스 빼기, 단추 상태 여덟 장면(옛 서버면 없음 포함),
  줄의 title·막대, 단추를 눌러도 줄의 클래스 고르기로 안 감, 지우기 흐름 여섯 장면(저장 실패·미리 보기 실패·묻기 거절·서버 거절 등).
  그날 두 파일을 HEAD(`4f31eed`)의 src 로 돌려 17개 전부 실패하는 것을 봤고(함수·API 가 없어서 — 약한 확인), 저장소 사본에서 규칙 열여덟
  (기본 drop_masked·캐시 갱신·지운 장 캐시·박스 확인·아무 번호·설정 잠금·class_map 잠금·classes.txt·작업 중·화면의 현재·가려진 박스 사용·잠긴
  줄 단추·옛 서버 단추·클릭 전파·저장 먼저·curClass 맞추기·reloadList·title)을 하나씩 깨뜨려 전부 실패하는 것을 봤다. 연결과 그림은 합성
  그림 사본 서버에서 브라우저로 봤다(마우스를 올린 줄에만 ×, 가려진 car 가 그 장의 현재에서 빠짐, 흐린 단추는 알림만, 지우기·이력 알림).
- `tools/test_baseline.py`·`test_tiles.py` 는 테스트가 아니다(`pytest.ini` 가 `tests/` 만 모은다). 테스트가 못 보는 것: 화면 조작(이벤트 처리기의 연결·그림),
  학습·추론, `trainer.py`·`train_wsl.py` 에 따로 있는 이어하기 로직(함정 8), WSL·Runpod, `tools/`.
