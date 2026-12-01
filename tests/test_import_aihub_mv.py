"""tools/import_aihub_mv.py — AI Hub '다각도 CCTV 생활안전' 영상의 키프레임을 검수 대기로 넣는다 (2026-11-30).

이 데이터에는 카메라 번호가 없고 장소 번호(P)뿐이라 **장소 하나 = 카메라 키 하나**로 넣는다(사용자 결정). 여기서 지키는 것:
라벨 읽기(탈것 종류·버리는 박스), zip 안 영상에서 그 프레임 읽기, 장소마다 사건 종류를 번갈아 사건당 한 장, 붐비는 화면·다른
AI Hub 데이터와 같은 자리 건너뛰기, 장소가 다른데 같은 자리인 짝 알리기, 장소째 키(다시 돌리면 같은 키), 넣기와 되돌리기, 보기만이
아무것도 안 쓰는지. 영상은 임시 폴더에서 OpenCV 로 만든 작은 mp4 이고 모델은 가짜다 — 실제 데이터·GPU·가중치는 쓰지 않는다.
"""

from __future__ import annotations

import json
import random
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from autolabel.ingest import ingest
from autolabel.provenance import load_cameras

from helpers import CLASSES, ROOT

sys.path.insert(0, str(ROOT / "tools"))
import import_aihub_mv as mv  # noqa: E402
import label_qa_claude as lqc  # noqa: E402

torch = pytest.importorskip("torch")
results = pytest.importorskip("ultralytics.engine.results")
cv2 = pytest.importorskip("cv2")

CAR = CLASSES.index("car")
W, H = 320, 184                          # 가짜 영상 크기
N_FRAMES = 12
BOX = [100, 40, 140, 140]                # 주인공 박스(높이 100)
SMALL = [100, 40, 140, 70]               # 높이 30 — min_height 40 에 못 미친다


# ───────────────────────────── 라벨 ─────────────────────────────

def test_kind_comes_from_the_event_class_or_a_single_vehicle_word():
    assert mv.kind_of("오토바이 인도 주행", "") == "motorcycle"
    assert mv.kind_of("전동킥보드 앞뒤 2인 탑승", "자전거") == "scooter"         # 사건 종류가 정하면 글은 안 본다
    assert mv.kind_of("이륜 이동수단 운전자 1인 헬멧 미착용", "사람1이 오토바이를 운전") == "motorcycle"
    assert mv.kind_of("이륜 이동수단 운전자 1인 헬멧 미착용", "사람1이 오토바이를 타다가 자전거") is None
    assert mv.kind_of("이륜 이동수단 탑승자 일부 또는 전체 헬멧 미착용", "사람1이 걸어감") is None


def test_boxes_are_clipped_and_bad_ones_dropped():
    assert mv.clean_box([10, 20, 50, 80], W, H) == (10.0, 20.0, 50.0, 80.0)
    assert mv.clean_box([300, 20, 340, 80], W, H) == (300.0, 20.0, 320.0, 80.0)    # 반이 남아 자른다
    assert mv.clean_box([310, 20, 350, 80], W, H) is None                          # 1/4 만 남는다
    for bad in ([50, 20, 10, 80], [10, 20, 10, 80], [10, float("nan"), 50, 80], [10, 20, 50], "x", [True, 0, 5, 5]):
        assert mv.clean_box(bad, W, H) is None, bad


# ───────────────────────────── 가짜 데이터 ─────────────────────────────

