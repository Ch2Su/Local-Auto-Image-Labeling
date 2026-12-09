"""검수 우선순위(uncertainty — 목록 왼쪽 색)는 가릴 영역이 학습에서 빼는 박스를 세지 않는다 (2026-12-07 사용자 요청).

애매한 자동 박스를 가릴 영역(M)으로 덮어도 목록의 색이 그 박스의 낮은 신뢰도로 매겨져 주황·빨강으로 남았다 — 저장할 때 우선순위를
박스 전부로 다시 매겼다. 이제 `store.scored_boxes`(`masks.drops` — 박스 넓이의 반 이상이 덮인 것을 뺀다)로 센 박스로만 매기고, 쓰는
트랜잭션 안에서 **쓴 뒤의** 영역을 읽는다(`store._score_now`). 길마다: 박스 저장(PUT — 영역만 바꾼 저장 포함)·영역 템플릿 적용과
그 되돌리기·같은 자리 일괄 클래스 바꾸기·자동 라벨링.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from autolabel.scoring import image_uncertainty
from autolabel.store import scored_boxes
from autolabel.yolo_io import Box

ORIGIN = "http://127.0.0.1:7860"
SURE = {"cls": 2, "cx": 0.25, "cy": 0.5, "w": 0.2, "h": 0.2, "conf": 0.95, "origin": "auto"}
VAGUE = {"cls": 2, "cx": 0.75, "cy": 0.5, "w": 0.2, "h": 0.2, "conf": 0.5, "origin": "auto"}
OVER_VAGUE = {"x1": 0.6, "y1": 0.35, "x2": 0.9, "y2": 0.65}           # VAGUE 를 통째로 덮는다
EDGE_VAGUE = {"x1": 0.8, "y1": 0.35, "x2": 0.9, "y2": 0.65}           # VAGUE 의 1/4 쯤만 — 학습에 그대로 들어간다


def score(boxes) -> float:
    return image_uncertainty([b.conf for b in boxes])               # 서버 score_of 와 같은 기본 띠(0.30·0.80·0.60)


def as_box(d: dict) -> Box:
    return Box(**d)


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def unc(store, image_id) -> float:
    return store.get_image(image_id)["uncertainty"]


def test_masking_a_vague_box_takes_it_out_of_the_list_colour(client, store, add_image):
    """그 요청을 다시 내는 입력: 확실한 박스와 애매한 박스, 애매한 쪽을 영역으로 덮는다. 고치기 전에는 덮은 뒤에도 값이 그대로였다."""
    i = add_image("u1.jpg", status="pending")
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE]}).status_code == 200
    both = unc(store, i)
    assert both == score([as_box(SURE), as_box(VAGUE)]) and both > 0.4
    # 영역만 더한 저장(박스는 그대로)도 다시 매긴다
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE], "masks": [OVER_VAGUE]}).status_code == 200
    assert unc(store, i) == score([as_box(SURE)]) < both
    # masks 를 안 싣는 다음 저장(영역 그대로)도 DB 의 영역으로 센다
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE]}).status_code == 200
    assert unc(store, i) == score([as_box(SURE)])
    # 영역을 지우면 다시 센다
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE], "masks": []}).status_code == 200
    assert unc(store, i) == both


def test_the_save_reply_carries_the_new_score_for_the_list_row(client, store, add_image):
    """저장 응답에 다시 매긴 우선순위를 싣는다 — 화면(app.js saveBoxes → setRowBoxes)이 목록 줄의 색을 그 값으로 바꾼다. 전에는 박스 수만
    실어 가릴 영역만 바꾼 저장은 DB 값이 바뀌어도 목록을 다시 받기 전까지 색이 그대로였다(2026-12-07 리뷰). 되돌리기 응답도 같다."""
    i = add_image("u6.jpg", status="pending")
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE]})
    both = score([as_box(SURE), as_box(VAGUE)])
    assert r.status_code == 200 and r.json()["uncertainty"] == both == unc(store, i)
    r = client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE], "masks": [OVER_VAGUE]})
    assert r.json()["uncertainty"] == score([as_box(SURE)]) == unc(store, i) != both
    entry = store.box_history(i)[0]                       # 맨 위 = 마지막 저장(영역을 더한 것) — 그 전으로
    r = client.post(f"/api/images/{i}/history/{entry['id']}/restore",
                    json={"which": "before", "rev": store.get_image(i)["rev"]})
    assert r.status_code == 200, r.text
    assert r.json()["uncertainty"] == unc(store, i) == both


def test_a_mask_that_covers_less_than_half_does_not_change_it(client, store, add_image):
    i = add_image("u2.jpg", status="pending")
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE, VAGUE], "masks": [EDGE_VAGUE]}).status_code == 200
    assert unc(store, i) == score([as_box(SURE), as_box(VAGUE)])


def test_every_box_masked_counts_like_an_empty_image(client, store, add_image):
    i = add_image("u3.jpg", status="pending")
    over_sure = {"x1": 0.1, "y1": 0.35, "x2": 0.4, "y2": 0.65}
    assert client.put(f"/api/images/{i}/boxes", json={"boxes": [SURE], "masks": [over_sure]}).status_code == 200
    assert unc(store, i) == score([]) == 0.6 != score([as_box(SURE)])


def test_mask_template_and_its_revert_rescore(store, add_image):
    i = add_image("u4.jpg", status="pending", boxes=[as_box(SURE), as_box(VAGUE)])
    store.set_boxes(i, [as_box(SURE), as_box(VAGUE)], uncertainty=score([as_box(SURE), as_box(VAGUE)]))
    before = unc(store, i)
    out = store.apply_mask_template([i], [(0.6, 0.35, 0.9, 0.65)], mode="add", batch="tpl-1", score=score)
    assert out["changed"] == 1 and unc(store, i) == score([as_box(SURE)])
    reverted, skipped = store.revert_batch("tpl-1", score=score)
    assert (reverted, skipped) == (1, 0) and store.get_masks(i) == [] and unc(store, i) == before


def test_set_masks_rescores_with_the_masks_it_wrote(store, add_image):
    """`set_masks`(tools/mask_images.py 가 부른다)도 score 를 주면 쓴 뒤의 영역으로 다시 매긴다 (2026-12-09 Gemini 묶음 15 P2-6) — 전에는
    updated_at 만 바꿔, 애매한 예측 박스를 덮어 학습에서 뺀 장이 목록에서 계속 붉었다. score 를 안 주면 전처럼 그대로 둔다."""
    i = add_image("u7.jpg", status="pending", boxes=[as_box(SURE), as_box(VAGUE)])
    store.set_boxes(i, [as_box(SURE), as_box(VAGUE)], uncertainty=score([as_box(SURE), as_box(VAGUE)]))
    both = unc(store, i)
    assert store.set_masks(i, [(0.6, 0.35, 0.9, 0.65)], score=score)
    assert unc(store, i) == score([as_box(SURE)]) < both
    assert store.set_masks(i, [], score=score) and unc(store, i) == both
    assert store.set_masks(i, [(0.6, 0.35, 0.9, 0.65)]) and unc(store, i) == both      # score 없이 — 그대로


def test_mask_images_tool_rescores_the_images_it_masks(cfg, store, add_image, monkeypatch, tmp_path):
    """tools/mask_images.py --apply 가 넣은 장의 우선순위를 다시 매긴다(P2-6) — 검수 서버의 score_of 와 같은 설정 띠."""
    import sys

    import cv2
    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import mask_images

    i = add_image("u8.jpg", status="pending", boxes=[as_box(SURE), as_box(VAGUE)], folder=cfg.db.parent)
    path = Path(store.get_image(i)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".jpg", np.full((100, 100, 3), 90, np.uint8))[1].tofile(str(path))     # 100×100 진짜 그림(영역 픽셀을 잰다)
    store.set_boxes(i, [as_box(SURE), as_box(VAGUE)], uncertainty=score([as_box(SURE), as_box(VAGUE)]))
    monkeypatch.setattr(mask_images.Config, "load", staticmethod(lambda _path=None: cfg))
    monkeypatch.setattr(sys, "argv", ["mask_images.py", "--mask", f"{i}:60,35,90,65", "--apply"])
    assert mask_images.main() == 0
    assert len(store.get_masks(i)) == 1 and unc(store, i) == score([as_box(SURE)])


def test_bulk_class_change_rescores_without_masked_boxes(store, add_image):
    i = add_image("u5.jpg", status="pending", boxes=[as_box(SURE), as_box(VAGUE)])
    store.set_masks(i, [(0.6, 0.35, 0.9, 0.65)])
    with store.connect() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM boxes WHERE image_id=? ORDER BY id", (i,))]
    assert store.set_class_bulk({i: ids[:1]}, 3, batch="bulk-1", score=score) == 1
    # 바꾼 박스는 사람 박스(conf 없음), 남은 애매한 박스는 덮여 빠진다 → 신뢰도 있는 박스가 없어 0(scoring)
    assert unc(store, i) == 0.0


def test_scored_boxes_uses_the_same_rule_as_training():
    from autolabel.masks import split_boxes

    boxes = [as_box(SURE), as_box(VAGUE)]
    for rects in ([], [(0.6, 0.35, 0.9, 0.65)], [(0.8, 0.35, 0.9, 0.65)], [(0.0, 0.0, 1.0, 1.0)]):
        assert scored_boxes(boxes, rects) == split_boxes(boxes, rects)[0]


def test_autolabel_scores_only_boxes_left_after_masks(cfg, store, add_image):
    """자동 라벨링이 매기는 우선순위도 — 영역이 덮은 자리의 애매한 예측은 세지 않는다(박스는 그대로 저장한다)."""
    torch = pytest.importorskip("torch")
    results = pytest.importorskip("ultralytics.engine.results")
    from autolabel.predictor import AutoLabeler

    from helpers import CLASSES

    W, H = 1000, 800
    dets = [[150, 320, 350, 480, 0.95, 0], [650, 320, 850, 480, 0.5, 0]]      # SURE·VAGUE 자리(정규화 같은 값)
    i = add_image("u6.jpg", status="unlabeled", size=(W, H))
    store.set_masks(i, [(0.6, 0.35, 0.9, 0.65)])
    path = Path(store.get_image(i)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    labeler = AutoLabeler(cfg, store)
    labeler._model = SimpleNamespace(names=dict(enumerate(CLASSES)), predict=lambda source=None, **kw: [SimpleNamespace(
        boxes=results.Boxes(torch.tensor(dets, dtype=torch.float32), orig_shape=(H, W)))])
    report = labeler.run(statuses=("unlabeled",))
    assert report.processed == 1 and len(store.get_boxes(i)) == 2
    assert unc(store, i) == pytest.approx(image_uncertainty([0.95]), abs=1e-6)
