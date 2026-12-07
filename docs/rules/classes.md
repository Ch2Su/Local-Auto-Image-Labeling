# 클래스·새 프로젝트·시작 모델 — 코드 규칙 전문

`src/autolabel/CLAUDE.md` 에서 글자 그대로 옮겨 온 절이다(2026-12-06 — 늘 실리는 파일을 줄이려고. 그 파일에는 요약만 남겼다).
**`classmap.py`·`projects.py`, `store.py` 의 클래스 함수(`set_classes`·`add_class`·`remove_last_class`·adopt), `ingest.py` 의 클래스 잇기,
서버의 클래스·모델·새 프로젝트 API, 그리고 클래스 목록을 쓰는 도구(`import_proposals`·`merge_class`)를 고치기 전에 읽을 것.** 화면 쪽
(`web/project.js`·클래스 칸)은 `src/autolabel/web/CLAUDE.md`. 글 속의 '위·아래 …' 는 이 파일이나 `src/autolabel/CLAUDE.md`, 없으면 루트
CLAUDE.md 의 절이다.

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
  트랜잭션 안에서 볼 것.** **번호가 다시 쓰여도(맨 끝을 지우고 같은 번호로 새 클래스를 더함) 옛 이름으로 쓰지 않는다**(2026-12-07 리뷰):
  화면의 박스 저장은 쓰는 클래스의 `{번호: 이름}`(`class_names` — 화면 `usedClassNames`)을, 같은 자리 일괄 수정은 받는 이름(`to_name`)을
  싣고 서버가 같은 트랜잭션에서 견준다(`store._check_classes` → `ClassesChanged`, 409 `classes_changed` — `conflict` 키 없이. 화면은 그린
  것을 남긴 채 자동 저장을 멈추고 목록을 다시 받아 새 이름으로 저장할지 묻는다). 자동 라벨링은 시작할 때 읽은 이름을
  `apply_prediction(class_names=)` 로 넘겨 그 장을 '바뀐 장' 으로 넘긴다. **이름을 안 싣는 옛 클라이언트·도구는 번호만 본다**(지우기만 막음).
  `tests/test_class_reuse.py`.
- `classes.txt` 를 못 써도 클래스 바꾸기는 성공이다(DB 가 기준) — 서버의 더하기·지우기·목록 바꾸기와 `projects.change_model` 은
  `config.write_classes_txt` 로 쓰고 못 쓰면(`data.classes_txt` 가 경로가 아니어도) 응답의 `warning`. `create_project`·
  `ingest.discover_classes`·`tools/merge_class.py` 는 직접 쓰고 못 쓰면 멈춘다. 내보내기의 `classes.txt` 는 다른 파일이다.
- **클래스 칸의 수(`store.class_box_counts`)는 가릴 영역이 반 이상 덮은 박스를 빼고 `masked` 로 따로 센다**(`/api/state` 의 `class_boxes`
  를 읽는 `tools/auto_capture.py` 의 가중도 그 뜻 — 전부가 필요하면 `drop_masked=False`). 판정은 이미지별 (rev, updated_at, 박스·영역 줄
  수)로 캐시한다(`_hidden_counts`·`_hidden_fits` — 앱 밖의 `INSERT OR REPLACE` 를 견딘다) — **rev 를 올리지 않고 박스·영역을 바꾸는 길을
  만들지 말 것.** 다시 재는 SQL·덮는 몫은 잠금 **밖에서** 한다. 화면 '현재' 는 `classRowInfo` 가 같은 판정
  (`maskCover ≥ MASK_DROP`) — 고치면 둘 다. 왼쪽 필터 칸의 수(`renderClassFilter`)는 `total + masked`.
