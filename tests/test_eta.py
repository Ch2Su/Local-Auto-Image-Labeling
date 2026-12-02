"""학습 중 남은 시간 어림 (eta.py — 2026-12-02, 사용자 요청 'epoch 이 일정 이상 돌 때까지 잰 다음 남은 예상 시간을 보여 주기').

시계는 가짜로 돌린다(epoch 끝마다 몇 초 지났는지 정해 준다). Windows 학습은 `trainer.attach_eta` 가 Ultralytics 콜백으로,
WSL 학습은 train_wsl.py 가 찍는 `EPOCH_DONE=k/N` 줄을 `wsl_train.epoch_marks` 가 작업 로그에서 걷어 내며 같은 시계를 돌린다.
"""

from __future__ import annotations

import threading
from datetime import datetime
from types import SimpleNamespace

import pytest

from autolabel import eta, trainer, wsl_train
from autolabel.eta import EpochClock, duration_text, finish_text, parse_mark
from autolabel.jobs import JobManager, _install_tees

LF = chr(10)
NOW = datetime(2026, 12, 2, 15, 0)


def fake_clock(spans):
    """epoch 끝마다 spans 의 다음 값(초)만큼 지난 시계 — 첫 값은 첫 epoch 끝까지(캐시·모델 올리기가 섞인 시간)."""
    t = [0.0]
    it = iter(spans)

    def clock() -> float:
        t[0] += next(it)
        return t[0]

    return EpochClock(clock=clock, now=lambda: NOW)


def run(clock: EpochClock, total: int, n: int, start: int = 1) -> list:
    return [clock.tick(e, total) for e in range(start, start + n)]


# ------------------------------------------------------------------ 어림

def test_nothing_is_estimated_until_enough_epochs_are_measured():
    """첫 epoch 끝은 기준점일 뿐이고(그때까지는 캐시가 섞인다), 그 뒤 MIN_EPOCHS 개를 재야 남은 시간이 나온다."""
    ests = run(fake_clock([300, 40, 40, 40]), total=100, n=4)
    assert [e.get("remaining_s") for e in ests[:3]] == [None, None, None]
    assert [e["measured"] for e in ests] == [0, 1, 2, 3]
    assert ests[0]["text"] == "남은 시간 재는 중 — epoch 3개 더 (epoch 1/100)"
    last = ests[3]
    assert (last["sec_per_epoch"], last["remaining_s"]) == (40, 96 * 40)        # 첫 epoch 의 300초는 들어가지 않는다
    assert last["finish_at"] == "16:04" and last["text"] == "남은 시간 약 1시간 4분 · 16:04 쯤 끝 (epoch 4/100, epoch 당 40초)"


def test_the_median_ignores_a_single_slow_epoch_and_follows_a_lasting_slowdown():
    """가끔 튀는 epoch(다른 앱이 GPU 를 쓴 때)에 흔들리지 않고, 계속 느려지면 최근 WINDOW 개를 따라간다."""
    c = fake_clock([100, 40, 40, 400, 40, 40] + [90] * 10)
    ests = run(c, total=100, n=16)
    assert ests[5]["sec_per_epoch"] == 40
    assert ests[15]["sec_per_epoch"] == 90


def test_the_final_validation_call_and_repeated_epochs_are_ignored():
    """Ultralytics 의 최종 검증은 epoch 을 하나 올려 같은 콜백을 다시 부른다(done > total) — 무시한다. 같은 epoch 이 다시
    오거나 거꾸로 가도 잴 것이 없다."""
    c = fake_clock([10, 10, 10, 10, 10, 10])
    run(c, total=3, n=3)
    assert c.tick(4, 3) is None
    assert c.tick(3, 3) is None and c.tick(2, 3) is None
    assert c.tick(0, 3) is None and c.tick("x", 3) is None and c.tick(1, 0) is None


