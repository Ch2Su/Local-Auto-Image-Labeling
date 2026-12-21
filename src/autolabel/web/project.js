/* 새 프로젝트 — 시작 모델에서 클래스 가져오기 (projects.create_project·classmap.py).
 *
 * '데이터 → 새 프로젝트…' 대화상자. 시작 가중치(Ultralytics 검출 .pt)를 고르면 서버가 체크포인트의 model.names 를 읽어 주고
 * (파일 이름으로 짐작하지 않는다), 사람이 클래스를 고르고(이름 바꾸기·같은 이름으로 합치기) 모델에 없는 클래스를 더한다.
 * 만들면 그 프로젝트 탭으로 간다 — 학습 전에는 고른 가중치가 자동 라벨링에 쓰인다.
 *
 * - 이 주소들은 **루트 앱**의 것이다(`/api/projects…` — 탭 목록과 같이 BASE 를 붙이지 않는다). `--config` 로 하나만 띄운 서버에는
 *   없어서 메뉴 줄이 숨는다(app.js loadProjects 가 `can_create` 를 본다).
 * - 프로젝트 클래스 순서 = 박스가 가리키는 번호: 고른 모델 클래스를 모델 번호 순으로, 그 뒤에 더한 클래스. 화면의 미리 보기가 그
 *   번호를 보인다.
 * - `npPlan` 은 서버 `classmap.plan_classes` 와 같은 규칙이다(고치면 둘 다 — tests/test_js_project.py 가 같은 입력으로 견준다).
 *   서버가 다시 검사하므로 화면의 검사는 미리 보여 주기다.
 */

const NP = {
  names: [],            // 읽은 모델 클래스 [{id, name}] (모델 번호 순)
  sel: new Map(),       // 고른 모델 번호 → 프로젝트에서 쓸 이름
  manual: [],           // 모델에 없는 손 라벨 클래스
  weights: "",          // 클래스를 읽은 가중치 경로(사람이 적은 그대로)
  sha: "",              // 그 파일의 지문(inspect 의 sha256) — 만들기에 실어, 읽은 뒤 바뀐 파일이면 서버가 409(3차 리뷰 P1-03)
  readSeq: 0,           // 마지막 읽기 요청 — 늦게 온 옛 응답은 버린다
  reading: 0,           // 답을 기다리는 읽기의 readSeq(없으면 0) — 그 읽기가 아직 마지막 것일 때만 '클래스 읽기' 를 끈다(npReadBtn)
  busy: false,          // 만들기 요청 중 — 창을 닫고 다시 열어도 그대로(다시 연 창에서 두 번 만들지 않게, V7[4])
  dlg: 0,               // 이 창의 표(openModal — modalIs 로 아직 열려 있는지 본다)
};
const NP_NAME_MAX = 64;        // classmap.NAME_MAX
const NP_PROJECT_RE = /^[a-z0-9][a-z0-9_-]*$/;   // projects._NAME
const NP_PROJECT_MAX = 40;     // projects.NAME_MAX
const NP_RESERVED = ["train", "runs", "models", "weights", "data", "export", "p", "api"];   // projects.RESERVED
const NP_WIN_DEVICE_RE = /^(con|prn|aux|nul|com[0-9]|lpt[0-9])$/;   // projects.WIN_DEVICE — Windows 장치 이름(그 폴더를 못 만든다)
// 이름 앞뒤에서 떼는 글자 — 서버(Python)의 str.strip()(str.isspace)과 같은 모음이다. JS 의 trim() 은 U+0085·0x1C–0x1F 를 남기고
// U+FEFF 를 떼어 화면과 서버가 갈렸다(2026-12-04 8c34aa0 검증 A3 — 끝에 U+0085 가 붙은 모델 클래스를 그대로 고르면 서버는 받는데
// 화면은 '제어 문자' 로 막았다). tests/test_js_project.py 가 0–0xFFFF 의 모든 글자로 Python 과 견준다.
const NP_STRIP_RE = /^[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g;

/** 이름 앞뒤의 빈칸을 뗀다 — 서버의 str.strip() 과 같게(NP_STRIP_RE). */
function npStrip(s) {
  return String(s ?? "").replace(NP_STRIP_RE, "");
}

function npNorm(s) {
  return npStrip(s).toLowerCase();
}

/** 프로젝트 클래스 이름으로 못 쓰는 이유 (classmap.name_problem 과 같다 — 줄바꿈으로 읽히는 U+0085·U+2028·U+2029 도 막고 '?' 로 보인다). */
function npNameProblem(name) {
  if (!name) return "클래스 이름이 비어 있습니다";
  const cps = [...name];          // 글자 수는 코드 포인트로 — Python len 과 같게(length 는 UTF-16 단위라 이모지를 둘로 셌다, 8c34aa0 검증 A3)
  if (cps.length > NP_NAME_MAX) return `클래스 이름 '${cps.slice(0, 20).join("")}…' 이 ${NP_NAME_MAX}자를 넘습니다`;
  const ctl = (c) => c.charCodeAt(0) < 32 || "\u0085\u2028\u2029".includes(c);
  if (cps.some(ctl)) return `클래스 이름 '${cps.map((c) => (ctl(c) ? "?" : c)).join("")}' 에 줄바꿈·탭 같은 제어 문자가 있습니다`;
  if (name.startsWith("#")) return `클래스 이름 '${name}' — '#' 로 시작하면 classes.txt 에서 주석으로 읽힙니다`;
  return null;
}

/** 새 프로젝트 이름(주소에 들어간다)으로 못 쓰는 이유 — 꼴만(이미 있는 이름·폴더는 서버가 본다). */
function npProjectNameProblem(name) {
  if (!name) return "프로젝트 이름을 적으세요";
  if (!NP_PROJECT_RE.test(name)) return "프로젝트 이름은 영소문자·숫자로 시작하고 영소문자·숫자·_·- 만 됩니다(주소 /p/<이름>/)";
  if (name.length > NP_PROJECT_MAX) return `프로젝트 이름이 ${NP_PROJECT_MAX}자를 넘습니다`;
  if (NP_RESERVED.includes(name)) return `'${name}' 은 쓸 수 없는 이름입니다`;
  if (NP_WIN_DEVICE_RE.test(name)) return `'${name}' 은 Windows 가 장치 이름으로 쓰는 이름이라 쓸 수 없습니다`;
  return null;
}

/** 프로젝트 클래스와 class_map — classmap.plan_classes 와 같은 규칙. names: [{id, name}], picks: [{name, model}] (순서대로). */
function npPlan(names, picks) {
  const byId = new Map(names.map((n) => [n.id, n.name]));
  const byNorm = new Map();
  for (const n of names) {
    const k = npNorm(n.name);
    if (!byNorm.has(k)) byNorm.set(k, []);
    byNorm.get(k).push(n.id);
  }
  const problems = [];
  const classes = [];
  const first = new Map();           // norm → 처음 표기
  const target = new Map();          // 모델 번호 → 프로젝트 이름
  for (const p of picks) {
    const name = npStrip(p.name);
    const why = npNameProblem(name);
    if (why) { problems.push(why); continue; }
    const key = npNorm(name);
    if (!first.has(key)) { first.set(key, name); classes.push(name); }
    if (p.model == null) continue;
    const mid = p.model;
    if (!byId.has(mid)) problems.push(`모델에 ${mid}번 클래스가 없습니다`);
    else if (target.has(mid)) problems.push(`모델의 ${mid}번 '${byId.get(mid)}' 을 두 번 골랐습니다`);
    else target.set(mid, first.get(key));
  }
  if (!classes.length && !problems.length) problems.push("클래스를 하나 이상 고르거나 더하세요");
  for (const [key, name] of first) {
    for (const mid of byNorm.get(key) || []) {
      const got = target.get(mid);
      if (got == null) {
        problems.push(`'${name}' 은 모델에도 있는 이름입니다(모델의 ${mid}번) — 모델의 '${byId.get(mid)}' 을 함께 고르세요. ` +
                      "고르지 않으면 그 예측이 이 클래스로 들어옵니다");
      } else if (npNorm(got) !== key) {
        problems.push(`'${name}' 은 모델에도 있는 이름입니다(모델의 ${mid}번) — 모델의 '${byId.get(mid)}' 을 '${got}' 로 바꾸면서 ` +
                      `'${name}' 을 프로젝트 클래스로 둘 수 없습니다(프로젝트로 학습한 모델의 '${name}' 과 갈립니다)`);
      }
    }
  }
  // 별칭 키는 대소문자·빈칸을 가리지 않고 하나, 빈 이름은 안 된다 — plan_classes 의 seen_alias 와 같다
  const order = [...target.keys()].sort((a, b) => a - b);
  const seenAlias = new Map();
  for (const mid of order) {
    const k = npNorm(byId.get(mid)), t = target.get(mid);
    if (k === npNorm(t)) continue;
    if (!k) problems.push(`모델의 ${mid}번 클래스 이름이 비어 있어 '${t}' 로 바꿔 가져올 수 없습니다`);
    else if ((seenAlias.has(k) ? seenAlias.get(k) : npNorm(t)) !== npNorm(t)) {
      problems.push(`모델에 대소문자·빈칸만 다른 '${byId.get(mid)}' 이 여럿이라 서로 다른 이름으로 바꿔 가져올 수 없습니다`);
    } else seenAlias.set(k, npNorm(t));
  }
  const aliases = {};
  const aliasKeys = new Set();
  for (const mid of order) {
    const m = byId.get(mid), t = target.get(mid);
    if (npNorm(m) !== npNorm(t) && !aliasKeys.has(npNorm(m))) { aliases[m] = t; aliasKeys.add(npNorm(m)); }
  }
  return { classes, aliases, problems: [...new Set(problems)], target };
}

/** 지금 화면의 고른 것 → 서버에 보낼 순서(고른 모델 클래스를 모델 번호 순으로, 그 뒤에 더한 클래스). */
function npPicks() {
  const picks = [];
  for (const n of NP.names) {
    if (NP.sel.has(n.id)) picks.push({ name: NP.sel.get(n.id), model: n.id });
  }
  for (const m of NP.manual) picks.push({ name: m, model: null });
  return picks;
}

async function rootApi(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(errorText(data.detail ?? data.error) || `HTTP ${res.status}`);
    err.status = res.status;
    err.data = data;              // 409 의 덧붙인 값(weights_changed — 시작 모델 파일이 읽은 뒤 바뀌었다)
    throw err;
  }
  return data;
}

