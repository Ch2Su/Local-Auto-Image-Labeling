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

77be829 독립 검증(2026-12-05)에서 더한 것:
- 시작 모델 창 — 찾기 칸만 친 창은 손대지 않은 창이다(mp-3). 바꾸기가 끝나면 손댄 창은 읽은 가중치를 '다시 얹는 읽기'(keep)로 다시
  읽는다(mp-2 — 다시 얹기는 test_js_project). 앞 창의 늦은 지금 설정은 다시 연 창에 쓰지 않는다.
- 새 프로젝트 — 만드는 동안 다시 연 창도 넘어가기를 부른 뒤 단추가 풀린다(그 창을 다시 그리는 것은 넘어가기 타이머 하나다).
- 변경 기록 — 되돌린 뒤 목록을 새로 받을지는 지금 열린 창(AUDIT)으로 본다: 같은 창에서 두 묶음을 연달아 되돌려도 뒤 것이 목록을 새로
  받는다(modal-app-1), 지금 이미지를 다시 읽는 사이 닫았으면 다시 열지 않는다(modal-app-2), 일괄 수정 묶음 보기도 앞 창의 늦은 기록을
  그리지 않는다(modal-app-3).
- 같은 자리 — G 뒤 저장을 기다리는 사이 연 다른 창을 덮지 않는다(modal-app-4).

3988424 독립 검증(2026-12-05)에서 더한 것:
- 시작 모델 창 — 경로 칸에 치기만 한 창은 사람이 고른 모델이 없는 창이다(mp-1 — 바꾸기가 끝나면 적은 경로를 둔 채 새 설정으로 다시
  열고, 줄을 고친 창은 그 줄만 다시 얹는다). 고친 줄은 그 줄의 모델 클래스 이름과 함께 적는다(mp-4).
- 변경 기록 — 되돌리는 중인 묶음은 다시 그린 목록(앞 묶음이 끝나 새로 받은 목록·닫고 다시 연 창)에서도 꺼진 단추이고 눌러도 보내지
  않는다 — 못 되돌리면 다시 켠다(ma-1). 지금 이미지를 다시 읽지 못해도 '되돌리기 실패' 로 알리거나 단추를 다시 켜지 않는다(ma-2). 되돌리는
  사이 다시 연 창이 기록을 아직 못 받았어도 끝나면 목록을 새로 받는다(ma-4 — 되돌리기 전에 읽은 기록을 그리지 않게). 확인 창을 취소하면
  아무것도 끄지 않는다(ma-5).
- 같은 자리 — 저장을 기다리는 사이 또 누른 G 는 버린다(ma-3 — 둘째가 첫째의 창을 '다른 창' 이라 하지 않게).
- 하네스 — 예외로 끝난 시나리오는 error 로 적고 계속 돈다(ma-6 — 전에는 출력이 없어 모든 테스트가 픽스처 오류였다).

5935117 독립 검증(2026-12-05)에서 더한 것(변경 기록·하네스 — ma-N):
- 변경 기록 — 이미지를 연 채 되돌리면 서버의 답 뒤 지금 이미지를 다시 읽는 동안에도 그 묶음은 되돌리는 중이다: 그새 다시 연 창·앞 묶음이
  끝나 새로 받은 목록에 서버가 되돌리기 전에 읽은 기록이 와도 꺼진 '되돌리는 중…' 이고 눌러도 보내지 않는다(ma-1). 저장이 실패한 묶음은
  되돌리는 중에 남지 않아 다시 연 목록에서 켜진 '되돌리기' 이고 누르면 보낸다(ma-2). 못 되돌렸을 때 그새 닫았거나 다른 창·다른 보기를
  열었으면 그 창을 덮거나 다시 열거나 바꾸지 않는다(ma-3). 누른 단추의 글 — 도는 동안 '되돌리는 중…', 실패하면 '되돌리기'(ma-4).
- 하네스 — 시나리오 안의 settle 이 값으로 바꾼 예외·끝나지 않음도 적어 두고(SETTLE_LOG) 비었는지 본다(ma-5 — 시나리오가 그 값을 버려
  처리기의 예외가 안 보였다). 시나리오가 끝났는데 되돌리는 중으로 남은 묶음도 reset 이 비우기 전에 적는다(ma-2).

0937f1a 독립 재검증(2026-12-05)에서 더한 것(변경 기록 — audit-dialog-N):
- 되돌리기 앞의 지금 이미지 저장을 기다리는 사이 닫고 다시 연 일괄 수정 묶음 목록에서도 그 묶음은 꺼진 '되돌리는 중…' 이고 눌러도
  저장·되돌리기를 또 보내지 않는다 — 저장이 되면 되돌리기는 한 번, 실패하면 그 목록을 새로 받아 다시 켠다. 그사이 변경 기록을 닫았거나
  다른 창·다른 보기를 열었으면 저장이 실패해도 그 창을 덮거나 다시 열거나 바꾸지 않는다(audit-dialog-1).
- 서버의 답이 온 뒤 지금 이미지를 다시 읽는 사이 다시 연 일괄 수정 묶음 목록은 다시 읽기가 끝나면 새로 받는다 — 답이 올 때 그 보기가
  열려 있었든, 닫았든, 다른 창·다른 보기였든 같다. 0장을 되돌린 묶음은 그동안 꺼진 '되돌리는 중…' 이고 눌러도 보내지 않으며, 새로 받은
  목록에서 켜진 '되돌리기' 로 돌아온다(audit-dialog-2).

진짜 대화상자 함수(app.js 의 `MODAL`·`openModal`·`closeModal`·`modalOpen`·`modalIs`·`esc`)와 진짜 창 함수를 글자로 떼어 가짜 DOM 에서
돌린다 — 가짜 DOM 은 대화상자 몸통에 글을 넣을 때마다 그 글의 id 마다 새 요소를 만들어, 옛 창의 요소에 쓴 것과 다시 연 창의 요소에
쓴 것이 갈린다. 바꾸기·만들기·미리 보기·적용·되돌리기의 답은 테스트가 정한 때에 준다(경합을 정해진 순서로 — tests/CLAUDE.md).
"""

from __future__ import annotations

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function

APP_CONSTS = ("modalOpen", "MODAL", "modalIs", "AUDIT")
APP_LINES = ("esc",)
APP_PARTS = ("openModal", "closeModal", "openSamePlace", "openAudit", "renderBatches")
PROJECT_CONSTS = ("NP_NAME_MAX", "NP_PROJECT_RE", "NP_PROJECT_MAX", "NP_RESERVED", "NP_WIN_DEVICE_RE", "NP_STRIP_RE", "npMB")
PROJECT_LINES = ("NP", "MC")
PROJECT_PARTS = ("npStrip", "npNorm", "npNameProblem", "npProjectNameProblem", "npPlan", "npPicks", "npReadBtn", "npRender",
                 "npCreate", "openNewProject", "mcPicks", "mcBody", "mcRenderFoot", "mcApply", "openModelChange",
                 "mcRenderCur", "mcRefresh", "mcReadChosen", "mcListChange", "mcListInput")

# 가짜 DOM·서버 — 대화상자 몸통(#modal-body)에 글을 넣으면 그 글의 id 마다 새 요소를 만든다(닫으면 비운다). 같은 대화상자를 다시
# 열어도 요소가 새것이라, 옛 창의 요소에 쓴 것(inserted·disabled)과 다시 연 창의 요소에 쓴 것이 갈린다. 단추는 틀의 글과 disabled 를
# 가지고 시작한다(브라우저처럼 — 화면 함수가 그리지 않으면 틀의 글이 남는다, 264755c 검증 D4).
HARNESS = r"""
let calls = [];
const log = (...a) => calls.push(a);
let VIEW = "label";                                      // 되돌린 뒤 이미지 보기면 칸을 새로 받는다(renderBatches) — 여기는 라벨링
const galleryLoad = () => log("galleryLoad");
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
    // 변경 기록의 되돌리기 단추(renderBatches) — 넣은 글의 data-i 마다 단추를 만들어 둔다(테스트가 kids 로 누른다). 틀의 disabled·글도
    // 가지고 시작한다(브라우저처럼 — 꺼진 단추로 그렸는지 본다, 3988424 독립 검증 ma-1)
    querySelectorAll(sel) {
      this.kids = sel === "button[data-i]"
        ? [...String(this.innerHTML).matchAll(/<button\b([^>]*?)\sdata-i="(\d+)"([^>]*)>([^<]*)/g)].map((m) =>
          Object.assign(mkEl(""), { dataset: { i: m[2] }, disabled: /(^|\s)disabled(\s|=|$)/.test(`${m[1]} ${m[3]}`),
                                    textContent: m[4].trim() }))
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
// 사람이 시작 모델 창 안의 칸을 고친 것처럼 — 브라우저처럼 이벤트를 창 몸통(#mc-root)까지 올린다(창 몸통에 처리기를 거는 판 — 3988424
// 의 '손댄 창' — 도 그대로 돌린다)
const bubble = (type, target) => { for (const fn of $("#mc-root")?.listeners[type] || []) fn({ type, target }); };
// 그 칸(sel)에 걸린 진짜 처리기를 부르고 몸통까지 올린다
const fire = (sel, type, target) => {
  for (const fn of $(sel)?.listeners[type] || []) fn({ type, target });
  bubble(type, target);
};
const location = { href: "" };
let CONFIRM = true;                    // 확인 창의 답 — false 면 사람이 취소했다(3988424 독립 검증 ma-5)
const confirm = () => CONFIRM;
const toast = (m, err) => log("toast", m, !!err);
const loadState = () => { log("loadState"); return Promise.resolve(); };
const loadImageList = () => { log("loadImageList"); return Promise.resolve(); };
const openIds = async () => {};
// 저장·지금 이미지 다시 읽기 — HOLD_SAVE·HOLD_RELOAD 면 테스트가 답할 때까지 기다린다
const saveBeforeLeaving = () => { log("save"); return HOLD_SAVE ? later("save") : Promise.resolve(true); };
const reloadCurrentBoxes = () => { log("reload"); return HOLD_RELOAD ? later("reload") : Promise.resolve(); };
const setView = async () => {};
const openImage = () => {};
const fmtTime = (t) => String(t);
const shortName = (n) => String(n);
const SRC_KO = {};
const clsName = (i) => ["car", "truck", "bus"][i] ?? String(i);
// 읽기·다시 묻기의 대역 — 진짜처럼 미리 보기를 기다리는 중(pending)으로 둔다(답은 오지 않는다). 읽기는 사람이 고친 것을 다시 얹는지(keep)도
// 적는다(진짜 다시 얹기는 test_js_project 가 진짜 mcRead 로 본다). 표(MC.seq)도 진짜처럼 경로가 있을 때만 올린다 — 창은 지금 설정이 오기
// 전에 사람이 읽기를 시작했는지를 그것으로 안다(openModelChange, 2026-12-05 0937f1a 독립 재검증 sm-3)
const mcRead = (want, keep) => { log("mcRead", want ?? null, !!keep); if (String(want ?? $("#mc-path")?.value ?? "").trim()) MC.seq++; MC.pending = true; };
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
const BATCH_X = { source: "bulk", batch: "같은 자리 car→truck", at: "2026-12-05T10:00:00", images: 300 };
const BATCH_Y = { source: "bulk", batch: "같은 자리 car→bus", at: "2026-12-05T10:05:00", images: 200 };
// 서버의 일괄 수정 묶음 — 되돌린 묶음(REVERTED — 테스트가 되돌리기의 답을 줄 때 적는다)은 '취소: …' 줄이 붙는다
let AUDIT_BATCHES = [BATCH_X], REVERTED = [];
const auditBatches = () => [...AUDIT_BATCHES, ...REVERTED.map((b) => ({ source: "revert", batch: `취소: ${b}`, at: "t", images: 0 }))];
// 시나리오가 끝났는데 되돌리는 중(AUDIT.reverting)으로 남은 묶음 — reset 이 비우기 전에 적는다(테스트가 비었는지 본다). 비우기만 하면 저장
// 실패 뒤 남은 묶음이 어디에도 드러나지 않았다(2026-12-05 5935117 독립 검증 ma-2)
const LEFT_REVERTING = [];
// 서버 — 읽기는 바로 답하고, 바꾸기·만들기·적용·되돌리기(와 HOLD_PREVIEW·HOLD_HISTORY·HOLD_MODEL 이면 같은 자리 미리 보기·변경 기록·
// 지금 설정)는 테스트가 답할 때까지 기다린다
let PENDING = [], HOLD_PREVIEW = false, HOLD_HISTORY = false, HOLD_MODEL = false, HOLD_SAVE = false, HOLD_RELOAD = false;
let HOLD_NP_WEIGHTS = false;           // 새 프로젝트 창의 가중치 목록도 테스트가 답할 때까지(npWeightsCase)
let CUR_NEXT = null;                   // 이것이 있으면 지금 설정(GET model)은 이것 — 바꾸기가 끝난 뒤의 설정·시작 모델 파일이 있는 설정
const later = (url, body = null) => new Promise((resolve, reject) => PENDING.push({ url, body, resolve, reject }));
// 시작 모델 파일이 없는 설정 — 창이 경로 칸을 채우지도 읽지도 않는다. 코드가 채워 읽는 길(파일이 있는 흔한 경우)은 CUR_NEXT 로 base_exists
// 를 켜서 본다(mcFillCase — 2026-12-05 5935117 독립 검증 mp-3)
const CUR = { base: "weights/old.pt", base_exists: false, active: "models/best.pt", trained: true, classes: ["car"],
              class_map: {} };
const api = async (url, o = {}) => {
  log("api", url, o.method || "GET", o.body ?? null);
  if (url === "/api/model" && !o.method) return HOLD_MODEL ? later(url) : (CUR_NEXT ?? CUR);
  if (url === "/api/model/weights") return { weights: [] };
  if (url.startsWith("/api/history?") && !HOLD_HISTORY) return { batches: auditBatches(), entries: [] };
  if (url.endsWith("/same-place") && !HOLD_PREVIEW) return SP_PREVIEW;
  return later(url, o.body ?? null);
};
const rootApi = async (url, o = {}) => {
  log("rootApi", url, o.method || "GET");
  if (url === "/api/projects/weights") return HOLD_NP_WEIGHTS ? later(url) : { weights: [] };
  return later(url);
};
const tick = () => new Promise((r) => setTimeout(r, 0));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const sent = (url) => calls.filter((c) => (c[0] === "api" || c[0] === "rootApi") && c[1] === url && c[2] !== "GET").length;
const toasts = () => calls.filter((c) => c[0] === "toast").map((c) => [c[1], c[2]]);
function reset() {
  calls = []; PENDING = []; HOLD_PREVIEW = false; HOLD_HISTORY = false; HOLD_MODEL = false; HOLD_SAVE = false; HOLD_RELOAD = false;
  HOLD_NP_WEIGHTS = false;
  CUR_NEXT = null; CONFIRM = true;
  AUDIT_BATCHES = [BATCH_X]; REVERTED = [];
  if (AUDIT.reverting?.size) LEFT_REVERTING.push([...AUDIT.reverting]);     // 앞 시나리오가 남긴 것(ma-2)
  AUDIT.reverting?.clear();            // 앞 시나리오가 답을 끝내 주지 않은 되돌리기(옛 코드에는 없다)
  if (modalOpen()) closeModal();
  MC.busy = false; NP.busy = false;
  location.href = "";
}
function answer(a, i = 0) {
  const p = PENDING[i];
  if (!p) return;                      // 그 요청이 나가지 않았다(옛 코드·돌연변이) — 단언이 잡는다
  if (typeof a === "string") p.reject(new Error(a)); else p.resolve(a);
}
// pred 에 맞는 기다리는 요청 모두에 답한다 — 같은 것을 두 번 보내는 코드(옛 코드·돌연변이)에서도 하네스가 멈추지 않게
function answerAll(pred, a) {
  for (const p of PENDING.filter(pred)) { if (typeof a === "string") p.reject(new Error(a)); else p.resolve(a); }
}
// 답이 끝내 오지 않는 기다림(옛 코드·돌연변이가 다른 요청을 기다린다)은 ms 뒤 hung 으로, 예외로 끝난 시나리오(옛 코드·돌연변이가 없는
// 칸을 만진다)는 error 로 끝낸다 — 그 경우만 실패하고 하네스는 계속 돈다(3988424 독립 검증 ma-6: 전에는 예외를 잡지 않아 시나리오 하나의
// 예외로 출력이 없어져 모든 테스트가 픽스처 오류였다). 그 error·hung 은 모두 SETTLE_LOG 에도 적는다(테스트가 비었는지 본다) — 시나리오
// 안에서 기다린 처리기는 돌려받은 값을 시나리오가 버려, 브라우저에서는 처리되지 않는 예외(onclick·G 의 async 처리기는 아무도 기다리지
// 않는다)가 조용히 통과했다(2026-12-05 5935117 독립 검증 ma-5). where(부른 곳)는 실패할 때 보려는 것이다
const SETTLE_LOG = [];
function settle(p, ms = 3000) {
  let t;
  const where = String(new Error().stack ?? "").split("\n")[2]?.trim().replace(/\s*\(.*\)$/, "") ?? "";
  const note = (v) => { SETTLE_LOG.push({ where, ...v }); return v; };
  return Promise.race([Promise.resolve(p).catch((err) => note({ error: String(err?.message ?? err) })),
                       new Promise((r) => { t = setTimeout(() => r(note({ hung: true })), ms); })]).finally(() => clearTimeout(t));
}
"""

SCENARIOS = r"""
const PLAN = { editable: true, problems: [], aliases: {}, added: ["cone"], classes: ["car", "cone"], base: "weights/x.pt",
               effect: "다음 학습부터 이 모델에서 시작합니다" };
function mcReadDone(weights = "weights/x.pt") {   // 읽기가 끝난 것처럼(mcRead → mcRenderPlan → mcRenderFoot — mcRead 는 대역)
  MC.plan = PLAN; MC.weights = weights; MC.reading = ""; MC.pending = false;
  MC.planFor = JSON.stringify(mcBody());          // 그 미리 보기는 지금 고른 것의 답이다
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
                        weights: MC.weights, sel: [...MC.sel], drop: [...MC.drop], mine: [...MC.mine],
                        chosen: MC.chosen ?? null, typed: MC.typed ?? null, filled: MC.filled ? [...MC.filled] : null });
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
    if (how.startsWith("reopen_code")) {
      // 다시 연 창이 코드가 채운 지금 시작 모델(바꾸기 전 설정 — old.pt)을 읽은 것처럼: openModelChange 가 경로 칸에 채우고 읽는다(사람이
      // 고른 것이 아니다 — 대역의 지금 설정은 시작 모델 파일이 없어 그 길을 돌지 않으니 그대로 흉내 낸다)
      $("#mc-path").value = "weights/old.pt";
      mcReadDone("weights/old.pt");
    } else if (how !== "reopen_blank") mcReadDone();    // 그 창에서 모델을 읽은 것처럼(손대지 않은 채) — blank 는 아직 안 읽었다
    if (how === "reopen_code_edit" || how === "reopen_code_edit_typed") {
      // 그 모델의 클래스 하나를 받기로 골랐다(진짜 처리기) — 고른 모델은 없고 고친 줄만 있다
      MC.names = [{ id: 0, name: "car" }, { id: 1, name: "pylon" }];
      const as = Object.assign(mkEl(""), { value: "cone2" });
      as.classList.add("np-as");
      const row = { dataset: { id: "1" }, querySelector: () => as, classList: { toggle() {} } };
      as.closest = () => row;
      fire("#mc-list", "change", { type: "checkbox", checked: true, closest: () => row });
    }
    if (how === "reopen_code_typed" || how === "reopen_code_edit_typed") {   // 다음에 쓸 경로를 적기만 했다(읽지 않았다)
      const p = $("#mc-path"); p.value = "weights/z.pt"; fire("#mc-path", "input", p);
    }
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
      const p = $("#mc-path"); p.value = "weights/z.pt"; fire("#mc-path", "input", p);
    } else if (how === "reopen_find") {       // 찾기 칸에 치기만 했다 — 손댄 창이 아니다(목록을 거르기만 한다)
      const f = $("#mc-find"); f.value = "pyl"; fire("#mc-find", "input", f);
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
  // 바꾸기가 끝난 뒤의 지금 설정 — 바꾼 시작 모델(x.pt)의 파일이 있다(다시 연 창은 그것을 읽는다)
  if (how === "reopen_code_typed") CUR_NEXT = { ...CUR, base: "weights/x.pt", base_exists: true };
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
           reads: next.filter((c) => c[0] === "mcRead").map((c) => c.slice(1)),
           schedules: next.filter((c) => c[0] === "mcSchedule").map((c) => c.slice(1)),
           gets: next.filter((c) => c[0] === "api" && c[1] === "/api/model" && c[2] === "GET").length,
           renders: next.filter((c) => c[0] === "mcRenderPlan").length };
}

