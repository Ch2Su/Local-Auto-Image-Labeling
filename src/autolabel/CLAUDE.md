# src/autolabel — 저장 경로·서버에서 지킬 것

글 속의 '위·아래 …' 가 이 파일에 없는 절이면 루트 CLAUDE.md 의 절이다. **규칙만 둔다** — 날짜·검증 번호·'전에는' 경위는 그 코드의
주석·테스트·`docs/test-history.md` 에 있다. 줄이기 전 판은 `git show 33d9ed5:src/autolabel/CLAUDE.md`(그보다 앞은 `ddcacb8`).
사용자 문서·단축키는 README '검수 UI 사용법'. **함께 볼 곳**(이 파일에는 요약만 둔다):
- 화면(`web/*.js`·`index.html`·`style.css`) — `src/autolabel/web/CLAUDE.md`(그 폴더를 다루면 함께 읽힌다).
- 클래스 목록·새 프로젝트·시작 모델 바꾸기·클래스 번호 잇기를 고칠 때 — **`docs/rules/classes.md` 를 먼저 읽을 것**.
- 영상 캡처·카메라 등록/고치기/지우기/키 바꾸기/옮기기를 고칠 때 — **`docs/rules/capture.md` 를 먼저 읽을 것**.

## 자리·환경

- **자리(설정·데이터 기준·화면 파일·소스 저장소)는 `paths.py` 의 `APP` 한 곳에서 정한다.** **패키지에서 `__file__` 로 자리를 새로
  구하지 말 것**(`tests/test_paths.py` — 배포판에서는 소스 자리와 데이터 자리가 다르다).
- **WSL 학습은 Windows 의 선택 기능이다** — 서버는 `wsl_train` 을 WSL 요청이 올 때만 불러 온다(`server._wsl`). **맨 위에서 import
  하지 말 것**(`tests/test_wsl_optional.py`).
- **장치는 `cfg.device` 하나로 읽고 정하는 곳은 `devices.py` 하나다 — `torch.cuda.is_available()` 을 여기저기서 따로 부르지 말 것.**
  사람이 적은 장치는 CUDA 가 없어도 바꾸지 않고(몰래 CPU 로 돌리지 않는다), `auto` 는 MPS 를 고르지 않는다(사용자 결정 — devices.py 머리말).
- **학습 세트는 옆 폴더(`<dataset>.building`)에 만든 뒤 바꿔 끼운다**(`trainer.build_dataset` — 멈추면 옛 세트 그대로). 만드는 동안
  디스크는 옛 세트 + 새 세트만큼 쓴다. 옆에 남은 `.building`·`.old` 는 멈춘 지난번 것이고 다음 만들기가 치운다.
- 학습 요약의 '분할마다 박스가 없는 클래스'(`trainer.BuildReport.class_gaps`)는 알리기만 한다 — **막지 않고 최소 박스 수 같은 문턱도
  두지 않았다**.
- **프로젝트마다 앱을 따로 만든다**(`server.create_multi_app` — Store·작업큐·SAM 이 따로). **'현재 프로젝트' 를 서버에 하나 두고 바꾸는
  방식은 쓰지 말 것**(자동 저장 때문에 브라우저 탭 두 개가 엉뚱한 프로젝트에 저장한다). **GPU 작업(predict·train·resume·train_wsl·
  resume_wsl)은 프로젝트를 가로질러 하나만 돈다**(`jobs._claim_gpu`, 막히면 409). SAM 도 프로세스에 하나만 올린다(`segmenter._active`).

## DB·저장

- **스키마 버전은 `PRAGMA user_version`(`store.SCHEMA_VERSION`).** **값을 바꾸는 새 마이그레이션은 번호를 올리고 '지금 번호 < N'
  으로 가르며, 바꾸기 전에 `copy_db` 로 사본을 뜰 것**(이름은 `_before_copy` — 같은 초에도 안 덮는다).
- **이미지 경로는 `images.path`(절대)와 `images.rel`(DB 폴더 기준, 밖이면 NULL) 둘이다.** 읽는 쪽은 path 만 읽는다. **path 를 쓰는 SQL 은
  rel 도 함께 적는다**(`rel=?` + `self.rel_path(경로)` — `tests/test_image_relpath.py`). 열 때는 `_relocate` → `_refresh_rel` 순서다
  (거꾸로 하면 DB 폴더가 옛 DB 폴더의 위가 된 때 못 찾는다). `Store` 를 여는 새 진입점도 `store.open_notes()` 를 찍을 것. **rel 은 믿지
  않는다** — DB 는 다른 PC·사람에게서 온다. 다시 찾는 것은 `_rel_target` 을 지난 자리(DB 폴더 아래, 링크를 푼 자리)뿐이다.
