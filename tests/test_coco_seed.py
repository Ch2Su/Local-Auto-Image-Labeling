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


def seed_with(cfg, category: str):
    """category 박스 하나가 든 시드 한 장(그림 + COCO json) — seed_coco 로 건다."""
    seed = cfg.db.parent / "seed_v6"
    (seed / "images").mkdir(parents=True)
    (seed / "coco").mkdir()
    Image.new("RGB", (10, 10), (30, 30, 200)).save(seed / "images" / "s.jpg")
    (seed / "coco" / "train_annotations.json").write_text(json.dumps(       # 이름에 annotation 이 들어야 찾는다
        {"images": [{"id": 1, "file_name": "s.jpg", "width": 10, "height": 10}],
         "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 1, 4, 4]}],
         "categories": [{"id": 1, "name": category}]}), encoding="utf-8")
    cfg.raw["data"]["seed_coco"] = str(seed)


def table_rows(store) -> tuple[int, int]:
    with store.connect() as con:
        return tuple(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("images", "boxes"))


def test_seed_coco_refuses_a_gap_in_the_class_numbers(cfg, store):
    """시드 COCO 는 카테고리를 목록의 자리로 잇는다 — DB 의 번호(idx)에 빈 자리가 있으면 그 뒤 클래스의 박스가 다른 번호(빈 번호)로
    검수 없이 승인돼 들어갔다(2026-12-04 독립 검증 V6[2]). 이제 넣지 않고 까닭을 말한다."""
    import sqlite3

    import pytest

    from autolabel.ingest import ingest
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("DELETE FROM classes WHERE idx = ?", (last,))
    finally:
        con.close()
    seed_with(cfg, "vest")
    with pytest.raises(RuntimeError, match=f"시드 COCO 를 넣지 않았습니다 — .*빈 번호 {last}"):
        ingest(cfg, store)
    assert table_rows(store) == (0, 0)


def test_seed_coco_stops_when_its_class_is_removed_before_the_write(cfg, store, monkeypatch):
    """시드 COCO 는 카테고리 이름을 읽어 둔 목록의 번호로 잇는다 — 그 뒤 쓰기 전에 다른 프로세스(다른 서버·CLI 스캔)가 맨 끝 클래스를
    지우면 그 박스가 목록 밖 번호로 승인돼 들어가, 다음에 더한 클래스가 그 박스를 말없이 가져갔다(2026-12-04 독립 검증 V6[3] — 같은
    서버 안은 class_lock 이 막는다). 이제 쓰는 트랜잭션 안에서 번호를 보고(`ingest_batch(check_classes=True)`) 한 장도 안 넣고 까닭을
    말한다."""
    import pytest

    from autolabel.ingest import ingest
    from autolabel.store import Store
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops"])                                   # 화면에서 더한 클래스 — 설정에는 없다
    seed_with(cfg, "oops")
    real = Store.ingest_batch
    fired = []

    def removed_first(self, items, **kw):                                   # 다시 들어오면 그대로 넘긴다(tests/CLAUDE.md)
        if not fired:
            fired.append(True)
            Store(cfg.db).remove_last_class(last, "oops")                  # 읽은 뒤·쓰기 전 — 다른 프로세스의 지우기
        return real(self, items, **kw)

    monkeypatch.setattr(Store, "ingest_batch", removed_first)
    with pytest.raises(RuntimeError, match="시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 10"):
        ingest(cfg, store)
    assert fired and table_rows(store) == (0, 0) and store.get_classes() == CLASSES
