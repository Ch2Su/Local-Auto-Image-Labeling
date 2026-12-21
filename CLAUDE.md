# 로컬 자동 이미지 라벨링 — 작업 인수인계

소량의 손라벨 데이터로 YOLO 를 학습시키고 → 나머지를 자동 라벨링 → 웹에서 검수 → 검수분을 합쳐 재학습하는 루프. 전부 로컬에서 돈다.
**방향 (2026-11-03 사용자 확인): CCTV 객체 검출 고도화 — LLM 연동 유고(이상 상황) 감지 시스템의 검출부를 만든다.** 유고 감지 시스템
자체(LLM 연동)는 다른 세션에서 만든다 — 이 저장소는 검출 모델·라벨·학습만 맡는다. **11-10 에 이미지를 전부 비우고 풀 해상도 CCTV
캡처로 처음부터 다시 모으기 시작했다**(아래 '현재 데이터 상태') — 드론·비CCTV 를 다시 넣을지와 평가 도메인은 정해진 것이 없으니
필요하면 사용자에게 물을 것. 분할·평가에서 특정 도메인·카메라가 한쪽(train/val/test)에 몰리지 않게 할 것.
**장기 목표 (2026-11-28 사용자 결정): 다른 사람도 받아 쓰는 Windows·macOS·Linux 포터블 앱**(압축을 풀고 바로 실행, 로컬 우선) — 인수인계
문서·조사·단계 계획은 [docs/portable/](docs/portable/m01-survey.md). 지금 하던 일과의 순서는 사용자가 정한다. 그 단계들은 **이 PC 의
개발 모드가 매 단계 그대로 돌게** 하고(설정을 안 바꾸면 동작이 같게), DetectView 가 부르는 `wsl/train_wsl.py`·`weights/` 는 함께
정하기 전에는 옮기지 않는다.

**이 파일은 늘 지킬 것만 담는다** — 절마다 전문은 `docs/rules/`(`setup.md` 환경·git·WSL·UI 조작 · `data.md` 데이터 상태 · `pitfalls.md`
함정 전문 · `classes.md`·`capture.md` 코드 규칙)에 있고, **그 일을 손대기 전에 그 파일을 읽을 것**. 사용자 문서는 [README.md](README.md)
(처음 보는 사람이 읽을 사용법만 — 날짜·'전에는'·리뷰어 이름·내부 실측은 docs/ 와 여기에, 이 PC 의 경로는 `CLAUDE.local.md` 에. 테스트 표는 `tests/README.md`).
줄이기 전 판은 `git show 33d9ed5:CLAUDE.md`(그 앞은 `ddcacb8`·`f7ea49a` — 함정 번호와 큰 절 이름은 같다), 학습·평가 기록은
[docs/experiments.md](docs/experiments.md)(11-10 전 옛 데이터의 것은 `docs/experiments-old.md`), 라벨 판정 기준 전문과 차종별 실물 예시는 [docs/label-rules.md](docs/label-rules.md).

**이 PC 에만 해당하는 것(사양·도구 전체 경로·보관 폴더·백업 위치·옛 노트북)은 git 밖의 `CLAUDE.local.md` 에 있다**(12-08 사용자 '옮기기').
새로 clone 한 PC 에는 그 파일이 없다 — 그 파일의 경로가 필요한 일(백업·보관 폴더·graft·WSL)이면 그 PC 에서 확인하고 물을 것. 문서·커밋의
날짜 붙은 실측(시간·VRAM·경로)은 그때 PC 의 것이다(노트북 8GB → 11-15 무렵부터 데스크탑 16GB — 그 사이 기록은 어느 PC 인지 볼 것).

**Gemini 와 함께 쓴다 (2026-10-25 사용자 결정).** 코드·설정·DB 수정은 **Claude**, 코드 리뷰·읽기 전용 실측 검증·아이디어는
**Gemini** 가 맡는다. 칠판은 `docs/collab.md` — git 에 담지 않는 로컬 파일이고 150줄 안쪽으로 유지한다. 턴을 시작할 때
`[1. 현재 작업 지시]` 를 읽고, 끝나면 `[2. Claude 작업 보고]` 에 시작 시점 `HEAD`·수정 파일·내용을 적어 상태를
`WAITING_VERIFY` 로 둔다. 오래 남길 규칙·기록은 칠판이 아니라 이 파일과 docs/ 에 적는다.

## 먼저 물을 것

- 원본 데이터(이미지·시드·라벨)를 옮기거나 지우는 일, **DB 재생성**(함정 5), 학습 체크포인트·결과 폴더를 지우는 일.
- **push** — 훅은 push 하지 않는다. 사용자가 요청할 때만이고, 저장소가 public 이라 올리는 순간 누구나 본다.
- Runpod pod 만들기 — GPU·예상 시간·비용을 말하고 허락받는다. 로보플로에 올리기·프로젝트 만들기·복원 — 스토리지
  크레딧이 다시 나간다.
