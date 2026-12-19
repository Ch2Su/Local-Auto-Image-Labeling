"""통째 자동 라벨링(`AutoLabeler.run`)의 차량 겹침 정리 (2026-11-20 사용자 결정).

새 풀 프레임 평가에서 통째도 같은 차에 car·responder 처럼 클래스만 다른 박스를 겹쳐 냈다. 그런 박스는 신뢰도 높은 쪽만
저장하고(`predict.class_iou`, `tiling.cross_class_keep`), 같은 클래스 겹침·사람은 모델이 낸 그대로 둔다. 모델은 가짜다 —
정해 둔 검출을 Ultralytics 의 `Boxes` 로 돌려줘서, GPU·가중치 없이 추론 결과를 읽는 데서 DB 에 저장하는 데까지 본다.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from autolabel.predictor import AutoLabeler, LiveDetector

from helpers import CLASSES

torch = pytest.importorskip("torch")
results = pytest.importorskip("ultralytics.engine.results")

CAR, TRUCK, PERSON, RESP = (CLASSES.index(n) for n in ("car", "truck", "person", "responder"))
W, H = 1000, 800
DETS = [                                   # x1 y1 x2 y2 conf cls (픽셀)
    [100, 100, 300, 260, 0.80, CAR],
    [104, 104, 296, 262, 0.50, RESP],      # 같은 차(IoU 약 0.95) — 빠진다
    [100, 100, 300, 260, 0.30, CAR],       # 같은 클래스 겹침 — 그대로
    [110, 110, 180, 250, 0.70, PERSON],    # 사람은 차량 묶음 밖 — 그대로
    [600, 100, 800, 300, 0.60, TRUCK],     # 떨어진 차 — 그대로
]


class FakeModel:
    names = dict(enumerate(CLASSES))

    def __init__(self):
        self.calls = 0
        self.sizes = []                     # 받은 imgsz (예열 포함)
        self.max_dets = []                  # 받은 max_det

    def predict(self, source=None, **kw):
        self.calls += 1
        self.sizes.append(kw.get("imgsz"))
        self.max_dets.append(kw.get("max_det"))
        return [SimpleNamespace(boxes=results.Boxes(torch.tensor(DETS, dtype=torch.float32), orig_shape=(H, W)))]


def labeler_for(cfg, store) -> AutoLabeler:
    labeler = AutoLabeler(cfg, store)
    labeler._model = FakeModel()            # YOLO 를 올리지 않는다
    return labeler


def run_on_new_image(cfg, store, add_image, name: str):
    image_id = add_image(name, status="unlabeled", size=(W, H))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")                  # run 은 파일이 있는지만 본다 — 읽는 것은 가짜 모델이다
    report = labeler_for(cfg, store).run([image_id])
    saved = sorted((b.cls, round(b.conf, 2)) for b in store.get_boxes(image_id))
    return report, saved, store.get_image(image_id)


def test_whole_image_labeling_warms_up_before_the_first_image(cfg, store, add_image):
    """통째 자동 라벨링도 첫 장 전에 빈 그림으로 한 번 예열한다 (2026-12-12 리뷰 — 전에는 타일 모드만). 첫 추론은 CUDA 초기화로
    길어지는데 그 안에서 NMS 가 시간 제한을 넘기면 Ultralytics 가 검출을 도중에 자르고 경고만 낸다. 할 장이 없으면 올리지 않는다."""
    image_id = add_image("w.jpg", status="unlabeled", size=(W, H))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    labeler = labeler_for(cfg, store)
    sources = []
    fake = labeler._model.predict
    labeler._model.predict = lambda source=None, **kw: sources.append(type(source).__name__) or fake(source, **kw)
    labeler.run([])
    assert sources == []
    labeler.run([image_id])
    assert sources == ["ndarray", "str"]


def test_plain_autolabel_keeps_one_box_per_vehicle(cfg, store, add_image):
    report, saved, row = run_on_new_image(cfg, store, add_image, "a.jpg")
    assert saved == sorted([(CAR, 0.8), (CAR, 0.3), (PERSON, 0.7), (TRUCK, 0.6)])
    assert (report.processed, report.boxes, report.merged, report.class_iou) == (1, 4, 1, 0.6)
    assert "겹친 차량 박스 1개" in report.summary()
    assert row["status"] == "pending" and "+tiles" not in (row["model_version"] or "")


def test_max_det_default_matches_config_yaml(cfg, store, add_image):
    """설정에 predict.max_det 이 없으면 config.yaml 과 같은 값(2026-12-04 코드 리뷰 — 부르는 곳마다 기본값 100 을 따로 적어
    2026-12-03 의 100 → 300 과 어긋났다). 적혀 있으면 그 값. 기본값(MAX_DET)과 저장소의 config.yaml 이 같은지도 파일을 읽어 본다
    (다시 리뷰: 전에는 config.yaml 을 읽지 않아 config.yaml 만 바꾸면 통과했다)."""
    import yaml

    from autolabel.config import MAX_DET

    shipped = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))
    assert shipped["predict"]["max_det"] == MAX_DET
    assert "max_det" not in (cfg.raw.get("predict") or {}) and cfg.max_det == MAX_DET
    for name, want in (("m1.jpg", MAX_DET), ("m2.jpg", 50)):
        if want != MAX_DET:
            cfg.raw["predict"] = {"max_det": want}
        image_id = add_image(name, status="unlabeled", size=(W, H))
        path = Path(store.get_image(image_id)["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        labeler = labeler_for(cfg, store)
        labeler.run([image_id])
        assert labeler._model.max_dets == [None, want], name          # 예열(max_det 없음) + 그 장


def test_max_det_default_is_read_in_one_place():
    """predict.max_det 의 기본값은 Config.max_det 한 곳에서만 읽는다 — 패키지·tools·wsl·runs/max_det_1203 에 따로 적은 기본값이 없다.
    따옴표 모양과 상관없이 ast 의 문자열 상수로 찾고(다시 리뷰: 전에는 큰따옴표 글자만 찾아 작은따옴표로 쓴 기본값을 놓쳤다), 같은
    찾기가 config.py 의 그 줄은 찾는지도 본다(찾는 자리가 틀려 아무것도 못 찾아도 통과하지 않게)."""
    import ast

    root = Path(__file__).resolve().parents[1]

    def reads(p: Path) -> list[int]:
        return [n.lineno for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
                if isinstance(n, ast.Constant) and n.value == "predict.max_det"]

    config_py = root / "src" / "autolabel" / "config.py"
    assert reads(config_py)                                 # Config.max_det 이 읽는 줄 — 찾는 방법이 맞다
    files = [*(root / "src" / "autolabel").rglob("*.py"), *(root / "tools").glob("*.py"), *(root / "wsl").glob("*.py"),
             *(root / "runs" / "max_det_1203").glob("*.py")]
    hits = [f"{p.relative_to(root)}:{i}" for p in files if p != config_py for i in reads(p)]
    assert hits == []


def test_class_iou_zero_saves_what_the_model_gave(cfg, store, add_image):
    cfg.raw["predict"] = {"class_iou": 0}
    report, saved, _ = run_on_new_image(cfg, store, add_image, "b.jpg")
    assert saved == sorted([(CAR, 0.8), (RESP, 0.5), (CAR, 0.3), (PERSON, 0.7), (TRUCK, 0.6)])
    assert (report.boxes, report.merged) == (5, 0)
    assert "겹친 차량" not in report.summary()


def test_a_vehicle_class_the_project_lacks_does_not_remove_others(cfg, store, add_image):
    """모델은 아는데 프로젝트 클래스 목록에 없는 차량 클래스(여기서는 responder 를 뺀 목록)의 박스는 저장 단계에서 버려진다 —
    그 박스가 같은 자리의 car 를 먼저 지우면 둘 다 사라지므로, 정리에 넣지 않는다."""
    store.set_classes([c for c in CLASSES if c != "responder"], drop_extra=True)
    DETS_HI = [[100, 100, 300, 260, 0.90, RESP], [104, 104, 296, 262, 0.60, CAR]]
    image_id = add_image("d.jpg", status="unlabeled", size=(W, H))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    labeler = labeler_for(cfg, store)
    labeler._model.predict = lambda source=None, **kw: [SimpleNamespace(
        boxes=results.Boxes(torch.tensor(DETS_HI, dtype=torch.float32), orig_shape=(H, W)))]
    report = labeler.run([image_id])
    car = store.get_classes().index("car")
    assert [b.cls for b in store.get_boxes(image_id)] == [car]
    assert (report.merged, report.dropped_unknown_class) == (0, 1)


def test_tiled_autolabel_follows_the_same_rule_for_a_vehicle_class_the_project_lacks(cfg, store, add_image, monkeypatch):
    """타일 모드도 같다 (2026-11-25, Gemini 리뷰 묶음 6) — 고치기 전에는 타일 쪽만 모델의 차량 클래스를 전부 묶어, 버려질
    responder(0.9)가 같은 자리의 car(0.6)를 먼저 지우고 저장 단계에서 자기도 버려졌다(그 차의 박스가 하나도 안 남았다).
    성분 추론(`tiling.run_component`)만 정해 둔 검출로 갈아 끼우고 합치기·저장은 그대로 돌린다."""
    import numpy as np
    from PIL import Image

    from autolabel import tiling

    store.set_classes([c for c in CLASSES if c != "responder"], drop_extra=True)
    image_id = add_image("t.jpg", status="unlabeled", size=(640, 480))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), (90, 90, 90)).save(path)       # 타일 모드는 그림을 읽는다(긴 변 800 이하 — 통째 성분만)
    dets = np.array([[100, 100, 300, 260, 0.90, RESP, 0], [104, 104, 296, 262, 0.60, CAR, 0]], np.float32)
    monkeypatch.setattr(tiling, "run_component", lambda model, img, comp, **kw: (dets.copy(), 0.0))
    labeler = labeler_for(cfg, store)
    report = labeler.run([image_id], tiles=True)
    car = store.get_classes().index("car")
    assert [b.cls for b in store.get_boxes(image_id)] == [car]
    assert report.dropped_unknown_class == 1 and not report.errors


def test_tiled_autolabel_filters_classes_the_project_lacks_before_the_limit(cfg, store, add_image, monkeypatch):
    """타일 모드도 통째처럼 프로젝트로 옮겨지지 않는 모델 클래스를 성분 추론에서 거른다(`classes=keep_ids`, 2026-12-07 리뷰 — 전에는
    통째만 걸러 버릴 클래스가 성분의 원검출 한도를 먼저 채웠다). 모델 클래스를 다 쓰면 거르지 않는다(None)."""
    import numpy as np
    from PIL import Image

    from autolabel import tiling

    asked = []
    monkeypatch.setattr(tiling, "run_component",
                        lambda model, img, comp, **kw: asked.append(kw.get("classes")) or (np.zeros((0, 7), np.float32), 0.0))
    for name, classes in (("k1.jpg", CLASSES), ("k2.jpg", [c for c in CLASSES if c != "responder"])):
        store.set_classes(classes, drop_extra=True)
        image_id = add_image(name, status="unlabeled", size=(640, 480))
        path = Path(store.get_image(image_id)["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), (90, 90, 90)).save(path)
        labeler_for(cfg, store).run([image_id], tiles=True)
    assert asked == [None, [i for i in range(len(CLASSES)) if i != RESP]]


def test_bad_class_iou_stops_before_the_model_runs(cfg, store, add_image):
    cfg.raw["predict"] = {"class_iou": 2}
    image_id = add_image("c.jpg", status="unlabeled")
    labeler = labeler_for(cfg, store)
    with pytest.raises(ValueError):
        labeler.run([image_id])
    assert labeler._model.calls == 0 and store.get_boxes(image_id) == []


def tile_run(cfg, store, add_image, monkeypatch, name: str):
    """타일 모드로 한 장 — 성분 추론(`tiling.run_component`)이 받은 imgsz 를 적어 돌려준다(검출은 없음)."""
    import numpy as np
    from PIL import Image

    from autolabel import tiling

    image_id = add_image(name, status="unlabeled", size=(1000, 800))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1000, 800), (90, 90, 90)).save(path)     # 긴 변 1000 > min_side 800 — 조각도 돈다
    seen = []

    def component(model, img, comp, **kw):
        seen.append((comp, kw["imgsz"]))
        return np.zeros((0, 7), np.float32), 0.0

    monkeypatch.setattr(tiling, "run_component", component)
    labeler = labeler_for(cfg, store)
    report = labeler.run([image_id], tiles=True)
    return report, seen, labeler._model.sizes


def test_whole_image_uses_predict_imgsz_and_tiles_their_own(cfg, store, add_image, monkeypatch):
    """통째는 predict.imgsz(1280), 타일 모드의 통째 성분도 predict.imgsz 이고 조각만 predict.tiles.imgsz (2026-12-02 — 처음에는 타일
    모드 전체를 tiles.imgsz 640 에 묶었다가, 같은 날 '통째 1280 + 작은 박스만 타일' 로 바꾸며 통째 성분을 predict.imgsz 로 돌렸다)."""
    cfg.raw["predict"] = {"imgsz": 1280, "tiles": {"imgsz": 640}}
    report, saved, _ = run_on_new_image(cfg, store, add_image, "w.jpg")
    assert report.imgsz == 1280 and "(입력 1280)" in report.summary()
    report, seen, sizes = tile_run(cfg, store, add_image, monkeypatch, "t.jpg")
    assert seen == [("g2", 640), ("full", 1280)]
    assert sizes == [1280]                                         # 타일 모드의 예열 — 통째 크기
    assert report.imgsz == 1280 and report.tiles["imgsz"] == 1280 and report.tiles["tile_imgsz"] == 640
    assert "(조각 입력 640," in report.summary()


def test_tiles_follow_predict_imgsz_when_unset(cfg, store, add_image, monkeypatch):
    """tiles.imgsz 를 안 적은 설정(다른 프로젝트·옛 설정)은 전처럼 predict.imgsz 하나다."""
    cfg.raw["predict"] = {"imgsz": 960}
    _, seen, sizes = tile_run(cfg, store, add_image, monkeypatch, "u.jpg")
    assert seen == [("g2", 960), ("full", 960)] and sizes == [960]


def small_tile_run(cfg, store, add_image, monkeypatch, name: str, tiles: dict, again=0.9, asked=None):
    """타일 모드로 2000×1000 한 장 — 통째와 조각이 정해 둔 박스를 낸다. 저장된 박스(클래스 이름·픽셀 긴 변)와 그 이미지의
    model_version, 리포트를 돌려준다. 픽셀 긴 변은 통째 입력 1280 으로 줄이면 0.64 배다(긴 변 2000).
    확대 확인(`tiling.zoom_conf`)은 대역이다 — 물어 온 박스마다 `again`(같은 자리 신뢰도)을 답하고, 받은 박스를 `asked` 에 적는다."""
    import numpy as np
    from PIL import Image

    from autolabel import tiling

    cfg.raw["predict"] = {"imgsz": 1280, "tiles": tiles}
    image_id = add_image(name, status="unlabeled", size=(2000, 1000))
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2000, 1000), (90, 90, 90)).save(path)
    cls = store.get_classes()
    car, person = cls.index("car"), cls.index("person")
    # 열: x1 y1 x2 y2 conf cls touch(조각 경계에 잘렸나)
    whole = np.array([[100, 100, 400, 300, 0.9, car, 0]], np.float32)             # 큰 차 — 통째만 낸다
    tile = np.array([[1000, 500, 1040, 560, 0.5, person, 0],                       # 긴 변 60px → 38.4 (문턱 32 넘음)
                     [1500, 600, 1520, 640, 0.4, person, 0],                       # 긴 변 40px → 25.6 (문턱 32 미만)
                     [1600, 700, 1620, 740, 0.4, person, 1]], np.float32)          # 작지만 잘린 조각 박스 — 버린다
    monkeypatch.setattr(tiling, "run_component",
                        lambda model, img, comp, **kw: ((whole if comp == "full" else tile).copy(), 0.0))

    def zoom(model, img, boxes, *, zoom, device, classes=None):
        if asked is not None:
            asked.append((zoom, np.asarray(boxes)[:, :4].round().astype(int).tolist()))
        return [again] * len(boxes)

    monkeypatch.setattr(tiling, "zoom_conf", zoom)
    report = labeler_for(cfg, store).run([image_id], tiles=True)
    boxes = sorted((cls[b.cls], round(max(b.w * 2000, b.h * 1000))) for b in store.get_boxes(image_id))
    return boxes, store.get_image(image_id)["model_version"], report


def test_tile_mode_keeps_only_the_small_tile_boxes(cfg, store, add_image, monkeypatch):
    """2026-12-02 사용자 결정 '문턱 32' — 조각에서 나온 박스는 긴 변(통째 입력 1280 기준)이 small_px 미만인 것만 저장한다.
    통째 박스는 크기와 상관없이 그대로. 문턱은 픽셀이 아니라 1280 으로 줄인 크기로 잰다(60px 박스가 38.4 라 빠진다)."""
    asked = []
    boxes, version, report = small_tile_run(cfg, store, add_image, monkeypatch, "s.jpg",
                                            {"imgsz": 1280, "small_px": 32, "verify_px": 0}, asked=asked)
    assert boxes == [("car", 300), ("person", 40)]
    assert version.endswith("+tiles2s32")
    assert report.tiled == 1 and "긴 변 32px 미만 박스" in report.summary()
    assert asked == [] and "확대 확인" not in report.summary()       # verify_px 0 — 확대 확인을 하지 않는다


def test_tile_mode_small_px_zero_takes_every_tile_box(cfg, store, add_image, monkeypatch):
    """small_px 0 은 문턱 없음 — 바꾸기 전 타일 모드처럼 잘리지 않은 조각 박스를 다 받는다(model_version 도 그때 꼴)."""
    boxes, version, _ = small_tile_run(cfg, store, add_image, monkeypatch, "z.jpg",
                                       {"imgsz": 1280, "small_px": 0, "verify_px": 0})
    assert boxes == [("car", 300), ("person", 40), ("person", 60)]
    assert version.endswith("+tiles2")


def test_tile_mode_defaults_are_threshold_32_and_zoom_check_64(cfg, store, add_image, monkeypatch):
    """small_px·verify_px·verify_min_side 를 안 적은 설정도 문턱 32 · 확대 확인 64 · 긴 변 3000 이상만이다(tiling.DEFAULTS — 다른
    프로젝트의 설정에는 이 줄이 없다). 이 장은 2000px 이라 확인하지 않는다(2026-12-12 사용자 결정 '큰 사진에만 남기기').
    확인을 거는 크기로 낮추면 묻는 것은 문턱을 지난·잘리지 않은 조각 박스 하나뿐이다 — 통째의 차·60px·잘린 박스는 묻지 않는다."""
    asked = []
    boxes, version, report = small_tile_run(cfg, store, add_image, monkeypatch, "d.jpg", {}, asked=asked)
    assert boxes == [("car", 300), ("person", 40)] and version.endswith("+tiles2s32v64m3000")
    assert asked == [] and (report.tile_checked, report.tile_rejected) == (0, 0)
    assert "긴 변 3000px 이상 이미지에서 조각이 낸 박스 0개를" in report.summary()
    for side, tag, where in ((2000, "v64m2000", "긴 변 2000px 이상 이미지에서 "), (0, "v64", "")):
        asked = []
        boxes, version, report = small_tile_run(cfg, store, add_image, monkeypatch, f"d{side}.jpg",
                                                {"verify_min_side": side}, asked=asked)
        assert boxes == [("car", 300), ("person", 40)] and version.endswith("+tiles2s32" + tag)
        assert asked == [(64.0, [[1500, 600, 1520, 640]])]
        assert (report.tile_checked, report.tile_rejected) == (1, 0)
        assert f"확대 확인   : {where}조각이 낸 박스 1개를 원본에서 확대(64px)해 다시 보고 0개를 뺐습니다" in report.summary()


def test_tile_box_the_zoomed_look_does_not_confirm_is_not_saved(cfg, store, add_image, monkeypatch):
    """2026-12-02 사용자 화면(야간 사진의 벽 얼룩이 person 으로) — 확대해 다시 봤을 때 같은 자리 신뢰도가 verify_conf(0.25) 미만인
    조각 박스는 저장하지 않는다. 통째가 낸 박스는 그대로다. 문턱은 설정을 따른다(0.05 로 낮추면 0.1 도 통과)."""
    boxes, version, report = small_tile_run(cfg, store, add_image, monkeypatch, "r.jpg", {"verify_min_side": 0}, again=0.1)
    assert boxes == [("car", 300)] and version.endswith("+tiles2s32v64")
    assert (report.tile_checked, report.tile_rejected) == (1, 1)
    assert "1개를 뺐습니다" in report.summary()
    boxes, _, report = small_tile_run(cfg, store, add_image, monkeypatch, "r2.jpg", {"verify_conf": 0.05, "verify_min_side": 0},
                                         again=0.1)
    assert boxes == [("car", 300), ("person", 40)] and report.tile_rejected == 0


@pytest.mark.parametrize("bad", [0, 16, "640", 640.0, True])
def test_bad_tile_imgsz_stops_before_the_model_runs(cfg, store, add_image, bad):
    cfg.raw["predict"] = {"imgsz": 1280, "tiles": {"imgsz": bad}}
    image_id = add_image(f"b{id(bad)}.jpg", status="unlabeled")
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    labeler = labeler_for(cfg, store)
    with pytest.raises(ValueError, match="tiles.imgsz"):
        labeler.run([image_id], tiles=True)
    assert labeler._model.calls == 0 and store.get_boxes(image_id) == []
    labeler.run([image_id])                                        # 통째 모드는 타일 설정을 보지 않는다
    assert labeler._model.sizes == [1280, 1280]                    # 예열 + 그 장 — 통째 모드도 예열한다


# ── 사람이 그려 둔 박스를 남긴다 (2026-12-07 사용자 결정 '1: keep + add') ──────────────────────────────────────────────
# 미라벨 이미지에 손으로 박스를 그린 뒤 자동 라벨링을 돌리면 그 박스가 예측으로 통째로 바뀌어 사라졌다 — 상태는 미라벨 그대로라
# 대상에 들고, 쓰기(store.apply_prediction)가 박스를 통째로 바꿨다. 이제 origin 이 auto 가 아닌 박스(human·seed)는 남기고, 그것과
# 클래스를 가리지 않고 IoU predict.keep_iou(0.5) 이상 겹친 예측만 빼고 더한다(predictor.keep_human_boxes).

def px_box(x1, y1, x2, y2, cls, origin="human", conf=None):
    from autolabel.yolo_io import Box
    return Box(cls, (x1 + x2) / 2 / W, (y1 + y2) / 2 / H, (x2 - x1) / W, (y2 - y1) / H, conf, origin)


def image_with(store, add_image, name, boxes, status="unlabeled"):
    image_id = add_image(name, status=status, size=(W, H), boxes=boxes)
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return image_id


def saved_of(store, image_id):
    return sorted((b.cls, b.origin, None if b.conf is None else round(b.conf, 2)) for b in store.get_boxes(image_id))


def test_hand_drawn_boxes_on_an_unlabeled_image_survive_autolabel(cfg, store, add_image):
    """그 버그를 다시 내는 입력: 미라벨 이미지에 사람이 그린 car(가짜 모델의 car 자리)와 seed 박스(검출이 없는 자리)가 있다.
    고치기 전에는 저장된 박스가 예측 넷뿐이었다(사람 박스 둘이 사라짐)."""
    human = px_box(100, 100, 300, 260, CAR)
    seed = px_box(400, 500, 500, 600, PERSON, origin="seed")
    image_id = image_with(store, add_image, "h1.jpg", [human, seed])
    report = labeler_for(cfg, store).run(statuses=("unlabeled",))
    # car 0.8·0.3 은 사람 car 와 같은 자리라 빠지고(responder 는 차량 겹침 정리로 먼저 빠진다), 사람(IoU 약 0.31)·트럭은 더해진다
    assert saved_of(store, image_id) == sorted([(CAR, "human", None), (PERSON, "seed", None),
                                                (PERSON, "auto", 0.7), (TRUCK, "auto", 0.6)])
    assert (report.processed, report.boxes, report.kept_images, report.kept_boxes, report.keep_dropped) == (1, 2, 1, 2, 2)
    assert "사람이 그린 박스 2개를 1장에서" in report.summary()
    row = store.get_image(image_id)
    assert row["status"] == "pending" and row["uncertainty"] > 0     # 우선순위는 더한 예측의 신뢰도로


def test_an_unreadable_picture_is_an_error_not_an_empty_prediction(cfg, store, add_image):
    """못 읽는 그림이면 Ultralytics(8.4.228)는 예외 없이 결과를 **하나도** 안 준다 — 검출이 없는 그림(결과 하나·박스 0개)과 다르다.
    전에는 같은 것으로 보아 검수 대기의 자동 박스를 지우고 '처리했다' 고 셌다(2026-12-18 외부 리뷰 P1-02)."""
    auto = px_box(400, 500, 500, 600, CAR, origin="auto")
    bad = image_with(store, add_image, "bad.jpg", [auto], status="pending")
    none = image_with(store, add_image, "none.jpg", [auto], status="pending")
    before = store.get_image(bad)
    labeler = labeler_for(cfg, store)
    real = labeler._model.predict

    def predict(source=None, **kw):
        if str(source).endswith("bad.jpg"):
            return iter(())                                        # 결과 0개(그림을 못 읽음)
        res = real(source, **kw)
        if str(source).endswith("none.jpg"):                       # 결과 하나·박스 0개(검출 없음)
            res[0].boxes = results.Boxes(torch.zeros((0, 6)), orig_shape=(H, W))
        return res

    labeler._model.predict = predict
    report = labeler.run(statuses=("pending",))
    assert report.errors == ["bad.jpg: 그림을 읽지 못함"] and report.processed == 1 and report.empty_images == 1
    assert saved_of(store, bad) == [(CAR, "auto", None)] and store.box_history(bad) == []
    assert store.get_image(bad)["rev"] == before["rev"]            # 상태·모델 이름도 그대로
    assert saved_of(store, none) == []                             # 검출이 없는 것은 전과 같이 비운다


def test_live_prediction_says_the_picture_could_not_be_read(cfg, store, add_image, monkeypatch):
    """예측 비교(P)도 같은 빈 결과를 받는다 — 전에는 'list index out of range' 가 화면에 떴다."""
    live = LiveDetector(cfg)
    live._key = ("best.pt",)
    monkeypatch.setattr(live, "_load", lambda device: SimpleNamespace(names=FakeModel.names, predict=lambda **kw: []))
    with pytest.raises(RuntimeError, match="그림을 읽지 못했습니다: bad.jpg"):
        live.predict(Path("bad.jpg"), CLASSES)


def test_a_classification_model_stops_before_it_can_wipe_auto_boxes(cfg, store, add_image):
    """분류 모델(task classify — 결과의 boxes 가 None)로 자동 라벨링하면 멈춘다 (2026-12-19 3차 리뷰 P1-01). 전에는 클래스 이름이
    겹치면(ImageNet 의 'pickup') 클래스 잇기도 지나가고 boxes=None 을 '검출 0개' 로 읽어 검수 대기의 자동 박스를 지웠다."""
    auto = px_box(400, 500, 500, 600, CAR, origin="auto")
    image_id = image_with(store, add_image, "cls.jpg", [auto], status="pending")
    before = store.get_image(image_id)
    labeler = labeler_for(cfg, store)
    labeler._model.task = "classify"
    labeler._model.predict = lambda source=None, **kw: [SimpleNamespace(boxes=None)]
    with pytest.raises(RuntimeError, match="검출 모델이 아닙니다"):
        labeler.run(statuses=("pending",))
    assert saved_of(store, image_id) == [(CAR, "auto", None)] and store.get_image(image_id)["rev"] == before["rev"]


def test_a_result_without_boxes_is_an_error_not_an_empty_prediction(cfg, store, add_image):
    """task 를 모르는 모델이 박스 없는 결과(boxes=None)를 주면 그 장은 오류로 세고 그대로 둔다 — '검출 0개'(박스 0개)와 다르다
    (3차 리뷰 P1-01)."""
    auto = px_box(400, 500, 500, 600, CAR, origin="auto")
    image_id = image_with(store, add_image, "nobox.jpg", [auto], status="pending")
    before = store.get_image(image_id)
    labeler = labeler_for(cfg, store)
    real = labeler._model.predict

    def predict(source=None, **kw):
        res = real(source, **kw)
        if str(source).endswith("nobox.jpg"):
            res[0].boxes = None
        return res

    labeler._model.predict = predict
    report = labeler.run(statuses=("pending",))
    assert report.errors == ["nobox.jpg: 모델이 박스를 내지 않았습니다(검출 모델이 아님) — 이 장은 그대로 둡니다"]
    assert report.processed == 0
    assert saved_of(store, image_id) == [(CAR, "auto", None)] and store.get_image(image_id)["rev"] == before["rev"]


def test_live_prediction_refuses_a_model_without_boxes(cfg, monkeypatch):
    """예측 비교(P)도 박스 없는 결과를 '예측 없음' 으로 보이지 않는다 — 올릴 때 검출 모델인지도 본다(3차 리뷰 P1-01)."""
    from autolabel.predictor import require_detector

    live = LiveDetector(cfg)
    live._key = ("best.pt",)
    monkeypatch.setattr(live, "_load", lambda device: SimpleNamespace(
        names=FakeModel.names, predict=lambda **kw: [SimpleNamespace(boxes=None)]))
    with pytest.raises(RuntimeError, match="박스를 내지 않았습니다"):
        live.predict(Path("p.jpg"), CLASSES)
    with pytest.raises(RuntimeError, match="검출 모델이 아닙니다"):
        require_detector(SimpleNamespace(task="classify"), "yolo11n-cls.pt")
    require_detector(SimpleNamespace(task="detect"), "m.pt")
    require_detector(SimpleNamespace(), "fake.pt")                  # task 를 모르면 지나간다(박스 없는 결과는 위에서 막는다)


def test_overlap_with_a_hand_drawn_box_ignores_the_class(cfg, store, add_image):
    """사람이 같은 차를 truck 으로 그렸으면 그 자리의 car 예측은 클래스가 달라도 더하지 않는다(사람 박스가 정답)."""
    image_id = image_with(store, add_image, "h2.jpg", [px_box(102, 98, 298, 262, TRUCK)])
    labeler_for(cfg, store).run(statuses=("unlabeled",))
    assert saved_of(store, image_id) == sorted([(TRUCK, "human", None), (PERSON, "auto", 0.7), (TRUCK, "auto", 0.6)])


def test_rerunning_pending_replaces_old_predictions_but_keeps_human_ones(cfg, store, add_image):
    """검수 대기를 다시 돌리면(--all·include_pending) 지난 예측(auto)은 이번 예측으로 바뀌고, 사람이 그리거나 고친 박스만 남는다."""
    old_auto = px_box(700, 600, 760, 660, CAR, origin="auto", conf=0.4)
    fixed = px_box(600, 100, 800, 300, TRUCK)                            # 사람이 고친 트럭 — 같은 자리 트럭 예측은 더하지 않는다
    image_id = image_with(store, add_image, "h3.jpg", [old_auto, fixed], status="pending")
    labeler_for(cfg, store).run(statuses=("unlabeled", "pending"))
    assert saved_of(store, image_id) == sorted([(TRUCK, "human", None), (CAR, "auto", 0.8), (CAR, "auto", 0.3),
                                                (PERSON, "auto", 0.7)])


def test_when_every_prediction_overlaps_a_hand_box_the_image_ranks_low(cfg, store, add_image, monkeypatch):
    """예측이 모두 사람 박스에 겹쳐 빠지면 conf 없는 박스뿐 — 우선순위 0(scoring: 사람이 손본 라벨). '검출 0' 으로도 세지 않는다."""
    image_id = image_with(store, add_image, "h4.jpg", [px_box(100, 100, 300, 260, CAR)])
    labeler = labeler_for(cfg, store)
    labeler._model.predict = lambda source=None, **kw: [SimpleNamespace(boxes=results.Boxes(
        torch.tensor([[101, 99, 301, 259, 0.9, CAR]], dtype=torch.float32), orig_shape=(H, W)))]
    report = labeler.run(statuses=("unlabeled",))
    assert saved_of(store, image_id) == [(CAR, "human", None)]
    assert store.get_image(image_id)["uncertainty"] == 0.0
    assert (report.boxes, report.empty_images, report.keep_dropped) == (0, 0, 1)


def test_boxes_edited_while_merging_are_not_overwritten(cfg, store, add_image, monkeypatch):
    """합칠 박스를 읽는 바로 그때 사람이 박스를 고쳐도 덮지 않는다 — 읽기는 쓰기 트랜잭션 밖이지만 쓰기가 편집 버전(rev)을 견줘
    '바뀐 장' 으로 건너뛴다. 읽기를 갈아 끼워 그 사이에 저장이 끼어들게 만든다."""
    from autolabel.store import Store

    image_id = image_with(store, add_image, "h5.jpg", [px_box(100, 100, 300, 260, CAR)])
    edited = [px_box(10, 10, 50, 50, PERSON)]
    real = Store.get_boxes

    def read_then_edit(self, iid):
        got = real(self, iid)
        self.set_boxes(iid, edited)                 # 읽은 직후 사람이 저장했다
        return got

    monkeypatch.setattr(Store, "get_boxes", read_then_edit)
    report = labeler_for(cfg, store).run(statuses=("unlabeled",))
    monkeypatch.setattr(Store, "get_boxes", real)
    assert report.skipped_changed == 1 and report.processed == 0
    assert saved_of(store, image_id) == [(PERSON, "human", None)]
    assert store.get_image(image_id)["status"] == "unlabeled"


def test_keep_iou_default_matches_config_yaml_and_bad_value_stops_before_the_model(cfg, store, add_image):
    import yaml

    from autolabel.predictor import KEEP_IOU

    shipped = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))
    assert shipped["predict"]["keep_iou"] == KEEP_IOU
    image_id = image_with(store, add_image, "h6.jpg", [px_box(100, 100, 300, 260, CAR)])
    for bad in (0, 1.5, "x"):
        cfg.raw["predict"] = {"keep_iou": bad}
        labeler = labeler_for(cfg, store)
        with pytest.raises(ValueError, match="keep_iou"):
            labeler.run(statuses=("unlabeled",))
        assert labeler._model.calls == 0
    assert saved_of(store, image_id) == [(CAR, "human", None)]