async function mcLateFirst() {
  // 창 A 를 열고 그 지금 설정(GET model)을 받기 전에 닫고 다시 연다(B — 바로 받는다). A 의 늦은 답(시작 모델 파일이 있는 옛 설정)은
  // B 에 쓰지 않는다 — 쓰면 B 의 지금 설정 줄·경로가 옛 설정이 되고 옛 시작 모델을 읽는다
  reset();
  HOLD_MODEL = true;
  const runA = openModelChange();             // PENDING[0]
  await tick();
  const gA = MODAL.seq;
  closeModal();
  HOLD_MODEL = false;
  await openModelChange();
  const gB = MODAL.seq;
  answer({ ...CUR, base: "weights/a.pt", base_exists: true }, 0);
  await runA;
  await tick(); await tick();
  return { gA, gB, open: modalOpen(), seq: MODAL.seq, base: MC.cur?.base ?? null, baseExists: MC.cur?.base_exists ?? null,
           path: $("#mc-path")?.value ?? null, reads: calls.filter((c) => c[0] === "mcRead").map((c) => c.slice(1)),
           weightLists: calls.filter((c) => c[0] === "api" && c[1] === "/api/model/weights").length };
}

// 경로 칸의 키 — 진짜 처리기(keydown)를 부른다
const pressKey = (key) => {
  for (const fn of $("#mc-path")?.listeners.keydown || []) fn({ key, keyCode: key === "Enter" ? 13 : 0, isComposing: false });
};
const mcReads = () => calls.filter((c) => c[0] === "mcRead").length;
// 다시 연 창 B 의 지금 설정 — 시작 모델 파일이 있다(base_path 는 서버가 그 파일을 적는 글 — 읽기의 답 path·가중치 목록과 같다). 이름만
// 적힌 시작 모델(old.pt — 서버의 글은 weights/old.pt)과 model.base 가 없는 설정(서버는 기본 weights/yolo26s.pt 를 쓴다)도 본다(2026-12-05
// 0937f1a 독립 재검증 sm-1)
const FILL_CUR = { pick_reading_spelled: { base: "old.pt" }, pick_failed_spelled: { base: "old.pt" },
                   nobase_pick: { base: "", base_path: "weights/yolo26s.pt" } };
async function mcFillCase(how) {
  // 시작 모델 파일이 있는 설정(2026-12-05 5935117 독립 검증 mp-1·mp-3·mp-5·mp-6) — 창 A 에서 x.pt 로 바꾸는 동안 다시 연 창 B 는 지금 시작
  // 모델(old.pt)을 경로 칸에 채우고 읽는다(코드가 고른 읽기 — 대역 mcRead 가 적고, 끝난 것은 mcReadDone 으로). 그 뒤 B 에서:
  //   untouched — 아무것도 안 했다 / read_same·enter_same·pick_same — 채운 그대로 '클래스 읽기'·Enter·목록에서 같은 파일 /
  //   enter_reading — 코드의 읽기가 도는 중(단추가 꺼졌다)에 Enter / typed_same — 같은 경로를 다시 적고 Enter /
  //   empty — 경로 칸을 비우고 '클래스 읽기' / alias — 지울 별칭 하나만 골랐다 / pick_other — 목록에서 다른 모델(y.pt)을 골랐다 /
  //   pick_reading_other·pick_reading_same·pick_reading_spelled — 코드의 읽기가 도는 중(단추가 꺼졌다)에 목록에서 다른 모델(y.pt)·같은
  //   파일(채운 글 그대로·이름만 적힌 old.pt 를 목록의 weights/old.pt 로)을 골랐다(0937f1a 독립 재검증 sm-5·sm-1) /
  //   pick_failed_spelled — 코드의 읽기가 실패한 뒤 목록에서 같은 파일 / nobase_pick — model.base 가 없는 설정: 코드는 아무것도
  //   읽지 않고(안내 글만) 사람이 목록에서 서버가 쓰는 기본 파일을 골랐다(sm-1).
  // 바꾸기가 끝난 뒤의 설정은 바꾼 시작 모델(x.pt, 파일 있음)이다
  reset();
  const g1 = await mcOpen();
  const run = mcApply();
  await tick();
  closeModal();
  CUR_NEXT = { ...CUR, base_exists: true, base_path: "weights/old.pt", ...FILL_CUR[how] };
  await openModelChange();                                    // B — 코드가 old.pt 를 채우고 읽기 시작했다
  const opened = { ...mcShot(), info: $("#mc-info")?.textContent ?? null, cur: $("#mc-cur")?.innerHTML ?? null,
                   reads: calls.filter((c) => c[0] === "mcRead").map((c) => c.slice(1)) };
  let entered = null, onPick = null, picked = null;           // 목록에서 고를 때 시작한 읽기의 수·그때의 MC.chosen
  const pickFromList = (path) => {
    const w = $("#mc-weights"), n = mcReads();
    w.value = path; w.onchange(); bubble("change", w);
    onPick = mcReads() - n; picked = MC.chosen;
  };
  if (how === "enter_reading") {
    MC.reading = "weights/old.pt"; $("#mc-read").disabled = true;    // 진짜 읽기처럼 — 읽는 동안 단추가 꺼진다(대역은 끄지 않는다)
    const n = mcReads(); pressKey("Enter"); entered = mcReads() - n;
    mcReadDone("weights/old.pt"); $("#mc-read").disabled = false;    // 코드의 읽기가 끝났다
  } else if (how === "pick_reading_other" || how === "pick_reading_same" || how === "pick_reading_spelled") {
    MC.reading = MC.cur.base; $("#mc-read").disabled = true;         // 코드의 읽기가 도는 중(진짜처럼 단추가 꺼졌다)
    pickFromList(how === "pick_reading_other" ? "weights/y.pt" : "weights/old.pt");
    mcReadDone($("#mc-weights").value); $("#mc-read").disabled = false;   // 고른 모델의 읽기가 끝났다(코드의 읽기는 그것이 버렸다)
  } else if (how === "pick_failed_spelled") {
    MC.reading = ""; MC.weights = ""; MC.pending = false;            // 코드의 읽기가 실패했다(서버가 잠깐 끊겼다 — 읽은 가중치 없음)
    pickFromList("weights/old.pt");
    mcReadDone("weights/old.pt");
  } else if (how === "nobase_pick") {
    pickFromList("weights/yolo26s.pt");                       // 코드가 읽은 것은 없다 — 목록에서 서버의 기본 파일을 골랐다
    mcReadDone("weights/yolo26s.pt");
  } else {
    mcReadDone("weights/old.pt");                             // 코드의 읽기가 끝났다
    const w = $("#mc-weights"), p = $("#mc-path");
    if (how === "read_same") $("#mc-read").onclick();
    else if (how === "enter_same") { const n = mcReads(); pressKey("Enter"); entered = mcReads() - n; }
    else if (how === "pick_same") { w.value = "weights/old.pt"; w.onchange(); bubble("change", w); }
    else if (how === "typed_pick_same") {    // 경로 칸에 다른 경로를 적은 뒤 목록에서 지금 시작 모델을 골랐다(목록이 경로 칸을 채운다)
      p.value = "weights/z.pt"; fire("#mc-path", "input", p);
      w.value = "weights/old.pt"; w.onchange(); bubble("change", w);
    }
    else if (how === "typed_same") { p.value = "weights/old.pt"; fire("#mc-path", "input", p); pressKey("Enter"); }
    else if (how === "empty") { p.value = ""; fire("#mc-path", "input", p); $("#mc-read").onclick(); }
    else if (how === "alias") fire("#mc-aliases", "change", Object.assign(mkEl(""), { checked: true, dataset: { alias: "k" } }));
    else if (how === "pick_other") { w.value = "weights/y.pt"; w.onchange(); bubble("change", w); }
    if (["read_same", "enter_same", "pick_same", "typed_same", "typed_pick_same"].includes(how)) mcReadDone("weights/old.pt");   // 그 다시 읽기가 끝났다
    if (how === "pick_other") mcReadDone("weights/y.pt");
  }
  const before = mcShot();
  const mark = calls.length;
  CUR_NEXT = { ...CUR, base: "weights/x.pt", base_exists: true, base_path: "weights/x.pt" };
  answer({ base: "weights/x.pt", added: ["cone"] });
  await run;
  await tick(); await tick();
  const next = calls.slice(mark);
  return { g1, opened, entered, onPick, picked, before, after: mcShot(),
           reads: next.filter((c) => c[0] === "mcRead").map((c) => c.slice(1)),
           gets: next.filter((c) => c[0] === "api" && c[1] === "/api/model" && c[2] === "GET").length };
}

async function mcEarlyRead(how) {
  // 창 A 에서 x.pt 로 바꾸는 동안 다시 연 창 B 에서, 지금 설정(GET model)이 오기 전에 경로 칸에 y.pt 를 적고 Enter 로 읽는다 — 그때는
  // '클래스 읽기' 가 켜져 있어 Enter 가 읽는다. how: reading — 그 읽기가 도는 중에 지금 설정(시작 모델 파일 있음)이 온다 /
  // reading_missing — 같은데 시작 모델 파일이 없는 설정 / done — 그 읽기가 끝난 뒤에 온다 / done_same — y.pt 대신 지금 시작 모델을 다른
  // 글(./weights/old.pt)로 읽었고, 그 답(서버가 지금 시작 모델이라고 — same)이 지금 설정보다 먼저 왔다(진짜 mcRead 처럼 고른 모델에서 뺀다).
  // 코드는 지금 시작 모델을 읽지 않고 안내 글로 덮지도 않는다 — 사람의 읽기가 그대로이고, 바꾸기가 끝나면 고른 모델(y.pt)은 다시 얹는
  // 읽기로 읽고 지금 시작 모델을 다시 읽은 창(done_same)은 새 설정으로 다시 연다(2026-12-05 0937f1a 독립 재검증 sm-3: 전에는 코드의 읽기가
  // 표를 올려 y.pt 의 읽기를 말없이 버렸고, 고른 모델은 남아 옛 시작 모델을 다시 얹는 읽기로 읽고 그리로 되돌리는 '바꾸기' 를 켰다)
  reset();
  const g1 = await mcOpen();
  const run = mcApply();                                      // PENDING[0] — 바꾸기
  await tick();
  closeModal();
  HOLD_MODEL = true;
  const openB = openModelChange();                            // PENDING[1] — B 의 지금 설정
  await tick();
  const mine = how === "done_same" ? "./weights/old.pt" : "weights/y.pt";
  const p = $("#mc-path"); p.value = mine; fire("#mc-path", "input", p);
  const n = mcReads(); pressKey("Enter"); const entered = mcReads() - n;
  const early = { chosen: MC.chosen };
  const READING = "클래스를 읽는 중… (처음에는 몇 초 걸립니다)";
  if (how === "done") mcReadDone("weights/y.pt");           // 그 읽기가 지금 설정보다 먼저 끝났다
  else if (how === "done_same") { MC.chosen = false; mcReadDone("weights/old.pt"); }   // 답이 same — 진짜 mcRead 처럼
  else { MC.reading = "weights/y.pt"; $("#mc-read").disabled = true; $("#mc-info").textContent = READING; }   // 진짜 읽기처럼
  const mark0 = calls.length;
  HOLD_MODEL = false;
  answer({ ...CUR, base_exists: how !== "reading_missing", base_path: how !== "reading_missing" ? "weights/old.pt" : "" }, 1);
  await openB;
  const opened = { ...mcShot(), info: $("#mc-info")?.textContent ?? null,
                   reads: calls.slice(mark0).filter((c) => c[0] === "mcRead").map((c) => c.slice(1)) };
  if (!how.startsWith("done")) { mcReadDone("weights/y.pt"); $("#mc-read").disabled = false; }    // 사람의 읽기가 끝났다
  const before = mcShot();
  const mark = calls.length;
  CUR_NEXT = { ...CUR, base: "weights/x.pt", base_exists: true, base_path: "weights/x.pt" };
  answer({ base: "weights/x.pt", added: ["cone"] }, 0);
  await run;
  await tick(); await tick();
  const next = calls.slice(mark);
  return { g1, entered, early, opened, reading: READING, before, after: mcShot(),
           reads: next.filter((c) => c[0] === "mcRead").map((c) => c.slice(1)),
           gets: next.filter((c) => c[0] === "api" && c[1] === "/api/model" && c[2] === "GET").length };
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
  let reopened = null, again = null, stay = null, waited = null;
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
    waited = npShot();          // 다시 열지 않은 그대로 — 만드는 동안 다시 연 창이면 그 창의 단추가 풀렸는가(npCreate 의 타이머가 그린다)
    await openNewProject();
    npPick("cones2");
    stay = npShot();
  }
  return { g1, during, reopened, again, after, waited, stay };
}

