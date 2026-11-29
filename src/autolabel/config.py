"""config.yaml 로딩과 경로 해석."""

from __future__ import annotations

import os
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


def inside(path: str | Path, roots: list[Path]) -> bool:
    """path 가 roots 가운데 하나의 아래(또는 그 자리)인가 — 둘 다 링크·`..` 를 푼 자리로 견준다(DB 폴더 안의 링크가 밖을
    가리키면 밖이다). 대소문자는 OS 대로(`normcase`). 풀 수 없는 경로면 False. `Config.image_roots` 와 함께 쓴다."""
    try:
        p = os.path.normcase(str(Path(path).resolve()))
    except (OSError, RuntimeError, ValueError):
        return False
    for r in roots:
        try:
            rr = os.path.normcase(str(Path(r).resolve()))
        except (OSError, RuntimeError, ValueError):
            continue
        if p == rr or p.startswith(rr.rstrip(os.sep) + os.sep):
            return True
    return False


def pretrained_path(spec: str) -> str:
    """사전학습 가중치(yolo26s.pt, sam2.1_t.pt ...) 를 실제로 쓸 경로로 바꾼다.

    Ultralytics 는 `yolo26s.pt` 처럼 이름만 주면 **실행한 폴더**에서 찾고, 없으면 거기에
    받아 둔다. 그래서 실행 위치에 따라 프로젝트 루트에 가중치가 흩어졌고, WSL 학습은
    `/mnt/e/.../yolo26s.pt` 를 우연히 찾아 쓰고 있었다. 여기 한 곳에서 정한다.

      1) 프로젝트 기준 경로로 있으면 그것   (config 에 `weights/yolo26s.pt` 로 적은 경우)
      2) 이름만 적었으면 `weights/<이름>`   (옛 설정도 그대로 동작하게)
      3) 둘 다 없으면 받은 문자열 그대로    (Ultralytics 가 그 경로로 받아 온다)
    """
    p = resolve(spec)
    if p.exists():
        return str(p)
    w = ROOT / "weights" / Path(spec).name
    if w.exists():
        return str(w)
    return spec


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
        다른 PC·사람에게서 받은 DB 의 `images.path` 가 아무 절대경로나 가리킬 수 있어서다(2026-11-29, GPT-6.2 Astra 리뷰)."""
        roots = [self.db.parent, self.unlabeled, self.labeled, self.seed_images]
        coco = self.seed_coco
        if coco is not None:
            roots.append(coco.parent if coco.suffix.lower() == ".json" else coco)
        return roots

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
        """자동 라벨링에 쓸 가중치: 학습된 게 있으면 그것, 없으면 사전학습."""
        return str(self.weights) if self.weights.exists() else self.base_weights

    @property
    def class_map(self) -> dict[str, str]:
        """모델 클래스 이름 → 프로젝트 클래스 이름 — 새 프로젝트를 시작 모델에서 만들 때 이름을 바꿔 가져온 것만 (2026-11-29,
        규칙은 classmap.py 머리말). 키가 없으면 {} — 예전처럼 이름이 같은 클래스만 잇는다. 모양이 틀리면 ValueError."""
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
