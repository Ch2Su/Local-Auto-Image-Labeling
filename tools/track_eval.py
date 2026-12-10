"""영상에 운영 검출기 + Ultralytics 트래커를 돌려 트랙이 얼마나 이어지는지 정답 없이 잰다 (docs/tracking.md 1단계).

**읽기만 한다** — DB·라벨·가중치를 바꾸지 않는다(클래스 이름만 DB 에서 `mode=ro` 로 읽는다). 결과는 git 밖
`data/visible/its/track/<태그>/` 에 둔다: ITS·ROAD PLUS 그림에서 나온 수치라서다(docs/provenance.md ITS '이용 조건'). **Claude 는 그
영상·대조 시트를 열지 않는다** — 경로만 알린다(Read 로 연 그림은 모델 서버로 나간다).

한 영상 = 한 번의 `model.track(..., persist=False)` — 트래커를 영상마다 새로 만든다.
- `--fps` 는 처리할 초당 프레임이다. `vid_stride = round(원본 fps / --fps)`(1 아래로는 안 간다 — 원본보다 촘촘히는 못 돈다).
  실제 처리 fps 는 기록의 `fps_proc`.
- **`track_buffer` 는 초가 아니라 처리한 프레임 수다**(Ultralytics 8.4.212 `byte_tracker.py` 의 `max_frames_lost = track_buffer`).
  그래서 `--buffer-sec` 초를 처리 fps 로 바꿔 트래커 설정(yaml)을 새로 써서 넘긴다 — stride 를 바꿔도 잃은 트랙을 기다리는
  시간이 같게. 나머지 값은 Ultralytics 의 그 트래커 yaml 그대로다.
- conf 를 안 주면 `track()` 기본 0.1 이다(트래커의 둘째 단계가 낮은 점수 검출을 쓴다) — 자동 라벨링의 predict.conf 0.25 와 다르다.
- 차량 클래스 겹침 정리(`tiling.cross_class_keep`)는 기본으로 하지 않는다 — 트래커는 모델 출력을 그대로 받는다. 그래서 같은 차가
  두 트랙으로 잡힌 수를 `dual` 로 센다. `--dedup` 이면 자동 라벨링과 같은 규칙(`predict.class_iou`)으로 트래커에 넣기 전에 지운다
  (`before_tracker` — Ultralytics 의 추적 콜백보다 먼저 등록한 `on_predict_postprocess_end` 콜백).
- **추적 몫(`coverage`):** 같은 콜백이 프레임마다 트래커에 들어가는 검출 가운데 `RAW_CONF`(0.25) 이상의 수를 세고, 그 가운데 트랙으로
  나온 수와 견준다. 처리 fps 를 낮추면 끊김이 줄어 보이는데, 확인되지 못한 새 트랙(다음 처리 프레임에서 못 이은 것)은 아예 나오지
  않으니 '끊김이 줄었다' 와 '물체를 놓쳤다' 를 이것으로 가른다(12-02 첫 실행에서 f1 의 끊김률 5% 를 보고 더했다).
- lap 패키지가 있어야 한다(트래커의 매칭 — pyproject 의 `track` 묶음). 이 저장소는 `YOLO_AUTOINSTALL=false` 라 없으면 깔지 않고 멈춘다.

잴 것의 뜻은 `summarize` 머리말. 수치는 정답 없는 어림이다 — 끊김(`breaks`)은 '이어 붙일 수 있어 보이는 끊김' 이고, 맞는지는
`--sheet` 의 대조 시트를 사람이 보고 판단한다.

예:
    python tools/track_eval.py data/visible/its/clips/20261124 --tag base
    python tools/track_eval.py <영상 폴더> --tracker botsort --fps 10 --imgsz 1280 --sheet 40
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트

from autolabel.capture import open_video  # noqa: E402
from autolabel.config import Config, resolve  # noqa: E402
from autolabel.ingest import classes_problem, config_classes  # noqa: E402
from autolabel.integrity import RefusedDB, open_readonly  # noqa: E402
from autolabel.tiling import VEHICLES, cross_class_keep, plain_class_iou, vehicle_ids  # noqa: E402

VIDEO_EXTS = (".mp4", ".mkv", ".avi", ".mov")
SIZE_EDGES = (16, 32, 64)            # 입력 크기로 줄였을 때의 짧은 변(px) 칸 — 데이터 점검의 '32px 미만' 과 같은 잣대
ITS_RE = re.compile(r"^its-(\d+)_")
HW_RE = re.compile(r"^hw-\d+$")
DEFAULT_REVIEW = "data/visible/its/clips/20261124/review_20261130.tsv"
DEFAULT_OUT = "data/visible/its/track"
WARMUP = 5                           # 처리 시간에서 빼는 앞 프레임 수(CUDA 초기화)
RAW_CONF = 0.25                      # 추적 몫을 셀 '확실한 검출' — ByteTrack 기본 track_high_thresh·new_track_thresh, 자동 라벨링 conf 와 같다


@dataclass(frozen=True)
class Det:
    """트랙에 든 검출 하나 — 좌표는 원본 픽셀 xyxy, `f` 는 처리한 프레임 번호(0부터)."""
    f: int
    tid: int
    cls: str
    conf: float
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2


# --- 순수 함수(테스트가 부른다) -------------------------------------------------------------------------------

def plan_stride(src_fps: float, want_fps: float) -> int:
    """원본 fps 에서 `want_fps` 로 처리하려면 몇 프레임마다 하나를 쓸지. 원본보다 촘촘히는 못 간다(1)."""
    if not src_fps or src_fps <= 0 or want_fps <= 0:
        return 1
    return max(1, round(src_fps / want_fps))


def buffer_frames(buffer_sec: float, fps_proc: float) -> int:
    """잃은 트랙을 기다릴 시간(초) → 처리 프레임 수(`track_buffer`). 적어도 1."""
    return max(1, round(buffer_sec * fps_proc))


def short_side(d: Det, width: int, height: int, imgsz: int) -> float:
    """긴 변을 imgsz 로 줄였을 때 박스의 짧은 변(px) — 데이터 점검(`health.short_side`)과 같은 잣대."""
    return min(d.w, d.h) * imgsz / max(width, height)


def size_bin(px: float) -> str:
    lo = 0
    for e in SIZE_EDGES:
        if px < e:
            return f"<{e}" if lo == 0 else f"{lo}-{e}"
        lo = e
    return f"{SIZE_EDGES[-1]}+"


def size_bins() -> list[str]:
    out, lo = [], 0
    for e in SIZE_EDGES:
        out.append(f"<{e}" if lo == 0 else f"{lo}-{e}")
        lo = e
    return out + [f"{SIZE_EDGES[-1]}+"]


def touches_edge(d: Det, width: int, height: int, margin: float) -> bool:
    """박스가 화면 가장자리(짧은 변의 `margin` 몫 안)에 닿는가 — 화면 밖으로 나가거나 들어오는 물체."""
    m = margin * min(width, height)
    return d.x1 <= m or d.y1 <= m or d.x2 >= width - m or d.y2 >= height - m


def iou(a: Det, b: Det) -> float:
    iw = min(a.x2, b.x2) - max(a.x1, b.x1)
    ih = min(a.y2, b.y2) - max(a.y1, b.y1)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (a.w * a.h + b.w * b.h - inter)


def group_tracks(dets: list[Det]) -> dict[int, list[Det]]:
    tracks: dict[int, list[Det]] = defaultdict(list)
    for d in dets:
        tracks[d.tid].append(d)
    for t in tracks.values():
        t.sort(key=lambda d: d.f)
    return dict(tracks)


def majority(track: list[Det]) -> tuple[str, float]:
    """트랙에서 가장 많이 나온 클래스와 그 몫."""
    c = Counter(d.cls for d in track)
    name, n = c.most_common(1)[0]
    return name, n / len(track)


def velocity(track: list[Det], dt: float, span_s: float = 0.5) -> tuple[float, float]:
    """트랙 끝 `span_s` 초 동안의 중심 속도(px/초). 한 점뿐이면 0."""
    last = track[-1]
    lo = last.f - max(1, round(span_s / dt))
    pts = [d for d in track if d.f >= lo]
    first = pts[0]
    if first.f == last.f:
        return 0.0, 0.0
    t = (last.f - first.f) * dt
    return (last.cx - first.cx) / t, (last.cy - first.cy) / t


def find_breaks(tracks: dict[int, list[Det]], n_frames: int, dt: float, width: int, height: int,
                gap_s: float = 2.0, edge: float = 0.02, max_dist: float = 1.0, size_ratio: float = 0.6
                ) -> list[dict]:
    """'이어 붙일 수 있어 보이는 끊김' — 끝난 트랙과 그 뒤 `gap_s` 초 안에 시작한 트랙의 짝.

    - 영상 끝까지 간 트랙의 끝, 영상 처음부터 있던 트랙의 시작, 가장자리에 닿은 끝·시작(화면 밖으로 나가고 들어온 물체)은 뺀다.
    - 끝난 자리에서 끝 무렵 속도(`velocity`)로 간 곳과 새 트랙의 첫 중심이 끝 박스의 긴 변 × `max_dist` 안이고,
      넓이의 제곱근 비가 `size_ratio` ~ 1/`size_ratio` 이면 후보. 가까운 것부터 하나씩만 짝짓는다(끝 하나에 시작 하나).
    """
    ends, starts = [], []
    for tid, t in tracks.items():
        if t[-1].f < n_frames - 1 and not touches_edge(t[-1], width, height, edge):
            ends.append(tid)
        if t[0].f > 0 and not touches_edge(t[0], width, height, edge):
            starts.append(tid)
    cands = []
    for e in ends:
        le = tracks[e][-1]
        vx, vy = velocity(tracks[e], dt)
        size = max(le.w, le.h)
        area = le.w * le.h
        if size <= 0:
            continue                    # 넓이 없는 끝 박스(좌표가 한 점) — 거리를 그 크기로 나눌 수 없다(전에는 ZeroDivisionError, 묶음 15 P3)
        for s in starts:
            if s == e:
                continue
            fs = tracks[s][0]
            gap = (fs.f - le.f) * dt
            if gap <= 0 or gap > gap_s + 1e-9:
                continue
            dist = math.hypot(fs.cx - (le.cx + vx * gap), fs.cy - (le.cy + vy * gap)) / size
            ratio = math.sqrt(fs.w * fs.h / area) if area > 0 else 0.0
            if dist <= max_dist and size_ratio <= ratio <= 1 / size_ratio:
                cands.append((dist, gap, e, s))
    cands.sort()
    used_e, used_s, out = set(), set(), []
    for dist, gap, e, s in cands:
        if e in used_e or s in used_s:
            continue
        used_e.add(e)
        used_s.add(s)
        out.append({"end": e, "start": s, "gap_s": round(gap, 3), "dist": round(dist, 3),
                    "end_f": tracks[e][-1].f, "start_f": tracks[s][0].f})
    return out


def still_span(track: list[Det], dt: float, frac: float = 0.25) -> float:
    """중심이 처음 자리(그때 박스 높이 × `frac`)에서 벗어나지 않은 가장 긴 시간(초). 벗어나면 그 자리에서 다시 잰다."""
    best, anchor = 0.0, track[0]
    for d in track[1:]:
        if math.hypot(d.cx - anchor.cx, d.cy - anchor.cy) > frac * max(anchor.h, 1e-9):
            anchor = d
            continue
        best = max(best, (d.f - anchor.f) * dt)
    return best


def dual_pairs(dets: list[Det], iou_thr: float = 0.6) -> tuple[set[tuple[int, int]], int]:
    """같은 프레임에서 클래스가 다른 차량 박스가 `iou_thr` 이상 겹친 트랙 쌍(같은 차가 두 트랙)과 그런 프레임 수."""
    by_f: dict[int, list[Det]] = defaultdict(list)
    for d in dets:
        if d.cls in VEHICLES:
            by_f[d.f].append(d)
    pairs, frames = set(), 0
    for ds in by_f.values():
        hit = False
        for i in range(len(ds)):
            for j in range(i + 1, len(ds)):
                a, b = ds[i], ds[j]
                if a.cls != b.cls and a.tid != b.tid and iou(a, b) >= iou_thr:
                    pairs.add((min(a.tid, b.tid), max(a.tid, b.tid)))
                    hit = True
        frames += hit
    return pairs, frames


def summarize(dets: list[Det], n_frames: int, dt: float, width: int, height: int, imgsz: int,
              gap_s: float = 2.0, edge: float = 0.02, still_s: float = 10.0, still_frac: float = 0.25,
              dual_iou: float = 0.6, flicker_min_s: float = 1.0, raw25: int | None = None) -> dict:
    """한 영상의 트랙 수치. 정답이 없으니 전부 '이 검출·추적이 물체를 얼마나 이어 가나' 의 어림이다.

    - `tracks`·`concurrent_median`: 트랙 수, 프레임마다 보인 트랙 수의 중앙값(빈 프레임 포함).
    - `lengths_s`: 트랙마다 길이(초) — 모을 때 쓰고 기록에는 중앙값·1초 미만 몫만 남긴다(`compact`).
    - `breaks`: `find_breaks` 의 짝 수. `by_size`·`by_class` 는 끊긴 쪽(끝난 트랙)의 박스 크기(트랙의 짧은 변 중앙값)·다수 클래스로
      센 끊김 수와 그 칸의 트랙 수.
    - `flicker`: `flicker_min_s` 초 넘는 트랙 가운데 클래스가 한 번이라도 바뀐 수, 바뀐 횟수 합, 다수 클래스 몫의 합(평균은 모을 때).
      `transitions` 는 바뀐 방향별 수(`car>truck`).
    - `dual`: `dual_pairs` — 클래스가 다른 차량 박스가 겹친 트랙 쌍 수와 그런 프레임 수.
    - `still`: `still_span` 이 `still_s` 초 넘는 트랙 수와 그 다수 클래스 — 정지 판정을 할 만한지 보는 대략적 수.
    - `raw25`·`tracked25`: 트래커에 들어간 `RAW_CONF` 이상 검출 수(`before_tracker` 가 센 것 — 없으면 None)와 트랙으로 나온 박스
      가운데 그 문턱 이상인 수. 둘의 비가 추적 몫(`aggregate` 의 `coverage`)이다.
    """
    tracks = group_tracks(dets)
    per_f = Counter(d.f for d in dets)
    conc = [per_f.get(i, 0) for i in range(n_frames)]
    lengths = [round((t[-1].f - t[0].f + 1) * dt, 3) for t in tracks.values()]
    info = {}
    for tid, t in tracks.items():
        cls, share = majority(t)
        ss = statistics.median(short_side(d, width, height, imgsz) for d in t)
        info[tid] = (cls, share, size_bin(ss))
    breaks = find_breaks(tracks, n_frames, dt, width, height, gap_s=gap_s, edge=edge)
    by_size = {b: {"tracks": 0, "breaks": 0} for b in size_bins()}
    by_class: dict[str, dict] = defaultdict(lambda: {"tracks": 0, "breaks": 0, "eligible": 0, "flicker": 0, "still": 0})
    for tid, (cls, _, sb) in info.items():
        by_size[sb]["tracks"] += 1
        by_class[cls]["tracks"] += 1
    for b in breaks:
        cls, _, sb = info[b["end"]]
        by_size[sb]["breaks"] += 1
        by_class[cls]["breaks"] += 1
    flicker = {"eligible": 0, "changed": 0, "changes": 0, "majority_sum": 0.0}
    trans: Counter = Counter()
    still = 0
    for tid, t in tracks.items():
        cls, share, _ = info[tid]
        if (t[-1].f - t[0].f + 1) * dt > flicker_min_s:
            flicker["eligible"] += 1
            by_class[cls]["eligible"] += 1
            flicker["majority_sum"] += share
            ch = [(a.cls, b.cls) for a, b in zip(t, t[1:]) if a.cls != b.cls]
            if ch:
                flicker["changed"] += 1
                flicker["changes"] += len(ch)
                by_class[cls]["flicker"] += 1
                trans.update(f"{a}>{b}" for a, b in ch)
        if still_span(t, dt, still_frac) >= still_s:
            still += 1
            by_class[cls]["still"] += 1
    pairs, dual_frames = dual_pairs(dets, dual_iou)
    return {
        "frames": n_frames, "seconds": round(n_frames * dt, 2), "tracks": len(tracks),
        "concurrent_median": statistics.median(conc) if conc else 0,
        "lengths_s": lengths, "breaks": len(breaks), "break_list": breaks,
        "by_size": by_size, "by_class": dict(by_class),
        "flicker": flicker, "transitions": dict(trans),
        "dual": {"pairs": len(pairs), "frames": dual_frames}, "still": still,
        "raw25": raw25, "tracked25": sum(d.conf >= RAW_CONF for d in dets),
    }


def aggregate(summaries: list[dict]) -> dict:
    """여러 영상의 `summarize` 결과를 더한다 — 몫·중앙값은 더한 수에서 다시 센다."""
    lengths = [x for s in summaries for x in s["lengths_s"]]
    tracks = sum(s["tracks"] for s in summaries)
    seconds = sum(s["seconds"] for s in summaries)
    by_size = {b: {"tracks": 0, "breaks": 0} for b in size_bins()}
    by_class: dict[str, dict] = defaultdict(lambda: {"tracks": 0, "breaks": 0, "eligible": 0, "flicker": 0, "still": 0})
    flicker = {"eligible": 0, "changed": 0, "changes": 0, "majority_sum": 0.0}
    trans: Counter = Counter()
    for s in summaries:
        for b, v in s["by_size"].items():
            for k in v:
                by_size[b][k] += v[k]
        for c, v in s["by_class"].items():
            for k in v:
                by_class[c][k] += v[k]
        for k in flicker:
            flicker[k] += s["flicker"][k]
        trans.update(s["transitions"])
    breaks = sum(s["breaks"] for s in summaries)
    ms = [s["ms_per_frame"] for s in summaries if s.get("ms_per_frame") is not None]
    counted = [s for s in summaries if s.get("raw25") is not None]
    raw25 = sum(s["raw25"] for s in counted)
    tracked25 = sum(s["tracked25"] for s in counted)
    return {
        "videos": len(summaries), "minutes": round(seconds / 60, 2), "tracks": tracks,
        "tracks_per_min": round(tracks / (seconds / 60), 1) if seconds else None,
        "len_median_s": round(statistics.median(lengths), 2) if lengths else None,
        "short_share": round(sum(x < 1.0 for x in lengths) / len(lengths), 3) if lengths else None,
        "breaks": breaks, "break_rate": round(breaks / tracks, 3) if tracks else None,
        "by_size": {b: {**v, "rate": round(v["breaks"] / v["tracks"], 3) if v["tracks"] else None}
                    for b, v in by_size.items()},
        "by_class": {c: {**v,
                         "break_rate": round(v["breaks"] / v["tracks"], 3) if v["tracks"] else None,
                         "flicker_rate": round(v["flicker"] / v["eligible"], 3) if v["eligible"] else None}
                     for c, v in sorted(by_class.items())},
        "flicker_rate": round(flicker["changed"] / flicker["eligible"], 3) if flicker["eligible"] else None,
        "majority_mean": round(flicker["majority_sum"] / flicker["eligible"], 3) if flicker["eligible"] else None,
        "transitions": dict(trans.most_common(8)),
        "dual_pairs": sum(s["dual"]["pairs"] for s in summaries),
        "still": sum(s["still"] for s in summaries),
        "ms_per_frame": round(statistics.mean(ms), 1) if ms else None,
        "raw25": raw25 if counted else None, "tracked25": tracked25 if counted else None,
        "coverage": round(tracked25 / raw25, 3) if counted and raw25 else None,
    }


def compact(summary: dict) -> dict:
    """기록에 남길 꼴 — 트랙 길이 목록 대신 중앙값·1초 미만 몫."""
    out = {k: v for k, v in summary.items() if k != "lengths_s"}
    ls = summary["lengths_s"]
    out["len_median_s"] = round(statistics.median(ls), 2) if ls else None
    out["short_share"] = round(sum(x < 1.0 for x in ls) / len(ls), 3) if ls else None
    return out


def read_review(path: Path) -> dict[str, str]:
    """ITS 클립 판정 시트(`its_id`·`visible` O/X — 사용자가 11-30 에 적은 것) → {its_id: O|X}."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        return {r["its_id"].strip(): r["visible"].strip().upper() for r in csv.DictReader(f, delimiter="\t")
                if r.get("its_id")}


