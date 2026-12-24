"""휴지통 비우기·정리·없는 파일 걷기 (tidy.py) — 도는 사이 사람이 상태를 바꾼 이미지 (2026-11-27, Gemini 리뷰 묶음 8).

셋 다 시작할 때 목록을 한 번 읽고 한참 돈다(작업 큐). 그사이 검수 화면은 살아 있어서 휴지통의 이미지를 되살리거나 승인을
풀 수 있다. 고치기 전에는 처음 읽은 목록 그대로 파일을 지우고·옮기고 끝에 id 만으로 행을 지워, 되살린 이미지의 원본과
라벨이 사라졌다.

'도는 사이' 는 진행 알림(`progress` — 장마다 그 장을 다루기 직전에 불린다)에서 만든다: 첫 장의 알림에서 뒤의 장을 바꾼다.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from autolabel import tidy
from autolabel.store import Store
from autolabel.tidy import prune_missing, purge_trashed, tidy_approved
from helpers import box


@pytest.fixture
def put(cfg, store):
    """자동 라벨링 폴더(unlabeled/cam-1/)에 파일과 행을 함께 둔다 — 박스 하나."""

    def add(name: str, status: str) -> int:
        path = cfg.unlabeled / "cam-1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"jpeg " + name.encode())
        store.ingest_batch([{"path": str(path), "source": "collected", "width": 1280, "height": 720, "status": status,
                             "boxes": [box()], "camera": "cam-1"}])
        with store.connect() as con:
            return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])

    return add


def at_first(fn):
    """첫 장의 진행 알림에서 한 번만 fn 을 부르는 progress."""
    def progress(n, total, name):
        if n == 1:
            fn()
    return progress


def test_purge_leaves_an_image_restored_while_it_runs(cfg, store, put):
    a, b, c = (put(f"{k}.jpg", "trashed") for k in "abc")
    paths = {i: Path(store.get_image(i)["path"]) for i in (a, b, c)}

    report = purge_trashed(cfg, store, progress=at_first(lambda: store.set_status(b, "pending")))

    assert store.get_image(b)["status"] == "pending" and paths[b].exists() and len(store.get_boxes(b)) == 1
    assert store.get_image(a) is None and store.get_image(c) is None
    assert not paths[a].exists() and not paths[c].exists()
    assert (report.rows_deleted, report.files_deleted, report.kept, report.boxes) == (2, 2, 1, 2)
    assert "휴지통에서 꺼낸 이미지 1장" in report.summary()


def test_purge_deletes_only_the_trash_the_confirm_box_showed(cfg, store, put):
    """2026-12-18 2차 리뷰 P1-01 — 확인창이 휴지통 1장을 보인 뒤 다른 탭이 한 장을 더 버리고, 또 한 장을 꺼냈다가 다시 버렸다. 전에는
    작업이 시작될 때의 휴지통 전부를 지워 확인하지 않은 원본까지 사라졌다. 이제 확인창이 본 {id: 편집 버전} 그대로인 장만 지운다."""
    a, b = put("a.jpg", "trashed"), put("b.jpg", "trashed")
    seen = store.trashed_revs()                       # 확인창이 본 휴지통: a·b
    c = put("c.jpg", "trashed")                       # 다른 탭이 그 뒤에 버렸다
    store.set_status(b, "pending")                    # 꺼냈다가
    store.set_status(b, "trashed")                    # 다시 버렸다 — 같은 장수, 다른 판
    paths = {i: Path(store.get_image(i)["path"]) for i in (a, b, c)}

    report = purge_trashed(cfg, store, only=seen)

    assert store.get_image(a) is None and not paths[a].exists()
    for kept in (b, c):
        assert store.get_image(kept)["status"] == "trashed" and paths[kept].exists()
    assert (report.rows_deleted, report.newer, report.kept) == (1, 2, 0)
    assert "확인한 뒤 휴지통에 들어온(꺼냈다 다시 버린) 이미지 2장" in report.summary()


def test_purge_counts_a_confirmed_image_taken_out_before_the_job_as_kept(cfg, store, put):
    """확인창이 본 장을 작업이 시작되기 전에 꺼냈다 — 지우지 않고 '꺼낸 이미지' 로 센다(휴지통 목록에 아예 없다)."""
    a, b = put("a.jpg", "trashed"), put("b.jpg", "trashed")
    seen = store.trashed_revs()
    store.set_status(b, "pending")

    report = purge_trashed(cfg, store, only=seen)

    assert store.get_image(a) is None and store.get_image(b)["status"] == "pending"
    assert (report.rows_deleted, report.kept, report.newer) == (1, 1, 0)


def test_the_purge_endpoint_takes_only_the_listed_trash(cfg, store, put):
    """서버 — `GET /api/trash` 가 준 목록을 싣지 않은 요청(옛 화면)은 아무것도 지우지 않고 400, 실은 요청은 그 장들만 지운다."""
    import threading

    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    a = put("a.jpg", "trashed")
    with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as client:
        listed = client.get("/api/trash").json()["items"]
        assert listed == [{"id": a, "rev": store.get_image(a)["rev"]}]
        b = put("b.jpg", "trashed")                   # 확인창을 연 뒤에 들어왔다

        for body in ({}, {"items": None}, {"items": []}):
            res = client.post("/api/jobs/purge", json=body)
            assert res.status_code == 400, (body, res.text)
        assert store.get_image(a) is not None and store.get_image(b) is not None

        job = client.post("/api/jobs/purge", json={"items": listed}).json()
        for _ in range(3000):
            got = client.get(f"/api/jobs/{job['id']}").json()
            if got["status"] != "running":
                break
            threading.Event().wait(0.02)
        assert got["status"] == "done", got
        assert got["result"]["deleted"] == 1 and got["result"]["newer"] == 1
    assert store.get_image(a) is None and store.get_image(b)["status"] == "trashed"


def test_purge_keeps_the_row_when_the_file_cannot_be_deleted(cfg, store, put, monkeypatch):
    a, b = put("a.jpg", "trashed"), put("b.jpg", "trashed")
    stuck = Path(store.get_image(a)["path"])
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self == stuck:
            raise PermissionError("다른 프로그램이 쓰는 중")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    report = purge_trashed(cfg, store)
    assert store.get_image(a)["status"] == "trashed" and stuck.exists()        # 다시 비울 수 있게 남는다
    assert store.get_image(b) is None and report.rows_deleted == 1 and len(report.errors) == 1


def test_purge_removes_rows_whose_file_is_already_gone(cfg, store, put):
    a = put("a.jpg", "trashed")
    Path(store.get_image(a)["path"]).unlink()
    report = purge_trashed(cfg, store)
    assert store.get_image(a) is None and (report.rows_deleted, report.already_gone, report.files_deleted) == (1, 1, 0)


def test_tidy_does_not_move_an_image_unapproved_while_it_runs(cfg, store, put):
    a, b, c = (put(f"{k}.jpg", "approved") for k in "abc")
    before = Path(store.get_image(b)["path"])

    report = tidy_approved(cfg, store, progress=at_first(lambda: store.set_status(b, "pending")))

    moved = cfg.labeled / "images" / "cam-1"
    assert sorted(p.name for p in moved.iterdir()) == ["a.jpg", "c.jpg"]
    assert sorted(p.name for p in (cfg.labeled / "labels" / "cam-1").iterdir()) == ["a.txt", "c.txt"]   # 라벨 파일도 안 쓴다
    assert before.exists() and store.get_image(b)["path"] == str(before) and store.get_image(b)["status"] == "pending"
    assert Path(store.get_image(a)["path"]) == (moved / "a.jpg").resolve()
    assert (report.moved, report.changed, report.errors) == (2, ["b.jpg"], [])
    assert "옮기지 않은 이미지 1장" in report.summary()


def test_tidy_puts_the_file_back_when_the_database_cannot_be_updated(cfg, store, put, monkeypatch):
    """파일을 옮긴 뒤 DB 를 못 고치면 제자리로 돌린다(함정 13 — 파일만 옮겨지면 뒤이은 prune 이 그 행을 라벨째 지운다)."""
    a = put("a.jpg", "approved")
    before = Path(store.get_image(a)["path"])

    def broken():
        raise RuntimeError("disk full")

    monkeypatch.setattr("autolabel.store._now", broken)       # move_row 가 파일을 옮긴 뒤 경로를 고칠 때 부른다
    report = tidy_approved(cfg, store)
    assert before.exists() and store.get_image(a)["path"] == str(before)
    assert report.moved == 0 and "되돌렸습니다" in report.errors[0]
    assert not list((cfg.labeled / "images").rglob("*.jpg"))


def test_prune_deletes_only_rows_still_at_the_path_it_saw(cfg, store, put):
    a, b = put("a.jpg", "approved"), put("b.jpg", "pending")
    for i in (a, b):
        Path(store.get_image(i)["path"]).unlink()
    keep = put("keep1.jpg", "approved"), put("keep2.jpg", "approved"), put("keep3.jpg", "approved")
    seen = [(i, store.get_image(i)["path"]) for i in (a, b)]
    store.update_path(b, cfg.labeled / "images" / "b.jpg")       # 그새 다른 곳으로 옮겨졌다
    (cfg.labeled / "images").mkdir(parents=True)                 # 폴더는 있다 — 없으면 '폴더째 안 보임' 이라 남긴다(아래)
    assert store.delete_missing(seen) == 1
    assert store.get_image(a) is None and store.get_image(b) is not None

    Path(store.get_image(keep[0])["path"]).unlink()
    report = prune_missing(cfg, store, max_ratio=1.0)            # b 도 새 경로에 파일이 없다
    assert (report.missing, report.deleted) == (2, 2) and store.get_image(keep[1]) is not None


# ───────────── 파일이 잠깐 안 보일 때의 prune (2026-12-18, 외부 리뷰 P1-05) ─────────────

def backups(cfg) -> list[Path]:
    return sorted(cfg.db.parent.glob(f"{cfg.db.name}.bak_prune_*"))


def test_prune_holds_rows_whose_whole_folder_is_out_of_sight(cfg, store, put):
    """드라이브·폴더가 잠깐 빠지면(이름을 바꿔도) 그 폴더의 장이 전부 '파일 없음' 이다 — 전체의 절반이 안 되면 전에는 라벨·변경
    이력째 지웠다. 폴더째 안 보이는 장은 남기고 알린다. 폴더는 있는데 파일만 없는 장만 '지운 파일' 로 본다."""
    keep = [put(f"keep{i}.jpg", "approved") for i in range(4)]
    far = cfg.unlabeled / "cam-2"
    away = [put_at(store, far / f"far{i}.jpg", "approved") for i in range(3)]
    far.rename(far.with_name("cam-2-unplugged"))
    Path(store.get_image(keep[0])["path"]).unlink()                # 사람이 지운 파일 하나

    dry = prune_missing(cfg, store, dry_run=True)
    assert (dry.missing, dry.deleted, dry.n_held) == (1, 0, 3) and "지울 대상입니다" in dry.summary()
    assert backups(cfg) == []                                      # 보기만 — 사본도 뜨지 않는다

    rep = prune_missing(cfg, store)
    assert (rep.missing, rep.deleted, rep.held) == (1, 1, {str(far): 3})
    assert store.get_image(keep[0]) is None
    assert all(len(store.get_boxes(i)) == 1 for i in away + keep[1:])
    assert "폴더째 보이지 않아 지우지 않은 항목 3개" in rep.summary() and "--force" in rep.summary()

    far.with_name("cam-2-unplugged").rename(far)                   # 다시 연결했다 — 잃은 것이 없다
    again = prune_missing(cfg, store)
    assert (again.missing, again.n_held) == (0, 0) and "사라진 항목 없음" in again.summary()

    shutil.rmtree(far)                                             # 폴더째 지운 것이 맞으면 --force
    assert prune_missing(cfg, store, max_ratio=1.1, lost_folders=True).deleted == 3
    assert [store.get_image(i) for i in away] == [None] * 3


def test_prune_command_force_also_covers_lost_folders(cfg, store, put, monkeypatch, capsys):
    from autolabel import cli

    put("keep.jpg", "approved")
    i = put_at(store, cfg.unlabeled / "cam-2" / "far.jpg", "approved")
    shutil.rmtree(cfg.unlabeled / "cam-2")
    monkeypatch.setattr(cli, "_setup", lambda args: (cfg, store))
    args = SimpleNamespace(dry_run=False, force=False)
    assert cli.cmd_prune(args) == 0 and store.get_image(i) is not None
    assert "폴더째 보이지 않아" in capsys.readouterr().out
    args.force = True
    assert cli.cmd_prune(args) == 0 and store.get_image(i) is None


def test_prune_looks_again_right_before_deleting(cfg, store, put, monkeypatch):
    """목록을 훑은 뒤(사본을 뜨는 사이) 파일이 돌아온 장은 지우지 않는다."""
    rows = [put(f"{k}.jpg", "approved") for k in "abcde"]
    a, b = (Path(store.get_image(i)["path"]) for i in rows[:2])
    a.unlink(), b.unlink()
    real = tidy.copy_db

    def slow_copy(src, dst):
        out = real(src, dst)
        b.write_bytes(b"jpeg back")                                # 사본을 뜨는 사이 돌아왔다
        return out

    monkeypatch.setattr(tidy, "copy_db", slow_copy)
    rep = prune_missing(cfg, store)
    assert (rep.missing, rep.deleted, rep.back) == (2, 1, 1)
    assert store.get_image(rows[0]) is None and len(store.get_boxes(rows[1])) == 1
    assert "1개를 지웠습니다" in rep.summary() and "1개는 남겼습니다" in rep.summary()


def test_prune_copies_the_db_first_and_deletes_nothing_if_it_cannot(cfg, store, put, monkeypatch):
    rows = [put(f"{k}.jpg", "approved") for k in "abc"]
    Path(store.get_image(rows[0])["path"]).unlink()

    def no_space(src, dst):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(tidy, "copy_db", no_space)
        rep = prune_missing(cfg, store)
    assert rep.deleted == 0 and "사본을 뜨지 못해" in rep.aborted and store.get_image(rows[0]) is not None

    rep = prune_missing(cfg, store)
    assert rep.deleted == 1 and backups(cfg) == [rep.backup] and str(rep.backup) in rep.summary()
    assert len(Store(rep.backup).get_boxes(rows[0])) == 1          # 지운 장의 라벨이 사본에 있다


def test_a_file_that_cannot_be_checked_is_not_gone(tmp_path, monkeypatch):
    """권한·연결 오류는 '없음' 이 아니다 — `Path.exists` 는 그런 오류도 거짓(없음)으로 답한다."""
    real = os.stat

    def flaky(path, *a, **k):
        if str(path).endswith("flaky.jpg"):
            raise PermissionError(13, "network name is no longer available")
        return real(path, *a, **k)

    monkeypatch.setattr(tidy.os, "stat", flaky)
    assert tidy._is_gone(str(tmp_path / "flaky.jpg")) is False
    assert tidy._is_gone(str(tmp_path / "none.jpg")) is True
    (tmp_path / "here.jpg").write_bytes(b"x")
    assert tidy._is_gone(str(tmp_path / "here.jpg")) is False


# ───────────── 프로젝트 데이터 폴더 밖의 파일 (2026-11-29, GPT-6.2 Astra 리뷰) ─────────────

def put_at(store, path: Path, status: str) -> int:
    """아무 자리에나 파일과 행을 둔다 — 받은 DB 의 path 가 프로젝트 밖을 가리키는 꼴."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not ours")
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 10, "height": 10, "status": status,
                         "boxes": [box()], "camera": "cam-1"}])
    with store.connect() as con:
        i = int(con.execute("SELECT id FROM images WHERE name=?", (path.name,)).fetchone()[0])
        con.execute("UPDATE images SET path=? WHERE id=?", (str(path), i))      # 글자 그대로(`..` 포함)
    return i


