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
    assert "클래스 번호가 정수가 아니거나 좌표가 유한한 숫자가 아닌 박스 1개" in msg and "이미지 행이 없는 박스 1개" in msg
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


def test_one_project_from_a_newer_program_does_not_stop_the_others(cfg, tmp_path, monkeypatch, capsys):
    """더 새 프로그램이 만든 DB(스키마 번호가 큼)인 프로젝트 하나 때문에 서버 전체가 안 뜨지 않는다(2026-12-09 리뷰 — 전에는
    `DamagedDB` 만 잡아 `NewerSchema` 가 그대로 올라갔다). 그것만 빼고 알리고, 그 이름은 새 프로젝트가 가져가지 못한다. DB 는
    건드리지 않는다. 모두 그러면 그 글로 멈춘다."""
    import copy

    from fastapi.testclient import TestClient

    from autolabel import config as config_mod
    from autolabel.config import Config
    from autolabel.integrity import NewerSchema
    from autolabel.projects import Project
    from autolabel.server import create_multi_app
    from autolabel.store import SCHEMA_VERSION

    monkeypatch.setattr(config_mod, "ROOT", tmp_path / "root")

    def project(name):
        raw_cfg = copy.deepcopy(cfg.raw)
        d = tmp_path / name
        d.mkdir()
        raw_cfg["data"].update(db=str(d / "labeling.db"), classes_txt=str(d / "classes.txt"), cameras=str(d / "cameras.yaml"))
        c = Config(raw_cfg, tmp_path / f"{name}.yaml")
        Store(c.db).set_classes(["car", "person"])
        return Project(name, name.upper(), c.path, c)

    good, newer = project("good"), project("newer")
    with raw(newer.cfg.db) as con:
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    before = newer.cfg.db.read_bytes()
    app = create_multi_app([good, newer], bind_host="127.0.0.1")
    out = capsys.readouterr().out
    assert "[경고] 프로젝트 'NEWER' (newer) 는 띄우지 않았습니다" in out and "더 새 프로그램" in out, out
    assert [p.name for p in app.state.projects] == ["good"]
    client = TestClient(app, base_url="http://127.0.0.1:7860")
    assert client.get("/p/good/api/state").status_code == 200
    assert client.get("/p/newer/api/state").status_code == 404
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"x")
    r = client.post("/api/projects", json={"name": "newer", "title": "", "weights": str(weights), "classes": []})
    assert r.status_code == 409 and "'NEWER'" in r.json()["detail"], r.text
    assert newer.cfg.db.read_bytes() == before              # 열지도 쓰지도 않았다
    with pytest.raises(NewerSchema):
        create_multi_app([newer], bind_host="127.0.0.1")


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


def test_repair_leaves_a_db_from_a_newer_program_alone(store, one, cfg, monkeypatch, capsys):
    """스키마 번호가 이 프로그램보다 큰 DB(2026-12-07 리뷰) — Store 는 열지 않는데 repair --apply 는 이 판의 규칙으로 줄을 지웠다(더 새
    판에서는 정상일 수 있는 줄). 이제 보기도 지우기도 하지 않고, 사본도 뜨지 않는다. 명령은 traceback 없이 [중단]."""
    from autolabel.integrity import NewerSchema
    from autolabel.store import SCHEMA_VERSION

    damage(store.db_path, one)
    with raw(store.db_path) as con:
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    for apply in (False, True):
        with pytest.raises(NewerSchema) as err:
            repair(store.db_path, apply=apply)
        assert err.value.found == SCHEMA_VERSION + 1 and "더 새 프로그램" in str(err.value)
    assert found(store.db_path) == ALL                     # 줄은 그대로
    assert not (store.db_path.parent / "backups").exists() or not any(
        p.name.startswith("labeling_before_repair_") for p in (store.db_path.parent / "backups").iterdir())
    monkeypatch.setattr(cli.Config, "load", classmethod(lambda _c, _p=None: cfg))
    assert cli.cmd_repair(argparse.Namespace(config=None, apply=True)) == 2
    assert "[중단]" in capsys.readouterr().out and found(store.db_path) == ALL


