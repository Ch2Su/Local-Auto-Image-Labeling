# 영상 캡처·카메라 — 코드 규칙 전문

`src/autolabel/CLAUDE.md` 에서 글자 그대로 옮겨 온 절이다(2026-12-06 — 늘 실리는 파일을 줄이려고. 그 파일에는 요약만 남겼다).
**`capture.py`·`provenance.py`(카메라 등록·고치기·지우기)·`camera_rename.py`·`camera_move.py`, `upload.py`·`server.py` 의 캡처·카메라
부분, `web/capture.js`, `tools/extract_frames.py`·`tools/auto_capture.py` 를 고치기 전에 읽을 것.** 글 속의 '위·아래 …' 는
`src/autolabel/CLAUDE.md`, 없으면 루트 CLAUDE.md 의 절이다.

## 영상 캡처·카메라

- **영상 캡처 탭(`capture.py`·`web/capture.js` — 흐름·이유는 capture.py 머리말, 사용법은 README '영상 캡처')**.
  - 세션 id 는 `SID_RE` 로만 받고 파일은 세션·번호로만 내준다(`_capture_file` — 경로 탈출 막기).
  - **작업 큐(`jobs`)를 쓰지 않는다**(학습 중에도 캡처하려고). **넣기의 `ingest` 는 `server.ingest_lock` 을 쥔다**(`job_scan` 도 같은
    잠금) — 스캔을 부르는 새 길을 만들면 같은 잠금을 쥘 것. 넣는 동안의 `committing` 은 `session.json` 에도 남긴다(넣다 꺼진 세션을 다시
    켤 때 알아본다).
  - 다시 넣기는 옮겨만 두고 등록 못 한 프레임(`stranded`)도 등록한다. 자동 카메라 등록을 되돌리는 조건은 `not moved and not had` 다 —
    **`mine` 으로 보면 안 된다**(없는 번호의 자리도 담아 비는 일이 없다). 화면 `capReset` 은 타이머와 `C.startPending` 을 함께 버린다
    (`tests/test_capture_commit.py`·`tests/test_workbatch.py`·`tests/test_js_capture.py`).
  - 뽑는 방식·이름은 `tools/extract_frames.py` 와 바이트까지 같다(`frame_name`·`parse_start`·`small_gray`·`changed_pct` 를 capture.py 에
    두고 extract_frames 가 가져간다). 이름의 시각을 scan 이 `captured_at` 으로 읽으니(provenance `_COMPACT`) **꼴을 바꾸면
    둘 다** 본다. 시각 없는 이름 `notime_name` 의 꼴을 바꾸면 `_from_name` 이 None 인지 다시 볼 것 — 화면 미리 보기 `capNoTimeName`(반을
    올림)도 **고치면 둘 다**.
  - 카메라를 고르지 않으면 영상마다 자동 카메라(`_auto_camera` — note 의 `영상 지문 <8자>` 로 다시 찾는다). 화면 `capAutoCamera` 가 같은
    식으로 미리 보인다.
  - **`tools/auto_capture.py` 가 이 API(`capture/…`·`state`·`jobs/predict`)를 그대로 부른다 — 꼴을 바꾸면 그 도구도 고칠 것.** 폴링 응답의
    카메라·시작 시각은 화면이 받지 않는다(고치는 중인 값을 덮지 않게).
  - **영상 캡처에서 키는 `captureKey` 로만 간다 — V 도**(숨은 라벨링에 Space 승인·S·Q 가 먹으면 안 된다). 크게 보기는 `#cap-preview`.
  - **뽑은 프레임은 끌지 않는다** — 크롬은 페이지 안 `<img>` 를 끌어도 파일로 실어 `#capture` 의 끌어다 놓기가 영상으로 받았다. 끌기가
    없으면 끌었다 놓은 것이 클릭이 되므로 칸 클릭에 새 처리를 더하면 `capWasDrag` 검사 뒤에 둘 것.
- **카메라 등록·고치기·지우기(`provenance.add_camera`·`edit_camera`·`remove_cameras`·`set_splits` — 방식은 각 docstring)** 는
  `cameras.yaml` 을 다시 쓰지 않고 그 줄만 글자로 고친 뒤 다시 읽어 확인한다. **장소는 서버 로그에 찍지 않는다.** 시간대 약어를 더할
  때는 뜻이 하나뿐인지 볼 것(`normalize_tz`). 새로 쓰는 키의 꼴은 `provenance.key_problem` 한 곳이고 화면 `camKeyProblem`·
  `camNewSeries` 가 같은 규칙이다 — **고치면 둘 다**(`tests/test_js_work.py`. `ah-` 꼴은 `tools/import_aihub_pm.py` 의 `KEY_RE` 와 같다 —
  `tests/test_provenance.py`). 밖으로 보내지 않는 규칙(`label_qa_claude.local_only`)은 여전히 `ah-` 로 시작하는 키를 전부 막는다.
  - 고치기에서 서버는 분할이 정해진 이미지가 있는 카메라의 고정 분할을 막는다(409 — split.py 는 정한 분할을 안 옮긴다). 이미지가 남은
    카메라(휴지통 포함·카메라 폴더의 파일)는 지우지 못한다(409). 고치기·지우기·넣기는 **`capman.commit_lock` → `ingest_lock` 순서로**
    쥔다(바꾸면 서로 막힌다).
  - `set_splits` 는 **서버 API 가 없고 서버 잠금을 쥐지 않는다**(부르는 것은 `tools/import_aihub_pm.py --pin-train` 뿐 — 이미 다른 분할에
    든 카메라를 막는 것은 그 도구의 `pin_plan`). 서버에서 부르게 되면 두 잠금과 `use["assigned"]` 검사를 함께 넣을 것.
  - 이미지가 있는 카메라의 키 바꾸기(`camera_rename.py`)·몇 장만 옮기기(`camera_move.py`)는 순서·막는 것이 각 머리말에 있다 — **DB 행이
    없는 파일을 가리키는 때가 없게**(그러면 정리 뒤의 prune 이 그 행을 라벨째 지운다). 둘 다 작업 큐에서 돈다. 키 바꾸기는 카메라
    폴더 안의 링크가 폴더 밖을 가리키면 아무것도 옮기기 전에 막는다(`plan_rename` 의 `inside` — 링크 너머의 파일 이름을 바꾸게 된다).
  - **카메라 키를 바꾸면 넣기 전인 캡처·올리기 세션도 넣기 잠금 안에서 새 키로 간다**(`server._rename_sessions`·`upman.rename_camera`),
    올리기 묶음이 고른 카메라는 지울 수 없다(`upman.using` — 409 — 묶음 열기 `begin` 도 `commit_lock` 안에서 카메라를 본다). 카메라를
    고른 채 기다리는 새 세션 종류를 만들면 두 곳에 넣을 것. 카메라 등록·고치기·지우기 뒤 화면은 라벨링 쪽 목록도 다시 받는다
    (`loadState` — 이미지 보기 '카메라 옮기기' 칸의 `S.camReg`).
  - 영상 올리기(`capture_upload`)는 어떻게 끝나든(취소·예외 포함) 다 받지 못한 세션을 치운다(`capman.discard(force=True)`).
  - 카메라를 고르는 칸을 새로 만들면 `camLabel`(`키 · 장소 (꼬리)`)을 쓸 것. **장소는 화면에만 쓴다** — 서버 로그·git 에 넣지 않는다
    (테스트의 장소는 지어낸 것).
