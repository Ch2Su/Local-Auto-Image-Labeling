# src/autolabel — 저장 경로·서버에서 지킬 것

글 속의 '위·아래 …' 가 이 파일에 없는 절이면 루트 CLAUDE.md 의 절이다. **지킬 것만 둔다** — 어떻게 도는지·왜 그런지는 그 코드의
머리말·주석·테스트에, 날짜·경위는 `docs/test-history.md` 에 있다(고치기 전에 그 파일 머리말부터 읽을 것). 줄이기 전 판은
`git show 33bd00f:src/autolabel/CLAUDE.md`(그보다 앞은 `33d9ed5`·`ddcacb8`). 사용자 문서·단축키는 README '검수 UI 사용법'. **함께 볼 곳**:
- 화면(`web/*.js`·`index.html`·`style.css`) — `src/autolabel/web/CLAUDE.md`(그 폴더를 다루면 함께 읽힌다).
- 클래스 목록·새 프로젝트·시작 모델 바꾸기·클래스 번호 잇기를 고칠 때 — **`docs/rules/classes.md` 를 먼저 읽을 것**.
- 영상 캡처·카메라 등록/고치기/지우기/키 바꾸기/옮기기를 고칠 때 — **`docs/rules/capture.md` 를 먼저 읽을 것**.

## 자리·환경

- **자리(설정·데이터 기준·화면 파일·소스 저장소)는 `paths.py` 의 `APP` 한 곳에서 정한다** — 패키지에서 `__file__` 로 자리를 새로
  구하지 말 것(`tests/test_paths.py`).
- **처음 실행**(`firstrun.py` — `cli.main` 이 `--config` 없는 명령에서만 부른다): 사용자 데이터 폴더에 config.yaml 이 없고 그 폴더가
  비었으면(또는 없으면) `defaults/` 의 config.yaml·projects.yaml 을 옮겨 쓴다(옆 이름에 다 쓴 뒤 없을 때만 놓는다 — `firstrun._publish`).
  개발 모드의 저장소·비어 있지 않은 폴더에는 쓰지 않는다.
  **`config.yaml` 에 키를 더하거나 학습·추론 값을 바꾸면 `defaults/config.yaml` 도**(`tests/test_firstrun.py` 가 견준다 — 다른 것은 데이터
  자리·출발 가중치(`model.base` — 개발 설정의 것은 git 밖의 파일이라 기본 설정은 COCO)·장치·WSL 뿐).
- **`wsl_train` 을 맨 위에서 import 하지 말 것** — WSL 학습은 Windows 의 선택 기능이라 서버는 WSL 요청이 올 때만 불러 온다
  (`server._wsl`, `tests/test_wsl_optional.py`). 서버가 켜질 때 부르는 모듈(`projects` 등)도 — WSL 기본 이름은 `config.WSL_DEFAULT_*` 에 둔다.
- **장치는 `cfg.device` 로 읽고 정하는 곳은 `devices.py` 하나다** — `torch.cuda.is_available()` 을 따로 부르지 말 것. 사람이 적은
  장치는 CUDA 가 없어도 바꾸지 않고, `auto` 는 MPS 를 고르지 않는다(사용자 결정 — devices.py 머리말).
- **출발 가중치(`model.base`)가 없으면 세트를 만들기(분할을 DB 에 쓰기) 전에 멈춘다** — 새 학습과 가중치를 여는 새 길은
  `Config.check_base_weights` 를 먼저 부를 것(받아 올 수 있는 공식 이름은 지나간다 — `config._OFFICIAL` 에 적은 계열만이니 Ultralytics 를
  올리면 새 계열을 더할 것, `tests/test_start_weights.py`). 없는 경로를
  `weights/<같은 이름>` 으로 대신하지 않는다 — 거기서 찾는 것은 이름만 적었을 때뿐이다(`config.pretrained_path`).
- 학습 세트는 옆 폴더(`<dataset>.building`)에 만든 뒤 바꿔 끼운다(`trainer.build_dataset` — 만드는 동안 디스크를 두 벌만큼 쓴다).
  옆에 남은 `.building`·`.old` 는 멈춘 지난번 것이고 다음 만들기가 치운다.
  - **세트를 만들거나 그것으로 학습하는 동안은 세트 옆 `<이름>.lock` 의 OS 파일 잠금을 쥔다**(`trainer.dataset_lock` — `build_dataset`·
    `train`(만들기부터 학습 끝까지)·`resume_train`(체크포인트 찾기부터)·WSL(`wsl_train.train` — 만들기·복사부터 WSL 학습 끝까지, 이어 학습은
    체크포인트 고르기부터 — 3차 리뷰 P2-04)). 다른 프로세스(명령줄·둘째 서버)가 쥐었으면
    아무것도 지우기 전에 `FolderBusy`. 같은 스레드는 다시 쥐지 않고 지나간다(train → build_dataset). `jobs._claim_gpu` 는 한 프로세스 안의
    잠금이라 이것을 대신하지 못한다(Gemini 2차 리뷰). 잠금 파일은 남는다(folder_lock.py). **세트를 쓰는 새 길도 이 잠금 안에서.**
  - **지우기 전에 그 세 자리를 본다**(`trainer._check_dataset_folders`·`_folder_problem`, 2026-12-12 리뷰 01·12-13 후속 리뷰 P1): 그림
    폴더(`Config.image_roots()`)와 같거나 그 위·안이면, 또는 이 DB 가 만든 세트로 알아볼 수 없으면 아무것도 지우지 않고 멈춘다(사용자
    결정 — **소유가 불분명하면 지우기보다 멈춘다**). 표식 `.autolabel_dataset.json` 은 이 DB 를 가리켜야 한다(절대경로나 세트 기준
    `db_rel` — 프로젝트를 통째로 옮겨도 맞는다). **적힌 다른 DB 가 지금 없다고 지우지 말 것**(외장 드라이브를 뺀 것과 가를 수 없다).
    표식이 없거나 깨진 폴더(표식 전의 세트·쓰다 멈춘 표식)는 맨 위가 세트의 이름뿐이고 images·labels·ignore 의 파일 이름이 모두
    `dataset_stem` 꼴(`__<8자리>`)이고 `data.yaml` 의 `path` 끝 이름이 같을 때만 지운다. **세트에 파일을 새로 넣는 길을 만들면
    `_DATASET_ENTRIES` 에 넣고, 그 이름이 `dataset_stem` 꼴이 아니면 `_folder_problem` 도 볼 것.** 세트의 파일 이름은
    `unique_stem` 으로 짓는다(경로 해시가 겹치면 다시 낸다 — 꼴은 그대로, 2차 리뷰 P2-09).
  - **val 로 배정된 승인 이미지가 있는데 원본이 다 없어 val 이 비면 멈춘다**(`BuildReport.val_missing`). train 한 장을 val 로 빌리는 것은
    val 배정이 아예 없을 때(첫 학습)뿐이고, 그때는 요약에 `[알림]` 으로 말한다.
  - **학습이 시작되면**(학습 폴더가 정해지는 시작 콜백 — 강제로 끊겨도 남게) 학습 폴더에 세트 기록(`dataset_fingerprint.json` —
    `trainer.dataset_record`: `data.yaml` 이 train·val·test 로 가리키는 것과 그 그림·라벨·ignore 의 내용 전부의 SHA-256 지문·클래스
    이름·val 을 빌렸는가 — 무엇을 담는지 바꾸면 `RECORD_VERSION` 을 올릴 것, 옛 꼴은 견주지 않고 알린다)을 남긴다. 이어 학습
    (`check_resume_record`)은 **클래스 이름·순서·개수가 다르면 막고**, 그림·라벨만 다르면 `[경고]` 한다(사용자 결정, 2026-12-13). 기록이
    없는 옛 학습은 체크포인트의 클래스와 견준다. **WSL**: 복사한 사본을 WSL 안에서 재어(`wsl/dataset_fingerprint.py --save`) 사본 옆에
    두고 `train_wsl.py` 가 새 학습이 시작될 때 학습 폴더로 옮긴다. 이어 학습은 기록끼리가 아니라 **지금 WSL 사본을 다시 잰다**.
    새 학습은 사본이 만든 세트와 다르면 한 번 더 복사하고 그래도 다르면 학습하지 않는다(`_copy_to_wsl`), 복사할 폴더는
    `wsl/sync_guard.py` 가 먼저 본다(`tests/test_wsl_sync.py`). **`data.yaml` 의 `path` 가 세트 폴더가 아닌 곳이면 그 글자를 지문에
    섞는다**(`_foreign_path` — 만든 세트·WSL 사본은 제 자리를 적으니 지문이 그대로, 2026-12-18 2차 리뷰 P2-03). WSL 사본이 어느 프로젝트에서
    왔는지(원본 경로)는 일부러 보지 않는다 — 사본은 다시 만들 수 있고 지문이 학습 전에 어긋남을 잡으며, 프로젝트 폴더를 옮긴 뒤 막히지
    않게(2차 리뷰 P2-07, 사용자 결정 'P2-07 빼고').
  - **val 을 빌린 학습은 운영 가중치가 있으면 올리지 않는다**(`promote_if_finished(borrowed=)` — Windows·WSL 의 새 학습·이어 학습 모두,
    이어 학습은 기록의 `val_borrowed` 를 따른다. 사용자 결정 2026-12-13). **한 번 빌렸으면 그 학습 폴더는 계속 빌린 것이다** — 이어 학습이
    빌린 val 을 알아보면 학습 폴더에 `trainer.BORROWED_MARK`(`val_borrowed.mark`)를 남기고 `check_resume_record(run_dir=)` 가 그 뒤의 이어
    학습마다 본다(5차 전체 리뷰 P2-01). 빌린 것인지 견주는 그림은 Ultralytics 가 읽는 형식만 센다(`trainer._PICTURE_FORMATS` ↔
    `dataset_fingerprint.PICTURE_FORMATS` — `desktop.ini`·`Thumbs.db` 가 끼어 있다고 '다르다' 로 보지 않게, P2-02).
  - **올리는 가중치는 프로젝트 클래스를 그대로 가져야 한다**(`trainer.model_problem` — `best.pt` 를 열어 `names` 가 세트의 클래스와
    다르거나 못 열면 `promote_if_finished(names=)` 가 올리지 않고 `model_problem` 으로 알린다, P1-02). 클래스를 잃는 설정(`single_cls`)·
    가중치를 안 남기는 설정(`save: false`)은 `train_args` 가 세트를 만들기 전에 막는다(P1-02·P3-03). 끝난 학습은 올리기 **전에** 옛 스냅숏을
    치운다(`clear_stale_snapshot` — 올리기가 실패해도, P2-06). **못 치워도 올리기는 한다** — Windows 에서는 다른 곳이 열고 있는 파일을
    지울 수 없어, 잠깐씩 다시 해 보고 올린 뒤 한 번 더 하며 그래도 안 되면 경고만 한다(끝난 학습이 실패로 끝나지 않게). 올리지 않은
    까닭(`model_problem`)은 화면이 오류 모양으로 말한다(`jobEndNote`).
  - **마지막 epoch 안의 정지 파일은 그 epoch 을 끝까지 돌린다**(`attach_callbacks`·`train_wsl.attach` 의 `finishing` — 배치 사이에서 멈추면
    끝난 학습으로 올라가는 `best.pt` 가 마지막 epoch 의 절반만 배운 가중치였다, P1-01). 그 앞 epoch 은 전처럼 배치 사이에서 멈춘다.
  - **이어 학습이 시작도 못 하면 `results.csv` 를 되돌린다**(`restore_results_csv` — 체크포인트를 먼저 열고 그 뒤에 자르며, 학습이
    예외로 끝나면 잘라 둔 줄을 다시 붙인다. Windows·WSL 둘 다, P3-04).