const npMB = (b) => `${(b / 1048576).toFixed(b < 10485760 ? 1 : 0)}MB`;

async function openNewProject() {
  NP.names = []; NP.sel = new Map(); NP.manual = []; NP.weights = ""; NP.sha = ""; NP.readSeq++;   // busy 는 그대로(위 NP)
  NP.dlg = openModal("새 프로젝트 — 시작 모델에서 클래스 가져오기", `
    <div class="np">
      <div class="np-grid">
        <label for="np-name">이름</label>
        <div class="np-line"><input id="np-name" maxlength="40" placeholder="예: cones (영소문자·숫자·_-, 주소 /p/이름/)" autocomplete="off">
          <input id="np-title" maxlength="60" placeholder="탭에 보일 제목 (비우면 이름)" autocomplete="off"></div>
        <label for="np-weights">시작 모델</label>
        <div class="np-line"><select id="np-weights"><option value="">가중치 목록을 받는 중…</option></select></div>
        <label for="np-path">파일</label>
        <div class="np-line"><input id="np-path" placeholder="Ultralytics 검출 가중치(.pt) 경로 — 위에서 고르거나 직접 적기(직접 학습한 best.pt 도)" autocomplete="off">
          <button id="np-read" class="btn btn-sm">클래스 읽기</button></div>
      </div>
      <div id="np-info" class="dim np-info">시작 모델을 고르면 그 체크포인트에 든 클래스(model.names)를 읽어 보여 줍니다.</div>
      <div class="np-cols hidden" id="np-cols">
        <div class="np-col">
          <div class="np-head"><b>모델 클래스</b><span id="np-count" class="dim"></span><span class="spacer"></span>
            <input id="np-find" placeholder="찾기" autocomplete="off">
            <button id="np-all" class="linkbtn" title="보이는 줄을 모두 고릅니다">모두</button>
            <button id="np-none" class="linkbtn" title="보이는 줄을 모두 풉니다">풀기</button></div>
          <div id="np-list" class="np-list"></div>
          <div class="dim np-tip">고른 클래스만 자동 라벨링에 들어옵니다. 오른쪽 칸에서 프로젝트에서 쓸 이름으로 바꿀 수 있고,
            같은 이름을 주면 한 클래스로 합칩니다. 바꾼 이름은 프로젝트 설정(class_map)에 남아 나중에 가중치를 바꿔도 같은 클래스로 갑니다.</div>
        </div>
        <div class="np-col">
          <div class="np-head"><b>프로젝트 클래스</b><span class="dim">번호 = 박스가 가리키는 번호</span></div>
          <ol id="np-preview" class="np-preview"></ol>
          <div class="np-add"><input id="np-manual" maxlength="64" placeholder="모델에 없는 클래스 더하기 (손으로 라벨)" autocomplete="off">
            <button id="np-manual-add" class="btn btn-sm">더하기</button></div>
          <div id="np-problems" class="np-problems"></div>
        </div>
      </div>
      <div class="np-foot"><span id="np-foot-note" class="dim">만들면 그 프로젝트 탭으로 갑니다. 이미지를 넣은 뒤 '모델 → 자동 라벨링' 이 고른 가중치로 돕니다.</span>
        <button id="np-create" class="btn btn-primary" disabled>만들기</button></div>
    </div>`);
  $("#np-weights").onchange = () => {
    const v = $("#np-weights").value;
    if (!v) return;
    $("#np-path").value = v;
    npRead();
  };
  $("#np-read").onclick = () => npRead();
  $("#np-path").addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") npRead();
  });
  $("#np-name").addEventListener("input", npRender);
  $("#np-find").addEventListener("input", npRenderList);
  $("#np-all").onclick = () => npSelectVisible(true);
  $("#np-none").onclick = () => npSelectVisible(false);
  $("#np-list").addEventListener("change", npListChange);
  $("#np-list").addEventListener("input", npListInput);
  $("#np-manual-add").onclick = npAddManual;
  $("#np-manual").addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") npAddManual();
  });
  $("#np-preview").addEventListener("click", (e) => {
    const b = e.target.closest("[data-drop]");
    if (!b) return;
    NP.manual = NP.manual.filter((m) => m !== b.dataset.drop);
    npRender();
  });
  $("#np-create").onclick = npCreate;
  npRender();               // 만드는 중에 다시 연 창은 처음부터 '만드는 중…'(busy — 2026-12-05 264755c 검증 C5)
  $("#np-name").focus();

  // 이 창의 표 — 목록을 받는 사이 닫고 다시 열었으면 새 창의 칸을 옛 답으로 덮지 않는다(새 창은 제 요청을 보냈다 — 덮으면 새 창에서 고른
  // 가중치가 '목록에서 고르기…' 로 돌아간다. 시작 모델 창 openModelChange 와 같다 — 2026-12-09 Gemini 묶음 15 P3)
  const dlg = NP.dlg;
  try {
    const data = await rootApi("/api/projects/weights");
    const sel = $("#np-weights");
    if (!modalIs(dlg) || !sel) return;                 // 그 사이 닫았거나 다시 열었다
    const opts = (data.weights || []).map((w) => {
      const uses = w.uses && w.uses.length ? ` · ${w.uses.join(", ")}` : "";
      return `<option value="${esc(w.path)}">${esc(w.path)} (${npMB(w.size)}${esc(uses)})</option>`;
    });
    sel.innerHTML = `<option value="">${opts.length ? "목록에서 고르기…" : "weights/·models/ 에 가중치가 없습니다 — 아래에 경로를 적으세요"}</option>` + opts.join("");
  } catch (err) {
    const sel = $("#np-weights");
    if (modalIs(dlg) && sel) sel.innerHTML = `<option value="">목록을 받지 못했습니다 — 아래에 경로를 적으세요</option>`;
  }
}

/** '클래스 읽기' 단추 — 만드는 중이거나 마지막 읽기가 답을 기다리는 동안 끈다. 읽기가 마지막 것이 아니게 되면(만들기의 409 가 읽은
 *  것을 버렸다 — readSeq 를 올린다) 그 읽기가 끝나기를 기다리지 않고 다시 켠다(2026-12-21 Gemini 묶음 21 P2 — 전에는 그 읽기의
 *  finally 가 '마지막 것일 때만' 켜서, 만드는 중에 읽기를 누른 뒤 409 가 오면 단추가 창을 다시 열 때까지 꺼져 있었다). */
function npReadBtn() {
  const btn = $("#np-read");
  if (btn) btn.disabled = NP.busy || (NP.reading !== 0 && NP.reading === NP.readSeq);
}

async function npRead() {
  // 만드는 중에는 읽지 않는다 — Enter·목록 고르기는 꺼진 단추를 거치지 않는다. 읽으면 만들기가 보낸 것과 다른 클래스가 창에 남고,
  // 만들기의 409 가 그 새 읽기를 버렸다(Gemini 묶음 21 P2)
  if (NP.busy) return;
  const path = ($("#np-path")?.value || "").trim();
  if (!path) { toast("가중치 파일 경로를 적거나 목록에서 고르세요", true); return; }
  const seq = ++NP.readSeq;
  NP.reading = seq;
  $("#np-info").textContent = "클래스를 읽는 중… (처음에는 몇 초 걸립니다)";
  npReadBtn();
  try {
    const info = await rootApi("/api/projects/inspect", { method: "POST", body: { path } });
    if (seq !== NP.readSeq || !$("#np-info")) return;     // 다른 파일을 읽기 시작했거나 닫았다
    NP.names = info.names || [];
    NP.sel = new Map(); NP.manual = NP.manual.filter((m) => !NP.names.some((n) => npNorm(n.name) === npNorm(m)));
    NP.weights = info.path;
    NP.sha = info.sha256 || "";
    const arch = info.arch ? ` · ${info.arch}` : "";
    $("#np-info").innerHTML = `<b>${esc(info.file)}</b> — 검출 모델${esc(arch)} · 클래스 ${info.nc}개 (체크포인트의 model.names) · ${npMB(info.size)}`;
    $("#np-cols").classList.remove("hidden");
    $("#np-find").value = "";
    npRenderList();
    npRender();
  } catch (err) {
    if (seq !== NP.readSeq || !$("#np-info")) return;
    NP.names = []; NP.sel = new Map(); NP.weights = ""; NP.sha = "";
    $("#np-info").innerHTML = `<span class="err">읽지 못했습니다: ${esc(err.message)}</span>`;
    $("#np-cols").classList.add("hidden");
    npRender();
  } finally {
    if (NP.reading === seq) NP.reading = 0;
    npReadBtn();
  }
}

function npVisible() {
  const q = npNorm($("#np-find")?.value);
  return NP.names.filter((n) => !q || npNorm(n.name).includes(q) || String(n.id) === q);
}

function npRenderList() {
  const box = $("#np-list");
  if (!box) return;
  const rows = npVisible().map((n) => {
    const on = NP.sel.has(n.id);
    const as = on ? NP.sel.get(n.id) : n.name;
    return `<div class="np-row${on ? " on" : ""}" data-id="${n.id}">
      <input type="checkbox" ${on ? "checked" : ""} aria-label="${esc(n.name)} 고르기">
      <span class="np-mid">${n.id}</span><span class="np-mname" title="${esc(n.name)}">${esc(n.name)}</span>
      <input class="np-as" value="${esc(as)}" maxlength="64" ${on ? "" : "disabled"} aria-label="${esc(n.name)} 의 프로젝트 이름" autocomplete="off">
    </div>`;
  });
  box.innerHTML = rows.join("") || `<div class="dim np-empty">맞는 클래스가 없습니다</div>`;
  $("#np-count").textContent = `${NP.sel.size} / ${NP.names.length} 고름`;
}

