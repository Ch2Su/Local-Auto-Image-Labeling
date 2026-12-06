# src/autolabel — UI 조작·저장 경로에서 지킬 것

글 속의 '위·아래 …' 가 이 파일에 없는 절이면 루트 CLAUDE.md 의 절이다. **규칙만 둔다** — 날짜·검증 번호·'전에는' 경위는 그 코드의
주석·테스트·`docs/test-history.md` 에 있고, 줄이기 전 판은 `git show ddcacb8:src/autolabel/CLAUDE.md`. 사용자 문서·단축키는 README
'검수 UI 사용법'.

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
  두지 않았다**. 수치는 `health.report` 의 분할별 수와 같아야 한다(`tests/test_health_dataset.py`).
- 가중치를 '있다' 고 알리는 곳과 여는 곳은 같은 규칙으로 찾는다(`projects.weights_path` ↔ `config.pretrained_path` — `weights/<이름>` 도 본다).

## DB·저장

- **스키마 버전은 `PRAGMA user_version`(`store.SCHEMA_VERSION`).** **값을 바꾸는 새 마이그레이션은 번호를 올리고 '지금 번호 < N'
  으로 가르며, 바꾸기 전에 `copy_db` 로 사본을 뜰 것**(이름은 `_before_copy` — 같은 초에도 안 덮는다).
- **이미지 경로는 `images.path`(절대)와 `images.rel`(DB 폴더 기준, 밖이면 NULL) 둘이다.** 읽는 쪽은 path 만 읽는다. **path 를 쓰는 SQL 은
  rel 도 함께 적는다**(`rel=?` + `self.rel_path(경로)` — `tests/test_image_relpath.py`). 열 때는 `_relocate` → `_refresh_rel` 순서다
  (거꾸로 하면 DB 폴더가 옛 DB 폴더의 위가 된 때 못 찾는다). `Store` 를 여는 새 진입점도 `store.open_notes()` 를 찍을 것. **rel 은 믿지
  않는다** — DB 는 다른 PC·사람에게서 온다. 다시 찾는 것은 `_rel_target` 을 지난 자리(DB 폴더 아래, 링크를 푼 자리)뿐이다.
- **편집 버전 `images.rev` 로 두 탭·작업의 저장이 서로를 덮지 않게 한다**(DB 트리거 `store._REV_TRIGGERS` 가 올린다 — 같은지만 본다).
  화면은 `S.cur.rev` 를 박스 저장·상태 바꾸기에 싣고 다르면 409(아무것도 안 씀). 박스 저장의 409 는 그린 것을 화면에 둔 채 사람이 고를
  때까지 다시 보내지 않고, 상태의 409 는 다시 읽고 다시 누르게 한다(보지 않은 것을 승인하지 않게). rev 를 안 보내는 옛 화면·도구는 덮는다.
  **서버가 지금 이미지를 바꾼 뒤 그 화면에 머무는 새 길은 응답·다시 읽은 `rev` 를 `S.cur.rev` 로 받을 것**(지금 받는 곳: `saveBoxes`·
  `restoreEntry`·`reloadCurrentBoxes`·`syncCurrentAfterJob`·`setStatusNow`). **자동 라벨링의 대상 고르기와 '시작 때 본 값' 은
  `store.predict_snapshot` 한 읽기다** — 부르는 쪽이 id 를 먼저 고르지 말고 `run(statuses=, work_batch=)` 로.
  `tests/test_edit_version.py`·`tests/test_js_conflict.py`.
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
- **`yolo_io.image_size` 는 PIL 의 원래 `Image.open`(`plain_image_open`)으로 연다** — Ultralytics(8.4.212)가 import 때 갈아 끼운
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
- **작업 밖에서 작업 로그에 줄을 넣을 때는 `Job.say` 로**(그냥 붙이면 진행 표시줄의 다음 갱신이 지운다).
- SAM·예측 비교 모델은 모든 탭이 한 잠금이다(`segmenter._SAM_LOCK`·`predictor._LIVE_LOCK`) — `_load` 안에서 다른 탭 것은 `_unload`
  로 내린다. **거기서 `release()` 를 부르면 같은 잠금을 다시 잡아 멈춘다.**
- GPU 작업이 도는 동안 예측 비교·SAM 은 CPU 로 돈다(`jobs.gpu_busy` — 시작할 때 `server.free_gpu()` 가 모든 탭의 모델을 내린다, 함정 9).
  SAM 의 '작게 나오면 주변만 잘라 다시' 는 측정 `runs/sam_click_bench/bench.py --variant thybrid` 와 같은 규칙이다 — **고치면 둘 다**
  (segmenter.py 머리말).

## 새 프로젝트·시작 모델 바꾸기·클래스 잇기

규칙과 이유는 `classmap.py`·`projects.py` 머리말과 각 함수의 docstring, 사용법은 README '3. 새 프로젝트'. 지킬 것:
- **모델 출력 번호를 저장하지 말 것** — 예측은 그때 올린 모델의 `names` 로 잇는다. 클래스 번호를 잇는 새 길(도구 포함)도
  `build_class_map(model.names, classes, cfg.class_map)` 으로. 차량 겹침 묶음도 프로젝트 클래스 이름으로 고른다
  (`classmap.mapped_names` → `tiling.vehicle_ids`).
