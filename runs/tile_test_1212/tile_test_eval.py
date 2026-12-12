"""자동 라벨링의 통째 모드와 타일 모드를 지금 DB 의 test·val 로 견준다 (2026-12-12, docs/next.md 3번).

`tools/test_tiles.py` 는 성분을 날것으로 합친 변형의 mAP 를 잰다 — 운영 타일 모드('통째 1280 + 조각 1280 의 작은 박스만 + 조각 박스
확대 확인', `predict.tiles`)는 거기에 없다. 여기서는 자동 라벨링(`predictor.AutoLabeler.run`)이 실제로 부르는 두 길을 그대로 부른다:
  W   통째: `model.predict(conf, iou, max_det, imgsz=predict.imgsz, classes=keep_ids)` + 차량 겹침 정리(`tiling.cross_class_keep`,
      `predict.class_iou`)
  T   타일: `tiling.detect(..., **tiling.settings(cfg))`, 조각 입력 `tiling.tile_imgsz` — 지금 설정 그대로(12-12 부터 확대 확인은 긴 변
      `verify_min_side` 3000px 이상 이미지만. 그 전에 잰 수치의 T 는 아래 TV 다)
  TV  타일인데 확대 확인을 모든 이미지에 건 것(verify_min_side 0 — 12-02 ~ 12-12 의 운영)
  T0  타일인데 확대 확인을 끈 것(verify_px 0) — 확인이 무엇을 버리는지 보려고
  TA  타일인데 작은 박스 문턱(small_px)도 확인도 끈 것 — 조각의 큰 박스까지 받되 차량 겹침 정리(tiles.class_iou)는 그대로.
      test_tiles 의 g2+full 은 클래스마다 NMS 라 같은 물체에 다른 클래스 박스가 둘 남을 수 있다(그만큼 클래스까지 맞힌 수·mAP 가
      오른다) — 운영 합치기로는 얼마나 남는지 보려고
짝짓기는 runs/tile_size_1202/photos_eval.py 와 같다(conf 순 탐욕 1:1, IoU 0.5, 클래스 무관 — 클래스는 따로). 가릴 영역이 반 이상 덮은
정답·예측은 뺀다(test 에서는 채점에서 빼는 자리, train·val 에서는 학습에서 빠지는 박스 — `masks.drops`). 묶음은 분할·AI Hub/직접 모은 것·
그림 크기(긴 변 1920 이하 · 2304–2999 · 3000 이상 = 카메라 사진 — 2304 는 2×2·겹침 0.2 의 조각이 1280 입력보다 커지기 시작하는 긴 변). **train 은 모델이 배운 그림이라 헛 박스·놓침이 적게 나온다** — 방식끼리 견주는 데만 쓸 것. 크기는 정답 박스 넓이의
제곱근을 이미지 긴 변을 predict.imgsz 로 줄였을 때의 px 로(test_tiles 의 SIZE_BINS 와 같은 정의).
DB 는 읽기 전용(`integrity.open_readonly`). 출력은 숫자만 — 카메라 키·파일 이름을 찍지 않는다(AI Hub 는 카메라 키 `ah-` 로 가른다).

    .venv\\Scripts\\python.exe runs\\tile_test_1212\\tile_test_eval.py [--splits test,val] [--device 1] [--limit N]
"""
import argparse
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from autolabel import classmap, masks, tiling  # noqa: E402
from autolabel.config import Config  # noqa: E402
from autolabel.integrity import open_readonly  # noqa: E402
from autolabel.predictor import build_class_map  # noqa: E402
from autolabel.store import _read_masks  # noqa: E402

SIZE_BINS = [(0, 16, "<16"), (16, 32, "16-32"), (32, 64, "32-64"), (64, 1e9, "64+")]
MATCH_IOU = 0.5
PHOTO_SIDE = 3000   # 긴 변이 이 이상이면 카메라 사진(PowerShot·폰) 묶음 — 12-02 에 확대 확인을 넣은 까닭이 이 사진들이다
SHRINK_SIDE = 2304  # 긴 변이 이보다 크면 2×2(겹침 0.2) 조각 한 변이 1280 을 넘어 조각 입력에서 줄어든다


def size_group(w: int, h: int) -> str:
    side = max(w, h)
    return "side3000+" if side >= PHOTO_SIDE else "side2304-2999" if side > SHRINK_SIDE else "side-2304"


def size_bin(px):
    for lo, hi, name in SIZE_BINS:
        if lo <= px < hi:
            return name
    return SIZE_BINS[-1][2]