- 학습 요약의 '분할마다 박스가 없는 클래스'(`trainer.BuildReport.class_gaps`)는 알리기만 한다(막지 않고 최소 박스 수 문턱도 없다).
- **프로젝트마다 앱을 따로 만든다**(`server.create_multi_app`) — '현재 프로젝트' 를 서버에 하나 두고 바꾸는 방식은 쓰지 말 것(자동
  저장 때문에 탭 두 개가 엉뚱한 프로젝트에 저장한다). **GPU 작업(predict·train·resume·train_wsl·resume_wsl)은 프로젝트를 가로질러
  하나만 돈다**(`jobs._claim_gpu`, 막히면 409). SAM 도 프로세스에 하나만 올린다(`segmenter._active`).

## DB·저장

- **스키마 버전은 `PRAGMA user_version`(`store.SCHEMA_VERSION`).** 값을 바꾸는 새 마이그레이션은 번호를 올리고 '지금 번호 < N' 으로
  가르며, **바꾸기 전에 `copy_db` 로 사본을 뜰 것**(이름은 `_before_copy`).
- **이미지 경로는 `images.path`(절대)와 `images.rel`(DB 폴더 기준, 밖이면 NULL) 둘이다** — 읽는 쪽은 path 만 읽고, **path 를 쓰는
  SQL 은 rel 도 함께 적는다**(`rel=?` + `self.rel_path(경로)`, `tests/test_image_relpath.py`). 열 때는 `_relocate` → `_refresh_rel`
  순서(거꾸로 하지 말 것), `Store` 를 여는 새 진입점도 `store.open_notes()` 를 찍을 것. **rel 은 믿지 않는다**(DB 는 다른 PC 에서
  온다) — 다시 찾는 것은 `_rel_target` 을 지난 자리뿐이다.
- **편집 버전 `images.rev`**(트리거 `store._REV_TRIGGERS` — 같은지만 본다): 박스 저장·상태 바꾸기에 실린 rev 가 다르면 409(아무것도
  안 씀), rev 를 안 보내는 옛 화면·도구는 덮는다. **박스 저장은 화면이 연 때의 원시 크기(`size`)도 싣는다** — 그사이 그림 파일이
  바뀌었으면(잘라 내기 — 크기가 다르다) rev 보다 먼저 `FileChanged` → 409 `file_changed`(`size`·`rev` — 옛 좌표를 새 그림에 쓰지 않게,
  4차 전체 리뷰 P1-03). `GET /api/images/{id}` 는 줄·박스·영역·태그·이력 수·다음 장을 `store.image_detail` 한 읽기로(P3-01 — 따로 읽지
  말 것). **자동 라벨링의 대상 고르기와 '시작 때 본 값' 은 `store.predict_snapshot` 한
  읽기다** — 부르는 쪽이 id 를 먼저 고르지 말고 `run(statuses=, work_batch=)` 로(`tests/test_edit_version.py`). 화면 쪽은 web/CLAUDE.md.
- **자동 라벨링은 origin 이 auto 가 아닌 박스(human·seed·aihub·owl)를 지우지 않는다**(`predictor.keep_human_boxes` — `predict.keep_iou`
  이상 겹친 예측만 뺀다). 예측을 쓰는 새 길도 이것과 `apply_prediction` 의 rev 견주기를 거칠 것(`tests/test_predictor.py`).