- 만들 때의 규칙 `plan_classes` 와 화면 `npPlan` 은 별칭 검사·별칭 하나만 남기기까지 같은 식이다 — **고치면 둘 다**
  (`tests/test_js_project.py`). 시작 모델 바꾸기의 규칙은 서버 한 곳이다(화면은 `plan` 을 물어 그대로 그린다 — JS 로 옮기지 말 것).
- **없는 파일을 Ultralytics 에 넘기지 말 것**(이름이 공식 자산이면 인터넷에서 받아 온다 — 먼저 `is_file`). 체크포인트는
  `classmap.read_model_info` 로만 읽는다(pickle 코드를 돌리지 않는다). 상대경로 가중치는 `resolve` 로 본다(`Path(cfg.base_weights)` 그대로
  보면 서버를 켠 폴더 기준이 된다).
- 설정 파일을 다시 쓰는 것은 `project.yaml` 뿐이다(config.yaml 은 주석이 지워진다 — `config_snippet` 으로 적을 내용만). 쓴 뒤
  **`cfg.raw` 를 통째로 바꿔 끼운다** — 서버의 모든 곳(작업·예측 비교·`alias_key_block`)이 같은 `Config` 를 쥔다.
- 학습한 뒤 다른 모델로 자동 라벨링하는 길은 일부러 없다 — 운영 가중치 자리를 바꾸면 학습이 끝날 때 그 파일을 덮는다
  (`trainer.promote_if_finished`).
- **시작 모델 바꾸기는 가중치 복사 → 설정 파일 → DB 클래스 → classes.txt 순서로 쓴다**(실패마다 남는 것은 `change_model` docstring).
  - 쓸 글은 무엇이든 쓰기 전에 다시 읽어 견준다(`_read_back` — 새 프로젝트도 만들기 전에. YAML 이 다르게 읽으면 클래스·모델 클래스
    (`class_map` 의 키 — 이름 검사를 안 거쳐 여기서만 걸린다)·시작 모델 경로 중 어느 것인지 말한다). 새 이름은 `classmap.name_problem`
    (NEL·LS·PS 까지) ↔ 화면 `ctl` **고치면 둘 다**. 화면의 앞뒤 빈칸 떼기 `npStrip` 은 서버 `str.strip()` 과 같은 글자다(JS `trim()` 과는
    여섯 글자가 다르다), 글자 수는 코드 포인트로.
  - 가중치 사본은 내용만(`_copy_bytes` = `shutil.copyfile` — `copy2` 는 읽기 전용·macOS 잠금 플래그까지 옮겨 실패한 바꾸기가 사본을 못
    치운다). 설정이 옛것인 채 실패하면 이번에 **새로 만든** 사본만 지운다(`drop_copy`).
  - DB 쓰기는 늘 부르고(앞에서 읽은 목록은 복사하는 동안 낡는다) `set_classes(refuse_rename=True)` — 그새 바꿀 번호에 다른 이름이 들었으면
    `ClassesChanged` → 설정 파일을 되돌리고 409. **되돌리기는 디스크의 설정이 이번에 쓴 바이트 그대로일 때만.** DB 를 쓴 뒤로는 예외로
    끝내지 않는다(`cfg.raw` 는 쓴 글로, classes.txt 는 경고).
  - DB 쓰기와 되돌리기가 둘 다 실패하면 **서버를 켤 때(하루 사본 뒤)와 `labeler.py label` 앞에서 `ingest.heal_config_classes` 가 설정에만
    있는 뒤쪽 클래스를 DB 에 붙인다**(앞부분이 글자 그대로 다르면 덮지 않고 경고만 — `class_front_problem`. 같은 이름 두 번·DB 번호의 빈
    자리·이름 목록이 아닌 설정도 붙이지 않고 말한다. 켤 때 맞추기가 예외를 내도 서버는 켠다 — `tests/test_project_classes.py`). 그때 폴더
    스캔을 무턱대고 권하지 말 것 — **DB 의 그 번호 이름을 설정의 이름으로 덮는 것은 폴더 스캔뿐이다**(영상 캡처·이미지 넣기는
    `ingest` 의 `rename_classes`·`set_classes(refuse_rename=True)` 로 덮지 않는다).
- **설정의 classes 를 읽는 곳(패키지와 tools/)은 모두 `ingest.config_classes` 로** — `cfg.get("classes") or []` 처럼 읽지 말 것(숫자면 서버가
  안 켜지고, 글자면 한 글자씩 클래스 이름이 된다). 이름 목록이 아니면 None — 판정과 까닭은 `class_list_problem` 한 곳, 알릴 글은
  `classes_problem`(tools/ 의 `import_proposals`·`merge_class`·`track_eval`·`auto_capture` 도). 지우기 잠금 `server.class_locked` 도 같은
  `listed_names`·`classes_problem(cfg, raw)`. `projects._read_back` 만 따로다(쓰려는 글을 견주는 것). 이름은 `classmap.norm` 으로 견준다 —
  대소문자·앞뒤 빈칸만 다른 것도 같은 이름이다(모델 예측·시드 COCO 가 그렇게 잇는다).