function npListChange(e) {
  const row = e.target.closest(".np-row");
  if (!row || e.target.type !== "checkbox") return;
  const id = Number(row.dataset.id);
  const name = NP.names.find((n) => n.id === id)?.name ?? "";
  const as = row.querySelector(".np-as");
  if (e.target.checked) NP.sel.set(id, npStrip(as.value) || name);
  else { NP.sel.delete(id); as.value = name; }
  as.disabled = !e.target.checked;
  row.classList.toggle("on", e.target.checked);
  $("#np-count").textContent = `${NP.sel.size} / ${NP.names.length} 고름`;
  npRender();
}

function npListInput(e) {
  if (!e.target.classList.contains("np-as")) return;
  const id = Number(e.target.closest(".np-row").dataset.id);
  if (NP.sel.has(id)) { NP.sel.set(id, e.target.value); npRender(); }
}

function npSelectVisible(on) {
  for (const n of npVisible()) {
    if (on && !NP.sel.has(n.id)) NP.sel.set(n.id, n.name);
    if (!on) NP.sel.delete(n.id);
  }
  npRenderList();
  npRender();
}

function npAddManual() {
  const input = $("#np-manual");
  const name = npStrip(input.value);
  if (!name) return;
  const why = npNameProblem(name);
  if (why) { toast(why, true); return; }
  // 모델에 있는 이름이면 그 모델 클래스를 고른다 — 손 클래스로 두면 그 모델 클래스의 예측이 이름으로 들어와 뜻이 섞인다
  const hit = NP.names.find((n) => npNorm(n.name) === npNorm(name));
  if (hit && !NP.sel.has(hit.id)) {
    NP.sel.set(hit.id, hit.name);
    npRenderList();
    toast(`'${hit.name}' 은 모델에 있는 클래스라 왼쪽 목록에서 골랐습니다 — 모델 예측도 이 클래스로 들어옵니다`);
  } else if ([...NP.sel.values(), ...NP.manual].some((v) => npNorm(v) === npNorm(name))) {
    toast(`'${name}' 은 이미 있습니다`);
  } else {
    NP.manual.push(name);
  }
  input.value = "";
  npRender();
}

/** 오른쪽 미리 보기·문제·만들기 단추. 목록(왼쪽)은 다시 그리지 않는다 — 이름 칸에 쓰는 중인 포커스를 지킨다. */
function npRender() {
  const out = $("#np-preview");
  if (!out) return;
  const plan = npPlan(NP.names, npPicks());
  const from = new Map();                      // norm(프로젝트 이름) → [모델 클래스 이름]
  for (const [mid, t] of plan.target) {
    const k = npNorm(t);
    if (!from.has(k)) from.set(k, []);
    from.get(k).push(NP.names.find((n) => n.id === mid)?.name ?? String(mid));
  }
  out.innerHTML = plan.classes.map((c, i) => {
    const src = from.get(npNorm(c)) || [];
    const renamed = src.some((m) => npNorm(m) !== npNorm(c));
    const tag = !src.length ? `<span class="np-tag manual">손 라벨</span>`
      : `<span class="np-from">← ${esc(src.join(", "))}</span>${src.length > 1 ? `<span class="np-tag">합침</span>` : renamed ? `<span class="np-tag">이름 바꿈</span>` : ""}`;
    const drop = !src.length ? ` <button class="linkbtn" data-drop="${esc(c)}" title="빼기">×</button>` : "";
    return `<li><span class="np-pid">${i}</span><span class="np-pname">${esc(c)}</span>${tag}${drop}</li>`;
  }).join("") || `<li class="dim">왼쪽에서 고르거나 아래에서 더하세요</li>`;
  const name = ($("#np-name")?.value || "").trim();
  const problems = [...plan.problems];
  const nameWhy = npProjectNameProblem(name);
  if (nameWhy && name) problems.unshift(nameWhy);
  // 읽기 전에는 문제 칸을 비워 둔다
  $("#np-problems").innerHTML = NP.names.length ? problems.map((p) => `<div>${esc(p)}</div>`).join("") : "";
  $("#np-create").disabled = NP.busy || !NP.names.length || !!nameWhy || plan.problems.length > 0;
  $("#np-create").textContent = NP.busy ? "만드는 중…" : "만들기";
  npReadBtn();                                 // 만드는 동안 '클래스 읽기' 도 끈다
}

async function npCreate() {
  if (NP.busy) return;
  const name = ($("#np-name").value || "").trim();
  const title = ($("#np-title").value || "").trim();
  const picks = npPicks();
  const plan = npPlan(NP.names, picks);
  if (npProjectNameProblem(name) || plan.problems.length || !NP.weights) { npRender(); return; }
  const renamed = Object.entries(plan.aliases).map(([m, t]) => `${m} → ${t}`);
  const msg = `프로젝트 '${title || name}' 을 만듭니다.\n\n` +
    `시작 모델: ${NP.weights}\n클래스 ${plan.classes.length}개: ${plan.classes.join(", ")}` +
    (renamed.length ? `\n이름 바꿔 가져옴: ${renamed.join(", ")}` : "") +
    `\n\n데이터는 data/${name}/ 에 따로 만들어지고 지금 프로젝트는 그대로입니다.`;
  if (!confirm(msg)) return;
  // 이 요청을 낸 창 — 만드는 동안 닫고 다시 열면(같은 대화상자여도) 그 창은 닫거나 서버 글을 넣지 않는다. busy 는 창을 다시 열어도
  // 그대로라 다시 연 창에서 두 번째 만들기를 보내지 못한다(mcApply 와 같다)
  const dlg = NP.dlg;
  NP.busy = true;
  npRender();
  try {
    const body = { name, title, weights: NP.weights, classes: picks, ...(NP.sha ? { sha256: NP.sha } : {}) };
    const r = await rootApi("/api/projects", { method: "POST", body });
    toast(`'${r.title}' 프로젝트를 만들었습니다 — 그 탭으로 갑니다`);
    if (modalIs(dlg)) closeModal();
    // 넘어가기를 부른 뒤 busy 를 푼다 — 이 탭에 남으면(저장 안 된 이미지·올리는 중인 영상이 '사이트에서 나가시겠습니까?' 를 띄워
    // 사람이 머물렀다) 다시 연 창에서 다음 프로젝트를 만들 수 있게(2026-12-05 264755c 검증 C1 — 전에는 풀 길이 없어 새로 고칠 때까지
    // 만들기가 꺼져 있었다). 넘어가면 이 페이지는 곧 내려간다
    setTimeout(() => {
      location.href = r.base_url;
      NP.busy = false;
      npRender();
    }, 400);
  } catch (err) {
    NP.busy = false;
    toast(`만들지 못했습니다: ${err.message}`, true);
    if (err.status === 409 && err.data && err.data.weights_changed && modalIs(dlg)) {
      // 읽은 뒤 그 파일이 바뀌었다 — 고른 번호는 옛 모델의 것이니 읽은 것을 버려 '만들기' 를 끄고 다시 읽게 한다(4차 리뷰: 전에는 단추가
      // 켜진 채 같은 옛 지문으로 다시 보내 같은 409 를 받았다). 지문만 비우면 안 된다 — 지문 없는 만들기는 옛 화면처럼 견주지 않는다.
      // 다시 연 창(그 창이 다시 읽은 것)은 건드리지 않는다
      NP.names = []; NP.sel = new Map(); NP.weights = ""; NP.sha = ""; NP.readSeq++;
      if ($("#np-info")) $("#np-info").innerHTML = `<span class="err">${esc(err.message)}</span>`;
      $("#np-cols")?.classList.add("hidden");
    }
    npRender();                 // 열린 새 프로젝트 창(다시 연 것이어도)의 단추를 다시 켠다 — 그 창이 없으면 아무것도 안 한다
    if (modalIs(dlg) && $("#np-problems")) $("#np-problems").insertAdjacentHTML("afterbegin", `<div>서버: ${esc(err.message)}</div>`);
  }
}

$("#btn-new-project")?.addEventListener("click", () => { closeMenus(); openNewProject(); });


/* 시작 모델 바꾸기 — 이미 있는 프로젝트 (projects.change_model·classmap.plan_model_change).
 *
 * '모델 → 시작 모델 바꾸기…'. 지금 프로젝트의 클래스 번호는 그대로이고(박스가 그 번호를 든다) 새 모델에서 받을 새 클래스만 뒤에
 * 붙는다. 모델 클래스 → 프로젝트 클래스 잇기는 이름으로 한다 — 이름이 프로젝트 클래스와 같은 모델 클래스는 늘 이어져 고칠 수 없고,
 * 나머지는 골라서 받을 이름을 적는다(지금 클래스면 그리로, 아니면 새 클래스). 바꾼 이름은 class_map 에 남는다.
 * - 이 주소들은 **프로젝트 앱**의 것이다(`api()` — BASE 를 붙인다). 새 프로젝트 만들기(루트 앱)와 다르다.
 * - 규칙은 서버 한 곳이다 — 고칠 때마다 `POST model/plan` 이 미리 보기를 돌려준다(화면은 그것을 그리기만 한다. 같은 규칙을 JS 로
 *   옮겨 두지 않았다). 늦게 온 옛 응답은 버린다(`MC.seq`).
 * - 설정 파일을 다시 쓰는 것은 '새 프로젝트' 로 만든 프로젝트뿐이다. 손으로 쓰는 config.yaml 은 그 파일에 적을 내용만 보인다.
 */

