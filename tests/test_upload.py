"""웹 이미지 올리기 (upload.py·server 의 /api/upload, 2026-11-23 — 작업 배치의 '＋ 이미지 넣기').

브라우저가 고른 이미지를 임시 폴더에 받아 두었다가 '넣기' 때만 `unlabeled/<카메라>/up<시각>/` 로 옮겨 스캔한다. 지키는 것:

- **넣기 전에는 unlabeled/ 에 아무것도 없다** — 올리다 만 묶음이 폴더 스캔에 걸려 엉뚱한 배치·출처로 들어가지 않는다.
- **출처(카메라) 없이는 넣지 않는다** — 등록 안 된 카메라는 파일을 받기 전에 거절하고, 카메라를 비우면 이 묶음용 카메라를
  등록한다(`vid-NN`). 한 장도 못 넣으면 그 등록을 되돌린다.
- **올린 이름을 그대로 경로로 쓰지 않는다** — 경로 조각·Windows 가 못 쓰는 글자를 떼고 세션 폴더 안에만 쓴다.
- 이미지가 아닌 것·열리지 않는 것·크기가 다른 것은 받지 않는다. 내용이 이미 있는 이미지와 같은 파일은 옮기지 않는다.
- 넣은 파일이 작업 배치 하나가 된다(이름을 줬으면 그 이름으로).

그림은 작은 JPEG 을 메모리에서 만들어 보낸다. 장소 이름은 지어낸 것이다.
"""

from __future__ import annotations

import asyncio
import io
import os
import shutil
import sqlite3
import time
from pathlib import Path

import pytest
from PIL import Image

from autolabel import upload
from autolabel.provenance import load_cameras
from autolabel.upload import UploadError, UploadManager, clean_name
from helpers import StreamBody, post_endpoint

ORIGIN = "http://127.0.0.1:7860"
CAMERAS = """\
cameras:
  cam-01:
    kind: cctv
    place: 시험 장소 A
"""


