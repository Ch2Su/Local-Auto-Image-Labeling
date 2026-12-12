# 반드시 알아야 할 함정 — 전문

루트 `CLAUDE.md` 에서 글자 그대로 옮겨 온 절이다(2026-12-06 — 늘 실리는 파일을 줄이려고. 루트에는 늘 지킬 것만 요약해 두었다).
**규칙을 고치면 이 파일을 고치고, 루트의 요약은 뜻이 바뀔 때만 함께 고친다.** 글 속의 '위·아래 …' 는 루트 CLAUDE.md 의 절이다.
**함정 번호(1–13)는 루트와 같다. 그 함정에 닿는 코드(학습·캐시·DB·tidy·WSL)를 고치기 전에 그 번호를 읽을 것.**

## 반드시 알아야 할 함정

실제로 겪고 원인까지 확인한 것들이다. 모두 **에러 없이 조용히 성능만 깎거나 데이터를 잃는** 종류라 재발하기 쉽다.

1. **`dfl` 을 0으로 두지 말 것.** `train.overrides.dfl` 은 DFL 전용이 아니라 **박스 거리 손실 게인**이다 — yolo11(reg_max=16)은 DFL 에,
   yolo26(reg_max=1)은 ltrb 거리 L1 에 곱한다(근거: `ultralytics/cfg/default.yaml` 의 dfl 주석, `utils/loss.py` 의 `loss[2] *= hyp.dfl`).
   0이면 좌표 정밀도만 조용히 깎인다(합성 A/B: mAP50 은 같고 mAP50-95 가 0.953 대신 0.902). `trainer.check_box_distance_gain()` 이 경고한다.
2. **Windows 에서 `cache: ram` 금지.** spawn 이라 워커마다 RAM 캐시를 피클하다 `OSError: [Errno 22] … _ImageCache` 로 죽는다(뒤따르는
   `_workers_status` 는 잡음). 지금 `cache: disk`. Linux(WSL·pod)에서는 ram 이 맞다. `trainer.check_ram_cache()` 가 경고한다.
3. **하드링크 금지(`hardlink_images: false`).** Ultralytics 는 깨진 JPEG 을 그 자리에 다시 저장해서, 하드링크면 **원본이 덮인다**. 지금은
   복사가 기본이다.
4. **Roboflow YOLO 내보내기는 박스를 자른다**(가려져 조각난 객체는 큰 조각만 남는다 — COCO 와 IoU 0.70 미만이 6%). 데이터는 반드시
   **COCO 나 Pascal VOC** 로 받을 것. Ultralytics 는 한 파일에 5열·7열 이상 행이 섞이면 이미지째 버린다 — `yolo_io._row_to_box()` 가 행
   단위로 살린다.
5. **`labeling.db` 를 함부로 지우지 말 것.** 검수 대기·건너뜀·휴지통 라벨은 DB 에만 있다(`.txt` 는 train·tidy·export 때 승인분만 쓰인다).
   재생성해야 하면 **먼저 사용자에게 물을 것.**
6. **코드 파일은 Write / Edit 도구로 고칠 것** — bash heredoc + 패치 스크립트가 `\n`·`\r` 을 실제 제어문자로 넣어 여러 번 깨졌다(CR 이
   섞이면 진단도 어렵다). 특히 문자열 리터럴이 있는 곳.
7. **Windows 에서 Ultralytics `train()`/`val()` 을 부르는 스크립트는 `if __name__ == "__main__":` 가드 안에 둘 것** — 없으면 spawn 워커가
   스크립트를 다시 import 해 죽거나 CPU 0% 로 조용히 멈춘다. 일회용 분석이면 `workers=0` 이 간단하다.
8. **학습이 끝나면 — 정지 파일·중단 버튼으로 멈춰도 — `last.pt` 로는 이어 학습할 수 없다.** 어느 쪽이든 `final_eval()` 의 `strip_optimizer()`
   가 `last.pt`·`best.pt` 를 덮는다(epoch -1, 크기 약 1/3). 그래서 `trainer.attach_callbacks()` 가 중단이 확정된 epoch 의 `last.pt` 를
   `resume.pt` 로 복사해 두고, 이어하기는 그것으로 한다. 강제 종료(kill·정전)는 오히려 `last.pt` 가 온전하다.
   - 복사할 수 있는 자리는 `on_fit_epoch_end`(`save_model()` 직후·`final_eval()` 전) 하나뿐이고, Ultralytics 는 patience 조기 종료에도
     `trainer.stop` 을 세운다 — **Ultralytics 를 올리면 이 두 가지를 소스로 다시 볼 것**(requirements.txt 주석 · pyproject.toml 의 위쪽
     `<=8.4.228` — 8.4.228 은 2026-12-06 에 Windows `.venv`·WSL 둘 다 올렸다). 이 로직은 `trainer.py` 와 `train_wsl.py`(Windows 코드를 import 하지 않는다)에 따로 있어, 고칠 때는 둘 다 고친다.
   - **정상 중단은 정지 파일로** — `runs/STOP`(WSL 은 `~/new_env/yolo/runs_wsl/STOP`)을 만들면 다음 배치 경계에서 멈추고 resume.pt 를
     남긴다(그 epoch 의 나머지는 건너뛴다). 웹 UI 중단 버튼도 같다. **Ctrl+C 는 가로채지 않는다**(즉시 종료 — 워커가 먼저 죽기 때문이다.
     epoch 하나만 잃는다).
   - 스냅샷은 **사람이 멈춘 때만** 남기고, 끝난 학습(조기 종료·완주, strip 된 `last.pt`)은 이어하기 대상에서 뺀다. 이어하기는 **이 설정의
     데이터셋으로 돈 학습만** 고른다(`trainer.uses_dataset`).
   - **사람이 멈춘 학습은 운영 가중치를 바꾸지 않는다(사용자 결정).** 끝까지 간 학습(조기 종료 포함)만 올리고 이전 것을 `best.prev.pt` 로
     남긴다. 멈춘 학습은 로그 끝에 그 학습의 best.pt 경로를 찍는다 — 쓰려면 손으로 복사한다. 규칙은 `trainer.promote_if_finished` 한
     곳이고, 예외 둘(운영 가중치가 없을 때·마지막 epoch 에서 멈춘 때)은 그 머리말에 있다(`tests/test_promote.py`). **val 을 train 에서
     빌린 학습도 같다**(2026-12-13 사용자 결정 — 운영 가중치가 있으면 올리지 않는다. Windows·WSL 의 새 학습·이어 학습 모두, 이어 학습은
     학습을 시작할 때의 기록을 따른다 — `tests/test_resume_dataset.py`).
   - **이어 학습은 학습을 시작할 때의 세트 기록(학습 폴더의 `dataset_fingerprint.json`)과 지금 세트를 견준다** — 클래스 이름·순서·개수가
     다르면 막고, 그림·라벨만 다르면 경고한다(`trainer.check_resume_record`, 2026-12-13 사용자 결정). WSL 은 기록을 사본 옆에
     남겨(`wsl/dataset_fingerprint.py --save`) `train_wsl.py` 가 학습이 시작될 때 학습 폴더로 옮기고, 이어 학습은 **WSL 사본을 다시 잰다**.
   - 끝난 학습의 `epochN.pt` 는 지워도 되지만(`best.pt`·`last.pt`·그래프·`results.csv` 만 남긴다) **지우기 전에 물을 것.** WSL 안에서
     지워도 WSL 의 `ext4.vhdx`(이 PC 의 위치는 `CLAUDE.local.md`)는 저절로 줄지 않는다.