- **`store.set_classes` 는 UNIQUE(name) 에 걸릴 쓰기를 하지 않고 `ClassNameClash`(`.problem`)를 낸다**(쓸 목록에 같은 이름 두 번, 또는 목록
  뒤에 그대로 둘 줄과 같은 이름 — 번호 빈자리 검사 뒤·`refuse_rename` 앞). **`set_classes` 를 부르는 새 길도 이것을 잡을 것** — 안 잡으면
  `sqlite3.IntegrityError` 로 스캔이 미라벨까지 한 장도 못 넣는다(지금: `_write_listed` 경고·`_ingest_coco` 는 `_count_coco`·
  `append_config_classes` 는 []·`change_model` 은 `ConfigChanged`). 이 쓰기가 만들지 않는 겹침(DB 에 이미 있는 'car'·'Car')은 막지 않고,
  `drop_extra` 가 지울 줄은 견주지 않는다(이유는 docstring). `store.add_class` 도 같다(서버 409·`tools/import_proposals.py` — 서버의
  `class_name_block` 을 안 거친다). 고칠 것 글은 `store.SAME_NAME_FIX` 한 곳(= `ingest.class_list_problem`). 설정의 classes·시드 COCO
  카테고리는 `ingest._same_names` 로 먼저, classes.txt 는 `_name_clash` 만 거친다. `_write_listed(store, names, source)` 의 경고는 목록을 읽은
  곳을 말한다. 시작 모델 바꾸기가 그런 DB 의 목록을 설정에 적으면 다음에 켤 때 그 classes 를 받지 않는다(고치지 않았다).
- **`config_snippet` 의 classes 줄은 YAML 로**(`yaml.safe_dump` — 'no'·'1' 은 따옴표), 꼴은 그 파일을 따른다(`_classes_snippet`·
  `_file_classes` — `yaml.compose` 의 `SequenceNode.flow_style`: 블록 목록이면 `#   - 이름`, 그 밖은 `#   classes: [...]`. 앵커·태그는 그
  줄에, 별칭에는 안 적는다. 항목에 앵커가 있으면 바꿀 줄 없이 더할 이름만 — 앵커를 지우면 설정 전체를 못 읽는다). 손으로 쓰는 설정의
  조각 끝에는 새 번호를 이미 쓰는 박스를 `# 주의:` 줄로 적는다(`projects.adopt_note` — heal 이 묻지 않고 붙이는 길이라).
- 복사가 끊겨 남은 `start_<sha 앞 12자>.pt.tmp` 는 켤 때와 바꾸기 앞(`_change_lock` 안)에서 `projects.sweep_stale_copies` 가 지운다 —
  **이름 전체가 그 꼴인 일반 파일이고 한 시간(`STALE_COPY_AGE`) 넘게 안 바뀐 것만.** 치우기를 못 해도(설정의 `model.weights` 가 경로 글자가
  아니어도) 서버는 켜고, 경고는 고칠 것과 안 되는 것을 말하며, 가중치 목록(`weight_candidates`)은 그 프로젝트의 운영 가중치만 뺀다.

## 클래스 목록 — 더하기·지우기·번호

규칙과 까닭은 `store.py` 의 `remove_last_class`·`class_numbering_problem`·`boxes_from_class`·`adopt_info`·`_adopt_check`, `ingest.py` 의
`_count_coco`·`_seed_count_index` docstring. 지킬 것:
- **클래스 지우기(`POST /api/classes/remove` → `store.remove_last_class`)는 맨 끝·박스가 하나도 없는 클래스만**(가운데를 빼면 번호가
  밀린다). 설정의 `classes` 에 적힌 것과 `class_map` 이 받아 오는 것은 잠근다(`class_locked`) — **켤 때 읽은 `cfg.raw` 와 디스크를 다시 읽은
  것(`disk_config`) 둘 다 본다**(다른 서버의 시작 모델 바꾸기가 적은 클래스). 못 읽으면(깨진 YAML·'이름: 값' 꼴 아님 — `[]`·`false` 도,
  `Config.load` 는 {} 로 읽는다·UTF-8 아님) 409, `classes` 가 이름 목록이 아니면(`ingest.listed_names`) 전부 잠근다. `jobs.idle()`·
  `class_lock` 안에서 돌고, 미리 보기도 같은 트랜잭션 확인을 거친다(`remove_last_class(dry_run=True)`).
- **classes 표의 번호(idx)에 빈 자리가 있으면** 더하기·지우기(미리 보기 포함)·클래스를 붙이는 시작 모델 바꾸기·켤 때 맞추기·시드 COCO
  넣기는 까닭(빈 번호·하루 사본·고치는 SQL)을 말하고 아무것도 안 바꾼다(`store.class_numbering_problem`·`ClassNumbering`). **`set_classes`
  도 트랜잭션 안에서 줄을 바꿀 쓰기를 막는다**(폴더 스캔은 경고 후 계속, `PUT /api/classes` 는 409 — 빈 자리를 메우면 뒤 클래스의 번호가
  옮겨 간다). 줄이는 쓰기(`drop_extra`)는 빈 자리가 목록 뒤여도 막는다. `PUT /api/classes` 는 빈 자리를 박스 검사보다 먼저 본다. 빈 번호는
  셈으로 센다(0 부터 늘어놓지 않는다).
- 시드 COCO 넣기는 **넣을 새 시드가 있을 때만**(넣는 길과 같이 거른다), 목록을 쓰기 **전에** 멈춘다 — 그 스캔이 통째로(영상 캡처·이미지
  넣기의 미라벨도). 없거나 다 넣은 스캔은 멈추지 않고 시드 보고를 채운다(`_count_coco`). 받을 카테고리는 쓸 목록의 **어림**이고
  (`_seed_count_index`) 목록 밖 카테고리는 좌표를 읽기 전에 버린다.
