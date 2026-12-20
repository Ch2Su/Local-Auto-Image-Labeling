"""SQLite 기반 라벨/검수 상태 저장소.

이미지 한 장의 상태는 다음 중 하나:
  unlabeled : 아직 모델 추론을 돌리지 않음
  pending   : 자동 라벨이 붙었고 사람 검수 대기
  reviewed  : 검수 끝 — 사람이 봤지만 아직 데이터셋에 넣지 않음 (작업 배치의 '모아서 한꺼번에')
  approved  : 검수 완료 -> 학습 데이터로 사용 ('데이터셋' 은 이 상태 하나뿐이다)
  skipped   : 사람이 보류/제외
  trashed   : 휴지통. 학습에서 빠지며, 비우기 전까지는 되돌릴 수 있다

**reviewed 를 approved 와 따로 둔 이유.** 학습·분할·내보내기·`tools/` 가 전부 `status='approved'` 만 읽는다 — '검수는
끝났지만 아직 넣지 않은' 이미지를 approved 에 섞으면 그 전부를 고쳐야 한다. pending 에 표시만 다는 방식은
`label --all`(미라벨·검수 대기를 예측으로 덮는다)이 검수 끝낸 박스를 덮는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Collection, Iterator, Mapping

from . import integrity
from .masks import MAX_MASKS, as_mask, drops, from_row, is_poly, row_values, same_rects, to_wire
from .masks import clean as clean_masks
from .masks import merge as merge_masks
from .masks import subtract as subtract_masks
from .yolo_io import IMG_EXTS, Box

STATUSES = ("unlabeled", "pending", "reviewed", "approved", "skipped", "trashed")

# 작업 배치가 어디서 왔나 (work_batches.kind): 영상 캡처의 넣기 · 웹 이미지 올리기 · 폴더 스캔 · 이미 있던 이미지를 묶음
WORK_KINDS = ("capture", "upload", "scan", "manual")
WORK_NAME_MAX = 60       # 작업 배치 이름

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- id 는 반드시 AUTOINCREMENT. 없으면 rowid 별칭이 되어 마지막 행을 지웠을 때
-- 같은 id 가 다음 이미지에 다시 붙는다. 웹 UI 가 이미지를 id 로만 가리키므로
-- (/api/images/{id}/file), 재사용되면 브라우저가 캐시해 둔 '예전 이미지'를
-- 새 이미지 자리에 보여준다. 실제로 겪었다.
CREATE TABLE IF NOT EXISTS images (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT    NOT NULL UNIQUE,
    name          TEXT    NOT NULL,
    width         INTEGER NOT NULL,
    height        INTEGER NOT NULL,
    source        TEXT    NOT NULL,
    status        TEXT    NOT NULL,
    uncertainty   REAL    NOT NULL DEFAULT 0,
    model_version TEXT,
    updated_at    TEXT    NOT NULL,
    -- 학습 배정 ('train'/'val'/'test', 아직 안 정했으면 NULL). split.py 가 정한다.
    -- 여기 두는 이유: 예전처럼 경로 해시로 매번 계산하면 tidy 로 파일을 옮길 때
    -- 배정이 뒤집혀 학습끼리 점수를 비교할 수 없다.
    split         TEXT,
    -- 같은 장면 묶음 키 (grouping.py). 묶음은 통째로 한 split 에만 들어간다.
    grp           TEXT,
    -- 8x8 dHash 16진수. 묶음 계산용이라 한 번 구해 두고 다시 쓴다.
    dhash         TEXT,
    -- 출처 (2026-11-03, docs/provenance.md). camera 는 cameras.yaml 의 키, captured_at 은 시간대를 붙인
    -- ISO 8601. 처음 등록할 때만 쓰고 재스캔이 덮지 않는다. legacy 이미지는 둘 다 NULL(모름).
    camera        TEXT,
    captured_at   TEXT,
    -- 촬영 형태 (2026-11-03): 'cctv' | 'noncctv' | 'drone', 모르면 NULL. legacy 는 출처가 없어 사람이 검수
    -- UI 에서 고른다(DOMAINS). 경로·source 로 가르던 도메인(test_baseline)에 CCTV 아닌 사진이 섞여 있었다.
    domain        TEXT,
    -- 작업 배치 (2026-11-23, 아래 work_batches). 한 번에 넣은 묶음 — NULL = 배치 없음(그 전에 넣은 이미지·도구가 넣은 것).
    -- 라벨이 아니라 updated_at·변경 이력은 건드리지 않는다. 배치를 지우면 NULL 이 된다(이미지는 남는다).
    work_batch    INTEGER REFERENCES work_batches(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_images_status ON images(status, uncertainty DESC, id);

-- 작업 배치 (2026-11-23, 사용자 요청 — workbatch.py). 한 번에 넣은 묶음(영상 캡처의 넣기·웹 이미지 올리기·폴더 스캔)을
-- '작업 N' 으로 따로 보고, 그 안에서 자동/수동 라벨링·검수를 한 뒤 데이터셋(approved)에 넣는다.
-- hold = 1 이면 검수한 장을 곧바로 approved 로 올리지 않고 reviewed('검수 끝')로 모아 두었다가 한꺼번에 올린다
-- (화면이 Space 의 뜻을 이 값으로 정한다 — 서버는 어느 쪽 상태든 받는다). note 는 무엇에서 왔나(영상 파일 이름 등) —
-- 화면에만 쓴다. id 는 AUTOINCREMENT(지운 번호가 새 배치에 붙으면 열려 있던 화면이 엉뚱한 배치를 가리킨다 — 태그와 같은 이유).
-- images.work_batch 는 이 표보다 먼저 만들어지지만 SQLite 는 참조하는 표가 나중에 생겨도 된다.
CREATE TABLE IF NOT EXISTS work_batches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT    NOT NULL,
    name       TEXT,
    note       TEXT,
    hold       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS boxes (
    id       INTEGER PRIMARY KEY,
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    cls      INTEGER NOT NULL,
    cx       REAL    NOT NULL,
    cy       REAL    NOT NULL,
    w        REAL    NOT NULL,
    h        REAL    NOT NULL,
    conf     REAL,
    origin   TEXT    NOT NULL DEFAULT 'auto'
);
CREATE INDEX IF NOT EXISTS idx_boxes_image ON boxes(image_id);

CREATE TABLE IF NOT EXISTS classes (
    idx  INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

-- 박스 변경 이력 (2026-09-23). 박스를 저장할 때마다 '바뀌기 전' 과 '바뀐 뒤' 를 남긴다.
-- 09-21 에 박스 2개가 경고 없이 사라졌을 때 백업과 대조해서야 찾았다 — 그 대조를
-- 이 표 하나로 대신한다. boxes 는 저장 때마다 지우고 다시 넣으므로(행 id 가 바뀐다)
-- 박스 목록을 통째로 JSON 으로 둔다: [[cls, cx, cy, w, h, conf, origin], ...]
-- 2026-11-11 부터 새 줄의 before·after·masks_before·masks_after 는 '#<hist_lists.id>' 다(아래 hist_lists). 그 전 줄은
-- JSON 글자를 그대로 갖고 있고 둘 다 읽는다 — 읽을 때는 _hist_bodies·_hist_text 를 거칠 것.
CREATE TABLE IF NOT EXISTS box_history (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    at       TEXT    NOT NULL,
    source   TEXT    NOT NULL,     -- ui | predict | restore | bulk | revert | crop | mask
    batch    TEXT,                 -- 일괄 수정 한 번을 묶는 키 (같은 자리 일괄 수정)
    before   TEXT    NOT NULL,
    after    TEXT    NOT NULL,
    n_before INTEGER NOT NULL,
    n_after  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hist_image ON box_history(image_id, id);
CREATE INDEX IF NOT EXISTS idx_hist_batch ON box_history(batch);

-- 변경 이력의 박스·영역 목록 (2026-11-11, 사용자 요청 — 이력 줄이기). 같은 목록(같은 JSON 글자)은 한 번만 두고
-- box_history 가 '#id' 로 가리킨다. 저장마다 박스 목록 전후를 통째로 남기던 때는 박스 95개 장 하나가 32분 작업(저장
-- 338번)에 8.3MB 였다 — 한 줄의 '전' 은 앞 줄의 '후' 와 같고, 영역만 바꾼 저장은 박스 전후가 같아서다. 지울 때는
-- delete_images 가 아무 줄도 가리키지 않는 목록을 함께 지운다. hash 는 body 의 sha1 앞 16자 — 찾는 데만 쓰고 같은지는
-- body 로 본다. id 는 AUTOINCREMENT(지운 번호를 다시 쓰지 않게 — 함정 11 과 같은 이유).
CREATE TABLE IF NOT EXISTS hist_lists (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    hash TEXT    NOT NULL,
    body TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hist_lists_hash ON hist_lists(hash);

-- 태그 (2026-11-03). 비슷한 이미지끼리 사람이 이름을 붙여 묶는다(같은 카메라·크롭 방식 등 — legacy 는
-- 출처가 없어 grp 만으로는 못 가른다). 한 이미지에 여러 개 붙일 수 있다. 라벨이 아니라서 updated_at·
-- 변경 이력은 건드리지 않는다. id 는 AUTOINCREMENT — 지운 태그의 번호가 새 태그에 붙으면 열려 있던
-- 화면이 엉뚱한 태그를 가리킨다(함정 11 과 같은 이유).
CREATE TABLE IF NOT EXISTS tags (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL UNIQUE,
    created_at TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS image_tags (
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    tag_id   INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (image_id, tag_id)
);
CREATE INDEX IF NOT EXISTS idx_image_tags_tag ON image_tags(tag_id, image_id);

-- 가릴 영역 (2026-11-09, masks.py). 학습 세트를 만들 때만 회색(114)으로 칠할 사각형·다각형 — 원본 그림은 그대로 둔다.
-- 좌표는 박스와 같은 화면(EXIF 회전 적용) 기준 정규화 xyxy. 박스처럼 저장 때마다 통째로 바꾸고, 바뀌면
-- box_history 의 masks_before·masks_after 에 전후를 남긴다(박스만 바뀐 이력은 NULL).
-- poly (2026-11-19, 다각형): 꼭짓점 [[x, y], …] JSON — 이때 x1~y2 는 그 바깥 사각형이다. 사각형은 NULL.
-- 이미 있는 DB 에는 Store 가 열 때 ALTER TABLE 로 더한다(아래 __init__ — 사용자 결정). 읽기·쓰기는 masks.from_row·row_values.
CREATE TABLE IF NOT EXISTS masks (
    id       INTEGER PRIMARY KEY,
    image_id INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    x1       REAL    NOT NULL,
    y1       REAL    NOT NULL,
    x2       REAL    NOT NULL,
    y2       REAL    NOT NULL,
    poly     TEXT
);
CREATE INDEX IF NOT EXISTS idx_masks_image ON masks(image_id);

-- 가릴 영역 템플릿 (2026-11-10, 사용자 요청). 고정 카메라 화면처럼 같은 자리를 여러 장에 덮을 때 이름(예: 카메라A_1)을
-- 붙여 둔 영역 묶음. 적용하면 이미지의 masks 로 **복사**된다 — 템플릿을 고치거나 지워도 이미 적용한 이미지는 그대로다.
-- rects 는 masks 와 같은 화면 기준 정규화 좌표의 JSON 목록 — 사각형 [x1, y1, x2, y2], 다각형 [[x, y], …](2026-11-19,
-- masks.to_wire). width·height 는 만든 이미지의 화면 크기 — 비율이 다른 그림에
-- 잘못 적용하는 것을 막는 데 쓴다. id 는 AUTOINCREMENT(지운 번호가 새 템플릿에 붙지 않게 — 태그와 같은 이유).
CREATE TABLE IF NOT EXISTS mask_templates (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL UNIQUE,
    rects      TEXT    NOT NULL,
    width      INTEGER,
    height     INTEGER,
    image_id   INTEGER,
    camera     TEXT,
    created_at TEXT    NOT NULL,
    updated_at TEXT    NOT NULL
);
"""

# 이력에 남기는 박스 한 개의 모양. 순서를 바꾸면 옛 이력을 못 읽는다.
_HIST_FIELDS = ("cls", "cx", "cy", "w", "h", "conf", "origin")


def _box_key(b) -> tuple:
    """박스가 '바뀌었나' 를 가르는 값. 부동소수 잡음(1e-9)은 같은 것으로 본다."""
    get = (lambda k: b[k]) if not isinstance(b, Box) else (lambda k: getattr(b, k))
    conf = get("conf")
    return (int(get("cls")), *(round(float(get(k)), 7) for k in ("cx", "cy", "w", "h")),
            None if conf is None else round(float(conf), 6), get("origin"))


def _boxes_json(rows) -> str:
    """박스 목록의 이력 모양. 좌표는 7자리·conf 는 6자리로 반올림하고 빈칸 없이 쓴다(글자가 반쯤으로
    준다). _box_key 와 같은 자리라 이력에서 되돌린 박스도 '바뀌었나' 판정에서는 원래 박스와 같다(반올림을 두 번 해도
    값이 그대로다). 차이는 정규화 5e-8 — 2560px 그림에서 0.0001px 이다."""
    out = []
    for r in rows:
        cls, cx, cy, w, h, conf, origin = ([r[k] for k in _HIST_FIELDS] if not isinstance(r, Box)
                                           else [getattr(r, k) for k in _HIST_FIELDS])
        out.append([cls, *(round(float(v), 7) for v in (cx, cy, w, h)),
                    None if conf is None else round(float(conf), 6), origin])
    return json.dumps(out, separators=(",", ":"))


def _boxes_from_json(text: str) -> list[Box]:
    return [Box(*vals) for vals in json.loads(text)]


def _masks_json(rects) -> str:
    """가릴 영역 목록의 이력 모양: 사각형 [x1, y1, x2, y2], 다각형 [[x, y], …]의 목록 — 7자리로 반올림, 빈칸
    없이. 반올림으로 생기는 차(5e-8 까지)는 masks.SAME 안이라, 이력에서 되읽은 영역은 원래 영역과 같은 자리로
    본다(자릿수를 줄이면 SAME 도 볼 것)."""
    return json.dumps([[[round(float(p[0]), 7), round(float(p[1]), 7)] for p in r] if is_poly(r)
                       else [round(float(v), 7) for v in r] for r in rects], separators=(",", ":"))


def _masks_from_json(text: str | None) -> list | None:
    """이력의 영역 목록 → 화면·API 가 쓰는 JSON 꼴(사각형 [x1, y1, x2, y2], 다각형 [[x, y], …]). None 은 None."""
    return None if text is None else [to_wire(as_mask(r)) for r in json.loads(text)]


# masks 표를 읽는 열 — 행은 masks.from_row(*행) 으로 영역이 된다 (2026-11-19 다각형: poly 가 있으면 다각형)
_MASK_COLS = "x1, y1, x2, y2, poly"


def _read_masks(con: sqlite3.Connection, image_id: int) -> list:
    """이 이미지의 가릴 영역 — 넣은 순서대로(masks.py 의 꼴: 사각형 튜플·다각형 점 튜플)."""
    return [from_row(*r) for r in con.execute(
        f"SELECT {_MASK_COLS} FROM masks WHERE image_id=? ORDER BY id", (image_id,))]


def scored_boxes(boxes: list[Box], rects: list) -> list[Box]:
    """검수 우선순위(uncertainty)를 매길 박스 — 가릴 영역이 학습 라벨에서 빼는 박스(`masks.drops`)는 뺀다.

    2026-12-07 사용자 요청: 애매한 자동 박스를 가릴 영역으로 덮어도 목록의 색(불확실도)이 그 박스의 낮은 신뢰도로 매겨져 그대로
    주황·빨강으로 남았다. 학습에 안 들어가는 박스는 '검수할 거리' 도 아니다. 남는 박스가 없으면 빈 이미지와 같이 센다(scoring)."""
    return [b for b in boxes if not drops(b, rects)] if rects else list(boxes)


def _score_now(con: sqlite3.Connection, image_id: int, boxes: list[Box], score: Callable[[list[Box]], float]) -> float:
    """쓰는 트랜잭션 안에서, **쓴 뒤의** 가릴 영역으로 `score(scored_boxes(...))` — 영역만 바꾼 저장·되돌리기도 맞게."""
    return float(score(scored_boxes(boxes, _read_masks(con, image_id))))


def _approved_masks(con: sqlite3.Connection) -> dict[int, list]:
    """승인 이미지의 가릴 영역 {이미지 id: [영역, …]} — 박스를 읽은 그 연결(같은 읽기 시점)로 읽는다."""
    return _masks_where(con, " WHERE i.status='approved'", ())


def _masks_where(con: sqlite3.Connection, where: str, args) -> dict[int, list]:
    """`images i{where}` 에 드는 이미지의 가릴 영역 {이미지 id: [영역, …]} — where 는 목록 조건(`_list_where`)의 꼴이다."""
    out: dict[int, list] = {}
    for r in con.execute(
            "SELECT m.image_id, m.x1, m.y1, m.x2, m.y2, m.poly FROM masks m"
            f" WHERE m.image_id IN (SELECT i.id FROM images i{where}) ORDER BY m.image_id, m.id", list(args)):
        out.setdefault(int(r[0]), []).append(from_row(*tuple(r)[1:]))
    return out


def _masked_out(row: sqlite3.Row, rects: dict[int, list], *, key: str = "image_id") -> bool:
    """이 박스 줄(cls·cx·cy·w·h 와 이미지 id 열 `key`)이 라벨 파일에서 빠지는가 — 그 이미지의 영역이 반 이상 덮는다.
    판정은 학습 세트·내보내기·데이터 점검과 같은 `masks.drops` 하나다(따로 적지 말 것 — masks.py 머리말)."""
    mine = rects.get(int(row[key]))
    return bool(mine) and drops(Box(int(row["cls"]), row["cx"], row["cy"], row["w"], row["h"]), mine)


# 변경 이력의 목록 (위 hist_lists). 새 줄은 '#id', 그 전 줄은 JSON 글자 그대로다.

def _hist_put(con: sqlite3.Connection, body: str | None) -> str | None:
    """목록 글자를 hist_lists 에 (같은 글자가 있으면 그것을) 두고 '#id' 를 돌려준다. None 은 None(영역이 그대로인 줄).

    열린 트랜잭션 안에서 부른다 — 이력 줄과 함께 들어가고 함께 되돌아간다.
    """
    if body is None:
        return None
    h = hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]
    r = con.execute("SELECT id FROM hist_lists WHERE hash=? AND body=?", (h, body)).fetchone()
    lid = r[0] if r is not None else con.execute(
        "INSERT INTO hist_lists(hash, body) VALUES (?,?)", (h, body)).lastrowid
    return f"#{lid}"


_HIST_COLS = ("before", "after", "masks_before", "masks_after")


def _hist_bodies(con: sqlite3.Connection, rows) -> dict[int, str]:
    """이력 줄들이 가리키는 목록 글자 {id: body} — 한 번에(500개씩) 읽는다."""
    ids = sorted({int(v[1:]) for r in rows for k in _HIST_COLS if k in r.keys()
                  and isinstance(v := r[k], str) and v.startswith("#")})
    out: dict[int, str] = {}
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        out.update((int(i), b) for i, b in con.execute(
            f"SELECT id, body FROM hist_lists WHERE id IN ({','.join('?' * len(part))})", part))
    return out


def _hist_text(bodies: dict[int, str], value: str | None) -> str | None:
    """이력 칸의 값을 JSON 글자로 — '#id' 면 목록을 찾아 주고, 옛 줄의 JSON·None 은 그대로."""
    if value is None or not value.startswith("#"):
        return value
    try:
        return bodies[int(value[1:])]
    except KeyError:
        raise RuntimeError(f"변경 이력이 가리키는 목록 {value} 이 없습니다 (hist_lists).") from None


def _hist_gc(con: sqlite3.Connection) -> int:
    """아무 이력 줄도 가리키지 않는 목록을 지운다(이미지를 지운 뒤). 지운 수."""
    refs = " UNION ".join(f"SELECT CAST(substr({c}, 2) AS INTEGER) FROM box_history WHERE {c} LIKE '#%'"
                          for c in _HIST_COLS)
    return con.execute(f"DELETE FROM hist_lists WHERE id NOT IN ({refs})").rowcount


def _iou_xywh(a, b) -> float:
    """정규화 (cx, cy, w, h) 두 개의 IoU."""
    ax1, ay1, ax2, ay2 = a[0] - a[2] / 2, a[1] - a[3] / 2, a[0] + a[2] / 2, a[1] + a[3] / 2
    bx1, by1, bx2, by2 = b[0] - b[2] / 2, b[1] - b[3] / 2, b[0] + b[2] / 2, b[1] + b[3] / 2
    iw = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    ih = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0

_write_lock = threading.Lock()


NO_CAMERA = "__none__"   # 카메라 필터에서 '출처 없음(legacy)' 을 뜻하는 값
DOMAINS = ("cctv", "noncctv", "drone")   # images.domain 에 넣을 수 있는 값 (NULL = 미분류)
NO_DOMAIN = "__none__"   # 도메인 필터에서 '미분류' 를 뜻하는 값
NO_SPLIT = "__none__"    # 분할 필터에서 '미배정'(다음 학습·split 때 배정)을 뜻하는 값
NO_TAG = "__none__"      # 태그 필터에서 '태그 없음' 을 뜻하는 값
NO_WORK = "__none__"     # 작업 배치 필터에서 '배치 없음' 을 뜻하는 값
LIVE = "live"            # 목록의 상태 필터에서 '휴지통만 뺀 전부' — 'all' 은 휴지통도 넣는다 (데이터 점검의 범위 all, 2026-11-15)
TAG_NAME_MAX = 40
TEMPLATE_NAME_MAX = 40   # 가릴 영역 템플릿 이름


class TemplateExists(ValueError):
    """같은 이름의 가릴 영역 템플릿이 있다 — 덮어쓸지 사람에게 물어야 한다(서버 409)."""


@dataclass(frozen=True)
class TagFilter:
    """목록의 태그 조건 (2026-11-04 사용자 요청 — 여러 개를 넣고 빼기).

    `inc` 는 붙어 있어야 할 태그 — `match_any` 가 거짓이면 **전부**(클래스 필터와 같은 교집합), 참이면 하나라도.
    `exc` 는 하나라도 붙어 있으면 빼는 태그. `none` 이면 태그가 하나도 없는 것만이고 `inc`·`exc` 는 보지 않는다.
    """
    inc: tuple[int, ...] = ()
    exc: tuple[int, ...] = ()
    match_any: bool = False
    none: bool = False

    @classmethod
    def of(cls, tag: int | str | TagFilter | None) -> TagFilter | None:
        """예전 꼴(태그 id 하나, NO_TAG)도 받는다."""
        if tag is None or isinstance(tag, TagFilter):
            return tag
        if tag == NO_TAG:
            return cls(none=True)
        return cls(inc=(int(tag),))


# 목록이 한 장마다 받는 열: 박스 수와 붙은 태그 id(쉼표로 이은 문자열, 없으면 NULL)
_LIST_COLS = (
    "i.*, (SELECT COUNT(*) FROM boxes b WHERE b.image_id=i.id) AS n_boxes,"
    " (SELECT GROUP_CONCAT(t.tag_id) FROM image_tags t WHERE t.image_id=i.id) AS tag_ids"
)


def clean_tag_name(name: str) -> str:
    """태그 이름 다듬기. 앞뒤 공백을 떼고, 비었거나 너무 길면 ValueError."""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("태그 이름을 넣어 주세요.")
    if len(name) > TAG_NAME_MAX:
        raise ValueError(f"태그 이름은 {TAG_NAME_MAX}자까지입니다.")
    return name


def clean_template_name(name: str) -> str:
    """가릴 영역 템플릿 이름 다듬기 (태그 이름과 같은 규칙). 비었거나 너무 길면 ValueError."""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("템플릿 이름을 넣어 주세요 (예: 카메라A_1).")
    if len(name) > TEMPLATE_NAME_MAX:
        raise ValueError(f"템플릿 이름은 {TEMPLATE_NAME_MAX}자까지입니다.")
    return name


def clean_work_name(name: str | None) -> str | None:
    """작업 배치 이름 다듬기 — 앞뒤·겹친 공백을 떼고, 비면 None(이름 없음 — 화면이 종류·시각으로 적는다). 너무 길면 ValueError."""
    name = " ".join(str(name or "").split())
    if len(name) > WORK_NAME_MAX:
        raise ValueError(f"작업 배치 이름은 {WORK_NAME_MAX}자까지입니다.")
    return name or None


