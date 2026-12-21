"""작업 대기열 (jobs.py 머리말, 2026-12-07 사용자 요청) — 작업 배치의 자동 라벨링을 여러 개 눌러 두면 차례로 돈다.

지키는 것:

- 작업이 도는 동안 건 배치 자동 라벨링은 **거절되지 않고 대기열 끝에 선다**. 같은 배치(key)가 이미 돌거나 서 있으면 다시 넣지 않는다.
- 앞 작업이 **어떻게 끝나든**(성공·실패·중단 요청) 다음 항목이 저절로 시작하고, 건 차례대로 돈다.
- 끝나는 작업이 GPU 를 놓은 뒤 상태를 적기 전에 들어온 요청도 서서 기다리다 시작한다(꺼내는 쪽과 같은 잠금 — 그 틈에 선 항목을 아무도
  꺼내지 않던 길이 없다).
- 대기 항목은 시작하기 전에 뺄 수 있다. 다른 프로젝트가 GPU 를 쓰는 동안 선 것은 그 작업이 끝나면 시작한다.
- 서버: `POST /api/jobs/predict {work_batch}` 의 답(시작·대기·이미 돎·이미 섬), `/api/state`·`/api/jobs/{id}` 의 `queue`,
  `DELETE /api/job-queue/{id}`. 배치 없는 자동 라벨링(위쪽 메뉴·영상 캡처 도구)은 그대로 409.

경합은 작업 함수가 Event 로 멈춰 있는 사이에 다음 요청을 보내 정해진 순서로 만든다(tests/CLAUDE.md).
"""

from __future__ import annotations

import json
import threading

import pytest

from autolabel import jobs as jobs_mod
from autolabel.jobs import JobManager
from helpers import WEB, box, run_node
from test_js_parity import find_node, js_const_lines, js_function
from test_workbatch import client, wait_job  # noqa: F401 — client 는 픽스처

assert client


def settle(man: JobManager, timeout: float = 10.0) -> None:
    """대기열이 비고 도는 작업이 없을 때까지 기다린다."""
    for _ in range(int(timeout / 0.01)):
        if not man.busy and not man.queue():
            return
        threading.Event().wait(0.01)
    raise AssertionError(f"작업이 끝나지 않았습니다: 지금 {man.current()}, 대기열 {man.queue()}")


@pytest.fixture(autouse=True)
def gpu_free():
    """앞 테스트가 GPU 자리를 쥔 채 실패해도 다음 테스트가 그 때문에 깨지지 않게."""
    yield
    jobs_mod._release_gpu()


def gated(order: list, name: str, gate: threading.Event | None = None, fail: bool = False):
    def work(job) -> dict:
        order.append(name)
        if gate is not None:
            assert gate.wait(10), "풀어 주지 않았다"
        if fail:
            raise RuntimeError(f"{name} 실패")
        return {"name": name}
    return work


# ================================================================= JobManager

def test_jobs_wait_in_line_and_run_one_after_another_in_order():
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    how, first = man.submit("predict", gated(order, "a", gate), key="predict:1", work_batch=1)
    assert how == "started" and first.work_batch == 1
    assert man.submit("predict", gated(order, "b"), key="predict:2", work_batch=2)[0] == "queued"
    how, c = man.submit("predict", gated(order, "c"), key="predict:3", work_batch=3)
    assert how == "queued" and c.to_dict(2)["position"] == 2
    # 같은 배치는 다시 넣지 않는다 — 서 있으면 그 항목, 돌면 그 작업
    how, again = man.submit("predict", gated(order, "b again"), key="predict:2", work_batch=2)
    assert how == "waiting" and again.work_batch == 2
    how, running = man.submit("predict", gated(order, "a again"), key="predict:1", work_batch=1)
    assert how == "running" and running is first
    assert [(q["work_batch"], q["position"]) for q in man.queue()] == [(2, 1), (3, 2)]
    gate.set()
    settle(man)
    assert order == ["a", "b", "c"]
    last = man.current()
    assert last.work_batch == 3 and last.status == "done" and last.log[0].startswith("[대기열]")