def jpeg(shade: int, size=(64, 36)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (shade, 255 - shade, shade // 2)).save(buf, "JPEG", quality=90)
    return buf.getvalue()


@pytest.fixture
def cams(cfg):
    cfg.cameras.write_text(CAMERAS, encoding="utf-8")


@pytest.fixture
def client(cfg, store, cams):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def send(client, sid: str, name: str, data: bytes, size: int | None = -1):
    q = {"name": name}
    if size != -1:
        if size is not None:
            q["size"] = size
    else:
        q["size"] = len(data)
    return client.post(f"/api/upload/{sid}/file", params=q, content=data)


def begin(client, camera="cam-01", name=None) -> str:
    r = client.post("/api/upload", json={"camera": camera, "name": name})
    assert r.status_code == 200, r.text
    return r.json()["sid"]


def images(store) -> list[dict]:
    with store.connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT id, path, name, status, source, camera, work_batch, width, height FROM images ORDER BY id")]


# ================================================================= 이름 다듬기

@pytest.mark.parametrize("sent, kept", [
    ("a.jpg", "a.jpg"),
    ("IMG_0001.JPG", "IMG_0001.JPG"),                        # 확장자 대소문자는 그대로 둔다(스캔이 가리지 않는다)
    ("폴더/하위/프레임 1.png", "프레임 1.png"),               # 폴더째 올리면 브라우저가 경로를 준다
    ("..\\..\\Windows\\evil.jpg", "evil.jpg"),
    ("../../etc/passwd.jpg", "passwd.jpg"),
    ("C:\\Users\\x\\b.webp", "b.webp"),
    ('a<b>:"c|d?e*.jpg', "a_b___c_d_e_.jpg"),                # Windows 가 파일 이름에 못 쓰는 글자
    ("tab\tname\x00.jpg", "tab_name_.jpg"),
    ("  spaced .jpg", "spaced.jpg"),
    ("trailing.. .jpeg. ", "trailing.jpeg"),
    ("CON.jpg", "_CON.jpg"),                                 # Windows 의 장치 이름
    ("hw-01_20261123_120000_000.jpg", "hw-01_20261123_120000_000.jpg"),     # 이름의 시각은 건드리지 않는다
    ("한글.jpg", "한글.jpg"),         # macOS 가 자모로 풀어 준 이름 — NFC 로 모은다
])
def test_names_are_cleaned(sent, kept):
    assert clean_name(sent) == kept


@pytest.mark.parametrize("sent", ["notes.txt", "noext", "", ".jpg.exe", "a.heic", "a.jpg/", "movie.mp4", "x.svg", "a."])
def test_other_formats_are_refused(sent):
    with pytest.raises(UploadError) as err:
        clean_name(sent)
    assert err.value.status == 415


def test_a_name_made_only_of_an_extension_still_gets_a_stem():
    assert clean_name(".jpg") == "image.jpg" and clean_name("...jpg") == "image.jpg"
    assert len(clean_name("가" * 400 + ".jpg")) == upload.NAME_MAX + 4


# ================================================================= 받기

def test_files_wait_outside_unlabeled_until_commit(client, cfg, store):
    sid = begin(client)
    for i, name in enumerate(["a.jpg", "b.jpg"]):
        r = send(client, sid, name, jpeg(10 + i))
        assert r.status_code == 200 and r.json()["name"] == name and (r.json()["width"], r.json()["height"]) == (64, 36)
    staged = sorted(p.name for p in (cfg.db.parent / "upload" / sid / "files").iterdir())
    assert staged == ["a.jpg", "b.jpg"]
    assert not cfg.unlabeled.exists() or not any(cfg.unlabeled.rglob("*.jpg"))      # 아직 아무것도 안 갔다
    assert images(store) == [] and store.list_work_batches() == []
    got = client.get("/api/upload").json()
    assert [(s["sid"], s["n"], s["camera"], s["state"]) for s in got["sessions"]] == [(sid, 2, "cam-01", "open")]
    assert ".jpg" in got["limits"]["exts"] and got["limits"]["max_files"] == upload.MAX_FILES


def test_bad_files_are_refused_one_by_one(client, cfg):
    sid = begin(client)
    assert send(client, sid, "notes.txt", b"hello").status_code == 415
    r = send(client, sid, "broken.jpg", b"this is not a jpeg at all")
    assert r.status_code == 415 and "읽을 수 없습니다" in r.json()["detail"]
    assert send(client, sid, "short.jpg", jpeg(10), size=len(jpeg(10)) + 5).status_code == 400    # 받은 크기가 다르다
    assert send(client, sid, "empty.jpg", b"", size=0).status_code == 400
    assert send(client, sid, "huge.jpg", jpeg(10), size=upload.MAX_FILE_BYTES + 1).status_code == 413
    assert send(client, sid, "ok.jpg", jpeg(20)).status_code == 200
    files = cfg.db.parent / "upload" / sid / "files"
    assert sorted(p.name for p in files.iterdir()) == ["ok.jpg"]                    # 거절한 것은 남기지 않는다
    assert client.post(f"/api/upload/{sid}/file", params={"name": "x.jpg"}, content=jpeg(30)).status_code == 200   # 크기를 안 줘도 받는다


def test_an_uploaded_name_never_leaves_the_session_folder(client, cfg):
    sid = begin(client)
    for i, name in enumerate(["../../../evil.jpg", "..\\..\\evil2.jpg", "C:\\Windows\\evil3.jpg", "/etc/evil4.jpg"]):
        assert send(client, sid, name, jpeg(10 + i)).status_code == 200
    root = cfg.db.parent / "upload" / sid / "files"
    assert sorted(p.name for p in root.iterdir()) == ["evil.jpg", "evil2.jpg", "evil3.jpg", "evil4.jpg"]
    everything = [p for p in cfg.db.parent.rglob("evil*")]
    assert all(root in p.parents for p in everything)
    # 세션 번호도 정해진 꼴만 받는다
    for bad in ("20261123", "abc", "20261123_101500_ZZZZ", "20261123_101500_ab12x"):
        assert client.post(f"/api/upload/{bad}/file", params={"name": "a.jpg"}, content=jpeg(1)).status_code == 404
        assert client.post(f"/api/upload/{bad}/commit").status_code == 404
        assert client.delete(f"/api/upload/{bad}").status_code == 404
    # 빗금을 숨겨 보낸 번호(%2F)는 경로가 달라져 이 주소에 닿지도 않는다 — 어느 쪽이든 받지 않는다
    assert client.post("/api/upload/..%2F..%2Fx/file", params={"name": "a.jpg"}, content=jpeg(1)).status_code in (404, 405)
    assert sorted(p.name for p in cfg.db.parent.rglob("a.jpg")) == []


def test_the_same_name_twice_in_one_bundle_gets_a_number(client, cfg):
    """폴더째 올리면 다른 하위 폴더의 같은 이름이 온다 — 덮지 않고 번호를 붙인다."""
    sid = begin(client)
    names = [send(client, sid, n, jpeg(10 + i)).json()["name"] for i, n in enumerate(["x/frame.jpg", "y/frame.jpg", "z/FRAME.JPG"])]
    assert names == ["frame.jpg", "frame_2.jpg", "FRAME_3.JPG"]                     # Windows 는 대소문자를 가리지 않는다


# ================================================================= 넣기

def test_commit_moves_the_files_and_makes_one_batch(client, cfg, store):
    sid = begin(client, name="  현장 사진  ")
    for i, name in enumerate(["a.jpg", "b.jpg", "hw_20261123_120000_000.jpg"]):
        assert send(client, sid, name, jpeg(10 + i)).status_code == 200
    r = client.post(f"/api/upload/{sid}/commit")
    assert r.status_code == 200, r.text
    out = r.json()
    main = out["work"]["main"]
    assert (out["camera"], out["auto"], out["moved"], out["duplicates"], out["registered"], main["n"]) == ("cam-01", None, 3, 0, 3, 3)
    dest = cfg.unlabeled / "cam-01" / f"up{sid}"
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "b.jpg", "hw_20261123_120000_000.jpg"]
    assert not (cfg.db.parent / "upload" / sid).exists()                            # 넣으면 임시 폴더를 지운다
    got = images(store)
    assert {(im["status"], im["source"], im["camera"], im["work_batch"], im["width"]) for im in got} == {
        ("unlabeled", "collected", "cam-01", main["id"], 64)}
    assert all(Path(im["path"]).parent == dest.resolve() for im in got)
    (b,) = store.list_work_batches()
    assert (b["id"], b["kind"], b["name"], b["hold"], b["counts"]["unlabeled"]) == (main["id"], "upload", "현장 사진", False, 3)
    with store.connect() as con:                                                    # 이름의 시각은 촬영 시각으로 읽힌다
        when = con.execute("SELECT captured_at FROM images WHERE name LIKE 'hw_%'").fetchone()[0]
    assert when.startswith("2026-11-23T12:00:00")
    assert client.post(f"/api/upload/{sid}/commit").status_code == 404              # 넣은 묶음은 없어졌다
    assert client.get("/api/upload").json()["sessions"] == []


def test_one_image_is_a_bundle_too(client, store):
    sid = begin(client)
    send(client, sid, "single.jpg", jpeg(10))
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert out["work"]["main"]["n"] == 1 and len(images(store)) == 1


def test_a_camera_is_required_and_must_be_registered(client, cfg, store):
    r = client.post("/api/upload", json={"camera": "cam-99"})
    assert r.status_code == 400 and "cam-99" in r.json()["detail"]
    assert not (cfg.db.parent / "upload").exists() or not any((cfg.db.parent / "upload").iterdir())
    assert client.post("/api/upload", json={"camera": "cam-01", "name": "가" * 61}).status_code == 400
    # 받는 사이 그 카메라가 등록에서 빠졌다 — 넣지 않는다(파일은 임시 폴더에 그대로)
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    cfg.cameras.write_text("cameras:\n  cam-02:\n    kind: cctv\n    place: 시험 장소 B\n", encoding="utf-8")
    r = client.post(f"/api/upload/{sid}/commit")
    assert r.status_code == 400 and "그사이 지워졌습니다" in r.json()["detail"]
    assert images(store) == [] and not cfg.unlabeled.exists()
    assert (cfg.db.parent / "upload" / sid / "files" / "a.jpg").exists()
    assert client.delete(f"/api/upload/{sid}").json() == {"ok": True, "left": None}
    assert not (cfg.db.parent / "upload" / sid).exists()


def test_a_bundle_follows_its_camera_when_the_key_is_renamed(client, cfg, store):
    """카메라 키를 바꾸면 넣기 전인 묶음도 새 키로 간다 (2026-11-27, Gemini 리뷰 묶음 8) — 전에는 영상 캡처 세션만 따라가고
    올리기 묶음은 옛 키로 남아, 넣을 때 '그사이 지워졌습니다'(400)로 막혔다(묶음의 카메라를 바꾸는 길은 없다)."""
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    r = client.put("/api/cameras/cam-01", json={"new_key": "cam-07"})
    assert r.status_code == 200 and r.json()["key"] == "cam-07", r.text
    assert [s["camera"] for s in client.get("/api/upload").json()["sessions"]] == ["cam-07"]
    done = client.post(f"/api/upload/{sid}/commit")
    assert done.status_code == 200, done.text
    assert [(im["name"], im["camera"]) for im in images(store)] == [("a.jpg", "cam-07")]


def test_a_camera_picked_by_a_waiting_bundle_cannot_be_removed(client, cfg, store):
    """등록을 지우면 그 묶음은 넣을 수 없다 — 묶음을 넣거나 버리기 전에는 지우기를 막는다(409, 아무것도 안 지움)."""
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    before = cfg.cameras.read_bytes()
    r = client.post("/api/cameras/remove", json={"keys": ["cam-01"]})
    assert r.status_code == 409 and "cam-01(1묶음)" in r.json()["detail"]
    assert cfg.cameras.read_bytes() == before
    assert client.delete(f"/api/upload/{sid}").status_code == 200          # 버리면 지울 수 있다
    assert client.post("/api/cameras/remove", json={"keys": ["cam-01"]}).json()["removed"] == ["cam-01"]


def test_without_a_camera_one_is_registered_for_the_bundle(client, cfg, store):
    """카메라를 모르면 비워 둔다 — 이 묶음용 카메라를 다음 번호로 등록해 넣는다(분할이 카메라째라 출처 없이는 넣지 않는다)."""
    sid = begin(client, camera=None)
    assert "vid-01" not in load_cameras(cfg.cameras)                                # 등록은 넣을 때 한다
    send(client, sid, "first.jpg", jpeg(10))
    send(client, sid, "second.jpg", jpeg(20))
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert (out["camera"], out["auto"], out["moved"]) == ("vid-01", "new", 2)
    cam = load_cameras(cfg.cameras)["vid-01"]
    assert cam.kind == "cctv" and cam.place == "모름 — 이미지 묶음 first.jpg 외 1장"
    assert {im["camera"] for im in images(store)} == {"vid-01"}
    assert "cam-01" in load_cameras(cfg.cameras)                                    # 있던 등록은 그대로
    # 다음 묶음은 다음 번호
    sid = begin(client, camera="")
    send(client, sid, "third.jpg", jpeg(30))
    assert client.post(f"/api/upload/{sid}/commit").json()["camera"] == "vid-02"


def test_a_discarded_bundle_leaves_no_camera_and_no_files(client, cfg, store):
    sid = begin(client, camera=None)
    send(client, sid, "a.jpg", jpeg(10))
    assert client.delete(f"/api/upload/{sid}").status_code == 200
    assert list(load_cameras(cfg.cameras)) == ["cam-01"] and images(store) == []
    assert not cfg.unlabeled.exists() and client.delete(f"/api/upload/{sid}").status_code == 404


def test_files_already_in_the_data_are_not_moved(client, cfg, store):
    """내용(바이트)이 이미 있는 이미지와 같은 파일 — 옮기지 않는다. 옮긴 뒤에 스캔이 막으면 등록 안 된 사본이 unlabeled/ 에
    남아 스캔할 때마다 '중복' 으로 다시 뜬다."""
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    first = client.post(f"/api/upload/{sid}/commit").json()
    old = images(store)[0]

    sid = begin(client)
    send(client, sid, "again.jpg", jpeg(10))                 # 같은 그림, 다른 이름
    send(client, sid, "new.jpg", jpeg(20))
    send(client, sid, "new_copy.jpg", jpeg(20))              # 같은 묶음 안의 같은 그림
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert (out["moved"], out["duplicates"], out["registered"]) == (1, 2, 1)
    dups = {d["name"]: d["same_as"] for d in out["duplicate_names"]}
    assert dups == {"again.jpg": old["id"], "new_copy.jpg": None}
    on_disk = sorted(p.name for p in cfg.unlabeled.rglob("*.jpg"))
    assert on_disk == ["a.jpg", "new.jpg"]                                          # 겹친 둘은 unlabeled 로 가지 않았다
    assert out["work"]["main"]["id"] != first["work"]["main"]["id"]

    # 전부 이미 있는 그림이면 옮길 것도, 만들 배치도, 등록할 카메라도 없다
    sid = begin(client, camera=None)
    send(client, sid, "same.jpg", jpeg(10))
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert (out["moved"], out["duplicates"], out["camera"], out["auto"]) == (0, 1, None, None)
    assert "work" not in out and len(store.list_work_batches()) == 2 and list(load_cameras(cfg.cameras)) == ["cam-01"]
    assert not (cfg.db.parent / "upload" / sid).exists()


def test_an_empty_bundle_is_not_committed(client):
    sid = begin(client)
    assert client.post(f"/api/upload/{sid}/commit").status_code == 400
    assert client.delete(f"/api/upload/{sid}").status_code == 200


def test_nothing_is_added_while_files_are_being_tidied(client, cfg, store, monkeypatch):
    """정리·휴지통 비우기가 도는 동안은 넣지 않는다(파일을 옮기는 중이다 — 영상 캡처의 넣기와 같은 약속)."""
    import threading

    started, release = threading.Event(), threading.Event()

    def slow_tidy(*args, **kwargs):
        started.set()
        release.wait(10)
        raise RuntimeError("시험용 정리 — 아무것도 하지 않는다")

    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    monkeypatch.setattr("autolabel.server.tidy_approved", slow_tidy)
    job = client.post("/api/jobs/tidy").json()
    try:
        assert started.wait(5)
        r = client.post(f"/api/upload/{sid}/commit")
        assert r.status_code == 409 and "정리" in r.json()["detail"]
        assert client.post("/api/upload", json={"camera": "cam-01"}).status_code == 409   # 새 묶음도 시작하지 않는다
        assert images(store) == [] and not cfg.unlabeled.exists()
    finally:
        release.set()
    for _ in range(300):
        if client.get(f"/api/jobs/{job['id']}").json()["status"] != "running":
            break
        threading.Event().wait(0.02)
    assert client.post(f"/api/upload/{sid}/commit").json()["moved"] == 1              # 끝난 뒤에는 들어간다


def test_tidying_does_not_start_while_a_bundle_is_being_added(client, cfg, store, monkeypatch):
    """반대 방향도 막는다 (2026-12-09 Gemini 묶음 15 P2-2) — 넣는 중(넣기 잠금을 쥔 동안)에는 정리·휴지통 비우기를 시작하지 않는다(409).
    전에는 넣기만 정리를 보고 막혀서, 넣는 중에 누른 정리는 그대로 돌아 넣기의 중복 검사·스캔이 정리가 옮기는 파일을 읽었다."""
    import threading

    reached, release = threading.Event(), threading.Event()
    real = UploadManager._duplicates

    def slow(self, *args, **kwargs):                           # 넣기가 잠금을 쥔 채 중복을 보는 자리에서 멈춘다
        reached.set()
        release.wait(10)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(UploadManager, "_duplicates", slow)    # 서버는 제 관리자를 만든다 — 클래스에 건다
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    got: dict = {}
    t = threading.Thread(target=lambda: got.update(r=client.post(f"/api/upload/{sid}/commit")), daemon=True)
    t.start()
    try:
        assert reached.wait(5)
        for kind in ("tidy", "purge"):                         # 휴지통 비우기는 확인창이 본 장의 목록을 싣는다(2차 리뷰 P1-01)
            r = client.post(f"/api/jobs/{kind}", json={"items": [{"id": 1, "rev": 1}]} if kind == "purge" else None)
            assert r.status_code == 409 and "넣기" in r.json()["detail"], r.text
    finally:
        release.set()
        t.join(10)
    assert got["r"].status_code == 200 and got["r"].json()["moved"] == 1
    assert client.post("/api/jobs/tidy").status_code == 200                           # 넣기가 끝난 뒤에는 시작한다


def test_a_camera_removed_while_a_bundle_starts_does_not_leave_the_bundle_without_one(client, cfg, monkeypatch):
    """묶음 시작의 카메라 확인과 등록은 넣기 잠금 안에서 한다 (2026-12-09 Gemini 묶음 15 P2-3) — 카메라 지우기도 그 잠금을 쥐고
    '골라 둔 묶음' 을 보므로, 확인과 등록 사이에 끼지 못하고 등록된 묶음을 보고 막힌다(409). 전에는 그 사이에 지우기가 끝나
    지워진 카메라를 든 묶음이 생겼고, 파일을 다 올린 뒤 넣기에서야 '그사이 지워졌습니다' 로 깨졌다."""
    import threading

    real = UploadManager._cameras
    fired: dict = {}

    def checking(self):
        if not fired:                                          # 묶음 시작의 카메라 확인 — 그 사이에 지우기를 보낸다
            t = threading.Thread(target=lambda: fired.update(r=client.post("/api/cameras/remove",
                                                                             json={"keys": ["cam-01"]})), daemon=True)
            fired["t"] = t
            t.start()
            t.join(0.5)                                        # 고친 뒤에는 넣기 잠금에서 기다린다 — 끝나지 않는다
        return real(self)

    monkeypatch.setattr(UploadManager, "_cameras", checking)
    sid = begin(client)
    fired["t"].join(10)
    assert fired["r"].status_code == 409 and "묶음" in fired["r"].json()["detail"], fired["r"].text
    assert "cam-01" in load_cameras(cfg.cameras)
    send(client, sid, "a.jpg", jpeg(10))
    assert client.post(f"/api/upload/{sid}/commit").json()["moved"] == 1


# ================================================================= 관리자 (서버 없이)

def manager(cfg, asked: list | None = None, **kw) -> UploadManager:
    def ingest(mine=None, note=None, name=None):
        if asked is not None:
            asked.append((sorted(p.name for p in mine), note, name))
        raise RuntimeError("시험에서는 스캔하지 않는다")      # commit 은 scan_error 로 적고 계속한다(파일은 이미 옮겼다)

    return UploadManager(cfg, ingest=ingest, **kw)


def stage(man: UploadManager, sid: str, name: str, data: bytes) -> str:
    s, path, final = man.reserve(sid, name, len(data))
    path.write_bytes(data)
    man.accept(s, path, len(data), len(data))
    return final


def age(folder: Path, seconds: float) -> None:
    """세션 폴더와 그 안 전부의 수정 시각을 seconds 만큼 옛날로."""
    old = time.time() - seconds
    for p in [*folder.rglob("*"), folder]:
        os.utime(p, (old, old))


def test_starting_the_server_clears_bundles_that_were_never_added(cfg, cams):
    """서버를 다시 켜면 넣지 않은 묶음 가운데 오래 손대지 않은 것은 지운다 — 사본일 뿐이다. 그 이름 꼴의 폴더만 지운다."""
    root = cfg.db.parent / "upload"
    (root / "20261123_101500_ab12" / "files").mkdir(parents=True)
    (root / "20261123_101500_ab12" / "files" / "a.jpg").write_bytes(jpeg(10))
    age(root / "20261123_101500_ab12", upload.STALE_S + 60)
    (root / "내 폴더").mkdir()
    (root / "내 폴더" / "keep.jpg").write_bytes(jpeg(20))
    age(root / "내 폴더", upload.STALE_S + 60)
    man = manager(cfg)
    assert not (root / "20261123_101500_ab12").exists() and (root / "내 폴더" / "keep.jpg").exists()
    assert man.list() == []


def test_a_second_server_leaves_a_bundle_another_server_is_receiving(cfg, cams):
    """2026-12-18 2차 리뷰 P2-08 — 같은 DB 폴더를 쓰는 서버를 하나 더 켜면(프로젝트 하나만 띄운 서버 + 여러 프로젝트 서버) 첫 서버가 받는 중인
    묶음의 폴더까지 지웠고, 첫 서버의 넣기는 '받은 파일이 없어 건너뜀' 만 남긴 채 성공처럼 끝났다. 이제 최근 묶음은 두고, 그래도 폴더가
    사라진 넣기는 오류로 알린다(아무것도 넣지 않았고 묶음은 버릴 수 있게 남는다). 파일을 받는 동안 손댄 때가 새로워진다."""
    first = manager(cfg)
    sid = first.begin("cam-01")["sid"]
    stage(first, sid, "a.jpg", jpeg(10))
    age(first.get(sid).dir, upload.STALE_S - 600)                 # 다섯 시간 넘게 열어 두었다가
    stage(first, sid, "b.jpg", jpeg(20))                           # 방금 한 장 더 받았다
    manager(cfg)                                                    # 둘째 서버가 켜졌다
    assert sorted(p.name for p in first.get(sid).files_dir.iterdir()) == ["a.jpg", "b.jpg"]
    assert first.commit(sid)["moved"] == 2

    sid = first.begin("cam-01")["sid"]
    stage(first, sid, "c.jpg", jpeg(30))
    shutil.rmtree(first.get(sid).dir)                               # 그래도 밖에서 지워졌으면
    with pytest.raises(UploadError) as err:
        first.commit(sid)
    assert err.value.status == 409 and "임시 폴더" in str(err.value)
    assert first.get(sid).state == "open"
    assert not (cfg.unlabeled / "cam-01" / upload._bundle_dir(sid)).exists()
    first.discard(sid)


def test_a_move_that_stops_halfway_can_be_finished_by_committing_again(cfg, cams, monkeypatch):
    """옮기다 멈췄다(디스크·권한) — 묶음은 열린 채로 남고, 다시 넣으면 남은 것만 옮기며 앞에서 옮긴 것도 같은 배치로 넘긴다."""
    asked: list = []
    man = manager(cfg, asked)
    sid = man.begin("cam-01", "묶음")["sid"]
    for i, name in enumerate(["a.jpg", "b.jpg", "c.jpg"]):
        stage(man, sid, name, jpeg(10 + i))
    real, moved = upload._rename, []

    def failing(src, dst):
        if len(moved) == 1:
            raise PermissionError("다른 프로그램이 쓰는 중")
        real(src, dst)
        moved.append(dst)

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError) as err:
        man.commit(sid)
    assert err.value.status == 500 and "1장을 옮긴 뒤 멈췄습니다" in str(err.value)
    assert man.get(sid).state == "open" and asked == []                             # 스캔은 부르지 않았다
    dest = cfg.unlabeled / "cam-01" / f"up{sid}"
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg"]

    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)
    assert (out["moved"], out["missing"], out["exists"]) == (2, 0, 0) and "scan_error" in out
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "b.jpg", "c.jpg"]
    assert asked == [(["a.jpg", "b.jpg", "c.jpg"], "이미지 3장", "묶음")]            # 앞에서 옮긴 a 도 이번 묶음의 파일이다
    assert not (cfg.db.parent / "upload" / sid).exists()


