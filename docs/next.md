# 다음에 할 일

**남은 일과 그 일을 할 때 지킬 것만 둔다** — 일이 끝나거나 생기면 여기를 고친다. 글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절을, 파일
경로는 저장소 루트를 가리킨다. 2026-12-08 에 경위·사본 수치를 덜어 냈다 — **다른 문서·주석이 'docs/next.md N번의 … 항목' 으로 가리키는
경위는 줄이기 전 판(`git show 137f1ed:docs/next.md`)의 같은 번호에 있다**(번호 3–8 은 그대로다). 학습·평가의 수치와 결론은
[docs/experiments.md](experiments.md)(11-10 전 옛 데이터의 것은 [experiments-old.md](experiments-old.md)), 장기 목표(포터블 앱)의 단계 계획은 [docs/portable/](portable/m01-survey.md) — 지금 일과의 순서는
사용자가 정한다.

**지금 (12-08, DB 를 읽기 전용으로 센 값):** 승인 523장 — train 354 · val 77 · test 77, 아직 분할이 없는 것 15장(다음 학습 때 배정된다).
직접 모은 것 316장(211 · 44 · 46 + 미배정 15), AI Hub 207장(143 · 33 · 31). 운영 가중치는 `models/best_y26m_10cls_1207b.pt`(yolo26m ·
1280 · COCO 출발 · 10클래스), 스키마 4.

## 3. 작은 물체 — 타일 추론

타일 모드는 '통째 1280 + 조각(1280)의 작은 박스만 + 조각 박스를 원본 해상도로 다시 확인'(`predict.tiles`)이고, 보통 자동 라벨링에는
차량 병합(`predict.class_iou` 0.6)이 걸려 있다. 근거는 docs/experiments-old.md '타일 추론'과
docs/experiments.md '통째 1280 + 작은 박스만 타일'.
- **남은 것:** 실제 DB 의 test(12-06 부터 있다)로는 통째와 타일을 아직 견주지 않았다 — `tools/test_tiles.py`. 그 전 수치는 옛 데이터나
  5-fold val 로 잰 것이다.

## 4. 8클래스 학습 — 끝난 일

11-08 에 한 번 했고 그 데이터는 11-10 에 비웠다(docs/experiments-old.md '8클래스 첫 학습'). 지금 운영은 10클래스다(5번).

## 5. 새 데이터 모으기 (진행 중)

풀 해상도 CCTV 캡처를 자르지 않고 넣고, 화면 글자·로고·라벨하기 애매한 곳은 가릴 영역으로 덮는다. **12-03 사용자 결정: 사전학습·공개
데이터 실험보다 이 수집에 집중한다**(AI Hub 014·VisDrone 출발, AI Hub 553 크롭은 이득을 가르지 못했다 — 같은 실험을 그대로 다시 권하지
말 것. 새로 해 볼 만한 것은 근거와 함께 권해도 된다).

**순서:** 카메라를 `cameras.yaml` 에 등록(영상 캡처 탭의 `＋ 새로` — 출처를 모르면 비워 두어 `vid-NN`) → `unlabeled/<카메라>/` 에 넣기
(영상 캡처 탭 · `tools/extract_frames.py` · `tools/auto_capture.py`) → `labeler.py scan` → `label`(운영 가중치) → 검수(같은 자리를 여러 장에
덮을 때는 가릴 영역 템플릿이나 `tools/mask_images.py`) → 학습(새 승인분만 새로 배정된다) → `tools/test_baseline.py`.

**분할 — 12-06 에 실제 DB 에 처음 썼다**(사용자 결정, 사본으로 미리 견준 네 안 중 B):
- `cameras.yaml` 의 `split: train` 고정은 11대다 — 같은 자리 AI Hub 3쌍 6대(11-27), 운영 8클래스 모델이 배운 옛 이미지와 같은 장소인
  CCTV 3대와 `ah-0052`(11-29 `tools/embed_overlap.py`), 걸으며 찍은 사진 `vid-05`. **고정을 바꾸기 전에 물을 것** — 이미 배정된 이미지는
  그대로고 새 이미지만 그리로 가서 한 카메라가 두 분할로 갈린다.
- **남은 쏠림:** val 의 직접 모은 것에 scooter 가 없고 bicycle·motorcycle 도 한 줌이다(그 셋은 val 에서 대부분 AI Hub). test 의 40% 가
  AI Hub 다 — test 점수는 `tools/test_baseline.py --domains` 와 출처별로 나눠 볼 것.