def test_repair_checks_the_schema_again_inside_the_deleting_transaction(store, one, monkeypatch):
    """사본을 뜨는 사이 새 프로그램이 DB 를 올렸다 — 지우는 트랜잭션 안에서 다시 보고 아무것도 지우지 않는다."""
    from autolabel import store as store_mod
    from autolabel.integrity import NewerSchema
    from autolabel.store import SCHEMA_VERSION

    damage(store.db_path, one)
    real = store_mod.copy_db

    def copy_then_upgrade(src, dst):
        real(src, dst)
        with raw(src) as con:
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")

    monkeypatch.setattr(store_mod, "copy_db", copy_then_upgrade)
    with pytest.raises(NewerSchema):
        repair(store.db_path, apply=True)
    assert found(store.db_path) == ALL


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


def test_repair_deletes_a_polygon_that_is_not_utf8(store, one):
    """앱 밖에서 TEXT 로 넣은 깨진 UTF-8 poly — 검사는 잡는데 repair --apply 가 지울 줄을 기록하려고 읽다 sqlite3 의 'Could not decode
    to UTF-8' 로 지우기 전에 멈춰, 앱으로는 고칠 수 없었다. 이제 그 값은 {"raw_text_hex": …} 로 적고 지운다."""
    drop_triggers(store.db_path)
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.2, 0.2, CAST(X'808182' AS TEXT))",
                    (one,))
    assert found(store.db_path) == {"bad_masks": 1}
    done = repair(store.db_path, apply=True)
    assert done["counts"] == {"bad_masks": 1}
    log = done["log"].read_text(encoding="utf-8")
    assert '"poly": {"raw_text_hex": "808182"}' in log, log
    assert len(Store(store.db_path).get_masks(one)) == 1


def test_an_image_id_that_is_not_utf8_text_is_found_not_a_crash(store, one):
    """이미지 행이 없는 박스의 image_id 가 깨진 UTF-8 글자여도 열 때 검사가 sqlite3 오류로 멈추지 않고 손상으로 센다. 알림에 정수
    id 가 없으면 빈 괄호 '(이미지 id )' 대신 그런 줄의 수를 말한다."""
    drop_triggers(store.db_path)
    with raw(store.db_path) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (CAST(X'80' AS TEXT), 1, 0.5, 0.5, 0.1, 0.1)")
    with pytest.raises(DamagedDB) as err:
        Store(store.db_path)
    msg = str(err.value)
    assert "이미지 행이 없는 박스 1개 (image_id 가 정수가 아닌 줄 1개)" in msg and "이미지 id )" not in msg, msg
    assert repair(store.db_path, apply=True)["counts"] == {"orphan_boxes": 1}
    Store(store.db_path)


def test_describe_names_integer_ids_and_counts_the_rest():
    msg = integrity.describe(integrity.Found({"orphan_boxes": [(1, 5), (2, None), (3, None)]}), "x.db")
    assert "이미지 행이 없는 박스 3개 (이미지 id 5 · image_id 가 정수가 아닌 줄 2개)" in msg, msg


INF = ["9e999", "-9e999"]


@pytest.mark.parametrize("value", INF)
def test_infinite_box_and_rectangle_coordinates_are_refused(store, one, value):
    """박스·사각형 좌표의 inf 는 숫자라 전에는 트리거도 검사도 지났다 — 앱은 쓰지 않고(`Box.is_valid`·`masks._clean_rect`), 화면에는
    null 로 나가 그림·라벨 파일을 깨뜨렸다."""
    with raw(store.db_path) as con:
        with pytest.raises(sqlite3.DatabaseError, match="유한한 숫자"):
            con.execute(f"INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, 1, 0.5, {value}, 0.1, 0.1)", (one,))
        with pytest.raises(sqlite3.DatabaseError, match="유한한 숫자"):
            con.execute(f"UPDATE boxes SET w = {value} WHERE image_id = ?", (one,))
        with pytest.raises(sqlite3.DatabaseError, match="유한한 숫자"):
            con.execute(f"INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 0.1, 0.1, {value}, 0.2)", (one,))
        with pytest.raises(sqlite3.DatabaseError, match="유한한 숫자"):
            con.execute(f"UPDATE masks SET y1 = {value} WHERE image_id = ?", (one,))


