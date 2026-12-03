# src/autolabel — UI 조작·저장 경로에서 지킬 것

2026-11-10 에 저장소 루트 CLAUDE.md 에서 낱말 그대로 옮겨 왔다(그 파일이 매 세션 읽혀 크기를 줄이느라). 글 속의 '위·아래 …' 는
루트 CLAUDE.md 의 절을 가리킨다.
이 파일은 `src/autolabel/` 아래 파일을 다룰 때만 읽힌다.

사용자 문서·단축키는 README '검수 UI 사용법'. 작업자가 알아야 할 것만:
- **자리(설정 파일·데이터의 기준·화면 파일·소스 저장소)는 `paths.py` 의 `APP` 한 곳에서 정한다 (2026-11-28, 포터블 앱 1단계 —
  docs/portable/m01-survey.md).** `config.ROOT`·`resolve()` 는 사용자 데이터 기준(개발 모드 = 저장소 루트, 전과 같다), 화면 파일은
  `APP.resource_dir`, '저장소 안이면' 은 `APP.source_dir`(배포판에서는 None). **패키지에서 `__file__` 로 자리를 새로 구하지 말 것**
  (`tests/test_paths.py` 가 막는다 — 배포판에서는 소스 자리와 데이터 자리가 다르다). 환경 변수 `LAL_USER_DATA` 로 데이터만 다른 폴더로.
- **WSL 학습은 Windows 의 선택 기능이다 (2026-11-28, 포터블 앱 2단계).** 서버는 `wsl_train` 을 WSL 요청이 올 때만 불러 온다
  (`server` 안의 `_wsl`) — **맨 위에서 import 하지 말 것**(`tests/test_wsl_optional.py`). `wsl_train.supported()` 가 서브프로세스 없이
  Windows·WSL 스크립트를 먼저 보고, 아니면 `/api/wsl` 이 `supported: false`(화면은 버튼을 감춤)·작업 요청은 GPU 를 잡기 전에 400.
  WSL 스크립트 자리는 `wsl_train.SCRIPTS`(`paths.APP` — 개발 모드는 저장소의 `wsl/`).
- **장치는 `cfg.device` 하나로 읽는다 (2026-11-28, 포터블 앱 3단계 — `devices.py`).** `auto` 면 CUDA → CPU 로 고르고, 설정에
  키가 없으면 `auto`(그 전에는 `0`). **Apple GPU(MPS)는 `auto` 가 고르지 않는다**(같은 날 사용자 결정 — 실제 Mac 이 없어 확인할 수
  없다, `mps` 를 적은 사람만. macOS 에서는 `autolabel._set_env_defaults` 가 `PYTORCH_ENABLE_MPS_FALLBACK=1` 을 기본으로 — torch 보다
  먼저 import 돼야 먹는다). 사람이 적은 장치는 CUDA 가 없어도 바꾸지 않는다(몰래 CPU 로 돌리지 않는다). 이 저장소의
  config.yaml 은 `0` 그대로다. **`torch.cuda.is_available()` 을 여기저기서 따로 부르지 말 것** — 장치를 정하는 곳은 `devices.py` 하나다.
- **학습 세트는 검사 → 옆 폴더(`<dataset>.building`)에 만들기 → 바꿔 끼우기로 만든다 (2026-11-28, 포터블 앱 4단계 — `trainer.build_dataset`).**
  도중에 멈추면 옛 세트가 그대로다(그 전에는 먼저 지우고 검사했다). 옛 세트의 학습 캐시(`.npy`·`.cache`)는 만들기 전에 지운다 —
  만드는 동안 디스크는 옛 그림·라벨 + 새 세트만큼 쓴다. `data.yaml` 의 `path` 는 최종 자리다. 옆에 `.building`·`.old` 가 남아 있으면
  지난번 만들기가 멈춘 것이고 다음 만들기가 치운다. `tests/test_dataset_swap.py`.
- **DB 스키마 버전은 `PRAGMA user_version`(`store.SCHEMA_VERSION`, 2026-11-28 포터블 앱 5단계 — 지금 3: 11-29 의 편집 버전 `images.rev`).** `Store.__init__` 이 열
  맞추기(ALTER TABLE ADD COLUMN)를 마친 뒤 번호를 적고, 더 새 번호의 DB 는 아무것도 쓰기 전에 거절한다. **값을 바꾸는 새
  마이그레이션은 번호를 올리고 '지금 번호 < N' 으로 가르며, 바꾸기 전에 `copy_db` 로 사본을 뜰 것**(이름은 `_before_copy` — 같은 초에도 안 덮는다).
- **이미지 경로는 `images.path`(절대경로)와 `images.rel`(DB 폴더 기준, '/' 로 이음 — DB 폴더 밖이면 NULL) 둘이다 (2026-11-28, 포터블 앱
  6단계·스키마 2).** 읽는 쪽은 전처럼 path 만 읽는다(패키지·도구 백여 곳 — 바꾸지 않았다). **path 를 쓰는 SQL 은 rel 도 함께
  적는다**(`rel=?` + `self.rel_path(경로)` — `tests/test_image_relpath.py` 가 패키지의 SQL 문자열을 모아 막는다). 열 때마다
  `_relocate`(옮긴 DB — path 의 파일이 없고 `DB 폴더/rel` 에 있는 행만, 그 전에 `_before_relocate_` 사본) → `_refresh_rel`(DB 폴더
  아래 행의 rel 을 path 에 맞춤) 순서다 — 거꾸로 하면 DB 폴더가 옛 DB 폴더의 위가 된 때 못 찾는다. **파일이 있는 행은 다시 찾지
  않는다**(파일 없음이 늘면 prune 이 행을 지운다 — DB 사본만 옮긴 시험 서버도 그래서 원래 그림을 가리킨다). 열 때 한 일은
  `store.open_notes()` 로 서버·명령(`cli._setup`)·`tools/work_batch.py` 가 찍는다 — `Store` 를 여는 새 진입점도 찍을 것.
  **rel 은 믿지 않는다 (2026-11-29, Gemini 리뷰 묶음 9)** — DB 는 다른 PC·사람에게서 온다. `_rel_target` 이 빈 조각·`.`·`..`·`\`·`:`
  가 든 rel 을 받지 않고, 풀어 본 자리(링크 포함)가 DB 폴더 아래(`rel_path`)일 때만 다시 찾는다 — 전에는 `../밖`·절대경로 rel 로 path
  가 DB 폴더 밖 파일이 되어 그림 주소가 그 파일을 내주고 휴지통 비우기가 지울 수 있었다. 건너뛴 수는 `relocated["bad"]`·`[경고]`.
- **새 프로젝트 만들기와 모델↔프로젝트 클래스 잇기 (2026-11-29 — `classmap.py`·`projects.create_project`·`web/project.js`, 사용법은
  README '3. 새 프로젝트').** 규칙과 이유는 `classmap.py` 머리말 한 곳이다. 지킬 것만:
  - **모델 출력 번호를 저장하지 말 것** — 박스는 프로젝트 클래스 번호, 예측은 그때 올린 모델의 `names` 로 이름을 잇는다(`build_class_map(
    model.names, classes, cfg.class_map)`). 같은 이름 → 그 클래스, 아니면 `class_map`, 둘 다 아니면 버림. 클래스 번호를 잇는 새 길(도구
    포함)도 `cfg.class_map` 을 넘길 것 — `AutoLabeler`·`LiveDetector`·`tools/label_qa.py`·`auto_capture.py`·`import_aihub_pm.py` 가 넘긴다.
  - 차량 겹침 정리의 묶음은 **옮겨 갈 프로젝트 클래스 이름**으로 고른다(`classmap.mapped_names` → `tiling.vehicle_ids`) — `Pickup Truck` →
    `pickup` 처럼 이름을 바꿔 가져온 차량도 든다. 가시광처럼 모델 이름 = 프로젝트 이름이면 전과 같다.
  - 만들 때의 규칙(`plan_classes`): 프로젝트 클래스 이름이 시작 모델에도 있으면 그 모델 클래스를 그 이름 그대로. 그래야 `class_map` 키가
    프로젝트 이름과 안 겹쳐 학습한 모델(names = 프로젝트 이름)과 별칭이 갈리지 않는다. 화면 `npPlan` 이 같은 식이다 — **고치면 둘 다**
    (`tests/test_js_project.py`). 만든 뒤에는 서버(`alias_key_block` — `POST/PUT /api/classes`)가 `class_map` 키와 같은 이름을 400.
  - 체크포인트는 `classmap.read_model_info`(Ultralytics `torch_safe_load(safe_only=True)` — pickle 코드를 돌리지 않음, YOLO
    `DetectionModel` 만)로 읽는다. **없는 파일을 Ultralytics 에 넘기지 말 것** — 이름이 공식 자산이면 인터넷에서 받아 온다(먼저 `is_file`).
  - 만들기·목록·후보 가중치 API 는 **루트 앱**(`create_multi_app`)에 있다(`/api/projects/weights`·`/api/projects/inspect`·`POST /api/projects`)
    — 프로젝트 앱이 아니라서 화면은 `rootApi`(BASE 없이)로 부른다. 만들면 `root.mount` 로 그 자리에서 붙인다(`--config` 단일 서버에는 없음).
  - 만드는 것은 `data/<이름>/`(설정 `project.yaml`·DB·classes.txt·unlabeled)·`models/<이름>/start.pt`(시작 가중치가 `weights/` 밖일 때만
    복사)·`data/projects_added.yaml` 한 줄이다. 실패하면 이번에 만든 폴더만 지운다(이미 있던 폴더·이름은 409 로 먼저 거절).
  - **시작 모델 바꾸기 (같은 날 사용자 요청 — `classmap.plan_model_change`·`projects.plan_change`·`change_model`, 프로젝트 앱의 `GET /api/model`·
    `GET /api/model/weights`·`POST /api/model/plan`·`PUT /api/model`, 화면 `project.js` 의 `mc*`).** 지금 클래스 번호는 그대로이고 새 클래스만
    뒤에 붙는다 — 박스는 손대지 않는다(바꿀 것이 없다: 모델 번호를 저장하지 않으므로). 이름이 같은 모델 클래스는 잠기고, 새 클래스에는 만들
    때의 규칙을 그대로 건다. 예전 `class_map` 가운데 키가 새 모델에 있는 것은 고른 것이 정하고, 없는 것은 남긴다(`drop_aliases` 로 지움).
    **규칙은 서버 한 곳이다** — 화면은 고칠 때마다 `plan` 을 물어 그대로 그린다(`npPlan` 처럼 JS 로 옮겨 두지 않았다. 체크포인트는
    `read_info_cached` 가 파일(자리·크기·수정 시각)마다 한 번만 읽는다). 지킬 것:
    - **설정 파일을 다시 쓰는 것은 `project.yaml`(+ `project.created`)뿐이다**(`editable_problem`) — 사람이 쓰는 config.yaml 은 주석이 지워지니
      `config_snippet` 으로 적을 내용만 낸다(409). 디스크의 설정이 메모리(`cfg.raw`)와 다르면 쓰지 않는다(`ConfigChanged` — 409).
    - 쓴 뒤 **`cfg.raw` 를 통째로 바꿔 끼운다** — 서버의 모든 곳(작업·예측 비교·`alias_key_block`)이 같은 `Config` 를 쥔다. 예측 비교는 가중치
      경로가 키라 다시 올리고, `AutoLabeler` 는 작업마다 새로 만든다. 학습·자동 라벨링이 도는 동안(`jobs.busy`)은 409.
    - 클래스 목록은 `current_classes`(DB 와 설정 중 긴 쪽 — 앞부분이 다르면 멈춤). 쓰는 순서는 가중치 복사(`start_<sha 12>.pt`) → DB 클래스
      (붙이기만) → classes.txt → 설정. 기록은 `project.model_history`.
    - 상대경로 가중치는 `resolve` 로 사용자 데이터 기준으로 본다 — `Path(cfg.base_weights)` 그대로 보면 서버를 켠 폴더 기준이 된다
      (`pretrained_path` 가 못 찾으면 적힌 글자를 그대로 돌려준다. 시험 서버에서 저장소의 weights/ 를 '있다' 고 보였다).
    - 자동 라벨링이 바뀌는 것은 학습 전뿐이다(`active_weights` — 학습한 `model.weights` 가 있으면 그것). 학습한 뒤에도 다른 모델로 라벨링하는
      길은 없다(만들지 않았다 — 운영 가중치 자리를 바꾸면 학습이 끝날 때 그 파일을 덮는다, `trainer.promote_if_finished`).
- **이 폴더를 고친 뒤에는 회귀 테스트를 돌릴 것**(2026-11-12, `tests/` — `.venv\Scripts\python.exe -m pytest`, 루트 CLAUDE.md
  '회귀 테스트'). 아래의 '고치면 둘 다' 가운데 `maskCover`·`maskSlabs`·`sameRect`·`applyMaskTemplate`·`capNoTimeName`·`MASK_MAX`·
  `MASK_SAME`·`MASK_MAX_PTS` 는 `tests/test_js_parity.py` 가 화면과 서버를 대조한다.
- **편집은 0.6초 뒤 자동 저장된다**(`app.js` `markDirty`·`flushSave`) — UI 를 시험하면 실제 작업물이 바뀐다. 먼저
  `GET /api/images/{id}` 로 떠 두고 끝나면 `PUT /api/images/{id}/boxes` 로 되돌릴 것. 경합 시험은 **DB 복사본**(sqlite `backup()`)
  으로 띄운 서버에서 한다.
- **편집 버전 `images.rev` 로 두 탭·작업의 저장이 서로를 덮지 않게 한다 (2026-11-29, 스키마 3 — GPT-6.2 Astra 리뷰).** 라벨·상태가
  바뀌면 DB 트리거(`store._REV_TRIGGERS` — updated_at 을 SET 에 넣은 UPDATE·boxes·masks 의 행 변경)가 1씩 올린다(같은 초라도 갈린다.
  값의 크기는 뜻이 없고 같은지만 본다). 화면은 GET 의 `rev` 를 `S.cur.rev` 로 들고 박스 저장(`PUT boxes`)·상태 바꾸기(`POST status`)에
  싣는다 — 다르면 409 `{conflict, rev}` 이고 아무것도 안 썼다(`store.set_boxes_rev`·`set_status` 의 `expect_rev`). 박스 저장의 409 는
  **그린 것을 화면에 둔 채** 저장 칸을 '충돌' 로 바꾸고, 사람이 누를 때까지 저절로 다시 보내지도 넘어가지도 않는다(`S.conflict` —
  누르면 `resolveConflict`: 덮기 = 409 가 알려 준 rev 로 다시 / 다시 읽기). 상태의 409 는 다시 읽고 다시 누르게 한다(보지 않은 것을
  승인하지 않게). **서버가 지금 이미지를 바꾼 뒤 그 화면에 머무는 새 길은 응답·다시 읽은 `rev` 를 `S.cur.rev` 로 받을 것** — 안 받으면
  다음 저장이 충돌로 막힌다(지금 받는 곳: `saveBoxes`·`restoreEntry`·`reloadCurrentBoxes`·`syncCurrentAfterJob`·`setStatusNow`). rev 를 안
  보내는 옛 화면·도구는 전처럼 덮는다. 자동 라벨링은 (상태, rev) 를 견주고, **대상 고르기와 '시작 때 본 값' 뜨기는 `store.predict_snapshot`
  한 읽기다** — 부르는 쪽이 id 를 먼저 고르지 말고 `run(statuses=, work_batch=)` 로(전에는 작업 배치의 id 를 먼저 고르고 run 이 다시 읽어,
  그 사이 승인한 이미지를 덮었다). `tests/test_edit_version.py`·`tests/test_js_conflict.py`.
- **원본·썸네일·휴지통 비우기·정리는 프로젝트의 그림 폴더 밖 파일을 내주거나 지우거나 옮기지 않는다 (2026-11-29, GPT-6.2 Astra 리뷰).**
  그림 폴더 = `Config.image_roots()`(DB 폴더 + 설정 `data:` 의 미라벨·정리·시드 — 사람이 바깥 디스크를 적었으면 그것도), 판정은
  `config.inside`(링크·`..` 를 푼 자리). 받은 DB 의 `images.path` 는 아무 절대경로나 가리킬 수 있다(`_relocate` 는 path 의 파일이 있는 행을
  건드리지 않는다). 서버는 403(있는지도 안 알림), 휴지통 비우기는 파일·행을 그대로 두고 `PurgeReport.outside`, 정리는 글자로만 미라벨
  아래인 것을 `TidyReport.outside`. **파일을 열어 내주거나 지우거나 옮기는 새 길도 `inside(path, cfg.image_roots())` 를 거칠 것.**
  `inside` 는 글자로 안 맞으면 있는 폴더끼리 `samefile` 로 한 번 더 본다(2026-11-30 — macOS 는 대소문자를 안 가리는데 `normcase`·`resolve`
  가 글자를 그대로 둔다. CI 의 macOS 에서 같은 까닭의 실패로 찾았다). '같은 폴더인가' 를 새로 견주는 곳도 글자만 보지 말 것.
- **Gemini 4 Neon 리뷰 (2026-11-29·30 — 커밋 aa03583·3dc90c7·f69ab0c·5736740·af5b310·0a97d6a·8dfdd02) 로 생긴 규칙.** 이유는 각
  코드의 주석, 재현은 그 커밋의 테스트다(전부 고치기 전 코드로 돌려 실패하는 것을 봤다).
  - 서버가 내주거나 휴지통 비우기가 지우는 파일은 `Config.image_file_ok` 로 본다 — 그림 폴더 안 + `IMG_EXTS` + DB 폴더의 `backups`·
    `thumbs`·`capture`·`upload`·`autocapture` 밖. 바깥 디스크의 그림 폴더는 설정 `data.image_roots`(목록)로 더한다. **학습 세트
    만들기(`build_dataset`)·템플릿 비율(`_display_ratio`)은 이 검사를 하지 않는다**(일부러 — DB 사본 실험이 원래 그림을 가리킨다).
  - 되돌리기(`POST …/restore`)도 `rev` 를 싣는다(다르면 409). 없는 이미지의 `set_boxes_rev`·`set_status` 는 LookupError → 404. 같은 자리
    일괄 수정은 미리 본 id(`expect`)와 다르면 `BulkChanged` → 409.
  - 작업 상태(끝남·오류)는 GPU 자리를 놓은 **뒤에** 적는다 — 화면이 '끝남' 을 보고 곧바로 다음 작업을 걸어도 409 가 안 나게. 작업이
    돌지 않을 때만 할 일은 `with jobs.idle():`(돌면 `JobBusy` → 409 — 시작 모델 바꾸기는 그 안에서 `class_lock` 까지 쥐고, 계획한 뒤 DB
    클래스가 바뀌었으면 `ConfigChanged`). 클래스 더하기·목록 바꾸기도 `class_lock`.
  - 학습 세트·내보내기는 승인 이미지와 영역을 `store.approved_snapshot()` 한 읽기로 뜬다 — 따로 읽으면 그사이 승인한 장의 영역이 빠진다.
  - `split --reset` 은 승인 안 된 이미지의 옛 분할도 비운다(`report.cleared`) — 남기면 카메라 고정 검사가 유령 분할을 봤다.
  - 도구가 부르는 store 의 쓰기(`set_masks`·`apply_mask_template`·`replace_file`·`revert_batch`)는 `BEGIN IMMEDIATE` 안에서 '본 값'(rev
    정수, 옛 도구는 updated_at 글자 — `_as_expected`)과 견준다. 새 쓰기 메서드도 그렇게.
  - SAM·예측 비교 모델은 모든 탭이 한 잠금이다(`segmenter._SAM_LOCK`·`predictor._LIVE_LOCK`) — `_load` 안에서 다른 탭 것은 `_unload`
    (예측은 `_model`·`_key` 비우기)로 바로 내린다. **거기서 `release()` 를 부르면 같은 잠금을 다시 잡아 멈춘다.**
  - 다각형 넓이(`masks.poly_area` ↔ app.js `polyAreaPx`)는 홀짝 규칙이다(덮는 몫과 같은 `_slab_union`·`maskSlabs` — 꼬인 8자를 버리지
    않는다). 고치면 둘 다(`tests/test_js_parity.py`).
  - 분할 비율이 0 인 val 도 test 처럼 뺀다(`split._ratios` ↔ `health.used_splits`) — val 이미지가 있는 채 0 으로 바꾸면 쓰기 전에 멈춘다.
    음수·숫자 아닌 비율도 멈춘다.
  - 이미지 올리기 묶음의 폴더는 `up<세션 id 전체>`(`upload._bundle_dir` — 같은 초의 두 묶음이 한 폴더에 섞였다). 영상 캡처 넣기는
    지문을 세는 사이 다시 뽑으면 409, 지운 세션은 뽑지 않는다. 자동 카메라 번호(`capture.next_auto_key`)는 대소문자를 안 가린다.
    카메라 키를 바꿀 때 캡처·올리기 세션의 키도 넣기 잠금 안에서 바꾼다(`server._rename_sessions`).
  - 몇 장만 옮기기(`camera_move`)는 링크로 카메라 폴더 밖을 가리키는 파일과, 파일 없는 행의 새 자리에 이미 있는 파일을 막는다. 키
    바꾸기 계획은 파일 없는 행끼리의 새 경로 겹침도 막는다(409 — 전에는 DB 트랜잭션이 UNIQUE 로 실패했다).
  - 스캔은 미라벨 폴더 밖을 가리키는 링크를 넣지 않고 알린다. `seed_coco` 가 json 파일 하나면 그 그림 폴더(`coco_io._image_dirs`)를
    시드로 친다(`ingest._seed_roots`). 중복 검사(`dupcheck.DupIndex`)는 못 읽는 파일을 짝 없음으로 둔다.
  - 프로젝트 목록 파일(`projects_added.yaml`)에 같은 이름이 있으면 갈음한다. 체크포인트 캐시는 `_info_lock` 을 쥔다.
  - 화면: 목록 받기는 `S.listSeq` 로 마지막 것만, 상태·태그·도메인으로 넘기기는 기다린 뒤 지금 이미지가 그대로일 때만, 영상 캡처
    폴링은 그 보기가 보일 때만(`C.shown`)·비우기는 `C.seq` 를 올려 도는 응답을 버린다(`tests/test_js_ui_races.py`).
- **GPT-6.2 Astra 리뷰 (2026-12-01).** (1) `store.ingest_batch(adopt=True)` — 그림을 미라벨 폴더에 **먼저 쓰고** 넣는 도구(`tools/import_aihub_mv`·`_pm`·`import_virat`)용. 그 사이 폴더 스캔(다른 프로세스면 서버의 `ingest_lock` 으로 못 막는다)이 파일을 먼저 등록했으면, 그 행이 스캔이 막 넣은 빈 행(미라벨·박스·영역 없음)일 때만 이 항목으로 채운다(작업 배치는 스캔 것 그대로). 손댄 행이 있으면 `IngestConflict` 로 묶음째 안 쓴다. 항목의 `domain` 도 같은 트랜잭션으로 넣는다 — 따로 `set_domain` 을 부르지 말 것. 미라벨 폴더에 그림을 쓴 뒤 넣는 새 도구도 이렇게. (2) 라벨링 keydown 의 Space·Enter 는 **Tab 으로 온** 단추·링크면 승인하지 않고 그 단추에 맡긴다(`keyForControl` — Enter 는 단추·링크, Space 는 단추 꼴만). 마우스로 눌러 포커스가 남은 단추는 전처럼 승인한다 — 포커스가 마우스로 왔는지는 pointerdown 바로 뒤(500ms)의 focusin 으로 `S.focusByPointer` 에 적는다. 단추를 누른 뒤 `blur()` 하는 관례는 그대로 둘 것(Space 가 그 단추를 다시 누르지 않게).
- **Gemini 리뷰 묶음 10 (2026-12-01).** (1) 그림 자리 검사(`Config.image_file_ok`·`Store._rel_target`)는 **링크를 푼 자리**의 확장자도
  보고, 메타 자리(`META_DIRS`)도 푼 자리로 본다 — 적힌 이름만 보던 때는 미라벨 폴더의 `evil.jpg -> ../../cameras.yaml` 이 통과했고
  `_rel_target` 은 `thumbs/…jpg` 도 받았다. (2) 클래스 이름은 서버가 `classmap.name_problem`(`#` 시작·제어 문자·길이)과 대소문자·빈칸만
  다른 이름(`norm`)을 400 으로 막고, `POST/PUT /api/classes` 는 검사·DB·classes.txt(임시 이름 → 바꿔 끼우기)까지 `class_lock` 하나다.
  `plan_model_change` 는 이름이 빈 모델 클래스를 받지 않고, 쓸 `class_map` 이 `check_class_map` 을 지나는지 problems 로 본다. 화면 `npPlan` 은
  `plan_classes` 의 별칭 검사(빈 이름·대소문자만 다른 키)와 별칭 하나만 남기기까지 같다 — 고치면 둘 다. (3) `ingest_batch` 는
  `BEGIN IMMEDIATE` 로 시작하고, `adopt` 가 채우는 '빈 행' 은 편집 버전 0·도메인 없음·변경 이력·태그 없음까지 본다(사람이 도메인·태그만
  정했거나 박스를 그렸다 지운 행도 손댄 것). (4) 포커스가 마우스로 왔는지(`notePointer`·`noteFocus`)는 Tab·화살표 keydown(`noteFocusKey`)이
  지운다 — 단추를 누른 뒤 500ms 안의 Tab 을 마우스로 쳤다. (5) 예측 비교의 모델 names 는 `classmap.names_dict`(목록 꼴도).
  (6, 같은 날 두 번째 리뷰) adopt 가 아닌 `ingest_batch` 는 이미 있는 행의 **크기만** 맞추고 출처는 그대로 둔다 — 스캔은 아는 경로를 넣지
  않으니 그 길은 가져오기 도구가 스캔보다 먼저 넣은 경합뿐인데, 늦게 끝난 스캔이 출처를 collected 로 덮어 AI Hub 판정에서 빠질 수 있었다.