// 새 프로젝트 창을 열고(가중치 목록 요청 A) 닫았다가 다시 연다(요청 B). B 의 목록이 먼저 와 사람이 골랐는데 A 의 늦은 답(성공·실패)이
// 새 창의 칸을 덮으면 안 된다(2026-12-09 Gemini 묶음 15 P3 — 전에는 '칸이 있는가' 만 보아 덮었다)
async function npWeightsCase(late) {
  reset();
  HOLD_NP_WEIGHTS = true;
  const runA = openNewProject();                       // PENDING[0]
  await tick();
  closeModal();
  const runB = openNewProject();                       // PENDING[1]
  await tick();
  answer({ weights: [{ path: "weights/b.pt", size: 1, uses: [] }] }, 1);
  await runB;
  const mine = $("#np-weights").innerHTML;
  answer(late, 0);
  await runA;
  return { mine, after: $("#np-weights").innerHTML, open: modalOpen() };
}

async function spCase(how, ans) {
  reset();
  const before = UNHANDLED.length;
  S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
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
    S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.7, cy: 0.7, w: 0.1, h: 0.1, cls: 2, cls0: 0 }] };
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

async function spCovered(how) {
  // G 를 누르고 저장을 기다리는 사이 — 그대로(same)·변경 기록을 열었다(other)·다른 이미지로 갔다(moved). 저장이 끝나도 그새 연 창을
  // 같은 자리 창으로 덮지 않고, 다른 이미지면 열지 않는다(modal-app-4)
  reset();
  S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
  HOLD_SAVE = true;
  const run = openSamePlace();                         // PENDING[0] = 저장
  await tick();
  if (how === "other") { await openAudit("shrunk"); await tick(); }
  else if (how === "moved") S = { cur: { id: 8 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 2, cls0: 0 }] };
  const g1 = MODAL.seq;
  answer(true, 0);
  await run;
  await tick(); await tick();
  return { g1, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, audit: !!$("#audit-body"),
           previews: calls.filter((c) => c[0] === "api" && String(c[1]).endsWith("/same-place")).map((c) => c[1]),
           toasts: toasts() };
}

async function spTwice() {
  // G 를 누르고 저장을 기다리는 사이 G(또는 같은 자리 단추)를 한 번 더 — 둘째는 버리고 첫째가 연다. 둘째가 첫째의 창을 '다른 창' 이라고
  // 알리지 않는다. 저장이 실패한 뒤에도 G 는 다시 먹는다(기다리는 표시가 남지 않는다 — 3988424 독립 검증 ma-3)
  reset();
  S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
  HOLD_SAVE = true;
  const g0 = MODAL.seq;
  const first = openSamePlace();
  await tick();
  const second = openSamePlace();
  await tick();
  const saves = calls.filter((c) => c[0] === "save").length;
  answerAll((p) => p.url === "save", true);
  await settle(first); await settle(second);
  await tick(); await tick();
  const twice = { saves, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent,
                  previews: sent("/api/images/7/same-place"), toasts: toasts() };
  // 창을 닫고 G — 저장이 실패하면 열지 않고, 그다음 G 는 다시 먹는다
  closeModal();
  PENDING = [];
  const failed = openSamePlace();
  await tick();
  answerAll((p) => p.url === "save", false);
  await settle(failed);
  HOLD_SAVE = false;
  await settle(openSamePlace());
  await tick();
  return { g0, twice, after: { open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent,
                               previews: sent("/api/images/7/same-place") } };
}

const SP_A = { grp: "g1", group_size: 300, matched: 120, to_change: 120, already: 0, by_class: { car: 120 },
               by_split: { train: 120 }, by_status: { approved: 120 }, ids: [1, 2], token: "tok-A" };
const SP_B = { grp: "g2", group_size: 3, matched: 3, to_change: 3, already: 0, by_class: { car: 3 },
               by_split: { train: 1, val: 2 }, by_status: { approved: 3 }, ids: [5, 6, 8], token: "tok-B" };
async function spStale(lateA = SP_A) {     // lateA — 앞 창의 늦은 답(글이면 오류)
  // 박스 A(car→truck)로 연 창을 미리 보기를 받기 전에 닫고 박스 B(car→bus)로 다시 연다 — B 의 미리 보기가 먼저, A 의 것이 늦게 온다
  reset();
  HOLD_PREVIEW = true;
  S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.5, cy: 0.5, w: 0.2, h: 0.2, cls: 1, cls0: 0 }] };
  await openSamePlace();
  const gA = MODAL.seq;
  closeModal();
  S = { cur: { id: 7 }, sel: 0, classes: ["person", "bicycle", "car"], boxes: [{ cx: 0.7, cy: 0.7, w: 0.1, h: 0.1, cls: 2, cls0: 0 }] };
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
  // 변경 기록 → 일괄 수정 묶음에서 되돌리기를 누르고 답을 기다리는 사이 — 그대로 둔다·닫는다·다른 창을 연다·변경 기록을 다른 보기로
  // 다시 연다(view — 그 보기를 일괄 수정 묶음으로 바꾸지 않는다)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  if (how === "close") closeModal();
  else if (how === "other") { closeModal(); openModal("다른 창", `<div id="other-box"></div>`); }
  else if (how === "view") { closeModal(); await openAudit("shrunk"); await tick(); }
  answer({ reverted: 300, skipped: 0 });
  await run;
  await tick(); await tick();
  return { g1, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, other: !!$("#other-box"), ...auditView(),
           reverts: sent("/api/history/batch/revert"), toasts: toasts() };
}

// 변경 기록 창의 보기 — 보기 칸·마지막으로 받은 기록 주소·묶음 표(되돌리기 단추 수·'되돌림' 수)
const histories = () => calls.filter((c) => c[0] === "api" && String(c[1]).startsWith("/api/history?"));
const auditView = () => ({ mode: $("#audit-mode")?.value ?? null, histories: histories().length,
                           lastUrl: histories().at(-1)?.[1] ?? null, body: $("#audit-body")?.innerHTML ?? null,
                           buttons: $("#audit-body")?.kids.length ?? null,
                           undone: (String($("#audit-body")?.innerHTML ?? "").match(/되돌림<\/span>/g) || []).length });

async function auditTwo() {
  // 같은 변경 기록 창에서 묶음 X 를 되돌리는 동안 Y 도 되돌린다 — 서버는 X 를 먼저 끝낸다. X 가 끝나 목록을 새로 열 때 Y 는 아직
  // 쓰는 중이라 되돌리기 단추로 남는다 — Y 가 끝나면 그 목록도 새로 받아야 한다(modal-app-1)
  reset();
  S = { cur: null };
  AUDIT_BATCHES = [BATCH_X, BATCH_Y];
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const [bx, by] = $("#audit-body").kids;
  const runX = bx.onclick();
  await tick();
  const xOff = bx.disabled;              // 도는 동안 그 단추는 꺼진다
  bx.onclick();                          // 다시 눌러도 — 두 번 보내지 않는다
  await tick();
  const runY = by.onclick();
  await tick();
  const sentBoth = sent("/api/history/batch/revert");
  const of = (b) => (p) => p.url === "/api/history/batch/revert" && p.body?.batch === b.batch;
  REVERTED.push(BATCH_X.batch);
  answerAll(of(BATCH_X), { reverted: 300, skipped: 0 });
  await settle(runX);
  await tick(); await tick();
  const mid = { seq: MODAL.seq, ...auditView() };
  // 새로 받은 목록의 Y 단추 — 아직 되돌리는 중이라 꺼져 있고, 눌러도 다시 보내지 않는다(3988424 독립 검증 ma-1 — 전에는 켜진 채 나와
  // 같은 묶음을 또 되돌렸다). 옛 코드에서는 그 요청이 기다리므로 기다리지 않고 누른다
  const yAgain = $("#audit-body")?.kids[0];
  Object.assign(mid, { yOff: yAgain?.disabled ?? null, yText: yAgain?.textContent ?? null });
  const runY2 = yAgain?.onclick();
  await tick();
  mid.sentAgain = sent("/api/history/batch/revert");
  REVERTED.push(BATCH_Y.batch);
  answerAll(of(BATCH_Y), { reverted: 200, skipped: 0 });
  await settle(runY); await settle(runY2 ?? null);
  await tick(); await tick();
  return { g1, xOff, sentBoth, mid, after: { open: modalOpen(), seq: MODAL.seq, ...auditView() }, toasts: toasts(),
           lists: calls.filter((c) => c[0] === "loadImageList").length, galleries: calls.filter((c) => c[0] === "galleryLoad").length };
}

// 누른 단추의 꺼짐·글 — 도는 동안 '되돌리는 중…', 실패하면 다시 켠 '되돌리기'(5935117 독립 검증 ma-4: 글을 한 번도 보지 않아 실패 뒤 켜진
// 단추에 '되돌리는 중…' 이 남아도 몰랐다)
const btnShot = (b) => ({ off: b?.disabled ?? null, text: b?.textContent ?? null });

async function auditRevertFails() {
  // 되돌리기가 실패하면 그 단추를 다시 켠다(다시 누를 수 있게)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const b = $("#audit-body").kids[0];
  const run = b.onclick();
  await tick();
  const during = btnShot(b);
  answer("묶음을 찾지 못했습니다", 0);
  await run;
  return { during, after: btnShot(b), toasts: toasts() };
}

async function auditSaveFails() {
  // 되돌리기 전에 지금 이미지 저장이 실패하면 보내지 않고 그 단추를 다시 켠다(다시 누를 수 있게). 그 묶음은 되돌리는 중으로 남지 않아 닫고
  // 다시 연 목록에서도 켜진 '되돌리기' 이고 누르면 보낸다(2026-12-05 5935117 독립 검증 ma-2: 저장 실패 갈래를 고치기 전 줄로 되돌려도
  // 테스트가 몰랐다 — 그러면 묶음이 되돌리는 중에 남아, 다시 켠 단추를 눌러도 보내지 않고 다시 연 목록에서는 꺼져 페이지를 새로 고칠
  // 때까지 되돌릴 수 없었다)
  reset();
  S = { cur: null };
  HOLD_SAVE = true;
  await openAudit("bulk");
  await tick();
  const b = $("#audit-body").kids[0];
  const run = b.onclick();
  await tick();
  const during = btnShot(b);
  answerAll((p) => p.url === "save", false);
  await settle(run);
  const after = btnShot(b), reverts = sent("/api/history/batch/revert");
  HOLD_SAVE = false;
  closeModal();
  await openAudit("bulk");
  await tick();
  const k = $("#audit-body")?.kids[0];
  const reopened = btnShot(k);
  const again = k?.onclick();                          // 다시 연 목록에서 누른다 — 이번에는 보낸다
  await tick();
  const sentAgain = sent("/api/history/batch/revert");
  REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, { reverted: 300, skipped: 0 });
  await settle(again ?? null);
  await tick(); await tick();
  return { during, after, reverts, reopened, sentAgain, toasts: toasts() };
}

async function auditReopenWhileSaving(saved) {    // saved — 되돌리기 앞의 지금 이미지 저장의 답
  // 되돌리기를 누르고 그 앞의 저장을 기다리는 사이 변경 기록을 닫고 일괄 수정 묶음 보기로 다시 열었다 — 그 묶음은 누른 때부터 되돌리는
  // 중이라 다시 연 목록에서도 꺼진 '되돌리는 중…' 이고, 눌러도 저장·되돌리기를 또 보내지 않는다. 저장이 되면 되돌리기는 한 번만 나간다.
  // 저장이 실패하면 다시 연 목록을 새로 받아 그 묶음이 켜진 '되돌리기' 로 돌아오고, 누르면 보낸다(2026-12-05 0937f1a 독립 재검증
  // audit-dialog-1: auditSaveFails 는 저장이 끝난 뒤에야 다시 열어서, 되돌리는 중으로 치기를 저장 뒤로 옮기거나(다시 연 목록이 켜진
  // 단추로 그려, 누르면 저장·되돌리기를 두 번 보냈다) 실패 갈래가 다시 연 목록을 새로 받지 않게 해도(그 목록에 꺼진 '되돌리는 중…' 이
  // 남아 눌러도 보내지 않았다 — 닫고 다시 열어야 켜졌다) 테스트가 몰랐다)
  reset();
  S = { cur: null };
  HOLD_SAVE = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();      // 저장을 기다린다
  await tick();
  closeModal();
  await openAudit("bulk");                             // 저장을 기다리는 사이 다시 연 창 — 기록은 바로 온다
  await tick();
  const g2 = MODAL.seq;
  const k = $("#audit-body")?.kids[0];
  const reopened = btnShot(k);
  const run2 = k?.onclick();                           // 그 단추를 누른다(돌연변이에서는 저장을 또 기다린다 — 기다리지 않는다)
  await tick();
  const pressed = { saves: calls.filter((c) => c[0] === "save").length, reverts: sent("/api/history/batch/revert") };
  HOLD_SAVE = false;
  answerAll((p) => p.url === "save", saved);
  await tick(); await tick();
  let shown = null, run3 = null;
  if (!saved) {                                        // 저장이 실패했다 — 그 목록의 단추를 누른다(새로 받아 켜졌으면 보낸다)
    shown = drawnBatches();
    run3 = $("#audit-body")?.kids[0]?.onclick();
    await tick();
  }
  const sentRevert = sent("/api/history/batch/revert");
  const reverts = PENDING.filter(isRevert);
  REVERTED.push(BATCH_X.batch);
  reverts[0]?.resolve({ reverted: 300, skipped: 0 });
  // 또 보냈다면(돌연변이) — 되돌린 묶음을 또 되돌리면 서버가 주는 답(모두 건너뛴다 — store.revert_batch)
  for (const p of reverts.slice(1)) p.resolve({ reverted: 0, skipped: 300 });
  await settle(run); await settle(run2 ?? null); await settle(run3 ?? null);
  await tick(); await tick();
  return { g1, g2, reopened, pressed, shown, sentRevert, after: { open: modalOpen(), ...drawnBatches(), ...auditView() },
           toasts: toasts() };
}

async function auditSaveFailCase(how) {
  // 되돌리기 앞의 지금 이미지 저장을 기다리는 사이 변경 기록을 닫았다(close)·다른 창을 열었다(other)·변경 기록을 다른 보기로 다시
  // 열었다(view) — 저장이 실패하면 보내지 않고 그 창을 그대로 둔다(변경 기록으로 덮거나, 닫아 둔 변경 기록을 다시 열거나, 그 보기를 일괄
  // 수정 묶음으로 바꾸지 않는다). 다음에 연 목록에서 그 묶음은 켜진 '되돌리기' 이고 누르면 보낸다(2026-12-05 0937f1a 독립 재검증
  // audit-dialog-1: 저장 실패 갈래는 누른 창이 그대로인 것(auditSaveFails)과 다시 연 일괄 수정 묶음 보기(auditReopenWhileSaving)만 보아서,
  // 그 갈래를 그 자리 줄로 풀어 쓰며 새로 받기 조건(modalIs(AUDIT.dlg)·보기)을 빼거나 줄여도 테스트가 몰랐다 — 그 판은 닫아 둔 변경 기록을
  // 다시 열거나, 다른 창을 변경 기록으로 덮거나, 다른 보기를 일괄 수정 묶음으로 바꿨다. 못 되돌린 갈래의 같은 경우는 auditFailCase 가 본다)
  reset();
  S = { cur: null };
  HOLD_SAVE = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();      // 저장을 기다린다
  await tick();
  if (how === "close") closeModal();
  else if (how === "other") { closeModal(); openModal("다른 창", `<div id="other-box"></div>`); }
  else if (how === "view") { closeModal(); await openAudit("shrunk"); await tick(); }
  HOLD_SAVE = false;
  answerAll((p) => p.url === "save", false);           // 저장이 실패했다
  await settle(run);
  await tick(); await tick();
  const res = { g1, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, other: !!$("#other-box"), ...auditView(),
                saves: calls.filter((c) => c[0] === "save").length, reverts: sent("/api/history/batch/revert") };
  if (modalOpen()) closeModal();
  await openAudit("bulk");
  await tick();
  const k = $("#audit-body")?.kids[0];
  const reopened = btnShot(k);
  const again = k?.onclick();                          // 다음에 연 목록에서 누른다 — 이번에는 보낸다
  await tick();
  const sentAgain = sent("/api/history/batch/revert");
  REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, { reverted: 300, skipped: 0 });
  await settle(again ?? null);
  await tick(); await tick();
  return { ...res, reopened, sentAgain, toasts: toasts() };
}