def scene_array(scene: int) -> np.ndarray:
    """장면 번호로 정해지는 다각형·선 무늬(tests/test_import_aihub_pm.py 의 frame_bytes 와 같은 방식 — 칸 무늬면 윤곽 방향이
    장면마다 같아져 전부 같은 자리가 된다)."""
    rng = np.random.default_rng(scene)
    im = Image.new("L", (W, H), int(rng.integers(90, 150)))
    dr = ImageDraw.Draw(im)
    for _ in range(45):
        cx, cy, r = rng.integers(0, W), rng.integers(0, H), rng.integers(8, 40)
        ang = np.sort(rng.uniform(0, 2 * np.pi, int(rng.integers(3, 6))))
        dr.polygon([(float(cx + r * np.cos(t)), float(cy + r * np.sin(t))) for t in ang], fill=int(rng.integers(20, 236)))
    for _ in range(12):
        x1, y1, x2, y2 = (int(v) for v in (rng.integers(0, W), rng.integers(0, H), rng.integers(0, W), rng.integers(0, H)))
        dr.line((x1, y1, x2, y2), fill=int(rng.integers(180, 256)), width=int(rng.integers(2, 5)))
    return np.asarray(im.convert("RGB"))[:, :, ::-1].copy()


def video_bytes(tmp: Path, scene: int, cars: int) -> bytes:
    """N_FRAMES 장짜리 mp4. 왼쪽 위 32×32 칸 = 가짜 모델이 낼 차 수(× 20), 오른쪽 위 32×32 칸 = 프레임 번호(× 20)."""
    p = tmp / "v.mp4"
    out = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"mp4v"), 30, (W, H))
    assert out.isOpened()
    base = scene_array(scene)
    for i in range(N_FRAMES):
        f = base.copy()
        f[:32, :32] = cars * 20
        f[:32, -32:] = i * 20
        out.write(f)
    out.release()
    data = p.read_bytes()
    p.unlink()
    return data


def cars_from_marker(img) -> list:
    n = int(round(float(img[:32, :32].mean()) / 20))
    return [[200 + 4 * k, 150, 230 + 4 * k, 180, 0.9 - 0.01 * k, CAR] for k in range(n)]


def frame_marker(img) -> int:
    return int(round(float(img[:32, -32:].mean()) / 20))


def event_json(event_class: str, place: str, cams: dict, cot: str = "사람1이 이동함", size=(W, H)) -> bytes:
    """cams: {view: (키프레임들, 박스들)}. size 는 라벨에 적을 화면 크기(영상은 늘 W×H)."""
    videos, caption, evidence = [], {}, {}
    for view, (frames, boxes) in cams.items():
        videos.append({"filename": f"{{event}}_{view}.mp4", "width": size[0], "height": size[1], "date": "2025-08-06",
                       "time": "15:34:55", "length": 0.4, "cctv_distribution": place, "cctv_camera": "CDO-X",
                       "cctv_angle": "A180", "source": "or", "view": view})
        caption[view] = {"caption_text": "", "cot": {"1단계": cot}}
        evidence[view] = {"frame_id": frames, "obj_id": ["1"] * len(frames), "obj_bbox": boxes,
                          "obj_label": ["human"] * len(frames)}
    return json.dumps({"videos": videos, "annotations": {"event_class": event_class, "caption": caption,
                                                         "evidence": evidence}}, ensure_ascii=False).encode("utf-8")


