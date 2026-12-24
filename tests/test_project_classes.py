"""새 프로젝트를 시작 모델에서 만들기 — 모델 출력 번호와 프로젝트 클래스 번호 잇기 (2026-11-29, classmap.py·projects.py).

지키는 것:
- 모델의 일부 클래스만 고르면 모델 번호와 프로젝트 번호가 달라진다 — 예측은 프로젝트 번호로, 고르지 않은 클래스는 버린다.
- 이름을 바꿔 가져온 클래스(Objects365 의 `traffic cone` → `cone`)는 프로젝트 설정의 `class_map` 에 남아, 프로젝트를 다시 열어도
  같은 클래스로 저장된다.
- 가중치를 바꾸면(다른 순서의 모델·프로젝트로 학습한 모델) **그 모델의 names 로 다시 잇는다** — 옛 모델의 출력 번호를 쓰지 않는다.
- 만들 때의 규칙(classmap.plan_classes) · 목록 파일·설정·DB · 서버의 만들기·붙이기·별칭 키 막기.

모델은 가짜다 — `test_predictor.py` 처럼 정해 둔 검출을 Ultralytics 의 `Boxes` 로 돌려준다. 체크포인트 읽기
(`classmap.read_model_info`)도 가짜로 바꾼다 — 진짜 읽기는 마지막 테스트가 아주 작은 진짜 체크포인트로 한 번 본다.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from autolabel import classmap
from autolabel import config as config_mod
from autolabel.classmap import build_class_map, check_class_map, plan_classes, plan_model_change
from autolabel.config import Config
from autolabel.predictor import AutoLabeler, LiveDetector
from autolabel.projects import Project, create_project, load_projects
from autolabel.store import Store

torch = pytest.importorskip("torch")
results = pytest.importorskip("ultralytics.engine.results")

W, H = 1000, 800
COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 9: "traffic light"}
O365 = {0: "Person", 1: "Car", 2: "Traffic cone", 3: "Truck", 4: "Pickup Truck", 5: "Ambulance", 6: "Fire Truck"}


class FakeModel:
    """names 와 검출(x1 y1 x2 y2 conf 모델번호, 픽셀)을 정해 둔 모델."""

    def __init__(self, names: dict[int, str], dets: list[list[float]]):
        self.names = dict(names)
        self.dets = dets

    def predict(self, source=None, **kw):
        t = torch.tensor(self.dets, dtype=torch.float32).reshape(-1, 6)
        return [SimpleNamespace(boxes=results.Boxes(t, orig_shape=(H, W)))]


def new_image(store: Store, folder: Path, name: str) -> int:
    path = folder / "img" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")                  # run 은 파일이 있는지만 본다 — 읽는 것은 가짜 모델이다
    store.ingest_batch([{"path": str(path), "source": "collected", "width": W, "height": H,
                         "status": "unlabeled", "boxes": [], "camera": None}])
    with store.connect() as con:
        return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])


def label_with(cfg: Config, store: Store, model: FakeModel, image_id: int):
    labeler = AutoLabeler(cfg, store)
    labeler._model = model                  # YOLO 를 올리지 않는다
    report = labeler.run([image_id])
    return report, sorted((b.cls, round(b.conf, 2)) for b in store.get_boxes(image_id))


def far(i: int) -> list[float]:
    """서로 안 겹치는 자리의 박스(차량 겹침 정리에 안 걸리게)."""
    x = 20 + i * 110
    return [x, 100, x + 90, 200]


# ───────────────────────────── 잇는 규칙 ─────────────────────────────

def test_class_map_uses_names_then_aliases_and_drops_the_rest():
    ours = ["car", "person", "cone"]
    assert build_class_map(COCO, ours) == {0: 1, 2: 0}                      # 이름이 같은 것만, 번호는 프로젝트 순서
    assert build_class_map(O365, ours, {"Traffic cone": "cone"}) == {0: 1, 1: 0, 2: 2}   # 대소문자 무시 + 별칭
    assert build_class_map(O365, ours, {"traffic CONE ": "Cone"}) == {0: 1, 1: 0, 2: 2}  # 별칭도 빈칸·대소문자 무시
    # 프로젝트로 학습한 모델(names = 프로젝트 이름)은 별칭과 상관없이 이름 그대로
    assert build_class_map({0: "car", 1: "person", 2: "cone"}, ours, {"Traffic cone": "cone"}) == {0: 0, 1: 1, 2: 2}
    assert build_class_map(["person", "car"], ours) == {0: 1, 1: 0}          # names 가 list 여도


def test_plan_subset_rename_merge_and_manual():
    classes, aliases = plan_classes(COCO, [{"name": "person", "model": 0}, {"name": "bicycle", "model": 1},
                                           {"name": "car", "model": 2}])
    assert (classes, aliases) == (["person", "bicycle", "car"], {})
    classes, aliases = plan_classes(O365, [
        {"name": "person", "model": 0},           # 대소문자만 다르면 별칭이 아니다(이름이 같다)
        {"name": "cone", "model": 2},
        {"name": "responder", "model": 5}, {"name": "responder", "model": 6},   # 둘을 한 클래스로
        {"name": "helmet"},                        # 모델에 없는 손 라벨 클래스
    ])
    assert classes == ["person", "cone", "responder", "helmet"]
    assert aliases == {"Traffic cone": "cone", "Ambulance": "responder", "Fire Truck": "responder"}


@pytest.mark.parametrize("picks, why", [
    ([{"name": "car", "model": 2}, {"name": "truck"}], "truck"),                 # 고르지 않은 모델 클래스와 같은 이름의 손 클래스
    ([{"name": "truck", "model": 2}], "truck"),                                  # 모델의 truck 을 안 고르고 car 를 truck 으로
    ([{"name": "vehicle", "model": 2}, {"name": "car"}], "car"),                 # car 를 바꾸면서 car 클래스를 따로
    ([{"name": "car", "model": 2}, {"name": "auto", "model": 2}], "두 번"),
    ([{"name": "x", "model": 4}], "4번 클래스가 없습니다"),
    ([{"name": "#note"}], "주석"),
    ([{"name": "a\nb"}], "제어 문자"),
    ([], "하나 이상"),
])
def test_plan_rejects_what_would_mix_meanings(picks, why):
    with pytest.raises(ValueError, match=why):
        plan_classes(COCO, picks)


def test_check_class_map_shape():
    assert classmap.check_class_map(None) == {}
    assert classmap.check_class_map({" traffic cone ": " cone "}) == {"traffic cone": "cone"}
    for bad in (["a"], {"a": None}, {"a": ""}, {"A": "x", "a ": "y"}):
        with pytest.raises(ValueError):
            classmap.check_class_map(bad)
    assert classmap.alias_conflicts({"traffic cone": "cone", "car": "vehicle"}, ["car", "cone"]) == [
        "class_map 의 'car' 는 프로젝트 클래스 이름이기도 해서 'vehicle' 로 가는 별칭이 먹지 않습니다"]


# ───────────────────────────── 자동 라벨링 ─────────────────────────────

def test_subset_of_model_classes_saves_project_ids(cfg, tmp_path):
    """COCO 의 car·person 만 고른 프로젝트 — car(모델 2)는 0, person(모델 0)은 1, truck(모델 7)은 버린다."""
    classes, aliases = plan_classes(COCO, [{"name": "car", "model": 2}, {"name": "person", "model": 0}])
    cfg.raw["classes"] = classes
    store = Store(cfg.db)
    store.set_classes(classes, drop_extra=True)
    image_id = new_image(store, tmp_path, "a.jpg")
    model = FakeModel(COCO, [[*far(0), 0.9, 0], [*far(1), 0.8, 2], [*far(2), 0.7, 7]])
    report, saved = label_with(cfg, store, model, image_id)
    assert saved == [(0, 0.8), (1, 0.9)]
    assert (report.boxes, report.dropped_unknown_class) == (2, 1)


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    """사용자 데이터 폴더를 임시 폴더로 — 만든 프로젝트의 설정이 상대경로(data/<이름>/…)로 적힌다."""
    r = tmp_path / "userdata"
    (r / "weights").mkdir(parents=True)
    monkeypatch.setattr(config_mod, "ROOT", r)
    return r


def fake_reader(names_by_file: dict[str, dict[int, str]]):
    def read(path):
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"파일이 없습니다: {p}")
        return {"names": names_by_file[p.name], "nc": len(names_by_file[p.name]), "task": "detect",
                "kind": "DetectionModel", "arch": ""}
    return read


@pytest.fixture
def template(root) -> Project:
    """첫 프로젝트(본뜰 설정) — 시드·WSL·학습 값이 있는 설정."""
    raw = {
        "data": {"seed_coco": "data/visible/seed", "unlabeled": "data/visible/unlabeled", "db": "data/visible/labeling.db",
                 "cameras": "data/visible/cameras.yaml", "dataset": "data/visible/dataset", "labeled": "data/visible/labeled",
                 "classes_txt": "data/visible/classes.txt"},
        "classes": ["car", "person"],
        "model": {"base": "weights/yolo26m.pt", "weights": "models/best.pt", "imgsz": 640, "device": "cpu"},
        "train": {"epochs": 100, "overrides": {"dfl": 1.5}},
        "wsl": {"dataset": "~/datasets/visible", "name": "visible", "cache": "ram"},
        "predict": {"conf": 0.25},
        "backup": {"keep": 0},
    }
    path = root / "config.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return Project("visible", "가시광", path, Config.load(path))


def make_o365_project(root, template, monkeypatch, *, name="cones"):
    w = root / "weights" / "yolo26m-objv1-150.pt"
    w.write_bytes(b"o365")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({w.name: O365}))
    picks = [{"name": "person", "model": 0}, {"name": "cone", "model": 2}, {"name": "helmet"}]
    return create_project(name=name, title="라바콘", weights="weights/yolo26m-objv1-150.pt", picks=picks,
                          template=template.cfg, projects=[template])


def test_renamed_cone_survives_reopening_the_project(root, template, monkeypatch):
    """traffic cone → cone 으로 만든 프로젝트를 **설정 파일에서 다시 열어** 예측하면 cone(1번)으로 저장된다."""
    project, summary = make_o365_project(root, template, monkeypatch)
    assert summary["classes"] == ["person", "cone", "helmet"] and summary["class_map"] == {"Traffic cone": "cone"}

    cfg = Config.load(root / "data" / "cones" / "project.yaml")        # 서버를 다시 켠 것과 같다
    assert cfg.class_map == {"Traffic cone": "cone"}
    assert cfg.active_weights() == str(root / "weights" / "yolo26m-objv1-150.pt")   # 학습 전 = 고른 시작 가중치
    store = Store(cfg.db)
    assert store.get_classes() == ["person", "cone", "helmet"]
    image_id = new_image(store, root, "c.jpg")
    model = FakeModel(O365, [[*far(0), 0.9, 2], [*far(1), 0.8, 0], [*far(2), 0.7, 1], [*far(3), 0.6, 3]])
    report, saved = label_with(cfg, store, model, image_id)
    assert saved == [(0, 0.8), (1, 0.9)]                                 # cone=1, person=0, Car·Truck 은 고르지 않음
    assert report.dropped_unknown_class == 2


def test_switching_weights_remaps_by_the_new_models_names(root, template, monkeypatch):
    """기존 프로젝트에서 모델을 바꾼다 — 출력 순서가 다른 모델, 프로젝트로 학습한 모델. 옛 번호(cone=모델 2)를 쓰면 틀린다."""
    project, _ = make_o365_project(root, template, monkeypatch)
    cfg = project.cfg
    store = Store(cfg.db)
    kept = new_image(store, root, "kept.jpg")
    store.set_status(kept, "approved")
    with store.connect() as con:
        before = [tuple(r) for r in con.execute("SELECT cls, cx FROM boxes WHERE image_id=?", (kept,))]

    first = new_image(store, root, "first.jpg")
    _, saved = label_with(cfg, store, FakeModel(O365, [[*far(0), 0.9, 2]]), first)
    assert saved == [(1, 0.9)]

    # 다른 순서의 모델 — 2번은 이제 'bus'(프로젝트에 없음), cone 은 0번 'traffic cone'
    other = {0: "traffic cone", 1: "person", 2: "bus"}
    second = new_image(store, root, "second.jpg")
    report, saved = label_with(cfg, store, FakeModel(other, [[*far(0), 0.9, 0], [*far(1), 0.8, 1], [*far(2), 0.7, 2]]),
                               second)
    assert saved == [(0, 0.8), (1, 0.9)] and report.dropped_unknown_class == 1

    # 프로젝트 라벨로 학습한 모델 — names 가 프로젝트 이름 그대로(helmet 은 2번)
    trained = {0: "person", 1: "cone", 2: "helmet"}
    third = new_image(store, root, "third.jpg")
    _, saved = label_with(cfg, store, FakeModel(trained, [[*far(0), 0.9, 1], [*far(1), 0.8, 2]]), third)
    assert saved == [(1, 0.9), (2, 0.8)]

    # 앞서 라벨링한 이미지·승인 이미지의 박스는 그대로
    assert [(b.cls, round(b.conf, 2)) for b in store.get_boxes(first)] == [(1, 0.9)]
    with store.connect() as con:
        assert [tuple(r) for r in con.execute("SELECT cls, cx FROM boxes WHERE image_id=?", (kept,))] == before


def test_existing_project_without_class_map_still_matches_names(cfg, store, add_image, tmp_path):
    """class_map 이 없는 기존 프로젝트(이 PC 의 가시광처럼)는 예전과 같다 — 이름이 같은 것만, 프로젝트 번호로."""
    assert cfg.class_map == {}
    image_id = new_image(store, tmp_path, "v.jpg")
    names = {0: "cone", 1: "car", 2: "unknown-thing"}
    _, saved = label_with(cfg, store, FakeModel(names, [[*far(0), 0.9, 0], [*far(1), 0.8, 1], [*far(2), 0.7, 2]]), image_id)
    classes = store.get_classes()
    assert saved == sorted([(classes.index("cone"), 0.9), (classes.index("car"), 0.8)])


def test_renamed_vehicle_joins_the_vehicle_overlap_rule(cfg, tmp_path):
    """Pickup Truck → pickup 으로 가져온 클래스도 프로젝트에서 차량이면 차량 겹침 정리에 든다(같은 차에 Car 와 겹치면 하나만)."""
    classes, aliases = plan_classes(O365, [{"name": "car", "model": 1}, {"name": "pickup", "model": 4}])
    cfg.raw["classes"], cfg.raw["class_map"] = classes, aliases
    store = Store(cfg.db)
    store.set_classes(classes, drop_extra=True)
    image_id = new_image(store, tmp_path, "p.jpg")
    model = FakeModel(O365, [[100, 100, 300, 260, 0.8, 4], [104, 104, 296, 262, 0.5, 1]])
    report, saved = label_with(cfg, store, model, image_id)
    assert saved == [(1, 0.8)] and report.merged == 1


def test_live_prediction_uses_the_class_map(root, template, monkeypatch):
    """예측 비교(P)도 같은 규칙으로 잇는다."""
    project, _ = make_o365_project(root, template, monkeypatch)
    live = LiveDetector(project.cfg)
    model = FakeModel(O365, [[*far(0), 0.9, 2], [*far(1), 0.8, 1]])
    live._key = ("yolo26m-objv1-150.pt", 0.0, "cpu")
    monkeypatch.setattr(live, "_load", lambda device: model)
    out = live.predict(root / "x.jpg", ["person", "cone", "helmet"])
    assert [p["cls"] for p in out["preds"]] == [1]
    assert out["model_classes"] == [0, 1] and out["unknown_classes"] == ["helmet"]
    # names 가 목록 꼴인 모델도 (2026-12-01, Gemini 리뷰 묶음 10 — dict(목록) 은 ValueError 로 멈췄다. 자동 라벨링은 이미 names_dict)
    model.names = [O365[i] for i in sorted(O365)]
    again = live.predict(root / "x.jpg", ["person", "cone", "helmet"])
    assert {k: v for k, v in again.items() if k != "ms"} == {k: v for k, v in out.items() if k != "ms"}


def test_live_prediction_filters_and_merges_like_auto_labeling(cfg, tmp_path, monkeypatch):
    """예측 비교(P)도 자동 라벨링과 같이 — 프로젝트로 옮겨지지 않는 모델 클래스는 모델에 넘겨 NMS·max_det 전에 거르고, 모델 클래스
    여럿이 합쳐진 프로젝트 클래스는 한 번 더 지운다 (2026-12-09 Gemini 묶음 15 P3). 전에는 둘 다 없어 같은 차의 Car·Truck 이 vehicle
    두 박스로 보였다(자동 라벨링은 하나만 남긴다 — test_merged_model_classes_are_deduplicated_and_unused_classes_are_filtered_first)."""
    names = {0: "Car", 1: "Truck", 2: "person", 3: "dog"}
    cfg.raw["class_map"] = {"Car": "vehicle", "Truck": "vehicle"}
    asked = []

    class Recording(FakeModel):
        def predict(self, source=None, **kw):
            asked.append(kw.get("classes"))
            return super().predict(source, **kw)

    same_car = [[100, 100, 300, 260, 0.9, 0], [104, 102, 298, 262, 0.7, 1]]
    model = Recording(names, [*same_car, [*far(4), 0.8, 2]])
    live = LiveDetector(cfg)
    live._key = ("best.pt", 0.0, "cpu")
    monkeypatch.setattr(live, "_load", lambda device: model)
    out = live.predict(tmp_path / "x.jpg", ["vehicle", "person"])
    assert [(p["cls"], p["conf"]) for p in out["preds"]] == [(0, 0.9), (1, 0.8)]
    assert asked == [[0, 1, 2]]
    model.names = {0: "Car", 1: "person"}                  # 모델 클래스를 다 쓰면 거르지 않는다(자동 라벨링과 같다)
    model.dets = [[*far(0), 0.9, 0]]
    live.predict(tmp_path / "x.jpg", ["vehicle", "person"])
    assert asked[-1] is None


# ───────────────────────────── 만들기 ─────────────────────────────

def test_create_project_writes_config_db_and_registry(root, template, monkeypatch):
    project, summary = make_o365_project(root, template, monkeypatch)
    d = root / "data" / "cones"
    raw = yaml.safe_load((d / "project.yaml").read_text(encoding="utf-8"))
    assert raw["data"]["db"] == "data/cones/labeling.db" and "seed_coco" not in raw["data"]
    assert "classes_txt" not in raw["data"]                       # 기본(DB 옆)
    assert raw["classes"] == ["person", "cone", "helmet"] and raw["class_map"] == {"Traffic cone": "cone"}
    assert raw["model"] == {"base": "weights/yolo26m-objv1-150.pt", "weights": "models/cones/best.pt",
                            "imgsz": 640, "device": "cpu"}
    assert raw["train"] == {"epochs": 100, "overrides": {"dfl": 1.5, "name": "cones"}}
    assert raw["wsl"] == {"dataset": "~/datasets/cones", "name": "cones", "cache": "ram"}
    assert raw["project"]["start_classes"] == len(O365) and len(raw["project"]["start_sha256"]) == 64
    assert (d / "classes.txt").read_text(encoding="utf-8") == "person\ncone\nhelmet\n"
    assert (d / "unlabeled").is_dir() and not (root / "models" / "cones").exists()   # weights/ 안이면 복사하지 않는다
    assert summary["copied"] is False

    listed = load_projects(root / "projects.yaml")                 # projects.yaml 이 없으면 config.yaml + 만든 것
    assert [(p.name, p.title) for p in listed] == [("visible", "가시광"), ("cones", "라바콘")]
    assert listed[1].cfg.class_map == {"Traffic cone": "cone"}


def test_recreating_a_project_whose_folder_was_removed_replaces_its_old_registry_line(root, template, monkeypatch):
    """폴더를 손으로 지워 탭에서 빠진 프로젝트를 같은 이름으로 다시 만들면 목록 파일의 옛 줄을 갈음한다 (2026-11-29, Gemini 리뷰) —
    전에는 줄이 둘이 되고 읽을 때 앞의 옛 줄(옛 제목)이 이겼다."""
    added = root / "data" / "projects_added.yaml"
    added.parent.mkdir(parents=True, exist_ok=True)
    added.write_text(yaml.safe_dump({"projects": [{"name": "cones", "title": "옛 제목", "config": "data/cones/project.yaml"},
                                                  {"name": "other", "title": "남의 것", "config": "data/other/project.yaml"}]},
                                    allow_unicode=True), encoding="utf-8")
    make_o365_project(root, template, monkeypatch)
    items = yaml.safe_load(added.read_text(encoding="utf-8"))["projects"]
    assert [(it["name"], it["title"]) for it in items] == [("other", "남의 것"), ("cones", "라바콘")]
    listed = load_projects(root / "projects.yaml")
    assert [(p.name, p.title) for p in listed] == [("visible", "가시광"), ("cones", "라바콘")]


def test_a_registry_broken_as_utf8_neither_stops_the_server_nor_gets_overwritten(root, template, monkeypatch):
    """만든 프로젝트 목록(projects_added.yaml)이 UTF-8 로 깨졌으면 (2026-12-18 Gemini 리뷰) — 전에는 `UnicodeDecodeError` 를 못 잡아
    서버가 아예 안 떴다. 원래 프로젝트만 띄우고, 새 프로젝트 만들기는 그 파일을 새 줄 하나로 덮지 않고 무엇을 고칠지 말하며 멈춘다."""
    added = root / "data" / "projects_added.yaml"
    added.parent.mkdir(parents=True, exist_ok=True)
    broken = b"projects:\n- name: other\n  title: \xff\xfe\n"
    added.write_bytes(broken)
    assert [p.name for p in load_projects(root / "projects.yaml")] == ["visible"]
    with pytest.raises(ValueError, match="projects_added.yaml"):
        make_o365_project(root, template, monkeypatch)
    assert added.read_bytes() == broken and not (root / "data" / "cones").exists()


def test_a_registry_of_the_wrong_shape_neither_stops_the_server_nor_gets_overwritten(root, template, monkeypatch, capsys):
    """목록 파일의 꼴이 다르면(`projects: 42`·글자·맨 위가 목록) 서버는 그 파일만 건너뛰고 뜨고, 새 프로젝트 만들기는 그 파일을 덮지
    않고 멈춘다 (2026-12-19 3차 리뷰 P3-01) — 전에는 42 면 TypeError 로 서버가 안 떴고, 글자면 글자마다 한 줄로 다시 썼고, 맨 위가
    목록이면 통째로 덮었다."""
    added = root / "data" / "projects_added.yaml"
    added.parent.mkdir(parents=True, exist_ok=True)
    for text in ("projects: 42\n", "projects: abc\n", "- name: other\n  title: x\n"):
        added.write_text(text, encoding="utf-8")
        assert [p.name for p in load_projects(root / "projects.yaml")] == ["visible"]
        with pytest.raises(ValueError, match="꼴이 프로젝트 목록"):
            make_o365_project(root, template, monkeypatch)
        assert added.read_text(encoding="utf-8") == text and not (root / "data" / "cones").exists()
    assert "목록이어야 합니다" in capsys.readouterr().out


def test_two_programs_registering_at_once_keep_both_lines(root, monkeypatch):
    """목록 파일에 한 줄을 더하는 동안 옆 잠금 파일을 쥔다 (3차 리뷰 P2-08) — 서버 둘(또는 서버와 명령줄)이 동시에 만들면 둘 다 옛 목록을
    읽고 제 줄만 더해, 먼저 쓴 쪽의 줄이 사라졌다. 다른 쪽(여기서는 다른 스레드가 따로 연 잠금 — OS 잠금은 열기마다다)이 쥔 동안은
    기다렸다가 그 쪽이 쓴 목록에 더하고, 끝내 못 쥐면 FolderBusy(서버 409)."""
    import threading

    from autolabel import projects as projects_mod
    from autolabel.folder_lock import FolderBusy, hold

    added = root / "data" / "projects_added.yaml"
    added.parent.mkdir(parents=True, exist_ok=True)
    lock = added.with_name(added.name + ".lock")
    held, release = threading.Event(), threading.Event()

    def other() -> None:                              # 다른 프로그램 — 잠금을 쥔 채 제 줄을 쓴다
        with hold(lock, "busy"):
            held.set()
            release.wait(10)
            projects_mod._register_locked(added, "first", "먼저", "data/first/project.yaml")

    th = threading.Thread(target=other, daemon=True)
    th.start()
    try:
        assert held.wait(10)
        done = threading.Event()
        mine = threading.Thread(target=lambda: (projects_mod._register(added, "second", "나중", "data/second/project.yaml"),
                                                done.set()), daemon=True)
        mine.start()
        assert not done.wait(0.3)                     # 쥔 동안은 기다린다
        release.set()
        th.join(10)
        mine.join(10)
        assert done.is_set()
    finally:
        release.set()
    items = yaml.safe_load(added.read_text(encoding="utf-8"))["projects"]
    assert [it["name"] for it in items] == ["first", "second"]

    monkeypatch.setattr(projects_mod, "REGISTER_WAIT_S", 0.2)
    with hold(lock, "busy"):
        with pytest.raises(FolderBusy, match="프로젝트 목록"):
            projects_mod._register(added, "third", "셋째", "data/third/project.yaml")
    assert [it["name"] for it in yaml.safe_load(added.read_text(encoding="utf-8"))["projects"]] == ["first", "second"]


def test_the_checkpoint_info_cache_survives_two_requests_evicting_at_once(tmp_path, monkeypatch):
    """미리 보기 캐시(`read_info_cached`)는 요청 스레드 여럿이 고친다 — 둘이 같은 첫 키를 내보내려 하면 전에는 둘째가 KeyError
    (2026-11-29, Gemini 리뷰). 사전의 pop 을 느리게 해 그 틈을 넓힌다."""
    import threading
    import time

    from autolabel import projects as projects_mod

    class SlowDict(dict):
        def pop(self, *a):
            time.sleep(0.2)
            return super().pop(*a)

    monkeypatch.setattr(projects_mod, "_info_cache", SlowDict({("old", i): {} for i in range(4)}))
    files = []
    for i in range(2):
        f = tmp_path / f"m{i}.pt"
        f.write_bytes(bytes([i]))
        files.append(f)
    errors, calls = [], []

    def reader(p):                                     # 캐시 키에 읽는 함수도 든다 — 같은 함수로 다시 물어야 캐시가 맞는다
        calls.append(p.name)
        return {"names": {0: p.name}}

    def read(f):
        try:
            projects_mod.read_info_cached(f, reader)
        except Exception as exc:                       # noqa: BLE001 — 스레드 안의 예외를 밖으로
            errors.append(exc)

    ts = [threading.Thread(target=read, args=(f,)) for f in files]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=10)
    assert not errors and len(projects_mod._info_cache) == 4
    assert all(projects_mod.read_info_cached(f, reader)["names"] == {0: f.name} for f in files)
    assert sorted(calls) == ["m0.pt", "m1.pt"]                      # 둘 다 캐시에 들어 다시 읽지 않았다


def test_weights_outside_the_weights_folder_are_copied(root, template, monkeypatch, tmp_path):
    src = tmp_path / "elsewhere" / "best.pt"
    src.parent.mkdir()
    src.write_bytes(b"trained-vehicles")
    vehicles = {0: "car", 1: "bus", 2: "truck", 3: "pickup", 4: "motorcycle"}
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"best.pt": vehicles}))
    picks = [{"name": n, "model": i} for i, n in vehicles.items()]
    project, summary = create_project(name="veh5", title="", weights=f'"{src}"', picks=picks,      # 탐색기 '경로로 복사'
                                      template=template.cfg, projects=[template])
    copy = root / "models" / "veh5" / "start.pt"
    assert copy.read_bytes() == b"trained-vehicles" and summary["copied"] is True
    assert project.cfg.get("model.base") == "models/veh5/start.pt" and project.title == "veh5"
    assert project.cfg.class_map == {} and summary["classes"] == list(vehicles.values())
    assert Path(project.cfg.get("project.start_weights")) == src                       # 원래 자리는 기록으로


@pytest.mark.parametrize("name, err", [
    ("visible", FileExistsError), ("train", ValueError), ("Bad Name", ValueError), ("x" * 41, ValueError),
])
def test_create_refuses_taken_or_bad_names(root, template, monkeypatch, name, err):
    with pytest.raises(err):
        make_o365_project(root, template, monkeypatch, name=name)
    assert not (root / "data" / "projects_added.yaml").exists()


def test_failed_create_leaves_nothing_behind(root, template, monkeypatch):
    w = root / "weights" / "m.pt"
    w.write_bytes(b"m")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"m.pt": COCO}))
    with pytest.raises(ValueError, match="truck"):
        create_project(name="bad", title="", weights="weights/m.pt", picks=[{"name": "truck", "model": 2}],
                       template=template.cfg, projects=[template])
    with pytest.raises(FileNotFoundError):
        create_project(name="bad", title="", weights="weights/none.pt", picks=[{"name": "car", "model": 2}],
                       template=template.cfg, projects=[template])
    # 설정을 쓰다 실패해도 이번에 만든 폴더는 지운다
    import autolabel.projects as projects_mod

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(projects_mod, "_register", boom)
    with pytest.raises(OSError):
        create_project(name="bad", title="", weights="weights/m.pt", picks=[{"name": "car", "model": 2}],
                       template=template.cfg, projects=[template])
    assert not (root / "data" / "bad").exists() and not (root / "models" / "bad").exists()
    # 이미 있는 폴더는 건드리지 않고 거절한다
    (root / "data" / "keep").mkdir()
    (root / "data" / "keep" / "x.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        create_project(name="keep", title="", weights="weights/m.pt", picks=[{"name": "car", "model": 2}],
                       template=template.cfg, projects=[template])
    assert (root / "data" / "keep" / "x.txt").read_text() == "mine"


def test_create_refuses_weights_that_changed_after_their_classes_were_read(root, template, monkeypatch, tmp_path):
    """화면이 클래스를 읽은 뒤(지문 sha256) 가중치 파일이 바뀌었으면 만들지 않는다 — picks 의 모델 번호는 읽은 파일의 것이라, 바뀐
    파일의 그 번호는 다른 클래스다(2026-12-19 3차 리뷰 P1-03). 클래스를 읽는 사이·복사하는 사이 바뀐 것도 막는다(지문 없는 옛
    요청도). 어느 경우든 폴더·목록을 남기지 않는다."""
    import hashlib

    from autolabel import projects

    w = root / "weights" / "m.pt"
    w.write_bytes(b"coco-v1")
    seen = hashlib.sha256(b"coco-v1").hexdigest()
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"m.pt": COCO, "best.pt": COCO}))
    picks = [{"name": "car", "model": 2}]

    def nothing_left(name):
        assert not (root / "data" / name).exists() and not (root / "models" / name).exists()
        assert not (root / "data" / "projects_added.yaml").exists()

    w.write_bytes(b"o365-v2")                                          # 읽은 뒤 다른 모델로 바뀌었다
    with pytest.raises(projects.WeightsChanged, match="클래스를 읽은 뒤 바뀌었습니다"):
        create_project(name="p1", title="", weights="weights/m.pt", picks=picks, template=template.cfg,
                       projects=[template], expect_sha256=seen)
    nothing_left("p1")

    w.write_bytes(b"coco-v1")
    real = fake_reader({"m.pt": COCO, "best.pt": COCO})

    def swap_while_reading(path):                                      # 클래스를 읽는 사이 바뀐다(지문 없는 옛 요청)
        out = real(path)
        Path(path).write_bytes(b"swapped")
        return out

    monkeypatch.setattr(classmap, "read_model_info", swap_while_reading)
    with pytest.raises(projects.WeightsChanged):
        create_project(name="p2", title="", weights="weights/m.pt", picks=picks, template=template.cfg, projects=[template])
    nothing_left("p2")

    src = tmp_path / "elsewhere" / "best.pt"                           # weights/ 밖 — 복사하는 사이 바뀐다
    src.parent.mkdir()
    src.write_bytes(b"trained")
    monkeypatch.setattr(classmap, "read_model_info", real)
    real_copy = projects._copy_bytes

    def copy_then_swap(a, b):
        Path(a).write_bytes(b"retrained")
        real_copy(a, b)

    monkeypatch.setattr(projects, "_copy_bytes", copy_then_swap)
    with pytest.raises(projects.WeightsChanged):
        create_project(name="p3", title="", weights=str(src), picks=picks, template=template.cfg, projects=[template],
                       expect_sha256=hashlib.sha256(b"trained").hexdigest())
    nothing_left("p3")

    monkeypatch.setattr(projects, "_copy_bytes", real_copy)            # 같은 파일 — 그대로 만들고 그 지문을 적는다
    w.write_bytes(b"coco-v1")
    project, _ = create_project(name="p4", title="", weights="weights/m.pt", picks=picks, template=template.cfg,
                                projects=[template], expect_sha256=seen)
    assert project.cfg.get("project.start_sha256") == seen


# ───────────────────────────── 서버 ─────────────────────────────

@pytest.fixture
def multi(root, template, monkeypatch):
    from fastapi.testclient import TestClient

    from autolabel.server import create_multi_app

    w = root / "weights" / "yolo26m-objv1-150.pt"
    w.write_bytes(b"o365")
    (root / "weights" / "sam2.1_t.pt").write_bytes(b"sam")           # 검출 모델이 아니라 목록에서 빠진다
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({w.name: O365}))
    Store(template.cfg.db).set_classes(["car", "person"])
    app = create_multi_app([template], bind_host="127.0.0.1")
    return TestClient(app, base_url="http://127.0.0.1:7860")


def test_root_app_answers_422_not_500_for_a_nan_in_the_body(multi):
    """바깥 앱(새 프로젝트·클래스 읽기)의 본문에 NaN 이 있으면 422 — 처리기가 프로젝트 앱에만 걸려 있어, 받은 값(NaN)을 실은 기본 422 를
    JSON 으로 쓰지 못해 500 이 났다(4차 리뷰)."""
    r = multi.post("/api/projects/inspect", content=b'{"path": NaN}', headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"][0]["input"] == "nan", r.text     # 받은 값은 글자로(_json_finite)
    r = multi.post("/api/projects", content=b'{"name": "x", "weights": "w.pt", "classes": [{"name": "a", "model": NaN}]}',
                   headers={"content-type": "application/json"})
    assert r.status_code == 422, r.text


def test_a_project_that_was_made_but_could_not_be_mounted_says_so(multi, root, monkeypatch):
    """만들기(목록 파일에 적음)는 됐는데 그 프로젝트의 앱을 만들지 못하면, 처리 안 된 500 대신 '만들어 목록에 적었지만 띄우지 못했습니다'
    로 알리고 그 이름은 겹침 검사에 남는다 — 전에는 화면이 '만들지 못했습니다' 로 읽고 같은 이름으로 다시 만들다 막혔다(4차 리뷰).
    만든 것(설정·폴더·목록 줄)은 지우지 않는다."""
    import autolabel.server as srv

    body = {"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    real = srv.create_app

    def broken(cfg, **kw):
        raise OSError(5, "디스크 읽기 오류")

    monkeypatch.setattr(srv, "create_app", broken)
    r = multi.post("/api/projects", json=body)
    assert r.status_code == 500 and "만들어 목록에 적었지만 이 서버에 띄우지 못했습니다" in r.json()["detail"], r.text
    assert [p["name"] for p in multi.get("/api/projects").json()["projects"]] == ["visible"]
    assert (root / "data" / "cones").exists()                               # 지우지 않았다
    monkeypatch.setattr(srv, "create_app", real)
    again = multi.post("/api/projects", json=body)
    assert again.status_code == 409 and "cones" in again.json()["detail"], again.text


def test_server_creates_and_mounts_a_project(multi, root):
    listed = multi.get("/api/projects").json()
    assert listed["can_create"] is True and [p["name"] for p in listed["projects"]] == ["visible"]
    paths = [w["path"] for w in multi.get("/api/projects/weights").json()["weights"]]
    assert paths == ["weights/yolo26m-objv1-150.pt"]

    info = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    assert info["names"][2] == {"id": 2, "name": "Traffic cone"} and info["nc"] == len(O365)
    assert multi.post("/api/projects/inspect", json={"path": "weights/none.pt"}).status_code == 404

    body = {"name": "cones", "title": "라바콘", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}, {"name": "helmet"}]}
    r = multi.post("/api/projects", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["base_url"] == "/p/cones/" and r.json()["class_map"] == {"Traffic cone": "cone"}
    assert multi.post("/api/projects", json=body).status_code == 409                    # 같은 이름 다시
    bad = {**body, "name": "mixed", "classes": [{"name": "truck", "model": 1}]}
    assert multi.post("/api/projects", json=bad).status_code == 400
    assert not (root / "data" / "mixed").exists()

    # 서버를 다시 켜지 않고 붙었다 — 새 프로젝트의 클래스, 원래 프로젝트도 그대로
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone", "helmet"]
    assert multi.get("/p/visible/api/state").json()["classes"] == ["car", "person"]
    assert [p["name"] for p in multi.get("/api/projects").json()["projects"]] == ["visible", "cones"]
    # 별칭 키와 같은 이름의 클래스는 받지 않는다(그 별칭이 안 먹게 된다) — 다른 이름은 받는다
    r = multi.post("/p/cones/api/classes", json={"name": "traffic cone"})
    assert r.status_code == 400 and "class_map" in r.json()["detail"]
    assert multi.post("/p/cones/api/classes", json={"name": "vest"}).json()["index"] == 3


def test_single_config_server_has_no_project_creation(cfg):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    c = TestClient(create_app(cfg), base_url="http://127.0.0.1:7860")
    assert c.get("/api/projects").status_code == 404             # 화면은 이것을 보고 '새 프로젝트' 를 감춘다
    assert c.post("/api/projects", json={}).status_code in (404, 405)


def test_read_model_info_reads_a_real_checkpoint(tmp_path):
    """진짜 체크포인트(아주 작은 DetectionModel — 가중치는 무작위)를 safe_only 로 읽는다. 파일 이름은 보지 않는다."""
    tasks = pytest.importorskip("ultralytics.nn.tasks")
    model = tasks.DetectionModel("yolo26n.yaml", nc=3, verbose=False)
    model.names = {0: "car", 1: "traffic cone", 2: "person"}
    path = tmp_path / "coco80-looking-name.pt"
    torch.save({"model": model, "ema": None, "train_args": {"task": "detect"}}, path)
    info = classmap.read_model_info(path)
    assert info["names"] == {0: "car", 1: "traffic cone", 2: "person"} and info["task"] == "detect"
    with pytest.raises(FileNotFoundError):
        classmap.read_model_info(tmp_path / "yolo26n.pt")             # 없는 공식 이름 — 받아 오지 않고 멈춘다
    seg = tasks.SegmentationModel("yolo26n-seg.yaml", nc=2, verbose=False)        # 분할 모델은 받지 않는다
    torch.save({"model": seg, "ema": None, "train_args": {"task": "segment"}}, tmp_path / "seg.pt")
    with pytest.raises(ValueError, match="검출 모델이 아닙니다"):
        classmap.read_model_info(tmp_path / "seg.pt")
    (tmp_path / "junk.pt").write_bytes(b"not a checkpoint")
    with pytest.raises(ValueError):
        classmap.read_model_info(tmp_path / "junk.pt")
    with pytest.raises(ValueError):
        classmap.read_model_info(tmp_path / "x.onnx")


# ───────────────────────────── 시작 모델 바꾸기 (기존 프로젝트) ─────────────────────────────
# classmap.plan_model_change·projects.plan_change·change_model·서버의 /api/model. 지키는 것: 지금 클래스 번호와 박스는 그대로이고 새
# 클래스는 뒤에만 붙는다 · 이름이 같은 모델 클래스는 늘 그 클래스 · 고르지 않은 모델 클래스가 새 클래스로 새어 들지 않는다 · 바꾼 뒤
# 다시 열어도 같은 클래스로 예측한다 · 손으로 쓰는 설정·서버를 켠 뒤 바뀐 설정·틀린 고르기는 아무것도 쓰지 않는다.

def test_model_change_keeps_numbers_and_appends_new_classes():
    """COCO 에서 person → walker 로 만든 프로젝트를 O365 로 — Car 는 이름이 같아 잠기고, cone 은 뒤에, Pickup Truck 은 car 로 합친다."""
    classes, aliases = ["walker", "car", "helmet"], {"person": "walker"}
    assert classmap.default_picks(O365, classes, aliases) == [{"model": 0, "name": "walker"}]   # 옛 별칭이 Person 을 받는다
    plan = classmap.plan_model_change(O365, classes, aliases, [
        {"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}, {"model": 4, "name": "car"},
        {"model": 1, "name": "car"},              # 이름이 같은 것은 골라도 그대로(문제 아님)
    ])
    assert plan["problems"] == []
    assert plan["classes"] == ["walker", "car", "helmet", "cone"] and plan["added"] == ["cone"]
    assert plan["aliases"] == {"Person": "walker", "Traffic cone": "cone", "Pickup Truck": "car"}
    assert (plan["kept"], plan["removed"]) == ([], [])
    rows = {r["model"]: (r["id"], r["fixed"], r["added"]) for r in plan["rows"]}
    assert rows == {0: (0, False, False), 1: (1, True, False), 2: (3, False, True), 3: (None, False, False),
                    4: (1, False, False), 5: (None, False, False), 6: (None, False, False)}
    # 미리 보기의 줄과 실제로 잇는 규칙이 같다
    assert build_class_map(O365, plan["classes"], plan["aliases"]) == {0: 0, 1: 1, 2: 3, 4: 1}


def test_model_change_old_aliases_kept_only_when_the_model_lacks_them():
    classes, aliases = ["walker", "cone"], {"person": "walker", "traffic cone": "cone"}
    other = {0: "pedestrian", 1: "cone"}                       # person·traffic cone 이 없는 모델
    plan = classmap.plan_model_change(other, classes, aliases, [{"model": 0, "name": "walker"}])
    assert plan["aliases"] == {"pedestrian": "walker", "person": "walker", "traffic cone": "cone"}
    assert plan["kept"] == ["person", "traffic cone"] and plan["problems"] == []
    plan = classmap.plan_model_change(other, classes, aliases, [{"model": 0, "name": "walker"}], drop_aliases=["PERSON"])
    assert "person" not in plan["aliases"] and plan["removed"] == ["person"]
    # COCO 에는 person 이 있다 — 고르지 않으면 그 별칭은 빠지고, 이어지는 것이 하나도 없으면 문제
    plan = classmap.plan_model_change(COCO, classes, aliases, [])
    assert plan["removed"] == ["person"] and plan["kept"] == ["traffic cone"]
    assert any("하나도 이어지지" in p for p in plan["problems"])


@pytest.mark.parametrize("classes, aliases, picks, why", [
    (["car"], {}, [{"model": 2, "name": "vehicle"}], "늘 그 클래스로"),               # 이름이 같은 모델 클래스를 다른 곳으로
    (["person"], {}, [{"model": 2, "name": "truck"}], "함께 고르세요"),               # 새 클래스 truck — 모델의 truck 을 안 고름
    (["person"], {}, [{"model": 2, "name": "truck"}, {"model": 7, "name": "lorry"}], "바꾸면서"),
    (["person"], {}, [{"model": 4, "name": "x"}], "4번 클래스가 없습니다"),
    (["person"], {}, [{"model": 2, "name": "car"}, {"model": 2, "name": "auto"}], "두 번"),
    (["person"], {}, [{"model": 2, "name": "#car"}], "주석"),
    (["walker"], {"pedestrian": "walker"}, [{"model": 0, "name": "walker"}, {"model": 2, "name": "pedestrian"}], "먹지 않습니다"),
    (["walker"], {"pedestrian": "nobody"}, [{"model": 0, "name": "walker"}], "클래스가 없습니다"),
])
def test_model_change_rejects_what_would_mix_meanings(classes, aliases, picks, why):
    plan = classmap.plan_model_change(COCO, classes, aliases, picks)
    assert any(why in p for p in plan["problems"]), plan["problems"]


def coco_project(root, template, monkeypatch, tmp_path):
    """COCO(weights/ 안)에서 person → walker·car 로 만든 프로젝트 + 밖에서 받은 O365 가중치."""
    from autolabel import projects

    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    o365 = tmp_path / "downloads" / "objv1.pt"
    o365.parent.mkdir()
    o365.write_bytes(b"o365-weights")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({coco.name: COCO, o365.name: O365}))
    monkeypatch.setattr(projects, "_info_cache", {})
    project, _ = create_project(name="people", title="사람", weights="weights/yolo26n.pt",
                                picks=[{"name": "walker", "model": 0}, {"name": "car", "model": 2}],
                                template=template.cfg, projects=[template])
    return project, o365


def start_copies(cfg: Config) -> list[str]:
    """이 프로젝트가 models/<이름>/ 에 복사해 둔 시작 가중치와 남은 임시 파일."""
    folder = cfg.weights.parent
    return sorted(p.name for p in folder.glob("start*")) if folder.is_dir() else []


def test_change_model_end_to_end(root, template, monkeypatch, tmp_path):
    """COCO 로 만든 프로젝트를 O365 로 — 앞서 넣은 박스·번호는 그대로, cone 은 뒤에, 서버를 다시 켜도 같은 클래스로 예측한다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    first = new_image(store, root, "first.jpg")
    _, saved = label_with(cfg, store, FakeModel(COCO, [[*far(0), 0.9, 0], [*far(1), 0.8, 2], [*far(2), 0.7, 7]]), first)
    assert saved == [(0, 0.9), (1, 0.8)]

    plan = projects.plan_change(cfg, store, weights=str(o365))
    assert plan["picks"] == [{"model": 0, "name": "walker"}]            # 옛 class_map(person → walker)이 Person 을 받는다
    assert plan["base"] is None and plan["copy_to"] == "models/people" and plan["editable"] and not plan["trained"]
    picks = plan["picks"] + [{"model": 2, "name": "cone"}]
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert out["added"] == ["cone"] and out["copied"] is True
    assert out["class_map"] == {"Person": "walker", "Traffic cone": "cone"} and out["removed"] == []   # 키 표기만 새 모델 것으로
    base = root / out["base"]
    assert base.parent == root / "models" / "people" and base.name.startswith("start_") and base.read_bytes() == b"o365-weights"
    assert store.get_classes() == ["walker", "car", "cone"]
    assert cfg.classes_txt.read_text(encoding="utf-8").split() == ["walker", "car", "cone"]
    # 서버가 쥔 Config 도 바뀌었다(같은 객체) — 학습 전이라 자동 라벨링이 새 모델로 돈다
    assert cfg.class_map == out["class_map"] and cfg.active_weights() == str(base)

    again = Config.load(cfg.path)                                     # 서버를 다시 켠 것과 같다
    assert again.raw == cfg.raw and again.get("classes") == ["walker", "car", "cone"]
    hist = again.get("project.model_history")
    assert len(hist) == 1 and hist[0]["from"] == "weights/yolo26n.pt" and hist[0]["added"] == ["cone"]
    assert cfg.path.read_text(encoding="utf-8").startswith("# 검수 UI '새 프로젝트' 로 만든 설정")
    second = new_image(store, root, "second.jpg")
    report, saved = label_with(again, store, FakeModel(O365, [[*far(0), 0.9, 2], [*far(1), 0.8, 0], [*far(2), 0.7, 1],
                                                               [*far(3), 0.6, 3]]), second)
    assert saved == [(0, 0.8), (1, 0.7), (2, 0.9)] and report.dropped_unknown_class == 1    # Truck 은 고르지 않음
    assert [(b.cls, round(b.conf, 2)) for b in store.get_boxes(first)] == [(0, 0.9), (1, 0.8)]   # 앞의 박스 그대로

    # 같은 파일로 다시 — 또 복사하지 않는다
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert out["copied"] is False and len(list((root / "models" / "people").glob("start_*.pt"))) == 1
    # COCO(weights/ 안)로 돌아가기 — 그 자리를 적고, O365 에만 있던 별칭은 남긴다(아무 일도 안 한다)
    plan = projects.plan_change(cfg, store, weights="weights/yolo26n.pt")
    assert plan["base"] == "weights/yolo26n.pt" and plan["kept"] == ["Traffic cone"]
    assert plan["picks"] == [{"model": 0, "name": "walker"}]
    # 학습한 가중치가 생기면 자동 라벨링은 그것이다 — 화면이 그렇게 알린다
    cfg.weights.parent.mkdir(parents=True, exist_ok=True)
    cfg.weights.write_bytes(b"trained")
    plan = projects.plan_change(cfg, store, weights="weights/yolo26n.pt")
    assert plan["trained"] and "학습한 가중치" in plan["effect"]