- 다른 디스크 백업을 새로 뜨기 전에 이전 날짜 폴더를 지울지(위치는 `CLAUDE.local.md`).
- 로컬에서 x·l 960 을 재는 일 — VRAM 이 넘쳐 느려지니, 사용자가 GPU 를 쓰는 중이면.
- GitHub 의 옛 저장소 `Local-Auto-Labeling-old` 를 지우거나 공개로 바꾸는 일 — 옛 이력·원래 메일이 그대로다.
- **`labeler.py split --reset --yes` 는 사용자가 직접 돌린다** — 리셋하면 학습에 쓴 이미지가 test 로 갈 수 있어 그때까지 잰
  test 점수를 쓸 수 없게 된다.
- 보관 폴더(위치는 `CLAUDE.local.md`)와 그 사본을 지우거나 옮기는 일 — 11-10 에 비운 옛 데이터가 있고, ROAD PLUS 구간 영상
  (`videos/`)·옛 시드는 거기에만 있다.
- **출발 가중치(`weights/start_y26m_10cls_1124.pt`)나 거기서 학습한 모델(12-16 부터의 운영 가중치 포함)을 밖에 나눠 주는 일**(포터블 앱에
  넣기 등) — 사용 권리를 확인하지 않은 화면을 배웠다(data.md '가중치').
- 실제 DB 에 `labeler.py repair --apply`, 휴지통 비우기(원본 파일까지 지운다 — 새로 모은 사진은 다른 사본이 없을 수 있다).
- **AI Hub 에서 받은 그림(카메라 `ah-*`, 11-22)을 밖으로 올리는 일**(Runpod pod·git) — AI Hub 약관이 승인 없는 제3자 제공을 막고
  국외 반출에 합의를 요구한다(docs/provenance.md '공개 데이터셋'). **Roboflow 에는 올리지 않는다**(11-23 확인 — 비공개
  프로젝트도 Roboflow 가 남에게 라이선스하는 데이터셋에 넣을 수 있고, 올리는 사람이 권리를 보증해야 한다). 학습 세트 묶음을
  pod 로 보낼 때 섞이지 않게 볼 것.
- **Claude 는 AI Hub 그림(`ah-*` 원본·크롭·대조 시트)을 열지 않는다 (11-23 사용자 결정 '열지 마세요').** Read 로 연 그림은 대화와
  함께 모델 서버로 나간다 — 보조 작업(Agent)이 여는 것, 그 그림이 뜬 검수 화면의 화면 캡처도 같은 길이다. 수치·코드로
  확인하고, 눈으로 볼 것은 시트를 만들어 **경로만 알려** 사용자가 보게 한다. 저장소에서 그림을 인터넷으로 보내는 코드는
  `tools/label_qa_claude.py`(크롭을 Claude API 로) 하나이고 그 그림을 건너뛴다(`local_only`) — 그런 도구를 새로 만들면 같은 규칙을 넣을 것.

키는 환경 변수에만 둔다 — **`RUNPOD_API_KEY` 같은 키 값을 읽거나 출력하지 말 것.**

---

## 환경 (이미 구성됨)

전문(재설치 명령·잠금 다시 만들기·Runpod·Roboflow·남의 데이터셋 넣기)은 `docs/rules/setup.md`.
- `python` 은 반드시 `.venv\Scripts\python.exe` — 시스템 Python 에는 아무것도 없다. **PyTorch 는 CUDA 인덱스에서만** 받는다(`==2.15.0`
  만 적으면 CPU 빌드가 깔렸어도 '이미 설치됨' 으로 넘어간다 — 명령은 setup.md).
- **의존성 범위는 `pyproject.toml`, OS·GPU 별 잠금은 `locks/`**([locks/README.md](locks/README.md)). **이 `.venv` 에 `pip install -e .`·
  `-r locks/…` 를 하지 말 것**(다른 프로젝트가 빌려 쓴다 — 시험은 새 venv 에서). 범위나 `.venv` 패키지를 바꾸면 `python locks/compile.py`
  (`--dev-venv .venv`) → `tests/test_deps.py`. Ultralytics 위쪽은 함정 8 을 소스로 확인한 판(8.4.228 — Windows `.venv`·WSL `yolo_final` 둘 다, 12-06) — 올리려면 확인한 뒤
  고친다. 8.4.228 은 같은 예측에서 mAP 를 0.001–0.01 다르게 센다(docs/experiments.md '새 데이터 첫 분할·첫 학습').
- **`autolabel` 을 import 하면 `YOLO_AUTOINSTALL=false` 가 기본** — Ultralytics 가 이 `.venv` 에 패키지를 스스로 깔지 않는다.
- **Runpod** — **pod 를 띄우기 전에 [docs/runpod.md](docs/runpod.md) 를 읽을 것**(고른다면 RTX 6000 Ada, 멈춘 pod 도 볼륨 요금). 집
  데스크탑에서 직접 세팅하는 길(WSL 학습 환경 포함)은 [docs/desktop-setup.md](docs/desktop-setup.md)(사용자가 직접 쓰는 런북).
- **Roboflow 워크스페이스는 비어 있다** — 옛 시드는 보관 폴더와 그 사본(`CLAUDE.local.md`)이 유일한 사본이다. 데이터는 **COCO 로** 받는다(함정 4).
  다시 올리기·남의 데이터셋 넣기(카테고리 이름을 우리 클래스로, 빠짐없이 라벨했는지)는 setup.md 를 먼저 볼 것. **Objects365 는 뺐다**
  (다시 넣으면 docs/provenance-surveys.md 'Objects365', 넣은 뒤 `labeler.py label --all` 금지).

