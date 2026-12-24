"""영상 캡처 탭 (사용자 요청) — 영상에서 몇 초마다 한 장 뽑아, 사람이 고른 것만 `unlabeled/<카메라>/` 에 넣는다.

흐름 (검수 UI 상단 '영상 캡처' 보기, `web/capture.js`):
1. 브라우저에서 고른 영상을 그대로 올린다(POST 본문 = 파일) → `<DB 폴더>/capture/<세션>/video.<확장자>` 사본.
2. 몇 초마다 한 장 뽑아 같은 세션 폴더에 원본 해상도 JPEG(품질 95)과 썸네일을 쓴다 — 뽑는 동안 화면에 차례로 뜬다.
3. 화면에서 넣을 것·뺄 것을 고르고 카메라(cameras.yaml)와 촬영 시작 시각을 정해 '넣기' → 고른 프레임을
   `unlabeled/<카메라>/<날짜>/<카메라>_<YYYYMMDD_HHMMSS>_<밀리초>.jpg` 로 **옮기고**(다시 인코딩하지 않는다) 스캔한다.
   그다음은 보통 수집분과 같다(자동 라벨링 → 검수). 넣거나 닫으면 세션 폴더(영상 사본·안 고른 프레임)를 지운다.

왜 이렇게 했나:
- **영상은 서버(OpenCV)가 읽는다.** 브라우저는 고른 파일의 경로를 알려 주지 않고, 브라우저 안에서 풀면 브라우저가 아는
  코덱만 된다(AVI·일부 MKV·HEVC 는 안 될 수 있다). 그래서 사본을 한 번 만들고(E: 에 1TB 넘게 남아 있다, 11-10)
  `tools/extract_frames.py` 와 같은 방식 — 처음부터 차례로 grab, 시각은 `CAP_PROP_POS_MSEC`, 0·N·2N초 격자 — 으로 뽑는다.
  사본 이름은 ASCII 라, 한글 경로를 OpenCV 가 못 여는 문제도 없다. 1080p H.264 는 이 PC 의 CPU 로 초당 약 640프레임을
  푼다(VIRAT_S_000001, 11-10) — 1시간짜리 30fps 영상이면 약 3분.
- **이름·변화량 계산은 이 모듈 한 곳에 둔다**(`frame_name`·`parse_start`·`changed_pct` — extract_frames 도
  여기서 가져간다). 이름의 시각을 scan 이 `captured_at` 으로 읽는다(provenance.py). 시작 시각은 영상 이름에 있으면 그것,
  없으면 사람이 적는다. 파일 수정 시각 − 길이는 화면이 버튼으로 제안만 한다(OBS 녹화처럼 끝날 때 닫힌 파일에서만 맞고,
  복사한 파일이면 틀린다 — provenance.py 머리말).
- **시작 시각을 모르면 비워 두고 넣을 수 있다**(2026-11-10 사용자 요청 — 시각 정보가 없는 영상). 그때 이름은 시각 대신
  영상 지문과 영상 안 시각 `<카메라>_v<지문 8자>_t00h01m05s500.jpg`(`notime_name`, 폴더 `<카메라>/v<지문>/`)이고, scan 이
  여기서 시각을 읽지 못해 DB 촬영 시각은 '모름'(NULL)이다 — **나중에 이름으로 채울 수 없다**(extract_frames 는 여전히 시각을
  요구한다). 숫자 사이마다 글자를 넣은 것은 scan 의 시각 꼴(provenance `_COMPACT`·`_DASHED`)에 걸리지 않게 하려는 것이다.
  지문은 올릴 때 센 영상 내용의 sha1 이라, 같은 영상을 다시 넣으면 같은 이름이 되어 건너뛴다.
- **작업 큐(jobs.JobManager)를 쓰지 않는다.** 그 큐는 프로젝트에 작업 하나만 돌려서, 몇 시간 걸리는 학습 중에 캡처를 못
  하게 된다. 뽑기는 CPU 만 쓰는 따로 된 스레드이고, 프로젝트 안에서 한 번에 한 영상씩 뽑는다(나머지는 기다린다).
- **넣기의 스캔은 '폴더 스캔' 작업과 같은 잠금으로 겹치지 않게 한다**(서버가 `ingest` 로 넘긴다). 정리·휴지통 비우기가
  도는 동안은 넣지 않는다(파일을 옮기는 중이다 — 서버가 `blocker` 로 넘긴다).
- 같은 이름의 파일이 이미 있으면 덮지 않고 건너뛴다 — 같은 영상을 두 번 넣어도 그대로다(extract_frames 와 같다).
- 프레임마다 직전 프레임과 바뀐 픽셀 비율(extract_frames `--min-change` 와 같은 값)을 남기고, 앞의 프레임과 **픽셀까지
  같은** 프레임(멈춘 화면 — 웹 CCTV 에서 흔하다)은 처음부터 '빼기' 로 둔다. 넣어도 scan 의 중복 검사가 막는다.
- 서버를 다시 켜도 세션은 `session.json` 으로 이어진다(뽑던 것은 '멈춤', 올리다 끊긴 것은 `STALE_S` 넘게 손대지 않았으면 지운다 — `_load`).
  **같은 데이터 폴더로 서버를 하나 더 켜도 그 서버가 뽑거나 넣는 중인 세션은 건드리지 않는다** — 뽑기·넣기·닫기 동안 세션 폴더 옆
  `<세션>.lock` 을 잠그고(`Session.claim`), 잠긴 세션은 되살리지도 목록에 넣지도 않는다(그 서버가 끝내거나 꺼지면 다음 목록부터 보인다).
- **카메라를 고르지 않고 넣으면 이 영상용 카메라를 자동으로 등록한다**(2026-11-11 사용자 요청 — 출처를 모르는 영상). 키는
  다음 번호 `vid-NN`, 장소 '모름 — 영상 <이름>', note 에 영상 지문(`auto_note`). 같은 영상을 다시 넣으면 그 note 로 찾아 같은
  카메라에 넣는다(키를 바꿔도 따라간다). 카메라를 아예 비우지 않는 것은 분할이 카메라째라서다 — 출처 없이 넣으면 한 영상의
  프레임이 train 과 test 로 갈릴 수 있다. 장소·종류·키는 나중에 '고치기…' 로 바꾼다(키 바꾸기는 camera_rename.py).
"""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from .folder_lock import FolderBusy, hold
from .provenance import CameraExists, _from_name, add_camera, camera_fields, load_cameras, remove_cameras, tz_text

SID_RE = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{4}$")
_AUTO_KEY = re.compile(r"^vid-(\d+)$")      # 카메라를 고르지 않고 넣을 때 자동 등록하는 키 (화면 capAutoCamera 와 같다)
JPEG_QUALITY = 95            # extract_frames 의 기본값과 같다
THUMB_W = 384                # 썸네일 폭 (화면 칸은 140~380px)
THUMB_QUALITY = 80
MIN_EVERY, MAX_EVERY = 0.2, 3600.0
MAX_FRAMES = 5000            # 한 번에 뽑는 최대 장수 — 간격을 너무 좁게 잡은 실수로 디스크를 채우지 않게
MIN_FREE = 2 * 1024 ** 3     # 올린 뒤에도 이만큼은 남아야 받는다
_SAVE_EVERY_S = 2.0          # 뽑는 동안 session.json 을 남기는 간격
RUNNING = ("queued", "extracting")
STATES = ("uploading", "ready", "queued", "extracting", "done", "stopped", "error", "committing")
# 서버를 켤 때 읽지 못한·올리다 끊긴 세션 폴더는 이만큼 손대지 않았을 때만 지운다 — 같은 DB 폴더를 쓰는 다른 서버가 지금 올리거나
# 쓰는 세션일 수 있다(upload.STALE_S 와 같은 값 — 5차 전체 리뷰 P1-03·P2-03)
STALE_S = 6 * 3600
BROKEN_SUFFIX = ".broken"    # 꼴이 깨진 session.json 의 폴더를 옮겨 두는 이름 — SID_RE 에 안 맞아 다시 읽지도 지우지도 않는다
LOCK_SUFFIX = ".lock"        # 세션을 쓰는 동안 잠그는 파일(Session.claim) — 열린 파일이 든 폴더는 Windows 가 못 지워 폴더 옆에 둔다

_START_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f",
                  "%Y%m%d_%H%M%S")