- **Gemini 리뷰 묶음 11 (2026-12-02 — 합성 데이터 사본 서버에서 브라우저로 본 것).** (1) 사람이 적은 가중치 경로(`projects.weights_path`)는
  그 자리에 없으면 `config.pretrained_path` 처럼 `weights/<이름>` 도 본다 — 설정의 `model.base` 를 이름만 적은 프로젝트에서 '시작 모델 바꾸기'
  가 열자마자 404 였다(`GET /api/model` 은 그렇게 찾아 '있다' 고 했다). 가중치를 '있다' 고 알리는 곳과 여는 곳은 같은 규칙으로. (2) 상단 수치
  (`#counts`)는 한 줄 높이로 막고 넘치는 칸은 통째로 감겨 빠진다 — 검수 끝·미라벨·건너뜀(`.minor`, `order: 1`)이 먼저, 대기·승인·휴지통이
  남는다(그래서 넓은 창에서도 휴지통이 승인 바로 뒤에 온다). 전부는 `title`. 수치를 더하면 핵심인지 `.minor` 인지 정할 것. (3) 위 줄
  (`.stage-head`)은 가운데가 620px 아래면 감긴다(이름 한 줄 · 도구 다음 줄) — 도구 넷 + 예측 비교 + 맞춤이 키 표시 없이도 444px 남짓이다.
  위 줄에 단추를 더하면 1024px 창(가운데 504px)에서 '맞춤' 이 보이는지 볼 것. (4) 클래스 필터 칸(`#cf-panel`)은 Esc 로 닫힌다
  (`classFilterKey` — 캡처 단계, 칸 안 체크박스는 입력이라 onKeydown 이 안 받는다. 포커스는 돌려주지 않고 놓는다 — 필터 칸 관례). 높이는
  열 때 창 아래까지(`fitClassFilter`). (5) 키보드 포커스 링 `:where(…):focus-visible` 은 가볍게 두었다 — 따로 정한 포커스 표시·`outline: none`
  이 이긴다. (6) 예측 비교 꼬리표 자리는 `placeFindLabel`(아래 → 위, 앞 꼬리표와 겹치면 한 줄씩 비킴, 캔버스 안).
- **저장은 한 번에 하나만 돈다**(`S.saving`·`S.rev`). 저장이 실패하면 이미지를 넘기거나 승인하지 않는다(`saveBeforeLeaving`).
  응답을 기다리는 곳(SAM·예측·이미지 로드·변경 내역)은 **요청한 이미지 id 를 붙잡아 두고 바뀌었으면 결과를 버린다** — 새
  비동기 호출을 넣을 때도 그렇게 할 것.
  - **목록을 바꾸는 길도 저장이 먼저다 (2026-11-16)** — `reloadList`(필터·정렬·묶음 크기 칸)·`openIds`·데이터 점검의
    `hcOpenFiltered`. 전에는 목록부터 받고 첫 장을 열 때에야 저장을 봐서, 저장이 거절되면(잘못된 박스 422 —
    11-24 전에는 test 이미지의 가릴 영역 409 도) 목록은 새 조건인데 가운데에는 그 목록에 없는 옛 이미지가 남았다. 못 하면 목록을 그대로 두고 칸을 **목록을 받았을 때의
    조건**(`S.listAt` — `loadImageList` 가 받을 때마다 `listControls()` 로 적는다)으로 되돌린다(`setListControls`). 목록을 다시
    받는 새 길은 `reloadList` 를 거치고, 필터 칸을 새로 만들면 `filterState`·`setFilters` 에 넣을 것(안 넣으면 되돌릴 때 빠진다).
    `tests/test_js_filters.py` 가 이 함수들을 그대로 돌린다.
- 여러 장을 연달아 고친 뒤에는 **박스가 줄어든 저장을 확인할 것**(상단 '변경 기록' 이나 `GET /api/history?shrunk=1`).
- **박스를 바꾸는 길은 전부 `store._replace_boxes` 를 지난다**(변경 이력 `box_history` 에 그 이미지의 박스 목록 전후를 JSON 으로
  남긴다). 새 경로도 그걸 거치게 하고, `_write_lock` 은 **부르는 쪽이** 쥔다(안에서 다시 잡으면 멈춘다).
  - **이력의 목록은 2026-11-11 부터 `hist_lists` 에 한 번만 둔다**(사용자 요청 — 이력 줄이기). `box_history` 의 before·after·
    masks_before·masks_after 는 새 줄이면 `#<hist_lists.id>`, 그 전 줄이면 JSON 글자다 — 쓰는 길은 `_hist_put`, 읽는 길은
    `_hist_bodies` → `_hist_text`(`box_history`·`history_entry`·`revert_batch`). 줄은 저장마다 그대로 남아(되돌릴 수 있는 시점·
    `n_before`/`n_after`·'줄어든 저장' 은 전과 같다) 같은 목록만 함께 쓴다 — 한 줄의 '전' 은 앞 줄의 '후', 영역만 바꾼 저장의
    박스 전후는 같은 목록이다. 이력 JSON 은 `_box_key` 와 같은 자리(좌표 7·conf 6)로 반올림하고(영역도 7자리 — 그 차는
    `masks.SAME` 안이라 되읽은 영역이 원래와 같은 자리다. 자릿수를 줄이면 `SAME` 도 볼 것) 빈칸 없이 쓴다(템플릿
    `mask_templates.rects` 는 반올림하지 않는다). 목록에는 FOREIGN KEY 가 없어 `delete_images` 가 아무 줄도 안 가리키는 목록을
    지운다(`_hist_gc`) — 이미지를 지우는 새 길을 만들면 그것을 거칠 것. **11-11 전 코드는 새 줄을 못 읽는다**(`json.loads('#12')`).
    11-11 실측(DB 사본): 박스 100개 장에 영역을 하나씩 300개까지 더하는 저장 298번이 옛 모양 11.4MB → 1.9MB, 오늘 이력 636줄을
    이 모양으로 바꿨다면 9.85MB → 약 1.85MB. 옛 줄은 바꾸지 않았다(읽기는 그대로 된다).
  - 파일을 바꾼 이미지(`store.replace_file` — VIRAT `--recrop` 은 source predict, `tools/crop_images.py` 는 crop)는 그 전 이력의
    박스가 옛 화면 좌표다. crop 은 서버가 그 전 이력으로 되돌리기를 막지만(`store.crop_entries`), VIRAT 자르기 이력은 가려내지 못한다.
    가릴 영역이 있는 이미지에 `masks=`(새 그림 기준으로 옮긴 영역)를 안 주면 `replace_file` 이 ValueError 를 낸다(아무것도 안 쓴다).
