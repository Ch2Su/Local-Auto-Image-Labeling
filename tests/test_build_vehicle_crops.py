"""tools/build_vehicle_crops.py — VehicleRefiner 크롭 세트 (2026-11-28, docs/vehicle-refiner.md '2. 데이터').

본다: 가릴 영역이 반 이상 덮은 박스는 빼고 센다 · 원본 DB 는 그대로 · EXIF 로 돌려 보는 사진은 화면 기준 픽셀로 자른다 ·
그림 크기가 DB 와 다르면 건너뛴다 · 기준 세트의 test 에 든 이미지의 그룹(같은 카메라)은 통째로 `fold=test` · 같은 자리 짝은 한
그룹 · 밖으로 보내지 않는 그림(AI Hub `ah-*`·ITS 자동 등록 카메라·등록 파일에 없는 키)은 `local_only=1` · fold 배정은 그룹을 쪼개지 않고 드문 클래스를 고르게 · 이 도구가 쓰지 않은 폴더에는
쓰지 않고, 쓴 폴더는 지난 결과를 지우고 다시 쓴다 · 보기만이면 아무것도 안 쓴다.

`main()` 을 `sys.argv` 로 돌린다. 그림은 작은 진짜 JPEG 이고 설정·DB 는 임시 폴더다(모델·GPU 없음).
"""

from __future__ import annotations

import collections
import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml
from PIL import Image

from helpers import ROOT, box

sys.path.insert(0, str(ROOT / "tools"))
import build_vehicle_crops as bvc  # noqa: E402

ORIENTATION = 0x0112
CAR, BUS, TRUCK, PICKUP, RESPONDER, PERSON = 2, 4, 5, 7, 8, 0      # helpers.CLASSES 의 번호
RED = (220, 30, 30)


@pytest.fixture
def run(cfg, monkeypatch, capsys):
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")

    def go(*argv: str) -> tuple[int | str, str]:
        monkeypatch.setattr(sys, "argv", ["build_vehicle_crops.py", "--config", str(cfg.path), *argv])
        try:
            code = bvc.main()
        except SystemExit as exc:
            code = exc.code
        return code, capsys.readouterr().out

    return go