def test_purge_leaves_files_outside_the_project_alone(cfg, store, put, tmp_path):
    """휴지통에 든 행의 path 가 프로젝트 데이터 폴더(DB 폴더·설정 data 의 폴더) 밖이면 그 파일을 지우지 않고 행도 남긴다 —
    전에는 받은 DB 의 절대경로를 그대로 지웠다. 안의 것은 전처럼 지운다. 설정 data 에 적은 바깥 폴더는 안이다."""
    secret = tmp_path / "secret" / "s.jpg"
    out = put_at(store, secret, "trashed")
    sneaky = put_at(store, cfg.unlabeled / ".." / ".." / "secret2" / "t.jpg", "trashed")   # 글자로는 안, 풀면 밖
    ours = put("ours.jpg", "trashed")
    ext = tmp_path / "ext"
    registered = put_at(store, ext / "e.jpg", "trashed")
    cfg.raw["data"]["seed_images"] = str(ext)                         # 사람이 설정에 적은 바깥 폴더
    rep = purge_trashed(cfg, store)
    assert secret.read_bytes() == b"not ours" and (tmp_path / "secret2" / "t.jpg").exists()
    assert store.get_image(out)["status"] == store.get_image(sneaky)["status"] == "trashed"
    assert store.get_image(ours) is None and store.get_image(registered) is None and not (ext / "e.jpg").exists()
    assert len(rep.outside) == 2 and rep.rows_deleted == 2 and "밖의 파일 2개" in rep.summary()


