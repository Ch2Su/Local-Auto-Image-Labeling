# tests/ — 테스트를 쓰거나 고칠 때 지킬 것

테스트를 더하면 `tests/README.md` 의 표에 한 줄 적는다. 파일마다 무엇을 보는지는 그 표와 각 테스트 파일의 머리말에 두고, 여기에는
테스트를 쓰거나 고칠 때 매번 알아야 할 규칙·함정만 둔다(검증·경위 기록은 `docs/test-history.md`).

- **화면(JS) 함수는 글자로 떼어 node 로 그대로 돌린다** — 맨 왼쪽 `function 이름(` 부터 맨 왼쪽 `}` 줄까지, 한 줄 `const 이름 = …`
  (`tests/test_js_*.py`·`*_harness.js` 가 다 이 방식이다). 이름·선언 모양(처리기는 그 뒤 줄의 `addEventListener` 까지)을 바꾸거나 화면
  함수를 새로 떼면 그 테스트 파일의 `PARTS`·`CONSTS`·`APP_PARTS`·`OLD`·`PAN_LINE`·`RECT_BODY` 같은 목록과 하네스의 대역도 맞춘다.
  화면과 서버에 두 번 쓴 식('고치면 둘 다' — `maskCover` 등)이 새로 생기면 `tests/test_js_parity.py` 에 짝을 더할 것.
- **`test_js_modal.py` 의 하네스는 시나리오가 삼킨 실패도 센다**(2026-12-05 5935117 독립 검증 ma-5): `settle` 은 받은 error·hung 을 모두
  `SETTLE_LOG` 에 적고 테스트가 비었는지 본다 — 일부러 던지거나 멈추는 하네스 자체 시험은 그 스냅숏 **뒤에** 둘 것(`settleSelf` 처럼).
  되돌리기 시나리오는 끝날 때 모든 답(되돌리기·다시 읽기·기록)을 줄 것 — `reset` 이 `AUDIT.reverting` 에 남은 묶음을 `LEFT_REVERTING` 에
  적어 실패로 친다.
- **다각형이 없는 박스의 덮는 몫이 그대로인지**는 `tests/test_masks.py` 의 `old_rect_cover`(다각형 전의 식을 옮겨 둔 것)로 본다 —
  사각형 식을 고치면 그 함수도 함께 고칠 것(그대로 두면 '옛 값과 같다' 가 틀린 기준이 된다).
- **좌표가 '같은 자리' 인지는 반올림한 값을 견주지 말고 `masks.same_rect`(화면 `sameRect`)로 본다** — 네 좌표의 차가 모두
  `SAME`(7.5e-8) 이하. 픽셀에 딱 맞춘 좌표는 반올림 경계에 걸려 끝자리 잡음만으로 다른 자리가 된다(이유·수치는 `masks.py` 의 `SAME`).
  좌표를 견주는 새 코드에서도 반올림 키를 만들지 말 것.
- 타일 모드를 시험할 때는 `tiling.zoom_conf` 를 대역으로 갈 것(`test_predictor.small_tile_run`) — **가짜 모델은 어떤 입력에도 정해 둔
  검출을 돌려줘서, 안 갈면 확대 확인이 그 검출을 크롭 좌표로 읽어 조각 박스를 버린다.**
- AI Hub 도구 테스트(`test_import_aihub_pm.py`·`test_import_aihub_mv.py`)의 가짜 프레임은 장면 번호로 정해지는 다각형·선 무늬다 —
  **칸 무늬(가로·세로 변뿐)로 만들면 윤곽 방향 무늬가 장면마다 같아져 전부 같은 자리가 된다.** 장면 번호는 서로 다른 것으로 확인된
  것(1·2·22–27)만 쓸 것. 목록 파일은 `ah.resolve` 를 갈아 임시 폴더에 쓴다(안 갈면 저장소의 `runs/aihub_pm/` 에 남는다).
  **파일 이름은 전부 `T…`·`zz_…` 로 짓는다 — Windows 는 경로를 대소문자 없이 정렬해서, 소문자로 시작하는 이름을 섞으면 '앞의 파일' 이
  OS 마다 달라진다.** 픽스처 `picked` 는 두 테스트가 장수까지 단언하니 새 경우는 제 폴더를 쓸 것.