- **편집 버전 `images.rev`**(DB 트리거 `store._REV_TRIGGERS` 가 올린다 — 같은지만 본다): 박스 저장·상태 바꾸기에 실린 rev 가 다르면
  409(아무것도 안 씀), rev 를 안 보내는 옛 화면·도구는 덮는다. 화면 쪽 약속(`S.cur.rev` 를 받는 곳)은 web/CLAUDE.md. **자동 라벨링의
  대상 고르기와 '시작 때 본 값' 은 `store.predict_snapshot` 한 읽기다** — 부르는 쪽이 id 를 먼저 고르지 말고 `run(statuses=, work_batch=)`
  로. `tests/test_edit_version.py`·`tests/test_js_conflict.py`.
- **자동 라벨링은 이미지에 있던 박스 가운데 origin 이 auto 가 아닌 것(human·seed·aihub·owl)을 지우지 않는다**(`predictor.keep_human_boxes`
  — 남기고, 클래스를 가리지 않고 `predict.keep_iou` 이상 겹친 예측만 빼고 더한다). 지금 박스는 쓰기 트랜잭션 밖에서 읽지만
  `apply_prediction` 의 rev 견주기가 그 사이의 저장을 막는다. 예측을 쓰는 새 길도 이것을 거칠 것. `tests/test_predictor.py`.
- UI 를 실제 DB 로 만져야 하면 먼저 `GET /api/images/{id}` 로 떠 두고 끝나면 `PUT /api/images/{id}/boxes` 로 되돌릴 것(자동 저장 — 루트 'UI 조작').
- **박스를 바꾸는 길은 전부 `store._replace_boxes` 를 지난다**(변경 이력). 새 경로도 그걸 거치게 하고, `_write_lock` 은 **부르는 쪽이**
  쥔다(안에서 다시 잡으면 멈춘다). `_replace_boxes` 는 박스가 그대로면 boxes 행을 다시 넣지 않는다(영역만 바꾸는 저장에서 박스 행 id 가 남는다).
  - 이력의 목록은 `hist_lists` 에 한 번만 두고 `box_history` 는 `#<id>`(그 전 줄은 JSON 글자)로 가리킨다 — 쓰기 `_hist_put`, 읽기
    `_hist_bodies` → `_hist_text`. 이력 JSON 의 반올림(좌표 7자리 = `_box_key`)을 줄이면 `masks.SAME` 도 볼 것. 목록에는 FOREIGN KEY 가
    없다 — **이미지를 지우는 새 길은 `delete_images`(`_hist_gc`)를 거칠 것.**
  - 파일을 바꾼 이미지(`store.replace_file`)의 그 전 이력은 옛 화면 좌표다 — crop 은 서버가 되돌리기를 막지만(`store.crop_entries`)
    예전 VIRAT `--recrop`(도구는 뺐다) 이력은 가려내지 못한다.
- 여러 장을 연달아 고친 뒤에는 **박스가 줄어든 저장을 확인할 것**(상단 '변경 기록' 이나 `GET /api/history?shrunk=1`).
- 도구가 부르는 store 의 쓰기는 `BEGIN IMMEDIATE` 안에서 '본 값'(rev, 옛 도구는 updated_at — `_as_expected`)과 견준다. 새 쓰기 메서드도.
- 학습 세트·내보내기는 승인 이미지와 영역을 `store.approved_snapshot()` 한 읽기로 뜬다 — 따로 읽으면 그사이 승인한 장의 영역이 빠진다.
- **목록을 읽어 두고 파일을 지우거나 옮기는 작업은 한 장마다 쓰기 잠금(`BEGIN IMMEDIATE`) 안에서 다시 확인하고 파일 일·DB 일을 함께
  한다**(`store.purge_row`·`move_row`·`delete_missing` — 그사이 되살리거나 승인을 푼 장을 지우지 않게). 새 작업도(행만 id 로 지우는
  `delete_images` 는 파일을 건드리지 않는 길에만). `tests/test_tidy.py`.
- **미라벨 폴더에 그림을 먼저 쓰고 넣는 도구는 `store.ingest_batch(adopt=True)` 로**(그사이 폴더 스캔이 먼저 등록한 빈 행만 채운다 —
  그 docstring). 항목의 `domain` 도 같은 트랜잭션으로 넣는다 — 따로 `set_domain` 을 부르지 말 것.
- DB 하루 사본은 `store.backup_daily`(때는 `server._DailyBackup` — `day` 는 사본을 뜬 **뒤에** 바꾼다). **DB 를 뜨는 새 길은 `copy_db`
  로**(임시 이름에 뜬 뒤 바꿔 끼운다). 도구가 바꾸기 전에 뜨는 사본의 이름은 `store.free_backup_path(db, tag)` 로(같은 초에 두 번 돌려도
  앞 사본을 덮지 않는다 — 지금은 crop·mask·merge·import_proposals). 시험 서버는 `backup.keep: 0`. **서버를 켤 때 DB 에 쓰는 일(클래스
  맞추기 등)은 그날 사본을 뜬 뒤에** 둘 것.