def test_a_duplicate_skipped_before_a_halted_move_stays_out_when_committing_again(cfg, cams, monkeypatch):
    """옮기다 멈춘 넣기를 다시 할 때는 앞에서 옮긴 그림도 중복 비교에 든다 (2026-11-29, GPT-6.2 Astra 리뷰). 전에는 임시 폴더에
    남은 파일만 견주어, 첫 넣기에서 a 와 같다고 건너뛴 b 가 다시 넣을 때는 짝(이미 옮긴 a)을 못 찾고 unlabeled 로 갔다
    (결과도 duplicates 0)."""
    asked: list = []
    man = manager(cfg, asked, dup_rows=lambda: [])
    sid = man.begin("cam-01", "묶음")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    stage(man, sid, "b.jpg", jpeg(10))                                              # a 와 바이트까지 같은 그림
    stage(man, sid, "c.jpg", jpeg(20))
    real, moved = upload._rename, []

    def failing(src, dst):
        if moved:
            raise PermissionError("다른 프로그램이 쓰는 중")
        real(src, dst)
        moved.append(dst)

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError):
        man.commit(sid)                                                             # a 를 옮긴 뒤 c 에서 멈춤
    dest = cfg.unlabeled / "cam-01" / f"up{sid}"
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg"]

    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)
    assert (out["moved"], out["duplicates"]) == (1, 1)
    assert out["duplicate_names"] == [{"name": "b.jpg", "same_as": None}]
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "c.jpg"]             # b 는 unlabeled 로 가지 않았다
    assert asked == [(["a.jpg", "c.jpg"], "이미지 2장", "묶음")]