const MC = {
  cur: null,            // GET model — 지금 시작 모델·클래스·class_map
  names: [],            // 고른 가중치의 모델 클래스 [{id, name}]
  fixed: new Set(),     // 프로젝트 클래스와 이름이 같아 늘 이어지는 모델 번호
  sel: new Map(),       // 고른 모델 번호 → 받을 프로젝트 클래스 이름
  drop: new Set(),      // 지울 옛 별칭 키(이 모델에 없는 것)
  weights: "",          // 읽은 가중치 경로(서버가 돌려준 대로)
  sha: "",              // 그 파일의 지문(읽은 답의 sha256 — MC.names 가 이 파일의 것이다). 바꾸기에 실어, 읽은 뒤 바뀐 파일이면 서버가
                        // 409(3차 리뷰 P1-03). mcBody 에는 넣지 않는다(미리 보기 본문 견주기와 상관없다)
  plan: null,           // 마지막 미리 보기
  planFor: "",          // 그 미리 보기가 답한 본문(mcBody 의 JSON) — 지금 본문과 같을 때만 바꾸기를 켜고 보낸다(mcRenderFoot·mcApply)
  seq: 0,               // 마지막 읽기·미리 보기 요청 — 고칠 때 올린다(mcSchedule)
  pending: false,       // 고친 뒤 아직 미리 보기를 못 받았다
  timer: 0,
  reading: "",          // 읽는 중인 가중치 경로(mcRead — 끝나면 비운다)
  keep: false,          // 그 읽기가 사람이 고친 것을 새 목록 위에 다시 얹는 다시 읽기다(mcRefresh → mcRead)
  chosen: false,        // 지금 모델(읽은 것·읽는 중인 것)을 사람이 골랐다 — 목록에서 고르기·'클래스 읽기'·경로 칸 Enter(mcReadChosen).
                        // 창을 열 때 코드가 채워 읽은 지금 시작 모델은 아니다 — 사람이 그 모델을 다시 읽어도(MC.filled, mcRefresh —
                        // 바꾸기가 끝나면 새 시작 모델로 간다)
  filled: new Set(),    // 창을 열 때의 지금 시작 모델의 경로 — GET model 의 base·base_path(서버가 그 파일을 적는 글), 그 글을 읽은 답의 경로도(mcRead)
  typed: false,         // 경로 칸의 글을 사람이 적었다 — 창을 다시 열어도·코드가 지금 시작 모델을 읽어도 그 글은 그대로 둔다
  mine: new Map(),      // 마지막 읽기 뒤 사람이 고르거나 풀거나 이름을 고친 모델 번호 → 그 줄의 모델 클래스 이름(나머지 줄의 sel 은 서버가
                        // 처음 고른 것 — 다시 얹을 때 번호와 이름이 둘 다 같은 줄에만 얹는다, mcRead)
  rekeep: "",           // 다시 얹는 읽기가 실패한 가중치 — 고친 것을 그대로 두었다가 그 파일을 다시 읽으면 다시 얹는다(mcRead·mcSchedule)
  busy: false,          // 바꾸기 요청 중 — 창을 닫고 다시 열어도 그대로(다시 연 창에서 두 번 바꾸지 않게, V7[4])
  dlg: 0,               // 이 창의 표(openModal — modalIs 로 아직 열려 있는지 본다)
};

/** 서버에 보낼 고른 것 — 고정(이름이 같은 것)은 뺀다(서버가 저절로 잇는다). */
function mcPicks(names, sel, fixed) {
  const out = [];
  for (const n of names) {
    if (!fixed.has(n.id) && sel.has(n.id)) out.push({ model: n.id, name: sel.get(n.id) });
  }
  return out;
}

/** 지금 고른 것으로 서버에 보낼 본문 — 미리 보기(mcSchedule)와 바꾸기(mcApply)가 같은 것을 보낸다. 지울 별칭은 정렬한다(같은 것이면
 *  같은 글이 되게 — MC.planFor 와 견준다). */
function mcBody() {
  return { weights: MC.weights, picks: mcPicks(MC.names, MC.sel, MC.fixed), drop_aliases: [...MC.drop].sort() };
}

/** 미리 보기의 프로젝트 클래스 줄 — 번호마다 이어지는 모델 클래스 이름과 새로 붙는지. rows 는 plan.rows. */
function mcGroups(classes, nOld, rows) {
  const from = classes.map(() => []);
  for (const r of rows) {
    if (r.id != null && r.id >= 0 && r.id < classes.length) from[r.id].push(r.name);
  }
  return classes.map((name, id) => ({ id, name, from: from[id], added: id >= nOld }));
}

/** 시작 모델 창을 연다. typed — 다시 연 창에 그대로 둘 경로 칸의 글(바꾸기가 끝나 다시 연 창 — mcRefresh. 사람이 적은 글이다). */
async function openModelChange(typed = "") {
  Object.assign(MC, { cur: null, names: [], fixed: new Set(), sel: new Map(), drop: new Set(), weights: "", sha: "", plan: null,
                      planFor: "", pending: false, reading: "", keep: false, chosen: false, filled: new Set(), typed: !!typed,
                      mine: new Map(), rekeep: "" });   // busy 는 그대로(위 MC)
  MC.seq++;
  clearTimeout(MC.timer);
  MC.dlg = openModal("시작 모델 바꾸기", `
    <div class="np mc" id="mc-root">
      <div id="mc-cur" class="dim np-info">지금 설정을 받는 중…</div>
      <div class="np-grid">
        <label for="mc-weights">모델</label>
        <div class="np-line"><select id="mc-weights"><option value="">가중치 목록을 받는 중…</option></select></div>
        <label for="mc-path">파일</label>
        <div class="np-line"><input id="mc-path" placeholder="Ultralytics 검출 가중치(.pt) 경로 — 위에서 고르거나 직접 적기" autocomplete="off">
          <button id="mc-read" class="btn btn-sm">클래스 읽기</button></div>
      </div>
      <div id="mc-info" class="dim np-info"></div>
      <div class="np-cols hidden" id="mc-cols">
        <div class="np-col">
          <div class="np-head"><b>모델 클래스</b><span id="mc-count" class="dim"></span><span class="spacer"></span>
            <input id="mc-find" placeholder="찾기" autocomplete="off"></div>
          <div id="mc-list" class="np-list"></div>
          <div class="dim np-tip">프로젝트 클래스와 이름이 같은 모델 클래스는 늘 그 클래스로 이어집니다(잠김). 나머지는 고른 것만 받고,
            오른쪽 칸에 적은 이름이 지금 클래스면 그리로, 아니면 새 클래스로 뒤에 붙습니다. 지금 클래스의 번호는 바뀌지 않습니다.</div>
        </div>
        <div class="np-col">
          <div class="np-head"><b>프로젝트 클래스</b><span class="dim">번호 = 박스가 가리키는 번호</span></div>
          <ol id="mc-preview" class="np-preview"></ol>
          <div id="mc-aliases" class="mc-aliases"></div>
          <div id="mc-problems" class="np-problems"></div>
        </div>
      </div>
      <pre id="mc-snippet" class="mc-snippet hidden"></pre>
      <div class="np-foot"><span id="mc-note" class="dim"></span>
        <button id="mc-apply" class="btn btn-primary" disabled>바꾸기</button></div>
    </div>`);
  $("#mc-weights").onchange = () => {
    const v = $("#mc-weights").value;
    if (!v) return;
    $("#mc-path").value = v;
    // 목록이 넣은 글은 사람이 적은 글이 아니다 — 친 뒤 목록에서 지금 시작 모델을 고르면, 바꾸기가 끝나 다시 연 창이 그 옛 경로를 '적어 둔
    // 글' 로 넘겨받아 '클래스 읽기' 한 번에 되돌리는 '바꾸기' 가 켜졌다. 다른 모델이면 읽은 뒤 고른 모델이다
    MC.typed = false;
    mcReadChosen();
  };
  $("#mc-read").onclick = () => mcReadChosen();
  $("#mc-path").addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    // '클래스 읽기' 를 누른 것과 같다 — 읽는 중에는 그 단추가 꺼져 있으니 Enter 도 읽지 않는다(전에는
    // 코드가 채운 지금 시작 모델을 읽는 중에 누른 Enter 가 꺼진 단추를 지나 그 모델을 사람이 고른 것으로 만들었다)
    if (e.key === "Enter" && !$("#mc-read")?.disabled) mcReadChosen();
  });
  // 경로 칸에 적은 글은 사람의 것이다 — 코드가 지금 시작 모델로 덮지 않고 다시 연 창에도 넘긴다(mcRefresh). 적기만 한 것은 고른 것이
  // 아니다 — 읽어야 그 모델이 된다(전에는 경로 칸에 치기만 해도 손댄 창이 되어, 바꾸기가 끝나면 코드가
  // 채운 옛 시작 모델을 다시 읽고 그리로 되돌리는 '바꾸기' 를 켰다 — 칸에는 친 경로가 보이는 채로). 비우면 다시 코드가 채울 수 있다
  $("#mc-path").addEventListener("input", () => { MC.typed = String($("#mc-path")?.value ?? "").trim() !== ""; });
  $("#mc-find").addEventListener("input", mcRenderList);
  $("#mc-list").addEventListener("change", mcListChange);
  $("#mc-list").addEventListener("input", mcListInput);
  $("#mc-aliases").addEventListener("change", (e) => {
    const k = e.target.dataset?.alias;
    if (k == null) return;
    if (e.target.checked) MC.drop.add(k); else MC.drop.delete(k);     // 지울 별칭은 늘 사람이 고른 것이다(읽으면 비운다)
    mcSchedule();
  });
  $("#mc-apply").onclick = mcApply;
  if (typed) $("#mc-path").value = typed;
  mcRenderFoot();           // 바꾸는 중에 다시 연 창은 처음부터 '바꾸는 중…'(busy) — 전에는 시작 모델 파일이 있어 읽기까지 가야
                            // 그렸다(2026-12-05 264755c 검증 C5·D4)

  const dlg = MC.dlg;
  const opened = MC.seq;                              // 창을 연 때의 표 — 지금 설정이 오기 전에 사람이 읽기를 시작했으면 올라가 있다(아래)
  let cur;
  try {
    cur = await api("/api/model");
  } catch (err) {
    if (modalIs(dlg) && $("#mc-cur")) $("#mc-cur").innerHTML = `<span class="err">지금 설정을 받지 못했습니다: ${esc(err.message)}</span>`;
    return;
  }
  if (!modalIs(dlg)) return;                          // 그 사이 닫았거나 다시 열었다
  MC.cur = cur;
  mcRenderCur();
  const c = MC.cur;
  // 지금 설정이 오기 전에 사람이 읽기를 시작했다(그동안은 '클래스 읽기' 가 켜져 있어 그 단추·Enter 가 읽는다) — 그 읽기를 두고, 코드의
  // 읽기도 안내 글도 넣지 않는다(전에는 코드가 지금 시작 모델을 읽어 표를 올려 사람의 읽기를 말없이
  // 버렸고, 고른 모델(MC.chosen)은 남아 바꾸기가 끝나면 옛 시작 모델을 다시 얹는 읽기로 읽고 그리로 되돌리는 '바꾸기' 를 켰다)
  const theirs = MC.seq !== opened;
  const base = String(c.base ?? "").trim();
  // 창을 열 때의 지금 시작 모델 — 설정에 적힌 글(base)과 서버가 그 파일을 적는 글(base_path — 읽기의 답 path·가중치 목록과 같은 글)을
  // 지금 설정을 받자마자 둘 다 안다. 사람이 그 파일을 목록에서 고르거나 서버의 글로 적어 읽어도 고른 모델이 아니다 — 코드의 읽기가 끝났든 아니든
  // (전에는 서버의 글을 코드의 읽기가 끝나야 알아, 그 읽기가 끝나기 전·실패한 뒤에 목록에서 같은
  // 파일을 고르면 고른 모델이 되었다)
  if (c.base_exists) MC.filled = new Set([base, String(c.base_path ?? "").trim()].filter(Boolean));
  if (c.base_exists && base) {                         // 지금 모델로 먼저 열어 둔다 — class_map 만 고칠 때도 이 화면이다
    if (!theirs) {
      if (!MC.typed) $("#mc-path").value = c.base;     // 사람이 적은 글(그 사이 적었거나 다시 연 창이 넘겨받은 것)은 덮지 않는다
      mcRead(c.base);                                  // 코드가 고른 읽기 — MC.chosen 이 아니다(다시 읽어도 — MC.filled)
    }
  } else if (!theirs) {
    // 시작 모델 파일이 없거나 설정에 model.base 가 없다 — 채워 읽을 시작 모델 글이 없다(지금 설정 줄은 기본 파일을 '설정에 없어 기본' 으로
    // 적는다 — mcRenderCur). model.base 가 없을 때 서버가 쓰는 기본 파일(base_path)은 MC.filled 에만 둔다 — 목록에서 그 파일을 골라도 고른
    // 모델이 아니다. 전에는 빈 글을 읽어 오류를 알렸다(sm-1). 그 파일을 채워 읽지도 않는다 — 사람이 고르지 않았는데 미리 보기가 '바꾸기'
    // 를 켜, 누르면 설정에 없던 model.base 를 새로 적게 된다(sm-1 의 처음 고침을 본 리뷰 R1: 처음 고침은 열자마자 그 파일을 읽었고, 그때는
    // 미리 보기(projects.plan_change)가 그 시작 모델을 'None' 으로 적어 'base: None' 을 적으라고 하거나 쓰기까지 했다 — plan_change 도 고쳤다)
    $("#mc-info").textContent = "모델을 고르면 그 체크포인트의 클래스(model.names)를 읽어 지금 프로젝트 클래스와 이어 봅니다.";
  }
  try {
    const data = await api("/api/model/weights");
    const sel = $("#mc-weights");
    if (!modalIs(dlg) || !sel) return;
    const opts = (data.weights || []).map((w) => {
      const uses = w.uses && w.uses.length ? ` · ${w.uses.join(", ")}` : "";
      return `<option value="${esc(w.path)}">${esc(w.path)} (${npMB(w.size)}${esc(uses)})</option>`;
    });
    sel.innerHTML = `<option value="">${opts.length ? "목록에서 고르기…" : "weights/·models/ 에 가중치가 없습니다 — 아래에 경로를 적으세요"}</option>` + opts.join("");
  } catch (err) {
    const sel = $("#mc-weights");
    if (modalIs(dlg) && sel) sel.innerHTML = `<option value="">목록을 받지 못했습니다 — 아래에 경로를 적으세요</option>`;
  }
}