- **가릴 영역 (2026-11-09, `src/autolabel/masks.py`)** — 라벨하기 애매한 물체를 검수 화면 `M` 모드로 덮는 사각형·다각형(다각형은
  11-19 — 아래 '다각형')(무엇을 덮는지는 docs/label-rules.md 한 곳에 적는다 — 기준을 바꾸면 거기와 화면 문구 `index.html`·`app.js` 를 볼 것).
  DB `masks` 표(정규화 xyxy + 다각형 꼭짓점 `poly`, EXIF 회전을 적용한 화면 기준)에만 있고 **원본 그림은 그대로**다. 학습 세트(`trainer.build_dataset`)와
  이미지를 함께 내보내기(`export_yolo`)만 그 자리를 회색 114 로 칠한 JPEG 을 쓰고, 영역들의 합집합이 박스 넓이의 반 이상을 덮는
  박스는 그 라벨 파일에서만 뺀다(DB 박스는 그대로). **test 는 칠하지 않고 '채점에서 빼는 자리' 로 쓴다 (2026-11-24 사용자
  결정 — masks.py 머리말 'test 의 영역')**: 서버는 test 이미지에도 영역을 받고, 학습 세트·내보내기·`tools/test_baseline.py`·
  `build_subset_dataset.py` 는 test 그림을 원본 그대로 두되 반 넘게 덮인 박스는 라벨에서 빼고(`masks.drops` — 분할 무관,
  칠하기만 `masks.paints`) 칠할 자리를 `ignore/<분할>/<이름>.png`(`masks.write_ignore` — 칠할 바로 그 픽셀)로 남긴다. 평가는
  그 자리에 반 넘게 든 예측을 세지 않는다 — `wsl/eval_test.py` 의 `IgnoreValidator`(Ultralytics `update_metrics` 앞에서 예측을
  원본 좌표로 되돌려 거른다)·`drop_ignored` 를 `test_baseline`·`test_tiles` 도 쓴다(한 곳). 뺀 수는 기록의 `ignore`. 전에는
  서버가 test 이미지에 영역을 받지 않았고(409) test 에서는 애매한 물체도 박스로 그리게 했는데, 라벨링이 분할보다 먼저라 학습
  규칙대로 덮은 그림이 나중에 test 로 가면 그 물체가 라벨 없이 채점됐다(사용자 질문에서). **`tools/label_qa.py` 는 11-16 부터
  영역을 본다** — 반 이상 덮인 라벨과 예측을 견주지 않는다(`masks.drops`, 11-24 부터 test 도, 전부 보려면 `--keep-masked`). 그날 실제 DB(사본)로 재니 후보가 162건 →
  81건이 됐고, 모델이 모르는 클래스의 라벨도 견주지 않게 하니(아래 '예측 비교') 53건이 됐다.
  - 저장(PUT boxes)의 `masks` 는 **그 화면에서 영역을 손댄 뒤로만** 싣는다(`S.masksTouched`) — 안 실으면(옛 화면 포함) 서버가
    그대로 둔다. 영역이 바뀐 저장은 박스가 그대로여도 이력에 남고(`box_history.masks_before·masks_after`, 박스만 바뀐 줄은 NULL),
    되돌리기는 그 줄에 영역이 있을 때만 영역도 되돌린다. 되돌리기(Ctrl+Z) 한 칸은 박스와 영역을 함께 쌓는다.
  - 가릴 영역 모드에서는 영역만 고르고 옮긴다(박스는 B). 덮는 몫은 `masks.covered` 와 `app.js` 의 `maskCover` 가 같은 식이다
    (좌표 압축으로 합집합 — 영역마다 제 칸에 표시하고 표시된 칸을 줄·칸 순서로 더한다. 다각형이 걸린 박스는 세로 띠 — 아래
    '다각형') — 고치면 둘 다. 화면은 그릴 때마다
    박스마다 부른다. 11-11 전의 '칸마다 모든 영역 견주기' 는 한 박스에 걸친 영역 수의 세제곱이라 되살리지 말 것.
  - **다각형 (2026-11-19, 사용자 요청 — 대각선 모양을 덮으려면 작은 사각형을 여러 개 그려야 했다. 설계는 사용자와 정했다)**.
    영역은 사각형 `(x1, y1, x2, y2)` 와 다각형 `((x, y), …)`(꼭짓점 3개 이상, 그린 순서) 두 꼴이고 `masks.is_poly`(첫 값이 점인가)
    하나로 가른다. JSON(이력 `hist_lists`·템플릿 `mask_templates.rects`·API)도 같은 꼴 — 사각형 `[x1, y1, x2, y2]`, 다각형
    `[[x, y], …]`(`masks.to_wire`·`as_mask`). **DB 는 `masks.poly` 열(꼭짓점 JSON, 반올림 안 함)이고 x1·y1·x2·y2 에는 바깥
    사각형을 둔다**(`masks.row_values`·`from_row`, store 의 `_MASK_COLS`·`_read_masks`) — `Store` 가 DB 를 열 때 `ALTER TABLE ADD
    COLUMN` 으로 더한다(사용자 결정 — 실제 DB 는 서버를 새 코드로 다시 켤 때). 옛 코드는 바깥 사각형만 읽고, 옛 코드로 그 장의
    영역을 다시 저장하면 다각형이 바깥 사각형으로 바뀐다. **`masks` 를 SQL 로 바로 읽는 새 코드는 poly 도 읽을 것**(label_qa 는
    열이 없는 옛 DB 를 NULL 로 읽는다. `runs/compare_1118_pretrain/make_extra.py` 는 다른 세션의 실험 스크립트라 바꾸지 않았다 —
    다각형이 있는 DB 에 쓰면 다각형을 바깥 사각형으로 칠한다).
    - **덮는 몫**: 다각형이 걸리지 않은 박스는 옛 좌표 압축 그대로(끝자리까지 같다 — `tests/test_masks.py` 가 옛 식을 옮겨 두고
      견준다), 다각형이 하나라도 걸리면 세로 띠(`masks._slab_union` ↔ `app.js maskSlabs`, 연산 순서까지 같다): 띠 경계 = 박스·
      사각형의 x, 꼭짓점 x, 변끼리·변과 가로선(박스·사각형 위아래)이 엇갈리는 x — 그 사이에서는 단면 길이가 직선이라 '가운데
      단면 × 폭' 이 정확한 넓이다. 다각형의 안은 **홀짝 규칙**(칠하기·화면 그림 `fill("evenodd")`·고르기 `inPoly` 가 모두 같다).
      **칠하기는 픽셀 중심이 안이면**(`masks.poly_pixels` — 줄마다 중심 높이에서 켜고 끄기). 사각형 칠하기(`pixel_rect`)는 그대로.
    - **같은 자리**: 다각형끼리는 꼭짓점 수가 같고 순서대로 모든 좌표가 `SAME` 안(`same_rect`·`sameRect` — 이름은 사각형만 있던
      때의 것), 사각형과 다각형은 늘 다르다. 그래서 템플릿 더하기·빼기·이력 되돌리기·묶음 되돌리기가 사각형과 같은 규칙으로 돈다.
      화면은 다각형 꼭짓점을 받은 값 그대로 든다(사각형처럼 {cx, cy, w, h} 로 오가지 않는다 — cx·cy·w·h 는 바깥 사각형으로 따로
      센다, `polyMask`).
    - **한도**: 꼭짓점 100개(`masks.MAX_POINTS`·`app.js MASK_MAX_PTS` — 덮는 몫이 변 수의 제곱으로 는다. 서버는 받을 때 400,
      `clean` 은 이것으로 버리지 않는다), 한 장 500개에 다각형도 하나. 11-19 실측(1920×1080, 박스 101개): 다각형 20개(꼭짓점 10)
      얹어 화면 한 번 그리기 4.4ms·오른쪽 목록 2.6ms, 60개(꼭짓점 20) 30ms·24ms, Python `covered` 101박스 4ms·56ms.
    - **화면 조작(사용자 결정)**: M 모드에서 끌면 사각형, 끌지 않고 누르면 다각형 첫 꼭짓점(빈 곳·이미지 안 — `polyStart`).
      그리는 중인 것은 `S.poly`(이미지 픽셀 꼭짓점)에만 있고 닫을 때 `S.masks` 로 간다(되돌리기 한 칸·자동 저장). 닫기 = 첫 점 누르기·
      마지막 점 한 번 더(4px 안)·Enter, Esc 버리기, Backspace·Del·Ctrl+Z·우클릭 마지막 점 지우기(`polyKey` 가 keydown 의 Ctrl+Z 보다
      먼저 받는다). **그리는 동안 승인하지 않는다** — Space 는 `polyKey`, 승인 버튼은 `setStatus` 가 막는다(덮으려던 자리 없이 학습에
      들어가지 않게). 다른 이미지(`loadImageNow`·`reloadCurrentBoxes`)·다른 모드(`setMode`)로 가면 버린다(`polyCancel`). 고르기는
      다각형 **안쪽**만(`hitMask` — 바깥 사각형의 빈 모서리를 누르면 그 자리에 새 영역을 그릴 수 있게), 고른 다각형은 꼭짓점 네모
      (끌기·우클릭 지우기 `deleteVertex`, 3개는 남김)와 변 가운데 동그라미(끌면 꼭짓점 더하기)를 받는다(`drag.mode` `vertex`).
      옮기기는 처음 꼭짓점(`drag.p0`)에서 옮긴 만큼이다(끝자리 잡음이 쌓이지 않게). 한 줄로 늘어서거나 1px 아래로 줄어드는
      다각형은 만들지도 끌지도 않는다(`polyTooSmall` — 서버 `clean` 보다 넉넉하게: 화면에 남은 것이 저장에서 조용히 빠지지 않게).
    - **그리는 중의 W·A·S·D 화면 이동 (2026-11-20, 사용자 요청 — 크게 확대해 넓은 자리를 덮을 때 마우스는 꼭짓점에 두고 화면만
      옮기려고)**: `onKeydown`(라벨링 keydown — 이 일로 이름을 붙였다)이 `polyKey` 보다 먼저 `panKeyDown` 에 묻는다. 누르고 있는
      동안 `requestAnimationFrame`(`panFrame`)이 그쪽으로 옮긴다 — 1초에 캔버스 짧은 변 × `PAN_SPEED`(1.0), Shift 면 × `PAN_FAST`(2.5),
      대각선도 같은 빠르기, 한 프레임 0.1초까지. 이미지 가장자리가 화면 가운데를 넘어가게는 옮기지 않는다(`panBy`·`panClamp` —
      이미 넘어가 있으면 더 멀어지지만 않게). 끄는 화면 끌기(가운데 버튼·Ctrl)와 겹치면 `drag.ox/oy` 도 같이 옮기고, 커서까지의 점선은
      `S.poly.sp`(커서의 화면 자리 — mousemove 가 둔다)로 다시 센다. 키는 자리(`e.code`, 없으면 글자·자모 `PAN_KEY`)로 보고
      Ctrl·Alt·Cmd 와 함께면 받지 않는다. **그리는 동안 누르기 시작한 키는 뗄 때까지 `PAN.keys` 에 남아 그 반복 입력을 받아
      버린다** — 누른 채 다각형을 닫아도 W(도메인)·A(예측 받기)·D(화면 끌기 모드)로 새지 않게(닫은 뒤에는 움직이지 않는다).
      그리는 중이 아니면 W·A·S·D 는 원래 뜻이다. ↑·↓ 의 '입력이 올 때만 움직인다'(아래)와 달리 누르고 있음을 기억하므로,
      keyup(`panKeyUp`)과 창 blur(`panStop`) 둘 다 놓는다 — keyup·blur 처리기를 고치면 이 둘을 지킬 것. 그래도 keyup 을 놓치면
      (네이티브 대화상자 등) 이미지 가장자리에서 서고, 그 키를 한 번 눌렀다 떼면 풀린다. `tests/test_js_pan.py`(`pan_harness.js`).
      11-20 에 사본 서버로 확인: 캔버스 280px 에서 D 0.6초 → 170px(예상 171), Shift+A 434px(437), 가장자리에서 정확히 섬,
      blur 뒤 0px — 이 창이 화면에 안 보이면 requestAnimationFrame 이 초당 1번쯤으로 줄어 그때는 16ms 타이머로 갈음해 쟀다.
      **가릴 영역 사각형을 끄는 동안도 같다 (2026-11-29 사용자 요청 '사각형 모드에서도 wasd로')** — '그리는 중' 은
      `panDrawing`(다각형 `S.poly` 또는 `rectDrawing`: `drag.mode === "new"` + `drag.mask` + 지금 이미지) 하나로 본다. 끄는 모서리
      (`drag.cur`)는 `panBy` 가 커서의 화면 자리(`drag.sp` — mousemove 가 둔다, 누르고 안 움직였으면 `sx·sy`)로 다시 센다(자르지
      않는다 — mouseup 이 자른다). 그래서 사각형 미리 보기는 mousemove 가 아니라 **`draw()` 안의 `drawRectDraft`** 가 그린다(화면만
      옮겨도 다시 그려야 해서 — 전에는 draw() 가 지웠다). Q·E·T 막기는 `drawKeyBlocked`(polyKey 와 함께 쓴다 — 알림 앞머리만 다르다).
      **새 박스(B)·SAM 범위(C)를 끄는 동안은 넣지 않았다**(요청 밖 — 넣으려면 `rectDrawing` 의 `drag.mask` 조건).
      **끄는 동안의 Space·Enter·↑·↓·Esc 는 `rectKey` (2026-11-29, Gemini 리뷰 묶음 9)** — 다각형(`polyKey`)처럼 승인·넘기기는 알림만
      내고 막으며(전에는 끄던 영역이 빠진 채 승인되고 다음 장으로 갔다), Esc 는 끄던 사각형을 버린다(`drag = null` — 전에는 고른 박스만
      놓았다). `setStatus` 도 `rectDrawing()` 이면 승인하지 않는다. 승인 단추는 그리는 동안(다각형·사각형) 흐리다(`body.drawing`). 같은 날 사본
      서버(캔버스 504×630, 합성 그림)로: D 약 0.65초 → 329px, 모서리 x 1041 → 1593, 모드·도메인 그대로, 화면(847px)보다 넓은
      888px 사각형이 저장됨, 끄는 중 Q 는 알림만 — 창이 숨어 있어 rAF 는 16ms 타이머로 갈음했고 입력은 DOM 이벤트로 보냈다.
      **그리는 동안 Q·E(도메인)·T(태그) 키는 `polyKey` 가 막는다**(같은 날 사용자 결정 — 정하고 다음 장으로 가 다각형을 버리는데
      W·A·S·D 바로 옆이라). 글자는 keydown 의 switch 와 같은 자모·쌍자음까지, 알림은 누른 첫 입력에만. **키만 막는다** — 도메인·태그
      버튼(`setDomain`·`tagAndNext`)은 그대로(승인은 `setStatus` 가 버튼까지 막는 것과 다르다). B·C(모드 바꾸기 — 다각형을 버림)는
      11-19 설계 그대로 두었다.
    - **옛 서버와 섞일 때**: 서버를 다시 켜기 전에 페이지만 새로 고치면 새 app.js 가 옛 서버에 붙는다 — `/api/images/{id}` 의
      `mask_poly` 가 참일 때만(`S.maskPoly`) 다각형을 시작하고 다각형 템플릿을 적용한다(옛 서버는 pts 를 몰라 422, 사각형 칸만
      받으면 바깥 사각형으로 저장한다). 11-19 에 옛 코드 서버 + 새 화면으로 사각형 저장·다각형 거절을 확인했다. 거꾸로(옛 화면 + 새
      서버)는 다각형을 숫자가 아닌 값으로 받아 그 영역을 손대 저장하면 422 로 막힌다(조용히 바뀌지 않는다) — 새로 고칠 것.
    - 시험: `tests/test_masks.py`(덮는 몫·칠하기·자르기·같은 자리), `test_js_parity.py`(화면과 끝자리까지), `test_store.py`(정확한
      저장·옛 DB 의 열 더하기·템플릿·되돌리기), `test_server.py`(API·검사·test 이미지도 받기), `test_health_dataset.py`(진짜 학습 세트·내보내기의
      칠한 픽셀과 라벨 수·test 의 ignore 그림), `test_label_qa.py`, `test_ignore_regions.py`(채점에서 뺄 자리 — 쓰는 곳·찾는 곳·검증기). 도구: `tools/crop_images.py` 는 다각형을 남길 영역으로 잘라(`masks.clip_poly`) 옮기고,
      `tools/mask_images.py` 는 사각형만 넣되 있던 다각형을 지키고 대조 그림에 칠한다.
  - **한 장 한도는 500개**(`masks.MAX_MASKS`·`app.js` 의 `MASK_MAX` — 같은 값, 11-11 에 50 → 500, 사용자 요청: 애매한 물체를
    하나씩 촘촘히 덮으려고). 실수로 수천 개가 들어오는 것만 막는다. 11-11 실측(2560×1440, 박스 95개 + 영역 500개): 화면 한 번
    그리기 2.4ms·오른쪽 목록 다시 그리기 5ms·저장 21ms·학습 세트 한 장 0.1초.
  - **가릴 영역 템플릿 (2026-11-10, 사용자 요청)** — 이름 붙인 영역 묶음(DB `mask_templates`, 정규화 xyxy JSON + 만든 그림의 화면
    크기). 적용하면 이미지의 `masks` 로 **복사**된다(템플릿을 고치거나 지워도 적용한 이미지는 그대로). 한 장 적용은 화면이
    `S.masks` 에 더하고 평소 저장(PUT boxes, `S.masksTouched`)으로 간다 — 되돌리기·이력이 그대로 먹는다. 여러 장은 이미지 보기의
    `/api/bulk/mask-template`(add·remove) → `store.apply_mask_template`: 이미지마다 `_replace_boxes(source='bulk', batch=…, masks=…)`
    라 일괄 수정 묶음으로 되돌린다. `revert_batch` 는 `masks_after` 가 있고 박스 전후가 같은 줄(영역만 바꾼 줄)은 **박스를 견주지
    않고 지금 박스를 그대로 둔 채** 영역만 되돌린다(지금 영역이 적용 직후와 같을 때만) — 템플릿을 넣은 뒤 박스를 검수한 장도
    되돌려야 해서다. test 이미지에도 더하고 되돌린다(11-24 — 그 전에는 server 의 `mask_block` 이 넘긴 `blocked=`·`mask_blocked=`
    로 test 를 건너뛰었다. 그 둘은 뺐다).
    같은 자리 판정은 `masks.same_rect` — 네 좌표의 차가 모두 `SAME`(7.5e-8) 이하(다각형은 꼭짓점마다 — 아래 '다각형')(2026-11-12 에 소수 7자리 반올림 키
    `mask_key` 에서 바꿨다: 픽셀에 딱 맞춘 2560·1280 폭 좌표가 반올림 경계에 걸려 화면을 한 번 오가면 다른 자리가 됐다 — 이유·
    수치는 masks.py 의 `SAME`). 더하기는 같은 자리를 건너뛰고(`masks.merge`), 빼기는 같은 자리만 뺀다(`masks.subtract`), 영역이
    '바뀌었나' 는 `same_rects`. 화면의 `sameRect`·`MASK_SAME` 이 같은 식이다 — 고치면 둘 다. 더하기는 화면 비율이 1% 넘게 다른 그림·한도(500개) 넘김을
    건너뛴다. **비율은 장마다 파일을 열어 EXIF 회전을 적용한 화면 크기로 본다**(`_display_ratio`, 11-16 — 전에는 DB 의 원시 비율이
    맞으면 파일을 안 열어서, 16:9 로 찍어 90도 돌려 보는 사진에 영역이 엉뚱한 자리로 들어갔다. 파일을 못 열면 DB 크기로 보고
    그것도 어긋나면 unreadable. 사본 서버 실측: 141장 더하기 0.86초). 화면은 적용 직전에 목록을 다시 받는다(`freshMaskTemplate`).
  - `_replace_boxes` 는 **박스가 그대로면(같은 `_box_key` 목록) boxes 행을 지우고 다시 넣지 않는다**(2026-11-10) — 영역만 바꾸는
    저장·템플릿 적용에서 박스 행 id 가 그대로 남는다. 이력은 전과 같이 남긴다.
- DB 자동 백업(`store.backup_daily`)은 서버를 켤 때와, 켜 둔 채 날이 바뀐 뒤 **첫 변경 요청**(GET·HEAD·OPTIONS 밖) 앞에서
  `<DB 폴더>/backups/` 에 뜬다(`server._DailyBackup`·`_BackupOnWrite`, 2026-11-21 — 전에는 켤 때만이라 자정을 넘겨 켜 둔 서버는
  다시 켤 때까지 사본이 없었다). 그날 것이 있으면 건너뛰어 하루 최대 한 번, 최근 `backup.keep`(14)개 — 그 이름 꼴의 파일만 지운다.
  **사본은 임시 이름(`….db.tmp`)에 뜨고 다 뜬 뒤에야 바꿔 끼운다**(`store.copy_db`, 11-23 Gemini 리뷰 — 뜨다 실패하면 아무
  파일도 남기지 않는다: 전에는 사본 이름에 바로 떠서, 디스크가 차 덜 뜬 파일이 '그날 것' 으로 쳐져 그날은 다시 뜨지 않았고
  keep 도 한 칸 차지했다. 카메라 키 바꾸기 전의 `backup_to` 도 같은 함수다). **뜨는 동안 들어온 변경 요청은 끝날 때까지
  기다린다** — `_DailyBackup.day` 는 사본을 뜬(또는 실패한) **뒤에** 바꾼다(같은 날 리뷰: 먼저 바꾸면 그 요청이 `due()` 에서
  '오늘 것은 끝났다' 를 보고 지나가, 날이 바뀐 뒤의 변경이 그날 사본에 섞일 수 있었다). DB 를 뜨는 새 길은 `copy_db` 로.
  **시험 서버는 `backup.keep: 0` 으로 끌 것.**
- 같은 자리 일괄 수정(`store.same_place` → `set_class_bulk`)은 적용 때 다시 찾아 미리 본 수와 다르면 409, 묶음째 되돌리기는 그
  뒤 손대지 않은 이미지만 되돌린다. 묶음(grp)이 정해지기 전의 새 이미지는 쓸 수 없다. '변경 기록' 의 묶음 목록
  (`store.batches(limit)`)은 **일괄 수정(source bulk)을 `limit` 건** 싣고 그보다 새로운 다른 줄(되돌리기 revert)은 전부 싣는다
  (11-16 — 전에는 둘을 함께 30줄로 잘라, 되돌린 묶음이 많을수록 일괄 수정이 덜 보였다). 화면은 revert 줄로 `되돌림` 을 표시한다.
- **예측 비교(P)** 는 운영 가중치로 한 장 추론만 하고 DB 에 쓰지 않는다(비교는 브라우저 `computeFindings`, 규칙은
  `tools/label_qa.py` 의 `analyze_image` 와 같고 예측 하한만 다르다 — label_qa 0.10, P 는 `predict.conf` 0.25. **고치면 둘 다**).
  모델이 모르는 클래스(지금 운영 8클래스 모델의 responder·cone)의 라벨은 비교하지 않는다 — 어느 클래스 예측과도 짝이 되고
  `class`·`unseen` 으로 내지 않는다. label_qa 는 11-16 까지 이 규칙이 빠져 있었다(모델이 아는 클래스를 `meta.json` 의
  `model_classes` 로 남기고 `--reuse` 가 읽는다). 가릴 영역이 반 넘게 덮은 자리도 둘 다 견주지 않는다. 올릴 때 빈 이미지로 예열하는데, **자동 라벨링(`AutoLabeler`)은 예열하지 않는다** — 첫 추론이 CUDA
  초기화로 길어지면 NMS 시간 제한에 걸려 검출이 'NMS time limit exceeded' 경고만 남기고 잘릴 수 있다(한 번 봤고 조건은 모른다).