def test_an_auto_camera_is_taken_back_when_nothing_could_be_moved(cfg, cams, monkeypatch):
    man = manager(cfg)
    sid = man.begin(None)["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    real = upload._rename

    def failing(src, dst):
        raise PermissionError("다른 프로그램이 쓰는 중")

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError):
        man.commit(sid)
    assert list(load_cameras(cfg.cameras)) == ["cam-01"]                            # 빈 등록을 남기지 않는다
    assert man.get(sid).state == "open" and man.get(sid).camera is None
    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)                                                           # 다시 넣으면 새로 등록한다
    assert out["auto"] == "new" and out["moved"] == 1 and out["camera"] in load_cameras(cfg.cameras)


def test_an_auto_camera_move_that_stops_halfway_is_finished_under_the_same_key(cfg, cams, monkeypatch):
    """자동 vid-NN 으로 한 장이라도 옮긴 뒤 멈췄으면, 다시 넣을 때 같은 키로 남은 것을 옮기고 앞에서 옮긴 것도 넘긴다
    (2026-11-29 — 전에는 다시 넣을 때 다음 번호를 또 등록해 앞에서 옮긴 그림이 스캔에서 빠지고 'missing' 으로 셌다)."""
    asked: list = []
    man = manager(cfg, asked)
    sid = man.begin(None, "묶음")["sid"]
    for i, name in enumerate(["a.jpg", "b.jpg"]):
        stage(man, sid, name, jpeg(10 + i))
    real, moved = upload._rename, []

    def failing(src, dst):
        if moved:
            raise PermissionError("다른 프로그램이 쓰는 중")
        real(src, dst)
        moved.append(dst)

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError):
        man.commit(sid)
    auto = man.get(sid).camera
    assert auto is not None and auto.startswith("vid-") and auto in load_cameras(cfg.cameras)
    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)
    assert (out["camera"], out["auto"], out["moved"], out["missing"]) == (auto, None, 1, 0)   # 이번 넣기는 등록하지 않았다
    assert asked == [(["a.jpg", "b.jpg"], "이미지 2장", "묶음")]
    assert sorted(load_cameras(cfg.cameras)) == ["cam-01", auto]                    # 번호를 또 쓰지 않았다
    assert sorted(p.name for p in (cfg.unlabeled / auto).rglob("*.jpg")) == ["a.jpg", "b.jpg"]


def test_a_bundle_has_a_size_limit(cfg, cams, monkeypatch):
    monkeypatch.setattr(upload, "MAX_FILES", 2)
    man = manager(cfg)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    stage(man, sid, "b.jpg", jpeg(20))
    with pytest.raises(UploadError) as err:
        man.reserve(sid, "c.jpg", 10)
    assert err.value.status == 413


def test_a_closed_bundle_takes_no_more_files(cfg, cams):
    man = manager(cfg)
    sid = man.begin("cam-01")["sid"]
    s, path, _ = man.reserve(sid, "late.jpg", 100)
    man.discard(sid)                                         # 쓰는 사이 버렸다
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(jpeg(10))
    with pytest.raises(UploadError) as err:
        man.accept(s, path, len(jpeg(10)), None)
    assert err.value.status == 409 and not path.exists()     # 늦게 온 파일은 남기지 않는다
    with pytest.raises(UploadError):
        man.reserve(sid, "x.jpg", 10)


def test_the_db_is_untouched_by_staging(cfg, store, cams):
    man = manager(cfg)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    con = sqlite3.connect(cfg.db)
    assert con.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM work_batches").fetchone()[0] == 0
    con.close()


# ================================================================= 받는 중인 파일과 넣기 (2026-11-25, Gemini 리뷰 묶음 6)

def test_a_bundle_is_not_committed_while_a_file_is_still_arriving(cfg, cams):
    """파일 하나를 아직 쓰는 중에 '넣기' 가 왔다 — 넣지 않는다(409). 고치기 전에는 다 받은 것만 옮기고 세션 폴더를 지워, 쓰던
    파일은 묶음에서 빠지고 그 요청은 409 로 끝났다."""
    asked: list = []
    man = manager(cfg, asked)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    s, path, _ = man.reserve(sid, "b.jpg", len(jpeg(20)))      # 자리를 잡고 쓰는 중
    assert man.get(sid).summary()["receiving"] == 1
    with pytest.raises(UploadError) as err:
        man.commit(sid)
    assert err.value.status == 409 and "받는 중인 파일이 1개" in str(err.value)
    assert man.get(sid).state == "open" and asked == []
    assert not (cfg.unlabeled / "cam-01").exists()             # 하나도 옮기지 않았다

    path.write_bytes(jpeg(20))
    man.accept(s, path, len(jpeg(20)), len(jpeg(20)))          # 다 받았다
    assert man.get(sid).summary()["receiving"] == 0
    out = man.commit(sid)
    assert out["moved"] == 2 and asked[0][0] == ["a.jpg", "b.jpg"]


