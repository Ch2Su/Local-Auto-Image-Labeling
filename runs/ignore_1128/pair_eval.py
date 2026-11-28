"""Stage 1 — P(칠하기)와 I(칠하지 않고 손실에서 뺌)를 fold 마다 같은 test 박스로 짝지어 견준다 (2026-11-28, docs/ignore-loss.md '3').

fold f 의 test 꼴 세트(`C:\\datasets\\ignore_1128\\f<N>\\dataset` 의 `images/test` — 칠하지 않음, 반 넘게 덮인 라벨은 뺌, `ignore/test`
그림)에서 두 가중치를 1280 · conf 0.25 · NMS IoU 0.6 으로 돌리고, **채점에서 뺄 자리에 반 넘게 든 예측은 버린 뒤**(`wsl/eval_test.py` 의
`drop_ignored` — 평소 test 와 같다) 정답과 IoU 0.45 이상 1:1 로 짝짓는다(`tools/eval_refiner.match_one_to_one`, 클래스 무관 — 짝이
있으면 '찾음', 클래스까지 같으면 '맞음'). 짝 없는 예측은 헛 박스(영역 밖에서만 센다 — 영역 안의 예측은 이미 버렸다).

정답 박스는 셋으로 나눠 본다: `partial`(영역이 박스의 0 초과 0.5 미만을 덮음 — 칠하기가 일부를 지우던 박스), `near`(덮이진 않았지만 박스를
두 배로 키우면 영역에 닿음), `clear`(그 밖). 박스마다 P·I 의 찾음을 짝지어 정확 McNemar, 미리 정한 기준(설계 3절)을 판정한다:
  1. 다섯 fold 합친 놓침이 줄고 McNemar(찾음) p < 0.05   2. 영역 밖 헛 박스가 10% 넘게 늘지 않음   3. mAP50-95 가 0.01 넘게 안 내려감
3 은 `wsl/eval_test.py` 가 쓴 기록(--map-jsonl)의 fold 평균으로 본다.

  .venv\\Scripts\\python.exe runs\\ignore_1128\\pair_eval.py --device 0 [--map-jsonl runs\\ignore_1128\\eval.jsonl]
"""
import argparse
import collections
import csv
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tools"))
import autolabel  # noqa: E402,F401  (YOLO_AUTOINSTALL=false 기본값)
from eval_refiner import match_one_to_one, mcnemar  # noqa: E402

SETS = Path(r"C:\datasets\ignore_1128")
ARMS = {"P": "P_last.pt", "I": "I_last.pt"}
MATCH_IOU = 0.45


