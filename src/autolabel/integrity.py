"""DB 무결성 — 앱 밖(sqlite3 등)에서 쓴 '앱이 쓰지 않는 꼴' 의 줄을 **열 때 한 번** 보고, 스키마 4 의 트리거가 그런 쓰기를 막는다.

설계는 docs/db-integrity-design.md (사용자 결정: 손상이 있으면 열지 않고 알린다 · 범위는 D1·D3·D5). 지키는 것:

- D1 `boxes` — 클래스 번호는 정수, 좌표(cx·cy·w·h)는 유한한 숫자다(INTEGER·REAL 친화성이 `1.0`·`'1'` 을 먼저 바꾼다 — 남는 것은
  2.5·'car'·BLOB·inf 같은 줄뿐이다).
- D3 `boxes`·`masks` — 그 이미지 행이 있다(외래 키를 끈 연결이 images 를 지워도 `gone_images` 트리거가 함께 지운다).
- D5 `masks` — 좌표는 유한한 숫자, `poly` 는 NULL(사각형)이거나 float 범위의 [x, y] 숫자 쌍 3개 이상을 담은 TEXT 의 JSON 배열(앱이 쓰는 꼴 — `masks.from_row` 가 늘 읽는다).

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
# float 로 읽히는 가장 큰 값 — 다각형 JSON 의 숫자는 json_type 이 'integer' 여도 400자리일 수 있다(SQLite 는 inf 로 읽는다). 그런 수는
# `masks.from_row` 의 float() 가 OverflowError(4300자리가 넘으면 json.loads 의 ValueError)로 멈추고, 1e999 는 inf 가 된다. 사각형·박스
# 좌표의 inf(9e999)도 앱은 쓰지 않는다(`yolo_io.Box.is_valid`·`masks._clean_rect`) — 화면에는 null 로 나간다.
_MAX = "1.7976931348623157e308"


def _finite(x: str) -> str:
    """x 가 유한한 float 범위인가 — abs() 를 쓰지 않는다(abs(-9223372036854775808) 은 SQLite 가 'integer overflow' 오류를 낸다)."""
    return f"{x} BETWEEN -{_MAX} AND {_MAX}"


def box_ok(p: str = "") -> str:
    """박스 줄이 앱이 쓰는 꼴인가(D1)의 SQL 식 — p 는 열 앞에 붙일 것(트리거의 'NEW.', 별칭 'b.')."""
    return (f"typeof({p}cls) = 'integer' AND typeof({p}cx) {_NUM} AND typeof({p}cy) {_NUM}"
            f" AND typeof({p}w) {_NUM} AND typeof({p}h) {_NUM}"
            f" AND {_finite(p + 'cx')} AND {_finite(p + 'cy')} AND {_finite(p + 'w')} AND {_finite(p + 'h')}")


def mask_ok(p: str = "", poly: bool = True) -> str:
    """가릴 영역 줄을 읽을 수 있는가(D5)의 SQL 식. CASE 로 차례를 못 박는다 — json_* 함수는 깨진 JSON 에서 오류를 낸다.
    꼭짓점은 유한한 float 범위의 숫자여야 한다(`_MAX`). poly 는 앱이 쓰는 꼴(TEXT 의 JSON 배열)만 받는다 — 앱 밖에서 쓴 BLOB·빈 글자는
    `masks.from_row` 가 읽더라도 손상으로 센다(repair 가 영역째 지우니 그 아래 박스가 학습 라벨로 돌아온다 — README 'repair').
    poly=False 는 poly 열이 아직 없는 옛 DB(열 때 더하기 전에 본다) — 좌표만 본다."""
    coords = (f"typeof({p}x1) {_NUM} AND typeof({p}y1) {_NUM} AND typeof({p}x2) {_NUM} AND typeof({p}y2) {_NUM}"
              f" AND {_finite(p + 'x1')} AND {_finite(p + 'y1')} AND {_finite(p + 'x2')} AND {_finite(p + 'y2')}")
    if not poly:
        return coords
    return (f"{coords} AND "
            f"(CASE WHEN {p}poly IS NULL THEN 1 WHEN typeof({p}poly) <> 'text' THEN 0 WHEN NOT json_valid({p}poly) THEN 0 "
            f"WHEN json_type({p}poly) <> 'array' THEN 0 WHEN json_array_length({p}poly) < 3 THEN 0 "
            f"ELSE NOT EXISTS (SELECT 1 FROM json_each({p}poly) e WHERE e.type <> 'array' OR json_array_length(e.value) <> 2"
            f" OR json_type(e.value, '$[0]') NOT {_NUM} OR json_type(e.value, '$[1]') NOT {_NUM}"
            f" OR NOT ({_finite("json_extract(e.value, '$[0]')")}) OR NOT ({_finite("json_extract(e.value, '$[1]')")})) END)")


# (키, 사람이 읽을 이름, 그 줄의 (id, image_id) 를 고르는 SQL, 그 줄을 찾는 SQL(사람에게 보일 것))
_CHECKS = (
    ("odd_boxes", "클래스 번호가 정수가 아니거나 좌표가 유한한 숫자가 아닌 박스",
     f"SELECT id, image_id FROM boxes WHERE NOT ({box_ok()})"),
    ("orphan_boxes", "이미지 행이 없는 박스",
     "SELECT id, image_id FROM boxes b WHERE NOT EXISTS (SELECT 1 FROM images i WHERE i.id = b.image_id)"),
    ("bad_masks", "읽을 수 없는 가릴 영역(좌표가 유한한 숫자가 아니거나 다각형 JSON 이 깨짐)",
     f"SELECT id, image_id FROM masks WHERE NOT ({mask_ok()})"),
    ("orphan_masks", "이미지 행이 없는 가릴 영역",
     "SELECT id, image_id FROM masks m WHERE NOT EXISTS (SELECT 1 FROM images i WHERE i.id = m.image_id)"),
)
_TABLE = {"odd_boxes": "boxes", "orphan_boxes": "boxes", "bad_masks": "masks", "orphan_masks": "masks"}

# 스키마 4 의 트리거(Store.__init__ 이 `install` 로 만든다). 트리거는 DB 파일에 들어 있어 앱 밖 sqlite3 의 쓰기도 막고, 외래 키 설정과
# 상관없이 돈다. ok_images_id 는 열 목록(`UPDATE OF id`) 없이 건다 — 있으면 `SET rowid=…`(id 의 다른 이름)가 트리거를 비켜 간다.
_BOX_MSG = "'boxes: 클래스 번호는 정수, 좌표는 유한한 숫자, image_id 는 있는 이미지여야 합니다'"
_MASK_MSG = "'masks: 좌표는 유한한 숫자, poly 는 [x, y] 3개 이상의 JSON 배열, image_id 는 있는 이미지여야 합니다'"
_TRIGGER_DEFS = (
    ("ok_boxes_ins", f"CREATE TRIGGER ok_boxes_ins BEFORE INSERT ON boxes\n"
                     f"WHEN NOT ({box_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)\n"
                     f"BEGIN SELECT RAISE(ABORT, {_BOX_MSG}); END"),
    ("ok_boxes_upd", f"CREATE TRIGGER ok_boxes_upd BEFORE UPDATE ON boxes\n"
                     f"WHEN NOT ({box_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)\n"
                     f"BEGIN SELECT RAISE(ABORT, {_BOX_MSG}); END"),
    ("ok_masks_ins", f"CREATE TRIGGER ok_masks_ins BEFORE INSERT ON masks\n"
                     f"WHEN NOT ({mask_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)\n"
                     f"BEGIN SELECT RAISE(ABORT, {_MASK_MSG}); END"),
    ("ok_masks_upd", f"CREATE TRIGGER ok_masks_upd BEFORE UPDATE ON masks\n"
                     f"WHEN NOT ({mask_ok('NEW.')}) OR NOT EXISTS (SELECT 1 FROM images WHERE id = NEW.image_id)\n"
                     f"BEGIN SELECT RAISE(ABORT, {_MASK_MSG}); END"),
    ("ok_images_id", "CREATE TRIGGER ok_images_id BEFORE UPDATE ON images\n"
                     "WHEN OLD.id <> NEW.id AND (EXISTS (SELECT 1 FROM boxes WHERE image_id = OLD.id)\n"
                     "                           OR EXISTS (SELECT 1 FROM masks WHERE image_id = OLD.id))\n"
                     "BEGIN SELECT RAISE(ABORT, 'images: 박스·가릴 영역이 있는 이미지의 id 는 바꿀 수 없습니다'); END"),
    ("gone_images", "CREATE TRIGGER gone_images AFTER DELETE ON images\n"
                    "BEGIN DELETE FROM boxes WHERE image_id = OLD.id; DELETE FROM masks WHERE image_id = OLD.id; END"),
)
TRIGGER_NAMES = tuple(name for name, _sql in _TRIGGER_DEFS)


def install(con: sqlite3.Connection) -> list[str]:
    """트리거를 만들거나, 이름은 같은데 정의가 다른 것(앞 판의 코드가 만든 것)을 바꿔 단다 — 바꾼 이름을 돌려준다. 열 때마다 부른다
    (같으면 아무것도 쓰지 않는다). 트리거만 바꾸니 DB 의 행은 그대로다 — 사본을 뜰 일이 아니다."""
    have = dict(con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall())
    changed = []
    for name, sql in _TRIGGER_DEFS:
        if have.get(name) == sql:
            continue
        if name in have:
            con.execute(f"DROP TRIGGER {name}")
            changed.append(name)
        con.execute(sql)
    return changed


@dataclass
class Found:
    """열 때 본 손상 — {키: [(줄 id, image_id — 정수가 아니면 None)]}. 비었으면 손상이 없다. 한 줄은 한 키에만 든다(`check`)."""
    rows: dict[str, list[tuple[int, int | None]]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return any(self.rows.values())

    def counts(self) -> dict[str, int]:
        return {k: len(v) for k, v in self.rows.items() if v}


def check(con: sqlite3.Connection) -> Found:
    """D1·D3·D5 를 센다 — 읽기만 한다. 표가 없는 DB(새 DB)는 그 검사를 건너뛴다. 두 가지에 걸린 줄(정수가 아니면서 이미지 행도 없는
    박스)은 앞의 키에만 센다 — 알림·repair 의 수가 실제 줄 수와 같게."""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    out = Found()
    seen: dict[str, set[int]] = {"boxes": set(), "masks": set()}
    for key, _what, sql in _CHECKS:
        if _TABLE[key] not in tables or (key.startswith("orphan") and "images" not in tables):
            continue
        if key == "bad_masks" and "poly" not in {r[1] for r in con.execute("PRAGMA table_info(masks)")}:
            sql = f"SELECT id, image_id FROM masks WHERE NOT ({mask_ok(poly=False)})"
        # image_id 는 정수만 꺼낸다 — 앱 밖에서 쓴 깨진 UTF-8 글자를 그대로 고르면 sqlite3 가 읽다 멈춘다(OperationalError).
        sql = sql.replace("SELECT id, image_id", "SELECT id, CASE WHEN typeof(image_id) = 'integer' THEN image_id END", 1)
        rows = [(int(r[0]), r[1]) for r in con.execute(sql)]
        out.rows[key] = [r for r in rows if r[0] not in seen[_TABLE[key]]]
        seen[_TABLE[key]].update(r[0] for r in rows)
    return out


def describe(found: Found, db: Path | str) -> str:
    """손상을 알리는 글 — 무엇이 몇 개인지, 이미지 id(앞의 10개), 고치는 명령."""
    lines = [f"이 DB 에는 앱이 쓰지 않는 꼴의 줄이 있어 열지 않았습니다 — 앱 밖(sqlite3 등)에서 고친 흔적입니다: {db}"]
    for key, what, _sql in _CHECKS:
        rows = found.rows.get(key) or []
        if rows:
            ids = sorted({i for _r, i in rows if isinstance(i, int)})
            more = f" 외 {len(ids) - 10}장" if len(ids) > 10 else ""
            odd = sum(1 for _r, i in rows if not isinstance(i, int))
            where = [f"이미지 id {', '.join(map(str, ids[:10]))}{more}"] if ids else []
            if odd:
                where.append(f"image_id 가 정수가 아닌 줄 {odd}개")
            lines.append(f"  - {what} {len(rows)}개 ({' · '.join(where)})")
    lines.append("  고치기: 검수 서버를 끈 뒤 `labeler.py --config <설정> repair` 로 무엇을 지울지 보고, `repair --apply` 로 지운다"
                 "(지우기 전에 DB 사본을 뜬다). 직접 고치려면 같은 줄을 sqlite3 로 고친 뒤 다시 연다.")
    return "\n".join(lines)


class RefusedDB(RuntimeError):
    """이 프로그램이 열지 않는 DB — 손상(`DamagedDB`)이거나 더 새 프로그램이 만든 것(`NewerSchema`). 도구는 이것을 잡아 글만 찍고
    멈춘다(traceback 없이 — `tests/test_tools_edges.py`)."""


class DamagedDB(RefusedDB):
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
    """DB 를 읽기 전용(`mode=ro`)으로 열고 손상을 본 연결 — 도구가 sqlite3 로 직접 읽을 때. 손상이 있으면 닫고 `DamagedDB`,
    더 새 프로그램이 만든 DB(스키마 번호가 `store.SCHEMA_VERSION` 보다 크다)면 닫고 `NewerSchema` — `Store` 가 열지 않는 DB 를 도구가
    지금 꼴로 잘못 읽지 않게(2026-12-07 Gemini 묶음 13). 손상 검사보다 먼저 본다(새 판의 정상 줄을 손상으로 세지 않게)."""
    db = Path(db)
    if not db.is_file():
        raise FileNotFoundError(f"DB 가 없습니다: {db}")
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    try:
        _refuse_newer(con, db, action="open")
        refuse_damaged(con, db)
    except BaseException:
        con.close()
        raise
    return con


def _logged(value, kind):
    """repair 기록에 적을 값 — 글자·BLOB·깨진 UTF-8 글자가 서로 갈리게(`text_factory = bytes` 로 읽은 값과 그 typeof)."""
    kind = kind.decode() if isinstance(kind, bytes) else kind
    if kind == "blob":
        return {"blob_hex": value.hex()}
    if kind == "text":
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return {"raw_text_hex": value.hex()}
    return value


class NewerSchema(RefusedDB):
    """이 DB 는 더 새 프로그램이 만든 것이다(`PRAGMA user_version` 이 `store.SCHEMA_VERSION` 보다 크다) — 열지도(`Store`·`open_readonly`,
    action="open") 지우지도(repair, action="repair") 않았다. 더 새 판에서는 이 판이 손상으로 보는 줄이 정상일 수 있다(예: 새 열·새 꼴의
    영역)."""

    def __init__(self, found: int, mine: int, db: Path | str, action: str = "repair"):
        if action == "repair":
            tail = f"고치지 않았습니다. 프로그램을 새 것으로 바꾼 뒤 그 판의 repair 를 쓰세요: {db}"
        else:
            tail = f"열지 않았습니다. 프로그램을 새 것으로 바꾸세요: {db}"
        super().__init__(f"이 DB 는 더 새 프로그램이 만든 것입니다(스키마 {found}, 이 프로그램은 {mine}) — {tail}")
        self.found = found
        self.mine = mine


def _refuse_newer(con: sqlite3.Connection, db: Path | str, action: str = "repair") -> None:
    """DB 의 스키마 번호가 이 프로그램보다 크면 `NewerSchema` — repair 가 보기 전과 지우는 트랜잭션 안에서, `open_readonly` 가 열 때."""
    from .store import SCHEMA_VERSION

    found = int(con.execute("PRAGMA user_version").fetchone()[0])
    if found > SCHEMA_VERSION:
        raise NewerSchema(found, SCHEMA_VERSION, db, action)


def repair(db: Path | str, apply: bool = False) -> dict:
    """손상된 줄을 지운다 — apply=False 면 보기만. 지우기 전에 `backups/<이름>_before_repair_<시각>.db` 로 DB 를 뜨고, 지운 줄의 값을
    그 옆의 `.txt` 에 남긴다(되살리기는 사본에서). 돌려주는 것: {"counts": {키: 수}, "backup": 사본 경로 | None, "log": 기록 경로 | None}.

    줄을 SQL 로 바로 지운다 — 앱의 변경 이력(`store._replace_boxes`)을 거치지 않는다. 이 줄들은 앱 밖에서 쓴 것이라 이력에도
    화면에도 나온 적이 없고, 이력 JSON 으로 옮길 수도 없다(읽을 수 없는 영역). 검수 서버를 끈 뒤에 돌릴 것.
    **더 새 프로그램이 만든 DB(스키마 번호가 더 큰 것)는 보지도 지우지도 않는다**(`NewerSchema` — 그 판에서는 정상인 줄을 이 판의
    규칙으로 지울 수 있다. 전에는 `Store` 는 열지 않는 그 DB 에서 줄을 지웠다, 2026-12-07 리뷰)."""
    from datetime import datetime

    from .store import copy_db

    db = Path(db)
    if not db.is_file():
        raise FileNotFoundError(f"DB 가 없습니다: {db}")
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)   # 보기만 할 때는 쓰지 않는 연결로
    try:
        _refuse_newer(con, db)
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
        _refuse_newer(con, db)                  # 사본을 뜨는 사이 새 프로그램이 올렸을 수 있다 — 지우는 트랜잭션 안에서 다시
        found = check(con)                      # 사본을 뜨는 사이에 바뀌었을 수 있다 — 같은 트랜잭션에서 다시 센다
        log = backup.with_suffix(".txt")
        lines = [f"labeler.py repair — {db} 에서 지운 줄(지우기 전 사본: {backup})"]
        for key, what, _sql in _CHECKS:
            ids = [r for r, _i in found.rows.get(key) or []]
            if not ids:
                continue
            table = _TABLE[key]
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
            picks = ", ".join(f'"{c}", typeof("{c}")' for c in cols)
            lines.append(f"[{what}] {len(ids)}개")
            for i in range(0, len(ids), 500):
                part = ids[i:i + 500]
                marks = ",".join("?" * len(part))
                con.text_factory = bytes        # 깨진 UTF-8 글자도 읽는다 — str 로 읽으면 sqlite3 가 지우기 전에 멈춘다
                try:
                    rows = con.execute(f"SELECT {picks} FROM {table} WHERE id IN ({marks})", part).fetchall()
                finally:
                    con.text_factory = str
                for row in rows:
                    lines.append("  " + json.dumps({c: _logged(row[2 * k], row[2 * k + 1]) for k, c in enumerate(cols)},
                                                   ensure_ascii=False))
                con.execute(f"DELETE FROM {table} WHERE id IN ({marks})", part)
        con.commit()
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result.update(counts=found.counts(), backup=backup, log=log)
        return result
    finally:
        con.close()
