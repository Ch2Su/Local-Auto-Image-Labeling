"""추적 실행 하나에서 responder 트랙을 무작위로 골라 한 줄에 하나씩 보여 주는 시트 (2026-12-12).

`video_merge.py` 로 보니 운영 가중치(12-07b)는 ROAD PLUS 의 사고 현장이 아닌 카메라(`rp_other`)에서 차량 박스의 26% 를 responder 로
냈다(사고 현장 `hw-04` 는 4%, ITS 는 1% 안팎) — 그 박스가 진짜 출동 차량인지 사람이 보게 한다. 트랙마다 가운데 프레임 하나, 빨강 =
그 responder 박스, 노랑 = 같은 프레임의 견줄 실행(`--other`, 기본 옛 8클래스 `dd`)이 IoU 가 가장 큰 박스(클래스는 CSV 에만). 결과는
git 밖 `<track 결과>/responder_<태그>_<묶음>/`. **ITS·ROAD PLUS 그림이라 Claude 는 시트를 열지 않는다.**

    .venv\\Scripts\\python.exe runs/merge_1212/responder_sheet.py data/visible/its/clips/20261124 <ROAD PLUS 폴더> --tag y1207b_dd --group rp_other
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from autolabel.config import resolve  # noqa: E402
from merge_rate import iou  # noqa: E402
from track_compare import crop_region, load_run  # noqa: E402
from track_eval import DEFAULT_OUT, find_videos, group_tracks, read_tracks, short_side, write_jpg  # noqa: E402


def main() -> None:
    import cv2
    import numpy as np

    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--other", default="dd")
    ap.add_argument("--group", required=True)
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--min-conf", type=float, default=0.25)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()
    root = resolve(args.out)
    cfg, runs = load_run(root, args.tag)
    _, others = load_run(root, args.other)
    paths = {p.name: p for p in find_videos(args.videos)}
    pool = []
    for v, r in sorted(runs.items()):
        if r["group"] != args.group:
            continue
        for tid, t in group_tracks(read_tracks(root / args.tag / f"{Path(v).stem}.csv")).items():
            t = [d for d in t if d.cls == "responder" and d.conf >= args.min_conf]
            if t:
                pool.append((v, tid, t[len(t) // 2]))
    random.Random(args.seed).shuffle(pool)
    out_dir = root / f"responder_{args.tag}_{args.group}"
    out_dir.mkdir(exist_ok=True)
    height, rows, listing = 200, [], []
    for v, tid, d in pool[:args.n]:
        r = runs[v]
        old = []
        if v in others:
            old = [o for o in read_tracks(root / args.other / f"{Path(v).stem}.csv") if o.f == d.f]
        best = max(old, key=lambda o: iou((d.x1, d.y1, d.x2, d.y2), (o.x1, o.y1, o.x2, o.y2)), default=None)
        cap = cv2.VideoCapture(str(paths[v]))
        cap.set(cv2.CAP_PROP_POS_FRAMES, d.f * r["stride"])
        ok, img = cap.read()
        cap.release()
        if not ok:
            continue
        hh, ww = img.shape[:2]
        if best is not None:
            cv2.rectangle(img, (int(best.x1), int(best.y1)), (int(best.x2), int(best.y2)), (0, 220, 255), 1)
        cv2.rectangle(img, (int(d.x1), int(d.y1)), (int(d.x2), int(d.y2)), (0, 0, 255), 2)
        x1, y1, x2, y2 = crop_region([d], ww, hh)
        crop = img[y1:y2, x1:x2]
        if crop.size == 0:
            continue
        crop = cv2.resize(crop, (max(1, int(crop.shape[1] * height / crop.shape[0])), height))
        k = len(rows) + 1
        cv2.putText(crop, str(k), (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        rows.append(crop)
        listing.append([k, v, tid, d.f, round(d.conf, 3), round(short_side(d, r["width"], r["height"], cfg["imgsz"]), 1),
                        best.cls if best is not None else "",
                        round(iou((d.x1, d.y1, d.x2, d.y2), (best.x1, best.y1, best.x2, best.y2)), 3) if best is not None else ""])
    if not rows:
        raise SystemExit("[중단] 그릴 responder 가 없다")
    width = max(x.shape[1] for x in rows)
    rows = [np.hstack([x, np.zeros((height, width - x.shape[1], 3), np.uint8)]) for x in rows]
    write_jpg(out_dir / "sheet.jpg", np.vstack([np.vstack([x, np.full((4, width, 3), 64, np.uint8)]) for x in rows]))
    with (out_dir / "sheet.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row", "video", "tid", "f", "conf", "side", "other_cls", "other_iou"])
        w.writerows(listing)
    print(f"후보 트랙 {len(pool)}개 중 {len(rows)}줄: {out_dir / 'sheet.jpg'}")


if __name__ == "__main__":
    main()
