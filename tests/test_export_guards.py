"""내보내기(export.py)가 원본을 지우거나 덮지 않게 (2026-11-29, Gemini 리뷰 #3·#5).

- 내보내기는 다시 쓸 때 `images/`·`labels/` 를 통째로 비운다. 그래서 내보낼 폴더가 프로젝트 데이터 폴더(DB 폴더·미라벨·정리·시드·
  학습 세트)와 같거나 그 안·위면 거절한다 — 새 프로젝트의 빈 `labeled/` 로 한 번 내보낸 뒤 정리가 원본을 그 아래로 옮기고 다시
  내보내면 원본이 통째로 지워졌다.
- 같은 이름은 해시를 붙여 가르는데, 그 해시 이름이 이미 있으면(정리가 같은 공식으로 붙인 `frame__<해시>`) 번호를 더 붙인다 — 전에는
  앞의 그림·라벨을 조용히 덮고 두 분할 목록이 같은 파일을 가리켰다.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from PIL import Image

from autolabel.export import export_yolo
from helpers import box


def jpeg(path: Path, colour) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), colour).save(path, "JPEG")
    return path


def approved(store, path: Path, split: str, cls: int) -> int:
    store.ingest_batch([{"path": str(path), "source": "collected", "width": 16, "height": 16, "status": "approved",
                         "boxes": [box(cls=cls)], "camera": None}])
    with store.connect() as con:
        i = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
    store.set_splits([(i, split)])
    return i


@pytest.mark.parametrize("where", ["labeled", "labeled_images", "db_folder", "unlabeled", "dataset", "parent_of_data",
                                   "seed_inside"])
def test_export_refuses_project_data_folders(cfg, store, tmp_path, where):
    out = {"labeled": cfg.labeled, "labeled_images": cfg.labeled / "images", "db_folder": cfg.db.parent,
           "unlabeled": cfg.unlabeled, "dataset": cfg.dataset, "parent_of_data": cfg.db.parent.parent,
           "seed_inside": cfg.seed_images / "out"}[where]
    with pytest.raises(RuntimeError, match="겹쳐 내보내지 않습니다"):
        export_yolo(cfg, store, out)
    assert not (out / "export_info.json").exists()


def test_a_new_folder_inside_the_db_folder_is_fine(cfg, store, tmp_path):
    """DB 폴더 안이라도 그림 폴더(미라벨·정리·시드)·학습 세트와 겹치지 않는 새 폴더는 된다 — 그림은 그 아래에만 있다."""
    out = cfg.db.parent / "labels_only"
    rep = export_yolo(cfg, store, out)
    assert rep.out_dir == out and (out / "export_info.json").exists()


def test_a_tidy_style_hashed_name_does_not_get_overwritten(cfg, store, tmp_path):
    """id 1 `labeled/images/frame.jpg`, id 2 정리가 이름을 피해 옮긴 `labeled/images/frame__<H>.jpg`(H = 그때의 미라벨 경로 해시),
    id 3 같은 미라벨 자리에 새로 들어온 `frame.jpg` — 셋 다 다른 이름으로 나가고 train·val 목록이 같은 파일을 가리키지 않는다."""
    again = cfg.unlabeled / "frame.jpg"
    h = hashlib.sha1(str(again).encode()).hexdigest()[:8]
    a = approved(store, jpeg(cfg.labeled / "images" / "frame.jpg", (255, 0, 0)), "train", 0)
    b = approved(store, jpeg(cfg.labeled / "images" / f"frame__{h}.jpg", (0, 255, 0)), "train", 1)
    c = approved(store, jpeg(again, (0, 0, 255)), "val", 2)
    out = tmp_path / "exported"
    rep = export_yolo(cfg, store, out, with_images=True)
    assert rep.images == 3
    names = sorted(p.stem for p in (out / "images").iterdir())
    assert len(names) == 3 and names == sorted(p.stem for p in (out / "labels").iterdir())
    colours = {p.stem: Image.open(p).convert("RGB").getpixel((8, 8)) for p in (out / "images").iterdir()}
    assert sorted(max(range(3), key=lambda k: v[k]) for v in colours.values()) == [0, 1, 2]     # 빨강·초록·파랑 하나씩
    train = (out / "train.txt").read_text(encoding="utf-8").split()
    val = (out / "val.txt").read_text(encoding="utf-8").split()
    assert len(train) == 2 and len(val) == 1 and not set(train) & set(val)
    assert {a, b, c}


def test_export_with_images_leaves_out_files_outside_the_picture_folders(cfg, store, tmp_path):
    """이미지를 함께 내보낼 때 그림 폴더(Config.image_roots) 밖의 path 는 복사하지 않고 빼고 알린다 (2026-11-29, Gemini 리뷰 #3-2 —
    내보내기는 밖으로 나가는 길이라 받은 DB 가 가리키는 아무 파일이나 실어 보내지 않는다). 설정 data.image_roots 에 적으면 나간다."""
    inside = approved(store, jpeg(cfg.unlabeled / "a.jpg", (255, 0, 0)), "train", 0)
    secret = approved(store, jpeg(tmp_path / "secret" / "s.jpg", (0, 255, 0)), "train", 0)
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=True)
    assert rep.images == 1 and rep.outside == [str(tmp_path / "secret" / "s.jpg")]
    assert sorted(p.stem for p in (tmp_path / "out" / "images").iterdir()) == ["a"]
    assert "data.image_roots" in rep.summary()
    cfg.raw["data"]["image_roots"] = [*cfg.raw["data"]["image_roots"], str(tmp_path / "secret")]
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=True)
    assert rep.images == 2 and rep.outside == []
    assert {inside, secret}


def test_a_masked_test_image_without_its_original_is_left_out_of_a_label_only_export(cfg, store, tmp_path):
    """라벨만 내보낼 때 원본이 없는 test 이미지에 가릴 영역이 있으면 채점에서 뺄 자리 그림(ignore/)을 못 쓴다 — 그 라벨만 나가면 그
    자리의 예측이 전부 헛 박스로 세지니 라벨도 쓰지 않고 '원본 없음' 으로 알린다(2026-11-29, Gemini 리뷰)."""
    path = cfg.unlabeled / "t.jpg"
    i = approved(store, jpeg(path, (1, 2, 3)), "test", 0)
    store.set_masks(i, [(0.0, 0.0, 0.5, 0.5)])
    path.unlink()
    rep = export_yolo(cfg, store, tmp_path / "out", with_images=False)
    assert rep.images == 0 and rep.missing == [str(path)]
    assert not list((tmp_path / "out" / "labels").glob("*.txt"))


def test_a_differently_cased_project_folder_is_still_caught_where_normcase_keeps_the_case(cfg, store, tmp_path, monkeypatch):
    """macOS 흉내 (2026-11-30, CI 의 macOS 에서 eval_refiner 가 같은 까닭으로 실패해 찾음) — 디스크는 대소문자를 안 가리는데
    `os.path.normcase` 도 `Path.resolve` 도 적은 글자를 그대로 두는 OS 에서, `LABELED` 로 적은 내보내기 폴더가 정리 폴더 `labeled` 와
    같은 곳인 것을 글자로는 못 본다. `config.inside` 가 있는 폴더끼리 `samefile` 로 한 번 더 본다. 대소문자를 가리는 디스크(Linux)에서는
    정말 다른 폴더라 겹치지 않는다."""
    import os
    import pathlib

    from autolabel.config import inside
    from autolabel.export import project_overlap

    (cfg.labeled / "images").mkdir(parents=True)
    shouted = cfg.labeled.parent / "LABELED"
    case_blind = shouted.exists()                       # 대소문자를 안 가리는 디스크(Windows·macOS 기본)
    monkeypatch.setattr(os.path, "normcase", lambda s: s)
    monkeypatch.setattr(pathlib.Path, "resolve", lambda self, strict=False: type(self)(os.path.abspath(self)))
    assert inside(shouted / "images" / "a.jpg", [cfg.labeled]) is case_blind
    assert (project_overlap(shouted, cfg) is not None) is case_blind
    assert inside(tmp_path / "elsewhere" / "a.jpg", [cfg.labeled]) is False
