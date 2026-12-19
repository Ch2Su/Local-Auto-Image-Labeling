"""tools/train_refiner.py·tools/eval_refiner.py — VehicleRefiner 1단계 (2026-11-28, docs/vehicle-refiner.md '4').

본다 — 학습 쪽: 목록 거르기, 주변 사각형이 크롭 안에 남는가(흔들린 박스가 밖으로 나가도 1px), '1280 시야' 배율, 표본 크기·기하,
클래스 가중 평균 1, **torchvision 가중치가 캐시에 없으면 내려받지 않고 멈춘다**, 작은 CNN 으로 CPU 에서 교차 검증을 끝까지
(test fold 는 학습·OOF 에 안 들어가고 final 만 예측), 크롭보다 넓은 --pad 는 멈춤, 있는 결과 폴더는 안 덮음. kNN 머리(11-29)가
온도로 이웃을 가중하는가·교차 검증을 끝까지, `dino:` 백본이 timm 없이는 멈추고 Hugging Face 를 오프라인으로 두는가(가짜 timm).
`ensemble`(11-29)이 softmax 를 평균하고 클래스를 이름으로 맞추며 다른 세트·크롭·fold 면 멈추는가.
평가 쪽: 1:1 짝짓기, 정확 McNemar 값, β 맞추기가 참값 근처, ECE, cross-fit 보정이 그 fold 의 예측을 안 쓰는가, A0 대비 통과
기준(pickup 을 고친 경우 통과·car 재현율을 깎은 경우 미달), `a0` 를 가짜 YOLO 로(크기 다른 그림 건너뛰기·차량 겹침 정리·짝짓기),
`report` 를 끝까지(jsonl 한 줄).

모델·GPU 는 쓰지 않는다(`tinycnn` 은 사전학습 없는 작은 합성곱이다). 그림은 작은 진짜 JPEG.
"""

from __future__ import annotations

import csv
import json
import math
import random
import sqlite3
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

from helpers import ROOT

sys.path.insert(0, str(ROOT / "tools"))
import eval_refiner as ev  # noqa: E402
import train_refiner as tr  # noqa: E402

COLORS = {"car": (200, 40, 40), "pickup": (40, 200, 40), "truck": (40, 40, 200), "bus": (200, 200, 40),
          "responder": (200, 40, 200)}
MANI = ["crop", "image_id", "box_idx", "cls", "camera", "local_only", "group", "fold", "split_ref", "db_split", "domain",
        "captured_at", "origin", "img_w", "img_h", "x1", "y1", "x2", "y2", "long_px", "short_px", "edge",
        "crop_x1", "crop_y1", "crop_x2", "crop_y2"]


