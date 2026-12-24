"""승인된 라벨로 YOLO 데이터셋을 만들고 학습한다.

데이터셋은 매번 config 의 data.dataset(가시광은 data/visible/dataset) 아래에 새로
빌드된다. 이미지는 복사한다 — 하드링크는 원본까지 덮어써질 수 있어 기본으로 끈다
(`_link_or_copy`, CLAUDE.md 함정 3).

train/val/test 배정은 DB(`images.split`)에 고정돼 있다(`split.py`). 검수가 쌓여 데이터가
늘어나도 기존 이미지는 제자리에 남아 성능 비교가 의미를 가진다. 같은 DB 로 다시 빌드하면
결과가 똑같다는 뜻이기도 하다(`ensure_resume_dataset`).
"""

from __future__ import annotations

import filecmp
import hashlib
import json
import re
import sys
import os
import shutil
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Iterator
from typing import Callable

import yaml

from .config import Config, inside, resolve
from .eta import EpochClock
from .folder_lock import hold as _hold_folder
from .masks import IGNORE_DIR, UNREADABLE, paints, split_boxes, write_ignore, write_masked
from .split import SplitReport, ensure_splits
from .store import Store
from .yolo_io import write_yolo_txt


@dataclass
class BuildReport:
    train: int = 0
    val: int = 0
    test: int = 0
    boxes: int = 0
    per_class: dict[str, int] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    data_yaml: Path | None = None
    split: SplitReport | None = None
    masked: int = 0             # 가릴 영역을 칠해 쓴 이미지 (masks.py)
    mask_dropped: int = 0       # 그 영역에 반 이상 가려져 학습 라벨에서 뺀 박스
    masked_test: int = 0        # 영역이 있는 test 이미지 — 칠하지 않고 그 자리를 채점에서 뺀다(ignore/ 그림, 11-24)
    classes: list[str] = field(default_factory=list)                    # DB 의 클래스 목록(박스가 없는 클래스도 알리려고)
    per_split: dict[str, dict[str, int]] = field(default_factory=dict)  # 클래스 → {train, val, test} 라벨 파일에 쓴 박스 수
    val_borrowed: bool = False  # val 이 비어 train 한 장을 빌려 썼다(아래 build_dataset) — val 에 없는 클래스는 따지지 않는다
    val_missing: int = 0        # val 로 배정됐는데 원본이 없어 뺀 이미지 — 그래서 val 이 비면 빌리지 않고 멈춘다
    late: int = 0               # 분할을 정한 뒤 만드는 사이 승인돼 분할이 없는 이미지 — 이번 세트에서 뺐다(다음 학습이 넣는다)

    def class_gaps(self) -> list[str]:
        """학습 전에 눈여겨볼 것 — **분할마다 박스가 하나도 없는 클래스**. 숫자로 확인되는 것만 적는다.

        분할이 카메라째라 드문 클래스는 한 분할에만 들어가기 쉽다(카메라 한 대에만 있는 클래스는 반드시 그렇다). 박스가 train 에
        없으면 그 클래스는 배우지 못하고, val 에 없으면 best.pt 고르기(val mAP)에 반영되지 않고, test 에 없으면 test 점수가 없다.
        전에는 요약이 클래스별 합계만 보여 줘서 학습이 끝난 뒤 점수표를 보고야 알았다. 검수 화면 '데이터 점검' 의 '눈여겨볼 것'
        과 같은 내용이다 — 다만 분할은 학습을 시작할 때 정해지니, 처음 학습하는 데이터는 여기서 처음 보인다.
        """
        cnt = {name: self.per_split.get(name, {}) for name in [*self.classes, *(n for n in self.per_split if n not in self.classes)]}
        total = {name: sum(c.values()) for name, c in cnt.items()}
        out = []
        none = [n for n in cnt if not total[n]]
        if none:
            out.append(f"[알림] 박스가 없는 클래스: {', '.join(none)} — 모델이 이 클래스를 내지 못합니다")
        untrained = [n for n in cnt if total[n] and not cnt[n].get("train")]
        if untrained:
            where = ", ".join(f"{n}({' · '.join(f'{s} {cnt[n][s]}' for s in ('val', 'test') if cnt[n].get(s))})" for n in untrained)
            out.append(f"[경고] train 에 박스가 없는 클래스: {where} — 이 클래스는 배우지 못합니다")
        if not self.val_borrowed:
            blind = [n for n in cnt if total[n] and not cnt[n].get("val")]
            if blind:
                out.append(f"[알림] val 에 박스가 없는 클래스: {', '.join(blind)} — best.pt 고르기(val mAP)에 반영되지 않습니다")
        if self.test:
            unscored = [n for n in cnt if total[n] and not cnt[n].get("test")]
            if unscored:
                out.append(f"[알림] test 에 박스가 없는 클래스: {', '.join(unscored)} — test 점수가 나오지 않습니다")
        return out

    def summary(self) -> str:
        lines = [
            f"학습셋 {self.train}장 / 검증셋 {self.val}장"
            + (f" / 테스트셋 {self.test}장 (학습에 쓰지 않음)" if self.test else "")
            + f" (박스 {self.boxes}개)",
            "클래스별 박스 수: "
            + (
                ", ".join(f"{k}={v}" for k, v in sorted(self.per_class.items()))
                or "(없음)"
            ),
        ]
        if self.val_borrowed:
            lines.append("  [알림] val 배정이 없어 train 1장을 검증셋으로 빌려 썼습니다 — best.pt 는 학습한 그림의 점수로 골라지고, "
                         "검증 점수는 일반화 성능이 아닙니다(승인이 늘면 다음 학습부터 val 이 따로 생깁니다)")
        if self.missing:
            lines.append(f"  원본이 사라진 이미지 {len(self.missing)}장은 건너뜀")
        if self.late:
            lines.append(f"  만드는 사이 승인돼 분할이 아직 없는 이미지 {self.late}장은 이번 세트에서 뺐습니다(다음 학습이 넣습니다)")
        if self.masked or self.masked_test:
            lines.append(f"가릴 영역: {self.masked}장을 회색(114)으로 칠해 썼고, 반 이상 가려진 박스 "
                         f"{self.mask_dropped}개는 라벨에서 뺐습니다 (DB 박스는 그대로)")
        if self.masked_test:
            lines.append(f"  test 이미지 {self.masked_test}장은 칠하지 않고 그 자리를 채점에서 뺍니다 "
                         f"({IGNORE_DIR}/test/ — 평가는 실제 화면 그대로)")
        if self.split is not None:
            lines.append(self.split.summary())
        lines.extend(self.class_gaps())
        return "\n".join(lines)


def _link_or_copy(src: Path, dst: Path, *, hardlink: bool = False) -> None:
    """학습 데이터셋으로 이미지를 가져온다.

    hardlink=True 는 용량을 아끼지만 원본과 같은 실체를 가리킨다. Ultralytics 는
    스캔 중 깨진 JPEG 을 발견하면 그 자리에 다시 저장하므로(corrupt JPEG restored
    and saved), 하드링크를 쓰면 원본 이미지까지 덮어써진다. 기본은 복사.
    """
    if dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if hardlink:
        try:
            os.link(src, dst)  # 같은 NTFS 볼륨이면 즉시, 추가 용량 0
            return
        except OSError:
            pass
    shutil.copy2(src, dst)


def _beside(root: Path, tag: str) -> Path:
    """데이터셋 폴더 옆의 작업 폴더 — 같은 디스크라 이름 바꾸기로 바꿔 끼울 수 있다(`dataset.building`·`dataset.old`)."""
    return root.with_name(f"{root.name}.{tag}")


_lock_held = threading.local()      # 이 스레드가 쥔 세트 잠금(경로) — 같은 스레드 안의 겹친 쥐기(train → build_dataset)는 그대로 지나간다


@contextmanager
def dataset_lock(cfg: Config) -> Iterator[None]:
    """학습 세트(`cfg.dataset`)를 만들거나 그것으로 학습하는 동안 쥐는 잠금 — 옆의 `<이름>.lock` 파일(OS 파일 잠금, 남겨 둔다 —
    folder_lock.py 머리말). 이미 다른 프로세스·스레드가 쥐었으면 기다리지 않고 `FolderBusy`.

    작업 큐의 GPU 자리(`jobs._claim_gpu`)는 한 프로세스 안의 잠금이라, 검수 서버가 학습하는 동안 명령줄 `labeler.py train` 을 돌리거나
    서버를 둘 띄우면 둘이 같은 `<세트>.building` 을 지우고 쓰고, 한쪽이 학습하는 세트를 다른 쪽이 바꿔 끼웠다(원본·DB 는 그대로 —
    2026-12-18 Gemini 2차 리뷰; 그 전 리뷰에서 'GPU 자리로 이미 하나만 돈다' 고 넘긴 것은 틀렸다)."""
    path = _beside(cfg.dataset, "lock")
    key = os.path.normcase(os.path.abspath(path))
    held = getattr(_lock_held, "paths", None)
    if held is None:
        held = _lock_held.paths = set()
    if key in held:
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with _hold_folder(path, f"다른 학습(검수 서버나 명령줄)이 학습 세트 {cfg.dataset} 를 만들거나 그것으로 학습하는 중입니다 — "
                            "아무것도 바꾸지 않았습니다. 그 학습이 끝난 뒤 다시 하세요."):
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)


# 학습이 데이터셋 안에 남기는 캐시 — 지워도 다음 학습이 다시 만든다(.npy 는 Windows `cache: disk` 의 이미지 캐시로 수 GB,
# .cache 는 Ultralytics 의 라벨 캐시). 새 세트를 옆에 만드는 동안 옛 세트의 이것까지 두면 디스크를 그만큼 더 쓴다.
_CACHE_SUFFIXES = (".npy", ".cache")
# Ultralytics 가 그림으로 읽는 확장자(`ultralytics.data.utils.IMG_FORMATS`, 8.4.228) — 빌린 val 판정(`_pictures`)이 센다. wsl/dataset_fingerprint.py 의 PICTURE_FORMATS 와 같게
_PICTURE_FORMATS = frozenset({"avif", "bmp", "dng", "heic", "heif", "jp2", "jpeg", "jpg", "mpo", "png", "tif", "tiff", "webp"})


def _drop_caches(root: Path) -> None:
    if not root.is_dir():
        return
    for p in root.rglob("*"):
        if p.suffix in _CACHE_SUFFIXES and p.is_file():
            p.unlink(missing_ok=True)


# 학습 세트 폴더의 표식 — 이 프로그램이 **이 DB 로** 만든 세트라는 뜻. 만들기는 옛 세트·옆 폴더를 통째로 지우니(`_swap_in`·
# `build_dataset`) 우리 것으로 알아볼 수 없는 폴더는 지우지 않는다(`_folder_problem`). 내보내기의 `export_info.json` 과 같은 까닭이다.
DATASET_MARKER = ".autolabel_dataset.json"
_DATASET_ENTRIES = frozenset({"images", "labels", IGNORE_DIR, "data.yaml", DATASET_MARKER})
_SET_DIRS = ("images", "labels", IGNORE_DIR)                 # 세트가 파일을 두는 폴더(그 안의 이름은 모두 `dataset_stem` 꼴)
_SET_STEM = re.compile(r"__[0-9a-f]{8}$")                     # dataset_stem 이 붙이는 꼬리 — 표식 없는 옛 세트를 알아보는 데 쓴다


