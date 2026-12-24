"""검수를 마친 이미지를 자동 라벨링 폴더 밖으로 옮겨 정리한다.

data/unlabeled 는 '아직 처리할 것'만 남아 있어야 남은 작업량이 보인다. 승인된
이미지를 그대로 두면 자동 라벨링을 돌릴 때마다 폴더가 계속 불어난다.

옮길 때 라벨 .txt 도 함께 쓴다. 다만 이것은 **정리한 그 시점의 사본**이다 (2026-11-05 에 문구를 고침) —
그 뒤 검수 UI 에서 고친 박스나 tools/merge_class.py 같은 일괄 변경은 이 .txt 에 반영되지 않는다(실측:
legacy/labeled 716장 중 98장이 DB 와 달랐고, 합친 옛 van(8번) 박스가 44개 남아 있었다). 그래서 이 폴더로 DB 를
되살리지 말 것 — 되살리기는 DB 백업(`<DB 폴더>/backups/`·다른 디스크 백업)으로, 최신 라벨이 필요하면 내보내기(export)로.

**절대 덮어쓰지 않는다** (2026-09-27 에 고침). 예전에는 이름이 겹치면 `원래이름__<원래 경로의
해시>` 로 한 번만 바꿨는데, 같은 이름(`images (1).jpg`)으로 받은 사진이 **같은 자리**
(`unlabeled/images (1).jpg`)를 두 번 거쳐 오면 해시까지 같아져서, 두 번째 정리가 첫 번째 사진
파일을 덮어썼다(Windows 의 `shutil.move` 는 대상이 있으면 복사로 넘어가 덮어쓴다). 이어서 DB
경로 갱신이 경로 중복으로 실패해 파일만 옮겨진 행이 '파일 없음' 이 됐고, 함께 도는 prune 이 그
행(라벨 포함)을 지웠다 — 6639·6641 의 원본 사진을 잃고 6676·6686 의 행이 사라졌다. 지금은
이미지·라벨 이름이 둘 다 비어 있을 때까지 번호를 붙이고, DB 갱신에 실패하면 파일을 되돌린다.
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Config, inside
from .provenance import is_camera_key
from .store import Store, copy_db, free_backup_path
from .yolo_io import plain_image_open, write_yolo_txt

ProgressFn = Callable[[int, int, str], None]


@dataclass
class TidyReport:
    moved: int = 0
    boxes: int = 0
    skipped_missing: list[str] = field(default_factory=list)
    renamed: int = 0
    dest: Path | None = None
    errors: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)     # 도는 사이 승인을 풀었거나 경로가 바뀌어 옮기지 않은 것
    outside: list[str] = field(default_factory=list)     # 미라벨 폴더 아래로 적혔지만 `..`·링크를 풀면 밖이거나 그림 파일 자리가
                                                         # 아닌 것(폴더·그림 아닌 확장자 — Config.image_file_ok) — 옮기지 않았다

    def summary(self) -> str:
        if not self.moved and not self.errors and not self.changed and not self.outside:
            return "옮길 이미지가 없습니다. (자동 라벨링 폴더에 승인된 이미지가 없음)"
        lines = [
            f"옮긴 이미지 : {self.moved}장 (라벨 박스 {self.boxes}개)",
            f"옮긴 위치   : {self.dest}",
        ]
        if self.renamed:
            lines.append(f"  이름 충돌로 뒤에 해시를 붙인 파일 {self.renamed}개")
        if self.skipped_missing:
            lines.append(
                f"  원본이 사라져 건너뛴 이미지 {len(self.skipped_missing)}장"
                f" (예: {self.skipped_missing[:2]})"
            )
        if self.changed:
            lines.append(f"  정리하는 사이 상태나 경로가 바뀌어 옮기지 않은 이미지 {len(self.changed)}장"
                         f" (예: {self.changed[:2]})")
        if self.outside:
            lines.append(f"  미라벨 폴더 밖을 가리키거나 그림 파일이 아니라 옮기지 않은 이미지 {len(self.outside)}장"
                         f" (예: {self.outside[:2]})")
        if self.errors:
            lines.append(f"  오류 {len(self.errors)}건: {self.errors[:3]}")
        return "\n".join(lines)


@dataclass
class PurgeReport:
    """휴지통 비우기 결과."""

    files_deleted: int = 0
    rows_deleted: int = 0
    boxes: int = 0
    already_gone: int = 0
    errors: list[str] = field(default_factory=list)
    kept: int = 0               # 비우는 사이 휴지통에서 꺼낸(또는 옮겨진) 이미지 — 지우지 않았다
    newer: int = 0              # 확인창을 본 뒤 휴지통에 들어온(또는 꺼냈다 다시 버린) 이미지 — 지우지 않았다(only=)
    outside: list[str] = field(default_factory=list)   # 프로젝트 데이터 폴더 밖의 파일 — 파일도 행도 그대로 두었다

    def summary(self) -> str:
        if not self.rows_deleted and not self.errors and not self.kept and not self.outside and not self.newer:
            return "휴지통이 비어 있습니다."
        lines = [
            f"휴지통을 비웠습니다: 이미지 {self.rows_deleted}장 삭제 "
            f"(원본 파일 {self.files_deleted}개, 라벨 박스 {self.boxes}개)"
        ]
        if self.already_gone:
            lines.append(f"  원본이 이미 없던 항목 {self.already_gone}개")
        if self.kept:
            lines.append(f"  비우는 사이 휴지통에서 꺼낸 이미지 {self.kept}장은 지우지 않았습니다")
        if self.newer:
            lines.append(f"  확인한 뒤 휴지통에 들어온(꺼냈다 다시 버린) 이미지 {self.newer}장은 지우지 않았습니다 — 다시 비우면 묻습니다")
        if self.outside:
            lines.append(f"  프로젝트 데이터 폴더(DB 폴더·설정 data 의 폴더) 밖의 파일 {len(self.outside)}개는 파일도 항목도 그대로 "
                         f"두었습니다 (예: {self.outside[:2]})")
        if self.errors:
            lines.append(f"  파일을 지우지 못함 {len(self.errors)}건: {self.errors[:3]}")
        return "\n".join(lines)


def _tidy_label(cfg: Config, img: Path) -> Path | None:
    """정리된 그림(`labeled/images/<카메라>/x.jpg`)의 라벨 사본 자리(`labeled/labels/<카메라>/x.txt`). 정리된 그림이 아니면 None.

    그 자리가 링크를 풀면 그림 폴더(`Config.image_roots`) 밖이면 None — `labels/<카메라>` 가 밖을 가리키는 링크면 휴지통 비우기가 밖의
    파일을 지웠다(2026-12-21 Gemini 묶음 21 P2, 루트 규칙 '그런 새 길도 inside')."""
    try:
        rel = Path(img).resolve().relative_to((cfg.labeled / "images").resolve())
    except (ValueError, OSError):
        return None
    lbl = (cfg.labeled / "labels" / rel).with_suffix(".txt")
    return lbl if inside(lbl, cfg.image_roots()) else None


def purge_trashed(
    cfg: Config,
    store: Store,
    *,
    delete_files: bool = True,
    progress: ProgressFn | None = None,
    only: dict[int, int] | None = None,
) -> PurgeReport:
    """휴지통(trashed) 이미지를 영구 삭제한다.

    원본 파일과 DB 항목(라벨 포함)을 모두 지운다. 되돌릴 수 없다.
    파일 삭제에 실패해도 DB 항목은 지우지 않아, 다시 시도할 수 있게 남겨둔다.

    `only`({id: 편집 버전} — 검수 화면의 확인창이 본 휴지통, `store.trashed_revs`)를 주면 그 장들 가운데 버전이 그대로인 것만 지운다
    (2026-12-18 2차 리뷰 P1-01 — 전에는 확인창이 본 장수만 보이고 작업이 시작될 때의 휴지통 전부를 지워, 그사이 다른 탭이 버린 장까지
    원본째 사라졌다). CLI `purge --yes` 는 주지 않는다 — '지금 휴지통 전부' 다.
    """
    report = PurgeReport()
    rows = store.list_images(status="trashed", limit=10**9)
    if only is not None:
        rows_now = len(rows)
        rows = [r for r in rows if int(r["id"]) in only]
        report.newer += rows_now - len(rows)
        report.kept += len(set(only) - {int(r["id"]) for r in rows})       # 확인한 뒤 휴지통에서 꺼냈다
    if not rows:
        return report

    # 목록은 시작할 때 한 번 읽는다 — 도는 사이 사람이 그중 하나를 되살릴 수 있다(검수 화면의 '검수 대기로'). 그래서 한 장씩
    # 쓰기 잠금 안에서 '아직 휴지통인가' 를 보고 파일과 행을 함께 지운다(store.purge_row, 2026-11-27 — 전에는 처음 읽은
    # 목록 그대로 파일을 지우고 끝에 id 로만 행을 지워, 되살린 이미지의 원본·라벨이 사라졌다).
    total = len(rows)
    for n, row in enumerate(rows, 1):
        src = Path(row["path"])
        if progress:
            progress(n, total, src.name)
        # 그림 폴더 안 · 그림 확장자 · DB 폴더의 메타 자리 아님(Config.image_file_ok — DB 폴더의 cameras.yaml·
        # labeling.db·backups 를 가리키는 행도 막는다). 폴더를 가리키는 행도 지우지 않는다
        if delete_files and (not cfg.image_file_ok(src) or src.is_dir()):
            # 받은 DB 의 path 는 프로젝트 밖의 아무 파일이나 가리킬 수 있다 — 우리 파일이 아니니 지우지 않고, 원본과 함께 지우는
            # 것이 휴지통 비우기라 행도 남긴다(GPT-6.2 Astra 리뷰)
            report.outside.append(str(src))
            continue
        did: dict[str, bool] = {}

        def unlink(src: Path = src, did: dict = did) -> None:
            if not delete_files:
                return
            # 정리(tidy)가 옆에 써 둔 라벨 사본도 지운다 — 남으면 카메라 폴더에 파일이 있는 것으로 보여 카메라 지우기·키 다시 쓰기가
            # 영영 막혔다. 순서: 라벨 사본을 옆 이름으로 **치워 두고** → 그림을 지우고 → 치운 사본을 지운다. 그림을 못 지우면 사본을
            # 제자리로 돌린다 — 그 장은 휴지통에 그대로 남는다(DB 도 되돌린다). 전에는 그림을 먼저 지워 라벨이 잠겼으면 원본만 사라졌고
            # (4차 전체 리뷰 P2-07), 그 뒤로는 라벨을 먼저 지워 그림이 잠겼으면 라벨 사본만 사라졌다(2026-12-21 Gemini 묶음 21 P2).
            # 치워 둔 채 서버가 죽었으면 사본은 옆 이름으로만 남아 있다 — 다시 비울 때 그것을 치워 둔 사본으로 이어받는다(2026-12-24 전체
            # 리뷰: `.txt` 만 찾아 성공이라고 하고 남겨, 그 카메라를 지울 수 없었다). 행은 끝에 지우니 죽은 뒤에는 늘 다시 비운다
            lbl = _tidy_label(cfg, src)
            held = None
            if lbl is not None:
                aside = lbl.with_name(lbl.name + ".purging")
                if lbl.exists() or lbl.is_symlink():
                    os.replace(lbl, aside)              # 못 치우면(잠김) OSError — 아무것도 안 지웠다
                    held = aside
                elif aside.exists() or aside.is_symlink():
                    held = aside
            try:
                if src.exists():
                    src.unlink()
                    did["file"] = True
                else:
                    did["gone"] = True
            except BaseException:
                if held is not None:
                    os.replace(held, lbl)
                raise
            if held is not None:
                try:
                    held.unlink()
                except OSError as exc:                  # 그림은 지웠다 — 행도 지워야 하니 알리기만 한다
                    report.errors.append(f"{held.name}: 라벨 사본을 지우지 못했습니다({exc}) — 손으로 지우세요")

        try:
            want = None if only is None else only[int(row["id"])]
            done = store.purge_row(int(row["id"]), row["path"], unlink, rev=want)
        except OSError as exc:
            report.errors.append(f"{src.name}: {exc}")
            continue  # 파일이 남았으면 DB 항목도 남겨 재시도 가능하게
        if not done:
            # 그새 되살렸거나 옮겨졌다 — 건드리지 않는다. 버전만 다르면(꺼냈다 다시 버렸다) 확인한 장이 아니다
            again = store.get_image(int(row["id"]))
            if want is not None and again is not None and again["status"] == "trashed":
                report.newer += 1
            else:
                report.kept += 1
            continue
        report.files_deleted += bool(did.get("file"))
        report.already_gone += bool(did.get("gone"))
        report.rows_deleted += 1
        report.boxes += int(row["n_boxes"])

    store.gc_history()
    return report


@dataclass
class PruneReport:
    checked: int = 0
    missing: int = 0
    deleted: int = 0
    boxes: int = 0
    by_status: dict = field(default_factory=dict)
    samples: list[str] = field(default_factory=list)
    aborted: str | None = None
    # 파일이 든 폴더째 안 보여(드라이브·폴더가 빠졌거나 이름이 바뀌었다) '지운 파일' 인지 알 수 없어 남긴 행 — {폴더: 장수}.
    held: dict[str, int] = field(default_factory=dict)
    back: int = 0                       # 지우려는 사이 파일이 돌아왔거나 행의 경로가 바뀌어 남긴 것
    backup: Path | None = None          # 지우기 전에 뜬 DB 사본

    @property
    def n_held(self) -> int:
        return sum(self.held.values())

    def held_text(self) -> str:
        """폴더째 안 보여 남긴 행의 안내 — 없으면 ''."""
        if not self.held:
            return ""
        shown = ", ".join(f"{d} {n}장" for d, n in sorted(self.held.items(), key=lambda kv: -kv[1])[:3])
        more = f" 외 폴더 {len(self.held) - 3}곳" if len(self.held) > 3 else ""
        return (f"폴더째 보이지 않아 지우지 않은 항목 {self.n_held}개 ({shown}{more}) — 드라이브를 연결하거나 폴더를 제자리에 두세요. "
                "정말 지운 폴더면 labeler.py prune --force 로 지웁니다")

    def summary(self) -> str:
        held = [self.held_text()] if self.held else []
        if self.aborted:
            return "\n".join([f"정리를 중단했습니다: {self.aborted}", *held])
        if not self.missing:
            return "\n".join([f"원본이 사라진 항목 없음 ({self.checked}장 확인)", *held])
        detail = ", ".join(f"{k} {v}" for k, v in sorted(self.by_status.items()))
        if self.backup is None:
            head = f"원본 파일이 없는 DB 항목 {self.missing}개를 지울 대상입니다 (박스 {self.boxes}개)"
        else:
            head = f"원본 파일이 없는 DB 항목 {self.deleted}개를 지웠습니다 (대상의 박스 {self.boxes}개)"
        lines = [head, f"  상태별: {detail}"]
        if self.samples:
            lines.append(f"  예: {self.samples[:3]}")
        if self.back:
            lines.append(f"  지우려는 사이 파일이 돌아왔거나 옮겨진 {self.back}개는 남겼습니다")
        if self.backup is not None:
            lines.append(f"  지우기 전 DB 사본: {self.backup}")
        return "\n".join(lines + held)


@dataclass
class CheckReport:
    """DB 가 기억하는 것과 디스크의 실제 파일이 맞는지 본 결과."""

    checked: int = 0
    missing: list[tuple[int, str]] = field(default_factory=list)
    unreadable: list[tuple[int, str, str]] = field(default_factory=list)
    resized: list[tuple[int, str, tuple[int, int], tuple[int, int]]] = field(
        default_factory=list
    )
    # 파일은 있지만 DB 경로가 디스크의 실제 경로(resolve)와 달라 스캔이 같은 사진으로 못 알아보는 것. (id, DB, 실제)
    noncanonical: list[tuple[int, str, str]] = field(default_factory=list)
    fixed: int = 0

    @property
    def ok(self) -> bool:
        return not (self.missing or self.unreadable or self.resized or self.noncanonical)

    def summary(self) -> str:
        lines = [
            f"이미지 {self.checked}건 확인",
            f"  파일 없음   : {len(self.missing)}",
            f"  열리지 않음 : {len(self.unreadable)}",
            f"  크기 불일치 : {len(self.resized)}"
            + (f" (그중 {self.fixed}건 DB 갱신)" if self.fixed else ""),
            f"  경로 표기   : {len(self.noncanonical)}",
        ]
        if self.missing:
            lines.append("\n[파일 없음]  labeler.py prune 으로 정리할 수 있습니다 — 저장소를 옮긴 직후라면 쓰지 말고"
                         " README '새 PC 에서 시작하기' 5단계로 경로부터 고치세요")
            lines += [f"  id={i}  {p}" for i, p in self.missing[:10]]
        if self.noncanonical:
            lines.append("\n[경로 표기]  DB 경로가 디스크의 실제 경로와 달라 다음 스캔이 같은 사진을 새로 등록합니다"
                         " — README '새 PC 에서 시작하기' 5단계로 고치세요")
            lines += [f"  id={i}  {p}\n        실제: {r}" for i, p, r in self.noncanonical[:10]]
        if self.unreadable:
            lines.append("\n[열리지 않음]  저장이 깨졌을 수 있습니다")
            lines += [f"  id={i}  {p}\n        {e}" for i, p, e in self.unreadable[:10]]
        if self.resized:
            lines.append("\n[크기 불일치]  DB -> 실제")
            for i, p, was, now in self.resized[:10]:
                same_ratio = abs(was[0] / max(was[1], 1) - now[0] / max(now[1], 1)) < 1e-3
                note = ("종횡비 같음 — 학습에는 영향 없음"
                        if same_ratio else "종횡비 다름 — 박스가 틀어집니다")
                lines.append(f"  id={i}  {was[0]}x{was[1]} -> {now[0]}x{now[1]}  {note}")
                lines.append(f"        {Path(p).name}")
            if not self.fixed:
                lines.append("  --fix-size 로 DB 를 실제 크기에 맞출 수 있습니다")
        for kind, items in (("파일 없음", self.missing),
                            ("열리지 않음", self.unreadable),
                            ("크기 불일치", self.resized),
                            ("경로 표기", self.noncanonical)):
            if len(items) > 10:
                lines.append(f"  ({kind} 외 {len(items) - 10}건 더 있음)")
        if self.ok:
            lines.append("\n이상 없음.")
        return "\n".join(lines)


def check_images(cfg: Config, store: Store, *, fix_size: bool = False) -> CheckReport:
    """DB 의 이미지 정보가 실제 파일과 맞는지 전수 확인한다.

    이미지를 밖에서 편집하고 나면(예: 개인정보 블러 처리) 세 가지가 어긋날 수 있다.

    - **경로**: 편집 툴이 확장자를 바꿔 저장하면(.png -> .jpg) DB 참조가 끊긴다.
    - **픽셀 크기**: 자르기 등으로 크기가 달라지면, 박스는 정규화 좌표라 값은
      그대로여도 검수 UI 가 그리는 위치가 어긋난다(app.js 가 DB 의 width/height 로
      화면 좌표를 계산한다). 종횡비까지 달라지면 박스 자체가 틀어진다.
    - **파일 손상**: 저장이 깨지면 학습 중에야 드러난다.
    - **경로 표기**: 파일은 열리는데 DB 경로가 디스크의 실제 경로와 다르게 적힌 것
      (연결 폴더·다른 드라이브 이름 등). 스캔은 `resolve()` 한 경로로 '이미 등록됐나' 를 보므로
      같은 사진을 새 행으로 다시 넣는다. 대소문자·`/` 차이는 스캔도 가리지 않아 여기서도 넘어간다.

    fix_size=True 면 크기 불일치를 DB 쪽에 맞춘다. 박스 값은 건드리지 않는다 —
    정규화 좌표라 종횡비가 유지되는 한 그대로 유효하다.
    """
    report = CheckReport()
    for row in store.list_images(status="all", limit=10**9):
        report.checked += 1
        path = Path(row["path"])
        if not path.exists():
            report.missing.append((row["id"], str(path)))
            continue
        real = str(path.resolve())
        if os.path.normcase(real) != os.path.normcase(str(path)):   # ingest._key 와 같은 기준
            report.noncanonical.append((row["id"], str(path), real))
        try:
            with plain_image_open()(path) as im:
                size = im.size
        except Exception as exc:
            report.unreadable.append((row["id"], str(path), f"{type(exc).__name__}: {exc}"))
            continue
        was = (int(row["width"]), int(row["height"]))
        if size != was:
            report.resized.append((row["id"], str(path), was, size))
            if fix_size:
                store.update_size(row["id"], size[0], size[1])
                report.fixed += 1
    return report


def prune_missing(
    cfg: Config,
    store: Store,
    *,
    dry_run: bool = False,
    max_ratio: float = 0.5,
    lost_folders: bool = False,
) -> PruneReport:
    """이미지 파일이 사라진 DB 항목을 지운다.

    사람이 탐색기에서 이미지를 지우면 DB에는 그대로 남아 목록과 개수가 어긋난다.

    안전장치 (아래 셋은 2026-12-18 외부 리뷰 P1-05 — 전에는 앞의 것뿐이라, 이미지의 일부만 든 드라이브·폴더가 잠깐 빠지면 그 장들이
    라벨·변경 이력째 지워졌다):
    - 전체의 max_ratio 를 넘게 사라졌으면 지우지 않고 멈춘다. 드라이브가 연결되지 않았거나 경로 설정이 틀린 상황에서 DB를 통째로
      날리는 것을 막는다.
    - **파일이 든 폴더째 안 보이는 행은 지우지 않고 알린다**(`held`) — 폴더는 있는데 파일만 없을 때만 '지운 파일' 로 본다. 폴더째 지운
      것이 맞으면 `lost_folders`(명령줄의 `prune --force`).
    - 지우기 전에 DB 사본을 뜬다(못 뜨면 지우지 않는다).
    - 지우는 트랜잭션 안에서 파일이 아직 없는지 다시 본다(`store.delete_missing`).
    """
    report = PruneReport()
    victims: list[tuple[int, str]] = []
    folders: dict[Path, bool] = {}          # 폴더가 보이는가 — 장마다 다시 묻지 않게

    for row in store.list_images(status="all", limit=10**9):
        report.checked += 1
        if not _is_gone(row["path"]):
            continue
        folder = Path(row["path"]).parent
        if folder not in folders:
            folders[folder] = folder.is_dir()
        if not folders[folder] and not lost_folders:
            report.held[str(folder)] = report.held.get(str(folder), 0) + 1
            continue
        report.missing += 1
        report.boxes += int(row["n_boxes"])
        st = row["status"]
        report.by_status[st] = report.by_status.get(st, 0) + 1
        if len(report.samples) < 5:
            report.samples.append(row["name"])
        victims.append((int(row["id"]), row["path"]))

    if not victims:
        return report

    if report.checked and report.missing / report.checked > max_ratio:
        report.aborted = (
            f"전체 {report.checked}장 중 {report.missing}장이 사라진 것으로 나옵니다"
            f" ({report.missing / report.checked:.0%}). 드라이브 연결이나 config.yaml 의"
            " 경로 설정을 먼저 확인하세요. 정말 지우려면 --force 를 쓰세요."
        )
        return report

    if not dry_run:
        try:
            report.backup = copy_db(store.db_path, free_backup_path(store.db_path, "prune"))
        except Exception as exc:
            report.aborted = f"지우기 전의 DB 사본을 뜨지 못해({exc}) 아무것도 지우지 않았습니다."
            return report
        # 그때 본 경로 그대로이고 파일이 아직 없는 행만(그새 옮겨진 행·파일이 돌아온 행은 남긴다)
        report.deleted = store.delete_missing(victims, gone=_is_gone)
        report.back = len(victims) - report.deleted
    return report


def _is_gone(path: str) -> bool:
    """그 자리에 파일이 **없는 것이 확실한가** — '없음' 이라는 답을 받은 때만 참이다. 권한·연결 오류로 확인하지 못한 것은 거짓
    (`Path.exists` 는 그런 오류도 '없음' 이라 한다 — 잠깐 끊긴 네트워크 드라이브의 행을 지울 수 있었다)."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def _free_name(img_dir: Path, lbl_dir: Path, src: Path) -> tuple[str, Path]:
    """이미지·라벨이 **둘 다 비어 있는** 이름을 고른다. (stem, 이미지 경로)

    라벨까지 보는 이유: `a.jpg` 와 `a.png` 는 이미지 이름은 달라도 라벨이 둘 다 `a.txt` 다.
    겹치면 `원래이름__<원래 경로 해시>` 를 붙이고, 그것도 차 있으면 `_2`, `_3` … 을 더 붙인다
    (같은 경로를 두 번 거쳐 온 파일은 해시가 같다 — 머리말 참고).
    """
    stem, suffix = src.stem, src.suffix
    free = lambda s: not (img_dir / f"{s}{suffix}").exists() and not (lbl_dir / f"{s}.txt").exists()
    if free(stem):
        return stem, img_dir / f"{stem}{suffix}"
    base = f"{stem}__{hashlib.sha1(str(src).encode('utf-8')).hexdigest()[:8]}"
    for n in itertools.count(1):
        s = base if n == 1 else f"{base}_{n}"
        if free(s):
            return s, img_dir / f"{s}{suffix}"
    raise AssertionError("unreachable")