- **타일 추론(2026-11-10, `tiling.py`)** 은 자동 라벨링의 선택지다(`AutoLabeler.run(tiles=True)` ← `PredictIn.tiles` ← 메뉴
  '자동 라벨링 (타일)', CLI `label --tiles`, 설정 `predict.tiles`). **`tools/test_tiles.py` 와 같은 함수를 쓴다** — 고치면 측정도
  바뀐다. 운영 조합은 `tiling.detect`(측정 변형 `g2+full:big` + `--cross-iou`): 성분마다 RAW_*(0.001·0.7·300)로 원검출을 받아
  잘린 조각 박스를 버리고 `merge_cross` 로 합친 **뒤에** predict.conf·max_det 로 거른다 — 그래서 조각을 안 쓰는 작은 이미지도
  보통 모드와 아주 조금 다를 수 있다. 그림은 `ultralytics.utils.patches.imread`(Ultralytics 가 경로로 읽을 때와 같은 함수)로 읽고,
  타일 모드만 빈 이미지로 예열한다. 타일로 라벨링한 이미지는 `model_version` 끝에 `+tiles<grid>`. 예측 비교(P)는 통째 그대로다.
  **입력 크기는 통째·타일 모드의 통째 성분 모두 `predict.imgsz`(2026-12-02 부터 1280 — 사용자 결정), 조각 하나는
  `predict.tiles.imgsz`(1280)다**(`tiling.tile_imgsz` — 안 적으면 predict.imgsz. 결과는 `PredictReport.imgsz`·`tiles["tile_imgsz"]`).
  **12-02 부터 조각 박스는 작은 것만 받는다(사용자 결정 '문턱 32' — `predict.tiles.small_px`, `detect(small_px=)`)**: 긴 변을
  통째 입력 크기로 줄였을 때 32px 미만인 조각 박스만 merge_cross 에 넣는다 — 옛 타일 모드는 통째 1280 보다 찾음이 같고 헛 박스만
  2.3배였다(docs/experiments.md '통째 1280 + 작은 박스만 타일'). `small_px: 0` 이면 옛 합치기, `model_version` 은 `+tiles2s32`.
  **같은 날 조각이 낸 박스를 저장 전에 원본 해상도로 확대해 다시 본다(사용자 결정 '조각 박스만 확인' — `tiling.zoom_conf`·
  `detect(verify_px=, verify_conf=, stats=)`, 설정 `predict.tiles.verify_px` 64 · `verify_conf` 0.25)**: 큰 사진(5760px)의 2×2 조각은
  1280 입력으로 2.5배 줄어 노이즈·얼룩이 먼 사람으로 나왔다. 문턱을 지나고 잘리지 않은 conf 이상의 조각 박스마다 둘레를 원본에서
  잘라(`zoom_crop` — 박스 긴 변이 640 입력의 64px) 같은 자리(IoU 0.3, 클래스 무관)의 최고 신뢰도가 0.25 미만이면 버린다. **통째가 낸
  박스에는 걸지 않는다**(1280 으로 학습한 모델에서 통째의 진짜 작은 박스를 35개 버렸다 — 넓히자고 권하지 말 것). 남은 박스의 좌표·
  신뢰도·클래스는 조각이 낸 그대로다(확인 값으로 바꾸지 않는다). 본 수·뺀 수는 `PredictReport.tile_checked`·`tile_rejected`(요약
  '확대 확인' 줄), `model_version` 은 `+tiles2s32v64`. 크기 64·문턱 0.25 는 두 모델(640·1280 학습)·두 세트에서 고른 값이다 —
  128px 은 1280 학습 모델에서 진짜를 많이 버린다. **`detect` 에 설정을 `**` 로 넘기는 측정 스크립트는 새 키를 받으면 뜻이 바뀐다** —
  옛 측정(`runs/tile_size_1202/tile_size_eval.py`·`photos_eval.py`·`runs/compare_1118_pretrain/tile_eval.py`)은 `verify_px: 0` 으로
  묶어 두었다. 제품과 측정이 같은 박스를 내는지는 `runs/tile_size_1202/photos_variants.py --check`.
  **차량 클래스끼리는 클래스가 달라도 `class_iou`(0.6) 이상 겹치면 신뢰도 높은 쪽만 남긴다 (11-17 사용자 요청,
  `merge_cross(group=, iou_class=)`·`tiling.VEHICLES`)** — 클래스별 NMS 라 통째 car·타일 truck 인 같은 차가 둘 다 남았다(실측은
  docs/experiments.md '타일 추론'). 사람·자전거·오토바이·킥보드·라바콘은 묶지 않는다(탄 사람과 탈것은 실제로 겹친다) — 차량
  클래스를 더하면 `VEHICLES` 에 넣을 것. `class_iou: 0` 이면 끈다. `tests/test_tiling.py`.
  **보통(통째) 자동 라벨링도 11-20 부터 같은 차량 규칙으로 정리한다**(사용자 결정 — 새 풀 프레임 평가 175장에서 통째도 같은 차에
  car·responder 처럼 클래스만 다른 박스를 겹쳐 냈다: 운영 가중치 중복 42 → 10, 찾음·클래스까지 그대로, docs/experiments.md
  '타일 모드로 중복이 얼마나 주는지'). 설정은 `predict.class_iou`(0.6, 없으면 `tiling.PLAIN_CLASS_IOU`, 0 이면 끔 —
  `tiling.plain_class_iou`), 함수는 `tiling.cross_class_keep`: **같은 클래스 NMS 는 하지 않고**(모델이 낸 그대로) 클래스를 넘는
  차량 겹침만 merge_cross 와 같은 순서로 지운다(무작위 400벌로 견주는 테스트가 있다). `AutoLabeler.run` 의 통째 경로가 xyxy(픽셀)로
  표를 받아 xywhn 행을 거르고, 뺀 수는 `PredictReport.merged`(요약 줄 '겹친 차량 박스 N개'). 타일 모드는 그대로 detect 안에서
  `predict.tiles.class_iou` 로 하고 그 수는 세지 않는다. **두 모드 모두 묶음에는 프로젝트 클래스로 옮겨지는 차량 클래스만
  넣는다**(11-25, Gemini 리뷰 묶음 6 — 타일 쪽은 `detect(names=)` 에 옮겨지는 이름만 넘긴다. 전에는 타일만 모델의 차량
  클래스를 전부 묶어, 저장 때 버려질 박스가 같은 자리의 남을 박스를 먼저 지울 수 있었다). **예측 비교(P)·label_qa 는 걸지 않는다**(모델이 낸 그대로 견준다 —
  P 의 `LiveDetector` 머리말). `model_version` 에는 표시를 붙이지 않았다(11-20 이후 통째로 라벨링한 이미지는 정리된 것).
  `tests/test_predictor.py`(가짜 모델로 저장까지). 그날 DB 사본(승인 175장, 운영 가중치)으로 끝까지 돌려 보니 끈 쪽 1,743개 중
  52개만 빠졌고 그 수가 `merged` 와 같았으며, 클래스가 다른 차량 박스 쌍(IoU ≥ 0.6)이 55 → 0(`runs/compare_1118_pretrain/plain_merge_check.py`).
- **영상 캡처 탭 (2026-11-10, 사용자 요청 — `capture.py`·`web/capture.js`, 사용법은 README '영상 캡처')** — 라벨링·이미지 보기와
  같은 페이지의 세 번째 보기(`setView('capture')`·`body.view-capture`). 영상을 올려(`POST /api/capture/upload` — multipart 가
  아니라 **본문 그대로** `request.stream()` 을 8MB 씩 쓴다, `size` 와 다르면·끊기면(ClientDisconnect) 지운다. 알려 준 `size` 보다 많이 오면 끝까지 받지 않고 그 자리에서 멈춘다 — 11-25, 크기를 안 알려 준 올리기는 디스크의 남은 공간이 `MIN_FREE` 아래로 내려가면) 서버가 OpenCV 로
  뽑고, 고른 것만 `unlabeled/<카메라>/<날짜>/` 로 옮겨 스캔한다.
  - 세션 = `<DB 폴더>/capture/<YYYYMMDD_HHMMSS_hex4>/`(`video.<확장자>` 사본·`frames/`·`thumbs/`·`session.json`). 넣거나 닫으면
    폴더째 지운다. 서버를 켤 때 `session.json` 이 없거나 '올리는 중' 이던 세션 폴더는 지우고(그 이름 꼴만), 뽑던·넣던 것은 '멈춤'.
    세션 id 는 `SID_RE` 로만 받는다(경로 탈출 막기) — 파일은 세션·번호로만 서빙한다(`_capture_file`).
  - **작업 큐(`jobs`)를 쓰지 않는다** — 학습 중에도 캡처하려고. 뽑기는 프로젝트에 한 번에 하나(`_extract_lock`, 나머지는 queued),
    넣기는 하나씩(`_commit_lock`). **넣기의 `ingest` 는 `server.ingest_lock` 을 쥔다**(`job_scan` 도 같은 잠금) — 스캔을 부르는
    새 길을 만들면 같은 잠금을 쥘 것. 정리·휴지통 비우기가 돌면 넣지 않는다(`_capture_blocker`, 409). 넣는 동안 세션은
    `committing` 이라 다시 뽑기·닫기가 프레임을 지우지 못한다. **`committing` 은 `session.json` 에도 남긴다(11-16)** — 옮기는
    도중 서버가 죽으면 다시 켤 때 `_load` 가 그 상태를 보고 '넣는 도중 서버가 꺼졌습니다' 를 붙인다(전에는 메모리에서만 바꿔 그
    안내가 한 번도 안 나왔다). 같은 영상에서 다시 넣으면 남은 프레임만 옮기고(옮긴 것은 같은 이름이라 `exists`) 자동 카메라도
    지문으로 다시 찾는다 — 사본에서 넣기를 3장 옮긴 뒤 `os._exit` 로 죽여 보고 화면에서 확인했다(다시 넣기: 옮김 5·있음 3·
    스캔 8장). `tests/test_capture_commit.py`.
    **다시 넣기는 옮겨만 둔 프레임도 등록한다 (11-25, Gemini 리뷰 묶음 6).** 같은 이름이 이미 있던 자리 가운데 DB 에 없는
    것(`_unregistered` — 결과의 `stranded`)이 있으면 옮긴 것이 없어도 스캔하고, `registered` 는 이 영상의 배치에 실제로 든
    장수(`work.main.n` — upload.py 와 같다)다. 전에는 `if moved:` 라서 고른 프레임을 전부 옮긴 직후에 꺼진 넣기를 다시 하면
    스캔 없이 세션만 지웠고(프레임이 등록·배치 없이 폴더에 남았다), 일부만 옮긴 때는 앞의 프레임을 '폴더에 있던 다른 새
    이미지' 로 셌다. 이미 등록된 같은 이름뿐이면(같은 영상을 두 번 넣음) 전처럼 스캔하지 않는다. 자동 카메라 등록을
    되돌리는 조건은 `not moved and not had` 다 — **`mine` 으로 보면 안 된다**(없는 번호의 자리도 담아 비는 일이 없다).
    화면은 `stranded` 를 '앞선 넣기가 옮겨만 두고 등록하지 못한 프레임' 으로 적고 그때는 '넣은 것이 없습니다' 라고 하지
    않는다(`capShowResult`). `tests/test_workbatch.py`(서버째 — 전부·일부 옮긴 뒤 꺼진 넣기, 이미 등록된 이름)·
    `tests/test_js_capture.py`. 화면 쪽 `capReset` 은 타이머뿐 아니라 들어 둔 시작 시각(`C.startPending`)도
    버린다 — 안 버리면 넣거나 닫은 뒤 다른 보기로 갈 때 없어진 세션에 PUT 을 보냈다(`tests/test_js_capture.py`).
  - 뽑는 방식·이름은 `tools/extract_frames.py` 와 **바이트까지 같다**(11-10 에 10장 대조) — `frame_name`·`parse_start`·`small_gray`·
    `changed_pct` 를 capture.py 한 곳에 두고 extract_frames·import_roadplus 가 가져간다. 이름의 시각을 scan 이 `captured_at` 으로
    읽으니(provenance `_COMPACT`) 꼴을 바꾸면 둘 다 본다. 넣을 때 같은 이름이 있으면 덮지 않는다(`_rename` — Windows rename +
    다른 드라이브면 `xb` 복사). 시작 시각은 이름(`_from_name`) → 사람이 적은 값. 수정 시각 − 길이(`start_mtime`)는 제안만 한다.
  - **시작 시각을 비우면(11-10 사용자 요청) 시각 없는 이름** `notime_name` = `<카메라>_v<지문 8자>_t00h01m05s500.jpg`(폴더 `v<지문>/`,
    영상 안 시각) — `captured_at` 은 NULL. **숫자 묶음 사이마다 글자를 둔 것은 scan 이 시각으로 읽지 않게 하려는 것**이다
    (provenance `_COMPACT`·`_DASHED` — 지문이 '20251231' 같은 숫자뿐이어도, 카메라 키에 날짜가 있어도 안 걸린다. 꼴을 바꾸면
    `_from_name` 이 None 인지 다시 볼 것). 지문은 올릴 때 센 영상 내용 sha1(`video.sha1`, 화면에는 `video.tag`) — 같은 영상이면 같은
    이름이라 다시 넣어도 건너뛴다. 이 기능 전에 올린 세션은 넣을 때 센다(`video_tag`). 화면의 미리 보기 `capNoTimeName` 이 같은 식
    이다(반올림은 반을 올림 — 고치면 둘 다).
  - **카메라를 고르지 않으면 영상마다 자동 카메라(11-11 사용자 요청, `_auto_camera`).** 넣기의 `camera` 가 비면(없음·`""`) 이
    영상(지문)을 전에 자동 등록한 카메라 — **note 에 `영상 지문 <8자>`** 가 있는 키(`find_auto_camera`, 키를 바꿔도 note 가 따라간다)
    — 에 넣고, 없으면 다음 번호 `vid-NN`(`next_auto_key` — 등록·`camera_fields`·DB 가 쓰는 키(`used_cameras`)·카메라 폴더 이름을
    건너뛴다)을 `add_camera` 로 등록한다: kind cctv, place `모름 — 영상 <이름>`, 해상도, note `auto_note`. 결과의 `auto` 는
    new·reused·dropped(옮긴 프레임이 없으면 만든 등록을 `remove_cameras` 로 되돌린다). **카메라를 아예 비우지 않는 것은 분할이
    카메라째라서다** — 출처 없이 넣으면 한 영상의 프레임이 train·test 로 갈릴 수 있다. 화면 `capAutoCamera` 가 같은 식으로 미리
    보인다(목록 `fields.note` 로 — DB·폴더 번호는 몰라 드물게 다를 수 있고, 결과가 실제 키를 알린다).
  - 프레임 항목 `{i, t, c, s, k}` — `c` 는 앞 장과 바뀐 픽셀 %, `s` 는 **JPEG 바이트까지 같은** 앞 프레임(멈춘 화면 — 처음부터
    `k=false`). 화면이 남기는 빼기 목록은 `PUT …/state {drop, upto}` — `upto` 밖(화면이 아직 못 받은 뒤쪽)은 건드리지 않는다.
  - **`tools/auto_capture.py`(11-12)가 이 API 를 그대로 부른다** — `POST capture/upload?name&size&mtime`(본문 그대로)·
    `POST capture/<세션>/extract {every}`·`GET capture/<세션>?since=`·`PUT capture/<세션>/state {drop, upto, camera, start}`·
    `POST capture/<세션>/commit {camera, start, keep}`·`DELETE capture/<세션>`, 그리고 `GET capture`(limits·cameras)·`GET state`
    (classes·class_boxes·job)·`POST jobs/predict`. 꼴을 바꾸면 그 도구도 고칠 것. 세션 프레임·썸네일은 서버와 같은 PC 면
    `<DB 폴더>/capture/<세션>/` 에서 바로 읽는다(없으면 `frame/<i>` 로 받는다).
  - 화면은 뽑는 동안 0.7초마다 `?since=` 로 새 프레임만 받고, `run`(다시 뽑을 때마다 +1)이 바뀌면 처음부터 받는다. 썸네일·원본
    주소에 `?r=<run>` 을 붙여 서버가 1시간 캐시를 허락한다. 폴링 응답의 카메라·시작 시각은 받지 않는다(고치는 중인 값을 덮지 않게).
  - **새 카메라 등록(`＋ 새로` → `POST /api/cameras` → `provenance.add_camera`, 11-10 사용자 요청).** `cameras.yaml` 은 사람이
    손으로 쓰는 파일이라(묶음 설명 주석·`crop`·순서) **다시 쓰지 않고 `cameras:` 묶음 끝에 글자로 덧붙인다**(들여쓰기·줄끝·BOM 은
    파일을 따른다 — `read_text` 는 CRLF 를 LF 로 바꿔 읽으니 바이트로 읽는다). 쓰기 전에 덧붙인 글을 다시 읽어 '기존 카메라는
    속성까지 그대로·새 키 하나만 늘었다' 가 아니면 아무것도 쓰지 않고, 쓰기 전 파일을 `<DB 폴더>/backups/cameras_<시각>.yaml` 에
    남긴 뒤 한 번에 바꿔 끼운다(DB 하루 사본 정리는 `labeling_*.db` 꼴만 지워 이 파일은 남는다). 이미 깨진 등록 파일·`cameras: {}`
    한 줄 꼴이면 손대지 않는다(400). 값 규칙은 `load_cameras` 와 같고, 기본 시간대(+09:00)는 적지 않으며 `split` 은 비어도 적는다.
    시간대는 `normalize_tz` 가 `+09:00` 꼴로 바꿔 적는다(11-10 — KST·JST·UTC·GMT·Z·`UTC+9`·`+9`·Asia/Seoul. `parse_tz` 도 같은
    표를 써서 손으로 쓴 `tz: KST` 도 읽힌다. CST·IST·BST·AST 는 뜻이 여럿, EST·PST 는 여름에 바뀌어 이유와 함께 거절한다 — 약어를
    더할 때는 뜻이 하나뿐인지 볼 것. 화면 목록의 `tz` 는 `tz_text`).
    장소는 서버 로그에 찍지 않는다.
    **새로 쓰는 키의 꼴은 `provenance.key_problem` 한 곳 (2026-11-29)** — 등록(`add_camera`)·키 바꾸기(`edit_camera` 의 new_key)·
    이미지 넣기의 새 카메라가 함께 쓴다: `_KEY` 꼴(fullmatch) + **`ah-` 로 시작하면 `AIHUB_KEY`(`^ah-(\d{4,})$` —
    `tools/import_aihub_pm.py` 의 `KEY_RE` 와 같다, `tests/test_provenance.py` 가 견준다)**. `ah-101` 같은 키는 그 도구의 겹침 점검·
    '이미 넣은 그림'·train 고정에서 빠지므로(도구는 알리기만 했다) 새로는 받지 않는다 — 이미 등록된 그런 키는 그대로 읽히고
    바른 꼴로 바꿀 수 있다(`load_cameras` 는 이 규칙을 안 본다). 화면은 app.js 의 `camKeyProblem`·`camNewSeries`(영상 캡처의
    `capCamHint`·`capCamSave`·`capCamEditSave` 와 작업 배치의 새 카메라가 함께 — 11-29 전에는 capture.js 의 `CAP_KEY_RE` 였다)가
    같은 규칙이다(`tests/test_js_work.py` 가 키 스무 개로 서버와 견준다 — **고치면 둘 다**). 밖으로 보내지 않는 규칙
    (`label_qa_claude.local_only`)은 여전히 `ah-` 로 시작하는 키를 전부 막는다(더 넓게).
  - **카메라 고치기(`고치기…` → `PUT /api/cameras/{key}` → `provenance.edit_camera`, 11-10 사용자 요청).** 보낸 칸만 보고 지금 값과
    **뜻이 같은 칸은 건드리지 않는다**(`_same_value` — mount 없음 = unknown, tz 는 `normalize_tz` 로 견줌, 빈 값 = 없음). 바뀐 칸의 줄만
    고친다: 한 줄 값은 그 줄을 바꾸고(줄 끝 주석은 `_line_comment` — 떼어도 같게 읽히는 첫 ' #'), 없던 칸은 `_FIELD_ORDER` 자리에 넣고,
    비운 칸은 줄을 뺀다(split 은 `split:`). 키는 키 줄의 이름만 바꾼다. 다시 읽어 그 카메라만 기대대로(`merged`) 바뀌었을 때만 쓴다 —
    flow 한 줄 항목처럼 못 고치는 모양은 400(손으로). `dry_run` 은 확인까지만 한다. **server 가 막는 것(409)**: 분할이 정해진
    이미지(`store.camera_image_stats` 의 assigned)가 있는 카메라의 고정 분할(split.py 는 정한 분할을 안 옮겨 두 분할로 갈린다)
    (11-24 전에는 가릴 영역이 있는 이미지가 있는 카메라의 test 고정도 막았다). **시간대를 바꾸면** 그 카메라 이미지의 `captured_at` 을 `capture_time` 으로 다시
    센다(`store.set_captured_at` — updated_at 은 그대로, 다시 셀 수 없으면 그대로). 지우기와 같은 두 잠금을 같은 순서로 쥔다.
    키를 바꾸면 캡처 세션도 새 키로(`rename_camera`). 화면 목록의 `fields`(`camera_fields`)가 고치기 칸을 채운다.
  - **여러 카메라의 고정 분할만 한 번에 (11-23, `provenance.set_splits` — AI Hub 카메라 백 대를 train 으로 고정하려고).**
    `edit_camera` 를 카메라마다 부르면 쓰기 전 사본이 카메라 수만큼 생기고 도중에 멈추면 반만 고친 파일이 남는다 — 이 함수는
    같은 줄 고치기(`_edit_camera_text`)로 전부 고친 뒤 다시 읽어 '그 카메라들의 split 만 바뀌고 나머지는 속성·순서까지 그대로'
    일 때만 사본 하나를 남기고 한 번에 바꿔 끼운다(하나씩 고친 것과 바이트까지 같다 — `tests/test_provenance.py`). 없는 키·못
    고치는 한 줄 꼴 항목이 하나라도 있으면 아무것도 안 쓴다. **서버 API 는 없다** — 부르는 것은 `tools/import_aihub_pm.py
    --pin-train` 뿐이고, 서버의 잠금(`commit_lock`·`ingest_lock`)을 쥐지 않으니 화면에서 카메라를 더하는 바로 그 순간과 겹치면
    한쪽이 덮일 수 있다(쓰기 전 사본은 남는다). **이미지가 이미 다른 분할에 든 카메라를 막는 것은 부르는 쪽 몫이다**(그 도구의
    `pin_plan` — 서버의 409 와 같은 일). 서버에서 부르게 되면 그 두 잠금과 `use["assigned"]` 검사를 함께 넣을 것.
    더하기·빼기·고치기·이 함수가 '다시 읽어 그 카메라만 바뀌었나' 를 견줄 때의 사전은 키를 글자로 맞춘다(`_raw_cameras`, 같은
    날 Gemini 리뷰 — 손으로 따옴표 없이 쓴 숫자 키 `101:` 은 YAML 이 수로 읽어, 멀쩡한 고정·고치기·빼기가 '기대와 다르다' 로
    거절됐다. 쓰지 않는 쪽으로만 틀렸다).
  - **이미지가 있는 카메라의 키 바꾸기(11-11 사용자 요청, `camera_rename.py` — 전에는 409).** 키가 든 세 곳을 함께 바꾼다:
    `cameras.yaml` 키 줄, 카메라 폴더 `unlabeled`·`labeled/images`·`labeled/labels` 의 `<키>/` 와 파일 이름 앞머리 `<키>_`(앞머리가
    다른 이름은 옮기기만), DB `images.camera`·`path`·`name` 과 `mask_templates.camera`. **순서가 핵심이다 — DB 행이 없는 파일을
    가리키는 때가 없어야 한다**(그러면 정리 뒤의 prune 이 그 행을 라벨째 지운다): 계획(`plan_rename` — 새 폴더에 파일·DB 에 새 키
    행·새 경로 겹침·DB 의 다른 행이 쓰는 경로면 409) → DB 사본 `backups/labeling_camrename_<시각>.db`(하루 사본 정리 대상 아님) → 새
    경로에 **하드링크**(안 되는 디스크면 복사 — 수정 시각·크기가 같아 썸네일 캐시가 그대로 맞는다) → DB 한 트랜잭션
    (`store.rename_camera_rows` — `BEGIN IMMEDIATE`, 지금 경로가 그사이 바뀐 행이 있으면 안 바꿈, updated_at 그대로) →
    `edit_camera` → 옛 이름 지우기. 링크·DB·yaml 중 하나가 실패하면 앞의 것을 되돌린다(`undo_camera_rows`·만든 링크 지우기 — 11-11
    시험에서 셋 다 '파일·DB·등록이 처음과 같다'). 옛 이름을 못 지우면(다른 프로그램이 열어 둠) 알린다 — 등록이 빠진 옛 폴더라 scan 이
    멈추니 손으로 지울 것. **작업 큐에서 돈다**(`camera_rename` — 파일 경로를 읽는 학습·자동 라벨링·정리와 겹치지 않게, 도는 작업이
    있으면 409). 요청은 끝날 때까지 기다리고(10분 넘으면 504), 값 확인(`dry_run`)·계획은 작업을 만들기 전에 한 번, 작업 안에서
    잠금을 쥐고 한 번 더 한다. 키만 다시 바꾸면 경로 글자까지 처음과 같다(11-11 시험). 화면은 바꾼 뒤 라벨링 카메라 필터를 새 키로 옮긴다.
  - **고른 이미지만 다른 카메라로 (11-15 사용자 요청, `camera_move.py` — 이미지 보기 오른쪽 `카메라` 칸 → `POST /api/bulk/camera`).**
    키 바꾸기가 카메라를 통째로 바꾼다면 이것은 몇 장만 **이미 등록된** 다른 카메라로 옮긴다(화면을 돌린 동안의 프레임을 다른
    키로 나눠 두는 때). 한 장마다 파일(`unlabeled/<키>/…`, 정리된 것은 `labeled/images/<키>/` 와 짝 라벨 `.txt`)의 폴더·이름
    앞머리, DB `camera`·`path`·`name`, 촬영 시각(새 카메라 시간대로 `capture_time` — 못 세면 그대로)을 바꾸고 **`grp` 를 비운다**
    — 묶음은 카메라째라 옛 묶음 키를 달고 가면 다음 분할이 옛 카메라 쪽으로 보낸다(비워 두면 `ensure_splits` 가 묶음을 전부 다시
    센다. `tests/test_camera_move.py` 가 이 줄을 빼면 실패한다). 순서는 키 바꾸기와 같다(하드링크 → `store.move_camera_rows` 한
    트랜잭션, 그사이 경로·카메라가 바뀐 행이 있으면 안 바꿈 → 옛 이름 지우기). DB 를 통째로 뜨지 않고 `backups/camera_moves.jsonl`
    에 옮긴 것을 남긴다. **막는 것(`MoveBlocked` → 409)**: 분할이 정해진 이미지를 옮겨 새 카메라가 두 분할에 걸치는 때(고정 분할·
    이미 있는 이미지의 분할과 다름 — 미배정은 막지 않는다), 새 경로가 디스크·DB 에 이미 있음, 출처 없는 이미지. `dry_run` 은 세기만 한다(화면의 확인 문구).
    키 바꾸기처럼 **작업 큐에서 돈다**(`camera_move`, 도는 작업이 있으면 409)·같은 두 잠금. 화면은 옮긴 줄의 이름·카메라만 고치고
    (`applyToRows`), 라벨링의 지금 이미지는 다시 열지 않고 정보 줄만 맞춘다(`refreshCurMeta` — 되돌리기·확대를 지킨다). 고를
    목록은 `/api/cameras` 의 `registered`(등록 전부 — 필터용 `cameras` 는 이미지가 있는 카메라만이다).
  - **카메라 지우기(`지우기…` → `POST /api/cameras/remove` → `provenance.remove_cameras`, 11-10 사용자 요청).** 같은 방식으로
    **그 카메라의 줄만** 뺀다 — 키 줄, 그 아래 더 깊이 들여쓴 줄(속성·안쪽 주석), 키 바로 위에 **같은 들여쓰기로** 붙은 주석(등록
    주석). 맨 왼쪽의 묶음 설명 주석과 끝의 얕은 주석·빈 줄은 다음 키 것으로 보고 남긴다. 다시 읽어 '그 키들만 없어지고 나머지는
    속성까지 그대로' 일 때만 쓰고(백업은 add 와 같은 곳), 없는 키가 하나라도 있으면 하나도 안 뺀다. 더했다 빼면 바이트까지 처음과
    같다(11-10 시험). **이미지가 남은 카메라는 server 가 막는다(409)** — `store.camera_counts(with_trashed=True)`(휴지통도 그
    카메라를 가리킨다)와 `unlabeled/<키>`·`labeled/images/<키>`·`labeled/labels/<키>` 의 파일. 검사와 빼기 사이에 넣기·스캔이 끼지
    않게 `capman.commit_lock` → `ingest_lock` 순서로 쥔다(넣기도 같은 순서 — 바꾸면 서로 막힌다). 지운 카메라를 고른 캡처 세션은
    카메라를 비운다(`forget_cameras`). 빈 카메라 폴더는 지우지 않는다. 화면 목록의 `db`·`files` 는 `_camera_rows` 가 붙인다. 화면은 계열(접두어+번호)마다 다음 번호를 제안하고(공개 데이터셋만 있는
    계열은 뺌), 처음 보는 접두어·`test` 고정은 한 번 더 묻는다(키에 지명이 드러나면 문서·커밋에 쓸 수 없다 — 루트 CLAUDE.md git 절).
  - **카메라를 고르는 칸은 `키 · 장소 (꼬리)` 로 적는다 (11-17 사용자 요청, app.js `camLabel`)** — 키가 번호뿐이라 키만
    보여서는 영상에 어느 카메라를 줄지 알 수 없었다(장소는 `title` 에만 있었다). 영상의 카메라(`#cap-camera`)·`고칠 것`
    (`#cc-target`)·지우기 목록과 라벨링의 카메라 필터·이미지 보기의 '옮기기'(꼬리 = 이미지 수)가 **한 함수를 쓴다**(같은 날
    리뷰 — 전에는 세 곳이 따로 이었고 줄임은 캡처 탭에만 있었다). 장소가 `CAM_PLACE_MAX`(40자)를 넘으면 **가운데**를 줄인다
    (펼친 목록은 가장 긴 줄만큼 넓어진다. 자동 카메라의 `모름 — 영상 <이름>` 은 구별되는 곳이 이름 끝이라 앞만 남기면 같은
    앞머리의 영상들이 똑같이 보였다). 전체는 option 의 `title` 과, 닫힌 칸에서는 뜨지 않으니 `#cap-camera` 자체의 `title`
    (`capCamTitle` — `capRenderCommit` 이 고를 때마다 맞춘다). **닫힌 칸은 좁아 꼬리가 잘린다** — 고른 카메라의 고정 분할·
    한국이 아닌 시간대(`capCamFlags`)는 시작 시각 안내에도 한 줄로 적는다(`capCamNote`). 왼쪽 칸이 300px 라 지우기 목록은
    `키 장소 종류` 한 줄에 '지울 수 없는 이유' 가 안 들어가면 아랫줄로 내린다(style.css `.cap-cam-del-list li` 의
    `flex-wrap` — 한 줄에 눌러 담으면 장소가 한두 글자만 보인다). 카메라를 고르는 칸을 새로 만들면 `camLabel` 을 쓸 것.
    **장소는 화면에만 쓴다** — 서버 로그·git 에 넣지 않는다(테스트의 장소는 지어낸 것). `tests/test_js_capture.py`.
  - **영상 캡처에서 키는 `captureKey` 로만 간다 — V 도**(app.js `VIEWS` 표의 `capture.key`, `vToggle` 없음 → `viewKeydown`) —
    숨은 라벨링에 Space(승인)·S·Q 가 먹으면 안 된다(11-10 에 확인). 크게 보기는 공용 대화상자가 아니라 `#cap-preview`(키도 captureKey).
  - **뽑은 프레임은 끌지 않는다 (11-12 사용자 요청).** 크롬은 페이지 안의 `<img>` 를 끌 때도 dataTransfer 에 'Files' 와 그 JPEG
    을 실어, `#capture` 의 끌어다 놓기가 영상인 줄 알고 `capUpload` 로 넘겼다(실측: 칸을 다른 칸에 놓으면 이름 '0'·image/jpeg 파일).
    칸·크게 보기 그림은 `draggable=false`, `#cap-grid`·`#cap-preview` 의 dragstart 는 막는다. 끌기가 없으면 끌었다 놓은 것이
    클릭이 되므로 `capWasDrag`(누른 곳에서 6px 넘게)면 칸 클릭(넣기/빼기)과 크게 보기 바깥 클릭(닫기)을 버린다 — 칸 클릭에
    새 처리를 더하면 이 검사 뒤에 둘 것. 밖에서 끌어온 영상 파일은 그대로 받는다.