# ───────────────────────────── 이름·시각·변화량 (extract_frames 와 함께 쓴다) ─────────────────────────────

def frame_name(camera: str, t: datetime) -> str:
    """`<카메라>_<YYYYMMDD_HHMMSS>_<밀리초>.jpg` — scan 이 이 시각을 `captured_at` 으로 읽는다(provenance._COMPACT)."""
    return f"{camera}_{t:%Y%m%d_%H%M%S}_{t.microsecond // 1000:03d}.jpg"


def notime_name(camera: str, tag: str, sec: float) -> str:
    """촬영 시각을 모를 때의 이름 `<카메라>_v<지문>_t00h01m05s500.jpg` — 영상 안 시각. 숫자 사이에 글자를 넣어 scan 이
    시각으로 읽지 못하게 한다(읽으면 엉뚱한 captured_at 이 들어간다). 이름순이 영상 순서다."""
    ms = int(max(0.0, sec) * 1000 + 0.5)      # 반올림(반은 올림) — 화면의 capNoTimeName(Math.round)과 같게
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{camera}_v{tag}_t{h:02d}h{m:02d}m{s:02d}s{ms:03d}.jpg"


def parse_start(text: str) -> datetime:
    """영상 첫 프레임의 현지 시각. 못 읽으면 ValueError."""
    s = str(text or "").strip()
    for fmt in _START_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"시작 시각 '{s}' 를 읽지 못했습니다 — 예: 2026-11-03 14:00:00")


def fmt_start(t: datetime) -> str:
    """parse_start 가 다시 읽는 꼴 (밀리초가 있으면 붙인다)."""
    return f"{t:%Y-%m-%d %H:%M:%S}" + (f".{t.microsecond // 1000:03d}" if t.microsecond else "")


def open_video(path, cv2=None):
    """영상을 연다 → (cap, 다른 길 이름 — 기본으로 읽었으면 "").

    기본(FFmpeg) 백엔드가 열기는 해도 **첫 프레임을 풀지 못하면** Windows 에서는 MSMF 로 다시 열어 본다. ITS CCTV 의
    mp4 가운데 색공간 표시가 `ycgco` 인 것(2026-12-10, 20개 중 1개)은 OpenCV 5.1.0 의 FFmpeg 가 grab 은 하고 retrieve 에서
    `sws_scale` 로 실패한다 — 길이·fps 는 제대로 나와서 열린 것처럼 보이고 프레임만 하나도 안 나온다. MSMF 는 같은
    파일을 끝까지 푼다. MSMF 도 첫 프레임을 못 풀거나 다른 OS 면 기본으로 연 것을 그대로 준다(동작은 전과 같다).
    첫 프레임을 읽어 본 뒤에는 처음부터 다시 열어서 돌려준다(되감기 `set` 은 백엔드마다 정확하지 않다).
    **`opencv-python-headless` 판은 MSMF 로 이 영상을 열지 못한다**(2026-12-10 다른 세션이 확인) — 잠금(`locks/`)은 일반판
    `opencv-python` 이다. headless 로 바꾸면 이 대체 길이 조용히 사라진다.
    Ultralytics 의 영상 읽기는 기본 백엔드만 쓰니, 다른 길이 나오면 그쪽(`model.track(source=…)`)으로는 프레임이 0개다."""
    import sys

    if cv2 is None:
        import cv2
    p = str(path)

    def first_ok(api=None) -> bool:
        cap = cv2.VideoCapture(p) if api is None else cv2.VideoCapture(p, api)
        try:
            return bool(cap.isOpened() and cap.read()[0])
        finally:
            cap.release()

    if sys.platform == "win32" and hasattr(cv2, "CAP_MSMF") and not first_ok() and first_ok(cv2.CAP_MSMF):
        return cv2.VideoCapture(p, cv2.CAP_MSMF), "MSMF"
    return cv2.VideoCapture(p), ""


def small_gray(frame):
    """비교용 축소 흑백 (가로 320px)."""
    import cv2

    h, w = frame.shape[:2]
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (320, max(1, round(h * 320 / w))), interpolation=cv2.INTER_AREA)


def changed_pct(a, b) -> float:
    """두 축소 흑백에서 밝기가 20 넘게 바뀐 픽셀 비율(%)."""
    import numpy as np

    return float((np.abs(a.astype(np.int16) - b.astype(np.int16)) > 20).mean() * 100)


# ───────────────────────────── 자동 카메라 (카메라를 고르지 않고 넣을 때) ─────────────────────────────

def auto_note(tag: str) -> str:
    """자동 등록 카메라의 note — 같은 영상(지문)을 다시 넣을 때 이것으로 찾는다."""
    return f"영상 캡처 자동 등록 — 영상 지문 {tag}"


def find_auto_camera(fields: dict[str, dict], tag: str) -> str | None:
    """이 영상(지문)을 전에 자동 등록한 카메라 — note 에 지문이 있는 키(provenance.camera_fields 의 값)."""
    needle = f"영상 지문 {tag}"
    hits = sorted(k for k, f in fields.items() if needle in (f.get("note") or ""))
    return hits[0] if hits else None


def camera_from_name(name: str, keys) -> str | None:
    """영상 이름이 `<등록된 카메라 키>_…` 로 시작하면 그 키 (ROAD PLUS 구간 영상처럼). 여럿이면 가장 긴 것.
    `tools/auto_capture.py` 도 영상을 올리기 전에 이것으로 본다(빼 둔 카메라인지)."""
    stem = Path(name).stem.lower()
    hits = [k for k in keys if stem.startswith(k + "_") or stem == k]
    return max(hits, key=len) if hits else None


def next_auto_key(taken) -> str:
    """vid-01, vid-02 … 의 다음 번호(가장 큰 번호 + 1, 쓰인 키는 건너뛴다). 대소문자는 가리지 않는다 —
    Windows·macOS 는 폴더 이름의 대소문자를 안 가려, 손으로 만든 `VID-03` 폴더가 있는데 `vid-03` 을 고르면 같은 폴더에 섞였다."""
    low = {str(k).lower() for k in taken}
    nums = [int(m.group(1)) for k in low if (m := _AUTO_KEY.match(k))]
    n = max(nums, default=0) + 1
    while f"vid-{n:02d}" in low:
        n += 1
    return f"vid-{n:02d}"


def taken_camera_keys(cfg, cams, fields, used) -> set[str]:
    """자동 카메라 번호가 피해야 할 키 — 등록(cams·fields)·DB 이미지가 쓰는 키(used)·카메라 폴더 이름. 등록에서 빠진 옛 키나
    등록 안 된 폴더와 번호가 겹치면 그 이미지가 새 카메라 것으로 읽힌다. 영상 캡처와 이미지 올리기(upload.py)가 함께 쓴다."""
    taken = set(cams) | set(fields) | set(used or ())
    for d in (cfg.unlabeled, cfg.labeled / "images", cfg.labeled / "labels"):
        if d.is_dir():
            taken |= {p.name for p in d.iterdir() if p.is_dir()}
    return taken


# ───────────────────────────── 세션 ─────────────────────────────