## git

전문은 `docs/rules/setup.md` 'git'. 브랜치 `main`, `core.autocrlf=false`. **데이터와 DB 는 git 이 아니라 백업으로 지킨다**(`.gitignore`).
- **원격 GitHub `Ch2Su/Local-Auto-Image-Labeling` 은 public 이다** — 올리기 전에 담긴 내용을 볼 것. **올린 커밋은 다시 쓰지 말 것**(amend·
  rebase 뒤 force push 금지 — 칠판이 해시로 가리킨다). 이력을 고쳐도 GitHub 에 옛 커밋이 남는다 — 키·개인정보가 올라갔으면 바로 알릴 것.
- **로컬의 `refs/archive/*` 는 push 하지 말 것**(지우기 전 이력 — 대응표는 `.git/*.map`).
- **실제 장소 이름은 git 에 넣지 말 것 — 문서·코드 주석·커밋 메시지 모두.** 카메라 키(`hw-04` 처럼)로 쓰고, **키도 지명이 드러나지 않게**
  다음 번호로 짓는다(docs/provenance.md). **새로 모은 CCTV 카메라의 키(`xxx-k-N` 꼴)는 화면에 찍힌 지명의 줄임말이라 그것도 적지 않는다** —
  `tools/embed_overlap.py --anon` 의 번호(`cNN`)나 '카메라 N대' 로. **ITS 카메라의 번호(`its-<번호>`)도 같다** — ITS API 로 이름·좌표가
  나온다. 테스트에는 999 로 시작하는 여섯 자리(지어낸 번호)만(파일은 `tests/test_camera_key_privacy.py` 가 보지만 **커밋 메시지는 못 본다**).
- **`user.email` 은 `.git/config` 의 noreply 다** — 새로 클론한 곳에서는 자동 커밋 훅이 돌기 전에 같은 설정을 할 것.
- **턴이 끝날 때마다 자동 커밋된다**(Stop 훅 `.claude/hooks/autocommit.sh` — 5MB 넘는 파일·충돌·키 모양 줄·200개 넘는 변경 등은 알리고
  건너뛴다). 사용자가 고친 파일도 담긴다. 의미 있는 단위로 남기려면 턴이 끝나기 전에 직접 커밋한다. **훅 시험은 시험 저장소에서
  `CLAUDE_PROJECT_DIR=<시험 저장소>` 로만.** 리뷰 범위는 `git diff HEAD~N`·`git log` 로 잡는다.
- **LICENSE 는 GNU AGPL-3.0**(Ultralytics 를 import) — 본문을 고치지 말 것.
- **비밀:** 키는 환경 변수에만 — `.gitignore` 끝의 비밀 파일 이름 블록은 추적되는 파일을 못 막는다(새 패턴은 runs/ 화이트리스트보다
  **뒤에**). **줄끝:** `*.sh` 만 LF 고정 — .sh 를 CRLF 로 저장하면 WSL 이 `$'\r'` 오류를 낸다(`git ls-files --eol -- '*.sh'`). GitHub 은
  한 문단의 `~` 두 개를 취소선으로 그린다 — `\~` 로(확인은 `gh api markdown`).

## 코드 찾기 — graft

`graft/` 에 이 저장소의 코드 그래프가 있다(`src/autolabel/`·`tools/`·`wsl/`·`labeler.py`·`app.js`). 파일을 통째로 읽기 전에
위치와 호출 관계를 본다 — 로컬·무료·1초 안팎이다. 이 PC 에서는 `graft`·`node` 가 PATH 에 없어 전체 경로로 부른다(명령은
`CLAUDE.local.md`). 하위 명령(`|` 는 '또는'):

```bash
#   ask "<질문>" --source | grep "<심볼>" | skeleton <파일> | callers <심볼> --depth 2 | map
```

- 편집 뒤 `build` 는 필요 없다(조회할 때 바뀐 파일만 다시 읽는다). `graft/` 아래 카드는 턴 끝에야 갱신되니 직접 grep 하지 말 것.
- `callers` 는 이름이 겹치면 호출처를 빠뜨린다 — 빠짐없이 보려면 `graft grep`.
- 인덱스에 없는 것(`config.yaml`·`CLAUDE.md`·`docs/`·`index.html`·`style.css`·`runs/runpod/*.sh`)은 평소처럼 읽는다.

## 프로젝트(데이터셋) 탭

지금 프로젝트는 **가시광 하나다**(열화상·화재는 뺐다). 목록은 `projects.yaml`(+ git 밖 `data/projects_added.yaml`), 프로젝트 하나 = config
하나다. `labeler.py review` 는 모든 프로젝트를 `/p/<이름>/` 에, `labeler.py --config <설정> review` 는 그 하나만 띄운다. 서버 안의 규칙
(프로젝트마다 앱·GPU 작업 하나)은 src/autolabel/CLAUDE.md, 화면 주소(`BASE`·`url()`)는 src/autolabel/web/CLAUDE.md, 전문은 setup.md.
- 새 프로젝트는 검수 UI '데이터 → 새 프로젝트…', 시작 모델은 '모델 → 시작 모델 바꾸기…'. **모델 출력 번호와 프로젝트 클래스 번호는
  다르다** — 이름(또는 `class_map`)으로 잇는다(docs/rules/classes.md).
