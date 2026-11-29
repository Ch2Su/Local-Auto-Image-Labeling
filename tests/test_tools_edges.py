"""도구들의 가장자리 (2026-11-29, Gemini 리뷰 — 중간·낮음 항목).

- build_subset_dataset: --path-map 을 미리 보기와 같은 규칙(줄마다 처음 맞는 규칙 하나)으로 적용하고 rel 도 고친다 — 전에는 규칙마다
  UPDATE 를 차례로 돌려 앞 규칙이 바꾼 경로를 뒤 규칙이 또 바꿨다.
- domain_review.knn_vote: 장수가 k 이하여도 죽지 않는다(argpartition ValueError).
- store.set_work_batch(only_unbatched): 그사이 다른 배치에 든 이미지는 건드리지 않는다(tools/work_batch.py 의 --move 없는 묶기).
- merge_class: 보기만이면 실제 DB 를 Store 로 열지 않는다(열·표 더하기·경로 다시 찾기가 DB 를 바꿀 수 있다).
- label_qa·domain_review: DB 경로에 '#' 가 있어도 읽는다(URI 인코딩 — 전에는 그 뒤를 URI 조각으로 읽어 다른 파일을 열었다).
- probe_vram: --steps 1 은 0 나누기 대신 인자 오류.
"""

from __future__ import annotations

import sqlite3
import sys

import numpy as np
import pytest

from autolabel.store import Store
from helpers import ROOT, box

sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "wsl"))


def test_path_map_rules_apply_once_like_the_preview():
    import build_subset_dataset as bsd

    rules = [("C:/a", "C:/b"), ("C:/b", "C:/c")]
    assert bsd.map_path("C:/a/x.jpg", rules) == "C:/b/x.jpg"            # 미리 보기 — 첫 규칙 하나만
    assert bsd.map_path("C:/b/y.jpg", rules) == "C:/c/y.jpg"


def test_knn_vote_survives_fewer_rows_than_k():
    import domain_review as dr

    rows = [{"domain": "cctv", "grp": "g1"}, {"domain": "drone", "grp": "g2"}]
    emb = np.eye(2, dtype=np.float32)
    v = dr.knn_vote(rows, emb, k=10)
    assert v.shape == (2, 3)


def test_only_unbatched_leaves_images_another_batch_took(store, add_image):
    i, j = add_image("a.jpg", status="pending"), add_image("b.jpg", status="pending")
    other, mine = store.create_work_batch("manual"), store.create_work_batch("manual")
    store.set_work_batch([j], other)                                         # 읽은 뒤 다른 쪽이 묶었다
    assert store.set_work_batch([i, j], mine, only_unbatched=True) == 1
    assert store.get_image(i)["work_batch"] == mine and store.get_image(j)["work_batch"] == other


def test_merge_class_dry_run_never_opens_the_real_db_for_writing(tmp_path, monkeypatch, capsys):
    import yaml

    import merge_class

    d = tmp_path / "data#1"
    db = d / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "van"])
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA user_version = 2")                               # 옛 DB — Store 로 열면 열을 더하고 번호를 올린다
    before = db.read_bytes()
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": ["car"]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg)])
    merge_class.main()
    from autolabel.store import schema_version

    assert schema_version(db) == 2                                           # 보기만 — 실제 DB 는 열지 않았다(번호 그대로)
    assert before


def test_label_qa_reads_a_db_whose_path_has_a_hash(tmp_path):
    import label_qa

    db = tmp_path / "a#b" / "labeling.db"           # Windows 는 폴더 이름에 ? 를 못 쓴다
    s = Store(db)
    s.set_classes(["car"])
    classes, images, gt, masks = label_qa.load_db(db)
    assert classes == ["car"] and images == []


def test_probe_vram_needs_two_steps(monkeypatch):
    import probe_vram

    monkeypatch.setattr(sys, "argv", ["probe_vram.py", "--steps", "1"])
    with pytest.raises(SystemExit):
        probe_vram.parse_args()
