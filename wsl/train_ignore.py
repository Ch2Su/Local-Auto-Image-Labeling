#!/usr/bin/env python3
"""가릴 영역을 칠하지 않고 그 자리의 '배경' 손실만 빼고 학습한다 — Stage 1 I 팔 (사용자 'I만 구현·실행').

설계는 docs/ignore-loss.md. `train_wsl.py` 처럼 **프로젝트 코드를 import 하지 않는다**(Ultralytics 만).

- **영역 운반.** 학습 세트 옆의 `ignore_boxes/<분할>/<이름>.txt`(정규화 cx cy w h — `runs/ignore_1128/make_sets.py` 가 쓴다)를
  **클래스 −1 박스**로 학습 라벨에 섞는다(`IgnoreDataset.update_labels_info` — 캐시 뒤라 라벨 검사를 안 거친다). 그러면 Mosaic·
  RandomPerspective·뒤집기가 진짜 박스처럼 옮기고 자른다(잘려 원래 넓이의 10% 아래로 남은 조각은 Ultralytics 가 버린다).
  **학습 세트에만** 넣는다 — val 에 넣으면 검증기가 정답으로 센다.
- **손실.** `IgnoreLoss.get_assigned_targets_and_loss` 가 배치의 −1 줄을 떼어 영역으로 쓰고, **그림 b 의 영역 안이고 그 그림의 어느
  진짜 박스 안에도 없는 앵커**의 분류 손실 가중을 0 으로 해 Ultralytics 의 `class_weights` 훅(`bce_loss *= self.class_weights`)에
  호출 동안만 넣는다. −1 줄을 뺀 배치로 부모를 부르니 배정기·박스 손실은 진짜 박스만 본다. YOLO26 의 `E2ELoss(model, loss_fn=…)` 로
  one2many·one2one 둘 다 이 손실을 쓴다.
- **Ultralytics 판에 묶여 있다**(8.4.212 에서 만들고 8.4.228 에서 아래 자리를 소스로 다시 보고 `tests/test_train_ignore.py` 통과, 2026-12-06) — `v8DetectionLoss.get_assigned_targets_and_loss` 의 `class_weights` 곱, `YOLODataset.
  update_labels_info`, `E2ELoss` 의 `loss_fn`, `DetectionTrainer.get_model`/`build_dataset`/`plot_training_samples`. 판을 올리면 이것들과
  `tests/test_train_ignore.py` 부터 볼 것. 시작 때 판이 다르면 알린다.
- 이어 학습(resume.pt)·정지 파일은 넣지 않았다(실험용 — 정해 둔 epoch 끝까지 돌고 last.pt 로 잰다).

  python3 train_ignore.py --data ~/datasets/ign_f0/data.yaml --model <저장소>/weights/yolo26m.pt --project <폴더> --name ign_f0 \\
      --workers 8 --cache ram --hyp epochs=100 batch=5 imgsz=1280 …
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("YOLO_AUTOINSTALL", "false")       # Ultralytics 를 import 하기 전에 (autolabel·train_wsl.py 와 같은 기본)

TESTED_ULTRALYTICS = "8.4.228"
IGNORE_CLS = -1.0
IGNORE_DIR = "ignore_boxes"


def ignore_file(im_file: str) -> Path:
    """그림 경로 …/images/<분할>/<이름>.jpg → …/ignore_boxes/<분할>/<이름>.txt (라벨 경로를 구하는 Ultralytics 규칙과 같은 꼴)."""
    p = Path(im_file)
    parts = list(p.parts)
    k = len(parts) - 1 - parts[::-1].index("images")
    parts[k] = IGNORE_DIR
    return Path(*parts).with_suffix(".txt")


def read_ignore(path: Path):
    """정규화 cx cy w h 줄들 → (n, 4) float32. 없으면 (0, 4)."""
    import numpy as np

    if not path.exists():
        return np.zeros((0, 4), dtype=np.float32)
    rows = [[float(v) for v in line.split()] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    arr = np.array(rows, dtype=np.float32).reshape(-1, 4)
    return arr[(arr[:, 2] > 0) & (arr[:, 3] > 0)]


def add_ignore(label: dict, boxes) -> dict:
    """라벨(update_labels_info 에 들어오는 꼴 — bboxes 는 정규화 xywh, cls 는 (n, 1))에 영역을 클래스 −1 로 붙인다."""
    import numpy as np

    if len(boxes) == 0:
        return label
    if label.get("bbox_format", "xywh") != "xywh" or not label.get("normalized", True):
        raise SystemExit("[중단] 라벨 꼴이 정규화 xywh 가 아니다 — Ultralytics 판이 달라졌는지 볼 것(train_ignore.py 머리말)")
    if len(label.get("segments") or []):
        raise SystemExit("[중단] 분할(segments) 라벨에는 영역을 섞지 않는다 — 검출 세트만")
    label["bboxes"] = np.concatenate([label["bboxes"].reshape(-1, 4), boxes.astype(np.float32)], 0)
    label["cls"] = np.concatenate([label["cls"].reshape(-1, 1),
                                   np.full((len(boxes), 1), IGNORE_CLS, dtype=label["cls"].dtype)], 0)
    return label


def ignore_weights(anchor_xy, ign_xyxy, gt_xyxy, ign_img, gt_img, bs: int):
    """(bs, 앵커, 1) 가중 — 그림 b 의 영역 안이고 그 그림의 어느 진짜 박스 안에도 없는 앵커는 0, 나머지는 1.

    anchor_xy (A, 2) 픽셀, ign_xyxy·gt_xyxy (n, 4) 픽셀, ign_img·gt_img (n,) 그림 번호. 경계는 박스 안으로 친다."""
    import torch

    w = torch.ones(bs, anchor_xy.shape[0], 1, device=anchor_xy.device, dtype=anchor_xy.dtype)
    x, y = anchor_xy[:, 0], anchor_xy[:, 1]

    def inside(boxes):                                   # (A,) — 어느 박스 안
        if len(boxes) == 0:
            return torch.zeros_like(x, dtype=torch.bool)
        b = boxes[:, None, :]
        return ((x >= b[..., 0]) & (x <= b[..., 2]) & (y >= b[..., 1]) & (y <= b[..., 3])).any(0)

    for i in range(bs):
        ig = ign_xyxy[ign_img == i]
        if len(ig) == 0:
            continue
        w[i, inside(ig) & ~inside(gt_xyxy[gt_img == i]), 0] = 0
    return w


# Ultralytics 를 이어받은 클래스는 **모듈 최상단**에 둔다 — WSL 의 Python 3.15 는 데이터 로더 워커를 fork 가 아닌 방식으로 띄워
# 데이터셋을 피클로 넘기는데, 함수 안에서 만든 클래스는 피클이 안 된다(2026-11-28 연기 시험에서 PicklingError).
import torch
from ultralytics.data.dataset import YOLODataset
from ultralytics.models.yolo.detect import DetectionTrainer
from ultralytics.nn.tasks import DetectionModel
from ultralytics.utils.loss import E2ELoss, v8DetectionLoss
from ultralytics.utils.ops import xywh2xyxy
from ultralytics.utils.tal import make_anchors


class IgnoreDataset(YOLODataset):
    """학습 세트 — 라벨에 영역(클래스 −1)을 섞는다. 기존 YOLODataset 의 클래스만 바꿔 끼워 쓴다(build_dataset)."""
    inject = True

    def update_labels_info(self, label):
        if self.inject:
            cache = self.__dict__.setdefault("_ignore_cache", {})
            f = label["im_file"]
            if f not in cache:
                cache[f] = read_ignore(ignore_file(f))
            label = add_ignore(label, cache[f])
        return super().update_labels_info(label)


class IgnoreLoss(v8DetectionLoss):
    last_ignored = 0.0              # 마지막 배치에서 가중 0 이 된 앵커 몫(보기용)

    def get_assigned_targets_and_loss(self, preds, batch, **kw):
        cls = batch["cls"].view(-1)
        ign = cls < 0
        if not bool(ign.any()):
            self.last_ignored = 0.0
            return super().get_assigned_targets_and_loss(preds, batch, **kw)
        keep = ~ign
        real = dict(batch)
        real["cls"] = batch["cls"][keep]
        real["bboxes"] = batch["bboxes"][keep]
        real["batch_idx"] = batch["batch_idx"][keep]
        anchor_points, stride_tensor = make_anchors(preds["feats"], self.stride, 0.5)
        hw = torch.tensor(preds["feats"][0].shape[2:], device=self.device, dtype=torch.float32) * self.stride[0]
        scale = hw[[1, 0, 1, 0]]
        boxes = batch["bboxes"].to(self.device).float()
        idx = batch["batch_idx"].to(self.device).view(-1)
        bs = preds["boxes"].shape[0]
        w = ignore_weights((anchor_points * stride_tensor).float(), xywh2xyxy(boxes[ign] * scale),
                           xywh2xyxy(boxes[keep] * scale), idx[ign], idx[keep], bs)
        self.last_ignored = float((w == 0).float().mean())
        prev = self.class_weights
        self.class_weights = w.to(preds["scores"].dtype) if prev is None else w.to(preds["scores"].dtype) * prev
        try:
            return super().get_assigned_targets_and_loss(preds, real, **kw)
        finally:
            self.class_weights = prev


class IgnoreModel(DetectionModel):
    def init_criterion(self):
        if getattr(self.model[-1], "one2one_cv2", None) is not None:
            return E2ELoss(self, IgnoreLoss)
        return IgnoreLoss(self)


class IgnoreTrainer(DetectionTrainer):
    def get_model(self, cfg=None, weights=None, verbose=True):
        from ultralytics.utils import RANK

        model = self.set_model_names_for_load(
            IgnoreModel(cfg, nc=self.data["nc"], ch=self.data["channels"], verbose=verbose and RANK == -1))
        if weights:
            model.load(weights)
        return model

    def build_dataset(self, img_path, mode="train", batch=None):
        ds = super().build_dataset(img_path, mode, batch)
        if mode == "train":
            if type(ds) is not YOLODataset:
                raise SystemExit(f"[중단] 학습 세트가 {type(ds).__name__} 다 — YOLODataset 만 바꿔 끼운다")
            ds.__class__ = IgnoreDataset
            n = sum(1 for f in ds.im_files if ignore_file(f).exists())
            print(f"[영역] 학습 그림 {len(ds.im_files)}장 중 {n}장에 영역 파일", flush=True)
        return ds

    def save_model(self):
        """저장되는 것은 EMA 모델이다 — 그 클래스를 평범한 `DetectionModel` 로 두어 이 스크립트 없이도 열리게 한다(2026-11-28: 처음
        다섯 fold 의 last.pt 는 `__main__.IgnoreModel` 로 저장돼 다른 곳에서 못 열었다 — runs/ignore_1128/plain_ckpt.py 로 바꿨다).
        EMA 는 손실을 학습에 쓰지 않는다(검증 손실은 영역이 없는 val 이라 기본 손실과 같다)."""
        ema = getattr(getattr(self, "ema", None), "ema", None)
        if ema is not None:
            if type(ema) is not DetectionModel:
                ema.__class__ = DetectionModel
            if getattr(ema, "criterion", None) is not None:
                ema.criterion = None
        return super().save_model()

    def plot_training_samples(self, batch, ni):
        keep = batch["cls"].view(-1) >= 0                 # 그림에는 영역을 그리지 않는다(클래스 −1 이름이 없다)
        shown = dict(batch)
        for k in ("cls", "bboxes", "batch_idx"):
            shown[k] = batch[k][keep]
        return super().plot_training_samples(shown, ni)


def build_classes():
    """(IgnoreDataset, IgnoreLoss, IgnoreModel, IgnoreTrainer) — 테스트가 쓴다."""
    return IgnoreDataset, IgnoreLoss, IgnoreModel, IgnoreTrainer


def parse_hyp(tokens: list[str]) -> dict:
    out = {}
    for t in tokens:
        k, sep, v = t.partition("=")
        if not sep:
            raise SystemExit(f"[중단] --hyp 는 KEY=VALUE: {t}")
        low = v.lower()
        if low in ("true", "false"):
            out[k] = low == "true"
        else:
            try:
                out[k] = int(v)
            except ValueError:
                try:
                    out[k] = float(v)
                except ValueError:
                    out[k] = v
    return out


def cache_value(text: str):
    """`--cache` 글자를 Ultralytics 값으로 — "false" 는 False(train_wsl.py 와 같다). 전에는 글자 "false" 를 그대로 넘겼다 — 8.4.228 은
    "ram"·"disk" 만 보니 해는 없었지만 판이 바뀌면 참으로 읽을 수 있다(2026-12-12 리뷰)."""
    return False if text == "false" else text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--cache", default="ram", choices=["ram", "disk", "false"])     # train_wsl.py 와 같은 셋
    ap.add_argument("--device", default="0")
    ap.add_argument("--hyp", nargs="*", default=[])
    args = ap.parse_args()

    import ultralytics

    if ultralytics.__version__ != TESTED_ULTRALYTICS:
        print(f"[알림] Ultralytics {ultralytics.__version__} — 이 스크립트는 {TESTED_ULTRALYTICS} 로만 확인했다(머리말)", flush=True)
    _, _, _, IgnoreTrainer = build_classes()
    overrides = {"model": args.model, "data": args.data, "project": args.project, "name": args.name,
                 "workers": args.workers, "cache": cache_value(args.cache), "device": args.device, "exist_ok": False,
                 **parse_hyp(args.hyp)}
    print("KWARGS=" + str(overrides), flush=True)
    trainer = IgnoreTrainer(overrides=overrides)
    trainer.train()
    print(f"끝: {trainer.save_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
