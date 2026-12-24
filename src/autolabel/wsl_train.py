"""웹 UI 'WSL 학습' 버튼의 뒷단. WSL 에서 학습을 돌리고 결과를 가져온다.

흐름

1. DB 로 데이터셋 폴더(config 의 data.dataset)를 만든다 (Windows, `trainer.build_dataset` 그대로)
2. WSL 홈으로 복사한다 (`wsl/sync_dataset.sh` — 이미지·라벨·test 의 `ignore/` 그림만, `.npy`·DB 는 안 간다. 우리 사본으로 알아볼
   수 없는 폴더면 `wsl/sync_guard.py` 가 멈춘다). 복사한 사본을 WSL 안에서 재어(`wsl/dataset_fingerprint.py --save` —
   `wsl_dataset_record`) 사본 옆에 기록을 남기고, **방금 만든 세트와 다르면** 내용까지 견주며 한 번 더 복사한 뒤 그래도 다르면 학습하지
   않는다(`_copy_to_wsl`, 2026-12-18). `train_wsl.py` 가 학습 폴더가 정해질 때 그 기록을 옮겨 두어, 이어 학습이 **지금 사본을 다시 재어** 견준다(클래스가 다르면 막고 그림·라벨만 다르면 경고 —
   `trainer.check_resume_record`, 2026-12-13)
3. `wsl` 로 `wsl/train_wsl.py` 를 띄우고 출력을 작업 로그로 중계한다
4. 끝까지 가면 best.pt 를 운영 가중치로 올린다 (`trainer.promote_if_finished` — 이전 것은
   `best.prev.pt`. 중단한 학습·val 을 train 에서 빌린 학습은 운영 가중치가 있으면 올리지 않는다, 2026-11-16·12-13. Windows 학습 버튼과
   같은 규칙이다)

왜 WSL 인가 (2026-09-12 실측, yolo26s / 640 / batch 20 / train 4,792장, 양쪽 모두
Ultralytics 8.4.142·같은 인자): epoch 258초 → 62초 (중앙값). 288 epoch 을 5.0시간에
끝냈다(Windows 로는 약 20시간). Linux 라 `cache: ram` 을 쓸 수
있고(Windows 는 spawn 이라 불가, CLAUDE.md 함정 2) 워커가 fork 로 뜨기 때문이다.

**중단.** 웹 UI 의 [중단] 은 `job.cancel_requested` 만 세운다. 여기서 그걸 보고 WSL
쪽 STOP 파일을 만들면, train_wsl.py 가 다음 배치에서 멈추고 resume.pt 를 남긴다.
학습 전 단계(데이터셋 빌드·복사)에서 누르면 그냥 거기서 그만둔다. 막 띄운 train_wsl.py 는 시작할 때 STOP 을
지우므로, 중단을 요청한 뒤에는 프로세스가 끝날 때까지 STOP 이 없으면 다시 만든다 (`train` 의 keep_stop).

**서버를 죽이면 WSL 학습은 계속 돈다.** 별개 프로세스라서다. 그때는 STOP 파일을
직접 만들어 멈출 것 (`\\\\wsl.localhost\\Ubuntu\\...\\runs_wsl\\STOP`).

**Windows 의 선택 기능이다 (포터블 앱 2단계 — docs/portable/m01-survey.md).** 서버는 이 모듈을 WSL 요청이 올 때만
불러 오고(`server._wsl`), `supported()` 가 '여기서 쓸 수 있는 기능인가'(Windows 인가·WSL 스크립트가 있는가)를 서브프로세스 없이
먼저 본다 — 아니면 화면은 WSL 버튼을 감추고, 작업 요청은 GPU 를 잡기 전에 400 으로 막는다. `check()` 는 그 위에서 wsl.exe·WSL 의
파이썬까지 본다. WSL 스크립트(`wsl/`)는 소스 저장소의 것을 쓴다(`paths.APP` — 배포판에 넣게 되면 번들 리소스 자리).
**`wsl/train_wsl.py` 의 인자·정지 파일·`RESULT_DIR` 줄은 DetectView 도 부르니 바꾸지 말 것**(CLAUDE.md 머리).
"""

from __future__ import annotations

import codecs
import csv
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import WSL_DEFAULT_DATASET, WSL_DEFAULT_NAME, Config
from .eta import EpochClock, parse_mark
from .paths import APP
from .store import Store
from .trainer import (
    ResumePoint, _run_record, build_dataset, check_resume_record, dataset_lock, dataset_record, promote_if_finished,
    resume_point_in,
    train_args, uses_dataset,
)

