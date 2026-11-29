"""Stage 1 I 팔 — 가릴 영역을 칠하지 않은 학습 세트와 영역 박스 파일을 fold 마다 만든다 (2026-11-28, 사용자 'I만 구현·실행').

설계는 docs/ignore-loss.md. 나눔은 Stage 3 크롭 세트의 카메라째 5-fold(`runs/a0b_1128/make_folds.py` 와 같은 그룹·fold):
train = 다른 fold + 차량 크롭이 없는 그룹, **test = 그 fold**(P·I 둘 다 이것으로 잰다 — 칠하지 않고 반 넘게 덮인 라벨은 빼고
`ignore/` 그림), val = 크롭 세트에서 뺀 그룹(11-27 첫 분할의 test 44장 — 학습 중 보기만, 가중치에 안 쓴다).

`trainer.build_dataset` 을 그대로 쓰되 **이 실행에서만 칠하기를 끈다**(`autolabel.trainer.paints` 를 갈아 끼움) — 라벨에서 빼는 규칙
(`masks.drops`)과 파일 이름(`<stem>__<경로 해시>`)은 평소와 같다. 그래서 train 라벨은 P 세트(A0b, 칠한 세트)의 train 라벨과 바이트까지
같아야 하고 여기서 견준다. 칠하지 않은 분할은 영역이 있는 그림마다 `ignore/<분할>/<이름>.png` 도 생긴다(test 만 쓴다).

영역 박스: train 그림마다 `ignore_boxes/train/<이름>.txt`(정규화 cx cy w h, 화면 기준 — 라벨과 같은 좌표). 사각형은 그대로, 다각형은
가로 띠 `STRIPS` 개로 잘라(`masks.clip_poly`) 띠마다의 바깥 사각형 — 바깥 사각형 하나보다 무시할 넓이가 덜 는다(늘어난 몫을 센다).
`wsl/train_ignore.py` 가 이것을 클래스 −1 박스로 학습 라벨에 섞는다.

모두 저장소 밖 `C:\\datasets\\ignore_1128\\f<N>\\`. 실제 DB 는 읽기 전용 사본에서 읽는다.

  .venv\\Scripts\\python.exe runs\\ignore_1128\\make_sets.py
"""
import collections
import csv
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "runs" / "a0b_1128"))
import autolabel.trainer as trainer_mod  # noqa: E402
from autolabel import masks as M  # noqa: E402
from autolabel.store import Store  # noqa: E402
from autolabel.yolo_io import Box  # noqa: E402
from build_vehicle_crops import copy_db, groups_of, load_pairs, match_ref, ref_excluded, ref_splits  # noqa: E402
from make_folds import config_for  # noqa: E402

CROPS = Path(r"C:\datasets\vehicle_crops_20261128")
P_SETS = Path(r"C:\datasets\a0b_1128")
OUT = Path(r"C:\datasets\ignore_1128")
STRIPS = 8
WHOLE = Box(0, 0.5, 0.5, 1.0, 1.0)


def region_boxes(m) -> list[tuple[float, float, float, float]]:
    """영역 하나 → 정규화 xyxy 사각형들. 다각형은 가로 띠마다의 바깥 사각형."""
    if not M.is_poly(m):
        return [tuple(float(v) for v in m)]
    x1, y1, x2, y2 = M.bbox(m)
    out = []
    for k in range(STRIPS):
        a, b = y1 + (y2 - y1) * k / STRIPS, y1 + (y2 - y1) * (k + 1) / STRIPS
        piece = M.clip_poly(m, (x1, a, x2, b))
        if len(piece) >= 3:
            xs, ys = [p[0] for p in piece], [p[1] for p in piece]
            if max(xs) > min(xs) and max(ys) > min(ys):
                out.append((min(xs), min(ys), max(xs), max(ys)))
    return out


def stem_of(path: str) -> str:
    """trainer._write_dataset 과 같은 이름."""
    src = Path(path)
    return f"{src.stem}__{hashlib.sha1(str(src).encode('utf-8')).hexdigest()[:8]}"