/** 지금 설정 줄 — GET model 로 받은 MC.cur 를 그린다(창을 열 때·바꾸기가 끝났을 때 mcRefresh). 설정에 model.base 가 없으면 서버가 쓰는
 *  기본 파일(base_path)을 '설정에 없어 기본' 으로 적는다 — 전에는 '(없음)' 이라, 목록에서 그 파일을 고르면 읽은 모델 줄의 '지금 시작
 *  모델' 과 어긋났다(2026-12-05 0937f1a 독립 재검증 sm-1 을 고친 뒤). */
function mcRenderCur() {
  const c = MC.cur;
  if (!c || !$("#mc-cur")) return;
  const aliases = Object.entries(c.class_map || {}).map(([k, v]) => `${k} → ${v}`);
  const shown = c.base ? `<b>${esc(c.base)}</b>`
    : c.base_path ? `<b>${esc(c.base_path)}</b> (설정에 없어 기본)` : "<b>(없음)</b>";
  $("#mc-cur").innerHTML =
    `지금 시작 모델 ${shown}${c.base_exists ? "" : ` <span class="err">— 파일이 없습니다</span>`}` +
    ` · 자동 라벨링 가중치 <b>${esc(c.active)}</b>${c.trained ? " (학습한 것)" : " (학습 전 — 시작 모델)"}` +
    ` · 클래스 ${c.classes.length}개` + (aliases.length ? ` · class_map ${esc(aliases.join(", "))}` : "") +
    (c.class_map_error ? `<div class="err">${esc(c.class_map_error)}</div>` : "") +
    (c.alias_problems?.length ? `<div class="err">${c.alias_problems.map(esc).join("<br>")}</div>` : "");
}

/** 바꾸기가 끝났을 때 그사이 다시 연 창을 새 설정에 맞춘다(mcApply — 그 창은 바꾸기 전 설정으로 그렸다). base — 바꾼 시작 모델(PUT 의 답).
 *  창이 든 것은 셋이다 — 사람이 고른 모델(MC.chosen), 사람이 고친 줄·지울 별칭(MC.mine·MC.drop), 경로 칸에 적은 글(MC.typed).
 *  - 고른 모델도 고친 것도 없는 창은 새 설정으로 다시 연다 — 새 시작 모델을 읽어 새 class_map 으로 처음 고르고 가중치 목록도 새로 받는다.
 *    경로 칸에 적은 글은 다시 연 창에 그대로 둔다. 찾기 칸·경로 칸에 적기만 한 것은 고른 것이 아니다(3988424 독립 검증 mp-1 — 전에는 그런 창도 손댄 창이 되어, 코드가 채운 옛 시작 모델을 다시 읽고 그리로 되돌리는 '바꾸기' 를 켰다).
 *    코드가 채워 읽은 지금 시작 모델을 사람이 다시 읽은 것(Enter·'클래스 읽기'·목록에서 같은 파일 — MC.filled)도 고른 것이 아니다
 *    (전에는 경로 칸이 비지 않았으면 고른 모델이 되어, 같은 까닭으로 되돌리는 '바꾸기' 를 켰다).
 *  - 그 밖의 창은 적은 경로·고른 모델·이름·지울 별칭을 그대로 두고 지금 설정 줄과 미리 보기만 새로 한다(2026-12-05 264755c 검증 C2 —
 *    전에는 처음부터 다시 열어 그 창에서 고르던 것을 지웠다). 사람이 시작한 읽기는 그 읽기 그대로 다시(고친 것을 버리는 읽기), 사람이 고른
 *    가중치는 새 설정으로 다시 읽고, 코드가 채운 지금 시작 모델에서 고친 창은 바꾼 시작 모델(base)을 읽는다 — 옛 모델을 다시 읽으면
 *    '바꾸기' 가 방금 바꾼 것을 되돌리는 것이 된다(mp-1). 다시 읽기는 서버가 새 class_map·새 클래스로 처음 고른 것(과 잠금·'지금 시작
 *    모델' 표시) 위에 **사람이 고친 줄과 지울 별칭만** 다시 얹는다(`mcRead(…, true)` — 다시 읽는 동안 고친 것도, 번호와 모델 클래스
 *    이름이 같은 줄에만). 전에는 한 줄이라도 고친 창은 고른 것 전부를 그대로 다시 물어,
 *    옛 class_map 으로 서버가 처음 고른 다른 줄이 첫 바꾸기의 별칭을 사람 모르게 되돌렸고(키가 같고 대상만 바뀌면 '빠지는 별칭' 에도 안
 *    보였다), 이제 잠긴 줄의 고른 것을 보내 '바꾸기' 가 꺼진 채 멈췄으며, 고치지 않은 창의 다시 읽기는 그 사이 고른 것을 읽기가 끝날 때
 *    말없이 지웠다. 미리 보기를 받을 때까지 바꾸기는 꺼진다. */
