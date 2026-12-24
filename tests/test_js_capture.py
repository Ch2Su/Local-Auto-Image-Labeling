"""영상 캡처 화면이 영상을 비울 때(capture.js capReset, 2026-11-16) — 화면 코드를 node 로 돌려 본다.

시작 시각을 고치면 0.6초 뒤 서버에 남기려고 `C.startPending` 에 들어 둔다. 그 영상을 넣거나 닫으면 `capReset` 이 타이머를 끄는데,
**들어 둔 값은 그대로 남아서** 다음에 다른 보기로 갈 때(`captureHide` → `capFlushStart`) 이미 없어진 세션에 PUT 을 보냈다(404).
`capReset`·`capFlushStart`·`captureHide` 를 capture.js 에서 글자로 떼어 그대로 돌린다. node 가 없으면 건너뛴다.

카메라를 고르는 칸의 글(app.js `camLabel` 과 capture.js 의 영상의 카메라·고칠 것·지우기 목록, 2026-11-17)도 여기서 본다 —
키 옆에 장소가 나오는가.
"""

from __future__ import annotations

import re

import pytest

from helpers import WEB, run_node
from test_js_parity import find_node, js_const, js_const_lines, js_function


@pytest.fixture(scope="module")
def got(tmp_path_factory) -> dict:
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const sent = [];",
        "const api = (path, opts) => { sent.push([opts.method, path, opts.body]); return Promise.resolve({}); };",
        "const $ = () => ({ value: '', classList: { add() {}, remove() {} } });",
        "const localStorage = { removeItem() {} }, CAP_CUR_KEY = 'cap';",
        "const capStopPoll = () => {}, capClosePreview = () => {}, capFlushKeep = () => {};",
        "let fired = 0;",
        "const C = { cur: { sid: '20261116_101500_ab12', start: '2026-11-10 12:00:00' }, frames: [], cells: [], focus: 0, anchor: 0,",
        "            keepTimer: null, keepDirty: false, shown: true,",
        "            startTimer: setTimeout(() => { fired++; }, 600000),       // 0.6초 뒤 남기려던 타이머(시험에서는 안 울린다)",
        "            startPending: { sid: '20261116_101500_ab12', start: '2026-11-10 12:00:00' } };",
        *(js_function(src, name) for name in ("capReset", "capFlushStart", "captureHide")),
        "const out = {};",
        "capReset();                                 // 그 영상을 닫았다(또는 넣었다)",
        "out.after_reset = { pending: C.startPending, timer: C.startTimer, cur: C.cur };",
        "captureHide();                              // 그리고 다른 보기로 갔다",
        "out.sent_after_closing = sent.splice(0);",
        # 닫지 않고 보기를 떠나면 고친 시각은 전처럼 바로 남긴다
        "C.cur = { sid: 's2', start: 'x' }; C.startPending = { sid: 's2', start: '2026-11-11 08:00:00' };",
        "captureHide();",
        "out.sent_when_leaving = sent.splice(0);",
        "out.pending_after_leaving = C.startPending;",
        "console.log(JSON.stringify(out));",
        "process.exit(0);",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("capture"))


CAMS_FUNCS = ("capCamFlags", "capCamNote", "capCamTitle", "capRenderCameras", "capCamEditOpen",
              "capCamDelKeys", "capCamDelCount", "capCamDelRender")