def iou_one(b, o):
    x1 = np.maximum(b[0], o[:, 0]); y1 = np.maximum(b[1], o[:, 1])
    x2 = np.minimum(b[2], o[:, 2]); y2 = np.minimum(b[3], o[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    return inter / ((b[2] - b[0]) * (b[3] - b[1]) + (o[:, 2] - o[:, 0]) * (o[:, 3] - o[:, 1]) - inter + 1e-9)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(REPO / "config.yaml"))
    ap.add_argument("--splits", default="test,val")
    ap.add_argument("--device", default=None, help="기본: 설정의 device")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    from ultralytics import YOLO
    from ultralytics.utils.patches import imread

    cfg = Config.load(args.config)
    device = args.device if args.device is not None else cfg.device
    con = open_readonly(cfg.db)
    classes = [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    splits = [s.strip() for s in args.splits.split(",") if s.strip()]
    rows = con.execute(
        f"SELECT id, path, camera, split FROM images WHERE status='approved' AND split IN ({','.join('?' * len(splits))})"
        " ORDER BY id", splits).fetchall()
    if args.limit:
        rows = rows[:args.limit]

    weights = cfg.active_weights()
    model = YOLO(weights)
    cmap = build_class_map(model.names, classes, cfg.class_map)
    mapped_names = classmap.mapped_names(cmap, classes)
    n_model = len(classmap.names_dict(model.names))
    keep_ids = sorted(cmap) if len(cmap) < n_model else None
    imgsz = int(cfg.get("predict.imgsz") or cfg.imgsz)
    conf = float(cfg.get("predict.conf", 0.25))
    iou = float(cfg.get("predict.iou", 0.6))
    max_det = cfg.max_det
    class_iou = tiling.plain_class_iou(cfg)
    tcfg = tiling.settings(cfg)
    tile_sz = tiling.tile_imgsz(cfg, imgsz)
    group = tiling.vehicle_ids(mapped_names) if class_iou > 0 else frozenset()
    print(f"가중치 {Path(weights).name} · 통째 {imgsz} · conf {conf} · iou {iou} · max_det {max_det} · 통째 차량 정리 {class_iou}")
    print(f"타일 설정 {tcfg} · 조각 입력 {tile_sz}")

    model.predict(np.zeros((64, 64, 3), np.uint8), imgsz=imgsz, device=device, verbose=False)   # 예열 (predictor 와 같다)

    modes = ["W", "T", "TV", "T0", "TA"]
    tot = {m: defaultdict(Counter) for m in modes}          # tot[m][묶음]["found"] …
    per_cls = {m: Counter() for m in modes}                  # (클래스, found/total/false)
    secs = Counter()
    tiled = 0
    for n, (iid, path, cam, split) in enumerate(rows, 1):
        img = imread(path)
        if img is None:
            print(f"[건너뜀] 그림을 못 읽음 id={iid}")
            continue
        h, w = img.shape[:2]
        rects = _read_masks(con, iid)
        gts = []
        for c, cx, cy, bw, bh in con.execute("SELECT cls, cx, cy, w, h FROM boxes WHERE image_id=?", (iid,)):
            if masks.drops(SimpleNamespace(cx=cx, cy=cy, w=bw, h=bh), rects):
                continue
            gts.append((c, (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h))
        out = {}
        t0 = time.perf_counter()
        r = model.predict(source=path, conf=conf, iou=iou, max_det=max_det, imgsz=imgsz, device=device, verbose=False,
                          classes=keep_ids)[0]
        d = r.boxes.data.cpu().numpy()[:, :6]
        out["W"] = d[tiling.cross_class_keep(d[:, :4].tolist(), d[:, 4].tolist(), d[:, 5].tolist(), group, class_iou)]
        secs["W"] += time.perf_counter() - t0
        t0 = time.perf_counter()
        det, used = tiling.detect(model, img, imgsz=imgsz, device=device, conf=conf, iou=iou, max_det=max_det,
                                  names=mapped_names, tile_imgsz=tile_sz, classes=keep_ids, **tcfg)
        out["T"] = det[:, :6]
        secs["T"] += time.perf_counter() - t0
        tiled += int(used)
        t0 = time.perf_counter()
        detv, _ = tiling.detect(model, img, imgsz=imgsz, device=device, conf=conf, iou=iou, max_det=max_det,
                                names=mapped_names, tile_imgsz=tile_sz, classes=keep_ids, **{**tcfg, "verify_min_side": 0})
        out["TV"] = detv[:, :6]
        secs["TV"] += time.perf_counter() - t0
        t0 = time.perf_counter()
        det0, _ = tiling.detect(model, img, imgsz=imgsz, device=device, conf=conf, iou=iou, max_det=max_det,
                                names=mapped_names, tile_imgsz=tile_sz, classes=keep_ids, **{**tcfg, "verify_px": 0})
        out["T0"] = det0[:, :6]
        secs["T0"] += time.perf_counter() - t0
        t0 = time.perf_counter()
        deta, _ = tiling.detect(model, img, imgsz=imgsz, device=device, conf=conf, iou=iou, max_det=max_det,
                                names=mapped_names, tile_imgsz=tile_sz, classes=keep_ids,
                                **{**tcfg, "verify_px": 0, "small_px": 0})
        out["TA"] = deta[:, :6]
        secs["TA"] += time.perf_counter() - t0

        scale = imgsz / max(w, h)
        gt_xy = np.array([g[1:] for g in gts], float).reshape(-1, 4)
        bins = [size_bin(((g[3] - g[1]) * (g[4] - g[2])) ** 0.5 * scale) for g in gts]
        grp_keys = ("all", split, "aihub" if (cam or "").startswith("ah-") else "collected",
                    size_group(w, h))
        for m in modes:
            keep = []
            for x1, y1, x2, y2, cf, c in out[m].tolist():
                if int(c) not in cmap:
                    continue
                b = SimpleNamespace(cx=(x1 + x2) / 2 / w, cy=(y1 + y2) / 2 / h, w=(x2 - x1) / w, h=(y2 - y1) / h)
                if masks.drops(b, rects):
                    continue
                keep.append((x1, y1, x2, y2, cf, cmap[int(c)]))
            used_gt = np.zeros(len(gts), bool)
            got = Counter()
            for x1, y1, x2, y2, cf, c in sorted(keep, key=lambda k: -k[4]):
                if len(gts):
                    v = iou_one((x1, y1, x2, y2), gt_xy)
                    v[used_gt] = -1
                    k = int(v.argmax())
                    if v[k] >= MATCH_IOU:
                        used_gt[k] = True
                        got["found"] += 1
                        got["found:" + bins[k]] += 1
                        got["klass"] += int(gts[k][0] == c)
                        per_cls[m][(gts[k][0], "found")] += 1
                        continue
                got["false"] += 1
                got["false:" + size_bin(((x2 - x1) * (y2 - y1)) ** 0.5 * scale)] += 1
                per_cls[m][(c, "false")] += 1
            got["images"] += 1
            got["total"] += len(gts)
            for b in bins:
                got["total:" + b] += 1
            if m == "W":
                for g in gts:
                    for mm in modes:
                        per_cls[mm][(g[0], "total")] += 1
            for key in grp_keys:
                tot[m][key].update(got)
        if n % 25 == 0:
            print(f"  {n}/{len(rows)}", flush=True)

    names = ("<16", "16-32", "32-64", "64+")
    print(f"\n이미지 {len(rows)}장 — 조각을 쓴 장(긴 변 > min_side) {tiled}")
    print("ms/장: " + " · ".join(f"{m} {1000 * secs[m] / max(1, len(rows)):.0f}" for m in modes))
    for key in ["all"] + splits + ["collected", "aihub", "side-2304", "side2304-2999", "side3000+"]:
        t = tot["W"][key]
        if not t["images"]:
            continue
        print(f"\n[{key}] {t['images']}장 · 정답 {t['total']}개 (" + " · ".join(f"{b} {t['total:' + b]}" for b in names) + ")")
        print("| 방식 | 찾음 | 클래스까지 | 헛 박스 | " + " | ".join(f"찾음 {b}" for b in names) + " | "
              + " | ".join(f"헛 {b}" for b in names) + " |")
        print("|---" * (4 + 2 * len(names)) + "|")
        for m in modes:
            t = tot[m][key]
            print(f"| {m} | {t['found']} | {t['klass']} | {t['false']} | " + " | ".join(str(t['found:' + b]) for b in names)
                  + " | " + " | ".join(str(t['false:' + b]) for b in names) + " |")
    print("\n클래스별 찾음/정답 · 헛 박스 (전체)")
    for ci, cname in enumerate(classes):
        print(f"  {cname}: " + " · ".join(
            f"{m} {per_cls[m][(ci, 'found')]}/{per_cls[m][(ci, 'total')]} 헛 {per_cls[m][(ci, 'false')]}" for m in modes))


if __name__ == "__main__":
    main()
