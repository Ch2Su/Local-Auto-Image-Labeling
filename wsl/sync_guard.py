"""학습 세트를 복사해 넣어도 되는 WSL 폴더인가 — `sync_dataset.sh` 가 복사하기 **전에** 부른다 (2026-12-18 리뷰).

    python3 sync_guard.py <원본 세트> <WSL 폴더>     # 되면 폴더를 만들고 표식을 남긴다. 안 되면 까닭을 찍고 1 로 끝난다

복사는 대상의 `images/`·`labels/`·`ignore/` 를 원본과 똑같이 맞춘다(`rsync --delete` — 원본에 없는 파일은 지운다). 그래서 대상을 잘못
적으면(개인 사진이 든 폴더, 다른 프로그램의 데이터셋) 그 안의 파일이 묻지 않고 지워졌다. Windows 쪽 세트 만들기
(`trainer._folder_problem`)와 같은 규칙이다 — **소유가 불분명하면 지우기보다 멈춘다**:

- 없거나 빈 폴더 · 이 스크립트가 남긴 표식(`.autolabel_wsl_copy.json`)이 있는 폴더는 된다.
- 표식이 없으면(표식을 남기기 전의 사본) 모양으로 본다 — 세 폴더 안의 파일 이름이 모두 세트의 이름 꼴(`이름__<8자리>`)이고, data.yaml 의
  `path` 가 그 폴더 자신이면 된다(`sync_dataset.sh` 가 그렇게 적는다). data.yaml 이 아직 없으면(복사하다 멈춘 사본) 맨 위에 세트의 이름
  말고 다른 것이 없어야 한다.
- 원본과 대상이 같거나 한쪽이 다른 쪽 안이면 안 된다. 세 폴더 가운데 링크가 있어도 안 된다(링크가 가리키는 곳의 파일을 지운다).

WSL 의 `python3`(배포판 기본)로 돈다 — 표준 라이브러리만 쓴다(yaml 이 없을 수 있다).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MARKER = ".autolabel_wsl_copy.json"
SYNCED = ("images", "labels", "ignore")                     # sync_dataset.sh 가 --delete 로 맞추는 폴더
ENTRIES = frozenset({*SYNCED, "data.yaml", "data.yaml.tmp", "dataset_fingerprint.json"})
STEM = re.compile(r"__[0-9a-f]{8}$")                         # trainer._SET_STEM
CACHE_SUFFIXES = (".npy", ".cache")                         # 학습 캐시(Ultralytics 가 labels/<분할>.cache 를 남긴다)


def _marked(folder: Path) -> bool:
    try:
        info = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(info, dict) and info.get("made_by") == "autolabel"


def _yaml_path(spec: Path) -> str | None:
    """data.yaml 의 `path:` 한 줄 — sync_dataset.sh 가 작은따옴표로 감싸 적는다(안의 ' 는 '')."""
    try:
        for line in spec.read_text(encoding="utf-8").splitlines():
            if line.startswith("path:"):
                text = line[len("path:"):].strip()
                if len(text) >= 2 and text[0] == text[-1] == "'":
                    return text[1:-1].replace("''", "'")
                return text.strip('"')
    except (OSError, ValueError):
        pass
    return None


def _inside(child: Path, parent: Path) -> bool:
    """child 가 parent 와 같은 자리이거나 그 안인가 — 있는 폴더는 samefile 로(링크·`/mnt/c` 의 대소문자)."""
    for p in (child, *child.parents):
        if p == parent:
            return True
        try:
            if os.path.samefile(p, parent):
                return True
        except OSError:
            continue
    return False


def problem(src: Path, dst: Path) -> str | None:
    """`dst` 를 원본 세트 `src` 로 맞추면 안 되는 까닭. 되면 None."""
    s, d = Path(os.path.realpath(src)), Path(os.path.realpath(dst))
    if _inside(d, s) or _inside(s, d):
        return f"원본({src})과 복사할 폴더({dst})가 같거나 한쪽이 다른 쪽 안입니다"
    if not d.exists():
        return None
    if not d.is_dir():
        return f"{dst} 는 폴더가 아닙니다"
    for sub in SYNCED:
        if (d / sub).is_symlink():
            return f"{dst}/{sub} 가 링크입니다 — 맞추면 링크가 가리키는 곳의 파일이 지워집니다"
    names = {p.name for p in d.iterdir()}
    if not names or _marked(d):
        return None
    why = f"{dst} 에 이 프로그램이 복사한 학습 세트가 아닌 것이 있습니다"
    for sub in SYNCED:
        for p in (d / sub).rglob("*"):
            if not p.is_dir() and p.suffix not in CACHE_SUFFIXES and not STEM.search(p.stem):
                return f"{why}(예: {sub}/{p.relative_to(d / sub).as_posix()})"
    if (d / "data.yaml").exists():
        path = _yaml_path(d / "data.yaml")
        if path and os.path.realpath(path) == str(d):
            return None
        return f"{why}(data.yaml 의 path 가 이 폴더가 아니라 {path})"
    extra = sorted(names - ENTRIES)
    return f"{why}(예: {extra[0]})" if extra else None


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("사용법: python3 sync_guard.py <원본 세트> <WSL 폴더>", file=sys.stderr)
        return 2
    src, dst = Path(argv[0]), Path(argv[1])
    why = problem(src, dst)
    if why:
        print(f"복사하지 않았습니다 — {why}.\n"
              "  복사는 그 폴더의 images·labels·ignore 에서 원본에 없는 파일을 지웁니다. 빈 폴더나 새 폴더를 적으세요(웹 UI 는 설정의 "
              "wsl.dataset).")
        return 1
    dst.mkdir(parents=True, exist_ok=True)
    (dst / MARKER).write_text(json.dumps({"made_by": "autolabel", "src": str(src)}, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
