# Windows PC 에 WSL 학습 환경 세팅하기 — 런북

**Claude 없이 이 문서만 보고 따라 할 수 있게** 쓴다. `powershell` 블록은 Windows PowerShell, `bash` 블록은 WSL(Ubuntu) 안에서 돌린다.
저장소·`.venv`·데이터 되살리기·경로 맞추기는 [README](../README.md) '새 PC 에서 시작하기' 에 있고, 여기에는 그 밖의 것(Windows 준비 ·
다른 PC 에서 데이터 옮기기 · WSL 학습 환경 · 원격 검수)만 둔다. 백업은 [backup.md](backup.md), 클라우드 GPU 는 [runpod.md](runpod.md).

2026-11-12 에 노트북에서 집 데스크탑으로 옮기려고 썼고 11-15 에 그대로 옮겼다. **12-08 에 지금 개발 PC 기준으로 줄였다** — 조립·BIOS,
노트북과 견준 표, 체크리스트가 든 처음 판은 `git show 137f1ed:docs/desktop-setup.md`. 이 PC 의 사양·경로는 git 밖 `CLAUDE.local.md`.
키·토큰은 문서·config 에 적지 않는다(저장소가 public).

## 1. Windows 준비

- BIOS 에서 **가상화(Intel VT-x 등)** 가 켜져 있어야 WSL2 가 돈다. 내장 그래픽이 없는 CPU 면 모니터는 그래픽카드에 꽂는다.
- **NVIDIA 드라이버는 Windows 에만** 최신으로 깐다 — WSL 안에는 깔지 않는다. 확인:

```powershell
nvidia-smi
```

  GPU 이름·메모리와 `CUDA Version` 이 보이면 된다(쓰는 PyTorch 빌드의 CUDA 판 — 지금 13.4 — 보다 낮으면 드라이버를 올린다).
- **절전을 끈다**(학습·원격 접속 중에 잠들면 안 된다).

```powershell
powercfg /change standby-timeout-ac 0
```

```powershell
powercfg /change hibernate-timeout-ac 0
```

- **긴 학습 전에는 Windows 업데이트를 일시 중지한다** — 11-18 에 학습 도중 업데이트가 PC 를 다시 시작한 적이 있다.

## 2. 저장소와 Windows 쪽 환경

README '새 PC 에서 시작하기' 1–3단계 그대로다. 덧붙일 것만:
- 저장소는 OneDrive·문서 폴더 아래를 피한다(동기화가 SQLite 파일을 건드린다).
- **데이터를 옮기기 전에는 `labeler.py` 를 돌리지 않는다**(검수 UI 포함) — 빈 `labeling.db` 를 새로 만든다.
- Claude Code 를 그 PC 에서 쓸 때는 `git config user.name`·`user.email`(GitHub noreply 주소)을 먼저 정한다 — 자동 커밋 훅이 쓴다.

## 3. 다른 PC 에서 데이터 옮기기

쓰던 PC 에서 **검수 서버·학습을 끄고** 한다. 옮길 것은 README 4단계의 네 폴더다(git 에 없다). 아래에서 `<옛 저장소>` 는 쓰던 PC 의
저장소 폴더, `X:\move` 는 외장 드라이브의 폴더다.

**① DB 는 파일을 그냥 복사하지 말고 sqlite `backup()` 으로 뜬다**(쓰던 PC, 저장소 폴더에서 — 먼저 `mkdir X:\move`):

```powershell
.venv\Scripts\python.exe -c "import sqlite3; s=sqlite3.connect('data/visible/labeling.db'); d=sqlite3.connect(r'X:\move\labeling.db'); s.backup(d); d.close(); s.close()"
```

**② 나머지는 robocopy**(쓰던 PC). `data\visible` 은 DB 파일과 다시 만들 수 있는 폴더를 뺀다 — backup.md 와 같은 제외 목록이다. 종료 코드
0–7 이 성공이다:

```powershell
robocopy <옛 저장소>\data\visible X:\move\data\visible /E /XJ /COPY:DAT /DCOPY:DAT /R:1 /W:1 /MT:8 /XD thumbs capture dataset __pycache__ /XF labeling.db labeling.db-wal labeling.db-shm labeling.db-journal *.tar
```

```powershell
robocopy <옛 저장소>\models X:\move\models /E /COPY:DAT /R:1 /W:1
```

```powershell
robocopy <옛 저장소>\weights X:\move\weights /E /COPY:DAT /R:1 /W:1
```