def test_tidy_does_not_move_a_file_that_only_looks_inside_the_unlabeled_folder(cfg, store, put, tmp_path):
    """정리는 미라벨 폴더 아래의 승인 이미지만 옮긴다 — 글자로는 아래(`unlabeled/../../x`)인데 풀면 밖인 파일은 옮기지 않고
    알린다(전에는 글자로만 견줘 밖의 파일을 labeled/ 로 옮겼다)."""
    sneaky_path = cfg.unlabeled / "cam-1" / ".." / ".." / ".." / "secret" / "a.jpg"
    sneaky = put_at(store, sneaky_path, "approved")
    ok = put("ok.jpg", "approved")
    rep = tidy_approved(cfg, store)
    assert (tmp_path / "secret" / "a.jpg").read_bytes() == b"not ours"
    assert store.get_image(sneaky)["path"] == str(sneaky_path)
    assert rep.moved == 1 and Path(store.get_image(ok)["path"]).parent.parent.name == "images"
    assert rep.outside == [str(sneaky_path)] and "그림 파일이 아니라 옮기지 않은 이미지 1장" in rep.summary()


def test_tidy_does_not_move_a_folder_or_a_non_picture_row(cfg, store, put):
    """승인 행이 미라벨 폴더 안의 **폴더**나 그림 아닌 파일을 가리키면 옮기지 않는다 (2026-12-09 Gemini 묶음 15 P2-1) — 전에는
    `exists()` 만 봐서 폴더를 통째로 labeled/ 로 옮겼고, 그 안의 다른 이미지가 '파일 없음' 이 되어 바로 뒤의 prune 이 라벨째
    지웠다. 휴지통 비우기와 같은 검사(Config.image_file_ok·폴더 아님)."""
    folder = cfg.unlabeled / "cam-1" / "sub.jpg"
    folder.mkdir(parents=True)
    inner = folder / "inner.jpg"
    inner.write_bytes(b"jpeg inner")
    store.ingest_batch([{"path": str(folder), "source": "collected", "width": 8, "height": 8, "status": "approved",
                         "boxes": [], "camera": "cam-1"},
                        {"path": str(inner), "source": "collected", "width": 8, "height": 8, "status": "pending",
                         "boxes": [box()], "camera": "cam-1"}])
    note = cfg.unlabeled / "cam-1" / "notes.txt"
    note.write_text("메모", encoding="utf-8")
    store.ingest_batch([{"path": str(note), "source": "collected", "width": 8, "height": 8, "status": "approved",
                         "boxes": [], "camera": "cam-1"}])
    ok = put("ok.jpg", "approved")
    rep = tidy_approved(cfg, store)
    assert folder.is_dir() and inner.read_bytes() == b"jpeg inner" and note.read_text(encoding="utf-8") == "메모"
    assert sorted(rep.outside) == sorted([str(folder), str(note)]) and rep.moved == 1
    assert Path(store.get_image(ok)["path"]).parent.parent.name == "images"
    assert prune_missing(cfg, store).deleted == 0                   # 그 안의 검수 대기 장도 그대로 남는다