- 같은 자리 일괄 수정(`store.same_place` → `set_class_bulk`)은 묶음(grp)이 정해지기 전의 새 이미지에는 쓸 수 없다.
- **미라벨로**(`store.unlabel_pending` ← `POST /api/bulk/unlabel` — 라벨링 한 장·이미지 보기 여러 장)는 **검수 대기만** 박스를 모두 지우고
  미라벨로 돌린다(다른 상태는 skipped). 가릴 영역·태그는 그대로(사용자 결정). 이력은 source='bulk' 한 묶음이고, `revert_batch` 는 박스를
  다 지운 줄을 되돌릴 때 그 장이 **아직 미라벨이면** 검수 대기로 돌린다(박스가 든 미라벨은 다음 자동 라벨링이 덮는다). 한 장은 rev 를 싣는다.
  `_replace_boxes` 는 빈 이미지의 첫 박스를 이력에 남기지 않지만 **되돌리기(revert·restore)는 비어 있던 장에도 남긴다**(안 남기면 변경 기록이
  그 묶음을 되돌린 것으로 그리지 않는다).
  `tests/test_unlabel.py`.
- **태그**(`tags`·`image_tags`)는 라벨이 아니라 `updated_at`·변경 이력에 남기지 않고, 학습·분할·`test_baseline` 은 보지 않는다. 분할 등에
  쓰게 되면 **id 로 가리킬 것**(이름은 바뀐다).
- 이미지를 밖에서 편집해 확장자·크기가 바뀌면 조용히 어긋난다 — **`labeler.py check`**(파일 없음·열리지 않음·크기 불일치·경로
  표기), 크기만 바뀌었으면 `--fix-size`(박스 값은 그대로 둔다).

## 그림 파일·서버

- **원본·썸네일·휴지통 비우기·정리는 그림 폴더(`Config.image_roots()`) 밖 파일을 내주거나 지우거나 옮기지 않는다** — 받은 DB 의
  `images.path` 는 아무 절대경로나 가리킬 수 있다. **파일을 열어 내주거나 지우거나 옮기는 새 길도 `inside(path, cfg.image_roots())` 를
  거칠 것**(서버는 403 — 있는지도 안 알림). '같은 폴더인가' 를 새로 견주는 곳도 글자만 보지 말 것(`inside` 는 `samefile` 로 한 번 더 —
  macOS 는 대소문자를 안 가리는데 `normcase`·`resolve` 가 글자를 그대로 둔다).
- 서버가 내주거나 휴지통 비우기가 지우는 파일은 `Config.image_file_ok`(그림 폴더 안 + `IMG_EXTS` + DB 폴더의 메타 폴더 밖)로 본다.
  **학습 세트 만들기(`build_dataset`)·템플릿 비율(`_display_ratio`)은 일부러 이 검사를 하지 않는다**(DB 사본 실험이 원래 그림을
  가리킨다). 그림 자리 검사를 새로 만들면 **링크를 푼 자리**의 확장자·메타 폴더로 볼 것(`image_file_ok`·`Store._rel_target` 이 그렇다).
- **`yolo_io.image_size` 는 PIL 의 원래 `Image.open`(`plain_image_open`)으로 연다** — Ultralytics(8.4.212·8.4.228 에서 확인)가 import 때 갈아 끼운
  `Image.open` 은 못 알아보는 파일에서 `pi-heif` 를 지금 파이썬 환경에 설치하려 든다(`.venv` 는 다른 프로젝트도 쓴다). **이 패키지에서
  그림을 여는 곳은 전부 그것으로** — 직접 부르는 줄이 생기면 `tests/test_yolo_io.py` 가 막는다(주석에도 그 글자를 괄호까지 쓰면 걸린다).
  `YOLO_AUTOINSTALL=false` 만으로는 `ModuleNotFoundError`(OSError 가 아니다)가 나므로 여는 쪽은 여전히 `plain_image_open` 이어야 한다.
- **검수 서버는 다른 사이트에서 부르기를 막는다**(`server._RequestGuard` — 규칙은 그 docstring). TestClient 는
  `base_url="http://127.0.0.1:7860"` 으로(기본 testserver 는 400). **엔드포인트의 `-> dict` 반환 주석은 지우지 말 것** — 그 덕에 결과의
  NaN 이 null 로 나간다.
- **오류 응답(4xx·5xx)은 `Cache-Control: no-store` 로 나간다**(`no_cache_web` — 크롬은 캐시 헤더가 없는 410 을 기한 없이 캐시한다).
  파일이 없을 때의 응답 코드를 바꾸거나 캐시 헤더를 직접 다는 길을 만들면 `tests/test_server.py` 의 두 테스트를 볼 것.
- 여러 장 바꾸기는 `/api/bulk/…` 에 두고 **`/api/images/...` 밑에 두지 말 것**(`{image_id}` 경로와 겹치면 FastAPI 가 422 에서 멈춘다).

## 작업·잠금