def test_change_model_writes_nothing_when_it_should_not(root, template, monkeypatch, tmp_path):
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    good = [{"model": 0, "name": "walker"}]

    def snapshot():
        return (cfg.path.read_bytes(), store.get_classes(), sorted(p.name for p in root.rglob("start_*.pt")))

    before = snapshot()
    with pytest.raises(ValueError, match="함께 고르세요"):          # 틀린 고르기
        projects.change_model(cfg, store, weights=str(o365), picks=[*good, {"model": 4, "name": "truck"}])   # 모델의 Truck 은 안 고름
    with pytest.raises(FileNotFoundError):
        projects.change_model(cfg, store, weights=str(tmp_path / "none.pt"), picks=good)
    assert snapshot() == before

    # 서버를 켠 뒤 손으로 고친 설정 — 메모리의 옛 값으로 덮지 않는다
    edited = cfg.path.read_text(encoding="utf-8") + "\n# 손으로 단 메모\npredict:\n  conf: 0.4\n"
    cfg.path.write_text(edited, encoding="utf-8")
    with pytest.raises(projects.ConfigChanged):
        projects.change_model(cfg, store, weights=str(o365), picks=good)
    assert cfg.path.read_text(encoding="utf-8") == edited and store.get_classes() == before[1]

    # 손으로 쓰는 config.yaml(첫 프로젝트) — 다시 쓰지 않고 적을 내용만
    tstore = Store(template.cfg.db)
    tstore.set_classes(["car", "person"])
    plan = projects.plan_change(template.cfg, tstore, weights="weights/yolo26n.pt", picks=[{"model": 7, "name": "truck"}])
    assert not plan["editable"] and "config.yaml" in plan["why"]
    assert "base: weights/yolo26n.pt" in plan["snippet"] and "#   - truck" in plan["snippet"]
    raw_before = template.cfg.path.read_bytes()
    with pytest.raises(projects.NotEditable):
        projects.change_model(template.cfg, tstore, weights="weights/yolo26n.pt", picks=[{"model": 7, "name": "truck"}])
    assert template.cfg.path.read_bytes() == raw_before and tstore.get_classes() == ["car", "person"]

    # 설정의 classes 와 DB 가 앞에서부터 다르면 어느 번호가 맞는지 몰라 멈춘다
    tstore.set_classes(["person", "car"], drop_extra=True)
    with pytest.raises(ValueError, match="앞에서부터 다릅니다"):
        projects.plan_change(template.cfg, tstore, weights="weights/yolo26n.pt")


def test_change_model_refuses_weights_that_changed_after_their_classes_were_read(root, template, monkeypatch, tmp_path):
    """시작 모델 바꾸기도 화면이 클래스를 읽은 파일인지 지문으로 본다(3차 리뷰 P1-03) — 미리 보기는 캐시(크기·수정 시각)로 읽어, 같은
    크기의 다른 파일이면 옛 클래스로 그린 채였다. 다르면 설정·DB·사본 모두 그대로. 해시를 잰 뒤 복사하는 사이 바뀐 사본도 설정에 적지
    않고 지운다. 미리 보기는 지문을 돌려준다."""
    import hashlib
    import os

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    seen = projects.plan_change(cfg, store, weights=str(o365))["sha256"]
    assert seen == hashlib.sha256(b"o365-weights").hexdigest()

    def snapshot():
        return (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))

    before = snapshot()
    st = o365.stat()
    o365.write_bytes(b"o365-other!!")                                  # 같은 크기·같은 시각 — 캐시는 옛 클래스를 준다
    os.utime(o365, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(projects.WeightsChanged):
        projects.change_model(cfg, store, weights=str(o365), picks=picks, expect_sha256=seen)
    assert snapshot() == before

    o365.write_bytes(b"o365-weights")
    real = projects._copy_bytes

    def copy_then_swap(src, dest):
        Path(src).write_bytes(b"retrained")
        real(src, dest)

    monkeypatch.setattr(projects, "_copy_bytes", copy_then_swap)
    with pytest.raises(projects.WeightsChanged):
        projects.change_model(cfg, store, weights=str(o365), picks=picks, expect_sha256=seen)
    assert snapshot() == before                                        # 바뀐 사본(임시 파일)을 바꿔 끼우지 않고 지웠다

    monkeypatch.setattr(projects, "_copy_bytes", real)
    o365.write_bytes(b"o365-weights")
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, expect_sha256=seen)
    assert out["added"] == ["cone"] and cfg.get("project.model_history")[-1]["sha256"] == seen