MOTO, SCOOT, BIKE, HELMET = "오토바이 인도 주행", "전동킥보드 인도 주행", "자전거 인도 주행", "이륜 이동수단 운전자 1인 헬멧 미착용"
# 사건: (부분, 종류, 장소, {카메라: (장면, 차 수, 키프레임들, 박스들)}, CoT)
EVENTS = {
    "ms_e0001": ("Training", MOTO, "P1", {"c1": (1, 1, [2, 5], [BOX, BOX]), "c2": (1, 1, [3], [BOX])}, ""),
    "ms_e0002": ("Training", MOTO, "P1", {"c1": (1, 9, [4], [BOX]), "c2": (1, 9, [4], [BOX])}, ""),       # 붐빈다
    "es_e0003": ("Training", SCOOT, "P1", {"c1": (1, 0, [6], [BOX]), "c2": (1, 0, [7], [BOX])}, ""),
    "md_e0004": ("Training", HELMET, "P1", {"c1": (1, 2, [8], [BOX]), "c2": (1, 2, [9], [BOX])}, "오토바이를 운전"),
    "md_e0005": ("Training", HELMET, "P1", {"c1": (1, 0, [8], [BOX]), "c2": (1, 0, [9], [BOX])}, "오토바이와 자전거"),
    "ms_e0006": ("Training", MOTO, "P1", {"c1": (1, 0, [2], [SMALL]), "c2": (1, 0, [3], [SMALL])}, ""),  # 박스가 작다
    # 킥보드를 둘 더 — 종류 둘이 사건 둘씩이라야 '번갈아' 가 어느 종류 순서에서든 드러난다
    "es_e0007": ("Training", SCOOT, "P1", {"c1": (1, 0, [1], [BOX]), "c2": (1, 0, [1], [BOX])}, ""),
    "es_e0008": ("Training", SCOOT, "P1", {"c1": (1, 0, [11], [BOX]), "c2": (1, 0, [11], [BOX])}, ""),
    # P2 는 c1 만 쓸 수 있다(c2 박스는 작다) — '다른 AI Hub 그림과 같은 자리' 를 정해진 대로 만들려고
    "bs_e0010": ("Validation", BIKE, "P2", {"c1": (22, 0, [3], [BOX]), "c2": (23, 0, [3], [SMALL])}, ""),
    "st_e0011": ("Validation", "전동킥보드 앞뒤 2인 탑승", "P2", {"c1": (22, 1, [10], [BOX]), "c2": (23, 1, [10], [SMALL])}, ""),
    # P3 의 c1 은 P1 의 두 카메라와 같은 화면(장면 1) — 장소가 다른데 같은 자리. P3 의 c2 박스는 둘 다 버려진다
    "ms_e0020": ("Training", MOTO, "P3", {"c1": (1, 0, [5], [BOX]), "c2": (24, 0, [5, 6], [[305, 20, 345, 120], [0, 0, 0, 0]])}, ""),
}


@pytest.fixture(scope="module")
def aihub(tmp_path_factory):
    """작은 AI Hub 폴더 — 부분마다 원천 zip(mp4)·라벨 zip(Json), 깨진 Json 하나, 영상이 없는 사건 하나."""
    tmp = tmp_path_factory.mktemp("mv")
    root = tmp / "2.데이터(NIA)"
    zips: dict[tuple[str, str], zipfile.ZipFile] = {}

    def z(subset: str, kind: str) -> zipfile.ZipFile:
        if (subset, kind) not in zips:
            d = root / subset / (mv.VIDEO_DIR if kind == "S" else mv.LABEL_DIR)
            d.mkdir(parents=True, exist_ok=True)
            zips[subset, kind] = zipfile.ZipFile(d / f"{subset[0]}{kind}_묶음.zip", "w", zipfile.ZIP_DEFLATED)
        return zips[subset, kind]

    for event, (subset, cls, place, cams, cot) in EVENTS.items():
        spec = {v: (frames, boxes) for v, (_, _, frames, boxes) in cams.items()}
        z(subset, "L").writestr(f"{event}/{event}.json", event_json(cls, place, spec, cot).replace(b"{event}", event.encode()))
        for v, (scene, cars, _, _) in cams.items():
            z(subset, "S").writestr(f"{event}/{event}_{v}.mp4", video_bytes(tmp, scene, cars))
    z("Training", "L").writestr("zz_e0099/zz_e0099.json", b"{broken")
    z("Training", "L").writestr("ms_e0098/ms_e0098.json",                       # 영상이 zip 에 없다
                                event_json(MOTO, "P4", {"c1": ([1], [BOX])}).replace(b"{event}", b"ms_e0098"))
    z("Training", "L").writestr("ms_e0097/ms_e0097.json",                       # 라벨의 화면 크기가 영상과 다르다
                                event_json(MOTO, "P5", {"c1": ([1], [BOX])}, size=(2 * W, 2 * H))
                                .replace(b"{event}", b"ms_e0097"))
    z("Training", "S").writestr("ms_e0097/ms_e0097_c1.mp4", video_bytes(tmp, 25, 0))
    for f in zips.values():
        f.close()
    return root


