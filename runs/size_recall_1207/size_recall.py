"""크기별 recall·오검출 — 운영 문턱(conf 0.25 · NMS 0.6 · 1280)으로 val/test 를 모델마다 돌려 클래스 이름으로 견준다.

읽기 전용: DB 는 open_readonly, 그림은 원본 경로에서 바로 추론(복사·표시 없음). 가릴 영역: 반 이상 덮인 정답은 빼고,
반 이상 덮인 예측은 셈에서 뺀다(test_baseline 과 같은 판정). 크기 = 회전 적용 원본 픽셀의 sqrt(넓이).
결과(셈만 — 그림 없음)는 이 폴더의 size_recall.json. 기록은 docs/experiments.md '크기별 사람·오토바이'.

    .venv\\Scripts\\python.exe runs/size_recall_1207/size_recall.py runs/size_recall_1207/size_recall.json
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path("C:/local_auto_labeling")
sys.path.insert(0, str(ROOT / "src"))

from autolabel.config import Config  # noqa: E402
from autolabel.integrity import open_readonly  # noqa: E402
from autolabel.masks import drops, from_row  # noqa: E402
from autolabel.yolo_io import Box, display_size  # noqa: E402

MODELS = {
    "1207(운영)": "models/best_y26m_10cls_1207.pt",
    "split1(12-06)": "models/best_y26m_10cls_split1.pt",
    "8cls(11-08)": "models/best_y26m_8cls.pt",
    "detectview": "models/best_detectview_y26m.pt",
}
TARGET = ["person", "motorcycle"]
BUCKETS = [(0, 16), (16, 32), (32, 64), (64, 1e9)]
BNAME = ["<16", "16-32", "32-64", ">=64"]


def bucket(px: float) -> int:
    for k, (a, b) in enumerate(BUCKETS):
        if a <= px < b:
            return k
    return len(BUCKETS) - 1


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a.cx - a.w / 2, a.cy - a.h / 2, a.cx + a.w / 2, a.cy + a.h / 2
    bx1, by1, bx2, by2 = b.cx - b.w / 2, b.cy - b.h / 2, b.cx + b.w / 2, b.cy + b.h / 2
    iw, ih = max(0.0, min(ax2, bx2) - max(ax1, bx1)), max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    u = a.w * a.h + b.w * b.h - inter
    return inter / u if u > 0 else 0.0


def load(cfg: Config):
    con = open_readonly(cfg.db)
    con.row_factory = sqlite3.Row
    names = [r["name"] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    imgs = [dict(r) for r in con.execute(
        "SELECT id, path, camera, split FROM images WHERE status='approved' AND split IN ('val','test') ORDER BY id")]
    ids = {i["id"] for i in imgs}
    boxes, masks = defaultdict(list), defaultdict(list)
    for r in con.execute("SELECT image_id, cls, cx, cy, w, h FROM boxes"):
        if r["image_id"] in ids:
            boxes[r["image_id"]].append(Box(r["cls"], r["cx"], r["cy"], r["w"], r["h"]))
    for r in con.execute("SELECT image_id, x1, y1, x2, y2, poly FROM masks ORDER BY image_id, id"):
        if r["image_id"] in ids:
            masks[r["image_id"]].append(from_row(r["x1"], r["y1"], r["x2"], r["y2"], r["poly"]))
    con.close()
    return names, imgs, boxes, masks


def main():
    cfg = Config.load(ROOT / "config.yaml")
    names, imgs, boxes, masks = load(cfg)
    from ultralytics import YOLO

    sizes = {i["id"]: display_size(Path(i["path"])) for i in imgs}
    out = {}
    for label, w in MODELS.items():
        model = YOLO(str(ROOT / w))
        mnames = model.names
        print(f"{label}: {dict(mnames)}", flush=True)
        # stat[group][cls][bucket] = [gt, hit, fp, wrongcls]
        stat = defaultdict(lambda: defaultdict(lambda: [[0, 0, 0, 0] for _ in BUCKETS]))
        for im in imgs:
            W, H = sizes[im["id"]]
            rects = masks.get(im["id"], [])
            gts = [b for b in boxes.get(im["id"], []) if not drops(b, rects)]
            r = model.predict(im["path"], imgsz=1280, conf=0.25, iou=0.6, max_det=300,
                              device=cfg.device, verbose=False)[0]
            preds = []
            for (cx, cy, bw, bh), c, p in zip(r.boxes.xywhn.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist()):
                b = Box(0, cx, cy, bw, bh, p)
                if not drops(b, rects):
                    preds.append((mnames[int(c)], b))
            src = "aihub" if (im["camera"] or "").startswith("ah-") else "collected"
            for grp in (im["split"], src, "all"):
                for cname in TARGET:
                    if cname not in names:
                        continue
                    ci = names.index(cname)
                    g = [b for b in gts if b.cls == ci]
                    ps = sorted([b for n, b in preds if n == cname], key=lambda b: -b.conf)
                    used = set()
                    for pb in ps:
                        best, bj = 0.5, None
                        for j, gb in enumerate(g):
                            if j not in used and iou(pb, gb) >= best:
                                best, bj = iou(pb, gb), j
                        if bj is None:
                            stat[grp][cname][bucket((pb.w * W * pb.h * H) ** 0.5)][2] += 1
                        else:
                            used.add(bj)
                    others = [b for n, b in preds if n != cname]
                    for j, gb in enumerate(g):
                        k = bucket((gb.w * W * gb.h * H) ** 0.5)
                        stat[grp][cname][k][0] += 1
                        if j in used:
                            stat[grp][cname][k][1] += 1
                        elif any(iou(ob, gb) >= 0.5 for ob in others):
                            stat[grp][cname][k][3] += 1
        out[label] = {g: {c: v for c, v in d.items()} for g, d in stat.items()}
        del model
    Path(sys.argv[1]).write_text(json.dumps({"buckets": BNAME, "res": out}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
