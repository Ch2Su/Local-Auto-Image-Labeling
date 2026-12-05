# tools/ — 도구마다 하는 일과 조심할 것

글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절을, 파일 경로는 저장소 루트 기준을 가리킨다. 옵션·출력 자리·동작의 자세한 것은 각 도구의
`--help`·머리말에 있으니 여기에는 하는 일 한 줄과 조심할 것만 둔다. 도구를 더하거나 동작을 바꾸면 이 표를 고칠
것.

**도구를 새로 만들 때:**
- YOLO 를 올리거나 그런 도구의 함수를 가져다 쓰면 `tests/test_yolo_io.py` 의 모델 도구 목록에 넣는다.
- sqlite 는 `Path.as_uri()` 주소로 연다 — 경로 글자를 `file:` 뒤에 이어 붙이면 경로의 `#`·`?` 뒤가 잘려 읽기 전용이 풀리고 빈 파일이
  생긴다(`tests/test_tools_edges.py` 가 글자로 막는다).
- DB 를 고치는 도구는 그사이 바뀐 이미지를 편집 버전 `rev` 로 가려낸다(`updated_at` 은 같은 초를 못 가른다).
- 그림을 DB 에 넣는 도구는 `ingest_batch(adopt=True)` 로 넣고 도메인도 같은 트랜잭션에 넣는다 — 그사이 폴더 스캔이 먼저 등록한 빈 행을
  그 자리에서 채운다.
- Claude 가 열지 않는 그림(AI Hub — 루트 '먼저 물을 것', ITS·ROAD PLUS 프레임 — 아래 `track_eval` 줄)의 크롭·대조 시트를 만드는 도구는
  수치로 확인하게 짜고, 시트는 경로만 알려 사용자가 본다.