@pytest.fixture(scope="module")
def cams(tmp_path_factory) -> dict:
    """카메라를 고르는 칸의 글(2026-11-17 사용자 요청) — 키가 번호뿐이라 장소를 옆에 적는다. 영상의 카메라(`capRenderCameras`)·
    고칠 것(`capCamEditOpen`)·지우기 목록(`capCamDelRender`)을 그대로 돌려 화면에 들어가는 글을 본다(장소는 지어낸 것 — 진짜
    장소는 git 에 넣지 않는다). 이름을 만드는 `camLabel` 은 app.js 에 있다(라벨링의 카메라 필터·이미지 보기의 '옮기기' 와 함께 쓴다)."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "esc"),
        "const els = {};",
        "const $ = (q) => els[q] || (els[q] = { innerHTML: '', value: '', title: '', textContent: '', disabled: false, dataset: {},",
        "  classList: { add() {}, remove() {}, toggle() {} }, querySelectorAll: () => [] });",
        "const toast = () => {}, capCamDelClose = () => {}, capCamEditFill = () => {};",
        "const capLoadList = () => new Promise(() => {});          // 목록을 다시 받는 것은 여기서 보지 않는다",
        "const C = { cur: { camera: 'hw-02' }, cameras: [",
        "  { key: 'hw-01', kind: 'cctv', place: '가짜 나들목 북쪽', tz: '+09:00' },",
        "  { key: 'hw-02', kind: 'cctv', place: '가짜 터널 입구', split: 'test', tz: '-05:00' },",
        "  { key: 'vid-01', kind: 'cctv', place: '모름 — 영상 ' + 'a'.repeat(60) + '.mp4', tz: '+09:00' },",
        "  { key: 'x-1', kind: 'screen', place: '<b>굵게</b> & \"따옴표\"', tz: '+09:00', db: 3 },",
        "  { key: 'x-2', kind: 'phone', place: '', tz: '+09:00' },",
        "  { key: 'x-3', kind: 'phone', place: null },",
        "] };",
        js_const(app, "CAM_PLACE_MAX"),
        js_function(app, "camLabel"),
        js_function(app, "camMatches"),
        *(js_function(src, name) for name in CAMS_FUNCS),
        "capRenderCameras(); capCamEditOpen(); capCamDelRender();",
        "const parse = (html) => [...html.matchAll(/<option value=\"([^\"]*)\"(?: title=\"([^\"]*)\")?>([^<]*)<\\/option>/g)]",
        "  .map((m) => ({ value: m[1], title: m[2] ?? null, text: m[3] }));",
        "const rec = (t) => camLabel({ key: 'vid-09', place: `모름 — 영상 Screen Recording 2026-11-09 at ${t}.mp4` });",
        "console.log(JSON.stringify({ opts: parse($('#cap-camera').innerHTML), html: $('#cap-camera').innerHTML,",
        "  selected: $('#cap-camera').value, max: CAM_PLACE_MAX,",
        "  bare: camLabel({ key: 'hw-01', place: ' 가짜 나들목 북쪽 ' }), long: camLabel(C.cameras[2]),",
        "  counted: [camLabel(C.cameras[0], 12), camLabel(C.cameras[0], 0), camLabel(C.cameras[4], 3)],",
        "  recordings: [rec('14.22.31'), rec('15.40.02')],",
        "  notes: [capCamNote('hw-01'), capCamNote('hw-02'), capCamNote(''), capCamNote('gone')],",
        "  titles: [capCamTitle('vid-01'), capCamTitle(''), capCamTitle('x-3'), capCamTitle('gone')],",
        "  target: parse($('#cc-target').innerHTML), targetHtml: $('#cc-target').innerHTML, targetPick: $('#cc-target').value,",
        "  del: $('#cap-cam-del-list').innerHTML }));",
        "process.exit(0);",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("capture_cams"))


def test_delete_list_checkboxes_keep_their_size_next_to_a_long_place(cams):
    """지우기 목록의 체크박스가 줄마다 크기가 달랐다(2026-12-22 사용자) — 왼쪽 칸의 입력칸 규칙(`.cap-side input` 의 min-width: 0)이
    체크박스에도 걸려, 장소가 길어 잘리는 줄에서는 flex 가 체크박스까지 줄였다(13px → 5px). 폭은 브라우저가 정하니 여기서는 글자로만 본다."""
    css = re.sub(r"/\*.*?\*/", "", (WEB / "style.css").read_text(encoding="utf-8"), flags=re.S)
    rules = {sel.strip(): " ".join(body.split()) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)}
    assert "display: flex" in rules[".cap-cam-del-list label"]                        # 줄이는 쪽 — 체크박스가 이 안의 첫 칸이다
    assert cams["del"].count('<label><input type="checkbox"') == 6
    assert "flex: none" in rules[".cap-cam-del-list input"]


def test_camera_picker_shows_the_place_next_to_the_key(cams):
    by = {o["value"]: o for o in cams["opts"]}
    assert list(by) == ["", "hw-01", "hw-02", "vid-01", "x-1", "x-2", "x-3"]         # 자동 + 등록 순서 그대로
    assert by[""]["text"] == "자동 — 이 영상용 카메라"
    assert by["hw-01"]["text"] == "hw-01 · 가짜 나들목 북쪽 (cctv)"
    assert by["hw-02"]["text"] == "hw-02 · 가짜 터널 입구 (cctv · test 고정 · UTC-05:00)"   # 꼬리(종류·고정·시간대)는 전과 같다
    assert by["x-2"]["text"] == "x-2 (phone)" and by["x-3"]["text"] == "x-3 (phone)"   # 장소가 없으면 키만(빈 ' · ' 없이)
    assert cams["selected"] == "hw-02"                                               # 고른 카메라는 그대로 고른 채
    assert cams["bare"] == "hw-01 · 가짜 나들목 북쪽"                                 # 꼬리 없이('고칠 것' 칸)


def test_camera_picker_shortens_a_long_place_in_the_middle_and_keeps_it_whole_in_the_title(cams):
    opt = next(o for o in cams["opts"] if o["value"] == "vid-01")
    place = "모름 — 영상 " + "a" * 60 + ".mp4"
    shown = cams["long"].removeprefix("vid-01 · ")
    head, _, tail = shown.partition("…")
    assert len(shown) == cams["max"] and place.startswith(head) and place.endswith(tail) and head and tail
    assert tail.endswith(".mp4")                                                     # 이름 끝이 남는다
    assert opt["text"] == f"vid-01 · {shown} (cctv)"
    assert opt["title"] == place                                                     # 전체는 title 에
    assert cams["titles"] == [place, "", "", ""]                                     # 닫힌 칸의 title — 고른 카메라의 전체 장소


def test_recordings_with_the_same_long_prefix_stay_apart(cams):
    """앞만 남기면 자동 카메라의 '모름 — 영상 Screen Recording 2026-11-09 at 1…' 둘이 똑같이 보였다 (2026-11-17 리뷰)."""
    a, b = cams["recordings"]
    assert a != b and a.endswith("14.22.31.mp4") and b.endswith("15.40.02.mp4")


def test_camera_picker_escapes_the_place(cams):
    assert "<b>" not in cams["html"] and "<b>" not in cams["targetHtml"] and "<b>" not in cams["del"]
    opt = next(o for o in cams["opts"] if o["value"] == "x-1")
    assert opt["text"] == "x-1 · &lt;b&gt;굵게&lt;/b&gt; &amp; &quot;따옴표&quot; (screen)"


def test_the_picked_cameras_fixed_split_and_time_zone_are_said_outside_the_narrow_box(cams):
    """닫힌 칸(왼쪽 칸 300px)은 `키 · 장소` 뒤의 꼬리가 잘린다 — 고른 카메라의 고정 분할·시간대는 시작 시각 안내에도 적는다."""
    assert cams["notes"] == ["", "카메라 <b>hw-02</b> — test 고정 · UTC-05:00<br>", "", ""]
    commit = js_function((WEB / "capture.js").read_text(encoding="utf-8"), "capRenderCommit")
    assert "h += capCamNote(cam);" in commit and "sel.title = capCamTitle(cam);" in commit


def test_the_edit_picker_and_the_delete_list_show_the_place_too(cams):
    by = {o["value"]: o for o in cams["target"]}
    assert list(by) == ["hw-01", "hw-02", "vid-01", "x-1", "x-2", "x-3"]
    assert by["hw-01"] == {"value": "hw-01", "title": "가짜 나들목 북쪽", "text": "hw-01 · 가짜 나들목 북쪽"}
    assert by["x-2"]["text"] == "x-2" and cams["targetPick"] == "hw-02"               # 지금 영상이 고른 카메라를 채운다
    rows = cams["del"].split("</li>")
    assert '<span class="k">hw-01</span><span class="p">가짜 나들목 북쪽</span><span class="m">cctv</span>' in rows[0]
    assert '<span class="m">cctv · test 고정</span>' in rows[1]
    assert '<span class="p">&lt;b&gt;굵게&lt;/b&gt; &amp; &quot;따옴표&quot;</span>' in rows[3]
    assert 'class="busy"' in rows[3] and '<span class="u">DB 3장</span>' in rows[3]   # 이미지가 남은 카메라는 이유와 함께 막는다
    assert '<span class="k">x-2</span><span class="m">phone</span>' in rows[4]         # 장소가 없으면 칸도 없다


def test_the_other_camera_pickers_use_the_same_label(cams):
    """라벨링의 카메라 필터·이미지 보기의 '옮기기' — 꼬리는 이미지 수(0 도 적는다). 전에는 세 곳이 `키 · 장소` 를 따로 이었다."""
    assert cams["counted"] == ["hw-01 · 가짜 나들목 북쪽 (12)", "hw-01 · 가짜 나들목 북쪽 (0)", "x-2 (3)"]
    assert 'camLabel({ key: c.key, place: c.place || "(등록 파일에 없음)" }, c.n)' in (WEB / "app.js").read_text(encoding="utf-8")
    assert "camLabel(c, c.n)" in (WEB / "gallery.js").read_text(encoding="utf-8")
    assert "c.place}" not in (WEB / "gallery.js").read_text(encoding="utf-8")        # 손으로 잇는 사본이 없다


def test_closing_a_video_forgets_its_unsaved_start_time(got):
    assert got["after_reset"] == {"pending": None, "timer": None, "cur": None}
    assert got["sent_after_closing"] == []              # 없어진 세션에 아무것도 보내지 않는다


def test_leaving_the_view_still_saves_a_start_time_in_hand(got):
    assert got["sent_when_leaving"] == [["PUT", "/api/capture/s2/state", {"start": "2026-11-11 08:00:00"}]]
    assert got["pending_after_leaving"] is None


@pytest.fixture(scope="module")
def results(tmp_path_factory) -> dict:
    """넣은 결과를 적는 글(capture.js `capShowResult`) — 서버가 준 결과마다 화면에 남는 줄·오류 표시·알림을 본다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "esc"),
        "let box, toasts;",
        "const $ = (q) => q === '#cap-result' ? box : { onclick: null };",
        "const toast = (text, bad) => toasts.push([text, !!bad]);",
        "const setView = () => {}, reloadList = () => {}, workOpen = () => {};",
        js_function(src, "capShowResult"),
        "const show = (r) => {",
        "  toasts = [];",
        "  box = { innerHTML: '', err: null, classList: { toggle(name, on) { if (name === 'err') box.err = !!on; }, remove() {} } };",
        "  capShowResult(r, 'clip.mp4');",
        "  return { html: box.innerHTML, err: box.err, toast: toasts[0] };",
        "};",
        "const work = { main: { id: 7, n: 4 }, other: null };",
        "console.log(JSON.stringify({",
        "  finished: show({ camera: 'cam-01', moved: 0, exists: 4, stranded: 4, registered: 4, other_new: 0, work }),",
        "  partly: show({ camera: 'cam-01', moved: 2, exists: 2, stranded: 2, registered: 4, other_new: 0, work }),",
        "  again: show({ camera: 'cam-01', moved: 0, exists: 3, stranded: 0 }),",
        "  stuck: show({ camera: 'cam-01', moved: 0, exists: 4, stranded: 4, scan_error: 'RuntimeError: x' }),",
        "  plain: show({ camera: 'cam-01', moved: 3, exists: 0, stranded: 0, registered: 3, other_new: 0,",
        "                work: { main: { id: 8, n: 3 }, other: null } }),",
        "}));",
        "process.exit(0);",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("capture_result"))