- **박스 셈** — 그 번호와 그 뒤 번호(목록 밖 번호도), 미리 보기도 진짜 지우기(`cls >= 번호`)와 같은 셈이다(`store.boxes_from_class`
  — boxes 표 그대로). `max_class_id` 는 첫 스캔의 임시 이름(`discover_classes` 의 `class_N`)에만.
- 목록 줄이기를 막을 때는 쓰기 트랜잭션과 같은 셈으로 말한다(`shrink_why` → `boxes_from_class`, 머리는 줄이는 요청과 그 밖이 다르다 —
  `list_change_words`). **막는 글이 가리키는 자리에서 그 박스가 실제로 보여야 한다** — 목록 밖 번호는 이미지 id 로 말한다
  (`store.images_with_boxes_from` — 앞 20장과 남은 장수, 'id 로 열기' 는 휴지통도 연다). 데이터 점검의 클래스 줄은 서버의 `listed` 로 가린다(`hcOpenClass`).
- 클래스 더하기(`store.add_class`)는 MAX(idx)+1 읽기와 넣기를 한 `BEGIN IMMEDIATE` 에서 한다.
- **새 번호를 이미 쓰는 박스는 묻지 않고 새 클래스에 넘기지 않는다** — 클래스 더하기(`POST /api/classes`)·목록 늘리기(`PUT`)는 같은 쓰기
  트랜잭션에서 그 번호의 박스(목록 밖 번호 — 휴지통 포함)가 있으면 아무것도 바꾸지 않고 409 +
  `adopt`({total, images, ids, boxes:[{index, name, n}]} — `server.adopt_reply`·`store.adopt_info`, `store.ClassAdopts` — `add_class`·
  `set_classes` 의 `adopt=False`). 요청에 번호별 수 `adopt: {"<번호>": n}` 을 실으면 센 수가 꼭 같을 때만 더하고, 다르면 지금 수로 다시
  409(글 앞에 '확인한 뒤 그새 박스가 바뀌어 더하(바꾸)지 않았습니다(확인한 수: …) — '). `adopt: true` 는 422 다(`store._adopt_check`).
  - 화면(`addClass`)은 수를 들어 confirm 하고 그 수를 실어 다시 보내며, 다시 409 면 새 수로 다시 묻는다. 끝날 때까지 다시 누른 것은
    버린다(`S.classAdding`). `PUT /api/classes` 는 화면이 안 부르니 API 쪽이 `adopt` 를 받아 다시 보낸다. `tools/import_proposals.py` 는
    `--adopt-boxes 8=3,9=1`(tools/CLAUDE.md).
  - store 의 기본은 `adopt=True` — 폴더 스캔·켤 때 맞추기·시드 COCO 잇기·heal·discover_classes 는 잃은 이름을 되살리는 복구 길이라(루트
    함정 12) 묻지 않는다.
  - **시작 모델 바꾸기도 묻는다** — 미리 보기(`projects.plan_change`)의 `adopt` 가 같은 꼴(없으면 {})이고, 확인 창(`web/project.js` 의
    `mcApply`)이 그 박스를 말한 뒤 PUT /api/model 에 `adopt: {"<번호>": n}` 을 싣는다. `change_model` 은 가중치를 해시·복사하기 전과 DB 쓰기
    트랜잭션(`set_classes(refuse_rename=True, adopt=…)`) 두 번 보고, 다르면 `projects.ModelAdopts` → 409 + adopt(설정을 옛 바이트로 되돌리고
    복사한 가중치를 지운 뒤 — 되돌리지 못했으면(ConfigChanged·ConfigWriteFailed) 설정의 classes 를 손으로 고치라는 글).
- **변경 이력은 건드리지 않는다** — 지운 번호를 새 클래스가 이어받으면 그 번호의 이력 줄이 새 클래스로 되돌아온다(dry_run 의
  `class_history_refs` 로 화면이 미리 알린다). `tests/test_class_remove.py`·`tests/test_js_classes.py`.
- **서버가 클래스 번호를 쓰는 저장은 그 쓰기 트랜잭션 안에서 번호가 지금 목록에 있는지 본다** — 박스 저장·변경 내역 되돌리기·같은 자리
  일괄 수정(받는 클래스)은 `set_boxes_rev(check_classes=True)`·`set_class_bulk`(→ `UnknownClass`, 400), 목록 줄이기는
  `set_classes(refuse_used=True)`(→ `ClassInUse`), 시작 모델 바꾸기·켤 때 맞추기는 `set_classes(refuse_rename=True)`(→ `ClassesChanged`),
  자동 라벨링(`store.apply_prediction`)은 그 장을 '바뀐 장' 으로 넘긴다. 서버 안의 지우기·목록 바꾸기는 `jobs.idle()` 안이다(`jobs`·
  `class_lock` 은 이 프로세스 안의 잠금). **도구의 `set_boxes`·`ingest_batch` 는 보지 않는다** — 시드 COCO 넣기만
  `ingest_batch(check_classes={번호: 이름})` 로 번호와 이름까지 본다(`UnknownClass`·`ClassesChanged`). **서버에 클래스 번호를 쓰는 새 길도
  트랜잭션 안에서 볼 것.** 다른 탭이 지우고 같은 번호로 새 클래스를 더했으면 옛 목록을 든 탭의 저장은 막지 못한다(저장에 이름을 싣지 않는다).
