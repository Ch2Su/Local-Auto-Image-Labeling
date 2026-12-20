"""DB 에 들어 있는 이미지를 사각형 영역으로 잘라 바꾼다 — 박스는 그 영역 좌표로 옮기고 **상태(승인·검수 대기·휴지통)는
그대로** 둔다.

**왜(2026-11-09 사용자 결정).** hw-04 를 줌을 당겨 찍은 화면(11:36~11:40 녹화 36장)에서, 오른쪽
소방차 뒤에 사람 한두 명이 화면에 찍힌 지명 글자와 소방차 사다리 사이에 끼어 있다. 키워 봐도 사람인지, 몇 명인지 가를 수
없어 그리든 안 그리든 짐작이다. VIRAT 0500·0101 처럼 그 자리를 잘라 낸다(x 824 오른쪽 — 사용자가 그은 선). 그 자리만
회색으로 덮는 방법은 그 자리가 소방차 박스 안이라 소방차에 회색 조각이 붙어 고르지 않았다. 앞서 찍은 넓은 화면(같은
카메라, 줌이 다르다)은 그 자리가 없어 자르지 않는다 — 그래서 카메라 단위(`cameras.yaml` 의 crop)가 아니라 id 로 고른다.

**규칙.**
- 영역은 지금 이미지 픽셀 `[x1, y1, x2, y2]`. 고른 이미지는 모두 크기가 같아야 한다(다르면 멈춘다 — 다른 화면이 섞였다).
  **픽셀·크기는 EXIF 회전을 적용한 화면 기준이다**(`yolo_io.display_size` — 박스·가릴 영역의 정규화 좌표와 OpenCV 가 읽는
  배열이 그 기준이다. DB 의 width·height 는 회전 전 원시 크기라 90도 돌려 보는 사진에서는 가로·세로가 뒤바뀐다: 2026-11-27
  전에는 그것으로 재서 그런 사진의 보기는 틀린 박스 수를 보였고 `--apply` 는 '읽기·크기' 로 멈췄다). 새 파일에는 회전
  표시가 없다 — 돌려 놓은 그림 그대로다.
- 정리된 이미지(`labeled/images/`)를 자르면 그 옆 `labeled/labels/` 의 옛 라벨 파일도 옛 그림과 함께 보관 폴더로 옮기고,
  새 이름의 라벨 파일을 새 박스로 쓴다(전에는 옛 좌표의 .txt 가 짝 없는 채 남았다).
- 박스는 영역으로 자르고, 원래 넓이의 30% 미만만 남거나 1px 이하면 버린다(지금은 뺀 `import_virat.crop_gt` 와 같은 규칙).
  사람이 그린 박스도 좌표만 옮긴다(다시 라벨링하지 않는다). 출처·신뢰도는 그대로다. 가릴 영역(`src/autolabel/masks.py`)도
  같은 영역 좌표로 옮기고(다각형은 남길 영역으로 잘라서), 영역 밖으로 다 나간 것은 버린다.
- 새 파일은 같은 폴더에 이름 끝 `_c<x1>-<y1>-<x2>-<y2>`(처음 통째 화면 기준 — 이미 잘린 이미지를 또 자르면 꼬리표를
  합친다), JPEG 95. 옛 파일은 지우지 않고 `<DB 폴더>/backups/crop_<시각>/` 로 옮긴다(목록 `manifest.tsv` 도 거기 —
  이미지 이름이 든 목록이라 git 밖에 둔다). 그 폴더에 같은 이름이 이미 있으면(다른 폴더의 같은 이름 그림) `<이름>__id<번호>` 로
  옮기고 목록의 `kept_as` 에 적는다(`keep_stem`).
- DB 는 `store.replace_file(..., keep_status=True, source='crop')`: id·태그·도메인·카메라·상태 그대로, 이전 박스는 변경
  이력('자르기')에 남고, dhash 는 비운다(다음 분할 때 다시 잰다). 불확실도는 남은 박스로 다시 매긴다.
- 자르기 전 이력으로는 되돌릴 수 없다 — 박스가 통째 화면 좌표라 서버가 막는다(409). 일괄 수정 묶음 되돌리기도 이
  이미지들을 건너뛴다(박스가 하나도 없는 장도 — 자르기는 박스가 그대로여도 이력 한 줄을 남긴다).
- 앱 밖(sqlite3 등)에서 쓴 꼴의 줄(정수가 아닌 클래스 번호·이미지 행이 없는 박스·못 읽는 가릴 영역 — `autolabel/integrity.py`)이
  있는 DB 는 열지 않고 멈춘다(고치기는 `labeler.py repair`).

**순서.** 기본은 보기만 한다(장마다 남는·줄어드는·잃는 박스). `--apply` 면 DB 를 `labeling.db.bak_crop_<시각>` 으로 떠
두고 쓴다. 도는 사이 검수 화면에서 바뀐 이미지는 덮지 않고 건너뛴다.

    python tools/crop_images.py --camera hw-04 --ids 7996-8031 --box 0,0,824,720            # 보기만
    python tools/crop_images.py --camera hw-04 --ids 7996-8031 --box 0,0,824,720 --apply
"""

