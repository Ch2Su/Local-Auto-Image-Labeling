"""DB 무결성 (`autolabel/integrity.py`, 스키마 4 — 사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위 D1·D3·D5).

- 트리거가 앱 밖 sqlite3 의 쓰기도 막는다: 정수가 아닌 클래스 번호·숫자가 아닌 좌표(D1), 이미지 행이 없는 박스·영역(D3),
  읽을 수 없는 영역(D5). 외래 키를 끈 연결이 images 를 지워도 박스·영역이 함께 지워진다.
- 트리거를 지운 뒤 쓴 손상은 열 때 잡는다 — `Store` 는 아무것도 쓰지 않고 `DamagedDB`, 읽기 전용 도구는 `open_readonly` 가 같은 검사.
- `labeler.py repair` 는 보기만(기본) 또는 사본을 뜬 뒤 그 줄을 지운다(`--apply`).
"""

from __future__ import annotations

import argparse
import contextlib
import sqlite3

import pytest

from autolabel import cli, integrity
from autolabel.integrity import DamagedDB, open_readonly, repair
from autolabel.store import Store
from helpers import box


@contextlib.contextmanager
def raw(db):
    """앱 밖 sqlite3 처럼 — 외래 키를 끈(기본), 자동 커밋 연결. 끝나면 닫는다(WAL 이라 열어 둔 연결이 체크포인트를 미룬다)."""
    con = sqlite3.connect(db, isolation_level=None)
    try:
        yield con
    finally:
        con.close()


def drop_triggers(db) -> None:
    with raw(db) as con:
        for name in integrity.TRIGGER_NAMES:
            con.execute(f"DROP TRIGGER IF EXISTS {name}")


def dump(db) -> list[str]:
    """DB 의 내용 전부(스키마·줄·user_version) — WAL 이라 파일 바이트는 체크포인트만으로도 바뀌어 내용으로 견준다."""
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return [*con.iterdump(), f"user_version={con.execute('PRAGMA user_version').fetchone()[0]}"]
    finally:
        con.close()


def found(db) -> dict[str, int]:
    """열 때 검사(`integrity.check`)가 세는 손상 — 연결은 닫는다."""
    with contextlib.closing(sqlite3.connect(db)) as con:
        return integrity.check(con).counts()


@pytest.fixture
def one(store, add_image):
    """박스 하나·영역 하나가 든 이미지 id."""
    i = add_image("a.jpg", boxes=[box(cls=2)])
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 0.1, 0.1, 0.2, 0.2)", (i,))
    return i


def test_a_new_db_has_the_triggers(store):
    with raw(store.db_path) as con:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert set(integrity.TRIGGER_NAMES) <= have


@pytest.mark.parametrize("cls", [2.5, "car", b"\x02"])
def test_a_box_with_a_class_number_that_is_not_an_integer_is_refused(store, one, cls):
    """트리거의 글로 본다 — NULL 은 열의 NOT NULL 이 먼저 막아 트리거를 시험하지 못한다."""
    with raw(store.db_path) as con, pytest.raises(sqlite3.DatabaseError, match="클래스 번호는 정수"):
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, ?, 0.5, 0.5, 0.1, 0.1)", (one, cls))
    with raw(store.db_path) as con, pytest.raises(sqlite3.DatabaseError, match="클래스 번호는 정수"):
        con.execute("UPDATE boxes SET cls = ? WHERE image_id = ?", (cls, one))
    assert [b.cls for b in store.get_boxes(one)] == [2]


@pytest.mark.parametrize("value", ["x", b"\x00"])
def test_a_box_with_coordinates_that_are_not_numbers_is_refused(store, one, value):
    with raw(store.db_path) as con, pytest.raises(sqlite3.DatabaseError):
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, 1, ?, 0.5, 0.1, 0.1)", (one, value))


def test_values_the_column_affinity_turns_into_integers_are_accepted(store, one):
    """INTEGER 친화성이 1.0·'1' 을 정수로 바꾼 뒤 트리거에 닿는다 — 앱 밖에서 쓴 이런 줄은 손상이 아니다."""
    with raw(store.db_path) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, 1.0, 0.5, 0.5, 0.1, 0.1)", (one,))
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, '3', '0.5', 0.5, 0.1, 0.1)", (one,))
        assert con.execute("SELECT typeof(cls) FROM boxes WHERE image_id = ? AND cls IN (1, 3)", (one,)).fetchall() \
            == [("integer",), ("integer",)]
    assert found(store.db_path) == {}