- `classes.txt` 를 못 써도 클래스 바꾸기는 성공이다(DB 가 기준) — 서버의 더하기·지우기·목록 바꾸기와 `projects.change_model` 은
  `config.write_classes_txt` 로 쓰고 못 쓰면(`data.classes_txt` 가 경로가 아니어도) 응답의 `warning`. `create_project`·
  `ingest.discover_classes`·`tools/merge_class.py` 는 직접 쓰고 못 쓰면 멈춘다. 내보내기의 `classes.txt` 는 다른 파일이다.
- **화면의 클래스 목록**: 지우기는 다시 누른 것을 버리고(`S.classRemoving`) 서버가 준 새 목록을 바로 그린다. 없어진 번호는 클래스 필터와
  `S.listAt` 에서 함께 뺀다(`dropGoneClasses` — `loadState` 와 지운 뒤 다시 받기 실패 둘 다). **`S.classes` 를 바꾸는 곳은 바꾸기 전 목록을
  넘겨 `dropGoneClasses(old)`**(이름이 바뀐 번호도 없어진 것, 이 탭이 몰랐던 번호는 그대로 — 규칙은 `classGone` 하나, `liveFilters` 도
  쓴다). 자동으로 뺀 때는 알리기만 하고 목록은 다시 받지 않는다(`noteGoneClasses`). 앞 필터로 되돌리는 길(`hcOpenFiltered`·`workOpen`)은
  `liveFilters(prev, 그때의 S.classes)` 로(`setFilters` 는 빼지 않는다 — 데이터 점검이 건 이 탭이 모르는 번호). 목록 밖 클래스는 박스를
  골라도 고른 클래스가 되지 않는다(`selectBox`). `×` 는 `opacity`·`pointer-events` 로 숨긴다(`visibility: hidden` 이면 Tab 이 안 닿는다) —
  줄 hover·고른 줄·`:focus-within` 에서 보인다.
- **클래스 칸의 수(`store.class_box_counts`)는 가릴 영역이 반 이상 덮은 박스를 빼고 `masked` 로 따로 센다**(`/api/state` 의 `class_boxes`
  를 읽는 `tools/auto_capture.py` 의 가중도 그 뜻 — 전부가 필요하면 `drop_masked=False`). 판정은 이미지별 (rev, updated_at, 박스·영역 줄
  수)로 캐시한다(`_hidden_counts`·`_hidden_fits` — 앱 밖의 `INSERT OR REPLACE` 를 견딘다) — **rev 를 올리지 않고 박스·영역을 바꾸는 길을
  만들지 말 것.** 다시 재는 SQL·덮는 몫은 잠금 **밖에서** 한다. 화면 '현재' 는 `classRowInfo` 가 같은 판정
  (`maskCover ≥ MASK_DROP`) — 고치면 둘 다. 왼쪽 필터 칸의 수(`renderClassFilter`)는 `total + masked`.

## 앱 밖에서 쓴 줄 — DB 무결성(스키마 4)

`integrity.py` — 설계는 docs/db-integrity-design.md(사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위 D1·D3·D5). **DB 트리거가 앱 밖
sqlite3 의 쓰기까지 막고, 열 때 한 번 검사한다** — 그래서 store·health·split·export·trainer·도구는 그런 줄이 없다고 보고 쓴다.
- 막는 것: 정수가 아닌 클래스 번호·유한한 숫자가 아닌 박스 좌표(D1 — inf 도), 이미지 행이 없는 박스·영역(D3 — 외래 키를 끈 연결이 images 를 지워도
  `gone_images` 가 함께 지운다. id 바꾸기는 `SET rowid=…` 도 막는다 — 트리거에 열 목록을 달지 말 것), 못 읽는 가릴 영역(D5 — 좌표·`poly`
  JSON, 꼭짓점은 float 범위의 유한한 수 — 400자리 정수·1e999 는 json_type 을 지나도 `masks.from_row` 의 float() 가 멈춘다. 앱 밖에서 쓴
  BLOB·빈 글자 poly 는 from_row 가 읽더라도 손상으로 센다). 두 가지에 걸린 줄은 앞의 키에만 센다. 클래스 번호의 빈 자리(D2)·목록 밖
  번호(D4)는 여기서 보지 않는다(위 '클래스 목록').
- 손상이 있으면 `Store` 는 아무것도 쓰기 전에 `integrity.DamagedDB`(무엇이 몇 개·이미지 id·고치는 명령). **sqlite3 로 DB 를 직접 읽는
  도구는 `integrity.open_readonly` 로 열 것**(같은 검사 — 읽기 전용 사본은 스키마를 올릴 수 없다). 도구는 `DamagedDB` 를 잡아 글만 찍고
  멈춘다(traceback 없이 — `tests/test_tools_edges.py` 의 `TOOL_RUNS`, 새 도구는 거기에 더할 것). 사본에서 셈하는 도구는 **사본을 뜨기 전에
  원본을** 볼 것 — 사본에서 걸리면 알림이 지워질 임시 경로를 가리킨다. 여러 프로젝트를 띄우는 서버(`create_multi_app`)는 손상된 프로젝트만
  빼고 `[경고]` 를 찍는다(모두 손상이면 멈춘다).
