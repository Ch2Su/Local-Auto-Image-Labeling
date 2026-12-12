# tools/ — 도구마다 하는 일과 조심할 것

글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절을, 파일 경로는 저장소 루트 기준을 가리킨다. 옵션·출력 자리·동작의 자세한 것은 각 도구의
`--help`·머리말에 있으니 여기에는 하는 일 한 줄과 조심할 것만 둔다. 도구를 더하거나 동작을 바꾸면 이 표를 고칠
것. 날짜·검증 번호는 빼고 둔다(줄이기 전 판은 `git show ddcacb8:tools/CLAUDE.md`).

**도구를 새로 만들 때:**
- YOLO 를 올리거나 그런 도구의 함수를 가져다 쓰면 `tests/test_yolo_io.py` 의 모델 도구 목록에 넣는다.
- sqlite 는 `Path.as_uri()` 주소로 연다 — 경로 글자를 `file:` 뒤에 이어 붙이면 경로의 `#`·`?` 뒤가 잘려 읽기 전용이 풀리고 빈 파일이
  생긴다(`tests/test_tools_edges.py` 가 글자로 막는다).
- DB 를 고치는 도구는 그사이 바뀐 이미지를 편집 버전 `rev` 로 가려낸다(`updated_at` 은 같은 초를 못 가른다).
- 그림을 DB 에 넣는 도구는 `ingest_batch(adopt=True)` 로 넣고 도메인도 같은 트랜잭션에 넣는다 — 그사이 폴더 스캔이 먼저 등록한 빈 행을
  그 자리에서 채운다.
- Claude 가 열지 않는 그림(AI Hub — 루트 '먼저 물을 것', ITS·ROAD PLUS 프레임 — 아래 `track_eval` 줄)의 크롭·대조 시트를 만드는 도구는
  수치로 확인하게 짜고, 시트는 경로만 알려 사용자가 본다.

**DB 무결성** — 아래 표의 `test_baseline`(build_split 보다 먼저 읽는 클래스 이름까지 — `test_tiles` 도 같은 함수)·`track_eval`(프로젝트 클래스 읽기)·`label_qa`·`label_qa_claude`·`merge_class`·`import_aihub_pm`·`import_aihub_mv`·`import_proposals`·`crop_images`·`mask_images`·`domain_review`·`build_vehicle_crops`·`work_batch`(와 `build_subset_dataset` — 그 줄)는 앱 밖에서 쓴 꼴의 줄(integrity.py)이 있는 DB 와 더 새 프로그램이 만든 DB(스키마 번호가 더 큼)를 열지 않고 `[중단]` 하고 멈춘다(traceback 없이 — `integrity.RefusedDB` 를 잡는다, 손상의 고치기는 `labeler.py repair`). DB 를 여는 도구를 새로 만들면 같은 길로(`integrity.open_readonly`, `tests/test_tools_edges.py` 의 `TOOL_RUNS`).
**보기만은 DB 를 만들거나 올리지 않는다** — `Store` 로 여는 `crop_images`·`mask_images`·`import_proposals` 는 `--apply` 가 없으면
먼저 `store.preview_problem` 으로 보고, DB 가 없거나 옛 스키마(열면 사본을 뜨고 올린다)면 `[중단]` 한다(검수 서버를 한 번 켜서 올린 뒤
다시). `Store` 로 여는 보기만 도구를 새로 만들면 같은 확인을(`tests/test_tools_edges.py` 의 `PREVIEW_RUNS`).
**클래스 이름 → 번호를 목록의 자리로 셈하는 도구(`import_proposals`·`merge_class`)는 classes 표의 번호에 빈 자리가 있으면 멈춘다**
(`store.class_numbering_problem` — 빈 자리 뒤에서는 자리와 번호가 어긋난다).