# WSL 스크립트 자리 — 개발 모드는 저장소의 wsl/, 배포판은 번들 리소스의 wsl/(넣게 되면 — 아직 정하지 않았다)
SCRIPTS = (APP.source_dir / "wsl") if APP.source_dir is not None else (APP.resource_dir / "wsl")
SCRIPT_TRAIN = SCRIPTS / "train_wsl.py"
SCRIPT_SYNC = SCRIPTS / "sync_dataset.sh"
SCRIPT_GUARD = SCRIPTS / "sync_guard.py"                     # SCRIPT_SYNC 가 복사하기 전에 부른다 — 우리 사본이 아닌 폴더면 멈춘다
SCRIPT_FINGERPRINT = SCRIPTS / "dataset_fingerprint.py"     # WSL 사본을 WSL 안에서 잰다(trainer.dataset_record 와 같은 값)
WSL_EXE = shutil.which("wsl") or r"C:\Windows\System32\wsl.exe"

# wsl.exe 가 직접 내는 메시지(배포판 없음 등)는 기본이 UTF-16 이라 그대로 읽으면 깨진다.
_ENV = {**os.environ, "WSL_UTF8": "1"}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def to_linux(p: Path) -> str:
    """Windows 경로를 WSL 이 보는 경로로. `E:\\a\\b` -> `/mnt/e/a/b`."""
    p = Path(p).resolve()
    drive = p.drive
    if drive.startswith(r"\\?" + "\\"):     # 긴 경로 머리(역슬래시 둘·물음표·역슬래시)를 뗀다
        drive = drive[4:]
    if len(drive) != 2 or drive[1] != ":":
        # 네트워크(UNC) 경로 등 드라이브 글자가 없는 자리 — /mnt/<드라이브> 로 바꿀 수 없다(전에는 IndexError)
        raise ValueError(f"WSL 에서 /mnt/<드라이브> 로 볼 수 없는 경로입니다(드라이브 글자가 있는 로컬 경로만): {p}")
    return f"/mnt/{drive[0].lower()}{p.as_posix().split(':', 1)[1]}"


# --------------------------------------------------------------------- 설정

_home_cache: dict[str, str] = {}


def _wsl_home(distro: str) -> str:
    if distro not in _home_cache:
        r = subprocess.run([WSL_EXE, "-d", distro, "--exec", "sh", "-c", "echo $HOME"],
                           capture_output=True, timeout=60, env=_ENV,
                           creationflags=_NO_WINDOW)
        home = r.stdout.decode("utf-8", "replace").strip()
        if r.returncode != 0 or not home.startswith("/"):
            raise RuntimeError(f"WSL({distro}) 의 홈 경로를 알 수 없습니다: "
                               f"{r.stderr.decode('utf-8', 'replace').strip()}")
        _home_cache[distro] = home
    return _home_cache[distro]


DEFAULT_DATASET = WSL_DEFAULT_DATASET      # 설정에 wsl.dataset·wsl.name 이 없을 때 — 새 프로젝트는 늘 제 것을 적는다
DEFAULT_NAME = WSL_DEFAULT_NAME            # (값은 config.py — projects._taken 이 이 모듈을 불러 오지 않고 보게)


def _cache_mode(value) -> str:
    """설정의 `wsl.cache` 를 train_wsl.py 의 `--cache` 가 받는 글자(`ram`·`disk`·`false`)로. YAML 의 `false` 는 파이썬 False 라 글자로
    바꾸면 'False' 가 되어, 세트를 만들고 복사까지 마친 뒤 학습 스크립트가 인자 오류로 끝났다(2026-12-18 리뷰). `true` 는 Ultralytics 의
    뜻대로 ram. 모르는 값은 무엇이든 하기 전에 멈춘다."""
    text = "ram" if value is None else str(value).strip().lower()
    text = {"true": "ram", "off": "false", "no": "false", "none": "false"}.get(text, text)
    if text not in ("ram", "disk", "false"):
        raise RuntimeError(f"config 의 wsl.cache 는 ram·disk·false 가운데 하나여야 합니다: {value!r}")
    return text