def test_tidy_puts_the_file_back_even_when_reading_the_boxes_fails_too(cfg, store, put, monkeypatch):
    """DB 를 못 고쳤을 때 파일을 제자리로 돌리는 것이 **먼저다** (2026-12-09 Gemini 묶음 15 P2-1) — 전에는 되돌리기 전에 박스를 DB 에서
    읽었고, DB 가 잠겼거나 깨져 그 읽기도 실패하면 그 예외가 되돌리기를 건너뛰고 나가 파일만 labeled/ 에 남았다(뒤이은 prune 이
    그 행을 라벨째 지운다 — 함정 13)."""
    a = put("a.jpg", "approved")
    before = Path(store.get_image(a)["path"])

    def broken():
        raise RuntimeError("disk full")

    def no_read(*args, **kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr("autolabel.store._now", broken)       # move_row 가 파일을 옮긴 뒤 경로를 고칠 때 부른다
    monkeypatch.setattr(store, "get_boxes", no_read)
    report = tidy_approved(cfg, store)
    assert before.exists() and not list((cfg.labeled / "images").rglob("*.jpg"))
    assert report.moved == 0 and "되돌렸습니다" in report.errors[0]


def test_purge_does_not_delete_db_folder_meta_files(cfg, store, put, tmp_path):
    """휴지통 행이 DB 폴더 안의 cameras.yaml·DB·폴더를 가리키면 (2026-11-29, Gemini 리뷰 #2) — 그림 폴더 안이어도 그림 파일이 아니니
    지우지 않고 행도 남긴다."""
    meta = cfg.db.parent / "cameras.yaml"
    meta.write_text("cam-1: {}\n", encoding="utf-8")
    folder = cfg.unlabeled / "cam-1" / "folder.jpg"
    folder.mkdir(parents=True)
    rows = [put_at(store, meta, "trashed")]
    meta.write_text("cam-1: {}\n", encoding="utf-8")                  # put_at 이 덮은 내용을 되살린다
    store.ingest_batch([{"path": str(folder), "source": "collected", "width": 8, "height": 8, "status": "trashed",
                         "boxes": [], "camera": "cam-1"}])
    rep = purge_trashed(cfg, store)
    assert meta.read_text(encoding="utf-8") == "cam-1: {}\n" and folder.is_dir()
    assert store.get_image(rows[0])["status"] == "trashed" and len(rep.outside) == 2 and rep.rows_deleted == 0


def test_purging_a_tidied_image_also_removes_its_label_copy(cfg, store, put):
    """정리로 labeled/images/<카메라>/ 에 옮겨진 그림을 휴지통에서 비우면 labeled/labels/<카메라>/ 의 라벨 사본도 지운다 (2026-11-29,
    Gemini 리뷰) — 남으면 카메라 폴더에 파일이 있는 것으로 보여 카메라 지우기가 영영 막혔다."""
    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    img = Path(store.get_image(i)["path"])
    lbl = cfg.labeled / "labels" / "cam-1" / "a.txt"
    assert img.parent == cfg.labeled / "images" / "cam-1" and lbl.exists()
    store.set_status(i, "trashed")
    purge_trashed(cfg, store)
    assert not img.exists() and not lbl.exists()


def test_a_label_copy_that_cannot_be_removed_keeps_the_picture_too(cfg, store, put, monkeypatch):
    """정리된 그림의 라벨 사본을 지우지 못했다(잠긴 파일) — 전에는 그림을 먼저 지워, DB 는 되돌려 휴지통에 남는데 원본 그림만 사라졌다
    (2026-12-20 4차 전체 리뷰 P2-07). 이제 라벨 사본을 먼저 옆 이름으로 치우니(잠긴 파일은 이름도 못 바꾼다 — Windows 는 지우기와 같은
    권한) 그림·행이 함께 남고 오류로 알린다. 다시 비우면 지워진다."""
    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    img = Path(store.get_image(i)["path"])
    lbl = cfg.labeled / "labels" / "cam-1" / "a.txt"
    store.set_status(i, "trashed")
    real = os.replace

    def locked(src, dst, *a, **k):
        if Path(src).name == "a.txt":
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(src))
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", locked)
    report = purge_trashed(cfg, store)
    assert report.errors and "a.jpg" in report.errors[0]
    assert img.exists() and lbl.exists() and store.get_image(i)["status"] == "trashed"
    monkeypatch.setattr(os, "replace", real)
    purge_trashed(cfg, store)
    assert not img.exists() and not lbl.exists() and store.get_image(i) is None


