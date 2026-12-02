"""통째 1280 에 '작은 박스만 타일' 을 더하면 나아지는가 — 추론만 (2026-12-02, 사용자 '타일 모드랑 기본이랑 같이 돌린 다음 더 나은
결과로 자동으로 되도록 … 타일 추론은 큰 객체에선 오히려 악효과').

정답이 없는 그림에서 어느 쪽이 '더 나은지' 는 알 수 없으니, 장마다 고르지 않고 박스 크기로 맡긴다: 큰 물체는 통째 1280 만,
타일 조각이 낸 박스는 긴 변(1280 으로 줄였을 때)이 문턱보다 작은 것만 받는다. 문턱·조각 입력 크기를 바꿔 가며 지금 두 방식과 견준다.
  W        통째 1280 — 지금 자동 라벨링 그대로(model.predict conf·iou·max_det = config, 차량 정리 tiling.cross_class_keep)
  T        타일 모드 그대로(tiling.detect, predict.tiles). 이 표를 잰 때는 통째 성분·조각 모두 640 · 조각 박스 전부였고,
           같은 날 타일 모드를 G1280_32 로 바꿨다(사용자 '문턱 32') — 지금 다시 돌리면 T 는 통째 1280 · 조각 1280 · 문턱 32 다
  G0       통째 1280 성분만(타일 박스 0개) — 아래 G 와 같은 합치기 길. W 와의 차이가 합치기 길의 몫이다
  G{s}_{t} 통째 1280 성분 + 2×2 조각(입력 s) 가운데 잘리지 않고 긴 변 < t px(1280 환산)인 박스만 → tiling.merge_cross(운영 타일과
           같은 순서·기준: 조각 먼저, 같은 성분끼리 iou, 조각↔통째 cross_iou, 차량끼리 class_iou, 합친 뒤 conf·max_det)
           t = inf 는 문턱 없음(통째 1280 + 조각 전부)
짝짓기는 runs/compare_1118_pretrain/tile_eval.py 와 같다(conf 순 탐욕 1:1, IoU 0.5, 클래스 무관 — 클래스가 맞는지는 따로).
헛 박스는 가장 많이 겹친 정답과의 IoU 로 중복(≥0.5 — 그 정답은 이미 다른 예측과 짝)·일부(0.1–0.5)·정답 없음으로 가른다.
크기는 정답·예측 모두 1280 으로 줄였을 때의 짧은 변이다.

세트: C:\\datasets\\a0b_1128\\f<N>\\dataset 의 val(fold 다섯 — 겹치지 않는 카메라, 합치면 291장. 승인 383장 가운데 test 44장과
늘 train 인 48장은 어느 val 에도 없다 — 12-02 에 고침, 전에는 '승인 383장' 이라고 적었다. 가릴 영역은 칠해져 있다).
--check N: 장마다 T(운영 함수 그대로)가 같은 조각 크기·문턱의 G 와 같은지 앞 N 장씩 견준다(다르면 멈춘다).
갈래:
  operating  운영 가중치 models/best_y26m_8cls.pt(옛 데이터로만 배웠다 — 새 데이터를 본 적 없다, 640 학습, 8클래스)로 다섯 fold 전부
  coco_s1    fold 마다 그 fold 를 빼고 1280 으로 학습한 last.pt(COCO 출발 seed 1, 10클래스)로 그 fold 의 val
WSL(yolo_final — Ultralytics 8.4.212)에서 돈다. 그림·좌표는 출력하지 않는다(AI Hub 그림이 섞인 세트다).
  python tile_size_eval.py --out tile_size_eval.jsonl
"""
import argparse
import json
import math
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
from autolabel import tiling  # noqa: E402

