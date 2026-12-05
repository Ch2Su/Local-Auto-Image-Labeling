"""DB 무결성 — 앱 밖(sqlite3 등)에서 쓴 '앱이 쓰지 않는 꼴' 의 줄을 **열 때 한 번** 보고, 스키마 4 의 트리거가 그런 쓰기를 막는다.

설계는 docs/db-integrity-design.md (사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위는 D1·D3·D5). 지키는 것:

- D1 `boxes` — 클래스 번호는 정수, 좌표(cx·cy·w·h)는 숫자다(INTEGER·REAL 친화성이 `1.0`·`'1'` 을 먼저 바꾼다 — 남는 것은
  2.5·'car'·BLOB 같은 줄뿐이다).
- D3 `boxes`·`masks` — 그 이미지 행이 있다(외래 키를 끈 연결이 images 를 지워도 `gone_images` 트리거가 함께 지운다).
- D5 `masks` — 좌표는 숫자, `poly` 는 NULL(사각형)이거나 [x, y] 숫자 쌍 3개 이상의 JSON 배열(`masks.from_row` 가 읽는 꼴).

그래서 이 아래의 코드(store·health·split·export·trainer·도구)는 그런 줄이 없다고 보고 쓴다 — 쓰는 곳마다 다시 막지 않는다.

지키지 않는 것(설계 문서 '위험'): 앱이 켜져 있는 동안 밖에서 **트리거까지** 지우면 다음에 열 때까지 모른다. `INSERT OR REPLACE`
로 images 행을 바꾸면 지워진 쪽의 DELETE 트리거가 돌지 않아(SQLite 의 `recursive_triggers` 가 꺼져 있다) 박스가 이미지 행 없이
남을 수 있다 — 둘 다 다음에 열 때 `check` 가 잡는다. 클래스 번호의 빈 자리(D2)·목록에 없는 번호(D4)는 이 모듈이 보지 않는다
(그대로 `store.class_numbering_problem`·adopt 흐름).

손상이 있으면 `Store` 가 `DamagedDB` 로 열지 않고, 고치는 길은 `labeler.py repair`(`repair` — 보기만, `--apply` 면 사본을 뜬 뒤
그 줄을 지운다).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

_NUM = "IN ('integer', 'real')"


def box_ok(p: str = "") -> str:
    """박스 줄이 앱이 쓰는 꼴인가(D1)의 SQL 식 — p 는 열 앞에 붙일 것(트리거의 'NEW.', 별칭 'b.')."""
    return (f"typeof({p}cls) = 'integer' AND typeof({p}cx) {_NUM} AND typeof({p}cy) {_NUM}"
            f" AND typeof({p}w) {_NUM} AND typeof({p}h) {_NUM}")


def mask_ok(p: str = "", poly: bool = True) -> str:
    """가릴 영역 줄을 읽을 수 있는가(D5)의 SQL 식. CASE 로 차례를 못 박는다 — json_* 함수는 깨진 JSON 에서 오류를 낸다.
    poly=False 는 poly 열이 아직 없는 옛 DB(열 때 더하기 전에 본다) — 좌표만 본다."""
    coords = f"typeof({p}x1) {_NUM} AND typeof({p}y1) {_NUM} AND typeof({p}x2) {_NUM} AND typeof({p}y2) {_NUM}"
    if not poly:
        return coords
    return (f"{coords} AND "
            f"(CASE WHEN {p}poly IS NULL THEN 1 WHEN typeof({p}poly) <> 'text' THEN 0 WHEN NOT json_valid({p}poly) THEN 0 "
            f"WHEN json_type({p}poly) <> 'array' THEN 0 WHEN json_array_length({p}poly) < 3 THEN 0 "
            f"ELSE NOT EXISTS (SELECT 1 FROM json_each({p}poly) e WHERE e.type <> 'array' OR json_array_length(e.value) <> 2"
            f" OR json_type(e.value, '$[0]') NOT {_NUM} OR json_type(e.value, '$[1]') NOT {_NUM}) END)")


# (키, 사람이 읽을 이름, 그 줄의 (id, image_id) 를 고르는 SQL, 그 줄을 찾는 SQL(사람에게 보일 것))
_CHECKS = (
    ("odd_boxes", "클래스 번호가 정수가 아니거나 좌표가 숫자가 아닌 박스",
     f"SELECT id, image_id FROM boxes WHERE NOT ({box_ok()})"),
    ("orphan_boxes", "이미지 행이 없는 박스",
     "SELECT id, image_id FROM boxes b WHERE NOT EXISTS (SELECT 1 FROM images i WHERE i.id = b.image_id)"),
    ("bad_masks", "읽을 수 없는 가릴 영역(좌표가 숫자가 아니거나 다각형 JSON 이 깨짐)",
     f"SELECT id, image_id FROM masks WHERE NOT ({mask_ok()})"),
    ("orphan_masks", "이미지 행이 없는 가릴 영역",
     "SELECT id, image_id FROM masks m WHERE NOT EXISTS (SELECT 1 FROM images i WHERE i.id = m.image_id)"),
)
_TABLE = {"odd_boxes": "boxes", "orphan_boxes": "boxes", "bad_masks": "masks", "orphan_masks": "masks"}

# 스키마 4 의 트리거(Store.__init__ 이 만든다). 트리거는 DB 파일에 들어 있어 앱 밖 sqlite3 의 쓰기도 막고, 외래 키 설정과 상관없이 돈다.
TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS ok_boxes_ins BEFORE INSERT ON boxes
WHEN NOT ({box_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)
BEGIN SELECT RAISE(ABORT, 'boxes: 클래스 번호는 정수, 좌표는 숫자, image_id 는 있는 이미지여야 합니다'); END;
CREATE TRIGGER IF NOT EXISTS ok_boxes_upd BEFORE UPDATE ON boxes
WHEN NOT ({box_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)
BEGIN SELECT RAISE(ABORT, 'boxes: 클래스 번호는 정수, 좌표는 숫자, image_id 는 있는 이미지여야 합니다'); END;
CREATE TRIGGER IF NOT EXISTS ok_masks_ins BEFORE INSERT ON masks
WHEN NOT ({mask_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)
BEGIN SELECT RAISE(ABORT, 'masks: 좌표는 숫자, poly 는 [x, y] 3개 이상의 JSON 배열, image_id 는 있는 이미지여야 합니다'); END;
CREATE TRIGGER IF NOT EXISTS ok_masks_upd BEFORE UPDATE ON masks
WHEN NOT ({mask_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)
BEGIN SELECT RAISE(ABORT, 'masks: 좌표는 숫자, poly 는 [x, y] 3개 이상의 JSON 배열, image_id 는 있는 이미지여야 합니다'); END;
CREATE TRIGGER IF NOT EXISTS ok_images_id BEFORE UPDATE OF id ON images
WHEN OLD.id <> NEW.id AND (EXISTS (SELECT 1 FROM boxes WHERE image_id = OLD.id)
                           OR EXISTS (SELECT 1 FROM masks WHERE image_id = OLD.id))
BEGIN SELECT RAISE(ABORT, 'images: 박스·가릴 영역이 있는 이미지의 id 는 바꿀 수 없습니다'); END;
CREATE TRIGGER IF NOT EXISTS gone_images AFTER DELETE ON images
BEGIN DELETE FROM boxes WHERE image_id = OLD.id; DELETE FROM masks WHERE image_id = OLD.id; END;
"""
TRIGGER_NAMES = ("ok_boxes_ins", "ok_boxes_upd", "ok_masks_ins", "ok_masks_upd", "ok_images_id", "gone_images")