def main() -> int:
    info = json.loads((CROPS / "crops_info.json").read_text(encoding="utf-8"))
    with open(CROPS / "manifest.csv", encoding="utf-8", newline="") as f:
        mani = list(csv.DictReader(f))
    fold_of_group = {}
    for r in mani:
        assert fold_of_group.setdefault(int(r["group"]), r["fold"]) == r["fold"]
    OUT.mkdir(parents=True, exist_ok=True)
    base = OUT / "base.db"
    copy_db(Path(info["source_db"]), base)
    con = sqlite3.connect(base)
    con.row_factory = sqlite3.Row
    items = [dict(r) for r in con.execute("SELECT id, path, camera, grp FROM images WHERE status = 'approved' ORDER BY id")]
    con.close()
    group = groups_of(items, load_pairs(Path(info["same_place"])))
    for r in mani:
        assert group[int(r["image_id"])] == int(r["group"]), f"이미지 {r['image_id']} 의 그룹이 다르다"
    ref = ref_splits(Path(info["ref_dataset"]))
    test_groups = {group[i] for i in ref_excluded(*match_ref(items, ref), info["ref_exclude"])}   # 이름__경로해시로 맞춘다(2026-11-29)
    folds = sorted({fd for fd in fold_of_group.values() if fd != "test"}, key=int)
    masks_by_id = Store(base).masks_by_image()
    exact = boxed = 0.0
    n_masked = 0
    summary = {"crops_made_at": info["made_at"], "strips": STRIPS, "folds": {}}
    original_paints = trainer_mod.paints
    trainer_mod.paints = lambda split: False            # 이 실행에서만 — 칠하지 않는다
    try:
        for f in folds:
            fdir = OUT / f"f{f}"
            fdir.mkdir(exist_ok=True)
            db = fdir / "labeling.db"
            db.write_bytes(base.read_bytes())
            split = {}
            for i in items:
                g = group[i["id"]]
                split[i["id"]] = "val" if g in test_groups else ("test" if fold_of_group.get(g) == f else "train")
            store = Store(db)
            store.set_splits(list(split.items()))
            rep = trainer_mod.build_dataset(config_for(fdir, db), store)
            root = fdir / "dataset"
            n_side = n_boxes = 0
            for i in items:
                if split[i["id"]] != "train" or not masks_by_id.get(i["id"]):
                    continue
                stem = stem_of(i["path"])
                assert list((root / "images" / "train").glob(stem + ".*")), f"학습 세트에 {stem} 가 없다"
                rects = masks_by_id[i["id"]]
                lines = []
                for m in rects:
                    for x1, y1, x2, y2 in region_boxes(m):
                        lines.append(f"{(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}")
                side = root / "ignore_boxes" / "train" / f"{stem}.txt"
                side.parent.mkdir(parents=True, exist_ok=True)
                side.write_text("\n".join(lines) + "\n", encoding="utf-8")
                n_side += 1
                n_boxes += len(lines)
                if f == folds[0]:
                    exact += M.covered(WHOLE, rects)
                    boxed += M.covered(WHOLE, [b for m in rects for b in region_boxes(m)])
                    n_masked += 1
            # P 세트(A0b — 칠한 세트)와 라벨이 같은가: train 은 train 끼리, 이 세트의 test(그 fold)는 P 의 val 과
            same = diff = 0
            for mine, theirs in (("train", "train"), ("test", "val")):
                for lf in (root / "labels" / mine).glob("*.txt"):
                    other = P_SETS / f"f{f}" / "dataset" / "labels" / theirs / lf.name
                    if other.exists() and other.read_bytes() == lf.read_bytes():
                        same += 1
                    else:
                        diff += 1
            n = collections.Counter(split.values())
            summary["folds"][f] = {"images": dict(n), "ignore_files": n_side, "ignore_boxes": n_boxes,
                                   "labels_same_as_P": same, "labels_differ": diff}
            print(f"fold {f}: 이미지 {dict(n)} · 영역 파일 {n_side}장 / 박스 {n_boxes}개 · P 세트와 라벨 같음 {same} · 다름 {diff}")
            print("  " + rep.summary().split("\n  카메라별")[0].replace("\n", "\n  "))
    finally:
        trainer_mod.paints = original_paints
    summary["area_exact_mean"] = round(exact / max(1, n_masked), 4)
    summary["area_boxed_mean"] = round(boxed / max(1, n_masked), 4)
    print(f"무시할 넓이(영역이 있는 train 그림 평균, fold {folds[0]}): 정확 {summary['area_exact_mean']} · 띠 사각형 {summary['area_boxed_mean']}")
    (OUT / "sets.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    base.unlink()
    print(f"썼습니다: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
