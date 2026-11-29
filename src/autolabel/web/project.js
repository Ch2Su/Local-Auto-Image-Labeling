/* 새 프로젝트 — 시작 모델에서 클래스 가져오기 (2026-11-29, projects.create_project·classmap.py).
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
  readSeq: 0,           // 마지막 읽기 요청 — 늦게 온 옛 응답은 버린다
  busy: false,
};
const NP_NAME_MAX = 64;        // classmap.NAME_MAX
const NP_PROJECT_RE = /^[a-z0-9][a-z0-9_-]*$/;   // projects._NAME
const NP_PROJECT_MAX = 40;     // projects.NAME_MAX
const NP_RESERVED = ["train", "runs", "models", "weights", "data", "export", "p", "api"];   // projects.RESERVED

function npNorm(s) {
  return String(s ?? "").trim().toLowerCase();
}

/** 프로젝트 클래스 이름으로 못 쓰는 이유 (classmap.name_problem 과 같다). */
function npNameProblem(name) {
  if (!name) return "클래스 이름이 비어 있습니다";
  if (name.length > NP_NAME_MAX) return `클래스 이름 '${name.slice(0, 20)}…' 이 ${NP_NAME_MAX}자를 넘습니다`;
  if ([...name].some((c) => c.charCodeAt(0) < 32)) return `클래스 이름 '${name}' 에 줄바꿈·탭 같은 제어 문자가 있습니다`;
  if (name.startsWith("#")) return `클래스 이름 '${name}' — '#' 로 시작하면 classes.txt 에서 주석으로 읽힙니다`;
  return null;
}

/** 새 프로젝트 이름(주소에 들어간다)으로 못 쓰는 이유 — 꼴만(이미 있는 이름·폴더는 서버가 본다). */
function npProjectNameProblem(name) {
  if (!name) return "프로젝트 이름을 적으세요";
  if (!NP_PROJECT_RE.test(name)) return "프로젝트 이름은 영소문자·숫자로 시작하고 영소문자·숫자·_·- 만 됩니다(주소 /p/<이름>/)";
  if (name.length > NP_PROJECT_MAX) return `프로젝트 이름이 ${NP_PROJECT_MAX}자를 넘습니다`;
  if (NP_RESERVED.includes(name)) return `'${name}' 은 쓸 수 없는 이름입니다`;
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
    const name = String(p.name ?? "").trim();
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
  const aliases = {};
  for (const mid of [...target.keys()].sort((a, b) => a - b)) {
    const m = byId.get(mid), t = target.get(mid);
    if (npNorm(m) !== npNorm(t)) aliases[m] = t;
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
    throw err;
  }
  return data;
}

const npMB = (b) => `${(b / 1048576).toFixed(b < 10485760 ? 1 : 0)}MB`;

async function openNewProject() {
  NP.names = []; NP.sel = new Map(); NP.manual = []; NP.weights = ""; NP.busy = false; NP.readSeq++;
  openModal("새 프로젝트 — 시작 모델에서 클래스 가져오기", `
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
  $("#np-name").focus();

  try {
    const data = await rootApi("/api/projects/weights");
    const sel = $("#np-weights");
    if (!sel) return;                                  // 그 사이 닫았다
    const opts = (data.weights || []).map((w) => {
      const uses = w.uses && w.uses.length ? ` · ${w.uses.join(", ")}` : "";
      return `<option value="${esc(w.path)}">${esc(w.path)} (${npMB(w.size)}${esc(uses)})</option>`;
    });
    sel.innerHTML = `<option value="">${opts.length ? "목록에서 고르기…" : "weights/·models/ 에 가중치가 없습니다 — 아래에 경로를 적으세요"}</option>` + opts.join("");
  } catch (err) {
    const sel = $("#np-weights");
    if (sel) sel.innerHTML = `<option value="">목록을 받지 못했습니다 — 아래에 경로를 적으세요</option>`;
  }
}

async function npRead() {
  const path = ($("#np-path")?.value || "").trim();
  if (!path) { toast("가중치 파일 경로를 적거나 목록에서 고르세요", true); return; }
  const seq = ++NP.readSeq;
  $("#np-info").textContent = "클래스를 읽는 중… (처음에는 몇 초 걸립니다)";
  $("#np-read").disabled = true;
  try {
    const info = await rootApi("/api/projects/inspect", { method: "POST", body: { path } });
    if (seq !== NP.readSeq || !$("#np-info")) return;     // 다른 파일을 읽기 시작했거나 닫았다
    NP.names = info.names || [];
    NP.sel = new Map(); NP.manual = NP.manual.filter((m) => !NP.names.some((n) => npNorm(n.name) === npNorm(m)));
    NP.weights = info.path;
    const arch = info.arch ? ` · ${info.arch}` : "";
    $("#np-info").innerHTML = `<b>${esc(info.file)}</b> — 검출 모델${esc(arch)} · 클래스 ${info.nc}개 (체크포인트의 model.names) · ${npMB(info.size)}`;
    $("#np-cols").classList.remove("hidden");
    $("#np-find").value = "";
    npRenderList();
    npRender();
  } catch (err) {
    if (seq !== NP.readSeq || !$("#np-info")) return;
    NP.names = []; NP.sel = new Map(); NP.weights = "";
    $("#np-info").innerHTML = `<span class="err">읽지 못했습니다: ${esc(err.message)}</span>`;
    $("#np-cols").classList.add("hidden");
    npRender();
  } finally {
    if (seq === NP.readSeq && $("#np-read")) $("#np-read").disabled = false;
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
  if (e.target.checked) NP.sel.set(id, as.value.trim() || name);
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
  const name = input.value.trim();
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
  NP.busy = true;
  npRender();
  try {
    const r = await rootApi("/api/projects", { method: "POST", body: { name, title, weights: NP.weights, classes: picks } });
    toast(`'${r.title}' 프로젝트를 만들었습니다 — 그 탭으로 갑니다`);
    closeModal();
    setTimeout(() => { location.href = r.base_url; }, 400);
  } catch (err) {
    NP.busy = false;
    toast(`만들지 못했습니다: ${err.message}`, true);
    npRender();
    if ($("#np-problems")) $("#np-problems").insertAdjacentHTML("afterbegin", `<div>서버: ${esc(err.message)}</div>`);
  }
}

$("#btn-new-project")?.addEventListener("click", () => { closeMenus(); openNewProject(); });