- **데이터 점검 보기 (2026-11-15 사용자 요청 — `health.py`·`web/health.js`, 사용법은 README '데이터 점검')** — 같은 페이지의 네
  번째 보기(`setView('health')`·`body.view-health`). **읽기만 한다**: `GET /api/health?scope=approved|all&masked=drop|keep&imgsz=`
  와 `GET /api/health/heatmap?…&cls=&camera=&cell=x,y` 둘뿐이고, `store.health_snapshot`(읽기 트랜잭션 하나)이 준 줄을
  `health.report`·`heatmap`·`cell_images` 가 센다(파일은 열지 않는다 — 141장 0.02초, 캐시 없음, 열 때마다 새로).
  - **덮인 몫은 한 요청에 한 번만, 필요한 박스만 잰다 (11-15 리뷰).** 화면을 열 때는 `/api/health?heat=1&cls=&camera=` 한 번 —
    같은 스냅샷·같은 판정(`masked_out` → `report`·`heatmap` 의 `gone=`)으로 히트맵을 `heatmap` 에 함께 싣는다(화면 `hcLoad` →
    `hcShowHeat`. 함께 온 것이 지금 조건과 안 맞을 때만 따로 받는다). 히트맵만 다시 받을 때는 태그 수를 세지 않고
    (`health_snapshot(tags=False)`) 거른 뒤 남은 박스만, 칸을 누를 때(`cell=`)는 **격자 없이 그 칸의 박스만** 잰다. 히트맵
    요청을 새로 만들면 수치 요청과 따로 재게 하지 말 것.
  - **가릴 영역이 반 이상 덮은 박스는 기본으로 어느 수치에도 넣지 않는다**(`health.masked_out` — 학습 세트의
    `masks.split_boxes` 와 같은 판정). 그날 DB 는 승인 박스 1,277개 가운데 619개가 그런 박스였다(영역으로 덮은 자리에 자동 라벨
    박스가 남는다) — 640 입력에서 짧은 변 32px 미만이 넣고 세면 79%, 빼면 62% 다. **이 DB 의 박스를 SQL 로 바로 세어 말할
    때도 가려진 박스를 뺐는지 밝힐 것**(11-15 에 내가 79% 를 그냥 말했다). **test 분할도 같다**(2026-11-24 — test 의 영역은
    칠하지 않고 채점에서 빼는 자리라 그 박스는 test 라벨에서도 빠진다. 11-15 ~ 11-23 에는 test 는 칠하지도 빼지도 않아 여기서도
    빼지 않았다). 영역이 있는 test 이미지 수는 `masks.test_images` 와 '눈여겨볼 것' 에 나온다. **판정은 `masks.py` 한 곳에
    있다** — 박스가 빠지는가는 `masks.drops`, 칠하는가(test 만 안 칠한다)는 `masks.paints` 이고 trainer·export·health 가 함께 쓴다(11-15 — 전에는 셋이 따로 적었다. 다시 따로 적지 말
    것). `tests/test_health_dataset.py` 가 진짜 학습 세트·내보내기를 임시 폴더에 만들어 라벨 줄 수를 `health.report` 와 견준다.
  - 박스 크기는 긴 변을 imgsz 에 맞췄을 때의 짧은 변(`short_side`)이다. DB 의 원시 크기로 세서 EXIF 로 돌려 보는 그림은
    어긋난다(파일을 열어야 알 수 있어 그대로 뒀다). 클래스의 `units` 는 분할이 통째로 옮기는 단위다(`health.unit_ids` — 같은
    카메라, **또는 `grp` 가 같은 이미지**: dHash 로 이어진 두 카메라는 한 묶음이다. 둘 다 없으면 그 한 장. grp 는 분할을 한 번
    돌린 뒤에야 생긴다). '한 곳 몫'(`top`)도 이 묶음으로 센다 — 출처 없는 이미지 전부를 한 곳으로 치지 않는다. 묶음이 **쓰는
    분할 수**(`health.used_splits` — 비율 0 인 val·test 는 뺀다)보다 적으면 알리고, 그 수는 응답의 `min_units`·`splits.used` 로
    화면에 준다. **화면에 서버의 값을 따로 적지 말 것** — 박스 크기 칸의 이름과 '32px 미만' 도 `size_bins.edges` 로 만든다
    (`hcSizeNames`·`hcUnder`, 11-15 리뷰). '눈여겨볼 것'(`_notes`)에는 숫자로 확인되는 것만 넣는다 — 많다·적다 같은 판단은 넣지 말 것.
    **고정 분할 카메라를 빼면 모자란 클래스도 알린다 (11-25, Gemini 리뷰 묶음 6).** 클래스 줄의 `pinned_units`(고정 분할별
    묶음 수 — 묶음 안 카메라의 `cameras.yaml` `split:`)·`free_units`(고정 없는 묶음 수)로, 고정 묶음이 하나도 없는 분할의
    수보다 `free_units` 가 적으면 '고정 분할 카메라를 빼면 묶음이 모자란 클래스' 를 낸다(고정이 없으면 '곳 미만' 과 같은
    조건이라 그 줄만 나온다). 그날 DB 는 scooter 라벨 41개 중 37개가 train 고정(AI Hub)이고 나머지가 한 묶음이라 val·test
    둘 다에는 못 드는데, 묶음 수(30)만 보던 때는 조용했다. `tests/test_health.py`.
  - 눌러 넘기기: 클래스·카메라·태그·분할은 왼쪽 필터를 그 조건 하나로 바꾼다(`hcOpenFiltered` — app.js 의 `noFilters`·
    `setFilters` 로 맞추고 목록을 받은 뒤 `setView('gallery')`). 상태 칸은 서버가 준
    `list_status` 로 맞춘다 — 범위 all(휴지통만 뺀 전부)은 목록의 `all`(휴지통도 넣는다)이 아니라 `live`(`store.LIVE`, 상태
    필터의 '휴지통 빼고 전체')다. `_list_where` 의 그 조건과 `health_snapshot` 의 WHERE 는 같은 이미지를 줘야 한다
    (`tests/test_health.py` 가 범위마다 견준다 — 11-15 리뷰에서 고침: `all` 로 넘겨 휴지통 이미지가 섞였다). 객체 수 막대·히트맵 칸은 id
    목록으로 연다(`openIds`) — 목록 API 가 GET `?ids=` 라 서버가 `health.ID_CAP`(1,000)개까지만 싣는다.
  - **넘기는 길은 기다리는 동안 바뀐 것을 본다 (11-15 리뷰에서 고침, `tests/test_js_health.py`).** 히트맵 칸(`hcOpenCell`)은
    **화면에 그려진 히트맵의 조건**(`H.heatQ` — `hcLoadHeat` 가 물을 때의 `hcHeatParams` 를 남긴다)으로 묻고, 받는 사이 다른
    보기로 갔거나(`healthHide`) 히트맵을 다시 받기 시작했으면(`H.heatSeq`) 버린다 — 전에는 지금 조절 칸 값으로 물었고, 늦게 온
    응답이 라벨링으로 간 사람을 이미지 보기로 끌고 갔다. 받는 동안에도 `H.opening` 이라 두 번 누르기는 한 번만 묻는다.
    `hcOpenFiltered` 는 필터를 바꾸기 전 값(`filterState`)을 들고 있다가 **목록을 못 받으면 되돌린다**(`setFilters` +
    `syncListControls` — `openIds` 와 같은 약속: 필터 칸만 새 조건이고 목록은 옛 것인 채로 두지 않는다. 목록을 받은 뒤의
    실패는 되돌리지 않는다). 세 길 모두 끝에 `VIEW === "health"` 일 때만 이미지 보기로 바꾼다.
  - 키: 데이터 점검은 키를 쓰지 않는다 — app.js `VIEWS` 표의 `health` 에 `key` 가 없어 `viewKeydown` 이 버린다(V 도. 아래
    '보기는 `VIEWS` 표 한 곳'). 응답은 요청 번호(`H.seq`·`H.heatSeq`)로 마지막 것만 쓴다. 조절 칸은 `hcSaveControls` 가
    남기는데 입력 크기 칸은 첫 응답 뒤에야 채워지므로 그 전에는 지난 값(`H.savedSize`)을 그대로 남긴다. 히트맵은 표시할 칸이
    바뀔 때만 다시 그린다(빈 칸 위에서 마우스를 움직여도 그대로). 수치의 뜻을 바꾸면 health.py 머리말·README·화면
    문구(index.html 의 `title`)를 함께 고칠 것.
