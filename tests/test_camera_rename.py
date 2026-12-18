"""카메라 키 바꾸기의 계획 (camera_rename.plan_rename) — 파일이 없는 행끼리 새 경로가 겹치면 아무것도 바꾸기 전에 막는다
(2026-11-29, Gemini 리뷰). 전에는 파일 겹침만 봐서, 두 행이 같은 경로가 되면 DB 를 바꾸는 트랜잭션이 UNIQUE 로 실패한 뒤에야
되돌렸다. 키 바꾸기 전체(링크·DB·등록 파일)는 tests/test_image_relpath.py 와 서버 테스트가 본다.
"""
from __future__ import annotations

import pytest

from autolabel import camera_rename
from autolabel.camera_rename import RenameBlocked, backup_path, plan_rename


def put(store, path) -> int:
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 1920, "height": 1080, "status": "pending",
                         "boxes": [], "camera": "cam-01"}])
    with store.connect() as con:
        return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])


def test_two_rows_without_files_that_would_get_the_same_new_path_block(cfg, store):
    day = cfg.unlabeled.resolve() / "cam-01" / "20261129"
    a = put(store, day / "cam-01_120000_000.jpg")    # 앞머리 cam-01_ → cam-09_
    b = put(store, day / "cam-09_120000_000.jpg")    # 앞머리가 이미 새 키 — 이름 그대로
    with pytest.raises(RenameBlocked, match="겹칩니다") as e:
        plan_rename(cfg, store, "cam-01", "cam-09")
    assert f"id {a}" in str(e.value) and f"id {b}" in str(e.value)


def test_a_link_in_the_camera_folder_that_leads_outside_blocks_the_rename(cfg, store, tmp_path):
    """카메라 폴더 안의 링크가 밖을 가리키면 키 바꾸기를 막는다 (2026-12-09 Gemini 묶음 15 P2-4) — `rglob` 은 Windows 정션 안으로
    들어가서, 전에는 바깥 파일까지 옮길 목록에 넣었고(새 이름을 만든 뒤 옛 이름을 지운다) 바깥 자리에서 그 파일이 없어졌다. 파일
    링크도 같다(푼 자리가 밖). 파일 링크를 못 만드는 Windows 에서는 정션으로 — 건너뛰지 않게."""
    import os

    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret.jpg").write_bytes(b"not ours")
    cam = cfg.unlabeled / "cam-01"
    cam.mkdir(parents=True)
    (cam / "cam-01_120000_000.jpg").write_bytes(b"ours")
    try:
        os.symlink(outside / "secret.jpg", cam / "cam-01_120001_000.jpg")
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(outside), str(cam / "linked"))
    with pytest.raises(RenameBlocked, match="링크"):
        plan_rename(cfg, store, "cam-01", "cam-09")
    assert (outside / "secret.jpg").read_bytes() == b"not ours"


def test_rows_without_files_still_get_new_paths(cfg, store):
    day = cfg.unlabeled.resolve() / "cam-01" / "20261129"
    i = put(store, day / "cam-01_120000_000.jpg")
    plan = plan_rename(cfg, store, "cam-01", "cam-09")
    assert plan.moves == [(i, str(day / "cam-01_120000_000.jpg"),
                           str(cfg.unlabeled.resolve() / "cam-09" / "20261129" / "cam-09_120000_000.jpg"))]


def test_two_renames_in_the_same_second_keep_both_db_copies(cfg, store, monkeypatch):
    """2026-12-18 2차 리뷰 P3-01 — 사본 이름이 초 단위 시각뿐이라 같은 초에 키를 두 번 바꾸면 둘째 사본이 첫 바꾸기 전의 사본을 덮었다.
    이제 `_2`·`_3` 을 붙인다(뜨는 중의 `.tmp` 가 있는 이름도 피한다). 하루 사본 정리(`_YYYYMMDD`)에는 여전히 걸리지 않는다."""
    import datetime as dt

    class Frozen(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 9, 0, 0)

    monkeypatch.setattr(camera_rename, "datetime", Frozen)
    first = store.backup_to(backup_path(cfg.db))
    (first.parent / f"{cfg.db.stem}_camrename_20261218_090000_2.db.tmp").write_bytes(b"")     # 다른 쪽이 뜨는 중
    second = store.backup_to(backup_path(cfg.db))
    assert first.name == f"{cfg.db.stem}_camrename_20261218_090000.db"
    assert second.name == f"{cfg.db.stem}_camrename_20261218_090000_3.db"
    assert first.exists() and second.exists() and first.read_bytes()[:16] == b"SQLite format 3\x00"