def test_infinite_coordinates_written_without_triggers_are_damage(store, one):
    drop_triggers(store.db_path)
    with raw(store.db_path) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (?, 1, 9e999, 0.5, 0.1, 0.1)", (one,))
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2) VALUES (?, 0.1, -9e999, 0.2, 0.2)", (one,))
    assert found(store.db_path) == {"odd_boxes": 1, "bad_masks": 1}
    with pytest.raises(DamagedDB, match="좌표가 유한한 숫자가 아닌 박스 1개"):
        Store(store.db_path)
    assert repair(store.db_path, apply=True)["counts"] == {"odd_boxes": 1, "bad_masks": 1}
    s = Store(store.db_path)
    assert [b.cls for b in s.get_boxes(one)] == [2] and len(s.get_masks(one)) == 1


def test_the_smallest_64bit_integer_is_a_polygon_number_not_an_overflow(store, one):
    """-9223372036854775808 은 float 로 읽히는 꼭짓점이다 — 전에는 abs() 가 SQLite 의 'integer overflow' 오류를 내 트리거가 이 줄을
    막고, 트리거 없이 들어간 DB 는 열 때 검사가 sqlite3 오류로 멈췄다(DamagedDB 가 아니라)."""
    poly = "[[-9223372036854775808, 0.1], [0.2, 0.3], [9223372036854775807, 0.5]]"
    with raw(store.db_path) as con:
        con.execute("INSERT INTO masks (image_id, x1, y1, x2, y2, poly) VALUES (?, 0.1, 0.1, 0.3, 0.2, ?)", (one, poly))
    assert found(store.db_path) == {}
    assert len(store.get_masks(one)) == 2


def test_repair_only_looking_opens_the_db_read_only(store, one, monkeypatch):
    damage(store.db_path, one)
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(integrity.sqlite3, "connect", lambda *a, **k: opened.append((a, k)) or real(*a, **k))
    assert repair(store.db_path)["counts"] == ALL
    assert len(opened) == 1 and str(opened[0][0][0]).endswith("?mode=ro") and opened[0][1].get("uri") is True


def test_a_new_project_cannot_take_the_names_of_a_skipped_damaged_project(cfg, tmp_path, monkeypatch, capsys):
    """손상돼 띄우지 않은 프로젝트도 이름·학습 폴더·WSL 이름·데이터 폴더는 그것의 것이다 — 전에는 겹침 검사가 띄운 목록만 보아 새
    프로젝트가 그 이름을 가져갔고, 손상을 고친 뒤 다시 켜면 서로 덮었다."""
    import copy

    from fastapi.testclient import TestClient

    from autolabel import config as config_mod
    from autolabel.config import Config
    from autolabel.projects import Project
    from autolabel.server import create_multi_app

    monkeypatch.setattr(config_mod, "ROOT", tmp_path / "root")
    projects = []
    for name in ("good", "bad"):
        raw_cfg = copy.deepcopy(cfg.raw)
        d = tmp_path / name
        d.mkdir()
        raw_cfg["data"].update(db=str(d / "labeling.db"), classes_txt=str(d / "classes.txt"), cameras=str(d / "cameras.yaml"))
        raw_cfg.setdefault("wsl", {}).update(name=f"{name}_wsl", dataset=f"~/datasets/{name}_ds")
        raw_cfg.setdefault("train", {}).setdefault("overrides", {})["name"] = f"{name}_run"
        c = Config(raw_cfg, tmp_path / f"{name}.yaml")
        Store(c.db).set_classes(["car", "person"])
        projects.append(Project(name, name.upper(), c.path, c))
    drop_triggers(projects[1].cfg.db)
    with raw(projects[1].cfg.db) as con:
        con.execute("INSERT INTO boxes (image_id, cls, cx, cy, w, h) VALUES (77777, 1, 0.5, 0.5, 0.1, 0.1)")
    app = create_multi_app(projects, bind_host="127.0.0.1")
    capsys.readouterr()
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"x")
    client = TestClient(app, base_url="http://127.0.0.1:7860")
    for taken in ("bad", "bad_run", "bad_wsl", "bad_ds"):
        r = client.post("/api/projects", json={"name": taken, "title": "", "weights": str(weights), "classes": []})
        assert r.status_code == 409 and "'BAD'" in r.json()["detail"], (taken, r.text)
    assert not (tmp_path / "root").exists()
