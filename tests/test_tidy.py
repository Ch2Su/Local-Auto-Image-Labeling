"""휴지통 비우기·정리·없는 파일 걷기 (tidy.py) — 도는 사이 사람이 상태를 바꾼 이미지 (2026-11-27, Gemini 리뷰 묶음 8).

셋 다 시작할 때 목록을 한 번 읽고 한참 돈다(작업 큐). 그사이 검수 화면은 살아 있어서 휴지통의 이미지를 되살리거나 승인을
풀 수 있다. 고치기 전에는 처음 읽은 목록 그대로 파일을 지우고·옮기고 끝에 id 만으로 행을 지워, 되살린 이미지의 원본과
라벨이 사라졌다.

'도는 사이' 는 진행 알림(`progress` — 장마다 그 장을 다루기 직전에 불린다)에서 만든다: 첫 장의 알림에서 뒤의 장을 바꾼다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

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


def put_odd_box(store, image_id: int, literal: str) -> None:
    """앱 밖(sqlite3 등)에서 클래스 번호에 정수가 아닌 값(SQL 글자 그대로)을 쓴 박스 — store 는 그 값을 Box 에 그대로 담는다."""
    with store.connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.5, 0.5, 0.2, 0.2, 'human')",
                    (image_id,))


@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_tidy_writes_no_label_file_for_a_box_whose_class_number_is_not_an_integer(cfg, store, put, literal):
    """정리는 승인 이미지를 옮기며 DB 박스의 사본(라벨 .txt)을 쓴다 — 앱 밖에서 쓴 정수가 아닌 번호의 박스가 있으면 전에는 2.5 를
    '2.5 …' 줄로 그대로 쓰고, 글자는 TypeError 로 정리 전체가 그 장에서 멈췄다(뒤이은 prune 도 돌지 않는다, 2026-12-05 5935117
    독립 검증 x-1). 이제 그 장의 라벨 파일만 쓰지 않고 id 와 함께 알린 뒤 이어 간다 — 그림은 옮겼고 박스는 DB 에 그대로다."""
    a, b, c = (put(f"{k}.jpg", "approved") for k in "abc")
    put_odd_box(store, b, literal)
    report = tidy_approved(cfg, store)
    moved = cfg.labeled / "images" / "cam-1"
    assert sorted(p.name for p in moved.iterdir()) == ["a.jpg", "b.jpg", "c.jpg"] and report.moved == 3
    assert sorted(p.name for p in (cfg.labeled / "labels" / "cam-1").iterdir()) == ["a.txt", "c.txt"]
    assert len(report.errors) == 1 and f"b.jpg (id {b}): 라벨 파일을 쓰지 않았습니다" in report.errors[0], report.errors
    assert "typeof(cls) <> 'integer'" in report.errors[0]
    assert Path(store.get_image(b)["path"]) == (moved / "b.jpg").resolve() and len(store.get_boxes(b)) == 2


@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_tidy_still_names_the_row_to_fix_when_a_box_class_number_is_not_an_integer(cfg, store, put, monkeypatch, literal):
    """DB 경로도 못 고치고 파일도 못 되돌리면 정리는 라벨을 파일 옆에 남기고 'DB 경로(id …)를 고칠 것' 으로 멈춘다 — 그 장에 정수가
    아닌 번호의 박스가 있으면 전에는 2.5 를 그 라벨에 '2.5 …' 줄로 남기고, 글자는 라벨 쓰기의 TypeError 가 그 알림을 덮었다(x-1).
    이제 라벨은 쓰지 않고(박스는 DB 에 있다) 알림은 그대로 낸다."""
    import shutil

    a = put("a.jpg", "approved")
    put_odd_box(store, a, literal)
    before = Path(store.get_image(a)["path"])
    real_move = shutil.move

    def move(src, dst):
        if Path(dst) == before:                                 # 되돌리기만 막는다
            raise PermissionError("다른 프로그램이 쓰는 중")
        return real_move(src, dst)

    def broken():
        raise RuntimeError("disk full")

    monkeypatch.setattr("autolabel.store._now", broken)       # move_row 가 파일을 옮긴 뒤 경로를 고칠 때 부른다
    monkeypatch.setattr(shutil, "move", move)
    with pytest.raises(RuntimeError, match=rf"DB 경로\(id {a}\)를 고칠 것"):
        tidy_approved(cfg, store)
    assert (cfg.labeled / "images" / "cam-1" / "a.jpg").exists() and store.get_image(a)["path"] == str(before)
    assert not list((cfg.labeled / "labels").rglob("*.txt"))   # 정수가 아닌 번호를 라벨 파일에 쓰지 않았다


def test_prune_deletes_only_rows_still_at_the_path_it_saw(cfg, store, put):
    a, b = put("a.jpg", "approved"), put("b.jpg", "pending")
    for i in (a, b):
        Path(store.get_image(i)["path"]).unlink()
    keep = put("keep1.jpg", "approved"), put("keep2.jpg", "approved"), put("keep3.jpg", "approved")
    seen = [(i, store.get_image(i)["path"]) for i in (a, b)]
    store.update_path(b, cfg.labeled / "images" / "b.jpg")       # 그새 다른 곳으로 옮겨졌다
    assert store.delete_missing(seen) == 1
    assert store.get_image(a) is None and store.get_image(b) is not None

    Path(store.get_image(keep[0])["path"]).unlink()
    report = prune_missing(cfg, store, max_ratio=1.0)            # b 도 새 경로에 파일이 없다
    assert (report.missing, report.deleted) == (2, 2) and store.get_image(keep[1]) is not None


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
    assert rep.outside == [str(sneaky_path)] and "밖을 가리켜 옮기지 않은 이미지 1장" in rep.summary()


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
