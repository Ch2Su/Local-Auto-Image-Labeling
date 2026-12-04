"""대화상자의 늦은 답이 그새 다시 연 창을 닫거나 그 창에 쓰지 않는가 (2026-12-04 독립 검증 V7[4]).

시작 모델 바꾸기(`mcApply`)·새 프로젝트 만들기(`npCreate`)·같은 자리 일괄 수정의 적용(`openSamePlace` 의 `#sp-apply`)은 서버의 답을
기다리는 동안 창을 닫고 다시 열 수 있다. 전에는 (1) 창을 열 때 '요청 중'(busy)을 풀어 다시 연 창에서 두 번째 요청을 보낼 수 있었고,
(2) 첫 답이 지금 열린 창 — 다시 연 같은 대화상자든 다른 대화상자든 — 을 닫거나 그 창에 서버의 글을 넣었다(다시 연 창에서 고르던 것이
사라지거나 옛 요청의 거절이 새 창의 문제처럼 보였다). 지금은 `openModal` 이 돌려주는 표(token)를 요청을 낼 때 붙잡아 두고
`modalIs(token)` 일 때만 그 창을 닫거나 쓴다. busy 는 창을 다시 열어도 그대로다.

진짜 대화상자 함수(app.js 의 `MODAL`·`openModal`·`closeModal`·`modalOpen`·`modalIs`·`esc`)와 진짜 창 함수를 글자로 떼어 가짜 DOM 에서
돌린다 — 가짜 DOM 은 대화상자 몸통에 글을 넣을 때마다 그 글의 id 마다 새 요소를 만들어, 옛 창의 요소에 쓴 것과 다시 연 창의 요소에
쓴 것이 갈린다. 바꾸기·만들기·적용의 답은 테스트가 정한 때에 준다(경합을 정해진 순서로 — tests/CLAUDE.md).
"""

from __future__ import annotations

import json

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function

APP_CONSTS = ("modalOpen", "MODAL", "modalIs")
APP_LINES = ("esc",)
APP_PARTS = ("openModal", "closeModal", "openSamePlace")
PROJECT_CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED", "NP_STRIP_RE", "npMB")
PROJECT_LINES = ("NP", "MC")
PROJECT_PARTS = ("npStrip", "npNorm", "npNameProblem", "npProjectNameProblem", "npPlan", "npPicks", "npRender",
                 "npCreate", "openNewProject", "mcPicks", "mcRenderFoot", "mcApply", "openModelChange")

# 가짜 DOM·서버 — 대화상자 몸통(#modal-body)에 글을 넣으면 그 글의 id 마다 새 요소를 만든다(닫으면 비운다). 같은 대화상자를 다시
# 열어도 요소가 새것이라, 옛 창의 요소에 쓴 것(inserted·disabled)과 다시 연 창의 요소에 쓴 것이 갈린다.
HARNESS = r"""
let calls = [];
const log = (...a) => calls.push(a);
const mkEl = (id) => {
  const cls = new Set();
  return {
    id, value: "", textContent: "", innerHTML: "", disabled: false, checked: false, onclick: null, onchange: null,
    inserted: [], dataset: {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    addEventListener() {}, focus() {},
    insertAdjacentHTML(where, html) { this.inserted.push(html); },
  };
};
let ELS = new Map();
const MODAL_EL = mkEl("modal");
MODAL_EL.classList.add("hidden");
const TITLE_EL = mkEl("modal-title");
let BODY_HTML = "";
const BODY_EL = {
  get innerHTML() { return BODY_HTML; },
  set innerHTML(h) {
    BODY_HTML = h;
    ELS = new Map([...String(h).matchAll(/id="([^"]+)"/g)].map((m) => [m[1], mkEl(m[1])]));
  },
};
const $ = (sel) => {
  if (sel === "#modal") return MODAL_EL;
  if (sel === "#modal-title") return TITLE_EL;
  if (sel === "#modal-body") return BODY_EL;
  const m = /^#([\w-]+)$/.exec(sel);
  if (m) return ELS.get(m[1]) ?? null;
  return MODAL_EL.classList.contains("hidden") ? null : mkEl(sel);    // '#modal-body .to' 같은 자식 고르기
};
const location = { href: "" };
const confirm = () => true;
const toast = (m, err) => log("toast", m, !!err);
const loadState = () => { log("loadState"); return Promise.resolve(); };
const loadImageList = () => Promise.resolve();
const openIds = async () => {};
const saveBeforeLeaving = async () => true;
const clsName = (i) => ["car", "truck"][i] ?? String(i);
const mcRead = () => log("mcRead");
const mcRenderList = () => {}, mcListChange = () => {}, mcListInput = () => {}, mcSchedule = () => {};
const npRead = () => {}, npRenderList = () => {}, npListChange = () => {}, npListInput = () => {};
const npAddManual = () => {}, npSelectVisible = () => {};
let S = null;
const SP_PREVIEW = { grp: "g1", group_size: 3, matched: 2, to_change: 2, already: 0, by_class: { car: 2 },
                     by_split: { train: 2 }, by_status: { approved: 2 }, ids: [8, 9] };
// 서버 — 읽기는 바로 답하고, 바꾸기·만들기·적용은 테스트가 답할 때까지 기다린다(PENDING)
let PENDING = [];
const later = (url) => new Promise((resolve, reject) => PENDING.push({ url, resolve, reject }));
const api = async (url, o = {}) => {
  log("api", url, o.method || "GET");
  if (url === "/api/model" && !o.method) {
    return { base: "weights/old.pt", base_exists: false, active: "models/best.pt", trained: true, classes: ["car"],
             class_map: {} };
  }
  if (url === "/api/model/weights") return { weights: [] };
  if (url.endsWith("/same-place")) return SP_PREVIEW;
  return later(url);
};
const rootApi = async (url, o = {}) => {
  log("rootApi", url, o.method || "GET");
  if (url === "/api/projects/weights") return { weights: [] };
  return later(url);
};
const tick = () => new Promise((r) => setTimeout(r, 0));
const sent = (url) => calls.filter((c) => (c[0] === "api" || c[0] === "rootApi") && c[1] === url && c[2] !== "GET").length;
const toasts = () => calls.filter((c) => c[0] === "toast").map((c) => [c[1], c[2]]);
function reset() {
  calls = []; PENDING = [];
  if (modalOpen()) closeModal();
  MC.busy = false; NP.busy = false;
}
function answer(a) {
  const first = PENDING[0];
  if (typeof a === "string") first.reject(new Error(a)); else first.resolve(a);
}
"""

