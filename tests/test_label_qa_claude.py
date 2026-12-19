"""tools/label_qa_claude.py — 후보 크롭을 Claude API 로 보내는 도구. 여기서는 **밖으로 보내면 안 되는 그림이 나가지 않는가** 만 본다 (2026-11-23).

AI Hub 에서 받은 그림(source `aihub_pm`, 카메라 `ah-NNNN`)은 약관이 승인 없는 제3자 제공을 막아서, 사용자가 'Claude 는 AI Hub
그림을 열지 않는다' 고 정했다(docs/provenance.md '공개 데이터셋'). 이 도구는 그림을 PC 밖으로 보내는 유일한 코드라, 그 그림의
후보·대조군이 요청에 실리지 않는지를 끝까지 돌려 본다.

API 는 부르지 않는다 — `anthropic` 모듈을 가짜로 갈아 끼워 요청에 실린 그림을 받아 적고, 키도 읽지 않는다(`load_api_key` 를
간다). 그림은 한 가지 색으로 칠한 작은 JPEG 이다: 보내도 되는 그림은 회색, 보내면 안 되는 그림은 자홍색 — 요청에 실린 그림의
색으로 어느 쪽에서 왔는지 안다.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import sqlite3
import sys
from collections import Counter
from types import SimpleNamespace

import pytest
import yaml
from PIL import Image

from helpers import CLASSES, ROOT, box

sys.path.insert(0, str(ROOT / "tools"))

import label_qa_claude as lqc  # noqa: E402

CAR = CLASSES.index("car")
SIZE = (640, 360)
GRAY, MAGENTA = (128, 128, 128), (255, 0, 255)
PRED = "400.0 20.0 480.0 90.0"          # 후보 박스(픽셀) — 80×70, 라벨(80×72)과 짧은 변이 비슷해 양성 대조가 만들어진다
FIELDS = ["kind", "image_id", "split", "pred_cls", "conf", "side_px", "pred_box"]


def labels():
    return [box(CAR, 0.3, 0.5, 0.125, 0.2), box(CAR, 0.7, 0.5, 0.125, 0.2)]


def is_magenta(c) -> bool:
    return c[0] > 180 and c[1] < 80 and c[2] > 180


def is_gray(c) -> bool:
    return all(90 < v < 170 for v in c)


@pytest.fixture
def data(cfg, store, tmp_path):
    """승인 이미지 16장. 보내도 되는 7장(후보 2 + 대조군 감 5), 보내면 안 되는 9장(후보 3 + 대조군으로 뽑힐 수 있는 6)."""

    def put(name, source, camera, color) -> int:
        path = tmp_path / "img" / camera / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", SIZE, color).save(path, "JPEG", quality=95)
        store.ingest_batch([{"path": str(path), "source": source, "width": SIZE[0], "height": SIZE[1],
                             "status": "approved", "boxes": labels(), "camera": camera}])
        with store.connect() as con:
            return int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])

    # 등록 파일에 있는 카메라만 보낼 수 있다(2026-12-12 리뷰 02 — 없는 카메라의 그림은 출처를 가를 수 없어 보내지 않는다)
    cfg.cameras.write_text("cameras:\n" + "".join(f"  {k}:\n    kind: cctv\n    place: 시험 장소 {k}\n"
                                                   for k in ("cam-01", "cam-02", "cam-09")), encoding="utf-8")
    d = SimpleNamespace()
    d.n1 = put("n1.jpg", "collected", "cam-01", GRAY)
    d.n2 = put("n2.jpg", "collected", "cam-01", GRAY)
    d.pool = [put(f"p{i}.jpg", "collected", "cam-02", GRAY) for i in range(5)]
    d.h_both = put("h1.jpg", "aihub_pm", "ah-0001", MAGENTA)        # 넣은 그대로
    d.h_moved = put("h2.jpg", "aihub_pm", "cam-09", MAGENTA)        # 몇 장만 다른 카메라로 옮긴 꼴 — 출처만 남는다
    d.h_key = put("h3.jpg", "collected", "ah-0042", MAGENTA)        # 출처가 달라도 키가 그 카메라다
    d.h_pool = [put(f"hp{i}.jpg", "aihub_pm", f"ah-01{i:02d}", MAGENTA) for i in range(6)]
    d.held = {d.h_both, d.h_moved, d.h_key, *d.h_pool}
    d.open = {d.n1, d.n2, *d.pool}
    return d


def write_candidates(folder, rows) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "candidates.csv", "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=FIELDS)
        wr.writeheader()
        for kind, image_id in rows:
            wr.writerow({"kind": kind, "image_id": image_id, "split": "미배정", "pred_cls": "car", "conf": 0.9,
                         "side_px": 70.0, "pred_box": PRED})


@pytest.fixture
def qa(data, tmp_path):
    """label_qa 결과 폴더. missing 줄은 차례로 n1 · h_both · h_moved · n2 · h_key (사이의 unseen 줄은 이 도구가 읽지 않는다)."""
    folder = tmp_path / "qa"
    write_candidates(folder, [("missing", data.n1), ("unseen", data.n1), ("missing", data.h_both),
                              ("missing", data.h_moved), ("missing", data.n2), ("missing", data.h_key)])
    return folder


@pytest.fixture
def api(monkeypatch):
    """가짜 `anthropic`. sent 는 요청마다 실린 그림들의 평균 색, made 는 만든 클라이언트의 인자."""
    sent, made = [], []

    class Messages:
        def create(self, **kw):
            colors = []
            for part in kw["messages"][0]["content"]:
                if part["type"] == "image":
                    img = Image.open(io.BytesIO(base64.standard_b64decode(part["source"]["data"]))).convert("RGB")
                    colors.append(img.resize((1, 1), Image.BOX).getpixel((0, 0)))
            sent.append(colors)
            answer = {"verdict": "not_object", "object_class": None, "note": "test"}
            return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(answer))],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=5))

    class Client:
        def __init__(self, **kw):
            made.append(kw)
            self.messages = Messages()

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=Client))
    monkeypatch.setattr(lqc, "load_api_key", lambda: "test-key")
    return SimpleNamespace(sent=sent, made=made)


def run(cfg, monkeypatch, qa, *extra):
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["label_qa_claude.py", "--config", str(cfg.path), "--qa-dir", str(qa),
                                      "--controls", "2", "--workers", "1", *extra])
    lqc.main()
    return qa / "claude_claude-sonnet-5"


def read_items(out) -> list[dict]:
    return json.loads((out / "items.json").read_text(encoding="utf-8"))


def test_the_rule_is_source_or_camera_key():
    assert lqc.local_only("aihub_pm", "ah-0001")
    assert lqc.local_only("aihub_pm", "cam-09")             # 다른 카메라로 옮긴 장
    assert lqc.local_only("aihub_pm", None)
    assert lqc.local_only("collected", "ah-0042")
    # 손으로 등록하다 틀린 키도 막는다(2026-11-23 Gemini 리뷰 — 전에는 그 도구의 꼴 `ah-NNNN` 만 막아 이런 그림이 나갈 수 있었다)
    assert lqc.local_only("collected", "ah-12")
    assert lqc.local_only("collected", "ah-0101a")
    assert not lqc.local_only("collected", "hw-04")
    assert not lqc.local_only("collected", "xah-0001")
    assert not lqc.local_only("legacy", None)
    assert not lqc.local_only(None, None)
    # 대소문자를 가리지 않는다(4차 리뷰 — 더 막는 쪽으로 틀리는 것은 괜찮다). 999… 는 지어낸 번호
    assert lqc.local_only("collected", "AH-0001") and lqc.local_only("collected", "Its-999006")
    assert lqc.ITS_VIDEO.search("모름 — 영상 ITS-999007_20261219_101500.mp4")
    assert not lqc.local_only("collected", "XAH-0001")


def test_its_frames_are_held_too(cfg, store, tmp_path):
    """국가교통정보센터(ITS) 영상의 프레임도 밖으로 보내지 않는다 (2026-12-09, Gemini 리뷰 묶음 15) — 키를 `its-` 로 등록한 카메라,
    그리고 영상 캡처가 카메라를 고르지 않고 넣어 자동 등록한 카메라 가운데 장소에 ITS 받기 도구의 파일 이름이 적힌 것. 전에는
    AI Hub 만 막아 그 크롭이 Claude API 로 나갈 수 있었다. 등록 파일을 못 읽으면 가를 수 없으니 멈춘다."""
    assert lqc.local_only("collected", "its-999001") and not lqc.local_only("collected", "xits-1")
    cfg.cameras.write_text(
        "cameras:\n"
        "  cam-01:\n    kind: cctv\n    place: 시험 장소 A\n"
        "  vid-05:\n    kind: cctv\n    place: 모름 — 영상 its-999001_20261124_101500.mp4\n"
        "  vid-06:\n    kind: cctv\n    place: 모름 — 영상 clip-its.mp4\n", encoding="utf-8")
    ids = {}
    for name, camera in (("a", "cam-01"), ("b", "its-999001"), ("c", "vid-05"), ("d", "vid-06")):
        path = tmp_path / "img" / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", SIZE, GRAY).save(path, "JPEG", quality=95)
        store.ingest_batch([{"path": str(path), "source": "collected", "width": SIZE[0], "height": SIZE[1],
                             "status": "approved", "boxes": labels(), "camera": camera}])
        with store.connect() as con:
            ids[name] = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
    qa = tmp_path / "qa"
    write_candidates(qa, [("missing", i) for i in ids.values()])
    items, images, _gt, held = lqc.build_items(cfg, qa, 0, 0)
    assert held == {ids["b"], ids["c"]} and set(images) == {ids["a"], ids["d"]}
    assert {it["image_id"] for it in items} == {ids["a"], ids["d"]}
    cfg.cameras.write_text("cameras: [\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="카메라 등록 파일을 읽지 못해"):
        lqc.build_items(cfg, qa, 0, 0)


def test_the_rule_names_what_the_import_tool_writes():
    """넣는 도구가 출처 이름이나 키 꼴을 바꾸면 여기서 어긋난다 — 출처는 같은 값, 키는 그 도구가 쓰는 꼴을 전부 막고 더 넓다."""
    import import_aihub_pm as ah

    assert ah.SOURCE in lqc.LOCAL_ONLY_SOURCES
    for key in ah.next_keys(set(), 3) + ah.next_keys({"ah-9999"}, 2):       # ah-0001 … 과 다섯 자리로 넘어간 뒤
        assert ah.KEY_RE.match(key) and lqc.LOCAL_ONLY_CAMERA.match(key), key
    for key in ("ah-001", "ah-0001x", "ah-x"):                               # 그 도구의 꼴은 아니지만 막는다
        assert not ah.KEY_RE.match(key) and lqc.LOCAL_ONLY_CAMERA.match(key), key
    for key in ("xah-0001", "hw-01", "vid-07", ""):
        assert not ah.KEY_RE.match(key) and not lqc.LOCAL_ONLY_CAMERA.match(key), key


def test_controls_stay_off_masked_places(cfg, store, data, qa):
    """2026-11-23 Gemini 리뷰 — 대조군이 가릴 영역(사람이 '애매해서 라벨하지 않는다' 고 덮은 자리)을 몰랐다: 음성 대조가 그 위에,
    양성 대조가 반 이상 덮인 라벨로 뽑힐 수 있었다(그 자리의 물체를 'missing' 이라고 해도 틀린 답이 아니라 대조군 성적을 흐린다).
    보내도 되는 그림마다 오른쪽 라벨(가운데 x 0.7)을 통째로 덮는 영역을 두고, 씨앗 여덟 개로 뽑아 본다."""
    W, H = SIZE
    for iid in data.open:
        store.set_masks(iid, [(0.45, 0.0, 1.0, 1.0)])

    def cover(b):                                           # 박스 넓이 가운데 영역(x ≥ 0.45W)이 덮는 몫
        ov = max(0.0, min(b[2], W) - max(b[0], 0.45 * W)) * max(0.0, min(b[3], H) - max(b[1], 0.0))
        return ov / ((b[2] - b[0]) * (b[3] - b[1]))

    for seed in range(8):
        items, _, _, _ = lqc.build_items(cfg, qa, 2, seed)
        groups = Counter(it["group"] for it in items)
        assert groups == {"candidate": 2, "control_pos": 2, "control_neg": 2}, seed
        for it in items:
            if it["group"] == "control_pos":
                assert cover(it["box"]) < 0.5, (seed, it)
            elif it["group"] == "control_neg":
                assert cover(it["box"]) < lqc.NEG_MASK, (seed, it)


def test_every_class_whose_name_is_not_enough_has_a_note():
    """2026-11-23 Gemini 리뷰 — responder·cone(11-09)을 붙인 뒤로 설명이 없었고, 판정 문구가 '사람이나 차량' 만 말해 라바콘을
    'missing' 으로 부를 길이 없었다."""
    lqc.set_classes(CLASSES)
    for name in ("responder", "cone", "scooter", "pickup", "truck", "car"):
        assert f"{name} (" in lqc.SYSTEM, name
    assert "a person, a vehicle or a traffic cone" in lqc.INSTRUCTION


def test_build_items_leaves_local_only_images_out(cfg, data, qa, capsys):
    items, images, gt, held = lqc.build_items(cfg, qa, 2, 0)
    assert held == data.held
    assert set(images) == data.open                         # 그릴 수 있는 그림에 아예 없다
    assert set(gt) <= data.open
    assert {it["image_id"] for it in items} <= data.open    # 후보도 대조군도
    assert Counter(it["group"] for it in items) == {"candidate": 2, "control_pos": 2, "control_neg": 2}
    # 번호는 candidates.csv 의 missing 줄 순서 그대로다 — 빼는 그림 때문에 다른 후보의 키가 밀리지 않는다
    assert sorted(it["key"] for it in items if it["group"] == "candidate") == ["cand0000", "cand0003"]
    said = capsys.readouterr().out
    assert "3장의 후보 3건" in said
    assert "AI Hub" in said and "ITS" in said           # 빼는 그림 전부를 말한다(ITS 를 빼게 된 뒤에도 AI Hub 만 적었다, 12-10)


def test_nothing_from_a_local_only_image_is_sent(cfg, monkeypatch, data, qa, api, capsys):
    out = run(cfg, monkeypatch, qa)
    # 요청에 실린 그림부터 본다 — 이 도구가 지켜야 하는 것 그 자체다
    assert not any(is_magenta(c) for colors in api.sent for c in colors), api.sent
    assert all(is_gray(c) for colors in api.sent for c in colors), api.sent
    assert all(len(colors) == 3 for colors in api.sent)                     # 요청마다 그림 세 장
    items = read_items(out)
    assert {it["image_id"] for it in items} <= data.open
    assert len(api.made) == 1 and len(api.sent) == len(items) == 6
    results = [json.loads(line) for line in open(out / "results.jsonl", encoding="utf-8")]
    assert {r["key"] for r in results} == {it["key"] for it in items}
    assert {p.name for p in (out / "crops").iterdir()} == {f"{it['key']}.jpg" for it in items}
    assert "밖으로 보내지 않는 그림" in capsys.readouterr().out


def test_dry_run_draws_no_crop_of_a_local_only_image(cfg, monkeypatch, data, qa, api, capsys):
    out = run(cfg, monkeypatch, qa, "--dry-run")
    items = read_items(out)
    assert {it["image_id"] for it in items} <= data.open
    assert {p.name for p in (out / "crops").iterdir()} == {f"{it['key']}.jpg" for it in items}
    for p in (out / "crops").iterdir():                                     # 그려 둔 크롭도 전부 회색 그림에서 왔다
        assert is_gray(Image.open(p).convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))), p.name
    assert api.made == [] and api.sent == []
    assert "드라이런" in capsys.readouterr().out


def test_items_saved_before_the_rule_are_dropped_too(cfg, monkeypatch, data, qa, api, capsys):
    """이 규칙 전에 만든 `items.json` 에는 보내면 안 되는 그림의 후보·대조군이 들어 있을 수 있다 — 다시 돌려도 보내지 않는다."""
    out = qa / "claude_claude-sonnet-5"
    out.mkdir()
    item = {"box": [400.0, 20.0, 480.0, 90.0], "cls": "car", "conf": 0.9, "hide_gt": None, "split": "미배정", "side_px": 70.0}
    old = [{"key": "cand0000", "group": "candidate", "image_id": data.n1, **item},
           {"key": "cand0001", "group": "candidate", "image_id": data.h_both, **item},
           {"key": "neg000", "group": "control_neg", "image_id": data.h_pool[0], **item}]
    (out / "items.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")

    run(cfg, monkeypatch, qa)
    assert len(api.sent) == 1 and all(is_gray(c) for c in api.sent[0])
    assert [p.name for p in (out / "crops").iterdir()] == ["cand0000.jpg"]
    said = capsys.readouterr().out
    assert "항목 2건을 뺍니다: {'candidate': 1, 'control_neg': 1}" in said
    assert "AI Hub `ah-*`·ITS 영상·등록 파일에 없는 카메라)의 항목" in said
    assert "승인 이미지(또는 그 파일)가 없는" not in said                      # '지운 이미지' 로 잘못 알리지 않는다


@pytest.mark.parametrize("dry", [True, False])
def test_an_unreadable_picture_is_left_out_instead_of_stopping(cfg, monkeypatch, data, qa, api, capsys, dry):
    """승인 이미지의 파일이 깨졌으면(이름만 .jpg) 그 항목을 이번 실행에서 빼고 나머지를 돈다 (2026-12-09 Gemini 묶음 15 P3) — 전에는 시트용
    크롭을 그리다 첫 장에서 traceback 으로 멈췄다(드라이런도). items.json 에는 남아 그림을 고치면 다음에 다시 든다."""
    with sqlite3.connect(cfg.db) as con:
        path = con.execute("SELECT path FROM images WHERE id=?", (data.n2,)).fetchone()[0]
    with open(path, "wb") as f:
        f.write(b"not a picture")
    out = run(cfg, monkeypatch, qa, *(["--dry-run"] if dry else []))
    items = read_items(out)
    n2_keys = {it["key"] for it in items if it["image_id"] == data.n2}
    assert n2_keys                                                          # 목록에는 남는다
    crops = {p.name for p in (out / "crops").iterdir()}
    assert crops == {f"{it['key']}.jpg" for it in items if it["image_id"] != data.n2}
    said = capsys.readouterr().out
    assert "그림을 열 수 없어 뺍니다" in said and "그림을 열 수 없는 항목" in said
    if dry:
        assert "드라이런" in said and api.sent == []
    else:
        assert len(api.sent) == len(crops) and all(is_gray(c) for colors in api.sent for c in colors)
        sent = {json.loads(line)["key"] for line in open(out / "results.jsonl", encoding="utf-8")}
        assert sent and not sent & n2_keys


def test_only_local_only_candidates_means_nothing_to_send(cfg, monkeypatch, data, tmp_path, api, capsys):
    folder = tmp_path / "qa-held"
    write_candidates(folder, [("missing", data.h_both), ("missing", data.h_pool[1])])
    with pytest.raises(SystemExit) as stop:
        run(cfg, monkeypatch, folder)
    assert "밖으로 보내지 않는 그림의 후보뿐" in str(stop.value)
    assert api.made == [] and api.sent == []
    assert not (folder / "claude_claude-sonnet-5" / "items.json").exists()
    assert list((folder / "claude_claude-sonnet-5" / "crops").iterdir()) == []
    assert "2장의 후보 2건" in capsys.readouterr().out


def test_a_database_from_before_the_camera_column_still_loads(cfg, tmp_path):
    """카메라 열이 생기기(2026-11-03) 전의 DB — 읽기 전용이라 열을 더하지 못한다. 출처로만 가른다."""
    con = sqlite3.connect(cfg.db)
    con.executescript(
        "CREATE TABLE classes(idx INTEGER, name TEXT);"
        "CREATE TABLE images(id INTEGER PRIMARY KEY, path TEXT, width INT, height INT, split TEXT, status TEXT, source TEXT);"
        "CREATE TABLE boxes(id INTEGER PRIMARY KEY, image_id INT, cls INT, cx REAL, cy REAL, w REAL, h REAL);"
        "INSERT INTO classes VALUES (0, 'car');"
        "INSERT INTO images VALUES (1, 'a.jpg', 640, 360, NULL, 'approved', 'legacy');"
        "INSERT INTO images VALUES (2, 'b.jpg', 640, 360, NULL, 'approved', 'aihub_pm');"
        "INSERT INTO boxes VALUES (1, 1, 0, 0.5, 0.5, 0.2, 0.2);"
        "INSERT INTO boxes VALUES (2, 2, 0, 0.5, 0.5, 0.2, 0.2);")
    con.commit()
    con.close()
    folder = tmp_path / "qa-old"
    write_candidates(folder, [("missing", 1), ("missing", 2)])
    items, images, gt, held = lqc.build_items(cfg, folder, 0, 0)
    assert (held, set(images), set(gt)) == ({2}, {1}, {1})
    assert [(it["key"], it["image_id"]) for it in items] == [("cand0000", 1)]


def test_the_its_rule_catches_every_name_the_download_tool_writes():
    """ITS 받기 도구가 받는 카메라 번호(`_CAM_ID` — 영문·숫자·`_`·`-`, 40자까지)로 지은 영상 이름은 전부 잡는다 (2026-12-12 리뷰).
    전에는 `its-<숫자>_…` 만 잡아, 영문이 든 번호의 영상을 영상 캡처가 자동 등록한 카메라(장소 '모름 — 영상 <이름>')의 크롭이
    Claude API 로 나갈 수 있었다."""
    from datetime import datetime

    import its_incident_clips as its

    when = datetime(2026, 12, 12, 9, 30, 5)
    for cam in ("1234", "L933", "E-12_a", "cctv_0412", "x" * 40):
        assert its._CAM_ID.fullmatch(cam), cam
        name = its.clip_name(cam, when)
        assert lqc.ITS_VIDEO.search(f"모름 — 영상 {name}"), name
    assert not lqc.ITS_VIDEO.search("모름 — 영상 clip-its.mp4")
    assert not lqc.ITS_VIDEO.search("모름 — 영상 xits-L933_20261212_093005.mp4")


@pytest.mark.parametrize("registry", ["missing", "empty", "partial"])
def test_an_its_camera_is_held_even_without_the_registry(cfg, store, tmp_path, registry):
    """등록 파일이 없거나 비었거나 그 카메라가 빠졌으면(DB·그림만 옮긴 PC) — 전에는 `load_cameras` 가 빈 목록을 돌려줘 자동 등록한
    ITS 카메라(`vid-NN`, 장소에 ITS 영상 이름)의 그림이 후보로 들었다(2026-12-12 리뷰 02). 이제는 등록 파일에 없는 카메라의 그림은
    출처를 가를 수 없어 보내지 않는다. 카메라가 없는 옛 그림(시드)은 그대로다."""
    if registry == "empty":
        cfg.cameras.write_text("cameras: {}\n", encoding="utf-8")
    elif registry == "partial":
        cfg.cameras.write_text("cameras:\n  cam-01:\n    kind: cctv\n    place: 시험 장소 A\n", encoding="utf-8")
    ids = {}
    for name, camera, source in (("its", "vid-05", "collected"), ("seed", None, "seed")):
        path = tmp_path / "img" / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", SIZE, GRAY).save(path, "JPEG", quality=95)
        store.ingest_batch([{"path": str(path), "source": source, "width": SIZE[0], "height": SIZE[1],
                             "status": "approved", "boxes": labels(), "camera": camera}])
        with store.connect() as con:
            ids[name] = int(con.execute("SELECT id FROM images WHERE path=?", (str(path),)).fetchone()[0])
    qa = tmp_path / "qa"
    write_candidates(qa, [("missing", i) for i in ids.values()])
    items, images, _gt, held = lqc.build_items(cfg, qa, 0, 0)
    assert held == {ids["its"]} and set(images) == {ids["seed"]}
    assert {it["image_id"] for it in items} == {ids["seed"]}
