"""웹 UI에서 띄우는 백그라운드 작업(자동 라벨링 / 학습) 관리.

학습·추론은 오래 걸리므로 별도 스레드에서 돌리고, 그 스레드의 표준 출력만
골라내어 UI 로그로 보여준다. 같은 시각에 도는 작업은 하나로 제한한다
(GPU 8GB에서 학습과 추론을 동시에 돌리면 OOM 나기 쉽다).
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

_MAX_LOG_LINES = 400

# GPU 는 하나뿐이라 **프로젝트가 달라도** 학습·추론이 겹치면 안 된다. 넘치면 에러 없이
# 조용히 느려지기만 한다(CLAUDE.md 함정 9). JobManager 는 프로젝트마다 따로 있으므로
# 이 잠금만 프로세스 전역이다 (2026-09-21, 탭으로 프로젝트를 나누면서 추가).
_GPU_KINDS = frozenset({"predict", "train", "resume", "train_wsl", "resume_wsl"})
_gpu_lock = threading.Lock()
_gpu_owner: tuple[str, str] | None = None          # (프로젝트 이름, 작업 종류)


def _claim_gpu(label: str, kind: str) -> None:
    """GPU 를 쓰는 작업을 등록한다. 이미 다른 작업이 쓰고 있으면 RuntimeError."""
    global _gpu_owner
    with _gpu_lock:
        if _gpu_owner is not None:
            owner_label, owner_kind = _gpu_owner
            raise RuntimeError(
                f"'{owner_label}' 프로젝트에서 '{owner_kind}' 작업이 GPU 를 쓰는 중입니다. "
                "끝난 뒤 다시 시도하세요."
            )
        _gpu_owner = (label, kind)


def _release_gpu() -> None:
    global _gpu_owner
    with _gpu_lock:
        _gpu_owner = None


def gpu_busy() -> bool:
    """어느 프로젝트에서든 GPU 작업(학습·자동 라벨링)이 도는 중인가.

    검수 UI 의 '예측 비교' 는 이때 CPU 로 돈다 — 한 장쯤은 CPU 로도 된다.
    """
    return _gpu_owner is not None

# 한 줄 + 그 줄을 끝낸 개행문자. '\r' 로만 끝났으면 진행 표시줄의 중간 상태다.
_LINE = re.compile(r"([^\r\n]*)([\r\n]+)")
# ANSI escape (색·커서 이동·줄 지우기). 웹 로그에는 '[K' 같은 찌꺼기로 보인다.
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class _ThreadTee:
    """작업 스레드의 출력을 작업 로그와 원래 스트림 **양쪽**으로 보낸다.

    양쪽에 보내는 이유: ultralytics 의 LOGGER 는 import 시점의 sys.stdout 을 핸들러에
    붙잡아 두는 반면, TQDM 은 호출할 때마다 sys.stdout 을 다시 본다. 그래서 한쪽으로만
    보내면 import 시점에 따라 콘솔과 웹 로그에 서로 다른 절반씩만 나온다
    (헤더는 콘솔에, epoch 진행줄은 웹에). 양쪽에 모두 흘려보내면 그 순서에 상관없이
    두 곳이 같은 내용을 본다.
    """

    def __init__(self, original):
        self._original = original
        self._sinks: dict[int, Callable[[str], None]] = {}
        self._lock = threading.Lock()

    def register(self, thread_id: int, sink: Callable[[str], None]) -> None:
        with self._lock:
            self._sinks[thread_id] = sink

    def unregister(self, thread_id: int) -> None:
        with self._lock:
            self._sinks.pop(thread_id, None)

    def write(self, text: str) -> int:
        sink = self._sinks.get(threading.get_ident())
        if sink is not None:
            sink(text)
        # 콘솔이 닫혀 있어도(창을 닫은 경우 등) 작업이 죽지는 않게 한다.
        try:
            return self._original.write(text)
        except Exception:
            return len(text)

    def flush(self) -> None:
        # 콘솔 없이 띄운 경우(pythonw·--noconsole 배포판 — sys.stdout 이 None) print(..., flush=True) 마다 죽지 않게 (Gemini 리뷰)
        try:
            self._original.flush()
        except Exception:
            pass

    def isatty(self) -> bool:
        return False

    def __getattr__(self, item):
        return getattr(self._original, item)


_tee_out: _ThreadTee | None = None
_tee_err: _ThreadTee | None = None


def _install_tees() -> tuple[_ThreadTee, _ThreadTee]:
    global _tee_out, _tee_err
    if _tee_out is None:
        _tee_out = _ThreadTee(sys.stdout)
        _tee_err = _ThreadTee(sys.stderr)
        sys.stdout = _tee_out  # type: ignore[assignment]
        sys.stderr = _tee_err  # type: ignore[assignment]
    return _tee_out, _tee_err  # type: ignore[return-value]


@dataclass
class Job:
    id: int
    kind: str
    # 무엇을 대상으로 도는가 — 화면의 작업 칸 제목에 붙는다(자동 라벨링의 '전체 미라벨'·'작업 3의 미라벨', 2026-11-29 GPT-6.2 Astra
    # 제안 1번: 위쪽 메뉴는 프로젝트 전체, 작업 배치 카드는 그 배치만인데 제목은 둘 다 '자동 라벨링' 이라 다른 보기로 가면 몰랐다)
    scope: str = ""
    status: str = "running"  # running | done | error
    started_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))
    finished_at: str | None = None
    progress: str = ""
    log: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    cancel_requested: bool = False
    # 로그 줄을 넣고 덮는 일(작업 스레드의 sink ↔ 요청 스레드의 cancel)을 한 번에 하나씩 — 아래 `say`
    log_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)
    keep_last: bool = False     # 마지막 줄을 진행 표시줄이 덮지 못하게 한다(사람에게 알리는 줄)
    # 학습의 남은 시간 어림(eta.EpochClock 이 낸 dict — 화면은 `text` 를 보인다). 학습이 아니거나 아직 epoch 이 안 끝났으면 None
    eta: dict | None = None
    # 출력 한 줄을 먼저 받아 보고 참을 돌려주면 그 줄을 로그에 넣지 않는다 — WSL 학습이 `EPOCH_DONE=k/N` 표식을 걷어 내는 데 쓴다
    on_line: Callable[[str], bool] | None = field(default=None, repr=False, compare=False)

    def say(self, line: str) -> None:
        """작업 밖에서 로그에 알림 한 줄을 넣는다 — 진행 표시줄(같은 줄을 덮어쓰며 갱신되는 줄)이 이 줄을 덮어쓰지 않는다.

        전에는 [중단 요청] 줄을 그냥 붙여, 학습 진행 표시줄이 도는 중이면 바로 다음 갱신이 그 줄을 지웠다(2026-11-27,
        Gemini 리뷰 묶음 7 — 중단을 눌렀는데 로그에 아무 흔적이 없었다)."""
        with self.log_lock:
            self.log.append(line)
            self.keep_last = True

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "scope": self.scope,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "log": self.log[-80:],
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
            "eta": self.eta,
        }


class JobBusy(RuntimeError):
    """JobManager.idle — 도는 작업이 있다. 인자는 그 작업의 종류(kind)."""


class JobManager:
    def __init__(self, label: str = "이 프로젝트") -> None:
        # 첫 작업이 아니라 지금 설치한다. 서버의 다른 경로(예: /api/resume-point)가
        # 먼저 ultralytics 를 import 하면, 그 LOGGER 가 '설치 전' 스트림을 붙잡아
        # 콘솔에만 출력이 남고 웹 로그에는 안 들어간다.
        _install_tees()
        self.label = label                      # GPU 를 누가 쓰는지 알릴 때 쓰는 이름
        self._jobs: dict[int, Job] = {}
        self._next_id = 1
        self._current: Job | None = None
        self._lock = threading.Lock()

    @property
    def busy(self) -> bool:
        return self._current is not None and self._current.status == "running"

    @contextlib.contextmanager
    def idle(self):
        """도는 작업이 없을 때만 들어가고, 그 안에 있는 동안 새 작업을 시작하지 못하게 한다(start 가 기다린다). 도는 작업이 있으면
        RuntimeError(그 작업). 시작 모델 바꾸기처럼 작업이 읽는 설정을 바꾸는 일에 쓴다 — 전에는 `busy` 를 잠금 없이 보고 바꿔, 그
        사이 시작한 자동 라벨링이 옛 가중치와 새 class_map 을 섞어 읽을 수 있었다(2026-11-29, Gemini 리뷰 #11)."""
        with self._lock:
            if self.busy:
                raise JobBusy(self._current.kind if self._current is not None else "다른")
            yield

    def current(self) -> Job | None:
        return self._current

    def get(self, job_id: int) -> Job | None:
        return self._jobs.get(job_id)

    def cancel(self, job_id: int) -> bool:
        """중단을 요청한다. 실제 중단은 작업이 이 플래그를 확인하는 시점에 일어난다.

        스레드를 강제로 죽이지 않는다. 학습은 배치 경계에서 빠져나와 최종 검증과
        가중치 저장까지 마치고 정상 종료된다.
        """
        job = self._jobs.get(job_id)
        if job is None or job.status != "running":
            return False
        job.cancel_requested = True
        job.say("[중단 요청] 진행 중인 단계를 마치는 대로 종료합니다...")
        return True

    def start(self, kind: str, fn: Callable[[Job], dict], scope: str = "") -> Job:
        with self._lock:
            if self.busy:
                raise RuntimeError(
                    f"이미 '{self._current.kind}' 작업이 실행 중입니다. 끝난 뒤 다시 시도하세요."
                )
            if kind in _GPU_KINDS:
                _claim_gpu(self.label, kind)     # 다른 프로젝트가 GPU 를 쓰면 여기서 막힌다
            job = Job(id=self._next_id, kind=kind, scope=scope)
            self._jobs[job.id] = job
            self._next_id += 1
            self._current = job

        out_tee, err_tee = _install_tees()
        buf = io.StringIO()

        # 직전에 쌓은 줄이 '\r' 로 끝난 진행 표시줄이면, 다음 줄이 그 자리를 덮어쓴다.
        transient = False

        def sink(text: str) -> None:
            """작업 스레드의 출력을 로그 줄로 쌓는다.

            tqdm 진행 표시줄은 '\\r' 로 같은 줄을 계속 덮어쓰며 갱신한다. 그걸 매번
            새 줄로 쌓으면 epoch 하나에 수십 줄이 생겨, 로그 상한(400줄)을 진행
            표시줄이 다 차지해 정작 필요한 메시지가 밀려난다. 화면에서도 같은 자리를
            맴도는 것처럼 보여 학습이 멈춘 것으로 오해하게 된다.

            그래서 '\\r' 로 끝난 조각은 '갱신'으로 보고 마지막 줄을 교체하고,
            '\\n' 으로 끝난 조각만 새 줄로 쌓는다. ('\\r\\n' 은 진짜 줄바꿈이다.)
            """
            nonlocal transient
            buf.write(text)
            value = buf.getvalue()
            idx = max(value.rfind("\n"), value.rfind("\r"))
            if idx < 0:
                return
            chunk, rest = value[: idx + 1], value[idx + 1 :]
            buf.seek(0)
            buf.truncate(0)
            buf.write(rest)

            for m in _LINE.finditer(chunk):
                line = _ANSI.sub("", m.group(1)).rstrip()
                if not line:
                    continue
                if job.on_line is not None:
                    try:
                        eaten = job.on_line(line)
                    except Exception:           # noqa: BLE001 — 보조 기능이 작업 로그를 막지 않게
                        eaten = False
                    if eaten:
                        transient = "\n" not in m.group(2)
                        continue
                with job.log_lock:
                    if transient and job.log and not job.keep_last:
                        job.log[-1] = line
                    else:               # 알림 줄(job.say) 뒤의 진행 표시줄은 새 줄에서 이어 간다
                        job.log.append(line)
                    job.keep_last = False
                    del job.log[:-_MAX_LOG_LINES]
                transient = "\n" not in m.group(2)
                job.progress = line[:200]

        def runner() -> None:
            tid = threading.get_ident()
            out_tee.register(tid, sink)
            err_tee.register(tid, sink)
            # 상태(status)는 **맨 끝에** 바꾼다 (2026-11-29, Gemini 리뷰) — 결과·오류·로그·GPU 해제가 다 끝난 뒤라야 '끝났다' 를 본
            # 쪽(화면·다음 작업)이 그것들을 본다. 전에는 done 을 먼저 적어 곧바로 건 다음 GPU 작업이 409 로 막히거나, error 를 먼저
            # 적어 오류 글이 비어 보였다. SystemExit 같은 BaseException 도 잡는다 — 놓치면 상태가 running 으로 남아 busy 가 영영 풀리지
            # 않았다(도구 코드가 SystemExit 로 멈추는 일이 있다).
            status, result, error, tb = "error", None, None, None
            try:
                result = fn(job)
                status = "done"
            except BaseException as exc:            # noqa: BLE001 — 위 이유
                error = f"{type(exc).__name__}: {exc}"
                tb = traceback.format_exc().splitlines()[-15:]
            finally:
                out_tee.unregister(tid)
                err_tee.unregister(tid)
                job.finished_at = datetime.now().strftime("%H:%M:%S")
                if kind in _GPU_KINDS:
                    _release_gpu()
                job.result = result
                if error is not None:
                    job.error = error
                    with job.log_lock:
                        job.log.extend(tb or [])
                job.status = status

        try:
            threading.Thread(target=runner, name=f"job-{job.id}-{kind}", daemon=True).start()
        except BaseException as exc:
            # 스레드를 못 띄웠다 — 작업을 끝난 것으로 두고 GPU 를 내준다(안 그러면 busy 가 영영 남는다)
            job.error = f"작업을 시작하지 못했습니다: {type(exc).__name__}: {exc}"
            if kind in _GPU_KINDS:
                _release_gpu()
            job.status = "error"
            raise
        return job
