"""영상 캡처의 '넣기'(capture.CaptureManager.commit) — 뽑아 둔 프레임을 unlabeled/<카메라>/ 로 옮기는 길 (2026-11-16).

영상을 실제로 뽑지는 않는다(OpenCV·영상 파일 없이) — 다 뽑은 세션 폴더(`session.json` + `frames/NNNNN.jpg`)를 손으로 만들어
`CaptureManager` 가 읽게 한다. 여기서 지키는 것:

- **넣는 도중 서버가 꺼지면** 다시 켰을 때 그 세션이 '넣는 도중 꺼졌다' 고 알린다. 고치기 전에는 `committing` 상태를 메모리에서만
  바꿔서, 다시 켜면 세션이 넣기 전 상태로 읽히고 안내(`_load` 의 committing 분기)가 한 번도 나오지 않았다 — 프레임 일부는 이미
  unlabeled 로 가 있는데 화면에는 아무 말이 없다.
- 넣기가 끝나면 고른 프레임만 옮기고 세션 폴더를 지운다. 같은 이름이 이미 있으면 덮지 않는다.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from PIL import Image

from autolabel import capture
from autolabel.capture import CaptureManager

SID = "20261116_101500_ab12"
CAMERAS = """\
cameras:
  cam-01:
    kind: cctv
    place: 시험 장소 A