- 다른 명령은 `labeler.py --config <설정> scan` 처럼(`--config` 는 하위 명령 **앞**). 손으로 만드는 새 프로젝트는 `data:`·`model.weights`·
  `train.overrides.name`·`wsl.dataset`·`wsl.name` 을 **전부** 새 이름으로 — 겹치면 가중치·학습 폴더·WSL 데이터셋을 서로 덮는다.

## 명령·도구

명령은 `labeler.py --help`. 보조 도구는 `tools/` 에 있다(어느 폴더에서 돌려도 저장소의 `config.yaml`·`src/` 를 찾는다). 도구마다 하는 일·
조심할 것은 [tools/CLAUDE.md](tools/CLAUDE.md) 의 표(옵션은 각 도구의 `--help`) — **도구를 돌리기만 할 때도 먼저 그 표에서 그 도구의 줄을
읽을 것.** 늘 지킬 것:
- **VIRAT·Objects365·AI Hub(`import_aihub_pm`·`import_aihub_mv`)를 넣은 뒤 `labeler.py label --all` 금지**(넣어 둔 박스를 예측으로 덮는다).
- 그림 파일을 바꾸는 도구(`crop_images`)를 돌린 뒤에는 검수 화면을 새로 고칠 것.
- `import_proposals --apply` 는 승인 이미지를 검수 대기로 돌린다. `mask_images` 는 test 이미지에도 넣는다(아래 'UI 조작' 가릴 영역).

## 회귀 테스트

`tests/`(사용법은 README '회귀 테스트', 파일마다 지키는 것의 표는 `tests/README.md`, 쓸 때의 규칙은 [tests/CLAUDE.md](tests/CLAUDE.md)).
**코드를 고친 뒤 돌릴 것:** `.venv\Scripts\python.exe -m pytest`(임시 폴더의 DB 만 쓰고 GPU·모델은 안 쓴다).
- **화면(JS) 테스트는 node 가 없어도 돈다**(`tests/test_js_parity.find_node` — `NODE_BIN` → PATH → `C:\Program Files\nodejs\node.exe` →
  VS Code(`Code.exe` 를 `ELECTRON_RUN_AS_NODE=1` 로)). **건너뛴 테스트가 있으면 화면 코드를 확인한 것이 아니니 그렇게 보고할 것.**
- **버그를 고치면 그 버그를 다시 내는 입력을 테스트로 남긴다** — 일회용 스크립트로 확인하고 버리지 말 것.
- **push 하면 GitHub Actions 가 Windows·macOS·Linux 에서 돌린다**(`.github/workflows/tests.yml` — **건너뛴 테스트가 있어도 실패**, 결과도
  공개). 그래서 **테스트에 Windows 를 가정하지 말 것**(대소문자 — 같은 파일인지는 `os.path.samefile`, 드라이브 경로, 줄끝 — 러너는 체크아웃 전에 `core.autocrlf false`).
  기록은 docs/test-history.md.
- 테스트의 `cfg`(`tests/conftest.py`)는 `data.*` 경로를 전부 임시 폴더로 적는다 — 새 경로 설정을 쓰는 코드를 시험하면 거기에도 넣을 것(빼면
  `config.resolve` 가 저장소의 `data/` 를 가리킨다).
- **좌표가 '같은 자리' 인지는 `masks.same_rect`(화면 `sameRect`)로 본다** · **Ultralytics 를 올리면 `tests/test_eval_test.py` 부터 볼 것**
  (val 에 `conf=0.25` 를 넘겨 고치지 말 것).

## 라벨 기준

전문·차종별 실물 예시·전수 검사 기록은 [docs/label-rules.md](docs/label-rules.md) — 판정 기준을 바꾸면 그 파일도 같이 고칠
것. **배달 로봇은 라벨하지 않는다**(드론 주차장 장면의 흰 소형 차량 — 모델이 car 로 잡아 missing 후보로 나와도 무시할 것).

**사람을 포함해 라벨하기 애매한 물체는 가릴 영역(`M`)으로 덮는다**(사용자 결정) — 박스를 짐작해 그리지도, 비워 두지도 않는다. 몇 px
조각이라도 덮고, 라벨된 박스와 조금 겹쳐도 괜찮다. 차종만 애매한 차는 여기에 들지 않는다(아래 판정 순서대로).

**사고 난 차도 원래 차종으로 그리고 이미지 태그 `incident` 를 붙인다** — crashed 클래스는 보류했다(사용자 결정). 사용자가 다시 꺼내기
전에는 권하지 말 것.

**차량 클래스 판정 순서** — 크기나 용도가 아니라 **차체가 한 덩어리인가**로 본다. 위에서부터 처음 걸리는 것으로 정한다.
**van 은 car 로 합쳤다**(사용자 결정) — 가를 것은 pickup·truck·bus 와 그 밖(car)이다.