def test_change_model_finishes_when_classes_txt_cannot_be_written(root, template, monkeypatch, tmp_path):
    """classes.txt 를 못 써도(Windows 에서 다른 프로그램이 파일을 쥐었다) 시작 모델 바꾸기는 끝까지 간다 — 전에는 PermissionError 가
    그대로 나가 500 인데, DB 에는 새 클래스가 붙고 설정 파일·시작 모델은 옛것이었다(2026-12-04 다시 리뷰 — 클래스 지우기와 같은
    꼴, `config.write_classes_txt`). 경고는 돌려주는 값의 warning 이고 임시 파일은 남지 않는다. 다음에 쓸 수 있으면 다시 쓴다."""
    import os

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    old_txt = cfg.classes_txt.read_text(encoding="utf-8")
    real = os.replace

    def held(src, dst):
        if Path(dst) == cfg.classes_txt:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(dst))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", held)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert out["added"] == ["cone"] and cfg.classes_txt.name in out["warning"]
    assert store.get_classes() == ["walker", "car", "cone"]
    again = Config.load(cfg.path)                                     # 설정 파일까지 썼다
    assert again.get("classes") == ["walker", "car", "cone"] and again.get("model.base") == out["base"]
    assert cfg.classes_txt.read_text(encoding="utf-8") == old_txt    # 옛 목록 그대로
    assert not cfg.classes_txt.with_name(cfg.classes_txt.name + ".tmp").exists()

    monkeypatch.setattr(os, "replace", real)
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert "warning" not in out
    assert cfg.classes_txt.read_text(encoding="utf-8").split() == ["walker", "car", "cone"]


def test_change_model_changes_nothing_when_the_config_file_cannot_be_written(root, template, monkeypatch, tmp_path):
    """설정 파일(project.yaml)을 못 쓰면(다른 프로그램이 쥠·읽기 전용·디스크 꽉 참) 아무것도 바꾸지 않고 ConfigWriteFailed — 전에는
    DB 에 새 클래스를 먼저 붙인 뒤 설정 파일을 써서, 못 쓰면 글 없는 500 인데 DB 에는 클래스가 붙고 시작 모델은 옛것이었다. 다시 하면
    그 클래스가 '새로 붙는 것' 에서 빠져 기록(model_history 의 added)도 틀렸다(2026-12-04 다시 리뷰). 임시 파일은 남지 않고, 풀린 뒤
    다시 하면 처음 한 것처럼 된다. 이번에 복사한 시작 가중치도 지운다(세 번째 리뷰 검증 — 그 파일을 가리키는 설정이 없다)."""
    import copy
    import os

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg))
    raw = copy.deepcopy(cfg.raw)
    real = os.replace

    def held(src, dst):
        if Path(dst) == cfg.path:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(dst))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", held)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    with pytest.raises(projects.ConfigWriteFailed, match="바꾸지 않았습니다"):
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    assert cfg.raw == raw
    assert not cfg.path.with_name(cfg.path.name + ".tmp").exists()

    monkeypatch.setattr(os, "replace", real)
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "cone"]
    assert Config.load(cfg.path).get("project.model_history")[-1]["added"] == ["cone"]


def test_change_model_puts_the_config_file_back_when_the_db_write_fails(root, template, monkeypatch, tmp_path):
    """설정 파일을 쓴 뒤 DB 에 클래스를 붙이다 실패하면(DB 잠김 등) 설정 파일을 옛 바이트로 되돌린다 — 설정에만 새 시작 모델·클래스가
    적히고 DB 에는 없는 채로 남지 않게(2026-12-04 다시 리뷰 — 쓰는 순서를 설정 파일 먼저로 바꾼 짝). 세 번째 리뷰 검증: 오류는
    무엇이 바뀌었는지 말하는 ConfigWriteFailed 이고(전에는 sqlite 오류 그대로 — 화면은 'HTTP 500' 만), 이번에 복사한 가중치도 지운다
    (설정 파일이 옛것이라 그 파일을 가리키는 곳이 없다)."""
    import copy
    import sqlite3

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg))
    raw = copy.deepcopy(cfg.raw)
    real = Store.set_classes

    def locked(self, *a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Store, "set_classes", locked)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    with pytest.raises(projects.ConfigWriteFailed, match="되돌려 시작 모델·클래스는 바꾸지 않았습니다") as err:
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert isinstance(err.value.__cause__, sqlite3.OperationalError)
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    assert cfg.raw == raw and not cfg.path.with_name(cfg.path.name + ".tmp").exists()

    monkeypatch.setattr(Store, "set_classes", real)                       # 풀린 뒤 다시 하면 된다
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert out["copied"] and out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "cone"]
    assert len(start_copies(cfg)) == len(before[3]) + 1


def test_change_model_does_not_rename_a_class_another_process_adds_while_writing(root, template, monkeypatch, tmp_path):
    """시작 모델 바꾸기가 클래스를 확인한 뒤 설정 파일을 쓰는 사이 다른 프로세스(도구·CLI 스캔·다른 서버)가 클래스를 더하고 그 번호로
    박스를 저장하면 — 전에는 계획한 목록으로 set_classes 해 그 클래스를 계획한 이름(cone)으로 덮었다: 박스의 뜻이 바뀌고 바꾸기는
    성공으로 끝났다(2026-12-04 세 번째 리뷰 검증 — 확인과 쓰기 사이에 설정 파일 쓰기가 끼었다). 이제 같은 트랜잭션 안에서 보고
    ConfigChanged(409) — 설정 파일은 옛 바이트, 다른 프로세스의 클래스와 박스는 그대로, 복사한 가중치·임시 파일도 남지 않는다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    img = new_image(store, root, "other.jpg")
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), start_copies(cfg))
    real = projects._write_text
    seen = {}

    def write_while_another_process_adds(path, text):
        if Path(path) == cfg.path and not seen:
            other = Store(cfg.db)                                            # 다른 프로세스의 연결
            seen["idx"] = other.add_class("bike")
            other.set_boxes(img, [Box(seen["idx"], 0.5, 0.5, 0.2, 0.2, None, "human")])
        return real(path, text)

    monkeypatch.setattr(projects, "_write_text", write_while_another_process_adds)
    with pytest.raises(projects.ConfigChanged, match="그사이 바뀌었습니다"):
        projects.change_model(cfg, store, weights=str(o365),
                              picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert seen["idx"] == 2
    assert store.get_classes() == ["walker", "car", "bike"]                  # 덮지 않았다
    assert [b.cls for b in store.get_boxes(img)] == [2]                       # 그 박스는 여전히 bike
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), start_copies(cfg)) == before


def test_change_model_asks_before_a_new_class_takes_boxes_past_the_list(root, template, monkeypatch, tmp_path):
    """뒤에 붙을 번호(2 — cone)를 이미 쓰는 박스(목록 밖 번호 — 앱 밖에서 쓴 줄·이름을 잃은 클래스)가 있으면, 전에는 미리 보기가 그 박스를
    말하지 않고 바꾸기가 set_classes 의 기본(adopt=True)으로 그 박스를 cone 박스로 넘겼다 — 화면의 확인 창은 '지금 클래스 번호와 박스는
    그대로입니다' 라고 했다(2026-12-05 0937f1a 독립 재검증 ce-1: 클래스 더하기·목록 늘리기는 같은 박스 때문에 묻는다). 이제 미리 보기가 그
    박스를 adopt 로 세어 주고(그 뒤 번호의 박스는 이 바꾸기가 만들지 않는 번호라 세지 않는다), 확인한 수(adopt)가 없거나 다르면 가중치를
    복사하거나 설정 파일을 쓰기 전에 ModelAdopts — 아무것도 바뀌지 않는다. 같은 수를 실으면 바꾼다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    a = new_image(store, root, "a.jpg")
    b = new_image(store, root, "b.jpg")
    store.set_boxes(a, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human"), Box(2, 0.2, 0.2, 0.1, 0.1, None, "human")])
    store.set_boxes(b, [Box(3, 0.5, 0.5, 0.2, 0.2, None, "human")])         # 그 뒤 번호 — 이 바꾸기가 만들지 않는다
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    plan = projects.plan_change(cfg, store, weights=str(o365), picks=picks)
    assert plan["adopt"] == {"total": 2, "images": 1, "ids": [a], "boxes": [{"index": 2, "name": "cone", "n": 2}]}
    assert projects.plan_change(cfg, store, weights=str(o365), picks=picks[:1])["adopt"] == {}   # 붙이는 것이 없으면 없다
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg))
    wrote = []                                          # 가중치 복사·설정 파일 쓰기 — 막을 때는 하나도 부르지 않는다(쓰기 전에 본다)
    real_copy, real_write = projects._copy_start, projects._write_text
    monkeypatch.setattr(projects, "_copy_start", lambda *a: (wrote.append("copy"), real_copy(*a))[1])
    monkeypatch.setattr(projects, "_write_text", lambda *a: (wrote.append("config"), real_write(*a))[1])
    for adopt in (None, {}, {2: 1}, {2: 2, 3: 1}):
        with pytest.raises(projects.ModelAdopts) as err:
            projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt=adopt)
        assert (err.value.held, err.value.names, err.value.confirmed) == ({2: 2}, {2: "cone"}, adopt), adopt
        assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
        assert wrote == [], wrote
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 2})
    assert wrote == ["copy", "config"], wrote
    assert out["added"] == ["cone"] and out["copied"] is True and store.get_classes() == ["walker", "car", "cone"]
    assert [x.cls for x in store.get_boxes(a)] == [2, 2]                     # 번호 그대로 — 그 번호의 클래스가 생겼다
    assert Config.load(cfg.path).get("classes") == ["walker", "car", "cone"]


def test_change_model_goes_ahead_when_the_confirmed_boxes_are_gone(root, template, monkeypatch, tmp_path):
    """미리 보기에서 뒤에 붙을 번호(2 — cone)의 박스 2개를 보고 확인했는데 바꾸기 전에 그 박스를 다른 탭에서 car 로 고쳤다 — 넘길 박스가
    없으니 확인한 수(adopt={2: 2})가 지금 센 것(없음)과 달라도 그대로 바꾼다(store._adopt_check 와 같은 규칙). 2026-12-05 0937f1a 독립
    재검증 ce-1 을 고친 뒤의 리뷰: 이것을 지키는 테스트가 없어, 없어진 박스도 확인한 수와 다르다고 막는(ModelAdopts({})) 돌연변이가
    살아남았다 — 서버에서는 adopt_reply 가 빈 held 의 min() 에서 죽어 500 이었다(아래 서버 쪽 테스트)."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    a = new_image(store, root, "a.jpg")
    store.set_boxes(a, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human"), Box(2, 0.2, 0.2, 0.1, 0.1, None, "human")])
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    seen = projects.plan_change(cfg, store, weights=str(o365), picks=picks)["adopt"]
    assert seen["boxes"] == [{"index": 2, "name": "cone", "n": 2}]
    store.set_boxes(a, [Box(1, 0.5, 0.5, 0.2, 0.2, None, "human")])        # 확인 창을 보는 사이 다른 탭에서 car 로 고쳤다
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 2})
    assert out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "cone"]
    assert [x.cls for x in store.get_boxes(a)] == [1]                       # 넘긴 박스는 없다
    assert Config.load(cfg.path).get("classes") == ["walker", "car", "cone"]


def test_change_model_counts_boxes_on_a_config_only_class_it_attaches(root, template, monkeypatch, tmp_path):
    """설정에만 있는 뒤쪽 클래스(손으로 더했는데 서버를 켤 때의 맞추기가 DB 에 붙이지 못했다 — 설정 [walker, car, bus] · DB [walker, car])도
    이 바꾸기가 DB 에 붙이니, 그 번호(2 — bus)를 이미 쓰는 박스도 미리 보기의 adopt 가 세고 바꾸기가 가중치를 복사하기 전에 묻는다 —
    세는 범위는 DB 목록 길이부터다. 2026-12-05 0937f1a 독립 재검증 ce-1 을 고친 뒤의 리뷰에서 살아남은 돌연변이(범위를 '목록 길이 - 새로
    붙는 수' 부터)를 잡는다: 그러면 미리 보기가 이 박스를 빼고, 바꾸기는 쓰기 트랜잭션에서야 막혀 다시 받은 미리 보기도 그 박스를
    말하지 않으니 확인할 수가 없었다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    a = new_image(store, root, "a.jpg")
    store.set_boxes(a, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human")])
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    raw["classes"] = ["walker", "car", "bus"]                               # 손으로 더했다 — DB 에는 아직 없다
    project.cfg.path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = Config.load(project.cfg.path)
    assert store.get_classes() == ["walker", "car"]
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    plan = projects.plan_change(cfg, store, weights=str(o365), picks=picks)
    assert plan["classes"] == ["walker", "car", "bus", "cone"] and plan["added"] == ["cone"], plan
    assert plan["adopt"] == {"total": 1, "images": 1, "ids": [a], "boxes": [{"index": 2, "name": "bus", "n": 1}]}
    before = (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))
    wrote = []                                          # 가중치 복사·설정 파일 쓰기 — 막을 때는 하나도 부르지 않는다(쓰기 전에 본다)
    real_copy, real_write = projects._copy_start, projects._write_text
    monkeypatch.setattr(projects, "_copy_start", lambda *a: (wrote.append("copy"), real_copy(*a))[1])
    monkeypatch.setattr(projects, "_write_text", lambda *a: (wrote.append("config"), real_write(*a))[1])
    with pytest.raises(projects.ModelAdopts) as err:
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert (err.value.held, err.value.names, wrote) == ({2: 1}, {2: "bus"}, [])
    assert (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 1})
    assert out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "bus", "cone"]
    assert [x.cls for x in store.get_boxes(a)] == [2]                       # 번호 그대로 — 이제 bus 박스다
    assert Config.load(cfg.path).get("classes") == ["walker", "car", "bus", "cone"]