class FakeModel:
    names = dict(enumerate(CLASSES))

    def predict(self, source=None, **kw):
        dets = torch.tensor(cars_from_marker(source), dtype=torch.float32).reshape(-1, 6)
        return [SimpleNamespace(boxes=results.Boxes(dets, orig_shape=source.shape[:2]))]


def labeler(cfg):
    return mv.pm.Labeler(cfg, list(CLASSES), None, "cpu", model=FakeModel())


def run(cfg, store, root, *, per_place=2, seed=7, places=None, hints=True):
    views, _ = mv.read_labels(root)
    old = mv.existing(store)
    rng = random.Random(seed)
    order = mv.event_order(views, rng, min_height=40.0, taken=old.events, places=places)
    videos = mv.Videos(root)
    try:
        picks, report = mv.choose(order, videos, labeler(cfg), rng, per_place=per_place, min_height=40.0,
                                  max_boxes=5, foreign=old.foreign, hints=hints, log=lambda *_: None)
    finally:
        videos.close()
    keys, new = mv.assign_keys(cfg, store, picks)
    return picks, report, keys, new


# ───────────────────────────── 읽기 ─────────────────────────────

def test_labels_are_read_from_both_subsets_with_what_was_dropped(aihub):
    views, why = mv.read_labels(aihub)
    assert len({v.event for v in views}) == len(EVENTS) + 2                      # + 영상이 없는 것·크기가 다른 것
    assert {v.subset for v in views if v.place == "P2"} == {"Validation"}
    assert why == {"Json 을 못 읽음": 1, "버린 키프레임(박스·번호)": 2}            # ms_e0020 c2 의 둘
    v = next(v for v in views if (v.event, v.view) == ("ms_e0001", "c1"))
    assert (v.file, v.place, v.kind, v.w, v.h) == ("ms_e0001_c1.mp4", "P1", "motorcycle", W, H)
    assert v.keys == ((2, (100.0, 40.0, 140.0, 140.0)), (5, (100.0, 40.0, 140.0, 140.0)))
    assert v.start.isoformat() == "2025-08-06T15:34:55+09:00"
    assert next(v for v in views if v.event == "md_e0004").kind == "motorcycle"
    assert next(v for v in views if v.event == "md_e0005").kind is None


def test_the_asked_frame_comes_out_of_the_zip(aihub):
    videos = mv.Videos(aihub)
    tmp = videos.tmp
    try:
        for frame in (0, 5, 11):
            img, fps = videos.frame("ms_e0001_c1.mp4", frame)
            assert img.shape == (H, W, 3) and fps == 30.0
            assert frame_marker(img) == frame
        assert videos.frame("ms_e0098_c1.mp4", 1) is None and not videos.has("ms_e0098_c1.mp4")
        assert not list(tmp.iterdir())                                           # 푼 영상은 읽고 지운다
    finally:
        videos.close()
    assert not tmp.exists()


def test_events_alternate_classes_and_leave_out_taken_unknown_and_small(aihub):
    views, _ = mv.read_labels(aihub)
    order = mv.event_order(views, random.Random(3), min_height=40.0, taken={"es_e0003"})
    p1 = [cams[0].event for cams in order["P1"]]
    # 가져간 것·종류 모름·박스가 작은 것 빼고
    assert sorted(p1) == ["es_e0007", "es_e0008", "md_e0004", "ms_e0001", "ms_e0002"]
    for seed in range(6):                                                        # 종류를 번갈아 — 어느 종류 순서에서든
        p1 = [cams[0].event_class for cams in mv.event_order(views, random.Random(seed), min_height=40.0,
                                                               taken={"es_e0003"})["P1"]]
        assert len(set(p1[:3])) == 3 and len(set(p1[3:])) == 2, (seed, p1)
    assert [v.view for v in order["P2"][0]] == ["c1"]                            # 박스가 작은 카메라는 빼고
    assert [v.view for v in order["P3"][0]] == ["c1"]                            # 박스를 다 버린 카메라도
    assert list(order) == ["P1", "P2", "P3", "P4", "P5"]
    assert list(mv.event_order(views, random.Random(3), min_height=40.0, taken=set(), places={"P2"})) == ["P2"]


