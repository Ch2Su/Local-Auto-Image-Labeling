"""result.json 의 통째·타일 박스를 이미지마다 짝지어 견준다."""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

res = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
names = res["classes"]
# tile_vs_plain 이 적은, 실제로 돈 한도. 없으면(옛 결과) '한도에 닿은 장' 은 세지 않는다 — 기본값을 여기에 따로 두면 설정과
# 어긋난다(2026-12-04 리뷰: 전에는 100 을 따로 적었고, null 이면 비교에서 멈췄다)
MAX_DET = res.get("max_det")
P, T = res["modes"]["plain"]["images"], res["modes"]["tiles"]["images"]
IMGSZ = 1280


def xyxy(b, w, h):
    return np.array([(b["cx"] - b["w"] / 2) * w, (b["cy"] - b["h"] / 2) * h,
                     (b["cx"] + b["w"] / 2) * w, (b["cy"] + b["h"] / 2) * h])


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0


def long1280(b, w, h):
    return max(b["w"] * w, b["h"] * h) * IMGSZ / max(w, h)


per_img = []
only_t, only_p, cls_change = [], [], []
cnt_p, cnt_t = Counter(), Counter()
at_cap_p = at_cap_t = 0
n_matched = 0
for k in P:
    p, t = P[k], T[k]
    w, h = p["w"], p["h"]
    bp, bt = p["boxes"], t["boxes"]
    if MAX_DET:
        at_cap_p += len(bp) >= MAX_DET
        at_cap_t += len(bt) >= MAX_DET
    for b in bp:
        cnt_p[names[b["cls"]]] += 1
    for b in bt:
        cnt_t[names[b["cls"]]] += 1
    A = [xyxy(b, w, h) for b in bp]
    B = [xyxy(b, w, h) for b in bt]
    # 같은 상자 우선(IoU 큰 것부터) 1:1 짝 — 클래스 무관 IoU>=0.5
    pairs = sorted(((iou(a, b), i, j) for i, a in enumerate(A) for j, b in enumerate(B)), reverse=True)
    ui, uj, matched = set(), set(), []
    for v, i, j in pairs:
        if v < 0.5:
            break
        if i in ui or j in uj:
            continue
        ui.add(i); uj.add(j); matched.append((i, j, v))
    n_matched += len(matched)
    for i, j, v in matched:
        if bp[i]["cls"] != bt[j]["cls"]:
            cls_change.append((k, names[bp[i]["cls"]], names[bt[j]["cls"]]))
    for j, b in enumerate(bt):
        if j not in uj:
            only_t.append({"img": k, **b, "L": long1280(b, w, h), "name": names[b["cls"]]})
    for i, b in enumerate(bp):
        if i not in ui:
            only_p.append({"img": k, **b, "L": long1280(b, w, h), "name": names[b["cls"]]})
    per_img.append((k, p["camera"], len(bp), len(bt), len(bt) - len(bp)))

if MAX_DET:
    print("이미지", len(P), f"· max_det({MAX_DET}) 닿은 장: 통째", at_cap_p, "타일", at_cap_t)
else:
    print("이미지", len(P), "· max_det 닿은 장: 결과에 한도가 적혀 있지 않아 세지 않음")
print("박스 수: 통째", sum(cnt_p.values()), "타일", sum(cnt_t.values()))
print("클래스별 (통째 → 타일):")
for c in names:
    if cnt_p[c] or cnt_t[c]:
        print(f"  {c:10s} {cnt_p[c]:5d} → {cnt_t[c]:5d}  ({cnt_t[c]-cnt_p[c]:+d})")
print("짝 지은 박스", n_matched, "· 타일에만", len(only_t), "· 통째에만", len(only_p), "· 같은 자리 클래스만 바뀜", len(cls_change))
print("타일에만 — 클래스:", Counter(b["name"] for b in only_t).most_common())
print("타일에만 — 긴 변(1280 기준) 분포:", np.percentile([b["L"] for b in only_t], [0, 25, 50, 75, 100]).round(1) if only_t else "-")
print("타일에만 — conf 분포:", np.percentile([b["conf"] for b in only_t], [0, 25, 50, 75, 100]).round(2) if only_t else "-")
print("통째에만 — 클래스:", Counter(b["name"] for b in only_p).most_common())
print("통째에만 — 긴 변 분포:", np.percentile([b["L"] for b in only_p], [0, 25, 50, 75, 100]).round(1) if only_p else "-")
print("통째에만 — conf 분포:", np.percentile([b["conf"] for b in only_p], [0, 25, 50, 75, 100]).round(2) if only_p else "-")
print("클래스 바뀜:", Counter((a, b) for _, a, b in cls_change).most_common())
by_cam = defaultdict(lambda: [0, 0, 0])
for k, cam, a, b, d in per_img:
    by_cam[cam][0] += 1; by_cam[cam][1] += a; by_cam[cam][2] += b
print("카메라별 (장, 통째, 타일):", dict(by_cam))
print("장별 박스 수 (통째, 타일):", sorted((a, b) for _, _, a, b, _ in per_img))
json.dump({"only_t": only_t, "only_p": only_p}, open(Path(sys.argv[1]).with_name("diff.json"), "w"), ensure_ascii=False)