def test_the_next_job_starts_after_a_failure_and_after_a_stop_request():
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    how, first = man.submit("predict", gated(order, "fails", gate, fail=True), key="predict:1")
    man.submit("predict", gated(order, "stopped", gate), key="predict:2")
    man.submit("predict", gated(order, "after"), key="predict:3")
    gate.set()
    for _ in range(1000):                    # 둘째가 시작하면 중단을 누른다(학습의 중단 버튼과 같은 플래그)
        cur = man.current()
        if cur is not first and cur.key == "predict:2":
            man.cancel(cur.id)
            break
        threading.Event().wait(0.01)
    settle(man)
    assert order == ["fails", "stopped", "after"]
    assert first.status == "error" and "fails 실패" in first.error


def test_a_queued_job_can_be_taken_out_before_it_starts():
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    man.submit("predict", gated(order, "a", gate), key="predict:1")
    _, b = man.submit("predict", gated(order, "b"), key="predict:2")
    man.submit("predict", gated(order, "c"), key="predict:3")
    assert man.unqueue(b.id) is b and man.unqueue(b.id) is None and man.unqueue(999) is None
    assert [q["position"] for q in man.queue()] == [1]
    gate.set()
    settle(man)
    assert order == ["a", "c"]


def test_a_request_that_arrives_while_the_job_is_ending_still_runs(monkeypatch):
    """끝나는 작업이 GPU 를 놓고 상태를 적기 전에 들어온 요청 — 아직 도는 것으로 보고 서는데, 그 항목도 꺼내져 시작해야 한다.
    꺼내기와 상태 적기를 다른 때에 하면 이 틈에 선 항목을 아무도 꺼내지 않아 영영 서 있었다."""
    man = JobManager()
    order: list[str] = []
    late: list[tuple] = []
    real = jobs_mod._release_gpu

    def release_then_submit():
        real()
        if not late:
            late.append(man.submit("predict", gated(order, "late"), key="predict:2"))

    monkeypatch.setattr(jobs_mod, "_release_gpu", release_then_submit)
    man.submit("predict", gated(order, "first"), key="predict:1")
    settle(man)
    assert late[0][0] == "queued" and order == ["first", "late"]


def test_plain_start_still_refuses_and_queued_jobs_wait_behind_it():
    """start(학습·위쪽 메뉴의 전체 자동 라벨링)는 그대로 '돌면 거절' — 서 있는 항목은 그 작업이 끝날 때까지 기다린다."""
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    man.start("train", gated(order, "train", gate))
    with pytest.raises(RuntimeError, match="train"):
        man.start("predict", gated(order, "x"))
    assert man.submit("predict", gated(order, "batch"), key="predict:1")[0] == "queued"
    threading.Event().wait(0.1)
    assert order == ["train"]                # 학습이 도는 동안은 시작하지 않는다
    gate.set()
    settle(man)
    assert order == ["train", "batch"]


def test_a_job_queued_behind_another_projects_gpu_job_starts_when_that_ends():
    """GPU 작업은 프로젝트를 가로질러 하나 — 다른 프로젝트가 쓰는 동안 이 프로젝트에 선 것은 그 작업이 끝나면 시작한다."""
    other, mine = JobManager("다른"), JobManager("이")
    order: list[str] = []
    gate = threading.Event()
    other.start("train", gated(order, "other train", gate))
    assert not mine.busy
    assert mine.submit("predict", gated(order, "mine"), key="predict:1")[0] == "queued"
    threading.Event().wait(0.1)
    assert order == ["other train"] and len(mine.queue()) == 1
    gate.set()
    settle(other)
    settle(mine)
    assert order == ["other train", "mine"]


def test_a_non_gpu_job_in_this_project_holds_the_queue_too():
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    man.start("scan", gated(order, "scan", gate))
    assert man.submit("predict", gated(order, "batch"), key="predict:1")[0] == "queued"
    gate.set()
    settle(man)
    assert order == ["scan", "batch"]


