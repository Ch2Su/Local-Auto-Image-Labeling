# 데이터·분할·DB·가중치·백업 — 전문

루트 `CLAUDE.md` 에서 글자 그대로 옮겨 온 절이다(2026-12-06 — 늘 실리는 파일을 줄이려고. 루트에는 늘 지킬 것만 요약해 두었다).
**규칙을 고치면 이 파일을 고치고, 루트의 요약은 뜻이 바뀔 때만 함께 고친다.** 글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절이다.
**데이터를 넣거나 옮기거나, 분할·DB 경로·스키마·가중치·백업을 손대기 전에 읽을 것.** 12-08 에 가중치·백업의 경위를 덜어 냈다(줄이기
전 판은 `git show 137f1ed:docs/rules/data.md`, 수치는 docs/experiments.md).

## 현재 데이터 상태

**2026-11-10 에 이미지를 전부 비우고 처음부터 다시 모은다**(사용자 결정 — 가릴 영역 `M` 이 생겨, CCTV 화면을 잘라 낸 크롭·스크린샷 대신
풀 해상도 캡처를 통째로 쓰고 필요 없는 곳은 덮으려고).

- **옛 데이터는 보관 폴더 `…\local_auto_labeling_archive\20261110\` 에 있다**(이 PC 의 위치와 그 사본은 `CLAUDE.local.md`, 담긴 것·
  되살리기는 그 폴더의 `ARCHIVE_INFO.txt`). 이미지 5,931장(legacy 시드·VIRAT·ROAD PLUS 프레임)과 비우기 직전 DB·작업별 DB 사본·분석
  결과, ROAD PLUS 구간 영상(`videos/` — **보관 폴더와 그 사본에만 있다**)이다.
- DB 는 같은 파일을 비웠다 — 클래스 10개와 id 번호(AUTOINCREMENT)는 이어지고 태그는 지웠다. **문서에 적힌 이미지 번호(8,031 이하)는 옛
  DB 의 것**이다 — 보관 폴더의 `labeling.db` 에서 찾는다. 비우기 전의 이 절은 `git show 25a3de6:CLAUDE.md`. 옛 test 점수
  (`runs/test_baseline/history.jsonl`, docs/experiments-old.md)는 새 test 와 견주지 않는다.
- 운영 가중치(`models/best.pt` — 아래 '가중치')로 새 이미지를 자동 라벨링한다. responder·cone 은 12-06 운영 가중치부터 배웠지만
  학습 박스가 적어 놓치는 것이 많다 — OWLv2 후보(`tools/ovd_propose.py` → `tools/import_proposals.py`)나 손으로도 채운다.
- **AI Hub '개인형 이동장치 안전 데이터'**(사용자 결정 — 시범, source `aihub_pm`, 카메라 `ah-0001`–`ah-0200` 가운데 185대·185장,
  `tools/import_aihub_pm.py`, 경위·수치는 docs/provenance.md '공개 데이터셋'). 박스는 운영 모델 예측 + AI Hub 단서로 넣은 후보(출처
  `aihub`)라 전부 사람이 봐야 한다.
  - **카메라 키는 '화면이 다른 것만 골랐다' 는 어림이다**(이 데이터에는 카메라 번호가 없고 같은 장소를 여러 자리에서 찍었다). **AI Hub
    카메라도 다른 카메라처럼 분할에 들어간다**(11-27 사용자 결정 — 영상 id·`same_camera` 로 같은 자리로 이어진 6대만 train 고정,
    `runs/aihub_split_1127/unpin.py`). 도구도 새 카메라에 고정을 적지 않는다.
  - `same_camera` 가 못 잡는 '같은 교차로를 다른 자리·줌으로' 는 사람이 확인 시트로 본다(Claude 는 그림을 못 본다) — 같은 장소가 val·test
    와 train 에 갈린 것이 나오면 **val·test 쪽을 train 으로** 옮긴다(반대 방향 금지). test 의 40% 남짓이 AI Hub 라 test 점수는 직접 모은
    것과 AI Hub 를 나눠 볼 것(수치는 docs/next.md 5번).
  - 사용자가 손으로 더 넣을 수 있다 — **카메라 키를 `ah-NNNN` 으로 등록해야** 겹침 점검이 걸린다(scan 은 출처를 `collected` 로 넣는다).
    `ah-` 로 시작하는데 그 꼴이 아닌 키(`ah-101`)는 점검에서 빠지니 그 도구가 알린다 — 밖으로 보내지 않는 규칙(`local_only`)만은 `ah-` 로
    시작하는 키를 전부 막는다. 넣기 전에 겹침(같은 그림·같은 영상·같은 자리)은 `import_aihub_pm.py --check <폴더>` 로 잰다 — Claude 가
    그림을 못 보니 이 숫자가 전부다. 같은 자리라고 나온 그림은 그 카메라 키 폴더에 넣는다(카메라 = 화면 하나).
- **AI Hub '다각도 CCTV 생활안전'**(사용자 결정 — 시범, source `aihub_mv`, `tools/import_aihub_mv.py`, 수치·경위는 docs/provenance.md 의
  그 절). 라벨에 카메라 번호가 없어 **장소 번호(P) 하나 = 카메라 키 하나**(`ah-0201`–`ah-0215`)다 — 한 키에 위치가 다른 카메라(라벨 `view`
  c1/c2)가 섞인 것을 사용자가 알고 고른 것이라(화면별 키 + 분할의 장소 묶음은 고르지 않았다 — 다시 권하지 말 것) **이 키들에서는 같은 자리
  일괄 수정·가릴 영역 템플릿을 쓰지 말 것**(grp·템플릿이 카메라째라 다른 화면을 섞는다). 고정 분할은 없다. PM 과 같은 약관 — 밖으로
  보내지 않는다(`label_qa_claude.LOCAL_ONLY_SOURCES`). **12-02 에 승인 22장만 남기고 지웠다**(사용자 '더 써먹기는 어렵겠네요' — 더 넣자고
  권하지 말 것). 남은 키는 10대다(그림이 안 남은 `ah-0202`·`0206`–`0209` 는 등록도 뺐다).
- **휴지통 비우기는 원본 파일까지 지운다**(`tidy.purge_trashed`) — 새로 모은 사진은 다른 사본이 없을 수 있으니 비우기 전에 물을 것.
- **클래스는 10개다** — 마지막 둘이 responder(8, 출동 차량)·cone(9, 라바콘)(사용자 결정 — DetectView 유고 단서용, 판정은
  docs/label-rules.md '출동 차량·라바콘'). pickup 은 사용자가 검수 UI 에서 추가했고 van 은 car 로 합쳤다. **클래스 번호는 순서가 전부다** —
  config.yaml 의 `classes` 에 **뒤에만 붙이고** 중간에 끼우거나 빼지 말 것(박스가 번호로 가리킨다). 맨 끝 클래스를 없앨 때는
  `tools/merge_class.py` — 박스가 하나도 없는 맨 끝 클래스(화면에서 잘못 더한 것)는 검수 UI 클래스 칸의 `×` 로도 지운다(config.yaml 의
  `classes`·`class_map` 이 가리키는 것은 못 지운다). 클래스 칸의 수(`class_box_counts`)는 가릴 영역에 반 이상 가려진 박스를 뺀 수다.
- **점수는 클래스별로 비교할 것** — 클래스 수·라벨 기준이 다른 모델끼리는 전체 평균이 다른 것을 잰다(7클래스 모델은 pickup 을 truck·car 로
  잡아 그 둘까지 깎였다). test_baseline 의 CCTV·드론·비CCTV 는 사람이 정한 `images.domain` 이다(비어 있으면 카메라 등록으로 짐작 — 아래 '출처 기록').
- `labeler.py split` 은 읽기 전용이 아니다(미배정을 배정해 DB 에 쓴다) — DB 만 보려면 `sqlite3` 를 `mode=ro` 로 열 것.

**묶음 단위 계층화 3분할 (`split.py`·`grouping.py`).**
- **test(15%)는 학습에도 best.pt 고르기에도 쓰지 않는다** — 모델끼리 비교는 test 로 한다(`tools/test_baseline.py`).
- **같은 장면(dHash·이름 연번 묶음)은 통째로 한쪽에만 넣는다.** 계층화는 클래스 비중만 맞추고 출처는 보지 않으니 도메인 쏠림은 따로 볼 것
  (비중은 **라벨 파일에 들어갈 박스**로 센다 — 가릴 영역이 반 이상 덮은 박스는 뺀다). **기존 이미지는 움직이지 않는다** — 새 이미지만 자기
  묶음을 따르거나 계층화로 들어가고, 두 분할의 묶음을 이어 붙이는 새 이미지가 나오면 옮기지 않고 `[알림] … 두 분할에 걸칩니다` 만 띄운다
  (`moved` 는 reset 이 아니면 0 이어야 한다). 계층화는 섞인 묶음을 다수결 분할로 센다(비중이 조금 어긋남 — 고치지 않았다). 누수를 없애려면
  분할 재배정(사용자 결정).
- **손으로 옮길 때는 val·test → train 방향만** — 반대면 학습한 이미지가 평가셋에 들어간다.
- **이름 계열은 카메라 안에서만 잇는다**(다른 카메라끼리는 dHash 로만 — 묶는 규칙의 나머지는 `grouping.py` 머리말). 누수는
  `labeler.py split --leak` 으로 다시 잰다.
- `train.test_ratio`(또는 val_ratio)를 0 으로 바꿔 이미 배정된 분할이 비율에서 빠지면, reset 이 아닌 한 **아무것도 쓰기 전에 멈춘다.**

**폴더는 `data/visible/` 다.** DB 는 이미지를 **절대경로**(`images.path`)로 들고, 그 옆에 DB 폴더 기준 상대경로 `images.rel` 을 함께 적는다
— DB 폴더째(이미지와 함께) 옮기면 새 코드가 DB 를 열 때 **path 의 파일이 없고 `DB 폴더/rel` 에 있는 행만** path 를 고친다(그 전에
`backups/labeling_before_relocate_<시각>.db` 사본, 몇 개 고쳤는지 찍는다). 파일이 있는 행은 안 건드리니 DB 사본만 다른 폴더에 둔 시험
서버는 원래 이미지를 가리킨다. rel 이 없는 행(새 코드가 한 번도 안 연 옛 DB)은 README '새 PC 에서 시작하기' 5단계의 손 SQL 이다. **경로가
맞기 전에는 스캔·학습·`prune`·정리 버튼을 쓰지 말 것** — 스캔은 시드를 검수 전 라벨로 다시 넣고(그래서 DB 의 절반 넘게 '파일 없음' 이면
멈춘다, `scan --force` 로 강행), 웹 UI 의 정리(tidy)는 뒤이어 `prune` 을 돌려 '파일 없음' 행을 **검수 상태·라벨째 지운다**(절반 넘게 없을
때만 멈추고 폴더째 안 보이는 행은 남기니, 폴더는 있고 파일만 일부 빠진 상태면 그만큼 지운다 — 지우기 전 DB 사본은 `labeling.db.bak_prune_<시각>`). 열 때 못 찾은 이미지가 있으면 `[경고] 이미지 N개는 … 파일이 없습니다` 가 뜬다.
- **새 수집은 전부 출처(카메라)를 밝힌다.**
- 시드: `seed_coco: data/visible/seed`(지금은 없다 — 없으면 시드 없이 돈다)는 하위 폴더까지 COCO 주석 json 을 **전부** 찾아
  (`coco_io.find_annotation_files`) 검수 없이 승인으로 넣으니, 검토 전 데이터나 json 사본을 그 아래에 두지 말 것(회차마다 `seedN/` 에
  `coco/*.json` + `images/`). 시드 사진을 휴지통 비우기로 지우면 json 에 이름이 남아 scan 이 알리니 `tools/prune_seed_json.py` 로 뺀다.
- **출처 기록 ([docs/provenance.md](../provenance.md))** — 새 수집분은 `unlabeled/<카메라키>/…` 에 두고 카메라를
  `data/visible/cameras.yaml`(실제 장소 — git 에 넣지 말 것)에 먼저 등록한다. 등록 안 된 폴더가 있으면 scan 이 아무것도 넣지 않고 멈춘다.
  분할은 **카메라째 한 묶음**이고 `cameras.yaml` 의 `split:` 으로 고정할 수 있다(고정이 다른 카메라가 dHash 로 이어지면 분할이 멈춘다).
  split 보고의 `카메라별:` 줄로 어디로 갔는지 볼 것. `test_baseline.py --domains` 의 `cctv`·`drone`·`noncctv` 는 `images.domain`, 비어 있으면
  카메라 등록으로 짐작한다(설치 drone → 드론, kind cctv → CCTV, phone → 비CCTV, 그 밖은 `undomain`).
- `dataset/` — 학습할 때마다 DB 로 새로 만든다(Windows 학습은 `.npy` 디스크 캐시 약 14GB 를 더 얹는다). **test 는 이 폴더 말고
  `tools/test_baseline.py` 로 잴 것.** 이어하기는 없으면 다시 만든다(`ensure_resume_dataset`).
- `labeling.db` — **작업물 그 자체**(함정 5). 옆의 `backups/` 에 검수 서버가 하루 한 번 사본을 남긴다(최근 14개 — 켤 때, 켜 둔 채 날이
  바뀌면 그날 첫 변경 요청 앞에서). **스키마 버전은 SQLite 의 `PRAGMA user_version` 이다(지금 `store.SCHEMA_VERSION` 4: 열 `images.rel`(2)·편집
  버전 `images.rev`(3 — 두 탭의 저장 충돌·자동 라벨링 확인, 트리거가 올린다)·앱 밖에서 쓴 줄을 막는 무결성 트리거(4 — `integrity.py`))** — 새
  코드가 `Store` 를 처음 열 때 열·트리거를 더하고(이미지가 든 DB 는 그 전에 `backups/labeling_before_relpath_<시각>.db`, 2 인 DB 는
  `…_before_rev_…`, 3 인 DB 는 `…_before_integrity_…`) 번호를 적으며, 더 새 번호의 DB 는 열지 않는다. **트리거를 지우고 쓴 손상(정수가 아닌
  클래스 번호·유한한 숫자가 아닌 좌표·이미지 행이 없는 박스·영역·읽을 수 없는 영역)이 있으면 서버·명령·도구가 아무것도 쓰지 않고 열기를 거절한다** —
  고치기는 서버를 끈 뒤 `labeler.py repair`(보기만) → `repair --apply`(사본·지운 줄 기록을 `backups/` 에 남기고 지운다). 실제 DB 에
  `repair --apply` 를 돌리기 전에는 사용자에게 물을 것.
  `classes.txt` 는 DB 옆이다. `thumbs/` 는 이미지 보기 썸네일 캐시 — 지워도 되고 백업하지 않는다. `capture/` 는 영상 캡처 탭의 임시
  세션(올린 영상 사본·뽑은 프레임 — 넣거나 닫으면 서버가 지운다)이라 백업하지 않는다(수 GB 일 수 있다). `autocapture/` 는
  `tools/auto_capture.py` 의 처리 기록 `videos.jsonl`(지우면 처리한 영상을 다시 올린다)·후보 프레임별 기록 `frames/`·대조 시트 `sheets/`
  다 — 영상 경로·검출 기록이라 git 밖(data/)에 둔다.
- `export/<프로젝트>/` — 내보내기 기본 폴더. 표식(`export_info.json`)이 있고 그 DB 가 지금 DB 인 폴더만 비우고 다시 쓴다. 저장소 안의 다른
  폴더로 내보내면 그 폴더에 `.gitignore`(`*`)를 둔다. `data.yaml` 은 DB 분할 그대로의 목록(`train.txt`·`val.txt`·`test.txt`, 미배정은
  빠짐)을 가리킨다.

**받는 이미지 형식은 `yolo_io.IMG_EXTS` 하나로 정한다** — 여기 없는 확장자는 `scan` 이 **조용히 건너뛴다.** 지금
`.jpg .jpeg .png .bmp .webp .tif .tiff .avif`. AVIF 는 Pillow 11.3+ 에서 된다. `.heic` 를 받으려면 `pillow-heif` 를 먼저 깔고 추가할 것.

**가중치.** `weights/` 에 사전학습 가중치(`yolo26n/s/m/l.pt`, `sam2.1_t.pt`)가 있다 — config 에 이름만 적으면 `config.pretrained_path()` 가
여기서 찾는다(없으면 Ultralytics 가 실행한 폴더에 받아 버린다). `yolo26x.pt` 는 없다.

**출발 가중치(`model.base`)는 2026-12-16 부터 `weights/start_y26m_10cls_1124.pt`**(sha256 `f280d1ca…`, 사용자 결정 — docs/experiments.md '출발
가중치') — 11-24 에 옛 데이터 검수 사본의 train 3,764장으로 학습한 10클래스 yolo26m 640 이다(원본 `lal_review_old\models\best.pt` 와 같은 파일).
**git 에도 Roboflow 에도 없다** — 다른 디스크의 사본 자리는 `CLAUDE.local.md`. 없으면 학습은 아무것도 쓰기 전에 멈춘다(`Config.check_base_weights`).
- **이 파일 하나로 고정한다** — 학습할 때마다 직전 결과로 바꾸지 말 것(자기학습 루프에서 모델이 자기 오류를 굳힌다). 이름에 `best` 를 넣지 않은
  것은 운영 가중치와 헷갈리지 않게.
- **새 카메라를 val·test 로 나누기 전에 옛 학습 그림과 같은 카메라인지 볼 것**(`tools/embed_overlap.py` 에
  `--ref-db`·`--ref-paths-db` 를 둘 다 `lal_review_old\data\labeling.db`, `--weights models/best_y26m_8cls.pt` — 12-16 에 3,764장 전부와
  견줘 test 는 겹침 없음, val 에 있던 `c43` 3장은 같은 날 train 으로 옮겼다). 같으면 train 으로 — 출발 가중치가 이미 배운 장면이라 점수가 부푼다. **학습하기
  전에 볼 것** — 새 승인분은 학습을 시작할 때 저절로 나뉜다. 처음 val·test 로 간 카메라는 학습·`labeler.py split` 의 요약이 `[알림]` 으로 적지만
  (`SplitReport.fresh_eval`) 겹치는지는 재지 않고 막지도 않는다.
- **고속도로 검수분 39장(`hw-01`–`hw-09`)도 배웠다** — 그중 `hw-06`–`hw-09` 의 5장은 DetectView 평가 장면이 나온 카메라다. 이 출발점으로 학습한
  모델을 그 장면들로 채점하지 말 것. 39장과 옛 데이터 일부는 사용 권리를 확인하지 않은 화면이니, 이 가중치나 여기서 학습한 모델을 **밖에
  나눠 줄 때는**(포터블 앱에 넣기 등) 먼저 물을 것 — 포터블 기본 설정은 COCO 다.

`models/` 의 가중치(sha256 앞자리는 12-08 에 다시 잰 것 — 학습 조건·점수는 docs/experiments.md 의 그 절, 8클래스·visible-3·
DetectView 사본은 docs/experiments-old.md '8클래스 첫 학습'):

| 파일 | 무엇 | sha256 |
|---|---|---|
| `best_y26m_10cls_1216.pt` | **운영 — `best.pt` 와 같은 파일**(12-16, 승인 523장 · 옛 데이터 10클래스 모델에서 출발한 첫 학습, 사용자 결정 '네, 바꾸기') | `48865de7…` |
| `best_y26m_10cls_1207b.pt` | 직전 운영 — `best.prev.pt` 와 같은 파일(12-07 오후, 승인 508장, 12-16 까지) | `b61d13f8…` |
| `best_y26m_10cls_1207.pt` | 그 전 운영(12-07, 승인 498장) | `265c5b0e…` |
| `best_y26m_10cls_split1.pt` | 12-06 실제 DB 의 첫 분할로 학습한 첫 10클래스 | `678edce4…` |
| `best_y26m_8cls.pt` | 옛 데이터의 8클래스(yolo26m 640) — 11-08 부터 12-06 까지 운영 | `f09f02f4…` |
| `best_visible3.pt` | 그 전 운영 visible-3(yolo26s 7클래스) | `ca1f9f5c…` |
| `best_detectview_y26m.pt` | DetectView 배포 모델 원본의 사본(7클래스) | `785b3542…` |
| `best_y26{n,s,n16,s10}_10cls_1208cmp.pt` | 12-08 모델 크기·batch 비교(운영에 올린 적 없다) | |
| `best_y26m_10cls_old10start_1215.pt` | 12-15 출발 가중치 비교 — 12-07b 와 같은 세트·설정, 옛 데이터 10클래스 모델에서 출발(운영에 올린 적 없다) | `d5b0fdf3…` |
| `best_y26m_10cls_old10start_s1_1216.pt` · `best_y26m_10cls_cocostart_s1_1216.pt` | 12-16 같은 비교의 seed 1(운영에 올린 적 없다) | `0fae9a69…` · `cc5810c4…` |
| `best_new260_from_old10.pt` · `pre014_m640_best.pt` · `pre_visdrone_y26m1280.pt` | 끝난 실험(11-25 옛 10클래스 출발 · AI Hub 014 사전학습 · VisDrone 사전학습) | |
| `best_ft960.pt` · `best_visible2.pt` | 9월의 옛 가중치 | |

- 12-16 전에 운영이던 10클래스 모델 셋(split1·1207·1207b)은 모두 yolo26m · 1280 · COCO 출발 · 100 epoch 로 학습했다(1216 부터 옛 모델
  출발 — 위). **운영에 둘 모델은 매번 사용자가 정했다 — 이전 가중치로
  되돌리자고 다시 권하지 말 것**(되돌리는 법은 그 파일을 `best.pt` 로 복사). 클래스 수가 다른 모델은 클래스별로만 견준다.
- 학습 설정은 `model.base` `weights/start_y26m_10cls_1124.pt`(위)·epochs 100·close_mosaic 10, **학습 입력은 1280·batch 5 다**(사용자 결정 — VRAM 16GB 에서
  m 1280 이 들어가는 최대, 8GB 카드에서는 640·10 으로 되돌릴 것. config.yaml 주석). 학습 중 남은 시간은 작업 칸에 보인다(`eta.py`, WSL 은
  `train_wsl.py` 의 `EPOCH_DONE=k/N` 줄).
- **`best.pt`·`best.prev.pt` 는 학습이 끝까지 갈 때마다 밀려난다**(중단한 학습은 건드리지 않는다 — 함정 8) — `best.prev.pt` 는 한 벌뿐이니
  운영할 가중치는 늘 `best_<이름>.pt` 로 따로 둔다.

**다른 디스크 백업은 저장소와 다른 물리 디스크에 날짜 폴더로 뜬다** — 이 PC 의 위치와 마지막 날짜는 `CLAUDE.local.md`, 담긴 것은 그
폴더의 `BACKUP_INFO.txt`, 다시 뜨는 명령·되살리기는 [docs/backup.md](../backup.md). **마지막 백업 뒤에 모은 데이터는 백업에 없다.** 새로
뜨기 전에 이전 날짜 폴더를 지울지 먼저 물을 것.