async function mcRefresh(base = "") {
  if (!MC.chosen && !MC.mine.size && !MC.drop.size && !MC.rekeep) {
    openModelChange(MC.typed ? String($("#mc-path")?.value ?? "") : "");
    return;
  }
  const dlg = MC.dlg;
  if (!MC.chosen && base) {                            // 코드가 채운 지금 시작 모델에서 고쳤다 — 그 모델은 이제 옛 시작 모델이다
    if (!MC.typed) $("#mc-path").value = base;
    mcRead(base, true);
  } else if (MC.reading) mcRead(MC.reading, MC.keep);  // 사람이 시작한 읽기는 그대로(고친 것을 버린다 — mcSchedule)
  else if (MC.weights) mcRead(MC.weights, true);
  let cur;
  try {
    cur = await api("/api/model");
  } catch (err) {
    if (modalIs(dlg) && $("#mc-cur")) $("#mc-cur").innerHTML = `<span class="err">바뀐 설정을 받지 못했습니다: ${esc(err.message)}</span>`;
    return;
  }
  if (!modalIs(dlg)) return;
  MC.cur = cur;
  mcRenderCur();
  if (MC.plan && !MC.pending) mcRenderPlan();         // 별칭 칸은 MC.cur 의 class_map 으로 그린다 — 새 미리 보기가 먼저 왔으면 다시
}

/** 사람이 시작한 읽기 — 목록에서 고르기·'클래스 읽기'·경로 칸 Enter. 읽는 모델은 사람이 고른 것이다(MC.chosen — mcRefresh). 다만
 *  창을 열 때의 지금 시작 모델(MC.filled — 경로 글자로 본다. 설정에 적힌 글과 서버가 그 파일을 적는 글(목록의 경로)은 지금 설정을 받을 때
 *  알고, 그 밖의 글로 적은 같은 파일은 읽기가 끝날 때 서버의 답으로 본다, mcRead)을 다시 읽는 것은 고른 것이 아니다. 경로 칸이 비면 아무것도
 *  읽지 않으니 그대로다(전에는 경로 칸이 비지 않았으면 늘 고른 것이라, 코드가 채운 그대로 '클래스
 *  읽기' 만 눌러도 바꾸기가 끝난 뒤 옛 시작 모델을 다시 얹는 읽기로 읽고 그리로 되돌리는 '바꾸기' 를 켰다). 읽기가 도는 동안(코드의
 *  읽기도)에도 목록에서 고르면 읽던 것을 두고 그 모델을 읽는다 — 그동안 읽지 않는 것은 꺼진 '클래스 읽기' 단추와 경로 칸의 Enter(그
 *  처리기)뿐이다(여기서 막으면 목록에서 고른 모델을 말없이 버린다). */
function mcReadChosen() {
  const path = String($("#mc-path")?.value ?? "").trim();
  if (path) MC.chosen = !MC.filled.has(path);
  return mcRead();
}

/** 고른 가중치를 읽는다 — 서버가 지금 class_map 으로 처음 고른 것까지 돌려준다(picks 없이 묻기). want 가 없으면 경로 칸의 것.
 *  읽는 동안의 경로는 MC.reading(바꾸기가 끝났을 때 다시 읽으려고 — mcRefresh). keep 이면(바꾸기가 끝난 뒤의 다시 읽기) 읽기가 끝난 때
 *  사람이 고친 줄(MC.mine — 읽는 동안 고친 것도)과 지울 별칭을 새로 처음 고른 것 위에 다시 얹고, 그래서 본문이 달라졌으면 그것으로
 *  다시 묻는다(그 답이 올 때까지 바꾸기는 꺼진다). 찾기 칸도 그대로 둔다.
 *  - 고친 줄은 번호와 그 줄의 모델 클래스 이름이 둘 다 같은 줄에만 얹는다 — 같은 경로의 파일이 그새 다른 모델로 바뀌었으면 번호가 같아도
 *    다른 클래스다(전에는 번호만 보아 고친 이름을 다른 모델 클래스에 얹어 보냈다). 못 얹은 것은 알린다.
 *  - 다시 얹는 읽기가 실패하면 고친 것(목록·고른 것·이름·지울 별칭)을 그대로 두고 그 파일을 MC.rekeep 에 적는다 — 그 파일을 다시 읽으면
 *    (경로 글자가 같거나 서버가 돌려준 경로가 같으면 — '클래스 읽기' 로도) 다시 얹고, 줄을 고치면 다시 얹는 읽기를 한다(mcSchedule).
 *    전에는 목록을 숨기고 MC.weights 를 비워, 다음 읽기가 사람이 고른 것을 말없이 지웠다(mp-2).
 *  - 그 실패 안내는 실패한 파일을 적고 그 파일을 다시 읽는 길만 권한다 — 경로 칸에는 사람이 적은 다른 경로가 있을 수 있다(mcRefresh 는
 *    적은 글을 덮지 않는다). 그래도 다른 파일을 읽어 고친 것을 버리면 몇 개를 버렸는지 창에 적는다(전에는 파일 이름 없이 '같은 파일을 클래스 읽기로' 를 권해, 그 단추가 경로 칸의 다른 파일을 읽고 고친 것을 알림 없이 버렸다).
 *  - 창을 열 때의 지금 시작 모델(MC.filled)은 그 글을 읽은 답이 돌려준 경로로도 안다 — 사람이 그 파일을 다른 글자로 적어(목록의
 *    경로·'./…') 읽어도 고른 모델이 아니다(mcReadChosen). 읽은 글이나 답의 경로가 MC.filled 에
 *    있거나, 서버가 지금 시작 모델이라고 답했으면(same — 같은 파일인지를 서버가 os.path.samefile 로 본다) 고른 모델에서 뺀다. 읽기를
 *    시작할 때 MC.filled 가 아직 비었어도(지금 설정이 오기 전에 누른 Enter — openModelChange) 답을 받을 때 다시 본다(전에는 답의 경로만, 그것도 읽은 글이 MC.filled 에 없을 때만 보아, 그 전에 읽기 시작한 지금 시작 모델과 서버가
 *    글자를 맞춰 주지 않는 같은 파일(사용자 데이터 밖을 다른 대소문자로 적은 것 등)이 고른 모델로 남았다).
 *    same 은 답할 때의 시작 모델이다 — 고른 뒤 답이 오기 전에 다른 창의 바꾸기가 끝났으면 바꾼 모델을 가리킨다. 그래도 MC.chosen 을 보는
 *    곳은 mcRefresh 하나이고, 그때 고친 것이 없는 창은 새 설정으로 다시 열려 바꾼 시작 모델 — 고른 그 파일 — 을 읽으니(고친 것이 있으면
 *    창을 두고 바꾼 시작 모델을 다시 얹는 읽기로) 고른 모델을 잃지 않는다. 거꾸로 옛 시작 모델을 고른 답이 바꾸기 뒤에 오면 same 이
 *    거짓이라 MC.filled 의 글로만 안다. */
async function mcRead(want, keep = false) {
  const path = String(want ?? $("#mc-path")?.value ?? "").trim();
  if (!path) { toast("가중치 파일 경로를 적거나 목록에서 고르세요", true); return; }
  const retry = keep || (!!MC.rekeep && path === MC.rekeep);   // 다시 얹는 읽기(실패한 그것을 다시 읽는 것도)
  const seq = ++MC.seq;
  clearTimeout(MC.timer);
  MC.pending = true;
  MC.reading = path;
  MC.keep = keep;
  $("#mc-info").textContent = "클래스를 읽는 중… (처음에는 몇 초 걸립니다)";
  $("#mc-read").disabled = true;
  mcRenderFoot();
  try {
    const r = await api("/api/model/plan", { method: "POST", body: { weights: path } });
    if (seq !== MC.seq || !$("#mc-info")) return;
    if (MC.filled.has(path) && r.path) MC.filled.add(r.path);           // 창을 열 때의 그 모델 — 서버가 적는 경로도 안다(mp-1)
    // 지금 시작 모델을 다시 읽었다 — 답의 경로가 창을 열 때의 그 모델의 글이거나(읽은 글이 그 글이었으면 바로 위에서 더했다) 서버가
    // 지금 시작 모델이라고 답했다(same). 고른 모델이 아니다(sm-1 — same 은 위 머리말)
    if ((r.path && MC.filled.has(r.path)) || r.same) MC.chosen = false;
    const again = retry || (!!MC.rekeep && r.path === MC.rekeep);
    // 다시 읽지 못한 파일(MC.rekeep)에서 고친 것이 남았는데 다른 파일을 읽었다 — 아래에서 버리니 그 수를 창에 적는다(mp-2)
    const lost = again || !MC.rekeep ? "" : [MC.mine.size ? `고친 줄 ${MC.mine.size}개` : "",
                                             MC.drop.size ? `지울 별칭 ${MC.drop.size}개` : ""].filter(Boolean).join("·");
    const lostFrom = MC.rekeep;
    // 끝난 때의 것 — [번호, 고칠 때 그 줄의 모델 클래스 이름, 받기, 받을 이름]
    const mine = again ? [...MC.mine].map(([id, mname]) => [id, mname, MC.sel.has(id), MC.sel.get(id)]) : [];
    const drop = again ? new Set(MC.drop) : new Set();
    MC.names = r.names || [];
    MC.fixed = new Set((r.rows || []).filter((x) => x.fixed).map((x) => x.model));
    MC.sel = new Map((r.picks || []).map((p) => [p.model, p.name]));
    MC.drop = new Set();
    MC.mine = new Map();
    MC.rekeep = "";
    MC.weights = r.path;
    MC.sha = r.sha256 || "";
    MC.plan = r;
    MC.planFor = JSON.stringify(mcBody());              // 이 답은 서버가 처음 고른 것의 미리 보기다
    const gone = [];
    for (const [id, mname, picked, name] of mine) {
      // 그 번호가 없거나 다른 클래스인 모델(같은 경로의 파일이 그새 바뀌었다) — 얹으면 다른 모델 클래스를 그 이름으로 받는다(mp-4)
      if (!MC.names.some((n) => n.id === id && n.name === mname)) { gone.push(`${id} ${mname ?? ""}`.trim()); continue; }
      if (picked) MC.sel.set(id, name); else MC.sel.delete(id);
      MC.mine.set(id, mname);
    }
    MC.drop = drop;
    MC.reading = "";
    MC.keep = false;
    $("#mc-read").disabled = false;
    const arch = r.arch ? ` · ${r.arch}` : "";
    $("#mc-info").innerHTML = `<b>${esc(r.file)}</b> — 검출 모델${esc(arch)} · 클래스 ${r.nc}개 (체크포인트의 model.names) · ${npMB(r.size)}` +
      (r.same ? " · <b>지금 시작 모델</b>" : "") +
      (lost ? `<div class="err">다시 읽지 못한 ${esc(lostFrom)} 에서 고친 것(${lost})은 버렸습니다 — 다른 파일을 읽어 이 모델에서 서버가 처음 ` +
              `고른 것으로 시작합니다</div>` : "");
    $("#mc-cols").classList.remove("hidden");
    if (!again) $("#mc-find").value = "";
    if (gone.length) toast(`다시 읽은 모델에는 그 클래스가 없어 고친 것을 얹지 못했습니다: ${gone.join(", ")}`, true);
    if (JSON.stringify(mcBody()) === MC.planFor) {
      MC.pending = false;
      mcRenderList();
      mcRenderPlan();
    } else {                                             // 다시 얹었다 — 이 답은 얹기 전 것이라 그 본문으로 다시 묻는다(그 답이 그린다)
      MC.plan = null;
      MC.planFor = "";
      mcRenderList();
      mcSchedule();
    }
  } catch (err) {
    if (seq !== MC.seq || !$("#mc-info")) return;
    if (retry) {                                         // 고친 것은 그대로 — 그 파일을 다시 읽으면 다시 얹는다(mp-2)
      MC.rekeep = path;
      MC.plan = null; MC.planFor = ""; MC.pending = false;
      // 실패한 파일을 적고 그 파일을 다시 읽는 길만 권한다 — 경로 칸에는 사람이 적은 다른 경로가 있을 수 있다
      $("#mc-info").innerHTML = `<span class="err">다시 읽지 못했습니다: ${esc(err.message)}</span> — <b>${esc(path)}</b>. ` +
        `이 창에서 고친 것은 그대로 두었습니다. 줄을 고치거나, 경로 칸을 이 파일로 두고 '클래스 읽기' 를 누르면 이 파일을 다시 읽어 새로 ` +
        `읽은 목록 위에 다시 얹습니다(경로 칸의 다른 파일을 읽으면 고친 것은 버립니다)`;
      $("#mc-snippet").classList.add("hidden");
      mcRenderFoot();
      return;
    }
    MC.names = []; MC.plan = null; MC.planFor = ""; MC.weights = ""; MC.sha = ""; MC.pending = false;
    $("#mc-info").innerHTML = `<span class="err">읽지 못했습니다: ${esc(err.message)}</span>`;
    $("#mc-cols").classList.add("hidden");
    $("#mc-snippet").classList.add("hidden");
    mcRenderFoot();
  } finally {
    if (seq === MC.seq) {
      MC.reading = "";
      MC.keep = false;
      if ($("#mc-read")) $("#mc-read").disabled = false;
    }
  }
}