"""


class Killed(BaseException):
    """서버 프로세스가 죽은 것을 흉내 낸다 — commit 이 잡는 OSError 가 아니라서 그대로 빠져나간다."""


@pytest.fixture
def session(cfg) -> Path:
    """다 뽑은 세션 하나: 프레임 4장(0·1·2·3초), 상태 done."""
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    d = cfg.db.parent / "capture" / SID
    (d / "frames").mkdir(parents=True)
    for i in range(4):
        Image.new("RGB", (64, 36), (40 * i, 90, 120)).save(d / "frames" / f"{i:05d}.jpg")
    data = {"created": "2026-11-16T10:15:00", "video": {"name": "clip.mp4", "file": "video.mp4", "sha1": "ab" * 20},
            "state": "done", "error": None, "note": None, "settings": {"every": 1.0},
            "frames": [{"i": i, "t": float(i), "c": 10.0, "s": None, "k": True} for i in range(4)],
            "run": 1, "pos": 4.0, "camera": "cam-01", "start": None, "start_guess": None, "start_mtime": None}
    (d / "session.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return d


def manager(cfg, scans: list | None = None, asked: list | None = None) -> CaptureManager:
    def ingest(mine=None, note=None):
        if scans is not None:
            scans.append(sorted(p.name for p in cfg.unlabeled.rglob("*.jpg")))
        if asked is not None:      # 넣기가 스캔에 넘긴 것 — 이번 영상의 파일(작업 배치에 들 것)과 영상 이름
            asked.append((sorted(p.name for p in mine), note))
        raise RuntimeError("시험에서는 스캔하지 않는다")      # commit 은 scan_error 로 적고 계속한다(파일은 이미 옮겼다)

    return CaptureManager(cfg, ingest=ingest)


def test_commit_moves_only_the_chosen_frames_and_closes_the_session(cfg, session):
    scans: list = []
    asked: list = []
    man = manager(cfg, scans, asked)
    out = man.commit(SID, "cam-01", "2026-11-10 12:00:00", [0, 2, 3])
    names = ["cam-01_20261110_120000_000.jpg", "cam-01_20261110_120002_000.jpg", "cam-01_20261110_120003_000.jpg"]
    assert (out["moved"], out["exists"], out["missing"], out["camera"], out["auto"]) == (3, 0, 0, "cam-01", None)
    assert sorted(p.name for p in (cfg.unlabeled / "cam-01" / "20261110").iterdir()) == names
    assert scans == [names] and "scan_error" in out          # 옮긴 뒤에 스캔을 불렀다
    assert asked == [(names, "clip.mp4")]                    # 이번에 넣은 파일과 영상 이름을 스캔에 넘긴다(작업 배치, 2026-11-23)
    assert not session.exists() and SID not in man.sessions  # 넣으면 세션 폴더째 지운다(안 고른 프레임도)


def test_a_commit_cut_short_by_a_dead_server_says_so_after_restart(cfg, session, monkeypatch):
    """프레임 둘을 옮긴 뒤 서버가 죽었다 — 다시 켠 서버는 그 세션을 '넣는 도중 꺼졌다' 로 읽는다."""
    man = manager(cfg)
    real, moved = capture._rename, []

    def dying(src, dst):
        if len(moved) == 2:
            raise Killed()
        real(src, dst)
        moved.append(dst)

    monkeypatch.setattr(capture, "_rename", dying)
    with pytest.raises(Killed):
        man.commit(SID, "cam-01", "2026-11-10 12:00:00", [0, 1, 2, 3])
    assert len(moved) == 2
    assert json.loads((session / "session.json").read_text(encoding="utf-8"))["state"] == "committing"

    again = manager(cfg)                                     # 서버를 다시 켰다
    s = again.sessions[SID]
    assert s.state == "stopped"
    assert "넣는 도중 서버가 꺼졌습니다" in s.note and "폴더 스캔" in s.note
    # 남은 프레임은 다시 넣을 수 있다 — 이미 옮긴 둘은 같은 이름이라 건너뛴다(덮지 않는다)
    monkeypatch.setattr(capture, "_rename", real)
    asked: list = []
    again.ingest = manager(cfg, asked=asked).ingest
    out = again.commit(SID, "cam-01", "2026-11-10 12:00:00", [0, 1, 2, 3])
    assert (out["moved"], out["exists"], out["missing"]) == (2, 2, 0)
    assert len(list((cfg.unlabeled / "cam-01" / "20261110").iterdir())) == 4
    # 앞에서 옮기기만 하고 등록하지 못한 둘도 '이번 영상의 파일' 로 넘긴다 — 같은 작업 배치에 들게 (2026-11-23)
    assert len(asked) == 1 and len(asked[0][0]) == 4


def test_a_video_upload_stops_as_soon_as_more_arrives_than_was_announced(cfg, store, monkeypatch):
    """영상 올리기(server capture_upload) — 알려 준 크기보다 많이 오면 그 자리에서 그만 받고 세션을 지운다 (2026-11-25, Gemini
    리뷰 묶음 6). 고치기 전에는 오는 대로 끝까지 디스크에 쓴 뒤에야 크기를 견줬다."""
    import asyncio

    from fastapi import HTTPException

    from autolabel.server import create_app
    from helpers import StreamBody, post_endpoint

    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    fn = post_endpoint(app, "/api/capture/upload")
    body = StreamBody([b"x" * 60] * 50)                      # 100바이트라고 했는데 3,000바이트가 온다
    with pytest.raises(HTTPException) as err:
        asyncio.run(fn(body, name="clip.mp4", size=100))
    assert err.value.status_code == 400 and "많이 옵니다" in err.value.detail
    assert body.taken == 2                                   # 둘째 조각에서 넘었다 — 나머지 48조각은 받지 않았다
    root = cfg.db.parent / "capture"
    assert not root.exists() or not list(root.iterdir())     # 받던 세션 폴더는 지웠다


@pytest.mark.parametrize("fail", [asyncio.CancelledError(), RuntimeError("뜻밖")], ids=["cancelled", "error"])
def test_a_video_upload_that_dies_midway_clears_its_session(cfg, store, fail):
    """영상 올리기가 도중에 취소되거나(서버를 끄는 중) 뜻밖의 오류로 끝나도 세션을 지운다 (2026-12-09 Gemini 묶음 15 P2-7) — 전에는
    끊김(ClientDisconnect)·쓰기 오류(OSError)만 치워서 그 밖의 끝은 세션이 '올리는 중' 으로 남았고(화면의 비우기도 거절),
    반쯤 쓴 영상이 디스크에 남았다. 이미지 올리기(upload_file)는 이미 그렇게 한다."""
    from autolabel.server import create_app
    from helpers import StreamBody, post_endpoint

    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    fn = post_endpoint(app, "/api/capture/upload")
    body = StreamBody([b"x" * 60] * 3, fail=fail)
    with pytest.raises(type(fail)):
        asyncio.run(fn(body, name="clip.mp4", size=1000))
    root = cfg.db.parent / "capture"
    assert not root.exists() or not list(root.iterdir())     # 받던 세션 폴더는 지웠다


def test_a_video_upload_of_unknown_size_stops_when_the_disk_runs_low(cfg, store, monkeypatch):
    """크기를 알려 주지 않은 올리기는 시작할 때 디스크를 볼 수 없다 — 쓰는 동안 남은 공간이 한도 아래로 내려가면 멈춘다."""
    import asyncio
    from collections import namedtuple

    from fastapi import HTTPException

    from autolabel import server
    from helpers import StreamBody, post_endpoint

    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    app = server.create_app(cfg, label="시험", bind_host="127.0.0.1")
    fn = post_endpoint(app, "/api/capture/upload")
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(server.shutil, "disk_usage", lambda p: usage(10 ** 12, 10 ** 12, server.CAPTURE_MIN_FREE - 1))
    body = StreamBody([b"x" * (8 << 20)] * 5)                # 8MB 조각 다섯 — 첫 조각을 쓰고 나서 디스크를 본다
    with pytest.raises(HTTPException) as err:
        asyncio.run(fn(body, name="clip.mp4", size=None))
    assert err.value.status_code == 507 and body.taken == 1
    root = cfg.db.parent / "capture"
    assert not root.exists() or not list(root.iterdir())


def test_a_commit_refused_before_moving_leaves_the_saved_state_alone(cfg, session):
    """옮기기 전에 거절된 넣기(없는 카메라)는 상태를 건드리지 않는다 — 파일의 상태도 done 그대로."""
    man = manager(cfg)
    with pytest.raises(capture.CaptureError) as err:
        man.commit(SID, "cam-99", "2026-11-10 12:00:00", [0])
    assert err.value.status == 400
    assert json.loads((session / "session.json").read_text(encoding="utf-8"))["state"] == "done"
    assert man.sessions[SID].state == "done"


# ───────────── 2026-11-29 Gemini 리뷰 #7 — 옮기기(capture._rename) ─────────────

def _cross_drive(monkeypatch):
    """os.rename 이 '다른 드라이브' 로 실패하게 — 복사한 뒤 지우는 길로 간다."""
    import errno
    import os

    def no_rename(src, dst):
        raise OSError(errno.EXDEV, "다른 드라이브")

    monkeypatch.setattr(capture.os, "rename", no_rename)
    return os


def test_cross_drive_move_retries_a_busy_original_and_never_leaves_a_copy_behind(tmp_path, monkeypatch):
    """다른 드라이브로 옮길 때 원본이 열려 있으면(화면이 받아 가는 중) 잠깐 기다렸다 다시 지운다. 끝내 못 지우면 복사본을 지우고
    예외를 낸다 — 전에는 재시도 없이 예외로 빠져 미라벨 폴더에 복사본이 고아로 남았다."""
    os_mod = _cross_drive(monkeypatch)
    real_unlink = os_mod.unlink
    src, dst = tmp_path / "a.jpg", tmp_path / "out" / "a.jpg"
    dst.parent.mkdir()
    src.write_bytes(b"frame")
    calls = []

    def busy_twice(p):
        calls.append(p)
        if len(calls) <= 2:
            raise PermissionError("열려 있음")
        real_unlink(p)

    monkeypatch.setattr(capture.os, "unlink", busy_twice)
    monkeypatch.setattr(capture.time, "sleep", lambda s: None)
    capture._rename(src, dst)
    assert dst.read_bytes() == b"frame" and not src.exists() and len(calls) == 3

    src.write_bytes(b"frame2")
    dst2 = tmp_path / "out" / "b.jpg"
    def always_busy(p):                                                 # 원본만 늘 열려 있다(복사본은 지울 수 있다)
        if Path(p) == src:
            raise PermissionError("늘 열려 있음")
        real_unlink(p)

    monkeypatch.setattr(capture.os, "unlink", always_busy)
    with pytest.raises(PermissionError):
        capture._rename(src, dst2)
    assert src.read_bytes() == b"frame2" and not dst2.exists()


def test_moving_onto_an_existing_file_never_overwrites_it(tmp_path):
    """있는 파일 위로는 옮기지 않는다 — Linux·macOS 의 rename 은 조용히 덮는다(Windows 는 원래 FileExistsError)."""
    src, dst = tmp_path / "a.jpg", tmp_path / "b.jpg"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        capture._rename(src, dst)
    assert dst.read_bytes() == b"old" and src.read_bytes() == b"new"


def test_a_reextract_that_ran_while_fingerprinting_stops_the_commit(cfg, session):
    """넣기가 영상 지문을 세는 사이 다시 뽑기가 시작해 끝났으면 (2026-11-29, Gemini 리뷰) — 상태만 보던 때는 지나가 새 프레임에 앞
    뽑기의 시각을 붙여 넣었다. 뽑기 번호가 달라졌으면 409 로 멈추고 아무것도 옮기지 않는다. 닫힌 세션에 다시 뽑기는 404."""
    from autolabel.capture import CaptureError

    man = manager(cfg)
    s = man.get(SID)

    def tag_while_someone_reextracts(sess):
        with sess.lock:
            sess.run += 1                                                   # 그 사이 다시 뽑아 끝났다(상태는 done 그대로)
        return "ab12"

    man.video_tag = tag_while_someone_reextracts
    with pytest.raises(CaptureError) as err:
        man.commit(SID, "cam-01", None, [0, 1])
    assert err.value.status == 409 and not cfg.unlabeled.exists() or not any(cfg.unlabeled.rglob("*.jpg"))
    with s.lock:
        s.deleted = True
    with pytest.raises(CaptureError) as err:
        man.start_extract(SID, 1.0)
    assert err.value.status == 404


def test_closing_a_session_shuts_out_a_commit_or_reextract_while_it_waits_for_the_extractor(cfg, session):
    """닫기(discard)가 뽑던 스레드를 기다리는 사이 (2026-12-09, Gemini 리뷰 묶음 15) — 고치기 전에는 닫는다는 표시를 기다린 뒤에야
    달아서, 그사이 뽑기가 멈춰 상태가 stopped 가 되면 다른 화면의 넣기가 지나가 프레임을 미라벨 폴더로 옮겼다(닫은 세션인데).
    다시 뽑기도 같은 틈으로 들어가 지울 폴더에 새 프레임을 만들었다. 이제 둘 다 404 이고 아무것도 옮기지 않는다."""
    from autolabel.capture import CaptureError

    man = manager(cfg)
    s = man.get(SID)
    seen: list = []

    def attempt(fn, *a):
        try:
            seen.append(fn(*a))
        except CaptureError as exc:
            seen.append(exc.status)

    class Extractor:                                         # 닫기가 기다리는 뽑기 스레드 — 기다리는 동안 다른 화면이 누른다
        def is_alive(self):
            return True

        def join(self, timeout=None):
            with s.lock:
                s.state = "stopped"                          # 뽑기가 멈춤 신호를 보고 끝나며 상태를 적었다
            attempt(man.commit, SID, "cam-01", "2026-11-10 12:00:00", [0, 1])
            attempt(man.start_extract, SID, 1.0)

    with s.lock:
        s.state, s.thread = "extracting", Extractor()
    assert man.discard(SID) is None
    assert seen == [404, 404]
    assert not cfg.unlabeled.exists() or not any(cfg.unlabeled.rglob("*.jpg"))
    assert not session.exists() and SID not in man.sessions


def test_the_next_auto_camera_skips_numbers_taken_in_another_case(cfg):
    """자동 카메라 번호는 대소문자를 가리지 않고 피한다 (2026-11-29, Gemini 리뷰) — Windows·macOS 는 폴더 이름의 대소문자를 안 가려,
    손으로 만든 `VID-03` 폴더가 있을 때 `vid-03` 을 고르면 같은 폴더에 섞였다(대문자 번호는 '가장 큰 번호' 에도 안 들었다)."""
    assert capture.next_auto_key({"vid-01", "vid-02", "VID-03"}) == "vid-04"
    assert capture.next_auto_key({"vid-01", "Vid-07"}) == "vid-08"
    (cfg.unlabeled / "VID-02").mkdir(parents=True)
    taken = capture.taken_camera_keys(cfg, {"vid-01": object()}, {}, set())
    assert capture.next_auto_key(taken) == "vid-03"


@pytest.mark.parametrize("t_from, t_to", [(float("nan"), None), (0.0, float("nan")), (float("inf"), None), (0.0, float("inf"))])
def test_a_non_finite_extract_range_is_a_400_not_a_500(cfg, session, t_from, t_to):
    """구간에 NaN 을 주면 크기 비교를 모두 지나 장수 어림의 int() 에서 ValueError(500)로 멈췄다(2026-12-18 Gemini 리뷰 — JSON 은
    NaN·Infinity 를 받는다). 무한대도 같은 400 으로 막는다(열린 끝은 null 로 준다)."""
    from autolabel.capture import CaptureError

    man = manager(cfg)
    man.get(SID).video["duration"] = 4.0
    with pytest.raises(CaptureError) as err:
        man.start_extract(SID, 1.0, t_from, t_to)
    assert err.value.status == 400 and "유한한" in str(err.value)


# ---------------------------------------------------------------- 2026-12-21 5차 전체 리뷰

def _age(d: Path, seconds: float) -> None:
    """세션 폴더와 그 안을 seconds 전에 마지막으로 손댄 것처럼."""
    import os
    import time

    then = time.time() - seconds
    for p in [d, *d.rglob("*")]:
        os.utime(p, (then, then))


@pytest.mark.parametrize("what", ["no_json", "uploading"])
def test_a_recent_half_upload_is_kept_on_restart_and_an_old_one_is_swept(cfg, session, what):
    """P1-03·P2-03 — 서버를 켤 때 session.json 이 없거나 '올리는 중' 으로 남은 세션을 언제나 지웠다. 같은 DB 폴더를 쓰는 다른 서버가 지금
    올리는 세션이었으면 그 영상이 받는 도중 사라졌다. 이제 `STALE_S` 넘게 손대지 않았을 때만 지우고, 최근 것은 두되 목록에는 넣지 않는다."""
    data = json.loads((session / "session.json").read_text(encoding="utf-8"))
    if what == "no_json":
        (session / "session.json").unlink()
    else:
        (session / "session.json").write_text(json.dumps({**data, "state": "uploading", "frames": []}), encoding="utf-8")
    man = manager(cfg)
    assert session.exists() and SID not in man.sessions                 # 최근 것 — 지우지 않고 목록에도 없다
    _age(session, capture.STALE_S + 60)
    man = manager(cfg)
    assert not session.exists() and SID not in man.sessions              # 오래된 것 — 지운다


def test_a_session_that_cannot_be_read_right_now_is_left_alone(cfg, session, monkeypatch):
    """P1-03 — session.json 을 지금 못 읽는다(권한·백신이 잠깐 쥠 — OSError)고 세션 폴더째 지웠다(영상 사본과 고른 프레임까지). 이제
    건드리지 않고 알린다 — 다음에 켜면 다시 읽는다."""
    real = Path.read_text

    def locked(self, *a, **k):
        if self.name == "session.json":
            raise PermissionError(13, "다른 프로그램이 쥐고 있다", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", locked)
    man = manager(cfg)
    assert session.exists() and SID not in man.sessions
    monkeypatch.setattr(Path, "read_text", real)
    man = manager(cfg)
    assert SID in man.sessions and man.sessions[SID].frames[0]["k"] is True


@pytest.mark.parametrize("bad", [
    "{not json",
    json.dumps([1, 2]),
    json.dumps({"state": "done", "frames": [{"i": 0}]}),                    # k 가 없다 — 목록(summary)이 TypeError 로 500 이었다
    json.dumps({"state": "done", "frames": "frames"}),
    json.dumps({"state": "done", "video": "clip.mp4"}),
    json.dumps({"state": "flying"}),
    json.dumps({"state": "done", "run": "1"}),
], ids=["json", "list", "frame_without_k", "frames_text", "video_text", "state", "run_text"])
def test_a_broken_session_file_is_set_aside_not_deleted_or_listed(cfg, session, bad):
    """P1-03·P3-01 — 깨졌거나 꼴이 다른 session.json: 전에는 JSON 이 깨졌으면 폴더째 지웠고, JSON 이기만 하면 꼴을 보지 않고 받아 캡처
    목록 전체가 500 이었다. 이제 `<sid>.broken` 으로 옮겨 두고(다시 읽지도 지우지도 않는다) 나머지 세션은 그대로 뜬다."""
    other = session.with_name("20261116_101600_cd34")
    import shutil

    shutil.copytree(session, other)
    (session / "session.json").write_text(bad, encoding="utf-8")
    man = manager(cfg)
    broken = session.with_name(SID + capture.BROKEN_SUFFIX)
    assert not session.exists() and broken.is_dir() and (broken / "frames" / "00000.jpg").exists()
    assert [s["sid"] for s in man.list()] == [other.name]
    man = manager(cfg)                                                   # 다시 켜도 그 폴더는 그대로
    assert broken.is_dir() and [s["sid"] for s in man.list()] == [other.name]


def test_a_commit_or_keep_list_from_an_older_extraction_is_refused(cfg, session):
    """P1-04 — 화면 A 가 1번 뽑기의 프레임으로 고르는 사이 화면 B 가 다시 뽑아 끝냈다(2번). 전에는 넣기가 이 호출 안에서만 뽑기 번호를
    견줘, A 의 넣기가 2번 뽑기의 같은 번호 프레임을 넣었고 A 의 빼기 목록도 새 프레임에 붙었다. 이제 화면이 고른 뽑기(run)를 싣고 다르면
    아무것도 안 바꾸고 409(`RunChanged` — 지금 run 을 싣는다). run 을 안 싣는 옛 화면·도구는 전처럼."""
    man = manager(cfg)
    s = man.sessions[SID]
    s.run = 2                                                             # B 가 다시 뽑았다
    with pytest.raises(capture.RunChanged) as err:
        man.update(SID, drop=[0, 1], upto=4, run=1)
    assert err.value.status == 409 and err.value.run == 2 and all(f["k"] for f in s.frames)
    with pytest.raises(capture.RunChanged):
        man.commit(SID, "cam-01", "2026-11-10 12:00:00", [0], run=1)
    assert session.exists() and not (cfg.unlabeled / "cam-01").exists() and s.state == "done"
    man.update(SID, drop=[1], upto=4, run=2)                              # 지금 뽑기면 그대로 받는다
    assert [f["k"] for f in s.frames] == [True, False, True, True]
    man.update(SID, drop=[0], upto=4)                                     # run 이 없으면 전처럼
    assert [f["k"] for f in s.frames] == [False, True, True, True]


def test_the_capture_api_sends_the_current_run_with_a_refusal(cfg, store, session):
    """P1-04 의 서버 쪽 — `/state`·`/commit` 의 409 에 지금 run 을 싣고(화면이 그 영상을 다시 연다), 다른 뽑기의 주소(`?r=`)로 그림을
    달라면 409(옛 run 의 캐시 자리에 새 그림이 한 시간 남지 않게)."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as c:
        r = c.put(f"/api/capture/{SID}/state", json={"drop": [0], "upto": 4, "run": 0})
        assert r.status_code == 409 and r.json()["run"] == 1
        r = c.post(f"/api/capture/{SID}/commit", json={"camera": "cam-01", "start": None, "keep": [0], "run": 0})
        assert r.status_code == 409 and r.json()["run"] == 1 and session.exists()
        assert c.get(f"/api/capture/{SID}/thumb/0?r=0").status_code == 409
        r = c.get(f"/api/capture/{SID}/frame/0?r=0")
        assert r.status_code == 409 and r.headers["cache-control"] == "no-store"
        assert c.get(f"/api/capture/{SID}/frame/0?r=1").status_code == 200
        assert c.get(f"/api/capture/{SID}/frame/0").status_code == 200       # r 을 안 싣는 옛 화면
        assert c.put(f"/api/capture/{SID}/state", json={"drop": [0], "upto": 4, "run": 1}).status_code == 200


