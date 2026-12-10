"""`capture.open_video` — 기본(FFmpeg) 백엔드가 열기는 해도 첫 프레임을 못 푸는 영상(2026-12-10, ITS CCTV mp4 의 색공간
`ycgco` — OpenCV 5.1.0 의 `sws_scale` 실패)을 Windows 에서는 MSMF 로 다시 연다. 그 영상은 저장소에 넣을 수 없어(ITS 약관·지명)
같은 모양 — 열림·길이·fps 는 정상, `read()` 만 실패 — 의 가짜 cv2 로 본다. 다른 OS 에서는 전과 같이 기본으로만 연다."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from autolabel import capture

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]


def fake_cv2(readable: dict, opened: list):
    """readable: {api: 첫 프레임을 푸는가} — api None 이 기본. opened 에 연 순서대로 api 를 적는다."""

    class Cap:
        def __init__(self, path, api=None):
            self.api = api
            opened.append(api)

        def isOpened(self):
            return True

        def read(self):
            return (readable.get(self.api, False), None)

        def get(self, prop):
            return 30.0

        def release(self):
            pass

    return SimpleNamespace(VideoCapture=Cap, CAP_MSMF=1400, CAP_PROP_FPS=5)


def test_windows_falls_back_to_msmf_when_default_cannot_decode(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    opened: list = []
    cv2 = fake_cv2({None: False, 1400: True}, opened)
    cap, alt = capture.open_video("v.mp4", cv2)
    assert alt == "MSMF" and cap.api == 1400
    assert opened == [None, 1400, 1400]        # 기본 시험 → MSMF 시험 → 돌려줄 것을 새로 연다


def test_default_kept_when_it_decodes(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    opened: list = []
    cap, alt = capture.open_video("v.mp4", fake_cv2({None: True, 1400: True}, opened))
    assert alt == "" and cap.api is None
    assert opened == [None, None]              # MSMF 는 열어 보지도 않는다


def test_default_kept_when_msmf_also_fails(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    cap, alt = capture.open_video("v.mp4", fake_cv2({None: False, 1400: False}, []))
    assert alt == "" and cap.api is None       # 부르는 쪽의 '첫 프레임을 못 읽음' 처리가 전과 같이 돈다


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_os_never_tries_msmf(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    opened: list = []
    cap, alt = capture.open_video("v.mp4", fake_cv2({None: False, 1400: True}, opened))
    assert alt == "" and opened == [None]


def test_track_eval_refuses_video_ultralytics_cannot_decode(monkeypatch, tmp_path):
    """Ultralytics 는 기본 백엔드로만 읽어 그런 영상이면 프레임 0개로 '추적 없음' 이 된다 — 그 수치를 남기지 말고 건너뛴다."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import track_eval
    finally:
        sys.path.remove(str(ROOT / "tools"))
    cv2 = fake_cv2({None: False, 1400: True}, [])
    cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT = 3, 4
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setattr(track_eval, "open_video", lambda v, c: (c.VideoCapture(str(v), c.CAP_MSMF), "MSMF"))

    class Model:
        def track(self, **kw):
            raise AssertionError("추적까지 가면 안 된다")

    with pytest.raises(track_eval.Undecodable):
        track_eval.run_video(Model(), {0: "car"}, tmp_path / "v.mp4", SimpleNamespace(), tmp_path, {})
