# 환경·git·프로젝트 탭·WSL 학습·UI 조작 — 전문

루트 `CLAUDE.md` 에서 글자 그대로 옮겨 온 절이다(2026-12-06 — 늘 실리는 파일을 줄이려고. 루트에는 늘 지킬 것만 요약해 두었다).
**규칙을 고치면 이 파일을 고치고, 루트의 요약은 뜻이 바뀔 때만 함께 고친다.** 글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절이다.
**패키지·Runpod·Roboflow·git 설정·WSL 학습을 손대기 전에 읽을 것.**

## 환경 (이미 구성됨)

`python` 은 반드시 `.venv\Scripts\python.exe` 를 쓴다 — 시스템 Python 에는 아무것도 없다. **PyTorch 는 CUDA 인덱스에서만** 받는다
(잠금이 `+cu134` 까지 고정해 CPU 빌드로 조용히 바뀌는 대신 'No matching distribution' 으로 멈춘다). 이 PC 의 `.venv` 에 torch 를 다시 깔
때는 잠금의 판을 빌드 표시까지 적는다(`==2.15.0` 만 적으면 CPU 빌드가 깔렸어도 '이미 설치됨' 으로 넘어간다):

```bash
.venv/Scripts/python.exe -m pip install torch==2.15.0+cu134 torchvision==0.29.2+cu134 --index-url https://download.pytorch.org/whl/cu134
```

**의존성 범위는 `pyproject.toml`, OS·GPU 별 잠금은 `locks/` 다**([locks/README.md](../../locks/README.md)). 개발 PC 의 `.venv` 는
`locks/win-cu134-py315.txt` 와 같은 판이고, `requirements.txt`(cu130 · 3.14)는 옛 노트북에서 개발하던 판으로 그대로 둔다(더 다시 확인하지
않는다). **이 `.venv` 에 `pip install -e .`·`-r locks/…` 를
하지 말 것**(다른 프로젝트가 빌려 쓴다 — 시험은 새 venv 에서). 범위를 바꾸거나 `.venv` 의 패키지를 올리면 `python locks/compile.py`
(`--dev-venv .venv`) 로 잠금을 다시 만들고 `tests/test_deps.py` 를 돌린다. Ultralytics 는 범위 위쪽이 함정 8 을 소스로 확인한 판(8.4.228 — Windows `.venv`·WSL `yolo_final` 둘 다, 12-06)이다
— 올리려면 확인한 뒤 위쪽을 고친다.

**`autolabel` 패키지를 import 하면 `YOLO_AUTOINSTALL=false` 가 기본으로 놓인다** — Ultralytics 가 모자란 패키지를 이 `.venv` 에 스스로 깔지
않는다(필요한 것은 `pyproject.toml` 의 범위·묶음에 맞춰 직접 깐다). 켜려면 환경 변수를 `true` 로.

**Runpod (클라우드 GPU 대여).** 다시 붙이는 명령·과금·GPU 고르기·pod 에서의 준비(Pillow·`/root`·RAM 한도)는 [docs/runpod.md](../runpod.md)
— **pod 를 띄우기 전에 읽을 것.** 고른다면 RTX 6000 Ada 이고, 멈춘 pod 도 볼륨 요금이 나가며 다시 안 켜질 수 있다. **새 Windows PC 에
WSL 학습 환경을 직접 세팅하는 길은 [docs/desktop-setup.md](../desktop-setup.md)** — 사용자가 Claude 없이 따라 하는 런북이다.

**Roboflow.** claude.ai 커넥터로 붙였었다(지금은 커넥터 목록에 없다 — 다시 쓰려면 claude.ai 커넥터 설정에서). **워크스페이스는 비어 있다**
(스토리지 크레딧 때문에 사용자가 지웠다) — **그래서 옛 시드는 보관 폴더와 그 사본이 유일한 사본이다**(이 PC 의 위치는 `CLAUDE.local.md`, 담긴 것은 docs/rules/data.md).
- 데이터를 받을 때는 **COCO 로**(함정 4). Universe 검색은 조회만 한다(크레딧이 드는지는 확인하지 않았다).
- **다시 올리게 되면 먼저 볼 것**(docs/provenance.md 의 AI Hub 약관 항목): 새 워크스페이스는 설정 'Data Licensing and Model Training' 이
  켜진 채 시작해, 비공개 프로젝트의 그림도 Roboflow 가 제품 개선과 남에게 라이선스하는 데이터셋에 쓸 수 있다(끄는 것은 무료 — 이미
  모은 것은 안 지운다). 옛 'Public' 워크스페이스는 전부 Universe 에 공개된다. 우리 워크스페이스가 어느 쪽인지는 확인하지 않았다 — CCTV
  캡처(실제 장소가 찍힌다)를 올리기 전에 볼 것.