# ================================================================= 서버

class GatedLabeler:
    """자동 라벨링 대역 — 모델을 올리지 않고, 돌린 배치를 적고, `gate` 가 풀릴 때까지 멈춰 있다(서버는 제 Store 를 열어 클래스에 건다)."""

    ran: list = []
    gate = threading.Event()

    def __init__(self, cfg, store):
        pass

    def run(self, ids=None, *, statuses=None, work_batch=None, progress=None, tiles=False):
        from autolabel.predictor import PredictReport

        GatedLabeler.ran.append(work_batch)
        assert GatedLabeler.gate.wait(10), "풀어 주지 않았다"
        return PredictReport(processed=0)


def test_the_server_queues_batch_auto_labeling_and_runs_it_after(client, store, add_image, monkeypatch):
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    a, b, c = (store.create_work_batch("scan") for _ in range(3))
    for n, wb in enumerate((a, b, c)):
        store.set_work_batch([add_image(f"u{n}.jpg", status="unlabeled")], wb)
    try:
        first = client.post("/api/jobs/predict", json={"work_batch": a}).json()
        assert first["status"] == "running" and first["work_batch"] == a and first["queue"] == []
        got = client.post("/api/jobs/predict", json={"work_batch": b}).json()
        assert got["already"] is None and (got["queued"]["work_batch"], got["queued"]["position"]) == (b, 1)
        qb = got["queued"]["id"]
        got = client.post("/api/jobs/predict", json={"work_batch": c, "tiles": True}).json()
        assert got["queued"]["position"] == 2 and got["queued"]["scope"] == f"작업 {c}의 미라벨 · 타일"
        # 같은 배치는 하나만 — 서 있으면 'waiting', 돌면 'running'
        got = client.post("/api/jobs/predict", json={"work_batch": b, "tiles": True}).json()
        assert got["already"] == "waiting" and got["queued"]["id"] == qb and len(got["queue"]) == 2
        got = client.post("/api/jobs/predict", json={"work_batch": a}).json()
        assert got["already"] == "running" and got["id"] == first["id"]
        # 배치 없는 자동 라벨링(위쪽 메뉴·영상 캡처 도구)은 전처럼 409, 없는 배치는 서기 전에 404
        assert client.post("/api/jobs/predict", json={}).status_code == 409
        assert client.post("/api/jobs/predict", json={"work_batch": 999}).status_code == 404
        # 화면이 보는 곳 세 군데
        assert [q["work_batch"] for q in client.get("/api/state").json()["queue"]] == [b, c]
        assert [q["work_batch"] for q in client.get(f"/api/jobs/{first['id']}").json()["queue"]] == [b, c]
        assert [q["position"] for q in client.get("/api/job-queue").json()["queue"]] == [1, 2]
        # 빼기 — 다시 빼면 404, 남은 것의 순번이 당겨진다
        got = client.delete(f"/api/job-queue/{qb}").json()
        assert got["ok"] and got["removed"]["work_batch"] == b and [(q["work_batch"], q["position"]) for q in got["queue"]] == [(c, 1)]
        assert client.delete(f"/api/job-queue/{qb}").status_code == 404
    finally:
        GatedLabeler.gate.set()
    done = wait_job(client, first)
    assert done["status"] == "done"
    for _ in range(1000):
        st = client.get("/api/state").json()
        if not st["queue"] and st["job"]["status"] != "running":
            break
        threading.Event().wait(0.01)
    assert GatedLabeler.ran == [a, c] and st["job"]["work_batch"] == c and st["job"]["status"] == "done"


def test_an_unchanged_batch_request_on_an_idle_server_starts_as_before(client, store, add_image, monkeypatch):
    """돌던 것이 없으면 전처럼 곧바로 시작한다 — 답은 작업 그대로(+ 빈 대기열)."""
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    GatedLabeler.gate.set()
    a = store.create_work_batch("scan")
    store.set_work_batch([add_image("p.jpg", status="pending", boxes=[box()])], a)
    job = client.post("/api/jobs/predict", json={"work_batch": a}).json()
    assert "id" in job and "queued" not in job and job["queue"] == []
    assert wait_job(client, job)["status"] == "done" and GatedLabeler.ran == [a]


