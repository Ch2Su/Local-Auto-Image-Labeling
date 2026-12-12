"""타일 추론(SAHI 식) — 통째 추론에 K×K 타일 추론을 더해 작은 객체를 더 잡는다.

측정(`tools/test_tiles.py`, 2026-11-03 — docs/experiments-old.md '타일 추론')과 운영(자동 라벨링의 '타일' 선택지 —
`AutoLabeler.run(tiles=True)`, 웹 UI '자동 라벨링 (타일)', `labeler.py label --tiles`, 2026-11-10)이 **이 모듈을 함께 쓴다**
— 같은 코드라야 잰 것과 같은 결과가 나온다. 함수는 test_tiles.py 에 있던 것을 그대로 옮겼다.

**운영 조합(`detect`)은 측정에서 고른 것이다**(변형 `g2+full:big`, `--cross-iou 0.3`):
- 통째 1번 + 긴 변이 `min_side`(800px)를 넘는 이미지에만 2×2 타일(겹침 20%)을 더해 각각 imgsz 로 추론한다.
- 타일 안쪽 경계에 닿아 잘린 박스는 버린다 — 이웃 타일이나 통째 추론이 온전한 박스를 낸다(안 버리면 FP 5배·mAP −0.06).
- 합치기는 신뢰도 순 클래스별 NMS 인데, 같은 성분끼리(통째끼리·타일끼리)는 predict.iou(0.6), **타일↔통째 사이에만**
  cross_iou(0.3) — 통째 추론 안의 겹친 정상 객체는 그대로 두고 타일이 같은 객체를 다시 낸 중복만 지운다(`merge_cross`).
- **차량 클래스끼리는 클래스가 달라도 class_iou(0.6) 이상 겹치면 신뢰도 높은 쪽만 남긴다 (2026-11-17 사용자 요청).** 클래스별
  NMS 라서 통째가 car, 타일이 truck 이라고 낸 같은 차가 둘 다 남았다 — 그날 DB 에서 타일로 라벨링한 172장 가운데 64장에
  다른 클래스끼리 IoU 0.5 넘게 겹친 박스가 있었고 132쌍 중 127쌍이 차량끼리였다(통째로 라벨링한 46장은 4장). 사람과 탈것
  (person–motorcycle·bicycle)은 실제로 겹치는 정상 라벨이라 묶지 않는다 — `VEHICLES` 에 든 이름끼리만 본다. 남는 쪽의
  클래스가 맞다는 보장은 없다(겹침만 없앤다). 위 측정(11-03)은 이 규칙이 없던 때의 것이고, 측정 도구에서는
  `test_tiles.py --class-iou` 를 줄 때만 운영 지표(conf 0.25 쪽)에 건다 — mAP 쪽은 낮은 신뢰도의 다른 클래스 추측도 세므로 걸지 않는다.
- **통째 자동 라벨링도 같은 차량 규칙으로 정리한다 (2026-11-20 사용자 결정 — `cross_class_keep`, `predict.class_iou`).** 새 풀
  프레임 평가 175장에서 통째도 같은 차에 car·responder 처럼 클래스만 다른 박스를 겹쳐 냈다(운영 가중치 중복 42개 → 정리하면
  10개, 찾음·클래스까지 그대로 — docs/experiments.md '타일 모드로 중복이 얼마나 주는지'). 줄인 몫은 전부 이 클래스를 넘는
  병합이라(그 측정에서 같은 클래스 NMS 는 아무것도 지우지 않았다), 통째에는 차량 규칙만 걸고 모델이 낸 같은 클래스 박스는
  그대로 둔다. 예측 비교(P)·label_qa 는 걸지 않는다(모델이 낸 그대로 견준다).
- 그 측정(옛 CCTV test 793장, visible-3)에서 통째 대비 F1 같음(0.890), 재현율 +1.8pt, FP +22%, mAP50-95 +0.035, GPU 추론
  시간 약 2배(긴 변 800px 넘는 이미지만). 이득은 대부분 아주 작은(640 환산 16px 미만) 객체에서 나오고, 늘어난 FP 는 라벨
  누락보다 진짜 오검출(신호등·기둥·도로 글씨 등)이 많았다 — 그래서 기본 자동 라벨링은 통째 그대로이고 이것은 고르는 선택지다.
- 성분마다 원검출을 낮은 기준(RAW_* — 측정의 mAP 조건과 같다)으로 받아 합친 **뒤에** 운영 기준(conf·max_det)으로 거른다.
  보통 자동 라벨링(통째, `model.predict(conf=0.25)`)과 길이 달라, 타일을 안 쓰는 작은 이미지도 이론상 조금 다를 수 있다 —
  11-10 운영 m 으로 작은 이미지 6장을 견주니 박스·클래스는 같고 좌표·신뢰도만 1e-7 아래(부동소수 반올림)로 달랐다.
- 11-10 운영 m(8클래스) CPU 확인: 보관 DB 사본의 CCTV test 큰 이미지 40장(사람 박스 316)에서 통째 → 타일이 재현율 0.921 →
  0.943, 오검출 24 → 29, 640 환산 16px 미만 30/39 → 34/39, 시간 0.48 → 1.62초/장(CPU — GPU 로는 측정에서 약 2배).

**2026-12-02 부터 타일 모드는 '통째 1280 + 조각의 작은 박스만' 이다 (사용자 결정 '문턱 32').** 통째를 1280 으로 올리자 옛 타일 모드
(통째 성분·조각 모두 640, 조각 박스 전부)는 풀 프레임 291장(5-fold val 합)에서 찾음이 통째 1280 과 같고(+8 · −1) 헛 박스만 2.3–2.5배였다
— 통째 1280 이 이미 찾는 것을 조각이 다시 내고, 큰 물체에는 조각이 잘린·어긋난 박스를 더한다(사용자 '큰 객체에선 오히려 악효과').
이미지마다 어느 쪽이 나은지는 정답 없이 못 고르니 **박스 크기로 맡긴다**:
- 통째 성분은 `predict.imgsz`(1280), 조각은 `predict.tiles.imgsz`(1280 — 조각을 키워야 작은 것이 보인다. 640 이면 같은 문턱에서
  늘어나는 찾음이 1/3–1/2).
- 조각이 낸 박스는 **긴 변이 `small_px`(32) 미만인 것만** 받는다 — 길이는 통째 입력 크기 기준(이미지 긴 변을 predict.imgsz 로 줄였을
  때의 px). 통째 박스는 크기와 무관하게 다 받는다. 그다음 합치기는 위와 같다(조각 먼저, merge_cross).
- 측정(`runs/tile_size_1202/tile_size_eval.py`, docs/experiments.md '통째 1280 + 작은 박스만 타일'): 운영 m 찾음 1,601 → 1,648, 헛 박스
  122 → 156 / COCO 출발 fold 모델 1,568 → 1,600, 124 → 162. 64px 이상의 찾음·헛 박스는 통째와 같다. 늘어난 찾음은 32px 미만(대부분
  person·car). 시간은 통째의 약 2.7배(GPU 장당 40 → 약 110ms). 문턱 64 는 찾음이 20개쯤 더 많고 헛 박스도 그만큼 더 붙었다.
- `small_px: 0` 이면 문턱 없이 조각 박스를 전부 받는다(옛 타일 모드의 합치기 — 옛 측정을 그대로 다시 하려면 통째 성분도
  640 이어야 하니 predict.imgsz·tiles.imgsz 를 둘 다 640 으로).

**조각이 낸 박스는 저장 전에 원본 해상도로 확대해 다시 본다 (2026-12-02 사용자 결정 '조각 박스만 확인' — `zoom_conf`,
`predict.tiles.verify_px` 64 · `verify_conf` 0.25).** 사용자 카메라 사진(5760px)에서 새 타일 모드가 벽·땅의 얼룩과 야간 노이즈를
person 으로 냈다(승인 사진 35장: 통째 1280 보다 찾음 +4 에 헛 박스 +12). 까닭은 조각의 배율이다 — 5760px 사진의 2×2 조각은 한 변이
3200px 라 1280 입력으로 2.5배 **줄어들어**(CCTV 1920px 은 1067px → 1.2배 확대), 원본 20–35px 얼룩이 10px 남짓이 되고 먼 사람과
구별되지 않는다. 사진에는 가를 픽셀이 있는데 조각이 버린 것이라, 그 픽셀로 한 번 더 묻는다:
- 조각이 낸 박스(잘리지 않고 · 문턱을 지나고 · conf 가 운영 기준 이상)마다 둘레를 **원본에서** 정사각형으로 잘라, 박스 긴 변이
  `VERIFY_IMGSZ`(640) 입력의 `verify_px`(64)가 되게 넣는다. 같은 자리(IoU ≥ `VERIFY_IOU` 0.3, 클래스 무관)의 최고 신뢰도가
  `verify_conf`(0.25) 미만이면 그 조각 박스를 버린다. 좌표·신뢰도·클래스는 조각이 낸 그대로 둔다(확인은 버릴지만 정한다).
- **통째가 낸 박스에는 걸지 않는다** — 1280 으로 학습한 모델은 통째의 작은 진짜를 35개 버렸다(1,547 → 1,512). 그래서 통째도 같은
  얼룩을 낸 자리(그 야간 사진의 person 0.47 · motorcycle 0.31)는 남는다 — 보통 자동 라벨링과 같은 박스다.
- 측정(`runs/tile_size_1202/photos_variants.py`, 찾음 · 헛 박스 — 통째 1280 → 확인 없는 타일 → 확인): 5-fold val 의 2560px 이하
  287장 운영 m 1,580·121 → 1,621·154 → 1,616·132 / 1280 학습 fold 모델 1,547·118 → 1,577·159 → 1,568·122 / 승인 카메라 사진 35장
  65·9 → 69·21 → 69·13. 확대했을 때 진짜의 신뢰도 중앙값은 0.85–0.88, 가짜는 0.01–0.09. 장당 40–60ms 가 더 든다.
- 확대 크기 128px 은 1280 학습 모델에서 진짜를 많이 버리고(265 중 172 만 남음) 32px 은 가짜를 덜 거른다. 조각 conf 문턱·통째
  원검출의 같은 자리 신뢰도로는 못 갈랐고, 조각을 더 잘게(5×5) 나누면 찾음 +3 에 헛 박스가 더 붙고 6배 느렸다.
- `verify_px: 0` 이면 끈다.

**2026-12-12 부터 확대 확인은 긴 변이 `verify_min_side`(3000px) 이상인 이미지에만 건다 (사용자 결정 '큰 사진에만 남기기').** 승인
508장(정답 3,668)을 12-07b 운영 가중치로 다시 재니(`runs/tile_test_1212/tile_test_eval.py`, docs/experiments.md '통째와 타일 — 지금 DB
의 test·val 로') 긴 변 3000 미만 463장에서 확인이 찾음 15(cone 5 · person 4 …)를 버리고 헛 박스는 3개만 줄였다 — 지금 모델은 확인 없는
타일 모드도 통째보다 헛 박스를 거의 늘리지 않는다. 그중 긴 변 1920 이하 294장은 찾음 −11 · 헛 박스 −5, 2,555–2,560px 169장(2×2·겹침
0.2 의 조각 한 변 1,422px — 1280 입력에서 0.9배로 조금 줄어든다)은 찾음 −4 · 헛 박스 +2 라, 경계를 조각이 줄어들기 시작하는 긴 변
2,304px 가 아니라 3000 으로 둔다. 확인을 넣은 까닭인 큰 사진(긴 변 4000–5760px 45장)에서는 찾음을 잃지 않고 헛 박스 1개를 줄였다
(41장이 train 이라 낙관적이고, 확인을 넣게 한 야간 사진은 승인 전이라 못 쟀다). `verify_min_side: 0` 이면 12-02 처럼 모든 이미지에 건다.
"""

