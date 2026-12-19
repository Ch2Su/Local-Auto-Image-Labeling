"""학습된(또는 사전학습) YOLO 모델로 미라벨 이미지에 자동 라벨을 붙인다."""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import classmap, tiling
from .config import Config
from .scoring import image_uncertainty
from .store import Store, scored_boxes
from .yolo_io import Box

ProgressFn = Callable[[int, int, str], None]


@dataclass
class PredictReport:
    processed: int = 0
    boxes: int = 0
    empty_images: int = 0
    dropped_unknown_class: int = 0
    skipped_changed: int = 0     # 도는 동안 사람이 바꿔서(또는 클래스 목록이 줄어서) 그대로 둔 이미지 (store.apply_prediction)
    targets: int = 0             # 고른 대상 수 (store.predict_snapshot)
    weights: str = ""
    tiles: dict | None = None    # 타일 추론으로 돌렸으면 그 설정 (tiling.settings + 입력 크기 imgsz)
    imgsz: int = 0               # 이번에 쓴 통째 입력 크기 (predict.imgsz — 타일 모드의 조각 크기는 tiles["tile_imgsz"])
    tiled: int = 0               # 그중 실제로 타일을 더한 이미지(긴 변이 min_side 를 넘는 것)
    tile_checked: int = 0        # 타일 모드의 확대 확인: 원본에서 확대해 다시 본 조각 박스 (tiling.zoom_conf)
    tile_rejected: int = 0       # 그중 같은 자리 신뢰도가 verify_conf 미만이라 버린 것
    class_iou: float = 0.0       # 통째 모드의 차량 겹침 정리 기준 (tiling.plain_class_iou — 0 이면 끔)
    merged: int = 0              # 그 정리로 뺀 박스 (통째 모드만 센다 — 타일 모드는 tiling.detect 안에서 정리한다)
    kept_images: int = 0         # 자동 라벨링이 낸 것이 아닌(origin 이 auto 가 아닌) 박스가 있어 그것을 남기고 예측을 더한 이미지 (keep_human_boxes)
    kept_boxes: int = 0          # 그렇게 남긴 박스
    keep_dropped: int = 0        # 남긴 박스와 IoU predict.keep_iou 이상 겹쳐 더하지 않은 예측
    keep_iou: float = 0.0        # 그 기준
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"가중치       : {self.weights}" + (f" (입력 {self.imgsz})" if self.imgsz else ""),
            f"처리한 이미지 : {self.processed}장",
            f"생성된 박스   : {self.boxes}개 (검출 0인 이미지 {self.empty_images}장)",
        ]
        if self.tiles:
            t = self.tiles
            small = f"의 긴 변 {t['small_px']:g}px 미만 박스" if t.get("small_px") else ""
            lines.append(f"타일 추론     : 통째 + {t['grid']}×{t['grid']} 조각{small}(조각 입력 {t.get('tile_imgsz') or t.get('imgsz')},"
                         f" 겹침 {t['overlap']}) — 긴 변이 {t['min_side']}px 넘는 {self.tiled}장에 더했고 나머지는 통째만")
            if t.get("verify_px"):
                where = f"긴 변 {t['verify_min_side']}px 이상 이미지에서 " if t.get("verify_min_side") else ""
                lines.append(f"  확대 확인   : {where}조각이 낸 박스 {self.tile_checked}개를 원본에서 확대({t['verify_px']:g}px)해 다시 보고"
                             f" {self.tile_rejected}개를 뺐습니다(같은 자리 신뢰도 {t['verify_conf']:g} 미만 — predict.tiles.verify_px)")
        if self.merged:
            lines.append(
                f"  겹친 차량 박스 {self.merged}개를 뺐습니다: 같은 자리(IoU {self.class_iou} 이상)에 클래스만 다른 차량 박스 — "
                "신뢰도 높은 쪽만 남김(predict.class_iou)"
            )
        if self.kept_images:
            lines.append(
                f"  사람이 그린 박스 {self.kept_boxes}개를 {self.kept_images}장에서 그대로 두고 예측을 더했습니다 — 그 박스와"
                f" IoU {self.keep_iou:g} 이상 겹친 예측 {self.keep_dropped}개는 더하지 않음(predict.keep_iou)"
            )
        if self.skipped_changed:
            lines.append(
                f"  건너뛴 이미지 {self.skipped_changed}장: 자동 라벨링을 시작한 뒤 사람이 승인·휴지통·수정해서 "
                "(또는 다른 프로그램이 클래스를 지워서) 그대로 두었습니다"
            )
        if self.dropped_unknown_class:
            lines.append(
                f"  버린 검출 {self.dropped_unknown_class}개: "
                "모델 클래스명이 이 프로젝트의 클래스 목록에 없음"
            )
        if self.errors:
            lines.append(f"  오류 {len(self.errors)}건: {self.errors[:3]}")
        return "\n".join(lines)