def group_of(video: Path, review: dict[str, str]) -> str:
    """영상을 묶음으로: ITS 는 현장이 보였나(`its_seen`·`its_unseen`·판정 없음 `its`), ROAD PLUS 는 사고 현장 hw-04 와 나머지."""
    m = ITS_RE.match(video.name)
    if m:
        v = review.get(m.group(1))
        return {"O": "its_seen", "X": "its_unseen"}.get(v or "", "its")
    for p in video.parents:
        if HW_RE.match(p.name):
            return "rp_hw04" if p.name == "hw-04" else "rp_other"
    return "other"


def find_videos(paths: list[str]) -> list[Path]:
    """위치 인자의 영상(폴더는 하위 폴더까지). 같은 파일을 두 번 주면 한 번만. 결과는 영상 이름(`summary.jsonl` 의 video)과 확장자를
    뗀 이름(`<이름>.csv`)으로 찾으니, 다른 폴더에 같은 이름(대소문자만 다른 것 — Windows 는 같은 파일 이름이다 — 과 확장자만 다른 것
    포함)이 있으면 멈춘다 — 그냥 두면 뒤의 영상이 앞의 결과를 말없이 덮는다."""
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(q for q in p.rglob("*") if q.suffix.lower() in VIDEO_EXTS)
        elif p.suffix.lower() in VIDEO_EXTS:
            out.append(p)
        else:
            raise SystemExit(f"[중단] 영상이 아닙니다: {p}")
    seen: set[str] = set()
    out = [q for q in out if not (str(q.resolve()) in seen or seen.add(str(q.resolve())))]
    by_stem: dict[str, list[Path]] = defaultdict(list)
    for q in out:
        by_stem[q.stem.casefold()].append(q)
    clash = [v for v in by_stem.values() if len(v) > 1]
    if clash:
        raise SystemExit("[중단] 이름이 같은 영상이 여러 개입니다 — 결과(<이름>.csv·summary.jsonl)가 서로 덮습니다. 이름을 바꾸거나 "
                         "따로 돌릴 것: " + "; ".join(" · ".join(map(str, v)) for v in clash[:5]))
    return out


