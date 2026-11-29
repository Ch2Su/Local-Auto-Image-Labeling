"""학습 쪽의 가장자리 (2026-11-29, Gemini 리뷰).

- `train.overrides` 에 data·epochs 가 적혀 있어도 이 학습의 세트·[학습] 칸의 epoch 가 앞선다(전에는 조용히 덮었다).
- 강제 종료로 반쯤 쓴 results.csv 줄이 있어도 이어하기가 자르기에서 죽지 않는다 — trainer·train_wsl.py(WSL 쪽은 Windows 코드를
  import 하지 않아 따로 있다) 둘 다.
- 주기 체크포인트를 고를 때 숫자가 없는 epoch*.pt(epoch_best.pt)가 있어도 죽지 않는다.
"""

from __future__ import annotations

import sys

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