/** 고친 뒤 미리 보기를 다시 받는다(0.2초 모아서). 읽는 중에는 묻지 않는다 — 읽기가 끝나면 그 모델의 목록·고른 것으로 다시 그린다
 *  (전에는 읽는 동안 옛 목록을 고치면 이 요청이 읽기를 버려 '클래스를 읽는 중…' 과 꺼진 읽기 단추가 그대로 남았다). 사람이 시작한
 *  읽기는 그동안 고친 것을 버리고, 바꾸기가 끝난 뒤의 다시 읽기(keep)는 끝날 때 다시 얹는다(mcRead).
 *  표(MC.seq)는 묻는 때가 아니라 **고친 때** 올린다 — 앞서 나간 요청의 답은 그 뒤에 고친 것의 미리 보기가 아니다(타이머가 돌 때 올려, 앞 요청의 답이 0.2초 대기 중에 오면 그 낡은 미리 보기로 '바꾸기' 가 켜졌다 — 확인 창은 낡은 미리
 *  보기로, 보내는 것은 지금 고른 것으로 만들었다). 답은 보낸 본문과 함께 둔다(MC.planFor). */
function mcSchedule() {
  if (!MC.weights || MC.reading) return;
  // 다시 얹는 읽기가 실패한 창 — 고른 것 전부를 그대로 묻지 않고(나머지 줄은 옛 class_map 으로 서버가 처음 고른 것이다 — mcRefresh) 그
  // 파일을 다시 읽어 그 위에 고친 것을 다시 얹는다(mp-2)
  if (MC.rekeep) { mcRead(MC.rekeep, true); return; }
  const seq = ++MC.seq;
  MC.pending = true;
  mcRenderFoot();
  clearTimeout(MC.timer);
  MC.timer = setTimeout(async () => {
    const body = mcBody();
    try {
      const r = await api("/api/model/plan", { method: "POST", body });
      if (seq !== MC.seq || !$("#mc-preview")) return;
      // 바꾸기로 프로젝트 클래스가 늘면 이름이 같아 잠기는 모델 클래스가 는다(mcRefresh) — 그때만 목록을 다시 그린다(이름 칸의 포커스)
      const fixed = new Set((r.rows || []).filter((x) => x.fixed).map((x) => x.model));
      const moved = fixed.size !== MC.fixed.size || [...fixed].some((id) => !MC.fixed.has(id));
      MC.fixed = fixed;
      if (moved) mcRenderList();
      // 잠금이 바뀌어 보낼 것이 달라졌으면(잠긴 줄은 보내지 않는다) 그것으로 다시 묻는다 — 이 답은 이제 보내지 않을 줄의 문제를 담아
      // '바꾸기' 가 꺼진 채 멈췄다. 잠금은 프로젝트 클래스로만 정해져 다시 물은 답에서는 그대로다
      if (JSON.stringify(mcBody()) !== JSON.stringify(body)) { mcSchedule(); return; }
      MC.plan = r;
      MC.planFor = JSON.stringify(body);
      MC.pending = false;
      mcRenderPlan();
    } catch (err) {
      if (seq !== MC.seq || !$("#mc-preview")) return;
      MC.pending = false;
      MC.plan = null;
      $("#mc-problems").innerHTML = `<div>미리 보기를 받지 못했습니다: ${esc(err.message)}</div>`;
      mcRenderFoot();
    }
  }, 200);
}

function mcVisible() {
  const q = npNorm($("#mc-find")?.value);
  return MC.names.filter((n) => !q || npNorm(n.name).includes(q) || String(n.id) === q);
}

/** 왼쪽 목록. 줄의 '→ 프로젝트 클래스' 는 미리 보기를 받을 때마다 mcRenderPlan 이 채운다(이름 칸의 포커스를 지키려고 따로). */
function mcRenderList() {
  const box = $("#mc-list");
  if (!box) return;
  box.innerHTML = mcVisible().map((n) => {
    const fixed = MC.fixed.has(n.id);
    const on = fixed || MC.sel.has(n.id);
    const as = fixed ? n.name : (MC.sel.get(n.id) ?? n.name);
    return `<div class="np-row mc-row${on ? " on" : ""}${fixed ? " fixed" : ""}" data-id="${n.id}">
      <input type="checkbox" ${on ? "checked" : ""} ${fixed ? "disabled" : ""} aria-label="${esc(n.name)} 받기">
      <span class="np-mid">${n.id}</span><span class="np-mname" title="${esc(n.name)}">${esc(n.name)}</span>
      <input class="np-as" value="${esc(as)}" maxlength="64" ${on && !fixed ? "" : "disabled"} aria-label="${esc(n.name)} 를 받을 프로젝트 클래스" autocomplete="off">
      <span class="mc-to" data-to="${n.id}"></span>
    </div>`;
  }).join("") || `<div class="dim np-empty">맞는 클래스가 없습니다</div>`;
  mcRenderTo();
}

function mcRenderTo() {
  const rows = new Map((MC.plan?.rows || []).map((r) => [r.model, r]));
  for (const el of document.querySelectorAll("#mc-list .mc-to")) {
    const r = rows.get(Number(el.dataset.to));
    el.textContent = !r ? "" : r.id == null ? "버림" : `→ ${r.id} ${r.to}${r.added ? " (새)" : ""}`;
    el.classList.toggle("drop", !!r && r.id == null);
    el.classList.toggle("new", !!r && !!r.added);
  }
  if ($("#mc-count")) {
    const n = (MC.plan?.rows || []).filter((r) => r.id != null).length;
    $("#mc-count").textContent = `${n} / ${MC.names.length} 받음`;
  }
}

function mcListChange(e) {
  const row = e.target.closest(".mc-row");
  if (!row || e.target.type !== "checkbox") return;
  const id = Number(row.dataset.id);
  if (MC.fixed.has(id)) return;
  const name = MC.names.find((n) => n.id === id)?.name ?? "";
  const as = row.querySelector(".np-as");
  if (e.target.checked) MC.sel.set(id, npStrip(as.value) || name);
  else { MC.sel.delete(id); as.value = name; }
  as.disabled = !e.target.checked;
  row.classList.toggle("on", e.target.checked);
  MC.mine.set(id, name);
  mcSchedule();
}

function mcListInput(e) {
  if (!e.target.classList.contains("np-as")) return;
  const id = Number(e.target.closest(".mc-row").dataset.id);
  if (!MC.sel.has(id)) return;
  MC.sel.set(id, e.target.value);
  MC.mine.set(id, MC.names.find((n) => n.id === id)?.name ?? "");
  mcSchedule();
}