def test_change_model_stops_when_boxes_take_the_new_number_while_it_writes(root, template, monkeypatch, tmp_path):
    """확인(또는 미리 보기) 뒤 설정 파일을 쓰는 사이 다른 프로세스(폴더 스캔·도구)가 뒤에 붙을 번호로 박스를 넣으면 — DB 쓰기 트랜잭션이
    확인한 수와 견줘 막고(store.ClassAdopts), 설정 파일을 옛 바이트로 되돌리고 이번에 복사한 가중치를 지운 뒤 ModelAdopts(지금 센 수)로
    끝난다(2026-12-05 0937f1a 독립 재검증 ce-1 — 전에는 그 박스까지 말없이 새 클래스에 넘겼다). 확인한 수가 없던 때(박스가 없었다)도 같다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    imgs = [new_image(store, root, f"{n}.jpg") for n in ("a", "b", "c")]
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg))
    real = projects._write_text
    late = []

    def write_while_a_scan_adds(path, text):
        if Path(path) == cfg.path and late:
            Store(cfg.db).set_boxes(late.pop(), [Box(2, 0.5, 0.5, 0.2, 0.2, None, "auto")])    # 다른 프로세스의 연결
        return real(path, text)

    monkeypatch.setattr(projects, "_write_text", write_while_a_scan_adds)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    late.append(imgs[0])                                                     # 미리 보기 때는 없던 박스
    with pytest.raises(projects.ModelAdopts) as err:
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert (err.value.held, err.value.names, err.value.confirmed) == ({2: 1}, {2: "cone"}, None)
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    late.append(imgs[1])                                                     # 1개를 보고 확인했는데 그사이 하나 더
    with pytest.raises(projects.ModelAdopts) as err:
        projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 1})
    assert (err.value.held, err.value.confirmed) == ({2: 2}, {2: 1})
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 2})     # 새 수를 보고 다시
    assert out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "cone"]


def test_change_model_says_what_it_left_when_boxes_took_the_new_number_and_the_config_was_not_put_back(
        root, template, monkeypatch, tmp_path, capsys):
    """쓰기 트랜잭션이 뒤에 붙을 번호의 박스가 확인한 뒤 바뀌어 막았는데(store.ClassAdopts) 설정 파일을 옛 바이트로 되돌리지 않은 두
    때(2026-12-05 0937f1a 독립 재검증 ce-1 — 전에는 그 박스를 보지 않고 넘겨 이 때가 없었다). (가) 그새 다른 프로그램이 설정 파일을 다시
    썼다 — 그 내용을 지우지 않고 ConfigChanged(409)가 박스가 바뀌었다고 말한다. (나) 되돌리기가 실패했다 — 설정에만 새 클래스가 남아,
    서버를 다시 켜거나 labeler.py 의 scan·label 을 돌리면 그 클래스를 묻지 않고 붙여(heal_config_classes·discover_classes 는 잃은 이름을
    되살리는 길이라 set_classes 의 adopt 기본 그대로) 이번에 막은 박스가 새 클래스 박스가 된다 — ConfigWriteFailed 의 글이 다시 켜기를
    권하지 않고 그것을 먼저 말한다(처음 고친 글은 다시 켜기만 말했다 — 고친 뒤 다시 본 것). 그 말이 맞는지 다시 켤 때·label 의
    맞추기(heal_config_classes)와 scan 의 목록 쓰기(discover_classes — 같은 상태의 DB 사본으로)로 본다."""
    import sqlite3

    from autolabel import projects
    from autolabel.ingest import discover_classes, heal_config_classes
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    imgs = [new_image(store, root, f"{n}.jpg") for n in ("a", "b")]
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    old, copies = cfg.path.read_bytes(), start_copies(cfg)
    theirs = old + "# 다른 프로그램이 다시 씀\n".encode("utf-8")
    real_text, real_bytes = projects._write_text, projects._write_bytes

    def write_then_a_scan_adds_and_another_program_writes(path, text):
        real_text(path, text)
        if Path(path) == cfg.path:
            Store(cfg.db).set_boxes(imgs[0], [Box(2, 0.5, 0.5, 0.2, 0.2, None, "auto")])        # 다른 프로세스의 연결
            cfg.path.write_bytes(theirs)

    monkeypatch.setattr(projects, "_write_text", write_then_a_scan_adds_and_another_program_writes)
    with pytest.raises(projects.ConfigChanged) as err:                                         # (가)
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert "새 클래스 번호를 쓰는 박스가 확인한 뒤 바뀌었습니다" in str(err.value) and "되돌리지 않았습니다" in str(err.value)
    assert cfg.path.read_bytes() == theirs                                    # 지우지 않았다
    assert store.get_classes() == ["walker", "car"] and start_copies(cfg) == copies
    assert "[경고]" in capsys.readouterr().out

    cfg.path.write_bytes(old)                                                 # 같은 설정 — (나) 를 위해 주석만 치운다
    writes = []

    def write_then_a_scan_adds(path, text):
        real_text(path, text)
        if Path(path) == cfg.path:
            Store(cfg.db).set_boxes(imgs[1], [Box(2, 0.5, 0.5, 0.2, 0.2, None, "auto")])

    def put_back_fails(path, data):
        if Path(path) == cfg.path:
            writes.append(path)
            if len(writes) == 2:                                              # 첫째는 새 설정, 둘째는 되돌리기
                raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real_bytes(path, data)

    monkeypatch.setattr(projects, "_write_text", write_then_a_scan_adds)
    monkeypatch.setattr(projects, "_write_bytes", put_back_fails)
    with pytest.raises(projects.ConfigWriteFailed) as err:                                     # (나) — 1개를 보고 확인했다
        projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={2: 1})
    msg = str(err.value)
    assert "새 클래스 번호를 쓰는 박스가 확인한 뒤 바뀌어" in msg and "되돌리지 못했습니다" in msg, msg
    assert ("서버를 다시 켜거나 labeler.py 의 scan·label 을 돌리면 설정에만 있는 뒤쪽 클래스를 묻지 않고 DB 에 붙여 그 번호의 박스가 "
            "새 클래스 박스가 됩니다") in msg, msg
    assert "그 전에" in msg and "손으로 고치세요" in msg and "DB 에 붙입니다" not in msg, msg
    assert "[경고]" in capsys.readouterr().out
    monkeypatch.setattr(projects, "_write_bytes", real_bytes)
    disk = Config.load(cfg.path)
    assert disk.get("classes") == ["walker", "car", "cone"] and store.get_classes() == ["walker", "car"]
    copy = tmp_path / "scan_copy.db"                                          # labeler.py scan — 같은 상태의 사본으로
    src, dst = sqlite3.connect(cfg.db), sqlite3.connect(copy)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    scanned = Store(copy)
    discover_classes(disk, scanned)                                           # 폴더 스캔의 목록 쓰기 — 묻지 않고 붙인다
    assert scanned.get_classes() == ["walker", "car", "cone"]
    assert [[x.cls for x in scanned.get_boxes(i)] for i in imgs] == [[2], [2]]
    lines = heal_config_classes(disk, store)                                  # 서버를 다시 켤 때(label 도) — 묻지 않고 붙인다
    assert "설정에만 있던 클래스 1개를 DB 뒤에 붙였습니다: cone" in "\n".join(lines), lines
    assert store.get_classes() == ["walker", "car", "cone"]
    assert [[x.cls for x in store.get_boxes(i)] for i in imgs] == [[2], [2]]   # 막았던 두 박스가 cone 박스가 됐다


def test_set_classes_refuse_rename_only_appends():
    """set_classes(refuse_rename=True) — 같은 트랜잭션 안에서 바꿀 번호에 다른 이름이 있으면 아무것도 쓰지 않고 ClassesChanged.
    같은 이름(다시 쓰기)·뒤에 붙이기·목록보다 뒤의 클래스(그대로 둔다)는 된다."""
    import tempfile

    from autolabel.store import ClassesChanged

    with tempfile.TemporaryDirectory() as d:
        store = Store(Path(d) / "x.db")
        store.set_classes(["a", "b"])
        store.set_classes(["a", "b", "c"], refuse_rename=True)
        assert store.get_classes() == ["a", "b", "c"]
        store.add_class("d")
        store.set_classes(["a", "b"], refuse_rename=True)                    # 뒤의 c·d 는 그대로
        assert store.get_classes() == ["a", "b", "c", "d"]
        with pytest.raises(ClassesChanged) as err:
            store.set_classes(["a", "x", "c", "y", "e"], refuse_rename=True)
        assert err.value.indexes == [1, 3]
        assert store.get_classes() == ["a", "b", "c", "d"]                   # 아무것도 안 바꿨다
        store.set_classes(["a", "x"])                                         # 기본값은 그대로 덮는다(스캔이 설정을 따를 때)
        assert store.get_classes() == ["a", "x", "c", "d"]


def test_change_model_cleans_up_a_failed_weights_copy(root, template, monkeypatch, tmp_path):
    """시작 가중치를 models/<이름>/ 에 복사하다 실패하면(디스크가 참 — C: 는 남은 공간이 적다) 반쯤 쓴 임시 파일을 지우고 무엇이
    바뀌었는지 말한다(2026-12-04 세 번째 리뷰 검증 — 전에는 수백 MB 짜리 start_….pt.tmp 가 남고 글 없는 500). 설정·DB·classes.txt
    는 그대로."""
    import copy
    import shutil

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg))
    raw = copy.deepcopy(cfg.raw)

    def full(src, dst, **kw):
        Path(dst).write_bytes(b"half")                                       # 반쯤 쓰다 멈췄다
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(shutil, "copyfile", full)                          # 내용만 복사한다(_copy_bytes — 8c34aa0 검증 A5)
    with pytest.raises(projects.ConfigWriteFailed, match="복사하지 못했습니다") as err:
        projects.change_model(cfg, store, weights=str(o365),
                              picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert "바꾸지 않았습니다" in str(err.value) and "디스크" in str(err.value)
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), store.get_classes(), start_copies(cfg)) == before
    assert cfg.raw == raw


def test_change_model_finishes_when_reading_back_fails_after_both_writes(root, template, monkeypatch, tmp_path):
    """설정 파일과 DB 를 다 쓴 뒤의 읽기가 실패해도(설정 파일을 다시 읽기·DB 의 클래스 목록) 바꾸기는 성공이다 — 전에는 글 없는 500
    인데 설정·DB 는 이미 바뀌었고, cfg.raw 가 옛 값이라 서버를 다시 켤 때까지 다시 할 때마다 '설정 파일이 바뀌었습니다'(409) 였다
    (2026-12-04 세 번째 리뷰 검증). 이제 cfg.raw 는 쓴 글로 바꿔 끼우고, 목록을 못 읽으면 classes.txt 만 경고로 남긴다."""
    import sqlite3

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    real_read, real_set, real_get = Path.read_text, Store.set_classes, Store.get_classes
    wrote = {}

    def read_text(self, *a, **kw):
        if self == cfg.path and wrote:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(self))
        return real_read(self, *a, **kw)

    def set_classes(self, *a, **kw):
        real_set(self, *a, **kw)
        wrote["db"] = True

    def get_classes(self):
        if wrote:
            raise sqlite3.OperationalError("database is locked")
        return real_get(self)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Store, "set_classes", set_classes)
    monkeypatch.setattr(Store, "get_classes", get_classes)
    out = projects.change_model(cfg, store, weights=str(o365),
                                picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    # undo() 는 쓰지 않는다 — 픽스처 root 가 건 ROOT(임시 폴더)까지 풀려 아래의 다시 하기가 저장소에 쓴다
    monkeypatch.setattr(Path, "read_text", real_read)
    monkeypatch.setattr(Store, "set_classes", real_set)
    monkeypatch.setattr(Store, "get_classes", real_get)
    assert out["added"] == ["cone"] and "classes.txt" in out["warning"] and "database is locked" in out["warning"]
    assert cfg.raw == Config.load(cfg.path).raw                              # 다시 읽은 것과 같다
    assert cfg.raw["classes"] == ["walker", "car", "cone"] and cfg.get("model.base") == out["base"]
    assert store.get_classes() == ["walker", "car", "cone"]
    # 서버를 다시 켜지 않고 다시 할 수 있다(전에는 '설정 파일이 서버를 켠 뒤 바뀌었습니다')
    again = projects.change_model(cfg, store, weights=str(o365),
                                  picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert again["added"] == [] and again["base"] == out["base"]


def test_a_double_fault_is_healed_when_the_server_restarts(root, template, monkeypatch, tmp_path, capsys):
    """DB 쓰기가 실패하고 설정 파일 되돌리기마저 실패하면 설정에만 새 시작 모델·클래스가 남는다 — 전의 경고는 '서버를 다시 켜면 설정을
    다시 읽습니다' 였지만 다시 켜도 그 클래스는 DB 에 안 들어가, 자동 라벨링이 DB 의 목록으로 잇느라 그 클래스의 예측을 말없이
    버렸다(2026-12-04 세 번째 리뷰 검증 — 프로세스가 두 쓰기 사이에 죽어도 같다). 이제 오류 글이 그 상태와 할 일을 말하고, 서버를 켤 때
    설정에만 있는 뒤쪽 클래스를 DB 에 붙인다(ingest.append_config_classes). 설정이 가리키는 복사한 가중치는 지우지 않는다."""
    import sqlite3

    from fastapi.testclient import TestClient

    from autolabel import projects
    from autolabel.server import create_app

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    real_set, real_bytes = Store.set_classes, projects._write_bytes
    writes = []

    def locked(self, *a, **kw):
        raise sqlite3.OperationalError("database is locked")

    def second_write_fails(path, data):
        writes.append(Path(path))
        if Path(path) == cfg.path and writes.count(cfg.path) == 2:             # 첫째는 새 설정, 둘째는 되돌리기
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real_bytes(path, data)

    monkeypatch.setattr(Store, "set_classes", locked)
    monkeypatch.setattr(projects, "_write_bytes", second_write_fails)
    with pytest.raises(projects.ConfigWriteFailed, match="되돌리지 못했습니다") as err:
        projects.change_model(cfg, store, weights=str(o365),
                              picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert "다시 켜면" in str(err.value) and "DB 에 붙입니다" in str(err.value)
    printed = capsys.readouterr().out
    assert "[경고]" in printed and "설정을 다시 읽습니다" not in printed
    monkeypatch.setattr(Store, "set_classes", real_set)
    monkeypatch.setattr(projects, "_write_bytes", real_bytes)
    disk = Config.load(cfg.path)
    assert disk.get("classes") == ["walker", "car", "cone"] and store.get_classes() == ["walker", "car"]
    assert (root / disk.get("model.base")).is_file()                          # 설정이 가리키는 가중치는 남았다

    client = TestClient(create_app(disk, label="people", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    assert "설정에만 있던 클래스 1개를 DB 뒤에 붙였습니다: cone" in capsys.readouterr().out
    assert client.get("/api/state").json()["classes"] == ["walker", "car", "cone"]
    assert disk.classes_txt.read_text(encoding="utf-8").split() == ["walker", "car", "cone"]
    _, saved = label_with(disk, store, FakeModel(O365, [[*far(0), 0.9, 2]]), new_image(store, root, "cone.jpg"))
    assert saved == [(2, 0.9)]                                                # cone 의 예측이 저장된다


def test_the_server_starts_when_appending_config_classes_fails(cfg, store, monkeypatch, capsys):
    """서버를 켤 때 설정의 클래스를 DB 에 붙이다 실패해도(DB 잠김·손상된 클래스 표) 서버는 켜지고 경고만 찍는다 — 고치는 길이
    서버를 못 켜게 하면 안 된다(2026-12-04 세 번째 리뷰 검증)."""
    import sqlite3

    from fastapi.testclient import TestClient

    from autolabel import ingest, server

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ingest, "append_config_classes", locked)      # heal_config_classes 가 부른다(서버·label 명령이 함께 씀)
    client = TestClient(server.create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    assert "[경고] 설정의 클래스를 DB 에 붙이지 못했습니다(database is locked)" in capsys.readouterr().out
    assert client.get("/api/state").json()["classes"] == list(cfg.get("classes"))


def test_append_config_classes_only_appends(cfg, store, monkeypatch):
    """서버를 켤 때 설정에만 있는 뒤쪽 클래스를 DB 에 붙이는 것 — 덮지 않는다: DB 가 비었으면(첫 스캔이 넣는다)·앞부분이 다르면·설정이
    짧거나 같으면 그대로, 붙이는 사이 다른 프로세스가 그 번호에 다른 이름을 넣었으면(트랜잭션 안에서 봄) 그대로."""
    import tempfile

    from autolabel.ingest import append_config_classes

    names = list(cfg.get("classes"))                     # helpers.CLASSES — cone 은 이미 있다
    assert append_config_classes(cfg, store) == [] and store.get_classes() == names          # 같다
    cfg.raw["classes"] = [*names, "helmet", "vest"]
    assert append_config_classes(cfg, store) == ["helmet", "vest"]
    assert store.get_classes() == [*names, "helmet", "vest"]
    cfg.raw["classes"] = names                                                                # 설정이 짧다 — DB 의 뒤는 그대로
    assert append_config_classes(cfg, store) == [] and store.get_classes() == [*names, "helmet", "vest"]
    cfg.raw["classes"] = ["other", *names[1:], "helmet", "vest", "boots"]                     # 앞이 다르다
    assert append_config_classes(cfg, store) == [] and store.get_classes() == [*names, "helmet", "vest"]

    # 읽은 뒤(helmet 까지) 다른 프로세스가 그다음 번호에 vest 를 넣었다 — 설정은 그 번호를 boots 로 적었다
    cfg.raw["classes"] = [*names, "helmet", "boots", "gloves"]
    real_get = Store.get_classes
    monkeypatch.setattr(Store, "get_classes", lambda self: [*names, "helmet"])
    assert append_config_classes(cfg, store) == []
    monkeypatch.setattr(Store, "get_classes", real_get)
    assert store.get_classes() == [*names, "helmet", "vest"]                                  # vest 를 boots 로 덮지 않았다

    with tempfile.TemporaryDirectory() as d:                                                 # 첫 스캔 전 — 스캔이 넣는다
        empty = Store(Path(d) / "x.db")
        assert append_config_classes(cfg, empty) == [] and empty.get_classes() == []


def test_a_bare_weights_name_is_found_in_weights_like_the_start_model(multi, root, monkeypatch):
    """설정의 `model.base` 를 이름만(`yolo26n.pt`) 적은 프로젝트 — `GET /api/model` 은 `weights/<이름>` 으로 찾아 '있다' 고 알리고 화면은
    그 글자를 그대로 미리 보기로 보낸다. 미리 보기도 같은 자리를 찾아야 한다 (2026-12-02, Gemini 리뷰 묶음 11 — 전에는 사용자 데이터
    폴더 바로 아래만 봐서 '시작 모델 바꾸기' 를 열자마자 404 였다)."""
    from autolabel import projects

    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    assert projects.weights_path("yolo26n.pt") == coco
    assert projects.weights_path("weights/yolo26n.pt") == root / "weights" / "yolo26n.pt"
    (root / "yolo26n.pt").write_bytes(b"here")                       # 사용자 데이터 바로 아래에 있으면 그것이 먼저(pretrained_path 와 같다)
    assert projects.weights_path("yolo26n.pt") == root / "yolo26n.pt"
    (root / "yolo26n.pt").unlink()
    assert projects.weights_path("none.pt") == root / "none.pt"        # 어디에도 없으면 전처럼(404 는 부르는 쪽)
    body = {"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt", "classes": [{"name": "person", "model": 0}]}
    assert multi.post("/api/projects", json=body).status_code == 200
    plan = multi.post("/p/cones/api/model/plan", json={"weights": "yolo26n.pt"})
    assert plan.status_code == 200, plan.text


def test_server_changes_the_start_model(multi, root, monkeypatch):
    from autolabel import jobs as jobs_mod, projects

    body = {"name": "cones", "title": "라바콘", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}, {"name": "helmet"}]}
    assert multi.post("/api/projects", json=body).status_code == 200
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})

    cur = multi.get("/p/cones/api/model").json()
    assert cur["editable"] and cur["base"] == "weights/yolo26m-objv1-150.pt" and not cur["trained"]
    assert cur["class_map"] == {"Traffic cone": "cone"} and cur["classes"] == ["person", "cone", "helmet"]
    vis = multi.get("/p/visible/api/model").json()
    assert not vis["editable"] and "config.yaml" in vis["why"] and vis["classes"] == ["car", "person"]
    assert vis["base_exists"] is False          # weights/yolo26m.pt 는 사용자 데이터에 없다(서버를 켠 폴더 기준으로 찾지 않는다)
    assert "weights/yolo26n.pt" in [w["path"] for w in multi.get("/p/cones/api/model/weights").json()["weights"]]

    plan = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"}).json()
    assert plan["picks"] == [] and plan["kept"] == ["Traffic cone"] and plan["problems"] == []   # person 은 이름이 같아 잠김
    assert multi.post("/p/cones/api/model/plan", json={"weights": "weights/none.pt"}).status_code == 404
    bad = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "truck"}]}
    assert multi.put("/p/cones/api/model", json=bad).status_code == 400
    assert multi.put("/p/cones/api/model", json={"weights": "weights/yolo26n.pt"}).status_code == 400    # picks 없음
    assert multi.put("/p/visible/api/model", json={"weights": "weights/yolo26n.pt", "picks": []}).status_code == 409

    good = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "car"}]}
    busy = jobs_mod.JobManager.busy
    monkeypatch.setattr(jobs_mod.JobManager, "busy", property(lambda self: True))
    assert multi.put("/p/cones/api/model", json=good).status_code == 409                    # 작업이 도는 중
    monkeypatch.setattr(jobs_mod.JobManager, "busy", busy)
    r = multi.put("/p/cones/api/model", json=good)
    assert r.status_code == 200, r.text
    assert r.json()["added"] == ["car"] and r.json()["base"] == "weights/yolo26n.pt"
    # 서버를 다시 켜지 않고 바뀌었다 — 클래스는 뒤에 붙고, 남긴 별칭의 키는 여전히 클래스 이름으로 못 쓴다
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone", "helmet", "car"]
    cur = multi.get("/p/cones/api/model").json()
    assert cur["base"] == "weights/yolo26n.pt" and cur["class_map"] == {"Traffic cone": "cone"}
    assert multi.post("/p/cones/api/classes", json={"name": "traffic cone"}).status_code == 400
    assert multi.get("/p/visible/api/state").json()["classes"] == ["car", "person"]


def test_server_answers_409_when_the_weights_changed_after_inspect(multi, root, monkeypatch):
    """서버도 지문을 견준다(3차 리뷰 P1-03) — inspect·미리 보기가 sha256 을 돌려주고, 만들기·바꾸기가 그것을 실어 오면 다른 파일일 때
    409(아무것도 안 만들고 안 바꾼다). 맞으면 그대로 된다."""
    import hashlib

    from autolabel import projects

    w = root / "weights" / "yolo26m-objv1-150.pt"
    info = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    assert info["sha256"] == hashlib.sha256(w.read_bytes()).hexdigest()
    body = {"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt", "sha256": info["sha256"],
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    w.write_bytes(b"another model")
    r = multi.post("/api/projects", json=body)
    assert r.status_code == 409 and "클래스를 읽은 뒤 바뀌었습니다" in r.json()["detail"]
    assert r.json()["weights_changed"] is True                   # 화면이 그 파일을 다시 읽게 하는 표시(4차 리뷰)
    assert not (root / "data" / "cones").exists()
    w.write_bytes(b"o365")
    assert multi.post("/api/projects", json=body).status_code == 200

    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    plan = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"}).json()
    assert plan["sha256"] == hashlib.sha256(b"coco").hexdigest()
    put = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "car"}], "sha256": plan["sha256"]}
    coco.write_bytes(b"other")
    r = multi.put("/p/cones/api/model", json=put)
    assert r.status_code == 409 and "클래스를 읽은 뒤 바뀌었습니다" in r.json()["detail"] and r.json()["weights_changed"] is True
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone"]
    coco.write_bytes(b"coco")
    assert multi.put("/p/cones/api/model", json=put).status_code == 200


def test_weights_swapped_while_their_classes_are_read_are_not_fingerprinted(multi, root, monkeypatch):
    """클래스를 읽는 사이 가중치 파일이 바뀌면(학습이 best.pt 를 덮는 중) 클래스 읽기·미리 보기가 409 weights_changed — 지문을 읽기
    앞뒤로 잰다(`projects.info_and_sha`). 전에는 읽은 뒤에 잰 지문이라 옛 클래스와 새 파일의 지문이 함께 나가, 만들기·바꾸기가 그 지문을
    실어 오면 견주기를 그대로 지나 옛 클래스의 번호로 새 파일을 썼다(4차 리뷰). 파일이 그대로면 전처럼 답한다."""
    import hashlib

    from autolabel import projects

    w = root / "weights" / "yolo26m-objv1-150.pt"
    real = classmap.read_model_info

    def swapping(path):
        info = real(path)
        if Path(path).name == w.name and SWAP:
            w.write_bytes(SWAP.pop())          # 읽는 사이 다른 모델로 바뀐다(길이도 달라 지문 캐시의 열쇠가 바뀐다)
        return info

    SWAP = [b"a model trained meanwhile"]
    monkeypatch.setattr(classmap, "read_model_info", swapping)
    r = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"})
    assert r.status_code == 409 and r.json()["weights_changed"] is True and "읽는 사이 바뀌었습니다" in r.json()["detail"]
    info = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()   # 그대로면 답한다
    assert info["sha256"] == hashlib.sha256(b"a model trained meanwhile").hexdigest()

    multi.post("/api/projects", json={"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt",
                                      "sha256": info["sha256"],
                                      "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]})
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(projects, "_info_cache", {})
    SWAP.append(b"coco, but trained again")
    monkeypatch.setattr(classmap, "read_model_info", lambda path: (
        (coco.write_bytes(SWAP.pop()) if Path(path).name == coco.name and SWAP else None),
        fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO})(path))[1])
    r = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"})
    assert r.status_code == 409 and r.json()["weights_changed"] is True
    plan = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"}).json()
    assert plan["sha256"] == hashlib.sha256(b"coco, but trained again").hexdigest()


def _same_size_and_time(path: Path, data: bytes) -> None:
    """내용만 바꾼다 — 크기와 수정 시각(ns)은 그대로(지문·클래스 캐시의 열쇠가 같다: 복사 도구가 시각을 옮긴 파일, 거친 시각의 디스크)."""
    import os

    st = path.stat()
    assert len(data) == st.st_size
    path.write_bytes(data)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert path.stat().st_mtime_ns == st.st_mtime_ns


def test_weights_changed_with_the_same_size_and_time_are_not_answered_from_the_cache(multi, root, monkeypatch):
    """크기·수정 시각이 같은 채 내용이 바뀐 가중치 — 클래스 읽기의 앞뒤 지문이 둘 다 캐시(자리·크기·시각)에서 나와 옛 지문을 그대로
    답했고, 만들기가 새로 잰 지문과 달라 409 를 내면 화면이 다시 읽어도 같은 옛 지문을 받아 빠져나갈 길이 없었다(2026-12-21 Gemini 묶음 21
    P2). 이제 뒤 지문은 새로 재어 다르면 409 weights_changed 와 함께 그 파일의 캐시를 버리고, 다시 읽으면 새 지문을 준다."""
    import hashlib

    from autolabel import projects

    monkeypatch.setattr(projects, "_sha_cache", {})
    w = root / "weights" / "yolo26m-objv1-150.pt"
    first = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    assert first["sha256"] == hashlib.sha256(b"o365").hexdigest()
    _same_size_and_time(w, b"O365")
    r = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"})
    assert r.status_code == 409 and r.json()["weights_changed"] is True, r.text            # 전에는 200 · 옛 지문
    again = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    assert again["sha256"] == hashlib.sha256(b"O365").hexdigest()
    body = {"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt", "sha256": again["sha256"],
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    assert multi.post("/api/projects", json=body).status_code == 200


def test_a_create_refused_for_changed_weights_lets_the_next_read_see_the_new_file(multi, root, monkeypatch):
    """만들기가 새로 잰 지문이 화면의 지문(캐시에서 나온 옛 값)과 달라 409 를 냈으면 그 파일의 캐시를 버린다 — 전에는 크기·시각이 같은
    파일이면 다시 읽어도 캐시의 옛 지문이 나가 만들기가 계속 409 였다(Gemini 묶음 21 P2)."""
    import hashlib

    from autolabel import projects

    monkeypatch.setattr(projects, "_sha_cache", {})
    w = root / "weights" / "yolo26m-objv1-150.pt"
    old = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()["sha256"]
    _same_size_and_time(w, b"O365")
    body = {"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt", "sha256": old,
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    r = multi.post("/api/projects", json=body)
    assert r.status_code == 409 and r.json()["weights_changed"] is True
    again = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"})
    assert again.status_code == 200 and again.json()["sha256"] == hashlib.sha256(b"O365").hexdigest(), again.text  # 전에는 옛 지문


def test_a_model_plan_does_not_pair_cached_classes_with_a_changed_file(multi, root, monkeypatch):
    """시작 모델 미리 보기는 클래스도 캐시한다(`read_info_cached` — 자리·크기·시각). 크기·시각이 같은 채 바뀐 파일이면 옛 클래스와 옛
    지문이 함께 나갔다 — 바꾸기는 새로 잰 지문으로 409 를 내고 다시 읽어도 같은 답이었다(Gemini 묶음 21 P2). 이제 409 weights_changed 로
    두 캐시를 버리고, 다시 읽으면 새 파일의 클래스·지문이다."""
    import hashlib

    from autolabel import projects

    monkeypatch.setattr(projects, "_sha_cache", {})
    monkeypatch.setattr(projects, "_info_cache", {})
    info = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    multi.post("/api/projects", json={"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt",
                                      "sha256": info["sha256"],
                                      "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]})
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")

    def by_content(path):                       # 클래스가 파일 내용을 따른다
        p = Path(path)
        names = {0: "person", 2: "car"} if p.read_bytes() == b"coco" else {0: "person", 2: "truck"}
        return {"names": names, "nc": len(names), "task": "detect", "kind": "DetectionModel", "arch": ""}

    monkeypatch.setattr(classmap, "read_model_info", by_content)
    plan = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"}).json()
    assert plan["sha256"] == hashlib.sha256(b"coco").hexdigest()
    _same_size_and_time(coco, b"COCO")
    r = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"})
    assert r.status_code == 409 and r.json()["weights_changed"] is True, r.text            # 전에는 200 · 옛 클래스·지문
    plan = multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"}).json()
    assert plan["sha256"] == hashlib.sha256(b"COCO").hexdigest()
    assert plan["names"] == [{"id": 0, "name": "person"}, {"id": 2, "name": "truck"}]       # 새 파일의 클래스


def test_a_start_model_locked_for_a_moment_is_not_a_changed_one(multi, root, monkeypatch):
    """2026-12-24 전체 리뷰 — 클래스를 이미 읽은 시작 모델을 다른 프로그램(백신·복사)이 잠깐 쥐면, 새로 재는 뒤 지문이 None 이 되어 미리 보기가
    '읽는 사이 바뀌었습니다'(409)로 막았다. 캐시까지 버려 그다음은 글 없는 500 이었다. 못 읽은 것은 바뀐 것이 아니다 — 읽어 둔 클래스와 그
    지문으로 계속 보이고, 바꾸기는 제 해시에서 '읽지 못했습니다' 로 멈춘다(아무것도 안 바꾼다)."""
    import hashlib

    from autolabel import projects

    monkeypatch.setattr(projects, "_sha_cache", {})
    monkeypatch.setattr(projects, "_info_cache", {})
    info = multi.post("/api/projects/inspect", json={"path": "weights/yolo26m-objv1-150.pt"}).json()
    multi.post("/api/projects", json={"name": "cones", "title": "", "weights": "weights/yolo26m-objv1-150.pt",
                                      "sha256": info["sha256"],
                                      "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]})
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    locked: list[bool] = []

    def unless_locked(fn):
        def call(path):
            if locked and Path(path).name == coco.name:
                raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
            return fn(path)
        return call

    monkeypatch.setattr(projects, "_sha256", unless_locked(projects._sha256))
    monkeypatch.setattr(classmap, "read_model_info", unless_locked(fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO})))

    def ask():
        return multi.post("/p/cones/api/model/plan", json={"weights": "weights/yolo26n.pt"})

    first = ask().json()
    assert first["sha256"] == hashlib.sha256(b"coco").hexdigest()
    locked.append(True)
    for _ in range(2):                                      # 전에는 409, 그다음 500
        r = ask()
        assert r.status_code == 200 and r.json() == first, r.text
    r = multi.put("/p/cones/api/model", json={"weights": "weights/yolo26n.pt", "picks": first["picks"], "sha256": first["sha256"]})
    assert r.status_code == 500 and "읽지 못했습니다" in r.json()["detail"] and "아무것도 바꾸지 않았습니다" in r.json()["detail"], r.text
    locked.clear()
    assert ask().json() == first


def test_classes_read_before_the_fingerprint_could_be_taken_are_read_again(root, monkeypatch):
    """앞 지문만 못 쟀다(잠깐 잠겼다 풀렸다) — 그때 캐시에서 나온 클래스가 지금 파일의 것인지 알 수 없다(크기·시각이 같은 채 바뀌었을 수
    있다). 새 지문에 옛 클래스를 짝지어 내지 않고, 바뀌었다고 막지도 않고, 캐시를 버리고 한 번 더 읽는다."""
    import hashlib

    from autolabel import projects

    monkeypatch.setattr(projects, "_sha_cache", {})
    monkeypatch.setattr(projects, "_info_cache", {})
    w = root / "weights" / "a.pt"
    w.write_bytes(b"one!")

    def by_content(path):
        return {"names": {0: Path(path).read_bytes().decode()}}

    def read(path):
        return projects.read_info_cached(Path(path), by_content)

    assert read(w)["names"] == {0: "one!"}                   # 클래스만 캐시에 있다(지문은 밀려났다)
    _same_size_and_time(w, b"two!")
    assert read(w)["names"] == {0: "one!"}                   # 캐시의 열쇠가 같아 옛 클래스가 나온다
    real, first = projects._sha256, [True]

    def sha(path):
        if first:
            first.pop()
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real(path)

    monkeypatch.setattr(projects, "_sha256", sha)
    info, got = projects.info_and_sha(w, read, strict=False)
    assert (info["names"], got) == ({0: "two!"}, hashlib.sha256(b"two!").hexdigest())


def test_get_model_names_the_start_model_the_way_its_read_answers(root, cfg, store, monkeypatch, tmp_path):
    """`GET /api/model` 은 지금 시작 모델을 서버가 그 파일을 적는 글로도 돌려준다(base_path) — 창이 설정의 글(base)로 그 모델을 채워
    읽을 때 답의 path·가중치 목록의 그 파일 줄·목록의 글을 다시 읽은 답의 path 와 같은 글이고, 그 답은 지금 시작 모델이다(same). 설정에
    이름만 적었든, 적지 않았든(서버는 기본 yolo26s.pt — 창은 채워 읽지 않고 목록에서 고를 때 이 글로 알아본다), 사용자 데이터 밖이든.
    파일이 없으면 ''(2026-12-05 0937f1a 독립 재검증 sm-1: 전에는 설정에 적힌 글만 돌려줘, 창은 서버의 글을 코드의 첫 읽기가 끝나야
    알았다 — 그 전·실패한 뒤에 목록에서 고른 같은 파일이 고른 모델로 남아, 바꾸는 동안 다시 연 창이면 옛 시작 모델로 되돌리는 '바꾸기' 를
    켰다)."""
    from fastapi.testclient import TestClient

    from autolabel import projects
    from autolabel.server import create_app

    (root / "weights" / "yolo26n.pt").write_bytes(b"coco")
    (root / "weights" / "yolo26s.pt").write_bytes(b"default")
    ext = tmp_path / "Ext_Models" / "Model_X.pt"                     # 사용자 데이터(root) 밖
    ext.parent.mkdir()
    ext.write_bytes(b"ext")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26n.pt": COCO, "yolo26s.pt": COCO, ext.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    client = TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    for base, want in (("yolo26n.pt", "weights/yolo26n.pt"), (None, "weights/yolo26s.pt"), (ext.as_posix(), str(ext)),
                       ("weights/none.pt", "")):
        if base is None:
            cfg.raw["model"].pop("base", None)
        else:
            cfg.raw["model"]["base"] = base
        cur = client.get("/api/model").json()
        assert (cur.get("base_path"), cur["base_exists"]) == (want, bool(want)), base
        if not want:
            continue
        listed = [w["path"] for w in client.get("/api/model/weights").json()["weights"] if "시험 시작" in w["uses"]]
        assert listed == [want], base
        for text in [t for t in (cur["base"], want) if t]:   # 창이 채워 읽는 글(설정의 글 — 없으면 채워 읽지 않는다)·목록의 글
            r = client.post("/api/model/plan", json={"weights": text}).json()
            assert (r["path"], r["same"]) == (want, True), (base, text)


def test_picking_the_default_start_model_of_a_config_without_model_base_keeps_its_path(root, template, monkeypatch, tmp_path):
    """설정에 model.base 가 없는 프로젝트(서버는 기본 weights/yolo26s.pt 를 쓴다)에서 목록의 그 파일을 고르면 지금 시작 모델이다 — 그런데
    미리 보기가 그 시작 모델을 str(None), 곧 'None' 으로 적어 바닥 글이 '시작 모델 → None', 손으로 쓰는 설정에 적을 내용이 'model: base:
    None' 이었고, project.yaml 이면 바꾸기가 model.base 를 'None' 으로 써 그 뒤 시작 모델 파일이 없다고 했다(2026-12-05 0937f1a 독립 재검증
    sm-1 을 고친 뒤의 리뷰 R1). 이제 그 파일을 적는 글(weights/yolo26s.pt)이다."""
    from autolabel import projects
    from autolabel.config import resolve

    project, _o365 = coco_project(root, template, monkeypatch, tmp_path)
    default = root / "weights" / "yolo26s.pt"
    default.write_bytes(b"default")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26n.pt": COCO, default.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    del raw["model"]["base"]
    project.cfg.path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = Config.load(project.cfg.path)
    store = Store(cfg.db)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "car"}]
    plan = projects.plan_change(cfg, store, weights="weights/yolo26s.pt", picks=picks)
    assert (plan["base"], plan["same"], plan["copy_to"]) == ("weights/yolo26s.pt", True, None), plan
    projects.change_model(cfg, store, weights="weights/yolo26s.pt", picks=picks)
    after = Config.load(cfg.path)
    assert after.get("model.base") == "weights/yolo26s.pt" and resolve(after.base_weights).is_file()
    hand = template.cfg                                     # 손으로 쓰는 설정(config.yaml) — 적을 내용
    hand.raw["model"].pop("base")
    plan = projects.plan_change(hand, Store(hand.db), weights="weights/yolo26s.pt")
    assert plan["base"] == "weights/yolo26s.pt" and plan["same"] is True, plan
    assert "base: weights/yolo26s.pt" in plan["snippet"] and "None" not in plan["snippet"], plan["snippet"]


def test_the_weight_list_names_a_start_model_outside_the_data_folder_as_written(root, cfg, store, monkeypatch, tmp_path):
    """사용자 데이터 밖의 시작 모델을 가중치 목록은 설정에 적힌 그대로 적는다 — 견주기에 쓰는 normcase 키(Windows 는 소문자)로 적지 않는다.
    그래서 목록의 그 줄은 창이 그 모델을 채워 읽은 답의 path 와 같은 글이고, 그 줄을 다시 읽은 답도 그렇다(2026-12-05 0937f1a 독립 재검증
    sm-2: 전에는 목록이 소문자로 적어 창이 목록에서 고른 지금 시작 모델을 고른 모델로 쳤다 — 바꾸는 동안 다시 연 창이면 바꾸기가 끝날 때 옛
    시작 모델로 되돌리는 '바꾸기' 를 켰다). 키는 Windows 처럼 소문자로 접어 본다 — 다른 OS 에서도 그 길을 돈다(projects 의 os 만 바꾼다)."""
    import os
    import types

    from fastapi.testclient import TestClient

    from autolabel import projects
    from autolabel.server import create_app

    ext = tmp_path / "Ext_Models" / "Model_X.pt"                     # 사용자 데이터(root) 밖, 대소문자가 섞인 자리
    ext.parent.mkdir()
    ext.write_bytes(b"ext")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({ext.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    folded = types.SimpleNamespace(**vars(os.path))
    folded.normcase = lambda s: os.fspath(s).lower()
    monkeypatch.setattr(projects, "os", types.SimpleNamespace(**{**vars(os), "path": folded}))
    cfg.raw["model"]["base"] = ext.as_posix()
    client = TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    listed = [w["path"] for w in client.get("/api/model/weights").json()["weights"] if "시험 시작" in w["uses"]]
    assert listed == [str(ext)]
    code = client.post("/api/model/plan", json={"weights": ext.as_posix()}).json()     # 창이 설정의 글로 채워 읽는다
    pick = client.post("/api/model/plan", json={"weights": listed[0]}).json()          # 목록에서 그 줄을 골랐다
    assert (code["path"], code["same"]) == (pick["path"], pick["same"]) == (str(ext), True)


def test_the_weight_list_names_the_start_model_as_get_model_does(root, cfg, store, monkeypatch, tmp_path):
    """가중치 목록의 '… 시작' 줄은 `GET /api/model` 의 base_path·설정의 글을 읽은 답의 path 와 같은 글이다 — 설정이 사용자 데이터 밖을
    상대경로('../…')로 적어 그 글이 resolve 한 꼴과 달라도, 운영 가중치(model.weights)가 같은 파일을 다른 글(resolve 한 절대경로)로 적어도
    (목록은 시작의 글로 적는다). '..' 는 어느 OS 에서든 resolve 가 지우니 OS 를 가리지 않는다(2026-12-05 0937f1a 독립 재검증 sm-2 고침을 본
    리뷰 T1: 위 테스트들은 이미 resolve 된 임시 폴더의 절대경로만 써서, 목록을 resolve 한 꼴로 적는 판과 운영 가중치의 글이 이기는 판이
    살았다 — 그 판에서는 목록에서 고른 지금 시작 모델이 시작 모델 창의 MC.filled 에 없어 답이 올 때까지 고른 모델이 된다)."""
    from fastapi.testclient import TestClient

    from autolabel import projects
    from autolabel.server import create_app

    ext = tmp_path / "Ext_Models" / "Model_X.pt"                     # 사용자 데이터(root = tmp_path/userdata) 밖
    ext.parent.mkdir()
    ext.write_bytes(b"ext")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({ext.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    cfg.raw["model"]["base"] = "../Ext_Models/Model_X.pt"            # 사용자 데이터 기준 상대경로
    client = TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    for weights, uses in ((None, ["시험 시작"]), (str(ext.resolve()), ["시험 시작", "시험 운영"])):
        if weights:
            cfg.raw["model"]["weights"] = weights                        # 운영 가중치 = 같은 파일, 다른 글
        cur = client.get("/api/model").json()
        rows = [w for w in client.get("/api/model/weights").json()["weights"] if "시험 시작" in w["uses"]]
        code = client.post("/api/model/plan", json={"weights": cur["base"]}).json()   # 창이 설정의 글로 채워 읽는다
        assert code["same"] is True and code["path"] != str(ext.resolve()), weights   # 그 글은 resolve 한 꼴과 정말 다르다('..')
        assert [w["path"] for w in rows] == [code["path"]] and rows[0]["uses"] == uses, weights
        assert cur.get("base_path") == code["path"], weights


def test_server_says_nothing_changed_when_the_config_file_cannot_be_written(multi, root, monkeypatch):
    """설정 파일을 못 쓰면 서버는 500 이지만 '아무것도 바꾸지 않았다' 고 알린다 — 전에는 글 없는 500 인데 DB 에는 클래스가 붙었다
    (2026-12-04 다시 리뷰). 화면의 클래스·시작 모델도 그대로고, 풀린 뒤 다시 하면 된다."""
    import os

    from autolabel import projects

    body = {"name": "cones", "title": "라바콘", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    assert multi.post("/api/projects", json=body).status_code == 200
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    real = os.replace

    def held(src, dst):
        if Path(dst).name == projects.PROJECT_CONFIG:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(dst))
        return real(src, dst)

    good = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "car"}]}
    monkeypatch.setattr(os, "replace", held)
    r = multi.put("/p/cones/api/model", json=good)
    monkeypatch.setattr(os, "replace", real)
    assert r.status_code == 500, r.text
    assert "설정 파일" in r.json()["detail"] and "바꾸지 않았습니다" in r.json()["detail"]
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone"]
    assert multi.get("/p/cones/api/model").json()["base"] == "weights/yolo26m-objv1-150.pt"
    r = multi.put("/p/cones/api/model", json=good)
    assert r.status_code == 200 and r.json()["added"] == ["car"]
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone", "car"]


def test_server_asks_before_the_start_model_change_hands_boxes_to_a_new_class(multi, root, monkeypatch):
    """뒤에 붙을 번호를 이미 쓰는 박스가 있으면 미리 보기가 그 수를 adopt 로 주고, 바꾸기(PUT /api/model)는 그 번호별 수를 adopt 로 실어야
    한다 — 없거나 다르면 클래스 더하기와 같은 409(adopt·글)로 아무것도 바꾸지 않는다(2026-12-05 0937f1a 독립 재검증 ce-1 — 전에는 200 으로
    그 박스를 새 클래스에 넘겼다). 참·거짓은 받지 않는다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    body = {"name": "cones", "title": "라바콘", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    assert multi.post("/api/projects", json=body).status_code == 200
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    store = Store(Config.load(root / "data" / "cones" / projects.PROJECT_CONFIG).db)    # 다른 연결 — 앱 밖의 손
    img = new_image(store, root, "lost.jpg")
    store.set_boxes(img, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human")])        # car 가 받을 번호 2 — 이름을 잃은 박스
    good = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "car"}]}
    plan = multi.post("/p/cones/api/model/plan", json=good).json()
    assert plan["adopt"] == {"total": 1, "images": 1, "ids": [img], "boxes": [{"index": 2, "name": "car", "n": 1}]}
    r = multi.put("/p/cones/api/model", json=good)
    assert r.status_code == 409 and r.json()["adopt"]["boxes"] == plan["adopt"]["boxes"], r.text
    assert "바꾸면 그 박스가 'car' 박스가 됩니다" in r.json()["detail"] and '{"2": 1}' in r.json()["detail"], r.text
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone"]
    assert multi.get("/p/cones/api/model").json()["base"] == "weights/yolo26m-objv1-150.pt"
    assert multi.put("/p/cones/api/model", json={**good, "adopt": True}).status_code == 422
    r = multi.put("/p/cones/api/model", json={**good, "adopt": {"2": 2}})                  # 다른 수 — 다시 묻는다
    assert r.status_code == 409, r.text
    assert r.json()["detail"].startswith("확인한 뒤 그새 박스가 바뀌어 바꾸지 않았습니다(확인한 수: 번호 2 2개) — "), r.text
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone"]
    r = multi.put("/p/cones/api/model", json={**good, "adopt": {"2": 1}})
    assert r.status_code == 200 and r.json()["added"] == ["car"], r.text
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone", "car"]
    assert [b.cls for b in store.get_boxes(img)] == [2]