- **학습 요약의 '분할마다 박스가 없는 클래스' (11-16, `trainer.BuildReport.class_gaps` — Gemini 의 '사전 학습 게이트' 제안에서)** —
  `build_dataset` 이 라벨 파일에 실제로 쓴 박스를 클래스·분할별로 세어(`per_split`) 요약 끝에 붙인다: train 에 없는 클래스
  `[경고]`(배우지 못한다), val·test 에 없는 클래스와 박스가 아예 없는 클래스 `[알림]`. Windows·WSL 학습과 이어하기의 데이터셋
  다시 만들기가 모두 `summary()` 를 찍으니 따로 부를 것이 없다. **막지는 않는다** — 드문 클래스가 한 분할에만 있는 것은 데이터가
  적을 때 늘 있는 일이다. 최소 박스 수 같은 문턱도 두지 않았다(데이터 점검의 `_notes` 와 같이 숫자로 확인되는 것만). val 이
  비어 train 한 장을 빌린 때(`val_borrowed`)는 val 줄을 내지 않는다. 수치는 `health.report` 의 분할별 수와 같아야 한다
  (`tests/test_health_dataset.py`).
- **목록을 읽고 한참 도는 파일 작업은 한 장마다 쓰기 잠금 안에서 다시 확인한다 (11-27, Gemini 리뷰 묶음 8 — `tidy.py`).**
  휴지통 비우기·정리는 시작할 때 목록을 한 번 읽는데, 그사이 검수 화면에서 휴지통의 이미지를 되살리거나 승인을 풀 수 있다.
  전에는 처음 읽은 목록 그대로 파일을 지우고 끝에 id 만으로 행을 지워, **비우는 중에 되살린 이미지의 원본·라벨이 사라졌다.**
  이제 `store.purge_row`(아직 휴지통이고 그 경로일 때만 파일 지우기 + 행 지우기)·`store.move_row`(아직 승인이고 그 경로일
  때만 파일 옮기기 + 경로 고치기, 그 시점의 박스를 돌려준다)가 `BEGIN IMMEDIATE` 안에서 확인·파일 일·DB 일을 함께 한다 —
  파일 일이 도는 동안 다른 쓰기는 기다린다(한 장만큼). prune 은 `store.delete_missing` 으로 그때 본 경로 그대로인 행만 지운다.
  건너뛴 수는 결과의 `kept`(비우기)·`changed`(정리)와 요약에 나온다. **목록을 읽어 두고 파일을 지우거나 옮기는 새 작업도
  이렇게 할 것**(행만 id 로 지우는 `delete_images` 는 파일을 건드리지 않는 길에만). `tests/test_tidy.py`.
- **카메라 키를 바꾸면 넣기 전인 이미지 올리기 묶음도 새 키로 간다(`upman.rename_camera`), 그런 묶음이 고른 카메라는 지울 수
  없다(409, `upman.using`) (11-27).** 영상 캡처 세션은 카메라를 다시 고를 수 있어 지우면 비우기만 하지만, 올리기 묶음은
  카메라를 바꾸는 길이 없어 지우면 올린 그림을 버려야 했다. 카메라를 고른 채 기다리는 새 세션 종류를 만들면 두 곳에 넣을 것.
- **필터 칸의 장수 목록(`loadCameras`·`loadDomains`·`loadSplits`·`loadTags`·`loadWorks`)은 마지막에 건 요청의 응답만 쓴다
  (11-27 — `listRequest`·`listStale`).** 옛 요청을 기다리던 쪽도 마지막 요청이 끝난 뒤에 돌아간다(`await loadWorks()` 뒤에
  `S.works` 를 읽는 곳이 있다). **박스 저장 뒤에는 `loadState({ lists: false })`** — 박스 저장은 그 장수를 바꾸지 않는데
  자동 저장마다 요청 여섯 개가 나갔다(사본 서버에서 확인: 저장 뒤 요청이 `PUT boxes`·`GET state` 둘). 상태·태그·카메라를
  바꾸는 길은 전처럼 `loadState()` 다. `/api/work-batches` 는 등록 파일을 요청마다 한 번만 읽는다. `tests/test_js_lists.py`.
- **여러 장을 한꺼번에 바꾸는 요청의 id 목록은 `BULK_IDS_MAX`(20,000)까지, 영상 캡처의 번호 목록은 `MAX_FRAMES` 까지 (11-27).**
- **작업 밖에서 작업 로그에 줄을 넣을 때는 `Job.say` 로 (11-27, Gemini 리뷰 묶음 7).** 로그는 진행 표시줄(같은 줄을 덮어쓰는
  tqdm)의 마지막 줄을 갈아 끼우는데, 중단 버튼의 `[중단 요청]` 줄을 그냥 붙이던 때는 바로 다음 갱신이 그 줄을 지웠다. `say` 가
  넣은 줄은 덮이지 않고(`keep_last`) 진행 표시줄은 새 줄에서 이어 간다 — 넣기·덮기는 `Job.log_lock` 안에서. `tests/test_jobs.py`.
- **내보내기도 가릴 영역이 있는 그림을 못 읽으면 어느 장인지 말하고 멈춘다 (11-27 — 학습 세트와 같다, `masks.UNREADABLE`).**
  전에는 없는 파일만 잡았다. **라벨만 내보낼 때 test 의 반 넘게 덮인 박스를 빼고 `ignore/` 그림을 쓰는 것은 그대로다**(11-24
  결정 — test 는 원본 그대로 쓰는 분할이라 받는 쪽이 원본을 `images/` 에 두면 그 그림과 짝이 된다. Gemini 는 train·val 처럼
  DB 박스 그대로 두자고 했으나 바꾸지 않았다: 그러면 같은 test 가 내보낸 방식에 따라 다른 정답으로 채점된다). 요약 문구만
  고쳤다(칠한 장이 없으면 '칠해 내보냈다' 고 적지 않는다).