async function auditFailCase(how) {
  // 되돌리기가 실패했는데 그새 변경 기록을 닫았다(close)·다른 창을 열었다(other)·변경 기록을 다른 보기로 다시 열었다(view) — 알리기만 하고
  // 그 창을 변경 기록으로 덮거나, 닫아 둔 변경 기록을 다시 열거나, 그 보기를 일괄 수정 묶음으로 바꾸지 않는다. 다음에 열면 그 묶음은 켜진
  // '되돌리기' 다(2026-12-05 5935117 독립 검증 ma-3: 실패 갈래의 새로 받기 조건을 빼거나 줄여도 테스트가 몰랐다 — 성공 갈래만 auditCase 가 본다)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  if (how === "close") closeModal();
  else if (how === "other") { closeModal(); openModal("다른 창", `<div id="other-box"></div>`); }
  else if (how === "view") { closeModal(); await openAudit("shrunk"); await tick(); }
  answerAll(isRevert, "묶음을 찾지 못했습니다");
  await run;
  await tick(); await tick();
  const res = { g1, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, other: !!$("#other-box"), ...auditView(),
                reverts: sent("/api/history/batch/revert"), toasts: toasts() };
  closeModal();
  await openAudit("bulk");
  await tick();
  return { ...res, reopened: btnShot($("#audit-body")?.kids[0]) };
}

async function auditReloadClose() {
  // 되돌리기가 끝나고 지금 이미지를 다시 읽는 사이(S.cur 가 있다) 창을 닫았다 — 닫아 둔 변경 기록을 다시 열지 않는다(modal-app-2)
  reset();
  S = { cur: { id: 7 } };
  HOLD_RELOAD = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  answer({ reverted: 300, skipped: 0 }, 0);           // PENDING[0] = 되돌리기
  await tick(); await tick();
  const reloading = calls.filter((c) => c[0] === "reload").length;
  closeModal();
  answer(undefined, 1);                                // PENDING[1] = 지금 이미지 다시 읽기
  await run;
  await tick(); await tick();
  return { g1, reloading, open: modalOpen(), seq: MODAL.seq, histories: histories().length };
}

async function auditReloadReopen(how, answerWith) {    // how — 서버의 답이 올 때의 창, answerWith — 되돌리기의 답
  // auditReloadClose 의 짝 — 이미지를 연 채(S.cur) 되돌리고 서버의 답이 온 뒤, 지금 이미지를 다시 읽는 사이 일괄 수정 묶음 보기를 다시
  // 열었다(서버의 답 뒤에 연 창 — 기록은 바로 온다). 답이 올 때의 창은 누른 그 보기 그대로(open)·닫음(close)·다른 창(other)·변경 기록의
  // 다른 보기(view)다. 되돌린 장이 없으면(서버가 '취소:' 줄을 안 쓴다) 그 묶음은 다시 읽기가 끝날 때까지 꺼진 '되돌리는 중…' 이고 눌러도
  // 보내지 않는다. 다시 읽기가 끝나면 지금 열린 그 창의 목록을 새로 받아 켜진 '되돌리기' 로 돌아오고, 누르면 보낸다. 되돌렸으면 새로 받은
  // 목록에서 '되돌림'(2026-12-05 0937f1a 독립 재검증 audit-dialog-2: 답이 온 뒤·다시 읽기가 끝나기 전에 연 창을 어느 시나리오도 만들지
  // 않아, (1) 새로 받을지를 답을 받던 때의 창이나 그때 일괄 수정 묶음 보기가 열려 있었는지로 정해도 — 그 판은 다시 연 목록에 0장을 되돌린
  // 묶음을 꺼진 '되돌리는 중…' 으로 남겨 눌러도 보내지 않았다, 닫고 다시 열어야 켜졌다 — (2) 답이 올 때 변경 기록이 열려 있지 않으면
  // 되돌리는 중에서 바로 빼도 — 그 판은 다시 읽는 사이 다시 연 목록에 켜진 '되돌리기' 를 그려 누르면 같은 묶음을 또 보냈다 — 테스트가
  // 몰랐다. 답이 올 때의 창을 넷으로 나눈 것은 (1)의 뒤 것과 (2)가 그 보기가 열린 채 답이 오면 바른 판과 똑같이 돌아서다)
  reset();
  S = { cur: { id: 7 } };
  HOLD_RELOAD = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  if (how === "close") closeModal();
  else if (how === "other") { closeModal(); openModal("다른 창", `<div id="other-box"></div>`); }
  else if (how === "view") { closeModal(); await openAudit("shrunk"); await tick(); }
  if (answerWith.reverted) REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, answerWith);                     // 서버의 답 — 지금 이미지를 다시 읽는 중(기다린다)
  await tick(); await tick();
  const reloading = PENDING.filter((p) => p.url === "reload").length;
  if (modalOpen()) closeModal();
  await openAudit("bulk");
  await tick();
  const g2 = MODAL.seq;
  const during = drawnBatches();
  const run2 = $("#audit-body")?.kids[0]?.onclick();   // 그 단추(있으면)를 누른다 — 보내지 않는다
  await tick();
  const sentDuring = sent("/api/history/batch/revert");
  // 또 보냈다면(옛 코드) — 그 묶음을 또 되돌리면 서버가 주는 답(지금 박스가 일괄 수정 직후와 달라 모두 건너뛴다 — store.revert_batch)
  answerAll(isRevert, { reverted: 0, skipped: 300 });
  await tick(); await tick();
  answerAll((p) => p.url === "reload", undefined);     // 다시 읽기가 끝났다
  await settle(run); await settle(run2 ?? null);
  await tick(); await tick();
  const after = drawnBatches();
  const run3 = $("#audit-body")?.kids[0]?.onclick();   // 다시 켜진 단추(있으면)를 누른다 — 이번에는 보낸다
  await tick();
  const sentAfter = sent("/api/history/batch/revert");
  HOLD_RELOAD = false;
  answerAll(isRevert, answerWith);
  await settle(run3 ?? null);
  await tick(); await tick();
  return { g1, g2, reloading, during, sentDuring, after, sentAfter, toasts: toasts() };
}

const isRevert = (p) => p.url === "/api/history/batch/revert";
async function auditReopenWhileReverting(failWith = null) {   // failWith — 되돌리기의 답이 오류면 그 글
  // 묶음 X 를 되돌리는 사이 변경 기록을 닫고 일괄 수정 묶음 보기로 다시 연다 — X 는 아직 되돌리는 중이라 꺼진 단추로 그리고 눌러도 두 번
  // 보내지 않는다. X 가 끝나면 다시 연 목록을 새로 받고, 못 되돌렸으면 새로 받은 목록에서 X 단추가 다시 켜진다(3988424 독립 검증 ma-1)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  closeModal();
  await openAudit("bulk");
  await tick();
  const again = $("#audit-body")?.kids[0];
  const reopened = { seq: MODAL.seq, off: again?.disabled ?? null, text: again?.textContent ?? null };
  const run2 = again?.onclick();                       // 옛 코드에서는 둘째 되돌리기를 기다린다 — 기다리지 않는다
  await tick();
  const sentAgain = sent("/api/history/batch/revert");
  if (!failWith) REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, failWith ?? { reverted: 300, skipped: 0 });
  await settle(run); await settle(run2 ?? null);
  await tick(); await tick();
  const last = $("#audit-body")?.kids[0];
  return { g1, reopened, sentAgain, toasts: toasts(),
           after: { open: modalOpen(), seq: MODAL.seq, ...auditView(), off: last?.disabled ?? null, text: last?.textContent ?? null } };
}

async function auditReloadFails() {
  // 되돌리기는 됐는데 지금 이미지를 다시 읽지 못했다 — '되돌리기 실패' 가 아니라 다시 읽지 못했다고 알리고, 단추를 다시 켜지 않고(같은
  // 묶음을 또 되돌리지 않게) 목록은 새로 받는다(3988424 독립 검증 ma-2)
  reset();
  S = { cur: { id: 7 } };
  HOLD_RELOAD = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const b = $("#audit-body").kids[0];
  const run = b.onclick();
  await tick();
  REVERTED.push(BATCH_X.batch);
  answer({ reverted: 300, skipped: 0 }, 0);           // PENDING[0] = 되돌리기
  await tick(); await tick();
  answerAll((p) => p.url === "reload", "이미지를 찾지 못했습니다");
  await settle(run);
  await tick(); await tick();
  return { g1, off: b.disabled, open: modalOpen(), seq: MODAL.seq, ...auditView(), reverts: sent("/api/history/batch/revert"),
           toasts: toasts() };
}

async function auditReopenHeld() {
  // 묶음 X 를 되돌리는 사이 변경 기록을 닫고 일괄 수정 묶음 보기로 다시 열었는데 그 창의 기록이 아직 오지 않았다(서버가 되돌리기 전에
  // 읽은 기록이 늦게 온다) — X 가 끝나면 그 창도 지금 열린 일괄 수정 묶음 보기라 목록을 새로 받고, 옛 기록은 그리지 않는다(AUDIT 는 창을
  // 열 때 적는다 — 받은 뒤에 적으면 닫은 앞 창을 보고 새로 받지 않아 X 를 되돌릴 수 있는 것으로 그렸다, 3988424 독립 검증 ma-4)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  closeModal();
  HOLD_HISTORY = true;
  const reopen = openAudit("bulk");                    // 다시 연 창의 기록 — 기다린다
  await tick();
  const g2 = MODAL.seq;
  REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, { reverted: 300, skipped: 0 });
  await settle(run);
  await tick(); await tick();
  const refreshed = MODAL.seq;
  const hist = PENDING.filter((p) => p.url.startsWith("/api/history?"));
  for (const p of hist.slice(1)) p.resolve({ batches: auditBatches(), entries: [] });   // 새로 받은 목록(있으면)이 먼저
  hist[0]?.resolve({ batches: [BATCH_X], entries: [] });                                // 되돌리기 전에 읽은 기록이 늦게
  await settle(reopen);
  await tick(); await tick();
  return { g1, g2, refreshed, open: modalOpen(), seq: MODAL.seq, ...auditView(), toasts: toasts() };
}

const isHistory = (p) => p.url.startsWith("/api/history?");
// 그려진 일괄 수정 묶음 표 — 단추 수·첫 단추의 꺼짐과 글·'되돌림' 수
const drawnBatches = () => ({ seq: MODAL.seq, buttons: $("#audit-body")?.kids.length ?? null,
                              ...btnShot($("#audit-body")?.kids[0]), undone: auditView().undone });

async function auditHeldWhileReloading() {
  // 이미지를 연 채(S.cur) 묶음 X 를 되돌리는 사이 변경 기록을 닫고 일괄 수정 묶음 보기로 다시 열었다 — 그 창의 기록은 서버가 되돌리기 전에
  // 읽은 것이고, X 의 답이 먼저 와 지금 이미지를 다시 읽는 동안 온다. X 는 아직 꺼진 '되돌리는 중…' 이고 눌러도 보내지 않는다. 다시 읽기가
  // 끝나면 목록을 새로 받는다(2026-12-05 5935117 독립 검증 ma-1: 답을 받자마자 되돌리는 중에서 빼서 그 기록이 X 를 켜진 '되돌리기' 로
  // 그렸고, 누르면 같은 묶음을 또 보내 '되돌림 0장 · 그 뒤 고쳐서 건너뜀 300장' 이 떴다 — auditReopenHeld 는 S.cur 가 없어 이 기다림이 없다)
  reset();
  S = { cur: { id: 7 } };
  HOLD_RELOAD = true;
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  closeModal();
  HOLD_HISTORY = true;
  const reopen = openAudit("bulk");                    // 다시 연 창의 기록 — 기다린다(서버가 되돌리기 전에 읽는다)
  await tick();
  const g2 = MODAL.seq;
  REVERTED.push(BATCH_X.batch);
  answerAll(isRevert, { reverted: 300, skipped: 0 });  // 서버가 되돌렸다 — 지금 이미지를 다시 읽는 중(기다린다)
  await tick(); await tick();
  const reloading = PENDING.filter((p) => p.url === "reload").length;
  for (const p of PENDING.filter(isHistory)) p.resolve({ batches: [BATCH_X], entries: [] });   // 되돌리기 전에 읽은 기록이 이제 온다
  await settle(reopen);
  await tick();
  const drawn = drawnBatches();
  const again = $("#audit-body")?.kids[0]?.onclick();  // 사람이 그 단추를 누른다(확인 창은 '예')
  await tick();
  const sentAgain = sent("/api/history/batch/revert");
  HOLD_RELOAD = false; HOLD_HISTORY = false;
  answerAll(isRevert, { reverted: 0, skipped: 300 });  // 또 보냈다면(옛 코드) — 이미 되돌린 묶음에 서버가 주는 답(store.revert_batch)
  answerAll((p) => p.url === "reload", undefined);     // 지금 이미지를 다 읽었다 — 목록을 새로 받는다(서버가 되돌린 뒤의 기록)
  await settle(run); await settle(again ?? null);
  await tick(); await tick();
  return { g1, g2, reloading, drawn, sentAgain, after: { open: modalOpen(), ...drawnBatches(), ...auditView() },
           toasts: toasts() };
}

async function auditTwoWhileReloading() {
  // 이미지를 연 채 같은 창에서 X·Y 를 연달아 되돌린다. X 가 끝나(지금 이미지 다시 읽기까지) 목록을 새로 받는데 그 기록은 서버가 Y 를 쓰기
  // 전에 읽었고, Y 의 답이 먼저 와 Y 의 다시 읽기를 기다리는 동안 온다 — Y 는 아직 꺼진 '되돌리는 중…' 이고 눌러도 보내지 않는다. Y 의
  // 다시 읽기가 끝나면 목록을 또 새로 받는다(2026-12-05 5935117 독립 검증 ma-1 — 사람이 다시 열지 않아도 생겼다. auditTwo 는 S.cur 가 없다)
  reset();
  S = { cur: { id: 7 } };
  HOLD_RELOAD = true;
  AUDIT_BATCHES = [BATCH_X, BATCH_Y];
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const [bx, by] = $("#audit-body").kids;
  const runX = bx.onclick();
  await tick();
  const runY = by.onclick();
  await tick();
  const of = (b) => (p) => isRevert(p) && p.body?.batch === b.batch;
  REVERTED.push(BATCH_X.batch);
  answerAll(of(BATCH_X), { reverted: 300, skipped: 0 });   // X 가 끝났다 — X 의 다시 읽기를 기다린다
  await tick(); await tick();
  HOLD_HISTORY = true;
  answerAll((p) => p.url === "reload", undefined);         // X 의 다시 읽기가 끝나 목록을 새로 받는다(그 기록은 기다린다)
  await tick(); await tick();
  const g2 = MODAL.seq;
  REVERTED.push(BATCH_Y.batch);
  answerAll(of(BATCH_Y), { reverted: 200, skipped: 0 });   // Y 가 끝났다 — Y 의 다시 읽기를 기다린다
  await tick(); await tick();
  // 새로 받은 목록의 기록 — 서버가 Y 를 쓰기 전에 읽었다(X 만 '취소:' 줄이 있다)
  const stale = { batches: [BATCH_X, BATCH_Y, { source: "revert", batch: `취소: ${BATCH_X.batch}`, at: "t", images: 0 }], entries: [] };
  for (const p of PENDING.filter(isHistory)) p.resolve(stale);
  await tick(); await tick();
  const drawn = drawnBatches();
  const again = $("#audit-body")?.kids[0]?.onclick();      // 그 Y 단추를 누른다(확인 창은 '예')
  await tick();
  const sentAgain = sent("/api/history/batch/revert");
  HOLD_RELOAD = false; HOLD_HISTORY = false;
  answerAll(isRevert, { reverted: 0, skipped: 200 });      // 또 보냈다면(옛 코드)
  answerAll((p) => p.url === "reload", undefined);         // Y 의 다시 읽기가 끝나 목록을 새로 받는다
  await settle(runX); await settle(runY); await settle(again ?? null);
  await tick(); await tick();
  return { g1, g2, drawn, sentAgain, after: { open: modalOpen(), ...drawnBatches(), ...auditView() }, toasts: toasts() };
}