def test_server_changes_the_start_model_when_the_confirmed_boxes_are_gone(multi, root, monkeypatch):
    """확인한 수(adopt)를 실은 바꾸기(PUT /api/model)인데 그사이 그 번호의 박스를 고쳐 넘길 박스가 없으면 200 으로 바꾼다 — 클래스 더하기와
    같은 규칙. 2026-12-05 0937f1a 독립 재검증 ce-1 을 고친 뒤의 리뷰: 이것을 지키는 테스트가 없어, 없어진 박스도 막는 돌연변이 아래에서
    빈 held 를 받은 adopt_reply 가 min() 에서 죽어 500 이었다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    body = {"name": "cones", "title": "라바콘", "weights": "weights/yolo26m-objv1-150.pt",
            "classes": [{"name": "person", "model": 0}, {"name": "cone", "model": 2}]}
    assert multi.post("/api/projects", json=body).status_code == 200
    coco = root / "weights" / "yolo26n.pt"
    coco.write_bytes(b"coco")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26m-objv1-150.pt": O365, coco.name: COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    store = Store(Config.load(root / "data" / "cones" / projects.PROJECT_CONFIG).db)    # 다른 연결 — 앱 밖의 손
    img = new_image(store, root, "lost.jpg")
    store.set_boxes(img, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human")])        # car 가 받을 번호 2
    good = {"weights": "weights/yolo26n.pt", "picks": [{"model": 2, "name": "car"}]}
    plan = multi.post("/p/cones/api/model/plan", json=good).json()
    assert plan["adopt"]["boxes"] == [{"index": 2, "name": "car", "n": 1}]
    store.set_boxes(img, [Box(0, 0.5, 0.5, 0.2, 0.2, None, "human")])        # 확인 창을 보는 사이 person 으로 고쳤다
    r = multi.put("/p/cones/api/model", json={**good, "adopt": {"2": 1}})
    assert r.status_code == 200 and r.json()["added"] == ["car"], r.text
    assert multi.get("/p/cones/api/state").json()["classes"] == ["person", "cone", "car"]
    assert [b.cls for b in store.get_boxes(img)] == [0]


def test_new_projects_get_their_own_wsl_dataset_without_a_wsl_section(root, template, monkeypatch):
    """본뜬 설정에 wsl 이 없어도 새 프로젝트는 제 WSL 데이터셋·실행 이름을 적는다 (2026-11-29, GPT-6.2 Astra 리뷰 — 전에는 아무것도
    안 적어 alpha·beta 둘 다 기본값 ~/datasets/visible·visible 로 같은 자리를 동기화(--delete)로 덮었다). 본뜬 wsl 의 다른 값
    (enabled·cache)은 그대로. 동기화·학습 명령 인자도 갈린다(WSL 은 돌리지 않는다). 기본값을 쓰는 프로젝트가 있으면 그 이름은
    다른 프로젝트가 못 쓴다."""
    from autolabel import projects, wsl_train

    bare = {k: v for k, v in template.cfg.raw.items() if k != "wsl"}
    path = root / "bare.yaml"
    path.write_text(yaml.safe_dump(bare), encoding="utf-8")
    tcfg = Config.load(path)
    made = {n: projects.project_config(tcfg, name=n, title=n, base="weights/x.pt", classes=["car"], aliases={}, record={})
            for n in ("alpha", "beta")}
    assert made["alpha"]["wsl"] == {"dataset": "~/datasets/alpha", "name": "alpha"}
    assert made["beta"]["wsl"] == {"dataset": "~/datasets/beta", "name": "beta"}
    kept = dict(template.cfg.raw, wsl={"enabled": False, "cache": "disk", "dataset": "~/datasets/visible", "name": "visible"})
    gamma = projects.project_config(Config(kept, path), name="gamma", title="g", base="weights/x.pt", classes=["car"],
                                    aliases={}, record={})
    assert gamma["wsl"] == {"enabled": False, "cache": "disk", "dataset": "~/datasets/gamma", "name": "gamma"}

    monkeypatch.setattr(wsl_train, "_wsl_home", lambda distro: "/home/u")
    monkeypatch.setattr(wsl_train, "to_linux", lambda p: "/mnt/x/" + Path(p).name)
    (root / "weights" / "x.pt").write_bytes(b"x")          # 출발 가중치가 없으면 명령을 만들기 전에 멈춘다(2026-12-17)
    cmds = {}
    for n, raw in made.items():
        cfg = Config(raw, root / "data" / n / "project.yaml")
        s = wsl_train.WslSettings.from_cfg(cfg)
        assert (s.dataset, s.name) == (f"/home/u/datasets/{n}", n)
        cmds[n] = wsl_train.train_cmd(cfg, s)
        assert cmds[n][cmds[n].index("--name") + 1] == n
        assert cmds[n][cmds[n].index("--data") + 1] == f"/home/u/datasets/{n}/data.yaml"
    assert cmds["alpha"] != cmds["beta"]
    # wsl 을 안 적은 설정은 기본값(visible)을 쓰는 셈이라 그 이름을 다른 프로젝트가 가져가면 같은 자리를 덮는다
    assert "visible" in (projects.name_taken("visible", [Project("old", "옛", path, tcfg)]) or "")


def test_change_model_syncs_db_classes_even_when_nothing_is_added(root, template, monkeypatch, tmp_path):
    """설정 [walker, car, bus](bus 는 손으로 더함) · DB [walker, car] 에서 모델을 바꾸면 (2026-11-29, GPT-6.2 Astra 리뷰) — 새로
    붙이는 것이 없어도 DB·classes.txt 가 마지막 목록이 된다(전에는 응답만 [walker, car, bus] 이고 DB 는 그대로라 bus 예측이 저장되지
    않았다). 앞의 박스 번호는 그대로이고, 그 뒤 자동 라벨링의 bus 가 2번으로 저장된다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    first = new_image(store, root, "first.jpg")
    _, saved = label_with(project.cfg, store, FakeModel(COCO, [[*far(0), 0.9, 0], [*far(1), 0.8, 2]]), first)
    assert saved == [(0, 0.9), (1, 0.8)]
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    raw["classes"] = ["walker", "car", "bus"]                           # 손으로 더하고 서버를 다시 켰다
    project.cfg.path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = Config.load(project.cfg.path)
    assert store.get_classes() == ["walker", "car"]

    out = projects.change_model(cfg, store, weights="weights/yolo26n.pt",
                                picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "car"}, {"model": 5, "name": "bus"}])
    assert out["added"] == [] and out["classes"] == ["walker", "car", "bus"]
    assert store.get_classes() == ["walker", "car", "bus"]
    assert cfg.classes_txt.read_text(encoding="utf-8") == "walker\ncar\nbus\n"
    assert [(b.cls, round(b.conf, 2)) for b in store.get_boxes(first)] == [(0, 0.9), (1, 0.8)]
    second = new_image(store, root, "second.jpg")
    _, saved = label_with(cfg, store, FakeModel(COCO, [[*far(0), 0.9, 5], [*far(1), 0.8, 2]]), second)
    assert saved == [(1, 0.8), (2, 0.9)]                                 # bus 가 저장된다


def test_change_model_refuses_when_classes_changed_after_planning(root, template, monkeypatch, tmp_path):
    """시작 모델 바꾸기가 계획한 뒤 DB 의 클래스가 바뀌었으면(다른 탭·프로세스가 'bus' 를 더함) 쓰지 않는다 (2026-11-29, Gemini 리뷰
    #11) — 전에는 계획한 목록으로 set_classes 해 그 자리의 bus 를 새 이름으로 덮었다(박스 번호의 뜻이 바뀜). 서버는 그 사이를
    클래스 잠금으로 막고, 이것은 다른 프로세스까지 막는 마지막 확인이다. 가중치를 복사하기 전에 본다(2026-12-04 세 번째 리뷰 검증 —
    복사한 뒤 멈추면 그 파일이 남는다)."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    real = projects.plan_change

    def plan_then_someone_adds(*a, **kw):
        out = real(*a, **kw)
        store.add_class("bus")                                              # 계획한 바로 뒤
        return out

    monkeypatch.setattr(projects, "plan_change", plan_then_someone_adds)
    before = (project.cfg.path.read_bytes(), start_copies(project.cfg))
    with pytest.raises(projects.ConfigChanged, match="그사이 바뀌었습니다"):
        projects.change_model(project.cfg, store, weights=str(o365),
                              picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert store.get_classes() == ["walker", "car", "bus"]
    assert (project.cfg.path.read_bytes(), start_copies(project.cfg)) == before


def test_switching_back_to_a_start_weight_this_project_copied_needs_no_copy(root, template, monkeypatch, tmp_path):
    """전에 이 프로젝트가 models/<이름>/ 에 복사해 둔 start_*.pt 로 돌아가면 다시 복사할 자리로 보지 않는다 (2026-11-29, Gemini 리뷰 —
    폴더 둘을 _same_file(파일만 봄)로 견줘 늘 거짓이었다)."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    out = projects.change_model(project.cfg, store, weights=str(o365), picks=[{"model": 0, "name": "walker"}])
    copied = root / out["base"]
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({copied.name: O365, "yolo26n.pt": COCO}))
    monkeypatch.setattr(projects, "_info_cache", {})
    projects.change_model(project.cfg, store, weights="weights/yolo26n.pt", picks=[{"model": 0, "name": "walker"}])
    plan = projects.plan_change(project.cfg, store, weights=out["base"])      # 다른 모델로 갔다가 복사해 둔 것으로 돌아간다
    assert plan["copy_to"] is None and plan["base"] == out["base"]


@pytest.mark.parametrize("names, picks, why", [
    ({0: "Car", 1: "car"}, [{"name": "auto", "model": 0}, {"name": "wagen", "model": 1}], "대소문자·빈칸만 다른"),
    ({0: " ", 1: "car"}, [{"name": "thing", "model": 0}], "이름이 비어"),
])
def test_plan_refuses_aliases_that_would_break_the_class_map(names, picks, why):
    """새 프로젝트 만들기의 클래스 계획도 class_map 키가 겹치거나 빈 경우를 막는다 (2026-11-29, Gemini 리뷰) — 전에는 만든 직후
    설정이 check_class_map 에 걸려 프로젝트가 열리지 않았다."""
    with pytest.raises(ValueError, match=why):
        plan_classes(names, picks)


def test_model_change_refuses_a_blank_model_class_name():
    """시작 모델 바꾸기도 이름이 빈 모델 클래스를 별칭으로 받지 않는다 (2026-12-01, Gemini 리뷰 묶음 10) — 전에는 problems 없이
    `{"   ": "truck"}` 을 돌려주어 change_model 이 project.yaml 을 쓴 뒤 설정을 읽을 때마다 check_class_map 이 ValueError 를 냈다."""
    plan = plan_model_change({0: "   ", 1: "car"}, ["car"], {}, [{"model": 0, "name": "truck"}])
    assert any("이름이 비어" in p for p in plan["problems"])
    assert "   " not in plan["aliases"] and "truck" not in plan["added"]
    ok = plan_model_change({0: "Truck", 1: "car"}, ["car"], {}, [{"model": 0, "name": "lorry"}])
    assert ok["problems"] == [] and check_class_map(ok["aliases"]) == {"Truck": "lorry"}


def test_merged_model_classes_are_deduplicated_and_unused_classes_are_filtered_first(cfg, store, tmp_path):
    """모델의 Car·Truck 을 한 프로젝트 클래스 vehicle 로 합치면 (2026-11-29, Gemini 리뷰) — 모델의 NMS 는 모델 클래스마다라 같은 차에
    Car·Truck 박스가 둘 남았다. 합친 클래스끼리 한 번 더 지운다. 또 프로젝트로 옮겨지지 않는 모델 클래스(dog)는 모델에 넘겨
    NMS·max_det 전에 거르게 한다(버릴 클래스가 max_det 를 먼저 채웠다)."""
    names = {0: "Car", 1: "Truck", 2: "person", 3: "dog"}
    cfg.raw["classes"] = ["vehicle", "person"]
    cfg.raw["class_map"] = {"Car": "vehicle", "Truck": "vehicle"}
    store.set_classes(["vehicle", "person"], drop_extra=True)
    asked = []

    class Recording(FakeModel):
        def predict(self, source=None, **kw):
            asked.append(kw.get("classes"))
            return super().predict(source, **kw)

    i = new_image(store, tmp_path, "v.jpg")
    same_car = [[100, 100, 300, 260, 0.9, 0], [104, 102, 298, 262, 0.7, 1]]
    report, saved = label_with(cfg, store, Recording(names, [*same_car, [*far(4), 0.8, 2]]), i)
    assert saved == [(0, 0.9), (1, 0.8)] and report.merged == 1
    assert asked == [None, [0, 1, 2]]                 # 예열(거르지 않는 빈 그림) + 그 장


# ───────────────────── 시작 모델 바꾸기 — 독립 검증(B1) 뒤 (2026-12-04) ─────────────────────

PICKS = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]


def start_dest(cfg: Config, o365: Path) -> Path:
    """change_model 이 o365 를 복사해 둘 자리(models/<이름>/start_<sha 앞 12자>.pt)."""
    from autolabel import projects

    return cfg.weights.parent / f"start_{projects._sha256(o365)[:12]}.pt"


def test_change_model_writes_the_db_even_when_the_list_looked_the_same(root, template, monkeypatch, tmp_path):
    """DB 에만 있던 맨 끝 클래스(검수 화면에서 더함)를 해시·복사하는 사이 다른 프로세스가 지웠다 — 전에는 앞에서 읽은 목록이 계획과
    같아 DB 쓰기를 건너뛰어, 설정에는 그 클래스가 있고 DB 에는 없었다(그 뒤 시작 모델 바꾸기가 앞부분이 달라 막히고 그 번호의 예측은
    버려졌다 — 2026-12-04 B1 검증 V1). 이제 DB 쓰기는 늘 불러(같은 목록이면 트랜잭션 안에서 보고 쓰지 않는다 — 8c34aa0 검증 A2)
    둘이 같다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    store.add_class("zed")                                                   # DB 에만 — 설정은 [walker, car]
    real, real_plan = projects._sha256, projects.plan_change
    gone, planned = [], []

    def plan_then_mark(*a, **k):
        out = real_plan(*a, **k)
        planned.append(True)
        return out

    def hash_while_another_removes(path):
        # 계획한 뒤의 해시(바꾸기가 새로 재는 것)에서만 — 미리 보기도 지문을 앞뒤로 재어(4차 리뷰 info_and_sha) 계획 중에도 해시한다
        if planned and not gone:
            Store(cfg.db).remove_last_class(2, "zed")                         # 다른 프로세스
            gone.append(True)
        return real(path)

    monkeypatch.setattr(projects, "plan_change", plan_then_mark)
    monkeypatch.setattr(projects, "_sha256", hash_while_another_removes)
    projects.change_model(cfg, store, weights=str(o365), picks=[{"model": 0, "name": "walker"}])
    assert gone
    assert store.get_classes() == Config.load(cfg.path).get("classes") == ["walker", "car", "zed"]


def test_change_model_does_not_put_back_a_config_another_program_rewrote(root, template, monkeypatch, tmp_path, capsys):
    """설정 파일을 쓴 뒤 DB 쓰기가 막혔는데(다른 프로그램이 클래스를 더했다) 그 프로그램이 그새 설정 파일도 다시 썼다 — 전에는 옛
    바이트로 되돌려 그 프로그램이 쓴 내용을 지웠다(B1 검증 V1). 이제 되돌리지 않고 그렇다고 말한다(409). 이번에 복사한 가중치는 지금
    설정이 가리키지 않으니 지운다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = start_copies(cfg)
    theirs = cfg.path.read_bytes() + "# 다른 프로그램이 다시 씀\n".encode("utf-8")
    real = projects._write_text
    seen = []

    def write_then_another_program_writes(path, text):
        real(path, text)
        if Path(path) == cfg.path and not seen:
            seen.append(True)
            Store(cfg.db).add_class("bike")                                   # 같은 번호에 다른 이름 → ClassesChanged
            cfg.path.write_bytes(theirs)

    monkeypatch.setattr(projects, "_write_text", write_then_another_program_writes)
    with pytest.raises(projects.ConfigChanged, match="되돌리지 않았습니다"):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert cfg.path.read_bytes() == theirs                                    # 지우지 않았다
    assert store.get_classes() == ["walker", "car", "bike"] and start_copies(cfg) == before
    assert "[경고]" in capsys.readouterr().out


def test_change_model_double_fault_after_another_program_added_a_class_says_to_fix_by_hand(root, template, monkeypatch,
                                                                                         tmp_path):
    """DB 쓰기가 '그사이 바뀌었습니다'(다른 프로그램이 클래스를 더함)로 막히고 설정 되돌리기도 실패 — 앞부분 이름이 달라 서버를 다시
    켜도 맞춰지지 않는데, 전에는 '서버를 다시 켜면 붙입니다' 를 권했다(B1 검증 V4). 이제 손으로 고치라고 하고 폴더 스캔을 경고한다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    real_text, real_bytes = projects._write_text, projects._write_bytes
    writes = []

    def write_text(path, text):
        real_text(path, text)
        if Path(path) == cfg.path and len(writes) == 1:
            Store(cfg.db).add_class("bike")

    def write_bytes(path, data):
        if Path(path) == cfg.path:
            writes.append(path)
            if len(writes) == 2:                                              # 둘째는 되돌리기
                raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real_bytes(path, data)

    monkeypatch.setattr(projects, "_write_text", write_text)
    monkeypatch.setattr(projects, "_write_bytes", write_bytes)
    with pytest.raises(projects.ConfigWriteFailed) as err:
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    msg = str(err.value)
    assert "클래스 목록이 그사이 바뀌었고" in msg and "서버를 다시 켜도 맞춰지지 않으니" in msg and "손으로 고치세요" in msg, msg
    assert "폴더 스캔" in msg and "DB 에 붙입니다" not in msg, msg
    monkeypatch.setattr(projects, "_write_bytes", real_bytes)
    assert store.get_classes() == ["walker", "car", "bike"]


def test_change_model_keeps_a_start_copy_it_did_not_create(root, template, monkeypatch, tmp_path):
    """복사할 자리에 이름과 내용이 어긋난 파일이 이미 있었다(손으로 바꿈·깨짐) — 덮어쓴 뒤 설정 쓰기가 실패하면 전에는 그 파일을
    지웠다(설정이 그 자리를 가리켰다면 없는 파일이 된다 — B1 검증 V2). 이제 이번에 새로 만든 파일만 지운다."""
    import os

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    dest = start_dest(cfg, o365)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"stale")
    real = os.replace

    def held(src, dst):
        if Path(dst) == cfg.path:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(dst))
        return real(src, dst)

    monkeypatch.setattr(os, "replace", held)
    with pytest.raises(projects.ConfigWriteFailed, match="바꾸지 않았습니다"):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert dest.read_bytes() == b"o365-weights"                              # 남았다(이제 이름에 맞는 내용)


def test_change_model_keeps_a_start_copy_the_config_now_names(root, template, monkeypatch, tmp_path):
    """설정 쓰기가 실패했는데 그새 같은 프로젝트를 띄운 다른 서버가 같은 가중치로 바꿔 디스크의 설정이 그 파일을 가리킨다 — 전에는
    이번에 복사한 파일이라고 지워 그 설정이 없는 파일을 가리켰다(B1 검증 V2). 이제 디스크의 설정이 그 이름을 담으면 남긴다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    dest = start_dest(cfg, o365)
    other = cfg.path.read_text(encoding="utf-8") + f"# 다른 서버: models/people/{dest.name}\n"
    real = projects._write_text

    def another_server_wrote_first(path, text):
        if Path(path) == cfg.path:
            real(path, other)
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real(path, text)

    monkeypatch.setattr(projects, "_write_text", another_server_wrote_first)
    with pytest.raises(projects.ConfigWriteFailed):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert dest.is_file()