from __future__ import annotations

import time

import numpy as np

RAW_CONF, RAW_IOU, RAW_MAXDET = 0.001, 0.7, 300   # 성분마다 받는 원검출 (측정의 mAP 조건과 같다)
MIN_SIDE = 800       # 긴 변이 이 값 이하인 이미지에는 타일을 쓰지 않는다 (측정의 `big` 옵션)

# config.yaml 의 predict.tiles 가 없을 때의 값 — 측정에서 고른 조합. small_px 는 2026-12-02(조각 박스는 긴 변이 이 px 미만인 것만 — 0 이면 전부)
# verify_px·verify_conf 는 조각 박스의 확대 확인(같은 날 — zoom_conf. verify_px 0 이면 끔), verify_min_side 는 확인을 거는 이미지의
# 긴 변 하한(2026-12-12 — 0 이면 모든 이미지)
DEFAULTS = {"grid": 2, "overlap": 0.2, "edge_px": 3, "min_side": MIN_SIDE, "cross_iou": 0.3, "class_iou": 0.6, "small_px": 32,
            "verify_px": 64, "verify_conf": 0.25, "verify_min_side": 3000}
VERIFY_IMGSZ = 640   # 확대 확인의 입력 크기 — 잰 그대로(640 학습·1280 학습 모델 둘 다 이 크기로 쟀다)
VERIFY_IOU = 0.3     # 확대해서 본 검출이 조각 박스와 이만큼 겹치면 같은 자리
VERIFY_BATCH = 16    # 한 번에 넣는 크롭 수
# config.yaml 의 predict.class_iou 가 없을 때 — 통째 자동 라벨링의 차량 겹침 정리(cross_class_keep)
PLAIN_CLASS_IOU = 0.6

