"""대화상자의 늦은 답이 그새 다시 연 창을 닫거나 그 창에 쓰지 않는가 (2026-12-04 독립 검증 V7[4], 2026-12-05 264755c 검증 C1–C5).

시작 모델 바꾸기(`mcApply`)·새 프로젝트 만들기(`npCreate`)·같은 자리 일괄 수정(`openSamePlace` 의 미리 보기와 `#sp-apply`)·변경 기록의
일괄 수정 되돌리기(`renderBatches`)는 서버의 답을 기다리는 동안 창을 닫고 다시 열 수 있다. 전에는 (1) 창을 열 때 '요청 중'(busy)을 풀어
다시 연 창에서 두 번째 요청을 보낼 수 있었고, (2) 첫 답이 지금 열린 창 — 다시 연 같은 대화상자든 다른 대화상자든 — 을 닫거나 그 창에
서버의 글을 넣었다(다시 연 창에서 고르던 것이 사라지거나 옛 요청의 거절이 새 창의 문제처럼 보였다). 지금은 `openModal` 이 돌려주는
표(token)를 요청을 낼 때 붙잡아 두고 `modalIs(token)` 일 때만 그 창을 닫거나 쓴다. busy 는 창을 다시 열어도 그대로다.

264755c 검증에서 더한 것:
- C1 만들기가 된 뒤 넘어가기를 사람이 막고 머물면(저장 안 된 이미지·올리는 중인 영상) busy 가 풀려 다음 프로젝트를 만들 수 있다.
- C2 바꾸는 동안 다시 연 시작 모델 창에서 사람이 고른 것은 바꾸기가 끝나도 그대로다(지금 설정 줄·미리 보기만 새로). 손대지 않은 창은
  새 설정으로 다시 열고, 읽던 가중치·서버가 처음 고른 그대로인 것은 다시 읽는다.
- C3 닫고 다른 박스로 다시 연 같은 자리 창에 앞 창의 늦은 미리 보기를 그리지 않는다.
- C4 되돌리기가 끝나도 그새 닫았거나 다른 창을 열었으면 변경 기록을 다시 열지 않는다. 닫고 같은 보기로 다시 연 창에 앞 창의 늦게 온
  기록을 그리지 않는다.
- C5 다시 연 창은 처음부터 '바꾸는 중…'·'만드는 중…' 이다(시작 모델 파일이 없어 읽기로 가지 않아도) — 가짜 DOM 의 단추는 틀의 글과
  disabled 를 가지고 시작해, 화면 함수가 그리지 않으면 틀의 '바꾸기' 가 남는다.

진짜 대화상자 함수(app.js 의 `MODAL`·`openModal`·`closeModal`·`modalOpen`·`modalIs`·`esc`)와 진짜 창 함수를 글자로 떼어 가짜 DOM 에서
돌린다 — 가짜 DOM 은 대화상자 몸통에 글을 넣을 때마다 그 글의 id 마다 새 요소를 만들어, 옛 창의 요소에 쓴 것과 다시 연 창의 요소에
쓴 것이 갈린다. 바꾸기·만들기·미리 보기·적용·되돌리기의 답은 테스트가 정한 때에 준다(경합을 정해진 순서로 — tests/CLAUDE.md).
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function

APP_CONSTS = ("modalOpen", "MODAL", "modalIs")
APP_LINES = ("esc",)
APP_PARTS = ("openModal", "closeModal", "openSamePlace", "openAudit", "renderBatches")
PROJECT_CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED", "NP_STRIP_RE", "npMB")
PROJECT_LINES = ("NP", "MC")
PROJECT_PARTS = ("npStrip", "npNorm", "npNameProblem", "npProjectNameProblem", "npPlan", "npPicks", "npRender",
                 "npCreate", "openNewProject", "mcPicks", "mcRenderFoot", "mcApply", "openModelChange", "mcRenderCur",
                 "mcRefresh", "mcListChange", "mcListInput")

# 가짜 DOM·서버 — 대화상자 몸통(#modal-body)에 글을 넣으면 그 글의 id 마다 새 요소를 만든다(닫으면 비운다). 같은 대화상자를 다시
# 열어도 요소가 새것이라, 옛 창의 요소에 쓴 것(inserted·disabled)과 다시 연 창의 요소에 쓴 것이 갈린다. 단추는 틀의 글과 disabled 를
# 가지고 시작한다(브라우저처럼 — 화면 함수가 그리지 않으면 틀의 글이 남는다, 264755c 검증 D4).
HARNESS = r"""
let calls = [];
const log = (...a) => calls.push(a);
// 기다리지 않은 비동기 함수의 예외(옛 창의 미리 보기가 다른 창에 없는 칸을 만지다 등) — node 를 멈추지 않고 모은다(테스트가 비었는지
// 본다. 멈추면 모든 테스트가 픽스처 오류라 무엇이 틀렸는지 안 보인다)
const UNHANDLED = [];
process.on("unhandledRejection", (err) => UNHANDLED.push(String(err?.message ?? err)));
const mkEl = (id) => {
  const cls = new Set();
  return {
    id, value: "", textContent: "", innerHTML: "", disabled: false, checked: false, onclick: null, onchange: null,
    inserted: [], dataset: {}, listeners: {}, kids: [],
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) },
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    focus() {},
    insertAdjacentHTML(where, html) { this.inserted.push(html); },
    // 변경 기록의 되돌리기 단추(renderBatches) — 넣은 글의 data-i 마다 단추를 만들어 둔다(테스트가 kids 로 누른다)
    querySelectorAll(sel) {
      this.kids = sel === "button[data-i]"
        ? [...String(this.innerHTML).matchAll(/data-i="(\d+)"/g)].map((m) => Object.assign(mkEl(""), { dataset: { i: m[1] } }))
        : [];
      return this.kids;
    },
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
    ELS = new Map();
    for (const m of String(h).matchAll(/<(\w+)\b([^>]*?)\sid="([^"]+)"([^>]*)>([^<]*)/g)) {
      const el = mkEl(m[3]);
      el.disabled = /(^|\s)disabled(\s|=|$)/.test(`${m[2]} ${m[4]}`);
      if (m[1] === "button") el.textContent = m[5].trim();
      ELS.set(m[3], el);
    }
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
// 사람이 시작 모델 창 안의 칸을 고친 것처럼 — 이벤트를 창 몸통(#mc-root)까지 올린다(진짜 처리기가 MC.touched 를 세운다)
const bubble = (type, target) => { for (const fn of $("#mc-root")?.listeners[type] || []) fn({ type, target }); };
// 그 칸(sel)에 걸린 진짜 처리기를 부르고 몸통까지 올린다
const fire = (sel, type, target) => {
  for (const fn of $(sel)?.listeners[type] || []) fn({ type, target });
  bubble(type, target);
};
const location = { href: "" };
const confirm = () => true;
const toast = (m, err) => log("toast", m, !!err);
const loadState = () => { log("loadState"); return Promise.resolve(); };
const loadImageList = () => Promise.resolve();
const openIds = async () => {};
const saveBeforeLeaving = async () => true;
const reloadCurrentBoxes = async () => {};
const setView = async () => {};
const openImage = () => {};
const fmtTime = (t) => String(t);
const shortName = (n) => String(n);
const SRC_KO = {};
const clsName = (i) => ["car", "truck", "bus"][i] ?? String(i);
// 읽기·다시 묻기의 대역 — 진짜처럼 미리 보기를 기다리는 중(pending)으로 둔다(답은 오지 않는다)
const mcRead = (want) => { log("mcRead", want ?? null); MC.pending = true; };
const mcSchedule = () => {
  log("mcSchedule", MC.weights, [...MC.sel], [...MC.drop]);
  if (MC.weights && !MC.reading) MC.pending = true;
};
const mcRenderPlan = () => log("mcRenderPlan");
const mcRenderList = () => {};
const npRead = () => {}, npRenderList = () => {}, npListChange = () => {}, npListInput = () => {};
const npAddManual = () => {}, npSelectVisible = () => {};
let S = null;
const SP_PREVIEW = { grp: "g1", group_size: 3, matched: 2, to_change: 2, already: 0, by_class: { car: 2 },
                     by_split: { train: 2 }, by_status: { approved: 2 }, ids: [8, 9] };