| | |
|---|---|
| `tools/test_baseline.py` | 지금 DB 라벨로 test 를 잰다(DB 읽기 전용, `--domains`·`--history`). **`--out` 에 이미 있는 폴더는 기본 자리 아래이거나 이 도구의 표식(`.test_split_out.json`)이 있을 때만 비운다**(`test_tiles.py` 도 같은 `build_split`). test 의 가릴 영역은 채점에서 뺀다(루트 'UI 조작'). 무결성 검사에 걸리면 `--out` 을 비우기 전에 멈춘다. `--data <yaml>` 이면 그 세트의 `--split` 을 잰다(그 분할이 없으면 멈춘다) |
| `tools/label_qa.py` | 승인 라벨과 예측이 어긋나는 곳·라벨끼리 겹친 곳을 후보 CSV·대조 시트로(DB 읽기 전용). 가릴 영역이 반 이상 덮은 것과 모델이 모르는 클래스(옛 8클래스 가중치로 돌리면 responder·cone)는 견주지 않는다. |
| `tools/label_qa_claude.py` | missing 후보를 Claude API 로 거르는 파일럿 — API 키 필요, 아직 한 번도 호출 안 함. **후보의 크롭을 밖(Claude API)으로 보낸다 — 저장소에서 그림을 인터넷으로 보내는 코드는 이것 하나다.** 밖으로 보내면 안 되는 그림(`local_only`: 출처 `aihub_pm`·`aihub_mv` 이거나 카메라 키가 `ah-`·`its-` 로 시작, 또는 `cameras.yaml` 의 장소에 ITS 돌발 영상 이름(`its_incident_clips.clip_name` 의 꼴 — 카메라 번호는 그 도구의 `_CAM_ID` 전부)이 든 카메라 — 손으로 고른 키로 등록한 ITS 프레임은 가려내지 못한다)은 후보·대조군 어디에도 싣지 않는다(`--dry-run` 도, 끄는 옵션 없음 — 그 후보는 사람이 본다). 출처 이름은 `import_aihub_pm` 의 `SOURCE` 와 같아야 하고 키 검사는 그 도구의 `KEY_RE` 보다 넓어야 한다(`tests/test_label_qa_claude.py` 가 견준다). 밖으로 못 보내는 데이터셋이 또 생기면 `LOCAL_ONLY_SOURCES` 에 더할 것. **클래스를 더하면 `CLASS_NOTES`·`INSTRUCTION` 도 볼 것**. 못 여는 그림(깨진 파일·손상 EXIF)의 항목은 그 실행에서 빼고 알린다(`items.json` 에는 남는다). |
| `tools/merge_class.py` | 맨 끝 클래스를 다른 클래스로 합친다(이력을 남긴다. 기본은 보기만, `--apply` 때 DB 를 먼저 뜬다. config.yaml 에서 먼저 빼야 돈다). 서버의 맨 끝 클래스 지우기와 달리 목록 밖 정수 번호는 보지 않는다. 승인 박스 수는 목록 밖 번호(음수 포함)를 `cls_<번호>` 로 센다. classes.txt 는 서버와 같은 `config.write_classes_txt` 로 쓰고, 못 써도 합친 뒤라 경고만 한다 |
| `tools/import_aihub_pm.py` | AI Hub '개인형 이동장치 안전 데이터' 프레임을 검수 대기로 넣는다 — AI Hub 박스(탄 사람 + 탈것 한 박스)는 단서로만 쓰고 운영 모델 예측 + 후보(출처 `aihub`)로 넣는다. `--check <폴더>` 는 손으로 고른 그림의 겹침(같은 그림·영상·자리)을 목록으로만 알린다 — **'같은 자리' 는 넉넉한 어림이라 알려 준 번호의 그림을 사람이 검수 화면에서 견줘 본다.** **`ah-` 로 시작하는데 `ah-NNNN` 꼴이 아닌 키(`ah-101`)는 겹침 점검에서 빠진다** — 도구는 알리기만 하니 검수 화면의 카메라 '고치기' 로 키를 바꿀 것. **`labeler.py label --all` 금지**(후보를 예측으로 덮는다). **약관: 이 그림(`ah-*`)을 git·Runpod·Roboflow 등 밖으로 올리지 말 것**(제3자 제공 금지·국외 반출은 합의 필요 — 올려야 하면 사용자에게 먼저). **Claude 는 대조 시트(`preview_*.jpg`)와 넣은 그림을 열지 않는다**(셈·목록으로 확인하고 시트는 경로를 알려 사용자가 본다) |
| `tools/import_aihub_mv.py` | AI Hub '다각도 CCTV 생활안전 데이터' 영상의 키프레임을 검수 대기로 넣는다 — 라벨에 카메라 번호가 없어 **장소 번호(P) 하나 = 카메라 키 `ah-NNNN` 하나**(다시 돌리면 같은 장소는 같은 키). 한 키에 위치가 다른 카메라가 섞이니 **그 키들에서는 같은 자리 일괄 수정·가릴 영역 템플릿을 쓰지 말 것**(grp·템플릿이 카메라째라 다른 화면을 섞는다). `import_aihub_pm` 의 단서 규칙·`same_camera`·시트를 가져다 쓴다. **`labeler.py label --all` 금지**, **약관 — git·Runpod·Roboflow 로 내보내지 말 것**(출처 `aihub_mv` 는 `label_qa_claude.LOCAL_ONLY_SOURCES` 에 있다), **Claude 는 시트·넣은 그림을 열지 않는다** |
| `tools/ovd_propose.py` | OWLv2(이름만 주면 찾는 검출기)로 출동 차량·라바콘 후보를 JSONL 로. **다른 가상 환경**(transformers — 이 PC 에 있는지는 `CLAUDE.local.md`, 없으면 만들기 전에 물을 것)으로 돌고 DB 를 열지 않는다. 입력은 아래 `list` 가 쓴 TSV |
| `tools/import_proposals.py` | 그 후보로 responder·cone 박스를 만들어 검수 대기로(`list` → `apply` → `restore`). `--apply` 하면 **승인 이미지는 검수 대기로 간다**(박스·상태를 한 쓰기에서 편집 버전 rev 로 견줘 쓴다 — 고른 뒤 바뀐 장(휴지통 포함)은 '그사이 바뀜' 으로 건너뛴다) — 검수 UI '변경 내역' 에서 되돌린 뒤 `restore` 로 옛 승인을 되살린다(`restore --apply` 도 DB 를 먼저 뜨고, 목록을 본 뒤 바뀐 장은 건너뛴다). 결과·목록은 `runs/ovd/`(git 밖 — 이미지 경로 목록이라). 붙일 번호(responder·cone — 맨 끝 번호 다음부터)를 이미 쓰는 박스(목록 밖 번호)가 있으면 보기만이 번호별 수·이미지 id 와 `--adopt-boxes 8=3,9=1` 을 찍고, `--apply` 는 그 플래그(찍힌 수 그대로)가 있을 때만 붙인다 — 없거나 다르면 DB 를 뜨기 전에 멈추고, 붙이는 사이 바뀌면 그때까지 붙인 클래스를 말하고 멈춘다(그 클래스와 떠 둔 사본은 남는다). DB 에 붙일 클래스와 대소문자·앞뒤 빈칸만 다른 이름(화면에서 더한 'Cone')이 있으면 붙이지 않고 멈춘다(`store.add_class` 도 `ClassNameClash` 로 막는다). DB 사본 이름은 같은 초에도 겹치지 않는다 |
| `tools/crop_images.py` | DB 이미지를 사각형 영역으로 잘라 바꾼다 — 박스·가릴 영역은 그 좌표로 옮기고 **상태(승인·검수 대기·휴지통)는 그대로**. **영역·크기는 EXIF 회전을 적용한 화면 기준 픽셀이다**(DB 의 width/height 는 회전 전 원시 크기). 이력 source 'crop' — 그 전 이력으로 되돌리기는 서버가 막는다(409). **돌린 뒤 검수 화면을 새로 고칠 것**(`--recrop` 과 같은 이유). 일부만 자른 뒤 나머지를 다시 돌릴 때는 그 장만 고를 것 — 이미 자른 장과 크기가 달라 처음 범위로는 '크기가 섞였다' 로 멈춘다. 잃는 박스의 클래스 이름은 목록 안의 번호만(음수 등은 숫자 그대로). DB 사본·보관 폴더 이름은 같은 초에 두 번 돌려도 겹치지 않고(`store.free_backup_path` — `_2`·`_3`), 보관 폴더 이름이 이미 있으면 DB 사본을 뜨기 전에 멈춘다. 보관 폴더 안에서 옛 파일 이름이 겹치면(다른 폴더의 같은 이름) `<이름>__id<번호>` 로 옮기고 `manifest.tsv` 의 `kept_as` 에 적는다 |
| `tools/mask_images.py` | DB 이미지에 **가릴 영역**(검수 화면 `M` 과 같다 — 아래 'UI 조작')을 명령으로 넣는다(사각형만 — 다각형은 검수 화면에서). test 이미지에도 넣는다(채점에서 빼는 자리). 검수 우선순위(목록의 색)도 쓴 영역으로 같은 쓰기에서 다시 매긴다(`set_masks(score=)` — 설정의 `review.*` 띠). 확인한 뒤에 그 장을 고치면 편집 버전(rev)으로 '도는 사이 바뀐 것' 에 들어간다. DB 사본 이름은 같은 초에 두 번 돌려도 앞 사본을 덮지 않는다 |
| `tools/extract_frames.py` | 영상에서 프레임을 뽑아 `unlabeled/<카메라>/` 에(카메라는 `cameras.yaml` 에 먼저 등록). 눈으로 골라 넣는 것은 검수 UI 의 **'영상 캡처' 탭** — 같은 이름이고, 이름·변화량 함수는 `src/autolabel/capture.py` 한 곳에 있다 |
| `tools/its_incident_clips.py` | 국가교통정보센터(ITS) 돌발상황(사고·고장·공사) 지점 반경 안의 가장 가까운 CCTV 의 '최근 30초' mp4 를 `data/visible/its/clips/` 로 받는다. **기본은 미리 보기**, `--apply` 로 받는다. **API 횟수가 든다**(돌발 1회 + 목록 2회 — 목록은 `its/cache` 에 20시간 다시 씀, `--events-file` 이면 돌발 0회. 월 한도 있음). 키는 환경 변수 `ITS_API_KEY`(값·요청 주소를 찍지 말 것). DB·`cameras.yaml` 은 안 건드린다 — 받은 영상은 영상 캡처 탭·`auto_capture.py` 로 넣고, `its-<번호>` 는 등록된 카메라가 아니다. 거리는 좌표끼리라 현장이 보이는지는 받아서 봐야 안다. `manifest.jsonl` 에 실제 지명이 들어간다(git 밖에만). 조사는 docs/provenance.md 의 ITS 절 |
| `tools/auto_capture.py` | 영상 캡처의 '고르기' 를 운영 가중치로 대신한다. **검수 서버의 캡처 API 를 그대로 부르니 서버가 켜져 있어야 한다**(이름·카메라 추정·자동 카메라·스캔 잠금을 capture.py 한 곳에 두려고). **기본값은 공개 영상 두 편·yolo26n(COCO)·CPU 로만 정한 첫 값**이다 — `data/visible/autocapture/frames/*.jsonl` 로 다시 맞출 것. 같은 카메라의 영상 여러 개는 `--camera` 로 묶을 것(아니면 영상마다 vid-NN) |
| `tools/embed_overlap.py` | 옛 학습 데이터(운영 m 이 배운 옛 DB 의 approved·train)와 지금 DB 의 이미지가 **같은 장소**를 찍었는지 이미지 임베딩으로 견준다(DB 둘 다 읽기 전용). `--features dinov2` 는 **이 PC 의 `.venv` 에 timm 이 없어 `C:\venvs\lal-dino` 로 돈다**(`.venv` 에는 아무것도 깔지 않는다 — 설치법은 docs/experiments.md 11-29 절). 문턱(같은 카메라 짝의 5번째 백분위)은 **날·줌이 다른 같은 장소에는 너무 엄하니 순위와 시트로 볼 것**. 이름에 `ah` 가 든 시트는 AI Hub 그림이라 **Claude 는 열지 않는다**. **저장소에는 `--anon` 이 쓴 `summary_*.anon.json`(새 카메라 키를 `cNN` 으로)만 옮긴다** — 새로 모은 카메라의 키는 지명의 줄임말이라 git 에 넣지 않는다. 대응 `camera_labels.json` 은 git 밖에만 |
| `tools/track_eval.py` | 영상에 운영 검출기 + Ultralytics 추적기를 돌려 트랙이 얼마나 이어지는지 **정답 없이** 잰다(docs/tracking.md 1단계 — DB·가중치·영상은 읽기만). conf 를 안 주면 `track()` 기본 0.1(자동 라벨링 0.25 와 다르다). 처리 fps 를 낮추면 끊김률은 줄어 보이지만 확인 못 한 새 트랙은 아예 안 나오니 **추적 몫(`coverage`)과 함께 볼 것**. 결과는 git 밖 `data/visible/its/track/<태그>/`. **ITS·ROAD PLUS 그림이라 Claude 는 프레임·시트를 열지 않는다**(경로만 알린다). **lap 이 필요하다**(pyproject 묶음 `track` — `YOLO_AUTOINSTALL=false` 라 없으면 멈춘다). 학습이 도는 동안 돌리지 말 것(같은 GPU). 기본(FFmpeg) 디코더가 프레임을 못 푸는 영상(`capture.open_video` 가 MSMF 로만 읽는 것 — ITS 의 색공간 `ycgco` mp4)은 Ultralytics 로는 프레임이 0개라 `[건너뜀]` 으로 뺀다(영상 캡처 탭·`extract_frames` 는 MSMF 로 읽는다). **이름이 같은 영상**(다른 폴더·확장자·대소문자만 다른 것)이 있으면 결과가 서로 덮으니 멈춘다 — 이름을 바꾸거나 따로 돌릴 것. `--tag` 는 결과 폴더 바로 아래 이름 하나. 시트는 `write_jpg`(인코딩한 바이트를 파이썬으로 쓴다)로 — `cv2.imwrite` 는 Windows 의 한글 경로에서 아무 말 없이 실패한다(`track_compare` 도 이것을 쓴다) |
| `tools/track_compare.py` | `track_eval.py` 의 두 실행(같은 가중치·입력 크기·처리 간격·처리한 프레임 수 — `--max-frames` 가 다르면 멈춘다)을 같은 프레임에서 맞대어 **한쪽만 이은 곳(ID 바뀜 후보)**을 센다(읽기만). **cross 는 '둘이 다르게 이었다' 일 뿐이라 기준과 견줄 쪽을 바꿔서도 돌릴 것.** 시트는 짧은 변 `--sheet-min-side`(32px) 이상인 것만, `--context`(0.5초) 앞뒤 칸을 더해 `swaps_sheet_min32.jpg` 로 — 거르지 않은 시트는 사람이 같은 차인지 못 갈랐다(둘 다 0 이면 옛 `swaps_sheet.jpg`). 결과는 git 밖. `--base`·`--other` 도 이름 하나(`track_eval.tag_problem`). **Claude 는 시트를 열지 않는다** |
| `tools/domain_review.py` | 도메인(CCTV·비CCTV·드론)·태그 점검(DB 읽기 전용) — **의심일 뿐이다.** `--mark-seen`(본 것을 `seen.csv` 에 적어 다음부터 뺀다)·`--mark-tag <태그>`(일부가 빠진 태그 표 — `--mark-seen` 은 이 표를 적지 않는다)는 사람이 그 목록을 다 본 뒤에만 할 것 |
| `tools/prune_seed_json.py` | 시드 COCO json 에서 파일이 없는 이미지 항목과 그 annotations 를 뺀다(scan 의 'JSON 에 있으나 파일이 없는 이미지' 를 없앤다, DB 는 안 건드림). 기본은 보기만·`--apply`. 원본 json 은 `seed_coco` 밖 `seed_json_backup/<시각>/` 에 뜨고, 다시 읽어 남은 이미지·박스가 같은지 본 뒤 다르면 되돌린다. 한 json 의 절반 넘게 없거나 id 가 겹치거나 원래 모양으로 다시 저장할 수 없으면 아무것도 쓰지 않는다(절반은 `--force`) |
| `tools/build_subset_dataset.py` | 조건(도메인·태그·뺄 클래스)에 맞는 승인 이미지만 골라 **실험용** 학습 세트를 만든다(원본 DB 는 읽기 전용 사본으로, 프로젝트 DB·데이터는 안 건드린다). `--force-split test` 는 평가 전용 세트다. `--paint-masks` 는 가릴 영역을 그림에 칠한다 — 평소 test 점수와 견주지 말 것. 원본 DB 에 앱 밖에서 쓴 꼴의 줄(integrity.py)이 있으면 열지 않고 1 로 끝나고(고치기 `labeler.py repair`), `build()` 도 `<out>` 을 만들기 전에 멈춘다(인자 오류 — `--paint-masks` 단독·test 가 아닌 `--force-split` — 도 그 전에). 그 뒤 단계에서 멈춰도(Ctrl+C·디스크 참 포함) 이 호출이 만든 것만 지우니 원본을 고친 뒤 같은 `--out` 으로 다시 돌릴 수 있다(못 지우면 예외에 `[경고]` — 그 폴더를 지운 뒤 다시). 대소문자만 다른 예전 두 클래스('car'·'Car')가 든 원본도 그대로 만든다. 보기의 클래스별 박스 수는 목록 밖 번호(음수 포함)를 `cls_<번호>` 로 센다. 만든 세트·기준선은 docs/experiments.md '새 풀 프레임 데이터', pod 절차는 docs/runpod.md |
| `tools/build_vehicle_crops.py` | 승인 이미지의 차량 박스를 **원본 해상도로** 잘라 VehicleRefiner 실험용 크롭 세트를 만든다(설계는 docs/vehicle-refiner.md, DB 는 읽기 전용). **AI Hub 크롭은 `local_only=1`** — 그 폴더를 PC 밖으로 옮기지 말 것, **Claude 는 크롭·대조 시트를 열지 않는다**(수치로만 확인) |
| `tools/train_refiner.py` | VehicleRefiner 1단계 학습(docs/vehicle-refiner.md '4'). 내려받지 않는다 — torchvision 백본은 **torch 캐시에 없으면 멈추고**(ConvNeXt 를 받는 것은 사용자 허락), `dino:` 는 **timm 이 있는 `C:\venvs\lal-dino` 로** 돌며 `HF_HUB_OFFLINE=1` 이라 캐시에 없으면 멈춘다 |
| `tools/eval_refiner.py` | VehicleRefiner 1단계 평가(`a0`·`report`·`merge`·`ensemble`). `ensemble` 은 실행들의 OOF 를 같은 가중으로 softmax 평균한다 — **OOF 로 가중을 고르지 말 것** |
| `tools/scheduled_stop.py` | 정해진 시각에 웹 UI 학습을 정상 중단(탭 서버에서는 `/api/projects` 로 학습 중인 프로젝트를 찾는다) |
| `tools/work_batch.py` | 이미 있는 이미지를 작업 배치 하나로 묶는다(src/autolabel/CLAUDE.md '작업 배치'). 기본은 보기만(DB 읽기 전용), `--apply` 는 배치와 이미지의 `work_batch` 만 쓴다 — 상태·박스는 그대로. 검수 서버가 켜져 있어도 된다 |