- UI 를 실제 DB 로 만져야 하면 먼저 `GET /api/images/{id}` 로 떠 두고 끝나면 `PUT /api/images/{id}/boxes` 로 되돌릴 것(루트 'UI 조작').
- **박스를 바꾸는 길은 전부 `store._replace_boxes` 를 지난다**(변경 이력) — 새 경로도. `_write_lock` 은 **부르는 쪽이** 쥔다(안에서
  다시 잡으면 멈춘다).
  - 이력의 목록은 `hist_lists` 에 한 번만 두고 `box_history` 가 `#<id>` 로 가리킨다(쓰기 `_hist_put`, 읽기 `_hist_bodies` →
    `_hist_text`). 이력 JSON 의 반올림(좌표 7자리 = `_box_key`)을 줄이면 `masks.SAME` 도 볼 것. **이미지를 지우는 새 길은
    `delete_images`(`_hist_gc`)를 거칠 것**(목록에 FOREIGN KEY 가 없다).
  - 그림 파일을 바꾸는 도구는 새 그림을 배타적으로 만들고(`open(…, "xb")` — 같은 이름이 있으면 그 장을 건드리지 않는다) 계획 때 본
    자리를 `replace_file(expect_path=)` 로 싣는다(그사이 옮겨진 장은 쓰지 않는다 — 4차 전체 리뷰 P1-01·P2-01, `tools/crop_images.py`).
  - 파일을 바꾼 이미지(`store.replace_file`)의 그 전 이력은 옛 화면 좌표다 — crop 은 서버가 되돌리기를 막고(`store.crop_entries`,
    옛 DB 의 VIRAT `--recrop` 이력은 못 가려낸다) `revert_batch` 도 그 장을 건너뛴다. 그래서 **crop 은 박스가 안 바뀌어도 이력 한 줄을
    남긴다**(그 줄이 자른 때를 안다 — 빼지 말 것).
- 여러 장을 연달아 고친 뒤에는 **박스가 줄어든 저장을 확인할 것**(상단 '변경 기록' 이나 `GET /api/history?shrunk=1`).
- 도구가 부르는 store 의 쓰기는 `BEGIN IMMEDIATE` 안에서 '본 값'(rev, 옛 도구는 updated_at — `_as_expected`)과 견준다. 새 쓰기 메서드도.
- 학습 세트·내보내기·부분 세트는 승인 이미지·영역·**클래스 이름**을 `store.approved_snapshot()` 한 읽기로 뜬다(따로 읽지 말 것 — 그
  사이 더한 클래스의 박스가 이름 없는 번호로 나갔다). 번호에 빈 자리가 있거나(`ClassNumbering`) 목록 밖 박스가 있으면(`ClassOutside`)
  분할·옛 세트를 건드리기 전에 멈춘다(`store.label_classes`, `tests/test_label_numbers.py`). 내보내기도 옆에 만들어 바꿔 끼운다
  (`export._swap_in`). 같은 폴더로 겹친 내보내기는 폴더 잠금(`folder_lock.hold` — `<폴더>/.export.lock`, 그 파일은 남는다)으로 둘째가
  멈추고, 원본을 한 장도 못 쓴 그림 내보내기는 지난번 것을 바꿔 끼우지 않는다(2차 리뷰 P1-02·P2-06). 바꿔 끼우는 단계는
  `.export_swap.json` 에 적고 **새 표식(`export_info.json` — 그 바꾸기의 표 `swap`)을 os.replace 로 놓는 것이 끝이다** — 도중에 죽으면
  다음 내보내기가 `.export_old` 를 지우기 전에 지난번 것을 되살린다(`export._recover`, 4차 전체 리뷰 P2-08). 실패한 바꾸기를 되돌릴 때는
  끼운 새것을 다 뺀 뒤, 지난번 것을 되돌리기 **전에** 단계를 A 로 적는다(B 로 남은 채 되돌리다 죽으면 `_recover` 가 되돌려 둔 지난번 것을
  '끼우다 만 새것' 으로 지웠다 — Gemini 묶음 21 P1). `_recover` 자신도 새것을 다 뺀 뒤 되돌리기 전에 A 로 적는다(되살리다 또 멈춰도 다음이
  이어 되살린다). 새 표식을 놓은 뒤의 예외(Ctrl+C)는 되돌리지 않는다(바꾸기는 끝났다). **`FolderBusy` 는 잠금을 다른 쪽이
  쥔 errno(`folder_lock._CONTENDED`)뿐이다** — 잠금을 지원하지 않는 디스크 등은 까닭을 담은 `OSError`(4차 리뷰).
- **목록을 읽어 두고 파일을 지우거나 옮기는 작업은 한 장마다 쓰기 잠금(`BEGIN IMMEDIATE`) 안에서 다시 확인하고 파일 일·DB 일을 함께
  한다**(`store.purge_row`·`move_row`·`delete_missing`, `tests/test_tidy.py`) — 새 작업도. 행만 id 로 지우는 `delete_images` 는 파일을
  건드리지 않는 길에만. **휴지통 비우기는 확인창이 본 장만 지운다** — 화면이 `GET /api/trash` 의 (id, rev) 를 싣고(`purge_trashed(only=)`),
  그 뒤 들어오거나 바뀐 장은 남긴다(`newer`·`kept`, 2차 리뷰 P1-01). 한 장은 정리 라벨 사본을 옆 이름(`.purging`)으로 치우고 → 그림을
  지우고 → 치운 사본을 지운다(사본을 못 치우면 그림도, 그림을 못 지우면 사본도 제자리에 남는다 — 4차 전체 리뷰 P2-07·Gemini 묶음 21 P2).
  치워 둔 채 서버가 죽었으면 다시 비울 때 그 `.purging` 을 이어받는다(남으면 그 카메라를 지울 수 없다).
  라벨 사본 자리(`tidy._tidy_label`)도 링크를 푼 자리가 그림 폴더 밖이면 건드리지 않는다(`inside`). CLI `purge --yes` 는 지금 휴지통 전부다. **'파일 없음' 으로 행을 지우는 길(`tidy.prune_missing`)은 폴더째 안 보이는 행을 남기고**(드라이브·폴더가 빠진
  것과 지운 것을 못 가른다 — `--force` 만 지운다) 지우기 전에 DB 를 뜬다. 열어 보지 못한 것(권한 오류)은 없는 것이 아니다(`_is_gone`).
- **미라벨 폴더에 그림을 먼저 쓰고 넣는 도구는 `store.ingest_batch(adopt=True)` 로**(그 docstring). 항목의 `domain` 도 같은
  트랜잭션으로 넣는다 — 따로 `set_domain` 을 부르지 말 것.
- **DB 를 뜨는 새 길은 `copy_db` 로**, 도구가 바꾸기 전에 뜨는 사본의 이름은 `store.free_backup_path(db, tag)` 로(같은 초에 두 번 돌려도
  안 덮는다). 하루 사본은 `store.backup_daily`(`server._DailyBackup` — 제가 지은 `_YYYYMMDD` 이름만 세고 지운다, `_daily_stamp`) — **서버를 켤 때 DB 에 쓰는 일은 그날 사본을 뜬 뒤에** 둘 것.
  시험 서버는 `backup.keep: 0`.
- 같은 자리 일괄 수정(`store.same_place` → `set_class_bulk`)은 묶음(grp)이 정해지기 전의 새 이미지에는 쓸 수 없다. 적용은 미리 보기가
  돌려준 바꿀 박스의 지문(`token` — 행 id·이미지·클래스·좌표와 그 이미지의 상태·분할·rev, `server._change_token`)과 다시 찾은 것을
  견주고 다르면 409(수만 견주면 한 장이 빠지고 다른 장이 들어와도 지나갔다 — 2026-12-12 리뷰 03). 쓰는 트랜잭션 안에서도 찾은 이미지의
  (상태, 분할, rev)를 다시 본다(`set_class_bulk(expect_images=)` → `BulkChanged`, 4차 전체 리뷰 P2-05 — 그사이 승인·test 로 간 장을 고치지
  않게). token 을 안 싣는 옛 화면은 수만 견준다.