def tidy_approved(
    cfg: Config,
    store: Store,
    *,
    statuses: tuple[str, ...] = ("approved",),
    progress: ProgressFn | None = None,
) -> TidyReport:
    """자동 라벨링 폴더 안의 승인된 이미지를 data/labeled 로 옮긴다.

    이미지 파일을 옮기고, 같은 이름의 라벨 .txt 를 써주고, DB 의 경로를 갱신한다.
    시드 폴더의 이미지는 건드리지 않는다.
    """
    dest_root = cfg.labeled
    img_dir = dest_root / "images"
    lbl_dir = dest_root / "labels"
    report = TidyReport(dest=dest_root)

    unlabeled_root = cfg.unlabeled.resolve()
    targets = []
    for status in statuses:
        for row in store.list_images(status=status, limit=10**9):
            path = Path(row["path"])
            try:
                path.relative_to(unlabeled_root)
            except ValueError:
                continue  # 자동 라벨링 폴더 밖(시드 등)은 그대로 둔다
            if not inside(path, [unlabeled_root]):
                report.outside.append(str(path))    # 글자로는 아래인데 `..`·링크를 풀면 밖 — 남의 파일을 옮기지 않는다
                continue
            # 그림 파일 자리가 아니면(그림 확장자가 아님·DB 폴더의 메타 자리·폴더) 옮기지 않는다 — 휴지통 비우기와 같은 검사
            # (Config.image_file_ok). 폴더를 가리키는 행을 옮기면 그 안의 다른 이미지가 통째로 딸려 가 '파일 없음' 이 되고, 바로
            # 뒤의 prune 이 그 행들을 라벨째 지웠다(2026-12-09 Gemini 묶음 15 P2-1). 사라진 파일은 아래에서 '원본이 사라짐' 으로 센다
            if not cfg.image_file_ok(path) or path.is_dir():
                report.outside.append(str(path))
                continue
            targets.append(row)

    if not targets:
        return report

    total = len(targets)

    for n, row in enumerate(targets, 1):
        src = Path(row["path"])
        if progress:
            progress(n, total, src.name)
        if not src.exists():
            report.skipped_missing.append(src.name)
            continue

        # 출처가 있는 이미지는 카메라 폴더를 유지한다(images/<카메라>/ ↔ labels/<카메라>/, YOLO 짝 규칙 그대로).
        # DB 를 잃어도 labeled/ 만으로 카메라를 되찾게 하려는 것이다 (docs/provenance.md, 2026-11-03).
        cam = row["camera"] if "camera" in row.keys() else None
        sub_img, sub_lbl = (img_dir / cam, lbl_dir / cam) if is_camera_key(cam) else (img_dir, lbl_dir)
        sub_img.mkdir(parents=True, exist_ok=True)
        sub_lbl.mkdir(parents=True, exist_ok=True)

        # 이미지·라벨 이름이 둘 다 비어 있는 곳으로만 옮긴다 (머리말 — 덮어쓰기 사고).
        stem, dst = _free_name(sub_img, sub_lbl, src)
        lbl = sub_lbl / f"{stem}.txt"

        # 목록은 시작할 때 읽었다 — 그새 승인을 풀었거나(검수 대기·휴지통) 경로가 바뀐 장은 옮기지 않는다. 확인·파일 옮기기·
        # 경로 고치기를 쓰기 잠금 하나 안에서 한다(store.move_row, 2026-11-27). 박스도 그 시점의 것을 라벨 파일에 쓴다.
        moved = False

        def move(src: Path = src, dst: Path = dst) -> None:
            nonlocal moved
            if dst.exists():      # _free_name 직후라 있을 수 없지만, 덮어쓰기만은 절대 안 된다
                raise FileExistsError(dst)
            shutil.move(str(src), str(dst))
            moved = True

        try:
            boxes = store.move_row(int(row["id"]), row["path"], dst, tuple(statuses), move)
        except Exception as exc:
            if not moved:
                report.errors.append(f"{src.name}: {exc}")
                continue
            # DB 를 못 바꾸면 파일을 제자리로 돌린다. 파일만 옮겨지면 그 행은 '파일 없음' 이 되고
            # 뒤이어 도는 prune 이 행을 라벨째 지운다 (09-27 에 실제로 그렇게 두 장을 잃었다). **되돌리기가 먼저다** — 박스를 읽는
            # 것도 DB 라 같은 까닭(잠김·디스크)으로 실패할 수 있고, 전에는 그것을 먼저 해 그 예외가 되돌리기를 건너뛰고 나갔다
            # (2026-12-09 Gemini 묶음 15 P2-1)
            try:
                shutil.move(str(dst), str(src))
            except Exception as exc2:
                # 되돌리지도 못했다 — 파일은 dst, DB 는 옛 경로다. 라벨을 파일 옆에 남기고 여기서
                # 멈춘다(예외가 나가면 웹 UI 작업의 뒤이은 prune 도 돌지 않는다). 그 라벨을 못 남겨도 아래의 알림(DB 경로를 고칠 것)이
                # 묻히면 안 된다
                with contextlib.suppress(Exception):
                    write_yolo_txt(lbl, store.get_boxes(int(row["id"])))
                raise RuntimeError(
                    f"{src.name}: DB 경로 갱신({exc})과 되돌리기({exc2})가 모두 실패했습니다. 파일은 "
                    f"{dst} 에 있습니다 — prune 을 돌리기 전에 DB 경로(id {row['id']})를 고칠 것."
                ) from exc2
            report.errors.append(f"{src.name}: DB 경로를 못 바꿔 되돌렸습니다 ({exc})")
            continue
        if boxes is None:
            report.changed.append(src.name)
            continue
        report.moved += 1
        report.boxes += len(boxes)
        if stem != src.stem:
            report.renamed += 1
        try:
            write_yolo_txt(lbl, boxes)
        except OSError as exc:
            # 라벨 .txt 는 DB 의 사본이라 못 써도 라벨은 남는다. 정리 전체를 멈추지는 않는다.
            report.errors.append(f"{src.name}: 라벨 파일을 못 썼습니다 ({exc})")

    return report