# 클래스가 달라도 같은 물체일 수 있는 묶음 — 차량 판정(car·pickup·truck·bus·responder)은 모델이 자주 헷갈린다.
# 사람·자전거·오토바이·킥보드·라바콘은 넣지 않는다(탄 사람과 탈것은 실제로 겹친다).
VEHICLES = ("car", "truck", "bus", "pickup", "responder")


def vehicle_ids(names) -> frozenset[int]:
    """모델의 클래스 이름(dict 번호→이름 또는 list)에서 VEHICLES 에 든 번호."""
    items = names.items() if hasattr(names, "items") else enumerate(names or [])
    # 대소문자·앞뒤 빈칸은 가리지 않는다 — 프로젝트 클래스를 'Car' 로 적으면 차량 겹침 정리가 꺼졌다
    return frozenset(int(i) for i, n in items if str(n).strip().lower() in VEHICLES)


def tile_grid(w: int, h: int, k: int, overlap: float) -> list[tuple[int, int, int, int]]:
    """K×K 타일의 (x0, y0, x1, y1). 타일 크기는 모두 같고 마지막 타일은 이미지 끝에 붙인다."""
    tw = min(w, int(np.ceil(w / (k - (k - 1) * overlap))))
    th = min(h, int(np.ceil(h / (k - (k - 1) * overlap))))
    xs = [min(int(round(i * tw * (1 - overlap))), w - tw) for i in range(k)]
    ys = [min(int(round(i * th * (1 - overlap))), h - th) for i in range(k)]
    return [(x, y, x + tw, y + th) for y in ys for x in xs]


