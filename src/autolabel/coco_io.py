"""COCO JSON 어노테이션 읽기.

Roboflow 의 YOLO 세그 내보내기는 폴리곤을 한 줄에 하나만 담기 때문에, 가려져서
조각난 객체는 가장 큰 조각만 남고 나머지가 잘린다. COCO 내보내기의 `bbox` 는
어노테이션 전체로부터 계산된 값이라 그런 손실이 없다.

폴더를 주면 하위의 `_annotations.coco.json` 을 모두 찾아 읽는다
(Roboflow 의 train/valid/test 분할 구조를 그대로 넣으면 된다).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .yolo_io import Box

ANNOTATION_NAME = "_annotations.coco.json"


@dataclass
class CocoRecord:
    """이미지 한 장과 그 박스들."""

    path: Path
    width: int
    height: int
    boxes: list[Box]
    # 넣으면 안 되는 까닭(박스 하나라도 이미지 안에 넓이가 없거나 좌표가 숫자가 아니면) — 있으면 넣는 쪽이 그 장을 넣지 않고 알린다
    # (2026-12-18 Gemini 2차 리뷰 — YOLO 시드(yolo_io.read_yolo_txt, P1-04)와 같다. 전에는 그 박스만 빼고 승인해, 그것뿐인 장이 빈 장으로
    # 들어갔다)
    bad: str | None = None


@dataclass
class CocoReport:
    files: list[Path] = field(default_factory=list)
    images: int = 0
    boxes: int = 0
    missing_images: list[str] = field(default_factory=list)
    unknown_categories: dict[str, int] = field(default_factory=dict)
    dropped_invalid: int = 0

    def summary(self) -> str:
        lines = [
            f"COCO 파일 {len(self.files)}개에서 이미지 {self.images}장 / 박스 {self.boxes}개",
        ]
        if self.unknown_categories:
            items = ", ".join(f"{k}({v})" for k, v in sorted(self.unknown_categories.items()))
            lines.append(f"  클래스 목록에 없어 버린 카테고리: {items}")
        if self.missing_images:
            lines.append(
                f"  JSON 에 있으나 파일이 없는 이미지 {len(self.missing_images)}장"
                f" (예: {self.missing_images[:2]})"
            )
        if self.dropped_invalid:
            lines.append(f"  너무 작아(한 변이 1e-4 이하) 버린 박스 {self.dropped_invalid}개")
        return "\n".join(lines)


def find_annotation_files(root: Path) -> list[Path]:
    """폴더 아래의 COCO 어노테이션 파일들을 찾는다. 파일을 직접 줘도 된다."""
    root = Path(root)
    if root.is_file():
        return [root]
    found = sorted(root.rglob(ANNOTATION_NAME))
    if found:
        return found
    # 이름이 다른 경우를 위한 차선책
    return sorted(p for p in root.rglob("*.json") if "annotation" in p.name.lower())


_WIN_ILLEGAL = '<>:"/\\|?*'


def _image_dirs(base: Path) -> list[Path]:
    """이미지가 있을 만한 폴더들. base 는 json 이 놓인 폴더다.

    Roboflow 내보내기는 json 을 이미지와 같은 폴더에 둔다(train/valid/test 각각).
    다만 사람이 정리하다 보면 json 만 `coco/` 로 모으고 이미지는 `images/` 에
    두는 형태가 흔하다(이 저장소의 `data/seed` 가 그렇게 되어 있다). 둘 다 받는다.

        seed2/train/_annotations.coco.json + 같은 폴더의 이미지   -> base
        seed2/_annotations.coco.json      + seed2/images/         -> base/images
        seed2/coco/train_annotations.json + seed2/images/         -> base.parent/images
    """
    out, seen = [], set()
    for d in (base, base / "images", base.parent / "images"):
        key = str(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _resolve_image(base: Path, file_name: str) -> Path | None:
    """JSON 의 file_name 에 해당하는 실제 파일을 찾는다.

    Windows 는 < > : " / \\ | ? * 를 파일명에 쓸 수 없어서, 압축을 풀 때 이런 글자가
    '_' 등으로 치환된다. 그러면 JSON 의 이름과 디스크의 이름이 어긋난다.
    정확한 이름이 없으면 금지문자를 '_' 로 바꾼 이름도 찾아본다.
    """
    names = [file_name]
    if any(ch in file_name for ch in _WIN_ILLEGAL):
        names.append("".join("_" if ch in _WIN_ILLEGAL else ch for ch in file_name))

    for d in _image_dirs(base):
        for name in names:
            path = d / name
            # 그 폴더 아래의 **파일**만 — file_name 이 `../../밖`·절대경로(C:/…)면 시드 폴더 밖 파일을,
            # 빈 이름·`.` 이면 폴더를 승인 이미지로 넣었다
            if path.is_file() and _below(path, d):
                return path
    return None


def _below(path: Path, folder: Path) -> bool:
    """path(링크·`..` 를 푼 자리)가 folder 아래인가."""
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


class CocoFormatError(RuntimeError):
    """COCO JSON 을 읽을 수 없다(깨진 JSON·UTF-8, 빠진 칸) — 어느 파일인지 말한다. 아무것도 넣지 않았다."""


def _load(f: Path) -> dict:
    try:
        data = json.loads(Path(f).read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CocoFormatError(f"시드 COCO {f} 를 읽지 못했습니다 ({type(exc).__name__}: {exc}) — 그 파일을 고치거나 시드 폴더에서 빼세요. "
                              "아무것도 넣지 않았습니다.") from exc
    if not isinstance(data, dict):
        raise CocoFormatError(f"시드 COCO {f} 가 COCO 꼴(맨 위가 사전)이 아닙니다 — 그 파일을 고치거나 시드 폴더에서 빼세요.")
    return data


def _form_error(f: Path, exc: Exception) -> CocoFormatError:
    return CocoFormatError(f"시드 COCO {f} 의 칸이 COCO 꼴이 아닙니다 ({type(exc).__name__}: {exc}) — 그 파일을 고치거나 시드 폴더에서 "
                           "빼세요. 아무것도 넣지 않았습니다.")


def category_names(files: list[Path]) -> list[str]:
    """COCO 카테고리에서 클래스 이름을 순서대로 뽑는다.

    Roboflow 는 0번에 프로젝트 이름 같은 더미 상위 카테고리를 넣고 실제 클래스를
    1번부터 매기는 일이 잦다. supercategory 가 'none' 인 항목은 그 더미로 보고 건너뛴다.
    """
    for f in files:
        data = _load(f)
        try:
            cats = sorted(data.get("categories", []), key=lambda c: c["id"])
            names = [
                str(c["name"])
                for c in cats
                if str(c.get("supercategory", "")).lower() != "none" or len(cats) == 1
            ]
        except (KeyError, TypeError, AttributeError) as exc:
            raise _form_error(f, exc) from exc
        if names:
            return names
    return []


def _size(v) -> int:
    """이미지의 width·height 칸 — 정수로 못 읽거나 유한하지 않으면 0(크기 없음으로 알린다)."""
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return 0
    return int(f) if math.isfinite(f) else 0


def _to_box(cls: int, bbox, w: int, h: int) -> tuple[Box | None, str | None]:
    """COCO bbox(픽셀 x·y·너비·높이) → (박스, 넣으면 안 되는 까닭). 아주 작은 박스(1e-4 이하)는 (None, None) — 전처럼 뺀다."""
    try:
        x, y, bw, bh = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None, f"bbox {bbox!r} 가 숫자 네 개가 아닙니다"
    if not all(math.isfinite(v) for v in (x, y, bw, bh)):
        return None, f"bbox {bbox!r} 에 유한하지 않은 값이 있습니다"
    box = Box(cls, (x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h, None, "seed").clamped()
    if not (box.w > 0 and box.h > 0):
        return None, (f"bbox {bbox!r} 가 이미지({w}×{h}) 안에 넓이가 없습니다 — 너비·높이가 0 이하이거나 이미지 밖입니다")
    return (box, None) if box.is_valid() else (None, None)


def _id_key(v):
    """id 견주기의 열쇠 — 글자와 숫자를 가른다(dict 는 1 과 1.0 을 같게, 1 과 "1" 을 다르게 본다 — 글자 id 도 같은 꼴끼리만)."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise TypeError(f"id 가 숫자나 글자가 아닙니다: {v!r}")
    return ("str" if isinstance(v, str) else "num", v)