def build_class_map(model_names: dict[int, str], our_classes: list[str],
                    aliases: dict[str, str] | None = None) -> dict[int, int]:
    """모델의 클래스 인덱스를 이 프로젝트의 클래스 인덱스로 이름 기준 매핑.

    학습을 마친 모델이면 이름이 그대로 일치한다. COCO 사전학습 가중치로
    콜드스타트하는 경우에는 이름이 겹치는 클래스만 살아남는다. 이름을 바꿔 가져온 클래스는
    프로젝트의 `class_map`(aliases — `Config.class_map`)으로 잇는다 (규칙은 classmap.py 머리말).
    """
    return classmap.build_class_map(model_names, our_classes, aliases)


def no_overlap_message(model_names, our_classes: list[str]) -> str:
    """모델과 프로젝트 클래스가 하나도 안 이어질 때의 안내."""
    shown = list(classmap.names_dict(model_names).values())[:10]
    return (f"모델 클래스({shown})와 프로젝트 클래스({our_classes[:10]})가 하나도 이어지지 않습니다 "
            "(이름이 같거나 config 의 class_map 으로 이은 것만 씁니다). 손 라벨로 먼저 '학습' 하거나, "
            "프로젝트 클래스를 가진 가중치를 쓰세요.")


def _iou_xywh(a: Box, b: Box) -> float:
    ax1, ay1, ax2, ay2 = a.cx - a.w / 2, a.cy - a.h / 2, a.cx + a.w / 2, a.cy + a.h / 2
    bx1, by1, bx2, by2 = b.cx - b.w / 2, b.cy - b.h / 2, b.cx + b.w / 2, b.cy + b.h / 2
    iw, ih = max(0.0, min(ax2, bx2) - max(ax1, bx1)), max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def _nms_merged(boxes: list[Box], merged: set[int], iou: float) -> list[Box]:
    """합쳐진 프로젝트 클래스(merged)끼리만 신뢰도 높은 순으로 IoU ≥ iou 인 것을 지운다. 다른 클래스는 그대로(차례도)."""
    order = sorted(range(len(boxes)), key=lambda i: -(boxes[i].conf or 0.0))
    kept: list[int] = []
    for i in order:
        b = boxes[i]
        if b.cls in merged and any(boxes[j].cls == b.cls and _iou_xywh(b, boxes[j]) >= iou for j in kept):
            continue
        kept.append(i)
    keep = set(kept)
    return [b for i, b in enumerate(boxes) if i in keep]


KEEP_IOU = 0.5   # predict.keep_iou 의 기본값


def require_detector(model, weights) -> None:
    """검출 모델이 아니면 멈춘다 (2026-12-19 3차 리뷰 P1-01). 새 프로젝트·시작 모델 바꾸기는 `classmap.read_model_info` 가 검출 모델만
    받지만, config.yaml 의 `model.weights` 를 손으로 적거나 `models/best.pt` 를 바꿔 넣으면 분류 모델도 여기까지 왔다 — 클래스 이름이
    겹치면(ImageNet 의 'pickup') 클래스 잇기도 지나가고, 결과의 `boxes=None` 을 '검출 0개' 로 읽어 있던 자동 박스를 지웠다.
    task 를 모르는 모델(시험의 가짜)은 지나가고, 박스가 없는 결과는 부르는 쪽이 오류로 센다."""
    task = getattr(model, "task", None)
    if task is not None and task != "detect":
        raise RuntimeError(f"{Path(str(weights)).name} 은 검출 모델이 아닙니다(task {task}) — 박스를 내지 않는 모델로 돌리면 있던 "
                           "자동 박스가 지워져 멈췄습니다. 설정의 model.weights(또는 models/best.pt)를 검출 모델로 바꾸세요.")


NO_BOXES = "모델이 박스를 내지 않았습니다(검출 모델이 아님) — 이 장은 그대로 둡니다"


