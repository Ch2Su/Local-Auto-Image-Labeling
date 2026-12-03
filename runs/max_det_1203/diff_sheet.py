"""diff.json 의 타일에만·통째에만 박스를 (1) 짝(IoU 0.3 이상 — 같은 물체를 다른 박스로) (2) 혼자(새로 찾음/빠짐)로 가르고,
혼자인 박스의 크롭 시트를 만든다(번호 붙임). 시트: <dir>/sheet_new_tile_*.jpg, sheet_lost_plain_*.jpg"""
import json
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

d = Path(sys.argv[1])
res = json.loads((d / "result.json").read_text(encoding="utf-8"))
diff = json.loads((d / "diff.json").read_text(encoding="utf-8"))
P = res["modes"]["plain"]["images"]


def xyxy(b, w, h):
    return np.array([(b["cx"] - b["w"] / 2) * w, (b["cy"] - b["h"] / 2) * h,
                     (b["cx"] + b["w"] / 2) * w, (b["cy"] + b["h"] / 2) * h])


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0


ot, op = diff["only_t"], diff["only_p"]
for lst in (ot, op):
    for b in lst:
        w, h = P[b["img"]]["w"], P[b["img"]]["h"]
        b["xy"] = xyxy(b, w, h)
swap_t, swap_p = set(), set()
for i, a in enumerate(op):
    for j, b in enumerate(ot):
        if a["img"] == b["img"] and iou(a["xy"], b["xy"]) >= 0.3:
            swap_p.add(i); swap_t.add(j)
new_t = [b for j, b in enumerate(ot) if j not in swap_t]
lost_p = [b for i, b in enumerate(op) if i not in swap_p]
print(f"타일에만 {len(ot)} = 같은 물체 다른 박스 {len(swap_t)} + 새로 찾음 {len(new_t)}")
print(f"통째에만 {len(op)} = 같은 물체 다른 박스 {len(swap_p)} + 타일 모드에서 빠짐 {len(lost_p)}")
print("새로 찾음 클래스:", Counter(b["name"] for b in new_t).most_common(),
      "conf 중앙", round(float(np.median([b["conf"] for b in new_t])), 2) if new_t else "-",
      "긴 변 중앙", round(float(np.median([b["L"] for b in new_t])), 1) if new_t else "-")
print("빠짐 클래스:", Counter(b["name"] for b in lost_p).most_common(),
      "conf 중앙", round(float(np.median([b["conf"] for b in lost_p])), 2) if lost_p else "-",
      "긴 변 중앙", round(float(np.median([b["L"] for b in lost_p])), 1) if lost_p else "-")
print("새로 찾음 conf 구간:", Counter(min(int(b["conf"] * 10), 9) / 10 for b in new_t).most_common())


def sheet(items, tag, n=60, cell=160, cols=10):
    random.Random(0).shuffle(items)
    items = items[:n]
    cache = {}
    tiles = []
    for k, b in enumerate(items):
        path = P[b["img"]]["path"]
        if path not in cache:
            cache[path] = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        im = cache[path]
        x1, y1, x2, y2 = b["xy"]
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        side = max(x2 - x1, y2 - y1) * 3.0 + 24
        box = (int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2))
        crop = im.crop(box).resize((cell, cell), Image.LANCZOS)
        s = cell / side
        dr = ImageDraw.Draw(crop)
        dr.rectangle([(x1 - box[0]) * s, (y1 - box[1]) * s, (x2 - box[0]) * s, (y2 - box[1]) * s], outline=(255, 40, 40), width=2)
        dr.rectangle([0, 0, cell, 14], fill=(0, 0, 0))
        dr.text((2, 1), f"{k} {b['name'][:6]} {b['conf']:.2f} L{b['L']:.0f}", fill=(255, 255, 0))
        tiles.append(crop)
        b["sheet_no"] = k
    rows = (len(tiles) + cols - 1) // cols
    out = Image.new("RGB", (cols * cell, rows * cell), (40, 40, 40))
    for k, t in enumerate(tiles):
        out.paste(t, ((k % cols) * cell, (k // cols) * cell))
    p = d / f"sheet_{tag}.jpg"
    out.save(p, quality=90)
    print("시트", p, len(tiles), "칸")
    return items


sheet(new_t, "new_tile")
sheet(lost_p, "lost_plain")
json.dump({"new_t": [{k: v for k, v in b.items() if k != "xy"} for b in new_t],
           "lost_p": [{k: v for k, v in b.items() if k != "xy"} for b in lost_p]},
          open(d / "split.json", "w"), ensure_ascii=False)