def test_a_read_only_start_weight_is_copied_writable(root, template, monkeypatch, tmp_path):
    """읽기 전용 가중치(받은 파일·읽기 전용 드라이브)를 복사하면 사본도 읽기 전용이었다(copy2 가 속성을 옮긴다) — Windows 에서는 그
    사본을 지우지도 바꿔 끼우지도 못해 실패한 바꾸기·만들기가 치우지 못했다(B1 검증 V2). 이제 내용만 복사해(`shutil.copyfile` —
    8c34aa0 검증 A5) 사본(임시 파일 포함)은 쓸 수 있다. 새 프로젝트 만들기의 start.pt 도 같다."""
    import os
    import stat

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    src = tmp_path / "elsewhere" / "best.pt"
    src.parent.mkdir()
    src.write_bytes(b"trained-vehicles")
    os.chmod(o365, stat.S_IREAD)
    os.chmod(src, stat.S_IREAD)
    try:
        out = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
        assert out["copied"] and os.stat(root / out["base"]).st_mode & stat.S_IWRITE

        vehicles = {0: "car", 1: "bus"}
        monkeypatch.setattr(classmap, "read_model_info", fake_reader({"best.pt": vehicles}))
        create_project(name="veh2", title="", weights=str(src), picks=[{"name": n, "model": i} for i, n in vehicles.items()],
                       template=template.cfg, projects=[template])
        assert os.stat(root / "models" / "veh2" / "start.pt").st_mode & stat.S_IWRITE
    finally:
        os.chmod(o365, stat.S_IREAD | stat.S_IWRITE)
        os.chmod(src, stat.S_IREAD | stat.S_IWRITE)


def test_a_failed_copy_of_a_read_only_start_weight_leaves_no_temp_file(root, template, monkeypatch, tmp_path):
    """읽기 전용 가중치를 복사하다 바꿔 끼우기에서 실패하면 임시 파일도 읽기 전용이라 Windows 에서 못 지워 수백 MB 가 남았다(B1 검증
    V2). 이제 임시 파일은 내용만 복사해(속성을 옮기지 않는다 — 8c34aa0 검증 A5) 쓸 수 있고, 지우기도 읽기 전용이면 쓰기를 더해 한 번
    더 한다."""
    import os
    import stat

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = start_copies(cfg)
    real = os.replace

    def full(a, b):
        if Path(b).name.startswith("start_"):
            raise OSError(28, "No space left on device")
        return real(a, b)

    os.chmod(o365, stat.S_IREAD)
    try:
        monkeypatch.setattr(os, "replace", full)
        with pytest.raises(projects.ConfigWriteFailed, match="복사하지 못했습니다"):
            projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
        monkeypatch.setattr(os, "replace", real)
        assert start_copies(cfg) == before
    finally:
        os.chmod(o365, stat.S_IREAD | stat.S_IWRITE)

    ro = tmp_path / "ro.bin"                                                  # 지우기 — 읽기 전용 파일
    ro.write_bytes(b"x")
    os.chmod(ro, stat.S_IREAD)
    assert projects._unlink_quiet(ro) is True and not ro.exists()
    assert projects._unlink_quiet(ro) is True                                 # 없으면 그대로


def test_change_model_says_what_happened_when_the_start_weight_cannot_be_read(root, template, monkeypatch, tmp_path):
    """미리 보기는 캐시한 정보로 그려 바꾸기에서 처음 가중치를 읽을 수 있다 — 못 읽으면(잠긴 파일·네트워크 드라이브) 전에는
    PermissionError 그대로라 글 없는 500 이었다(B1 검증 V2). 이제 ConfigWriteFailed 로 말하고 아무것도 바꾸지 않는다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))
    real = projects._sha256

    def locked(path):
        if Path(path) == o365:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real(path)

    monkeypatch.setattr(projects, "_sha256", locked)
    with pytest.raises(projects.ConfigWriteFailed, match="읽지 못했습니다") as err:
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert "바꾸지 않았습니다" in str(err.value)
    assert (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg)) == before


def test_change_model_survives_a_hand_edited_created_with_a_line_break(root, template, monkeypatch, tmp_path):
    """손으로 고친 project.created 에 줄바꿈이 들었다 — 머리 주석에 그대로 넣어 그 뒤가 YAML 로 읽혀, 가중치를 복사한 뒤 글 없는 500
    이었다(B1 검증 V3). 이제 머리 주석에는 한 줄로 넣고 값은 그대로 둔다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    raw.setdefault("project", {})["created"] = "x\n- [a: {b"
    project.cfg.path.write_bytes(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False).encode("utf-8"))
    cfg = Config.load(project.cfg.path)                                      # 서버가 켤 때 읽은 것
    out = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    lines = cfg.path.read_text(encoding="utf-8").split("\n")
    assert lines[0].startswith("# 검수 UI") and lines[1].startswith("#")
    again = Config.load(cfg.path)
    assert again.get("project.created") == "x\n- [a: {b" and again.get("model.base") == out["base"]
    assert again.raw == cfg.raw


def test_change_model_finishes_when_classes_txt_setting_is_not_a_path(root, template, monkeypatch, tmp_path):
    """설정의 data.classes_txt 가 경로가 아니다(손으로 5 를 적음) — classes.txt 맞추기의 실패를 알리는 글이 그 자리 이름을 다시 읽다
    또 실패해, 설정·DB 를 다 쓴 뒤 글 없는 500 이었다(B1 검증 V3). 이제 이름 없이도 경고로 끝난다."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    raw["data"]["classes_txt"] = 5
    project.cfg.path.write_bytes(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False).encode("utf-8"))
    cfg = Config.load(project.cfg.path)
    out = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert out["added"] == ["cone"] and "classes.txt" in out["warning"]
    assert store.get_classes() == ["walker", "car", "cone"] and Config.load(cfg.path).get("classes") == store.get_classes()


def test_class_names_that_yaml_reads_as_line_breaks_are_refused(root, template, monkeypatch, tmp_path):
    """U+0085·U+2028·U+2029 — PyYAML 은 U+0085 를 따옴표 안에 날로 써서 다시 읽으면 빈칸이 되고, classes.txt 를 되살리는 splitlines
    는 셋 다에서 줄을 나눈다(B1 검증 V3 — DB 와 설정의 이름이 갈려 그 뒤로 시작 모델 바꾸기가 막혔다). 새 이름은 막고, DB 에 이미 그런
    이름이 든 때는 설정을 쓰기 전에 다시 읽어 보고 아무것도 바꾸지 않는다."""
    from autolabel import projects

    for name in ("a\x85b", "a\u2028b", "a\u2029b"):
        assert "제어 문자" in classmap.name_problem(name) and "'a?b'" in classmap.name_problem(name)
    assert classmap.name_problem("a b") is None

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    store.add_class("a\x85b")                                                # 앱 밖(도구·SQL)에서 든 이름
    before = (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))
    with pytest.raises(ValueError, match="그대로 적을 수 없는 이름"):           # 쓰기 전에 다시 읽어 본다(_read_back)
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg)) == before

    raw = {"classes": ["walker", "a\x85b"], "model": {"base": "x.pt"}}
    with pytest.raises(ValueError, match="그대로 적을 수 없는 이름"):
        projects._read_back(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), raw)
    assert projects._read_back(yaml.safe_dump({"classes": ["a b"]}, allow_unicode=True), {"classes": ["a b"]})


def test_start_weights_are_copied_by_content_only(root, template, monkeypatch, tmp_path, capsys):
    """시작 가중치는 내용만 복사한다(`shutil.copyfile`) — copy2·copy 는 원본의 읽기 전용·macOS 잠금 플래그(Finder '잠금' = uchg — 쓰기를
    더해도 안 풀린다)까지 옮겨, 실패한 바꾸기·만들기가 사본을 치우지 못했다(2026-12-04 8c34aa0 검증 A5). 반쯤 쓴 임시 파일마저 못 지우면 그
    자리를 글에 넣는다(전에는 말없이 남았다) — OSError 가 아닌 실패는 경고 줄로."""
    import os
    import shutil

    from autolabel import projects

    def refuse(*a, **kw):
        raise AssertionError("속성까지 옮기는 복사를 썼습니다")

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    monkeypatch.setattr(shutil, "copy2", refuse)
    monkeypatch.setattr(shutil, "copy", refuse)
    out = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert out["copied"] and (root / out["base"]).read_bytes() == b"o365-weights"
    src = tmp_path / "elsewhere" / "best.pt"
    src.parent.mkdir()
    src.write_bytes(b"trained-vehicles")
    vehicles = {0: "car", 1: "bus"}
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"best.pt": vehicles, "objv2.pt": O365}))
    create_project(name="veh2", title="", weights=str(src), picks=[{"name": n, "model": i} for i, n in vehicles.items()],
                   template=template.cfg, projects=[template])
    assert (root / "models" / "veh2" / "start.pt").read_bytes() == b"trained-vehicles"

    # 바꿔 끼우기가 실패했고 임시 파일도 못 지웠다(다른 프로그램이 쥐었다) — 그 자리를 말한다
    o2 = tmp_path / "downloads" / "objv2.pt"
    o2.write_bytes(b"o365-v2")
    tmp = start_dest(cfg, o2).with_name(start_dest(cfg, o2).name + ".tmp")
    real_replace = os.replace
    fail = {"with": OSError(28, "No space left on device")}

    def replace(a, b):
        if Path(b).name.startswith("start_"):
            raise fail["with"]
        return real_replace(a, b)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(projects, "_unlink_quiet", lambda path: False)
    before = (cfg.path.read_bytes(), store.get_classes())
    with pytest.raises(projects.ConfigWriteFailed, match="복사하지 못했습니다") as err:
        projects.change_model(cfg, store, weights=str(o2), picks=PICKS)
    assert f"반쯤 쓴 임시 파일({tmp.relative_to(root).as_posix()})을 지우지 못했습니다" in str(err.value), str(err.value)
    assert "손으로 지우세요" in str(err.value) and (cfg.path.read_bytes(), store.get_classes()) == before
    fail["with"] = RuntimeError("뜻밖의 오류")                                # OSError 가 아니면 그대로 내고 경고 줄로 알린다
    capsys.readouterr()
    with pytest.raises(RuntimeError, match="뜻밖의 오류"):
        projects.change_model(cfg, store, weights=str(o2), picks=PICKS)
    assert f"[경고] 반쯤 쓴 임시 파일({tmp.relative_to(root).as_posix()})을 지우지 못했습니다" in capsys.readouterr().out


def test_a_model_class_name_yaml_reads_differently_is_refused_before_anything_is_written(root, template, monkeypatch,
                                                                                      tmp_path):
    """모델 클래스 이름(class_map 의 키)은 프로젝트 클래스 이름 검사(name_problem)를 거치지 않는다 — 이름에 U+0085 가 든 모델 클래스를
    다른 이름으로 가져오면 설정에는 다시 읽을 때 빈칸이 되는 키가 적혀, 그 모델 클래스의 예측이 말없이 버려졌다(새 프로젝트 만들기는
    다시 읽어 보지도 않았고, 시작 모델 바꾸기는 막아도 어느 이름인지 말하지 않았다 — 2026-12-04 8c34aa0 검증 A1). 이제 둘 다 아무것도
    만들거나 쓰기 전에 다시 읽어 보고 그 모델 클래스를 이름으로 말한다."""
    from autolabel import projects

    odd = {0: "car", 1: "traffic\x85cone"}
    w = root / "weights" / "odd.pt"
    w.write_bytes(b"odd")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({w.name: odd}))
    monkeypatch.setattr(projects, "_info_cache", {})
    files = lambda: sorted(q.relative_to(root).as_posix() for q in root.rglob("*"))   # noqa: E731
    before = files()
    with pytest.raises(ValueError) as err:
        create_project(name="odd", title="", weights="weights/odd.pt",
                       picks=[{"name": "car", "model": 0}, {"name": "cone", "model": 1}],
                       template=template.cfg, projects=[template])
    assert "모델 클래스 'traffic\\x85cone' → 'cone'(class_map)" in str(err.value), str(err.value)
    assert files() == before                                                 # 폴더·설정·목록 파일 모두 그대로

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    w2 = tmp_path / "downloads" / "odd2.pt"
    w2.write_bytes(b"odd2")
    monkeypatch.setattr(classmap, "read_model_info", fake_reader({"yolo26n.pt": COCO, w2.name: {0: "person", 1: "traffic\x85cone"}}))
    before = (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))
    with pytest.raises(ValueError) as err:
        projects.change_model(cfg, store, weights=str(w2), picks=[{"model": 0, "name": "walker"}, {"model": 1, "name": "cone"}])
    assert "모델 클래스 'traffic\\x85cone' → 'cone'(class_map)" in str(err.value), str(err.value)
    assert (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg)) == before      # 가중치도 복사하지 않았다


def test_read_back_names_every_part_that_reads_differently():
    """다시 읽어 다른 것은 클래스·모델 클래스(class_map 의 키)·시작 모델 경로를 모두 이름으로 말한다 — 전에는 클래스만 말해, 모델
    클래스나 경로 때문이면 무엇이 걸렸는지 알 수 없었다(2026-12-04 8c34aa0 검증 A1·A4). 같게 읽히면 다시 읽은 값을 돌려준다."""
    from autolabel import projects

    def refused(raw: dict) -> str:
        with pytest.raises(ValueError) as err:
            projects._read_back(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), raw)
        return str(err.value)

    msg = refused({"classes": ["car"], "class_map": {"traffic\x85cone": "car"}, "model": {"base": "x.pt"}})
    assert "모델 클래스 'traffic\\x85cone' → 'car'(class_map)" in msg and "클래스 'car'" not in msg and "시작 모델" not in msg
    msg = refused({"classes": ["car"], "model": {"base": "models/a\x85b/start.pt"}})
    assert "(시작 모델 경로 'models/a\\x85b/start.pt')" in msg
    msg = refused({"classes": ["a\x85b", "car"], "class_map": {"x\x85y": "car"}, "model": {"base": "x.pt"}})
    assert "(클래스 'a\\x85b' · 모델 클래스 'x\\x85y' → 'car'(class_map)" in msg
    raw = {"classes": ["car"], "class_map": {"Car ": "car"}, "model": {"base": "x.pt"}}
    assert projects._read_back(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), raw) == raw


def test_change_model_puts_the_config_back_when_it_cannot_tell_who_wrote_it(root, template, monkeypatch, tmp_path):
    """DB 쓰기가 실패한 뒤 '그새 다른 프로그램이 설정을 다시 썼나' 를 보려고 설정을 읽다 실패해도(잠깐 잠김) 되돌린다 — 이번에 쓴
    글로 남기면 설정과 DB 가 갈린다(2026-12-04 8c34aa0 검증 A4 — 이 분기에 테스트가 없었다). 이번에 복사한 가중치도 지운다."""
    import sqlite3

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg))
    kind = type(cfg.path)
    real_read = kind.read_bytes
    state = {"db": False}

    def locked_db(self, *a, **kw):
        state["db"] = True
        raise sqlite3.OperationalError("database is locked")

    def read_bytes(self):
        if state["db"] and self == cfg.path:
            raise PermissionError(13, "잠깐 잠김")
        return real_read(self)

    monkeypatch.setattr(Store, "set_classes", locked_db)
    monkeypatch.setattr(kind, "read_bytes", read_bytes)
    with pytest.raises(projects.ConfigWriteFailed, match="설정 파일도 되돌려"):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    monkeypatch.setattr(kind, "read_bytes", real_read)
    assert state["db"] and (cfg.path.read_bytes(), store.get_classes(), start_copies(cfg)) == before


def test_change_model_keeps_its_fresh_copy_when_it_cannot_read_the_config_to_check(root, template, monkeypatch, tmp_path):
    """설정 파일을 못 써 이번에 복사한 가중치를 지우려는데, 디스크의 설정이 그 파일 이름을 담았는지 읽어 보다 실패하면 남긴다 — 같은
    프로젝트를 띄운 다른 서버가 그새 그 가중치로 바꿨을 수 있다(`drop_copy` — 2026-12-04 8c34aa0 검증 A4: 이 분기에 테스트가 없었다)."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    kind = type(cfg.path)
    real_write, real_read = projects._write_text, kind.read_text
    state = {"refused": False}

    def write_text(path, text):
        if Path(path) == cfg.path:
            state["refused"] = True
            raise PermissionError(13, "다른 프로그램이 쥠")
        return real_write(path, text)

    def read_text(self, *a, **kw):
        if state["refused"] and self == cfg.path:
            raise PermissionError(13, "잠깐 잠김")
        return real_read(self, *a, **kw)

    monkeypatch.setattr(projects, "_write_text", write_text)
    monkeypatch.setattr(kind, "read_text", read_text)
    with pytest.raises(projects.ConfigWriteFailed, match="설정 파일"):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    monkeypatch.setattr(kind, "read_text", real_read)
    assert start_copies(cfg) == [start_dest(cfg, o365).name]                 # 남겼다
    assert start_dest(cfg, o365).read_bytes() == b"o365-weights"


def test_change_model_without_new_classes_works_on_a_db_with_a_gap_in_the_numbers(root, template, monkeypatch, tmp_path):
    """번호에 빈 자리가 있는 DB(walker 0·car 2 — 앱 밖 SQL·예전의 더하기·지우기 경합)에서 클래스를 더하지 않는 바꾸기 — DB 쓰기를 늘
    하게 된 뒤로 같은 행을 다시 넣다 UNIQUE 로 늘 실패했다(설정은 되돌렸지만 바꿀 길이 없었다 — 2026-12-04 8c34aa0 검증 A2). 같은 목록이면
    쓰지 않는다 — 빈 자리도 그대로."""
    import sqlite3

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("UPDATE classes SET idx = 2 WHERE idx = 1")
    finally:
        con.close()
    out = projects.change_model(cfg, store, weights=str(o365), picks=[{"model": 0, "name": "walker"}])
    assert out["added"] == [] and out["copied"] and Config.load(cfg.path).get("model.base") == out["base"]
    with store.connect() as c:
        assert [(int(r[0]), r[1]) for r in c.execute("SELECT idx, name FROM classes ORDER BY idx")] == [(0, "walker"), (2, "car")]