@dataclass
class WslSettings:
    distro: str
    python: str        # 전부 WSL 안의 절대경로
    project: str
    dataset: str
    name: str
    workers: int
    cache: str

    @classmethod
    def from_cfg(cls, cfg: Config) -> "WslSettings":
        distro = str(cfg.get("wsl.distro", "Ubuntu"))

        def path(key: str, default: str) -> str:
            v = str(cfg.get(f"wsl.{key}", default))
            if v == "~" or v.startswith("~/"):
                v = _wsl_home(distro) + v[1:]
            # 절대경로만 — '~other' 는 /home/<나>other 로, 상대경로는 \wsl.localhost\<배포판><이름> 으로 깨졌다
            if not v.startswith("/"):
                raise RuntimeError(f"config 의 wsl.{key} 는 WSL 안의 절대경로(/…)나 ~/… 여야 합니다: {v!r}")
            return v.rstrip("/") or "/"

        return cls(
            distro=distro,
            python=path("python", "~/miniconda3/envs/yolo_final/bin/python"),
            project=path("project", "~/new_env/yolo/runs_wsl"),
            dataset=path("dataset", DEFAULT_DATASET),
            name=str(cfg.get("wsl.name", DEFAULT_NAME)),
            workers=int(cfg.get("wsl.workers", 8)),
            cache=_cache_mode(cfg.get("wsl.cache", "ram")),
        )

    def unc(self, linux_path: str) -> Path:
        """WSL 안의 경로를 Windows 에서 여는 경로로 (`\\\\wsl.localhost\\<배포판>\\...`)."""
        return Path(rf"\\wsl.localhost\{self.distro}" + linux_path.replace("/", "\\"))

    @property
    def stop_file(self) -> Path:
        return self.unc(f"{self.project}/STOP")

    def cmd(self, *args: str) -> list[str]:
        """WSL 안에서 args 를 **셸 없이** 실행하는 명령(`--exec`). `--` 는 남은 명령줄을 기본 셸(bash)에 글자로 넘겨, 경로·이름의
        `(`·`;`·`&` 에서 문법 오류가 나고 `$(...)`·백틱은 실행됐다(이 PC 의 WSL 로 확인: `--` 는
        `p(1).pt` 에서 syntax error, `--exec` 는 인자 그대로). 셸이 필요하면 args 를 `sh -c …` 로 줄 것."""
        return [WSL_EXE, "-d", self.distro, "--exec", *args]


# ------------------------------------------------------------ 사용 가능 여부

_check_cache: dict[str, tuple[float, tuple[bool, str]]] = {}
_CHECK_TTL = 60.0


def supported(platform: str | None = None) -> tuple[bool, str]:
    """이 PC 에서 WSL 학습이 **있을 수 있는** 기능인가 — Windows 이고 WSL 스크립트가 있는가. 서브프로세스를 띄우지 않는다.
    아니면 화면은 버튼을 감추고(`/api/wsl` 의 `supported`), 서버는 작업을 시작하기 전에 막는다(포터블 2단계)."""
    plat = sys.platform if platform is None else platform
    if not plat.startswith("win"):
        return False, "WSL 학습은 Windows 에서만 됩니다."
    # 학습 스크립트와 데이터셋 동기화 스크립트 둘 다 — 학습 작업은 동기화(SCRIPT_SYNC)부터 돈다(전에는 학습 스크립트만 봐서, 동기화 스크립트가 없는 배포판이 버튼을 보이다가 작업에서야 실패했다)
    # 사본을 재는 스크립트도 — 새 학습·이어 학습 모두 부른다(2026-12-13)
    for script in (SCRIPT_TRAIN, SCRIPT_SYNC, SCRIPT_GUARD, SCRIPT_FINGERPRINT):
        if not script.is_file():
            return False, f"WSL 학습 스크립트가 없습니다: {script}"
    return True, ""


def check(cfg: Config) -> tuple[bool, str]:
    """WSL 학습을 쓸 수 있는가. 서브프로세스를 띄우므로 60초 동안 결과를 재사용한다."""
    ok, why = supported()
    if not ok:
        return False, why
    if not bool(cfg.get("wsl.enabled", True)):
        return False, "config.yaml 의 wsl.enabled 가 꺼져 있습니다."
    key = str(cfg.path)
    hit = _check_cache.get(key)
    if hit and time.time() - hit[0] < _CHECK_TTL:
        return hit[1]
    result = _check_uncached(cfg)
    _check_cache[key] = (time.time(), result)
    return result


def _check_uncached(cfg: Config) -> tuple[bool, str]:
    if not Path(WSL_EXE).exists():
        return False, "wsl.exe 를 찾을 수 없습니다."
    try:
        s = WslSettings.from_cfg(cfg)
        r = subprocess.run(s.cmd("test", "-x", s.python), capture_output=True,
                           timeout=60, env=_ENV, creationflags=_NO_WINDOW)
    except Exception as exc:
        return False, f"WSL 을 확인하지 못했습니다: {exc}"
    if r.returncode != 0:
        return False, f"WSL 에서 파이썬을 찾을 수 없습니다: {s.python}"
    return True, ""


# ---------------------------------------------------------------- 이어하기

_resume_cache: dict[str, tuple[tuple, ResumePoint | None]] = {}
_WSL_RESUMABLE = ("resume.pt", "last.pt")      # train_wsl.py --resume 이 받는 체크포인트


