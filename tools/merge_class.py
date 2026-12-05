"""맨 끝 클래스를 다른 클래스에 합친다 — 박스를 옮기고 그 클래스를 목록에서 뺀다 (2026-11-02, van → car).

**맨 끝 클래스만 합친다.** 중간 번호를 빼면 뒤 번호가 모두 밀려 박스·변경 이력·학습한 가중치가 다른
클래스를 가리키게 된다(CLAUDE.md '클래스 번호는 순서가 전부다').

**config.yaml 의 classes 에서 먼저 뺄 것.** 남아 있으면 다음 scan 이 그 클래스를 DB 에 되살린다
(`ingest.discover_classes`). 그래서 config 의 목록이 'DB 목록에서 합칠 클래스만 뺀 것' 이 아니면 멈춘다.

**박스는 클래스만 바꾼다** — 신뢰도·origin 은 그대로 둔다. 검수 UI 의 일괄 수정(`set_class_bulk`)은 사람이
고른 것으로 보고 origin='human' 으로 바꾸는데, 검수 대기인 O365 박스까지 사람이 본 것처럼 되면 안 된다.
이미지마다 box_history 에 전후를 남긴다(source='bulk', batch='클래스 합침: <원래> → <합칠 곳> <시각>').

**되돌리기.** 떠 둔 DB(`labeling.db.bak_merge_<시각>`)로 바꾸는 것이 가장 확실하다. 그 뒤에 고친 것을
살려야 하면, 검수 UI '클래스 추가' 로 그 이름을 맨 끝에 다시 넣고 '변경 기록' 에서 그 묶음을 되돌린다
(그 뒤 다시 고친 이미지는 건너뛴다).

**클래스 번호가 정수가 아닌 박스(앱 밖에서 쓴 2.5·'car'·BLOB)가 합칠 이미지에 있으면 멈춘다** (2026-12-05 0937f1a 독립 검증
rv-docs-1). 합치기는 옮길 박스가 든 이미지(상태 무관)의 박스를 모두 다시 쓰는데(`Store._replace_boxes`), 그 번호는 바르게 다시 쓰지
못한다 — 전에는 글자·BLOB 이 DB 를 뜬 뒤 `_box_key` 의 int() 에서 ValueError traceback 으로 죽어 합치기 전체가 되돌려졌고(사본만 남았다),
2.5 는 int() 로 2 로 견주며 그대로 다시 썼다. 이제 보기는 `[경고]`(박스 수·이미지 id·찾는 SQL)로 알리고, `--apply` 는 DB 를 뜨기
전에 합치지 않고(박스·클래스 그대로) 멈춘다. 쓰기 트랜잭션 안에서도 한 번 더 본다(그새 쓴 줄 — 그때는 떠 둔 사본이 남고 박스·
클래스는 그대로). **다른 이미지의 그런 박스는 막지 않는다** — 합치기가 다시 쓰지 않고, 데이터 점검('눈여겨볼 것')이 따로 알린다.
(서버의 맨 끝 클래스 지우기는 글자·BLOB 번호로는 막지 않고 지우는 번호 이상의 실수 번호로는 막는다 — store `_NUMERIC_CLS`. 이
도구는 전처럼 그 확인을 하지 않는다 — 목록 밖 정수 번호도 같다.)

검수 서버는 끄고 돌릴 것 — 열려 있던 화면은 새로 고쳐야 새 클래스 목록을 받는다.

    python tools/merge_class.py van car            # 무엇이 바뀌는지 보여만 준다 (DB 를 건드리지 않음)
    python tools/merge_class.py van car --apply    # DB 를 떠 두고 합친다
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트

from autolabel.config import Config  # noqa: E402
from autolabel.ingest import classes_problem, config_classes  # noqa: E402
from autolabel.store import Store, _iou_xywh, _now, _write_lock, copy_db, free_backup_path  # noqa: E402
from autolabel.yolo_io import ODD_CLASS_SQL, Box, is_class_number  # noqa: E402

OVERLAP = 0.85   # 합친 뒤 같은 자리에 겹치는 박스 — label_qa 의 duplicate 와 같은 기준


def odd_boxes(con: sqlite3.Connection, images) -> dict[int, int]:
    """images(합치기가 박스를 다시 쓸 이미지) 가운데 클래스 번호가 정수가 아닌 박스가 든 것 — {이미지 id: 그 박스 수}. 조건은
    `ODD_CLASS_SQL` 과 같다(`typeof(cls) <> 'integer'`). 2026-12-05 0937f1a 독립 검증 rv-docs-1(머리말)."""
    chosen = set(images)
    return {int(r[0]): int(r[1]) for r in con.execute(
        "SELECT image_id, COUNT(*) FROM boxes WHERE typeof(cls) <> 'integer' GROUP BY image_id") if r[0] in chosen}


def odd_why(odd: dict[int, int], then: str) -> str:
    """odd(`odd_boxes`) 때문에 합치지 않는다는 글 — 박스 수·이미지 id(앞의 20장, 넘으면 '외 N장')·찾는 SQL(`yolo_io.odd_class_why` 와
    같은 꼴)."""
    ids = sorted(odd)
    more = f" 외 {len(ids) - 20}장" if len(ids) > 20 else ""
    return (f"합칠 이미지에 클래스 번호가 정수가 아닌 박스가 {sum(odd.values())}개 있어 합치지 않습니다 — 앱 밖(sqlite3 등)에서 쓴 줄"
            f"(정수가 아닌 실수·글자·BLOB)인데, 합치기는 그 이미지의 박스를 모두 다시 쓰고 이런 번호는 바르게 다시 쓰지 못합니다(합치면 "
            f"글자·BLOB 은 쓰다가 멈추고, 실수는 옮길 박스로 보지 않은 채 그대로 남습니다). 그 박스가 든 이미지 {len(ids)}장의 id: "
            f"{', '.join(map(str, ids[:20]))}{more}. 검수 서버를 끈 뒤 sqlite3 로 \"{ODD_CLASS_SQL}\" 로 찾아 정수 번호로 고치거나 지운 "
            f"뒤에 {then}")


def approved_counts(store: Store, names: list[str]) -> dict[str, int]:
    with store.connect() as con:
        rows = con.execute("SELECT b.cls, COUNT(*) FROM boxes b JOIN images i ON i.id = b.image_id"
                           " WHERE i.status = 'approved' GROUP BY b.cls ORDER BY b.cls").fetchall()
    out: dict[str, int] = {}
    for c, n in rows:
        # 클래스 번호가 정수가 아닌 박스(앱 밖에서 쓴 2.5·'car')는 한 칸에 모은다 — 2026-12-05 5935117 독립 검증 x-1: 전에는
        # names[2.5]·'car' < 정수 의 TypeError 로 보기만 하는 것부터 멈췄다
        # 음수(-1)는 names[-1] 로 맨 끝 클래스로 셌다(2026-12-06 ef1a63c 재검증 C) — 목록 안의 번호만 이름으로
        key = (names[c] if 0 <= c < len(names) else f"cls_{c}") if is_class_number(c) else "정수가 아닌 번호"
        out[key] = out.get(key, 0) + n
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", help="합쳐서 없앨 클래스 (목록 맨 끝이어야 한다)")
    ap.add_argument("dst", help="합칠 곳")
    ap.add_argument("--config", help="설정 파일 (기본: 저장소의 config.yaml)")
    ap.add_argument("--apply", action="store_true", help="실제로 DB 를 바꾼다 (먼저 DB 를 떠 둔다)")
    args = ap.parse_args()

    cfg = Config.load(args.config)
    if args.apply:
        store = Store(cfg.db)
    else:
        # 보기만이면 실제 DB 를 Store 로 열지 않는다 — 열면 열·표 더하기·경로 다시 찾기가 돌아 DB 를 바꿀 수 있다(2026-11-29, Gemini
        # 리뷰). 읽기 전용으로 연 사본에서 센다
        tmp = tempfile.TemporaryDirectory(prefix="merge_class_")
        copy = Path(tmp.name) / "labeling.db"
        src = sqlite3.connect(f"{Path(cfg.db).resolve().as_uri()}?mode=ro", uri=True)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        store = Store(copy)
    names = store.get_classes()
    for n in (args.src, args.dst):
        if n not in names:
            sys.exit(f"DB 에 '{n}' 클래스가 없습니다: {names}")
    si, di = names.index(args.src), names.index(args.dst)
    if si == di:
        sys.exit("같은 클래스입니다.")
    if si != len(names) - 1:
        sys.exit(f"'{args.src}' 는 {si}번이라 맨 끝({len(names) - 1}번)이 아닙니다 — 빼면 뒤 번호가 밀립니다.")
    keep = names[:-1]
    conf = config_classes(cfg)          # 이름 목록이 아니면 None(3988424 독립 검증 seed-6 — 전에는 숫자면 TypeError 로 죽었다)
    if conf is None:
        sys.exit(f"{classes_problem(cfg)} — 고친 뒤(classes 를 {keep} 로) 다시 돌리세요.")
    if conf != keep:
        sys.exit(f"config.yaml 의 classes 를 먼저 {keep} 로 고치세요 — 지금은 {cfg.get('classes')}."
                 " 남겨 두면 다음 scan 이 되살립니다.")

    with store.connect() as con:
        rows = con.execute(
            "SELECT b.image_id, b.cls, b.cx, b.cy, b.w, b.h, b.origin, i.status FROM boxes b"
            " JOIN images i ON i.id = b.image_id WHERE b.cls IN (?, ?)", (si, di)).fetchall()
        moving = [r for r in rows if r["cls"] == si]
        images = sorted({r["image_id"] for r in moving})
        odd = odd_boxes(con, images)        # 합치기가 다시 쓸 박스에 정수가 아닌 번호 — 보기·--apply 둘 다 알린다(머리말)
        # 이미지 행이 없는 src 박스 — 합치기는 이미지째 다시 써서 못 옮기니, 전에는 사본을 뜬 뒤 '남아 되돌렸습니다' 로 멈췄다
        # (2026-12-06 ef1a63c 재검증 B). 보기·--apply 둘 다 알리고 --apply 는 뜨기 전에 멈춘다
        orphans = [r[0] for r in con.execute("SELECT id FROM boxes WHERE cls=? AND image_id NOT IN (SELECT id FROM images)"
                                             " ORDER BY id", (si,))]
    # 합친 뒤 같은 자리에 dst 가 둘이 되는 곳 — 원래 src 박스와 dst 박스가 크게 겹친 것
    staying: dict[int, list] = {}
    for r in rows:
        if r["cls"] == di:
            staying.setdefault(r["image_id"], []).append(r)
    dups = []
    for a in moving:
        for b in staying.get(a["image_id"], []):
            v = _iou_xywh((a["cx"], a["cy"], a["w"], a["h"]), (b["cx"], b["cy"], b["w"], b["h"]))
            if v >= OVERLAP:
                dups.append((a["image_id"], a["status"], round(v, 3)))
    print(f"{args.src}({si}번) → {args.dst}({di}번): 박스 {len(moving):,}개 / 이미지 {len(images):,}장")
    print("  이미지 상태별 박스:", dict(Counter(r["status"] for r in moving)))
    print("  origin 별 박스:", dict(Counter(r["origin"] for r in moving)))
    print(f"  합치면 같은 자리에 {args.dst} 가 둘이 되는 곳 (IoU ≥ {OVERLAP}): {len(dups)}곳", sorted(dups))
    print("  승인 박스 수:", approved_counts(store, names))
    orphan_why = ""
    if orphans:
        more = f" 외 {len(orphans) - 20}개" if len(orphans) > 20 else ""
        orphan_why = (f"이미지 행이 없는 {args.src} 박스 {len(orphans)}개(박스 id {', '.join(map(str, orphans[:20]))}{more} — 앱 밖에서 "
                      f"이미지 행을 지운 흔적)는 합치기가 옮기지 못합니다. 검수 서버를 끈 뒤 sqlite3 로 \"SELECT id, image_id FROM boxes "
                      f"WHERE cls={si} AND image_id NOT IN (SELECT id FROM images)\" 로 찾아 지운 뒤")
    if not args.apply:
        if odd:
            print(f"\n[경고] {odd_why(odd, '--apply 하세요')} (지금 --apply 하면 DB 를 뜨기 전에 멈춥니다)")
        if orphans:
            print(f"\n[경고] {orphan_why} --apply 하세요 (지금 --apply 하면 DB 를 뜨기 전에 멈춥니다)")
        print("\n보기만 했습니다. 바꾸려면 --apply")
        return 0
    if odd:
        # DB 를 뜨기 전에, 아무것도 바꾸지 않고 멈춘다 — 전에는 사본을 뜬 뒤 트랜잭션 안의 _box_key 에서 ValueError traceback 이었다
        # (2026-12-05 0937f1a 독립 검증 rv-docs-1)
        sys.exit(f"{odd_why(odd, '다시 돌리세요')} (합치지 않았고 — 박스·클래스 그대로 — DB 사본도 뜨지 않았습니다)")
    if orphans:
        sys.exit(f"{orphan_why} 다시 돌리세요 (합치지 않았고 — 박스·클래스 그대로 — DB 사본도 뜨지 않았습니다)")

    bak = copy_db(cfg.db, free_backup_path(cfg.db, "merge"))     # 같은 초에 두 번 돌려도 앞 사본을 덮지 않는다(재검증 D)
    stamp = bak.name.split(".bak_merge_", 1)[1]
    print(f"\nDB 를 떠 두었습니다: {bak}")

    batch = f"클래스 합침: {args.src} → {args.dst} {stamp}"
    now = _now()
    with _write_lock, store.connect() as con:
        con.execute("BEGIN IMMEDIATE")      # 아래 확인과 쓰기 사이에 다른 연결이 끼지 않게 처음부터 쓰기 잠금
        late = odd_boxes(con, images)       # 그새(뜨는 사이) 앱 밖에서 쓴 줄 — 아무것도 쓰기 전에 되돌린다(떠 둔 사본은 남는다)
        if late:
            raise RuntimeError(f"{odd_why(late, '다시 돌리세요')} (DB 를 뜬 뒤 그새 생겼습니다 — 합치지 않았고 박스·클래스는 그대로, "
                               f"떠 둔 사본 {bak} 이 남았습니다)")
        for image_id in images:
            old = con.execute("SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id",
                              (image_id,)).fetchall()
            new = [Box(di if r["cls"] == si else r["cls"], r["cx"], r["cy"], r["w"], r["h"], r["conf"], r["origin"])
                   for r in old]
            Store._replace_boxes(con, image_id, new, source="bulk", batch=batch)
            con.execute("UPDATE images SET updated_at=? WHERE id=?", (now, image_id))
        left = con.execute("SELECT COUNT(*) FROM boxes WHERE cls=?", (si,)).fetchone()[0]
        if left:
            raise RuntimeError(f"{args.src} 박스가 {left}개 남아 되돌렸습니다.")
        con.execute("DELETE FROM classes WHERE idx=?", (si,))
    # DB 옆 classes.txt 는 이름을 잃었을 때 되살릴 기록이다 (server.py '클래스 추가' 와 같은 꼴)
    cfg.classes_txt.write_text("\n".join(keep) + "\n", encoding="utf-8")
    print(f"합쳤습니다 — 이미지 {len(images):,}장, 변경 기록 묶음 '{batch}'")
    print("  클래스:", store.get_classes())
    print("  승인 박스 수:", approved_counts(store, keep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