| | 묻는 것 | 결과 |
|---|---|---|
| 0 | 경광등·출동 도색·표지가 **보이는** 출동 차량 — 소방·구급·경찰·도로공사 순찰·견인차, 뒤에 LED 화살표판을 단 차(애매하면 아래 차종으로). 작업용 회전등만 단 화물·공사 트럭(카고 크레인 포함)은 아니다. 경찰 오토바이는 motorcycle + 이미지 태그 `police-motorcycle`(더 모이면 다시 정한다) | **responder** |
| 1a | 적재함이 캡과 **나뉘어** 있고 **열려** 있다(호로·탈착 덮개·캐노피 포함) — **1톤급까지**(포터·봉고·다마스·미국식 픽업) | **pickup** |
| 1b | 위와 같은데 **그보다 크다**(마이티·메가트럭·평판·덤프) | **truck** |
| 2 | 적재함이 나뉘어 있고 차체에 고정된 **상자 바디**다(탑차·트레일러·캡섀시에 얹은 특장차) | **truck** |
| 3 | 한 덩어리인데 **승객 출입문이 일반 버스처럼 따로** 있다(카운티·레스타급 포함) | **bus** |
| 4 | 그 밖 — 승용차·SUV·미니밴, 슬라이딩 도어 승합차, 한 덩어리 상자형 밴(스타렉스·스타리아·하이에이스·레이 등, 옛 van) | **car** |

- **크기를 보는 곳은 1a/1b 하나뿐이다.** 같은 섀시라도 적재함이 따로 얹혔으면 truck/pickup, 캡과 화물칸이 한 몸통이면 car 다.
  개조차·세일 패널 픽업의 판정은 docs/label-rules.md.
- **CCTV 부감에서는 겹바퀴가 거의 안 보인다** — 차종(캡 형상)을 아는 것이 제일 빠르다.
- **낯선 각도에서 실루엣만 보고 판정하지 말 것**(내가 옛 DB 에서 맞는 라벨을 오판한 적이 있다). 축소 대조 시트로는 적재함이 열렸는지도
  자주 틀린다. 후보를 올리기 전에 **원본 해상도로** 다시 보고, 그래도 모르면 사용자에게 물을 것.
- van 을 다시 나누게 되면 그때의 기준(`git show e788f84:CLAUDE.md`)과 합치기 직전 DB(보관 폴더의
  `data/visible/labeling.db.bak_merge_20261102_133352`)를 볼 것.

**이미지 도메인(`images.domain`) — 공중에서 찍었거나 드론이 찍었으면 드론이다**(사용자 결정, 예시는 docs/label-rules.md). 이런 이미지는
`tools/domain_review.py` 가 계속 띄운다 — 다시 오류로 올리지 말 것. CCTV 와 비CCTV 의 경계는 아직 기준이 없다(애매하면 물을 것).

**EXIF 회전 이미지**의 라벨은 회전을 적용한 화면 기준 정규화 좌표이고, **DB 의 width/height 는 회전 전 원시 크기다**(`labeler.py check` 도
원시 크기와 견준다) — 정사각이 아니면 가로·세로가 뒤바뀐다. 그래서 **화면·SAM·크롭 좌표는 회전 적용 크기로**(`yolo_io.display_size`, 크롭은
`ImageOps.exif_transpose`) 계산한다 — PIL 로 그냥 열면 박스가 엉뚱한 자리로 보이지만 라벨은 정상이다.

## 현재 데이터 상태

**데이터를 넣거나 옮기거나, 분할·DB 경로·스키마·가중치·백업을 손대기 전에 전문 `docs/rules/data.md` 를 읽을 것.** 늘 지킬 것:
- **2026-11-10 에 이미지를 전부 비우고 처음부터 다시 모은다**(풀 해상도 캡처를 통째로 쓰고 필요 없는 곳은 가릴 영역으로 덮으려고). 옛
  데이터는 보관 폴더(`ARCHIVE_INFO.txt`, 위치는 `CLAUDE.local.md`). **문서의 이미지 번호(8,031 이하)는 옛 DB 의 것**이고 옛
  test 점수는 새 test 와 견주지 않는다. responder·cone 은 12-06 운영 모델부터 배웠지만 박스가 적어 약하다 — 후보는 OWLv2(`tools/ovd_propose.py` → `tools/import_proposals.py`)나 손으로도.
- **AI Hub '개인형 이동장치'(`aihub_pm`, `ah-0001`–`ah-0200` 가운데 185대)·'다각도 CCTV'(`aihub_mv`, `ah-0201`–`ah-0215` 중 남은 10대)** 는 시범이고
  밖으로 보내지 않는다(위 '먼저 물을 것'). 박스는 전부 사람이 봐야 한다. **test 의 40% 남짓이 AI Hub 라 test 점수는 직접 모은 것과
  AI Hub 를 나눠 볼 것.** 같은 장소가 val·test 와 train 에 갈린 것이 나오면 **val·test 쪽을 train 으로**
  옮긴다(반대 금지). 손으로 더 넣으면 **카메라 키를 `ah-NNNN` 으로** 등록하고 겹침은 `import_aihub_pm.py --check <폴더>` 로 잰다. **mv 키에서는
  같은 자리 일괄 수정·가릴 영역 템플릿을 쓰지 말 것**(한 키에 다른 화면이 섞였다 — 화면별 키를 다시 권하지 말 것). **mv 는 12-02 에 승인
  22장만 남겼다 — 더 넣자고 권하지 말 것.**