- 작업 상태(끝남·오류)는 GPU 자리를 놓은 **뒤에** 적는다(화면이 '끝남' 을 보고 곧바로 다음 작업을 걸어도 409 가 안 나게). 작업이
  돌지 않을 때만 할 일은 `with jobs.idle():`(돌면 `JobBusy` → 409), 클래스 더하기·목록 바꾸기·시작 모델 바꾸기는 `class_lock` 도.
  영상 캡처·이미지 넣기의 스캔도 `class_lock` 을 쥔다(작업 큐 밖이라 `jobs.idle` 이 못 막는다). **잠금 순서는 `capman.commit_lock` →
  `ingest_lock` → `class_lock`** — `class_lock` 을 쥔 길은 앞의 둘을 쥐지 않는다. '폴더 스캔' 작업은 작업 큐에서 돌아 쥐지 않는다.
  **스캔(`ingest`)을 부르는 새 길은 `server.ingest_lock` 을 쥘 것**(`job_scan`·영상 캡처 넣기가 쥔다).
- **작업 대기열(`JobManager.submit` — 흐름은 jobs.py 머리말)**: 지금은 배치 자동 라벨링(`POST /api/jobs/predict {work_batch}`, key
  `predict:<배치>`)만 쓴다 — 돌 수 없으면 서고, 같은 key 는 하나만. 다른 작업(`start`)은 그대로 '돌면 409' 이고 서 있는 항목은 그 뒤를
  기다린다. 다음 항목은 끝나는 작업 스레드가 **상태를 적기 전에, 그 관리자의 잠금 안에서** 꺼낸다(`_drain_locked` — 떼어 놓으면 그 틈에 선
  항목을 아무도 꺼내지 않는다), GPU 를 놓았으면 잠금 밖에서 다른 프로젝트를 깨운다(`_wake_all`). **대기열은 메모리에만 둔다**(서버를 다시
  켜면 사라진다 — 시작 전이라 쓴 것이 없다). 대기열에 다른 종류를 더하면 그 작업 함수가 '시작할 때' 설정·대상을 읽는지 볼 것(선 사이
  클래스·시작 모델이 바뀔 수 있다). 대기열에서 시작한 작업은 `Job.queued_id`(항목 번호)를 들고 `/api/state` 의 `dequeued`
  (`jobs.from_queue` — `Job.brief`)에 남는다 — 화면 `noteDequeued` 가 제가 본 항목만 한 번씩 알린다(3초 폴링 사이에 끝난 실패도).
  `tests/test_job_queue.py`.
- **작업 밖에서 작업 로그에 줄을 넣을 때는 `Job.say` 로**(그냥 붙이면 진행 표시줄의 다음 갱신이 지운다).
- SAM·예측 비교 모델은 모든 탭이 한 잠금이다(`segmenter._SAM_LOCK`·`predictor._LIVE_LOCK`) — `_load` 안에서 다른 탭 것은 `_unload`
  로 내린다. **거기서 `release()` 를 부르면 같은 잠금을 다시 잡아 멈춘다.**
- GPU 작업이 도는 동안 예측 비교·SAM 은 CPU 로 돈다(`jobs.gpu_busy` — 시작할 때 `server.free_gpu()` 가 모든 탭의 모델을 내린다, 함정 9).

## 클래스 번호 — 요약 (전문 `docs/rules/classes.md`)

- **모델 출력 번호를 저장하지 말 것** — 예측은 그때 올린 모델의 `names` 로 잇는다. 클래스 번호를 잇는 새 길(도구 포함)도
  `build_class_map(model.names, classes, cfg.class_map)` 으로.
- **설정의 classes 를 읽는 곳(패키지와 tools/)은 모두 `ingest.config_classes` 로** — `cfg.get("classes") or []` 처럼 읽지 말 것. 이름은
  `classmap.norm` 으로 견준다.
- **`set_classes` 를 부르는 새 길은 `ClassNameClash` 를 잡을 것**(안 잡으면 `sqlite3.IntegrityError` 로 스캔이 한 장도 못 넣는다).
- 설정 파일을 다시 쓰는 것은 `project.yaml` 뿐이고, 쓴 뒤 `cfg.raw` 를 통째로 바꿔 끼운다. **없는 파일을 Ultralytics 에 넘기지 말 것**
  (공식 자산 이름이면 인터넷에서 받는다), 체크포인트는 `classmap.read_model_info` 로만 읽는다.
- **서버에 클래스 번호를 쓰는 새 길은 그 쓰기 트랜잭션 안에서 번호가 지금 목록에 있는지 볼 것**(`set_boxes_rev(check_classes=True)`
  등). **새 번호를 이미 쓰는 박스는 묻지 않고 새 클래스에 넘기지 않는다**(adopt — 409 로 묻고 센 수를 실어 다시). 클래스 지우기는 맨 끝·
  박스가 하나도 없는 것만, classes 표의 번호에 빈 자리가 있으면 더하기·지우기·시작 모델 바꾸기는 아무것도 안 바꾼다.
- 클래스 칸의 수(`store.class_box_counts`)는 이미지별 (rev, updated_at, 줄 수)로 캐시한다 — **rev 를 올리지 않고 박스·영역을 바꾸는 길을
  만들지 말 것.**

## 영상 캡처·카메라 — 요약 (전문 `docs/rules/capture.md`)