- **같은 카메라의 키가 둘 이상이면 분할이 갈리지 않았는지 볼 것** — 사고 처리 동안 움직인 화면이 다른 키(`tools/embed_overlap.py --anon` 번호로 `c39`·`c36` — 키는 지명 줄임말이라 git 에 적지 않는다)로 들어가
  val 과 train 에 갈린 적이 있다(12-07 에 val 3장을 train 으로 옮김, 사본 `data/visible/labeling.db.bak_split_*_20261207_125419`). dHash 로는
  안 걸린다.
- AI Hub 의 같은 장소 후보 `ah-0049`·`ah-0050`·`ah-0149` 와 11-27 의 확인 시트(`data/visible/aihub_pm/split_check_20261127_*.jpg`)는 사용자가
  본 기록이 없다(Claude 는 열지 않는다). 갈린 것이 나오면 val·test 쪽을 train 으로.

**운영 가중치:** 12-06 의 첫 10클래스 학습 뒤 승인분이 늘 때마다 같은 설정(yolo26m · 1280 · batch 5 · COCO 출발 · 100 epoch, 약 39분)으로
다시 학습해 왔다. **운영에 둘 모델은 매번 사용자가 정했다 — 이전 가중치(8클래스 `best_y26m_8cls.pt`, `…_split1.pt`, `…_1207.pt`)로
되돌리자고 다시 권하지 말 것**(12-06 test 에서 공통 8클래스는 옛 8클래스 모델이 앞섰고, 그것을 본 뒤의 결정이다. 되돌리는 법은 그
파일을 `best.pt` 로 복사). 수치는 docs/experiments.md '새 데이터 첫 분할·첫 학습'–'또 다시 학습 (12-07 오후)'. 라벨이 그때그때 운영 모델의
자동 라벨에서 나와, 그 모델 쪽 수치가 후하게 나온다.

**모자란 것:** responder·cone 박스(7번의 돌발 구간 영상이 그 재료다)와 직접 모은 scooter. 후보는 OWLv2(`tools/ovd_propose.py` →
`tools/import_proposals.py`)나 손으로.

**AI Hub:** 시범으로 넣은 것이 전부다(개인형 이동장치 `ah-0001`–`ah-0200`, 다각도 CCTV 는 승인 22장만). 손으로 더 넣을 때는
`import_aihub_pm.py --check <폴더>` → 키 `ah-NNNN`. **이 그림은 Runpod·Roboflow·git 으로 올리지 말 것**(약관 — 6번의 pod 묶음을 만들 때 볼
것), mv 를 더 넣자고 권하지 말 것. MOT17 은 보류(가려진 부분까지 몸 전체로 그린 라벨 — docs/provenance.md '공개 데이터셋').

**백업:** 다른 디스크 백업은 12-08 에 처음 떴다(위치는 `CLAUDE.local.md`) — 그 뒤에 모은 사진이 쌓이면 새 날짜 폴더로(docs/backup.md,
뜨기 전에 물을 것).

## 6. 라벨링 모델을 더 무겁게 (보류 — 11-10 사용자 결정으로 열어 둔 일)

자동 라벨링·P·label_qa 가 쓰는 `best.pt` 는 DetectView 배포 모델에 맞출 필요가 없다. 같은 데이터로 m·l·x 를 끝까지 학습해 test 클래스별
점수와 conf 0.25 의 놓친 박스·헛 박스 수로 고르는 것이 계획이다(근거는 docs/experiments-old.md 의 09-18 A40 비교).
- **Runpod 로 x·1280 을 재는 일은 사용자가 다시 꺼내기 전에는 띄우자고 권하지 말 것.** 꺼내면 조합과 그때 가격·시간을 말하고 허락받는다
  (docs/runpod.md — 묶음에 AI Hub 그림이 섞이지 않게).
- 이 PC(16GB)에서 잰 것은 m 1280 batch 5 까지다. l·x 가 960·1280 으로 들어가는지는 모른다 — **재기 전에 물을 것**(VRAM 이 넘치면 조용히
  느려진다). `weights/` 에 `yolo26x.pt` 가 없다.