def make_crops(root: Path, n_per: int = 6, folds: int = 2, pad: float = 0.15) -> Path:
    """클래스마다 색이 다른 작은 크롭 세트(박스 60×40, 크롭은 15% 넓힘) — fold 0…folds-1 과 test 하나씩."""
    rows = []
    k = 0
    for cls, color in COLORS.items():
        for i in range(n_per + 1):
            fold = "test" if i == n_per else str(i % folds)
            k += 1
            rel = f"crops/{cls}/{k}_0.jpg"
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (78, 52), color).save(root / rel, quality=95)
            x1, y1 = 100.0 + k, 200.0
            rows.append({"crop": rel, "image_id": k, "box_idx": 0, "cls": cls, "camera": f"cam-{k}", "local_only": 0,
                         "group": k, "fold": fold, "split_ref": "new", "db_split": "", "domain": "", "captured_at": "",
                         "origin": "human", "img_w": 2560, "img_h": 1440, "x1": x1, "y1": y1, "x2": x1 + 60, "y2": y1 + 40,
                         "long_px": 60.0, "short_px": 40.0, "edge": 0, "crop_x1": int(x1 - 9), "crop_y1": 194,
                         "crop_x2": int(x1 - 9) + 78, "crop_y2": 246})
    with open(root / "manifest.csv", "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=MANI)
        wr.writeheader()
        wr.writerows(rows)
    (root / "crops_info.json").write_text(json.dumps({"tool": "build_vehicle_crops", "pad": pad, "made_at": "t",
                                                      "source_db": str(root / "db.sqlite")}), encoding="utf-8")
    return root


# ---------------------------------------------------------------- 학습 쪽

def test_manifest_filters_and_geometry(tmp_path):
    crops = make_crops(tmp_path / "c")
    rows = tr.read_manifest(crops, ("car", "pickup"), min_long=48)
    assert {r["cls"] for r in rows} == {"car", "pickup"} and all(r["y"] in (0, 1) for r in rows)
    assert tr.read_manifest(crops, min_long=61) == []
    r = rows[0]
    assert tr.box_in_crop(r) == (9.0, 6.0, 69.0, 46.0)
    g = tr.geom_features(tr.box_in_crop(r), 2560, 1440, (r["crop_x1"], r["crop_y1"]))
    assert g[0] == pytest.approx(math.log(60 / 40)) and g[1] == pytest.approx(60 / 2560) and g[3] == pytest.approx(220 / 1440)


def test_context_rect_stays_inside_and_never_empty():
    assert tr.context_rect((9, 6, 69, 46), 0.15, 78, 52) == (0, 0, 78, 52)
    assert tr.context_rect((20, 10, 40, 30), 0.0, 78, 52) == (20, 10, 40, 30)
    a, t, c, d = tr.context_rect((90, 60, 120, 80), 0.0, 78, 52)          # 흔들려 크롭 밖으로 나간 박스
    assert 0 <= a < c <= 78 and 0 <= t < d <= 52


def test_view_factor_and_sample_shape(tmp_path):
    assert tr.view_factor({"img_w": 2560, "img_h": 1440}, "1280") == 0.5
    assert tr.view_factor({"img_w": 1920, "img_h": 1080}, "1280") == pytest.approx(2 / 3)
    assert tr.view_factor({"img_w": 800, "img_h": 600}, "1280") == 1.0
    assert tr.view_factor({"img_w": 2560, "img_h": 1440}, "native") == 1.0
    crops = make_crops(tmp_path / "c")
    r = tr.read_manifest(crops)[0]
    im = tr.load_images(crops, [r])[r["crop"]]
    a, g1 = tr.make_sample(im, r, imgsz=32, pad=0.15, view="native", train=False, rng=random.Random(0))
    b, g2 = tr.make_sample(im, r, imgsz=32, pad=0.15, view="native", train=False, rng=random.Random(5))
    assert a.size == (32, 32) and a.tobytes() == b.tobytes() and g1 == g2      # 평가는 rng 와 상관없다
    c, _ = tr.make_sample(im, r, imgsz=32, pad=0.15, view="1280", train=True, rng=random.Random(1))
    assert c.size == (32, 32)


def test_class_weights_average_one():
    ys = [0] * 9 + [1] * 4 + [2]
    w = tr.class_weights(ys, 4)
    assert w[3] == 0.0 and w[0] < w[1] < w[2]
    assert sum(w[y] for y in ys) / len(ys) == pytest.approx(1.0)


def test_missing_torchvision_weights_stop_without_downloading(tmp_path, monkeypatch):
    import torch

    monkeypatch.setattr(tr, "tv_cached_file", lambda name: tmp_path / "nope.pth")
    monkeypatch.setattr(torch.hub, "load_state_dict_from_url", lambda *a, **k: pytest.fail("내려받으려 했다"))
    with pytest.raises(SystemExit, match="내려받지 않는다"):
        tr.make_backbone("tv:convnext_tiny")
    with pytest.raises(SystemExit):
        tr.make_backbone("yolo:" + str(tmp_path / "없는.pt"))
    with pytest.raises(SystemExit):
        tr.make_backbone("이상한")


def test_tiny_cross_validation_end_to_end(tmp_path):
    crops = make_crops(tmp_path / "c")
    argv = ["--crops", str(crops), "--name", "t", "--backbone", "tinycnn", "--device", "cpu", "--imgsz", "32",
            "--epochs", "2", "--batch", "8", "--save-final", "--quiet"]
    out = tr.run(tr.parser().parse_args(argv))
    with open(out / "oof.csv", encoding="utf-8", newline="") as f:
        oof = list(csv.DictReader(f))
    assert len(oof) == 30 and {r["fold"] for r in oof} == {"0", "1"}           # 5 클래스 × 6, test 는 빠진다
    assert all(r["pred"] in tr.VEHICLES for r in oof) and "z_responder" in oof[0]
    with open(out / "test_preds.csv", encoding="utf-8", newline="") as f:
        assert {r["fold"] for r in csv.DictReader(f)} == {"test"}
    assert (out / "final.pt").exists()
    cfg = json.loads((out / "config.json").read_text(encoding="utf-8"))
    assert cfg["n_cv"] == 30 and cfg["n_test"] == 5 and cfg["folds_run"] == [0, 1]
    with pytest.raises(SystemExit, match="이미 있습니다"):
        tr.run(tr.parser().parse_args(argv))
    wide = ["--crops", str(crops), "--name", "t2", "--backbone", "tinycnn", "--device", "cpu", "--pad", "0.4"]
    with pytest.raises(SystemExit, match="넓히기"):
        tr.run(tr.parser().parse_args(wide))


@pytest.mark.parametrize("name", ["../escape", "ABS", "sub/x", ".", ""])
def test_run_name_must_be_one_folder_under_runs(tmp_path, name):
    """--name 은 runs/ 바로 아래 이름 하나 (2026-12-01, Gemini 리뷰 묶음 10) — 전에는 `../escape` 에 `--overwrite` 를 주면 runs/ 밖의
    폴더를 새 결과로 갈아 끼우고 옛 내용을 지웠다."""
    crops = make_crops(tmp_path / "c")
    outside = crops / "escape"
    outside.mkdir()
    (outside / "keep.txt").write_text("남의 것", encoding="utf-8")
    if name == "ABS":
        name = str(outside)
    argv = ["--crops", str(crops), "--name", name, "--backbone", "tinycnn", "--device", "cpu", "--imgsz", "32",
            "--epochs", "1", "--batch", "8", "--quiet", "--overwrite"]
    with pytest.raises(SystemExit, match="폴더 이름 하나"):
        tr.run(tr.parser().parse_args(argv))
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "남의 것"
    assert sorted(p.name for p in crops.iterdir() if p.name.startswith(".")) == []    # 옆에 만든 임시 폴더도 없다
    assert not (crops / "runs" / "sub").exists()


def test_geometry_branch_and_freeze_build(tmp_path):
    import torch

    m = tr.build_model("tinycnn", 5, geom=True)
    out = m(torch.zeros(2, 3, 32, 32), torch.zeros(2, 4))
    assert out.shape == (2, 5)
    m2 = tr.build_model("tinycnn", 5, geom=False)
    assert m2(torch.zeros(1, 3, 32, 32), torch.zeros(1, 4)).shape == (1, 5) and m2.geom is None


def mean_color_backbone(spec):
    """특징 = 그림의 평균 색(B×3×1×1) — kNN 이 무엇을 이웃으로 고르는지 손으로 정할 수 있게."""
    from torch import nn

    return nn.AdaptiveAvgPool2d(1), 3, "unit"


def test_knn_head_weights_neighbours_by_temperature(tmp_path, monkeypatch):
    """--head knn (2026-11-29, B5) — 학습 없이 특징 은행을 쌓고, 가까운 k 개를 exp(유사도/T) 로 가중해 클래스별로 더한다.
    한 표(유사도 1, 클래스 1) 대 두 표(유사도 0.9, 클래스 0): T 0.07 이면 가까운 한 표가, T 1 이면 수가 이긴다."""
    import torch

    monkeypatch.setattr(tr, "make_backbone", mean_color_backbone)
    crops = make_crops(tmp_path / "c")
    args = tr.parser().parse_args(["--crops", str(crops), "--name", "k", "--head", "knn", "--device", "cpu",
                                   "--imgsz", "32", "--batch", "8", "--knn-k", "3"])
    rows = tr.read_manifest(crops, args.classes)
    cv = [r for r in rows if r["fold"] != "test"]
    logs = []
    model = tr.train_one(cv, tr.load_images(crops, rows), args, 0, torch.device("cpu"), logs.append)
    assert logs == [{"knn_bank": len(cv), "k": 3, "t": 0.07}] and model.bank.shape == (len(cv), 3)
    assert not any(p.requires_grad for p in model.parameters())          # 학습할 것이 없다
    s = math.sqrt(1 - 0.81)
    model.bank = torch.tensor([[1.0, 0, 0], [0.9, s, 0], [0.9, 0, s]])
    model.labels = torch.tensor([1, 0, 0])
    x = torch.zeros(1, 3, 4, 4)
    x[:, 0] = 1.0                                                          # 평균 색 (1, 0, 0) → 첫 은행 줄과 유사도 1
    z = model(x, torch.zeros(1, 4))
    assert z.shape == (1, 5) and z.exp().sum().item() == pytest.approx(1.0, abs=1e-3)
    assert z.argmax().item() == 1
    args.knn_t = 1.0
    assert model(x, torch.zeros(1, 4)).argmax().item() == 0
    args.knn_k = 1000                                                      # 은행보다 큰 k 도 된다
    assert model(x, torch.zeros(1, 4)).shape == (1, 5)


def test_knn_low_temperature_stays_finite(tmp_path, monkeypatch):
    """낮은 온도 (2026-11-29, GPT-6.2 Astra 리뷰) — 질의와 똑같은 은행 줄 한 쌍(유사도 1)에 T 0.01 이면 exp(100) 이 float32 를
    넘어 inf/inf = NaN 이었다. 가장 가까운 이웃을 빼고 나눈 가중을 정규화해 더하니 어느 온도에서도 유한하고 합이 1 이며, 온도를
    더 낮추면 가장 가까운 표만 남는다."""
    import torch

    monkeypatch.setattr(tr, "make_backbone", mean_color_backbone)
    crops = make_crops(tmp_path / "c")
    args = tr.parser().parse_args(["--crops", str(crops), "--name", "k", "--head", "knn", "--device", "cpu",
                                   "--imgsz", "32", "--batch", "8", "--knn-k", "3", "--knn-t", "0.01"])
    rows = tr.read_manifest(crops, args.classes)
    model = tr.train_one([r for r in rows if r["fold"] != "test"], tr.load_images(crops, rows), args, 0,
                         torch.device("cpu"), lambda rec: None)
    s = math.sqrt(1 - 0.81)
    model.bank = torch.tensor([[1.0, 0, 0], [1.0, 0, 0], [0.9, s, 0]])
    model.labels = torch.tensor([2, 2, 0])
    x = torch.zeros(1, 3, 4, 4)
    x[:, 0] = 1.0
    for t in (0.07, 0.01, 1e-3, 1e-30):
        args.knn_t = t
        z = model(x, torch.zeros(1, 4))
        assert torch.isfinite(z).all(), t
        assert z.exp().sum().item() == pytest.approx(1.0, abs=1e-3) and z.argmax().item() == 2
    assert z.exp()[0, 2].item() == pytest.approx(1.0, abs=1e-6)            # T 1e-30 — 가까운 두 표가 전부
    args.knn_t = 1.0                                                       # 높은 온도는 전처럼 셋이 나눈다
    p = model(x, torch.zeros(1, 4)).exp()[0]
    assert p[2].item() == pytest.approx(2 / (2 + math.exp(-0.1)), abs=1e-4)


@pytest.mark.parametrize("k, t", [("0", "0.07"), ("-1", "0.07"), ("20", "0"), ("20", "-0.1"), ("20", "nan"), ("20", "inf")])
def test_knn_rejects_bad_k_and_t_before_making_the_run_folder(tmp_path, monkeypatch, k, t):
    """이웃 수는 1 이상, 온도는 0 보다 큰 유한한 수 (2026-11-29, GPT-6.2 Astra 리뷰) — 결과 폴더를 만들기 전에 멈추고, 실행을
    거치지 않고 kNN 을 만들어도(build_knn) 멈춘다."""
    import torch

    monkeypatch.setattr(tr, "make_backbone", mean_color_backbone)
    crops = make_crops(tmp_path / "c")
    args = tr.parser().parse_args(["--crops", str(crops), "--name", "k", "--head", "knn", "--device", "cpu",
                                   "--imgsz", "32", "--knn-k", k, "--knn-t", t])
    with pytest.raises(SystemExit, match="--knn-"):
        tr.run(args)
    assert not (crops / "runs" / "k").exists()
    rows = tr.read_manifest(crops, args.classes)
    with pytest.raises(SystemExit, match="--knn-"):
        tr.train_one(rows, tr.load_images(crops, rows), args, 0, torch.device("cpu"), lambda rec: None)


def test_knn_cross_validation_end_to_end(tmp_path, monkeypatch):
    """kNN 도 교차 검증·final·test 예측을 그대로 지난다 — 색이 같은 크롭이 다른 fold 에 있으니 OOF 가 전부 맞는다."""
    monkeypatch.setattr(tr, "make_backbone", mean_color_backbone)
    crops = make_crops(tmp_path / "c")
    out = tr.run(tr.parser().parse_args(["--crops", str(crops), "--name", "k", "--head", "knn", "--device", "cpu",
                                         "--imgsz", "32", "--batch", "8", "--knn-k", "2", "--save-final", "--quiet"]))
    with open(out / "oof.csv", encoding="utf-8", newline="") as f:
        oof = list(csv.DictReader(f))
    assert len(oof) == 30 and all(r["pred"] == r["cls"] for r in oof)
    with open(out / "test_preds.csv", encoding="utf-8", newline="") as f:
        assert all(r["pred"] == r["cls"] for r in csv.DictReader(f))
    assert (out / "final.pt").exists()
    assert json.loads((out / "config.json").read_text(encoding="utf-8"))["head"] == "knn"


def test_dino_backbone_needs_timm_and_never_downloads(monkeypatch):
    """dino: (2026-11-29, B5) — timm 이 없으면 어느 python 으로 돌릴지 알리며 멈추고, Hugging Face 는 오프라인으로 둔다(캐시에 없으면
    내려받지 않고 멈춘다). 특징은 [CLS ; 패치 토큰 평균] 이고 앞 토큰(num_prefix_tokens)은 평균에서 뺀다."""
    import os

    import torch
    from torch import nn

    monkeypatch.setitem(sys.modules, "timm", None)
    with pytest.raises(SystemExit, match="timm"):
        tr.make_backbone("dino:vit_small_patch14_dinov2.lvd142m")

    seen = {}

    class FakeViT(nn.Module):
        num_features, num_prefix_tokens = 4, 2                         # CLS + 레지스터 하나

        def __init__(self):
            super().__init__()
            self.lin = nn.Linear(1, 1)

        def forward_features(self, x):                                 # B×(2+3)×4 — 토큰 i 의 값은 모두 i
            return torch.arange(5.0).view(1, 5, 1).expand(x.shape[0], 5, 4)

    def create_model(name, pretrained, num_classes, dynamic_img_size):
        seen.update(name=name, offline=os.environ.get("HF_HUB_OFFLINE"), pretrained=pretrained)
        if name == "없는":
            raise RuntimeError("cache miss")
        return FakeViT()

    monkeypatch.setitem(sys.modules, "timm", types.SimpleNamespace(create_model=create_model))
    monkeypatch.setenv("HF_HUB_OFFLINE", "x")
    monkeypatch.delenv("HF_HUB_OFFLINE")                               # 끝나면 원래대로(없었으면 없게)
    with pytest.raises(SystemExit, match="내려받지 않고"):
        tr.make_backbone("dino:없는")
    assert seen["offline"] == "1" and seen["pretrained"] is True
    net, c, norm = tr.make_backbone("dino:vit_small_patch14_dinov2.lvd142m")
    assert (c, norm) == (8, "imagenet") and seen["name"] == "vit_small_patch14_dinov2.lvd142m"
    f = net(torch.zeros(2, 3, 28, 28))
    assert f.shape == (2, 8, 1, 1)
    assert f[0, :, 0, 0].tolist() == [0.0] * 4 + [3.0] * 4             # CLS = 토큰 0, 패치 평균 = (2+3+4)/3
    m = tr.build_model("dino:vit_small_patch14_dinov2.lvd142m", 5, geom=True)
    assert m(torch.zeros(2, 3, 28, 28), torch.zeros(2, 4)).shape == (2, 5)


# ---------------------------------------------------------------- 평가 쪽

def test_match_is_one_to_one():
    gts = [(0, 0, 10, 10), (1, 0, 11, 10)]
    preds = [(0, 0, 10, 10)]
    assert ev.match_one_to_one(gts, preds) == {0: (0, 1.0)}
    assert ev.match_one_to_one([(0, 0, 10, 10)], [(5, 5, 15, 15)]) == {}                # IoU 0.14


def test_mcnemar_exact_values():
    a = [True] * 6 + [False] * 4
    b = [False] * 6 + [False] * 4
    assert ev.mcnemar(a, b) == {"a_only": 6, "b_only": 0, "p": 0.03125}
    assert ev.mcnemar([True, False], [False, True])["p"] == 1.0
    assert ev.mcnemar([True], [True])["p"] == 1.0


def test_fit_beta_recovers_the_true_temperature():
    rng = random.Random(7)
    zs, ys = [], []
    for _ in range(4000):
        z = [rng.gauss(0, 3) for _ in range(5)]
        p = ev.softmax(z, 0.5)
        ys.append(rng.choices(range(5), weights=p)[0])
        zs.append(z)
    assert ev.fit_beta(zs, ys) == pytest.approx(0.5, abs=0.08)


def test_ece_zero_when_calibrated_and_positive_when_overconfident():
    probs = [[0.75, 0.25]] * 4
    assert ev.ece(probs, [0, 0, 0, 1]) == pytest.approx(0.0)
    assert ev.ece([[0.99, 0.01]] * 4, [0, 1, 1, 1]) > 0.7


def oof_rows(spec, folds=("0", "1")):
    """spec: [(정답, 예측, 신뢰 logit)] → OOF 행. 다섯 클래스, fold 는 번갈아."""
    rows = []
    for i, (g, p, s) in enumerate(spec):
        z = [0.0] * 5
        z[tr.VEHICLES.index(p)] = s
        rows.append({"crop": f"c{i}", "cls": g, "fold": folds[i % len(folds)], "group": str(i), "long_px": "100",
                     "z": z, "classes": list(tr.VEHICLES)})
    return rows


def test_cross_fit_does_not_use_the_folds_own_predictions():
    base = oof_rows([("car", "car", 3.0)] * 10 + [("pickup", "car", 3.0)] * 4 + [("pickup", "pickup", 3.0)] * 6)
    m1 = ev.evaluate(base)
    changed = [dict(r, z=[v * 5 for v in r["z"]]) if r["fold"] == "0" else r for r in base]
    m2 = ev.evaluate(changed)
    assert m1["beta_by_fold"]["0"] == m2["beta_by_fold"]["0"]                   # fold 0 의 β 는 fold 1 로만 맞춘다
    assert m1["beta_by_fold"]["1"] != m2["beta_by_fold"]["1"]
    assert m1["accuracy"] == 0.8 and m1["pickup_errors"] == 4 and m1["per_class"]["pickup"]["recall"] == 0.6


def test_versus_a0_criteria():
    spec = [("pickup", "pickup", 4.0)] * 10 + [("car", "car", 4.0)] * 20 + [("truck", "truck", 4.0)] * 5
    rows = oof_rows(spec)
    a0 = {r["crop"]: {"det_cls": "car" if r["cls"] == "pickup" else r["cls"]} for r in rows}
    v = ev.versus_a0(rows, a0, ["car", "truck", "bus", "pickup"])
    assert v["pickup_errors_a0"] == 10 and v["pickup_errors_refiner"] == 0 and v["S_mcnemar"]["p"] < 0.01
    assert v["criteria"]["1_pickup"] and v["criteria"]["2_car_recall"]
    hurt = oof_rows([("pickup", "pickup", 4.0)] * 10 + [("car", "pickup", 4.0)] * 2 + [("car", "car", 4.0)] * 18)
    a0h = {r["crop"]: {"det_cls": "car"} for r in hurt}
    vh = ev.versus_a0(hurt, a0h, ["car", "truck", "bus", "pickup"])
    assert not vh["criteria"]["2_car_recall"] and vh["car_recall_refiner"] == 0.9
    missed = dict(a0h)
    missed["c0"] = {"det_cls": ""}                                              # A0 가 놓친 크롭은 견주지 않는다
    assert ev.versus_a0(hurt, missed, ["car", "pickup"])["n_compared"] == 29


class _T(list):
    def tolist(self):
        return list(self)


class _FakeYOLO:
    """이미지 id 마다 정해 둔 검출을 돌려주는 대역 — `predict(source=경로)` 의 경로 끝 번호로 고른다."""
    names = {0: "person", 1: "car", 2: "truck", 3: "pickup"}
    plan: dict = {}

    def __init__(self, path):
        pass

    def predict(self, source, **kw):
        iid = int(Path(source).stem)
        shape, dets = self.plan[iid]
        boxes = types.SimpleNamespace(xyxy=_T(d[0] for d in dets), conf=_T(d[1] for d in dets),
                                      cls=_T(float(d[2]) for d in dets))
        return [types.SimpleNamespace(orig_shape=shape, boxes=boxes)]


def test_a0_with_a_fake_detector(tmp_path, monkeypatch, cfg):
    """그림 1: GT pickup 자리에 car(0.9)·pickup(0.6)이 겹쳐 나온다 → 차량 겹침 정리로 car 만 남아 det=car.
    그림 2: 검출기가 본 크기가 목록과 달라 건너뛴다. 그림 3: 아무것도 못 찾아 놓침."""
    crops = make_crops(tmp_path / "c", n_per=1, folds=1)
    rows = list(csv.DictReader(open(crops / "manifest.csv", encoding="utf-8", newline="")))
    db = crops / "db.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE images (id INTEGER PRIMARY KEY, path TEXT)")
    for r in rows:
        p = tmp_path / "img" / f"{r['image_id']}.jpg"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(b"")
        con.execute("INSERT INTO images VALUES (?, ?)", (int(r["image_id"]), str(p)))
    con.commit()
    con.close()
    first = {r["cls"]: r for r in rows if r["fold"] == "0"}
    pk, car, trk = first["pickup"], first["car"], first["truck"]
    box = lambda r: [float(r["x1"]), float(r["y1"]), float(r["x2"]), float(r["y2"])]  # noqa: E731
    plan = {int(r["image_id"]): ((1440, 2560), []) for r in rows}
    plan[int(pk["image_id"])] = ((1440, 2560), [(box(pk), 0.6, 3), (box(pk), 0.9, 1)])     # 정리를 안 하면 앞의 pickup 과 짝
    plan[int(car["image_id"])] = ((1080, 1920), [(box(car), 0.9, 1)])
    plan[int(trk["image_id"])] = ((1440, 2560), [(box(trk), 0.8, 2)])
    _FakeYOLO.plan = plan
    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_FakeYOLO))
    w = tmp_path / "w.pt"
    w.write_bytes(b"weights")
    cfg.path.write_text(json.dumps(cfg.raw), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "a0", "--crops", str(crops), "--weights", str(w),
                                      "--config", str(cfg.path), "--device", "cpu"])
    assert ev.main() == 0
    out = crops / "runs" / "a0_w_1280"
    got = {r["crop"]: r for r in csv.DictReader(open(out / "a0.csv", encoding="utf-8", newline=""))}
    assert got[pk["crop"]]["det_cls"] == "car" and float(got[pk["crop"]]["iou"]) == 1.0
    assert got[trk["crop"]]["det_cls"] == "truck"
    assert car["crop"] not in got                                               # 크기가 달라 건너뜀
    assert got[first["bus"]["crop"]]["det_cls"] == ""                            # 놓침
    info = json.loads((out / "config.json").read_text(encoding="utf-8"))
    assert info["compared_classes"] == ["car", "pickup", "truck"] and len(info["skipped"]) == 1