- 영상 캡처는 **작업 큐를 쓰지 않는다**(학습 중에도 캡처). 세션 id 는 `SID_RE` 로만, 파일은 세션·번호로만 내준다.
- 카메라 등록·고치기·지우기는 `cameras.yaml` 을 다시 쓰지 않고 그 줄만 고친 뒤 다시 읽어 확인한다. **장소는 서버 로그·git 에 넣지 않는다**
  (화면에만 쓴다 — 테스트의 장소는 지어낸 것).
- 카메라 키 바꾸기·몇 장 옮기기는 **DB 행이 없는 파일을 가리키는 때가 없게**(정리 뒤의 prune 이 라벨째 지운다). 카메라를 고른 채 기다리는
  새 세션 종류를 만들면 `server._rename_sessions`·`upman` 두 곳에 넣을 것. `set_splits` 는 서버 API·잠금이 없다(서버에서 부르게 되면 잠금
  둘과 `use["assigned"]` 검사를 함께).

## 앱 밖에서 쓴 줄 — DB 무결성(스키마 4)

`integrity.py` — 설계는 docs/db-integrity-design.md(사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위 D1·D3·D5). **DB 트리거가 앱 밖
sqlite3 의 쓰기까지 막고, 열 때 한 번 검사한다** — 그래서 store·health·split·export·trainer·도구는 그런 줄이 없다고 보고 쓴다.
- 막는 것: 정수가 아닌 클래스 번호·유한한 숫자가 아닌 박스 좌표(D1 — inf 도), 이미지 행이 없는 박스·영역(D3 — 외래 키를 끈 연결이 images 를 지워도
  `gone_images` 가 함께 지운다. id 바꾸기는 `SET rowid=…` 도 막는다 — 트리거에 열 목록을 달지 말 것), 못 읽는 가릴 영역(D5 — 좌표·`poly`
  JSON, 꼭짓점은 float 범위의 유한한 수 — 400자리 정수·1e999 는 json_type 을 지나도 `masks.from_row` 의 float() 가 멈춘다. 앱 밖에서 쓴
  BLOB·빈 글자 poly 는 from_row 가 읽더라도 손상으로 센다). 두 가지에 걸린 줄은 앞의 키에만 센다. 클래스 번호의 빈 자리(D2)·목록 밖
  번호(D4)는 여기서 보지 않는다(docs/rules/classes.md).
- 손상이 있으면 `Store` 는 아무것도 쓰기 전에 `integrity.DamagedDB`(무엇이 몇 개·이미지 id·고치는 명령). **sqlite3 로 DB 를 직접 읽는
  도구는 `integrity.open_readonly` 로 열 것**(같은 검사 — 읽기 전용 사본은 스키마를 올릴 수 없다). 더 새 프로그램이 만든 DB(스키마 번호가 더 큼)는 `Store`·`open_readonly` 둘 다 `integrity.NewerSchema` 로 거절한다
  (손상 검사보다 먼저 — 2026-12-07 묶음 13). 도구는 둘의 부모 `integrity.RefusedDB` 를 잡아 글만 찍고
  멈춘다(traceback 없이 — `tests/test_tools_edges.py` 의 `TOOL_RUNS`, 새 도구는 거기에 더할 것). 사본에서 셈하는 도구는 **사본을 뜨기 전에
  원본을** 볼 것 — 사본에서 걸리면 알림이 지워질 임시 경로를 가리킨다. 여러 프로젝트를 띄우는 서버(`create_multi_app`)는 손상된 프로젝트만
  빼고 `[경고]` 를 찍는다(모두 손상이면 멈춘다).
- 고치기는 `labeler.py repair`(보기만, `--apply` 면 `backups/<이름>_before_repair_<시각>.db` 사본과 지운 줄의 `.txt` 를 남기고 지운다 —
  변경 이력을 거치지 않는다). **스키마 번호가 이 프로그램보다 새 DB 는 보기·지우기 모두 거절한다**(`integrity.NewerSchema` — 열 때와
  지우는 트랜잭션 안에서 두 번 본다, 명령은 2 로 끝남). 더 새 프로그램의 트리거·열을 모르는 채 '손상' 으로 세어 지울 수 있어서다.
- **지키지 않는 것**: 앱이 켜져 있는 동안 밖에서 트리거까지 지운 뒤의 쓰기, images 를 `INSERT OR REPLACE` 로 바꾼 것(DELETE 트리거가 안
  돈다) — 둘 다 다음에 열 때 잡힌다. NaN 은 SQLite 가 NULL 로 넣어 NOT NULL 에 걸린다. 수의 범위는 `integrity._finite`(BETWEEN)로 본다 —
  **abs() 를 쓰지 말 것**(abs(-9223372036854775808) 은 SQLite 오류라 트리거가 멀쩡한 줄을 막고 열 때 검사가 멈춘다). 검사·repair 는 깨진
  UTF-8 글자도 읽어야 한다 — 고르는 image_id 는 정수만, repair 의 기록은 `text_factory = bytes` 로 읽어 `raw_text_hex` 로 적는다.
  `create_multi_app` 이 손상으로 뺀 프로젝트도 새 프로젝트 이름 겹침 검사(`name_taken`)에는 든다(`known`).