- 스캔·올리기를 거치는 테스트의 그림은 작은 진짜 JPEG 이고 **장마다 색을 달리 할 것** — 바이트가 같으면 중복 검사에 걸려 안
  들어간다(`tests/test_workbatch.py`·`test_upload.py`).
- **Ultralytics 를 올리면 `tests/test_eval_test.py` 부터 볼 것** — 8.4.212 의 검증기는 혼동 행렬을 val 의 conf 0.001·IoU 0.5 로 세서
  `at_conf`(놓침·헛 박스)가 에러 없이 달라진다. val 에 `conf=0.25` 를 넘겨 고치지 말 것(mAP 까지 0.25 위에서만 센다) — 혼동 행렬이 받는
  값만 바꾼다(`pin_confusion_thresholds`). 이어서 `test_ignore_regions.py`(`IgnoreValidator` 가 `update_metrics`·예측 사전 꼴·
  `scale_boxes` 에 기댄다 — 꼴이 다르면 검증기가 멈춘다)와 `test_train_ignore.py`(학습기·손실·배정기를 이어받는다)도 볼 것.
- `tests/test_yolo_io.py` 는 패키지에 `Image.open(` 을 직접 부르는 줄이 없는지 글자로 본다 — **주석·문서 글에도 그 글자를 여는
  괄호까지 쓰면 걸린다.** 모델을 올리는 도구(YOLO 를 import 하거나 그런 도구의 함수를 가져다 쓰는 것)를 더하면 그 파일의 도구 목록에 넣을 것.
- **본문을 그대로 받는 처리 함수는 `helpers.post_endpoint` 로 꺼내 `helpers.StreamBody` 를 넘겨 직접 부른다** — TestClient 는 본문을
  한 번에 줘서 '몇 조각째에서 멈췄나'·'도중에 취소됐다' 를 만들 수 없다.
- **폴더 링크가 필요한 테스트는 `test_image_relpath.dir_link` 를 가져다 쓴다** — 심볼릭 링크를 못 만드는 Windows 에서는 정션으로
  만든다(파일 링크를 못 만들 때는 그림 아닌 이름의 폴더로 가는 정션으로 같은 길 — `picture_link_to_non_picture`). **건너뛰는 테스트를
  만들지 말 것** — CI 는 건너뜀을 실패로 친다.
- `wsl/*.sh` 를 테스트에서 실제로 돌리지 말 것 — 데이터셋이 있는 PC 에서는 WSL 홈으로 복사한다(`tests/test_wsl_paths.py` 는 글자로만 본다).
- 고치기 전 코드로 새 테스트가 실패하는지 볼 때는 따로 만든 worktree 에서 돌리는 것이 안전하다 — 작업 트리를 되돌려 둔 사이 다른
  세션의 자동 커밋이 옛 코드를 담을 수 있다(그 파일만 `git stash` 로 잠깐 되돌리는 것도 그동안은 같다).
- **스키마를 바꾸는 새 마이그레이션은 `store.SCHEMA_VERSION` 을 올리고 `tests/test_schema_version.py` 에 'N-1 → N'(앞 번호의 DB 를 열면
  사본을 뜬 뒤 새 열·값이 채워지는가)을 더할 것.**
- **`add_image` 의 기본 자리(tmp/img)는 DB 폴더 밖이다** — conftest 의 `cfg` 가 그 자리를 `data.image_roots`(바깥 그림 폴더)로
  등록해 둔다. 원본·썸네일을 받아 보는 테스트는 `add_image(folder=cfg.db.parent)` 로 DB 폴더 안에 두고, '프로젝트 밖 파일' 을 시험할 때는
  tmp/secret 같은 다른 자리를 쓴다.
- **이미지 `path` 를 쓰는 SQL(images 에 넣기·`SET path`)을 새로 만들면 `rel` 도 함께 적을 것** — `tests/test_image_relpath.py` 가 패키지의
  SQL 문자열을 ast 로 모아 본다.
