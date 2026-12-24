"""`tools/auto_capture.py` 가 도는 동안 사람이 '영상 캡처' 탭에서 같은 영상을 만질 때 (2026-12-24 전체 리뷰).

도구가 연 세션은 탭에도 뜬다. 도구가 검출하는 사이 탭에서 그 영상을 다시 뽑아(뽑기 번호 `run` 이 오른다) 고르고 있으면, 도구가 보낸
고른 것을 서버가 409 로 막는데 — 도구는 그 409 를 다른 오류처럼 받아 세션을 닫았다: 새로 뽑은 프레임·고른 것·영상 사본이 통째로
사라졌다. 여기서는 진짜 앱(TestClient)에 진짜 작은 영상을 올려 뽑는다. 검출 모델만 대역이다 — 첫 묶음을 받을 때 '탭의 사람' 을 부른다.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

NAME = "cam-2_20261124_150000.mp4"
RUNNING = ("queued", "extracting")


def write_video(path: Path, seconds: int = 6, fps: int = 10) -> None:
    """장마다 다른 작은 영상 — 같은 화면이면 '픽셀까지 같은 프레임' 으로 빠진다."""
    import cv2

    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (160, 120))
    assert out.isOpened()
    for k in range(seconds * fps):
        frame = np.full((120, 160, 3), 40, np.uint8)
        cv2.rectangle(frame, (2 * k, 20), (2 * k + 30, 60), (0, 200, 255), -1)
        cv2.putText(frame, str(k), (40, 100), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
        out.write(frame)
    out.release()


class Tab:
    """'영상 캡처' 탭을 쓰는 사람 — 화면이 부르는 주소를 그대로 부른다."""

    def __init__(self, client):
        self.client = client
        self.sid: str | None = None

    def sessions(self) -> list[dict]:
        return self.client.get("/api/capture").json()["sessions"]

    def detail(self) -> dict:
        return self.client.get(f"/api/capture/{self.sid}").json()

    def wait(self) -> dict:
        for _ in range(500):
            d = self.detail()
            if d["state"] not in RUNNING:
                return d
            time.sleep(0.02)
        raise AssertionError("뽑기가 끝나지 않는다")

    def extract_again(self) -> None:
        """도구가 올린 영상을 다른 간격으로 다시 뽑고, 앞의 세 장을 뺀다."""
        [s] = self.sessions()
        self.sid = s["sid"]
        self.wait()
        assert self.client.post(f"/api/capture/{self.sid}/extract", json={"every": 0.5}).status_code == 200
        d = self.wait()
        assert (d["state"], d["run"]) == ("done", 2)
        r = self.client.put(f"/api/capture/{self.sid}/state", json={"drop": [0, 1, 2], "upto": d["n"], "run": d["run"]})
        assert r.status_code == 200

    def close(self) -> None:
        [s] = self.sessions()
        assert self.client.delete(f"/api/capture/{s['sid']}").status_code == 200


@pytest.fixture
def tool(cfg, store, tmp_path, monkeypatch):
    """run(*옵션) → 끝 코드. 검출이 처음 불릴 때 `run.on_detect(tab)`, 뽑기를 처음 물을 때 `run.on_wait(tab)` 을 부른다."""
    from fastapi.testclient import TestClient

    import auto_capture as ac
    from autolabel.server import create_app

    cfg.cameras.write_text("cameras:\n  cam-2:\n    kind: cctv\n    place: 시험 장소 C\n", encoding="utf-8")
    videos = tmp_path / "videos"
    videos.mkdir()
    write_video(videos / NAME)
    os.utime(videos / NAME, (1_700_000_000, 1_700_000_000))      # 방금 바뀐 영상이면 30초를 기다린다(settled)
    real_sleep = time.sleep
    monkeypatch.setattr(ac.time, "sleep", lambda s: real_sleep(min(s, 0.02)))

    with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as client:
        tab = Tab(client)

        def once(name: str) -> None:
            fn = getattr(run, name)
            setattr(run, name, None)
            if fn:
                fn(tab)

        def api(self, method, path, body=None, **kw):
            if method == "GET" and "?since=" in path:
                once("on_wait")
            r = client.request(method, f"/api/{path}", json=body)
            if r.status_code >= 400:
                raise ac.ApiError(r.status_code, str(r.json().get("detail")))
            return r.json()

        def upload(self, path, size, mtime_ms):
            r = client.post("/api/capture/upload", params={"name": path.name, "size": size, "mtime": mtime_ms},
                            content=path.read_bytes())
            assert r.status_code == 200, r.text
            return r.json()

        class FakeDetector:
            def __init__(self, *a, **kw):
                self.cmap, self.weights, self.device, self.note = {0: 0}, "fake.pt", "cpu", ""

            def ensure(self):
                pass

            def release(self):
                pass

            def __call__(self, images):
                once("on_detect")
                return [[(0, 0.6, (0.1, 0.1, 0.4, 0.5))] if run.finds else [] for _ in images]

        def run(*options) -> int:
            monkeypatch.setattr(sys, "argv", ["auto_capture.py", str(videos), "--no-label", *options])
            return ac.main()

        run.tab, run.on_detect, run.on_wait, run.finds = tab, None, None, True
        monkeypatch.setattr(ac.Config, "load", lambda path=None: cfg)
        monkeypatch.setattr(ac.Server, "connect", lambda self, project: None)
        monkeypatch.setattr(ac.Server, "api", api)
        monkeypatch.setattr(ac.Server, "upload", upload)
        monkeypatch.setattr(ac, "Detector", FakeDetector)
        yield run


def record(cfg) -> dict:
    [line] = (cfg.db.parent / "autocapture" / "videos.jsonl").read_text(encoding="utf-8").splitlines()
    return json.loads(line)


def check_the_tab_kept_its_session(cfg, tab: Tab) -> None:
    """다시 뽑은 프레임 12장과 고른 것(앞의 셋을 뺐다)·영상 사본이 그대로다."""
    [s] = tab.sessions()
    d = tab.detail()
    assert (s["sid"], d["run"], d["state"], d["n"], d["keep"]) == (tab.sid, 2, "done", 12, 9)
    folder = cfg.db.parent / "capture" / tab.sid
    assert len(list((folder / "frames").iterdir())) == 12 and (folder / d["video"]["file"]).exists()


@pytest.mark.parametrize("options, state", [
    ((), "error"), (("--apply",), "error"), (("--dry-run",), "dry-run"),
    (("--min", "0", "--background", "0", "--explore", "0"), "error")], ids=["propose", "apply", "dry-run", "no-picks"])
def test_a_session_extracted_again_in_the_tab_is_never_closed(cfg, store, tool, capsys, options, state):
    """도구가 검출하는 사이 탭에서 다시 뽑아 고르고 있었다 — 어떤 방식이든 그 세션을 닫지도, 옛 번호로 넣지도 않는다. 도구 쪽에 고른 것이
    없었어도 '고를 것 없음'(다음에 건너뛴다)으로 적지 않는다 — 검출한 프레임이 도중에 바뀌었다."""
    tool.on_detect = Tab.extract_again
    tool.finds = "--min" not in options
    assert tool(*options) == 0
    out = capsys.readouterr().out
    check_the_tab_kept_its_session(cfg, tool.tab)
    assert "'영상 캡처' 탭에 그대로 있습니다" in out and "세션을 닫았습니다" not in out
    assert record(cfg)["state"] == state
    assert store.counts()["total"] == 0                    # 아무것도 넣지 않았다


def test_a_session_extracted_again_before_the_tool_read_its_frames_is_left_alone(cfg, tool, capsys):
    """도구가 뽑기를 기다리는 동안 — 새 뽑기의 프레임을 제 것으로 알고 고르지 않는다."""
    tool.on_wait = Tab.extract_again
    assert tool("--apply") == 0
    check_the_tab_kept_its_session(cfg, tool.tab)
    assert record(cfg)["state"] == "error" and "다시 뽑았습니다" in record(cfg)["error"]


def test_a_failure_without_another_extraction_still_closes_the_session(cfg, tool, capsys):
    """도구가 제 세션에서 실패했으면 전처럼 닫는다 — 영상 사본이 쌓이지 않게."""
    def fail(tab):
        raise RuntimeError("검출 실패")

    tool.on_detect = fail
    assert tool() == 0
    assert tool.tab.sessions() == [] and not list((cfg.db.parent / "capture").iterdir())
    assert "탭에 그대로" not in capsys.readouterr().out and record(cfg)["state"] == "error"


def test_a_session_closed_in_the_tab_is_not_reported_as_left_behind(cfg, tool, capsys):
    """검출하는 사이 탭에서 닫았다 — 닫을 것이 없으니 '닫지 못했습니다' 라고 하지 않는다."""
    tool.on_detect = Tab.close
    assert tool() == 0
    out = capsys.readouterr().out
    assert "닫지 못했습니다" not in out and "탭에 그대로" not in out and tool.tab.sessions() == []


def test_a_video_with_nothing_to_pick_is_done(cfg, tool, capsys):
    """아무도 건드리지 않았고 고를 것이 없었다 — 전처럼 닫고 처리한 영상으로 적는다."""
    tool.finds = False
    assert tool("--min", "0", "--background", "0", "--explore", "0") == 0
    assert record(cfg)["state"] == "empty" and tool.tab.sessions() == []
    assert "고를 프레임이 없습니다" in capsys.readouterr().out


@pytest.mark.parametrize("options, left", [((), 1), (("--apply",), 0), (("--dry-run",), 0)], ids=["propose", "apply", "dry-run"])
def test_a_video_nobody_else_touches_goes_through(cfg, store, tool, options, left):
    """탭을 건드리지 않았으면 전과 같다 — 표시만이면 고른 것이 탭에 남고, --apply 는 넣고 닫고, --dry-run 은 닫는다."""
    assert tool(*options) == 0
    sessions = tool.tab.sessions()
    assert len(sessions) == left and record(cfg)["state"] == {(): "proposed", ("--apply",): "committed"}.get(options, "dry-run")
    if left:
        assert 0 < sessions[0]["keep"] < sessions[0]["n"]
    assert (store.counts()["total"] > 0) == (options == ("--apply",))