- **남의 데이터셋을 넣을 때:** 시드(COCO) 경로는 라벨을 **검수 없이 곧바로 approved** 로 넣고, config 의 `classes` 와 이름이 다른
  카테고리(`pedestrian`·`SUV`·`Pickup Truck` 등)는 **버린다**(`coco_io.read_coco`). 미라벨 폴더로 넣으면 라벨을 읽지 않는다. 그래서
  카테고리 이름을 먼저 우리 클래스로 바꾸고, 우리 클래스를 **빠짐없이** 라벨한 데이터인지 볼 것 — 사람이 빠진 이미지가 승인되면 모델이
  사람을 배경으로 배운다. Objects365 의 `Scooter` 는 오토바이형이고 우리 scooter 는 전동 킥보드다.

**Objects365 는 프로젝트에서 뺐다**(DB 에 o365 행 없음). 다시 넣게 되면 [docs/provenance-surveys.md](../provenance-surveys.md) 'CLAUDE.md 에서 옮겨 온
메모' 의 Objects365 를 볼 것 — 넣은 뒤 `labeler.py label --all` 금지.

## git

브랜치 `main`, `core.autocrlf=false`(파일을 바이트 그대로 둔다). **데이터와 DB 는 git 이 아니라 백업으로 지킨다**(빼는 것은 `.gitignore`).
- **원격은 GitHub `Ch2Su/Local-Auto-Image-Labeling`(`https://github.com/Ch2Su/Local-Auto-Image-Labeling.git`) — public 이다.** **push 하는
  순간 누구나 본다** — 올리기 전에 담긴 내용을 볼 것. **올린 커밋은 다시 쓰지 말 것**(amend·rebase 뒤 force push 금지 — 칠판이 커밋을
  해시로 가리킨다). **public 에 올라간 것은 이력을 고쳐 force push 해도 GitHub 에 옛 커밋이 해시로 남는다** — 키·개인정보가 올라갔으면
  지워졌다고 여기지 말고 바로 사용자에게 알릴 것. 계정·저장소 이름이 바뀐 옛 주소(`chisu0208`·`Local-Auto-Labeling`)는 리다이렉트에
  기댄다 — 다른 클론도 `git remote set-url` 할 것.
- **로컬의 `refs/archive/*` 는 push 하지 말 것** — `refs/archive/pre-noreply/main`(커밋 메일을 감추기 전 이력, 대응표
  `.git/noreply-rewrite-20261102.map`, 옛 저장소 `Local-Auto-Labeling-old` 는 private)·`refs/archive/pre-placename/main`(지명을 빼기 전,
  대응표 `.git/placename-rewrite-20261109.map`·`.git/camkey-rewrite-20261109.map`).
- **실제 장소 이름은 git 에 넣지 말 것 — 문서·코드 주석·커밋 메시지 모두.** `cameras.yaml` 의 `place`(도로·교량·휴게소·IC·지사 이름,
  화면에 찍힌 지명 글자)는 카메라 키(`hw-04` 처럼)로 쓴다. **카메라 키도 지명이 드러나지 않게 짓는다**(고속도로 카메라는 `hw-01`–`hw-09`
  — docs/provenance.md). 새 카메라는 다음 번호로 등록한다.
- **이 저장소의 `user.email` 은 `.git/config` 의 noreply 다**(`42445310+chisu0208@users.noreply.github.com`). 새로 클론한 곳에서는 자동 커밋
  훅이 돌기 전에 같은 설정을 할 것 — 안 하면 원래 메일이 다시 커밋에 들어간다(이 메일의 커밋은 id 로 `Ch2Su` 계정에 연결된다).