- 고치기는 `labeler.py repair`(보기만, `--apply` 면 `backups/<이름>_before_repair_<시각>.db` 사본과 지운 줄의 `.txt` 를 남기고 지운다 —
  변경 이력을 거치지 않는다).
- **지키지 않는 것**: 앱이 켜져 있는 동안 밖에서 트리거까지 지운 뒤의 쓰기, images 를 `INSERT OR REPLACE` 로 바꾼 것(DELETE 트리거가 안
  돈다) — 둘 다 다음에 열 때 잡힌다. NaN 은 SQLite 가 NULL 로 넣어 NOT NULL 에 걸린다. 수의 범위는 `integrity._finite`(BETWEEN)로 본다 —
  **abs() 를 쓰지 말 것**(abs(-9223372036854775808) 은 SQLite 오류라 트리거가 멀쩡한 줄을 막고 열 때 검사가 멈춘다). 검사·repair 는 깨진
  UTF-8 글자도 읽어야 한다 — 고르는 image_id 는 정수만, repair 의 기록은 `text_factory = bytes` 로 읽어 `raw_text_hex` 로 적는다.
  `create_multi_app` 이 손상으로 뺀 프로젝트도 새 프로젝트 이름 겹침 검사(`name_taken`)에는 든다(`known`).
- 트리거 정의는 `integrity._TRIGGER_DEFS` 한 곳이다 — `Store` 가 열 때마다 `integrity.install` 로 없는 것은 만들고 **정의가 다른 것은 바꿔
  단다**(행은 그대로라 사본·스키마 번호가 필요 없다). 트리거를 더하거나 빼면 `store.needs_integrity_migration`·`SCHEMA_VERSION` 도 볼 것
  (`tests/test_integrity.py`·`tests/test_schema_version.py`).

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
  `--left-eff`(clamp)가 창 폭에 맞춰 줄인다(가운데 420px·오른쪽 270px 은 남김, 250~900px). 창 크기 이벤트에 기대지 말 것(에뮬레이션으로
  창을 줄이면 resize 이벤트가 없다). 이미지 보기에서는 늘 250px 다. 왼쪽 칸 폭을 다른 곳에 숫자로 박지 말 것.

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

## 가릴 영역

`masks.py` — 규칙·이유는 그 머리말. 무엇을 덮는지는 docs/label-rules.md 한 곳이다(기준을 바꾸면 거기와 화면 문구 `index.html`·`app.js`
를 볼 것). DB `masks` 표에만 있고 원본 그림은 그대로다. 박스가 빠지는가(`masks.drops`)·칠하는가(`masks.paints`)는 masks.py 한 곳 —
다른 곳에 따로 적지 말 것(trainer·export·health 가 함께 쓴다 — `tests/test_health_dataset.py` 가 진짜 학습 세트·내보내기의 라벨 줄 수와 견준다).
- 저장(PUT boxes)의 `masks` 는 **그 화면에서 영역을 손댄 뒤로만** 싣는다(`S.masksTouched` — 안 실으면 서버가 그대로 둔다).
- 덮는 몫 `masks.covered` ↔ `app.js maskCover`(다각형이 걸리면 `_slab_union` ↔ `maskSlabs`, 연산 순서까지)·같은 자리 `same_rect` ↔
  `sameRect`·`SAME` ↔ `MASK_SAME`·한도 `MAX_MASKS`(500) ↔ `MASK_MAX`·`MAX_POINTS`(100) ↔ `MASK_MAX_PTS`·다각형 넓이 `masks.poly_area` ↔
  `polyAreaPx`(홀짝 규칙)는 **고치면 둘 다**(`tests/test_js_parity.py`). 분할 비율이 0 인 val 은 test 처럼 뺀다 — `split._ratios` ↔
  `health.used_splits` 를 같게. 화면은 그릴 때마다 박스마다 부른다 — '칸마다 모든 영역 견주기'(영역 수의 세제곱)를 되살리지 말 것.
- 다각형은 DB `masks.poly` 열(꼭짓점 JSON)이고 x1·y1·x2·y2 는 바깥 사각형이다. **`masks` 를 SQL 로 바로 읽는 새 코드는 poly 도 읽을
  것**(안 읽으면 바깥 사각형으로 칠한다 — `runs/compare_1118_pretrain/make_extra.py` 가 그렇고, 옛 코드로 그 장의 영역을 다시 저장하면
  다각형이 바깥 사각형으로 바뀐다). 다각형의 안은 홀짝 규칙(칠하기·그림·고르기 모두), 칠하기는 픽셀 중심이 안이면. 화면은 꼭짓점을
  받은 값 그대로 든다({cx, cy, w, h} 로 오가지 않는다). 옮기기는 처음 꼭짓점(`drag.p0`)에서 옮긴 만큼으로 센다(끝자리 잡음이 안 쌓이게).
- **그리는 동안(다각형 `S.poly`·영역 사각형 끌기 — `panDrawing`) 승인·넘기기는 막는다**(`polyKey`·`rectKey`·`setStatus` — 덮으려던
  자리 없이 학습에 들어가지 않게). Q·E·T 는 **키만** 막는다(버튼은 그대로). 다른 이미지·모드로 가면 그리던 다각형을 버린다
  (`polyCancel`). `polyTooSmall` 은 서버 `clean` 보다 넉넉하다(화면에 남은 것이 저장에서 조용히 빠지지 않게).