def keep_iou_setting(cfg: Config) -> float:
    """`predict.keep_iou` — 사람 박스와 이만큼(IoU) 겹친 예측은 더하지 않는다. 0 초과 1 이하가 아니면 모델을 올리기 전에 멈춘다."""
    raw = cfg.get("predict.keep_iou", KEEP_IOU)
    try:
        v = float("nan") if isinstance(raw, bool) else float(raw)   # YAML true 가 1.0 으로 통과하지 않게(묶음 13)
    except (TypeError, ValueError):
        v = float("nan")
    if not 0.0 < v <= 1.0:
        raise ValueError(f"predict.keep_iou 는 0 초과 1 이하의 수여야 합니다(지금 {raw!r})")
    return v


def keep_human_boxes(current: list[Box], predicted: list[Box], iou: float) -> tuple[list[Box], list[Box], int]:
    """자동 라벨링이 쓸 박스 — 지금 박스 가운데 자동 라벨링이 낸 것이 아닌 것(origin 이 auto 가 아닌 것 — 사람이 그리거나 고친
    human, 시드 seed, AI Hub 단서 aihub, OWLv2 후보 owl)은 그대로 두고, 예측 가운데
    그 박스 어느 것과도 IoU 가 `iou` 미만인 것만 뒤에 더한다. (쓸 박스, 남긴 박스, 더하지 않은 예측 수) 를 돌려준다.

    2026-12-07 사용자 결정('1: keep + add'): 미라벨 이미지에 손으로 박스를 그려 둔 뒤 자동 라벨링을 돌리면 그 박스가 예측으로
    통째로 바뀌어 사라졌다 — 상태는 미라벨 그대로라 대상에 들고, 쓰기가 박스를 통째로 바꿨다. 겹침은 **클래스를 가리지 않는다** —
    사람 박스를 정답으로 보고, 같은 물체에 다른 클래스(차량끼리 등)로 낸 예측도 더하지 않는다. 지금 박스 가운데 origin 이 auto 인
    것(검수 대기를 다시 돌릴 때의 지난 예측)은 이번 예측으로 바뀐다 — 사람이 고친 박스는 화면이 origin 을 human 으로 바꾼다.
    """
    kept = [b for b in current if b.origin != "auto"]
    if not kept:
        return list(predicted), [], 0
    add = [p for p in predicted if all(_iou_xywh(p, k) < iou for k in kept)]
    return kept + add, kept, len(predicted) - len(add)