from __future__ import annotations

import argparse
import collections
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # tools/ -> 저장소 루트

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from autolabel.config import Config  # noqa: E402
from autolabel.integrity import RefusedDB  # noqa: E402
from autolabel.masks import clean as clean_masks  # noqa: E402
from autolabel.masks import clip_poly, is_poly  # noqa: E402
from autolabel.scoring import image_uncertainty  # noqa: E402
from autolabel.store import Store, copy_db, free_backup_path, preview_problem, scored_boxes  # noqa: E402
from autolabel.yolo_io import IMG_EXTS, Box, display_size, write_yolo_txt  # noqa: E402

KEEP = 0.3                                   # 영역에 원래 넓이의 이만큼도 안 남는 박스는 버린다
TAIL_RE = re.compile(r"_c(\d+)-(\d+)-(\d+)-(\d+)$")

Rect = tuple[int, int, int, int]


def parse_ids(text: str) -> list[int]:
    """'7996-8031,8040' → [7996, …, 8031, 8040]."""
    out: list[int] = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = (int(v) for v in part.split("-", 1))
            if a > b:
                raise SystemExit(f"--ids 의 범위가 거꾸로다: {part}")
            out.extend(range(a, b + 1))
        else:
            out.append(int(part))
    return sorted(set(out))


def parse_rect(text: str) -> Rect:
    try:
        x1, y1, x2, y2 = (int(v) for v in text.split(","))
    except ValueError:
        raise SystemExit(f"--box 는 x1,y1,x2,y2 (지금 이미지 픽셀) — 지금 {text!r}") from None
    if min(x1, y1) < 0 or x1 >= x2 or y1 >= y2:
        raise SystemExit(f"--box 가 틀렸다(x1<x2·y1<y2, 0 이상): {text!r}")
    return x1, y1, x2, y2


def crop_name(name: str, rect: Rect) -> str:
    """새 파일 이름. 꼬리표는 처음 통째 화면 기준 영역이라, 이미 잘린 이름이면 그 왼쪽 위만큼 더한다."""
    stem = Path(name).stem
    painted = stem.endswith("_m")            # tools/mask_images.py 가 칠한 그림 — 표시는 끝에 그대로 둔다
    if painted:
        stem = stem[:-2]
    ox = oy = 0
    m = TAIL_RE.search(stem)
    if m:
        ox, oy = int(m.group(1)), int(m.group(2))
        stem = stem[:m.start()]
    x1, y1, x2, y2 = rect
    return f"{stem}_c{ox + x1}-{oy + y1}-{ox + x2}-{oy + y2}{'_m' if painted else ''}.jpg"


