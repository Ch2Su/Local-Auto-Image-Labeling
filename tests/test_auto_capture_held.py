"""학습에서 빼 둔 카메라의 영상을 `tools/auto_capture.py` 가 건너뛰는가 (2026-12-21 사용자 '건너뛰게 고치기').

`cameras.yaml` 의 note 에 '학습에서 빼 둠' 이 적힌 카메라는 새 모델을 채점할 때만 쓴다 — 그 영상이 든 폴더를 통째로 주면 전에는 다
서버에 올리고 `--apply` 면 DB 까지 넣었다. 서버는 진짜 앱(TestClient)이고 — 카메라 목록·note 를 정말 그 API 에서 읽는지 보려고 —
영상 올리기만 대역이다(올린 이름을 적고 415 로 거절한다). 검출 모델은 쓰지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

CAMERAS = """\
cameras:
  cam-1:
    kind: cctv
    place: 시험 장소 A
    note: 받은 날 11-24 · 학습에서 빼 둠(사용자 결정) — 채점용
  cam-10:
    kind: cctv
    place: 시험 장소 B
    note: 받은 날 11-24
  cam-2:
    kind: cctv
    place: 시험 장소 C
"""
HELD, NEAR, PLAIN = "cam-1_20261124_150000.mp4", "cam-10_20261124_150000.mp4", "cam-2_20261124_150000.mp4"


class FakeDetector:
    """가중치를 올리지 않는 대역 — 영상을 올리기 전까지만 돈다."""

    def __init__(self, *a, **kw):
        self.cmap, self.weights, self.device, self.note = {0: 0}, "fake.pt", "cpu", ""

    def ensure(self):
        pass

    def release(self):
        pass


@pytest.fixture
def capture_run(cfg, store, tmp_path, monkeypatch):
    """run(*옵션) → (끝 코드, 올린 영상 이름들). 영상 폴더는 run.videos, 올릴 때마다 부를 것은 run.on_upload."""
    from fastapi.testclient import TestClient

    import auto_capture as ac
    from autolabel.server import create_app

    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    videos = tmp_path / "videos"
    videos.mkdir()
    sent: list[str] = []

    def put(name: str, body: bytes | None = None):
        p = videos / name
        p.write_bytes(body or name.encode())
        os.utime(p, (1_700_000_000, 1_700_000_000))      # 방금 바뀐 영상이면 30초를 기다린다(settled)

    with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as client:
        def api(self, method, path, body=None, **kw):
            r = client.request(method, f"/api/{path}", json=body)
            if r.status_code >= 400:
                raise ac.ApiError(r.status_code, str(r.json().get("detail")))
            return r.json()

        def upload(self, path, size, mtime_ms):
            sent.append(path.name)
            if run.on_upload:
                run.on_upload(path.name)
            raise ac.ApiError(415, "시험 — 받지 않는다")

        def run(*options):
            sent.clear()
            monkeypatch.setattr(sys, "argv", ["auto_capture.py", str(videos), *options])
            return ac.main(), list(sent)

        run.put, run.on_upload, run.sent, run.client = put, None, sent, client
        monkeypatch.setattr(ac.Config, "load", lambda path=None: cfg)
        monkeypatch.setattr(ac.Server, "connect", lambda self, project: None)
        monkeypatch.setattr(ac.Server, "api", api)
        monkeypatch.setattr(ac.Server, "upload", upload)
        monkeypatch.setattr(ac, "Detector", FakeDetector)
        yield run


def records(cfg) -> list[dict]:
    p = cfg.db.parent / "autocapture" / "videos.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


@pytest.mark.parametrize("options", [(), ("--apply",), ("--dry-run",), ("--apply", "--redo"), ("--apply", "--camera", "cam-2")],
                         ids=["propose", "apply", "dry-run", "redo", "another-camera"])
def test_videos_of_a_held_out_camera_are_never_uploaded(cfg, capture_run, capsys, options):
    """폴더를 통째로 줘도 빼 둔 카메라의 영상은 올리지 않고, 몇 개를 왜 건너뛰었는지 말한다. 키가 앞부분만 같은 카메라(cam-10)는
    그대로 처리한다. `--camera` 로 다른 카메라를 골라도 이름이 빼 둔 카메라면 건너뛴다(그 키로 섞여 들어가지 않게)."""
    for name in (HELD, NEAR, PLAIN):
        capture_run.put(name)
    code, sent = capture_run(*options)
    out = capsys.readouterr().out
    assert code == 0 and sorted(sent) == sorted([NEAR, PLAIN])
    assert "학습에서 빼 둔 카메라 1대 — 그 영상은 건너뜁니다: cam-1" in out
    assert "학습에서 빼 둔 카메라 cam-1 의 영상 — 건너뜀" in out
    assert "학습에서 빼 둔 카메라의 영상 1개를 건너뛰었습니다(cam-1 1)" in out
    assert HELD not in {r["name"] for r in records(cfg)}          # 처리한 것으로 적지 않는다


def test_choosing_a_held_out_camera_stops_before_any_video(capture_run, capsys):
    capture_run.put("clip.mp4")
    with pytest.raises(SystemExit) as stop:
        capture_run("--apply", "--camera", "cam-1")
    assert stop.value.code == 2
    assert "--camera cam-1: 학습에서 빼 둔 카메라입니다" in capsys.readouterr().err


def test_a_video_whose_automatic_camera_is_held_out_is_skipped(cfg, capture_run, capsys):
    """이름에 카메라가 없는 영상도 전에 자동 등록한 카메라(vid-NN — note 의 영상 지문)가 빼 둔 것이면 건너뛴다. 서버의 넣기가 그 카메라를
    다시 쓰기 때문이다."""
    body = b"same video"
    capture_run.put("clip.mp4", body)
    tag = hashlib.sha1(body).hexdigest()[:8]
    cfg.cameras.write_text(CAMERAS + f"  vid-01:\n    kind: cctv\n    place: 모름\n"
                           f"    note: 영상 캡처 자동 등록 — 영상 지문 {tag} · 학습에서 빼 둠\n", encoding="utf-8")
    assert capture_run("--apply") == (0, [])
    assert "학습에서 빼 둔 카메라 vid-01 의 영상 — 건너뜀" in capsys.readouterr().out


def test_clearing_the_note_lets_the_next_run_take_the_video(cfg, capture_run):
    from autolabel.provenance import edit_camera

    capture_run.put(HELD)
    assert capture_run("--apply") == (0, [])
    edit_camera(cfg.cameras, "cam-1", {"note": "받은 날 11-24"})
    assert capture_run("--apply") == (0, [HELD])


def test_the_note_written_in_the_camera_form_holds_the_camera_out(capture_run):
    """README 와 도구의 안내가 말하는 길 — 영상 캡처 탭의 카메라 창에서 비고에 적고 지운다(2026-12-24 전체 리뷰: 그 칸이 화면에 없었다. 화면이 보내는
    것은 `test_js_capture`). 비고를 싣지 않은 고치기는 적힌 글을 지우지 않는다."""
    def edit(**body):
        r = capture_run.client.put("/api/cameras/cam-2", json=body)
        assert r.status_code == 200, r.text
        return r.json()["changed"]

    capture_run.put(PLAIN)
    assert edit(note="학습에서 빼 둠") == ["note"]
    assert edit(place="시험 장소 D") == ["place"]
    r = capture_run.client.post("/api/cameras", json={"key": "cam-3", "place": "시험 장소 E", "note": "학습에서 빼 둠"})
    assert r.status_code == 200, r.text
    capture_run.put("cam-3_20261124_150000.mp4")
    assert capture_run("--apply") == (0, [])
    assert edit(note="") == ["note"]
    assert capture_run("--apply") == (0, [PLAIN])


def test_a_camera_held_out_while_running_is_skipped_from_the_next_video(cfg, capture_run):
    """--watch 는 며칠씩 돈다 — 시작할 때 읽은 목록이 아니라 영상마다 새로 읽는다."""
    from autolabel.provenance import edit_camera

    first, second = "cam-10_20261124_150000.mp4", "cam-2_20261124_150000.mp4"
    capture_run.put(first)
    capture_run.put(second)
    capture_run.on_upload = lambda name: edit_camera(cfg.cameras, "cam-2", {"note": "학습에서 빼 둠"})
    assert capture_run("--apply") == (0, [first])


def _break(cfg, how: str) -> None:
    """등록 파일로 빼 둔 카메라를 가려낼 수 없게 만든다. 못 읽는 꼴(half)만이 아니다 — 비었거나(empty·head) 없으면(gone) 서버는 오류 없이
    카메라 0대라고 답한다(편집기가 파일을 비운 뒤 쓰는 순간, 파일이 잠깐 빠진 때)."""
    if how == "gone":
        cfg.cameras.unlink()
    else:
        cfg.cameras.write_text({"half": "cameras: [", "empty": "", "head": "cameras:\n"}[how], encoding="utf-8")


BROKEN = pytest.mark.parametrize("how", ["half", "empty", "head", "gone"])


@BROKEN
def test_a_camera_file_broken_while_running_uploads_nothing_more(cfg, capture_run, capsys, how):
    """등록 파일로 빼 둔 카메라인지 알 수 없으면 올리지 않는다. 영상 탓이 아니니 오류로 적지도 않는다 — 고친 뒤 다시 돌리면 받는다."""
    capture_run.put(NEAR)
    capture_run.put(PLAIN)
    capture_run.on_upload = lambda name: _break(cfg, how)
    assert capture_run("--apply") == (0, [NEAR])
    out = capsys.readouterr().out
    assert "올리지 않고 미룹니다" in out and "카메라 등록 파일 때문에 영상 1개를 미뤘습니다" in out
    assert {r["name"]: r["state"] for r in records(cfg)} == {NEAR: "error"}      # 415 로 거절된 첫 영상만
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    capture_run.on_upload = None
    assert capture_run("--apply") == (0, [NEAR, PLAIN])


@BROKEN
def test_a_broken_camera_file_stops_before_any_video(cfg, store, add_image, capture_run, how):
    """켤 때 이미 그렇다 — DB 이미지가 카메라를 쓰고 있으면 카메라 0대는 '원래 없는 새 프로젝트' 가 아니다."""
    add_image("a.jpg", camera="cam-1")
    capture_run.put(HELD)
    _break(cfg, how)
    assert capture_run("--apply") == (1, [])
    assert records(cfg) == []


@pytest.mark.parametrize("how", ["empty", "gone"])
def test_a_new_project_without_any_camera_still_works(cfg, capture_run, how):
    """카메라를 한 번도 등록하지 않은 프로젝트 — 넣을 때 자동 카메라가 생긴다(전과 같다)."""
    capture_run.put("clip.mp4")
    _break(cfg, how)
    assert capture_run("--apply") == (0, ["clip.mp4"])


@BROKEN
def test_watch_takes_the_video_once_the_camera_file_is_repaired(cfg, capture_run, capsys, monkeypatch, how):
    """--watch 중에 등록 파일이 잠깐 깨져 있었다 — 고친 다음 차례에 받는다. 전에는 그때 차례가 온 영상을 '이미 본 것'·오류로 적어, 고친
    뒤에도(--watch 를 다시 켜도) 다시 보지 않았다. 깨져 있는 동안 같은 말을 되풀이하거나 큰 영상의 지문을 다시 세지도 않는다."""
    import auto_capture as ac

    capture_run.put(PLAIN)
    polls, hashed = [], []
    real = ac.sha1_of
    monkeypatch.setattr(ac, "sha1_of", lambda path: hashed.append(path.name) or real(path))

    def sleep(seconds):                               # 폴더를 한 번 볼 때마다 — 처음 보는 영상은 두 번째부터 '다 쓴 파일' 이다
        polls.append(seconds)
        if len(polls) == 1:
            _break(cfg, how)
        elif len(polls) == 4:                         # 두·세·네 번째 확인은 깨진 파일로 지나갔다
            assert capture_run.sent == []
            cfg.cameras.write_text(CAMERAS, encoding="utf-8")
        elif len(polls) == 7:
            raise KeyboardInterrupt

    monkeypatch.setattr(ac.time, "sleep", sleep)
    assert capture_run("--watch", "--settle", "0", "--poll", "0.01") == (130, [PLAIN])       # 고친 뒤 한 번만
    out = capsys.readouterr().out
    assert out.count("올리지 않고 미룹니다") == 1 and hashed == [PLAIN]
    assert out.count(PLAIN) == 2                      # 미룰 때 한 번, 받을 때 한 번
    assert [r["name"] for r in records(cfg)] == [PLAIN]


@pytest.mark.parametrize("note, held", [
    ("학습에서 빼 둠", True), ("도로 ex · 학습에서 빼둠(12-21)", True), ("학습에서  빼 둠", True),
    ("학습에 씀", False), ("", False), (None, False)])
def test_the_held_out_mark_is_read_without_minding_spaces(note, held):
    """검수 화면에서 손으로 적는 칸이다 — 띄어쓰기가 달라 조용히 넘어가지 않게."""
    from autolabel.provenance import is_held_out

    assert is_held_out(note) is held


def test_the_tool_and_the_server_read_the_camera_from_the_name_alike(cfg, store):
    """도구가 올리기 전에 보는 카메라와 서버가 올린 뒤 정하는 카메라가 같아야 한다(가장 긴 키, 대소문자 안 가림)."""
    from autolabel.capture import CaptureManager, camera_from_name

    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    man = CaptureManager(cfg, ingest=lambda *a, **kw: None)
    keys = ["cam-1", "cam-10", "cam-2"]
    for name, want in ((HELD, "cam-1"), (NEAR, "cam-10"), ("CAM-1_x.mp4", "cam-1"), ("cam-1.mp4", "cam-1"),
                       ("cam-1b_x.mp4", None), ("clip.mp4", None)):
        assert camera_from_name(name, keys) == man._camera_from_name(name) == want, name
