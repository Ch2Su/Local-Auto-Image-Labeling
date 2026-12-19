"""조건에 맞는 승인 이미지만 골라 **실험용** 학습 세트를 만든다 (사용자 요청 — 11-10 에 보관한 옛 데이터의
CCTV 이미지로 큰 모델·큰 해상도 학습을 재 보려고).

**프로젝트의 DB·데이터와 원본 DB 는 건드리지 않는다.** 원본 DB(보관 폴더의 옛 DB 든 지금 DB 든)를 읽기 전용으로 열어
`<out>/labeling.db` 로 사본을 뜨고, 그 사본에서 고른 이미지만 남긴 뒤 평소 학습과 같은 길(`trainer.build_dataset` — 분할은
DB 에 적힌 그대로, train·val 의 가릴 영역은 회색으로 칠하고 test 는 실제 화면 그대로)로 `<out>/dataset/` 을 쓴다. 고른
이미지에 val 이 한 장도 없으면(그 길은 train 한 장을 val 로 빌린다) **멈춘다** — `--allow-borrowed-val` 일 때만 만들고
`subset_info.json` 에 `val_borrowed`·`val_independent` 를 적는다(2026-12-19 3차 리뷰 P1-05).

**고르는 기준** (전부 AND, 승인 이미지만):
- `--domain`(기본 cctv — `images.domain`, `any` 면 보지 않는다)
- `--drop-classes`(기본 responder cone)의 박스가 **하나라도 있는 이미지는 통째로 뺀다.** 박스만 지우면 그 물체가 라벨 없는
  배경이 된다. 빼는 클래스는 목록의 맨 끝이어야 한다(번호가 순서라 중간을 빼면 남은 번호가 밀린다) — 남은 클래스만
  `data.yaml` 에 들어간다. 안 빼려면 `--drop-classes` 만 적는다.
- `--tag 이름`(하나라도 붙은 이미지만)·`--not-tag 이름`(붙은 이미지는 뺀다) — 여러 번 줄 수 있다

**분할은 원본 DB 의 것을 그대로 쓴다.** 배정 안 된 이미지가 있으면 멈춘다 — 여기서 새로 나누면 원본에서 잰 점수와 견줄
수 없다. `--force-split test` 는 고른 이미지를 전부 test 로 둔 **평가 전용** 세트를 만든다(모델이 본 적 없는 새 데이터를
통째로 재 볼 때. data.yaml 의 train·val 도 같은 폴더를 가리키니 **이 세트로 학습하지 말 것**). 가릴 영역은 평소 test 처럼
**채점에서 뺄 자리**다(2026-11-24 사용자 결정 — src/autolabel/masks.py 'test 의 영역'): 그림은 칠하지 않고, 반 이상 가려진
박스는 라벨에서 빼고, 칠할 자리를 `ignore/test/<이름>.png` 로 남겨 `wsl/eval_test.py` 가 그 자리의 예측을 세지 않는다(그 전에는
칠하지 않으면 박스도 그대로라, 영역이 덮은 물체를 찾은 예측이 전부 헛 박스로 세어졌다). `--paint-masks` 면 그림까지 칠한다
(11-12 의 칠한 세트와 견줄 때만 — 칠한 세트의 점수는 평소 test 점수와 견주지 말 것). 평소 세트의 test 분할도
`trainer.build_dataset` 이 같은 `ignore/` 그림을 남긴다.

**경로.** 옛 DB 는 이미지를 옮기기 전의 절대경로로 들고 있다 — `--path-map "옛 뿌리=새 뿌리"` 로 사본의 경로를 바꾼다.

기본은 보기만 한다. `--apply` 때 `<out>/`(없거나 비어 있어야 한다)에 `labeling.db`·`dataset/`·`subset_info.json` 을 쓰고,
`--tar` 면 `dataset.tar`(Runpod 로 올릴 묶음, 압축 없음)도 만든다.

**멈추면 `<out>` 에 아무것도 남기지 않는다**. 원본 DB 에 앱 밖(sqlite3 등)에서 쓴 꼴의 줄(정수가 아닌 클래스 번호·이미지
행이 없는 박스·못 읽는 가릴 영역 — `autolabel/integrity.py`)이 있으면 열지 않고 멈춘다(고치기는 `labeler.py repair`). 그 뒤 단계에서 멈춰도(파일이 없는 이미지·분할 미배정·`dataset.tar` 를 쓰다 디스크가 참·Ctrl+C 등) 이 호출이 만든 것만
지운다(세트 사본의 읽기 전용 속성도 풀고) — 전에는 `<out>/labeling.db`(사본)를 뜬 뒤에야 멈춰, 원본을 고치고 같은 명령을 다시 돌리면
'이미 파일이 있습니다' 로 막혔다. 그래도 못 지우면(다른 프로그램이 잡은 파일 등) 멈춘 예외에 `[경고]` 를 덧붙인다 — 그때는 같은
`--out` 으로 다시 돌리기 전에 그 폴더를 지울 것.

  .venv\\Scripts\\python.exe tools\\build_subset_dataset.py --source-db <DB> --out <폴더> [--path-map A=B] [--apply] [--tar]
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import sqlite3
import stat
import sys
import tarfile
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))   # tools/ -> 저장소 루트

from autolabel.config import Config  # noqa: E402
from autolabel.integrity import RefusedDB  # noqa: E402
from autolabel.integrity import open_readonly as open_checked  # noqa: E402
from autolabel.masks import IGNORE_DIR, split_boxes, write_ignore, write_masked  # noqa: E402
from autolabel.store import Store, _numbering_problem  # noqa: E402
from autolabel.trainer import build_dataset, unique_stem  # noqa: E402
from autolabel.yolo_io import write_yolo_txt  # noqa: E402

SPLITS = ("train", "val", "test")


def open_readonly(db: Path) -> sqlite3.Connection:
    """원본 DB 를 읽기 전용으로 — 앱 밖에서 쓴 꼴의 줄이 있으면 `DamagedDB`(integrity.py). 줄은 이름으로 읽는다."""
    con = open_checked(db)
    con.row_factory = sqlite3.Row
    return con


def class_names(con: sqlite3.Connection) -> list[str]:
    """클래스 이름(목록의 자리 = 번호). 번호에 빈 자리가 있으면 멈춘다(ValueError) — 아래는 자리를 박스 번호로 쓰는데(뺄 클래스
    `split_classes`·박스 세기), 빈 자리 뒤에서는 둘이 어긋나 다른 클래스의 박스를 빼거나 센다(4차 리뷰: 전에는 사본을 떠 고른 뒤에야
    세트 만들기가 멈췄다). 고치기는 검수 화면·하루 사본으로(`store._numbering_problem` 의 글)."""
    rows = con.execute("SELECT idx, name FROM classes ORDER BY idx").fetchall()
    why = _numbering_problem(rows)
    if why:
        raise ValueError(why)
    return [r[1] for r in rows]


def borrowed_val_note(splits, force_split: str | None) -> str | None:
    """고른 이미지에 val 이 없어 `--apply` 가 train 한 장을 val 로 빌리게 되면 그 알림(보기만에서도 미리 — 4차 리뷰). 평가 전용
    세트(`--force-split test`)는 val 을 쓰지 않는다."""
    if force_split or splits.get("val"):
        return None
    return ("[주의] 고른 이미지에 val 로 배정된 장이 없습니다 — --apply 는 train 한 장을 val 로 빌리게 되어 "
            "--allow-borrowed-val 없이는 멈춥니다(빌린 val 로 고른 best.pt 의 점수는 학습한 그림으로 잰 것이다)")


def split_classes(names: list[str], drop: list[str]) -> tuple[list[str], list[int]]:
    """(남길 클래스 이름, 뺄 클래스 번호). 빼는 클래스는 목록의 맨 끝이어야 한다."""
    missing = [n for n in drop if n not in names]
    if missing:
        raise ValueError(f"클래스 목록에 없는 이름: {', '.join(missing)} (목록: {', '.join(names)})")
    idx = sorted(names.index(n) for n in dict.fromkeys(drop))
    keep = len(names) - len(idx)
    if idx != list(range(keep, len(names))):
        raise ValueError("빼는 클래스는 목록의 맨 끝이어야 합니다 — 중간을 빼면 남은 클래스 번호가 밀립니다 "
                         f"(목록: {', '.join(names)} / 빼려는 것: {', '.join(drop)})")
    return names[:keep], idx


def select_ids(con: sqlite3.Connection, *, domain: str = "cctv", drop_cls: list[int] = (),
               tags: list[str] = (), not_tags: list[str] = ()) -> list[int]:
    """기준에 맞는 승인 이미지 id (id 순)."""
    sql = "SELECT i.id FROM images i WHERE i.status='approved'"
    args: list = []
    if domain != "any":
        sql += " AND i.domain=?"
        args.append(domain)
    if drop_cls:
        sql += (" AND NOT EXISTS (SELECT 1 FROM boxes b WHERE b.image_id=i.id"
                f" AND b.cls IN ({','.join('?' * len(drop_cls))}))")
        args += list(drop_cls)
    tagged = ("EXISTS (SELECT 1 FROM image_tags it JOIN tags t ON t.id=it.tag_id"
              " WHERE it.image_id=i.id AND t.name IN ({}))")
    if tags:
        sql += " AND " + tagged.format(",".join("?" * len(tags)))
        args += list(tags)
    if not_tags:
        sql += " AND NOT " + tagged.format(",".join("?" * len(not_tags)))
        args += list(not_tags)
    return [int(r[0]) for r in con.execute(sql + " ORDER BY i.id", args)]


def map_path(path: str, path_map: list[tuple[str, str]]) -> str:
    for old, new in path_map:
        if path.startswith(old):
            return new + path[len(old):]
    return path


def survey(con: sqlite3.Connection, ids: list[int], names: list[str], path_map: list[tuple[str, str]]) -> dict:
    """고른 이미지의 분할·클래스별 박스·가릴 영역·없는 파일을 센다(읽기만)."""
    out = {"images": len(ids), "splits": collections.Counter(), "boxes": collections.Counter(),
           "masked": 0, "missing": [], "no_group": 0}
    chosen = set(ids)
    for r in con.execute("SELECT id, path, split, grp FROM images"):
        if r["id"] in chosen:
            out["splits"][r["split"] or "(미배정)"] += 1
            out["no_group"] += r["grp"] is None
            if not Path(map_path(r["path"], path_map)).exists():
                out["missing"].append(r["path"])
    for r in con.execute("SELECT image_id, cls FROM boxes"):
        if r["image_id"] in chosen:
            # 음수(-1)는 names[-1] 로 맨 끝 클래스로 셌다 — 목록 안의 번호만 이름으로
            out["boxes"][names[r["cls"]] if 0 <= r["cls"] < len(names) else f"cls_{r['cls']}"] += 1
    out["masked"] = len({r[0] for r in con.execute("SELECT DISTINCT image_id FROM masks")} & chosen)
    return out


def describe(info: dict) -> str:
    lines = [f"고른 이미지 {info['images']:,}장 — "
             + ", ".join(f"{s} {info['splits'][s]:,}" for s in (*SPLITS, "(미배정)") if info["splits"].get(s)),
             f"박스 {sum(info['boxes'].values()):,}개 — "
             + ", ".join(f"{k} {v:,}" for k, v in sorted(info["boxes"].items(), key=lambda t: -t[1])),
             f"가릴 영역이 있는 이미지 {info['masked']}장"]
    if info["missing"]:
        lines.append(f"[경고] 파일이 없는 이미지 {len(info['missing'])}장 (예: {info['missing'][0]}) — --path-map 을 볼 것")
    return "\n".join(lines)


def write_test_only(store: Store, root: Path, *, paint_masks: bool = False) -> dict:
    """고른 이미지를 전부 test 로. 가릴 영역은 채점에서 뺄 자리다(머리말) — 반 이상 가려진 박스는 라벨에서 빼고 칠할 자리를
    ignore/test/ 그림으로 남긴다. 그림은 원본 그대로이고, paint_masks 면 학습 세트처럼 칠한다(ignore 그림도 남긴다).
    이름은 `trainer.build_dataset` 과 같은 꼴·같은 함수(`trainer.unique_stem` — `<이름>__<경로 sha1 8자>`, 겹치면 해시를 다시 낸다)."""
    records, masks, names = store.approved_snapshot()      # 한 시점으로 — 클래스 번호가 어긋나면 여기서 멈춘다
    n = boxes_n = masked = dropped_n = 0
    used: set[str] = set()
    for row, boxes in records:
        src = Path(row["path"])
        # 이름·해시 앞 8자리가 같은 두 그림이 한 파일로 가 한쪽 라벨로 채점되지 않게(Gemini 2차 리뷰 — 전에는 이름을 여기서 따로 지어
        # build_dataset 의 겹침 처리(2차 리뷰 P2-09)를 거치지 않았다)
        stem = unique_stem(src, used)
        rects = masks.get(row["id"])
        if rects:
            boxes, dropped = split_boxes(boxes, rects)
            write_ignore(src, root / IGNORE_DIR / "test" / f"{stem}.png", rects)
            masked += 1
            dropped_n += len(dropped)
        if rects and paint_masks:
            write_masked(src, root / "images" / "test" / f"{stem}.jpg", rects)
        else:
            dst = root / "images" / "test" / f"{stem}{src.suffix}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        write_yolo_txt(root / "labels" / "test" / f"{stem}.txt", boxes)
        n += 1
        boxes_n += len(boxes)
    # Ultralytics 는 data.yaml 에 train·val 이 없으면 받지 않는다 — 같은 폴더를 가리키게 둔다(평가 전용)
    spec = {"path": str(root), "train": "images/test", "val": "images/test", "test": "images/test",
            "names": {i: name for i, name in enumerate(names)}}
    # width — 빈칸이 든 긴 path 를 두 줄로 접지 않게(trainer.build_dataset 와 같다 — wsl/sync_dataset.sh 는 `path:` 한 줄만 바꾼다)
    (root / "data.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=10_000),
                                    encoding="utf-8")
    return {"test": n, "boxes": boxes_n, "masked": masked, "mask_dropped": dropped_n}


def build(source_db: Path, out: Path, *, domain: str = "cctv", drop_classes: list[str] = ("responder", "cone"),
          tags: list[str] = (), not_tags: list[str] = (), path_map: list[tuple[str, str]] = (),
          force_split: str | None = None, paint_masks: bool = False, tar: bool = False,
          config: Path | None = None, allow_borrowed_val: bool = False) -> dict:
    """사본을 떠 고르고 `<out>/dataset` 을 쓴다. 쓴 것의 요약(dict)을 돌려준다 — `<out>/subset_info.json` 과 같다.

    멈출 때는 `<out>` 에 아무것도 남기지 않는다(머리말): 인자·`<out>`·원본 DB 손상 확인은 `<out>` 을
    만들기 전에(원본 DB 는 읽기만) 하고, 그 뒤에 멈추면 이 호출이 만든 것만 지운다(`_undo_out` — 못 지우면 예외에 경고를 덧붙인다) —
    원본을 고친 뒤 같은 `<out>` 으로 다시 돌릴 수 있게."""
    source_db, out = Path(source_db).resolve(), Path(out).resolve()
    # 고르는 기준은 여기서 한 번만 목록으로 — 아래 확인과 _build 가 같은 목록을 본다. 한 번만
    # 도는 반복자를 주면 확인이 그것을 다 써 버려, _build 가 아무 클래스도 빼지 않은 세트를 말없이 만들었다
    drop_classes, tags, not_tags = list(drop_classes), list(tags), list(not_tags)
    # 인자 확인도 <out> 을 만들기 전에 — 전에는 사본을 뜨고 클래스 목록까지 바꾼 뒤에 봤다(F1)
    if paint_masks and not force_split:
        raise ValueError("--paint-masks 는 --force-split test 와 함께만 씁니다(평소 세트는 train·val 만 칠한다)")
    if force_split and force_split != "test":
        raise ValueError("--force-split 은 test 만 됩니다(평가 전용 세트)")
    if out.exists() and any(out.iterdir()):
        raise RuntimeError(f"{out} 에 이미 파일이 있습니다 — 없는 폴더나 빈 폴더를 줄 것(덮어쓰지 않는다)")
    if out == source_db.parent or source_db.parent in out.parents:
        raise RuntimeError("원본 DB 가 있는 폴더 안에는 쓰지 않습니다 — 다른 자리를 줄 것")
    # 원본 DB 가 앱 밖에서 쓴 꼴의 줄을 들었거나(open_readonly → DamagedDB) 클래스 번호에 빈 자리가 있으면(class_names → ValueError)
    # <out> 을 만들기 전에 멈춘다
    con = open_readonly(source_db)
    try:
        class_names(con)
    finally:
        con.close()
    made = [p for p in (out, *out.parents) if not p.exists()]    # 이 호출이 만드는 폴더(깊은 것부터) — 멈추면 이것만 지운다
    out.mkdir(parents=True, exist_ok=True)
    try:
        return _build(source_db, out, domain=domain, drop_classes=drop_classes, tags=tags, not_tags=not_tags,
                      path_map=path_map, force_split=force_split, paint_masks=paint_masks, tar=tar, config=config,
                      allow_borrowed_val=allow_borrowed_val)
    except BaseException as exc:
        left = _undo_out(out, made)
        if left:
            exc.add_note(f"[경고] {out} 에 이 호출이 쓴 것을 다 지우지 못했습니다({left}) — 같은 --out 으로 다시 돌리기 전에 그 폴더를 "
                         "지울 것")
        raise


def _undo_out(out: Path, made: list[Path]) -> str | None:
    """`build()` 가 `<out>` 을 만든 뒤 멈췄을 때 이 호출이 만든 것만 지운다. made 는 이 호출이 만든 폴더(깊은
    것부터)다 — 맨 앞이 `<out>` 이면 통째로 지우고 그 위에 만든 폴더도 비어 있으면 지운다. 비어 있던 `<out>` 을 받았으면(made 가 빈
    목록) 그 폴더는 두고 안에 생긴 것(전부 이 호출이 쓴 것)만 지운다. 읽기 전용 속성은 풀고 지운다(`_retry_writable`). 다 못 지웠으면
    그 까닭(글)을 돌려준다."""
    try:
        if made:
            shutil.rmtree(out, onexc=_retry_writable)
        else:
            for p in list(out.iterdir()):
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p, onexc=_retry_writable)
                else:
                    try:
                        p.unlink()
                    except PermissionError as exc:
                        _retry_writable(os.unlink, p, exc)
    except OSError as exc:
        return str(exc)
    for p in made[1:]:
        try:
            p.rmdir()                       # 비어 있지 않으면(그새 남이 넣은 것) 거기서 멈춘다 — 다시 돌리는 데는 걸리지 않는다
        except OSError:
            break
    return None


def _retry_writable(func, path, exc: BaseException) -> None:
    """`shutil.rmtree` 의 onexc(`_undo_out` 은 맨 위 파일에도 쓴다) — 지우지 못한 까닭이 권한이면 읽기 전용 속성을 풀고 한 번 더 지운다.
    Windows 는 읽기 전용 파일을 지우지 못하는데, 원본 그림이 읽기 전용이면 세트에 넣는 shutil.copy2(trainer·write_test_only)가 사본에도
    그 속성을 옮긴다. 그래도 안 되면(다른 프로그램이 잡은 파일 등) 그 예외가 올라가 `_undo_out` 이 까닭으로 돌려준다. 전에는 그런 사본에서 지우기가 멈춰 세트가 통째로 남고(경고만 덧붙었다) 같은 --out 으로 다시 돌릴 수
    없었다."""
    if not isinstance(exc, PermissionError) or func not in (os.unlink, os.remove, os.rmdir):
        raise exc
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
    func(path)


def _build(source_db: Path, out: Path, *, domain: str, drop_classes, tags, not_tags, path_map, force_split: str | None,
           paint_masks: bool, tar: bool, config: Path | None, allow_borrowed_val: bool = False) -> dict:
    """`build()` 가 확인을 마치고 `<out>` 을 만든 뒤의 일 — 사본을 떠 고르고 세트를 쓴다."""
    src = open_readonly(source_db)
    dst = sqlite3.connect(out / "labeling.db")
    try:
        src.backup(dst)                                 # 원본은 읽기만 — 사본에서만 고친다
    finally:
        dst.close()
        src.close()

    store = Store(out / "labeling.db")
    keep_names, drop_idx = split_classes(store.get_classes(), list(drop_classes))
    with store.connect() as con:
        ids = select_ids(con, domain=domain, drop_cls=drop_idx, tags=list(tags), not_tags=list(not_tags))
        everything = [int(r[0]) for r in con.execute("SELECT id FROM images")]
    if not ids:
        raise RuntimeError("기준에 맞는 승인 이미지가 없습니다")
    chosen = set(ids)
    store.delete_images([i for i in everything if i not in chosen])
    with store.connect() as con:
        # 미리 보기(map_path)와 같은 규칙으로 — 줄마다 처음 맞는 규칙 하나만. 전에는 규칙마다 UPDATE 를 차례로 돌려 앞 규칙이 바꾼
        # 경로를 뒤 규칙이 또 바꿨고, rel(DB 폴더 기준 상대경로)도 옛 값으로 남았다
        if path_map:
            moved = []
            for r in con.execute("SELECT id, path FROM images").fetchall():
                new = map_path(r["path"], path_map)
                if new != r["path"]:
                    moved.append((new, store.rel_path(new), int(r["id"])))
            con.executemany("UPDATE images SET path=?, rel=? WHERE id=?", moved)
        rows = con.execute("SELECT id, path, split, grp FROM images").fetchall()
    missing = [r["path"] for r in rows if not Path(r["path"]).exists()]
    if missing:
        raise RuntimeError(f"파일이 없는 이미지 {len(missing)}장 (예: {missing[0]}) — --path-map 을 볼 것")
    store.set_classes(keep_names, drop_extra=True)

    if force_split:                                     # 인자(test 만·--paint-masks 는 이것과 함께)는 build() 가 먼저 봤다
        store.set_splits([(i, "test") for i in ids])
        counts = {"train": 0, "val": 0, **write_test_only(store, out / "dataset", paint_masks=paint_masks)}
        extra = {}
    else:
        loose = [r["id"] for r in rows if r["split"] not in SPLITS or r["grp"] is None]
        if loose:
            raise RuntimeError(f"분할이나 묶음이 정해지지 않은 이미지 {len(loose)}장 (예: id {loose[0]}) — 여기서 새로 나누면 "
                               "원본과 어긋납니다. 원본에서 먼저 나누거나 --force-split test 로 평가 전용 세트를 만들 것")
        raw = yaml.safe_load((config or ROOT / "config.yaml").read_text(encoding="utf-8"))
        cameras = source_db.parent / "cameras.yaml"     # 카메라가 적힌 이미지가 있으면 분할이 등록 파일을 읽는다
        raw["data"].update({"db": str(out / "labeling.db"), "dataset": str(out / "dataset"),
                            "cameras": str(cameras if cameras.exists() else out / "cameras.yaml")})
        raw.setdefault("train", {})["hardlink_images"] = False
        raw["classes"] = keep_names
        before = {r["id"]: r["split"] for r in rows}
        report = build_dataset(Config(raw, ROOT / "config.yaml"), store)
        with store.connect() as con:
            after = {int(r["id"]): r["split"] for r in con.execute("SELECT id, split FROM images")}
        if after != before or report.missing:
            raise RuntimeError("세트를 만드는 사이 분할이 바뀌었거나 빠진 이미지가 있습니다 — 결과를 쓰지 말 것")
        # 고른 이미지에 val 이 없으면 build_dataset 이 train 한 장을 val 로 빌린다(첫 학습용) — 그 val 점수는 학습한 그림이라
        # pod 로 보내면 검증을 부풀린다. 전에는 요약에도 말하지 않았다(2026-12-19 3차 리뷰 P1-05). 옵션을 줄 때만 만든다
        if report.val_borrowed and not allow_borrowed_val:
            raise RuntimeError("고른 이미지에 val 이 한 장도 없어 train 한 장을 val 로 빌리게 됩니다 — 그 val 점수는 학습한 그림이라 "
                               "만들지 않았습니다. 고르는 조건(--domain·--tag·--drop-classes)을 바꾸거나, 알고 쓰려면 "
                               "--allow-borrowed-val 을 줄 것")
        counts = {"train": report.train, "val": report.val, "test": report.test, "boxes": report.boxes,
                  "val_borrowed": report.val_borrowed, "val_independent": report.val - int(report.val_borrowed)}
        extra = {"masked": report.masked, "mask_dropped": report.mask_dropped, "masked_test": report.masked_test,
                 "per_class": dict(sorted(report.per_class.items()))}

    info = {"made_at": datetime.now().isoformat(timespec="seconds"), "source_db": str(source_db), "out": str(out),
            "criteria": {"status": "approved", "domain": domain, "drop_classes": list(drop_classes), "tags": list(tags),
                         "not_tags": list(not_tags), "force_split": force_split, "paint_masks": paint_masks},
            "classes": keep_names, **counts, **extra}
    if tar:
        with tarfile.open(out / "dataset.tar", "w") as tf:
            tf.add(out / "dataset", arcname="dataset")
        info["tar_bytes"] = (out / "dataset.tar").stat().st_size
    (out / "subset_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source-db", required=True, type=Path, help="원본 DB (읽기 전용으로 연다)")
    ap.add_argument("--out", required=True, type=Path, help="쓸 폴더 — 없거나 비어 있어야 한다")
    ap.add_argument("--domain", default="cctv", help="images.domain (기본 cctv, any 면 보지 않는다)")
    ap.add_argument("--drop-classes", nargs="*", default=["responder", "cone"],
                    help="이 클래스의 박스가 있는 이미지는 빼고 클래스 목록에서도 뺀다 (기본 responder cone)")
    ap.add_argument("--tag", action="append", default=[], help="이 태그가 하나라도 붙은 이미지만 (여러 번)")
    ap.add_argument("--not-tag", action="append", default=[], help="이 태그가 붙은 이미지는 뺀다 (여러 번)")
    ap.add_argument("--path-map", action="append", default=[], metavar="옛=새",
                    help="DB 에 적힌 경로의 앞머리를 바꾼다 (옮겨 둔 옛 데이터)")
    ap.add_argument("--force-split", choices=["test"], default=None, help="고른 이미지를 전부 test 로 (평가 전용 세트)")
    ap.add_argument("--paint-masks", action="store_true",
                    help="--force-split test 와 함께: 평가 세트의 그림에도 가릴 영역을 칠한다(기본은 칠하지 않고 채점에서만 뺀다)")
    ap.add_argument("--tar", action="store_true", help="dataset.tar 도 만든다")
    ap.add_argument("--allow-borrowed-val", action="store_true",
                    help="고른 이미지에 val 이 없으면 train 한 장을 val 로 빌려 만든다(그 val 점수는 학습한 그림 — 기본은 멈춤)")
    ap.add_argument("--apply", action="store_true", help="실제로 만든다 (아니면 보기만)")
    args = ap.parse_args()

    path_map = []
    for item in args.path_map:
        old, sep, new = item.partition("=")
        if not sep or not old or not new:
            ap.error(f"--path-map 은 '옛=새' 꼴로: {item}")
        path_map.append((old, new))

    try:
        con = open_readonly(args.source_db)
    except RefusedDB as exc:
        print(f"[중단] {exc}")
        return 1
    try:
        try:
            names = class_names(con)
        except ValueError as exc:                    # 클래스 번호의 빈 자리 — 무엇도 고르기 전에
            print(f"[중단] {exc}")
            return 1
        keep_names, drop_idx = split_classes(names, args.drop_classes)
        everything = select_ids(con, domain=args.domain)
        ids = select_ids(con, domain=args.domain, drop_cls=drop_idx, tags=args.tag, not_tags=args.not_tag)
        info = survey(con, ids, names, path_map)
        only_class = len(everything) - len(select_ids(con, domain=args.domain, drop_cls=drop_idx))
    finally:
        con.close()
    print(f"원본 DB: {args.source_db}")
    print(f"기준: 승인 · domain {args.domain} · 뺄 클래스 {', '.join(args.drop_classes) or '(없음)'}"
          + (f" · 태그 {args.tag}" if args.tag else "") + (f" · 뺄 태그 {args.not_tag}" if args.not_tag else ""))
    print(f"남는 클래스 {len(keep_names)}개: {', '.join(keep_names)}")
    print(f"뺄 클래스의 박스가 있어 빠지는 이미지 {only_class}장")
    print(describe(info))
    note = borrowed_val_note(info["splits"], args.force_split)
    if note and not args.allow_borrowed_val:
        print(note)
    if not args.apply:
        print("\n보기만 했습니다 — 만들려면 --apply")
        return 0
    if info["missing"]:
        print("\n파일이 없는 이미지가 있어 만들지 않았습니다.")
        return 1
    made = build(args.source_db, args.out, domain=args.domain, drop_classes=args.drop_classes, tags=args.tag,
                 not_tags=args.not_tag, path_map=path_map, force_split=args.force_split,
                 paint_masks=args.paint_masks, tar=args.tar, allow_borrowed_val=args.allow_borrowed_val)
    print(f"\n만들었습니다: {args.out}")
    if made.get("val_borrowed"):
        print("  [주의] val 은 train 에서 빌린 한 장뿐이다(독립 val 0장) — 그 세트의 val 점수로 모델을 고르거나 견주지 말 것")
    print(f"  train {made['train']:,} / val {made['val']:,} / test {made['test']:,} (박스 {made['boxes']:,}개)"
          + (f" · 가릴 영역이 있는 이미지 {made['masked']}장, 반 이상 가려져 라벨에서 뺀 박스 {made['mask_dropped']}개"
             if made.get("masked") else ""))
    if made.get("masked") and args.force_split:
        print("  그 자리는 dataset/ignore/test/ 에 그림으로 남겼다 — wsl/eval_test.py 가 그 자리의 예측을 세지 않는다"
              + (" (그림에도 칠했다 — --paint-masks)" if args.paint_masks else ""))
    if made.get("tar_bytes"):
        print(f"  dataset.tar {made['tar_bytes'] / 1e9:.2f} GB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