- **클래스는 10개다**(마지막 둘이 responder(8)·cone(9), van 은 car 로 합쳤다). **클래스 번호는 순서가 전부다** — config.yaml 의 `classes` 에
  **뒤에만 붙이고** 중간에 끼우거나 빼지 말 것. 맨 끝 클래스를 없앨 때는 `tools/merge_class.py`(박스가 없으면 클래스 칸의 `×`).
- **점수는 클래스별로 비교할 것**(클래스 수·라벨 기준이 다른 모델끼리는 전체 평균이 다른 것을 잰다). `labeler.py split` 은 읽기 전용이
  아니다 — DB 만 보려면 `sqlite3` 를 `mode=ro` 로.
- **분할(`split.py`·`grouping.py`)**: test(15%)는 학습에도 best.pt 고르기에도 쓰지 않는다 — **test 는 `dataset/` 말고 `tools/test_baseline.py`
  로 잰다.** 같은 장면·같은 카메라는 통째로 한쪽에, 기존 이미지는 움직이지 않는다(누수는 `labeler.py split --leak`). 계층화는 클래스 비중만
  맞춘다(가릴 영역이 반 이상 덮은 박스는 빼고 센다) — **출처·도메인 쏠림은 따로 볼 것.** 배정된 분할을 비율 0 으로 빼면 reset 이 아닌 한
  아무것도 쓰기 전에 멈춘다. **손으로 옮길 때는 val·test → train 방향만.**
- **DB 는 `data/visible/labeling.db` — 작업물 그 자체다**(함정 5). 이미지를 `images.path`(절대)·`images.rel` 로 든다. **경로가 맞기 전에는
  스캔·학습·`prune`·정리 버튼을 쓰지 말 것**(라벨째 지운다). 스키마는 `PRAGMA user_version`(지금 `store.SCHEMA_VERSION` 4) — 새 코드가 열 때
  사본을 뜨고 올리고, **더 새 번호의 DB 는 열지 않는다.** **손상이 있으면 아무것도 쓰지 않고 열기를 거절한다** — 고치기는 서버를 끈 뒤 `labeler.py repair` → `repair --apply`.
- **새 수집은 전부 출처(카메라)를 밝힌다** — `unlabeled/<카메라키>/…` 에 두고 `data/visible/cameras.yaml`(실제 장소 — git 금지)에 먼저
  등록한다 — 등록 안 된 폴더가 있으면 scan 이 아무것도 넣지 않고 멈추고, `split:` 고정이 다른 카메라가 dHash 로 이어지면
  분할이 멈춘다. 시드 폴더(`seed_coco`) 아래의 COCO json 은 전부 검수 없이 승인으로 들어가니 검토 전 데이터를 두지 말 것.
- **받는 이미지 형식은 `yolo_io.IMG_EXTS` 하나**(없는 확장자는 scan 이 조용히 건너뛴다).
- **가중치:** `models/best.pt`(운영)는 `best_y26m_10cls_1216.pt`(12-16 승인 523장 · 옛 데이터 10클래스 모델에서 출발, 사용자 결정 '네, 바꾸기' —
  test 78장 0.587 · 직전 운영 12-07b 0.527 을 본 뒤, **12-22 부터의 test 73장으로는 0.605 — 다음 모델은 이것과 견준다**. cone 은 내려갔다. 수치·이전 가중치는 data.md). **학습 입력은 1280·batch 5**
  (VRAM 16GB 에서 m 1280 최대 — 8GB 면 640·10). **`best.pt`·`best.prev.pt` 는 학습이 끝까지 갈 때마다 밀려난다** — 운영할 가중치는 늘
  `best_<이름>.pt` 로 따로 둔다. **출발 가중치는 12-16 부터 `weights/start_y26m_10cls_1124.pt`**(옛 데이터 10클래스 모델, 사용자 결정 — 그 전
  학습 셋은 COCO). **이 파일로 고정한다 — 직전 결과로 바꾸지 말 것.** 학습을 시작하기 전에 어느 출발점인지 한 줄로 말할 것. 이 모델이 배운
  카메라가 val·test 에 들면 점수가 부푼다 — 새 카메라를 나누기 전에 볼 것은 data.md '가중치'.
- **다른 디스크 백업은 날짜 폴더로 뜬다**(뜨는 법 docs/backup.md, 위치·마지막 날짜는 `CLAUDE.local.md`) — 그 뒤에 모은 것은 백업에 없다.

## WSL 학습 (`wsl/`, 웹 UI 'WSL 학습' 버튼)

