"""학습이 끝났을 때 운영 가중치(models/best.pt)를 바꾸는가 — **사람이 멈춘 학습은 바꾸지 않는다** (2026-11-16 사용자 결정).

전에는 멈출 때마다 그 시점의 best.pt 가 운영 가중치를 덮었다(epoch 3 짜리가 0.72 짜리를 덮은 적이 있고, 두 번 끊으면
best.prev.pt 까지 밀려났다). Windows 학습(`trainer._finish`)과 WSL 학습(`wsl_train.train`)이 같은 규칙이어야 한다.
학습은 돌리지 않는다 — 결과 폴더와 WSL 쪽 출력만 흉내 낸다.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from autolabel import trainer, wsl_train


@pytest.fixture
def run(cfg, tmp_path) -> Path:
    """운영 가중치가 이미 있고, 방금 끝난 학습 폴더에 best.pt·resume.pt 가 있다."""
    cfg.weights.parent.mkdir(parents=True, exist_ok=True)
    cfg.weights.write_bytes(b"operating")
    d = tmp_path / "runs" / "visible"
    (d / "weights").mkdir(parents=True)
    (d / "weights" / "best.pt").write_bytes(b"this run")
    (d / "weights" / "resume.pt").write_bytes(b"snapshot")
    return d


def finish(cfg, run, stopped: bool) -> dict:
    results = SimpleNamespace(save_dir=str(run), results_dict={"metrics/mAP50-95(B)": 0.5})
    return trainer._finish(cfg, results, {"stopped": stopped, "snapshot": str(run / "weights" / "resume.pt")}, {})


def test_a_stopped_training_leaves_the_operating_weights_alone(cfg, run, capsys):
    out = finish(cfg, run, stopped=True)
    assert cfg.weights.read_bytes() == b"operating"
    assert not cfg.weights.with_name("best.prev.pt").exists()            # 밀려난 것도 없다
    assert (out["promoted"], out["previous_weights"], out["stopped_early"]) == (False, None, True)
    assert out["run_best"] == str(run / "weights" / "best.pt") and (run / "weights" / "best.pt").exists()
    assert (run / "weights" / "resume.pt").exists()                      # 이어하기는 그대로 된다
    said = capsys.readouterr().out
    assert "운영 가중치" in said and "바꾸지 않았습니다" in said and str(run / "weights" / "best.pt") in said


def test_a_finished_training_is_promoted_and_keeps_the_previous_one(cfg, run):
    out = finish(cfg, run, stopped=False)
    prev = cfg.weights.with_name("best.prev.pt")
    assert cfg.weights.read_bytes() == b"this run" and prev.read_bytes() == b"operating"
    assert (out["promoted"], out["previous_weights"], out["stopped_early"]) == (True, str(prev), False)
    assert not (run / "weights" / "resume.pt").exists()                  # 끝난 학습의 스냅샷은 치운다


def test_stopping_twice_never_loses_the_operating_weights(cfg, run):
    """고치기 전의 사고 — 한 학습을 두 번 끊으면 best.pt·best.prev.pt 가 둘 다 중간 결과가 됐다."""
    finish(cfg, run, stopped=True)
    (run / "weights" / "best.pt").write_bytes(b"this run, later")
    finish(cfg, run, stopped=True)
    assert cfg.weights.read_bytes() == b"operating" and not cfg.weights.with_name("best.prev.pt").exists()
    finish(cfg, run, stopped=False)                                      # 이어서 끝까지 가면 그때 올린다
    assert cfg.weights.read_bytes() == b"this run, later"
    assert cfg.weights.with_name("best.prev.pt").read_bytes() == b"operating"


def wsl(cfg, run, monkeypatch, stopped: bool, borrowed: bool = False, names: list[str] | None = None) -> dict:
    settings = SimpleNamespace(distro="T", python="py", project="/runs", dataset="/data", name="visible", workers=1,
                               cache="ram", stop_file=run.parent / "STOP", cmd=lambda *a: list(a),
                               unc=lambda p: run if p == "/runs/visible" else Path(p))
    monkeypatch.setattr(wsl_train, "check", lambda cfg: (True, ""))
    # Windows 경로(C:\…)를 /mnt/c/… 로 바꾸는 함수 — 다른 OS 의 임시 폴더(/tmp/…)에는 드라이브가 없다(2026-11-28, CI 8단계)
    monkeypatch.setattr(wsl_train, "to_linux", lambda p: Path(p).as_posix())
    monkeypatch.setattr(wsl_train.WslSettings, "from_cfg", classmethod(lambda cls, cfg: settings))
    monkeypatch.setattr(wsl_train, "train_cmd", lambda cfg, s: ["train"])
    monkeypatch.setattr(wsl_train, "build_dataset",
                        lambda cfg, store: SimpleNamespace(summary=lambda: "요약", val_borrowed=borrowed))
    # 복사한 사본을 WSL 안에서 재는 단계 — Windows 쪽 세트(여기서는 없음)와 같은 값을 돌려준다
    monkeypatch.setattr(wsl_train, "wsl_dataset_record",
                        lambda s, save=False: {**trainer.dataset_record(cfg.dataset), "val_borrowed": borrowed,
                                               **({"names": names} if names else {})},
                        raising=False)
    monkeypatch.setattr(wsl_train, "_read_metrics", lambda run_dir: {})
    tail = f"RESULT_DIR=/runs/visible\nSTOPPED={int(stopped)}\n"
    # 복사 단계(on_cancel 없이 부른다)는 그냥 끝나고, 학습 단계에서만 중단됐다
    monkeypatch.setattr(wsl_train, "_stream", lambda cmd, job, on_cancel=None, keep_cancel=None:
                        (0, tail, stopped and on_cancel is not None))
    return wsl_train.train(cfg, None, SimpleNamespace(cancel_requested=False))


def test_wsl_training_follows_the_same_rule(cfg, run, monkeypatch, capsys):
    out = wsl(cfg, run, monkeypatch, stopped=True)
    assert cfg.weights.read_bytes() == b"operating" and not cfg.weights.with_name("best.prev.pt").exists()
    assert (out["promoted"], out["previous_weights"], out["stopped_early"]) == (False, None, True)
    assert out["resume_snapshot"] == "/runs/visible/weights/resume.pt"
    assert "바꾸지 않았습니다" in capsys.readouterr().out

    out = wsl(cfg, run, monkeypatch, stopped=False)
    assert cfg.weights.read_bytes() == b"this run"
    assert (out["promoted"], out["stopped_early"]) == (True, False)
    assert cfg.weights.with_name("best.prev.pt").read_bytes() == b"operating"


# ---------------------------------------------------------------- 2026-11-17 리뷰: 마지막 epoch 중단·운영 가중치 없음

class FakeModel:
    """`add_callback` 만 받는 대역 — 붙은 콜백을 Ultralytics 가 부르는 순서로 일으킨다."""

    def __init__(self) -> None:
        self.cbs: dict[str, list] = {}

    def add_callback(self, event: str, fn) -> None:
        self.cbs.setdefault(event, []).append(fn)

    def fire(self, event: str, trainer) -> None:
        for fn in self.cbs.get(event, []):
            fn(trainer)


def train_wsl():
    import importlib.util

    from helpers import ROOT
    spec = importlib.util.spec_from_file_location("train_wsl", ROOT / "wsl" / "train_wsl.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BATCHES = 4                                                              # 한 epoch 의 배치 수(대역)


def ultralytics_epoch(model: FakeModel, fake, batches: int = BATCHES) -> int:
    """Ultralytics 8.4.228 `engine/trainer.py` `_do_train` 의 한 epoch 콜백 순서 — 배치마다 `on_train_batch_end` 뒤 `if self.stop: break`
    (배치 도중에 끊긴다), 그 뒤 `on_train_epoch_end`, 검증·저장, `on_fit_epoch_end`. 배운 배치 수를 돌려준다."""
    done = 0
    for _ in range(batches):
        done += 1
        model.fire("on_train_batch_end", fake)
        if fake.stop:
            break
    model.fire("on_train_epoch_end", fake)
    model.fire("on_fit_epoch_end", fake)
    return done


def stop_during(kind: str, run: Path, epoch: int, epochs: int) -> tuple[dict, int]:
    """epoch(0부터) 의 첫 배치부터 중단을 요청한 채 그 epoch 을 돌리고 최종 검증(on_fit_epoch_end 한 번 더)까지 간 상태와 배운 배치 수."""
    model = FakeModel()
    (run / "weights" / "last.pt").write_bytes(b"last")
    (run / "weights" / "resume.pt").unlink()
    if kind == "windows":
        state = trainer.attach_callbacks(model, lambda: True)
    else:
        stop_file = run.parent / "STOP"
        stop_file.write_text("stop", encoding="utf-8")
        state = {"stopped": False, "snapped": False, "snapshot": None}
        train_wsl().attach(model, stop_file, state)
    fake = SimpleNamespace(stop=False, epoch=epoch, epochs=epochs, last=str(run / "weights" / "last.pt"))
    done = ultralytics_epoch(model, fake)
    assert fake.stop                                                     # 요청은 받았다 — 그 epoch 이 끝나면 멈춘다
    model.fire("on_fit_epoch_end", fake)                                 # final_eval 이 한 번 더 부른다
    return state, done


@pytest.mark.parametrize("kind", ["windows", "wsl"])
def test_a_stop_in_the_last_epoch_is_a_finished_training(cfg, run, kind):
    """마지막 epoch 에서 멈추면 이어 붙일 것이 없어 스냅샷을 안 남긴다 — '멈춘 학습' 으로 두면 승격도 이어하기도 안 됐다. **그 epoch 은
    남은 배치까지 다 돈다**(2026-12-21 5차 전체 리뷰 P1-01 — 8.4.228 은 배치 도중에 끊어, 2배치 중 1배치만 배운 학습이 '끝난 학습' 으로
    운영 가중치가 됐다)."""
    state, done = stop_during(kind, run, epoch=99, epochs=100)
    assert done == BATCHES                                               # 남은 배치를 건너뛰지 않았다
    assert state["stopped"] is False and state["snapshot"] is None
    assert not (run / "weights" / "resume.pt").exists()
    (run / "weights" / "resume.pt").write_bytes(b"from an earlier stop")
    out = finish(cfg, run, stopped=state["stopped"])
    assert cfg.weights.read_bytes() == b"this run" and (out["promoted"], out["stopped_early"]) == (True, False)
    assert not (run / "weights" / "resume.pt").exists()                  # 예전 중단의 스냅샷으로 되감지 않는다


@pytest.mark.parametrize("kind", ["windows", "wsl"])
def test_a_stop_before_the_last_epoch_is_still_a_stopped_training(cfg, run, kind):
    state, done = stop_during(kind, run, epoch=49, epochs=100)
    assert done == 1                                                     # 마지막이 아니면 전처럼 다음 배치 경계에서 멈춘다
    assert state["stopped"] is True and (run / "weights" / "resume.pt").read_bytes() == b"last"
    out = finish(cfg, run, stopped=state["stopped"])
    assert cfg.weights.read_bytes() == b"operating" and out["promoted"] is False


def test_a_stopped_first_training_becomes_the_operating_weights(cfg, run, monkeypatch, capsys):
    """운영 가중치가 아직 없으면 지킬 것이 없다 — 안 올리면 자동 라벨링이 사전학습(COCO) 가중치로 돈다."""
    cfg.weights.unlink()
    out = finish(cfg, run, stopped=True)
    assert cfg.weights.read_bytes() == b"this run" and not cfg.weights.with_name("best.prev.pt").exists()
    assert (out["promoted"], out["previous_weights"], out["stopped_early"]) == (True, None, True)
    assert (run / "weights" / "resume.pt").exists()                      # 멈춘 학습인 것은 그대로 — 이어할 수 있다
    said = capsys.readouterr().out
    assert "아직 없어" in said and "올렸습니다" in said and "바꾸지 않았습니다" not in said

    cfg.weights.unlink()
    out = wsl(cfg, run, monkeypatch, stopped=True)                       # WSL 도 같은 한 곳(promote_if_finished)을 지난다
    assert cfg.weights.read_bytes() == b"this run" and out["promoted"] is True
    out = wsl(cfg, run, monkeypatch, stopped=True)                       # 이제 운영 가중치가 있으니 다시 멈추면 그대로
    assert out["promoted"] is False


# ---------------------------------------------------------------- 2026-12-13 후속 리뷰 P2: val 을 train 에서 빌린 학습

def test_a_training_that_borrowed_val_keeps_the_operating_weights(cfg, store, add_image, run, monkeypatch, capsys):
    """val 배정이 없어 train 한 장을 val 로 빌린 학습은 best.pt 를 학습한 그림의 점수로 고른다 — 끝까지 가도 운영 가중치가 이미
    있으면 바꾸지 않고 결과 자리만 알린다(사용자 결정 — 멈춘 학습과 같은 꼴). 없으면 지킬 것이 없어 올린다. 이어 학습은
    `test_resume_dataset.py`."""
    import sys

    from PIL import Image

    from helpers import CLASSES, box, far_hashes

    i = add_image("one.jpg", camera="cam-0", boxes=[box(CLASSES.index("car"))], dhash=far_hashes(1)[0], split="train")
    path = Path(store.get_image(i)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (90, 120, 150)).save(path, quality=90)

    class FakeYOLO:
        def __init__(self, *_a, **_k):
            self.cbs = {}

        def add_callback(self, name, fn):
            self.cbs.setdefault(name, []).append(fn)

        def train(self, **_kw):
            for fn in self.cbs.get("on_pretrain_routine_start", []):
                fn(SimpleNamespace(save_dir=str(run)))
            return SimpleNamespace(save_dir=str(run), results_dict={})

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=FakeYOLO))
    monkeypatch.setattr(trainer, "model_problem", lambda best, names: None)    # best.pt 는 가짜 바이트 — 클래스 검사는 아래 따로
    out = trainer.train(cfg, store)
    assert cfg.weights.read_bytes() == b"operating" and not cfg.weights.with_name("best.prev.pt").exists()
    assert (out["promoted"], out["stopped_early"]) == (False, False)
    assert "빌린 학습" in capsys.readouterr().out
    cfg.weights.unlink()
    out = trainer.train(cfg, store)
    assert cfg.weights.read_bytes() == b"this run" and out["promoted"] is True


def test_a_wsl_training_that_borrowed_val_follows_the_same_rule(cfg, run, monkeypatch, capsys):
    out = wsl(cfg, run, monkeypatch, stopped=False, borrowed=True)
    assert cfg.weights.read_bytes() == b"operating" and out["promoted"] is False
    assert "빌린 학습" in capsys.readouterr().out
    cfg.weights.unlink()
    out = wsl(cfg, run, monkeypatch, stopped=False, borrowed=True)
    assert cfg.weights.read_bytes() == b"this run" and out["promoted"] is True


def test_the_cli_summary_does_not_show_the_operating_weights_as_a_stopped_runs_result(cfg, run):
    from autolabel.cli import _weights_line

    stopped = _weights_line(finish(cfg, run, stopped=True))
    assert str(run / "weights" / "best.pt") in stopped and "그대로" in stopped
    assert stopped.index(str(run / "weights" / "best.pt")) < stopped.index(str(cfg.weights))
    done = _weights_line(finish(cfg, run, stopped=False))
    assert done.strip() == f"가중치    : {cfg.weights}"
    assert _weights_line({"weights": "w.pt"}).strip() == "가중치    : w.pt"      # 옛 꼴의 결과(키 없음)는 전처럼


# ---------------------------------------------------------------- 2026-11-29 Gemini 리뷰 #16

def test_promotion_writes_a_whole_file_or_leaves_the_old_one(cfg, tmp_path, monkeypatch):
    """운영 가중치는 옆 임시 파일에 다 쓴 뒤 바꿔 끼운다 — 복사가 도중에 끊기면 옛 운영 가중치가 그대로이고 임시 파일도 안 남는다
    (전에는 그 자리에 바로 덮어 반쯤 쓴 best.pt 가 남았고, 예측 비교가 그것을 읽을 수 있었다)."""
    from autolabel import trainer

    cfg.weights.parent.mkdir(parents=True, exist_ok=True)
    cfg.weights.write_bytes(b"operating")
    best = tmp_path / "new_best.pt"
    best.write_bytes(b"new weights")
    real = trainer.shutil.copy2

    def half(src, dst, *a, **kw):
        if Path(src) == best:
            Path(dst).write_bytes(b"new w")                                  # 반쯤 쓰고 끊겼다
            raise OSError("연결이 끊김")
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(trainer.shutil, "copy2", half)
    with pytest.raises(OSError):
        trainer.promote_weights(best, cfg)
    assert cfg.weights.read_bytes() == b"operating"
    assert sorted(p.name for p in cfg.weights.parent.iterdir()) == sorted(["best.pt", "best.prev.pt"])   # 임시 파일이 안 남는다
    monkeypatch.setattr(trainer.shutil, "copy2", real)
    assert trainer.promote_weights(best, cfg) is not None and cfg.weights.read_bytes() == b"new weights"


def test_wsl_stop_request_survives_a_stop_file_it_cannot_write(cfg, run, monkeypatch, capsys):
    """[중단] 때 \\wsl.localhost 로 STOP 파일을 못 쓰면(9P 가 잠깐 안 보임) 예외로 지켜보기를 끝내지 않는다 — 전에는 GPU 자리를
    내줬는데 WSL 학습은 계속 돌았다. 다시 만드는 것은 keep_stop 이 한다."""
    blocker = run.parent / "not_a_folder"
    blocker.write_text("파일", encoding="utf-8")
    settings = SimpleNamespace(distro="T", python="py", project="/runs", dataset="/data", name="visible", workers=1,
                               cache="ram", stop_file=blocker / "STOP", cmd=lambda *a: list(a),
                               unc=lambda p: run if p == "/runs/visible" else Path(p))
    monkeypatch.setattr(wsl_train, "check", lambda cfg: (True, ""))
    monkeypatch.setattr(wsl_train, "to_linux", lambda p: Path(p).as_posix())
    monkeypatch.setattr(wsl_train.WslSettings, "from_cfg", classmethod(lambda cls, cfg: settings))
    monkeypatch.setattr(wsl_train, "train_cmd", lambda cfg, s: ["train"])
    monkeypatch.setattr(wsl_train, "build_dataset",
                        lambda cfg, store: SimpleNamespace(summary=lambda: "요약", val_borrowed=False))
    monkeypatch.setattr(wsl_train, "wsl_dataset_record",
                        lambda s, save=False: trainer.dataset_record(cfg.dataset), raising=False)
    monkeypatch.setattr(wsl_train, "_read_metrics", lambda run_dir: {})
    tail = "RESULT_DIR=/runs/visible\nSTOPPED=1\n"

    def stream(cmd, job, on_cancel=None, keep_cancel=None):
        if on_cancel is not None:
            on_cancel()                                                     # 사람이 [중단] 을 눌렀다
        return 0, tail, on_cancel is not None

    monkeypatch.setattr(wsl_train, "_stream", stream)
    out = wsl_train.train(cfg, None, SimpleNamespace(cancel_requested=False))
    assert out["stopped_early"] is True and "STOP 파일을 아직 못 만들었습니다" in capsys.readouterr().out


# ---------------------------------------------------------------- 2026-12-21 5차 전체 리뷰

def checkpoint(path: Path, names: dict) -> Path:
    """아주 작은 진짜 검출 체크포인트(가중치는 무작위) — `classmap.read_model_info` 가 읽는다(test_project_classes 와 같은 꼴)."""
    import torch
    from ultralytics.nn.tasks import DetectionModel

    model = DetectionModel("yolo26n.yaml", nc=len(names), verbose=False)
    model.names = dict(names)
    torch.save({"model": model, "ema": None, "train_args": {"task": "detect"}}, path)
    return path


def data_yaml(cfg, names: list[str]) -> None:
    """학습한 세트의 data.yaml — `_finish` 가 여기의 클래스 이름과 best.pt 를 견준다."""
    import yaml

    cfg.dataset.mkdir(parents=True, exist_ok=True)
    (cfg.dataset / "data.yaml").write_text(yaml.safe_dump({"names": dict(enumerate(names))}), encoding="utf-8")


@pytest.mark.parametrize("override, word", [({"single_cls": True}, "single_cls"), ({"save": False}, "save: false")])
def test_settings_that_lose_the_classes_or_the_weights_stop_before_the_set_is_built(cfg, store, override, word):
    """P1-02·P3-03 — `single_cls` 는 모든 클래스를 하나('item')로 배워 프로젝트와 이어지는 클래스가 없는 가중치를 만들었고, `save: false` 는
    last.pt·best.pt·resume.pt 를 남기지 않아 정상 중단·이어하기가 FileNotFoundError 로 깨졌다. 둘 다 세트를 만들기 전에 멈춘다(WSL 도
    같은 `train_args` 를 지난다)."""
    cfg.raw.setdefault("train", {})["overrides"] = dict(override)
    with pytest.raises(RuntimeError, match=word):
        trainer.train(cfg, store)
    assert not cfg.dataset.exists()
    with pytest.raises(RuntimeError, match=word):
        trainer.train_args(cfg, "-")
    cfg.raw["train"]["overrides"] = {"single_cls": False, "save": True}           # 기본값을 적은 것은 지나간다
    assert trainer.train_args(cfg, "-")["save"] is True


def test_a_model_that_lost_the_project_classes_is_never_promoted(cfg, run, monkeypatch, capsys):
    """P1-02 — 학습이 끝나도 best.pt 의 클래스가 학습한 세트와 다르면(`{0: 'item'}`) 운영 가중치로 올리지 않는다. 운영 가중치가 아직 없어도
    — 이어지는 클래스가 없는 가중치로는 자동 라벨링이 아무것도 못 한다. Windows(`_finish`)·WSL(`wsl_train.train`) 둘 다."""
    best = run / "weights" / "best.pt"
    checkpoint(best, {0: "item"})
    data_yaml(cfg, ["car", "person"])
    out = finish(cfg, run, stopped=False)
    assert out["promoted"] is False and "item" in out["model_problem"] and cfg.weights.read_bytes() == b"operating"
    assert "바꾸지 않았습니다" in capsys.readouterr().out
    cfg.weights.unlink()
    out = finish(cfg, run, stopped=False)
    assert out["promoted"] is False and not cfg.weights.exists()
    out = wsl(cfg, run, monkeypatch, stopped=False, names=["car", "person"])
    assert out["promoted"] is False and not cfg.weights.exists()

    checkpoint(best, {0: "car", 1: "person"})                                    # 같은 클래스면 그대로 올린다
    out = wsl(cfg, run, monkeypatch, stopped=False, names=["car", "person"])
    assert out["promoted"] is True and "model_problem" not in out and cfg.weights.read_bytes() == best.read_bytes()
    cfg.weights.unlink()
    out = finish(cfg, run, stopped=False)
    assert out["promoted"] is True and cfg.weights.exists()
    best.write_bytes(b"not a checkpoint")                                        # 못 읽는 best.pt 도 올리지 않는다
    out = trainer.promote_if_finished(best, cfg, stopped=False, names=["car", "person"])
    assert out["promoted"] is False and "읽지 못했습니다" in out["model_problem"]


def test_a_finished_run_drops_its_old_snapshot_even_if_promotion_fails(cfg, run, monkeypatch):
    """P2-06 — 멈췄다 이어서 끝까지 간 학습은 처음 멈출 때의 resume.pt 를 치운다. 전에는 운영 가중치를 올린 **뒤에** 치워, 올리다 실패하면
    (파일이 잠김·디스크 참) 스냅샷이 남아 끝난 학습이 그 epoch 부터 '이어서 학습' 대상으로 떴다."""
    def locked(best, cfg):
        raise PermissionError("운영 가중치를 다른 프로그램이 쥐고 있다")

    monkeypatch.setattr(trainer, "promote_weights", locked)
    with pytest.raises(PermissionError):
        finish(cfg, run, stopped=False)
    assert not (run / "weights" / "resume.pt").exists()
    (run / "weights" / "resume.pt").write_bytes(b"snapshot")
    out = trainer._finish(cfg, SimpleNamespace(save_dir=str(run), results_dict={}), {"stopped": True, "snapshot": None}, {})
    assert out["promoted"] is False and (run / "weights" / "resume.pt").exists()  # 멈춘 학습의 스냅샷은 그대로 — 이어할 수 있다


def snapshot_locked(monkeypatch, times: float) -> list[Path]:
    """다른 프로그램이 resume.pt 를 열고 있어 지울 수 없는 흉내 — 앞의 `times` 번. 진짜 잠금은 Windows 에서만 지우기를 막는다."""
    real, tried = Path.unlink, []

    def unlink(self, missing_ok=False):
        if self.name == "resume.pt":
            tried.append(self)
            if len(tried) <= times:
                raise PermissionError(32, "다른 프로세스가 파일을 사용 중이기 때문에 프로세스가 액세스 할 수 없습니다", str(self))
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(trainer.time, "sleep", lambda s: None)
    return tried


@pytest.mark.parametrize("times", [1, 4, float("inf")], ids=["잠깐", "올리는 동안", "끝까지"])
def test_a_locked_snapshot_does_not_keep_a_finished_run_from_being_promoted(cfg, run, monkeypatch, capsys, times):
    """2026-12-24 전체 리뷰 — 멈췄다 이어서 끝까지 간 학습이 끝나는 순간 다른 곳이 resume.pt 를 열고 있으면(이어 할 학습을 찾는 화면·백신),
    Windows 는 그 파일을 못 지우게 막는다. 그 오류가 학습을 '실패' 로 만들어, 끝까지 배운 결과가 운영 가중치로 올라가지 못했다. 이제 잠깐
    다시 해 보고, 그래도 안 되면 올린 뒤에 한 번 더, 끝내 못 지우면 알리기만 한다."""
    snapshot_locked(monkeypatch, times)
    out = finish(cfg, run, stopped=False)
    assert out["promoted"] is True and cfg.weights.read_bytes() == b"this run"
    left, said = (run / "weights" / "resume.pt").exists(), capsys.readouterr().out
    if times == float("inf"):
        assert left and said.count("스냅샷을 지우지 못했습니다") == 1 and str(run / "weights" / "resume.pt") in said
    else:
        assert not left and "[경고]" not in said


def test_a_stopped_run_never_touches_its_snapshot(cfg, run, monkeypatch):
    tried = snapshot_locked(monkeypatch, float("inf"))
    assert finish(cfg, run, stopped=True)["promoted"] is False
    assert tried == [] and (run / "weights" / "resume.pt").exists()


def test_a_stop_file_made_right_after_the_resume_banner_is_seen(cfg, store, tmp_path, monkeypatch):
    """2026-12-24 전체 리뷰 — `labeler.py resume` 은 '멈추려면 runs/STOP 을 만드세요' 를 찍고 나서 이어 할 체크포인트를 찾는다(ultralytics
    불러오기까지 몇 초). 지난 학습의 STOP 을 그 **뒤에** 치워, 안내를 보고 바로 만든 것까지 지우고 학습을 계속했다. 이제 잠금을 쥐자마자
    치우고 그다음에 찾는다 — 찾는 동안 만든 것은 남아 학습이 멈춘다."""
    from autolabel import cli, stopper

    stop = tmp_path / "runs" / "STOP"
    stop.parent.mkdir(parents=True, exist_ok=True)
    stop.write_text("지난 학습의 잔재", encoding="utf-8")
    monkeypatch.setattr(stopper, "stop_file", lambda: stop)
    monkeypatch.setattr(stopper.StopSignal, "install", lambda self: self)
    monkeypatch.setattr(cli, "_setup", lambda args: (cfg, store))
    seen: list = []

    def slow_search(cfg):
        seen.append(stop.exists())                      # 지난 학습의 것은 이미 치웠다
        stop.write_text("이번 학습을 멈춰 달라", encoding="utf-8")
        return trainer.ResumePoint(ckpt=tmp_path / "resume.pt", epoch=4, total_epochs=10, run_dir=tmp_path, kind="resume.pt")

    class Resumed(Exception):
        pass

    def start(cfg, store, run_dir, ckpt=None):          # 여기서부터가 학습이다 — 정지 신호가 살아 있는지만 본다
        seen.append(stop.read_text(encoding="utf-8") if stop.exists() else None)
        raise Resumed

    monkeypatch.setattr(trainer, "find_resume_point", slow_search)
    monkeypatch.setattr(trainer, "ensure_resume_dataset", start)
    with pytest.raises(Resumed):
        cli.cmd_resume(SimpleNamespace(check=False, batch=None))
    assert seen == [False, "이번 학습을 멈춰 달라"]


def hold_set_lock(cfg):
    """다른 프로세스가 세트 잠금을 쥔 흉내 — 다른 스레드가 같은 잠금 파일을 따로 열어 잠근다(OS 잠금은 열기마다다 — folder_lock.py)."""
    import threading

    from autolabel.folder_lock import hold

    held, release = threading.Event(), threading.Event()

    def other() -> None:
        cfg.dataset.parent.mkdir(parents=True, exist_ok=True)
        with hold(trainer._beside(cfg.dataset, "lock"), "busy"):
            held.set()
            release.wait(20)

    th = threading.Thread(target=other, daemon=True)
    th.start()
    assert held.wait(10)
    return release, th


@pytest.mark.parametrize("where", ["server", "cli"])
def test_a_training_that_cannot_start_leaves_the_stop_file_alone(cfg, store, tmp_path, monkeypatch, where):
    """P2-07 — 정지 파일(runs/STOP)은 프로젝트가 여럿이어도 하나다. 전에는 학습 버튼·`labeler.py train` 이 시작하자마자 그것을 '지난 학습의
    잔재' 로 지웠는데, 세트 잠금을 다른 학습이 쥐고 있어 시작도 못 하는(FolderBusy) 둘째 학습이 첫째 학습을 멈추려고 만든 STOP 을
    먼저 지웠다. 이제 세트 잠금을 쥔 뒤에만 지운다."""
    from autolabel import cli, stopper

    stop = tmp_path / "runs" / "STOP"
    stop.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(stopper, "stop_file", lambda: stop)
    stop.write_text("첫째 학습을 멈춰 달라", encoding="utf-8")
    release, th = hold_set_lock(cfg)
    try:
        if where == "server":
            from fastapi.testclient import TestClient

            from autolabel.server import create_app

            with TestClient(create_app(cfg, label="시험", bind_host="127.0.0.1"), base_url="http://127.0.0.1:7860") as c:
                job = c.post("/api/jobs/train", json={}).json()
                for _ in range(1500):
                    got = c.get(f"/api/jobs/{job['id']}").json()
                    if got["status"] != "running":
                        break
                    th.join(0.02)
                assert got["status"] == "error" and "다른 학습" in got["error"]
        else:
            from autolabel.folder_lock import FolderBusy

            monkeypatch.setattr(cli, "_setup", lambda args: (cfg, store))
            monkeypatch.setattr(stopper.StopSignal, "install", lambda self: self)    # 시험 프로세스의 SIGTERM 은 건드리지 않는다
            with pytest.raises(FolderBusy):
                cli.cmd_train(SimpleNamespace(epochs=None))
        assert stop.read_text(encoding="utf-8") == "첫째 학습을 멈춰 달라"        # 도는 학습이 볼 STOP 이 남았다
    finally:
        release.set()
        th.join(10)
    sig = stopper.StopSignal(clear_now=False)
    assert stop.exists() and sig() is True                                        # 만들기만으로는 지우지 않는다
    sig.finish()
    assert stop.exists()                                                          # 시작하지 않은 학습은 끝날 때도 안 지운다
    sig.start()
    assert not stop.exists()                                                      # 잠금을 쥔 뒤(start)에 지난 학습의 잔재를 지운다