- **미라벨로**(`store.unlabel_pending` ← `POST /api/bulk/unlabel`)는 **검수 대기만** 박스를 모두 지우고 미라벨로 돌린다(다른 상태는
  skipped, 가릴 영역·태그는 그대로 — 사용자 결정). 화면이 본 `revs` 와 하나라도 다르면 **아무것도 안 지우고** 409(`EditConflict.stale`). 여러
  장의 박스를 지우는 새 길도 본 버전을 받을 것. `revert_batch` 는 박스를 다 지운 줄을 되돌릴 때 그 장이 **아직 미라벨이면** 검수 대기로
  돌리고(박스가 든 미라벨은 다음 자동 라벨링이 덮는다 — 이력 한 줄 되돌리기도 같다: `set_boxes_rev(revive_unlabeled=True)`, 답에 `status`,
  2차 리뷰 P2-01), 되돌리기(revert·restore)는 비어 있던 장에도 이력을 남긴다(`tests/test_unlabel.py`).
  묶음 이름 끝에는 다른 일괄 수정처럼 `#xxxx` 를 붙인다(같은 초 두 번이 한 묶음으로 합치지 않게). `revert_batch` 의 '목록 밖 클래스면 멈춤'
  은 박스를 되살리는 줄만 본다 — 영역만 되돌리는 장은 지금 박스를 그대로 두니 보지 않는다.
- **태그**(`tags`·`image_tags`)는 라벨이 아니라 `updated_at`·변경 이력에 남기지 않고, 학습·분할·`test_baseline` 은 보지 않는다. 분할 등에
  쓰게 되면 **id 로 가리킬 것**(이름은 바뀐다).
- **시드(`.txt`)는 검수 없이 승인되니 라벨이 잘못된 장은 넣지 않고 알린다**(`IngestReport.bad_labels` — 정수가 아니거나 목록에 없는 번호,
  유한하지 않은 좌표, **이미지 안에 넓이가 없는 박스**(너비·높이 0 이하·통째로 밖 — 1e-4 이하의 아주 작은 박스만 조용히 버린다)).
  `read_yolo_txt` 는 잘못된 줄을 고쳐 읽지 않고 `ValueError` 를 낸다 — 부르는 새 길은 잡을 것. 서버의 박스 저장도 이미지와 겹치지
  않는 박스는 422 다(2차 리뷰 P1-04). YOLO 시드의 번호는 **쓰는 트랜잭션 안에서** 스캔을 시작할 때의 이름과 견준다(`ingest_batch(
  check_classes=, allow_missing=)` — 2차 리뷰 P1-03). **COCO 시드는 그림 헤더의 크기와 견준다** — JSON 의 크기가 원시·EXIF 회전 크기
  어느 쪽과도 다르면 넣지 않고, 못 여는 파일은 '읽지 못한 파일' 이다(DB 에는 원시 크기 — 2차 리뷰 P2-04). **COCO 의 박스도 YOLO 와
  같다** — 이미지 안에 넓이가 없거나 숫자가 아닌 bbox 가 하나라도 있는 장은 넣지 않고 `bad_labels`(`CocoRecord.bad`), 깨진 JSON·UTF-8·
  빠진 칸은 그 파일을 짚는 `coco_io.CocoFormatError` 로 아무것도 넣지 않고 멈춘다(Gemini 2차 리뷰). 이미지·카테고리 id 가 겹치거나 없는
  id 를 가리키는 annotation(문자 "1" 과 숫자 1 은 다르다, 1.0 은 1)도 그 파일째 멈춘다(`coco_io._check_ids`, 4차 전체 리뷰 P2-03). **EXIF
  회전 그림**: JSON 크기가 원시 크기면 박스를 화면 좌표로 옮겨 넣고(`yolo_io.raw_to_display`), 정사각이라 어느 쪽에 그렸는지 가를 수
  없으면 넣지 않는다(P1-04). **YOLO 시드의 짝 라벨이 애매하면 넣지 않는다** — 한 라벨을 두 그림이 나눠 쓰거나(같은 이름·다른 확장자)
  `images→labels` 자리와 설정 자리에 다른 라벨이 둘 다 있으면 `bad_labels`(`ingest._unclear_seed_labels`·`yolo_io.label_candidates`, P2-02).
- **새로 들이는 그림(스캔의 새 장·시드·웹 이미지 올리기)은 픽셀까지 풀어 본다**(`yolo_io.checked_image_size` — 헤더만 보면 뒤가 잘린
  그림이 들어와 학습 세트 만들기·자동 라벨링에서야 깨졌다, 5차 전체 리뷰 P2-05. 한 장 30ms 남짓). 푸는 쪽이 낸 뜻밖의 예외(깨진 AVIF 의
  RuntimeError)는 OSError 로 바꿔 낸다 — 부르는 쪽의 '못 읽는 그림' 에 걸리게. 크기만 읽는 `image_size` 는 이미 든 장에만.
- 이미지를 밖에서 편집해 확장자·크기가 바뀌면 조용히 어긋난다 — **`labeler.py check`**, 크기만 바뀌었으면 `--fix-size`(박스 값은 그대로).

## 그림 파일·서버

- **원본·썸네일·휴지통 비우기·정리는 그림 폴더(`Config.image_roots()`) 밖 파일을 내주거나 지우거나 옮기지 않는다** — 받은 DB 의
  `images.path` 는 아무 절대경로나 가리킬 수 있다. **그런 새 길도 `inside(path, cfg.image_roots())` 를 거칠 것**(서버는 403 — 있는지도
  안 알림). '같은 폴더인가' 를 새로 견주는 곳도 글자만 보지 말 것(`inside` 는 `samefile` 로 한 번 더 본다 — macOS 는 대소문자를 안 가린다).
- 서버가 내주거나 휴지통 비우기가 지우거나 정리가 옮기는 파일은 `Config.image_file_ok`(그림 폴더 안 + `IMG_EXTS` + DB 폴더의 메타 폴더 밖)로
  본다 — 폴더를 가리키는 행도 옮기지 않는다(`tidy_approved`).
  **학습 세트 만들기(`build_dataset`)·템플릿 비율(`_display_ratio`)은 일부러 이 검사를 하지 않는다**(DB 사본 실험이 원래 그림을
  가리킨다). 그림 자리 검사를 새로 만들면 **링크를 푼 자리**의 확장자·메타 폴더로 볼 것.
- **이 패키지에서 그림을 여는 곳은 전부 `yolo_io.plain_image_open`(PIL 의 원래 `Image.open`)으로** — Ultralytics(8.4.212·8.4.228 에서
  확인)가 import 때 갈아 끼운 `Image.open` 은 못 알아보는 파일에서 `pi-heif` 를 이 `.venv` 에 설치하려 든다(`YOLO_AUTOINSTALL=false`
  로도 `ModuleNotFoundError` 가 난다). 직접 부르는 줄은 `tests/test_yolo_io.py` 가 막는다(주석에 그 글자를 괄호까지 써도 걸린다).
- **검수 서버는 다른 사이트에서 부르기를 막는다**(`server._RequestGuard` — 규칙은 그 docstring). TestClient 는
  `base_url="http://127.0.0.1:7860"` 으로. **엔드포인트의 `-> dict` 반환 주석은 지우지 말 것**(그 덕에 NaN 이 null 로 나간다).
- **오류 응답(4xx·5xx)은 `Cache-Control: no-store` 로 나간다**(`no_cache_web`) — 파일이 없을 때의 응답 코드를 바꾸거나 캐시 헤더를
  직접 다는 길을 만들면 `tests/test_server.py` 의 두 테스트를 볼 것.
- 여러 장 바꾸기는 `/api/bulk/…` 에 두고 **`/api/images/...` 밑에 두지 말 것**(`{image_id}` 경로와 겹쳐 422).
- SQLite 정수 범위(2^63) 밖의 번호(이미지 id·offset 등)는 앱의 `OverflowError` 처리기(`server._sqlite_overflow`)가 500 대신 400 으로 —
  새 엔드포인트도 정수를 그대로 SQL 에 넘겨도 된다. 본문의 NaN 은 `_validation_error` 가 422 로. **두 처리기는 프로젝트 앱과 바깥 앱
  (`create_multi_app` — 새 프로젝트·클래스 읽기) 둘 다에 건다**(4차 리뷰: 바깥 앱에 없어 500 이었다). 개수·자리(`limit`·`offset`)는 `Query(ge=)` 로 음수를 422 로 막는다.