DATA = Path("/mnt/c/datasets/a0b_1128")
NAMES = ["bicycle", "bus", "car", "motorcycle", "person", "scooter", "truck", "pickup", "responder", "cone"]
OPERATING = REPO / "models" / "best_y26m_8cls.pt"
FOLD_W = Path.home() / "new_env/yolo/runs_cmp_g0/a0b_s1_f{f}/weights/last.pt"
WHOLE = 1280
TILE_SIZES = (640, 1280)
GATES = (32, 64, 128, math.inf)          # 조각 박스의 긴 변(1280 환산) 문턱
SIZE_EDGES = (16, 32, 64, 128)           # 크기 칸: <16 · 16–32 · 32–64 · 64–128 · 128+ (짧은 변, 1280 환산)
SIZE_NAMES = ("<16", "16-32", "32-64", "64-128", "128+")
MATCH_IOU = 0.5
VEH = set(tiling.VEHICLES)
DEV = "0"                                # --device 로 바꾼다(시험은 cpu)


def size_bin(px: float) -> str:
    for e, n in zip(SIZE_EDGES, SIZE_NAMES):
        if px < e:
            return n
    return SIZE_NAMES[-1]


def iou_one(box, others):
    x1 = np.maximum(box[0], others[:, 0]); y1 = np.maximum(box[1], others[:, 1])
    x2 = np.minimum(box[2], others[:, 2]); y2 = np.minimum(box[3], others[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    a = (box[2] - box[0]) * (box[3] - box[1])
    b = (others[:, 2] - others[:, 0]) * (others[:, 3] - others[:, 1])
    return inter / (a + b - inter + 1e-9)


def load_gt(label: Path, w: int, h: int):
    out = []
    if label.exists():
        for line in label.read_text().split("\n"):
            t = line.split()
            if len(t) >= 5:
                c, cx, cy, bw, bh = int(t[0]), *map(float, t[1:5])
                out.append((NAMES[c], (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h))
    return out


def tally(t: Counter, gts, d: np.ndarray, names, scale: float) -> None:
    """한 장 — d 의 열 x1 y1 x2 y2 conf cls. scale = 1280 환산 배율."""
    xy, cf = d[:, :4].astype(float), d[:, 4]
    pn = [names[int(c)] for c in d[:, 5]]
    t["images"] += 1
    t["pred"] += len(d)
    gt_xy = np.array([g[1:] for g in gts], dtype=float).reshape(-1, 4)
    used = np.zeros(len(gts), bool)
    bins = [size_bin(min(g[3] - g[1], g[4] - g[2]) * scale) for g in gts]
    for g, sb in zip(gts, bins):
        t["total"] += 1
        t["total:" + g[0]] += 1
        t["size_total:" + sb] += 1
    unmatched = []
    for j in np.argsort(-cf):
        if len(gts):
            v = iou_one(xy[j], gt_xy)
            v[used] = -1
            k = int(v.argmax())
            if v[k] >= MATCH_IOU:
                used[k] = True
                gc = gts[k][0]
                t["found"] += 1
                t["found:" + gc] += 1
                t["size_found:" + bins[k]] += 1
                if gc == pn[j]:
                    t["klass"] += 1
                    t["klass:" + gc] += 1
                    t["size_klass:" + bins[k]] += 1
                continue
        unmatched.append(j)
    for j in unmatched:
        t["false"] += 1
        sb = size_bin(min(xy[j, 2] - xy[j, 0], xy[j, 3] - xy[j, 1]) * scale)
        t["size_false:" + sb] += 1
        best = float(iou_one(xy[j], gt_xy).max()) if len(gts) else 0.0
        kind = "dup" if best >= 0.5 else "part" if best >= 0.1 else "none"
        t[kind] += 1
        t[f"size_{kind}:{sb}"] += 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="operating,coco_s1")
    ap.add_argument("--folds", default="0,1,2,3,4")
    ap.add_argument("--out", default=str(HERE / "tile_size_eval.jsonl"))
    ap.add_argument("--device", default="0")
    ap.add_argument("--limit", type=int, default=0, help="fold 마다 앞 N 장만(시험용)")
    ap.add_argument("--check", type=int, default=3, help="T 를 운영 함수 그대로 부른 것과 G 의 같은 길이 맞는지 견줄 장 수")
    args = ap.parse_args()
    global DEV
    DEV = args.device
    from ultralytics import YOLO
    from ultralytics.utils.patches import imread

    raw = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))["predict"]

    class Cfg:
        @staticmethod
        def get(key):
            return raw.get(key.split(".", 1)[1])

    s = tiling.settings(Cfg())
    tile_sz = tiling.tile_imgsz(Cfg(), raw["imgsz"])
    conf, iou, max_det = float(raw["conf"]), float(raw["iou"]), int(raw["max_det"])
    plain_ciou = tiling.plain_class_iou(Cfg())
    assert int(raw["imgsz"]) == WHOLE, raw["imgsz"]
    gate = s["small_px"] if s["small_px"] > 0 else math.inf
    same_g = f"G{tile_sz}_{'inf' if gate == math.inf else int(gate)}"     # T 와 같은 길의 G (--check)
    print(f"설정: 통째 {WHOLE} · 타일 모드 조각 {tile_sz} · conf {conf} · iou {iou} · max_det {max_det} · 타일 {s}", flush=True)
    modes = ["W", "T", "G0"] + [f"G{ts}_{'inf' if g == math.inf else g}" for ts in TILE_SIZES for g in GATES]
    tallies = defaultdict(Counter)
    secs = defaultdict(float)
    nimg = Counter()
    folds = [int(x) for x in args.folds.split(",")]
    for arm in args.arms.split(","):
        model = names = None
        for f in folds:
            wpath = OPERATING if arm == "operating" else Path(str(FOLD_W).format(f=f))
            if model is None or arm != "operating":
                model = YOLO(str(wpath))
                names = model.names
                model.predict(np.zeros((64, 64, 3), np.uint8), imgsz=WHOLE, device=DEV, verbose=False)   # 예열
            vids = tiling.vehicle_ids(names)
            ds = DATA / f"f{f}" / "dataset"
            files = sorted((ds / "images" / "val").iterdir())[:args.limit or None]
            for n, p in enumerate(files):
                img = imread(str(p))
                h, w = img.shape[:2]
                gts = load_gt(ds / "labels" / "val" / (p.stem + ".txt"), w, h)
                scale = WHOLE / max(w, h)
                out = {}
                t0 = time.perf_counter()
                r = model.predict(source=str(p), conf=conf, iou=iou, max_det=max_det, imgsz=WHOLE, device=DEV, verbose=False)[0]
                dW = r.boxes.data.cpu().numpy().astype(np.float32)[:, :6].reshape(-1, 6)
                out["W"] = dW[tiling.cross_class_keep(dW[:, :4], dW[:, 4], dW[:, 5], vids, plain_ciou)]
                secs["W"] += time.perf_counter() - t0
                t0 = time.perf_counter()
                # T 는 문턱까지의 타일 모드다 — 같은 날 더한 확대 확인(verify_px)은 끄고 잰다(그것은 photos_variants.py 가 잰다)
                dT, _ = tiling.detect(model, img, imgsz=WHOLE, tile_imgsz=tile_sz, device=DEV, conf=conf, iou=iou,
                                      max_det=max_det, names=names, **{**s, "verify_px": 0})
                out["T"] = dT
                secs["T"] += time.perf_counter() - t0
                t0 = time.perf_counter()
                full, _ = tiling.run_component(model, img, "full", overlap=s["overlap"], edge_px=s["edge_px"], imgsz=WHOLE, device=DEV)
                secs["full_raw"] += time.perf_counter() - t0
                full = np.concatenate([full, np.zeros((len(full), 1), np.float32)], 1)        # comp 칸 = 0 (통째)
                big = max(w, h) > s["min_side"]
                tiles = {}
                for ts in TILE_SIZES:
                    t0 = time.perf_counter()
                    if big:
                        d, _ = tiling.run_component(model, img, f"g{s['grid']}", overlap=s["overlap"], edge_px=s["edge_px"],
                                                    imgsz=ts, device=DEV)
                        d = np.concatenate([d, np.ones((len(d), 1), np.float32)], 1)
                        d = d[d[:, 6] == 0]                                                   # 잘린 조각 박스 버림
                    else:
                        d = np.zeros((0, 8), np.float32)
                    tiles[ts] = d
                    secs[f"tiles{ts}"] += time.perf_counter() - t0
                out["G0"] = tiling.merge_cross(full, iou, s["cross_iou"], max_det, conf, group=vids, iou_class=s["class_iou"])
                for ts in TILE_SIZES:
                    d = tiles[ts]
                    longs = np.maximum(d[:, 2] - d[:, 0], d[:, 3] - d[:, 1]) * scale
                    for g in GATES:
                        keep = d[longs < g]
                        both = np.concatenate([keep, full])                                  # 조각 먼저(tiling.detect 와 같은 순서)
                        out[f"G{ts}_{'inf' if g == math.inf else g}"] = tiling.merge_cross(
                            both, iou, s["cross_iou"], max_det, conf, group=vids, iou_class=s["class_iou"])
                if args.check and nimg[arm] < args.check and same_g in out:
                    # 12-02 부터 운영 타일 모드(T)는 통째 1280 + 조각 tile_sz · 문턱 small_px 다 — 같은 조각 크기·문턱의 G 와 같아야
                    # 한다(그 전에는 통째도 tile_sz 로 돌려 G{tile_sz}_inf 와 견줬다). 조각을 쓰지 않는 작은 이미지도 견준다
                    same_path = out[same_g]
                    ok = same_path.shape == dT.shape and np.allclose(same_path[:, :6], dT[:, :6], atol=1e-3)
                    print(f"  대조 {arm} f{f} {n}: 운영 타일 {len(dT)} · {same_g} {len(same_path)} · {'같음' if ok else '다름'}",
                          flush=True)
                    if not ok:
                        raise SystemExit(f"{same_g} 의 합치기 길이 tiling.detect 와 다르다")
                for m in modes:
                    tally(tallies[(arm, m)], gts, out[m], names, scale)
                nimg[arm] += 1
            print(f"{arm} f{f}: {len(files)}장 — W 찾음 {tallies[(arm, 'W')]['found']} · T {tallies[(arm, 'T')]['found']}", flush=True)
    with open(args.out, "a", encoding="utf-8") as fp:
        for (arm, m), t in tallies.items():
            fp.write(json.dumps({"arm": arm, "mode": m, "whole": WHOLE, "tile_mode": tile_sz, **t}, ensure_ascii=False) + "\n")
    n_all = sum(nimg.values()) or 1
    print("\n장당 초(모델 올리기 제외, 두 갈래 평균): " + " · ".join(f"{k} {v / n_all * 1000:.0f}ms" for k, v in secs.items()))
    for arm in args.arms.split(","):
        tot = tallies[(arm, "W")]
        print(f"\n## {arm} — 정답 {tot['total']} · {tot['images']}장")
        print("| 방식 | 찾음 | 클래스까지 | 헛 박스 | 중복 | 일부 | 정답 없음 | " + " | ".join(f"찾음 {b} ({tot['size_total:' + b]})" for b in SIZE_NAMES)
              + " | " + " | ".join(f"헛 {b}" for b in SIZE_NAMES) + " |")
        print("|---" * (7 + 2 * len(SIZE_NAMES)) + "|")
        for m in modes:
            t = tallies[(arm, m)]
            print(f"| {m} | {t['found']} | {t['klass']} | {t['false']} | {t['dup']} | {t['part']} | {t['none']} | "
                  + " | ".join(str(t['size_found:' + b]) for b in SIZE_NAMES) + " | "
                  + " | ".join(str(t['size_false:' + b]) for b in SIZE_NAMES) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