def test_frames_left_by_a_cut_short_commit_are_reported_as_registered(results):
    """넣는 도중 꺼진 넣기를 다시 했다(2026-11-25) — 옮길 것이 없어도 옮겨 둔 프레임을 등록했으면 '넣은 것이 없습니다' 가 아니다."""
    done = results["finished"]
    assert "같은 이름이 이미 있어 옮기지 않음 4장" in done["html"] and "4장은 앞선 넣기가 옮겨만 두고" in done["html"]
    assert "같은 구간을 전에 넣었습니다" not in done["html"] and "작업 7" in done["html"]
    assert done["err"] is False and done["toast"] == ["옮겨 둔 4장을 등록했습니다", False]
    part = results["partly"]
    assert "옮기지 않음 2장" in part["html"] and "2장은 앞선 넣기가" in part["html"]
    assert part["err"] is False and part["toast"] == ["2장을 넣었습니다", False]


def test_a_repeat_of_frames_already_in_the_data_still_reads_as_nothing_added(results):
    again = results["again"]
    assert "옮기지 않음 3장 — 같은 구간을 전에 넣었습니다" in again["html"]
    assert again["err"] is True and again["toast"] == ["넣은 것이 없습니다", True]
    assert results["plain"]["err"] is False and results["plain"]["toast"] == ["3장을 넣었습니다", False]


def test_a_stopped_scan_does_not_claim_the_left_frames_were_registered(results):
    stuck = results["stuck"]
    assert "함께 등록했습니다" not in stuck["html"] and "스캔이 멈췄습니다" in stuck["html"]
    assert stuck["err"] is True and stuck["toast"] == ["넣은 것이 없습니다", True]


# ----------------------------------------------------------------- 카메라 찾기 (2026-12-07 사용자 요청 — 카메라가 250개를 넘었다)

SEARCH_CAMS = """[
  { key: 'hw-01', kind: 'cctv', place: '가짜 나들목 북쪽' },
  { key: 'hw-02', kind: 'cctv', place: '가짜 터널 입구', split: 'test' },
  { key: 'abc-k-0', kind: 'cctv', place: '가짜 육교' },
  { key: 'x-2', kind: 'phone', place: '' },
  { key: 'x-3', kind: 'phone', place: null },
]"""