## 작업·잠금

- 작업 상태(끝남·오류)는 GPU 자리를 놓은 **뒤에** 적는다. 작업이 돌지 않을 때만 할 일은 `with jobs.idle():`(돌면 `JobBusy` → 409),
  클래스 더하기·목록 바꾸기·시작 모델 바꾸기는 `class_lock` 도. 영상 캡처·이미지 넣기의 스캔도 `class_lock` 을 쥔다(작업 큐 밖이라
  `jobs.idle` 이 못 막는다 — '폴더 스캔' 작업은 작업 큐에서 돌아 스캔 본체에서는 `class_lock` 을 쥐지 않고, 스캔 뒤 목록 쓰기(`discover_classes`)만 쥔다). **잠금 순서는 `capman.commit_lock` →
  `ingest_lock` → `class_lock`** — `class_lock` 을 쥔 길은 앞의 둘을 쥐지 않는다. **스캔(`ingest`)을 부르는 새 길은
  `server.ingest_lock` 을 쥘 것**(`job_scan`·영상 캡처 넣기가 쥔다). **파일을 옮기거나 지우는 작업(정리·휴지통 비우기)은 넣기가 도는
  동안 시작하지 않는다**(`server._start_moving_files` — `commit_lock` 을 기다리지 않고 잡아 보고 못 잡으면 409, 작업을 큐에 올린 뒤 놓는다).
- **작업 대기열(`JobManager.submit` — 흐름은 jobs.py 머리말)** 은 배치 자동 라벨링(`POST /api/jobs/predict {work_batch}`, key
  `predict:<배치>`)만 쓴다. 다음 항목은 끝나는 작업 스레드가 **상태를 적기 전에, 그 관리자의 잠금 안에서** 꺼낸다(`_drain_locked` —
  떼어 놓지 말 것). 대기열은 메모리에만 둔다. 다른 종류를 더하면 그 작업 함수가 '시작할 때' 설정·대상을 읽는지 볼 것(선 사이 클래스·
  시작 모델이 바뀔 수 있다). 화면 쪽 짝은 아래 표(`tests/test_job_queue.py`). 세운 답을 만드는 사이 그 항목이 시작했으면(끝났어도)
  `JobManager.started_from` 의 작업으로 답한다 — id 없는 답을 내지 말 것(화면 `startJob` 은 id 가 없으면 작업 칸을 열지 않는다).
- **작업 밖에서 작업 로그에 줄을 넣을 때는 `Job.say` 로**(그냥 붙이면 진행 표시줄의 다음 갱신이 지운다).
- 끝난 작업은 새것부터 `jobs.KEEP_JOBS`(100) 개만 기억한다(`_forget_old` — 도는 작업·지금 작업은 남긴다, 2차 리뷰 P3-03).
- **작업·대기열 번호는 서버를 켠 때(ms)에서 시작한다**(`jobs._id_base` — 1 부터면 다시 켠 뒤 옛 탭이 지켜보던 번호가 새 작업을 가리켰다,
  5차 전체 리뷰 P2-09). 번호가 1 부터라고 가정하지 말 것.
- **중단은 학습·이어 학습(`jobs.STOPPABLE` — Windows·WSL)만 받는다** — 다른 작업은 `cancel` 이 False, 서버 409(P2-08 — 받는 척만 하고
  끝까지 돌았다). 중단을 보는 작업을 더하면 `STOPPABLE` 과 화면 `watchJob` 의 `stoppable` 을 함께.
- **정지 파일(`runs/STOP`)은 학습이 세트 잠금을 쥔 뒤에 지운다**(`StopSignal(clear_now=False)` + `train(on_locked=stop.start)` — 잠금을
  못 잡아 시작도 못 한 학습이 도는 학습의 정지 요청을 지웠다, P2-07). 끝날 때는 `stop.finish()` — 시작한 것만 지운다. 학습을 시작하는 새 길도.
  **쥐자마자 지운다** — 이어 학습은 ultralytics 를 불러 오고 체크포인트를 찾기 전에(그 몇 초 뒤에 지우면 그사이 사람이 만든 정지 파일까지
  지우고 학습을 계속한다).
- **WSL 의 출력은 읽기가 어긋나도 프로세스가 사는 동안 계속 읽는다**(`wsl_train._stream`) — 그만 읽으면 파이프가 차서 학습이 print 에서 막히고
  정지 파일도 못 본다. **파이프를 닫지 말 것**(학습이 죽는다 — `tests/test_wsl_paths.py`).
- SAM·예측 비교 모델은 모든 탭이 한 잠금이다(`segmenter._SAM_LOCK`·`predictor._LIVE_LOCK`) — `_load` 안에서 다른 탭 것은 `_unload`
  로 내린다. **거기서 `release()` 를 부르면 같은 잠금을 다시 잡아 멈춘다.**
- GPU 작업이 도는 동안 예측 비교·SAM 은 CPU 로 돈다(`jobs.gpu_busy` — 시작할 때 `server.free_gpu()` 가 모든 탭의 모델을 내린다, 함정 9).

## 클래스 번호 — 요약 (전문 `docs/rules/classes.md`)

- **모델 출력 번호를 저장하지 말 것** — 예측은 그때 올린 모델의 `names` 로 잇는다. 클래스 번호를 잇는 새 길(도구 포함)도
  `build_class_map(model.names, classes, cfg.class_map)` 으로.
- **설정의 classes 를 읽는 곳(패키지와 tools/)은 모두 `ingest.config_classes` 로** — `cfg.get("classes") or []` 처럼 읽지 말 것. 이름은
  `classmap.norm` 으로 견준다.
- **`set_classes` 를 부르는 새 길은 `ClassNameClash` 를 잡을 것**(안 잡으면 `sqlite3.IntegrityError` 로 스캔이 한 장도 못 넣는다).
- **새 프로젝트·시작 모델 바꾸기는 화면이 클래스를 읽을 때 받은 지문(`/api/projects/inspect`·`/api/model/plan` 의 `sha256`)을 싣는다** —
  지금 파일이나 복사한 사본이 다르면 `projects.WeightsChanged`(409, 아무것도 안 남김 — 3차 리뷰 P1-03). 지문을 안 싣는 옛 화면·도구는
  읽기·복사 사이의 변화만 본다. **그 지문은 클래스를 읽기 앞뒤로 잰다**(`projects.info_and_sha` — 읽는 사이 바뀌면 WeightsChanged, 4차
  리뷰: 읽은 뒤에 재어 옛 클래스와 새 파일의 지문이 함께 나갔다). **뒤 지문은 캐시를 거치지 않고 새로 잰다** — 지문·클래스 캐시는 (자리,
  크기, 수정 시각)이 열쇠라 크기·시각이 같은 채 바뀐 파일을 못 가른다. 새로 잰 지문이 캐시·화면의 것과 다르면(클래스 읽기·만들기·바꾸기)
  `projects.forget_cached` 로 그 파일의 두 캐시를 버린다(Gemini 묶음 21 P2). **못 읽은 것은 바뀐 것이 아니다** — 미리 보기(`strict=False`)는 뒤
  지문을 못 재면 캐시의 클래스와 앞 지문으로 답하고, 앞 지문만 못 쟀으면 캐시를 버리고 한 번 더 읽는다. WeightsChanged 의 409 는 `server.weights_changed_reply`(`weights_changed:
  true` — 화면이 그 파일을 다시 읽는다, web/CLAUDE.md). 새 프로젝트 이름은 Windows 장치 이름(`projects.WIN_DEVICE` ↔ 화면
  `NP_WIN_DEVICE_RE`)을 받지 않는다. 만든 뒤 앱을 띄우지 못하면 만든 것을 지우지 않고 그렇다고 500 으로 말하며 그 이름은 겹침 검사에
  남긴다(`project_create`). 만든 프로젝트 목록(`data/projects_added.yaml`)은 옆 `.lock` 을 쥐고 읽고 더하고 쓴다(`projects._register`
  — 서버 둘이 동시에 만들면 한쪽 줄이 사라졌다, 3차 리뷰 P2-08), 꼴이 다른 목록은 덮지 않고 읽을 때는 그 파일만 건너뛴다(P3-01).
