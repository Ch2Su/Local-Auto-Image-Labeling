"""AI Hub '객체 분할용 한국형 비전 데이터' 를 사전학습용 YOLO 세트로 바꾼다 (2026-11-30, 사용자 '사전학습만 먼저 해봅시다 · 세팅만').

조사 기록은 docs/provenance.md 의 같은 이름 절. **DB 에는 아무것도 넣지 않는다** — 프로젝트 데이터가 아니라 출발 가중치를 만들
재료라서다. 원본 zip 은 읽기만 하고(풀지 않고 항목만 꺼낸다) 결과는 `--out` 에 쓴다:

  images/{train,val}/<원래 이름>.jpg    긴 변을 `--max-side`(기본 640) 이하로 줄여 다시 저장한 그림(EXIF 없음)
  labels/{train,val}/<원래 이름>.txt    YOLO 박스(클래스 번호 cx cy w h, 0–1)
  data.yaml                            Ultralytics 세트 설정(names = 아래 클래스 목록)
  build_info.json                      이 도구가 쓴 폴더라는 표식·인자·클래스·수·complete — 표식이 있는 폴더만 이어 쓰거나 비운다
  sheets/sheet_<n>.jpg                 `--sheet N` 일 때 박스를 그린 대조 시트(사람이 보는 것 — Claude 는 열지 않는다)

**클래스.** 사물(`supercategory` 가 `stuff` 가 아닌 것) 전부를 카테고리 번호 순서로 쓴다(2026-11-30 표본으로 123종 — person·car·
motorcycle·bicycle·bus·truck·scooter 와 실내 물건들). **이 데이터의 이름 그대로다** — 구급차·경찰차·픽업도 `car` 다(세부 차종은 묶음
이름에만 있다). 우리 데이터로 미세조정할 때 Ultralytics 가 이름이 같은 분류 줄(person·bicycle·car·motorcycle·bus·truck·scooter)을
옮긴다(`_remap_cls_by_names` — docs/experiments.md '사전학습 가중치의 몫'). 같은 이름이 번호 둘로 나오면 멈춘다.
배경(stuff — road·building·wall 등)은 버린다. `iscrowd` 박스도 버린다(Ultralytics 의 COCO 변환과 같다).

**어느 그림.** `Training` → train, `Validation` → val(사전학습의 진행만 보는 몫이라 AI Hub 의 나눔을 그대로 쓴다). 라벨 zip
(`TL_*`·`VL_*`)마다 짝인 원천 zip(`TS_*`·`VS_*`)에서 json 의 `file_name` 을 찾는다. **라벨 zip 이 없는 원천 zip 은 건너뛰고
알린다** — 11-30 에 받은 것은 Training 의 scooter 라벨이 없었다. **영상 프레임(`*(영상)*`)은 `--video-stride` 장에 한 장만**
쓴다 — 번호가 이어진 프레임은 박스가 거의 같다(11-30 에 12장 연달아 견줘 봄). 번호 `% stride == 0` 인 것을 고른다.

**좌표.** json 의 `bbox`(x·y·w·h 픽셀)는 json 의 `width`·`height` 기준이다. 그림을 열어 EXIF 회전을 적용한 크기가 그것과
맞으면(±2px) 회전을 적용하고, 원시 크기가 맞으면 그대로 쓴다. 크기는 다르고 비율만 같으면(원본이 더 큰 그림) 그 쪽을 쓰고,
그것도 아니면 그 그림을 건너뛰고 센다(`size_mismatch` — `fit_size`).
박스는 그림 안으로 자르고 넓이가 0 인 것은 버린다.

**이어 쓰기.** 라벨 파일이 이미 있는 그림은 건너뛴다 — 그림을 먼저 쓰고 라벨을 나중에 써서, 도중에 끊겨도 라벨 없는 그림만
남고 다시 돌리면 그것부터 다시 쓴다. `--fresh` 는 표식이 있는 폴더를 비우고 새로 쓴다. 표식은 쓰기 전에 `complete: false` 로
남기고 다 쓰면 `true` 로 바꾼다(2026-12-01 — 끊긴 폴더도 이어 쓸 수 있게). **이어 쓸 때 클래스 목록이 표식과 다르면 멈춘다** —
옛 라벨의 번호가 다른 클래스를 가리키게 되므로(`--limit` 표본 뒤 전체로 이어 쓰기 등, 그때는 `--fresh`).

**AI Hub 규칙.** 이 세트도 AI Hub 그림이다 — git·Runpod·Roboflow 로 옮기지 말 것(루트 CLAUDE.md '먼저 물을 것'). 그래서 저장소
안에는 쓰지 않는다(멈춘다). 이 도구는 아무것도 밖으로 보내지 않는다.

  .venv\\Scripts\\python.exe tools\\build_aihub014_pretrain.py                       # 보기만 (라벨만 읽어 수·디스크 어림)
  .venv\\Scripts\\python.exe tools\\build_aihub014_pretrain.py --apply [--limit 200] [--sheet 4]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import re
import shutil
import sys
import time
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AIHUB_ROOT = Path(r"E:\datasets\014.객체 분할용 한국형 비전 데이터\01-1.정식개방데이터")
DEFAULT_OUT = Path(r"C:\datasets\aihub014_yolo")
SUBSETS = {"Training": ("train", "TL_", "TS_"), "Validation": ("val", "VL_", "VS_")}
LABEL_DIR, IMAGE_DIR = "02.라벨링데이터", "01.원천데이터"
MARKER = "build_info.json"
TOOL = "tools/build_aihub014_pretrain.py"      # 표식의 tool — wsl/pretrain_014.sh 의 TOOL_MARK 도 이 글자를 찾는다
OWN_ENTRIES = {"images", "labels", "data.yaml", MARKER, MARKER + ".tmp", "sheets"}   # 이 도구가 out 바로 아래에 쓰는 것
CHUNK = 1000
EST_KB = {640: 90}          # 640·q90 한 장 어림(11-30 표본 3,659장 316MB). 다른 긴 변은 넓이 비로 어림한다


# ---------------------------------------------------------------- 짝 찾기

def pairs(root: Path) -> tuple[list[dict], list[str]]:
    """라벨 zip ↔ 원천 zip 짝. 돌려주는 것: [{subset, split, label, image, video}], 짝 없는 원천 zip 이름들."""
    out, orphans = [], []
    for subset, (split, lp, ip) in SUBSETS.items():
        ldir, idir = root / subset / LABEL_DIR, root / subset / IMAGE_DIR
        labels = {p.name[len(lp):]: p for p in sorted(ldir.glob(lp + "*.zip"))} if ldir.is_dir() else {}
        images = {p.name[len(ip):]: p for p in sorted(idir.glob(ip + "*.zip"))} if idir.is_dir() else {}
        for key, lz in labels.items():
            if key not in images:
                orphans.append(lz.name + " (원천 zip 없음)")
                continue
            out.append(dict(subset=subset, split=split, label=str(lz), image=str(images[key]), video="(영상)" in key))
        orphans += [iz.name + " (라벨 zip 없음)" for key, iz in images.items() if key not in labels]
    return out, orphans


_NUM = re.compile(r"_(\d+)_")


def frame_no(name: str) -> int | None:
    m = _NUM.search(os.path.basename(name))
    return int(m.group(1)) if m else None


def label_names(pair: dict, stride: int, limit: int | None) -> list[str]:
    with zipfile.ZipFile(pair["label"]) as z:
        names = sorted(n for n in z.namelist() if n.endswith(".json"))
    if pair["video"] and stride > 1:
        names = [n for n in names if (frame_no(n) or 0) % stride == 0]
    return names[:limit] if limit else names


# ---------------------------------------------------------------- 라벨 읽기 (1단계)

def parse_label(raw: bytes) -> dict:
    """json 하나 → {file_name, w, h, boxes: [(카테고리 이름, x, y, w, h)], cats: {이름: 번호}}. 배경·crowd 는 뺀다."""
    d = json.loads(raw.decode("utf-8-sig"))
    im = d["images"][0]
    cmap = {str(c["id"]): c for c in d.get("categories", [])}
    boxes, cats = [], {}
    for a in d.get("annotations", []):
        c = cmap.get(str(a.get("category_id")))
        if c is None or c.get("supercategory") == "stuff" or str(a.get("iscrowd", 0)) not in ("0", "False", "false"):
            continue
        cats[c["name"]] = int(c["id"])
        boxes.append((c["name"], *map(float, a["bbox"])))
    return dict(file_name=im["file_name"], w=int(im["width"]), h=int(im["height"]), boxes=boxes, cats=cats)


def read_chunk(label_zip: str, names: list[str]) -> tuple[list[dict], Counter, list[str]]:
    items, bad, errors = [], Counter(), []
    with zipfile.ZipFile(label_zip) as z:
        for n in names:
            try:
                items.append(parse_label(z.read(n)))
            except Exception as e:          # 깨진 json 하나로 전체를 멈추지 않는다 — 세어 알린다
                bad["bad_json"] += 1
                if len(errors) < 5:
                    errors.append(f"{os.path.basename(label_zip)}:{n}: {e}")
    return items, bad, errors


def class_list(seen: dict[str, set[int]], keep: list[str] | None) -> list[str]:
    clash = {k: sorted(v) for k, v in seen.items() if len(v) > 1}
    if clash:
        raise SystemExit(f"같은 이름이 카테고리 번호 여럿으로 나옵니다 — 멈춥니다: {clash}")
    names = sorted(seen, key=lambda k: next(iter(seen[k])))
    if keep:
        missing = [k for k in keep if k not in seen]
        if missing:
            raise SystemExit(f"--classes 의 이름이 라벨에 없습니다: {missing}")
        names = [k for k in names if k in set(keep)]
    return names


# ---------------------------------------------------------------- 그림 쓰기 (2단계)

def fit_size(disp: tuple[int, int], raw: tuple[int, int], want: tuple[int, int], tol: int = 2,
             ar_tol: float = 0.01) -> str | None:
    """json 크기(want)에 맞는 쪽 — 'exif'(회전 적용) · 'raw'(그대로) · None(둘 다 아님).

    크기가 ±tol 로 맞는 것을 먼저 보고, 없으면 **가로세로 비가 1% 안으로 같은 것**을 받는다 — 11-30 표본 3,750장 중 31장은 원본이
    3000×1687·4032×2268 처럼 json(1920×1080)보다 큰 같은 비율이었다(라벨은 1920 으로 줄인 그림에 그렸다). 좌표를 json 크기로
    0–1 로 바꾸니 비율만 같으면 그대로 맞는다. 정사각처럼 둘 다 맞으면 회전을 적용한 쪽이다."""
    def near(a, b):
        return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol

    def same_ratio(a, b):
        return a[1] > 0 and b[1] > 0 and abs(a[0] / a[1] - b[0] / b[1]) <= ar_tol * (b[0] / b[1])
    if near(disp, want):
        return "exif"
    if near(raw, want):
        return "raw"
    if same_ratio(disp, want):
        return "exif"
    if same_ratio(raw, want):
        return "raw"
    return None


def yolo_lines(boxes, w: int, h: int, index: dict[str, int]) -> list[str]:
    out = []
    for name, x, y, bw, bh in boxes:
        if name not in index:
            continue
        x1, y1 = max(0.0, x), max(0.0, y)
        x2, y2 = min(float(w), x + bw), min(float(h), y + bh)
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            continue
        out.append(f"{index[name]} {(x1 + x2) / 2 / w:.6f} {(y1 + y2) / 2 / h:.6f} {(x2 - x1) / w:.6f} {(y2 - y1) / h:.6f}")
    return out


def write_chunk(image_zip: str, split: str, items: list[dict], out: str, index: dict[str, int],
                max_side: int, quality: int) -> Counter:
    from PIL import Image, ImageOps
    n = Counter()
    out_p = Path(out)
    with zipfile.ZipFile(image_zip) as z:
        members = {os.path.basename(m): m for m in z.namelist() if not m.endswith("/")}
        for it in items:
            stem = Path(it["file_name"]).stem
            img_p = out_p / "images" / split / f"{stem}.jpg"
            lab_p = out_p / "labels" / split / f"{stem}.txt"
            if lab_p.exists():
                n["skipped_done"] += 1
                continue
            m = members.get(it["file_name"])
            if m is None:
                n["no_image"] += 1
                continue
            try:
                im = Image.open(io.BytesIO(z.read(m)))
                im.load()
            except Exception:
                n["bad_image"] += 1
                continue
            raw = im.size
            disp_im = ImageOps.exif_transpose(im)
            how = fit_size(disp_im.size, raw, (it["w"], it["h"]))
            if how is None:
                n["size_mismatch"] += 1
                continue
            im = disp_im if how == "exif" else im
            lines = yolo_lines(it["boxes"], it["w"], it["h"], index)
            if not lines:
                n["no_boxes"] += 1          # 고른 클래스의 박스가 없는 그림 — 배경 그림으로 쓰지 않는다
                continue
            im = im.convert("RGB")
            s = max_side / max(im.size)
            if s < 1:
                im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.Resampling.LANCZOS)
            im.save(img_p, "JPEG", quality=quality)
            lab_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            n["written"] += 1
            n["boxes"] += len(lines)
    return n


# ---------------------------------------------------------------- 폴더

def read_marker(out: Path) -> dict:
    try:
        return json.loads((out / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"{out / MARKER} 를 읽지 못했습니다({e}) — 새로 쓰려면 --fresh")


def write_marker(out: Path, info: dict) -> None:
    """표식을 옆 이름에 다 쓴 뒤 바꿔 끼운다 — 쓰다 끊겨도 반쯤 쓴 표식이 남지 않게."""
    tmp = out / (MARKER + ".tmp")
    tmp.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, out / MARKER)


def prepare_out(out: Path, fresh: bool, names: list[str]) -> None:
    """쓸 폴더를 맞춘다. 표식이 있는 폴더에 이어 쓸 때는 **클래스 목록이 지난번과 같아야 한다** (2026-12-01, GPT-6.2 Astra
    리뷰) — 라벨 파일이 있는 그림은 건너뛰니, 목록이 다르면 옛 라벨의 번호가 새 data.yaml 에서 다른 이름을 가리킨다
    (`--limit` 표본에서 본 클래스 몇 종으로 쓴 뒤 같은 폴더에 전체로 이어 쓰면 표본 라벨의 car 가 다른 클래스가 됐다)."""
    out = out.resolve()
    if out == ROOT or ROOT in out.parents:
        raise SystemExit(f"{out} 는 저장소 안입니다 — AI Hub 그림이 git 에 들어갈 수 있어 저장소 밖에 쓰세요")
    if out.exists() and any(out.iterdir()):
        if not (out / MARKER).is_file():
            raise SystemExit(f"{out} 에 이 도구의 표식({MARKER})이 없는 파일이 있습니다 — 다른 폴더를 고르세요")
        # 이름만 같은 표식이 아니라 **이 도구가 쓴 표식**이고, 폴더에 이 도구가 쓰는 것만 있어야 한다 (2026-12-01, 리뷰 —
        # `build_info.json` 은 흔한 이름이라 다른 도구·데이터셋 폴더를 --fresh 가 통째로 지울 수 있었다)
        try:
            tool = json.loads((out / MARKER).read_text(encoding="utf-8")).get("tool")
        except (OSError, ValueError, AttributeError):
            tool = None
        if tool != TOOL:
            raise SystemExit(f"{out / MARKER} 는 이 도구({TOOL})의 표식이 아닙니다 — 다른 폴더를 고르세요(비우지도 이어 쓰지도 않습니다)")
        extra = sorted(p.name for p in out.iterdir() if p.name not in OWN_ENTRIES)
        if extra:
            raise SystemExit(f"{out} 에 이 도구가 쓰지 않은 것이 있습니다({', '.join(extra[:5])}) — 다른 폴더를 고르세요"
                             "(--fresh 가 함께 지우게 되므로 손대지 않습니다)")
        if fresh:
            shutil.rmtree(out)
        else:
            old = read_marker(out).get("names")
            if old != names:
                n_old = len(old) if isinstance(old, list) else "?"
                raise SystemExit(f"{out} 에 이미 쓴 라벨은 클래스 {n_old}종 목록으로 번호를 매겼는데 이번 목록은 {len(names)}종이라 "
                                 "다릅니다 — 이어 쓰면 옛 라벨의 번호가 다른 클래스를 가리킵니다. 같은 --classes·--limit·"
                                 "--video-stride 로 이어 쓰거나, --fresh 로 비우고 새로 쓰세요")
    for split in ("train", "val"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)


def write_yaml(out: Path, names: list[str]) -> None:
    # 경로는 JSON 글자(= YAML 큰따옴표)로 — `#`·`: ` 가 든 폴더도 YAML 이 그대로 읽는다(2026-12-01)
    body = [f"path: {json.dumps(out.resolve().as_posix(), ensure_ascii=False)}", "train: images/train", "val: images/val",
            "names:"]
    body += [f"  {i}: {json.dumps(n, ensure_ascii=False)}" for i, n in enumerate(names)]
    (out / "data.yaml").write_text("\n".join(body) + "\n", encoding="utf-8")


def write_sheets(out: Path, names: list[str], n: int, seed: int = 0) -> list[str]:
    """박스를 그린 그림 16장씩의 대조 시트 n 장 — 변환이 맞는지 사람이 눈으로 본다."""
    from PIL import Image, ImageDraw
    labs = sorted((out / "labels").glob("*/*.txt"))
    random.Random(seed).shuffle(labs)
    made = []
    (out / "sheets").mkdir(exist_ok=True)
    for s in range(n):
        tiles = []
        for lab in labs[s * 16:(s + 1) * 16]:
            img = out / "images" / lab.parent.name / (lab.stem + ".jpg")
            im = Image.open(img).convert("RGB")
            d = ImageDraw.Draw(im)
            for line in lab.read_text(encoding="utf-8").split("\n"):
                if not line.strip():
                    continue
                c, cx, cy, w, h = line.split()
                cx, cy, w, h = (float(v) for v in (cx, cy, w, h))
                box = ((cx - w / 2) * im.width, (cy - h / 2) * im.height, (cx + w / 2) * im.width, (cy + h / 2) * im.height)
                d.rectangle(box, outline=(255, 40, 40), width=2)
                d.text((box[0] + 2, box[1] + 1), names[int(c)], fill=(255, 255, 0))
            im.thumbnail((480, 480))
            tiles.append(im)
        if not tiles:
            break
        sheet = Image.new("RGB", (4 * 480, ((len(tiles) + 3) // 4) * 480), (30, 30, 30))
        for i, t in enumerate(tiles):
            sheet.paste(t, ((i % 4) * 480, (i // 4) * 480))
        p = out / "sheets" / f"sheet_{s + 1}.jpg"
        sheet.save(p, quality=88)
        made.append(str(p))
    return made


# ---------------------------------------------------------------- 실행

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=AIHUB_ROOT, help="'01-1.정식개방데이터' 폴더 (Training·Validation 이 든 곳)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"쓸 폴더 (기본 {DEFAULT_OUT} — 저장소 밖)")
    ap.add_argument("--max-side", type=int, default=640, help="그림의 긴 변 최대 (기본 640 — 사전학습 imgsz)")
    ap.add_argument("--quality", type=int, default=90)
    ap.add_argument("--video-stride", type=int, default=10, help="영상 프레임은 번호가 이 수로 나눠떨어지는 것만 (기본 10)")
    ap.add_argument("--classes", default=None, help="이 이름만 (쉼표로: person,car,bus) — 기본 사물 전부")
    ap.add_argument("--limit", type=int, default=None, help="라벨 zip 마다 앞에서 이만큼만 (시험용)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--sheet", type=int, default=0, help="대조 시트 장수 (16장씩)")
    ap.add_argument("--fresh", action="store_true", help="표식이 있는 --out 을 비우고 새로 쓴다")
    ap.add_argument("--apply", action="store_true", help="실제로 쓴다 (기본은 라벨만 읽어 수를 보인다)")
    args = ap.parse_args(argv)

    if not args.root.is_dir():
        raise SystemExit(f"{args.root} 가 없습니다 (--root)")
    plist, orphans = pairs(args.root)
    for o in orphans:
        print(f"[알림] 건너뜀: {o}")
    if not plist:
        raise SystemExit("짝이 맞는 라벨·원천 zip 이 없습니다")
    t0 = time.time()

    # 1단계 — 라벨 읽기
    jobs = []
    for p in plist:
        names = label_names(p, args.video_stride, args.limit)
        jobs += [(p, names[i:i + CHUNK]) for i in range(0, len(names), CHUNK)]
    parsed: list[tuple[dict, list[dict]]] = []
    bad, errors = Counter(), []
    seen: dict[str, set[int]] = {}
    with ProcessPoolExecutor(args.workers) as ex:
        futs = {ex.submit(read_chunk, p["label"], names): p for p, names in jobs}
        for f in as_completed(futs):
            items, b, e = f.result()
            bad.update(b)
            errors += e
            parsed.append((futs[f], items))
            for it in items:
                for k, v in it["cats"].items():
                    seen.setdefault(k, set()).add(v)
    keep = [s.strip() for s in args.classes.split(",")] if args.classes else None
    names = class_list(seen, keep)
    index = {n: i for i, n in enumerate(names)}

    per_split, per_class = Counter(), Counter()
    for p, items in parsed:
        for it in items:
            per_split[p["split"]] += 1
            per_class.update(b[0] for b in it["boxes"] if b[0] in index)
    print(f"라벨 {sum(per_split.values()):,}개 (train {per_split['train']:,} · val {per_split['val']:,}), "
          f"클래스 {len(names)}종, 깨진 json {bad['bad_json']} — {time.time() - t0:.0f}초")
    for e in errors:
        print(f"  [깨진 json] {e}")
    print("박스가 많은 클래스: " + ", ".join(f"{k} {v:,}" for k, v in per_class.most_common(15)))
    kb = EST_KB.get(args.max_side, 90 * (args.max_side / 640) ** 2)
    print(f"디스크 어림: 긴 변 {args.max_side}px 에서 약 {sum(per_split.values()) * kb / 1024 / 1024:,.0f} GB")
    if not args.apply:
        print("\n보기만 했습니다 — 쓰려면 --apply")
        return 0

    prepare_out(args.out, args.fresh, names)
    # 표식은 쓰기 **전에** 남긴다(complete false) — 도중에 끊겨도 같은 폴더로 다시 돌려 이어 쓸 수 있게(2026-12-01, GPT-6.2
    # Astra 리뷰: 끝에만 쓰던 때는 끊긴 폴더가 '표식 없는 파일' 이라 다시 돌리지 못했다). 다 쓰면 complete true 와 수를 적는다 —
    # wsl/pretrain_014.sh sync 는 complete false 인 세트를 옮기지 않는다
    info = dict(tool=TOOL, started=datetime.now().isoformat(timespec="seconds"),
                root=str(args.root), args={k: str(v) for k, v in vars(args).items()}, names=names, complete=False,
                local_only=True, note="AI Hub 그림 — git·Runpod·Roboflow 로 옮기지 말 것")
    write_marker(args.out, info)
    write_yaml(args.out, names)
    total = Counter()
    with ProcessPoolExecutor(args.workers) as ex:
        futs = [ex.submit(write_chunk, p["image"], p["split"], items, str(args.out), index, args.max_side, args.quality)
                for p, items in parsed if items]
        for i, f in enumerate(as_completed(futs), 1):
            total.update(f.result())
            if i % 20 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)} 묶음 — 씀 {total['written']:,} · 건너뜀(이미 씀) {total['skipped_done']:,} "
                      f"· {time.time() - t0:.0f}초", flush=True)
    info.update(made=datetime.now().isoformat(timespec="seconds"), counts=dict(total), labels=dict(per_split),
                orphans=orphans, complete=True)
    write_marker(args.out, info)
    print(f"\n{args.out}: " + ", ".join(f"{k} {v:,}" for k, v in sorted(total.items())))
    if args.sheet:
        for s in write_sheets(args.out, names, args.sheet):
            print(f"대조 시트: {s}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