- 트리거 정의는 `integrity._TRIGGER_DEFS` 한 곳이다 — `Store` 가 열 때마다 `integrity.install` 로 없는 것은 만들고 **정의가 다른 것은 바꿔
  단다**(행은 그대로라 사본·스키마 번호가 필요 없다). 트리거를 더하거나 빼면 `store.needs_integrity_migration`·`SCHEMA_VERSION` 도 볼 것
  (`tests/test_integrity.py`·`tests/test_schema_version.py`).

## 가릴 영역

`masks.py` — 규칙·이유는 그 머리말. 무엇을 덮는지는 docs/label-rules.md 한 곳이다(기준을 바꾸면 거기와 화면 문구 `index.html`·`app.js`
를 볼 것). DB `masks` 표에만 있고 원본 그림은 그대로다. 박스가 빠지는가(`masks.drops`)·칠하는가(`masks.paints`)는 masks.py 한 곳 —
다른 곳에 따로 적지 말 것(trainer·export·health 가 함께 쓴다 — `tests/test_health_dataset.py` 가 진짜 학습 세트·내보내기의 라벨 줄 수와 견준다).
- **검수 우선순위(uncertainty — 목록의 색)는 가려져 학습에서 빠지는 박스를 세지 않는다**(`store.scored_boxes` — `masks.drops`). 다시 매기는
  store 의 길은 `score=` 를 받아 쓰는 트랜잭션 안에서 **쓴 뒤의** 영역으로 센다(`_score_now` — 저장·일괄 클래스·되돌리기·영역 템플릿).
  자동 라벨링은 `scored_boxes(최종 박스, get_masks)`. 우선순위를 새로 매기는 길도. 박스 저장·되돌리기의 답은 다시 매긴 값
  (`uncertainty`)을 싣고 화면 `setRowBoxes` 가 목록 줄에 넣는다(영역만 바꾼 저장도 색이 바로 바뀐다). `tests/test_uncertainty_masks.py`.
- 덮는 몫·같은 자리·한도·다각형 넓이는 화면과 **고치면 둘 다**(아래 표, `tests/test_js_parity.py`). 화면은 그릴 때마다 박스마다 부른다 —
  '칸마다 모든 영역 견주기'(영역 수의 세제곱)를 되살리지 말 것.
- 다각형은 DB `masks.poly` 열(꼭짓점 JSON)이고 x1·y1·x2·y2 는 바깥 사각형이다. **`masks` 를 SQL 로 바로 읽는 새 코드는 poly 도 읽을
  것**(안 읽으면 바깥 사각형으로 칠한다 — `runs/compare_1118_pretrain/make_extra.py` 가 그렇고, 옛 코드로 그 장의 영역을 다시 저장하면
  다각형이 바깥 사각형으로 바뀐다). 다각형의 안은 홀짝 규칙(칠하기·그림·고르기 모두), 칠하기는 픽셀 중심이 안이면.
- 템플릿(DB `mask_templates`)은 적용하면 이미지의 `masks` 로 **복사**된다. 여러 장 적용(`store.apply_mask_template`)은 일괄 수정 묶음으로
  되돌린다 — `revert_batch` 는 영역만 바꾼 줄이면 지금 박스를 그대로 두고 영역만 되돌린다. **비율은 장마다 파일을 열어 EXIF 회전을
  적용한 크기로 본다**(`_display_ratio` — DB 의 원시 비율로 보면 돌려 보는 사진에 영역이 엉뚱한 자리로 간다).
- **내보내기도 가릴 영역이 있는 그림을 못 읽으면 어느 장인지 말하고 멈춘다**(학습 세트와 같다, `masks.UNREADABLE`). 라벨만 내보낼 때도
  test 의 반 이상 덮인 박스는 빼고 `ignore/` 그림을 쓴다 — train·val 처럼 DB 박스 그대로 두자는 리뷰 제안은 받지 않았다(같은 test 가
  내보낸 방식에 따라 다른 정답으로 채점된다).

## 예측 비교·타일

- **예측 비교(P)** 는 운영 가중치로 한 장 추론만 하고 DB 에 쓰지 않는다. 모델이 모르는 클래스의 라벨과 영역이 반 이상 덮은 자리는
  견주지 않는다(예측 하한만 label_qa 0.10, P 는 `predict.conf`). **자동 라벨링(`AutoLabeler`)은 예열하지 않는다** — 첫 추론이 CUDA
  초기화로 길어지면 NMS 시간 제한에 걸려 검출이 'NMS time limit exceeded' 경고만 남기고 잘릴 수 있다(한 번 봤고 조건은 모른다).
