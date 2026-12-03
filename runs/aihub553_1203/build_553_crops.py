"""AI Hub 553(주행 차량 관점의 특수 차량 형상)의 주인공 차 박스를 잘라 VehicleRefiner 의 '학습에만 더할 크롭' 폴더를 만든다
(2026-12-03, 사용자 '진행해 주세요' — 계획은 docs/experiments.md 'AI Hub 553 크롭을 학습에 더하기').

쓰는 곳: `tools/train_refiner.py --extra <이 폴더>` — 모든 fold 의 학습에만 들고 평가(OOF)에는 안 든다. 꼴은 build_vehicle_crops.py 와
같다(`crops/<클래스>/<이름>.jpg`·`manifest.csv`·`crops_info.json`).

**고르는 것 (돌리기 전에 정한 값).**
- 클래스: responder ← 구급차 M14 · 소방차 M32 · 고가사다리소방차 M12 · 구난차 M04·M05·M06·M08(렉카). truck ← 노면청소차 M30 · 살수차
  M31 · 제설차 M33 · 오가크레인 M13(작업등 단 트럭 — 'responder 가 아닌 예'). 뺀 것: 플랫베드 구난차 M07(차를 싣지 않았으면 우리
  기준으로 truck 일 수 있다), 장의차 M15·헌혈차 M16·보도용차 M17·캠핑카 M70(car·bus·truck 이 애매).
- 차 한 대(영상 이름의 날짜 + 앞 번호 — 소개 페이지의 대수와 맞는다)에 `--per-vehicle`(5)장, 그 차의 프레임을 이름순(영상·프레임
  번호 순 — 차를 한 바퀴 도는 순서)으로 늘어놓고 고르게 띄운 자리에서 고른다(각도를 고루 — 영상 앞쪽만 잡지 않게).
- 박스(라벨의 bbox — 장마다 하나)를 사방으로 `--pad`(15% — 우리 크롭과 같다) 넓혀 그림 안으로 자른다.
- **크기를 우리 크롭에 맞춘다**: 그 클래스의 우리 크롭(`--ref-crops` 의 manifest — 크기만 읽는다) 박스 긴 변에서 하나를 뽑아, 553 박스의
  긴 변이 그보다 크면 그 크기가 되게 그림째 줄인다(BOX 필터 — 키우지는 않는다). 줄인 뒤 JPEG 품질 `--jpeg-lo`–`--jpeg-hi`(50–80)로 한 번
  눌렀다 풀어 CCTV 의 압축 흔적을 흉내 내고, 크롭 파일은 품질 95 로 쓴다(우리 크롭과 같게).

**지킬 것.** AI Hub 그림이다 — 이 폴더를 git·Runpod·Roboflow 로 옮기지 말 것(`local_only=1`). **Claude 는 크롭·시트를 열지 않는다**
(`--sheet` 의 대조 시트는 사람이 본다). 받은 파일을 읽으니 `python -I` 로 돌린다. 원천 zip 은 풀지 않고 고른 항목만 읽는다.

  .venv\\Scripts\\python.exe -I runs\\aihub553_1203\\build_553_crops.py "E:\\datasets\\090.…\\01.데이터" C:\\datasets\\aihub553_crops_20261203 \\
      --ref-crops C:\\datasets\\vehicle_crops_20261128 [--sheet] [--apply]
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import random
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from PIL import Image, ImageDraw, ImageOps

MAP = {"M14": "responder", "M32": "responder", "M12": "responder", "M04": "responder", "M05": "responder", "M06": "responder",
       "M08": "responder", "M30": "truck", "M31": "truck", "M33": "truck", "M13": "truck"}
ZIPS = ("14", "24", "25", "27", "31")
MARKER = "crops_info.json"
TOOL = "build_553_crops"
MANI = ["crop", "image_id", "box_idx", "cls", "camera", "local_only", "group", "fold", "split_ref", "db_split", "domain",
        "captured_at", "origin", "img_w", "img_h", "x1", "y1", "x2", "y2", "long_px", "short_px", "edge",
        "crop_x1", "crop_y1", "crop_x2", "crop_y2"]
CODE = re.compile(r"(?:^|/)(M\d{2})_[^/]+/")
VID = re.compile(r"^P_(\d{6})_[A-Z]_\d{2}_(M\d{2})_(\d{2})_(\d{2})_([DS])_(\d+)$")


def read_labels(root: Path) -> dict[str, list[dict]]:
    """TL 다섯에서 고를 코드의 프레임 — {차: [{stem, code, box, date, cond}…]} (이름순)."""
    by_vehicle = collections.defaultdict(list)
    for num in ZIPS:
        tl = next(root.rglob(f"TL{num}.zip"))
        with zipfile.ZipFile(tl) as z:
            for n in z.namelist():
                m = CODE.search(n)
                if not m or m.group(1) not in MAP or not n.endswith(".json"):
                    continue
                stem = PurePosixPath(n).stem
                v = VID.match(stem)
                if not v:
                    raise SystemExit(f"[중단] 이름 꼴이 다릅니다: {n}")
                d = json.loads(z.read(n).decode("utf-8-sig"))
                boxes = [o for o in d["learningDataInfo"]["objects"] if o.get("annotation") == "bbox"]
                if len(boxes) != 1:
                    continue                                    # 장마다 하나가 아닌 19장(그중 M05 2장)은 쓰지 않는다
                b = boxes[0]
                date, code, a = v.group(1), v.group(2), v.group(3)
                by_vehicle[f"{code}-{date}-{a}"].append({
                    "stem": stem, "code": code, "zip": num, "res": d["rawDataInfo"].get("resolution"),
                    "box": (float(b["left"]), float(b["top"]), float(b["left"]) + float(b["width"]), float(b["top"]) + float(b["height"])),
                    "date": d["rawDataInfo"].get("date"), "cond": d["rawDataInfo"].get("condition")})
    for v in by_vehicle.values():
        v.sort(key=lambda r: r["stem"])
    return by_vehicle


def spread(n: int, k: int) -> list[int]:
    """0…n-1 에서 고르게 띄운 k 개(n < k 면 전부)."""
    if n <= k:
        return list(range(n))
    return sorted({int((i + 0.5) * n / k) for i in range(k)})


def ref_sizes(ref: Path) -> dict[str, list[float]]:
    out = collections.defaultdict(list)
    with open(ref / "manifest.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out[r["cls"]].append(float(r["long_px"]))
    return out


def make_crop(raw: bytes, box, target_long: float, pad: float, quality: int):
    """그림째 줄이고(키우지 않음) JPEG 로 한 번 누른 뒤 박스를 넓혀 자른다 — (크롭, 줄인 그림 크기, 줄인 박스, 자른 사각형, 가장자리)."""
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
    W, H = im.size
    x1, y1, x2, y2 = box
    f = min(1.0, target_long / max(x2 - x1, y2 - y1))
    if f < 1.0:
        im = im.resize((max(1, round(W * f)), max(1, round(H * f))), Image.Resampling.BOX)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    with Image.open(buf) as j:
        im = j.convert("RGB")
    w, h = im.size
    x1, y1, x2, y2 = x1 * w / W, y1 * h / H, x2 * w / W, y2 * h / H
    bw, bh = x2 - x1, y2 - y1
    a, t = max(0, int(x1 - pad * bw)), max(0, int(y1 - pad * bh))
    c, d = min(w, int(x2 + pad * bw + 0.999)), min(h, int(y2 + pad * bh + 0.999))
    edge = int(a == 0 or t == 0 or c == w or d == h)
    return im.crop((a, t, c, d)), (w, h), (x1, y1, x2, y2), (a, t, c, d), edge, (W, H)


def write_sheet(out: Path, rows: list[dict], cls: str, n: int = 120, tile: int = 160) -> Path:
    pick = [r for r in rows if r["cls"] == cls][:n]
    cols = 12
    sheet = Image.new("RGB", (cols * tile, ((len(pick) + cols - 1) // cols) * (tile + 14)), (40, 40, 40))
    dr = ImageDraw.Draw(sheet)
    for i, r in enumerate(pick):
        with Image.open(out / r["crop"]) as im:
            im = im.convert("RGB")
            im.thumbnail((tile - 4, tile - 4))
        x, y = (i % cols) * tile, (i // cols) * (tile + 14)
        sheet.paste(im, (x + 2, y + 2))
        dr.text((x + 3, y + tile), f"{r['group']} {int(r['long_px'])}px", fill=(255, 255, 0))
    p = out / "sheets" / f"{cls}.jpg"
    p.parent.mkdir(exist_ok=True)
    sheet.save(p, quality=85)
    return p


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("root", type=Path, help="01.데이터 폴더(TL·TS zip 이 그 아래에)")
    ap.add_argument("out", type=Path)
    ap.add_argument("--ref-crops", type=Path, required=True, help="크기를 맞출 우리 크롭 세트(manifest 의 long_px 만 읽는다)")
    ap.add_argument("--per-vehicle", type=int, default=5)
    ap.add_argument("--pad", type=float, default=0.15)
    ap.add_argument("--jpeg-lo", type=int, default=50)
    ap.add_argument("--jpeg-hi", type=int, default=80)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sheet", action="store_true", help="클래스마다 대조 시트(사람이 본다 — Claude 는 열지 않는다)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    sizes = ref_sizes(args.ref_crops)
    vehicles = read_labels(args.root)
    plan = []
    for vid in sorted(vehicles):
        frames = vehicles[vid]
        for i in spread(len(frames), args.per_vehicle):
            plan.append((vid, frames[i]))
    cnt = collections.Counter(MAP[f["code"]] for _, f in plan)
    per_code = collections.Counter(f["code"] for _, f in plan)
    nveh = collections.Counter(MAP[v.split("-")[0]] for v in vehicles)
    print(f"차 {len(vehicles)}대({dict(nveh)}) · 고를 크롭 {len(plan)}개({dict(cnt)}) · 코드별 {dict(sorted(per_code.items()))}")
    print(f"크기를 맞출 우리 박스 긴 변: " + ", ".join(f"{c} {len(sizes[c])}개 중앙 {sorted(sizes[c])[len(sizes[c]) // 2]:.0f}px"
                                               for c in sorted(set(MAP.values()))))
    if not args.apply:
        print("보기만 — --apply 로 쓴다")
        return 0

    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        info = out / MARKER
        if not info.is_file() or json.loads(info.read_text(encoding="utf-8")).get("tool") != TOOL:
            raise SystemExit(f"[중단] {out} 는 이 도구가 만든 폴더가 아닙니다")
        for sub in ("crops", "sheets"):
            shutil.rmtree(out / sub, ignore_errors=True)
    (out / "crops").mkdir(parents=True, exist_ok=True)
    srcs = {num: zipfile.ZipFile(next(args.root.rglob(f"TS{num}.zip"))) for num in ZIPS}
    names = {num: {PurePosixPath(n).stem: n for n in z.namelist()} for num, z in srcs.items()}
    rows, skipped = [], collections.Counter()
    for k, (vid, f) in enumerate(plan):
        cls = MAP[f["code"]]
        name = names[f["zip"]].get(f["stem"])
        if name is None:
            skipped["원천에 없음"] += 1
            continue
        target = rng.choice(sizes[cls])
        crop, (w, h), (x1, y1, x2, y2), (a, t, c, d), edge, (W, H) = make_crop(
            srcs[f["zip"]].read(name), f["box"], target, args.pad, rng.randint(args.jpeg_lo, args.jpeg_hi))
        if (W, H) != (1920, 1080):
            skipped[f"그림 크기 {W}×{H}"] += 1
            continue
        rel = f"crops/{cls}/{f['stem']}.jpg"
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        crop.save(out / rel, quality=95)
        rows.append({"crop": rel, "image_id": 900_000_000 + k, "box_idx": 0, "cls": cls, "camera": f"ah-553-{vid}", "local_only": 1,
                     "group": vid, "fold": "extra", "split_ref": "", "db_split": "", "domain": "aihub553",
                     "captured_at": f["date"] or "", "origin": f"aihub553:{f['code']}:{f['cond']}", "img_w": w, "img_h": h,
                     "x1": round(x1, 2), "y1": round(y1, 2), "x2": round(x2, 2), "y2": round(y2, 2),
                     "long_px": round(max(x2 - x1, y2 - y1), 1), "short_px": round(min(x2 - x1, y2 - y1), 1), "edge": edge,
                     "crop_x1": a, "crop_y1": t, "crop_x2": c, "crop_y2": d})
    for z in srcs.values():
        z.close()
    with open(out / "manifest.csv", "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=MANI)
        wr.writeheader()
        wr.writerows(rows)
    info = {"tool": TOOL, "pad": args.pad, "made_at": datetime.now().isoformat(timespec="seconds"), "map": MAP,
            "per_vehicle": args.per_vehicle, "jpeg": [args.jpeg_lo, args.jpeg_hi], "seed": args.seed,
            "ref_crops": str(args.ref_crops), "n": len(rows), "skipped": dict(skipped), "local_only": True}
    (out / MARKER).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    longs = collections.defaultdict(list)
    for r in rows:
        longs[r["cls"]].append(r["long_px"])
    print(f"썼다: {out} — {len(rows)}개, 건너뜀 {dict(skipped)} · 박스 긴 변 중앙 " +
          ", ".join(f"{c} {sorted(v)[len(v) // 2]:.0f}px" for c, v in sorted(longs.items())))
    if args.sheet:
        for cls in sorted(longs):
            print("시트(사람이 본다):", write_sheet(out, rows, cls))
    return 0


if __name__ == "__main__":
    sys.exit(main())