def test_change_model_copies_again_when_its_copy_cannot_be_read(root, template, monkeypatch, tmp_path):
    """이 프로젝트가 복사해 둔 시작 가중치를 못 읽으면(잠김·네트워크 드라이브) 같은 것인지 모르니 다시 복사한다 — 못 읽는다고 멈추거나
    그대로 쓰지 않는다(`_hash_is` — 2026-12-04 8c34aa0 검증 S1: 이 분기에 테스트가 없었다)."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    out = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    dest = root / out["base"]
    dest.write_bytes(b"stale")
    real = projects._sha256

    def sha(path):
        if Path(path) == dest:
            raise PermissionError(13, "다른 프로그램이 쓰는 중", str(path))
        return real(path)

    monkeypatch.setattr(projects, "_sha256", sha)
    again = projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert again["copied"] is True and again["base"] == out["base"] and dest.read_bytes() == b"o365-weights"
    assert start_copies(cfg) == [dest.name]                                  # 임시 파일도 남지 않았다


def test_names_that_differ_only_by_surrounding_spaces_are_a_front_difference(cfg, store):
    """설정과 DB 의 이름이 앞뒤 빈칸만 다르다(IME 로 친 전각 빈칸 U+3000 등) — 붙이기(append_config_classes)는 글자 그대로 견줘 붙이지
    않는데, 경고는 빈칸을 빼고 견줘 아무 말이 없었고 시작 모델 바꾸기는 늘 '그사이 바뀌었습니다' 였다(2026-12-04 8c34aa0 검증 B1). 이제
    같은 규칙(글자 그대로)으로 알리고, 빈칸이 보이게 repr 로 적는다."""
    from autolabel import ingest, projects
    from helpers import CLASSES

    odd = CLASSES[1] + "\u3000"
    cfg.raw["classes"] = [CLASSES[0], odd, *CLASSES[2:], "helmet"]
    lines = ingest.heal_config_classes(cfg, store)
    assert store.get_classes() == CLASSES                                     # 붙이지 않았다 — 앞이 다르다
    (line,) = lines
    assert line.startswith("[경고] ") and f"설정 {odd!r} ↔ DB {CLASSES[1]!r}(앞뒤 빈칸만 다름)" in line, line
    assert "\\u3000" in line                                                  # 보이게
    with pytest.raises(ValueError, match="앞뒤 빈칸만 다름"):
        projects.current_classes(cfg, store)


def test_heal_says_it_appended_even_when_classes_txt_cannot_be_written(cfg, store, monkeypatch):
    """설정에만 있던 클래스를 붙인 뒤 classes.txt 를 못 쓰면(설정의 data.classes_txt 가 경로가 아니다 — 손으로 고친 숫자) 붙였다는 줄에
    그 경고를 더한다 — 전에는 그 예외가 붙이기와 한 try 에 묶여, 붙여 놓고 '붙이지 못했습니다 — 그 클래스의 예측은 저장되지 않습니다'
    만 찍었다(2026-12-04 8c34aa0 검증 B2). classes.txt 쓰기는 경로로 못 읽는 값에도 예외 대신 경고 글이다(서버의 더하기·지우기가 500).
    붙인 뒤 DB 를 다시 읽다 실패해도(디스크 오류 — classes.txt 쓰기가 예외를 내지 않게 된 뒤로 남은 길) 붙였다는 줄은 남는다."""
    from autolabel import ingest
    from autolabel.config import write_classes_txt
    from helpers import CLASSES

    txt = cfg.raw["data"]["classes_txt"]
    cfg.raw["classes"] = [*CLASSES, "helmet"]
    cfg.raw["data"]["classes_txt"] = 5
    lines = ingest.heal_config_classes(cfg, store)
    assert store.get_classes() == [*CLASSES, "helmet"]
    assert lines[0] == "설정에만 있던 클래스 1개를 DB 뒤에 붙였습니다: helmet" and len(lines) == 2, lines
    assert lines[1].startswith("[경고] 클래스 목록은 바꿨지만 classes.txt 를 쓰지 못했습니다") and "data.classes_txt" in lines[1]
    for bad in (5, True, ["a"], "/"):
        why = (cfg.raw["data"].__setitem__("classes_txt", bad), write_classes_txt(cfg, ["a"]))[1]
        assert why and "data.classes_txt 를 경로로 읽지 못했습니다" in why, bad

    cfg.raw["data"]["classes_txt"] = txt
    cfg.raw["classes"] = [*CLASSES, "helmet", "vest"]
    real, reads = store.get_classes, []

    def fails_after_the_append():                                            # 붙이기 앞의 읽기는 되고 그 뒤는 실패
        reads.append(1)
        if len(reads) > 1:
            raise OSError("디스크 오류")
        return real()

    monkeypatch.setattr(store, "get_classes", fails_after_the_append)
    lines = ingest.heal_config_classes(cfg, store)
    assert len(reads) == 2 and real() == [*CLASSES, "helmet", "vest"]
    assert lines == ["설정에만 있던 클래스 1개를 DB 뒤에 붙였습니다: vest",
                     "[경고] classes.txt 를 맞추지 못했습니다(디스크 오류) — 다음에 클래스를 더하거나 지울 때 다시 씁니다"], lines


def test_heal_names_duplicate_config_classes_instead_of_retrying_every_start(cfg, store, monkeypatch):
    """설정의 classes 에 같은 이름이 두 번 있으면 DB 에 붙일 수 없다(클래스 이름은 하나씩 — UNIQUE) — 전에는 켤 때마다 붙이다 실패해
    '다음에 서버를 켤 때 다시 해 봅니다' 였다(2026-12-04 8c34aa0 검증 B2). 이제 그 이름을 말하고 붙여 보지 않는다. DB 의 목록을 못 읽은
    때도 '붙이지 못했습니다' 가 아니라 견주지 못했다고 말한다. 대소문자·앞뒤 빈칸만 다른 이름도 같은 이름이다 — 이름 목록이 아닌
    classes 의 글(`classes_problem`)로 몇 번째와 몇 번째인지 말한다(2026-12-05 5935117 독립 검증 seed-4: 따로 된 검사가 글자 그대로만
    견줘 'helmet'·'Helmet ' 은 둘 다 DB 에 붙였다 — 이름을 그렇게 견주어 잇는 시드·자동 라벨링의 helmet 박스가 두 번호로 갈렸다)."""
    from autolabel import ingest
    from helpers import CLASSES

    calls = []
    real = Store.set_classes
    monkeypatch.setattr(Store, "set_classes", lambda self, *a, **kw: calls.append(a) or real(self, *a, **kw))
    for second in ("Helmet ", "helmet"):
        cfg.raw["classes"] = [*CLASSES, "helmet", second]
        (line,) = ingest.heal_config_classes(cfg, store)
        assert calls == [] and store.get_classes() == CLASSES
        assert line == f"[경고] {ingest.classes_problem(cfg)} — 고칠 때까지 설정과 DB 의 클래스를 맞추지 않습니다", line
        assert f"같은 이름이 두 번 이상 있습니다(11번째 'helmet' = 12번째 {second!r})" in line and "다시 해 봅니다" not in line

    cfg.raw["classes"] = list(CLASSES)
    monkeypatch.setattr(ingest, "append_config_classes", lambda c, s: [])

    def unreadable(self):
        raise OSError("디스크 오류")

    monkeypatch.setattr(Store, "get_classes", unreadable)
    assert ingest.heal_config_classes(cfg, store) == ["[경고] DB 의 클래스 목록을 읽지 못해 설정과 견주지 못했습니다(디스크 오류)"]


def test_the_server_warns_when_config_and_db_classes_differ_in_front(cfg, store, capsys):
    """설정의 classes 와 DB 의 목록이 앞에서부터 다르면 서버를 켤 때 알린다 — 전에는 말없이 넘어가, 화면이 권하는 폴더 스캔이 DB 의
    이름을 설정의 이름으로 덮어 그 번호의 박스가 다른 클래스가 됐다(B1 검증 V4). 아무것도 바꾸지 않고, 시작 모델 바꾸기의 거절 글도
    폴더 스캔만 권하지 않는다."""
    from fastapi.testclient import TestClient

    from autolabel import projects, server
    from helpers import CLASSES

    store.set_classes([CLASSES[0], "zzz", *CLASSES[2:]])
    TestClient(server.create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    out = capsys.readouterr().out
    assert f"[경고] 설정의 classes 와 DB 의 클래스 목록이 앞에서부터 다릅니다(설정 '{CLASSES[1]}' ↔ DB 'zzz')" in out, out
    assert store.get_classes() == [CLASSES[0], "zzz", *CLASSES[2:]]
    with pytest.raises(ValueError) as err:
        projects.current_classes(cfg, store)
    assert "DB 가 맞으면 설정 파일의 classes 를 DB 와 같게" in str(err.value) and "설정이 맞을 때만" in str(err.value)


def test_cli_label_appends_config_only_classes_first(cfg, store, monkeypatch, capsys):
    """`labeler.py label` 도 설정에만 있는 뒤쪽 클래스를 DB 에 먼저 붙인다 — 자동 라벨링은 DB 의 목록으로 예측을 잇는데, 전에는 서버를
    켤 때만 붙여 그 전에 CLI 로 돌리면 그 클래스의 예측을 말없이 버렸다(B1 검증 V4)."""
    from types import SimpleNamespace

    from autolabel import cli
    from helpers import CLASSES

    cfg.raw["classes"] = [*CLASSES, "helmet"]
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    seen = {}

    class FakeLabeler:
        def __init__(self, c, s):
            seen["classes"] = s.get_classes()

        def run(self, **kw):
            return SimpleNamespace(summary=lambda: "가짜")

    monkeypatch.setattr(cli, "AutoLabeler", FakeLabeler)
    assert cli.main(["--config", str(cfg.path), "label"]) == 0
    assert seen["classes"] == [*CLASSES, "helmet"]
    assert "설정에만 있던 클래스 1개를 DB 뒤에 붙였습니다: helmet" in capsys.readouterr().out


def test_the_daily_backup_is_taken_before_the_server_writes_classes(cfg, store):
    """서버를 켤 때의 하루 사본은 켤 때 DB 에 쓰는 것(설정에만 있는 클래스 붙이기)보다 먼저다 — 전에는 붙인 뒤에 떠서 붙이기 전 DB 의
    사본이 없었다(B1 검증 sweep)."""
    import sqlite3

    from fastapi.testclient import TestClient

    from autolabel import server
    from helpers import CLASSES

    cfg.raw["classes"] = [*CLASSES, "helmet"]
    cfg.raw["backup"] = {"keep": 3}
    TestClient(server.create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    assert store.get_classes() == [*CLASSES, "helmet"]
    copies = [p for p in (cfg.db.parent / "backups").glob("*.db") if "_before_" not in p.name]
    assert len(copies) == 1, copies
    con = sqlite3.connect(copies[0].as_uri() + "?mode=ro", uri=True)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM classes ORDER BY idx")]
    finally:
        con.close()
    assert names == CLASSES                                                   # 붙이기 전


# ----------------------------------------------------------------- 독립 검증의 옛 결함 (2026-12-04 — V2[5]·V6[2])


def test_sweep_removes_only_old_interrupted_copies(tmp_path, monkeypatch):
    """끊긴 시작 모델 복사가 남긴 `start_<sha 앞 12자>.pt.tmp` 가운데 한 시간 넘게 안 바뀐 일반 파일만 지운다 — 다른 서버가 지금 복사하는
    것(새 시각)·이름이 그 꼴이 아닌 것·폴더는 그대로. 못 지우면 '[경고]' 줄로 알린다(2026-12-04 독립 검증 V2[5])."""
    import os
    import time

    from autolabel import projects

    folder = tmp_path / "models" / "p"
    folder.mkdir(parents=True)
    old = time.time() - 2 * projects.STALE_COPY_AGE
    # 대소문자만 다른 이름은 넣지 않는다 — Windows·macOS 디스크는 같은 파일로 본다(tests/CLAUDE.md '세 OS')
    keep = ["start_ba9876543210.pt.tmp",                                     # 새것 — 다른 서버가 복사하는 중
            "start_0123456789ab.pt", "start_xyz.pt.tmp", "start_0123456789abc.pt.tmp", "start_0123456789ag.pt.tmp",
            "old_start_0123456789ab.pt.tmp", "start_0123456789ab.pt.tmp.bak",  # 이름 전체가 그 꼴이어야 한다(앞뒤에 붙은 것)
            "other.tmp"]
    for name in ["start_0123456789ab.pt.tmp", *keep]:
        (folder / name).write_bytes(b"half")
        if name != keep[0]:
            os.utime(folder / name, (old, old))
    (folder / "start_aaaaaaaaaaaa.pt.tmp").mkdir()                          # 폴더 — 이름은 맞지만 파일이 아니다
    os.utime(folder / "start_aaaaaaaaaaaa.pt.tmp", (old, old))
    lines = projects.sweep_stale_copies(folder)
    assert sorted(p.name for p in folder.iterdir()) == sorted([*keep, "start_aaaaaaaaaaaa.pt.tmp"])
    assert len(lines) == 1 and "start_0123456789ab.pt.tmp" in lines[0] and not lines[0].startswith("[경고]"), lines
    assert projects.sweep_stale_copies(folder) == []
    assert projects.sweep_stale_copies(tmp_path / "nowhere") == []
    later = time.time() + 2 * projects.STALE_COPY_AGE                       # 한 시간이 더 지나면 그것도 끊긴 것이다
    real = projects._unlink_quiet
    monkeypatch.setattr(projects, "_unlink_quiet", lambda p: False)
    (line,) = projects.sweep_stale_copies(folder, now=later)
    assert line.startswith("[경고]") and keep[0] in line and (folder / keep[0]).exists(), line
    monkeypatch.setattr(projects, "_unlink_quiet", real)                    # undo() 는 쓰지 않는다(tests/CLAUDE.md)
    (line,) = projects.sweep_stale_copies(folder, now=later)
    assert keep[0] in line and not (folder / keep[0]).exists()


def test_change_model_and_server_start_sweep_old_copies(root, template, monkeypatch, tmp_path, capsys):
    """시작 모델 바꾸기(`_change_lock` 안)와 서버를 켤 때 끊긴 복사의 임시 파일을 치운다 — 전에는 같은 가중치를 다시 고를 때만 덮였고
    가중치 목록(*.pt)에도 안 보여 수백 MB 가 쌓였다(2026-12-04 독립 검증 V2[5]). 지금 복사하는 것(새 시각)은 남긴다."""
    import os
    import time

    from autolabel import projects
    from autolabel.server import create_app

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    folder = cfg.weights.parent
    folder.mkdir(parents=True, exist_ok=True)
    old = time.time() - 2 * projects.STALE_COPY_AGE
    stale, busy = folder / "start_0123456789ab.pt.tmp", folder / "start_ba9876543210.pt.tmp"

    def strand():
        stale.write_bytes(b"half")
        os.utime(stale, (old, old))

    strand()
    busy.write_bytes(b"busy")
    capsys.readouterr()
    projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert not stale.exists() and busy.exists()
    assert "끊긴 시작 모델 복사가 남긴 임시 파일을 지웠습니다" in capsys.readouterr().out
    strand()
    create_app(cfg, label="시험", bind_host="127.0.0.1")
    assert not stale.exists() and busy.exists()
    assert "[시험] 끊긴 시작 모델 복사가 남긴 임시 파일을 지웠습니다" in capsys.readouterr().out


def test_server_starts_when_the_weights_setting_is_not_a_path(cfg, store, capsys):
    """켤 때의 끊긴 복사 치우기만 감싸지 않아, model.weights 가 경로 글자가 아니면(손으로 고친 숫자) 서버가 TypeError 로 못 켜졌다 —
    여러 프로젝트를 띄우면 그 하나 때문에 모두(2026-12-05 264755c 독립 검증 A2). 이제 켜고, 무엇을 고칠지 말한다 — 전에는 '치우기를
    건너뜁니다' 만 찍어, 그 프로젝트의 상태·시작 모델 창이 오류를 내는 까닭을 알 수 없었다(2026-12-05 77be829 독립 검증 D2)."""
    from autolabel.server import create_app

    cfg.raw.setdefault("model", {})["weights"] = 5
    assert create_app(cfg, label="시험", bind_host="127.0.0.1") is not None
    out = capsys.readouterr().out
    assert "[시험] [경고] 설정 파일(config.yaml)의 model.weights 가 경로가 아닙니다(int: 5)" in out, out
    assert "model.weights 를 가중치 경로로 고친 뒤 서버를 다시 켜세요" in out and "치우기를 건너뜁니다(TypeError" not in out, out


def test_one_project_with_a_bad_weights_setting_keeps_the_weight_list(root, template, monkeypatch, capsys):
    """설정의 model.weights 가 경로가 아닌 프로젝트가 하나 있어도 루트의 가중치 목록('새 프로젝트…' 창)을 받는다 — 전에는 프로젝트마다
    운영 가중치를 읽다 TypeError 로 목록 전체가 500 이라, 멀쩡한 프로젝트에서 연 창도 가중치를 못 받았다(2026-12-05 77be829 독립 검증
    D2). 그 프로젝트의 시작 가중치는 목록에 그대로 나오고, 멀쩡한 프로젝트의 상태도 받는다."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_multi_app

    project, _summary = make_o365_project(root, template, monkeypatch)
    project.cfg.raw["model"]["weights"] = 5
    Store(template.cfg.db).set_classes(["car", "person"])
    client = TestClient(create_multi_app([template, project], bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    assert "[라바콘] [경고] 설정 파일(project.yaml)의 model.weights 가 경로가 아닙니다(int: 5)" in capsys.readouterr().out
    r = client.get("/api/projects/weights")
    assert r.status_code == 200, r.text
    assert [(w["path"], w["uses"]) for w in r.json()["weights"]] == [("weights/yolo26m-objv1-150.pt", ["라바콘 시작"])]
    assert client.get("/p/visible/api/state").status_code == 200


def test_change_model_that_adds_classes_on_a_db_with_a_gap_says_why_first(root, template, monkeypatch, tmp_path):
    """번호에 빈 자리가 있는 DB 에서 클래스를 붙이는 바꾸기는 미리 보기에서부터 그 까닭을 말하고(화면의 바꾸기 단추가 꺼진다) 바꾸기는
    무엇이든 쓰기 전에 멈춘다 — 전에는 미리 보기가 통과하고 가중치를 복사·설정 파일을 쓴 뒤 DB 쓰기만 '그사이 다른 프로그램이 클래스를
    더했다'(409)로 막혔다(2026-12-04 독립 검증 V6[2]). 붙이지 않는 바꾸기는 그대로 된다(위 — 8c34aa0 검증 A2)."""
    import sqlite3

    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = cfg.path.read_bytes()
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("UPDATE classes SET idx = 2 WHERE idx = 1")
    finally:
        con.close()
    plan = projects.plan_change(cfg, store, weights=str(o365), picks=PICKS)
    assert plan["added"] == ["cone"]
    assert [p for p in plan["problems"] if "빈 번호 1" in p and "'car': idx 2, 목록의 자리 1" in p], plan["problems"]
    with pytest.raises(ValueError, match="빈 번호 1"):
        projects.change_model(cfg, store, weights=str(o365), picks=PICKS)
    assert cfg.path.read_bytes() == before and start_copies(cfg) == []     # 아무것도 쓰지 않았다
    with store.connect() as c:
        assert [(int(r[0]), r[1]) for r in c.execute("SELECT idx, name FROM classes ORDER BY idx")] == [(0, "walker"), (2, "car")]
    assert projects.plan_change(cfg, store, weights=str(o365), picks=[{"model": 0, "name": "walker"}])["problems"] == []


def test_heal_names_a_gap_in_the_class_numbers(cfg, store):
    """서버를 켤 때(와 `labeler.py label` 앞)의 맞추기가 번호에 빈 자리가 있는 DB 에서는 붙이지 않고 그 까닭을 말한다 — 전에는 붙이기가
    '그새 다른 이름' 으로 멈추고 아무 말이 없어, 설정에만 있는 클래스의 예측이 말없이 버려졌다(2026-12-04 독립 검증 V6[2])."""
    import sqlite3

    from autolabel import ingest
    from helpers import CLASSES

    last = len(CLASSES)
    store.set_classes([*CLASSES, "oops", "vest"])
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("DELETE FROM classes WHERE idx = ?", (last,))
    finally:
        con.close()
    cfg.raw["classes"] = [*CLASSES, "vest", "helmet"]                        # 설정에만 있는 helmet
    line, front = ingest.heal_config_classes(cfg, store)
    assert line.startswith("[경고] DB 의 클래스 번호(classes 표의 idx)") and f"빈 번호 {last}" in line, line
    # 번호로 견준다 — 11 번은 DB 에서 vest, 설정에서 helmet(빈 자리 10 은 견주지 않는다, 264755c 독립 검증 S3)
    assert front.startswith("[경고] 설정의 classes 와 DB 의") and "설정 'helmet' ↔ DB 'vest'" in front, front
    assert store.get_classes() == [*CLASSES, "vest"]


def test_heal_still_names_a_front_difference_over_a_gap(cfg, store):
    """번호에 빈 자리가 있으면 맞추기가 빈 자리 줄만 찍고 돌아가, 설정과 DB 가 같은 번호에 다른 이름을 적었다는 경고(폴더 스캔이 그
    번호의 박스를 설정의 이름으로 바꾼다)가 빠졌다 — 빈 자리를 고친 뒤의 스캔이 car 박스를 말없이 sedan 으로 바꿨다(2026-12-05 264755c
    독립 검증 S3). 이제 둘 다 찍는다. 빈 번호는 설정의 classes 안에 있어도 견주지 않는다 — 그 번호의 줄이 없는 것이지 다른 이름이
    아니다('DB None' 으로 적지 않는다)."""
    import sqlite3

    from autolabel import ingest
    from helpers import CLASSES

    gap = len(CLASSES) - 1                                                  # 설정의 classes 안의 번호(cone)
    store.set_classes([*CLASSES, "oops", "vest"])
    con = sqlite3.connect(cfg.db)
    try:
        with con:
            con.execute("DELETE FROM classes WHERE idx = ?", (gap,))
    finally:
        con.close()
    cfg.raw["classes"] = ["sedan" if c == "car" else c for c in CLASSES]
    lines = ingest.heal_config_classes(cfg, store)
    assert len(lines) == 2 and f"빈 번호 {gap}" in lines[0], lines
    assert "설정 'sedan' ↔ DB 'car'" in lines[1] and "폴더 스캔" in lines[1], lines
    assert "None" not in lines[1] and "'cone'" not in lines[1], lines
    assert store.get_classes() == [*CLASSES[:-1], "oops", "vest"]


# ----------------------------------------------------------------- 77be829 독립 검증 (2026-12-05)


@pytest.mark.parametrize("bad", [5, True, 3.5])
def test_server_starts_when_the_config_classes_is_not_a_list(cfg, store, capsys, bad):
    """설정의 classes 가 목록이 아니면(손으로 고친 숫자·참·실수) 서버를 켤 때의 클래스 맞추기가 첫 줄의 TypeError 로 서버를 못 켰다 —
    여러 프로젝트를 띄우면 그 하나 때문에 모두(2026-12-05 77be829 독립 검증 server-3). 이제 켜고 그것을 말하며, 아무것도 바꾸지 않는다.
    클래스는 전부 잠기고(지울 수 없다) 시작 모델 창은 그 까닭을 띄운다(500 이 아니다)."""
    from fastapi.testclient import TestClient

    from autolabel.ingest import classes_problem
    from autolabel.server import create_app
    from helpers import CLASSES

    cfg.raw["classes"] = bad
    client = TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    out = capsys.readouterr().out
    assert (f"[시험] [경고] 설정 파일(config.yaml)의 classes 가 목록이 아닙니다({type(bad).__name__}: {bad!r})" in out
            and "고칠 때까지 설정과 DB 의 클래스를 맞추지 않습니다" in out), out
    assert store.get_classes() == CLASSES
    r = client.get("/api/model")
    assert r.status_code == 200 and "classes 가 목록이 아닙니다" in (r.json()["class_map_error"] or ""), r.text
    assert client.get("/api/state").status_code == 200
    gone = client.post("/api/classes/remove", json={"index": len(CLASSES) - 1, "name": CLASSES[-1], "dry_run": True})
    # 지우기 잠금의 까닭도 켤 때의 경고와 같은 글이다(2026-12-05 5935117 독립 검증 store-5 — 전에는 '목록이 아니라(int)' 로 따로 지었다)
    assert gone.status_code == 409 and classes_problem(cfg) in gone.json()["detail"], gone.text