def test_a_refused_upload_does_not_keep_the_bundle_from_being_committed(cfg, cams):
    """받다 만 파일(끊김·형식 오류)은 자리를 돌려준다 — '받는 중' 으로 남아 넣기를 막지 않는다."""
    man = manager(cfg)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    s, path, _ = man.reserve(sid, "cut.jpg", 100)
    man.reject(s, path)                                        # 올리기가 끊겼다
    s, path, _ = man.reserve(sid, "text.jpg", 5)
    path.write_bytes(b"hello")
    with pytest.raises(UploadError):
        man.accept(s, path, 5, 5)                              # 이미지가 아니다
    assert man.get(sid).summary()["receiving"] == 0
    assert man.commit(sid)["moved"] == 1


def test_a_file_that_finishes_just_before_the_commit_starts_is_in_it(cfg, cams):
    """넣기가 확인(정리 중인가·카메라)을 하는 사이에 다 받은 파일 — 받았다는 응답이 나갔으니 묶음에 든다. 고치기 전에는 넣을
    목록을 확인 **앞**에서 떠 두어 이 파일이 목록에 없었고, 세션 폴더와 함께 지워졌다."""
    asked: list = []
    armed: list = []                                           # 묶음을 시작할 때(begin)도 blocker 를 묻는다 — 넣기 때만 끼운다

    def blocker():
        if armed:                                              # 넣기의 첫 확인과 상태 바꾸기 사이
            stage(man, armed.pop(), "b.jpg", jpeg(20))
        return None

    man = manager(cfg, asked, blocker=blocker)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    armed.append(sid)
    out = man.commit(sid)
    assert out["moved"] == 2 and asked[0][0] == ["a.jpg", "b.jpg"]
    dest = cfg.unlabeled / "cam-01" / f"up{sid}"
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "b.jpg"]


