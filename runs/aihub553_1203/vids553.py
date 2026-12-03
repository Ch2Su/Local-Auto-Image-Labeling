"""AI Hub 553: 출동 차량 쪽 코드의 영상(rawDataID)을 Training·Validation 으로 나눠 세고 겹치는지 본다. 인자: 01.데이터 폴더"""
import collections
import json
import re
import sys
import zipfile
from pathlib import Path

WANT = {"M03", "M04", "M05", "M06", "M07", "M08", "M09", "M10", "M11", "M12", "M13", "M14", "M15", "M16", "M17", "M70",
        "M30", "M31", "M32", "M33", "M55"}
CODE = re.compile(r"/(M\d{2})_[^/]+/")


def main():
    root = Path(sys.argv[1])
    vids = collections.defaultdict(lambda: collections.defaultdict(set))
    frames = collections.defaultdict(collections.Counter)
    for zp in sorted(root.rglob("*.zip")):
        part = "T" if zp.stem.startswith("TL") else "V"
        with zipfile.ZipFile(zp) as z:
            for i in z.infolist():
                m = CODE.search("/" + i.filename)
                if not m or m.group(1) not in WANT or not i.filename.endswith(".json"):
                    continue
                d = json.loads(z.read(i).decode("utf-8-sig"))
                vid = d["rawDataInfo"]["rawDataID"]
                vids[m.group(1)][part].add(vid)
                frames[m.group(1)][vid] += 1
    for code in sorted(vids):
        t, v = vids[code]["T"], vids[code]["V"]
        # 영상 이름에서 끝의 _D/_S 를 뺀 앞부분이 같은 것 = 같은 날·같은 번호 (차 한 대로 짐작)
        stem = lambda s: {re.sub(r"_[DS]$", "", x) for x in s}
        fc = sorted(frames[code].values())
        print(f"{code}: 영상 T {len(t)} · V {len(v)} · 겹침 {len(t & v)} · 앞부분(끝 D/S 뺌) T {len(stem(t))} · V {len(stem(v))} · 겹침 {len(stem(t) & stem(v))}"
              f" · 영상당 장 수 {fc[0]}–{fc[-1]} (중앙 {fc[len(fc) // 2]}) · 예 {sorted(t)[:2]} {sorted(v)[:1]}")


if __name__ == "__main__":
    main()