def crop_box(b: Box, img_w: int, img_h: int, rect: Rect) -> tuple[Box | None, str]:
    """박스 하나를 영역 좌표로 — (새 박스 또는 None, 'kept' | 'clipped' | 'lost')."""
    x1, y1, x2, y2 = rect
    a, t, c, d = (b.cx - b.w / 2) * img_w, (b.cy - b.h / 2) * img_h, (b.cx + b.w / 2) * img_w, (b.cy + b.h / 2) * img_h
    ca, ct, cc, cd = max(a, x1), max(t, y1), min(c, x2), min(d, y2)
    if cc - ca <= 1 or cd - ct <= 1 or (cc - ca) * (cd - ct) < KEEP * (c - a) * (d - t):
        return None, "lost"
    cw, ch = x2 - x1, y2 - y1
    nb = Box(b.cls, ((ca + cc) / 2 - x1) / cw, ((ct + cd) / 2 - y1) / ch, (cc - ca) / cw, (cd - ct) / ch,
             b.conf, b.origin).clamped()
    if not nb.is_valid():
        return None, "lost"
    clipped = a < x1 - 0.5 or t < y1 - 0.5 or c > x2 + 0.5 or d > y2 + 0.5     # 셈에만 쓴다(반 픽셀은 봐준다)
    return nb, ("clipped" if clipped else "kept")


def crop_mask(m, img_w: int, img_h: int, rect: Rect):
    """가릴 영역 하나(masks.py — 사각형 정규화 xyxy·다각형 꼭짓점)를 남길 영역 좌표로 — 영역 밖으로 다 나가거나 1px 아래로
    줄면 None. 다각형은 남길 영역으로 잘라(masks.clip_poly) 꼭짓점을 옮긴다 — 바깥 사각형만 자르면 영역 밖의
    꼭짓점이 새 그림의 가장자리에 엉뚱한 모양을 만든다."""
    x1, y1, x2, y2 = rect
    if is_poly(m):
        pts = clip_poly([(p[0] * img_w, p[1] * img_h) for p in m], rect)
        if len(pts) < 3 or max(p[0] for p in pts) - min(p[0] for p in pts) < 1 \
                or max(p[1] for p in pts) - min(p[1] for p in pts) < 1:
            return None
        cw, ch = x2 - x1, y2 - y1
        out = clean_masks([[((x - x1) / cw, (y - y1) / ch) for x, y in pts]])
        return out[0] if out else None
    a, t, c, d = m[0] * img_w, m[1] * img_h, m[2] * img_w, m[3] * img_h
    ca, ct, cc, cd = max(a, x1), max(t, y1), min(c, x2), min(d, y2)
    if cc - ca < 1 or cd - ct < 1:
        return None
    cw, ch = x2 - x1, y2 - y1
    return (ca - x1) / cw, (ct - y1) / ch, (cc - x1) / cw, (cd - y1) / ch


def tidied_label(cfg, image: Path) -> Path | None:
    """정리된 이미지(`labeled/images/…`)의 짝 라벨 파일 경로(`labeled/labels/….txt`) — 그 폴더 밖의 이미지면 None."""
    try:
        rel = image.resolve().relative_to((cfg.labeled / "images").resolve())
    except ValueError:
        return None
    return cfg.labeled / "labels" / rel.with_suffix(".txt")


def label_clash(new: Path, new_lbl: Path) -> str | None:
    """정리된 이미지를 새 이름(`new`)으로 자를 때 짝 라벨(`new_lbl` — 같은 이름의 .txt)을 써도 되는가 — 안 되면 까닭, 되면 None.
    이미 있는 라벨 파일은 다른 그림의 것이다(쓰면 그 라벨이 말없이 바뀐다), 이름(확장자 앞)이 같은 다른 그림이 옆에 있으면 정리된 폴더에서
    한 라벨을 둘이 나눠 갖게 된다(2026-12-18 2차 리뷰 P2-05 — 전에는 새 그림 이름만 보고 라벨은 그대로 덮어썼다). 대소문자는 가리지 않는다
    (Windows·macOS 는 같은 파일이다)."""
    if new_lbl.exists():
        return f"새 라벨 이름이 이미 있음: {new_lbl.name}"
    try:
        twins = sorted(p.name for p in new.parent.iterdir()
                       if p != new and p.stem.casefold() == new.stem.casefold() and p.suffix.lower() in IMG_EXTS)
    except OSError as exc:
        return f"폴더를 읽지 못함: {exc}"
    return f"같은 이름의 다른 그림이 있음: {', '.join(twins)}" if twins else None


