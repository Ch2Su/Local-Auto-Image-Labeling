"""작업 큐의 로그 (jobs.py) — 진행 표시줄과 사람에게 알리는 줄 (2026-11-27, Gemini 리뷰 묶음 7).

tqdm 진행 표시줄은 같은 줄을 덮어쓰며 갱신하고, 작업 로그도 그 줄을 덮어쓴다(`sink`). 그런데 중단 버튼이 넣는
`[중단 요청]` 줄도 그냥 마지막 줄이어서, 진행 표시줄이 도는 중에 누르면 바로 다음 갱신이 그 줄을 지웠다.

작업은 진짜 `JobManager` 로 돌리고(GPU 를 안 쓰는 종류), 작업 함수가 정해 둔 조각을 차례로 낸다 — 조각 사이에 중단을
누르는 것도 작업 스레드가 한다(순서가 정해진다).
"""

from __future__ import annotations

import threading

from autolabel.jobs import JobManager, _install_tees

NOTICE = "[중단 요청] 진행 중인 단계를 마치는 대로 종료합니다..."
CR, LF = chr(13), chr(10)       # 줄 되돌리기·줄바꿈 — 글자로 적지 않는다(루트 CLAUDE.md 함정 6)


def bar(text: str) -> str:
    """tqdm 이 내는 꼴 — 줄 앞에 CR 을 붙여 같은 줄을 다시 쓴다(그래서 한 조각은 다음 조각이 올 때 로그에 들어간다)."""
    return CR + text


def wait(job) -> None:
    for _ in range(500):
        if job.status != "running":
            return
        threading.Event().wait(0.01)


def run_job(steps) -> list[str]:
    """steps = 조각(글자)이나 호출할 것(관리자·job 을 받는다)의 목록 — 작업 스레드가 차례로 낸다. 끝난 뒤의 로그."""
    man = JobManager()
    out, _ = _install_tees()

    def work(job) -> dict:
        for step in steps:
            if callable(step):
                step(man, job)
            else:
                out.write(step)         # 작업이 print 한 것과 같다 — pytest 가 테스트마다 sys.stdout 을 갈아서 직접 쓴다
        return {}

    job = man.start("train", work)          # 중단을 받는 종류(jobs.STOPPABLE) — 아래 cancel 이 그 안내를 남긴다
    wait(job)
    assert job.status == "done", job.error
    return list(job.log)


def cancel(man, job) -> None:
    assert man.cancel(job.id) is True


def test_a_progress_bar_keeps_overwriting_one_line():
    log = run_job(["start" + LF, bar(" 10%|#"), bar(" 50%|##"), bar("100%|###"), LF + "finished" + LF])
    assert log == ["start", "100%|###", "finished"]


def test_the_cancel_notice_survives_the_next_progress_update():
    """진행 표시줄이 도는 중에 중단을 눌러도 안내 줄이 남는다 — 그 뒤의 진행 표시줄은 새 줄에서 이어 간다.
    고치기 전에는 안내 줄이 마지막 줄이라 바로 다음 갱신(20%)이 그 줄을 덮어썼다."""
    log = run_job(["start" + LF, bar(" 10%|#"), bar(" 20%|#"), cancel, bar(" 50%|##"), bar("100%|###"),
                   LF + "stopped" + LF])
    assert log == ["start", " 10%|#", NOTICE, "100%|###", "stopped"]


def test_the_cancel_notice_after_a_full_line_is_kept_too():
    log = run_job(["start" + LF, cancel, "next" + LF, bar(" 10%|#"), bar(" 20%|#"), LF])
    assert log == ["start", NOTICE, "next", " 20%|#"]


def test_cancel_reports_the_flag_and_refuses_finished_jobs():
    man = JobManager()
    seen: list[bool] = []

    def work(job) -> dict:
        assert man.cancel(job.id) is True
        seen.append(job.cancel_requested)
        return {}

    job = man.start("train", work)
    wait(job)
    assert seen == [True] and man.cancel(job.id) is False and man.cancel(999) is False
    assert job.log.count(NOTICE) == 1


def test_only_trainings_take_a_stop_request():
    """2026-12-21 5차 전체 리뷰 P2-08 — 중단을 보는 작업은 학습·이어 학습(Windows·WSL)뿐이다. 다른 작업(자동 라벨링·정리 등)의 중단을
    받아 '중단 요청' 을 로그에 남기고 200 으로 답하면 아무 일도 없이 끝까지 돌았다 — 이제 거절한다(서버는 409, test_server 쪽)."""
    import autolabel.jobs as jobs_mod

    assert jobs_mod.STOPPABLE == {"train", "resume", "train_wsl", "resume_wsl"}
    man = JobManager()
    got: list = []

    def work(job) -> dict:
        got.append((man.cancel(job.id), job.cancel_requested))
        return {}

    job = man.start("predict", work)
    wait(job)
    assert got == [(False, False)] and NOTICE not in job.log


