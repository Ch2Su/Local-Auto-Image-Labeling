"""큰 카메라 사진에서 타일 모드를 살릴 길을 잰다 (2026-12-02, 사용자 '큰 사진에서 오히려 타일 추론이 필요한 건데 모순적').

5760px 사진의 2×2 조각은 한 변이 3200px 라 1280 입력으로 2.5배 줄어든다 — CCTV(1920px, 조각 1067px → 1.2배 확대)에서 잰 것과
다른 영역이다. 후보 둘:
  F{K}   조각을 더 잘게 — 조각 한 변이 FINE_SIDE(1422px = 1280/0.9) 이하가 되는 가장 작은 K (2560px 이하 이미지는 K=2 그대로)
  +V     조각이 낸 박스를 저장하기 전에 확대해서 다시 본다 — 박스 둘레를 원본 해상도에서 잘라 박스 긴 변이 640 입력의 ZOOM px 가
         되게 넣고, 같은 자리(IoU ≥ 0.3)의 최고 신뢰도가 VERIFY 미만이면 버린다
대상: DB 의 승인된 카메라 사진(긴 변 3000px 이상). DB 는 읽기만. 짝짓기·가릴 영역은 photos_eval.py 와 같다. 숫자만 낸다.
  .venv\\Scripts\\python.exe runs\\tile_size_1202\\photos_variants.py [--device 1]
"""
import argparse
import math
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from autolabel import masks, tiling  # noqa: E402
from autolabel.store import _read_masks  # noqa: E402

WHOLE, TILE = 1280, 1280
GATE = 32                      # 조각 박스의 긴 변(통째 입력 기준) 문턱 — 운영 값
FINE_SIDE = 1422               # 조각 한 변의 상한(px) — 1280 입력에서 0.9배 이상
ZOOMS = (32, 64, 128)          # 확대 확인에서 박스 긴 변이 640 입력에 차지할 px
CONF, IOU, MAXDET = 0.25, 0.6, 300
S = dict(tiling.DEFAULTS, verify_min_side=0)   # 12-12 부터 운영은 긴 변 3000 이상만 확인한다 — 여기서 잰 T2+V 는 모든 이미지에 건다
SIZE_EDGES, SIZE_NAMES = (16, 32, 64), ("<16", "16-32", "32-64", "64+")
DEV = 0


def size_bin(px):
    for e, n in zip(SIZE_EDGES, SIZE_NAMES):
        if px < e:
            return n
    return SIZE_NAMES[-1]