def backup_db(db: Path) -> tuple[Path, Path]:
    """옛 파일을 옮길 폴더(backups/crop_<꼬리>)를 먼저 배타적으로 만들고 DB 를 떠 둔다 — 같은 초에 두 번 돌려도 앞 실행의 사본을 덮지
    않고(`free_backup_path`), 폴더가 이미 있으면 아무것도 쓰기 전에 멈춘다(전에는 사본을 덮은 뒤
    폴더 만들기에서 FileExistsError 로 죽었다)."""
    bak = free_backup_path(db, "crop")
    keep_dir = db.parent / "backups" / ("crop_" + bak.name.split(".bak_crop_", 1)[1])
    keep_dir.mkdir(parents=True, exist_ok=False)
    copy_db(db, bak)
    return bak, keep_dir


def keep_stem(keep_dir: Path, old: Path, image_id: int, suffixes: tuple[str, ...]) -> str:
    """보관 폴더에서 옛 그림(과 그 라벨 파일)이 쓸 이름 줄기 — 붙일 확장자 어느 것도 이미 있지 않은 것. 처음은 옛 이름 그대로,
    겹치면 `<줄기>__id<번호>`(그래도 겹치면 `_2`·`_3`). 한 번에 자르는 그림 가운데 다른 폴더의 같은 이름이 있으면 전에는 둘째가 첫째의
    **자르기 전 원본**을 덮었다(POSIX 의 rename 은 조용히 바꾸고, Windows 에서는 shutil.move 가 rename 실패 뒤 copy2 로 덮는다 — 2026-12-12
    리뷰). 대소문자만 다른 이름은 그 디스크가 가리는 대로 따른다(`exists`)."""
    n = 0
    while True:
        stem = old.stem if n == 0 else f"{old.stem}__id{image_id}" + (f"_{n}" if n > 1 else "")
        if not any((keep_dir / (stem + s)).exists() for s in suffixes):
            return stem
        n += 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--camera", required=True, help="고른 이미지가 모두 이 카메라여야 한다(다른 게 섞이면 멈춘다)")
    ap.add_argument("--ids", required=True, help="이미지 id — 7996-8031,8040 처럼")
    ap.add_argument("--box", required=True, help="남길 영역 x1,y1,x2,y2 (지금 이미지 픽셀)")
    ap.add_argument("--quality", type=int, default=95, help="새 JPEG 품질 (프레임 뽑기와 같은 95)")
    ap.add_argument("--apply", action="store_true", help="실제로 바꾼다(아니면 보기만)")
    a = ap.parse_args()

    cfg = Config.load(a.config)
    try:
        why = None if a.apply else preview_problem(cfg.db)     # 보기만은 DB 를 만들거나 스키마를 올리지 않는다
        if why:
            raise SystemExit(f"[중단] {why}")
        store = Store(cfg.db)
    except RefusedDB as exc:
        raise SystemExit(str(exc))
    ids, rect = parse_ids(a.ids), parse_rect(a.box)
    names = store.get_classes()
    with store.connect() as con:
        q = ",".join("?" * len(ids))
        rows = con.execute(f"SELECT id, path, name, status, updated_at, rev, width, height, camera, model_version"
                           f" FROM images WHERE id IN ({q}) ORDER BY id", ids).fetchall()
    missing = sorted(set(ids) - {r["id"] for r in rows})
    other = [r["id"] for r in rows if r["camera"] != a.camera]
    if missing or other:
        raise SystemExit(f"멈춘다 — DB 에 없는 id {missing[:10]} · 다른 카메라 {other[:10]}")
    gone = [r["id"] for r in rows if not Path(r["path"]).exists()]
    if gone:
        raise SystemExit(f"파일이 없는 이미지 {gone[:10]}")
    # 크기는 화면 기준(EXIF 회전 적용)으로 잰다 — 박스·영역 좌표와 아래 imdecode 의 배열이 그 기준이다(머리말)
    shown, unread = {}, []
    for r in rows:
        try:
            shown[r["id"]] = display_size(Path(r["path"]))
        except (OSError, SyntaxError, ValueError) as exc:
            unread.append(f"{r['id']}({exc})")
    if unread:
        raise SystemExit(f"열 수 없는 이미지 {unread[:10]}")
    sizes = collections.Counter(shown.values())
    if len(sizes) != 1:
        raise SystemExit(f"멈춘다 — 크기가 섞였다 {dict(sizes)}")
    (img_w, img_h), = sizes
    if rect[2] > img_w or rect[3] > img_h:
        raise SystemExit(f"영역 {rect} 이 이미지({img_w}×{img_h}) 밖으로 나간다")

    low = float(cfg.get("review.low_band", 0.30))
    high = float(cfg.get("review.high_band", 0.80))
    empty = float(cfg.get("review.empty_score", 0.60))
    plan = []
    tally: collections.Counter = collections.Counter()
    lost_cls: collections.Counter = collections.Counter()
    for r in rows:
        before = store.get_boxes(r["id"])
        after, what = [], collections.Counter()
        for b in before:
            nb, kind = crop_box(b, img_w, img_h, rect)
            what[kind] += 1
            if nb is None:
                # 목록 안의 번호만 이름으로 — 음수는 names[-1] 이 맨 끝 클래스로 셌다(F2 와 같은 줄)
                lost_cls[r["status"], names[b.cls] if 0 <= b.cls < len(names) else str(b.cls)] += 1
            else:
                after.append(nb)
        for kind, n in what.items():
            tally[r["status"], kind] += n
        # 가릴 영역(masks.py)도 같은 영역 좌표로 옮긴다 — 영역 밖으로 다 나간 것은 버린다
        old_masks = store.get_masks(r["id"])
        new_masks = [q for q in (crop_mask(m, img_w, img_h, rect) for m in old_masks) if q is not None]
        plan.append((r, before, after, new_masks))
        print(f"  {r['id']} {r['status']:8s} {r['name']}: 박스 {len(before)} → {len(after)}"
              f" (줄어듦 {what['clipped']} · 잃음 {what['lost']})"
              + (f" · 가릴 영역 {len(old_masks)} → {len(new_masks)}" if old_masks else ""))
    print(f"\n{len(plan)}장 · {img_w}×{img_h} → {rect[2] - rect[0]}×{rect[3] - rect[1]} (영역 {list(rect)})")
    for st in sorted({k[0] for k in tally}):
        print(f"  {st}: 그대로 {tally[st, 'kept']} · 줄어듦 {tally[st, 'clipped']} · 잃음 {tally[st, 'lost']}"
              f" — 잃는 것 {dict(sorted((c, n) for (s, c), n in lost_cls.items() if s == st))}")
    if not a.apply:
        print("\n(보기만 했다 — 바꾸려면 --apply. DB 를 떠 두고, 옛 파일은 backups/crop_<시각>/ 로 옮긴다)")
        return 0
    if not plan:
        print("\n자를 이미지가 없다 — 아무것도 바꾸지 않았다(DB 도 뜨지 않았다)")
        return 1

    bak, keep_dir = backup_db(cfg.db)
    print(f"\nDB 를 떠 두었다: {bak}")
    done, changed, stuck = 0, [], []
    lines = ["id\tstatus\told_name\tnew_name\tsize\tn_before\tn_after\tkept_as"]   # kept_as = 보관 폴더의 이름(못 옮겼으면 빈칸)
    for r, before, after, new_masks in plan:
        old = Path(r["path"])
        img = cv2.imdecode(np.fromfile(str(old), np.uint8), cv2.IMREAD_COLOR)
        if img is None or img.shape[:2] != (img_h, img_w):
            stuck.append(f"{r['id']}(읽기·크기)")
            continue
        part = np.ascontiguousarray(img[rect[1]:rect[3], rect[0]:rect[2]])
        ok, buf = cv2.imencode(".jpg", part, [cv2.IMWRITE_JPEG_QUALITY, a.quality])
        if not ok:
            stuck.append(f"{r['id']}(JPEG)")
            continue
        new = old.with_name(crop_name(r["name"], rect))
        if new.exists():
            stuck.append(f"{r['id']}(새 이름이 이미 있음)")
            continue
        old_lbl = tidied_label(cfg, old)     # 정리된 이미지면 라벨 파일도 짝을 맞춘다(옛 것은 보관, 새 이름으로 새 박스)
        has_lbl = old_lbl is not None and old_lbl.exists()
        # 정리된 이미지면 제 라벨 파일이 없어도 본다 — 새 그림이 이미 있던 `<새 이름>.txt` 와 짝이 되면 그 라벨이 새 그림의 라벨처럼 읽힌다
        # (2026-12-18 Gemini 2차 리뷰 — 전에는 제 라벨이 있을 때만 봤다)
        clash = label_clash(new, old_lbl.with_name(new.stem + ".txt")) if old_lbl is not None else None
        if clash:                            # 새 라벨이 남의 라벨을 덮거나 같은 이름의 다른 그림과 짝이 된다 — 쓰기 전에 멈춘다
            stuck.append(f"{r['id']}({clash})")
            continue
        # 새 파일은 '없을 때만 만들기'(x)로 쓴다 — 위의 exists 확인과 쓰기 사이에 같은 자르기를 돌린 다른 프로세스가 먼저 쓰고 DB 까지
        # 바꿨으면, 전에는 그 파일을 덮어쓴 뒤 아래 replace_file 이 버전 충돌로 실패해 그 파일을 지웠다 — DB 는 없는 파일을 가리켰다
        # (2026-12-20 4차 전체 리뷰 P1-01). 이렇게 만든 파일만 이 장의 것이라 실패하면 지워도 된다
        try:
            fh = open(new, "xb")
        except FileExistsError:
            stuck.append(f"{r['id']}(새 이름이 이미 있음)")
            continue
        try:
            with fh:
                fh.write(buf.tobytes())
        except OSError as exc:
            new.unlink(missing_ok=True)
            stuck.append(f"{r['id']}(새 그림 쓰기: {exc})")
            continue
        # 우선순위는 자른 뒤의 영역이 학습에서 빼는 박스를 세지 않는다(store.scored_boxes — 서버 저장과 같은 규칙)
        score = image_uncertainty([b.conf for b in scored_boxes(after, new_masks)], low=low, high=high, empty=empty)
        # expect_path — 카메라 키 바꾸기·옮기기·정리는 편집 버전을 올리지 않고 경로만 바꾼다. 그새 옮겨졌으면 옛 폴더에 쓴 새 그림을
        # DB 에 적지 않는다(4차 리뷰 P2-01 — 카메라는 cam-02, 경로는 cam-01 이 됐다)
        if not store.replace_file(r["id"], str(new.resolve()), part.shape[1], part.shape[0], after,
                                  expect=(r["status"], r["rev"]), uncertainty=score,
                                  model_version=r["model_version"] or "", keep_status=True, source="crop",
                                  masks=new_masks, expect_path=r["path"]):
            new.unlink(missing_ok=True)      # 도는 사이 검수 화면에서 바뀌었거나 옮겨졌다 — 옛 파일·행 그대로(지우는 것은 이 장이 만든 새 그림뿐)
            changed.append(r["id"])
            continue
        stem = keep_stem(keep_dir, old, r["id"], (old.suffix, old_lbl.suffix) if has_lbl else (old.suffix,))
        kept = ""
        try:
            shutil.move(str(old), str(keep_dir / (stem + old.suffix)))
            kept = stem + old.suffix
        except OSError as exc:               # DB 는 이미 새 파일 — 옛 파일은 그 자리에 남는다
            stuck.append(f"{r['id']}(옛 파일 옮기기: {exc})")
        if has_lbl:
            try:
                shutil.move(str(old_lbl), str(keep_dir / (stem + old_lbl.suffix)))
                write_yolo_txt(old_lbl.with_name(new.stem + ".txt"), after)
            except (OSError, ValueError) as exc:   # 라벨 파일을 못 쓰면 그 장의 라벨만 건너뛰고 다음 장으로
                stuck.append(f"{r['id']}(라벨 파일: {exc})")
        lines.append(f"{r['id']}\t{r['status']}\t{old.name}\t{new.name}\t{part.shape[1]}x{part.shape[0]}\t"
                     f"{len(before)}\t{len(after)}\t{kept}")
        done += 1
    (keep_dir / "manifest.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"잘라 바꿈 {done}장 · 옛 파일 {keep_dir}"
          + (f" · 도는 사이 바뀌어 그대로 둔 것 {changed}" if changed else "")
          + (f" · [경고] {stuck}" if stuck else ""))
    return 0 if not stuck else 1


if __name__ == "__main__":
    sys.exit(main())