const AUDIT_BATCHES = [{ source: "bulk", batch: "같은 자리 car→truck", at: "2026-12-05T10:00:00", images: 300 }];
// 서버 — 읽기는 바로 답하고, 바꾸기·만들기·적용·되돌리기(와 HOLD_PREVIEW·HOLD_HISTORY·HOLD_MODEL 이면 같은 자리 미리 보기·변경 기록·
// 지금 설정)는 테스트가 답할 때까지 기다린다
let PENDING = [], HOLD_PREVIEW = false, HOLD_HISTORY = false, HOLD_MODEL = false;
const later = (url) => new Promise((resolve, reject) => PENDING.push({ url, resolve, reject }));
const CUR = { base: "weights/old.pt", base_exists: false, active: "models/best.pt", trained: true, classes: ["car"],
              class_map: {} };
const api = async (url, o = {}) => {
  log("api", url, o.method || "GET", o.body ?? null);
  if (url === "/api/model" && !o.method) return HOLD_MODEL ? later(url) : CUR;
  if (url === "/api/model/weights") return { weights: [] };
  if (url.startsWith("/api/history?") && !HOLD_HISTORY) return { batches: AUDIT_BATCHES, entries: [] };
  if (url.endsWith("/same-place") && !HOLD_PREVIEW) return SP_PREVIEW;
  return later(url);
};
const rootApi = async (url, o = {}) => {
  log("rootApi", url, o.method || "GET");
  if (url === "/api/projects/weights") return { weights: [] };
  return later(url);
};
const tick = () => new Promise((r) => setTimeout(r, 0));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const sent = (url) => calls.filter((c) => (c[0] === "api" || c[0] === "rootApi") && c[1] === url && c[2] !== "GET").length;
const toasts = () => calls.filter((c) => c[0] === "toast").map((c) => [c[1], c[2]]);
function reset() {
  calls = []; PENDING = []; HOLD_PREVIEW = false; HOLD_HISTORY = false; HOLD_MODEL = false;
  if (modalOpen()) closeModal();
  MC.busy = false; NP.busy = false;
  location.href = "";
}
function answer(a, i = 0) {
  const p = PENDING[i];
  if (typeof a === "string") p.reject(new Error(a)); else p.resolve(a);
}
"""

SCENARIOS = r"""
const PLAN = { editable: true, problems: [], aliases: {}, added: ["cone"], classes: ["car", "cone"], base: "weights/x.pt",
               effect: "다음 학습부터 이 모델에서 시작합니다" };