9. **Windows 는 VRAM 이 모자라도 OOM 을 내지 않고 공유 메모리로 넘겨 조용히 느려진다**(배치당 1.3초 → 45초, 사람이 PC 를 쓸 때만). 판별은
   **`results.csv` 의 epoch 소요시간**으로 한다 — GPU 사용률·전력·공유 메모리 카운터·VRAM 총합은 못 쓴다. 원인은 프로세스별 전용 VRAM 을
   어댑터(LUID)로 쪼개 본다(학습 프로세스와 같은 LUID 에 뭐가 있나):

   ```powershell
   (Get-Counter "\GPU Process Memory(*)\Dedicated Usage").CounterSamples |
     Where-Object {$_.CookedValue -gt 30MB} | ForEach-Object {
       if($_.InstanceName -match 'pid_(\d+)_luid_(0x\w+_0x\w+)'){
         "{0,-16} {1} {2} MB" -f (Get-Process -Id $Matches[1] -EA SilentlyContinue).ProcessName,
           $Matches[2], [math]::Round($_.CookedValue/1MB) } }
   ```

   예전 범인은 dGPU 에서 돈 Chrome 창을 합성하던 `dwm`(2.3GB)이었다 — `설정 → 시스템 → 디스플레이 → 그래픽` 에서 chrome.exe 를
   '절전'(iGPU)으로 지정해 고쳤다(옛 노트북 — 내장 그래픽이 없는 PC 에서는 이 길이 없다. 앱을 다시 켜야 먹는다. M365 Copilot 등도 VRAM 을
   잡는다). 대처는 GPU 쓰는 앱을 닫거나 `labeler.py resume --batch <N>` 으로 `train.batch` 보다 작게(`nbs=64` 누적이 유효 배치를 맞춘다). 빠른 확인: `nvidia-smi
   --query-gpu=memory.used --format=csv,noheader` 가 카드 총량에 가까우면(8GB 카드면 7.5GB 이상) 뭔가 올라온 것이다. WSL 도 똑같다.
10. **`run.bat` 에 한글을 넣지 말 것**(주석까지 ASCII) — `chcp 65001` 에서 cmd 가 줄 중간부터 조각을 명령으로 실행한다. 안내 문구는
    `cli.cmd_review()` 에서 낸다.
11. **`images.id` 는 AUTOINCREMENT 여야 한다** — 아니면 마지막 행을 지운 id 가 새 이미지에 붙고, 브라우저는 캐시한 옛 사진을 그 자리에
    보여준다. 세 겹을 하나도 되돌리지 말 것: `store.py` 의 `AUTOINCREMENT` · `server.py` 의 `Cache-Control: no-cache` · `app.js` 의
    `?v=<updated_at>`.
12. **검수 UI 로 추가한 클래스는 DB 의 classes 표에만 있다** — 예전 scan 이 그 이름을 지웠다(이름이 없으면 그 이미지는 저장(400)도 학습도
    안 된다). `store.set_classes` 는 목록보다 뒤의 클래스를 지우지 않고(`drop_extra=True` 일 때만), `discover_classes`·`_ingest_coco` 는
    합친 목록을 쓰고, `POST /api/classes` 가 `classes.txt` 에 전체 목록을 남긴다.
13. **정리(tidy)가 같은 이름 파일을 덮어썼다**(사진 2장을 잃었다 — 6639·6641 은 지금 다른 사진과 그 라벨이고, 변경 이력에 원래 라벨이
    남아 원래 사진을 찾으면 되살릴 수 있다). 이제 `tidy._free_name` 이 이미지·라벨 이름이 **둘 다** 빌 때까지 번호를 붙이고, 옮길 대상이
    있으면 멈추고, DB 갱신이 실패하면 파일을 되돌린다. **코드를 고친 뒤에는 검수 서버를 다시 켜야 반영된다.**