(`runs\` 는 중단한 학습을 이어 하려는 때만 — 체크포인트가 데이터셋의 절대경로를 들고 있어 같은 경로가 아니면 이어지지 않는다. 텍스트
기록은 git 에 있다.)

**③ 새 PC 에서 제자리로** — 같은 robocopy 를 `X:\move\…` → 새 저장소의 `data\visible`·`models`·`weights` 로 돌리고, DB 를 넣는다:

```powershell
copy X:\move\labeling.db <새 저장소>\data\visible\labeling.db
```

**④ 경로 확인 — 반드시 한다.** DB 는 이미지를 절대경로로 들고 있다. 이미지와 함께 옮겼으면 DB 를 열 때 저절로 맞춰지지만(README 5단계),
**확인 전에는 scan·학습·prune·정리 버튼을 쓰지 않는다**(prune·정리는 '파일 없음' 인 행을 라벨째 지운다).

```powershell
.venv\Scripts\python.exe labeler.py check
```

`이상 없음.` 이 나오고 `labeler.py status` 의 장수가 쓰던 PC 와 같으면 된다. 같아지기 전에는 **쓰던 PC 의 원본을 지우지 않는다.**

## 4. WSL2 학습 환경

검수 UI 의 `모델 → WSL 학습` 버튼이 쓰는 환경이다. 아래 판은 **2026-12-08 에 이 PC 의 환경에서 읽은 것**이다(Windows `.venv` 의 잠금
`locks/win-cu134-py315.txt` 와 같은 판 — 이 명령으로 빈 WSL 에 처음부터 다시 깔아 본 것은 아니다).

### 4.1 설치

관리자 PowerShell 에서(끝나면 재부팅). 처음 켜면 리눅스 사용자 이름·비밀번호를 정한다.

```powershell
wsl --install -d Ubuntu
```

### 4.2 메모리 한도

기본값은 RAM 의 절반이라 데이터셋 RAM 캐시(`config.yaml` 의 `wsl.cache: ram`)와 워커에 모자랄 수 있다. `C:\Users\<윈도우사용자>\.wslconfig`
에 RAM 의 3/4 쯤을 적는다(이 PC 는 64GB 중 48GB):

```ini
[wsl2]
memory=48GB
```

```powershell
wsl --shutdown
```

### 4.3 conda 환경

**환경 이름은 `yolo_final`, 위치는 `~/miniconda3`** 여야 한다 — `config.yaml` 의 `wsl.python` 이 `~/miniconda3/envs/yolo_final/bin/python`
이다. 이 PC 는 Miniforge 를 그 자리에 깔았다(conda-forge 만 써서 기본 채널 약관 동의가 필요 없다):

```bash
wget https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh
```

```bash
bash Miniforge3-Linux-x86_64.sh -b -p ~/miniconda3
```

```bash
~/miniconda3/bin/conda create -n yolo_final python=3.15 -y
```

### 4.4 패키지

**PyTorch 를 먼저, CUDA 인덱스에서.** 그다음 Ultralytics 가 torch 를 바꾸지 않는지 `--dry-run` 으로 먼저 본다(PyPI 의 torch 로 바뀌면
GPU 를 못 쓴다):

```bash
~/miniconda3/envs/yolo_final/bin/python -m pip install torch==2.15.0+cu134 torchvision==0.29.2+cu134 --index-url https://download.pytorch.org/whl/cu134
```

```bash
~/miniconda3/envs/yolo_final/bin/python -m pip install --dry-run ultralytics==8.4.228 pillow==13.0.0
```

출력에 `torch` 를 다시 받는다는 줄이 없으면 `--dry-run` 을 빼고 다시 돌린다. **Ultralytics 는 Windows `.venv` 와 같은 판으로 둔다**
(판이 다르면 같은 예측의 mAP 를 다르게 센다 — 올릴 때는 CLAUDE.md 함정 8).

**시스템 패키지 셋이 있어야 한다** — `opencv-python` 이 import 때 찾는 `libgl1`·`libglib2.0-0`(없으면 `import cv2` 가
`libGL.so.1`·`libgthread` 를 못 찾는다고 멈춘다), 데이터셋을 WSL 홈으로 옮기는 `wsl/sync_dataset.sh` 가 쓰는 `rsync`. 이 PC 의
Ubuntu 26.04 에는 셋 다 이미 있었다(2026-12-09 확인 — glib 은 `libglib2.0-0t64` 라는 이름으로). 갓 깐 Ubuntu 에 없으면:

```bash
sudo apt update && sudo apt install -y libgl1 libglib2.0-0 rsync
```

### 4.5 확인

```bash
~/miniconda3/envs/yolo_final/bin/python -c "import torch, ultralytics; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0), ultralytics.__version__)"
```

기대: `2.15.0+cu134 True NVIDIA GeForce RTX 5060 Ti 8.4.228`. `False` 면 6절.

### 4.6 사전학습 가중치

저장소의 `weights\` 에 `yolo26m.pt` 등과 **출발 가중치 `start_y26m_10cls_1124.pt`**(`config.yaml` 의 `model.base`)가 있어야 한다(3절에서
옮겼다). `yolo26m.pt` 같은 공식 이름은 없으면 Ultralytics 가 학습 시작 때 인터넷에서 받지만, 출발 가중치는 받을 곳이 없어 세트를 만들기 전에
`출발 가중치 파일이 없습니다` 로 멈춘다.

### 4.7 VRAM 에 어디까지 들어가는지

16GB 에서 잰 것은 **yolo26m · 1280 은 batch 5 가 최대**까지다(docs/experiments.md '16GB 에서 1280' — 화면이 붙은 GPU 는 그만큼 덜 들어간다).
l·x 는 재지 않았다. 재려면 학습으로 한 번 데이터셋이 WSL 에 복사된 뒤에:

```bash
~/miniconda3/envs/yolo_final/bin/python /mnt/c/local_auto_labeling/wsl/probe_vram.py --models l x --imgsz 960 1280 --batches 2 4 8
```

결과는 `runs/vram_probe/results.jsonl`. VRAM 을 넘으면 OOM 없이 공유 메모리로 넘어가 느려지니(함정 9) ms/step 이 튀는 설정은 빼고 고른다.

## 5. 학습 돌리기

```powershell
.venv\Scripts\python.exe labeler.py review
```

`http://127.0.0.1:7860` 에서 `모델 → WSL 학습`. 버튼이 DB 로 데이터셋을 만들고 → WSL 로 복사하고 → 학습하고 → 끝까지 가면 `models/best.pt`
를 바꾼다(직전 것은 `best.prev.pt` — 중단한 학습은 바꾸지 않는다). 사용법은 README '학습 — 버튼 세 개'.
- **지킬 가중치는 먼저 `models\best_<이름>.pt` 로 복사해 둔다** — `best.pt`·`best.prev.pt` 는 학습이 끝날 때마다 밀려난다.
- **학습 중에는 GPU 를 쓰는 앱(게임·영상·브라우저 하드웨어 가속)을 닫는다.** epoch 소요시간이 갑자기 몇 배로 늘면 VRAM 이 넘친 것이다.
- **멈추기:** 작업 창의 `[중단]`. 서버를 껐다면 탐색기에서 `\\wsl.localhost\Ubuntu\home\<리눅스사용자>\new_env\yolo\runs_wsl\` 에 **`STOP`**
  이라는 빈 파일을 만든다(서버를 꺼도 WSL 학습은 계속 돈다). 다음 배치에서 멈추고 `resume.pt` 를 남긴다 — 이어하기는 `모델 → WSL 이어하기`.
- 결과 그래프·`results.csv` 는 같은 폴더의 `visible\` 아래.

## 6. 문제가 생기면

| 증상 | 원인·조치 |
|---|---|
| Windows `torch.cuda.is_available()` 가 False, 버전에 `+cu…` 없음 | CPU 빌드가 깔렸다 — README 3단계의 PyTorch 설치 명령을 다시 |
| WSL 에서 `torch.cuda.is_available()` 가 False | Windows 드라이버를 최신으로 → `wsl --update` → `wsl --shutdown` 후 다시. **WSL 안에 NVIDIA 드라이버를 깔지 않는다** |
| `wsl --install` 이 가상화 오류 | BIOS 의 가상화를 켠다(1절) |
| `scan` 이 '파일 없음이 절반 넘는다' 며 멈춤 / 이미지가 전부 안 열림 | DB 의 경로가 안 맞는다 — scan·prune·정리 금지, README 5단계부터 |
| 검수 UI 의 DB 가 비었다(0장) | 데이터를 옮기기 전에 `labeler.py` 를 돌려 빈 DB 가 만들어졌다 — 빈 DB 를 따로 치우고 3절 ① 의 DB 를 넣는다 |
| WSL 학습이 `Killed`·메모리 부족 | `.wslconfig` 의 `memory` 를 올리거나 `config.yaml` 의 `wsl.cache` 를 `disk` 로. `wsl --shutdown` 뒤 다시 |
| epoch 시간이 갑자기 몇 배로 늘었다 | VRAM 이 넘쳐 공유 메모리로 갔다(함정 9). GPU 쓰는 앱을 닫고 `nvidia-smi` 로 사용량을 본다 — 거의 차 있으면 batch 를 줄여 이어한다 |
| 다른 기기 브라우저에서 400 `Invalid host header` | bind 한 주소가 아닌 주소로 열었다 — 7절 |
| 다른 기기 브라우저에서 403 `다른 출처에서 온 요청` | 검수 UI 밖의 페이지에서 보낸 요청이다. 주소창에서 직접 연 UI 로만 조작한다 |

## 7. 다른 기기에서 검수하기 (원격) — 이 PC 에서 설정한 기록은 없다

쓰려면 두 기기에 Tailscale 을 깔아 같은 계정으로 로그인하고, 이 PC 의 `tailscale ip -4` 주소(`<TS-IP>`)로 서버를 연다:

```powershell
.venv\Scripts\python.exe labeler.py review --host <TS-IP>
```

다른 기기의 브라우저에서 `http://<TS-IP>:7860`.
- **그 주소 그대로 쓴다** — 이름(MagicDNS)이나 다른 주소로 열면 400 이다(서버는 Host 가 루프백이거나 bind 한 주소일 때만 받는다 —
  `server.py` 의 `_RequestGuard`).
- **`--host 0.0.0.0` 은 쓰지 않는다** — Host 검사가 꺼지고 공유기 안의 모든 기기에 열린다. **검수 UI 에는 로그인이 없다.** 공유기에서
  7860 을 포트포워딩하지 않는다.
- 검수 서버 창을 닫으면 UI 가 죽는다(WSL 에서 도는 학습은 계속 돈다 — 멈추려면 STOP 파일).