def test_a_picture_that_cannot_be_removed_keeps_its_label_copy_too(cfg, store, put, monkeypatch):
    """그림을 지우지 못했다(잠긴 그림) — 그 장은 휴지통에 그대로 남는다(DB 도 되돌린다). 전에는 라벨 사본을 먼저 **지운** 뒤라 사본만
    사라졌다(2026-12-21 Gemini 묶음 21 P2). 이제 사본은 옆 이름으로 치워 두었다가 그림을 못 지우면 제자리로 돌린다."""
    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    img = Path(store.get_image(i)["path"])
    lbl = cfg.labeled / "labels" / "cam-1" / "a.txt"
    body = lbl.read_bytes()
    store.set_status(i, "trashed")
    real = Path.unlink

    def locked(self, *a, **k):
        if self.name == "a.jpg":
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", locked)
    report = purge_trashed(cfg, store)
    assert report.errors and "a.jpg" in report.errors[0]
    assert img.exists() and store.get_image(i)["status"] == "trashed"
    assert lbl.read_bytes() == body                                          # 전에는 사라졌다
    assert sorted(p.name for p in lbl.parent.iterdir()) == ["a.txt"]          # 치워 둔 이름(.purging)이 남지 않는다
    monkeypatch.setattr(Path, "unlink", real)
    purge_trashed(cfg, store)
    assert not img.exists() and not lbl.exists() and store.get_image(i) is None


