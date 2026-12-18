"""출발 가중치(`model.base`) 파일이 없을 때 — 무엇이든 쓰기 전에, 고칠 설정을 말하고 멈추는가 (2026-12-17 리뷰).

2026-12-16 부터 개발 설정의 출발 가중치는 git 밖의 파일이다. 그 파일이 없는 PC 에서 학습하면 새 승인 이미지의 분할을 DB 에 쓰고 세트를
다 만든 뒤에야 `No such file` 로 멈췄고(WSL 은 복사까지 한 뒤), 그 글은 어느 설정을 고칠지 말하지 않았다. 지키는 것:
- Windows·WSL 새 학습은 세트를 만들기 전에 멈춘다 — 분할·묶음·세트 폴더가 그대로다.
- 자동 라벨링·예측 비교도 같은 글로 멈춘다. 운영 가중치로 도는 중이면 출발 가중치가 없어도 상관없다.
- Ultralytics 가 받아 올 수 있는 공식 이름은 파일이 없어도 막지 않는다.
- 폴더까지 적은 파일이 없으면 `weights/` 의 같은 이름을 대신 쓰지 않는다(2026-12-18 리뷰).
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from autolabel import trainer, wsl_train
from autolabel.config import Config, official_weights
from autolabel.predictor import AutoLabeler, LiveDetector
from helpers import box, far_hashes, plain_name


class OpenedYOLO:
    """연 가중치를 적어 두기만 하는 대역 — 막지 못하면 여기까지 온다."""

    opened: list[str] = []

    def __init__(self, weights, *_a, **_k):
        self.opened.append(str(weights))
        self.names = {0: "person"}

    def predict(self, *_a, **_k):
        return []


@pytest.fixture
def opened(monkeypatch) -> list[str]:
    monkeypatch.setattr(OpenedYOLO, "opened", [])
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=OpenedYOLO))
    return OpenedYOLO.opened


@pytest.fixture
def gone(cfg, tmp_path) -> Config:
    """출발 가중치가 없는 파일을 가리키고, 운영 가중치도 아직 없는 설정."""
    cfg.raw["model"]["base"] = str(tmp_path / "weights" / "start_mine_10cls.pt")
    return cfg


@pytest.fixture
def approved(add_image) -> None:
    for k, h in enumerate(far_hashes(14, seed=3)):
        add_image(plain_name(k), boxes=[box(cls=k % 3)], dhash=h)


def untouched(cfg, store) -> bool:
    with store.connect() as con:
        rows = [tuple(r) for r in con.execute("SELECT split, grp FROM images")]
    return set(rows) == {(None, None)} and not cfg.dataset.exists()


def says_what_to_fix(exc) -> bool:
    text = str(exc.value)
    return all(s in text for s in ("start_mine_10cls.pt", "config.yaml", "model.base", "weights/yolo26m.pt"))


def test_windows_training_stops_before_it_writes_anything(gone, store, approved, opened):
    with pytest.raises(FileNotFoundError) as exc:
        trainer.train(gone, store)
    assert says_what_to_fix(exc) and opened == []
    assert untouched(gone, store)


def test_wsl_training_stops_before_it_writes_anything(gone, store, approved, monkeypatch):
    s = SimpleNamespace(python="/py", project="/runs", name="n", dataset="/data", workers=2, cache="ram")
    monkeypatch.setattr(wsl_train, "check", lambda cfg: (True, ""))
    monkeypatch.setattr(wsl_train, "to_linux", lambda p: str(p))
    monkeypatch.setattr(wsl_train.WslSettings, "from_cfg", classmethod(lambda cls, cfg: s))
    monkeypatch.setattr(wsl_train, "_stream", lambda *a, **k: pytest.fail("WSL 을 부르면 안 된다"))
    with pytest.raises(FileNotFoundError) as exc:
        wsl_train.train(gone, store, SimpleNamespace(cancel_requested=False))
    assert says_what_to_fix(exc)
    assert untouched(gone, store)


def test_labeling_and_comparing_say_what_to_fix(gone, store, opened):
    with pytest.raises(FileNotFoundError) as exc:
        AutoLabeler(gone, store)._load()
    assert says_what_to_fix(exc)
    with pytest.raises(FileNotFoundError) as exc:
        LiveDetector(gone)._load("cpu")
    assert says_what_to_fix(exc) and opened == []


def test_the_start_weights_do_not_matter_once_there_are_operating_weights(gone, store, opened):
    gone.weights.parent.mkdir(parents=True)
    gone.weights.write_bytes(b"operating")
    AutoLabeler(gone, store)._load()
    LiveDetector(gone)._load("cpu")
    assert opened == [str(gone.weights)] * 2


def test_a_file_that_is_there_passes(gone, tmp_path):
    (tmp_path / "weights").mkdir()
    (tmp_path / "weights" / "start_mine_10cls.pt").write_bytes(b"x")
    gone.check_base_weights()


def test_a_missing_path_is_not_replaced_by_the_same_name_in_weights(cfg, store, approved, opened, tmp_path, monkeypatch):
    """`D:/mine/best.pt` 가 없는데 `weights/best.pt` 가 있으면 — 전에는 그 파일(이름만 같은 다른 모델)에서 말없이 학습했다."""
    from autolabel import config, projects

    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(projects._config, "ROOT", tmp_path)
    (tmp_path / "weights").mkdir()
    for name in ("mine.pt", "yolo26m.pt"):
        (tmp_path / "weights" / name).write_bytes(b"other model")
    away = tmp_path / "unplugged"
    for spec in (str(away / "mine.pt"), "unplugged/mine.pt", "./mine.pt", str(away / "yolo26m.pt")):
        assert config.pretrained_path(spec) == spec                          # 그대로 — 다른 파일을 가리키지 않는다
        assert not projects.weights_path(spec).exists()                      # 시작 모델 창도 '없다' 고 한다
        cfg.raw["model"]["base"] = spec
        with pytest.raises(FileNotFoundError, match="model.base"):
            trainer.train(cfg, store)
    assert opened == [] and untouched(cfg, store)
    assert config.pretrained_path("mine.pt") == str(tmp_path / "weights" / "mine.pt")                # 이름만이면 전처럼
    assert config.pretrained_path("weights/mine.pt") == str(tmp_path / "weights" / "mine.pt")
    assert projects.weights_path("mine.pt") == tmp_path / "weights" / "mine.pt"


def test_names_ultralytics_can_fetch_pass_without_a_file(cfg):
    """공식 목록의 검출 모델이 모두 이름의 꼴에 드는가 — 빠지면 새 PC 의 첫 학습을 이 확인이 막는다."""
    from ultralytics.utils.downloads import GITHUB_ASSETS_NAMES

    names = [n for n in GITHUB_ASSETS_NAMES if n.startswith(("yolov", "yolo1", "yolo2", "rtdetr")) and n.endswith(".pt")]
    assert "yolo26m.pt" in names and len(names) > 50
    assert [n for n in names if not official_weights(n)] == []
    assert official_weights("weights/yolo26m.pt") and official_weights("yolo26m.yaml") and official_weights("yolo26m")
    for mine in ("weights/start_y26m_10cls_1124.pt", "models/best.pt", "models/best_y26m_8cls.pt", "yolo26m_mine.pt",
                 # 12-18 Gemini 리뷰: 공식 계열 이름 뒤에 제 이름을 붙인 가중치·계열이 아닌 yaml 도 공식으로 봤다
                 "weights/yolo26m-mine.pt", "yolov8n-10cls.pt", "yolo11s-cctv.pt", "rtdetr-mine.pt", "custom.yaml", "cfg/my-model.yml"):
        assert not official_weights(mine), mine
    cfg.raw["model"]["base"] = "weights/yolo26x.pt"
    cfg.check_base_weights()


def test_a_missing_self_named_weight_or_yaml_stops_before_the_set(cfg):
    """12-18 Gemini 리뷰: `yolo26m-mine.pt`·`custom.yaml` 처럼 공식처럼 보이는 이름은 파일이 없어도 지나가, 분할을 DB 에 쓴 뒤에야
    Ultralytics 의 오류로 멈췄다. 공식 목록에 없는 이름은 세트를 만들기 전에 멈춘다."""
    for spec in ("weights/yolo26m-mine.pt", "custom.yaml"):
        cfg.raw["model"]["base"] = spec
        with pytest.raises(FileNotFoundError, match="출발 가중치 파일이 없습니다"):
            cfg.check_base_weights()
    cfg.raw["model"]["base"] = "yolo26m.yaml"                     # Ultralytics 가 만드는 모델 설정은 그대로 지나간다
    cfg.check_base_weights()