SCENARIOS = r"""
const PLAN = { editable: true, problems: [], aliases: {}, added: ["cone"], classes: ["car", "cone"], base: "weights/x.pt",
               effect: "다음 학습부터 이 모델에서 시작합니다" };
async function mcOpen() {                    // 창을 열고 미리 보기를 받은 것처럼(mcRead → mcRenderPlan → mcRenderFoot)
  await openModelChange();
  MC.plan = PLAN; MC.weights = "weights/x.pt";
  mcRenderFoot();
  return MODAL.seq;
}
const mcShot = () => ({ open: modalOpen(), seq: MODAL.seq, busy: MC.busy, disabled: $("#mc-apply")?.disabled ?? null,
                        text: $("#mc-apply")?.textContent ?? null, problems: $("#mc-problems")?.inserted ?? null,
                        puts: sent("/api/model"), loads: calls.filter((c) => c[0] === "loadState").length,
                        toasts: toasts(), other: !!$("#other-box") });
async function mcCase(how, ans) {
  reset();
  const g1 = await mcOpen();
  const run = mcApply();
  await tick();
  const during = mcShot();
  let reopened = null, again = null;
  if (how === "reopen") {
    closeModal();
    await mcOpen();
    reopened = mcShot();
    mcApply();                  // 다시 연 창에서 또 누른다 — 보내지 않아야 한다(보냈다면 그 답은 오지 않으니 기다리지 않는다)
    await tick();
    again = mcShot();
  } else if (how === "close") {
    closeModal();
  } else if (how === "other") {
    closeModal();
    openModal("다른 창", `<div id="other-box"></div>`);
  }
  answer(ans);
  await run;
  await tick(); await tick();
  return { g1, during, reopened, again, after: mcShot() };
}

const NP_NAMES = [{ id: 0, name: "person" }, { id: 1, name: "car" }];
async function npOpen() {                    // 창을 열고 모델 클래스를 읽어 고른 것처럼
  await openNewProject();
  NP.names = NP_NAMES; NP.sel = new Map([[0, "person"], [1, "car"]]); NP.weights = "weights/x.pt";
  $("#np-name").value = "cones";
  npRender();
  return MODAL.seq;
}
const npShot = () => ({ open: modalOpen(), seq: MODAL.seq, busy: NP.busy, disabled: $("#np-create")?.disabled ?? null,
                        problems: $("#np-problems")?.inserted ?? null, posts: sent("/api/projects"), toasts: toasts() });
async function npCase(how, ans) {
  reset();
  const g1 = await npOpen();
  const run = npCreate();
  await tick();
  const during = npShot();
  let reopened = null, again = null;
  if (how === "reopen") {
    closeModal();
    await npOpen();
    reopened = npShot();
    npCreate();
    await tick();
    again = npShot();
  }
  answer(ans);
  await run;
  await tick();
  return { g1, during, reopened, again, after: npShot() };
}

async function spCase(how, ans) {
  reset();
  S = { cur: { id: 7 }, sel: 0, boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
  await openSamePlace();
  await tick();
  const g1 = MODAL.seq;
  const ready = $("#sp-apply").disabled === false;        // 미리 보기를 받아 단추가 켜졌다
  const run = $("#sp-apply").onclick();
  await tick();
  if (how === "other") {
    closeModal();
    openModal("다른 창", `<div id="other-box"></div>`);
  } else if (how === "close") {
    closeModal();
  }
  answer(ans);
  await run;
  await tick(); await tick();
  return { g1, ready, open: modalOpen(), seq: MODAL.seq, other: !!$("#other-box"),
           previews: sent("/api/images/7/same-place"), applies: sent("/api/images/7/same-place/apply"), toasts: toasts() };
}

(async () => {
  const OK = { base: "weights/x.pt", added: ["cone"] };
  const NO = "설정 파일을 쓰지 못했습니다(<x> & 'y') — 시작 모델·클래스는 바꾸지 않았습니다";
  const out = { mc: {}, np: {}, sp: {} };
  for (const [name, how, ans] of [["same_ok", "same", OK], ["same_no", "same", NO], ["reopen_ok", "reopen", OK],
                                   ["reopen_no", "reopen", NO], ["close_ok", "close", OK], ["close_no", "close", NO],
                                   ["other_ok", "other", OK], ["other_no", "other", NO]]) {
    out.mc[name] = await mcCase(how, ans);
  }
  const MADE = { title: "cones", base_url: "/p/cones/" };
  for (const [name, how, ans] of [["same_ok", "same", MADE], ["same_no", "same", NO], ["reopen_no", "reopen", NO]]) {
    out.np[name] = await npCase(how, ans);
  }
  const DONE = { changed: 2 };
  const MOVED = "대상이 바뀌었습니다 — 다시 보세요";
  for (const [name, how, ans] of [["same_ok", "same", DONE], ["same_no", "same", MOVED], ["other_ok", "other", DONE],
                                   ["other_no", "other", MOVED], ["close_ok", "close", DONE], ["close_no", "close", MOVED]]) {
    out.sp[name] = await spCase(how, ans);
  }
  console.log(JSON.stringify(out));
})();
"""