def find_resume(cfg: Config) -> ResumePoint | None:
    """WSL 쪽에서 이어 학습할 체크포인트를 찾는다 (가장 최근 폴더부터).

    체크포인트를 여는 건 비싸다 — 60MB 파일을 `\\\\wsl.localhost` 로 읽는다. 웹 UI 는
    박스를 저장할 때마다 상태를 새로 고치므로, 파일의 (크기, 수정 시각) 이 그대로면
    직전 결과를 재사용한다.
    """
    s = WslSettings.from_cfg(cfg)
    proj = s.unc(s.project)
    try:
        dirs = sorted((d for d in proj.iterdir() if (d / "weights").is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return None

    sig = []
    for d in dirs:
        for n in ("resume.pt", "last.pt", "results.csv"):
            f = (d / "weights" / n) if n.endswith(".pt") else (d / n)
            try:
                st = f.stat()
                sig.append((str(f), st.st_size, st.st_mtime))
            except OSError:
                pass
    # runs_wsl/ 는 프로젝트가 여럿이면 같이 쓴다. 이 설정의 데이터셋으로
    # 돈 학습만 고른다 — 아니면 끝날 때 다른 프로젝트 결과가 이쪽 운영 가중치를 덮는다.
    want = f"{s.dataset}/data.yaml"
    key = f"{proj}|{want}"
    sig_t = tuple(sig)
    hit = _resume_cache.get(key)
    if hit and hit[0] == sig_t:
        return hit[1]

    point = None
    for d in dirs:
        p = resume_point_in(d)
        # train_wsl.py --resume 은 resume.pt·last.pt 만 쓴다(그 스크립트의 find_resume). resume_point_in 의 마지막
        # 폴백(epochN.pt)을 받으면 UI 가 'epoch20.pt 에서 이어하기' 를 띄우고 눌러 보면 종료 코드 1 로 끝났다.
        if p is not None and p.kind in _WSL_RESUMABLE and uses_dataset(p, want):
            point = p
            break
    _resume_cache[key] = (sig_t, point)
    return point


# --------------------------------------------------------------- 출력 중계

_RESULT = re.compile(r"^RESULT_DIR=(.+?)\s*$", re.M)
_STOPPED = re.compile(r"^STOPPED=(\d)\s*$", re.M)
_RECORD = re.compile(r"^DATASET_RECORD=(.+?)\s*$", re.M)
READ_TRIES, READ_WAIT_S = 5, 0.5     # 출력 읽기가 잇달아 이만큼 어긋나면 알린다(끝난 프로세스면 그만 읽는다) · 다시 읽기 전에 쉬는 시간 (_stream)


def wsl_dataset_record(s: WslSettings, save: bool = False) -> dict:
    """WSL 사본(`s.dataset`)을 WSL 안에서 잰다(`wsl/dataset_fingerprint.py`) — `trainer.dataset_record` 와 같은 꼴(지문·클래스·val 빌림).
    `save` 면 사본 옆에도 남긴다(새 학습 — `train_wsl.py` 가 학습이 시작될 때 학습 폴더로 옮긴다). 이어 학습은 저장해 둔 기록끼리가
    아니라 이것으로 **지금 사본**을 다시 잰다(2026-12-13 후속 리뷰 P2). 508장·747MB 에 WSL 에서 2초 안팎이었다."""
    cmd = s.cmd(s.python, to_linux(SCRIPT_FINGERPRINT), s.dataset, *(["--save"] if save else []))
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=1800, env=_ENV, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"WSL 사본({s.dataset})을 재지 못했습니다: {exc}") from exc
    out = r.stdout.decode("utf-8", "replace")
    found = _RECORD.findall(out)
    if r.returncode != 0 or not found:
        why = (r.stderr.decode("utf-8", "replace") or out).strip()[-500:]
        raise RuntimeError(f"WSL 사본({s.dataset})을 재지 못했습니다(종료 코드 {r.returncode}): {why}")
    return json.loads(found[-1])


def _stream(cmd: list[str], job, on_cancel=None, keep_cancel=None) -> tuple[int, str, bool]:
    """명령을 띄워 출력을 그대로 흘려보내고 (종료 코드, 끝부분 출력, 중단 여부) 를 돌려준다.

    이 함수는 작업 스레드에서 돈다. 여기서 sys.stdout 에 쓰면 jobs.py 의 tee 가
    작업 로그로 옮겨 준다 — 진행 표시줄의 '\\r' 갱신 처리도 거기서 한다.
    읽기는 별도 스레드로 해서, 출력이 뜸한 동안에도 중단 요청을 0.5초 안에 본다.
    keep_cancel 을 주면 중단을 요청한 뒤 출력이 끝날 때까지(= 프로세스가 끝날 때까지) 약 0.5초마다 부른다
    — 막 시작한 쪽이 요청(WSL 의 STOP 파일)을 지워 버릴 수 있어서 다시 세우는 데 쓴다.
    **읽기가 어긋나도 프로세스가 사는 동안은 계속 다시 읽는다** — 여기서 그만두면 파이프를 비우는 곳이 없어, 출력이 많은 학습은 print 에서
    막혀 정지 파일을 볼 차례도 오지 않았고 끝난 학습도 RESULT_DIR 을 못 읽어 실패로 적혔다(2026-12-24 전체 리뷰). 잇달아 어긋나면
    알린다. 파이프를 닫으면 학습이 죽으니 닫지 않는다. 어떻게 끝나든 끝 표시(None)는 넣는다 — 안 넣으면 아래 고리가 프로세스가 끝난
    뒤에도 영영 돌아 작업이 '진행 중' 으로 남는다(5차 전체 리뷰 P2-10).
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            env=_ENV, creationflags=_NO_WINDOW)
    q: queue.Queue = queue.Queue()

    def reader() -> None:
        bad = after = 0                        # 잇달아 어긋난 읽기 — 모두 / 프로세스가 끝난 뒤의 것
        try:
            while True:
                try:
                    chunk = proc.stdout.read1(8192)
                except Exception as exc:
                    bad += 1
                    if bad == READ_TRIES:
                        q.put(exc)             # 잠깐이 아니다 — 아래 고리가 알린다
                    if proc.poll() is not None:
                        after += 1
                        if after >= READ_TRIES:
                            break
                    time.sleep(READ_WAIT_S)
                    continue
                bad = after = 0
                if not chunk:
                    break
                q.put(chunk)
        finally:
            q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    # 한글이 청크 경계에서 잘려도 깨지지 않게 증분 디코더를 쓴다.
    dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
    tail = ""
    cancelled = False
    kept = 0.0

    def check_cancel() -> None:
        nonlocal cancelled, kept
        if job is not None and job.cancel_requested and not cancelled:
            cancelled = True
            kept = time.monotonic()
            if on_cancel is not None:
                on_cancel()
            else:
                proc.terminate()
        elif cancelled and keep_cancel is not None and time.monotonic() - kept >= 0.5:
            kept = time.monotonic()
            keep_cancel()

    while True:
        try:
            chunk = q.get(timeout=0.5)
        except queue.Empty:
            chunk = b""
        if chunk is None:
            break
        if isinstance(chunk, Exception):
            sys.stdout.write(f"\n[경고] WSL 출력을 읽지 못하고 있습니다({type(chunk).__name__}: {chunk}) — 프로세스가 도는 동안 계속 다시 "
                             "읽습니다. 출력이 밀리면 WSL 쪽이 멈춰 서서, 다시 읽힐 때까지 중단 요청도 듣지 못합니다.\n")
            sys.stdout.flush()
        elif chunk:
            text = dec.decode(chunk)
            sys.stdout.write(text)
            sys.stdout.flush()
            tail = (tail + text)[-20000:]
        check_cancel()
    rest = dec.decode(b"", final=True)
    if rest:
        sys.stdout.write(rest)
        tail = (tail + rest)[-20000:]
    return proc.wait(), tail, cancelled


# ---------------------------------------------------------------------- 학습

# train_args() 중 WSL 쪽이 따로 정하는 것. 나머지는 전부 --hyp 로 넘긴다.
#   data·project·name : WSL 안의 경로 (config 의 wsl: 설정)
#   workers·cache     : Linux 는 fork 라 워커가 싸고 cache: ram 을 쓸 수 있다 (wsl: 설정)
#   device            : WSL 은 GPU 0.   exist_ok·plots : train_wsl.py 가 고정한다
#   resume            : 이어하기는 train_wsl.py --resume 으로만(그 스크립트의 FIXED 와 같다 — 넘겨도 버린다)
_WSL_OWN = frozenset({"data", "project", "name", "workers", "cache", "device", "exist_ok", "plots", "resume"})
# 영숫자와 `_ . + - =` 만 쓰는 조각만 넘긴다. 처음 이유는 wsl.exe `--` 가 명령줄을 bash 로 넘겨 `$HOME` 이 풀리고 `a;b` 가 명령
# 두 개가 되던 것이었다(2026-09-11 확인). 2026-11-29 부터 셸 없이(`--exec`, WslSettings.cmd) 부르지만, 받는 쪽(train_wsl.py
# `--hyp KEY=VALUE`)이 값을 그대로 Ultralytics 인자로 넘기니 단순한 값만 받는 규칙은 그대로 둔다.
_SAFE_TOKEN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9_.+\-]*$")


def hyp_tokens(cfg: Config) -> list[str]:
    """Windows 학습 버튼의 인자(`trainer.train_args`)를 `KEY=VALUE` 조각으로 바꾼다.

    train_wsl.py 가 `--bare --hyp ...` 로 받는다. --bare 는 스크립트 자체 기본값(MuSGD
    고정 등)을 끄라는 뜻이라, 두 버튼이 **같은 인자**로 학습한다. config 에 적지 않은 키는
    양쪽 모두 Ultralytics 기본값이다(예: optimizer=auto).
    값은 JSON 으로 적는다(true·1e-05 …). 받는 쪽이 JSON 으로 읽고 안 되면 문자열로 둔다.
    """
    out = []
    for k, v in train_args(cfg, "-").items():
        if k in _WSL_OWN:
            continue
        tok = f"{k}={v if isinstance(v, str) else json.dumps(v)}"
        if not _SAFE_TOKEN.match(tok):
            raise RuntimeError(
                f"config 의 train.overrides.{k} = {v!r} 는 WSL 로 넘길 수 없습니다. "
                "숫자·true/false·영문 단어만 됩니다 (train_wsl.py 의 --hyp 가 단순한 KEY=VALUE 만 받는다)."
            )
        out.append(tok)
    return out


def train_cmd(cfg: Config, s: WslSettings) -> list[str]:
    """새 학습을 시작하는 train_wsl.py 명령 (WSL 안에서 돌 인자 목록)."""
    # 출발 가중치(`model.base`)는 Windows 쪽 weights/ 의 것을 /mnt/<드라이브> 경로로 넘긴다(to_linux). 이름만
    # 넘기면 WSL 의 Ultralytics 가 실행 폴더에서 찾다가 없으면 새로 받는다 — 받을 수 없는 이름이면 여기서(빌드·복사 전에) 멈춘다.
    cfg.check_base_weights()
    base = Path(cfg.base_weights)
    model_arg = to_linux(base) if base.exists() else base.name
    return [s.python, to_linux(SCRIPT_TRAIN),
            "--project", s.project, "--name", s.name,
            "--data", f"{s.dataset}/data.yaml",
            "--model", model_arg,
            "--workers", str(s.workers), "--cache", s.cache,
            # epochs·batch·증강·손실 게인 등은 Windows 학습 버튼과 같은 인자로
            "--bare", "--hyp", *hyp_tokens(cfg)]


def _read_metrics(run_dir: Path) -> dict:
    """results.csv 에서 best epoch 과 마지막 epoch 을 뽑는다.

    best 는 Ultralytics 가 best.pt 를 고르는 기준과 같아야 한다. 8.4.142 는 **mAP50-95
    하나**다(utils/metrics.py `Metric.fitness`, w = [0, 0, 0, 1]). 옛 버전의
    0.1×mAP50 + 0.9×mAP50-95 로 고르면 2026-09-12 학습에서 epoch 172 를 가리켰는데,
    best.pt 는 epoch 168 이었다.
    """
    f = run_dir / "results.csv"
    try:
        with open(f, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return {}
    if not rows:
        return {}

    def num(r: dict, k: str) -> float:
        try:
            return float(r.get(k) or "nan")
        except ValueError:
            return math.nan

    fit = [num(r, "metrics/mAP50-95(B)") for r in rows]
    # nan(값이 없는 epoch)은 가장 낮게 본다 — nan 과의 비교는 늘 거짓이라, 첫 행이 nan 이면 max 가
    # 그 행을 그대로 골랐다.
    b = max(range(len(rows)), key=lambda i: -math.inf if math.isnan(fit[i]) else fit[i])
    best, last = rows[b], rows[-1]
    return {
        "best_epoch": int(float(best["epoch"])),
        "metrics/mAP50(B)": num(best, "metrics/mAP50(B)"),
        "metrics/mAP50-95(B)": num(best, "metrics/mAP50-95(B)"),
        "metrics/precision(B)": num(best, "metrics/precision(B)"),
        "metrics/recall(B)": num(best, "metrics/recall(B)"),
        "last_epoch": int(float(last["epoch"])),
    }


def epoch_marks(job, clock: EpochClock | None = None) -> Callable[[str], bool]:
    """train_wsl.py 가 epoch 마다 찍는 `EPOCH_DONE=k/N` 줄을 받는 `job.on_line` (남은 시간, eta.py).

    표식 줄이면 그 줄이 온 시각으로 `job.eta` 를 갱신하고 참을 돌려준다(작업 로그에서 걷어 낸다 — epoch 마다 한 줄씩 쌓이면 로그가
    표식으로 찬다). 어림이 처음 나온 때와 10 epoch 마다는 로그에 사람이 읽는 한 줄을 남긴다(Windows 학습과 같은 줄).
    """
    clock = clock or EpochClock()

    def on_line(line: str) -> bool:
        mark = parse_mark(line)
        if mark is None:
            return False
        est = clock.tick(*mark)
        if est is not None:
            job.eta = est
            note = clock.announce(est)
            if note:
                job.say(note)
        return True

    return on_line


def _copy_to_wsl(cfg: Config, s: WslSettings, job) -> dict | None:
    """방금 만든 세트를 WSL 로 복사하고 사본의 기록(`wsl_dataset_record`)을 돌려준다. 중단했으면 None.

    사본을 다시 재어 만든 세트와 다르면 한 번 더 복사한다 — 이번에는 `--checksum` 으로(rsync 는 크기·수정 시각이 같으면 내용이 달라도
    건너뛴다). 그래도 다르면 **학습하지 않고 멈춘다** — 전에는 `[경고]` 만 찍고 그 사본으로 학습해, 빠진 그림·옛 라벨·다른 클래스로 배운
    가중치가 운영 가중치가 될 수 있었다(2026-12-18 리뷰)."""
    want = dataset_record(cfg.dataset)["fingerprint"]
    for check in ([], ["--checksum"]):
        rc, _, cancelled = _stream(
            s.cmd("bash", to_linux(SCRIPT_SYNC), to_linux(cfg.dataset), s.dataset, *check), job)
        if cancelled:
            return None
        if rc != 0:
            raise RuntimeError(f"WSL 로 복사하지 못했습니다 (종료 코드 {rc}). 위 로그를 확인하세요.")
        # 사본 옆에 남기는 기록 — train_wsl.py 가 학습 폴더가 정해질 때 옮겨 둔다(강제로 끊겨도 남는다)
        copy = wsl_dataset_record(s, save=True)
        if copy.get("fingerprint") == want:
            return copy
        if not check:
            print(f"[경고] WSL 사본({s.dataset})이 방금 만든 세트와 다릅니다 — 내용까지 견주며 한 번 더 복사합니다.", flush=True)
    raise RuntimeError(
        f"WSL 사본({s.dataset})이 방금 만든 세트({cfg.dataset})와 달라 학습하지 않습니다 — 두 번 복사해도 같아지지 않았습니다. WSL 의 남은 "
        "디스크와, 그 폴더를 다른 학습·프로그램이 쓰고 있는지 확인한 뒤 다시 시작하세요.")


def train(cfg: Config, store: Store, job, *, resume: bool = False) -> dict:
    """WSL 에서 학습한다. job 은 jobs.Job — 중단 요청을 보려고 받는다.

    세트 잠금(`trainer.dataset_lock`)은 만들기·복사부터 **WSL 학습이 끝날 때까지** 쥔다 — 이어 학습도 체크포인트를 고를 때부터(2026-12-19
    3차 리뷰 P2-04: 전에는 복사까지만 쥐어, 학습하는 동안 다른 프로세스(명령줄·둘째 서버)가 같은 세트를 다시 만들고 WSL 사본을 덮어
    도는 학습이 다른 그림을 읽었다). 잠금은 이 프로세스의 것이라 서버를 죽이면 풀리고 WSL 학습은 계속 돈다(그때는 STOP 파일 — 루트
    CLAUDE.md 'WSL 학습'). `train_wsl.py` 를 직접 부르는 길(DetectView)은 이 잠금을 모른다."""
    ok, why = check(cfg)
    if not ok:
        raise RuntimeError(why)
    s = WslSettings.from_cfg(cfg)
    with dataset_lock(cfg):
        return _train_locked(cfg, store, job, s, resume)


def _train_locked(cfg: Config, store: Store, job, s: WslSettings, resume: bool) -> dict:
    """`train` 의 본체 — 세트 잠금(dataset_lock)을 쥔 채로 부른다."""
    if resume:
        point = find_resume(cfg)
        if point is None:
            raise RuntimeError(
                f"WSL 쪽에 이어 학습할 체크포인트가 없습니다 ({s.project}).\n"
                "  정상 종료된 학습의 last.pt 는 옵티마이저가 지워져 이어갈 수 없습니다.")
        print(point.summary().replace(str(s.unc(s.project)), s.project), flush=True)
        # 학습 폴더의 기록(학습을 시작할 때 train_wsl.py 가 옮겨 둔 것)과 **지금 WSL 사본**을 다시 잰 값을 견준다 — 클래스가 다르면
        # 막고, 그림·라벨만 다르면 경고한다. val 을 빌려 시작한 학습은 이어서도 빌린 학습이다(2026-12-13 후속 리뷰 P2)
        print(f"\nWSL 사본({s.dataset})을 다시 재어 이 학습을 시작할 때의 기록과 견줍니다 ...", flush=True)
        now = wsl_dataset_record(s)
        borrowed = check_resume_record(_run_record(point.run_dir), now, ckpt=point.ckpt, run_dir=point.run_dir)
        names = now.get("names")
        args = [s.python, to_linux(SCRIPT_TRAIN), "--project", s.project,
                "--name", point.run_dir.name, "--resume", "--workers", str(s.workers)]
    else:
        args = train_cmd(cfg, s)     # 넘길 수 없는 값이면 빌드·복사 전에 멈춘다
        # 세트 잠금은 train 이 쥐었다 — 만들기·복사·학습 내내(다른 프로세스가 반쪽을 복사하거나 도는 학습의 사본을 덮지 않게)
        print(f"1/3 데이터셋 만드는 중 (DB -> {cfg.dataset}) ...", flush=True)
        report = build_dataset(cfg, store)
        print(report.summary(), flush=True)
        if job is not None and job.cancel_requested:
            return {"stopped_early": True, "note": "학습 시작 전에 중단했습니다.", "where": "wsl"}

        print(f"\n2/3 WSL 로 복사 중 ({s.dataset}) ...", flush=True)
        copy = _copy_to_wsl(cfg, s, job)
        if copy is None:
            return {"stopped_early": True, "note": "복사 중에 중단했습니다.", "where": "wsl"}
        borrowed = bool(report.val_borrowed or copy.get("val_borrowed"))
        names = copy.get("names")

    def request_stop() -> None:
        print(f"\n[중단] WSL 쪽에 {s.stop_file} 를 만듭니다. "
              "다음 배치에서 멈추고 검증·저장합니다.", flush=True)
        try:
            s.stop_file.parent.mkdir(parents=True, exist_ok=True)
            s.stop_file.write_text("stop", encoding="utf-8")
        except OSError as exc:
            # \\wsl.localhost 가 잠깐 안 보일 때 — 여기서 예외가 나가면 지켜보기가 끝나 GPU 자리를 내줬는데 WSL 학습은 계속 돌았다
            # — keep_stop 이 0.5초마다 다시 만든다
            print(f"[중단] STOP 파일을 아직 못 만들었습니다({exc}) — 곧 다시 시도합니다.", flush=True)

    def keep_stop() -> None:
        # train_wsl.py 는 시작할 때 STOP 을 '지난 학습의 잔재' 로 지운다 — 막 띄운 직후 [중단] 을 누르면 그 초기화가
        # 방금 만든 STOP 을 지워 중단이 씹혔다. 그 동작은 다른 곳(DetectView)도 기대고 있어 train_wsl.py
        # 는 그대로 두고, 여기서 프로세스가 끝날 때까지 없으면 다시 만든다.
        try:
            if not s.stop_file.exists():
                s.stop_file.write_text("stop", encoding="utf-8")
        except OSError:
            pass          # \\wsl.localhost 가 잠깐 안 보일 때 — 0.5초 뒤 다시 본다

    if job is not None and job.cancel_requested:    # 복사가 끝난 직후에 눌렀으면 띄우지 않는다
        return {"stopped_early": True, "note": "학습 시작 전에 중단했습니다.", "where": "wsl"}
    print(f"\n3/3 WSL 에서 학습 ({s.distro}) ...", flush=True)
    if job is not None:
        job.on_line = epoch_marks(job)
    try:
        rc, tail, cancelled = _stream(s.cmd(*args), job, on_cancel=request_stop, keep_cancel=keep_stop)
    finally:
        if job is not None:
            job.on_line = None
    if cancelled:
        # 끝날 무렵 다시 만든 STOP 이 남지 않게 — train_wsl.py 도 끝날 때 지운다('멈추는 데 쓴 STOP 은 지운다').
        try:
            s.stop_file.unlink(missing_ok=True)
        except OSError:
            pass

    m = _RESULT.findall(tail)
    if rc != 0 or not m:
        raise RuntimeError(f"WSL 학습이 실패했습니다 (종료 코드 {rc}). 위 로그를 확인하세요.")
    run_linux = m[-1]
    stopped = bool(int(_STOPPED.findall(tail)[-1])) if _STOPPED.findall(tail) else False
    run_dir = s.unc(run_linux)

    # 사람이 멈춘 학습·val 을 train 에서 빌린 학습은 운영 가중치가 있으면 올리지 않는다 (2026-11-16·2026-12-13 사용자 결정) — 규칙은
    # trainer.promote_if_finished 한 곳
    # 올리기 전에 best.pt 가 이 세트의 클래스를 배운 검출 모델인지 본다(model_problem — 5차 전체 리뷰 P1-02)
    promotion = promote_if_finished(run_dir / "weights" / "best.pt", cfg, stopped, borrowed=borrowed, names=names)
    snap = run_dir / "weights" / "resume.pt"
    _resume_cache.clear()        # 방금 체크포인트가 바뀌었다
    return {
        "where": "wsl",
        "run_dir": run_linux,
        "weights": str(cfg.weights),
        **promotion,
        "stopped_early": stopped,
        "resume_snapshot": f"{run_linux}/weights/resume.pt" if stopped and snap.exists() else None,
        "metrics": _read_metrics(run_dir),
    }
