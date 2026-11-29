"""COCO 시드 읽기(coco_io.read_coco)가 시드 폴더 밖·폴더·크기 0 을 넣지 않게 (2026-11-29, Gemini 리뷰 #3-3).

시드 json 의 file_name 이 `../../밖`·절대경로면 시드 폴더 밖 파일을, 빈 이름·`.` 이면 폴더를 승인 이미지로 넣었고(`exists()`),
width·height 가 0 이면 좌표를 나누다 ZeroDivisionError 로 스캔이 멈췄다. 이제는 그 폴더 아래의 파일만, 크기는 양수만 받고 나머지는
'못 찾은 이미지' 로 알린다.
"""

from __future__ import annotations

import json

from PIL import Image

from autolabel.coco_io import read_coco


def test_seed_images_must_be_files_under_the_seed_folder(tmp_path):
    seed = tmp_path / "seed"
    (seed / "images").mkdir(parents=True)
    Image.new("RGB", (10, 10)).save(seed / "images" / "ok.jpg")
    Image.new("RGB", (10, 10)).save(tmp_path / "secret.jpg")
    images = [
        {"id": 1, "file_name": "ok.jpg", "width": 10, "height": 10},
        {"id": 2, "file_name": "../../secret.jpg", "width": 10, "height": 10},
        {"id": 3, "file_name": str(tmp_path / "secret.jpg"), "width": 10, "height": 10},
        {"id": 4, "file_name": "", "width": 10, "height": 10},
        {"id": 5, "file_name": ".", "width": 10, "height": 10},
        {"id": 6, "file_name": "ok.jpg", "width": 0, "height": 10},
    ]
    anns = [{"id": k, "image_id": k, "category_id": 1, "bbox": [1, 1, 4, 4]} for k in range(1, 7)]
    (seed / "_annotations.coco.json").write_text(json.dumps(
        {"images": images, "annotations": anns, "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    records, report = read_coco(seed, {"car": 0})
    assert [r.path.name for r in records] == ["ok.jpg"] and len(records[0].boxes) == 1
    assert len(report.missing_images) == 5


def test_a_seed_json_file_inside_the_unlabeled_folder_keeps_its_images_out_of_the_camera_check(cfg, store):
    """seed_coco 에 json **파일** 하나를 적어도 그 그림 폴더는 미라벨 스캔이 건너뛴다 (2026-11-29, Gemini 리뷰) — 전에는 파일 경로를
    폴더로 견줘, 미라벨 폴더 안에 둔 시드 그림이 첫 스캔의 카메라 확인에서 '등록 안 된 카메라' 로 스캔 전체를 멈췄다."""
    from autolabel.ingest import ingest

    seed = cfg.unlabeled / "seedA"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    Image.new("RGB", (10, 10), (200, 30, 30)).save(seed / "images" / "a.jpg")
    ann = seed / "coco" / "train_annotations.json"
    ann.write_text(json.dumps({"images": [{"id": 1, "file_name": "a.jpg", "width": 10, "height": 10}],
                               "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]}],
                               "categories": [{"id": 1, "name": "car"}]}), encoding="utf-8")
    cam = cfg.unlabeled / "cam-01"
    cam.mkdir()
    Image.new("RGB", (10, 10), (30, 200, 30)).save(cam / "cam-01_20261129_120000_000.jpg")
    cfg.cameras.write_text("cameras:\n  cam-01:\n    kind: cctv\n    place: 시험 장소\n", encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(ann)

    report = ingest(cfg, store)
    assert report.unlabeled_images == 1
    with store.connect() as con:
        got = sorted((r[0], r[1]) for r in con.execute("SELECT name, status FROM images"))
    assert got == [("a.jpg", "approved"), ("cam-01_20261129_120000_000.jpg", "unlabeled")]


def test_a_seed_json_directly_in_the_unlabeled_folder_does_not_hide_the_cameras(cfg, store):
    """json 이 미라벨 폴더 바로 아래에 있어도 미라벨 폴더 전체를 시드로 치지 않는다(카메라 폴더의 그림은 그대로 들어간다)."""
    from autolabel.ingest import _seed_roots

    cfg.unlabeled.mkdir(parents=True, exist_ok=True)
    ann = cfg.unlabeled / "_annotations.coco.json"
    ann.write_text("{}", encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(ann)
    roots = _seed_roots(cfg)
    assert cfg.unlabeled.resolve() not in roots and (cfg.unlabeled / "images").resolve() in roots
