"""wsl/train_ignore.py — 가릴 영역을 칠하지 않고 그 자리의 배경 손실만 빼는 학습 (2026-11-28, docs/ignore-loss.md).

본다: 영역 파일 자리(`images` → `ignore_boxes`), 영역을 클래스 −1 로 라벨에 붙이기(꼴이 다르면 멈춤), **가중이 0 인 앵커는 영역 안이고
진짜 박스 밖인 것뿐**(그림마다 따로), RandomPerspective 를 지나도 −1 박스가 따라가는가, 손실에서 **−1 줄이 배정기에 가지 않는가**,
영역이 배경 손실을 실제로 줄이는가(같은 예측에서 영역이 있을 때 분류 손실이 작다)와 박스 손실은 그대로인가, 학습 세트만 바꿔
끼우는가, `--hyp` 읽기. 모델은 Ultralytics 에 든 `yolo26n.yaml` 을 가중치 없이 CPU 로 만든다(내려받는 것 없음).
"""

from __future__ import annotations

import importlib.util
import types
from pathlib import Path

import numpy as np
import pytest

from helpers import ROOT

torch = pytest.importorskip("torch")
pytest.importorskip("ultralytics")


def load():
    spec = importlib.util.spec_from_file_location("train_ignore", ROOT / "wsl" / "train_ignore.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ti():
    return load()


def test_ignore_file_path(ti):
    assert ti.ignore_file("/d/set/images/train/a__1.jpg") == Path("/d/set/ignore_boxes/train/a__1.txt")
    assert ti.ignore_file("/d/images/x/images/val/b.png") == Path("/d/images/x/ignore_boxes/val/b.txt")   # 마지막 images 만


def test_read_and_add_ignore(ti, tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("0.5 0.5 0.2 0.2\n0.1 0.1 0 0.3\n\n", encoding="utf-8")
    boxes = ti.read_ignore(f)
    assert boxes.shape == (1, 4)                                     # 넓이 0 줄은 버린다
    assert ti.read_ignore(tmp_path / "없음.txt").shape == (0, 4)
    label = {"bboxes": np.array([[0.2, 0.2, 0.1, 0.1]], dtype=np.float32), "cls": np.array([[3.0]], dtype=np.float32),
             "segments": [], "bbox_format": "xywh", "normalized": True}
    out = ti.add_ignore(label, boxes)
    assert out["bboxes"].shape == (2, 4) and out["cls"].reshape(-1).tolist() == [3.0, -1.0]
    with pytest.raises(SystemExit):
        ti.add_ignore({**label, "bbox_format": "xyxy"}, boxes)


def test_weights_zero_only_inside_ignore_and_outside_boxes(ti):
    anchors = torch.tensor([[5.0, 5.0], [15.0, 5.0], [25.0, 5.0], [5.0, 15.0]])
    ign = torch.tensor([[0.0, 0.0, 20.0, 10.0]])                      # 앵커 0·1 을 덮는다
    gt = torch.tensor([[10.0, 0.0, 30.0, 10.0]])                      # 앵커 1·2 를 덮는다
    w = ti.ignore_weights(anchors, ign, gt, torch.tensor([0.0]), torch.tensor([0.0]), bs=2)
    assert w.shape == (2, 4, 1)
    assert w[0, :, 0].tolist() == [0.0, 1.0, 1.0, 1.0]                 # 1 은 영역 안이지만 진짜 박스 안이라 그대로
    assert w[1, :, 0].tolist() == [1.0, 1.0, 1.0, 1.0]                 # 다른 그림의 영역은 안 먹는다
    w2 = ti.ignore_weights(anchors, ign, gt, torch.tensor([1.0]), torch.tensor([0.0]), bs=2)
    assert w2[1, :, 0].tolist() == [0.0, 0.0, 1.0, 1.0]                # 그림 1 에는 진짜 박스가 없다


def test_ignore_boxes_ride_through_random_perspective(ti):
    from ultralytics.data.augment import RandomPerspective
    from ultralytics.utils.instance import Instances

    img = np.zeros((128, 128, 3), dtype=np.uint8)
    label = {"img": img, "cls": np.array([[2.0], [-1.0]], dtype=np.float32),
             "instances": Instances(np.array([[20, 20, 60, 60], [70, 70, 110, 110]], dtype=np.float32),
                                    np.zeros((0, 1000, 2), dtype=np.float32), None, bbox_format="xyxy", normalized=False)}
    out = RandomPerspective(degrees=0, translate=0.05, scale=0.1, shear=0, perspective=0)(label)
    assert sorted(out["cls"].reshape(-1).tolist()) == [-1.0, 2.0]


@pytest.fixture(scope="module")
def tiny(ti):
    """yolo26n(가중치 없음, CPU)의 E2E 손실과 학습 모드 예측 하나."""
    from ultralytics.nn.tasks import DetectionModel

    _, IgnoreLoss, IgnoreModel, _ = ti.build_classes()
    torch.manual_seed(0)
    model = IgnoreModel("yolo26n.yaml", nc=3, verbose=False)
    model.args = types.SimpleNamespace(box=7.5, cls=0.5, dfl=1.5, epochs=10)
    model.train()
    preds = model(torch.zeros(2, 3, 64, 64))
    return model, IgnoreLoss, preds


def batch_of(boxes, cls, idx):
    return {"cls": torch.tensor(cls, dtype=torch.float32).view(-1, 1),
            "bboxes": torch.tensor(boxes, dtype=torch.float32).view(-1, 4),
            "batch_idx": torch.tensor(idx, dtype=torch.float32)}


def test_loss_uses_ignore_and_keeps_minus_one_from_the_assigner(ti, tiny, monkeypatch):
    model, IgnoreLoss, preds = tiny
    crit = model.init_criterion()
    assert type(crit.one2many).__name__ == "IgnoreLoss" and type(crit.one2one).__name__ == "IgnoreLoss"
    loss_fn = crit.one2many
    p = loss_fn.parse_output(preds)["one2many"] if "one2many" in loss_fn.parse_output(preds) else loss_fn.parse_output(preds)
    seen = []
    real_assigner = loss_fn.assigner.forward

    def spy(pd_scores, pd_bboxes, anc_points, gt_labels, gt_bboxes, mask_gt, **kw):
        seen.append(gt_labels[mask_gt.bool().squeeze(-1)].min().item() if mask_gt.any() else None)
        return real_assigner(pd_scores, pd_bboxes, anc_points, gt_labels, gt_bboxes, mask_gt, **kw)

    monkeypatch.setattr(loss_fn.assigner, "forward", spy)
    plain = batch_of([[0.25, 0.25, 0.2, 0.2]], [1.0], [0.0])
    with_ign = batch_of([[0.25, 0.25, 0.2, 0.2], [0.75, 0.75, 0.5, 0.5], [0.5, 0.5, 1.0, 1.0]],
                        [1.0, -1.0, -1.0], [0.0, 0.0, 1.0])
    _, l_plain, _ = loss_fn.get_assigned_targets_and_loss(p, plain)
    _, l_ign, _ = loss_fn.get_assigned_targets_and_loss(p, with_ign)
    assert seen and all(v is None or v >= 0 for v in seen)            # −1 줄은 배정기에 안 간다
    assert loss_fn.last_ignored > 0.5                                # 그림 1 은 통째, 그림 0 은 1/4 남짓
    assert l_ign[1] < l_plain[1]                                      # 배경 손실이 줄었다
    assert torch.allclose(l_ign[0], l_plain[0]) and torch.allclose(l_ign[2], l_plain[2])   # 박스 손실은 그대로
    assert loss_fn.class_weights is None                              # 호출 뒤 훅을 되돌린다


def test_only_the_train_dataset_is_swapped(ti, monkeypatch):
    from ultralytics.data.dataset import YOLODataset
    from ultralytics.models.yolo.detect import DetectionTrainer

    IgnoreDataset, _, _, IgnoreTrainer = ti.build_classes()
    made = []

    def fake_build(self, img_path, mode="train", batch=None):
        ds = YOLODataset.__new__(YOLODataset)
        ds.im_files = []
        made.append(ds)
        return ds

    monkeypatch.setattr(DetectionTrainer, "build_dataset", fake_build)
    tr = IgnoreTrainer.__new__(IgnoreTrainer)
    assert type(tr.build_dataset("x", "train")).__name__ == "IgnoreDataset"
    assert type(tr.build_dataset("x", "val")) is YOLODataset


def test_saved_model_is_a_plain_detection_model(ti, monkeypatch):
    """저장 직전에 EMA 를 평범한 DetectionModel 로(손실 객체도 비움) — 이 스크립트 없이 열리게 (2026-11-28 에 겪음)."""
    from ultralytics.models.yolo.detect import DetectionTrainer
    from ultralytics.nn.tasks import DetectionModel

    _, _, IgnoreModel, IgnoreTrainer = ti.build_classes()
    ema_model = IgnoreModel("yolo26n.yaml", nc=3, verbose=False)
    ema_model.criterion = object()
    seen = {}
    monkeypatch.setattr(DetectionTrainer, "save_model", lambda self: seen.update(cls=type(self.ema.ema),
                                                                                    crit=self.ema.ema.criterion))
    tr = IgnoreTrainer.__new__(IgnoreTrainer)
    tr.ema = types.SimpleNamespace(ema=ema_model)
    tr.save_model()
    assert seen == {"cls": DetectionModel, "crit": None}


def test_parse_hyp(ti):
    assert ti.parse_hyp(["epochs=100", "lr0=0.01", "amp=true", "optimizer=auto"]) == {
        "epochs": 100, "lr0": 0.01, "amp": True, "optimizer": "auto"}
    with pytest.raises(SystemExit):
        ti.parse_hyp(["epochs"])


def test_cache_false_is_false(ti):
    """`--cache false` 는 글자가 아니라 False 로 넘긴다(train_wsl.py 와 같다 — 2026-12-12 리뷰)."""
    assert [ti.cache_value(v) for v in ("ram", "disk", "false")] == ["ram", "disk", False]