def dataset_folder_problem(cfg: Config) -> str | None:
    """학습 세트 자리(`data.dataset`)나 그 옆 작업 폴더가 그림 폴더·DB 폴더와 겹치면 그 설명(아니면 None).

    만들기는 그 자리를 통째로 지우고 새로 놓는다 — 설정에서 그 자리를 미라벨·정리·시드 폴더(또는 그 위)로 적으면 원본이 지워졌다
    (2026-12-12 리뷰 01). DB 폴더 **안**(기본 `data/<프로젝트>/dataset`)은 괜찮다 — 그 아래의 그림 폴더는 따로 본다. 내보내기의
    `export.project_overlap` 과 같은 규칙이다."""
    base = cfg.db.parent
    roots = cfg.image_roots()
    root = cfg.dataset
    for path in (root, _beside(root, "building"), _beside(root, "old")):
        for r in roots:
            if inside(r, [path]):                       # 세트 자리가 그 폴더를 품는다(같은 자리 포함)
                return f"학습 세트 자리 {path} 가 프로젝트 데이터 폴더 {r} 와 같거나 그 위입니다"
            if r != base and inside(path, [r]):         # 미라벨·정리·시드 폴더 안
                return f"학습 세트 자리 {path} 가 프로젝트 데이터 폴더 {r} 안입니다"
    return None


def _same_place(a: Path, b: Path) -> bool:
    """같은 파일 자리인가 — 둘 다 있으면 `os.path.samefile`(대소문자·링크), 아니면 정규화한 절대경로 글자로."""
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _marker_for(cfg: Config, final: Path) -> dict:
    """세트에 남길 표식 — DB 의 절대경로와 **세트 기준 상대경로**(`db_rel`). 프로젝트 폴더를 통째로 옮기면 절대경로는 옛 자리를 가리키지만
    상대경로는 그대로 맞는다. 드라이브가 다르면(Windows) 상대경로가 없어 적지 않는다."""
    info = {"made_by": "autolabel", "db": str(cfg.db)}
    try:
        info["db_rel"] = os.path.relpath(cfg.db, final).replace(os.sep, "/")
    except ValueError:
        pass
    return info


