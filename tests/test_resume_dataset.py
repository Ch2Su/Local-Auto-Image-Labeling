"""이어 학습이 세트가 바뀐 것을 알고, 클래스가 바뀌었으면 막는가 — Windows(`trainer.ensure_resume_dataset`)·WSL(`wsl_train.train(resume=True)`)
(2026-12-13 후속 리뷰 P2, 사용자 결정). 학습은 돌리지 않는다 — 가짜 YOLO 와 흉내 낸 WSL 출력만.

- 세트 지문은 그림·라벨·ignore 의 **내용 전부**(SHA-256)와 data.yaml 의 클래스 이름·분할이 가리키는 곳(2026-12-18)이다. 전에는 그림을 크기만 봐서 크기가 같은 채
  바뀐 그림을 못 갈랐다(승인 508장·747MB 를 통째로 해시하는 데 Windows 2.0초·WSL 1.9초 — 2026-12-13 실측).
- 학습 폴더의 기록(`dataset_fingerprint.json`)에는 지문·클래스 이름·val 을 train 에서 빌렸는지를 **학습이 시작될 때** 남긴다(강제로
  끊겨도 남는다). WSL 은 복사한 사본을 WSL 안에서 재어(`wsl/dataset_fingerprint.py --save`) 사본 옆에 두고, `train_wsl.py` 가 학습 폴더가
  정해지면 그것을 옮겨 둔다(`keep_dataset_record` — 새 학습만, 인자·정지 파일은 그대로).
- 이어 학습은 클래스 이름·순서·개수가 다르면 **막고**, 그림·라벨만 다르면 **경고**한다. WSL 은 기록끼리가 아니라 **지금 WSL 사본**을
  다시 재어 견준다. 기록이 없는 옛 학습은 클래스를 체크포인트의 이름과 견준다.
- val 을 빌린 학습은 이어 학습에서도 빌린 학습이다(운영 가중치를 바꾸지 않는다 — 규칙은 `test_promote.py`).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image

from autolabel import trainer, wsl_train
from autolabel.trainer import RUN_DATASET, build_dataset
from helpers import CLASSES, ROOT, box, far_hashes

CAR = CLASSES.index("car")


def picture(store, image_id: int, k: int) -> None:
    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (40 * k, 90, 150)).save(path, quality=90)


@pytest.fixture
def photos(store, add_image):
    """카메라 셋(train·val·test 고정 분할)에 한 장씩 — 진짜 작은 JPEG."""
    hashes = far_hashes(3)
    ids = {}
    for k, sp in enumerate(("train", "val", "test")):
        ids[sp] = add_image(f"{sp}.jpg", camera=f"cam-{k}", boxes=[box(CAR)], dhash=hashes[k], split=sp)
        picture(store, ids[sp], k)
    return ids


@pytest.fixture
def lone(store, add_image):
    """train 한 장뿐 — val 배정이 없어 train 을 빌린다(첫 학습)."""
    i = add_image("one.jpg", camera="cam-0", boxes=[box(CAR)], dhash=far_hashes(1)[0], split="train")
    picture(store, i, 1)
    return i


@pytest.fixture
def run(cfg, tmp_path) -> Path:
    """운영 가중치가 이미 있고, 학습 폴더에 best.pt·resume.pt 가 있다."""
    cfg.weights.parent.mkdir(parents=True, exist_ok=True)
    cfg.weights.write_bytes(b"operating")
    d = tmp_path / "runs" / "visible"
    (d / "weights").mkdir(parents=True)
    (d / "weights" / "best.pt").write_bytes(b"this run")
    (d / "weights" / "resume.pt").write_bytes(b"snapshot")
    return d


def fake_yolo(monkeypatch, run: Path, *, crash: bool):
    """가짜 YOLO — `train()` 은 학습 폴더를 정한 뒤 시작 콜백만 부른다. crash 면 강제로 끊긴 것처럼 거기서 예외를 낸다."""

    class FakeYOLO:
        def __init__(self, *_a, **_k):
            self.cbs = {}

        def add_callback(self, name, fn):
            self.cbs.setdefault(name, []).append(fn)

        def train(self, **_kw):
            for fn in self.cbs.get("on_pretrain_routine_start", []):
                fn(SimpleNamespace(save_dir=str(run)))
            if crash:
                raise KeyboardInterrupt("강제 종료")
            return SimpleNamespace(save_dir=str(run), results_dict={})

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=FakeYOLO))
    # best.pt 는 가짜 바이트다 — 승격 전 클래스 검사(model_problem, test_promote 가 본다)는 넘긴다
    monkeypatch.setattr(trainer, "model_problem", lambda best, names: None)


def record_of(run: Path) -> dict:
    return json.loads((run / RUN_DATASET).read_text(encoding="utf-8"))


def flip_a_byte(pic: Path) -> None:
    """크기는 그대로 두고 내용만 바꾼다."""
    data = bytearray(pic.read_bytes())
    data[len(data) // 2] ^= 0xFF
    pic.write_bytes(bytes(data))


def set_names(root: Path, names: list[str]) -> None:
    spec = root / "data.yaml"
    d = yaml.safe_load(spec.read_text(encoding="utf-8"))
    d["names"] = {i: n for i, n in enumerate(names)}
    spec.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=10_000), encoding="utf-8")


CHANGED = {
    "renamed": ["persons", *CLASSES[1:]],
    "reordered": [CLASSES[1], CLASSES[0], *CLASSES[2:]],
    "added": [*CLASSES, "barrier"],
    "dropped": CLASSES[:-1],
}


# ---- 지문 ------------------------------------------------------------------------------------------------------------------------


def test_the_fingerprint_sees_a_picture_changed_at_the_same_size(cfg, store, photos):
    build_dataset(cfg, store)
    before = trainer.dataset_fingerprint(cfg.dataset)
    flip_a_byte(next((cfg.dataset / "images" / "train").iterdir()))
    assert trainer.dataset_fingerprint(cfg.dataset) != before


def point_at(root: Path, **splits) -> None:
    """data.yaml 의 train·val·test 를 다른 곳으로 — 파일은 그대로 둔다."""
    spec = root / "data.yaml"
    d = {**yaml.safe_load(spec.read_text(encoding="utf-8")), **splits}
    spec.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=10_000), encoding="utf-8")


def test_the_record_follows_where_data_yaml_points(cfg, store, photos):
    """파일은 그대로인데 `val: images/train` 으로 고친 세트 — 검증이 다른 그림으로 바뀌었고 val 을 train 에서 빌린 셈이다. 전에는 지문이
    같고 빌리지 않았다고 했다(2026-12-18 리뷰). WSL 쪽 스크립트도 같은 값을 낸다."""
    build_dataset(cfg, store)
    script = load_script("dataset_fingerprint")
    before = trainer.dataset_record(cfg.dataset)
    assert before["val_borrowed"] is False and script.dataset_record(cfg.dataset) == before
    # 같은 곳을 다르게 적은 것(절대경로·./·끝의 /·목록)은 같은 세트다 — 절대경로는 `path` 아래면 상대경로로 본다
    point_at(cfg.dataset, val=str(cfg.dataset / "images" / "val"), train=["./images/train/"])
    assert trainer.dataset_record(cfg.dataset) == script.dataset_record(cfg.dataset) == before
    seen = {before["fingerprint"]}
    for change, borrowed in (({"val": "images/train"}, True), ({"train": ["images/train", "images/val"], "val": "images/val"}, True),
                             ({"train": "images/test"}, False), ({"val": "val.txt"}, False)):
        point_at(cfg.dataset, **{"train": "images/train", "val": "images/val", **change})
        if change.get("val") == "val.txt":                               # 목록 파일 — 적힌 그림과 그 내용을 본다
            (cfg.dataset / "val.txt").write_text("./images/val/x.jpg\n", encoding="utf-8")
        now = trainer.dataset_record(cfg.dataset)
        assert now["val_borrowed"] is borrowed, change
        assert now["fingerprint"] not in seen, change
        assert script.dataset_record(cfg.dataset) == now, change
        seen.add(now["fingerprint"])
    (cfg.dataset / "val.txt").write_text("./images/val/y.jpg\n", encoding="utf-8")
    assert trainer.dataset_record(cfg.dataset)["fingerprint"] not in seen



def test_the_record_changes_when_data_yaml_points_at_another_folder(cfg, store, photos, tmp_path):
    """2026-12-18 2차 리뷰 P2-03 — 지문은 이 세트 폴더의 파일과 train·val 글자만 쟀다. `path` 만 다른 폴더로 고치면 Ultralytics 는 그 폴더의
    그림으로 학습하는데 지문은 같아, 이어 학습이 다른 세트로 말없이 이어졌다. 이제 다른 곳을 가리키는 `path` 는 지문에 섞인다. 이 폴더를
    가리키는 것(만든 그대로·비움·같은 곳을 다르게 적은 것)은 지문이 전과 같다 — 옛 기록과 그대로 견준다. WSL 쪽 스크립트도 같은 값."""
    build_dataset(cfg, store)
    script = load_script("dataset_fingerprint")
    before = trainer.dataset_record(cfg.dataset)
    for same in (str(cfg.dataset), "", str(cfg.dataset) + "/", str(cfg.dataset).replace("\\", "/")):
        point_at(cfg.dataset, path=same)
        assert trainer.dataset_record(cfg.dataset) == script.dataset_record(cfg.dataset) == before, same
    other = tmp_path / "elsewhere"
    other.mkdir()
    seen = {before["fingerprint"]}
    for where in (str(other), str(tmp_path / "missing"), "datasets/visible"):
        point_at(cfg.dataset, path=where)
        now = trainer.dataset_record(cfg.dataset)
        assert now["fingerprint"] not in seen and script.dataset_record(cfg.dataset) == now, where
        assert now["names"] == before["names"] and now["version"] == before["version"]
        seen.add(now["fingerprint"])

def test_resume_warns_when_validation_points_elsewhere(cfg, store, photos, tmp_path, monkeypatch, capsys):
    run = started(cfg, store, tmp_path, monkeypatch)
    point_at(cfg.dataset, val="images/train")
    capsys.readouterr()
    assert trainer.ensure_resume_dataset(cfg, store, run) is True           # 빌린 학습으로 — 운영 가중치를 바꾸지 않는다
    assert "이 학습을 시작할 때의 세트와 다릅니다" in capsys.readouterr().out


def test_a_record_from_before_the_split_entries_is_not_compared(cfg, store, photos, tmp_path, capsys):
    """옛 번호(2)의 기록 — 지문에 담은 것이 달라 '바뀌었다' 고 하지 않는다. 클래스는 그대로 견준다."""
    build_dataset(cfg, store)
    run = tmp_path / "runs" / "old2"
    run.mkdir(parents=True)
    old = {**trainer.dataset_record(cfg.dataset), "version": 2, "fingerprint": "0" * 64}
    (run / RUN_DATASET).write_text(json.dumps(old), encoding="utf-8")
    assert trainer.ensure_resume_dataset(cfg, store, run) is False
    out = capsys.readouterr().out
    assert "[경고]" not in out and "옛 꼴" in out
    (run / RUN_DATASET).write_text(json.dumps({**old, "names": CHANGED["renamed"]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="클래스"):
        trainer.ensure_resume_dataset(cfg, store, run)


@pytest.mark.parametrize("which", ["photos", "lone"])
def test_training_records_classes_and_borrowed_val_when_it_starts(cfg, store, request, tmp_path, monkeypatch, which):
    """기록은 학습 폴더가 정해질 때 남는다 — 학습이 곧바로 끊겨도 있다."""
    request.getfixturevalue(which)
    run = tmp_path / "runs" / "train7"
    fake_yolo(monkeypatch, run, crash=True)
    with pytest.raises(KeyboardInterrupt):
        trainer.train(cfg, store)
    rec = record_of(run)
    assert rec["names"] == store.get_classes() == CLASSES
    assert rec["val_borrowed"] is (which == "lone")
    assert rec["fingerprint"] == trainer.dataset_fingerprint(cfg.dataset)


# ---- Windows 이어 학습 ----------------------------------------------------------------------------------------------------------


def started(cfg, store, tmp_path, monkeypatch) -> Path:
    """학습을 시작했다가 강제로 끊긴 학습 폴더."""
    run = tmp_path / "runs" / "train"
    fake_yolo(monkeypatch, run, crash=True)
    with pytest.raises(KeyboardInterrupt):
        trainer.train(cfg, store)
    return run


@pytest.mark.parametrize("change", list(CHANGED))
def test_resume_refuses_a_set_with_other_classes(cfg, store, photos, tmp_path, monkeypatch, change):
    run = started(cfg, store, tmp_path, monkeypatch)
    set_names(cfg.dataset, CHANGED[change])                        # 그 사이 다른 클래스로 세트를 다시 만들었다
    with pytest.raises(RuntimeError, match="클래스"):
        trainer.ensure_resume_dataset(cfg, store, run)


def test_resume_refuses_a_set_rebuilt_from_a_db_with_another_class(cfg, store, photos, tmp_path, monkeypatch):
    """세트가 없어 DB 로 다시 만드는 길 — 그 사이 클래스를 하나 더했다."""
    run = started(cfg, store, tmp_path, monkeypatch)
    shutil.rmtree(cfg.dataset)
    store.add_class("barrier")
    with pytest.raises(RuntimeError, match="클래스"):
        trainer.ensure_resume_dataset(cfg, store, run)


def test_resume_only_warns_when_a_picture_changed(cfg, store, photos, tmp_path, monkeypatch, capsys):
    run = started(cfg, store, tmp_path, monkeypatch)
    capsys.readouterr()
    trainer.ensure_resume_dataset(cfg, store, run)
    assert "[경고]" not in capsys.readouterr().out                    # 그대로면 말이 없다
    flip_a_byte(next((cfg.dataset / "images" / "val").iterdir()))
    trainer.ensure_resume_dataset(cfg, store, run)                   # 막지 않는다
    assert "이 학습을 시작할 때의 세트와 다릅니다" in capsys.readouterr().out


def test_an_old_record_without_classes_is_checked_against_the_checkpoint(cfg, store, photos, tmp_path, monkeypatch):
    """클래스를 적지 않던 기록(또는 기록이 없는 학습) — 체크포인트의 클래스 이름과 견준다."""
    build_dataset(cfg, store)
    run = tmp_path / "runs" / "old"
    run.mkdir(parents=True)
    (run / RUN_DATASET).write_text(json.dumps({"fingerprint": "0" * 64}), encoding="utf-8")
    monkeypatch.setattr(trainer, "_ckpt_names", lambda ckpt: CHANGED["reordered"], raising=False)
    with pytest.raises(RuntimeError, match="클래스"):
        trainer.ensure_resume_dataset(cfg, store, run, ckpt=run / "weights" / "resume.pt")
    monkeypatch.setattr(trainer, "_ckpt_names", lambda ckpt: list(CLASSES))
    trainer.ensure_resume_dataset(cfg, store, run, ckpt=run / "weights" / "resume.pt")     # 같으면 이어 간다


def resume_windows(cfg, store, run: Path, monkeypatch) -> dict:
    point = trainer.ResumePoint(ckpt=run / "weights" / "resume.pt", epoch=4, total_epochs=10, run_dir=run, kind="resume.pt")
    monkeypatch.setattr(trainer, "find_resume_point", lambda cfg: point)
    fake_yolo(monkeypatch, run, crash=False)
    return trainer.resume_train(cfg, store)


def test_a_borrowed_val_stays_borrowed_through_a_windows_resume(cfg, store, lone, run, monkeypatch, capsys):
    """val 을 빌려 시작한 학습 — 이어서 끝까지 가도 운영 가중치를 바꾸지 않는다(그 사이 세트가 바뀌었어도 기록을 따른다)."""
    build_dataset(cfg, store)
    trainer.record_run_dataset(run, trainer.dataset_record(cfg.dataset))
    assert record_of(run)["val_borrowed"] is True
    # 그 사이 세트에 train 에 없는 val 그림이 생겼다 — 지금 세트만 보면 빌린 것이 아니다
    shutil.copy2(next((cfg.dataset / "images" / "val").iterdir()), cfg.dataset / "images" / "val" / "other__0badcafe.jpg")
    assert trainer.dataset_record(cfg.dataset)["val_borrowed"] is False
    out = resume_windows(cfg, store, run, monkeypatch)
    assert cfg.weights.read_bytes() == b"operating"
    assert (out["promoted"], out["val_borrowed"]) == (False, True)
    assert "빌린 학습" in capsys.readouterr().out


# ---- WSL ----------------------------------------------------------------------------------------------------------------------


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "wsl" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("which", ["photos", "lone"])
def test_the_wsl_script_measures_the_set_like_windows(cfg, store, request, tmp_path, which):
    """`wsl/dataset_fingerprint.py` 는 프로젝트 코드를 import 하지 않는다 — Windows 쪽 `trainer.dataset_record` 와 같은 값을 내는가."""
    request.getfixturevalue(which)
    build_dataset(cfg, store)
    copy = tmp_path / "wsl_copy"
    shutil.copytree(cfg.dataset, copy)
    want = trainer.dataset_record(cfg.dataset)
    assert want["val_borrowed"] is (which == "lone")
    # 복사만 하고 `path` 가 원본을 가리키면 학습은 원본을 읽는다 — 다른 세트로 잰다(2차 리뷰 P2-03)
    assert load_script("dataset_fingerprint").dataset_record(copy)["fingerprint"] != want["fingerprint"]
    point_at(copy, path=str(copy))                     # sync_dataset.sh 처럼 사본 자신의 절대경로로
    assert load_script("dataset_fingerprint").dataset_record(copy) == want
    r = subprocess.run([sys.executable, str(ROOT / "wsl" / "dataset_fingerprint.py"), str(copy), "--save"],
                       capture_output=True, text=True, encoding="utf-8", timeout=120,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0, r.stderr
    line = [s for s in r.stdout.splitlines() if s.startswith("DATASET_RECORD=")]
    assert json.loads(line[-1].partition("=")[2]) == want
    assert json.loads((copy / RUN_DATASET).read_text(encoding="utf-8")) == want


class FakeModel:
    def __init__(self) -> None:
        self.cbs: dict[str, list] = {}

    def add_callback(self, event: str, fn) -> None:
        self.cbs.setdefault(event, []).append(fn)

    def fire(self, event: str, trainer_) -> None:
        for fn in self.cbs.get(event, []):
            fn(trainer_)


def test_train_wsl_keeps_the_copys_record_in_the_run_folder_when_it_starts(tmp_path):
    """새 학습이 학습 폴더를 정하면(시작 콜백) 사본 옆의 기록을 그 폴더로 옮겨 둔다 — 강제로 끊겨도 남는다. 이미 있으면 덮지 않는다.
    기록이 없는 세트(DetectView 등 다른 곳이 부르는 학습)는 아무 일도 하지 않는다."""
    tw = load_script("train_wsl")
    data = tmp_path / "ds" / "data.yaml"
    data.parent.mkdir()
    data.write_text("names: {0: car}\n", encoding="utf-8")
    (data.parent / RUN_DATASET).write_text('{"fingerprint": "a"}', encoding="utf-8")
    model = FakeModel()
    tw.keep_dataset_record(model, data)
    run = tmp_path / "runs" / "visible2"
    model.fire("on_pretrain_routine_start", SimpleNamespace(save_dir=str(run)))
    assert (run / RUN_DATASET).read_text(encoding="utf-8") == '{"fingerprint": "a"}'
    (data.parent / RUN_DATASET).write_text('{"fingerprint": "b"}', encoding="utf-8")
    model.fire("on_pretrain_routine_start", SimpleNamespace(save_dir=str(run)))
    assert (run / RUN_DATASET).read_text(encoding="utf-8") == '{"fingerprint": "a"}'

    other = tmp_path / "other" / "data.yaml"                         # 기록 없는 세트
    other.parent.mkdir()
    model = FakeModel()
    tw.keep_dataset_record(model, other)
    elsewhere = tmp_path / "runs" / "dv"
    model.fire("on_pretrain_routine_start", SimpleNamespace(save_dir=str(elsewhere)))
    assert not (elsewhere / RUN_DATASET).exists()


def test_a_hand_sync_drops_the_last_record_beside_the_copy():
    """손으로 `sync_dataset.sh` 를 돌리면 지난번 웹 UI 학습이 사본 옆에 남긴 기록이 낡는다 — 복사하기 전에 지우는가(남으면 손으로 띄운
    새 학습이 그것을 학습 폴더로 옮겨, 이어 학습이 다른 세트의 기록과 견준다). .sh 는 돌리지 않고 글자로 본다(tests/CLAUDE.md)."""
    lines = [s.strip() for s in (ROOT / "wsl" / "sync_dataset.sh").read_text(encoding="utf-8").splitlines()
             if s.strip() and not s.strip().startswith("#")]
    drop = lines.index(f'rm -f "$DST/{RUN_DATASET}"')
    first_copy = next(k for k, s in enumerate(lines) if s.startswith(("rsync", "cp ")))
    assert drop < first_copy
    assert load_script("train_wsl").RUN_RECORD == load_script("dataset_fingerprint").RUN_RECORD == RUN_DATASET


def test_train_wsl_keeps_the_record_only_for_a_new_training():
    """이어 학습 갈래에서는 붙이지 않는다 — 붙이면 지금 사본의 기록이 학습을 시작할 때의 기록인 척한다."""
    import inspect

    src = inspect.getsource(load_script("train_wsl").main)
    resume_part, _, new_part = src.partition("    else:\n        opt = ")
    assert "keep_dataset_record" not in resume_part and "keep_dataset_record(model, data)" in new_part


def wsl_resume(cfg, run: Path, monkeypatch, now: dict, *, stopped: bool = False) -> tuple[dict, list]:
    settings = SimpleNamespace(distro="T", python="py", project="/runs", dataset="/data", name="visible", workers=1,
                               cache="ram", stop_file=run.parent / "STOP", cmd=lambda *a: list(a),
                               unc=lambda p: run if p == "/runs/visible" else Path(p))
    monkeypatch.setattr(wsl_train, "check", lambda cfg: (True, ""))
    monkeypatch.setattr(wsl_train, "to_linux", lambda p: Path(p).as_posix())
    monkeypatch.setattr(wsl_train.WslSettings, "from_cfg", classmethod(lambda cls, cfg: settings))
    point = trainer.ResumePoint(ckpt=run / "weights" / "resume.pt", epoch=4, total_epochs=10, run_dir=run, kind="resume.pt",
                                data="/data/data.yaml")
    monkeypatch.setattr(wsl_train, "find_resume", lambda cfg: point)
    measured: list = []
    monkeypatch.setattr(wsl_train, "wsl_dataset_record", lambda s, save=False: measured.append(save) or now, raising=False)
    monkeypatch.setattr(wsl_train, "_read_metrics", lambda run_dir: {})
    started: list = []

    def stream(cmd, job, on_cancel=None, keep_cancel=None):
        started.append(cmd)
        if on_cancel is not None:                     # 학습 단계 — 그동안 다른 쪽이 세트를 쥘 수 있는가
            started.append(("other", other_takes_the_set(cfg)))
        return 0, f"RESULT_DIR=/runs/visible\nSTOPPED={int(stopped)}\n", False

    monkeypatch.setattr(wsl_train, "_stream", stream)
    out = wsl_train.train(cfg, None, SimpleNamespace(cancel_requested=False), resume=True)
    return out, measured + [("started", sum(1 for c in started if not isinstance(c, tuple)))] + \
        [c for c in started if isinstance(c, tuple)]


def other_takes_the_set(cfg) -> str:
    """다른 프로세스가 세트 잠금을 쥐어 보는 흉내 — 다른 스레드(OS 잠금은 열기마다다). 'took' 이나 'busy'."""
    import threading

    from autolabel.folder_lock import FolderBusy

    got: list = []

    def other() -> None:
        try:
            with trainer.dataset_lock(cfg):
                got.append("took")
        except FolderBusy:
            got.append("busy")

    th = threading.Thread(target=other, daemon=True)
    th.start()
    th.join(10)
    return got[0] if got else "hung"


def then(**kw) -> dict:
    return {"version": trainer.RECORD_VERSION, "fingerprint": "a" * 64, "names": list(CLASSES), "val_borrowed": False, **kw}


def test_wsl_training_holds_the_set_until_it_ends(cfg, run, monkeypatch):
    """WSL 학습은 세트 잠금을 학습이 끝날 때까지 쥔다 — 새 학습(만들기·복사·학습)도 이어 학습(체크포인트 고르기부터)도 (2026-12-19
    3차 리뷰 P2-04). 전에는 복사가 끝나면 놓아, 학습하는 동안 다른 프로세스가 같은 세트를 다시 만들고 WSL 사본을 덮었다. 끝나면 놓는다."""
    (run / RUN_DATASET).write_text(json.dumps(then()), encoding="utf-8")
    _, seen = wsl_resume(cfg, run, monkeypatch, then())
    assert ("other", "busy") in seen
    assert other_takes_the_set(cfg) == "took"

    # 새 학습 — 만들기·복사는 대역, 학습 단계에서 다른 쪽이 쥐어 본다
    monkeypatch.setattr(wsl_train, "train_cmd", lambda cfg, s: ["train"])
    monkeypatch.setattr(wsl_train, "build_dataset",
                        lambda cfg, store: SimpleNamespace(summary=lambda: "요약", val_borrowed=False))
    monkeypatch.setattr(wsl_train, "_copy_to_wsl", lambda cfg, s, job: {"val_borrowed": False})
    tries: list = []

    def stream(cmd, job, on_cancel=None, keep_cancel=None):
        tries.append(other_takes_the_set(cfg))
        return 0, "RESULT_DIR=/runs/visible\nSTOPPED=0\n", False

    monkeypatch.setattr(wsl_train, "_stream", stream)
    wsl_train.train(cfg, None, SimpleNamespace(cancel_requested=False))
    assert tries == ["busy"] and other_takes_the_set(cfg) == "took"


def test_wsl_resume_refuses_a_copy_with_other_classes(cfg, run, monkeypatch):
    (run / RUN_DATASET).write_text(json.dumps(then()), encoding="utf-8")
    with pytest.raises(RuntimeError, match="클래스"):
        wsl_resume(cfg, run, monkeypatch, then(names=CHANGED["reordered"]))


def test_wsl_resume_measures_the_wsl_copy_itself(cfg, run, monkeypatch, capsys):
    """기록 파일끼리가 아니라 지금 WSL 사본을 다시 잰다(저장은 하지 않는다) — 내용이 바뀌었으면 경고하고 이어 간다."""
    (run / RUN_DATASET).write_text(json.dumps(then()), encoding="utf-8")
    _, measured = wsl_resume(cfg, run, monkeypatch, then(fingerprint="b" * 64))
    assert measured[:2] == [False, ("started", 1)]
    assert "이 학습을 시작할 때의 세트와 다릅니다" in capsys.readouterr().out


def test_wsl_resume_keeps_a_borrowed_val(cfg, run, monkeypatch, capsys):
    (run / RUN_DATASET).write_text(json.dumps(then(val_borrowed=True)), encoding="utf-8")
    out, _ = wsl_resume(cfg, run, monkeypatch, then(val_borrowed=False))
    assert cfg.weights.read_bytes() == b"operating"
    assert (out["promoted"], out["val_borrowed"]) == (False, True)
    assert "빌린 학습" in capsys.readouterr().out


# ---- 2026-12-21 5차 전체 리뷰 ------------------------------------------------------------------------------------------------------


def test_a_resume_that_borrowed_val_keeps_the_run_borrowed_for_later_resumes(cfg, store, photos, lone, run, monkeypatch, capsys):
    """P2-01 — 독립 val 로 시작한 학습 → 첫 이어 학습은 val 을 빌렸다(운영 가중치를 안 바꿈) → 둘째 이어 학습의 val 이 다시 독립이어도,
    첫 이어 학습이 빌린 val 로 고른 best.pt 가 남아 있으니 운영 가중치로 올리지 않는다(전에는 시작 기록과 지금 세트만 봐서 올렸다).
    학습 폴더의 `BORROWED_MARK` 로 이어진다 — Windows·WSL 둘 다."""
    independent = then(val_borrowed=False)
    (run / RUN_DATASET).write_text(json.dumps(independent), encoding="utf-8")
    assert trainer.check_resume_record(independent, then(val_borrowed=True), run_dir=run) is True       # 첫 이어 학습 — 빌렸다
    assert (run / trainer.BORROWED_MARK).exists()
    assert trainer.check_resume_record(independent, then(val_borrowed=False), run_dir=run) is True      # 둘째 — 지금은 독립
    assert trainer.check_resume_record(independent, then(val_borrowed=False)) is False                  # 폴더를 모르면 전과 같다

    out, _ = wsl_resume(cfg, run, monkeypatch, then(val_borrowed=False))                              # WSL 의 둘째 이어 학습
    assert cfg.weights.read_bytes() == b"operating" and (out["promoted"], out["val_borrowed"]) == (False, True)
    (run / trainer.BORROWED_MARK).unlink()
    out, _ = wsl_resume(cfg, run, monkeypatch, then(val_borrowed=True))                               # WSL 이 빌리면 표식을 남긴다
    assert out["val_borrowed"] is True and (run / trainer.BORROWED_MARK).exists()
    (run / trainer.BORROWED_MARK).unlink()

    build_dataset(cfg, store)                                                    # Windows 이어 학습 — 지금 세트는 독립 val
    trainer.record_run_dataset(run, {**trainer.dataset_record(cfg.dataset), "val_borrowed": False})
    (run / trainer.BORROWED_MARK).write_text("앞 이어 학습이 빌렸다", encoding="utf-8")
    out = resume_windows(cfg, store, run, monkeypatch)
    assert cfg.weights.read_bytes() == b"operating" and (out["promoted"], out["val_borrowed"]) == (False, True)


@pytest.mark.parametrize("stray", ["desktop.ini", "Thumbs.db", "notes.txt"])
def test_a_stray_file_in_val_does_not_hide_a_borrowed_val(cfg, store, lone, stray):
    """P2-02 — val 이 모두 train 에 있으면 빌린 val 이다. 그림이 아닌 파일 하나(탐색기가 남기는 `desktop.ini`)가 val 폴더에 들면
    '모두 train 에 있다' 가 거짓이 돼 빌린 val 을 못 알아봤다. Ultralytics 가 그림으로 읽는 확장자만 센다 — Windows·WSL 둘 다."""
    build_dataset(cfg, store)
    (cfg.dataset / "images" / "val" / stray).write_text("[.ShellClassInfo]", encoding="utf-8")
    assert trainer.dataset_record(cfg.dataset)["val_borrowed"] is True
    assert load_script("dataset_fingerprint").dataset_record(cfg.dataset)["val_borrowed"] is True
    shutil.copy2(next(p for p in (cfg.dataset / "images" / "val").iterdir() if p.suffix == ".jpg"),
                 cfg.dataset / "images" / "val" / "other__0badcafe.JPG")         # train 에 없는 진짜 그림이면 빌린 것이 아니다
    assert trainer.dataset_record(cfg.dataset)["val_borrowed"] is False
    assert load_script("dataset_fingerprint").dataset_record(cfg.dataset)["val_borrowed"] is False


def test_the_picture_formats_are_the_ones_ultralytics_reads():
    from ultralytics.data.utils import IMG_FORMATS

    assert trainer._PICTURE_FORMATS == set(IMG_FORMATS) == load_script("dataset_fingerprint").PICTURE_FORMATS


def three_epochs(run: Path) -> str:
    text = "epoch,metrics/mAP50-95(B)\n1,0.1\n2,0.2\n3,0.3\n"
    (run / "results.csv").write_text(text, encoding="utf-8")
    return text


def test_a_resume_that_never_starts_keeps_the_whole_results_csv(cfg, store, photos, run, monkeypatch):
    """P3-04 — 이어 학습은 체크포인트 뒤의 results.csv 행을 자른다(같은 번호를 다시 쓰니). 전에는 체크포인트를 열기 **전에** 잘라, 열지
    못하거나 학습이 시작하다 멈추면 세 epoch 기록 가운데 하나만 남았다. 이제는 먼저 열고, 한 epoch 도 못 쓰고 멈추면 되돌린다."""
    build_dataset(cfg, store)
    trainer.record_run_dataset(run, trainer.dataset_record(cfg.dataset))
    whole = three_epochs(run)
    point = trainer.ResumePoint(ckpt=run / "weights" / "resume.pt", epoch=0, total_epochs=10, run_dir=run, kind="resume.pt")
    monkeypatch.setattr(trainer, "find_resume_point", lambda cfg: point)

    class Broken:
        def __init__(self, *_a, **_k):
            raise RuntimeError("체크포인트가 깨졌다")

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=Broken))
    with pytest.raises(RuntimeError, match="깨졌다"):
        trainer.resume_train(cfg, store)
    assert (run / "results.csv").read_text(encoding="utf-8") == whole

    class FailsAtStart(FakeModel):
        def __init__(self, *_a, **_k):
            super().__init__()

        def train(self, **_kw):
            raise RuntimeError("CUDA 를 못 잡았다")

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=FailsAtStart))
    with pytest.raises(RuntimeError, match="CUDA"):
        trainer.resume_train(cfg, store)
    assert (run / "results.csv").read_text(encoding="utf-8") == whole

    class LearnsOneEpoch(FailsAtStart):
        def train(self, **_kw):
            (run / "results.csv").write_text("epoch,metrics/mAP50-95(B)\n1,0.1\n2,0.25\n", encoding="utf-8")
            raise RuntimeError("두 번째 epoch 에서 꺼졌다")

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=LearnsOneEpoch))
    with pytest.raises(RuntimeError, match="꺼졌다"):
        trainer.resume_train(cfg, store)
    assert (run / "results.csv").read_text(encoding="utf-8").endswith("2,0.25\n")   # 새로 배운 기록은 그대로 둔다


def test_train_wsl_opens_the_checkpoint_before_trimming_and_restores_like_windows(tmp_path):
    """P3-04 의 WSL 쪽 — train_wsl.py 는 Windows 코드를 import 하지 않아 같은 일을 따로 한다. 체크포인트를 연 뒤에 자르고(글자로 본다),
    되돌리기 함수는 Windows 것과 같게 움직인다."""
    src = (ROOT / "wsl" / "train_wsl.py").read_text(encoding="utf-8")
    resume_part = src.partition("    if args.resume:")[2].partition("    else:\n        opt = ")[0]
    assert resume_part.index("model = YOLO(str(ckpt))") < resume_part.index("trim_results_csv(run_dir")
    assert "restore_results_csv(run_dir, epoch + 1)" in resume_part
    wsl_mod = load_script("train_wsl")
    for fn in (trainer.restore_results_csv, wsl_mod.restore_results_csv):
        run = tmp_path / fn.__module__
        run.mkdir()
        whole = three_epochs(run)
        trim = trainer.trim_results_csv if fn is trainer.restore_results_csv else wsl_mod.trim_results_csv
        assert trim(run, 1) == 2 and fn(run, 1) is True
        assert (run / "results.csv").read_text(encoding="utf-8") == whole
        assert trim(run, 1) == 2
        (run / "results.csv").write_text("epoch,x\n1,0.1\n2,0.5\n", encoding="utf-8")   # 그 뒤 한 epoch 을 배웠다
        assert fn(run, 1) is False and (run / "results.csv").read_text(encoding="utf-8").endswith("2,0.5\n")