@pytest.fixture(scope="module")
def search(tmp_path_factory) -> dict:
    """`camMatches`(찾기 글 → 맞는 카메라)와 그 글로 다시 채운 고르기 칸(`capRenderCameras`)을 그대로 돌린다. 장소는 지어낸 것."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    script = "\n".join([
        js_const_lines(app, "esc"),
        "const els = {};",
        "const $ = (q) => els[q] || (els[q] = { innerHTML: '', value: '', title: '', disabled: false, dataset: {} });",
        f"const C = {{ cur: {{ camera: 'hw-02' }}, cameras: {SEARCH_CAMS}, camQuery: '' }};",
        js_const(app, "CAM_PLACE_MAX"),
        js_function(app, "camLabel"),
        js_function(src, "capCamFlags"),
        js_function(app, "camMatches"),
        js_function(src, "capRenderCameras"),
        "const keys = (q) => camMatches(C.cameras, q).map((c) => c.key);",
        "const render = (q, cur) => { C.camQuery = q; C.cur = { camera: cur }; capRenderCameras(); const s = $('#cap-camera');",
        "  return { values: [...s.innerHTML.matchAll(/<option value=\"([^\"]*)\"( disabled)?/g)].map((m) => m[1] + (m[2] ? '!' : '')),",
        "    html: s.innerHTML, value: s.value }; };",
        "console.log(JSON.stringify({",
        "  all: keys(''), blank: keys('   '), hw: keys('HW'), tunnel: keys('터널'), both: keys('가짜  북쪽'), none: keys('가짜 남쪽'),",
        "  wide: keys('ＨＷ－０１'), kind: keys('phone'), nullPlace: keys('null'),",
        "  kept: render('북쪽', 'hw-02'), plain: render('', 'hw-02'), empty: render('zzz', 'hw-02'), emptyAuto: render('<i>', ''),",
        "  inQuery: render('hw', 'hw-02'),",
        "}));",
    ])
    return run_node(node, script, tmp_path_factory.mktemp("capture_search"))


def test_camera_search_matches_every_word_in_key_place_or_kind(search):
    assert search["all"] == search["blank"] == ["hw-01", "hw-02", "abc-k-0", "x-2", "x-3"]     # 빈 글이면 전부, 순서 그대로
    assert search["hw"] == ["hw-01", "hw-02"]                       # 대소문자 무시
    assert search["tunnel"] == ["hw-02"]                            # 장소
    assert search["both"] == ["hw-01"] and search["none"] == []     # 띄어 쓴 낱말은 모두 들어야(사이 공백 여러 개도)
    assert search["wide"] == ["hw-01"]                              # 전각(NFKC)
    assert search["kind"] == ["x-2", "x-3"]                         # 종류
    assert search["nullPlace"] == []                                # 장소가 없으면 'null' 글자로 맞지 않는다


def test_the_picker_keeps_the_chosen_camera_while_filtering(search):
    # 고른 카메라는 찾는 글에 안 맞아도 맨 위(자동 다음)에 남는다 — 빼면 칸이 말없이 '자동' 으로 보였다
    assert search["kept"]["values"] == ["", "hw-02", "hw-01"] and search["kept"]["value"] == "hw-02"
    assert search["plain"]["values"] == ["", "hw-01", "hw-02", "abc-k-0", "x-2", "x-3"]
    assert search["inQuery"]["values"] == ["", "hw-01", "hw-02"]    # 맞으면 제자리(두 번 넣지 않는다)
    # 맞는 것이 없으면 그렇다고 적는 줄(고를 수 없음) — 찾는 글은 이스케이프
    assert search["empty"]["values"] == ["", "hw-02", "!"] and search["empty"]["value"] == "hw-02"
    assert search["emptyAuto"]["values"] == ["", "!"] and search["emptyAuto"]["value"] == ""
    assert "&lt;i&gt;" in search["emptyAuto"]["html"] and "<i>" not in search["emptyAuto"]["html"]


def test_camera_search_is_wired():
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    col = html[html.index('<span class="cap-cam-col">'):html.index('<span class="cap-cam-acts">')]
    assert col.index('id="cap-cam-search" type="search"') < col.index('<select id="cap-camera">')
    # 글자마다 다시 채우고, Enter 는 맨 위의 맞는 카메라를 고르기 칸과 같은 길(capCamChoose — 영상에 저장)로, Esc 는 지운다
    assert '$("#cap-cam-search").addEventListener("input", (e) => { C.camQuery = e.target.value; capRenderCameras(); });' in src
    keyed = src[src.index('$("#cap-cam-search").addEventListener("keydown"'):]
    keyed = keyed[:keyed.index("\n});") + 4]
    assert "camMatches(C.cameras, e.target.value)[0]" in keyed and "capCamChoose(hit.key)" in keyed
    assert "if (e.isComposing || e.keyCode === 229) return;" in keyed          # 한글 조합을 끝내는 Enter 는 고르기가 아니다
    assert 'e.key === "Escape" && e.target.value' in keyed and 'C.camQuery = "";' in keyed
    assert "capCamChoose(e.target.value);" in src                   # 고르기 칸도 같은 길
    choose = js_function(src, "capCamChoose")
    assert "if (!C.cur) return;" in choose and "body: { camera: key }" in choose
    assert '$("#cap-cam-search").disabled = !c;' in js_function(src, "capRenderCommit")    # 영상이 없으면 고르기 칸과 함께 꺼진다


def test_a_second_start_while_the_first_is_waiting_is_dropped(tmp_path):
    """'캡처 시작' 을 답이 오기 전에 또 누르면(단추 두 번·구간 칸 Enter) 둘째는 버린다 — 단추도 그동안 꺼진다(capture.js `capRun`·
    `capRenderExtract`, 2026-12-09 Gemini 리뷰 묶음 15). 전에는 둘째가 C.seq 를 올려 첫 요청의 성공한 답을 버리고, 둘째는 서버가 409('이미
    뽑는 중')로 막아 서버는 뽑는데 화면은 진행을 받지 않았다. 답이 오면(성공·실패) 다시 켜지고, 기다리는 사이 다른 영상을 열었으면 그
    영상의 시작은 막지 않는다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const sent = [], toasts = [], waiting = [];",
        # 서버 — 답은 테스트가 줄 때까지 기다린다
        "const api = (path, opts) => { sent.push(path); return new Promise((ok, no) => waiting.push({ ok, no })); };",
        "const mk = () => { const c = new Set(); return { textContent: '', disabled: false, style: {},",
        "  classList: { add: (n) => c.add(n), remove: (n) => c.delete(n), toggle: (n, on) => { if (on) c.add(n); else c.delete(n); } } }; };",
        "const els = {}; const $ = (q) => (els[q] = els[q] || mk());",
        "const toast = (m) => toasts.push(String(m)), confirm = () => true;",
        "const localStorage = { setItem() {} };",
        "const capEstimate = () => ({ ok: true, text: '', every: 1, from: 0, to: null });",
        "const capClosePreview = () => {}, capStartPoll = () => {}, capRenderAll = () => capRenderExtract(), capClock = String;",
        "const capRenderCommit = () => {};",
        js_const_lines(src, "CAP_RUNNING"),
        js_const_lines(src, "CAP_EVERY_KEY"),
        "const C = { cur: { sid: 'a', state: 'ready', start: '', camera: '' }, frames: [], seq: 0, committing: false, starting: 0,",
        "  keepTimer: null, keepDirty: false };",
        js_function(src, "capRunning"),
        js_function(src, "capRenderExtract"),
        js_function(src, "capRun"),
        "const tick = () => new Promise((done) => setImmediate(done));",
        "(async () => {",
        "  const out = {};",
        "  const first = capRun(); await tick();",
        "  out.off = $('#cap-run').disabled;",
        "  const second = capRun(); await tick();",
        "  out.sent = sent.length;",
        "  waiting[0].ok({ sid: 'a', state: 'extracting', frames: [] }); await first; await second;",
        "  out.after = { state: C.cur.state, starting: C.starting, toasts: [...toasts] };",
        # 실패해도 다시 켜진다
        "  C.cur = { sid: 'a', state: 'done', start: '', camera: '' };",
        "  const third = capRun(); await tick();",
        "  waiting[1].no(new Error('이미 넣었습니다')); await third;",
        "  out.failed = { off: $('#cap-run').disabled, starting: C.starting, toasts: [...toasts], sent: sent.length };",
        # 기다리는 사이 다른 영상을 열었다(capOpen 이 C.seq 를 올린다) — 그 영상은 바로 시작할 수 있다
        "  const fourth = capRun(); await tick();",
        "  C.seq++; C.cur = { sid: 'b', state: 'ready', start: '', camera: '' };",
        "  const fifth = capRun(); await tick();",
        "  out.other = { sent: sent.slice(-2) };",
        "  waiting[2].ok({ sid: 'a', state: 'extracting', frames: [] }); await fourth;",
        "  out.other.stillB = C.cur.sid; out.other.startingKept = C.starting === C.seq;",
        "  waiting[3].ok({ sid: 'b', state: 'extracting', frames: [] }); await fifth;",
        "  out.other.end = { sid: C.cur.sid, state: C.cur.state, starting: C.starting };",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    assert out["off"] is True and out["sent"] == 1
    assert out["after"] == {"state": "extracting", "starting": 0, "toasts": []}       # 첫 답을 받아 진행을 본다
    assert out["failed"] == {"off": False, "starting": 0, "toasts": ["이미 넣었습니다"], "sent": 2}
    other = out["other"]
    assert other["sent"] == ["/api/capture/a/extract", "/api/capture/b/extract"]
    assert other["stillB"] == "b" and other["startingKept"] is True      # 옛 영상의 답은 버리고, 새 영상의 기다림은 그대로
    assert other["end"] == {"sid": "b", "state": "extracting", "starting": 0}


def test_enter_in_a_field_cannot_send_what_its_disabled_button_would_not(tmp_path):
    """칸의 Enter 는 꺼진 단추를 거치지 않는다 (2026-12-18 Gemini 리뷰) — 그래서 세 곳이 단추가 꺼진 때에도 요청을 보냈다:
    넣는 중 구간 칸의 Enter 가 '다시 뽑으면 지워집니다' 를 묻고 뽑기를 보냈고(capRun), 시작의 답을 기다리는 동안 넣기 단추가 켜져
    지난 뽑기로 넣기를 보냈고(capCommit), 카메라 등록 요청이 도는 사이 칸의 Enter 가 같은 등록을 또 보냈다(capCamSave). 서버는 셋 다
    409 로 막지만 화면이 묻고 보내지 않아야 한다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const sent = [], asked = [], waiting = [];",
        "const api = (path, opts) => { sent.push(path); return new Promise((ok, no) => waiting.push({ ok, no })); };",
        "const mk = () => { const c = new Set(); return { textContent: '', value: '', disabled: false, style: {}, focus() {},",
        "  classList: { add: (n) => c.add(n), remove: (n) => c.delete(n), toggle: (n, on) => { if (on) c.add(n); else c.delete(n); } } }; };",
        "const els = {}; const $ = (q) => (els[q] = els[q] || mk());",
        "const toast = () => {}, confirm = (m) => { asked.push(String(m).slice(0, 12)); return true; };",
        "const localStorage = { setItem() {} };",
        "const capEstimate = () => ({ ok: true, text: '', every: 1, from: 0, to: null });",
        "const capClosePreview = () => {}, capStartPoll = () => {}, capRenderAll = () => {}, capClock = String;",
        "const capRenderExtract = () => {}, capRenderCommit = () => {}, capRenderCameras = () => {}, capCamFormClose = () => {};",
        "const capParseStart = () => true, capAutoCamera = () => ({ key: 'vid-01', reuse: false }), capShowResult = () => {};",
        "const capReset = () => {}, capLoadList = async () => {}, loadState = async () => {}, loadImageList = async () => {};",
        "const capGone = () => {}, camKeyProblem = () => null, camNewSeries = () => null, capCamEditSave = async () => {};",
        js_const_lines(src, "CAP_RUNNING"),
        js_const_lines(src, "CAP_EVERY_KEY"),
        "const C = { cur: null, frames: [{ i: 0, k: true }], seq: 0, committing: false, starting: 0, keepTimer: null, keepDirty: false,",
        "  unlabeled: 'unlabeled', cameras: [], camMode: 'add' };",
        js_function(src, "capRunning"),
        js_function(src, "capRun"),
        js_function(src, "capCommit"),
        js_function(src, "capCamSave"),
        "const tick = () => new Promise((done) => setImmediate(done));",
        "(async () => {",
        "  const out = {};",
        # 넣는 중 — 구간 칸의 Enter
        "  C.cur = { sid: 'a', state: 'done', name: 'v.mp4', start: '', camera: '' }; $('#cap-camera').value = 'cam-01';",
        "  const commit = capCommit(); await tick();",
        "  sent.length = 0; asked.length = 0;",
        "  await capRun();",
        "  out.runWhileCommitting = { sent: [...sent], asked: [...asked] };",
        "  waiting.shift().ok({}); await commit;",
        "  C.cur = { sid: 'a', state: 'committing', name: 'v.mp4', start: '', camera: '' };",
        "  await capRun(); out.runInCommittingState = sent.length;",
        # 시작의 답을 기다리는 동안 — 넣기
        "  C.cur = { sid: 'a', state: 'done', name: 'v.mp4', start: '', camera: '' };",
        "  const run = capRun(); await tick();",
        "  sent.length = 0; asked.length = 0;",
        "  await capCommit();",
        "  out.commitWhileStarting = { sent: [...sent], asked: [...asked] };",
        "  waiting.shift().ok({ sid: 'a', state: 'running', frames: [] }); await run;",
        # 카메라 등록 — 요청이 도는 사이 칸의 Enter
        "  sent.length = 0; $('#cc-key').value = 'zz-1'; $('#cc-place').value = '어딘가';",
        "  $('#cc-save').disabled = false;",
        "  const save = capCamSave(); await tick();",
        "  await capCamSave();",
        "  out.camSaves = [...sent];",
        "  waiting.shift().ok({ cameras: [{ key: 'zz-1' }], key: 'zz-1' }); await save;",
        "  out.camButtonBack = $('#cc-save').disabled;",
        "  console.log(JSON.stringify(out));",
        "})().catch((err) => { console.error((err && err.stack) || err); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    assert out["runWhileCommitting"] == {"sent": [], "asked": []}
    assert out["runInCommittingState"] == 0
    assert out["commitWhileStarting"] == {"sent": [], "asked": []}
    assert out["camSaves"] == ["/api/cameras"] and out["camButtonBack"] is False
    commit = js_function(src, "capRenderCommit")                     # 넣기 단추도 그동안 꺼진다
    assert '|| (!!C.starting && C.starting === C.seq);' in commit


def test_the_camera_form_shows_the_note_and_sends_it_only_when_it_was_changed(tmp_path):
    """2026-12-24 전체 리뷰 — README 와 `tools/auto_capture.py` 의 안내는 카메라 고치기의 '비고' 에 '학습에서 빼 둠' 을 적으라는데 화면에 그 칸이
    없었다(서버는 받는다). 이제 적혀 있던 글을 보여 주고(자동 카메라의 영상 지문을 모른 채 덮지 않게), 고쳤을 때만 보낸다 — 손으로 적은 긴
    글·여러 줄 글이 장소만 고칠 때 422 로 막히거나 한 줄로 바뀌지 않게."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const sent = [], toasts = [];",
        "const api = async (path, opts) => { sent.push([opts.method, path, opts.body]); return { key: 'cam-1', changed: ['note'] }; };",
        # 진짜 <input> 처럼 줄바꿈을 떼어 낸다
        "const mk = () => { let v = ''; return { get value() { return v; }, set value(x) { v = String(x).replace(/[\\r\\n]/g, ''); },",
        "  disabled: false, textContent: '', focus() {}, classList: { add() {}, remove() {}, toggle() {} } }; };",
        "const els = {}; const $ = (q) => (els[q] = els[q] || mk());",
        "const toast = (m) => toasts.push(String(m)), confirm = () => true, S = { cur: null, filterCamera: null };",
        "const camKeyProblem = () => null, camNewSeries = () => null, capCamHint = () => {}, capCamFormClose = () => {};",
        "const capRenderCameras = () => {}, capRenderCommit = () => {}, capLoadList = async () => {}, loadState = async () => {};",
        "const LONG = '첫 줄\\n' + '가'.repeat(400);",
        "const C = { cur: null, camMode: 'edit', camEditDirty: false, camNote: '', cameras: [",
        "  { key: 'cam-1', kind: 'cctv', place: '가', fields: { kind: 'cctv', place: '가', note: '받은 날 11-24' } },",
        "  { key: 'cam-2', kind: 'cctv', place: '나', fields: { kind: 'cctv', place: '나', note: LONG } },",
        "  { key: 'cam-3', kind: 'cctv', place: '다', fields: { kind: 'cctv', place: '다' } } ] };",
        *(js_function(src, name) for name in ("capCamFormReset", "capCamEditFill", "capCamEditSave", "capCamSave")),
        "const save = async (key, change) => { $('#cc-target').value = key; capCamEditFill(key); const shown = $('#cc-note').value;",
        "  change(); sent.length = 0; await capCamSave(); return { shown, body: sent[0][2], has: 'note' in sent[0][2] }; };",
        "(async () => {",
        "  const out = {};",
        "  out.untouched = await save('cam-1', () => {});",
        "  out.changed = await save('cam-1', () => { $('#cc-note').value += ' · 학습에서 빼 둠'; });",
        "  out.said = toasts.pop();",
        "  out.cleared = await save('cam-1', () => { $('#cc-note').value = ''; });",
        "  out.long = await save('cam-2', () => { $('#cc-place').value = '나 새 이름'; });",
        "  out.blank = await save('cam-3', () => { $('#cc-note').value = '   '; });",
        # 고치던 글이 새 카메라에 남지 않는다(capCamFormOpen 이 부른다)
        "  capCamEditFill('cam-1'); capCamFormReset(); out.reset = $('#cc-note').value; C.camMode = 'add';",
        "  const add = async (note) => { $('#cc-key').value = 'cam-9'; $('#cc-place').value = '라'; $('#cc-note').value = note;",
        "    sent.length = 0; await capCamSave(); return { sent: sent[0], left: $('#cc-note').value }; };",
        "  out.added = await add('학습에서 빼 둠'); out.addedBlank = await add('');",
        "  process.stdout.write(JSON.stringify(out));",
        "})().catch((err) => { process.stderr.write(String((err && err.stack) || err)); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    assert out["untouched"]["shown"] == "받은 날 11-24" and not out["untouched"]["has"]
    assert out["changed"]["body"]["note"] == "받은 날 11-24 · 학습에서 빼 둠" and "비고" in out["said"]
    assert out["cleared"]["body"]["note"] == ""
    assert out["long"]["shown"].startswith("첫 줄가") and not out["long"]["has"]
    assert out["long"]["body"]["place"] == "나 새 이름"
    assert out["blank"]["shown"] == "" and not out["blank"]["has"]
    assert out["reset"] == ""
    method, path, body = out["added"]["sent"]
    assert (method, path, body["note"], out["added"]["left"]) == ("POST", "/api/cameras", "학습에서 빼 둠", "")
    assert out["addedBlank"]["sent"][2]["note"] is None

    # 칸은 카메라 창 안에 있고, 길이 한도는 서버의 것과 같다. 다른 칸처럼 Enter 로 저장한다
    from autolabel.server import CameraEditIn, CameraIn

    html = (WEB / "index.html").read_text(encoding="utf-8")
    form = html[html.index('<div id="cap-cam-form"'):html.index('<div id="cap-cam-del-form"')]
    limit = int(re.search(r'<span>비고</span><input id="cc-note"[^>]* maxlength="(\d+)"', form).group(1))
    for model in (CameraIn, CameraEditIn):
        assert [m.max_length for m in model.model_fields["note"].metadata if hasattr(m, "max_length")] == [limit]
    keys = src[:src.index('if (e.key === "Enter") { e.preventDefault(); capCamSave(); }')].rsplit("for (const id of [", 1)[1]
    assert '"#cc-note"' in keys.split("]", 1)[0]


def test_picks_made_just_before_a_start_do_not_chase_the_new_extraction(tmp_path):
    """2026-12-24 전체 리뷰 — 넣기·빼기는 0.6초 뒤에 저장한다. 그 안에 '캡처 시작' 을 누르면 저장 요청이 옛 run 으로 뒤따라가, 탭 하나만 쓰는데도
    '그사이 다른 화면에서 다시 뽑아…'(409)가 뜨고 영상이 다시 열리며 방금 쓴 간격도 기억되지 않았다. 이제 그 영상의 시작이 답을 기다리는
    동안은 보내지 않고, 시작하지 못했을 때만 보낸다(지난 뽑기가 그대로다) — 기다리는 사이 다른 영상을 열어도 같다."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "let sent = [], toasts = [], waiting = [], stored = {}, timers = [];",
        "const api = (path, opts = {}) => { const s = { what: `${opts.method || 'GET'} ${path}`, body: opts.body };",
        "  sent.push(s); return new Promise((ok, no) => waiting.push({ what: s.what, ok, no })); };",
        "const answer = (what, how, value) => { const i = waiting.findIndex((w) => w.what === what); waiting.splice(i, 1)[0][how](value); };",
        "const setTimeout = (fn) => timers.push(fn), clearTimeout = (id) => { if (id) timers[id - 1] = null; };",
        "const fire = () => { const now = timers; timers = []; for (const fn of now) if (fn) fn(); };",
        "const els = {}; const $ = (q) => (els[q] = els[q] || { value: '', classList: { add() {}, remove() {}, toggle() {} } });",
        "const toast = (m) => toasts.push(String(m)), confirm = () => true;",
        "const localStorage = { setItem(k, v) { stored[k] = v; }, getItem() { return null; } };",
        "const BASE = '';",
        "const capEstimate = () => ({ ok: true, text: '', every: 2, from: 0, to: null });",
        "const capRenderExtract = () => {}, capRenderCommit = () => {}, capRenderAll = () => {}, capRenderCount = () => {}, capSyncCell = () => {};",
        "const capClosePreview = () => {}, capStartPoll = () => {}, capStopPoll = () => {}, capFlushStart = () => {}, capClock = String, capGone = () => {};",
        js_const_lines(src, "CAP_RUNNING"),
        js_const_lines(src, "CAP_EVERY_KEY"),
        js_const_lines(src, "CAP_CUR_KEY"),
        "let C;",
        "const fresh = () => { sent = []; toasts = []; waiting = []; stored = {}; timers = [];",
        "  C = { cur: { sid: 'a', state: 'done', run: 3, start: '', camera: '' }, seq: 0, committing: false, starting: 0, startReq: null,",
        "        frames: [{ i: 0, k: true }, { i: 1, k: true }], cells: [], keepTimer: null, keepDirty: false }; };",
        *(js_function(src, name) for name in ("capRunning", "capRun", "capSetKeep", "capFlushKeep", "capRunChanged", "capOpen")),
        "const tick = async () => { for (let i = 0; i < 4; i++) await new Promise((done) => setImmediate(done)); };",
        "const START = 'POST /api/capture/a/extract', KEEP = 'PUT /api/capture/a/state';",
        "const started = { sid: 'a', state: 'extracting', run: 4, frames: [] };",
        "(async () => {",
        "  const out = {}, names = () => sent.map((s) => s.what);",
        "  // 늘 하던 대로 — 시작하지 않으면 0.6초 뒤 바로 보낸다",
        "  fresh(); capSetKeep([1], false); fire(); await tick();",
        "  out.plain = { sent: names(), body: sent[0].body };",
        "  // 빼고 바로 시작 — 기다리는 사이 저장할 때가 됐다",
        "  fresh(); capSetKeep([1], false); capRun(); await tick(); fire(); await tick();",
        "  out.while_waiting = names();",
        "  answer(START, 'ok', { ...started }); await tick();",
        "  out.started = { sent: names(), toasts: [...toasts], run: C.cur.run, every: stored.captureEvery, dirty: C.keepDirty, req: C.startReq };",
        "  // 시작하지 못했다 — 지난 뽑기가 그대로니 고른 것을 남긴다",
        "  fresh(); capSetKeep([1], false); capRun(); await tick(); fire(); await tick();",
        "  answer(START, 'no', new Error('디스크가 찼습니다')); await tick();",
        "  out.failed = { sent: names(), body: (sent[1] || {}).body, toasts: [...toasts] };",
        "  // 시작에 실패한 뒤 저장할 때가 됐다 — 한 번만 보낸다",
        "  fresh(); capSetKeep([1], false); capRun(); await tick(); answer(START, 'no', new Error('x')); await tick(); fire(); await tick();",
        "  out.failed_before_the_timer = names();",
        "  // 기다리는 사이 다른 영상을 열었다",
        "  for (const how of ['ok', 'no']) {",
        "    fresh(); capSetKeep([1], false); capRun(); await tick(); capOpen('b'); await tick();",
        "    answer('GET /api/capture/b?since=0', 'ok', { sid: 'b', state: 'done', run: 1, frames: [{ i: 0, k: true }] }); await tick(); fire(); await tick();",
        "    const before = names();",
        "    answer(START, how, how === 'ok' ? { ...started } : new Error('x')); await tick();",
        "    out['moved_' + how] = { before, after: names().slice(before.length), body: (sent[2] || {}).body, cur: C.cur.sid, dirty: C.keepDirty };",
        "  }",
        "  process.stdout.write(JSON.stringify(out));",
        "})().catch((err) => { process.stderr.write(String((err && err.stack) || err)); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    start, keep = "POST /api/capture/a/extract", "PUT /api/capture/a/state"
    picks = {"drop": [1], "upto": 2, "run": 3}
    assert out["plain"] == {"sent": [keep], "body": picks}
    assert out["while_waiting"] == [start]
    assert out["started"] == {"sent": [start], "toasts": [], "run": 4, "every": "2", "dirty": False, "req": None}
    assert out["failed"] == {"sent": [start, keep], "body": picks, "toasts": ["디스크가 찼습니다"]}
    assert out["failed_before_the_timer"] == [start, keep]
    opened = [start, "GET /api/capture/b?since=0"]
    assert out["moved_ok"] == {"before": opened, "after": [], "cur": "b", "dirty": False}
    assert out["moved_no"] == {"before": opened, "after": [keep], "body": picks, "cur": "b", "dirty": False}


def test_the_screen_sends_its_run_and_reopens_when_another_tab_re_extracted(tmp_path):
    """2026-12-21 5차 전체 리뷰 P1-04 — 넣기·빼기 남기기는 화면이 고른 뽑기(`C.cur.run`)를 싣는다. 서버가 '그사이 다시 뽑았다'(409 +
    `run`)로 막으면 그 영상을 다시 열어 새 프레임을 받는다(옛 번호로 고른 것은 버린다). 다른 오류는 전처럼."""
    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    src = (WEB / "capture.js").read_text(encoding="utf-8")
    script = "\n".join([
        "const sent = [], opened = [], toasts = [];",
        "let reply = null;",
        "const api = (path, opts) => { sent.push([path, opts.body]); return reply(); };",
        "const capOpen = async (sid) => { opened.push(sid); };",
        "const toast = (m, bad) => toasts.push([m, !!bad]);",
        "const console = { warn() {} };",
        "const C = { cur: { sid: 'a', run: 3 }, frames: [{ i: 0, k: true }, { i: 1, k: false }], keepDirty: true, keepTimer: null };",
        js_function(src, "capFlushKeep"),
        js_function(src, "capRunChanged"),
        "const tick = () => new Promise((done) => setImmediate(done));",
        "const refused = (status, data) => () => Promise.reject(Object.assign(new Error('다시 뽑았습니다'), { status, data }));",
        "(async () => {",
        "  const out = {};",
        "  reply = refused(409, { detail: '다시 뽑았습니다', run: 4 });",
        "  capFlushKeep(); await tick(); await tick();",
        "  out.body = sent[0][1]; out.opened = [...opened]; out.toasts = toasts.length;",
        "  opened.length = 0; C.keepDirty = true; reply = refused(404, {});",
        "  capFlushKeep(); await tick(); await tick();",
        "  out.openedOn404 = opened.length;",
        "  C.keepDirty = true; reply = refused(409, { detail: '정리 중입니다' });",          # run 이 없는 409 — 다시 열지 않는다
        "  capFlushKeep(); await tick(); await tick();",
        "  out.openedOnOther409 = opened.length;",
        "  out.sameRun = capRunChanged(Object.assign(new Error('x'), { status: 409, data: { run: 3 } }), 'a');",
        "  out.openedSameRun = opened.length;",
        "  process.stdout.write(JSON.stringify(out));",
        "})().catch((err) => { process.stderr.write(String((err && err.stack) || err)); process.exit(1); });",
    ])
    out = run_node(node, script, tmp_path)
    assert out["body"] == {"drop": [1], "upto": 2, "run": 3}
    assert out["opened"] == ["a"] and out["toasts"] == 1
    assert out["openedOn404"] == 0 and out["openedOnOther409"] == 0
    assert out["sameRun"] is True and out["openedSameRun"] == 0          # 이미 새 run 이면 또 열지 않는다
    commit = js_function(src, "capCommit")
    assert "run: C.cur.run" in commit and "capRunChanged(err, sid)" in commit