def test_one_project_with_a_bad_classes_setting_does_not_stop_the_others(root, template, monkeypatch, capsys):
    """탭 서버는 프로젝트마다 앱을 만든다 — 설정의 classes 가 목록이 아닌 프로젝트 하나가 모든 프로젝트를 못 켜게 했다(2026-12-05 77be829
    독립 검증 server-3)."""
    from fastapi.testclient import TestClient

    from autolabel.server import create_multi_app

    project, _summary = make_o365_project(root, template, monkeypatch)
    project.cfg.raw["classes"] = 5
    Store(template.cfg.db).set_classes(["car", "person"])
    client = TestClient(create_multi_app([template, project], bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860")
    assert "[라바콘] [경고] 설정 파일(project.yaml)의 classes 가 목록이 아닙니다(int: 5)" in capsys.readouterr().out
    assert client.get("/p/visible/api/state").status_code == 200
    assert client.get("/p/cones/api/state").status_code == 200
    assert Store(project.cfg.db).get_classes() == ["person", "cone", "helmet"]


def test_a_text_classes_setting_is_not_read_letter_by_letter(cfg, store, capsys):
    """설정의 classes 가 글자(`classes: abc`)면 한 글자씩 클래스 이름으로 읽었다 — 폴더 스캔(`discover_classes`)이 DB 의 0·1·2 번 이름을
    'a'·'b'·'c' 로 덮어 그 번호의 박스가 다른 클래스가 됐고, 켤 때의 맞추기는 \"설정 'a' ↔ DB 'person'\" 같은 엉뚱한 경고를 냈다(2026-12-05
    77be829 독립 검증 server-3). 이제 어디서도 쓰지 않고 목록이 아니라고 말한다."""
    from autolabel import ingest, projects
    from helpers import CLASSES

    cfg.raw["classes"] = "abc"
    assert ingest.discover_classes(cfg, store) == CLASSES
    assert "[경고] 클래스 목록을 쓰지 않았습니다 — 설정 파일(config.yaml)의 classes 가 목록이 아닙니다(str: 'abc')" in capsys.readouterr().out
    assert ingest.append_config_classes(cfg, store) == []
    (line,) = ingest.heal_config_classes(cfg, store)
    assert line.startswith("[경고] 설정 파일(config.yaml)의 classes 가 목록이 아닙니다(str: 'abc')") and "'a'" not in line, line
    with pytest.raises(ValueError, match="classes 가 목록이 아닙니다"):
        projects.current_classes(cfg, store)
    assert store.get_classes() == CLASSES


def test_the_server_starts_even_if_the_class_heal_fails(cfg, store, capsys, monkeypatch):
    """켤 때의 클래스 맞추기는 예외를 내지 않게 짰지만, 낸다 해도 서버는 켠다 — 설정의 값 하나가 서버를(탭 서버면 모든 프로젝트를)
    못 켜게 하지 않게(2026-12-05 77be829 독립 검증 server-3 — 그 함수의 첫 줄이 TypeError 를 냈다)."""
    from autolabel import server

    def broken(cfg, store):
        raise RuntimeError("맞추기 실패")

    monkeypatch.setattr(server, "heal_config_classes", broken)
    assert server.create_app(cfg, label="시험", bind_host="127.0.0.1") is not None
    assert "[시험] [경고] 설정과 DB 의 클래스를 맞추지 못했습니다(RuntimeError: 맞추기 실패)" in capsys.readouterr().out


# ----------------------------------------------------------------- 3988424 독립 검증 (2026-12-05)


@pytest.mark.parametrize("bad", [5, True, 3.5])
def test_heal_says_only_that_the_classes_setting_is_not_a_list(cfg, store, bad):
    """켤 때의 맞추기는 설정의 classes 가 목록이 아니면 그 한 줄만 말한다 — 붙이기(`append_config_classes`)도 설정을 `config_classes` 로
    읽어야 한다. 그 줄을 옛 읽기(`cfg.get("classes") or []` 를 그대로 돌기)로 되돌려도 전체 테스트가 통과했다 — 붙이기의 TypeError 를 받은
    맞추기가 '붙이지 못했습니다 — 그 클래스의 예측은 저장되지 않습니다' 라는 틀린 줄을 더했다(2026-12-05 3988424 독립 검증 seed-5,
    돌연변이 M1)."""
    from autolabel import ingest
    from helpers import CLASSES

    cfg.raw["classes"] = bad
    lines = ingest.heal_config_classes(cfg, store)
    assert len(lines) == 1 and "classes 가 목록이 아닙니다" in lines[0], lines
    assert store.get_classes() == CLASSES


def test_the_model_dialog_names_a_class_item_that_is_not_a_name(cfg, store):
    """시작 모델 바꾸기는 설정의 classes 의 한 항목이 이름이 아니면(빈 '-' 줄) 그것을 말한다 — 전에는 그 항목을 'None' 이라는 이름으로
    읽어 \"설정 'None' ↔ DB 'cone'\" 처럼 있지도 않은 이름의 차이를 알렸다(2026-12-05 3988424 독립 검증 seed-2)."""
    from autolabel import projects
    from helpers import CLASSES

    cfg.raw["classes"] = [*CLASSES[:-1], None]
    with pytest.raises(ValueError, match=rf"classes 의 {len(CLASSES)}번째 항목이 클래스 이름\(글자\)이 아닙니다\(NoneType: None\)"):
        projects.current_classes(cfg, store)


# ----------------------------------------------------------------- 5935117 독립 검증 (2026-12-05)


@pytest.mark.parametrize("bad", [False, None, 5, {"name": "x"}, "  "])
def test_heal_appends_nothing_when_an_extra_config_item_is_not_a_name(cfg, store, bad):
    """설정의 classes 의 뒤쪽(DB 에 아직 없는 자리) 항목이 이름이 아니면(`- no` → 거짓, 빈 `-` 줄 → None, `- 5` → 수, `- name: x` →
    사전, 빈칸뿐인 글자) 켤 때의 맞추기는 그 한 줄만 말하고 아무것도 붙이지 않는다. 붙이기(`append_config_classes`)가 항목을 str() 로
    읽고 맨 위가 목록인지만 보게 되돌려도 전체 테스트가 통과했다(2026-12-05 5935117 독립 검증 seed-2 — 그러면 맞추기가 이름이 아니라고
    말한 바로 그 항목을 'False'·'None' 이라는 클래스로 DB 뒤에 붙이고 classes.txt 도 그렇게 썼다)."""
    from autolabel import ingest
    from helpers import CLASSES

    cfg.raw["classes"] = [*CLASSES, bad]
    lines = ingest.heal_config_classes(cfg, store)
    assert lines == [f"[경고] {ingest.classes_problem(cfg)} — 고칠 때까지 설정과 DB 의 클래스를 맞추지 않습니다"], lines
    assert f"classes 의 {len(CLASSES) + 1}번째 항목이" in lines[0]
    assert store.get_classes() == CLASSES and not cfg.classes_txt.exists()


def test_set_classes_refuses_a_name_clash_without_writing(tmp_path):
    """set_classes 는 쓸 목록에 같은 이름이 두 번 있거나(글자 그대로) 목록보다 뒤라 그대로 두는 줄과 같은 이름이 있으면 아무것도 쓰지
    않고 `ClassNameClash`(.problem 에 겹친 이름·자리·DB 의 번호) — 전에는 classes.name 의 UNIQUE 에 걸린 sqlite3.IntegrityError 가 그대로
    나가, 설정에서 가운데 클래스를 지운 목록이면 폴더 스캔이 미라벨 이미지까지 한 장도 못 넣고 멈췄다(2026-12-05 5935117 독립 검증
    seed-3). 뒤에 붙이기만 하는 쓰기(refuse_rename)도 같다. 통째로 다시 쓰는 drop_extra 에는 그대로 둘 뒤쪽 줄이 없다."""
    from autolabel.store import ClassNameClash

    store = Store(tmp_path / "x.db")
    store.set_classes(["a", "b", "c", "d"])
    for names, kw, says in [
        (["a", "b", "a"], {}, "쓰려는 클래스 목록에 'a' 이 두 번 있습니다(1번째·3번째 — DB 에서는 번호 0)"),
        (["a", "c", "d"], {}, "쓰려는 클래스 목록의 3번째 'd' 이 DB 에는 번호 3 로 있습니다"),      # 가운데 b 를 뺐다 — d 는 그대로 둘 줄
        (["a", "c", "d"], {"refuse_rename": True}, "쓰려는 클래스 목록의 3번째 'd' 이 DB 에는 번호 3 로 있습니다"),
        (["a", "a"], {"drop_extra": True}, "쓰려는 클래스 목록에 'a' 이 두 번 있습니다(1번째·2번째 — DB 에서는 번호 0)"),
    ]:
        with pytest.raises(ClassNameClash) as err:
            store.set_classes(names, **kw)
        assert err.value.problem.startswith(says) and str(err.value) == err.value.problem, (names, err.value.problem)
        assert store.get_classes() == ["a", "b", "c", "d"]                   # 아무것도 안 바꿨다
    store.set_classes(["a", "c", "d"], drop_extra=True)                     # 통째로 다시 쓰면 겹칠 뒤쪽 줄이 없다
    assert store.get_classes() == ["a", "c", "d"]


def test_set_classes_compares_names_as_the_model_and_the_seed_match_them(tmp_path):
    """set_classes 의 이름 겹침은 대소문자·앞뒤 빈칸을 무시하고 본다(`classmap.norm`) — 모델 예측과 시드 COCO 카테고리를 그렇게 견주어
    이으니, 그렇게만 다른 두 이름이 표에 함께 들면 그 이름의 박스가 뒤의 번호로 갔다. 전에는 글자 그대로 견줘(UNIQUE 도 글자 그대로라
    막지 않는다) 'van'(4)·'Van'(10) 같은 두 줄이 들어갔다(2026-12-05 0937f1a 독립 재검증 cc-2). 목록 안 번호의 이름을 대소문자만 바꾸는
    쓰기는 그 줄의 이름 바꾸기라 그대로 된다. 같은 이름 글은 줄을 지우라고 하지 않는다 — 가운데 이름을 지우면 그 뒤 번호가 옮겨 간다
    (cc-1 — 고칠 것은 설정의 같은 이름 글과 한 글 `SAME_NAME_FIX`. classes.txt 의 경고는 이 글 그대로다). 이 쓰기가 만들지 않는 겹침(예전
    판이 남긴 'a'·'A' 를 두 줄 다 그대로 두는 쓰기)은 막지 않는다 — 막으면 그런 DB 에서는 폴더 스캔·클래스를 붙이는 시작 모델 바꾸기의
    목록 쓰기가 늘 막힌다. 앞 번호를 새로 적어
    그대로 두는 뒤의 줄과 겹치게 하는 쓰기('x'→'a', 1번 'A' 는 그대로)는 이 쓰기가 만드는 겹침이라 막는다(같은 재검증 cc-2 의 리뷰 R3 —
    겹침의 뒤쪽 자리만 보는 돌연변이를 잡는 테스트가 없었다)."""
    import sqlite3

    from autolabel.store import ClassNameClash

    store = Store(tmp_path / "x.db")
    store.set_classes(["a", "b", "Van", "d"])
    for names, kw, says in [
        (["a", "b", "A"], {}, "쓰려는 클래스 목록에 'A' 이 두 번 있습니다(1번째·3번째 — DB 에서는 번호 0 — 'a'·'A' 은 대소문자·앞뒤 빈칸만 "
                              "달라 같은 이름으로 읽힙니다)"),
        (["a", "van"], {}, "쓰려는 클래스 목록의 2번째 'van' 이 DB 에는 번호 2 로 있습니다('Van' — 대소문자·앞뒤 빈칸만 달라도 같은 이름"),
        (["a", "VAN "], {"refuse_rename": True}, "쓰려는 클래스 목록의 2번째 'VAN ' 이 DB 에는 번호 2 로 있습니다('Van'"),
    ]:
        with pytest.raises(ClassNameClash) as err:
            store.set_classes(names, **kw)
        assert err.value.problem.startswith(says), (names, err.value.problem)
        assert store.get_classes() == ["a", "b", "Van", "d"]                 # 아무것도 안 바꿨다
    with pytest.raises(ClassNameClash) as err:                              # 목록을 줄이는 쓰기도 목록 안의 겹침은 막는다
        store.set_classes([" a", "a"], drop_extra=True)
    assert err.value.problem.startswith("쓰려는 클래스 목록에 'a' 이 두 번 있습니다(1번째·2번째"), err.value.problem
    assert "' a'·'a' 은 대소문자·앞뒤 빈칸만 달라 같은 이름으로 읽힙니다)" in err.value.problem, err.value.problem
    assert store.get_classes() == ["a", "b", "Van", "d"]
    early = Store(tmp_path / "y.db")
    early.set_classes(["x", "A", "b"])
    with pytest.raises(ClassNameClash) as err:                              # 0번을 'a' 로 새로 적으면 그대로 두는 1번 'A' 와 겹친다(R3)
        early.set_classes(["a", "A", "b"])
    assert err.value.problem.startswith("쓰려는 클래스 목록에 'A' 이 두 번 있습니다(1번째·2번째 — DB 에서는 번호 1 — 'a'·'A' 은 "
                                        "대소문자·앞뒤 빈칸만 달라 같은 이름으로 읽힙니다)"), err.value.problem
    assert early.get_classes() == ["x", "A", "b"]
    with pytest.raises(ClassNameClash) as err:
        store.set_classes(["a", "b", "Van", "d", "b"])
    from autolabel.store import SAME_NAME_FIX                               # 설정의 같은 이름 글과 한 고칠 것

    assert err.value.problem.endswith(") — 클래스 이름은 하나씩이어야 합니다. " + SAME_NAME_FIX), err.value.problem
    for words in ("원래 이름은 같은 자리의 DB 클래스", "지워도 되는 것은 맨 끝 이름뿐", "가운데 이름을 지우면 그 뒤 클래스의 번호가"):
        assert words in err.value.problem, (words, err.value.problem)
    assert "한 줄만 남기세요" not in err.value.problem, err.value.problem
    store.set_classes(["a", "b", "van", "d"])                               # 같은 번호의 대소문자만 — 그 줄의 이름 바꾸기
    assert store.get_classes() == ["a", "b", "van", "d"]
    con = sqlite3.connect(tmp_path / "x.db")
    try:
        with con:
            con.execute("INSERT INTO classes(idx, name) VALUES (4, 'A')")      # 예전 판이 남긴 겹침(앱 밖 — 대소문자만 다르다)
    finally:
        con.close()
    store.set_classes(["a", "b", "van", "d", "A", "vest"])                  # 그대로 두는 겹침은 막지 않는다 — 이 쓰기가 만든 것이 아니다
    store.set_classes(["a", "b"])                                           # 목록보다 뒤의 'A' 와 겹치는 'a' 도 그대로 두는 줄이다
    assert store.get_classes() == ["a", "b", "van", "d", "A", "vest"]
    with pytest.raises(ClassNameClash, match="'a'·'A ' 은 대소문자"):
        store.set_classes(["a", "b", "van", "d", "A ", "vest"])            # 그 줄을 바꾸는 쓰기는 막는다
    assert store.get_classes() == ["a", "b", "van", "d", "A", "vest"]
    # 목록을 통째로 다시 쓰는 쓰기(drop_extra — tools/build_subset_dataset.py 의 사본)도 같은 자리에 그대로 옮겨 적는 겹침은 막지 않고, 자리를
    # 옮겨 새로 만드는 겹침은 막는다(같은 재검증 cc-2 의 리뷰 R1 — 첫 고침은 drop_extra 에 견줄 DB 줄을 주지 않아 그런 DB 의 사본에서 멈췄다)
    store.set_classes(["a", "b", "van", "d", "A", "vest"], drop_extra=True)
    assert store.get_classes() == ["a", "b", "van", "d", "A", "vest"]
    with pytest.raises(ClassNameClash, match=r"'A' 이 두 번 있습니다\(1번째·4번째 — DB 에서는 번호 0 — 'a'·'A' 은 대소문자"):
        store.set_classes(["a", "b", "van", "A", "vest"], drop_extra=True)
    assert store.get_classes() == ["a", "b", "van", "d", "A", "vest"]
    # 목록보다 뒤의 줄은 drop_extra 가 지우니 그 이름을 앞 번호에 새로 적어도 겹침이 아니다(5번 'vest' 를 지우며 4번을 'Vest' 로) — 그 줄을
    # 견주면 '그대로 두는 클래스' 라며 막았다(R1 을 고친 필터를 지키는 줄 — 필터를 빼는 돌연변이를 잡는다)
    store.set_classes(["a", "b", "van", "d", "Vest"], drop_extra=True)
    assert store.get_classes() == ["a", "b", "van", "d", "Vest"]


def test_change_model_says_changed_when_another_process_adds_the_class_it_appends(root, template, monkeypatch, tmp_path):
    """시작 모델 바꾸기가 설정 파일을 쓰는 사이 다른 프로세스가 클래스 둘(bike, 그리고 붙이려던 cone)을 더하면 붙일 cone 이 그대로 둘 DB
    의 뒤쪽 줄과 같은 이름이라 set_classes 가 `ClassNameClash` 로 막는다(2026-12-05 5935117 독립 검증 seed-3 — 전에는 UNIQUE 의
    sqlite3.IntegrityError). 그것도 클래스 목록이 그사이 바뀐 것이다 — ConfigChanged(409)이고 설정 파일·classes.txt·복사한 가중치는 옛
    그대로다('클래스를 DB 에 붙이지 못했습니다 — 잠시 뒤 다시' 의 ConfigWriteFailed(500) 가 아니다 — 다시 해도 안 된다)."""
    from autolabel import projects

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    cfg = project.cfg
    store = Store(cfg.db)
    before = (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), start_copies(cfg))
    real = projects._write_text
    seen = []

    def write_while_another_process_adds(path, text):
        if Path(path) == cfg.path and not seen:
            other = Store(cfg.db)                                            # 다른 프로세스의 연결
            seen.extend([other.add_class("bike"), other.add_class("cone")])
        return real(path, text)

    monkeypatch.setattr(projects, "_write_text", write_while_another_process_adds)
    with pytest.raises(projects.ConfigChanged, match="그사이 바뀌었습니다"):
        projects.change_model(cfg, store, weights=str(o365),
                              picks=[{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}])
    assert seen == [2, 3] and store.get_classes() == ["walker", "car", "bike", "cone"]
    assert (cfg.path.read_bytes(), cfg.classes_txt.read_bytes(), start_copies(cfg)) == before


def test_heal_names_the_difference_when_another_process_adds_the_class_it_appends(cfg, store, monkeypatch):
    """켤 때의 맞추기가 DB 를 읽은 바로 뒤 다른 프로세스가 클래스 둘(vest, 그리고 붙이려던 helmet)을 더하면 붙일 helmet 이 그대로 둘 DB
    의 뒤쪽 줄과 같은 이름이라 set_classes 가 `ClassNameClash` 로 막는다(2026-12-05 5935117 독립 검증 seed-3 — 전에는 UNIQUE 의
    sqlite3.IntegrityError). 그것도 '그새 바뀌었다' 이다 — 붙이기는 아무것도 붙이지 않고, 맞추기는 앞부분이 갈린 것을 말한다('붙이지
    못했습니다 — 다음에 서버를 켤 때 다시 해 봅니다' 가 아니다 — 다시 해도 안 된다)."""
    from autolabel import ingest
    from helpers import CLASSES

    cfg.raw["classes"] = [*CLASSES, "helmet"]
    real, reads = store.get_classes, []

    def stale_once():                                                        # 붙이기가 읽은 목록 — 그 바로 뒤에 다른 프로세스가 더한다
        reads.append(1)
        got = real()
        if len(reads) == 1:
            other = Store(cfg.db)
            other.add_class("vest")
            other.add_class("helmet")
        return got

    monkeypatch.setattr(store, "get_classes", stale_once)
    (line,) = ingest.heal_config_classes(cfg, store)
    assert line.startswith("[경고] 설정의 classes 와 DB 의 클래스 목록이 앞에서부터 다릅니다(설정 'helmet' ↔ DB 'vest')"), line
    assert real() == [*CLASSES, "vest", "helmet"] and not cfg.classes_txt.exists()


SNIPPET_CLASSES = {
    # 설정 파일의 classes 부분, 안내대로 고칠 때 바꿀 자리('한 줄로 바꾼다' 일 때 — '목록 끝에 붙인다' 면 그 부분 바로 뒤에 붙인다)
    "flow_like_the_repo": ('classes: ["person", "car"]   # 번호 순\n', 'classes: ["person", "car"]'),    # 저장소의 config.yaml 꼴(CRLF)
    "flow_two_lines": ("classes: [person,\n  car]\n", "classes: [person,\n  car]"),
    "block_0": ("classes:\n- person\n- car\n", None),
    "block_2": ("classes:\n  - person\n  - car\n", None),
    "block_4_comments": ("classes:   # 클래스\n    # 사람부터\n    - person\n    -   car   # 차\n", None),
    "block_after_a_same_key": ("classes: [person, truck]\nclasses:\n- person\n- car\n", None),   # 같은 키가 둘이면 뒤의 것이 읽힌다
    "block_anchor": ("classes: &names\n- person\n- car\n", "classes: &names\n- person\n- car"),
    "block_anchor_used": ("classes: &names\n- person\n- car\nreport:\n  names: *names\n", "classes: &names\n- person\n- car"),
    "flow_anchor_used": ("classes: &names [person, car]\nreport:\n  names: *names\n", "classes: &names [person, car]"),
    "block_tag": ("classes: !!seq\n- person\n- car\n", "classes: !!seq\n- person\n- car"),
    "block_alias": ("classes: *names\n", "classes: *names"),                 # 앞의 names 키(&names)를 가져온다
    "block_item_anchored": ("classes:\n- &p person\n- car\n", None),        # 항목 앵커 — 끝에 붙이는 줄은 앵커를 건드리지 않는다
    "edited_after_read": ("classes:\n- person\n- truck\n", "classes:\n- person\n- truck"),       # 서버가 읽은 뒤 손으로 고쳤다
    "block_already_added": ("", ""),                                         # 아래에서 계획한 목록 전체를 '- 이름' 줄로 적는다
    "block_panel_added": ("classes:\n- person\n- car\n", None),              # 서버가 읽은 목록에는 화면에서 더한 'Van' 이 있다
    "flow_panel_added": ("classes: [person, car]\n", "classes: [person, car]"),
    "no_classes": ("", ""),
    "missing": (None, None),
    "broken": (None, None),
}
SNIPPET_APPENDS = {"block_0", "block_2", "block_4_comments", "block_after_a_same_key", "block_panel_added",
                   "block_item_anchored"}                                    # 끝에 붙인다
SNIPPET_PROPS = {"block_anchor": "&names", "block_anchor_used": "&names", "flow_anchor_used": "&names", "block_tag": "!!seq"}
SNIPPET_NOTES = {"edited_after_read", "block_already_added"}               # 손으로 고친 것이 이 줄로 바뀐다고 알린다


@pytest.mark.parametrize("style", list(SNIPPET_CLASSES))
def test_config_snippet_classes_follow_the_file_and_read_back_as_written(cfg, style):
    """시작 모델 바꾸기가 손으로 쓰는 설정 파일에 적으라고 내주는 글(`config_snippet`)의 classes 는 안내대로 적으면 적은 이름 그대로 읽혀야
    한다 — 전에는 `#   - no` 처럼 따옴표 없이 적어 YAML 이 거짓·참·수·None·날짜로 읽었고(2026-12-05 5935117 독립 검증 seed-5), 그 뒤로도
    늘 '- 이름' 줄을 보여 저장소의 config.yaml 처럼 classes 를 한 줄 [ ] 목록으로 적은 파일에 붙이면 YAML 오류로 설정 파일 전체를 못
    읽었다(2026-12-05 0937f1a 독립 재검증 cc-6 — [ ] 안으로 옮겨 적으면 'a,b' 가 두 클래스로 읽혔다). 이제 그 파일의 classes 가 '- 이름'
    줄이면 같은 칸의 줄을 끝에 붙이게 하고, 그 밖(한 줄 [ ] 목록·앵커/별칭·서버가 읽은 것과 다름·classes 없음·파일 없음·깨짐)이면 classes
    를 통째로 바꿀 한 줄을 보인다. 이름 하나가 한 줄이고 긴 이름도 접지 않는다. 다른 키는 그대로다.
    같은 재검증 cc-6 의 리뷰 R4·R5: 서버가 읽은 목록에 화면에서 더한 클래스('Van')가 있어 파일보다 길면 붙일 줄은 그것부터 — 번호도
    파일의 끝에서부터 — 이고, 파일이 이미 계획한 목록을 다 담았으면 통째로 바꿀 줄과 알림이다(이 경우들을 지키는 테스트가 없었다).
    목록에 단 앵커·태그는 통째로 바꿀 줄에도 남는다 — 빼고 적으면 별칭(*names)으로 그 목록을 쓰는 키가 있을 때 바꾼 뒤 설정 파일
    전체를 못 읽는다."""
    from autolabel import ingest, projects
    from autolabel.classmap import name_problem, norm

    names = ["no", "on", "yes", "off", "true", "False", "y", "1", "1.5", "null", "~", "2026-01-01", "2026-01-01 10:00:00", "12:30:45",
             "0x1F", "0o17", "017", "1:20", "1e3", "+1", "1_000", ".inf", "-.inf", ".nan", "=", "<<", "!x", "&x", "*x", "a: b", "a #b",
             "[a]", "{a}", "'x", '"x', "%x", "@x", "`x", "|", ">", "-", "?", "- a", "? a", ",x", " lead", "trail ", "사람", "a　",
             "a,b", "a, b", "x]", "a ]b", "it's", "x: y", "[x]",             # [ ] 안에서만 뜻이 있는 글자·재검증이 든 예
             "x " * 31 + "x", "' " * 32]                                    # 끝의 둘은 64자 — 따옴표를 두 겹으로 적으면 80자를 넘는다
    want = ["person", "car", *(["Van"] if style.endswith("_panel_added") else []), *names]
    assert [n for n in names if name_problem(n)] == []                       # 화면이 받는 이름들이다
    assert len({norm(n) for n in want}) == len(want)                         # 서로 다른 클래스다
    classes, cut = SNIPPET_CLASSES[style]
    if style == "block_already_added":                                      # 서버를 다시 켜지 않고 손으로 다 적었다
        classes = "classes:\n" + yaml.safe_dump(want, allow_unicode=True, default_flow_style=False, width=10**9)
        cut = classes.rstrip("\n")
    head = "# 설정 메모\ndata:\n  db: data/x.db\n" + ("names: &names\n- person\n- car\n" if style == "block_alias" else "")
    tail = "model:\n  base: weights/a.pt\n"
    if classes is not None:
        text = head + classes + tail
        cfg.path.write_bytes((text.replace("\n", "\r\n") if style == "flow_like_the_repo" else text).encode("utf-8"))
    elif style == "broken":
        cfg.path.write_text("data: [\n", encoding="utf-8")
    snippet = projects.config_snippet(cfg, "weights/x.pt", {"aliases": {}, "added": names, "classes": want})
    _, mark, part = snippet.partition("\n# classes ")
    header, *lines = part.rstrip("\n").split("\n")
    notes = [ln for ln in lines if ln.startswith("# (")]
    body = [ln for ln in lines if not ln.startswith("# (")]
    assert mark and body and all(ln.startswith("#   ") for ln in body), snippet
    body = [ln[len("#   "):] for ln in body]                                 # 안내대로 줄마다 맨 앞의 '#   ' 를 뗀다
    append = header.startswith("목록 끝에 붙인다")
    if classes is None:                                                     # 파일이 없다·못 읽는다 — 보인 것만
        done = "".join(ln + "\n" for ln in body)
    elif append:                                                            # 지금 목록의 끝(classes 부분 바로 뒤)에 붙인다
        done = head + classes + "".join(ln + "\n" for ln in body) + tail
    else:                                                                   # 지금의 classes 를 지운 자리에(없으면 더한다)
        done = head + (classes.replace(cut, body[0]) if cut else body[0] + "\n") + tail
    loaded = yaml.safe_load(done)
    assert loaded["classes"] == want and ingest.listed_names(loaded["classes"]) == want, done
    if classes is not None:
        assert loaded["data"] == {"db": "data/x.db"} and loaded["model"] == {"base": "weights/a.pt"}, done   # 다른 키는 그대로
    if style.endswith("_anchor_used"):
        assert loaded["report"] == {"names": want}, done                    # 별칭으로 쓰는 키도 같은 목록을 읽는다
    assert "사람" in snippet                                                 # 한글은 그대로 보인다(사 꼴로 적지 않는다)
    if style in SNIPPET_APPENDS:
        assert header == "목록 끝에 붙인다(번호 2부터 — 중간에 끼우지 말 것. 줄마다 맨 앞의 '#   ' 를 뗀다):", snippet
        assert len(body) == len(want) - 2                                   # 파일에 없는 이름 하나가 한 줄 — 같은 칸에서 시작한다
        assert style != "block_panel_added" or body[0] == "- Van", snippet  # 화면에서 더한 것부터(번호 2)
    else:
        assert header.startswith("를 이 한 줄로 바꾼다(") and header.endswith(f"번호 {len(want) - len(names)}부터가 새 클래스):"), snippet
        props = SNIPPET_PROPS.get(style)
        assert len(body) == 1 and body[0].startswith(f"classes: {props} [" if props else "classes: ["), snippet
    assert bool(notes) == (style in SNIPPET_NOTES), snippet


@pytest.mark.parametrize("style", ["flow", "block_edited"])
def test_config_snippet_does_not_drop_an_anchor_on_a_classes_item(cfg, style):
    """classes 의 한 항목에 앵커(`&p person`)가 있고 다른 키가 그 별칭(`*p`)을 쓰면, classes 를 통째로 바꿀 한 줄은 그 앵커를 버려 안내대로
    바꾼 뒤 'found undefined alias' 로 설정 파일 전체를 못 읽었다(2026-12-06 ef1a63c 재검증 sn-1 — [ ] 목록이거나 서버가 읽은 뒤 손으로
    고친 '- 이름' 줄 목록). 이제 바꿀 줄을 내주지 않고 앵커를 둔 채 끝에 더할 이름들을 보인다 — 그대로 더하면 별칭도 읽힌다."""
    from autolabel import projects

    classes = "classes: [&p person, car]\n" if style == "flow" else "classes:\n- &p person\n- truck\n"
    text = "data:\n  db: data/x.db\n" + classes + "report:\n  first: *p\n"
    cfg.path.write_text(text, encoding="utf-8")
    want = ["person", "car", "cone", "no"]
    snippet = projects.config_snippet(cfg, "weights/x.pt", {"aliases": {}, "added": ["cone", "no"], "classes": want})
    assert "항목에 앵커(&…)가 있어 통째로 바꿀 줄을 만들지 않았습니다" in snippet and "classes: [" not in snippet, snippet
    added = snippet.split("이 이름들을 차례로 더하세요: ", 1)[1].split("\n", 1)[0]
    assert added == "[cone, 'no']", added                                   # 'no' 는 따옴표째 — 적은 그대로 읽힌다
    assert ("서버가 읽은 것과 다릅니다" in snippet) == (style == "block_edited"), snippet
    if style == "flow":
        done = text.replace("car]", "car, " + added[1:-1] + "]")
    else:
        done = text.replace("- truck\n", "- truck\n- cone\n- 'no'\n")
    loaded = yaml.safe_load(done)                                            # 앵커가 남아 별칭이 읽힌다
    assert loaded["report"] == {"first": "person"} and loaded["classes"][-2:] == ["cone", "no"], done


def test_hand_written_config_snippet_warns_about_boxes_the_new_class_takes(root, template, monkeypatch, tmp_path):
    """손으로 쓰는 config.yaml 의 시작 모델 바꾸기는 화면이 묻지 않는다(설정 파일에 직접 적으라는 조각만) — 조각대로 적고 서버를 다시 켜면
    heal_config_classes 가 묻지 않고 붙여, 새로 붙는 번호(2 — truck)를 이미 쓰는 박스가 말없이 truck 박스가 됐다. 이제 조각 끝에 그 박스의
    번호·이름·수·이미지 id 를 적는다(2026-12-06 ef1a63c 재검증 aa-1: 전에는 미리 보기·조각·안내 어디에도 그 박스가 없었다). 박스가 없으면
    조각은 전과 같다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    coco_project(root, template, monkeypatch, tmp_path)               # 가짜 가중치(weights/yolo26n.pt — COCO)만 쓴다
    tstore = Store(template.cfg.db)
    tstore.set_classes(["car", "person"])
    picks = [{"model": 7, "name": "truck"}]
    plain = projects.plan_change(template.cfg, tstore, weights="weights/yolo26n.pt", picks=picks)
    assert "주의" not in plain["snippet"] and projects.adopt_note(plain["adopt"]) == ""
    a = new_image(tstore, root, "a.jpg")
    tstore.set_boxes(a, [Box(2, 0.5, 0.5, 0.2, 0.2, None, "human")])
    plan = projects.plan_change(template.cfg, tstore, weights="weights/yolo26n.pt", picks=picks)
    assert not plan["editable"] and plan["adopt"]["boxes"] == [{"index": 2, "name": "truck", "n": 1}]
    assert plan["snippet"].startswith(plain["snippet"])
    note = plan["snippet"][len(plain["snippet"]):]
    assert "번호 2(truck) 1개" in note and f"이미지 1장의 id: {a}" in note and "묻지 않고" in note
    assert all(line.startswith("#") for line in note.splitlines())      # 붙여 넣어도 YAML 이 읽지 않는 주석 줄이다


def test_change_model_counts_boxes_on_the_model_class_after_a_config_only_class(root, template, monkeypatch, tmp_path):
    """설정에만 있는 뒤쪽 클래스(bus — 번호 2)와 이 모델이 붙이는 클래스(cone — 번호 3)가 함께 붙을 때 cone 의 번호를 이미 쓰는 박스도
    미리 보기의 adopt 가 센다 — 세는 범위의 끝은 새 목록 길이다. 2026-12-06 ef1a63c 재검증 aa-2: 끝을 'DB 길이 + 새로 붙는 수' 로 줄이는
    돌연변이(번호 2 까지만 센다)가 살아남았다 — 그러면 미리 보기가 이 박스를 빼고, 바꾸기는 쓰기 트랜잭션에서야 막혀 확인할 수가 없었다."""
    from autolabel import projects
    from autolabel.yolo_io import Box

    project, o365 = coco_project(root, template, monkeypatch, tmp_path)
    store = Store(project.cfg.db)
    a = new_image(store, root, "a.jpg")
    store.set_boxes(a, [Box(3, 0.5, 0.5, 0.2, 0.2, None, "human")])
    raw = yaml.safe_load(project.cfg.path.read_text(encoding="utf-8"))
    raw["classes"] = ["walker", "car", "bus"]                               # 손으로 더했다 — DB 에는 아직 없다
    project.cfg.path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = Config.load(project.cfg.path)
    picks = [{"model": 0, "name": "walker"}, {"model": 2, "name": "cone"}]
    plan = projects.plan_change(cfg, store, weights=str(o365), picks=picks)
    assert plan["classes"] == ["walker", "car", "bus", "cone"] and plan["added"] == ["cone"], plan
    assert plan["adopt"] == {"total": 1, "images": 1, "ids": [a], "boxes": [{"index": 3, "name": "cone", "n": 1}]}
    with pytest.raises(projects.ModelAdopts) as err:
        projects.change_model(cfg, store, weights=str(o365), picks=picks)
    assert err.value.held == {3: 1}
    out = projects.change_model(cfg, store, weights=str(o365), picks=picks, adopt={3: 1})
    assert out["added"] == ["cone"] and store.get_classes() == ["walker", "car", "bus", "cone"]
    assert [x.cls for x in store.get_boxes(a)] == [3]