def load_eval_test():
    spec = importlib.util.spec_from_file_location("eval_test", REPO / "wsl" / "eval_test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_labels(path: Path, w: int, h: int) -> list[tuple[int, tuple[float, float, float, float]]]:
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            t = line.split()
            if len(t) == 5:
                c, cx, cy, bw, bh = int(t[0]), *(float(v) for v in t[1:])
                out.append((c, ((cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h)))
    return out


def category(et, bitmap, box, shape) -> str:
    if bitmap is None:
        return "clear"
    c = et.covered_px(bitmap, box, shape)
    if c >= 0.5:
        return "masked"                          # 라벨에서 이미 빠졌어야 한다(세지 않는다)
    if c > 0:
        return "partial"
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    big = (x1 - bw / 2, y1 - bh / 2, x2 + bw / 2, y2 + bh / 2)
    return "near" if et.covered_px(bitmap, big, shape) > 0 else "clear"


def run_fold(et, model_cache, fold: str, device: str, conf: float, iou: float) -> tuple[list[dict], dict]:
    from ultralytics import YOLO

    root = SETS / f"f{fold}" / "dataset"
    imgs = sorted((root / "images" / "test").iterdir())
    gts, fps = [], collections.Counter()
    preds_by_arm = {}
    for arm, wname in ARMS.items():
        key = (fold, arm)
        if key not in model_cache:
            model_cache[key] = YOLO(str(SETS / f"f{fold}" / wname))
        preds_by_arm[arm] = model_cache[key]
    for im in imgs:
        bitmap = et.load_ignore(str(im))
        per_arm = {}
        for arm, model in preds_by_arm.items():
            r = model.predict(source=str(im), imgsz=1280, conf=conf, iou=iou, max_det=300, device=device, verbose=False)[0]
            h, w = r.orig_shape
            boxes, cls = r.boxes.xyxy.tolist(), [int(c) for c in r.boxes.cls.tolist()]
            if bitmap is not None and boxes:
                keep = et.drop_ignored(boxes, bitmap, (h, w))
                boxes = [b for b, k in zip(boxes, keep) if k]
                cls = [c for c, k in zip(cls, keep) if k]
            per_arm[arm] = (boxes, cls, (h, w))
        h, w = per_arm["P"][2]
        labels = read_labels(root / "labels" / "test" / f"{im.stem}.txt", w, h)
        cats = [category(et, bitmap, b, (h, w)) for _, b in labels]
        rec = [{"fold": fold, "image": im.name, "gt": i, "cls": labels[i][0], "cat": cats[i]} for i in range(len(labels))]
        for arm, (boxes, cls, _) in per_arm.items():
            m = match_one_to_one([b for _, b in labels], boxes, MATCH_IOU)
            for gi, r_ in enumerate(rec):
                pi = m.get(gi, (None, 0.0))[0]
                r_[f"found_{arm}"] = int(pi is not None)
                r_[f"right_{arm}"] = int(pi is not None and cls[pi] == labels[gi][0])
            fps[arm] += len(boxes) - len(m)
        gts += [r_ for r_ in rec if r_["cat"] != "masked"]
    return gts, dict(fps)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--device", default="0")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--iou", type=float, default=0.6)
    ap.add_argument("--folds", default="0,1,2,3,4")
    ap.add_argument("--map-jsonl", default=None, help="wsl/eval_test.py 의 기록 — 기준 3(mAP50-95)")
    ap.add_argument("--out", default=str(REPO / "runs" / "ignore_1128" / "pair_summary.json"))
    args = ap.parse_args()
    et = load_eval_test()
    cache = {}
    all_gt, fps_by_fold = [], {}
    for f in args.folds.split(","):
        g, fp = run_fold(et, cache, f, args.device, args.conf, args.iou)
        all_gt += g
        fps_by_fold[f] = fp
        print(f"fold {f}: 정답 {len(g)} · 찾음 P {sum(r['found_P'] for r in g)} / I {sum(r['found_I'] for r in g)} · "
              f"헛 박스 P {fp['P']} / I {fp['I']}", flush=True)
    summary = {"n_gt": len(all_gt), "fps": fps_by_fold, "by_cat": {}}
    for cat in ("all", "partial", "near", "clear"):
        rs = all_gt if cat == "all" else [r for r in all_gt if r["cat"] == cat]
        if not rs:
            continue
        summary["by_cat"][cat] = {
            "n": len(rs), "found_P": sum(r["found_P"] for r in rs), "found_I": sum(r["found_I"] for r in rs),
            "right_P": sum(r["right_P"] for r in rs), "right_I": sum(r["right_I"] for r in rs),
            "mcnemar_found_I_vs_P": mcnemar([bool(r["found_I"]) for r in rs], [bool(r["found_P"]) for r in rs]),
            "mcnemar_right_I_vs_P": mcnemar([bool(r["right_I"]) for r in rs], [bool(r["right_P"]) for r in rs])}
    fp_p = sum(v["P"] for v in fps_by_fold.values())
    fp_i = sum(v["I"] for v in fps_by_fold.values())
    a = summary["by_cat"]["all"]
    miss_p, miss_i = a["n"] - a["found_P"], a["n"] - a["found_I"]
    mc = a["mcnemar_found_I_vs_P"]
    crit = {"1_miss": bool(miss_i < miss_p and mc["p"] < 0.05 and mc["a_only"] > mc["b_only"]),
            "2_fp": bool(fp_i <= fp_p * 1.10)}
    if args.map_jsonl:
        rows = [json.loads(line) for line in Path(args.map_jsonl).read_text(encoding="utf-8").splitlines() if line.strip()]
        m = collections.defaultdict(list)
        for r in rows:
            arm = "P" if r["weights"].startswith("P_") else "I"
            m[arm].append(r["map"])
        if m["P"] and m["I"]:
            mp, mi = sum(m["P"]) / len(m["P"]), sum(m["I"]) / len(m["I"])
            summary["map_mean"] = {"P": round(mp, 4), "I": round(mi, 4), "folds": len(m["P"])}
            crit["3_map"] = bool(mi >= mp - 0.01)
    summary.update({"miss_P": miss_p, "miss_I": miss_i, "fp_P": fp_p, "fp_I": fp_i, "criteria": crit})
    csv_path = SETS / "pair_summary.csv"           # 박스마다(그림 이름이 들어 있다) — 저장소 밖에 둔다
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(all_gt[0].keys()))
        wr.writeheader()
        wr.writerows(all_gt)
    Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    for cat, v in summary["by_cat"].items():
        mcf, mcr = v["mcnemar_found_I_vs_P"], v["mcnemar_right_I_vs_P"]
        print(f"{cat:8s} n={v['n']:5d} 찾음 P {v['found_P']} / I {v['found_I']} (I 만 {mcf['a_only']} · P 만 {mcf['b_only']}, p={mcf['p']}) · "
              f"맞음 P {v['right_P']} / I {v['right_I']} (p={mcr['p']})")
    print(f"놓침 P {miss_p} / I {miss_i} · 영역 밖 헛 박스 P {fp_p} / I {fp_i}" +
          (f" · mAP50-95 평균 P {summary['map_mean']['P']} / I {summary['map_mean']['I']}" if "map_mean" in summary else ""))
    print("기준:", crit)
    print(f"썼습니다: {args.out} · 박스마다 {csv_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