function mcReadDone(weights = "weights/x.pt") {   // 읽기가 끝난 것처럼(mcRead → mcRenderPlan → mcRenderFoot — mcRead 는 대역)
  MC.plan = PLAN; MC.weights = weights; MC.reading = ""; MC.pending = false;
  mcRenderFoot();
}
async function mcOpen() {
  await openModelChange();
  mcReadDone();
  return MODAL.seq;
}
const mcShot = () => ({ open: modalOpen(), seq: MODAL.seq, busy: MC.busy, disabled: $("#mc-apply")?.disabled ?? null,
                        text: $("#mc-apply")?.textContent ?? null, problems: $("#mc-problems")?.inserted ?? null,
                        puts: sent("/api/model"), loads: calls.filter((c) => c[0] === "loadState").length,
                        toasts: toasts(), other: !!$("#other-box"), path: $("#mc-path")?.value ?? null,
                        weights: MC.weights, sel: [...MC.sel], drop: [...MC.drop] });
async function mcCase(how, ans) {
  reset();
  const g1 = await mcOpen();
  const run = mcApply();
  await tick();
  const during = mcShot();
  let reopened = null, again = null;
  if (how.startsWith("reopen")) {
    closeModal();
    await openModelChange();       // 다시 연 창 그대로 — 대역의 시작 모델 파일이 없어(base_exists false) 읽기로 가지 않는다
    reopened = mcShot();
    if (how !== "reopen_blank") mcReadDone();    // 그 창에서 모델을 읽은 것처럼(손대지 않은 채) — blank 는 아직 안 읽었다
    if (["reopen_pick", "reopen_rename", "reopen_alias", "reopen_late_cur"].includes(how)) {
      // 다른 모델을 골라 읽고(읽기는 대역) 진짜 처리기로 — 모델 클래스 하나를 이름 바꿔 받기로 고르거나(목록의 칸), 서버가 처음 고른
      // 것의 이름을 바꾸거나(이름 칸), 옛 별칭 하나를 지우기로 고른다(별칭 칸)
      const w = $("#mc-weights"); w.value = "weights/y.pt"; w.onchange(); bubble("change", w);
      mcReadDone("weights/y.pt");
      MC.names = [{ id: 0, name: "car" }, { id: 1, name: "pylon" }];
      const as = Object.assign(mkEl(""), { value: "cone2" });
      as.classList.add("np-as");
      const row = { dataset: { id: "1" }, querySelector: () => as, classList: { toggle() {} } };
      as.closest = () => row;
      if (how === "reopen_pick" || how === "reopen_late_cur") {
        fire("#mc-list", "change", { type: "checkbox", checked: true, closest: () => row });
      } else if (how === "reopen_rename") {
        MC.sel = new Map([[1, "pylon"]]);                     // 서버가 처음 고른 것
        fire("#mc-list", "input", as);
      } else {
        fire("#mc-aliases", "change", Object.assign(mkEl(""), { checked: true, dataset: { alias: "pylon" } }));
      }
    } else if (how === "reopen_reading") {    // 다른 모델을 골라 읽는 중이다
      const w = $("#mc-weights"); w.value = "weights/y.pt"; w.onchange(); bubble("change", w);
      MC.reading = "weights/y.pt"; MC.pending = true;
    } else if (how === "reopen_typed" || how === "reopen_blank") {   // 경로 칸에 적기만 했다 — 고른 것은 서버가 처음 고른 그대로
      const p = $("#mc-path"); p.value = "weights/z.pt"; bubble("input", p);
    }
    mcApply();                  // 다시 연 창에서 또 누른다 — 보내지 않아야 한다(보냈다면 그 답은 오지 않으니 기다리지 않는다)
    await tick();
    again = mcShot();
  } else if (how === "close") {
    closeModal();
  } else if (how === "other") {
    closeModal();
    openModal("다른 창", `<div id="other-box"></div>`);
  }
  const mark = calls.length;
  if (how === "reopen_late_cur") HOLD_MODEL = true;       // 바꾸기가 끝난 뒤의 지금 설정을 늦게 준다
  answer(ans);
  await run;
  await tick(); await tick();
  if (how === "reopen_late_cur") {
    MC.pending = false;            // 다시 물은 미리 보기가 지금 설정보다 먼저 왔다(별칭 칸은 옛 class_map 으로 그렸다)
    answer(CUR, PENDING.length - 1);
    await tick(); await tick();
  }
  const next = calls.slice(mark);
  return { g1, during, reopened, again, after: mcShot(),
           reads: next.filter((c) => c[0] === "mcRead").map((c) => c[1]),
           schedules: next.filter((c) => c[0] === "mcSchedule").map((c) => c.slice(1)),
           gets: next.filter((c) => c[0] === "api" && c[1] === "/api/model" && c[2] === "GET").length,
           renders: next.filter((c) => c[0] === "mcRenderPlan").length };
}

