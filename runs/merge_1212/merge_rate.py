"""운영 검출기가 붙어 있는 차 여러 대를 한 박스로 묶는 빈도를 승인 라벨로 잰다 (2026-12-12, 사용자 'Measure it').

docs/tracking.md '정할 것' 2 — 추적 ID 바뀜 판정을 '검출기가 물체를 하나씩 잘 잡게 된 뒤' 로 미뤘다(대조 시트의 줄 대부분이 여러 차를
한 박스로 묶은 것이었다). 그 '뒤' 를 알려면 묶음의 빈도가 필요하다. DB 는 읽기 전용(`tools/label_qa.load_db`), 예측은
`label_qa.predict_all` 을 그대로 쓴다(conf 0.1 이상 저장 · NMS IoU 는 predict.iou). 가릴 영역이 반 이상 덮은 라벨·예측은 뺀다(label_qa 와
같은 판정). 결과는 git 밖 `data/visible/merge_rate/<날짜>_<가중치>_<imgsz>/`(이미지 번호가 든 목록·시트).

- 차량 = `tiling.VEHICLES`(car·truck·bus·pickup·responder). 차량끼리는 클래스를 가리지 않는다(묶음은 클래스와 상관없다).
- **품는다**: 라벨 박스 넓이의 `HOLD`(0.7) 이상이 예측 박스 안에 있다.
- **묶음 예측**: 신뢰도 `--conf`(0.25 — 자동 라벨링·추적의 첫 짝짓기 문턱) 이상인 차량 예측이 차량 라벨을 둘 이상 품고, 품은 라벨을
  다 담는 상자(무리 상자)와의 IoU 가 그 라벨 하나하나와의 IoU 보다 크다 — 한 대보다 무리에 더 맞는 박스다. 버스 박스 안에 든 승용차처럼
  큰 차가 작은 차를 품기만 한 것은 무리 상자가 큰 차 박스와 같아져 들지 않는다.
- **찾은 라벨**(`found50`): 묶음 예측을 뺀 차량 예측과 IoU 0.5 이상으로 **한 예측에 한 라벨씩** 짝지어진 라벨(IoU 큰 짝부터 —
  `one_to_one`). 처음 판(12-12 낮)은 묶음 예측 자신과 IoU 0.5 를 넘거나 한 예측이 여러 라벨에 0.5 를 넘어도 '찾음' 으로 쳐서 찾음을
  부풀리고 삼켜짐을 줄였다(같은 날 리뷰 05 — 640 에서 찾음 490 → 486, 삼켜짐 8 → 12).
- **삼켜진 라벨**: 묶음 예측이 품은 라벨 가운데 찾지 못한 것 — 묶음 때문에 제 박스를 잃은 차.
- **닿은 라벨**(`touching`): 다른 차량 라벨과 조금이라도 겹치는 라벨 — 묶음이 생길 수 있는 자리. 그 가운데 찾은 것·삼켜진 것도 센다.
- 좌표는 정규화 그대로 센다 — IoU·품는 몫은 가로·세로를 따로 늘려도 같다.
- 출처는 카메라 키로 가른다(`ah-` = AI Hub, 나머지 = 직접 모은 것). **AI Hub 그림이 든 시트는 Claude 가 열지 않는다**(루트 CLAUDE.md).

    .venv\\Scripts\\python.exe runs/merge_1212/merge_rate.py --imgsz 640 1280
    .venv\\Scripts\\python.exe runs/merge_1212/merge_rate.py --imgsz 1280 --reuse     # 저장한 예측으로 셈만 다시
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from autolabel.config import Config, resolve  # noqa: E402
from autolabel.integrity import RefusedDB, open_readonly  # noqa: E402
from autolabel.tiling import vehicle_ids  # noqa: E402
from label_qa import applied_rects, load_db, predict_all, unmasked_labels, unmasked_preds  # noqa: E402

HOLD = 0.7
MATCH_IOU = 0.5


def area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def iou(a, b) -> float:
    i = inter(a, b)
    return i / max(area(a) + area(b) - i, 1e-12)


def held(p, g) -> float:
    """라벨 g 넓이 가운데 예측 p 안에 든 몫."""
    return inter(p, g) / max(area(g), 1e-12)


def group_box(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def xyxy(cx, cy, w, h):
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def one_to_one(gts: list[tuple], preds: list[tuple]) -> set[int]:
    """IoU 0.5 이상인 짝을 IoU 큰 것부터 한 예측에 한 라벨씩 — 짝지어진 라벨 번호들."""
    pairs = sorted(((iou(p, g), pi, gi) for pi, p in enumerate(preds) for gi, g in enumerate(gts)), reverse=True)
    used_p, used_g = set(), set()
    for v, pi, gi in pairs:
        if v < MATCH_IOU:
            break
        if pi in used_p or gi in used_g:
            continue
        used_p.add(pi)
        used_g.add(gi)
    return used_g


def analyze(gts: list[tuple], preds: list[tuple]) -> dict:
    """한 장. gts·preds 는 차량만의 정규화 xyxy. 묶음 예측(번호, 품은 라벨 번호들, 무리 IoU, 한 대 IoU 최대)·삼켜진 라벨·찾은 라벨
    (묶음 예측을 뺀 예측과 한 예측에 한 라벨씩 — 머리말)·다른 라벨과 닿은 라벨."""
    merged = []
    for pi, p in enumerate(preds):
        inside = [gi for gi, g in enumerate(gts) if held(p, g) >= HOLD]
        if len(inside) < 2:
            continue
        g_iou = iou(p, group_box([gts[gi] for gi in inside]))
        best = max(iou(p, gts[gi]) for gi in inside)
        if g_iou > best:
            merged.append((pi, inside, g_iou, best))
    in_merge = {pi for pi, _, _, _ in merged}
    found = one_to_one(gts, [p for pi, p in enumerate(preds) if pi not in in_merge])
    absorbed = {gi for _, inside, _, _ in merged for gi in inside if gi not in found}
    touching = {gi for gi, g in enumerate(gts) if any(inter(g, h) > 0 for hj, h in enumerate(gts) if hj != gi)}
    return {"merged": merged, "absorbed": absorbed, "found": found, "touching": touching}


def measure(images, gt, masks, recs, classes, conf: float) -> tuple[dict, list[dict]]:
    veh = vehicle_ids(classes)
    rects = applied_rects(images, masks)
    by_id = {im["id"]: im for im in images}
    tot: dict[tuple[str, str], Counter] = defaultdict(Counter)
    listing = []
    for rec in recs:
        im = by_id.get(rec["id"])
        if im is None:
            continue
        rows = unmasked_labels(gt[im["id"]], rects[im["id"]]) if im["id"] in rects else gt[im["id"]]
        preds = unmasked_preds(rec["preds"], rects[im["id"]]) if im["id"] in rects else rec["preds"]
        gts = [xyxy(*r[1:]) for r in rows if r[0] in veh]
        pv = [(p, tuple(p[2:6])) for p in preds if p[0] in veh and p[1] >= conf]
        res = analyze(gts, [b for _, b in pv])
        src = "aihub" if (im.get("camera") or "").startswith("ah-") else "direct"
        c = tot[(im["split"] or "none", src)]
        c["images"] += 1
        c["gt_vehicles"] += len(gts)
        c["pred_vehicles"] += len(pv)
        c["found50"] += len(res["found"])
        c["merged_preds"] += len(res["merged"])
        c["absorbed"] += len(res["absorbed"])
        c["images_with_merge"] += bool(res["merged"])
        c["touching"] += len(res["touching"])
        c["touching_found50"] += len(res["touching"] & res["found"])
        c["touching_absorbed"] += len(res["touching"] & res["absorbed"])
        for pi, inside, g_iou, best in res["merged"]:
            p = pv[pi][0]
            listing.append({"image_id": im["id"], "split": im["split"] or "none", "source": src, "cls": classes[p[0]],
                            "conf": p[1], "held": len(inside), "group_iou": round(g_iou, 3), "best_single_iou": round(best, 3),
                            "absorbed": sum(gi in res["absorbed"] for gi in inside),
                            "box": [round(v, 5) for v in pv[pi][1]], "held_boxes": [[round(v, 5) for v in gts[gi]] for gi in inside]})
    return tot, listing


KEYS = ("images", "gt_vehicles", "pred_vehicles", "found50", "merged_preds", "absorbed", "images_with_merge",
        "touching", "touching_found50", "touching_absorbed")


def rates(c: Counter) -> dict:
    out = {k: c[k] for k in KEYS}           # Counter 끼리 더하면 0 인 칸이 빠진다 — 칸을 다시 채운다
    out["merged_per_100_preds"] = round(100 * c["merged_preds"] / c["pred_vehicles"], 2) if c["pred_vehicles"] else None
    out["absorbed_per_100_gt"] = round(100 * c["absorbed"] / c["gt_vehicles"], 2) if c["gt_vehicles"] else None
    out["recall50"] = round(c["found50"] / c["gt_vehicles"], 3) if c["gt_vehicles"] else None
    out["touching_recall50"] = round(c["touching_found50"] / c["touching"], 3) if c["touching"] else None
    out["touching_absorbed_pct"] = round(100 * c["touching_absorbed"] / c["touching"], 1) if c["touching"] else None
    return out


def make_sheet(listing: list[dict], images: dict[int, dict], out: Path, n: int, height: int = 220) -> list[tuple[int, dict]]:
    """묶음 예측(빨강)과 그것이 품은 라벨(초록)을 한 줄에 하나 — 사람이 정의가 맞는지 보게. EXIF 회전을 적용한 화면 기준.
    그린 줄의 (번호, 항목)을 돌려준다(시트의 번호와 목록 CSV 를 맞추려고)."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    from track_eval import write_jpg

    rows, drawn = [], []
    for it in listing:
        if len(rows) >= n:
            break
        k = len(rows) + 1
        with Image.open(images[it["image_id"]]["path"]) as raw:
            img = cv2.cvtColor(np.asarray(ImageOps.exif_transpose(raw).convert("RGB")), cv2.COLOR_RGB2BGR)
        h, w = img.shape[:2]
        px = lambda b: (int(b[0] * w), int(b[1] * h), int(b[2] * w), int(b[3] * h))  # noqa: E731
        for g in it["held_boxes"]:
            x1, y1, x2, y2 = px(g)
            cv2.rectangle(img, (x1, y1), (x2, y2), (0, 200, 0), 1)
        x1, y1, x2, y2 = px(it["box"])
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 0, 255), 2)
        pad = max(x2 - x1, y2 - y1) // 2
        crop = img[max(0, y1 - pad):min(h, y2 + pad), max(0, x1 - pad):min(w, x2 + pad)]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, (max(1, int(crop.shape[1] * height / crop.shape[0])), height))
        cv2.putText(crop, str(k), (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        rows.append(crop)
        drawn.append((k, it))
    if not rows:
        return []
    width = max(r.shape[1] for r in rows)
    rows = [np.hstack([r, np.zeros((height, width - r.shape[1], 3), np.uint8)]) for r in rows]
    write_jpg(out, np.vstack([np.vstack([r, np.full((4, width, 3), 64, np.uint8)]) for r in rows]))
    return drawn


def main() -> None:
    ap = argparse.ArgumentParser(description="운영 검출기가 차 여러 대를 한 박스로 묶는 빈도(DB 읽기 전용)")
    ap.add_argument("--weights", default=None, help="가중치(기본: 운영 가중치)")
    ap.add_argument("--imgsz", type=int, nargs="+", default=[1280])
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--reuse", action="store_true", help="저장한 preds.jsonl 로 셈만 다시")
    ap.add_argument("--sheet", type=int, default=40, help="val·test 의 묶음 예측을 이만큼 시트로(0 = 안 만듦)")
    args = ap.parse_args()

    cfg = Config.load(None)
    weights = str(resolve(args.weights)) if args.weights else cfg.active_weights()
    try:
        classes, images, gt, masks = load_db(cfg.db)
        con = open_readonly(cfg.db)
        cams = dict(con.execute("SELECT id, camera FROM images WHERE status='approved'").fetchall())
        con.close()
    except RefusedDB as exc:
        raise SystemExit(f"[중단] {exc}") from exc
    for im in images:
        im["camera"] = cams.get(im["id"])
    by_id = {im["id"]: im for im in images}

    for sz in args.imgsz:
        out = resolve(f"data/visible/merge_rate/{date.today():%Y%m%d}_{Path(weights).stem}_{sz}")
        out.mkdir(parents=True, exist_ok=True)
        if not args.reuse:
            predict_all(cfg, weights, images, classes, argparse.Namespace(imgsz=sz, batch=args.batch), out)
        recs = [json.loads(line) for line in (out / "preds.jsonl").read_text(encoding="utf-8").splitlines()]
        tot, listing = measure(images, gt, masks, recs, classes, args.conf)
        groups: dict[str, Counter] = defaultdict(Counter)
        for (split, src), c in tot.items():
            groups[f"{split}/{src}"] += c
            groups[f"{split}/all"] += c
        held_out = Counter()
        for split in ("val", "test"):
            held_out += groups.get(f"{split}/all", Counter())
        groups["val+test/all"] = held_out
        summary = {"weights": weights, "imgsz": sz, "conf": args.conf, "hold": HOLD, "match_iou": MATCH_IOU,
                   "groups": {k: rates(v) for k, v in sorted(groups.items())},
                   "held_count": dict(Counter(it["held"] for it in listing if it["split"] in ("val", "test"))),
                   "merged_cls": dict(Counter(it["cls"] for it in listing if it["split"] in ("val", "test")))}
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        with (out / "merged.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["image_id", "split", "source", "cls", "conf", "held", "absorbed", "group_iou", "best_single_iou"])
            for it in listing:
                w.writerow([it[k] for k in ("image_id", "split", "source", "cls", "conf", "held", "absorbed", "group_iou",
                                            "best_single_iou")])
        print(f"\n[merge_rate] imgsz {sz} · conf ≥ {args.conf} — {out}")
        print(f"{'묶음':<16} {'장':>4} {'라벨 차':>6} {'예측 차':>6} {'IoU.5 찾음':>9} {'묶음 예측':>8} {'/100예측':>8} "
              f"{'삼켜짐':>6} {'/100라벨':>8} {'묶음 있는 장':>10}")
        for k, v in summary["groups"].items():
            print(f"{k:<16} {v['images']:>4} {v['gt_vehicles']:>6} {v['pred_vehicles']:>6} {v['recall50']!s:>9} "
                  f"{v['merged_preds']:>8} {v['merged_per_100_preds']!s:>8} {v['absorbed']:>6} {v['absorbed_per_100_gt']!s:>8} "
                  f"{v['images_with_merge']:>10}")
        v = summary["groups"]["val+test/all"]
        print(f"val+test 다른 차와 닿은 라벨 {v['touching']} — 찾음 {v['touching_found50']} ({v['touching_recall50']}) · "
              f"삼켜짐 {v['touching_absorbed']} ({v['touching_absorbed_pct']}%)")
        if args.sheet:
            pick = sorted((it for it in listing if it["split"] in ("val", "test")), key=lambda it: (it["split"], it["image_id"]))
            drawn = make_sheet(pick, by_id, out / "merged_sheet.jpg", args.sheet)
            with (out / "merged_sheet.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["row", "image_id", "split", "source", "cls", "conf", "held", "absorbed", "group_iou", "best_single_iou"])
                for k, it in drawn:
                    w.writerow([k] + [it[c] for c in ("image_id", "split", "source", "cls", "conf", "held", "absorbed",
                                                       "group_iou", "best_single_iou")])
            print(f"시트 {len(drawn)}줄: {out / 'merged_sheet.jpg'} (빨강 묶음 예측 · 초록 그것이 품은 라벨)")


if __name__ == "__main__":
    main()