- **턴이 끝날 때마다 자동 커밋된다**(`.claude/settings.json` 의 Stop 훅 → `.claude/hooks/autocommit.sh`, 추적 파일이라 클론한 PC 에서도
  돈다). 바뀐 것을 임시 색인으로 `git add -A` 해 '자동 커밋: <파일 이름들>' 으로 남기고, 5MB 넘는 파일은 빼고 알린다. 머지·리베이스·
  cherry-pick·revert 중, HEAD 가 브랜치에 없을 때, 충돌이 남았거나 담을 내용에 충돌 표시·**키 모양 줄**이 있을 때, 200개 넘게 바뀌었을
  때는 알리고 건너뛴다. 워크트리에서 일하면 그 워크트리를 커밋한다. 사용자가 직접 고친 파일도 같이 담긴다. 의미 있는 단위로 남기려면
  턴이 끝나기 전에 직접 커밋한다.
- **훅을 시험할 때는** 시험 저장소를 만들어 `CLAUDE_PROJECT_DIR=<시험 저장소> bash <시험 저장소>/.claude/hooks/autocommit.sh`
  로만 돌릴 것 — 기본값이 이 저장소라 그냥 돌리면 실제로 커밋한다.
- 코드 리뷰·수정 범위는 `git diff HEAD~N`·`git log` 로 잡는다(작업 트리는 턴마다 비워진다).
- **LICENSE 는 GNU AGPL-3.0 이다**(코드가 Ultralytics(AGPL-3.0)를 import 한다). 본문은 GitHub `licenses/agpl-3.0` 그대로이고 고치면 안 된다.
- **비밀:** GitHub 비밀 검사·push 보호는 GitHub 이 아는 종류의 키만 막는다. 그 밖에는 `.gitignore` 맨 끝의 비밀 파일 이름 블록(`.env`·
  `*.pem`·`id_ed25519*`·`credentials.*`·`.mcp.json`·`**/.gemini/settings.json` 등, runs/ 밖의 데이터 사본·영상·로그·압축)과 자동 커밋 훅의
  키 모양 검사(정해진 패턴만)뿐이다. **이름 블록은 추적되는 파일을 못 막는다** — `.claude/settings.json` 의 `env`·runs/ 화이트리스트의
  .json·.yaml 메모에 키를 적으면 훅의 검사만 남고, 손으로 하는 커밋은 그것도 거치지 않는다. 그래서 키는 환경 변수에만 둔다. 새 비밀
  패턴은 그 블록에 넣을 것 — runs/ 화이트리스트보다 **뒤에** 있어야 runs/ 아래에서도 먹는다. `runs/runpod/` 의 json·`.claude/worktrees/` 도 뺀다.
- **줄끝:** `.gitattributes` 가 `*.sh` 만 LF 로 고정하고, 나머지는 CRLF·LF 가 섞인 채 바이트 그대로다(이 파일은 CRLF). 작업 트리의 .sh 를
  CRLF 로 저장하면 git 에는 안 보이는데 WSL 이 `$'\r'` 오류를 낸다 — `git ls-files --eol -- '*.sh'` 의 `w/crlf` 로 찾아
  `sed -i 's/\r$//' <파일>`.
- **GitHub 은 한 문단(표는 한 칸) 안의 `~` 두 개를 취소선으로 그린다** — 같은 문단에 `~` 가 또 있으면 `\~` 로 쓸 것(인라인 코드·코드 블록
  안은 괜찮다). 확인은 그 파일을 `gh api markdown`(mode `markdown`)으로 그려 `<del>` 이 없는지 본다.

## 프로젝트(데이터셋) 탭

지금 프로젝트는 **가시광 하나다**(열화상·화재는 뺐고, 화재 데이터는 이제 어디에도 없다). 목록은 `projects.yaml`, 프로젝트 하나 = config
파일 하나다(데이터 폴더·DB·가중치·`runs` 이름이 config 로 갈린다). 항목이 하나면 상단의 프로젝트 고르기를 그리지 않는다(app.js
`renderProjects`). `labeler.py review` 는 모든 프로젝트를 `/p/<이름>/` 에 띄우고(`/` 는 첫 프로젝트로, `/api/projects` 는 프로젝트 목록),
`labeler.py --config <설정> review` 는 그 하나만 띄운다(고르기 없음).
- 서버 안에서 앱을 프로젝트마다 따로 만든다(`server.create_multi_app` — Store·작업큐·SAM 이 따로다). **'현재 프로젝트' 를 서버에
  하나 두고 바꾸는 방식은 쓰지 말 것** — 자동 저장 때문에 브라우저 탭 두 개가 엉뚱한 프로젝트에 저장한다.