def test_a_label_copy_set_aside_but_not_removed_is_reported_and_the_row_goes(cfg, store, put, monkeypatch):
    """그림은 지웠는데 치워 둔 라벨 사본(`.purging`)을 못 지웠다 — 그 장의 행은 지운다(원본이 없다) — 남은 파일 이름을 알린다."""
    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    img = Path(store.get_image(i)["path"])
    lbl = cfg.labeled / "labels" / "cam-1" / "a.txt"
    store.set_status(i, "trashed")
    real = Path.unlink

    def locked(self, *a, **k):
        if self.name.endswith(".purging"):
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", locked)
    report = purge_trashed(cfg, store)
    assert not img.exists() and store.get_image(i) is None and report.rows_deleted == 1
    assert report.errors and "a.txt.purging" in report.errors[0] and "손으로 지우세요" in report.errors[0]
    assert (lbl.parent / "a.txt.purging").exists() and not lbl.exists()


def died_after_setting_the_copy_aside(cfg, store, put) -> tuple[int, Path, Path]:
    """휴지통을 비우다 라벨 사본을 옆 이름(`.purging`)으로 치운 직후 서버가 죽은 자리 — 행은 아직 휴지통에 있다(지우기는 맨 끝이다)."""
    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    lbl = cfg.labeled / "labels" / "cam-1" / "a.txt"
    store.set_status(i, "trashed")
    os.replace(lbl, lbl.with_name("a.txt.purging"))
    return i, Path(store.get_image(i)["path"]), lbl