def test_a0_stops_on_a_model_that_is_not_a_detector(tmp_path, monkeypatch, cfg):
    """a0 도 검출 모델이 아니면(task classify) 예측 전에 멈춘다 — 자동 라벨링과 같은 확인(`predictor.require_detector`, 4차 리뷰)."""
    crops = make_crops(tmp_path / "c", n_per=1, folds=1)
    rows = list(csv.DictReader(open(crops / "manifest.csv", encoding="utf-8", newline="")))
    db = crops / "db.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE images (id INTEGER PRIMARY KEY, path TEXT)")
    con.executemany("INSERT INTO images VALUES (?, ?)", [(int(r["image_id"]), str(tmp_path / "x.jpg")) for r in rows])
    con.commit()
    con.close()

    class Classifier(_FakeYOLO):
        task = "classify"

        def predict(self, source, **kw):
            pytest.fail("검출 모델이 아닌데 예측했다")

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=Classifier))
    w = tmp_path / "cls.pt"
    w.write_bytes(b"weights")
    cfg.path.write_text(json.dumps(cfg.raw), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "a0", "--crops", str(crops), "--weights", str(w),
                                      "--config", str(cfg.path), "--device", "cpu"])
    with pytest.raises(SystemExit, match=r"^\[중단\] cls\.pt 은 검출 모델이 아닙니다"):
        ev.main()