def _read_marker(folder: Path) -> dict | None:
    """읽을 수 있는 표식(`made_by: autolabel` 인 JSON 사전)이면 그 사전, 없거나 깨졌으면 None."""
    try:
        info = json.loads((folder / DATASET_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("made_by") == "autolabel" else None


def _folder_problem(folder: Path, final: Path, db: Path) -> str | None:
    """`folder`(세트 자리·`.building`·`.old`)를 통째로 지우면 안 되는 까닭 — 지워도 되면 None (2026-12-13 후속 리뷰 P1, 사용자 결정:
    **소유가 불분명하면 지우기보다 멈춘다**). 전에는 표식 파일이 있기만 하면, 또는 맨 위 이름이 세트의 것뿐이면 우리 것으로 봐서 개인
    사진만 든 `images/`·다른 프로젝트의 세트·깨진 표식이 든 폴더가 지워졌다(임시 폴더에서 재현).

    - **표식이 있으면** 그 표식이 이 DB(`db`)를 가리켜야 한다 — 적힌 절대경로나 세트 기준 상대경로(`db_rel`, `final` 기준 — 옆 폴더는
      형제라 같다) 가운데 하나가 같은 자리. 적힌 다른 DB 가 **지금 없어도 지우지 않는다** — 외장 드라이브를 뺐거나 이름을 바꾼 것과
      가를 수 없다.
    - **표식이 없거나 깨졌으면**(표식 전의 옛 세트·표식을 쓰다 멈춘 `.building`) 모양으로 본다 — 맨 위가 세트의 이름뿐이고,
      images·labels·ignore 안의 파일 이름이 모두 `dataset_stem` 꼴(`이름__<8자리>` — 학습 캐시 `.npy`·`.cache` 는 뺀다)이고, data.yaml 이
      있으면 그 `path` 의 끝 이름이 최종 자리와 같다(전체 경로가 아니라 이름 — 다른 드라이브로 옮긴 옛 세트도 알아보게).
    """
    if not folder.exists():
        return None
    generic = f"{folder} 에 이 프로그램이 만든 학습 세트가 아닌 것이 있어 지우지 않습니다"
    if not folder.is_dir():
        return generic
    info = _read_marker(folder)
    if info is not None:
        recorded = info.get("db")
        places = [Path(recorded)] if isinstance(recorded, str) and recorded else []
        rel = info.get("db_rel")
        if isinstance(rel, str) and rel:
            places.append(final / rel)
        if any(_same_place(p, db) for p in places):
            return None
        return (f"{folder} 는 다른 DB({recorded or '적히지 않음'})로 만든 학습 세트라고 표시돼 있어 지우지 않습니다 — 그 DB 가 지금 "
                "안 보여도(외장 드라이브를 뺐거나 폴더 이름을 바꿨을 수 있다) 그 프로젝트의 세트일 수 있습니다")
    for p in folder.iterdir():
        if p.name not in _DATASET_ENTRIES or p.is_dir() != (p.name in _SET_DIRS):
            return generic
    for sub in _SET_DIRS:
        for p in (folder / sub).rglob("*"):
            if p.is_dir() or p.suffix in _CACHE_SUFFIXES:
                continue
            if not _SET_STEM.search(p.stem):
                return generic
    spec = folder / "data.yaml"
    if not spec.is_file():
        return None                                     # 멈춘 만들기의 잔재(세트 이름의 그림·라벨만)
    try:
        path = (yaml.safe_load(spec.read_text(encoding="utf-8")) or {}).get("path")
    except (OSError, ValueError, yaml.YAMLError, AttributeError):
        return generic
    name = str(path or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return None if name and name.casefold() == final.name.casefold() else generic


# 학습 폴더에 남기는 '이 학습이 쓴 세트' 기록(이어 학습이 견준다). WSL 은 복사한 사본 옆에 같은 이름으로 두고 `train_wsl.py` 가 학습
# 폴더로 옮긴다(그 스크립트의 RUN_RECORD — 고치면 둘 다).
RUN_DATASET = "dataset_fingerprint.json"
# 2: 그림·ignore 도 내용 전부(2026-12-13) · 3: data.yaml 의 train·val·test 가 가리키는 곳도(2026-12-18). 번호가 다른 기록(없으면 1 — 크기만
# 쟀다)은 지문을 견주지 않는다 — 클래스와 val 빌림만 본다
RECORD_VERSION = 3


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _class_names(root: Path) -> list[str] | None:
    """data.yaml 의 클래스 이름을 번호 순서의 목록으로(사전·목록 둘 다 받는다). 못 읽으면 None."""
    try:
        names = (yaml.safe_load((root / "data.yaml").read_text(encoding="utf-8")) or {}).get("names")
    except (OSError, ValueError, yaml.YAMLError, AttributeError):
        return None
    if isinstance(names, dict):
        try:
            return [str(names[k]) for k in sorted(names, key=int)]
        except (TypeError, ValueError):
            return None
    return [str(n) for n in names] if isinstance(names, list) else None


def _split_entries(root: Path) -> dict[str, list[str]]:
    """data.yaml 의 train·val·test 가 가리키는 곳 — 세트 폴더 기준 글자(`images/val`)로. 적히지 않은 분할은 빠진다. `path` 는 담지 않는다
    (Windows 와 WSL 이 다르다 — 그 아래를 가리키는 절대경로는 상대경로로 바꾼다)."""
    try:
        spec = yaml.safe_load((root / "data.yaml").read_text(encoding="utf-8")) or {}
        base = str(spec.get("path") or "").replace("\\", "/").rstrip("/")
    except (OSError, ValueError, yaml.YAMLError, AttributeError):
        return {}
    out: dict[str, list[str]] = {}
    for split in ("train", "val", "test"):
        value = spec.get(split)
        rows = []
        for item in value if isinstance(value, list) else [value] if value else []:
            text = str(item).replace("\\", "/").rstrip("/")
            if base and text.startswith(base + "/"):
                text = text[len(base) + 1:]
            while text.startswith("./"):
                text = text[2:]
            rows.append(text)
        if rows:
            out[split] = rows
    return out


def _foreign_path(root: Path) -> str | None:
    """data.yaml 의 `path` 가 이 세트 폴더가 아닌 곳을 가리키면 그 글자(지문에 섞는다), 비었거나 이 폴더면 None. Ultralytics 는 `path`
    아래의 train·val 을 읽으니 다른 곳을 가리키면 이 폴더를 잰 지문이 학습이 읽을 것과 다르다(2026-12-18 2차 리뷰 P2-03 — 전에는 `path`
    만 고친 세트의 지문이 같아 이어 학습이 말없이 다른 그림으로 이어졌다). 이 폴더를 가리키는 세트(만든 세트·WSL 사본 — 둘 다 제 자리의
    절대경로를 적는다)는 지문이 전과 같다(`RECORD_VERSION` 그대로). 상대경로는 Ultralytics 처럼 지금 폴더 기준으로 보고, 없으면 그쪽은
    datasets_dir 기준으로 읽으니 다른 곳으로 친다."""
    try:
        spec = yaml.safe_load((root / "data.yaml").read_text(encoding="utf-8")) or {}
        text = str(spec.get("path") or "").strip()
    except (OSError, ValueError, yaml.YAMLError, AttributeError):
        return None
    if not text:
        return None                                         # 비면 data.yaml 이 든 폴더 — 이 폴더다
    try:
        if os.path.samefile(text, root):
            return None
    except (OSError, ValueError):                           # 없는 곳·못 여는 곳 — 이 폴더가 아니다
        pass
    return text.replace("\\", "/").rstrip("/")


def _is_picture(name: str) -> bool:
    _, dot, ext = name.rpartition(".")
    return bool(dot) and ext.lower() in _PICTURE_FORMATS


def _pictures(root: Path, files: dict[str, Path], entries: list[str]) -> set[str]:
    """그 분할이 가리키는 그림의 파일 이름 — 폴더면 그 아래의 그림, `.txt` 목록이면 적힌 이름. **Ultralytics 가 그림으로 읽는 확장자만**
    센다(`_PICTURE_FORMATS` — 그림이 아닌 파일 하나(`desktop.ini`)가 val 에 들면 'val 이 모두 train 에 있다' 가 거짓이 돼 빌린 val 을 못 알아봤다,
    2026-12-21 5차 전체 리뷰 P2-02)."""
    out: set[str] = set()
    for entry in entries:
        if entry.endswith(".txt"):
            try:
                lines = (root / entry).read_text(encoding="utf-8").splitlines()
            except (OSError, ValueError):
                continue
            out |= {ln.strip().replace("\\", "/").rsplit("/", 1)[-1] for ln in lines if ln.strip()}
        else:
            head = "" if entry in ("", ".") else entry + "/"
            out |= {rel.rsplit("/", 1)[-1] for rel in files if rel.startswith("images/") and rel.startswith(head)}
    return {name for name in out if _is_picture(name)}


def dataset_record(root: Path) -> dict:
    """학습 세트의 기록 — 내용 지문·클래스 이름(번호 순서)·val 을 train 에서 빌렸는가. **`wsl/dataset_fingerprint.py` 와 같은 값을
    낸다**(그 스크립트가 WSL 사본을 WSL 안에서 잰다 — 고치면 둘 다, `tests/test_resume_dataset.py`).

    지문은 images·labels·ignore 의 파일마다 '세트 안 경로 + 내용의 SHA-256' 을 경로 **글자** 순서로 이은 것과 data.yaml 의 클래스 이름·
    train·val·test 가 가리키는 곳의 SHA-256 이다 — 파일이 그대로여도 `val: images/train` 으로 고치면 다른 세트다(2026-12-18 리뷰)
    (Windows 의 Path 비교는 대소문자를 안 가려 WSL 과 순서가 달라질 수 있다). 학습 캐시(.npy·.cache)와 표식은 뺀다(학습이 만들고
    지운다). 2026-12-12 리뷰 04 에서 라벨 바이트를, 2026-12-13 후속 리뷰 P2 에서 그림·ignore 도 내용 전부를 넣었다 — 전에는 크기만 봐서
    크기가 같은 채 바뀐 그림을 못 갈랐다. 승인 508장·747MB 를 통째로 해시하는 데 Windows 2.0초(캐시에 있으면 0.7초)·WSL 1.9초였다(같은 날
    실측 — 사용자 결정 '비용이 크지 않으면 앞뒤 64KB 대신 전체').
    val 을 빌렸는지는 **data.yaml 이 실제로 가리키는 그림**으로 안다 — 빌린 세트만 val 의 그림이 모두 train 에도 있다(`_write_dataset`).
    """
    files: dict[str, Path] = {}
    for sub in _SET_DIRS:
        base = root / sub
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and p.suffix not in _CACHE_SUFFIXES:
                    files[p.relative_to(root).as_posix()] = p
    splits = _split_entries(root)
    lists = {e: root / e for rows in splits.values() for e in rows if e.endswith(".txt") and (root / e).is_file()}
    measured = files | lists
    h = hashlib.sha256()
    for rel in sorted(measured):
        h.update(rel.encode("utf-8") + b"\0" + _file_sha256(measured[rel]).encode("ascii") + b"\n")
    names = _class_names(root)
    h.update(json.dumps([names, splits], ensure_ascii=False, sort_keys=True).encode("utf-8"))
    foreign = _foreign_path(root)
    if foreign is not None:                                 # 다른 곳을 가리키는 세트만 — 늘 쓰는 세트의 지문은 그대로
        h.update(b"\0path\0" + foreign.encode("utf-8"))
    val = _pictures(root, files, splits.get("val", ["images/val"]))
    train = _pictures(root, files, splits.get("train", ["images/train"]))
    return {"version": RECORD_VERSION, "fingerprint": h.hexdigest(), "names": names,
            "val_borrowed": bool(val) and val <= train}


def dataset_fingerprint(root: Path) -> str:
    """학습 세트의 내용 지문(`dataset_record` 의 fingerprint)."""
    return dataset_record(root)["fingerprint"]


def record_run_dataset(run_dir: Path, record: dict) -> None:
    """이 학습이 쓴 세트의 기록(`dataset_record`)을 학습 폴더에 남긴다 — **학습이 시작될 때**(학습 폴더가 정해지는 시작 콜백) 불러
    강제로 끊겨도 남게 한다. 이어 학습이 지금 세트와 견준다(`check_resume_record`)."""
    try:
        Path(run_dir).mkdir(parents=True, exist_ok=True)
        (Path(run_dir) / RUN_DATASET).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:              # 기록을 못 남겨도 학습은 한다 — 이어 학습이 장수·체크포인트의 클래스로만 견주게 된다
        print(f"[경고] 학습 세트 기록을 남기지 못했습니다({exc}) — 이어 학습 때 세트가 바뀌었는지는 장수로, 클래스는 체크포인트로만 "
              "봅니다.", flush=True)


def _run_record(run_dir: Path) -> dict | None:
    try:
        rec = json.loads((Path(run_dir) / RUN_DATASET).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _ckpt_names(ckpt: Path) -> list[str] | None:
    """체크포인트에 든 클래스 이름(번호 순서) — 학습을 시작할 때의 data.yaml 이름이다. 못 읽으면 None."""
    from .classmap import read_model_info

    try:
        names = read_model_info(ckpt)["names"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return [str(names[k]) for k in sorted(names)] if isinstance(names, dict) else None


BORROWED_MARK = "val_borrowed.mark"        # 이 학습의 어느 단계든 val 을 빌렸다 — 학습 폴더에 남는다(check_resume_record)


def check_resume_record(then: dict | None, now: dict, *, ckpt: Path | None = None, run_dir: Path | None = None) -> bool:
    """이어 학습 전에 — 학습을 시작할 때의 세트 기록(`then`, 학습 폴더의 `RUN_DATASET`)과 지금 쓸 세트(`now`, `dataset_record`)를
    견준다. val 을 train 에서 빌린 학습인지 돌려준다. Windows(`ensure_resume_dataset`)와 WSL(`wsl_train.train` — `now` 는 **WSL 사본을
    WSL 안에서 다시 잰 값**)이 함께 쓴다.

    사용자 결정(2026-12-13 후속 리뷰 P2): **클래스 이름·순서·개수가 다르면 막는다**(RuntimeError — 이어 학습은 모델의 출력 번호를 그대로
    쓰니 다른 클래스를 배운다). **그림·라벨만 다르면 경고**하고 이어 간다. 클래스를 적지 않던 기록·기록이 없는 학습은 체크포인트(`ckpt`)의
    클래스 이름과 견준다. **val 을 빌린 학습은 이어서도 빌린 학습이다** — 기록이 빌렸거나 지금 세트가 빌렸으면 참(운영 가중치 승격 —
    `promote_if_finished`). **한 번 빌린 이어 학습도 그 뒤 내내 빌린 학습이다**: `run_dir` 를 주면 빌렸을 때 그 폴더에 `BORROWED_MARK`
    를 남기고, 다음 이어 학습은 그것도 본다(2026-12-21 5차 전체 리뷰 P2-01 — 첫 이어 학습이 빌린 val 로 고른 best.pt 가, 둘째 이어
    학습의 val 이 다시 독립이라는 이유로 운영 가중치로 올라갈 수 있었다). Windows·WSL 이 함께 쓴다(WSL 은 `\\wsl.localhost` 의 학습 폴더).
    """
    names_then = then.get("names") if then else None
    if names_then is None and ckpt is not None:
        names_then = _ckpt_names(ckpt)
    names_now = now.get("names")
    if names_then is not None and list(names_then) != list(names_now or []):
        raise RuntimeError(
            f"세트의 클래스가 이 학습을 시작할 때와 달라 이어 학습하지 않습니다 — 그때 {list(names_then)}, 지금 {names_now}. 이어 학습은 "
            "모델의 출력 번호를 그대로 쓰므로 클래스 이름·순서·개수가 바뀌면 다른 클래스를 배웁니다. 새로 학습하세요.")
    if then and then.get("version") == RECORD_VERSION and then.get("fingerprint"):
        if then["fingerprint"] == now.get("fingerprint"):
            print("  세트가 이 학습을 시작할 때와 같습니다(지문 일치).", flush=True)
        else:
            print(
                "\n[경고] 세트가 이 학습을 시작할 때의 세트와 다릅니다(그림·라벨 가운데 무엇이 바뀜 — 그 사이 세트를 다시 만들었거나 사본이 "
                "바뀌었습니다). 이어 학습하면 앞 epoch 와 뒤 epoch 의 검증 점수를 같은 조건으로 견줄 수 없고, best.pt 고르기도 두 세트에 "
                "걸칩니다. 새로 학습하는 편이 깔끔합니다.\n",
                flush=True,
            )
    elif then:
        print("  이 학습의 세트 기록은 옛 꼴이라(지문에 담은 것이 지금과 다르다) 내용은 견주지 않았습니다.", flush=True)
    else:
        print("  이 학습에는 세트 기록이 없어(기록을 남기기 전의 학습) 같은 세트인지 견주지 못했습니다.", flush=True)
    mark = Path(run_dir) / BORROWED_MARK if run_dir is not None else None
    borrowed = bool(then and then.get("val_borrowed")) or bool(now.get("val_borrowed"))
    if mark is not None:
        if mark.exists():
            borrowed = True
        elif borrowed:
            try:
                mark.write_text("val 을 train 에서 빌린 단계가 있다 — 이 학습의 best.pt 는 운영 가중치로 저절로 올리지 않는다\n",
                                encoding="utf-8")
            except OSError as exc:      # 못 남겨도 이번 이어 학습은 빌린 학습으로 친다 — 다음 이어 학습이 모를 뿐이다
                print(f"[경고] 빌린 val 표식을 남기지 못했습니다({exc}) — 다음 이어 학습은 이 단계를 모릅니다.", flush=True)
    if borrowed:
        print("  [알림] val 을 train 에서 빌린 학습입니다 — 끝까지 가도 운영 가중치가 이미 있으면 바꾸지 않습니다.", flush=True)
    return borrowed


def _check_dataset_folders(cfg: Config) -> None:
    """만들기 전에 — 지울 세 자리(세트·`.building`·`.old`)가 겹치거나 이 프로그램 것이 아니면 아무것도 지우기 전에 멈춘다."""
    clash = dataset_folder_problem(cfg)
    if clash:
        raise RuntimeError(f"{clash} — 학습 세트를 만들 때 그 자리를 통째로 지우므로 원본이 지워질 수 있습니다. "
                           "설정의 data.dataset 을 다른 폴더로 적으세요.")
    root = cfg.dataset
    for path in (root, _beside(root, "building"), _beside(root, "old")):
        problem = _folder_problem(path, root, cfg.db)
        if problem:
            raise RuntimeError(f"{problem} — 그 폴더를 옮기거나 비우거나(이 프로젝트의 세트가 맞으면 직접 지우고 다시 하세요), "
                               "설정의 data.dataset 을 다른 폴더로 적으세요.")


def _swap_in(work: Path, root: Path) -> None:
    """다 만든 `work` 를 `root` 자리에 바꿔 끼운다 — 옛 세트는 `root.old` 로 비켜 두었다가 끝나면 지운다. 바꿔 끼우다 실패하면
    옛 세트를 제자리로 돌린다(두 번의 이름 바꾸기 사이만 빈다)."""
    old = _beside(root, "old")
    if old.exists():
        shutil.rmtree(old)                  # 지난번에 못 지운 것 — 못 지우면 아무것도 바꾸기 전에 멈춘다
    if root.exists():
        root.rename(old)
    try:
        work.rename(root)
    except BaseException:
        if old.exists() and not root.exists():
            old.rename(root)
        raise
    shutil.rmtree(old, ignore_errors=True)


def dataset_stem(src: Path) -> str:
    """학습 세트에서 이 이미지의 파일 이름(확장자 빼고) — `<원래 stem>__<경로 sha1 앞 8자>`. 서로 다른 폴더의 동명 파일이 충돌하지
    않게 경로 해시를 덧붙인다. 세트를 되짚는 도구(`tools/build_vehicle_crops.py`)도 이것으로 맞춘다 — 바꾸면 옛 세트를 못 찾는다."""
    return f"{src.stem}__{hashlib.sha1(str(src).encode('utf-8')).hexdigest()[:8]}"


def unique_stem(src: Path, used: set[str]) -> str:
    """`dataset_stem` 이 이 세트에서 이미 쓴 이름(대소문자 무시 — Windows·macOS 는 같은 파일)과 겹치면 경로에 `#1`·`#2` … 를 붙여 해시를
    다시 낸다(꼴은 그대로 `<stem>__<8자리>` — `_SET_STEM`). 쓴 이름을 used 에 넣는다. 경로가 다른 두 그림의 이름(확장자 앞)과 해시 앞
    8자리가 같으면 그림·라벨이 같은 파일로 가 한쪽이 다른 쪽 라벨로 학습됐다(2026-12-18 2차 리뷰 P2-09 — 2^32 분의 1이라 겪기 어렵다).
    다시 낸 이름은 `tools/build_vehicle_crops.py` 가 경로로 되짚지 못하고 원래 이름으로 맞춘다."""
    stem = dataset_stem(src)
    k = 0
    while stem.casefold() in used:
        k += 1
        stem = f"{src.stem}__{hashlib.sha1(f'{src}#{k}'.encode('utf-8')).hexdigest()[:8]}"
    used.add(stem.casefold())
    return stem


def build_dataset(cfg: Config, store: Store) -> BuildReport:
    """DB 의 승인 라벨로 학습 세트(`cfg.dataset`)를 새로 만든다.

    **검사 → 옆 폴더(`<이름>.building`)에 만들기 → 바꿔 끼우기 (포터블 앱 4단계).** 그 전에는 옛 세트를 먼저 지우고
    검사했다 — 클래스·승인 라벨이 없거나 그림을 못 읽어 멈추면 세트가 없는 채로 남았다(DB·원본은 그대로라 데이터를 잃지는 않았다).
    이제는 도중에 멈추면 옛 세트가 그대로다. 옛 세트의 학습 캐시(`.npy`·`.cache`)만 만들기 전에 지운다 — 디스크를 두 벌만큼 쓰지
    않게(다음 학습이 다시 만든다). `data.yaml` 의 `path` 는 처음부터 최종 자리(`cfg.dataset`)로 적는다. 분할 배정(`ensure_splits`)은
    전처럼 DB 에 남는다."""
    root = cfg.dataset

    # 번호에 빈 자리가 있거나 승인 박스가 목록 밖 번호를 쓰면 분할·옛 세트를 건드리기 전에 멈춘다. 세트에 쓰는 이름은 이것이 아니라
    # _write_dataset 이 박스와 한 시점으로 읽은 것이다(store.approved_snapshot)
    if not store.label_classes():
        raise RuntimeError("클래스 목록이 비어 있습니다. 먼저 'scan'을 실행하세요.")

    # 승인이 있는지만 센다 — 행·박스는 분할을 마친 뒤 _write_dataset 이 한 시점으로 읽는다(전에는 여기서도 승인 이미지·박스를
    # 통째로 읽어 두고 비었는지만 본 뒤 버렸다, 2026-12-12 리뷰)
    if not store.counts().get("approved"):
        raise RuntimeError(
            "승인된 라벨이 하나도 없습니다. 시드 데이터를 넣고 'scan'을 실행하거나 "
            "검수 UI에서 이미지를 승인하세요."
        )

    # 다른 프로세스가 같은 세트를 만들거나 그것으로 학습하는 중이면 아무것도 지우기 전에 멈춘다(dataset_lock — train 이 이미 쥐었으면 그대로)
    with dataset_lock(cfg):
        _check_dataset_folders(cfg)         # 지우는 세 자리가 원본과 겹치거나 남의 폴더면 아무것도 지우기 전에 멈춘다(2026-12-12 리뷰 01)
        work = _beside(root, "building")
        if work.exists():
            shutil.rmtree(work)             # 지난번에 멈춘 만들기의 잔재
        _drop_caches(root)
        try:
            work.mkdir(parents=True)
            # 표식을 **먼저** 남긴다 — 도중에 멈춘 잔재도 다음 만들기가 제 것으로 알아보고 치운다(export._prepare 와 같은 까닭)
            (work / DATASET_MARKER).write_text(json.dumps(_marker_for(cfg, root), ensure_ascii=False), encoding="utf-8")
            report = _write_dataset(cfg, store, work, root)
            _swap_in(work, root)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)   # 바꿔 끼우기 전에 멈췄으면 옛 세트는 그대로다(_swap_in 이 되돌린다)
            raise
    return report


def _write_dataset(cfg: Config, store: Store, root: Path, final: Path) -> BuildReport:
    """`root`(옆 작업 폴더)에 세트를 쓴다. `final` 은 바꿔 끼운 뒤의 자리 — `data.yaml` 과 보고의 경로에 쓴다."""
    hardlink = bool(cfg.get("train.hardlink_images", False))
    report = BuildReport()

    # train/val 배정은 DB 에 고정돼 있다. 새로 승인된 것만 계층화로 채운다(split.py).
    assign, split_report = ensure_splits(cfg, store)
    report.split = split_report
    # 배정을 마친 **뒤에** 행·박스·가릴 영역·클래스 이름을 한 시점으로 다시 읽는다 — 전에는 분할 전에 읽은 행에 분할
    # 뒤 따로 읽은 영역을 붙여, 그 사이(옛 학습 캐시를 지우는 몇 초) 승인을 푼 이미지에서 `assign[id]` KeyError 로 학습이 멈추거나,
    # 고친 이미지가 옛 박스 + 새 영역으로 들어갔다. 분할은 그 시점의 행에 적힌 것(없으면 방금 배정한 것), 둘 다 없으면 그사이 승인된
    # 것이라 이번 세트에서 뺀다(다음 학습이 넣는다).
    records, masks, classes = store.approved_snapshot()
    report.classes = list(classes)
    root.mkdir(parents=True, exist_ok=True)

    used: set[str] = set()                      # 이 세트에서 쓴 파일 이름(unique_stem)
    for row, boxes in records:
        split = row.get("split") or assign.get(row["id"])
        if split is None:
            report.late += 1
            continue
        src = Path(row["path"])
        # 그림 폴더 검사(Config.image_file_ok)는 여기서 하지 않는다 — 학습 세트는 이 PC 에 머물고, DB 사본만 다른 폴더에 두고 원래
        # 그림을 가리키는 쓰임(실험 스크립트의 fold 세트 — runs/a0b_1128)이 있다(Gemini 리뷰 #3-2 를 대조하고 정함)
        if not src.exists():
            report.missing.append(str(src))
            report.val_missing += split == "val"
            continue

        stem = unique_stem(src, used)

        rects = masks.get(row["id"])
        if rects:
            # 반 이상 가려진 박스는 어느 분할이든 라벨에서 뺀다(masks.drops). 그림은 train·val 만 칠하고, test 는 원본 그대로
            # 두고 칠할 자리를 ignore/ 그림으로 남긴다 — 평가가 그 자리의 예측을 세지 않는다(masks.py 'test 의 영역', 11-24)
            boxes, dropped = split_boxes(boxes, rects)
            report.mask_dropped += len(dropped)
        try:
            if rects and paints(split):
                write_masked(src, root / "images" / split / f"{stem}.jpg", rects)
                report.masked += 1
            else:
                _link_or_copy(src, root / "images" / split / f"{stem}{src.suffix}", hardlink=hardlink)
                if rects:
                    write_ignore(src, root / IGNORE_DIR / split / f"{stem}.png", rects)
                    report.masked_test += 1
        except UNREADABLE as exc:
            if not rects:
                raise
            raise RuntimeError(f"가릴 영역을 칠하지 못했습니다 (id {row['id']}): {src}: {exc}") from exc
        write_yolo_txt(root / "labels" / split / f"{stem}.txt", boxes)

        if split == "val":
            report.val += 1
        elif split == "test":
            report.test += 1
        else:
            report.train += 1
        report.boxes += len(boxes)
        for b in boxes:
            name = classes[b.cls]               # 목록 밖 번호는 approved_snapshot 이 막았다
            report.per_class[name] = report.per_class.get(name, 0) + 1
            by = report.per_split.setdefault(name, {"train": 0, "val": 0, "test": 0})
            by[split if split in by else "train"] += 1

    if report.train == 0:
        raise RuntimeError(
            "학습셋이 비었습니다. 승인된 이미지가 너무 적거나 val_ratio가 큽니다."
        )
    if report.val == 0 and report.val_missing:
        # val 로 배정된 승인 이미지가 있었는데 원본이 다 사라졌다 — 빌려 쓰면 학습 그림으로 best.pt 를 고르고, 끝까지 가면 운영
        # 가중치까지 그것으로 바뀌었다(2026-12-12 리뷰 06). 처음 학습(val 배정이 아예 없다)과 갈라 멈춘다.
        raise RuntimeError(
            f"val 로 배정된 승인 이미지 {report.val_missing}장의 원본이 모두 없어 검증셋이 비었습니다 — train 그림을 val 로 빌려 쓰면 "
            "학습한 그림으로 best.pt 를 고르게 되어 학습하지 않습니다. 원본을 제자리에 돌려놓거나(경로가 바뀌었으면 labeler.py check), "
            "그 이미지들을 정리한 뒤 다시 하세요.")
    if report.val == 0:
        # 데이터가 아주 적을 때는 학습셋 일부를 검증에도 쓴다(val 배정이 하나도 없을 때만 — 위).
        # (과적합을 감지하지는 못하지만 학습 자체는 돌아간다.) 요약이 그렇다고 알린다(`summary`).
        report.val_borrowed = True
        (root / "labels" / "val").mkdir(parents=True, exist_ok=True)
        for p in sorted((root / "images" / "train").iterdir()):
            _link_or_copy(p, root / "images" / "val" / p.name, hardlink=hardlink)
            shutil.copy2(
                root / "labels" / "train" / f"{p.stem}.txt",
                root / "labels" / "val" / f"{p.stem}.txt",
            )
            report.val += 1
            break

    spec = {"path": str(final), "train": "images/train", "val": "images/val"}     # 바꿔 끼운 뒤의 자리
    if report.test:
        # 학습은 train/val 만 본다. test 는 `YOLO(w).val(split="test")` 로 따로 잰다.
        spec["test"] = "images/test"
    # width — 빈칸이 든 긴 경로(80자 넘게)를 yaml 이 두 줄로 접지 않게. 접힌 path 는 YAML 로는 같게 읽히지만 WSL 로 옮길 때
    # `path:` 한 줄만 바꾸는 wsl/sync_dataset.sh 가 다음 줄의 나머지를 남겨 깨진 YAML 을 만들었다(2026-12-09 Gemini 묶음 15 P2-9)
    (root / "data.yaml").write_text(
        yaml.safe_dump(
            {**spec, "names": {i: n for i, n in enumerate(classes)}},
            allow_unicode=True,
            sort_keys=False,
            width=10_000,
        ),
        encoding="utf-8",
    )
    report.data_yaml = final / "data.yaml"
    return report


def check_box_distance_gain(model, dfl: float) -> str | None:
    """`dfl` 게인이 0 이면 박스 거리 손실이 통째로 꺼지므로 경고한다.

    이름이 'dfl' 이라 DFL 전용 옵션처럼 보이지만, Ultralytics 에서 이 값은
    '박스 거리 손실 게인'이다 (default.yaml: "DFL when reg_max > 1, L1 on DFL-free YOLO26").

      - reg_max > 1  (yolo11 등) : loss[2] = DFL
      - reg_max == 1 (yolo26)    : loss[2] = ltrb 거리에 대한 L1

    어느 쪽이든 `loss[2] *= hyp.dfl` 이 적용되므로, dfl=0.0 은 '해당 없는 손실 끄기'가
    아니라 '거리 회귀 보조 감독 제거'가 된다.

    박스 감독이 전부 사라지는 것은 아니다. CIoU(loss[0], gain=box)는 그대로 남으므로
    검출 자체는 학습된다. 실제로 손해를 보는 쪽은 좌표 정밀도다.
    합성 데이터 20 epoch A/B 기준: mAP50 은 0.995 로 동일, mAP50-95 는 0.902 -> 0.953.
    에러 없이 조용히 진행되므로 경고를 띄운다.
    """
    if dfl != 0:
        return None
    try:
        reg_max = int(model.model.model[-1].reg_max)
    except (AttributeError, IndexError, TypeError):
        reg_max = None
    kind = "L1" if reg_max == 1 else "DFL"
    return (
        f"dfl=0.0 이면 박스 거리 손실({kind})이 꺼집니다"
        + (f" (reg_max={reg_max})" if reg_max is not None else "")
        + ". 검출은 CIoU 로 학습되지만 박스 좌표 정밀도(mAP50-95)가 떨어집니다. "
        "config.yaml 의 train.overrides.dfl 을 1.5 로 되돌리세요."
    )


def check_ram_cache(cache, workers: int) -> str | None:
    """Windows 에서 RAM 캐시 + 워커 프로세스 조합을 경고한다.

    Windows 는 DataLoader 워커를 spawn 으로 띄우므로 데이터셋 객체 전체가 피클되어
    각 워커로 전달된다. cache=True('ram') 이면 그 안에 디코딩된 이미지 전체가 들어
    있어(수 GB), 파이프로 보내다 다음처럼 죽는다.

        OSError: [Errno 22] Invalid argument
          ... when serializing ultralytics.data.base.BaseDataset._ImageCache state

    뒤이어 나오는 '_MultiProcessingDataLoaderIter object has no attribute
    _workers_status' 는 뒷정리 과정의 잡음이지 원인이 아니다.

    cache='disk' 는 .npy 경로만 들고 있어 피클이 가볍고 안전하다.
    """
    if sys.platform != "win32":
        return None
    if workers <= 0:
        return None
    if cache is True or (isinstance(cache, str) and cache.lower() == "ram"):
        return (
            "Windows 에서 cache=ram 과 workers>0 을 함께 쓰면 데이터가 커질수록 "
            "OSError: [Errno 22] 로 학습이 죽습니다(RAM 캐시를 워커마다 피클해 보냄). "
            "config.yaml 의 train.overrides.cache 를 disk 로 바꾸거나 workers 를 0 으로 두세요."
        )
    return None


@dataclass
class ResumePoint:
    """이어서 학습할 수 있는 체크포인트."""

    ckpt: Path
    epoch: int          # 0-기반. 이 epoch 까지 마쳤다.
    total_epochs: int
    run_dir: Path
    kind: str           # resume.pt / last.pt / epochN.pt
    lost: int = 0       # 이 지점으로 되돌리면 버려지는 epoch 수
    data: str = ""      # 이 학습의 data.yaml (체크포인트의 train_args 에 적힌 그대로)

    @property
    def done(self) -> int:
        """마친 epoch 수 (사람이 세는 방식, results.csv 의 epoch 열과 같다)."""
        return self.epoch + 1

    def summary(self) -> str:
        lines = [
            f"이어 학습 지점 : {self.ckpt}",
            f"  {self.done}/{self.total_epochs} epoch 까지 완료 → "
            f"{self.done + 1} epoch 부터 재개",
        ]
        if self.lost:
            lines.append(
                f"  주의: 이 체크포인트 이후 {self.lost} epoch 분이 버려집니다 "
                f"({self.kind} 에는 그만큼이 담겨 있지 않습니다)"
            )
        return "\n".join(lines)


def _read_ckpt_meta(path: Path) -> tuple[int, int, str] | None:
    """체크포인트가 '이어 학습 가능한지' 보고 (epoch, total_epochs, data.yaml) 를 준다.

    Ultralytics 는 학습이 끝나면 final_eval() -> strip_optimizer() 로 last.pt 와
    best.pt 를 덮어쓴다. 그 과정에서 optimizer/ema/scaler/best_fitness 가 None 이
    되고 epoch 가 -1 로 바뀌므로(utils/torch_utils.py), 그 파일로는 이어서 학습할
    수 없다. 여기서 그 상태를 걸러낸다.
    """
    from ultralytics.utils.patches import torch_load

    try:
        ckpt = torch_load(path, map_location="cpu")
    except Exception:
        return None
    if not isinstance(ckpt, dict):
        return None
    # 칸이 숫자가 아닌(None·글자) 체크포인트는 그 파일만 건너뛴다 — 전에는 int() 의 TypeError·ValueError 가 이어하기 찾기 전체를 멈춰,
    # 다른 폴더의 멀쩡한 이어하기까지 못 찾았다(2026-12-19 3차 리뷰 P3-02)
    try:
        epoch = int(ckpt.get("epoch", -1))
        targs = ckpt.get("train_args") or {}
        if not isinstance(targs, dict):
            return None
        total = int(targs.get("epochs") or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    if epoch < 0 or ckpt.get("optimizer") is None:
        return None
    if total and epoch + 1 >= total:
        return None  # 이미 끝까지 간 학습
    return epoch, total, str(targs.get("data") or "")


def uses_dataset(point: ResumePoint, data_yaml: str | Path) -> bool:
    """이 체크포인트가 그 data.yaml 로 학습했는가.

    프로젝트가 여럿이면 `runs/` 를 (WSL 은 `runs_wsl/` 를) 같이 쓴다. 이걸 보지 않으면
    가장 최근 폴더가 다른 프로젝트 것일 때 그 학습을 이어서 돌리고, 끝나면
    `promote_weights()` 가 **이쪽 운영 가중치를 그 결과로 덮어쓴다.** 폴더 이름은
    config 로 바뀌므로 믿지 않고, 체크포인트에 적힌 데이터셋 경로로 가른다.
    Windows 경로(E:\\...)와 WSL 경로(/home/...) 둘 다 받는다 — **대소문자를 접는 것은 Windows 꼴뿐이다.** WSL(리눅스)에서는
    `~/datasets/Fire` 와 `~/datasets/fire` 가 다른 세트인데, 전에는 Windows 의 규칙으로 접어 같은 것으로 봤다(2026-12-18 리뷰).
    """
    return bool(point.data) and _data_path(point.data) == _data_path(data_yaml)


def _data_path(path: str | Path) -> str:
    """세트 경로를 견줄 글자 — 드라이브(`E:\\`)·네트워크(`\\\\서버`) 경로는 대소문자·역슬래시를 접고, 그 밖(`/…`)은 글자 그대로."""
    text = path.as_posix() if isinstance(path, Path) else str(path)
    if re.match(r"[A-Za-z]:|\\\\|//", text):
        return text.replace("\\", "/").rstrip("/").lower()
    return text.rstrip("/")


def _ckpt_finished(path: Path) -> bool:
    """final_eval() 의 strip_optimizer() 를 거친 체크포인트인가 (= 학습이 끝났다).

    strip 은 epoch 를 -1 로 바꾸고 옵티마이저를 지운다(CLAUDE.md 함정 8). 읽지 못하는
    파일은 '끝났다'고 단정하지 않는다 — 그건 비정상 종료일 수 있다.
    """
    from ultralytics.utils.patches import torch_load

    try:
        ckpt = torch_load(path, map_location="cpu")
    except Exception:
        return False
    if not isinstance(ckpt, dict):
        return False
    try:
        return int(ckpt.get("epoch", 0)) == -1
    except (TypeError, ValueError, OverflowError):
        return False            # 칸을 못 읽으면 '끝났다' 고 단정하지 않는다(위와 같은 까닭, 3차 리뷰 P3-02)


def _csv_last_epoch(run_dir: Path) -> int:
    """results.csv 에 기록된 마지막 epoch 번호 (1-기반). 없으면 0."""
    csv = run_dir / "results.csv"
    if not csv.exists():
        return 0
    try:
        rows = [ln for ln in csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
        return int(float(rows[-1].split(",")[0])) if len(rows) > 1 else 0
    except (ValueError, IndexError):
        return 0


def resume_point_in(run_dir: Path) -> ResumePoint | None:
    """학습 폴더 하나에서 이어 학습할 체크포인트를 고른다.

    우선순위는 resume.pt(중단 시 남긴 스냅샷) > last.pt(강제 종료로 살아남은 것)
    > epochN.pt(save_period 로 저장된 주기 체크포인트) 순이며, 그중 epoch 가 가장
    큰 것을 고른다.
    """
    w = run_dir / "weights"
    if not w.is_dir():
        return None
    best: ResumePoint | None = None

    # 최신일 가능성이 높은 두 개를 먼저 본다 (resume.pt 는 60MB 라 여는 비용이 있다).
    for name in ("resume.pt", "last.pt"):
        p = w / name
        if not p.exists():
            continue
        meta = _read_ckpt_meta(p)
        if meta and (best is None or meta[0] > best.epoch):
            best = ResumePoint(p, meta[0], meta[1], run_dir, name, data=meta[2])

    # 둘 다 못 쓰면 주기 체크포인트(epochN.pt)로 내려간다 — 단 **끝난 학습은 제외**.
    #
    # last.pt 가 final_eval 의 strip 을 거쳤다면(epoch == -1) 그 학습은 끝까지 갔거나
    # 조기 종료된 것이다. 사람이 멈췄다면 resume.pt 가 있었을 것이다. 그런데 epochN.pt
    # 는 옵티마이저가 살아 있어 '이어 갈 수 있음'으로 판정되므로, 이 확인이 없으면
    # save_period 로 epoch0.pt 가 늘 남는 탓에 **끝난 학습마다 이어하기 버튼이 뜬다.**
    # (WSL 학습 버튼을 시험하다 드러났다.)
    #
    # 이 폴백은 원래 정지 스냅샷 기능이 생기기 전에 UI 로 멈춘 학습을 살리려던
    # 것이었다. 지금은 사람이 멈추면 resume.pt 가 남으므로 그 용도는 사라졌다.
    if best is None:
        last = w / "last.pt"
        if last.exists() and _ckpt_finished(last):
            return None
        # epoch<숫자>.pt 만 — 숫자가 없는 이름(epoch_best.pt 등)이 있으면 전에는 정렬하다 AttributeError 로 죽었다
        numbered = [(int(m.group(1)), p) for p in w.glob("epoch*.pt") if (m := re.fullmatch(r"epoch(\d+)", p.stem))]
        periodic = [p for _, p in sorted(numbered, key=lambda t: t[0], reverse=True)]
        for p in periodic:
            meta = _read_ckpt_meta(p)
            if meta:
                best = ResumePoint(p, meta[0], meta[1], run_dir, p.name, data=meta[2])
                break

    if best is not None:
        best.lost = max(0, _csv_last_epoch(run_dir) - best.done)
    return best


def find_resume_point(cfg: Config) -> ResumePoint | None:
    """이 설정의 데이터셋으로 돈 학습 중 가장 최근 것에서 이어 학습할 체크포인트를 찾는다. 찾는 곳은 학습이 쓰는 폴더
    (`train_project` — train.overrides.project 를 따른다)."""
    runs = train_project(cfg)
    if not runs.exists():
        return None

    dirs = sorted(
        (d for d in runs.iterdir() if (d / "weights").is_dir()),
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    want = cfg.dataset / "data.yaml"
    for d in dirs:
        point = resume_point_in(d)
        if point is not None and uses_dataset(point, want):
            return point
    return None


def trim_results_csv(run_dir: Path, keep_through: int) -> int:
    """results.csv 를 keep_through epoch 까지로 자른다. 자른 줄 수를 돌려준다.

    주기 체크포인트로 되돌아가면 그 이후 epoch 행이 csv 에 남아 있어, 이어 학습이
    같은 번호를 다시 쓰며 중복 행을 만든다(그래프도 망가진다). 원본은 .bak 으로 남긴다.
    """
    csv = run_dir / "results.csv"
    if not csv.exists():
        return 0
    lines = csv.read_text(encoding="utf-8").splitlines()
    if len(lines) < 2:
        return 0
    head, rows = lines[0], lines[1:]

    def epoch_of(row: str) -> float | None:
        try:
            return float(row.split(",")[0])
        except ValueError:
            return None              # 강제 종료로 반쯤 쓴 줄 — 전에는 ValueError 로 이어하기가 막혔다. 버린다

    kept = [r for r in rows if r.strip() and (e := epoch_of(r)) is not None and e <= keep_through]
    if len(kept) == len(rows):
        return 0
    shutil.copy2(csv, csv.with_suffix(".csv.bak"))
    csv.write_text("\n".join([head, *kept]) + "\n", encoding="utf-8")
    return len(rows) - len(kept)


def restore_results_csv(run_dir: Path, keep_through: int) -> bool:
    """`trim_results_csv` 로 자른 뒤 이어 학습이 한 epoch 도 쓰지 못하고 멈췄으면 자르기 전(.bak)으로 되돌린다. 되돌렸으면 참.

    이어 학습이 시작도 못 하고 실패하면(체크포인트를 못 연다·시작하다 오류) 잘린 기록만 남았다(2026-12-21 5차 전체 리뷰 P3-04 — 세
    epoch 기록 가운데 하나만 남았다). keep_through 뒤의 행이 하나라도 있으면 새로 배운 기록이라 그대로 둔다. wsl/train_wsl.py 에 같은 것이 있다(고치면 둘 다).
    """
    csv = run_dir / "results.csv"
    bak = csv.with_suffix(".csv.bak")
    if not bak.exists():
        return False
    try:
        rows = csv.read_text(encoding="utf-8").splitlines()[1:] if csv.exists() else []
    except (OSError, ValueError):
        return False
    for row in rows:
        try:
            if float(row.split(",")[0]) > keep_through:
                return False
        except ValueError:
            continue
    shutil.copy2(bak, csv)
    return True


def attach_callbacks(model, should_stop: Callable[[], bool] | None) -> dict:
    """중단 요청 처리와 '이어 학습용 스냅샷' 콜백을 붙인다.

    스냅샷이 필요한 이유: 학습이 어떤 식으로든 정상 종료하면 final_eval() 이
    last.pt 에서 옵티마이저 상태를 지우고 epoch 를 -1 로 만든다. 그 전에 온전한
    사본을 resume.pt 로 남겨두어야 나중에 이어서 학습할 수 있다.
    """
    state = {"stopped": False, "snapped": False, "snapshot": None, "finishing": False}

    if should_stop is not None:
        def _stop(trainer) -> None:
            trainer.stop = True
            state["stopped"] = True
            print(
                "\n[중단] 요청에 따라 학습을 끊습니다. "
                "검증과 가중치 저장은 마칩니다.",
                flush=True,
            )

        def _check_batch(trainer) -> None:
            if trainer.stop or not should_stop():
                return
            if trainer.epoch + 1 >= trainer.epochs:
                # 마지막 epoch 은 남은 배치를 마친다 — 8.4.228 은 배치 끝에서 `if self.stop: break` 로 그 epoch 의 나머지를
                # 건너뛰는데, 마지막 epoch 에서 멈춘 것은 아래 _snapshot 이 끝난 학습으로 쳐 운영 가중치로 올라갔다(2026-12-21 5차
                # 전체 리뷰 P1-01 — 2배치 중 1배치만 배우고 올라갔다). epoch 끝(_check_epoch)에서 세운다. train_wsl.py 의 attach 와 같다
                if not state["finishing"]:
                    state["finishing"] = True
                    print("\n[중단] 마지막 epoch 이라 남은 배치를 마치고 끝냅니다.", flush=True)
                return
            _stop(trainer)

        def _check_epoch(trainer) -> None:
            if not trainer.stop and (state["finishing"] or should_stop()):
                _stop(trainer)

        # 배치 단위로 봐야 응답이 빠르다. epoch 끝에서도 한 번 더 확인한다.
        model.add_callback("on_train_batch_end", _check_batch)
        model.add_callback("on_train_epoch_end", _check_epoch)

    def _snapshot(trainer) -> None:
        # 이 콜백은 save_model() 직후에 불린다. 즉 last.pt 가 방금 쓰였고 아직
        # final_eval() 은 돌지 않은 시점이다.
        #
        # **사람이 멈춘 때만** 남긴다. trainer.stop 을 보면 안 된다 — Ultralytics 는
        # 조기 종료(patience)에도 `self.stop |= self.stopper(...)` 로 같은 플래그를
        # 세운다. 그걸 보고 스냅샷을 남기면 끝난 학습이 '이어서 학습' 대상으로 뜬다.
        # 실제로 runs/train 이 epoch 259 조기 종료 때 resume.pt 를 남겼다.
        if state["snapped"] or not state["stopped"]:
            return
        if trainer.epoch + 1 >= trainer.epochs:
            # 끝까지 간 학습은 이어 붙일 것이 없다. **마지막 epoch 에서 멈춘 것은 끝난 학습으로 친다** —
            # '멈춘 학습' 으로 두면 스냅샷도 없고 운영 가중치로도 안 올라가(`promote_if_finished`) 승격도 이어하기도
            # 안 되는 학습이 됐다. 그 epoch 은 남은 배치까지 다 돈 것이다(위 _check_batch). train_wsl.py 의 `attach` 와 같은
            # 규칙이다(고치면 둘 다).
            state["stopped"] = False
            print("[중단] 마지막 epoch 이라 끝까지 간 학습으로 칩니다.", flush=True)
            return
        last = Path(trainer.last)
        if not last.exists():
            return
        dst = last.with_name("resume.pt")
        shutil.copy2(last, dst)
        state["snapped"] = True
        state["snapshot"] = str(dst)
        print(f"[중단] 이어 학습용 스냅샷을 남겼습니다: {dst}", flush=True)

    model.add_callback("on_fit_epoch_end", _snapshot)
    return state


def attach_eta(model, on_eta: Callable[[dict], None] | None = None) -> EpochClock:
    """epoch 이 끝날 때마다 남은 시간을 어림한다 (사용자 요청 — 규칙은 eta.py 머리말).

    로그(콘솔·웹 작업 로그)에는 어림이 처음 나온 때와 10 epoch 마다 한 줄, `on_eta` 에는 epoch 마다 어림 dict 를 준다(웹 작업 칸의
    `job.eta`). WSL 학습은 train_wsl.py 가 찍는 표식으로 같은 시계를 돌린다(wsl_train.train). 어림이 실패해도 학습은 계속한다.
    """
    clock = EpochClock()

    def _tick(trainer) -> None:
        try:
            est = clock.tick(trainer.epoch + 1, trainer.epochs)
            if est is None:
                return
            line = clock.announce(est)
            if line:
                print(line, flush=True)
            if on_eta is not None:
                on_eta(est)
        except Exception as exc:          # noqa: BLE001 — 보조 표시 때문에 학습이 죽으면 안 된다
            print(f"[알림] 남은 시간을 어림하지 못했습니다: {type(exc).__name__}: {exc}", flush=True)

    model.add_callback("on_fit_epoch_end", _tick)
    return clock


def promote_weights(best: Path, cfg: Config) -> Path | None:
    """학습 결과 best.pt 를 운영 가중치(models/best.pt)로 올린다. 백업 경로를 돌려준다.

    덮어쓰기 전에 기존 운영 가중치를 `best.prev.pt` 로 한 벌 남긴다. **올릴지 말지는 여기서 정하지
    않는다** — 학습 버튼은 `promote_if_finished` 를 거친다(사람이 멈춘 학습은 올리지 않는다, 2026-11-16).
    그 전에는 끊을 때마다 이 경로를 타서 운영 가중치가 조용히 바뀌었다 — epoch 3 짜리(mAP 0.44)가
    0.72 짜리를 덮어쓴 적이 있다.
    이름을 `.pt` 로 끝내는 이유는 Ultralytics 가 확장자를 검사해서
    (`best.pt.bak_...` 같은 이름은 검증에 못 넣는다) 바로 비교할 수 있게 하려는 것.
    """
    out = cfg.weights
    out.parent.mkdir(parents=True, exist_ok=True)
    if not best.exists():
        return None
    prev = None
    if out.exists() and not _same_file(out, best):
        prev = out.with_name(f"{out.stem}.prev{out.suffix}")
        _copy_atomic(out, prev)
    _copy_atomic(best, out)
    return prev


def _copy_atomic(src: Path, dst: Path) -> None:
    """dst 옆 임시 파일에 다 복사한 뒤 바꿔 끼운다(`os.replace`) — 운영 가중치를 그 자리에 바로 덮으면(\\\\wsl.localhost 로
    수십 MB) 도중에 끊길 때 반쯤 쓴 best.pt 가 남고, 그 사이 예측 비교(P)가 수정 시각이 바뀐 것을 보고 반쯤 쓴 파일을 읽었다. 실패하면 임시 파일을 지우고 dst 는 그대로다."""
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def stopped_note(best: Path | str, cfg: Config, promoted: bool = False) -> str:
    """멈춘 학습의 로그 끝에 찍는 안내 — 운영 가중치를 바꾸지 않았다는 것과, 그 결과를 쓰려면 무엇을 복사할지."""
    if promoted:
        return (f"\n중단한 학습이지만 운영 가중치({cfg.weights})가 아직 없어 이 학습의 결과를 올렸습니다.\n"
                f"원본: {best}\n")
    return (f"\n중단한 학습이라 운영 가중치({cfg.weights})는 바꾸지 않았습니다.\n"
            f"이 학습의 결과를 쓰려면 직접 복사하세요: {best}\n")


def borrowed_note(best: Path | str, cfg: Config, promoted: bool = False) -> str:
    """val 을 train 에서 빌린 학습의 로그 끝 안내 — best.pt 를 학습한 그림의 점수로 골랐다는 것과, 운영 가중치를 어떻게 했는지."""
    if promoted:
        return (f"\nval 을 train 에서 빌린 학습이지만 운영 가중치({cfg.weights})가 아직 없어 이 학습의 결과를 올렸습니다 — best.pt 는 학습한 "
                f"그림의 점수로 골랐습니다(독립 검증 없음).\n원본: {best}\n")
    return (f"\nval 을 train 에서 빌린 학습이라(독립 검증 없음 — best.pt 를 학습한 그림의 점수로 골랐다) 운영 가중치({cfg.weights})는 "
            f"바꾸지 않았습니다.\n이 학습의 결과를 쓰려면 직접 복사하세요: {best}\n")


def model_problem(best: Path, names: list[str] | None) -> str | None:
    """운영 가중치로 올리기 전에 — `best` 가 이 세트(`names` — 학습한 data.yaml 의 클래스 이름, 번호 순서)를 배운 검출 모델인가. 아니면
    까닭, 맞거나 견줄 이름이 없으면(None) None (2026-12-21 5차 전체 리뷰 P1-02 — `single_cls` 로 배운 `{0: 'item'}` 이 운영 가중치가 돼
    자동 라벨링이 쓸 클래스가 하나도 없었다. 다른 학습 설정이 클래스를 바꿔도 여기서 걸린다). 읽기는 `classmap.read_model_info` 로만."""
    if names is None or not Path(best).exists():
        return None
    from .classmap import read_model_info

    try:
        info = read_model_info(best)
    except (OSError, ValueError) as exc:
        return f"best.pt 를 검출 가중치로 읽지 못했습니다 — {exc}"
    got = [str(info["names"][k]) for k in sorted(info["names"])]
    if got != [str(n) for n in names]:
        return f"best.pt 의 클래스 {got} 가 학습한 세트의 클래스 {list(names)} 와 다릅니다"
    return None


def promote_if_finished(best: Path, cfg: Config, stopped: bool, *, borrowed: bool = False,
                        names: list[str] | None = None) -> dict:
    """학습이 끝났을 때 운영 가중치를 바꿀지 정하는 **한 곳** — Windows(`_finish`)와 WSL(`wsl_train.train`)이 새 학습·이어 학습 모두
    이것을 지난다.

    **사람이 멈춘 학습은 올리지 않는다 (2026-11-16 사용자 결정).** 전에는 멈출 때마다 그 시점의 best.pt 가 운영 가중치를
    덮었다 — epoch 3 짜리(mAP 0.44)가 0.72 짜리를 덮은 적이 있고, 두 번 끊으면 best.prev.pt 까지 밀려났다. **val 을 train 에서 빌린
    학습(`borrowed` — `BuildReport.val_borrowed`, 이어 학습은 학습을 시작할 때의 기록을 따른다)도 같다 (2026-12-13 사용자 결정)** —
    best.pt 를 학습한 그림의 점수로 골라 독립 검증이 없다(`train.val_ratio: 0` 이면 학습할 때마다 그렇다). 올리는 때는 끝까지 간
    학습(조기 종료 포함 — `stopped` 는 사람이 멈춘 때만 참이고, 마지막 epoch 에서 멈춘 것은 `attach_callbacks` 가 끝난 학습으로
    친다)과, **운영 가중치가 아직 없을 때**다(멈춘·빌린 학습이어도 지킬 것이 없고, 안 올리면 자동 라벨링·예측 비교가
    `Config.active_weights` 의 출발 가중치(`model.base`)로 돈다).

    **`names`(학습한 세트의 클래스 이름)를 주면 best.pt 가 그 클래스를 배운 검출 모델일 때만 올린다** — 운영 가중치가 없어도(`model_problem`,
    5차 전체 리뷰 P1-02: 이어지는 클래스가 없는 가중치는 지킬 것이 없을 때도 쓸 수 없다).

    결과 dict 에 넣을 `previous_weights`·`promoted`·`run_best`·`val_borrowed`(+ 못 올린 까닭 `model_problem`)를 돌려주고, 멈춘·빌린
    학습이면 안내를 찍는다.
    """
    problem = model_problem(best, names)
    promote = problem is None and ((not stopped and not borrowed) or not cfg.weights.exists())
    prev = promote_weights(best, cfg) if promote else None
    promoted = promote and best.exists()
    if problem:
        print(f"\n[경고] {problem} — 운영 가중치({cfg.weights})는 바꾸지 않았습니다. 학습 설정(train.overrides)을 확인하세요.\n"
              f"이 학습의 결과: {best}\n", end="", flush=True)
    elif stopped:
        print(stopped_note(best, cfg, promoted), end="", flush=True)
    elif borrowed:
        print(borrowed_note(best, cfg, promoted), end="", flush=True)
    out = {"previous_weights": str(prev) if prev else None, "promoted": promoted, "run_best": str(best),
           "val_borrowed": bool(borrowed)}
    if problem:
        out["model_problem"] = problem
    return out


def clear_stale_snapshot(run_dir: Path, stopped: bool, *, warn: bool = True) -> bool:
    """사람이 멈춘 게 아니면(= 끝까지 갔거나 조기 종료) 남은 resume.pt 를 치운다.

    중단 → 이어하기 → 완주 순서면, 처음 중단 때 만든 resume.pt 가 그대로 남는다.
    그 파일은 여전히 '이어 학습 가능'으로 판정되므로(옵티마이저가 살아 있다) UI 에
    '이어서 학습' 이 떠서, 누르면 끝난 학습을 되돌려 epoch 을 버리게 된다.

    **못 치워도 멈추지 않고 알리기만 한다** (2026-12-24 전체 리뷰). Windows 에서는 다른 곳이 열고 있는 파일을 지울 수 없는데(이어 할 학습을
    찾는 화면이 체크포인트를 읽는 0.1~0.3초, 백신·백업), 그 오류가 끝까지 간 학습을 '실패' 로 만들어 운영 가중치로 올리지 못했다.
    잠깐씩 다시 해 보고, 부르는 쪽(`_finish`)이 올린 뒤에 한 번 더 부른다(그래서 앞의 것은 warn=False — 뒤에서 지웠으면 알릴 것이 없다).
    """
    if stopped:
        return False
    snap = Path(run_dir) / "weights" / "resume.pt"
    for wait in (0.1, 0.2, 0.4, None):
        try:
            snap.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            if wait is None:
                if warn:
                    print(f"[경고] 끝난 학습의 이어 학습용 스냅샷을 지우지 못했습니다({exc}) — 이 학습이 '이어서 학습' 대상으로 뜨면 누르지 "
                          f"말고 이 파일을 지우세요: {snap}", flush=True)
                return False
            time.sleep(wait)


def _finish(cfg: Config, results, state: dict, extra: dict, *, borrowed: bool = False) -> dict:
    """끝까지 간 학습의 최고 가중치를 models/ 로 올리고 결과 dict 를 만든다.

    올릴지는 `promote_if_finished` 가 정한다(사람이 멈춘 학습·val 을 train 에서 빌린 학습은 운영 가중치가 있으면 올리지 않는다 —
    결과를 쓰고 싶으면 `run_best` 를 손으로 복사한다).
    """
    out = cfg.weights
    best = Path(results.save_dir) / "weights" / "best.pt"
    # 끝난 학습의 옛 resume.pt 는 올리기 **전에** 치운다 — 올리다 실패하면(파일이 잠김·디스크 참) 처음 중단 때의 스냅샷이 남아, 끝까지 간
    # 학습이 그 epoch 부터 '이어서 학습' 대상으로 떴다(2026-12-21 5차 전체 리뷰 P2-06 — 8 epoch 을 마친 학습이 3 으로 되감길 뻔했다)
    clear_stale_snapshot(Path(results.save_dir), state["stopped"], warn=False)
    try:
        promotion = promote_if_finished(best, cfg, state["stopped"], borrowed=borrowed, names=_class_names(cfg.dataset))
    finally:
        clear_stale_snapshot(Path(results.save_dir), state["stopped"])      # 앞에서 잠겨 못 치웠으면 한 번 더(치웠으면 아무 일도 없다)

    metrics = {}
    try:
        metrics = {
            k: float(v) for k, v in results.results_dict.items()
            if isinstance(v, (int, float))
        }
    except Exception:
        pass

    return {
        "run_dir": str(results.save_dir),
        "weights": str(out),
        **promotion,
        "stopped_early": state["stopped"],
        "resume_snapshot": state["snapshot"],
        "metrics": metrics,
        **extra,
    }


def _same_file(a: Path, b: Path) -> bool:
    """내용이 같은가. 크기부터 보고 같을 때만 조각씩 견주고 처음 다른 곳에서 멈춘다(`filecmp`) — 전에는 두 파일을 통째로 메모리에
    읽어 해시했다(m 가중치는 40MB 안팎, 2026-12-12 리뷰). 캐시를 비우고 견준다(같은 이름·크기·시각이면 옛 답을 돌려줄 수 있다)."""
    if a.stat().st_size != b.stat().st_size:
        return False
    filecmp.clear_cache()
    return filecmp.cmp(a, b, shallow=False)


def train_project(cfg: Config) -> Path:
    """학습 결과 폴더(Ultralytics `project`) — train.overrides.project 가 있으면 그것을 프로젝트 폴더 기준으로, 없으면 runs/.
    train_args 와 find_resume_point 가 함께 쓴다 — 전에는 이어하기가 overrides 를 보지 않고 늘 runs/ 를 뒤져, project 를 바꾸면
    이어할 학습을 못 찾았다(2026-12-12 리뷰)."""
    overrides = cfg.get("train.overrides") or {}
    project = overrides.get("project") if isinstance(overrides, dict) else None
    return resolve(str(project) if project else "runs")


def train_args(cfg: Config, data_yaml: Path | str, *, epochs: int | None = None) -> dict:
    """학습 버튼이 Ultralytics `model.train()` 에 넘기는 인자 전부.

    config.yaml 의 train.* 와 train.overrides 로 만든다. **WSL 학습 버튼도 이 결과를
    그대로 넘긴다** (`wsl_train`). 인자를 한 곳에서 만들어야 config 를 고쳤을 때 두
    버튼이 같은 학습을 한다. 적지 않은 키는 양쪽 다 Ultralytics 기본값이다 —
    예컨대 optimizer 는 auto 다.
    """
    args = dict(
        data=str(data_yaml),
        epochs=int(epochs or cfg.get("train.epochs", 100)),
        batch=int(cfg.get("train.batch", 8)),
        imgsz=cfg.imgsz,
        device=cfg.device,
        patience=int(cfg.get("train.patience", 30)),
        workers=int(cfg.get("train.workers", 4)),
        seed=int(cfg.get("train.seed", 0)),
        project=str(resolve("runs")),
        name="train",
        exist_ok=False,
        plots=True,
    )
    # config.yaml 의 train.overrides 를 그대로 Ultralytics 에 넘긴다.
    overrides = cfg.get("train.overrides") or {}
    if not isinstance(overrides, dict):
        raise RuntimeError("config.yaml 의 train.overrides 는 키:값 형태여야 합니다.")
    # resume 은 새 학습에 넘기지 않는다 — 참이면 Ultralytics 가 실행 폴더에서 가장 최근 last.pt 를 찾아 엉뚱한 학습을 잇는다(학습은
    # 매번 출발 가중치(`model.base`)에서 새로 하고, 이어하기는 resume() 이 체크포인트 경로를 넘긴다). WSL 쪽도 넘기지 않는다(2026-12-12 리뷰)
    if overrides.get("resume"):
        raise RuntimeError("config.yaml 의 train.overrides 에 resume 을 두지 마세요 — 학습은 매번 새로 하고, 이어하기는 "
                           "'이어하기'(labeler.py resume)로 합니다.")
    # 이 앱의 학습과 맞지 않는 값 — 세트를 만들기 전에 멈춘다(2026-12-21 5차 전체 리뷰). single_cls 는 모든 클래스를 하나('item')로
    # 배워 프로젝트 클래스와 이어지는 것이 없는 가중치가 운영 가중치가 됐고(P1-02), save: false 는 last.pt·best.pt·resume.pt 를
    # 남기지 않아 정상 중단·이어하기·승격이 FileNotFoundError 로 깨졌다(P3-03). WSL 학습도 이 함수의 값을 --hyp 로 넘긴다
    if overrides.get("single_cls"):
        raise RuntimeError("config.yaml 의 train.overrides 에 single_cls 를 켜지 마세요 — 모든 클래스를 하나로 배워 프로젝트 "
                           "클래스와 이어지지 않는 가중치가 됩니다.")
    if "save" in overrides and not overrides["save"]:
        raise RuntimeError("config.yaml 의 train.overrides 에 save: false 를 두지 마세요 — 가중치(last.pt·best.pt)를 남기지 않아 "
                           "정상 중단·이어하기·운영 가중치 올리기를 할 수 없습니다.")
    args.update({k: v for k, v in overrides.items() if k != "resume"})
    # 데이터셋과 명시한 epoch 는 overrides 보다 앞선다 — overrides 에 data·epochs 가 적혀 있으면 이 학습의 세트·[학습] 칸의 epoch 를
    # 조용히 덮었다
    args["data"] = str(data_yaml)
    if epochs:
        args["epochs"] = int(epochs)
    # config.yaml 처럼 `project: runs` 를 적으면 Ultralytics 는 **실행한 폴더**
    # 기준으로 푼다. 프로젝트 폴더 기준으로 풀고, 이어하기(find_resume_point)도 같은 곳을 본다(train_project).
    args["project"] = str(train_project(cfg))
    return args


def train(
    cfg: Config,
    store: Store,
    *,
    epochs: int | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_eta: Callable[[dict], None] | None = None,
    on_locked: Callable[[], None] | None = None,
) -> dict:
    """데이터셋을 빌드하고 학습한 뒤, 최고 가중치를 models/best.pt 로 복사한다.

    on_locked 는 세트 잠금(dataset_lock)을 쥔 직후에 부른다 — 정지 파일 지우기(`StopSignal.start`)를 거기서 한다(5차 전체 리뷰 P2-07).

    should_stop 을 주면 배치마다 호출해 True 일 때 학습을 끊는다. 스레드를 죽이는
    것이 아니라 Ultralytics 의 trainer.stop 을 세우는 방식이라, 최종 검증과 가중치
    저장까지 정상적으로 끝난 뒤 결과가 돌아온다. on_eta 는 epoch 마다 남은 시간 어림을 받는다(`attach_eta`).
    """
    cfg.check_base_weights()            # 세트를 만들기(분할을 DB 에 쓰기) 전에
    # 세트를 만들고 그것으로 학습하는 동안 잠근다 — 다른 프로세스가 그 사이 세트를 다시 만들어 바꿔 끼우지 않게(dataset_lock)
    with dataset_lock(cfg):
        if on_locked is not None:
            on_locked()
        return _train_locked(cfg, store, epochs=epochs, should_stop=should_stop, on_eta=on_eta)


def _train_locked(cfg: Config, store: Store, *, epochs: int | None, should_stop: Callable[[], bool] | None,
                  on_eta: Callable[[dict], None] | None) -> dict:
    """`train` 의 본체 — 세트 잠금(dataset_lock)을 쥔 채로 부른다."""
    from ultralytics import YOLO

    train_args(cfg, "-", epochs=epochs)         # 맞지 않는 학습 설정(resume·single_cls·save: false)이면 세트를 만들기 전에 멈춘다
    build = build_dataset(cfg, store)
    print(build.summary(), flush=True)

    # 이어서 학습하지 않고 매번 같은 출발 가중치(`model.base`)에서 다시 미세조정한다.
    # (자기학습 반복에서 모델이 자기 오류를 굳혀버리는 것을 피하기 위함)
    model = YOLO(cfg.base_weights)
    args = train_args(cfg, build.data_yaml, epochs=epochs)

    warning = check_box_distance_gain(model, float(args.get("dfl", 1.5)))
    if warning:
        print(f"\n[경고] {warning}\n", flush=True)

    cache_warning = check_ram_cache(args.get("cache"), int(args.get("workers", 0)))
    if cache_warning:
        print(f"\n[경고] {cache_warning}\n", flush=True)

    state = attach_callbacks(model, should_stop)
    attach_eta(model, on_eta)
    # 이 학습이 쓴 세트의 기록(지문·클래스·val 빌림)을 학습 폴더에 — 그 폴더는 Ultralytics 가 정하니 학습이 시작될 때 남긴다(강제로
    # 끊겨도 남는다 — 이어 학습이 견준다)
    record = dataset_record(cfg.dataset)
    borrowed = bool(build.val_borrowed or record["val_borrowed"])
    model.add_callback("on_pretrain_routine_start", lambda t: record_run_dataset(Path(t.save_dir), record))
    results = model.train(**args)
    return _finish(
        cfg, results, state,
        {"train_images": build.train, "val_images": build.val},
        borrowed=borrowed,
    )


def ensure_resume_dataset(cfg: Config, store: Store, run_dir: Path, ckpt: Path | None = None) -> bool:
    """이어 학습에 쓸 data/dataset 을 준비한다. 있으면 그대로 쓰고, 없으면 DB 로 다시 만든다. val 을 빌린 학습인지 돌려준다.

    쓰기 전에 학습을 시작할 때의 세트 기록과 견준다(`check_resume_record` — 클래스가 다르면 막고, 그림·라벨만 다르면 경고).
    기록이 없는 옛 학습은 체크포인트(`ckpt`)의 클래스와 견준다.

    이어 학습은 중단 당시의 데이터셋을 그대로 써야 분할과 val 이 맞는다. 다시 만들어도
    되는 근거는 분할이 DB(`images.split`)에 고정돼 있어 **DB 가 그대로면 결과가 똑같다**는
    점이다. (경로 해시로 나누던 2026-09-11 에도 확인했다 — data/dataset 을 지운 뒤 DB 로
    다시 계산한 라벨 5,961개가 train-3 과 같은 DB 로 만든 WSL 복사본과 한 글자도 다르지
    않았다.) 그 사이 새로 승인된 이미지는 다시 만들 때 배정돼 들어간다.

    그래서 '학습을 시작한 뒤 DB 에서 바뀐 이미지 수'를 같이 보여준다. 0 이면 원래와 같다.
    학습 폴더가 생긴 시각을 기준으로 삼는다 — 데이터셋을 만든 직후에 생긴다.
    (WSL 학습 버튼도 data/dataset 을 새로 만든다. 같은 DB 면 결과도 같다.)
    """
    data_yaml = cfg.dataset / "data.yaml"
    if data_yaml.exists():
        # 학습할 때 남긴 기록과 견준다 — 장수만 보면 그 사이 세트를 다시 만들어(WSL 학습 버튼 등) 라벨이 바뀐 것을 못 봤다(2026-12-12
        # 리뷰 04). 클래스가 다르면 막고, 그림·라벨만 다르면 경고한다(2026-12-13 후속 리뷰 P2).
        borrowed = check_resume_record(_run_record(run_dir), dataset_record(cfg.dataset), ckpt=ckpt, run_dir=run_dir)
        # 데이터셋이 그 사이에 바뀌었는지 알려준다 (막지는 않는다).
        # test 도 세야 한다 — 빼면 승인 수와 늘 test 장수만큼 어긋나 잘못 경고한다.
        built = sum(
            1 for split in ("train", "val", "test")
            for _ in (cfg.dataset / "labels" / split).glob("*.txt")
        )
        approved = store.counts().get("approved", 0)
        if built != approved:
            print(
                f"\n[경고] 데이터셋에는 {built}장이 들어 있는데 현재 승인된 이미지는 "
                f"{approved}장입니다 ({approved - built:+d}장 차이). 이어 학습은 데이터셋을 "
                "다시 만들지 않으므로 그 사이에 검수한 라벨은 반영되지 않습니다.\n",
                flush=True,
            )
        return borrowed

    st = run_dir.stat()
    started = datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_ctime), timezone.utc)
    # 데이터셋에 들어가는 것은 승인 이미지뿐이다. 그 밖의 변경(새로 들어와 자동 라벨링된
    # 검수 대기 등)은 대개 무관하다 — 2026-09-12 에 검수 대기 167장이 이 경고를 잘못 띄웠다.
    # 다만 '승인에서 내려온' 이미지도 그쪽에 섞여 있을 수 있어 따로 알린다.
    approved = store.count_updated_since(started, status="approved")
    others = store.count_updated_since(started) - approved
    print(f"\n{cfg.dataset} 가 없어 DB 로 다시 만듭니다 "
          f"(학습 시작 {started.astimezone():%Y-%m-%d %H:%M}).", flush=True)
    if approved:
        print(
            f"[경고] 학습을 시작한 뒤 박스나 상태가 바뀐 승인 이미지가 {approved}장입니다. "
            "다시 만든 데이터셋은 원래와 다르며, 그 이미지들이 val 에 들어가면 이전 "
            "epoch 들과 점수를 바로 비교할 수 없습니다. 새로 학습하는 편이 깔끔합니다.\n",
            flush=True,
        )
    else:
        print("  학습을 시작한 뒤 바뀐 승인 이미지가 없으므로 원래 데이터셋과 같습니다.", flush=True)
    if others:
        print(f"  (승인이 아닌 이미지 {others}장도 바뀌었습니다. 새로 들어온 것이면 무관하고, "
              "승인에서 내려온 것이면 데이터셋이 그만큼 줄어듭니다.)", flush=True)
    print(build_dataset(cfg, store).summary(), flush=True)
    return check_resume_record(_run_record(run_dir), dataset_record(cfg.dataset), ckpt=ckpt, run_dir=run_dir)


def resume_train(
    cfg: Config,
    store: Store,
    *,
    batch: int | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_eta: Callable[[dict], None] | None = None,
    on_locked: Callable[[], None] | None = None,
) -> dict:
    """중단된 학습을 이어서 돌린다. on_eta·on_locked 는 `train` 과 같다(남은 시간은 이어 붙인 뒤의 epoch 으로 다시 잰다).

    data/dataset 이 남아 있으면 그대로 쓴다. 이어 학습은 중단 당시의 데이터셋을 써야
    배치 수·스케줄러·분할이 맞아떨어지기 때문이다. 그래서 그 사이에 검수한 라벨은
    반영되지 않는다 (그러려면 새로 학습해야 한다). 없으면 DB 로 다시 만든다
    (`ensure_resume_dataset`).

    하이퍼파라미터도 체크포인트에 저장된 것을 쓴다. Ultralytics 의 check_resume()
    이 일부 키만 덮어쓰기를 허용하므로(engine/trainer.py), config.yaml 을 고쳐도
    대부분 무시된다. 여기서는 기계 사정에 해당하는 device/workers 만 넘긴다.

    batch 를 주면 그것도 함께 넘긴다. Ultralytics 가 "reduce memory" 용도로 명시적으로
    허용하는 키이고, 손실 누적이 `accumulate = round(nbs / batch)` 로 맞춰지므로
    유효 배치가 크게 흔들리지 않는다. Windows 에서 VRAM 이 모자라 공유 메모리(시스템
    RAM)로 페이징되기 시작하면 에러 없이 몇 배 느려지는데, 그때 쓰는 탈출구다.
    """
    # 체크포인트를 찾고, 세트를 고르고(없으면 다시 만들고), 그것으로 이어 학습하는 동안 잠근다 — 다른 프로세스가 그 사이 세트를 바꿔
    # 끼우지 않게(dataset_lock)
    with dataset_lock(cfg):
        # 지난 학습의 정지 파일은 여기서 바로 치운다 — ultralytics 를 불러 오고 체크포인트를 찾는 데 몇 초 걸려, 그 뒤에 치우면 '멈추려면
        # runs/STOP' 안내를 보고 그사이 만든 것까지 지우고 학습을 계속했다(2026-12-24 전체 리뷰)
        if on_locked is not None:
            on_locked()
        from ultralytics import YOLO

        point = find_resume_point(cfg)
        if point is None:
            raise RuntimeError(
                "이어서 학습할 체크포인트가 없습니다.\n"
                "  - 정상 종료·중단으로 끝난 last.pt 와 best.pt 는 최종 검증 단계에서 "
                "옵티마이저 상태가 제거되어 이어 학습에 쓸 수 없습니다.\n"
                "  - 이 기능을 넣기 전에 중단한 학습이라면 resume.pt 스냅샷이 없습니다. "
                "runs/*/weights/epochN.pt (save_period 로 저장됨) 도 없다면 새로 학습하세요."
            )

        print(point.summary(), flush=True)
        # 클래스가 바뀌었으면 여기서 막는다. val 을 빌려 시작한 학습은 이어서도 빌린 학습이다(운영 가중치 — _finish)
        borrowed = ensure_resume_dataset(cfg, store, point.run_dir, ckpt=point.ckpt)

        # 체크포인트를 먼저 연다 — 못 열면 results.csv 를 자르기 전에 멈춘다(5차 전체 리뷰 P3-04)
        model = YOLO(str(point.ckpt))
        trimmed = trim_results_csv(point.run_dir, point.done)
        if trimmed:
            print(
                f"results.csv 에서 {point.done} epoch 이후의 {trimmed}행을 잘라냈습니다 "
                f"(원본은 results.csv.bak). 이어 학습이 같은 번호를 다시 쓰기 때문입니다.",
                flush=True,
            )
        state = attach_callbacks(model, should_stop)
        attach_eta(model, on_eta)
        # resume 에는 파일 경로를 넘겨야 한다. resume=True 로 두면 Ultralytics 가
        # get_latest_run() 으로 가장 최근 last.pt 를 집는데, 그 파일은 strip 된 것일 수 있다.
        args = dict(
            resume=str(point.ckpt),
            device=cfg.device,
            workers=int(cfg.get("train.workers", 4)),
        )
        if batch:
            args["batch"] = int(batch)
            print(f"배치 크기를 {batch} 로 바꿔 이어갑니다 (VRAM 절약).", flush=True)

        try:
            results = model.train(**args)
        except BaseException:
            if trimmed and restore_results_csv(point.run_dir, point.done):
                print("이어 학습이 한 epoch 도 마치지 못해 results.csv 를 자르기 전으로 되돌렸습니다.", flush=True)
            raise
        return _finish(
            cfg, results, state,
            {
                "resumed_from": str(point.ckpt),
                "resumed_at_epoch": point.done,
                "total_epochs": point.total_epochs,
                "discarded_epochs": point.lost,
                "batch": batch,
            },
            borrowed=borrowed,
        )