const NP_NAMES = [{ id: 0, name: "person" }, { id: 1, name: "car" }];
function npPick(name = "cones") {              // 모델 클래스를 읽어 고른 것처럼
  NP.names = NP_NAMES; NP.sel = new Map([[0, "person"], [1, "car"]]); NP.weights = "weights/x.pt";
  $("#np-name").value = name;
  npRender();
}
async function npOpen() {
  await openNewProject();
  npPick();
  return MODAL.seq;
}
const npShot = () => ({ open: modalOpen(), seq: MODAL.seq, busy: NP.busy, disabled: $("#np-create")?.disabled ?? null,
                        text: $("#np-create")?.textContent ?? null, problems: $("#np-problems")?.inserted ?? null,
                        posts: sent("/api/projects"), toasts: toasts(), href: location.href });
async function npCase(how, ans) {
  reset();
  const g1 = await npOpen();
  const run = npCreate();
  await tick();
  const during = npShot();
  let reopened = null, again = null, stay = null;
  if (how === "reopen") {
    closeModal();
    await openNewProject();
    reopened = npShot();        // 다시 연 창 그대로 — 처음부터 '만드는 중…'
    npPick();
    npCreate();
    await tick();
    again = npShot();
  }
  answer(ans);
  await run;
  await tick();
  const after = npShot();
  if (typeof ans !== "string") {
    // 만들었다 — 0.4초 뒤 넘어가기를 부른다. 넘어가기를 사람이 막고(저장 안 된 이미지·올리는 중인 영상) 이 탭에 머물면 다시 연 창에서
    // 다음 프로젝트를 만들 수 있어야 한다(가짜 location 은 주소를 적기만 한다 — 막힌 넘어가기)
    await wait(450);
    await openNewProject();
    npPick("cones2");
    stay = npShot();
  }
  return { g1, during, reopened, again, after, stay };
}

async function spCase(how, ans) {
  reset();
  const before = UNHANDLED.length;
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
  } else if (how === "reopen") {
    // 닫고 다른 박스로 같은 자리 창을 다시 연다 — 그 창의 미리 보기는 바로 온다(적용의 답만 기다린다)
    closeModal();
    S = { cur: { id: 7 }, sel: 0, boxes: [{ cx: 0.7, cy: 0.7, w: 0.1, h: 0.1, cls: 2, cls0: 0 }] };
    await openSamePlace();
    await tick();
  }
  answer(ans);
  let threw = null;              // 적용 처리기가 예외로 끝났다(다른 창에 없는 칸을 만지다) — 하네스를 멈추지 않고 적는다
  try { await run; } catch (err) { threw = String(err?.message ?? err); }
  await tick(); await tick();
  return { g1, ready, threw, unhandled: UNHANDLED.slice(before), open: modalOpen(), seq: MODAL.seq, other: !!$("#other-box"),
           after: $("#sp-apply") ? $("#sp-apply").disabled === false : null,
           previews: sent("/api/images/7/same-place"), applies: sent("/api/images/7/same-place/apply"), toasts: toasts() };
}

