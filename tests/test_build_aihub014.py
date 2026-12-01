"""tools/build_aihub014_pretrain.py — AI Hub 014 를 사전학습용 YOLO 세트로 바꾸는 도구 (2026-11-30).

가짜 zip(라벨 json·작은 그림)을 임시 폴더에 AI Hub 와 같은 모양으로 만들어 돌린다. 지키는 것: 짝 없는 zip 은 알리고 건너뜀 ·
배경(stuff)·crowd 박스는 버림 · 영상 프레임은 stride 장에 한 장 · json 크기와 맞는 쪽(EXIF 회전 적용 / 그대로)으로 좌표를 맞추고
둘 다 아니면 건너뜀 · 이어 쓰기 · 저장소 안과 표식 없는 폴더에는 쓰지 않음 · 같은 이름이 번호 둘이면 멈춤.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import build_aihub014_pretrain as b14  # noqa: E402

CATS = [
    {"supercategory": "person", "id": "1", "name": "person"},
    {"supercategory": "vehicle", "id": "3", "name": "car"},
    {"supercategory": "stuff", "id": "156", "name": "road"},
]


def jpeg(w: int, h: int, orientation: int | None = None) -> bytes:
    im = Image.new("RGB", (w, h), (90, 120, 150))
    buf = io.BytesIO()
    if orientation:
        ex = Image.Exif()
        ex[0x0112] = orientation
        im.save(buf, "JPEG", exif=ex.tobytes())
    else:
        im.save(buf, "JPEG")
    return buf.getvalue()


def label(file_name: str, w: int, h: int, anns: list[dict], cats=CATS) -> bytes:
    return json.dumps({"info": {}, "categories": cats, "images": [{"id": "1", "width": w, "height": h, "file_name": file_name}],
                       "annotations": anns}).encode("utf-8")


def ann(cat: str, bbox, crowd=0) -> dict:
    return {"id": 1, "image_id": 1, "category_id": cat, "iscrowd": crowd, "bbox": bbox, "segmentation": [], "area": 1}


def make(root: Path, subset: str, key: str, entries: dict[str, tuple[bytes, bytes | None]], *, label_zip=True) -> None:
    """entries: 그림 이름 → (그림 바이트, 라벨 json 바이트 또는 None)."""
    lp, ip = b14.SUBSETS[subset][1:]
    (root / subset / b14.LABEL_DIR).mkdir(parents=True, exist_ok=True)
    (root / subset / b14.IMAGE_DIR).mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(root / subset / b14.IMAGE_DIR / f"{ip}{key}.zip", "w") as z:
        for name, (img, _) in entries.items():
            z.writestr("/" + name, img)
    if label_zip:
        with zipfile.ZipFile(root / subset / b14.LABEL_DIR / f"{lp}{key}.zip", "w") as z:
            for name, (_, lab) in entries.items():
                if lab is not None:
                    z.writestr("/" + Path(name).stem + "_(4_2).json", lab)


def run(root: Path, out: Path, *extra: str) -> int:
    return b14.main(["--root", str(root), "--out", str(out), "--workers", "1", *extra])


def read_lab(out: Path, split: str, stem: str) -> list[list[float]]:
    return [[float(v) for v in ln.split()] for ln in (out / "labels" / split / f"{stem}.txt").read_text().split("\n") if ln]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_bus", {
        "IMG_0000001_bus(bus).jpg": (jpeg(200, 100), label("IMG_0000001_bus(bus).jpg", 200, 100, [
            ann("3", [20, 10, 40, 20]),                 # car — 남는다
            ann("156", [0, 50, 200, 50]),               # road(배경) — 버린다
            ann("1", [100, 0, 30, 60], crowd=1),        # crowd — 버린다
            ann("1", [180, 80, 40, 40]),                # 그림 밖으로 삐져나감 — 잘린다
        ])),
    })
    make(r, "Training", "image(영상)_person", {
        f"VID_00000{n:02d}_person(person).jpg": (jpeg(64, 48), label(f"VID_00000{n:02d}_person(person).jpg", 64, 48,
                                                                     [ann("1", [10, 10, 20, 20])])) for n in range(10, 31)
    })
    make(r, "Training", "image(단일)_scooter", {"IMG_0000009_scooter(scooter).jpg": (jpeg(50, 50), None)}, label_zip=False)
    make(r, "Validation", "image(단일)_bus", {
        "IMG_0000002_bus(bus).jpg": (jpeg(200, 100), label("IMG_0000002_bus(bus).jpg", 200, 100, [ann("3", [0, 0, 100, 50])])),
    })
    return r


def test_boxes_classes_and_splits(root: Path, tmp_path: Path, capsys):
    out = tmp_path / "set"
    assert run(root, out, "--apply") == 0
    text = capsys.readouterr().out
    assert "라벨 zip 없음" in text and "scooter" in text          # 짝 없는 원천 zip 은 알리고 건너뛴다
    names = json.loads((out / b14.MARKER).read_text(encoding="utf-8"))["names"]
    assert names == ["person", "car"]                               # 사물만, 카테고리 번호 순서, road 없음
    rows = read_lab(out, "train", "IMG_0000001_bus(bus)")
    assert len(rows) == 2                                           # car 하나 + 잘린 person — road·crowd 는 빠짐
    car = next(r for r in rows if r[0] == 1)
    assert car[1:] == pytest.approx([0.2, 0.2, 0.2, 0.2])
    person = next(r for r in rows if r[0] == 0)
    assert person[1:] == pytest.approx([0.95, 0.9, 0.1, 0.2])      # 180–200 × 80–100 로 잘림
    assert (out / "labels" / "val" / "IMG_0000002_bus(bus).txt").is_file()
    yaml = (out / "data.yaml").read_text(encoding="utf-8")
    assert "train: images/train" in yaml and '1: "car"' in yaml


def test_video_frames_are_strided(root: Path, tmp_path: Path):
    out = tmp_path / "set"
    run(root, out, "--apply", "--video-stride", "10")
    vids = sorted(p.stem for p in (out / "labels" / "train").glob("VID_*.txt"))
    assert vids == ["VID_0000010_person(person)", "VID_0000020_person(person)", "VID_0000030_person(person)"]


def test_images_are_shrunk_to_max_side(tmp_path: Path):
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_car_sedan", {
        "IMG_0000003_car(sedan).jpg": (jpeg(1600, 800), label("IMG_0000003_car(sedan).jpg", 1600, 800, [ann("3", [800, 400, 400, 200])])),
    })
    out = tmp_path / "set"
    run(r, out, "--apply", "--max-side", "640")
    with Image.open(out / "images" / "train" / "IMG_0000003_car(sedan).jpg") as im:
        assert im.size == (640, 320)
    assert read_lab(out, "train", "IMG_0000003_car(sedan)")[0][1:] == pytest.approx([0.625, 0.625, 0.25, 0.25])


def test_exif_rotation_follows_the_json_size(tmp_path: Path):
    """원시 200×100 에 '90도 돌려 보라'(6) — json 이 100×200 이면 돌린 것, 200×100 이면 그대로, 그 밖이면 건너뜀."""
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_car_suv", {
        "IMG_0000004_car(suv).jpg": (jpeg(200, 100, 6), label("IMG_0000004_car(suv).jpg", 100, 200, [ann("3", [10, 10, 20, 20])])),
        "IMG_0000005_car(suv).jpg": (jpeg(200, 100, 6), label("IMG_0000005_car(suv).jpg", 200, 100, [ann("3", [10, 10, 20, 20])])),
        "IMG_0000006_car(suv).jpg": (jpeg(200, 100), label("IMG_0000006_car(suv).jpg", 300, 300, [ann("3", [10, 10, 20, 20])])),
    })
    out = tmp_path / "set"
    run(r, out, "--apply")
    with Image.open(out / "images" / "train" / "IMG_0000004_car(suv).jpg") as im:
        assert im.size == (100, 200)
    with Image.open(out / "images" / "train" / "IMG_0000005_car(suv).jpg") as im:
        assert im.size == (200, 100)
    assert not (out / "labels" / "train" / "IMG_0000006_car(suv).txt").exists()
    info = json.loads((out / b14.MARKER).read_text(encoding="utf-8"))
    assert info["counts"]["size_mismatch"] == 1


def test_a_larger_original_with_the_same_ratio_is_kept(tmp_path: Path):
    """11-30 실데이터: 원본 3000×1687 에 json 1920×1080 — 비율이 같으니 json 크기로 0–1 좌표를 내면 맞는다."""
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_bicycle", {
        "IMG_0000010_bicycle(bicycle).jpg": (jpeg(300, 169), label("IMG_0000010_bicycle(bicycle).jpg", 192, 108,
                                                                   [ann("3", [96, 54, 48, 27])])),
    })
    out = tmp_path / "set"
    run(r, out, "--apply")
    assert read_lab(out, "train", "IMG_0000010_bicycle(bicycle)")[0][1:] == pytest.approx([0.625, 0.625, 0.25, 0.25])
    assert b14.fit_size((300, 169), (300, 169), (192, 108)) == "exif"
    assert b14.fit_size((169, 300), (300, 169), (192, 108)) == "raw"      # 회전한 쪽은 비율이 달라 그대로 쓴다
    assert b14.fit_size((300, 300), (300, 300), (192, 108)) is None


def test_resume_skips_done_and_refuses_unmarked_or_repo_folders(root: Path, tmp_path: Path):
    out = tmp_path / "set"
    run(root, out, "--apply")
    run(root, out, "--apply")
    info = json.loads((out / b14.MARKER).read_text(encoding="utf-8"))
    assert info["counts"].get("written", 0) == 0 and info["counts"]["skipped_done"] == 5
    other = tmp_path / "other"
    other.mkdir()
    (other / "mine.txt").write_text("x")
    with pytest.raises(SystemExit, match="표식"):
        run(root, other, "--apply")
    with pytest.raises(SystemExit, match="저장소 안"):
        run(root, ROOT / "data" / "aihub014_test", "--apply")


def test_preview_writes_nothing(root: Path, tmp_path: Path):
    out = tmp_path / "set"
    assert run(root, out) == 0
    assert not out.exists()


def test_a_name_with_two_category_ids_stops(tmp_path: Path):
    r = tmp_path / "014"
    clash = [{"supercategory": "vehicle", "id": "99", "name": "car"}]
    make(r, "Training", "image(단일)_truck", {
        "IMG_0000007_truck(truck).jpg": (jpeg(50, 50), label("IMG_0000007_truck(truck).jpg", 50, 50, [ann("3", [1, 1, 5, 5])])),
        "IMG_0000008_truck(truck).jpg": (jpeg(50, 50), label("IMG_0000008_truck(truck).jpg", 50, 50, [ann("99", [1, 1, 5, 5])], cats=clash)),
    })
    with pytest.raises(SystemExit, match="번호 여럿"):
        run(r, tmp_path / "set")


def test_a_sample_then_a_full_run_into_the_same_folder_stops_instead_of_renumbering(tmp_path: Path):
    """2026-12-01 GPT-6.2 Astra 리뷰 — 표본(--limit)에서 본 클래스가 car 하나면 car 가 0번이다. 같은 폴더에 전체로 이어 쓰면 목록이
    person·car 가 되는데 표본 라벨(0 = car)은 건너뛰어 그대로라, 새 data.yaml 에서 그 박스가 person 이 됐다."""
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_car_sedan", {
        "IMG_0000011_car(sedan).jpg": (jpeg(64, 48), label("IMG_0000011_car(sedan).jpg", 64, 48, [ann("3", [5, 5, 20, 20])])),
        "IMG_0000012_car(sedan).jpg": (jpeg(64, 48), label("IMG_0000012_car(sedan).jpg", 64, 48, [ann("1", [5, 5, 20, 20])])),
    })
    out = tmp_path / "set"
    run(r, out, "--apply", "--limit", "1")
    assert json.loads((out / b14.MARKER).read_text(encoding="utf-8"))["names"] == ["car"]
    yaml_before = (out / "data.yaml").read_bytes()
    lab_before = (out / "labels" / "train" / "IMG_0000011_car(sedan).txt").read_bytes()
    with pytest.raises(SystemExit, match="--fresh"):
        run(r, out, "--apply")
    assert (out / "data.yaml").read_bytes() == yaml_before                  # 번호의 뜻이 그대로다
    assert (out / "labels" / "train" / "IMG_0000011_car(sedan).txt").read_bytes() == lab_before
    assert not (out / "labels" / "train" / "IMG_0000012_car(sedan).txt").exists()
    run(r, out, "--apply", "--fresh")                                       # 비우고 새로 쓰면 둘 다 새 번호로
    assert json.loads((out / b14.MARKER).read_text(encoding="utf-8"))["names"] == ["person", "car"]
    assert read_lab(out, "train", "IMG_0000011_car(sedan)")[0][0] == 1
    assert read_lab(out, "train", "IMG_0000012_car(sedan)")[0][0] == 0


@pytest.mark.parametrize("case", ["other_tool", "broken_marker", "extra_entry"])
def test_fresh_never_empties_a_folder_this_tool_did_not_write(tmp_path: Path, case: str):
    """--fresh 는 이 도구의 표식(tool 이 이 도구)이 있고 이 도구가 쓰는 것만 든 폴더만 비운다 (2026-12-01, 리뷰) — 전에는 이름이
    `build_info.json` 인 파일만 있으면 다른 도구·데이터셋 폴더도 통째로 지웠다. 이어 쓰기도 같은 검사를 거친다."""
    r = tmp_path / "014"
    make(r, "Training", "image(단일)_car_sedan", {
        "IMG_0000011_car(sedan).jpg": (jpeg(64, 48), label("IMG_0000011_car(sedan).jpg", 64, 48, [ann("3", [5, 5, 20, 20])])),
    })
    out = tmp_path / "set"
    if case == "extra_entry":
        run(r, out, "--apply")                                              # 이 도구가 쓴 폴더에 사람이 다른 것을 둠
        (out / "notes.txt").write_text("남의 것", encoding="utf-8")
    else:
        out.mkdir()
        body = '{"tool": "some/other_tool.py", "names": ["car"]}' if case == "other_tool" else "{깨진"
        (out / b14.MARKER).write_text(body, encoding="utf-8")
        (out / "keep.txt").write_text("남의 것", encoding="utf-8") if case == "other_tool" else None
    before = sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))
    for extra in (("--apply", "--fresh"), ("--apply",)):
        with pytest.raises(SystemExit, match="다른 폴더를 고르세요"):
            run(r, out, *extra)
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*")) == before


def test_an_interrupted_first_run_can_be_run_again_into_the_same_folder(root: Path, tmp_path: Path, monkeypatch):
    """표식을 쓰기 전에 남긴다(complete false) — 전에는 끝에만 써서, 끊긴 폴더는 '표식 없는 파일' 이라 다시 돌릴 수 없었다."""
    out = tmp_path / "set"
    real = b14.write_yaml

    def cut(*a):
        raise KeyboardInterrupt

    monkeypatch.setattr(b14, "write_yaml", cut)
    with pytest.raises(KeyboardInterrupt):
        run(root, out, "--apply")
    info = json.loads((out / b14.MARKER).read_text(encoding="utf-8"))
    assert info["complete"] is False and info["names"] == ["person", "car"] and "counts" not in info
    monkeypatch.setattr(b14, "write_yaml", real)
    assert run(root, out, "--apply") == 0
    info = json.loads((out / b14.MARKER).read_text(encoding="utf-8"))
    assert info["complete"] is True and info["counts"]["written"] == 5
    assert not (out / (b14.MARKER + ".tmp")).exists()


def test_data_yaml_keeps_a_path_with_yaml_characters(root: Path, tmp_path: Path):
    yaml = pytest.importorskip("yaml")
    out = tmp_path / "set #1 & 'x'"
    run(root, out, "--apply")
    d = yaml.safe_load((out / "data.yaml").read_text(encoding="utf-8"))
    assert d["path"] == out.resolve().as_posix() and d["names"] == {0: "person", 1: "car"}
