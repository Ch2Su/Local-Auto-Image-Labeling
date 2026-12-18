"""config.yaml 로딩과 경로 해석."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .devices import AUTO, resolve_device
from .paths import APP

# 설정·데이터의 기준 폴더(사용자 데이터 — paths.py). 개발 모드에서는 저장소 루트라 2026-11-28 전의 `ROOT` 와 같은 값이다.
# 이름은 옛 것을 그대로 둔다(부르는 곳이 많다). 화면 파일(web/)은 `APP.resource_dir`, 소스 저장소는 `APP.source_dir` 로 따로 본다.
ROOT = APP.user_data_dir
DEFAULT_CONFIG = ROOT / "config.yaml"


def resolve(p: str | Path) -> Path:
    """설정에 적힌 경로를 사용자 데이터 기준 절대경로로(개발 모드 = 저장소 루트 기준)."""
    path = Path(p)
    return path if path.is_absolute() else (ROOT / path)


# DB 폴더 안이지만 그림 원본이 아닌 자리 — 원본 보기·휴지통 비우기·정리가 건드리지 않는다(Config.image_file_ok)
META_DIRS = ("backups", "thumbs", "capture", "upload", "autocapture")

# 설정에 predict.max_det 이 없을 때 한 장에 남길 최대 박스 수 — config.yaml 의 값과 같다(2026-12-03 에 100 → 300). 읽는 곳은
# Config.max_det 하나다(부르는 곳마다 기본값 100 을 따로 적어 config.yaml 과 어긋났다)
MAX_DET = 300

# 설정에 wsl.dataset·wsl.name 이 없을 때 WSL 학습이 쓰는 값(새 프로젝트는 늘 제 것을 적는다). wsl_train 이 쓰고, 새 프로젝트 이름 겹침
# (projects._taken)도 본다 — 여기 두어 projects 가 wsl_train 을 불러 오지 않게 했다(WSL 은 Windows 의 선택 기능이라 그 요청이 올 때만
# 올린다 — 2026-12-09 Gemini 묶음 15 P3, 전에는 서버를 켜면 projects 를 거쳐 늘 올라왔다)
WSL_DEFAULT_DATASET = "~/datasets/visible"
WSL_DEFAULT_NAME = "visible"


def inside(path: str | Path, roots: list[Path]) -> bool:
    """path 가 roots 가운데 하나의 아래(또는 그 자리)인가 — 둘 다 링크·`..` 를 푼 자리로 견준다(DB 폴더 안의 링크가 밖을
    가리키면 밖이다). 대소문자는 OS 대로(`normcase`). 풀 수 없는 경로면 False. `Config.image_roots` 와 함께 쓴다.

    글자로 안 맞으면 있는 폴더끼리 `samefile` 로 한 번 더 본다 (CI 의 macOS 에서 찾은 것과 같은 까닭 — macOS 의 기본
    디스크는 대소문자를 안 가리는데 `normcase`·`resolve` 는 적은 글자를 그대로 두어, `Labeled` 로 적은 내보내기 폴더가 `labeled` 와
    겹치는 것을 못 봤다). 글자로 맞는 경우(늘 그렇다)는 전과 같고, 안 맞을 때만 path 의 위 폴더들을 stat 한다."""
    try:
        pp = Path(path).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    p = os.path.normcase(str(pp))
    resolved = []
    for r in roots:
        try:
            rp = Path(r).resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        rr = os.path.normcase(str(rp))
        if p == rr or p.startswith(rr.rstrip(os.sep) + os.sep):
            return True
        resolved.append(rp)
    for q in (pp, *pp.parents):
        for rp in resolved:
            try:
                if os.path.samefile(q, rp):
                    return True
            except OSError:                                # 없는 자리 — 그 위 폴더로
                continue
    return False


def pretrained_path(spec: str) -> str:
    """사전학습 가중치(yolo26s.pt, sam2.1_t.pt ...) 를 실제로 쓸 경로로 바꾼다.

    Ultralytics 는 `yolo26s.pt` 처럼 이름만 주면 **실행한 폴더**에서 찾고, 없으면 거기에
    받아 둔다. 그래서 실행 위치에 따라 프로젝트 루트에 가중치가 흩어졌고, WSL 학습은
    `/mnt/e/.../yolo26s.pt` 를 우연히 찾아 쓰고 있었다. 여기 한 곳에서 정한다.

      1) 프로젝트 기준 경로로 있으면 그것   (config 에 `weights/yolo26s.pt` 로 적은 경우)
      2) **이름만** 적었으면 `weights/<이름>`   (옛 설정도 그대로 동작하게)
      3) 둘 다 없으면 받은 문자열 그대로    (Ultralytics 가 그 경로로 받아 온다)

    폴더까지 적은 경로가 없을 때 `weights/` 의 같은 이름을 대신 쓰지 않는다 — `D:/mine/best.pt` 가 없으면 `weights/best.pt` 로, 이름만
    같은 다른 모델에서 조용히 학습했다(2026-12-18 리뷰). 없는 파일이면 `check_base_weights` 가 세트를 만들기 전에 말하고 멈춘다.
    """
    p = resolve(spec)
    if p.exists():
        return str(p)
    w = ROOT / "weights" / spec
    if Path(spec).name == str(spec) and w.exists():
        return str(w)
    return spec


# 파일이 없어도 Ultralytics 가 스스로 받거나(공식 자산 `yolo26m.pt`·`yolov8s-world.pt` …) 만드는(`yolo26m.yaml`) 이름의 꼴. 목록
# (`GITHUB_ASSETS_NAMES`)을 부르지 않고 꼴로 본다 — 분할·명령이 그 확인 하나로 Ultralytics(torch)를 올리지 않게. **검출 모델 계열과 그
# 꼬리를 하나씩 적는다** — 12-18 Gemini 리뷰 전에는 `yolo` 뒤에 아무 글자나 받아, 직접 학습해 `yolo26m-mine.pt` 처럼 이름 지은 가중치를
# 공식으로 봤다(없으면 분할을 DB 에 쓴 뒤에야 멈추고, 있으면 분할의 '처음 val·test 로 간 카메라' 알림이 꺼졌다). Ultralytics 를 올려
# 목록에 검출 모델이 늘면 `tests/test_start_weights.py` 가 실패한다 — 여기에 더할 것. yaml(모델 설정 — 처음부터 만든다)은 계열 이름으로
# 시작하는 것만 받는다(`custom.yaml` 이 없으면 세트를 만들기 전에 멈추게).
_OFFICIAL = re.compile(
    r"(rtdetr-[lx]"
    r"|yolov3(u|-sppu|-tinyu)"
    r"|yolov5[nsmlx]6?u"
    r"|yolov8[nsmlx](-(cls|obb|oiv7|pose|pose-p6|seg|world|worldv2))?"
    r"|yolov9[tsmce](-seg)?"
    r"|yolov10[nsmblx]"
    r"|yolo1[12][nsmlx](-(cls|obb|pose|seg|grayscale))?"
    r"|yolo26[nsmlx](-(cls|depth|distill|obb|objv1-150|objv1-seg|pose|seg|sem|sem-ade20k|text))?"
    r")(\.pt)?"
    r"|(yolo|rtdetr)[a-z0-9-]*\.ya?ml",
    re.IGNORECASE)


def official_weights(spec: str | Path) -> bool:
    """공식 사전학습 가중치(COCO 등)의 이름인가 — 경로는 보지 않고 파일 이름만 본다."""
    return bool(_OFFICIAL.fullmatch(Path(spec).name))


def write_classes_txt(cfg: Config, names: list[str]) -> str | None:
    """`cfg.classes_txt` 에 전체 클래스 목록(한 줄에 하나) — 설정의 classes 가 우선이라 평소에는 읽히지 않지만, 이름을 잃었을 때
    되살릴 데가 여기뿐이다(2026-09-20 에 실제로 잃었다). 임시 이름에 쓰고 바꿔 끼운다(반쯤 쓴 파일이 남지 않게 — 2026-12-01).

    **못 쓰면(다른 프로그램이 파일을 쥐었다·디스크가 찼다) 그 까닭을 담은 경고 글을 돌려주고, 썼으면 None.** 부르는 쪽은 DB 의 목록을
    이미 바꿨으니 실패로 끝내지 않고 알리기만 한다(전에는 클래스를 지운 뒤·시작 모델을 바꾸며 이 쓰기가 실패하면
    화면에는 실패로 보이는데 DB 에서는 바뀌어 있었다). 다음에 목록을 바꿀 때 다시 쓴다. 서버의 클래스 더하기·지우기·목록 바꾸기와
    시작 모델 바꾸기(`projects.change_model`)가 함께 쓴다. 설정의 `data.classes_txt` 가 경로로 읽히지 않아도(손으로 고친 숫자·참·
    목록·'/') 경고 글로 — 전에는 그 예외가 그대로 나가 서버의 클래스 더하기·지우기가 500 이었고, 서버를 켤 때 붙이기는 붙여 놓고
    '붙이지 못했습니다' 만 찍었다(2026-12-04 8c34aa0 검증 B2)."""
    try:
        path = cfg.classes_txt
        tmp = path.with_name(path.name + ".tmp")
    except (TypeError, ValueError) as exc:
        return (f"클래스 목록은 바꿨지만 classes.txt 를 쓰지 못했습니다 — 설정의 data.classes_txt 를 경로로 읽지 못했습니다({exc}). "
                "설정을 고치면 다음에 클래스를 더하거나 지울 때 다시 씁니다")
    try:
        tmp.write_text("\n".join(names) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return (f"클래스 목록은 바꿨지만 {path.name} 을 쓰지 못했습니다({exc}) — 그 파일은 옛 목록 그대로이고, "
                "다음에 클래스를 더하거나 지울 때 다시 씁니다")
    return None


@dataclass
class Config:
    raw: dict[str, Any]
    path: Path

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        cfg_path = Path(path) if path else DEFAULT_CONFIG
        if not cfg_path.exists():
            raise FileNotFoundError(f"설정 파일을 찾을 수 없습니다: {cfg_path}")
        with open(cfg_path, "r", encoding="utf-8") as f:
            return cls(yaml.safe_load(f) or {}, cfg_path)

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return default if cur is None else cur

    # --- 경로 ---
    @property
    def seed_images(self) -> Path:
        return resolve(self.get("data.seed_images", "data/seed/images"))

    @property
    def seed_labels(self) -> Path:
        return resolve(self.get("data.seed_labels", "data/seed/labels"))

    @property
    def seed_coco(self) -> Path | None:
        """COCO JSON 경로(폴더 또는 파일). 지정되면 .txt 대신 이쪽을 읽는다."""
        v = self.get("data.seed_coco")
        return resolve(v) if v else None

    @property
    def unlabeled(self) -> Path:
        return resolve(self.get("data.unlabeled", "data/unlabeled"))

    @property
    def labeled(self) -> Path:
        """검수를 마친 이미지를 옮겨 모아두는 곳."""
        return resolve(self.get("data.labeled", "data/labeled"))

    @property
    def dataset(self) -> Path:
        return resolve(self.get("data.dataset", "data/dataset"))

    @property
    def db(self) -> Path:
        return resolve(self.get("data.db", "data/labeling.db"))

    @property
    def classes_txt(self) -> Path:
        """사용자가 직접 편집할 수 있는 클래스 목록 파일. 기본값은 **DB 옆**이다.

        예전에는 `data/classes.txt` 로 박혀 있었다. 프로젝트를 탭으로 나눈 뒤로는
        가시광·열화상·화재가 그 한 파일을 서로 덮어쓰게 된다 — '클래스 추가' 가 여기에
        전체 목록을 적기 때문이다 (2026-09-21 에 DB 옆으로 옮김).
        """
        return resolve(self.get("data.classes_txt", self.db.parent / "classes.txt"))

    def image_roots(self) -> list[Path]:
        """이 프로젝트의 그림이 있을 수 있는 폴더 — DB 폴더와 설정 `data:` 에 적은 미라벨·정리·시드 폴더(사람이 바깥 디스크를
        적었으면 그것도). 검수 서버의 원본·썸네일, 휴지통 비우기, 정리는 이 밖의 파일을 내주거나 지우거나 옮기지 않는다(`inside`) —
        다른 PC·사람에게서 받은 DB 의 `images.path` 가 아무 절대경로나 가리킬 수 있어서다(GPT-6.2 Astra 리뷰)."""
        roots = [self.db.parent, self.unlabeled, self.labeled, self.seed_images]
        coco = self.seed_coco
        if coco is not None:
            roots.append(coco.parent if coco.suffix.lower() == ".json" else coco)
        # 그 밖에 그림이 있는 폴더를 사람이 적어 둔 것(`data.image_roots: [폴더, …]`) — DB 사본만 다른 폴더에 두고 원래 그림을
        # 가리키는 시험 서버 같은 쓰임
        extra = self.get("data.image_roots") or []
        roots += [resolve(p) for p in ([extra] if isinstance(extra, str) else extra) if p]
        return roots

    def image_file_ok(self, path: str | Path) -> bool:
        """원본을 내주거나 지우거나 옮겨도 되는 그림 자리인가 — 그림 폴더(`image_roots`) 안이고, 받는 그림 확장자(`yolo_io.IMG_EXTS`)
        이고, DB 폴더의 메타 자리(`META_DIRS` — 백업·썸네일·캡처·올리기 임시)가 아니다. DB 폴더 전체가 그림 폴더라 확장자를 안 보면
        조작된 DB 의 path·rel 이 `cameras.yaml`(장소 이름)·`labeling.db`·`backups/` 를 가리켜 원본 보기로 나가고 휴지통 비우기로
        지워졌다. 파일인지(폴더가 아닌지)는 부르는 쪽이 본다 — 없는 파일은 '사라짐' 으로 알려야 해서.

        확장자는 적힌 이름과 링크를 푼 자리 **둘 다** 본다 — 적힌 이름만 보던 때는 미라벨 폴더의
        `evil.jpg -> ../../cameras.yaml` 링크가 통과했다(푼 자리가 DB 폴더 안이라 그림 폴더 검사도 지났다)."""
        from .yolo_io import IMG_EXTS

        p = Path(path)
        try:
            rp = p.resolve()
        except (OSError, RuntimeError, ValueError):
            return False
        if p.suffix.lower() not in IMG_EXTS or rp.suffix.lower() not in IMG_EXTS:
            return False
        if not inside(rp, self.image_roots()):
            return False
        base = self.db.parent
        return not inside(rp, [base / d for d in META_DIRS])

    @property
    def cameras(self) -> Path:
        """카메라(출처 단위) 등록 파일. 기본값은 DB 옆 — 실제 설치 장소를 담아 git 에 넣지 않는다
        (provenance.py 머리말)."""
        return resolve(self.get("data.cameras", self.db.parent / "cameras.yaml"))

    @property
    def base_weights(self) -> str:
        return pretrained_path(str(self.get("model.base", "yolo26s.pt")))

    @property
    def weights(self) -> Path:
        return resolve(self.get("model.weights", "models/best.pt"))

    def active_weights(self) -> str:
        """자동 라벨링에 쓸 가중치: 학습된 게 있으면 그것, 없으면 출발 가중치(`model.base`)."""
        return str(self.weights) if self.weights.exists() else self.base_weights

    def check_base_weights(self, opening: str | None = None) -> None:
        """출발 가중치(`model.base`) 파일이 없고 Ultralytics 가 받아 올 이름도 아니면, 어느 설정을 고칠지 말하고 멈춘다(FileNotFoundError).

        **학습은 세트를 만들기 전에 부른다**(`trainer.train`·`wsl_train.train_cmd`) — 전에는 새 승인 이미지의 분할을 DB 에 쓰고 세트를
        다 만든 뒤에야 `No such file` 로 멈췄고, 그 글은 무엇을 고칠지도 말하지 않았다(2026-12-17 리뷰). 가중치를 여는 곳(자동 라벨링·
        예측 비교·자동 캡처)은 여는 파일을 `opening` 으로 넘긴다 — 운영 가중치를 여는 중이면 보지 않는다."""
        spec = self.base_weights
        if opening is not None and opening != spec:
            return
        # 받아 올 이름은 이름만·상대경로(`weights/yolo26m.pt`)일 때만 — 절대경로로 적은 파일이 없으면 이름이 공식 자산과 같아도 그 파일을
        # 뜻한 것이다(드라이브를 뺐거나 폴더를 옮겼다). 같은 이름의 COCO 모델을 거기에 받아 대신 쓰지 않는다
        if Path(spec).is_file() or (official_weights(spec) and not Path(spec).is_absolute()):
            return
        raise FileNotFoundError(
            f"출발 가중치 파일이 없습니다: {spec} — {self.path.name} 의 model.base 가 가리키는 파일입니다. 그 자리에 파일을 두거나, "
            "model.base 를 COCO 사전학습 weights/yolo26m.pt 로 바꾸세요(없으면 Ultralytics 가 받습니다). 검수 서버를 켜 두었으면 "
            "바꾼 뒤 다시 켜야 반영됩니다.")

    @property
    def class_map(self) -> dict[str, str]:
        """모델 클래스 이름 → 프로젝트 클래스 이름 — 새 프로젝트를 시작 모델에서 만들 때 이름을 바꿔 가져온 것만 (규칙은 classmap.py 머리말). 키가 없으면 {} — 예전처럼 이름이 같은 클래스만 잇는다. 모양이 틀리면 ValueError."""
        from .classmap import check_class_map

        return check_class_map(self.get("class_map"))

    @property
    def device(self) -> Any:
        """Ultralytics 에 넘길 장치. `auto` 면 CUDA → CPU 로 고른다(MPS 는 안 고른다 — devices.py, 2026-11-28). **키가 없으면 `auto`**
        (그 전에는 `0` — CUDA 없는 PC 에서 오류). 숫자·`cpu`·`cuda:1`·`mps` 는 적힌 그대로 넘긴다."""
        return resolve_device(self.get("model.device", AUTO))

    @property
    def imgsz(self) -> int:
        return int(self.get("model.imgsz", 640))

    @property
    def max_det(self) -> int:
        """자동 라벨링·예측 비교(P)·자동 캡처·넣기 도구가 한 장에 남길 최대 박스 수(`predict.max_det`, 없으면 MAX_DET).
        새 프로젝트의 project.yaml 은 서버를 켤 때 읽은 첫 프로젝트 설정의 값을 본떠 둔다(projects.py 머리말) — 그 뒤 config.yaml 을
        바꿔도 그 파일에는 닿지 않는다."""
        return int(self.get("predict.max_det", MAX_DET))