# ---------------------------------------------------------------- 2026-12-24 전체 리뷰

def test_closing_with_an_older_run_is_refused_and_deletes_nothing(cfg, store, session):
    """`tools/auto_capture.py` 가 검출하는 사이 탭에서 다시 뽑은 세션을 그 도구가 닫아 프레임·고른 것이 사라졌다. 닫기에 뽑기 번호를 실으면
    그 뽑기일 때만 닫는다. 안 실으면 전처럼 닫는다(화면의 닫기)."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as c:
        r = c.delete(f"/api/capture/{SID}?run=0")
        assert r.status_code == 409 and r.json()["run"] == 1
        assert len(list((session / "frames").iterdir())) == 4
        assert c.get(f"/api/capture/{SID}").json()["state"] == "done"         # 닫는 중으로 적히지도 않았다 — 계속 쓸 수 있다
        assert c.put(f"/api/capture/{SID}/state", json={"drop": [0], "upto": 4, "run": 1}).status_code == 200
        assert c.delete(f"/api/capture/{SID}?run=1").json() == {"ok": True, "left": None}
        assert not session.exists() and c.delete(f"/api/capture/{SID}?run=1").status_code == 404


def test_closing_without_a_run_works_as_before(cfg, session):
    man = manager(cfg)
    assert man.discard(SID) is None and not session.exists() and SID not in man.sessions


@pytest.fixture
def extracting(cfg, session, monkeypatch):
    """뽑는 중인 서버 하나 — start() 로 시작하면 finish() 를 부를 때까지 영상을 읽고 있다."""
    import threading

    inside, go = threading.Event(), threading.Event()

    def slow(self, s):
        s.frame_path(0).write_bytes(b"new frame")
        inside.set()
        while not (go.wait(0.01) or s.stop.is_set()):
            pass
        with s.lock:
            s.frames = [{"i": 0, "t": 0.0, "c": None, "s": None, "k": True}]
            s.state = "stopped" if s.stop.is_set() else "done"

    class Server:
        def __init__(self):
            self.man = manager(cfg)

        def start(self):
            self.man.start_extract(SID, 1.0)
            assert inside.wait(20)
            return self

        def finish(self):
            go.set()
            self.man.sessions[SID].thread.join(20)
            assert not self.man.sessions[SID].thread.is_alive()

    monkeypatch.setattr(CaptureManager, "_extract_frames", slow)
    yield Server
    go.set()


def test_a_second_server_leaves_a_video_another_server_is_extracting(cfg, session, extracting):
    """같은 데이터 폴더로 서버를 하나 더 켰다 — 전에는 첫 서버가 뽑는 중인 영상을 '멈춤' 으로 고쳐 쓰고 목록에 넣어, 거기서 닫거나 넣으면
    첫 서버가 뽑던 프레임과 영상 사본이 지워졌다. 이제 그대로 두고, 첫 서버가 끝낸 뒤에야 목록에 보인다."""
    first = extracting().start()
    before = (session / "session.json").read_bytes()
    second = manager(cfg)
    assert second.list() == [] and (session / "session.json").read_bytes() == before
    with pytest.raises(capture.CaptureError) as err:
        second.discard(SID)
    assert err.value.status == 404 and (session / "frames" / "00000.jpg").read_bytes() == b"new frame"
    first.finish()
    assert [(s["sid"], s["state"], s["n"]) for s in second.list()] == [(SID, "done", 1)]
    assert [(s["sid"], s["state"], s["n"]) for s in first.man.list()] == [(SID, "done", 1)]


def test_a_video_both_servers_know_is_refused_while_one_of_them_extracts(cfg, session, extracting):
    """쉬고 있을 때 두 서버가 다 읽은 영상 — 한쪽이 다시 뽑는 동안 다른 쪽의 닫기·넣기·다시 뽑기는 409 이고 아무것도 안 바꾼다."""
    first, second = extracting(), manager(cfg)
    first.start()
    before = (session / "session.json").read_bytes()
    for what in (lambda: second.discard(SID), lambda: second.start_extract(SID, 1.0),
                 lambda: second.commit(SID, "cam-01", "2026-11-10 12:00:00", [0])):
        with pytest.raises(capture.CaptureError) as err:
            what()
        assert err.value.status == 409 and "다른 검수 서버" in str(err.value)
    assert (session / "session.json").read_bytes() == before and not cfg.unlabeled.exists()
    assert [p.name for p in (session / "frames").iterdir()] == ["00000.jpg"] and second.sessions[SID].state == "done"
    first.finish()
    assert second.discard(SID) is None                                    # 끝난 뒤에는 닫는다 — 잠금 파일도 남지 않는다
    assert list(session.parent.iterdir()) == []


def test_the_server_that_extracts_can_still_close_its_own_video(cfg, session, extracting):
    """잠금은 서버 사이의 것이다 — 제가 뽑는 중인 영상을 닫는 것은 전과 같다(뽑기를 멈추고 기다린 뒤 폴더째 지운다)."""
    first = extracting().start()
    assert first.man.discard(SID) is None
    assert list(session.parent.iterdir()) == [] and first.man.list() == []


@pytest.mark.parametrize("state, note", [("queued", "뽑기가 멈췄습니다"), ("extracting", "뽑기가 멈췄습니다"),
                                         ("committing", "넣는 도중 서버가 꺼졌습니다")])
def test_a_session_left_by_a_dead_server_is_still_recovered(cfg, session, state, note):
    """그 서버가 죽었으면 잠금도 풀려 있다 — 전처럼 '멈춤' 으로 되살린다. 잠금 파일이 남아 있어도 같다."""
    data = json.loads((session / "session.json").read_text(encoding="utf-8"))
    (session / "session.json").write_text(json.dumps({**data, "state": state}), encoding="utf-8")
    session.with_name(SID + capture.LOCK_SUFFIX).touch()
    [s] = manager(cfg).list()
    assert s["state"] == "stopped"
    saved = json.loads((session / "session.json").read_text(encoding="utf-8"))
    assert saved["state"] == "stopped" and note in saved["note"]


def test_a_disk_without_file_locks_still_captures(cfg, session, extracting, monkeypatch, capsys):
    """파일 잠금을 지원하지 않는 디스크 — 잠금 없이 전처럼 한다(알리기만)."""
    from contextlib import contextmanager

    @contextmanager
    def unsupported(lock, busy):
        raise OSError(38, "잠금을 지원하지 않는다")
        yield

    monkeypatch.setattr(capture, "hold", unsupported)
    first = extracting().start()
    first.finish()
    assert first.man.sessions[SID].state == "done" and "잠금 없이" in capsys.readouterr().out
    assert first.man.discard(SID) is None and not session.exists()


def test_a_lock_file_left_without_its_session_is_cleared_on_start(cfg, session):
    left = session.with_name("20261116_090000_ffff" + capture.LOCK_SUFFIX)
    mine, other = session.with_name(SID + capture.LOCK_SUFFIX), session.parent / "note.lock"
    for p in (left, mine, other):
        p.touch()
    manager(cfg)
    assert not left.exists() and mine.exists() and other.exists()        # 세션이 있는 것·모르는 이름은 그대로


@pytest.mark.parametrize("fail", [ModuleNotFoundError("cv2"), OSError(28, "디스크가 찼다")], ids=["no_cv2", "disk"])
def test_a_video_check_that_fails_unexpectedly_clears_the_session(cfg, store, monkeypatch, fail):
    """P2-11 — 올린 영상을 확인(finish_upload)하다 못 연 영상(415)이 아닌 예외가 나면 세션이 '올리는 중' 으로 남아, 화면의 닫기(force
    없이)도 409 로 거절했고 영상 사본이 디스크에 남았다. 이제 어떻게 멈추든 세션을 치우고 500 으로 알린다."""
    import asyncio

    from fastapi import HTTPException

    from autolabel.server import create_app
    from helpers import StreamBody, post_endpoint

    def broken(self, s, written, sha1):
        raise fail

    monkeypatch.setattr(CaptureManager, "_finish_upload", broken)
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")
    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    fn = post_endpoint(app, "/api/capture/upload")
    with pytest.raises(HTTPException) as err:
        asyncio.run(fn(StreamBody([b"x" * 60] * 2), name="clip.mp4", size=120))
    assert err.value.status_code == 500 and "확인하지 못했습니다" in err.value.detail
    root = cfg.db.parent / "capture"
    assert not root.exists() or not list(root.iterdir())