@dataclass
class Found:
    """열 때 본 손상 — {키: [(줄 id, image_id)]}. 비었으면 손상이 없다."""
    rows: dict[str, list[tuple[int, int]]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return any(self.rows.values())

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in self.rows.items() if v}


def check(con: sqlite3.Connection) -> Found:
    """D1·D3·D5 를 센다 — 읽기만 한다. 표가 없는 DB(새 DB)는 그 검사를 건너뛴다."""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    out = Found()
    for key, _what, sql in _CHECKS:
        if _TABLE[key] not in tables or (key.startswith("orphan") and "images" not in tables):
            continue
        if key == "bad_masks" and "poly" not in {r[1] for r in con.execute("PRAGMA table_info(masks)")}:
            sql = f"SELECT id, image_id FROM masks WHERE NOT ({mask_ok(poly=False)})"
        out.rows[key] = [(int(r[0]), int(r[1]) if isinstance(r[1], int) else r[1]) for r in con.execute(sql)]
    return out


def describe(found: Found, db: Path | str) -> str:
    """손상을 알리는 글 — 무엇이 몇 개인지, 이미지 id(앞의 10개), 고치는 명령."""
    lines = [f"이 DB 에는 앱이 쓰지 않는 꼴의 줄이 있어 열지 않았습니다 — 앱 밖(sqlite3 등)에서 고친 흔적입니다: {db}"]
    for key, what, _sql in _CHECKS:
        rows = found.rows.get(key) or []
        if rows:
            ids = sorted({i for _r, i in rows if isinstance(i, int)})
            more = f" 외 {len(ids) - 10}장" if len(ids) > 10 else ""
            lines.append(f"  - {what} {len(rows)}개 (이미지 id {', '.join(map(str, ids[:10]))}{more})")
    lines.append("  고치기: 검수 서버를 끈 뒤 `labeler.py --config <설정> repair` 로 무엇을 지울지 보고, `repair --apply` 로 지운다"
                 "(지우기 전에 DB 사본을 뜬다). 직접 고치려면 같은 줄을 sqlite3 로 고친 뒤 다시 연다.")
    return "\n".join(lines)


