"""WSL 로 복사하기 — 남의 폴더를 지우지 않고, 사본이 만든 세트와 다르면 학습하지 않는가 (2026-12-18 리뷰).

- `wsl/sync_guard.py`: 복사는 대상의 images·labels·ignore 에서 원본에 없는 파일을 지운다. 우리 사본으로 알아볼 수 없는 폴더·원본과 겹치는
  폴더·링크면 아무것도 바꾸지 않고 멈춘다(전에는 개인 사진이 든 `images/` 도 묻지 않고 비웠다). 표식을 남기기 전의 사본은 모양으로 알아본다.
- `wsl_train._copy_to_wsl`: 사본을 다시 재어 다르면 `--checksum` 으로 한 번 더 복사하고, 그래도 다르면 학습을 띄우지 않는다(전에는 경고만).
- `wsl.cache`: YAML 의 `false` 는 파이썬 False 다 — train_wsl.py 가 받는 글자로 바꾸고, 모르는 값은 먼저 멈춘다.

.sh 는 돌리지 않고 글자로 본다(tests/CLAUDE.md). 실제 복사는 이 PC 의 WSL 임시 폴더로 확인했다(docs/test-history.md).
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from autolabel import trainer, wsl_train
from autolabel.config import Config
from helpers import ROOT


def load_guard():
    spec = importlib.util.spec_from_file_location("sync_guard", ROOT / "wsl" / "sync_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G = load_guard()


def a_set(root: Path, path: str | None = None) -> Path:
    """학습 세트 하나 — `path` 는 data.yaml 에 적힌 자리(없으면 그 폴더 자신: sync_dataset.sh 가 사본에 적는 값)."""
    for sub, name in (("images/train", "a__0badcafe.jpg"), ("images/val", "b__0badcafe.jpg"),
                      ("labels/train", "a__0badcafe.txt"), ("labels/val", "b__0badcafe.txt")):
        (root / sub).mkdir(parents=True, exist_ok=True)
        (root / sub / name).write_bytes(b"x")
    (root / "labels" / "train.cache").write_bytes(b"cache")               # Ultralytics 가 남긴다
    here = str(root).replace("'", "''") if path is None else path
    (root / "data.yaml").write_text(f"path: '{here}'\ntrain: images/train\nval: images/val\nnames: {{0: car}}\n", encoding="utf-8")
    return root


@pytest.fixture
def src(tmp_path) -> Path:
    return a_set(tmp_path / "dataset", "C:/projects/x/dataset")


def guard(src: Path, dst: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "wsl" / "sync_guard.py"), str(src), str(dst)], capture_output=True, text=True,
                          encoding="utf-8", timeout=60, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def test_a_new_folder_is_marked_and_accepted_again(src, tmp_path):
    dst = tmp_path / "it's a copy"
    assert guard(src, dst).returncode == 0
    assert (dst / G.MARKER).is_file()
    a_set(dst)
    (dst / "images" / "train" / "put by hand.jpg").write_bytes(b"x")       # 표식이 있으면 모양은 보지 않는다
    assert guard(src, dst).returncode == 0


def test_somebody_elses_folder_is_left_alone(src, tmp_path):
    dst = tmp_path / "photos"
    (dst / "images" / "holiday").mkdir(parents=True)
    (dst / "images" / "holiday" / "family.jpg").write_bytes(b"mine")
    r = guard(src, dst)
    assert r.returncode == 1 and "family.jpg" in r.stdout and "복사하지 않았습니다" in r.stdout
    assert [p.name for p in dst.rglob("*") if p.is_file()] == ["family.jpg"]          # 표식도 남기지 않는다
    # 다른 프로그램의 YOLO 세트 — 이름이 세트의 꼴이 아니다
    other = a_set(tmp_path / "coco")
    (other / "images" / "train" / "000000000139.jpg").write_bytes(b"x")
    assert "000000000139.jpg" in G.problem(src, other)
    # images·labels 가 없는 폴더(홈 등)
    home = tmp_path / "home"
    (home / "work").mkdir(parents=True)
    assert "work" in G.problem(src, home)


def test_copies_from_before_the_marker_are_still_ours(src, tmp_path):
    ours = a_set(tmp_path / "it's #1")
    (ours / "dataset_fingerprint.json").write_text("{}", encoding="utf-8")
    (ours / "data_test_own.yaml").write_text("path: x\n", encoding="utf-8")            # 사람이 옆에 둔 파일 — 복사가 건드리지 않는다
    assert G.problem(src, ours) is None
    # data.yaml 이 다른 자리를 가리킨다 — 다른 프로젝트의 세트(Windows 쪽 세트 포함)
    assert "path" in G.problem(src, a_set(tmp_path / "other project", "C:/projects/y/dataset"))
    # 복사하다 멈춘 사본(아직 data.yaml 이 없다)은 받고, 거기에 다른 것이 섞였으면 안 받는다
    half = a_set(tmp_path / "half")
    (half / "data.yaml").unlink()
    assert G.problem(src, half) is None
    (half / "notes.docx").write_bytes(b"x")
    assert "notes.docx" in G.problem(src, half)


def test_the_source_and_the_copy_may_not_overlap(src, tmp_path):
    for dst in (src, src / "images", src / "new", tmp_path):
        assert "안입니다" in G.problem(src, dst), dst
    assert G.problem(src, tmp_path / "dataset2") is None                     # 이름이 앞부분만 같은 옆 폴더는 겹친 것이 아니다


def test_the_sync_script_asks_before_it_changes_anything():
    lines = [s.strip() for s in (ROOT / "wsl" / "sync_dataset.sh").read_text(encoding="utf-8").splitlines()
             if s.strip() and not s.strip().startswith("#")]
    ask = next(k for k, s in enumerate(lines) if s.startswith('python3 "$REPO/wsl/sync_guard.py" "$SRC" "$DST"'))
    assert lines.index("set -euo pipefail") < ask
    change = [k for k, s in enumerate(lines) if s.startswith(("rm ", "rsync ", "cp ", "mv ", "mkdir ", "find "))]
    assert min(change) > ask
    assert all('${CHECK:+"$CHECK"}' in s for s in lines if s.startswith("rsync "))
    assert (ROOT / "wsl" / "sync_dataset.sh").read_bytes().count(b"\r") == 0
    assert G.STEM.pattern == trainer._SET_STEM.pattern and set(G.SYNCED) == set(trainer._SET_DIRS)
    assert set(G.CACHE_SUFFIXES) == set(trainer._CACHE_SUFFIXES)


# ---- 사본이 만든 세트와 다르면 ---------------------------------------------------------------------------------------------------


class Wsl:
    """흉내 낸 WSL — 복사 명령마다 사본의 지문을 하나씩 내놓는다."""

    def __init__(self, cfg, monkeypatch, fingerprints: list[str]):
        self.copies, self.trained = [], 0
        s = SimpleNamespace(distro="T", python="py", project="/runs", dataset="/data", name="n", workers=1, cache="ram",
                            stop_file=cfg.dataset.parent / "STOP", cmd=lambda *a: list(a), unc=lambda p: Path(str(cfg.dataset.parent) + p))
        monkeypatch.setattr(wsl_train, "check", lambda cfg: (True, ""))
        monkeypatch.setattr(wsl_train, "to_linux", lambda p: Path(p).as_posix())
        monkeypatch.setattr(wsl_train.WslSettings, "from_cfg", classmethod(lambda cls, cfg: s))
        monkeypatch.setattr(wsl_train, "train_cmd", lambda cfg, s: ["train"])
        monkeypatch.setattr(wsl_train, "build_dataset",
                            lambda cfg, store: SimpleNamespace(summary=lambda: "요약", val_borrowed=False))
        monkeypatch.setattr(wsl_train, "dataset_record", lambda root: {"fingerprint": "made", "names": ["car"], "val_borrowed": False})
        monkeypatch.setattr(wsl_train, "wsl_dataset_record", lambda s, save=False: {
            "fingerprint": fingerprints[len(self.copies) - 1], "names": ["car"], "val_borrowed": False})
        monkeypatch.setattr(wsl_train, "promote_if_finished", lambda *a, **k: {})
        monkeypatch.setattr(wsl_train, "_read_metrics", lambda run_dir: {})

        def stream(cmd, job, on_cancel=None, keep_cancel=None):
            if cmd[0] == "bash":
                self.copies.append(cmd[4:])
                return 0, "", False
            self.trained += 1
            return 0, "RESULT_DIR=/runs/n\nSTOPPED=0\n", False

        monkeypatch.setattr(wsl_train, "_stream", stream)
        self.run = lambda: wsl_train.train(cfg, None, SimpleNamespace(cancel_requested=False))


def test_a_copy_that_stays_different_never_trains(cfg, monkeypatch, capsys):
    wsl = Wsl(cfg, monkeypatch, ["half", "half"])
    with pytest.raises(RuntimeError, match="학습하지 않습니다"):
        wsl.run()
    assert wsl.trained == 0 and wsl.copies == [[], ["--checksum"]]           # 내용까지 견주며 한 번만 더


def test_a_copy_fixed_by_the_second_try_trains(cfg, monkeypatch, capsys):
    wsl = Wsl(cfg, monkeypatch, ["half", "made"])
    assert wsl.run()["where"] == "wsl"
    assert wsl.trained == 1 and len(wsl.copies) == 2
    assert "한 번 더 복사합니다" in capsys.readouterr().out
    wsl = Wsl(cfg, monkeypatch, ["made"])                                    # 같으면 한 번만
    wsl.run()
    assert wsl.trained == 1 and wsl.copies == [[]]


# ---- wsl.cache ---------------------------------------------------------------------------------------------------------------


def test_cache_setting_becomes_what_the_training_script_takes(tmp_path):
    sys.path.insert(0, str(ROOT / "wsl"))
    import train_wsl

    def cache(text: str) -> str:
        f = tmp_path / "c.yaml"
        f.write_text(f"wsl: {{python: /py, project: /runs, dataset: /data, {text}}}\n", encoding="utf-8")
        return wsl_train.WslSettings.from_cfg(Config.load(f)).cache

    want = {"cache: false": "false", "cache: False": "false", "cache: 'false'": "false", "cache: off": "false", "cache: true": "ram",
            "cache: ram": "ram", "cache: ' Disk '": "disk", "cache: ": "ram", "workers: 2": "ram"}
    assert {k: cache(k) for k in want} == want
    source = Path(train_wsl.__file__).read_text(encoding="utf-8")
    assert 'p.add_argument("--cache", default="ram", choices=["ram", "disk", "false"])' in source      # 받는 쪽
    for bad in ("cache: gpu", "cache: 1", "cache: [ram]"):
        with pytest.raises(RuntimeError, match="wsl.cache"):
            cache(bad)
