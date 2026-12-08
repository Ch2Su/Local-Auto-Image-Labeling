"""AI Hub 553 라벨 zip 을 풀지 않고 차종 코드(M##)별로 센다 — 그림은 없다(라벨만 받았다).
장 수 · 영상(rawDataID) 수 · 주행/정지 · 장당 bbox 수 · bbox 긴 변 · 해상도 · 어느 zip. 인자: 01.데이터 폴더, 출력 tsv
2026-12-03 에 돌린 결과가 옆의 count553.tsv 다(docs/provenance-surveys.md '라벨 36개를 받아 셌다'). 받은 파일이라 `python -I` 로 돌릴 것."""
import collections
import json
import re
import statistics
import sys
import zipfile
from pathlib import Path

CODE = re.compile(r"/(M\d{2})_([^/]+)/")


def load(raw):
    for enc in ("utf-8-sig", "cp949"):
        try:
            return json.loads(raw.decode(enc))
        except Exception:
            pass
    return None


def main():
    root, out = Path(sys.argv[1]), Path(sys.argv[2])
    st = collections.defaultdict(lambda: {
        "name": "", "zips": collections.Counter(), "vids": set(), "cond": collections.Counter(),
        "nbox": collections.Counter(), "ncub": collections.Counter(), "long": [], "short": [], "res": collections.Counter(),
        "frac": [], "bad": 0, "keys": collections.Counter(), "idform": collections.Counter()})
    raw_keys = collections.Counter(); obj_keys = collections.Counter()
    for zp in sorted(root.rglob("*.zip")):
        with zipfile.ZipFile(zp) as z:
            for i in z.infolist():
                if i.is_dir() or not i.filename.lower().endswith(".json"):
                    continue
                m = CODE.search("/" + i.filename)
                code = m.group(1) if m else "?"
                s = st[code]
                s["name"] = m.group(2) if m else "?"
                s["zips"][zp.stem] += 1
                d = load(z.read(i))
                if not d:
                    s["bad"] += 1
                    continue
                r = d.get("rawDataInfo", {})
                raw_keys.update(r.keys())
                vid = r.get("rawDataID", "")
                s["vids"].add(vid)
                s["idform"][re.sub(r"\d", "9", vid)] += 1
                s["cond"][r.get("condition")] += 1
                s["res"][r.get("resolution")] += 1
                W, H = 1920, 1080
                try:
                    W, H = (int(v) for v in str(r.get("resolution")).split("*"))
                except Exception:
                    pass
                objs = (d.get("learningDataInfo") or {}).get("objects") or []
                nb = nc = 0
                for o in objs:
                    obj_keys.update(o.keys())
                    a = o.get("annotation")
                    if a == "bbox":
                        nb += 1
                        w, h = float(o.get("width", 0)), float(o.get("height", 0))
                        s["long"].append(max(w, h)); s["short"].append(min(w, h))
                        s["frac"].append(w * h / (W * H))
                    elif a == "cuboid":
                        nc += 1
                    s["keys"][a] += 1
                s["nbox"][nb] += 1
                s["ncub"][nc] += 1
    rows = []
    for code in sorted(st):
        s = st[code]
        q = lambda xs, p: round(statistics.quantiles(xs, n=20)[p], 0) if len(xs) >= 20 else None
        rows.append([code, s["name"], ",".join(f"{k}:{v}" for k, v in sorted(s["zips"].items())), sum(s["zips"].values()),
                     len(s["vids"]), dict(s["cond"]), dict(sorted(s["nbox"].items())), dict(sorted(s["ncub"].items())),
                     round(statistics.median(s["long"]), 0) if s["long"] else None, q(s["long"], 0), q(s["long"], 18),
                     round(statistics.median(s["frac"]), 3) if s["frac"] else None, dict(s["res"]), s["bad"],
                     dict(s["idform"].most_common(3))])
    hdr = ["code", "name", "zips", "json", "videos", "condition", "bbox_per_img", "cuboid_per_img", "long_med",
           "long_p5", "long_p95", "area_frac_med", "resolution", "unreadable", "id_forms"]
    with open(out, "w", encoding="utf-8") as f:
        f.write("\t".join(hdr) + "\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    print("rawDataInfo 키:", dict(raw_keys))
    print("object 키:", dict(obj_keys))
    for r in rows:
        print(" | ".join(str(x) for x in r))


if __name__ == "__main__":
    main()