def _list_where(
    status: str | None, classes: list[int] | None, empty: bool, camera: str | None = None,
    domain: str | None = None, split: str | None = None, tag: int | str | TagFilter | None = None,
    work: int | str | None = None,
) -> tuple[str, list]:
    """목록·개수가 함께 쓰는 WHERE 절. 둘이 어긋나면 묶음 수가 틀어진다.

    클래스 조건은 '전부 가진 것'(교집합)이다 — 고른 클래스 중 **서로 다른 것 몇 개가
    이 이미지에 있는지**를 세어 고른 개수와 같은지 본다. 'A 나 B' 로 하려면 `IN` 만으로
    충분하지만, 검수에서 원하는 것은 '둘 다 있는 장면' 쪽이었다 (2026-09-21 사용자 요청).
    """
    parts: list[str] = []
    args: list = []
    if status == LIVE:               # 휴지통만 뺀 전부 — health_snapshot(approved_only=False) 와 같은 조건이어야 한다
        parts.append("i.status != 'trashed'")
    elif status and status != "all":
        parts.append("i.status=?")
        args.append(status)
    if camera == NO_CAMERA:          # 카메라(출처, docs/provenance.md) — 다른 조건과 AND
        parts.append("i.camera IS NULL")
    elif camera:
        parts.append("i.camera=?")
        args.append(camera)
    if domain == NO_DOMAIN:
        parts.append("i.domain IS NULL")
    elif domain:
        parts.append("i.domain=?")
        args.append(domain)
    if split == NO_SPLIT:            # 분할(train·val·test) — 보기만 한다. 바꾸는 것은 split.py 뿐
        parts.append("i.split IS NULL")
    elif split:
        parts.append("i.split=?")
        args.append(split)
    if work == NO_WORK:              # 작업 배치(한 번에 넣은 묶음, 2026-11-23) — 다른 조건과 AND
        parts.append("i.work_batch IS NULL")
    elif work is not None and work != "":
        parts.append("i.work_batch=?")
        args.append(int(work))
    tf = TagFilter.of(tag)           # 태그 — 넣을 것(전부/하나라도)·뺄 것, 또는 하나도 없는 것 (TagFilter)
    if tf is not None and tf.none:
        parts.append("NOT EXISTS (SELECT 1 FROM image_tags t WHERE t.image_id=i.id)")
    elif tf is not None:
        has = "EXISTS (SELECT 1 FROM image_tags t WHERE t.image_id=i.id AND t.tag_id IN ({}))"
        if tf.inc and (tf.match_any or len(tf.inc) == 1):
            parts.append(has.format(",".join("?" * len(tf.inc))))
            args += list(tf.inc)
        else:                        # 전부 — 태그마다 따로 묻는다
            for t in tf.inc:
                parts.append(has.format("?"))
                args.append(t)
        if tf.exc:
            parts.append("NOT " + has.format(",".join("?" * len(tf.exc))))
            args += list(tf.exc)
    if empty:
        parts.append("NOT EXISTS (SELECT 1 FROM boxes b WHERE b.image_id=i.id)")
    elif classes:
        want = sorted(set(classes))
        marks = ",".join("?" * len(want))
        parts.append(
            f"(SELECT COUNT(DISTINCT b.cls) FROM boxes b"
            f"  WHERE b.image_id=i.id AND b.cls IN ({marks})) = ?"
        )
        args += [*want, len(want)]
    return (" WHERE " + " AND ".join(parts)) if parts else "", args


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def copy_db(src: Path, dst: Path) -> Path:
    """DB 를 dst 로 뜬다(sqlite backup — 다른 연결이 쓰는 중이어도 일관된 사본). **다 뜬 뒤에야 dst 이름이 생긴다**
   : 같은 폴더의 `<dst 이름>.tmp` 에 뜨고 연결을 닫은 뒤 바꿔 끼우고, 도중에 실패하면(디스크가 참·
    잠금) 그 임시 파일을 지운다. 전에는 dst 에 바로 떠서 덜 뜬(0바이트일 수도 있는) 파일이 남았다 — 하루 사본이면 그날의
    사본으로 쳐져 그날은 다시 뜨지 않았고, 보관 개수(keep)도 한 칸 차지했다. src 가 없으면 FileNotFoundError(빈 DB 를 만들지
    않는다). 임시 파일 이름(`….db.tmp`)은 하루 사본의 이름 꼴(`….db`)에 걸리지 않는다."""
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        raise FileNotFoundError(f"DB 가 없습니다: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    try:
        con = sqlite3.connect(src, timeout=30.0)
        try:
            out = sqlite3.connect(tmp)
            try:
                con.backup(out)
            finally:
                out.close()
        finally:
            con.close()
        os.replace(tmp, dst)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass                                # 못 지우면 둔다 — `.tmp` 는 사본으로 치지 않는다
        raise
    return dst


def free_backup_path(db: Path, tag: str) -> Path:
    """도구가 DB 를 바꾸기 전에 뜨는 사본의 이름 — `<db 이름>.bak_<tag>_<초 단위 시각>`, 그 이름(이나 뜨는 중의 `.tmp`)이 이미 있으면
    `_2`·`_3` … 을 붙인 첫 빈 이름. 시각만으로 지어 같은 초에 두 번 돌리면 두 번째 실행이 첫 실행 전의
    사본을 말없이 덮었다(crop_images·mask_images — merge_class·import_proposals 도 같은 꼴). 같은 초에 같은 DB 로 두 도구를 동시에
    시작하는 일까지는 막지 않는다(이름은 `copy_db` 가 다 뜬 뒤에야 생긴다)."""
    db = Path(db)
    base = db.with_name(f"{db.name}.bak_{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    path, n = base, 1
    while path.exists() or path.with_name(path.name + ".tmp").exists():
        n += 1
        path = base.with_name(f"{base.name}_{n}")
    return path


# DB 스키마 버전 — SQLite 머리의 `PRAGMA user_version` 에 적는다 (포터블 앱 5단계 — docs/portable/m01-survey.md).
# 그 전에는 버전이 없었고(0), 열을 더하는 일은 `Store.__init__` 이 '없으면 더한다'(ALTER TABLE ADD COLUMN)로 맞췄다. 그것으로
# 열 하나는 충분했지만, 이미지 경로처럼 **값을 바꾸는** 마이그레이션(계획 6단계)은 '어디까지 했나' 를 알아야 한다.
#   1 — 2026-11-28 의 스키마 그대로(표 11개: images·boxes·box_history·hist_lists·masks·mask_templates·tags·image_tags·
#       work_batches·classes·sqlite_sequence 밖의 것 — `_SCHEMA` 와 아래 ALTER). 값을 바꾸지 않고 번호만 적었다.
#   2 — 2026-11-28, 포터블 앱 6단계: 열 `images.rel`(이미지 경로를 **DB 폴더 기준** 상대경로로, '/' 로 이은 것 — DB 폴더 밖이면
#       NULL). `images.path`(절대경로)는 그대로 두고 지금처럼 모두가 읽는다 — rel 은 폴더를 옮겼을 때 path 를 다시 찾는 데만
#       쓴다(`Store._relocate` — 아래 '이미지 경로'). 더하기 전에 사본을 뜬다(`<이름>_before_relpath_<시각>.db`).
#   3 — 2026-11-29 (GPT-6.2 Astra 리뷰): 열 `images.rev` — 이미지의 **편집 버전**. 라벨·상태가 바뀔 때마다(updated_at 을 쓰는
#       UPDATE · 그 이미지의 boxes·masks 행이 바뀔 때) 트리거가 1씩 올린다(`_REV_TRIGGERS`). updated_at 은 초 단위라 같은 초의
#       두 수정을 못 가렸다 — 두 탭의 자동 저장(`set_boxes_rev` 의 expect_rev → 409)과 자동 라벨링의 '시작 때 본 그대로인가'
#       (`apply_prediction`)가 이것을 견준다. 값의 크기에는 뜻이 없고 같은지만 본다. 더하기 전에 사본(`<이름>_before_rev_<시각>.db`).
#   4 — 2026-12-06 (사용자 결정, docs/db-integrity-design.md): 무결성 트리거(`integrity.install`) — 앱 밖 sqlite3 의 쓰기도
#       정수가 아닌 클래스 번호·숫자가 아닌 좌표·이미지 행이 없는 박스와 영역·읽을 수 없는 영역을 넣지 못한다. 값은 바꾸지
#       않지만 이미지가 든 DB 는 더하기 전에 사본(`<이름>_before_integrity_<시각>.db`). 열 때 그런 줄이 이미 있으면
#       아무것도 쓰기 전에 `integrity.DamagedDB` 로 열지 않는다(고치기는 `labeler.py repair`).
# 버전을 올리는 새 마이그레이션은 `Store.__init__` 에서 '지금 번호 < N 이면' 으로 가르고, 값을 바꾸기 전에 `copy_db` 로 사본을 뜬다.
# **이 프로그램보다 새 버전의 DB 는 열지 않는다** — 옛 코드가 모르는 꼴의 값을 덮을 수 있다(그 전 코드는 이 번호를 안 본다).
SCHEMA_VERSION = 4

# 편집 버전(images.rev, 스키마 3)을 올리는 트리거 — 열이 생긴 뒤에 만든다(Store.__init__). updated_at 을 SET 에 넣은 UPDATE 는 값이
# 같아도 걸린다(SQLite 의 `UPDATE OF`) — 같은 초의 두 저장도 갈린다. 안의 UPDATE 는 rev 만 바꿔 다시 걸리지 않는다. 라벨이 아닌 것
# (작업 배치·카메라 키·촬영 시각 — updated_at 을 그대로 두는 길)은 올리지 않는다.
_REV_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS rev_images AFTER UPDATE OF updated_at ON images
BEGIN UPDATE images SET rev = rev + 1 WHERE id = NEW.id; END;
CREATE TRIGGER IF NOT EXISTS rev_boxes_ins AFTER INSERT ON boxes
BEGIN UPDATE images SET rev = rev + 1 WHERE id = NEW.image_id; END;
CREATE TRIGGER IF NOT EXISTS rev_boxes_del AFTER DELETE ON boxes
BEGIN UPDATE images SET rev = rev + 1 WHERE id = OLD.image_id; END;
CREATE TRIGGER IF NOT EXISTS rev_boxes_upd AFTER UPDATE ON boxes
BEGIN UPDATE images SET rev = rev + 1 WHERE id IN (OLD.image_id, NEW.image_id); END;
CREATE TRIGGER IF NOT EXISTS rev_masks_ins AFTER INSERT ON masks
BEGIN UPDATE images SET rev = rev + 1 WHERE id = NEW.image_id; END;
CREATE TRIGGER IF NOT EXISTS rev_masks_del AFTER DELETE ON masks
BEGIN UPDATE images SET rev = rev + 1 WHERE id = OLD.image_id; END;
CREATE TRIGGER IF NOT EXISTS rev_masks_upd AFTER UPDATE ON masks
BEGIN UPDATE images SET rev = rev + 1 WHERE id IN (OLD.image_id, NEW.image_id); END;
"""


def _as_expected(row, expect: tuple) -> bool:
    """행이 부르는 쪽이 본 (상태, 편집 버전 rev) 또는 옛 꼴 (상태, updated_at) 그대로인가 — 둘째 값이 정수면 rev 로 견준다
    (2026-11-29: updated_at 은 초 단위라 같은 초의 수정을 못 가렸다. 도구들은 rev 를 넘긴다)."""
    status, mark = expect
    if row["status"] != status:
        return False
    if isinstance(mark, int) and not isinstance(mark, bool):
        return int(row["rev"]) == mark
    return row["updated_at"] == mark


class BulkChanged(RuntimeError):
    """같은 자리 일괄 수정 — 찾은(미리 본) 박스가 적용하기 전에 바뀌었다. 아무것도 바꾸지 않았다(store.set_class_bulk 의 expect)."""


class ClassChanged(RuntimeError):
    """remove_last_class — 지우려던 (번호, 이름) 이 지금 클래스 목록의 맨 끝이 아니다(그새 목록이 바뀌었거나 가운데 클래스).
    아무것도 바꾸지 않았다."""

    def __init__(self, index: int, name: str):
        super().__init__(f"클래스 {index} '{name}' 은 지금 목록의 맨 끝이 아닙니다")
        self.index = index
        self.name = name


class ClassInUse(RuntimeError):
    """remove_last_class·set_classes(refuse_used) — 지우려는 번호(또는 그 뒤 번호)를 쓰는 박스가 n 개 있다. 아무것도 바꾸지 않았다."""

    def __init__(self, index: int, n: int):
        super().__init__(f"클래스 {index} 번 이상을 쓰는 박스가 {n}개 있습니다")
        self.index = index
        self.n = n


class ClassAdopts(RuntimeError):
    """add_class·set_classes(adopt=False) — 이 쓰기가 새로 만들 클래스 번호를 이미 쓰는 박스가 있다(목록에 없는 번호 — 앱 밖에서 쓴
    줄이거나 이름을 잃은 클래스의 박스). 그대로 더하면 그 박스가 말없이 새 클래스 박스가 되므로 아무것도 바꾸지 않았다(전에는 맨 끝 지우기는 그 박스 때문에 막으면서 더하기·목록 늘리기는 묻지 않고 새 클래스에 넘겼다:
    `UnknownClass` 머리말이 결함이라고 한 그 결과다). held 는 {새 번호: 그 번호를 쓰는 박스 수}(`_adopted`) — adopt 로 확인한 수를
    실어 왔는데 센 것과 달라도 이것이다(지금 센 수 — `_adopt_check`)."""

    def __init__(self, held: dict[int, int]):
        super().__init__("새 클래스 번호를 이미 쓰는 박스가 있습니다: "
                         + ", ".join(f"{k}번 {n}개" for k, n in sorted(held.items())))
        self.held = held


class ClassesChanged(RuntimeError):
    """set_classes(refuse_rename) — 쓰기 트랜잭션 안에서 보니 바꿀 번호에 다른 이름이 들어 있다(부르는 쪽이 목록을 읽은 뒤 다른
    프로세스가 클래스를 더했다). 덮으면 그 번호를 쓰는 박스의 뜻이 바뀌므로 아무것도 바꾸지 않았다(2026-12-04 세 번째 리뷰 검증 —
    시작 모델 바꾸기가 설정 파일을 쓰는 사이 다른 프로세스가 더한 클래스를 계획한 이름으로 덮었다). indexes 는 이름이 다른 번호들."""

    def __init__(self, indexes: list[int]):
        super().__init__(f"클래스 목록이 그사이 바뀌었습니다(번호 {', '.join(map(str, indexes))})")
        self.indexes = indexes


class ClassNumbering(RuntimeError):
    """classes 표의 번호(idx)가 0 부터 빈 자리 없이 이어지지 않는다 — 글은 `_numbering_problem`. 아무것도 바꾸지 않았다.
    앱은 목록의 자리를 클래스 번호로 쓰는데(`get_classes`) 맨 끝 클래스 지우기·뒤에 붙이기의 확인은 표의 번호를 본다 — 그대로 두면
    지우기 미리 보기는 통과하고 묻고 난 뒤의 진짜 지우기만 '목록이 바뀌었습니다' 로 막혔고(새로 고쳐도 같았다), 클래스를 더하는
    시작 모델 바꾸기는 '그사이 다른 프로그램이 더했다' 로 막혔고, 서버를 켤 때의 맞추기는 말없이 멈췄다."""

    def __init__(self, problem: str):
        super().__init__(problem)
        self.problem = problem


class ClassOutside(RuntimeError):
    """라벨 파일로 나갈 박스가 클래스 목록에 없는 번호를 쓴다(`Store.label_classes`) — 아무것도 쓰지 않았다."""


class ClassNameClash(RuntimeError):
    """set_classes — 쓰려는 목록에 같은 이름이 두 번 있거나, 목록보다 뒤라 그대로 두는 줄과 같은 이름이 있다(classes.name 은 UNIQUE).
    글은 `_name_clash`(어느 항목이 DB 의 몇 번과 겹치는지·고칠 것). 아무것도 바꾸지 않았다. 전에는
    INSERT 가 sqlite3.IntegrityError(UNIQUE constraint failed)를 냈고 잡는 곳이 없어, 설정에서 가운데 클래스를 지운 목록이면 폴더
    스캔이 미라벨 이미지까지 한 장도 못 넣고 멈췄다."""

    def __init__(self, problem: str):
        super().__init__(problem)
        self.problem = problem


class UnknownClass(ValueError):
    """박스를 쓰려는 트랜잭션 안에서 보니 그 클래스 번호가 클래스 목록에 없다 — 아무것도 쓰지 않았다(set_boxes_rev 의
    check_classes·set_class_bulk). 서버는 요청을 받을 때 번호를 보지만, 그 확인과 쓰기 사이에 다른 요청이 맨 끝 클래스를 지우면
    (`remove_last_class`) 목록에 없는 번호의 박스가 남아, 나중에 더한 클래스가 그 번호를 이어받아 그 박스를 말없이 가져갔다. missing 은 없는 번호들."""

    def __init__(self, missing: list[int]):
        super().__init__(f"클래스 목록에 없는 번호입니다: {', '.join(map(str, missing))}")
        self.missing = missing



def _unknown_classes(con: sqlite3.Connection, used) -> list[int]:
    """used(클래스 번호들) 가운데 지금 classes 표에 없는 번호 — 쓰기 트랜잭션 안에서 부른다(그래야 지우기와 엇갈리지 않는다)."""
    used = {int(c) for c in used}
    if not used:
        return []
    known = {int(r[0]) for r in con.execute("SELECT idx FROM classes")}
    return sorted(used - known)


def _adopted(con: sqlite3.Connection, lo: int, hi: int) -> dict[int, int]:
    """번호 lo 이상 hi 미만(이 쓰기가 새로 만들 클래스 번호)을 이미 쓰는 박스 수 {번호: n} — 쓰기 트랜잭션 안에서 부른다(`ClassAdopts`).
    boxes 표 그대로 센다(휴지통에 든 이미지의 박스도 — `remove_last_class` 와 같다)."""
    if hi <= lo:
        return {}
    return {int(r[0]): int(r[1]) for r in con.execute(
        "SELECT cls, COUNT(*) FROM boxes WHERE cls >= ? AND cls < ? GROUP BY cls", (lo, hi))}


def _adopt_check(con: sqlite3.Connection, lo: int, hi: int, adopt: bool | Mapping[int, int] | None) -> None:
    """이 쓰기가 새로 만들 번호(lo 이상 hi 미만)를 이미 쓰는 박스(`_adopted`)를 adopt 대로 본다 — 쓰기 트랜잭션 안에서 부른다.
    True 면 보지 않는다(잃은 이름을 되살리는 길 — `Store.set_classes` 의 adopt). False·None 이면 그런 박스가 하나라도 있으면
    `ClassAdopts`. {번호: 개수} 면 지금 센 것이 그것과 꼭 같을 때만 지나가고(그런 박스가 이제 없어도 지나간다 — 넘길 박스가 없다),
    다르면 지금 센 수로 `ClassAdopts`. 전에는 409 에서 확인한 뒤 다시 보낸 요청이 adopt: true
    하나라, 확인한 뒤 그새 폴더 스캔·다른 탭이 그 번호로 넣은 박스까지 묻지 않고 새 클래스에 넘겼다 — 사람이 본 수를 실어 보내게 해
    같은 트랜잭션 안에서 견준다."""
    if adopt is True:
        return
    taken = _adopted(con, lo, hi)
    if not taken:
        return
    if adopt is None or adopt is False or {int(k): int(v) for k, v in adopt.items()} != taken:
        raise ClassAdopts(taken)


def _class_mismatch(con: sqlite3.Connection, used, expect: Mapping[int, str]) -> tuple[list[int], list[int]]:
    """used(클래스 번호들) 가운데 지금 classes 표에 없는 번호(missing)와, 있지만 이름이 expect(부르는 쪽이 번호를 이을 때 읽은
    {번호: 이름})와 다른 번호(renamed) — 쓰기 트랜잭션 안에서 부른다. expect 에 없는 번호도 renamed 다(무엇으로 이었는지 모른다).
    번호만 보면 다른 프로세스가 맨 끝 클래스를 지우고 새 클래스를 더한 사이에 이은 박스가 그 새 클래스로 들어갔다(`ingest_batch(check_classes=)`)."""
    used = {int(c) for c in used}
    if not used:
        return [], []
    held = {int(r[0]): str(r[1]) for r in con.execute("SELECT idx, name FROM classes")}
    missing = sorted(c for c in used if c not in held)
    renamed = sorted(c for c in used if c in held and held[c] != (str(expect[c]) if c in expect else None))
    return missing, renamed


def _check_classes(con: sqlite3.Connection, used, check: bool | Mapping[int, str]) -> None:
    """박스를 쓰기 전의 클래스 확인 — 쓰기 트랜잭션 안에서 부른다. check 가 참이면 번호가 지금 목록에 있는지만(없으면
    `UnknownClass`), {번호: 이름} 이면 이름까지(`_class_mismatch` — 다르면 `ClassesChanged`). 번호만 보면 다른 탭·프로세스가 맨 끝
    클래스를 지우고 새 클래스를 더한 사이에, 옛 목록을 든 화면·자동 라벨링이 고른 번호가 그 새 클래스로 들어갔다(2026-12-07 리뷰)."""
    if isinstance(check, Mapping):
        missing, renamed = _class_mismatch(con, used, check)
        if missing:
            raise UnknownClass(missing)
        if renamed:
            raise ClassesChanged(renamed)
    elif check:
        missing = _unknown_classes(con, used)
        if missing:
            raise UnknownClass(missing)


def _daily_stamp(name: str, stem: str) -> datetime | None:
    """`backup_daily` 가 만든 이름(`<stem>_YYYYMMDD_HHMMSS.db`)이면 그 시각, 아니면 None. **숫자가 진짜 날짜·시각인 것만** — 글자 수만
    보면(`????????_??????`) 사람이 둔 사본(`labeling_20261201_manual.db`)을 오래된 하루 사본으로 지우고, 그날 손으로 뜬 사본이 있으면
    하루 사본을 뜨지 않았다(2026-12-18 외부 리뷰 P1-06)."""
    m = re.fullmatch(re.escape(stem) + r"_(\d{8}_\d{6})\.db", name, re.ASCII)
    if m is None:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
    except ValueError:
        return None


def _numbering_problem(rows) -> str | None:
    """classes 표의 (idx, name) 줄(번호 순)이 0 부터 빈 자리 없이 이어지지 않으면 그것을 알리는 글, 이어지면 None. 빈 자리는 앱 밖(sqlite3 등)에서 classes 줄을 지웠거나 예전 판(B1 검증 전)의 다른 프로세스 더하기·지우기가 겹친 흔적이다.
    무엇이 빈 이름이었는지는 DB 가 모른다 — 고치는 것은 사람이다(하루 사본으로 되돌리기·빈 번호에 이름 넣기). 지우기·뒤에 붙이기는
    트랜잭션 안에서 이것으로 막고(`ClassNumbering`), 서버의 클래스 더하기·지우기·클래스를 붙이는 시작 모델 바꾸기의 미리 보기·서버를
    켤 때의 맞추기·시드 COCO 넣기는 먼저 이 글을 낸다(`Store.class_numbering_problem`). 붙이지 않는 시작 모델 바꾸기는 그대로 된다
    (같은 목록은 쓰지 않는다 — 8c34aa0 검증 A2). 폴더 스캔의 클래스 목록 쓰기(`set_classes`)도 빈 자리 위로는 쓰지 않는다(전에는 설정의 목록을 빈 자리에 써 그 뒤 클래스의 번호를 옮겼다).
    빈 번호는 셈으로 센다 — 0 부터 가장 큰 번호까지 다 늘어놓으면 앱 밖에서 큰 번호(10억)를 쓴 DB 에서 한 번에 수십 초·수십 GB 를
    썼다(쓰기 잠금 안에서도 — 같은 검증 B2). 늘어놓는 것은 앞의 다섯뿐이다."""
    pairs = [(int(r[0]), str(r[1])) for r in rows]
    if [i for i, _n in pairs] == list(range(len(pairs))):
        return None
    nonneg = sorted({i for i, _n in pairs if i >= 0})
    n_gaps = nonneg[-1] + 1 - len(nonneg) if nonneg else 0
    gaps: list[int] = []                # 앞의 빈 번호 다섯까지
    want = 0
    for i in nonneg:
        while want < i and len(gaps) < 5:
            gaps.append(want)
            want += 1
        if len(gaps) >= 5:
            break
        want = i + 1
    low_rows = [(i, n) for i, n in pairs if i < 0]
    low = [f"{i}('{n}')" for i, n in low_rows]
    pos, (idx, name) = next((p, pr) for p, pr in enumerate(pairs) if pr[0] != p)
    what = []
    if n_gaps:
        what.append(f"빈 번호 {', '.join(map(str, gaps))}" + (f" 외 {n_gaps - len(gaps)}개" if n_gaps > len(gaps) else ""))
    if low:
        what.append(f"0 보다 작은 번호 {', '.join(low[:5])}")
    if n_gaps and low_rows:
        # 0 보다 작은 줄이 빈 자리에서 옮겨 간 것이면 INSERT 로는 못 고친다 — 이름은 UNIQUE 라 같은 이름을 못 넣고, 다른 이름을
        # 넣으면 0 보다 작은 줄이 그대로 남는다
        fix = (f"0 보다 작은 번호의 줄을 빈 번호로 옮기세요 — 검수 서버를 끈 뒤 sqlite3 로 예: \"UPDATE classes SET idx = {gaps[0]} "
               f"WHERE idx = {low_rows[0][0]}\"(그 이름의 박스가 쓰는 번호인지 먼저 보세요)")
    elif n_gaps:
        fix = (f"빈 번호의 이름을 알면 검수 서버를 끈 뒤 sqlite3 로 \"INSERT INTO classes(idx, name) VALUES ({gaps[0]}, '이름')\" 을 "
               "돌리세요")
    else:
        fix = "검수 서버를 끈 뒤 sqlite3 로 그 줄의 idx 를 0 부터 이어지게 고치세요"
    return (f"DB 의 클래스 번호(classes 표의 idx)가 0 부터 빈 자리 없이 이어지지 않습니다({' · '.join(what)}) — 앱은 목록의 자리를 "
            f"번호로 쓰는데('{name}': idx {idx}, 목록의 자리 {pos}) 박스의 번호·클래스 지우기·뒤에 붙이기의 확인은 idx 를 봅니다. 앱 밖"
            "(sqlite3 등)에서 classes 표의 줄을 지웠거나 예전 판의 클래스 더하기·지우기가 겹친 흔적이라, 맞출 때까지 클래스 목록을 "
            "바꾸지 않습니다(클래스 더하기·지우기, 클래스를 붙이는 시작 모델 바꾸기, 폴더 스캔이 설정·classes.txt 의 목록을 쓰는 것, 시드 COCO "
            f"넣기). 실수로 지웠으면 DB 를 하루 사본(DB 옆 backups/)으로 되돌리고, {fix}")


# 같은 이름이 두 번인 클래스 목록을 고치는 법 — 이 모듈의 `_name_clash`(DB 에 쓰는 마지막 관문 — classes.txt 의 목록은 이것만
# 거친다)와 설정의 classes 의 같은 이름 글(`ingest.class_list_problem`)이 함께 쓴다. 겹친 이름이 목록의 어디에 있든 맞고 DB 를 몰라도
# 맞아야 한다. 전에는 설정 쪽 글이 'DB 의 클래스 목록과 같은 자리의 줄을 남기고 다른 줄을
# 지웁니다', 이 모듈의 글이 '한 줄만 남기세요' 라고 해, 5번째 줄(bus)을 'car' 로 잘못 적고 끝에 새 클래스(vest)를 더한 사람이 그 줄을
# 지우면 그 뒤 클래스가 한 칸씩 당겨진 목록이 검사를 지나 폴더 스캔이 DB 의 4번 bus 를 truck 으로 … 9번 cone 을 vest 로 경고 없이
# 바꿨다(옳은 고침은 5번째 줄을 bus 로 되돌리기)
SAME_NAME_FIX = ("잘못 적은 이름을 원래 이름으로 되돌리세요 — 박스는 목록의 자리를 번호로 가리키니 원래 이름은 같은 자리의 DB 클래스입니다"
                 "(검수 화면 클래스 칸의 위에서 같은 순서. 칸에 아직 없는 새 클래스면 뜻한 이름으로). 지워도 되는 것은 맨 끝 이름뿐입니다 — "
                 "가운데 이름을 지우면 그 뒤 클래스의 번호가 하나씩 당겨져 박스가 다른 클래스를 가리킵니다")


def _name_clash(names, held: Mapping[int, str]) -> str | None:
    """set_classes 가 쓸 목록(names)이 classes 표의 UNIQUE(name)에 걸리는 까닭, 안 걸리면 None — 같은 이름이 목록에 두 번 있거나,
    목록보다 뒤라 그대로 두는 줄(held 의 번호 >= len(names) — 목록을 줄이는 쓰기는 부르는 쪽이 그 줄을 held 에 넣지 않는다)과 같은
    이름이다. 설정에서 가운데 클래스를 지운 목록이면 DB 의 뒤쪽 이름이 앞 번호에 와서 그렇다(`ClassNameClash`).
    이름은 `classmap.norm`(대소문자·앞뒤 빈칸 무시)으로 견준다 — 모델 예측(`classmap.build_class_map`)과 시드 COCO 카테고리를 그렇게
    견주어 이으니, 그렇게만 다른 두 이름이 표에 함께 들면 그 이름의 박스가 뒤의 번호로 갔다(전에는
    글자 그대로 견줘, 화면에서 더한 'Van'(10)이 있는 DB 에 설정의 5번째를 'van' 으로 바꾼 폴더 스캔이 'van'(4)·'Van'(10)을 함께 두었다 —
    UNIQUE 는 글자 그대로라 막지 않는다). 목록 안 번호의 이름을 대소문자·빈칸만 바꾸는 쓰기(4번 'Van' → 'van')는 그 줄의 이름
    바꾸기라 겹침이 아니다(그 줄은 그대로 두는 줄이 아니다). 이 쓰기가 만들지 않는 겹침도 막지 않는다 — 두 줄 다 DB 의 그 번호에 그
    이름 그대로면(예전 판·앱 밖이 남긴 'car'·'Car' — 글자가 다른 두 줄이라 UNIQUE 에도 안 걸린다) 그대로 두는 것이라, 막으면 그런 DB
    에서는 폴더 스캔이 쓰는 목록(DB 를 옮겨 적은 classes.txt 끝에 클래스를 더한 것, 겹친 두 이름 가운데 뒤의 것보다 앞에서 끝나고 그
    안의 이름을 고친 설정의 classes)과 클래스를 붙이는 시작 모델 바꾸기(DB 의 목록 뒤에 붙인다)가 늘 막힌다. 시작 모델 바꾸기는 그
    목록을 설정 파일에도 적어, 다음에 켤 때 설정의 같은 이름 검사(`ingest.class_list_problem`)가 그 설정의 classes 를 받지 않는다(예전
    판부터 그렇다). 서버를 켤 때의 맞추기는 DB 의 목록을 앞부분으로 품은 설정만 DB 뒤에 붙이니 겹친 두 줄이 다 그 설정에 들어 그
    검사에서 먼저 걸린다 — 이 면제에 닿지 않는다.
    held 에 없는 번호는 이 쓰기가 새로 적는 것으로 본다 — held 가 {} 면 견줄 DB 줄이 없으니 목록 안의 겹침을 다 막는다. 같은 이름 글의
    고칠 것은 `SAME_NAME_FIX`(줄을 지우라고 하지 않는다 — cc-1)."""
    from .classmap import norm

    kept = {norm(n): (i, n) for i, n in held.items() if i >= len(names)}
    first: dict[str, tuple[int, str]] = {}
    for p, n in enumerate(map(str, names)):
        k = norm(n)
        mine = held.get(p) != n                 # 이 쓰기가 이 번호에 새로 적는 이름(새 번호·이름 바꾸기)
        if k in first and (mine or held.get(first[k][0]) != first[k][1]):
            q, m = first[k]
            at = next((i for i, h in sorted(held.items()) if norm(h) == k), None)
            return (f"쓰려는 클래스 목록에 '{n}' 이 두 번 있습니다({q + 1}번째·{p + 1}번째"
                    + (f" — DB 에서는 번호 {at}" if at is not None else "")
                    + (f" — {m!r}·{n!r} 은 대소문자·앞뒤 빈칸만 달라 같은 이름으로 읽힙니다" if m != n else "")
                    + f") — 클래스 이름은 하나씩이어야 합니다. {SAME_NAME_FIX}")
        if k in kept and mine:
            i, h = kept[k]
            return (f"쓰려는 클래스 목록의 {p + 1}번째 '{n}' 이 DB 에는 번호 {i} 로 있습니다("
                    + (f"'{h}' — 대소문자·앞뒤 빈칸만 달라도 같은 이름으로 읽힙니다. " if h != n else "")
                    + "목록보다 뒤라 그대로 두는 클래스 — 같은 이름을 둘 수 없습니다). 클래스를 빼거나 순서를 바꾸면 그 뒤 클래스의 번호가 "
                    "옮겨 가 박스가 다른 클래스를 가리킵니다 — 목록을 DB 의 클래스 목록(검수 화면의 클래스 칸)과 같은 순서로 두세요(클래스를 "
                    "빼려면 맨 끝 클래스만, 박스가 없을 때 화면에서 지웁니다)")
        first.setdefault(k, (p, n))             # 그대로 두는 겹침이면 앞의 것과 견준다
    return None


def _hidden_fits(out: dict[int, dict[str, int]], hidden: dict[tuple[int, str], int]) -> bool:
    """가려진 박스 수(`Store._hidden_counts`)가 같은 읽기의 클래스·상태별 박스 수(`Store.class_box_counts`) 안에 드는가 — 가려진
    박스도 그 박스이니 늘 들어야 한다. 안 들면 캐시가 낡은 것이다(V5[3])."""
    return all(n <= out.get(cls, {}).get(status, 0) for (cls, status), n in hidden.items())


class IngestConflict(RuntimeError):
    """ingest_batch(adopt=True) — 넣으려는 경로가 이미 DB 에 있고, 폴더 스캔이 막 넣은 빈 행(미라벨·박스·영역 없음)도 아니다.
    아무것도 쓰지 않았다(트랜잭션째 되돌림). paths 는 그런 경로들."""

    def __init__(self, paths: list[str]):
        super().__init__(f"이미 DB 에 있고 손댄 흔적이 있는 경로 {len(paths)}개: {paths[:3]}")
        self.paths = paths


def _next_image_id(con: sqlite3.Connection, current_id: int, status: str) -> int | None:
    """`Store.next_image_id` 의 본문 — 연결을 받아 `image_detail` 의 읽기 트랜잭션 안에서도 쓴다."""
    cur = con.execute("SELECT uncertainty FROM images WHERE id=?", (current_id,)).fetchone()
    if cur is None:
        return None
    row = con.execute(
        "SELECT id FROM images WHERE status=?"
        " AND (uncertainty < ? OR (uncertainty = ? AND id > ?))"
        " ORDER BY uncertainty DESC, id ASC LIMIT 1",
        (status, cur["uncertainty"], cur["uncertainty"], current_id),
    ).fetchone()
    if row:
        return int(row["id"])
    # 끝까지 갔으면 맨 앞으로 되돌아간다(현재 이미지는 제외).
    row = con.execute(
        "SELECT id FROM images WHERE status=? AND id<>?"
        " ORDER BY uncertainty DESC, id ASC LIMIT 1",
        (status, current_id),
    ).fetchone()
    return int(row["id"]) if row else None


class FileChanged(Exception):
    """저장하려는 쪽이 연 그림의 (원시) 크기(expect_size)와 지금 DB 의 크기가 다르다 — 그새 그림 파일이 바뀌었다(`tools/crop_images.py`
    가 잘라 냈다 — `replace_file`). 그 화면의 박스는 옛 그림의 정규화 좌표라 덮어쓰면 엉뚱한 자리가 된다. 아무것도 쓰지 않았다.
    size 는 지금 (가로, 세로), rev 는 지금 편집 버전(2026-12-20 4차 전체 리뷰 P1-03)."""

    def __init__(self, image_id: int, size: tuple[int, int], rev: int):
        super().__init__(f"이미지 {image_id} 의 그림이 바뀌었습니다(지금 {size[0]}×{size[1]})")
        self.image_id = image_id
        self.size = size
        self.rev = rev


class EditConflict(Exception):
    """저장하려는 쪽이 본 편집 버전(expect_rev)과 지금 DB 의 버전이 다르다 — 그 사이 다른 탭·작업이 이 이미지를 바꿨다.
    아무것도 쓰지 않았다. rev 는 지금 버전. 여러 장을 견준 쓰기(`unlabel_pending`)는 다른 장 전부를 stale({id: 지금 버전})에 싣는다."""

    def __init__(self, image_id: int, rev: int, stale: dict[int, int] | None = None):
        stale = stale or {image_id: rev}
        super().__init__(f"이미지 {image_id} 의 편집 버전이 바뀌었습니다(지금 {rev})"
                         + (f" 외 {len(stale) - 1}장" if len(stale) > 1 else ""))
        self.image_id = image_id
        self.rev = rev
        self.stale = stale


class HoldChanged(EditConflict):
    """승인하려던 이미지의 작업 배치가 '모아서 한꺼번에'(hold) 다 — 검수 끝(reviewed)을 거쳐야 한다. 화면이 배치를 읽은 뒤 다른 탭이 그
    설정을 켰다(배치 설정은 이미지의 편집 버전을 올리지 않는다 — 2026-12-18 2차 리뷰 P2-02). 아무것도 쓰지 않았다."""


def schema_version(db_path: Path) -> int:
    """DB 의 스키마 버전(`PRAGMA user_version`) — 읽기 전용으로 본다. 파일이 없거나 비었으면 0."""
    db_path = Path(db_path)
    try:
        if not db_path.is_file() or db_path.stat().st_size == 0:
            return 0
    except OSError:
        return 0

    def read(con: sqlite3.Connection) -> int:
        try:
            return int(con.execute("PRAGMA user_version").fetchone()[0])
        finally:
            con.close()

    try:
        return read(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0))
    except sqlite3.OperationalError:
        return read(sqlite3.connect(db_path, timeout=30.0))


def needs_work_batch_migration(db_path: Path) -> bool:
    """이미지가 든 DB 인데 작업 배치 열(images.work_batch)이 아직 없는가 — 읽기 전용으로만 본다(아무것도 만들지 않는다).
    DB 파일이 없거나 비었거나 images 표가 없으면(새 DB) False."""
    db_path = Path(db_path)
    try:
        if not db_path.is_file() or db_path.stat().st_size == 0:
            return False
    except OSError:
        return False

    def look(con: sqlite3.Connection) -> bool:
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(images)")}
            if not cols or "work_batch" in cols:
                return False
            return con.execute("SELECT 1 FROM images LIMIT 1").fetchone() is not None
        finally:
            con.close()

    try:
        return look(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0))
    except sqlite3.OperationalError:
        # 읽기 전용으로 못 여는 자리(WAL 색인을 만들 수 없는 폴더 등) — 보통 연결로 읽기만 한다
        return look(sqlite3.connect(db_path, timeout=30.0))


def needs_rev_migration(db_path: Path) -> bool:
    """이미지가 든 DB 인데 편집 버전 열(images.rev — 스키마 3)이 아직 없는가 — 읽기 전용으로만 본다. 새 DB 는 False."""
    return _lacks_column(db_path, "rev")


def needs_rel_migration(db_path: Path) -> bool:
    """이미지가 든 DB 인데 상대경로 열(images.rel — 스키마 2)이 아직 없는가 — 읽기 전용으로만 본다. 새 DB 는 False."""
    return _lacks_column(db_path, "rel")


def needs_integrity_migration(db_path: Path) -> bool:
    """이미지가 든 DB 인데 무결성 트리거(스키마 4 — `integrity.TRIGGER_NAMES`)가 아직 없는가 — 읽기 전용으로만 본다. 새 DB 는 False."""
    db_path = Path(db_path)
    try:
        if not db_path.is_file() or db_path.stat().st_size == 0:
            return False
    except OSError:
        return False

    def look(con: sqlite3.Connection) -> bool:
        try:
            have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
            if set(integrity.TRIGGER_NAMES) <= have:
                return False
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            return "images" in tables and con.execute("SELECT 1 FROM images LIMIT 1").fetchone() is not None
        finally:
            con.close()

    try:
        return look(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0))
    except sqlite3.OperationalError:
        return look(sqlite3.connect(db_path, timeout=30.0))


def preview_problem(db_path: Path) -> str | None:
    """보기만 하는 도구(`--apply` 없이 돈 것)가 `Store` 로 열기 **전에** 부른다 — 여는 것만으로 DB 를 만들거나 스키마를 올릴 일이면 그 까닭
    (글), 아니면 None (2026-12-09 Gemini 묶음 15 P2-10). `Store` 는 없는 DB 를 빈 DB 로 만들고 옛 스키마를 사본을 뜬 뒤 올린다 — 보기만이
    그러면 설정의 `data.db` 를 잘못 적었을 때 빈 DB 가 생기고(다음에 켠 서버가 빈 프로젝트를 띄운다), 옛 DB 사본에서 보기만 해도 사본이
    바뀐다. 더 새 프로그램이 만든 DB·손상은 `Store` 와 같은 예외(`integrity.RefusedDB`)를 낸다(같은 순서 — 도구는 이미 그것을 잡는다).
    폴더를 옮긴 DB 의 경로 다시 찾기(`_relocate`·`_refresh_rel`)는 보지 않는다 — 그 쓰기는 서버가 켤 때도 하는 같은 값이다."""
    db_path = Path(db_path)
    try:
        empty = not db_path.is_file() or db_path.stat().st_size == 0
    except OSError:
        empty = True
    if empty:
        return f"DB 가 없습니다 — 보기만 할 때는 새로 만들지 않습니다(설정의 data.db 를 볼 것): {db_path}"
    found = schema_version(db_path)
    if found > SCHEMA_VERSION:
        raise integrity.NewerSchema(found, SCHEMA_VERSION, db_path, "open")
    refuse_damaged_db(db_path)
    if (needs_work_batch_migration(db_path) or needs_rel_migration(db_path) or needs_rev_migration(db_path)
            or needs_integrity_migration(db_path)):
        return ("이 DB 는 옛 스키마라 열면 사본을 뜬 뒤 올립니다 — 보기만 할 때는 열지 않습니다. 검수 서버를 한 번 켜서(사본을 뜨고 "
                f"올린다) 올린 뒤 다시 보세요: {db_path}")
    return None


def refuse_damaged_db(db_path: Path) -> None:
    """DB 파일에 D1·D3·D5 손상(`integrity.check`)이 있으면 `integrity.DamagedDB` — 읽기만 한다. 파일이 없거나 비었으면 지나간다."""
    db_path = Path(db_path)
    try:
        if not db_path.is_file() or db_path.stat().st_size == 0:
            return
    except OSError:
        return

    def look(con: sqlite3.Connection) -> None:
        try:
            integrity.refuse_damaged(con, db_path)
        finally:
            con.close()

    try:
        con = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    except sqlite3.OperationalError:
        con = sqlite3.connect(db_path, timeout=30.0)
    look(con)


def _lacks_column(db_path: Path, column: str) -> bool:
    """이미지가 든 DB 의 images 표에 column 이 없는가(읽기 전용). DB 파일이 없거나 비었거나 images 가 없으면 False."""
    db_path = Path(db_path)
    try:
        if not db_path.is_file() or db_path.stat().st_size == 0:
            return False
    except OSError:
        return False

    def look(con: sqlite3.Connection) -> bool:
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(images)")}
            if not cols or column in cols:
                return False
            return con.execute("SELECT 1 FROM images LIMIT 1").fetchone() is not None
        finally:
            con.close()

    try:
        return look(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0))
    except sqlite3.OperationalError:
        return look(sqlite3.connect(db_path, timeout=30.0))


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # 이미지 경로의 기준 — DB 폴더 (포터블 앱 6단계 — 아래 '이미지 경로'). 이미지 경로는 resolve() 로 적으니 같게 푼다.
        self.base = self.db_path.resolve().parent
        self._base_prefix = os.path.normcase(str(self.base))
        if not self._base_prefix.endswith(os.sep):
            self._base_prefix += os.sep
        self.migrated: str | None = None       # 열 때 더한 것(사람이 읽을 글) — migrated_from 과 짝
        # 클래스 칸의 '가려진 박스' 판정 캐시 {이미지 id: ((rev, updated_at, 박스 줄 수, 영역 줄 수), {클래스: 수})} — class_box_counts
        # (줄 수는 12-04 독립 검증 V5[3] — `_hidden_counts`)
        self._hidden_cache: dict[int, tuple[tuple, dict[int, int]]] = {}
        self._hidden_lock = threading.Lock()
        self.relocated: dict | None = None     # 열 때 다시 찾은 이미지 경로 — _relocate
        # 작업 배치 (사용자 결정 — '서버를 새 코드로 켤 때 자동으로, 직전에 사본'). 표 work_batches 와 열
        # images.work_batch 를 더하기 **전에** DB 를 통째로 떠 둔다(`<DB 폴더>/backups/<이름>_before_workbatch_<시각>.db` —
        # 하루 사본의 이름 꼴이 아니라 keep 정리에 지워지지 않는다). 사본을 못 뜨면 DB 를 바꾸지 않고 멈춘다.
        # 이미지가 없는 DB(새 DB·테스트)는 뜨지 않는다. 그 사본의 경로를 migrated_from 에 남긴다(서버가 알린다).
        self.migrated_from: Path | None = None
        found = schema_version(self.db_path)
        if found > SCHEMA_VERSION:          # 아무것도 쓰기 전에 — 더 새 프로그램이 만든 DB 다
            # integrity.NewerSchema 는 RuntimeError 다 — 도구는 integrity.RefusedDB 로 잡아 traceback 없이 멈춘다
            raise integrity.NewerSchema(found, SCHEMA_VERSION, self.db_path, "open")
        # 앱 밖에서 쓴 꼴의 줄(D1·D3·D5 — integrity.py)이 있으면 아무것도 쓰기 전에 열지 않는다(사용자 결정 — 고치기는 labeler.py repair)
        refuse_damaged_db(self.db_path)
        # 상대경로 열(images.rel, 스키마 2 — 2026-11-28)도 같은 규칙: 이미지가 든 DB 에 더하기 전에 사본. 둘 다 없는 옛 DB 는 한 번만 뜬다.
        # 편집 버전 열(images.rev, 스키마 3 — 2026-11-29)도: 셋 중 무엇이든 없으면 한 번만 뜬다(이름은 가장 옛 것을 따른다).
        need_wb = needs_work_batch_migration(self.db_path)
        need_rel = need_wb or needs_rel_migration(self.db_path)
        need_rev = need_rel or needs_rev_migration(self.db_path)
        need_int = need_rev or needs_integrity_migration(self.db_path)       # 무결성 트리거(스키마 4)
        if need_int:
            what, tag = (("작업 배치(표 work_batches · 열 images.work_batch)와 상대경로 열(images.rel)·편집 버전 열(images.rev)",
                          "workbatch") if need_wb
                         else ("이미지 상대경로 열(images.rel)·편집 버전 열(images.rev)", "relpath") if need_rel
                         else ("편집 버전 열(images.rev)", "rev") if need_rev
                         else ("무결성 트리거", "integrity"))
            dst = self._before_copy(tag)
            try:
                self.migrated_from = copy_db(self.db_path, dst)
            except Exception as exc:
                raise RuntimeError(
                    f"{what}을 더하기 전에 DB 사본을 뜨지 못해 DB 를 바꾸지 않았습니다 ({dst}): "
                    f"{type(exc).__name__}: {exc}") from exc
            self.migrated = what
        with self.connect() as con:
            con.executescript(_SCHEMA)
            # 이미 있는 DB 에는 CREATE TABLE IF NOT EXISTS 가 열을 더해 주지 않는다.
            # ALTER TABLE ADD COLUMN 은 기존 행을 다시 쓰지 않아 안전하다.
            cols = {r["name"] for r in con.execute("PRAGMA table_info(images)")}
            for col in ("split", "grp", "dhash", "camera", "captured_at", "domain"):
                if col not in cols:
                    con.execute(f"ALTER TABLE images ADD COLUMN {col} TEXT")
            # 작업 배치. 옛 코드는 이 열과 work_batches 표를 모르고 지나간다(넣는 이미지는 배치 없음).
            # 참조가 붙은 열은 기본값이 NULL 일 때만 더할 수 있다 — 그래서 NULL = 배치 없음이다.
            if "work_batch" not in cols:
                con.execute("ALTER TABLE images ADD COLUMN work_batch INTEGER"
                            " REFERENCES work_batches(id) ON DELETE SET NULL")
            # 열이 생긴 뒤에야 만들 수 있어 _SCHEMA 밖에 둔다 (옛 DB 는 executescript 때 아직 열이 없다)
            con.execute("CREATE INDEX IF NOT EXISTS idx_images_work ON images(work_batch)")
            # 가릴 영역의 전후. NULL = 그 저장에서 영역은 그대로였다.
            hcols = {r["name"] for r in con.execute("PRAGMA table_info(box_history)")}
            for col in ("masks_before", "masks_after"):
                if col not in hcols:
                    con.execute(f"ALTER TABLE box_history ADD COLUMN {col} TEXT")
            # 가릴 영역의 다각형 꼭짓점 (사용자 결정 — 열 때 더한다). NULL = 사각형. 옛 코드는 이 열을 모르고
            # x1~y2(바깥 사각형)만 읽는다 — 옛 코드로 그 장의 영역을 다시 저장하면 다각형이 바깥 사각형으로 바뀐다.
            if "poly" not in {r["name"] for r in con.execute("PRAGMA table_info(masks)")}:
                con.execute("ALTER TABLE masks ADD COLUMN poly TEXT")
            # 이미지 경로의 DB 폴더 기준 상대경로 (스키마 2 — 아래 '이미지 경로'). 옛 코드는 이 열을 모르고 지나간다.
            if "rel" not in cols:
                con.execute("ALTER TABLE images ADD COLUMN rel TEXT")
            # 편집 버전 (스키마 3 — 위 SCHEMA_VERSION·_REV_TRIGGERS). 기존 행은 0 에서 시작한다(값의 크기는 뜻이 없다).
            # 옛 코드는 이 열을 모르지만 트리거는 DB 에 있어 옛 코드의 저장도 버전을 올린다.
            if "rev" not in cols:
                con.execute("ALTER TABLE images ADD COLUMN rev INTEGER NOT NULL DEFAULT 0")
            con.executescript(_REV_TRIGGERS)
            integrity.install(con)                          # 스키마 4 — 열이 다 생긴 뒤에(트리거가 열을 가리킨다). 정의가 바뀐 것은 바꿔 단다
        # 폴더를 옮긴 DB 면 이미지 경로를 다시 찾는다(바꿀 것이 있으면 그 전에 사본) → rel 을 지금 경로에 맞춘다 → 번호.
        self._relocate()
        with _write_lock, self.connect() as con:
            self._refresh_rel(con)
            # 스키마 버전 (위 SCHEMA_VERSION). 열 맞추기·트리거와 rel 채우기가 끝난 지금의 꼴이 4 다.
            if int(con.execute("PRAGMA user_version").fetchone()[0]) < SCHEMA_VERSION:
                con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ------------------------------------------------------------------ 이미지 경로 (포터블 앱 6단계)
    # `images.path` 는 절대경로 그대로다 — 패키지·도구 백여 곳이 그것을 읽고, 이 PC 에서는 값이 바뀌지 않는다. 그 옆의 `rel` 은
    # DB 폴더(`self.base`) 기준 상대경로('/' 로 잇는다, DB 폴더 밖이면 NULL)로, path 를 쓰는 길(넣기·정리·카메라 키 바꾸기·
    # 몇 장 옮기기·파일 바꾸기)이 함께 적고, 열 때마다 `_refresh_rel` 이 다시 맞춘다(옛 코드가 path 만 바꾼 행을 고친다).
    # DB 폴더째 다른 자리·다른 PC·다른 OS 로 옮기면 열 때 `_relocate` 가 **path 의 파일이 없고 `DB 폴더/rel` 에 파일이 있는
    # 행만** path 를 그 자리로 바꾼다(바꾸기 전에 사본) — 파일이 있는 행은 건드리지 않으니 '파일 없음' 이 늘지 않는다(prune 이
    # 그것으로 행을 지운다). 그래서 DB 사본만 다른 폴더에 둔 시험 서버는 원래 이미지를 그대로 가리킨다. 그 전에는 README '새 PC
    # 에서 시작하기' 5단계의 손 SQL 로 바꿨다(rel 이 없는 행 — 옛 코드가 넣고 새 코드가 한 번도 열지 않은 DB — 은 여전히 그 길).

    def rel_path(self, path) -> str | None:
        """이미지 경로의 DB 폴더 기준 상대경로('/' 로 이음) — DB 폴더 밖이거나 다른 OS 꼴의 경로면 None."""
        s = str(path)
        norm = os.path.normcase(s)
        if not norm.startswith(self._base_prefix):
            return None
        if len(norm) == len(s):
            tail = s[len(self._base_prefix):]
        else:                                   # 대소문자를 바꾸면 길이가 달라지는 글자 — 드물다
            try:
                tail = str(Path(s).relative_to(self.base))
            except ValueError:
                return None
        if os.altsep:
            tail = tail.replace(os.altsep, os.sep)
        parts = [p for p in tail.split(os.sep) if p]
        if not parts or any(p in (".", "..") for p in parts):
            return None
        return "/".join(parts)

    def _refresh_rel(self, con: sqlite3.Connection) -> int:
        """DB 폴더 아래 경로인데 rel 이 다른 행의 rel 을 고친다(고친 수). DB 폴더 밖의 행은 건드리지 않는다 — 옮긴 DB 에서
        못 찾은 행의 rel 은 다음에 찾을 단서이고, 시험용 DB 사본(이미지는 원래 자리)에서는 그대로 둬도 쓰이지 않는다."""
        fix = []
        for r in con.execute("SELECT id, path, rel FROM images"):
            rel = self.rel_path(r["path"])
            if rel is not None and rel != r["rel"]:
                fix.append((rel, int(r["id"])))
        if fix:
            con.executemany("UPDATE images SET rel=? WHERE id=?", fix)
        return len(fix)

    def _relocate(self) -> None:
        """폴더를 옮긴 DB 의 이미지 경로를 다시 찾는다 — path 의 파일이 없고 `DB 폴더/rel` 에 파일이 있는 행만. 바꿀 행이
        있으면 먼저 사본(`backups/<이름>_before_relocate_<시각>.db`, 못 뜨면 아무것도 안 바꾸고 RuntimeError)을 뜨고, 한
        트랜잭션에서 그사이 path 가 그대로인 행만 바꾼다. 그 자리를 이미 다른 행이 쓰면(같은 사진을 두 번 등록한 DB) 건너뛴다.
        updated_at 은 그대로다(라벨이 아니라 자리만 바뀐다 — rename_camera_rows 와 같은 이유). 결과는 self.relocated."""
        with self.connect() as con:
            rows = con.execute("SELECT id, path, rel FROM images WHERE rel IS NOT NULL").fetchall()
        plan: list[tuple[int, str, str]] = []
        missing = bad = 0
        for r in rows:
            if os.path.exists(r["path"]):
                continue                        # 지금 경로에 파일이 있다 — 건드리지 않는다
            target = self._rel_target(r["rel"])
            if target is None:
                bad += 1                        # DB 폴더 밖을 가리키는 rel — 손상·조작된 DB
                continue
            if os.path.normcase(str(target)) == os.path.normcase(r["path"]):
                continue                        # 제자리다
            if not target.is_file():
                missing += 1                    # 적힌 자리에도 DB 폴더에도 없다
                continue
            plan.append((int(r["id"]), r["path"], str(target)))
        if not plan:
            if missing or bad:
                self.relocated = {"moved": 0, "missing": missing, "taken": 0, "bad": bad, "backup": None}
            return
        dst = self._before_copy("relocate")
        try:
            backup = copy_db(self.db_path, dst)
        except Exception as exc:
            raise RuntimeError(
                f"폴더를 옮긴 DB 의 이미지 경로 {len(plan)}개를 고치기 전에 DB 사본을 뜨지 못해 DB 를 바꾸지 않았습니다 ({dst}): "
                f"{type(exc).__name__}: {exc}") from exc
        moved = taken = 0
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            for i, src, new in plan:
                if con.execute("SELECT 1 FROM images WHERE path=? AND id<>?", (new, i)).fetchone():
                    taken += 1
                    continue
                moved += con.execute("UPDATE images SET path=?, rel=?, name=? WHERE id=? AND path=?",
                                     (new, self.rel_path(new), Path(new).name, i, src)).rowcount
        self.relocated = {"moved": moved, "missing": missing, "taken": taken, "bad": bad, "backup": backup}

    def _rel_target(self, rel: str) -> Path | None:
        """rel 이 가리키는 DB 폴더 안의 자리(링크를 푼 절대경로) — 그 자리가 DB 폴더 밖이면 None.
        rel 은 이 코드가 DB 폴더 아래 경로로만 적지만(rel_path) DB 는 다른 PC·사람에게서 올 수 있다: 손상·조작된 DB 의 rel 이
        `../밖` 이나 절대경로·드라이브(`C:`)면 전에는 path 를 DB 폴더 밖 파일로 고쳤다 — 그 뒤 `/api/images/{id}/file` 이 그 파일을
        내주고, 휴지통 비우기가 지울 수 있었다. 빈 조각·`.`·`..`·`\\`·`:`(드라이브·NTFS 스트림)가 든 조각을 받지 않고, 풀어 본
        자리(심볼릭 링크 포함)가 DB 폴더 아래인지(rel_path) 한 번 더 본다."""
        parts = rel.split("/")
        if any(p in ("", ".", "..") or "\\" in p or ":" in p or "\x00" in p for p in parts):
            return None
        # 그림 확장자만 — rel 이 `cameras.yaml`·`labeling.db`·`backups/…` 처럼 DB 폴더의 메타 파일을
        # 가리키면 그 자리로 path 를 고쳐 원본 보기·휴지통 비우기가 닿았다
        if Path(parts[-1]).suffix.lower() not in IMG_EXTS:
            return None
        try:
            resolved = self.base.joinpath(*parts).resolve()
        except (OSError, RuntimeError, ValueError):
            return None
        # 풀어 본 자리도 그림 확장자이고 DB 폴더의 메타 자리(백업·썸네일·캡처·올리기 임시)가 아니어야 한다 (적힌 이름만 보던 때는 `unlabeled/c01/evil.jpg -> ../../cameras.yaml` 링크와 `thumbs/1_256.jpg` 를 받았다)
        from .config import META_DIRS

        rel = self.rel_path(resolved)
        if rel is None or resolved.suffix.lower() not in IMG_EXTS:
            return None
        return None if rel.split("/")[0].lower() in META_DIRS else resolved    # 대소문자 무시 — macOS 디스크도 안 가린다

    def _before_copy(self, tag: str) -> Path:
        """바꾸기 직전 사본의 자리 — `backups/<이름>_before_<tag>_<시각>.db`, 같은 초에 이미 있으면 `_2`·`_3` 을 붙인다(덮지 않게 —
        옮긴 DB 를 두 번 연달아 열면 같은 이름이 됐다). 하루 사본의 이름 꼴이 아니라 keep 정리가 지우지 않는다."""
        head = self.db_path.parent / "backups" / f"{self.db_path.stem}_before_{tag}_{datetime.now():%Y%m%d_%H%M%S}"
        dst, k = head.with_name(head.name + ".db"), 1
        while dst.exists():
            k += 1
            dst = head.with_name(f"{head.name}_{k}.db")
        return dst

    def open_notes(self) -> list[str]:
        """열 때 한 일을 사람이 읽을 줄로 — 서버·명령이 찍는다(열을 더함·이미지 경로를 다시 찾음)."""
        out = []
        if self.migrated_from is not None:
            out.append(f"DB 에 {self.migrated or '새 열'}을 더했습니다. 더하기 직전의 DB 사본: {self.migrated_from}")
        r = self.relocated
        if r:
            if r["moved"]:
                out.append(f"DB 폴더를 옮긴 것으로 보고 이미지 경로 {r['moved']}개를 DB 폴더 기준으로 고쳤습니다"
                           f"(라벨·검수 상태는 그대로). 고치기 전의 DB 사본: {r['backup']}")
            if r["taken"]:
                out.append(f"[알림] 다시 찾은 자리를 이미 다른 행이 쓰는 이미지 {r['taken']}개는 고치지 않았습니다"
                           " — 같은 사진이 두 번 등록된 것일 수 있습니다(labeler.py check).")
            if r.get("bad"):
                out.append(f"[경고] 이미지 {r['bad']}개는 DB 에 적힌 상대경로(rel)가 DB 폴더 밖을 가리켜 다시 찾지 않았습니다 — "
                           "다른 곳에서 받은 DB 라면 손상되었거나 손댄 것일 수 있습니다.")
            if r["missing"]:
                out.append(f"[경고] 이미지 {r['missing']}개는 적힌 자리에도 DB 폴더({self.base})에도 파일이 없습니다 — "
                           "이미지 폴더를 DB 와 함께 옮겼는지 볼 것. 경로를 맞추기 전에는 정리·prune 을 쓰지 말 것"
                           "(파일 없는 행을 라벨째 지운다).")
        return out

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.db_path, timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    # ------------------------------------------------------------------ 클래스

    def get_classes(self) -> list[str]:
        with self.connect() as con:
            rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
        return [r["name"] for r in rows]

    def class_names_by_idx(self) -> dict[int, str]:
        """classes 표 그대로 {번호(idx): 이름} — 번호에 빈 자리가 있어도 번호로 견줄 때(`ingest.heal_config_classes`). 목록의 자리를
        번호로 쓰는 `get_classes` 는 빈 자리 뒤의 클래스를 한 칸씩 당겨 보인다."""
        with self.connect() as con:
            return {int(r["idx"]): str(r["name"]) for r in con.execute("SELECT idx, name FROM classes")}

    def class_numbering_problem(self) -> str | None:
        """클래스 번호(idx)가 0 부터 빈 자리 없이 이어지지 않으면 그것을 알리는 글(`_numbering_problem`), 이어지면 None — 서버의 클래스
        더하기·지우기, 클래스를 붙이는 시작 모델 바꾸기의 미리 보기(`projects.plan_change`), 서버를 켤 때의 맞추기
        (`ingest.heal_config_classes`), 시드 COCO 넣기(넣을 새 시드가 있을 때 — 목록을 쓰기 전에)가 먼저 본다(12-05). 폴더 스캔의 목록 쓰기는 `set_classes` 가 트랜잭션 안에서 막는다."""
        with self.connect() as con:
            rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
        return _numbering_problem(rows)

    def set_classes(self, names: list[str], *, drop_extra: bool = False, refuse_used: bool = False,
                    refuse_rename: bool = False, adopt: bool | Mapping[int, int] = True) -> None:
        """클래스 목록을 앞에서부터 교체한다. 인덱스는 목록 순서를 그대로 따른다.

        기본값은 **목록보다 뒤에 있는 클래스를 지우지 않는다.** 검수 UI 의 '클래스 추가'는
        DB 에만 쓰는데(`add_class`), 예전에는 scan 이 config.yaml 의 목록으로 통째로
        덮어써서 추가한 클래스가 조용히 사라졌다 — 박스는 남아 UI 에 'cls_8' 로 보였다
        (2026-09-20 실제로 겪음). 목록을 진짜로 줄이려면 `drop_extra=True`.
        쓸 목록에 같은 이름이 두 번 있거나 그대로 둘 뒤쪽 줄과 같은 이름이 있으면 아무것도 쓰지 않고 `ClassNameClash`(전에는
        sqlite3.IntegrityError).
        refuse_used 면(drop_extra 와 함께) 같은 쓰기 트랜잭션 안에서 새 목록 밖의 번호를 쓰는 박스를 세어, 있으면 아무것도 바꾸지
        않고 `ClassInUse` — 서버의 목록 바꾸기가 확인한 뒤 그새 저장된 박스를 목록 밖에 남기지 않게.
        adopt=False 면 같은 트랜잭션 안에서 이 쓰기가 새로 만들 번호(지금 목록 길이 이상 names 길이 미만)를 이미 쓰는 박스를 세어, 있으면
        아무것도 바꾸지 않고 `ClassAdopts` — 서버의 목록 바꾸기가 그 박스(목록 밖 번호)를 묻지 않고 새 클래스에 넘기지 않게. adopt 가 {번호: 개수}(409 에서 사람이 확인한 수)면 같은 트랜잭션 안에서 센 것이 꼭 같을 때만
        쓰고(그 번호를 쓰는 박스가 이제 없으면 그대로 쓴다 — 넘길 박스가 없다), 다르면 지금 센 수로 `ClassAdopts`(`_adopt_check` — 전에는 확인한 뒤 그새 생긴 박스까지 넘겼다). 기본(True)은 전과 같다 — 폴더
        스캔(`ingest.discover_classes`)·서버를 켤 때의 맞추기
        (`append_config_classes`)·시드 COCO 잇기는 잃은 이름을 설정·classes.txt 에서 되살려 그 번호의 박스를 되찾는 길이라(루트 CLAUDE.md
        함정 12) 이 확인을 거치지 않는다.
        refuse_rename 면 같은 트랜잭션 안에서 바꿀 번호(목록 길이 안)에 이미 다른 이름이 있는지 보고, 있으면 아무것도 바꾸지 않고
        `ClassesChanged` — 뒤에 붙이기만 하는 쓰기(시작 모델 바꾸기·설정의 클래스 맞추기)가 읽은 뒤 다른 프로세스가 더한 클래스를
        덮지 않게(2026-12-04 세 번째 리뷰 검증). 목록보다 뒤의 클래스는 그대로라 보지 않는다. 번호(idx)에 빈 자리가 있으면 그 전에
        `ClassNumbering` — 빈 자리면 위의 확인이 늘 걸려 '그사이 다른 프로그램이 더했다' 로 잘못 말했다.
        뒤에 붙이기만 하는 쓰기(drop_extra 가 아닌 때)는 같은 트랜잭션 안에서 지금 목록(번호 순 이름)이 names 와 같으면 아무것도 쓰지
        않는다 — 번호에 빈 자리가 있는 DB(앱 밖 SQL·예전의 더하기·지우기 경합)에서는 같은 행을 다시 넣다 UNIQUE 로 실패해, 시작 모델
        바꾸기가 늘 DB 를 쓰게 된 뒤로 클래스를 더하지 않는 바꾸기까지 늘 500 이었다(2026-12-04 8c34aa0 검증 A2).
        **번호에 빈 자리가 있으면 어느 쓰기든 줄을 바꿀 때는 `ClassNumbering`** — 앞에서부터 교체하면 빈 자리에 이름이 들어가 그 뒤
        클래스의 번호가 옮겨 가고(박스는 옛 번호 그대로라 다른 클래스가 된다), drop_extra 는 번호를 통째로 다시 매긴다(폴더 스캔·시드 COCO 넣기의 목록 쓰기가 빈 자리를 메워 'vest' 박스가 'helmet' 이 됐다). 바꿀 줄이
        없으면(목록 길이 안의 번호마다 같은 이름 — 빈 자리가 목록 뒤에 있다) 아무것도 쓰지 않고 돌아간다. refuse_rename 은 전처럼
        같은 목록이 아니면 늘 `ClassNumbering` 이다.
        """
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 확인과 쓰기 사이에 다른 연결이 끼지 않게
            rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
            held = {int(r["idx"]): str(r["name"]) for r in rows}
            if not drop_extra and [str(r["name"]) for r in rows] == [str(n) for n in names]:
                return                          # 같은 목록 — 쓸 것이 없다(빈 트랜잭션은 connect 가 닫는다)
            problem = _numbering_problem(rows)
            if problem:
                if drop_extra or refuse_rename or any(held.get(i) != str(n) for i, n in enumerate(names)):
                    raise ClassNumbering(problem)
                return                          # 바꿀 줄이 없다 — 빈 자리는 목록 뒤에 있고 그대로 둔다
            # UNIQUE(name) 에 걸릴 쓰기 — 5935117 독립 검증 seed-3. drop_extra 는 목록보다 뒤의 줄을 지우니 그 줄은 견주지 않는다 —
            # 목록 안 번호의 지금 이름은 넘겨, 이 쓰기가 만들지 않는 겹침(예전 판이 남긴 'car'·'Car' 를 같은 자리에 그대로 옮겨 적는
            # tools/build_subset_dataset.py 의 사본)을 막지 않는다(전에는 {} 를 넘겨 그런
            # DB 의 사본에서 ClassNameClash 로 멈췄다. 새로 만드는 겹침은 그대로 막는다)
            clash = _name_clash(names, {i: n for i, n in held.items() if i < len(names)} if drop_extra else held)
            if clash:
                raise ClassNameClash(clash)
            if refuse_rename:
                renamed = [i for i, n in enumerate(names) if i in held and held[i] != str(n)]
                if renamed:
                    raise ClassesChanged(renamed)
            if drop_extra and refuse_used:
                n = int(con.execute("SELECT COUNT(*) FROM boxes WHERE cls >= ?", (len(names),)).fetchone()[0])
                if n:
                    raise ClassInUse(len(names), n)
            _adopt_check(con, len(rows), len(names), adopt)     # 새 번호를 이미 쓰는 박스(store-6, 확인한 수는 ce-2)
            if drop_extra:
                con.execute("DELETE FROM classes")
            else:
                con.execute("DELETE FROM classes WHERE idx < ?", (len(names),))
            con.executemany(
                "INSERT INTO classes(idx, name) VALUES (?, ?)",
                list(enumerate(names)),
            )

    def add_class(self, name: str, *, adopt: bool | Mapping[int, int] = True) -> int:
        """새 클래스를 맨 뒤에 추가하고 인덱스를 돌려준다. 이미 있으면 기존 인덱스.
        adopt=False 면 같은 쓰기 트랜잭션 안에서 새 번호를 이미 쓰는 박스(목록 밖 번호 — 앱 밖에서 쓴 줄·이름을 잃은 클래스)를 세어, 있으면
        아무것도 더하지 않고 `ClassAdopts` — 서버의 클래스 더하기가 그 박스를 묻지 않고 새 클래스에 넘기지 않게. {번호: 개수}(사람이 확인한 수)면 센 것이 꼭 같을 때만 더한다(그 박스가 이제 없으면 그대로 더한다 — 넘길 박스가
        없다. `_adopt_check`). 기본(True)은 전과 같다(이 확인을 거치지 않는 까닭은 `set_classes` 의 adopt).
        이미 있는 이름과 대소문자·앞뒤 빈칸만 다르면(`classmap.norm` — 'cone' 을 더하는데 'Cone' 이 있다) 아무것도 더하지 않고
        `ClassNameClash` — 그렇게만 다른 두 이름이 함께 들면 모델 예측·시드가 그 이름의 박스를 뒤의 번호로 보낸다(set_classes 의
        `_name_clash` 와 같은 견주기. 2026-12-05 0937f1a 독립 재검증 cc-2 를 고친 뒤 — 전에는 글자 그대로 찾아, 서버의 확인
        (`class_name_block`)을 거치지 않는 `tools/import_proposals.py` 가 화면에서 더한 'Cone' 옆에 'cone' 을 더할 수 있었다)."""
        from .classmap import norm

        name = name.strip()
        if not name:
            raise ValueError("클래스 이름이 비어 있습니다.")
        with _write_lock, self.connect() as con:
            # 읽기와 더하기를 한 쓰기 트랜잭션으로 — 사이에 다른 프로세스의 맨 끝 클래스 지우기가 끼면 MAX(idx)+1 이 빈 번호를
            # 건너뛴 자리가 되어 번호에 구멍이 났다(2026-12-04 B1 검증 — 그 뒤 시작 모델 바꾸기가 늘 '그사이 바뀌었습니다' 로 막혔다)
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT idx FROM classes WHERE name=?", (name,)).fetchone()
            if row:
                return int(row["idx"])
            other = next((r for r in con.execute("SELECT idx, name FROM classes ORDER BY idx")
                          if norm(str(r["name"])) == norm(name)), None)
            if other is not None:
                raise ClassNameClash(f"더하려는 클래스 '{name}' 이 DB 에는 번호 {int(other['idx'])} 의 '{other['name']}' 로 있습니다 — "
                                     "대소문자·앞뒤 빈칸만 달라도 같은 이름으로 읽힙니다(모델 예측·시드는 이름을 그렇게 견주어 잇는다). "
                                     "클래스 이름은 하나씩이어야 합니다 — 그 클래스를 그대로 쓰세요")
            # 번호에 빈 자리가 있으면 더하지 않는다 — MAX(idx)+1 은 빈 자리 뒤에 붙어 목록의 자리와 번호가 더 어긋난다. 서버는 더하기 전에
            # 따로 보지만(class_numbering_problem) 그 뒤 다른 프로세스가 지운 것·서버를 거치지 않는 도구(import_proposals)까지 이
            # 트랜잭션 안에서 막는다(2026-12-09 Gemini 묶음 15 P2-6). 이미 있는 이름은 위에서 그 번호를 돌려준다(아무것도 안 쓴다)
            problem = _numbering_problem(con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall())
            if problem:
                raise ClassNumbering(problem)
            nxt = con.execute(
                "SELECT COALESCE(MAX(idx)+1, 0) AS n FROM classes"
            ).fetchone()["n"]
            _adopt_check(con, int(nxt), int(nxt) + 1, adopt)
            con.execute("INSERT INTO classes(idx, name) VALUES (?, ?)", (int(nxt), name))
            return int(nxt)

    # ------------------------------------------------------------------ 이미지

    def get_image(self, image_id: int) -> dict | None:
        with self.connect() as con:
            row = con.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
        return dict(row) if row else None

    def image_detail(self, image_id: int, *, next_status: str = "pending") -> dict | None:
        """검수 화면이 한 장을 열 때 읽는 것을 **한 시점에서**: 이미지 줄(`row`)·박스·가릴 영역·태그 번호·이력 수·다음 장(`next_id`).
        없는 이미지면 None. BEGIN 으로 읽기 트랜잭션을 연다(WAL — 2026-12-20 4차 전체 리뷰 P3-01: 전에는 따로 읽어, 줄을 읽은 뒤 다른
        연결이 박스를 바꾸면 새 박스에 옛 편집 버전 rev 가 붙어 나가 다음 저장이 괜히 '충돌' 이 됐다)."""
        with self.connect() as con:
            con.execute("BEGIN")
            row = con.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None:
                return None
            boxes = [Box(**dict(r)) for r in con.execute(
                "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id", (image_id,))]
            return {
                "row": dict(row), "boxes": boxes, "masks": _read_masks(con, image_id),
                "tags": [int(r[0]) for r in con.execute(
                    "SELECT tag_id FROM image_tags WHERE image_id=? ORDER BY tag_id", (image_id,))],
                "n_history": int(con.execute("SELECT COUNT(*) FROM box_history WHERE image_id=?", (image_id,)).fetchone()[0]),
                "next_id": _next_image_id(con, image_id, next_status),
            }

    def image_sizes(self, image_ids: list[int]) -> dict[int, dict]:
        """{id: {id, path, width, height}} — 여러 장을 한 연결로 읽는다(없는 id 는 빠진다). 크기는 DB 의 원시 크기다."""
        ids = list(dict.fromkeys(image_ids))
        out: dict[int, dict] = {}
        with self.connect() as con:
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                for r in con.execute("SELECT id, path, width, height FROM images"
                                     f" WHERE id IN ({','.join('?' * len(part))})", part):
                    out[int(r["id"])] = dict(r)
        return out

    def delete_images(self, image_ids: list[int]) -> int:
        """이미지와 그 박스를 DB에서 지운다. (boxes·변경 이력은 ON DELETE CASCADE)

        이력이 가리키던 목록(hist_lists, 2026-11-11)은 FOREIGN KEY 가 없어 따라 지워지지 않는다 — 같은 트랜잭션에서
        아무 이력 줄도 가리키지 않게 된 목록을 지운다(다른 이미지와 같은 목록이면 남는다).
        """
        if not image_ids:
            return 0
        with _write_lock, self.connect() as con:
            con.executemany("DELETE FROM images WHERE id=?", [(i,) for i in image_ids])
            _hist_gc(con)
        return len(image_ids)

    # 파일을 지우거나 옮기는 작업(휴지통 비우기·정리)은 시작할 때 목록을 한 번 읽고 한참 돈다 — 그사이 사람이 그 이미지를
    # 휴지통에서 되살리거나 승인을 풀 수 있다. 아래 둘은 **쓰기 잠금 안에서** 그 행이 아직 그 상태·그 경로인지 보고, 맞을 때만
    # 파일 일(부르는 쪽이 준 함수)과 DB 일을 함께 한다. 파일 일이 도는 동안 다른 쓰기(상태
    # 바꾸기 포함)는 기다린다 — 한 장의 지우기·옮기기만큼이다.

    def purge_row(self, image_id: int, path: str, unlink: Callable[[], None], *, rev: int | None = None) -> bool:
        """휴지통의 한 장을 지운다 — 그 행이 지금도 휴지통이고 경로가 `path` 일 때만 `unlink()` 를 부르고 행을 지운다(True).
        그새 되살렸거나 경로가 바뀌었으면 아무것도 하지 않는다(False). `rev` 를 주면 편집 버전도 그때와 같아야 한다 — 확인창을
        본 뒤 꺼냈다가 다시 버린 장은 사람이 본 그 장이 아니다. `unlink` 가 예외를 내면 행은 그대로 남는다(다시 시도).
        이력이 가리키던 목록은 지우지 않는다 — 다 끝난 뒤 `gc_history` 를 한 번 부를 것."""
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT status, path, rev FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None or row["status"] != "trashed" or row["path"] != path:
                return False
            if rev is not None and row["rev"] != rev:
                return False
            unlink()
            con.execute("DELETE FROM images WHERE id=?", (image_id,))
        return True

    def trashed_revs(self) -> dict[int, int]:
        """휴지통의 {id: 편집 버전} — 휴지통 비우기 확인창이 '이 장들을 지운다' 고 붙잡는 목록(`purge_trashed(only=)`)."""
        with self.connect() as con:
            return {int(r[0]): int(r[1]) for r in con.execute("SELECT id, rev FROM images WHERE status='trashed'")}

    def gc_history(self) -> int:
        """아무 이력 줄도 가리키지 않는 목록을 지운다(`purge_row` 로 여러 장을 지운 뒤 한 번). 지운 수."""
        with _write_lock, self.connect() as con:
            return _hist_gc(con)

    def move_row(self, image_id: int, src: str, dst: Path, statuses: tuple[str, ...],
                 move: Callable[[], None]) -> list[Box] | None:
        """한 장의 파일을 옮기고 경로를 고친다 — 그 행이 지금도 `statuses` 중 하나이고 경로가 `src` 일 때만 `move()` 를 부르고
        path·name 을 `dst` 로 바꾼다. 돌려주는 것은 **그 시점의** 박스(라벨 파일에 쓸 것), 그새 상태·경로가 바뀌었으면 None
        (아무것도 안 한다). `move` 나 DB 쓰기가 예외를 내면 DB 는 그대로다 — 파일을 이미 옮겼으면 되돌리는 것은 부르는 쪽 몫."""
        p = str(Path(dst).resolve())
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT status, path FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None or row["status"] not in statuses or row["path"] != src:
                return None
            boxes = [Box(**dict(r)) for r in con.execute(
                "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id", (image_id,))]
            move()
            con.execute("UPDATE images SET path=?, rel=?, name=?, updated_at=? WHERE id=?",
                        (p, self.rel_path(p), Path(p).name, _now(), image_id))
        return boxes

    def delete_missing(self, rows: list[tuple[int, str]], *, gone: Callable[[str], bool] | None = None) -> int:
        """파일이 없어진 행을 지운다(prune) — (id, 그때 본 경로)마다 **경로가 그대로인 행만**. 그새 다른 곳으로 옮겨진 행
        (경로가 바뀐 행)은 남긴다. gone 을 주면 그 행을 지우기 바로 앞에 쓰기 잠금 안에서 다시 물어 거짓(파일이 돌아왔다)이면 남긴다
        (2026-12-18 — 전에는 목록을 훑은 뒤 돌아온 파일의 행도 라벨째 지웠다). 지운 수."""
        if not rows:
            return 0
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            n = sum(con.execute("DELETE FROM images WHERE id=? AND path=?", (i, path)).rowcount
                    for i, path in rows if gone is None or gone(path))
            _hist_gc(con)
        return n

    def update_path(self, image_id: int, new_path: Path) -> None:
        """이미지 파일을 옮긴 뒤 DB의 경로를 갱신한다. 라벨과 검수 이력은 그대로 따라간다."""
        p = str(Path(new_path).resolve())
        with _write_lock, self.connect() as con:
            con.execute(
                "UPDATE images SET path=?, rel=?, name=?, updated_at=? WHERE id=?",
                (p, self.rel_path(p), Path(p).name, _now(), image_id),
            )

    def update_size(self, image_id: int, width: int, height: int) -> None:
        """이미지를 편집해 픽셀 크기가 달라졌을 때 DB를 맞춘다.

        박스는 정규화 좌표라 값 자체는 그대로 두면 된다. 다만 검수 UI 가 화면 좌표를
        계산할 때 여기 적힌 width/height 를 쓰므로(app.js boxRect), 어긋나면 박스가
        엉뚱한 자리에 그려진다.
        """
        with _write_lock, self.connect() as con:
            con.execute(
                "UPDATE images SET width=?, height=?, updated_at=? WHERE id=?",
                (int(width), int(height), _now(), image_id),
            )

    def set_status(self, image_id: int, status: str, *, expect_rev: int | None = None, hold_check: bool = False) -> int:
        """상태를 바꾸고 바꾼 뒤의 편집 버전을 돌려준다(없는 id 면 0). expect_rev 를 주면 지금 버전과 다를 때 아무것도 안 쓰고
        `EditConflict` — 화면이 본 뒤에 다른 탭·작업이 바꾼 이미지를 보지 않고 승인하지 않게. hold_check 면(검수 서버의 `/status`) 승인
        요청인데 그 이미지의 작업 배치가 '모아서 한꺼번에' 이고 아직 검수 끝·승인이 아니면 아무것도 안 쓰고 `HoldChanged` — 같은
        트랜잭션에서 배치 설정을 읽는다(2026-12-18 2차 리뷰 P2-02 — 전에는 승인으로 갈지 검수 끝으로 갈지를 화면만 정해, 배치 설정을 다른
        탭이 켠 뒤의 옛 화면이 곧바로 승인했다)."""
        if status not in STATUSES:
            raise ValueError(f"알 수 없는 상태: {status}")
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            cur = con.execute(
                "SELECT i.rev, i.status, COALESCE(w.hold, 0) AS hold FROM images i "
                "LEFT JOIN work_batches w ON w.id = i.work_batch WHERE i.id=?", (image_id,)).fetchone()
            if cur is None:                      # 그새 지워졌다 — 전에는 '200, rev 0' 으로 성공한 척했다
                raise LookupError(f"이미지 {image_id} 가 없습니다")
            if expect_rev is not None and int(cur["rev"]) != int(expect_rev):
                raise EditConflict(image_id, int(cur["rev"]))
            if hold_check and status == "approved" and cur["hold"] and cur["status"] not in ("reviewed", "approved"):
                raise HoldChanged(image_id, int(cur["rev"]))
            con.execute(
                "UPDATE images SET status=?, updated_at=? WHERE id=?",
                (status, _now(), image_id),
            )
            row = con.execute("SELECT rev FROM images WHERE id=?", (image_id,)).fetchone()
        return int(row["rev"])

    def unlabel_pending(self, ids: list[int], *, batch: str,
                        expect_revs: dict[int, int] | None = None) -> dict:
        """검수 대기 이미지의 박스를 모두 지우고 미라벨로 돌린다(2026-12-07 사용자 요청 — 라벨링 한 장·이미지 보기 여러 장).
        가릴 영역·태그·분할·카메라·도메인·model_version 은 그대로다(사용자 결정 '가릴 영역은 남김' — 영역은 라벨이 아니라 덮을 자리라
        다시 자동 라벨링한 뒤에도 쓴다). uncertainty 는 새로 들어온 미라벨과 같은 0.

        **검수 대기(pending)만** 바꾸고 다른 상태는 건드리지 않고 skipped 에 적는다 — 승인·검수 끝 박스를 이 길로 지우지 않게.
        한 트랜잭션(BEGIN IMMEDIATE)에서 상태를 다시 보고 쓴다. 지운 박스는 이력(source='bulk', 같은 batch)에 남아 '변경 기록' 의
        일괄 수정 묶음으로 되돌린다 — `revert_batch` 가 박스와 함께 상태도 검수 대기로 돌린다(박스가 없던 장은 이력이 없어 되돌릴 것이
        없다 — 미라벨 그대로). expect_revs({id: 화면이 본 rev})를 주면 하나라도 다를 때 아무것도 안 쓰고 `EditConflict` — 라벨링 한 장은
        열어 둔 버전, 이미지 보기 여러 장은 목록이 보인 버전(2026-12-18 외부 리뷰 P1-03 — 전에는 여러 장이 견주지 않아, 목록을 받은 뒤
        다른 탭이 그린 사람 박스까지 보지 않은 채 지웠다). 다른 장은 전부 `EditConflict.stale` 에 싣는다.
        돌려주는 값: {"done": [바꾼 id], "skipped": {id: 지금 상태 또는 'gone'}, "boxes": 지운 박스 수}."""
        done: list[int] = []
        skipped: dict[int, str] = {}
        removed = 0
        seen = {int(k): int(v) for k, v in (expect_revs or {}).items()}
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            rows = {i: con.execute("SELECT status, rev FROM images WHERE id=?", (i,)).fetchone()
                    for i in dict.fromkeys(int(i) for i in ids)}     # 순서 그대로, 겹친 id 는 한 번
            stale = {i: int(r["rev"]) for i, r in rows.items() if r is not None and i in seen and int(r["rev"]) != seen[i]}
            if stale:                                                # 쓰기 전에 전부 본다
                first = next(iter(stale))
                raise EditConflict(first, stale[first], stale)
            for image_id, row in rows.items():
                if row is None:
                    skipped[image_id] = "gone"
                    continue
                if row["status"] != "pending":
                    skipped[image_id] = row["status"]
                    continue
                removed += self._replace_boxes(con, image_id, [], source="bulk", batch=batch)
                con.execute("UPDATE images SET status='unlabeled', uncertainty=0.0, updated_at=? WHERE id=?",
                            (_now(), image_id))
                done.append(image_id)
        return {"done": done, "skipped": skipped, "boxes": removed}

    def counts(self) -> dict[str, int]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT status, COUNT(*) AS n FROM images GROUP BY status"
            ).fetchall()
        out = {s: 0 for s in STATUSES}
        for r in rows:
            out[r["status"]] = int(r["n"])
        out["total"] = sum(out[s] for s in STATUSES)
        return out

    def list_images(
        self,
        *,
        status: str | None = None,
        limit: int = 200,
        offset: int = 0,
        order: str = "uncertainty",
        ids: list[int] | None = None,
        classes: list[int] | None = None,
        empty: bool = False,
        camera: str | None = None,
        domain: str | None = None,
        split: str | None = None,
        tag: int | str | TagFilter | None = None,
        work: int | str | None = None,
    ) -> list[dict]:
        """검수 대상 목록. 기본은 불확실도 높은 순(= 사람이 볼 가치가 큰 순).

        `ids` 를 주면 상태·정렬과 무관하게 그 이미지들만 **준 순서대로** 돌려준다
        (검수 UI 의 'id 로 열기'). 없는 id 는 빠진다.

        `classes` 는 **그 클래스를 전부 가진** 이미지만 남긴다(교집합). `empty` 는 박스가
        하나도 없는 이미지만 남기며, 둘을 같이 주면 `empty` 가 이긴다 — 둘의 교집합은
        언제나 빈 결과라 실수를 조용히 통과시키지 않는다 (2026-09-21 클래스 필터).
        """
        if ids is not None:
            wanted = list(dict.fromkeys(ids))
            if not wanted:
                return []
            marks = ",".join("?" * len(wanted))
            with self.connect() as con:
                rows = con.execute(
                    f"SELECT {_LIST_COLS} FROM images i WHERE i.id IN ({marks})",
                    wanted,
                ).fetchall()
            by_id = {r["id"]: dict(r) for r in rows}
            return [by_id[i] for i in wanted if i in by_id][offset:offset + limit]

        if order == "rare":
            return self._list_rare(status, classes, empty, limit, offset, camera, domain, split, tag, work)
        if order == "tag":
            return self._list_by_tag(status, classes, empty, limit, offset, camera, domain, split, tag, work)

        order_sql = {
            "uncertainty": "i.uncertainty DESC, i.id ASC",
            "name": "i.name ASC",
            "recent": "i.updated_at DESC, i.id DESC",
        }.get(order, "i.uncertainty DESC, i.id ASC")

        where, args = _list_where(status, classes, empty, camera, domain, split, tag, work)
        sql = f"SELECT {_LIST_COLS} FROM images i{where} ORDER BY {order_sql} LIMIT ? OFFSET ?"
        args += [limit, offset]

        with self.connect() as con:
            rows = con.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def class_rarity(self) -> dict[int, dict]:
        """클래스마다 **승인 이미지에서 나온 장면 묶음 수**와 그걸로 만든 희소도(0~1].

        박스 수가 아니라 묶음 수로 센다. van 은 박스가 1,966개로 많아 보이지만 83% 가 고정
        카메라 한 대의 같은 두 대라, 묶음으로는 233개로 가장 적다.
        희소도 = (가장 드문 클래스의 묶음 수) / (이 클래스의 묶음 수). 가장 드문 것이 1 이다.
        아직 승인 박스가 없는 클래스는 1 로 둔다. 묶음이 없는 이미지는 한 장을 한 묶음으로 센다.
        **가릴 영역이 반 이상 덮은 박스는 세지 않는다** — 라벨 파일에 없는 박스다(`approved_class_counts`
        와 같은 판정 `masks.drops`). 넣고 세면 대부분이 영역 아래에 있는 클래스가 실제보다 흔해 보인다.
        """
        with self.connect() as con:
            con.execute("BEGIN")                # 박스와 영역을 같은 시점으로 읽는다
            rows = con.execute(
                "SELECT b.image_id AS image_id, b.cls AS cls, b.cx AS cx, b.cy AS cy, b.w AS w, b.h AS h,"
                " COALESCE(i.grp, 'id' || i.id) AS g"
                " FROM boxes b JOIN images i ON i.id = b.image_id WHERE i.status='approved'"
            ).fetchall()
            rects = _approved_masks(con)
            n_classes = con.execute("SELECT COUNT(*) FROM classes").fetchone()[0]
        seen: dict[int, set[str]] = {}
        for r in rows:
            if not _masked_out(r, rects):
                seen.setdefault(int(r["cls"]), set()).add(r["g"])
        groups = {c: len(g) for c, g in seen.items()}
        least = min(groups.values(), default=1)
        return {c: {"groups": groups.get(c, 0),
                    "weight": (least / groups[c]) if groups.get(c) else 1.0}
                for c in range(max(n_classes, max(groups, default=-1) + 1))}

    def _list_rare(self, status, classes, empty, limit: int, offset: int,
                   camera: str | None = None, domain: str | None = None,
                   split: str | None = None, tag: int | str | TagFilter | None = None,
                   work: int | str | None = None) -> list[dict]:
        """'드문 클래스 먼저' 정렬. 이미지 점수 = 박스마다 (신뢰도 × 그 클래스의 희소도) 중 최댓값.

        자동 라벨이 van·pickup 처럼 드문 클래스를 확신하는 이미지가 맨 앞에 온다 — 검수할
        이미지가 많을 때 **다른 장면의 드문 클래스**부터 채우려는 것이다. 사람이 그린 박스
        (conf 없음)는 신뢰도 1 로 본다. 점수가 같으면 불확실한 순.
        목록 묶음(100개씩…)과 맞도록 같은 조건의 전체를 점수로 줄 세운 뒤 잘라 준다.
        **가릴 영역이 반 이상 덮은 박스는 점수에 넣지 않는다** — 라벨 파일에 없을 박스다
        (희소도 `class_rarity` 와 같은 판정). 넣고 매기면 템플릿으로 덮어 둔 자리의 헛 박스 하나로 그 이미지가 맨 앞에 온다.
        이미지·박스·영역은 한 시점으로 읽는다(희소도는 그 앞에 따로 읽는다 — 가중치일 뿐이라 어긋나도 순서만 조금 다르다).
        """
        rarity = self.class_rarity()
        where, args = _list_where(status, classes, empty, camera, domain, split, tag, work)
        with self.connect() as con:
            con.execute("BEGIN")
            rows = con.execute(f"SELECT {_LIST_COLS} FROM images i{where}", args).fetchall()
            found = con.execute(
                "SELECT bx.image_id AS image_id, bx.cls AS cls, bx.conf AS conf,"
                " bx.cx AS cx, bx.cy AS cy, bx.w AS w, bx.h AS h FROM boxes bx"
                f" WHERE bx.image_id IN (SELECT i.id FROM images i{where})", args,
            ).fetchall()
            rects = _masks_where(con, where, args)
        boxes = [(r["image_id"], r["cls"], r["conf"]) for r in found if not _masked_out(r, rects)]
        best: dict[int, tuple[float, int]] = {}
        for image_id, cls, conf in boxes:
            w = rarity.get(cls, {"weight": 1.0})["weight"]
            s = (1.0 if conf is None else float(conf)) * w
            if s > best.get(image_id, (-1.0, -1))[0]:
                best[image_id] = (s, cls)
        out = []
        for r in rows:
            d = dict(r)
            s, c = best.get(d["id"], (0.0, None))
            d["rare_score"] = round(s, 4)
            d["rare_cls"] = c
            d["rare_groups"] = rarity[c]["groups"] if c is not None and c in rarity else None
            out.append(d)
        out.sort(key=lambda d: (-d["rare_score"], -d["uncertainty"], d["id"]))
        return out[offset:offset + limit]

    def _list_by_tag(self, status, classes, empty, limit: int, offset: int,
                     camera: str | None = None, domain: str | None = None,
                     split: str | None = None, tag: int | str | TagFilter | None = None,
                     work: int | str | None = None) -> list[dict]:
        """'태그 순' 정렬 (2026-11-10 사용자 요청). 이미지의 태그를 **넓은 것부터** 이어 붙인 이름으로 줄 세운다.

        넓은 것 = 붙은 이미지가 많은 것(`list_tags` 의 n, 같으면 이름순) — 태그는 나라·도시·장소, 영상 종류처럼 넓고
        좁은 것이 섞여 붙어서, 넓은 것부터 견주면 같은 나라 안에 같은 도시·장소가 모인다(좁은 것부터 견주면 한 장소의
        이미지가 다른 태그 하나 더 붙은 것만으로 멀리 갈린다). 같은 태그끼리는 이름순(연번·촬영 시각), 태그 없는 이미지는
        맨 뒤. 목록 묶음(100개씩…)과 맞도록 같은 조건의 전체를 줄 세운 뒤 잘라 준다('드문 클래스 먼저' 와 같다).
        """
        tags = {t["id"]: (t["n"], t["name"].casefold()) for t in self.list_tags()}
        where, args = _list_where(status, classes, empty, camera, domain, split, tag, work)
        with self.connect() as con:
            rows = [dict(r) for r in con.execute(f"SELECT {_LIST_COLS} FROM images i{where}", args).fetchall()]

        def key(d: dict) -> tuple:
            ids = [int(t) for t in d["tag_ids"].split(",")] if d.get("tag_ids") else []
            info = sorted((tags.get(t, (0, str(t))) for t in ids), key=lambda x: (-x[0], x[1]))
            return (not info, [name for _, name in info], d["name"].casefold(), d["id"])

        rows.sort(key=key)
        return rows[offset:offset + limit]

    def count_images(
        self,
        *,
        status: str | None = None,
        classes: list[int] | None = None,
        empty: bool = False,
        camera: str | None = None,
        domain: str | None = None,
        split: str | None = None,
        tag: int | str | TagFilter | None = None,
        work: int | str | None = None,
    ) -> int:
        """`list_images` 와 같은 조건으로 개수만 센다.

        클래스로 거르면 상태별 개수(`counts()`)를 쓸 수 없어서 따로 센다. 목록 UI 는
        이 수로 묶음(100개씩…)을 나누므로 필터와 정확히 같은 조건이어야 한다.
        """
        where, args = _list_where(status, classes, empty, camera, domain, split, tag, work)
        with self.connect() as con:
            return int(con.execute(f"SELECT COUNT(*) FROM images i{where}", args).fetchone()[0])

    def domain_counts(self) -> dict[str | None, int]:
        """도메인별 이미지 수(휴지통 제외). 미분류는 키 None."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT domain, COUNT(*) AS n FROM images WHERE status != 'trashed' GROUP BY domain"
            ).fetchall()
        return {r["domain"]: int(r["n"]) for r in rows}

    def split_counts(self) -> dict[str | None, int]:
        """분할별 이미지 수(휴지통 제외). 미배정은 키 None."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT split, COUNT(*) AS n FROM images WHERE status != 'trashed' GROUP BY split"
            ).fetchall()
        return {r["split"]: int(r["n"]) for r in rows}

    # ── 태그 ── 라벨이 아니라 updated_at·변경 이력은 건드리지 않는다

    def list_tags(self) -> list[dict]:
        """태그 목록(이름순)과 붙은 이미지 수(휴지통 제외)."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT t.id, t.name, (SELECT COUNT(*) FROM image_tags it JOIN images i ON i.id=it.image_id"
                "  WHERE it.tag_id=t.id AND i.status != 'trashed') AS n"
                " FROM tags t ORDER BY t.name COLLATE NOCASE, t.id"
            ).fetchall()
        return [dict(r) for r in rows]

    def untagged_count(self) -> int:
        """태그가 하나도 없는 이미지 수(휴지통 제외)."""
        with self.connect() as con:
            return int(con.execute(
                "SELECT COUNT(*) FROM images i WHERE i.status != 'trashed'"
                " AND NOT EXISTS (SELECT 1 FROM image_tags t WHERE t.image_id=i.id)").fetchone()[0])

    def create_tag(self, name: str) -> int:
        """새 태그. 이름이 겹치면 ValueError (대소문자는 가린다)."""
        name = clean_tag_name(name)
        with _write_lock, self.connect() as con:
            if con.execute("SELECT 1 FROM tags WHERE name=?", (name,)).fetchone():
                raise ValueError(f"같은 이름의 태그가 있습니다: {name}")
            return int(con.execute("INSERT INTO tags(name, created_at) VALUES(?, ?)",
                                   (name, _now())).lastrowid)

    def rename_tag(self, tag_id: int, name: str) -> bool:
        """태그 이름을 바꾼다. 없는 태그면 False, 다른 태그와 이름이 겹치면 ValueError."""
        name = clean_tag_name(name)
        with _write_lock, self.connect() as con:
            other = con.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
            if other and int(other["id"]) != tag_id:
                raise ValueError(f"같은 이름의 태그가 있습니다: {name}")
            return con.execute("UPDATE tags SET name=? WHERE id=?", (name, tag_id)).rowcount > 0

    def delete_tag(self, tag_id: int) -> int | None:
        """태그를 지운다(붙어 있던 것도 함께 떨어진다 — 이미지는 그대로). 떨어진 이미지 수, 없는 태그면 None."""
        with _write_lock, self.connect() as con:
            if not con.execute("SELECT 1 FROM tags WHERE id=?", (tag_id,)).fetchone():
                return None
            n = int(con.execute("SELECT COUNT(*) FROM image_tags WHERE tag_id=?", (tag_id,)).fetchone()[0])
            con.execute("DELETE FROM image_tags WHERE tag_id=?", (tag_id,))
            con.execute("DELETE FROM tags WHERE id=?", (tag_id,))
            return n

    def image_tag_ids(self, image_id: int) -> list[int]:
        with self.connect() as con:
            return [int(r[0]) for r in con.execute(
                "SELECT tag_id FROM image_tags WHERE image_id=? ORDER BY tag_id", (image_id,))]

    def set_image_tag(self, image_ids: list[int], tag_id: int, on: bool) -> int:
        """이미지들에 태그를 붙이거나(on) 뗀다. 실제로 바뀐 이미지 수. 없는 태그면 ValueError.

        없는 이미지 id(다른 창에서 지운 것 등)는 건너뛴다 — `INSERT OR IGNORE` 는 FK 위반을 무시하지
        않아서, 예전에는 한 장만 없어도 통째로 롤백되고 /api/bulk/tag 가 500 이었다. 그래서 있는 이미지에서만 붙인다.
        """
        if not image_ids:
            return 0
        with _write_lock, self.connect() as con:
            if not con.execute("SELECT 1 FROM tags WHERE id=?", (tag_id,)).fetchone():
                raise ValueError("없는 태그입니다(다른 창에서 지웠을 수 있습니다).")
            sql = ("INSERT OR IGNORE INTO image_tags(image_id, tag_id) SELECT id, ? FROM images WHERE id=?" if on
                   else "DELETE FROM image_tags WHERE tag_id=? AND image_id=?")
            before = con.total_changes
            con.executemany(sql, [(tag_id, i) for i in image_ids])
            return con.total_changes - before

    def set_domain(self, image_ids: list[int], domain: str | None) -> int:
        """도메인을 정한다(None = 미분류로 되돌림). 라벨이 아니라서 updated_at 은 건드리지 않는다 —
        '최근 수정순' 목록이 분류하는 동안 뒤섞이지 않게. 바꾼 행 수를 돌려준다."""
        if domain is not None and domain not in DOMAINS:
            raise ValueError(f"알 수 없는 도메인: {domain}")
        if not image_ids:
            return 0
        with _write_lock, self.connect() as con:
            cur = con.executemany("UPDATE images SET domain=? WHERE id=?", [(domain, i) for i in image_ids])
            return cur.rowcount

    def camera_counts(self, with_trashed: bool = False) -> dict[str | None, int]:
        """카메라별 이미지 수(기본은 휴지통 제외). 출처 없는 이미지는 키 None.
        with_trashed — 카메라 등록을 지워도 되는지 볼 때: 휴지통 이미지도 그 카메라를 가리킨다."""
        where = "" if with_trashed else "WHERE status != 'trashed'"
        with self.connect() as con:
            rows = con.execute(f"SELECT camera, COUNT(*) AS n FROM images {where} GROUP BY camera").fetchall()
        return {r["camera"]: int(r["n"]) for r in rows}

    def camera_image_stats(self) -> dict[str, dict]:
        """카메라 등록을 고치거나 지울 때 보는 수 (휴지통 포함): {카메라: {db 이미지 수, assigned 분할이 정해진
        수, masked 가릴 영역이 있는 수}}. 분할이 정해진 이미지가 있으면 고정 분할을 바꿀 수 없다(split.py 는 정한 분할을
        옮기지 않아 같은 카메라가 두 분할로 갈린다)."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT camera, COUNT(*) AS n, SUM(split IS NOT NULL) AS assigned,"
                " SUM(EXISTS(SELECT 1 FROM masks m WHERE m.image_id = images.id)) AS masked"
                " FROM images WHERE camera IS NOT NULL GROUP BY camera"
            ).fetchall()
        return {r["camera"]: {"db": int(r["n"]), "assigned": int(r["assigned"] or 0), "masked": int(r["masked"] or 0)}
                for r in rows}

    def camera_images(self, camera: str) -> list[dict]:
        """그 카메라의 이미지 (id, path, captured_at) — 휴지통 포함. 카메라 시간대를 고친 뒤 촬영 시각을 다시 셀 때 쓴다."""
        with self.connect() as con:
            rows = con.execute("SELECT id, path, captured_at FROM images WHERE camera=? ORDER BY id", (camera,)).fetchall()
        return [dict(r) for r in rows]

    def set_captured_at(self, pairs: list[tuple[int, str | None]]) -> int:
        """촬영 시각만 바꾼다 — 라벨이 아니라 updated_at 은 건드리지 않는다(set_domain 과 같은 이유, 자동 라벨링의
        (상태, updated_at) 확인도 깨지 않는다). 바꾼 행 수."""
        if not pairs:
            return 0
        with _write_lock, self.connect() as con:
            cur = con.executemany("UPDATE images SET captured_at=? WHERE id=?", [(v, i) for i, v in pairs])
            return cur.rowcount

    def image_paths(self) -> list[tuple[int, str, str | None]]:
        """모든 이미지의 (id, path, camera) — 카메라 키 바꾸기(camera_rename.py)가 옮길 행과 겹치는 경로를 찾는다."""
        with self.connect() as con:
            return [(int(r[0]), r[1], r[2]) for r in con.execute("SELECT id, path, camera FROM images ORDER BY id")]

    def rename_camera_rows(self, moves: list[tuple[int, str, str]], old: str, new: str) -> dict:
        """카메라 키 바꾸기 (camera_rename.py) — 한 트랜잭션: moves (id, 지금 경로, 새 경로)의 path·name,
        camera=old 인 행과 가릴 영역 템플릿의 camera. 지금 경로가 그사이 바뀐 행이 하나라도 있으면 아무것도 안 바꾸고
        RuntimeError. updated_at 은 그대로다 — 라벨·그림이 아니라 이름만 바뀐다(set_captured_at 과 같은 이유: 최근 수정순·
        자동 라벨링의 (상태, updated_at) 확인을 흔들지 않는다. 썸네일 캐시는 파일의 수정 시각·크기로 맞춘다).
        돌려주는 것: 되돌릴 때 쓰는 {camera_ids, template_ids}."""
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 읽고 쓰는 사이에 다른 연결이 끼지 않게 처음부터 쓰기 잠금
            for i, src, dst in moves:
                cur = con.execute("UPDATE images SET path=?, rel=?, name=? WHERE id=? AND path=?",
                                  (dst, self.rel_path(dst), Path(dst).name, i, src))
                if cur.rowcount != 1:
                    raise RuntimeError(f"이미지 id {i} 의 경로가 그사이 바뀌었습니다 — 아무것도 바꾸지 않았습니다. 다시 하세요.")
            cams = [int(r[0]) for r in con.execute("UPDATE images SET camera=? WHERE camera=? RETURNING id", (new, old))]
            tpls = [int(r[0]) for r in con.execute("UPDATE mask_templates SET camera=? WHERE camera=? RETURNING id",
                                                   (new, old))]
        return {"camera_ids": cams, "template_ids": tpls}

    def undo_camera_rows(self, moves: list[tuple[int, str, str]], undo: dict, old: str) -> None:
        """rename_camera_rows 를 되돌린다(그 뒤 cameras.yaml 을 못 고쳤을 때) — 경로는 새 경로인 행만 옛 경로로."""
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            con.executemany("UPDATE images SET path=?, rel=?, name=? WHERE id=? AND path=?",
                            [(src, self.rel_path(src), Path(src).name, i, dst) for i, src, dst in moves])
            con.executemany("UPDATE images SET camera=? WHERE id=?", [(old, i) for i in undo["camera_ids"]])
            con.executemany("UPDATE mask_templates SET camera=? WHERE id=?", [(old, i) for i in undo["template_ids"]])

    def images_for_move(self, image_ids: list[int]) -> dict[int, dict]:
        """고른 이미지만 다른 카메라로 옮길 때(camera_move.py, 2026-11-15) 보는 것 — {id: {id, path, camera, split,
        captured_at, grp, masked 가릴 영역 수}}. 없는 id 는 빠진다. 휴지통 이미지도 본다(그 파일도 카메라 폴더에 있다)."""
        ids = list(dict.fromkeys(image_ids))
        out: dict[int, dict] = {}
        with self.connect() as con:
            for k in range(0, len(ids), 500):
                part = ids[k:k + 500]
                for r in con.execute(
                        "SELECT id, path, camera, split, captured_at, grp,"
                        " (SELECT COUNT(*) FROM masks m WHERE m.image_id = images.id) AS masked"
                        f" FROM images WHERE id IN ({','.join('?' * len(part))})", part):
                    out[int(r["id"])] = dict(r)
        return out

    def camera_splits(self, camera: str) -> dict[str, int]:
        """그 카메라 이미지의 분할별 장수(휴지통 포함, 미배정은 뺀다) — 분할이 정해진 이미지를 옮겨 넣어도 되는지 본다."""
        with self.connect() as con:
            rows = con.execute("SELECT split, COUNT(*) AS n FROM images WHERE camera=? AND split IS NOT NULL"
                               " GROUP BY split", (camera,)).fetchall()
        return {r["split"]: int(r["n"]) for r in rows}

    def move_camera_rows(self, rows: list[tuple[int, str, str, str, str, str | None]], *,
                         splits: dict[int, str | None] | None = None) -> int:
        """고른 이미지를 다른 카메라로 (camera_move.py) — 한 트랜잭션: (id, 지금 경로, 새 경로, 지금 카메라,
        새 카메라, 새 촬영 시각)마다 path·name·camera·captured_at 을 바꾸고 **grp 를 비운다**(묶음은 카메라째라 옛 카메라의
        묶음 키를 달고 가면 안 된다 — 비워 두면 다음 분할이 묶음을 다시 센다). 지금 경로·카메라가 그사이 바뀐 행이 하나라도
        있으면 아무것도 안 바꾸고 RuntimeError. updated_at 은 그대로다(rename_camera_rows 와 같은 이유). 그 이미지에서 만든
        가릴 영역 템플릿의 camera 도 따라 바꾼다 — 돌려주는 것은 그렇게 바꾼 템플릿 수.

        splits({id: 계획할 때 본 분할})를 주면 같은 트랜잭션에서 그 분할도 그대로인지, 옮긴 뒤 새 카메라가 한 분할에만 있는지 다시
        보고 아니면 RuntimeError(2026-12-19 3차 리뷰 P2-02 — 계획(`camera_move.plan_move`)과 쓰기 사이에 분할이 정해지면 한 카메라가
        train 과 val·test 에 걸쳤다). 새 카메라의 분할은 **이번 옮기기가 분할을 더할 때만** 막는다 — 분할이 없는 장만 옮기면 이미 두
        분할에 걸친 카메라로도 간다(계획과 같은 규칙, 4차 리뷰: P2-02 뒤 그것까지 막았다)."""
        if not rows:
            return 0
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 읽고 쓰는 사이에 다른 연결이 끼지 않게 처음부터 쓰기 잠금
            there: dict[str, set[str]] = {}     # 옮기기 전 새 카메라의 분할(옮기는 장은 아직 옛 카메라다)
            if splits is not None:
                for new in {r[4] for r in rows}:
                    there[new] = {r[0] for r in con.execute(
                        "SELECT DISTINCT split FROM images WHERE camera=? AND split IS NOT NULL", (new,))}
            templates = 0
            for i, src, dst, old, new, captured_at in rows:
                if splits is not None and con.execute("SELECT 1 FROM images WHERE id=? AND split IS ?",
                                                      (i, splits.get(i))).fetchone() is None:
                    raise RuntimeError(f"이미지 id {i} 의 분할이 그사이 바뀌었습니다 — 아무것도 바꾸지 않았습니다. 다시 하세요.")
                cur = con.execute("UPDATE images SET path=?, rel=?, name=?, camera=?, captured_at=?, grp=NULL"
                                  " WHERE id=? AND path=? AND camera=?",
                                  (dst, self.rel_path(dst), Path(dst).name, new, captured_at, i, src, old))
                if cur.rowcount != 1:
                    raise RuntimeError(f"이미지 id {i} 의 경로나 카메라가 그사이 바뀌었습니다 — 아무것도 바꾸지 않았습니다. 다시 하세요.")
                templates += con.execute("UPDATE mask_templates SET camera=? WHERE image_id=? AND camera=?",
                                         (new, i, old)).rowcount
            for new in sorted(there):
                moved = {splits.get(r[0]) for r in rows if r[4] == new} - {None}
                got = sorted(there[new] | moved)
                if moved and len(got) > 1:
                    raise RuntimeError(f"옮기면 카메라 '{new}' 가 두 분할({', '.join(got)})에 걸칩니다 — 그사이 분할이 정해졌습니다. "
                                       "아무것도 바꾸지 않았습니다. 다시 하세요.")
        return templates

    def backup_to(self, dst: Path) -> Path:
        """DB 를 dst 로 뜬다(`copy_db` — 서버가 쓰는 중이어도 일관된 사본, 다 뜬 뒤에야 dst 가 생긴다). 카메라 키 바꾸기처럼
        행을 많이 바꾸기 전에."""
        return copy_db(self.db_path, dst)

    def next_image_id(self, current_id: int, status: str = "pending") -> int | None:
        """현재 이미지 다음으로 검수할 이미지. 목록과 같은 정렬 기준을 쓴다."""
        with self.connect() as con:
            return _next_image_id(con, current_id, status)

    # ------------------------------------------------------------ 작업 배치
    # 한 번에 넣은 묶음 (사용자 요청 — workbatch.py 머리말). 표 work_batches + images.work_batch.
    # '일괄 수정 묶음'(box_history.batch·아래 batches())과는 다른 것이다 — 그래서 이름을 work 로 쓴다.

    def create_work_batch(self, kind: str, *, name: str | None = None, note: str | None = None,
                          hold: bool = False) -> int:
        """새 작업 배치를 만들고 번호를 돌려준다. 이미지는 넣을 때(ingest_batch 의 work_batch)나 set_work_batch 로 붙인다."""
        if kind not in WORK_KINDS:
            raise ValueError(f"알 수 없는 작업 배치 종류: {kind}")
        name = clean_work_name(name)
        note = " ".join(str(note or "").split())[:200] or None
        with _write_lock, self.connect() as con:
            cur = con.execute("INSERT INTO work_batches(kind, name, note, hold, created_at) VALUES (?,?,?,?,?)",
                              (kind, name, note, int(bool(hold)), _now()))
            return int(cur.lastrowid)

    @staticmethod
    def _work_rows(con: sqlite3.Connection, where: str = "", args: tuple = ()) -> list[dict]:
        """배치 줄 + 상태별 장수 + 카메라별 장수(휴지통 제외, 많은 것부터). 새 배치가 앞이다."""
        rows = [dict(r) for r in con.execute(
            f"SELECT id, kind, name, note, hold, created_at FROM work_batches{where} ORDER BY id DESC", args)]
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            r["hold"] = bool(r["hold"])
            r["counts"] = {s: 0 for s in STATUSES}
            r["cameras"] = []
        for b, status, n in con.execute(
                "SELECT work_batch, status, COUNT(*) FROM images WHERE work_batch IS NOT NULL"
                " GROUP BY work_batch, status"):
            if b in by_id and status in by_id[b]["counts"]:
                by_id[b]["counts"][status] = int(n)
        for b, camera, n in con.execute(
                "SELECT work_batch, camera, COUNT(*) AS n FROM images"
                " WHERE work_batch IS NOT NULL AND status != 'trashed'"
                " GROUP BY work_batch, camera ORDER BY n DESC, camera"):
            if b in by_id:
                by_id[b]["cameras"].append({"key": camera, "n": int(n)})
        for r in rows:
            r["total"] = sum(r["counts"].values())
        return rows

    def list_work_batches(self) -> list[dict]:
        """작업 배치 전부(새것부터): {id, kind, name, note, hold, created_at, counts{상태: 장수}, total, cameras[{key, n}]}.
        이미지가 한 장도 안 남은 배치(전부 휴지통에서 비워졌다)도 싣는다 — 숨기는 것은 화면이 한다."""
        with self.connect() as con:
            con.execute("BEGIN")            # 줄과 장수가 같은 시점이게 (health_snapshot 과 같다)
            return self._work_rows(con)

    def get_work_batch(self, batch_id: int) -> dict | None:
        with self.connect() as con:
            con.execute("BEGIN")
            rows = self._work_rows(con, " WHERE id=?", (int(batch_id),))
        return rows[0] if rows else None

    def work_batch_brief(self, batch_id: int) -> dict | None:
        """배치 한 줄만, 장수 없이 — {id, kind, name, hold}. 검수 화면이 이미지를 열 때마다(↑·↓ 를 누르고 있으면 초에 수십 번)
        부르므로 이미지 표를 세지 않는다."""
        with self.connect() as con:
            r = con.execute("SELECT id, kind, name, hold FROM work_batches WHERE id=?", (int(batch_id),)).fetchone()
        return None if r is None else {"id": int(r["id"]), "kind": r["kind"], "name": r["name"], "hold": bool(r["hold"])}

    def unbatched_counts(self) -> dict[str, int]:
        """배치 없는 이미지의 상태별 장수 ({상태: n} + total)."""
        out = {s: 0 for s in STATUSES}
        with self.connect() as con:
            for status, n in con.execute(
                    "SELECT status, COUNT(*) FROM images WHERE work_batch IS NULL GROUP BY status"):
                if status in out:
                    out[status] = int(n)
        out["total"] = sum(out[s] for s in STATUSES)
        return out

    def update_work_batch(self, batch_id: int, *, name: str | None = None, set_name: bool = False,
                          hold: bool | None = None) -> bool:
        """이름(set_name 이 참일 때만 — 빈 이름은 '이름 없음')과 hold 를 고친다. 없는 배치면 False."""
        fields, args = [], []
        if set_name:
            fields.append("name=?")
            args.append(clean_work_name(name))
        if hold is not None:
            fields.append("hold=?")
            args.append(int(bool(hold)))
        with _write_lock, self.connect() as con:
            if not fields:
                return con.execute("SELECT 1 FROM work_batches WHERE id=?", (int(batch_id),)).fetchone() is not None
            cur = con.execute(f"UPDATE work_batches SET {', '.join(fields)} WHERE id=?", (*args, int(batch_id)))
            return cur.rowcount > 0

    def set_work_batch(self, image_ids: list[int], batch_id: int | None, *, only_unbatched: bool = False) -> int:
        """이미지들을 그 배치로 옮긴다(None = 배치 없음). 바꾼 행 수. 라벨이 아니라 updated_at 은 건드리지 않는다
        (set_domain 과 같은 이유 — 자동 라벨링의 (상태, updated_at) 확인도 깨지 않는다). 없는 배치면 ValueError.
        only_unbatched 면 아직 배치가 없는 이미지만(같은 트랜잭션에서 본다 — tools/work_batch.py 의 --move 없는 묶기)."""
        ids = list(dict.fromkeys(int(i) for i in image_ids))
        if not ids:
            return 0
        with _write_lock, self.connect() as con:
            if batch_id is not None and con.execute(
                    "SELECT 1 FROM work_batches WHERE id=?", (int(batch_id),)).fetchone() is None:
                raise ValueError(f"작업 배치 {batch_id} 가 없습니다.")
            extra = " AND work_batch IS NULL" if only_unbatched else ""
            cur = con.executemany(f"UPDATE images SET work_batch=? WHERE id=?{extra}", [(batch_id, i) for i in ids])
            return cur.rowcount

    def work_batch_image_ids(self, batch_id: int, statuses: tuple[str, ...]) -> list[int]:
        """그 배치에서 주어진 상태인 이미지 id(번호순) — 배치만 자동 라벨링할 때."""
        if not statuses:
            return []
        marks = ",".join("?" * len(statuses))
        with self.connect() as con:
            return [int(r[0]) for r in con.execute(
                f"SELECT id FROM images WHERE work_batch=? AND status IN ({marks}) ORDER BY id",
                (int(batch_id), *statuses))]

    def add_reviewed_to_dataset(self, batch_id: int) -> int:
        """그 배치의 '검수 끝'(reviewed)을 전부 승인(approved — 데이터셋)으로 올린다. 올린 장수.

        **reviewed 만 올린다** — 검수 대기·미라벨은 사람이 보지 않은 것이라 그대로 둔다(자동 승인은 없다).
        한 트랜잭션이라 도중에 사람이 '검수 끝' 으로 넘긴 장은 통째로 들어가거나 통째로 다음 번에 들어간다.
        """
        with _write_lock, self.connect() as con:
            cur = con.execute(
                "UPDATE images SET status='approved', updated_at=? WHERE work_batch=? AND status='reviewed'",
                (_now(), int(batch_id)))
            return cur.rowcount

    def delete_work_batch(self, batch_id: int, *, only_if_empty: bool = False) -> bool:
        """배치를 지운다 — 이미지는 남고 '배치 없음' 이 된다(FOREIGN KEY ON DELETE SET NULL). only_if_empty 면 이미지가
        한 장이라도 있을 때 지우지 않는다(넣기가 한 장도 못 넣은 배치를 걷어 낼 때). 지웠으면 True."""
        with _write_lock, self.connect() as con:
            if only_if_empty and con.execute(
                    "SELECT 1 FROM images WHERE work_batch=? LIMIT 1", (int(batch_id),)).fetchone():
                return False
            return con.execute("DELETE FROM work_batches WHERE id=?", (int(batch_id),)).rowcount > 0

    # -------------------------------------------------------------------- 박스

    def get_boxes(self, image_id: int) -> list[Box]:
        with self.connect() as con:
            rows = con.execute(
                "SELECT cls, cx, cy, w, h, conf, origin FROM boxes"
                " WHERE image_id=? ORDER BY id",
                (image_id,),
            ).fetchall()
        return [Box(**dict(r)) for r in rows]

    # ------------------------------------------------------------ 가릴 영역

    def get_masks(self, image_id: int) -> list:
        """이 이미지의 가릴 영역 — 넣은 순서대로. 사각형은 정규화 xyxy 튜플, 다각형은 꼭짓점 튜플의 튜플 (masks.py)."""
        with self.connect() as con:
            return _read_masks(con, image_id)

    def masks_by_image(self) -> dict[int, list]:
        """영역이 있는 이미지만 {id: [영역, ...]} — 학습 세트·내보내기가 한 번에 읽는다."""
        out: dict[int, list] = {}
        with self.connect() as con:
            for r in con.execute(f"SELECT image_id, {_MASK_COLS} FROM masks ORDER BY image_id, id"):
                out.setdefault(int(r["image_id"]), []).append(from_row(*tuple(r)[1:]))
        return out

    def set_masks(self, image_id: int, masks: list, *, expect: tuple[str, str] | None = None,
                  source: str = "mask", score: Callable[[list[Box]], float] | None = None) -> bool:
        """가릴 영역만 바꾼다 — 박스·상태·파일은 그대로 (tools/mask_images.py). 영역 전후는 변경 이력에 남는다.

        expect(status, updated_at)를 주면 지금 값이 다를 때 아무것도 쓰지 않고 False(도는 사이 검수 화면에서 바뀐 장).
        학습 라벨이 달라지는 손이라 updated_at 은 새로 찍는다(검수 화면의 저장과 같다). score 를 주면 **쓴 뒤의** 영역으로 검수 우선순위를
        다시 매긴다(`_score_now` — 템플릿 적용 `apply_mask_template` 과 같다. 2026-12-09 Gemini 묶음 15 P2-6 — 전에는 덮여 학습에서 빠지는
        애매한 예측 박스가 목록의 색을 그대로 붉게 두었다).
        """
        rects = clean_masks(masks)
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 확인과 쓰기 사이에 다른 프로세스가 끼지 않게
            row = con.execute("SELECT status, updated_at, rev FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None or (expect is not None and not _as_expected(row, expect)):
                return False
            boxes = [Box(**dict(r)) for r in con.execute(
                "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id", (image_id,))]
            self._replace_boxes(con, image_id, boxes, source=source, batch=None, masks=rects)
            if score is not None:
                con.execute("UPDATE images SET updated_at=?, uncertainty=? WHERE id=?",
                            (_now(), _score_now(con, image_id, boxes, score), image_id))
            else:
                con.execute("UPDATE images SET updated_at=? WHERE id=?", (_now(), image_id))
        return True

    # ------------------------------------------------- 가릴 영역 템플릿

    @staticmethod
    def _template_row(r: sqlite3.Row) -> dict:
        out = dict(r)
        out["rects"] = [to_wire(as_mask(x)) for x in json.loads(r["rects"])]     # 사각형 [x1, y1, x2, y2]·다각형 [[x, y], …]
        # 내용(영역·만든 그림의 크기)의 지문 — 여러 장 적용이 화면이 확인한 템플릿과 같은지 본다(이름은 넣지 않는다 — 이름만 바꾼 것은
        # 넣을 영역이 같다, 2026-12-20 4차 전체 리뷰 P2-06)
        out["sha"] = hashlib.sha256(json.dumps([r["rects"], r["width"], r["height"]]).encode("utf-8")).hexdigest()[:16]
        return out

    def list_mask_templates(self) -> list[dict]:
        """가릴 영역 템플릿 전부(이름순)."""
        with self.connect() as con:
            rows = con.execute("SELECT * FROM mask_templates ORDER BY name COLLATE NOCASE, id").fetchall()
        return [self._template_row(r) for r in rows]

    def get_mask_template(self, template_id: int) -> dict | None:
        with self.connect() as con:
            r = con.execute("SELECT * FROM mask_templates WHERE id=?", (template_id,)).fetchone()
        return self._template_row(r) if r else None

    def save_mask_template(self, name: str, rects: list, *, width: int | None, height: int | None,
                           image_id: int | None = None, camera: str | None = None,
                           overwrite: bool = False) -> tuple[int, bool]:
        """영역 묶음을 이름으로 남긴다. (템플릿 id, 덮어썼나).

        같은 이름이 있으면 overwrite 가 아닌 한 TemplateExists(사람에게 물을 일) — 덮어써도 이미 적용한 이미지의
        영역은 그대로다(복사해 넣었으므로). 영역이 없거나 한 장 한도(MAX_MASKS)를 넘으면 ValueError.
        """
        name = clean_template_name(name)
        rects = clean_masks(rects)
        if not rects:
            raise ValueError("템플릿에 넣을 가릴 영역이 없습니다 — 먼저 M 으로 영역을 그리세요.")
        if len(rects) > MAX_MASKS:
            raise ValueError(f"가릴 영역은 {MAX_MASKS}개까지입니다.")
        now = _now()
        with _write_lock, self.connect() as con:
            row = con.execute("SELECT id FROM mask_templates WHERE name=?", (name,)).fetchone()
            if row and not overwrite:
                raise TemplateExists(f"같은 이름의 템플릿이 있습니다: {name}")
            # 템플릿은 반올림하지 않는다 — 이력(_masks_json, 11-11 부터 7자리)과 달리 이미지에 그대로 복사될 값이다
            vals = (json.dumps([to_wire(r) for r in rects]), width, height, image_id, camera)
            if row:
                con.execute("UPDATE mask_templates SET rects=?, width=?, height=?, image_id=?, camera=?,"
                            " updated_at=? WHERE id=?", (*vals, now, row["id"]))
                return int(row["id"]), True
            return int(con.execute(
                "INSERT INTO mask_templates(name, rects, width, height, image_id, camera, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)", (name, *vals, now, now)).lastrowid), False

    def rename_mask_template(self, template_id: int, name: str) -> bool:
        """이름을 바꾼다. 없는 템플릿이면 False, 다른 템플릿과 이름이 겹치면 TemplateExists."""
        name = clean_template_name(name)
        with _write_lock, self.connect() as con:
            other = con.execute("SELECT id FROM mask_templates WHERE name=?", (name,)).fetchone()
            if other and int(other["id"]) != template_id:
                raise TemplateExists(f"같은 이름의 템플릿이 있습니다: {name}")
            return con.execute("UPDATE mask_templates SET name=?, updated_at=? WHERE id=?",
                               (name, _now(), template_id)).rowcount > 0

    def delete_mask_template(self, template_id: int) -> bool:
        """템플릿만 지운다 — 이미 적용한 이미지의 영역은 그대로."""
        with _write_lock, self.connect() as con:
            return con.execute("DELETE FROM mask_templates WHERE id=?", (template_id,)).rowcount > 0

    def apply_mask_template(self, image_ids: list[int], rects: list, *, mode: str, batch: str,
                            score: Callable[[list[Box]], float] | None = None) -> dict:
        """템플릿 영역을 이미지들에 더하거나(add) 뺀다(remove) — 한 트랜잭션, 이미지마다 이력(source='bulk', 같은 batch).

        더하기는 이미 같은 좌표의 영역이 있으면 그것은 건너뛰고(masks.merge), 빼기는 템플릿과 좌표가 같은 영역만 뺀다
        (masks.subtract — 손으로 옮긴 영역은 그 이미지의 것이라 남긴다). 박스는 그대로이고, 학습 라벨이 달라지는 손이라
        updated_at 은 새로 찍는다(set_masks 와 같다). test 이미지에도 더한다 — 그 영역은 칠하지 않고 채점에서 뺀다(masks.py,
        2026-11-24 — 그 전에는 서버가 넘긴 blocked 로 test 를 건너뛰었다). 묶음째 되돌리기는 revert_batch(영역도 되돌린다).
        {changed, unchanged, full, missing} 장수와 revs({바꾼 id: [바꾸기 전 편집 버전, 뒤]} — 이미지 보기가 목록의 버전을 맞춘다: 제가 바꾼
        것을 '다른 탭이 바꿨다' 로 보지 않게)를 돌려준다.
        """
        if mode not in ("add", "remove"):
            raise ValueError(f"알 수 없는 적용 방식: {mode}")
        rects = clean_masks(rects)
        out: dict = {"changed": 0, "unchanged": 0, "full": 0, "missing": 0, "revs": {}}
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 읽은 박스·영역으로 쓰는 사이 다른 프로세스가 끼지 않게
            now = _now()
            for image_id in dict.fromkeys(image_ids):          # 같은 id 가 두 번 와도 한 번만
                row = con.execute("SELECT rev FROM images WHERE id=?", (image_id,)).fetchone()
                if row is None:
                    out["missing"] += 1
                    continue
                cur = _read_masks(con, image_id)
                new = merge_masks(cur, rects) if mode == "add" else subtract_masks(cur, rects)
                if same_rects(new, cur):
                    out["unchanged"] += 1
                    continue
                if len(new) > MAX_MASKS:
                    out["full"] += 1
                    continue
                boxes = [Box(**dict(r)) for r in con.execute(
                    "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id", (image_id,))]
                self._replace_boxes(con, image_id, boxes, source="bulk", batch=batch, masks=new)
                if score is not None:          # 덮이거나 풀린 박스로 검수 우선순위를 다시(_score_now)
                    con.execute("UPDATE images SET updated_at=?, uncertainty=? WHERE id=?",
                                (now, _score_now(con, image_id, boxes, score), image_id))
                else:
                    con.execute("UPDATE images SET updated_at=? WHERE id=?", (now, image_id))
                after = con.execute("SELECT rev FROM images WHERE id=?", (image_id,)).fetchone()
                out["revs"][image_id] = [int(row["rev"]), int(after["rev"])]
                out["changed"] += 1
        return out

    def set_boxes(
        self,
        image_id: int,
        boxes: list[Box],
        *,
        uncertainty: float | None = None,
        model_version: str | None = None,
        source: str = "ui",
        batch: str | None = None,
        masks: list | None = None,
    ) -> tuple[int, int]:
        """해당 이미지의 박스를 통째로 교체하고 (바뀌기 전 개수, 바뀐 뒤 개수) 를 돌려준다.

        내용이 달라졌으면 `box_history` 에 전후를 남긴다. **바뀌기 전이 비어 있으면 남기지
        않는다** — 되돌릴 것이 없고, 자동 라벨링이 미라벨 수천 장에 쓰는 몫이 쌓일 뿐이다.
        masks 를 주면 가릴 영역도 같은 트랜잭션에서 그것으로 바꾼다(None 이면 그대로 둔다 — masks.py).
        편집 버전을 견주려면 `set_boxes_rev`.
        """
        n_old, n_new, _ = self.set_boxes_rev(image_id, boxes, uncertainty=uncertainty, model_version=model_version,
                                             source=source, batch=batch, masks=masks)
        return n_old, n_new

    def set_boxes_rev(
        self,
        image_id: int,
        boxes: list[Box],
        *,
        uncertainty: float | None = None,
        model_version: str | None = None,
        source: str = "ui",
        batch: str | None = None,
        masks: list | None = None,
        expect_rev: int | None = None,
        check_classes: bool | Mapping[int, str] = False,
        score: Callable[[list[Box]], float] | None = None,
        status: str | None = None,
        revive_unlabeled: bool = False,
        expect_size: tuple[int, int] | None = None,
    ) -> tuple[int, int, int]:
        """`set_boxes` 와 같고 (바뀌기 전 개수, 뒤 개수, 저장한 뒤의 편집 버전) 을 돌려준다. expect_rev 를 주면 **같은 트랜잭션
        안에서** 지금 편집 버전과 견주어 다르면 아무것도 쓰지 않고 `EditConflict` — 그 사이 다른 탭·작업이 바꿨다(GPT-6.2 Astra 리뷰: 같은 이미지를 연 두 탭이 서로 다른 박스를 더하면 둘 다 저장에 성공하고 나중 탭의 박스만 남았다).
        돌려준 버전을 화면이 다음 저장의 expect_rev 로 쓴다. check_classes 면 같은 트랜잭션 안에서 박스의 클래스 번호가 지금
        목록에 있는지 보고, 없으면 아무것도 쓰지 않고 `UnknownClass` — 검수 서버의 저장·되돌리기. {번호: 이름}(화면이 번호를 고를 때
        든 목록)이면 이름까지 보고 다르면 `ClassesChanged`(아무것도 안 씀 — `_check_classes`). score 를 주면 uncertainty 대신
        같은 트랜잭션에서 쓴 뒤의 가릴 영역으로 다시 매긴다(`_score_now` — 가려져 학습에서 빠지는 박스는 세지 않는다).
        status 를 주면 같은 쓰기에서 상태도 바꾼다 — 박스를 바꾸며 승인을 검수 대기로 돌리는 도구(`tools/import_proposals.py`)가
        expect_rev 와 함께 써, 본 뒤에 휴지통·건너뜀으로 간 장을 되살리지 않는다(상태 바꾸기도 편집 버전을 올린다).
        revive_unlabeled 면 박스가 하나라도 남는 저장에서 그 장이 미라벨이면 같은 쓰기로 검수 대기로 돌린다 — 이력 한 줄 되돌리기(서버
        `restore_history`)가 `revert_batch` 와 같은 규칙을 따르게(박스가 든 미라벨은 다음 자동 라벨링이 덮는다 — 2026-12-18 2차 리뷰 P2-01).
        expect_size((가로, 세로) — 화면이 연 그림의 DB 원시 크기)를 주면 지금 크기와 다를 때 아무것도 쓰지 않고 `FileChanged` — 그새
        그림을 잘라 냈다(편집 버전 충돌보다 먼저 본다: 그 화면은 덮어쓰기를 고를 수 없다 — 4차 전체 리뷰 P1-03)."""
        if status is not None and status not in STATUSES:
            raise ValueError(f"알 수 없는 상태: {status}")
        new = [b for b in boxes if b.is_valid()]
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")           # 견주기와 쓰기 사이에 다른 프로세스가 끼지 않게
            cur = con.execute("SELECT rev, width, height FROM images WHERE id=?", (image_id,)).fetchone()
            if cur is None:
                # 그새 지워졌다(휴지통 비우기·prune) — 전에는 박스가 있으면 FOREIGN KEY 오류(500), 없으면 거짓 성공이었다
                # — 부르는 쪽(서버)이 404 로
                raise LookupError(f"이미지 {image_id} 가 없습니다")
            if expect_size is not None and (int(cur["width"]), int(cur["height"])) != tuple(map(int, expect_size)):
                raise FileChanged(image_id, (int(cur["width"]), int(cur["height"])), int(cur["rev"]))
            if expect_rev is not None and int(cur["rev"]) != int(expect_rev):
                raise EditConflict(image_id, int(cur["rev"]))
            _check_classes(con, (b.cls for b in new), check_classes)
            n_old = self._replace_boxes(con, image_id, new, source=source, batch=batch,
                                        masks=None if masks is None else clean_masks(masks))
            if score is not None:
                uncertainty = _score_now(con, image_id, new, score)
            fields = ["updated_at=?"]
            args: list = [_now()]
            if uncertainty is not None:
                fields.append("uncertainty=?")
                args.append(float(uncertainty))
            if model_version is not None:
                fields.append("model_version=?")
                args.append(model_version)
            if status is not None:
                fields.append("status=?")
                args.append(status)
            elif revive_unlabeled and new:
                fields.append("status=CASE WHEN status='unlabeled' THEN 'pending' ELSE status END")
            args.append(image_id)
            con.execute(f"UPDATE images SET {', '.join(fields)} WHERE id=?", args)
            row = con.execute("SELECT rev FROM images WHERE id=?", (image_id,)).fetchone()
        return n_old, len(new), int(row["rev"]) if row else 0

    def predict_snapshot(self, *, statuses: tuple[str, ...] | None = None, work_batch: int | None = None,
                         ids: list[int] | None = None) -> list[dict]:
        """자동 라벨링의 대상과 **그 순간의** (상태, 편집 버전) — 고르기와 뜨기를 한 읽기 트랜잭션에서 한다(GPT-6.2
        Astra 리뷰: 전에는 작업 배치의 대상 id 를 먼저 고르고 실행이 행을 다시 읽어, 그 사이 승인한 이미지의 승인 상태를 '시작 때
        본 값' 으로 삼고 예측으로 덮었다). [{id, path, status, rev}] — ids 를 주면 그 순서(없는 id 는 빠짐), 아니면 id 순.
        statuses 를 주면 그 상태만, work_batch 를 주면 그 배치만."""
        cond, args = [], []
        if statuses is not None:
            if not statuses:
                return []
            cond.append(f"status IN ({','.join('?' * len(statuses))})")
            args += list(statuses)
        if work_batch is not None:
            cond.append("work_batch=?")
            args.append(int(work_batch))
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        with self.connect() as con:
            con.execute("BEGIN")                     # 여러 질의(ids 를 나눠 읽을 때)도 한 시점으로
            if ids is None:
                rows = con.execute(f"SELECT id, path, status, rev FROM images{where} ORDER BY id", args).fetchall()
                return [dict(r) for r in rows]
            wanted = list(dict.fromkeys(int(i) for i in ids))
            by_id: dict[int, dict] = {}
            for k in range(0, len(wanted), 500):
                chunk = wanted[k:k + 500]
                extra = f"id IN ({','.join('?' * len(chunk))})"
                q = f"SELECT id, path, status, rev FROM images{where}{' AND ' if where else ' WHERE '}{extra}"
                for r in con.execute(q, args + chunk):
                    by_id[int(r["id"])] = dict(r)
        return [by_id[i] for i in wanted if i in by_id]

    def apply_prediction(
        self,
        image_id: int,
        boxes: list[Box],
        *,
        expect: tuple[str, str],
        uncertainty: float,
        model_version: str,
        class_names: Mapping[int, str] | None = None,
    ) -> bool:
        """자동 라벨링 결과로 박스를 바꾸고 검수 대기(pending)로 둔다 — **작업을 시작할 때 본 뒤로 아무도 손대지
        않았을 때만**. expect 는 대상을 고를 때의 (status, rev — 편집 버전, `predict_snapshot`). 지금 값이
        다르면 아무것도 쓰지 않고 False 를 돌려준다. 박스의 클래스 번호가 지금 목록에 없어도 같다(시작할 때 읽은 클래스 목록이
        그새 줄었다 — 서버 안에서는 지우기·목록 바꾸기가 `jobs.idle` 로 막히지만 다른 프로세스의 지우기와는 겹친다, 2026-12-04 다시 리뷰).
        class_names(시작할 때 읽어 모델 번호를 이은 {번호: 이름})를 주면 이름까지 보고 다르면 False — 다른 프로세스가 맨 끝 클래스를
        지우고 같은 번호로 새 클래스를 더했으면 번호만 보는 확인을 지나 예측이 그 새 클래스로 들어갔다(2026-12-07 리뷰).

        자동 라벨링은 수천 장에 몇십 분씩 돈다. 예전에는 시작 때 고른 이미지를 상태를 다시 보지 않고 덮어써서, 그
        사이 사람이 승인·휴지통·직접 수정한 이미지가 예측 박스와 '검수 대기' 로 되돌아갔다. 확인과 쓰기를 한 잠금·한
        트랜잭션에서 해야 그 틈에 끼어드는 저장이 없다. 박스는 `_replace_boxes` 로 바꿔 이력이 남는다.
        2026-11-29 부터 updated_at(초 단위 — 시작한 그 초에 한 번 더 고친 것을 못 가렸다) 대신 편집 버전을 견준다.
        """
        new = [b for b in boxes if b.is_valid()]
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT status, rev FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None or (row["status"], int(row["rev"])) != (expect[0], int(expect[1])):
                return False
            try:                                                 # 그 목록으로 낸 박스를 쓰면 목록 밖 번호·다른 이름이 남는다
                _check_classes(con, (b.cls for b in new), True if class_names is None else class_names)
            except (UnknownClass, ClassesChanged):
                return False
            self._replace_boxes(con, image_id, new, source="predict", batch=None)
            con.execute(
                "UPDATE images SET status='pending', uncertainty=?, model_version=?, updated_at=? WHERE id=?",
                (float(uncertainty), model_version, _now(), image_id),
            )
        return True

    def replace_file(
        self,
        image_id: int,
        path: str,
        width: int,
        height: int,
        boxes: list[Box],
        *,
        expect: tuple[str, str],
        uncertainty: float,
        model_version: str,
        keep_status: bool = False,
        source: str = "predict",
        masks: list | None = None,
        expect_path: str | None = None,
    ) -> bool:
        """같은 이미지 행이 다른 파일(새 경로·크기)을 가리키게 하고 박스를 그 파일 기준으로 바꾼다 — 검수 대기로 둔다
        (VIRAT 장면을 잘라 다시 쓸 때 `tools/import_virat.py --recrop`. id·태그·도메인·카메라는 그대로).

        apply_prediction 처럼 expect(시작 때의 status, updated_at)가 지금과 다르면 아무것도 쓰지 않고 False. 박스는
        `_replace_boxes` 로 바꿔 이전 박스가 이력(source)에 남는다. 파일 쓰기·옛 파일 지우기는 부르는 쪽이 한다(이 함수는 DB 만).
        dhash 는 지운다 — 다음 분할 때 새 파일로 다시 잰다.
        keep_status 면 상태(승인·휴지통 등)를 그대로 둔다 — 잘라 내기만 해서 남는 박스가 사람이 본 그대로일 때
        (2026-11-09 `tools/crop_images.py`, source='crop' — 그 전 이력은 좌표가 달라 서버가 되돌리기를 막는다.
        `tools/mask_images.py` 는 source='mask' — 크기가 같아 그 전 이력도 좌표는 맞는다).
        **가릴 영역이 있는 이미지는 masks(새 그림 기준으로 옮긴 영역)를 함께 줘야 한다** — 안 주면 ValueError(아무것도
        쓰지 않는다). 옛 그림 좌표의 영역이 새 그림의 엉뚱한 자리를 칠하지 않게.
        expect_path 를 주면 경로도 그때와 같아야 한다 — 카메라 키 바꾸기·옮기기·정리는 편집 버전을 올리지 않고 경로만 바꾼다(2026-12-20
        4차 전체 리뷰 P2-01: 그새 옮겨진 장에 옛 폴더의 새 그림 경로를 적었다).
        """
        new = [b for b in boxes if b.is_valid()]
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 확인과 쓰기 사이에 다른 프로세스가 끼지 않게
            row = con.execute("SELECT status, updated_at, rev, path FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None or not _as_expected(row, expect):
                return False
            if expect_path is not None and row["path"] != expect_path:
                return False
            if masks is None and con.execute("SELECT 1 FROM masks WHERE image_id=? LIMIT 1", (image_id,)).fetchone():
                raise ValueError(f"{image_id}: 가릴 영역이 있는 이미지다 — 새 그림 기준으로 옮긴 영역(masks)을 함께 줘야 한다")
            self._replace_boxes(con, image_id, new, source=source, batch=None,
                                masks=None if masks is None else clean_masks(masks))
            con.execute(
                "UPDATE images SET path=?, rel=?, name=?, width=?, height=?, dhash=NULL,"
                + ("" if keep_status else " status='pending',")
                + " uncertainty=?, model_version=?, updated_at=? WHERE id=?",
                (path, self.rel_path(path), Path(path).name, int(width), int(height), float(uncertainty), model_version,
                 _now(), image_id),
            )
        return True

    @staticmethod
    def _replace_boxes(con: sqlite3.Connection, image_id: int, new: list[Box], *,
                       source: str, batch: str | None, masks: list | None = None) -> int:
        """열린 트랜잭션 안에서 박스를 통째로 바꾸고 이력을 남긴다. 바뀌기 전 개수를 돌려준다.

        잠금(_write_lock)은 부르는 쪽이 쥐고 있어야 한다 — 이 안에서 다시 잡으면 멈춘다.
        masks(정리된 영역 목록 — 사각형·다각형, masks.clean)를 주면 가릴 영역도 바꾼다. 영역이 바뀌었으면 박스가 그대로여도
        이력을 남긴다(masks_before·masks_after — 학습 라벨이 달라지는 사람의 손이다). 바뀌기 전이 비어 있어도 남긴다.
        """
        old = con.execute(
            "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id",
            (image_id,),
        ).fetchall()
        same = [_box_key(r) for r in old] == [_box_key(b) for b in new]
        # 빈 이미지의 첫 박스(자동 라벨링·처음 그리기)는 남기지 않는다. 되돌리기(revert — 일괄 수정 묶음, restore — 변경 내역 한 줄)는
        # 비어 있던 장에 박스를 되살려도 남긴다 — 안 남기면 '미라벨로' 묶음을 되돌려도 '취소:' 줄이 없어 변경 기록이 그 묶음을 되돌린
        # 것으로 그리지 않았고(되돌리기 단추가 그대로) 그 장의 변경 내역에도 없었다(2026-12-07). 자르기(crop)는 박스가 하나도 없거나
        # 그대로여도 **늘** 남긴다 — 그 줄이 '여기부터 좌표가 다르다' 는 표시다(`crop_entries`). 안 남기면 자르기 전 박스를 자른 그림에
        # 그대로 되살린다(2026-12-18 외부 리뷰 P1-04)
        boxes_changed = source == "crop" or (not same and (bool(old) or source in ("revert", "restore")))
        old_m = None                          # 영역이 바뀔 때만 (바뀌기 전 영역 목록)
        if masks is not None:
            cur = _read_masks(con, image_id)
            if not same_rects(cur, masks):
                old_m = cur
        if boxes_changed or old_m is not None:
            # 목록은 hist_lists 에 한 번만 — 앞 줄의 '후' 와 같은 '전', 영역만 바꾼 저장의 박스 전후는 같은 #id 다
            con.execute(
                "INSERT INTO box_history(image_id, at, source, batch, before, after,"
                " n_before, n_after, masks_before, masks_after) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (image_id, _now(), source, batch, _hist_put(con, _boxes_json(old)), _hist_put(con, _boxes_json(new)),
                 len(old), len(new),
                 None if old_m is None else _hist_put(con, _masks_json(old_m)),
                 None if old_m is None else _hist_put(con, _masks_json(masks))),
            )
        if not same:                          # 박스가 그대로면(영역만 바꾸는 저장·템플릿 적용) 행을 다시 쓰지 않는다
            con.execute("DELETE FROM boxes WHERE image_id=?", (image_id,))
            con.executemany(
                "INSERT INTO boxes(image_id, cls, cx, cy, w, h, conf, origin)"
                " VALUES (?,?,?,?,?,?,?,?)",
                [(image_id, b.cls, b.cx, b.cy, b.w, b.h, b.conf, b.origin) for b in new],
            )
        if old_m is not None:
            con.execute("DELETE FROM masks WHERE image_id=?", (image_id,))
            con.executemany("INSERT INTO masks(image_id, x1, y1, x2, y2, poly) VALUES (?,?,?,?,?,?)",
                            [(image_id, *row_values(r)) for r in masks])
        return len(old)

    # ------------------------------------------------------- 같은 자리 일괄 수정

    def same_place(
        self, image_id: int, ref: tuple[float, float, float, float], *,
        from_cls: list[int] | None, iou_min: float,
    ) -> dict:
        """같은 묶음(grp)의 **다른** 이미지에서 ref 와 같은 자리의 박스를 찾는다.

        고정 카메라 묶음에서 '같은 차' 를 한꺼번에 고치려는 것이다 — van 박스의 83% 가
        고정 CCTV 한 대의 두 자리에서 나온다. 이미지마다 ref 와 가장 많이 겹치는 박스 하나를
        고르고, IoU 가 iou_min 이상이면 짝으로 본다. from_cls 를 주면 그 클래스만 본다
        (오토바이와 탄 사람처럼 크게 겹치는 다른 객체를 끌어오지 않게).
        """
        with self.connect() as con:
            row = con.execute("SELECT grp FROM images WHERE id=?", (image_id,)).fetchone()
            if row is None:
                raise LookupError("이미지를 찾을 수 없습니다.")
            grp = row["grp"]
            if not grp:
                raise ValueError("이 이미지는 아직 묶음이 정해지지 않았습니다 (다음 학습 때 계산됩니다).")
            sql = ("SELECT b.id, b.image_id, b.cls, b.cx, b.cy, b.w, b.h, i.split, i.status, i.rev"
                   " FROM boxes b JOIN images i ON i.id = b.image_id WHERE i.grp=? AND i.id<>?")
            args: list = [grp, image_id]
            if from_cls:
                sql += f" AND b.cls IN ({','.join('?' * len(from_cls))})"
                args += list(from_cls)
            rows = con.execute(sql, args).fetchall()
            size = con.execute("SELECT COUNT(*) FROM images WHERE grp=?", (grp,)).fetchone()[0]
        best: dict[int, tuple[float, dict]] = {}
        for r in rows:
            v = _iou_xywh(ref, (r["cx"], r["cy"], r["w"], r["h"]))
            if v >= iou_min and v > best.get(r["image_id"], (0.0, None))[0]:
                best[r["image_id"]] = (v, {**dict(r), "iou": v})
        matches = [m for _, m in sorted(best.values(), key=lambda t: t[1]["image_id"])]
        return {"grp": grp, "group_size": int(size), "matches": matches}

    def set_class_bulk(self, box_ids: dict[int, list[int]], to_cls: int, *, batch: str,
                       score: Callable[[list[Box]], float] | None = None,
                       expect: dict[int, tuple] | None = None, to_name: str | None = None,
                       expect_images: dict[int, tuple] | None = None) -> int:
        """{이미지 id: [박스 행 id, ...]} 의 박스 클래스를 한 트랜잭션으로 바꾼다.

        사람이 정한 것이므로 origin='human', conf=NULL 로 둔다(검수 UI 에서 클래스를 바꿀 때와
        같다). 이미지마다 이력(source='bulk', 같은 batch)을 남기므로 묶음째 되돌릴 수 있다.
        바뀐 이미지 수를 돌려준다.

        박스 행 id 는 **그 이미지의 것만** 바꾼다 — 예전에는 `WHERE id=?` 뿐이라 다른 이미지의 박스 id 가
        섞이면 그 이미지가 이력 없이 바뀌었다. score 를 주면 바뀐 이미지의 검수 우선순위(uncertainty)를 새 박스로
        다시 매긴다 — 서버의 `save_boxes` 와 같은 식(scoring)을 서버가 넘긴다(설정값이 서버에 있다).

        expect 를 주면({박스 행 id: (cls, cx, cy, w, h)} — 찾을 때 본 값) **같은 트랜잭션 안에서** 그 박스가 아직 그 이미지에 그 값
        그대로인지 보고, 하나라도 다르면 아무것도 바꾸지 않고 `BulkChanged` (boxes.id 는
        AUTOINCREMENT 가 아니라, 찾은 뒤 다른 탭이 그 박스를 지우고 새 박스를 그리면 같은 id 가 다른 물체에 붙어 그 클래스를 바꿨다).
        to_cls 가 같은 트랜잭션 안에서 클래스 목록에 없으면 아무것도 바꾸지 않고 `UnknownClass`(서버가 번호를
        확인한 뒤 그새 그 클래스를 지웠다). to_name(화면이 받는 클래스를 고를 때 본 이름)을 주면 그 번호의 이름도 보고 다르면
        `ClassesChanged`(그새 지우고 같은 번호로 새 클래스를 더했다 — `_check_classes`).

        expect_images 를 주면({이미지 id: (status, split, rev)} — 찾을 때 본 값) 같은 트랜잭션 안에서 그 이미지가 그대로인지도 보고
        다르면 `BulkChanged` — 찾은 뒤 검수 대기가 승인되거나 train 이 test 로 갔으면 사람이 확인하지 않은 승인·test 라벨을 바꿨다
        (2026-12-20 4차 전체 리뷰 P2-05).
        """
        now = _now()
        changed = 0
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")              # 확인과 쓰기 사이에 다른 프로세스가 끼지 않게
            _check_classes(con, [to_cls], True if to_name is None else {int(to_cls): to_name})
            for image_id, ids in box_ids.items():
                target = set(ids)
                if expect_images is not None and image_id in expect_images:
                    cur = con.execute("SELECT status, split, rev FROM images WHERE id=?", (image_id,)).fetchone()
                    if cur is None or (cur["status"], cur["split"], int(cur["rev"])) != tuple(expect_images[image_id]):
                        raise BulkChanged(f"이미지 {image_id} 의 상태·분할·편집 버전이 찾은 뒤로 바뀌었습니다")
                old = con.execute(
                    "SELECT id, cls, cx, cy, w, h, conf, origin FROM boxes"
                    " WHERE image_id=? ORDER BY id", (image_id,),
                ).fetchall()
                if expect is not None:
                    now_rows = {int(r["id"]): (int(r["cls"]), r["cx"], r["cy"], r["w"], r["h"]) for r in old}
                    gone = [i for i in target if now_rows.get(i) != tuple(expect.get(i, ()))]
                    if gone:
                        raise BulkChanged(f"이미지 {image_id} 의 박스가 찾은 뒤로 바뀌었습니다(박스 행 {gone[:3]})")
                new = [Box(to_cls, r["cx"], r["cy"], r["w"], r["h"], None, "human")
                       if r["id"] in target else
                       Box(r["cls"], r["cx"], r["cy"], r["w"], r["h"], r["conf"], r["origin"])
                       for r in old]
                if [_box_key(r) for r in old] == [_box_key(b) for b in new]:
                    continue
                con.execute(
                    "INSERT INTO box_history(image_id, at, source, batch, before, after,"
                    " n_before, n_after) VALUES (?,?,?,?,?,?,?,?)",
                    (image_id, now, "bulk", batch, _hist_put(con, _boxes_json(old)), _hist_put(con, _boxes_json(new)),
                     len(old), len(new)),
                )
                con.executemany("UPDATE boxes SET cls=?, conf=NULL, origin='human' WHERE id=? AND image_id=?",
                                [(to_cls, i, image_id) for i in target])
                if score is not None:
                    con.execute("UPDATE images SET updated_at=?, uncertainty=? WHERE id=?",
                                (now, _score_now(con, image_id, new, score), image_id))
                else:
                    con.execute("UPDATE images SET updated_at=? WHERE id=?", (now, image_id))
                changed += 1
        return changed

    def revert_batch(self, batch: str, *,
                     score: Callable[[list[Box]], float] | None = None) -> tuple[int, int]:
        """일괄 수정 한 묶음을 되돌린다. (되돌린 이미지 수, 건너뛴 이미지 수)

        **그 뒤에 또 고친 이미지는 건드리지 않는다** — 지금 박스가 일괄 수정 직후와 같을
        때만 그 전으로 돌린다. 그 뒤에 **그림을 잘라 낸** 이미지도 건너뛴다 — 박스를 다 지운 묶음(미라벨로)은 자른 뒤에도 '직후와 같아'
        자르기 전 좌표의 박스가 자른 그림에 되살아났다(한 줄 되돌리기는 서버가 `crop_entries` 로 막는다). 되돌린 것도 이력(source='revert', batch='취소: …')에 남는다.
        되돌릴 박스가 클래스 목록에 없는 번호를 쓰면 아무것도 바꾸지 않고 ValueError — 클래스를 합쳐
        뺀 묶음(tools/merge_class.py, 2026-11-02 van → car)은 그 클래스를 먼저 되살려야 되돌린다.
        score 는 `set_class_bulk` 와 같다 — 되돌린 박스로 uncertainty 를 다시 매긴다.
        가릴 영역도 바꾼 묶음(가릴 영역 템플릿 적용, 2026-11-10 — 이력에 masks_after 가 있음)은 지금 영역도 적용 직후와
        같을 때만 되돌리고, 영역도 그 전으로 돌린다. **영역만 바꾼 줄(박스 전후가 같음)은 박스를 견주지 않고 지금 박스를
        그대로 둔다** — 템플릿을 넣은 뒤 박스를 검수한 이미지도 영역은 되돌릴 수 있어야 한다(test 이미지도 — 2026-11-24 부터
        test 의 영역은 채점에서 뺄 자리라 막지 않는다).
        """
        skipped = 0
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")      # 그 뒤 고친 것을 보는 확인과 되돌리기 사이
            rows = con.execute(
                "SELECT id, image_id, before, after, masks_before, masks_after FROM box_history"
                " WHERE batch=? AND source='bulk' ORDER BY id", (batch,),
            ).fetchall()
            cropped = {int(r[0]): int(r[1]) for r in con.execute(      # {이미지: 마지막 자르기 이력의 id}
                "SELECT image_id, MAX(id) FROM box_history WHERE source='crop'"
                " AND image_id IN (SELECT image_id FROM box_history WHERE batch=? AND source='bulk') GROUP BY image_id", (batch,))}
            bodies = _hist_bodies(con, rows)
            todo = []
            kept: set[int] = set()              # 영역만 되돌리는 장 — 박스는 지금 것 그대로라 아래 클래스 검사에서 뺀다
            for r in rows:
                if cropped.get(int(r["image_id"]), 0) > int(r["id"]):
                    skipped += 1
                    continue
                cur = con.execute(
                    "SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id",
                    (r["image_id"],),
                ).fetchall()
                after = _boxes_from_json(_hist_text(bodies, r["after"]))
                before = _boxes_from_json(_hist_text(bodies, r["before"]))
                if r["masks_after"] is not None and [_box_key(b) for b in before] == [_box_key(b) for b in after]:
                    before = [Box(**dict(b)) for b in cur]      # 영역만 바꾼 줄 — 박스는 지금 것을 그대로 둔다
                    kept.add(r["image_id"])
                elif [_box_key(b) for b in cur] != [_box_key(b) for b in after]:
                    skipped += 1
                    continue
                masks_before = None             # None = 그 묶음에서 영역은 그대로였다 — 되돌릴 때도 건드리지 않는다
                if r["masks_after"] is not None:
                    cur_m = _read_masks(con, r["image_id"])
                    if not same_rects(cur_m, _masks_from_json(_hist_text(bodies, r["masks_after"]))):
                        skipped += 1
                        continue
                    masks_before = _masks_from_json(_hist_text(bodies, r["masks_before"]))
                # 박스를 다 지운 줄(앱에서는 '미라벨로' — unlabel_pending)을 되돌려 박스를 되살리면서 그 장이 아직 미라벨이면 검수
                # 대기로 돌린다 — 박스가 든 미라벨은 사람이 보지 않은 것처럼 남고 다음 자동 라벨링이 덮는다. 다른 상태는 그대로 둔다
                back_to_pending = not after and bool(before) and r["masks_after"] is None
                todo.append((r["image_id"], before, masks_before, back_to_pending))
            known = {c["idx"] for c in con.execute("SELECT idx FROM classes")}
            # 영역만 되돌리는 장의 박스는 바꾸지 않으니 보지 않는다 — 전에는 그 장의 지금 박스에 목록 밖 번호가 하나 있으면(앱 밖에서
            # 쓴 줄 등) 영역 되돌리기 묶음 전체가 이 오류로 멈췄다(2026-12-09 Gemini 묶음 15 P3)
            gone = sorted({b.cls for image_id, before, _m, _p in todo if image_id not in kept for b in before} - known)
            if gone:
                raise ValueError(f"되돌리면 클래스 목록에 없는 {', '.join(map(str, gone))}번 박스가 생깁니다"
                                 " — '클래스 추가' 로 그 클래스를 먼저 되살리세요.")
            for image_id, before, masks_before, back_to_pending in todo:
                self._replace_boxes(con, image_id, before, source="revert", batch=f"취소: {batch}",
                                    masks=masks_before)
                if back_to_pending:
                    con.execute("UPDATE images SET status='pending' WHERE id=? AND status='unlabeled'", (image_id,))
                if score is not None:
                    con.execute("UPDATE images SET updated_at=?, uncertainty=? WHERE id=?",
                                (_now(), _score_now(con, image_id, before, score), image_id))
                else:
                    con.execute("UPDATE images SET updated_at=? WHERE id=?", (_now(), image_id))
        return len(todo), skipped

    # ---------------------------------------------------------------- 변경 이력

    @staticmethod
    def _hist_row(r: sqlite3.Row, bodies: dict[int, str], with_boxes: bool = True) -> dict:
        """이력 한 줄 → 화면·되돌리기가 쓰는 모양. bodies 는 _hist_bodies(그 줄들이 가리키는 목록)."""
        out = {k: r[k] for k in ("id", "image_id", "at", "source", "batch", "n_before", "n_after")}
        keys = r.keys()
        # 가릴 영역의 전후 — 그 저장에서 영역이 바뀌었을 때만 목록, 아니면 None
        for k in ("masks_before", "masks_after"):
            out[k] = _masks_from_json(_hist_text(bodies, r[k])) if k in keys else None
        if with_boxes:
            out["before"] = [b.to_dict() for b in _boxes_from_json(_hist_text(bodies, r["before"]))]
            out["after"] = [b.to_dict() for b in _boxes_from_json(_hist_text(bodies, r["after"]))]
        return out

    def box_history(self, image_id: int, limit: int = 100) -> list[dict]:
        """이미지 한 장의 박스 변경 이력, 최근 것부터."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT * FROM box_history WHERE image_id=? ORDER BY id DESC LIMIT ?",
                (image_id, limit),
            ).fetchall()
            bodies = _hist_bodies(con, rows)
        return [self._hist_row(r, bodies) for r in rows]

    def crop_entries(self, image_id: int) -> list[int]:
        """이 이미지를 잘라 바꾼 이력(source='crop')의 id. 그보다 앞선 이력의 박스는 자르기 전 화면 좌표라
        지금 그림에 되돌리면 어긋난다 (`tools/crop_images.py`)."""
        with self.connect() as con:
            return [int(r[0]) for r in con.execute(
                "SELECT id FROM box_history WHERE image_id=? AND source='crop' ORDER BY id", (image_id,))]

    def history_count(self, image_id: int) -> int:
        with self.connect() as con:
            return int(con.execute("SELECT COUNT(*) FROM box_history WHERE image_id=?",
                                   (image_id,)).fetchone()[0])

    def history_entry(self, entry_id: int) -> dict | None:
        with self.connect() as con:
            r = con.execute("SELECT * FROM box_history WHERE id=?", (entry_id,)).fetchone()
            bodies = _hist_bodies(con, [r]) if r else {}
        return self._hist_row(r, bodies) if r else None

    def recent_history(
        self, *, limit: int = 200, shrunk: bool = False, source: str | None = None,
    ) -> list[dict]:
        """여러 이미지에 걸친 최근 변경. 박스 목록은 빼고 개수·이미지 정보만.

        shrunk=True 면 **박스 수가 줄어든 저장만** — 검수 UI 로 여러 장을 고친 뒤 '혹시
        사라진 박스가 없나' 를 보는 용도다 (09-21 에는 백업과 대조해야 했다).
        """
        where, args = [], []
        if shrunk:
            where.append("h.n_after < h.n_before")
        if source:
            where.append("h.source = ?")
            args.append(source)
        sql = (
            "SELECT h.id, h.image_id, h.at, h.source, h.batch, h.n_before, h.n_after,"
            " i.name, i.status, i.split FROM box_history h JOIN images i ON i.id = h.image_id"
            + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY h.id DESC LIMIT ?"
        )
        with self.connect() as con:
            return [dict(r) for r in con.execute(sql, [*args, limit]).fetchall()]

    def batches(self, limit: int = 30) -> list[dict]:
        """일괄 수정 묶음 목록, 최근 것부터 — **일괄 수정(source 'bulk') `limit` 건**과 그 뒤에 남은 다른 줄(되돌리기 'revert' 등).

        한 묶음은 (batch, source) 한 줄이고, 되돌리면 같은 이름 앞에 '취소: ' 가 붙은 revert 줄이 하나 더 생긴다(화면은 그것으로
        '되돌림' 을 표시한다). 2026-11-16 전에는 두 종류를 함께 `limit` 줄로 잘라서, 되돌린 묶음이 많을수록 화면의 '최근 30건' 에
        일괄 수정이 그만큼 덜 보였다(15건을 되돌렸으면 15건만). 이제 일괄 수정을 `limit` 건 고르고, 그보다 새로운 다른 줄은
        전부 싣는다 — 되돌리기는 늘 그 일괄 수정보다 뒤라서 빠지지 않는다.
        """
        with self.connect() as con:
            rows = con.execute(
                "SELECT batch, source, MIN(at) AS at, COUNT(*) AS images,"
                " MIN(id) AS first_id FROM box_history WHERE batch IS NOT NULL"
                " GROUP BY batch, source ORDER BY first_id DESC"
            ).fetchall()
        out, bulk = [], 0
        for r in rows:
            if r["source"] == "bulk":
                if bulk == limit:
                    break                   # 이보다 오래된 일괄 수정과, 그 사이의 되돌리기는 싣지 않는다
                bulk += 1
            out.append(dict(r))
        return out

    def backup_daily(self, keep: int = 14, now: datetime | None = None) -> Path | None:
        """하루 한 번 DB 를 `<DB 폴더>/backups/` 로 떠 둔다. 그날 것이 있으면 건너뛴다.

        검수 서버가 켤 때와, 켜 둔 채 날이 바뀐 뒤 첫 변경 요청 앞에서 부른다(server._DailyBackup, 2026-11-21 — 전에는
        켤 때만). now 는 그 '지금'(없으면 지금 시각)으로, 날짜와 파일 이름을 정한다. sqlite 의 backup() 이라 다른 서버가
        쓰는 중이어도 일관된 사본이 나온다. **가장 최근 `keep` 개만 남기고 그보다 오래된 사본은 지운다**
        (이 함수가 만든 `backups/<DB 이름>_날짜_시각.db` 만 대상이다 — `_daily_stamp`). keep=0 이면 끈다.
        뜨다 실패하면 아무 파일도 남기지 않는다(`copy_db`, 2026-11-23) — 덜 뜬 파일이 '그날 것' 으로 쳐지지 않게.
        """
        if keep <= 0 or not self.db_path.exists():
            return None
        d = self.db_path.parent / "backups"
        stem = self.db_path.stem
        now = now or datetime.now()
        mine = lambda: sorted(p for p in d.glob("*.db") if _daily_stamp(p.name, stem))       # 이름이 날짜 순이다
        if any(_daily_stamp(p.name, stem).date() == now.date() for p in mine()):
            return None
        dst = copy_db(self.db_path, d / f"{stem}_{now:%Y%m%d_%H%M%S}.db")
        for old in mine()[:-keep]:
            old.unlink()
        return dst

    def health_snapshot(self, *, approved_only: bool = True, tags: bool = True) -> dict:
        """데이터 점검(health.py, 2026-11-15)이 읽는 것을 **한 시점에서** 한 번에: 이미지 줄·박스·가릴 영역·태그 수.

        읽기만 한다. approved_only 면 승인 이미지만, 아니면 휴지통만 뺀다. 여러 SELECT 가 같은 상태를 보게 BEGIN 으로
        읽기 트랜잭션을 연다(WAL — 도는 사이 검수 화면이 저장해도 박스와 이미지 줄이 어긋나지 않는다).
        tags=False 면 태그 수를 세지 않는다(빈 값) — 히트맵만 받을 때는 쓰지 않는다.
        """
        where = "i.status = 'approved'" if approved_only else "i.status != 'trashed'"
        with self.connect() as con:
            con.execute("BEGIN")
            images = [dict(r) for r in con.execute(
                "SELECT i.id, i.width, i.height, i.status, i.split, i.camera, i.domain, i.captured_at, i.grp"
                f" FROM images i WHERE {where} ORDER BY i.id")]
            boxes = [tuple(r) for r in con.execute(
                "SELECT b.image_id, b.cls, b.cx, b.cy, b.w, b.h FROM boxes b JOIN images i ON i.id = b.image_id"
                f" WHERE {where} ORDER BY b.image_id, b.id")]
            # (이미지 id, 영역) — 영역은 masks.py 의 꼴(사각형 튜플·다각형 점 튜플, 2026-11-19)
            masks = [(int(r[0]), from_row(*tuple(r)[1:])) for r in con.execute(
                "SELECT m.image_id, m.x1, m.y1, m.x2, m.y2, m.poly FROM masks m JOIN images i ON i.id = m.image_id"
                f" WHERE {where} ORDER BY m.image_id, m.id")]
            tag_rows: list[dict] = []
            untagged = 0
            if tags:
                tag_rows = [{"id": int(r[0]), "name": r[1], "n": int(r[2])} for r in con.execute(
                    "SELECT t.id, t.name, (SELECT COUNT(*) FROM image_tags it JOIN images i ON i.id = it.image_id"
                    f"  WHERE it.tag_id = t.id AND {where}) FROM tags t ORDER BY t.name COLLATE NOCASE, t.id")]
                untagged = int(con.execute(
                    f"SELECT COUNT(*) FROM images i WHERE {where}"
                    " AND NOT EXISTS (SELECT 1 FROM image_tags t WHERE t.image_id = i.id)").fetchone()[0])
        return {"images": images, "boxes": boxes, "masks": masks, "tags": tag_rows, "untagged": untagged}

    def class_box_counts(self, *, drop_masked: bool = True) -> dict[int, dict[str, int]]:
        """클래스별 박스 수를 이미지 상태별로 센다(휴지통도 센다).

        반환: {클래스인덱스: {"total": n, "approved": n, "pending": n, ..., "masked": n}}

        **가릴 영역이 반 이상 덮은 박스는 total·상태별 수에서 빼고 `masked` 로 따로 센다 (2026-12-03 사용자 요청 — 검수 화면
        클래스 칸의 '전체' 에서 빼 달라).** 판정은 학습 세트·내보내기·데이터 점검과 같은 `masks.drops`(`_masked_out`) — 그
        박스는 라벨 파일에 들어가지 않는다. drop_masked=False 면 DB 의 박스 전부(masked 없음) — 클래스를 지워도 되는지는 이것으로.
        영역이 있는 이미지의 판정은 이미지마다 캐시한다(`_hidden_counts`) — /api/state 가 저장·승인마다 부르는데 그때마다 전부
        재면 그날 DB(453장·영역 2,149개)에서 50~90ms 였고 이미지가 늘면 그만큼 는다.
        """
        with self.connect() as con:
            con.execute("BEGIN")                # 박스·영역·상태를 같은 시점으로 읽는다
            rows = con.execute(
                "SELECT b.cls AS cls, i.status AS status, COUNT(*) AS n"
                " FROM boxes b JOIN images i ON i.id = b.image_id"
                " GROUP BY b.cls, i.status"
            ).fetchall()
            out: dict[int, dict[str, int]] = {}
            for r in rows:
                cls = int(r["cls"])
                bucket = out.setdefault(cls, {"total": 0})
                bucket[r["status"]] = bucket.get(r["status"], 0) + int(r["n"])
                bucket["total"] += int(r["n"])
            hidden = self._hidden_counts(con) if drop_masked else {}
            if not _hidden_fits(out, hidden):
                # 가려진 박스는 위의 GROUP BY 가 센 박스여야 한다 — 아니면 캐시가 낡았다(트리거를 거치지 않은 바꾸기: 앱 밖의 INSERT OR
                # REPLACE 는 지운 줄의 DELETE 트리거를 부르지 않는다 — `_hidden_counts` 의 표시가 줄 수까지 보지만 그것도 비켜 가면).
                # 캐시를 비우고 같은 읽기 시점으로 다시 잰다(전에는 out[cls]·bucket[status] 의 KeyError 로
                # /api/state 가 서버를 다시 켜거나 그 장을 고칠 때까지 늘 500 이었다)
                with self._hidden_lock:
                    self._hidden_cache.clear()
                hidden = self._hidden_counts(con)
        for (cls, status), n in hidden.items():
            bucket = out.get(cls)
            take = min(n, bucket.get(status, 0)) if bucket else 0      # 다시 재면 늘 든다 — 그래도 어긋나면 든 만큼만 뺀다(음수·500 대신)
            if not take:
                continue
            bucket["total"] -= take
            bucket["masked"] = bucket.get("masked", 0) + take
            bucket[status] -= take
            if not bucket[status]:
                del bucket[status]
        return out

    def _hidden_counts(self, con: sqlite3.Connection) -> dict[tuple[int, str], int]:
        """가릴 영역이 반 이상 덮은 박스 수 {(클래스, 이미지 상태): n} — `con` 의 읽기 시점으로(부르는 쪽이 BEGIN).

        영역이 있는 이미지마다 {클래스: 가려진 수} 를 (편집 버전 rev, updated_at, 박스·영역 줄 수) 로 캐시해 바뀐 이미지만 다시 잰다 —
        박스·영역의 행이 바뀌면 트리거가 rev 를 올린다(`_REV_TRIGGERS`). 줄 수는 트리거를 비켜 가는 바꾸기 때문이다 — 앱 밖의 INSERT
        OR REPLACE 로 줄을 다른 이미지로 옮기면 옛 이미지의 줄은 DELETE 트리거 없이 지워져 그 장의 rev 가 그대로였다. 그래도 어긋나면 `class_box_counts` 가 캐시를 비우고 다시 잰다. 상태는 캐시하지 않는다(늘 지금 상태로 더한다).

        **잠금(`_hidden_lock`) 안에서는 캐시를 보고 바꾸기만 하고, 다시 재는 SQL·판정은 잠금 밖에서 한다**(전에는
        다시 재는 동안 다른 /api/state 가 모두 줄을 섰다). 답은 이 읽기 시점에 맞는 값(`have`)으로만 만든다 — 그사이 다른 요청이 캐시에
        더 새 값을 넣어도 섞이지 않는다. 두 요청이 같은 장을 함께 다시 재거나 서로의 값을 덮어도 다음 요청이 (rev, updated_at) 을 다시
        견주니 틀린 값이 남지 않는다(표시 전체 — rev·updated_at·줄 수). 박스·영역 줄은 늘 읽을 수 있다(integrity.py — DB 가 막는다)."""
        imgs = con.execute(
            # updated_at 은 캐시 표시로 같은지만 본다 — 바이트로 읽는다(UTF-8 이 아닌 값이 든 장 하나가 /api/state 를 늘 500 으로
            # 만들었다, 2026-12-04 B1 검증). rev 도 같은지만 본다 — 앱 밖에서 수가 아닌 값을 넣으면 int() 가 /api/state 를 늘 500 으로
            # 만들었다. 박스·영역 줄 수는 트리거를 비켜 가는 REPLACE 때문이다(위, V5[3])
            "SELECT i.id, CAST(i.rev AS BLOB) AS rev, CAST(i.updated_at AS BLOB) AS updated_at, i.status,"
            " (SELECT COUNT(*) FROM boxes b WHERE b.image_id = i.id) AS n_boxes,"
            " (SELECT COUNT(*) FROM masks m WHERE m.image_id = i.id) AS n_masks FROM images i"
            " WHERE EXISTS (SELECT 1 FROM masks m WHERE m.image_id = i.id)").fetchall()
        mark = {int(r["id"]): (r["rev"], r["updated_at"], int(r["n_boxes"]), int(r["n_masks"])) for r in imgs}
        with self._hidden_lock:
            have = {i: self._hidden_cache.get(i) for i in mark}
        stale = [i for i, m in mark.items() if (have[i] or (None,))[0] != m]
        for k in range(0, len(stale), 500):
            part = stale[k:k + 500]
            marks = ",".join("?" * len(part))
            rects: dict[int, list] = {}
            for m in con.execute(f"SELECT image_id, {_MASK_COLS} FROM masks WHERE image_id IN ({marks})"
                                 " ORDER BY image_id, id", part):
                rects.setdefault(int(m["image_id"]), []).append(from_row(m["x1"], m["y1"], m["x2"], m["y2"], m["poly"]))
            per: dict[int, dict[int, int]] = {i: {} for i in part}
            for b in con.execute(f"SELECT id, image_id, cls, cx, cy, w, h FROM boxes WHERE image_id IN ({marks})", part):
                if _masked_out(b, rects):
                    mine = per[int(b["image_id"])]
                    mine[int(b["cls"])] = mine.get(int(b["cls"]), 0) + 1
            for i in part:
                have[i] = (mark[i], per[i])
        with self._hidden_lock:
            cache = self._hidden_cache
            for i in stale:
                cache[i] = have[i]
            for i in [i for i in cache if i not in mark]:       # 영역을 다 지웠거나 지운 이미지
                del cache[i]
        out: dict[tuple[int, str], int] = {}
        for r in imgs:
            for cls, n in have[int(r["id"])][1].items():
                out[(cls, r["status"])] = out.get((cls, r["status"]), 0) + n
        return out

    def class_history_refs(self, cls: int) -> int:
        """변경 이력 줄 가운데 박스 목록(전·후)에 이 클래스 번호의 박스가 든 줄 수 — 클래스를 지우기 전에 알린다.
        지운 뒤 그 줄로 되돌리기는 서버가 막고('지금 없는 클래스 번호'), 나중에 새 클래스를 더하면 그 번호를 이어받아 그 박스가
        새 클래스로 되돌아온다. 같은 목록은 한 번만 읽는다(이력의 목록은 hist_lists 에 한 번만 있다)."""
        with self.connect() as con:
            con.execute("BEGIN")
            rows = con.execute("SELECT before, after FROM box_history").fetchall()
            bodies = _hist_bodies(con, rows)
        has: dict[str, bool] = {}
        n = 0
        for r in rows:
            hit = False
            for v in (r["before"], r["after"]):
                if v is None:
                    continue
                if v not in has:
                    has[v] = any(int(b[0]) == cls for b in json.loads(_hist_text(bodies, v) or "[]"))
                hit = hit or has[v]
            n += hit
        return n

    def remove_last_class(self, index: int, name: str, *, dry_run: bool = False) -> None:
        """맨 끝 클래스를 목록에서 뺀다 (2026-12-03 사용자 요청 — 잘못 더한 빈 클래스 지우기).

        **맨 끝만** — 가운데를 빼면 뒤 번호가 모두 밀려 박스·변경 이력·학습한 가중치가 다른 클래스를 가리킨다(루트 CLAUDE.md
        '클래스 번호는 순서가 전부다', `tools/merge_class.py` 와 같은 규칙). 한 쓰기 트랜잭션 안에서 확인하고 뺀다: 지금 목록의 맨
        끝이 (index, name) 이 아니면 `ClassChanged`, 그 번호 이상을 쓰는 박스가 하나라도 있으면(휴지통·가려진 박스 포함)
        `ClassInUse` — 둘 다 아무것도 바꾸지 않는다. 변경 이력은 건드리지 않는다(`class_history_refs`). 설정 파일·class_map 은
        부르는 쪽(서버)이 본다 — 여기는 DB 만. 번호(idx)에 빈 자리가 있으면 먼저 `ClassNumbering`. dry_run 이면 같은 트랜잭션의 같은
        확인만 하고 지우지 않는다 — 서버의 미리 보기가 이것을 거쳐, 미리 보기는 통과하는데 묻고 난 뒤의 진짜 지우기만 막히는 일이 확인을
        더해도 다시 생기지 않는다(빈 자리가 그랬다)."""
        with _write_lock, self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
            problem = _numbering_problem(rows)
            if problem:
                raise ClassNumbering(problem)
            if not rows or int(rows[-1]["idx"]) != index or rows[-1]["name"] != name or index != len(rows) - 1:
                raise ClassChanged(index, name)
            used = int(con.execute("SELECT COUNT(*) FROM boxes WHERE cls >= ?", (index,)).fetchone()[0])
            if used:
                raise ClassInUse(index, used)
            if dry_run:
                return                          # 미리 보기 — 확인만(빈 트랜잭션은 connect 가 닫는다)
            con.execute("DELETE FROM classes WHERE idx = ?", (index,))

    def boxes_from_class(self, index: int) -> dict[int, int]:
        """그 번호 이상을 쓰는 박스 수 {클래스 번호: n} — `remove_last_class` 가 막는 것과 같은 셈이다(boxes 표 그대로, 휴지통 포함).
        서버의 지우기 미리 보기가 이것으로 묻기 전에 막는다."""
        with self.connect() as con:
            rows = con.execute("SELECT cls, COUNT(*) AS n FROM boxes WHERE cls >= ? GROUP BY cls", (index,)).fetchall()
        return {int(r["cls"]): int(r["n"]) for r in rows}

    def images_with_boxes_from(self, index: int, limit: int = 20, *, below: int | None = None) -> tuple[list[int], int]:
        """그 번호 이상을 쓰는 박스가 든 이미지(휴지통에 든 것도)의 id 를 작은 번호부터 limit 개와, 그런 이미지가 모두 몇 장인지.
        서버의 클래스 지우기가 목록 밖 번호의 박스를 고칠 곳으로 말한다 — 화면의 'id 로 열기' 는 상태를 가리지 않고 연다.
        below 를 주면 그 번호 미만만 — 클래스 더하기·목록 늘리기가 새 번호를 이미 쓰는 박스를 말할 때(그 뒤 번호의 박스는 새 클래스가 가져가지 않는다)."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT DISTINCT image_id AS id FROM boxes WHERE cls >= ? AND (? IS NULL OR cls < ?) ORDER BY image_id",
                (index, below, below)).fetchall()
        ids = [int(r["id"]) for r in rows]
        return ids[:limit], len(ids)

    def adopt_info(self, lo: int, hi: int, limit: int = 20) -> dict:
        """번호 lo 이상 hi 미만(새로 만들 클래스 번호)을 이미 쓰는 박스를 한데 모은 것 — 클래스 더하기·목록 늘리기의 409
        (`server.adopt_reply`)와 시작 모델 바꾸기의 미리 보기(`projects.plan_change`)·바꾸기 전 확인이 같은 셈으로 말하게. 읽기만 한다.
        {"boxes": {번호: n} — `_adopted` 와 같은 셈(휴지통 포함), "total": 그 합, "ids": 그 박스가 든 이미지 id 를 작은 것부터 limit 개,
        "images": 그런 이미지 수}."""
        with self.connect() as con:
            boxes = _adopted(con, lo, hi)
        if not boxes:
            return {"boxes": {}, "total": 0, "ids": [], "images": 0}
        ids, n_img = self.images_with_boxes_from(lo, limit, below=hi)
        return {"boxes": boxes, "total": sum(boxes.values()), "ids": ids, "images": n_img}

    def max_class_id(self) -> int:
        """등록된 박스에서 가장 큰 클래스 ID. 박스가 없으면 -1."""
        with self.connect() as con:
            row = con.execute("SELECT COALESCE(MAX(cls), -1) AS m FROM boxes").fetchone()
        return int(row["m"])

    def count_updated_since(self, when: datetime, *, status: str | None = None) -> int:
        """when 이후에 박스·상태·경로·크기가 바뀐 이미지 수 (updated_at 기준).

        status 를 주면 지금 그 상태인 것만 센다. DB 에서 지운 행은 흔적이 없으므로
        세지 못한다.
        """
        stamp = when.astimezone(timezone.utc).isoformat(timespec="seconds")
        sql, args = "SELECT COUNT(*) AS n FROM images WHERE updated_at > ?", [stamp]
        if status is not None:
            sql += " AND status = ?"
            args.append(status)
        with self.connect() as con:
            row = con.execute(sql, args).fetchone()
        return int(row["n"])

    def known_statuses(self) -> dict[str, str]:
        """이미 등록된 이미지의 경로 -> 검수 상태."""
        with self.connect() as con:
            rows = con.execute("SELECT path, status FROM images").fetchall()
        return {r["path"]: r["status"] for r in rows}

    def ingest_batch(self, items: list[dict], *, adopt: bool = False,
                     check_classes: Mapping[int, str] | None = None, allow_missing: Collection[int] = ()) -> int:
        """새 이미지 + 박스를 한 트랜잭션으로 몰아 넣는다.

        이미지 한 장마다 연결을 새로 여는 방식은 수천 장에서 몇 분씩 걸린다.
        items 각 항목: {path, source, width, height, status, boxes, uncertainty, model_version}
        (+ 있으면 camera, captured_at, work_batch, domain — 새로 넣을 때만 쓰고, 이미 있는 행에는 쓰지 않는다.
        work_batch 는 작업 배치 번호(work_batches.id) — 없는 번호면 FOREIGN KEY 로 통째로 실패한다.
        domain 은 DOMAINS 가운데 하나 — 행과 함께 넣어, 따로 set_domain 을 부르다 실패해 반만 들어가는 일이 없게)

        **adopt — 그림을 미라벨 폴더에 쓴 뒤 넣는 도구용 (GPT-6.2 Astra 리뷰).** 그림을 쓴 뒤 이 함수를 부르기
        전에 폴더 스캔(검수 서버의 스캔·`labeler.py scan` — 다른 프로세스라 서버의 ingest_lock 으로 막을 수 없다)이 그 파일을
        먼저 등록하면, 전에는 아래 `ON CONFLICT DO NOTHING` 으로 박스·상태 없이 '넣었다' 가 됐다. adopt 면 그 행이
        **폴더 스캔이 막 넣은 빈 행**(미라벨·박스·영역 없음)일 때 이 항목의 출처·상태·박스·불확실도·모델 판·카메라·촬영
        시각·도메인으로 채운다(작업 배치는 스캔이 넣은 그대로). 손댄 흔적이 있는 행이면 아무것도 쓰지 않고 IngestConflict.

        **check_classes — 번호를 이을 때 읽은 {번호: 이름}. 박스의 클래스 번호가 쓰는 순간에도 목록에 있고 같은 이름인지 같은
        트랜잭션 안에서 본다**(없으면 `UnknownClass`, 이름이 다르면 `ClassesChanged` — 둘 다 아무것도 쓰지 않는다). 시드 COCO 넣기가 쓴다 — 카테고리 이름을 읽어 둔 목록의 번호로 잇는데, 그 사이
        다른 프로세스(CLI 스캔과 검수 서버)가 맨 끝 클래스를 지우면 그 번호의 박스가 목록 밖에 남아 다음에 더한 클래스가 말없이
        가져갔고, 지우고 새 클래스까지 더했으면 번호만 보는 확인을 지나 그 새 클래스로 승인됐다(같은 서버 안은 class_lock 이 막는다).
        YOLO 시드(.txt)도 같은 확인으로 넣는다(2026-12-18 2차 리뷰 P1-03 — 전에는 스캔이 읽을 때만 목록과 견줘, 그사이 맨 끝 클래스를
        지우고 같은 번호로 새 클래스를 더하면 그 새 클래스로 승인됐다). **allow_missing** 은 아직 목록에 없어도 되는 번호다 — 스캔 뒤
        `discover_classes` 가 설정의 이름으로 쓸 번호(`ingest._seed_class_expect`). 목록이 아예 없는 첫 스캔은 넣은 뒤 목록을 짓는다(확인 없음).
        """
        if not items:
            return 0
        if check_classes is not None and not isinstance(check_classes, Mapping):
            raise TypeError("check_classes 는 {번호: 이름} 이어야 합니다(번호를 이을 때 읽은 목록)")
        for it in items:
            if it.get("domain") is not None and it["domain"] not in DOMAINS:
                raise ValueError(f"알 수 없는 도메인: {it['domain']}")
        now = _now()
        conflicts: list[str] = []
        with _write_lock, self.connect() as con:
            # 처음부터 쓰기 잠금 — 다른 프로세스의 폴더 스캔과 줄을 세운다(_adopt_scanned 의 '빈 행인가' 가 그 사이 바뀌지 않게)
            con.execute("BEGIN IMMEDIATE")
            if check_classes is not None:
                missing, renamed = _class_mismatch(
                    con, {b.cls for it in items for b in it.get("boxes") or () if b.is_valid()}, check_classes)
                # 아직 목록에 없어도 되는 번호 — 스캔 뒤 discover_classes 가 설정의 이름으로 쓸 번호(YOLO 시드의 첫 스캔). 그새 누가 그 번호에
                # 다른 이름을 넣었으면 위에서 renamed 로 걸린다
                missing = [c for c in missing if c not in allow_missing]
                if missing:
                    raise UnknownClass(missing)
                if renamed:
                    raise ClassesChanged(renamed)
            for it in items:
                # 이미 있는 경로면 크기만 맞추고(출처는 그대로 — 12-01) **박스는 넣지 않는다.** 예전에는
                # `ON CONFLICT DO UPDATE` 뒤에 lastrowid 를 썼는데, UPDATE 로 끝나면
                # lastrowid 는 바뀌지 않아 **직전에 넣은 다른 이미지의 id** 가 나온다
                # (sqlite 3.50 에서 확인). 그러면 박스가 엉뚱한 이미지에 붙는다.
                cur = con.execute(
                    "INSERT INTO images"
                    "(path, name, width, height, source, status, uncertainty, model_version, updated_at,"
                    " camera, captured_at, work_batch, rel, domain)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(path) DO NOTHING",
                    (
                        it["path"],
                        Path(it["path"]).name,
                        it["width"],
                        it["height"],
                        it["source"],
                        it.get("status", "unlabeled"),
                        float(it.get("uncertainty", 0.0)),
                        it.get("model_version"),
                        now,
                        it.get("camera"),
                        it.get("captured_at"),
                        it.get("work_batch"),
                        self.rel_path(it["path"]),
                        it.get("domain"),
                    ),
                )
                if cur.rowcount == 0:
                    if adopt:
                        image_id = self._adopt_scanned(con, it, now)
                        if image_id is None:
                            conflicts.append(it["path"])
                            continue
                    else:
                        # 크기만 맞추고 **출처는 그대로 둔다** (리뷰) — 스캔은 아는 경로를 넣지 않으니 여기 오는 것은 스캔이
                        # 목록을 읽은 뒤 가져오기 도구(adopt)가 먼저 넣은 경우뿐이다. 전에는 늦게 끝난 스캔이 그 행의 출처(aihub_mv 등)를
                        # collected 로 덮어, 출처로 가르는 '밖으로 보내지 않는 그림'·AI Hub 판정에서 빠질 수 있었다
                        con.execute(
                            "UPDATE images SET width=?, height=? WHERE path=?",
                            (it["width"], it["height"], it["path"]),
                        )
                        continue
                else:
                    image_id = cur.lastrowid
                boxes = it.get("boxes")
                if boxes:
                    con.executemany(
                        "INSERT INTO boxes(image_id, cls, cx, cy, w, h, conf, origin)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        [
                            (image_id, b.cls, b.cx, b.cy, b.w, b.h, b.conf, b.origin)
                            for b in boxes
                            if b.is_valid()
                        ],
                    )
            if conflicts:
                raise IngestConflict(conflicts)     # with 를 나가며 되돌린다 — 이번 묶음은 한 줄도 안 남는다
        return len(items)

    @staticmethod
    def _adopt_scanned(con: sqlite3.Connection, it: dict, now: str) -> int | None:
        """ingest_batch(adopt=True) 의 한 줄 — 그 경로의 행이 폴더 스캔이 막 넣은 빈 행이면 이 항목으로 채우고 id, 아니면 None.
        같은 트랜잭션(BEGIN IMMEDIATE) 안이라 그 사이 다른 쓰기가 끼지 않는다.

        '막 넣은 빈 행' = 미라벨 · 박스·영역 없음 · 편집 버전 0(라벨·상태를 한 번도 안 바꿈) · 도메인 없음(스캔은 안 정한다) ·
        변경 이력·태그 없음 — 사람이 열어 도메인·태그만 정했거나 박스를 그렸다 지운 행도 손댄 것으로 본다."""
        row = con.execute(
            "SELECT id, status FROM images WHERE path = ? AND rev = 0 AND domain IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM boxes WHERE image_id = images.id)"
            " AND NOT EXISTS (SELECT 1 FROM masks WHERE image_id = images.id)"
            " AND NOT EXISTS (SELECT 1 FROM box_history WHERE image_id = images.id)"
            " AND NOT EXISTS (SELECT 1 FROM image_tags WHERE image_id = images.id)",
            (it["path"],),
        ).fetchone()
        if row is None or row["status"] != "unlabeled":
            return None
        con.execute(
            "UPDATE images SET width=?, height=?, source=?, status=?, uncertainty=?, model_version=?, updated_at=?,"
            " camera=COALESCE(?, camera), captured_at=COALESCE(?, captured_at), domain=COALESCE(?, domain)"
            " WHERE id=?",
            (it["width"], it["height"], it["source"], it.get("status", "unlabeled"), float(it.get("uncertainty", 0.0)),
             it.get("model_version"), now, it.get("camera"), it.get("captured_at"), it.get("domain"), row["id"]),
        )
        return int(row["id"])

    def approved_class_counts(self, *, drop_masked: bool = True) -> list[dict]:
        """분할 계산용: 승인 이미지별
        {id, path, width, height, split, grp, dhash, camera, counts={클래스: 박스 수}}.

        박스가 하나도 없는 배경 이미지도 빠뜨리지 않는다 (LEFT JOIN).
        width·height 는 이름이 숫자뿐인 파일을 묶을 때 쓴다 (grouping.name_series).
        camera 는 같은 카메라를 한 묶음으로 합칠 때 쓴다 (grouping.group_images, 2026-11-03).

        **counts 는 라벨 파일에 실제로 들어가는 박스만 센다.** 가릴 영역이 반 이상 덮은
        박스(`masks.drops` — 학습 세트·내보내기·데이터 점검과 같은 판정)는 DB 에 남아 있어도 뺀다. 전에는 DB 의 박스를
        그대로 세어 계층화가 라벨에 없는 박스로 클래스 비중을 맞췄다 — 그날 DB 는 승인 박스 3,186개 가운데 1,630개가 그런
        박스였고, 사본의 첫 분할에서 val 에 bicycle·scooter 라벨이 하나도 없었다(docs/experiments.md). 영역만 있고 남는
        박스가 없는 이미지는 배경 이미지처럼 counts 가 빈다. drop_masked=False 면 DB 의 박스 전부.
        """
        with self.connect() as con:
            con.execute("BEGIN")                # 박스와 영역을 같은 시점으로 읽는다
            rows = con.execute(
                "SELECT i.id AS id, i.path AS path, i.width AS width, i.height AS height,"
                " i.split AS split, i.grp AS grp, i.camera AS camera, i.dhash AS dhash,"
                " b.cls AS cls, b.cx AS cx, b.cy AS cy, b.w AS w, b.h AS h"
                " FROM images i LEFT JOIN boxes b ON b.image_id = i.id"
                " WHERE i.status='approved' ORDER BY i.id, b.id"
            ).fetchall()
            rects = _approved_masks(con) if drop_masked else {}
        out: dict[int, dict] = {}
        for r in rows:
            it = out.setdefault(
                int(r["id"]),
                {"id": int(r["id"]), "path": r["path"], "width": r["width"],
                 "height": r["height"], "split": r["split"],
                 "grp": r["grp"], "dhash": r["dhash"], "camera": r["camera"], "counts": {}},
            )
            if r["cls"] is not None and not _masked_out(r, rects, key="id"):
                it["counts"][int(r["cls"])] = it["counts"].get(int(r["cls"]), 0) + 1
        return list(out.values())

    def _set_column(self, column: str, pairs: list[tuple[int, str]]) -> None:
        """이미지의 분할 관련 열을 채운다. updated_at 은 건드리지 않는다 — 검수 내용이
        바뀐 게 아니라서, 이어하기의 '바뀐 이미지' 판정에 섞이면 안 된다."""
        if not pairs:
            return
        with _write_lock, self.connect() as con:
            con.executemany(f"UPDATE images SET {column}=? WHERE id=?",
                            [(v, i) for i, v in pairs])

    def set_splits(self, pairs: list[tuple[int, str]]) -> None:
        """{이미지 id: 'train'|'val'|'test'} 배정을 저장한다."""
        self._set_column("split", pairs)

    def set_groups(self, pairs: list[tuple[int, str]]) -> None:
        """같은 장면 묶음 키를 저장한다 (grouping.py)."""
        self._set_column("grp", pairs)

    def unapproved_camera_splits(self) -> dict[str, dict[str, int]]:
        """승인이 아닌데 분할이 남아 있는 이미지의 {카메라: {분할: 장수}} — 승인을 잠시 풀었던 이미지의 분할도 그 카메라의 것이다
        (split.ensure_splits, 2026-11-29 Gemini 리뷰 #6: 카메라의 유일한 승인 이미지를 내린 사이 같은 카메라의 새 이미지가 다른
        분할로 갔고, 다시 승인하면 한 카메라가 train·test 로 갈렸다)."""
        out: dict[str, dict[str, int]] = {}
        with self.connect() as con:
            for r in con.execute("SELECT camera, split, COUNT(*) AS n FROM images WHERE status <> 'approved'"
                                 " AND split IS NOT NULL AND camera IS NOT NULL GROUP BY camera, split"):
                out.setdefault(r["camera"], {})[r["split"]] = int(r["n"])
        return out

    def clear_unapproved_splits(self, keep: Collection[int] | None = None) -> int:
        """승인이 아닌 이미지의 분할·묶음을 비운다(분할 다시 나누기 `--reset` 때) — 남겨 두면 나중에 다시 승인할 때 리셋 전 분할이
        섞였다. 비운 장수.

        keep(다시 나눌 이미지 id — `split.ensure_splits` 가 읽은 승인 이미지)을 주면 상태와 상관없이 **그 밖의 모든 이미지**를 비운다
        (2026-12-19 3차 리뷰 P2-03 — 승인 목록을 읽은 뒤 이 쓰기 전에 승인된 이미지는 다시 나눌 목록에도, '승인 아님' 에도 들지 않아
        리셋 전 분할이 남았다)."""
        with _write_lock, self.connect() as con:
            if keep is None:
                return con.execute("UPDATE images SET split=NULL, grp=NULL WHERE status <> 'approved'"
                                   " AND (split IS NOT NULL OR grp IS NOT NULL)").rowcount
            con.execute("BEGIN IMMEDIATE")
            con.execute("CREATE TEMP TABLE IF NOT EXISTS keep_split_ids (id INTEGER PRIMARY KEY)")
            con.execute("DELETE FROM keep_split_ids")
            con.executemany("INSERT OR IGNORE INTO keep_split_ids (id) VALUES (?)", [(int(i),) for i in keep])
            n = con.execute("UPDATE images SET split=NULL, grp=NULL WHERE (split IS NOT NULL OR grp IS NOT NULL)"
                            " AND id NOT IN (SELECT id FROM keep_split_ids)").rowcount
            con.execute("DELETE FROM keep_split_ids")
            return n

    def set_dhashes(self, pairs: list[tuple[int, str]]) -> None:
        """이미지 dHash 를 저장한다. 한 번 구하면 다시 계산하지 않는다."""
        self._set_column("dhash", pairs)

    def approved_with_boxes(self, statuses: tuple[str, ...] = ("approved",)) -> list[tuple[dict, list[Box]]]:
        """학습 데이터셋 빌드·내보내기용: 승인된 이미지(statuses 를 주면 그 상태들) + 그 박스 전체(이미지마다 `get_boxes` 와 같은
        순서 — 박스 id 순). 연결 하나·질의 둘로 같은 시점을 읽는다(전에는 이미지마다 박스를 따로 물었다)."""
        if not statuses:
            return []
        marks = ",".join("?" * len(statuses))
        with self.connect() as con:
            con.execute("BEGIN")                # 이미지와 박스를 같은 시점으로
            imgs = con.execute(
                f"SELECT * FROM images WHERE status IN ({marks}) ORDER BY id", list(statuses)
            ).fetchall()
            boxes: dict[int, list[Box]] = {}
            for r in con.execute(
                "SELECT b.image_id AS image_id, b.cls AS cls, b.cx AS cx, b.cy AS cy, b.w AS w, b.h AS h,"
                " b.conf AS conf, b.origin AS origin FROM boxes b JOIN images i ON i.id = b.image_id"
                f" WHERE i.status IN ({marks}) ORDER BY b.image_id, b.id",
                list(statuses),
            ):
                d = dict(r)
                boxes.setdefault(int(d.pop("image_id")), []).append(Box(**d))
        return [(dict(im), boxes.get(int(im["id"]), [])) for im in imgs]

    @staticmethod
    def _label_classes(con: sqlite3.Connection, statuses: tuple[str, ...]) -> list[str]:
        """라벨 파일(학습 세트·내보내기)의 `names` 로 쓸 클래스 이름 — 부르는 쪽의 읽기 트랜잭션 안에서 읽는다. 라벨의 번호는 목록의
        **자리**로 읽히니, 번호(idx)에 빈 자리가 있으면 `ClassNumbering`, statuses 의 박스가 목록 밖 번호를 쓰면 `ClassOutside`
        (2026-12-18 외부 리뷰 P1-01 — 전에는 빈 자리 뒤의 클래스가 한 칸씩 당겨진 이름으로, 목록 밖 번호는 이름 없는 채로 나갔다.
        Ultralytics 는 목록 밖 번호가 든 그림을 라벨째 버린다)."""
        rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
        if problem := _numbering_problem(rows):
            raise ClassNumbering("라벨의 클래스 번호가 다른 이름으로 읽히게 되어 만들지 않았습니다 — " + problem)
        if statuses:
            marks = ",".join("?" * len(statuses))
            bad = con.execute(
                f"SELECT b.cls AS cls, b.image_id AS image_id, COUNT(*) AS n FROM boxes b JOIN images i ON i.id = b.image_id"
                f" WHERE i.status IN ({marks}) AND (b.cls < 0 OR b.cls >= ?) GROUP BY b.image_id, b.cls ORDER BY b.image_id, b.cls",
                [*statuses, len(rows)]).fetchall()
            if bad:
                ids = list(dict.fromkeys(int(r["image_id"]) for r in bad))
                nums = ", ".join(map(str, sorted({int(r["cls"]) for r in bad})))
                raise ClassOutside(
                    f"클래스 목록({len(rows)}개)에 없는 번호({nums})를 쓰는 박스가 {sum(int(r['n']) for r in bad)}개 있어 만들지 "
                    f"않았습니다 — 이미지 {len(ids)}장의 id: {', '.join(map(str, ids[:20]))}{' …' if len(ids) > 20 else ''}. 검수 화면의 "
                    "'id 로 열기' 로 열어 클래스를 고치거나 박스를 지운 뒤 다시 하세요.")
        return [str(r["name"]) for r in rows]

    def label_classes(self, statuses: tuple[str, ...] = ("approved",)) -> list[str]:
        """`_label_classes` 를 제 읽기로 — 학습 세트가 분할을 쓰거나 옛 세트를 건드리기 **전에** 미리 본다(라벨에 쓰는 이름은 이것이
        아니라 `approved_snapshot` 이 박스와 함께 읽은 것이다)."""
        with self.connect() as con:
            con.execute("BEGIN")
            return self._label_classes(con, statuses)

    def approved_snapshot(self, statuses: tuple[str, ...] = ("approved",)
                          ) -> tuple[list[tuple[dict, list[Box]]], dict[int, list], list[str]]:
        """(`approved_with_boxes` 의 행·박스, 그 이미지들의 가릴 영역 {id: [영역]}, 라벨에 쓸 클래스 이름) — **한 읽기 트랜잭션에서**
        같은 시점으로(학습 세트가 행·박스와 영역을 따로 읽어, 그 사이 고친 이미지는 옛 박스 + 새 영역으로 들어갔다. 클래스 이름도 —
        목록을 먼저 읽어 두면 그 사이 더한 클래스의 박스가 이름 목록에 없는 번호로 나갔다). 번호가 어긋나면 `_label_classes` 가 멈춘다."""
        marks = ",".join("?" * len(statuses))
        with self.connect() as con:
            con.execute("BEGIN")
            classes = self._label_classes(con, statuses)
            if not statuses:
                return [], {}, classes
            imgs = con.execute(f"SELECT * FROM images WHERE status IN ({marks}) ORDER BY id", list(statuses)).fetchall()
            boxes: dict[int, list[Box]] = {}
            for r in con.execute(
                "SELECT b.image_id AS image_id, b.cls AS cls, b.cx AS cx, b.cy AS cy, b.w AS w, b.h AS h,"
                " b.conf AS conf, b.origin AS origin FROM boxes b JOIN images i ON i.id = b.image_id"
                f" WHERE i.status IN ({marks}) ORDER BY b.image_id, b.id",
                list(statuses),
            ):
                d = dict(r)
                boxes.setdefault(int(d.pop("image_id")), []).append(Box(**d))
            masks: dict[int, list] = {}
            for r in con.execute(
                f"SELECT m.image_id, {', '.join('m.' + c.strip() for c in _MASK_COLS.split(','))} FROM masks m"
                f" JOIN images i ON i.id = m.image_id WHERE i.status IN ({marks}) ORDER BY m.image_id, m.id",
                list(statuses),
            ):
                masks.setdefault(int(r[0]), []).append(from_row(*tuple(r)[1:]))
        return [(dict(im), boxes.get(int(im["id"]), [])) for im in imgs], masks, classes