NO = "설정 파일을 쓰지 못했습니다(<x> & 'y') — 시작 모델·클래스는 바꾸지 않았습니다"
SHOWN = "<div>서버: 설정 파일을 쓰지 못했습니다(&lt;x&gt; &amp; &#39;y&#39;) — 시작 모델·클래스는 바꾸지 않았습니다</div>"


def harness_script() -> str:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    src = (WEB / "project.js").read_text(encoding="utf-8")
    return "\n".join([
        *(js_const(app, c) for c in APP_CONSTS),
        *(js_const_lines(app, c) for c in APP_LINES),
        *(js_function(app, f) for f in APP_PARTS),
        *(js_const(src, c) for c in PROJECT_CONSTS),
        *(js_const_lines(src, c) for c in PROJECT_LINES),
        *(js_function(src, f) for f in PROJECT_PARTS),
        HARNESS,
        SCENARIOS,
    ])


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    return run_node(node, harness_script(), tmp_path_factory.mktemp("modal"))


def test_model_change_keeps_busy_when_the_dialog_is_reopened(got):
    """바꾸는 동안 단추는 꺼지고 '바꾸는 중…' 이다 — 창을 닫고 다시 열어도 그대로라 두 번째 PUT 을 보내지 못한다."""
    for name, case in got["mc"].items():
        assert case["during"]["busy"] is True and case["during"]["disabled"] is True, name
        assert case["during"]["text"] == "바꾸는 중…", name
    for name in ("reopen_ok", "reopen_no"):
        case = got["mc"][name]
        assert case["reopened"]["seq"] == case["g1"] + 1                        # 새 창이다
        assert case["reopened"]["busy"] is True and case["reopened"]["disabled"] is True, name
        assert case["reopened"]["text"] == "바꾸는 중…", name
        assert case["again"]["puts"] == 1, name                                 # 다시 연 창에서 눌러도 보내지 않았다
        assert case["after"]["puts"] == 1 and case["after"]["busy"] is False, name