def test_a0_only_fold_and_merge(tmp_path, monkeypatch, cfg):
    """A0b — fold 마다 다른 가중치로 그 fold 의 크롭만 짝짓고(`--only-fold`·`--tag`), 합칠 때 같은 크롭이 두 번이면 멈춘다.
    견줄 클래스는 모든 조각이 아는 것(한 조각이 pickup 을 모르면 빠진다)."""
    crops = make_crops(tmp_path / "c", n_per=1, folds=1)
    rows = list(csv.DictReader(open(crops / "manifest.csv", encoding="utf-8", newline="")))
    con = sqlite3.connect(crops / "db.sqlite")
    con.execute("CREATE TABLE images (id INTEGER PRIMARY KEY, path TEXT)")
    for r in rows:
        p = tmp_path / "img" / f"{r['image_id']}.jpg"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(b"")
        con.execute("INSERT INTO images VALUES (?, ?)", (int(r["image_id"]), str(p)))
    con.commit()
    con.close()
    _FakeYOLO.plan = {int(r["image_id"]): ((1440, 2560), []) for r in rows}
    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_FakeYOLO))
    w = tmp_path / "w.pt"
    w.write_bytes(b"weights")
    cfg.path.write_text(json.dumps(cfg.raw), encoding="utf-8")

    def a0(*extra):
        monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "a0", "--crops", str(crops), "--weights", str(w),
                                          "--config", str(cfg.path), "--device", "cpu", *extra])
        return ev.main()

    assert a0("--only-fold", "0", "--tag", "p0") == 0
    assert a0("--only-fold", "test") == 0
    with pytest.raises(SystemExit, match="크롭이 없습니다"):
        a0("--only-fold", "7")
    p0 = ev.read_a0(crops / "runs" / "p0" / "a0.csv")
    assert {r["crop"] for r in p0.values()} == {r["crop"] for r in rows if r["fold"] == "0"}
    part2 = crops / "runs" / "a0_w_1280_ftest"
    cfg2 = json.loads((part2 / "config.json").read_text(encoding="utf-8"))
    assert cfg2["only_fold"] == "test"
    cfg2["compared_classes"] = ["car", "truck"]
    (part2 / "config.json").write_text(json.dumps(cfg2), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "merge", "--crops", str(crops), "--parts", "p0", part2.name,
                                      "--tag", "a0b"])
    assert ev.main() == 0
    merged = ev.read_a0(crops / "runs" / "a0b" / "a0.csv")
    assert len(merged) == len(rows)
    assert json.loads((crops / "runs" / "a0b" / "config.json").read_text(encoding="utf-8"))["compared_classes"] == ["car", "truck"]
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "merge", "--crops", str(crops), "--parts", "p0", "p0", "--tag", "x"])
    with pytest.raises(SystemExit, match="두 조각"):
        ev.main()
    # --tag 는 runs/ 바로 아래 이름 하나 (2026-12-01, Gemini 리뷰 묶음 10 — 전에는 ensemble 만 막아 a0·merge 가 runs/ 밖에 썼다)
    for bad in ("../escape", str(tmp_path / "abs"), "sub/x"):
        monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "merge", "--crops", str(crops), "--parts", "p0", "--tag", bad])
        with pytest.raises(SystemExit, match="폴더 이름 하나"):
            ev.main()
    with pytest.raises(SystemExit, match="폴더 이름 하나"):
        a0("--only-fold", "0", "--tag", "../escape")
    assert not (crops / "escape").exists() and not (tmp_path / "abs").exists() and not (crops / "runs" / "sub").exists()