@pytest.mark.parametrize("picture_left", [True, False], ids=["그림을 지우기 전", "그림을 지운 뒤"])
def test_emptying_again_after_a_crash_leaves_no_set_aside_copy(cfg, store, put, picture_left):
    """2026-12-24 전체 리뷰 — 비우다 죽은 뒤 다시 비우면 `.txt` 만 찾아서, 치워 둔 사본(`.purging`)을 모른 채 성공이라고 했다. 행이 사라져
    다시 지울 길도 없고, 남은 파일 때문에 그 카메라를 지울 수 없었다(409). 이제 치워 둔 것을 이어받아 함께 지운다."""
    i, img, lbl = died_after_setting_the_copy_aside(cfg, store, put)
    if not picture_left:
        img.unlink()
    report = purge_trashed(cfg, store)
    assert report.errors == [] and report.rows_deleted == 1 and store.get_image(i) is None
    assert (report.files_deleted, report.already_gone) == ((1, 0) if picture_left else (0, 1))
    assert not img.exists() and list(lbl.parent.iterdir()) == []


def test_a_copy_left_aside_goes_back_when_the_picture_still_cannot_be_removed(cfg, store, put, monkeypatch):
    """이어받은 사본도 그림을 못 지우면 제자리(`.txt`)로 돌아간다 — 그 장은 휴지통에 그대로 남는다."""
    i, img, lbl = died_after_setting_the_copy_aside(cfg, store, put)
    real = Path.unlink

    def locked(self, *a, **k):
        if self.name == "a.jpg":
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", locked)
    report = purge_trashed(cfg, store)
    assert report.errors and img.exists() and store.get_image(i)["status"] == "trashed"
    assert sorted(p.name for p in lbl.parent.iterdir()) == ["a.txt"]
    monkeypatch.setattr(Path, "unlink", real)
    assert purge_trashed(cfg, store).rows_deleted == 1 and list(lbl.parent.iterdir()) == []