- 설정 파일을 다시 쓰는 것은 `project.yaml` 뿐이고, 쓴 뒤 `cfg.raw` 를 통째로 바꿔 끼운다. **없는 파일을 Ultralytics 에 넘기지 말 것**
  (공식 자산 이름이면 인터넷에서 받는다), 체크포인트는 `classmap.read_model_info` 로만 읽는다.
- **서버에 클래스 번호를 쓰는 새 길은 그 쓰기 트랜잭션 안에서 번호가 지금 목록에 있는지 볼 것**(`set_boxes_rev(check_classes=True)`
  등). **새 번호를 이미 쓰는 박스는 묻지 않고 새 클래스에 넘기지 않는다**(adopt — 409 로 묻고 센 수를 실어 다시). 클래스 지우기는 맨 끝·
  박스가 하나도 없는 것만, classes 표의 번호에 빈 자리가 있으면 더하기·지우기·시작 모델 바꾸기는 아무것도 안 바꾼다(더하기는 쓰는
  트랜잭션 안에서도 — `store.add_class` 의 `ClassNumbering`, 서버 409). 지우기를 막는 `class_map` 의 대상 이름은 `classmap.norm` 으로 견준다.
- 클래스 칸의 수(`store.class_box_counts`)는 이미지별 (rev, updated_at, 줄 수)로 캐시한다 — **rev 를 올리지 않고 박스·영역을 바꾸는 길을
  만들지 말 것.**

## 영상 캡처·카메라 — 요약 (전문 `docs/rules/capture.md`)

- 영상 캡처는 **작업 큐를 쓰지 않는다**(학습 중에도 캡처). 세션 id 는 `SID_RE` 로만, 파일은 세션·번호로만 내준다.
- **서버를 켤 때 세션 폴더를 함부로 지우지 않는다**(`capture._load` — 5차 전체 리뷰 P1-03·P2-03): 못 읽는 것(OSError)은 건드리지 않고, 깨졌거나
  꼴이 다른 `session.json`(`_check_session`)은 `<sid>.broken` 으로 옮겨 두며, `session.json` 이 없거나 '올리는 중' 인 세션은 `STALE_S`(6시간)
  넘게 손대지 않았을 때만 지운다. 목록에는 넣지 않는다.
- **세션을 뽑거나 넣거나 닫는 동안은 옆 `<sid>.lock` 의 OS 잠금을 쥔다**(`capture.Session.claim`·`claimed`) — 같은 데이터 폴더로 켠 둘째 서버는
  잠긴 세션을 '멈춤' 으로 되살리지도 목록에 넣지도 않고, 뽑기·넣기·닫기는 409 다. **세션의 파일을 지우거나 옮기는 새 길도 이 잠금 안에서.**
- **넣기·빼기 남기기는 화면이 고른 뽑기(`run`)를 싣는다** — 다르면 `capture.RunChanged`(409, 지금 `run`), 그림 주소의 `?r=` 이 다르면 409
  (P1-04). 닫기도 받는다(`DELETE …?run=` — 자동 고르기 도구가 사람이 다시 뽑은 세션을 닫지 않게). run 을 안 싣는 옛 화면·도구는 전처럼. 영상 확인(`finish_upload`)이 뜻밖의 예외로 끝나도 세션을 치우고 500(P2-11).
- **`cameras.yaml` 을 고치는 네 길은 옆 `cameras.yaml.lock` 의 OS 잠금을 쥔다**(`provenance._edit_lock` — 다른 프로세스가 쥐었으면
  `EDIT_WAIT_S`(10초) 기다린 뒤 `CameraFileBusy`, 서버 409. 잠금 파일은 남는다, P2-04).
- 카메라 등록·고치기·지우기는 `cameras.yaml` 을 다시 쓰지 않고 그 줄만 고친 뒤 다시 읽어 확인한다. **장소는 서버 로그·git 에 넣지 않는다**
  (화면에만 쓴다 — 테스트의 장소는 지어낸 것).
- 카메라 키 바꾸기·몇 장 옮기기는 **DB 행이 없는 파일을 가리키는 때가 없게**(정리 뒤의 prune 이 라벨째 지운다). 몇 장 옮기기의 DB
  쓰기는 계획 때 본 분할을 같은 트랜잭션에서 다시 보고, **옮기는 장이 분할을 더해** 새 카메라가 두 분할에 걸치게 되면 아무것도 안
  바꾼다(`store.move_camera_rows(splits=)`, 3차 리뷰 P2-02 — 이미 두 분할에 걸친 카메라로 미배정 장을 옮기는 것은 계획처럼 된다, 4차
  리뷰). 라벨 파일도 카메라 폴더 밖을 가리키는 링크 너머면 옮기지 않는다(`camera_move.plan_move`). 카메라를 고른 채 기다리는
  새 세션 종류를 만들면 `server._rename_sessions`·`upman` 두 곳에 넣을 것. `set_splits` 는 서버 API·서버 잠금이 없다(등록 파일 잠금
  `_edit_lock` 만 쥔다 — 서버에서 부르게 되면 서버 잠금 둘과 `use["assigned"]` 검사를 함께).

## 앱 밖에서 쓴 줄 — DB 무결성(스키마 4)

`integrity.py`(머리말) — 설계는 docs/db-integrity-design.md(사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위 D1·D3·D5). **DB 트리거가
앱 밖 sqlite3 의 쓰기까지 막고, 열 때 한 번 검사한다** — 그래서 store·health·split·export·trainer·도구는 그런 줄(정수가 아닌 클래스
번호·유한하지 않은 좌표, 이미지 행이 없는 박스·영역, 못 읽는 가릴 영역)이 없다고 보고 쓴다. 클래스 번호의 빈 자리(D2)·목록 밖 번호(D4)는
여기서 보지 않는다(docs/rules/classes.md).
- **sqlite3 로 DB 를 직접 읽는 도구는 `integrity.open_readonly` 로 열 것.** 손상(`DamagedDB`)과 더 새 스키마(`NewerSchema` — 손상 검사보다
  먼저 본다)는 부모 `integrity.RefusedDB` 로 잡아 글만 찍고 멈춘다(새 도구는 `tests/test_tools_edges.py` 의 `TOOL_RUNS` 에 더할 것).
  사본에서 셈하는 도구는 **사본을 뜨기 전에 원본을** 볼 것(사본에서 걸리면 알림이 지워질 임시 경로를 가리킨다).
- 고치기는 `labeler.py repair`(보기만) → `--apply`(사본과 지운 줄의 `.txt` 를 남기고 지운다 — 변경 이력을 거치지 않는다). 스키마 번호가
  더 새 DB 는 보기·지우기 모두 거절한다.
- 트리거 정의는 `integrity._TRIGGER_DEFS` 한 곳이고 `Store` 가 열 때마다 `integrity.install` 로 맞춘다. 트리거를 더하거나 빼면
  `store.needs_integrity_migration`·`SCHEMA_VERSION` 도 볼 것(`tests/test_integrity.py`·`tests/test_schema_version.py`). **트리거에 열
  목록을 달지 말 것**(`SET rowid=…` 를 못 막는다). **수의 범위는 `integrity._finite`(BETWEEN)로 — abs() 를 쓰지 말 것**(가장 작은 정수에서
  SQLite 오류). 검사·repair 는 깨진 UTF-8 글자도 읽어야 한다(`text_factory = bytes`, 고르는 image_id 는 정수만).
