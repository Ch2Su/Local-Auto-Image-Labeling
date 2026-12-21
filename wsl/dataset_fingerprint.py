"""WSL 안의 학습 세트 사본을 그 자리에서 잰다 — 내용 지문·클래스 이름·val 을 train 에서 빌렸는가 (2026-12-13 후속 리뷰 P2).

    python dataset_fingerprint.py ~/datasets/visible            # 한 줄 DATASET_RECORD=<json> 을 찍는다
    python dataset_fingerprint.py ~/datasets/visible --save     # 그 기록을 사본 옆(dataset_fingerprint.json)에도 남긴다

웹 UI 의 WSL 학습(Windows 쪽 `src/autolabel/wsl_train.py`)이 부른다.
- **새 학습**: 사본을 복사한 직후 `--save` 로 기록을 사본 옆에 남기고, `train_wsl.py` 가 학습 폴더가 정해지는 때(시작 콜백) 그 기록을
  학습 폴더로 옮긴다 — 학습이 강제로 끊겨도 기록이 남는다.
- **이어 학습**: 저장해 둔 기록끼리가 아니라 **지금 사본**을 다시 재어 학습 폴더의 기록과 견준다(클래스가 다르면 막고, 그림·라벨만 다르면
  경고 — 사용자 결정).

`train_wsl.py` 처럼 **프로젝트 코드를 import 하지 않는다**(WSL 의 학습 환경에서 돈다). 값은 `src/autolabel/trainer.py` 의 `dataset_record`
와 같아야 한다 — 고치면 둘 다(`tests/test_resume_dataset.py` 가 견준다). 기록 파일 이름은 그쪽 `RUN_DATASET` 과 같다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import yaml

RUN_RECORD = "dataset_fingerprint.json"     # trainer.RUN_DATASET 과 같은 이름
RECORD_VERSION = 3                          # trainer.RECORD_VERSION
SET_DIRS = ("images", "labels", "ignore")   # trainer._SET_DIRS (ignore 는 masks.IGNORE_DIR)
CACHE_SUFFIXES = (".npy", ".cache")         # 학습 캐시 — 학습이 만들고 지운다
# Ultralytics 가 그림으로 읽는 확장자(`ultralytics.data.utils.IMG_FORMATS`, 8.4.228) — 빌린 val 판정(`_pictures`)이 센다. trainer._PICTURE_FORMATS 와 같게
PICTURE_FORMATS = frozenset({"avif", "bmp", "dng", "heic", "heif", "jp2", "jpeg", "jpg", "mpo", "png", "tif", "tiff", "webp"})


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _class_names(root: Path) -> list[str] | None:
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
    return bool(dot) and ext.lower() in PICTURE_FORMATS


def _pictures(root: Path, files: dict[str, Path], entries: list[str]) -> set[str]:
    """그 분할이 가리키는 그림의 파일 이름 — 폴더면 그 아래의 그림, `.txt` 목록이면 적힌 이름. **Ultralytics 가 그림으로 읽는 확장자만**
    센다(`PICTURE_FORMATS` — 그림이 아닌 파일 하나(`desktop.ini`)가 val 에 들면 'val 이 모두 train 에 있다' 가 거짓이 돼 빌린 val 을 못 알아봤다,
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
    """`trainer.dataset_record` 와 같은 값 — 파일마다 '세트 안 경로 + 내용의 SHA-256' 을 경로 글자 순서로 이은 것과 data.yaml 의 클래스
    이름·train·val·test 가 가리키는 곳의 지문."""
    files: dict[str, Path] = {}
    for sub in SET_DIRS:
        base = root / sub
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and p.suffix not in CACHE_SUFFIXES:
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


def main() -> int:
    p = argparse.ArgumentParser(description="학습 세트 사본의 지문·클래스·val 빌림을 잰다")
    p.add_argument("dataset", help="세트 폴더(data.yaml 이 있는 곳)")
    p.add_argument("--save", action="store_true", help=f"기록을 그 폴더의 {RUN_RECORD} 에도 남긴다")
    args = p.parse_args()
    root = Path(args.dataset).expanduser()
    if not (root / "data.yaml").is_file():
        print(f"세트가 없습니다: {root}/data.yaml", file=sys.stderr)
        return 1
    record = dataset_record(root)
    if args.save:
        (root / RUN_RECORD).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    print("DATASET_RECORD=" + json.dumps(record, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
