"""웹 UI에서 띄우는 백그라운드 작업(자동 라벨링 / 학습) 관리.

학습·추론은 오래 걸리므로 별도 스레드에서 돌리고, 그 스레드의 표준 출력만
골라내어 UI 로그로 보여준다. 같은 시각에 도는 작업은 하나로 제한한다
(GPU 8GB에서 학습과 추론을 동시에 돌리면 OOM 나기 쉽다).

**대기열(2026-12-07 사용자 요청 — 작업 배치의 자동 라벨링을 여러 개 연달아 눌러 두면 차례로 돌게).** `submit` 으로 건 작업은
돌 수 없을 때(이 프로젝트에 작업이 돌거나 다른 프로젝트가 GPU 를 쓴다) 거절하지 않고 대기열 끝에 선다. 같은 `key`(배치 자동 라벨링은
'predict:<배치>')가 이미 돌거나 서 있으면 다시 넣지 않는다. 작업이 어떻게 끝나든(성공·실패·중단) 그 작업 스레드가 끝 처리에서 다음
항목을 꺼내 시작하고(`_drain_locked` — 끝난 작업의 상태를 적기 **전에** 같은 잠금 안에서: 화면이 '끝남' 을 보고 다시 받으면 이미 다음
작업이 돈다, 그리고 그 사이 들어온 요청이 대기열에 섰다가 아무도 꺼내지 않는 틈이 없다), GPU 를 놓았으면 다른 프로젝트의 대기열도
깨운다(`_managers`). 대기열은 메모리에만 있다 — 서버를 다시 켜면 사라지고(아무것도 쓰지 않은 요청이라 잃는 것이 없다), 다시 누르면
된다. `start` 는 그대로 '돌면 거절' 이다(학습·위쪽 메뉴의 전체 자동 라벨링 등) — 서 있는 항목은 그 작업들이 끝날 때까지 기다린다.
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import threading
import time
import traceback
import weakref
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

_MAX_LOG_LINES = 400

# [중단] 을 받는 작업 — 학습·이어 학습(Windows·WSL)만 `cancel_requested` 를 본다. 다른 작업(자동 라벨링·스캔 등)은 중단을 받아도 끝까지
# 돌아, 서버가 '받았다'(200) 하고 아무 일도 없었다(5차 전체 리뷰 P2-08) — 이제 409. 화면 `watchJob` 의 `stoppable` 과 같다
STOPPABLE = frozenset({"train", "resume", "train_wsl", "resume_wsl"})


def _id_base() -> int:
    """작업·대기열 번호의 시작 — 서버를 켠 때(ms). 전에는 늘 1부터라, 서버를 다시 켠 뒤 옛 탭이 지켜보던 번호(옛 서버의 3번 작업)가 새
    서버의 다른 작업(새 3번)을 가리켜 그 작업의 로그·끝 처리·[중단]·대기열 취소가 엉뚱한 작업에 갔다(5차 전체 리뷰 P2-09). 켤 때마다
    앞 서버가 쓴 번호보다 커진다(한 ms 에 작업 하나 넘게 만들지 않는 한). 화면의 Number 로도 정확하다(2^53 보다 훨씬 작다)."""
    return int(time.time() * 1000)

# GPU 는 하나뿐이라 **프로젝트가 달라도** 학습·추론이 겹치면 안 된다. 넘치면 에러 없이
# 조용히 느려지기만 한다(CLAUDE.md 함정 9). JobManager 는 프로젝트마다 따로 있으므로
# 이 잠금만 프로세스 전역이다 (탭으로 프로젝트를 나누면서 추가).
_GPU_KINDS = frozenset({"predict", "train", "resume", "train_wsl", "resume_wsl"})
KEEP_JOBS = 100     # 끝난 작업을 새것부터 이만큼만 기억한다 — 로그를 든 채 서버가 켜져 있는 내내 쌓였다(2026-12-18 2차 리뷰 P3-03)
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
        # 콘솔 없이 띄운 경우(pythonw·--noconsole 배포판 — sys.stdout 이 None) print(..., flush=True) 마다 죽지 않게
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

    # 대기열에서 같은 일을 가르는 이름(submit 의 key — 배치 자동 라벨링은 'predict:<배치>')과 그 배치. 대기열 밖 작업은 비어 있다
    key: str = ""
    work_batch: int | None = None
    # 대기열에서 꺼내 시작한 작업이면 그 대기 항목의 번호(QueuedJob.id) — 화면이 '서 있던 것이 시작해 이미 끝났다' 를 알아본다
    # (`JobManager.from_queue` — 상태를 3초마다 받는 사이 시작해 실패한 작업도 알린다, 2026-12-07 리뷰)
    queued_id: int | None = None

    def say(self, line: str) -> None:
        """작업 밖에서 로그에 알림 한 줄을 넣는다 — 진행 표시줄(같은 줄을 덮어쓰며 갱신되는 줄)이 이 줄을 덮어쓰지 않는다.

        전에는 [중단 요청] 줄을 그냥 붙여, 학습 진행 표시줄이 도는 중이면 바로 다음 갱신이 그 줄을 지웠다(중단을 눌렀는데 로그에 아무 흔적이 없었다)."""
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
            "work_batch": self.work_batch,
            "queued_id": self.queued_id,
        }

    def brief(self) -> dict:
        """로그를 뺀 요약 — `/api/state` 의 dequeued(대기열에서 시작한 최근 작업)."""
        return {"id": self.id, "kind": self.kind, "scope": self.scope, "status": self.status, "error": self.error,
                "work_batch": self.work_batch, "queued_id": self.queued_id, "finished_at": self.finished_at}


@dataclass
class QueuedJob:
    """대기열에 선 작업 — 아직 아무것도 하지 않았다(번호는 작업 번호와 따로 센다)."""
    id: int
    kind: str
    fn: Callable[[Job], dict] = field(repr=False, compare=False)
    scope: str = ""
    key: str = ""
    work_batch: int | None = None
    queued_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))

    def to_dict(self, position: int) -> dict:
        return {"id": self.id, "kind": self.kind, "scope": self.scope, "key": self.key, "work_batch": self.work_batch,
                "queued_at": self.queued_at, "position": position}


class JobBusy(RuntimeError):
    """JobManager.idle — 도는 작업이 있다. 인자는 그 작업의 종류(kind)."""


# 대기열을 가진 관리자 전부(프로젝트마다 하나) — GPU 를 놓은 작업이 다른 프로젝트의 대기열을 깨운다. 약한 참조라 테스트가 만든
# 관리자가 쌓이지 않는다
_managers: "weakref.WeakSet[JobManager]" = weakref.WeakSet()
_managers_lock = threading.Lock()


def _wake_all(but: "JobManager | None" = None) -> None:
    """GPU 를 놓았다 — 다른 프로젝트의 대기열 머리를 시작해 본다. 부르는 쪽은 어떤 관리자 잠금도 쥐지 않는다(잠금 순서가 엇갈리지 않게)."""
    with _managers_lock:
        managers = [m for m in _managers if m is not but]
    for m in managers:
        m.drain()


class JobManager:
    def __init__(self, label: str = "이 프로젝트") -> None:
        # 첫 작업이 아니라 지금 설치한다. 서버의 다른 경로(예: /api/resume-point)가
        # 먼저 ultralytics 를 import 하면, 그 LOGGER 가 '설치 전' 스트림을 붙잡아
        # 콘솔에만 출력이 남고 웹 로그에는 안 들어간다.
        _install_tees()
        self.label = label                      # GPU 를 누가 쓰는지 알릴 때 쓰는 이름
        self._jobs: dict[int, Job] = {}
        self._next_id = _id_base()              # 서버를 켤 때마다 다른 번호에서(_id_base)
        self._current: Job | None = None
        self._lock = threading.Lock()
        self._queue: list[QueuedJob] = []       # 대기열 — 머리부터 꺼낸다(모듈 머리말)
        self._next_qid = _id_base()
        with _managers_lock:
            _managers.add(self)

    @property
    def busy(self) -> bool:
        return self._current is not None and self._current.status == "running"

    @contextlib.contextmanager
    def idle(self):
        """도는 작업이 없을 때만 들어가고, 그 안에 있는 동안 새 작업을 시작하지 못하게 한다(start 가 기다린다). 도는 작업이 있으면
        RuntimeError(그 작업). 시작 모델 바꾸기처럼 작업이 읽는 설정을 바꾸는 일에 쓴다 — 전에는 `busy` 를 잠금 없이 보고 바꿔, 그
        사이 시작한 자동 라벨링이 옛 가중치와 새 class_map 을 섞어 읽을 수 있었다."""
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
        if job is None or job.status != "running" or job.kind not in STOPPABLE:
            return False
        job.cancel_requested = True
        job.say("[중단 요청] 진행 중인 단계를 마치는 대로 종료합니다...")
        return True

    def start(self, kind: str, fn: Callable[[Job], dict], scope: str = "") -> Job:
        """지금 시작한다 — 돌 수 없으면 RuntimeError(대기열에 세우지 않는다. 세우려면 `submit`)."""
        with self._lock:
            if self.busy:
                raise RuntimeError(
                    f"이미 '{self._current.kind}' 작업이 실행 중입니다. 끝난 뒤 다시 시도하세요."
                )
            if kind in _GPU_KINDS:
                _claim_gpu(self.label, kind)     # 다른 프로젝트가 GPU 를 쓰면 여기서 막힌다
            job = self._new_job(kind, scope)
            self._launch(job, fn)
        return job

    # ------------------------------------------------------------------ 대기열

    def submit(self, kind: str, fn: Callable[[Job], dict], scope: str = "", key: str = "",
               work_batch: int | None = None) -> tuple[str, Job | QueuedJob]:
        """돌 수 있으면 지금 시작하고, 아니면 대기열 끝에 세운다. 돌려주는 것은 (어떻게 됐나, 작업이나 대기 항목):
        'started'(시작함) · 'queued'(세움) · 'running'(같은 key 의 작업이 이미 돈다 — 아무것도 안 함) · 'waiting'(같은 key 가 이미 서
        있다 — 아무것도 안 함). 대기열에 앞 항목이 있으면 지금 돌 수 있어도 그 뒤에 선다(먼저 누른 것이 먼저)."""
        with self._lock:
            if key:
                cur = self._current
                if cur is not None and cur.status == "running" and cur.key == key:
                    return "running", cur
                for q in self._queue:
                    if q.key == key:
                        return "waiting", q
            if not self.busy and not self._queue:
                try:
                    if kind in _GPU_KINDS:
                        _claim_gpu(self.label, kind)
                except RuntimeError:
                    pass                        # 다른 프로젝트가 GPU 를 쓴다 — 그 작업이 끝날 때 깨운다(_wake_all)
                else:
                    job = self._new_job(kind, scope, key, work_batch)
                    self._launch(job, fn)
                    return "started", job
            item = QueuedJob(id=self._next_qid, kind=kind, fn=fn, scope=scope, key=key, work_batch=work_batch)
            self._next_qid += 1
            self._queue.append(item)
            return "queued", item

    def queue(self) -> list[dict]:
        """대기열 — 머리부터, position 은 1부터."""
        with self._lock:
            return [q.to_dict(i) for i, q in enumerate(self._queue, 1)]

    def from_queue(self, limit: int = 10) -> list[dict]:
        """대기열에서 꺼내 시작한 최근 작업(새것부터 limit 개)의 요약(`Job.brief`). 화면은 '지금 작업' 하나만 받으므로, 서 있던 것이
        시작해 상태를 다시 받기 전에 끝났거나(빨리 실패) 그 뒤 다음 항목이 이어 시작했으면 그 결과를 몰랐다 — 화면이 본 대기 항목
        번호(queued_id)로 이것을 찾아 알린다(app.js noteDequeued)."""
        with self._lock:
            out = []
            for jid in sorted(self._jobs, reverse=True):
                job = self._jobs[jid]
                if job.queued_id is not None:
                    out.append(job.brief())
                    if len(out) >= limit:
                        break
            return out

    def started_from(self, qid: int) -> Job | None:
        """대기 항목 qid 에서 시작한 작업(끝났어도). 없으면(아직 서 있거나 빠졌다) None."""
        with self._lock:
            return next((j for j in self._jobs.values() if j.queued_id == qid), None)

    def unqueue(self, qid: int) -> QueuedJob | None:
        """대기 항목을 뺀다(시작하기 전에만). 없으면(이미 시작했거나 없는 번호) None."""
        with self._lock:
            for i, q in enumerate(self._queue):
                if q.id == qid:
                    return self._queue.pop(i)
        return None

    def drain(self) -> None:
        """대기열 머리를 시작해 본다(돌 수 없으면 그대로 둔다)."""
        with self._lock:
            self._drain_locked()

    def _drain_locked(self, after: Job | None = None) -> None:
        """self._lock 을 쥐고 부른다. after = 지금 끝나는 중인 작업(상태를 아직 안 적었다 — 도는 것으로 치지 않는다)."""
        while self._queue:
            cur = self._current
            if cur is not None and cur is not after and cur.status == "running":
                return
            item = self._queue[0]
            if item.kind in _GPU_KINDS:
                try:
                    _claim_gpu(self.label, item.kind)
                except RuntimeError:
                    return                      # 다른 프로젝트가 GPU 를 쓴다 — 그 작업이 끝날 때 다시 깨운다
            self._queue.pop(0)
            job = self._new_job(item.kind, item.scope, item.key, item.work_batch)
            job.queued_id = item.id
            job.log.append(f"[대기열] {item.queued_at} 에 건 작업 — 앞 작업이 끝나 시작합니다")
            try:
                self._launch(job, item.fn)
            except BaseException:               # noqa: BLE001 — 스레드를 못 띄웠다(_launch 가 error 로 적고 GPU 를 내줬다) → 다음 항목
                continue
            return

    def _new_job(self, kind: str, scope: str = "", key: str = "", work_batch: int | None = None) -> Job:
        """self._lock 을 쥐고 부른다 — 작업을 만들어 '지금 작업' 으로 둔다."""
        job = Job(id=self._next_id, kind=kind, scope=scope, key=key, work_batch=work_batch)
        self._jobs[job.id] = job
        self._next_id += 1
        self._current = job
        self._forget_old()
        return job

    def _forget_old(self) -> None:
        """self._lock 을 쥐고 부른다 — 끝난 작업은 새것부터 `KEEP_JOBS` 개만 남긴다. 도는 작업·지금 작업은 세지 않고 남긴다. 잊은 작업은
        `get` 이 None(서버 404)이고 `started_from`·`from_queue` 에서 빠진다 — 화면이 보는 것은 지금 작업과 최근 것뿐이다."""
        extra = len(self._jobs) - KEEP_JOBS
        for jid in sorted(self._jobs):
            if extra <= 0:
                break
            job = self._jobs[jid]
            if job is self._current or job.status == "running":
                continue
            del self._jobs[jid]
            extra -= 1

    def _launch(self, job: Job, fn: Callable[[Job], dict]) -> None:
        """작업 스레드를 띄운다(self._lock 을 쥔 채 불러도 된다 — 스레드의 끝 처리는 그 잠금을 기다린다). GPU 작업이면 부르는 쪽이
        GPU 를 이미 잡았다."""
        kind = job.kind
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
            # 상태(status)는 **맨 끝에** 바꾼다 — 결과·오류·로그·GPU 해제가 다 끝난 뒤라야 '끝났다' 를 본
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
                # 다음 대기 항목을 꺼내 시작한 **뒤에** 상태를 적는다 — 같은 잠금 안이라, 그 사이 들어온 요청은 (아직 도는 것으로 보고)
                # 대기열에 서서 여기서 꺼내지거나, 상태를 적은 뒤에 와서 곧바로 시작한다. 꺼내기가 실패해도 상태는 적는다
                with self._lock:
                    try:
                        self._drain_locked(after=job)
                    finally:
                        job.status = status
                if kind in _GPU_KINDS:
                    _wake_all(but=self)          # GPU 를 놓았다 — 다른 프로젝트에 서 있는 것

        try:
            threading.Thread(target=runner, name=f"job-{job.id}-{kind}", daemon=True).start()
        except BaseException as exc:
            # 스레드를 못 띄웠다 — 작업을 끝난 것으로 두고 GPU 를 내준다(안 그러면 busy 가 영영 남는다)
            job.error = f"작업을 시작하지 못했습니다: {type(exc).__name__}: {exc}"
            if kind in _GPU_KINDS:
                _release_gpu()
            job.status = "error"
            raise