- **지키지 않는 것**(다음에 열 때 잡힌다): 앱이 켜져 있는 동안 밖에서 트리거까지 지운 뒤의 쓰기, images 를 `INSERT OR REPLACE` 로 바꾼 것.
- 여러 프로젝트를 띄우는 서버(`create_multi_app`)는 열지 않는 DB(`RefusedDB` — 손상·더 새 스키마)인 프로젝트만 빼고 `[경고]` 를
  찍는다(모두 그러면 멈춘다) — 뺀 프로젝트도 새
  프로젝트 이름 겹침 검사(`name_taken`)에는 든다.

## 가릴 영역

`masks.py` — 규칙·이유는 그 머리말. 무엇을 덮는지는 docs/label-rules.md 한 곳이다(기준을 바꾸면 거기와 화면 문구 `index.html`·`app.js`
를 볼 것). DB `masks` 표에만 있고 원본 그림은 그대로다. 박스가 빠지는가(`masks.drops`)·칠하는가(`masks.paints`)는 masks.py 한 곳 —
**다른 곳에 따로 적지 말 것**(trainer·export·health 가 함께 쓴다, `tests/test_health_dataset.py`).
- **검수 우선순위(uncertainty — 목록의 색)는 가려져 학습에서 빠지는 박스를 세지 않는다**(`store.scored_boxes`). 다시 매기는 store 의
  길은 `score=` 를 받아 쓰는 트랜잭션 안에서 **쓴 뒤의** 영역으로 센다(`_score_now`), 자동 라벨링은 `scored_boxes(최종 박스, get_masks)`.
  우선순위를 새로 매기는 길도(`tests/test_uncertainty_masks.py`). 영역만 쓰는 `set_masks` 도 `score=` 를 받는다(`tools/mask_images`).
- 덮는 몫·같은 자리·한도·다각형 넓이는 화면과 **고치면 둘 다**(아래 표, `tests/test_js_parity.py`). 화면은 그릴 때마다 박스마다 부른다 —
  '칸마다 모든 영역 견주기'(영역 수의 세제곱)를 되살리지 말 것.
- 다각형은 DB `masks.poly` 열(꼭짓점 JSON)이고 x1·y1·x2·y2 는 바깥 사각형이다. **`masks` 를 SQL 로 바로 읽는 새 코드는 poly 도 읽을
  것**(안 읽으면 바깥 사각형으로 칠하고, 그 영역을 다시 저장하면 다각형이 사각형으로 바뀐다). 다각형의 안은 홀짝 규칙, 칠하기는 픽셀
  중심이 안이면.
- 템플릿(DB `mask_templates`)은 적용하면 이미지의 `masks` 로 **복사**된다. 여러 장 적용(`store.apply_mask_template`)은 일괄 수정 묶음으로
  되돌린다. **비율은 장마다 파일을 열어 EXIF 회전을 적용한 크기로 본다**(`_display_ratio` — DB 의 원시 비율로 보지 말 것). 여러 장
  적용은 확인창이 본 템플릿의 지문(`template_sha` — 영역·크기, `store._template_row` 의 `sha`)을 싣고, 그사이 덮어쓴 템플릿이면 409
  `template_changed`(4차 전체 리뷰 P2-06 — 이름만 바꾼 것은 그대로다).
- **내보내기도 가릴 영역이 있는 그림을 못 읽으면 어느 장인지 말하고 멈춘다**(`masks.UNREADABLE`). 라벨만 내보낼 때도 test 의 반 이상
  덮인 박스는 빼고 `ignore/` 그림을 쓴다 — train·val 처럼 DB 박스 그대로 두자고 하지 말 것(같은 test 가 내보낸 방식에 따라 다른
  정답으로 채점된다).

## 예측 비교·타일

- **못 읽는 그림은 오류다**(`predictor` — 예측 0개로 치지 말 것: 그 장의 박스를 지우고 검수 대기로 보냈다). **검출 모델이 아니면
  멈춘다** — 올린 모델의 task 가 detect 가 아니면 돌리기 전에(`predictor.require_detector`), 결과에 박스가 없으면(`boxes is None`) 그
  장을 오류로(`NO_BOXES` — 빈 예측으로 auto 박스를 지웠다, 3차 리뷰 P1-01). 모델을 여는 새 길도.
- **예측 비교(P)** 는 운영 가중치로 한 장 추론만 하고 DB 에 쓰지 않는다. 모델이 모르는 클래스의 라벨과 영역이 반 이상 덮은 자리는
  견주지 않는다(예측 하한만 label_qa 0.10, P 는 `predict.conf`). 안 쓰는 모델 클래스 거르기(`classes=keep_ids`)·합친 클래스의 겹친
  박스 지우기(`_nms_merged`)는 자동 라벨링과 같게 건다(차량 겹침 정리는 아래대로 걸지 않는다). 가려진 라벨·예측은 label_qa 처럼
  **짝짓기 전부터** 뺀다(`computeFindings` 의 `gOff`·`pOff`). **자동 라벨링(`AutoLabeler`)은 통째·타일 모두 첫 장 전에 빈 그림으로
  예열한다**(2026-12-12 — 전에는 타일만): 첫 추론이 CUDA 초기화로 길어지면 'NMS time limit exceeded' 경고만 남기고 검출이 잘릴 수
  있다(한 번 봤고 조건은 모른다). 예열을 빼지 말 것.