def _check_ids(f: Path, data: dict) -> None:
    """이미지·카테고리 id 가 겹치거나, annotation 이 없는 이미지·카테고리 id 를 가리키면 그 파일 전체를 멈춘다(CocoFormatError).

    시드는 검수 없이 승인으로 들어간다 — 전에는 그런 annotation 을 조용히 버려(`image_id` 가 "1" 처럼 글자로 적혀 이미지 1 과
    어긋난 것 포함) 박스가 빠진 장이 승인되거나, 같은 id 의 두 이미지가 같은 박스를 받았다(2026-12-20 4차 전체 리뷰 P2-03).
    id 는 글자와 숫자를 가른다(JSON 의 1 과 "1" 은 다르다 — 1 과 1.0 은 아래 dict 찾기처럼 같다)."""
    images, cats = data.get("images", []), data.get("categories", [])
    for what, rows in (("이미지", images), ("카테고리", cats)):
        seen: set = set()
        for row in rows:
            key = _id_key(row["id"])
            if key in seen:
                raise CocoFormatError(f"시드 COCO {f} 에 {what} id {row['id']!r} 가 두 번 나옵니다 — 그 파일을 고치거나 시드 폴더에서 "
                                      "빼세요. 아무것도 넣지 않았습니다.")
            seen.add(key)
    image_ids = {_id_key(i["id"]) for i in images}
    cat_ids = {_id_key(c["id"]) for c in cats}
    stray_img, stray_cat = [], []
    for a in data.get("annotations", []):
        if _id_key(a["image_id"]) not in image_ids:
            stray_img.append(a.get("id", "?"))
        if _id_key(a["category_id"]) not in cat_ids:
            stray_cat.append(a.get("id", "?"))
    for what, ids in (("images 에 없는 image_id", stray_img), ("categories 에 없는 category_id", stray_cat)):
        if ids:
            shown = ", ".join(map(repr, ids[:5])) + (f" 외 {len(ids) - 5}개" if len(ids) > 5 else "")
            raise CocoFormatError(f"시드 COCO {f} 의 annotation {len(ids)}개가 {what} 를 가리킵니다(annotation id {shown} — 번호의 "
                                  "형(글자·숫자)까지 같아야 합니다) — 그 파일을 고치거나 시드 폴더에서 빼세요. 아무것도 넣지 "
                                  "않았습니다.")


