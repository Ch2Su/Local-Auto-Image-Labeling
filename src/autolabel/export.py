"""검수 완료된 라벨을 YOLO 포맷으로 내보낸다.

**폴더는 프로젝트마다 따로다** (기본 `export/<프로젝트>`, 2026-09-24). 예전 기본값 `export` 는
가시광·열화상·화재가 같이 써서, 차례로 내보내면 라벨이 한 폴더에 섞이고 `classes.txt`·
`data.yaml` 이 덮어써졌다. 다시 내보낼 때 지난번 파일(그 사이 빠진 이미지의 라벨)이 남아
있던 것도 같은 날 고쳤다 — 이 함수가 만든 폴더(표식 `export_info.json`)만 새로 쓰고, 표식 없는
폴더가 비어 있지 않으면 **쓰지 않고 멈춘다** (엉뚱한 폴더를 지우지 않게).

**그 폴더 안의 작업 폴더(`.export_building`)에 다 만든 뒤 바꿔 끼운다**(2026-12-18 외부 리뷰 P2-03 — 학습 세트 만들기와 같은 까닭).
전에는 지난번 것을 먼저 비우고 써서, 도중에 멈추면(깨진 그림·디스크 부족) 지난번 내보내기가 사라지고 몇 장만 남았다. 이제는 멈추면
지난번 것(표식까지)이 그대로다. 바꿔 끼우는 것은 내보내기가 쓰는 이름(`_ENTRIES`)뿐이라 그 폴더에 사람이 둔 다른 파일은 남는다.
만드는 동안 디스크는 두 벌만큼 쓴다. **만들고 바꿔 끼우는 동안 그 폴더의 `.export.lock` 을 잠근다**(`folder_lock` — 2026-12-18 2차 리뷰
P1-02: 서버와 CLI 가 같은 폴더로 동시에 내보내면 서로의 작업 폴더를 지워 빈 결과가 '끝남' 으로 남았다). 잠겨 있으면 기다리지 않고
멈춘다. **그림까지 내보내는데 원본을 하나도 못 찾아 한 장도 못 썼으면 바꿔 끼우지 않는다**(같은 리뷰 P2-06 — 외장 드라이브를 뺀 채 다시 내보내면 지난번
결과가 빈 결과로 바뀌었다).

**저장소 안에 내보내면 그 폴더에 `.gitignore`(`*`)를 둔다**. 자동 커밋 훅이 턴마다
`git add -A` 를 하므로, 기본값(`export/`, 무시됨)이 아닌 폴더로 내보낸 라벨·이미지 수천 개가 커밋되려
했다 — 그만큼이면 훅이 60초 제한에도 걸린다.

**data.yaml 은 DB 의 분할을 따른다**. 예전에는 늘 `train: images / val: images` 라 test 이미지까지
학습에 섞였다. 폴더(images/·labels/)는 그대로 두고 분할별 목록(train.txt·val.txt·test.txt — 줄마다 `./images/…`,
Ultralytics 가 목록 파일 기준으로 푼다)을 써서 data.yaml 이 그것을 가리킨다. 분할이 아직 없는 이미지는 목록에 넣지 않고
수만 알린다. `path:` 는 적지 않는다 — 없으면 Ultralytics 가 data.yaml 이 있는 폴더를 기준으로 삼는다(`path: .` 는 실행한
폴더 기준이었다). 표식이 **다른 DB 의 것이면** 비우지 않고 멈춘다(다른 프로젝트의 내보내기를 지우지 않게).
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

from .config import Config, inside, resolve
from .folder_lock import hold
from .paths import APP
from .masks import IGNORE_DIR, UNREADABLE, paints, split_boxes, write_ignore, write_masked
from .split import SPLITS
from .store import Store
from .yolo_io import write_yolo_txt

MARKER = "export_info.json"
LOCK = ".export.lock"                                   # 만들고 바꿔 끼우는 동안 잠그는 파일(folder_lock) — 늘 남는다, '빈 폴더' 판단에서 뺀다
_WORK, _OLD = ".export_building", ".export_old"        # 내보낼 폴더 **안**의 작업 폴더 — 같은 디스크라 이름 바꾸기로 끼운다
# 내보내기가 쓰는 이름 — 바꿔 끼울 때 이것만 옮긴다(표식은 따로 쓴다). labels.cache 는 그 폴더로 학습한 Ultralytics 가 남긴 것이다: 캐시
# 열쇠가 파일 경로·크기 합이라, 클래스 번호만 바뀐 라벨(크기가 같다)로 다시 내보내면 옛 라벨을 그대로 읽는다 — 함께 치운다
_ENTRIES = ("labels", "images", IGNORE_DIR, *(f"{s}.txt" for s in SPLITS), "classes.txt", "data.yaml", "labels.cache")
# 바꿔 끼우는 단계의 기록 — {"phase": "A"(지난번 것을 _OLD 로 옮기는 중) | "B"(새것을 끼우는 중), "id": 이번 바꾸기의 표}. 새 표식이
# 그 표(`swap`)를 갖고 제자리에 놓이는 순간(os.replace 한 번)이 바뀐 때다. 바꾸는 도중 프로세스가 죽으면(강제 종료·정전) 다음 내보내기가
# 이 기록을 보고 지난번 것을 되살린다(`_recover` — 2026-12-20 4차 전체 리뷰 P2-08: 전에는 다음 내보내기가 `_OLD` 를 지워 지난번 결과를
# 잃었고, 바꾼 뒤 표식 쓰기가 실패하면 표식의 수와 실제 라벨이 어긋났다)
_SWAP = ".export_swap.json"


def default_export_dir(cfg: Config) -> Path:
    """`export/<프로젝트>` — 프로젝트 이름은 DB 가 든 폴더 이름(예: `data/visible/labeling.db` → visible)."""
    return resolve("export") / cfg.db.parent.name


@dataclass
class ExportReport:
    out_dir: Path
    images: int = 0
    boxes: int = 0
    copied_images: int = 0
    cleared: bool = False       # 지난번 내보내기를 비우고 다시 썼나
    missing: list[str] = field(default_factory=list)       # 이미지를 함께 내보내는데 원본이 없어 뺀 것(라벨도 안 씀)
    splits: dict[str, int] = field(default_factory=dict)    # 분할 목록(train.txt …)에 넣은 장수. 비면 분할 없음
    unassigned: int = 0         # DB 에 분할이 아직 없어 목록에서 뺀 장수 (다음 학습·split 때 배정된다)
    masked: int = 0             # 가릴 영역을 칠해 내보낸 이미지 (masks.py — 이미지를 함께 내보낼 때만)
    mask_dropped: int = 0       # 그 영역에 반 이상 가려져 라벨에서 뺀 박스
    masked_raw: int = 0         # 영역이 있지만 칠하지 않고 DB 박스 그대로 쓴 train·val 이미지 (라벨만 내보냄)
    masked_test: int = 0        # 영역이 있는 test 이미지 — 칠하지 않고 반 이상 가려진 박스만 뺐다(그 자리는 ignore/, 11-24)
    outside: list[str] = field(default_factory=list)       # 그림 폴더 밖·그림 아닌 path — 그림을 내보내지 않고 뺐다

    def summary(self) -> str:
        lines = [
            f"내보낸 위치 : {self.out_dir}" + ("  (지난번 내보내기를 비우고 새로 씀)" if self.cleared else ""),
            f"라벨 파일   : {self.images}개 (박스 {self.boxes}개)",
        ]
        if self.copied_images:
            lines.append(f"복사한 이미지: {self.copied_images}장")
        if self.outside:
            lines.append(f"  프로젝트 데이터 폴더 밖이거나 그림이 아닌 경로 {len(self.outside)}장은 뺐습니다 "
                         f"(그 폴더를 설정 data.image_roots 에 적으면 함께 나갑니다. 예: {self.outside[:2]})")
        if self.missing:
            lines.append(f"  원본이 없어 뺀 이미지 {len(self.missing)}장 — 라벨도 쓰지 않았습니다 (예: {self.missing[:2]})")
        if self.splits:
            lines.append("분할 목록   : " + ", ".join(f"{s}.txt {n}장" for s, n in self.splits.items()))
            if self.unassigned:
                lines.append(f"  분할이 아직 없는 {self.unassigned}장은 목록에 넣지 않았습니다 "
                             "(라벨은 labels/ 에 있다 — 다음 학습이나 labeler.py split 때 배정된다)")
        elif self.images:
            lines.append("  DB 에 분할(train·val·test)이 없어 data.yaml 의 train·val 이 모두 images/ 입니다")
        if self.masked or self.masked_test:
            lines.append(f"가릴 영역  : 반 이상 가려진 박스 {self.mask_dropped}개를 라벨에서 뺐습니다"
                         + (f" — {self.masked}장은 그 자리를 회색(114)으로 칠해 내보냈습니다" if self.masked else ""))
        if self.masked_test:
            lines.append(f"  test {self.masked_test}장은 칠하지 않았습니다 — 그 자리는 채점에서 뺄 곳으로 {IGNORE_DIR}/ 에 "
                         "그림으로 남겼습니다(wsl/eval_test.py 가 읽는다"
                         + ("" if self.copied_images else " — 받는 쪽이 원본을 images/ 에 두면 그 그림과 짝이 된다") + ")")
        if self.masked_raw:
            lines.append(f"  가릴 영역이 있는 {self.masked_raw}장은 칠하지 않고 DB 박스 그대로 썼습니다 "
                         "(이미지를 함께 내보내지 않아서)")
        return "\n".join(lines)


def _same_file(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def project_overlap(out_dir: Path, cfg: Config) -> Path | None:
    """out_dir 가 프로젝트 데이터 폴더(그림 폴더 `image_roots` — DB 폴더·미라벨·정리·시드 — 와 학습 세트)와 같거나 그 안·그 위면 그
    폴더(아니면 None). 새 프로젝트의 빈 `labeled/` 로 한 번 내보내면 표식이 생기고, 정리가 원본을 그
    아래 `images/<카메라>/` 로 옮긴 뒤 다시 같은 곳으로 내보내면 내보내기가 `images/` 를 통째로 지워 원본이 사라졌다."""
    base = cfg.db.parent
    for root in [*cfg.image_roots(), cfg.dataset]:
        if inside(root, [out_dir]):                       # 내보낼 폴더가 그 폴더를 품는다(같은 자리 포함)
            return root
        # 그 폴더 안 — DB 폴더만은 예외: 그림은 그 아래 미라벨·정리·시드에만 있고(그 셋은 따로 본다), DB 폴더 안의 새 폴더
        # (data/<프로젝트>/labels_only 같은)로 내보내는 것은 원본을 건드리지 않는다
        if root != base and inside(out_dir, [root]):
            return root
    return None


def _check(out_dir: Path, cfg: Config) -> bool:
    """쓸 수 있는 폴더인가만 본다(아무것도 쓰지 않는다) — 안 되면 RuntimeError. 지난번 내보내기가 들어 있으면 True.

    이 함수가 만든 폴더(표식 파일이 있음)에만 쓴다. 표식 없이 무언가 들어 있는 폴더는
    다른 용도일 수 있어 건드리지 않고 멈춘다. 잠금을 잡기 **전에도** 부른다 — 남의 폴더에 잠금 파일을 남기지 않게.
    """
    again = False
    clash = project_overlap(out_dir, cfg)
    if clash:
        raise RuntimeError(
            f"{out_dir} 는 프로젝트 데이터 폴더({clash})와 겹쳐 내보내지 않습니다 — 내보내기는 다시 쓸 때 images/·labels/ 를 "
            "통째로 비우므로, 정리(labeled)·미라벨·DB 폴더와 겹치면 원본이 지워질 수 있습니다. 다른 폴더를 고르세요.")
    if out_dir.exists() and any(p.name != LOCK for p in out_dir.iterdir()):
        marker = out_dir / MARKER
        if not marker.exists():
            raise RuntimeError(
                f"{out_dir} 에 이미 다른 파일이 있습니다. 내보내기는 빈 폴더나 예전 내보내기 폴더에만 "
                "씁니다 — 다른 폴더를 고르거나 그 폴더를 비우세요."
            )
        # 표식이 있어도 **다른 DB(프로젝트)의 내보내기면** 비우지 않는다 — 예전에는 표식만 보고 지웠다.
        try:
            prev_db = json.loads(marker.read_text(encoding="utf-8")).get("db")
        except (OSError, ValueError, AttributeError):
            prev_db = None
        if not prev_db or not _same_file(prev_db, cfg.db):
            raise RuntimeError(
                f"{out_dir} 는 다른 DB 의 내보내기입니다 (표식의 DB: {prev_db or '읽지 못함'}, 지금 DB: {cfg.db}). "
                "다른 프로젝트의 결과를 지우지 않게 멈췄습니다 — 다른 폴더를 고르거나, 필요 없는 폴더면 직접 비우세요."
            )
        again = True
    return again


def _prepare(out_dir: Path, cfg: Config) -> bool:
    """쓸 폴더를 준비한다(빈 작업 폴더 `_WORK` 까지) — 잠금(`LOCK`) 안에서 부른다. 지난번 내보내기가 들어 있으면 True — **그것은 아직
    건드리지 않는다**. 새 폴더에 표식을 **먼저** 남기는 이유: 끝에만 쓰면 첫 내보내기가 도중에 죽었을 때 표식 없는 폴더가 남아 다음
    내보내기가 거절된다.
    """
    again = _check(out_dir, cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not again:
        _write_marker(out_dir, {"db": str(cfg.db), "finished": False})
    # 소스 저장소(git) 안에 내보낼 때만 — 배포판에는 저장소가 없다(APP.source_dir None, paths.py). 개발 모드에서는 전과 같은 자리다
    src_repo = APP.source_dir
    if src_repo is not None and out_dir.resolve().is_relative_to(src_repo) and not (out_dir / ".gitignore").exists():
        (out_dir / ".gitignore").write_text("# labeler.py export 가 만든 폴더 — git 에 담지 않는다\n*\n", encoding="utf-8")
    _recover(out_dir)                        # 바꿔 끼우다 죽은 지난번 내보내기 — _OLD 를 지우기 전에 되살린다
    for name in (_WORK, _OLD):               # 지난번에 죽은 내보내기가 남긴 것(이 폴더는 우리 것이다 — 위에서 표식을 봤다)
        if (out_dir / name).exists():
            shutil.rmtree(out_dir / name)
    (out_dir / _WORK).mkdir()
    return again


def _set_phase(out_dir: Path, phase: str, swap_id: str) -> None:
    tmp = out_dir / (_SWAP + ".tmp")
    tmp.write_text(json.dumps({"phase": phase, "id": swap_id}), encoding="utf-8")
    os.replace(tmp, out_dir / _SWAP)


def _recover(out_dir: Path) -> None:
    """바꿔 끼우는 도중 죽은 내보내기(`_SWAP` 이 남음)를 정리한다 — 잠금 안, 표식을 본 뒤에 부른다. 새 표식이 놓였으면(그 바꾸기의
    표가 표식에 있다) 바꾸기는 끝난 것이라 기록만 지운다. 아니면 끼우던 새것을 빼고 `_OLD` 의 지난번 것을 제자리로 되돌린다 — 표식은
    바꾸기 내내 지난번 것이라 되살린 결과와 맞는다."""
    journal = out_dir / _SWAP
    if not journal.exists():
        return
    try:
        state = json.loads(journal.read_text(encoding="utf-8"))
        phase, swap_id = state["phase"], state["id"]
    except (OSError, ValueError, KeyError, TypeError):
        phase = swap_id = None               # 쓰다 만 기록 — 바꾸기는 그 기록보다 뒤의 일이니 시작하지 않았다(A 로 본다)
    try:
        done = json.loads((out_dir / MARKER).read_text(encoding="utf-8")).get("swap") == swap_id and swap_id is not None
    except (OSError, ValueError, AttributeError):
        done = False
    old = out_dir / _OLD
    if not done and old.is_dir():
        if phase == "B":                     # 지난번 것은 모두 _OLD 에 있다 — 제자리에 있는 것은 끼우다 만 새것이다(지난번에 없던 이름도)
            for name in _ENTRIES:
                gone = out_dir / name
                if gone.is_dir() and not gone.is_symlink():
                    shutil.rmtree(gone)
                elif gone.exists() or gone.is_symlink():
                    gone.unlink()
            # 새것을 다 뺐다 — 되돌리기 **전에** A 로 적는다(_swap_in 과 같다). B 로 둔 채 되돌리다 또 멈추면, 그다음 내보내기가 여기서
            # 되돌려 둔 지난번 것을 '끼우다 만 새것' 으로 보고 지웠다(2026-12-24 전체 리뷰)
            _set_phase(out_dir, "A", swap_id)
        for name in _ENTRIES:
            if (old / name).exists() and not (out_dir / name).exists():
                (old / name).rename(out_dir / name)
    journal.unlink()


def _swap_in(out_dir: Path, info: dict) -> None:
    """작업 폴더에 다 만든 것을 제자리로 — 지난번 것(`_ENTRIES`)을 `_OLD` 로 치우고 새것을 끼운 뒤 새 표식(info)을 놓는다. 도중에
    하나라도 못 옮기면(다른 프로그램이 그 폴더를 연 채다) 옮긴 것을 모두 되돌리고 멈춘다 — 지난번 라벨과 이번 라벨이 섞이지 않게.
    도중에 프로세스가 죽으면 다음 내보내기가 `_SWAP` 을 보고 되살린다(`_recover`). **표식을 놓는 것이 바꾸기의 끝이다** — 표식은
    작업 폴더에 먼저 써 두고 os.replace 한 번으로 바꾼다(전에는 바꾼 뒤 따로 써서, 그것이 실패하면 표식이 지난번 수를 말했다)."""
    work, old = out_dir / _WORK, out_dir / _OLD
    swap_id = secrets.token_hex(8)
    _write_marker(work, {**info, "swap": swap_id})
    old.mkdir()
    moved_old: list[tuple[Path, Path]] = []      # 지난번 것 → _OLD
    moved_new: list[tuple[Path, Path]] = []      # 새것 → 제자리
    in_b = False
    try:
        _set_phase(out_dir, "A", swap_id)
        for name in _ENTRIES:
            if (out_dir / name).exists():
                (out_dir / name).rename(old / name)
                moved_old.append((out_dir / name, old / name))
        _set_phase(out_dir, "B", swap_id)
        in_b = True
        for name in _ENTRIES:
            if (work / name).exists():
                (work / name).rename(out_dir / name)
                moved_new.append((work / name, out_dir / name))
        os.replace(work / MARKER, out_dir / MARKER)
    except BaseException:
        if _marker_swap(out_dir) == swap_id:
            raise                                # 새 표식이 놓였다 — 바꾸기는 끝났다(그 직후의 Ctrl+C). 되돌리면 표식과 라벨이 어긋난다
        for was, now in reversed(moved_new):     # 끼운 새것을 먼저 빼고
            now.rename(was)
        if in_b:
            # 제자리에 새것이 하나도 없다 — 지난번 것을 되돌리기 **전에** A 로 적는다(2026-12-21 Gemini 묶음 21 P1: B 로 남은 채
            # 되돌리다 멈추면 다음 내보내기의 _recover 가 제자리에 되돌려 둔 지난번 것을 '끼우다 만 새것' 으로 보고 지웠다). A 를 못
            # 적으면 여기서 멈춘다 — B 로 남아도 제자리에 아무것도 없어 _recover 가 _OLD 에서 모두 되살린다
            _set_phase(out_dir, "A", swap_id)
        for was, now in reversed(moved_old):
            now.rename(was)
        old.rmdir()
        (out_dir / _SWAP).unlink(missing_ok=True)     # 다 되돌렸다 — 되돌리다 멈추면 기록이 남아 다음 내보내기가 마저 되살린다
        raise
    try:
        (out_dir / _SWAP).unlink()
    except OSError:
        pass                                     # 남아도 다음 내보내기가 표식의 표로 '끝난 바꾸기' 로 알아본다
    shutil.rmtree(old, ignore_errors=True)       # 못 지운 것은 다음 내보내기가 치운다
    shutil.rmtree(work, ignore_errors=True)


def _marker_swap(out_dir: Path) -> str | None:
    """지금 표식이 적은 바꾸기 표(`swap`) — 없거나 못 읽으면 None."""
    try:
        got = json.loads((out_dir / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got.get("swap") if isinstance(got, dict) else None


def _write_marker(out_dir: Path, info: dict) -> None:
    """표식을 쓴다 — 옆 임시 파일에 다 쓴 뒤 바꿔 끼운다(쓰다 죽으면 반쯤 쓴 표식이 남아 다음 내보내기가 그 폴더를 '남의 것' 으로 봤다)."""
    info = {**info, "at": datetime.now().isoformat(timespec="seconds")}
    tmp = out_dir / (MARKER + ".tmp")
    tmp.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, out_dir / MARKER)


def export_yolo(
    cfg: Config,
    store: Store,
    out_dir: Path | None = None,
    *,
    with_images: bool = False,
    statuses: tuple[str, ...] = ("approved",),
) -> ExportReport:
    """승인된 이미지의 라벨을 out_dir/labels 에 YOLO .txt 로 저장한다. 다 만든 뒤에 지난번 것과 바꿔 끼운다(머리말).

    out_dir 를 주지 않으면 `export/<프로젝트>`. 같은 이름의 이미지가 여러 폴더에 있을 수
    있으므로 경로 해시를 붙여 구분한다. with_images=True 면 out_dir/images 에 이미지도 함께
    복사해 그대로 학습에 쓸 수 있다 — 원본이 없는 이미지는 라벨도 쓰지 않는다(이미지 없는 라벨만
    남으면 그 폴더로 학습할 때 어긋난다). 분할은 DB 의 images.split 을 그대로 목록 파일로 쓴다(머리말).
    """
    out_dir = Path(out_dir) if out_dir else default_export_dir(cfg)
    # 행·박스·가릴 영역·클래스 이름은 한 읽기로 같은 시점을 본다(store.approved_snapshot, 2026-11-29 Gemini 리뷰 — 따로 읽던 때는
    # 그 사이 고친 이미지가 옛 박스 + 새 영역으로 나갔다). 클래스 번호가 어긋나면 여기서 멈춘다(폴더를 만들기 전).
    records, masks, classes = store.approved_snapshot(tuple(statuses))
    _check(out_dir, cfg)                     # 남의 폴더면 잠금 파일을 만들기 전에 멈춘다
    out_dir.mkdir(parents=True, exist_ok=True)
    with hold(out_dir / LOCK, f"{out_dir} 로 다른 내보내기가 도는 중입니다(검수 서버·CLI) — 끝난 뒤 다시 내보내세요. "
                              "지난번 내보내기는 그대로입니다."):
        report = ExportReport(out_dir=out_dir, cleared=_prepare(out_dir, cfg))
        try:
            _write_export(cfg, records, masks, classes, out_dir / _WORK, report, with_images=with_images)
            if with_images and records and not report.images and (report.missing or report.outside):
                # 그림을 내보낼 장이 있었는데 원본을 하나도 못 찾았다(드라이브를 뺐다 등) — 빈 결과로 지난번 것을 바꾸지 않는다. 라벨만
                # 내보낼 때는 원본을 test 의 가릴 영역(ignore/)에만 쓴다 — 그 장만 빠지고 나머지는 나간다
                raise RuntimeError(
                    f"내보낼 이미지 {len(records)}장의 원본을 하나도 쓰지 못했습니다(없음 {len(report.missing)} · 그림 폴더 밖 "
                    f"{len(report.outside)}, 예: {(report.missing or report.outside)[0]}) — 원본 폴더·드라이브가 연결돼 있는지 보세요. "
                    "지난번 내보내기는 그대로 두었습니다.")
            _swap_in(out_dir, {
                "db": str(cfg.db), "finished": True, "statuses": list(statuses),
                "images": report.images, "boxes": report.boxes, "with_images": with_images,
                "splits": report.splits, "unassigned": report.unassigned, "missing": len(report.missing),
            })
        except BaseException:
            shutil.rmtree(out_dir / _WORK, ignore_errors=True)
            raise
    return report


def _write_export(cfg: Config, records: list, masks: dict, classes: list[str], root: Path, report: ExportReport,
                  *, with_images: bool) -> None:
    """root(작업 폴더)에 라벨·그림·목록·data.yaml 을 쓰고 report 를 채운다."""
    labels_dir = root / "labels"
    images_dir = root / "images"
    labels_dir.mkdir(parents=True, exist_ok=True)
    if with_images:
        images_dir.mkdir(parents=True, exist_ok=True)

    lists: dict[str, list[str]] = {s: [] for s in SPLITS}

    seen: set[str] = set()
    # 가릴 영역 (masks.py) — train·val 은 이미지를 함께 내보낼 때만 칠한다, test 는 늘 안 칠한다. 행·박스·영역은 위에서 한 읽기로 떴다
    for row, boxes in records:
        src = Path(row["path"])
        # 그림을 내보내거나 읽는 장은 그림 폴더 안의 그림만(Config.image_file_ok) — 내보내기는 밖으로 나가는 길이라, 받은 DB 의 path 가
        # 가리키는 아무 파일이나 복사하지 않는다
        if (with_images or masks.get(row["id"])) and not cfg.image_file_ok(src):
            report.outside.append(str(src))
            continue
        if with_images and not src.exists():
            report.missing.append(str(src))
            continue
        stem = src.stem
        # Windows 는 파일 이름의 대소문자를 가리지 않는다 — IMG_1 과 img_1 은 같은 .txt 다.
        if stem.lower() in seen:
            # 해시를 붙인 이름도 이미 있을 수 있다 — 정리(tidy._free_name)가 같은 공식으로 붙인 `frame__<해시>` 가 앞에 나왔으면
            # 같은 자리를 다시 거친 새 frame.jpg 의 이름이 그것과 같아 앞의 그림·라벨·ignore 를 덮었다
            base = f"{stem}__{hashlib.sha1(str(src).encode()).hexdigest()[:8]}"
            stem, k = base, 1
            while stem.lower() in seen:
                k += 1
                stem = f"{base}_{k}"

        suffix = src.suffix
        rects = masks.get(row["id"])
        ignore = None
        if rects and not paints(row.get("split")):
            # test — 그림은 실제 화면 그대로, 반 이상 가려진 박스는 빼고 그 자리는 ignore/ 그림으로(masks.py 'test 의 영역')
            boxes, dropped = split_boxes(boxes, rects)
            ignore, rects = rects, None
        elif rects and not with_images:
            # 라벨만 내보내면 받는 쪽은 원본을 쓴다 — 칠하지 않은 그림에서 박스만 빼면 그 사람들이 배경이 된다(DB 박스 그대로).
            report.masked_raw += 1
            rects = None
        if with_images:                  # 이미지를 먼저 — 복사가 안 되면 라벨도 쓰지 않는다
            try:
                if rects:
                    suffix = ".jpg"
                    write_masked(src, images_dir / f"{stem}{suffix}", rects)
                else:
                    shutil.copy2(src, images_dir / f"{stem}{suffix}")
            except FileNotFoundError:
                report.missing.append(str(src))
                continue
            except UNREADABLE as exc:    # 깨진·너무 큰 그림 — 칠하지 않고 내보내면 가린 자리가 드러난다(학습 세트와 같이 멈춘다)
                if not rects:
                    raise
                raise RuntimeError(f"가릴 영역을 칠하지 못했습니다 (id {row['id']}): {src}: {exc}") from exc
            report.copied_images += 1
            if rects:
                boxes, dropped = split_boxes(boxes, rects)
                report.masked += 1
                report.mask_dropped += len(dropped)
        if ignore and not src.exists():
            # 원본이 없어 채점에서 뺄 자리 그림(ignore/)을 못 쓴다 — 라벨만 쓰면 그 자리의 예측이 전부 헛 박스로 세진다. 라벨도 쓰지
            # 않고 '원본 없음' 으로 알린다(전에는 그림 없이 라벨만 나갔다)
            report.missing.append(str(src))
            continue
        if ignore:                      # 이미지를 못 내보내 건너뛴 장은 세지 않는다(위의 continue)
            report.masked_test += 1
            report.mask_dropped += len(dropped)
            if src.exists():
                try:
                    write_ignore(src, root / IGNORE_DIR / f"{stem}.png", ignore)
                except UNREADABLE as exc:
                    raise RuntimeError(f"채점에서 뺄 자리의 그림을 쓰지 못했습니다 (id {row['id']}): {src}: {exc}") from exc
        seen.add(stem.lower())
        write_yolo_txt(labels_dir / f"{stem}.txt", boxes)
        report.images += 1
        report.boxes += len(boxes)
        if row.get("split") in lists:
            lists[row["split"]].append(f"./images/{stem}{suffix}")
        else:
            report.unassigned += 1

    (root / "classes.txt").write_text("\n".join(classes) + "\n", encoding="utf-8")
    head = ["# labeler.py export 가 만든 파일 — path 는 일부러 적지 않는다(없으면 이 파일이 있는 폴더가 기준이다)."]
    if any(lists.values()):
        for s in SPLITS:
            if s != "test" or lists[s]:
                (root / f"{s}.txt").write_text("".join(f"{p}\n" for p in lists[s]), encoding="utf-8")
                report.splits[s] = len(lists[s])
        spec: dict = {s: f"{s}.txt" for s in report.splits}
        head.append("# train·val·test 는 DB 의 분할(images.split) 그대로다. test 는 학습·best.pt 고르기에 쓰지 말 것.")
        if report.unassigned:
            head.append(f"# 분할이 아직 없는 {report.unassigned}장은 목록에 없다(라벨은 labels/ 에 있다).")
    else:
        spec = {"train": "images", "val": "images"}
        head.append("# DB 에 분할(train·val·test)이 없어 train·val 이 모두 images/ 다 — val 점수는 학습한 이미지로 잰 값이 된다.")
    if not with_images:
        head.append("# 이미지를 함께 내보내지 않았다(images/ 가 비어 있다) — 그대로는 학습할 수 없다.")
    if report.masked:
        head.append(f"# 가릴 영역이 있는 {report.masked}장은 그 자리를 회색(114)으로 칠한 JPEG 이고, 반 이상 가려진 박스는 라벨에서 뺐다.")
    if report.masked_test:
        head.append(f"# test 에서 가릴 영역이 있는 {report.masked_test}장은 칠하지 않았고, 그 자리는 채점에서 뺄 곳으로 "
                    f"{IGNORE_DIR}/ 에 그림이 있다(반 이상 가려진 박스는 라벨에서 뺐다 — wsl/eval_test.py 가 읽는다).")
    if report.masked_raw:
        head.append(f"# 가릴 영역이 있는 {report.masked_raw}장은 칠하지 않고 DB 박스 그대로다(라벨만 내보냈다).")
    (root / "data.yaml").write_text(
        "\n".join(head) + "\n"
        + yaml.safe_dump({**spec, "names": dict(enumerate(classes))}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