def run_component(model, img: np.ndarray, comp: str, *, overlap: float, edge_px: int, imgsz: int, device,
                  conf: float = RAW_CONF, iou: float = RAW_IOU, max_det: int = RAW_MAXDET,
                  classes: list[int] | None = None) -> tuple[np.ndarray, float]:
    """한 성분('full' 또는 'gK')의 검출을 이미지 좌표로. 열 7개: x1 y1 x2 y2 conf cls touch(타일 안쪽 경계에 닿아 잘림).
    두 번째 값은 추론에 든 초(디코딩·합치기 제외). classes(모델 클래스 번호)를 주면 그 클래스만 NMS·max_det 전에 남긴다
    (`model.predict(classes=)` — 통째 자동 라벨링의 keep_ids 와 같다). 없으면(측정 도구) 전과 같다."""
    h, w = img.shape[:2]
    boxes = [(0, 0, w, h)] if comp == "full" else tile_grid(w, h, int(comp[1:]), overlap)
    crops = [np.ascontiguousarray(img[y0:y1, x0:x1]) for x0, y0, x1, y1 in boxes]
    t0 = time.perf_counter()
    res = model.predict(source=crops, imgsz=imgsz, conf=conf, iou=iou, max_det=max_det,
                        device=device, verbose=False, batch=len(crops), classes=classes)
    dt = time.perf_counter() - t0
    rows = []
    e = edge_px
    for (x0, y0, x1, y1), r in zip(boxes, res):
        d = r.boxes.data.cpu().numpy().astype(np.float32)
        if not len(d):
            continue
        touch = np.zeros(len(d), bool)
        if comp != "full":
            tw, th = x1 - x0, y1 - y0
            if x0 > 0:
                touch |= d[:, 0] <= e
            if x1 < w:
                touch |= d[:, 2] >= tw - e
            if y0 > 0:
                touch |= d[:, 1] <= e
            if y1 < h:
                touch |= d[:, 3] >= th - e
        d[:, [0, 2]] += x0
        d[:, [1, 3]] += y0
        rows.append(np.concatenate([d, touch[:, None].astype(np.float32)], 1))
    return (np.concatenate(rows) if rows else np.zeros((0, 7), np.float32)), dt