def test_boxes_and_regions_need_their_image(store, one):
    with raw(store.db_path) as con:
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (99999, 1, 0.5, 0.5, 0.1, 0.1)")
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (99999, 0.1, 0.1, 0.2, 0.2)")
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("UPDATE boxes SET image_id = 99999 WHERE image_id = ?", (one,))
        with pytest.raises(sqlite3.DatabaseError, match="image_id 는 있는 이미지"):
            con.execute("UPDATE masks SET image_id = 99999 WHERE image_id = ?", (one,))
        for col in ("id", "rowid", "oid", "_rowid_"):      # id 를 바꾸면 박스가 이미지 행을 잃는다 — rowid 는 id 의 다른 이름
            with pytest.raises(sqlite3.DatabaseError, match="id 는 바꿀 수 없습니다"):
                con.execute(f"UPDATE images SET {col} = 99999 WHERE id = ?", (one,))
        con.execute("UPDATE images SET status = 'approved' WHERE id = ?", (one,))     # id 를 안 바꾸는 쓰기는 그대로
    assert found(store.db_path) == {}


HUGE = "1" + "0" * 400          # json_type 은 'integer' 인데 float 로 못 바꾼다(OverflowError)
VERY_HUGE = "1" + "0" * 5000    # 파이썬 json.loads 가 숫자 글자 수 한도(4300)로 ValueError
BAD_POLYS = ["not json", "[[0.1, 0.1], [0.2, 0.2]]", '{"a": 1}', "[1, 2, 3]",
             '[[0.1, 0.1], [0.2, "x"], [0.3, 0.1]]', "[[0.1, 0.1, 0.1], [0.2, 0.2], [0.3, 0.1]]",
             f"[[{HUGE}, 0.1], [0.2, 0.3], [0.4, 0.5]]", f"[[0.1, -{HUGE}], [0.2, 0.3], [0.4, 0.5]]",
             f"[[{VERY_HUGE}, 0.1], [0.2, 0.3], [0.4, 0.5]]", "[[1e999, 0.1], [0.2, 0.3], [0.4, 0.5]]"]


@pytest.mark.parametrize("poly", BAD_POLYS, ids=range(len(BAD_POLYS)))
def test_a_region_that_cannot_be_read_is_refused(store, one, poly):
    with raw(store.db_path) as con, pytest.raises(sqlite3.DatabaseError):
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.3, 0.2, ?)", (one, poly))
    with raw(store.db_path) as con, pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE masks SET poly = ? WHERE image_id = ?", (poly, one))


@pytest.mark.parametrize("poly", BAD_POLYS[6:], ids=["huge", "minus huge", "very huge", "1e999"])
def test_a_polygon_number_too_big_for_a_float_is_damage(store, one, poly):
    """트리거를 지운 뒤 쓴 아주 큰 수의 꼭짓점 — 전에는 json_type 만 보아 검사를 지나고, 열린 뒤 `masks.from_row` 의 float() 가
    OverflowError 로 화면 상태·학습 세트·내보내기를 모두 멈췄다(repair 도 못 찾았다). 이제 손상으로 세어 열지 않고 repair 가 지운다."""
    drop_triggers(store.db_path)
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.3, 0.2, ?)", (one, poly))
    assert found(store.db_path) == {"bad_masks": 1}
    with pytest.raises(DamagedDB, match="다각형 JSON 이 깨짐"):
        Store(store.db_path)
    assert repair(store.db_path, apply=True)["counts"] == {"bad_masks": 1}
    assert len(Store(store.db_path).get_masks(one)) == 1


def test_the_largest_float_is_still_a_polygon_number(store, one):
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.3, 0.2, ?)",
                    (one, "[[1.7976931348623157e308, 0.1], [-1e308, 0.3], [0.4, 0.5]]"))
    assert found(store.db_path) == {}
    assert len(store.get_masks(one)) == 2


def test_rectangles_and_polygons_the_app_writes_are_accepted(store, one):
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.3, 0.2, ?)",
                    (one, "[[0.1, 0.1], [0.3, 0.1], [0.2, 0.2]]"))
        with pytest.raises(sqlite3.DatabaseError):
            con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 'a', 0.1, 0.2, 0.2)", (one,))
    assert len(store.get_masks(one)) == 2


def test_deleting_an_image_with_foreign_keys_off_takes_its_boxes_and_regions(store, one):
    with raw(store.db_path) as con:
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 0
        con.execute("DELETE FROM images WHERE id = ?", (one,))
        assert con.execute("SELECT COUNT(*) FROM boxes WHERE image_id = ?", (one,)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM masks WHERE image_id = ?", (one,)).fetchone()[0] == 0


def damage(db, image_id) -> None:
    """트리거를 지우고 D1·D3·D5 를 하나씩 쓴다(앱이 켜져 있는 동안 밖에서 트리거까지 지운 경우)."""
    drop_triggers(db)
    with raw(db) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, 2.5, 0.5, 0.5, 0.1, 0.1)", (image_id,))
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (77777, 1, 0.5, 0.5, 0.1, 0.1)")
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.2, 0.2, 'broken')",
                    (image_id,))
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (88888, 0.1, 0.1, 0.2, 0.2)")


