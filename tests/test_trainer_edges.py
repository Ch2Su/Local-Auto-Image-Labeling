"""학습 쪽의 가장자리 (2026-11-29, Gemini 리뷰).

- `train.overrides` 에 data·epochs 가 적혀 있어도 이 학습의 세트·[학습] 칸의 epoch 가 앞선다(전에는 조용히 덮었다).
- 강제 종료로 반쯤 쓴 results.csv 줄이 있어도 이어하기가 자르기에서 죽지 않는다 — trainer·train_wsl.py(WSL 쪽은 Windows 코드를
  import 하지 않아 따로 있다) 둘 다.
- 주기 체크포인트를 고를 때 숫자가 없는 epoch*.pt(epoch_best.pt)가 있어도 죽지 않는다.
- (2026-12-12 리뷰) 이어하기는 학습이 쓰는 폴더(train.overrides.project)에서 찾고, overrides 의 resume 은 새 학습에 넘기지 않으며,
  train_wsl.py 는 '무시했습니다' 라고 알린 키(resume)를 정말로 뺀다.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from autolabel import trainer
from helpers import ROOT

sys.path.insert(0, str(ROOT / "wsl"))
import train_wsl  # noqa: E402


def test_overrides_never_replace_this_runs_dataset_or_epochs(cfg):
    cfg.raw["train"]["overrides"] = {"data": "elsewhere.yaml", "epochs": 3, "dfl": 1.5}
    args = trainer.train_args(cfg, "this.yaml", epochs=40)
    assert (args["data"], args["epochs"], args["dfl"]) == ("this.yaml", 40, 1.5)
    assert trainer.train_args(cfg, "this.yaml")["epochs"] == 3          # [학습] 칸이 비면 overrides 가 정한다


def test_a_half_written_results_line_does_not_stop_resuming(tmp_path):
    for trim in (trainer.trim_results_csv, train_wsl.trim_results_csv):
        run = tmp_path / trim.__module__
        run.mkdir()
        (run / "results.csv").write_text("epoch,loss\n1,0.5\n2,0.4\n3,0.3\n,0.2\n", encoding="utf-8")
        assert trim(run, 2) == 2
        assert (run / "results.csv").read_text(encoding="utf-8") == "epoch,loss\n1,0.5\n2,0.4\n"


def test_periodic_checkpoints_without_a_number_are_ignored(tmp_path, monkeypatch):
    w = tmp_path / "run" / "weights"
    w.mkdir(parents=True)
    for name in ("epoch3.pt", "epoch_best.pt", "epoch10.pt"):
        (w / name).write_bytes(b"x")
    monkeypatch.setattr(trainer, "_read_ckpt_meta", lambda p: (int(p.stem[5:]), 100, None) if p.stem[5:].isdigit() else None)
    point = trainer.resume_point_in(tmp_path / "run")
    assert point is not None and point.ckpt.name == "epoch10.pt"


def test_a_checkpoint_with_odd_fields_is_skipped_not_fatal(tmp_path, monkeypatch):
    """체크포인트의 epoch·epochs 칸이 숫자가 아니면(None·글자) 그 파일만 건너뛴다 (2026-12-19 3차 리뷰 P3-02) — 전에는 int() 의
    TypeError·ValueError 가 이어하기 찾기 전체를 멈췄다. 그 옆의 멀쩡한 주기 체크포인트로 내려간다."""
    import types

    w = tmp_path / "run" / "weights"
    w.mkdir(parents=True)
    ckpts = {
        "resume.pt": {"epoch": None, "optimizer": {}, "train_args": {"epochs": 10}},
        "last.pt": {"epoch": 3, "optimizer": {}, "train_args": {"epochs": "많이"}},
        "epoch5.pt": {"epoch": 5, "optimizer": {}, "train_args": ["not", "a", "dict"]},
        "epoch2.pt": {"epoch": 2, "optimizer": {}, "train_args": {"epochs": 10, "data": "d.yaml"}},
    }
    for name in ckpts:
        (w / name).write_bytes(b"x")
    patches = types.ModuleType("ultralytics.utils.patches")
    patches.torch_load = lambda path, map_location=None: ckpts[Path(path).name]
    monkeypatch.setitem(sys.modules, "ultralytics.utils.patches", patches)
    point = trainer.resume_point_in(tmp_path / "run")
    assert point is not None and (point.ckpt.name, point.epoch, point.data) == ("epoch2.pt", 2, "d.yaml")
    ckpts["last.pt"] = {"epoch": "끝"}
    assert trainer._ckpt_finished(w / "last.pt") is False


def test_wsl_also_skips_a_checkpoint_with_odd_fields(tmp_path, monkeypatch):
    """WSL `train_wsl.ckpt_meta` 도 칸이 숫자가 아닌 체크포인트는 그 파일만 건너뛴다 — 3차 리뷰 P3-02 를 Windows 에만 고쳐, WSL 이어
    학습은 깨진 resume.pt 하나로 traceback 이 났다(4차 리뷰 — '고치면 둘 다' 짝). 옆의 멀쩡한 last.pt 로 간다."""
    import types

    w = tmp_path / "run" / "weights"
    w.mkdir(parents=True)
    ckpts = {"resume.pt": {"epoch": "끝", "optimizer": {}, "train_args": {"epochs": 10}},
             "last.pt": {"epoch": 4, "optimizer": {}, "train_args": {"epochs": 10}}}
    for name in ckpts:
        (w / name).write_bytes(b"x")
    fake = types.ModuleType("torch")
    fake.load = lambda path, map_location=None, weights_only=None: ckpts[Path(path).name]
    monkeypatch.setitem(sys.modules, "torch", fake)
    assert train_wsl.find_resume(tmp_path / "run") == (w / "last.pt", 4, 10)
    for odd in ({"epoch": None, "optimizer": {}}, {"epoch": 3, "optimizer": {}, "train_args": {"epochs": "많이"}},
                {"epoch": 3, "optimizer": {}, "train_args": ["not", "a", "dict"]}, {"epoch": float("inf"), "optimizer": {}}):
        ckpts["last.pt"] = odd
        assert train_wsl.ckpt_meta(w / "last.pt") is None, odd
    ckpts["last.pt"] = {"epoch": 9, "optimizer": {}, "train_args": {"epochs": 10}}     # 끝까지 간 학습은 그대로 None
    assert train_wsl.ckpt_meta(w / "last.pt") is None


def test_resume_looks_where_training_writes(cfg, tmp_path, monkeypatch):
    """train.overrides.project 를 바꾸면 학습은 그 폴더에 쓰는데 이어하기는 늘 runs/ 를 뒤져 못 찾았다."""
    from autolabel import config as _config

    monkeypatch.setattr(_config, "ROOT", tmp_path)
    cfg.raw["train"]["overrides"] = {"project": "runs_cmp"}
    run = tmp_path / "runs_cmp" / "train"
    (run / "weights").mkdir(parents=True)
    (tmp_path / "runs" / "other" / "weights").mkdir(parents=True)
    monkeypatch.setattr(trainer, "resume_point_in", lambda d: ("point", d))
    monkeypatch.setattr(trainer, "uses_dataset", lambda point, want: True)
    assert trainer.train_args(cfg, "this.yaml")["project"] == str(tmp_path / "runs_cmp")
    assert trainer.find_resume_point(cfg) == ("point", run)
    cfg.raw["train"]["overrides"] = {}
    assert trainer.find_resume_point(cfg) == ("point", tmp_path / "runs" / "other")      # 적지 않으면 예전처럼 runs/


def test_wsl_dataset_paths_differ_by_case(tmp_path):
    """`~/datasets/Fire` 와 `~/datasets/fire` 는 리눅스에서 다른 세트다 — 전에는 Windows 규칙으로 접어 다른 프로젝트의 학습을 이어 하고 그
    결과를 이쪽 운영 가중치로 올릴 수 있었다(2026-12-18 리뷰). Windows 꼴(드라이브·네트워크)은 어느 OS 에서 돌든 접는다."""
    def same(a, b) -> bool:
        point = trainer.ResumePoint(ckpt=tmp_path / "x.pt", epoch=1, total_epochs=9, run_dir=tmp_path, kind="last.pt", data=a)
        return trainer.uses_dataset(point, b)

    assert same("/home/u/datasets/fire/data.yaml", "/home/u/datasets/fire/data.yaml")
    assert not same("/home/u/datasets/Fire/data.yaml", "/home/u/datasets/fire/data.yaml")
    assert same(r"E:\Work\Dataset\data.yaml", "e:/work/dataset/data.yaml")
    assert same(r"\\Server\share\data.yaml", "//server/share/data.yaml")
    assert not same("", "/home/u/datasets/fire/data.yaml")
    here = tmp_path / "Data" / "data.yaml"
    assert same(str(here), here)                                        # 부르는 쪽은 Path 로도 준다


def test_resume_in_overrides_never_reaches_a_new_training(cfg):
    """참이면 Ultralytics 가 실행 폴더의 가장 최근 last.pt 를 찾아 엉뚱한 학습을 잇는다 — 멈추고 알린다. 거짓은 조용히 뺀다."""
    from autolabel.wsl_train import hyp_tokens

    cfg.raw["train"]["overrides"] = {"resume": True}
    with pytest.raises(RuntimeError, match="resume"):
        trainer.train_args(cfg, "this.yaml")
    cfg.raw["train"]["overrides"] = {"resume": False, "dfl": 1.5}
    assert "resume" not in trainer.train_args(cfg, "this.yaml")
    assert not any(t.startswith("resume=") for t in hyp_tokens(cfg))


def test_train_wsl_really_drops_the_keys_it_says_it_ignores(monkeypatch):
    """`--hyp resume=…` 는 '무시했습니다' 라고 알리고도 model.train 에 그대로 갔다(아래에서 덮는 다른 고정 키와 달리)."""
    from pathlib import Path

    monkeypatch.setattr(sys, "argv", ["train_wsl.py", "--bare", "--cache", "false",
                                      "--hyp", "resume=True", "cache=disk", "lr0=0.01"])
    kw, ignored = train_wsl.build_kwargs(train_wsl.parse_args(), Path("d.yaml"), Path("p"))
    assert ignored == ["cache", "resume"]
    assert "resume" not in kw and kw["cache"] is False and kw["lr0"] == 0.01


def test_same_file_compares_contents(tmp_path):
    """운영 가중치를 바꿀지 볼 때의 '같은 파일' — 통째로 읽어 해시하던 것을 조각 비교로 바꿨다(2026-12-12 리뷰). 같은 크기의 다른
    내용, 다른 크기, 같은 내용."""
    a, b, c, d = (tmp_path / n for n in "abcd")
    a.write_bytes(b"x" * 100_000)
    b.write_bytes(b"x" * 99_999 + b"y")
    c.write_bytes(b"x" * 10)
    d.write_bytes(b"x" * 100_000)
    assert trainer._same_file(a, d) and not trainer._same_file(a, b) and not trainer._same_file(a, c)