- **GPU 작업(predict·train·resume·train_wsl·resume_wsl)은 프로젝트를 가로질러 하나만 돈다**(`jobs._claim_gpu`, 막히면 409).
  SAM 도 프로세스에 하나만 올린다(`segmenter._active`).
- **웹 UI 의 API 주소는 전부 현재 경로 기준이다**(`app.js` 의 `BASE`·`url()`) — 절대경로 `/api/...` 를 새로 쓰면 `/p/<이름>/` 에서
  깨진다(프로젝트 목록과 새 프로젝트 만들기만 루트의 `/api/projects…` 를 부른다 — `web/project.js` 의 `rootApi`).
- **새 프로젝트는 검수 UI '데이터 → 새 프로젝트…', 시작 모델은 '모델 → 시작 모델 바꾸기…' 로 만든다·바꾼다**(README '3. 새 프로젝트'·
  '시작 모델 바꾸기'). 목록은 git 밖 `data/projects_added.yaml`(사람이 적은 제목이 공개 저장소에 안 들어가게), 설정은
  `data/<이름>/project.yaml` — 설정을 다시 쓰는 것은 `project.yaml` 뿐(사람이 쓰는 config.yaml 은 주석이 지워지니 고치지 않는다).
  **모델 출력 번호와 프로젝트 클래스 번호는 다르다** — 이름(또는 설정의 `class_map`)으로 잇고 출력 번호는 저장하지 않는다. 클래스
  번호를 잇는 새 코드는 `build_class_map(…, cfg.class_map)` 으로. 규칙·지킬 것은 docs/rules/classes.md 와 `classmap.py` 머리말.
- 다른 명령은 `labeler.py --config <설정> scan` 처럼 고른다(`--config` 는 하위 명령 **앞**). 새 프로젝트의 클래스는 첫 `scan`
  때 DB 에 들어간다. 새 프로젝트는 `data:`·`model.weights`·`train.overrides.name`·`wsl.dataset`·`wsl.name` 을 **전부** 새
  이름으로 — 하나라도 겹치면 가중치·학습 폴더·WSL 데이터셋을 서로 덮는다.

## WSL 학습 (`wsl/`, 웹 UI 'WSL 학습' 버튼)

학습은 WSL 이 **약 4배 빠르다**(9월에 옛 노트북에서 같은 조건 epoch 258초 → 62초 — ram 캐시·워커 8·fork 덕인데 몫은 가르지 않았다).
환경은 WSL Ubuntu 의 conda `~/miniconda3/envs/yolo_final`(만드는 순서·지금 판은 docs/desktop-setup.md 4절). **패키지를 올릴 때는 드라이런으로
torch 를 안 건드리는지 먼저 볼 것** — PyPI 의 torch 가 CUDA 빌드를 덮어쓸 수 있다. 올리기 전에 `pip freeze` 를 파일로 남겨 되돌릴 기준으로
삼는다.

버튼의 흐름(데이터셋 → 복사 → 학습 → 승격)·[중단] 은 `wsl_train.py` 머리말, 설정은 `config.yaml` 의 `wsl:`.
- **WSL 버튼은 Windows 학습 버튼과 같은 인자로 학습한다**(`trainer.train_args(cfg)` → `train_wsl.py --bare --hyp KEY=VALUE`, `--dry-run` 으로
  확인). `train_wsl.py` 는 Windows 프로젝트 코드를 import 하지 않는다. `wsl.exe -d <배포판> --exec` 로 **셸 없이** 부르고, 값은 영숫자와
  `_ . + - =` 만 넘긴다(`wsl_train.hyp_tokens`).
- **DB 는 WSL 로 가져가지 않는다** — `/mnt/c` 같은 Windows 드라이브로는 SQLite 잠금이 안 먹어 검수 서버와 함께 쓰면 손상될 수 있다. 이미지·라벨(과 test 의
  `ignore/` 그림)만 복사한다. 프로젝트를 늘리면 WSL 데이터셋 폴더를 **반드시 다르게** 둘 것(`--delete` 동기화가 서로 덮는다).