- 그리는 중의 W·A·S·D 화면 이동(`panKeyDown`·`panFrame`): 누르기 시작한 키는 뗄 때까지 `PAN.keys` 에 남아 반복 입력을 버린다(닫은
  뒤 W·A·D 로 새지 않게). 누르고 있음을 기억하므로 **keyup(`panKeyUp`)과 창 blur(`panStop`) 둘 다** 놓는다 — 그 처리기를 고치면 이
  둘을 지킬 것. 사각형 미리 보기는 화면만 옮겨도 다시 그려야 해서 `draw()` 안의 `drawRectDraft` 가 그린다. 새 박스(B)·SAM 범위(C)
  끌기에는 넣지 않았다(넣으려면 `rectDrawing` 의 `drag.mask` 조건). `tests/test_js_pan.py`.
- 서버를 다시 켜기 전에 페이지만 새로 고치면 새 app.js 가 옛 서버에 붙는다 — 다각형은 `/api/images/{id}` 의 `mask_poly` 가 참일 때만 쓴다.
- 템플릿(DB `mask_templates`)은 적용하면 이미지의 `masks` 로 **복사**된다. 여러 장 적용(`store.apply_mask_template`)은 일괄 수정 묶음으로
  되돌린다 — `revert_batch` 는 영역만 바꾼 줄이면 지금 박스를 그대로 두고 영역만 되돌린다. **비율은 장마다 파일을 열어 EXIF 회전을
  적용한 크기로 본다**(`_display_ratio` — DB 의 원시 비율로 보면 돌려 보는 사진에 영역이 엉뚱한 자리로 간다).
- **내보내기도 가릴 영역이 있는 그림을 못 읽으면 어느 장인지 말하고 멈춘다**(학습 세트와 같다, `masks.UNREADABLE`). 라벨만 내보낼 때도
  test 의 반 이상 덮인 박스는 빼고 `ignore/` 그림을 쓴다 — train·val 처럼 DB 박스 그대로 두자는 리뷰 제안은 받지 않았다(같은 test 가
  내보낸 방식에 따라 다른 정답으로 채점된다).

## 예측 비교·타일

- **예측 비교(P)** 는 운영 가중치로 한 장 추론만 하고 DB 에 쓰지 않는다. 비교 규칙은 브라우저 `computeFindings` 와 `tools/label_qa.py`
  의 `analyze_image` 가 같다(예측 하한만 다르다 — label_qa 0.10, P 는 `predict.conf`) — **고치면 둘 다**. 모델이 모르는 클래스의 라벨과
  영역이 반 이상 덮은 자리는 둘 다 견주지 않는다. **자동 라벨링(`AutoLabeler`)은 예열하지 않는다** — 첫 추론이 CUDA 초기화로 길어지면
  NMS 시간 제한에 걸려 검출이 'NMS time limit exceeded' 경고만 남기고 잘릴 수 있다(한 번 봤고 조건은 모른다).
- **타일 추론(`tiling.py` — 운영 조합·문턱·측정은 그 머리말과 docs/experiments.md '타일 추론'·'통째 1280 + 작은 박스만 타일')** 은 자동
  라벨링의 선택지다. **`tools/test_tiles.py` 와 같은 함수를 쓴다** — 고치면 측정도 바뀐다. 그림은 `ultralytics.utils.patches.imread`
  (Ultralytics 가 경로로 읽을 때와 같은 함수)로 읽는다. 예측 비교(P)는 통째 그대로다.
  - 조각 박스의 확대 확인(`zoom_conf`, `predict.tiles.verify_px`)은 **통째가 낸 박스에는 걸지 않는다**(1280 으로 학습한 모델에서 통째의
    진짜 작은 박스를 버렸다 — 넓히자고 권하지 말 것). 남은 박스의 좌표·신뢰도·클래스는 조각이 낸 그대로다.
  - **`detect` 에 설정을 `**` 로 넘기는 측정 스크립트는 새 키를 받으면 뜻이 바뀐다** — 옛 측정(`runs/tile_size_1202/tile_size_eval.py`·
    `photos_eval.py`·`runs/compare_1118_pretrain/tile_eval.py`)은 `verify_px: 0` 으로 묶어 두었다. 제품과 측정이 같은 박스를 내는지는
    `runs/tile_size_1202/photos_variants.py --check`.
  - 차량 클래스끼리는 클래스가 달라도 `class_iou` 이상 겹치면 하나만 남긴다(타일 `merge_cross`, 통째 `tiling.cross_class_keep` — 같은
    클래스 NMS 는 하지 않는다). **차량 클래스를 더하면 `VEHICLES` 에 넣을 것**(사람·탈것·라바콘은 묶지 않는다). 두 모드 모두 묶음에는
    프로젝트 클래스로 옮겨지는 차량 클래스만 넣는다(타일은 `detect(names=)`). 예측 비교(P)·label_qa 는 걸지 않는다(모델이 낸 그대로
    견준다). 통째 정리에는 `model_version` 표시가 없다 — 11-20 이후 통째로 라벨링한 이미지는 정리된 것이다.
    `tests/test_tiling.py`·`tests/test_predictor.py`.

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
    없는 파일을 가리키는 때가 없게**(그러면 정리 뒤의 prune 이 그 행을 라벨째 지운다). 둘 다 작업 큐에서 돈다.
  - **카메라 키를 바꾸면 넣기 전인 캡처·올리기 세션도 넣기 잠금 안에서 새 키로 간다**(`server._rename_sessions`·`upman.rename_camera`),
    올리기 묶음이 고른 카메라는 지울 수 없다(`upman.using` — 409). 카메라를 고른 채 기다리는 새 세션 종류를 만들면 두 곳에 넣을 것.
  - 카메라를 고르는 칸을 새로 만들면 `camLabel`(`키 · 장소 (꼬리)`)을 쓸 것. **장소는 화면에만 쓴다** — 서버 로그·git 에 넣지 않는다
    (테스트의 장소는 지어낸 것).