async function auditRevertNothing() {
  // 되돌릴 장이 하나도 없었다(모두 그 뒤에 또 고쳤다) — 서버는 '취소:' 줄을 쓰지 않아 묶음이 그대로 남는다. 새로 받은 목록에서 그 묶음의
  // 단추는 다시 켜진 '되돌리기' 다(되돌리는 중으로 남지 않는다 — 3988424 독립 검증 ma-1)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const g1 = MODAL.seq;
  const run = $("#audit-body").kids[0].onclick();
  await tick();
  answerAll(isRevert, { reverted: 0, skipped: 300 });
  await settle(run);
  await tick(); await tick();
  const last = $("#audit-body")?.kids[0];
  return { g1, open: modalOpen(), seq: MODAL.seq, ...auditView(), off: last?.disabled ?? null, text: last?.textContent ?? null,
           toasts: toasts() };
}

async function auditCancel() {
  // 되돌리기의 확인 창에서 취소 — 보내지 않고 단추는 켜진 그대로라 다시 누르면 된다(3988424 독립 검증 ma-5: 확인 전에 끄면 취소한 단추가
  // 꺼진 채 남았다)
  reset();
  S = { cur: null };
  await openAudit("bulk");
  await tick();
  const b = $("#audit-body").kids[0];
  CONFIRM = false;
  await settle(b.onclick());
  CONFIRM = true;
  const cancelled = { off: b.disabled, text: b.textContent, saves: calls.filter((c) => c[0] === "save").length,
                      reverts: sent("/api/history/batch/revert") };
  const run = b.onclick();
  await tick();
  const again = sent("/api/history/batch/revert");
  answerAll(isRevert, { reverted: 300, skipped: 0 });
  await settle(run);
  return { cancelled, again, toasts: toasts() };
}

const BATCH_A = { source: "bulk", batch: "A-late", at: "t", images: 9 };
async function auditStaleBulk(how) {
  // 일괄 수정 묶음 보기 A 의 기록을 받는 사이 닫고 — 같은 보기로 다시 열거나(reopen) 닫아 두거나(close) 다른 창을 연다(other). A 의
  // 묶음은 늦게 온다 — 다시 연 창에 그리지 않고, 없는 칸을 만지다 멈추지도 않는다(modal-app-3)
  reset();
  const before = UNHANDLED.length;
  S = { cur: null };
  HOLD_HISTORY = true;
  const runA = openAudit("bulk");                      // PENDING[0]
  await tick();
  const gA = MODAL.seq;
  closeModal();
  if (how === "reopen") {
    const runB = openAudit("bulk");                    // PENDING[1]
    await tick();
    answer({ batches: [BATCH_Y], entries: [] }, 1);
    await runB;
  } else if (how === "other") {
    openModal("다른 창", `<div id="other-box"></div>`);
  }
  answer({ batches: [BATCH_A], entries: [] }, 0);
  let threw = null;
  try { await runA; } catch (err) { threw = String(err?.message ?? err); }
  await tick();
  return { gA, open: modalOpen(), seq: MODAL.seq, title: TITLE_EL.textContent, other: !!$("#other-box"),
           body: $("#audit-body")?.innerHTML ?? null, threw, unhandled: UNHANDLED.slice(before) };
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
                                   ["reopen_find_ok", "reopen_find", OK], ["reopen_code_typed_ok", "reopen_code_typed", OK],
                                   ["reopen_code_edit_ok", "reopen_code_edit", OK],
                                   ["reopen_code_edit_typed_ok", "reopen_code_edit_typed", OK],
                                   ["close_ok", "close", OK], ["close_no", "close", NO],
                                   ["other_ok", "other", OK], ["other_no", "other", NO]]) {
    out.mc[name] = await settle(mcCase(how, ans));
  }
  const MADE = { title: "cones", base_url: "/p/cones/" };
  for (const [name, how, ans] of [["same_ok", "same", MADE], ["same_no", "same", NO], ["reopen_ok", "reopen", MADE],
                                   ["reopen_no", "reopen", NO]]) {
    out.np[name] = await settle(npCase(how, ans));
  }
  out.npWeights = {};
  for (const [name, late] of [["ok", { weights: [{ path: "weights/a.pt", size: 1, uses: [] }] }], ["err", "목록 오류"]]) {
    out.npWeights[name] = await settle(npWeightsCase(late));
  }
  const DONE = { changed: 2 };
  const MOVED = "대상이 바뀌었습니다 — 다시 보세요";
  for (const [name, how, ans] of [["same_ok", "same", DONE], ["same_no", "same", MOVED], ["other_ok", "other", DONE],
                                   ["other_no", "other", MOVED], ["reopen_ok", "reopen", DONE], ["reopen_no", "reopen", MOVED],
                                   ["close_ok", "close", DONE], ["close_no", "close", MOVED]]) {
    out.sp[name] = await settle(spCase(how, ans));
  }
  out.mcLateFirst = await settle(mcLateFirst());
  out.mcFill = {};
  for (const how of ["untouched", "read_same", "enter_same", "pick_same", "typed_pick_same", "enter_reading", "typed_same",
                     "empty", "alias",
                     "pick_other", "pick_reading_other", "pick_reading_same", "pick_reading_spelled", "pick_failed_spelled",
                     "nobase_pick"]) {
    out.mcFill[how] = await settle(mcFillCase(how));
  }
  out.mcEarly = {};
  for (const how of ["reading", "reading_missing", "done", "done_same"]) out.mcEarly[how] = await settle(mcEarlyRead(how));
  out.spStale = await settle(spStale());
  out.spStaleErr = await settle(spStale("앞 창의 오류"));
  for (const how of ["same", "close", "other", "view"]) out.audit[how] = await settle(auditCase(how));
  out.auditTwo = await settle(auditTwo());
  out.auditRevertFails = await settle(auditRevertFails());
  out.auditSaveFails = await settle(auditSaveFails());
  out.auditReopenWhileSaving = {};
  for (const [name, saved] of [["saved", true], ["failed", false]]) {
    out.auditReopenWhileSaving[name] = await settle(auditReopenWhileSaving(saved));
  }
  out.auditSaveFail = {};
  for (const how of ["close", "other", "view"]) out.auditSaveFail[how] = await settle(auditSaveFailCase(how));
  out.auditReloadClose = await settle(auditReloadClose());
  out.auditReloadReopen = {};
  for (const how of ["open", "close", "other", "view"]) {
    for (const [name, ans] of [["zero", { reverted: 0, skipped: 300 }], ["done", { reverted: 300, skipped: 0 }]]) {
      out.auditReloadReopen[`${how}_${name}`] = await settle(auditReloadReopen(how, ans));
    }
  }
  out.auditStaleBulk = {};
  for (const how of ["reopen", "close", "other"]) out.auditStaleBulk[how] = await settle(auditStaleBulk(how));
  out.spCovered = {};
  for (const how of ["same", "other", "moved"]) out.spCovered[how] = await settle(spCovered(how));
  out.auditStale = await settle(auditStale());
  out.auditStaleErr = await settle(auditStale("앞 창의 오류"));
  out.auditReopenWhileReverting = await settle(auditReopenWhileReverting());
  out.auditReopenWhileRevertingFails = await settle(auditReopenWhileReverting("묶음을 찾지 못했습니다"));
  out.auditReloadFails = await settle(auditReloadFails());
  out.auditReopenHeld = await settle(auditReopenHeld());
  out.auditCancel = await settle(auditCancel());
  out.auditRevertNothing = await settle(auditRevertNothing());
  out.auditFail = {};
  for (const how of ["close", "other", "view"]) out.auditFail[how] = await settle(auditFailCase(how));
  out.auditHeldWhileReloading = await settle(auditHeldWhileReloading());
  out.auditTwoWhileReloading = await settle(auditTwoWhileReloading());
  out.spTwice = await settle(spTwice());
  // 시나리오가 다 끝났다 — 그 안의 settle 이 값으로 바꾼 예외·끝나지 않음(ma-5)과 되돌리는 중으로 남은 묶음(ma-2)
  out.settleLog = [...SETTLE_LOG];
  out.leftReverting = [...LEFT_REVERTING, ...(AUDIT.reverting?.size ? [[...AUDIT.reverting]] : [])];
  // 하네스 자신 — 예외로 끝난 시나리오는 error, 끝내 안 끝나는 것은 hung 으로 적고 다음으로 간다(ma-6). 그 둘도 SETTLE_LOG 에 적힌다(ma-5).
  // 되돌리는 중으로 남은 묶음도 reset 이 적는다(ma-2)
  out.settleThrow = await settle((async () => { await tick(); throw new Error("시나리오 예외"); })());
  out.settleHung = await settle(new Promise(() => {}), 20);
  out.settleSelf = SETTLE_LOG.slice(out.settleLog.length);
  const nLeft = LEFT_REVERTING.length;
  AUDIT.reverting.add("남은 묶음");
  reset();
  out.leftSelf = LEFT_REVERTING.slice(nLeft);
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
                 "reopen_blank_ok", "reopen_reading_ok", "reopen_typed_ok", "reopen_find_ok", "reopen_code_typed_ok",
                 "reopen_code_edit_ok", "reopen_code_edit_typed_ok"):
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
    # 목록의 칸으로 고른 것·이름 칸으로 고친 이름·별칭 칸으로 고른 지우기 — 진짜 처리기(mcListChange·mcListInput·별칭 처리기)가 고친 줄을
    # 적어 두고(MC.mine — 지울 별칭은 늘 사람이 고른 것) 바꾸기가 끝나면 읽은 가중치를 '다시 얹는 읽기'(keep)로 다시 읽는다. 고른 그대로
    # 다시 묻지 않는다 — 그 본문에는 옛 class_map 으로 서버가 처음 고른 다른 줄이 들어 첫 바꾸기의 별칭을 되돌렸다(77be829 독립 검증
    # mp-2). 다시 얹기 자체는 test_js_project 가 진짜 mcRead 로 본다
    # 고친 줄은 그 줄의 모델 클래스 이름과 함께 적는다(다시 얹을 때 번호와 이름이 같은 줄에만 — 3988424 독립 검증 mp-4)
    for name, sel, drop, mine in (("reopen_pick_ok", [[1, "cone2"]], [], [[1, "pylon"]]),
                                  ("reopen_rename_ok", [[1, "cone2"]], [], [[1, "pylon"]]),
                                  ("reopen_alias_ok", [], ["pylon"], [])):
        case = mc[name]
        a = case["after"]
        assert a["open"] is True and a["seq"] == case["g1"] + 1, name            # 다시 그리지 않았다
        assert a["path"] == "weights/y.pt" and a["weights"] == "weights/y.pt", name
        assert a["sel"] == sel and a["drop"] == drop and a["mine"] == mine, name  # 다시 읽기가 끝날 때까지 고른 것은 그대로
        assert case["gets"] == 1, name                                            # 지금 설정 줄을 새로 받았다
        assert case["reads"] == [["weights/y.pt", True]], name                    # 읽은 가중치를 다시 얹는 읽기로
        assert case["schedules"] == [], name
        assert a["toasts"] == CHANGED and a["loads"] == 1, name
        assert case["renders"] == 0, name                                        # 다시 읽기가 끝나면 그것이 그린다
    # 다시 읽기가 지금 설정보다 먼저 끝났으면 지금 설정을 받은 뒤 미리 보기(별칭 칸 — 지금 class_map 으로 그린다)를 다시 그린다
    case = mc["reopen_late_cur_ok"]
    assert case["reads"] == [["weights/y.pt", True]] and case["schedules"] == [] and case["gets"] == 1
    assert case["renders"] == 1 and case["after"]["seq"] == case["g1"] + 1
    # 사람이 시작한 읽기는 그 읽기 그대로 다시(그동안 고친 것을 버리는 읽기 — keep 아님) — 창은 그대로
    case = mc["reopen_reading_ok"]
    assert case["reads"] == [["weights/y.pt", False]] and case["schedules"] == []
    assert case["after"]["seq"] == case["g1"] + 1 and case["gets"] == 1
    # 경로 칸에 적기만 한 창(모델을 아직 안 읽었든, 고르지 않은 모델을 읽었든)은 고른 것이 없는 창이다 — 새 설정으로 다시 열고 적은 경로는
    # 그대로 둔다. 전에는 손댄 창이 되어 그 창이 읽어 둔 모델을 다시 얹는 읽기로 다시 읽었다(2026-12-05 3988424 독립 검증 mp-1 — 코드가 채운
    # 옛 시작 모델이면 그리로 되돌리는 '바꾸기' 가 켜졌다, 칸에는 적은 경로가 보이는 채로). 대역의 지금 설정은 시작 모델 파일이 없어 읽지
    # 않는다 — 미리 보기가 없어 바꾸기는 꺼진 채, '바꾸는 중…' 만 풀린다
    for name in ("reopen_blank_ok", "reopen_typed_ok"):
        case = mc[name]
        a = case["after"]
        assert a["seq"] == case["g1"] + 2 and a["path"] == "weights/z.pt" and a["busy"] is False, name
        assert a["text"] == "바꾸기" and a["disabled"] is True and a["typed"] is True, name
        assert case["reads"] == [] and case["schedules"] == [] and case["gets"] == 1 and case["renders"] == 0, name
    # 코드가 채운 옛 시작 모델(old.pt)을 읽은 창에서 경로만 적었다 — 다시 연 창은 바꾼 시작 모델(x.pt)을 읽고, 경로 칸은 적은 그대로다
    case = mc["reopen_code_typed_ok"]
    a = case["after"]
    assert a["seq"] == case["g1"] + 2 and a["path"] == "weights/z.pt" and a["chosen"] is False and a["typed"] is True
    assert case["reads"] == [["weights/x.pt", False]] and case["schedules"] == [] and case["gets"] == 1
    assert "weights/old.pt" not in str(case["reads"])
    # 코드가 채운 옛 시작 모델에서 줄을 고친 창 — 창은 그대로 두고 바꾼 시작 모델(PUT 의 답 base)을 다시 얹는 읽기로 읽는다(옛 모델을 다시
    # 읽지 않는다 — mp-1). 경로 칸은 코드가 채운 것이면 바꾼 시작 모델로, 사람이 적은 것이면 그대로
    for name, path in (("reopen_code_edit_ok", "weights/x.pt"), ("reopen_code_edit_typed_ok", "weights/z.pt")):
        case = mc[name]
        a = case["after"]
        assert a["seq"] == case["g1"] + 1 and a["path"] == path and a["chosen"] is False, name
        assert case["reads"] == [["weights/x.pt", True]] and case["schedules"] == [] and case["gets"] == 1, name
        assert a["sel"] == [[1, "cone2"]] and a["mine"] == [[1, "pylon"]], name        # 다시 읽기가 끝날 때까지 그대로
        assert a["toasts"] == CHANGED and case["renders"] == 0, name
    # 손대지 않은 창은 새 설정으로 다시 열었다(위) — 읽지도 다시 묻지도 않았다(대역의 시작 모델 파일이 없다). 찾기 칸에 치기만 한 창도
    # 손대지 않은 창이다(77be829 독립 검증 mp-3 — 전에는 손댄 창이 되어, 코드가 채운 옛 시작 모델을 다시 읽고 그리로 되돌리는 '바꾸기' 를
    # 켰다)
    for name in ("reopen_ok", "reopen_find_ok"):
        case = mc[name]
        a = case["after"]
        assert a["open"] is True and a["seq"] == case["g1"] + 2 and case["gets"] == 1, name
        assert case["reads"] == [] and case["schedules"] == [], name
        assert a["weights"] == "" and a["path"] == "" and a["sel"] == [] and a["mine"] == [], name