def test_model_change_answer_closes_only_its_own_dialog(got):
    mc = got["mc"]
    # 그 창이 그대로면 — 됐으면 닫고 다시 받는다, 거절이면 닫지 않고 서버의 글을 그 창에(이스케이프해서) 넣고 단추를 다시 켠다
    assert mc["same_ok"]["after"]["open"] is False and mc["same_ok"]["after"]["loads"] == 1
    a = mc["same_no"]["after"]
    assert a["open"] is True and a["seq"] == mc["same_no"]["g1"]
    assert a["problems"] == [SHOWN]
    assert a["busy"] is False and a["disabled"] is False and a["text"] == "바꾸기"
    # 바꾸는 동안 다시 연 창 — 됐으면 닫지 않고 새 설정으로 다시 그린다(다시 연 창은 바꾸기 전 설정으로 그렸다)
    a = mc["reopen_ok"]["after"]
    assert a["open"] is True and a["seq"] == mc["reopen_ok"]["g1"] + 2 and a["loads"] == 1
    assert a["toasts"] == [["시작 모델을 바꿨습니다 — weights/x.pt · 새 클래스 cone", False]]
    # 거절이면 다시 연 창은 그대로 두고 글을 넣지 않는다 — 알림만, 단추는 다시 켠다
    a = mc["reopen_no"]["after"]
    assert a["open"] is True and a["seq"] == mc["reopen_no"]["g1"] + 1
    assert a["problems"] == []
    assert a["busy"] is False and a["disabled"] is False and a["text"] == "바꾸기"
    assert a["toasts"] == [[f"바꾸지 못했습니다: {NO}", True]]
    # 닫아 둔 채면 다시 열지 않는다
    for name in ("close_ok", "close_no"):
        a = mc[name]["after"]
        assert a["open"] is False and a["seq"] == mc[name]["g1"] and a["busy"] is False, name
    assert mc["close_ok"]["after"]["loads"] == 1
    # 다른 대화상자를 열었으면 그 창을 닫거나 바꾸지 않는다
    for name in ("other_ok", "other_no"):
        a = mc[name]["after"]
        assert a["open"] is True and a["other"] is True and a["seq"] == mc[name]["g1"] + 1, name


def test_new_project_keeps_busy_and_writes_only_into_its_own_dialog(got):
    np_ = got["np"]
    for name, case in np_.items():
        assert case["during"]["busy"] is True and case["during"]["disabled"] is True, name
    assert np_["same_ok"]["after"]["open"] is False                              # 만들었다 — 닫고 그 탭으로 간다
    a = np_["same_no"]["after"]
    assert a["open"] is True and a["problems"] == [SHOWN] and a["busy"] is False and a["disabled"] is False
    case = np_["reopen_no"]
    assert case["reopened"]["busy"] is True and case["reopened"]["disabled"] is True
    assert case["again"]["posts"] == 1                                            # 다시 연 창에서 두 번째 만들기를 보내지 않았다
    a = case["after"]
    assert a["open"] is True and a["seq"] == case["g1"] + 1
    assert a["problems"] == [] and a["busy"] is False and a["disabled"] is False
    assert a["toasts"] == [[f"만들지 못했습니다: {NO}", True]]


def test_same_place_apply_leaves_another_dialog_alone(got):
    sp = got["sp"]
    for name, case in sp.items():
        assert case["ready"] is True and case["applies"] == 1, name
    assert sp["same_ok"]["open"] is False                                         # 적용했다 — 닫는다
    assert sp["same_no"]["open"] is True and sp["same_no"]["previews"] == 2       # 거절 — 그 창의 미리 보기를 다시 받는다
    for name in ("other_ok", "other_no"):
        case = sp[name]
        assert case["open"] is True and case["other"] is True and case["seq"] == case["g1"] + 1, name
        assert case["previews"] == 1, name                                        # 다른 창에 옛 대상의 미리 보기를 그리지 않는다
    assert sp["other_ok"]["toasts"] == [["2장을 바꿨습니다 — 되돌리려면 '변경 기록' → 일괄 수정 묶음", False]]
    assert sp["other_no"]["toasts"] == [["대상이 바뀌었습니다 — 다시 보세요", True]]
    for name in ("close_ok", "close_no"):                                         # 닫아 둔 채면 — 닫힌 창의 미리 보기를 다시 받지 않는다
        case = sp[name]
        assert case["open"] is False and case["seq"] == case["g1"] and case["previews"] == 1, name
    assert sp["close_no"]["toasts"] == [["대상이 바뀌었습니다 — 다시 보세요", True]]