# ───────────────────────────── 고르기 ─────────────────────────────

def test_one_frame_per_event_per_place_crowded_skipped(cfg, store, aihub):
    picks, report, keys, new = run(cfg, store, aihub, per_place=6)                # 몫이 넉넉해 P1 의 여섯을 다 읽는다
    by_place = {}
    for p in picks:
        by_place.setdefault(p.place, []).append(p.view.event)
    # ms_e0002 는 차 9대 — 붐빈다
    assert sorted(by_place["P1"]) == ["es_e0003", "es_e0007", "es_e0008", "md_e0004", "ms_e0001"]
    assert report["P1"]["붐빔"] == 1 and report["P1"]["고름"] == 5
    assert sorted(by_place["P2"]) == ["bs_e0010", "st_e0011"] and by_place["P3"] == ["ms_e0020"]
    assert report["P4"] == {"후보 사건": 1, "영상 없음": 1, "고름": 0}
    assert report["P5"] == {"후보 사건": 1, "화면 크기가 라벨과 다름": 1, "고름": 0}
    for p in picks:
        assert (p.w, p.h) == (W, H) and p.frame in dict(p.view.keys)
        img = cv2.imdecode(np.frombuffer(p.data, np.uint8), cv2.IMREAD_COLOR)
        assert frame_marker(img) == p.frame                                      # 고른 키프레임 그대로
        assert p.stem == f"{p.view.event}_{p.view.view}_f{p.frame:05d}"
        got = datetime.fromisoformat(p.captured_at) - p.view.start                # 라벨의 시작 + 프레임/fps
        assert abs(got.total_seconds() - p.frame / 30) < 0.001 and p.captured_at.endswith("+09:00")
        kind = p.view.kind
        assert sorted(CLASSES[b.cls] for b in p.boxes if b.origin == "aihub") == sorted(["person", kind])
        assert sum(b.origin == "auto" for b in p.boxes) == len(p.preds)
    assert keys == {"P1": "ah-0001", "P2": "ah-0002", "P3": "ah-0003"} and new == ["P1", "P2", "P3"]
    assert [p.camera for p in picks] == [keys[p.place] for p in picks]
    again, *_ = run(cfg, store, aihub, per_place=6)
    assert [p.stem for p in again] == [p.stem for p in picks]                    # 같은 씨앗이면 같은 프레임


def test_no_hints_keeps_only_model_boxes_but_the_sheet_still_has_the_aihub_box(cfg, store, aihub, tmp_path):
    picks, *_ = run(cfg, store, aihub, per_place=1, places={"P1"}, hints=False)
    assert picks and all(b.origin == "auto" for p in picks for b in p.boxes)
    assert all(len(p.pm) == 1 for p in picks)
    sheets = mv.pm.write_sheets(picks, list(CLASSES), tmp_path, "t")
    assert len(sheets) == 1 and sheets[0].stat().st_size > 0