def test_two_runs_are_compared_each_in_its_own_class_order():
    """두 실행의 클래스 순서가 달라도 맞음·틀림은 실행마다 제 순서로 본다 (2026-11-29, Gemini 리뷰 묶음 9 — 전에는 B 의 예측 번호를
    A 의 클래스 목록에 견줘, 둘 다 car 를 맞혔는데 acc_b 가 0 이었다)."""
    a = [{"crop": f"c{i}", "z": [3.0, 1.0], "classes": ["car", "truck"], "cls": "car", "group": i} for i in range(4)]
    b = [{"crop": f"c{i}", "z": [1.0, 3.0], "classes": ["truck", "car"], "cls": "car", "group": i} for i in range(4)]
    got = ev.compare_runs(a, b, boot=20)
    assert (got["n"], got["acc_a"], got["acc_b"]) == (4, 1.0, 1.0)
    b[0]["z"] = [3.0, 1.0]                                             # B 가 하나를 truck 으로 틀렸다
    got = ev.compare_runs(a, b, boot=20)
    assert (got["acc_a"], got["acc_b"]) == (1.0, 0.75)


def test_overwriting_a_run_leaves_nothing_of_the_old_one(tmp_path):
    """--overwrite 로 같은 이름을 다시 돌리면 지난 실행의 로그 줄·이번에 안 만드는 산출물(final.pt·test_preds.csv)이 남지 않는다
    (2026-11-29, Gemini 리뷰 묶음 9 — 로그는 덧붙이기라 섞였고, final 없이 다시 돌면 옛 final.pt 가 새 OOF 옆에 남았다)."""
    crops = make_crops(tmp_path / "c")
    base = ["--crops", str(crops), "--name", "t", "--backbone", "tinycnn", "--device", "cpu", "--imgsz", "32",
            "--epochs", "1", "--batch", "8", "--quiet"]
    out = tr.run(tr.parser().parse_args(base + ["--save-final"]))
    first = (out / "log.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(line)["part"] == "final" for line in first) and (out / "final.pt").exists()
    tr.run(tr.parser().parse_args(base + ["--overwrite"]))
    again = [json.loads(line) for line in (out / "log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert again and all(r["part"] != "final" for r in again)
    assert len(again) == len(first) - sum(json.loads(line)["part"] == "final" for line in first)
    assert not (out / "final.pt").exists() and not (out / "test_preds.csv").exists() and (out / "oof.csv").exists()


def test_report_end_to_end(tmp_path, monkeypatch, capsys):
    crops = make_crops(tmp_path / "c")
    run_dir = crops / "runs" / "r1"
    run_dir.mkdir(parents=True)
    rows = tr.read_manifest(crops)
    cv = [r for r in rows if r["fold"] != "test"]
    logits = [[4.0 if i == r["y"] else 0.0 for i in range(5)] for r in cv]
    tr.write_preds(run_dir / "oof.csv", cv, logits, tr.VEHICLES)
    (run_dir / "config.json").write_text(json.dumps({"backbone": "tinycnn", "crops_made_at": "t"}), encoding="utf-8")
    a0_dir = crops / "runs" / "a0_x"
    a0_dir.mkdir()
    with open(a0_dir / "a0.csv", "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["crop", "cls", "det_cls", "det_conf", "iou"])
        wr.writeheader()
        for r in cv:
            wr.writerow({"crop": r["crop"], "cls": r["cls"], "det_cls": "car" if r["cls"] == "pickup" else r["cls"],
                         "det_conf": 0.9, "iou": 0.9})
    (a0_dir / "config.json").write_text(json.dumps({"compared_classes": ["car", "pickup", "truck", "bus"]}), encoding="utf-8")
    jsonl = tmp_path / "res.jsonl"
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "report", "--crops", str(crops), "--runs", "r1",
                                      "--baseline", "a0_x", "--jsonl", str(jsonl), "--boot", "50"])
    assert ev.main() == 0
    out = capsys.readouterr().out
    assert "정확도 1.0" in out and "기준 2(car 재현율) 통과" in out
    (rec,) = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines()]
    assert rec["run"] == "r1" and rec["n"] == 30 and rec["vs_a0"]["pickup_errors_a0"] == 6
    assert rec["vs_a0"]["pickup_errors_refiner"] == 0 and rec["vs_a0"]["S_mcnemar"]["p"] == 0.03125
    assert "head" not in rec["train"]                                    # 선형 머리(전부터의 실행)는 기록이 그대로
    (run_dir / "config.json").write_text(json.dumps({"backbone": "dino:x", "head": "knn", "knn_k": 20, "knn_t": 0.07}),
                                         encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "report", "--crops", str(crops), "--runs", "r1",
                                      "--jsonl", str(jsonl), "--boot", "50"])
    assert ev.main() == 0
    rec2 = json.loads(jsonl.read_text(encoding="utf-8").splitlines()[-1])
    assert (rec2["train"]["head"], rec2["train"]["knn_k"], rec2["train"]["knn_t"]) == ("knn", 20, 0.07)  # kNN 은 k·T 까지