ALL = {"odd_boxes": 1, "orphan_boxes": 1, "bad_masks": 1, "orphan_masks": 1}


def test_a_damaged_db_is_not_opened_and_nothing_is_written(store, one):
    damage(store.db_path, one)
    before = dump(store.db_path)
    with pytest.raises(DamagedDB) as err:
        Store(store.db_path)
    msg = str(err.value)
    assert "클래스 번호가 정수가 아니거나 좌표가 숫자가 아닌 박스 1개" in msg and "이미지 행이 없는 박스 1개" in msg
    assert "다각형 JSON 이 깨짐) 1개" in msg and "이미지 행이 없는 가릴 영역 1개 (이미지 id 88888)" in msg
    assert str(one) in msg and "repair" in msg
    assert err.value.found.counts() == ALL
    assert dump(store.db_path) == before
    assert not (store.db_path.parent / "backups").exists() or not any((store.db_path.parent / "backups").iterdir())


def test_read_only_tools_refuse_the_same_db(store, one):
    con = open_readonly(store.db_path)                 # 손상이 없으면 읽기 전용 연결
    try:
        assert con.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            con.execute("DELETE FROM boxes")
    finally:
        con.close()
    damage(store.db_path, one)
    with pytest.raises(DamagedDB):
        open_readonly(store.db_path)
    with pytest.raises(FileNotFoundError):
        open_readonly(store.db_path.parent / "none.db")


def test_repair_shows_then_deletes_after_a_copy(store, one):
    damage(store.db_path, one)
    seen = repair(store.db_path)
    assert seen == {"counts": ALL, "backup": None, "log": None}
    assert found(store.db_path) == seen["counts"]      # 보기만 — 그대로
    done = repair(store.db_path, apply=True)
    assert done["counts"] == seen["counts"]
    assert done["backup"].name.startswith("labeling_before_repair_") and done["backup"].parent.name == "backups"
    assert found(done["backup"]) == seen["counts"]     # 사본은 지우기 전 그대로
    log = done["log"].read_text(encoding="utf-8")
    assert '"cls": 2.5' in log and '"image_id": 77777' in log and '"poly": "broken"' in log and '"image_id": 88888' in log
    s = Store(store.db_path)                           # 이제 열리고, 지운 트리거도 다시 생긴다
    assert [b.cls for b in s.get_boxes(one)] == [2] and len(s.get_masks(one)) == 1
    with raw(store.db_path) as con:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert set(integrity.TRIGGER_NAMES) <= have
    assert repair(store.db_path) == {"counts": {}, "backup": None, "log": None}


def test_a_row_damaged_two_ways_is_counted_once(store, one):
    """정수가 아니면서 이미지 행도 없는 박스 한 줄 — 전에는 두 키에 다 들어 알림·repair 가 '2개 지웠다' 고 했다. 앞의 키에만 센다.
    기록의 BLOB 값은 글자와 갈리게 {"blob_hex": …} 로 적는다."""
    drop_triggers(store.db_path)
    with raw(store.db_path) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (77777, 2.5, 0.5, 0.5, 0.1, 0.1)")
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, x'01', 0.5, 0.5, 0.1, 0.1)", (one,))
    assert found(store.db_path) == {"odd_boxes": 2}
    with pytest.raises(DamagedDB) as err:
        Store(store.db_path)
    assert "이미지 행이 없는" not in str(err.value)
    done = repair(store.db_path, apply=True)
    assert done["counts"] == {"odd_boxes": 2}
    log = done["log"].read_text(encoding="utf-8")
    assert "이미지 행이 없는" not in log and '"cls": {"blob_hex": "01"}' in log, log


def test_an_older_trigger_definition_is_replaced_when_the_db_is_opened(store, one):
    """앞 판의 코드가 단 트리거(`UPDATE OF id` — rowid 로 비켜 갔다)는 열 때 지금 정의로 바꿔 단다 — 행은 그대로라 사본은 뜨지 않는다."""
    with raw(store.db_path) as con:
        con.execute("DROP TRIGGER ok_images_id")
        con.execute("CREATE TRIGGER ok_images_id BEFORE UPDATE OF id ON images WHEN OLD.id <> NEW.id "
                    "BEGIN SELECT RAISE(ABORT, 'old'); END")
    before = dump(store.db_path)
    Store(store.db_path)
    assert dump(store.db_path) != before
    with raw(store.db_path) as con:
        (sql,) = con.execute("SELECT sql FROM sqlite_master WHERE name = 'ok_images_id'").fetchone()
        assert sql == dict(integrity._TRIGGER_DEFS)["ok_images_id"]
        with pytest.raises(sqlite3.DatabaseError, match="id 는 바꿀 수 없습니다"):
            con.execute("UPDATE images SET rowid = 99999 WHERE id = ?", (one,))
    backups = store.db_path.parent / "backups"
    assert not backups.exists() or not any(backups.iterdir())
    with raw(store.db_path) as con:                    # 같으면 다시 쓰지 않는다
        assert integrity.install(con) == []