def test_a_label_folder_linked_outside_the_project_is_not_followed(cfg, store, put, tmp_path):
    """정리 라벨 폴더(`labeled/labels/<카메라>`)가 프로젝트 밖을 가리키는 링크면 휴지통 비우기가 그 너머의 같은 이름 파일을 지우지
    않는다 — 전에는 `_tidy_label` 이 자리만 지어 `inside` 를 거치지 않았다(2026-12-21 Gemini 묶음 21 P2, 루트 규칙 '그런 새 길도
    inside'). 그림은 프로젝트 안이니 그대로 지운다."""
    from test_image_relpath import dir_link

    i = put("a.jpg", "approved")
    tidy_approved(cfg, store)
    img = Path(store.get_image(i)["path"])
    labels = cfg.labeled / "labels" / "cam-1"
    shutil.rmtree(labels)
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "a.txt").write_text("남의 파일", encoding="utf-8")
    dir_link(labels, outside)
    assert (labels / "a.txt").is_file()                                      # 링크를 따라가면 같은 이름 파일이 있다
    store.set_status(i, "trashed")
    report = purge_trashed(cfg, store)
    assert not report.errors and report.rows_deleted == 1 and not img.exists()
    assert (outside / "a.txt").read_text(encoding="utf-8") == "남의 파일"      # 전에는 지워졌다
    assert tidy._tidy_label(cfg, img) is None