def test_ensemble_logits_average_probabilities_not_logits():
    """softmax 를 평균한다 — logits 평균이면 [9, 0] 과 [0, 1] 이 [4.5, 0.5] 로 첫 클래스지만, 확률 평균도 첫 클래스이고 그 값이
    (0.9999 + 0.2689) / 2 다. 둘이 갈리는 경우: [3, 0, 0] 과 [0, 2.5, 2.4] — logits 평균은 0(1.5) 확률 평균은 0 이 아니다."""
    z = ev.ensemble_logits([[9.0, 0.0], [0.0, 1.0]])
    assert math.exp(z[0]) == pytest.approx((1 / (1 + math.exp(-9)) + 1 / (1 + math.e)) / 2)
    assert sum(math.exp(v) for v in z) == pytest.approx(1.0)
    a, b = [3.0, 0.0, 0.0], [0.0, 2.5, 2.4]
    mean_logits = [(x + y) / 2 for x, y in zip(a, b)]
    assert mean_logits.index(max(mean_logits)) == 0
    p = ev.ensemble_logits([a, b])
    assert p.index(max(p)) == 0 and math.exp(p[0]) == pytest.approx((ev.softmax(a)[0] + ev.softmax(b)[0]) / 2)


def ensemble_runs(crops: Path, specs: dict[str, tuple[list[str], dict[str, int]]], made_at: str = "t") -> None:
    """실행마다 (클래스 순서, {정답 클래스: 그 클래스 크롭에 줄 답 클래스}) 로 OOF 를 쓴다(답에 logit 3, 나머지 0)."""
    rows = [r for r in tr.read_manifest(crops) if r["fold"] != "test"]
    for name, (classes, answer) in specs.items():
        rdir = crops / "runs" / name
        rdir.mkdir(parents=True, exist_ok=True)
        logits = [[3.0 if c == answer.get(r["cls"], r["cls"]) else 0.0 for c in classes] for r in rows]
        tr.write_preds(rdir / "oof.csv", rows, logits, classes)
        (rdir / "config.json").write_text(json.dumps({"backbone": name, "crops_made_at": made_at}), encoding="utf-8")


def test_ensemble_command_aligns_classes_and_refuses_mismatches(tmp_path, monkeypatch, capsys):
    """ensemble (2026-11-29) — 클래스 순서가 다른 두 실행을 이름으로 맞춰 확률을 평균하고, report 가 그대로 읽는다. 크롭 세트·크롭·
    fold·정답이 다르면, 있는 결과 폴더를 덮으려 하면 멈춘다."""
    crops = make_crops(tmp_path / "c")
    rev = list(reversed(tr.VEHICLES))
    # a: pickup 을 car 로 틀림 · b(클래스 순서 거꾸로): truck 을 bus 로 틀림, 그리고 pickup 은 pickup 이 아닌 truck 으로 틀림
    ensemble_runs(crops, {"a": (list(tr.VEHICLES), {"pickup": "car"}), "b": (rev, {"truck": "bus", "pickup": "truck"})})

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "ensemble", "--crops", str(crops), *extra])
        return ev.main()

    assert run("--runs", "a", "b", "--tag", "e") == 0
    with open(crops / "runs" / "e" / "oof.csv", encoding="utf-8", newline="") as f:
        got = list(csv.DictReader(f))
    assert len(got) == 30 and [k for k in got[0] if k.startswith("z_")] == [f"z_{c}" for c in tr.VEHICLES]
    by = {}
    for r in got:
        by.setdefault(r["cls"], set()).add(r["pred"])
    # car·bus·responder 는 둘 다 맞힘. truck 은 a 만 맞혀 truck 과 bus 가 같은 확률 — 앞의 클래스(truck)를 고른다.
    assert by["car"] == {"car"} and by["bus"] == {"bus"} and by["responder"] == {"responder"} and by["truck"] == {"truck"}
    assert by["pickup"] <= {"car", "truck"}                                       # 둘 다 틀린 것은 고쳐지지 않는다
    z = [float(got[0][f"z_{c}"]) for c in tr.VEHICLES]
    assert sum(math.exp(v) for v in z) == pytest.approx(1.0, abs=1e-3)
    cfg = json.loads((crops / "runs" / "e" / "config.json").read_text(encoding="utf-8"))
    assert cfg["ensemble"] == ["a", "b"] and cfg["method"] == "mean_softmax" and cfg["crops_made_at"] == "t"
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "report", "--crops", str(crops), "--runs", "e",
                                      "--jsonl", str(tmp_path / "res.jsonl"), "--boot", "20"])
    assert ev.main() == 0 and "정확도" in capsys.readouterr().out

    with pytest.raises(SystemExit, match="이미 있습니다"):
        run("--runs", "a", "b", "--tag", "e")
    assert run("--runs", "a", "b", "--tag", "e", "--overwrite") == 0
    with pytest.raises(SystemExit, match="둘 이상"):
        run("--runs", "a", "--tag", "e1")
    ensemble_runs(crops, {"other": (list(tr.VEHICLES), {})}, made_at="t2")
    with pytest.raises(SystemExit, match="다른 크롭 세트"):
        run("--runs", "a", "other", "--tag", "e2")
    rdir = crops / "runs" / "short"
    ensemble_runs(crops, {"short": (list(tr.VEHICLES), {})})
    lines = (rdir / "oof.csv").read_text(encoding="utf-8").splitlines(keepends=True)
    (rdir / "oof.csv").write_text("".join(lines[:-1]), encoding="utf-8")         # 크롭 하나 빠짐
    with pytest.raises(SystemExit, match="크롭이 다릅니다"):
        run("--runs", "a", "short", "--tag", "e3")
    (rdir / "oof.csv").write_text("".join(lines).replace(",0,car,", ",1,car,", 1), encoding="utf-8")   # fold 하나 바뀜
    with pytest.raises(SystemExit, match="fold·정답"):
        run("--runs", "a", "short", "--tag", "e4")
    assert not any((crops / "runs" / t).exists() for t in ("e1", "e2", "e3", "e4"))


