"""AI Hub 553 크롭 폴더(build_553_crops.py)를 차 한 대씩 사람이 보고 클래스를 바꾸게 한다 (2026-12-03 — 트럭으로 넣은 차 가운데
우리 기준으로는 pickup 인 것이 있어, 사용자 '제가 보고 바꾸면 되니까 넣어도 되겠습니다').

1. (기본) 차마다 한 줄(번호 · 차 키 · 크롭 5장)의 검토 시트 `sheets/review_<클래스>_<쪽>.jpg` 와 `vehicles.csv`(번호 · 차 키 · 코드 ·
   차종 · 지금 클래스 · 크롭 수 · `new_cls` 빈칸)를 그 폴더에 쓴다. **시트는 사람이 본다 — Claude 는 열지 않는다(AI Hub 그림).**
   vehicles.csv 가 이미 있으면 적어 둔 new_cls 를 차 키로 이어 받는다. 번호는 처음 클래스 · 차 키 순이라 고친 뒤에도 그대로다.
2. `--apply` — vehicles.csv 의 new_cls 를 manifest.csv 의 cls 에 넣는다(그 차의 크롭 전부). 값은 car · pickup · truck · bus · responder,
   또는 skip(학습에서 뺀다 — train_refiner 는 고른 클래스가 아닌 행을 읽지 않는다). 처음 고치기 전의 manifest 를 `manifest.orig.csv` 로
   남기고 **늘 그 원본에서 다시 적용한다** — 여러 번 돌려도 같고, 빈칸으로 되돌리면 원래 클래스다. 바꾼 목록은 crops_info.json 의
   `relabel`. 크롭 파일은 옮기지 않는다 — 클래스는 manifest 의 cls 칸이 정한다(`crops/<폴더>` 는 처음 클래스).

build_553_crops.py --apply 로 폴더를 다시 만들면 manifest · sheets 가 새로 써진다. vehicles.csv 는 남으니 이 도구의 --apply 를 다시
돌리면 되고, 그때 옛 manifest.orig.csv 는 crops_info 의 made_at 이 달라진 것을 보고 새 manifest 로 바꾼다.
`_resp` 사본(responder 만 거른 폴더)은 따로다 — 거기에는 적용하지 않는다.

  .venv\\Scripts\\python.exe -I runs\\aihub553_1203\\review_553.py C:\\datasets\\aihub553_crops_20261203 [--apply]
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CLASSES = ("car", "pickup", "truck", "bus", "responder")  # tools/build_vehicle_crops.py 의 VEHICLES 와 같다
KIND = {"M14": "구급차", "M32": "소방차", "M12": "고가사다리소방차", "M04": "구난차 붐", "M05": "구난차 줄렉카", "M06": "구난차 언더리프트",
        "M08": "구난차 잭리프트", "M30": "노면청소차", "M31": "살수차", "M33": "제설차", "M13": "오가크레인"}
TOOL = "build_553_crops"
VCOLS = ["no", "group", "code", "kind", "cls", "n", "new_cls"]


def read_csv(p: Path) -> tuple[list[str], list[dict]]:
    with open(p, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        return list(rd.fieldnames or []), list(rd)


def write_csv(p: Path, cols: list[str], rows: list[dict], bom: bool = False) -> None:
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(p)


def base_manifest(out: Path, info: dict) -> Path:
    """고치기 전의 manifest — 이 폴더가 그 뒤 다시 만들어졌으면(made_at 이 다르면) 지금 manifest 가 원본이다."""
    orig = out / "manifest.orig.csv"
    if orig.is_file() and info.get("relabel_base") == info.get("made_at"):
        return orig
    return out / "manifest.csv"


def vehicles(rows: list[dict]) -> list[dict]:
    by = collections.OrderedDict()
    for r in sorted(rows, key=lambda r: (CLASSES.index(r["cls"]) if r["cls"] in CLASSES else 99, r["group"])):
        by.setdefault(r["group"], []).append(r)
    out = []
    for i, (g, rs) in enumerate(by.items(), 1):
        code = rs[0]["origin"].split(":")[1]
        out.append({"no": i, "group": g, "code": code, "kind": KIND.get(code, ""), "cls": rs[0]["cls"], "n": len(rs), "new_cls": "",
                    "_rows": rs})
    return out


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # FreeType 가 없는 Pillow
        return ImageFont.load_default()


def write_sheets(out: Path, vs: list[dict], per_page: int = 25, tile: int = 170, label: int = 250) -> list[Path]:
    big, small = font(40), font(18)
    paths = []
    for cls in CLASSES:
        mine = [v for v in vs if v["cls"] == cls]
        for p0 in range(0, len(mine), per_page):
            page = mine[p0:p0 + per_page]
            ncol = max(len(v["_rows"]) for v in page)
            sheet = Image.new("RGB", (label + ncol * tile, len(page) * tile), (40, 40, 40))
            dr = ImageDraw.Draw(sheet)
            for i, v in enumerate(page):
                y = i * tile
                if i:
                    dr.line((0, y, sheet.width, y), fill=(90, 90, 90), width=2)
                dr.text((10, y + 12), str(v["no"]), fill=(255, 255, 0), font=big)
                dr.text((10, y + 70), v["group"], fill=(255, 255, 255), font=small)
                dr.text((10, y + 96), v["cls"], fill=(180, 180, 180), font=small)
                for j, r in enumerate(v["_rows"]):
                    with Image.open(out / r["crop"]) as im:
                        im = im.convert("RGB")
                        im.thumbnail((tile - 6, tile - 6))
                    sheet.paste(im, (label + j * tile + 3, y + 3))
            p = out / "sheets" / f"review_{cls}_{p0 // per_page + 1}.jpg"
            p.parent.mkdir(exist_ok=True)
            sheet.save(p, quality=88)
            paths.append(p)
    return paths


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path, help="build_553_crops.py 가 만든 폴더")
    ap.add_argument("--apply", action="store_true", help="vehicles.csv 의 new_cls 를 manifest.csv 에 넣는다")
    args = ap.parse_args()
    out = args.out.resolve()
    info_p = out / "crops_info.json"
    info = json.loads(info_p.read_text(encoding="utf-8")) if info_p.is_file() else {}
    if info.get("tool") != TOOL or info.get("filtered_from"):
        raise SystemExit(f"[중단] {out} 는 build_553_crops.py 가 만든 원래 폴더가 아닙니다(거른 사본에는 적용하지 않는다)")
    cols, base = read_csv(base_manifest(out, info))
    vs = vehicles(base)
    vpath = out / "vehicles.csv"
    if vpath.is_file():
        _, old = read_csv(vpath)
        keep = {r["group"]: (r.get("new_cls") or "").strip().lower() for r in old}
        unknown = sorted(set(keep) - {v["group"] for v in vs})
        if unknown:
            raise SystemExit(f"[중단] vehicles.csv 에 이 폴더에 없는 차 키가 있습니다: {unknown[:5]}")
        for v in vs:
            v["new_cls"] = keep.get(v["group"], "")

    if not args.apply:
        write_csv(vpath, VCOLS, [{k: v[k] for k in VCOLS} for v in vs], bom=True)
        for p in write_sheets(out, vs):
            print("시트(사람이 본다):", p)
        cnt = collections.Counter(v["cls"] for v in vs)
        print(f"차 {len(vs)}대 {dict(cnt)} — 번호는 {vpath} 와 같다. 바꿀 차의 new_cls 에 클래스(또는 skip)를 적고 --apply")
        return 0

    bad = [(v["no"], v["new_cls"]) for v in vs if v["new_cls"] and v["new_cls"] not in CLASSES + ("skip",)]
    if bad:
        raise SystemExit(f"[중단] new_cls 는 {', '.join(CLASSES)} 또는 skip — 틀린 것: {bad}")
    change = {v["group"]: v["new_cls"] for v in vs if v["new_cls"] and v["new_cls"] != v["cls"]}
    orig = out / "manifest.orig.csv"
    if base_manifest(out, info) != orig:
        shutil.copy2(out / "manifest.csv", orig)
        info["relabel_base"] = info.get("made_at")
    rows = []
    for r in base:
        r = dict(r)
        r["cls"] = change.get(r["group"], r["cls"])
        rows.append(r)
    write_csv(out / "manifest.csv", cols, rows)
    info["relabel"] = {g: {"from": next(v["cls"] for v in vs if v["group"] == g), "to": c} for g, c in sorted(change.items())}
    info_p.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    moved = collections.Counter((info["relabel"][g]["from"], c) for g, c in change.items())
    print(f"바꾼 차 {len(change)}대 {dict((f'{a}→{b}', n) for (a, b), n in moved.items())} · 크롭 클래스 이제 "
          f"{dict(collections.Counter(r['cls'] for r in rows))} (원본 {orig.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