전문은 `docs/rules/setup.md` 'WSL 학습', 손으로 돌리는 명령은 `wsl/train_wsl.py` 머리말. 학습은 WSL 이 **약 4배 빠르다**. 환경은 WSL 의
`~/miniconda3/envs/yolo_final` — **패키지를 올릴 때는 드라이런으로 torch 를 안 건드리는지 먼저 볼 것.**
- WSL 버튼은 Windows 학습과 같은 인자로 학습하고(`trainer.train_args` → `--hyp`), `train_wsl.py` 는 Windows 코드를 import 하지 않는다.
- **DB 는 WSL 로 가져가지 않는다**(`/mnt/e` 로는 SQLite 잠금이 안 먹는다). 프로젝트마다 WSL 데이터셋 폴더를 **반드시 다르게**.
- **서버를 죽여도 WSL 학습은 계속 돈다** — 그때는 STOP 파일을 직접 만든다. 비교 학습의 **순서 스크립트를 `pkill` 하지 말 것**(HALT·STOP
  파일로 멈춘다), 도는 동안 웹 UI 로 학습을 시작하지 말 것.
- **`wsl -- bash -c '... $변수 ...'` 는 바깥 셸이 변수를 먼저 푼다** — 변수가 든 일은 스크립트 파일로. Git Bash 에서는 `MSYS_NO_PATHCONV=1`.
- **epoch 수가 다른 학습끼리 같은 epoch 의 mAP 를 견주지 말 것**(`cos_lr`). optimizer `auto` 는 `warmup_bias_lr` 을 0 으로 바꾼다.

---

## 반드시 알아야 할 함정

실제로 겪고 원인까지 확인한 것들이다 — **에러 없이 조용히 성능만 깎거나 데이터를 잃는다.** 근거·판별법·대처는 `docs/rules/pitfalls.md`
(번호가 같다 — **그 함정에 닿는 코드를 고치기 전에 읽을 것**).

1. **`dfl` 을 0으로 두지 말 것** — yolo26 에서는 박스 거리 손실 게인이다(0 이면 mAP50-95 만 깎인다). `trainer.check_box_distance_gain()`.
2. **Windows 에서 `cache: ram` 금지**(spawn 워커가 `OSError: [Errno 22]` 로 죽는다 — 지금 `cache: disk`, Linux 는 ram). `trainer.check_ram_cache()`.
3. **하드링크 금지(`hardlink_images: false`)** — Ultralytics 가 깨진 JPEG 을 그 자리에 다시 저장해 원본이 덮인다.
4. **Roboflow YOLO 내보내기는 박스를 자른다** — 데이터는 **COCO 나 Pascal VOC** 로. 섞인 열은 `yolo_io._row_to_box()` 가 행 단위로 살린다.
5. **`labeling.db` 를 함부로 지우지 말 것** — 검수 대기·건너뜀·휴지통 라벨은 DB 에만 있다. 재생성은 **먼저 사용자에게 물을 것.**
6. **코드 파일은 Write / Edit 도구로 고칠 것** — heredoc + 패치 스크립트가 `\n`·`\r`·백슬래시를 깨뜨린다.
7. **Windows 에서 Ultralytics `train()`/`val()` 을 부르는 스크립트는 `if __name__ == "__main__":` 가드 안에**(일회용이면 `workers=0`).
8. **끝난 학습(정지 파일·중단 버튼 포함)의 `last.pt` 로는 이어 학습할 수 없다**(`strip_optimizer()`) — 이어하기는 `resume.pt`. 로직은
   `trainer.py`·`train_wsl.py` 둘 다. **정상 중단은 정지 파일로**(`runs/STOP`, WSL `~/new_env/yolo/runs_wsl/STOP`). **사람이 멈춘 학습·val 을
   train 에서 빌린 학습은 운영 가중치를 바꾸지 않는다**(`trainer.promote_if_finished` — 운영 가중치가 없을 때만 올린다). 이어 학습은
   클래스가 바뀐 세트면 막는다. **Ultralytics 를 올리면 `on_fit_epoch_end`·patience 의 `trainer.stop` 을 소스로
   다시 볼 것.** 끝난 학습의 `epochN.pt` 를 지우기 전에 물을 것.
9. **Windows 는 VRAM 이 모자라도 OOM 없이 조용히 느려진다**(WSL 도) — 판별은 **`results.csv` 의 epoch 소요시간**으로(진단 명령은 pitfalls.md).
   대처는 GPU 쓰는 앱을 닫거나 `labeler.py resume --batch <N>` 으로 `train.batch` 보다 작게.
10. **`run.bat` 에 한글을 넣지 말 것**(주석까지 ASCII — 안내 문구는 `cli.cmd_review()`).
11. **`images.id` 는 AUTOINCREMENT 여야 한다** — `store.py` 의 `AUTOINCREMENT`·`server.py` 의 `Cache-Control: no-cache`·`app.js` 의
    `?v=<updated_at>` 세 겹을 하나도 되돌리지 말 것.
12. **검수 UI 로 추가한 클래스는 DB 의 classes 표에만 있다** — `store.set_classes` 는 목록보다 뒤의 클래스를 지우지 않는다(`drop_extra=True` 일 때만).
13. **정리(tidy)가 같은 이름 파일을 덮어쓴 적이 있다**(`tidy._free_name`). **코드를 고친 뒤에는 검수 서버를 다시 켜야 반영된다.**

---

## 아키텍처·설계 의도

코드는 `src/autolabel/` 에 있다. 각 파일 맨 위 docstring 에 그렇게 된 이유를 적어 두었으니 고치기 전에 읽을 것.
- 학습은 매번 **같은 출발 가중치**(`model.base`)에서 **새로** 미세조정한다 — 이어 학습하면 자기학습 루프에서 모델이 자기 오류를 굳힌다.
  출발 가중치가 무엇인지는 위 '현재 데이터 상태' 의 가중치 줄.