def test_ensemble_overwrite_replaces_the_whole_run_folder(tmp_path, monkeypatch):
    """ensemble --overwrite (2026-11-29, GPT-6.2 Astra 리뷰) — 학습 실행 폴더(final.pt·test_preds.csv·log.jsonl)를 덮으면 새
    앙상블의 oof.csv·config.json 만 남는다(전에는 옛 모델 파일이 옆에 남았다). 쓰다 멈추면 옛 폴더가 그대로이고 반쯤 쓴 폴더도
    남지 않는다. 합칠 실행을 --tag 로 주면 멈춘다."""
    crops = make_crops(tmp_path / "c")
    ensemble_runs(crops, {"a": (list(tr.VEHICLES), {}), "b": (list(tr.VEHICLES), {"pickup": "car"})})
    old = crops / "runs" / "old"
    ensemble_runs(crops, {"old": (list(tr.VEHICLES), {})})
    for name in ("final.pt", "test_preds.csv", "log.jsonl"):
        (old / name).write_bytes(b"old run")
    before = {p.name: p.read_bytes() for p in old.iterdir()}

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "ensemble", "--crops", str(crops), *extra])
        return ev.main()

    real = ev.ensemble_logits
    calls = []

    def boom(zs):
        calls.append(1)
        if len(calls) == 5:
            raise RuntimeError("멈춤")
        return real(zs)

    monkeypatch.setattr(ev, "ensemble_logits", boom)
    with pytest.raises(RuntimeError):
        run("--runs", "a", "b", "--tag", "old", "--overwrite")
    assert {p.name: p.read_bytes() for p in old.iterdir()} == before            # 옛 결과 그대로
    monkeypatch.setattr(ev, "ensemble_logits", real)
    assert run("--runs", "a", "b", "--tag", "old", "--overwrite") == 0
    assert sorted(p.name for p in old.iterdir()) == ["config.json", "oof.csv"]
    assert json.loads((old / "config.json").read_text(encoding="utf-8"))["ensemble"] == ["a", "b"]
    assert sorted(p.name for p in (crops / "runs").iterdir()) == ["a", "b", "old"]   # 임시·비켜 둔 폴더가 남지 않는다
    with pytest.raises(SystemExit, match="합칠 실행 가운데"):
        run("--runs", "a", "b", "--tag", "a", "--overwrite")
    assert (crops / "runs" / "a" / "oof.csv").exists()


@pytest.mark.parametrize("tag", ["A", "./a", "../escape", "sub/x"])
def test_ensemble_tag_must_be_one_new_folder_under_runs(tmp_path, monkeypatch, tag):
    """--tag 는 runs/ 바로 아래 이름 하나이고, 합칠 실행과 같은 폴더면 안 된다 — 푼 경로로 견준다(2026-11-29, Gemini 리뷰 #18: 글자로만
    보던 때는 Windows 의 대소문자(A·a)·`./a` 가 통과해 --overwrite 가 입력 실행 폴더를 지웠고, `../escape` 는 runs/ 밖에 썼다)."""
    import os

    crops = make_crops(tmp_path / "c")
    ensemble_runs(crops, {"a": (list(tr.VEHICLES), {}), "b": (list(tr.VEHICLES), {"pickup": "car"})})
    (crops / "runs" / "a" / "final.pt").write_bytes(b"keep me")
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "ensemble", "--crops", str(crops), "--runs", "a", "b",
                                      "--tag", tag, "--overwrite"])
    # 대소문자를 안 가리는 디스크인지는 디스크에 물어본다 — macOS 의 기본 디스크도 안 가리는데 `normcase` 는 거기서 글자를 그대로 둔다
    # (2026-11-30, CI 의 macOS 에서 이 테스트가 실패해 찾음 — 코드도 같은 까닭으로 runs/a 를 지웠다)
    same_case_folder = tag == "A" and (crops / "runs" / "A").exists()
    if tag in ("./a",) or same_case_folder:
        with pytest.raises(SystemExit, match="합칠 실행 가운데"):
            ev.main()
    elif tag == "A":
        assert ev.main() == 0                                                   # 대소문자를 가리는 OS — 다른 폴더다
    else:
        with pytest.raises(SystemExit, match="폴더 이름 하나"):
            ev.main()
    assert (crops / "runs" / "a" / "final.pt").read_bytes() == b"keep me"
    assert not (tmp_path / "c" / "escape").exists()


def test_ensemble_tag_differing_only_in_case_is_caught_where_normcase_keeps_the_case(tmp_path, monkeypatch):
    """macOS 흉내 — 디스크는 대소문자를 안 가리는데 `os.path.normcase` 도 `Path.resolve` 도 적은 글자를 그대로 두는 OS (2026-11-30, CI 의
    macOS 에서 찾음 — Windows 의 resolve 는 디스크의 대소문자로 바꿔 주어 여기서는 안 드러났다).
    글자로만 견주던 때는 --tag A 가 합칠 실행 a 와 다르다고 보고 --overwrite 로 a 폴더를 갈아 끼웠다(final.pt 가 사라짐). 이제 있는
    폴더끼리는 `samefile` 로 본다. 대소문자를 가리는 디스크(Linux)에서는 A 가 정말 다른 폴더라 그대로 만든다."""
    import os
    import pathlib

    crops = make_crops(tmp_path / "c")
    ensemble_runs(crops, {"a": (list(tr.VEHICLES), {}), "b": (list(tr.VEHICLES), {"pickup": "car"})})
    (crops / "runs" / "a" / "final.pt").write_bytes(b"keep me")
    monkeypatch.setattr(os.path, "normcase", lambda s: s)
    monkeypatch.setattr(pathlib.Path, "resolve", lambda self, strict=False: type(self)(os.path.abspath(self)))
    monkeypatch.setattr(sys, "argv", ["eval_refiner.py", "ensemble", "--crops", str(crops), "--runs", "a", "b",
                                      "--tag", "A", "--overwrite"])
    if (crops / "runs" / "A").exists():                                         # 대소문자를 안 가리는 디스크
        with pytest.raises(SystemExit, match="합칠 실행 가운데"):
            ev.main()
    else:
        assert ev.main() == 0
    assert (crops / "runs" / "a" / "final.pt").read_bytes() == b"keep me"


def test_convnext_backbone_keeps_its_pretrained_final_layernorm(tmp_path, monkeypatch):
    """tv:convnext_tiny 는 torchvision 과 같은 차례로 특징 → 전체 평균 → 사전학습 LayerNorm2d(classifier[0]) 까지 낸다 (2026-11-29,
    Gemini 리뷰 #17 — 전에는 features 만 내 그 정규화가 빠졌다). 가중치는 내려받지 않고 같은 꼴의 무작위 모델을 쓴다."""
    import torch
    import torchvision

    torch.manual_seed(0)
    ref = torchvision.models.convnext_tiny(weights=None).eval()
    with torch.no_grad():
        ref.classifier[0].weight.mul_(2.0).add_(0.1)                           # 기본(1·0)과 달라야 빠진 것이 보인다
        ref.classifier[0].bias.add_(0.3)
    marker = tmp_path / "convnext.pth"
    marker.write_bytes(b"x")
    monkeypatch.setattr(tr, "tv_cached_file", lambda name: marker)
    monkeypatch.setattr(torch, "load", lambda *a, **k: ref.state_dict())
    net, c, norm = tr.make_backbone("tv:convnext_tiny")
    assert (c, norm) == (768, "imagenet")
    x = torch.randn(2, 3, 64, 64)
    with torch.no_grad():
        got = net.eval()(x)
        want = ref.classifier[0](ref.avgpool(ref.features(x)))
    assert got.shape == (2, 768, 1, 1) and torch.allclose(got, want, atol=1e-5)
    assert torch.allclose(got.mean((2, 3)), got.flatten(1))                    # 뒤의 전체 평균은 그대로다