def test_model_change_late_first_settings_do_not_fill_the_reopened_dialog(got):
    """시작 모델 창을 열고 지금 설정을 받기 전에 닫고 다시 열면, 앞 창의 늦게 온 지금 설정은 다시 연 창에 쓰지 않는다 — 쓰면 다시 연 창의
    지금 설정 줄·경로가 앞 창이 받은 설정이 되고 그 시작 모델을 읽었다(77be829 독립 검증 — openModelChange 의 그 확인을 빼도 테스트가
    몰랐다)."""
    s = got["mcLateFirst"]
    assert s["gB"] == s["gA"] + 1 and s["open"] is True and s["seq"] == s["gB"]
    assert s["base"] == "weights/old.pt" and s["baseExists"] is False
    assert s["path"] == "" and s["reads"] == [] and s["weightLists"] == 1


def _fill_opened(case, how):
    """다시 연 창 B 가 코드로 지금 시작 모델(old.pt)을 채우고 읽었다 — 사람이 고른 것이 아니다(시나리오가 그 길을 정말 도는지)."""
    o = case["opened"]
    assert o["seq"] == case["g1"] + 1 and o["path"] == "weights/old.pt" and o["typed"] is False, how
    assert o["chosen"] is False and o["reads"] == [["weights/old.pt", False]], how


def _reopened_on_the_new_start_model(case, how, path="weights/x.pt", typed=False):
    """바꾸기가 끝나 새 설정으로 다시 열었다 — 바꾼 시작 모델(x.pt)을 코드가 읽고(사람이 고른 것이 아니다), 옛 시작 모델은 읽지 않는다."""
    a = case["after"]
    assert a["open"] is True and a["seq"] == case["g1"] + 2 and a["busy"] is False, how
    assert a["path"] == path and a["typed"] is typed and a["chosen"] is False, how
    assert case["reads"] == [["weights/x.pt", False]] and case["gets"] == 1, how
    assert a["toasts"] == CHANGED, how


def test_model_change_rereading_the_code_filled_start_model_is_not_a_pick(got):
    """바꾸는 동안 다시 연 창이 코드로 채워 읽은 지금 시작 모델을 사람이 다시 읽어도(채운 그대로 '클래스 읽기'·Enter, 목록에서 같은 파일,
    같은 경로를 다시 적고 Enter) 고른 모델이 아니다 — 바꾸기가 끝나면 손대지 않은 창처럼 새 설정으로 다시 열고 바꾼 시작 모델을 읽는다.
    코드의 읽기가 도는 동안('클래스 읽기' 가 꺼졌다) 누른 Enter 는 읽지 않는다(2026-12-05 5935117 독립 검증 mp-1: 전에는 경로 칸이 비지
    않았으면 고른 모델이 되어, 창을 그대로 두고 옛 시작 모델을 다시 얹는 읽기로 읽어 그리로 되돌리는 '바꾸기' 를 켰다 — d1d3ac2 에서는
    단추·Enter 가 손댄 창을 만들지 않아 다시 열었다). 다른 모델을 고른 창은 그대로 두고 그 모델을 다시 읽는다."""
    fill = got["mcFill"]
    for how in ("read_same", "enter_same", "pick_same", "enter_reading", "typed_same"):
        case = fill[how]
        _fill_opened(case, how)
        b = case["before"]
        assert b["chosen"] is False and b["weights"] == "weights/old.pt" and b["filled"] == ["weights/old.pt"], how
        typed = how == "typed_same"
        # 경로 칸에 적은 글은 다시 연 창에 그대로 둔다(3988424 독립 검증 mp-1) — 적은 것이 옛 시작 모델이어도 읽는 것은 바꾼 시작 모델이다
        _reopened_on_the_new_start_model(case, how, path="weights/old.pt" if typed else "weights/x.pt", typed=typed)
        assert "weights/old.pt" not in str(case["reads"]), how
    assert fill["enter_same"]["entered"] == 1               # 읽는 중이 아니면 Enter 는 '클래스 읽기' 처럼 읽는다
    assert fill["enter_reading"]["entered"] == 0            # 읽는 동안에는 꺼진 단추처럼 읽지 않는다
    case = fill["pick_other"]                               # 다른 모델(y.pt)을 골랐다 — 창은 그대로, 그 모델을 다시 얹는 읽기로
    _fill_opened(case, "pick_other")
    a = case["after"]
    assert case["before"]["chosen"] is True and a["chosen"] is True
    assert a["seq"] == case["g1"] + 1 and a["path"] == "weights/y.pt" and a["weights"] == "weights/y.pt"
    assert case["reads"] == [["weights/y.pt", True]] and case["gets"] == 1


def test_model_change_untouched_code_filled_dialog_reopens_on_the_new_start_model(got):
    """시작 모델 파일이 있는 흔한 경우 — 바꾸는 동안 다시 연 창이 코드로 지금 시작 모델(old.pt)을 채워 읽고 손대지 않았으면, 바꾸기가
    끝나 다시 연 창은 바꾼 시작 모델(x.pt)을 경로 칸에 채우고 읽는다. 코드가 채운 글은 사람이 적은 글(typed)로 넘기지 않는다(2026-12-05
    5935117 독립 검증 mp-3: 대역의 지금 설정에 시작 모델 파일이 없어 경로 칸이 늘 비어, 경로 칸의 글을 늘 넘기는 돌연변이가 살았다 — 그
    판은 다시 연 창의 경로 칸에 옛 시작 모델을 사람이 적은 글처럼 남겨, '클래스 읽기' 가 그것을 읽고 되돌리는 '바꾸기' 를 켰다)."""
    case = got["mcFill"]["untouched"]
    _fill_opened(case, "untouched")
    assert case["before"]["chosen"] is False and case["before"]["typed"] is False
    _reopened_on_the_new_start_model(case, "untouched")


def test_model_change_empty_path_read_is_not_a_pick(got):
    """경로 칸을 비우고 '클래스 읽기' 를 눌러도(아무것도 읽지 않는다) 고른 모델이 아니다 — 바꾸기가 끝나면 새 설정으로 다시 열고 바꾼
    시작 모델을 채워 읽는다(2026-12-05 5935117 독립 검증 mp-5: 경로 칸이 빈 읽기를 아무 테스트도 하지 않아, 그때도 고른 모델로 치는
    돌연변이가 살았다 — 그 판은 창을 그대로 두고 옛 시작 모델을 다시 얹는 읽기로 읽어 그리로 되돌리는 '바꾸기' 를 켰다)."""
    case = got["mcFill"]["empty"]
    _fill_opened(case, "empty")
    b = case["before"]
    assert b["path"] == "" and b["typed"] is False and b["chosen"] is False
    _reopened_on_the_new_start_model(case, "empty")


def test_model_change_keeps_a_dialog_where_only_an_alias_drop_was_picked(got):
    """코드가 채운 지금 시작 모델의 미리 보기에서 지울 별칭 하나만 고른 창(고른 모델·고친 줄 없음)은 바꾸기가 끝나도 다시 열지 않는다 —
    지울 별칭을 그대로 두고 바꾼 시작 모델(x.pt)을 다시 얹는 읽기로 읽는다(2026-12-05 5935117 독립 검증 mp-6: 별칭을 고른 창은 늘 다른
    모델도 골라 두어, 지울 별칭만 있는 창을 다시 여는 돌연변이가 살았다 — 그 판은 고른 지우기를 알림 없이 버렸다)."""
    case = got["mcFill"]["alias"]
    _fill_opened(case, "alias")
    assert case["before"]["drop"] == ["k"] and case["before"]["chosen"] is False and case["before"]["mine"] == []
    a = case["after"]
    assert a["open"] is True and a["seq"] == case["g1"] + 1 and a["busy"] is False      # 다시 열지 않았다
    assert a["drop"] == ["k"] and a["path"] == "weights/x.pt" and a["chosen"] is False
    assert case["reads"] == [["weights/x.pt", True]] and case["gets"] == 1


def test_model_change_list_pick_while_the_code_reads_reads_that_model(got):
    """코드가 지금 시작 모델을 읽는 동안('클래스 읽기' 가 꺼졌다)에도 목록에서 고르면 읽던 것을 두고 그 모델을 읽는다 — 막는 것은 경로
    칸의 Enter 하나다. 다른 모델(y.pt)이면 고른 모델이라 바꾸기가 끝나도 창을 두고 그 모델을 다시 얹는 읽기로, 채운 그 파일(weights/old.pt)을
    고른 것이면 고른 모델이 아니라 새 설정으로 다시 연다(2026-12-05 0937f1a 독립 재검증 sm-5: 읽는 동안 고르는 경우를 아무 테스트도 보지
    않아, 꺼진 단추의 막을 mcReadChosen 으로 옮겨 목록에서 고른 모델을 말없이 버리는 판이 살았다. 같은 파일을 목록의 다른 글로 고른 것은
    아래 sm-1 테스트)."""
    fill = got["mcFill"]
    case = fill["pick_reading_other"]
    _fill_opened(case, "pick_reading_other")
    assert case["onPick"] == 1 and case["picked"] is True               # 그 모델을 읽기 시작했다 — 고른 모델이다
    a = case["after"]
    assert a["seq"] == case["g1"] + 1 and a["chosen"] is True            # 다시 열지 않았다
    assert a["path"] == "weights/y.pt" and a["weights"] == "weights/y.pt"
    assert case["reads"] == [["weights/y.pt", True]] and case["gets"] == 1
    case = fill["pick_reading_same"]
    _fill_opened(case, "pick_reading_same")
    assert case["onPick"] == 1 and case["picked"] is False               # 그 파일을 다시 읽었다 — 고른 모델이 아니다
    assert case["before"]["chosen"] is False
    _reopened_on_the_new_start_model(case, "pick_reading_same")


def test_model_change_list_pick_of_the_start_model_in_the_server_form_is_not_a_pick(got):
    """창이 지금 설정을 받자마자 지금 시작 모델의 서버 글(GET model 의 base_path — 목록의 경로)도 안다 — 설정에 이름만 적힌 시작
    모델(old.pt)을 목록의 weights/old.pt 로 고르면, 코드의 읽기가 도는 중이든 실패한 뒤든 고른 모델이 아니다. 바꾸기가 끝나면 손대지 않은
    창처럼 새 설정으로 다시 열고 바꾼 시작 모델을 읽는다(2026-12-05 0937f1a 독립 재검증 sm-1: 전에는 서버의 글을 코드의 읽기가 끝나야
    알아, 그 전·실패한 뒤에 고른 같은 파일이 고른 모델로 남아 창을 두고 옛 시작 모델을 다시 얹는 읽기로 읽어 그리로 되돌리는 '바꾸기' 를
    켰다)."""
    fill = got["mcFill"]
    for how in ("pick_reading_spelled", "pick_failed_spelled"):
        case = fill[how]
        o = case["opened"]
        assert o["seq"] == case["g1"] + 1 and o["path"] == "old.pt" and o["typed"] is False, how
        assert o["reads"] == [["old.pt", False]] and o["chosen"] is False and o["toasts"] == [], how
        assert sorted(o["filled"]) == ["old.pt", "weights/old.pt"], how
        assert o["cur"].startswith("지금 시작 모델 <b>old.pt</b> · "), (how, o["cur"])    # 설정에 적힌 글 그대로
        assert case["onPick"] == 1 and case["picked"] is False and case["before"]["chosen"] is False, how
        _reopened_on_the_new_start_model(case, how)
        assert "weights/old.pt" not in str(case["reads"]), how


def test_model_change_without_model_base_reads_nothing_and_the_default_pick_is_not_a_pick(got):
    """설정에 model.base 가 없는 프로젝트(서버는 기본 weights/yolo26s.pt 를 쓴다 — GET model 의 base 는 빈 글, base_path 는 그 파일) —
    창은 열 때 아무것도 읽지 않고 오류 알림도 없이 안내 글만 보인다. 서버가 쓰는 그 파일은 MC.filled 에 두어, 목록에서 그 파일을 골라도
    고른 모델이 아니다 — 바꾸기가 끝나면 손대지 않은 창처럼 새 설정으로 다시 열고 바꾼 시작 모델을 읽는다(2026-12-05 0937f1a 독립 재검증
    sm-1: 전에는 빈 글을 읽어 오류를 알렸고, 그 파일을 고르면 고른 모델이 되어 창을 두고 그 파일을 다시 얹는 읽기로 읽었다. 그 고침의 첫
    판은 열자마자 그 파일을 읽었는데, a968d3b 의 미리 보기(projects.plan_change)는 그 파일로 바꿀 시작 모델을 'None' 으로 적었다 — 리뷰
    R1. plan_change 도 고쳤다 — test_project_classes). 지금 설정 줄은 그 파일을 '설정에 없어 기본' 으로 적는다 — 전에는 '(없음)' 이라
    목록에서 그 파일을 고르면 읽은 모델 줄의 '지금 시작 모델' 과 어긋났다(같은 재검증을 고친 뒤)."""
    case = got["mcFill"]["nobase_pick"]
    o = case["opened"]
    assert o["seq"] == case["g1"] + 1 and o["path"] == "" and o["typed"] is False
    assert o["reads"] == [] and o["toasts"] == [] and o["chosen"] is False      # 읽지 않았다 — 빈 글을 읽어 알리지도 않는다
    assert o["filled"] == ["weights/yolo26s.pt"] and o["info"].startswith("모델을 고르면 ")
    assert o["cur"].startswith("지금 시작 모델 <b>weights/yolo26s.pt</b> (설정에 없어 기본) · "), o["cur"]
    assert case["onPick"] == 1 and case["picked"] is False and case["before"]["chosen"] is False
    _reopened_on_the_new_start_model(case, "nobase_pick")
    assert "weights/yolo26s.pt" not in str(case["reads"])


def test_model_change_read_started_before_the_settings_arrive_is_kept(got):
    """지금 설정(GET model)이 오기 전에 경로 칸의 y.pt 를 Enter 로 읽으면(그때는 '클래스 읽기' 가 켜져 있다), 지금 설정이 와도 코드는
    지금 시작 모델을 읽지 않고 #mc-info 를 안내 글로 덮지도 않는다 — 그 읽기가 도는 중이든 끝났든. MC.filled 는 채운다. 바꾸기가 끝나면 창을
    두고 사람이 고른 y.pt 를 다시 얹는 읽기로 읽는다(2026-12-05 0937f1a 독립 재검증 sm-3: 전에는 코드의 시작 모델 읽기가 표를 올려 y.pt 의
    읽기를 말없이 버렸고 고른 모델은 남아, 바꾸기가 끝나면 옛 시작 모델을 다시 얹는 읽기로 읽고 그리로 되돌리는 '바꾸기' 를 켰다).
    사람이 읽은 것이 지금 시작 모델이었고(다른 글로) 서버가 그렇다고 답해 고른 모델에서 뺀 뒤에도 코드는 다시 읽지 않는다 — 다시 읽으면 그
    읽기와 그 뒤에 고친 것을 버린다(창을 연 뒤 읽기를 시작했는지는 고른 모델인지가 아니라 표로 본다). 그 창은 바꾸기가 끝나면 새 설정으로
    다시 연다."""
    s = got["mcEarly"]["done_same"]
    assert s["entered"] == 1 and s["early"]["chosen"] is True
    o = s["opened"]
    assert o["reads"] == [] and o["filled"] == ["weights/old.pt"] and o["chosen"] is False       # 다시 읽지 않았다
    assert o["path"] == "./weights/old.pt" and o["typed"] is True and o["weights"] == "weights/old.pt"
    _reopened_on_the_new_start_model(s, "done_same", path="./weights/old.pt", typed=True)
    for how, filled in (("reading", ["weights/old.pt"]), ("reading_missing", []), ("done", ["weights/old.pt"])):
        s = got["mcEarly"][how]
        assert s["entered"] == 1 and s["early"]["chosen"] is True, how
        o = s["opened"]
        assert o["reads"] == [] and o["filled"] == filled, how                 # 지금 시작 모델을 읽지 않았다
        assert o["chosen"] is True and o["path"] == "weights/y.pt" and o["typed"] is True, how
        if how != "done":
            assert o["info"] == s["reading"], how                               # 읽는 중 글을 안내 글로 덮지 않았다
        a = s["after"]
        assert a["open"] is True and a["seq"] == s["g1"] + 1 and a["busy"] is False, how     # 다시 열지 않았다
        assert a["chosen"] is True and a["path"] == "weights/y.pt" and a["weights"] == "weights/y.pt", how
        assert s["reads"] == [["weights/y.pt", True]] and s["gets"] == 1, how
        assert a["toasts"] == CHANGED, how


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