class DamagedDB(RuntimeError):
    """열려는 DB 에 D1·D3·D5 손상이 있다 — 아무것도 쓰지 않았다(`describe`)."""

    def __init__(self, found: Found, db: Path | str):
        super().__init__(describe(found, db))
        self.found = found
        self.db = db


def refuse_damaged(con: sqlite3.Connection, db: Path | str) -> None:
    """손상이 있으면 `DamagedDB` — 읽기 전용으로 DB 를 여는 도구가 읽기 전에 부른다(`Store` 는 열 때 스스로 부른다)."""
    found = check(con)
    if found:
        raise DamagedDB(found, db)


def open_readonly(db: Path | str) -> sqlite3.Connection:
    """DB 를 읽기 전용(`mode=ro`)으로 열고 손상을 본 연결 — 도구가 sqlite3 로 직접 읽을 때. 손상이 있으면 닫고 `DamagedDB`."""
    db = Path(db)
    if not db.is_file():
        raise FileNotFoundError(f"DB 가 없습니다: {db}")
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    try:
        refuse_damaged(con, db)
    except BaseException:
        con.close()
        raise
    return con


def repair(db: Path | str, apply: bool = False) -> dict:
    """손상된 줄을 지운다 — apply=False 면 보기만. 지우기 전에 `backups/<이름>_before_repair_<시각>.db` 로 DB 를 뜨고, 지운 줄의 값을
    그 옆의 `.txt` 에 남긴다(되살리기는 사본에서). 돌려주는 것: {"counts": {키: 수}, "backup": 사본 경로 | None, "log": 기록 경로 | None}.

    줄을 SQL 로 바로 지운다 — 앱의 변경 이력(`store._replace_boxes`)을 거치지 않는다. 이 줄들은 앱 밖에서 쓴 것이라 이력에도
    화면에도 나온 적이 없고, 이력 JSON 으로 옮길 수도 없다(읽을 수 없는 영역). 검수 서버를 끈 뒤에 돌릴 것."""
    from datetime import datetime

    from .store import copy_db

    db = Path(db)
    if not db.is_file():
        raise FileNotFoundError(f"DB 가 없습니다: {db}")
    con = sqlite3.connect(db, timeout=30.0)
    try:
        found = check(con)
        result = {"counts": found.counts(), "backup": None, "log": None}
        if not found or not apply:
            return result
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        head = db.parent / "backups" / f"{db.stem}_before_repair_{stamp}"
        backup, k = head.with_name(head.name + ".db"), 1
        while backup.exists():
            k += 1
            backup = head.with_name(f"{head.name}_{k}.db")
        con.close()
        copy_db(db, backup)
        con = sqlite3.connect(db, timeout=30.0)
        con.execute("BEGIN IMMEDIATE")
        found = check(con)                      # 사본을 뜨는 사이에 바뀌었을 수 있다 — 같은 트랜잭션에서 다시 센다
        log = backup.with_suffix(".txt")
        lines = [f"labeler.py repair — {db} 에서 지운 줄(지우기 전 사본: {backup})"]
        for key, what, _sql in _CHECKS:
            ids = [r for r, _i in found.rows.get(key) or []]
            if not ids:
                continue
            table = _TABLE[key]
            lines.append(f"[{what}] {len(ids)}개")
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                marks = ",".join("?" * len(part))
                cur = con.execute(f"SELECT * FROM {table} WHERE id IN ({marks})", part)
                cols = [d[0] for d in cur.description]
                for row in cur.fetchall():
                    lines.append("  " + json.dumps({c: (v.hex() if isinstance(v, bytes) else v) for c, v in zip(cols, row)},
                                                   ensure_ascii=False))
                con.execute(f"DELETE FROM {table} WHERE id IN ({marks})", part)
        con.commit()
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result.update(counts=found.counts(), backup=backup, log=log)
        return result
    finally:
        con.close()