- **타일 추론(`tiling.py` — 운영 조합·문턱·측정은 그 머리말과 docs/experiments-old.md '타일 추론'·docs/experiments.md '통째 1280 + 작은
  박스만 타일')** 은 자동 라벨링의 선택지다. 예측 비교(P)는 통째 그대로다.
  - 조각 박스의 확대 확인(`zoom_conf`, `predict.tiles.verify_px`)은 **통째가 낸 박스에는 걸지 않는다**(통째의 진짜 작은 박스를 버렸다 —
    넓히자고 권하지 말 것). **긴 변이 `verify_min_side`(3000) 이상인 이미지에만 건다**(2026-12-12 사용자 결정 '큰 사진에만 남기기' —
    CCTV 크기에서는 진짜를 더 버렸다, tiling 머리말).
  - **`detect` 에 설정을 `**` 로 넘기는 측정 스크립트는 새 키를 받으면 뜻이 바뀐다** — 옛 측정(`runs/tile_size_1202/`·
    `runs/compare_1118_pretrain/tile_eval.py`)은 `verify_px: 0` 으로, 모든 이미지에 확인을 걸고 잰 `photos_variants.py` 는
    `verify_min_side: 0` 으로 묶어 두었다. 제품과 측정이 같은 박스를 내는지는 `runs/tile_size_1202/photos_variants.py --check`.
  - 차량 클래스끼리는 클래스가 달라도 `class_iou` 이상 겹치면 하나만 남긴다(타일 `merge_cross`, 통째 `tiling.cross_class_keep`).
    **차량 클래스를 더하면 `VEHICLES` 에 넣을 것**(사람·탈것·라바콘은 묶지 않는다). 예측 비교(P)·label_qa 에는 걸지 않는다. 통째
    정리에는 `model_version` 표시가 없다 — 11-20 이후 통째로 라벨링한 이미지는 정리된 것이다(`tests/test_tiling.py`·`tests/test_predictor.py`).
  - **프로젝트에 없는 클래스는 조각 추론에서도 `predict(classes=)` 로 NMS·`max_det` 전에 거른다**(`detect(classes=)` — 통째의 `keep_ids`
    와 같은 값. 뒤에서 거르면 모델만 아는 클래스가 조각의 한도를 먼저 채운다).

## 데이터 점검

`health.py`·`web/health.js` — 무엇을 어떻게 세는지는 health.py 머리말, 사용법은 README '데이터 점검'. **읽기만 한다**
(`store.health_snapshot` 한 읽기 트랜잭션, 파일은 열지 않는다).
- 덮인 몫은 한 요청에 한 번만, 필요한 박스만 잰다 — **히트맵 요청을 새로 만들면 수치 요청과 따로 재게 하지 말 것.** '눈여겨볼 것'
  (`_notes`)에는 숫자로 확인되는 것만 넣는다(많다·적다 같은 판단은 넣지 말 것). **수치의 뜻을 바꾸면 health.py 머리말·README·화면
  문구(index.html 의 `title`)를 함께 고칠 것.**

## 작업 배치·웹 이미지 넣기

`workbatch.py`·`upload.py`·`web/work.js` — 무엇·언제 생기는지는 workbatch.py 머리말, 사용법은 README '작업 배치'.
- 배치는 라벨이 아니다 — **`set_work_batch` 는 `updated_at`·변경 이력·편집 버전을 건드리지 않는다**(자동 라벨링의 (상태, 편집 버전) 확인).
- **'데이터셋' 은 여전히 `approved` 하나다** — 학습·분할·내보내기·데이터 점검·`tools/` 가 approved 만 읽으니 그 뜻을 바꾸지 말 것.
  `reviewed`('검수 끝')를 올리는 길은 배치의 '데이터셋에 추가'(`store.add_reviewed_to_dataset` — **그 배치의 reviewed 만**) 하나다.
  **검수 대기·미라벨을 한꺼번에 올리는 길을 만들지 말 것.** reviewed 는 `label --all` 의 대상이 아니다. 서버의 `/status` 는
  어느 상태든 받는다(막는 것은 화면 — `setStatus`) — **하나만 빼고: '모아서 한꺼번에'(hold) 배치의 검수 끝·승인이 아닌 장을 승인하면
  409**(`set_status(hold_check=True)` → `HoldChanged`, 답에 `hold: true` — 배치 설정은 편집 버전을 안 올려, 그 설정을 켜기 전에 연 탭이
  곧바로 승인했다, 2차 리뷰 P2-02). 상태를 고르는 새 코드는 reviewed 를 볼 것.
- **`ingest` 를 부르는 새 길은 `workbatch.ingest_as_batch` 로**(그냥 부르면 배치 없음). `tools/import_*` 는 배치 없음이다 — 묶는 것은
  `tools/work_batch.py`.
- 배치 자동 라벨링(`POST /api/jobs/predict {work_batch}`)은 **빈 목록이면 빈 목록 그대로** 넘긴다(None 이면 `AutoLabeler.run` 이 미라벨
  전부를 돈다). `/api/images/{id}` 의 `work` 는 `store.work_batch_brief`(장수를 세지 않는다 — 이미지를 열 때마다 부른다).
- **웹 이미지 넣기(`upload.py` — 흐름·약속은 그 머리말)**: 넣기는 `capman.commit_lock` → `ingest_lock` 순서·`_capture_blocker` 를
  따른다. 묶음 열기(`begin`)도 `commit_lock` 안에서 카메라가 등록돼 있는지 본다(카메라 지우기와 겹치지 않게). 자리를 잡은(`reserve`) 쪽은 **어떻게 끝나든 `accept` 나 `reject` 를 부른다**(안 부르면 그 묶음을 넣을 수 없다). 넣기를
  기다리는 묶음의 새 키(`UploadManager.waiting_keys()`)는 자동 카메라 번호가 피한다 — `vid-NN` 을 새로 잡는 길도 그것을 넘길 것
  (`tests/test_upload.py`). 서버를 켤 때 지우는 넣지 않은 묶음은 `STALE_S`(6시간) 넘게 손대지 않은 것뿐이다(같은 DB 폴더를 쓰는 다른
  서버의 묶음일 수 있다), 받은 파일이 다 사라진 넣기는 409 다(2차 리뷰 P2-08).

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
| `projects.weights_path`(가중치를 '있다' 고 알리기) | `config.pretrained_path`(여는 곳 — 이름만 적었으면 `weights/<이름>` 도 본다) |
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
| `trainer.py` 의 resume.pt 남기기·이어하기·`trim_results_csv`·`restore_results_csv`·`attach_callbacks`(마지막 epoch 의 `finishing`) | `wsl/train_wsl.py` 의 같은 일·`trim_results_csv`·`restore_results_csv`·`attach`(Windows 코드를 import 하지 않는다 — 루트 함정 8) (`test_promote`·`test_resume_dataset`) |
| `eta.parse_mark`(`EPOCH_DONE=k/N`) | `wsl/train_wsl.py` 의 `mark_epochs` |
| `trainer._SET_STEM`·`_DATASET_ENTRIES`(세트에 드는 이름)·`_CACHE_SUFFIXES` | `wsl/sync_guard.py` 의 `STEM`·`ENTRIES`·`CACHE_SUFFIXES` (`test_wsl_sync`) |
| `trainer.dataset_record`·`_split_entries`·`_pictures`(`_PICTURE_FORMATS`)·`_class_names`·`RECORD_VERSION`·`RUN_DATASET` | `wsl/dataset_fingerprint.py`(`PICTURE_FORMATS` — WSL 사본을 잰다, 프로젝트 코드를 import 하지 않는다)·`wsl/train_wsl.py` 의 `RUN_RECORD` (`test_resume_dataset`) |
| `masks.IGNORE_DIR`·`masks.DROP` | `wsl/eval_test.py` 의 `IGNORE_DIR`·`IGNORE_COVER` |
| `server._JOB_NAMES` | 화면 `watchJob` 의 작업 이름 표 |
| `jobs.STOPPABLE` | 화면 `watchJob` 의 `stoppable`(`test_job_queue`) |
| 영상 캡처의 `run`(`state`·`commit` 본문, 닫기의 `?run=`, 409 의 `run`) | 화면 `capFlushKeep`·`capCommit`·`capRunChanged`(`test_js_capture`)·`tools/auto_capture.py` 의 넣기·빼기·`_close`(`test_auto_capture_tab`) |
| `trainer.promote_if_finished` 의 답(`promoted`·`model_problem`·`val_borrowed`)·`stopped_early` | 화면 `jobEndNote`(`test_js_jobs`) |
| 카메라 등록·고치기 본문의 `note` 한도(300자) | 화면 `#cc-note` 의 `maxlength`(`test_js_capture`) |
| `POST /api/jobs/predict {work_batch}` 의 답(`queued`·`already`)·`QueuedJob.to_dict`·`Job.to_dict` 의 `work_batch` | 화면 `queuedNote`·`noteQueue`·`workQueueInfo`(`test_job_queue`) |
| `jobs.from_queue`·`Job.brief`(`queued_id`·`status`·`error`) | 화면 `noteDequeued`(`test_job_queue`) |
| 박스 저장의 409 `classes_changed`(`was`·`now`·`classes`) | 화면 `isClassChange`·`classChangeText`·`resolveConflict`(`test_js_conflict`) |
| 박스 저장의 `size`·409 `file_changed`(`size`·`rev` — `store.FileChanged`) | 화면 `S.cur.rawSize`·`isFileChange`·`showConflict`·`resolveConflict`(다시 읽기만)·`syncCurrentAfterJob` 의 크기 견주기(`test_js_conflict`·`test_js_sync`) |
| `store._template_row` 의 `sha`·409 `template_changed` | 화면 `bulkMaskTemplate` 의 `template_sha`(`test_js_ui_races`) |
| `autopick.Params.gap` 기본값(20) | `tools/auto_capture.py` 의 `--gap` 기본값 |
| `GET /api/capture` 의 `cameras[].fields.note` · `provenance.HELD_OUT`('학습에서 빼 둠') · `capture.camera_from_name` | `tools/auto_capture.py`(빼 둔 카메라의 영상 건너뛰기 — `tests/test_auto_capture_held.py`) |