def test_a_file_that_starts_arriving_just_before_the_commit_starts_stops_it(cfg, cams):
    armed: list = []

    def blocker():
        if armed:
            man.reserve(armed.pop(), "b.jpg", 100)             # 확인하는 사이 새 파일을 받기 시작했다
        return None

    man = manager(cfg, blocker=blocker)
    sid = man.begin("cam-01")["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    armed.append(sid)
    with pytest.raises(UploadError) as err:
        man.commit(sid)
    assert err.value.status == 409 and "받는 중" in str(err.value)
    assert man.get(sid).state == "open" and not (cfg.unlabeled / "cam-01").exists()


def test_a_file_turned_away_by_a_busy_bundle_gives_its_name_back(cfg, cams):
    """넣는 중인 묶음에 늦게 닿은 파일 — 지우고, 잡아 둔 이름도 돌려준다. 고치기 전에는 파일만 지워서, 넣기가 실패해 묶음이
    다시 열리면 그 이름이 예약된 채였다(같은 이름을 다시 올리면 `late_2.jpg` 가 됐다)."""
    man = manager(cfg)
    sid = man.begin("cam-01")["sid"]
    s, path, final = man.reserve(sid, "late.jpg", len(jpeg(10)))
    path.write_bytes(jpeg(10))
    s.state = "committing"                                     # 그사이 넣기가 시작됐다
    with pytest.raises(UploadError) as err:
        man.accept(s, path, len(jpeg(10)), len(jpeg(10)))
    assert err.value.status == 409 and not path.exists()
    assert not s.reserved and not s.inflight
    s.state = "open"                                           # 넣기가 실패해 묶음이 다시 열렸다
    assert man.reserve(sid, "late.jpg", 10)[2] == final == "late.jpg"


@pytest.mark.parametrize("fail", [RuntimeError("뜻밖의 오류"), asyncio.CancelledError()])
def test_an_upload_that_dies_midway_gives_its_place_back(client, fail):
    """받는 도중 요청이 취소되거나(서버를 끄는 중) 뜻밖의 오류가 났다 — 자리를 돌려준다. 안 돌려주면 그 이름이 '받는 중' 으로
    남아 이 묶음을 넣을 수 없다."""
    sid = begin(client)
    assert send(client, sid, "a.jpg", jpeg(10)).status_code == 200
    fn = post_endpoint(client.app, "/api/upload/{sid}/file")
    with pytest.raises(type(fail)):
        asyncio.run(fn(StreamBody([jpeg(20)[:100]], fail), sid=sid, name="b.jpg", size=len(jpeg(20))))
    bundle = client.get("/api/upload").json()["sessions"][0]
    assert (bundle["n"], bundle["receiving"]) == (1, 0)
    assert client.post(f"/api/upload/{sid}/commit").json()["moved"] == 1


# ================================================================= 키를 적어 준 새 카메라 (2026-11-29 사용자 요청)
# '자동(vid-NN)' 은 그대로 두고, 사람이 키를 적어 새 카메라를 만들어 넣는다. 영상 캡처의 '＋ 새로'(POST /api/cameras)와 같은 검사·
# 같은 등록(add_camera)이고, 등록은 자동 카메라처럼 넣을 때 한다(버린 묶음·한 장도 못 넣은 묶음은 빈 등록을 남기지 않는다).

NEW = {"key": "cam-02", "place": "시험 장소 B", "kind": "phone", "mount": "handheld", "tz": "KST"}


def begin_new(client, new=None, name=None):
    return client.post("/api/upload", json={"camera": None, "name": name, "new_camera": {**NEW, **(new or {})}})


def entry_lines(text: str, key: str) -> list[str]:
    """등록 파일에서 그 카메라의 줄(키 줄과 속성 줄) — 위에 붙는 '… 에서 등록' 주석은 뺀다."""
    lines = text.splitlines()
    i = lines.index(f"  {key}:")
    out = [lines[i]]
    for ln in lines[i + 1:]:
        if not ln.startswith("    "):
            break
        out.append(ln)
    return out


def test_a_typed_key_becomes_a_new_camera_when_the_bundle_is_added(client, cfg, store):
    """키를 적어 넣으면 넣을 때 그 키로 등록하고 그 카메라로 넣는다 — 영상 캡처의 '＋ 새로' 로 등록한 것과 같은 줄이다
    (같은 add_camera: 시간대 KST 는 +09:00 이라 적지 않고, split 은 비워 적는다). 넣기 전에는 등록하지 않는다."""
    r = begin_new(client, name="새 키 묶음")
    assert r.status_code == 200, r.text
    sid = r.json()["sid"]
    assert r.json()["new_camera"] == "cam-02" and r.json()["camera"] is None
    assert "cam-02" not in load_cameras(cfg.cameras)                                 # 등록은 넣을 때
    send(client, sid, "a.jpg", jpeg(10))
    send(client, sid, "b.jpg", jpeg(20))
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert (out["camera"], out["new_camera"], out["auto"], out["moved"]) == ("cam-02", "new", None, 2)
    cam = load_cameras(cfg.cameras)["cam-02"]
    assert (cam.kind, cam.place, cam.mount) == ("phone", "시험 장소 B", "handheld")
    assert {im["camera"] for im in images(store)} == {"cam-02"}
    assert all(Path(im["path"]).parent.parent.name == "cam-02" for im in images(store))
    assert out["work"]["main"]["n"] == 2
    text = cfg.cameras.read_text(encoding="utf-8")
    assert "검수 UI '이미지 넣기' 에서 등록" in text and text.startswith(CAMERAS)          # 있던 줄은 그대로, 끝에 덧붙였다
    assert list((cfg.db.parent / "backups").glob("cameras_*.yaml"))                    # 쓰기 전 파일
    # 영상 캡처의 '＋ 새로' 로 같은 칸을 등록한 줄과 같다
    r = client.post("/api/cameras", json={**NEW, "key": "cam-03"})
    assert r.status_code == 200, r.text
    text = cfg.cameras.read_text(encoding="utf-8")
    assert entry_lines(text, "cam-02")[1:] == entry_lines(text, "cam-03")[1:]
    assert "tz:" not in "\n".join(entry_lines(text, "cam-02")) and "    split:" in entry_lines(text, "cam-02")
    assert client.get("/api/upload").json()["sessions"] == []


@pytest.mark.parametrize("new, status, words", [
    ({"key": "Cam 2"}, 400, "영문 소문자"),
    ({"key": "ah-101"}, 400, "숫자 네 자리"),                     # AI Hub 키는 ah-NNNN 만(겹침 점검이 그 꼴만 본다)
    ({"key": "cam-01"}, 409, "이미 등록돼 있습니다"),             # 이미 있는 키 — 목록에서 고르면 된다
    ({"kind": "tv"}, 400, "kind"),
    ({"tz": "CST"}, 400, "뜻이 여럿"),
    ({"split": "holdout"}, 400, "split"),
])
def test_a_typed_key_is_checked_before_any_file_is_taken(client, cfg, new, status, words):
    """'＋ 새로' 와 같은 검사를 파일을 받기 전에 한다 — 틀린 키로 수천 장을 올린 뒤에야 막히지 않게. 묶음도 등록도 안 남는다."""
    before = cfg.cameras.read_bytes()
    r = begin_new(client, new)
    assert r.status_code == status and words in r.json()["detail"], r.text
    assert cfg.cameras.read_bytes() == before
    assert client.get("/api/upload").json()["sessions"] == []
    assert not (cfg.db.parent / "upload").exists() or not any((cfg.db.parent / "upload").iterdir())


def test_a_typed_key_needs_a_place_and_cannot_come_with_a_picked_camera(client):
    assert begin_new(client, {"place": ""}).status_code == 422                        # 장소는 '＋ 새로' 처럼 꼭
    r = client.post("/api/upload", json={"camera": "cam-01", "new_camera": NEW})
    assert r.status_code == 400 and "함께" in r.json()["detail"]


def test_an_aihub_key_in_the_right_shape_is_taken(client, cfg, store):
    """ah-NNNN 꼴이면 받는다 — 사람이 AI Hub 그림을 손으로 더 넣을 때(겹침 점검이 걸리는 꼴). 그림은 지어낸 JPEG 이다."""
    r = begin_new(client, {"key": "ah-0201", "kind": "dataset", "mount": "unknown", "tz": None})
    assert r.status_code == 200, r.text
    sid = r.json()["sid"]
    send(client, sid, "a.jpg", jpeg(10))
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert out["camera"] == "ah-0201" and load_cameras(cfg.cameras)["ah-0201"].kind == "dataset"


def test_a_key_that_unregistered_images_or_files_use_is_refused(client, cfg, store):
    """등록에는 없지만 DB 이미지나 카메라 폴더의 파일이 쓰는 키 — 그 이미지가 새 카메라 것으로 읽히니 막는다(409). 빈 폴더
    (카메라를 지우고 남은 것)는 막지 않는다."""
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    client.post(f"/api/upload/{sid}/commit")
    for p in cfg.unlabeled.rglob("*.jpg"):
        p.unlink()                                             # 폴더의 파일이 아니라 DB 이미지로 막히는지 보려고
    cfg.cameras.write_text("cameras:\n  cam-05:\n    kind: cctv\n    place: 시험 장소 E\n", encoding="utf-8")   # cam-01 등록만 빠졌다
    r = begin_new(client, {"key": "cam-01"})
    assert r.status_code == 409 and "DB 이미지" in r.json()["detail"]
    stray = cfg.unlabeled / "cam-08" / "x.jpg"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(jpeg(40))
    r = begin_new(client, {"key": "cam-08"})
    assert r.status_code == 409 and "파일이 있습니다" in r.json()["detail"]
    (cfg.unlabeled / "cam-09").mkdir()
    assert begin_new(client, {"key": "cam-09"}).status_code == 200


def test_two_waiting_bundles_cannot_claim_the_same_new_key(client):
    first = begin_new(client).json()["sid"]
    r = begin_new(client)
    assert r.status_code == 409 and "다른 묶음" in r.json()["detail"]
    client.delete(f"/api/upload/{first}")
    assert begin_new(client).status_code == 200                                         # 버리면 쓸 수 있다


def test_a_new_key_registered_meanwhile_stops_the_commit(client, cfg, store):
    """받는 사이 같은 키가 '＋ 새로' 로 등록됐다 — 장소가 다를 수 있으니 그 카메라에 넣지 않고 409(파일은 임시 폴더에 그대로)."""
    sid = begin_new(client).json()["sid"]
    send(client, sid, "a.jpg", jpeg(10))
    assert client.post("/api/cameras", json={"key": "cam-02", "place": "다른 장소", "kind": "cctv"}).status_code == 200
    r = client.post(f"/api/upload/{sid}/commit")
    assert r.status_code == 409 and "그사이" in r.json()["detail"]
    assert load_cameras(cfg.cameras)["cam-02"].place == "다른 장소" and images(store) == []
    assert (cfg.db.parent / "upload" / sid / "files" / "a.jpg").exists()
    assert client.get("/api/upload").json()["sessions"][0]["state"] == "open"            # 버릴 수 있다


def test_a_discarded_or_all_duplicate_bundle_registers_no_new_camera(client, cfg, store):
    sid = begin_new(client).json()["sid"]
    send(client, sid, "a.jpg", jpeg(10))
    client.delete(f"/api/upload/{sid}")
    assert "cam-02" not in load_cameras(cfg.cameras)
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    client.post(f"/api/upload/{sid}/commit")
    sid = begin_new(client).json()["sid"]
    send(client, sid, "same.jpg", jpeg(10))                                              # 이미 있는 그림뿐
    out = client.post(f"/api/upload/{sid}/commit").json()
    assert (out["moved"], out["camera"], out["new_camera"]) == (0, None, None)
    assert "cam-02" not in load_cameras(cfg.cameras)


def test_a_new_camera_is_taken_back_when_nothing_could_be_moved(cfg, cams, monkeypatch):
    man = manager(cfg)
    sid = man.begin(None, new_camera=NEW)["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    real = upload._rename

    def failing(src, dst):
        raise PermissionError("다른 프로그램이 쓰는 중")

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError):
        man.commit(sid)
    assert list(load_cameras(cfg.cameras)) == ["cam-01"]                                 # 빈 등록을 남기지 않는다
    assert man.get(sid).state == "open" and man.get(sid).camera is None
    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)                                                                # 다시 넣으면 새로 등록한다
    assert (out["camera"], out["new_camera"], out["moved"]) == ("cam-02", "new", 1)


def test_a_new_camera_move_that_stops_halfway_keeps_its_registration(cfg, cams, monkeypatch):
    """한 장이라도 옮긴 뒤 멈췄으면 등록은 남기고, 다시 넣을 때 같은 키를 또 등록하려다 막히지 않는다(남은 것만 옮긴다)."""
    asked: list = []
    man = manager(cfg, asked)
    sid = man.begin(None, new_camera=NEW)["sid"]
    for i, name in enumerate(["a.jpg", "b.jpg"]):
        stage(man, sid, name, jpeg(10 + i))
    real, moved = upload._rename, []

    def failing(src, dst):
        if moved:
            raise PermissionError("다른 프로그램이 쓰는 중")
        real(src, dst)
        moved.append(dst)

    monkeypatch.setattr(upload, "_rename", failing)
    with pytest.raises(UploadError):
        man.commit(sid)
    assert "cam-02" in load_cameras(cfg.cameras) and man.get(sid).camera == "cam-02"
    monkeypatch.setattr(upload, "_rename", real)
    out = man.commit(sid)
    assert (out["camera"], out["moved"], out["new_camera"]) == ("cam-02", 1, None)       # 이번 넣기는 등록하지 않았다
    assert asked == [(["a.jpg", "b.jpg"], "이미지 2장", None)]
    assert sorted(p.name for p in (cfg.unlabeled / "cam-02").rglob("*.jpg")) == ["a.jpg", "b.jpg"]