def test_a0_misses_are_counted_only_within_the_classes_a0_knows():
    """A0 가 놓친 수는 A0 가 아는 클래스 안에서만 센다 (2026-11-29, Gemini 리뷰) — 모르는 클래스(responder)의 크롭까지 '놓침' 으로
    세면 n_compared 와 모수가 어긋났다. 그 밖의 크롭은 a0_out_of_scope 로 따로."""
    rows = oof_rows([("car", "car", 4.0)] * 4 + [("responder", "responder", 4.0)] * 3)
    a0 = {r["crop"]: {"det_cls": "car" if r["cls"] == "car" else ""} for r in rows}
    a0[rows[0]["crop"]] = {"det_cls": ""}                                       # 아는 클래스에서 하나 놓쳤다
    v = ev.versus_a0(rows, a0, ["car", "pickup", "truck", "bus"])
    assert (v["n_compared"], v["a0_missed"], v["a0_out_of_scope"]) == (3, 1, 3)


def test_empty_training_fold_and_single_row_geometry(tmp_path, monkeypatch):
    """학습할 크롭이 없는 fold 는 알 수 있는 말로 멈추고(전에는 kNN 의 torch.cat([])·선형의 샘플러에서 죽었다), 한 줄뿐인 기하 특징의
    표준편차는 NaN 이 아니다(표본 표준편차 → 모표준편차) (2026-11-29, Gemini 리뷰)."""
    import torch

    monkeypatch.setattr(tr, "make_backbone", mean_color_backbone)
    crops = make_crops(tmp_path / "c")
    for head in ("linear", "knn"):
        args = tr.parser().parse_args(["--crops", str(crops), "--name", "x", "--head", head, "--device", "cpu", "--imgsz", "32"])
        with pytest.raises(SystemExit, match="학습할 크롭이 없습니다"):
            tr.train_one([], {}, args, 0, torch.device("cpu"), lambda rec: None)
    args = tr.parser().parse_args(["--crops", str(crops), "--name", "x", "--device", "cpu", "--imgsz", "32", "--epochs", "1"])
    rows = [r for r in tr.read_manifest(crops, args.classes) if r["fold"] != "test"][:1]
    model = tr.train_one(rows, tr.load_images(crops, rows), args, 0, torch.device("cpu"), lambda rec: None)
    assert torch.isfinite(model.g_std).all()


def test_overwrite_keeps_the_old_run_when_training_stops_midway(tmp_path, monkeypatch):
    """--overwrite 는 옆의 새 폴더에서 학습하고 끝까지 가야 자리를 바꾼다 (2026-11-29, Gemini 리뷰) — 전에는 학습 전에 지난 결과를
    지워, 도중에 멈추면 지난 결과도 없었다. 멈추면 반쯤 만든 새 폴더도 남지 않는다."""
    crops = make_crops(tmp_path / "c")
    out = crops / "runs" / "t"
    out.mkdir(parents=True)
    (out / "oof.csv").write_text("old", encoding="utf-8")
    (out / "final.pt").write_bytes(b"old")
    argv = ["--crops", str(crops), "--name", "t", "--backbone", "tinycnn", "--device", "cpu", "--imgsz", "32",
            "--epochs", "1", "--quiet", "--overwrite"]
    monkeypatch.setattr(tr, "predict", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("도중에 멈춤")))
    with pytest.raises(RuntimeError):
        tr.run(tr.parser().parse_args(argv))
    assert (out / "oof.csv").read_text(encoding="utf-8") == "old" and (out / "final.pt").read_bytes() == b"old"
    assert sorted(p.name for p in (crops / "runs").iterdir()) == ["t"]
    monkeypatch.undo()
    tr.run(tr.parser().parse_args(argv))
    assert sorted(p.name for p in out.iterdir()) == ["config.json", "log.jsonl", "oof.csv"]


def test_extra_crops_train_every_fold_but_are_never_scored(tmp_path, monkeypatch):
    """`--extra`(2026-12-03 — AI Hub 553 실험): 다른 폴더의 크롭이 모든 fold 의 학습과 final 에 들고, OOF·test 예측에는 안 든다.
    그 폴더의 fold 칸(여기서는 0·1·test 가 섞임)은 보지 않는다. 크롭 세트 자신·좁게 만든 폴더·빈 폴더는 멈춘다."""
    crops = make_crops(tmp_path / "c")
    extra = make_crops(tmp_path / "x", n_per=2)                 # 클래스마다 3개 = 15개, 이름(crops/<클래스>/<k>_0.jpg)이 세트와 겹친다
    seen = []
    real = tr.train_one

    def spy(rows, images, args, seed, device, log):
        seen.append(([r["fold"] for r in rows], [r["crop"] for r in rows]))
        assert all(r["crop"] in images for r in rows)            # 더한 크롭의 그림도 읽혔다
        return real(rows, images, args, seed, device, log)

    monkeypatch.setattr(tr, "train_one", spy)
    base = ["--crops", str(crops), "--backbone", "tinycnn", "--device", "cpu", "--imgsz", "32", "--epochs", "1",
            "--batch", "8", "--quiet", "--no-geom"]
    out = tr.run(tr.parser().parse_args(base + ["--name", "x", "--extra", str(extra), "--save-final"]))
    assert len(seen) == 3                                         # fold 0 · fold 1 · final
    for folds, names in seen:
        assert folds.count("extra") == 15 and "test" not in folds
        assert sum(Path(n).is_absolute() for n in names) == 15
    assert seen[0][0].count("1") == 15 and "0" not in seen[0][0]   # fold 0 을 뺄 때 — fold 1 과 더한 것
    assert seen[2][0].count("0") + seen[2][0].count("1") == 30    # final — fold 전부와 더한 것
    with open(out / "oof.csv", encoding="utf-8", newline="") as f:
        oof = list(csv.DictReader(f))
    assert len(oof) == 30 and {r["fold"] for r in oof} == {"0", "1"} and not any(Path(r["crop"]).is_absolute() for r in oof)
    with open(out / "test_preds.csv", encoding="utf-8", newline="") as f:
        assert len(list(csv.DictReader(f))) == 5
    cfg = json.loads((out / "config.json").read_text(encoding="utf-8"))
    assert cfg["n_extra"] == 15 and cfg["n_cv"] == 30 and cfg["extra"] == str(extra.resolve())
    with pytest.raises(SystemExit, match="같은 폴더"):
        tr.run(tr.parser().parse_args(base + ["--name", "y", "--extra", str(crops)]))
    narrow = make_crops(tmp_path / "n", n_per=1, pad=0.05)
    with pytest.raises(SystemExit, match="--extra 크롭을 만들 때"):
        tr.run(tr.parser().parse_args(base + ["--name", "y", "--extra", str(narrow)]))
    with pytest.raises(SystemExit, match="크롭이 없습니다"):
        tr.run(tr.parser().parse_args(base + ["--name", "y", "--extra", str(extra), "--classes", "car", "--min-long", "999"]))
    assert not (crops / "runs" / "y").exists()                   # 멈춘 실행은 결과 폴더를 만들지 않는다