/** 오른쪽 미리 보기·별칭·문제·설정에 적을 내용 — 서버가 돌려준 plan 을 그대로 그린다. */
function mcRenderPlan() {
  const p = MC.plan;
  const out = $("#mc-preview");
  if (!out || !p) { mcRenderFoot(); return; }
  const nOld = p.classes.length - p.added.length;
  out.innerHTML = mcGroups(p.classes, nOld, p.rows).map((g) => {
    const renamed = g.from.some((m) => npNorm(m) !== npNorm(g.name));
    const tag = g.added ? `<span class="np-tag">새로 붙음</span>` : "";
    const src = g.from.length ? `<span class="np-from">← ${esc(g.from.join(", "))}</span>${g.from.length > 1 ? `<span class="np-tag">합침</span>` : renamed ? `<span class="np-tag">이름 바꿈</span>` : ""}`
      : `<span class="np-from">이 모델에서 받지 않음</span>`;
    return `<li class="${g.from.length ? "" : "mc-none"}"><span class="np-pid">${g.id}</span><span class="np-pname">${esc(g.name)}</span>${src}${tag}</li>`;
  }).join("");
  const old = MC.cur?.class_map || {};
  const kept = (p.kept || []).map((k) => `<label title="이 모델에는 '${esc(k)}' 가 없어 아무 일도 하지 않습니다 — 그 모델로 돌아가면 다시 먹습니다">
      <input type="checkbox" data-alias="${esc(k)}" ${MC.drop.has(k) ? "checked" : ""}> 지우기 <span class="dim">${esc(k)} → ${esc(old[k] ?? "")}</span></label>`);
  const dropped = [...MC.drop].filter((k) => !(p.kept || []).includes(k) && k in old);
  const removed = (p.removed || []).filter((k) => !MC.drop.has(k));
  $("#mc-aliases").innerHTML =
    (kept.length || dropped.length ? `<div class="dim">이 모델에 없는 예전 class_map — 그대로 둡니다:</div>${kept.join("")}` +
      dropped.map((k) => `<label><input type="checkbox" data-alias="${esc(k)}" checked> 지우기 <span class="dim">${esc(k)} → ${esc(old[k])}</span></label>`).join("") : "") +
    (removed.length ? `<div class="dim">빠지는 예전 class_map: ${removed.map((k) => esc(`${k} → ${old[k] ?? ""}`)).join(", ")} (이 모델의 그 클래스를 받지 않음)</div>` : "");
  $("#mc-problems").innerHTML = (p.problems || []).map((x) => `<div>${esc(x)}</div>`).join("");
  const snip = $("#mc-snippet");
  if (p.snippet) {
    snip.textContent = `${p.why}\n\n${p.snippet}`;
    snip.classList.remove("hidden");
  } else snip.classList.add("hidden");
  mcRenderTo();
  mcRenderFoot();
}

function mcRenderFoot() {
  const btn = $("#mc-apply");
  if (!btn) return;
  const p = MC.plan;
  let note = "";
  if (p) {
    const where = p.base ? p.base : `${p.copy_to}/start_….pt 로 복사`;
    note = `${p.effect}. 시작 모델 → ${where}` + (p.added.length ? ` · 새 클래스 ${p.added.length}개를 뒤에 붙입니다` : "");
  }
  $("#mc-note").textContent = note;
  // 미리 보기가 지금 고른 것의 답일 때만 켠다(MC.planFor — 확인 창은 그 미리 보기로, 보내는 것은 지금 고른 것으로 만든다, mp-1)
  btn.disabled = MC.busy || MC.pending || !p || !p.editable || (p.problems || []).length > 0 ||
    MC.planFor !== JSON.stringify(mcBody());
  btn.textContent = MC.busy ? "바꾸는 중…" : p && !p.editable ? "설정 파일에 직접 적으세요" : "바꾸기";
}

async function mcApply() {
  const p = MC.plan;
  if (MC.busy || MC.pending || !p || !p.editable || (p.problems || []).length) return;
  const body = mcBody();
  // 확인 창(아래 — 미리 보기 p 로 만든다)과 보내는 것(지금 고른 것)이 같은 것일 때만 — 아니면 지금 고른 것으로 다시 묻는다(mp-1)
  if (JSON.stringify(body) !== MC.planFor) { mcSchedule(); return; }
  const renamed = Object.entries(p.aliases).map(([m, t]) => `${m} → ${t}`);
  // 뒤에 붙을 번호를 이미 쓰는 박스(목록 밖 번호 — 앱 밖에서 쓴 줄·이름을 잃은 클래스. 서버 plan.adopt)는 바꾸면 새 클래스 박스가 된다 —
  // 확인 창에 수를 들어 말하고, 예면 본 수를 번호별로 실어 보낸다(서버가 지금 센 수와 견준다). 전에는
  // 이 박스를 말하지 않고 '지금 클래스 번호와 박스는 그대로입니다' 라고 한 채 서버가 그 박스를 새 클래스에 넘겼다
  const ad = p.adopt && Number(p.adopt.total) > 0 ? p.adopt : null;
  const adIds = (ad && ad.ids) || [];
  const adWhere = ad && ad.images ? ` — 그 박스가 든 이미지 ${Number(ad.images).toLocaleString()}장의 id: ${adIds.join(", ")}`
    + (ad.images > adIds.length ? ` 외 ${(ad.images - adIds.length).toLocaleString()}장` : "") : "";
  const adLine = !ad ? "" : `\n새 클래스 번호를 이미 쓰는 박스가 ${Number(ad.total).toLocaleString()}개 있습니다(`
    + (ad.boxes || []).map((b) => `번호 ${b.index} → '${b.name}' ${Number(b.n).toLocaleString()}개`).join(" · ")
    + ` — 휴지통·가려진 박스 포함, 목록에 없는 번호라 클래스 칸·필터에는 나오지 않습니다)${adWhere}`
    + `. 바꾸면 그 박스가 새 클래스 박스가 됩니다.\n`;
  const msg = `시작 모델을 바꿉니다.\n\n모델: ${MC.weights}\n` +
    (p.added.length ? `뒤에 붙는 새 클래스: ${p.added.map((a, i) => `${p.classes.length - p.added.length + i} ${a}`).join(", ")}\n` : "") +
    (renamed.length ? `class_map: ${renamed.join(", ")}\n` : "class_map: 없음\n") +
    adLine +
    (ad ? `\n지금 클래스 번호는 그대로입니다. ${p.effect}.` : `\n지금 클래스 번호와 박스는 그대로입니다. ${p.effect}.`);
  if (!confirm(msg)) return;
  const put = { ...body, ...(ad ? { adopt: Object.fromEntries((ad.boxes || []).map((b) => [String(b.index), Number(b.n)])) } : {}),
                ...(MC.sha ? { sha256: MC.sha } : {}) };
  // 이 요청을 낸 창 — 바꾸는 동안(해시·복사로 몇 초) 닫고 다시 열면 그 창은 이 답으로 닫거나 서버 글을 넣지 않는다. busy 는 창을 다시
  // 열어도 그대로라 다시 연 창에서 두 번째 바꾸기를 보내지 못한다(전에는 다시 연 창의 단추가 켜져 두 번째
  // PUT 을 보낼 수 있었고, 첫 답이 다시 연 창을 닫아 고르던 것을 버리거나 그 창에 서버 글을 넣었다)
  const dlg = MC.dlg;
  MC.busy = true;
  mcRenderFoot();
  let r;
  try {
    r = await api("/api/model", { method: "PUT", body: put });
  } catch (err) {
    MC.busy = false;
    if (err.status === 409 && err.data && err.data.adopt) {
      // 확인한 뒤(또는 미리 보기 뒤) 뒤에 붙을 번호의 박스 수가 바뀌었다 — 서버는 아무것도 바꾸지 않았다. 열린 창이면 미리 보기를 다시
      // 받아(새 수가 확인 창에 든다) 다시 누르게 한다(ce-1)
      mcRenderFoot();
      toast(`바꾸지 않았습니다 — 새 클래스 번호를 쓰는 박스 수가 확인한 뒤 바뀌었습니다. 미리 보기를 다시 받으니 새 수를 보고 다시 `
        + `누르세요. (${err.message})`, true);
      if (modalIs(MC.dlg)) mcSchedule();
      return;
    }
    if (err.status === 409 && err.data && err.data.weights_changed) {
      // 미리 보기 뒤 그 파일이 바뀌었다 — 서버는 아무것도 바꾸지 않았다. 보낸 창이 그대로면 그 파일을 다시 읽어(사람이 고친 줄만 다시
      // 얹고, 번호의 클래스가 바뀐 줄은 버린다 — mcRead(…, true)) 새 지문·미리 보기로 다시 누르게 한다(4차 리뷰: 전에는 같은 옛
      // 지문으로 다시 보내 같은 409 를 받았다). 다시 읽는 동안 '바꾸기' 는 꺼진다(MC.pending)
      toast(`바꾸지 않았습니다 — ${err.message}`, true);
      if (modalIs(dlg) && MC.weights) mcRead(MC.weights, true);
      else mcRenderFoot();
      return;
    }
    toast(`바꾸지 못했습니다: ${err.message}`, true);
    mcRenderFoot();             // 열린 시작 모델 창(다시 연 것이어도)의 단추를 다시 켠다 — 그 창이 없으면 아무것도 안 한다
    if (modalIs(dlg) && $("#mc-problems")) $("#mc-problems").insertAdjacentHTML("afterbegin", `<div>서버: ${esc(err.message)}</div>`);
    return;
  }
  MC.busy = false;
  mcRenderFoot();               // 다시 연 창의 '바꾸는 중…' 을 푼다 — 모델을 아직 안 읽은 창은 mcRefresh 가 다시 그리지 않는다
  // warning — classes.txt 를 못 썼다(바꾸기는 됐다 — 서버 config.write_classes_txt)
  toast(`시작 모델을 바꿨습니다 — ${r.base}${r.added.length ? ` · 새 클래스 ${r.added.join(", ")}` : ""}`
    + (r.warning ? ` — ${r.warning}` : ""), !!r.warning);
  if (modalIs(dlg)) closeModal();
  else if (modalIs(MC.dlg)) mcRefresh(r.base);      // 바꾸는 동안 다시 연 창은 바꾸기 전 설정으로 그렸다 — 새 설정에 맞춘다
  loadState();
}

$("#btn-model-change")?.addEventListener("click", () => { closeMenus(); openModelChange(); });