- **GPU 작업(학습·자동 라벨링)이 도는 동안 예측 비교와 SAM(C·R)은 CPU 로 돈다**(`jobs.gpu_busy`). 시작할 때 `server.free_gpu()`
  가 모든 탭의 SAM·예측 모델을 내린다(함정 9). SAM 은 외접 박스만 낸다(마스크는 저장하지 않는다, `origin='sam'`). **작게 나오면(짧은 변 `sam.crop_below` 64px 미만) 클릭
  주변 정사각형만 잘라 한 번 더 묻는다**(2026-11-25 사용자 결정 — 측정과 규칙은 segmenter.py 머리말·docs/experiments.md 'SAM 클릭
  모델 비교', 같은 규칙의 측정 `runs/sam_click_bench/bench.py --variant thybrid` 와 함께 고칠 것). 잘라 넣은 뒤에는 다음 클릭이
  통째 그림을 다시 인코딩한다(`_cur` 를 비움). `C` 모드에서는
  모든 좌클릭이 SAM 으로 간다(고르거나 옮기려면 `B` 모드).
- '드문 클래스 먼저'·'태그 순'(11-10, `_list_by_tag`) 정렬·클래스 필터는 목록과 **같은 WHERE**(`_list_where`·`count_images`)로 센다 — 어긋나면 목록 묶음이 틀어진다.
  희소도(`store.class_rarity`)와 분할이 세는 박스(`store.approved_class_counts`)는 **라벨 파일에 들어갈 박스만** 센다(11-25,
  Gemini 리뷰 묶음 6 — 가릴 영역이 반 넘게 덮은 박스는 `masks.drops` 로 뺀다. 그날 DB 는 승인 박스 3,186개 가운데 1,630개가
  그런 박스였고, 그대로 세던 때는 사본의 첫 분할에서 val 에 사람 라벨이 433개 중 6개였다 — docs/experiments.md '분할이 세는 박스').
  **'드문 클래스 먼저' 의 이미지 점수도 같다 (11-27, Gemini 리뷰 묶음 7 — `_list_rare`)**: 가릴 영역이 반 넘게 덮은 박스는 매기지
  않고, 이미지·박스·영역을 한 읽기 시점으로 읽는다(`_masks_where`). 묶음 6 은 희소도만 고쳐 점수는 DB 의 박스 전부였다 — 그날
  DB 사본에서 승인 295장 중 23장의 점수·클래스가 달랐다(검수 대기 97장은 0장, 394장 정렬 86ms).
  카메라·도메인·분할 필터도 같은 WHERE 에 있다. **분할 필터는 보기만 한다**(`/api/splits`) — 웹 UI 에 분할을 바꾸는 길을 넣지 말 것
  (분할은 `split.py` 만 쓴다, 위 '묶음 단위 계층화').
- **목록은 '전체' 로 6천 줄을 펼칠 수 있다** — 이미지를 바꿀 때 목록을 통째로 다시 그리지 말 것(`loadImage` 는 `markCurrent()`,
  한 장의 꼬리표는 `refreshRows()`). 통째로 다시 그리면 0.1초, 화면 밖 줄까지 다시 배치하면 0.4초가 걸려 Q·W·E 를 꾹 누르면
  25초 멈췄다 — `li.item` 의 `content-visibility: auto` 를 빼지 말 것. 반복 입력이 겹치지 않게 `S.domainBusy` 가 막는다.
  **그 짝으로 `li.item` 의 높이(32px)를 못 박아 둘 것** — 내용에 맡기면 건너뛴 줄(자리 표시 크기)과 그린 줄의 높이가 달라,
  다시 그릴 때 같은 스크롤 위치가 백 줄 넘게 다른 곳을 가리킨다(11-04, 태그 이름을 바꾸면 지금 줄을 놓쳤다).
- **Q·W·E·T·태그 칸으로 필터에서 빠진 줄도 목록을 다시 받기 전까지 제자리에 둔다**(11-04 사용자 요청 — 다시 받으면 목록이
  움직였다). 걷어 내는 것은 목록 위 `↻ 새로 받기`(`refreshList`). 태그 이름 바꾸기·지우기도 그 줄만 고친다. 승인 등으로 다시 받을
  때는 `keepCurrentRow()` 가 보던 자리를 화면에 그대로 두고, 다음 이미지는 **다시 받기 전 순서로** 고른다(`advanceFrom(id, before)` —
  순번으로 고르면 그새 빠진 줄만큼 건너뛰고, '최근 수정순' 에서 승인하면 맨 위로 옮겨 간 탓에 맨 위 둘째 줄로 갔다).
  **그런 줄이 남아 있으면 서버 쪽 묶음(100개씩…) 경계가 밀려 있다** — 묶음을 펼칠 때는 펼친 묶음을 전부 새로 받고(`toggleChunk` —
  그 묶음만 받으면 사이의 이미지가 어느 묶음에도 안 나왔다), 다시 받은 뒤 보던·넘어갈 이미지가 닫힌 묶음으로 밀렸으면
  `openChunkWith()` 가 그 묶음을 펼친다.
- **작업 배치 (2026-11-23 사용자 요청 — `workbatch.py`·`upload.py`·`web/work.js`, 사용법은 README '작업 배치'. 설계는 사용자와
  정했다: 아래 넷)** — 한 번에 넣은 묶음을 '작업 N' 으로 따로 보고 검수한 뒤 데이터셋에 넣는다.
  - **DB:** 표 `work_batches`(id AUTOINCREMENT·kind capture|upload|scan|manual·name·note·hold·created_at)와 열 `images.work_batch`
    (참조, ON DELETE SET NULL — 배치를 지워도 이미지는 남는다). `Store` 를 열 때 더한다(사용자 결정 '서버 켤 때 자동 + 직전
    사본'): **이미지가 든 옛 DB 는 더하기 전에 `backups/<이름>_before_workbatch_<시각>.db` 로 통째로 뜨고**(`copy_db`, 하루 사본의
    이름 꼴이 아니라 keep 정리에 안 지워진다), 못 뜨면 DB 를 바꾸지 않고 멈춘다(`needs_work_batch_migration` 은 읽기 전용).
    서버뿐 아니라 새 코드의 명령·도구가 `Store` 를 처음 열 때도 같다 — 서버는 `store.migrated_from` 을 로그에 찍는다.
    배치는 라벨이 아니라 `set_work_batch` 는 `updated_at`·변경 이력·편집 버전을 건드리지 않는다(자동 라벨링의 (상태, 편집 버전) 확인).
  - **새 상태 `reviewed`('검수 끝', 사용자 결정 — 검수 끝 + 배치별 선택).** **'데이터셋' 은 여전히 `approved` 하나다** —
    학습·분할·내보내기·데이터 점검(승인만)·`tools/` 가 전부 approved 만 읽으니 그 뜻을 바꾸지 말 것. `work_batches.hold` 가 참인
    배치에서는 승인(Space·Enter·단추)이 reviewed 로 가고(`app.js approveTarget` — 이미 approved·reviewed 인 장은 approved),
    배치의 '데이터셋에 추가'(`POST /api/work-batches/{id}/add` → `store.add_reviewed_to_dataset`)가 **그 배치의 reviewed 만** 올린다.
    검수 대기·미라벨을 한꺼번에 올리는 길을 만들지 말 것('사람이 보지 않은 것은 승인되지 않게', 자동 승인 없음). 승인 전 확인
    (사진이 뜨기 전·그리던 다각형·겹친 박스·자동 라벨링이 그새 넣은 박스·휴지통)은 reviewed 에도 건다 — `setStatus` 는 확인을
    **먼저** 하고 그 뒤에 `approveTarget` 으로 갈 상태를 정한다(순서를 바꾸면 `tests/test_js_work.py` 가 실패한다). reviewed 는
    `label --all` 의 대상(미라벨·검수 대기)이 아니라 예측이 덮지 않는다. 서버의 `/status` 는 어느 상태든 받는다(막는 것은 화면).
    상태를 세는 곳(`STATUSES`·`counts`·cli status·화면의 숫자·상태 필터)에 하나 늘었다 — 상태를 고르는 새 코드는 reviewed 를 볼 것.
  - **배치가 생기는 때:** `workbatch.ingest_as_batch` 가 `ingest(work=Intake)` 를 부르고, Intake 가 새 **미라벨** 이미지가 처음
    나올 때 배치를 만든다(새 것이 없으면 안 만든다 · 시드는 묻지 않는다 · 끝나고 0장이면 지운다). 영상 캡처·이미지 넣기는
    `mine`(이번에 넣는 파일 — 캡처는 앞에서 옮기다 멈춘 같은 이름까지)만 그 배치에 넣고 같은 스캔의 다른 새 파일은 'scan' 배치로
    따로 묶는다. 폴더 스캔(웹 `job_scan`·`labeler.py scan`)은 새 파일 전부가 한 배치다. **`ingest` 를 부르는 새 길은 `ingest_as_batch`
    로 부를 것**(그냥 부르면 그 이미지는 배치 없음). `tools/import_*` 는 `ingest_batch` 를 직접 부르니 배치 없음이다 — 묶는 것은
    `tools/work_batch.py`(기본은 보기만, 읽기 전용으로 열어 열도 안 더한다).
  - **배치 자동 라벨링:** `POST /api/jobs/predict {work_batch}` 는 `store.work_batch_image_ids(그 배치, 미라벨[+검수 대기])` 를
    대상으로 — **빈 목록이면 빈 목록 그대로**(None 이면 `AutoLabeler.run` 이 미라벨 전부를 돈다). GPU 잠금은 그대로다.
    **범위를 글로 남긴다 (2026-11-29, GPT-6.2 Astra 제안 1·2번):** 작업(`jobs.Job`)에 `scope`(predict 는 서버가 `전체 미라벨`·`작업 N의
    미라벨`·`…·검수 대기`·`… · 타일`)를 두고 `to_dict` 로 내보내면 화면 작업 칸 제목이 `jobTitle` 로 `자동 라벨링 — 작업 3의 미라벨`
    처럼 붙인다(다른 작업은 빈 값 — 이름만). 위쪽 `모델` 메뉴의 두 줄은 `loadState` 가 `predictMenuText` 로 `자동 라벨링 — 전체
    미라벨 N장` 으로 적는다(작업 배치를 열어 두었어도 전체다). 배치 카드의 주 단추는 `workOpenLabel`(= `workFirstStatus` 의 상태와
    장수, `검수 대기 12장 열기`)을 적고 그 상태를 `data-status` 로 그대로 넘긴다(적힌 대로 열린다). `tests/test_js_hints.py`·
    `tests/test_workbatch.py`.
  - **목록 필터:** `_list_where(work=)` — 번호 또는 `NO_WORK`('배치 없음'), API `wb=`. 화면은 `S.filterWork` 이고 `noFilters`·
    `filterState`·`setFilters`·`listUrl`·`renderFilterSummary`·`syncListControls` 에 들어 있다(새 필터 규칙 그대로). 목록 위 머리줄
    (`#work-bar`, `renderWorkBar`)은 `setFilters` 가 맞추고, 배치 목록(`S.works`)은 `loadState` 마다 `loadWorks` 가 받는다.
    배치 열기(`work.js workOpen`)는 `hcOpenFiltered` 와 같은 약속(저장 먼저 · 못 받으면 필터 되돌리기 · 받는 사이 다른 보기로 갔으면
    끌고 오지 않기). `/api/images/{id}` 의 `work` 는 `store.work_batch_brief`(장수를 세지 않는다 — 이미지를 열 때마다 부른다).
  - **웹 이미지 넣기(`upload.py`):** 영상 업로드처럼 본문 그대로(`POST /api/upload/{sid}/file?name&size`) 받아 `<DB 폴더>/upload/<세션>/
    files/` 에 두고, 넣기(`commit`) 때만 `unlabeled/<카메라>/up<세션 시각>/` 로 옮겨 스캔한다 — **넣기 전에는 unlabeled 에 아무것도
    없다**(폴더 스캔에 엉뚱한 배치로 걸리지 않게). 이름은 `clean_name`(경로 조각·Windows 금지 글자·장치 이름, 확장자는 `IMG_EXTS`
    — 화면 `upExtOk`·`WK_EXTS` 와 같아야 한다, `tests/test_js_work.py`), 세션 id 는 `capture.SID_RE`, 파일은 `xb` 로 쓴다.
    **카메라 없이는 넣지 않는다**(등록 키 또는 None = 자동 `vid-NN` — 번호는 `capture.taken_camera_keys`·`next_auto_key` 로 영상
    캡처와 같은 줄, 한 장도 못 넣으면 등록을 되돌린다 — 등록한 키는 `Session.camera` 에 적어 옮기다 멈춘 넣기를 다시 하면 같은
    키로 잇는다: 11-29 전에는 다음 번호를 또 등록해 앞에서 옮긴 그림이 옛 번호 폴더에 남은 채 스캔에서 빠졌다). 이미 있는 그림과 바이트가 같은 파일은 **옮기기 전에** 거른다
    (`dupcheck.DupIndex` — 옮긴 뒤 스캔이 막으면 등록 안 된 사본이 unlabeled 에 남는다). 옮기다 멈춘 넣기를 다시 할 때는 앞에서
    옮긴 파일도 짝으로 넣는다(`_duplicates` 의 `prior` — 11-29 GPT-6.2 Astra 리뷰: 전에는 임시 폴더만 읽어, 첫 넣기에서 앞 파일과
    같다고 건너뛴 그림이 다시 넣을 때는 짝을 못 찾고 옮겨졌다). 넣기는 `capman.commit_lock` → `ingest_lock`
    순서·`_capture_blocker` 를 따른다. 서버를 켜면 넣지 않은 세션 폴더는 지운다(그 이름 꼴만).
    **키를 적은 새 카메라 (2026-11-29 사용자 요청 — 자동 `vid-NN` 은 그대로).** `POST /api/upload {new_camera: CameraIn}`(camera 와
    함께면 400) → `upload.begin` 이 파일을 받기 전에 `provenance.check_new_camera`(add_camera 와 같은 값 검사 + 이미 등록 → 409,
    쓰지 않는다)와 `_key_in_use`(등록에는 없지만 DB 이미지가 쓰는 키·카메라 폴더에 파일이 있는 키·넣기를 기다리는 다른 묶음의
    같은 새 키 → 409 — 빈 폴더는 막지 않는다: `taken_camera_keys` 와 다른 점)를 본다. **등록은 넣을 때**(`_register_new` — 넣기
    잠금 안, 자동 카메라와 같은 자리, 같은 `add_camera`·주석 `… 검수 UI '이미지 넣기' 에서 등록`): 그사이 같은 키가 등록됐으면
    409(묶음은 열린 채 — 카메라를 바꾸는 길이 없으니 버리고 다시), 한 장도 못 옮기면 `remove_cameras` 로 되돌린다(결과
    `new_camera` 가 new·dropped). 등록한 뒤에는 `Session.camera` 를 그 키로 바꾼다 — 옮기다 멈춘 넣기를 다시 할 때 같은 키를 또
    등록하려다 409 가 나지 않게(되돌렸으면 다시 None). **되돌리기가 실패하면(등록 파일을 못 씀) 키를 그대로 든다**(같은 날
    GPT-6.2 Astra 리뷰 — 늘 비우던 때는 다시 넣을 때 자동 카메라는 다음 번호를 또 등록했고 적은 새 키는 409 로 막혔다. 드는
    동안은 `using` 이 그 카메라 지우기를 막는다. 결과도 그때는 'dropped' 가 아니라 'new' 다). 화면은 `work.js` 의 `WK_NEW`(카메라 칸의 '＋ 새 카메라')·`workNewSpec`·
    `workNewProblem`·`upBeginBody`·`workNewHint`(다음 번호 칩은 `capKeySeries(S.camReg)` — `/api/cameras` 의 `registered` 에
    `mount` 를 더했다). `tests/test_upload.py`·`tests/test_js_work.py`.
    **쓰는 중인 파일이 있으면 넣지 않는다 (11-25, Gemini 리뷰 묶음 6 — `Session.inflight`, 409).** 자리를 잡은(`reserve`)
    쪽은 어떻게 끝나든 `accept` 나 `reject` 를 부른다 — 서버의 `upload_file` 은 취소·뜻밖의 오류에도 `reject` 한다(안 부르면
    그 이름이 '받는 중' 으로 남아 묶음을 넣을 수 없다). 넣을 목록은 상태를 `committing` 으로 바꾸는 그 잠금 안에서 뜬다
    (전에는 확인 앞에서 떠 두어, 그사이 다 받은 파일이 목록에서 빠진 채 세션 폴더와 함께 지워질 수 있었다). 넣는 중인
    묶음에 늦게 닿은 파일은 이름 예약도 돌려준다. 세션 요약의 `receiving` 이 쓰는 중인 수다. `tests/test_upload.py`.
  - **Gemini 리뷰 묶음 9 (2026-11-29) — 이미지 넣기의 경합·한도.** 키를 적은 새 카메라는 넣을 때(`_register_new`) DB·등록에 더해
    카메라 폴더 셋의 파일도 다시 본다(`_folder_with_files` — 시작할 때 비었던 폴더에 그사이 들어온 파일이 새 카메라 것으로 같은
    스캔에 흡수됐다). 넣기를 기다리는 묶음이 적어 둔 새 키는 `UploadManager.waiting_keys()` 이고 자동 카메라 번호가 피한다 — 이 파일의
    `_auto_camera` 와 영상 캡처(`CaptureManager(reserved_keys=)`, 서버가 `upman.waiting_keys` 를 넘긴다 — 둘 다 같은 `vid-NN` 줄이다).
    본문 받기(`server.upload_file`)는 영상 올리기(`capture_upload`)와 같게 한 장 한도·알려 준 크기를 넘는 순간 멈추고, 크기를 안 알리면
    8MB 마다 디스크의 남은 공간(`MIN_FREE`)을 본다 — 멈추면 `reject` 로 자리를 돌려준다. `tests/test_upload.py` 끝.
  - **`yolo_io.image_size` 는 PIL 의 원래 `Image.open`(`plain_image_open`)으로 연다** — Ultralytics(8.4.212)가 import 때 갈아 끼운
    `Image.open` 은 못 알아보는 파일에서 `pi-heif` 를 **지금 파이썬 환경에 설치하려 든다**(`.venv` 는 다른 프로젝트도 쓴다). 그
    모듈이 올라온 서버(자동 라벨링을 한 번이라도 돈 뒤)에서 이미지가 아닌 파일을 올리면 설치가 돌았다. 밖에서 온 파일을 여는 새
    코드도 그것으로 열 것. **11-25 부터 이 패키지에서 그림을 여는 곳은 전부 그렇다**(썸네일·`display_size`·dHash·정리의
    점검·EXIF 시각·칠한 사본 — `Image.open` 을 직접 부르는 줄이 생기면 `tests/test_yolo_io.py` 가 막는다: 주석에도 그
    글자를 괄호까지 쓰면 걸린다). 패키지를 import 하면 `YOLO_AUTOINSTALL=false` 가 기본으로 놓인다(`autolabel/__init__.py` —
    정해 둔 값은 그대로). 그 값만으로는 못 알아보는 파일에서 `ModuleNotFoundError`(OSError 가 아니다)가 나므로 여는 쪽은
    여전히 `plain_image_open` 이어야 한다.
- **보기는 app.js 의 `VIEWS` 표 한 곳에 적는다 (11-15 리뷰).** 라벨링 말고의 보기(이미지 보기·작업 배치·영상 캡처·데이터 점검)마다
  `show`·`hide`(setView 가 부른다)·`key`(그 보기의 키 처리 — **없으면 키를 버린다**)·`vToggle`(V 가 라벨링과 오간다 — 이미지
  보기만)·`full`(세 칸을 통째로 쓴다 — `body.view-full` 이 왼쪽 목록·가운데·오른쪽 칸을 숨긴다, style.css 한 줄)을 적는다.
  `setView`·`viewKeydown`·처음 열 때의 마지막 보기(`viewOf`)가 이 표만 본다 — **보기를 더할 때 그 셋과 keydown 을 따로 고치지
  말 것**(전에는 다섯 곳을 나란히 고쳤고, keydown 을 빠뜨리면 숨은 라벨링에 Space 승인이 먹었다). 더할 것은 표의 한 줄,
  index.html 의 단추(`data-view`)와 `<section id="<이름>">`, style.css 의 `body:not(.view-<이름>) #<이름> { display: none }`
  뿐이다 — `tests/test_js_views.py` 가 표·단추·CSS 의 이름을 견주고, 표에 `key` 없는 보기를 하나 더 넣어 키가 새지 않는지 본다.
- **왼쪽 필터를 통째로 읽고 쓰는 것은 app.js 의 `noFilters`·`filterState`·`setFilters` 다 (11-15 리뷰)** — 필터 풀기
  (`clearFilters`)와 데이터 점검의 눌러 넘기기·되돌리기(`hcOpenFiltered`)가 함께 쓴다. **목록 필터를 새로 만들면 이 세 함수에
  넣을 것**(안 넣으면 필터 풀기·눌러 넘기기에서 안 풀리고, 실패했을 때 안 돌아온다 — 목록 주소는 `listUrl`, 요약은 아래).
  빈 화면 안내의 '다른 필터' 조건(`emptyHint`)에도 넣을 것 — 안 넣으면 그 필터로 0장이 된 때 '필터 풀기' 대신 다른 상태를 권한다.
- **그리는 중 안내와 빈 화면 안내 (2026-11-29, GPT-6.2 Astra 제안 — 사용자 '3·4번부터')**.
  - 그리는 중: `drawingKind()`(다각형 "poly"·가릴 영역 사각형을 끄는 중 "rect" — **`panDrawing` 과 같은 때여야 한다**, 테스트가 견준다)를
    `renderDrawState` 가 body 의 `drawing`·`drawing-poly` 로 단다. style.css 가 아래 줄의 평소 단축키(`#hints-idle`)를 숨기고 캔버스 위쪽
    띠(`#hints-poly`·`#hints-rect`, index.html 의 `canvas-wrap` 안 — 아래 줄은 버튼으로 차 있어 1400px 창에서 0px 로 줄었다)를 띄우며,
    다른 일을 하는 `Q`·`W`·`E`·`T` 표시와(다각형이면) 승인 단추를 흐리게 한다. **보이기만 한다** — 막는 것은 그대로 `polyKey`·
    `drawKeyBlocked`·`setStatus`. `renderMode` 와 `draw` 가 부른다(사각형은 끄는 동안 draw 가 돈다 — 그리는 상태를 바꾸는 새 길을 만들면
    둘 중 하나가 뒤따르는지 볼 것). 띠의 키를 바꾸면 처리기도(테스트가 띠의 `<kbd>` 를 처리기에서 찾는다).
  - 빈 화면: `emptyHint`(순수 함수)가 왜 비었는지 차례로 본다 — 목록에 이미지가 있다(고르기만) → DB 에 하나도 없다(이미지 넣기·영상
    캡처·폴더 스캔) → 작업 배치 필터(그 배치로·필터 풀기, 할 일이 0 이면 '다 끝냈습니다') → 다른 필터(필터 풀기) → 그 상태만 없다
    (이미지가 있는 상태 많아야 둘, 검수 대기가 비고 미라벨이 있으면 자동 라벨링 한 줄). 단추는 `emptyAction` 이 메뉴·필터의 같은 일을
    부른다. `renderEmptyHint` 는 열린 이미지가 없으면 가운데(`#empty-hint`)에, **있으면 빈 목록의 줄(`li.list-empty`)에** 낸다 — 필터를
    바꾸거나 작업 배치의 마지막 장을 승인해 목록이 비어도 가운데에는 보던 이미지가 남아 가운데 안내가 숨기 때문이다(브라우저로 봄).
    부르는 곳: `loadImageList`·`renderImageList`(빈 목록)·`clearCurrent`·`loadWorks`(배치 장수가 목록보다 늦게 온다). 글은 글자로만(배치
    이름은 사람이 적는다). 상태 이름 표 `EMPTY_STATUS` 는 상태 칸(#filter-status)의 글과 같아야 한다(테스트). `tests/test_js_hints.py`.
  - **캔버스 위 줄 = 그리는 도구, 아래 줄 = 한 장을 끝내는 동작 (같은 날 재배치 — Astra 제안 1번, 사용자 '위 줄 하나로').** 위 줄
    (`stage-head`)의 `.tool-bar` 단추 넷(`data-mode` box·sam·mask·pan — `#btn-sam`·`#btn-mask` 의 id 는 그대로)이 전의 '모드 표시'
    `#mode-badge` 를 갈음한다: `renderMode` 가 지금 도구(`effectiveMode`)에 `on`·Ctrl 반전이면 `temp`·SAM 이 기다리면 `busy` 를 단다.
    누르면 그 도구로(전의 SAM·가릴 영역 단추는 다시 누르면 새 박스로 돌아갔다 — 이제 새 박스 단추가 있다), 누른 뒤 포커스를 놓는다.
    다각형 꼭짓점 수는 그리는 중 띠의 `#poly-n`. 예측 비교 `#btn-pred` 는 위 줄 따로. 아래(`stage-foot`)는 **두 줄**이다(2026-11-30,
    Astra 비평 2단계 — 사용자 '넷 다 진행'. 그 전에는 한 줄에 다 있어 도메인 단추가 '정하고 다음 장으로' 가는 동작인지 안 보였다):
    윗줄 `.foot-meta` = 도메인 `.domain-bar`(앞에 '촬영 형태 지정 후 다음 →' 글, Q/W/E)·평소 단축키 줄(남는 폭)·단축키 전체 `#btn-keys`
    (`margin-left: auto`)·휴지통(승인과 다른 줄의 오른쪽 끝 — 키가 없어 메뉴에 넣지 않았다). 아랫줄 `.foot-main` = 이전·건너뛰기·승인·
    검수 대기로·저장 상태(`#save-state`)**만** — 승인은 전처럼 맨 아래 왼쪽. 두 줄을 합쳐 전보다 32px 높다(1280×720 에서 캔버스
    580 → 548px). 키는 하나도 안 바뀌었다.
    위 줄에서는 이름을 30% 까지 지키고(`.stage-head .img-name` — 안 그러면 1400px 창에서 19px 로 줄었다) 정보 줄이 먼저 줄어들며,
    잘린 정보 줄은 `title` 로 본다(`renderImgMeta`). **좁을 때는 창 폭이 아니라 가운데 칸(`.stage`)의 폭으로 가른다**(2026-11-30 —
    `@container stage`, 전에는 창 폭 1180px `@media` 였다. 가운데 폭은 끌어 넓히는 왼쪽 목록에도 달려, 1181–1279px 창에서 위 줄이 넘쳐
    '맞춤' 이, 1280px 창에서 아래 줄이 넘쳐 휴지통이 잘렸다): 가운데가 760px(1280 창) 아래면 두 줄 단추의 `<kbd>` 를 빼고 간격·도구
    단추 여백을 줄이고 이름은 24% 까지, 860px 아래면 평소 단축키 줄을 숨긴다. 아래 두 줄(`.foot-row`)은 어느 폭에서나 넘치면 각각
    둘째 줄로 감긴다. 좁은 칸 규칙은 같은 무게의 바탕 규칙보다 **뒤에** 있어야 이긴다(테스트가 본다). 넓이를 바꾸는 단추를 줄에
    더하면 1100·1181·1280·1400px 창에서 `scrollWidth` 가 `clientWidth` 를 넘지 않는지 볼 것(11-30 두 줄로 나눈 뒤 실측 — 승인된 장:
    1100·1181·1280·1400·1920 창 모두 위 줄·아래 두 줄이 한 줄에 들고 넘치지 않는다. 1100 은 전에 아래 줄이 두 줄로 감겼다).
  - **오른쪽 칸 순서·추가 칸·단축키 전체·프로젝트 고르기 (2026-11-30, Astra 비평 2단계)**: 오른쪽은 클래스 → 박스(`.sec.grow`) →
    가릴 영역 템플릿(`#sec-mtpl` — `renderMode` 가 `S.mode === "mask"` 일 때만 보인다. `eff` 가 아니라 Ctrl 반전 동안 깜박이지 않고,
    숨길 때 템플릿 미리 보기 `S.tplGhost` 를 끈다 — 숨는 줄은 mouseleave 를 안 준다) → 태그. 박스 칸은 오른쪽 칸의 26% 아래로 안 줄고
    태그 칸이 `flex: 0 1 auto`(바닥 134px = 머리·찾기·세 줄)로 먼저 준다 — 1280×720 에서 클래스 10개(323px)·박스 175·태그 140·변경
    내역 머리로 딱 찬다(클래스를 늘리면 오른쪽 칸이 구른다). **태그 칸은 고른 적이 없으면 접혀 시작한다**(2026-12-01, Astra 비평 —
    펴 둔 채로는 1280×720 에서 박스 72개 중 네 줄만 온전히 보였다. `SEC_DEFAULT_CLOSED`·`secStartsClosed` — localStorage 에 그 칸을
    고른 것이 있으면 그것이 먼저, `Object.hasOwn` 으로 물려받은 이름을 안 읽는다). 접힌 머리는 개수 대신 이 이미지의 태그(`#tag-here` —
    `imageTagSummary`, 좁은 것부터 'day · Korea', 없으면 '태그 없음')를 `renderTagList` 가 채운다 — 1280 창에서는 위 줄의 `#img-tags` 가
    숨어 여기가 유일한 자리다. 같은 날 사용자 '줄여 주세요' 로 **클래스 줄을 29 → 25px**(위아래 여백 3px — 2px·22px 줄은 색 칸과
    비율 막대가 붙어 보여 두지 않았다), 클래스 칸 323 → 283px. 실측(박스 72개, 태그 접힘): 1280×720 박스 칸 175 → 319px(온전한 줄
    4 → 9), 1280×600 3 → 5줄. 태그를 편 채면 1280×600 은 3줄 그대로다(오른쪽 칸이 덜 구를 뿐 — 637 → 597/554). 클래스·태그 추가는 칸 제목 옆의 `+`(`.head-add`)가 이름 칸(`#add-class-row`·
    `#add-tag-row`, 처음엔 숨김)을 연다 — `openAddRow(kind, open)`·`ADD_ROWS`: 접힌 칸이면 펴고(그 상태도 남김) 포커스, 넣거나 Esc 면
    비우고 닫고 포커스를 놓는다(`createTag` 는 만든 때만 `true`). 단축키 전체는 `?`·`#btn-keys` → `openKeys` 가 `KEY_SHEET` 를
    `keySheetHtml` 로 대화상자에 그린다(글은 esc). **키를 바꾸거나 더하면 `KEY_SHEET` 도** — 테스트가 목록의 키마다 실제 처리기를 찾는다.
    대화상자가 떠 있는 동안 `?` 는 단축키 목록일 때만 닫는다. 프로젝트는 상단 `.proj-menu`(데이터·모델과 같은 `.menu`, 펼친 목록은 왼쪽
    맞춤) — `renderProjects` 가 둘 이상일 때만 보이고 지금 것에 `on`·`aria-current`, 제목은 글자로만. 1200px 아래 창에서 고르기가 보이면
    앱 이름을 뺀다(`:has()` — 1100px 창에서 수치가 '대기' 하나만 남았다). 상단 수치는 좁으면 오른쪽이 잘리고(전에는 두 줄로 꺾이고
    메뉴 단추 글까지 꺾였다), 지금 보기(`.seg-btn.on`)는 칠한 바탕 대신 상단바 아래 선에 닿는 2px 밑줄. `tests/test_js_review_layout.py`.
  - **색과 테두리 (2026-11-30, GPT-6.2 Astra 비평 '파란색이 사진보다 먼저 보인다' — 사용자 '레이아웃은 두고 시각 마감부터')**: 채운 파랑
    (`--accent-2`)은 주 동작(`.btn-primary` = 승인 후 다음)에만. 눌린 토글(`.btn.on` — 예측 비교)·걸린 필터는 옅은 파랑(`--accent-soft`·
    `--accent-line`), 지금 보기(`.seg-btn.on`)는 밝은 회색(같은 날 2단계에서 밑줄로), 고른 줄(이미지·클래스·태그·박스 목록)은 회색 바탕 `--sel-bg` + 왼쪽 2px 파란 선.
    도메인(Q/W/E)의 지금 값은 체크 표시(`.domain-bar .btn.on::before`). 클래스 칸의 개수는 오른쪽 정렬 숫자이고 머리에 열 제목 '현재 · 전체'
    (`.cls-cols` — 폭 26·42·10px 이 줄의 `.here`·`.cnt`·`.idx` 와 같아야 한다). 단추 안의 `<kbd>` 는 테두리 없는 흐린 글자(`.btn kbd`), 도구
    넷은 테두리 하나의 묶음이고 지금 도구만 바탕(Ctrl 반전 때는 그 도구에 점선 테두리 — `.tool.temp`). 목록 줄은 이름이 윗줄·가장 또렷하고
    #태그는 아랫줄·흐리게(DOM 순서는 `.tg` 다음 `.bn` 그대로 — CSS `order`), 촬영 형태도 흐리게(드론만 옅은 주황). 스크롤바는 `color-scheme:
    dark` + `scrollbar-color`·`scrollbar-width: thin`(전에는 흰 막대).
    `tests/test_js_hints.py` 가 두 줄의 자리·도구 단추와 키·`renderMode` 의 표시·좁은 창 규칙을 본다.
- **화면 구성(11-04 개편)** — 작업 버튼은 상단 `데이터`·`모델` 메뉴(`.menu-item`, id 는 그대로라 onclick 도 그대로),
  왼쪽 필터는 접히는 `필터` 칸(`renderFilterSummary` 가 한 줄 요약 — 새 필터를 넣으면 거기도 넣을 것), 태그 필터는
  여러 개 넣고(포함) 빼는(제외) 찾기 칸(`makeTagFilter`, 11-04 — select 가 아니고 상태는 `S.tagF` 하나다. 코드로 바꾸면
  `tagFilter.render()`, 목록은 `applyTagFilter()` 로 다시 받는다 — 받는 사이 또 바뀌면 끝난 뒤 마지막 조건으로 한 번
  더. API 는 `tag=3,7`(모두, `tagmode=any` 면 하나라도)·`xtag=5`(빼기)·`tag=__none__`, SQL 은 `store.TagFilter`), 오른쪽은
  `.sec` 칸 접기(`localStorage` `secClosed`). **이미지 보기(`gallery.js`)는 같은 페이지의 다른 보기다**(`setView`·`VIEW`·
  `body.view-gallery`) — 필터·태그·`S.curTag` 를 함께 쓰고, 이미지 보기일 때 키는 `galleryKey` 로만 간다(라벨링 단축키가
  숨은 이미지에 먹으면 안 된다 — Space 승인). 목록은 지금 필터 전부를 받고 칸은 400개씩 그린다. 여러 장 바꾸기는
  `/api/bulk/tag`·`/api/bulk/domain`(**`/api/images/...` 밑에 두지 말 것** — `{image_id}` 경로와 겹치면 FastAPI 가 422
  에서 멈춘다), 바꾼 뒤 `G.items`·`S.images`·`S.cur` 를 함께 고친다(`applyToRows`). 30장 넘으면 묻는다. 썸네일은
  `/api/images/{id}/thumb?s=160|256|384` 가 `<DB 폴더>/thumbs/` 에 캐시한다(원본 수정 시각·크기가 이름에 — 백업에서 뺀다).
- **오른쪽 칸의 높이 나누기(11-15 사용자 화면 — style.css `.sec.grow`·`.hist-list`. 11-30 순서·태그 칸 줄이기는 위 '오른쪽 칸 순서')** — 클래스·태그·템플릿 칸은 내용만큼, 박스 칸
  (`.sec.grow`, `flex: 1` = 바탕 높이 0)이 남는 높이를 갖는다. 그래서 변경 내역(H, 최대 38%)을 펴면 박스 칸이 0 으로 줄어 넘친
  '박스' 머리가 '변경 내역' 머리 위에 겹쳐 그려졌고 내역 끝은 화면 밖으로 잘렸다(2560×1440 창에서 칸을 다 편 채 H — 1500×950 과
  1600×1257 에서 재현). 이제 박스 칸은 편 동안 136px(머리 + 네 줄) 아래로 안 줄고, 변경 내역·예측 목록은 그만큼 **줄어든다**
  (`flex: 0 1 auto` — 세 줄 넘는 내역만 120px 바닥. `:has()` 로 가르는 것은 min-height 를 그냥 주면 한 줄짜리 내역 아래에 빈칸이
  생겨서다). 그래도 못 담는 낮은 창은 오른쪽 칸이 통째로 구른다(`#panel-label { overflow-y: auto }`) — 내역을 펴면 받은 뒤 보이게
  내린다(`toggleHistory`). **오른쪽에 칸을 더하면 낮은 창에서 박스 칸이 최소 높이로 가는지 볼 것.**
  **박스 칸은 11-15 까지 접히지 않았다**(같은 날 사용자 화면) — `.sec.grow .sec-body { display: flex }` 가 `.sec.collapsed .sec-body
  { display: none }` 과 같은 무게로 뒤에 와서 이겼다(머리의 ▸ 만 바뀜). 지금은 `.sec.grow:not(.collapsed) .sec-body` 다 — `.sec` 의
  몸통에 `display` 를 주는 줄을 더할 때는 접힌 것을 빼고 줄 것. 박스 칸을 접으면 변경 내역이 38% 한도 없이 남는 높이를 쓴다.
  칸 머리(`.sec-head`)는 한 줄이다(`nowrap` — 개수 글 `.dim` 만 말줄임, 전체는 `title`): 박스 머리의 개수 글이 길어지면 제목이
  '박/스' 로 꺾였다.
- **왼쪽 목록 폭(11-07)** — 경계 손잡이(`#list-resizer`)를 끌면 app.js 가 `.layout` 의 `--left-w` 를 바꾸고(localStorage
  `listWidth`), CSS 의 `--left-eff`(clamp)가 창 폭에 맞춰 줄인다(가운데 420px·오른쪽 270px 은 남김, 250~900px). 창 크기
  이벤트에 기대지 말 것 — 에뮬레이션으로 창을 줄이면 resize 이벤트 없이 목록이 화면을 다 덮었다. 이미지 보기에서는
  늘 250px 다. 왼쪽 칸 폭을 다른 곳에 숫자로 박지 말 것.
- **태그(11-03)** — `tags`·`image_tags` 표(이미지 하나에 여러 개, 이미지를 지우면 CASCADE 로 떨어진다). 라벨이 아니라
  `updated_at`·변경 이력에 남기지 않고, 학습·분할·`test_baseline` 은 아직 보지 않는다. 검수 UI 의 T(고른 태그 붙이고 다음,
  `S.tagBusy`)·칸(붙이기/떼기)·✎·×·태그 필터. legacy 의 카메라·크롭 분류를 사용자가 여기에 담는다 — 분할에 쓰게 되면 태그
  이름이 바뀔 수 있으니 id 로 가리킬 것.
- 이미지를 밖에서 편집해 확장자·크기가 바뀌면 조용히 어긋난다 — **`labeler.py check`**(파일 없음·열리지 않음·크기 불일치·경로
  표기), 크기만 바뀌었으면 `--fix-size`(박스 값은 그대로 둔다).
- **사람이 보지 않은 것은 승인되지 않게 (11-05).** 승인·건너뛰기·Q·W·E·T·새로 받기는 서로 겹치지 않는다(`navBusy()` — 도는 중에
  들어온 것은 버린다), Space·Enter·S 는 키 반복(`e.repeat`)을 버린다. 승인은 지금 이미지의 사진이 뜬 뒤에만(`S.imgId` — 로드는
  `S.loadSeq` 로 마지막 것만, 사진이 뜨기 전에는 앞 장 그림을 두고 캔버스 입력도 받지 않는다), 휴지통 이미지는 승인하지 않는다(검수
  대기로 먼저). **상태를 바꾸고 넘어가는 동안 단추는 넘어가는 장의 옛 상태 그대로다**(2026-12-01 사용자 — `setStatusNow` 가 서버 응답
  직후 새 상태로 그려, 휴지통을 누르면 다음 장이 뜰 때까지 그 자리에 '휴지통 비우기' 가, 승인 뒤엔 '검수 대기로' 가 떠 있었다).
  `S.cur.status` 는 바로 바꾸고(Space 가 휴지통 장을 승인하지 않게), 단추는 다음 장이면 `loadImage` 가, 그 장에 머물면(묶음의
  마지막·다음 장을 못 받음) `finally` 가 그린다(`tests/test_js_ui_races.py`). 자동 라벨링이 도는 중(`S.jobKind`)에는 승인 전에 서버 박스를 다시 보고 다르면 다시 읽는다. 이미지를 바꾸는 작업
  (자동 라벨링·휴지통 비우기·정리, `IMAGE_JOBS`)이 끝나면 `syncCurrentAfterJob` 이 지금 이미지를 맞춘다(404 면 비우고 첫 장.
  박스·상태가 같으면 다시 열지 않되 이름·경로 같은 정보 칸 `CUR_META_KEYS` 는 맞춘다 — 11-27: 정리가 파일을 옮기면 위의 이름이
  옛 것으로 남았다, `tests/test_js_sync.py`) —
  학습·스캔은 넣지 말 것(긴 학습이 끝날 때 되돌리기·확대가 날아간다). 서버 쪽 `AutoLabeler.run` 도 시작 때의 (상태, 편집 버전 — 11-29 전에는 updated_at)
  과 같을 때만 쓴다(`store.apply_prediction`).
- **↑·↓ 는 누르고 있으면 계속 넘어간다 (11-12 사용자 요청) — Space·Enter·S 와 달리 키 반복을 받는다.** keydown 이 `e.repeat` 를
  `step(delta, held)` 에 넘기고, 반복 입력은 앞 장이 다 뜬 뒤에만 넘긴다(`imageLoading()` — `S.loading`: 돌고 있는 `loadImage`
  수, `S.imgPending`: 사진을 받는 중인 메타). 그 전에는 반복(약 33ms)마다 넘기려다, 정보 받기(실측 40~50ms)가 끝나기 전에 같은
  장을 또 요청하고 앞 요청은 `S.loadSeq` 에 버려져 누르는 동안 한 장만 넘어갔다(시험 서버 3초: 1장 → 32장, 장마다 사진이 뜬 뒤).
  **입력이 올 때만 움직인다** — '누르고 있음' 을 따로 기억해 타이머로 넘기지 말 것(창이 포커스를 잃어 keyup 을 놓치면 혼자 계속
  넘어간다). `loadImage` 는 `loadImageNow` 를 감싸 어느 길로 끝나든 `S.loading` 을 내리고, `S.imgPending` 은 onload·onerror 가
  내린다 — 새 끝내기 길을 만들면 둘 다 볼 것(안 내리면 누르고 있는 화살표가 그 뒤로 먹지 않는다). 목록 끝에서 반복 입력은 같은
  장을 다시 열지 않는다(한 번 누르기는 전처럼 다시 연다). `tests/test_js_nav.py` 가 이 함수들을 node 로 돌린다.
- **건너뛰기와 '검수 대기로' 는 한 번 묻는다 (11-11 사용자 요청).** `skipOrAdvance` 는 건너뜀으로 내릴 때만 `confirm` 한다(상태를
  바꾸지 않는 '다음' 은 묻지 않는다). 아래 줄의 `검수 대기로`(`#btn-to-pending` → `backToPending`)는 승인됨·검수 끝(11-23)·건너뜀·휴지통에서
  보이고(`BACK_TO_PENDING` — 전의 휴지통 '복원' 을 넓혔다), 상태만 pending 으로 바꾸고 다음으로 간다. 둘 다 묻기 전에 `navBusy()`
  를 보고(물어 놓고 setStatus 가 버리지 않게), 답한 뒤 지금 이미지가 그대로인지 다시 본다. 서버의 `/status` 는 어느 상태로든
  받는다 — 막는 것은 화면뿐이다. pending 으로 돌린 승인 이미지는 `label --all` 이 예측으로 덮는다(이력은 남는다, README).
- 끄는 박스는 `drag.box` 로 붙잡고 되돌리기는 처음 바꿀 때 쌓는다(`editDragBox`), 그 박스가 없어지면 끌기를 끝낸다(`dragLost`).
  크기 조절·새 박스는 1px 아래로 만들지 않는다(`tooSmall` — 서버는 w·h 0 을 422, 1e-4 이하를 조용히 버린다). 예측(P) 요청은
  200ms 미뤄 마지막 장만 보내고(`S.predSeq`) 이미지 보기에서는 보내지 않는다.
- **박스·영역을 고르려고 누른 손의 떨림은 옮기기가 아니다 (2026-12-03 사용자 보고 '클릭만 했는데 박스가 이동').** 옮기기·크기 조절·
  꼭짓점 끌기(`drag.mode` move·resize·vertex)는 누른 자리에서 `CLICK_SLOP`(6 화면 px, 곧은 거리 — `pastClickSlop`)을 넘어야 시작한다.
  전에는 가로+세로 3px 라 가로 2·세로 1px 떨림도 옮기기였다 — 실제 변경 이력(DB 사본)에서 6px 이하로 박스 하나만 옮긴 저장은 2분 안에
  되돌린 것이 17%(38/229)로, 크기를 조금 바꾼 저장(0.3%, 29/10,629)보다 훨씬 많았다. 넘은 뒤에는 누른 자리부터 움직인 만큼 그대로
  따라가므로 잃는 정밀도는 없다. 화면 끌기·다각형 첫 점의 4px 판정과, 크기 조절 모서리가 커서 자리로 붙는 것(손잡이 가운데를 안 누르면
  문턱을 넘는 순간 그만큼 뛴다)은 그대로 두었다.
  **mouseup 을 놓쳐도 끌기는 끝난다** — 화면 글자가 캔버스까지 선택된 채(Ctrl+A·바깥에서 캔버스 위로 글자를 끌어 고름) 박스를 누르고
  끌면 브라우저가 그 선택을 끌어 옮기기(드래그 앤 드롭) 시작해 mousemove·mouseup 이 끊겼고, 놓은 뒤에도 박스가 커서를 따라다니다
  자동 저장됐다(사본 서버에서 재현 — 실제 이력에 흔적은 못 찾았다). 이제 `stopNativeDrag`(document 캡처 dragstart — 끌기가 있을 때만
  막는다)가 그 끌어 옮기기를 막고, 그래도 놓친 mouseup 은 `onMouseMove` 가 `e.buttons === 0` 이면 `onMouseUp` 으로 끝낸다(그 움직임은
  받지 않는다). 마우스 처리기는 이름(`onCanvasMouseDown`·`onMouseMove`·`onMouseUp`)이 있다 — `tests/test_js_drag.py` 가 글자로 떼어
  돌리니 이름·모양을 바꾸면 그 `PARTS`·`OLD` 도 맞출 것. 끌기를 끝내는 새 길도 `onMouseUp` 을 거칠 것(origin human·자동 저장이 거기 있다).
- **클래스 칸 — 가려진 박스 빼고 세기·빈 맨 끝 클래스 지우기 (2026-12-03 사용자 요청).**
  - `store.class_box_counts()` 는 가릴 영역이 반 이상 덮은 박스(`masks.drops` — 라벨 파일에서 빠지는 박스)를 total·상태별 수에서 빼고
    `masked` 로 따로 센다. **전에는 DB 박스 전부였다** — `/api/state` 의 `class_boxes` 를 읽는 `tools/auto_capture.py` 의 클래스 가중도 이제
    라벨 파일의 박스로 센다(`class_rarity` 와 같은 뜻). 전부가 필요하면 `drop_masked=False`(클래스를 지워도 되는지가 그렇다). 영역이 있는
    이미지의 판정은 Store 마다 이미지별 (rev, updated_at) 로 캐시한다(`_hidden_counts` — 저장·승인마다 부르는데 다 재면 그날 DB 사본(453장·
    영역 2,149개)에서 50~90ms, 캐시로 4ms 남짓). 박스·영역 행이 바뀌면 트리거가 rev 를 올리므로 다른 Store·프로세스의 쓰기도 따라간다 —
    **rev 를 올리지 않고 박스·영역을 바꾸는 길을 만들지 말 것**(이 캐시가 낡는다). 화면 '현재' 는 `classRowInfo` 가 `maskCover ≥ MASK_DROP`
    으로 같은 판정을 하고, 뺀 수는 두 칸 모두 줄의 title 에 적는다.
  - 지우기는 `POST /api/classes/remove {index, name, dry_run}` → `store.remove_last_class`. **맨 끝 클래스만**(가운데를 빼면 번호가 밀린다 —
    루트 CLAUDE.md '클래스 번호는 순서가 전부다'), 박스가 하나도 없을 때만(휴지통·가려진 박스 포함 — 같은 쓰기 트랜잭션에서 확인), 설정 파일의
    `classes` 에 적힌 것과 `class_map` 이 받아 오는 것은 잠근다(`class_locked` → `/api/state` 의 `class_locked` — 앞은 다음 스캔의
    `discover_classes` 가 되살리고, 뒤는 별칭이 갈 곳을 잃는다. class_map 이 틀린 모양이면 전부). `jobs.idle()`·`class_lock` 안에서 돈다
    (자동 라벨링이 그 번호로 박스를 쓸 수 있다). 이름이 지금 목록과 다르면 409(다른 탭이 바꿈), 지운 뒤 classes.txt 를 다시 쓴다.
  - **변경 이력은 건드리지 않는다.** dry_run 이 그 번호의 박스가 든 이력 줄 수(`class_history_refs`)를 주고 화면이 묻기 전에 알린다 — 지운
    번호로 되돌리기는 서버가 막지만('지금 없는 클래스 번호'), 나중에 새 클래스를 더하면 그 번호를 이어받아 그 줄이 새 클래스로 되돌아온다.
  - 화면: × 는 잠금 정보가 있을 때만(옛 서버면 안 그린다)·잠기지 않은 줄에만, 줄에 마우스를 올리거나 고른 줄·키보드 포커스일 때 보인다.
    맨 끝이 아니거나 박스가 있으면(저장 전 박스 포함) 흐린 단추이고 누르면 까닭만 알린다. 누르면 줄의 클래스 고르기로 가지 않고 포커스를
    놓는다(Space 가 승인 대신 단추를 다시 누르지 않게). `removeClass` 는 저장 먼저 → dry_run → 묻기 → 지우기 → `loadState({lists:false})`
    (필터에 있던 번호면 목록도). `tests/test_class_remove.py`·`tests/test_js_classes.py`.
- **검수 서버는 다른 사이트에서 부르기를 막는다**(11-05, `server._RequestGuard` — 바깥 앱에 한 번). GET·HEAD·OPTIONS 가 아닌
  요청은 `Sec-Fetch-Site` 가 same-origin·none 이 아니거나 `Origin` 이 Host 와 다르면 403, Host 가 루프백·bind 주소가 아니면 400
  (`--host 0.0.0.0` 이면 Host 는 안 본다). 헤더 없는 요청(urllib·curl)은 통과한다. **TestClient 는 `base_url="http://127.0.0.1:7860"`**
  으로(기본 testserver 는 400). 엔드포인트의 `-> dict` 반환 주석은 지우지 말 것 — 그 덕에 결과의 NaN 이 null 로 나간다.
- **오류 응답(4xx·5xx)은 `Cache-Control: no-store` 로 나간다 (11-15, `no_cache_web` 미들웨어).** 크롬은 캐시 헤더가 없는 410 을
  기한 없이 캐시한다 — `--config` 로 하나만 띄운 시험 서버에서 '원본 파일이 사라졌습니다'(410)가 파일이 돌아온 뒤에도 그 썸네일
  주소에 남았다(같은 주소가 캐시로는 410, 캐시를 건너뛰면 200. 썸네일 주소에는 `?v=` 가 없다). 탭으로 띄운 서버는 경로가
  `/p/<이름>/api/…` 라 그 전에도 no-cache 가 붙어 있었다. 파일이 없을 때의 응답 코드를 바꾸거나 캐시 헤더를 직접 다는 길을
  만들면 `tests/test_server.py` 의 두 테스트를 볼 것.