def put(store, path: Path, size: tuple[int, int], boxes, *, camera: str, source: str = "collected",
        db_size: tuple[int, int] | None = None, red: tuple[int, int, int, int] | None = None) -> int:
    """size 크기의 회색 JPEG(red 가 있으면 그 픽셀 사각형을 빨갛게)을 쓰고 승인 행을 넣는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, (120, 120, 120))
    if red:
        im.paste(RED, red)
    im.save(path, "JPEG", quality=95)
    w, h = db_size or size
    store.ingest_batch([{"path": str(path), "source": source, "width": w, "height": h, "status": "approved",
                         "boxes": list(boxes), "camera": camera}])
    with store.connect() as con:
        return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])


def manifest(out: Path) -> list[dict]:
    with open(out / "manifest.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_masked_box_is_left_out_and_counted_and_db_is_untouched(cfg, store, run, tmp_path):
    """오른쪽 반을 덮는 영역 — 그 안의 car 는 빠지고(가려짐 1), 왼쪽 pickup 과 사람(고른 클래스 아님)은 그대로다."""
    i = put(store, tmp_path / "img" / "cam-a" / "a.jpg", (200, 100),
            [box(PICKUP, 0.25, 0.5, 0.2, 0.4), box(CAR, 0.75, 0.5, 0.2, 0.4), box(PERSON, 0.1, 0.5, 0.05, 0.2)],
            camera="cam-a")
    store.set_masks(i, [(0.5, 0.0, 1.0, 1.0)])
    before = cfg.db.read_bytes()
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0, text
    rows = manifest(out)
    assert [(r["cls"], r["box_idx"]) for r in rows] == [("pickup", "0")]
    info = json.loads((out / bvc.MARKER).read_text(encoding="utf-8"))
    assert info["classes"]["car"]["masked_out"] == 1 and info["classes"]["car"]["crops"] == 0
    assert cfg.db.read_bytes() == before                     # 원본 DB 는 읽기만
    assert (out / rows[0]["crop"]).exists()


def test_rotated_photo_is_cropped_in_screen_pixels(cfg, store, run, tmp_path):
    """화면 60×100 그림(빨간 자리 x 10–30·y 40–80)을 Orientation 6 으로 저장 — 파일은 원시 100×60 이다. 박스는 화면 기준."""
    screen = Image.new("RGB", (60, 100), (120, 120, 120))
    screen.paste(RED, (10, 40, 30, 80))
    raw = screen.transpose(Image.Transpose.ROTATE_90)          # Orientation 6 을 적용하면 다시 screen 이 된다
    path = tmp_path / "img" / "cam-r" / "r.jpg"
    path.parent.mkdir(parents=True)
    exif = Image.Exif()
    exif[ORIENTATION] = 6
    raw.save(path, "JPEG", quality=95, exif=exif)
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 100, "height": 60, "status": "approved",
                         "boxes": [box(CAR, 20 / 60, 60 / 100, 20 / 60, 40 / 100)], "camera": "cam-r"}])
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--pad", "0", "--apply")
    assert code == 0, text
    (r,) = manifest(out)
    assert (int(r["img_w"]), int(r["img_h"])) == (60, 100)
    assert (int(r["crop_x1"]), int(r["crop_y1"]), int(r["crop_x2"]), int(r["crop_y2"])) == (10, 40, 30, 80)
    with Image.open(out / r["crop"]) as c:
        assert c.size == (20, 40)
        red, green, blue = c.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    assert red > 180 and green < 80 and blue < 80               # 원시 좌표로 잘랐다면 회색이 섞인다


def test_pad_widens_inside_the_image(cfg, store, run, tmp_path):
    """박스 크기의 15% 를 사방으로 넓히되 그림 밖으로는 안 나간다(왼쪽 가장자리 박스는 0 에서 멈추고 edge=1)."""
    put(store, tmp_path / "img" / "cam-p" / "p.jpg", (200, 100),
        [box(TRUCK, 0.5, 0.5, 0.2, 0.4), box(BUS, 0.05, 0.5, 0.1, 0.4)], camera="cam-p")
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0, text
    rows = {r["cls"]: r for r in manifest(out)}
    t = rows["truck"]
    assert (int(t["crop_x1"]), int(t["crop_y1"]), int(t["crop_x2"]), int(t["crop_y2"])) == (74, 24, 126, 76)
    assert t["edge"] == "0" and float(t["long_px"]) == 40.0
    b = rows["bus"]
    assert int(b["crop_x1"]) == 0 and b["edge"] == "1"


def test_size_mismatch_is_skipped(cfg, store, run, tmp_path):
    put(store, tmp_path / "img" / "cam-s" / "s.jpg", (100, 60), [box(CAR)], camera="cam-s", db_size=(200, 100))
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0 and "[건너뜀]" in text and "labeler.py check" in text
    assert manifest(out) == []


def test_ref_test_groups_go_to_test_and_pairs_share_a_group(cfg, store, run, tmp_path):
    """cam-t 의 한 장이 기준 세트의 test 에 있다 → cam-t 의 다른 장(세트에 없는 new)까지 fold=test.
    같은 자리 짝 ah-0001·ah-0002 는 한 그룹·한 fold 이고 local_only=1."""
    t1 = put(store, tmp_path / "img" / "cam-t" / "t1.jpg", (64, 64), [box(CAR)], camera="cam-t")
    t2 = put(store, tmp_path / "img" / "cam-t" / "t2.jpg", (64, 64), [box(PICKUP)], camera="cam-t")
    a1 = put(store, tmp_path / "img" / "ah-0001" / "x.jpg", (64, 64), [box(CAR)], camera="ah-0001", source="aihub_pm")
    a2 = put(store, tmp_path / "img" / "ah-0002" / "y.jpg", (64, 64), [box(TRUCK)], camera="ah-0002", source="aihub_pm")
    others = [put(store, tmp_path / "img" / f"cam-{k}" / "o.jpg", (64, 64), [box(CAR)], camera=f"cam-{k}")
              for k in range(4)]
    ref = tmp_path / "ref"
    for split, name in (("test", "t1"), ("train", "x"), ("val", "o")):
        (ref / "images" / split).mkdir(parents=True, exist_ok=True)
        (ref / "images" / split / f"{name}__abcd1234.jpg").write_bytes(b"")
    register(cfg, "cam-t", *(f"cam-{k}" for k in range(4)))               # 등록한 카메라만 local_only=0(held_rule)
    pairs = tmp_path / "pairs.json"
    pairs.write_text(json.dumps([{"why": "same_camera", "a": ["ah-0001", a1, "approved"],
                                  "b": ["ah-0002", a2, "approved"]}]), encoding="utf-8")
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--ref-dataset", str(ref), "--same-place", str(pairs), "--apply")
    assert code == 0, text
    rows = {int(r["image_id"]): r for r in manifest(out)}
    assert rows[t1]["fold"] == rows[t2]["fold"] == "test"
    assert rows[t1]["split_ref"] == "test" and rows[t2]["split_ref"] == "new"
    assert rows[a1]["split_ref"] == "train" and rows[a2]["split_ref"] == "new"
    assert rows[a1]["group"] == rows[a2]["group"] and rows[a1]["fold"] == rows[a2]["fold"] != "test"
    assert rows[a1]["local_only"] == rows[a2]["local_only"] == "1"
    assert all(rows[o]["local_only"] == "0" and rows[o]["fold"] in ("0", "1") for o in others)
    assert {rows[o]["fold"] for o in others} == {"0", "1"}


def register(cfg, *keys: str, places: dict | None = None) -> None:
    """임시 카메라 등록 파일(cfg.cameras)에 키를 적는다 — 장소는 지어낸 글이다."""
    cams = {k: {"kind": "cctv", "place": (places or {}).get(k, f"지어낸 곳 {k}")} for k in keys}
    cfg.cameras.write_text(yaml.safe_dump({"cameras": cams}, allow_unicode=True), encoding="utf-8")


def test_its_and_unregistered_camera_crops_are_marked_local_only(cfg, store, run, tmp_path):
    """ITS 영상으로 자동 등록한 카메라(장소에 ITS 받기 도구의 파일 이름)와 등록 파일에 없는 키의 크롭도 `local_only=1` — 전에는
    `local_only`(출처·`ah-`/`its-` 키)만 봐 0 이었다(4차 리뷰). 등록한 보통 카메라만 0. 카메라 번호는 지어낸 999… 다."""
    ok = put(store, tmp_path / "img" / "cam-a" / "a.jpg", (64, 64), [box(CAR)], camera="cam-a")
    its = put(store, tmp_path / "img" / "vid-01" / "b.jpg", (64, 64), [box(CAR)], camera="vid-01")
    loose = put(store, tmp_path / "img" / "cam-z" / "c.jpg", (64, 64), [box(CAR)], camera="cam-z")
    register(cfg, "cam-a", "vid-01", places={"vid-01": "모름 — 영상 its-999005_20261219_101500.mp4"})
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0, text
    rows = {int(r["image_id"]): r for r in manifest(out)}
    assert (rows[ok]["local_only"], rows[its]["local_only"], rows[loose]["local_only"]) == ("0", "1", "1")
    assert "밖으로 보내지 않는 크롭(local_only=1 — AI Hub·ITS·등록 파일에 없는 카메라)이 2개" in text


def test_assign_folds_keeps_groups_whole_and_spreads_rare_classes():
    """responder 를 하나씩 가진 그룹 다섯 → fold 다섯에 하나씩. 큰 car 그룹들은 크롭 수가 고르게. 같은 seed 면 같은 결과."""
    counts = {g: collections.Counter({"responder": 1, "car": 2}) for g in range(5)}
    counts.update({10 + g: collections.Counter({"car": 10 + g}) for g in range(10)})
    a = bvc.assign_folds(counts, 5, seed=3)
    assert a == bvc.assign_folds(counts, 5, seed=3)
    assert set(a) == set(counts)                                       # 그룹마다 fold 하나
    assert sorted(a[g] for g in range(5)) == [0, 1, 2, 3, 4]
    sizes = collections.Counter()
    for g, f in a.items():
        sizes[f] += sum(counts[g].values())
    assert max(sizes.values()) - min(sizes.values()) <= 12             # 합 155 → 31 안팎
    with pytest.raises(ValueError):
        bvc.assign_folds(counts, 1)


def test_out_folder_rules(cfg, store, run, tmp_path):
    """이 도구가 쓰지 않은 파일이 있으면 멈춘다. 표식이 있는 폴더는 지난 크롭을 지우고 다시 쓴다. 보기만이면 안 만든다."""
    i = put(store, tmp_path / "img" / "cam-o" / "o.jpg", (64, 64), [box(CAR)], camera="cam-o")
    stray = tmp_path / "stray"
    stray.mkdir()
    (stray / "keep.txt").write_text("사람이 둔 파일", encoding="utf-8")
    code, text = run("--out", str(stray), "--folds", "2", "--apply")
    assert code != 0 and (stray / "keep.txt").exists()

    out = tmp_path / "crops"
    code, _ = run("--out", str(out), "--folds", "2")
    assert code == 0 and not out.exists()                               # 보기만
    code, _ = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0
    old = out / "crops" / "car" / "999999_0.jpg"
    old.write_bytes(b"old")
    store.set_masks(i, [(0.0, 0.0, 1.0, 1.0)])                          # 이제 그 car 는 가려져 빠진다
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0, text
    assert manifest(out) == [] and not old.exists()


def built_stem(path: Path) -> str:
    """학습 세트(trainer.build_dataset)가 이 그림에 붙인 이름 — `<stem>__<경로 sha1 앞 8자>`."""
    return f"{path.stem}__{hashlib.sha1(str(path).encode('utf-8')).hexdigest()[:8]}"


def test_same_name_in_two_cameras_is_told_apart_by_the_path_hash(cfg, store, run, tmp_path):
    """다른 카메라의 frame.jpg 둘이 기준 세트의 test·train 에 하나씩 (2026-11-29, GPT-6.2 Astra 리뷰) — 해시를 떼고 맞추던 때는 둘이
    한 키로 겹쳐 둘 다 train 으로 읽혔고 test 쪽 카메라가 학습 fold 에 들어갔다. 이제 세트의 이름 그대로 맞춰 test 쪽 카메라는
    다른 장(세트에 없는 new)까지 통째로 fold=test, train 쪽은 fold 에 남는다."""
    fa = tmp_path / "img" / "cam-a" / "frame.jpg"
    fb = tmp_path / "img" / "cam-b" / "frame.jpg"
    a1 = put(store, fa, (64, 64), [box(CAR)], camera="cam-a")
    a2 = put(store, tmp_path / "img" / "cam-a" / "other.jpg", (64, 64), [box(PICKUP)], camera="cam-a")
    b1 = put(store, fb, (64, 64), [box(TRUCK)], camera="cam-b")
    others = [put(store, tmp_path / "img" / f"cam-{k}" / "o.jpg", (64, 64), [box(CAR)], camera=f"cam-{k}") for k in range(3)]
    register(cfg, "cam-a", "cam-b", *(f"cam-{k}" for k in range(3)))      # 등록한 카메라 — 아래 '[주의]' 가 없다
    ref = tmp_path / "ref"
    for split, path in (("test", fa), ("train", fb)):
        (ref / "images" / split).mkdir(parents=True, exist_ok=True)
        (ref / "images" / split / f"{built_stem(path)}.jpg").write_bytes(b"")
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--ref-dataset", str(ref), "--apply")
    assert code == 0, text
    rows = {int(r["image_id"]): r for r in manifest(out)}
    assert rows[a1]["split_ref"] == "test" and rows[a1]["fold"] == rows[a2]["fold"] == "test"
    assert rows[a2]["split_ref"] == "new"
    assert rows[b1]["split_ref"] == "train" and rows[b1]["fold"] in ("0", "1")
    assert all(rows[o]["fold"] in ("0", "1") for o in others)
    info = json.loads((out / bvc.MARKER).read_text(encoding="utf-8"))
    assert info["unmatched_ref"] == 0 and info["ref_by_name"] == 0 and info["ref_ambiguous"] == {}
    assert "[주의]" not in text


def test_moved_originals_match_by_name_only_when_one_to_one(cfg, store, run, tmp_path):
    """그새 옮긴 원본(경로 해시가 세트와 다름) — 이름이 한 장 대 한 장이면 이름으로 맞추고 알린다. 같은 이름이 여럿이면 어느
    것인지 모르니 'ambiguous' 로 알리고, 후보에 test 가 있으면 그 그룹을 test 로 뺀다(후보가 train 뿐이면 그대로)."""
    m = put(store, tmp_path / "img" / "cam-m" / "m.jpg", (64, 64), [box(CAR)], camera="cam-m")
    m2 = put(store, tmp_path / "img" / "cam-m" / "m2.jpg", (64, 64), [box(BUS)], camera="cam-m")
    x = put(store, tmp_path / "img" / "cam-x" / "dup.jpg", (64, 64), [box(CAR)], camera="cam-x")
    y = put(store, tmp_path / "img" / "cam-y" / "dup.jpg", (64, 64), [box(TRUCK)], camera="cam-y")
    z = put(store, tmp_path / "img" / "cam-z" / "zz.jpg", (64, 64), [box(CAR)], camera="cam-z")
    w = put(store, tmp_path / "img" / "cam-w" / "zz.jpg", (64, 64), [box(PICKUP)], camera="cam-w")
    others = [put(store, tmp_path / "img" / f"cam-{k}" / "o.jpg", (64, 64), [box(CAR)], camera=f"cam-{k}") for k in range(3)]
    ref = tmp_path / "ref"
    for split, name in (("test", "m__deadbeef"), ("test", "dup__00000000"), ("train", "zz__11111111")):
        (ref / "images" / split).mkdir(parents=True, exist_ok=True)
        (ref / "images" / split / f"{name}.jpg").write_bytes(b"")
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--ref-dataset", str(ref), "--apply")
    assert code == 0, text
    rows = {int(r["image_id"]): r for r in manifest(out)}
    assert rows[m]["split_ref"] == "test" and rows[m]["fold"] == rows[m2]["fold"] == "test"
    assert rows[x]["split_ref"] == rows[y]["split_ref"] == "ambiguous" and rows[x]["fold"] == rows[y]["fold"] == "test"
    assert rows[z]["split_ref"] == rows[w]["split_ref"] == "ambiguous" and {rows[z]["fold"], rows[w]["fold"]} <= {"0", "1"}
    assert all(rows[o]["split_ref"] == "new" for o in others)
    info = json.loads((out / bvc.MARKER).read_text(encoding="utf-8"))
    assert info["ref_by_name"] == 1 and info["unmatched_ref"] == 0
    assert info["ref_ambiguous"] == {str(x): ["test"], str(y): ["test"], str(z): ["train"], str(w): ["train"]}
    assert "[주의] 4장" in text and "원래 이름으로만 맞췄습니다" in text


def test_a_test_picture_renamed_since_the_ref_set_still_stays_out_of_the_folds(cfg, store, run, tmp_path):
    """카메라 키를 바꾸면 파일 이름의 키도 바뀌어 기준 세트의 이름·해시 어느 것으로도 맞지 않는다 — 전에는 그 test 그림이 `new` 로
    학습 fold 에 들어갔다(2026-12-19 3차 리뷰 P1-02). DB 의 분할(test)은 그대로니 그 그룹도 뺀다. 기준 세트를 안 주면 DB 분할로
    빼지 않는다(전과 같다)."""
    r = put(store, tmp_path / "img" / "cam-new" / "cam-new_0001.jpg", (64, 64), [box(CAR)], camera="cam-new")
    r2 = put(store, tmp_path / "img" / "cam-new" / "cam-new_0002.jpg", (64, 64), [box(BUS)], camera="cam-new")
    store.set_splits([(r, "test"), (r2, "test")])
    others = [put(store, tmp_path / "img" / f"cam-{k}" / "o.jpg", (64, 64), [box(CAR)], camera=f"cam-{k}") for k in range(3)]
    store.set_splits([(o, "train") for o in others])
    ref = tmp_path / "ref"
    for split, name in (("test", "cam-old_0001__0badc0de"), ("train", "o__12345678")):
        (ref / "images" / split).mkdir(parents=True, exist_ok=True)
        (ref / "images" / split / f"{name}.jpg").write_bytes(b"")
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--ref-dataset", str(ref), "--apply")
    assert code == 0, text
    rows = {int(row["image_id"]): row for row in manifest(out)}
    assert rows[r]["split_ref"] == rows[r2]["split_ref"] == "new"
    assert rows[r]["fold"] == rows[r2]["fold"] == "test"
    assert all(rows[o]["fold"] in ("0", "1") for o in others)
    info = json.loads((out / bvc.MARKER).read_text(encoding="utf-8"))
    assert info["excluded_by_db"] == 2 and info["unmatched_ref"] == 1
    assert "지금 DB 의 분할이 뺄 분할이라" in text
    code, text = run("--out", str(out), "--folds", "2", "--apply")              # 기준 세트 없이 — 전처럼 모두 fold 에
    assert code == 0, text
    assert {row["fold"] for row in manifest(out)} <= {"0", "1"}


def test_ref_set_with_one_name_in_two_splits_stops(tmp_path):
    """세트를 만들 때의 이름은 그림마다 하나다 — 같은 이름이 두 분할에 있으면 깨진 세트라 멈춘다."""
    ref = tmp_path / "ref"
    for split in ("train", "test"):
        (ref / "images" / split).mkdir(parents=True)
        (ref / "images" / split / "a__12345678.jpg").write_bytes(b"")
    with pytest.raises(SystemExit, match="두 분할"):
        bvc.ref_splits(ref)


def test_load_items_reads_all_boxes_with_few_connections_in_box_order(cfg, store, run, tmp_path, monkeypatch):
    """박스는 승인 이미지째 한꺼번에 읽는다 (2026-11-29, GPT-6.2 Astra 리뷰 — 전에는 이미지마다 연결을 새로 열어 1,000장에 1,003번).
    이미지가 늘어도 연결 수는 그대로이고, 순번(크롭 이름의 k)은 그 이미지 박스 목록(get_boxes, id 순)에서의 자리 그대로다 — 고르지
    않는 클래스(person)도 순번을 차지한다. 승인이 아닌 이미지는 읽지 않는다."""
    import sqlite3

    def add(n, start):
        return [put(store, tmp_path / "img" / f"cam-{(start + j) % 4}" / f"i{start + j}.jpg", (32, 32),
                    [box(PERSON, 0.2), box(CAR, 0.4), box(PERSON, 0.6), box(TRUCK, 0.8)], camera=f"cam-{(start + j) % 4}")
                for j in range(n)]

    ids = add(6, 0)
    store.ingest_batch([{"path": str(tmp_path / "img" / "p.jpg"), "source": "collected", "width": 32, "height": 32,
                         "status": "pending", "boxes": [box(CAR)], "camera": "cam-0"}])
    real = sqlite3.connect
    opened = []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: (opened.append(1), real(*a, **k))[1])
    items, _ = bvc.load_items(store, ["car", "truck"])
    few = len(opened)
    add(24, 6)
    opened.clear()
    items, _ = bvc.load_items(store, ["car", "truck"])
    monkeypatch.setattr(sqlite3, "connect", real)
    assert len(opened) == few <= 3
    assert len(items) == 30
    for it in items:
        assert [k for k, _ in it["boxes"]] == [1, 3]
        want = [(k, b) for k, b in enumerate(store.get_boxes(it["id"])) if b.cls in (CAR, TRUCK)]
        assert it["boxes"] == want
    out = tmp_path / "crops"
    code, text = run("--out", str(out), "--folds", "2", "--apply")
    assert code == 0, text
    names = {r["crop"] for r in manifest(out) if int(r["image_id"]) == ids[0]}
    assert names == {f"crops/car/{ids[0]}_1.jpg", f"crops/truck/{ids[0]}_3.jpg"}
    assert all((out / n).exists() for n in names)


def test_ref_set_ignores_non_pictures_and_a_failed_run_keeps_the_marker(cfg, store, run, tmp_path, monkeypatch):
    """기준 세트의 그림만 본다 — Thumbs.db·.npy 가 두 분할에 있으면 '같은 이름이 두 분할' 로 멈췄다. 또 표식은 끝까지 남긴다 — 먼저
    지우던 때는 만들다 멈추면 다음 실행이 '이 도구가 쓰지 않은 파일' 로 거절했다 (2026-11-29, Gemini 리뷰)."""
    ref = tmp_path / "ref"
    for split in ("train", "test"):
        (ref / "images" / split).mkdir(parents=True)
        (ref / "images" / split / "Thumbs.db").write_bytes(b"")
        (ref / "images" / split / "x__12345678.npy").write_bytes(b"")
    (ref / "images" / "train" / "a__12345678.jpg").write_bytes(b"")
    assert bvc.ref_splits(ref) == {"a__12345678": "train"}

    put(store, tmp_path / "img" / "cam-o" / "o.jpg", (64, 64), [box(CAR)], camera="cam-o")
    out = tmp_path / "crops"
    assert run("--out", str(out), "--folds", "2", "--apply")[0] == 0
    monkeypatch.setattr(bvc, "build", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("도중에 멈춤")))
    with pytest.raises(RuntimeError):
        run("--out", str(out), "--folds", "2", "--apply")
    assert (out / bvc.MARKER).exists()
    monkeypatch.undo()
    assert run("--out", str(out), "--folds", "2", "--apply")[0] == 0           # 다시 돌릴 수 있다