def read_coco(root: Path, class_index: dict[str, int]) -> tuple[list[CocoRecord], CocoReport]:
    """COCO JSON 들을 읽어 이미지별 박스 목록으로.

    class_index 는 {클래스 이름(소문자): 인덱스}. 여기에 없는 카테고리는 버리고 보고한다.
    """
    report = CocoReport()
    records: list[CocoRecord] = []

    for jf in find_annotation_files(Path(root)):
        report.files.append(jf)
        data = _load(jf)
        base = jf.parent
        try:
            _check_ids(jf, data)
            cats = {c["id"]: str(c["name"]) for c in data.get("categories", [])}
            by_image: dict[int, list] = {}

            for a in data.get("annotations", []):
                name = cats[a["category_id"]]          # 정의된 번호인지는 _check_ids 가 봤다
                cls = class_index.get(name.strip().lower())
                if cls is None:
                    report.unknown_categories[name] = report.unknown_categories.get(name, 0) + 1
                    continue
                by_image.setdefault(a["image_id"], []).append((cls, a.get("bbox")))

            for im in data.get("images", []):
                path = _resolve_image(base, str(im["file_name"]))
                if path is None:
                    report.missing_images.append(im["file_name"])
                    continue
                w, h = _size(im.get("width")), _size(im.get("height"))
                if w <= 0 or h <= 0:                   # 크기가 0·없음이면 좌표를 나눌 수 없다(전에는 ZeroDivisionError 로 스캔이 멈췄다)
                    report.missing_images.append(f"{im['file_name']} (크기 {im.get('width')}×{im.get('height')})")
                    continue
                boxes: list[Box] = []
                bad = None
                for cls, bbox in by_image.get(im["id"], []):
                    box, why = _to_box(cls, bbox, w, h)
                    if why:
                        bad = bad or why
                    elif box is None:
                        report.dropped_invalid += 1
                    else:
                        boxes.append(box)
                records.append(CocoRecord(path=path, width=w, height=h, boxes=boxes, bad=bad))
                if bad:
                    continue                           # 넣는 쪽이 넣지 않고 알린다 — 이미지·박스 수에 세지 않는다
                report.images += 1
                report.boxes += len(boxes)
        except (KeyError, TypeError, AttributeError) as exc:
            raise _form_error(jf, exc) from exc

    return records, report