class CaptureError(Exception):
    """화면에 그대로 보여 줄 오류 — status 는 HTTP 상태 코드."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class RunChanged(CaptureError):
    """화면이 고른 프레임 목록(뽑기 번호 run)이 지금 것과 다르다 — 다른 탭이 다시 뽑았다. 409 에 지금 run 을 싣는다(화면이 다시 연다)."""

    def __init__(self, run: int):
        super().__init__(409, "그사이 다른 화면에서 다시 뽑아 프레임 목록이 바뀌었습니다 — 화면을 새로 받았으니 다시 고르세요.")
        self.run = run


def _last_touched(d: Path) -> float:
    """세션 폴더를 마지막으로 손댄 때 — 폴더와 그 바로 아래(session.json·영상 사본·frames·thumbs)의 수정 시각 가운데 가장 늦은 것.
    읽지 못하면 지금(지우지 않는다 — upload._last_touched 와 같은 뜻)."""
    try:
        times = [d.stat().st_mtime]
        times.extend(c.stat().st_mtime for c in d.iterdir())
        return max(times)
    except OSError:
        return time.time()


def _check_session(data) -> None:
    """session.json 의 꼴을 본다 — 다르면 ValueError. 전에는 JSON 이기만 하면 받아, 목록(`summary`)의 `f["k"]` 가 TypeError 로 캡처 탭
    전체를 500 으로 만들었다(5차 전체 리뷰 P3-01)."""
    def bad(what: str):
        raise ValueError(f"session.json 의 {what} 이(가) 잘못됐습니다")

    if not isinstance(data, dict):
        bad("맨 위")
    if not isinstance(data.get("video", {}), dict):
        bad("video")
    if data.get("state", "uploading") not in STATES:
        bad("state")
    run = data.get("run", 0)
    if isinstance(run, bool) or not isinstance(run, int):
        bad("run")
    pos = data.get("pos", 0.0)
    if isinstance(pos, bool) or not isinstance(pos, (int, float)):
        bad("pos")
    if not isinstance(data.get("settings"), (dict, type(None))):
        bad("settings")
    for k in ("created", "error", "note", "camera", "start", "start_guess", "start_mtime"):
        if not isinstance(data.get(k), (str, type(None))):
            bad(k)
    frames = data.get("frames", [])
    if not isinstance(frames, list):
        bad("frames")
    for f in frames:
        if (not isinstance(f, dict) or isinstance(f.get("i"), bool) or not isinstance(f.get("i"), int)
                or not isinstance(f.get("k"), bool)):
            bad("frames 의 항목")


class Session:
    """불러온 영상 하나. 상태: uploading → ready → (queued → extracting → done | stopped | error) …

    frames 의 항목은 {i: 번호, t: 영상 안 시각(초), c: 직전 프레임과 바뀐 픽셀 %, s: 픽셀까지 같은 앞 프레임 번호, k: 넣기}.
    """

    def __init__(self, root: Path, sid: str):
        self.sid = sid
        self.dir = root / sid
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.deleted = False
        self.created = datetime.now().isoformat(timespec="seconds")
        self.video: dict = {}
        self.state = "uploading"
        self.error: str | None = None
        self.note: str | None = None
        self.settings: dict | None = None
        self.frames: list[dict] = []
        self.run = 0
        self.pos = 0.0
        self.camera: str | None = None
        self.start: str | None = None
        self.start_guess: str | None = None
        self.start_mtime: str | None = None
        self._saved_at = 0.0
        self._claims = 0                 # 이 서버가 이 세션을 쓰는 중인 수(claim) — 0 이 아닌 동안 세션 잠금을 쥔다
        self._held = None

    # --- 쓰는 중이라는 표시 (같은 데이터 폴더를 쓰는 다른 서버에게) ---
    @property
    def lock_path(self) -> Path:
        return self.dir.with_name(self.sid + LOCK_SUFFIX)

    def claim(self) -> None:
        """이 서버가 이 세션을 쓰는 중(뽑기·넣기·닫기)이라고 `<세션>.lock` 을 잠근다(folder_lock — 서버가 죽으면 저절로 풀린다). 다른 서버가
        쥐었으면 409 이고 아무것도 안 바꾼다. 이 서버 안에서는 겹쳐 쥔다(뽑는 중에 닫기 등 — 수를 센다). 잠금을 지원하지 않는 디스크면 알리고
        잠금 없이 간다. 쥔 만큼 `release` 를 부를 것."""
        with self.lock:
            if not self._claims:
                held = hold(self.lock_path, self.sid)
                try:
                    held.__enter__()
                except FolderBusy:
                    raise CaptureError(409, "같은 데이터 폴더를 쓰는 다른 검수 서버가 이 영상을 뽑거나 넣는 중입니다 — 그 서버에서 "
                                            "끝난 뒤 하세요.") from None
                except OSError as exc:
                    print(f"[캡처] {self.sid}: 세션을 잠그지 못해 잠금 없이 합니다 — {exc}")
                    held = None
                self._held = held
            self._claims += 1

    def release(self) -> None:
        """claim 을 하나 놓는다. 닫은 세션이면 잠금 파일도 치운다(그 번호는 다시 쓰지 않는다)."""
        with self.lock:
            self._claims -= 1
            if self._claims:
                return
            held, self._held = self._held, None
            if held is not None:
                held.__exit__(None, None, None)
            if self.deleted:
                try:
                    self.lock_path.unlink(missing_ok=True)
                except OSError:
                    pass                 # 다른 서버가 마침 열어 보는 중 — 빈 파일 하나가 남을 뿐이다

    @contextmanager
    def claimed(self) -> Iterator[None]:
        self.claim()
        try:
            yield
        finally:
            self.release()

    # --- 파일 ---
    @property
    def video_path(self) -> Path:
        return self.dir / self.video.get("file", "video.bin")

    def frame_path(self, i: int, thumb: bool = False) -> Path:
        return self.dir / ("thumbs" if thumb else "frames") / f"{i:05d}.jpg"

    _FIELDS = ("created", "video", "state", "error", "note", "settings", "frames", "run", "pos", "camera", "start",
               "start_guess", "start_mtime")

    def save(self) -> None:
        """session.json 을 바꿔 끼운다. 다시 켤 때 이어 보기 위한 것이라 실패해도 작업은 계속한다."""
        with self.lock:
            if self.deleted:
                return
            data = {k: getattr(self, k) for k in self._FIELDS}
            tmp = self.dir / f"session.{secrets.token_hex(3)}.tmp"
            try:
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                for attempt in range(5):
                    try:
                        os.replace(tmp, self.dir / "session.json")
                        break
                    except PermissionError:      # Windows: 다른 프로세스(백신 등)가 잠깐 열어 둔 때
                        if attempt == 4:
                            raise
                        time.sleep(0.05)
            except OSError as exc:
                tmp.unlink(missing_ok=True)
                print(f"[캡처] {self.sid}: session.json 을 쓰지 못했습니다 — {exc}")
            self._saved_at = time.monotonic()

    def read(self) -> None:
        """session.json 을 읽어 채운다. 없으면 FileNotFoundError, 못 읽으면 OSError, 깨졌거나 꼴이 다르면 ValueError(`_check_session`)."""
        data = json.loads((self.dir / "session.json").read_text(encoding="utf-8"))
        _check_session(data)
        for k in self._FIELDS:
            if k in data:
                setattr(self, k, data[k])

    @classmethod
    def load(cls, root: Path, sid: str) -> "Session":
        s = cls(root, sid)
        s.read()
        return s

    # --- 화면에 보내는 꼴 ---
    def summary(self) -> dict:
        with self.lock:
            v = self.video
            return {
                "sid": self.sid, "name": v.get("name"), "size": v.get("size"), "state": self.state,
                "created": self.created, "duration": v.get("duration"), "width": v.get("width"),
                "height": v.get("height"), "n": len(self.frames), "keep": sum(1 for f in self.frames if f["k"]),
                "camera": self.camera,
            }

    def detail(self, since: int = 0) -> dict:
        with self.lock:
            out = self.summary()
            since = max(0, int(since))
            video = dict(self.video)
            if video.get("sha1"):
                video["tag"] = video["sha1"][:8]       # 화면이 시각 없는 이름을 미리 보여 줄 때 쓴다
            out.update(video=video, settings=self.settings, run=self.run, pos=self.pos, error=self.error,
                       note=self.note, start=self.start, start_guess=self.start_guess, start_mtime=self.start_mtime,
                       since=since, frames=[dict(f) for f in self.frames[since:]])
            return out


class CaptureManager:
    """한 프로젝트의 캡처 세션들 (`<DB 폴더>/capture/`). 서버가 프로젝트마다 하나 만든다.

    ingest: 스캔(잠금을 쥐고 `ingest.ingest` 를 부른다) — `ingest(mine=[이번에 넣는 파일 경로], note=영상 파일 이름)` 으로
    부른다: 서버는 그 파일들을 작업 배치 하나로 묶는다(workbatch.py, 2026-11-23 — 결과의 `work`),
    blocker: 넣으면 안 되는 이유(정리·휴지통 비우기 중) 또는 None,
    used_cameras: DB 이미지가 쓰는 카메라 키(자동 카메라 번호가 등록에서 빠진 옛 키와 겹치지 않게).
    reserved_keys: 다른 곳이 넣을 때 등록하려고 잡아 둔 키 — 이미지 넣기에서 키를 적어 둔 묶음(upload.UploadManager.waiting_keys).
    자동 카메라 번호가 피한다(그 번호를 먼저 쓰면 기다리던 묶음의 넣기가 409 로 깨졌다).
    """

    def __init__(self, cfg, *, ingest: Callable[..., object], blocker: Callable[[], str | None] | None = None,
                 known_paths: Callable[[], set[str]] | None = None,
                 used_cameras: Callable[[], set[str]] | None = None,
                 reserved_keys: Callable[[], set[str]] | None = None):
        self.cfg = cfg
        self.root = cfg.db.parent / "capture"
        self.ingest = ingest
        self.blocker = blocker or (lambda: None)
        self.known_paths = known_paths
        self.used_cameras = used_cameras
        self.reserved_keys = reserved_keys
        self.sessions: dict[str, Session] = {}
        self._elsewhere: set[str] = set()        # 다른 서버가 뽑거나 넣는 중이라 목록에 넣지 않은 세션 (_look_again 이 다시 본다)
        self._again_lock = threading.Lock()
        self._lock = threading.Lock()            # sessions 사전
        self._extract_lock = threading.Lock()    # 한 번에 한 영상만 뽑는다
        self._commit_lock = threading.Lock()     # 넣기는 한 번에 하나
        self._load()

    # ----------------------------------------------------------------- 불러오기·목록

    def _load(self) -> None:
        """지난번 세션을 다시 읽는다. **읽지 못한 폴더를 함부로 지우지 않는다**(5차 전체 리뷰 P1-03·P2-03 — 전에는 OSError·ValueError 면
        무엇이든, 올리는 중(uploading)이면 언제든 통째로 지워, 권한 오류·백신이 잠깐 쥔 파일·같은 DB 폴더를 쓰는 다른 서버가 지금 올리는
        세션까지 영상 사본과 고른 프레임째 사라졌다):
        - session.json 이 없다(올리다 끊김) · 올리는 중으로 남았다 → `STALE_S` 넘게 손대지 않았을 때만 지운다. 최근 것은 그대로 두고 목록에
          넣지 않는다(다른 서버의 것일 수 있다 — 다음에 켤 때 다시 본다).
        - 그 밖에 못 읽음(권한·잠김) → 건드리지 않고 알린다.
        - 깨졌거나 꼴이 다른 session.json → `<sid>.broken` 으로 옮겨 두고 알린다(다시 읽지도 지우지도 않는다 — 사람이 보고 지운다).
        - 뽑는 중·넣는 중으로 남았다 → 그 서버가 죽은 것이면 '멈춤' 으로 되살린다. **살아 있으면(세션 잠금을 쥐고 있다 — `Session.claim`)
          건드리지 않고 목록에도 넣지 않는다**(전에는 살아 있는 서버의 것도 '멈춤' 으로 고쳐 써, 여기서 닫거나 넣으면 그 서버가 뽑던 프레임과
          영상 사본이 지워졌다 — 2026-12-24 전체 리뷰)."""
        if not self.root.exists():
            return
        for d in sorted(self.root.iterdir()):
            if d.is_dir() and SID_RE.match(d.name):
                self._load_one(d)
            elif d.suffix == LOCK_SUFFIX and SID_RE.match(d.stem) and not d.with_suffix("").exists():
                try:
                    d.unlink()               # 세션 폴더는 지웠고 잠금 파일을 치우기 전에 꺼졌다
                except OSError:
                    pass                     # 다른 서버가 지금 닫는 중이다 — 그 서버가 치운다

    def _load_one(self, d: Path, *, again: bool = False) -> None:
        now = time.time()
        try:
            s = Session.load(self.root, d.name)
            if s.state in RUNNING or s.state == "committing":
                with s.claimed():            # 그 서버가 살아 있으면 여기서 멈춘다(CaptureError)
                    s.read()                 # 잠금을 쥔 뒤 다시 읽는다 — 먼저 읽은 것은 그 서버가 끝내기 전의 것일 수 있다
                    self._cut_short(s)
        except CaptureError:
            self._elsewhere.add(d.name)
            if not again:
                print(f"[캡처] 세션 {d.name} 은 다른 검수 서버가 뽑거나 넣는 중이라 그대로 두었습니다(목록에 넣지 않음) — 그 서버의 "
                      "화면에서 보세요")
            return
        except FileNotFoundError:
            self._sweep_stale(d, now, "session.json 이 없는")
            return
        except OSError as exc:
            print(f"[캡처] 세션 폴더를 읽지 못해 건너뜁니다(지우지 않음): {d.name} ({type(exc).__name__}: {exc})")
            return
        except ValueError as exc:
            broken = d.with_name(d.name + BROKEN_SUFFIX)
            try:
                if broken.exists():
                    raise FileExistsError(str(broken))
                os.rename(d, broken)
                print(f"[캡처] session.json 이 깨진 세션을 옮겨 두었습니다: {broken.name} ({exc}) — 필요 없으면 지우세요")
            except OSError as err:
                print(f"[캡처] session.json 이 깨진 세션을 건너뜁니다: {d.name} ({exc}; 옮기지도 못함 — {err})")
            return
        if s.state == "uploading":
            self._sweep_stale(d, now, f"올리다 끊긴 영상({s.video.get('name') or d.name})의")
            return
        with self._lock:
            self.sessions[s.sid] = s

    @staticmethod
    def _cut_short(s: Session) -> None:
        """뽑거나 넣다 만 채 남은 세션을 '멈춤' 으로 — 세션 잠금을 쥔 채 부른다(그 서버가 죽은 것을 안다)."""
        if s.state in RUNNING:
            s.note = "서버가 다시 켜져 뽑기가 멈췄습니다 — 이어 뽑으려면 다시 캡처하세요"
        elif s.state == "committing":
            # 다시 넣으면 남은 프레임을 옮기고, 앞에서 옮기기만 한 프레임도 같은 작업 배치로 등록한다(commit 의 stranded,
            # 2026-11-25 — 전에는 '폴더 스캔 으로 등록하고 남은 것만 다시 넣으라' 고 했다: 전부 옮긴 뒤 꺼진 넣기는
            # 다시 넣어도 스캔하지 않았다)
            s.note = ("넣는 도중 서버가 꺼졌습니다 — 이미 옮긴 프레임은 unlabeled 에 있습니다. 같은 프레임을 골라 다시 "
                      "넣으면 남은 것만 옮기고(같은 이름은 덮지 않습니다) 옮겨 둔 것까지 함께 등록합니다. "
                      "'폴더 스캔' 으로 등록해도 됩니다")
        else:
            return                           # 그 서버가 그사이 끝냈다
        s.state = "stopped"
        s.save()

    def _look_again(self) -> None:
        """다른 서버가 쓰는 중이라 목록에 넣지 않은 세션을 다시 본다 — 그 서버가 끝냈거나 꺼졌으면 이제 여기서도 다룬다."""
        with self._again_lock:
            for sid in sorted(self._elsewhere):
                self._elsewhere.discard(sid)
                if (self.root / sid).is_dir():
                    self._load_one(self.root / sid, again=True)      # 아직 쓰는 중이면 다시 적어 둔다

    @staticmethod
    def _sweep_stale(d: Path, now: float, what: str) -> None:
        if now - _last_touched(d) <= STALE_S:
            print(f"[캡처] {what} 세션 폴더 {d.name} 는 최근 것이라 두었습니다 — 다른 서버가 올리는 중일 수 있습니다"
                  f"({STALE_S // 3600}시간 지나 서버를 다시 켜면 지웁니다)")
            return
        print(f"[캡처] {what} 세션 폴더를 지웁니다: {d.name}")
        shutil.rmtree(d, ignore_errors=True)

    def list(self) -> list[dict]:
        self._look_again()
        with self._lock:
            items = list(self.sessions.values())
        return [s.summary() for s in sorted(items, key=lambda s: s.created, reverse=True)]

    def get(self, sid: str) -> Session:
        if not SID_RE.match(str(sid)):
            raise CaptureError(404, "그런 영상이 없습니다.")
        with self._lock:
            s = self.sessions.get(sid)
        if s is None:
            raise CaptureError(404, "그런 영상이 없습니다 — 이미 넣었거나 닫았을 수 있습니다.")
        return s

    @property
    def commit_lock(self) -> threading.Lock:
        """넣기와 겹치면 안 되는 일(카메라 등록 지우기 — server)이 쥔다. 넣기는 이것을 쥔 채 ingest 잠금을 쥔다 — 같은 순서로."""
        return self._commit_lock

    def forget_cameras(self, keys) -> None:
        """등록을 지운 카메라를 골라 둔 세션은 카메라를 비운다(넣을 때 다시 고르게)."""
        gone = set(keys)
        with self._lock:
            items = list(self.sessions.values())
        for s in items:
            with s.lock:
                hit = s.camera in gone
                if hit:
                    s.camera = None
            if hit:
                s.save()

    def rename_camera(self, old: str, new: str) -> None:
        """등록에서 키를 바꾼 카메라를 골라 둔 세션은 새 키로."""
        with self._lock:
            items = list(self.sessions.values())
        for s in items:
            with s.lock:
                hit = s.camera == old
                if hit:
                    s.camera = new
            if hit:
                s.save()

    def cameras(self) -> tuple[list[dict], str | None]:
        try:
            cams = load_cameras(self.cfg.cameras)
        except ValueError as exc:
            return [], str(exc)
        return [{"key": c.key, "kind": c.kind, "place": c.place, "mount": c.mount, "split": c.split, "tz": tz_text(c.tz)}
                for c in sorted(cams.values(), key=lambda c: c.key)], None

    # ----------------------------------------------------------------- 올리기

    def begin_upload(self, name: str, size: int | None, mtime_ms: int | None) -> tuple[Session, Path]:
        name = Path(str(name or "").replace("\\", "/")).name.strip() or "video"
        self.root.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.root).free
        if size is not None and size < 0:
            raise CaptureError(400, "크기가 잘못됐습니다.")
        if size is not None and free - size < MIN_FREE:
            raise CaptureError(507, f"디스크에 남은 공간이 모자랍니다 — 남은 {free / 1e9:.1f}GB, 영상 {size / 1e9:.1f}GB "
                                    f"(올린 뒤에도 {MIN_FREE / 1e9:.0f}GB 는 남아야 합니다): {self.root}")
        ext = Path(name).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
            ext = ".bin"
        with self._lock:
            while True:
                sid = f"{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(2)}"
                if sid not in self.sessions and not (self.root / sid).exists():
                    break
            s = Session(self.root, sid)
            s.video = {"name": name, "size": size, "mtime_ms": mtime_ms, "file": f"video{ext}"}
            s.dir.mkdir(parents=True)
            s.save()
            self.sessions[sid] = s
        return s, s.video_path

    def finish_upload(self, s: Session, written: int, sha1: str | None = None) -> dict:
        """올린 사본을 OpenCV 로 열어 본다. 못 열면 지운다. sha1 은 올리면서 센 내용 지문(시각 없는 이름에 쓴다).

        **어떻게 멈추든 세션을 남기지 않는다** — 전에는 못 연 영상(415)만 치워, 확인하다 뜻밖의 예외(OpenCV 를 못 불러옴·디스크 오류)가
        나면 세션이 '올리는 중' 으로 남아 화면의 닫기(force 없이)도 409 로 거절했다(5차 전체 리뷰 P2-11)."""
        try:
            return self._finish_upload(s, written, sha1)
        except CaptureError:
            raise
        except BaseException as exc:
            print(f"[캡처] 올린 영상을 확인하다 멈춰 세션을 치웁니다: {s.sid} ({type(exc).__name__}: {exc})")
            try:
                self.discard(s.sid, force=True)
            except CaptureError:
                pass                                 # 그사이 다른 쪽이 닫았다
            if isinstance(exc, Exception):
                raise CaptureError(500, f"올린 영상을 확인하지 못했습니다({type(exc).__name__}: {exc}) — 다시 올리세요.") from exc
            raise

    def _finish_upload(self, s: Session, written: int, sha1: str | None) -> dict:
        import cv2

        cap, _ = open_video(s.video_path, cv2)
        try:
            ok = cap.isOpened()
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) if ok else 0.0
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if ok else 0
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) if ok else 0
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) if ok else 0
            first = cap.read()[0] if ok else False
        finally:
            cap.release()
        if not ok or not first:
            self.discard(s.sid, force=True)
            raise CaptureError(415, f"영상을 열지 못했습니다: {s.video.get('name')} — OpenCV(FFmpeg)가 모르는 형식이거나 "
                                    "깨진 파일입니다")
        if not (0 < fps < 1000):
            fps = 0.0
        dur = n / fps if fps and n > 0 else None
        with s.lock:
            s.video.update(size=written, fps=round(fps, 3), frames=n if n > 0 else None,
                           duration=round(dur, 3) if dur else None, width=w, height=h)
            if sha1:
                s.video["sha1"] = sha1
            guess = _from_name(Path(s.video["name"]))
            s.start_guess = fmt_start(guess.replace(tzinfo=None)) if guess else None
            mt = s.video.get("mtime_ms")
            if mt and dur:
                try:
                    s.start_mtime = fmt_start(datetime.fromtimestamp(mt / 1000) - timedelta(seconds=dur))
                except (OverflowError, OSError, ValueError):
                    s.start_mtime = None
            s.start = s.start_guess
            s.camera = self._camera_from_name(s.video["name"])
            s.state = "ready"
        s.save()
        return s.detail()

    def video_tag(self, s: Session) -> str:
        """영상 지문 8자(내용 sha1 앞부분) — 시각 없는 이름(`notime_name`)에 쓴다. 이 기능 전에 올린 세션은 여기서 센다."""
        with s.lock:
            digest = s.video.get("sha1")
        if not digest:
            h = hashlib.sha1()
            with open(s.video_path, "rb") as f:
                for chunk in iter(lambda: f.read(8 << 20), b""):
                    h.update(chunk)
            digest = h.hexdigest()
            with s.lock:
                s.video["sha1"] = digest
            s.save()
        return digest[:8]

    def _camera_from_name(self, name: str) -> str | None:
        cams, _ = self.cameras()
        return camera_from_name(name, [c["key"] for c in cams])

    # ----------------------------------------------------------------- 뽑기

    def start_extract(self, sid: str, every: float, t_from: float = 0.0, t_to: float | None = None) -> dict:
        s = self.get(sid)
        try:
            every = float(every)
            t_from = float(t_from or 0.0)
            t_to = None if t_to is None else float(t_to)
        except (TypeError, ValueError):
            raise CaptureError(400, "간격·구간은 숫자(초)로 주세요.") from None
        # NaN 은 아래 크기 비교를 모두 지나 장수 어림의 int() 에서 500 으로 멈췄다(2026-12-18 Gemini 리뷰 — JSON 은 NaN·Infinity 를 받는다)
        if not all(math.isfinite(v) for v in (every, t_from, 0.0 if t_to is None else t_to)):
            raise CaptureError(400, "간격·구간은 유한한 숫자(초)로 주세요.")
        if not (MIN_EVERY <= every <= MAX_EVERY):
            raise CaptureError(400, f"간격은 {MIN_EVERY:g}~{MAX_EVERY:g}초 사이로 주세요.")
        if t_from < 0 or (t_to is not None and t_to <= t_from):
            raise CaptureError(400, "구간의 끝이 시작보다 뒤여야 합니다.")
        dur = s.video.get("duration")
        if dur and t_from >= dur:
            raise CaptureError(400, f"시작({t_from:g}초)이 영상 길이({dur:g}초)를 넘습니다.")
        if dur:
            end = min(t_to, dur) if t_to is not None else dur
            est = int((end - t_from) // every) + 1
            if est > MAX_FRAMES:
                raise CaptureError(400, f"약 {est}장이 나옵니다 — 한 번에 {MAX_FRAMES}장까지입니다. 간격을 늘리거나 구간을 "
                                        "줄이세요.")
        with s.lock:
            if s.deleted:                # 닫기·넣기와 겹쳤다 — 지운 폴더를 다시 만들지 않는다
                raise CaptureError(404, "이 영상은 이미 넣었거나 닫았습니다.")
            if s.state == "uploading":
                raise CaptureError(409, "아직 올리는 중입니다.")
            if s.state == "committing":
                raise CaptureError(409, "넣는 중입니다.")
            if s.state in RUNNING:
                raise CaptureError(409, "이미 뽑는 중입니다 — 멈춘 뒤 다시 하세요.")
            # 뽑는 동안 세션 잠금을 쥔다(_extract 가 끝나며 놓는다) — 다른 서버가 이 세션을 쓰는 중이면 여기서 409 (프레임을 지우기 전에)
            s.claim()
            try:
                # 앞 run 의 스레드가 아직 잠금을 기다리는 중일 수는 있다 — 깨어나면 run 이 달라 아무것도 안 하고 끝난다.
                # 파일을 만지는 'extracting' 은 위에서 막았다(그 상태를 벗어날 때는 영상도 이미 닫았다).
                for sub in ("frames", "thumbs"):
                    shutil.rmtree(s.dir / sub, ignore_errors=True)
                    (s.dir / sub).mkdir(exist_ok=True)
                s.frames = []
                s.run += 1
                s.settings = {"every": every, "t_from": t_from, "t_to": t_to}
                s.state, s.error, s.note, s.pos = "queued", None, None, t_from
                s.stop.clear()
                s.thread = threading.Thread(target=self._extract, args=(s, s.run), name=f"capture-{sid}", daemon=True)
                s.save()
                s.thread.start()
            except BaseException:
                s.release()
                raise
        return s.detail()

    def stop_extract(self, sid: str) -> dict:
        s = self.get(sid)
        with s.lock:
            if s.state not in RUNNING:
                raise CaptureError(409, "뽑는 중이 아닙니다.")
            s.stop.set()
            if s.state == "queued":          # 아직 시작 전(다른 영상을 뽑는 중) — 기다리던 스레드는 깨어나면 그냥 끝난다
                s.state = "stopped"
        s.save()
        return s.detail()

    def _extract(self, s: Session, run: int) -> None:
        try:
            self._extract_run(s, run)
        finally:
            s.release()                      # start_extract 이 쥔 세션 잠금

    def _extract_run(self, s: Session, run: int) -> None:
        with self._extract_lock:
            with s.lock:
                if s.deleted or s.run != run or s.state != "queued":
                    return
                if s.stop.is_set():
                    s.state = "stopped"
                    s.save()
                    return
                s.state = "extracting"
            try:
                self._extract_frames(s)
            except Exception as exc:  # noqa: BLE001 — 스레드 밖으로 내보낼 곳이 없다. 화면에 보인다
                with s.lock:
                    s.state, s.error = "error", f"{type(exc).__name__}: {exc}"
            finally:
                s.save()

    def _extract_frames(self, s: Session) -> None:
        import cv2

        st = s.settings
        every, t_from, t_to = st["every"], st["t_from"], st["t_to"]
        fps = s.video.get("fps") or 0.0
        cap, _ = open_video(s.video_path, cv2)
        if not cap.isOpened():
            raise RuntimeError("영상을 열지 못했습니다")
        seen: dict[str, int] = {}
        last_small = None
        next_t = t_from
        idx = -1
        stopped = full = False
        try:
            while True:
                if s.stop.is_set() or s.deleted:
                    stopped = True
                    break
                if not cap.grab():
                    break
                idx += 1
                pos = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                if pos <= 0 and idx > 0 and fps:
                    pos = idx / fps                       # 백엔드가 시각을 안 주면 프레임 번호로 (extract_frames 와 같다)
                s.pos = pos
                if t_to is not None and pos > t_to + 1e-6:
                    break
                if pos + 1e-6 < next_t:
                    continue
                next_t = t_from + (int((pos - t_from + 1e-6) // every) + 1) * every   # t_from·+N·+2N초… 격자
                ok, frame = cap.retrieve()
                if not ok:
                    continue
                i = len(s.frames)
                if i >= MAX_FRAMES:
                    full = True
                    break
                okj, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if not okj:
                    continue
                data = buf.tobytes()
                digest = hashlib.sha1(data).hexdigest()   # 같은 픽셀이면 같은 JPEG 바이트다
                same = seen.setdefault(digest, i)
                small = small_gray(frame)
                change = None if last_small is None else round(changed_pct(small, last_small), 3)
                last_small = small
                h, w = frame.shape[:2]
                tw = min(THUMB_W, w)
                thumb = cv2.resize(frame, (tw, max(1, round(h * tw / w))), interpolation=cv2.INTER_AREA)
                okt, tbuf = cv2.imencode(".jpg", thumb, [cv2.IMWRITE_JPEG_QUALITY, THUMB_QUALITY])
                s.frame_path(i).write_bytes(data)
                if okt:
                    s.frame_path(i, thumb=True).write_bytes(tbuf.tobytes())
                with s.lock:
                    if s.deleted:
                        return
                    s.frames.append({"i": i, "t": round(pos, 3), "c": change,
                                     "s": None if same == i else same, "k": same == i})
                if time.monotonic() - s._saved_at > _SAVE_EVERY_S:
                    s.save()
        finally:
            cap.release()
        with s.lock:
            s.state = "stopped" if stopped else "done"
            if full:
                s.note = f"{MAX_FRAMES}장에서 멈췄습니다 — 간격을 늘리거나 구간을 나눠 다시 뽑으세요"
            elif not s.frames and not stopped:
                s.note = "뽑은 프레임이 없습니다 — 구간이 영상 밖이거나 영상을 끝까지 읽지 못했습니다"

    # ----------------------------------------------------------------- 고르기·넣기·닫기

    def update(self, sid: str, *, camera: str | None = None, start: str | None = None,
               drop: list[int] | None = None, upto: int | None = None, run: int | None = None) -> dict:
        """화면에서 고른 것(빼기 목록·카메라·시작 시각)을 남긴다 — 다시 열면 이어진다. 확인은 넣을 때 한다.

        drop 은 화면이 아는 앞 `upto` 장(없으면 전부) 안에서 뺄 번호 — 뽑는 중이라 화면이 아직 못 받은 뒤쪽 프레임은
        그대로 둔다(픽셀까지 같은 프레임은 처음부터 '빼기' 인데, 그것까지 '넣기' 로 바꾸면 안 된다). run 은 그 번호가 가리키는 뽑기 —
        지금 것과 다르면 아무것도 안 바꾸고 `RunChanged`(다른 탭이 다시 뽑은 뒤 옛 목록의 빼기가 새 프레임에 붙었다, 5차 전체 리뷰
        P1-04). run 을 안 싣는 옛 화면·도구는 전처럼 받는다."""
        s = self.get(sid)
        with s.lock:
            if run is not None and run != s.run:
                raise RunChanged(s.run)
            if camera is not None:
                s.camera = camera or None
            if start is not None:
                s.start = start.strip() or None
            if drop is not None:
                off = set(int(i) for i in drop)
                limit = len(s.frames) if upto is None else max(0, int(upto))
                for f in s.frames[:limit]:
                    f["k"] = f["i"] not in off
        s.save()
        return s.summary()

    def _auto_camera(self, s: Session, tag: str, cams: dict) -> tuple[str, str]:
        """카메라를 고르지 않고 넣을 때(2026-11-11 사용자 요청) — 이 영상(지문)을 전에 자동 등록한 카메라가 있으면 그것('reused'),
        없으면 다음 번호 vid-NN 을 cameras.yaml 에 등록한다('new' — 종류 cctv·장소 '모름 — 영상 <이름>'·해상도·note 에 지문).
        등록 안 된 폴더·DB 의 옛 키와도 겹치지 않는 번호로. 넣기 잠금을 쥔 채 부른다."""
        fields = camera_fields(self.cfg.cameras)
        hit = find_auto_camera(fields, tag)
        if hit and hit in cams:
            return hit, "reused"
        taken = taken_camera_keys(self.cfg, cams, fields, self.used_cameras() if self.used_cameras else ())
        if self.reserved_keys is not None:
            taken |= self.reserved_keys()       # 이미지 넣기 묶음이 넣을 때 등록하려는 키
        v = s.video
        name = re.sub(r"[\x00-\x1f\x7f]", " ", str(v.get("name") or "")).strip()[:80] or "?"
        attrs = {"kind": "cctv", "place": f"모름 — 영상 {name}", "note": auto_note(tag),
                 "resolution": f"{v['width']}x{v['height']}" if v.get("width") and v.get("height") else None}
        for _ in range(20):
            key = next_auto_key(taken)
            try:
                add_camera(self.cfg.cameras, key, attrs, backup_dir=self.cfg.db.parent / "backups",
                           comment=f"{datetime.now():%Y-%m-%d %H:%M} 검수 UI '영상 캡처' 가 자동 등록(카메라를 고르지 않고 넣음)")
            except CameraExists:
                taken.add(key)               # 그사이 '＋ 새로' 가 같은 키를 등록했다 — 다음 번호로
                continue
            except ValueError as exc:
                raise CaptureError(400, f"이 영상용 카메라를 등록하지 못했습니다: {exc}") from None
            print(f"[캡처] 카메라를 고르지 않은 영상 — {key} 를 자동 등록 ({self.cfg.cameras.name})")
            return key, "new"
        raise CaptureError(409, "이 영상용 카메라 키를 정하지 못했습니다 — 다시 넣어 보세요.")

    def _drop_auto(self, key: str) -> None:
        """자동 등록한 카메라에 한 장도 못 넣었다 — 빈 등록을 남기지 않는다."""
        try:
            remove_cameras(self.cfg.cameras, [key], backup_dir=self.cfg.db.parent / "backups")
        except (ValueError, OSError) as exc:
            print(f"[캡처] 자동 등록한 카메라 {key} 를 되돌리지 못했습니다(빈 등록이 남음): {exc}")

    def _unregistered(self, paths: list[Path]) -> list[Path]:
        """이 파일들 가운데 DB 에 아직 없는 것 — 넣기가 '같은 이름이 이미 있다' 로 건너뛴 자리가 앞선 넣기의 등록 못 한
        프레임인지 가른다. 등록된 경로를 모르면(known_paths 없이 만든 관리자) 전부 등록 안 된 것으로 본다(스캔이 가른다)."""
        if not paths or self.known_paths is None:
            return list(paths)
        known = self.known_paths()
        return [p for p in paths if _path_key(p) not in known]

    def commit(self, sid: str, camera: str | None, start: str | None, keep: list[int], run: int | None = None) -> dict:
        """고른 프레임을 unlabeled/<카메라>/ 로 옮기고 스캔한다. start(영상 첫 프레임의 현지 시각)가 비면 시각 없는 이름
        (`notime_name`, 폴더 v<지문>)으로 — DB 촬영 시각은 '모름' 이 된다. camera 가 비면 이 영상용 카메라를 자동으로
        등록한다(`_auto_camera`). run 은 keep 의 번호를 고른 뽑기 — 지금 것과 다르면 `RunChanged`(다른 탭이 다시 뽑아 끝낸 뒤 옛 화면이
        누른 넣기가 새 프레임의 같은 번호를 넣었다, 5차 전체 리뷰 P1-04 — 전에는 이 호출 안에서만 견줬다). 안 실으면 전처럼."""
        s = self.get(sid)
        with self._commit_lock, s.claimed():     # 세션 잠금 — 다른 서버가 이 세션을 쓰는 중이면 409
            with s.lock:
                if s.deleted:            # 잠금을 기다리는 사이 다른 화면이 넣었거나 닫았다
                    raise CaptureError(404, "이 영상은 이미 넣었거나 닫았습니다.")
                if s.state in RUNNING or s.state == "uploading":
                    raise CaptureError(409, "뽑는 중입니다 — 끝나거나 멈춘 뒤 넣으세요.")
                if run is not None and run != s.run:
                    raise RunChanged(s.run)
                frames = list(s.frames)
                run0 = s.run             # 이 프레임 목록을 만든 뽑기 — 아래에서 그대로인지 다시 본다
            why = self.blocker()
            if why:
                raise CaptureError(409, why)
            try:
                cams = load_cameras(self.cfg.cameras)
            except ValueError as exc:
                raise CaptureError(400, f"카메라 등록 파일을 읽지 못했습니다:\n{exc}") from exc
            camera = (camera or "").strip() or None
            if camera is not None and camera not in cams:
                raise CaptureError(400, f"카메라 '{camera}' 가 {self.cfg.cameras.name} 에 없습니다 — 먼저 등록하세요"
                                        " (docs/provenance.md).")
            start = (start or "").strip()
            try:
                t0 = parse_start(start) if start else None
            except ValueError as exc:
                raise CaptureError(400, str(exc)) from None
            idx = sorted({int(i) for i in keep})
            if not idx:
                raise CaptureError(400, "넣을 프레임을 하나도 고르지 않았습니다.")
            if idx[0] < 0 or idx[-1] >= len(frames):
                raise CaptureError(400, "없는 프레임 번호가 있습니다 — 화면을 새로 고치세요.")
            # 지문은 시각 없이 넣을 때(이름)와 카메라를 고르지 않았을 때(자동 카메라 찾기)만 — 옛 세션이면 여기서 센다
            tag = self.video_tag(s) if t0 is None or camera is None else None
            with s.lock:
                # 지문을 세는 사이 다시 뽑기가 시작해 **끝났을** 수도 있다 — 상태만 보면 지나가 새 프레임에 앞 뽑기의 시각을 붙였다
                # — 뽑기 번호(run)가 그대로인지도 본다
                if (s.deleted or s.run != run0 or s.state in RUNNING
                        or s.state in ("uploading", "committing")):
                    raise CaptureError(409, "그사이 다시 뽑기를 시작했거나 닫았습니다 — 화면을 새로 고치세요.")
                before, s.state = s.state, "committing"   # 그동안 다시 뽑기·닫기가 프레임을 지우지 않게
            # 'committing' 을 파일에도 남긴다 — 프레임을 옮기는 도중 서버가 꺼지면 다시 켤 때 _load 가 이 상태를 보고
            # '이미 옮긴 프레임은 unlabeled 에 있다' 고 알린다. 2026-11-16 전에는 메모리에서만 바꿔서, 꺼졌다 켜면 세션이
            # 넣기 전 상태로 읽혀 그 안내가 한 번도 나오지 않았다(프레임 일부는 이미 옮겨져 화면에서 깨져 보인다).
            s.save()
            auto = None
            if camera is None:
                try:
                    camera, auto = self._auto_camera(s, tag, cams)
                except BaseException:
                    with s.lock:
                        s.state = before
                    s.save()
                    raise

            root = self.cfg.unlabeled / camera
            moved: list[Path] = []
            exists: list[str] = []
            had: list[Path] = []                 # 같은 이름이 이미 있던 자리 (exists 는 화면에 보일 이름)
            missing: list[int] = []
            # 이번 넣기의 파일(옮긴 것 + 같은 이름이 이미 있던 것) — 스캔이 새로 등록하면 이 영상의 작업 배치에 든다.
            # 이미 있던 이름도 넣는 것은 '넣는 도중 서버가 꺼진' 뒤의 다시 넣기 때문이다(앞에서 옮기기만 하고 등록 못 한 프레임)
            mine: list[Path] = []
            try:
                for i in idx:
                    src = s.frame_path(i)
                    if t0 is None:
                        dst = root / f"v{tag}" / notime_name(camera, tag, frames[i]["t"])
                    else:
                        t = t0 + timedelta(seconds=frames[i]["t"])
                        dst = root / f"{t:%Y%m%d}" / frame_name(camera, t)
                    mine.append(dst)
                    if dst.exists():
                        exists.append(dst.name)
                        had.append(dst)
                        continue
                    if not src.exists():
                        missing.append(i)
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        _rename(src, dst)         # 같은 디스크라 옮기기만 한다. Windows 의 rename 은 덮어쓰지 않는다
                    except FileExistsError:
                        exists.append(dst.name)
                        had.append(dst)
                        continue
                    moved.append(dst)
            except OSError as exc:
                if auto == "new" and not moved and not had:
                    self._drop_auto(camera)
                with s.lock:
                    s.state = before
                    s.note = f"넣다가 멈췄습니다 — {len(moved)}장은 {root} 에 옮겼습니다: {exc}"
                s.save()
                raise CaptureError(500, f"{len(moved)}장을 옮긴 뒤 멈췄습니다 ({root}): {exc}") from exc
            # mine 은 파일이 없던 번호(missing)의 자리도 담아 비는 일이 없다 — '아무것도 없다' 는 moved·had 로 본다.
            # 그 폴더에 파일이 하나라도 있으면 등록을 되돌리지 않는다(등록 안 된 카메라 폴더는 다음 스캔을 멈춘다)
            if auto == "new" and not moved and not had:
                self._drop_auto(camera)          # 옮길 프레임 파일이 없었다 — 빈 등록을 남기지 않는다
                auto = "dropped"

            out = {"camera": camera, "auto": auto, "moved": len(moved), "exists": len(exists), "missing": len(missing),
                   "exists_names": exists[:5], "dest": str(root), "first": moved[0].name if moved else None,
                   "last": moved[-1].name if moved else None, "no_time": t0 is None}
            # 스캔할 것: 이번에 옮긴 프레임, 그리고 같은 이름이 이미 있는데 **아직 등록되지 않은** 프레임 — 앞선 넣기가 옮기기만
            # 하고 꺼진 것이다. 2026-11-25 전에는 `if moved:` 라서, 고른 프레임을 전부 옮긴 직후에 꺼진 넣기를 다시 하면 옮길
            # 것이 없어 스캔을 건너뛰고 세션만 지웠다 — 프레임은 등록도 작업 배치도 없이 폴더에 남았다.
            # 이미 등록된 같은 이름뿐이면(같은 영상을 두 번 넣음) 전처럼 스캔하지 않는다.
            stranded = self._unregistered(had)
            out["stranded"] = len(stranded)
            if moved or stranded:
                try:
                    report = self.ingest(mine=mine, note=str(s.video.get("name") or "") or None)
                except Exception as exc:  # noqa: BLE001 — 파일은 이미 옮겼다. 사람이 고친 뒤 '폴더 스캔' 하면 된다
                    out["scan_error"] = f"{type(exc).__name__}: {exc}"
                else:
                    # 이 영상의 작업 배치와, 같은 스캔에 함께 걸린 다른 새 파일의 배치 (workbatch.Intake.finish)
                    out["work"] = getattr(report, "work", None)
                    # 이번 스캔이 새로 등록할 이 넣기의 파일 = 옮긴 것 + 앞에서 옮기다 멈춘 같은 이름. 전에는 여기서 옮긴
                    # 것만으로 다시 세어, 3장 옮기고 꺼진 뒤 5장을 마저 넣으면 함께 등록된 앞의 3장을 '폴더에 있던 다른 새
                    # 이미지' 로 알렸다(작업 배치에는 8장이 들었는데 registered 5·other_new 3)
                    fresh = moved + stranded
                    keys = {_path_key(p) for p in fresh}
                    dups = [d for d in report.duplicates if os.path.normcase(d["path"]) in keys]
                    out["duplicates"] = len(dups)
                    out["unreadable"] = len([u for u in report.unreadable if any(u.startswith(p.name) for p in fresh)])
                    new_total = report.unlabeled_images - report.unlabeled_already
                    if out["work"] is not None:
                        # 이 영상의 배치에 실제로 든 장수 = 이번 스캔이 새로 등록한 이 넣기의 파일 (upload.py 와 같다)
                        main = out["work"].get("main")
                        out["registered"] = main["n"] if main else 0
                    elif self.known_paths is not None:      # 배치를 모르는 스캔(옛 꼴)
                        known = self.known_paths()
                        out["registered"] = sum(1 for k in keys if k in known)
                    else:
                        out["registered"] = len(fresh) - out["duplicates"] - out["unreadable"]
                    out["other_new"] = max(0, new_total - out["registered"])
                    out["summary"] = report.summary()
            left = self.discard(sid, force=True)
            if left:
                out["left"] = left
            return out

    def discard(self, sid: str, *, force: bool = False, run: int | None = None) -> str | None:
        """세션을 닫고 폴더(영상 사본·프레임)를 지운다. 다 못 지웠으면 그 이유를 돌려준다.

        run 은 닫는 쪽이 아는 뽑기 — 지금 것과 다르면 아무것도 지우지 않고 `RunChanged`(`tools/auto_capture.py` 가 검출하는 사이 탭에서 다시
        뽑아 고르던 세션을 그 도구가 통째로 지웠다, 2026-12-24 전체 리뷰). 안 실으면 전처럼 닫는다(화면의 닫기 — 사람이 확인창에서 고른 것).

        닫는다는 표시(deleted)는 **처음 잠금 안에서** 단다 — 2026-12-09(Gemini 리뷰 묶음 15) 전에는 뽑던 스레드를 기다린(최대 15초)
        뒤에야 달아서, 그사이 뽑기가 멈춰 상태가 stopped 가 되면 다른 화면의 넣기·다시 뽑기가 지나가 프레임을 옮기거나 새로 뽑는
        도중에 아래의 폴더 지우기가 돌았다. 넣기(`commit`)·다시 뽑기(`start_extract`)는 deleted 를 잠금 안에서 보고 404 로 멈춘다."""
        s = self.get(sid)
        with s.claimed():                # 다른 서버가 뽑거나 넣는 중이면 409 — 그 서버의 프레임·영상 사본을 지우지 않는다
            with s.lock:
                if run is not None and run != s.run:
                    raise RunChanged(s.run)
                if not force and s.state in ("uploading", "committing"):
                    raise CaptureError(409, "올리는 중입니다 — 올리기를 취소하세요." if s.state == "uploading"
                                       else "넣는 중입니다.")
                s.stop.set()
                s.deleted = True         # 여기서부터 넣기·다시 뽑기는 404 — 뽑던 스레드도 이것을 보고 멈춘다
                th = s.thread if s.state == "extracting" else None
            if th is not None and th.is_alive() and th is not threading.current_thread():
                # 뽑던 스레드가 영상·파일을 놓을 때까지 (Windows 는 열린 파일을 못 지운다). 잠금을 기다리기만 하던 스레드는
                # 파일을 만지지 않으니 기다리지 않는다 — 깨어나면 deleted 를 보고 끝난다.
                th.join(timeout=15)
            with self._lock:
                self.sessions.pop(sid, None)
            errors = _rmtree(s.dir)
        if errors:
            return f"임시 폴더를 다 지우지 못했습니다({len(errors)}개 — {s.dir}): {errors[0]}"
        return None


def _path_key(path: str | Path) -> str:
    """등록된 경로와 견줄 때의 키 — 스캔이 등록하는 경로(해석된 절대경로)와 같은 꼴로, 대소문자를 가리지 않게
    (workbatch.path_key 와 같다 — 이 모듈은 store·ingest 를 끌어오지 않으려고 따로 둔다)."""
    return os.path.normcase(str(Path(path).resolve()))


def _rename(src: Path, dst: Path, tries: int = 20) -> None:
    """os.rename — Windows 에서 화면이 그 프레임을 받아 가는 중(파일이 열려 있다)이면 잠깐 기다렸다 다시 한다.
    미라벨 폴더가 DB 와 다른 드라이브면(설정으로 가능하다) 복사한 뒤 지운다 — 그때도 있는 파일은 덮지 않는다.

    **있는 파일은 어느 OS 에서든 덮지 않는다**(FileExistsError) — Linux·macOS 의 rename 은 조용히 덮는다.
    다른 드라이브로 복사한 뒤 원본을 끝내 못 지우면 복사본을 지우고 예외를 낸다 — 전에는 원본 지우기가 재시도도 정리도 없이
    예외로 빠져, 복사본이 미라벨 폴더에 고아로 남고 부르는 쪽이 자동 카메라 등록을 되돌려 '등록 안 된 카메라 폴더' 가 됐다."""
    for k in range(tries):
        try:
            if os.path.lexists(dst):
                raise FileExistsError(errno.EEXIST, "이미 있는 파일은 덮지 않습니다", str(dst))
            os.rename(src, dst)
            return
        except FileExistsError:
            raise
        except PermissionError:
            if k == tries - 1:
                raise
            time.sleep(0.05)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 17 and exc.errno != errno.EXDEV:   # 17 = 다른 드라이브
                raise
            try:
                with open(src, "rb") as fi, open(dst, "xb") as fo:      # xb: 있으면 FileExistsError
                    shutil.copyfileobj(fi, fo, 1 << 20)
            except FileExistsError:
                raise
            except BaseException:
                dst.unlink(missing_ok=True)
                raise
            for j in range(tries):            # 원본 지우기 — rename 처럼 열려 있으면 잠깐 기다렸다 다시
                try:
                    os.unlink(src)
                    return
                except FileNotFoundError:
                    return
                except PermissionError:
                    if j == tries - 1:
                        dst.unlink(missing_ok=True)       # 옮기지 못했다 — 복사본을 남기지 않는다
                        raise
                    time.sleep(0.05)
            return


def _rmtree(path: Path) -> list[str]:
    """폴더를 지운다. 화면이 파일을 받아 가는 중이라 못 지운 것이 있으면 한 번 더 해 보고, 그래도 남은 것을 돌려준다."""
    for attempt in range(2):
        errors: list[str] = []
        shutil.rmtree(path, onexc=lambda fn, p, exc: errors.append(f"{Path(p).name}: {exc}"))
        if not errors or not path.exists():
            return []
        time.sleep(0.3)
    return errors