def tag_problem(tag: str) -> str | None:
    """결과 폴더 이름(`--tag`, track_compare 의 `--base`·`--other`)이 `--out` 바로 아래 폴더 하나가 아니면 그 까닭 — '../x' 나 절대경로가
    결과 폴더 밖에 쓰거나 읽지 않게."""
    if not tag or tag in (".", "..") or any(c in tag for c in "/\\:") or Path(tag).name != tag:
        return f"[중단] 태그는 결과 폴더 바로 아래의 이름 하나여야 합니다('/'·'\\'·':'·'..' 없이): {tag!r}"
    return None


def project_classes(cfg: Config) -> list[str]:
    """프로젝트 클래스 — DB 를 읽기 전용으로(검수 UI 에서 더한 클래스까지), 없으면 설정(이름 목록이 아니면 멈춘다 — 전에는 'abc' 를 ['a','b','c'] 로 읽어 모델 클래스를 하나도 잇지 못했다)."""
    db = Path(cfg.db)
    if db.is_file():
        # integrity.open_readonly — 더 새 프로그램이 만든 DB·앱 밖에서 쓴 꼴의 줄이 있는 DB 는 읽지 않고 멈춘다(2026-12-09 Gemini
        # 묶음 15 P2-11 — 전에는 그대로 읽었다)
        try:
            con = open_readonly(db)
        except RefusedDB as exc:
            raise SystemExit(f"[중단] {exc}") from exc
        try:
            names = [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
        finally:
            con.close()
        if names:
            return names
    conf = config_classes(cfg)
    if conf is None:
        raise SystemExit(classes_problem(cfg))
    return conf


def parse_sets(items: list[str]) -> dict[str, str]:
    """`--set KEY=VALUE` 들 — 트래커 설정의 다른 값(fuse_score·match_thresh 등). track_buffer 는 `--buffer-sec` 로만."""
    out: dict[str, str] = {}
    for it in items:
        key, sep, value = it.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[a-z_]+", key) or not re.fullmatch(r"[A-Za-z0-9_.+-]+", value):
            raise SystemExit(f"[중단] --set 은 KEY=VALUE(영소문자·_ 키, 영숫자·._+- 값)여야 합니다: {it}")
        if key == "track_buffer":
            raise SystemExit("[중단] track_buffer 는 --buffer-sec(초)로 정합니다")
        out[key] = value
    return out


def tracker_yaml(name: str, buf: int, out_dir: Path, sets: dict[str, str] | None = None) -> Path:
    """Ultralytics 의 트래커 설정을 `track_buffer`(와 `sets` 의 키)만 바꿔 `out_dir` 에 쓴다(나머지 줄은 그대로).
    `sets` 의 키가 그 설정에 없으면 멈춘다 — 틀린 이름이 조용히 무시되지 않게."""
    import ultralytics

    src = Path(name)
    if not src.is_file():
        src = Path(ultralytics.__file__).parent / "cfg" / "trackers" / f"{name}.yaml"
    if not src.is_file():
        raise SystemExit(f"[중단] 트래커 설정이 없습니다: {name}")
    sets = dict(sets or {})
    lines, done = [], False
    for line in src.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([a-z_]+)\s*:", line)
        if m and m.group(1) == "track_buffer":
            line, done = f"track_buffer: {buf} # track_eval.py --buffer-sec 를 처리 fps 로 바꾼 값", True
        elif m and m.group(1) in sets:
            line = f"{m.group(1)}: {sets.pop(m.group(1))} # track_eval.py --set"
        lines.append(line)
    if not done:
        raise SystemExit(f"[중단] {src} 에 track_buffer 가 없습니다")
    if sets:
        raise SystemExit(f"[중단] {src} 에 없는 설정입니다: {', '.join(sorted(sets))}")
    out = out_dir / f"{src.stem}_buf{buf}.yaml"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


# --- 돌리기 -----------------------------------------------------------------------------------------------------

def before_tracker(predictor, raw: list[int], group: frozenset[int], class_iou: float, dedup: bool) -> None:
    """Ultralytics 의 추적 콜백보다 먼저 도는 `on_predict_postprocess_end` — 트래커가 받을 검출을 고치고 센다.

    `dedup` 이면 클래스가 다른 차량 박스의 겹침을 자동 라벨링과 같은 규칙(`cross_class_keep`)으로 지운다. 그 뒤 남은 검출 가운데
    `RAW_CONF` 이상의 수를 프레임 순서대로 `raw` 에 붙인다(batch 1 이라 결과 하나가 처리 프레임 하나다)."""
    import numpy as np

    for i, r in enumerate(predictor.results):
        b = r.boxes
        if b is None or not len(b):
            raw.append(0)
            continue
        if dedup:
            keep = cross_class_keep(b.xyxy.cpu().numpy(), b.conf.cpu().numpy(), b.cls.cpu().numpy(), group, class_iou)
            if not keep.all():
                r = r[np.flatnonzero(keep)]
                predictor.results[i] = r
        raw.append(int((r.boxes.conf >= RAW_CONF).sum()))


class Undecodable(Exception):
    """기본 백엔드가 프레임을 못 푸는 영상(`capture.open_video`)."""


def run_video(model, name_of: dict[int, str], video: Path, args, out_dir: Path, hook: dict) -> tuple[list[Det], dict]:
    import cv2

    cap, alt = open_video(video, cv2)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if alt:
        # Ultralytics 는 기본 백엔드로만 읽어서 프레임이 0개인 채 '추적 없음' 으로 끝난다 — 그 수치를 남기지 않는다
        raise Undecodable(f"기본 디코더(FFmpeg)가 프레임을 풀지 못합니다({alt} 로만 읽힘) — Ultralytics 로는 프레임이 0개라 뺍니다")
    stride = plan_stride(src_fps, args.fps)
    fps_proc = src_fps / stride
    buf = buffer_frames(args.buffer_sec, fps_proc)
    kw = dict(source=str(video), stream=True, persist=False, tracker=str(tracker_yaml(args.tracker, buf, out_dir, args.sets)),
              imgsz=args.imgsz, vid_stride=stride, device=args.device, verbose=False, classes=sorted(name_of))
    if args.conf is not None:
        kw["conf"] = args.conf
    dets: list[Det] = []
    times: list[float] = []
    raw: list[int] = []
    n = 0
    hook["fn"] = lambda p: before_tracker(p, raw, hook["group"], hook["class_iou"], args.dedup)
    gen = model.track(**kw)
    t_prev = time.perf_counter()
    try:
        for i, r in enumerate(gen):
            now = time.perf_counter()
            times.append(now - t_prev)
            t_prev = now
            n = i + 1
            b = r.boxes
            if b is not None and b.id is not None and len(b):
                for tid, c, cf, xy in zip(b.id.int().tolist(), b.cls.int().tolist(), b.conf.tolist(), b.xyxy.tolist()):
                    if c in name_of:
                        dets.append(Det(i, int(tid), name_of[c], round(float(cf), 4), *(round(float(v), 1) for v in xy)))
            if args.max_frames and n >= args.max_frames:
                break
    finally:
        gen.close()
        hook["fn"] = None
    ms =statistics.mean(times[WARMUP:]) * 1000 if len(times) > WARMUP else None
    meta = {"frames": n, "src_fps": round(src_fps, 3), "stride": stride, "fps_proc": round(fps_proc, 3),
            "track_buffer": buf, "width": width, "height": height, "ms_per_frame": round(ms, 1) if ms else None,
            "raw25": sum(raw[:n])}
    return dets, meta


def write_tracks(path: Path, dets: list[Det]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["f", "tid", "cls", "conf", "x1", "y1", "x2", "y2"])
        for d in dets:
            w.writerow([d.f, d.tid, d.cls, d.conf, d.x1, d.y1, d.x2, d.y2])


def read_tracks(path: Path) -> list[Det]:
    """`write_tracks` 가 쓴 CSV 를 다시 읽는다(`tools/track_compare.py`)."""
    with path.open(encoding="utf-8", newline="") as f:
        return [Det(int(r["f"]), int(r["tid"]), r["cls"], float(r["conf"]),
                    float(r["x1"]), float(r["y1"]), float(r["x2"]), float(r["y2"])) for r in csv.DictReader(f)]


def write_jpg(path: Path, img) -> None:
    """그림을 파일로 쓴다(확장자대로 인코딩 — 없으면 JPEG). `cv2.imwrite` 는 Windows 에서 ASCII 가 아닌 경로(한글 폴더)면 아무 말 없이
    False 만 돌려줘 시트가 생기지 않았다(2026-12-09 Gemini 묶음 15 P2-12 — 옆의 CSV 만 남았다). 인코딩한 바이트를 파이썬으로 쓰고,
    인코딩을 못 하면 멈춘다(mask_images 의 `imencode(...).tofile` 과 같은 길)."""
    import cv2

    ok, buf = cv2.imencode(path.suffix or ".jpg", img)
    if not ok:
        raise SystemExit(f"[중단] 시트를 인코딩하지 못했습니다: {path}")
    path.write_bytes(buf.tobytes())


def make_sheet(items: list[tuple[Path, dict, dict[int, list[Det]], int]], out: Path, n: int, seed: int = 0) -> int:
    """끊김 후보 `n` 개를 골라(씨앗 고정) 끝난 트랙의 마지막 프레임 | 새 트랙의 첫 프레임을 한 줄씩 붙인 대조 시트.

    빨강 = 끝난 트랙, 초록 = 새 트랙. 같은 물체면 끊김(ID 바뀜)이 맞고, 다른 물체면 `find_breaks` 가 잘못 이은 것이다."""
    import cv2
    import numpy as np

    pool = [(v, b, tr, stride) for v, s, tr, stride in items for b in s["break_list"]]
    if not pool:
        return 0
    random.Random(seed).shuffle(pool)
    rows, listing = [], []
    for video, b, tracks, stride in pool[:n]:
        le, fs = tracks[b["end"]][-1], tracks[b["start"]][0]
        cap = cv2.VideoCapture(str(video))
        crops = []
        for d, color in ((le, (0, 0, 255)), (fs, (0, 200, 0))):
            cap.set(cv2.CAP_PROP_POS_FRAMES, d.f * stride)
            ok, img = cap.read()
            if not ok:
                crops.append(np.zeros((180, 240, 3), np.uint8))
                continue
            hh, ww = img.shape[:2]
            x1, y1 = min(le.x1, fs.x1), min(le.y1, fs.y1)
            x2, y2 = max(le.x2, fs.x2), max(le.y2, fs.y2)
            pad = max(x2 - x1, y2 - y1)
            x1, y1 = max(0, int(x1 - pad)), max(0, int(y1 - pad))
            x2, y2 = min(ww, int(x2 + pad)), min(hh, int(y2 + pad))
            cv2.rectangle(img, (int(d.x1), int(d.y1)), (int(d.x2), int(d.y2)), color, 2)
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:          # 박스가 화면 밖이면 자를 자리가 없다 — cv2.resize 가 빈 그림에서 멈춘다
                crops.append(np.zeros((180, 240, 3), np.uint8))
                continue
            crop = cv2.resize(crop, (max(1, int(crop.shape[1] * 180 / max(1, crop.shape[0]))), 180))
            cv2.putText(crop, f"#{d.tid} {d.cls} {d.conf:.2f}", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)
            crops.append(crop)
        cap.release()
        row = np.hstack([crops[0], np.full((180, 6, 3), 255, np.uint8), crops[1]])
        cv2.putText(row, f"{len(rows) + 1}", (4, 175), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        rows.append(row)
        listing.append([len(rows), video.name, b["end"], b["start"], b["gap_s"], b["dist"]])
    width = max(r.shape[1] for r in rows)
    rows = [np.hstack([r, np.zeros((180, width - r.shape[1], 3), np.uint8)]) for r in rows]
    sheet = np.vstack([np.vstack([r, np.full((4, width, 3), 64, np.uint8)]) for r in rows])
    write_jpg(out, sheet)
    with out.with_suffix(".csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row", "video", "end_tid", "start_tid", "gap_s", "dist"])
        w.writerows(listing)
    return len(rows)


def fmt(v, pct: bool = False) -> str:
    if v is None:
        return "-"
    return f"{v * 100:.1f}%" if pct else str(v)


def print_table(groups: dict[str, dict]) -> None:
    print(f"\n{'묶음':<11} {'영상':>4} {'분':>5} {'트랙':>5} {'트랙/분':>7} {'길이중앙':>7} {'<1초':>6} {'끊김':>5} {'끊김률':>6} "
          f"{'깜박':>6} {'같은차2':>6} {'정지':>4} {'추적몫':>6} {'ms/장':>6}")
    for g, a in groups.items():
        print(f"{g:<11} {a['videos']:>4} {a['minutes']:>5} {a['tracks']:>5} {fmt(a['tracks_per_min']):>7} "
              f"{fmt(a['len_median_s']):>7} {fmt(a['short_share'], True):>6} {a['breaks']:>5} {fmt(a['break_rate'], True):>6} "
              f"{fmt(a['flicker_rate'], True):>6} {a['dual_pairs']:>6} {a['still']:>4} {fmt(a['coverage'], True):>6} "
              f"{fmt(a['ms_per_frame']):>6}")
    a = groups.get("all")
    if a:
        print("\n크기별(짧은 변, 입력 크기 기준) 끊김률: " +
              "  ".join(f"{b} {fmt(v['rate'], True)} ({v['breaks']}/{v['tracks']})" for b, v in a["by_size"].items()))
        print("클래스별 끊김률 · 깜박임: " +
              "  ".join(f"{c} {fmt(v['break_rate'], True)}·{fmt(v['flicker_rate'], True)} (트랙 {v['tracks']})"
                        for c, v in a["by_class"].items()))
        if a["transitions"]:
            print("클래스가 바뀐 방향: " + "  ".join(f"{k} {v}" for k, v in a["transitions"].items()))


def main() -> None:
    ap = argparse.ArgumentParser(description="영상에 검출기 + 트래커를 돌려 트랙 끊김을 정답 없이 잰다(읽기 전용)")
    ap.add_argument("videos", nargs="+", help="영상 파일 또는 폴더(하위 폴더까지 .mp4·.mkv·.avi·.mov)")
    ap.add_argument("--config", help="설정 파일(기본 저장소의 config.yaml)")
    ap.add_argument("--weights", help="가중치(기본 설정의 model.weights — 운영 가중치)")
    ap.add_argument("--tracker", default="bytetrack", help="Ultralytics 트래커 이름(bytetrack·botsort·…) 또는 yaml 경로")
    ap.add_argument("--fps", type=float, default=30.0, help="처리할 초당 프레임(원본보다 크면 원본 그대로)")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, help="검출 문턱(기본 track() 의 0.1)")
    ap.add_argument("--buffer-sec", type=float, default=1.0, help="잃은 트랙을 기다릴 시간(초) — 처리 fps 로 바꿔 track_buffer 로")
    ap.add_argument("--device", help="기본 설정의 model.device")
    ap.add_argument("--out", default=DEFAULT_OUT, help="결과 폴더(git 밖 — 그 아래 <태그>/)")
    ap.add_argument("--tag", help="결과 폴더 이름(기본 가중치·트래커·fps·크기·버퍼)")
    ap.add_argument("--review", default=DEFAULT_REVIEW, help="ITS 클립 판정 시트(its_id·visible O/X)")
    ap.add_argument("--gap", type=float, default=2.0, help="끊김으로 볼 최대 간격(초)")
    ap.add_argument("--still", type=float, default=10.0, help="정지로 셀 최소 시간(초)")
    ap.add_argument("--max-frames", type=int, help="영상마다 이만큼만(시험용)")
    ap.add_argument("--sheet", type=int, default=0, help="끊김 후보 대조 시트에 넣을 수(0 이면 안 만든다)")
    ap.add_argument("--dedup", action="store_true",
                    help="클래스가 다른 차량 박스의 겹침을 자동 라벨링처럼(predict.class_iou) 트래커에 넣기 전에 지운다")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="트래커 설정의 다른 값(예: fuse_score=false, match_thresh=0.9) — 여러 번 줄 수 있다")
    args = ap.parse_args()
    args.sets = parse_sets(args.set)

    cfg = Config.load(args.config)
    args.device = args.device if args.device is not None else cfg.device
    weights = Path(args.weights) if args.weights else Path(cfg.weights)
    if not weights.is_file():
        raise SystemExit(f"[중단] 가중치가 없습니다: {weights}")
    videos = find_videos(args.videos)
    if not videos:
        raise SystemExit("[중단] 영상이 없습니다")
    classes = project_classes(cfg)

    from ultralytics import YOLO

    from autolabel.classmap import build_class_map

    model = YOLO(str(weights))
    cmap = build_class_map(model.names, classes, cfg.class_map)
    if not cmap:
        raise SystemExit(f"[중단] 가중치 {weights} 의 클래스와 프로젝트 클래스가 하나도 이어지지 않습니다")
    name_of = {int(m): classes[p] for m, p in cmap.items()}
    tracker_name = Path(args.tracker).stem
    tag = args.tag or f"{weights.stem}_{tracker_name}_f{args.fps:g}_s{args.imgsz}_b{args.buffer_sec:g}" + (
        f"_c{args.conf:g}" if args.conf is not None else "") + ("_dd" if args.dedup else "") + "".join(
        f"_{k}={v}" for k, v in args.sets.items())
    if why := tag_problem(tag):
        raise SystemExit(why)
    # 추적 콜백(register_tracker 가 track() 안에서 붙인다)보다 먼저 돌게 지금 붙인다 — 같은 목록의 뒤에 붙고, 다시 불러도 제자리다
    hook = {"fn": None, "group": vehicle_ids(name_of), "class_iou": plain_class_iou(cfg)}
    model.add_callback("on_predict_postprocess_end", lambda p: hook["fn"] and hook["fn"](p))
    out_dir = resolve(args.out) / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    review = read_review(resolve(args.review))
    config = {"weights": str(weights), "tracker": tracker_name, "fps": args.fps, "imgsz": args.imgsz,
              "conf": args.conf, "buffer_sec": args.buffer_sec, "gap_s": args.gap, "still_s": args.still,
              "max_frames": args.max_frames, "dedup": args.dedup,
              "class_iou": hook["class_iou"] if args.dedup else None, "tracker_set": args.sets}
    print(f"[track_eval] {tag} — 영상 {len(videos)}개, 결과 {out_dir}")

    summaries: dict[str, list[dict]] = defaultdict(list)
    items = []
    t0 = time.perf_counter()
    with (out_dir / "summary.jsonl").open("w", encoding="utf-8") as fj:
        for k, video in enumerate(videos, 1):
            try:
                dets, meta = run_video(model, name_of, video, args, out_dir, hook)
            except Undecodable as exc:
                print(f"[건너뜀] {video.name}: {exc}")
                continue
            n_frames = meta["frames"]
            s = summarize(dets, n_frames, 1 / meta["fps_proc"], meta["width"], meta["height"], args.imgsz,
                          gap_s=args.gap, still_s=args.still, raw25=meta["raw25"])
            s["ms_per_frame"] = meta["ms_per_frame"]
            group = group_of(video, review)
            write_tracks(out_dir / f"{video.stem}.csv", dets)
            fj.write(json.dumps({"video": video.name, "group": group, **meta, **compact(s)}, ensure_ascii=False) + "\n")
            summaries[group].append(s)
            items.append((video, s, group_tracks(dets), meta["stride"]))
            print(f"  [{k}/{len(videos)}] {video.name} ({group}) 프레임 {n_frames}·트랙 {s['tracks']}·끊김 {s['breaks']}·"
                  f"{meta['ms_per_frame']}ms/장")
    if not summaries:
        raise SystemExit("[중단] 잴 수 있는 영상이 없습니다 — 모두 위에서 건너뛰었습니다")
    groups ={g: aggregate(v) for g, v in sorted(summaries.items())}
    groups["all"] = aggregate([s for v in summaries.values() for s in v])
    (out_dir / "groups.json").write_text(json.dumps({"config": config, "groups": groups}, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    with (resolve(args.out) / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "tag": tag, "config": config,
                            "groups": groups}, ensure_ascii=False) + "\n")
    print_table(groups)
    if args.sheet:
        n = make_sheet(items, out_dir / "breaks_sheet.jpg", args.sheet)
        print(f"\n끊김 후보 대조 시트 {n}줄: {out_dir / 'breaks_sheet.jpg'} (목록 breaks_sheet.csv — 빨강 끝·초록 새 트랙)")
    print(f"\n{time.perf_counter() - t0:.0f}초")


if __name__ == "__main__":
    main()