- 분할은 DB 에 고정한다(위 '현재 데이터 상태') — 그래야 사이클 간 비교가 유효하다.
- **자동 승인은 없다** — 신뢰도가 높아도 사람이 봐야 학습에 들어간다.
- 재스캔은 이미 등록된 이미지를 건너뛴다(UI 에서 손본 라벨을 원본으로 되덮지 않는다). **`INSERT ... ON CONFLICT DO UPDATE` 뒤에 `lastrowid`
  를 쓰지 말 것** — UPDATE 로 끝나면 다른 행의 id 가 남는다(지금은 `DO NOTHING` + `rowcount`).
- **중복 유입:** 바이트가 같은 새 파일은 등록하지 않는다(`dupcheck.py`). 재압축된 같은 사진은 아직 못 잡는다(`dupcheck.py` 머리말).

## UI 조작

전문은 [src/autolabel/CLAUDE.md](src/autolabel/CLAUDE.md)(그 폴더의 파일을 다룰 때 읽힌다. `tools/` 만 고치더라도 박스 저장·가릴 영역·검수
서버를 건드리면 먼저 읽을 것)와 `docs/rules/setup.md` 'UI 조작'. 늘 알아야 할 것만:
- **편집은 0.6초 뒤 자동 저장된다** — UI 를 시험하면 실제 작업물이 바뀐다. 시험은 **DB 복사본** 서버에서, `backup.keep: 0` 으로.
- **박스를 바꾸는 길은 전부 `store._replace_boxes` 를 지난다**(변경 이력). 그림 파일을 바꿀 때는 `store.replace_file`(가릴 영역이 있으면
  `masks=`). 이력은 SQL 로 바로 읽지 말고 `store.box_history`·`history_entry` 로.
- **가릴 영역**은 DB `masks` 표에만 있고 학습 세트·이미지 내보내기만 칠한다. **test 는 칠하지 않고 '채점에서 빼는 자리' 로 쓴다**(사용자
  결정 — `ignore/…png`, `wsl/eval_test.py` 의 `IgnoreValidator`). 다각형이 있으니 **`masks` 를 SQL 로 바로 읽지 말고** `store.get_masks`·
  `masks_by_image` 로. 덮는 몫은 `masks.covered` ↔ `app.js` 의 `maskCover` — 고치면 둘 다.
- **작업 배치**: **'데이터셋' 은 여전히 `approved` 하나다** — `reviewed`('검수 끝')는 학습·분할·내보내기에 들지 않고, 한꺼번에 올리는 것은
  그 배치의 reviewed 뿐이다(검수 대기·미라벨을 올리는 길을 만들지 말 것). 규칙 전문은 src/autolabel/CLAUDE.md '작업 배치'.
- 출처(카메라) 없이는 이미지를 넣지 않는다(모르면 자동 카메라 `vid-NN`) · **DB 의 `camera` 만 SQL 로 바꾸지 말 것**(이미지 보기의 `옮기기`) ·
  **데이터의 박스 수·크기를 말할 때는 데이터 점검(`health.report`)의 수치를 쓰고, SQL 로 바로 셌으면 가려진 박스를 뺐는지 밝힐 것.**
- 코드를 고친 뒤에는 검수 서버를 다시 켜야 반영된다.

---

## 다음에 할 일

목록·수치·경위는 [docs/next.md](docs/next.md)(번호는 그대로다). **다음 일을 고르거나 학습·데이터 수집·분할·Runpod·자동 캡처를 손대기 전에
읽을 것.** 늘 지킬 것만:
- **첫 분할은 12-06 에 실제 DB 에 썼다**(사용자 결정 — 사본으로 미리 견준 안 중 B — 12-22 에는 train 372 · val 78 · test 73). 경위·`split:` 고정·
  남은 쏠림(val 의 직접 모은 scooter 0)은 5번. 이제 배정은 움직이지 않고 새 이미지만 나뉜다 — `split:` 고정을 바꿔도 이미 배정된 이미지는 그대로고
  새 이미지만 그리로 가서 한 카메라가 두 분할로 갈린다(바꾸기 전에 물을 것).
- **Runpod 로 x·1280 을 재 보는 일은 사용자가 다시 꺼내기 전에는 띄우자고 권하지 말 것**(6번).
- 다른 디스크 백업은 12-18 것이 마지막이다(`CLAUDE.local.md`) — 새로 모은 사진이나 운영 가중치가 생기면 새 날짜 폴더로, 뜨기 전에 물을 것(5번).
- `tools/auto_capture.py` 는 진짜 서버·진짜 DB 로는 아직 안 돌렸다 — 사용자가 한다(7번).

## 사용자에 대해

- 한국어로 소통한다.
- 검증을 중시한다. 수치와 근거를 제시하면 잘 받아들이고, 추측을 사실처럼 말하면 정확히 짚어낸다. **모르면 코드나 실측으로
  확인하고 답할 것.**
- 원본 데이터를 옮기거나 지우는 작업은 반드시 먼저 확인을 받을 것(위 '먼저 물을 것').