- **바깥 패키지를 새로 import 하면 `pyproject.toml` 에 넣고 잠금을 다시 만들 것**(`python locks/compile.py`) — `tests/test_deps.py` 가
  src·tests·wsl·tools 의 import 를 ast 로 모아 범위에 있는지 본다. import 이름과 배포 이름이 다르면 그 파일의 `DIST`(PIL→pillow 등)에,
  일부러 다른 venv 에 두는 것은 `ELSEWHERE`(transformers — ovd_propose)에 적는다.
- **테스트는 세 OS 의 CI 에서 돈다 — Windows 를 가정하지 말 것.** 드라이브 경로(`to_linux`)·줄끝·대소문자(Windows 와 macOS 기본 디스크는
  안 가린다 — `normcase`·`resolve` 는 글자를 그대로 두니 '같은 폴더인가' 는 있는 것끼리 `os.path.samefile`, 테스트의 기대는 다른 대소문자
  경로가 `exists()` 인지로 가른다). macOS 길은 Windows 에서도 흉내로 돈다 — `os.path.normcase` 를 글자 그대로 두는 함수로, `Path.resolve`
  를 `os.path.abspath` 로 갈기(`test_refiner.py`·`test_export_guards.py` 끝).
- **새 프로젝트·설정 파일을 만드는 테스트는 `autolabel.config.ROOT` 를 임시 폴더로 갈 것**(`tests/test_project_classes.py` 의 픽스처
  `root`) — 만든 설정의 상대경로가 거기로 풀린다. 안 갈면 저장소의 `data/` 에 쓴다. **그런 테스트에서 중간에 `monkeypatch.undo()` 를
  부르지 말 것** — 픽스처가 건 ROOT 까지 풀려 그 뒤의 코드가 저장소의 `data/`·`models/` 에 쓴다. 갈아 끼운 것만 `setattr` 로 되돌린다.
- **경합은 틈을 넓혀 정해진 순서로 만든다** — 무작위 반복으로 잡지 말 것. 느린 가짜(`time.sleep` 하는 `ultralytics` 대역을
  `sys.modules` 에, pop 이 느린 사전 `SlowDict`)와 스레드 둘, `join(timeout=…)` 뒤 '멈췄다' 단언. 서버 경합은 대역이 Event 로 멈춰 있는
  사이 둘째 요청을 보낸다 — **서버는 제 Store 를 따로 여니 대역은 인스턴스가 아니라 클래스에 걸고**, 스레드는 daemon 으로 두고
  `finally` 에서 풀어 줄 것(안 풀면 실패할 때 TestClient 를 닫다 멈춘다).
- `ingest_batch` 를 감싸 다른 일(진짜 폴더 스캔 등)을 먼저 돌리는 대역은 **다시 들어오면 그대로 넘길 것** — 스캔 자신도
  `ingest_batch` 를 불러 끝없이 돈다(`test_import_aihub_mv.scan_first`).
- sqlite 주소는 `Path.as_uri()` 로 만든다 — `tests/test_tools_edges.py` 가 경로 글자를 `file:` 뒤에 f-string 으로 이어 붙이는 줄을
  tools·패키지·wsl 의 .py 에서 글자로 찾아 막는다(**주석에 그 꼴을 예로 쓰면 걸린다**).
- 화면 배치·연결은 테스트가 글자로만 보니 브라우저로 볼 때는 **합성 데이터 사본 서버**에서 — 사용자 데이터를 `LAL_USER_DATA` 로 임시
  폴더에(합성 그림, `backup.keep: 0`) 두고, `.claude/launch.json` 은 잠깐 그 서버로 바꿨다가 되돌린다.
- `tools/test_baseline.py`·`test_tiles.py` 는 테스트가 아니다(`pytest.ini` 가 `tests/` 만 모은다). 테스트가 못 보는 것: 화면 조작(이벤트 처리기의 연결·그림),
  학습·추론, `trainer.py`·`train_wsl.py` 에 따로 있는 이어하기 로직(함정 8), WSL·Runpod, `tools/`.