def merge(d: np.ndarray, iou_thr: float, max_det: int, min_conf: float) -> np.ndarray:
    """클래스별 NMS 로 겹친 검출을 합친다 (신뢰도 내림차순으로 돌려준다)."""
    import torch
    from torchvision.ops import batched_nms

    d = d[d[:, 4] >= min_conf]
    if not len(d):
        return d
    keep = batched_nms(torch.from_numpy(d[:, :4]), torch.from_numpy(d[:, 4]),
                       torch.from_numpy(d[:, 5]).long(), iou_thr)[:max_det]
    return d[keep.numpy()]


def merge_cross(d: np.ndarray, iou_same: float, iou_cross: float, max_det: int, min_conf: float, *,
                group: frozenset[int] | None = None, iou_class: float = 0.0) -> np.ndarray:
    """신뢰도 순 클래스별 NMS 인데 기준이 둘이다 — 같은 성분(통째끼리·타일끼리)은 iou_same, 서로 다른 성분은 iou_cross.
    열 8(인덱스 7)이 성분 표식(0 통째 / 1 타일)이다.

    통째 추론 안의 겹친 정상 객체는 건드리지 않고(iou_same 은 모델의 NMS 와 같은 수준), 타일이 통째와 같은 객체를
    다시 낸 중복만 낮은 기준으로 지운다. 성분이 하나뿐이면 보통 NMS 와 같다.

    `group`(클래스 번호 묶음)과 `iou_class` 를 주면 그 묶음 안에서는 **클래스가 달라도** IoU 가 iou_class 이상인 것을 같은
    물체로 보고 신뢰도 높은 쪽만 남긴다(성분은 안 본다 — 모듈 머리말). 안 주면 전과 같다."""
    import torch
    from torchvision.ops import box_iou

    d = d[d[:, 4] >= min_conf]
    if not len(d):
        return d
    d = d[np.argsort(-d[:, 4], kind="stable")]
    n = len(d)
    iou = box_iou(torch.from_numpy(d[:, :4]), torch.from_numpy(d[:, :4])).numpy()
    same_cls = d[:, 5][:, None] == d[:, 5][None, :]
    thr = np.where(d[:, 7][:, None] == d[:, 7][None, :], iou_same, iou_cross)
    conflict = (iou >= thr) & same_cls
    if group and iou_class > 0:
        in_group = np.isin(d[:, 5].astype(int), list(group))
        conflict |= (iou >= iou_class) & ~same_cls & in_group[:, None] & in_group[None, :]
    removed = np.zeros(n, bool)
    keep = []
    for i in range(n):
        if removed[i]:
            continue
        keep.append(i)
        if len(keep) >= max_det:
            break
        removed[i + 1:] |= conflict[i, i + 1:]
    return d[keep]


def cross_class_keep(xyxy, conf, cls, group: frozenset[int], iou_class: float) -> np.ndarray:
    """통째 추론(성분 하나)의 검출에서 남길 것 — 원래 순서의 bool 배열 (통째 자동 라벨링).

    `group`(차량 클래스 번호 — vehicle_ids) 안에서 **클래스가 다른** 두 박스의 IoU 가 iou_class 이상이면 신뢰도 높은 쪽만
    남긴다. merge_cross(group=, iou_class=)의 차량 규칙과 같은 순서다: 신뢰도 내림차순(같으면 앞의 것이 먼저)으로 남기고,
    지워진 박스는 다른 박스를 지우지 못한다. 같은 클래스끼리와 묶음 밖 클래스(사람·탈것 등)는 건드리지 않는다 — 같은 클래스
    NMS 는 모델이 낸 그대로 둔다(merge_cross 와 다른 점). group 이 비었거나 iou_class 가 0 이면 전부 남긴다.
    입력은 numpy 로 바꿀 수 있는 것(좌표는 픽셀이든 정규화든 같은 단위면 된다)."""
    xyxy = np.asarray(xyxy, np.float32).reshape(-1, 4)
    n = len(xyxy)
    keep = np.ones(n, bool)
    if n < 2 or not group or iou_class <= 0:
        return keep
    cls = np.asarray(cls).reshape(-1).astype(int)
    in_group = np.isin(cls, list(group))
    if in_group.sum() < 2:
        return keep
    import torch
    from torchvision.ops import box_iou

    order = np.argsort(-np.asarray(conf, np.float32).reshape(-1), kind="stable")
    b, c, g = xyxy[order], cls[order], in_group[order]
    iou = box_iou(torch.from_numpy(np.ascontiguousarray(b)), torch.from_numpy(np.ascontiguousarray(b))).numpy()
    conflict = (iou >= iou_class) & (c[:, None] != c[None, :]) & g[:, None] & g[None, :]
    removed = np.zeros(n, bool)
    for i in range(n):
        if not removed[i]:
            removed[i + 1:] |= conflict[i, i + 1:]
    keep[order[removed]] = False
    return keep


