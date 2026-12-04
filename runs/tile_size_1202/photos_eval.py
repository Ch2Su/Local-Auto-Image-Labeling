"""사용자 카메라 사진(긴 변 3000px 이상, 승인)에서 통째 640·1280 · 새 타일 모드 · 옛 타일 모드를 승인 라벨과 견준다.
DB 는 읽기만. 짝짓기는 tile_size_eval 과 같다(conf 순 탐욕 1:1, IoU 0.5, 클래스 무관 — 클래스는 따로). 가릴 영역이 반 이상
덮은 정답·예측은 뺀다. 출력은 숫자만."""
import sqlite3
import sys
from collections import Counter
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, r"C:\local_auto_labeling\src")
from autolabel import masks, tiling  # noqa: E402
from autolabel.store import _read_masks  # noqa: E402

SIZE_EDGES, SIZE_NAMES = (16, 32, 64), ("<16", "16-32", "32-64", "64+")


def size_bin(px):
    for e, n in zip(SIZE_EDGES, SIZE_NAMES):
        if px < e:
            return n
    return SIZE_NAMES[-1]


def iou_one(b, o):
    x1 = np.maximum(b[0], o[:, 0]); y1 = np.maximum(b[1], o[:, 1])
    x2 = np.minimum(b[2], o[:, 2]); y2 = np.minimum(b[3], o[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    return inter / ((b[2] - b[0]) * (b[3] - b[1]) + (o[:, 2] - o[:, 0]) * (o[:, 3] - o[:, 1]) - inter + 1e-9)


def main():
    from ultralytics import YOLO
    from ultralytics.utils.patches import imread

    con = sqlite3.connect(r"file:C:\local_auto_labeling\data\visible\labeling.db?mode=ro", uri=True)
    classes = [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    rows = con.execute("SELECT id, path, camera FROM images WHERE status='approved' AND MAX(width, height) >= 3000"
                       " ORDER BY id").fetchall()
    model = YOLO(r"C:\local_auto_labeling\models\best.pt")
    names = model.names
    to_proj = {i: classes.index(n) for i, n in names.items() if n in classes}
    vids = tiling.vehicle_ids(names)
    model.predict(np.zeros((64, 64, 3), np.uint8), imgsz=1280, device=0, verbose=False)
    modes = ["W640", "W1280", "T_new", "T_old"]
    tot = {m: Counter() for m in modes}
    per_cam = {m: Counter() for m in modes}
    for iid, path, cam in rows:
        img = imread(path)
        h, w = img.shape[:2]
        rects = _read_masks(con, iid)
        gts = []
        for c, cx, cy, bw, bh in con.execute("SELECT cls, cx, cy, w, h FROM boxes WHERE image_id=?", (iid,)):
            if masks.drops(SimpleNamespace(cx=cx, cy=cy, w=bw, h=bh), rects):
                continue
            gts.append((c, (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h))
        out = {}
        for sz in (640, 1280):
            r = model.predict(source=path, imgsz=sz, conf=0.25, iou=0.6, max_det=300, device=0, verbose=False)[0]
            d = r.boxes.data.cpu().numpy()[:, :6]
            out[f"W{sz}"] = d[tiling.cross_class_keep(d[:, :4], d[:, 4], d[:, 5], vids, 0.6)]
        # T_new 는 확대 확인을 더하기 전의 새 타일 모드다(문턱 32 까지) — 확인은 photos_variants.py 가 잰다
        out["T_new"], _ = tiling.detect(model, img, imgsz=1280, tile_imgsz=1280, device=0, conf=0.25, iou=0.6, max_det=300,
                                        names=names, **{**tiling.DEFAULTS, "verify_px": 0})
        out["T_old"], _ = tiling.detect(model, img, imgsz=640, tile_imgsz=640, device=0, conf=0.25, iou=0.6, max_det=300,
                                        names=names, **{**tiling.DEFAULTS, "small_px": 0, "verify_px": 0})
        scale = 1280 / max(w, h)
        gt_xy = np.array([g[1:] for g in gts], float).reshape(-1, 4)
        bins = [size_bin(min(g[3] - g[1], g[4] - g[2]) * scale) for g in gts]
        for m in modes:
            d = out[m]
            keep = []
            for x1, y1, x2, y2, cf, c in d[:, :6].tolist():
                if int(c) not in to_proj:
                    continue
                b = SimpleNamespace(cx=(x1 + x2) / 2 / w, cy=(y1 + y2) / 2 / h, w=(x2 - x1) / w, h=(y2 - y1) / h)
                if masks.drops(b, rects):
                    continue
                keep.append((x1, y1, x2, y2, cf, to_proj[int(c)]))
            t = tot[m]
            t["images"] += 1
            t["total"] += len(gts)
            for b in bins:
                t["total:" + b] += 1
            used = np.zeros(len(gts), bool)
            for x1, y1, x2, y2, cf, c in sorted(keep, key=lambda k: -k[4]):
                if len(gts):
                    v = iou_one((x1, y1, x2, y2), gt_xy)
                    v[used] = -1
                    k = int(v.argmax())
                    if v[k] >= 0.5:
                        used[k] = True
                        t["found"] += 1
                        t["found:" + bins[k]] += 1
                        t["klass"] += int(gts[k][0] == c)
                        continue
                t["false"] += 1
                t["false:" + size_bin(min(x2 - x1, y2 - y1) * scale)] += 1
            per_cam[m][(cam, "found")] += int(used.sum())
            per_cam[m][(cam, "false")] += len(keep) - int(used.sum())
            per_cam[m][(cam, "total")] += len(gts)
    n = tot["W1280"]["images"]
    print(f"승인 사진 {n}장 · 정답 {tot['W1280']['total']}개 (" + " · ".join(f"{b} {tot['W1280']['total:' + b]}" for b in SIZE_NAMES) + ")")
    print("| 방식 | 찾음 | 클래스까지 | 헛 박스 | " + " | ".join(f"찾음 {b}" for b in SIZE_NAMES) + " | " + " | ".join(f"헛 {b}" for b in SIZE_NAMES) + " |")
    print("|---" * (4 + 2 * len(SIZE_NAMES)) + "|")
    for m in modes:
        t = tot[m]
        print(f"| {m} | {t['found']} | {t['klass']} | {t['false']} | " + " | ".join(str(t['found:' + b]) for b in SIZE_NAMES)
              + " | " + " | ".join(str(t['false:' + b]) for b in SIZE_NAMES) + " |")
    cams = sorted({k[0] for k in per_cam["W1280"]})
    print("\n카메라별 찾음/정답 · 헛 박스")
    for cam in cams:
        print(f"  {cam}: " + " · ".join(f"{m} {per_cam[m][(cam, 'found')]}/{per_cam[m][(cam, 'total')]} 헛 {per_cam[m][(cam, 'false')]}"
                                         for m in modes))


if __name__ == "__main__":
    main()