- **복사는 우리 사본으로 알아볼 수 있는 폴더에만 한다**(`wsl/sync_guard.py` — `sync_dataset.sh` 가 무엇을 바꾸기 전에 부른다. 새·빈 폴더,
  표식 `.autolabel_wsl_copy.json`, 표식 전의 사본은 모양으로). 손으로 부를 때도 같다. 복사한 뒤 사본을 다시 재어 만든 세트와 다르면
  `--checksum` 으로 한 번 더 복사하고, 그래도 다르면 **학습하지 않는다**(`wsl_train._copy_to_wsl`, 2026-12-18 — 전에는 경고만).
- `wsl.cache` 는 ram·disk·false 만 받는다(YAML 의 false 도 — `_cache_mode`). 다른 값은 세트를 만들기 전에 멈춘다.
- **서버를 죽여도 WSL 학습은 계속 돈다** — 그때는 STOP 파일을 직접 만든다. `--stop-at N` 은 N epoch 을 마치면 정지 파일처럼 멈춘다(lr
  스케줄은 그대로, `--resume` 으로 잇는다).
- 'WSL 이어하기' 는 train_wsl.py 가 쓸 수 있는 resume.pt·last.pt 만 띄우고, `--resume` 은 results.csv 를 체크포인트 epoch 까지 자른다(원본
  `.csv.bak`).
- 비교 학습은 `runs/compare_0918/run_compare.sh`(결과는 `runs_cmp/` — 'WSL 이어하기' 가 집어 가지 않게). **순서 스크립트를 `pkill` 하지
  말 것**(학습도 같이 죽는다) — 멈출 때는 `touch ~/new_env/yolo/runs_cmp/HALT ~/new_env/yolo/runs_cmp/STOP`. 도는 동안 웹 UI 로 학습을
  시작하지 말 것.
- **`wsl -- bash -c '... $변수 ...'` 는 바깥 셸이 변수를 먼저 풀어 빈 값이 된다** — 변수가 든 일(파일 지우기 포함)은 셸 스크립트 파일로
  돌린다. Git Bash 에서 `wsl` 을 부를 때는 `MSYS_NO_PATHCONV=1` 을 붙인다(아니면 `/mnt/c/...` 가 바뀐다).
- **optimizer `auto` 는 `warmup_bias_lr` 을 0 으로 바꾼다** — MuSGD 를 이름으로 고정한 직접 실행(예전 `probe_scale.py`·`finetune.py` 기록 포함)은 본 학습과
  이 값이 다르다. **epoch 수가 다른 학습끼리 같은 epoch 의 mAP 를 견주지 말 것**(`cos_lr` 이 총 epoch 에 묶인다).
- 모델·해상도별로 들어가는 batch 는 docs/experiments-old.md 의 '모델 크기 × 해상도 × batch 별 학습 VRAM'(8GB), docs/experiments.md 의 '16GB 에서 1280'·'yolo26n 은
  어디까지'(16GB — 화면이 붙은 GPU 0 은 약 1GB 덜). WSL 도 넘치면 OOM 없이 느려진다(함정 9).
- 손으로 돌리는 명령(동기화·학습·STOP·`--resume`)은 `wsl/train_wsl.py` 머리말에 있다. `wsl/train_ignore.py`(가릴 영역을 칠하지 않고 손실에서
  빼는 실험, docs/ignore-loss.md)는 Ultralytics 의 학습기를 이어받아 돌며 이어하기·정지 파일이 없다.

## UI 조작

전문은 [src/autolabel/CLAUDE.md](../../src/autolabel/CLAUDE.md)·화면 규칙은 [src/autolabel/web/CLAUDE.md](../../src/autolabel/web/CLAUDE.md)(그 폴더의 파일을 다룰 때 읽힌다.
  클래스·캡처 규칙은 docs/rules/classes.md·capture.md. `tools/` 만 고치더라도 박스 저장·가릴 영역·검수
서버를 건드리면 먼저 읽을 것). 늘 알아야 할 것만:
- **편집은 0.6초 뒤 자동 저장된다** — UI 를 시험하면 실제 작업물이 바뀐다. 시험은 **DB 복사본** 서버에서, `backup.keep: 0` 으로. **같은
  이미지를 두 탭에서 고치면 나중 저장이 409(충돌)로 막히고 그린 것은 화면에 남는다**(편집 버전 `images.rev`). 서버는 프로젝트 그림 폴더
  (`Config.image_roots` — 바깥 디스크의 그림 폴더는 설정 `data.image_roots` 목록으로 더한다) 밖의 파일을 내주거나 지우지 않는다.