def test_a_place_that_matches_another_aihub_dataset_is_skipped(cfg, store, aihub):
    """DB 에 PM 그림(다른 데이터)으로 P2 의 c1 과 같은 화면이 있으면 그 후보는 건너뛴다."""
    f = cfg.unlabeled / "ah-0001" / "T000001_000_0001_C_D_F_1.jpg"
    f.parent.mkdir(parents=True)
    ok, enc = cv2.imencode(".jpg", scene_array(22))
    f.write_bytes(enc.tobytes())
    store.ingest_batch([{"path": str(f.resolve()), "source": "aihub_pm", "width": W, "height": H, "status": "pending",
                         "boxes": [], "uncertainty": 0.0, "model_version": "x", "camera": "ah-0001"}])
    picks, report, keys, new = run(cfg, store, aihub, per_place=3)
    assert not [p for p in picks if p.place == "P2"]
    assert report["P2"]["다른 AI Hub 그림과 같은 자리"] == 2
    assert keys["P1"] == "ah-0002"                                               # ah-0001 은 쓰인 키


def test_same_scene_in_different_places_is_reported_not_skipped(aihub):
    videos = mv.Videos(aihub)
    try:
        def pick(place, file, frame):
            ok, enc = cv2.imencode(".jpg", videos.frame(file, frame)[0])
            return SimpleNamespace(place=place, scene=mv.pm.scene_of(enc.tobytes()))
        a, b, c, d = (pick("P1", "ms_e0001_c1.mp4", 2), pick("P3", "ms_e0020_c1.mp4", 5),
                      pick("P2", "bs_e0010_c1.mp4", 3), pick("P1", "es_e0003_c1.mp4", 6))
    finally:
        videos.close()
    pairs = mv.cross_pairs([a, b, c, d])
    assert {(x.place, y.place) for x, y in pairs} == {("P1", "P3"), ("P3", "P1")} and len(pairs) == 2   # 같은 장소끼리는 안 견줌


# ───────────────────────────── 넣기 ─────────────────────────────

def test_apply_writes_files_place_cameras_and_pending_rows_and_rerun_reuses_the_key(cfg, store, aihub, tmp_path,
                                                                                   monkeypatch):
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    picks, _, keys, new = run(cfg, store, aihub, per_place=1)
    monkeypatch.setattr(mv, "resolve", lambda p: tmp_path / p)              # 목록을 저장소의 runs/ 가 아니라 임시 폴더에
    n, manifest = mv.apply(cfg, store, picks, new, "fake+aihub", "20261130_000000")
    assert n == len(picks) == 3 and manifest == tmp_path / "runs" / "aihub_mv" / "import_20261130_000000.tsv"
    cams = load_cameras(cfg.cameras)
    assert sorted(cams) == ["ah-0001", "ah-0002", "ah-0003", "hw-01"]
    assert {k: (c.kind, c.place, c.split) for k, c in cams.items() if k != "hw-01"} == {
        "ah-0001": ("dataset", "AI Hub 다각도 CCTV P1", None), "ah-0002": ("dataset", "AI Hub 다각도 CCTV P2", None),
        "ah-0003": ("dataset", "AI Hub 다각도 CCTV P3", None)}
    assert len(list((cfg.db.parent / "backups").glob("cameras_*.yaml"))) == 1
    with store.connect() as con:
        rows = {r["name"]: r for r in con.execute("SELECT * FROM images")}
    for p in picks:
        r = rows[f"{p.stem}.jpg"]
        assert (r["source"], r["status"], r["camera"], r["domain"], r["captured_at"]) == \
            ("aihub_mv", "pending", p.camera, "cctv", p.captured_at)
        f = cfg.unlabeled / p.camera / f"{p.stem}.jpg"
        assert Path(r["path"]) == f.resolve() and f.read_bytes() == p.data
        assert sorted((b.cls, b.origin) for b in store.get_boxes(r["id"])) == sorted((b.cls, b.origin) for b in p.boxes)
        assert lqc.local_only(r["source"], "cam-x") and lqc.local_only("collected", r["camera"])   # 밖으로 안 보낸다
    assert len(manifest.read_text("utf-8").splitlines()) == 1 + len(picks)
    assert ingest(cfg, store).unlabeled_already == 3                           # scan 은 이미 아는 경로로 건너뛴다

    more, report, keys2, new2 = run(cfg, store, aihub, per_place=3)
    assert new2 == [] and {p.camera for p in more if p.place == "P1"} == {"ah-0001"}      # 같은 장소는 같은 키
    assert not {p.view.event for p in more} & {p.view.event for p in picks}               # 넣은 사건은 다시 안 고른다
    assert "P3" not in report and "ms_e0020" not in {p.view.event for p in more}          # P3 의 사건은 하나뿐이었다


