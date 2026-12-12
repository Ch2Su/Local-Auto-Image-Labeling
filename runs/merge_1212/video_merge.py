"""추적 영상에서 두 실행(`tools/track_eval.py` 결과 폴더)을 같은 프레임끼리 맞대어, 한쪽이 여러 대를 한 박스로 묶은 곳을 센다
(2026-12-12, 사용자 'Re-run at 1280').

영상에는 정답이 없어서 `merge_rate.py` 처럼 라벨로 잴 수 없다. 대신 같은 프레임의 다른 실행을 기준으로 삼는다 — 실행 X 의 차량 박스가
실행 Y 의 차량 박스를 둘 이상 70% 이상 품고, 품은 박스를 다 담는 상자와의 IoU 가 그 하나하나와의 IoU 보다 크면 'X 가 묶고 Y 는
나눈 곳' 이다(`merge_rate.analyze` 와 같은 정의, 라벨 자리에 Y 의 박스). **두 방향을 다 센다** — X 가 묶은 곳이 Y 가 묶은 곳보다
훨씬 많아야 X 가 더 묶는다고 말할 수 있다(어느 쪽이 맞는지는 모른다). 트랙 박스는 칼만 필터를 거친 좌표이고, 둘 다 신뢰도
`--conf`(0.25) 이상만 쓴다. 두 실행은 같은 처리 간격·같은 프레임 수여야 한다. 결과는 표로만 찍는다(그림을 열지 않는다).

    .venv\\Scripts\\python.exe runs/merge_1212/video_merge.py y1207b_dd y1207b_dd_1280
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from autolabel.config import resolve  # noqa: E402
from autolabel.tiling import VEHICLES  # noqa: E402
from merge_rate import analyze  # noqa: E402
from track_compare import load_run  # noqa: E402
from track_eval import DEFAULT_OUT, read_tracks  # noqa: E402


def frames_of(path: Path, conf: float) -> dict[int, list[tuple]]:
    out: dict[int, list[tuple]] = defaultdict(list)
    for d in read_tracks(path):
        if d.cls.lower() in VEHICLES and d.conf >= conf:
            out[d.f].append((d.x1, d.y1, d.x2, d.y2))
    return out


def merges(xs: dict[int, list[tuple]], ys: dict[int, list[tuple]]) -> tuple[int, int]:
    """(X 가 묶고 Y 는 나눈 X 박스 수, 그 묶음에 든 Y 박스 수)."""
    n = held = 0
    for f, xb in xs.items():
        yb = ys.get(f, [])
        if len(yb) < 2:
            continue
        res = analyze(yb, xb)
        n += len(res["merged"])
        held += sum(len(inside) for _, inside, _, _ in res["merged"])
    return n, held


def main() -> None:
    ap = argparse.ArgumentParser(description="두 추적 실행에서 한쪽만 여러 대를 한 박스로 묶은 곳을 센다(읽기만)")
    ap.add_argument("x")
    ap.add_argument("y")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--conf", type=float, default=0.25)
    args = ap.parse_args()
    root = resolve(args.out)
    _, xr = load_run(root, args.x)
    _, yr = load_run(root, args.y)
    tot: dict[str, Counter] = defaultdict(Counter)
    only = sorted(set(xr) ^ set(yr))
    if only:        # 12-10 부터 기본 디코더가 못 푸는 ITS 클립 하나를 track_eval 이 건너뛴다 — 그 전 실행에는 있다
        print(f"[알림] 한쪽 실행에만 있는 영상 {len(only)}개는 뺀다: {', '.join(only)}")
    for v, r in sorted(xr.items()):
        o = yr.get(v)
        if o is None:
            continue
        if o["stride"] != r["stride"] or o["frames"] != r["frames"]:
            raise SystemExit(f"[중단] {v}: 두 실행의 처리 간격·프레임 수가 다르다")
        stem = Path(v).stem
        xs, ys = frames_of(root / args.x / f"{stem}.csv", args.conf), frames_of(root / args.y / f"{stem}.csv", args.conf)
        mx, hx = merges(xs, ys)
        my, hy = merges(ys, xs)
        for g in (r["group"], "all"):
            c = tot[g]
            c["videos"] += 1
            c["minutes"] += r["seconds"] / 60
            c["x_boxes"] += sum(map(len, xs.values()))
            c["y_boxes"] += sum(map(len, ys.values()))
            c["x_merged"] += mx
            c["x_merged_held"] += hx
            c["y_merged"] += my
            c["y_merged_held"] += hy
    print(f"[video_merge] X = {args.x} · Y = {args.y} · 차량 박스 conf ≥ {args.conf}")
    print(f"{'묶음':<11} {'영상':>4} {'분':>5} {'X 박스':>8} {'Y 박스':>8} {'X만 묶음':>8} {'/1000':>6} {'Y만 묶음':>8} {'/1000':>6}")
    out = {}
    for g, c in sorted(tot.items(), key=lambda kv: (kv[0] == "all", kv[0])):
        px = 1000 * c["x_merged"] / c["x_boxes"] if c["x_boxes"] else 0
        py = 1000 * c["y_merged"] / c["y_boxes"] if c["y_boxes"] else 0
        print(f"{g:<11} {c['videos']:>4} {c['minutes']:>5.1f} {c['x_boxes']:>8} {c['y_boxes']:>8} {c['x_merged']:>8} {px:>6.2f} "
              f"{c['y_merged']:>8} {py:>6.2f}")
        out[g] = {**c, "minutes": round(c["minutes"], 2), "x_per_1000": round(px, 2), "y_per_1000": round(py, 2)}
    (root / f"merge_{args.x}_vs_{args.y}.json").write_text(json.dumps({"x": args.x, "y": args.y, "conf": args.conf, "groups": out},
                                                                       ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