## 데이터 점검

`health.py`·`web/health.js` — 무엇을 어떻게 세는지는 health.py 머리말, 사용법은 README '데이터 점검'. **읽기만 한다**
(`store.health_snapshot` 한 읽기 트랜잭션, 파일은 열지 않는다).
- 덮인 몫은 한 요청에 한 번만, 필요한 박스만 잰다 — **히트맵 요청을 새로 만들면 수치 요청과 따로 재게 하지 말 것.**
- **화면에 서버의 값을 따로 적지 말 것** — 박스 크기 칸 이름·'32px 미만' 도 `size_bins.edges` 로 만든다. '눈여겨볼 것'(`_notes`)에는
  숫자로 확인되는 것만 넣는다(많다·적다 같은 판단은 넣지 말 것).
- 눌러 넘기기의 상태 칸은 서버가 준 `list_status`(범위 all → 목록의 `live`, `all` 이 아니다)로 맞춘다. **`_list_where` 와
  `health_snapshot` 의 WHERE 는 같은 이미지를 줘야 한다**(`tests/test_health.py`). 넘기는 길은 기다리는 동안 다른 보기로 갔거나 다시
  받기 시작했으면 버리고, 목록을 못 받으면 필터를 되돌린다(`tests/test_js_health.py`).
- 데이터 점검은 키를 쓰지 않는다(`VIEWS` 표에 `key` 없음). **수치의 뜻을 바꾸면 health.py 머리말·README·화면 문구(index.html 의
  `title`)를 함께 고칠 것.**

## 작업 배치·웹 이미지 넣기

`workbatch.py`·`upload.py`·`web/work.js` — 무엇·언제 생기는지는 workbatch.py 머리말, 사용법은 README '작업 배치'.
- DB 의 표·열은 `Store` 가 열 때 더한다(직전 사본 — 루트 'UI 조작'). 배치는 라벨이 아니다 — **`set_work_batch` 는 `updated_at`·변경
  이력·편집 버전을 건드리지 않는다**(자동 라벨링의 (상태, 편집 버전) 확인).
- **'데이터셋' 은 여전히 `approved` 하나다** — 학습·분할·내보내기·데이터 점검·`tools/` 가 approved 만 읽으니 그 뜻을 바꾸지 말 것.
  `reviewed`('검수 끝')를 올리는 길은 배치의 '데이터셋에 추가'(`store.add_reviewed_to_dataset` — **그 배치의 reviewed 만**) 하나다.
  **검수 대기·미라벨을 한꺼번에 올리는 길을 만들지 말 것.** `setStatus` 는 승인 전 확인을 **먼저** 하고 그 뒤에 `approveTarget` 으로 갈
  상태를 정한다(순서를 바꾸면 `tests/test_js_work.py` 가 실패한다). reviewed 는 `label --all` 의 대상이 아니다. 서버의 `/status` 는
  어느 상태든 받는다(막는 것은 화면). 상태를 고르는 새 코드는 reviewed 를 볼 것.
- **`ingest` 를 부르는 새 길은 `workbatch.ingest_as_batch` 로**(그냥 부르면 배치 없음). `tools/import_*` 는 배치 없음이다 — 묶는 것은
  `tools/work_batch.py`.
- 배치 자동 라벨링(`POST /api/jobs/predict {work_batch}`)은 **빈 목록이면 빈 목록 그대로** 넘긴다(None 이면 `AutoLabeler.run` 이 미라벨
  전부를 돈다).
- 배치 열기(`workOpen`)는 `hcOpenFiltered` 와 같은 약속이다(저장 먼저 · 못 받으면 필터 되돌리기 · 받는 사이 다른 보기로 갔으면 끌고
  오지 않기). `/api/images/{id}` 의 `work` 는 `store.work_batch_brief`(장수를 세지 않는다 — 이미지를 열 때마다 부른다).
- **웹 이미지 넣기(`upload.py` — 흐름·약속은 그 머리말)**: 넣기 전에는 unlabeled 에 아무것도 없다. 받는 확장자는 `IMG_EXTS` — 화면
  `upExtOk`·`WK_EXTS` 와 같아야 한다(`tests/test_js_work.py`). 넣기는 `capman.commit_lock` → `ingest_lock` 순서·`_capture_blocker` 를
  따른다. 자리를 잡은(`reserve`) 쪽은 **어떻게 끝나든 `accept` 나 `reject` 를 부른다**(안 부르면 그 이름이 '받는 중' 으로 남아 묶음을
  넣을 수 없다). 넣을 목록은 `committing` 으로 바꾸는 그 잠금 안에서 뜬다. 넣기를 기다리는 묶음의 새 키(`UploadManager.waiting_keys()`)는
  자동 카메라 번호가 피한다 — `vid-NN` 을 새로 잡는 길도 그것을 넘길 것. `tests/test_upload.py`.