def test_failed_apply_puts_files_and_cameras_back(cfg, store, aihub, monkeypatch):
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    before = cfg.cameras.read_bytes()
    picks, _, _, new = run(cfg, store, aihub, per_place=1)

    def boom(items, **kw):
        raise RuntimeError("디스크가 찼다")

    monkeypatch.setattr(store, "ingest_batch", boom)
    with pytest.raises(RuntimeError, match="디스크"):
        mv.apply(cfg, store, picks, new, "fake+aihub", "20261130_000001")
    assert cfg.cameras.read_bytes() == before
    assert not list(cfg.unlabeled.rglob("*.jpg")) and not list(cfg.unlabeled.glob("ah-*"))
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM images").fetchone()[0] == 0


def scan_first(cfg, store, monkeypatch, then=None):
    """그림을 쓴 뒤 DB 에 넣기 직전에 폴더 스캔이 끼어든다(다른 프로세스의 스캔 — 서버의 ingest_lock 으로는 못 막는다)."""
    real = store.ingest_batch
    scanning = []

    def raced(items, **kw):
        if scanning:                                                    # 스캔 자신의 넣기
            return real(items, **kw)
        scanning.append(1)
        assert ingest(cfg, store).unlabeled_images == len(items)        # 스캔이 이번 그림을 미라벨로 먼저 등록한다
        scanning.clear()
        if then:
            then()
        return real(items, **kw)

    monkeypatch.setattr(store, "ingest_batch", raced)


def test_a_folder_scan_between_writing_and_ingesting_does_not_lose_the_boxes(cfg, store, aihub, tmp_path, monkeypatch):
    """2026-12-01 GPT-6.2 Astra 리뷰 — 전에는 스캔이 먼저 넣은 행에 `ON CONFLICT DO NOTHING` 이라 박스 없는 미라벨로 남고 '넣었다'."""
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    picks, _, _, new = run(cfg, store, aihub, per_place=1)
    monkeypatch.setattr(mv, "resolve", lambda p: tmp_path / p)
    scan_first(cfg, store, monkeypatch)
    n, _ = mv.apply(cfg, store, picks, new, "fake+aihub", "20261201_000000")
    assert n == len(picks) == 3
    with store.connect() as con:
        rows = {r["name"]: r for r in con.execute("SELECT * FROM images")}
    assert len(rows) == 3
    for p in picks:
        r = rows[f"{p.stem}.jpg"]
        assert (r["source"], r["status"], r["camera"], r["domain"], r["model_version"]) == \
            ("aihub_mv", "pending", p.camera, "cctv", "fake+aihub")
        assert sorted((b.cls, b.origin) for b in store.get_boxes(r["id"])) == sorted((b.cls, b.origin) for b in p.boxes)
        assert store.get_boxes(r["id"])                                     # 박스가 있는 그림들이다