def test_new_project_late_weights_list_does_not_fill_the_reopened_dialog(got):
    """창을 닫고 다시 연 뒤 앞 창의 가중치 목록 답(성공·실패)이 늦게 와도 새 창의 칸을 덮지 않는다 (2026-12-09 Gemini 묶음 15 P3 —
    시작 모델 창 openModelChange 와 같이 modalIs 로 본다)."""
    for name, case in got["npWeights"].items():
        assert case["open"] is True and "weights/b.pt" in case["mine"], name
        assert case["after"] == case["mine"], name


def test_new_project_can_create_again_when_the_tab_stays(got):
    """만든 뒤 넘어가기를 사람이 막고 이 탭에 머물면(저장 안 된 이미지·올리는 중인 영상의 '사이트에서 나가시겠습니까?') 다시 연 창에서
    다음 프로젝트를 만들 수 있다(264755c 검증 C1 — 전에는 busy 를 풀 길이 없어 새로 고칠 때까지 만들기가 꺼져 있었다). 만드는 동안 다시
    연 창도 넘어가기를 부른 뒤 그 창의 단추가 풀린다 — 그 창을 다시 그리는 것은 넘어가기 타이머 하나다(77be829 독립 검증 — 타이머의 다시
    그리기를 빼도 같은 창의 경우는 창이 닫혀 있어 테스트가 몰랐다)."""
    for name in ("same_ok", "reopen_ok"):
        a = got["np"][name]["stay"]
        assert a["href"] == "/p/cones/", name                                     # 넘어가기를 불렀다(막혔다)
        assert a["busy"] is False and a["disabled"] is False and a["text"] == "만들기", name
        assert a["posts"] == 1, name
    case = got["np"]["reopen_ok"]
    a = case["after"]                    # 답을 받은 바로 뒤 — 다시 연 창은 그대로, 넘어가기 전이라 아직 '만드는 중…'(글도 넣지 않는다)
    assert a["open"] is True and a["seq"] == case["g1"] + 1 and a["busy"] is True and a["problems"] == []
    assert a["text"] == "만드는 중…"
    w = case["waited"]                   # 넘어가기를 부른 뒤 — 다시 열지 않은 그 창의 단추가 풀렸다
    assert w["href"] == "/p/cones/" and w["open"] is True and w["seq"] == case["g1"] + 1
    assert w["busy"] is False and w["disabled"] is False and w["text"] == "만들기" and w["posts"] == 1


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
        # to_name — 창을 연 때 본 받는 클래스 이름(서버가 그 번호의 지금 이름과 견준다 — tests/test_class_reuse.py)
        # token — 그 창이 그린 미리 보기(B)의 박스 지문. 늦게 온 앞 창(A)의 것이 아니다(서버가 다시 찾은 박스와 견준다 — 2026-12-12 리뷰 03)
        assert s["applyBody"] == {"box": [0.7, 0.7, 0.1, 0.1], "to_cls": 2, "iou": 0.85, "from_cls": [0], "expected": 3,
                                  "token": "tok-B", "to_name": "car"}, name


def test_bulk_revert_reopens_only_its_own_audit_dialog(got):
    """일괄 수정 되돌리기가 끝나면 그 변경 기록 창이 그대로일 때만 목록을 새로 연다 — 그새 닫았으면 다시 열지 않고, 다른 창을 열었으면
    그 창을 변경 기록으로 바꾸지 않는다(264755c 검증 C4)."""
    au = got["audit"]
    for how, a in au.items():
        assert a["reverts"] == 1 and a["toasts"] == [["되돌림 300장", False]], how
    a = au["same"]
    assert a["open"] is True and a["title"] == "변경 기록" and a["seq"] == a["g1"] + 1 and a["histories"] == 2
    # 새로 연 것은 일괄 수정 묶음 보기다(77be829 독립 검증 modal-app-2 — 다른 보기로 다시 열어도 테스트가 몰랐다)
    assert a["mode"] == "bulk" and a["lastUrl"] == "/api/history?limit=500" and a["buttons"] == 1
    a = au["close"]
    assert a["open"] is False and a["seq"] == a["g1"] and a["histories"] == 1
    a = au["other"]
    assert a["open"] is True and a["other"] is True and a["title"] == "다른 창"
    assert a["seq"] == a["g1"] + 1 and a["histories"] == 1
    a = au["view"]                       # 변경 기록을 다른 보기로 다시 열었다 — 그 보기 그대로(일괄 수정 묶음으로 바꾸지 않는다)
    assert a["open"] is True and a["title"] == "변경 기록" and a["seq"] == a["g1"] + 1
    assert a["mode"] == "shrunk" and a["histories"] == 2 and a["lastUrl"] == "/api/history?limit=500&shrunk=1"
    # 되돌린 뒤 지금 이미지를 다시 읽는 사이에 닫았으면 — 그 읽기를 기다린 뒤에 보고 다시 열지 않는다(modal-app-2 — 다른 경우는 S.cur 가
    # 없어 그 기다림이 한 번도 돌지 않았다)
    a = got["auditReloadClose"]
    assert a["reloading"] == 1 and a["open"] is False and a["seq"] == a["g1"] and a["histories"] == 1


def test_bulk_revert_refreshes_the_list_after_each_revert(got):
    """같은 변경 기록 창에서 두 묶음을 연달아 되돌리면 뒤 것이 끝날 때도 목록을 새로 받는다 — 앞 것이 끝나 목록을 새로 열면(코드가 연 창)
    표가 바뀌어, 되돌리기를 누른 창의 표로 보면 뒤 것은 새로 받지 않았다(77be829 독립 검증 modal-app-1 — 되돌린 묶음의 단추가 남아 다시
    누르면 '되돌림 0장 · 그 뒤 고쳐서 건너뜀' 이라는 틀린 까닭이 떴다). 도는 동안 그 단추는 꺼져 두 번 보내지 않고, 실패하면 다시 켠다."""
    s = got["auditTwo"]
    assert s["xOff"] is True and s["sentBoth"] == 2                      # X 를 다시 눌러도 X·Y 하나씩
    m = s["mid"]                                                         # X 가 끝났다 — Y 는 아직 쓰는 중이라 단추로 남는다
    assert m["seq"] == s["g1"] + 1 and m["mode"] == "bulk" and m["buttons"] == 1 and m["undone"] == 1
    # 그 단추는 꺼진 '되돌리는 중…' 이라 눌러도 보내지 않는다(3988424 독립 검증 ma-1 — 전에는 켜진 채라 Y 를 또 되돌렸다)
    assert m["yOff"] is True and m["yText"] == "되돌리는 중…" and m["sentAgain"] == 2
    a = s["after"]                                                       # Y 도 끝났다 — 목록을 새로 받아 단추가 없다
    assert a["open"] is True and a["seq"] == s["g1"] + 2 and a["histories"] == 3
    assert a["mode"] == "bulk" and a["lastUrl"] == "/api/history?limit=500" and a["buttons"] == 0 and a["undone"] == 2
    assert s["toasts"] == [["되돌림 300장", False], ["되돌림 200장", False]]
    # 라벨링 보기에서도 되돌릴 때마다 왼쪽 목록을 새로 받는다(2026-12-09, Gemini 리뷰 묶음 15 — 전에는 이미지 보기에서만 칸을 새로 받아
    # 라벨링 목록의 박스 수가 옛 값으로 남았다. 이미지 보기의 칸은 loadImageList 가 함께 받는다)
    assert (s["lists"], s["galleries"]) == (2, 0)
    # 못 되돌리면 다시 켠다 — 누른 단추는 도는 동안 '되돌리는 중…', 다시 켜면 '되돌리기'(2026-12-05 5935117 독립 검증 ma-4: 글을 보지
    # 않아 실패 뒤 켜진 단추에 '되돌리는 중…' 이 남아도, 누를 때 글을 바꾸지 않아도 통과했다)
    assert got["auditRevertFails"] == {"during": {"off": True, "text": "되돌리는 중…"},
                                       "after": {"off": False, "text": "되돌리기"},
                                       "toasts": [["되돌리기 실패: 묶음을 찾지 못했습니다", True]]}


def test_bulk_revert_save_failure_does_not_leave_the_batch_reverting(got):
    """되돌리기 전에 지금 이미지 저장이 실패하면 보내지 않고 그 단추를 '되돌리기' 로 다시 켠다 — 그 묶음은 되돌리는 중으로 남지 않아 닫고
    다시 연 목록에서도 켜져 있고 누르면 보낸다(2026-12-05 5935117 독립 검증 ma-2: 저장 실패 갈래를 고치기 전 줄 `btn.disabled = false`
    로 되돌려도 통과했다 — 그러면 다시 켠 단추를 눌러도 보내지 않고 다시 연 목록에서는 꺼져, 페이지를 새로 고칠 때까지 되돌릴 수
    없었다). 어느 시나리오도 끝난 뒤 되돌리는 중으로 남긴 묶음이 없다(reset 이 비우기 전에 적는다 — 비우기만 해서 남은 것이 안 보였다)."""
    s = got["auditSaveFails"]
    assert s["during"] == {"off": True, "text": "되돌리는 중…"} and s["reverts"] == 0
    assert s["after"] == {"off": False, "text": "되돌리기"}
    assert s["reopened"] == {"off": False, "text": "되돌리기"} and s["sentAgain"] == 1
    assert s["toasts"] == [["되돌림 300장", False]]
    assert got["leftReverting"] == []


def test_bulk_revert_keeps_a_list_reopened_while_saving_off(got):
    """되돌리기를 누르고 그 앞의 지금 이미지 저장을 기다리는 사이 닫고 다시 연 일괄 수정 묶음 목록에서도 그 묶음은 꺼진 '되돌리는 중…'
    이고, 눌러도 저장·되돌리기를 또 보내지 않는다 — 저장이 되면 되돌리기는 한 번만 나간다. 저장이 실패하면 다시 연 목록을 새로 받아 켜진
    '되돌리기' 로 돌아오고 누르면 보낸다(2026-12-05 0937f1a 독립 재검증 audit-dialog-1: 저장을 기다리는 되돌리기 시나리오(auditSaveFails)는
    저장이 끝난 뒤에야 다시 열어서, 되돌리는 중으로 치기를 저장 뒤로 옮겨도(다시 연 목록이 켜진 단추로 그려, 누르면 저장·되돌리기를 두 번
    보내고 '되돌림 0장 · 그 뒤 고쳐서 건너뜀 300장' 이 떴다) 저장 실패 갈래가 다시 연 목록을 새로 받지 않아도(그 목록에 꺼진
    '되돌리는 중…' 이 남아 눌러도 보내지 않았다 — 닫고 다시 열어야 켜졌다) 통과했다)."""
    s = got["auditReopenWhileSaving"]["saved"]
    assert s["g2"] == s["g1"] + 1 and s["reopened"] == {"off": True, "text": "되돌리는 중…"}
    assert s["pressed"] == {"saves": 1, "reverts": 0} and s["sentRevert"] == 1
    a = s["after"]                       # 되돌렸다 — 다시 연 그 목록을 새로 받았다
    assert a["open"] is True and a["seq"] == s["g2"] + 1 and a["mode"] == "bulk" and a["buttons"] == 0 and a["undone"] == 1
    assert s["toasts"] == [["되돌림 300장", False]]
    f = got["auditReopenWhileSaving"]["failed"]
    assert f["g2"] == f["g1"] + 1 and f["reopened"] == {"off": True, "text": "되돌리는 중…"}
    assert f["pressed"] == {"saves": 1, "reverts": 0}
    # 저장이 실패했다 — 다시 연 목록을 새로 받아 켜진 '되돌리기', 누르면 보낸다
    assert f["shown"] == {"seq": f["g2"] + 1, "buttons": 1, "off": False, "text": "되돌리기", "undone": 0}
    assert f["sentRevert"] == 1
    a = f["after"]
    assert a["open"] is True and a["seq"] == f["g2"] + 2 and a["mode"] == "bulk" and a["buttons"] == 0 and a["undone"] == 1
    assert f["toasts"] == [["되돌림 300장", False]]


def test_bulk_revert_save_failure_leaves_other_dialogs_alone(got):
    """되돌리기 앞의 지금 이미지 저장을 기다리는 사이 변경 기록을 닫았거나 다른 창·다른 보기를 열었으면, 저장이 실패해도 보내지 않고 그
    창을 그대로 둔다 — 변경 기록으로 덮거나, 닫아 둔 변경 기록을 다시 열거나, 그 보기를 일괄 수정 묶음으로 바꾸지 않는다. 다음에 연
    목록에서 그 묶음은 켜진 '되돌리기' 이고 누르면 보낸다(2026-12-05 0937f1a 독립 재검증 audit-dialog-1: 저장 실패 갈래는 누른 창이 그대로인
    것과 다시 연 일괄 수정 묶음 보기만 보아서, 그 갈래를 그 자리 줄로 풀어 쓰며 `modalIs(AUDIT.dlg)` 나 `AUDIT.mode === "bulk"` 를 빼도
    통과했다 — 못 되돌린 갈래의 같은 경우는 test_bulk_revert_failure_leaves_other_dialogs_alone 이 본다)."""
    f = got["auditSaveFail"]
    for how in ("close", "other", "view"):
        a = f[how]
        assert a["saves"] == 1 and a["reverts"] == 0, how
        assert a["reopened"] == {"off": False, "text": "되돌리기"} and a["sentAgain"] == 1, how
        assert a["toasts"] == [["되돌림 300장", False]], how
    a = f["close"]
    assert a["open"] is False and a["seq"] == a["g1"] and a["histories"] == 1
    a = f["other"]
    assert a["open"] is True and a["other"] is True and a["title"] == "다른 창"
    assert a["seq"] == a["g1"] + 1 and a["histories"] == 1
    a = f["view"]                        # 변경 기록을 다른 보기로 다시 열었다 — 그 보기 그대로
    assert a["open"] is True and a["title"] == "변경 기록" and a["seq"] == a["g1"] + 1
    assert a["mode"] == "shrunk" and a["histories"] == 2 and a["lastUrl"] == "/api/history?limit=500&shrunk=1"


def test_bulk_revert_failure_leaves_other_dialogs_alone(got):
    """못 되돌렸을 때 그새 변경 기록을 닫았거나 다른 창·다른 보기를 열었으면 알리기만 한다 — 그 창을 변경 기록으로 덮거나, 닫아 둔 변경
    기록을 다시 열거나, 그 보기를 일괄 수정 묶음으로 바꾸지 않는다. 다음에 연 목록에서 그 묶음은 켜진 '되돌리기' 다(2026-12-05 5935117
    독립 검증 ma-3: 실패 갈래의 새로 받기를 `else openAudit("bulk")` 로 바꾸거나 `AUDIT.mode === "bulk"`·`modalIs(AUDIT.dlg)` 를 빼도
    통과했다 — 같은 조건의 성공 갈래만 auditCase 가 본다)."""
    f = got["auditFail"]
    for how, a in f.items():
        assert a["reverts"] == 1 and a["toasts"] == [["되돌리기 실패: 묶음을 찾지 못했습니다", True]], how
        assert a["reopened"] == {"off": False, "text": "되돌리기"}, how
    a = f["close"]
    assert a["open"] is False and a["seq"] == a["g1"] and a["histories"] == 1
    a = f["other"]
    assert a["open"] is True and a["other"] is True and a["title"] == "다른 창"
    assert a["seq"] == a["g1"] + 1 and a["histories"] == 1
    a = f["view"]                        # 변경 기록을 다른 보기로 다시 열었다 — 그 보기 그대로
    assert a["open"] is True and a["title"] == "변경 기록" and a["seq"] == a["g1"] + 1
    assert a["mode"] == "shrunk" and a["histories"] == 2 and a["lastUrl"] == "/api/history?limit=500&shrunk=1"