def test_a_missed_mark_spreads_the_gap_over_the_skipped_epochs():
    c = fake_clock([5, 30, 60, 30, 30])
    out = [c.tick(e, 50) for e in (1, 2, 4, 5, 6)]                         # 3 의 표식을 놓쳤다 — 60초를 2 epoch 으로
    assert out[-1]["measured"] == 4 and out[-1]["sec_per_epoch"] == 30


def test_a_resumed_run_measures_from_where_it_starts():
    """이어하기는 중간 epoch 부터 표식이 온다 — 거기서부터 잰다."""
    ests = run(fake_clock([200, 20, 20, 20]), total=100, n=4, start=61)
    assert ests[-1]["epoch"] == 64 and ests[-1]["remaining_s"] == 36 * 20


def test_the_last_epoch_says_only_the_final_validation_is_left():
    ests = run(fake_clock([10] * 5), total=5, n=5)
    assert ests[-1]["remaining_s"] == 0 and ests[-1]["text"] == "마지막 epoch 끝 — 최종 검증·저장 중"


def test_the_log_gets_a_line_when_the_estimate_first_appears_and_every_ten_epochs():
    c = fake_clock([30] * 30)
    said = [(e["epoch"], c.announce(e)) for e in run(c, total=25, n=25)]
    lines = {epoch: line for epoch, line in said if line}
    assert sorted(lines) == [4, 10, 20]                    # 마지막(25)은 화면 칸의 '최종 검증 중' 으로 충분하다
    assert lines[4] == "[남은 시간] epoch 4/25 · epoch 당 30초(최근 3개 중앙값) · 약 11분 남음 → 15:10 쯤 끝 (최종 검증 빼고)"


@pytest.mark.parametrize("sec, text", [(0, "0초"), (44.6, "45초"), (59, "59초"), (60, "1분"), (89, "1분"), (90, "2분"),
                                       (3599, "1시간"), (3600, "1시간"), (4140, "1시간 9분"), (-5, "0초")])
def test_duration_text(sec, text):
    assert duration_text(sec) == text


def test_finish_text_names_tomorrow_and_later_days():
    late = datetime(2026, 12, 2, 23, 30)
    assert finish_text(late, 600) == "23:40"
    assert finish_text(late, 3600) == "내일 00:30"
    assert finish_text(late, 3 * 86400) == "12-05 23:30"


@pytest.mark.parametrize("line, mark", [("EPOCH_DONE=5/100", (5, 100)), ("  EPOCH_DONE=12/12 ", (12, 12)),
                                        ("EPOCH_DONE=5/", None), ("x EPOCH_DONE=5/100", None), ("EPOCH_DONE=5/100 끝", None),
                                        ("  5/100  12.1G  1.23", None)])
def test_parse_mark_takes_only_a_whole_mark_line(line, mark):
    assert parse_mark(line) == mark


# ------------------------------------------------------------------ Windows 학습 — Ultralytics 콜백

class FakeModel:
    def __init__(self) -> None:
        self.cbs: dict[str, list] = {}

    def add_callback(self, event: str, fn) -> None:
        self.cbs.setdefault(event, []).append(fn)

    def fire(self, event: str, tr) -> None:
        for fn in self.cbs.get(event, []):
            fn(tr)


def test_windows_training_reports_every_epoch_and_skips_the_final_validation_call(monkeypatch, capsys):
    t = [0.0]

    def clock() -> float:
        t[0] += 50
        return t[0]

    monkeypatch.setattr(trainer, "EpochClock", lambda: EpochClock(clock=clock, now=lambda: NOW))
    got: list[dict] = []
    model = FakeModel()
    trainer.attach_eta(model, got.append)
    for epoch in range(5):
        model.fire("on_fit_epoch_end", SimpleNamespace(epoch=epoch, epochs=5))
    model.fire("on_fit_epoch_end", SimpleNamespace(epoch=5, epochs=5))     # final_eval 이 epoch 을 올려 한 번 더
    assert [e["epoch"] for e in got] == [1, 2, 3, 4, 5]
    assert got[3]["remaining_s"] == 50 and "[남은 시간] epoch 4/5" in capsys.readouterr().out