- **타일 추론(`tiling.py` — 운영 조합·문턱·측정은 그 머리말과 docs/experiments-old.md '타일 추론'·docs/experiments.md '통째 1280 + 작은 박스만 타일')** 은 자동
  라벨링의 선택지다. 그림은 `ultralytics.utils.patches.imread`(Ultralytics 가 경로로 읽을 때와 같은 함수)로 읽는다. 예측 비교(P)는 통째 그대로다.
  - 조각 박스의 확대 확인(`zoom_conf`, `predict.tiles.verify_px`)은 **통째가 낸 박스에는 걸지 않는다**(1280 으로 학습한 모델에서 통째의
    진짜 작은 박스를 버렸다 — 넓히자고 권하지 말 것). 남은 박스의 좌표·신뢰도·클래스는 조각이 낸 그대로다.
  - **`detect` 에 설정을 `**` 로 넘기는 측정 스크립트는 새 키를 받으면 뜻이 바뀐다** — 옛 측정(`runs/tile_size_1202/tile_size_eval.py`·
    `photos_eval.py`·`runs/compare_1118_pretrain/tile_eval.py`)은 `verify_px: 0` 으로 묶어 두었다. 제품과 측정이 같은 박스를 내는지는
    `runs/tile_size_1202/photos_variants.py --check`.
  - 차량 클래스끼리는 클래스가 달라도 `class_iou` 이상 겹치면 하나만 남긴다(타일 `merge_cross`, 통째 `tiling.cross_class_keep` — 같은
    클래스 NMS 는 하지 않는다). **차량 클래스를 더하면 `VEHICLES` 에 넣을 것**(사람·탈것·라바콘은 묶지 않는다). 묶음에는 프로젝트
    클래스로 옮겨지는 차량 클래스만(`classmap.mapped_names` → `tiling.vehicle_ids`, 타일은 `detect(names=)`). 예측 비교(P)·label_qa 는
    걸지 않는다. 통째 정리에는 `model_version` 표시가 없다 — 11-20 이후 통째로 라벨링한 이미지는 정리된 것이다.
    `tests/test_tiling.py`·`tests/test_predictor.py`.
  - **프로젝트에 없는 클래스는 조각 추론에서도 `predict(classes=)` 로 NMS·`max_det` 전에 거른다**(`detect(classes=)` — 통째의 `keep_ids`
    와 같은 값). 뒤에서 거르면 모델만 아는 클래스가 조각의 한도를 먼저 채워 프로젝트 박스가 빠진다(2026-12-07 리뷰).

## 데이터 점검

`health.py`·`web/health.js` — 무엇을 어떻게 세는지는 health.py 머리말, 사용법은 README '데이터 점검'. **읽기만 한다**
(`store.health_snapshot` 한 읽기 트랜잭션, 파일은 열지 않는다).
- 덮인 몫은 한 요청에 한 번만, 필요한 박스만 잰다 — **히트맵 요청을 새로 만들면 수치 요청과 따로 재게 하지 말 것.** '눈여겨볼 것'
  (`_notes`)에는 숫자로 확인되는 것만 넣는다(많다·적다 같은 판단은 넣지 말 것). **수치의 뜻을 바꾸면 health.py 머리말·README·화면
  문구(index.html 의 `title`)를 함께 고칠 것.**

## 작업 배치·웹 이미지 넣기

`workbatch.py`·`upload.py`·`web/work.js` — 무엇·언제 생기는지는 workbatch.py 머리말, 사용법은 README '작업 배치'.
- DB 의 표·열은 `Store` 가 열 때 더한다(직전 사본 — 루트 'UI 조작'). 배치는 라벨이 아니다 — **`set_work_batch` 는 `updated_at`·변경
  이력·편집 버전을 건드리지 않는다**(자동 라벨링의 (상태, 편집 버전) 확인).
- **'데이터셋' 은 여전히 `approved` 하나다** — 학습·분할·내보내기·데이터 점검·`tools/` 가 approved 만 읽으니 그 뜻을 바꾸지 말 것.
  `reviewed`('검수 끝')를 올리는 길은 배치의 '데이터셋에 추가'(`store.add_reviewed_to_dataset` — **그 배치의 reviewed 만**) 하나다.
  **검수 대기·미라벨을 한꺼번에 올리는 길을 만들지 말 것.** reviewed 는 `label --all` 의 대상이 아니다. 서버의 `/status` 는
  어느 상태든 받는다(막는 것은 화면 — `setStatus`, web/CLAUDE.md). 상태를 고르는 새 코드는 reviewed 를 볼 것.
- **`ingest` 를 부르는 새 길은 `workbatch.ingest_as_batch` 로**(그냥 부르면 배치 없음). `tools/import_*` 는 배치 없음이다 — 묶는 것은
  `tools/work_batch.py`.
- 배치 자동 라벨링(`POST /api/jobs/predict {work_batch}`)은 **빈 목록이면 빈 목록 그대로** 넘긴다(None 이면 `AutoLabeler.run` 이 미라벨
  전부를 돈다). `/api/images/{id}` 의 `work` 는 `store.work_batch_brief`(장수를 세지 않는다 — 이미지를 열 때마다 부른다).