const SP_A = { grp: "g1", group_size: 300, matched: 120, to_change: 120, already: 0, by_class: { car: 120 },
               by_split: { train: 120 }, by_status: { approved: 120 }, ids: [1, 2] };
const SP_B = { grp: "g2", group_size: 3, matched: 3, to_change: 3, already: 0, by_class: { car: 3 },
               by_split: { train: 1, val: 2 }, by_status: { approved: 3 }, ids: [5, 6, 8] };
async function spStale(lateA = SP_A) {     // lateA — 앞 창의 늦은 답(글이면 오류)
  // 박스 A(car→truck)로 연 창을 미리 보기를 받기 전에 닫고 박스 B(car→bus)로 다시 연다 — B 의 미리 보기가 먼저, A 의 것이 늦게 온다
  reset();
  HOLD_PREVIEW = true;
  S = { cur: { id: 7 }, sel: 0, boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
  await openSamePlace();
  const gA = MODAL.seq;
  closeModal();
  S = { cur: { id: 7 }, sel: 0, boxes: [{ cx: 0.7, cy: 0.7, w: 0.1, h: 0.1, cls: 2, cls0: 0 }] };
  await openSamePlace();
  const gB = MODAL.seq;
  answer(SP_B, 1);            // PENDING[0] = A 의 미리 보기, [1] = B 의 미리 보기
  await tick();
  answer(lateA, 0);
  await tick(); await tick();
  const shown = $("#sp-preview").innerHTML;
  const ready = $("#sp-apply").disabled === false;
  const run = $("#sp-apply").onclick();
  await tick();
  answer({ changed: 3 }, 2);  // [2] = 적용
  await run;
  await tick();
  const apply = calls.find((c) => c[0] === "api" && c[1] === "/api/images/7/same-place/apply");
  return { gA, gB, shown, ready, applyBody: apply ? apply[3] : null };
}

async function auditCase(how) {
  // 변경 기록 → 일괄 수정 묶음에서 되돌리기를 누르고 답을 기다리는 사이 — 그대로 둔다·닫는다·다른 창을 연다
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  if (how === "close") closeModal();
  else if (how === "other") { closeModal(); openModal("다른 창", `<div id="other-box"></div>`); }
  answer({ reverted: 300, skipped: 0 });
  await run;
  await tick(); await tick();
  return { g1, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, other: !!$("#other-box"),
           histories: calls.filter((c) => c[0] === "api" && String(c[1]).startsWith("/api/history?")).length,
           reverts: sent("/api/history/batch/revert"), toasts: toasts() };
}

const entry = (id) => ({ image_id: id, at: "t", name: `n${id}.jpg`, split: "train", status: "approved", n_before: 2,
                         n_after: 1, source: "human" });
async function auditStale(lateA = { batches: [], entries: [entry(1)] }) {   // lateA — 앞 창의 늦은 답(글이면 오류)
  // 기록을 받는 사이 변경 기록 창을 닫고 같은 보기로 다시 연다 — 다시 연 창의 기록이 먼저, 앞 창의 것이 늦게 온다
  reset();
  S = { cur: null };
  HOLD_HISTORY = true;
  const runA = openAudit("shrunk");          // PENDING[0]
  await tick();
  const gA = MODAL.seq;
  closeModal();
  const runB = openAudit("shrunk");          // PENDING[1]
  await tick();
  const gB = MODAL.seq;
  answer({ batches: [], entries: [entry(2), entry(3)] }, 1);
  await runB;
  answer(lateA, 0);
  await runA;
  await tick();
  return { gA, gB, open: modalOpen(), seq: MODAL.seq, note: $("#audit-note").textContent,
           body: $("#audit-body").innerHTML, text: $("#audit-body").textContent };   // 오류는 textContent 로 쓴다
}

(async () => {
  const OK = { base: "weights/x.pt", added: ["cone"] };
  const NO = "설정 파일을 쓰지 못했습니다(<x> & 'y') — 시작 모델·클래스는 바꾸지 않았습니다";
  const out = { mc: {}, np: {}, sp: {}, spStale: null, audit: {} };
  for (const [name, how, ans] of [["same_ok", "same", OK], ["same_no", "same", NO], ["reopen_ok", "reopen", OK],
                                   ["reopen_no", "reopen", NO], ["reopen_pick_ok", "reopen_pick", OK],
                                   ["reopen_rename_ok", "reopen_rename", OK], ["reopen_alias_ok", "reopen_alias", OK],
                                   ["reopen_late_cur_ok", "reopen_late_cur", OK], ["reopen_blank_ok", "reopen_blank", OK],
                                   ["reopen_reading_ok", "reopen_reading", OK], ["reopen_typed_ok", "reopen_typed", OK],
                                   ["close_ok", "close", OK], ["close_no", "close", NO],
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
                                   ["other_no", "other", MOVED], ["reopen_ok", "reopen", DONE], ["reopen_no", "reopen", MOVED],
                                   ["close_ok", "close", DONE], ["close_no", "close", MOVED]]) {
    out.sp[name] = await spCase(how, ans);
  }
  out.spStale = await spStale();
  out.spStaleErr = await spStale("앞 창의 오류");
  for (const how of ["same", "close", "other"]) out.audit[how] = await auditCase(how);
  out.auditStale = await auditStale();
  out.auditStaleErr = await auditStale("앞 창의 오류");
  await tick();
  out.unhandled = UNHANDLED;
  console.log(JSON.stringify(out));
})();
"""

NO = "설정 파일을 쓰지 못했습니다(<x> & 'y') — 시작 모델·클래스는 바꾸지 않았습니다"
SHOWN = "<div>서버: 설정 파일을 쓰지 못했습니다(&lt;x&gt; &amp; &#39;y&#39;) — 시작 모델·클래스는 바꾸지 않았습니다</div>"
CHANGED = [["시작 모델을 바꿨습니다 — weights/x.pt · 새 클래스 cone", False]]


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
    """바꾸는 동안 단추는 꺼지고 '바꾸는 중…' 이다 — 창을 닫고 다시 열어도 그대로라 두 번째 PUT 을 보내지 못한다. 다시 연 창은 모델을
    읽기 전부터(시작 모델 파일이 없어 읽기로 가지 않아도) '바꾸는 중…' 이다(264755c 검증 C5·D4 — 전에는 틀의 '바꾸기' 가 남았다)."""
    for name, case in got["mc"].items():
        assert case["during"]["busy"] is True and case["during"]["disabled"] is True, name
        assert case["during"]["text"] == "바꾸는 중…", name
    for name in ("reopen_ok", "reopen_no", "reopen_pick_ok", "reopen_rename_ok", "reopen_alias_ok", "reopen_late_cur_ok",
                 "reopen_blank_ok", "reopen_reading_ok", "reopen_typed_ok"):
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
    # 바꾸는 동안 다시 연 창에 손대지 않았으면 — 됐을 때 닫지 않고 새 설정으로 다시 연다(그 창은 바꾸기 전 설정으로 그렸다)
    case = mc["reopen_ok"]
    a = case["after"]
    assert a["open"] is True and a["seq"] == case["g1"] + 2 and a["loads"] == 1 and case["gets"] == 1
    assert a["toasts"] == CHANGED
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


def test_model_change_keeps_what_the_reopened_dialog_picked(got):
    """바꾸는 동안 다시 연 창에서 사람이 고른 모델·이름·지울 별칭은 바꾸기가 끝나도 그대로다 — 지금 설정 줄과 미리 보기만 새 설정으로
    다시 받는다(264755c 검증 C2 — 전에는 그 창을 처음부터 다시 열어 고르던 것을 지웠다)."""
    mc = got["mc"]
    # 목록의 칸으로 고른 것·이름 칸으로 고친 이름·별칭 칸으로 고른 지우기 — 진짜 처리기(mcListChange·mcListInput·별칭 처리기)가 고친 것을
    # 적어 두어(MC.edited) 바꾸기가 끝난 뒤 다시 읽지 않고 고른 그대로 다시 묻는다
    for name, sel, drop in (("reopen_pick_ok", [[1, "cone2"]], []), ("reopen_rename_ok", [[1, "cone2"]], []),
                            ("reopen_alias_ok", [], ["pylon"])):
        case = mc[name]
        a = case["after"]
        assert a["open"] is True and a["seq"] == case["g1"] + 1, name            # 다시 그리지 않았다
        assert a["path"] == "weights/y.pt" and a["weights"] == "weights/y.pt", name
        assert a["sel"] == sel and a["drop"] == drop, name
        assert case["gets"] == 1, name                                            # 지금 설정 줄을 새로 받았다
        assert case["schedules"] == [["weights/y.pt", sel, drop]], name           # 고른 그대로 미리 보기를 다시
        assert case["reads"] == [], name
        assert a["toasts"] == CHANGED and a["loads"] == 1, name
        assert case["renders"] == 0, name                                        # 새 미리 보기가 오면 그것이 그린다
    # 다시 물은 미리 보기가 지금 설정보다 먼저 왔으면 지금 설정을 받은 뒤 미리 보기(별칭 칸 — 지금 class_map 으로 그린다)를 다시 그린다
    case = mc["reopen_late_cur_ok"]
    assert case["schedules"] == [["weights/y.pt", [[1, "cone2"]], []]] and case["reads"] == [] and case["gets"] == 1
    assert case["renders"] == 1 and case["after"]["seq"] == case["g1"] + 1
    # 모델을 아직 안 읽은 창(경로만 적었다) — 다시 그리지도 읽지도 않고 단추의 '바꾸는 중…' 만 푼다(미리 보기가 없어 꺼진 채)
    case = mc["reopen_blank_ok"]
    a = case["after"]
    assert a["seq"] == case["g1"] + 1 and a["path"] == "weights/z.pt" and a["busy"] is False
    assert a["text"] == "바꾸기" and a["disabled"] is True
    assert case["reads"] == [] and case["schedules"] == [] and case["gets"] == 1 and case["renders"] == 0
    # 읽던 가중치는, 사람이 고친 것 없이 서버가 처음 고른 그대로면 읽은 가중치를 새 설정으로 다시 읽는다(처음 고른 것이 옛 class_map 으로
    # 고른 것이다) — 창은 그대로, 적던 경로도 그대로
    for name, read in (("reopen_reading_ok", "weights/y.pt"), ("reopen_typed_ok", "weights/x.pt")):
        case = mc[name]
        assert case["reads"] == [read] and case["schedules"] == [], name
        assert case["after"]["seq"] == case["g1"] + 1 and case["gets"] == 1, name
    assert mc["reopen_typed_ok"]["after"]["path"] == "weights/z.pt"
    # 손대지 않은 창은 새 설정으로 다시 열었다(위) — 읽지도 다시 묻지도 않았다(대역의 시작 모델 파일이 없다)
    assert mc["reopen_ok"]["reads"] == [] and mc["reopen_ok"]["schedules"] == []


def test_new_project_keeps_busy_and_writes_only_into_its_own_dialog(got):
    np_ = got["np"]
    for name, case in np_.items():
        assert case["during"]["busy"] is True and case["during"]["disabled"] is True, name
        assert case["during"]["text"] == "만드는 중…", name
    assert np_["same_ok"]["after"]["open"] is False                              # 만들었다 — 닫고 그 탭으로 간다
    a = np_["same_no"]["after"]
    assert a["open"] is True and a["problems"] == [SHOWN] and a["busy"] is False and a["disabled"] is False
    assert a["text"] == "만들기"
    case = np_["reopen_no"]
    assert case["reopened"]["busy"] is True and case["reopened"]["disabled"] is True
    assert case["reopened"]["text"] == "만드는 중…"                              # 다시 연 창은 처음부터(264755c 검증 C5)
    assert case["again"]["posts"] == 1                                            # 다시 연 창에서 두 번째 만들기를 보내지 않았다
    a = case["after"]
    assert a["open"] is True and a["seq"] == case["g1"] + 1
    assert a["problems"] == [] and a["busy"] is False and a["disabled"] is False
    assert a["toasts"] == [[f"만들지 못했습니다: {NO}", True]]


def test_new_project_can_create_again_when_the_tab_stays(got):
    """만든 뒤 넘어가기를 사람이 막고 이 탭에 머물면(저장 안 된 이미지·올리는 중인 영상의 '사이트에서 나가시겠습니까?') 다시 연 창에서
    다음 프로젝트를 만들 수 있다(264755c 검증 C1 — 전에는 busy 를 풀 길이 없어 새로 고칠 때까지 만들기가 꺼져 있었다)."""
    a = got["np"]["same_ok"]["stay"]
    assert a["href"] == "/p/cones/"                                               # 넘어가기를 불렀다(막혔다)
    assert a["busy"] is False and a["disabled"] is False and a["text"] == "만들기"
    assert a["posts"] == 1


def test_same_place_apply_leaves_another_dialog_alone(got):
    """적용의 답은 그 창이 그대로 열려 있을 때만 그 창을 닫거나 미리 보기를 다시 받는다 — 그새 닫았거나 다른 창(닫고 다른 박스로 다시 연
    같은 자리 창도)을 열었으면 그 창을 닫지도, 옛 대상의 미리 보기로 바꾸지도 않는다(V7[4], 264755c 검증 C3 — 다시 연 같은 자리 창에
    옛 미리 보기를 걸면 그 창이 '찾는 중…' 에 적용이 꺼진 채 남았다)."""
    sp = got["sp"]
    for name, case in sp.items():
        assert case["ready"] is True and case["applies"] == 1, name
        assert case["threw"] is None and case["unhandled"] == [], name            # 다른 창에 없는 칸을 만지다 멈추지도 않는다
    assert sp["same_ok"]["open"] is False                                         # 적용했다 — 닫는다
    assert sp["same_no"]["open"] is True and sp["same_no"]["previews"] == 2       # 거절 — 그 창의 미리 보기를 다시 받는다
    for name in ("other_ok", "other_no"):
        case = sp[name]
        assert case["open"] is True and case["other"] is True and case["seq"] == case["g1"] + 1, name
        assert case["previews"] == 1, name                                        # 다른 창에 옛 대상의 미리 보기를 그리지 않는다
    for name in ("reopen_ok", "reopen_no"):                                       # 다시 연 같은 자리 창은 제 미리 보기 그대로
        case = sp[name]
        assert case["open"] is True and case["seq"] == case["g1"] + 1 and case["after"] is True, name
        assert case["previews"] == 2, name                                        # 앞 창 하나 + 다시 연 창 하나
    for how in ("other", "reopen"):
        assert sp[f"{how}_ok"]["toasts"] == [["2장을 바꿨습니다 — 되돌리려면 '변경 기록' → 일괄 수정 묶음", False]], how
        assert sp[f"{how}_no"]["toasts"] == [["대상이 바뀌었습니다 — 다시 보세요", True]], how
    for name in ("close_ok", "close_no"):                                         # 닫아 둔 채면 — 닫힌 창의 미리 보기를 다시 받지 않는다
        case = sp[name]
        assert case["open"] is False and case["seq"] == case["g1"] and case["previews"] == 1, name
    assert sp["close_no"]["toasts"] == [["대상이 바뀌었습니다 — 다시 보세요", True]]


def test_same_place_preview_of_a_closed_dialog_is_not_drawn(got):
    """닫은 같은 자리 창의 늦은 미리 보기를 다른 박스로 다시 연 창에 그리지 않는다 — 그리면 보이는 수(앞 창의 묶음·장수, val·test 경고
    없음)와 적용하는 박스가 갈렸다(264755c 검증 C3)."""
    for name in ("spStale", "spStaleErr"):                                   # 앞 창의 늦은 답이 미리 보기여도 오류여도
        s = got[name]
        assert s["gB"] == s["gA"] + 1, name
        assert "g2" in s["shown"] and "g1" not in s["shown"] and "앞 창의 오류" not in s["shown"], name
        assert "val·test 이미지 2장" in s["shown"], name
        assert s["ready"] is True, name
        assert s["applyBody"] == {"box": [0.7, 0.7, 0.1, 0.1], "to_cls": 2, "iou": 0.85, "from_cls": [0], "expected": 3}, name


def test_bulk_revert_reopens_only_its_own_audit_dialog(got):
    """일괄 수정 되돌리기가 끝나면 그 변경 기록 창이 그대로일 때만 목록을 새로 연다 — 그새 닫았으면 다시 열지 않고, 다른 창을 열었으면
    그 창을 변경 기록으로 바꾸지 않는다(264755c 검증 C4)."""
    au = got["audit"]
    for how, a in au.items():
        assert a["reverts"] == 1 and a["toasts"] == [["되돌림 300장", False]], how
    a = au["same"]
    assert a["open"] is True and a["title"] == "변경 기록" and a["seq"] == a["g1"] + 1 and a["histories"] == 2
    a = au["close"]
    assert a["open"] is False and a["seq"] == a["g1"] and a["histories"] == 1
    a = au["other"]
    assert a["open"] is True and a["other"] is True and a["title"] == "다른 창"
    assert a["seq"] == a["g1"] + 1 and a["histories"] == 1


def test_audit_draws_only_the_history_of_its_own_dialog(got):
    """닫고 같은 보기로 다시 연 변경 기록 창에 앞 창의 늦게 온 기록을 그리지 않는다 — 보기 칸이 같아 그 확인을 지나, 앞 창의 기록이
    다시 연 창의 것을 덮었다(264755c 검증 C4 — 받은 기록도 그 창의 표로 가린다)."""
    for name in ("auditStale", "auditStaleErr"):                             # 앞 창의 늦은 답이 기록이어도 오류여도
        s = got[name]
        assert s["gB"] == s["gA"] + 1 and s["open"] is True and s["seq"] == s["gB"], name
        assert s["note"] == "2건 · 이미지 2장 (최근 500건까지)", name
        assert 'data-id="2"' in s["body"] and 'data-id="3"' in s["body"] and 'data-id="1"' not in s["body"], name
        assert "불러오지 못했습니다" not in s["body"] + s["text"], name


def test_no_late_answer_ends_in_an_unhandled_error(got):
    """어느 경우에도 기다리지 않은 비동기 함수가 예외로 끝나지 않는다 — 늦은 답이 닫힌 창·다른 창의 없는 칸을 만지면 브라우저에서는
    콘솔 오류뿐이라 화면으로는 안 보인다(하네스는 멈추지 않고 모은다)."""
    assert got["unhandled"] == []
