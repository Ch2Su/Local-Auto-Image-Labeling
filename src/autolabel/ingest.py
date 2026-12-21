"""시드 데이터와 미라벨 이미지를 DB에 등록한다.

시드 라벨은 사람이 만든 정답으로 보고 곧바로 approved 상태로 넣는다.
따라서 첫 학습은 시드만으로 시작하고, 검수가 쌓일수록 학습 데이터가 늘어난다.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .classmap import norm as norm_class
from .coco_io import _image_dirs
from .config import Config, write_classes_txt
from .provenance import Camera, camera_key, capture_time, load_cameras
from .store import SAME_NAME_FIX, ClassesChanged, ClassNameClash, ClassNumbering, Store, UnknownClass
from .yolo_io import (checked_image_size, display_size, exif_orientation, iter_images, label_candidates, label_path_for, raw_to_display,
                      read_yolo_txt)


@dataclass
class IngestReport:
    seed_images: int = 0
    seed_boxes: int = 0
    seed_without_label: int = 0
    unlabeled_images: int = 0
    seed_already: int = 0       # 이미 등록되어 건너뛴 시드
    unlabeled_already: int = 0  # 이미 등록되어 건너뛴 미라벨
    unlabeled_status: dict = None  # type: ignore[assignment]  # 폴더 내 이미지의 실제 상태별 수
    coco: object | None = None    # COCO 로 읽은 경우의 상세 리포트
    unreadable: list[str] = None  # type: ignore[assignment]
    bad_labels: list[str] = None  # type: ignore[assignment]  # 라벨 파일이 잘못돼 넣지 않은 YOLO 시드 — '파일: 까닭'(2026-12-18)
    # 내용이 이미 있는 이미지와 같아 등록하지 않은 것 (dupcheck.py). {path, same_as, same_boxes}
    duplicates: list[dict] = None  # type: ignore[assignment]
    # 출처 (provenance.py): 새로 넣은 이미지의 카메라별 수, 그중 촬영 시각을 못 찾은 수,
    # 카메라 폴더 없이 unlabeled/ 바로 아래 있던 새 이미지 수
    by_camera: dict = None  # type: ignore[assignment]
    no_time: dict = None  # type: ignore[assignment]
    no_camera: int = 0
    # 작업 배치 (workbatch.py, 2026-11-23): 이번에 새로 넣은 미라벨 이미지를 묶은 배치 — workbatch.Intake.finish 의 꼴
    # {'main': {id, n} | None, 'other': {id, n} | None}. 배치 없이 돌린 스캔(work 를 안 준 ingest)은 None.
    work: dict | None = None

    def __post_init__(self) -> None:
        if self.unreadable is None:
            self.unreadable = []
        if self.bad_labels is None:
            self.bad_labels = []
        if self.unlabeled_status is None:
            self.unlabeled_status = {}
        if self.duplicates is None:
            self.duplicates = []
        if self.by_camera is None:
            self.by_camera = {}
        if self.no_time is None:
            self.no_time = {}

    def summary(self) -> str:
        new_seed = self.seed_images - self.seed_already
        new_unlab = self.unlabeled_images - self.unlabeled_already

        # 폴더에 있는 파일 수가 아니라 '지금 어떤 상태인지'로 보여준다.
        # 승인된 이미지는 원본이 이 폴더에 남아 있어도 미라벨이 아니다.
        labels = {
            "unlabeled": "미라벨",
            "pending": "검수 대기",
            "reviewed": "검수 끝",
            "approved": "승인",
            "skipped": "건너뜀",
        }
        detail = ", ".join(
            f"{labels[k]} {self.unlabeled_status[k]}"
            for k in ("unlabeled", "pending", "reviewed", "approved", "skipped")
            if self.unlabeled_status.get(k)
        )
        lines = [
            f"시드 이미지        : {self.seed_images}장"
            f"  (신규 {new_seed}장 / 박스 {self.seed_boxes}개, 기존 {self.seed_already}장)",
            f"자동 라벨링 폴더   : {self.unlabeled_images}장"
            f"  (신규 {new_unlab}장" + (f", {detail}" if detail else "") + ")",
        ]
        if self.coco is not None:
            lines.insert(0, self.coco.summary())
        if self.seed_without_label:
            lines.append(
                f"  주의: 객체가 하나도 없는 시드 이미지 {self.seed_without_label}장 "
                "-> 배경 샘플로 학습에 포함됩니다."
            )
        for cam, n in sorted(self.by_camera.items()):
            miss = self.no_time.get(cam, 0)
            lines.append(f"  카메라 {cam}: 신규 {n}장" + (f" (촬영 시각 모름 {miss}장)" if miss else ""))
        if self.no_camera:
            lines.append(
                f"  주의: 카메라 폴더 없이 들어온 새 이미지 {self.no_camera}장 -> 출처 없음(source='unlabeled')."
                " 출처를 남기려면 unlabeled/<카메라키>/ 아래에 둘 것 (docs/provenance.md)")
        if self.work:
            main, other = self.work.get("main"), self.work.get("other")
            if main:
                lines.append(f"  작업 배치 {main['id']}: 새 이미지 {main['n']}장 — 검수 UI '작업 배치' 에서 엽니다")
            if other:
                lines.append(f"  작업 배치 {other['id']} (폴더 스캔): 폴더에 있던 다른 새 이미지 {other['n']}장")
        if self.unreadable:
            lines.append(f"  읽지 못한 파일 {len(self.unreadable)}개: {self.unreadable[:5]}")
        if self.bad_labels:
            lines.append(f"  [경고] 라벨 파일이 잘못돼 넣지 않은 시드 {len(self.bad_labels)}장 — 고친 뒤 다시 스캔하면 들어갑니다:")
            lines += [f"      {b}" for b in self.bad_labels[:10]]
            if len(self.bad_labels) > 10:
                lines.append(f"      … 외 {len(self.bad_labels) - 10}장")
        if self.duplicates:
            diff = sum(1 for d in self.duplicates if d["same_boxes"] is False)
            lines.append(
                f"  [중복] 이미 있는 이미지와 내용이 같아 등록하지 않은 파일 {len(self.duplicates)}장"
                + (f" — 그중 박스가 다른 것 {diff}장 (로보플로에서 라벨을 고친 것일 수 있음)"
                   if diff else "")
                + ". 목록: labeler.py dupcheck --folder <폴더>")
            for d in self.duplicates[:5]:
                s = d["same_as"]
                where = f"id {s['id']} ({s['status']}, {s['split'] or '미배정'})" if s["id"] else "이번 스캔의 다른 파일"
                tag = {True: "박스 같음", False: "박스 다름", None: ""}[d["same_boxes"]]
                lines.append(f"      {d['path']}\n        = {where} {s['path']} {tag}")
        return "\n".join(lines)


class _DupGuard:
    """새로 등록하려는 파일이 이미 있는 이미지와 **내용(바이트)이 같으면** 막는다.

    경로만 보던 예전에는 로보플로 재내보내기(새 `.rf.` 이름)가 전부 새 이미지로 들어가, 학습
    데이터가 겹치고 같은 사진이 train·test 에 동시에 들어갈 수 있었다. 막은 것은 리포트에
    남긴다 — 박스가 다른 중복을 건너뛸지 갱신할지는 사람이 정한다(dupcheck.py 머리말).
    config 의 `data.allow_duplicates: true` 로 끈다. 색인은 새 파일이 처음 나올 때 만든다.
    """

    def __init__(self, cfg: Config, store: Store, report: IngestReport):
        self.on = not bool(cfg.get("data.allow_duplicates", False))
        self.store, self.report = store, report
        self._idx = None

    def blocked(self, path: str, boxes=None) -> bool:
        if not self.on:
            return False
        from .dupcheck import DupIndex, boxes_equal

        if self._idx is None:
            self._idx = DupIndex([{k: r[k] for k in ("id", "path", "status", "split", "n_boxes")}
                                  for r in self.store.list_images(status="all", limit=10**9)])
        hit = self._idx.find(path)
        if hit is None:
            self._idx.add(path, {"id": None, "path": path, "status": "(이번 스캔)",
                                 "split": None, "n_boxes": len(boxes or [])})
            return False
        same = None
        if boxes is not None and hit["id"] is not None:
            same = boxes_equal(boxes, self.store.get_boxes(hit["id"]))
        self.report.duplicates.append({"path": path, "same_as": hit, "same_boxes": same})
        return True


def listed_names(listed: object) -> list[str] | None:
    """설정의 classes 값(YAML 로 읽은 그대로)을 클래스 이름 목록으로 — 없으면 [], **이름 목록이 아니면 None**: 목록이 아니거나(손으로
    고친 숫자·참·실수·글자·사전) 글자가 아니거나 빈 항목이 있거나(YAML 은 빈 `-` 줄을 None, `- no`·`- yes` 를 참·거짓, `- 5` 를 수,
    `- name: car` 를 사전으로 읽는다) 같은 이름이 두 번 있다(대소문자·앞뒤 빈칸만 다른 것도 — 판정과 글은 `class_list_problem`).
    항목을 str() 로 바꿔 쓰면 'None'·'False' 같은 이름이 되어 폴더 스캔·시드 넣기가 DB 의 같은 번호 이름을 그것으로 덮었다(전에는 맨 위가 목록인지만 봤다). 같은 이름이 두 번인 목록은 DB 에 쓰다 UNIQUE 로 실패해 영상 캡처·이미지
    넣기·폴더 스캔이 미라벨 이미지까지 한 장도 못 넣었고, 'car'·'Car' 처럼 대소문자·빈칸만 다르면 DB 에 붙어 그 뒤 시드와 자동 라벨링의
    car 박스가 새 번호로 갈렸다(이름은 그렇게 견주어 잇는다: `classmap.norm`). 켤 때 읽은
    설정(`config_classes`)과 화면의 지우기 잠금이 다시 읽는 디스크의 설정(`server.class_locked`)이 같은 규칙으로 읽는다."""
    if class_list_problem(listed):
        return None
    return list(listed or [])


CLASS_ITEM_HINT = "빈 '-' 줄은 지우고, 숫자·yes·no·on·off 같은 이름은 따옴표로 감싸세요(예: - \"no\")"


def _same_names(listed: list, *, at: bool = True) -> str | None:
    """같은 클래스로 읽히는 이름이 두 번 이상이면 그 글('같은 이름이 두 번 이상 있습니다(3번째 'car' = 5번째 'Car') — 대소문자·앞뒤 빈칸만
    다른 것도 같은 클래스로 읽힙니다'), 없으면 None. 이름은 `classmap.norm` 으로 견준다 — 모델 예측(`build_class_map`)과 시드 COCO
    카테고리(`_ingest_coco` 의 번호 잇기)를 그렇게 견주어 이으니, 그렇게만 다른 두 이름이 DB 에 함께 들면 그 이름의 박스가 뒤의 번호로
    갔다. DB 를 모르는 쪽에서 이름 목록을 거르는 규칙이다 — 설정의 classes(`class_list_problem`)와 시드 COCO 카테고리(`_ingest_coco`)가
    함께 쓴다. DB 에 쓰는 마지막 관문 `store._name_clash` 도 이름을 같은 식으로 견주되 그 쓰기가 새로 만드는 겹침만 막고, classes.txt
    (`discover_classes`)는 그 관문만 거친다(앱이 DB 를 옮겨 적는 파일이라 DB 에 이미 있는 겹침을 담는다). 전에는 classes.txt 와 COCO 카테고리 목록이 마지막 관문만 거쳤고 그 관문이 글자 그대로 견줘, 대소문자·앞뒤 빈칸만
    다른 이름은 그대로 들어갔다. at 이 거짓이면 자리 없이 이름만 적는다(COCO 카테고리 — 거른 뒤의 자리라 json 에서 찾기 어렵다)."""
    groups: dict[str, list[int]] = {}
    for i, c in enumerate(listed):
        groups.setdefault(norm_class(c), []).append(i)
    twice = [ix for ix in groups.values() if len(ix) > 1]
    if not twice:
        return None

    def one(i: int) -> str:
        return f"{i + 1}번째 {listed[i]!r}" if at else repr(listed[i])

    shown = ", ".join(" = ".join(one(i) for i in ix) for ix in twice[:3])
    if len(twice) > 3:
        shown += f" 외 {len(twice) - 3}개"
    return f"같은 이름이 두 번 이상 있습니다({shown}) — 대소문자·앞뒤 빈칸만 다른 것도 같은 클래스로 읽힙니다"


def class_list_problem(listed: object) -> str | None:
    """설정의 classes 값(YAML 로 읽은 그대로)이 클래스 이름 목록이 아니면 그 까닭과 고칠 것('classes 의 2번째 항목이 비어 있습니다 — …'
    꼴 — 부르는 쪽이 앞에 '설정 파일(…)의 ' 를 붙인다), 이름 목록이면(없음 포함) None — `listed_names` 가 None 을 내는 판정 그대로다.
    켤 때·스캔·시작 모델 바꾸기의 글(`classes_problem`)과 디스크의 설정을 다시 읽는 화면의 지우기 잠금(`server.class_locked`)이 이
    글을 함께 쓴다(전에는 지우기 잠금이 글을 따로 지어, 빈칸뿐인 항목을 '클래스 이름이
    아니라(str)' 라고 하고 같은 항목에 켤 때의 경고는 '비어 있습니다' 라고 했다). 같은 이름 글의 고칠 것은 `store.SAME_NAME_FIX`
    (`store._name_clash` 의 같은 이름 글과 한 글)."""
    if listed is None:
        return None
    if not isinstance(listed, list):
        return f"classes 가 목록이 아닙니다({type(listed).__name__}: {repr(listed)[:40]}) — 설정 파일의 classes 를 '- 이름' 줄로 고치세요"
    for i, c in enumerate(listed):
        if not (isinstance(c, str) and c.strip()):
            what = "비어 있습니다" if isinstance(c, str) else f"클래스 이름(글자)이 아닙니다({type(c).__name__}: {repr(c)[:40]})"
            return f"classes 의 {i + 1}번째 항목이 {what} — {CLASS_ITEM_HINT}"
    twice = _same_names(listed)
    if twice is None:
        return None
    return f"classes 에 {twice}. {SAME_NAME_FIX}"


def config_classes(cfg: Config) -> list[str] | None:
    """설정의 classes 를 이름 목록으로 — 없으면 [], **이름 목록이 아니면 None**(`listed_names`). None 이면 부르는 쪽은 설정의 목록으로
    아무것도 하지 않고 `classes_problem` 으로 그 까닭을 말한다. 설정의 classes 를 읽는 곳(패키지와 tools/)은 모두 이것으로 읽는다 —
    디스크의 설정을 다시 읽는 화면의 지우기 잠금(`server.class_locked`)은 같은 `listed_names` 로(목록이 아니면 전부 잠근다).
    `projects._read_back` 만 따로다(쓰려는 글을 YAML 로 다시 읽어 견주는 것 — 설정을 읽는 것이 아니다). 전에는 곳마다 `cfg.get("classes") or []` 를 그대로 돌려, 숫자·참·실수면 서버를 켤 때의 맞추기가 TypeError 로 서버를(탭
    서버면 모든 프로젝트를) 못 켜게 했고, 글자면 한 글자씩 클래스 이름으로 읽었다 — 폴더 스캔이 DB 의 앞 번호 이름을 'a'·'b'·'c' 로 덮을
    수 있었다. tools/ 네 곳은 3988424 독립 검증 seed-6 에서 옮겼다(전에는 그대로라 숫자면 TypeError, 'abc' 면 import_proposals 가 번호
    확인을 건너뛰었다)."""
    return listed_names(cfg.get("classes"))


def classes_problem(cfg: Config, raw: dict | None = None) -> str:
    """설정의 classes 가 이름 목록이 아닐 때(`config_classes` 가 None) 알리는 글 — 목록이 아닌지, 몇 번째 항목이 틀렸는지, 어느 이름이
    두 번인지와 고칠 것(`class_list_problem`). raw 는 볼 설정 — 기본은 cfg 가 읽은 것, 디스크의 설정을 다시 읽는 화면의 지우기
    잠금(`server.class_locked`)은 그것을 준다(같은 글로 말한다)."""
    listed = cfg.get("classes") if raw is None else raw.get("classes")
    return f"설정 파일({cfg.path.name})의 {class_list_problem(listed)}"


def _txt_classes(cfg: Config) -> list[str]:
    """classes.txt 의 이름 목록(없으면 [])."""
    if not cfg.classes_txt.exists():
        return []
    return [ln.strip() for ln in cfg.classes_txt.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def _seed_class_expect(cfg: Config, store: Store) -> tuple[dict[int, str], set[int]] | None:
    """YOLO 시드(.txt)의 클래스 번호로 쓸 수 있는 것과 넣는 트랜잭션이 견줄 이름 — ({번호: 이름}, 아직 목록에 없어도 되는 번호).
    번호는 DB 의 번호와 이 스캔 뒤 `discover_classes` 가 쓸 목록(설정의 classes, 없으면 classes.txt)의 번호다. DB 에 있는 번호는 스캔을
    시작할 때의 DB 이름, 없는 번호는 그 목록의 이름이다(`ingest_batch(check_classes=, allow_missing=)` — 2026-12-18 2차 리뷰 P1-03).
    어디에도 목록이 없으면 None(첫 스캔 — 시드의 가장 큰 번호로 목록을 짓는다, 견줄 이름이 없다)."""
    names = dict(store.class_names_by_idx())
    later: set[int] = set()
    listed = config_classes(cfg)
    if listed is not None:
        for i, name in enumerate(listed or _txt_classes(cfg)):
            if i not in names:
                names[i] = name
                later.add(i)
    return (names, later) if names else None


def discover_classes(cfg: Config, store: Store) -> list[str]:
    """클래스 목록 확정. 우선순위: config.yaml > classes.txt(DB 옆) > 시드 라벨에서 추론.

    **config 목록보다 뒤에 있는 클래스는 건드리지 않는다** — 검수 UI 의 '클래스 추가'로
    붙인 것이 그 자리에 있기 때문이다 (`store.set_classes` 의 drop_extra 참고).
    DB 의 클래스 번호(idx)에 빈 자리가 있으면 목록을 쓰지 않고 알린다(`_write_listed`).
    설정의 classes 가 이름 목록이 아니면 아무것도 쓰지 않고 알린다 — classes.txt 로 넘어가지도 않는다(설정에 적은 것이 따로 있다).
    classes.txt 의 목록은 DB 에 쓰는 마지막 관문(`store._name_clash` — 이름을 대소문자·앞뒤 빈칸을 가리지 않고 견준다)이 거른다: 이
    쓰기가 새로 만드는 같은 이름이면(끝에 'Car' 를 더했는데 DB 의 2번이 'car') 쓰지 않고 그 파일과 두 이름을 알린다(스캔은 계속한다). 전에는 그대로 써 DB 에 'car'(2)·'Car'(10) 가 함께 들어 자동 라벨링의 car 예측이 새 'Car' 로
    저장됐다. 설정의 목록처럼 DB 를 모르는 검사(`class_list_problem`)로 먼저 거르지는 않는다 — classes.txt 는 앱이 DB 를 옮겨 적는 파일이라 DB 에
    이미 있는 겹침(예전 판·앱 밖이 남긴 'car'·'Car')을 그대로 담으니, 그 검사로 거르면 그런 DB 에서는 스캔마다 따를 수 없는 경고가
    뜨고 끝에 더한 클래스도 붙지 않는다(같은 재검증 cc-2 의 리뷰 R2 — 마지막 관문은 그대로 두는 겹침을 막지 않는다).
    """
    from_cfg = config_classes(cfg)
    if from_cfg is None:
        print(f"[경고] 클래스 목록을 쓰지 않았습니다 — {classes_problem(cfg)}", flush=True)
        return store.get_classes()
    if from_cfg:
        _write_listed(store, from_cfg, f"설정 파일({cfg.path.name})의 classes")
        return store.get_classes()

    names = _txt_classes(cfg)
    if names:
        _write_listed(store, names, str(cfg.classes_txt))
        return store.get_classes()

    existing = store.get_classes()
    if existing:
        return existing

    # 이름을 알 수 없으면 이미 등록된 박스의 최대 클래스 ID로 개수만 추론하고
    # 임시 이름을 붙인다. (ingest 뒤에 호출해야 의미가 있다.)
    max_id = store.max_class_id()
    names = [f"class_{i}" for i in range(max_id + 1)]
    if names:
        store.set_classes(names)
        cfg.classes_txt.parent.mkdir(parents=True, exist_ok=True)
        cfg.classes_txt.write_text("\n".join(names) + "\n", encoding="utf-8")
    return names


def _write_listed(store: Store, names: list[str], source: str) -> None:
    """폴더 스캔의 클래스 목록 쓰기 — DB 의 번호(idx)에 빈 자리가 있어 줄을 바꿔야 하면 쓰지 않고 그 까닭을 찍는다(스캔은 계속한다).
    전에는 설정의 목록을 앞에서부터 써 빈 자리를 메워, 그 뒤 클래스의 번호가 옮겨 가고 그 번호의 박스가 다른 클래스가 됐다 — 서버를
    켤 때 '맞출 때까지 클래스를 더하거나 지우지 않습니다' 라고 알린 바로 그 일이다(막는 것은
    `set_classes` 의 같은 트랜잭션). 쓸 목록의 이름이 그대로 둘 DB 의 뒤쪽 클래스와 겹쳐도(설정에서 가운데 클래스를 지웠다 —
    `ClassNameClash`) 같다(전에는 sqlite3.IntegrityError 로 스캔이 멈췄다). source 는 목록을 읽은
    곳(설정 파일의 classes, 또는 classes.txt 의 경로) — 경고가 고칠 파일을 가리킨다(전에는 classes.txt
    에서 온 목록도 '설정의 classes 를 DB 에 맞추지 않음' 이라고 해, 비어 있는 설정의 classes 를 찾게 했다)."""
    try:
        store.set_classes(names)
    except (ClassNumbering, ClassNameClash) as exc:
        print(f"[경고] 클래스 목록을 쓰지 않았습니다({source} 를 DB 에 맞추지 않음) — {exc.problem}", flush=True)


def append_config_classes(cfg: Config, store: Store) -> list[str]:
    """설정의 classes 가 DB 의 클래스 목록을 앞부분으로 품고 더 길면 그 뒤를 DB 에 붙이고 붙인 이름을 돌려준다 — 서버를 켤 때
    (`server.create_app`). 시작 모델 바꾸기(`projects.change_model`)가 설정 파일을 쓴 뒤 DB 에 쓰기 전에 끊겼거나(DB 쓰기·설정
    되돌리기가 둘 다 실패) 설정에 손으로 클래스를 더한 때다 — 그대로 두면 자동 라벨링이 DB 의 목록으로 잇느라 그 클래스의 예측을
    말없이 버린다(2026-12-04 세 번째 리뷰 검증). discover_classes 와 달리 **덮지 않는다**: DB 가 비었으면(첫 스캔 전 — 첫 스캔이
    넣는다)·앞부분이 다르면(어느 번호가 맞는지 모른다 — 시작 모델 바꾸기의 `current_classes` 가 알린다) 그대로 두고, 붙이는 쓰기도 한
    트랜잭션 안에서 바꿀 번호에 다른 이름이 들었으면(그새 다른 프로세스가 더했다) 멈춘다(`set_classes(refuse_rename=True)`). 그새 더한
    클래스가 붙일 이름과 같아도(`ClassNameClash`) 같다 — 앞부분이 갈린 것은 부르는 쪽
    (`heal_config_classes`)이 알린다."""
    db = [str(c) for c in store.get_classes()]
    conf = config_classes(cfg) or []            # 이름 목록이 아니면 붙이지 않는다(heal_config_classes 가 알린다)
    if not db or len(conf) <= len(db) or conf[:len(db)] != db:
        return []
    try:
        store.set_classes(conf, refuse_rename=True)
    except (ClassesChanged, ClassNameClash):
        return []
    return conf[len(db):]


def class_front_problem(conf: list[str], db: list[str]) -> str | None:
    """설정의 classes 와 DB 의 클래스 목록이 앞부분(짧은 쪽 길이)에서 다르면 그것을 알리는 글 — 서버를 켤 때의 경고
    (`heal_config_classes`)와 시작 모델 바꾸기의 거절(`projects.current_classes`)이 함께 쓴다. 이름은 글자 그대로 견준다 —
    `append_config_classes` 가 그렇게 견주고 붙이지 않으니 여기도 같아야 한다(2026-12-04 8c34aa0 검증 B1: 전에는 앞뒤 빈칸을 빼고
    견줘, 앞뒤 빈칸만 다른 이름(IME 로 친 전각 빈칸 U+3000 등)이면 붙이지도 알리지도 않았고 시작 모델 바꾸기는 늘 '그사이
    바뀌었습니다' 였다). 빈칸만 다르면 보이게 repr 로 적는다.
    **폴더 스캔을 무턱대고 권하지 않는다** — 스캔(`discover_classes`)은 DB 의 그 번호 이름을 설정의 이름으로 덮어 그 번호의 박스가
    다른 클래스가 된다(2026-12-04 B1 검증: 전에는 '폴더 스캔으로 맞춘 뒤' 만 권해, 다른 프로그램이 더한 클래스의 박스가 설정의
    이름으로 바뀌었다). 어느 쪽이 맞는지는 사람이 본다.
    db 의 None 은 그 번호의 줄이 없다는 뜻이다(번호에 빈 자리가 있는 DB — `heal_config_classes`) — 견주지 않는다."""
    diff = [(str(c), str(d)) for c, d in zip(conf, db) if d is not None and str(c) != str(d)]
    if not diff:
        return None

    def pair(c: str, d: str) -> str:
        if c.strip() == d.strip():
            return f"설정 {c!r} ↔ DB {d!r}(앞뒤 빈칸만 다름)"
        return f"설정 '{c}' ↔ DB '{d}'"

    shown = ", ".join(pair(c, d) for c, d in diff[:3]) + (f" 외 {len(diff) - 3}곳" if len(diff) > 3 else "")
    return (f"설정의 classes 와 DB 의 클래스 목록이 앞에서부터 다릅니다({shown}) — 박스는 DB 의 번호를 가리킵니다. 어느 쪽이 "
            "맞는지 보고 맞추세요: DB 가 맞으면 설정 파일의 classes 를 DB 와 같게 고친 뒤 서버를 다시 켜고, 설정이 맞을 때만 "
            "'데이터 → 폴더 스캔'(DB 의 그 번호 이름을 설정의 이름으로 바꿉니다 — 그 번호의 박스도 그 이름이 됩니다)")


def heal_config_classes(cfg: Config, store: Store) -> list[str]:
    """서버를 켤 때(`server.create_app`)·`labeler.py label` 앞에서 — 설정에만 있는 뒤쪽 클래스를 DB 에 붙이고(`append_config_classes`,
    붙였으면 classes.txt 도) 찍을 줄을 돌려준다(경고는 '[경고] ' 로 시작). 앞부분이 달라 붙이지 않았으면 그것도 알린다 — 전에는 말없이
    넘어가 앱이 권하는 폴더 스캔이 DB 의 이름을 덮었다(2026-12-04 B1 검증). CLI 자동 라벨링도 DB 의 목록으로 예측을 잇느라 설정에만
    있는 클래스의 예측을 말없이 버렸다(같은 검증 — 전에는 서버만 붙였다). 실패해도 예외를 내지 않는다(서버는 켜고 라벨링은 돈다).
    '붙이지 못했습니다' 는 붙이기가 실패한 때만 — 붙인 뒤의 classes.txt 쓰기·다시 읽기가 실패하면 붙였다는 줄에 그 경고를 더한다
    (8c34aa0 검증 B2: 전에는 한 try 로 묶여, 붙여 놓고 '붙이지 못했습니다 — 그 클래스의 예측은 저장되지 않습니다' 만 찍었다). 설정의
    classes 에 같은 이름이 두 번 있으면 다시 해도 안 되니 그것을 말한다(같은 검증 — 전에는 켤 때마다 UNIQUE 실패를 '다음에 다시'.
    대소문자·앞뒤 빈칸만 다른 것도 — 그것은 이름 목록이 아닌 classes 로 본다(`listed_names`), 2026-12-05 5935117 독립 검증 seed-4: 전에는
    글자 그대로 견줘 'Car' 를 DB 뒤에 붙였다).
    DB 의 클래스 번호(idx)에 빈 자리가 있으면 붙이지 않고 그것을 말한다(전에는 붙이기가 '그새 다른 이름'
    으로 멈추고 아무 말이 없었다. 빈 자리면 화면·지우기·시작 모델 바꾸기가 다 어긋난다 — `store.class_numbering_problem`). 그때도
    설정과 DB 가 같은 번호에 다른 이름을 적었으면 그것을 함께 알린다(번호로 견준다 — 전에는 빈 자리
    줄만 찍고 돌아가, 빈 자리를 고친 뒤의 폴더 스캔이 그 번호의 박스를 설정의 이름으로 바꾼다는 경고가 빠졌다). 설정의 classes 가
    목록이 아니면(항목이 이름이 아니어도) 맞추지 않고 그것을 말한다(DB 의 빈 자리는 그대로 알린다 — 전에는 이 함수의 첫 줄이 TypeError 를 내 서버를 켜지 못했다)."""
    conf = config_classes(cfg)
    if conf is None:
        return ([f"[경고] {classes_problem(cfg)} — 고칠 때까지 설정과 DB 의 클래스를 맞추지 않습니다"]
                + _heal_lines(cfg, store, []))
    return _heal_lines(cfg, store, conf)


def _heal_lines(cfg: Config, store: Store, conf: list[str]) -> list[str]:
    """`heal_config_classes` 의 몸통 — conf 는 설정의 classes(이름 목록이 아니면 [] — 그때 `append_config_classes` 도 붙이지 않는다).
    같은 이름이 두 번인 classes 도 이름 목록이 아니다(`listed_names` — 글자 그대로 견주던 여기의 따로 된 검사는 그리로 합쳤다)."""
    try:
        numbering = store.class_numbering_problem()
    except Exception as exc:
        return [f"[경고] DB 의 클래스 목록을 읽지 못해 설정과 맞추지 못했습니다({exc})"]
    if numbering:
        lines = [f"[경고] {numbering}"]
        try:
            held = store.class_names_by_idx()
            problem = class_front_problem(conf, [held.get(i) for i in range(len(conf))])
        except Exception as exc:
            return lines + [f"[경고] DB 의 클래스 목록을 읽지 못해 설정과 견주지 못했습니다({exc})"]
        return lines + ([f"[경고] {problem}"] if problem else [])
    try:
        appended = append_config_classes(cfg, store)
    except Exception as exc:
        return [f"[경고] 설정의 클래스를 DB 에 붙이지 못했습니다({exc}) — 그 클래스의 예측은 저장되지 않습니다. 다음에 서버를 켤 때 "
                "다시 해 봅니다"]
    if appended:
        lines = [f"설정에만 있던 클래스 {len(appended)}개를 DB 뒤에 붙였습니다: {', '.join(appended)}"]
        try:
            why = write_classes_txt(cfg, store.get_classes())
        except Exception as exc:
            why = f"classes.txt 를 맞추지 못했습니다({exc}) — 다음에 클래스를 더하거나 지울 때 다시 씁니다"
        return lines + ([f"[경고] {why}"] if why else [])
    try:
        problem = class_front_problem(conf, [str(c) for c in store.get_classes()])
    except Exception as exc:
        return [f"[경고] DB 의 클래스 목록을 읽지 못해 설정과 견주지 못했습니다({exc})"]
    return [f"[경고] {problem}"] if problem else []


_BATCH = 500


def _key(path: str) -> str:
    """'이미 등록됐나' 를 볼 때 쓰는 경로 키 — Windows 는 대소문자와 / \\ 를 가리지 않으니 그렇게 맞춘다.

    2026-11-01 전에는 DB 문자열과 정확히 같아야 해서, 저장소를 옮기며 images.path 앞부분을 `d:\\...` 처럼
    표기만 다르게 고치면 다음 스캔이 시드·미라벨 이미지를 전부 새 행으로 다시 넣었다(DupIndex 는 normcase 로
    같은 파일이라 보고 막지 않았다). 시드는 검수 전 라벨을 단 approved 로 들어와 고친 라벨과 겹쳤다.
    """
    return os.path.normcase(path)


def _check_db_paths(paths: Iterable[str], *, max_ratio: float = 0.5) -> None:
    """DB 이미지의 절반 넘게 디스크에 없으면 스캔하지 않는다 (prune 의 안전장치와 같은 비율).

    저장소를 다른 경로에 두고 images.path 를 고치기 전에 스캔하면, 옛 행은 '파일 없음' 이라 중복 검사에도
    걸리지 않고 새 경로의 시드가 검수 전 라벨로 다시 approved 로 들어간다 — 그 뒤엔 경로를 고치는 UPDATE 도
    UNIQUE 로 실패한다. 드라이브가 빠진 채 스캔한 경우도 같다.
    """
    paths = list(paths)
    if not paths:
        return
    missing = sum(1 for p in paths if not os.path.exists(p))
    if missing / len(paths) > max_ratio:
        raise RuntimeError(
            f"DB 의 이미지 {len(paths)}장 중 {missing}장({missing / len(paths):.0%})이 디스크에 없어 스캔하지 "
            "않았습니다. 저장소를 옮겼다면 README '새 PC 에서 시작하기' 5단계로 DB 경로부터 고치고, 드라이브가 "
            "빠졌다면 연결하세요 — 이대로 스캔하면 같은 사진이 검수 전 라벨로 다시 등록됩니다. "
            "그래도 스캔하려면 labeler.py scan --force."
        )


def ingest(cfg: Config, store: Store, *, force: bool = False,
           work: Callable[[str], int | None] | None = None, rename_classes: bool = False) -> IngestReport:
    """폴더를 훑어 아직 DB에 없는 이미지만 등록한다.

    이미 등록된 이미지는 건너뛴다. 재스캔이 빨라지고, 검수 UI에서 손본 라벨이
    원본 .txt 로 되덮이지 않는다. DB 경로가 디스크와 맞지 않으면(절반 넘게 '파일 없음')
    force 가 아닌 한 멈춘다 (`_check_db_paths`).

    work 는 새 **미라벨** 이미지의 경로를 받아 그 이미지의 작업 배치 번호(없으면 None)를 돌려준다(workbatch.Intake — 보통은 `workbatch.ingest_as_batch` 로 부른다). 시드는 묻지 않는다(곧바로 승인이라 배치에 넣지 않는다).

    rename_classes 는 폴더 스캔만 참이다(`workbatch.ingest_as_batch` 의 kind 'scan') — 시드 COCO 를 이으려 설정의 classes 를 DB 에 쓸
    때 같은 번호의 다른 이름을 설정의 이름으로 덮어도 되는가. 영상 캡처·이미지 넣기는 덮지 않고, 그때 이름이 다르면 시드를 잇지 않는다
    (넣을 새 시드가 있을 때만 멈춘다 — `_count_coco`). 서버를 켤 때의 경고와 README 가 '폴더 스캔만 이름을 바꾼다' 고 안내하는데, 전에는
    seed_coco 가 적혀 있으면 넣을 시드가 없어도 영상 캡처·이미지 넣기가 DB 의 그 번호 이름을 덮었다.
    """
    raw = store.known_statuses()
    if not force:
        _check_db_paths(raw)
    report = IngestReport()
    statuses = {_key(p): st for p, st in raw.items()}
    known = set(statuses)
    pending: list[dict] = []
    guard = _DupGuard(cfg, store, report)
    # 카메라 확인은 **무엇이든 넣기 전에** 한다 — 등록 안 된 키가 있으면 시드도 미라벨도 넣지 않고 멈춘다.
    unlabeled = list(iter_images(cfg.unlabeled))
    cameras = _plan_cameras(cfg, unlabeled, known)

    def flush() -> None:
        store.ingest_batch(pending)
        pending.clear()

    def flush_coco(names: dict[int, str]) -> None:
        """시드 COCO 는 쓰는 트랜잭션 안에서 박스의 클래스 번호가 아직 목록에 있고 번호를 이을 때 읽은 이름(names)과 같은지 본다
        (`ingest_batch(check_classes=names)`) — 카테고리 이름을 읽어 둔 목록의 번호로 잇는데, 그 사이 다른 프로세스가 맨 끝 클래스를
        지우면 그 박스가 목록 밖 번호로 남아 다음에 더한 클래스가 가져갔고(같은 서버 안의 넣기는
        class_lock 이 막는다), 지우고 새 클래스까지 더했으면 번호만 보는 확인을 지나 그 새 클래스로 승인됐다. `_BATCH` 장마다 넣는 묶음도 이것으로 넣는다(`_ingest_coco` 가 부른다)."""
        try:
            store.ingest_batch(pending, check_classes=names)
        except UnknownClass as exc:
            raise RuntimeError(
                f"시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {', '.join(map(str, exc.missing))} 이(가) 목록에 없습니다"
                f"(다른 탭·프로그램이 그 클래스를 지웠습니다). 이번 묶음의 시드 {len(pending)}장은 넣지 않았습니다 — 다시 스캔하면 "
                "지금 목록으로 넣습니다") from exc
        except ClassesChanged as exc:
            raise RuntimeError(
                f"시드 COCO 를 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {', '.join(map(str, exc.indexes))} 의 이름이 번호를 이을 때와 "
                f"다릅니다(다른 탭·프로그램이 그 클래스를 지우고 새 클래스를 더했습니다). 이번 묶음의 시드 {len(pending)}장은 넣지 "
                "않았습니다 — 다시 스캔하면 지금 목록으로 넣습니다") from exc
        pending.clear()

    def rest() -> IngestReport:
        return _ingest_unlabeled(cfg, store, known, pending, report, flush, statuses, guard,
                                 unlabeled, cameras, work)

    # --- 시드: 사람이 만든 정답이므로 곧바로 approved ---
    if cfg.seed_coco:
        _ingest_coco(cfg, store, known, pending, report, flush_coco, guard, rename_classes)     # 마지막 묶음까지 넣는다
        return rest()

    expect = _seed_class_expect(cfg, store)
    numbers = set(expect[0]) if expect else None

    def flush_seed() -> None:
        """YOLO 시드는 넣는 트랜잭션 안에서 박스의 번호가 스캔을 시작할 때의 이름 그대로인지 본다(`flush_coco` 와 같은 까닭 — 2026-12-18
        2차 리뷰 P1-03). 목록이 아예 없는 첫 스캔은 견줄 이름이 없다."""
        if expect is None:
            flush()
            return
        if not pending:
            return
        try:
            store.ingest_batch(pending, check_classes=expect[0], allow_missing=expect[1])
        except (UnknownClass, ClassesChanged) as exc:
            nums = exc.missing if isinstance(exc, UnknownClass) else exc.indexes
            raise RuntimeError(
                f"시드 라벨(.txt)을 넣는 사이 클래스 목록이 바뀌었습니다 — 번호 {', '.join(map(str, nums))} 이(가) 스캔을 시작할 때와 다릅니다"
                f"(다른 탭·프로그램이 그 클래스를 지우거나 바꿨습니다). 이번 묶음의 시드 {len(pending)}장은 넣지 않았습니다 — 다시 스캔하면 "
                "지금 목록으로 견줍니다") from exc
        pending.clear()

    images = list(iter_images(cfg.seed_images))
    unclear = _unclear_seed_labels(images, cfg.seed_images, cfg.seed_labels)
    for img in images:
        resolved = str(img.resolve())
        if _key(resolved) in known:
            report.seed_images += 1
            report.seed_already += 1
            continue
        if img in unclear:
            report.bad_labels.append(f"{img}: {unclear[img]} — 그 장을 넣지 않았습니다")
            continue
        try:
            w, h = checked_image_size(img)        # 픽셀까지 풀어 본다 — 뒤가 잘린 파일도 '읽지 못한 파일'(5차 전체 리뷰 P2-05)
        except Exception as exc:  # 깨진 파일은 건너뛴다
            report.unreadable.append(f"{img.name}: {exc}")
            continue
        txt = label_path_for(img, cfg.seed_images, cfg.seed_labels)
        # 시드는 검수 없이 승인으로 들어간다 — 라벨이 잘못된 장은 넣지 않고 알린다. 전에는 깨진 파일 하나가 스캔 전체를 멈췄고,
        # 목록에 없는 번호(다른 데이터셋의 라벨)는 이름 없는 클래스로 승인됐다(2026-12-18 리뷰)
        try:
            boxes = read_yolo_txt(txt, origin="seed")
            stray = sorted({b.cls for b in boxes} - numbers) if numbers is not None else []
            if stray:
                raise ValueError(f"{txt} 클래스 번호 {', '.join(map(str, stray))} 이(가) 이 프로젝트의 클래스 목록에 없습니다")
        except (OSError, ValueError) as exc:
            report.bad_labels.append(str(exc) if str(txt) in str(exc) else f"{txt}: {exc}")
            continue
        if guard.blocked(resolved, boxes):
            continue              # 내용이 같은 이미지가 이미 있다 (리포트에 남는다)
        if not txt.exists():
            report.seed_without_label += 1
        known.add(_key(resolved))  # 같은 스캔 안에서 두 번 나와도 한 번만 넣는다
        pending.append(
            {
                "path": resolved,
                "source": "seed",
                "width": w,
                "height": h,
                "status": "approved",
                "boxes": boxes,
                "uncertainty": 0.0,
                "model_version": "seed",
            }
        )
        report.seed_images += 1
        report.seed_boxes += len(boxes)
        if len(pending) >= _BATCH:
            flush_seed()
    flush_seed()

    return rest()


def _seed_roots(cfg: Config) -> list[Path]:
    """시드 그림이 있을 수 있는 폴더들 — 미라벨 스캔(카메라 확인 포함)이 건너뛴다.

    seed_coco 가 json **파일** 하나면 그 파일이 아니라 그 그림을 찾는 폴더들이다(`coco_io._image_dirs` — json 옆·`images/`·위의
    `images/`). 전에는 파일 경로를 폴더로 견줘 아무것도 걸리지 않아, 미라벨 폴더 안에 둔 시드 그림이
    첫 스캔의 카메라 확인에서 '등록 안 된 카메라' 로 스캔 전체를 멈췄다. 미라벨 폴더 자체나 그 위 폴더는 넣지 않는다(미라벨
    전부를 건너뛰게 된다).
    """
    seed = (cfg.seed_coco or cfg.seed_images).resolve()
    if not (seed.is_file() or seed.suffix.lower() == ".json"):
        return [seed]
    root = cfg.unlabeled.resolve()
    return [d.resolve() for d in _image_dirs(seed.parent) if not (d.resolve() == root or d.resolve() in root.parents)]


def _under_seed(path: Path, seed_roots: list[Path]) -> bool:
    return any(s in path.parents for s in seed_roots)


def _plan_cameras(cfg: Config, images: list, known: set[str]) -> dict[str, Camera]:
    """새로 들어올 미라벨 이미지의 카메라 폴더를 등록 파일과 맞춰 본다 (provenance.py 머리말).

    카메라 폴더가 하나도 없으면 등록 파일을 읽지도 않는다(옛 방식 그대로). 등록 파일이 잘못됐거나 등록 안 된
    키가 있으면 RuntimeError — 이미 등록된 이미지(재스캔)는 보지 않으므로, 예전 하위 폴더(`unlabeled/o365/` 등)
    는 걸리지 않는다.
    """
    root = cfg.unlabeled.resolve()
    seed_roots = _seed_roots(cfg)
    keys: dict[str, int] = {}
    for img in images:
        r = img.resolve()
        if _under_seed(r, seed_roots) or _key(str(r)) in known or root not in r.parents:
            continue                     # 밖을 가리키는 링크는 넣는 쪽(_ingest_unlabeled)이 알리고 건너뛴다
        k = camera_key(r, root)
        if k:
            keys[k] = keys.get(k, 0) + 1
    if not keys:
        return {}
    try:
        cams = load_cameras(cfg.cameras)
    except ValueError as exc:
        raise RuntimeError(f"카메라 등록 파일을 고친 뒤 다시 스캔하세요. 아무것도 등록하지 않았습니다.\n{exc}") from exc
    unknown = sorted(k for k in keys if k not in cams)
    if unknown:
        listed = ", ".join(f"{k}({keys[k]}장)" for k in unknown)
        raise RuntimeError(
            f"등록 안 된 카메라 폴더가 있어 스캔을 멈췄습니다(아무것도 등록하지 않음): {listed}\n"
            f"  {cfg.cameras} 의 cameras: 아래에 추가하거나 폴더 이름을 고치세요 — 오타가 새 카메라로 들어가면 "
            "같은 카메라가 train·test 로 갈릴 수 있습니다 (docs/provenance.md)."
        )
    return cams


def _ingest_coco(cfg, store, known, pending, report, flush, guard, rename: bool = False) -> None:
    """COCO JSON 에서 시드를 읽어 넣는다(마지막 묶음까지 — flush 는 `ingest` 의 flush_coco, 받는 것은 번호를 이을 때 읽은
    {번호: 이름}). 폴리곤을 거치지 않으므로 박스가 잘리지 않는다. rename 은 `ingest` 의 rename_classes(폴더 스캔만 참)."""
    from .coco_io import category_names, find_annotation_files, read_coco

    # COCO 는 카테고리 이름으로 매핑하므로 읽기 전에 클래스가 확정돼 있어야 한다.
    # (discover_classes 는 ingest 뒤에 도는 구조라 여기서 직접 정한다.)
    listed = config_classes(cfg)
    # 목록의 자리를 번호로 잇는다 — DB 의 번호(idx)에 빈 자리가 있으면 그 뒤 클래스의 박스가 다른 번호로 들어간다(2026-12-04 독립
    # 검증 V6[2]·[3]). **목록을 쓰기 전에** 본다 — 쓴 뒤에 보면 그 쓰기가 빈 자리를 메워 그 뒤 클래스의 번호를 옮긴 다음이라 아무것도
    # 못 보고 시드를 넣었다. 설정의 classes 가 이름 목록이 아니어도 잇지 않는다(무엇으로 이을지 모른다). 그때는 넣을 새 시드가 있을 때만 멈춘다(`_count_coco`)
    why = classes_problem(cfg) if listed is None else store.class_numbering_problem()
    if why:
        _count_coco(cfg, store, known, report, guard, why)
        return
    classes = listed or store.get_classes()
    if not classes:
        # 설정의 classes 도 DB 의 클래스도 없다(새 프로젝트의 첫 스캔) — 카테고리가 든 첫 json 의 카테고리 이름이 목록이다
        # (`category_names` 그대로 — 파일마다 불러 어느 json 인지 안다). 그 목록도 DB 에 쓰기 전에 같은 규칙으로 거른다: 대소문자·앞뒤
        # 빈칸만 다른 카테고리가 둘이면 쓰지 않는다(넣을 새 시드가 있을 때만 멈춘다 — `_count_coco`). 전에는 'car'·'Car' 를 그대로 DB 에 써, 번호를 이을 때 뒤의 것이 이겨 'car' 카테고리의 박스까지 모두 번호 1('Car')로 승인됐다
        src = None
        for src in find_annotation_files(cfg.seed_coco):
            classes = category_names([src])
            if classes:
                break
        twice = _same_names(classes, at=False)
        if twice:
            _count_coco(cfg, store, known, report, guard,
                        f"시드 COCO 카테고리({src})에 {twice}. 같은 클래스면 설정 파일({cfg.path.name})의 classes 에 클래스 목록을 "
                        "적고(그러면 카테고리를 이름으로 이어 대소문자·앞뒤 빈칸만 다른 카테고리의 박스가 한 클래스로 들어갑니다), 다른 "
                        "클래스면 json 의 카테고리 이름을 서로 다르게 고친 뒤 다시 스캔하세요")
            return
    if not classes:
        raise RuntimeError(
            f"클래스를 정할 수 없습니다. config.yaml 의 classes 를 채우거나 "
            f"{cfg.seed_coco} 의 COCO categories 를 확인하세요."
        )
    try:
        # 폴더 스캔이 아니면 DB 의 이름을 덮지 않는다 — 같은 번호에 다른 이름이 있으면 같은 트랜잭션이 아무것도 안 쓰고 막는다
        # (전에는 영상 캡처·이미지 넣기가 DB 의 그 번호 이름을 설정의 이름으로 바꿨다)
        store.set_classes(classes, refuse_rename=not rename)
    except ClassNumbering as exc:        # 위에서 본 뒤 그새 빈 자리가 생겼다(다른 프로세스·앱 밖) — 같은 트랜잭션이 막았다
        raise RuntimeError(f"시드 COCO 를 넣지 않았습니다 — {exc.problem}") from exc
    except ClassesChanged:
        why = (class_front_problem(classes, store.get_classes())
               or "설정의 classes 와 DB 의 클래스 목록이 같은 번호에 다른 이름을 적었습니다")
        _count_coco(cfg, store, known, report, guard, f"영상 캡처·이미지 넣기는 DB 의 클래스 이름을 바꾸지 않습니다 — {why}")
        return
    except ClassNameClash as exc:
        # 쓸 목록의 이름이 그대로 둘 DB 의 뒤쪽 클래스와 겹친다(설정에서 가운데 클래스를 지웠다) — 어느 쪽 넣기든 그 목록으로는 잇지
        # 않는다(넣을 새 시드가 있을 때만 멈춘다). 전에는 sqlite3.IntegrityError 가 그대로 나가 시드가
        # 없어도 미라벨 이미지까지 한 장도 못 넣었다
        _count_coco(cfg, store, known, report, guard, exc.problem)
        return
    # UI 에서 추가한 클래스는 config 목록 뒤에 남아 있다. 그 이름이 COCO 카테고리에
    # 있으면 같은 인덱스로 받아야 하므로 합친 목록으로 매핑한다.
    classes = store.get_classes()
    names = dict(enumerate(classes))     # 넣는 트랜잭션이 번호마다 이 이름인지 다시 본다(flush_coco)
    index = {n.strip().lower(): i for i, n in enumerate(classes)}
    records, creport = read_coco(cfg.seed_coco, index)
    report.coco = creport

    for rec in records:
        resolved = str(rec.path.resolve())
        if _key(resolved) in known:
            report.seed_images += 1
            report.seed_already += 1
            continue
        if rec.bad:               # 넓이 없는 박스·숫자 아닌 좌표 — 그 박스만 빼고 승인하면 그것뿐인 장이 빈 장으로 들어간다(coco_io.CocoRecord.bad)
            report.bad_labels.append(f"{rec.path}: {rec.bad} — 그 장을 넣지 않았습니다(JSON 을 고쳐 다시 스캔하면 넣습니다)")
            continue
        # 그림을 열어 본다 — JSON 의 크기를 그대로 믿으면, 실제 크기가 다른 그림에 박스가 엉뚱한 비율로 들어가고 그림이 아닌 파일도
        # 승인됐다(2026-12-18 2차 리뷰 P2-04 — YOLO 시드처럼 헤더를 읽는다). JSON 의 크기는 원시 크기나 EXIF 회전을 적용한 크기여야 한다
        # (좌표는 그 크기로 나눈다 — 전과 같다). DB 에는 원시 크기를 적는다(EXIF 회전 이미지의 약속)
        try:
            raw, shown = checked_image_size(rec.path), display_size(rec.path)
            orient = exif_orientation(rec.path)
        except Exception as exc:  # 깨진 파일은 건너뛴다(YOLO 시드와 같다)
            report.unreadable.append(f"{rec.path.name}: {exc}")
            continue
        if (rec.width, rec.height) not in (raw, shown):
            report.bad_labels.append(f"{rec.path}: COCO 의 크기 {rec.width}×{rec.height} 가 그림의 크기 {raw[0]}×{raw[1]} 와 다릅니다 — "
                                     "박스 자리가 어긋나니 넣지 않았습니다")
            continue
        # EXIF 회전이 있는 그림 — 라벨은 회전을 적용한 화면 기준이다. JSON 의 크기가 원시 크기(가로·세로가 화면과 다를 때)면 EXIF 를
        # 모르는 도구가 원시 그림에 그린 것이라 박스를 화면 기준으로 옮긴다. 크기로 가를 수 없으면(정사각, 뒤집기·180도 — 원시와 화면
        # 크기가 같다) 넣지 않고 알린다(전에는 그대로 넣어 박스가 엉뚱한 자리로 승인됐다 — 2026-12-20 4차 전체 리뷰 P1-04)
        boxes = rec.boxes
        if orient != 1 and raw == shown and boxes:
            report.bad_labels.append(
                f"{rec.path}: EXIF 회전(Orientation {orient})이 있는데 크기만으로는 COCO 의 박스가 회전 전·후 어느 그림에 그린 것인지 알 수 "
                "없어 넣지 않았습니다 — 그림에 회전을 적용해 다시 내보내거나(auto-orient) EXIF 회전을 지운 뒤 다시 스캔하세요")
            continue
        if orient != 1 and raw != shown and (rec.width, rec.height) == raw:
            boxes = [raw_to_display(b, orient) for b in boxes]
        if guard.blocked(resolved, boxes):
            continue              # 내용이 같은 이미지가 이미 있다 (리포트에 남는다)
        if not boxes:
            report.seed_without_label += 1
        # 같은 이미지를 가리키는 COCO 항목이 둘이면(json 두 개가 같은 images/ 를 볼 때 등)
        # 첫 것만 넣는다. 둘 다 넣으려 하면 DB 가 경로 중복으로 두 번째를 거른다.
        known.add(_key(resolved))
        pending.append({
            "path": resolved,
            "source": "seed",
            "width": raw[0],
            "height": raw[1],
            "status": "approved",
            "boxes": boxes,
            "uncertainty": 0.0,
            "model_version": "seed-coco",
        })
        report.seed_images += 1
        report.seed_boxes += len(boxes)
        if len(pending) >= _BATCH:
            flush(names)
    flush(names)


def _unclear_seed_labels(images: list, images_root, labels_root) -> dict:
    """어느 그림의 라벨인지 모호한 시드 그림 → 까닭. 시드는 검수 없이 승인되니 넣지 않고 알린다(2026-12-20 4차 전체 리뷰 P2-02).

    - 라벨 파일 하나를 그림 여럿이 가리킨다(`frame.jpg`·`frame.png` → `frame.txt`) — 전에는 내용이 다른 두 그림이 같은 박스로
      승인됐다. 같은 파일인지는 파일 자체로 본다(대소문자를 가리지 않는 디스크에서 `Frame.txt`·`frame.txt` 도 같다).
    - images→labels 로 바꾼 자리와 설정의 라벨 폴더(`seed_labels`) 둘 다에 라벨이 있고 내용이 다르다 — 앞의 것을 말없이 썼다.
    라벨이 없는 그림은 여기서 보지 않는다(전처럼 박스 없이 들어간다 — `seed_without_label`)."""
    problems: dict = {}
    by_file: dict = {}
    for img in images:
        swapped, configured = label_candidates(img, images_root, labels_root)
        try:
            if swapped is not None and swapped.exists() and configured.exists() \
                    and not os.path.samefile(swapped, configured) and swapped.read_bytes() != configured.read_bytes():
                problems[img] = f"라벨이 두 곳에 있고 내용이 다릅니다({swapped} · {configured}) — 어느 것이 맞는지 알 수 없습니다"
            txt = swapped if swapped is not None and swapped.exists() else configured
            if txt.exists():
                st = txt.stat()
                by_file.setdefault((st.st_dev, st.st_ino) if st.st_ino else str(txt).lower(), []).append((img, txt))
        except OSError:
            continue                         # 읽지 못하는 라벨은 넣는 길이 그 까닭으로 알린다
    for pairs in by_file.values():
        if len(pairs) > 1:
            names = ", ".join(p.name for p, _ in pairs)
            for img, txt in pairs:
                problems.setdefault(img, f"라벨 {txt} 하나를 그림 {len(pairs)}장({names})이 함께 가리킵니다 — 어느 그림의 라벨인지 알 수 "
                                         "없습니다(그림 이름을 서로 다르게 하세요)")
    return problems


def _seed_count_index(cfg: Config, store: Store) -> dict[str, int]:
    """번호를 이을 수 없어 시드를 넣지 않는 스캔(`_count_coco`)이 '받을 카테고리' 로 칠 {이름(소문자): 번호} — 맞춘 뒤 넣는 길이 쓸
    목록을 어림한다: 설정의 목록이 앞 번호를 차지하고(이름 목록이 아니면 없음) 그 밖의 번호는 DB 의 이름(`set_classes` 가 목록 뒤의
    클래스를 두는 것처럼 — 빈 자리가 있어도 번호 그대로), 둘 다 비었으면 COCO 카테고리(새 프로젝트의 첫 스캔처럼). 이 목록에 없는
    카테고리는 넣는 길처럼 좌표를 읽기 전에 버리고 '버린 카테고리' 로 알린다."""
    from .coco_io import category_names, find_annotation_files

    listed = config_classes(cfg) or []
    names = dict(enumerate(listed))
    for i, n in store.class_names_by_idx().items():
        if not 0 <= i < len(listed):
            names[i] = n
    if not names:
        names = dict(enumerate(category_names(find_annotation_files(cfg.seed_coco))))
    return {str(n).strip().lower(): i for i, n in sorted(names.items())}


def _count_coco(cfg, store, known, report, guard, why: str) -> None:
    """시드 COCO 를 넣지 않는 길(클래스 번호를 이을 수 없다 — why) — 넣을 새 시드가 있으면 멈추고(RuntimeError, 아무것도 넣지 않음),
    없으면 보고만 채우고 돌아간다(같은 스캔의 미라벨 이미지는 넣는다 — 시드 폴더가 없거나 다 넣은
    것이면 클래스 번호를 쓸 일이 없는데, 전에는 그때도 멈춰 영상 캡처·이미지 넣기까지 한 장도 못 넣었다).

    '넣을 새 시드' 는 넣는 길(`_ingest_coco`)과 같이 거른다 — 이미 등록된 경로는 기존, 이미 있는 이미지와 바이트가 같은 것은 중복
    (`_DupGuard` — 리포트에 남는다. 박스는 견주지 않는다 — 번호가 맞춘 뒤의 번호와 같다고 장담할 수 없다). 전에는 경로만 봐서, 넣는
    길에서도 끝내 안 들어갈 중복 사본(로보플로 재내보내기 등) 하나 때문에 빈 자리가 있는 동안 스캔마다 멈췄다. 보고(`report.coco`)도 넣는 길처럼 채운다 — 'JSON 에 있으나 파일이 없는 이미지' 는 tools/prune_seed_json.py 를 돌리라는
    신호다(같은 검증 gap-4: 전에는 빈 자리가 있는 동안 그 줄이 사라졌다). 카테고리는 넣는 길이 쓸 목록의 어림(`_seed_count_index`)으로
    가린다 — 목록에 없는 카테고리는 좌표를 읽기 전에 버리고 '버린 카테고리' 로 알린다(전에는 모든
    카테고리의 박스를 읽어, 넣는 길에서는 버리는 카테고리의 bbox 가 [] 나 null 이면 이미 다 넣은 시드 폴더인데도 스캔이 파이썬 예외로
    멈췄고, COCO 줄의 박스 수에 그 카테고리까지 세고 '버린 카테고리' 줄이 빠졌다)."""
    from .coco_io import read_coco

    records, creport = read_coco(cfg.seed_coco, _seed_count_index(cfg, store))
    fresh: set[str] = set()
    for rec in records:
        resolved = str(rec.path.resolve())
        key = _key(resolved)
        if key in fresh:
            continue
        if key in known:
            report.seed_images += 1
            report.seed_already += 1
            continue
        if rec.bad:               # 넣는 길에서도 안 들어간다(_ingest_coco) — 넣을 새 시드로 세지 않고 알린다
            report.bad_labels.append(f"{rec.path}: {rec.bad} — 그 장을 넣지 않았습니다(JSON 을 고쳐 다시 스캔하면 넣습니다)")
            continue
        if guard.blocked(resolved):
            continue              # 내용이 같은 이미지가 이미 있다 — 넣는 길에서도 안 들어간다(리포트에 남는다, 박스는 견주지 않음)
        fresh.add(key)
    if fresh:
        raise RuntimeError(f"시드 COCO 를 넣지 않았습니다 — {why} (넣을 새 시드 {len(fresh)}장 — 맞춘 뒤 다시 스캔하면 넣습니다)")
    report.coco = creport


def _ingest_unlabeled(cfg, store, known, pending, report, flush, statuses, guard,
                      images, cameras, work=None) -> "IngestReport":
    # --- 미라벨: 아직 추론 전 ---
    seed_roots = _seed_roots(cfg)
    root = cfg.unlabeled.resolve()
    for img in images:
        resolved_path = img.resolve()
        if _under_seed(resolved_path, seed_roots):
            continue  # 시드 폴더가 미라벨 폴더 안에 있는 경우 중복 방지
        if root not in resolved_path.parents:
            # 미라벨 폴더 안의 링크가 밖을 가리킨다 — 넣지 않고 알린다(전에는 카메라 키를 구하다 ValueError 로
            # 스캔 전체가 멈췄다)
            report.unreadable.append(f"{img.name}: 미라벨 폴더 밖을 가리키는 링크라 넣지 않음 ({resolved_path})")
            continue
        resolved = str(resolved_path)
        if _key(resolved) in known:
            report.unlabeled_images += 1
            report.unlabeled_already += 1
            st = statuses.get(_key(resolved), "unlabeled")
            report.unlabeled_status[st] = report.unlabeled_status.get(st, 0) + 1
            continue
        try:
            w, h = checked_image_size(img)        # 시드와 같다 — 뒤가 잘린 파일은 넣지 않는다
        except Exception as exc:
            report.unreadable.append(f"{img.name}: {exc}")
            continue
        if guard.blocked(resolved):
            continue              # 내용이 같은 이미지가 이미 있다 (리포트에 남는다)
        known.add(_key(resolved))
        # 카메라 폴더 아래면 source='collected' + 출처. 'unlabeled' 는 tools/test_baseline.py 에서 '비CCTV'
        # 를 뜻하므로 새 수집분을 거기 섞지 않는다. 바로 아래 파일은 옛 방식대로(출처 없음).
        key = camera_key(resolved_path, root)
        item = {"path": resolved, "source": "unlabeled", "width": w, "height": h,
                "status": "unlabeled", "boxes": []}
        if key:
            cam = cameras[key]  # _plan_cameras 가 등록 여부를 이미 확인했다
            item.update(source="collected", camera=key, captured_at=capture_time(resolved_path, cam.tz))
            report.by_camera[key] = report.by_camera.get(key, 0) + 1
            if item["captured_at"] is None:
                report.no_time[key] = report.no_time.get(key, 0) + 1
        else:
            report.no_camera += 1
        if work is not None:
            # 작업 배치 — 중복·읽지 못한 파일을 다 거른 뒤에 묻는다(넣지도 않을 파일 때문에 빈 배치가 생기지 않게)
            item["work_batch"] = work(resolved)
        pending.append(item)
        report.unlabeled_images += 1
        report.unlabeled_status["unlabeled"] = report.unlabeled_status.get("unlabeled", 0) + 1
        if len(pending) >= _BATCH:
            flush()
    flush()

    return report