- **웹 이미지 넣기(`upload.py` — 흐름·약속은 그 머리말)**: 넣기 전에는 unlabeled 에 아무것도 없다. 넣기는 `capman.commit_lock` →
  `ingest_lock` 순서·`_capture_blocker` 를 따른다. 자리를 잡은(`reserve`) 쪽은 **어떻게 끝나든 `accept` 나 `reject` 를 부른다**(안 부르면
  그 이름이 '받는 중' 으로 남아 묶음을 넣을 수 없다). 넣을 목록은 `committing` 으로 바꾸는 그 잠금 안에서 뜬다. 넣기를 기다리는 묶음의
  새 키(`UploadManager.waiting_keys()`)는 자동 카메라 번호가 피한다 — `vid-NN` 을 새로 잡는 길도 그것을 넘길 것. `tests/test_upload.py`.

## 고치면 둘 다 — 같은 규칙이 두 곳에 있는 짝

한쪽을 고치면 다른 쪽도 고친다. 괄호는 같음을 지키는 테스트, 자세한 규칙은 이 파일·web/CLAUDE.md·docs/rules/ 의 그 절.

| 이쪽 | 저쪽 |
|---|---|
| `masks.covered`(다각형이면 `_slab_union`, 연산 순서까지)·`same_rect`·`SAME`·`MAX_MASKS`(500)·`MAX_POINTS`(100)·`masks.poly_area`(홀짝 규칙) | 화면 `maskCover`·`maskSlabs`·`sameRect`·`MASK_SAME`·`MASK_MAX`·`MASK_MAX_PTS`·`polyAreaPx` (`test_js_parity`) |
| `store.class_box_counts` 의 '반 이상 가려짐' | 화면 `classRowInfo`(`maskCover ≥ MASK_DROP`) |
| `split._ratios`(비율 0 인 val 은 test 처럼 뺀다) | `health.used_splits` |
| `trainer.BuildReport.class_gaps` | `health.report` 의 분할별 수 (`test_health_dataset`) |
| `store._list_where` | `store.health_snapshot` 의 WHERE (`test_health`) |
| `tools/label_qa.py` 의 `analyze_image` | 브라우저 `computeFindings` |
| `tiling.py` | `tools/test_tiles.py`(같은 함수를 쓴다 — 고치면 측정도 바뀐다) |
| SAM 의 '작게 나오면 주변만 잘라 다시'(segmenter.py 머리말) | `runs/sam_click_bench/bench.py --variant thybrid` |
| `projects.weights_path`(가중치를 '있다' 고 알리기) | `config.pretrained_path`(여는 곳 — `weights/<이름>` 도 본다) |
| `classmap.plan_classes` | 화면 `npPlan` (`test_js_project`) |
| `classmap.name_problem`(NEL·LS·PS 까지)·서버 `str.strip()` | 화면 `npNameProblem`·`ctl`·`npStrip` |
| `capture.py` 의 `frame_name`·`parse_start`·`small_gray`·`changed_pct`·이름의 시각 꼴 | `tools/extract_frames.py`(바이트까지)·provenance `_COMPACT` |
| `capture.notime_name` | provenance `_from_name`(None 인지)·화면 `capNoTimeName` |
| `capture._auto_camera` | 화면 `capAutoCamera` |
| `provenance.key_problem` | 화면 `camKeyProblem`·`camNewSeries` (`test_js_work`) — `ah-` 꼴은 `tools/import_aihub_pm.py` 의 `KEY_RE` (`test_provenance`) |
| `yolo_io.IMG_EXTS` | 화면 `upExtOk`·`WK_EXTS` (`test_js_work`) |
| 상태 칸 `#filter-status` 의 글 | 화면 `EMPTY_STATUS` |
| 단축키 처리기 | 단축키 전체 `KEY_SHEET` |
| 화면 `workOpen` | 화면 `hcOpenFiltered`(같은 약속) |
| 영상 캡처 API(`capture/…`·`state`·`jobs/predict`) | `tools/auto_capture.py` |
| `trainer.py` 의 resume.pt 남기기·이어하기·`trim_results_csv`·`attach_callbacks` | `wsl/train_wsl.py` 의 같은 일·`trim_results_csv`·`attach`(Windows 코드를 import 하지 않는다 — 루트 함정 8) |
| `eta.parse_mark`(`EPOCH_DONE=k/N`) | `wsl/train_wsl.py` 의 `mark_epochs` |
| `masks.IGNORE_DIR`·`masks.DROP` | `wsl/eval_test.py` 의 `IGNORE_DIR`·`IGNORE_COVER` |
| `server._JOB_NAMES` | 화면 `watchJob` 의 작업 이름 표 |
| `POST /api/jobs/predict {work_batch}` 의 답(`queued`·`already`)·`QueuedJob.to_dict`·`Job.to_dict` 의 `work_batch` | 화면 `queuedNote`·`noteQueue`·`workQueueInfo`(`test_job_queue`) |
| `jobs.from_queue`·`Job.brief`(`queued_id`·`status`·`error`) | 화면 `noteDequeued`(`test_job_queue`) |
| 박스 저장의 409 `classes_changed`(`was`·`now`·`classes`) | 화면 `isClassChange`·`classChangeText`·`resolveConflict`(`test_js_conflict`) |
| `autopick.Params.gap` 기본값(20) | `tools/auto_capture.py` 의 `--gap` 기본값 |