def plain_class_iou(cfg) -> float:
    """config.yaml 의 predict.class_iou(없으면 PLAIN_CLASS_IOU) — 통째 자동 라벨링의 차량 겹침 정리. 0 이면 끔.
    타일 모드는 이것이 아니라 predict.tiles.class_iou(settings)를 쓴다."""
    raw = cfg.get("predict.class_iou")
    if isinstance(raw, bool):           # YAML true/false 가 1.0/0.0 으로 통과하지 않게(2026-12-07 Gemini 묶음 13)
        raise ValueError(f"predict.class_iou 는 0(끔)~1 의 수여야 합니다: {raw!r}")
    value = PLAIN_CLASS_IOU if raw is None else float(raw)
    if not 0 <= value <= 1:
        raise ValueError(f"predict.class_iou 는 0(끔)~1 이어야 합니다: {value}")
    return value


def settings(cfg) -> dict:
    """config.yaml 의 predict.tiles(없으면 DEFAULTS)."""
    raw = cfg.get("predict.tiles") or {}
    out = dict(DEFAULTS)
    out.update({k: raw[k] for k in DEFAULTS if raw.get(k) is not None})
    for k in ("grid", "edge_px", "min_side", "overlap", "cross_iou", "class_iou"):
        if isinstance(out[k], bool):    # YAML true/false 가 1/0 으로 통과하지 않게(small_px·verify_px 와 같게 — 묶음 13)
            raise ValueError(f"predict.tiles.{k} 는 수여야 합니다: {out[k]!r}")
    out["grid"], out["edge_px"], out["min_side"] = int(out["grid"]), int(out["edge_px"]), int(out["min_side"])
    out["overlap"], out["cross_iou"] = float(out["overlap"]), float(out["cross_iou"])
    out["class_iou"] = float(out["class_iou"])
    small = out["small_px"]
    if isinstance(small, bool) or not isinstance(small, (int, float)) or not 0 <= small < 100_000:
        raise ValueError(f"predict.tiles.small_px 는 0(문턱 없음) 이상의 수(px)여야 합니다: {small!r}")
    out["small_px"] = float(small)
    vpx, vconf = out["verify_px"], out["verify_conf"]
    if isinstance(vpx, bool) or not isinstance(vpx, (int, float)) or not (vpx == 0 or 8 <= vpx <= VERIFY_IMGSZ):
        raise ValueError(f"predict.tiles.verify_px 는 0(끔) 또는 8~{VERIFY_IMGSZ}(px)여야 합니다: {vpx!r}")
    if isinstance(vconf, bool) or not isinstance(vconf, (int, float)) or not 0 < vconf <= 1:
        raise ValueError(f"predict.tiles.verify_conf 는 0 보다 크고 1 이하여야 합니다: {vconf!r}")
    out["verify_px"], out["verify_conf"] = float(vpx), float(vconf)
    vside = out["verify_min_side"]
    if isinstance(vside, bool) or not isinstance(vside, int) or not 0 <= vside < 1_000_000:
        raise ValueError(f"predict.tiles.verify_min_side 는 0(모든 이미지) 이상의 정수(px)여야 합니다: {vside!r}")
    if not 0 <= out["class_iou"] <= 1:
        raise ValueError(f"predict.tiles.class_iou 는 0(끔)~1 이어야 합니다: {out['class_iou']}")
    if out["grid"] < 2:
        raise ValueError(f"predict.tiles.grid 는 2 이상이어야 합니다: {out['grid']}")
    # 겹침은 타일 한 변의 몫(0 이상 1 미만) — 백분율(20)·2.0 을 적으면 빈 크롭·0 나누기로 죽었다
    if not 0 <= out["overlap"] < 1:
        raise ValueError(f"predict.tiles.overlap 은 0 이상 1 미만(타일 한 변의 몫, 예 0.2)이어야 합니다: {out['overlap']}")
    if not 0 < out["cross_iou"] <= 1:
        raise ValueError(f"predict.tiles.cross_iou 는 0 보다 크고 1 이하여야 합니다: {out['cross_iou']}")
    if out["edge_px"] < 0 or out["min_side"] < 0:
        raise ValueError("predict.tiles.edge_px·min_side 는 0 이상이어야 합니다")
    return out