def test_job_numbers_do_not_restart_when_the_server_restarts(monkeypatch):
    """P2-09 — 작업·대기열 번호가 서버를 켤 때마다 1 부터라, 다시 켠 뒤 옛 탭이 지켜보던 번호가 새 서버의 다른 작업을 가리켰다(로그·
    [중단]·대기열 취소가 엉뚱한 작업에). 이제 켠 때(ms)에서 시작해 앞 서버가 쓴 번호보다 크다."""
    import autolabel.jobs as jobs_mod

    from types import SimpleNamespace

    clock = iter([1_766_300_000.000, 1_766_300_000.002, 1_766_300_060.0, 1_766_300_060.0])
    # jobs 모듈의 time 만 갈아 낀다(전역 time.time 을 갈면 다른 스레드의 시계까지 이 목록을 먹는다)
    monkeypatch.setattr(jobs_mod, "time", SimpleNamespace(time=lambda: next(clock)))
    old = JobManager()                                    # 앞 서버
    first = old.start("predict", lambda j: {})
    wait(first)
    second = old.start("predict", lambda j: {})
    wait(second)
    new = JobManager()                                    # 1분 뒤 다시 켠 서버
    fresh = new.start("predict", lambda j: {})
    wait(fresh)
    assert first.id >= 1_766_300_000_000 and second.id == first.id + 1
    assert fresh.id > second.id and new.get(first.id) is None and new.get(second.id) is None
    assert new._next_qid > old._next_qid


def test_idle_refuses_while_a_job_runs_and_holds_new_jobs_back():
    """JobManager.idle (2026-11-29, Gemini 리뷰 #11) — 도는 작업이 있으면 JobBusy(그 종류), 없으면 들어가고 그 안에 있는 동안 새 작업은
    기다린다(시작 모델을 바꾸는 사이 자동 라벨링이 옛 가중치·새 class_map 을 섞어 읽지 않게)."""
    import pytest

    from autolabel.jobs import JobBusy

    man = JobManager()
    gate = threading.Event()
    job = man.start("predict", lambda j: gate.wait(5) and {})
    with pytest.raises(JobBusy, match="predict"):
        with man.idle():
            pass
    gate.set()
    wait(job)
    started = []
    with man.idle():
        t = threading.Thread(target=lambda: started.append(man.start("scan", lambda j: {})))
        t.start()
        t.join(0.3)
        assert not started                                              # 바꾸는 동안은 시작하지 못하고 기다린다
    t.join(5)
    assert started and started[0].kind == "scan"
    wait(started[0])


def test_a_job_reports_done_only_after_it_released_the_gpu_and_systemexit_ends_it(monkeypatch):
    """작업 상태는 맨 끝에 바꾼다 (2026-11-29, Gemini 리뷰) — GPU 를 내준 뒤라야 'done' 을 본 쪽이 곧바로 다음 GPU 작업을 건다(전에는
    done 을 먼저 적어 409 가 날 수 있었다). SystemExit 로 끝난 작업도 error 로 끝나 busy 가 풀린다(전에는 running 으로 남았다)."""
    from autolabel import jobs as jobs_mod

    seen = []
    real = jobs_mod._release_gpu
    man = JobManager()
    monkeypatch.setattr(jobs_mod, "_release_gpu", lambda: (seen.append(man.current().status), real())[1])
    job = man.start("predict", lambda j: {"ok": 1})
    wait(job)
    assert seen == ["running"] and job.status == "done" and job.result == {"ok": 1}
    seen.clear()

    def bail(j):
        raise SystemExit("[중단] 도구가 멈췄다")

    job = man.start("predict", bail)
    wait(job)
    assert job.status == "error" and "SystemExit" in job.error and not man.busy and seen == ["running"]


def test_the_tee_survives_a_missing_console():
    """콘솔 없이 띄운 경우(sys.stdout 이 None — pythonw·--noconsole) print(flush=True) 가 죽지 않는다."""
    from autolabel.jobs import _ThreadTee

    tee = _ThreadTee(None)
    assert tee.write("x\n") == 2
    tee.flush()


def test_only_the_latest_finished_jobs_are_remembered(monkeypatch):
    """2026-12-18 2차 리뷰 P3-03 — 끝난 작업(로그를 든 채)을 서버가 켜져 있는 내내 모두 기억했다. 이제 새것부터 `KEEP_JOBS` 개만 남긴다.
    지금 작업은 세지 않고 남기며 번호는 계속 이어진다."""
    import autolabel.jobs as jobs_mod

    monkeypatch.setattr(jobs_mod, "KEEP_JOBS", 3)
    man = JobManager()
    done = []
    for _ in range(5):
        job = man.start("tidy", lambda job: {"ok": True})
        wait(job)
        done.append(job)
    assert [man.get(j.id) is not None for j in done] == [False, False, True, True, True]
    hold = threading.Event()
    running = man.start("tidy", lambda job: hold.wait(10) and {})
    try:
        assert running.id == done[-1].id + 1 and man.get(running.id) is running
        assert [man.get(j.id) is not None for j in done] == [False, False, False, True, True]
    finally:
        hold.set()
        wait(running)