# ================================================================= 화면 (app.js queuedNote · noteQueue, work.js workQueueInfo · workCard)

@pytest.fixture(scope="module")
def screen(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    work = (WEB / "work.js").read_text(encoding="utf-8")
    item = {"id": 4, "kind": "predict", "scope": "작업 8의 미라벨", "work_batch": 8, "queued_at": "10:00:00", "position": 2}
    script = "\n".join([
        f"const ITEM = {json.dumps(item, ensure_ascii=False)};",
        js_const_lines(work, "WK_STATUS"),
        *(js_function(app, n) for n in ("queuedNote", "noteQueue")),
        *(js_function(work, n) for n in ("workQueueInfo", "workFirstStatus", "workOpenLabel", "workCard")),
        "let VIEW = 'label', renders = 0;",
        "const workRender = () => { renders++; };",
        "const S = { queue: [], jobNow: null, queueSig: '', queueSeen: new Set() };",
        "const W = { busy: new Set() };",
        "const camLabel = (c) => c.key, wkWhen = () => '';",
        "const fake = () => ({ textContent: '', title: '' });",
        "const document = { createElement: () => { const parts = { '.wk-name': fake(), '.wk-meta': fake() };",
        "  return { dataset: {}, className: '', innerHTML: '', querySelector: (s) => parts[s] }; } };",
        "const card = (id) => workCard({ id, kind: 'scan', name: null, counts: { unlabeled: 5 }, total: 5, cameras: [] }).innerHTML;",
        "const running = { id: 3, kind: 'predict', status: 'running', work_batch: 7 };",
        "const out = {};",
        "out.notes = [queuedNote({ queued: ITEM, already: null }), queuedNote({ queued: ITEM, already: 'waiting' }),",
        "  queuedNote({ id: 3, status: 'running', work_batch: 7, already: 'running' }), queuedNote({ id: 3, status: 'running' }),",
        "  queuedNote(null)];",
        "out.info = [workQueueInfo(8, [ITEM], running), workQueueInfo(7, [ITEM], running), workQueueInfo(9, [ITEM], null),",
        "  workQueueInfo(7, null, { ...running, status: 'done' })];",
        # 다시 그리기는 작업 배치 보기에서, 바뀐 때만
        "out.changed = [noteQueue([ITEM], running), noteQueue([ITEM], running)]; out.rendersOff = renders;",
        "VIEW = 'work'; out.changed.push(noteQueue([], running), noteQueue([], { ...running, status: 'done' }), noteQueue(undefined, null));",
        "out.rendersOn = renders; out.after = [S.queue.length, S.jobNow];",
        "S.queue = [ITEM]; S.jobNow = running;",
        "out.cards = { queued: card(8), running: card(7), free: card(9) };",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("queue_js"))


def test_the_screen_says_where_the_request_went(screen):
    assert screen["notes"] == [
        "작업 8의 자동 라벨링을 대기열 2번째에 넣었습니다 — 앞 작업이 끝나면 이어서 시작합니다",
        "작업 8의 자동 라벨링은 이미 대기열 2번째에 있습니다",
        "작업 7의 자동 라벨링이 이미 도는 중입니다",
        "",                                           # 그냥 시작했으면 알리지 않는다(작업 칸이 열린다)
        "",
    ]


def test_the_card_knows_whether_its_batch_waits_or_runs(screen):
    queued, running, free, done = screen["info"]
    assert queued["item"]["id"] == 4 and queued["running"] is False
    assert running == {"item": None, "running": True}
    assert free == {"item": None, "running": False} and done == {"item": None, "running": False}


def test_the_batch_view_redraws_only_when_the_queue_changed(screen):
    assert screen["changed"] == [True, False, True, True, False]
    assert screen["rendersOff"] == 0 and screen["rendersOn"] == 2      # 다른 보기에서는 그리지 않는다
    assert screen["after"] == [0, None]                                  # 옛 서버(queue 없음)는 빈 대기열


def test_a_waiting_card_shows_its_place_and_a_cancel_and_no_second_request(screen):
    cards = screen["cards"]
    assert "대기 중 (2번째)" in cards["queued"] and 'data-act="unqueue" data-qid="4"' in cards["queued"]
    assert 'data-act="predict" disabled' in cards["queued"] and 'data-act="predict-tiles" disabled' in cards["queued"]
    assert "자동 라벨링 중" in cards["running"] and 'data-act="predict" disabled' in cards["running"]
    assert "unqueue" not in cards["running"]
    assert 'data-act="predict" disabled' not in cards["free"] and "대기 중" not in cards["free"] and "wk-q" not in cards["free"]


def test_a_reply_for_an_item_that_started_meanwhile_is_the_started_job(client, store, add_image, monkeypatch):
    """세운 뒤 답을 만들려고 대기열을 다시 읽는 사이 앞 작업이 끝나 그 항목이 시작했다 — 답은 시작한 작업이다. 전에는 `queued: null` 로
    답해 화면이 없는 작업 번호를 따라가려 했다. 대기열 읽기를 붙잡아 그 사이에 앞 작업을 끝낸다."""
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    a, b = store.create_work_batch("scan"), store.create_work_batch("scan")
    real_queue = JobManager.queue
    hold = {"on": False}

    def queue_after_handoff(self):
        if hold["on"]:
            hold["on"] = False
            GatedLabeler.gate.set()                                    # 앞 작업을 끝내고
            for _ in range(1000):                                      # 세운 항목이 시작할 때까지
                cur = self.current()
                if cur is not None and cur.key == f"predict:{b}":
                    break
                threading.Event().wait(0.01)
        return real_queue(self)

    monkeypatch.setattr(JobManager, "queue", queue_after_handoff)
    try:
        first = client.post("/api/jobs/predict", json={"work_batch": a}).json()
        hold["on"] = True
        got = client.post("/api/jobs/predict", json={"work_batch": b}).json()
        assert "queued" not in got and got["work_batch"] == b and got["id"] == first["id"] + 1
    finally:
        GatedLabeler.gate.set()
    assert wait_job(client, got)["status"] == "done" and GatedLabeler.ran == [a, b]


def test_a_reply_for_an_item_that_started_and_finished_meanwhile_is_that_job(client, store, add_image, monkeypatch):
    """위와 같은데 답을 만들 때 그 항목의 작업이 벌써 끝나 다음 항목이 이어 시작했다 — 답은 여전히 그 항목에서 시작한 작업이다
    (2026-12-09 Gemini 묶음 15 P3). 전에는 지금 작업만 보아 `queued: null`·id 없는 답이 나가 화면이 watchJob(undefined) 를 불렀다."""
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    a, b = store.create_work_batch("scan"), store.create_work_batch("scan")
    real_queue = JobManager.queue
    hold = {"on": False}
    third = threading.Event()

    def queue_after_two_handoffs(self):
        if hold["on"]:
            hold["on"] = False
            self.submit("predict", lambda job: (third.wait(10), {})[1], "다음 항목", key="next")   # b 뒤에 선다
            GatedLabeler.gate.set()                                    # 앞 작업을 끝내면 b 가 돌고 끝나 다음 항목이 시작한다
            for _ in range(1000):
                cur = self.current()
                if cur is not None and cur.key == "next":
                    break
                threading.Event().wait(0.01)
        return real_queue(self)

    monkeypatch.setattr(JobManager, "queue", queue_after_two_handoffs)
    try:
        first = client.post("/api/jobs/predict", json={"work_batch": a}).json()
        hold["on"] = True
        got = client.post("/api/jobs/predict", json={"work_batch": b}).json()
        assert "queued" not in got and got["work_batch"] == b and got["id"] == first["id"] + 1
        assert got["status"] == "done" and got["queued_id"] is not None
    finally:
        GatedLabeler.gate.set()
        third.set()
    assert GatedLabeler.ran == [a, b]


def test_the_screen_does_not_follow_a_reply_without_a_job(tmp_path):
    """서 있던 항목이 답을 받기 전에 빠졌으면(다른 탭이 빼기) 답에 작업 번호가 없다 — 화면은 작업 칸을 열거나 watchJob(undefined) 를
    부르지 않는다(2026-12-09 Gemini 묶음 15 P3)."""
    node = find_node()
    src = (WEB / "app.js").read_text(encoding="utf-8")
    script = js_function(src, "startJob") + """
const calls = [];
const S = { jobNow: null };
const $ = () => ({ classList: { remove: () => calls.push("open") } });
const api = async () => REPLY;
const noteQueue = () => calls.push("noteQueue");
const queuedNote = () => "";
const toast = (m) => calls.push("toast:" + m);
const queuePollNext = () => calls.push("poll");
const watchJob = (id) => calls.push("watch:" + id);
let REPLY;
(async () => {
  const out = [];
  for (const r of [{ queued: null, already: null, queue: [] }, { id: 7, status: "done", queue: [] }]) {
    calls.length = 0; REPLY = r;
    await startJob("predict", { work_batch: 1 });
    out.push([...calls]);
  }
  console.log(JSON.stringify(out));
})();
"""
    gone, started = run_node(node, script, tmp_path)
    assert gone == ["noteQueue", "poll"]
    assert started == ["noteQueue", "open", "watch:7"]


# ================================================================= 서 있던 것이 상태를 받기 전에 끝났다 (2026-12-07 리뷰)
# 화면은 `/api/state` 의 '지금 작업' 하나만 받는다 — 서 있던 것이 시작해 3초 폴링(또는 앞 작업의 끝 처리) 전에 실패하면 받을 때 이미
# '실패' 라 작업 칸이 따라가지 않았고, 그 뒤 다음 항목이 이어 시작했으면 지금 작업도 아니라 아무것도 뜨지 않았다. 이제 대기열에서
# 시작한 작업은 그 대기 항목 번호(queued_id)를 들고, `/api/state` 의 dequeued 가 최근 것을 준다 — 화면은 본 항목 번호로 찾아 알린다.


def test_a_job_started_from_the_queue_carries_its_item_number_and_is_listed():
    man = JobManager()
    order: list[str] = []
    gate = threading.Event()
    _, first = man.submit("predict", gated(order, "a", gate), key="predict:1", work_batch=1)
    _, qb = man.submit("predict", gated(order, "b", fail=True), key="predict:2", work_batch=2)
    _, qc = man.submit("predict", gated(order, "c"), key="predict:3", work_batch=3)
    gate.set()
    settle(man)
    assert order == ["a", "b", "c"] and first.queued_id is None and first.to_dict()["queued_id"] is None
    got = man.from_queue()
    assert [(j["queued_id"], j["work_batch"], j["status"]) for j in got] == [(qc.id, 3, "done"), (qb.id, 2, "error")]
    assert "b 실패" in got[1]["error"] and "log" not in got[1]
    assert man.current().to_dict()["queued_id"] == qc.id
    assert len(man.from_queue(limit=1)) == 1


def test_state_lists_the_jobs_started_from_the_queue(client, store, add_image, monkeypatch):
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    a, b = store.create_work_batch("scan"), store.create_work_batch("scan")
    try:
        first = client.post("/api/jobs/predict", json={"work_batch": a}).json()
        qb = client.post("/api/jobs/predict", json={"work_batch": b}).json()["queued"]["id"]
        assert client.get("/api/state").json()["dequeued"] == []
    finally:
        GatedLabeler.gate.set()
    wait_job(client, first)
    for _ in range(1000):
        st = client.get("/api/state").json()
        if not st["queue"] and st["job"]["status"] != "running":
            break
        threading.Event().wait(0.01)
    assert [(j["queued_id"], j["work_batch"], j["status"]) for j in st["dequeued"]] == [(qb, b, "done")]
    assert st["job"]["queued_id"] == qb


@pytest.fixture(scope="module")
def dequeued(tmp_path_factory) -> dict:
    """app.js 의 noteDequeued — 본 항목(queueSeen)이 시작해 끝났으면 알리거나(지금 작업이 아니면) 작업 칸으로 따라간다(지금 작업)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "JOB_NAME"),
        *(js_function(app, n) for n in ("noteDequeued", "noteQueue", "jobTitle")),
        "let VIEW = 'label';",
        "const workRender = () => {};",
        "const S = { queue: [], jobNow: null, queueSig: '', queueSeen: new Set(), jobPoll: null };",
        "const toasts = [], watched = [];",
        "const toast = (m, bad) => toasts.push([m, !!bad]);",
        "const watchJob = (id) => watched.push(id);",
        "const j = (id, qid, status, wb, error = null) => ({ id, kind: 'predict', scope: `작업 ${wb}의 미라벨`, status, error,",
        "  work_batch: wb, queued_id: qid });",
        "const out = {};",
        # 이 탭이 본 대기열: 항목 4(배치 8)·5(배치 9). 다음 받기 때는 둘 다 빠졌고 — 4 는 빨리 실패, 5 가 이어 시작해 지금 작업
        "noteQueue([{ id: 4, work_batch: 8, position: 1 }, { id: 5, work_batch: 9, position: 2 }], null);",
        "noteQueue([], null);",
        "noteDequeued([j(12, 5, 'error', 9, 'GPU 없음'), j(11, 4, 'error', 8, '모델 없음'), j(10, 1, 'done', 7)], j(12, 5, 'error', 9));",
        "out.first = { toasts: toasts.splice(0), watched: watched.splice(0), seen: [...S.queueSeen] };",
        # 같은 목록을 또 받아도 다시 알리지 않는다
        "noteDequeued([j(12, 5, 'error', 9, 'GPU 없음'), j(11, 4, 'error', 8, '모델 없음')], j(12, 5, 'error', 9));",
        "out.again = { toasts: toasts.splice(0), watched: watched.splice(0) };",
        # 도는 것은 알리지 않는다(위의 감시가 따라간다) — 본 것으로 치고 끝나도 두 번 알리지 않는다
        "noteQueue([{ id: 6, work_batch: 3, position: 1 }], null); noteQueue([], null);",
        "noteDequeued([j(13, 6, 'running', 3)], j(13, 6, 'running', 3));",
        "noteDequeued([j(13, 6, 'error', 3, 'x')], j(13, 6, 'error', 3));",
        "out.running = { toasts: toasts.splice(0), watched: watched.splice(0) };",
        # 이미 이 작업을 감시하는 중이면(S.jobPoll) 따라가지 않는다 · 성공한 것은 '완료' · 옛 서버(dequeued 없음)는 아무것도
        "noteQueue([{ id: 7, work_batch: 2, position: 1 }, { id: 8, work_batch: 5, position: 2 }], null); noteQueue([], null);",
        "S.jobPoll = 1; S.jobWatchId = 15;",
        "noteDequeued([j(15, 8, 'done', 5), j(14, 7, 'done', 2)], j(15, 8, 'done', 5)); noteDequeued(undefined, null);",
        "out.done = { toasts: toasts.splice(0), watched: watched.splice(0) };",
        # 감시가 아직 앞 작업(14)에 붙어 있는데 대기열에서 시작한 지금 작업(16)이 그 사이 끝났다 — 앞 감시는 14 만 알리니 여기서
        # 알린다(2026-12-07 Gemini 묶음 13: 전에는 본 것으로 지우기만 하고 알림도 따라가기도 건너뛰었다)
        "noteQueue([{ id: 9, work_batch: 4, position: 1 }], null); noteQueue([], null);",
        "S.jobPoll = 1; S.jobWatchId = 14; noteDequeued([j(16, 9, 'error', 4, '메모리')], j(16, 9, 'error', 4));",
        "out.stale = { toasts: toasts.splice(0), watched: watched.splice(0), seen: [...S.queueSeen] };",
        "process.stdout.write(JSON.stringify(out));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("dequeued_js"))


def test_a_quick_failure_of_a_seen_item_is_shown(dequeued):
    first = dequeued["first"]
    assert first["watched"] == [12]                       # 지금 작업 — 작업 칸으로 따라가 결과를 그린다
    assert first["toasts"] == [["실패: 자동 라벨링 — 작업 8의 미라벨 — 모델 없음", True]]   # 그 앞에 끝난 것은 알림으로
    assert first["seen"] == []                            # 본 적 없는 항목 1(작업 10)은 건드리지 않았다


def test_each_item_is_announced_once(dequeued):
    assert dequeued["again"] == {"toasts": [], "watched": []}
    assert dequeued["running"] == {"toasts": [], "watched": []}


def test_success_is_announced_and_a_watched_job_is_not_followed_twice(dequeued):
    assert dequeued["done"] == {"toasts": [["자동 라벨링 — 작업 2의 미라벨 완료", False]], "watched": []}


def test_a_finished_current_job_is_announced_when_the_watcher_is_still_on_the_previous_job(dequeued):
    """그 감시는 앞 작업만 알린다 — 지우기만 하고 넘어가면 이 작업의 실패가 화면 어디에도 안 남았다(묶음 13)."""
    assert dequeued["stale"] == {"toasts": [["실패: 자동 라벨링 — 작업 4의 미라벨 — 메모리", True]], "watched": [], "seen": []}


def test_stopping_an_auto_labeling_job_is_refused_and_it_is_not_marked(client, store, add_image, monkeypatch):
    """2026-12-21 5차 전체 리뷰 P2-08 — [중단] 은 학습·이어 학습만 본다. 자동 라벨링 작업에 `POST /api/jobs/{id}/stop` 을 보내면 전에는
    200 으로 받고 '중단 요청' 을 로그에 남겼지만 작업은 끝까지 돌았다(그 작업 함수는 cancel_requested 를 보지 않는다). 이제 409 이고
    작업에 표시도 남지 않는다 — 화면 `watchJob` 의 `stoppable` 과 같은 종류(`jobs.STOPPABLE`)."""
    monkeypatch.setattr("autolabel.server.AutoLabeler", GatedLabeler)
    GatedLabeler.ran = []
    GatedLabeler.gate = threading.Event()
    wb = store.create_work_batch("scan")
    store.set_work_batch([add_image("s0.jpg", status="unlabeled")], wb)
    try:
        job = client.post("/api/jobs/predict", json={"work_batch": wb}).json()
        assert job["status"] == "running"
        r = client.post(f"/api/jobs/{job['id']}/stop")
        assert r.status_code == 409 and "중단할 수 없습니다" in r.json()["detail"]
        got = client.get(f"/api/jobs/{job['id']}").json()
        assert got["cancel_requested"] is False and not any("중단 요청" in line for line in got["log"])
    finally:
        GatedLabeler.gate.set()
    assert wait_job(client, job)["status"] == "done"
    assert client.post("/api/jobs/123456/stop").status_code == 404


def test_the_screen_offers_stop_for_the_same_job_kinds(tmp_path):
    """화면 `watchJob` 이 [중단] 을 보이는 종류가 서버의 `jobs.STOPPABLE` 과 같다(글자로 본다 — 고치면 둘 다)."""
    import re

    src = (WEB / "app.js").read_text(encoding="utf-8")
    body = js_function(src, "watchJob")
    stoppable = body[body.index("const isWsl"):body.index("stopBtn.classList")]
    kinds = set(re.findall(r'job\.kind === "(\w+)"', stoppable))
    assert kinds == set(jobs_mod.STOPPABLE)