def tile_imgsz(cfg, fallback: int) -> int:
    """타일 모드에서 **조각 하나**의 입력 크기 — `predict.tiles.imgsz`, 없으면 `fallback`(통째의 predict.imgsz).

    같은 날 두 번 바뀌었다: 처음에는 통째를 1280 으로 올리며 타일 모드를 옛 측정 조합(통째 성분·조각 모두 640)에 묶으려고 뒀고,
    '작은 박스만' 으로 바꾼 뒤로는 조각에만 쓴다 — 타일 모드의 통째 성분은 보통 자동 라벨링과 같은 predict.imgsz 다(모듈 머리말).
    """
    raw = (cfg.get("predict.tiles") or {}).get("imgsz")
    if raw is None:
        return int(fallback)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 32:
        raise ValueError(f"predict.tiles.imgsz 는 32 이상의 정수(픽셀)여야 합니다: {raw!r}")
    return raw


def zoom_crop(w: int, h: int, box, zoom: float) -> tuple[int, int, int]:
    """확대 확인에서 자를 정사각형 (x0, y0, 한 변) — 박스(x1 y1 x2 y2, 픽셀) 긴 변이 VERIFY_IMGSZ 입력의 `zoom` px 가 되는 크기.
    박스를 가운데 두되 이미지 밖으로 나가면 안으로 밀고, 이미지의 짧은 변보다 클 수는 없다(그때는 덜 확대된다)."""
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    side = int(min(max(VERIFY_IMGSZ * max(x2 - x1, y2 - y1) / zoom, 32), min(w, h)))
    x0 = int(min(max((x1 + x2) / 2 - side / 2, 0), w - side))
    y0 = int(min(max((y1 + y2) / 2 - side / 2, 0), h - side))
    return x0, y0, side


def zoom_conf(model, img: np.ndarray, boxes, *, zoom: float, device, classes: list[int] | None = None) -> list[float]:
    """박스마다 — 둘레를 원본에서 잘라(zoom_crop) 다시 추론했을 때 같은 자리(IoU ≥ VERIFY_IOU, 클래스 무관)의 최고 신뢰도.
    그 자리에 아무것도 안 나오면 0.0. `boxes` 의 앞 네 열이 x1 y1 x2 y2(이미지 픽셀)다. 모듈 머리말의 '확대해 다시 본다'.
    `classes` 를 주면 그 클래스만 본다(`detect(classes=)` 와 같은 값 — 프로젝트 밖 클래스가 같은 자리에 나와 조각 박스를 살리거나
    원검출 한도를 먼저 채우지 않게, 2026-12-07 Gemini 묶음 13)."""
    h, w = img.shape[:2]
    boxes = np.asarray(boxes, np.float32)
    if boxes.size == 0:
        return []
    boxes = np.atleast_2d(boxes)[:, :4]
    crops, local = [], []
    for b in boxes:
        x0, y0, side = zoom_crop(w, h, b, zoom)
        crops.append(np.ascontiguousarray(img[y0:y0 + side, x0:x0 + side]))
        local.append((b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0))
    out: list[float] = []
    for i in range(0, len(crops), VERIFY_BATCH):
        batch = crops[i:i + VERIFY_BATCH]
        res = model.predict(source=batch, imgsz=VERIFY_IMGSZ, conf=RAW_CONF, iou=RAW_IOU, max_det=RAW_MAXDET,
                            device=device, verbose=False, batch=len(batch), classes=classes)
        for r, (bx1, by1, bx2, by2) in zip(res, local[i:i + VERIFY_BATCH]):
            d = r.boxes.data.cpu().numpy()
            if not len(d):
                out.append(0.0)
                continue
            ix = np.clip(np.minimum(bx2, d[:, 2]) - np.maximum(bx1, d[:, 0]), 0, None)
            iy = np.clip(np.minimum(by2, d[:, 3]) - np.maximum(by1, d[:, 1]), 0, None)
            inter = ix * iy
            union = (bx2 - bx1) * (by2 - by1) + (d[:, 2] - d[:, 0]) * (d[:, 3] - d[:, 1]) - inter
            near = inter / (union + 1e-9) >= VERIFY_IOU
            out.append(float(d[near, 4].max(initial=0.0)))
    return out