class AutoLabeler:
    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store
        self.weights = cfg.active_weights()
        self._model = None

    def _load(self):
        if self._model is None:
            from ultralytics import YOLO  # 임포트가 느려서 실제 사용 시점에 로드

            self.cfg.check_base_weights(self.weights)       # 아직 학습 전이면 출발 가중치로 돈다 — 그 파일이 없으면 무엇을 고칠지 말한다
            self._model = YOLO(self.weights)
        return self._model

    def run(
        self,
        image_ids: Iterable[int] | None = None,
        *,
        statuses: Iterable[str] | None = None,
        work_batch: int | None = None,
        progress: ProgressFn | None = None,
        tiles: bool = False,
    ) -> PredictReport:
        """미라벨(또는 지정한) 이미지에 추론을 돌려 pending 상태로 만든다.

        대상: image_ids 를 주면 그 이미지(statuses 를 주면 그중 그 상태인 것), 아니면 statuses(기본 미라벨)인 이미지 —
        work_batch 를 주면 그 작업 배치에서만. **고르기와 '시작 때 본 값' 뜨기는 한 읽기에서 한다**(`store.predict_snapshot`,
        2026-11-29 — 전에는 부르는 쪽이 대상 id 를 먼저 고르고 여기서 행을 다시 읽어, 그 사이 승인한 이미지를 덮었다).

        **시작할 때 본 뒤로 사람이 손댄 이미지는 덮지 않는다**. 시작 때의 (상태, 편집 버전)을 떠 두고,
        쓸 때 `store.apply_prediction` 이 같은 트랜잭션에서 다시 견준다 — 예전에는 도는 동안 승인·휴지통·직접 수정한
        이미지가 예측 박스와 '검수 대기' 로 되돌아갔다. 건너뛴 수는 진행 로그와 report.skipped_changed 에 남는다.

        **시작 전에 있던 박스 가운데 자동 라벨링이 낸 것이 아닌 것(origin 이 auto 가 아닌 것 — human·seed·aihub·owl)은 남기고, 그것과 겹치지 않는 예측만 더한다**(`keep_human_boxes`,
        `predict.keep_iou` 0.5 — 2026-12-07 사용자 결정. 예전에는 미라벨 이미지에 손으로 그린 박스가 예측으로 통째로 바뀌었다).

        tiles=True 면 타일 추론(`tiling.detect` — 통째 + 긴 변이 큰 이미지에 K×K 조각, 2026-11-10 선택지)으로 돈다. 12-02 부터
        조각에서는 작은 박스(긴 변 predict.tiles.small_px 32 미만)만 받는다 — 놓침이 줄고 큰 물체는 통째 그대로지만 헛 박스가 조금
        늘고 GPU 시간이 약 2.7배라 기본은 통째다(tiling 머리말·docs/experiments.md '통째 1280 + 작은 박스만 타일'). 같은 날부터
        조각이 낸 박스는 원본에서 확대해 다시 보고 거기서 안 보이면 버린다(predict.tiles.verify_px — 뺀 수는 report.tile_rejected).
        12-12 부터 그 확인은 긴 변이 predict.tiles.verify_min_side(3000) 이상인 이미지에만 건다(tiling 머리말).

        통째에서도 차량 클래스끼리는 클래스가 달라도 `predict.class_iou`(0.6) 이상 겹치면 신뢰도 높은 박스만 남긴다
        (2026-11-20 사용자 결정 — `tiling.cross_class_keep`, 뺀 수는 report.merged). 타일 모드는 detect 안에서
        `predict.tiles.class_iou` 로 같은 일을 한다.
        """
        report = PredictReport(weights=self.weights)
        tile_cfg = tiling.settings(self.cfg) if tiles else None
        # 추론 해상도는 학습 해상도와 달라도 된다 — 지정하지 않으면 학습과 같은 값. 통째는 2026-12-02 부터 1280(사용자 결정 —
        # config.yaml 의 predict.imgsz 주석). 타일 모드도 통째 성분은 이 값이고, 조각만 predict.tiles.imgsz 로 돈다(tiling.tile_imgsz —
        # 같은 날 '통째 + 작은 박스만' 으로 바꾸며, 그 전에는 타일 모드 전체가 tiles.imgsz 640 이었다)
        imgsz = int(self.cfg.get("predict.imgsz") or self.cfg.imgsz)
        tile_sz = tiling.tile_imgsz(self.cfg, imgsz) if tile_cfg else None
        report.tiles = {**tile_cfg, "imgsz": imgsz, "tile_imgsz": tile_sz} if tile_cfg else None
        report.imgsz = imgsz
        # 설정이 틀렸으면 대상을 고르거나 모델을 올리기 전에 멈춘다(tiling.settings 와 같이)
        class_iou = 0.0 if tile_cfg else tiling.plain_class_iou(self.cfg)
        report.class_iou = class_iou
        keep_iou = keep_iou_setting(self.cfg)
        report.keep_iou = keep_iou

        # 시작 때의 행. 모델을 올리는 몇 초 사이에 사람이 바꾼 것도 놓치지 않게 대상을 고르는 같은 읽기에서 뜬다.
        want = tuple(statuses) if statuses is not None else (("unlabeled",) if image_ids is None else None)
        snap = self.store.predict_snapshot(statuses=want, work_batch=work_batch,
                                           ids=None if image_ids is None else list(image_ids))
        rows = {r["id"]: r for r in snap}
        targets = [r["id"] for r in snap]
        report.targets = len(targets)
        if work_batch is not None:
            print(f"작업 배치 {work_batch}: 대상 {len(targets)}장 ({'·'.join(want or ())})", flush=True)
        if not targets:
            return report

        our_classes = self.store.get_classes()
        if not our_classes:
            raise RuntimeError(
                "클래스 목록이 비어 있습니다. config 의 classes 또는 "
                f"{self.cfg.classes_txt} 를 채우고 'scan'을 먼저 실행하세요."
            )

        aliases = self.cfg.class_map           # 틀린 class_map 이면 모델을 올리기 전에 멈춘다
        model = self._load()
        require_detector(model, self.weights)
        # 모델 출력 번호 → 프로젝트 클래스 번호. **이번에 올린 모델의 names 로 그때 잇는다** — 가중치가 바뀌어도 옛 번호를 쓰지 않는다
        cmap = build_class_map(model.names, our_classes, aliases)
        if not cmap:
            raise RuntimeError(no_overlap_message(model.names, our_classes))
        # 이은 번호의 이름 — 쓸 때 apply_prediction 이 같은 트랜잭션에서 견준다(다른 프로세스가 맨 끝 클래스를 지우고 같은 번호로
        # 새 클래스를 더했으면 번호만으로는 그 새 클래스로 들어갔다)
        class_names = dict(enumerate(our_classes))
        n_model = len(classmap.names_dict(model.names))
        keep_ids = sorted(cmap) if len(cmap) < n_model else None        # 모델 클래스를 다 쓰면 거르지 않는다(None)
        merged = {p for p, n in Counter(cmap.values()).items() if n > 1}  # 모델 클래스 여럿이 합쳐진 프로젝트 클래스

        low = float(self.cfg.get("review.low_band", 0.30))
        high = float(self.cfg.get("review.high_band", 0.80))
        empty_score = float(self.cfg.get("review.empty_score", 0.60))
        conf = float(self.cfg.get("predict.conf", 0.25))
        iou = float(self.cfg.get("predict.iou", 0.6))
        max_det = self.cfg.max_det
        version = Path(self.weights).name

        imread = None
        tile_stats: dict = {}      # tiling.detect 가 더해 주는 확대 확인의 수(checked·rejected)
        if tile_cfg:
            import numpy as np
            from ultralytics.utils.patches import imread   # Ultralytics 가 경로로 읽을 때와 같은 함수(같은 방향)

            t = tile_cfg
            print(f"타일 추론: 통째(입력 {imgsz}) + {t['grid']}×{t['grid']} 조각(입력 {tile_sz}, 겹침 {t['overlap']}, 조각↔통째 NMS"
                  f" {t['cross_iou']})" + (f" — 조각에서는 긴 변 {t['small_px']:g}px(통째 입력 기준) 미만 박스만" if t["small_px"] > 0
                                           else " — 조각 박스 전부")
                  + (f" · 조각이 낸 박스는 원본에서 확대({t['verify_px']:g}px)해 다시 보고 신뢰도 {t['verify_conf']:g} 미만이면 버린다"
                     + (f"(긴 변 {t['verify_min_side']}px 이상 이미지만)" if t["verify_min_side"] > 0 else "")
                     if t["verify_px"] > 0 else "")
                  + f" · 긴 변이 {t['min_side']}px 넘는 이미지에만 조각을 더한다"
                  + (f" · 차량끼리는 클래스가 달라도 IoU {t['class_iou']} 이상이면 하나만" if t["class_iou"] > 0 else ""),
                  flush=True)
            version += (f"+tiles{t['grid']}" + (f"s{t['small_px']:g}" if t["small_px"] > 0 else "")
                        + (f"v{t['verify_px']:g}" + (f"m{t['verify_min_side']}" if t["verify_min_side"] > 0 else "")
                           if t["verify_px"] > 0 else ""))
        # 통째의 차량 겹침 정리에 쓸 묶음 — 프로젝트 클래스로 옮겨지는 모델 번호 가운데, 옮겨 갈 **프로젝트 클래스 이름**이
        # tiling.VEHICLES 에 드는 것. 옮겨지지 않는 번호는 넣지 않는다: 아래에서 버려질(dropped_unknown_class) 박스가 남을 박스를
        # 지우지 않게. 이름을 바꿔 가져온 클래스(class_map — 예: pickup truck → pickup)도 프로젝트 이름으로 본다
        # 타일 모드의 차량 겹침 정리(tiling.detect 안)에도 같은 이름표를 준다 (전에는 타일 쪽만
        # 모델의 차량 클래스를 전부 묶어, 저장 단계에서 버려질 박스가 같은 자리의 남을 박스를 먼저 지울 수 있었다)
        mapped_names = classmap.mapped_names(cmap, our_classes)
        group = tiling.vehicle_ids(mapped_names) if class_iou > 0 else frozenset()
        if group:
            print(f"차량 겹침 정리: 차량 클래스끼리는 클래스가 달라도 IoU {class_iou} 이상 겹치면 신뢰도 높은 하나만 남긴다"
                  " (predict.class_iou)", flush=True)

        total = len(targets)
        if total:
            import numpy as np

            # 빈 이미지로 예열한다 — 첫 추론은 CUDA 초기화로 길어지는데 그 안에서 NMS 가 시간 제한을 넘기면 Ultralytics 가 검출을
            # 도중에 자르고 경고만 낸다(LiveDetector·test_tiles 와 같은 이유 — 타일은 성분마다 낮은 기준 RAW_* 로 원검출을 받아 더
            # 걸린다). 전에는 타일 모드만 예열해 통째 자동 라벨링의 첫 장이 잘릴 수 있었다(2026-12-12 리뷰)
            model.predict(np.zeros((64, 64, 3), np.uint8), imgsz=imgsz, device=self.cfg.device, verbose=False)

        def changed(path: Path) -> None:
            report.skipped_changed += 1
            print(f"\n[건너뜀] {path.name}: 자동 라벨링을 시작한 뒤 바뀌어서(승인·휴지통·수정 — 또는 다른 프로그램이 클래스를 "
                  "지웠거나 그 번호에 다른 클래스를 더했다, store.apply_prediction) 그대로 둡니다.",
                  flush=True)

        for n, image_id in enumerate(targets, 1):
            row = rows[image_id]
            expect = (row["status"], int(row["rev"]))
            path = Path(row["path"])
            if progress:
                progress(n, total, path.name)
            # 추론 전에 한 번 본다 — 이미 바뀐 이미지에 GPU 를 쓰지 않고, 정리(tidy)로 옮겨진 승인 이미지를
            # '파일 없음' 오류로 세지 않게. 덮을지 말지는 아래 apply_prediction 이 쓰기와 함께 다시 정한다.
            now = self.store.get_image(image_id)
            if now is None or (now["status"], int(now["rev"])) != expect:
                changed(path)            # 지워졌거나(휴지통 비우기) 바뀌었다
                continue
            if not path.exists():
                report.errors.append(f"파일 없음: {path}")
                continue
            # 검출: (cx, cy, w, h 정규화, 모델 클래스, 신뢰도) 목록
            try:
                if tile_cfg:
                    img = imread(str(path))
                    if img is None:
                        report.errors.append(f"{path.name}: 그림을 읽지 못함")
                        continue
                    det, used = tiling.detect(model, img, imgsz=imgsz, device=self.cfg.device, conf=conf, iou=iou,
                                              max_det=max_det, names=mapped_names, tile_imgsz=tile_sz, stats=tile_stats,
                                              classes=keep_ids, **tile_cfg)
                    ih, iw = img.shape[:2]
                    found = [((x1 + x2) / 2 / iw, (y1 + y2) / 2 / ih, (x2 - x1) / iw, (y2 - y1) / ih, c, cf)
                             for x1, y1, x2, y2, cf, c, *_ in det.tolist()]
                    report.tiled += int(used)
                    report.tile_checked = tile_stats.get("checked", 0)
                    report.tile_rejected = tile_stats.get("rejected", 0)
                else:
                    # 프로젝트로 옮겨지지 않는 모델 클래스는 NMS·max_det 전에 거른다 — COCO·O365 처럼 클래스가 많은 모델에서 버릴
                    # 클래스가 max_det 를 먼저 채워 정작 고른 클래스의 검출이 잘렸다
                    results = list(model.predict(source=str(path), conf=conf, iou=iou, max_det=max_det, imgsz=imgsz,
                                                 device=self.cfg.device, verbose=False, classes=keep_ids))
                    # 그림을 못 읽으면 Ultralytics 는 예외 없이 결과를 **하나도 안 준다**(8.4.228 — 'Image Read Error' 만 찍는다).
                    # 그것은 '검출 0개'(결과 하나·박스 0개)가 아니다 — 전에는 같은 것으로 보아 있던 자동 박스를 지우고 검수 대기로
                    # 넘겼다(2026-12-18 외부 리뷰 P1-02). 위의 타일 길과 같이 오류로 세고 그 장은 그대로 둔다
                    if len(results) != 1:
                        report.errors.append(f"{path.name}: 그림을 읽지 못함")
                        continue
                    if results[0].boxes is None:     # 분류 모델 등 — '검출 0개' 로 읽으면 자동 박스를 지운다(require_detector)
                        report.errors.append(f"{path.name}: {NO_BOXES}")
                        continue
                    found = []
                    for res in results:
                        cls_l, conf_l = res.boxes.cls.tolist(), res.boxes.conf.tolist()
                        keep = tiling.cross_class_keep(res.boxes.xyxy.tolist(), conf_l, cls_l, group, class_iou)
                        report.merged += int(len(keep) - keep.sum())
                        found += [(cx, cy, w, h, c, cf)
                                  for (cx, cy, w, h), c, cf, k in zip(res.boxes.xywhn.tolist(), cls_l, conf_l, keep) if k]
            except Exception as exc:
                report.errors.append(f"{path.name}: {exc}")
                continue

            boxes: list[Box] = []
            for cx, cy, w, h, c, cf in found:
                mapped = cmap.get(int(c))
                if mapped is None:
                    report.dropped_unknown_class += 1
                    continue
                box = Box(mapped, cx, cy, w, h, float(cf), "auto").clamped()
                if box.is_valid():
                    boxes.append(box)
            if merged:
                # 모델 클래스 여럿이 한 프로젝트 클래스로 합쳐졌다 — NMS 는 모델 클래스마다라 같은 물체에 두 박스가 남는다. 합친
                # 클래스끼리 한 번 더 지운다
                before = len(boxes)
                boxes = _nms_merged(boxes, merged, iou)
                report.merged += before - len(boxes)

            # 사람이 그린 박스는 남기고 겹치지 않는 예측만 더한다(keep_human_boxes). 지금 박스를 여기서 따로 읽어도 되는 것은 아래
            # apply_prediction 이 같은 트랜잭션에서 (상태, 편집 버전)을 시작 때 본 값과 견주기 때문이다 — 박스가 바뀌면 rev 가 오르니,
            # 그 사이 바뀐 박스로 합친 결과는 쓰이지 않고 '바뀐 장' 으로 건너뛴다
            final, kept, dropped = keep_human_boxes(self.store.get_boxes(image_id), boxes, keep_iou)
            # 우선순위는 쓸 박스 가운데 가릴 영역이 학습에서 빼지 않는 것으로(store.scored_boxes — 영역도 rev 를 올리니 위와 같은 이유로
            # 따로 읽어도 된다). 예측이 모두 사람 박스에 겹쳐 빠지면 conf 가 없는 박스뿐이라 0(볼 필요 낮음, scoring)
            score = image_uncertainty(
                [b.conf for b in scored_boxes(final, self.store.get_masks(image_id))],
                low=low, high=high, empty=empty_score
            )
            if not self.store.apply_prediction(
                image_id, final, expect=expect, uncertainty=score,
                model_version=version, class_names=class_names,
            ):
                changed(path)            # 추론하는 사이에 사람이 바꿨다
                continue

            report.processed += 1
            report.boxes += len(final) - len(kept)
            if kept:
                report.kept_images += 1
                report.kept_boxes += len(kept)
                report.keep_dropped += dropped
            if not boxes:
                report.empty_images += 1

        return report


