"""fold 다섯의 val 에서 정답 박스를 크기(원본 픽셀 긴 변)로 나눠 팔마다 맞힌 수를 센다 (2026-12-03 — VisDrone 출발이 작은 사람·
이륜차를 더 잡는지 보려고. eval_conf.sh 의 혼동 행렬은 크기를 가르지 않는다).

맞음 = 같은 클래스 예측과 IoU 0.45 이상으로 1:1 짝(신뢰도 순 탐욕). eval_conf.sh(Ultralytics 혼동 행렬)와 문턱은 같지만 그쪽은
클래스를 보지 않고 짝지은 뒤 클래스가 다르면 '클래스 틀림' 으로 센다 — 여기서는 같은 클래스끼리만 짝지어, 맞음이 20개쯤 많고
(12-03 fold 다섯 합: COCO seed 1 1,478 대 1,456) 헛 박스에 다른 클래스로 부른 예측이 들어간다. 예측은 1280 · conf 0.25 · NMS IoU
0.6(eval_conf.sh 와 같다). 헛 박스 = 어느 정답과도 짝이 안 된 예측(크기는 예측 박스의 긴 변).

  WSL: CUDA_VISIBLE_DEVICES=1 YOLO_AUTOINSTALL=false ~/miniconda3/envs/yolo_final/bin/python size_recall.py \
         coco_s1=$HOME/new_env/yolo/runs_cmp_g0/a0b_s1_f pvis=$HOME/new_env/yolo/runs_cmp/pvis_f
  (팔 = 이름=가중치 폴더 앞머리 — 뒤에 fold 번호, 그 아래 weights/last.pt)
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np
import yaml

BINS = [(0, 32, "<32"), (32, 96, "32–96"), (96, 1e9, "≥96")]
GROUPS = {"person": ["person"], "이륜(bicycle·motorcycle·scooter)": ["bicycle", "motorcycle", "scooter"],
          "차(car·pickup·truck·bus)": ["car", "pickup", "truck", "bus"], "responder": ["responder"], "cone": ["cone"]}
IOU = 0.45


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if not len(a) or not len(b):
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0]); y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2]); y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); bb = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + bb[None, :] - inter + 1e-9)


def bin_of(px: float) -> str:
    return next(n for lo, hi, n in BINS if lo <= px < hi)


def val_images(data_yaml: Path) -> list[Path]:
    d = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
    root = Path(d.get("path") or data_yaml.parent)
    v = Path(d["val"]); v = v if v.is_absolute() else root / v
    if v.is_dir():
        return sorted(p for p in v.rglob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".webp"})
    return [Path(ln.strip()) if Path(ln.strip()).is_absolute() else root / ln.strip()
            for ln in v.read_text(encoding="utf-8").splitlines() if ln.strip()]


def main():
    from ultralytics import YOLO
    from ultralytics.data.utils import img2label_paths

    arms = [a.split("=", 1) for a in sys.argv[1:]]
    home = Path.home()
    out = {}
    names = None
    for arm, prefix in arms:
        gt_n = collections.Counter(); hit_n = collections.Counter(); false_n = collections.Counter()
        for f in range(5):
            data = home / f"datasets/a0b_f{f}/data.yaml"
            imgs = val_images(data)
            model = YOLO(f"{prefix}{f}/weights/last.pt")
            names = names or dict(model.names)
            assert dict(model.names) == names, (arm, f)
            labels = img2label_paths([str(p) for p in imgs])
            for r, lp in zip(model.predict([str(p) for p in imgs], imgsz=1280, conf=0.25, iou=0.6, device=0,
                                           stream=True, verbose=False), labels):
                h, w = r.orig_shape
                g = np.loadtxt(lp, ndmin=2) if Path(lp).exists() and Path(lp).stat().st_size else np.zeros((0, 5))
                gc = g[:, 0].astype(int)
                gb = np.stack([(g[:, 1] - g[:, 3] / 2) * w, (g[:, 2] - g[:, 4] / 2) * h,
                               (g[:, 1] + g[:, 3] / 2) * w, (g[:, 2] + g[:, 4] / 2) * h], 1) if len(g) else np.zeros((0, 4))
                pb = r.boxes.xyxy.cpu().numpy(); pc = r.boxes.cls.cpu().numpy().astype(int)
                order = np.argsort(-r.boxes.conf.cpu().numpy())
                m = iou_matrix(pb, gb)
                used = set()
                for i in order:
                    best, bj = IOU, -1
                    for j in range(len(gb)):
                        if j not in used and gc[j] == pc[i] and m[i, j] >= best:
                            best, bj = m[i, j], j
                    if bj >= 0:
                        used.add(bj)
                    else:
                        false_n[(names[pc[i]], bin_of(max(pb[i, 2] - pb[i, 0], pb[i, 3] - pb[i, 1])))] += 1
                for j in range(len(gb)):
                    key = (names[gc[j]], bin_of(max(gb[j, 2] - gb[j, 0], gb[j, 3] - gb[j, 1])))
                    gt_n[key] += 1
                    hit_n[key] += j in used
            print(f"{arm} fold {f}: val {len(imgs)}장", file=sys.stderr)
        out[arm] = {"gt": {"|".join(k): v for k, v in gt_n.items()}, "hit": {"|".join(k): v for k, v in hit_n.items()},
                    "false": {"|".join(k): v for k, v in false_n.items()}}

    def total(arm, kind, classes, b):
        return sum(v for k, v in out[arm][kind].items() if k.split("|")[0] in classes and k.split("|")[1] == b)

    print("| 묶음 | 긴 변 | 정답 | " + " | ".join(f"{a} 맞음 · 헛" for a, _ in arms) + " |")
    print("|---|---|---|" + "---|" * len(arms))
    for g, classes in GROUPS.items():
        for _, _, b in BINS:
            gt = total(arms[0][0], "gt", classes, b)
            cells = " | ".join(f"{total(a, 'hit', classes, b)} · {total(a, 'false', classes, b)}" for a, _ in arms)
            print(f"| {g} | {b} | {gt} | {cells} |")
    Path(__file__).with_name("size_recall.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