@pytest.mark.parametrize("new", [None, NEW], ids=["auto", "typed"])
def test_a_registration_that_could_not_be_taken_back_is_used_again(cfg, cams, monkeypatch, new):
    """한 장도 못 옮겼는데 등록 되돌리기도 실패했으면(cameras.yaml 을 못 씀) 묶음은 그 키를 그대로 들고 있다가 다시 넣을 때
    쓴다 (2026-11-29, GPT-6.2 Astra 리뷰). 전에는 되돌렸든 못 했든 키를 비워, 자동 카메라는 다음 번호를 또 등록했고(빈 등록이
    하나 남음) 적어 준 새 키는 같은 키를 또 등록하려다 409 로 막혔다. 들고 있는 동안은 그 카메라를 지울 수 없다(`using`)."""
    man = manager(cfg)
    sid = man.begin(None, new_camera=new)["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    real_rename, real_remove = upload._rename, upload.remove_cameras

    def failing(*args, **kwargs):
        raise PermissionError("다른 프로그램이 쓰는 중")

    monkeypatch.setattr(upload, "_rename", failing)
    monkeypatch.setattr(upload, "remove_cameras", failing)
    with pytest.raises(UploadError):
        man.commit(sid)
    key = man.get(sid).camera
    assert key is not None and key == (new["key"] if new else key) and key.startswith("cam-02" if new else "vid-")
    assert sorted(load_cameras(cfg.cameras)) == ["cam-01", key] and man.using([key]) == {key: 1}

    monkeypatch.setattr(upload, "_rename", real_rename)
    monkeypatch.setattr(upload, "remove_cameras", real_remove)
    out = man.commit(sid)
    assert (out["camera"], out["moved"]) == (key, 1)
    assert sorted(load_cameras(cfg.cameras)) == ["cam-01", key]                          # 번호를 또 쓰지 않았다
    assert sorted(p.name for p in (cfg.unlabeled / key).rglob("*.jpg")) == ["a.jpg"]


def test_a_registration_left_in_place_is_not_reported_as_taken_back(cfg, cams, monkeypatch):
    """옮길 파일이 하나도 없어(임시 폴더에서 사라짐) 등록을 되돌리려다 실패했으면 '되돌렸다' 고 하지 않는다 — 등록은 남아 있다
    (2026-11-29, 같은 리뷰를 고치며). 2026-12-18 2차 리뷰 P2-08 부터 파일이 다 사라진 넣기는 오류이고, 그 글이 남은 등록을 말한다."""
    man = manager(cfg)
    sid = man.begin(None, new_camera=NEW)["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    (man.get(sid).files_dir / "a.jpg").unlink()

    def failing(*args, **kwargs):
        raise PermissionError("다른 프로그램이 쓰는 중")

    monkeypatch.setattr(upload, "remove_cameras", failing)
    with pytest.raises(UploadError) as err:
        man.commit(sid)
    assert "임시 폴더" in str(err.value) and "'cam-02' 는 되돌리지 못해 남았습니다" in str(err.value)
    assert "cam-02" in load_cameras(cfg.cameras) and man.get(sid).camera == "cam-02"


# ================================================================= Gemini 리뷰 묶음 9 (2026-11-29)

def test_a_file_that_appears_in_the_new_camera_folder_meanwhile_stops_the_commit(cfg, cams):
    """묶음을 시작할 때(_key_in_use) 비어 있던 새 카메라의 폴더에 넣기 전에 파일이 생기면 등록하지 않는다 — 전에는 넣을 때 DB·
    등록만 다시 봐서, 그 파일까지 새 카메라 것으로 같은 스캔에 흡수됐다."""
    asked: list = []
    man = manager(cfg, asked)
    sid = man.begin(None, new_camera=NEW)["sid"]
    stage(man, sid, "a.jpg", jpeg(10))
    stray = cfg.unlabeled / "cam-02" / "old" / "stray.jpg"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(jpeg(30))
    with pytest.raises(UploadError) as err:
        man.commit(sid)
    assert err.value.status == 409 and "그사이" in str(err.value) and "stray" not in str(err.value).split("—")[-1]
    assert list(load_cameras(cfg.cameras)) == ["cam-01"] and asked == []           # 등록도 스캔도 없다
    assert man.get(sid).state == "open" and man.get(sid).camera is None            # 버리거나 고친 뒤 다시 넣을 수 있다
    stray.unlink()
    out = man.commit(sid)
    assert (out["camera"], out["new_camera"], out["moved"]) == ("cam-02", "new", 1)


def test_an_auto_camera_does_not_take_a_key_another_bundle_is_waiting_for(cfg, cams):
    """키를 적어 둔 묶음(vid-01)이 기다리는 사이 다른 묶음을 자동 카메라로 넣어도 그 번호를 쓰지 않는다 — 전에는 vid-01 을 먼저
    등록해 기다리던 묶음의 넣기가 409 로 깨졌다."""
    man = manager(cfg)
    waiting = man.begin(None, new_camera={**NEW, "key": "vid-01"})["sid"]
    stage(man, waiting, "a.jpg", jpeg(10))
    auto = man.begin(None)["sid"]
    stage(man, auto, "b.jpg", jpeg(20))
    assert man.waiting_keys() == {"vid-01"}
    out = man.commit(auto)
    assert out["auto"] == "new" and out["camera"] == "vid-02"
    out = man.commit(waiting)
    assert (out["camera"], out["new_camera"]) == ("vid-01", "new")
    assert sorted(load_cameras(cfg.cameras)) == ["cam-01", "vid-01", "vid-02"] and man.waiting_keys() == set()


def test_a_video_auto_camera_also_skips_waiting_keys(cfg, cams):
    """영상 캡처의 자동 카메라도 같은 번호줄(vid-NN)이다 — 서버가 이미지 넣기의 기다리는 키를 넘긴다(reserved_keys)."""
    from types import SimpleNamespace

    from autolabel.capture import CaptureManager

    cap = CaptureManager(cfg, ingest=lambda **kw: None, reserved_keys=lambda: {"vid-01", "vid-02"})
    key, how = cap._auto_camera(SimpleNamespace(video={"name": "a.mp4", "width": 64, "height": 36}), "abcd1234",
                                load_cameras(cfg.cameras))
    assert (key, how) == ("vid-03", "new")
    server_src = (Path(upload.__file__).parent / "server.py").read_text(encoding="utf-8")
    assert "reserved_keys=lambda: upman.waiting_keys()" in server_src


@pytest.mark.parametrize("size, chunks, status", [
    (100, [b"x" * 60, b"x" * 60, b"x" * 60], 400),           # 알려 준 크기보다 많이 온다 — 둘째 조각에서 멈춘다
    (None, [b"x" * (5 << 20)] * 3, 507),                    # 크기를 안 알렸는데 디스크가 모자라다 — 8MB 를 넘긴 뒤 본다
])
def test_an_image_upload_stops_as_soon_as_it_must(client, cfg, monkeypatch, size, chunks, status):
    """영상 올리기와 같게 받다가 그만둔다 — 전에는 알려 준 크기를 넘어도 한 장 한도(200MB)까지 다 쓴 뒤 accept 에서 버렸고,
    크기를 안 알려 준 올리기는 디스크의 남은 공간을 보지 않았다. 멈추면 자리를 돌려준다(묶음은 넣을 수 있다)."""
    import shutil as sh
    from collections import namedtuple

    from fastapi import HTTPException

    sid = begin(client)
    assert send(client, sid, "a.jpg", jpeg(10)).status_code == 200
    if size is None:
        real = sh.disk_usage
        Usage = namedtuple("Usage", "total used free")
        monkeypatch.setattr(sh, "disk_usage", lambda p: Usage(*real(p)[:2], 1 << 20))   # 1MB 만 남았다
    fn = post_endpoint(client.app, "/api/upload/{sid}/file")
    body = StreamBody(chunks)
    with pytest.raises(HTTPException) as err:
        asyncio.run(fn(body, sid=sid, name="b.jpg", size=size))
    assert err.value.status_code == status
    assert body.taken < len(chunks)                                  # 끝까지 받지 않았다
    bundle = client.get("/api/upload").json()["sessions"][0]
    assert (bundle["n"], bundle["receiving"]) == (1, 0)
    files = cfg.db.parent / "upload" / sid / "files"
    assert (files / "a.jpg").is_file() and not (files / "b.jpg").exists()     # 받다 만 파일은 지웠다
    assert client.post(f"/api/upload/{sid}/commit").json()["moved"] == 1


def test_removing_cameras_refuses_malformed_keys_before_looking_at_folders(client, cfg):
    """꼴이 틀린 키(`../밖`·절대경로)는 잠금·폴더 훑기 전에 400 (2026-11-29, Gemini 리뷰) — 전에는 그 키로 unlabeled 밖을 rglob 해
    거기 파일이 있는지가 409 글로 드러났다. (앞뒤 빈칸·줄바꿈은 서버가 먼저 떼어 낸다)"""
    outside = cfg.unlabeled.parent / "secret"
    outside.mkdir(parents=True)
    (outside / "x.txt").write_text("비밀", encoding="utf-8")
    for key in ("../secret", str(outside)):
        r = client.post("/api/cameras/remove", json={"keys": [key]})
        assert r.status_code == 400 and "secret" not in r.json()["detail"].replace(key, ""), key


def test_two_bundles_opened_in_the_same_second_keep_their_own_files(client, cfg, store, monkeypatch):
    """같은 초에 같은 카메라로 연 두 묶음 (2026-11-29, Gemini 리뷰) — 넣을 폴더가 묶음 번호의 시각까지만(`up<시각>`)이라 한 폴더로
    합쳐졌고, 이름이 같고 내용이 다른 파일이 '이미 있음' 으로 건너뛰어진 뒤 버려졌다. 이제 묶음 번호 전체로 갈린다."""
    from datetime import datetime as real_dt

    from autolabel import upload

    class Frozen(real_dt):
        @classmethod
        def now(cls, tz=None):
            return real_dt(2026, 11, 29, 12, 0, 0)

    monkeypatch.setattr(upload, "datetime", Frozen)
    a, b = begin(client), begin(client)
    assert a[:15] == b[:15] and a != b
    send(client, a, "frame.jpg", jpeg(10))
    send(client, b, "frame.jpg", jpeg(200))
    for sid in (a, b):
        assert client.post(f"/api/upload/{sid}/commit").status_code == 200
    rows = [r for r in images(store) if r["name"] == "frame.jpg"]
    assert len(rows) == 2 and len({r["path"] for r in rows}) == 2


@pytest.mark.parametrize("name, want", [("CON.foo.jpg", "_CON.foo.jpg"), ("aux .bar.png", "_aux .bar.png"),
                                        ("console.jpg", "console.jpg")])
def test_windows_device_names_before_the_first_dot_are_renamed(name, want):
    """Windows 장치 이름은 첫 점 앞으로 본다 — 'CON.foo.jpg' 도 못 쓰는 이름이었다(점 앞 전체만 보던 때는 놓쳤다)."""
    assert clean_name(name) == want


def test_session_camera_keys_are_renamed_while_commits_are_held_back(client, cfg, monkeypatch):
    """카메라 키를 바꿀 때 넣기 전인 세션·묶음의 키도 **넣기 잠금을 쥔 채** 바꾼다 (2026-11-29, Gemini 리뷰) — 잠금을 푼 뒤 바꾸던
    때는 그 사이 기다리던 넣기가 옛 키로 돌아 '등록에 없는 카메라' 로 깨졌다."""
    from autolabel.capture import CaptureManager

    held = []
    real = CaptureManager.rename_camera

    def watch(self, old, new):
        held.append(self.commit_lock.locked())
        return real(self, old, new)

    monkeypatch.setattr(CaptureManager, "rename_camera", watch)
    sid = begin(client)
    send(client, sid, "a.jpg", jpeg(10))
    r = client.put("/api/cameras/cam-01", json={"new_key": "cam-09"})
    assert r.status_code == 200, r.text
    assert held == [True]
    assert client.post(f"/api/upload/{sid}/commit").status_code == 200      # 묶음은 새 키로 넣는다


# ---------------------------------------------------------------- 2026-12-21 5차 전체 리뷰 P2-05

def cut_picture(fmt: str, shade: int) -> tuple[bytes, bytes]:
    """(온전한 그림, 뒤를 잘라 낸 같은 그림) — 무늬가 있어 압축된 데이터가 헤더보다 훨씬 길다."""
    import random

    rng = random.Random(shade)
    im = Image.new("RGB", (320, 180))
    im.putdata([(rng.randrange(256), shade, rng.randrange(256)) for _ in range(320 * 180)])
    buf = io.BytesIO()
    im.save(buf, fmt)
    whole = buf.getvalue()
    return whole, whole[: len(whole) * 3 // 5]


@pytest.mark.parametrize("fmt, ext", [("JPEG", "jpg"), ("PNG", "png")])
def test_a_picture_cut_off_midway_is_refused_by_upload_and_scan(client, cfg, store, fmt, ext):
    """받다 끊겨 뒤가 잘린 그림 — 헤더는 멀쩡해 크기만 읽던 검사(`image_size`)를 지나 '읽은 그림' 으로 들어갔고, 학습 세트 만들기·자동
    라벨링·크롭에서야 깨졌다. 이제 새로 들이는 길(웹 이미지 올리기·스캔의 새 장)은 픽셀까지 풀어 보고(`checked_image_size`) 거른다."""
    from autolabel.ingest import ingest
    from autolabel.yolo_io import checked_image_size, image_size

    whole, cut = cut_picture(fmt, 40)
    probe = cfg.db.parent / f"probe.{ext}"
    probe.write_bytes(cut)
    assert image_size(probe) == (320, 180)                       # 헤더만 보면 멀쩡하다 — 전의 검사는 지나갔다
    with pytest.raises(OSError):
        checked_image_size(probe)
    probe.unlink()

    sid = begin(client)
    r = send(client, sid, f"cut.{ext}", cut)
    assert r.status_code == 415 and "읽을 수 없습니다" in r.json()["detail"]
    assert send(client, sid, f"whole.{ext}", whole).status_code == 200
    assert sorted(p.name for p in (cfg.db.parent / "upload" / sid / "files").iterdir()) == [f"whole.{ext}"]

    folder = cfg.unlabeled / "cam-01" / "scan"
    folder.mkdir(parents=True)
    (folder / f"cut.{ext}").write_bytes(cut)
    (folder / f"whole2.{ext}").write_bytes(cut_picture(fmt, 90)[0])
    report = ingest(cfg, store)
    names = {row["name"] for row in images(store)}
    assert f"whole2.{ext}" in names and f"cut.{ext}" not in names
    assert any(u.startswith(f"cut.{ext}") for u in report.unreadable)


# ---------------------------------------------------------------- 2026-12-24 전체 리뷰

def damaged_avif() -> bytes:
    """헤더는 멀쩡하고(16×16) 그림 데이터가 전부 0 인 AVIF — Pillow 는 열 때는 크기를 주고, 풀 때 OSError 가 아니라 RuntimeError 를 낸다
    (풀 줄 모르는 Pillow 면 열 때부터 '못 알아보는 그림' 이다 — 어느 쪽이든 못 읽는 그림이다)."""
    import base64

    head = ("AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADrbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAAAAAAAOcG"
            "l0bQAAAAAAAQAAAB5pbG9jAAAAAEQAAAEAAQAAAAEAAAETAAAASAAAAChpaW5mAAAAAAABAAAAGmluZmUCAAAAAAEAAGF2MDFDb2xvcgAAAABq"
            "aXBycAAAAEtpcGNvAAAAFGlzcGUAAAAAAAAAEAAAABAAAAAQcGl4aQAAAAADCAgIAAAADGF2MUOBAAwAAAAAE2NvbHJuY2x4AAEADQAGgAAAAB"
            "dpcG1hAAAAAAAAAAEAAQQBAoMEAAAAUG1kYXQ=")
    return base64.b64decode(head) + bytes(72)


def test_one_damaged_avif_does_not_throw_the_whole_upload_away(client, cfg, store):
    """데이터가 깨진 AVIF 한 장 — Pillow 의 RuntimeError 가 '못 읽는 그림' 목록에 없어 500 이 나갔고, 화면(work.js)은 500 이면 그 묶음을
    버려 이미 올린 사진까지 사라졌다. 이제 그 장만 415 로 거르고 묶음은 그대로 넣는다. 폴더 스캔도 '읽지 못한 파일' 로 적는다."""
    from autolabel.ingest import ingest

    bad = damaged_avif()
    sid = begin(client)
    assert send(client, sid, "a.jpg", jpeg(10)).status_code == 200
    r = send(client, sid, "bad.avif", bad)
    assert r.status_code == 415 and "bad.avif: 이미지로 읽을 수 없습니다" in r.json()["detail"]
    assert send(client, sid, "b.jpg", jpeg(90)).status_code == 200
    r = client.post(f"/api/upload/{sid}/commit")
    assert r.status_code == 200, r.text
    assert sorted(row["name"] for row in images(store)) == ["a.jpg", "b.jpg"]

    folder = cfg.unlabeled / "cam-01" / "scan"
    folder.mkdir(parents=True)
    (folder / "bad2.avif").write_bytes(bad)
    report = ingest(cfg, store)
    assert any(u.startswith("bad2.avif") for u in report.unreadable)
    assert "bad2.avif" not in {row["name"] for row in images(store)}
