"""AI Hub 553 원천 zip(TS##)을 받은 뒤 확인한다 — 그림은 열지 않는다(AI Hub 규칙: Claude 는 그림을 보지 않는다).

  목차: zip 이 열리는지(끝의 목차가 온전한지) · 항목 이름이 이상하지 않은지(절대경로·`..`) · 같은 번호 TL## 의 라벨 json 과
        이름(확장자 뺀 것)이 하나씩 맞는지 · 차종 폴더(M##)별 장 수.
  --crc: 모든 항목을 끝까지 읽어 CRC 를 견준다(`ZipFile.testzip`) — 받다 깨진 곳을 찾는 유일한 길이라 오래 걸린다(zip 하나 30GB).

받은 파일이라 `python -I` 로 돌릴 것. 인자: 01.데이터 폴더, TS 번호들(예: 14 24 25 27 31), [--crc]
"""
import collections
import re
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

CODE = re.compile(r"(?:^|/)(M\d{2})_[^/]+/")


def stems(names, ext):
    out = {}
    for n in names:
        if n.lower().endswith(ext):
            m = CODE.search(n)
            out[PurePosixPath(n).stem] = m.group(1) if m else "?"
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    crc = "--crc" in sys.argv
    root, nums = Path(args[0]), [f"{int(x):02d}" for x in args[1:]]
    for num in nums:
        ts = next(root.rglob(f"TS{num}.zip"), None)
        tl = next(root.rglob(f"TL{num}.zip"), None)
        if ts is None:
            print(f"TS{num}: 없음")
            continue
        try:
            z = zipfile.ZipFile(ts)
        except zipfile.BadZipFile as e:
            print(f"TS{num}: zip 으로 안 열림 — {e} (끝까지 받지 못했을 수 있다)")
            continue
        with z:
            infos = z.infolist()
            names = [i.filename for i in infos if not i.is_dir()]
            bad = [n for n in names if n.startswith("/") or ".." in PurePosixPath(n).parts or ":" in n]
            ext = collections.Counter(PurePosixPath(n).suffix.lower() for n in names)
            img = stems(names, ".jpg")
            dup = len([n for n in names if n.lower().endswith(".jpg")]) - len(img)
            raw = sum(i.file_size for i in infos)
            print(f"TS{num}: {ts.stat().st_size / 2**30:.2f} GiB · 항목 {len(names)} · 확장자 {dict(ext)} · 푼 크기 {raw / 2**30:.2f} GiB"
                  f" · 이상한 이름 {len(bad)} · 같은 이름 겹침 {dup}")
            if tl:
                with zipfile.ZipFile(tl) as lz:
                    lab = stems(lz.namelist(), ".json")
                only_img, only_lab = img.keys() - lab.keys(), lab.keys() - img.keys()
                per = collections.Counter(img.values())
                per_lab = collections.Counter(lab.values())
                print(f"  라벨 TL{num} {len(lab)} · 그림만 있음 {len(only_img)} · 라벨만 있음 {len(only_lab)}"
                      f" · 차종별 그림/라벨 {', '.join(f'{c} {per[c]}/{per_lab[c]}' for c in sorted(per | per_lab))}")
                for name, s in (("그림만", only_img), ("라벨만", only_lab)):
                    if s:
                        print(f"    {name} 예: {sorted(s)[:3]}")
            else:
                print(f"  TL{num}.zip 없음 — 라벨과 못 맞춤")
            if crc:
                t = time.time()
                try:
                    first_bad = z.testzip()
                    msg = "모두 맞음" if first_bad is None else "깨짐 — 처음 깨진 항목 " + first_bad
                except Exception as e:  # 로컬 헤더가 깨지면 testzip 이 예외를 낸다
                    msg = f"읽다가 멈춤 — {type(e).__name__}: {e}"
                print(f"  CRC: {msg} ({time.time() - t:.0f}초)")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