**(고치지 않음) DB 사본 이름을 아직 초 단위 시각만으로 짓는 도구** — `import_aihub_pm`·`import_aihub_mv`(사본 `labeling.db.bak_<태그>_<시각>`)·`prune_seed_json`(`seed_json_backup/<시각>/`). 같은 초에 두 번 돌리면 둘째가 앞 사본을 덮는다 — 넣기가 몇 초 넘게 걸려 겪기 어렵지만, 고칠 때는 `store.free_backup_path` 로(crop·mask·merge·import_proposals 는 옮겼다).

**AI Hub 원본 폴더는 사용자가 지웠다** — `import_aihub_pm`·`import_aihub_mv` 의 기본 `--root`
(`E:\datasets\…`)가 없어, 그대로 돌리면 둘 다 '폴더가 없습니다 (--root)' 로 멈춘다. 다시 쓰려면 AI Hub 에서 다시 받아 `--root` 로 준다
(docs/provenance.md).

**뺀 도구 (2026-12-06 사용자 결정)** — 데이터가 없어졌거나 끝난 실험의 도구: `import_o365`·`probe_scale`·`finetune`·
`build_aihub014_pretrain`(+ `wsl/pretrain_014.sh`)·`import_virat`·`import_roadplus`·`legacy_groups`. 다시 쓰려면
`git show 538c875:tools/<이름>.py`(셸은 `wsl/pretrain_014.sh`)로 되살린다 — 그때의 테스트(`tests/test_build_aihub014.py`)도 같은 커밋에
있다. `domain_review` 가 빌려 쓰던 임베딩·이름 계열·글꼴 함수는 그 파일로 옮겼다(임베딩 캐시 자리 `data/visible/legacy_groups` 는 그대로).