def test_bulk_revert_keeps_a_reopened_list_off_while_reloading_the_current_image(got):
    """이미지를 연 채 되돌리면 서버의 답 뒤 지금 이미지를 다시 읽는 동안에도 그 묶음은 되돌리는 중이다 — 그사이 닫고 다시 연 창에 온
    기록은 서버가 되돌리기 전에 읽은 것일 수 있어, 그 묶음을 꺼진 '되돌리는 중…' 으로 그리고 눌러도 보내지 않는다. 다시 읽기가 끝나면
    목록을 새로 받는다(2026-12-05 5935117 독립 검증 ma-1: 답을 받자마자 되돌리는 중에서 빼서 켜진 '되돌리기' 로 그렸고, 누르면 같은
    묶음을 또 보내 '되돌림 0장 · 그 뒤 고쳐서 건너뜀 300장' 이 떴다. 다른 되돌리기 시나리오는 S.cur 가 없어 그 기다림이 없었다)."""
    s = got["auditHeldWhileReloading"]
    assert s["g2"] == s["g1"] + 1 and s["reloading"] == 1
    assert s["drawn"] == {"seq": s["g2"], "buttons": 1, "off": True, "text": "되돌리는 중…", "undone": 0}
    assert s["sentAgain"] == 1
    a = s["after"]
    assert a["open"] is True and a["seq"] == s["g2"] + 1 and a["mode"] == "bulk" and a["histories"] == 3
    assert a["buttons"] == 0 and a["undone"] == 1
    assert s["toasts"] == [["되돌림 300장", False]]


def test_bulk_revert_keeps_the_next_batch_off_while_reloading_the_current_image(got):
    """같은 창에서 두 묶음을 연달아 되돌릴 때도 — 앞 묶음이 끝나 새로 받은 목록의 기록이 서버가 뒤 묶음을 쓰기 전에 읽은 것이고 뒤 묶음의
    지금 이미지 다시 읽기 동안 오면, 뒤 묶음은 꺼진 '되돌리는 중…' 이고 눌러도 보내지 않는다. 다시 읽기가 끝나면 목록을 또 새로 받는다
    (2026-12-05 5935117 독립 검증 ma-1 — 사람이 다시 열지 않아도 생겼다)."""
    t = got["auditTwoWhileReloading"]
    assert t["g2"] == t["g1"] + 1
    assert t["drawn"] == {"seq": t["g2"], "buttons": 1, "off": True, "text": "되돌리는 중…", "undone": 1}
    assert t["sentAgain"] == 2
    a = t["after"]
    assert a["open"] is True and a["seq"] == t["g2"] + 1 and a["mode"] == "bulk" and a["histories"] == 3
    assert a["buttons"] == 0 and a["undone"] == 2
    assert t["toasts"] == [["되돌림 300장", False], ["되돌림 200장", False]]


def test_bulk_revert_refreshes_a_list_reopened_while_reloading_the_current_image(got):
    """이미지를 연 채 되돌리고 서버의 답이 온 뒤, 지금 이미지를 다시 읽는 사이 다시 연 일괄 수정 묶음 목록 — 답이 올 때 누른 그 보기가
    열려 있었든, 닫았든, 다른 창·다른 보기였든 같다. 되돌린 장이 없으면(서버가 '취소:' 줄을 안 쓴다) 그 묶음은 다시 읽기가 끝날 때까지
    꺼진 '되돌리는 중…' 이고 눌러도 보내지 않으며, 끝나면 지금 열린 그 목록을 새로 받아 켜진 '되돌리기' 로 돌아온다(누르면 보낸다).
    되돌렸으면 새로 받은 목록에서 '되돌림' 이다(2026-12-05 0937f1a 독립 재검증 audit-dialog-2: auditReloadClose 는 다시 읽는 사이 닫기만
    하고 다른 시나리오는 서버의 답보다 먼저 다시 열어서, 새로 받을지를 답을 받던 때의 창이나 그때 일괄 수정 묶음 보기가 열려 있었는지로
    정해도 — 그 판은 다시 연 목록에 0장을 되돌린 묶음을 꺼진 '되돌리는 중…' 으로 남겨 눌러도 보내지 않았다, 닫고 다시 열어야 켜졌다 —
    답이 올 때 변경 기록이 열려 있지 않으면 되돌리는 중에서 바로 빼도 — 그 판은 다시 읽는 사이 다시 연 목록에서 같은 묶음을 또 보냈다 —
    통과했다)."""
    skipped = ["되돌림 0장 · 그 뒤 고쳐서 건너뜀 300장", False]
    rr = got["auditReloadReopen"]
    for how in ("open", "close", "other", "view"):
        step = 1 if how in ("open", "close") else 2     # 다른 창·다른 보기를 열었으면 그 창만큼 하나 더
        z = rr[f"{how}_zero"]
        assert z["g2"] == z["g1"] + step and z["reloading"] == 1, how
        assert z["during"] == {"seq": z["g2"], "buttons": 1, "off": True, "text": "되돌리는 중…", "undone": 0}, how
        assert z["sentDuring"] == 1, how
        assert z["after"] == {"seq": z["g2"] + 1, "buttons": 1, "off": False, "text": "되돌리기", "undone": 0}, how
        assert z["sentAfter"] == 2 and z["toasts"] == [skipped, skipped], how
        d = rr[f"{how}_done"]
        assert d["g2"] == d["g1"] + step and d["reloading"] == 1, how
        # 다시 읽는 동안에는 누를 수 있는 단추만 아니면 된다('되돌림' 이든 꺼진 '되돌리는 중…' 이든 — 다시 읽기가 끝나면 새로 받는다)
        assert d["during"]["seq"] == d["g2"] and d["during"]["off"] is not False and d["sentDuring"] == 1, how
        assert d["after"] == {"seq": d["g2"] + 1, "buttons": 0, "off": None, "text": None, "undone": 1}, how
        assert d["sentAfter"] == 1 and d["toasts"] == [["되돌림 300장", False]], how


def test_bulk_revert_keeps_a_reverting_batch_off_in_a_reopened_list(got):
    """되돌리는 중인 묶음은 닫고 다시 연 변경 기록 창에서도 꺼진 '되돌리는 중…' 단추라 눌러도 두 번 보내지 않고, 끝나면 그 창의 목록을
    새로 받는다. 못 되돌렸으면 새로 받은 목록에서 다시 켜진다(2026-12-05 3988424 독립 검증 ma-1: 전에는 다시 그린 목록의 단추가 켜진 채라
    같은 묶음을 또 되돌렸고, 둘째는 '되돌림 0장 · 그 뒤 고쳐서 건너뜀' 이라는 틀린 까닭을 띄웠다)."""
    s = got["auditReopenWhileReverting"]
    r = s["reopened"]
    assert r["seq"] == s["g1"] + 1 and r["off"] is True and r["text"] == "되돌리는 중…"
    assert s["sentAgain"] == 1
    a = s["after"]
    assert a["open"] is True and a["seq"] == s["g1"] + 2 and a["mode"] == "bulk" and a["histories"] == 3
    assert a["buttons"] == 0 and a["undone"] == 1
    assert s["toasts"] == [["되돌림 300장", False]]
    f = got["auditReopenWhileRevertingFails"]
    assert f["reopened"]["off"] is True and f["sentAgain"] == 1
    a = f["after"]
    assert a["open"] is True and a["seq"] == f["g1"] + 2 and a["histories"] == 3
    assert a["buttons"] == 1 and a["undone"] == 0 and a["off"] is False and a["text"] == "되돌리기"
    assert f["toasts"] == [["되돌리기 실패: 묶음을 찾지 못했습니다", True]]
    # 되돌릴 장이 없어 서버가 '취소:' 줄을 안 쓴 묶음 — 되돌리는 중으로 남지 않고 새로 받은 목록에서 다시 켜진다(돌연변이로 찾은 빈틈:
    # 끝난 뒤 그 묶음을 되돌리는 중에서 빼지 않아도 테스트가 통과했다 — 그러면 페이지를 새로 고칠 때까지 '되돌리는 중…' 으로 꺼져 있다)
    n = got["auditRevertNothing"]
    assert n["open"] is True and n["seq"] == n["g1"] + 1 and n["buttons"] == 1 and n["undone"] == 0
    assert n["off"] is False and n["text"] == "되돌리기"
    assert n["toasts"] == [["되돌림 0장 · 그 뒤 고쳐서 건너뜀 300장", False]]


def test_bulk_revert_does_not_report_a_failed_reload_as_a_failed_revert(got):
    """서버가 되돌린 뒤 지금 이미지를 다시 읽지 못하면 그렇게 알린다 — '되돌리기 실패' 가 아니고, 단추를 다시 켜지 않으며(다시 누르면 같은
    묶음을 또 되돌린다), 목록은 새로 받는다(2026-12-05 3988424 독립 검증 ma-2)."""
    s = got["auditReloadFails"]
    assert s["off"] is True and s["reverts"] == 1
    assert s["open"] is True and s["seq"] == s["g1"] + 1 and s["mode"] == "bulk" and s["buttons"] == 0 and s["undone"] == 1
    assert s["toasts"] == [["되돌림 300장", False],
                           ["되돌렸지만 지금 이미지를 다시 읽지 못했습니다: 이미지를 찾지 못했습니다 — 화면의 박스는 되돌리기 전 것이니 "
                            "이미지를 다시 여세요", True]]


def test_bulk_revert_refreshes_a_reopened_list_still_waiting_for_its_history(got):
    """되돌리는 사이 다시 연 일괄 수정 묶음 보기는 기록을 기다리는 중이어도 지금 열린 그 보기다 — 되돌리기가 끝나면 목록을 새로 받고, 그
    창이 되돌리기 전에 읽은 늦은 기록은 그리지 않는다(2026-12-05 3988424 독립 검증 ma-4: AUDIT 를 기록을 받은 뒤에 적도록 옮겨도
    테스트가 몰랐다 — 그러면 되돌린 묶음이 켜진 '되돌리기' 단추로 나온다)."""
    s = got["auditReopenHeld"]
    assert s["g2"] == s["g1"] + 1 and s["refreshed"] == s["g2"] + 1 and s["seq"] == s["g2"] + 1
    assert s["open"] is True and s["mode"] == "bulk" and s["histories"] == 3 and s["buttons"] == 0 and s["undone"] == 1
    assert s["toasts"] == [["되돌림 300장", False]]


def test_bulk_revert_cancelled_at_the_confirm_leaves_the_button_on(got):
    """되돌리기 확인 창에서 취소하면 보내지 않고 단추를 끄지 않는다 — 다시 누르면 된다(2026-12-05 3988424 독립 검증 ma-5: 취소하는 경우가
    없어 확인 전에 단추를 끄는 돌연변이가 살았다)."""
    s = got["auditCancel"]
    assert s["cancelled"] == {"off": False, "text": "되돌리기", "saves": 0, "reverts": 0}
    assert s["again"] == 1 and s["toasts"] == [["되돌림 300장", False]]


def test_same_place_ignores_a_second_g_while_saving(got):
    """G 를 누르고 저장을 기다리는 사이 또 누른 G 는 버린다 — 첫 G 가 같은 자리 창을 한 번 열고, 둘째가 그 창을 '다른 창' 이라고 알리지
    않는다. 저장이 실패한 뒤에도 G 는 다시 먹는다(2026-12-05 3988424 독립 검증 ma-3)."""
    s = got["spTwice"]
    t = s["twice"]
    assert t["saves"] == 1 and t["open"] is True and t["seq"] == s["g0"] + 1 and t["title"] == "같은 자리 일괄 수정"
    assert t["previews"] == 1 and t["toasts"] == []
    a = s["after"]
    assert a["open"] is True and a["seq"] == s["g0"] + 2 and a["title"] == "같은 자리 일괄 수정" and a["previews"] == 2


def test_harness_records_a_throwing_or_hanging_scenario(got):
    """하네스는 예외로 끝난 시나리오를 error 로, 끝내 안 끝나는 것을 hung 으로 적고 계속 돈다 — 그 시나리오의 테스트(와 기록이 비었는지
    보는 test_no_scenario_swallows_an_error_or_a_hang)만 실패한다(2026-12-05 3988424 독립 검증 ma-6: 전에는 예외를 잡지 않아 하나가 던지면
    출력이 없어 이 파일의 모든 테스트가 픽스처 오류였다)."""
    assert got["settleThrow"] == {"error": "시나리오 예외"}
    assert got["settleHung"] == {"hung": True}
    # 그 둘은 기록에도 남는다 — 기록이 비었다는 단언(test_no_scenario_swallows_an_error_or_a_hang)이 헛되지 않게(5935117 독립 검증 ma-5).
    # 되돌리는 중으로 남은 묶음도 reset 이 비우기 전에 적는다(leftReverting 이 비었다는 단언이 헛되지 않게 — ma-2)
    assert [{k: v for k, v in e.items() if k != "where"} for e in got["settleSelf"]] == [{"error": "시나리오 예외"},
                                                                                          {"hung": True}]
    assert got["leftSelf"] == [["남은 묶음"]]


def test_no_scenario_swallows_an_error_or_a_hang(got):
    """시나리오 안에서 기다린 처리기도 예외로 끝나거나 끝내 안 끝나지 않는다 — settle 이 그것을 값으로 바꿔 돌려주고 시나리오가 그 값을
    버리면 어디에도 안 보였다(2026-12-05 5935117 독립 검증 ma-5: 저장 실패 갈래 끝에서 던져도 통과했다. 브라우저에서는 onclick·G 의
    async 처리기를 아무도 기다리지 않아 처리되지 않은 예외가 된다). 하네스는 settle 이 받은 error·hung 을 모두 적는다."""
    assert got["settleLog"] == []


def test_audit_draws_only_the_batches_of_its_own_dialog(got):
    """일괄 수정 묶음 보기도 앞 창의 늦은 기록을 그리지 않는다 — 닫고 같은 보기로 다시 연 창에는 그 창의 묶음만, 닫아 둔 채거나 다른 창을
    열었으면 아무것도 그리지 않고 없는 칸을 만지다 멈추지도 않는다(77be829 독립 검증 modal-app-3 — 표 확인 아래의 일괄 수정 분기를 위로
    옮겨도 테스트가 몰랐다)."""
    st = got["auditStaleBulk"]
    for how, s in st.items():
        assert s["threw"] is None and s["unhandled"] == [], how
    r = st["reopen"]
    assert r["open"] is True and r["seq"] == r["gA"] + 1 and r["title"] == "변경 기록"
    assert "같은 자리 car→bus" in r["body"] and "A-late" not in r["body"]
    c = st["close"]
    assert c["open"] is False and c["seq"] == c["gA"] and c["body"] is None
    o = st["other"]
    assert o["open"] is True and o["other"] is True and o["title"] == "다른 창" and o["seq"] == o["gA"] + 1


def test_same_place_does_not_cover_a_dialog_opened_while_saving(got):
    """G 를 누르고 저장을 기다리는 사이 연 다른 창(변경 기록 등)을 저장이 끝난 뒤 같은 자리 창으로 덮지 않는다 — 알리기만 한다. 그사이
    다른 이미지로 갔으면 열지 않는다(77be829 독립 검증 modal-app-4 — 전에는 저장이 끝나면 확인 없이 그 창을 덮었다)."""
    sc = got["spCovered"]
    s = sc["same"]
    assert s["open"] is True and s["seq"] == s["g1"] + 1 and s["title"] == "같은 자리 일괄 수정"
    assert s["previews"] == ["/api/images/7/same-place"] and s["toasts"] == []
    o = sc["other"]
    assert o["open"] is True and o["seq"] == o["g1"] and o["title"] == "변경 기록" and o["audit"] is True
    assert o["previews"] == []
    assert o["toasts"] == [["다른 창이 열려 있어 같은 자리 일괄 수정을 열지 않았습니다 — 그 창을 닫고 다시 G", False]]
    m = sc["moved"]
    assert m["open"] is False and m["seq"] == m["g1"] and m["previews"] == [] and m["toasts"] == []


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


def test_model_change_list_fill_after_typing_is_not_typed_text(got):
    """경로 칸에 다른 경로를 적은 뒤 목록에서 지금 시작 모델을 고르면 경로 칸의 글은 목록이 넣은 것이다 — 사람이 적은 글(typed)이 아니니
    바꾸기가 끝나 다시 연 창은 새 설정으로 열고 바꾼 시작 모델(x.pt)을 채워 읽는다(2026-12-06 ef1a63c 재검증 smd-1: 전에는 typed 가 참으로
    남아 다시 연 창이 옛 시작 모델(old.pt)을 '적어 둔 글' 로 넘겨받아, '클래스 읽기' 한 번에 그리로 되돌리는 '바꾸기' 가 켜졌다)."""
    case = got["mcFill"]["typed_pick_same"]
    _fill_opened(case, "typed_pick_same")
    b = case["before"]
    assert b["path"] == "weights/old.pt" and b["typed"] is False and b["chosen"] is False
    _reopened_on_the_new_start_model(case, "typed_pick_same")