- 다른 해상도로 학습한 모델을 `tools/test_baseline.py` 로 잴 때는 `--imgsz` 를 그 해상도로 준다(기본은 `model.imgsz`).
- 고른 모델은 `models/best_<이름>.pt` 로 두고 `best.pt` 로 올린다. 그 뒤의 `best.pt` 는 DetectView 에 그대로 넘길 모델이 아니다.
- **11월에 승인 175–260장으로 잰 결론**(docs/experiments.md '사전학습 가중치의 몫'·'출발 가중치와 구조를 바꿔 같은 3묶음으로'·'지금 승인분으로
  첫 학습' — 그때 양에서의 결론이다): 어느 학습도 학습을 안 한 그때 운영 가중치를 넘지 못했다 · responder 는 **검수한 라벨**이 있어야
  배워졌다(검수 전 라벨로는 그대로) · cone 은 옛 데이터의 이미지를 더하면 배워졌다 · 한 번 재서 0.04 안쪽인 차이는 seed 를 바꿔 다시 볼 것.
- **옛 데이터 검수 사본 둘**(저장소 밖 — 위치·백업은 `CLAUDE.local.md`): 고속도로 프레임 253장(`lal_review_hw`, 포트 7871 — 사용자가
  39장을 검수하고 멈췄다, **더 검수하라고 권하지 말 것**)과 옛 데이터 전체(`lal_review_old`, 포트 7872 — 그 폴더의 README.txt). 뒤쪽에서
  사용자가 11-24 에 10클래스로 학습한 가중치(`lal_review_old\models\best.pt`)가 있다. 그 가중치에서 출발하게 되면: 출발 가중치를 고정하고
  회차마다 직전 결과로 바꾸지 말 것 · 옛 등록에서 test 고정이던 고속도로 카메라(hw-06–09)의 장면도 배웠으니 그 장면으로 채점하지 말 것.
  39장은 사용 권리를 확인하지 않은 화면이고 **그중 5장은 DetectView 평가 장면의 카메라다**(학습에 넣으면 그 앱의 평가와 겹친다) —
  실제 학습에 쓸지는 정하지 않았다. **옛 데이터를 프로젝트 DB 로 되살리는 일은 먼저 권하지 말 것.**
- 검수 사본의 DB 를 백업에서 되살릴 때 원본 옆의 `labeling.db-wal`·`-shm` 은 지우지 말고 원본과 같은 새 이름으로 함께 옮길 것(남겨 두면
  그 WAL 이 넣은 사본에 덧입혀진다).

## 7. 녹화부터 자동화

- **`tools/auto_capture.py` 는 진짜 서버·진짜 DB 로는 아직 안 돌렸다 — 사용자가 한다.** 사본 서버에서는 보기만·기본·`--apply`·`--watch`
  가 다 됐다(docs/experiments.md '자동 고르기 첫 실행'). 기본 `--gap` 20초는 영상 한 편으로 정한 값이니 우리 CCTV 로 다시 볼 것 — 값
  맞추기는 `autocapture/frames/*.jsonl` 로(`--match-sig`·`blank_flat`·`--blur-ratio`·`--per-min`·`--explore`). 안 본 것: 1080p·1440p 영상의
  검출 속도, 밤·안개 화면이 '어두움'·'흐림' 으로 잘못 버려지는지, 학습이 도는 동안의 VRAM.
- **ITS(국가교통정보센터) 돌발 구간 영상** — `tools/its_incident_clips.py`(키는 환경 변수 `ITS_API_KEY`, 월 한도가 있어 아껴 부른다. 조사는
  docs/provenance.md 의 ITS 절). 11-24 에 받은 20개(`data/visible/its/clips/20261124/`)는 **DB 에 아직 안 넣었다** — 사용자가 본 결과 현장이
  보이는 것은 6개였고(그 폴더의 `review_20261130.tsv`), 그 결과로 기본값을 반경 200m · 글에 차로가 적힌 돌발 먼저로 바꿨다(같은 20개로
  정한 기준이니 다음에 받은 것으로 다시 볼 것). 남은 일: 카메라 등록(번호가 날마다 같은지 확인한 뒤), HD 카메라만 받는 길. 92.5% 가
  720×480 이다. **받은 그림을 밖으로 올리기 전에는 물을 것**(이용 조건에 그 얘기가 없다).
- 카메라(IP캠·웹캠 — 아직 없다)를 들이면 `tools/record.py` 를 만든다 — ffmpeg 조각 녹화, 이름 `<카메라 키>_%Y%m%d_%H%M%S.mkv`(mp4 는
  녹화가 끊기면 못 연다)로 폴더에 쌓고 `auto_capture.py --watch --apply` 가 받는다.

## 8. 추적(tracking) — 1단계 끝남 (12-02)

계획·결과 요약은 [docs/tracking.md](tracking.md), 수치는 docs/experiments.md '추적 1단계', 도구는 `tools/track_eval.py`·`track_compare.py`.
- **남은 것:** ID 바뀜 대조 시트 두 장(`data/visible/its/track/compare_*/swaps_sheet.jpg`)을 사용자가 판정할 차례다(Claude 는 열지 않는다).
  유고 감지 세션에 넘기기와 3단계는 tracking.md '정할 것'.