def test_a_broken_estimate_does_not_stop_training(capsys):
    model = FakeModel()
    trainer.attach_eta(model, lambda est: 1 / 0)
    model.fire("on_fit_epoch_end", SimpleNamespace(epoch=0, epochs=5))     # 예외가 밖으로 나가면 학습이 죽는다
    assert "남은 시간을 어림하지 못했습니다" in capsys.readouterr().out


# ------------------------------------------------------------------ WSL 학습 — train_wsl.py 의 표식 줄

def train_wsl():
    import importlib.util

    from helpers import ROOT
    spec = importlib.util.spec_from_file_location("train_wsl", ROOT / "wsl" / "train_wsl.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_train_wsl_prints_a_mark_per_epoch_but_not_for_the_final_validation(capsys):
    model = FakeModel()
    train_wsl().mark_epochs(model)
    for epoch in (0, 1, 2, 3):                                            # 3 = 최종 검증의 epoch+1
        model.fire("on_fit_epoch_end", SimpleNamespace(epoch=epoch, epochs=3))
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["EPOCH_DONE=1/3", "EPOCH_DONE=2/3", "EPOCH_DONE=3/3"]
    assert [parse_mark(x) for x in lines] == [(1, 3), (2, 3), (3, 3)]     # 두 쪽의 꼴이 맞물린다


def test_wsl_marks_set_the_estimate_and_stay_out_of_the_job_log():
    """진짜 작업 관리자로 돌린다 — 표식 줄은 로그에 안 남고, 어림이 처음 나온 때 사람이 읽는 줄이 하나 남는다."""
    man = JobManager()
    out, _ = _install_tees()
    t = [0.0]

    def clock() -> float:
        t[0] += 60
        return t[0]

    def work(job) -> dict:
        job.on_line = wsl_train.epoch_marks(job, EpochClock(clock=clock, now=lambda: NOW))
        for k in range(1, 6):
            out.write(f"      {k}/10   9.1G   1.2" + LF)                    # Ultralytics 의 epoch 줄(그대로 남는다)
            out.write(f"EPOCH_DONE={k}/10" + LF)
        job.on_line = None
        out.write("EPOCH_DONE=6/10" + LF)                                  # 학습 밖에서는 그냥 줄이다
        return {}

    job = man.start("tidy", work)
    for _ in range(500):
        if job.status != "running":
            break
        threading.Event().wait(0.01)
    assert job.status == "done", job.error
    assert not any(line.startswith("EPOCH_DONE=") and line != "EPOCH_DONE=6/10" for line in job.log)
    assert [line for line in job.log if line.startswith("[남은 시간]")] == [
        "[남은 시간] epoch 4/10 · epoch 당 1분(최근 3개 중앙값) · 약 6분 남음 → 15:06 쯤 끝 (최종 검증 빼고)"]
    assert job.eta["epoch"] == 5 and job.eta["remaining_s"] == 300
    assert job.to_dict()["eta"] == job.eta


def test_a_failing_line_hook_does_not_lose_log_lines():
    man = JobManager()
    out, _ = _install_tees()

    def work(job) -> dict:
        job.on_line = lambda line: 1 / 0
        out.write("kept" + LF)
        return {}

    job = man.start("tidy", work)
    for _ in range(500):
        if job.status != "running":
            break
        threading.Event().wait(0.01)
    assert job.log == ["kept"]


def test_module_constants_match_the_doc():
    """머리말이 말하는 기본값 — 바꾸면 eta.py 머리말과 README 도 같이."""
    assert (eta.MIN_EPOCHS, eta.WINDOW, eta.ANNOUNCE_EVERY, eta.MARK) == (3, 10, 10, "EPOCH_DONE=")