| | |
|---|---|
| `tools/test_baseline.py` | 지금 DB 라벨로 test 를 잰다(DB 읽기 전용, `--domains`·`--history`). **`--out` 에 이미 있는 폴더는 기본 자리 아래이거나 이 도구의 표식(`.test_split_out.json`)이 있을 때만 비운다**(`test_tiles.py` 도 같은 `build_split`). test 의 가릴 영역은 채점에서 뺀다(루트 'UI 조작') — 11-24 전 기록과는 박스 수가 다를 수 있다. 클래스 번호가 정수가 아닌 박스(앱 밖에서 쓴 2.5·글자)가 그 분할에 있으면 `--out` 을 비우기 전에 `[중단]`(그 박스·이미지 id·찾는 SQL — src/autolabel/CLAUDE.md 의 그 규칙) |
| `tools/label_qa.py` | 승인 라벨과 예측이 어긋나는 곳·라벨끼리 겹친 곳을 후보 CSV·대조 시트로(DB 읽기 전용). 가릴 영역이 반 이상 덮은 것과 모델이 모르는 클래스(지금 운영 모델의 responder·cone)는 견주지 않는다. 클래스 번호가 정수가 아닌 박스도 견주지 않고 `[경고]` 로 수만 알린다 |
| `tools/label_qa_claude.py` | missing 후보를 Claude API 로 거르는 파일럿 — API 키 필요, 아직 한 번도 호출 안 함. **후보의 크롭을 밖(Claude API)으로 보낸다 — 저장소에서 그림을 인터넷으로 보내는 코드는 이것 하나다.** 밖으로 보내면 안 되는 그림(`local_only`: 출처 `aihub_pm`·`aihub_mv` 이거나 카메라 키가 `ah-` 로 시작)은 후보·대조군 어디에도 싣지 않는다(`--dry-run` 도, 끄는 옵션 없음 — 그 후보는 사람이 본다). 출처 이름은 `import_aihub_pm` 의 `SOURCE` 와 같아야 하고 키 검사는 그 도구의 `KEY_RE` 보다 넓어야 한다(`tests/test_label_qa_claude.py` 가 견준다). 밖으로 못 보내는 데이터셋이 또 생기면 `LOCAL_ONLY_SOURCES` 에 더할 것. **클래스를 더하면 `CLASS_NOTES`·`INSTRUCTION` 도 볼 것**. 클래스 번호가 정수가 아닌 박스는 라벨로 그리지 않고 `[경고]` 로 수만 알린다 |
| `tools/merge_class.py` | 맨 끝 클래스를 다른 클래스로 합친다(이력을 남긴다. 기본은 보기만, `--apply` 때 DB 를 먼저 뜬다. config.yaml 에서 먼저 빼야 돈다). 클래스 번호가 정수가 아닌 박스는 보기의 수에서 '정수가 아닌 번호' 한 칸으로 센다 — 글자 번호(`'car'`)가 든 이미지에 `--apply` 하면 그 장의 박스 저장(`_box_key`)이 ValueError 로 되돌려진다 |
| `tools/import_o365.py` | Objects365 사진을 검수 대기로 넣는다(위 'Objects365') |
| `tools/import_virat.py` | VIRAT 영상에서 장면마다 프레임을 뽑아 검수 대기로 넣는다 — 운영 모델 예측 + 모델이 그 자리에서 못 찾은 VIRAT 박스, 장면 = 카메라 `virat-XXYY`(docs/provenance.md 'VIRAT 가져오기'). `--recrop` 은 같은 행의 파일·크기를 바꾼다 — **돌린 뒤 검수 화면을 새로 고칠 것**(열려 있던 옛 화면이 옛 기준 박스를 잘린 이미지에 저장할 수 있다), 가릴 영역이 있는 이미지는 건너뛴다. **`labeler.py label --all` 금지**(VIRAT 박스까지 예측으로 덮는다) |
| `tools/import_aihub_pm.py` | AI Hub '개인형 이동장치 안전 데이터' 프레임을 검수 대기로 넣는다 — AI Hub 박스(탄 사람 + 탈것 한 박스)는 단서로만 쓰고 운영 모델 예측 + 후보(출처 `aihub`)로 넣는다. `--check <폴더>` 는 손으로 고른 그림의 겹침(같은 그림·영상·자리)을 목록으로만 알린다 — **'같은 자리' 는 넉넉한 어림이라 알려 준 번호의 그림을 사람이 검수 화면에서 견줘 본다.** **`ah-` 로 시작하는데 `ah-NNNN` 꼴이 아닌 키(`ah-101`)는 겹침 점검에서 빠진다** — 도구는 알리기만 하니 검수 화면의 카메라 '고치기' 로 키를 바꿀 것. **`labeler.py label --all` 금지**(후보를 예측으로 덮는다). **약관: 이 그림(`ah-*`)을 git·Runpod·Roboflow 등 밖으로 올리지 말 것**(제3자 제공 금지·국외 반출은 합의 필요 — 올려야 하면 사용자에게 먼저). **Claude 는 대조 시트(`preview_*.jpg`)와 넣은 그림을 열지 않는다**(셈·목록으로 확인하고 시트는 경로를 알려 사용자가 본다) |
| `tools/import_aihub_mv.py` | AI Hub '다각도 CCTV 생활안전 데이터' 영상의 키프레임을 검수 대기로 넣는다 — 라벨에 카메라 번호가 없어 **장소 번호(P) 하나 = 카메라 키 `ah-NNNN` 하나**(다시 돌리면 같은 장소는 같은 키). 한 키에 위치가 다른 카메라가 섞이니 **그 키들에서는 같은 자리 일괄 수정·가릴 영역 템플릿을 쓰지 말 것**(grp·템플릿이 카메라째라 다른 화면을 섞는다). `import_aihub_pm` 의 단서 규칙·`same_camera`·시트를 가져다 쓴다. **`labeler.py label --all` 금지**, **약관 — git·Runpod·Roboflow 로 내보내지 말 것**(출처 `aihub_mv` 는 `label_qa_claude.LOCAL_ONLY_SOURCES` 에 있다), **Claude 는 시트·넣은 그림을 열지 않는다** |
| `tools/build_aihub014_pretrain.py` | AI Hub '객체 분할용 한국형 비전 데이터' 를 **사전학습용 YOLO 세트**로 바꾼다(DB 에는 안 넣는다). 학습은 `wsl/pretrain_014.sh`(sync·train·resume — 테스트가 없는 스크립트라 고치면 WSL `/tmp` 의 버리는 폴더에서 손으로 볼 것). **AI Hub 그림이다 — 세트·가중치를 Runpod·git·Roboflow 로 옮기지 말 것.** `--sheet N` 의 대조 시트는 사람이 보고 Claude 는 열지 않는다 |
| `tools/import_roadplus.py` | ROAD PLUS(고속도로 교통정보) CCTV 를 OBS 로 녹화한 파일에서 **전체 화면으로 재생된 구간만** 골라 `unlabeled/<카메라>/` 에 프레임으로 쓴다. 카메라는 `cameras.yaml` 에 먼저(kind screen). 원본을 지우기 전엔 `--save-clips data\visible\videos`(구간마다 720p 영상 — ffmpeg 필요, 이미 뽑은 녹화면 `--no-frames`) |
| `tools/ovd_propose.py` | OWLv2(이름만 주면 찾는 검출기)로 출동 차량·라바콘 후보를 JSONL 로(2026-11-09). **다른 가상 환경**(`E:\OpenVocab\.venv` — transformers)으로 돌고 DB 를 열지 않는다. 입력은 아래 `list` 가 쓴 TSV |
| `tools/import_proposals.py` | 그 후보로 responder·cone 박스를 만들어 검수 대기로(`list` → `apply` → `restore`). `--apply` 하면 **승인 이미지는 검수 대기로 간다** — 검수 UI '변경 내역' 에서 되돌린 뒤 `restore` 로 옛 승인을 되살린다. 결과·목록은 `runs/ovd/`(git 밖 — 이미지 경로 목록이라) |
| `tools/crop_images.py` | DB 이미지를 사각형 영역으로 잘라 바꾼다 — 박스·가릴 영역은 그 좌표로 옮기고 **상태(승인·검수 대기·휴지통)는 그대로**. **영역·크기는 EXIF 회전을 적용한 화면 기준 픽셀이다**(DB 의 width/height 는 회전 전 원시 크기). 이력 source 'crop' — 그 전 이력으로 되돌리기는 서버가 막는다(409). **돌린 뒤 검수 화면을 새로 고칠 것**(`--recrop` 과 같은 이유). 정리된 이미지의 새 라벨 파일은 클래스 번호가 정수가 아닌 박스가 든 장만 건너뛰고 `[경고]` 에 적는다(다음 장은 이어 자른다) |
| `tools/mask_images.py` | DB 이미지에 **가릴 영역**(검수 화면 `M` 과 같다 — 아래 'UI 조작')을 명령으로 넣는다(사각형만 — 다각형은 검수 화면에서). test 이미지에도 넣는다(채점에서 빼는 자리) |
| `tools/finetune.py` | 해상도를 올리고 mosaic 을 끈 짧은 미세조정 → `models/best_ft960.pt`(운영 가중치는 `--promote` 때만 바꾼다). `runs/STOP` 으로 정상 중단(그때는 `--promote` 안 함), 기본 batch 는 모델 크기·imgsz 별 8GB 실측 한도 |
| `tools/probe_scale.py` | 모델 크기(n/s/m)를 같은 조건으로 비교 |
| `tools/extract_frames.py` | 영상에서 프레임을 뽑아 `unlabeled/<카메라>/` 에(카메라는 `cameras.yaml` 에 먼저 등록). 눈으로 골라 넣는 것은 검수 UI 의 **'영상 캡처' 탭** — 같은 이름이고, 이름·변화량 함수는 `src/autolabel/capture.py` 한 곳에 있다(`import_roadplus.py` 도 거기서 가져간다) |
| `tools/its_incident_clips.py` | 국가교통정보센터(ITS) 돌발상황(사고·고장·공사) 지점 반경 안의 가장 가까운 CCTV 의 '최근 30초' mp4 를 `data/visible/its/clips/` 로 받는다. **기본은 미리 보기**, `--apply` 로 받는다. **API 횟수가 든다**(돌발 1회 + 목록 2회 — 목록은 `its/cache` 에 20시간 다시 씀, `--events-file` 이면 돌발 0회. 월 한도 있음). 키는 환경 변수 `ITS_API_KEY`(값·요청 주소를 찍지 말 것). DB·`cameras.yaml` 은 안 건드린다 — 받은 영상은 영상 캡처 탭·`auto_capture.py` 로 넣고, `its-<번호>` 는 등록된 카메라가 아니다. 거리는 좌표끼리라 현장이 보이는지는 받아서 봐야 안다. `manifest.jsonl` 에 실제 지명이 들어간다(git 밖에만). 조사는 docs/provenance.md 의 ITS 절 |
| `tools/auto_capture.py` | 영상 캡처의 '고르기' 를 운영 가중치로 대신한다. **검수 서버의 캡처 API 를 그대로 부르니 서버가 켜져 있어야 한다**(이름·카메라 추정·자동 카메라·스캔 잠금을 capture.py 한 곳에 두려고). **기본값은 공개 영상 두 편·yolo26n(COCO)·CPU 로만 정한 첫 값**이다 — `data/visible/autocapture/frames/*.jsonl` 로 다시 맞출 것. 같은 카메라의 영상 여러 개는 `--camera` 로 묶을 것(아니면 영상마다 vid-NN) |
| `tools/embed_overlap.py` | 옛 학습 데이터(운영 m 이 배운 옛 DB 의 approved·train)와 지금 DB 의 이미지가 **같은 장소**를 찍었는지 이미지 임베딩으로 견준다(DB 둘 다 읽기 전용). `--features dinov2` 는 **이 PC 의 `.venv` 에 timm 이 없어 `C:\venvs\lal-dino` 로 돈다**(`.venv` 에는 아무것도 깔지 않는다 — 설치법은 docs/experiments.md 11-29 절). 문턱(같은 카메라 짝의 5번째 백분위)은 **날·줌이 다른 같은 장소에는 너무 엄하니 순위와 시트로 볼 것**. 이름에 `ah` 가 든 시트는 AI Hub 그림이라 **Claude 는 열지 않는다**. **저장소에는 `--anon` 이 쓴 `summary_*.anon.json`(새 카메라 키를 `cNN` 으로)만 옮긴다** — 새로 모은 카메라의 키는 지명의 줄임말이라 git 에 넣지 않는다. 대응 `camera_labels.json` 은 git 밖에만 |
| `tools/track_eval.py` | 영상에 운영 검출기 + Ultralytics 추적기를 돌려 트랙이 얼마나 이어지는지 **정답 없이** 잰다(docs/tracking.md 1단계 — DB·가중치·영상은 읽기만). conf 를 안 주면 `track()` 기본 0.1(자동 라벨링 0.25 와 다르다). 처리 fps 를 낮추면 끊김률은 줄어 보이지만 확인 못 한 새 트랙은 아예 안 나오니 **추적 몫(`coverage`)과 함께 볼 것**. 결과는 git 밖 `data/visible/its/track/<태그>/`. **ITS·ROAD PLUS 그림이라 Claude 는 프레임·시트를 열지 않는다**(경로만 알린다). **lap 이 필요하다**(pyproject 묶음 `track` — `YOLO_AUTOINSTALL=false` 라 없으면 멈춘다). 학습이 도는 동안 돌리지 말 것(같은 GPU) |
| `tools/track_compare.py` | `track_eval.py` 의 두 실행(같은 가중치·입력 크기·처리 간격)을 같은 프레임에서 맞대어 **한쪽만 이은 곳(ID 바뀜 후보)**을 센다(읽기만). **cross 는 '둘이 다르게 이었다' 일 뿐이라 기준과 견줄 쪽을 바꿔서도 돌릴 것.** 결과는 git 밖. **Claude 는 시트를 열지 않는다** |
| `tools/legacy_groups.py` | legacy 이미지의 장면 종류·카메라 후보·크롭 추정 초안(DB 읽기 전용) — 사전학습 임베딩을 평균 연결로 묶어 `data/visible/legacy_groups/` 에 CSV·대조 시트. 카메라 후보는 거칠다(웹 사진과 CCTV 크롭이 한 후보에 섞이기도 한다) |
| `tools/domain_review.py` | 도메인(CCTV·비CCTV·드론)·태그 점검(DB 읽기 전용) — **의심일 뿐이다.** `--mark-seen`(본 것을 `seen.csv` 에 적어 다음부터 뺀다)·`--mark-tag <태그>`(일부가 빠진 태그 표 — `--mark-seen` 은 이 표를 적지 않는다)는 사람이 그 목록을 다 본 뒤에만 할 것 |
| `tools/prune_seed_json.py` | 시드 COCO json 에서 파일이 없는 이미지 항목과 그 annotations 를 뺀다(scan 의 'JSON 에 있으나 파일이 없는 이미지' 를 없앤다, DB 는 안 건드림). 기본은 보기만·`--apply`. 원본 json 은 `seed_coco` 밖 `seed_json_backup/<시각>/` 에 뜨고, 다시 읽어 남은 이미지·박스가 같은지 본 뒤 다르면 되돌린다. 한 json 의 절반 넘게 없거나 id 가 겹치거나 원래 모양으로 다시 저장할 수 없으면 아무것도 쓰지 않는다(절반은 `--force`) |
| `tools/build_subset_dataset.py` | 조건(도메인·태그·뺄 클래스)에 맞는 승인 이미지만 골라 **실험용** 학습 세트를 만든다(원본 DB 는 읽기 전용 사본으로, 프로젝트 DB·데이터는 안 건드린다). `--force-split test` 는 평가 전용 세트다. `--paint-masks` 는 가릴 영역을 그림에 칠한다 — 평소 test 점수와 견주지 말 것. 클래스 번호가 정수가 아닌 박스는 보기에서 따로 알리고(`[경고]`) `--apply` 는 쓰기 전에 멈춘다. 11-12 에 만든 세트·기준선은 docs/experiments.md '새 풀 프레임 데이터', pod 절차는 docs/runpod.md |
| `tools/build_vehicle_crops.py` | 승인 이미지의 차량 박스를 **원본 해상도로** 잘라 VehicleRefiner 실험용 크롭 세트를 만든다(설계는 docs/vehicle-refiner.md, DB 는 읽기 전용). **AI Hub 크롭은 `local_only=1`** — 그 폴더를 PC 밖으로 옮기지 말 것, **Claude 는 크롭·대조 시트를 열지 않는다**(수치로만 확인) |
| `tools/train_refiner.py` | VehicleRefiner 1단계 학습(docs/vehicle-refiner.md '4'). 내려받지 않는다 — torchvision 백본은 **torch 캐시에 없으면 멈추고**(ConvNeXt 를 받는 것은 사용자 허락), `dino:` 는 **timm 이 있는 `C:\venvs\lal-dino` 로** 돌며 `HF_HUB_OFFLINE=1` 이라 캐시에 없으면 멈춘다 |
| `tools/eval_refiner.py` | VehicleRefiner 1단계 평가(`a0`·`report`·`merge`·`ensemble`). `ensemble` 은 실행들의 OOF 를 같은 가중으로 softmax 평균한다 — **OOF 로 가중을 고르지 말 것** |
| `tools/scheduled_stop.py` | 정해진 시각에 웹 UI 학습을 정상 중단(탭 서버에서는 `/api/projects` 로 학습 중인 프로젝트를 찾는다) |
| `tools/work_batch.py` | 이미 있는 이미지를 작업 배치 하나로 묶는다(src/autolabel/CLAUDE.md '작업 배치'). 기본은 보기만(DB 읽기 전용), `--apply` 는 배치와 이미지의 `work_batch` 만 쓴다 — 상태·박스는 그대로. 검수 서버가 켜져 있어도 된다 |

**AI Hub 원본 폴더는 2026-12-03 에 사용자가 지웠다** — `import_aihub_pm`·`import_aihub_mv`·`build_aihub014_pretrain` 의 기본 `--root`
(`E:\datasets\…`)가 없어, 그대로 돌리면 셋 다 '폴더가 없습니다 (--root)' 로 멈춘다. 다시 쓰려면 AI Hub 에서 다시 받아 `--root` 로 준다
(docs/provenance.md).