def detect(model, img: np.ndarray, *, imgsz: int, device, conf: float, iou: float, max_det: int,
           grid: int, overlap: float, edge_px: int, min_side: int, cross_iou: float,
           class_iou: float = 0.0, names=None, tile_imgsz: int | None = None,
           small_px: float = 0.0, verify_px: float = 0.0, verify_conf: float = 0.25, verify_min_side: int = 0,
           stats: dict | None = None, classes: list[int] | None = None) -> tuple[np.ndarray, bool]:
    """운영용 타일 추론 한 장 — (검출, 타일을 썼나). 검출의 열: x1 y1 x2 y2 conf cls touch comp (이미지 픽셀 좌표).

    측정 변형 'gK+full:big' + cross_iou 와 같은 순서·기준이다(test_tiles.compose → merge_cross): 타일 성분을 앞에,
    통째를 뒤에 이어 붙이고(같은 신뢰도에서는 앞의 것이 남는다), 잘린 타일 박스를 버린 뒤 합친다.
    `class_iou` 가 0 보다 크면 차량 클래스끼리의 겹침도 지운다(`names` 는 모델의 클래스 이름 — 기본은 model.names).
    통째 성분은 `imgsz`, 조각은 `tile_imgsz`(없으면 imgsz)로 돈다. `small_px` 가 0 보다 크면 조각 박스는 긴 변(이미지 긴 변을 imgsz 로
    줄였을 때의 px)이 그 미만인 것만 받는다(모듈 머리말, runs/tile_size_1202 의 G 와 같은 길).
    `verify_px` 가 0 보다 크면 그렇게 남은 조각 박스 가운데 conf 이상인 것을 확대해 다시 보고(`zoom_conf`) 같은 자리 신뢰도가
    `verify_conf` 미만인 것을 버린다 — 통째 박스는 건드리지 않는다. 이미지 긴 변이 `verify_min_side` 미만이면 확인하지 않는다(0 이면
    모든 이미지 — 운영값은 settings 가 준다). `stats` 사전을 주면 'checked'(다시 본 조각 박스)·'rejected'
    (그중 버린 것)를 더해 준다.
    `classes`(프로젝트로 옮겨지는 모델 클래스 번호 — 자동 라벨링의 keep_ids)를 주면 성분마다 그 클래스만 원검출 한도(RAW_MAXDET)·
    NMS 전에 남긴다 — 버릴 클래스가 많은 모델(COCO·O365)에서 그 검출이 한도를 먼저 채워 정작 고른 클래스가 잘렸다(통째 자동
    라벨링이 이미 그렇게 거른다, 2026-12-07 리뷰). 없으면 전과 같다(측정 도구 — tools/test_tiles.py).
    """
    h, w = img.shape[:2]
    comps = [f"g{grid}", "full"] if max(w, h) > min_side else ["full"]
    parts = []
    for c in comps:
        size = imgsz if c == "full" else (tile_imgsz or imgsz)
        d, _ = run_component(model, img, c, overlap=overlap, edge_px=edge_px, imgsz=size, device=device,
                             classes=classes)
        if c != "full":
            d = d[d[:, 6] == 0]             # 타일 안쪽 경계에 닿아 잘린 박스는 버린다(아래에서 한 번 더 걸러도 같다)
            if small_px > 0 and len(d):
                longs = np.maximum(d[:, 2] - d[:, 0], d[:, 3] - d[:, 1]) * (imgsz / max(w, h))
                d = d[longs < small_px]     # 큰 물체는 통째에 맡긴다
            live = d[:, 4] >= conf          # 운영 기준 미만은 어차피 merge_cross 가 버린다 — 다시 보지 않는다
            if verify_px > 0 and max(w, h) >= verify_min_side and live.any():
                again = np.asarray(zoom_conf(model, img, d[live, :4], zoom=verify_px, device=device, classes=classes))
                ok = np.ones(len(d), bool)
                ok[np.flatnonzero(live)] = again >= verify_conf
                if stats is not None:
                    stats["checked"] = stats.get("checked", 0) + int(live.sum())
                    stats["rejected"] = stats.get("rejected", 0) + int((~ok).sum())
                d = d[ok]
        parts.append(np.concatenate([d, np.full((len(d), 1), c != "full", np.float32)], 1))
    d = np.concatenate(parts)
    d = d[d[:, 6] == 0]                     # 타일 안쪽 경계에 닿아 잘린 박스는 버린다
    group = vehicle_ids(names if names is not None else getattr(model, "names", None)) if class_iou > 0 else None
    return merge_cross(d, iou, cross_iou, max_det, conf, group=group, iou_class=class_iou), len(comps) > 1
