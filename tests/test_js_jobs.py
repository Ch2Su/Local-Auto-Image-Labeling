"""작업 칸 감시 (app.js watchJob·stopJobPoll — 2026-11-29, Gemini 리뷰 #12).

작업이 끝나면 감시 타이머를 비운다(`S.jobPoll = null`) — 전에는 clearInterval 만 해 첫 작업 뒤로 `!S.jobPoll` 이 늘 거짓이라,
다른 탭·CLI 가 시작한 다음 작업을 loadState 가 따라가지 못했고 자동 라벨링 중 승인 전 재확인(`S.jobKind`)도 꺼졌다. 늦게 돌아온
앞 감시의 응답은 새 감시를 끊지 않는다(감시 번호 `S.jobWatch`). 끝났을 때의 알림(`jobEndNote`)은 학습이 운영 가중치를 바꿨는지까지
말한다. 함수는 app.js 에서 글자로 떼어 그대로 돌린다.
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_function


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const el = () => ({ textContent: '', className: '', disabled: false, scrollTop: 0, scrollHeight: 0, onclick: null,",
        "  classList: { add() {}, remove() {}, toggle() {} } });",
        "const els = {}; const $ = (q) => (els[q] = els[q] || el());",
        "const S = { jobPoll: null, jobWatch: 0, jobKind: null, cur: null, images: [] };",
        "const IMAGE_JOBS = new Set(['predict']);",
        "const toasts = [];",
        "const jobTitle = (j) => j.kind, toast = (msg, err) => { toasts.push([msg, !!err]); }, confirm = () => false;",
        "const loadState = async () => {}, refreshResumeButton = () => {}, loadImageList = async () => {};",
        "const noteQueue = () => {};                    // 작업 대기열 (test_job_queue)",
        "const syncCurrentAfterJob = async () => {}, loadImage = async () => {}, refreshWslButtons = () => {};",
        "let timers = 0; const cleared = [];",
        "const setInterval = () => ++timers, clearInterval = (t) => { cleared.push(t); };",
        "const replies = {};                           // 작업 id → 돌려줄 값(또는 기다릴 약속)",
        "const api = async (path) => { const id = Number(path.split('/').pop()); return await replies[id]; };",
        "const job = (id, status) => ({ id, kind: 'predict', status, cancel_requested: false, progress: '', log: [], result: {} });",
        "const flush = () => new Promise((r) => setTimeout(r, 0));",
        js_function(app, "jobEndNote"),
        js_function(app, "stopJobPoll"),
        js_function(app, "watchJob"),
        js_function(app, "jobEtaText"),
        "(async () => {",
        "  const out = {};",
        "  const est = { text: '남은 시간 약 6분 · 15:06 쯤 끝 (epoch 4/10, epoch 당 1분)', remaining_s: 360 };",
        "  out.eta = [jobEtaText({ status: 'running', eta: est }), jobEtaText({ status: 'done', eta: est }),",
        "             jobEtaText({ status: 'running', eta: null }), jobEtaText({ status: 'running' }), jobEtaText(null)];",
        "  replies[9] = Object.assign(job(9, 'running'), { kind: 'train', eta: est }); watchJob(9); await flush();",
        "  out.eta_shown = els['#job-eta'].textContent;",
        "  replies[9] = Object.assign(job(9, 'done'), { kind: 'train', eta: est }); watchJob(9); await flush();",
        "  out.eta_after = els['#job-eta'].textContent;",
        "  replies[1] = job(1, 'running'); watchJob(1); await flush();",
        "  out.running = { poll: S.jobPoll, kind: S.jobKind };",
        "  replies[1] = job(1, 'done'); await (async () => {})(); ",
        "  // 다음 tick — setInterval 은 가짜라 직접 부르지 못하니 같은 감시를 한 번 더 돌린다",
        "  const keepWatch = S.jobWatch; replies[1] = job(1, 'done');",
        "  watchJob(1); await flush();",
        "  out.done = { poll: S.jobPoll, kind: S.jobKind, watchJob: S.jobWatch - keepWatch };",
        "  out.would_follow_next = !S.jobPoll;         // loadState 의 조건 — 다른 탭이 시작한 다음 작업을 따라간다",
        "  // 늦은 앞 감시: 작업 2 의 첫 응답을 붙잡아 둔 채 작업 3 감시를 시작하고, 그 뒤 작업 2 가 '끝' 으로 돌아온다",
        "  let release; replies[2] = new Promise((r) => { release = r; });",
        "  watchJob(2); replies[3] = job(3, 'running'); watchJob(3); await flush();",
        "  const poll3 = S.jobPoll; release(job(2, 'done')); await flush();",
        "  out.late = { poll: S.jobPoll, same: S.jobPoll === poll3, kind: S.jobKind };",
        "  // 학습이 끝났을 때의 알림 — 운영 가중치를 바꿨는지까지 말한다",
        "  const ended = async (kind, status, result, error) => {",
        "    toasts.length = 0; replies[20] = Object.assign(job(20, status), { kind, result, error }); watchJob(20); await flush();",
        "    return { toasts: toasts.slice(), status: els['#job-status'].textContent, cls: els['#job-status'].className };",
        "  };",
        "  const why = \"best.pt 를 검출 가중치로 읽지 못했습니다 — 잠겨 있다\";",
        "  out.end = {",
        "    refused: await ended('train_wsl', 'done', { promoted: false, model_problem: why, stopped_early: false, val_borrowed: false }),",
        "    refused_borrowed: await ended('train', 'done', { promoted: false, model_problem: why, stopped_early: false, val_borrowed: true }),",
        "    refused_stopped: await ended('train', 'done', { promoted: false, model_problem: why, stopped_early: true, val_borrowed: false }),",
        "    promoted: await ended('train', 'done', { promoted: true, stopped_early: false, val_borrowed: false }),",
        "    borrowed: await ended('train', 'done', { promoted: false, stopped_early: false, val_borrowed: true }),",
        "    stopped: await ended('train', 'done', { promoted: false, stopped_early: true, val_borrowed: false }),",
        "    stopped_first: await ended('train', 'done', { promoted: true, stopped_early: true, val_borrowed: false }),",
        "    stopped_before_start: await ended('train_wsl', 'done', { stopped_early: true }),",
        "    predict: await ended('predict', 'done', {}),",
        "    no_result: await ended('scan', 'done', null),",
        "    failed: await ended('train', 'error', null, 'CUDA 를 못 잡았다'),",
        "  };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("jobs"))


def test_a_running_job_is_watched(got):
    assert got["running"]["poll"] and got["running"]["kind"] == "predict"


def test_a_finished_job_clears_the_poll_handle_so_the_next_job_is_followed(got):
    assert got["done"]["poll"] is None and got["done"]["kind"] is None and got["would_follow_next"] is True


def test_the_remaining_time_shows_only_while_a_training_runs(got):
    """학습 남은 시간 (2026-12-02) — 서버가 어림한 글을 그대로, 도는 작업에만. 끝나면 칸을 비운다."""
    text = "· 남은 시간 약 6분 · 15:06 쯤 끝 (epoch 4/10, epoch 당 1분)"
    assert got["eta"] == [text, "", "", "", ""]
    assert got["eta_shown"] == text and got["eta_after"] == ""


def test_a_training_whose_weights_were_refused_is_not_reported_as_plain_done(got):
    """2026-12-24 전체 리뷰 — 결과를 운영 가중치로 못 올린 학습(best.pt 를 못 읽거나 클래스가 다르다 — `model_problem`)이 올린 때와 똑같이
    '완료' 로만 떴다. 이제 까닭을 오류 모양으로 띄우고(빌린 val·멈춘 학습의 안내보다 먼저), 알림이 사라진 뒤에도 작업 칸에 남는다."""
    end = got["end"]
    why = "best.pt 를 검출 가중치로 읽지 못했습니다 — 잠겨 있다"
    for name, title, how in (("refused", "train_wsl", "완료"), ("refused_borrowed", "train", "완료"), ("refused_stopped", "train", "중단됨")):
        assert end[name] == {"toasts": [[f"{title} {how} — 운영 가중치는 바꾸지 않았습니다. {why}", True]],
                             "status": f"{how} — 운영 가중치는 그대로", "cls": "error"}, name


def test_the_other_endings_keep_their_words(got):
    end = got["end"]
    said = {k: v["toasts"] for k, v in end.items() if not k.startswith("refused")}
    assert said == {
        "promoted": [["train 완료", False]],
        "borrowed": [["train 완료 — val 을 train 에서 빌린 학습이라 운영 가중치는 그대로입니다", False]],
        "stopped": [["train 중단됨 — 운영 가중치는 그대로입니다", False]],
        "stopped_first": [["train 중단됨 — 운영 가중치가 없어 이 결과를 올렸습니다", False]],
        "stopped_before_start": [["train_wsl 중단됨 — 운영 가중치는 그대로입니다", False]],
        "predict": [["predict 완료", False]],
        "no_result": [["scan 완료", False]],
        "failed": [["실패: CUDA 를 못 잡았다", True]],
    }
    assert (end["promoted"]["status"], end["promoted"]["cls"]) == ("완료", "done")
    assert (end["failed"]["status"], end["failed"]["cls"]) == ("실패", "error")


def test_a_late_reply_from_an_older_watch_does_not_stop_the_new_one(got):
    late = got["late"]
    assert late["same"] is True and late["poll"] and late["kind"] == "predict"