def test_one_damaged_project_does_not_stop_the_others(cfg, tmp_path, capsys):
    """여러 프로젝트를 띄울 때 한 프로젝트의 DB 가 손상이면 그것만 빼고 알린다 — 전에는 DamagedDB 가 그대로 올라가 멀쩡한
    프로젝트까지 검수할 수 없었다. 모두 손상이면 그 글로 멈춘다."""
    import copy

    from fastapi.testclient import TestClient

    from autolabel.config import Config
    from autolabel.projects import Project
    from autolabel.server import create_multi_app

    def project(name):
        raw_cfg = copy.deepcopy(cfg.raw)
        d = tmp_path / name
        d.mkdir()
        raw_cfg["data"].update(db=str(d / "labeling.db"), classes_txt=str(d / "classes.txt"), cameras=str(d / "cameras.yaml"))
        c = Config(raw_cfg, tmp_path / f"{name}.yaml")
        s = Store(c.db)
        s.set_classes(["car", "person"])
        s.ingest_batch([{"path": str(tmp_path / "img" / f"{name}.jpg"), "source": "legacy", "width": 64, "height": 36,
                         "status": "pending", "boxes": [box(cls=0)]}])
        return Project(name, name.upper(), c.path, c)

    good, bad = project("good"), project("bad")
    drop_triggers(bad.cfg.db)
    with raw(bad.cfg.db) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (77777, 1, 0.5, 0.5, 0.1, 0.1)")
    app = create_multi_app([good, bad], bind_host="127.0.0.1")
    out = capsys.readouterr().out
    assert "[경고] 프로젝트 'BAD' (bad) 는 띄우지 않았습니다" in out and "이미지 행이 없는 박스 1개" in out, out
    assert [p.name for p in app.state.projects] == ["good"]
    client = TestClient(app, base_url="http://127.0.0.1:7860")
    assert [p["name"] for p in client.get("/api/projects").json()["projects"]] == ["good"]
    assert client.get("/p/good/api/state").status_code == 200
    with pytest.raises(DamagedDB):
        create_multi_app([bad], bind_host="127.0.0.1")


def test_repair_does_not_overwrite_an_earlier_copy(store, one):
    damage(store.db_path, one)
    first = repair(store.db_path, apply=True)["backup"]
    damage(store.db_path, one)
    second = repair(store.db_path, apply=True)["backup"]
    assert first != second and first.exists() and second.exists()


def test_the_repair_command(store, one, cfg, monkeypatch, capsys):
    monkeypatch.setattr(cli.Config, "load", classmethod(lambda _c, _p=None: cfg))
    assert cli.cmd_repair(argparse.Namespace(config=None, apply=False)) == 0
    assert "고칠 줄이 없습니다" in capsys.readouterr().out
    damage(store.db_path, one)
    assert cli.cmd_repair(argparse.Namespace(config=None, apply=False)) == 1
    out = capsys.readouterr().out
    assert "이미지 행이 없는 박스: 1개" in out and "--apply" in out
    assert cli.cmd_repair(argparse.Namespace(config=None, apply=True)) == 0
    assert "지우기 전의 DB 사본" in capsys.readouterr().out
    Store(cfg.db)


def test_an_old_db_without_the_polygon_column_is_checked_by_its_coordinates(tmp_path):
    """poly 열이 생기기 전의 DB — 열 때 열을 더하기 전에 보니 좌표만 본다."""
    db = tmp_path / "old.db"
    s = Store(db)
    s.set_classes(["car"])
    s.ingest_batch([{"path": str(tmp_path / "a.jpg"), "source": "legacy", "width": 64, "height": 36,
                     "status": "pending", "boxes": [box(cls=0)]}])
    drop_triggers(db)
    with raw(db) as con:
        con.execute("ALTER TABLE masks DROP COLUMN poly")
        (i,) = con.execute("SELECT id FROM images").fetchone()
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 0.1, 0.1, 0.2, 0.2)", (i,))
        assert not integrity.check(con)
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 'a', 0.1, 0.2, 0.2)", (i,))
        assert integrity.check(con).counts() == {"bad_masks": 1}