- **박스를 바꾸는 길은 전부 `store._replace_boxes` 를 지난다**(변경 이력). 그림 파일을 바꿀 때는 `store.replace_file` — 가릴 영역이 있는
  이미지는 `masks=` 를 줘야 한다. 이력의 박스·영역 목록은 `hist_lists` 에 한 번만 두고 `box_history` 는 `#id` 로 가리킨다 — 도구에서
  before·after 를 SQL 로 바로 읽지 말고 `store.box_history`·`history_entry` 로.
- **가릴 영역**은 DB `masks` 표에만 있고 학습 세트·이미지 내보내기만 칠한다. **test 는 칠하지 않고 '채점에서 빼는 자리' 로 쓴다**(사용자
  결정 — 반 이상 덮인 라벨은 test 라벨 파일에서도 빼고, 칠할 자리를 `ignore/…png` 로 남겨 평가 도구가 그 자리의 예측을 세지 않는다:
  `wsl/eval_test.py` 의 `IgnoreValidator` 를 `tools/test_baseline.py`·`test_tiles.py` 도 쓴다 — masks.py 머리말). 덮는 몫은 `masks.covered` 와
  `app.js` 의 `maskCover` 가 같은 식이다 — 고치면 둘 다. **사각형과 다각형** 이 있다 — 다각형은 `poly` 열의 꼭짓점 JSON(x1·y1·x2·y2 는
  바깥 사각형)이라 **`masks` 를 SQL 로 바로 읽지 말고** `store.get_masks`·`masks_by_image`(행은 `masks.from_row`)로.
- **작업 배치(`workbatch.py`·`upload.py`·`web/work.js`)**: 한 번에 넣은 묶음(영상 캡처의 넣기·웹 이미지 넣기·폴더 스캔)이 '작업 N' 이다.
  규칙 전문은 src/autolabel/CLAUDE.md '작업 배치'. 늘 지킬 것: **'데이터셋' 은 여전히 `approved` 하나다** — 새 상태 `reviewed`('검수 끝' —
  '모아서 한꺼번에' 배치에서 승인 대신)는 학습·분할·내보내기 어디에도 들지 않고, 한꺼번에 올리는 것은 그 배치의 reviewed 뿐이다(검수
  대기·미라벨을 올리는 길을 만들지 말 것). **실제 DB 에는 새 코드가 `Store` 를 처음 열 때 표·열을 더한다** — 직전에
  `backups/labeling_before_workbatch_<시각>.db` 로 뜬다(사용자 결정). `ingest` 를 부르는 새 길은 `workbatch.ingest_as_batch` 로.
- **영상 캡처 탭·카메라 등록/고치기/지우기/키 바꾸기(`capture.py`·`provenance.py`·`camera_rename.py`)·몇 장만 다른 카메라로 옮기기
  (`camera_move.py`)·데이터 점검 보기(`health.py`)** 의 규칙은 docs/rules/capture.md(데이터 점검은 src/autolabel/CLAUDE.md '데이터 점검')에 있다. 늘 지킬 것만: 출처(카메라) 없이는 이미지를
  넣지 않는다(분할이 카메라째다 — 모르면 자동 카메라 `vid-NN`) · **DB 의 `camera` 만 SQL 로 바꾸지 말 것**(파일은 옛 카메라 폴더에 남아
  정리(tidy)·분할 묶음이 어긋난다 — 이미지 보기의 `옮기기`) · **데이터의 박스 수·크기를 말할 때는 데이터 점검(`health.report`)의 수치를
  쓰고, SQL 로 바로 셌으면 가려진 박스를 뺐는지 밝힐 것.**
- 코드를 고친 뒤에는 검수 서버를 다시 켜야 반영된다. TestClient 는 `base_url="http://127.0.0.1:7860"`.
