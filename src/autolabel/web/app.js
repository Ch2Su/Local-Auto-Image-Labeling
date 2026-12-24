/* 로컬 자동 라벨링 - 검수 UI
 *
 * 박스는 항상 YOLO 정규화 좌표(cx, cy, w, h / 0~1)로 들고 있고,
 * 화면에 그릴 때만 이미지 픽셀 -> 스크린 좌표로 변환한다.
 */

const $ = (sel) => document.querySelector(sel);

/* 프로젝트 탭. 서버가 프로젝트마다 앱을 따로 만들어 /p/<이름>/ 에 붙이므로,
 * 이 페이지의 API 는 전부 '지금 주소' 기준이다. BASE 는 끝의 파일명만 떼어낸 것이라
 * /p/visible/ 면 '/p/visible/', `--config` 로 하나만 띄웠으면 '/' 가 된다. */
const BASE = location.pathname.replace(/[^/]*$/, "");
const url = (path) => (path.startsWith("/") ? BASE + path.slice(1) : path);

const S = {
  classes: [],
  classBoxes: [],     // 클래스별 박스 수 [{total, approved, pending, ..., masked}] — total 은 가려진 박스를 뺀 수
  classLocked: null,  // 화면에서 지울 수 없는 클래스 번호 Set — null 이면 지우기 단추를 안 그린다(옛 서버·state 전)
  classRemoving: false,  // 클래스 지우기가 도는 중(removeClass) — × 를 빨리 두 번 눌러 묻기 창이 두 번 뜨지 않게
  classAdding: false,    // 클래스 더하기가 도는 중(addClass) — 두 번 누른 단추·Enter 가 묻기 창·요청을 두 번 내지 않게
  samePlaceSaving: false,  // G 뒤 저장을 기다리는 중(openSamePlace) — 그사이 또 누른 G 가 첫 G 의 창을 '다른 창' 이라 하지 않게
  confidentAt: 0.9,
  images: [],         // 펼쳐진 묶음들의 이미지를 이어붙인 것 (탐색 대상)
  chunks: [],         // [{start, end, open, images}]
  total: 0,           // 현재 필터의 전체 이미지 수
  cur: null,          // 현재 이미지 메타
  boxes: [],          // [{cls, cx, cy, w, h, conf, origin}]
  sel: -1,            // 선택된 박스 인덱스
  // 가릴 영역 (masks.py): 학습 세트를 만들 때만 회색으로 칠할 사각형·다각형. 박스와 같은 {cx, cy, w, h} 로 들고
  // 있어 고르기·옮기기·크기 조절을 박스 코드로 한다. 다각형은 꼭짓점 pts 를 더 든다(cx~h 는 바깥 사각형).
  // 서버와는 maskFromWire·maskToWire·maskToBody 로 오간다.
  masks: [],
  msel: -1,           // 고른 가릴 영역 번호 (박스 선택 S.sel 과 함께 쓰지 않는다)
  masksTouched: false,// 이 이미지에서 영역을 손댔나 — 손댄 뒤로만 저장에 영역을 싣는다(영역을 모르는 저장이 덮지 않게)
  maskPoly: false,    // 서버가 다각형 영역을 아는가 (/api/images 의 mask_poly — 옛 서버면 다각형을 시작하지 않는다)
  poly: null,         // 그리는 중인 다각형 {id, pts: [[이미지 x, y], …], cur: 커서} — 닫으면 S.masks 로 (polyStart·polyClose)
  mtpls: [],          // 가릴 영역 템플릿 [{id, name, rects(xyxy), width, height, image_id, camera}] 이름순
  tplGhost: null,     // 템플릿 줄에 마우스를 올린 동안 미리 보는 영역({cx, cy, w, h} 목록)
  curClass: 0,        // 새 박스에 붙일 클래스
  img: null,          // HTMLImageElement
  imgId: null,        // S.img 가 어느 이미지의 사진인가 (onload 때 정한다). S.cur.id 와 다르면 아직 안 떴다
  loadSeq: 0,         // loadImage 순번 — 겹치면 마지막 것만 반영한다
  loading: 0,         // 돌고 있는 loadImage 수 — 0 보다 크면 이미지 정보를 받는 중이다 (imageLoading)
  imgPending: null,   // 사진을 받는 중인 이미지의 메타(S.cur 와 같은 객체). 뜨거나 받지 못하면 null (imageLoading)
  view: { scale: 1, ox: 0, oy: 0 },   // fit = 마지막으로 맞춘 값(fitView — viewIsFit 가 견준다)
  canvasSize: null,   // 마지막으로 보인 캔버스 크기 {w, h} (resizeCanvas — 확대한 화면의 가운데를 지킨다)
  listDone: null,     // 끝 안내를 띄운 장의 id — 보던 목록의 마지막 장을 끝내 목록이 비었다 (renderListDone)
  mode: "box",       // "box" = 새 박스 / "pan" = 화면 끌기 / "sam" = SAM 클릭 / "mask" = 가릴 영역
  ctrl: false,        // Ctrl 을 누르고 있는 동안 두 모드가 뒤바뀐다
  focusByPointer: false,  // 지금 포커스가 마우스로 눌러 온 것인가 — keyForControl 이 본다
  sam: null,          // SAM 사용 가능 여부 {enabled, model, error}
  samBusy: false,     // SAM 요청 중 (중복 클릭 방지)
  undo: [],
  dirty: false,
  dirtyClasses: null, // 저장하지 않은 수정이 있는 채 클래스 목록이 바뀌었을 때 고칠 때 본 목록(dropGoneClasses → usedClassNames)
  rev: 0,             // 수정할 때마다 1 씩. 저장하는 사이에 또 고쳤는지 가린다 (서버의 편집 버전은 S.cur.rev — 다른 것)
  saving: null,       // 진행 중인 저장 요청(Promise). 저장은 한 번에 하나만 돈다
  conflict: null,     // {id, rev} — 다른 탭·작업이 먼저 바꿔 저장이 409 로 막혔다. 풀 때까지 저절로 저장하지 않는다(resolveConflict)
  listSeq: 0,         // 목록 받기 번호(loadImageList) — 마지막 것만 반영한다
  stateSeq: 0,        // 상태 받기 번호(loadState) — 마지막 것만 쓴다. 클래스 목록을 서버 응답으로 바꾸는 더하기·지우기도 올린다
  jobPoll: null,      // 작업 칸 감시 타이머 — 멈추면 늘 null 로(stopJobPoll)
  jobWatch: 0,        // 작업 칸 감시 번호(watchJob) — 늦은 tick 을 버린다
  queue: [],          // 서버의 작업 대기열(배치 자동 라벨링 — jobs.py 머리말) [{id, work_batch, position, …}] — noteQueue 만 쓴다
  jobNow: null,       // 지금 도는 작업(/api/state·작업 칸이 받은 것) — 배치 카드의 '자동 라벨링 중'
  queueSig: "",       // 대기열·도는 작업이 바뀌었나(바뀌면 작업 배치 보기를 다시 그린다)
  queuePoll: null,    // 대기열만 남고 따라가는 작업이 없을 때 상태를 다시 받는 타이머(queuePollNext)
  queueSeen: new Set(),   // 이 탭이 대기열에서 본 항목 번호 — 시작해 끝난 것을 알릴 때까지 남긴다(noteDequeued)
  ids: null,          // 'id 로 열기' 로 지정한 목록 (필터가 "ids" 일 때 탐색 대상)
  listAt: null,       // 지금 목록을 받았을 때의 상태·필터·정렬·묶음 크기 (listControls — reloadList 가 칸을 되돌릴 때 쓴다)
  filterClasses: new Set(),   // 클래스 필터: 고른 것을 **전부** 가진 이미지만 (교집합)
  filterEmpty: false,         // 박스가 하나도 없는 이미지만. 클래스 선택과 함께 못 쓴다
  filterCamera: "",           // 카메라(출처) 필터: "" 전체 / 카메라키 / "__none__" 출처 없음
  filterDomain: "",           // 도메인 필터: "" 전체 / cctv·noncctv·drone / "__none__" 미분류
  filterSplit: "",            // 분할 필터: "" 전체 / train·val·test / "__none__" 미배정
  // 작업 배치 필터: "" 전체 / 배치 번호(글자) / "__none__" 배치 없음. '작업 배치' 보기에서 배치를 열면 여기가 그 번호다
  filterWork: "",
  works: [],                  // 작업 배치 [{id, kind, kind_name, name, note, hold, created_at, counts, total, cameras}] 새것부터 (/api/work-batches)
  workNone: null,             // 배치 없는 이미지의 상태별 장수 {unlabeled, pending, …, total}
  workNoneKey: "__none__",    // '배치 없음' 을 뜻하는 wb= 값 (/api/work-batches 의 none_key)
  statusBusy: false,          // 승인·건너뛰기(setStatus)가 도는 중 — navBusy 참고
  domainBusy: false,          // 도메인 지정이 도는 중 — 그동안의 Q·W·E(꾹 눌렀을 때 반복 입력)는 버린다
  tags: [],                   // [{id, name, n}] 이름순 (/api/tags)
  tagName: {},                // id -> 이름
  tagN: {},                   // id -> 붙은 이미지 수 (좁은 태그를 앞에 — tagsNarrowFirst)
  tagsLoaded: false,          // 태그를 한 번이라도 받았나 — 목록이 먼저 그려졌으면 받은 뒤 다시 그린다
  curTag: null,               // T 로 붙일 태그 id (오른쪽 태그 목록에서 줄을 눌러 고른다)
  tagPick: { ids: [], round: 0, img: null },   // 최근 이미지의 묶음부터 붙인 태그 차례 — 오른쪽 태그 목록의 순서(pickAfter·tagOrder), localStorage 에 남긴다
  // 태그 필터(2026-11-04 여러 개·제외): 넣을 태그 id·뺄 태그 id·넣을 것이 '하나라도' 면 any·'태그 없음' 이면 none
  tagF: { inc: [], exc: [], any: false, none: false },
  tagNoneCount: 0,            // 태그가 하나도 없는 이미지 수 (/api/tags 의 none)
  tagNoneKey: "__none__",     // '태그 없음' 을 뜻하는 tag= 값 (/api/tags 의 none_key)
  tagBusy: false,             // T 가 도는 중 — 꾹 눌렀을 때 반복 입력이 겹치지 않게
  listBusy: false,            // '새로 고침' 가 도는 중 — 그동안의 Q·W·E·T 는 버린다(다음 줄을 엉뚱하게 고른다)
  loadedCount: 0,     // 이 이미지를 열었을 때의 박스 수. 저장 뒤 이보다 적으면 표시한다
  histOpen: false,    // 오른쪽 '변경 내역' 이 펼쳐져 있나
  history: [],        // 이 이미지의 변경 내역 (최근 것부터)
  ghost: null,        // 캔버스에 흰 점선으로 겹쳐 그릴 박스들 (변경 내역 미리 보기)
  predOn: false,      // 예측 비교(P) 켜짐
  pred: null,         // 지금 이미지의 예측 {weights, device, ms, model_classes, preds}
  predLoading: false,
  predSeq: 0,         // 예측 요청 순번 — fetchPreds 를 다시 부르면 앞 요청의 결과를 버린다
  findings: [],       // 라벨과 예측이 어긋나는 곳 (computeFindings)
  predIgnore: new Set(),  // 이 이미지에서 '무시' 한 항목의 키
  findHot: -1,        // 목록에서 마우스를 올린 항목 (캔버스에서 굵게)
};

// 지금 보기: "label" 라벨링 / "gallery" 이미지 보기(gallery.js). setView 로만 바꾼다
let VIEW = "label";
// 왼쪽 태그 필터 칸(makeTagFilter)과, 태그 조건을 바꿔 목록을 다시 받는 중인지(applyTagFilter)
let tagFilter = null;
let tagApplying = false, tagApplyAgain = false;

const canvas = $("#canvas");
const ctx = canvas.getContext("2d");

/* ───────────────────────────── 유틸 ───────────────────────────── */

function classColor(i) {
  return `hsl(${(i * 137.508) % 360} 75% 58%)`;
}

/** 아래쪽 알림. action({label, run})을 주면 글 뒤에 누를 수 있는 단추를 달고 조금 더 오래 둔다(2026-12-14 — 클래스를 바꾼 알림의
 *  '되돌리기'). 단추는 누른 뒤 blur 하고 알림을 닫는다(Space 가 그 단추를 다시 누르지 않게). 글은 글자로만. */
function toast(msg, isErr = false, action = null) {
  const el = $("#toast");
  el.textContent = msg;
  if (action) {
    const b = document.createElement("button");
    b.className = "linkbtn toast-act";
    b.textContent = action.label;
    b.onclick = (e) => { e.currentTarget.blur(); el.classList.add("hidden"); action.run(); };
    el.append(b);
  }
  el.classList.toggle("err", isErr);
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), isErr ? 6000 : action ? 5000 : 2500);
}

async function api(path, opts = {}) {
  const res = await fetch(url(path), {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(errorText(data.detail ?? data.error) || `HTTP ${res.status}`);
    err.status = res.status;      // 부르는 쪽이 404(지워진 이미지) 등을 가린다
    err.data = data;              // 409 충돌의 지금 편집 버전(rev) 같은 덧붙인 값
    throw err;
  }
  return data;
}

/** 서버 오류 본문을 한 줄로. FastAPI 의 입력 검사 실패(422)는 detail 이 [{loc, msg, …}] 배열이라 그대로 Error 에
 *  넣으면 '[object Object]' 가 됐다 — 항목마다 '어디: 무엇' 으로 잇는다. */
function errorText(detail) {
  if (detail == null) return "";
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return JSON.stringify(detail);
  return detail.map((d) => {
    if (!d || typeof d !== "object") return String(d);
    const loc = Array.isArray(d.loc) ? d.loc.filter((x) => x !== "body").join(".") : "";
    return (loc ? `${loc}: ` : "") + (d.msg ?? JSON.stringify(d));
  }).join("; ");
}


/* 화면에 보이는 이름. 로보플로 꼬리(`_jpg.rf.<해시>`, 두 번 내보낸 `_png_png.rf.<해시>` — 6,115장 중
 * 5,607장)·tidy 꼬리(`__<sha1 8자>`·`_2`)와 확장자를 뗀다. 묶음 규칙 grouping.base_name 과 같은 꼴이다(그쪽 _RF·_TIDY
 * 를 고치면 여기도). 파일·DB 의 이름은 그대로 두고 원래 이름은 마우스를 올리면 보인다 — 파일 이름을 태그로 다시 짓는
 * 대신이다(이름 계열·스크린샷 시각을 묶음 규칙이 읽고, seed 의 COCO json·백업이 원래 이름을 가리킨다). */
const RF_TAIL = /(?:[._](?:jpe?g|png|webp|bmp))*\.rf\.[0-9a-z]+/gi;
const TIDY_TAIL = /__[0-9a-f]{8}(?:_\d+)?$/;
function shortName(name) {
  if (!name) return name ?? "";
  const s = name.replace(RF_TAIL, "");
  const dot = s.lastIndexOf(".");
  return (dot > 0 ? s.slice(0, dot) : s).replace(TIDY_TAIL, "") || name;
}

/** 목록의 이름을 [머리, 꼬리] 로 (2026-12-13 UI 리뷰 P2-3) — 좁으면 머리 끝을 말줄임하고 꼬리는 늘 보인다(style.css .bn.mid). 같은
 *  카메라·영상의 줄은 앞이 같고 시각·프레임 번호 같은 끝이 다르다. 꼬리는 끝에서 4~12자 안의 마지막 구분자(_ - . 공백)부터, 없으면
 *  끝 8자. 16자 이하는 나누지 않는다(대개 다 보인다). 넘치지 않으면 두 칸이 이어 붙어 원래 이름 그대로 보인다. */
function splitTail(s) {
  if (s.length <= 16) return [s, ""];
  for (let i = s.length - 4; i >= s.length - 12; i--) if ("_-. ".includes(s[i])) return [s.slice(0, i), s.slice(i)];
  return [s.slice(0, -8), s.slice(-8)];
}

function tagLabel(t) {
  return S.tagName[t] ?? String(t);
}

/** 이미지의 태그 id 를 좁은 것부터 — 붙은 이미지가 적은 태그가 앞, 같으면 이름순. 태그는 나라·도시·장소,
 *  영상 종류·작품처럼 넓은 것과 좁은 것이 섞여 붙어(2,551장이 2~4개) 좁은 것이 출처를 가장 잘 말한다 — 예전 목록
 *  줄은 번호가 앞선 나라 태그를 보였다. 모르는 id(다른 창에서 막 만든 것)는 맨 뒤. */
function tagsNarrowFirst(ids) {
  const n = (t) => S.tagN[t] ?? Infinity;
  return [...(ids || [])].sort((a, b) => (n(a) - n(b)) || tagLabel(a).localeCompare(tagLabel(b)));
}


/* ───────────────────── 좌표 변환 (이미지px <-> 스크린px) ───────────────────── */

function toScreen(ix, iy) {
  return [ix * S.view.scale + S.view.ox, iy * S.view.scale + S.view.oy];
}
function toImage(sx, sy) {
  return [(sx - S.view.ox) / S.view.scale, (sy - S.view.oy) / S.view.scale];
}

/** 정규화 박스를 이미지 픽셀 사각형으로. */
function boxRect(b) {
  const W = S.cur.width, H = S.cur.height;
  return [(b.cx - b.w / 2) * W, (b.cy - b.h / 2) * H, b.w * W, b.h * H];
}

/** 이미지 픽셀 사각형을 이미지 경계 안으로 자른다. 비면 w 나 h 가 0 이 된다. */
function clipRect(x, y, w, h) {
  const W = S.cur.width, H = S.cur.height;
  const x1 = Math.max(0, Math.min(W, x));
  const y1 = Math.max(0, Math.min(H, y));
  const x2 = Math.max(0, Math.min(W, x + w));
  const y2 = Math.max(0, Math.min(H, y + h));
  return [x1, y1, Math.max(0, x2 - x1), Math.max(0, y2 - y1)];
}

/**
 * 이미지 픽셀 사각형을 정규화 박스 필드로. 이미지 밖은 잘라낸다.
 *
 * 서버의 `Box.clamped()` 와 **같은 방식(xyxy 로 펴서 자르기)** 이어야 한다.
 * 예전에는 cx/cy/w/h 를 각각 clamp01 했는데, 그건 클리핑이 아니다.
 * x -500~-300 (이미지 밖) 을 넣으면 cx=clamp01(-0.4)=0, w=0.2 가 되어
 * '이미지 안에 걸친 박스'로 둔갑하고, 서버가 그걸 0~0.1 로 잘라
 * **가장자리에 달라붙은 유령 박스**를 저장했다. 원래 값이 그대로 갔다면
 * `clamped()` 가 w=0 을 만들고 `is_valid()` 가 버렸을 것이다.
 */
function rectToBox(x, y, w, h) {
  const W = S.cur.width, H = S.cur.height;
  const [rx, ry, rw, rh] = clipRect(x, y, w, h);
  return { cx: (rx + rw / 2) / W, cy: (ry + rh / 2) / H, w: rw / W, h: rh / H };
}

/** 서버가 받지 않는 크기인가 — 폭·높이가 0 이면 저장이 422 로 막히고(BoxIn w·h > 0), 1e-4 이하면 저장할 때 조용히
 *  빠진다(yolo_io.is_valid). 이미지 1px 보다 좁아도 쓸모가 없어 함께 막는다. */
function tooSmall(b) {
  return Math.min(b.w * S.cur.width, b.h * S.cur.height) < 1 || Math.min(b.w, b.h) <= 2e-4;
}

/* 가릴 영역 — 서버는 정규화 xyxy, 화면은 박스와 같은 {cx, cy, w, h}.
 * 다각형 — 서버는 꼭짓점 [[x, y], …](masks.py 의 꼴), 화면은 {cx, cy, w, h, pts}: pts 는 정규화 꼭짓점이고 받은
 * 값을 그대로 둔다(덮는 몫이 서버와 끝자리까지 같게 — 사각형처럼 {cx, cy, w, h} 로 오가지 않는다). cx~h 는 바깥 사각형이라
 * 고르기 거르기·목록 크기에만 쓴다(polyMask 가 pts 에서 다시 센다 — 점을 바꾸면 polyMask 로 새로 만들 것). */
const maskFromXyxy = ([x1, y1, x2, y2]) => ({ cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, w: x2 - x1, h: y2 - y1 });
const maskToXyxy = (m) => [m.cx - m.w / 2, m.cy - m.h / 2, m.cx + m.w / 2, m.cy + m.h / 2];
const MASK_DROP = 0.5;      // masks.DROP — 이만큼 이상 가려진 박스는 학습 라벨에서 빠진다
const MASK_MAX = 500;       // masks.MAX_MASKS (11-11 에 50 → 500)
const MASK_MAX_PTS = 100;   // masks.MAX_POINTS — 다각형 하나의 꼭짓점 한도

/** 꼭짓점들의 바깥 사각형 [x1, y1, x2, y2] — 서버 masks.bbox 와 같다(덮는 몫이 다각형을 거르는 데 쓴다). */
function ptsBox(pts) {
  let x1 = pts[0][0], y1 = pts[0][1], x2 = x1, y2 = y1;
  for (const [x, y] of pts) {
    if (x < x1) x1 = x; if (x > x2) x2 = x;
    if (y < y1) y1 = y; if (y > y2) y2 = y;
  }
  return [x1, y1, x2, y2];
}

/** 정규화 꼭짓점으로 화면의 다각형 영역 {cx, cy, w, h, pts}. */
function polyMask(pts) {
  const [x1, y1, x2, y2] = ptsBox(pts);
  return { cx: (x1 + x2) / 2, cy: (y1 + y2) / 2, w: x2 - x1, h: y2 - y1, pts };
}

/** 서버의 꼴(사각형 [x1, y1, x2, y2]·다각형 [[x, y], …]) → 화면의 영역. */
function maskFromWire(w) {
  return Array.isArray(w[0]) ? polyMask(w.map((p) => [p[0], p[1]])) : maskFromXyxy(w);
}

/** 화면의 영역 → 서버의 꼴(이력·템플릿·'같은 자리' 판정이 쓰는 꼴). */
function maskToWire(m) {
  return m.pts ? m.pts.map((p) => [p[0], p[1]]) : maskToXyxy(m);
}

/** 저장(PUT boxes·템플릿 저장)에 싣는 꼴 — 사각형 {x1, y1, x2, y2}, 다각형 {pts} (server.MaskIn). */
function maskToBody(m) {
  if (m.pts) return { pts: maskToWire(m) };
  const [x1, y1, x2, y2] = maskToXyxy(m);
  return { x1, y1, x2, y2 };
}

/** 박스 넓이 가운데 가릴 영역들의 **합집합**이 덮는 몫(0~1). 서버 masks.covered 와 같은 식이다(좌표 압축 — 영역마다 제 칸에
 *  표시하고 표시된 칸의 넓이를 줄·칸 순서로 더한다. 11-11 전에는 칸마다 모든 영역을 견줘 영역 수의 세제곱이었다. 다각형이
 *  걸린 박스는 세로 띠로 — maskSlabs, 2026-11-19) — 고치면 둘 다. 그릴 때마다(끄는 동안 매 프레임) 박스마다 부른다. */
function maskCover(b, masks = S.masks) {
  const bx1 = b.cx - b.w / 2, by1 = b.cy - b.h / 2, bx2 = b.cx + b.w / 2, by2 = b.cy + b.h / 2;
  const area = (bx2 - bx1) * (by2 - by1);
  if (!(area > 0) || !masks.length) return 0;
  const parts = [], polys = [];
  for (const m of masks) {
    if (m.pts) {
      const [x1, y1, x2, y2] = ptsBox(m.pts);
      if (x2 > bx1 && x1 < bx2 && y2 > by1 && y1 < by2) polys.push(m.pts);
      continue;
    }
    const [x1, y1, x2, y2] = maskToXyxy(m);
    const a = Math.max(x1, bx1), t = Math.max(y1, by1), c = Math.min(x2, bx2), d = Math.min(y2, by2);
    if (c > a && d > t) parts.push([a, t, c, d]);
  }
  if (polys.length) return Math.min(1, maskSlabs(bx1, by1, bx2, by2, parts, polys) / area);
  if (!parts.length) return 0;
  const xs = [...new Set(parts.flatMap((p) => [p[0], p[2]]))].sort((u, v) => u - v);
  const ys = [...new Set(parts.flatMap((p) => [p[1], p[3]]))].sort((u, v) => u - v);
  const xi = new Map(xs.map((v, i) => [v, i])), yi = new Map(ys.map((v, j) => [v, j]));
  const ny = ys.length - 1;
  const cell = new Uint8Array((xs.length - 1) * ny);     // 칸 (i, j) 가 덮였나 — 줄 i 마다 ny 칸
  for (const [a, t, c, d] of parts) {
    const j1 = yi.get(t), j2 = yi.get(d);
    for (let i = xi.get(a), i2 = xi.get(c); i < i2; i++) cell.fill(1, i * ny + j1, i * ny + j2);
  }
  let inside = 0;
  for (let i = 0; i < xs.length - 1; i++) {
    const dx = xs[i + 1] - xs[i], row = i * ny;
    for (let j = 0; j < ny; j++) {
      if (cell[row + j]) inside += dx * (ys[j + 1] - ys[j]);
    }
  }
  return Math.min(1, inside / area);
}

/** 박스 안에서 사각형 조각(parts — 박스로 자른 [a, t, c, d])과 다각형들(polys — 정규화 꼭짓점)의 합집합 넓이. 서버
 *  masks._slab_union 과 **연산 순서까지** 같은 식이다(세로 띠: 경계는 박스·사각형의 x, 꼭짓점 x, 변끼리·변과 가로선이 엇갈리는 x
 *  — 그 사이에서는 단면 길이가 직선이라 가운데 단면 × 폭이 정확한 넓이다. 다각형의 안은 홀짝 규칙) — 고치면 둘 다
 *  (tests/test_js_parity.py 가 끝자리까지 견준다). */
function maskSlabs(bx1, by1, bx2, by2, parts, polys) {
  const per = polys.map((pts) => pts.map((p, i) => {
    const q = pts[(i + 1) % pts.length];
    return [p[0], p[1], q[0], q[1]];
  }));
  const xs = new Set([bx1, bx2]);
  const lines = [by1, by2];
  for (const [a, t, c, d] of parts) {
    xs.add(a);
    xs.add(c);
    lines.push(t);
    lines.push(d);
  }
  const near = [];
  for (const es of per) {
    for (const e of es) {
      xs.add(e[0]);
      if (Math.max(e[0], e[2]) >= bx1 && Math.min(e[0], e[2]) <= bx2
          && Math.max(e[1], e[3]) >= by1 && Math.min(e[1], e[3]) <= by2) near.push(e);
    }
  }
  for (let i = 0; i < near.length; i++) {
    const [xa, ya, xb, yb] = near[i];
    for (const h of lines) {
      if ((ya - h) * (yb - h) < 0) xs.add(xa + (h - ya) * (xb - xa) / (yb - ya));
    }
    for (let j = i + 1; j < near.length; j++) {
      const [xc, yc, xd, yd] = near[j];
      const rx = xb - xa, ry = yb - ya, sx = xd - xc, sy = yd - yc;
      const den = rx * sy - ry * sx;
      if (den === 0) continue;
      const qx = xc - xa, qy = yc - ya;
      const t = (qx * sy - qy * sx) / den;
      const u = (qx * ry - qy * rx) / den;
      if (0 < t && t < 1 && 0 < u && u < 1) xs.add(xa + t * rx);
    }
  }
  const cuts = [...xs].filter((v) => bx1 <= v && v <= bx2).sort((u, v) => u - v);
  let inside = 0;
  for (let k = 0; k < cuts.length - 1; k++) {
    const x0 = cuts[k], x1 = cuts[k + 1];
    const xm = (x0 + x1) / 2;
    const spans = [];
    for (const [a, t, c, d] of parts) {
      if (a < xm && xm < c) spans.push([t, d]);
    }
    for (const es of per) {
      const ys = [];
      for (const [xa, ya, xb, yb] of es) {
        if ((xa <= xm && xm < xb) || (xb <= xm && xm < xa)) ys.push(ya + (xm - xa) * (yb - ya) / (xb - xa));
      }
      ys.sort((u, v) => u - v);
      for (let j = 0; j + 1 < ys.length; j += 2) {
        const lo = Math.max(ys[j], by1), hi = Math.min(ys[j + 1], by2);
        if (hi > lo) spans.push([lo, hi]);
      }
    }
    if (!spans.length) continue;
    spans.sort((p, q) => p[0] - q[0] || p[1] - q[1]);
    let [lo, hi] = spans[0];
    let run = 0;
    for (let q = 1; q < spans.length; q++) {
      const [s, e] = spans[q];
      if (s > hi) {
        run += hi - lo;
        lo = s; hi = e;
      } else if (e > hi) {
        hi = e;
      }
    }
    run += hi - lo;
    inside += (x1 - x0) * run;
  }
  return inside;
}

/** 이동용. 크기를 유지한 채 이미지 안으로 밀어 넣는다 (잘라서 줄이지 않는다). */
function rectToBoxInside(x, y, w, h) {
  const W = S.cur.width, H = S.cur.height;
  return rectToBox(
    Math.max(0, Math.min(W - Math.min(w, W), x)),
    Math.max(0, Math.min(H - Math.min(h, H), y)),
    w, h,
  );
}

function fitView() {
  if (!S.cur) return;
  const cw = canvas.clientWidth, ch = canvas.clientHeight;
  if (cw < 2 || ch < 2) {
    // 이미지 onload가 레이아웃보다 먼저 끝나면 캔버스 크기가 아직 0이다.
    // ResizeObserver가 크기를 잡아준 뒤 다시 맞춘다.
    S.pendingFit = true;
    return;
  }
  S.pendingFit = false;
  const scale = Math.min(cw / S.cur.width, ch / S.cur.height) * 0.98;
  S.view.scale = scale;
  S.view.ox = (cw - S.cur.width * scale) / 2;
  S.view.oy = (ch - S.cur.height * scale) / 2;
  S.view.fit = { scale, ox: S.view.ox, oy: S.view.oy };     // 맞춘 그대로인가(viewIsFit) — 창 크기가 바뀌면 다시 맞춘다
  draw();
}

/** 지금 화면이 맞춤(fitView) 그대로인가 — 그 뒤에 확대·이동했으면 아니다. 확대·이동하는 곳마다 표시를 달지 않고 값으로 견준다. */
function viewIsFit() {
  const f = S.view.fit;
  return !!f && f.scale === S.view.scale && f.ox === S.view.ox && f.oy === S.view.oy;
}

/** 캔버스 오른쪽 아래의 배율(2026-12-13 UI 리뷰 P1-3) — 원본 1px 이 화면(CSS) 몇 px 인가. 맞춤 그대로면 '맞춤' 을 붙인다.
 *  draw 가 그릴 때마다 부른다 — 글이 같으면 쓰지 않는다. */
function renderZoom() {
  const el = $("#zoom-pct");
  if (!el) return;
  const p = S.view.scale * 100;
  const t = S.cur && S.img ? `${viewIsFit() ? "맞춤 " : ""}${p < 10 ? p.toFixed(1) : Math.round(p)}%` : "";
  if (el.textContent !== t) el.textContent = t;
}

/* ───────────────────────────── 렌더링 ───────────────────────────── */

/** 캔버스 크기를 창에 맞춘다(창 크기·칸 폭이 바뀔 때 — resize·ResizeObserver). 화면이 맞춤 그대로면 새 크기에 다시 맞추고, 사람이
 *  확대·이동한 화면은 배율을 두고 가운데에 보던 자리를 가운데에 둔다(2026-12-13 UI 리뷰 P1-3 — 전에는 처음 맞출 때만 맞추고 배율·
 *  위치를 그대로 둬, 창을 줄이면 이미지 오른쪽이 잘려 '맞춤' 을 다시 눌러야 했다). 숨어서 0 이 된 크기는 기억하지 않는다 — 다시
 *  보일 때 숨기 전 크기와 견준다. */
function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  const cw = canvas.clientWidth, ch = canvas.clientHeight;
  canvas.width = Math.round(cw * dpr);
  canvas.height = Math.round(ch * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const prev = S.canvasSize;
  const shown = cw >= 2 && ch >= 2;
  if (shown) S.canvasSize = { w: cw, h: ch };
  if (S.cur && (S.pendingFit || !S.view.scale || viewIsFit())) { fitView(); return; }
  if (S.cur && shown && prev && (prev.w !== cw || prev.h !== ch)) {
    S.view.ox += (cw - prev.w) / 2;
    S.view.oy += (ch - prev.h) / 2;
  }
  draw();
}

const HANDLE = 8;
/** 박스·영역을 누른 자리에서 이만큼(화면 px, 곧은 거리) 움직이기 전에는 옮기기·크기 조절로 치지 않는다 — 고르려고 누른 손의
 *  떨림. 2026-12-03 사용자 보고('클릭만 했는데 박스가 이동')로 3px(가로+세로)에서 올렸다: 가로 2px·세로 1px 떨림도 옮기기였고,
 *  실제 변경 이력(그때까지 1만 9천 줄)에서 6px 이하로 박스 하나만 옮긴 저장은 2분 안에 되돌린 것이 17%(38/229)로 크기를 조금
 *  바꾼 저장(0.3%, 29/10,629)보다 훨씬 많았다. 넘은 뒤에는 누른 자리부터 움직인 만큼 그대로 따라가므로 잃는 정밀도는 없다. */
const CLICK_SLOP = 6;

function handlePositions(b) {
  const [x, y, w, h] = boxRect(b);
  const pts = [
    ["nw", x, y], ["n", x + w / 2, y], ["ne", x + w, y],
    ["e", x + w, y + h / 2], ["se", x + w, y + h],
    ["s", x + w / 2, y + h], ["sw", x, y + h], ["w", x, y + h / 2],
  ];
  return pts.map(([k, ix, iy]) => [k, ...toScreen(ix, iy)]);
}

function draw() {
  renderDrawState();      // 가릴 영역 사각형을 끄기 시작·놓기·잃기를 아래 단축키 줄이 따라가게 (renderDrawState)
  renderZoom();           // 배율·숫자 키의 대상도 그릴 때마다 따라간다(글이 같으면 쓰지 않는다) — 확대·고르기·영역 고르기 어느 길로든
  renderClassTarget();
  // 지금 이미지의 사진이 아직 안 떴으면(받는 중) 앞 장 그림을 그대로 둔다 — 앞 사진 위에 이 이미지의 박스를
  // 그리지 않게. 받지 못했으면 loadImage 의 onerror 가 S.img 를 비워 빈 화면이 된다.
  if (S.cur && S.img && S.imgId !== S.cur.id) return;
  const cw = canvas.clientWidth, ch = canvas.clientHeight;
  ctx.clearRect(0, 0, cw, ch);
  if (!S.cur || !S.img) return;

  const [ox, oy] = [S.view.ox, S.view.oy];
  const sw = S.cur.width * S.view.scale;
  const sh = S.cur.height * S.view.scale;
  ctx.drawImage(S.img, ox, oy, sw, sh);

  // 가릴 영역은 박스 밑에 깐다 — 영역에 걸친 박스의 테두리가 위로 보이게
  if (S.masks.length) drawMasks();
  const cover = S.masks.length ? S.boxes.map((b) => maskCover(b)) : null;

  S.boxes.forEach((b, i) => {
    const [ix, iy, iw, ih] = boxRect(b);
    const [x, y] = toScreen(ix, iy);
    const w = iw * S.view.scale, h = ih * S.view.scale;
    const color = classColor(b.cls);
    const selected = i === S.sel;
    // 가릴 영역에 반 이상 가려져 학습 라벨에서 빠지는 박스는 흐리게 (DB 에는 남는다)
    const out = cover !== null && cover[i] >= MASK_DROP;
    const alpha = out ? 0.4 : 1;
    ctx.globalAlpha = alpha;

    ctx.lineWidth = selected ? 2.5 : 1.5;
    ctx.strokeStyle = color;
    // 자동 라벨 중 신뢰도가 낮은 것은 점선으로 눈에 띄게 한다.
    ctx.setLineDash(out ? [3, 3] : b.conf != null && b.conf < 0.5 ? [6, 4] : []);
    ctx.strokeRect(x, y, w, h);
    ctx.setLineDash([]);

    if (selected) {
      ctx.fillStyle = color.replace(")", " / 0.12)");
      ctx.globalAlpha = 0.15;
      ctx.fillRect(x, y, w, h);
      ctx.globalAlpha = alpha;
    }

    // 라벨 칩
    const name = S.classes[b.cls] ?? `cls_${b.cls}`;
    const text = b.conf != null ? `${name} ${b.conf.toFixed(2)}` : name;
    ctx.font = "11px 'Malgun Gothic', Consolas, monospace";
    const tw = ctx.measureText(text).width + 8;
    const ty = y - 15 < 0 ? y + 1 : y - 15;
    ctx.fillStyle = color;
    ctx.fillRect(x, ty, tw, 14);
    ctx.fillStyle = "#14161a";
    ctx.fillText(text, x + 4, ty + 11);

    if (selected) drawHandles(b);
    ctx.globalAlpha = 1;
  });
  // 고른 가릴 영역의 손잡이는 박스 위에 — 박스 밑에 깔린 영역도 크기를 바꿀 수 있게(다각형은 꼭짓점·변 가운데 손잡이)
  if (S.msel >= 0 && S.masks[S.msel]) {
    const m = S.masks[S.msel];
    if (m.pts) drawPolyHandles(m); else drawHandles(m);
  }
  if (S.poly) drawPolyDraft();
  if (drag && drag.mode === "new" && drag.cur) drawRectDraft();

  if (S.predOn) drawFindings();

  // 변경 내역에 마우스를 올린 동안: 그 저장 직전의 박스를 흰 점선으로 겹쳐 그린다.
  if (S.ghost) {
    ctx.save();
    ctx.setLineDash([5, 3]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(255, 255, 255, 0.95)";
    ctx.font = "11px 'Malgun Gothic', Consolas, monospace";
    ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
    for (const b of S.ghost) {
      const [ix, iy, iw, ih] = boxRect(b);
      const [x, y] = toScreen(ix, iy);
      ctx.strokeRect(x, y, iw * S.view.scale, ih * S.view.scale);
      ctx.fillText(clsName(b.cls), x + 2, y + ih * S.view.scale - 3);
    }
    ctx.restore();
  }

  // 가릴 영역 템플릿 줄에 마우스를 올린 동안: 그 템플릿의 영역을 노란 점선으로 — 적용하면 덮일 자리.
  if (S.tplGhost) {
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = "rgba(255, 214, 10, 0.95)";
    ctx.fillStyle = "rgba(255, 214, 10, 0.15)";
    for (const m of S.tplGhost) {
      if (m.pts) {
        polyPath(m.pts);
        ctx.fill("evenodd");
        ctx.stroke();
        continue;
      }
      const [ix, iy, iw, ih] = boxRect(m);
      const [x, y] = toScreen(ix, iy);
      ctx.fillRect(x, y, iw * S.view.scale, ih * S.view.scale);
      ctx.strokeRect(x, y, iw * S.view.scale, ih * S.view.scale);
    }
    ctx.restore();
  }
}

/** 정규화 꼭짓점의 닫힌 경로를 지금 화면 좌표로 그린다(채우기·긋기는 부르는 쪽 — 채우기는 'evenodd', 서버와 같은 홀짝 규칙). */
function polyPath(pts) {
  const W = S.cur.width, H = S.cur.height;
  ctx.beginPath();
  pts.forEach(([x, y], i) => {
    const [sx, sy] = toScreen(x * W, y * H);
    if (i) ctx.lineTo(sx, sy); else ctx.moveTo(sx, sy);
  });
  ctx.closePath();
}

/** 고른 다각형의 손잡이 — 꼭짓점(네모, 끌면 옮김·우클릭이면 지움)과 변 가운데(동그라미, 끌면 꼭짓점이 생김). */
function drawPolyHandles(m) {
  ctx.save();
  ctx.globalAlpha = 1;
  ctx.lineWidth = 1;
  ctx.strokeStyle = "#14161a";
  for (const [, hx, hy] of polyMidpoints(m)) {
    ctx.fillStyle = "rgba(255, 255, 255, 0.55)";
    ctx.beginPath();
    ctx.arc(hx, hy, HANDLE / 2 - 1, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  ctx.fillStyle = "#fff";
  for (const [, hx, hy] of polyVertices(m)) {
    ctx.fillRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE);
    ctx.strokeRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE);
  }
  ctx.restore();
}

/** 그리는 중인 다각형(S.poly — 이미지 픽셀 꼭짓점) — 칠해질 모양(빗금)과 찍은 변, 마지막 점에서 커서까지의 점선. */
function drawPolyDraft() {
  const P = S.poly;
  if (!P || P.id !== S.cur.id || !P.pts.length) return;
  const pts = P.pts.map(([x, y]) => toScreen(x, y));
  const cur = P.cur ? toScreen(...P.cur) : null;
  ctx.save();
  if (pts.length + (cur ? 1 : 0) >= 3) {          // 닫으면 덮일 자리 — 커서를 마지막 점으로 친 모양
    ctx.beginPath();
    [...pts, ...(cur ? [cur] : [])].forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.fillStyle = hatchPattern();
    ctx.fill("evenodd");
  }
  ctx.lineWidth = 2;
  ctx.strokeStyle = "#ffffff";
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.stroke();
  if (cur) {
    ctx.setLineDash([5, 3]);
    ctx.beginPath();
    ctx.moveTo(...pts[pts.length - 1]);
    ctx.lineTo(...cur);
    if (pts.length >= 2) ctx.lineTo(...pts[0]);    // 닫히는 변
    ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.fillStyle = "#fff";
  ctx.strokeStyle = "#14161a";
  ctx.lineWidth = 1;
  pts.forEach(([x, y], i) => {
    const r = i === 0 && pts.length >= 3 ? HANDLE : HANDLE / 2;     // 첫 점 — 누르면 닫힌다
    ctx.fillRect(x - r / 2, y - r / 2, r, r);
    ctx.strokeRect(x - r / 2, y - r / 2, r, r);
  });
  ctx.restore();
}

/** 끌어서 그리는 중인 사각형(drag.mode "new" — 새 박스·SAM 범위·가릴 영역) — 누른 점(drag.ix·iy)에서 커서(drag.cur)까지.
 *  가릴 영역은 칠해질 모양(빗금 회색) 그대로. 2026-11-29 에 mousemove 에서 여기로 옮겼다 — 사각형을 끄는 동안 W·A·S·D 로
 *  화면을 옮기면(panBy) 마우스가 움직이지 않아도 다시 그려야 해서(그 전에는 draw() 가 미리 보기를 지웠다). */
function drawRectDraft() {
  const [ix, iy] = drag.cur;
  const [x1, y1] = toScreen(Math.min(drag.ix, ix), Math.min(drag.iy, iy));
  const [x2, y2] = toScreen(Math.max(drag.ix, ix), Math.max(drag.iy, iy));
  ctx.save();
  if (drag.mask) {
    ctx.fillStyle = hatchPattern();
    ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
  }
  ctx.strokeStyle = drag.mask ? "#ffffff" : classColor(S.curClass);
  ctx.lineWidth = 2;
  ctx.setLineDash([5, 3]);
  ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  ctx.restore();
}

const clsName = (i) => S.classes[i] ?? `cls_${i}`;

/** 고른 박스(또는 가릴 영역)의 크기 조절 손잡이 8개. */
function drawHandles(b) {
  ctx.save();
  ctx.globalAlpha = 1;
  ctx.fillStyle = "#fff";
  ctx.strokeStyle = "#14161a";
  ctx.lineWidth = 1;
  for (const [, hx, hy] of handlePositions(b)) {
    ctx.fillRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE);
    ctx.strokeRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE);
  }
  ctx.restore();
}

/* 가릴 영역의 빗금 — 학습 때 칠할 회색(114)을 반투명으로 깔고 흰 사선을 긋는다. 한 번 만들어 다시 쓴다. */
let maskHatch = null;
function hatchPattern() {
  if (maskHatch) return maskHatch;
  const c = document.createElement("canvas");
  c.width = c.height = 10;
  const g = c.getContext("2d");
  g.fillStyle = "rgba(114, 114, 114, 0.6)";
  g.fillRect(0, 0, 10, 10);
  g.strokeStyle = "rgba(240, 240, 240, 0.55)";
  g.lineWidth = 1.5;
  g.beginPath();
  for (const k of [-10, 0, 10]) { g.moveTo(k, 10); g.lineTo(k + 10, 0); }
  g.stroke();
  maskHatch = ctx.createPattern(c, "repeat");
  return maskHatch;
}

function drawMasks() {
  ctx.save();
  ctx.fillStyle = hatchPattern();
  S.masks.forEach((m, i) => {
    const selected = i === S.msel;
    ctx.lineWidth = selected ? 2.5 : 1.5;
    ctx.strokeStyle = selected ? "#ffffff" : "rgba(220, 220, 220, 0.9)";
    ctx.setLineDash(selected ? [] : [4, 3]);
    if (m.pts) {                                  // 다각형 — 학습 세트처럼 홀짝 규칙으로 칠한다(masks.poly_pixels)
      polyPath(m.pts);
      ctx.fill("evenodd");
      ctx.stroke();
      return;
    }
    const [ix, iy, iw, ih] = boxRect(m);
    const [x, y] = toScreen(ix, iy);
    const w = iw * S.view.scale, h = ih * S.view.scale;
    ctx.fillRect(x, y, w, h);
    ctx.strokeRect(x, y, w, h);
  });
  ctx.restore();
}

/* ───────────────────────────── 마우스 ───────────────────────────── */

let drag = null;

/** 끄는 동안 대상이 없어졌나 — 끄던 박스가 지워졌거나(Ctrl+Z·Delete·우클릭·SAM 다듬기·되돌리기) 그리던 이미지에서
 *  넘어갔다. 예전에는 mousemove 가 TypeError 를 냈고, mouseup 이 관계없는 되돌리기 한 칸을 버렸다. */
function dragLost() {
  if (!S.cur) return true;
  if (drag.box) return !(drag.mask ? S.masks : S.boxes).includes(drag.box);
  return drag.id !== undefined && drag.id !== S.cur.id;
}

/** 끄는 박스(가릴 영역이면 drag.mask)를 nb 로 바꾼다. 되돌리기는 처음 바꿀 때 한 번 쌓는다 — 누르기만 하고 놓으면 쌓을
 *  것도 거둘 것도 없다. */
function editDragBox(nb) {
  if (!drag.edited) { pushUndo(); drag.edited = true; }
  Object.assign(drag.box, nb);
  if (drag.mask) S.masksTouched = true;
  // 좌표를 바꾸는 이 자리에서 사람이 고친 박스로 둔다 — 전에는 놓을 때(onMouseUp)만 바꿔, 끄는 도중 ↓·Space 로 넘기거나 자동 저장이
  // 돌면 옮긴 좌표가 origin auto·신뢰도 그대로 저장됐고, 다음 자동 라벨링(keep_human_boxes)이 그 박스를 예측으로 바꿨다(2026-12-20 4차
  // 전체 리뷰 P1-02). 고르기만 한 누르기는 여기에 오지 않는다(CLICK_SLOP — 고르기만으로 '수동' 이 되던 옛 버그는 그대로 막힌다)
  else { drag.box.origin = "human"; drag.box.conf = null; }
  markDirty();
  draw();
}

/** 누른 자리(d.sx, d.sy)에서 CLICK_SLOP 넘게 움직였나 — 아직이면 그 누르기는 고르기(클릭)다. */
function pastClickSlop(d, sx, sy) {
  return Math.hypot(sx - d.sx, sy - d.sy) >= CLICK_SLOP;
}

function mousePos(e) {
  const r = canvas.getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
}

const MODE_LABEL = { box: "새 박스", pan: "화면 끌기", sam: "SAM 클릭", mask: "가릴 영역" };

/** Ctrl 을 누르고 있으면 화면 끌기와 현재 편집 모드가 뒤바뀐다. */
function effectiveMode() {
  if (!S.ctrl) return S.mode;
  return S.mode === "pan" ? "box" : "pan";
}

function setMode(mode) {
  if (!MODE_LABEL[mode]) return;
  if (mode === "sam" && S.sam && S.sam.enabled === false) {
    toast("SAM 이 꺼져 있습니다 (config.yaml 의 sam.enabled)", true);
    return;
  }
  // 영역은 가릴 영역 모드에서만 고르고 옮긴다 — 다른 모드로 가면 고른 영역을 놓는다(Del 이 엉뚱한 것을 지우지 않게)
  if (mode !== "mask" && S.msel >= 0) { S.msel = -1; renderBoxList(); draw(); }
  if (mode !== "mask") polyCancel("그리던 다각형을 버렸습니다 (다른 모드로 바꿈)");
  S.mode = mode;
  renderMode();
}

function renderMode() {
  const eff = effectiveMode();
  canvas.style.cursor =
    eff === "pan" ? (drag && drag.mode === "pan" ? "grabbing" : "grab")
    : S.samBusy ? "progress"
    : "crosshair";
  renderDrawState();

  // 캔버스 위의 그리는 도구 (2026-11-29 재배치 — GPT-6.2 Astra 제안 1번, 사용자 '위 줄 하나로'. 전에는 아래 줄의 '모드 표시'
  // #mode-badge 가 글자로 알렸다): 지금 도구에 on, Ctrl 로 잠시 바뀐 동안은 그 도구에 temp(점선), SAM 이 답을 기다리는 동안은 busy
  document.querySelectorAll(".tool-bar [data-mode]").forEach((b) => {
    const on = b.dataset.mode === eff;
    b.classList.toggle("on", on);
    b.classList.toggle("temp", on && S.ctrl);
    b.classList.toggle("busy", b.dataset.mode === "sam" && !!S.samBusy);
    b.setAttribute("aria-pressed", on ? "true" : "false");
  });
  // 다각형의 꼭짓점 수 — 모드 표시에 있던 것을 그리는 중 안내 띠로
  const n = $("#poly-n");
  if (n && S.poly) n.textContent = String(S.poly.pts.length);
  // 가릴 영역 템플릿 칸은 가릴 영역(M) 도구일 때만 (GPT-6.2 Astra 비평 2단계). Ctrl 로 잠시 화면 끌기가 된 동안은
  // 그대로 둔다(S.mode — eff 가 아니다, 칸이 깜박이지 않게). 숨기는 칸 위에 마우스가 있으면 mouseleave 가 오지 않으니
  // 템플릿 미리 보기(점선)도 여기서 끈다
  const tpl = $("#sec-mtpl");
  if (tpl) {
    const show = S.mode === "mask";
    tpl.classList.toggle("hidden", !show);
    if (!show && S.tplGhost) {
      S.tplGhost = null;
      if (S.cur && S.imgId === S.cur.id) draw();
    }
  }
}

/* ───────────────────────────── SAM ───────────────────────────── */

async function loadSamStatus() {
  try {
    S.sam = await api("/api/sam");
  } catch {
    S.sam = { enabled: false, error: "상태를 확인할 수 없습니다" };
  }
  const btn = $("#btn-sam");
  if (btn) btn.disabled = !S.sam.enabled;
}

/**
 * SAM 에게 박스 하나를 받아 추가한다.
 * point 만 주면 클릭 한 번으로, box 를 주면 그 범위를 다듬는다.
 * replace >= 0 이면 그 인덱스의 박스를 갈아끼운다.
 */
async function samBox({ point, box, replace = -1 }) {
  if (!S.cur || S.samBusy) return;
  S.samBusy = true;
  renderMode();
  // 응답을 기다리는 사이에 다른 이미지로 넘어가거나 박스 목록이 바뀔 수 있다. 요청한
  // 이미지와 박스를 붙잡아 두고, 달라졌으면 결과를 버린다 — 예전에는 넘어간 이미지에
  // SAM 박스가 붙어 그 이미지에 저장됐고, 다듬기는 번호가 밀린 엉뚱한 박스를 갈아끼웠다.
  const id = S.cur.id;
  const target = replace >= 0 ? S.boxes[replace] : null;
  try {
    const body = { cls: target ? target.cls : S.curClass };
    if (point) body.point = point;
    if (box) body.box = box;
    const r = await api(`/api/images/${id}/segment`, { method: "POST", body });
    if (!S.cur || S.cur.id !== id) return;
    const at = target ? S.boxes.indexOf(target) : -1;
    if (target && at < 0) { toast("다듬는 사이에 박스가 바뀌어 SAM 결과를 버렸습니다"); return; }
    pushUndo();
    if (target) {
      // 열었을 때의 클래스(cls0)도 남긴다 — '같은 자리 일괄 수정' 이 원래 클래스로 짝을 찾는다
      S.boxes[at] = { ...r.box, cls: target.cls, cls0: target.cls0 };
      selectBox(at);
    } else {
      S.boxes.push(r.box);
      selectBox(S.boxes.length - 1);
    }
    markDirty();
    refresh();
  } catch (err) {
    toast(`SAM 실패: ${err.message}`, true);
  } finally {
    S.samBusy = false;
    renderMode();
  }
}

/** 선택한 박스를 SAM 으로 다듬는다. */
function samRefineSelected() {
  if (S.sel < 0) { toast("다듬을 박스를 먼저 고르세요"); return; }
  const b = S.boxes[S.sel];
  samBox({
    box: [b.cx - b.w / 2, b.cy - b.h / 2, b.cx + b.w / 2, b.cy + b.h / 2],
    replace: S.sel,
  });
}

/** 고른 박스 b(기본은 S.sel 의 박스, 가릴 영역이면 그 영역)의 손잡이를 눌렀나. */
function hitHandle(sx, sy, b = S.sel >= 0 ? S.boxes[S.sel] : null) {
  if (!b) return null;
  for (const [k, hx, hy] of handlePositions(b)) {
    if (Math.abs(sx - hx) <= HANDLE && Math.abs(sy - hy) <= HANDLE) return k;
  }
  return null;
}

/** 누른 자리의 박스 번호(겹치면 가장 작은 것). list 를 주면 그 목록에서. */
function hitBox(sx, sy, list = S.boxes) {
  const [ix, iy] = toImage(sx, sy);
  let best = -1, bestArea = Infinity;
  list.forEach((b, i) => {
    const [x, y, w, h] = boxRect(b);
    if (ix >= x && ix <= x + w && iy >= y && iy <= y + h && w * h < bestArea) {
      best = i; bestArea = w * h;
    }
  });
  return best;
}

/** 이미지 픽셀 (ix, iy) 가 다각형(정규화 꼭짓점) 안인가 — 홀짝 규칙(그림·학습 세트와 같다). */
function inPoly(ix, iy, pts) {
  const x = ix / S.cur.width, y = iy / S.cur.height;
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xa, ya] = pts[i], [xb, yb] = pts[j];
    if ((ya > y) !== (yb > y) && x < xa + (y - ya) * (xb - xa) / (yb - ya)) inside = !inside;
  }
  return inside;
}

/** 다각형의 넓이(이미지 픽셀², 신발끈) — 고르기에서 작은 것을 먼저, 너무 작은 다각형 막기. */
function polyAreaPx(pts) {
  // 홀짝 규칙으로 실제 덮는 넓이 — 신발끈 공식은 꼬인 다각형(8자)에서 두 고리가 지워져 0 에 가까웠고
  // 닫지도 못했다. 서버 masks.poly_area 와 같은 식(덮는 몫의 maskSlabs) — 고치면 둘 다(tests/test_js_parity.py).
  const [x1, y1, x2, y2] = ptsBox(pts);
  if (!(x2 > x1 && y2 > y1)) return 0;
  return maskSlabs(x1, y1, x2, y2, [], [pts]) * S.cur.width * S.cur.height;
}

/** 누른 자리의 가릴 영역 번호(겹치면 가장 작은 것) — 다각형은 **안쪽**을 눌렀을 때만(바깥 사각형이 아니라: 대각선 영역의
 *  빈 모서리를 눌러도 그 영역이 잡히면 그 자리에 새 영역을 그릴 수 없다). */
function hitMask(sx, sy) {
  const [ix, iy] = toImage(sx, sy);
  let best = -1, bestArea = Infinity;
  S.masks.forEach((m, i) => {
    const [x, y, w, h] = boxRect(m);
    if (!(ix >= x && ix <= x + w && iy >= y && iy <= y + h)) return;
    if (m.pts && !inPoly(ix, iy, m.pts)) return;
    const a = m.pts ? polyAreaPx(m.pts) : w * h;
    if (a < bestArea) { best = i; bestArea = a; }
  });
  return best;
}

/** 다각형의 꼭짓점 손잡이 [[번호, 화면 x, 화면 y], …]. */
function polyVertices(m) {
  const W = S.cur.width, H = S.cur.height;
  return m.pts.map(([x, y], i) => [i, ...toScreen(x * W, y * H)]);
}

/** 다각형의 변 가운데 손잡이 [[변 번호(꼭짓점 i 와 i+1 사이), 화면 x, 화면 y], …] — 끌면 그 자리에 꼭짓점이 생긴다. */
function polyMidpoints(m) {
  const W = S.cur.width, H = S.cur.height, n = m.pts.length;
  return m.pts.map(([x, y], i) => {
    const [x2, y2] = m.pts[(i + 1) % n];
    return [i, ...toScreen((x + x2) / 2 * W, (y + y2) / 2 * H)];
  });
}

/** 손잡이 목록에서 (sx, sy) 를 누른 것의 번호, 없으면 -1. */
function hitPoint(sx, sy, handles) {
  for (const [i, hx, hy] of handles) {
    if (Math.abs(sx - hx) <= HANDLE && Math.abs(sy - hy) <= HANDLE) return i;
  }
  return -1;
}

// 마우스 처리기는 이름을 붙여 둔다 — tests/test_js_drag.py 가 글자로 떼어 node 로 돌린다
function onCanvasMouseDown(e) {
  // 지금 이미지의 사진이 뜨기 전(받는 중·받지 못함)에는 받지 않는다 — 보이지 않는 이미지에 박스가 생겼다
  if (!S.cur || S.imgId !== S.cur.id) return;
  const [sx, sy] = mousePos(e);

  // 가운데 버튼은 모드와 무관하게 항상 화면 끌기
  if (e.button === 1) {
    drag = { mode: "pan", sx, sy, ox: S.view.ox, oy: S.view.oy, moved: 0 };
    renderMode();
    return;
  }
  if (e.button !== 0) return;

  if (effectiveMode() === "pan") {
    // 끌기 모드에서는 어디를 잡아도 화면이 움직인다.
    // 끌지 않고 클릭만 하면 박스 선택으로 쳐준다(보면서 고르기 위해).
    drag = { mode: "pan", sx, sy, ox: S.view.ox, oy: S.view.oy, moved: 0 };
    renderMode();
    return;
  }

  // SAM 모드에서는 모든 좌클릭이 프롬프트다. 기존 박스 위를 클릭했다고 선택·이동으로
  // 새면, 객체가 빽빽한 장면에서는 대부분의 클릭이 SAM 에 닿지 않는다.
  // 선택·이동이 필요하면 B(새 박스) 모드나 오른쪽 박스 목록을 쓴다.
  if (effectiveMode() === "sam") {
    selectBox(-1);
    const [ix, iy] = toImage(sx, sy);
    drag = { mode: "new", ix, iy, sam: true, id: S.cur.id };
    return;
  }

  // 가릴 영역 모드에서는 영역만 고르고 옮기고 새로 그린다 — 박스는 건드리지 않는다(박스는 B 모드로).
  // 영역 안에 서 있는 사람 박스를 고치다 영역이 딸려 오거나, 영역을 그리다 박스가 옮겨지지 않게.
  if (effectiveMode() === "mask") {
    // 다각형을 그리는 중이면 누르는 곳마다 꼭짓점이다 — 영역 위여도(놓을 때 찍는다, polyClick)
    if (S.poly) { drag = { mode: "poly", sx, sy, id: S.cur.id }; return; }
    const cur = S.msel >= 0 ? S.masks[S.msel] : null;
    if (cur && cur.pts) {             // 고른 다각형 — 꼭짓점을 끌면 옮기고, 변 가운데를 끌면 그 자리에 꼭짓점이 생긴다
      const vi = hitPoint(sx, sy, polyVertices(cur));
      if (vi >= 0) { drag = { mode: "vertex", vi, sx, sy, box: cur, mask: true }; return; }
      const ei = hitPoint(sx, sy, polyMidpoints(cur));
      if (ei >= 0) {
        if (cur.pts.length >= MASK_MAX_PTS) { toast(`다각형의 꼭짓점은 ${MASK_MAX_PTS}개까지입니다`, true); return; }
        drag = { mode: "vertex", vi: ei + 1, insert: true, sx, sy, box: cur, mask: true };
        return;
      }
    } else {
      const mh = hitHandle(sx, sy, cur);
      if (mh) {
        drag = { mode: "resize", handle: mh, start: boxRect(cur), sx, sy, box: cur, mask: true };
        return;
      }
    }
    const mi = hitMask(sx, sy);
    if (mi >= 0) {
      selectMask(mi);
      const m = S.masks[mi];
      const [ix, iy] = toImage(sx, sy);
      const [x, y] = boxRect(m);
      // 다각형은 처음 꼭짓점(p0)에서 옮긴 만큼으로 — 매번 지금 점에서 옮기면 끝자리 잡음이 쌓인다
      drag = { mode: "move", dx: ix - x, dy: iy - y, sx, sy, box: m, mask: true,
               p0: m.pts ? m.pts.map((p) => [p[0], p[1]]) : null, b0: [x, y] };
      return;
    }
    selectMask(-1);
    const [ix, iy] = toImage(sx, sy);
    drag = { mode: "new", ix, iy, sx, sy, id: S.cur.id, mask: true };      // 끌면 사각형, 누르기만 하면 다각형(mouseup)
    return;
  }

  // 이동·크기 조절은 끄는 박스(box)를 붙잡아 둔다. 되돌리기는 실제로 바꿀 때 쌓는다(editDragBox)
  const handle = hitHandle(sx, sy);
  if (handle) {
    drag = { mode: "resize", handle, start: boxRect(S.boxes[S.sel]), sx, sy, box: S.boxes[S.sel] };
    return;
  }

  const hit = hitBox(sx, sy);
  if (hit >= 0) {
    selectBox(hit);
    const [ix, iy] = toImage(sx, sy);
    const [x, y] = boxRect(S.boxes[hit]);
    drag = { mode: "move", dx: ix - x, dy: iy - y, sx, sy, box: S.boxes[hit] };
    return;
  }

  selectBox(-1);
  const [ix, iy] = toImage(sx, sy);
  drag = { mode: "new", ix, iy, id: S.cur.id };
}
canvas.addEventListener("mousedown", onCanvasMouseDown);

function onMouseMove(e) {
  // 다각형을 그리는 중이면 마지막 점에서 커서까지 점선이 따라온다. 커서의 화면 자리(sp)도 둔다 — W·A·S·D 로
  // 화면만 옮기면 커서 밑의 이미지 자리가 바뀌므로 panBy 가 cur 를 다시 센다
  if (S.poly && S.cur && S.poly.id === S.cur.id) {
    S.poly.sp = mousePos(e);
    S.poly.cur = clampImg(toImage(...S.poly.sp));
    if (!drag || drag.mode === "poly") draw();
  }
  if (!drag || !S.cur) return;
  // 버튼을 다 뗐는데 끌기가 남았다 — mouseup 을 받지 못했다(2026-12-03: 화면 글자가 캔버스까지 선택된 채 박스를 누르고 끌면
  // 브라우저가 그 선택을 끌어 옮기기 시작해 mouseup 이 오지 않았고, 놓은 뒤에도 박스가 커서를 따라다녔다). 놓은 것으로 끝낸다.
  // 이 움직임은 받지 않는다(놓은 뒤에 움직인 것이다). buttons 를 모르는 브라우저(undefined)는 전처럼
  if (e.buttons === 0) { onMouseUp(e); return; }
  if (dragLost()) { drag = null; renderMode(); draw(); return; }
  const [sx, sy] = mousePos(e);
  const [ix, iy] = toImage(sx, sy);

  if (drag.mode === "pan") {
    drag.moved = Math.max(drag.moved || 0, Math.abs(sx - drag.sx) + Math.abs(sy - drag.sy));
    S.view.ox = drag.ox + (sx - drag.sx);
    S.view.oy = drag.oy + (sy - drag.sy);
    draw();
    return;
  }

  if (drag.mode === "new") {
    // 그리는 중인 사각형 미리보기는 draw() 가 그린다(drawRectDraft). 커서의 화면 자리(sp)도 둔다 — 가릴 영역 사각형을 끄는
    // 동안 W·A·S·D 로 화면만 옮기면 커서 밑의 이미지 자리가 바뀌므로 panBy 가 cur 를 다시 센다
    drag.cur = [ix, iy];
    drag.sp = [sx, sy];
    draw();
    return;
  }

  // 박스를 고르려고 누른 손이 떨린 것은 이동·크기 조절로 치지 않는다(CLICK_SLOP — 2026-12-03 에 3px 가로+세로에서 올렸다)
  if ((drag.mode === "move" || drag.mode === "resize" || drag.mode === "vertex") && !drag.changed) {
    if (!pastClickSlop(drag, sx, sy)) return;
    drag.changed = true;
  }

  if (drag.mode === "move") {
    const [, , w, h] = boxRect(drag.box);
    if (drag.p0) {                    // 다각형 — 바깥 사각형이 이미지 안에 남게 옮긴다(rectToBoxInside 와 같은 규칙)
      const W = S.cur.width, H = S.cur.height;
      const tx = Math.max(0, Math.min(W - Math.min(w, W), ix - drag.dx));
      const ty = Math.max(0, Math.min(H - Math.min(h, H), iy - drag.dy));
      const dx = (tx - drag.b0[0]) / W, dy = (ty - drag.b0[1]) / H;
      editDragPoly(drag.p0.map(([x, y]) => [clamp01(x + dx), clamp01(y + dy)]));
      return;
    }
    // 이동은 크기를 지킨다. 잘라내면 이미지 밖으로 끌었을 때 박스가 쪼그라든다.
    editDragBox(rectToBoxInside(ix - drag.dx, iy - drag.dy, w, h));
    return;
  }

  if (drag.mode === "vertex") {       // 다각형의 꼭짓점 옮기기·변 가운데에서 꼭짓점 더하기 — 이미지 밖으로는 못 나간다
    const [cx, cy] = clampImg([ix, iy]);
    const p = [cx / S.cur.width, cy / S.cur.height];
    const pts = drag.box.pts.map((q) => [q[0], q[1]]);
    if (drag.insert && !drag.inserted) pts.splice(drag.vi, 0, p); else pts[drag.vi] = p;
    // 한 줄로 늘어서거나 1px 아래로 줄어드는 움직임은 받지 않는다(직전 모양으로 남는다 — 박스의 tooSmall 과 같은 뜻)
    if (pts.length > MASK_MAX_PTS || polyTooSmall(pts)) return;
    drag.inserted = true;
    editDragPoly(pts);
    return;
  }

  if (drag.mode === "resize") {
    let [x, y, w, h] = drag.start;
    let x2 = x + w, y2 = y + h;
    if (drag.handle.includes("n")) y = iy;
    if (drag.handle.includes("s")) y2 = iy;
    if (drag.handle.includes("w")) x = ix;
    if (drag.handle.includes("e")) x2 = ix;
    const nb = rectToBox(Math.min(x, x2), Math.min(y, y2), Math.abs(x2 - x), Math.abs(y2 - y));
    // 가장자리에 붙은 박스의 반대쪽 핸들을 이미지 밖까지 끌면 잘린 폭·높이가 0 이 된다 — 그 저장이 422 로 막혀
    // 수정 표시가 안 풀리고 넘기기도 막혔다. 그만큼 줄이는 움직임은 받지 않는다(직전 크기로 남는다).
    if (tooSmall(nb)) return;
    editDragBox(nb);
  }
}
window.addEventListener("mousemove", onMouseMove);

function onMouseUp(e) {
  if (!drag) return;
  if (dragLost()) { drag = null; renderMode(); draw(); return; }

  // 끌기 모드에서 거의 움직이지 않았으면 '클릭'으로 보고 박스를 선택한다. 놓은 자리도 누른 자리 가까이여야 한다 — mouseup 을 놓친
  // 끌기는 버튼을 뗀 채 다시 들어온 첫 움직임이 여기로 오는데(onMouseMove), 그 자리의 박스를 골랐다
  if (drag.mode === "pan") {
    const [sx, sy] = mousePos(e);
    if ((drag.moved || 0) < 4 && !pastClickSlop(drag, sx, sy)) selectBox(hitBox(sx, sy));
    drag = null;
    renderMode();
    draw();
    return;
  }

  // 다각형을 그리는 중의 누르기 — 늘 **누른 자리**에 꼭짓점을 찍는다(닫기 판정도 그 자리). 커서를 옮기며 누르면 놓은 자리가
  // 몇 px 벗어나는데, 전에는 가로+세로 4px 만 넘어도 알림 없이 버렸다(2026-12-07 사용자 보고). 다각형 중의 끌기에는 다른 뜻이
  // 없다 — 화면 이동은 Ctrl·가운데 버튼·W·A·S·D 다.
  if (drag.mode === "poly") {
    const d = drag;
    drag = null;
    polyClick(d.sx, d.sy);
    draw();
    return;
  }

  if (drag.mode === "new") {
    const W = S.cur.width, H = S.cur.height;
    const big = drag.cur
      && (Math.abs(drag.cur[0] - drag.ix) * S.view.scale > 4)
      && (Math.abs(drag.cur[1] - drag.iy) * S.view.scale > 4);

    if (drag.sam) {
      // SAM 모드: 끌었으면 그 범위를, 그냥 클릭했으면 그 점을 프롬프트로 보낸다.
      // 이미지 밖은 새 박스와 마찬가지로 받지 않는다 — 가장자리로 끌어다 붙이면
      // 사용자가 찍지도 않은 곳에 박스가 생긴다.
      const d = drag;
      drag = null;
      if (big) {
        const x1 = Math.min(d.ix, d.cur[0]), y1 = Math.min(d.iy, d.cur[1]);
        const [rx, ry, rw, rh] = clipRect(x1, y1,
          Math.abs(d.cur[0] - d.ix), Math.abs(d.cur[1] - d.iy));
        if (rw > 0 && rh > 0) {
          samBox({ box: [rx / W, ry / H, (rx + rw) / W, (ry + rh) / H] });
        } else {
          toast("이미지 바깥에는 박스를 만들 수 없습니다");
        }
      } else if (d.ix >= 0 && d.ix <= W && d.iy >= 0 && d.iy <= H) {
        samBox({ point: [d.ix / W, d.iy / H] });
      } else {
        toast("이미지 안을 클릭하세요");
      }
      draw();
      return;
    }

    // 클릭 실수로 점 크기 박스가 생기지 않도록 최소 크기를 둔다.
    if (big) {
      const [x1, y1] = [Math.min(drag.ix, drag.cur[0]), Math.min(drag.iy, drag.cur[1])];
      const [x2, y2] = [Math.max(drag.ix, drag.cur[0]), Math.max(drag.iy, drag.cur[1])];
      const nb = rectToBox(x1, y1, x2 - x1, y2 - y1);
      // 이미지 밖에서만 그렸으면 잘라낸 결과가 비어 있다. 그때는 만들지 않는다. 남은 것이 1px 도 안 되면(가장자리에
      // 걸친 것·크게 확대한 것) 서버가 저장할 때 조용히 버리므로 그것도 만들지 않는다 (tooSmall, 2026-11-05).
      if (tooSmall(nb)) {
        toast(nb.w > 0 && nb.h > 0 ? `${drag.mask ? "영역이" : "박스가"} 너무 작습니다 (이미지에서 1px 미만)`
          : `이미지 바깥에는 ${drag.mask ? "영역을" : "박스를"} 만들 수 없습니다`);
      } else if (drag.mask) {
        if (S.masks.length >= MASK_MAX) {
          toast(`가릴 영역은 한 장에 ${MASK_MAX}개까지입니다`, true);
        } else {
          pushUndo();
          S.masks.push(nb);
          S.masksTouched = true;
          selectMask(S.masks.length - 1);
          markDirty();
        }
      } else {
        pushUndo();
        S.boxes.push({ cls: S.curClass, ...nb, conf: null, origin: "human" });
        selectBox(S.boxes.length - 1);
        markDirty();
      }
    } else if (drag.mask) {
      // 가릴 영역 모드에서 끌지 않고 누르기만 했다 — 다각형의 첫 꼭짓점 (2026-11-19 사용자 결정: 끌면 사각형, 누르면 다각형)
      const [sx, sy] = mousePos(e);
      if (Math.abs(sx - drag.sx) + Math.abs(sy - drag.sy) < 4) polyStart(drag.ix, drag.iy);
    }
  }
  if (drag.mode === "move" || drag.mode === "resize" || drag.mode === "vertex") {
    if (drag.edited && !drag.mask) {
      // 사람이 손댄 박스는 더 이상 모델 예측이 아니다. 끄는 도중에 자동 저장이 한 번
      // 돌았을 수 있으므로 이 변경도 저장 대상으로 올린다.
      drag.box.origin = "human"; drag.box.conf = null;
      markDirty();
    }
    // 클릭해서 고르기만 했으면(또는 받지 않은 움직임뿐이면) 아무것도 바꾸지 않는다 — 되돌리기도 쌓지 않았다.
    // 예전에는 고르기만 해도 자동 라벨이 '수동' 으로 바뀌고 신뢰도가 지워져, 다음 저장 때 그대로 DB 로 갔다.
    renderBoxList();      // 옮긴 박스로 예측 비교도 다시 맞춘다
  }
  drag = null;
  draw();
}
window.addEventListener("mouseup", onMouseUp);

/** 캔버스를 누르고 끄는 동안 브라우저가 시작하려는 끌어 옮기기(드래그 앤 드롭)를 막는다 — 화면 글자가 캔버스까지 선택된 채
 *  (Ctrl+A, 바깥에서 캔버스 위로 글자를 끌어 고름) 박스를 누르고 끌면 브라우저가 그 선택을 옮기기 시작해 mousemove·mouseup 이
 *  끊기고, 놓은 뒤에도 박스가 커서를 따라다녔다(놓친 mouseup 은 onMouseMove 의 buttons 확인이 한 번 더 받는다). */
function stopNativeDrag(e) {
  if (drag) e.preventDefault();
}
document.addEventListener("dragstart", stopNativeDrag, true);

/** 라벨링을 떠날 때(setView) 끌던 것을 놓는다 (2026-12-09, Gemini 리뷰 묶음 15). 남겨 두면 숨은 캔버스 위의 mousemove·mouseup 이
 *  옮기던 박스를 계속 옮기거나, 크기가 0 인 캔버스로 잰 자리에 새 박스·영역을 만들어 보지 않는 사이 자동 저장했다.
 *  - 옮기기·크기 조절·꼭짓점 끌기는 **onMouseUp 으로 끝낸다** — 그 분기는 놓은 자리를 보지 않고, 손댄 박스를 사람이 고친 것
 *    (origin human)으로 두는 일이 거기 있다(web/CLAUDE.md '끌기를 끝내는 새 길도 onMouseUp').
 *  - 새 박스·가릴 영역·SAM 범위·다각형 점·화면 끌기는 놓은 자리가 있어야 뜻이 있으니 아무것도 만들지 않고 버린다(Esc 와 같다). */
function dropDrag() {
  if (!drag) return;
  if (drag.mode === "move" || drag.mode === "resize" || drag.mode === "vertex") { onMouseUp({}); return; }
  drag = null;
  renderMode();
  draw();
}

canvas.addEventListener("wheel", (e) => {
  if (!S.cur) return;
  e.preventDefault();
  // 가로 스크롤(틸트 휠·트랙패드 좌우)은 무시한다. deltaY 가 0 이라 아래 삼항식이
  // '축소' 쪽으로 떨어져서, 옆으로 굴릴 때마다 이미지가 작아졌다.
  // preventDefault 는 이미 했으므로 브라우저의 좌우 스크롤·뒤로가기 제스처도 안 먹는다.
  if (!e.deltaY) return;
  const [sx, sy] = mousePos(e);
  const [ix, iy] = toImage(sx, sy);
  const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  S.view.scale = Math.min(40, Math.max(0.05, S.view.scale * factor));
  // 커서 아래 지점이 그대로 있도록 오프셋 보정
  S.view.ox = sx - ix * S.view.scale;
  S.view.oy = sy - iy * S.view.scale;
  draw();
}, { passive: false });

canvas.addEventListener("contextmenu", (e) => {
  // 우클릭으로 박스 삭제
  e.preventDefault();
  if (!S.cur || S.imgId !== S.cur.id) return;     // 사진이 뜨기 전에는 보이지 않는 박스를 지우지 않게 (mousedown 과 같다)
  const [sx, sy] = mousePos(e);
  if (effectiveMode() === "mask") {               // 가릴 영역 모드에서는 영역만 지운다 (박스는 B 모드로)
    if (S.poly) { polyBackspace(); return; }      // 다각형을 그리는 중이면 마지막 점을 지운다
    const cur = S.msel >= 0 ? S.masks[S.msel] : null;
    if (cur && cur.pts) {                         // 고른 다각형의 꼭짓점 위면 그 꼭짓점만
      const vi = hitPoint(sx, sy, polyVertices(cur));
      if (vi >= 0) { deleteVertex(S.msel, vi); return; }
    }
    const mi = hitMask(sx, sy);
    if (mi >= 0) deleteMask(mi);
    return;
  }
  const hit = hitBox(sx, sy);
  if (hit >= 0) { pushUndo(); S.boxes.splice(hit, 1); selectBox(-1); markDirty(); refresh(); }
});

/* ───────────────────────── 편집 상태 ───────────────────────── */

/** 되돌리기 한 칸 = 박스와 가릴 영역을 함께 (영역도 Ctrl+Z 로 되돌린다). */
/** S.undoN 은 되돌리기 칸이 바뀔 때마다(쌓기·되돌리기) 하나씩 는다 — 알림의 '되돌리기'(setClass)가 그 뒤에 아무 일도 없었는지
 *  본다(칸의 길이·맨 위 글은 60장 한도나 같은 상태를 다시 쌓은 것과 가를 수 없다). */
function pushUndo() {
  S.undo.push(JSON.stringify({ b: S.boxes, m: S.masks }));
  if (S.undo.length > 60) S.undo.shift();
  S.undoN = (S.undoN || 0) + 1;
}

function undo() {
  const prev = S.undo.pop();
  if (!prev) return;
  S.undoN = (S.undoN || 0) + 1;
  const st = JSON.parse(prev);
  if (JSON.stringify(st.m) !== JSON.stringify(S.masks)) S.masksTouched = true;
  S.boxes = st.b;
  S.masks = st.m;
  S.sel = -1;
  S.msel = -1;
  markDirty();
  refresh();
}

function selectBox(i) {
  S.sel = i;
  S.msel = -1;
  // 고른 박스의 클래스를 새 박스가 받는다 — 목록 밖 번호(그새 지운 클래스·도구가 쓴 손상된 번호)면 고른 클래스를 그대로 둔다.
  // 따라가면 다음에 그린 박스가 그 번호로 저장에서 400 이었다
  if (i >= 0 && S.boxes[i].cls >= 0 && S.boxes[i].cls < S.classes.length) S.curClass = S.boxes[i].cls;
  renderBoxList();
  renderClassList();
  draw();
}

/** 가릴 영역을 고른다 (-1 = 놓기). 박스 선택은 푼다 — 한 번에 하나만 고른다. */
function selectMask(i) {
  S.msel = i;
  if (i >= 0) S.sel = -1;
  renderBoxList();
  draw();
}

function deleteMask(i) {
  if (i < 0 || i >= S.masks.length) return;
  pushUndo();
  S.masks.splice(i, 1);
  S.masksTouched = true;
  S.msel = -1;
  markDirty();
  refresh();
}

/* ───────────────────── 가릴 영역 — 다각형 (사용자 요청) ─────────────────────
 * 대각선 모양을 덮으려면 작은 사각형을 여러 개 그려야 했다. M 모드에서 끌면 사각형(그대로), 누르기만 하면 다각형의 첫
 * 꼭짓점이다(사용자 결정). 이어서 누르는 곳마다 꼭짓점 — 첫 점을 누르거나, 마지막 점을 한 번 더 누르거나(더블클릭), Enter 로
 * 닫는다. Esc 는 버리기, Backspace·Del·Ctrl+Z·우클릭은 마지막 점 지우기. 그리는 동안 Space·Enter 는 승인하지 않는다(덮으려던
 * 자리 없이 승인되지 않게). 다른 이미지·다른 모드로 가면 그리던 것은 버린다. 그리는 중인 것은 S.poly 에만 있고(이미지 픽셀
 * 꼭짓점) 닫을 때 S.masks 에 정규화 꼭짓점으로 들어간다 — 그때 되돌리기 한 칸이 쌓이고 저장된다. 서버가 다각형을 안다고
 * 할 때만(S.maskPoly ← /api/images 의 mask_poly) 시작한다 — 페이지만 새로 고친 옛 서버는 다각형을 바깥 사각형으로 바꾼다. */

const clamp01 = (v) => Math.min(1, Math.max(0, v));

/** 이미지 픽셀 점을 이미지 안으로. */
function clampImg([x, y]) {
  return [Math.max(0, Math.min(S.cur.width, x)), Math.max(0, Math.min(S.cur.height, y))];
}

/** 서버가 받지 않을 다각형인가 — 바깥 사각형이 1px·2e-4 보다 좁거나, 넓이가 1px² 아래(한 줄로 늘어섬). 서버 masks.clean 은
 *  MIN_SIDE(1e-4)·그 제곱으로 버린다 — 여기서 더 넉넉히 막아 화면에 남은 다각형이 저장에서 조용히 빠지지 않게 한다. */
function polyTooSmall(pts) {
  const [x1, y1, x2, y2] = ptsBox(pts);
  const W = S.cur.width, H = S.cur.height, a = polyAreaPx(pts);
  return Math.min((x2 - x1) * W, (y2 - y1) * H) < 1 || Math.min(x2 - x1, y2 - y1) <= 2e-4
    || a < 1 || a / (W * H) <= 2e-8;
}

/** 다각형의 첫 꼭짓점 (이미지 픽셀). 첫 점은 이미지 안이어야 한다(바깥 여백을 누른 것은 시작하지 않는다 — 다음 점부터는
 *  밖을 눌러도 가장자리에 붙는다: 가장자리에 닿는 자리를 덮기 쉽게). */
function polyStart(ix, iy) {
  if (!S.cur || S.imgId !== S.cur.id) return;
  if (ix < 0 || iy < 0 || ix > S.cur.width || iy > S.cur.height) { toast("이미지 안을 누르세요"); return; }
  if (!S.maskPoly) {
    toast("이 검수 서버는 다각형을 모릅니다 — 서버를 다시 켜면 다각형을 그릴 수 있습니다 (사각형은 끌어서)", true);
    return;
  }
  if (S.masks.length >= MASK_MAX) { toast(`가릴 영역은 한 장에 ${MASK_MAX}개까지입니다`, true); return; }
  S.poly = { id: S.cur.id, pts: [clampImg([ix, iy])], cur: null };
  selectMask(-1);
  renderMode();
  toast("다각형 — 누르는 곳마다 꼭짓점 · 첫 점·Enter 로 닫기 · Esc 버리기 · Backspace 한 점 지우기 · W·A·S·D 화면 이동");
}

/** 그리는 중의 누르기 (화면 좌표) — 첫 점이면 닫고, 마지막 점을 한 번 더 누르면 닫고, 아니면 꼭짓점을 더한다. */
function polyClick(sx, sy) {
  const P = S.poly;
  if (!P || !S.cur || P.id !== S.cur.id) { polyCancel(); return; }
  const [fx, fy] = toScreen(...P.pts[0]);
  const [lx, ly] = toScreen(...P.pts[P.pts.length - 1]);
  if (P.pts.length >= 3 && Math.abs(sx - fx) <= HANDLE && Math.abs(sy - fy) <= HANDLE) { polyClose(); return; }
  if (Math.abs(sx - lx) <= 4 && Math.abs(sy - ly) <= 4) {      // 같은 자리를 한 번 더 — 더블클릭이면 닫는다
    if (P.pts.length >= 3) polyClose();
    return;
  }
  if (P.pts.length >= MASK_MAX_PTS) {
    toast(`다각형의 꼭짓점은 ${MASK_MAX_PTS}개까지입니다 — Enter 로 닫으세요`, true);
    return;
  }
  P.pts.push(clampImg(toImage(sx, sy)));
  renderMode();
}

/** 그리던 다각형을 닫아 가릴 영역으로 넣는다 (되돌리기 한 칸, 자동 저장). */
function polyClose() {
  const P = S.poly;
  if (!P || !S.cur || P.id !== S.cur.id) { polyCancel(); return; }
  if (P.pts.length < 3) { toast("꼭짓점이 3개 넘어야 닫힙니다 (Esc 로 버리기)"); return; }
  const W = S.cur.width, H = S.cur.height;
  const pts = P.pts.map(([x, y]) => [x / W, y / H]);
  if (polyTooSmall(pts)) {
    toast("다각형이 너무 작거나 한 줄로 늘어섰습니다 (이미지에서 1px 미만) — 점을 더 찍거나 Esc 로 버리세요", true);
    return;
  }
  if (S.masks.length >= MASK_MAX) { toast(`가릴 영역은 한 장에 ${MASK_MAX}개까지입니다`, true); return; }
  S.poly = null;
  pushUndo();
  S.masks.push(polyMask(pts));
  S.masksTouched = true;
  selectMask(S.masks.length - 1);
  markDirty();
  renderMode();
}

/** 그리던 다각형을 버린다. msg 를 주면 점을 둘 넘게 찍었을 때만 알린다(누르기 한 번은 실수로 친다). */
function polyCancel(msg) {
  if (!S.poly) return;
  const n = S.poly.pts.length;
  S.poly = null;
  if (msg && n >= 2) toast(msg);
  renderMode();
  if (S.cur && S.imgId === S.cur.id) draw();
}

/** 그리던 다각형의 마지막 점을 지운다 — 남는 점이 없으면 버린다. */
function polyBackspace() {
  if (!S.poly) return;
  S.poly.pts.pop();
  if (!S.poly.pts.length) { polyCancel(); return; }
  renderMode();
  draw();
}

/** 그리는 중의 키 — 받았으면 true (keydown 이 더 보지 않는다). */
function polyKey(e) {
  const k = e.key;
  if ((e.ctrlKey || e.metaKey) && (k.toLowerCase() === "z" || k === "ㅋ" || e.code === "KeyZ")) { polyBackspace(); return true; }
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  if (k === "Enter") { if (!e.repeat) polyClose(); return true; }
  if (k === "Escape") { polyCancel(); return true; }
  if (k === "Backspace" || k === "Delete") { polyBackspace(); return true; }
  if (k === " ") { toast("그리던 다각형이 있습니다 — Enter 로 닫거나 Esc 로 버린 뒤 승인하세요"); return true; }
  return drawKeyBlocked(e, "그리던 다각형이 있습니다 — Enter 로 닫거나 Esc 로 버린 뒤");
}

/** 가릴 영역 사각형을 끄는 중의 키 — 받았으면 true. 다각형(polyKey)과 같게 `Space`·`Enter` 는
 *  승인하지 않고 `↑`·`↓` 는 넘기지 않는다 — 전에는 W·A·S·D 로 화면을 옮기며 끄다가 Space 를 스치면 끄던 영역이 빠진 채 승인되고
 *  다음 장으로 갔다. `Esc` 는 끄던 사각형을 버린다(전에는 고른 박스만 놓고 끌기는 그대로였다). Q·E·T 는 drawKeyBlocked. Ctrl·Alt·
 *  Cmd 와 함께면 받지 않는다(Ctrl 은 누른 동안 화면 끌기). 반복 입력은 알림 없이 받아 버린다. */
function rectKey(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  const k = e.key;
  if (k === "Escape") { drag = null; renderMode(); draw(); return true; }
  if (k === " " || k === "Enter") {
    if (!e.repeat) toast("사각형을 끄는 중입니다 — 마우스를 놓은 뒤 승인하세요 (Esc 버리기)");
    return true;
  }
  if (k === "ArrowUp" || k === "ArrowDown") {
    if (!e.repeat) toast("사각형을 끄는 중입니다 — 마우스를 놓은 뒤 넘기세요 (Esc 버리기)");
    return true;
  }
  return drawKeyBlocked(e, "사각형을 그리는 중입니다 — 마우스를 놓은 뒤");
}

/** 그리는 동안(다각형·가릴 영역 사각형) 막는 Q·E·T — 받았으면 true. lead 는 알림의 앞머리.
 *  Q·E(도메인)·T(태그)는 정하고 다음 장으로 넘어가 그리던 것을 버린다 — W·A·S·D 로 화면을 옮기는 손 바로 옆이라 잘못 누르기
 *  쉬워 그리는 동안은 막는다 (2026-11-20 사용자 결정, 키만 — 버튼은 그대로. 사각형은 11-29 에 W·A·S·D 와 함께). 글자는
 *  keydown 의 switch 와 같다(자모·Shift 쌍자음). Ctrl·Alt·Cmd 와 함께면 받지 않는다. */
function drawKeyBlocked(e, lead) {
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  const DOMAIN = "도메인을 정하세요", TAG = "태그를 붙이세요";
  const after = { q: DOMAIN, "ㅂ": DOMAIN, "ㅃ": DOMAIN, e: DOMAIN, "ㄷ": DOMAIN, "ㄸ": DOMAIN, t: TAG, "ㅅ": TAG, "ㅆ": TAG };
  const low = String(e.key || "").toLowerCase();
  if (Object.hasOwn(after, low)) {
    if (!e.repeat) toast(`${lead} ${after[low]}`);
    return true;
  }
  return false;
}

/** 끄는 다각형(drag.box)의 꼭짓점을 pts 로 — 되돌리기는 처음 바꿀 때 한 번 쌓는다(editDragBox 와 같다). */
function editDragPoly(pts) {
  if (!drag.edited) { pushUndo(); drag.edited = true; }
  Object.assign(drag.box, polyMask(pts));
  S.masksTouched = true;
  markDirty();
  draw();
}

/** 다각형 영역 mi 의 꼭짓점 vi 를 지운다 — 3개는 남긴다. */
function deleteVertex(mi, vi) {
  const m = S.masks[mi];
  if (!m || !m.pts) return;
  if (m.pts.length <= 3) { toast("꼭짓점이 3개뿐이라 지울 수 없습니다 — 영역째 지우려면 Del"); return; }
  const pts = m.pts.filter((_, i) => i !== vi);
  if (polyTooSmall(pts)) { toast("그 꼭짓점을 지우면 다각형이 한 줄로 늘어섭니다", true); return; }
  pushUndo();
  Object.assign(m, polyMask(pts));
  S.masksTouched = true;
  markDirty();
  refresh();
}

/* ───────────── 가릴 영역을 그리는 중의 화면 이동 — W·A·S·D (사용자 요청) ─────────────
 * 크게 확대해 넓은 자리를 다각형으로 덮을 때, 꼭짓점을 찍는 마우스는 그대로 두고 화면만 옮기려고. 누르고 있는 동안 그쪽을
 * 보러 간다(W 위·A 왼쪽·S 아래·D 오른쪽 — 이미지는 반대로 움직인다). Shift 를 함께 누르면 PAN_FAST 배. 그리던 다각형·확대는
 * 그대로이고, 마지막 점에서 커서까지의 점선도 커서를 따라온다(S.poly.sp — 커서의 화면 자리).
 * - **가릴 영역 사각형을 끄는 동안도 같다 (2026-11-29 사용자 요청 '사각형 모드에서도')** — M 모드에서 마우스를 누른 채 끄는
 *   동안(drag.mode "new" + drag.mask) 화면을 옮기면 끄는 모서리(drag.cur)가 커서 밑의 이미지 자리를 따라가, 화면보다 큰
 *   사각형을 한 번에 그릴 수 있다. 새 박스(B)·SAM 범위(C)를 끄는 동안은 그대로 원래 뜻이다(요청 밖 — panDrawing).
 * - 그리는 중이 아니면 W·A·S·D 는 원래 뜻 그대로다(W 비CCTV·A 예측 받기·S 건너뛰기·D 화면 끌기 모드). 그리는 동안에는 그 뜻으로
 *   새지 않는다 — 전에는 W 가 도메인을 바꾸고, S 가 건너뛰기를 묻거나 다음 장으로 넘어가고, D 가 모드를 바꿔 그리던 다각형을 버렸다.
 * - 그리는 동안 누르기 시작한 키는 **뗄 때까지** 여기서 받는다 — 누른 채 다각형을 닫아도 그 뒤의 반복 입력이 도메인·모드를 바꾸지
 *   않게(닫은 뒤에는 움직이지 않고 받아 버리기만 한다). 창이 포커스를 잃으면(blur) 다 놓는다 — 뗀 것을 받지 못하니까.
 * - 키는 자리(e.code)로 본다 — 한글 입력 상태여도 같다. Ctrl·Alt·Cmd 와 함께면 받지 않는다(Ctrl 은 누르는 동안 화면 끌기).
 * - 이미지 가장자리가 화면 가운데를 넘어가게는 옮기지 않는다(오래 눌러 이미지를 잃지 않게 — 이미 넘어가 있으면 더 멀어지지만
 *   않는다). 끄는 화면 끌기(가운데 버튼·Ctrl)와 겹치면 끌기의 출발점도 같이 옮겨 둘이 다투지 않는다. */
const PAN_DIR = { KeyW: [0, 1], KeyA: [1, 0], KeyS: [0, -1], KeyD: [-1, 0] };   // 키 자리 → 이미지가 움직이는 쪽(화면 x, y)
// e.code 가 비었을 때(가상 키보드 등) 글자로 — 한글 입력 상태의 자모까지 (keydown 의 switch 와 같다)
const PAN_KEY = { w: "KeyW", "ㅈ": "KeyW", "ㅉ": "KeyW", a: "KeyA", "ㅁ": "KeyA", s: "KeyS", "ㄴ": "KeyS", d: "KeyD", "ㅇ": "KeyD" };
const PAN_SPEED = 1.0;      // 1초에 화면(캔버스) 짧은 변의 몇 배만큼 옮기나
const PAN_FAST = 2.5;       // Shift 를 함께 누르면 이만큼 빠르게
const PAN = { keys: new Set(), fast: false, t: 0, raf: 0 };     // 누르고 있는 키 자리·Shift·지난 프레임 시각·requestAnimationFrame 번호

/** W·A·S·D 의 자리(KeyW …), 아니면 null. */
function panCode(e) {
  if (e.code) return PAN_DIR[e.code] ? e.code : null;
  return PAN_KEY[String(e.key || "").toLowerCase()] || null;
}

/** 지금 이미지에 가릴 영역 사각형을 끄는 중인가 (M 모드에서 누른 채 끌기 — 놓으면 사각형, 2026-11-29). */
function rectDrawing() {
  return !!(drag && drag.mode === "new" && drag.mask && S.cur && drag.id === S.cur.id);
}

/** W·A·S·D 가 화면을 옮기는 때 — 지금 이미지에 다각형을 그리는 중이거나 가릴 영역 사각형을 끄는 중. */
function panDrawing() {
  return !!(S.cur && S.poly && S.poly.id === S.cur.id) || rectDrawing();
}

/** 지금 그리는 것 — "poly"(다각형) · "rect"(가릴 영역 사각형을 끄는 중) · ""(아님). panDrawing 과 같은 때다(테스트가 견준다).
 *  아래 단축키 줄·승인 단추·Q/W/E·T 표시가 이것을 따른다(renderDrawState, 2026-11-29). */
function drawingKind() {
  if (S.cur && S.poly && S.poly.id === S.cur.id) return "poly";
  return rectDrawing() ? "rect" : "";
}

/** 그리는 동안 화면이 '지금 누르면 무슨 일이 생기는지' 를 보이게 body 에 이름을 단다 (GPT-6.2 Astra 제안 — 사용자
 *  '3·4번부터'). drawing = 가릴 영역을 그리는 중(다각형·사각형), drawing-poly = 그중 다각형. style.css 가 아래 단축키 줄을 그리는
 *  중의 것(index.html 의 hints-poly·hints-rect)으로 바꾸고, 다른 일을 하는 Q·W·E·T 표시와(다각형이면) 승인 단추를 흐리게 한다 —
 *  막는 것은 그대로 polyKey·drawKeyBlocked·setStatus 다(여기는 보이기만). renderMode 와 draw 가 부른다: 다각형은 시작·점·닫기·
 *  버리기마다 renderMode 를 부르고, 사각형은 끄는 동안 draw 가 돌며 놓거나 잃으면(dragLost·다른 이미지) 다시 그린다. 이름이
 *  그대로면 classList 는 DOM 을 건드리지 않는다(그리기마다 불러도 된다). */
function renderDrawState() {
  const kind = drawingKind();
  document.body.classList.toggle("drawing", !!kind);
  document.body.classList.toggle("drawing-poly", kind === "poly");
}

/** keydown — 받았으면 true(keydown 이 더 보지 않는다). 그리는 중에 누른 W·A·S·D 는 화면 이동을 시작하고, 누르고 있는 키의
 *  반복 입력은 그리기가 끝났어도 뗄 때까지 받는다. */
function panKeyDown(e) {
  PAN.fast = !!e.shiftKey;
  const code = panCode(e);
  if (!code) return false;
  if (!PAN.keys.has(code)) {
    if (!panDrawing() || e.ctrlKey || e.metaKey || e.altKey) return false;
    PAN.keys.add(code);
  }
  if (!PAN.raf) { PAN.t = performance.now(); PAN.raf = requestAnimationFrame(panFrame); }
  return true;
}

/** keyup — 뗀 키를 놓는다. 다 떼면 선다. */
function panKeyUp(e) {
  PAN.fast = !!e.shiftKey;
  const code = panCode(e);
  if (code) PAN.keys.delete(code);
  if (!PAN.keys.size) panStop();
}

/** 다 놓고 선다 — 다 뗐거나 창이 포커스를 잃었다. */
function panStop() {
  PAN.keys.clear();
  if (PAN.raf) cancelAnimationFrame(PAN.raf);
  PAN.raf = 0;
}

/** 한 프레임 — 누르고 있는 키 쪽으로, 지난 프레임 뒤로 흐른 시간만큼 옮긴다. 다 그렸으면(다각형 닫음·버림·다른 이미지,
 *  사각형은 마우스를 놓음) 움직이지 않고 키를 뗄 때까지 기다린다. 맞은편 두 키(A+D)는 서로 지운다. 대각선도 빠르기는 같다. */
function panFrame(now) {
  // 한 프레임에 0.1초까지만 — 화면이 잠깐 멈췄다 돌아와도 한 번에 크게 뛰지 않게(그리기가 느려 초당 10장 아래로 떨어지면 그만큼 느려진다)
  const dt = Math.min(0.1, Math.max(0, (now - PAN.t) / 1000));
  PAN.t = now;
  PAN.raf = PAN.keys.size ? requestAnimationFrame(panFrame) : 0;
  if (!PAN.raf || !panDrawing()) return;
  let dx = 0, dy = 0;
  for (const k of PAN.keys) { dx += PAN_DIR[k][0]; dy += PAN_DIR[k][1]; }
  const len = Math.hypot(dx, dy);
  if (!len) return;
  const v = PAN_SPEED * Math.min(canvas.clientWidth, canvas.clientHeight) * (PAN.fast ? PAN_FAST : 1) * dt / len;
  panBy(dx * v, dy * v);
}

/** 화면을 (dx, dy) 화면 px 만큼 옮긴다 — 이미지 가장자리가 화면 가운데를 넘어가게는 옮기지 않는다(이미 넘어가 있으면 더
 *  멀어지지만 않게). 끄는 화면 끌기가 있으면 그 출발점도, 커서까지의 점선도, 끄는 사각형의 모서리도 함께 옮긴다. */
function panBy(dx, dy) {
  const v = S.view, cw = canvas.clientWidth, ch = canvas.clientHeight;
  const mx = panClamp(v.ox, dx, cw / 2 - S.cur.width * v.scale, cw / 2) - v.ox;
  const my = panClamp(v.oy, dy, ch / 2 - S.cur.height * v.scale, ch / 2) - v.oy;
  if (!mx && !my) return;
  v.ox += mx;
  v.oy += my;
  if (drag && drag.mode === "pan") { drag.ox += mx; drag.oy += my; }
  if (S.poly && S.poly.sp) S.poly.cur = clampImg(toImage(...S.poly.sp));
  // 끄는 가릴 영역 사각형 — 마우스가 그대로여도 커서 밑의 이미지 자리가 바뀌었다(mousemove 처럼 자르지 않는다 — 놓을 때 자른다)
  if (rectDrawing()) drag.cur = toImage(...(drag.sp || [drag.sx, drag.sy]));
  draw();
}

/** 한 축의 오프셋 o 를 d 만큼 — [lo, hi] 밖으로는 나가지 않고, 이미 밖이면 더 멀어지지만 않는다. */
function panClamp(o, d, lo, hi) {
  if (d > 0) return o >= hi ? o : Math.min(o + d, hi);
  if (d < 0) return o <= lo ? o : Math.max(o + d, lo);
  return o;
}

function markDirty() {
  S.dirty = true;
  S.rev += 1;
  // 충돌한 채 또 고치면 '충돌' 표시를 그대로 두고 저절로 보내지 않는다 — 전에는 '수정됨' 이 덮어써 충돌 표시가 사라진 채 저장도
  // 안 되고 넘어가지도 못했다. 풀기는 그 표시를 눌러서(resolveConflict)
  if (S.conflict && S.cur && S.conflict.id === S.cur.id) {
    clearTimeout(S._saveTimer);
    showConflictLabel();
    return;
  }
  const el = $("#save-state");
  el.textContent = "수정됨";
  el.className = "save-state dirty";
  clearTimeout(S._saveTimer);
  S._saveTimer = setTimeout(saveBoxes, 600);
}

/**
 * 지금 박스를 저장한다. **저장은 한 번에 하나만 돌고**, 도는 동안 생긴 수정은 그 저장이
 * 끝난 뒤 이어서 저장한다.
 *
 * 예전에는 저장 중에 들어온 요청을 그냥 버리고(`if (S.saving) return`), 저장이 끝나면
 * 수정 표시를 무조건 내렸다. 그래서 저장이 도는 동안 한 수정(되돌리기 포함)은 '저장됨'
 * 이 뜬 채로 사라졌고, 그 틈에 다음 이미지로 넘어가면 flushSave 도 그냥 지나쳤다.
 * 저장을 늦춘 서버로 재현했다 — 클래스를 두 번 바꾸고 바로 넘기면 첫 값만 DB 에 남았다
 *. 09-21 에 박스 2개가 경고 없이 사라진 것도 이 경로였을 수 있다
 * (실수로 지우고 곧바로 Ctrl+Z 를 누르면 되돌리기만 사라진다).
 */
async function saveBoxes() {
  while (S.saving) await S.saving.catch(() => {});
  if (!S.cur || !S.dirty) return;
  // 다른 탭과 충돌한 채면 저절로 보내지 않는다 — 사람이 고를 때까지 그린 것은 화면에만(resolveConflict, 2026-11-29)
  if (S.conflict && S.conflict.id === S.cur.id) return;
  const id = S.cur.id, rev = S.rev;
  const payload = S.boxes.map((b) => ({
    cls: b.cls, cx: b.cx, cy: b.cy, w: b.w, h: b.h,
    conf: b.conf, origin: b.origin || "human",
  }));
  const body = { boxes: payload, class_names: usedClassNames(payload) };
  // 가릴 영역은 이 이미지에서 손댄 뒤로만 싣는다 — 안 실으면 서버가 그대로 둔다(masks.py). 다각형은 {pts}
  if (S.masksTouched) body.masks = S.masks.map(maskToBody);
  // 이 화면이 마지막으로 본 편집 버전 — 그 사이 다른 탭·작업이 이 이미지를 바꿨으면 서버가 409 로 막는다(GPT-6.2 Astra 리뷰: 전에는 두 탭이 서로 다른 박스를 더하면 둘 다 저장되고 나중 탭의 박스만 남았다)
  const seen = curRev();
  if (seen !== undefined) body.rev = seen;
  // 이 화면이 연 그림의 DB 원시 크기 — 그새 그림을 잘라 냈으면(tools/crop_images) 서버가 409 file_changed 로 막는다. 화면의 좌표는 옛
  // 그림 기준이라, 전에는 Ctrl+Z·충돌의 '덮어쓰기' 가 자르기 전 좌표를 새 버전으로 저장했다(2026-12-20 4차 전체 리뷰 P1-03)
  if (Array.isArray(S.cur.rawSize)) body.size = S.cur.rawSize;
  S.saving = api(`/api/images/${id}/boxes`, { method: "PUT", body });
  try {
    const res = await S.saving;
    // 이 저장이 만든 버전이 다음 저장의 기준이다 — 저장하는 사이 또 고친 것도 이 위에 얹힌 것이다
    if (S.cur && S.cur.id === id && Number.isInteger(res.rev)) S.cur.rev = res.rev;
    // 저장하는 사이에 또 고쳤으면 수정 표시를 그대로 둔다 — 걸어 둔 타이머나 flushSave 가
    // 다시 저장한다. 이미지가 바뀐 뒤라면 그 화면의 표시를 건드리지 않는다.
    if (S.rev === rev && S.cur && S.cur.id === id) {
      S.dirty = false;
      S.dirtyClasses = null;      // 남은 수정이 없다 — 다음 수정은 그때의 목록으로 견준다
      showSaved(res.n_boxes);
    }
    if (S.cur && S.cur.id === id) {
      setHistCount(res.n_history);
      if (S.histOpen) loadHistory();
    }
    // 왼쪽 줄의 박스 수와 우선순위 색도 서버가 매긴 값으로 — 가릴 영역만 바꾼 저장도 우선순위가 바뀐다(store.scored_boxes)
    setRowBoxes(id, res.n_boxes, res.uncertainty);
    // 박스를 고쳤으면 클래스별 집계도 달라진다. 필터 칸의 장수(카메라·도메인·분할·태그·작업 배치)는 박스 저장으로
    // 바뀌지 않으니 다시 받지 않는다 — 전에는 0.6초 자동 저장마다 요청 여섯 개가 나갔다
    loadState({ lists: false }).catch(() => {});
  } catch (err) {
    if (err.status === 404 && S.cur && S.cur.id === id) {
      // 그새 다른 곳(다른 창의 휴지통 비우기·정리 등)에서 DB 에서 지워졌다 — 저장할 곳이 없으니 수정 표시를 내려
      // 넘기기를 막지 않는다. 예전에는 S.dirty 가 남아 새로 고칠 때까지 아무 데도 못 갔다
      S.dirty = false;
      S.dirtyClasses = null;
      toast("이 이미지는 DB 에서 지워져 수정을 저장하지 못했습니다 — 다른 이미지로 넘어가세요", true);
    } else if (isClassChange(err) && S.cur && S.cur.id === id) {
      // 다른 탭이 맨 끝 클래스를 지우고 같은 번호로 새 클래스를 더했다 — 서버는 아무것도 쓰지 않았다. 그린 것은 그대로 두고 저절로
      // 보내지 않는다. 클래스 목록을 다시 받아 그 번호가 이제 무엇으로 보이는지 그린 뒤 사람이 고른다(resolveConflict)
      S.conflict = { id, classes: err.data.classes_changed };
      showConflict();
      loadState({ lists: false })
        .then(() => { if (S.cur && S.cur.id === id) { draw(); renderBoxList(); } })
        .catch(() => {});
    } else if (isFileChange(err) && S.cur && S.cur.id === id) {
      // 그새 그림 파일이 바뀌었다(잘라 냄) — 서버는 아무것도 쓰지 않았다. 그린 것은 화면에 두되 덮기는 없다(resolveConflict 가 다시
      // 읽기만 묻는다)
      S.conflict = { id, file: true, rev: err.data.rev };
      showConflict();
    } else if (isConflict(err) && S.cur && S.cur.id === id) {
      // 다른 탭·작업이 먼저 바꿨다 — 서버는 아무것도 쓰지 않았다. 그린 것(S.boxes·S.masks)과 수정 표시는 그대로 두고 묻는다
      S.conflict = { id, rev: err.data.rev };
      showConflict();
    } else {
      toast(`저장 실패: ${err.message}`, true);
    }
  } finally {
    S.saving = null;
  }
}

/**
 * '저장됨' 표시. 이 이미지를 연 뒤로 박스가 줄었으면 주황으로 '박스 5→4' 를 붙인다.
 * 지우려고 지운 것이면 그냥 넘어가면 되고, 아니면 '변경 내역' 에서 되돌린다 —
 * 09-21 에 박스가 경고 없이 사라진 뒤 넣었다.
 */
function showSaved(n) {
  const el = $("#save-state");
  const shrunk = n < S.loadedCount;
  el.textContent = shrunk ? `저장됨 · 박스 ${S.loadedCount}→${n}` : "저장됨";
  el.className = "save-state saved" + (shrunk ? " shrunk" : "");
  el.title = shrunk
    ? "이 이미지를 연 뒤로 박스가 줄었습니다. 지우려던 게 아니면 오른쪽 '변경 내역'(H)에서 되돌리세요."
    : "";
}

/** 이 화면이 마지막으로 본 편집 버전(GET·앞 저장의 rev) — 모르면(옛 서버) undefined 라 보내지 않는다. */
function curRev() {
  return S.cur && Number.isInteger(S.cur.rev) ? S.cur.rev : undefined;
}

/** 서버의 '편집 버전이 다르다' 409 인가(store.EditConflict — server 가 conflict·rev 를 싣는다). */
function isConflict(err) {
  return !!err && err.status === 409 && !!err.data && err.data.conflict === true && Number.isInteger(err.data.rev);
}

/** 박스 저장의 409 가운데 '그림 파일이 그사이 바뀌었다'(server put_boxes — 화면이 연 그림의 크기와 지금 크기가 다르다, 잘라 내기). */
function isFileChange(err) {
  return !!err && err.status === 409 && !!err.data && err.data.file_changed === true;
}

/** 박스 저장의 409 가운데 '클래스 목록이 그사이 바뀌었다'(server put_boxes — 화면이 번호를 고를 때 본 이름과 지금 이름이 다르다). */
function isClassChange(err) {
  const c = err && err.status === 409 && err.data ? err.data.classes_changed : null;
  return !!c && Array.isArray(c.indexes);
}

/** 저장에 실을 {번호: 이름} — 박스가 쓰는 번호 가운데 이 화면의 목록에 있는 것만. 서버가 쓰는 순간의 이름과 견준다(다른 탭이 맨 끝
 *  클래스를 지우고 같은 번호로 새 클래스를 더했으면 409 — 전에는 번호만 보아 그린 박스가 말없이 새 클래스로 저장됐다). 목록 밖
 *  번호는 싣지 않는다(서버가 번호로 400). */
function usedClassNames(boxes) {
  // 고치는 사이(저장 전) 클래스 목록이 바뀌었으면 고칠 때 본 이름(S.dirtyClasses — dropGoneClasses 가 붙잡는다)을 싣는다. 전에는 보내는
  // 순간의 목록으로 이름을 달아, 0.6초 기다리는 사이 다른 탭이 그 번호를 다른 클래스로 바꾸고 이 탭이 상태를 다시 받으면 서버의 검사를
  // 그대로 지나 다른 클래스로 저장됐다(2026-12-20 4차 전체 리뷰 P2-04). 그 뒤 더한 번호(고칠 때 없던 것)는 지금 목록의 이름이다
  const at = S.dirtyClasses;
  const out = {};
  for (const b of boxes) {
    if (!(b.cls >= 0)) continue;
    const name = at && b.cls < at.length ? at[b.cls] : S.classes[b.cls];
    if (name !== undefined) out[b.cls] = name;
  }
  return out;
}

/** 클래스 목록이 바뀐 충돌의 '10번 cone → foo' 글. 번호는 클래스 칸(`.idx`)·지우기 확인과 같은 1부터 — 0부터 적으면 칸의 '3'
 *  ambulance 가 '2번 ambulance' 로 보여 사람이 다른 클래스를 찾는다(2026-12-07 브라우저 검증). was·now 의 키는 0부터 번호 그대로다. */
function classChangeText(c) {
  const was = c.was || {}, now = c.now || {};
  return c.indexes.map((i) => `${Number(i) + 1}번 ${was[i] ?? "?"} → ${now[i] ?? "없음"}`).join(", ");
}

/** 저장 칸의 충돌 표시(누르면 resolveConflict). markDirty 도 충돌 중이면 이것으로 둔다. */
function showConflictLabel() {
  const el = $("#save-state");
  el.textContent = "충돌 · 저장 안 됨";
  el.className = "save-state conflict";
  el.title = S.conflict && S.conflict.file
    ? "그림 파일이 그사이 바뀌었습니다(잘라 내기 등). 화면의 박스는 옛 그림의 좌표라 저장할 수 없습니다 — 눌러서 서버의 것을 다시 "
      + "읽으세요."
    : S.conflict && S.conflict.classes
    ? `클래스 목록이 그사이 바뀌었습니다(${classChangeText(S.conflict.classes)}). 그린 것은 화면에 남아 있고 저장하지 않았습니다 — `
      + "박스의 클래스를 확인한 뒤 눌러서 고르세요(지금 화면대로 저장 / 서버의 것 다시 읽기)."
    : "다른 탭이나 작업이 이 이미지를 먼저 바꿨습니다. 그린 것은 화면에 남아 있고 저장하지 않았습니다 — 눌러서 고르세요"
      + "(내 것으로 덮기 / 서버의 것 다시 읽기).";
}

/** 충돌 표시 — 저장 칸에 남기고 한 번 알린다. 그린 것은 화면에 그대로다. */
function showConflict() {
  showConflictLabel();
  toast(S.conflict && S.conflict.file
    ? "그림 파일이 그사이 바뀌어(잘라 내기 등) 저장하지 않았습니다 — 화면의 박스는 옛 그림의 좌표라 덮어쓸 수 없습니다. 아래 '충돌' "
      + "표시를 눌러 서버의 것을 다시 읽으세요"
    : S.conflict && S.conflict.classes
    ? `다른 탭에서 클래스 목록이 바뀌어(${classChangeText(S.conflict.classes)}) 저장하지 않았습니다 — 그린 것은 화면에 남아 `
      + "있고, 클래스 목록은 새로 받았습니다. 박스의 클래스를 확인한 뒤 아래 '충돌' 표시를 눌러 고르세요"
    : "다른 탭이나 작업이 이 이미지를 먼저 바꿔 저장하지 않았습니다 — 그린 것은 화면에 남아 있습니다. "
      + "아래 '충돌' 표시를 눌러 고르세요", true);
}

/** 충돌을 사람이 푼다 — 확인: 지금 화면의 것으로 덮는다(409 가 알려 준 버전을 기준으로 다시 보낸다 — 그새 또 바뀌었으면
 *  또 묻는다). 아니면 서버의 것을 다시 읽을지 묻는다(화면의 것은 버린다). 둘 다 아니면 그대로 둔다(저장하지 않은 채). */
async function resolveConflict() {
  const c = S.conflict;
  if (!c || !S.cur || S.cur.id !== c.id) return;
  // 클래스 목록이 바뀐 충돌이면 그 번호가 이제 무엇인지 말하고 묻는다 — 확인하면 지금 화면(새로 받은 목록의 번호와 이름)대로 보낸다
  const ask = c.classes
    ? `다른 탭에서 클래스 목록이 바뀌었습니다(${classChangeText(c.classes)}).\n`
      + "화면은 새 목록으로 다시 그렸습니다 — 그 번호의 박스는 이제 새 이름으로 보입니다.\n\n"
      + "확인 — 지금 화면대로 저장합니다(박스의 클래스를 먼저 고쳤으면 고친 대로).\n"
      + "취소 — 저장하지 않습니다(다음 질문에서 서버의 것을 다시 읽을지 고릅니다)."
    : "다른 탭이나 작업이 이 이미지를 먼저 바꿨습니다.\n\n"
      + "확인 — 지금 화면에 그린 것으로 덮어씁니다(다른 쪽이 바꾼 것은 변경 내역에 남습니다).\n"
      + "취소 — 덮지 않습니다(다음 질문에서 서버의 것을 다시 읽을지 고릅니다).";
  // 그림 파일이 바뀐 충돌은 덮기가 없다 — 화면의 좌표는 옛 그림 기준이다(4차 전체 리뷰 P1-03). 다시 읽기만 묻는다
  if (!c.file && confirm(ask)) {
    if (!c.classes) S.cur.rev = c.rev;      // 클래스 충돌은 이미지가 그대로다 — 이 화면이 본 버전으로 그대로 견준다
    else S.dirtyClasses = null;             // 새 목록의 이름으로 보내기로 했다 — 붙잡아 둔 옛 이름을 버린다
    S.conflict = null;
    S.dirty = true;
    await flushSave();
    return;
  }
  const reloadAsk = c.file
    ? "그림 파일이 그사이 바뀌었습니다(잘라 내기 등) — 화면의 박스는 옛 그림의 좌표라 저장할 수 없습니다.\n\n"
      + "서버의 것을 다시 읽을까요? 지금 화면에 그린 것은 버려집니다.\n(취소하면 그린 것을 화면에 둔 채 저장하지 않습니다)"
    : "서버의 것을 다시 읽을까요? 지금 화면에 그린 것은 버려집니다.\n(취소하면 그린 것을 화면에 둔 채 저장하지 않습니다)";
  if (confirm(reloadAsk)) {
    const heldClasses = S.dirtyClasses;   // 고칠 때 본 클래스 목록 — 다시 읽지 못하면 그린 것과 함께 되살린다
    S.conflict = null;
    S.dirty = false;          // 다시 읽기 전의 저장(saveBeforeLeaving)이 그린 것을 보내지 않게
    S.dirtyClasses = null;
    try {
      await loadImage(c.id);
    } catch (err) {
      // 받지 못했다 — 그린 것은 아직 화면에 있다. 충돌 상태로 되돌려 다시 고를 수 있게(전에는 표시만 남고 누름이 먹지 않았다).
      // 붙잡아 둔 옛 클래스 목록도 되살린다 — 안 그러면 다음 '덮기' 가 그린 번호를 새 목록의 이름으로 보내 서버가 클래스 충돌을
      // 묻지 못했다(2026-12-21 Gemini 묶음 21 P2)
      if (S.cur && S.cur.id === c.id) { S.conflict = c; S.dirty = true; S.dirtyClasses = heldClasses; showConflictLabel(); }
      toast(`다시 읽지 못했습니다: ${err.message}`, true);
    }
  }
}

/** 남은 수정을 전부 저장한다. 저장에 실패해 수정이 남아 있으면 false. */
async function flushSave() {
  clearTimeout(S._saveTimer);
  for (;;) {
    const rev = S.rev;
    await saveBoxes();                 // 도는 저장이 있으면 끝나기를 기다린 뒤 남은 것을 저장
    if (!S.dirty) return true;
    if (S.rev === rev) return false;   // 그 사이 새 수정이 없는데도 남았다 = 저장 실패
  }
}

/* ───────────────────────── 목록 렌더링 ───────────────────────── */

/** 클래스 칸의 줄마다 보일 것 (2026-12-03 사용자 요청 — '가릴 영역에 가려진 박스는 클래스 표시에서 빼고', '잘못 더한 빈 클래스
 *  지우기'). here = 이 이미지의 박스 가운데 가릴 영역에 반 이상 가려지지 **않은** 것(maskCover ≥ MASK_DROP 인 박스는 학습 라벨에서
 *  빠진다 — 그 수는 hidden), total = 데이터 전체(서버가 같은 판정으로 뺐다 — 뺀 수는 masked, store.class_box_counts).
 *  del = 지우기 단추 — null 이면 단추 없음(설정 파일·class_map 에 있는 클래스, 또는 locked 를 모르는 옛 서버), ok 가 거짓이면 누를 때
 *  까닭만 알린다. 조건은 서버(/api/classes/remove)와 같다: 맨 끝 클래스이고 박스가 하나도 없을 것(가려진 박스·이 화면의 저장 전
 *  박스 포함). 마지막 판정은 서버가 한다 */
function classRowInfo(classes = S.classes, classBoxes = S.classBoxes, boxes = S.boxes, masks = S.masks,
                      locked = S.classLocked) {
  const here = classes.map(() => 0), hidden = classes.map(() => 0);
  boxes.forEach((b) => {
    if (!(b.cls >= 0 && b.cls < classes.length)) return;
    if (masks.length && maskCover(b, masks) >= MASK_DROP) hidden[b.cls] += 1;
    else here[b.cls] += 1;
  });
  const last = classes.length - 1;
  return classes.map((name, i) => {
    const info = classBoxes[i] || {};
    const total = info.total || 0, masked = info.masked || 0;
    let del = null;
    if (locked && !locked.has(i)) {
      const used = Math.max(total + masked, here[i] + hidden[i]);      // 가려진 박스도 박스다 — 서버는 휴지통까지 센다
      del = i !== last
        ? { ok: false, why: `맨 끝 클래스('${classes[last]}')만 지울 수 있습니다 — 가운데를 빼면 뒤 클래스의 번호가 밀립니다` }
        : used
          ? { ok: false, why: `'${name}' 박스가 ${used.toLocaleString()}개 있어 지울 수 없습니다 — 다른 클래스로 바꾸거나 지운 뒤에` }
          : { ok: true, why: `클래스 '${name}' 지우기 — 박스가 하나도 없는 맨 끝 클래스` };
    }
    return { name, here: here[i], hidden: hidden[i], total, masked, info, del };
  });
}

function renderClassList() {
  const ul = $("#class-list");
  ul.innerHTML = "";
  const rows = classRowInfo();
  const max = Math.max(1, ...rows.map((r) => r.total));

  rows.forEach((r, i) => {
    const li = document.createElement("li");
    li.className = i === S.curClass ? "active" : "";
    const { name, here, hidden, info } = r;
    const n = r.total;
    // 막대는 가장 많은 클래스를 100%로 본 상대 비율. 불균형이 한눈에 보인다.
    li.style.setProperty("--bar", `${(n / max) * 100}%`);
    li.style.setProperty("--barcolor", classColor(i));
    li.innerHTML =
      `<span class="swatch" style="background:${classColor(i)}"></span>` +
      `<span class="nm"></span>` +
      (r.del ? `<button type="button" class="cls-del${r.del.ok ? "" : " off"}" aria-label="클래스 지우기">×</button>` : "") +
      `<span class="here${here ? "" : " zero"}">${here || "·"}</span>` +
      `<span class="cnt">${n.toLocaleString()}</span>` +
      `<span class="idx">${i < 9 ? i + 1 : ""}</span>`;
    li.querySelector(".nm").textContent = name;
    if (r.del) {
      const del = li.querySelector(".cls-del");
      del.title = r.del.why;
      del.setAttribute("aria-disabled", String(!r.del.ok));
      del.onclick = (e) => {
        e.stopPropagation();          // 줄의 onclick(클래스 고르기)으로 가지 않게
        e.currentTarget.blur();       // 포커스가 남으면 Space 가 승인 대신 이 단추를 누른다
        if (r.del.ok) removeClass(i);
        else toast(r.del.why, true);
      };
    }

    const STATUS_KO = {
      approved: "승인", reviewed: "검수 끝", pending: "검수 대기",
      skipped: "건너뜀", unlabeled: "미라벨",
    };
    const breakdown = Object.keys(STATUS_KO)
      .filter((s) => info[s])
      .map((s) => `  ${STATUS_KO[s]} ${info[s].toLocaleString()}`);
    li.title = [
      `${name}`,
      `이 이미지: ${here}개` + (hidden ? ` (가릴 영역에 가려 뺀 박스 ${hidden}개 더)` : ""),
      `전체: ${n.toLocaleString()}개` + (r.masked ? ` (가릴 영역에 가려 뺀 박스 ${r.masked.toLocaleString()}개 더)` : ""),
      ...breakdown,
    ].join("\n");

    li.onclick = () => setClass(i);
    ul.appendChild(li);
  });
}

/** 맨 끝의 빈 클래스를 지운다 (2026-12-03 사용자 요청 — 잘못 더한 클래스). 서버(/api/classes/remove)가 맨 끝·박스 없음·설정 파일과
 *  class_map 에 없음·작업이 돌지 않음을 본다. 저장 전 수정을 먼저 보내고(그 클래스 박스면 서버가 막는다), 묻기 전에 dry_run 으로
 *  변경 이력에 그 번호의 박스가 남았는지 받아 함께 알린다. 도는 동안 다시 누른 것은 버린다(S.classRemoving — × 를 빨리 두 번 누르면 묻기 창이 두 번 떴다). 지운 뒤 상태 다시 받기가 실패해도 지우기는 된 것이다 — 가진 목록으로 그리고 따로 알린다 */
async function removeClass(i) {
  if (S.classRemoving) return;
  S.classRemoving = true;
  try {
    await removeClassNow(i);
  } finally {
    S.classRemoving = false;
  }
}

async function removeClassNow(i) {
  const name = S.classes[i];
  if (name == null || !(await saveBeforeLeaving())) return;
  let info;
  try {
    info = await api("/api/classes/remove", { method: "POST", body: { index: i, name, dry_run: true } });
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const hist = info.history
    ? `\n\n변경 이력 ${info.history.toLocaleString()}줄에 이 클래스의 박스가 남아 있습니다 — 지우면 그 시점으로는 되돌릴 수 없고, `
      + `나중에 새 클래스를 더하면 이 번호(${i + 1})를 이어받아 그 시점으로 되돌릴 때 새 클래스 박스로 들어옵니다.`
    : "";
  if (!confirm(`클래스 '${name}' (${i + 1}번)을 지울까요? 박스가 하나도 없는 맨 끝 클래스입니다.${hist}`)) return;
  let res;
  try {
    res = await api("/api/classes/remove", { method: "POST", body: { index: i, name } });
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const filtered = S.filterClasses.has(i);
  const old = S.classes;
  S.stateSeq += 1;          // 그 전에 건 상태 받기의 답(지우기 전 목록일 수 있다)은 버린다 — 아래에서 다시 받는다(loadState)
  S.classes = res.classes;
  dropGoneClasses(old);     // 없어진 번호를 필터·받아 둔 목록의 조건·지금 고른 클래스에서 뺀다 — 다시 받기가 실패해도
  // 새 목록은 이미 안다 — 바로 그린다. 아래 다시 받기는 수치만 맞춘다: 그 답이 버려지면(그새 건 다른 상태 받기가 이긴다 — S.stateSeq)
  // 그리지 않고, 그 다른 받기가 실패하면 클래스 칸·필터 칸에 지운 클래스가 남았다(2026-12-04 8c34aa0 검증 C3)
  renderClassList();
  renderClassFilter();
  let note = res.warning ? ` — ${res.warning}` : "";      // classes.txt 를 못 썼다(서버는 지웠다)
  try {
    await loadState({ lists: false });      // 클래스 칸의 수를 맞춘다
  } catch (err) {
    note += ` — 화면의 수치는 다시 받지 못했습니다(${err.message})`;      // 지우기는 됐다 — 수치만 다시 못 받았다
  }
  if (filtered) reloadList();
  toast(`클래스 '${name}' 을 지웠습니다${note}`, !!note);
}

function confClass(b) {
  if (b.conf == null) return "human";
  if (b.conf >= S.confidentAt) return "high";
  if (b.conf >= 0.5) return "mid";
  return "low";
}

/** 라벨끼리 사실상 같은 자리(IoU ≥ 0.85)인 쌍 — 같은 물체를 두 번 그렸거나, 클래스를 바꾸려다
 *  새로 하나 더 그린 흔적이다. 모델은 예측과만 견주므로 이것은 따로 본다.
 *  오토바이와 탄 사람(person·motorcycle) 처럼 진짜로 겹치는 물체도 0.85 를 넘을 수 있다. */
const SELF_OVERLAP = 0.85;
// 가릴 영역이 반 이상 덮어 학습 라벨에서 빠지는 박스(maskCover ≥ MASK_DROP)는 견주지 않는다(2026-12-07 사용자 요청 — 학습에
// 두 번 들어가지 않으니 경고할 것이 없다. tools/label_qa.py 의 duplicate 도 그런 박스를 뺀 뒤에 센다).
function selfOverlaps(boxes = S.boxes, masks = S.masks) {
  const out = [];
  const dropped = masks.length ? boxes.map((b) => maskCover(b, masks) >= MASK_DROP) : null;
  for (let i = 0; i < boxes.length; i++) {
    if (dropped && dropped[i]) continue;
    for (let j = i + 1; j < boxes.length; j++) {
      if (dropped && dropped[j]) continue;
      const v = iouN(boxes[i], boxes[j]);
      if (v >= SELF_OVERLAP) out.push([i, j, v]);
    }
  }
  return out;
}

function renderBoxList() {
  const ul = $("#box-list");
  ul.innerHTML = "";
  const overlaps = selfOverlaps();
  const cover = S.masks.length ? S.boxes.map((b) => maskCover(b)) : null;
  $("#box-count").textContent = (S.boxes.length ? `${S.boxes.length}개` : "")
    + (S.masks.length ? ` · 가릴 영역 ${S.masks.length}` : "")
    + (overlaps.length ? ` · 겹침 ${overlaps.length}쌍` : "");
  $("#box-count").title = $("#box-count").textContent;      // 좁으면 말줄임으로 잘린다(style.css .sec-head .dim)
  $("#btn-same").disabled = S.sel < 0;
  // 박스 목록이 바뀌는 곳(추가·삭제·클래스 변경·되돌리기)은 전부 여기를 지난다.
  if (S.predOn) updateFindings();
  const partner = new Map();      // 박스 번호 -> [짝 번호, IoU] (IoU 가 가장 큰 짝 하나)
  for (const [i, j, v] of overlaps) {
    if (!partner.has(i) || partner.get(i)[1] < v) partner.set(i, [j, v]);
    if (!partner.has(j) || partner.get(j)[1] < v) partner.set(j, [i, v]);
  }
  S.boxes.forEach((b, i) => {
    const li = document.createElement("li");
    li.className = i === S.sel ? "active" : "";
    // 가릴 영역이 덮는 몫 — 1% 미만은 경계 반올림이라 보지 않는다
    const cv = cover ? cover[i] : 0;
    li.innerHTML =
      `<span class="swatch" style="background:${classColor(b.cls)}"></span>` +
      `<span class="nm"></span>` +
      (partner.has(i) ? `<span class="dup"></span>` : "") +
      (cv >= 0.01 ? `<span class="mcov ${cv >= MASK_DROP ? "out" : "part"}"></span>` : "") +
      `<span class="conf ${confClass(b)}">${b.conf == null ? "수동" : b.conf.toFixed(2)}</span>` +
      `<span class="del" title="삭제">✕</span>`;
    li.querySelector(".nm").textContent = S.classes[b.cls] ?? `cls_${b.cls}`;
    if (partner.has(i)) {
      const [j, v] = partner.get(i);
      const el = li.querySelector(".dup");
      el.textContent = `⚠ 겹침 ${v.toFixed(2)}`;
      el.title = `${clsName(S.boxes[j].cls)} 박스와 거의 같은 자리입니다 (IoU ${v.toFixed(3)}). 같은 물체를 두 번 그렸는지 보세요.`;
    }
    if (cv >= 0.01) {
      const el = li.querySelector(".mcov");
      if (cv >= MASK_DROP) {
        el.textContent = "학습 제외";
        el.title = `가릴 영역이 이 박스의 ${Math.round(cv * 100)}% 를 덮어 학습 라벨에서 빠집니다 (DB 박스는 그대로 — 지우지 않아도 됩니다).`;
      } else {
        el.textContent = `⚠ ${Math.round(cv * 100)}% 가림`;
        el.title = "가릴 영역이 이 박스의 일부를 덮습니다 — 학습 때 이 물체에 회색 조각이 붙은 채로 배웁니다."
          + " 조금 겹치는 것은 괜찮습니다. 크게 덮인다면 영역을 좁히거나, 그림 가장자리면 잘라 내세요 (tools/crop_images.py).";
      }
    }
    li.onclick = (e) => {
      if (!S.cur || S.imgId !== S.cur.id) return;      // 사진이 뜨기 전 — 이 줄이 어느 이미지 것인지 모른다(#13)
      if (e.target.classList.contains("del")) {
        pushUndo(); S.boxes.splice(i, 1); S.sel = -1; markDirty(); refresh();
      } else {
        selectBox(i);
      }
    };
    ul.appendChild(li);
  });
  // 가릴 영역은 박스 아래에 (2026-11-09 사용자 선택 — 따로 칸을 두지 않는다). 고르면 가릴 영역 모드로 간다.
  S.masks.forEach((m, i) => {
    const li = document.createElement("li");
    li.className = "mask-row" + (i === S.msel ? " active" : "");
    const [, , iw, ih] = boxRect(m);
    li.innerHTML = '<span class="swatch hatch"></span><span class="nm"></span>'
      + '<span class="msize"></span><span class="del" title="삭제">✕</span>';
    li.querySelector(".nm").textContent = `가릴 영역 ${i + 1}` + (m.pts ? " (다각형)" : "");
    li.querySelector(".msize").textContent = (m.pts ? `${m.pts.length}점 · ` : "") + `${Math.round(iw)}×${Math.round(ih)}px`;
    li.title = "학습 세트를 만들 때 이 자리를 회색(114)으로 칠합니다 — 원본 그림은 그대로입니다. 반 이상 가려진 박스는 학습 라벨에서 빠집니다."
      + (m.pts ? "\n다각형 — 고르면 꼭짓점을 끌어 옮기고, 변 가운데 점을 끌면 꼭짓점이 생기고, 꼭짓점을 우클릭하면 지웁니다. 크기는 바깥 사각형입니다." : "");
    li.onclick = (e) => {
      if (!S.cur || S.imgId !== S.cur.id) return;      // 사진이 뜨기 전 (#13)
      if (e.target.classList.contains("del")) { deleteMask(i); return; }
      if (S.mode !== "mask") setMode("mask");
      selectMask(i);
    };
    ul.appendChild(li);
  });
}

/** pos = 지금 필터·정렬에서 몇 번째인지(1부터). 묶음을 나눠도 이어서 센다. */
function itemRow(im, pos) {
  const li = document.createElement("li");
  li.className = "item" + (S.cur && im.id === S.cur.id ? " active" : "");
  li.dataset.id = im.id;
  const hue = 120 - Math.round(im.uncertainty * 120); // 초록(확실) -> 빨강(애매)
  const tags = tagsNarrowFirst(im.tags);
  li.innerHTML =
    `<span class="unc" style="background:hsl(${hue} 70% 50%)" ` +
    `title="불확실도 ${im.uncertainty}"></span>` +
    `<span class="pos" title="지금 필터·정렬에서 ${pos}번째">${pos}</span>` +
    `<span class="nm">${tags.length ? '<span class="tg"></span><span class="bn"><span></span></span>'
      : '<span class="bn mid"><span class="hd"></span><span class="tl"></span></span>'}</span>`
    + (im.rare_cls != null ? '<span class="rare"></span>' : "")
    + domainBadge(im.domain)
    + (im.split === "test" || im.split === "val" ? `<span class="spl spl-${im.split}">${im.split}</span>` : "")
    + `<span class="nb">${im.n_boxes}</span>`;
  // 가장 좁은 태그를 윗줄에, 꼬리를 뗀 이름을 아랫줄에. 예전에는 한 줄에 첫 태그 꼬리표와 이름이 붙어
  // 이름 칸이 0~54px 만 남았다. 태그가 있으면 이름은 끝부분이 보인다(style.css .tg + .bn). 원래 이름과 태그 전부는
  // 마우스를 올리면.
  // 태그가 없으면 이름을 머리·꼬리로 나눠 좁을 때 머리 끝만 말줄임한다(splitTail — 2026-12-13 UI 리뷰 P2-3, 전에는 끝을 잘라
  // 'camera_20261213_1830…' 처럼 같은 카메라의 줄이 다 같아 보였다)
  const nm = li.querySelector(".nm");
  if (tags.length) {
    nm.querySelector(".bn > span").textContent = shortName(im.name);
    nm.querySelector(".tg").textContent = `#${tagLabel(tags[0])}`;
  } else {
    const [hd, tl] = splitTail(shortName(im.name));
    nm.querySelector(".hd").textContent = hd;
    nm.querySelector(".tl").textContent = tl;
  }
  nm.title = im.name + (tags.length ? `\n${tags.map((t) => `#${tagLabel(t)}`).join(" ")}` : "");
  // '드문 클래스 먼저' 정렬: 이 이미지를 앞으로 끌어온 클래스를 붙인다
  if (im.rare_cls != null) {
    const tag = li.querySelector(".rare");
    tag.textContent = clsName(im.rare_cls);
    tag.style.color = classColor(im.rare_cls);
    tag.title = `${clsName(im.rare_cls)} — 승인 데이터에서 이 클래스가 나온 장면 묶음 ${im.rare_groups}개`
      + ` · 점수 ${im.rare_score} (신뢰도 × 희소도)`;
  }
  li.onclick = () => openImage(im.id);
  return li;
}

function renderImageList() {
  const ul = $("#image-list");
  ul.innerHTML = "";

  if (!S.total) {
    // 빈 목록의 줄 — 보던 이미지가 가운데에 남아 있으면(필터를 바꿨거나 작업 배치의 마지막 장을 승인했다) 가운데 안내는 숨어
    // 있으니 왜 비었는지와 다음 할 일 단추를 여기에 낸다(renderEmptyHint 가 채운다, 2026-11-29). li.item 의 못 박은 높이를 쓰지 않는다
    const li = document.createElement("li");
    li.className = "list-empty";
    ul.appendChild(li);
    renderEmptyHint();
    return;
  }

  S.chunks.forEach((ch, idx) => {
    const head = document.createElement("li");
    const hasCurrent = S.cur && ch.images.some((im) => im.id === S.cur.id);
    head.className = "group" + (ch.open ? " open" : "") + (hasCurrent ? " has-current" : "");
    head.innerHTML =
      `<span class="caret">${ch.open ? "▾" : "▸"}</span>` +
      `<span class="rng">${ch.start + 1} – ${ch.end}</span>` +
      `<span class="cnt">${ch.end - ch.start}장</span>`;
    head.onclick = () => toggleChunk(idx);
    ul.appendChild(head);

    if (ch.open) ch.images.forEach((im, i) => ul.appendChild(itemRow(im, ch.start + i + 1)));
  });
}

/** 이미지를 바꿀 때: 목록을 다시 그리지 않고 지금 이미지 표시만 옮긴 뒤, 그 줄이 목록 밖에
 * 있으면 보이는 곳까지 굴린다. '전체' 로 6천 줄을 펼치면 다시 그리기가 한 번에 0.1초쯤 걸려
 * 화살표를 누를 때마다 끊겼다. 이미지 항목(도메인·태그)을 바꿨으면 부르는 쪽이
 * 그 줄만 refreshRows 로 고친다. 묶음을 펼칠 때는 굴리지 않는다 — 손으로 내려 본 자리에서
 * 튕겨 나간다. */
function markCurrent() {
  const ul = $("#image-list");
  const id = S.cur ? S.cur.id : null;
  ul.querySelectorAll("li.item.active").forEach((li) => li.classList.remove("active"));
  const li = id == null ? null : ul.querySelector(`li.item[data-id="${id}"]`);
  if (li) li.classList.add("active");
  ul.querySelectorAll("li.group").forEach((head, i) => {
    const ch = S.chunks[i];
    head.classList.toggle("has-current", !!ch && ch.images.some((im) => im.id === id));
  });
  if (li) li.scrollIntoView({ block: "nearest" });
}

/** fn 으로 목록을 다시 받아도 지금 이미지 줄이 화면의 같은 높이에 남게 굴린다. 지금 이미지가
 * 목록에 없었으면 아무것도 하지 않는다.
 * next 를 주면(다시 받은 뒤 곧 그 줄로 넘어간다): 지금 줄이 그 줄 바로 위에 그대로 남지 않았으면
 * — 빠졌거나(승인해서 '검수 대기' 에서) 옮겨 갔으면('최근 수정순' 맨 위로) — 대신 그 줄을 지금 줄이
 * 있던 높이에 둔다. 아래 줄이 한 칸 올라오고 파란 줄 자리는 그대로다. */
function keepCurrentRow(fn, next = null) {
  return keepRowInPlace(S.cur ? S.cur.id : null, fn, next);
}

/** keepCurrentRow 와 같은데 지금 이미지 대신 id 의 줄을 제자리에 둔다. */
async function keepRowInPlace(id, fn, next = null) {
  const ul = $("#image-list");
  const top = (x) => {
    const li = ul.querySelector(`li.item[data-id="${x}"]`);
    return li ? li.getBoundingClientRect().top - ul.getBoundingClientRect().top : null;
  };
  const y = id == null ? null : top(id);
  const result = await fn();
  if (y == null) return result;
  let anchor = id;
  if (next) {
    const n = next();
    const i = n == null ? -1 : S.images.findIndex((im) => im.id === n);
    if (i >= 0 && !(i > 0 && S.images[i - 1].id === id)) anchor = n;
  }
  const y2 = top(anchor);
  if (y2 != null) ul.scrollTop += y2 - y;
  return result;
}

/** 묶음 보기(100개씩…)에서 다시 받은 뒤, 보던 이미지가 펼친 묶음에 없으면 그 이미지가 든 묶음을
 * 펼친다. 앞쪽 줄이 빠지거나 늘면(필터에서 빠진 채 남겨 둔 줄, 2026-11-04) 묶음 경계가 밀려 보던
 * 이미지가 닫힌 묶음으로 넘어갈 수 있다 — 그대로 두면 다음 이미지를 펼친 묶음에서만 찾아 그만큼
 * 건너뛴다. cands = 찾을 이미지 id, 앞의 것부터. 첫 후보가 펼친 묶음에 있으면 아무것도 하지 않고,
 * 없을 때만 전체 목록을 한 번 받아 남은 첫 후보의 묶음을 펼친다. */
async function openChunkWith(cands) {
  if (S.chunks.length < 2 || !cands.length) return;
  if (S.images.some((im) => im.id === cands[0])) return;
  const all = (await api(listUrl(1e9, 0))).images;
  const pos = new Map(all.map((im, i) => [im.id, i]));
  const hit = cands.find((x) => pos.has(x));
  if (hit == null) return;
  const p = pos.get(hit);
  const ch = S.chunks.find((c) => p >= c.start && p < c.end);
  if (!ch || ch.open) return;
  ch.images = all.slice(ch.start, ch.end);
  ch.open = true;
  S.images = flatImages();
  renderImageList();
}

/** 열려 있는 묶음들의 이미지를 순서대로 이어붙인 것이 곧 탐색 대상이다. */
function flatImages() {
  return S.chunks.filter((c) => c.open).flatMap((c) => c.images);
}

async function toggleChunk(idx) {
  const ch = S.chunks[idx];
  if (ch.open) {
    ch.open = false;
    S.images = flatImages();
    renderImageList();
    return;
  }
  // 펼칠 때는 펼친 묶음까지 한꺼번에 새로 받는다. 그새 필터에 맞지 않게 된 채 남겨 둔 줄(Q·W·E·T,
  // 박스 고침)이 있으면 서버 쪽 묶음 경계가 그만큼 밀려 있어, 그 묶음만 받으면 사이의 이미지가 어느
  // 묶음에도 나오지 않았다(첫 묶음에서 T 29번 뒤 둘째 묶음을 펼치자 29장이 빠졌다).
  // 화면 맨 위에 보이던 줄은 제자리에 둔다.
  const keep = new Set([...S.chunks.filter((c) => c.open).map((c) => c.start), ch.start]);
  const top = firstVisibleRowId();
  const before = S.images.map((im) => im.id);
  await keepRowInPlace(top, () => loadImageList(keep), top == null ? null : () => nextAfter(top, before));
}

/** 목록 화면 맨 위에 보이는 이미지 줄의 id(붙박이 묶음 머리에 가린 줄은 건너뛴다). 없으면 null. */
function firstVisibleRowId() {
  const ul = $("#image-list");
  const top = ul.getBoundingClientRect().top + 40;   // 묶음 머리 높이(약 35px)만큼 아래부터
  for (const li of ul.querySelectorAll("li.item[data-id]")) {
    if (li.getBoundingClientRect().bottom > top) return Number(li.dataset.id);
  }
  return null;
}

async function fetchChunk(idx) {
  const ch = S.chunks[idx];
  const data = await api(listUrl(ch.end - ch.start, ch.start));
  ch.images = data.images;
}

/** 현재 필터의 목록 API 주소. "지정한 id" 필터면 상태·정렬 대신 id 목록을 보낸다. */
function listUrl(limit, offset) {
  const status = $("#filter-status").value;
  if (status === "ids") {
    return `/api/images?ids=${compressIds(S.ids || [])}&limit=${limit}&offset=${offset}`;
  }
  const order = $("#filter-order").value;
  let url = `/api/images?status=${status}&order=${order}&limit=${limit}&offset=${offset}`;
  if (S.filterEmpty) url += "&empty=1";
  else if (S.filterClasses.size) url += `&cls=${[...S.filterClasses].sort((a, b) => a - b).join(",")}`;
  if (S.filterCamera) url += `&camera=${encodeURIComponent(S.filterCamera)}`;
  if (S.filterDomain) url += `&domain=${encodeURIComponent(S.filterDomain)}`;
  if (S.filterSplit) url += `&split=${encodeURIComponent(S.filterSplit)}`;
  if (S.filterWork) url += `&wb=${encodeURIComponent(S.filterWork)}`;
  return url + tagQuery();
}

/** 태그 조건을 목록 API 주소 조각으로 (server._tag_filter). 안 걸렸으면 "". */
function tagQuery() {
  const tf = S.tagF;
  if (tf.none) return `&tag=${encodeURIComponent(S.tagNoneKey)}`;
  let q = "";
  if (tf.inc.length) q += `&tag=${tf.inc.join(",")}` + (tf.any && tf.inc.length > 1 ? "&tagmode=any" : "");
  if (tf.exc.length) q += `&xtag=${tf.exc.join(",")}`;
  return q;
}

/** 개수를 붙인 필터 select 를 다시 채운다. 고른 값이 아직 있으면 그대로 두고, 없어졌으면 전체로. */
function fillCountFilter(sel, keep, allText, items, names, noneText, none, noneKey) {
  sel.innerHTML = "";
  const add = (value, text) => {
    const o = document.createElement("option");
    o.value = value; o.textContent = text;
    sel.appendChild(o);
  };
  add("", allText);
  for (const d of items) add(d.key, `${names[d.key] || d.key} (${d.n})`);
  add(noneKey, `${noneText} (${none})`);
  const value = [...sel.options].some((o) => o.value === keep) ? keep : "";
  sel.value = value;
  sel.classList.toggle("on", !!value);
  return value;
}

/* ── 태그 필터 (2026-11-04 사용자 요청) ── 태그를 여럿 넣고(포함) 뺄(제외) 수 있다. 칸을 펼치면 맨 위가 찾기 칸이다
 * (태그가 백 개를 넘는다). 줄을 누르거나 Enter 면 포함, 줄 끝 `−` 나 Shift+Enter 면 제외, 다시 누르면 풀린다. 포함이
 * 둘 이상이면 '모두 붙은 것 / 하나라도' 를 고른다(기본 모두 — 클래스 필터와 같은 교집합). '태그 없음' 은 다른 태그와
 * 함께 걸 수 없다. 상태는 S.tagF 하나이고, 바꿀 때마다 목록을 다시 받는다(applyTagFilter). 칸을 다시 그릴 때는
 * 목록의 스크롤을 지킨다 — 아래쪽 줄을 눌렀는데 맨 위로 튀지 않게. 고른 것(칩)·'모두/하나라도' 는 목록 **아래**에
 * 둔다 — 위에 두면 칩이 늘 때마다 누르던 줄이 밀려 내려간다. */
function makeTagFilter(wrap) {
  const help = wrap.title;
  wrap.removeAttribute("title");     // 칸 안 어디에 마우스를 올려도 긴 설명이 뜨지 않게 — 단추에만 단다
  wrap.classList.add("picker", "tag-filter");
  wrap.innerHTML = '<button type="button" class="picker-btn"></button>'
    + '<div class="picker-panel hidden">'
    + '<input type="search" class="picker-q" autocomplete="off" placeholder="태그 찾기"'
    + ' title="글자를 넣으면 맞는 태그만 남습니다. ↑·↓ 로 고르고 Enter 포함 · Shift+Enter 제외 · Esc 닫기">'
    + '<ul class="picker-list"></ul>'
    + '<div class="tf-mode"><span>포함 태그가</span>'
    + '<button type="button" data-any="0">모두 붙은 것</button><button type="button" data-any="1">하나라도</button></div>'
    + '<div class="tf-chips"></div>'
    + '<div class="tf-foot"><span class="tf-n"></span><button type="button" class="tf-clear">태그 조건 풀기</button></div>'
    + "</div>";
  const btn = wrap.querySelector(".picker-btn"), panel = wrap.querySelector(".picker-panel");
  const q = wrap.querySelector(".picker-q"), ul = wrap.querySelector(".picker-list");
  const mode = wrap.querySelector(".tf-mode"), chips = wrap.querySelector(".tf-chips");
  const foot = wrap.querySelector(".tf-n"), clear = wrap.querySelector(".tf-clear");
  let shown = [], hot = 0, disabled = false;

  const isOpen = () => !panel.classList.contains("hidden");
  const state = (key) => {             // "inc" | "exc" | ""
    const tf = S.tagF;
    if (key === "none") return tf.none ? "inc" : "";
    return tf.inc.includes(key) ? "inc" : tf.exc.includes(key) ? "exc" : "";
  };
  /** key 를 kind(inc|exc) 로 건다 — 이미 그렇게 걸려 있으면 푼다. 'none'(태그 없음)은 다른 태그 조건을 다 푼다. */
  const toggle = (key, kind) => {
    const tf = S.tagF;
    if (key === "none") {
      S.tagF = { inc: [], exc: [], any: tf.any, none: !tf.none };
    } else {
      const was = state(key);
      const inc = tf.inc.filter((x) => x !== key), exc = tf.exc.filter((x) => x !== key);
      if (was !== kind) (kind === "inc" ? inc : exc).push(key);
      S.tagF = { inc, exc, any: tf.any, none: false };
    }
    render();
    applyTagFilter();
  };
  const chip = (text, kind, onX) => {
    const s = document.createElement("span");
    s.className = `tf-chip ${kind}`;
    s.innerHTML = '<span class="nm"></span><button type="button" title="풀기">×</button>';
    s.querySelector(".nm").textContent = text;
    s.querySelector("button").onclick = onX;
    return s;
  };
  function render(scroll = false) {
    const tf = S.tagF, text = tagFilterText();
    btn.textContent = text || "태그: 전체";
    btn.title = (text ? `태그 조건: ${text}\n\n` : "") + help;
    btn.classList.toggle("on", !!text);
    btn.disabled = disabled;
    if (!isOpen()) return;
    const words = q.value.trim().toLowerCase();
    shown = [{ key: "none", name: "태그 없음", n: S.tagNoneCount }, ...S.tags.map((t) => ({ key: t.id, name: t.name, n: t.n }))]
      .filter((it) => !words || it.name.toLowerCase().includes(words));
    hot = Math.max(0, Math.min(hot, shown.length - 1));
    const top = ul.scrollTop;
    ul.innerHTML = "";
    if (!shown.length) ul.innerHTML = '<li class="empty">맞는 태그가 없습니다</li>';
    shown.forEach((it, i) => {
      const st = state(it.key);
      const li = document.createElement("li");
      li.className = [st, i === hot ? "hot" : "", it.key === "none" ? "none" : ""].filter(Boolean).join(" ");
      li.innerHTML = '<span class="mk"></span><span class="nm"></span><span class="n"></span>'
        + (it.key === "none" ? "" : '<button type="button" class="tf-x" title="제외 (Shift+Enter)">−</button>');
      li.querySelector(".nm").textContent = it.name;
      li.querySelector(".n").textContent = Number(it.n || 0).toLocaleString();
      li.onclick = () => { hot = i; toggle(it.key, "inc"); };
      const x = li.querySelector(".tf-x");
      if (x) x.onclick = (e) => { e.stopPropagation(); hot = i; toggle(it.key, "exc"); };
      ul.appendChild(li);
    });
    ul.scrollTop = top;
    if (scroll) ul.children[hot]?.scrollIntoView({ block: "nearest" });
    mode.classList.toggle("hidden", tf.inc.length < 2);
    for (const b of mode.querySelectorAll("button")) b.classList.toggle("on", (b.dataset.any === "1") === tf.any);
    chips.innerHTML = "";
    if (tf.none) chips.appendChild(chip("태그 없음", "inc", () => toggle("none")));
    for (const id of tf.inc) chips.appendChild(chip(`#${S.tagName[id] ?? id}`, "inc", () => toggle(id, "inc")));
    for (const id of tf.exc) chips.appendChild(chip(`#${S.tagName[id] ?? id}`, "exc", () => toggle(id, "exc")));
    chips.classList.toggle("hidden", !chips.children.length);
    foot.textContent = tagApplying ? "목록 받는 중…" : `목록 ${(S.total ?? 0).toLocaleString()}장`;
    clear.disabled = !text;
  }
  const open = () => {
    if (disabled) return;
    panel.classList.remove("hidden");
    q.value = "";
    hot = 0;
    ul.scrollTop = 0;
    render(true);
    q.focus();
  };
  function close() {
    if (!isOpen()) return;
    panel.classList.add("hidden");
    q.blur();                 // 단축키(↑·↓·Space)가 다시 이미지 쪽으로 가게
  }

  btn.onclick = (e) => {
    e.stopPropagation();
    btn.blur();               // 포커스가 남으면 Space 가 이 단추와 함께 승인까지 누른다 ('새로 고침' 단추와 같다)
    if (isOpen()) close(); else open();
  };
  // 칸 안(줄·−·칩 ×·모두/하나라도·풀기)을 눌러도 포커스는 찾기 칸에 둔다 — 같은 까닭이고, 이어서 글자·↑↓·Enter 를 쓰게
  panel.addEventListener("mousedown", (e) => { if (e.target !== q) e.preventDefault(); });
  q.addEventListener("input", () => { hot = 0; ul.scrollTop = 0; render(true); });
  q.addEventListener("keydown", (e) => {
    if (e.isComposing) return;            // 한글 조합 중의 Enter·화살표는 조합 몫이다
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (shown.length) hot = (hot + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length;
      render(true);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const it = shown[hot] || shown[0];
      if (it) toggle(it.key, e.shiftKey && it.key !== "none" ? "exc" : "inc");
    } else if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      close();
    }
  });
  mode.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b || (b.dataset.any === "1") === S.tagF.any) return;
    S.tagF = { ...S.tagF, any: b.dataset.any === "1" };
    render();
    if (S.tagF.inc.length > 1) applyTagFilter();
  };
  clear.onclick = () => {
    S.tagF = { inc: [], exc: [], any: S.tagF.any, none: false };
    render();
    applyTagFilter();
  };
  // 칸 밖을 누르면 닫는다. 칸 안에서 누른 줄·칩은 다시 그리느라 이미 문서에서 빠졌을 수 있어 target 이 아니라
  // 눌렀을 때의 경로로 본다 — target 으로 보면 줄을 누를 때마다 닫혔다.
  document.addEventListener("click", (e) => { if (!e.composedPath().includes(wrap)) close(); });
  const setDisabled = (d) => {
    disabled = d;
    if (d) close();
    render();
  };
  render();
  return { render, setDisabled, close };
}

/** 태그 조건을 한 줄로 — 단추와 필터 요약이 같이 쓴다. 안 걸렸으면 "". */
function tagFilterText() {
  const tf = S.tagF, nm = (id) => `#${S.tagName[id] ?? id}`;
  if (tf.none) return "태그 없음";
  const out = [];
  if (tf.inc.length) out.push(tf.inc.map(nm).join(", ") + (tf.inc.length > 1 ? (tf.any ? " 중 하나" : " 모두") : ""));
  if (tf.exc.length) out.push(`제외 ${tf.exc.map(nm).join(", ")}`);
  return out.join(" · ");
}

/** 태그 조건이 바뀔 때마다 목록을 다시 받는다. 받는 사이 또 바뀌면 끝난 뒤 마지막 조건으로 한 번 더 받는다 —
 * 두 번 받기가 겹치면 늦게 시작한 쪽이 먼저 끝나 옛 조건의 목록이 남을 수 있다. */
async function applyTagFilter() {
  if (tagApplying) {
    tagApplyAgain = true;
    return;
  }
  tagApplying = true;
  tagFilter?.render();
  try {
    do {
      tagApplyAgain = false;
      await reloadList();
    } while (tagApplyAgain);
  } catch (err) {
    toast(`목록을 받지 못했습니다: ${err.message}`, true);
  } finally {
    tagApplying = false;
    tagFilter?.render();
  }
}

/* ── 분할(train·val·test) ── 보기만 한다. 분할을 바꾸는 것은 labeler.py split 뿐이다. */
async function loadSplits() {
  let data;
  const req = listRequest("loadSplits", "/api/splits");
  try { data = await req; } catch { return; }   // 실패해도 검수는 되어야 한다
  if (await listStale("loadSplits", req)) return;
  S.filterSplit = fillCountFilter($("#filter-split"), S.filterSplit, "분할: 전체",
    data.splits, {}, "미배정", data.none, data.none_key);
}

/* ── 도메인(촬영 형태) ── images.domain, 2026-11-03
 * legacy 는 출처가 없어 CCTV·비CCTV·드론을 사람이 정한다. 필터에 개수를 함께 보여 준다. */
const DOMAIN_NAME = { cctv: "CCTV", noncctv: "비CCTV", drone: "드론" };

/** 도메인 칸(목록 줄·이미지 보기 칸) — 아는 값만 class 에 붙이고 글자는 이스케이프한다. 값은 DB 에서 오고 DB 는 다른 PC·사람에게서
 *  올 수 있다 — 전에는 그대로 innerHTML 에 넣어 `images.domain` 에 든 HTML 이 실행됐다.
 *  empty 를 주면 값이 없을 때도 그 글자로 칸을 그린다(이미지 보기의 '미분류'). */
function domainBadge(d, empty = "") {
  if (!d) return empty ? `<span class="dom">${esc(empty)}</span>` : "";
  const known = Object.prototype.hasOwnProperty.call(DOMAIN_NAME, d);
  return `<span class="dom${known ? ` dom-${d}` : ""}">${esc(known ? DOMAIN_NAME[d] : d)}</span>`;
}

async function loadDomains() {
  let data;
  const req = listRequest("loadDomains", "/api/domains");
  try { data = await req; } catch { return; }   // 실패해도 검수는 되어야 한다
  if (await listStale("loadDomains", req)) return;
  S.filterDomain = fillCountFilter($("#filter-domain"), S.filterDomain, "도메인: 전체",
    data.domains, DOMAIN_NAME, "미분류", data.none, data.none_key);
}

/** 지금 이미지의 도메인 버튼 표시. */
function renderDomainBar() {
  const d = S.cur ? S.cur.domain : null;
  document.querySelectorAll(".domain-bar [data-domain]").forEach((b) => {
    b.classList.toggle("on", b.dataset.domain === d);
    b.disabled = !S.cur;
  });
}

/** 목록에서 그 이미지들의 줄만 다시 그린다(순번은 그대로). 6천 줄을 통째로 다시 그리면 0.1초쯤 걸린다. */
function refreshRows(ids) {
  const want = new Set(ids);
  const byId = new Map(S.images.map((im) => [im.id, im]));
  $("#image-list").querySelectorAll("li.item").forEach((li) => {
    const id = Number(li.dataset.id);
    if (!want.has(id) || !byId.has(id)) return;
    li.replaceWith(itemRow(byId.get(id), Number(li.querySelector(".pos").textContent)));
  });
}

/** 목록 줄의 박스 수를 n 으로, 우선순위(목록의 색)를 uncertainty 로 고친다(그 줄만 — 서버가 저장하며 센 값). 예전에는 저장해도
 *  목록을 다시 받기 전까지 열었을 때의 수가 남았고, 가릴 영역만 바꾼 저장은 서버가 우선순위를 다시 매겨도 색이 그대로였다
 *  (2026-12-07 리뷰). uncertainty 를 안 주면(옛 서버) 색은 그대로 둔다. */
function setRowBoxes(id, n, uncertainty) {
  const row = S.images.find((im) => im.id === id);
  if (!row) return;
  let changed = false;
  if (n !== undefined && row.n_boxes !== n) { row.n_boxes = n; changed = true; }
  if (typeof uncertainty === "number" && row.uncertainty !== uncertainty) { row.uncertainty = uncertainty; changed = true; }
  if (changed) refreshRows([id]);
}

/** 승인·건너뛰기(setStatus)·도메인(Q·W·E)·태그(T)·'새로 고침'(refreshList)는 하나씩만 돈다 — 하나가 도는 동안 들어온
 * 것은 버린다. 겹치면 다음 이미지를 엉뚱하게 고르거나, 화면에 뜨지도 않은 다음 이미지까지 승인했다. */
const navBusy = () => S.statusBusy || S.domainBusy || S.tagBusy || S.listBusy;

/** 도메인을 정하고 다음 이미지로. 이미 그 값이어도 풀지 않는다(다른 키를 누르면 바뀐다).
 *
 * 하나가 끝나기 전에 들어온 누름은 버린다. 키를 꾹 누르면 초당 30번쯤 반복 입력이 들어오는데,
 * 예전에는 그때마다 같은 이미지에 저장·목록 다시 그리기·이미지 받기가 겹쳐 쌓여, 2초 누른 것을
 * 처리하는 데 25초 동안 화면이 멈췄다(6,229줄 '전체' 보기). 이제는 꾹 누르면
 * 처리가 끝나는 대로 한 장씩 넘어간다. */
async function setDomain(domain) {
  if (!S.cur || navBusy()) return;
  S.domainBusy = true;
  try {
    await setDomainNow(domain);
  } finally {
    S.domainBusy = false;
  }
}

async function setDomainNow(domain) {
  if (!S.cur) return;
  const id = S.cur.id;                // 저장을 기다리기 **전에** 붙잡는다 — 그사이 다른 이미지로 가면 그 이미지에 적었다
  if (!(await saveBeforeLeaving())) return;
  if (!S.cur || S.cur.id !== id) return;
  // 이미 그 값이면 그대로 두고 넘어가기만 한다. 예전에는 같은 키를 다시 누르면 미분류로 되돌렸는데,
  // 연달아 누르다 지정이 풀려 버렸다(2026-11-03 사용자 요청으로 뺌).
  if (S.cur.domain === domain) { await advanceFrom(id); return; }
  try {
    await api(`/api/images/${id}/domain`, { method: "POST", body: { domain } });
  } catch (err) {
    toast(`도메인을 저장하지 못했습니다: ${err.message}`, true);
    return;
  }
  if (S.cur && S.cur.id === id) S.cur.domain = domain;
  for (const im of S.images) if (im.id === id) im.domain = domain;
  loadDomains();
  renderDomainBar();
  // 도메인 필터에서 빠져도 목록은 다시 받지 않고 그 줄을 제자리에 둔다(꼬리표만 바꾼다). 예전에는
  // 다시 받아 줄이 빠지면서 목록이 움직였다(2026-11-04 사용자 요청). '↻ 새로 고침'(refreshList)가 걷어 낸다.
  refreshRows([id]);
  await advanceFrom(id);
}

/* ── 태그 ── 2026-11-03
 * 비슷한 이미지끼리 사람이 이름을 붙여 묶는다(같은 카메라·같은 크롭 방식 등). 한 이미지에 여러 개.
 * 라벨이 아니라 학습·변경 이력에는 들어가지 않는다. 오른쪽 목록: 줄을 누르면 T 로 붙일 태그로 고르고,
 * 칸을 누르면 이 이미지에 붙이거나 뗀다. ✎ 이름 바꾸기, × 지우기(이미지는 그대로). */

// T 로 붙일 태그는 다시 열어도 남긴다. 탭(프로젝트)마다 태그 번호가 따로라 주소별로 둔다.
const CUR_TAG_KEY = `curTag:${BASE}`;
function saveCurTag() {
  try { localStorage.setItem(CUR_TAG_KEY, S.curTag == null ? "" : String(S.curTag)); } catch { /* 그만 */ }
}

// 최근에 붙인 태그를 오른쪽 목록의 위로 올린다(2026-12-07 사용자 요청 — 같은 CCTV 를 여러 장 할 때 Japan·day·snow 처럼 떨어진
// 태그를 매번 찾지 않게). 한 이미지에서 붙인 태그가 한 묶음이고, **가장 최근에 태그를 붙인 이미지의 묶음이 맨 위**(그 안은 누른
// 차례), 그 아래로 그 전 이미지들의 묶음이 최근 것부터 이어진다. 칸과 T 로 붙인 것만 적고, 떼기는 차례를 바꾸지 않는다.
// 지운 태그는 loadTags 가 뺀다. S.tagPick = {ids: 위에서부터의 순서, round: ids 의 앞 몇 개가 지금 묶음인가, img: 그 묶음의 이미지 id}.
const TAG_PICK_KEY = `tagPick:${BASE}`;
function loadTagPick() {
  let v = null;
  try { v = JSON.parse(localStorage.getItem(TAG_PICK_KEY) || "null"); } catch { /* 깨졌으면 비운다 */ }
  if (Array.isArray(v)) v = { ids: v };     // 처음 판(처음 붙인 차례만 적던 목록)
  const ids = v && Array.isArray(v.ids) ? [...new Set(v.ids.filter((id) => Number.isInteger(id)))] : [];
  const round = v && Number.isInteger(v.round) ? Math.max(0, Math.min(v.round, ids.length)) : 0;
  S.tagPick = { ids, round, img: v && Number.isInteger(v.img) ? v.img : null };
}
function saveTagPick() {
  try { localStorage.setItem(TAG_PICK_KEY, JSON.stringify(S.tagPick)); } catch { /* 그만 */ }
}
/** 이미지 imageId 에 tagId 를 붙인 뒤의 차례(순수 함수). 다른 이미지면 새 묶음을 맨 위에 시작하고, 지금 묶음에 이미 든 태그는
 *  그 자리에 둔다(떼었다 다시 붙여도). 예) [day, Japan, snow] 에서 다른 이미지에 night → [night, day, Japan, snow]. */
function pickAfter(p, tagId, imageId) {
  const fresh = p.img !== imageId;
  const round = fresh ? 0 : p.round;
  const at = p.ids.indexOf(tagId);
  if (!fresh && at >= 0 && at < round) return p;
  const ids = p.ids.filter((id) => id !== tagId);
  ids.splice(round, 0, tagId);
  return { ids, round: round + 1, img: imageId };
}
/** 남은 태그(alive — id → 이름)만 남긴 차례. 지금 묶음의 길이도 줄인다. */
function pickPrune(p, alive) {
  const keep = (id) => id in alive;
  return { ids: p.ids.filter(keep), round: p.ids.slice(0, p.round).filter(keep).length, img: p.img };
}
function notePickedTag(tagId, imageId) {
  const next = pickAfter(S.tagPick, tagId, imageId);
  if (next === S.tagPick) return;
  S.tagPick = next;
  saveTagPick();
}

/** 오른쪽 태그 목록의 순서: 이 이미지에 붙은 것 → 안 붙은 것. 각 무리 안에서는 차례(pick — S.tagPick.ids)에 든 것이 그 차례대로
 *  먼저, 나머지는 받은 순서(서버의 이름순) 그대로. 예) pick [day, Japan] · 이 이미지에 night·Korea → Korea, night, day, Japan, 나머지. */
function tagOrder(tags, mine, pick) {
  const rank = new Map(pick.map((id, i) => [id, i]));
  const key = (t) => (mine.has(t.id) ? 0 : 1) * (pick.length + 1) + (rank.has(t.id) ? rank.get(t.id) : pick.length);
  return tags.map((t, i) => [key(t), i, t]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2]);
}

async function loadTags() {
  let data;
  const req = listRequest("loadTags", "/api/tags");
  try { data = await req; } catch { return; }   // 실패해도 검수는 되어야 한다
  if (await listStale("loadTags", req)) return;
  S.tags = data.tags;
  S.tagName = Object.fromEntries(data.tags.map((t) => [t.id, t.name]));
  S.tagN = Object.fromEntries(data.tags.map((t) => [t.id, t.n]));
  // 처음 열 때 태그(loadState 가 기다리지 않는다)보다 목록이 먼저 그려졌으면 태그 없이 그려졌다 — 한 번만 다시 그린다
  if (!S.tagsLoaded) {
    S.tagsLoaded = true;
    if (S.images.length) refreshRows(S.images.map((im) => im.id));
  }
  if (S.curTag != null && !(S.curTag in S.tagName)) S.curTag = null;   // 다른 창에서 지웠다
  if (S.tagPick.ids.some((id) => !(id in S.tagName))) {   // 다른 창에서 지웠다
    S.tagPick = pickPrune(S.tagPick, S.tagName);
    saveTagPick();
  }
  S.tagNoneCount = data.none;
  S.tagNoneKey = data.none_key;
  const tf = S.tagF;          // 지운 태그(다른 창에서도)는 태그 조건에서 뺀다
  if ([...tf.inc, ...tf.exc].some((id) => !(id in S.tagName))) {
    S.tagF = { ...tf, inc: tf.inc.filter((id) => id in S.tagName), exc: tf.exc.filter((id) => id in S.tagName) };
  }
  tagFilter?.render();
  renderTagList();
  if (VIEW === "gallery") galleryTagsChanged();   // 이름·개수가 바뀌었을 수 있다 (gallery.js)
}

/** 접힌 태그 칸의 머리에 보일 '이 이미지의 태그' (GPT-6.2 Astra 비평 — 접어 두고도 무엇이 붙었는지 보이게).
 *  좁은 것부터 'day · Korea', 붙은 것이 없으면 '태그 없음', 이미지가 없으면 빈 글. */
function imageTagSummary(cur) {
  if (!cur) return "";
  const ids = cur.tags || [];
  return ids.length ? tagsNarrowFirst(ids).map(tagLabel).join(" · ") : "태그 없음";
}

/** 태그 찾기 칸의 글자를 담은 태그만 (대소문자 무시). 비었으면 전부. */
function tagMatches(t, q) {
  return !q || t.name.toLowerCase().includes(q.trim().toLowerCase());
}

function renderTagList() {
  const ul = $("#tag-list");
  ul.innerHTML = "";
  $("#tag-count").textContent = S.tags.length ? `${S.tags.length}개` : "";
  $("#tag-cur").textContent = S.curTag != null && S.tagName[S.curTag] ? `→ #${S.tagName[S.curTag]}` : "";
  const mine = new Set(S.cur ? S.cur.tags || [] : []);
  $("#img-tags").textContent = S.cur && mine.size
    ? tagsNarrowFirst([...mine]).map((t) => `#${tagLabel(t)}`).join(" ") : "";
  const here = $("#tag-here");     // 접힌 태그 칸의 머리
  if (here) here.textContent = here.title = imageTagSummary(S.cur);
  if (!S.tags.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "태그가 없습니다 — 제목 옆의 + 로 만드세요";
    ul.appendChild(li);
    return;
  }
  const q = $("#tag-q").value;
  for (const t of tagOrder(S.tags, mine, S.tagPick.ids)) {
    if (!tagMatches(t, q)) continue;
    const li = document.createElement("li");
    li.className = t.id === S.curTag ? "active" : "";
    li.title = `${t.name} — 붙은 이미지 ${t.n.toLocaleString()}장\n줄을 누르면 T 로 붙일 태그로 고릅니다. 칸은 이 이미지에 붙이기/떼기.`;
    li.innerHTML =
      `<input type="checkbox" title="이 이미지에 붙이기/떼기"${mine.has(t.id) ? " checked" : ""}${S.cur ? "" : " disabled"}>` +
      `<span class="nm"></span><span class="cnt">${t.n.toLocaleString()}</span>` +
      `<button class="linkbtn ed" title="이름 바꾸기">✎</button>` +
      `<button class="linkbtn del" title="태그 지우기 (이미지는 그대로)">×</button>`;
    li.querySelector(".nm").textContent = t.name;
    const box = li.querySelector("input");
    box.onclick = (e) => e.stopPropagation();
    box.onchange = () => { box.blur(); toggleImageTag(t.id, box.checked); };
    li.querySelector(".ed").onclick = (e) => { e.stopPropagation(); renameTag(t); };
    li.querySelector(".del").onclick = (e) => { e.stopPropagation(); deleteTag(t); };
    li.onclick = () => {
      S.curTag = S.curTag === t.id ? null : t.id;
      saveCurTag();
      renderTagList();
    };
    ul.appendChild(li);
  }
}

/** 붙이거나 뗀 결과를 화면에 반영한다(목록 줄·지금 이미지·개수). */
function applyTagChange(tagId, on, ids) {
  const hit = new Set(ids);
  const upd = (im) => {
    const cur = new Set(im.tags || []);
    if (on) cur.add(tagId); else cur.delete(tagId);
    im.tags = [...cur].sort((a, b) => a - b);
  };
  if (S.cur && hit.has(S.cur.id)) upd(S.cur);
  for (const im of S.images) if (hit.has(im.id)) upd(im);
  loadTags();               // 개수
}

/** 목록(펼친 묶음)에서 그 태그가 붙은 이미지 id. */
function taggedIds(tagId) {
  return S.images.filter((im) => (im.tags || []).includes(tagId)).map((im) => im.id);
}

/** 오른쪽 칸으로 이 이미지에 붙이거나 뗀다. 목록은 다시 받지 않는다(필터에서 빠져도 그 자리에 둔다). */
async function toggleImageTag(tagId, on) {
  if (!S.cur) return;
  const id = S.cur.id;
  try {
    await api(`/api/images/${id}/tags`, { method: "POST", body: { tag_id: tagId, on } });
  } catch (err) {
    toast(`태그를 저장하지 못했습니다: ${err.message}`, true);
    loadTags();
    return;
  }
  if (on) notePickedTag(tagId, id);
  applyTagChange(tagId, on, [id]);
  refreshRows([id]);
}

/** T: 고른 태그를 이 이미지에 붙이고 다음으로. 이미 붙어 있으면 넘어가기만 한다(떼지 않는다 —
 * Q·W·E 와 같다). 꾹 누르면 하나씩 처리한다(setDomain 참고). */
async function tagAndNext() {
  if (!S.cur || navBusy()) return;
  if (S.curTag == null) { toast("오른쪽 태그 목록에서 붙일 태그를 먼저 누르세요 (없으면 만드세요)", true); return; }
  S.tagBusy = true;
  try {
    const id = S.cur.id, tagId = S.curTag;     // 저장을 기다리기 전에 붙잡는다(setDomainNow 와 같은 이유)
    if (!(await saveBeforeLeaving())) return;
    if (!S.cur || S.cur.id !== id) return;
    if (!(S.cur.tags || []).includes(tagId)) {
      try {
        await api(`/api/images/${id}/tags`, { method: "POST", body: { tag_id: tagId, on: true } });
      } catch (err) {
        toast(`태그를 저장하지 못했습니다: ${err.message}`, true);
        loadTags();
        return;
      }
      notePickedTag(tagId, id);
      applyTagChange(tagId, true, [id]);
      // '태그 없음' 등 필터에서 빠져도 그 줄은 제자리에 둔다 — 다시 받으면 목록이 움직였다
      // (2026-11-04 사용자 요청). '↻ 새로 고침'(refreshList)가 걷어 낸다.
      refreshRows([id]);
    }
    await advanceFrom(id);
  } finally {
    S.tagBusy = false;
  }
}

/** input = 이름을 넣은 칸 (라벨링 오른쪽 #new-tag, 이미지 보기 #gs-new-tag). */
async function createTag(input = $("#new-tag")) {
  const name = input.value.trim();
  if (!name) { input.focus(); return; }
  let res;
  try {
    res = await api("/api/tags", { method: "POST", body: { name } });
  } catch (err) {
    toast(err.message, true);
    return;
  }
  input.value = "";
  input.blur();
  S.curTag = res.id;      // 만든 태그를 바로 T 로 붙일 수 있게
  saveCurTag();
  await loadTags();
  toast(`태그 '${name}' 를 만들었습니다 — T 로 붙입니다`);
  return true;
}

async function renameTag(t) {
  const name = prompt(`'${t.name}' 의 새 이름`, t.name);
  if (name == null || name.trim() === t.name) return;
  try {
    await api(`/api/tags/${t.id}`, { method: "PUT", body: { name } });
  } catch (err) {
    toast(err.message, true);
    return;
  }
  await loadTags();
  // 그 태그가 붙은 줄만 고친다. 예전에는 목록을 통째로 다시 그려, '전체' 에서 지금 줄을 놓쳤다.
  refreshRows(taggedIds(t.id));
}

async function deleteTag(t) {
  if (!confirm(`태그 '${t.name}' 를 지웁니다. 붙어 있던 이미지 ${t.n.toLocaleString()}장에서도 떨어집니다`
    + " (이미지·라벨은 그대로입니다). 되돌릴 수 없습니다. 지울까요?")) return;
  try {
    await api(`/api/tags/${t.id}`, { method: "DELETE" });
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const hit = taggedIds(t.id);
  const drop = (im) => { if (im.tags) im.tags = im.tags.filter((x) => x !== t.id); };
  if (S.cur) drop(S.cur);
  S.images.forEach(drop);
  const filtered = S.tagF.inc.includes(t.id) || S.tagF.exc.includes(t.id);
  await loadTags();       // 지운 태그는 태그 조건에서도 빠진다
  // 그 태그로 거르던(넣거나 빼던) 중이면 다시 받되 지금 줄은 화면의 같은 높이에 둔다. 아니면 그 줄만 고친다.
  if (filtered) await keepCurrentRow(() => loadImageList());
  else refreshRows(hit);
}

/* ───────────────────── 가릴 영역 템플릿 (사용자 요청) ─────────────────────
 * 고정 카메라 화면처럼 같은 자리를 여러 장에 덮을 때, 한 장에 그린 영역을 이름(예: 카메라A_1)으로 남겨 두고 다른 이미지에
 * 더한다. 적용하면 그 이미지의 영역으로 **복사**된다 — 템플릿을 고치거나 지워도 이미 적용한 이미지는 그대로다. 여기의
 * '적용' 은 지금 이미지에 영역을 더하고 평소처럼 자동 저장한다(Ctrl+Z 로 되돌림). 같은 좌표의 영역은 다시 더하지 않는다
 * (서버 masks.merge 와 같은 규칙). 여러 장에는 이미지 보기의 '가릴 영역 템플릿'(gallery.js — 일괄 수정 묶음이라 변경
 * 기록에서 묶음째 되돌린다). */

/** 서버의 꼴(maskToWire) 두 영역이 '같은 자리' 인가 — 사각형끼리는 네 좌표가 모두 MASK_SAME 안, 다각형끼리는 꼭짓점 수가
 *  같고 순서대로 모든 좌표가 MASK_SAME 안, 사각형과 다각형은 늘 다르다. 서버 masks.same_rect·SAME 과 같은 식이다
 *  — 고치면 둘 다 (tests/test_js_parity.py 가 대조한다). 화면은 사각형을 {cx, cy, w, h} 로 들었다 xyxy 로 되돌려 끝자리가 달라진다.
 *  2026-11-12 까지는 소수 7자리로 반올림한 키를 견줬는데, 픽셀에 딱 맞춘 좌표(2560·1280 폭)가 반올림 경계에 자주 걸려 그
 *  잡음만으로 같은 자리를 못 알아봤다(같은 템플릿을 두 번 더하면 겹쳐 들어갔다) — 이유·수치는 masks.py 의 SAME. */
const MASK_SAME = 7.5e-8;
/** 서버의 영역 목록(wire 꼴)과 화면의 영역이 같은가 — 차례까지, 자리는 sameRect 의 허용치로. 없으면 빈 목록. */
function sameMasks(wire, masks) {
  const a = wire || [], b = masks || [];
  return a.length === b.length && a.every((w, i) => sameRect(w, maskToWire(b[i])));
}

function sameRect(a, b) {
  const pa = Array.isArray(a[0]), pb = Array.isArray(b[0]);
  if (pa !== pb) return false;
  if (pa) {
    return a.length === b.length
      && a.every((p, i) => Math.abs(p[0] - b[i][0]) <= MASK_SAME && Math.abs(p[1] - b[i][1]) <= MASK_SAME);
  }
  return a.every((v, i) => Math.abs(v - b[i]) <= MASK_SAME);
}

async function loadMaskTemplates() {
  let data;
  try { data = await api("/api/mask-templates"); } catch { return; }      // 실패해도 검수는 되어야 한다
  S.mtpls = data.templates || [];
  renderMaskTemplates();
  if (typeof renderGalleryMtpl === "function") renderGalleryMtpl();
}

/** 적용 직전에 목록을 다시 받아 그 템플릿의 지금 내용을 돌려준다(지워졌으면 null) — 다른 창에서 바꾸거나 지운 것을
 *  이 화면에 남은 옛 영역으로 넣지 않게. 목록을 못 받으면 가진 것으로 한다. */
async function freshMaskTemplate(id) {
  await loadMaskTemplates();
  return S.mtpls.find((t) => t.id === id) || null;
}

/** 오른쪽 '가릴 영역 템플릿' 칸. 이미지를 열 때도 다시 그린다. */
function renderMaskTemplates() {
  const ul = $("#mtpl-list");
  if (!ul) return;
  // 줄을 다시 그리면 그 줄의 mouseleave 가 오지 않으니 미리 보기를 끈다. 이미지를 여는 중(사진이 뜨기 전)에는 그리지 않는다
  if (S.tplGhost) {
    S.tplGhost = null;
    if (S.cur && S.imgId === S.cur.id) draw();
  }
  ul.innerHTML = "";
  $("#mtpl-count").textContent = S.mtpls.length ? `${S.mtpls.length}개` : "";
  if (!S.mtpls.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "템플릿이 없습니다 — M 으로 영역을 그린 뒤 아래에 이름을 넣어 저장하세요";
    ul.appendChild(li);
    return;
  }
  for (const t of S.mtpls) {
    const li = document.createElement("li");
    li.innerHTML = '<span class="nm"></span><span class="cnt"></span>'
      + '<button class="btn btn-sm ap">적용</button>'
      + '<button class="linkbtn ed" title="이름 바꾸기">✎</button>'
      + '<button class="linkbtn del" title="템플릿 지우기 (이미 적용한 이미지의 영역은 그대로)">×</button>';
    li.querySelector(".nm").textContent = t.name;
    li.querySelector(".cnt").textContent = `${t.rects.length}개` + (t.width ? ` · ${t.width}×${t.height}` : "");
    li.title = `${t.name} — 가릴 영역 ${t.rects.length}개`
      + (t.width ? `, ${t.width}×${t.height} 그림에서 만듦` : "") + (t.camera ? ` (카메라 ${t.camera})` : "")
      + "\n마우스를 올리면 덮을 자리를 노란 점선으로 미리 봅니다. '적용' 은 이 이미지에 더합니다"
      + "(이미 같은 자리에 있는 영역은 건너뜀, Ctrl+Z 로 되돌리기). 여러 장에는 이미지 보기에서 적용합니다.";
    const ap = li.querySelector(".ap");
    ap.title = "이 이미지에 이 템플릿의 가릴 영역을 더합니다";
    ap.onclick = async (e) => {
      e.stopPropagation();
      e.currentTarget.blur();
      const id = S.cur && S.cur.id;
      const now = await freshMaskTemplate(t.id);
      if (!S.cur || S.cur.id !== id) return;            // 받는 사이 다른 이미지로 넘어갔다
      if (!now) { toast(`템플릿 '${t.name}' 은 지워졌습니다 (다른 창에서 지웠을 수 있습니다)`, true); return; }
      applyMaskTemplate(now);
    };
    li.querySelector(".ed").onclick = (e) => { e.stopPropagation(); renameMaskTemplate(t); };
    li.querySelector(".del").onclick = (e) => { e.stopPropagation(); deleteMaskTemplate(t); };
    li.onmouseenter = () => { if (S.cur && S.imgId === S.cur.id) { S.tplGhost = t.rects.map(maskFromWire); draw(); } };
    li.onmouseleave = () => { if (S.tplGhost) { S.tplGhost = null; draw(); } };
    ul.appendChild(li);
  }
}

/** 템플릿 t 의 영역을 지금 이미지에 더한다 — 평소 편집처럼 되돌리기에 쌓고 자동 저장한다. */
function applyMaskTemplate(t) {
  if (!S.cur || S.imgId !== S.cur.id) { toast("이미지가 뜬 뒤에 적용하세요"); return; }
  if (t.width && t.height && S.cur.width && S.cur.height) {
    const want = t.width / t.height;
    if (Math.abs(S.cur.width / S.cur.height - want) > 0.01 * want
        && !confirm(`템플릿 '${t.name}' 은 ${t.width}×${t.height} 그림에서 만들었는데 이 이미지는 `
          + `${S.cur.width}×${S.cur.height} 라 가로·세로 비율이 다릅니다 — 영역이 늘어나거나 줄어든 자리에 덮입니다.\n`
          + "그래도 더할까요?")) return;
  }
  // 다각형이 든 템플릿은 다각형을 모르는 옛 서버로 보내지 않는다 — 바깥 사각형으로 바뀐다(polyStart 와 같은 뜻)
  if (!S.maskPoly && t.rects.some((r) => Array.isArray(r[0]))) {
    toast("이 템플릿에는 다각형이 있는데 이 검수 서버는 다각형을 모릅니다 — 서버를 다시 켠 뒤 적용하세요", true);
    return;
  }
  const have = S.masks.map(maskToWire);
  const add = [];
  for (const r of t.rects) {
    if (have.some((h) => sameRect(h, r))) continue;
    have.push(r);
    add.push(maskFromWire(r));
  }
  if (!add.length) { toast(`'${t.name}' 의 영역이 이미 모두 들어 있습니다`); return; }
  if (S.masks.length + add.length > MASK_MAX) {
    toast(`가릴 영역은 한 장에 ${MASK_MAX}개까지입니다 (지금 ${S.masks.length}개 + 더할 ${add.length}개)`, true);
    return;
  }
  pushUndo();
  S.masks.push(...add);
  S.masksTouched = true;
  S.msel = -1;
  markDirty();
  refresh();
  toast(`'${t.name}' — 가릴 영역 ${add.length}개를 더했습니다 (Ctrl+Z 로 되돌리기)`);
}

/** 지금 이미지의 영역을 #mtpl-name 의 이름으로 남긴다. 같은 이름이 있으면 바꿀지 묻는다. */
async function saveMaskTemplate() {
  const input = $("#mtpl-name");
  const name = input.value.trim();
  if (!S.cur || S.imgId !== S.cur.id) { toast("이미지가 뜬 뒤에 저장하세요"); return; }
  if (!S.masks.length) { toast("이 이미지에 가릴 영역이 없습니다 — M 으로 먼저 그리세요", true); return; }
  if (!name) { input.focus(); toast("템플릿 이름을 넣으세요 (예: 카메라A_1)"); return; }
  const body = {
    name, width: S.cur.width, height: S.cur.height, image_id: S.cur.id,
    masks: S.masks.map(maskToBody),
  };
  let res;
  try {
    res = await api("/api/mask-templates", { method: "POST", body });
  } catch (err) {
    if (err.status !== 409) { toast(err.message, true); return; }
    if (!confirm(`템플릿 '${name}' 이 이미 있습니다. 이 이미지의 가릴 영역 ${body.masks.length}개로 바꿀까요?\n`
      + "이미 적용한 이미지의 영역은 그대로 남고, 바꾼 뒤에는 '빼기' 로 옛 영역을 찾지 못합니다 — 옛 영역을 걷어 내려면 "
      + "취소하고 이미지 보기에서 먼저 '빼기' 를 하세요(또는 다른 이름으로 저장).")) return;
    try {
      res = await api("/api/mask-templates", { method: "POST", body: { ...body, overwrite: true } });
    } catch (err2) {
      toast(err2.message, true);
      return;
    }
  }
  input.value = "";
  input.blur();
  await loadMaskTemplates();
  toast(`템플릿 '${name}' ${res.replaced ? "바꿈" : "저장"} — 가릴 영역 ${body.masks.length}개`);
}

async function renameMaskTemplate(t) {
  const name = prompt(`템플릿 '${t.name}' 의 새 이름`, t.name);
  if (name == null || name.trim() === t.name) return;
  try {
    await api(`/api/mask-templates/${t.id}`, { method: "PUT", body: { name } });
  } catch (err) {
    toast(err.message, true);
    if (err.status === 404) loadMaskTemplates();        // 다른 창에서 지웠다 — 줄을 걷는다
    return;
  }
  await loadMaskTemplates();
}

async function deleteMaskTemplate(t) {
  if (!confirm(`템플릿 '${t.name}' 을 지웁니다. 이미 적용한 이미지의 가릴 영역은 그대로입니다. 되돌릴 수 없습니다. 지울까요?`)) return;
  try {
    await api(`/api/mask-templates/${t.id}`, { method: "DELETE" });
  } catch (err) {
    toast(err.message, true);
    if (err.status === 404) loadMaskTemplates();
    return;
  }
  await loadMaskTemplates();
}

const CAM_PLACE_MAX = 40;     // 카메라를 고르는 칸에 적는 장소의 글자 수 — 넘으면 가운데를 줄인다(전체는 title)

/** 카메라를 고르는 칸에 적을 이름 — `키 · 장소 (꼬리)`. 라벨링의 카메라 필터·이미지 보기의 '옮기기'(꼬리 = 이미지 수)와 영상
 *  캡처의 카메라 칸들(꼬리 = 종류·고정 분할·시간대)이 함께 쓴다 (11-17 — 키가 번호뿐이라 키만으로는 어느 카메라인지 알 수
 *  없다. 전에는 세 곳이 따로 이었다). 장소는 이 PC 의 cameras.yaml 에만 있는 글이라 화면에만 쓴다. 긴 장소는 **가운데**를
 *  줄인다 — 고르는 칸의 펼친 목록은 가장 긴 줄만큼 넓어지고, 자동 카메라의 '모름 — 영상 <이름>' 은 구별되는 곳이 이름
 *  끝이라 앞만 남기면 같은 앞머리의 영상들이 똑같이 보인다. */
function camLabel(cam, tail) {
  const place = String(cam.place || "").trim();
  const head = Math.floor((CAM_PLACE_MAX - 1) / 2);
  const short = place.length > CAM_PLACE_MAX ? `${place.slice(0, head)}…${place.slice(head + 1 - CAM_PLACE_MAX)}` : place;
  return cam.key + (short ? ` · ${short}` : "") + (tail != null && tail !== "" ? ` (${tail})` : "");
}

/** 카메라 찾기 칸(영상 캡처 `#cap-cam-search`·작업 배치 이미지 넣기 `#wk-up-cam-search`, 2026-12-07 사용자 요청 — 카메라가 250개를
 *  넘어 고르기 칸만으로는 찾기 힘들었다)의 글에 맞는 카메라 — 띄어 쓴 낱말이 모두 키·장소·종류 어딘가에 든 것. 대소문자·전각은
 *  가리지 않는다(NFKC). 빈 글이면 전부, 순서는 그대로. */
function camMatches(cams, q) {
  const norm = (s) => String(s ?? "").normalize("NFKC").toLowerCase();
  const words = norm(q).split(/\s+/).filter(Boolean);
  if (!words.length) return cams;
  return cams.filter((cam) => {
    const hay = norm(`${cam.key} ${cam.place ?? ""} ${cam.kind ?? ""}`);
    return words.every((w) => hay.includes(w));
  });
}

/* ── 새로 쓸 카메라 키 ── 영상 캡처의 '＋ 새로'·'고치기…'(키 바꾸기)와 작업 배치의 이미지 넣기(새 카메라)가 함께
 * 쓴다. 서버 provenance.key_problem 과 같은 규칙이다(tests/test_js_work.py 가 견준다 — 고치면 둘 다). 서버가 다시 본다. */
const CAM_KEY_RE = /^[a-z0-9][a-z0-9-]*$/;
const CAM_AIHUB_RE = /^ah-\d{4,}$/;      // AI Hub 그림의 카메라 — tools/import_aihub_pm.py 의 KEY_RE 꼴만(겹침 점검·train 고정이 그 꼴만 본다)

/** 새로 쓸 키의 문제(화면에 적을 글), 없으면 "". cams 는 등록된 카메라 [{key}], except 는 그 가운데 빼고 볼 키(고치는 카메라). */
function camKeyProblem(key, cams = [], except = null) {
  if (!CAM_KEY_RE.test(key)) return "영문 소문자·숫자·'-' 만, 첫 글자는 영문·숫자";
  if (key.startsWith("ah-") && !CAM_AIHUB_RE.test(key)) return "'ah-' 는 AI Hub 그림의 카메라 자리 — ah-0101 처럼 'ah-' 뒤에 숫자 네 자리 이상";
  if (cams.some((c) => c.key === key && c.key !== except)) return "이미 등록된 키입니다";
  return "";
}

/** 등록된 카메라에 없는 새 계열(끝 번호를 뗀 앞머리)이면 그 앞머리, 아니면 null — 지명이 드러나지 않는지 한 번 더 묻는다. */
function camNewSeries(key, cams = []) {
  const prefix = key.replace(/\d+$/, "");
  return cams.some((c) => c.key.replace(/\d+$/, "") === prefix) ? null : (prefix || key);
}

/* ── 카메라(출처) 필터 ── docs/provenance.md
 * 카메라가 붙은 이미지가 하나도 없으면(legacy 뿐이면) 숨긴다. 고른 카메라가 사라지면 '전체' 로. */
async function loadCameras() {
  let data;
  const req = listRequest("loadCameras", "/api/cameras");
  try { data = await req; } catch { return; }   // 실패해도 검수는 되어야 한다
  if (await listStale("loadCameras", req)) return;
  const sel = $("#filter-camera");
  const keep = S.filterCamera;
  sel.innerHTML = "";
  const add = (value, text, title = "") => {
    const o = document.createElement("option");
    o.value = value; o.textContent = text; o.title = title;
    sel.appendChild(o);
  };
  add("", "카메라: 전체");
  for (const c of data.cameras) {
    add(c.key, camLabel({ key: c.key, place: c.place || "(등록 파일에 없음)" }, c.n),
        [c.place, c.kind, c.mount, c.split && `split 고정 ${c.split}`].filter(Boolean).join(" · "));
  }
  if (data.cameras.length) add(data.none_key, `출처 없음 (${data.no_camera})`);
  $("#camera-filter").classList.toggle("hidden", !data.cameras.length);
  sel.title = data.error ? `카메라 등록 파일 오류: ${data.error}` : "카메라(출처)로 거릅니다. 상태·클래스 필터와 함께 걸립니다.";
  S.filterCamera = [...sel.options].some((o) => o.value === keep) ? keep : "";
  sel.value = S.filterCamera;
  sel.classList.toggle("on", !!S.filterCamera);
  S.camReg = data.registered || [];     // 등록된 카메라 전부(이미지가 없는 것도) — 이미지 보기의 '카메라 옮기기' (gallery.js)
  if (typeof renderGalleryCam === "function") renderGalleryCam();
}

/* ── 작업 배치 (2026-11-23 사용자 요청 — 서버 workbatch.py, '작업 배치' 보기는 work.js) ──
 * 한 번에 넣은 묶음(영상 캡처의 넣기·이미지 넣기·폴더 스캔)이 '작업 N' 이다. 여기에는 라벨링과 맞닿는 것만 둔다:
 * 목록 필터(S.filterWork — 다른 필터처럼 noFilters·filterState·setFilters 에 든다), 목록 위의 머리줄(renderWorkBar),
 * 그리고 승인이 어느 상태로 가는가(approveTarget). 배치 목록(S.works)은 loadState 마다 다시 받는다. */

/** 배치의 한 줄 이름 — '작업 7 · 이름' (이름이 없으면 종류: 영상 캡처·이미지 올리기·폴더 스캔). */
function workLabel(b) {
  return `작업 ${b.id} · ${b.name || b.kind_name || b.kind}`;
}

/** 배치에 남은 할 일(미라벨·검수 대기·검수 끝) 장수 — 0 이면 끝난 배치다(전부 승인·건너뜀·휴지통). */
function workTodo(b) {
  const c = b.counts || {};
  return (c.unlabeled || 0) + (c.pending || 0) + (c.reviewed || 0);
}

/** 승인(Space·Enter·승인 단추)이 이 이미지를 어느 상태로 보내는가 (2026-11-23 사용자 결정).
 *  '모아서 한꺼번에'(hold)인 작업 배치의 이미지는 먼저 '검수 끝'(reviewed)으로 — 데이터셋(approved)에는 배치의 '데이터셋에
 *  추가' 가 한꺼번에 올리거나, 이미 검수 끝인 장에서 한 번 더 승인하면 그 장만 올라간다. 그 밖(배치 없음·'바로 추가' 배치)은
 *  지금까지처럼 곧바로 approved 다. **이미 승인된 장은 어느 배치에서든 approved 그대로다** — 승인된 장에서 Space 를 눌러
 *  넘기는 것이 그 장을 데이터셋에서 빼면 안 된다. */
function approveTarget(cur) {
  const hold = !!(cur && cur.work && cur.work.hold);
  return hold && cur.status !== "reviewed" && cur.status !== "approved" ? "reviewed" : "approved";
}

/** 승인 단추의 글 — approveTarget 과 같은 판단이라 Space 가 무엇을 할지 늘 보인다. */
function approveText(cur) {
  if (approveTarget(cur) === "reviewed") return "검수 끝 후 다음";
  return cur && cur.status === "reviewed" ? "데이터셋에 추가 후 다음" : "승인 후 다음";
}

async function loadWorks() {
  let data;
  const req = listRequest("loadWorks", "/api/work-batches");
  try { data = await req; } catch { return; }   // 실패해도 검수는 되어야 한다
  if (await listStale("loadWorks", req)) return;
  S.works = data.batches || [];
  S.workNone = data.unbatched || null;
  S.workNoneKey = data.none_key || "__none__";
  const shown = S.works.filter((b) => b.total > 0);
  const sel = $("#filter-work");
  const keep = S.filterWork;
  sel.innerHTML = "";
  const add = (value, text, title = "") => {
    const o = document.createElement("option");
    o.value = value; o.textContent = text; o.title = title;
    sel.appendChild(o);
  };
  add("", "작업 배치: 전체");
  for (const b of shown) {
    const live = b.total - (b.counts.trashed || 0);
    add(String(b.id), `${workLabel(b)} (${live})`, [b.kind_name, b.note, b.hold ? "모아서 한꺼번에" : "바로 추가"].filter(Boolean).join(" · "));
  }
  if (shown.length) add(S.workNoneKey, `배치 없음 (${(S.workNone?.total ?? 0) - (S.workNone?.trashed ?? 0)})`);
  $("#work-filter").classList.toggle("hidden", !shown.length);
  // 고른 배치가 없어졌으면(이미지가 전부 비워졌다) 필터를 풀되 목록은 건드리지 않는다 — 다음에 받을 때 전체가 된다
  S.filterWork = [...sel.options].some((o) => o.value === keep) ? keep : "";
  sel.value = S.filterWork;
  sel.classList.toggle("on", !!S.filterWork);
  // 지금 이미지의 배치가 그새 바뀌었으면('모아서' 를 켜고 껐다 — 다른 창·작업 배치 보기) 승인 단추도 따라가게
  if (S.cur && S.cur.work) {
    const b = S.works.find((x) => x.id === S.cur.work.id);
    if (b && (b.hold !== S.cur.work.hold || b.name !== S.cur.work.name)) {
      S.cur.work = { ...S.cur.work, hold: b.hold, name: b.name };
      renderStatusButtons();
    }
  }
  renderWorkBar();
  renderFilterSummary();
  renderEmptyHint();     // 빈 화면이 배치 이름·'다 끝냈습니다' 를 적는다 — 목록보다 늦게 올 수 있다
  if (VIEW === "work" && typeof workRender === "function") workRender();
}

/** 목록 위 머리줄 — 지금 목록이 작업 배치 하나로 걸러져 있을 때만. 남은 장수와 '검수 끝' 을 한꺼번에 넣는 단추. */
function renderWorkBar() {
  const bar = $("#work-bar");
  const b = S.filterWork ? S.works.find((x) => String(x.id) === S.filterWork) : null;
  bar.classList.toggle("hidden", !b);
  renderWorkProgress(b);                 // 캔버스 위 진행 줄 — 배치 필터를 풀면 같이 숨는다
  if (!b) return;
  const c = b.counts;
  $("#work-bar-name").textContent = workLabel(b);
  $("#work-bar-name").title = [b.kind_name, b.note].filter(Boolean).join(" · ");
  const parts = [["unlabeled", "미라벨"], ["pending", "검수 대기"], ["reviewed", "검수 끝"], ["approved", "승인됨"],
                 ["skipped", "건너뜀"]].filter(([k]) => c[k]).map(([k, t]) => `${t} ${c[k]}`);
  $("#work-bar-sub").textContent = (parts.join(" · ") || "이미지 없음")
    + (b.hold ? " — 모아서 한꺼번에 추가" : "");
  const add = $("#work-bar-add");
  add.classList.toggle("hidden", !c.reviewed);
  add.textContent = `검수 끝 ${c.reviewed}장 데이터셋에 추가`;
  add.title = "이 배치에서 '검수 끝' 인 이미지를 전부 승인(데이터셋)으로 올립니다 — 검수 대기·미라벨은 그대로 둡니다. 한 번 묻습니다";
}

/** 작업 배치의 검수 진행 {text, pct, left, live} (2026-12-13 UI 리뷰 P2-4 — 사용자 '작업 진행률 줄'). 휴지통은 세지 않고, 남은 것은 아직
 *  사람이 안 본 미라벨·검수 대기다(검수 끝은 본 것 — '데이터셋에 추가' 를 기다린다고 따로 적는다). 퍼센트는 내림(남은 장이 있는데
 *  100% 로 보이지 않게). 배치 이름은 사람이 적으니 부르는 쪽이 글자로만 넣는다. */
function workProgress(b) {
  const c = b.counts || {};
  const live = ["unlabeled", "pending", "reviewed", "approved", "skipped"].reduce((n, k) => n + (Number(c[k]) || 0), 0);
  const left = (Number(c.unlabeled) || 0) + (Number(c.pending) || 0);
  const pct = live ? Math.floor(((live - left) * 100) / live) : 0;
  if (!live) return { text: `${workLabel(b)} · 이미지 없음`, pct: 0, left: 0, live: 0 };
  return {
    text: `${workLabel(b)} · 진행 ${pct}% · ${(live - left).toLocaleString()}/${live.toLocaleString()}장 · `
      + (left ? `남은 ${left.toLocaleString()}장` : "다 봤습니다")
      + (c.reviewed ? ` · 검수 끝 ${c.reviewed.toLocaleString()}장 추가 대기` : ""),
    pct, left, live,
  };
}

/** 캔버스 왼쪽 위의 진행 줄 — 목록이 작업 배치 하나로 걸러져 있을 때만(b). 왼쪽 목록 위의 배치 줄(renderWorkBar)과 같은 장수이고,
 *  가운데에 두어 집중 모드에서도 보인다. 입력을 막지 않는다(style.css .work-progress). */
function renderWorkProgress(b) {
  const el = $("#work-progress");
  if (!el) return;
  el.classList.toggle("hidden", !b);
  if (!b) return;
  const p = workProgress(b);
  el.querySelector(".wp-text").textContent = p.text;
  el.querySelector(".wp-bar > i").style.width = `${p.pct}%`;
  el.classList.toggle("done", !p.left && p.live > 0);
}

/* ── 클래스 필터 ──────────────────────────────────────
 * 고른 클래스를 **전부** 가진 이미지만 남긴다(교집합). '박스 없음' 은 그 반대쪽이라
 * 같이 고를 수 없게 했다 — 교집합이 언제나 비기 때문이다. */
function cfLabel() {
  if (S.filterEmpty) return "클래스: 박스 없음";
  if (!S.filterClasses.size) return "클래스: 전체";
  const names = [...S.filterClasses].sort((a, b) => a - b).map((i) => S.classes[i] ?? `cls_${i}`);
  return `클래스: ${names.join(" + ")}`;
}

/** 버튼 글자와 체크 상태만 손본다. 패널 DOM 은 건드리지 않는다 — 고를 때마다 다시 그리면
 *  방금 누른 체크박스가 교체돼 연속으로 고르기 어렵다 (2026-09-21 에 겪음). */
function syncClassFilter() {
  const active = S.filterEmpty || S.filterClasses.size > 0;
  const btn = $("#cf-toggle");
  btn.textContent = cfLabel();
  btn.classList.toggle("on", active);
  $("#cf-clear").classList.toggle("hidden", !active);
  $("#cf-panel").querySelectorAll("input[type=checkbox]").forEach((cb) => {
    const i = cb.dataset.cls;
    if (i === undefined) cb.checked = S.filterEmpty;         // '박스 없음'
    else {
      cb.checked = S.filterClasses.has(Number(i));
      cb.disabled = S.filterEmpty;                            // 둘은 함께 못 쓴다
    }
  });
}

function renderClassFilter() {
  const panel = $("#cf-panel");
  panel.innerHTML = "";
  S.classes.forEach((name, i) => {
    const row = document.createElement("label");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.dataset.cls = String(i);
    cb.checked = S.filterClasses.has(i);
    cb.disabled = S.filterEmpty;
    cb.onchange = () => {
      cb.blur();      // 포커스가 남으면 Space 가 승인 대신 이 칸을 다시 눌러 필터를 바꾼다
      cb.checked ? S.filterClasses.add(i) : S.filterClasses.delete(i);
      syncClassFilter();
      reloadList();
    };
    const n = document.createElement("span");
    n.className = "n";
    // 필터는 DB 의 박스로 고른다(가려진 박스만 있는 장도 나온다) — 그래서 이 수는 클래스 칸의 '전체' 와 달리 가려진 박스도 센다
    // (가려진 박스만 남은 클래스가 0 으로 보이는데 고르면 장이 나왔다)
    const info = S.classBoxes[i] || {};
    n.textContent = ((info.total ?? 0) + (info.masked ?? 0)).toLocaleString();
    if (info.masked) n.title = `가릴 영역에 가려진 박스 ${info.masked.toLocaleString()}개 포함`;
    row.append(cb, document.createTextNode(name), n);
    panel.appendChild(row);
  });

  const sep = document.createElement("div");
  sep.className = "sep";
  panel.appendChild(sep);

  const row = document.createElement("label");
  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = S.filterEmpty;
  cb.onchange = () => {
    cb.blur();        // 위와 같다
    S.filterEmpty = cb.checked;
    if (S.filterEmpty) S.filterClasses.clear();   // 둘은 함께 쓸 수 없다
    syncClassFilter();
    reloadList();
  };
  row.append(cb, document.createTextNode("박스 없음 (빈 이미지)"));
  row.title = "박스가 하나도 없는 이미지만 봅니다. 클래스 선택과 함께 쓸 수 없습니다.";
  panel.appendChild(row);
  syncClassFilter();
}

/* ── 필터 칸 ── 클래스·카메라·도메인·분할·태그·목록 묶음을 접히는 한 칸에 모았다. 접혀 있으면
 * 고른 필터만 한 줄로 보인다(상태·정렬은 늘 위에). 이미지 보기에서는 늘 펼친다(style.css). */
function optText(sel) {        // 고른 항목의 글자에서 끝의 '(장수)' 를 뗀다
  const o = sel.selectedOptions[0];
  return o ? o.textContent.replace(/\s*\([\d,]+\)$/, "") : "";
}

function renderFilterSummary() {
  const parts = [];
  if (S.filterEmpty || S.filterClasses.size) parts.push(cfLabel());
  if (S.filterCamera) parts.push(`카메라 ${optText($("#filter-camera"))}`);
  if (S.filterDomain) parts.push(`도메인 ${optText($("#filter-domain"))}`);
  if (S.filterSplit) parts.push(`분할 ${optText($("#filter-split"))}`);
  if (S.filterWork) parts.push(optText($("#filter-work")) || `작업 ${S.filterWork}`);
  const tags = tagFilterText();
  if (tags) parts.push(tags);
  const sum = $("#filters-sum");
  sum.textContent = parts.length ? parts.join(" · ") : "필터 없음";
  sum.title = parts.length ? `걸린 필터: ${sum.textContent}` : "";
  sum.classList.toggle("on", parts.length > 0);
  $("#filters-clear").classList.toggle("hidden", !parts.length);
}

function toggleFilters(open = $("#filters-body").classList.contains("hidden")) {
  $("#filters-body").classList.toggle("hidden", !open);
  $("#filters-caret").textContent = open ? "▾" : "▸";
  try { localStorage.setItem("filtersOpen", open ? "1" : "0"); } catch { /* 저장 못 해도 그만 */ }
}

/* 왼쪽 필터를 통째로 읽고 쓰기 — 필터 풀기(clearFilters)와 데이터 점검의 눌러 넘기기·되돌리기(health.js
 * hcOpenFiltered)가 함께 쓴다. 전에는 '필터를 전부 맞추는' 같은 줄들이 두 곳에 따로 있어, 필터를 새로 만들면 둘 다 고쳐야 했다.
 * **목록 필터를 새로 만들면 noFilters·filterState·setFilters 세 함수에 넣는다**(목록 주소는 listUrl, 한 줄 요약은
 * renderFilterSummary). tests/test_js_health.py 가 이 셋을 health.js 와 함께 node 로 돌린다 — 이름을 바꾸면 거기도. */

/** 아무 필터도 안 건 값(상태 칸만 status). */
function noFilters(status) {
  return { status, classes: [], empty: false, camera: "", domain: "", split: "", work: "",
           tagF: { inc: [], exc: [], any: false, none: false } };
}

/** 그 번호의 클래스가 없어졌나 — 지금 목록(S.classes) 밖이거나, 바꾸기 전 목록(old)의 같은 번호와 이름이 다르다. old 에 없던
 *  번호(이 탭이 아직 모르던 클래스)는 지금 목록 안이면 그대로다. dropGoneClasses·liveFilters 가 이 하나를 쓴다 — 둘이 갈려 되돌린
 *  필터가 지운 번호를 이어받은 새 클래스를 가리켰다(2026-12-04 8c34aa0 검증 C1). */
function classGone(k, old) {
  return k >= S.classes.length || (old != null && k < old.length && old[k] !== S.classes[k]);
}

/** 클래스 목록이 줄거나 번호의 이름이 바뀌면 그 번호를 클래스 필터에서 뺀다 — 받아 둔 목록의 조건(S.listAt)에서도. S.listAt 에 남기면 reloadList 가
 *  목록을 못 받아 칸을 S.listAt 으로 되돌릴 때 지운 번호가 필터에 되살아난다 — AND 필터라 그 뒤 목록이 늘 비고, 그 번호를 이어받은
 *  새 클래스가 골라진 채로 나온다(2026-12-04 리뷰). 지금 고른 클래스(새 박스가 받을 번호)도 목록 안으로 — 남기면 다음에 그린 박스가
 *  없어진 번호로 저장에서 400 이었다(다시 리뷰). S.classes 를 서버의 목록으로 바꾸는 곳(loadState·클래스 지우기·클래스 더하기)이
 *  바꾼 바로 뒤에 바꾸기 전 목록(old)을 주고 부른다.
 *  old 의 같은 번호와 이름이 다르면 그 번호도 없어진 것이다 — 지우기는 맨 끝 하나라, 다른 탭이 지운 뒤 새 클래스를 더하면 지운
 *  번호를 이어받는다. 길이만 보면 필터·받아 둔 목록의 조건·고른 클래스가 말없이 새 클래스를 가리켰다.
 *  old 에 없던 번호(이 탭이 아직 모르던 클래스 — 데이터 점검이 서버의 목록으로 건 필터)는 이름을 견줄 수 없으니 그대로 둔다
 *  (규칙은 classGone). 이 탭에는 '지우고 새로 더함' 과 '이름 바꿈'(폴더 스캔이 설정의 이름으로 바꾼다)이 같아 보여 둘 다 뺀다.
 *  돌려주는 것: { filter: 클래스 필터에서 뺀 번호가 있나, cur: 고른 클래스가 없어졌으면 그 옛 이름(모르면 null),
 *  renamed: 고른 번호는 그대로이고 그 이름만 바뀌었나 } */
function dropGoneClasses(old = null) {
  // 저장하지 않은 수정이 있는 채 목록이 바뀌면 고칠 때 본 목록을 붙잡는다 — 저장이 그 이름을 실어 서버가 바뀐 번호를 409 로 알린다
  // (usedClassNames, 2026-12-20 4차 전체 리뷰 P2-04). 이미 붙잡았으면 그대로(더 옛 목록이 고칠 때의 것이다)
  if (S.dirty && old && !S.dirtyClasses) S.dirtyClasses = old.slice();
  const n = S.classes.length;
  const gone = (k) => classGone(k, old);
  const dropped = [...S.filterClasses].filter(gone);
  dropped.forEach((k) => S.filterClasses.delete(k));
  if (S.listAt && S.listAt.classes.some(gone))
    S.listAt = { ...S.listAt, classes: S.listAt.classes.filter((k) => !gone(k)) };
  let cur = null, renamed = false;
  if (gone(S.curClass)) {
    cur = old?.[S.curClass] ?? null;
    const was = S.curClass;
    S.curClass = Math.max(0, Math.min(S.curClass, n - 1));
    renamed = S.curClass === was;
  }
  return { filter: dropped.length > 0, cur, renamed };
}

/** 다른 곳(다른 탭·CLI·폴더 스캔)에서 지우거나 이름을 바꾼 클래스를 상태 다시 받기·클래스 더하기가 알아챘을 때 — 알릴 글(없으면
 *  ""). gone 은 dropGoneClasses 가 돌려준 것. 클래스 필터에서 뺐으면 필터 요약도 고친다. 목록은 다시 받지 않는다 — 보던 자리를
 *  지키고 '↻ 새로 고침' 로 받게 한다(Q·W·E·T 로 필터에서 빠진 줄과 같다 — 2026-11-04 사용자 요청). 전에는 필터 칸만 '전체' 가 되고
 *  위의 요약은 옛 필터를 보였으며 아무 말이 없었다. 이름만 바뀐 것을 '지워진' 으로 말하지 않는다(같은 날
 *  8c34aa0 검증 C4 — 박스는 그 번호 그대로다). */
function noteGoneClasses(gone) {
  const notes = [];
  if (gone.filter) {
    renderFilterSummary();
    notes.push("지워졌거나 이름이 바뀐 클래스를 클래스 필터에서 뺐습니다 — 지금 목록은 그 필터로 받은 것이니 '↻ 새로 고침' 로 다시 받으세요");
  }
  if (gone.cur != null) {
    const now = S.classes[S.curClass] ?? "-";
    notes.push(gone.renamed
      ? `고른 클래스 번호의 이름이 바뀌었습니다('${gone.cur}' → '${now}' — 다른 곳에서 이름을 바꿨거나 지우고 새로 더했습니다) — 새 박스의 클래스를 확인하세요`
      : `고른 클래스가 목록에서 없어졌습니다('${gone.cur}' → '${now}') — 새 박스의 클래스를 확인하세요`);
  }
  return notes.join(" · ");
}

/** 왼쪽 필터의 지금 값 — 상태 칸과 클래스·카메라·도메인·분할·작업 배치·태그 필터. 사본이라 setFilters 로 되돌릴 수 있다. */
function filterState() {
  return {
    status: $("#filter-status").value, classes: [...S.filterClasses], empty: S.filterEmpty,
    camera: S.filterCamera, domain: S.filterDomain, split: S.filterSplit, work: S.filterWork,
    tagF: { ...S.tagF, inc: [...S.tagF.inc], exc: [...S.tagF.exc] },
  };
}

/** 왼쪽 필터를 f(filterState 의 꼴)로 맞춘다 — 상태 칸·필터 값·칸의 표시까지. 목록은 받지 않는다(부르는 쪽이 받는다). */
function setFilters(f) {
  $("#filter-status").value = f.status;
  S.filterClasses.clear();
  for (const c of f.classes) S.filterClasses.add(c);
  S.filterEmpty = f.empty;
  S.filterCamera = f.camera;
  S.filterDomain = f.domain;
  S.filterSplit = f.split;
  S.filterWork = f.work ?? "";
  S.tagF = f.tagF;
  for (const [sel, v] of [["#filter-camera", f.camera], ["#filter-domain", f.domain], ["#filter-split", f.split],
                          ["#filter-work", S.filterWork]]) {
    $(sel).value = v;
    $(sel).classList.toggle("on", !!v);
  }
  tagFilter?.render();
  syncClassFilter();
  renderWorkBar();
}

/** f(filterState 의 사본)에서 그새 없어진 클래스 번호를 뺀 사본 — 목록을 못 받아 앞 필터로 되돌릴 때(health.js hcOpenFiltered·
 *  work.js workOpen). old 는 그 사본을 뜰 때의 S.classes 다. 그 사본은 저장(→ 상태 다시 받기 → dropGoneClasses)보다 먼저 떴다 —
 *  그대로 되돌리면 지운 클래스가 필터에 되살아나 그 뒤 목록이 늘 비었다(reloadList 가 되돌리는 S.listAt 은
 *  dropGoneClasses 가 함께 고친다). 그새 목록을 다시 받았으면 dropGoneClasses 와 같은 규칙(classGone)으로 뺀다 — 길이만 보면 지운
 *  번호를 이어받은 새 클래스가 필터에 남았다(8c34aa0 검증 C1). 다시 받지 않았으면(S.classes 가 old 그대로) 아무것도 빼지 않는다 —
 *  데이터 점검은 서버의 목록으로 필터를 걸어 이 탭이 아직 모르는 클래스일 수 있는데, 길이로 빼 그 필터를 잃었다(8c34aa0 검증 C2).
 *  setFilters 가 빼지 않는 것도 그 필터 때문이다. */
function liveFilters(f, old) {
  if (S.classes === old) return f;
  return { ...f, classes: f.classes.filter((k) => !classGone(k, old)) };
}

/** 클래스·카메라·도메인·분할·작업 배치·태그 필터를 모두 푼다(상태·정렬은 그대로). */
function clearFilters() {
  setFilters(noFilters($("#filter-status").value));
  reloadList();
}

/** 'id 로 열기' 의 입력 — "5532, 5493–5497 4435" -> [5532, 5493, …, 5497, 4435] (2026-11-05 범위 추가).
 *  쉼표·공백·세미콜론·가운뎃점(·)으로 나누고, 범위는 - – — ~ 어느 것이든 된다(거꾸로 쓰면 거꾸로 연다).
 *  넣은 순서대로, 겹치는 id 는 처음 것만. 읽을 수 없거나 IDS_MAX 개를 넘으면 Error — 서버 `_id_ranges` 와 같은 규칙. */
const IDS_MAX = 10000;
function parseIds(text) {
  const norm = String(text).normalize("NFKC")          // 전각 숫자·쉼표·물결표를 보통 글자로
    .replace(/[‐-―−~〜]/g, "-")    // 하이픈·대시·빼기표·물결표 -> '-'
    .replace(/\s*-\s*/g, "-");
  const tokens = norm.split(/[\s,;·、]+/).filter(Boolean);
  if (!tokens.length) throw new Error("열 id 를 넣어 주세요 — 예: 5532, 5493-5497");
  const out = new Set();
  for (const t of tokens) {
    const m = t.match(/^(\d+)(?:-(\d+))?$/);
    if (!m) throw new Error(`id 로 읽을 수 없는 조각: '${t}' — 숫자나 범위(5493-5497)를 쉼표·공백으로 구분해 주세요.`);
    const a = Number(m[1]), b = m[2] === undefined ? a : Number(m[2]);
    // 2^53 부터는 Number 로 정확히 못 담는다 — 범위면 i += step 이 제자리라 끝나지 않았고(창이 멈췄다), 한 개면
    // 옆 수로 바뀌어 조용히 빠졌다. 그런 조각은 읽지 않고 알린다.
    if (!Number.isSafeInteger(a) || !Number.isSafeInteger(b)) {
      throw new Error(`id 가 너무 큽니다: '${t}' — ${Number.MAX_SAFE_INTEGER} 까지 쓸 수 있습니다.`);
    }
    if (out.size + Math.abs(b - a) + 1 > IDS_MAX) {
      throw new Error(`id 는 한 번에 ${IDS_MAX.toLocaleString()}개까지 열 수 있습니다.`);
    }
    const step = a <= b ? 1 : -1;
    for (let i = a; i !== b + step; i += step) out.add(i);
  }
  return [...out];
}

/** [5493, 5494, 5495, 5532] -> "5493-5495,5532" — 1씩 이어지는(거꾸로도) 세 개 이상만 범위로 묶는다(순서는 그대로).
 *  주소(`ids=`)와 입력칸을 짧게 하려고 — 펼친 목록을 주소에 다 넣으면 수천 개에서 요청 줄이 너무 길다. */
function compressIds(ids, sep = ",") {
  const out = [];
  let k = 0;
  while (k < ids.length) {
    const step = ids[k + 1] - ids[k];
    let j = k;
    if (step === 1 || step === -1) {
      while (j + 1 < ids.length && ids[j + 1] - ids[j] === step) j++;
    }
    if (j - k >= 2) { out.push(`${ids[k]}-${ids[j]}`); k = j + 1; }
    else { out.push(ids[k]); k += 1; }
  }
  return out.join(sep);
}

/** 주소의 #ids=812,904 (또는 #id=812, #ids=5493-5497). 없거나 잘못됐으면 null. */
function idsFromHash() {
  const m = decodeURIComponent(location.hash).match(/^#ids?=(.+)$/);
  if (!m) return null;
  try { return parseIds(m[1]); } catch { return null; }
}

/** 지정한 id 들만 목록으로 만들어 첫 장을 연다. 화살표·승인은 이 목록 안에서 움직인다.
 *  목록을 받지 못하면 앞 상태(S.ids·상태 칸·입력칸)로 되돌리고 오류를 다시 던진다 — 부르는 쪽이 알린다. 예전에는
 *  되돌리지 않아 상태 칸은 '지정한 id' 인데 목록은 그 전 것이 남았다. */
async function openIds(ids) {
  // 고치던 박스를 먼저 저장한다 — 못 하면 목록을 바꾸지 않는다(reloadList 와 같다, 2026-11-16). 알림은 saveBeforeLeaving 이 띄웠다
  if (!(await saveBeforeLeaving())) throw new Error("저장하지 못한 수정이 있어 목록을 바꾸지 않았습니다.");
  const sel = $("#filter-status"), opt = sel.querySelector('option[value="ids"]'), input = $("#goto-ids");
  const prev = { ids: S.ids, status: sel.value, hidden: opt.hidden, text: input.value };
  S.ids = ids;
  opt.hidden = false;
  sel.value = "ids";
  input.value = compressIds(ids, ", ");
  try {
    await loadImageList(new Set([0]));
  } catch (err) {
    S.ids = prev.ids;
    opt.hidden = prev.hidden;
    sel.value = prev.status;
    input.value = prev.text;
    syncListControls();
    throw err;
  }
  if (S.images.length) await loadImage(S.images[0].id);
  // 알림은 한 번에 하나만 보이므로 없는 id 경고를 장수와 한 줄로 합친다.
  const miss = S.missingIds;
  if (miss.length) {
    toast(`지정한 id ${S.total}장 · 없는 id ${miss.length}개: ${miss.slice(0, 10).join(", ")}`, true);
  } else {
    toast(`지정한 id ${S.total}장`);
  }
}

function refresh() {
  renderBoxList();
  renderClassList();
  draw();
}

/* ───────────────────────── 변경 내역 ─────────────────────────
 * 서버가 박스를 저장할 때마다 '바뀌기 전·뒤' 를 box_history 에 남긴다. 여기서는 그걸
 * 보여 주고, 한 줄을 골라 '그 저장 전' 으로 되돌린다. 되돌린 것도 이력에 남는다. */

const SRC_KO = { ui: "수정", predict: "자동 라벨", restore: "되돌림", bulk: "일괄 수정", revert: "일괄 취소", crop: "자르기", mask: "가릴 영역" };

function fmtTime(iso) {
  const d = new Date(iso);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** 두 박스 목록의 차이를 한 줄로: 'car −1 · van +1', 개수가 같으면 무엇이 바뀌었는지. */
function histDiff(before, after) {
  const count = (list) => list.reduce((m, b) => { m[b.cls] = (m[b.cls] || 0) + 1; return m; }, {});
  const a = count(before), z = count(after);
  const parts = [];
  for (const k of new Set([...Object.keys(a), ...Object.keys(z)])) {
    const d = (z[k] || 0) - (a[k] || 0);
    if (d) parts.push(`${clsName(Number(k))} ${d > 0 ? "+" : "−"}${Math.abs(d)}`);
  }
  if (parts.length) return parts.join(" · ");
  const moved = before.some((b, i) => after[i]
    && Math.abs(b.cx - after[i].cx) + Math.abs(b.cy - after[i].cy)
     + Math.abs(b.w - after[i].w) + Math.abs(b.h - after[i].h) > 1e-6);
  if (moved) return "위치·크기";
  const recls = before.some((b, i) => after[i] && b.cls !== after[i].cls);
  return recls ? "클래스 (개수 같음)" : "신뢰도·출처만";
}

/** 이력 한 줄의 차이 — 가릴 영역이 바뀐 저장(masks_before·after 가 있음)이면 그것도. 박스는 그대로이고
 *  영역만 바뀐 저장은 영역만 적는다(histDiff 가 '신뢰도·출처만' 이라고 하지 않게). 박스가 그대로인(하나도 없는) 자르기도 줄이
 *  남는다 — 그 앞의 기록은 좌표가 달라 되돌릴 수 없다는 표시다(서버 store.crop_entries). */
function entryDiff(h) {
  if (h.source === "crop" && h.masks_after == null && sameBoxes(h.before, h.after)) return "그림만 잘라 냄";
  if (h.masks_before == null && h.masks_after == null) return histDiff(h.before, h.after);
  const n0 = (h.masks_before || []).length, n1 = (h.masks_after || []).length;
  const m = n0 === n1 ? "가릴 영역 위치·크기" : `가릴 영역 ${n0}→${n1}`;
  return sameBoxes(h.before, h.after) ? m : `${m} · ${histDiff(h.before, h.after)}`;
}

function setHistCount(n) {
  if (n !== undefined) $("#hist-count").textContent = n ? String(n) : "";
}

function toggleHistory(open = !S.histOpen) {
  S.histOpen = open;
  try { localStorage.setItem("histOpen", open ? "1" : "0"); } catch { /* 저장 못 해도 그만 */ }
  $("#hist-list").classList.toggle("hidden", !open);
  $("#hist-caret").textContent = open ? "▾" : "▸";
  // 낮은 창에서는 오른쪽 칸이 통째로 굴러(style.css #panel-label) 편 내역이 화면 아래에 있을 수 있다 — 받은 뒤 보이게 내린다
  if (open) loadHistory().then(() => { if (S.histOpen) $("#hist-list").scrollIntoView({ block: "nearest" }); });
  else if (S.ghost) { S.ghost = null; draw(); }
}

async function loadHistory() {
  if (!S.cur || !S.histOpen) return;
  const id = S.cur.id;
  try {
    const r = await api(`/api/images/${id}/history`);
    if (!S.cur || S.cur.id !== id) return;
    S.history = r.entries;
    setHistCount(r.entries.length);
    renderHistory();
  } catch (err) {
    toast(`변경 내역을 못 읽었습니다: ${err.message}`, true);
  }
}

function renderHistory() {
  const ul = $("#hist-list");
  ul.innerHTML = "";
  if (!S.history.length) {
    ul.innerHTML = '<li><span class="empty">아직 바뀐 적이 없습니다</span></li>';
    return;
  }
  for (const h of S.history) {
    const li = document.createElement("li");
    li.className = h.n_after < h.n_before ? "shrunk" : "";
    li.innerHTML = '<span class="when"></span><span class="what"></span><span class="cnt"></span>'
      + '<span class="diff"></span><button class="btn" title="이 저장이 일어나기 직전의 박스로 되돌립니다">이 저장 전으로</button>';
    li.querySelector(".when").textContent = fmtTime(h.at);
    li.querySelector(".what").textContent = SRC_KO[h.source] || h.source;
    li.querySelector(".cnt").textContent = `${h.n_before}→${h.n_after}`;
    li.querySelector(".diff").textContent = entryDiff(h);
    li.onmouseenter = () => { S.ghost = h.before; draw(); };
    li.onmouseleave = () => { S.ghost = null; draw(); };
    li.querySelector(".btn").onclick = () => restoreEntry(h);
    ul.appendChild(li);
  }
}

async function restoreEntry(h) {
  if (!S.cur) return;
  const id = S.cur.id;                // 묻기·저장을 기다리는 사이 다른 이미지로 가도 이 이미지에만
  const msg = `${fmtTime(h.at)} 저장 직전 상태(박스 ${h.n_before}개`
    + (h.masks_before != null ? ` · 가릴 영역 ${h.masks_before.length}개` : "") + ")로 되돌립니다.\n"
    + "되돌린 것도 변경 내역에 남으므로 다시 되돌릴 수 있습니다.";
  if (!confirm(msg)) return;
  if (!(await saveBeforeLeaving())) return;
  if (!S.cur || S.cur.id !== id) return;
  const cur = S.cur, edits = S.rev;   // 답을 기다리는 사이 이 장을 다시 열었는가 · 또 고쳤는가
  try {
    // 이 화면이 본 편집 버전을 싣는다 — 그 사이 다른 탭·작업이 바꿨으면 409(되돌리기로 남의 수정을 덮지 않게)
    const r = await api(`/api/images/${id}/history/${h.id}/restore`,
      { method: "POST", body: { which: "before", rev: curRev() } });
    if (S.cur !== cur) return;
    if (r.status && r.status !== S.cur.status) {
      // 미라벨에 박스를 되살리면 서버가 검수 대기로 돌린다(2026-12-18 2차 리뷰 P2-01) — 상태는 사람이 고치는 값이 아니니 고친 것이 있어도
      // 맞춘다(reloadCurrentBoxes 와 같다). 안 맞추면 '미라벨로' 단추·Space 가 옛 상태를 본다
      S.cur.status = r.status;
      const row = S.images.find((im) => im.id === id);
      if (row) row.status = r.status;
      renderStatusButtons();
      // 정보 줄(#img-meta)의 상태 글도 — 그 줄은 서버의 칸(원시 크기·분할·불확실도…)으로 그리니 다시 받는다(S.cur 의 가로·세로는 사진이
      // 뜬 뒤 화면 크기다). 이미지는 다시 열지 않는다(Gemini 2차 리뷰 — 전에는 단추만 바뀌고 정보 줄은 '미라벨' 로 남았다)
      refreshCurMeta().catch(() => {});
    }
    if (S.rev !== edits) {
      // 기다리는 사이 또 고쳤다 — 되돌린 것으로 덮으면 그 수정이 말없이 사라진다(2026-12-18 외부 리뷰 P2-02). 그린 것을 그대로 두고 저장
      // 충돌로 묻는다(resolveConflict — 확인이면 되돌린 것 위에 화면의 것을, 취소면 되돌린 것을 다시 읽는다)
      if (S.dirty && Number.isInteger(r.rev) && cur.rev < r.rev) {
        if (h.masks_before != null) S.masksTouched = true;     // 영역도 되돌렸다 — '화면의 것으로' 를 고르면 화면의 영역도 함께
        if (!S.conflict) {                                     // 자동 저장이 먼저 409 를 받았으면 이미 알렸다
          clearTimeout(S._saveTimer);
          S.conflict = { id, rev: r.rev };
          showConflictLabel();
          toast("서버에서는 되돌렸지만, 기다리는 사이에 고친 것이 있어 화면은 그대로 두었습니다 — 아래 '충돌' 표시를 눌러 고르세요", true);
        }
      }
      setHistCount(r.n_history);
      if (S.histOpen) loadHistory();
      loadState().catch(() => {});
      return;
    }
    if (Number.isInteger(r.rev)) S.cur.rev = r.rev;      // 되돌린 저장이 다음 저장의 기준
    pushUndo();                       // Ctrl+Z 로 되돌리기 전으로 다시 갈 수 있다
    S.boxes = r.boxes.map((b) => ({ ...b, cls0: b.cls }));
    if (r.masks) S.masks = r.masks.map(maskFromWire);    // 그 저장에서 영역도 바뀌었으면 영역도 되돌아왔다
    S.sel = -1;
    S.msel = -1;
    S.ghost = null;
    showSaved(r.n_boxes);
    setHistCount(r.n_history);
    setRowBoxes(id, r.n_boxes, r.uncertainty);
    refresh();
    loadHistory();
    loadState().catch(() => {});
    toast(`박스 ${r.n_before}개 → ${r.n_boxes}개로 되돌렸습니다`);
  } catch (err) {
    if (isConflict(err)) {
      // 다시 읽은 뒤에만 '다시 읽었으니' 라고 쓴다 — 다른 이미지로 갔으면 읽지 않고, 다시 읽기가 실패하면 그렇다고 알린다(4차 리뷰: 전에는
      // 그 실패가 처리 안 된 거부로 새고 글은 읽은 것처럼 남았다. setStatusNow·unlabelCurrent 와 같다)
      const why = "다른 탭이나 작업이 이 이미지를 먼저 바꿔 되돌리지 않았습니다";
      if (!S.cur || S.cur.id !== id) { toast(`${why} — 그 이미지를 다시 열어 확인한 뒤 다시 고르세요`, true); return; }
      try {
        await loadImage(id);
      } catch (e2) {
        toast(`${why} — 다시 읽지도 못했습니다(${e2.message}). 목록에서 이 이미지를 다시 여세요`, true);
        return;
      }
      toast(`${why} — 다시 읽었으니 확인한 뒤 다시 고르세요`, true);
      return;
    }
    toast(`되돌리기 실패: ${err.message}`, true);
  }
}

/* ───────────────────────── 대화상자 ───────────────────────── */

const modalOpen = () => !$("#modal").classList.contains("hidden");
// 대화상자를 열 때마다 하나씩 올린다 — 요청을 낸 창을 기억해 두었다가, 답이 늦게 와도 그새 닫고 다시 연 창(같은 대화상자여도)은
// 닫거나 글을 넣지 않게(modalIs)
const MODAL = { seq: 0 };

/** 대화상자를 연다 — 돌려주는 표(token)로 그 창이 아직 열려 있는지 본다(modalIs). */
function openModal(title, html) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = html;
  $("#modal").classList.remove("hidden");
  return ++MODAL.seq;
}

/** token(openModal 이 돌려준 표)의 창이 아직 열려 있는가 — 그새 닫았거나 다른 창(같은 대화상자를 다시 연 것도)을 열었으면 거짓. */
const modalIs = (token) => modalOpen() && token === MODAL.seq;

function closeModal() {
  $("#modal").classList.add("hidden");
  $("#modal-body").innerHTML = "";
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** 지금 연 변경 기록 창의 표와 보기(openAudit 이 창을 열 때 적는다 — 기록을 받기 전에) — 일괄 수정을 되돌린 뒤 목록을 새로 받을지는
 *  이것으로 본다(renderBatches). 되돌리기를 누른 창의 표로 보면 안 된다 — 같은 창에서 먼저 끝난 되돌리기가 목록을 새로 열어도(코드가 연 창)
 *  표가 바뀐다(두 묶음을 연달아 되돌리면 뒤 것이 끝나도 목록을 새로 받지 않아 되돌린 묶음의
 *  단추가 남았다). `reverting` 은 서버가 되돌리는 중인 묶음 이름 — 그새 다시 그린 목록(다른 묶음이 끝나 새로 받거나 닫고 다시 연 창)도
 *  그 묶음의 단추를 꺼서 그린다(켜진 채 나와 같은 묶음을 두 번 되돌릴 수 있었다). 서버가 되돌린 뒤
 *  지금 이미지를 다시 읽는 동안도 여기 둔다 — 그동안 그려진 목록은 되돌리기 전에 읽은 기록일 수 있다. */
const AUDIT = { dlg: 0, mode: "", reverting: new Set() };

/**
 * '변경 기록' — 여러 이미지에 걸친 최근 변경. 기본은 **박스가 줄어든 저장만** 보여 준다.
 * 여러 장을 연달아 고친 뒤 사라진 박스가 없는지 보는 용도다(09-21 에는 백업과 대조했다).
 */
async function openAudit(mode = "shrunk") {
  // 이 창의 표 — 기록을 받는 사이 닫았거나 다른 창(다시 연 변경 기록도)을 열었으면 그 창에 그리지 않는다(2026-12-05 264755c 검증 C4 —
  // 전에는 앞 창의 늦은 기록이 다시 연 창의 것을 덮었다). 되돌린 뒤 다시 열지는 AUDIT 로 본다(renderBatches) — 기록을 받기 전에 적는다:
  // 기록을 기다리는 창도 지금 열린 그 보기다(받은 뒤에 적으면 그사이 끝난 되돌리기가 닫은 앞 창을 보고 목록을 새로 받지 않아, 되돌리기
  // 전에 읽은 기록이 그 묶음을 되돌릴 수 있는 것으로 그렸다)
  const dlg = openModal("변경 기록", `
    <div class="row">
      <select id="audit-mode">
        <option value="shrunk">박스가 줄어든 저장</option>
        <option value="all">모든 저장</option>
        <option value="bulk">일괄 수정 묶음</option>
      </select>
      <span id="audit-note" class="dim"></span>
      <span class="spacer"></span>
      <button id="audit-open" class="btn btn-sm" title="표의 이미지들을 왼쪽 목록으로 엽니다">목록으로 열기</button>
    </div>
    <div id="audit-body">불러오는 중…</div>`);
  Object.assign(AUDIT, { dlg, mode });
  const sel = $("#audit-mode");
  sel.value = mode;
  sel.onchange = () => openAudit(sel.value);
  let data;
  try {
    data = await api(`/api/history?limit=500${mode === "shrunk" ? "&shrunk=1" : ""}`);
  } catch (err) {
    // 받는 사이 창을 닫았으면 칸이 없다 — 전에는 null 에 글을 쓰다 예외가 났다
    if (!modalIs(dlg) || !$("#audit-body")) return;
    $("#audit-body").textContent = `불러오지 못했습니다: ${err.message}`;
    return;
  }
  if (!modalIs(dlg) || $("#audit-mode")?.value !== mode) return;   // 그 사이 닫았거나 바꿨다

  if (mode === "bulk") {
    renderBatches(data.batches);
    return;
  }
  const rows = data.entries;
  const ids = [...new Set(rows.map((r) => r.image_id))];
  $("#audit-note").textContent = rows.length
    ? `${rows.length}건 · 이미지 ${ids.length}장 (최근 500건까지)`
    : "";
  $("#audit-open").disabled = !ids.length;
  $("#audit-open").onclick = () => {
    closeModal();
    openIds(ids).catch((err) => toast(`목록으로 열지 못했습니다: ${err.message}`, true));
  };
  if (!rows.length) {
    $("#audit-body").innerHTML = mode === "shrunk"
      ? "<p>박스 수가 줄어든 저장이 없습니다.</p>"
      : "<p>아직 기록된 변경이 없습니다.</p>";
    return;
  }
  $("#audit-body").innerHTML = `<table class="tbl"><thead><tr>
      <th>시각</th><th>id</th><th>이름</th><th>분할</th><th>상태</th><th>박스</th><th>종류</th>
    </tr></thead><tbody>${rows.map((r) => `
      <tr class="link" data-id="${r.image_id}" title="이 이미지 열기">
        <td>${esc(fmtTime(r.at))}</td><td class="num">${r.image_id}</td>
        <td class="name" title="${esc(r.name)}">${esc(shortName(r.name))}</td><td>${esc(r.split || "-")}</td><td>${esc(r.status)}</td>
        <td class="num${r.n_after < r.n_before ? " shrunk" : ""}">${r.n_before}→${r.n_after}</td>
        <td>${esc(SRC_KO[r.source] || r.source)}</td>
      </tr>`).join("")}</tbody></table>`;
  $("#audit-body").querySelectorAll("tr.link").forEach((tr) => {
    // 이미지 보기에서 눌렀으면 라벨링으로 먼저 간다 — 아니면 뒤에 숨은 라벨링에서만 열려 화면이 그대로였다
    tr.onclick = async () => { closeModal(); await setView("label"); openImage(Number(tr.dataset.id)); };
  });
}

/** '같은 자리 일괄 수정' 묶음 목록. 묶음째 되돌릴 수 있다 (그 뒤 또 고친 이미지는 건너뛴다). */
function renderBatches(batches) {
  $("#audit-open").disabled = true;
  const done = batches.filter((b) => b.source === "bulk");
  const undone = new Set(batches.filter((b) => b.source === "revert").map((b) => b.batch.replace(/^취소: /, "")));
  $("#audit-note").textContent = done.length ? `${done.length}건 (최근 30건까지)` : "";
  if (!done.length) {
    $("#audit-body").innerHTML = "<p>일괄 수정 기록이 없습니다. (박스를 고르고 <kbd>G</kbd> 로 만든다)</p>";
    return;
  }
  // 되돌리는 중인 묶음(AUDIT.reverting — 앞 창에서 누른 것도)은 꺼진 단추로 그린다 — 다시 그린 목록에서 같은 묶음을 또 되돌리지 않게(ma-1)
  $("#audit-body").innerHTML = `<table class="tbl"><thead><tr>
      <th>시각</th><th>내용</th><th>이미지</th><th></th>
    </tr></thead><tbody>${done.map((b, i) => `
      <tr><td>${esc(fmtTime(b.at))}</td><td class="name">${esc(b.batch)}</td>
        <td class="num">${b.images}</td>
        <td>${undone.has(b.batch) ? '<span class="dim">되돌림</span>'
          : AUDIT.reverting.has(b.batch) ? `<button class="btn btn-sm" data-i="${i}" disabled>되돌리는 중…</button>`
          : `<button class="btn btn-sm" data-i="${i}">되돌리기</button>`}</td></tr>`).join("")}
    </tbody></table>`;
  $("#audit-body").querySelectorAll("button[data-i]").forEach((btn) => {
    btn.onclick = async () => {
      const b = done[Number(btn.dataset.i)];
      if (btn.disabled || AUDIT.reverting.has(b.batch)) return;
      if (!confirm(`일괄 수정 '${b.batch}' (이미지 ${b.images}장)을 되돌립니다.\n`
        + "그 뒤에 또 고친 이미지는 건드리지 않고 건너뜁니다.")) return;
      // 도는 동안 그 묶음의 단추를 끈다 — 이 단추도, 그새 다시 그린 목록의 단추도(AUDIT.reverting). 같은 묶음을 두 번 되돌리면 둘째가
      // '되돌림 0장 · 그 뒤 고쳐서 건너뜀 N장' 이라는 틀린 까닭을 띄웠다(77be829 독립 검증 modal-app-1·3988424). 확인 창을
      // 취소하면 아무것도 끄지 않는다(ma-5). 다른 묶음의 단추는 그대로다(서버가 차례로 쓴다)
      const here = AUDIT.dlg;      // 누른 창 — 못 되돌렸을 때 그 창이 그대로면 이 단추를, 그새 다시 연 목록이면 목록을 새로 받아 다시 켠다
      const undo = () => {
        AUDIT.reverting.delete(b.batch);
        if (modalIs(here)) { btn.disabled = false; btn.textContent = "되돌리기"; }
        else if (modalIs(AUDIT.dlg) && AUDIT.mode === "bulk") openAudit("bulk");
      };
      AUDIT.reverting.add(b.batch);
      btn.disabled = true;
      btn.textContent = "되돌리는 중…";
      if (!(await saveBeforeLeaving())) { undo(); return; }
      let r;
      try {
        r = await api("/api/history/batch/revert", { method: "POST", body: { batch: b.batch } });
      } catch (err) {
        undo();
        toast(`되돌리기 실패: ${err.message}`, true);
        return;
      }
      // 서버가 되돌렸다 — 단추는 다시 켜지 않는다(새로 받은 목록에서는 '되돌림'). 지금 이미지를 다시 읽지 못해도 되돌리기는 된 것이다
      // (ma-2 — 전에는 그 실패도 '되돌리기 실패' 로 알리고 단추를 다시 켜, 다시 누르면 같은 묶음을 또 되돌렸다)
      toast(`되돌림 ${r.reverted}장` + (r.skipped ? ` · 그 뒤 고쳐서 건너뜀 ${r.skipped}장` : ""));
      if (S.cur) {
        try {
          await reloadCurrentBoxes();
        } catch (err) {
          toast(`되돌렸지만 지금 이미지를 다시 읽지 못했습니다: ${err.message} — 화면의 박스는 되돌리기 전 것이니 이미지를 다시 여세요`, true);
        }
      }
      // 되돌리는 중에서는 목록을 새로 받기 바로 앞에서 뺀다 — 지금 이미지를 다시 읽는 동안 그려진 목록(그새 다시 연 창, 앞 묶음이 끝나 새로
      // 받은 목록)은 서버가 되돌리기 전에 읽은 기록일 수 있다. 답을 받자마자 빼서 그 기록이 이 묶음을
      // 켜진 '되돌리기' 로 그렸고, 누르면 같은 묶음을 또 보내 '되돌림 0장 · 그 뒤 고쳐서 건너뜀 N장' 이 떴다. 빼기와 아래 새로 받기 사이에는
      // 기다림이 없다 — 그 앞에 받기 시작한 일괄 수정 묶음 보기는 지금 창이면 새 창으로 바뀌고 아니면 그리지 않는다(modalIs). 되돌린 장이
      // 없으면 서버가 '취소:' 줄을 쓰지 않아 새로 받은 목록에서 다시 켜진다
      AUDIT.reverting.delete(b.batch);
      loadState().catch(() => {});
      // 지금 열린 창이 일괄 수정 묶음 보기면 목록을 새로 — 그새 닫았거나 다른 창(다른 보기의 변경 기록도)을 열었으면 알림만. 기다린
      // 뒤에 본다(지금 이미지를 다시 읽는 사이에 닫았을 수 있다 — modal-app-2)
      if (modalIs(AUDIT.dlg) && AUDIT.mode === "bulk") openAudit("bulk");
      // 목록도 새로 받는다 — 되돌린 장의 박스 수·상태가 바뀌었다('미라벨로' 를 되돌린 뒤 0 이 남았다, 2026-12-07). 이미지 보기면
      // 그 칸도 함께(loadImageList 가 galleryLoad 를 부른다). 2026-12-09(Gemini 리뷰 묶음 15) 전에는 이미지 보기에서만 받아, 라벨링
      // 보기의 왼쪽 목록은 옛 박스 수로 남았다 — 같은 자리 일괄 수정의 적용과 같은 길이다
      loadImageList().catch(() => {});
    };
  });
}

/* ───────────────────── 같은 자리 일괄 수정 ─────────────────────
 * 고정 카메라 묶음에서는 같은 차가 수백 프레임 같은 자리에 있다(van 박스의 83% 가
 * 고정 CCTV 한 대의 두 자리). 한 장에서 클래스를 고친 뒤 G 를 누르면, 같은 묶음의 다른 이미지에서
 * 같은 자리 박스를 찾아 **무엇이 바뀔지 먼저 보여 주고**, 적용하면 한꺼번에 바꾼다.
 * 되돌리기는 상단 '변경 기록' → '일괄 수정 묶음'. */

async function openSamePlace() {
  if (!S.cur || S.sel < 0) { toast("박스를 먼저 고르세요 (클래스를 바꾼 뒤 G)"); return; }
  // 저장을 기다리는 동안 G·단추를 또 누른 것은 버린다 — 첫 번째가 연다(전에는 둘째도 저장을 기다린 뒤
  // 첫째가 방금 연 같은 자리 창을 '다른 창' 이라고 알렸다)
  if (S.samePlaceSaving) return;
  const id = S.cur.id;
  S.samePlaceSaving = true;
  let saved = false;
  try {
    saved = await saveBeforeLeaving();               // 이 이미지의 수정부터 저장
  } finally {
    S.samePlaceSaving = false;
  }
  if (!saved) return;
  // 저장을 기다리는 동안은 대화상자가 없어 다른 창(변경 기록·단축키 등)을 열 수 있고 이미지를 넘길 수도 있다 — 그 창을 덮지 않고, 다른
  // 이미지로 갔으면 열지 않는다(전에는 저장이 끝나면 그새 연 창을 같은 자리 창으로 덮었다)
  if (modalOpen()) { toast("다른 창이 열려 있어 같은 자리 일괄 수정을 열지 않았습니다 — 그 창을 닫고 다시 G"); return; }
  if (S.cur?.id !== id) return;
  const b = S.boxes[S.sel];
  if (!b) return;
  const from0 = b.cls0 ?? b.cls;
  const st = {
    imageId: S.cur.id,
    box: [b.cx, b.cy, b.w, b.h],
    to: b.cls,
    // 받는 클래스의 이름 — 창을 연 때 본 것. 적용할 때 실어 서버가 그 번호의 지금 이름과 견준다(그새 다른 탭이 지우고 같은 번호로
    // 새 클래스를 더했으면 409 — store.set_class_bulk 의 to_name)
    toName: b.cls < S.classes.length ? S.classes[b.cls] : null,
    from: from0,
    // 원래 클래스 그대로라면(클래스를 안 바꾸고 G) 다른 클래스로 적힌 것을 끌어오려는 뜻이다
    any: from0 === b.cls,
    iou: 0.85,
    preview: null,
  };
  // 이 창의 표 — 미리 보기·적용의 답은 이 창이 그대로 열려 있을 때만 그리거나 닫는다(modalIs). 닫고 다른 박스로 다시 연 창에 늦게 온
  // 앞 창의 미리 보기를 그리면 보이는 수와 적용하는 박스가 갈렸다(2026-12-05 264755c 검증 C3)
  const dlg = openModal("같은 자리 일괄 수정", `
    <p>같은 묶음(같은 장면)의 <b>다른 이미지</b>에서 이 박스와 같은 자리에 있는 박스를
      <b class="to"></b> 로 바꿉니다. 이미지마다 가장 많이 겹치는 박스 하나만 봅니다.
      지금 이미지는 이미 저장된 그대로입니다.</p>
    <div class="row">
      <label>겹침(IoU) ≥
        <select id="sp-iou">
          <option value="0.95">0.95 (거의 똑같은 자리)</option>
          <option value="0.85" selected>0.85</option>
          <option value="0.7">0.7</option>
          <option value="0.5">0.5 (느슨하게)</option>
        </select></label>
      <label><input type="checkbox" id="sp-any"> 다른 클래스 박스도 포함</label>
      <span class="dim" id="sp-from"></span>
    </div>
    <div id="sp-preview">찾는 중…</div>
    <div class="row">
      <span class="spacer"></span>
      <button id="sp-list" class="btn" disabled title="바뀔 이미지들을 왼쪽 목록으로 엽니다 (적용하지 않음)">목록으로 보기</button>
      <button id="sp-apply" class="btn btn-primary" disabled>적용</button>
    </div>`);
  $("#modal-body .to").textContent = clsName(st.to);
  $("#sp-any").checked = st.any;
  $("#sp-from").textContent = `원래 클래스: ${clsName(st.from)}`;

  const body = () => ({
    box: st.box, to_cls: st.to, iou: st.iou,
    from_cls: st.any ? null : [st.from],
  });

  // 미리 보기는 마지막 요청의 것만 — IoU 를 빨리 바꾸면 늦게 온 앞 결과가 st.preview 를 덮어 적용할 수가 어긋났고, 받는 사이 창을
  // 닫으면 없는 칸에 쓰다 예외가 났다
  let previewSeq = 0;
  const preview = async () => {
    const seq = ++previewSeq;
    $("#sp-apply").disabled = $("#sp-list").disabled = true;
    $("#sp-preview").textContent = "찾는 중…";
    let got;
    try {
      got = await api(`/api/images/${st.imageId}/same-place`, { method: "POST", body: body() });
    } catch (err) {
      if (seq !== previewSeq || !modalIs(dlg) || !$("#sp-preview")) return;
      $("#sp-preview").innerHTML = `<p class="warn"></p>`;
      $("#sp-preview .warn").textContent = err.message;
      return;
    }
    if (seq !== previewSeq || !modalIs(dlg) || !$("#sp-preview")) return;
    st.preview = got;
    const p = st.preview;
    const fmt = (o) => Object.entries(o).map(([k, v]) => `${esc(k)} ${v.toLocaleString()}`).join(" · ") || "-";
    const risky = (p.by_split.test || 0) + (p.by_split.val || 0);
    $("#sp-preview").innerHTML = `
      <p>묶음 <b>${esc(p.grp)}</b> (이미지 ${p.group_size.toLocaleString()}장) 에서 같은 자리 박스
        <b>${p.matched.toLocaleString()}</b>개를 찾았습니다.
        그중 <b>${p.to_change.toLocaleString()}</b>개를 ${esc(clsName(st.to))} 로 바꿉니다
        (이미 ${esc(clsName(st.to))}: ${p.already.toLocaleString()}개).</p>
      <p class="dim">바뀔 박스의 지금 클래스: ${fmt(p.by_class)}<br>
        분할: ${fmt(p.by_split)} &nbsp;·&nbsp; 상태: ${fmt(p.by_status)}</p>
      ${risky ? `<p class="warn">val·test 이미지 ${risky}장이 바뀝니다 — 그 분할의 점수가 움직입니다.</p>` : ""}`;
    $("#sp-apply").disabled = !p.to_change;
    $("#sp-list").disabled = !p.to_change;
  };

  $("#sp-iou").onchange = (e) => { st.iou = Number(e.target.value); preview(); };
  $("#sp-any").onchange = (e) => { st.any = e.target.checked; preview(); };
  $("#sp-list").onclick = () => {
    const ids = st.preview.ids;
    closeModal();
    openIds(ids).catch((err) => toast(`목록으로 열지 못했습니다: ${err.message}`, true));
  };
  $("#sp-apply").onclick = async () => {
    // 적용하는 동안 닫고 다른 창을 열었으면 그 창은 닫지 않는다(modalIs(dlg), V7[4] 와 같은 까닭)
    $("#sp-apply").disabled = true;
    try {
      const r = await api(`/api/images/${st.imageId}/same-place/apply`,
        // token — 미리 본 박스 그대로인지 서버가 견준다(수만 보면 다른 탭이 옮긴 박스로 미리 보지 않은 장을 바꿨다, 2026-12-12 리뷰 03)
        { method: "POST", body: { ...body(), expected: st.preview.to_change, ...(st.preview.token ? { token: st.preview.token } : {}),
                                  ...(st.toName != null ? { to_name: st.toName } : {}) } });
      if (modalIs(dlg)) closeModal();
      toast(`${r.changed.toLocaleString()}장을 바꿨습니다 — 되돌리려면 '변경 기록' → 일괄 수정 묶음`);
      loadState().catch(() => {});
      loadImageList().catch(() => {});
    } catch (err) {
      toast(err.message, true);
      if (modalIs(dlg)) preview();     // 대상이 바뀌었으면 새로 보여 준다(이 창이 그대로 열려 있을 때만 — 다시 연 창에 옛 대상을 그리지 않게)
    }
  };
  preview();
}

/* ───────────────────── 예측 비교 P ─────────────────────
 * 운영 모델을 지금 이미지에 돌려(서버 /predict, DB 에는 안 씀) 라벨과 어긋나는 곳을
 * 점선으로 겹쳐 보여 준다. 분류는 tools/label_qa.py 와 같은 규칙이다:
 *   빠짐  — 모델이 확신(≥0.5)하는데 근처에 라벨이 없다
 *   클래스 — 라벨과 크게 겹치는데(IoU≥0.5) 클래스가 다르다
 *   박스  — 같은 클래스인데 IoU 가 0.3~0.5 뿐이다
 *   못 봄 — 라벨이 있는데 모델이 거기서 아무것도 못 본다 (짧은 변 24px 미만은 뺀다)
 * **모델이 모르는 클래스의 라벨은 비교하지 않는다** — visible-3 은 pickup 을 모른다.
 * 비교는 브라우저에서 한다: 박스를 고칠 때마다 모델을 다시 돌리지 않게. */

const FIND = {
  MATCH: 0.5, NEAR: 0.3, HIGH: 0.5, MIN_SIDE: 24,
  label: { missing: "빠짐", class: "클래스", box: "박스", unseen: "못 봄" },
  color: { missing: "#ff6fe0", class: "#ffae52", box: "#57e2ff", unseen: "#ff6b6b" },
  accept: { missing: "추가", class: "바꾸기", box: "맞추기" },
};

function iouN(a, b) {
  const iw = Math.max(0, Math.min(a.cx + a.w / 2, b.cx + b.w / 2) - Math.max(a.cx - a.w / 2, b.cx - b.w / 2));
  const ih = Math.max(0, Math.min(a.cy + a.h / 2, b.cy + b.h / 2) - Math.max(a.cy - a.h / 2, b.cy - b.h / 2));
  const inter = iw * ih;
  const union = a.w * a.h + b.w * b.h - inter;
  return union > 0 ? inter / union : 0;
}

/** 라벨(S.boxes)과 예측(S.pred.preds)을 견줘 어긋나는 곳을 뽑는다. */
function computeFindings() {
  if (!S.pred || !S.cur) return [];
  const labels = S.boxes;
  const preds = S.pred.preds;          // 서버가 신뢰도 내림차순으로 준다
  const known = new Set(S.pred.model_classes);
  const W = S.cur.width, H = S.cur.height;
  const gHit = labels.map(() => false);
  const pHit = preds.map(() => false);
  // 가릴 영역에 반 이상 가려진 곳은 학습에서 빠지는 자리라 견주지 않는다 — 칠한 무리 속 사람을 '빠짐' 으로 띄우지 않게.
  // label_qa 처럼 **짝짓기 전부터** 없는 것으로 본다(번호는 S.boxes·preds 의 자리라 배열은 그대로 두고 건너뛴다) — 전에는 2·3단계에서만
  // 빼서, 가려진 라벨이 1단계에서 보이는 예측을 짝으로 가로채고 가려진 예측이 '못 봄' 을 지웠다(2026-12-12 리뷰)
  const hidden = (b) => S.masks.length > 0 && maskCover(b) >= MASK_DROP;
  const gOff = labels.map(hidden);
  const pOff = preds.map(hidden);

  // 1) 짝짓기: 같은 클래스끼리, 신뢰도 높은 예측부터. 모델이 모르는 클래스의 라벨은
  //    어느 클래스 예측과도 짝이 될 수 있다 (그 자리를 '빠짐' 으로 띄우지 않게) — 단 **같은 클래스 짝을 먼저** 찾고 없을 때만
  //    (더 많이 겹친 모르는 클래스 라벨이 같은 클래스 짝을 가로채 거짓 후보가 떴다. label_qa.analyze_image 와 같다)
  const pick = (p, ok) => {
    let best = -1, bestV = FIND.MATCH;
    labels.forEach((g, j) => {
      if (gHit[j] || gOff[j] || !ok(g)) return;
      const v = iouN(p, g);
      if (v >= bestV) { best = j; bestV = v; }
    });
    return best;
  };
  preds.forEach((p, i) => {
    if (pOff[i]) return;
    let best = pick(p, (g) => g.cls === p.cls);
    if (best < 0) best = pick(p, (g) => !known.has(g.cls));
    if (best >= 0) { gHit[best] = true; pHit[i] = true; }
  });

  const out = [];
  const used = new Set();
  // 2) 짝 없는 확신 예측
  preds.forEach((p, i) => {
    if (pHit[i] || p.conf < FIND.HIGH || pOff[i]) return;
    let jo = -1, io = 0, js = -1, is = 0;
    labels.forEach((g, j) => {
      if (gOff[j]) return;
      const v = iouN(p, g);
      if (g.cls === p.cls) { if (v > is) { is = v; js = j; } }
      else if (v > io) { io = v; jo = j; }
    });
    if (io >= FIND.MATCH) {
      if (!gHit[jo] && !used.has(jo) && known.has(labels[jo].cls)) {
        used.add(jo);
        out.push({ kind: "class", pred: i, label: jo, iou: io });
      }
      return;                                   // 다른 클래스로 잡힌 라벨 위의 가설 — 후보 아님
    }
    if (is >= FIND.NEAR) {
      if (!gHit[js] && !used.has(js)) {
        used.add(js);
        out.push({ kind: "box", pred: i, label: js, iou: is });
      }
      return;                                   // 군중 속 중복 예측
    }
    out.push({ kind: "missing", pred: i, label: -1, iou: Math.max(io, is) });
  });
  // 3) 모델이 아무것도 못 보는 라벨
  labels.forEach((g, j) => {
    if (gHit[j] || used.has(j) || !known.has(g.cls) || gOff[j]) return;
    if (Math.min(g.w * W, g.h * H) < FIND.MIN_SIDE) return;
    const best = preds.reduce((m, p, i) => (pOff[i] ? m : Math.max(m, iouN(p, g))), 0);
    if (best < FIND.NEAR) out.push({ kind: "unseen", pred: -1, label: j, iou: best });
  });
  return out.filter((f) => !S.predIgnore.has(findKey(f)));
}

/** '무시' 를 기억하는 키. 박스 번호는 고칠 때마다 밀리므로 좌표로 만든다. */
function findKey(f) {
  const r = (b) => (b ? [b.cx, b.cy, b.w, b.h].map((v) => v.toFixed(3)).join(",") : "-");
  return `${f.kind}|${r(S.pred.preds[f.pred])}|${r(S.boxes[f.label])}`;
}

function findText(f) {
  const p = S.pred.preds[f.pred], g = S.boxes[f.label];
  switch (f.kind) {
    case "missing": return `${clsName(p.cls)} ${p.conf.toFixed(2)} — 라벨 없음`;
    case "class":   return `${clsName(g.cls)} → ${clsName(p.cls)} ${p.conf.toFixed(2)}`;
    case "box":     return `${clsName(p.cls)} ${p.conf.toFixed(2)} · 겹침 ${f.iou.toFixed(2)}`;
    default:        return `${clsName(g.cls)} — 모델이 못 봄`;
  }
}

function updateFindings() {
  S.findings = S.predOn ? computeFindings() : [];
  if (S.findHot >= S.findings.length) S.findHot = -1;
  renderFindings();
}

function renderFindings() {
  const ul = $("#pred-list");
  ul.innerHTML = "";
  $("#pred-count").textContent = S.pred && S.findings.length ? String(S.findings.length) : "";
  if (!S.pred) {
    ul.innerHTML = `<li class="empty">${S.predLoading ? "예측 중…" : "예측이 없습니다"}</li>`;
    return;
  }
  if (!S.findings.length) {
    ul.innerHTML = '<li class="empty">라벨과 어긋나는 곳이 없습니다</li>';
    return;
  }
  S.findings.forEach((f, k) => {
    const li = document.createElement("li");
    li.className = k === S.findHot ? "hot" : "";
    li.innerHTML = `<span class="kind ${f.kind}">${FIND.label[f.kind]}</span><span class="txt"></span>`
      + (FIND.accept[f.kind] ? `<button class="btn ok">${FIND.accept[f.kind]}</button>` : "")
      + '<button class="btn no" title="이 이미지에서 이 항목을 숨깁니다">무시</button>';
    li.querySelector(".txt").textContent = findText(f);
    li.onmouseenter = () => { S.findHot = k; draw(); };
    li.onmouseleave = () => { S.findHot = -1; draw(); };
    li.onclick = (e) => {
      if (e.target.classList.contains("ok")) acceptFinding(f);
      else if (e.target.classList.contains("no")) ignoreFinding(f);
      else if (f.label >= 0) selectBox(f.label);
    };
    ul.appendChild(li);
  });
}

function drawFindings() {
  if (!S.pred || !S.findings.length) return;
  ctx.save();
  ctx.font = "11px 'Malgun Gothic', Consolas, monospace";
  const placed = [];
  S.findings.forEach((f, k) => {
    const b = f.kind === "class" || f.kind === "unseen" ? S.boxes[f.label] : S.pred.preds[f.pred];
    if (!b) return;
    const [ix, iy, iw, ih] = boxRect(b);
    const [x, y] = toScreen(ix, iy);
    const w = iw * S.view.scale, h = ih * S.view.scale;
    const hot = k === S.findHot;
    ctx.strokeStyle = ctx.fillStyle = FIND.color[f.kind];
    ctx.lineWidth = hot ? 3.5 : 2;
    ctx.setLineDash(hot ? [] : [7, 4]);
    ctx.strokeRect(x - 2, y - 2, w + 4, h + 4);
    // '못 봄' 은 오른쪽 목록의 글('car — 모델이 못 봄')을 그대로 붙이면 '못 봄: car — 모델이 못 봄' 으로 겹친다 — 캔버스에는 클래스만
    const t = f.kind === "unseen" ? `${FIND.label.unseen}: ${clsName(S.boxes[f.label].cls)}` : `${FIND.label[f.kind]}: ${findText(f)}`;
    const tw = ctx.measureText(t).width + 8;
    const [lx, ly] = placeFindLabel(x - 2, y - 2, w + 4, h + 4, tw, FIND_LABEL_H, canvas.clientWidth, canvas.clientHeight, placed);
    placed.push([lx, ly, tw, FIND_LABEL_H]);
    ctx.fillRect(lx, ly, tw, FIND_LABEL_H);
    ctx.fillStyle = "#14161a";
    ctx.fillText(t, lx + 4, ly + 11);
  });
  ctx.restore();
}

const FIND_LABEL_H = 15;

/** 예측 비교 꼬리표 자리 — 전에는 늘 박스 바로 아래라 붙은 박스끼리 꼬리표가 겹치고, 화면 맨 아래
 * 박스의 꼬리표는 캔버스 밖으로 나갔다. 박스 아래 → 위 순서로, 앞서 그린 꼬리표(placed — [x, y, w, h])와 겹치면 한 줄씩 비켜 보고,
 * 캔버스(W×H) 안에 든 첫 자리를 쓴다. 다 안 되면 박스 아래를 캔버스 안으로 밀어 넣는다. 좌표는 화면(CSS) 픽셀, (bx, by, bw, bh) 는
 * 그린 테두리. */
function placeFindLabel(bx, by, bw, bh, tw, th, W, H, placed) {
  const lx = Math.max(0, Math.min(bx, W - tw));
  const hit = (y) => placed.some(([px, py, pw, ph]) => lx < px + pw && px < lx + tw && y < py + ph && py < y + th);
  const inside = (y) => y >= 0 && y + th <= H;
  for (const [y0, step] of [[by + bh + 2, th + 1], [by - th - 2, -(th + 1)]]) {
    for (let k = 0, y = y0; k < 4; k++, y += step) {
      if (!inside(y)) break;
      if (!hit(y)) return [lx, y];
    }
  }
  return [lx, Math.max(0, Math.min(by + bh + 2, H - th))];
}

function acceptFinding(f) {
  // 승인처럼 이 이미지의 사진이 뜬 뒤에만 — 다음 장의 사진이 아직 받는 중인데 예측이 먼저 오면 A 가 사람이 보지 못한 박스를 넣었다
  // (A 키·목록의 ✓ 둘 다 여기를 지난다. 2026-12-09 Gemini 묶음 15 P3)
  if (!S.cur || S.imgId !== S.cur.id) {
    toast("이 이미지의 사진이 아직 화면에 없어 받지 않았습니다", true);
    return;
  }
  const p = f.pred >= 0 ? S.pred.preds[f.pred] : null;
  if (!p) return;
  pushUndo();
  let at;
  if (f.kind === "missing") {
    S.boxes.push({ cls: p.cls, cx: p.cx, cy: p.cy, w: p.w, h: p.h, conf: null, origin: "human", cls0: p.cls });
    at = S.boxes.length - 1;
  } else if (f.kind === "class") {
    Object.assign(S.boxes[f.label], { cls: p.cls, conf: null, origin: "human" });
    at = f.label;
  } else if (f.kind === "box") {
    Object.assign(S.boxes[f.label], { cx: p.cx, cy: p.cy, w: p.w, h: p.h, conf: null, origin: "human" });
    at = f.label;
  } else {
    S.undo.pop();
    return;
  }
  S.findHot = -1;
  markDirty();
  selectBox(at);
}

function ignoreFinding(f) {
  S.predIgnore.add(findKey(f));
  S.findHot = -1;
  updateFindings();
  draw();
}

/** P: 지금 이미지의 예측을 받는다. 화면('예측 중…')은 바로 바꾸고 요청은 delay 뒤에 보낸다 — P 를 켠 채 빨리 넘기면
 *  지나친 장마다 서버에서 추론이 쌓였다. 이미지 보기에서는 보내지 않는다 — 거기서 필터를 바꾸면 숨은
 *  라벨링의 첫 장마다 추론이 돌았다. 라벨링으로 돌아올 때 setView 가 다시 부른다. */
const PRED_DELAY = 200;
function fetchPreds(delay = PRED_DELAY) {
  clearTimeout(S._predTimer);
  if (!S.predOn || !S.cur) return;
  const id = S.cur.id, seq = ++S.predSeq;
  S.pred = null;
  S.predLoading = VIEW === "label";
  $("#pred-info").textContent = S.predLoading ? "예측 중…" : "";
  $("#pred-info").title = "";
  updateFindings();
  if (S.predLoading) S._predTimer = setTimeout(() => requestPreds(id, seq), delay);
}

async function requestPreds(id, seq) {
  // 그새 넘어갔거나 P 를 껐거나 다시 불렀으면(seq) 버린다 — 보내기 전에도, 받은 뒤에도
  const live = () => seq === S.predSeq && S.predOn && !!S.cur && S.cur.id === id;
  if (!live()) return;
  try {
    const r = await api(`/api/images/${id}/predict`);
    if (!live()) return;
    S.pred = r;
    $("#pred-info").textContent = `${r.weights} · ${r.device === "cpu" ? "CPU" : "GPU"} ${Math.round(r.ms)}ms`;
    $("#pred-info").title = (r.device === "cpu" ? "GPU 에서 학습·자동 라벨링이 도는 중이라 CPU 로 돌렸습니다.\n" : "")
      + (r.unknown_classes.length
        ? `이 모델은 ${r.unknown_classes.join("·")} 를 모릅니다 — 그 클래스의 라벨은 비교하지 않습니다.`
        : "");
  } catch (err) {
    if (live()) {
      $("#pred-info").textContent = "실패";
      toast(`예측 실패: ${err.message}`, true);
    }
  } finally {
    if (live()) {
      S.predLoading = false;
      updateFindings();
      draw();
    }
  }
}

function togglePred(on = !S.predOn) {
  S.predOn = on;
  try { localStorage.setItem("predOn", on ? "1" : "0"); } catch { /* 저장 못 해도 그만 */ }
  $("#btn-pred").classList.toggle("on", on);
  $("#pred-head").classList.toggle("hidden", !on);
  $("#pred-list").classList.toggle("hidden", !on);
  if (on) fetchPreds(0);        // 누른 것이니 기다리지 않는다
  else { clearTimeout(S._predTimer); S.pred = null; S.predLoading = false; S.findings = []; S.findHot = -1; draw(); }
}

/** 서버에서 박스가 바뀌었을 때(일괄 수정·되돌리기) 지금 이미지의 박스를 다시 읽는다.
 *  상태·우선순위·정보 줄·목록의 그 줄도 서버 값으로 맞춘다(2026-12-09, Gemini 리뷰 묶음 15) — '미라벨로' 묶음을 되돌리면 서버는 그
 *  장을 검수 대기로 돌리는데, 전에는 박스만 다시 읽어 화면은 미라벨인 채로 '미라벨로' 단추가 숨고 정보 줄·목록의 박스 수가 옛 값이었다.
 *  열었을 때의 박스 수(S.loadedCount — 저장 표시가 '박스 3→0' 처럼 줄어든 것을 알린다)도 다시 읽은 수로.
 *  **받는 사이 또 고쳤으면 박스·영역·버전은 덮지 않는다**(2026-12-18 외부 리뷰 P2-02 — 전에는 그 수정이 되돌리기 칸째 말없이 사라졌다).
 *  화면의 버전이 옛 것이니 그 수정의 저장은 서버가 그새 이 장을 바꿨으면 충돌로 막히고(사람이 고른다 — resolveConflict), 안 바꿨으면
 *  그냥 저장된다. 상태는 사람이 고치는 값이 아니니 맞춘다. 늦게 온 더 옛 버전의 답도 쓰지 않는다. */
async function reloadCurrentBoxes() {
  if (!S.cur || !(await saveBeforeLeaving())) return;
  const cur = S.cur, id = cur.id, edits = S.rev;
  const meta = await api(`/api/images/${id}`);
  if (S.cur !== cur || meta.rev < cur.rev) return;      // 다른 이미지로 갔거나 이 장을 새로 받았다 · 이 답 뒤에 저장했다
  S.cur.status = meta.status;
  const row = S.images.find((im) => im.id === id);
  if (row) row.status = meta.status;
  renderStatusButtons();
  renderImgMeta(meta);
  if (S.rev !== edits) return;
  S.cur.rev = meta.rev;     // 다시 읽은 박스의 편집 버전 — 다음 저장이 이것과 견준다
  S.cur.uncertainty = meta.uncertainty;
  S.loadedCount = meta.boxes.length;
  setRowBoxes(id, meta.boxes.length, meta.uncertainty);
  S.boxes = meta.boxes.map((b) => ({ ...b, cls0: b.cls }));
  polyCancel("그리던 다각형을 버렸습니다 (서버에서 다시 읽음)");
  S.masks = (meta.masks || []).map(maskFromWire);
  S.maskPoly = !!meta.mask_poly;
  S.masksTouched = false;
  S.sel = -1;
  S.msel = -1;
  S.undo = [];
  renderMaskTemplates();
  setHistCount(meta.n_history);
  refresh();
  if (S.histOpen) loadHistory();
}

/* ───────────────────────── 데이터 로딩 ───────────────────────── */

// 필터 칸 목록(loadCameras·loadDomains·loadSplits·loadTags·loadWorks)마다 마지막에 건 요청 — 그 응답만 쓴다.
// 같은 목록을 연달아 받으면 응답이 뒤바뀌어 올 수 있고, 그러면 늦게 온 옛 응답이 필터 칸의 장수를 옛 값으로 덮었다.
const LIST_LAST = {};

function listRequest(name, url) {
  return (LIST_LAST[name] = api(url));
}

/** 이 요청 뒤에 같은 목록을 또 걸었는가 — 그렇다면 그 마지막 요청이 끝날 때까지 기다린 뒤 true (부르는 쪽이 `await
 *  loadWorks()` 뒤에 S.works 를 읽으므로, 옛 요청도 새 목록이 들어온 뒤에 돌아가야 한다). */
async function listStale(name, req) {
  if (LIST_LAST[name] === req) return false;
  while (LIST_LAST[name] !== req) {
    req = LIST_LAST[name];
    await req.catch(() => {});
  }
  return true;
}

/** 상단 수치·클래스 목록을 다시 받는다. `lists: false` 면 필터 칸의 장수 목록 다섯 개는 다시 받지 않는다(박스만 바뀐 저장). */
async function loadState({ lists = true } = {}) {
  // 마지막에 건 것의 답만 쓴다. 클래스 목록을 서버 응답으로 바꾸는 다른 곳(클래스 더하기·지우기)도 이 번호를 올린다 — 그보다 먼저
  // 건 요청의 답은 옛 목록일 수 있다. 전에는 늦게 온 그 답이 방금 더한 클래스를 목록에서 빼고 고른 클래스를 앞 번호로 당겨, 다음에
  // 그린 박스가 말없이 다른 클래스로 저장됐다. 필터 칸의 장수 목록은 따로 받으니 버린 때도 받는다
  const seq = ++S.stateSeq;
  const st = await api("/api/state");
  if (seq !== S.stateSeq) {
    if (lists) loadFilterLists();
    return;
  }
  const old = S.classes;
  S.classes = st.classes;
  S.classBoxes = st.class_boxes || [];
  // 화면에서 지울 수 없는 클래스(설정 파일·class_map — 2026-12-03). 옛 서버는 이 목록도 지우기 API 도 없다 → null(단추 없음)
  S.classLocked = Array.isArray(st.class_locked) ? new Set(st.class_locked) : null;
  S.confidentAt = st.confident_at;
  S.counts = st.counts;
  S.paths = st.paths || {};
  const c = st.counts;
  // 좁은 창에서는 .minor(검수 끝·미라벨·건너뜀)가 먼저 빠진다 — style.css .counts. 빠져도 전부는 title 로 본다
  $("#counts").innerHTML =
    `<span>검수 대기 <b>${c.pending}</b></span>` +
    // 검수 끝(작업 배치의 '모아서 한꺼번에' — 아직 데이터셋에 넣지 않은 것)은 있을 때만. 옛 서버는 이 수를 주지 않는다
    (c.reviewed ? `<span class="minor" title="검수는 끝났지만 아직 데이터셋(승인)에 넣지 않은 이미지">검수 끝 <b>${c.reviewed}</b></span>` : "") +
    `<span title="데이터셋에 든 이미지 — 학습·분할·내보내기는 이것만 씁니다">승인됨 <b>${c.approved}</b></span>` +
    `<span class="minor">미라벨 <b>${c.unlabeled}</b></span>` +
    `<span class="minor">건너뜀 <b>${c.skipped}</b></span>` +
    (c.trashed ? `<span class="trash-count">휴지통 <b>${c.trashed}</b></span>` : "");
  $("#counts").title = [`검수 대기 ${c.pending}`, c.reviewed ? `검수 끝 ${c.reviewed}` : "", `승인됨 ${c.approved}`,
    `미라벨 ${c.unlabeled}`, `건너뜀 ${c.skipped}`, c.trashed ? `휴지통 ${c.trashed}` : ""].filter(Boolean).join(" · ");
  $("#btn-predict").disabled = false;
  $("#btn-predict-tiles").disabled = false;
  const pm = predictMenuText(c);
  $("#btn-predict").textContent = pm.plain;
  $("#btn-predict-tiles").textContent = pm.tiles;
  $("#btn-predict-tiles").title = tilesTitle(st.tiles);
  // 없어진 클래스는 선택에서 뺀다(받아 둔 목록의 조건·지금 고른 클래스도) — 클래스 칸이 고른 줄을 맞게 그리도록 그리기 전에
  const gone = dropGoneClasses(old);
  renderClassList();
  renderClassFilter();      // 클래스가 바뀌면(스캔·클래스 추가) 필터 목록도 다시 그린다
  const note = noteGoneClasses(gone);     // 다른 곳에서 지운 클래스 — 필터에서 뺐거나 고른 클래스가 바뀌었으면 알린다
  if (note) toast(note, true);
  if (lists) loadFilterLists();
  noteQueue(st.queue, st.job);
  if (st.job && st.job.status === "running" && !S.jobPoll) watchJob(st.job.id);
  noteDequeued(st.dequeued, st.job);
  queuePollNext();
}

/** 필터 칸의 장수 목록 다섯 — 기다리지 않는다(실패해도 검수는 되어야 한다). loadState 가 부른다. */
function loadFilterLists() {
  loadCameras();      // 스캔으로 새 카메라가 들어올 수 있다
  loadDomains();
  loadSplits();       // 학습·split 이 미배정을 배정하면 바뀐다
  loadTags();
  loadWorks();        // 작업 배치 — 넣기·스캔으로 생기고, 상태를 바꿀 때마다 장수가 바뀐다
}

/** 이어서 학습할 체크포인트가 있을 때만 버튼을 보여준다.
 *
 * 페이지를 열 때와 작업이 끝날 때만 부른다(WSL 버튼과 같다). 예전에는 loadState 에서 불러
 * 박스를 저장할 때마다 서버가 runs/ 의 체크포인트(last.pt 여러 개)를 열었다 — 한 번에
 * 0.24~0.36초 (2026-09-24 측정). 체크포인트는 학습이 끝나거나 멈출 때만 바뀐다. */
async function refreshResumeButton() {
  const btn = $("#btn-resume");
  try {
    const p = await api("/api/resume-point");
    S.resume = p.available ? p : null;
  } catch {
    S.resume = null;
  }
  btn.classList.toggle("hidden", !S.resume);
  if (S.resume) {
    btn.textContent = `이어서 학습 (${S.resume.epoch}/${S.resume.total})`;
    btn.title = S.resume.summary;
  }
  syncModelDot();
}

/** '모델' 메뉴 단추의 점 — 이어서 학습할 것이 있으면 메뉴를 열지 않아도 보이게. */
function syncModelDot() {
  const any = ["#btn-resume", "#btn-resume-wsl"].some((s) => !$(s).classList.contains("hidden"));
  $("#model-dot").classList.toggle("hidden", !any);
}

/** 상태가 '지정한 id' 면 정렬·클래스·카메라·도메인·분할·태그 필터를 끈다(id 목록은 그것들을 보지 않는다).
 *  openIds 가 목록을 못 받아 상태를 되돌릴 때도 부른다. */
function syncListControls() {
  const ids = $("#filter-status").value === "ids";
  $("#filter-order").disabled = ids;   // 지정한 id 는 넣은 순서 그대로
  $("#cf-toggle").disabled = ids;      // id 목록은 클래스 필터를 무시한다
  $("#filter-camera").disabled = ids;  // 카메라 필터도 마찬가지
  $("#filter-domain").disabled = ids;
  $("#filter-split").disabled = ids;
  $("#filter-work").disabled = ids;    // 작업 배치 필터도 (id 목록은 배치를 보지 않는다)
  tagFilter?.setDisabled(ids);
  if (ids) $("#cf-panel").classList.add("hidden");
  renderFilterSummary();
}

/** 목록을 묶음 단위로 다시 구성한다. keepOpen 에 있는 묶음 번호는 열린 채로 둔다. */
async function loadImageList(keepOpen = null) {
  // '전체' 는 묶음 하나에 다 담는다 (2026-11-03 사용자 요청)
  const chunkValue = $("#chunk-size").value;
  const size = chunkValue === "all" ? 1e9 : Number(chunkValue) || 500;
  syncListControls();

  const openBefore = keepOpen ?? new Set(
    S.chunks.filter((c) => c.open).map((c) => c.start)
  );

  // 마지막으로 부른 것만 반영한다 — 필터를 빨리 바꾸면 늦게 온 앞 응답이 목록을 덮거나, 그새 바뀐 S.chunks 의 번호로 묶음을 받다
  // TypeError 가 났다. 밀린 호출은 지금 목록을 그대로 돌려준다
  const seq = ++S.listSeq;
  // 첫 페이지를 받아 전체 개수를 알아낸다. 밀린 호출의 실패도 버린다 — 전에는 앞 요청이 늦게 실패하면 그 오류가 부른 쪽
  // (reloadList)으로 가, 새 요청이 이미 그린 목록 옆에서 '목록을 받지 못했습니다' 를 띄우고 칸을 앞 조건으로 되돌렸다
  // (2026-12-09 Gemini 묶음 15 P2-14)
  let first;
  try {
    first = await api(listUrl(size, 0));
  } catch (err) {
    if (seq !== S.listSeq) return S.images;
    throw err;
  }
  if (seq !== S.listSeq) return S.images;
  S.total = first.total;
  S.missingIds = first.missing || [];

  S.chunks = [];
  for (let start = 0; start < S.total; start += size) {
    S.chunks.push({
      start,
      end: Math.min(start + size, S.total),
      open: false,
      images: [],
    });
  }
  if (S.chunks.length) {
    S.chunks[0].images = first.images;
  }

  // 이전에 열려 있던 묶음을 복원. 아무것도 없으면 첫 묶음만 연다.
  const wanted = openBefore.size ? openBefore : new Set([0]);
  for (let i = 0; i < S.chunks.length; i++) {
    if (!wanted.has(S.chunks[i].start)) continue;
    try {
      if (!S.chunks[i].images.length) await fetchChunk(i);
    } catch (err) {
      if (seq !== S.listSeq) return S.images;   // 밀린 호출의 실패 — 위와 같다
      throw err;
    }
    if (seq !== S.listSeq) return S.images;     // 받는 사이 새 목록 요청이 왔다 — 그쪽이 그린다
    S.chunks[i].open = true;
  }
  if (!S.chunks.some((c) => c.open) && S.chunks.length) S.chunks[0].open = true;

  S.images = flatImages();
  S.listAt = listControls();                     // 이 목록을 받은 조건 — reloadList 가 저장을 못 했을 때 칸을 이리로 되돌린다
  renderImageList();
  renderEmptyHint();                             // 열린 이미지가 없을 때만 — 왜 비었는지가 목록·필터로 바뀐다
  if (VIEW === "gallery") await galleryLoad();   // 두 보기는 같은 필터를 쓴다 — 다시 받을 때 함께
  return S.images;
}

/** 저장하지 못한 수정이 있으면 알리고 false. 넘어가면 그 수정은 사라지므로 멈춘다. */
async function saveBeforeLeaving() {
  if (await flushSave()) return true;
  if (S.conflict && S.cur && S.conflict.id === S.cur.id) {
    toast("다른 탭과 충돌해 저장하지 않은 수정이 있어 넘어가지 않았습니다 — 아래 '충돌' 표시를 눌러 고르세요", true);
    return false;
  }
  toast("저장하지 못한 수정이 있어 넘어가지 않았습니다. 서버를 확인한 뒤 다시 시도하세요.", true);
  return false;
}

/** 아래 단추를 지금 이미지의 상태에 맞춘다. 상태를 바꾸고 그 이미지에 머물 때(묶음의 마지막 장)도 부른다 —
 *  휴지통으로 보낸 채 머물면 '승인' 이 그대로 보였다. */
function renderStatusButtons() {
  const status = S.cur ? S.cur.status : null;
  const skipBtn = $("#btn-skip");
  if (status === "pending") {
    skipBtn.innerHTML = '건너뛰기 <kbd>S</kbd>';
    skipBtn.title = "이 이미지를 '건너뜀'으로 표시하고 다음으로 — 한 번 묻습니다";
  } else {
    skipBtn.innerHTML = '다음 <kbd>S</kbd>';
    skipBtn.title = "상태를 바꾸지 않고 다음 이미지로";
  }
  renderFootDisabled();

  // 휴지통에 있는 이미지는 '비우기'를, 그 외에는 '휴지통'을 보여준다. '검수 대기로' 는 승인됨·건너뜀·휴지통일 때
  // (11-11 — 전에는 휴지통의 '복원' 이었다)
  const inTrash = status === "trashed";
  $("#btn-trash").classList.toggle("hidden", inTrash);
  $("#btn-to-pending").classList.toggle("hidden", !(status in BACK_TO_PENDING));
  $("#btn-unlabel").classList.toggle("hidden", status !== "pending");      // 검수 대기만 (unlabelCurrent)
  $("#btn-purge").classList.toggle("hidden", !inTrash);
  const approve = $("#btn-approve");
  approve.classList.toggle("hidden", inTrash);
  // 승인이 어디로 가는지를 단추에 적는다 (approveTarget) — '모아서 한꺼번에' 배치면 '검수 끝', 그 밖은 '승인'
  approve.innerHTML = `${approveText(S.cur)} <kbd>Space</kbd>`;
  approve.title = !S.cur ? "" : approveTarget(S.cur) === "reviewed"
    ? "이 이미지를 '검수 끝' 으로 표시하고 다음으로 — 이 작업 배치는 '모아서 한꺼번에' 라 데이터셋(승인)에는 아직 넣지 않습니다. 배치의 '데이터셋에 추가' 로 한꺼번에 넣습니다"
    : S.cur.status === "reviewed" ? "검수 끝인 이 이미지를 지금 데이터셋(승인)에 넣고 다음으로"
      : "이 이미지를 승인(데이터셋에 추가)하고 다음으로";
}

/** 열린 이미지가 없으면 아래 줄의 단추를 끈다 (2026-12-13 UI 리뷰 P2-1 — 빈 프로젝트에서도 승인·건너뛰기가 눌리는 것처럼 보였다).
 *  승인·휴지통은 열린 이미지가 있어야 하고, 이전·다음(건너뛰기)은 목록에 이미지가 있으면 첫 장을 연다(step)라 그때는 켜 둔다. 막는 것은
 *  원래 처리기(setStatus 등이 S.cur 를 본다)이고 이것은 보이기만 한다. 이미지를 열 때·비울 때(renderStatusButtons)와 목록이 올 때
 *  (renderEmptyHint) 부른다 — 첫 화면은 이미지를 한 번도 열지 않는다. */
function renderFootDisabled() {
  const noImage = !S.cur, noList = noImage && !(S.images && S.images.length);
  for (const [id, off] of [["#btn-approve", noImage], ["#btn-trash", noImage], ["#btn-prev", noList], ["#btn-skip", noList]]) {
    const b = $(id);
    if (b) b.disabled = off;
  }
}

/** 가운데 위의 이름·정보 줄. meta 는 서버가 준 그대로(GET /api/images/{id}) — S.cur 의 크기는 사진이 뜨면 화면 크기로
 *  바뀌므로(EXIF 회전) 그것으로 그리지 않는다. 이미지를 열 때와, 이름·카메라가 서버에서 바뀐 뒤(refreshCurMeta). */
function renderImgMeta(meta) {
  $("#img-name").textContent = shortName(meta.name);
  $("#img-name").title = meta.name;          // 원래 파일 이름 (shortName)
  $("#img-meta").textContent =
    `${meta.width}×${meta.height} · ${statusName(meta.status)} · ${meta.split || "미배정"} · 불확실도 ${meta.uncertainty}` +
    (meta.model_version ? ` · ${meta.model_version}` : "") +
    (meta.work ? ` · 작업 ${meta.work.id}` : "") +
    // 출처(docs/provenance.md): 시각은 카메라 현지 시각 그대로(시간대 표기는 뗀다)
    (meta.camera ? ` · 카메라 ${meta.camera}${meta.camera_place ? `(${meta.camera_place})` : ""}` +
      (meta.captured_at ? ` ${meta.captured_at.replace("T", " ").slice(0, 19)}` : " · 촬영 시각 모름") : "");
  // 위 줄에 그리는 도구가 온 뒤 좁은 창에서는 정보 줄이 줄임표로 잘린다 — 전체는 마우스를 올리면
  $("#img-meta").title = $("#img-meta").textContent;
}

// 이미지를 다시 열지 않고 맞추는 정보 칸 — 박스·영역·상태가 아닌 것(refreshCurMeta·syncCurrentAfterJob 이 함께 쓴다)
const CUR_META_KEYS = ["name", "path", "camera", "captured_at", "camera_place", "grp", "split", "work"];

/** 지금 이미지의 이름·카메라·촬영 시각이 서버에서 바뀐 뒤(카메라 옮기기 — gallery.js bulkCamera) 그 칸들만 다시 받는다.
 *  이미지를 다시 열지 않는다 — 박스·가릴 영역·되돌리기·확대는 그대로다(옮기기는 그것들을 바꾸지 않는다). */
async function refreshCurMeta() {
  if (!S.cur) return;
  const id = S.cur.id;
  const meta = await api(`/api/images/${id}`);
  if (!S.cur || S.cur.id !== id) return;          // 그새 다른 이미지로 갔다
  for (const k of CUR_META_KEYS) S.cur[k] = meta[k];
  renderMaskTemplates();
  renderImgMeta({ ...meta, status: S.cur.status });
}

/** 목록 줄·화살표·변경 기록에서 연다 — 받지 못하면 알린다(부르는 쪽이 기다리지 않는다). */
function openImage(id) {
  loadImage(id).catch((err) => toast(`이미지를 열지 못했습니다: ${err.message}`, true));
}

async function loadImage(id) {
  // 도는 동안을 센다(S.loading → imageLoading) — 저장 실패·요청 실패·다른 이미지에 밀림, 어느 길로 끝나도 내린다
  S.loading++;
  try {
    await loadImageNow(id);
  } finally {
    S.loading--;
  }
}

async function loadImageNow(id) {
  // 빨리 넘기면 여러 번이 겹친다. 마지막으로 부른 것만 반영한다 — 예전에는 늦게 온 앞 응답이 이겨, 마지막에
  // 누른 것과 다른 이미지가 열렸다
  const seq = ++S.loadSeq;
  if (!(await saveBeforeLeaving())) return;
  let meta;
  for (let k = 0; ; k++) {
    const seen = S.cur && S.cur.id === id ? S.cur.rev : undefined;      // 받기 직전 이 이미지의 화면 버전
    try {
      meta = await api(`/api/images/${id}`);
    } catch (err) {
      if (seq !== S.loadSeq) return;      // 그새 다른 이미지를 열었다 — 이 실패는 알릴 것이 없다
      throw err;
    }
    // 받아 오는 사이에 지금 이미지를 또 고쳤을 수 있다. 바꾸기 직전에 한 번 더 저장한다.
    if (seq !== S.loadSeq || !(await saveBeforeLeaving()) || seq !== S.loadSeq) return;
    // **같은 이미지를 다시 여는 중** 그 저장이 돌았으면(화면 버전이 바뀜) 받아 둔 meta 는 그 저장 전 것이다 — 한 번 더 받는다
    // (전에는 저장한 박스가 화면에서 사라지고 S.cur.rev 가 옛 값으로 돌아가 다음 저장이 제 수정과 충돌했다)
    if (!(S.cur && S.cur.id === id && S.cur.rev !== seen)) break;
    // 세 번 받는 동안 매번 또 고쳐 저장했다 — 받아 둔 것은 그 저장보다 옛것이다. 지금 화면이 방금 저장한 그대로(버전도 그 저장의
    // 답)이니 화면을 둔다(2026-12-20 4차 전체 리뷰 P3-02: 전에는 세 번째의 옛 meta 를 그대로 써서 마지막 수정이 화면에서 사라지고
    // 버전도 옛 값으로 돌아가 다음 저장이 제 수정과 충돌했다)
    if (k >= 2) return;
  }
  S.cur = meta;
  // 연 그림의 DB 원시 크기 — 저장에 실어 그새 잘라 낸 그림에 옛 좌표를 쓰지 않게(saveBoxes). S.cur 의 width·height 는 사진이 뜬 뒤
  // 화면 크기로 바뀐다(onload)
  S.cur.rawSize = [meta.width, meta.height];
  S.conflict = null;        // 새로 받은 것(rev 포함)이 기준이다 — 앞 이미지·앞 버전의 충돌은 끝났다
  S.dirtyClasses = null;
  // 이번에 연 사진이 뜰 때까지(onload) 승인·그리기를 막는다 — 같은 이미지를 다시 열어도(작업 뒤 syncCurrentAfterJob)
  // 새 박스가 그려지기 전에 Space 가 승인하지 않게
  S.imgId = null;
  S.imgPending = meta;      // 아래 onload·onerror 가 내린다 — 그때까지 누르고 있는 ↑·↓ 는 기다린다 (step)
  // cls0 = 열었을 때의 클래스. '같은 자리 일괄 수정' 이 원래 클래스로 짝을 찾는 데 쓴다.
  // 저장 페이로드에는 들어가지 않는다 (saveBoxes 가 필드를 골라 보낸다).
  S.boxes = meta.boxes.map((b) => ({ ...b, cls0: b.cls }));
  S.sel = -1;
  // 사진이 뜰 때까지 오른쪽 목록은 비운다 — 전에는 앞 이미지의 줄이 남아, 그 ✕ 가 새 이미지의 박스를 지웠다.
  // 새 목록은 onload 의 refresh 가 그린다(목록의 크기 글자는 사진 크기가 있어야 한다)
  $("#box-list").innerHTML = "";
  polyCancel("그리던 다각형을 버렸습니다 (다른 이미지를 엶)");
  S.masks = (meta.masks || []).map(maskFromWire);       // 옛 서버(영역 모름)면 비어 있다
  S.msel = -1;
  S.masksTouched = false;
  S.maskPoly = !!meta.mask_poly;                        // 다각형을 모르는 옛 서버면 다각형을 시작하지 않는다
  renderMaskTemplates();
  S.undo = [];
  S.dirty = false;
  S.loadedCount = meta.boxes.length;
  S.ghost = null;
  S.history = [];
  setHistCount(meta.n_history);
  if (S.histOpen) { renderHistory(); loadHistory(); }
  S.pred = null;
  S.findings = [];
  S.predIgnore = new Set();
  S.findHot = -1;
  fetchPreds();             // P 가 켜져 있을 때만, 잠깐 뒤에 (fetchPreds)

  renderStatusButtons();

  renderImgMeta(meta);
  renderDomainBar();
  renderTagList();
  $("#save-state").textContent = "";
  $("#save-state").className = "save-state";
  $("#empty-hint").classList.add("hidden");
  if (S.listDone != null && S.listDone !== id) closeListDone();     // 끝 안내는 그 장에만(renderListDone)

  const img = new Image();
  img.onload = () => {
    // 빨리 넘기면 앞 이미지가 늦게 도착할 수 있다. 지금 이미지가 아니면 버린다(같은 이미지를 다시 열었으면 뒤의 것만).
    if (S.cur !== meta) return;
    S.imgPending = null;
    // 화면 좌표는 **브라우저가 그린 크기**로 계산한다. EXIF 회전이 있는 사진은 DB 크기
    // (회전 전 원시 크기, 예: 4000x3000)와 브라우저가 그린 크기(3000x4000)가 뒤바뀌어
    // 찌그러져 보였다. 박스는 정규화 좌표이고 학습(Ultralytics)도 회전을 적용한 화면
    // 기준이라, 이 크기로 그리면 라벨 값은 그대로 두고 모양만 바로잡힌다
    // (정사각이 아닌 4장: id 1050·1126·1692·3181).
    S.cur.width = img.naturalWidth || S.cur.width;
    S.cur.height = img.naturalHeight || S.cur.height;
    S.img = img; S.imgId = id; S.pendingFit = true; fitView(); refresh();
  };
  img.onerror = () => {
    if (S.cur !== meta) return;
    S.imgPending = null;
    // 앞 장 사진을 남겨 두면 그 위에 이 이미지의 박스가 그려지고 Space 가 이 이미지를 승인했다.
    // 비워서 빈 화면으로 두고(승인·그리기는 막힌다 — setStatus·mousedown), 오른쪽 박스 목록은 이 이미지 것으로.
    S.img = null; S.imgId = null;
    refresh();
    toast("이미지를 불러오지 못했습니다 — 승인은 막고, 건너뛰기·휴지통은 됩니다.", true);
  };
  // 예전 스키마에서는 id 가 재사용됐다(CLAUDE.md 함정 11). URL 에 갱신 시각을 붙여 캐시를
  // 가른다. 서버도 Cache-Control: no-cache 를 보내지만, 그 헤더가 없던 시절에 이미 캐시된
  // 항목은 브라우저가 서버에 묻지도 않고 내주므로 URL 자체가 달라져야 한다.
  const ver = encodeURIComponent(meta.updated_at || "");
  img.src = url(`/api/images/${id}/file${ver ? `?v=${ver}` : ""}`);

  markCurrent();
}

/* ───────────────────────── 검수 동작 ───────────────────────── */

/** 상태를 바꾸고 다음 이미지로. status=null 이면 상태는 그대로 두고 넘어가기만 한다.
 *  하나가 끝나기 전에 들어온 것(연타)과 Q·W·E·T·새로 고침이 도는 동안 들어온 것은 버린다(navBusy) — 예전에는 Space 를
 *  누르고 있으면 겹쳐 돌아, 화면에 뜨지도 않은 다음 이미지까지 승인됐다. 실패도 알린다 — 예전에는 묻혔다. */
async function setStatus(status) {
  if (!S.cur || navBusy()) return;
  // 승인(Space·Enter·승인 단추)은 '모아서 한꺼번에' 인 작업 배치에서는 먼저 '검수 끝'(reviewed)으로 간다 (approveTarget). **사람이 봤다는 표시이기는 마찬가지라 아래의 승인 전 확인은 둘 다에 건다** — 사진이 뜨기 전·그리던
  // 다각형·겹친 박스·자동 라벨링이 그새 넣은 박스. 검수 끝은 나중에 보지 않고 한꺼번에 승인으로 올라가기 때문이다.
  const approving = status === "approved";
  if (approving && S.cur.status === "trashed") {
    toast("휴지통 이미지는 [검수 대기로] 되돌린 뒤 승인하세요", true);
    return;
  }
  if (approving && S.imgId !== S.cur.id) {
    toast("이 이미지의 사진이 아직 화면에 없어 승인하지 않았습니다 (받는 중이거나 받지 못했습니다)", true);
    return;
  }
  // 그리던 다각형은 아직 영역이 아니다 — 승인하면 덮으려던 자리가 칠해지지 않은 채 학습에 들어간다
  if (approving && S.poly) {
    toast("그리던 다각형이 있습니다 — Enter 로 닫거나 Esc 로 버린 뒤 승인하세요", true);
    return;
  }
  // 가릴 영역 사각형을 끄는 중도 같다 (키는 rectKey 가 먼저 막는다. 여기는 다른 길에서 오는 승인)
  if (approving && rectDrawing()) {
    toast("사각형을 끄는 중입니다 — 마우스를 놓은 뒤 승인하세요", true);
    return;
  }
  if (approving) status = approveTarget(S.cur);
  S.statusBusy = true;
  try {
    await setStatusNow(status, approving);
  } catch (err) {
    toast(`${status ? "상태는 바꿨지만 " : ""}다음 이미지로 넘어가지 못했습니다: ${err.message}`, true);
  } finally {
    S.statusBusy = false;
  }
}

/** approving — 승인 동작인가(상태가 approved 든 '검수 끝' reviewed 든, setStatus 가 정한다). 승인 전 확인을 여기에 건다. */
async function setStatusNow(status, approving = status === "approved") {
  const id = S.cur.id;
  // 저장에 실패한 채로 승인하면 화면과 다른 박스가 학습에 들어간다.
  if (!(await saveBeforeLeaving())) return;
  // 저장을 기다리는 사이 다른 이미지로 갔으면(↑·↓·목록 클릭) 멈춘다 — 그 이미지를 대신 승인하지 않게
  if (!S.cur || S.cur.id !== id) {
    if (status) toast("저장하는 사이 다른 이미지로 넘어가 상태를 바꾸지 않았습니다", true);
    return;
  }
  // 자동 라벨링이 도는 중이면 승인 전에 서버의 박스를 한 번 더 본다 — 보는 사이 작업이 이 이미지에 박스를 넣었으면
  // 사람이 보지 않은 박스가 승인된다. 작업이 끝난 뒤는 syncCurrentAfterJob 이 맞춘다.
  // 이 확인이 실패하면 상태는 아직 그대로다 — 여기서 알리고 멈춘다(setStatus 의 '상태는 바꿨지만 …' 은 보낸 뒤의 실패만 — 전에는 이
  // 확인의 실패에도 그 글이 떠 승인된 줄 알았다, 2026-12-09 Gemini 묶음 15 P3)
  if (approving && S.jobKind === "predict") {
    try {
      const now = await api(`/api/images/${id}`);
      if (!S.cur || S.cur.id !== id) return;
      if (!sameBoxes(now.boxes, S.boxes)) {
        await loadImage(id);          // 못 읽으면 아래 catch 가 '상태를 바꾸지 않았습니다' 로 알린다 — '다시 읽었으니' 를 먼저 띄우지 않는다
        toast("자동 라벨링이 그새 이 이미지에 박스를 넣었습니다 — 다시 읽었으니 확인한 뒤 승인하세요", true);
        return;
      }
    } catch (err) {
      toast(`자동 라벨링 중이라 서버의 박스를 다시 보려다 실패해 상태를 바꾸지 않았습니다: ${err.message}`, true);
      return;
    }
  }
  const before = S.images.map((im) => im.id);

  if (approving) {
    const overlaps = selfOverlaps();
    if (overlaps.length) {
      const lines = overlaps.slice(0, 5).map(([i, j, v]) =>
        `  ${clsName(S.boxes[i].cls)} · ${clsName(S.boxes[j].cls)}  (IoU ${v.toFixed(2)})`);
      const msg = `같은 자리에 박스가 겹쳐 있습니다 ${overlaps.length}쌍:\n${lines.join("\n")}\n\n`
        + "같은 물체를 두 번 그렸다면 하나를 지우세요. 오토바이와 탄 사람처럼 진짜로 겹친 것이면 "
        + "그대로 승인해도 됩니다.\n\n그래도 승인할까요?";
      if (!confirm(msg)) return;
    }
  }

  if (status) {
    let res;
    try {
      // 이 화면이 본 편집 버전을 함께 보낸다 — 그 사이 다른 탭·작업이 바꿨으면 서버가 409 로 막는다
      res = await api(`/api/images/${id}/status`, { method: "POST", body: { status, rev: curRev() } });
    } catch (err) {
      if (isConflict(err)) {
        // 배치가 그새 '모아서 한꺼번에' 로 바뀌었으면(서버가 승인을 막았다 — 2026-12-18 2차 리뷰 P2-02) 다시 읽은 단추가 '검수 끝' 이 된다
        const why = err.data && err.data.hold
          ? "이 이미지의 작업 배치가 '모아서 한꺼번에' 로 바뀌어 승인하지 않았습니다"
          : "다른 탭이나 작업이 이 이미지를 먼저 바꿔 상태를 바꾸지 않았습니다";
        const then = err.data && err.data.hold ? "'검수 끝' 으로 다시 누르세요" : "확인한 뒤 다시 누르세요";
        // 다시 읽기가 실패하면 그렇게 말한다 — 전에는 그 실패가 setStatus 의 '상태는 바꿨지만 다음 이미지로 넘어가지 못했습니다' 로
        // 떠, 상태가 바뀐 줄 알았다(Gemini 2차 리뷰)
        if (S.cur && S.cur.id === id) {
          try {
            await loadImage(id);
          } catch (e2) {
            toast(`${why} — 다시 읽지도 못했습니다(${e2.message}). 목록에서 이 이미지를 다시 여세요`, true);
            return;
          }
        }
        toast(`${why} — 다시 읽었으니 ${then}`, true);
        return;
      }
      toast(`상태를 바꾸지 못했습니다: ${err.message}`, true);
      return;
    }
    // 상태는 바로 바꾼다 — 휴지통으로 보낸 뒤 Space 가 승인하지 않게(setStatus 가 S.cur.status 를 본다).
    // **단추는 아직 그리지 않는다**(2026-12-01 사용자): 여기서 그리면 상태판·목록을 다시 받고 다음 장이 뜰 때까지 휴지통 자리에
    // '휴지통 비우기'(원본까지 영구 삭제를 묻는 단추)가, 승인 뒤에는 '검수 대기로' 가 넘어가는 장에 떠 있었다. 다음 장으로 가면
    // 그 장의 단추를 loadImage 가 그리고, 이 장에 머물면(묶음의 마지막·다음 장을 못 받음) 아래 finally 가 새 상태로 그린다.
    if (S.cur && S.cur.id === id) {
      S.cur.status = status;
      if (Number.isInteger(res.rev)) S.cur.rev = res.rev;
    }
    try {
      await loadState();
      // 다시 받으면 그새 필터에 맞지 않게 된 줄(Q·W·E·T)도 함께 빠진다. 보던 자리는 화면에서 그대로
      const after = before.slice(before.indexOf(id) + 1);
      await keepCurrentRow(async () => {
        await loadImageList();
        await openChunkWith(after);       // 넘어갈 줄이 닫힌 묶음으로 밀렸으면 펼친다
      }, () => nextAfter(id, before));
      await advanceFrom(id, before);
    } finally {
      if (S.cur && S.cur.id === id) renderStatusButtons();
    }
    return;
  }
  await advanceFrom(id, before);
}

/** 다시 받기 전 목록 before(id 순서)에서 id 뒤에 있던 줄 가운데 지금 목록에 남은 첫 줄의 id.
 * id 가 before 에 없으면 맨 앞부터 찾는다. */
function nextAfter(id, before) {
  const now = new Set(S.images.map((im) => im.id));
  return before.slice(before.indexOf(id) + 1).find((x) => now.has(x)) ?? null;
}

/** id 다음 이미지로. 목록을 다시 받았으면 before 에 다시 받기 전 순서를 준다. 예전에는 '빠졌으면
 * 같은 순번, 남았으면 한 칸 뒤' 로 골라, 그새 빠진 줄(필터에서 빠진 채 남겨 둔 줄, 2026-11-04)이
 * 앞에 있으면 그만큼 건너뛰었고 '최근 수정순' 에서 승인하면(맨 위로 옮겨 간다) 맨 위 둘째 줄로 갔다. */
async function advanceFrom(id, before = S.images.map((im) => im.id)) {
  // 그사이 사람이 다른 이미지로 갔으면 그대로 둔다 — 전에는 끝난 상태 바꾸기·태그가 보던 화면을 다음 장으로 끌고 갔다
  if (S.cur && S.cur.id !== id) return;
  const next = nextAfter(id, before);
  if (next != null) {
    await loadImage(next);
  } else if (S.images.length) {
    toast("이 묶음의 마지막입니다.");
  } else if (before.includes(id)) {
    // 보던 목록의 마지막 장을 끝내 목록이 비었다 — 토스트 대신 캔버스 위의 끝 안내(renderListDone, 2026-12-13 UI 리뷰 P1-2)
    S.listDone = id;
    renderEmptyHint();
  } else {
    toast("표시할 이미지가 없습니다.");
  }
}

/** 건너뛰기: 검수 대기 중인 이미지만 '건너뜀'으로 내리고, 그 외에는 단순히 다음으로.
 *  건너뜀으로 내릴 때는 한 번 묻는다(2026-11-11 사용자 요청) — 잘못 눌러도 보던 이미지가 건너뜀이 되어 넘어가지 않게.
 *  상태를 바꾸지 않는 '다음'(검수 대기가 아닐 때)은 ↓ 와 같아서 묻지 않는다. */
async function skipOrAdvance() {
  if (!S.cur || navBusy()) return;    // 도는 중이면 묻지 않는다 — 물어 놓고 setStatus 가 조용히 버리면 안 된다
  if (S.cur.status !== "pending") { await setStatus(null); return; }
  const id = S.cur.id;
  if (!confirm("이 이미지를 '건너뜀'으로 표시하고 다음으로 넘어갈까요?\n\n"
      + "건너뜀은 학습에 들어가지 않습니다. 나중에 [검수 대기로] 를 누르면 되돌릴 수 있습니다.")) return;
  if (!S.cur || S.cur.id !== id) return;
  await setStatus("skipped");
}

/** 승인됨·건너뜀·휴지통 이미지를 검수 대기로 되돌리고 다음으로 — 한 번 묻는다 (2026-11-11 사용자 요청. 전에는 휴지통의
 *  [복원] 만 있어서, 건너뜀·승인됨은 휴지통을 거쳐야 검수 대기로 돌아갔다). 박스·가릴 영역은 그대로다.
 *  승인을 풀면 다시 승인할 때까지 학습에서 빠진다. */
const BACK_TO_PENDING = {
  approved: "이 이미지의 승인을 풀고 검수 대기로 되돌립니다. 다시 승인할 때까지 학습에 들어가지 않습니다.",
  reviewed: "이 이미지의 '검수 끝' 을 풀고 검수 대기로 되돌립니다.",
  skipped: "이 이미지의 '건너뜀'을 풀고 검수 대기로 되돌립니다.",
  trashed: "이 이미지를 휴지통에서 꺼내 검수 대기로 되돌립니다.",
};
async function backToPending() {
  if (!S.cur || navBusy()) return;
  const id = S.cur.id, what = BACK_TO_PENDING[S.cur.status];
  if (!what) return;                  // 이미 검수 대기거나 미라벨이다 — 단추도 숨어 있다
  if (!confirm(`${what}\n박스는 그대로이고, 되돌린 뒤 다음 이미지로 넘어갑니다.\n\n되돌릴까요?`)) return;
  if (!S.cur || S.cur.id !== id) return;
  await setStatus("pending");
}

/** 검수 대기 이미지의 박스를 모두 지우고 미라벨로 보낸 뒤 다음으로 (2026-12-07 사용자 요청) — 한 번 묻는다. 가릴 영역·태그는
 *  그대로(사용자 결정). 서버(POST /api/bulk/unlabel)는 일괄 수정 묶음으로 남겨 상단 '변경 기록' 에서 되돌리면 박스와 함께 검수
 *  대기로 돌아온다. 이 화면이 본 편집 버전을 실어 그새 다른 탭·작업이 바꾼 박스를 보지 않은 채 지우지 않는다(409 면 다시 읽기).
 *  저장이 먼저다 — 저장을 못 하면 rev 가 맞지 않는다. 승인·건너뛰기와 겹치지 않게 S.statusBusy 를 함께 쓴다(navBusy). */
async function unlabelCurrent() {
  if (!S.cur || navBusy()) return;
  if (S.cur.status !== "pending") return;          // 단추도 숨어 있다
  if (panDrawing()) {
    toast("그리는 중입니다 — 끝내거나 버린 뒤 누르세요", true);
    return;
  }
  const id = S.cur.id;
  const n = S.boxes.length;
  if (!confirm(`이 이미지의 박스 ${n}개를 모두 지우고 미라벨로 보낼까요?\n\n`
      + "가릴 영역·태그는 그대로입니다. 보낸 뒤 다음 이미지로 넘어갑니다.\n"
      + "상단 '변경 기록' 의 일괄 수정에서 되돌리면 박스와 함께 검수 대기로 돌아옵니다.")) return;
  if (!S.cur || S.cur.id !== id || navBusy()) return;
  S.statusBusy = true;
  try {
    if (!(await saveBeforeLeaving())) return;
    if (!S.cur || S.cur.id !== id) {
      toast("저장하는 사이 다른 이미지로 넘어가 미라벨로 보내지 않았습니다", true);
      return;
    }
    const before = S.images.map((im) => im.id);
    let res;
    try {
      res = await api("/api/bulk/unlabel", { method: "POST", body: { ids: [id], rev: curRev() } });
    } catch (err) {
      if (isConflict(err)) {
        // 다시 읽기가 실패해도 처리 안 된 거부로 남기지 않는다(부르는 쪽이 기다리지 않는다 — Gemini 2차 리뷰)
        const why = "다른 탭이나 작업이 이 이미지를 먼저 바꿔 미라벨로 보내지 않았습니다";
        try {
          if (S.cur && S.cur.id === id) await loadImage(id);
          toast(`${why} — 다시 읽었으니 확인한 뒤 다시 누르세요`, true);
        } catch (e2) {
          toast(`${why} — 다시 읽지도 못했습니다(${e2.message}). 목록에서 이 이미지를 다시 여세요`, true);
        }
        return;
      }
      toast(`미라벨로 보내지 못했습니다: ${err.message}`, true);
      return;
    }
    if (!res.done || !res.done.includes(id)) {
      // 그새 검수 대기가 아니게 됐다 — 다시 읽어 지금 상태를 보인다
      const why = `검수 대기가 아니어서(지금 ${res.skipped && res.skipped[id] || "?"}) 미라벨로 보내지 않았습니다`;
      try {
        if (S.cur && S.cur.id === id) await loadImage(id);
        toast(`${why} — 다시 읽었습니다`, true);
      } catch (e2) {
        toast(`${why} — 다시 읽지도 못했습니다(${e2.message}). 목록에서 이 이미지를 다시 여세요`, true);
      }
      return;
    }
    if (S.cur && S.cur.id === id) {
      S.cur.status = "unlabeled";        // 바로 — 넘어가는 사이 Space 가 미라벨 장을 승인하지 않게(setStatusNow 와 같다)
      S.boxes = [];
      S.undo = [];
      S.sel = -1;
      refresh();
    }
    // 박스가 없던 장은 이력이 없어 되돌릴 묶음도 없다(서버 답의 batch 가 null) — 그때는 '변경 기록' 을 안내하지 않는다
    toast(res.batch ? `박스 ${res.boxes}개를 지우고 미라벨로 보냈습니다 — 되돌리기는 상단 '변경 기록'`
      : "미라벨로 보냈습니다 (지운 박스 없음)");
    try {
      await loadState();
      const after = before.slice(before.indexOf(id) + 1);
      await keepCurrentRow(async () => {
        await loadImageList();
        await openChunkWith(after);
      }, () => nextAfter(id, before));
      await advanceFrom(id, before);
    } catch (err) {
      toast(`미라벨로는 보냈지만 다음 이미지로 넘어가지 못했습니다: ${err.message}`, true);
    }
    // 그 장에 머물면(묶음의 마지막·다음 장을 못 받음) 다시 읽는다 — 답에는 새 편집 버전이 없어 그대로 두면 다음 저장이 409 다
    if (S.cur && S.cur.id === id) {
      try { await loadImage(id); } catch (err) { /* 단추만 맞춘다 */ }
      if (S.cur && S.cur.id === id) renderStatusButtons();
    }
  } finally {
    S.statusBusy = false;
  }
}

/** 지금 이미지가 아직 뜨는 중인가 — 정보를 받는 중이거나(loadImage), 받았는데 사진이 뜨지도 받지 못하지도 않았다. */
function imageLoading() {
  return S.loading > 0 || (!!S.cur && S.imgPending === S.cur);
}

/** ↑·↓ — 목록의 한 줄 위·아래 이미지로. held 는 키를 누르고 있어서 들어온 반복 입력이다.
 *  누르고 있으면 앞 장의 사진이 뜬 뒤에 다음 장으로 계속 넘어간다 (2026-11-12 사용자 요청). 그 전에는 반복 입력(약 33ms
 *  마다)이 올 때마다 넘기려 했는데, 이미지 정보를 받는 데 그보다 오래 걸려(실측 40~50ms) S.cur 가 바뀌기 전에 같은 장을
 *  또 요청하고 앞 요청은 버려져서(S.loadSeq), 누르고 있는 동안에는 처음 한 장 뒤로 더 넘어가지 않았다. 뜨는 중에 온 반복은
 *  버리고 다음 반복에서 다시 본다 — 입력이 올 때만 움직이므로 키에서 손을 떼면 그 자리에 선다. 목록 끝에서는 같은 장을
 *  다시 열지 않는다(반복 입력일 때 — 한 번 누른 것은 전처럼 다시 연다). */
function step(delta, held = false) {
  if (!S.images.length) return;
  if (held && imageLoading()) return;
  const idx = S.images.findIndex((im) => S.cur && im.id === S.cur.id);
  // 지금 이미지가 목록에 없으면(목록 밖에서 열었거나 빠졌다) 첫 줄로 — 예전에는 ↓ 가 둘째 줄로 갔다
  const next = idx < 0 ? 0 : Math.min(S.images.length - 1, Math.max(0, idx + delta));
  if (held && next === idx) return;
  openImage(S.images[next].id);
}

function setClass(i) {
  if (i < 0 || i >= S.classes.length) return;
  S.curClass = i;
  const b = S.sel >= 0 ? S.boxes[S.sel] : null;
  // 클래스를 실제로 바꿨을 때만 수정이다. 사람이 정한 클래스이므로 신뢰도도 지운다 — 예전에는
  // 옛 클래스의 신뢰도가 남아, 0.5 미만이면 점선으로 그려지고 검수 순서 점수에도 섞였다
  // (README 는 '수동' 이 된다고 적고 있었다, 2026-09-24). 같은 클래스를 다시 누르면 아무것도 안 한다.
  if (b && b.cls !== i) {
    const was = b.cls;
    pushUndo();
    const img = S.cur ? S.cur.id : null, mark = S.undoN;
    Object.assign(b, { cls: i, conf: null, origin: "human" });
    markDirty();
    // 고른 박스가 바뀌었음을 알린다(2026-12-13 UI 리뷰 P1-1 — 트럭을 그린 뒤 다음 차의 클래스를 고르려고 3 을 누르면 방금 그린
    // 트럭이 car 로 바뀌어 저장됐다. 동작은 그대로 두고, 대상은 클래스 칸 위(renderClassTarget)에도 적는다). 알림의 '되돌리기'
    // (12-14)는 이 바꾸기가 아직 되돌리기 맨 위일 때만 — 그 뒤에 다른 편집을 했거나 이미 되돌렸거나 다른 장이면 그것을 되돌리게 된다
    toast(`고른 박스: ${clsName(was)} → ${clsName(i)}`, false, {
      label: "되돌리기 (Ctrl+Z)",
      run: () => {
        if (S.cur && S.cur.id === img && S.undoN === mark && S.undo.length) undo();
        else toast("이미 되돌렸거나 그 뒤에 다른 편집이 있어 되돌리지 않았습니다 — Ctrl+Z 로 차례로 되돌리세요");
      },
    });
  }
  refresh();
}

/** 클래스 칸 위의 한 줄 — 숫자 키(1–9)·클래스 줄 누르기가 무엇을 바꾸는가(2026-12-13 UI 리뷰 P1-1). 박스를 골랐으면 그 박스를
 *  바꾼다(강조 + Esc 안내), 안 골랐으면 새로 그릴 박스의 클래스를 고른다. 이름은 사람이 적으니 글자로만. draw 가 그릴 때마다
 *  부른다 — 같으면 쓰지 않는다. */
function renderClassTarget() {
  const el = $("#cls-target");
  if (!el) return;
  const b = S.sel >= 0 ? S.boxes[S.sel] : null;
  const what = !S.classes.length ? "클래스가 없습니다"
    : b ? `선택한 박스 수정 중 · ${clsName(b.cls)}` : `새 박스 클래스 · ${clsName(S.curClass)}`;
  const label = el.querySelector(".ct-what");
  if (label.textContent === what && el.classList.contains("editing") === !!b) return;
  label.textContent = what;
  el.classList.toggle("editing", !!b);
  el.title = b
    ? "박스를 고른 동안 숫자 키(1–9)나 클래스 줄을 누르면 그 박스의 클래스가 바뀌고 저장됩니다(Ctrl+Z 로 되돌리기). Esc 로 고르기를 풀면 새로 그릴 박스의 클래스를 고릅니다"
    : "숫자 키(1–9)나 클래스 줄을 누르면 새로 그릴 박스의 클래스를 고릅니다. 박스를 고른 동안에는 그 박스의 클래스를 바꿉니다";
  // 집중 모드에서는 오른쪽 칸이 숨으니 같은 글을 캔버스 왼쪽 아래에도(style.css .focus-info — 집중 모드에서만 보인다)
  const fi = $("#focus-info");
  if (fi) {
    fi.querySelector(".fi-cls").textContent = what;
    fi.classList.toggle("editing", !!b);
  }
}

/** 집중 모드 (2026-12-13 UI 리뷰 2단계 — 사용자 '집중 모드 하나', 키 `) — 라벨링에서 왼쪽 목록과 오른쪽 칸을 숨겨 가운데를 넓힌다
 *  (1024px 창에서 맞춘 배율이 31% 라 원본 32px 차가 10px 로 보였다). 숨기는 것은 CSS(body.focus-mode)이고 캔버스는 ResizeObserver 가
 *  다시 맞춘다. 키는 그대로 다 듣는다 — 숫자 키의 대상은 캔버스 왼쪽 아래(#focus-info), 배율은 오른쪽 아래. 정한 것은 이 브라우저에
 *  남는다(목록 폭처럼 모든 프로젝트 같음). 패널을 다시 보일 때는 목록의 지금 줄로 내린다(숨은 동안의 scrollIntoView 는 먹지 않는다). */
const FOCUS_KEY = "focusMode";
function setFocusMode(on) {
  document.body.classList.toggle("focus-mode", on);
  const btn = $("#btn-focus");
  btn.classList.toggle("on", on);
  btn.textContent = on ? "패널 보기" : "집중";
  btn.title = on
    ? "집중 모드 끄기 (`) — 왼쪽 목록과 오른쪽 칸을 다시 보입니다"
    : "집중 모드 (`) — 왼쪽 목록과 오른쪽 칸을 숨겨 이미지를 크게 봅니다. 단축키는 그대로 다 됩니다";
  try {
    if (on) localStorage.setItem(FOCUS_KEY, "1");
    else localStorage.removeItem(FOCUS_KEY);
  } catch { /* 저장 못 해도 그만 */ }
  if (!on) markCurrent();
}
const focusMode = () => document.body.classList.contains("focus-mode");

/* ───────────────────────── 작업(job) ───────────────────────── */

async function startJob(kind, body = {}) {
  try {
    const res = await api(`/api/jobs/${kind}`, { method: "POST", body });
    // 배치 자동 라벨링은 다른 작업이 돌면 서버가 대기열에 세운다(res.queued) — 그때는 작업 칸을 열지 않고 알리기만 한다
    if (res.queue) noteQueue(res.queue, res.queued ? S.jobNow : res);
    const note = queuedNote(res);
    if (note) toast(note);
    // 서 있던 항목이 답을 받기 전에 빠졌으면(다른 탭이 빼기) 따라갈 작업이 없다 — watchJob(undefined) 를 부르지 않는다(Gemini 묶음 15 P3)
    if (res.queued || res.id == null) { queuePollNext(); return; }
    $("#job").classList.remove("hidden");
    watchJob(res.id);
  } catch (err) {
    toast(err.message, true);
  }
}

/** 작업을 건 답의 알림 — 대기열에 섰다(앞 작업이 끝나면 시작)·같은 배치가 이미 돌거나 서 있다. 그냥 시작했으면 "". */
function queuedNote(res) {
  if (!res) return "";
  const which = (wb) => (wb != null ? `작업 ${wb}의 자동 라벨링` : "자동 라벨링");
  if (res.already === "running") return `${which(res.work_batch)}이 이미 도는 중입니다`;
  const q = res.queued;
  if (!q) return "";
  if (res.already === "waiting") return `${which(q.work_batch)}은 이미 대기열 ${q.position}번째에 있습니다`;
  return `${which(q.work_batch)}을 대기열 ${q.position}번째에 넣었습니다 — 앞 작업이 끝나면 이어서 시작합니다`;
}

/** 대기열과 지금 도는 작업을 받아 둔다(배치 카드의 '대기 중(N번째)'·'자동 라벨링 중'). 바뀌었으면 작업 배치 보기를 다시 그리고
 *  참을 돌려준다. 옛 서버는 queue 를 주지 않는다 → 빈 대기열. */
function noteQueue(queue, job) {
  const q = Array.isArray(queue) ? queue : [];
  const now = job && job.status === "running" ? job : null;
  const sig = JSON.stringify([q.map((x) => [x.id, x.position]), now ? [now.id, now.kind, now.work_batch ?? null] : null]);
  const changed = sig !== S.queueSig;
  for (const x of q) S.queueSeen.add(x.id);     // 서 있는 것을 보았다 — 시작해 끝나면 noteDequeued 가 알린다
  S.queue = q;
  S.jobNow = now;
  S.queueSig = sig;
  if (changed && VIEW === "work" && typeof workRender === "function") workRender();
  return changed;
}

/** 대기열이 남았는데 이 탭이 따라가는 작업이 없으면(다른 프로젝트가 GPU 를 쓰는 동안 서 있다 — 그 작업은 이 탭의 작업 칸에 안 뜬다)
 *  3초 뒤 상태를 다시 받는다 — 서 있던 것이 시작하면 loadState 가 작업 칸으로 따라간다. */
function queuePollNext() {
  clearTimeout(S.queuePoll);
  S.queuePoll = null;
  if (S.queue.length && !S.jobPoll) S.queuePoll = setTimeout(() => loadState({ lists: false }).catch(() => {}), 3000);
}

/** 이 탭이 서 있는 것으로 본 항목이 시작해 이미 끝났으면 알린다(`/api/state` 의 dequeued — 대기열에서 시작한 최근 작업, jobs.from_queue).
 *  상태는 3초마다(또는 앞 작업이 끝날 때) 받으므로, 그 사이 시작해 빨리 실패한 작업은 받을 때 이미 '실패' 라 작업 칸이 따라가지
 *  않았고 아무것도 뜨지 않았다(2026-12-07 리뷰). 지금 작업(cur)이면 작업 칸으로 따라가 결과를 그리고(watchJob — 끝난 작업이면 한 번
 *  받아 알리고 목록을 다시 받는다), 그 뒤 다음 항목이 이어 시작해 지금 작업이 아니게 된 것은 알림만 띄운다. 도는 것은 위의 감시가
 *  따라가니 알린 것으로 친다. 옛 서버는 dequeued 를 주지 않는다 → 아무것도 안 한다. */
function noteDequeued(list, cur) {
  if (!Array.isArray(list)) return;
  for (const j of [...list].sort((a, b) => a.id - b.id)) {
    if (j.queued_id == null || !S.queueSeen.has(j.queued_id)) continue;
    S.queueSeen.delete(j.queued_id);
    if (j.status === "running") continue;
    if (cur && cur.id === j.id) {
      if (!S.jobPoll) { watchJob(j.id); continue; }
      if (S.jobWatchId === j.id) continue;    // 이 작업을 보는 감시가 끝 알림을 낸다
      // 감시가 아직 앞 작업에 붙어 있다(그 마지막 tick 전에 이 작업이 시작·끝났다) — 그 감시는 앞 작업만 알리니 여기서 알린다
      // (2026-12-07 Gemini 묶음 13: 지우기만 하고 둘 다 건너뛰어 알림이 사라졌다). 목록은 앞 감시의 끝 처리가 다시 받는다.
    }
    toast(j.status === "error" ? `실패: ${jobTitle(j)} — ${j.error}` : `${jobTitle(j)} 완료`, j.status === "error");
  }
}

/** 이미지를 바꾸는 작업 — 끝나면 지금 이미지를 서버와 맞춘다(syncCurrentAfterJob). 학습·스캔·내보내기는 보던 이미지를
 *  바꾸지 않아 넣지 않는다 — 학습까지 넣으면 긴 학습이 끝나는 순간 편집 중이던 되돌리기·확대가 날아간다. */
const IMAGE_JOBS = new Set(["predict", "purge", "tidy"]);

/** 두 박스 목록이 같은가(순서까지). 서버가 다시 잘라 넣으며 생기는 부동소수 잡음은 같은 것으로 본다(store._box_key 와 같은 뜻). */
function sameBoxes(a, b) {
  const near = (x, y) => (x == null || y == null ? (x ?? null) === (y ?? null) : Math.abs(x - y) < 1e-6);
  return a.length === b.length && a.every((p, i) => {
    const q = b[i];
    return p.cls === q.cls && (p.origin || "human") === (q.origin || "human")
      && ["cx", "cy", "w", "h", "conf"].every((k) => near(p[k], q[k]));
  });
}

/* ── 빈 화면 안내 (GPT-6.2 Astra 제안 — 사용자 '3·4번부터') ──────────────────────
 * 전에는 늘 '목록이 비었다면 폴더 스캔 → 학습 → 자동 라벨링' 한 줄이라, 이미지 넣기·영상 캡처로 넣는 사람, 필터로 0장이 된
 * 사람, 작업 배치를 끝낸 사람에게 맞는 다음 할 일이 아니었다. 왜 비었는지에 맞춘 글과 단추 하나둘을 낸다. */

// 빈 화면이 견주고 권하는 상태와 그 이름 — 차례가 권하는 차례다(상태 칸 #filter-status 의 글과 같다)
const EMPTY_STATUS = [["pending", "검수 대기"], ["unlabeled", "미라벨"], ["reviewed", "검수 끝"], ["approved", "승인됨"], ["skipped", "건너뜀"], ["trashed", "휴지통"]];

/** 상태 값(pending 등)의 화면 이름 — 상태 칸(#filter-status)의 글과 같다(EMPTY_STATUS). 모르는 값은 그대로. 정보 줄·이미지 보기의 미리 보기가
 *  쓴다(2026-12-13 UI 리뷰 P2-2 — 전에는 그 둘에 'pending' 이 영어 그대로 나왔다). */
function statusName(s) {
  const hit = EMPTY_STATUS.find(([k]) => k === s);
  return hit ? hit[1] : String(s ?? "");
}

/** 가운데가 빈 때의 안내 {text, actions: [[할 일, 단추 글]]} — 할 일은 emptyAction 이 받는다. 차례로 본다: 목록에 이미지가
 *  있다(고르기만) → DB 에 이미지가 하나도 없다(넣는 길 셋) → 작업 배치 필터(그 배치로·필터 풀기) → 다른 필터(필터 풀기) →
 *  그 상태의 이미지만 없다(이미지가 있는 상태로 — 많아야 둘). c = {total: 지금 목록의 장수, counts: /api/state 의 상태별 장수
 *  (못 받았으면 null), f: filterState(), work: 거른 배치의 줄(S.works) 또는 null, noneKey: '배치 없음' 의 값, projects: 프로젝트 수}.
 *  화면에 넣는 것은 renderEmptyHint 다(글자로만 — 이름이 든다).
 *  이미지가 하나도 없으면 첫 화면이다(2026-12-13 UI 리뷰 P2-1 — 사용자 '첫 실행 화면'): 제목(title)을 달고, 이미지·폴더 가져오기는
 *  작업 배치로 가면서 바로 파일 고르기를 연다(전에는 작업 배치로만 가서 '이미지 넣기' 를 한 번 더 눌러야 했다). 앞의 big 개가 큰
 *  단추이고 첫째가 주 동작이다(emptyHintNodes). 프로젝트가 둘 이상이면 다른 프로젝트 열기(위쪽 프로젝트 고르기)도. */
function emptyHint(c) {
  if (c.total > 0) return { text: "왼쪽 목록에서 이미지를 고르세요.", actions: [] };
  const counts = c.counts;
  const all = counts ? EMPTY_STATUS.reduce((n, [s]) => n + (counts[s] || 0), 0) : null;
  if (all === 0) {
    return {
      title: "첫 작업을 시작하세요",
      text: "아직 이미지가 없습니다. 이미지나 영상을 가져오면 자동 라벨링과 검수를 시작할 수 있습니다 — 가져온 묶음은 작업 배치가 "
        + "됩니다. 이미지 폴더에 이미 넣어 두었으면 폴더 스캔으로 읽습니다.",
      actions: [["files", "＋ 이미지 가져오기"], ["dir", "폴더 가져오기"], ["capture", "영상에서 뽑기"], ["scan", "폴더 스캔"],
        ...(c.projects > 1 ? [["projects", "다른 프로젝트 열기"]] : [])],
      big: 3,
    };
  }
  const f = c.f;
  const name = (EMPTY_STATUS.find(([s]) => s === f.status) || [])[1];
  const what = name ? `'${name}' 이미지` : f.status === "ids" ? "지정한 id 의 이미지" : "이미지";
  if (f.work) {
    const label = f.work === c.noneKey ? "작업 배치가 없는 이미지" : c.work ? workLabel(c.work) : `작업 ${f.work}`;
    const finished = !!c.work && workTodo(c.work) === 0;
    const done = finished ? " — 이 배치는 할 일을 다 끝냈습니다" : "";
    // 다 끝낸 배치면 할 일이 남은 다음 배치를 바로 연다(2026-12-14 UI 리뷰 P1-2 '다음 작업 열기') — 작업 배치 화면의 차례(새것
    // 먼저)로 이 배치 다음 것, 없으면 맨 앞. 이름은 단추의 설명(title)에만 — 사람이 적어 길 수 있다
    const open = finished ? (c.works || []).filter((b) => b.total > 0 && workTodo(b) > 0 && String(b.id) !== String(c.work.id)) : [];
    const at = (c.works || []).indexOf(c.work);
    const next = open.find((b) => c.works.indexOf(b) > at) || open[0];
    const go = next ? [[`open-work:${next.id}`, `다음 작업 열기 (작업 ${next.id})`,
      `${workLabel(next)} — 할 일 ${workTodo(next).toLocaleString()}장`]] : [];
    return { text: `${label} 가운데 ${what}가 없습니다${done}.`, actions: [...go, ["work", "작업 배치로"], ["clear", "필터 풀기"]] };
  }
  const t = f.tagF;
  if (f.classes.length || f.empty || f.camera || f.domain || f.split || t.inc.length || t.exc.length || t.none) {
    return { text: `걸어 둔 필터에 맞는 ${what}가 없습니다.`, actions: [["clear", "필터 풀기"]] };
  }
  const others = counts ? EMPTY_STATUS.filter(([s]) => s !== f.status && counts[s] > 0).slice(0, 2) : [];
  const tip = f.status === "pending" && counts && counts.unlabeled > 0
    ? " 미라벨 이미지는 모델 메뉴의 자동 라벨링으로 검수 대기에 올립니다." : "";
  return {
    text: `${what}가 없습니다.${tip}`,
    actions: others.map(([s, nm]) => [`status:${s}`, `${nm} ${counts[s].toLocaleString()}장 보기`]),
  };
}

/** 빈 화면 안내를 지금 목록·필터에 맞춘다 — 목록을 받을 때(loadImageList·renderImageList), 지금 이미지를 비울 때(clearCurrent),
 *  작업 배치의 장수가 올 때(loadWorks). 둘 중 보이는 쪽에 낸다: 열린 이미지가 없으면 가운데(#empty-hint), 있으면(가운데 안내가
 *  숨어 있다) 빈 목록의 줄(li.list-empty — 그 줄은 목록이 빌 때만 있다). 가운데에 낼 때 목록의 줄은 짧은 한 줄로 둔다(같은
 *  글을 두 번 쓰지 않게). */
function renderEmptyHint() {
  const f = filterState();
  const work = f.work ? S.works.find((x) => String(x.id) === f.work) || null : null;
  const h = emptyHint({ total: S.total, counts: S.counts || null, f, work, works: S.works, noneKey: S.workNoneKey,
    projects: S.projectCount || 0 });
  renderListDone(h, work);
  renderFootDisabled();
  if (!S.cur) $("#empty-hint").replaceChildren(...emptyHintNodes(h));
  const row = $("#image-list li.list-empty");
  if (!row) return;
  if (S.cur) {
    row.replaceChildren(...emptyHintNodes(h));
  } else {
    const plain = document.createElement("div");
    plain.className = "empty-text";
    plain.textContent = "해당 상태의 이미지가 없습니다";
    row.replaceChildren(plain);
  }
}

/** 끝 안내 (2026-12-13 UI 리뷰 P1-2) — 보던 목록의 마지막 장을 끝내 목록이 비었을 때(advanceFrom 이 S.listDone 에 그 장을 적는다)
 *  캔버스 위쪽에 띄운다. 전에는 왼쪽 목록은 '다 끝냄' 안내, 가운데는 방금 승인한 장, 아래는 '승인 후 다음', 토스트는 '표시할 이미지가
 *  없습니다' 라 끝났는지 헷갈렸다. 마지막 장은 그대로 보이고, 그동안 승인 단추는 숨고(done-hide) Space·Enter 는 승인하지 않는다
 *  (onKeydown — 모아서 한꺼번에 배치의 '검수 끝' 장을 한 번 더 누른 Space 가 데이터셋에 올리지 않게). 글과 단추는 빈 화면 안내 h
 *  (emptyHint)와 같다 — 배치를 다 끝냈는지·필터에 맞는 장만 다 봤는지도 거기서 가른다. 다른 장을 열면(또는 × 로) 닫는다.
 *  **목록이 다시 차도 끝낸 그 장을 보는 동안은 닫지 않고 제목만 바꾼다** — 전에는 닫아서 승인 단추가 돌아와, 그새 자동 라벨링·다른 탭이
 *  배치에 장을 더하면 한 번 더 누른 Space 가 그 '검수 끝' 장을 데이터셋에 올렸다(2026-12-18 Gemini 리뷰). ↓ 는 새 목록의 첫 장으로 간다.
 *  renderEmptyHint 가 부른다(목록·배치 장수가 올 때마다 고쳐 그린다). 배치 이름은 사람이 적으니 글자로만. */
function renderListDone(h, work) {
  if (S.listDone == null) return;
  if (!S.cur || S.cur.id !== S.listDone) { closeListDone(); return; }
  const box = $("#list-done");
  if (!box) return;
  const c = (work && work.counts) || {};
  const done = !!work && workTodo(work) === 0;
  box.querySelector(".ld-title").textContent = S.total > 0 ? "✓ 이 장까지 다 봤습니다 — 목록에 새 이미지가 들어왔습니다"
    : done ? "✓ 이 작업 배치의 할 일을 다 끝냈습니다" : "✓ 이 목록의 이미지를 다 봤습니다";
  const parts = [["approved", "승인됨"], ["reviewed", "검수 끝"], ["skipped", "건너뜀"], ["pending", "검수 대기"], ["unlabeled", "미라벨"],
    ["trashed", "휴지통"]].filter(([k]) => c[k] > 0).map(([k, nm]) => `${nm} ${c[k].toLocaleString()}`);
  const total = Object.values(c).reduce((n, v) => n + (Number(v) || 0), 0);
  const left = c.reviewed > 0 && !c.pending && !c.unlabeled
    ? ` — 검수 끝 ${c.reviewed.toLocaleString()}장은 작업 배치의 '데이터셋에 추가' 로 넣습니다` : "";
  box.querySelector(".ld-sub").textContent = work ? `${workLabel(work)} · ${total.toLocaleString()}장 중 ${parts.join(" · ")}${left}` : "";
  box.querySelector(".ld-body").replaceChildren(...emptyHintNodes(h));
  box.classList.remove("hidden");
  $("#btn-approve").classList.add("done-hide");
}

/** 끝 안내를 닫는다 — 다른 장을 열었거나(loadImageNow) 사람이 × 를 눌렀을 때. 승인 단추도 돌려놓는다. */
function closeListDone() {
  S.listDone = null;
  $("#list-done")?.classList.add("hidden");
  $("#btn-approve")?.classList.remove("done-hide");
}

/** emptyHint 의 글과 단추를 마디로 — 글은 글자로만 넣는다(배치 이름은 사람이 적는다). 단추는 emptyAction 으로. */
function emptyHintNodes(h) {
  const text = document.createElement("div");
  text.className = "empty-text";
  text.textContent = h.text;
  const head = [];
  if (h.title) {                              // 첫 화면의 제목 (emptyHint)
    const t = document.createElement("div");
    t.className = "empty-title";
    t.textContent = h.title;
    head.push(t);
  }
  if (!h.actions.length) return [...head, text];
  const row = document.createElement("div");
  row.className = "empty-actions";
  h.actions.forEach(([act, label, title], i) => {
    const b = document.createElement("button");
    // 첫 화면은 앞의 big 개를 큰 단추로(첫째가 주 동작), 나머지는 작게
    b.className = i < (h.big || 0) ? (i === 0 ? "btn btn-primary" : "btn") : "btn btn-sm";
    b.textContent = label;
    if (title) b.title = title;                 // 다음 작업 단추의 배치 이름 (emptyHint)
    b.onclick = () => emptyAction(act);
    row.append(b);
  });
  return [...head, text, row];
}

/** 빈 화면 단추의 할 일(emptyHint 의 actions) — 메뉴·필터의 같은 일을 부른다. 이미지·폴더 가져오기는 작업 배치의 파일 고르기를
 *  **이 누름 안에서** 연다(브라우저는 사람이 누른 그 처리 안에서만 파일 창을 연다 — 보기를 바꾸는 await 뒤면 막힌다). 고른 파일은
 *  작업 배치의 넣기 칸으로 간다(work.js 의 #wk-files·#wk-dir change). 프로젝트 고르기는 이 누름이 문서까지 올라가 메뉴를 닫은 뒤에 연다. */
function emptyAction(act) {
  if (act === "files" || act === "dir") {
    $(act === "files" ? "#wk-files" : "#wk-dir").click();
    return setView("work");
  }
  if (act === "projects") {
    setTimeout(() => $("#projects .menu-btn")?.click(), 0);
    return undefined;
  }
  if (act === "work") return setView("work");
  // 다음 작업 열기 — 배치 칸의 '열기' 와 같은 길(저장 먼저·첫 할 일 상태로 — work.js workOpen). 첫 장이 열리면 끝 안내가 닫힌다
  if (act.startsWith("open-work:")) return workOpen(act.slice("open-work:".length));
  if (act === "capture") return setView("capture");
  if (act === "scan") return startJob("scan");
  if (act === "clear") return clearFilters();
  if (act.startsWith("status:")) {
    $("#filter-status").value = act.slice("status:".length);
    return reloadList();
  }
  return undefined;
}

/** 지금 이미지를 비운다(지워진 이미지 — syncCurrentAfterJob). 남은 수정·되돌리기·예측·사진도 함께 버린다. */
function clearCurrent() {
  clearTimeout(S._saveTimer);
  clearTimeout(S._predTimer);
  Object.assign(S, {
    cur: null, boxes: [], sel: -1, undo: [], dirty: false, dirtyClasses: null, img: null, imgId: null,
    masks: [], msel: -1, masksTouched: false, poly: null,
    ghost: null, history: [], pred: null, predLoading: false, findings: [], findHot: -1,
  });
  $("#img-name").textContent = "";
  $("#img-name").title = "";
  $("#img-meta").textContent = "";
  $("#img-meta").title = "";
  $("#save-state").textContent = "";
  $("#save-state").className = "save-state";
  $("#empty-hint").classList.remove("hidden");
  renderEmptyHint();
  setHistCount(0);
  if (S.histOpen) renderHistory();
  renderStatusButtons();
  renderDomainBar();
  renderTagList();
  refresh();
  markCurrent();
}

/** 이미지를 바꾸는 작업(자동 라벨링·휴지통 비우기·정리)이 끝난 뒤 지금 이미지를 서버와 맞춘다. 예전에는
 *  목록만 다시 받아, 지운 이미지가 화면에 남거나(박스를 그리면 저장이 404 로 막혀 새로 고쳐야 했다) 자동 라벨링이 보던
 *  미라벨 이미지에 넣은 박스가 화면에 없어, 사람이 보지 않은 박스가 Space 로 승인됐다.
 *  - 남은 수정은 먼저 저장한다(사람이 마지막에 본 것이 이긴다). 저장하지 못했는데 이미지가 남아 있으면 그대로 둔다.
 *  - 이미지가 없어졌으면(404) 남은 수정은 둘 곳이 없으니 버리고 지금 목록의 첫 장으로.
 *  - 박스·상태가 서버와 다르면 다시 연다. 같으면 손대지 않는다(되돌리기·확대를 지킨다). */
async function syncCurrentAfterJob() {
  if (!S.cur) return;
  const id = S.cur.id;
  await flushSave();
  let meta = null;
  try {
    meta = await api(`/api/images/${id}`);
  } catch (err) {
    if (err.status !== 404) throw err;
  }
  if (!S.cur || S.cur.id !== id) return;          // 그새 다른 이미지로 갔다
  if (!meta) {
    const lost = S.dirty;
    clearCurrent();
    toast(`보던 이미지(id ${id})가 지워져 ${S.images.length ? "첫 장을 엽니다" : "비웠습니다"}`
      + (lost ? " — 저장하지 못한 수정은 버렸습니다" : ""), lost);
    if (S.images.length) await loadImage(S.images[0].id);
    return;
  }
  if (S.dirty) return;      // 저장하지 못했다(알림은 saveBoxes 가 띄웠다) — 수정을 잃지 않게 그대로 둔다
  // 가릴 영역도 견준다 — 전에는 박스·상태만 보고 버전을 받아, 다른 탭·영역 템플릿이 바꾼 영역을 보지 않은 채 승인하거나 다음 저장이
  // 그 영역을 지웠다
  // 그림의 크기가 바뀌었으면(그새 잘라 냄 — 박스·영역이 없는 장은 자른 뒤에도 '같다') 다시 연다: 사진·되돌리기가 옛 그림의 것이다
  // (2026-12-20 4차 전체 리뷰 P1-03 — 전에는 이름·버전만 받아 옛 사진 위에서 Ctrl+Z 가 자르기 전 좌표를 새 버전으로 저장했다)
  const sameFile = !Array.isArray(S.cur.rawSize) || (S.cur.rawSize[0] === meta.width && S.cur.rawSize[1] === meta.height);
  if (sameFile && meta.status === S.cur.status && sameBoxes(meta.boxes, S.boxes) && sameMasks(meta.masks, S.masks)) {
    // 박스·상태는 같아도 정리(tidy)가 파일을 옮겨 이름·경로가 바뀌었을 수 있다 — 정보 줄만 맞춘다(다시 열지 않는다:
    // 되돌리기·확대를 지킨다, refreshCurMeta 와 같은 칸). 전에는 그냥 돌아가 위의 이름이 옛 것으로 남았다
    let changed = false;
    for (const k of CUR_META_KEYS) {
      if (JSON.stringify(S.cur[k] ?? null) !== JSON.stringify(meta[k] ?? null)) { S.cur[k] = meta[k]; changed = true; }
    }
    // 작업이 같은 박스·상태로 다시 쓴 것(검수 대기를 다시 돌림)도 편집 버전은 오른다 — 남은 수정이 없고 박스·상태가 같으니
    // 그 버전을 받는다(안 받으면 다음 저장이 충돌로 막힌다, 2026-11-29)
    S.cur.rev = meta.rev;
    if (changed) {
      renderMaskTemplates();
      renderImgMeta({ ...meta, status: S.cur.status });
    }
    return;
  }
  await loadImage(id);
}

// 작업 칸 제목의 작업 이름
const JOB_NAME = { scan: "폴더 스캔", predict: "자동 라벨링", train: "학습", resume: "이어서 학습", train_wsl: "WSL 학습", resume_wsl: "WSL 이어하기", tidy: "정리", purge: "휴지통 비우기", export: "내보내기", camera_rename: "카메라 키 바꾸기", camera_move: "카메라 옮기기" };

/** 작업 칸 제목 — 작업 이름에 서버가 적은 범위를 붙인다(자동 라벨링의 '전체 미라벨'·'작업 3의 미라벨', 2026-11-29 GPT-6.2 Astra
 *  제안 1번 — 다른 보기로 가도 무엇이 도는지 알게). 범위를 모르는 옛 서버·다른 작업은 이름만. */
function jobTitle(job) {
  const name = JOB_NAME[job.kind] || job.kind;
  return job.scope ? `${name} — ${job.scope}` : name;
}

/** 위쪽 '모델' 메뉴의 자동 라벨링 두 줄에 범위를 적는다 — 이 메뉴는 작업 배치를 열어 두었어도 **프로젝트 전체**의 미라벨을
 *  돌린다(한 배치만은 작업 배치 카드의 자동 라벨링). 장수는 /api/state 의 미라벨 수(loadState 가 부른다, 2026-11-29 Astra 제안 1번). */
function predictMenuText(counts) {
  const n = counts && counts.unlabeled != null ? `${counts.unlabeled.toLocaleString()}장` : "";
  const scope = `전체 미라벨${n ? ` ${n}` : ""}`;
  return { plain: `자동 라벨링 — ${scope}`, tiles: `자동 라벨링 (타일) — ${scope}` };
}

/** '모델' 메뉴 '자동 라벨링 (타일)' 의 마우스 설명 — 문턱은 /api/state 의 tiles(지금 설정의 predict.tiles, server._tile_settings)로
 *  만든다(2026-12-13 UI 리뷰 P2-5: index.html 에 박아 둔 글이 12-12 에 확대 확인을 큰 사진에만 남긴 뒤에도 '모든 박스를 확인' 과
 *  옛 측정 수를 적고 있었다). 잰 수치(찾음·헛 박스·시간)는 README '타일 추론' 에만 둔다 — 데이터가 바뀌면 낡는다. 옛 서버·틀린
 *  설정(t 없음)이면 짧은 글. */
function tilesTitle(t) {
  const tail = "설정은 config.yaml 의 predict.tiles";
  if (!t) return `자동 라벨링을 타일 추론으로 — 멀리 있는 작은 물체를 더 잡습니다. ${tail}`;
  const small = t.small_px > 0 ? `조각에서 나온 작은 박스(긴 변 ${t.small_px}px 미만)만 더합니다` : "조각에서 나온 박스를 모두 더합니다";
  const zoom = "조각이 낸 박스를 저장 전에 원본 해상도로 확대해 다시 보고, 같은 자리에서 다시 나오지 않으면 버립니다";
  const verify = !(t.verify_px > 0) ? ""
    : t.verify_min_side > 0 ? ` 긴 변이 ${t.verify_min_side}px 이상인 큰 사진에서는 ${zoom}.` : ` ${zoom}.`;
  return `자동 라벨링을 타일 추론으로 — 이미지 통째에 더해, 긴 변이 ${t.min_side}px 넘는 이미지는 ${t.grid}×${t.grid} 조각으로도 `
    + `추론해 ${small}.${verify} 멀리 있는 작은 물체를 더 잡지만 헛 박스도 조금 늘고 시간이 더 걸립니다(잰 수치는 README '타일 추론'). ${tail}`;
}

/** 작업 칸 제목 옆의 학습 남은 시간 (사용자 요청) — 서버가 epoch 마다 어림한 글(eta.py 의 `text`)을 그대로 보인다.
 *  도는 학습에만 — 끝난 작업·남은 시간이 없는 작업(옛 서버 포함)은 비운다. */
function jobEtaText(job) {
  return job && job.status === "running" && job.eta && job.eta.text ? `· ${job.eta.text}` : "";
}

/** 끝난 작업의 알림 — { text, err(오류 모양), status(작업 칸에 남길 글, 없으면 '완료'·'실패' 그대로) }. 학습은 운영 가중치를 바꿨는지까지
 *  말한다. **못 올린 까닭(`model_problem` — best.pt 를 못 읽거나 클래스가 다르다, trainer.promote_if_finished)을 맨 먼저 본다** — 전에는
 *  '완료' 로만 떠, 새 모델인 줄 알고 옛 가중치로 자동 라벨링을 돌릴 수 있었다(2026-12-24 전체 리뷰). */
function jobEndNote(job) {
  if (job.status !== "done") return { text: `실패: ${job.error}`, err: true };
  const name = jobTitle(job), r = job.result || {};
  const how = r.stopped_early ? "중단됨" : "완료";
  if (r.promoted === false && r.model_problem) {
    return { text: `${name} ${how} — 운영 가중치는 바꾸지 않았습니다. ${r.model_problem}`, err: true, status: `${how} — 운영 가중치는 그대로` };
  }
  if (r.stopped_early) {
    return { text: `${name} ${how} — ${r.promoted ? "운영 가중치가 없어 이 결과를 올렸습니다" : "운영 가중치는 그대로입니다"}`, err: false };
  }
  // val 을 train 에서 빌린 학습은 끝까지 가도 운영 가중치가 있으면 올리지 않는다(trainer.promote_if_finished — 2026-12-13)
  const borrowedKept = r.val_borrowed && r.promoted === false;
  return { text: `${name} ${how}${borrowedKept ? " — val 을 train 에서 빌린 학습이라 운영 가중치는 그대로입니다" : ""}`, err: false };
}

/** 작업 칸 감시를 멈춘다 — 핸들을 비워야 loadState 가 다른 탭·CLI 가 시작한 다음 작업을 따라간다(전에는
 *  clearInterval 만 해 첫 작업 뒤로 `!S.jobPoll` 이 늘 거짓이었고, 자동 라벨링 중 승인 전 재확인(S.jobKind)도 꺼졌다). */
function stopJobPoll() {
  clearInterval(S.jobPoll);
  S.jobPoll = null;
  S.jobKind = null;
}

function watchJob(id) {
  stopJobPoll();
  const token = ++S.jobWatch;       // 이 감시의 번호 — 늦게 돌아온 앞 감시의 tick 이 새 감시를 끊거나 칸을 덮지 않게
  S.jobWatchId = id;                // 무엇을 보는 감시인가 — noteDequeued 가 이 감시에 알림을 맡겨도 되는지 본다
  $("#job").classList.remove("hidden");
  let ended = false;
  const tick = async () => {
    let job;
    try {
      job = await api(`/api/jobs/${id}`);
    } catch {
      if (token === S.jobWatch) stopJobPoll();
      return;
    }
    if (token !== S.jobWatch) return;
    S.jobKind = job.status === "running" ? job.kind : null;     // 도는 작업 — 자동 라벨링 중 승인 확인(setStatusNow)
    noteQueue(job.queue ?? S.queue, job);                       // 배치 카드의 대기 순번 (옛 서버는 queue 를 주지 않는다)
    $("#job-kind").textContent = jobTitle(job);
    $("#job-status").textContent = { running: "진행 중…", done: "완료", error: "실패" }[job.status];
    $("#job-status").className = job.status;
    const stopBtn = $("#job-stop");
    // 되돌릴 수 있는 작업만 중단을 노출한다. 학습은 중간 가중치가 남는다.
    const isWsl = job.kind === "train_wsl" || job.kind === "resume_wsl";
    const stoppable = job.status === "running"
      && (job.kind === "train" || job.kind === "resume" || isWsl);
    stopBtn.classList.toggle("hidden", !stoppable);
    stopBtn.disabled = job.cancel_requested;
    stopBtn.textContent = job.cancel_requested ? "중단 중…" : "중단";
    stopBtn.onclick = async () => {
      const msg = "학습을 중단할까요?\n"
        + "현재 배치까지 마친 뒤 검증과 가중치 저장을 끝내고 종료합니다."
        + (isWsl ? "\n\n(WSL 쪽에 STOP 파일을 만들어 멈춥니다. 이어 학습할 수 있습니다.)" : "");
      if (!confirm(msg)) return;
      try { await api(`/api/jobs/${job.id}/stop`, { method: "POST" }); }
      catch (err) { toast(err.message, true); }
    };

    $("#job-progress").textContent = job.progress || "";
    $("#job-eta").textContent = jobEtaText(job);
    const log = $("#job-log");
    log.textContent = job.log.join("\n") + (job.error ? `\n\n${job.error}` : "");
    log.scrollTop = log.scrollHeight;

    if (job.status !== "running") {
      stopJobPoll();
      if (ended) return;      // 앞 tick 의 응답이 늦어 둘이 겹쳤다 — 끝 처리는 한 번만
      ended = true;
      $("#job-stop").classList.add("hidden");
      const note = jobEndNote(job);
      if (note.status) {                       // 알림은 몇 초 뒤 사라진다 — 긴 학습이 끝날 때 자리에 없었어도 작업 칸에서 보이게
        $("#job-status").textContent = note.status;
        $("#job-status").className = "error";
      }
      toast(note.text, note.err);
      try {
        await loadState();
        refreshResumeButton();
        await loadImageList();
        // 실패로 끝났어도 그때까지 바꾼 이미지가 있을 수 있다
        if (IMAGE_JOBS.has(job.kind)) await syncCurrentAfterJob();
        if (!S.cur && S.images.length) await loadImage(S.images[0].id);
      } catch (err) {
        toast(`작업 뒤 목록·지금 이미지를 다시 받지 못했습니다: ${err.message}`, true);
      }
      if (isWsl) refreshWslButtons();
    }
  };
  tick();
  S.jobPoll = setInterval(tick, 1200);
}

/**
 * WSL 학습 버튼 상태를 맞춘다. loadState 마다 부르지 않는 이유: 서버가 WSL 쪽
 * 체크포인트(60MB)를 \\wsl.localhost 로 열어 보는데, loadState 는 박스를 저장할
 * 때마다 불린다. 페이지를 열 때와 WSL 작업이 끝날 때만 새로 고친다.
 */
async function refreshWslButtons() {
  const train = $("#btn-train-wsl");
  const resume = $("#btn-resume-wsl");
  try {
    S.wsl = await api("/api/wsl");
  } catch {
    S.wsl = { available: false, reason: "WSL 상태를 확인하지 못했습니다" };
  }
  // 이 PC 에 없는 기능이면(Windows 가 아님 — 2026-11-28 포터블 2단계) 버튼을 감춘다. 옛 서버는 supported 를 안 준다(그대로 보임)
  train.classList.toggle("hidden", S.wsl.supported === false);
  train.disabled = !S.wsl.available;
  train.title = S.wsl.available
    ? "WSL(Linux)에서 학습합니다. 같은 설정에서 epoch 258초 → 62초로 약 4배 빠릅니다."
    : `WSL 학습을 쓸 수 없습니다: ${S.wsl.reason}`;
  const r = S.wsl.available ? S.wsl.resume : null;
  resume.classList.toggle("hidden", !r);
  if (r) resume.textContent = `WSL 이어하기 (${r.epoch}/${r.total})`;
  syncModelDot();
}

/* ───────────────────────── 이벤트 배선 ───────────────────────── */

$("#btn-scan").onclick = () => startJob("scan");
$("#btn-predict").onclick = () => startJob("predict", { include_pending: false });
// 타일 추론 선택지 (tiling.py) — 같은 작업(predict)이라 끝나면 지금 이미지도 맞춘다(IMAGE_JOBS)
$("#btn-predict-tiles").onclick = () => startJob("predict", { include_pending: false, tiles: true });
$("#btn-train").onclick = () => {
  if (confirm("승인된 라벨로 모델을 재학습합니다. GPU를 오래 점유합니다. 계속할까요?")) {
    startJob("train", {});
  }
};
$("#btn-resume").onclick = () => {
  const p = S.resume;
  if (!p) { toast("이어서 학습할 체크포인트가 없습니다."); return; }
  let msg = `${p.epoch}/${p.total} epoch 까지 마친 학습을 ${p.epoch + 1} epoch 부터 이어서 진행합니다.\n\n`
    + `· 체크포인트: ${p.kind}\n`
    + "· 데이터셋 폴더(config 의 data.dataset)가 남아 있으면 그대로 씁니다 — 그 사이 검수한 라벨은 반영되지 않습니다\n"
    + "  (지워졌으면 DB 로 다시 만듭니다. DB 가 그대로면 원래와 같습니다)\n"
    + "· 하이퍼파라미터는 체크포인트에 저장된 값을 씁니다 (config.yaml 수정은 대부분 무시됩니다)\n";
  if (p.lost) {
    msg += `\n주의: 이 체크포인트 이후 ${p.lost} epoch 분이 버려집니다.\n`;
  }
  msg += "\n계속할까요?";
  if (confirm(msg)) startJob("resume", {});
};

$("#btn-train-wsl").onclick = () => {
  const msg = "WSL(Linux)에서 모델을 재학습합니다.\n\n"
    + "· 승인된 라벨로 데이터셋을 새로 만들어 WSL 로 복사한 뒤 학습합니다\n"
    + "· Windows 학습보다 약 4배 빠릅니다 (epoch 258초 → 62초, 실측)\n"
    + "· GPU 를 오래 점유합니다. 끝까지 가면 models/best.pt 가 교체됩니다 (이전 것은 best.prev.pt — 중단하면 그대로)\n\n"
    + "계속할까요?";
  if (confirm(msg)) startJob("train_wsl", {});
};
$("#btn-resume-wsl").onclick = () => {
  const r = S.wsl && S.wsl.resume;
  if (!r) { toast("WSL 쪽에 이어서 학습할 체크포인트가 없습니다."); return; }
  let msg = `WSL 에서 ${r.epoch}/${r.total} epoch 까지 마친 학습을 ${r.epoch + 1} epoch 부터 이어갑니다.\n\n`
    + `· 폴더: ${r.run}   · 체크포인트: ${r.kind}\n`
    + "· 데이터셋을 다시 만들지 않습니다 — 그 사이 검수한 라벨은 반영되지 않습니다\n";
  if (r.lost) msg += `\n주의: 이 체크포인트 이후 ${r.lost} epoch 분이 버려집니다.\n`;
  if (confirm(msg + "\n계속할까요?")) startJob("resume_wsl", {});
};

$("#btn-tidy").onclick = () => {
  // 폴더는 서버가 알려 준 이 프로젝트의 실제 경로 (09-21 폴더 이동 뒤 옛 경로가 박혀 있었다)
  const p = S.paths || {};
  const src = p.unlabeled || "자동 라벨링 폴더", dst = p.labeled || "정리 폴더";
  const msg = "검수 완료된 이미지를 자동 라벨링 폴더 밖으로 옮깁니다.\n\n"
    + `· 대상: ${src} 안의 '승인' 이미지 (시드 데이터는 건드리지 않습니다)\n`
    + `· 옮길 곳: ${dst}/images, 라벨은 ${dst}/labels 에 함께 저장\n`
    + "· 파일을 실제로 이동하며, DB 경로도 같이 갱신됩니다\n"
    + "· 원본 파일이 사라진 DB 항목도 함께 삭제됩니다 (지우기 전에 DB 사본을 뜹니다.\n"
    + "  파일이 든 폴더째 안 보이면 지우지 않고 작업 로그에 알립니다)\n\n"
    + "계속할까요?";
  if (confirm(msg)) startJob("tidy", {});
};

$("#btn-export").onclick = () => {
  // 기본은 export/<프로젝트>. 세 프로젝트가 'export' 하나를 같이 쓰면 라벨이 섞였다.
  const dir = prompt("내보낼 폴더 (저장소 기준 상대경로).\n"
    + "비어 있는 폴더나 예전 내보내기 폴더여야 합니다 — 예전 내보내기면 비우고 새로 씁니다.",
    (S.paths && S.paths.export) || "export");
  if (dir) startJob("export", { out_dir: dir, with_images: confirm("이미지도 함께 복사할까요?") });
};
// 닫기는 칸만 감춘다 — 도는 작업은 계속 지켜본다(끝나면 목록·지금 이미지를 맞추고, 자동 라벨링 중 승인 확인도 켜 둔다.)
$("#job-close").onclick = () => { $("#job").classList.add("hidden"); };

$("#btn-audit").onclick = () => openAudit();
$("#btn-same").onclick = () => openSamePlace();
$("#btn-pred").onclick = () => togglePred();
$("#hist-head").onclick = () => toggleHistory();
$("#modal-close").onclick = closeModal;
// 바깥(어두운 배경)을 누르면 닫는다. 안쪽을 누른 것은 무시한다.
$("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });

// 상태 단추는 누른 뒤 포커스를 놓는다(#btn-unlabel 과 같다 — 2026-12-09 Gemini 묶음 15 P2-14). 확인창(confirm)을 거치면 닫힌 뒤
// 포커스가 그 단추로 돌아오는데, 그때는 누른 지 500ms 가 지나 keyForControl 이 '키보드로 온 단추' 로 보고 다음 Space 가 승인 대신
// 그 단추(휴지통 비우기·검수 대기로…)를 다시 눌렀다
$("#btn-approve").onclick = (e) => { e.currentTarget.blur(); setStatus("approved"); };
$("#save-state").onclick = () => {                  // 충돌 표시를 눌러 고른다
  if (S.conflict) resolveConflict().catch((err) => toast(`충돌을 풀지 못했습니다: ${err.message}`, true));
};
$("#btn-trash").onclick = (e) => { e.currentTarget.blur(); setStatus("trashed"); };
$("#btn-to-pending").onclick = (e) => { e.currentTarget.blur(); backToPending(); };
$("#btn-unlabel").onclick = (e) => { e.currentTarget.blur(); unlabelCurrent(); };
$("#btn-purge").onclick = (e) => {
  e.currentTarget.blur();
  purgeTrash().catch((err) => toast(`휴지통을 읽지 못했습니다: ${err.message}`, true));
};
let purgeAsking = false;      // 휴지통 목록을 받거나 확인창을 띄운 동안 — 또 누른 것은 버린다(purgeTrash)
/** 휴지통 비우기 — 확인창에 보일 장을 서버에서 지금 받아(id·편집 버전) 그 목록을 그대로 싣는다. 서버는 그 장들 가운데 버전이 그대로인
 * 것만 지운다(2026-12-18 2차 리뷰 P1-01 — 전에는 화면이 들고 있던 장수만 보이고 빈 요청을 보내, 그사이 다른 탭이 버린 장까지 지웠다). */
// 목록을 받는 동안 또 누르면 확인창이 두 번 뜨고 비우기 작업을 두 번 보냈다 — 첫 await 앞에서 쥐고 끝나면 놓는다(Gemini 2차 리뷰.
// 이미지 보기의 G.busy 와 같은 관례)
async function purgeTrash() {
  if (purgeAsking) return;
  purgeAsking = true;
  try {
    const { items } = await api("/api/trash");
    const n = (items || []).length;
    if (!n) { toast("휴지통이 비어 있습니다."); return; }
    const msg = `휴지통의 ${n}장을 영구 삭제합니다.\n\n`
      + "· 원본 이미지 파일이 디스크에서 삭제됩니다\n"
      + "· 라벨과 검수 이력도 함께 사라집니다\n"
      + "· 되돌릴 수 없습니다\n"
      + "· 이 창을 연 뒤에 휴지통에 들어온 장은 지우지 않습니다\n\n"
      + "계속할까요?";
    if (confirm(msg)) await startJob("purge", { items });
  } finally {
    purgeAsking = false;
  }
}
$("#btn-skip").onclick = (e) => { e.currentTarget.blur(); skipOrAdvance(); };   // 건너뜀은 묻는다 — 위 상태 단추와 같은 까닭
// 그리는 도구 (2026-11-29 재배치) — 누른 도구로 간다(이미 그 도구면 그대로 — 전의 SAM·가릴 영역 단추는 다시 누르면 새 박스로
// 돌아갔는데, 이제 새 박스 단추가 따로 있다). 포커스를 놓는다 — 남으면 Space 가 승인 대신 이 단추를 또 누를 수 있다
document.querySelectorAll(".tool-bar [data-mode]").forEach((b) => {
  b.onclick = (e) => { e.currentTarget.blur(); setMode(b.dataset.mode); };
});
$("#btn-prev").onclick = () => step(-1);
$("#btn-fit").onclick = fitView;
$("#list-done .ld-close").onclick = (e) => { e.currentTarget.blur(); closeListDone(); };    // blur — Space 가 이 단추를 다시 누르지 않게
$("#btn-focus").onclick = (e) => { e.currentTarget.blur(); setFocusMode(!focusMode()); };
try { if (localStorage.getItem(FOCUS_KEY) === "1") setFocusMode(true); } catch { /* 못 읽으면 끈 채로 */ }

/* 목록을 마지막으로 받았을 때의 조건 — 상태·필터(filterState)에 정렬·묶음 크기를 더한 것. loadImageList 가 목록을
 * 받을 때마다 S.listAt 에 적어 둔다. 필터 칸은 바꿨는데 목록을 다시 받지 않게 됐을 때(reloadList — 고치던 박스를 저장하지 못했다)
 * 칸을 이것으로 되돌려 '칸은 새 조건인데 목록은 옛 것' 이 되지 않게 한다. */
function listControls() {
  return { ...filterState(), order: $("#filter-order").value, chunk: $("#chunk-size").value };
}

function setListControls(c) {
  setFilters(c);
  $("#filter-order").value = c.order;
  $("#chunk-size").value = c.chunk;
  syncListControls();
}

/** 필터·정렬이 바뀌었다 — 목록을 첫 묶음부터 다시 받고 첫 장을 연다.
 *  **고치던 박스를 먼저 저장한다.** 저장하지 못하면 목록을 바꾸지 않고, 필터 칸을 받아 둔 목록의 조건으로 되돌린다. 전에는
 *  목록부터 받고 첫 장을 열 때에야 저장을 봐서, 저장이 거절되면(잘못된 박스 422 등) 목록은 새 조건
 *  인데 가운데에는 그 목록에 없는 옛 이미지가 남았다. */
async function reloadList() {
  if (!(await saveBeforeLeaving())) {
    if (S.listAt) setListControls(S.listAt);
    return;
  }
  try {
    await loadImageList(new Set([0]));   // 필터가 바뀌면 첫 묶음부터 다시
  } catch (err) {
    // 받지 못했다 — 칸을 지금 목록을 받았을 때의 조건으로 되돌린다(전에는 실패한 필터 값이 칸에 남아 목록과 어긋났다)
    if (S.listAt) setListControls(S.listAt);
    toast(`목록을 받지 못했습니다: ${err.message}`, true);
    return;
  }
  if (S.images.length) await loadImage(S.images[0].id);
}

/** '새로 고침' (2026-11-04 사용자 요청): 목록을 지금 필터로 다시 받는다 — Q·W·E·T 로 필터에 맞지
 * 않게 된 채 남겨 둔 줄이 빠진다. 보던 자리는 화면에서 그대로 두고, 지금 이미지가 빠졌으면 원래
 * 그 뒤에 있던 줄 가운데 남은 첫 줄로 간다. */
async function refreshList() {
  if (navBusy()) return;
  S.listBusy = true;
  try {
    await loadState();
    const id = S.cur ? S.cur.id : null;
    const before = S.images.map((im) => im.id);
    const n0 = S.total;
    await keepCurrentRow(async () => {
      await loadImageList();
      if (id != null) await openChunkWith([id, ...before.slice(before.indexOf(id) + 1)]);
    }, id == null ? null : () => nextAfter(id, before));
    toast(`목록을 새로 받았습니다 — ${n0.toLocaleString()} → ${S.total.toLocaleString()}장`);
    if (id != null && !S.images.some((im) => im.id === id)) await advanceFrom(id, before);
  } catch (err) {
    toast(`목록을 받지 못했습니다: ${err.message}`, true);
  } finally {
    S.listBusy = false;
  }
}
$("#btn-reload-list").onclick = (e) => {
  e.currentTarget.blur();   // 포커스가 남으면 Space·Enter 가 승인과 함께 이 단추까지 누를 수 있다
  refreshList();
};
$("#filter-status").onchange = reloadList;
$("#filter-order").onchange = reloadList;
$("#chunk-size").onchange = reloadList;
$("#filter-camera").onchange = () => {
  S.filterCamera = $("#filter-camera").value;
  $("#filter-camera").classList.toggle("on", !!S.filterCamera);
  reloadList();
};
$("#filter-domain").onchange = () => {
  S.filterDomain = $("#filter-domain").value;
  $("#filter-domain").classList.toggle("on", !!S.filterDomain);
  reloadList();
};
$("#filter-split").onchange = () => {
  S.filterSplit = $("#filter-split").value;
  $("#filter-split").classList.toggle("on", !!S.filterSplit);
  reloadList();
};
// 작업 배치 필터 — 고르면 그 배치의 이미지만. 머리줄(#work-bar)은 목록을 받은 뒤가 아니라 지금 맞춘다:
// 저장을 못 해 reloadList 가 칸을 되돌리면 setFilters 가 머리줄도 되돌린다
$("#filter-work").onchange = () => {
  S.filterWork = $("#filter-work").value;
  $("#filter-work").classList.toggle("on", !!S.filterWork);
  renderWorkBar();
  reloadList();
};
$("#work-bar-exit").onclick = (e) => {
  e.currentTarget.blur();            // 포커스가 남으면 Space 가 승인 대신 이 단추를 또 누른다
  S.filterWork = "";
  $("#filter-work").value = "";
  $("#filter-work").classList.remove("on");
  renderWorkBar();
  reloadList();
};
$("#work-bar-list").onclick = (e) => { e.currentTarget.blur(); setView("work"); };
$("#work-bar-add").onclick = (e) => {
  e.currentTarget.blur();
  const b = S.works.find((x) => String(x.id) === S.filterWork);
  if (b) workAddToDataset(b);        // work.js — 한 번 묻고 '검수 끝' 을 전부 승인으로
};
// 태그 필터 — 여러 개 넣고 빼기, 찾기 칸 (2026-11-04 사용자 요청, makeTagFilter)
tagFilter = makeTagFilter($("#filter-tags"));
$("#btn-mtpl-save").onclick = (e) => { e.currentTarget.blur(); saveMaskTemplate(); };
$("#mtpl-name").addEventListener("keydown", (e) => {
  if (e.isComposing || e.keyCode === 229) return;     // 한글 조합 중의 Enter (#new-tag 와 같다)
  if (e.key === "Enter") saveMaskTemplate();
  if (e.key === "Escape") e.target.blur();
});
// 만들면 칸을 닫는다 (칸 제목 옆의 + 가 다시 연다, openAddRow)
const addTagHere = async () => { if (await createTag()) openAddRow("tag", false); };
$("#btn-add-tag").onclick = addTagHere;
$("#new-tag").addEventListener("keydown", (e) => {
  // 한글 조합 중의 Enter 는 조합을 끝내는 몫이다 — 받으면 조합을 끝내는 Enter 와 그 뒤 Enter 로 두 번 만들려 했다
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === "Enter") addTagHere();
  if (e.key === "Escape") { e.preventDefault(); openAddRow("tag", false); }
});
$("#tag-q").addEventListener("input", renderTagList);
$("#tag-q").addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.target.value = ""; renderTagList(); e.target.blur(); }
});
$("#filters-head").onclick = (e) => { if (!e.target.closest("button")) toggleFilters(); };
$("#filters-clear").onclick = clearFilters;

/* 상단 메뉴 — 항목을 누르면 닫히고, 밖을 누르거나 Esc 로도 닫힌다. 항목의 onclick(위
 * btn-scan 등)이 먼저 돌고 그 뒤 닫는다. 포커스도 놓는다 — 남으면 Space·Enter 가 그 항목을 또 누를 수 있다. */
function closeMenus(except = null) {
  document.querySelectorAll(".menu").forEach((m) => {
    if (m === except) return;
    m.querySelector(".menu-list").classList.add("hidden");
    m.querySelector(".menu-btn").setAttribute("aria-expanded", "false");
  });
}
document.querySelectorAll(".menu").forEach((m) => {
  const btn = m.querySelector(".menu-btn"), list = m.querySelector(".menu-list");
  btn.onclick = (e) => {
    e.stopPropagation();
    const open = list.classList.contains("hidden");
    closeMenus(m);
    list.classList.toggle("hidden", !open);
    btn.setAttribute("aria-expanded", String(open));
    btn.blur();
  };
  list.addEventListener("click", (e) => {
    const item = e.target.closest(".menu-item");
    if (item) { item.blur(); closeMenus(); }
  });
});
document.addEventListener("click", (e) => { if (!e.target.closest(".menu")) closeMenus(); });

/* 오른쪽 칸 접기 — 머리를 누르면 접고 편다. 접은 것은 다시 열어도 남는다(변경 내역은 따로 H). */
const SEC_KEY = "secClosed";
/* 고른 적이 없으면 접혀 시작하는 칸 (GPT-6.2 Astra 비평 — 1280×720 에서 박스 12개 중 네 줄만 보이고 태그 찾기·목록이
 * 높이를 썼다). 접힌 태그 칸은 머리에 이 이미지의 태그를 보이고(#tag-here), T 로 붙일 태그(#tag-cur)도 그대로 보인다 */
const SEC_DEFAULT_CLOSED = ["tags"];
function loadSecClosed() {
  try { return JSON.parse(localStorage.getItem(SEC_KEY) || "{}") || {}; } catch { return {}; }
}
/** 칸이 접혀 있어야 하는가 — 사람이 고른 것(localStorage)이 먼저, 없으면 SEC_DEFAULT_CLOSED. */
function secStartsClosed(name, saved) {
  return Object.hasOwn(saved, name) ? !!saved[name] : SEC_DEFAULT_CLOSED.includes(name);
}
function setSecClosed(sec, closed) {
  sec.classList.toggle("collapsed", closed);
  sec.querySelector(".sec-head .caret").textContent = closed ? "▸" : "▾";
}
document.querySelectorAll(".sec").forEach((sec) => {
  setSecClosed(sec, secStartsClosed(sec.dataset.sec, loadSecClosed()));
  sec.querySelector(".sec-head").addEventListener("click", (e) => {
    if (e.target.closest("button, input, kbd")) return;   // 머리 안의 '같은 자리' 단추 등
    const closed = !sec.classList.contains("collapsed");
    setSecClosed(sec, closed);
    const all = loadSecClosed();
    all[sec.dataset.sec] = closed;
    try { localStorage.setItem(SEC_KEY, JSON.stringify(all)); } catch { /* 저장 못 해도 그만 */ }
  });
});

/* 왼쪽 목록 폭 — 목록과 가운데 경계(#list-resizer)를 끌어 넓힌다. 기본보다 좁히지는 않는다(머리의 두 select 가
 * 눌린다). 가운데는 남은 폭을 쓰고 캔버스는 #canvas-wrap 의 ResizeObserver 가 다시 맞춘다. 정한 폭은 이 브라우저에만
 * 남는다(모든 프로젝트 같음). 창 폭에 맞춰 줄이는 것은 CSS(.layout 의 --left-eff)가 한다 — 창이 좁아 잘려도 정한 폭은
 * 그대로 두고, 창이 넓어지면 다시 그 폭이 된다. */
const LIST_W_KEY = "listWidth", LIST_W_DEF = 250, LIST_W_MAX = 900;
let listWidth = LIST_W_DEF;
function clampListWidth(w, max = LIST_W_MAX) {
  return Math.round(Math.max(LIST_W_DEF, Math.min(max, Number(w) || LIST_W_DEF)));
}
function applyListWidth() {
  $(".layout").style.setProperty("--left-w", `${listWidth}px`);
  $("#list-width-reset").classList.toggle("hidden", listWidth === LIST_W_DEF);
}
function saveListWidth() {
  try {
    if (listWidth === LIST_W_DEF) localStorage.removeItem(LIST_W_KEY);
    else localStorage.setItem(LIST_W_KEY, String(listWidth));
  } catch { /* 저장 못 해도 그만 */ }
}
function resetListWidth() {
  listWidth = LIST_W_DEF;
  applyListWidth();
  saveListWidth();
}
try {
  const saved = Number(localStorage.getItem(LIST_W_KEY));
  if (saved > LIST_W_DEF) listWidth = clampListWidth(saved);
} catch { /* 없으면 기본 폭 */ }
applyListWidth();
$("#list-width-reset").onclick = resetListWidth;
{
  const bar = $("#list-resizer");
  let drag = null;   // {x, w, max} — 누른 곳, 그때 보이는 폭, 지금 창에서 넓힐 수 있는 끝
  const end = () => {
    if (!drag) return;
    drag = null;
    document.body.classList.remove("list-resizing");
    saveListWidth();
  };
  bar.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    e.preventDefault();   // 글자 선택·포커스 이동 없이
    // 창이 좁아 CSS 가 줄여 보이고 있으면 그 보이는 폭에서 시작한다(정한 폭에서 시작하면 끌어도 한동안 안 움직인다)
    // 오른쪽 칸 폭은 창이 좁으면 CSS(--right-w)가 줄인다 — 보이는 폭을 잰다
    const right = $(".panel-right").getBoundingClientRect().width || 270;
    const max = Math.max(LIST_W_DEF, Math.min(LIST_W_MAX, window.innerWidth - right - 420));
    drag = { x: e.clientX, w: $(".panel-left").getBoundingClientRect().width, max };
    bar.setPointerCapture(e.pointerId);
    document.body.classList.add("list-resizing");
  });
  bar.addEventListener("pointermove", (e) => {
    if (!drag) return;
    listWidth = clampListWidth(drag.w + e.clientX - drag.x, drag.max);
    applyListWidth();
  });
  bar.addEventListener("pointerup", end);
  bar.addEventListener("pointercancel", end);
  bar.addEventListener("lostpointercapture", end);
  bar.addEventListener("dblclick", resetListWidth);
}

/* 보기 전환 — 라벨링 ↔ 이미지 보기(gallery.js). 한 페이지 안이라 필터·지금 이미지·되돌리기가
 * 그대로 남는다. 마지막 보기는 다시 열어도 남긴다(프로젝트마다). */
const VIEW_KEY = `view:${BASE}`;

/* 라벨링 말고의 보기는 **이 표 한 곳에** 적는다 (전에는 보기를 하나 더할 때마다 setView 의 세 곳·keydown·처음 열
 * 때의 목록·style.css 의 숨김 목록을 따로 고쳤고, keydown 을 빠뜨리면 숨은 라벨링에 Space 승인이 먹었다). 이름은 body 의
 * `view-<이름>` 클래스·#view-switch 단추의 data-view 와 같다(tests/test_js_views.py 가 단추와 이 표를 견준다).
 *   show·hide  setView 가 그 보기로 들어갈 때·나갈 때 부른다
 *   key        그 보기에서의 키 입력을 전부 여기로 넘긴다. **없으면 키를 버린다** — 숨은 라벨링에 Space(승인)·S·Q 가 먹지 않는
 *              쪽이 기본이라, 새 보기를 더할 때 keydown 을 손대지 않아도 안전하다
 *   vToggle    V 가 라벨링 ↔ 이 보기를 오간다(이미지 보기만)
 *   full       레이아웃 세 칸을 통째로 쓴다 — body.view-full 이 왼쪽 목록·가운데·오른쪽 칸을 숨긴다(style.css)
 * 함수는 뒤에 읽히는 스크립트(gallery.js·capture.js·health.js)에 있어서 부를 때 찾는다. */
const VIEWS = {
  gallery: { show: () => galleryShow(), hide: () => galleryHide(), key: (e) => galleryKey(e), vToggle: true },
  work: { show: () => workShow(), hide: () => workHide(), full: true },                                       // 2026-11-23 (work.js)
  capture: { show: () => captureShow(), hide: () => captureHide(), key: (e) => captureKey(e), full: true },   // 2026-11-10
  health: { show: () => healthShow(), hide: () => healthHide(), full: true },                                 // 2026-11-15
};

/** 표에 있는 보기면 그 줄, 아니면(라벨링·모르는 이름) null. */
function viewOf(name) {
  return Object.hasOwn(VIEWS, name) ? VIEWS[name] : null;
}

async function setView(v) {
  if (v === VIEW) return;
  // 라벨링을 떠나면 끌던 것을 놓는다(dropDrag — 숨은 캔버스에서 끌기가 이어지지 않게). V 는 viewKeydown 이 끄는 동안 막고, 여기는
  // 다른 길(Tab 으로 간 단추를 Space 로 누름 등)
  if (!viewOf(VIEW)) dropDrag();
  viewOf(VIEW)?.hide();
  VIEW = v;
  const view = viewOf(v);
  for (const name of Object.keys(VIEWS)) document.body.classList.toggle(`view-${name}`, name === v);
  document.body.classList.toggle("view-full", !!view?.full);
  document.querySelectorAll("#view-switch .seg-btn").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
  try { localStorage.setItem(VIEW_KEY, v); } catch { /* 저장 못 해도 그만 */ }
  closeMenus();
  if (view) await view.show();
  else {
    resizeCanvas();
    markCurrent();
    // 이미지 보기에서 연 이미지(필터를 바꾸면 첫 장)는 예측을 받지 않았다 — 돌아와서 받는다 (fetchPreds)
    if (S.predOn && !S.pred && !S.predLoading) fetchPreds(0);
  }
}

/** 라벨링에서 V 로 보기를 바꾸지 않는 때의 알림 글, 바꿔도 되면 "" (2026-12-09, Gemini 리뷰 묶음 15) — 마우스를 누른 채 끄는
 *  중(drag)이거나 지금 이미지에 다각형을 그리는 중. 전에는 V 가 다각형·사각형의 키 처리(polyKey·rectKey)보다 먼저 받아 그대로
 *  이미지 보기로 넘어갔다 — 숨은 캔버스에서 끌기가 이어지고, 그리던 다각형은 Enter·Esc 가 닿지 않는 채 남았다. Q·E·T 처럼 키만
 *  막는다(보기 단추는 그대로 — 그 길은 setView 가 끌기를 놓는다, 다각형은 남아 돌아오면 이어 그린다). */
function viewSwitchBlock() {
  if (drag) return "마우스를 누른 채 끄는 중입니다 — 놓은 뒤 보기를 바꾸세요";
  if (S.cur && S.poly && S.poly.id === S.cur.id) return "그리던 다각형이 있습니다 — Enter 로 닫거나 Esc 로 버린 뒤 보기를 바꾸세요";
  return "";
}

/** 지금 보기가 이 키를 가져가는가 — 라벨링이 아닌 보기에서는 키를 그 보기에 넘기거나(key) **버리고** true 를 돌려준다.
 *  숨은 라벨링 이미지에 Space(승인)·S·Q 가 먹으면 안 된다. V(라벨링 ↔ 이미지 보기)는 라벨링과 vToggle 보기에서만 먹는다 —
 *  영상 캡처·데이터 점검에서는 V 도 보기를 바꾸지 않는다. */
function viewKeydown(e) {
  const view = viewOf(VIEW);
  if ((!view || view.vToggle) && !e.ctrlKey && !e.metaKey && !e.altKey && (e.key === "v" || e.key === "V" || e.key === "ㅍ")) {
    e.preventDefault();
    const busy = view ? "" : viewSwitchBlock();
    if (busy) { if (!e.repeat) toast(busy); return true; }
    setView(view ? "label" : "gallery");
    return true;
  }
  if (!view) return false;
  if (view.key) view.key(e);
  return true;
}
document.querySelectorAll("#view-switch .seg-btn").forEach((b) => {
  b.onclick = () => { b.blur(); setView(b.dataset.view); };
});
document.querySelectorAll(".domain-bar [data-domain]").forEach((b) => {
  b.onclick = () => setDomain(b.dataset.domain);
});
// 목록 필터는 고른 뒤 포커스를 놓는다 — 남아 있으면 ↑·↓ 가 이미지 대신 필터 값을 바꾼다
document.querySelectorAll(".panel-left select").forEach((s) => s.addEventListener("change", () => s.blur()));

$("#cf-toggle").onclick = (e) => {
  e.stopPropagation();
  const panel = $("#cf-panel");
  const open = panel.classList.toggle("hidden");
  $("#cf-toggle").setAttribute("aria-expanded", String(!open));
  if (!open) fitClassFilter(panel);
};

/** 클래스 필터 칸을 창 아래까지 쓰게 한다 — 높이가 300px 로 박혀 있어 클래스가 10개만 돼도
 * 마지막 줄('박스 없음')이 칸 안 스크롤 아래로 숨었다. 창이 낮으면 그만큼 줄인다(그때는 칸 안에서 구른다). */
function fitClassFilter(panel) {
  const top = panel.getBoundingClientRect().top;
  panel.style.maxHeight = `${Math.max(120, Math.floor(window.innerHeight - top - 12))}px`;
}

/** 클래스 필터 칸을 닫는다 — 닫았으면 true. 칸 안에 있던 포커스는 놓는다(필터 칸은 고른 뒤 포커스를 놓는 관례 — 남으면 Space·↑·↓ 가
 * 승인·이미지 넘기기 대신 그 칸으로 간다). */
function closeClassFilter() {
  const panel = $("#cf-panel");
  if (panel.classList.contains("hidden")) return false;
  panel.classList.add("hidden");
  $("#cf-toggle").setAttribute("aria-expanded", "false");
  const f = document.activeElement;
  if (f && f !== document.body && panel.contains(f) && typeof f.blur === "function") f.blur();
  return true;
}

/** Esc 로 클래스 필터 칸을 닫는다 (위 메뉴·태그 칸은 닫혔는데 이것만 남았다). 칸 안 체크박스에
 * 포커스가 있으면 onKeydown 은 입력 칸이라 받지 않으므로 캡처 단계에서 먼저 본다. 닫았으면 그 Esc 는 다른 일(고른 박스 놓기 등)로
 * 가지 않는다. */
function classFilterKey(e) {
  if (e.key !== "Escape" || !closeClassFilter()) return;
  e.preventDefault();
  e.stopPropagation();
}
document.addEventListener("keydown", classFilterKey, true);
$("#cf-clear").onclick = () => {
  S.filterClasses.clear();
  S.filterEmpty = false;
  syncClassFilter();
  reloadList();
};
// 패널 밖을 누르면 닫는다 (패널 안의 체크박스는 그대로 동작해야 하므로 걸러낸다)
document.addEventListener("click", (e) => {
  const panel = $("#cf-panel");
  if (panel.classList.contains("hidden")) return;
  if (panel.contains(e.target) || e.target.id === "cf-toggle") return;
  closeClassFilter();
});

$("#goto-ids").addEventListener("keydown", async (e) => {
  if (e.key !== "Enter") return;
  let ids;
  try { ids = parseIds(e.target.value); } catch (err) { toast(err.message, true); return; }
  e.target.blur();   // 곧바로 단축키(화살표·Space)를 쓸 수 있게
  try {
    await openIds(ids);
  } catch (err) {
    toast(err.message, true);
  }
});
window.addEventListener("hashchange", () => {
  const ids = idsFromHash();
  if (ids) openIds(ids).catch((err) => toast(err.message, true));
});

/* 클래스·태그 추가 칸 (GPT-6.2 Astra 비평 2단계): 전에는 목록 아래에 이름 칸이 늘 떠 있었다 — 이제 칸 제목 옆의 + 가
 * 연다(비평은 클래스만 말했는데, 같은 칸 안의 태그도 같은 모양으로). 접힌 칸이면 먼저 편다(접힌 채로 열면 칸이 안 보인다). 넣거나
 * Esc 면 닫고 포커스를 놓는다(단축키가 다시 먹게). */
const ADD_ROWS = {
  class: { row: "#add-class-row", btn: "#btn-new-class", input: "#new-class" },
  tag: { row: "#add-tag-row", btn: "#btn-new-tag", input: "#new-tag" },
};
function openAddRow(kind, open = true) {
  const ids = ADD_ROWS[kind], row = ids && $(ids.row);
  if (!row) return;
  if (open) {
    const sec = row.closest(".sec");
    if (sec && sec.classList.contains("collapsed")) {
      setSecClosed(sec, false);
      const all = loadSecClosed();
      all[sec.dataset.sec] = false;
      try { localStorage.setItem(SEC_KEY, JSON.stringify(all)); } catch { /* 저장 못 해도 그만 */ }
    }
  }
  row.classList.toggle("hidden", !open);
  $(ids.btn)?.setAttribute("aria-expanded", String(open));
  const input = $(ids.input);
  if (open) input.focus();
  else { input.value = ""; input.blur(); }
}
for (const kind of Object.keys(ADD_ROWS)) {
  $(ADD_ROWS[kind].btn).onclick = (e) => {
    e.currentTarget.blur();
    openAddRow(kind, $(ADD_ROWS[kind].row).classList.contains("hidden"));
  };
}
/** 클래스 더하기(단추·Enter). 서버가 409 와 adopt(새 번호를 이미 쓰는 박스 — 목록 밖 번호라 칸에 안 나오던 박스: 앱 밖에서 쓴 줄이거나
 *  이름을 잃은 클래스)를 주면 그 박스가 새 클래스 박스가 된다고 수를 들어 묻고, 예면 본 수를 번호별로({"<번호>": n}) adopt 에 실어
 *  다시 보낸다. 아니오면 아무것도 바꾸지 않는다(전에는 묻지 않고 새 클래스가 그 박스를
 *  가져갔다. 테스트가 떼어 돌리게 처리기 몸통을 이 함수로 뺐다). 다시 보낸 요청도 409 adopt 면 그새 박스가 바뀐 것이라 새 수로 다시
 *  묻는다 — 취소할 때까지(전에는 adopt: true 하나를 보내, 확인한 뒤 그새 생긴 박스까지 넘겼다).
 *  끝날 때까지(묻고 다시 보낸 POST 를 기다리는 사이도) 다시 누른 단추·Enter 는 버린다(S.classAdding — 전에는
 *  POST 가 도는 사이 한 번 더 누르면 묻기 창이 두 번 떴고, 둘 다 예면 다시 보내기도 두 번 나갔다) */
async function addClass() {
  if (S.classAdding) return;
  const name = $("#new-class").value.trim();
  if (!name) return;
  S.classAdding = true;
  try {
    let res;
    let adopt = null;       // 409 에서 사람이 본 번호별 박스 수 — 다시 보낼 때 그대로(서버가 지금 센 수와 견준다)
    for (;;) {
      try {
        res = await api("/api/classes", { method: "POST", body: adopt ? { name, adopt } : { name } });
        break;
      } catch (err) {
        const held = err.status === 409 && err.data && err.data.adopt;
        if (!held) throw err;
        if (!confirm(`${err.message}\n\n그 박스 ${Number(held.total).toLocaleString()}개를 '${name}' 박스로 두고 더할까요? `
                     + "(취소하면 아무것도 바꾸지 않습니다)")) return;
        adopt = Object.fromEntries((held.boxes || []).map((b) => [String(b.index), Number(b.n)]));
      }
    }
    const old = S.classes;
    S.stateSeq += 1;        // 그 전에 건 상태 받기의 답(더하기 전 목록일 수 있다)은 버린다 — 아래에서 다시 받는다(loadState)
    S.classes = res.classes;
    // 그새 다른 탭이 지웠으면 서버의 목록이 더 짧거나 지운 번호를 새 클래스가 이어받았다 — 그 번호를 필터에서 뺀다
    // — 고른 클래스는 아래에서 새 클래스로 고른다
    const gone = dropGoneClasses(old);
    // res.warning: 더하기는 됐고 classes.txt 만 못 썼다
    const note = [res.warning, noteGoneClasses({ filter: gone.filter, cur: null })].filter(Boolean).join(" · ");
    if (note) toast(note, true);
    $("#new-class").value = "";
    renderClassFilter();            // 왼쪽 클래스 필터에도 새 클래스를 — 박스를 고르지 않으면 다시 그리지 않았다
    setClass(res.index);
    openAddRow("class", false);
    loadState({ lists: false }).catch(() => {});     // 위에서 버린 답 대신 — 클래스 칸의 수를 맞춘다
  } catch (err) {
    toast(err.message, true);
  } finally {
    S.classAdding = false;
  }
}
$("#btn-add-class").onclick = () => addClass();
$("#new-class").addEventListener("keydown", (e) => {
  if (e.isComposing || e.keyCode === 229) return;     // 한글 조합 중의 Enter (#new-tag 와 같다)
  if (e.key === "Enter") $("#btn-add-class").click();
  else if (e.key === "Escape") { e.preventDefault(); openAddRow("class", false); }
});

/* 단축키 전체 (GPT-6.2 Astra 비평 2단계 — ? 키나 아래 줄의 '단축키' 단추). 아래 줄의 단축키 줄에는 몇 개만 두고
 * 전부는 여기에 적는다. 줄마다 [키들, 하는 일] — 키 이름은 tests/test_js_hints.py 가 실제 처리기(onKeydown·viewKeydown·polyKey·
 * rectKey·PAN_DIR·캔버스 wheel)에 있는지 본다. 키를 바꾸거나 더하면 여기도 고칠 것. "1–9" 는 두 키 사이의 범위다 */
const KEY_SHEET = [
  ["한 장 끝내기", [
    [["Space", "Enter"], "승인 후 다음 ('모아서 한꺼번에' 작업 배치면 검수 끝)"],
    [["S"], "건너뛰기 — 검수 대기면 '건너뜀' 으로(한 번 묻는다), 그 밖은 상태 그대로 다음"],
    [["↑", "↓"], "이전 · 다음 이미지 — 누르고 있으면 계속 넘어간다"],
    [["Q", "W", "E"], "촬영 형태를 CCTV · 비CCTV · 드론으로 정하고 다음"],
    [["T"], "고른 태그를 붙이고 다음"],
  ]],
  ["그리는 도구", [
    [["B"], "새 박스"],
    [["C"], "SAM 클릭"],
    [["M"], "가릴 영역"],
    [["D"], "화면 끌기"],
    [["Ctrl"], "누르고 있는 동안 화면 끌기 (화면 끌기에서는 새 박스)"],
    [["P"], "예측 비교 켜고 끄기"],
    [["A"], "예측 비교의 맨 위 항목 받기"],
  ]],
  ["박스 · 영역", [
    [["1–9"], "클래스 고르기 — 고른 박스가 있으면 그 박스를 그 클래스로"],
    [["Del", "Backspace"], "고른 박스 · 영역 지우기"],
    [["Ctrl+Z"], "되돌리기"],
    [["R"], "고른 박스를 SAM 으로 다듬기"],
    [["G"], "고른 박스의 클래스를 같은 자리 박스에 한꺼번에"],
    [["Esc"], "고르기 풀기"],
  ]],
  ["화면", [
    [["F"], "화면에 맞추기"],
    [["`"], "집중 모드 — 왼쪽 목록과 오른쪽 칸 숨기기 · 다시 보기 (한글 입력 상태에서도)"],
    [["휠"], "확대 · 축소"],
    [["H"], "변경 내역 열고 닫기"],
    [["V"], "라벨링 ↔ 이미지 보기"],
    [["?"], "이 목록 열고 닫기"],
  ]],
  ["가릴 영역을 그리는 동안", [
    [["Enter"], "다각형 닫기 (첫 점을 눌러도)"],
    [["Backspace"], "다각형의 마지막 점 지우기"],
    [["Esc"], "그리던 것 버리기"],
    [["W", "A", "S", "D"], "화면 옮기기 — Shift 와 함께면 빠르게"],
    [[], "승인 · Q · E · T 는 다 그린 뒤에"],
  ]],
];

/** KEY_SHEET 를 대화상자 본문으로. 글은 전부 esc 를 지난다. */
function keySheetHtml(sheet) {
  const kbd = (k) => k.split("–").map((p) => `<kbd>${esc(p)}</kbd>`).join("–");
  return '<div class="keys-sheet">' + sheet.map(([title, rows]) =>
    `<section><h4>${esc(title)}</h4><dl>`
    + rows.map(([keys, text]) => `<dt>${keys.map(kbd).join(" ")}</dt><dd>${esc(text)}</dd>`).join("")
    + "</dl></section>").join("") + "</div>";
}

function openKeys() {
  openModal("단축키", keySheetHtml(KEY_SHEET));
}
$("#btn-keys").onclick = (e) => { e.currentTarget.blur(); openKeys(); };

// 포커스가 마우스로 왔는지 — 누른 바로 뒤의 focusin 이면 마우스다. Tab·스크립트로 온 포커스는 아니다.
// Tab·화살표로 포커스를 옮기기 시작하면 누른 표시를 지운다 — 단추를 누르고 500ms 안에 Tab 으로 다음
// 단추에 가면 그 focusin 을 마우스로 쳐, Enter 가 그 단추 대신 승인했다. 세 처리기는 tests/test_js_review_layout.py 가 그대로 돌린다
let lastPointerAt = -Infinity;
function notePointer() {
  lastPointerAt = performance.now();
}
function noteFocus() {
  S.focusByPointer = performance.now() - lastPointerAt < 500;
}
function noteFocusKey(e) {
  const k = String(e.key || "");
  if (k === "Tab" || k.startsWith("Arrow")) lastPointerAt = -Infinity;
}
document.addEventListener("pointerdown", notePointer, true);
document.addEventListener("focusin", noteFocus, true);
document.addEventListener("keydown", noteFocusKey, true);

/** Enter·Space 를 포커스를 가진 단추·링크에 맡길지 (GPT-6.2 Astra 리뷰) — Tab 으로 '단축키' 단추나 프로젝트 링크에
 * 가서 Enter 를 누르면 그 단추는 안 눌리고(승인이 preventDefault 한다) 지금 이미지가 승인됐다. 그래서 키보드로 온 단추·링크면
 * 승인하지 않고 브라우저가 그 단추를 누르게 둔다. **마우스로 눌러 포커스가 남은 단추는 전처럼 승인한다**(단추 대부분은 누르면
 * blur 하지만 안 하는 것도 있다 — 그 뒤 Space 승인이 그 단추를 다시 누르면 안 된다). Space 는 링크를 누르지 않으니 단추 꼴만. */
function keyForControl(e) {
  if ((e.key !== "Enter" && e.key !== " ") || S.focusByPointer) return false;
  const t = e.target;
  if (!t || typeof t.closest !== "function") return false;
  return !!t.closest(e.key === "Enter"
    ? "button, a[href], summary, [role=button], [role=link], [role=menuitem], [role=tab]"
    : "button, summary, [role=button], [role=menuitem], [role=tab]");
}

/** 라벨링 화면의 keydown (2026-11-20 에 이름을 붙였다 — tests/test_js_pan.py 가 글자로 떼어 그대로 돌린다). */
function onKeydown(e) {
  // 대화상자가 떠 있는 동안에는 Esc 말고는 아무것도 하지 않는다 — Space 가 뒤에서
  // 승인을 눌러 버리면 안 된다. 단축키 목록(?)은 ? 로도 닫는다
  if (modalOpen()) {
    if (e.key === "Escape" || (e.key === "?" && $("#modal-body .keys-sheet"))) { e.preventDefault(); closeModal(); }
    return;
  }
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (e.key === "Escape" && document.querySelector(".menu-list:not(.hidden)")) { closeMenus(); return; }
  // 라벨링이 아닌 보기(이미지 보기·영상 캡처·데이터 점검 — VIEWS)에서는 키를 그 보기가 받거나 버린다. V 도 여기서 본다.
  // 숨은 라벨링 이미지에 Space 승인이 먹으면 안 된다
  if (viewKeydown(e)) return;

  // Ctrl 을 누르고 있는 동안만 모드를 반대로. (누르는 순간부터 커서도 바뀐다)
  if (e.key === "Control" || e.ctrlKey) {
    if (!S.ctrl) { S.ctrl = true; renderMode(); }
    if (e.key === "Control") return;
  }

  // 가릴 영역을 그리는 중(다각형 2026-11-20 · 끄는 사각형 11-29)의 W·A·S·D 는 화면 이동 — 누르고 있는 키의 반복은 다 그린 뒤에도
  // 뗄 때까지 여기서 받는다
  if (panKeyDown(e)) { e.preventDefault(); return; }
  // 다각형을 그리는 중 — Enter 닫기·Esc 버리기·Backspace/Del/Ctrl+Z 마지막 점 지우기, Space 는 승인하지 않는다
  if (S.poly && polyKey(e)) { e.preventDefault(); return; }
  // 가릴 영역 사각형을 끄는 중 — 다각형처럼 W·A·S·D 옆의 Q·E·T 는 막는다(정하고 다음 장으로 가 끄던 사각형을 버린다)
  // Space·Enter·↑·↓·Esc 도 다각형처럼 — rectKey
  if (rectDrawing() && rectKey(e)) { e.preventDefault(); return; }

  // 한글 입력 상태면 e.key 가 'ㅋ' 이다 (이미지 보기의 Ctrl+'ㅁ' 와 같다, 2026-11-05)
  if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === "z" || e.key === "ㅋ" || e.code === "KeyZ")) {
    e.preventDefault(); undo(); return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;

  // 집중 모드 — 글자(`)로도 키 자리(Backquote — 1 왼쪽)로도 받는다(2026-12-14): 한글 입력기가 조합 중이면 e.key 가 'Process' 이고,
  // 자판에 따라 그 자리의 글자가 다르다. Shift 를 누른 ~ 는 받지 않는다
  if (e.key === "`" || (e.code === "Backquote" && !e.shiftKey)) {
    e.preventDefault(); if (!e.repeat) setFocusMode(!focusMode()); return;
  }

  switch (e.key) {
    // 누르고 있을 때의 반복 입력은 버린다 — 화면에 뜨지도 않은 다음 이미지까지 승인·건너뜀이 찍혔다
    case " ":
    case "Enter":
      if (keyForControl(e)) break;      // Tab 으로 온 단추·링크 — 그 단추를 누른다
      e.preventDefault();
      // 끝 안내가 떠 있으면 승인하지 않는다 — 이미 끝낸 장이다(renderListDone)
      if (S.listDone != null) { if (!e.repeat) toast("이 장은 이미 끝냈습니다 — 다른 이미지를 열거나(↓·목록·위 안내의 단추), × 로 안내를 닫고 이 장을 계속 보세요"); break; }
      if (!e.repeat) setStatus("approved"); break;
    case "s": case "S": case "ㄴ":
      e.preventDefault(); if (!e.repeat) skipOrAdvance(); break;
    // 목록이 세로라 위·아래로 넘긴다 (2026-11-03 사용자 요청, 전에는 ←·→). 누르고 있으면 계속 넘어간다 (step 의 held)
    case "ArrowDown": e.preventDefault(); step(1, e.repeat); break;
    case "ArrowUp":   e.preventDefault(); step(-1, e.repeat); break;
    case "Delete": case "Backspace":
      if (S.msel >= 0) { e.preventDefault(); deleteMask(S.msel); }
      else if (S.sel >= 0) { e.preventDefault(); pushUndo(); S.boxes.splice(S.sel, 1); S.sel = -1; markDirty(); refresh(); }
      break;
    case "Escape": selectBox(-1); break;
    case "f": case "F": case "ㄹ": fitView(); break;
    case "d": case "D": case "ㅇ": e.preventDefault(); setMode("pan"); break;
    case "b": case "B": case "ㅠ": e.preventDefault(); setMode("box"); break;
    case "c": case "C": case "ㅊ": e.preventDefault(); setMode("sam"); break;
    case "m": case "M": case "ㅡ": e.preventDefault(); setMode("mask"); break;
    case "r": case "R": case "ㄱ": e.preventDefault(); samRefineSelected(); break;
    case "h": case "H": case "ㅗ":
      e.preventDefault();
      if (focusMode() && !S.histOpen) setFocusMode(false);      // 변경 내역은 오른쪽 칸에 있다 — 열 때는 패널을 보인다
      toggleHistory(); break;
    case "g": case "G": case "ㅎ": e.preventDefault(); openSamePlace(); break;
    case "p": case "P": case "ㅔ": e.preventDefault(); togglePred(); break;
    case "q": case "Q": case "ㅂ": case "ㅃ": e.preventDefault(); setDomain("cctv"); break;
    case "w": case "W": case "ㅈ": case "ㅉ": e.preventDefault(); setDomain("noncctv"); break;
    case "e": case "E": case "ㄷ": case "ㄸ": e.preventDefault(); setDomain("drone"); break;
    case "t": case "T": case "ㅅ": case "ㅆ": e.preventDefault(); tagAndNext(); break;
    case "?": e.preventDefault(); openKeys(); break;     // 단축키 전체
    case "a": case "A": case "ㅁ":
      // 예측 비교의 맨 위 항목 받기 (빠짐 = 추가, 클래스 = 바꾸기, 박스 = 맞추기)
      if (S.predOn) {
        e.preventDefault();
        const f = S.findings.find((x) => FIND.accept[x.kind]);
        if (f) acceptFinding(f); else toast("받을 항목이 없습니다");
      }
      break;
    default:
      if (/^[1-9]$/.test(e.key)) { e.preventDefault(); setClass(Number(e.key) - 1); }
  }
}
window.addEventListener("keydown", onKeydown);

window.addEventListener("keyup", (e) => {
  panKeyUp(e);
  if (e.key === "Control" || !e.ctrlKey) {
    if (S.ctrl) { S.ctrl = false; renderMode(); }
  }
});
// 창 밖으로 포커스가 나가면 Ctrl 이 눌린 채로 남는 것을 막는다. W·A·S·D 화면 이동도 놓는다(뗀 것을 받지 못한다).
window.addEventListener("blur", () => {
  panStop();
  if (S.ctrl) { S.ctrl = false; renderMode(); }
});

window.addEventListener("resize", resizeCanvas);
new ResizeObserver(resizeCanvas).observe($("#canvas-wrap"));
window.addEventListener("beforeunload", (e) => {
  if (S.dirty || S.saving) { e.preventDefault(); e.returnValue = ""; }
});

/* ───────────────────────── 시작 ───────────────────────── */

/* 상단 프로젝트 고르기. 목록은 루트 앱이 준다(/api/projects — BASE 를 붙이지 않는다).
 * `--config` 로 하나만 띄웠으면 그 주소가 없으므로 고르기도 그리지 않는다. 탭 서버면 '데이터 → 새 프로젝트…' 를 보인다
 * (`can_create`, 2026-11-29 — project.js. 그 대화상자의 주소도 루트의 /api/projects… 다). */
async function loadProjects() {
  if (!$("#projects")) return;
  let list = [];
  try {
    const res = await fetch("/api/projects");
    if (!res.ok) return;
    const data = await res.json();
    list = data.projects || [];
    for (const id of ["#btn-new-project", "#new-project-sep"]) $(id)?.classList.toggle("hidden", !data.can_create);
  } catch (err) {
    return;                       // 고르기가 없어도 검수는 되어야 한다
  }
  renderProjects(list);
  // 첫 화면(이미지가 하나도 없음)의 '다른 프로젝트 열기' 는 프로젝트가 둘 이상일 때만 — 상태보다 늦게 오면 다시 그린다
  S.projectCount = list.length;
  if (!S.cur) renderEmptyHint();
}

/** 프로젝트 고르기 (전에는 프로젝트마다 탭, GPT-6.2 Astra 비평 '선택기 하나로'). 단추에 지금 프로젝트의 제목,
 *  펼치면 프로젝트마다 그 주소로 가는 링크(지금 것에 on — ✓). 둘 이상일 때만 보인다. 제목은 사람이 적으니 글자로만 넣는다.
 *  여닫기는 '데이터'·'모델' 과 같은 .menu 코드다(링크를 누르면 메뉴를 닫고 그 주소로 간다 — 고치던 것은 beforeunload 가 묻는다). */
function renderProjects(list) {
  const box = $("#projects"), ul = $("#proj-list");
  if (!box || !ul) return;
  const cur = list.find((p) => p.base === BASE);
  box.classList.toggle("hidden", list.length < 2);
  if (list.length < 2) return;
  ul.innerHTML = "";
  for (const p of list) {
    const a = document.createElement("a");
    const on = p === cur;
    a.className = "menu-item proj-item" + (on ? " on" : "");
    a.href = p.base;
    a.textContent = p.title;
    a.title = on ? `지금 프로젝트 (${p.base})` : `${p.title} 프로젝트로 이동 (${p.base})`;
    if (on) a.setAttribute("aria-current", "page");
    ul.appendChild(a);
  }
  $("#proj-cur").textContent = cur ? cur.title : "프로젝트";
  if (cur) document.title = `${cur.title} · 로컬 자동 라벨링`;
}

(async function main() {
  resizeCanvas();
  renderMode();
  try { if (localStorage.getItem("histOpen") === "1") toggleHistory(true); } catch { /* 없으면 접힌 채로 */ }
  try { if (localStorage.getItem("predOn") === "1") togglePred(true); } catch { /* 없으면 꺼진 채로 */ }
  try { const v = localStorage.getItem(CUR_TAG_KEY); if (v) S.curTag = Number(v); } catch { /* 없으면 안 고른 채로 */ }
  loadTagPick();
  try { if (localStorage.getItem("filtersOpen") === "1") toggleFilters(true); } catch { /* 없으면 접힌 채로 */ }
  loadProjects();       // 실패해도 검수는 되어야 하므로 기다리지 않는다
  try {
    await loadState();
    loadMaskTemplates();  // 가릴 영역 템플릿 — 실패해도 검수는 되어야 하므로 기다리지 않는다
    loadSamStatus();      // 실패해도 검수는 되어야 하므로 기다리지 않는다
    refreshResumeButton();
    refreshWslButtons();  // 같은 이유. WSL 이 잠들어 있으면 깨우는 데 몇 초 걸린다

    // 주소에 #ids=812,904 가 있으면 그 목록부터 연다 (라벨 점검 결과를 바로 고칠 때). 목록을 못 받으면 openIds 가
    // 상태를 되돌려 두므로 아래의 보통 목록으로 이어 간다 (예전에는 '초기화 실패' 로 빈 화면에 멈췄다).
    const hashIds = idsFromHash();
    if (hashIds) {
      try {
        await openIds(hashIds);
        return;
      } catch (err) {
        toast(`주소의 id 목록을 열지 못했습니다: ${err.message}`, true);
      }
    }

    await loadImageList();

    // 검수 대기가 없으면(예: 시드만 넣은 첫 실행) 빈 화면 대신
    // 실제로 이미지가 있는 상태로 필터를 옮겨 준다.
    if (!S.images.length) {
      const fallback = ["approved", "pending", "reviewed", "unlabeled", "skipped", "trashed"]
        .find((s) => (S.counts?.[s] || 0) > 0);
      if (fallback) {
        $("#filter-status").value = fallback;
        await loadImageList();
      }
    }

    if (S.images.length) await loadImage(S.images[0].id);
    // 지난번에 이미지 보기·영상 캡처에서 닫았으면 그대로 연다(#ids= 로 연 때는 라벨링 그대로)
    let last = null;
    try { last = localStorage.getItem(VIEW_KEY); } catch { /* 없으면 라벨링 */ }
    if (viewOf(last)) await setView(last);
  } catch (err) {
    toast(`초기화 실패: ${err.message}`, true);
  }
})();
