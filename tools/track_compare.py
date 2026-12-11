"""두 추적 실행(`tools/track_eval.py` 의 결과 폴더)을 같은 프레임에서 견줘, 한쪽만 이은 곳(ID 바뀜 후보)을 센다.

docs/tracking.md '정할 것' 2 — bytetrack 의 짝짓기를 풀면(`fuse_score=false`·`match_thresh=0.9`) 끊김이 절반이 되는데, 그 대가로
이웃 차끼리 ID 가 바뀌는지는 정답 없는 끊김 수치로 안 보인다. 그래서 기준 실행(`--base`)과 푼 실행(`--other`)을 맞대어, 푼 쪽이
**새로 이은 곳**을 모으고 사람이 대조 시트로 맞고 틀림을 본다. **읽기만 한다** — 결과는 git 밖 `<out>/compare_<기준>_vs_<견줄 것>/`.
ITS·ROAD PLUS 그림이라 **Claude 는 시트를 열지 않는다**(경로만 알린다 — track_eval 머리말).

- **같은 검출 맞추기:** 두 실행은 같은 가중치·같은 프레임이라 검출이 같다. 트랙 박스는 칼만 필터를 거친 좌표라 조금 다르니, 프레임마다
  IoU(`--iou` 0.5 이상, 큰 것부터 1:1)로 짝짓는다(`match_frames`).
- **이은 곳(`find_joins`):** 견줄 쪽 트랙을 따라가며, 짝지은 기준 트랙 번호가 바뀌는 자리(앞 검출 a → 뒤 검출 b, 사이에 기준이
  못 잡은 검출이 끼어도 된다)가 하나다. 기준 쪽에서는 두 트랙(A → B)이었던 것을 견줄 쪽이 한 트랙으로 이었다.
  - **`cross`**: 기준의 A 와 B 가 **같은 프레임에 함께 나온 적이 있다**(`together` — 그 프레임 수). 한 프레임의 두 트랙은 서로 다른
    검출이니, 기준이 보기에 서로 다른 두 물체를 견줄 쪽이 한 트랙으로 건너뛰었다. ID 바뀜이 의심되는 쪽이다.
  - **`repair`**: A 와 B 가 함께 나온 적이 없다 — 기준의 끊김을 이은 것이다(대개 맞지만 다른 차를 이었을 수도 있다). 'A 가 b 뒤에도
    보인다'(`a_after`)·'B 가 a 앞에도 있었다'(`b_before`)는 참고로만 적는다 — 기준이 A 를 잃었다 다시 찾은 것도 그렇게 보여서다.
  - 기준 쪽 자체가 틀렸을 수도 있다 — 그래서 '후보' 이고, 맞고 틀림은 시트로 사람이 본다.
- **기준과 견줄 쪽을 바꿔서도 돌릴 것.** 12-02 실측으로 cross 는 거의 서로 같은 수였다(기본 → `fuse_score=false` 1,540 · 거꾸로 1,378)
  — cross 는 '둘이 다르게 이었다' 일 뿐 어느 쪽이 틀렸는지는 모른다. 양쪽 시트를 사람이 보고 틀린 몫을 견준다.
- **시트(`--sheet-cross`·`--sheet-repair`):** `lasting`(넘어가기 전·뒤 구간이 둘 다 `--min-run` 초 이상)이고 두 박스 중 작은 쪽의
  짧은 변(입력 크기 기준, `join_side`)이 `--sheet-min-side` 이상인 것만, 두 종류를 정한 수만큼 뽑아(씨앗 고정) **섞어** 한 줄씩 —
  a 의 프레임(빨강 = 견줄 쪽 트랙, 노랑 = 그때 이미 있던 기준 B), b 의 프레임(초록 = 같은 트랙, 노랑 = 그때도 있던 기준 A). 모든 칸은
  같은 영역이다. **빨강과 초록이 다른 차면 잘못 이은 것**이다. 줄의 종류·번호는 옆의 CSV 에만 적는다(보는 사람이 종류를 보고 판단하지 않게).
  - **크기로 거르는 까닭(12-11):** 거르지 않고 뽑은 12-02 시트는 50줄 중 32줄이 짧은 변 16px 미만이라 사람이 같은 차인지부터 가르지
    못했다(사용자 '객체 박스 자체가 애매'). 그 시트(`swaps_sheet.jpg`)는 `--sheet-min-side 0 --context 0` 이고, 거른 시트는 이름에
    `_min<px>` 가 붙어 옛 시트를 덮지 않는다. 큰 박스만 남기면 ROAD PLUS(1080 폭) 쪽 줄이 대부분이 된다 — 틀린 몫은 큰 물체의 것이다.
  - **앞뒤 칸(`--context` 초, 0 이면 없음):** a 의 앞(빨강 트랙의 그 초 전 박스)과 b 의 뒤(초록 트랙의 그 초 뒤 박스)를 한 칸씩 더해
    `[a 앞 | a ‖ b | b 뒤]` 로 그린다 — 두 프레임만으로는 비슷한 차 둘을 못 가르니 움직임의 방향을 보게.

예:
    python tools/track_compare.py data/visible/its/clips/20261124 <ROAD PLUS 폴더> --base dd --other dd_nofuse --other dd_m09
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트
sys.path.insert(0, str(Path(__file__).resolve().parent))

from autolabel.config import resolve  # noqa: E402
from track_eval import (DEFAULT_OUT, Det, find_videos, fmt, group_tracks, iou, read_tracks, short_side, size_bin,  # noqa: E402
                        size_bins, tag_problem, write_jpg)


def match_frames(base: list[Det], other: list[Det], thr: float = 0.5) -> dict[tuple[int, int], int]:
    """(프레임, 견줄 쪽 트랙) → 같은 검출로 보이는 기준 트랙 번호. 프레임마다 IoU 큰 짝부터 1:1, `thr` 미만은 짝 없음."""
    by_f: dict[int, list[Det]] = defaultdict(list)
    for d in base:
        by_f[d.f].append(d)
    out: dict[tuple[int, int], int] = {}
    other_by_f: dict[int, list[Det]] = defaultdict(list)
    for d in other:
        other_by_f[d.f].append(d)
    for f, ods in other_by_f.items():
        bds = by_f.get(f, [])
        pairs = sorted(((iou(o, b), i, j) for i, o in enumerate(ods) for j, b in enumerate(bds)), reverse=True)
        used_o, used_b = set(), set()
        for v, i, j in pairs:
            if v < thr:
                break
            if i in used_o or j in used_b:
                continue
            used_o.add(i)
            used_b.add(j)
            out[(f, ods[i].tid)] = bds[j].tid
    return out


def find_joins(base: list[Det], other: list[Det], mapping: dict[tuple[int, int], int], dt: float,
               min_run_s: float = 0.5) -> list[dict]:
    """견줄 쪽 트랙이 기준 트랙 A 에서 B 로 넘어간 자리들(모듈 머리말 '이은 곳'). 프레임 순서로.

    견줄 쪽 트랙을 '같은 기준 트랙에 짝지어진 연속 구간' 으로 나누고 구간 사이마다 하나다. `a_run_s`·`b_run_s` 는 넘어가기 전·뒤 구간의
    길이(초)이고, 둘 다 `min_run_s` 이상이면 `lasting` — A→B→A 처럼 한두 프레임만 다른 트랙에 붙었다 돌아오는 깜박임(12-02 실측으로
    cross 의 1/3)을 가른다."""
    frames: dict[int, set[int]] = {tid: {d.f for d in t} for tid, t in group_tracks(base).items()}
    joins = []
    for tid, t in sorted(group_tracks(other).items()):
        segs: list[tuple[list[Det], int]] = []
        for d in t:
            bt = mapping.get((d.f, d.tid))
            if bt is None:
                continue
            if segs and segs[-1][1] == bt:
                segs[-1][0].append(d)
            else:
                segs.append(([d], bt))
        for (da, ta), (db, tb) in zip(segs, segs[1:]):
            a, b = da[-1], db[0]
            both = len(frames[ta] & frames[tb])
            a_run, b_run = round((a.f - da[0].f + 1) * dt, 3), round((db[-1].f - b.f + 1) * dt, 3)
            joins.append({"other_tid": tid, "a": a, "b": b, "A": ta, "B": tb,
                          "kind": "cross" if both else "repair", "together": both,
                          "a_after": max(frames[ta]) >= b.f, "b_before": min(frames[tb]) <= a.f,
                          "gap_s": round((b.f - a.f) * dt, 3), "a_run_s": a_run, "b_run_s": b_run,
                          "lasting": a_run >= min_run_s and b_run >= min_run_s})
    return sorted(joins, key=lambda j: (j["b"].f, j["other_tid"]))


def join_side(j: dict, width: int, height: int, imgsz: int) -> float:
    """이은 곳의 크기 — 두 검출(a·b)의 짧은 변 중 작은 쪽(입력 크기 기준 px, `track_eval.short_side`)."""
    return min(short_side(j["a"], width, height, imgsz), short_side(j["b"], width, height, imgsz))


def summarize_joins(joins: list[dict], minutes: float, width: int, height: int, imgsz: int) -> dict:
    """종류별 수·분당 수·크기 칸(`join_side`)·클래스 쌍."""
    kinds = Counter(j["kind"] for j in joins)
    by_size = {b: Counter() for b in size_bins()}
    for j in joins:
        by_size[size_bin(join_side(j, width, height, imgsz))][j["kind"]] += 1
    lasting = Counter(j["kind"] for j in joins if j["lasting"])
    return {"joins": len(joins), "cross": kinds["cross"], "repair": kinds["repair"],
            "cross_lasting": lasting["cross"], "repair_lasting": lasting["repair"],
            "cross_per_min": round(kinds["cross"] / minutes, 2) if minutes else None,
            "by_size": {b: dict(c) for b, c in by_size.items()}}


def add_up(parts: list[dict]) -> dict:
    """영상마다의 `summarize_joins` 를 더한다(분당 수는 다시 센다 — 각 조각에 `minutes`)."""
    minutes = sum(p["minutes"] for p in parts)
    tot = {"videos": len(parts), "minutes": round(minutes, 2)}
    for k in ("joins", "cross", "repair", "cross_lasting", "repair_lasting"):
        tot[k] = sum(p[k] for p in parts)
    tot["cross_per_min"] = round(tot["cross"] / minutes, 2) if minutes else None
    tot["cross_lasting_per_min"] = round(tot["cross_lasting"] / minutes, 2) if minutes else None
    by_size = {b: Counter() for b in size_bins()}
    for p in parts:
        for b, c in p["by_size"].items():
            by_size[b].update(c)
    tot["by_size"] = {b: dict(c) for b, c in by_size.items()}
    return tot


def pick_rows(joins: list[tuple[str, dict]], n_cross: int, n_repair: int, seed: int = 0) -> list[tuple[str, dict]]:
    """종류마다 정한 수를 고르고(씨앗 고정) 섞는다 — (영상 이름, 이은 곳)."""
    rnd = random.Random(seed)
    out = []
    for kind, n in (("cross", n_cross), ("repair", n_repair)):
        pool = [x for x in joins if x[1]["kind"] == kind]
        rnd.shuffle(pool)
        out += pool[:n]
    rnd.shuffle(out)
    return out


def crop_region(boxes: list[Det], width: int, height: int, pad: float = 1.0,
                extra: tuple[Det, ...] = ()) -> tuple[int, int, int, int]:
    """박스들을 다 담고 긴 변의 `pad` 배만큼 넓힌 영역(그림 안으로 자름). `extra`(앞뒤 칸의 박스)는 제 긴 변의 반만큼 둘레를 두고
    담기만 한다 — 움직인 거리까지 `pad` 배로 넓히면 빠른 차가 시트에서 작아진다."""
    x1, y1 = min(b.x1 for b in boxes), min(b.y1 for b in boxes)
    x2, y2 = max(b.x2 for b in boxes), max(b.y2 for b in boxes)
    p = max(x2 - x1, y2 - y1) * pad
    x1, y1, x2, y2 = x1 - p, y1 - p, x2 + p, y2 + p
    for e in extra:
        m = max(e.x2 - e.x1, e.y2 - e.y1) / 2
        x1, y1, x2, y2 = min(x1, e.x1 - m), min(y1, e.y1 - m), max(x2, e.x2 + m), max(y2, e.y2 + m)
    return (max(0, int(x1)), max(0, int(y1)), min(width, int(x2)), min(height, int(y2)))


def at_frame(track: list[Det], f: int) -> Det | None:
    return next((d for d in track if d.f == f), None)


def context_det(track: list[Det], edge: int, target: int) -> Det | None:
    """앞뒤 칸에 그릴 검출 — `target` 에 가장 가까운 것을 `edge` 의 그쪽 편(target < edge 면 앞, 아니면 뒤)에서만 고른다.
    트랙이 그 프레임에 검출을 놓쳤거나 거기까지 가지 않았으면 가장 가까운 것으로, 그쪽 편에 하나도 없으면 None."""
    side = [d for d in track if (d.f < edge if target < edge else d.f > edge)]
    return min(side, key=lambda d: (abs(d.f - target), d.f)) if side else None


def make_sheet(rows: list[tuple[str, dict]], videos: dict[str, Path], strides: dict[str, int],
               base_tracks: dict[str, dict[int, list[Det]]], out: Path, height: int = 200,
               other_tracks: dict[str, dict[int, list[Det]]] | None = None, context: dict[str, int] | None = None) -> int:
    """한 줄에 `[a | b]`, `context`(영상마다 처리 프레임 수, 0 이면 없음)와 견줄 쪽 트랙이 있으면 `[a 앞 | a ‖ b | b 뒤]`."""
    import cv2
    import numpy as np

    red, green, yellow = (0, 0, 255), (0, 200, 0), (0, 220, 255)
    imgs, listing = [], []
    for k, (vname, j) in enumerate(rows, 1):
        a, b = j["a"], j["b"]
        ya = at_frame(base_tracks[vname].get(j["B"], []), a.f)      # 그때 이미 있던 B
        yb = at_frame(base_tracks[vname].get(j["A"], []), b.f)      # 그때도 있던 A
        n = (context or {}).get(vname, 0) if other_tracks is not None else 0
        ca = cb = None
        if n:
            mine = other_tracks[vname].get(j["other_tid"], [])
            ca, cb = context_det(mine, a.f, a.f - n), context_det(mine, b.f, b.f + n)
        panels = [(ca, red, None), (a, red, ya), (b, green, yb), (cb, green, None)] if n else [(a, red, ya), (b, green, yb)]
        cap = cv2.VideoCapture(str(videos[vname]))
        frames = []
        for d, _, _ in panels:
            if d is None:               # 앞뒤 칸에 그릴 검출이 없다(트랙이 그쪽으로 이어지지 않음)
                frames.append(None)
                continue
            cap.set(cv2.CAP_PROP_POS_FRAMES, d.f * strides[vname])
            ok, img = cap.read()
            frames.append(img if ok else None)
        cap.release()
        ok_frames = [f for f in frames if f is not None]
        if not ok_frames:
            continue
        hh, ww = ok_frames[0].shape[:2]
        x1, y1, x2, y2 = crop_region([x for x in (a, b, ya, yb) if x is not None], ww, hh,
                                     extra=tuple(x for x in (ca, cb) if x is not None))
        crops = []
        for img, (main, color, other) in zip(frames, panels):
            if img is None:
                crops.append(np.zeros((height, height, 3), np.uint8))
                continue
            if other is not None:
                cv2.rectangle(img, (int(other.x1), int(other.y1)), (int(other.x2), int(other.y2)), yellow, 1)
            cv2.rectangle(img, (int(main.x1), int(main.y1)), (int(main.x2), int(main.y2)), color, 2)
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:          # 박스가 화면 밖이면 자를 자리가 없다 — cv2.resize 가 빈 그림에서 멈춘다
                crops.append(np.zeros((height, height, 3), np.uint8))
                continue
            crops.append(cv2.resize(crop, (max(1, int(crop.shape[1] * height / max(1, crop.shape[0]))), height)))
        white, grey = np.full((height, 6, 3), 255, np.uint8), np.full((height, 2, 3), 128, np.uint8)
        parts = [crops[0], grey, crops[1], white, crops[2], grey, crops[3]] if n else [crops[0], white, crops[1]]
        row = np.hstack(parts)
        cv2.putText(row, str(k), (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        imgs.append(row)
        listing.append([k, vname, j["kind"], j["other_tid"], j["A"], j["B"], a.f, b.f, j["gap_s"], a.cls, b.cls,
                        j["together"], int(j["a_after"]), int(j["b_before"]), j["a_run_s"], j["b_run_s"], j.get("side", ""),
                        ca.f if ca else "", cb.f if cb else ""])
    if not imgs:
        return 0
    width = max(r.shape[1] for r in imgs)
    imgs = [np.hstack([r, np.zeros((height, width - r.shape[1], 3), np.uint8)]) for r in imgs]
    write_jpg(out, np.vstack([np.vstack([r, np.full((4, width, 3), 64, np.uint8)]) for r in imgs]))   # 한글 경로에도(P2-12)
    with out.with_suffix(".csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row", "video", "kind", "other_tid", "base_A", "base_B", "a_f", "b_f", "gap_s", "a_cls", "b_cls",
                    "together", "a_after", "b_before", "a_run_s", "b_run_s", "side", "before_f", "after_f"])
        w.writerows(listing)
    return len(imgs)


def load_run(root: Path, tag: str) -> tuple[dict, dict[str, dict]]:
    if why := tag_problem(tag):
        raise SystemExit(why)
    run = root / tag
    if not (run / "summary.jsonl").is_file():
        raise SystemExit(f"[중단] 실행 결과가 없습니다: {run}")
    cfg = json.loads((run / "groups.json").read_text(encoding="utf-8"))["config"]
    rows = {}
    for line in (run / "summary.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        rows[r["video"]] = r
    return cfg, rows


def main() -> None:
    ap = argparse.ArgumentParser(description="두 추적 실행을 견줘 한쪽만 이은 곳(ID 바뀜 후보)을 센다(읽기 전용)")
    ap.add_argument("videos", nargs="+", help="영상 파일 또는 폴더 — 결과의 영상 이름을 실제 파일로 찾는다(시트에만 쓴다)")
    ap.add_argument("--base", required=True, help="기준 실행의 태그(예: dd)")
    ap.add_argument("--other", action="append", required=True, help="견줄 실행의 태그 — 여러 번 줄 수 있다")
    ap.add_argument("--out", default=DEFAULT_OUT, help="track_eval 결과 폴더(그 아래 <태그>/)")
    ap.add_argument("--iou", type=float, default=0.5, help="두 실행의 같은 검출로 볼 IoU")
    ap.add_argument("--sheet-cross", type=int, default=20, help="시트에 넣을 cross 수(0 이면 시트 없음 — repair 와 함께)")
    ap.add_argument("--sheet-repair", type=int, default=10, help="시트에 넣을 repair 수")
    ap.add_argument("--min-run", type=float, default=0.5,
                    help="넘어가기 전·뒤 구간이 둘 다 이 초 이상이어야 '오래 간' 이은 곳(시트는 이것만)")
    ap.add_argument("--sheet-min-side", type=float, default=32.0,
                    help="시트에는 두 박스 중 작은 쪽의 짧은 변(입력 크기 기준 px)이 이 이상인 것만(0 이면 거르지 않음 — 12-02 시트)")
    ap.add_argument("--context", type=float, default=0.5,
                    help="a 의 이 초 앞·b 의 이 초 뒤 칸을 더한다(0 이면 두 칸만 — 12-02 시트)")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    if args.sheet_min_side < 0 or args.context < 0:
        raise SystemExit("[중단] --sheet-min-side·--context 는 0 이상")

    root = resolve(args.out)
    base_cfg, base_rows = load_run(root, args.base)
    paths = {p.name: p for p in find_videos(args.videos)}
    for tag in args.other:
        cfg, rows = load_run(root, tag)
        if cfg.get("imgsz") != base_cfg.get("imgsz") or cfg.get("weights") != base_cfg.get("weights"):
            raise SystemExit(f"[중단] {tag} 는 {args.base} 와 가중치·입력 크기가 다릅니다 — 검출이 달라 견줄 수 없습니다")
        out_dir = root / f"compare_{args.base}_vs_{tag}"
        out_dir.mkdir(parents=True, exist_ok=True)
        per_group: dict[str, list[dict]] = defaultdict(list)
        all_joins: list[tuple[str, dict]] = []
        base_tracks: dict[str, dict[int, list[Det]]] = {}
        other_tracks: dict[str, dict[int, list[Det]]] = {}
        strides: dict[str, int] = {}
        context: dict[str, int] = {}
        with (out_dir / "joins.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["video", "group", "kind", "other_tid", "base_A", "base_B", "a_f", "b_f", "gap_s", "a_cls", "b_cls",
                        "together", "a_after", "b_before", "a_run_s", "b_run_s", "lasting", "side"])
            for vname, r in sorted(rows.items()):
                br = base_rows.get(vname)
                if br is None:
                    raise SystemExit(f"[중단] {args.base} 에 {vname} 이 없습니다")
                if br["stride"] != r["stride"]:
                    raise SystemExit(f"[중단] {vname}: 처리 간격이 다릅니다({br['stride']} · {r['stride']}) — 같은 fps 끼리만 견준다")
                if br["frames"] != r["frames"]:
                    # 한쪽만 --max-frames 로 줄였다 — 짧은 쪽이 끝난 뒤의 프레임은 짝이 없어 이은 곳이 0 인데 분(minutes)은 견줄 쪽
                    # 길이로 세어, 분당 cross 가 줄어 보였다(2026-12-07 리뷰). 같은 구간을 처리한 실행끼리만 견준다
                    raise SystemExit(f"[중단] {vname}: 처리한 프레임 수가 다릅니다({args.base} {br['frames']} · {tag} {r['frames']})"
                                     " — --max-frames 가 같은 실행끼리만 견준다")
                stem = Path(vname).stem
                base = read_tracks(root / args.base / f"{stem}.csv")
                other = read_tracks(root / tag / f"{stem}.csv")
                joins = find_joins(base, other, match_frames(base, other, args.iou), 1 / r["fps_proc"], args.min_run)
                part = summarize_joins(joins, r["seconds"] / 60, r["width"], r["height"], cfg["imgsz"])
                part["minutes"] = r["seconds"] / 60
                per_group[r["group"]].append(part)
                base_tracks[vname] = group_tracks(base)
                other_tracks[vname] = group_tracks(other)
                strides[vname] = r["stride"]
                context[vname] = round(args.context * r["fps_proc"])
                for j in joins:
                    j["side"] = round(join_side(j, r["width"], r["height"], cfg["imgsz"]), 1)
                    all_joins.append((vname, j))
                    w.writerow([vname, r["group"], j["kind"], j["other_tid"], j["A"], j["B"], j["a"].f, j["b"].f,
                                j["gap_s"], j["a"].cls, j["b"].cls, j["together"], int(j["a_after"]), int(j["b_before"]),
                                j["a_run_s"], j["b_run_s"], int(j["lasting"]), j["side"]])
        groups = {g: add_up(v) for g, v in sorted(per_group.items())}
        groups["all"] = add_up([p for v in per_group.values() for p in v])
        (out_dir / "summary.json").write_text(json.dumps({"base": args.base, "other": tag, "iou": args.iou, "min_run_s": args.min_run,
                                                          "groups": groups},
                                                         ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n[track_compare] {args.base} → {tag} — 결과 {out_dir}")
        print(f"{'묶음':<11} {'영상':>4} {'분':>6} {'이은 곳':>7} {'repair':>7} {'cross':>6} {'cross/분':>8} "
              f"{'오래간 repair':>12} {'오래간 cross':>11} {'그 cross/분':>10}")
        for g, a in groups.items():
            print(f"{g:<11} {a['videos']:>4} {a['minutes']:>6} {a['joins']:>7} {a['repair']:>7} {a['cross']:>6} "
                  f"{fmt(a['cross_per_min']):>8} {a['repair_lasting']:>12} {a['cross_lasting']:>11} "
                  f"{fmt(a['cross_lasting_per_min']):>10}")     # 0분(프레임 없는 영상만)이면 None — fmt 가 '-' 로
        a = groups["all"]
        print("크기별(작은 쪽 짧은 변, 입력 기준) repair·cross: " + "  ".join(
            f"{b} {v.get('repair', 0)}·{v.get('cross', 0)}" for b, v in a["by_size"].items()))
        if args.sheet_cross or args.sheet_repair:
            missing = sorted({v for v, _ in all_joins} - set(paths))
            if missing:
                raise SystemExit(f"[중단] 영상을 못 찾았습니다(위치 인자에 폴더를 줄 것): {', '.join(missing[:5])}")
            pool = [x for x in all_joins if x[1]["lasting"] and x[1]["side"] >= args.sheet_min_side]
            have = Counter(x[1]["kind"] for x in pool)
            print(f"시트 후보(오래 간 · 짧은 변 {args.sheet_min_side:g}px 이상): cross {have['cross']} · repair {have['repair']}")
            picked = pick_rows(pool, args.sheet_cross, args.sheet_repair, args.seed)
            name = f"swaps_sheet_min{args.sheet_min_side:g}.jpg" if args.sheet_min_side else "swaps_sheet.jpg"
            n = make_sheet(picked, paths, strides, base_tracks, out_dir / name, other_tracks=other_tracks,
                           context=context if args.context else None)
            print(f"시트 {n}줄: {out_dir / name} (목록 같은 이름 .csv — 빨강 a · 초록 b · 노랑 기준의 다른 트랙"
                  + (f", 바깥 두 칸은 a 의 {args.context:g}초 앞·b 의 {args.context:g}초 뒤)" if args.context else ")"))


if __name__ == "__main__":
    main()