def test_a_scanned_row_someone_already_edited_stops_the_import_and_keeps_its_file(cfg, store, aihub, tmp_path, monkeypatch):
    """스캔이 넣은 행을 그새 사람이 손댔으면 덮지 않는다(IngestConflict — 이번 묶음은 한 줄도 안 씀). DB 가 가리키는 그림과
    그 카메라 등록은 지우지 않는다 — 지우면 파일 없는 행이 되고 정리 뒤의 prune 이 그 행을 지운다."""
    from autolabel.store import IngestConflict
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    picks, _, _, new = run(cfg, store, aihub, per_place=1)
    monkeypatch.setattr(mv, "resolve", lambda p: tmp_path / p)

    def approve_one():
        with store.connect() as con:
            con.execute("UPDATE images SET status='approved' WHERE name=?", (f"{picks[0].stem}.jpg",))

    scan_first(cfg, store, monkeypatch, approve_one)
    with pytest.raises(IngestConflict):
        mv.apply(cfg, store, picks, new, "fake+aihub", "20261201_000001")
    with store.connect() as con:
        rows = con.execute("SELECT name, path, status, source, camera FROM images").fetchall()
    assert sorted(r["status"] for r in rows) == ["approved", "unlabeled", "unlabeled"]   # 스캔이 넣은 그대로 — 덮지 않았다
    assert all(r["source"] == "collected" for r in rows)
    assert all(Path(r["path"]).is_file() for r in rows)                                 # 파일 없는 행이 없다
    assert set(load_cameras(cfg.cameras)) == {"hw-01"} | {r["camera"] for r in rows}    # 그 카메라 등록도 남았다


def test_the_domain_goes_in_with_the_rows(cfg, store, aihub, tmp_path, monkeypatch):
    """도메인은 행과 같은 트랜잭션 — 전에는 따로 부른 set_domain 만 실패하면 행은 들어가고 도메인은 비어, 그 사건이 다시
    고르기에서 빠진 채 남았다(2026-12-01, GPT-6.2 Astra 리뷰)."""
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    picks, _, _, new = run(cfg, store, aihub, per_place=1)
    monkeypatch.setattr(mv, "resolve", lambda p: tmp_path / p)

    def locked(*a, **kw):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(store, "set_domain", locked)
    n, _ = mv.apply(cfg, store, picks, new, "fake+aihub", "20261201_000002")
    with store.connect() as con:
        assert [r[0] for r in con.execute("SELECT domain FROM images")] == ["cctv"] * n == ["cctv"] * 3


def test_looking_only_writes_nothing_but_the_preview(cfg, store, aihub, monkeypatch, capsys):
    import yaml

    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    cfg.cameras.write_text("cameras:\n  hw-01:\n    kind: cctv\n    place: 어딘가\n    split:\n", "utf-8")
    db_before, cams_before = cfg.db.read_bytes(), cfg.cameras.read_bytes()
    real = mv.pm.Labeler
    monkeypatch.setattr(mv.pm, "Labeler", lambda c, classes, w, d: real(c, classes, w, d, model=FakeModel()))
    monkeypatch.setattr(sys, "argv", ["import_aihub_mv.py", "--config", str(cfg.path), "--root", str(aihub),
                                      "--per-place", "1", "--max-boxes", "5", "--min-height", "40"])
    assert mv.main() == 0
    said = capsys.readouterr().out
    assert "합계 3장" in said and "보기만 했다" in said and "P1–P3 1" in said
    assert cfg.db.read_bytes() == db_before and cfg.cameras.read_bytes() == cams_before
    assert not list(cfg.unlabeled.glob("ah-*")) and not (cfg.db.parent / "backups").exists()
    out = cfg.db.parent / "aihub_mv"
    assert len(list(out.glob("preview_*_01.jpg"))) == 1
    tsv = next(out.glob("preview_*.tsv")).read_text("utf-8")
    assert "place_a\tname_a\tplace_b\tname_b" in tsv

    monkeypatch.setattr(sys, "argv", ["import_aihub_mv.py", "--config", str(cfg.path), "--root", str(aihub / "없음")])
    with pytest.raises(SystemExit, match="라벨링데이터"):
        mv.main()


def test_the_source_is_kept_on_this_pc():
    assert mv.SOURCE in lqc.LOCAL_ONLY_SOURCES
    assert mv.pm.SOURCE in lqc.LOCAL_ONLY_SOURCES
