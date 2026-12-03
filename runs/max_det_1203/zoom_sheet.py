"""확대 대조 시트: 칸마다 대상 박스(빨강) + 그 둘레의 통째 박스(파랑 얇게) + 타일 모드 박스(초록 얇게).
kind=new  : 타일에서만 새로 나온 박스(빨강) — 통째(파랑)에 같은 사람이 없는지 본다
kind=lost : 타일 모드에서 빠진 통째 박스(빨강) — 그 자리의 타일 모드 박스(초록)가 같은 사람인지(중복 정리) 옆 사람인지(잘못 지움) 본다
"""
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

d = Path(sys.argv[1]); kind = sys.argv[2]; start = int(sys.argv[3]); n = int(sys.argv[4])
res = json.loads((d / "result.json").read_text(encoding="utf-8"))
sp = json.loads((d / "split.json").read_text(encoding="utf-8"))
P, T = res["modes"]["plain"]["images"], res["modes"]["tiles"]["images"]
items = sp["new_t" if kind == "new" else "lost_p"]
random.Random(1).shuffle(items)
items = items[start:start + n]


def xy(b, w, h):
    return [(b["cx"] - b["w"] / 2) * w, (b["cy"] - b["h"] / 2) * h, (b["cx"] + b["w"] / 2) * w, (b["cy"] + b["h"] / 2) * h]


cell, cols = 260, 6
cache, tiles = {}, []
for k, b in enumerate(items):
    im_meta = P[b["img"]]
    w, h = im_meta["w"], im_meta["h"]
    if im_meta["path"] not in cache:
        cache[im_meta["path"]] = ImageOps.exif_transpose(Image.open(im_meta["path"])).convert("RGB")
    im = cache[im_meta["path"]]
    x1, y1, x2, y2 = xy(b, w, h)
    side = max(x2 - x1, y2 - y1) * 2.2 + 16
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    bx = (cx - side / 2, cy - side / 2)
    crop = im.crop((int(bx[0]), int(bx[1]), int(bx[0] + side), int(bx[1] + side))).resize((cell, cell), Image.LANCZOS)
    s = cell / int(side)
    dr = ImageDraw.Draw(crop)

    def rect(c, col, wd):
        dr.rectangle([(c[0] - int(bx[0])) * s, (c[1] - int(bx[1])) * s, (c[2] - int(bx[0])) * s, (c[3] - int(bx[1])) * s],
                     outline=col, width=wd)
    for o in P[b["img"]]["boxes"]:
        rect(xy(o, w, h), (60, 140, 255), 1)
    for o in T[b["img"]]["boxes"]:
        c = xy(o, w, h)
        rect([c[0] + 1, c[1] + 1, c[2] - 1, c[3] - 1], (40, 220, 80), 1)
    rect([x1 - 2, y1 - 2, x2 + 2, y2 + 2], (255, 30, 30), 2)
    dr.rectangle([0, 0, cell, 14], fill=(0, 0, 0))
    dr.text((2, 1), f"{start + k} {b['name'][:6]} {b['conf']:.2f} L{b['L']:.0f} #{b['img']}", fill=(255, 255, 0))
    tiles.append(crop)
rows = (len(tiles) + cols - 1) // cols
out = Image.new("RGB", (cols * cell, rows * cell), (40, 40, 40))
for k, t in enumerate(tiles):
    out.paste(t, ((k % cols) * cell, (k // cols) * cell))
p = d / f"zoom_{kind}_{start:03d}.jpg"
out.save(p, quality=92)
print(p)