# 프로세스에 올라와 있는 '예측 비교' 모델 하나. 프로젝트 탭마다 LiveDetector 가 있어도
# 메모리에는 하나만 둔다 (segmenter._active 와 같은 이유).
_live_active: "LiveDetector | None" = None
# 모든 LiveDetector 가 함께 쥐는 잠금 (segmenter._SAM_LOCK 과 같은 이유: 탭마다 잠금이 따로면 두 탭이
# 동시에 처음 P 를 눌렀을 때 모델이 둘 올라갔다). 다른 탭 것은 같은 잠금 아래서 바로 내린다.
_LIVE_LOCK = threading.Lock()


class LiveDetector:
    """검수 UI 의 '예측 비교'(P) — 지금 보는 이미지 한 장에 운영 가중치를 돌린다.

    자동 라벨링과 같은 가중치·해상도·NMS 를 쓰지만 **DB 에는 쓰지 않는다.** 라벨과 어긋나는
    곳을 고르는 비교는 브라우저가 한다(app.js `computeFindings`) — 사람이 박스를 고칠 때마다
    모델을 다시 돌리지 않아도 되게. 자동 라벨링의 차량 겹침 정리(`predict.class_iou`, 2026-11-20)는
    걸지 않는다 — 모델이 낸 그대로 견준다(같은 차에 car·responder 가 겹쳐 나오면 둘 다 보인다).

    - 다른 프로젝트에서 학습·자동 라벨링이 GPU 를 쓰는 중이면 **CPU 로** 돈다(`jobs.gpu_busy`).
      Ultralytics 는 첫 추론 때 장치를 정하고 바꾸지 않으므로, 장치가 바뀌면 다시 올린다.
    - 가중치 파일이 바뀌면(학습이 끝나 best.pt 가 교체되면) 다시 올린다.
    - 학습을 시작할 때 `release()` 로 내린다 (SAM 과 같다).
    """

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._model = None
        self._key: tuple | None = None
        self._lock = _LIVE_LOCK                      # 모든 탭이 같은 잠금 (위 `_LIVE_LOCK`)

    def _load(self, device):
        global _live_active
        w = self.cfg.active_weights()
        p = Path(w)
        key = (w, p.stat().st_mtime if p.exists() else 0.0, str(device))
        if self._model is None or self._key != key:
            if _live_active is not None and _live_active is not self:
                _live_active._model = _live_active._key = None   # 같은 잠금을 이미 쥐고 있다 — release() 를 부르면 멈춘다
                _live_active = None
            import numpy as np
            from ultralytics import YOLO

            self._model = None
            self.cfg.check_base_weights(w)
            model = YOLO(w)
            require_detector(model, w)
            # 빈 이미지로 한 번 예열한다. 첫 추론은 CUDA 초기화로 10초 넘게 걸리는데, 그 안에서
            # NMS 가 시간 제한(약 2초)을 넘기면 Ultralytics 가 **검출을 도중에 자르고** 경고만
            # 낸다(2026-09-23 시험에서 'NMS time limit exceeded' 를 봤다). 실제 이미지는 예열 뒤에.
            model.predict(np.zeros((64, 64, 3), dtype=np.uint8), device=device, verbose=False)
            self._model = model
            self._key = key
        _live_active = self
        return self._model

    def release(self) -> None:
        global _live_active
        with self._lock:
            if _live_active is self:
                _live_active = None
            self._model = None
            self._key = None
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:
            pass

    def predict(self, path: Path, classes: list[str]) -> dict:
        """이미지 한 장의 예측. 좌표는 라벨과 같은 정규화 (cx, cy, w, h) — EXIF 회전을 적용한 화면 기준."""
        from .jobs import gpu_busy

        with self._lock:
            # 장치는 잠금을 쥔 뒤에 정한다. 밖에서 정하면 앞 요청을 기다리는 사이 학습이 시작돼
            # free_gpu() 가 모델을 내려도, 깨어난 요청이 예전 판단대로 GPU 에 다시 올렸다.
            device = "cpu" if gpu_busy() else self.cfg.device
            model = self._load(device)
            names = classmap.names_dict(model.names)   # 목록 꼴 names 도(dict() 는 목록에서 멈췄다)
            cmap = build_class_map(names, classes, self.cfg.class_map)
            # 자동 라벨링(AutoLabeler.run)과 같은 두 정리 — 프로젝트로 옮겨지지 않는 모델 클래스는 NMS·max_det 전에 거르고(keep_ids),
            # 모델 클래스 여럿이 합쳐진 프로젝트 클래스는 한 번 더 지운다(_nms_merged). 전에는 둘 다 없어 P 가 자동 라벨링이 내지 않을
            # 박스(합친 클래스의 같은 물체 두 박스)를 보였다(2026-12-09 Gemini 묶음 15 P3). 차량 겹침 정리는 P 에 걸지 않는다(그대로)
            keep_ids = sorted(cmap) if cmap and len(cmap) < len(names) else None   # 하나도 안 이어지면 거르지 않는다(아래서 다 버린다)
            merged = {p for p, n in Counter(cmap.values()).items() if n > 1}
            iou = float(self.cfg.get("predict.iou", 0.6))
            t0 = time.perf_counter()
            results = list(model.predict(
                source=str(path),
                conf=float(self.cfg.get("predict.conf", 0.25)),
                iou=iou,
                max_det=self.cfg.max_det,
                imgsz=int(self.cfg.get("predict.imgsz") or self.cfg.imgsz),
                device=device,
                verbose=False,
                classes=keep_ids,
            ))
            if not results:             # 못 읽는 그림은 예외 없이 빈 결과다(AutoLabeler.run 의 같은 자리)
                raise RuntimeError(f"그림을 읽지 못했습니다: {path.name}")
            res = results[0]
            if res.boxes is None:
                raise RuntimeError(f"{path.name}: {NO_BOXES}")
            ms = (time.perf_counter() - t0) * 1000
            weights = Path(self._key[0]).name

        found: list[Box] = []
        for (cx, cy, w, h), c, cf in zip(res.boxes.xywhn.tolist(), res.boxes.cls.tolist(),
                                          res.boxes.conf.tolist()):
            mapped = cmap.get(int(c))
            if mapped is None:
                continue
            b = Box(mapped, cx, cy, w, h, float(cf), "auto").clamped()
            if b.is_valid():
                found.append(b)
        if merged:
            found = _nms_merged(found, merged, iou)
        preds = [{"cls": b.cls, "cx": b.cx, "cy": b.cy, "w": b.w, "h": b.h, "conf": round(b.conf, 4)} for b in found]
        preds.sort(key=lambda p: -p["conf"])
        known = sorted(set(cmap.values()))
        return {
            "weights": weights,
            "device": str(device),
            "ms": round(ms, 1),
            # 이 모델이 아는 프로젝트 클래스. 모르는 클래스의 라벨은 비교하지 않는다
            # (예: visible-3 은 pickup 을 모른다 — 그 라벨을 '모델이 못 봄' 으로 띄우면 잡음이다).
            "model_classes": known,
            "unknown_classes": [c for i, c in enumerate(classes) if i not in known],
            "preds": preds,
        }