def iou_one(b, o):
    o = np.asarray(o, float).reshape(-1, 4)
    x1 = np.maximum(b[0], o[:, 0]); y1 = np.maximum(b[1], o[:, 1])
    x2 = np.minimum(b[2], o[:, 2]); y2 = np.minimum(b[3], o[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    return inter / ((b[2] - b[0]) * (b[3] - b[1]) + (o[:, 2] - o[:, 0]) * (o[:, 3] - o[:, 1]) - inter + 1e-9)


def fine_k(w, h):
    k = 2
    while max(w, h) / (k - (k - 1) * S["overlap"]) > FINE_SIDE:
        k += 1
    return k


def component(model, img, comp, imgsz, cid):
    d, dt = tiling.run_component(model, img, comp, overlap=S["overlap"], edge_px=S["edge_px"], imgsz=imgsz, device=DEV)
    d = np.concatenate([d, np.full((len(d), 1), cid, np.float32)], 1)
    return d[d[:, 6] == 0], dt


def gated(d, w, h):
    longs = np.maximum(d[:, 2] - d[:, 0], d[:, 3] - d[:, 1]) * (WHOLE / max(w, h))
    return d[longs < GATE]


def zoom_conf(model, img, boxes, zoom):
    """박스마다 — 둘레를 원본에서 잘라 긴 변이 640 입력의 zoom px 가 되게 넣었을 때 같은 자리의 최고 신뢰도(클래스 무관).
    2026-12-02 에 타일 모드에 넣으면서(`tiling.zoom_conf` — 사용자 '조각 박스만 확인') 제품의 그 함수를 그대로 부른다. 처음 잴 때는
    이 파일에 같은 식이 따로 있었다(git 37cf137)."""
    return tiling.zoom_conf(model, img, [b[:4] for b in boxes], zoom=zoom, device=DEV)


def same_boxes(a, b):
    """두 검출(x1 y1 x2 y2 conf cls …)이 같은가 — 줄 수가 같고, 좌표 0.5px·conf 0.01 안에서 1:1."""
    if len(a) != len(b):
        return False
    a = a[np.lexsort((a[:, 1], a[:, 0]))][:, :6]
    b = b[np.lexsort((b[:, 1], b[:, 0]))][:, :6]
    return bool(len(a) == 0 or (np.abs(a[:, :4] - b[:, :4]).max() <= 0.5 and np.abs(a[:, 4] - b[:, 4]).max() <= 0.01
                                and (a[:, 5] == b[:, 5]).all()))


FOLD_NAMES = ["bicycle", "bus", "car", "motorcycle", "person", "scooter", "truck", "pickup", "responder", "cone"]
FOLD_W = Path.home() / "new_env/yolo/runs_cmp_g0/a0b_s1_f{f}/weights/last.pt"


def db_items(limit):
    """DB 의 승인된 카메라 사진 — (갈래, 가중치 없음, 경로, 정답[(이름, cx, cy, w, h) 정규화], 가릴 영역)."""
    con = sqlite3.connect(f"file:{(REPO / 'data/visible/labeling.db').as_posix()}?mode=ro", uri=True)
    classes = [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    rows = con.execute("SELECT id, path FROM images WHERE status='approved' AND MAX(width, height) >= 3000"
                       " ORDER BY id").fetchall()[:limit or None]
    for iid, path in rows:
        gts = [(classes[c], cx, cy, bw, bh) for c, cx, cy, bw, bh in
               con.execute("SELECT cls, cx, cy, w, h FROM boxes WHERE image_id=?", (iid,))]
        yield None, path, gts, _read_masks(con, iid)


def fold_items(data, folds, arm, limit):
    """5-fold 의 val(tile_size_eval.py 와 같은 세트 — 가릴 영역은 이미 칠해져 있고 덮인 라벨은 빠져 있다)."""
    for f in folds:
        weights = None if arm == "operating" else str(FOLD_W).format(f=f)
        ds = Path(data) / f"f{f}" / "dataset"
        for p in sorted((ds / "images" / "val").iterdir())[:limit or None]:
            label = ds / "labels" / "val" / (p.stem + ".txt")
            gts = []
            if label.exists():
                for line in label.read_text().splitlines():
                    t = line.split()
                    if len(t) >= 5:
                        gts.append((FOLD_NAMES[int(t[0])], *map(float, t[1:5])))
            yield weights, str(p), gts, []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="0")
    ap.add_argument("--weights", default=str(REPO / "models" / "best.pt"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--folds", default="", help="적으면 DB 대신 5-fold val 을 잰다(예: 0,1,2,3,4)")
    ap.add_argument("--data", default="/mnt/c/datasets/a0b_1128")
    ap.add_argument("--arm", default="operating", choices=["operating", "coco_s1"])
    ap.add_argument("--check", action="store_true",
                    help="제품의 tiling.detect(설정 기본값)가 여기서 잰 T2+V64@0.25 와 같은 박스를 내는지 함께 본다(장마다 한 번 더 돈다)")
    args = ap.parse_args()
    global DEV
    DEV = int(args.device) if args.device.isdigit() else args.device
    from ultralytics import YOLO
    from ultralytics.utils.patches import imread

    if args.folds:
        items = fold_items(args.data, [int(x) for x in args.folds.split(",")], args.arm, args.limit)
        valid = set(FOLD_NAMES)
    else:
        items = db_items(args.limit)
        con = sqlite3.connect(f"file:{(REPO / 'data/visible/labeling.db').as_posix()}?mode=ro", uri=True)
        valid = {r[0] for r in con.execute("SELECT name FROM classes")}
    model = loaded = None
    verify = [(z, v) for z in ZOOMS for v in (0.1, 0.25)]
    modes = (["W1280", "W+Vs64@0.25", "T2", "TF"] + [f"T2+V{z}@{v}" for z, v in verify] + [f"TF+V{z}@{v}" for z, v in verify]
             + ["T2+Vall64@0.25", "TF+Vall64@0.25"])
    tot = defaultdict(Counter)
    secs = defaultdict(float)
    cand = []                      # 조각 박스(문턱·conf 0.25 통과)의 (갈래, 정답 여부, 조각 conf, {zoom: (any, same)})
    ks = Counter()
    chk = Counter()
    for weights, path, raw_gts, rects in items:
        weights = weights or args.weights
        if weights != loaded:
            model, loaded = YOLO(weights), weights
            names = model.names
            vids = tiling.vehicle_ids(names)
            model.predict(np.zeros((64, 64, 3), np.uint8), imgsz=WHOLE, device=DEV, verbose=False)
        img = imread(path)
        h, w = img.shape[:2]
        grp = "큰 사진(긴 변 > 2560)" if max(w, h) > 2560 else "2560 이하"

        def masked(x1, y1, x2, y2):
            return masks.drops(SimpleNamespace(cx=(x1 + x2) / 2 / w, cy=(y1 + y2) / 2 / h, w=(x2 - x1) / w, h=(y2 - y1) / h), rects)

        gts = []
        for name, cx, cy, bw, bh in raw_gts:
            g = ((cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h)
            if not masked(*g):
                gts.append((name, *g))
        gt_xy = np.array([g[1:] for g in gts], float).reshape(-1, 4)
        k = fine_k(w, h)
        ks[k] += 1
        full, dt = component(model, img, "full", WHOLE, 0)
        secs["full"] += dt
        t2, dt = component(model, img, "g2", TILE, 1)
        secs["g2"] += dt
        tf, dt = component(model, img, f"g{k}", TILE, 1) if k != 2 else (t2, 0.0)
        secs["fine"] += dt
        parts = {"T2": gated(t2, w, h), "TF": gated(tf, w, h)}
        zc = {}
        for name, d in parts.items():
            live = d[d[:, 4] >= CONF]
            boxes = [tuple(r[:6]) for r in live.tolist()]
            t0 = time.perf_counter()
            per_zoom = {z: zoom_conf(model, img, boxes, z) for z in ZOOMS} if boxes else {z: [] for z in ZOOMS}
            secs["verify_" + name] += time.perf_counter() - t0
            zc[name] = (live, per_zoom)
            for i, b in enumerate(boxes):
                if names[int(b[5])] not in valid or masked(*b[:4]):
                    continue
                best = float(iou_one(b, gt_xy).max()) if len(gts) else 0.0
                kind = "TP" if best >= 0.5 else "FP" if best < 0.1 else "part"
                cand.append((name, kind, b[4], {z: per_zoom[z][i] for z in ZOOMS}, grp))
        out = {"W1280": tiling.merge_cross(full, IOU, S["cross_iou"], MAXDET, CONF, group=vids, iou_class=S["class_iou"])}
        # 통째가 낸 작은 박스(긴 변 < GATE, conf ≥ 0.25)에도 같은 확인을 건 꼴 — 확대 64px · 0.25
        longs_f = np.maximum(full[:, 2] - full[:, 0], full[:, 3] - full[:, 1]) * (WHOLE / max(w, h))
        small_f = (full[:, 4] >= CONF) & (longs_f < GATE)
        fb = [tuple(r[:6]) for r in full[small_f].tolist()]
        ok = np.ones(len(full), bool)
        if fb:
            ok[np.flatnonzero(small_f)] = [z >= 0.25 for z in zoom_conf(model, img, fb, 64)]
        full_v = full[ok]
        out["W+Vs64@0.25"] = tiling.merge_cross(full_v, IOU, S["cross_iou"], MAXDET, CONF, group=vids, iou_class=S["class_iou"])
        for name in parts:
            live, per_zoom = zc[name]
            keep = live[[zz >= 0.25 for zz in per_zoom[64]]] if len(live) else live
            out[f"{name}+Vall64@0.25"] = tiling.merge_cross(np.concatenate([keep, full_v]), IOU, S["cross_iou"], MAXDET, CONF,
                                                            group=vids, iou_class=S["class_iou"])
        for name, d in parts.items():
            out[name] = tiling.merge_cross(np.concatenate([d, full]), IOU, S["cross_iou"], MAXDET, CONF, group=vids,
                                           iou_class=S["class_iou"])
            live, per_zoom = zc[name]
            for z, v in verify:
                keep = live[[zz >= v for zz in per_zoom[z]]] if len(live) else live
                out[f"{name}+V{z}@{v}"] = tiling.merge_cross(np.concatenate([keep, full]), IOU, S["cross_iou"], MAXDET, CONF,
                                                             group=vids, iou_class=S["class_iou"])
        if args.check:
            # 제품의 길(설정 기본값 그대로의 tiling.detect)이 여기서 잰 T2+V64@0.25 와 같은 박스를 내는가
            st = {}
            prod, _ = tiling.detect(model, img, imgsz=WHOLE, tile_imgsz=TILE, device=DEV, conf=CONF, iou=IOU, max_det=MAXDET,
                                    names=names, stats=st, **S)
            mine = out[f"T2+V{S['verify_px']:g}@{S['verify_conf']:g}"]
            chk["images"] += 1
            chk["same"] += int(same_boxes(prod, mine))
            chk["boxes_prod"] += len(prod)
            chk["boxes_mine"] += len(mine)
            chk["checked"] += st.get("checked", 0)
            chk["rejected"] += st.get("rejected", 0)
        scale = WHOLE / max(w, h)
        bins = [size_bin(min(g[3] - g[1], g[4] - g[2]) * scale) for g in gts]
        for m in modes:
            t = tot[(grp, m)]
            t["images"] += 1
            t["total"] += len(gts)
            for b in bins:
                t["total:" + b] += 1
            keep = [(x1, y1, x2, y2, cf, names[int(c)]) for x1, y1, x2, y2, cf, c in out[m][:, :6].tolist()
                    if names[int(c)] in valid and not masked(x1, y1, x2, y2)]
            used = np.zeros(len(gts), bool)
            for x1, y1, x2, y2, cf, c in sorted(keep, key=lambda q: -q[4]):
                if len(gts):
                    v = iou_one((x1, y1, x2, y2), gt_xy)
                    v[used] = -1
                    j = int(v.argmax())
                    if v[j] >= 0.5:
                        used[j] = True
                        t["found"] += 1
                        t["found:" + bins[j]] += 1
                        t["klass"] += int(gts[j][0] == c)
                        continue
                t["false"] += 1
                t["false:" + size_bin(min(x2 - x1, y2 - y1) * scale)] += 1
    groups = sorted({g for g, _ in tot})
    n = sum(tot[(g, "W1280")]["images"] for g in groups) or 1
    print(f"잘게 나눈 K: {dict(ks)} · 장당 ms: " + " · ".join(f"{k} {v / n * 1000:.0f}" for k, v in secs.items()))
    if args.check:
        print(f"제품 대조(tiling.detect 기본값 ↔ T2+V{S['verify_px']:g}@{S['verify_conf']:g}): {chk['same']}/{chk['images']}장 같음 · "
              f"박스 {chk['boxes_prod']} ↔ {chk['boxes_mine']} · 확대 확인 {chk['checked']}개 중 {chk['rejected']}개 뺌")
    for g in groups:
        base = tot[(g, "W1280")]
        print()
        print(f"## {g} — {base['images']}장 · 정답 {base['total']}개 (" + " · ".join(f"{b} {base['total:' + b]}" for b in SIZE_NAMES) + ")")
        print("| 방식 | 찾음 | 클래스까지 | 헛 박스 | " + " | ".join(f"찾음 {b}" for b in SIZE_NAMES) + " | "
              + " | ".join(f"헛 {b}" for b in SIZE_NAMES) + " |")
        print("|---" * (4 + 2 * len(SIZE_NAMES)) + "|")
        for m in modes:
            t = tot[(g, m)]
            print(f"| {m} | {t['found']} | {t['klass']} | {t['false']} | " + " | ".join(str(t['found:' + b]) for b in SIZE_NAMES)
                  + " | " + " | ".join(str(t['false:' + b]) for b in SIZE_NAMES) + " |")
        print("조각 박스(문턱 통과·conf ≥ 0.25)를 확대해 다시 봤을 때 같은 자리의 신뢰도:")
        for name in ("T2", "TF"):
            for kind in ("TP", "FP", "part"):
                cs = [c for c in cand if c[0] == name and c[1] == kind and c[4] == g]
                if not cs:
                    continue
                line = f"  {name} {kind} {len(cs)}개 · 조각 conf 중앙 {np.median([c[2] for c in cs]):.2f}"
                for z in ZOOMS:
                    a = np.array([c[3][z] for c in cs])
                    line += f" · 확대 {z}px: 중앙 {np.median(a):.2f}, ≥0.1 {int((a >= 0.1).sum())}, ≥0.25 {int((a >= 0.25).sum())}"
                print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
