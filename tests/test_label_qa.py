"""tools/label_qa.py — 라벨과 예측이 어긋나는 곳 찾기. 여기서는 **가릴 영역이 덮은 자리를 견주지 않는가** 를 본다 (2026-11-16).

가릴 영역(검수 화면 `M`)이 넓이의 반 이상을 덮은 라벨은 학습 라벨에서 빠지고, 그 자리의 물체는 사람이 일부러 안 그린 것이다.
도구가 영역을 모르던 때는 덮어 둔 자리에 남은 자동 라벨 박스가 `unseen` 으로, 모델이 거기서 찾은 물체가 `missing` 으로 나왔다.
판정은 학습 세트와 같은 함수(`masks.drops`)이고, 2026-11-24 부터 test 분할도 같다(test 의 영역은 채점에서 빼는 자리 —
그 전에는 test 는 영역을 적용하지 않아 그대로 견줬다).

모델은 돌리지 않는다 — 예측 파일(`preds.jsonl`)을 손으로 써 두고 `--reuse` 로 분석만 한다.
"""

from __future__ import annotations

import csv
import json
import sqlite3
import sys

import pytest
import yaml

from helpers import CLASSES, ROOT, as_old_db, box

sys.path.insert(0, str(ROOT / "tools"))

import label_qa  # noqa: E402

PERSON, CAR, TRUCK = CLASSES.index("person"), CLASSES.index("car"), CLASSES.index("truck")
MASK = (0.0, 0.0, 0.5, 1.0)             # 그림의 왼쪽 반을 덮는다


@pytest.fixture
def data(store, add_image):
    """세 장 모두 같은 그림: 왼쪽(덮인 자리)에 남은 자동 라벨 차 하나, 오른쪽에 사람이 그린 트럭 하나.
    train·미배정 장은 왼쪽 반을 덮었고, test 장도 영역이 있지만(분할 전에 덮었다) test 라 적용하지 않는다."""
    boxes = [box(CAR, 0.2, 0.5, 0.2, 0.2), box(TRUCK, 0.8, 0.5, 0.2, 0.2)]
    ids = {"train": add_image("tr.jpg", camera="cam-01", boxes=boxes, split="train"),
           "none": add_image("no.jpg", camera="cam-02", boxes=boxes),
           "test": add_image("te.jpg", camera="cam-03", boxes=boxes, split="test"),
           "plain": add_image("pl.jpg", camera="cam-01", boxes=boxes, split="train")}
    for key in ("train", "none", "test"):
        store.set_masks(ids[key], [MASK])
    return ids


def preds_for(image_id: int) -> dict:
    """모델이 본 것: 오른쪽 트럭은 맞게, 왼쪽(덮인 자리)에서는 라벨 없는 사람을 하나 더 찾았고 차는 못 봤다."""
    return {"id": image_id, "w": 1280, "h": 720, "preds": [
        [TRUCK, 0.9, 0.7, 0.4, 0.9, 0.6],
        [PERSON, 0.8, 0.30, 0.10, 0.36, 0.30],
    ]}


def run(cfg, tmp_path, monkeypatch, data, *extra) -> list[dict]:
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    out = tmp_path / "qa"
    out.mkdir(exist_ok=True)
    (out / "preds.jsonl").write_text("".join(json.dumps(preds_for(i)) + "\n" for i in data.values()), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["label_qa.py", "--config", str(cfg.path), "--reuse", "--out", str(out),
                                      "--sheet", "0", *extra])
    label_qa.main()
    with open(out / "candidates.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def kinds(rows, data) -> dict:
    name = {v: k for k, v in data.items()}
    return {key: sorted(r["kind"] for r in rows if name[int(r["image_id"])] == key) for key in data}


def test_masked_places_are_not_compared(cfg, tmp_path, monkeypatch, data, capsys):
    rows = run(cfg, tmp_path, monkeypatch, data)
    assert kinds(rows, data) == {
        "train": [], "none": [],                    # 덮인 자리의 차(unseen)·사람(missing)은 후보가 아니다
        "test": [],                                # test 도 같다(2026-11-24 — 그 자리는 평가에서도 뺀다)
        "plain": ["missing", "unseen"],             # 영역이 없는 장은 전과 같다
    }
    said = capsys.readouterr().out
    assert "가릴 영역이 있는 3장에서 덮인 라벨 3개·예측 3개" in said and "--keep-masked" in said


def test_keep_masked_compares_everything(cfg, tmp_path, monkeypatch, data, capsys):
    rows = run(cfg, tmp_path, monkeypatch, data, "--keep-masked")
    assert all(v == ["missing", "unseen"] for v in kinds(rows, data).values())
    assert "가릴 영역이 덮은 라벨·예측도 견줬습니다" in capsys.readouterr().out


def test_half_covered_is_the_line_as_in_the_training_set():
    """반 이상 덮이면 뺀다(정확히 반 포함) — `masks.split_boxes` 가 학습 라벨에서 빼는 것과 같은 박스다."""
    from autolabel.masks import split_boxes

    rects = [MASK]
    labels = [(CAR, 0.5, 0.5, 0.2, 0.2), (CAR, 0.52, 0.5, 0.2, 0.2), (CAR, 0.2, 0.5, 0.1, 0.1)]    # 반 · 40% · 통째로
    assert label_qa.unmasked_labels(labels, rects) == [labels[1]]
    kept, _ = split_boxes([box(*r) for r in labels], rects)
    assert [(b.cx, b.cy) for b in kept] == [(0.52, 0.5)]
    preds = [[CAR, 0.9, 0.4, 0.4, 0.6, 0.6], [CAR, 0.9, 0.42, 0.4, 0.62, 0.6], [CAR, 0.9, 0.1, 0.1, 0.2, 0.2]]
    assert label_qa.unmasked_preds(preds, rects) == [preds[1]]


def test_a_database_from_before_masks_still_loads(tmp_path):
    """가릴 영역 표가 없는 옛 DB(보관 폴더)도 읽는다 — 영역 없음으로."""
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE classes(idx INTEGER, name TEXT);"
        "CREATE TABLE images(id INTEGER PRIMARY KEY, path TEXT, name TEXT, width INT, height INT, split TEXT, status TEXT);"
        "CREATE TABLE boxes(id INTEGER PRIMARY KEY, image_id INT, cls INT, cx REAL, cy REAL, w REAL, h REAL);"
        "INSERT INTO classes VALUES (0, 'car');"
        "INSERT INTO images VALUES (1, 'a.jpg', 'a.jpg', 100, 100, NULL, 'approved');"
        "INSERT INTO boxes VALUES (1, 1, 0, 0.5, 0.5, 0.2, 0.2);")
    con.commit()
    con.close()
    classes, images, gt, masks = label_qa.load_db(db)
    assert (classes, len(images), len(gt[1]), dict(masks)) == (["car"], 1, 1, {})
    assert label_qa.applied_rects(images, masks) == {}


def test_polygon_masks_are_read_and_judged_by_their_shape(store, add_image, cfg):
    """다각형 영역(2026-11-19) — DB 의 poly 열을 읽어 모양으로 판정한다(바깥 사각형으로 재면 덮이지 않은 박스까지 뺀다).
    poly 열이 생기기 전의 DB(읽기 전용이라 열을 더하지 못한다)는 사각형으로 읽는다."""
    tri = ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))                                  # 왼쪽 위 절반(x+y≤1)
    i = add_image("t.jpg", camera="cam-01", boxes=[box(CAR, 0.2, 0.2, 0.2, 0.2), box(CAR, 0.8, 0.8, 0.2, 0.2)],
                  split="train")
    store.set_masks(i, [tri, MASK])
    _, images, gt, masks = label_qa.load_db(cfg.db)
    assert masks[i] == [tri, MASK]
    rects = label_qa.applied_rects(images, masks)
    assert [r[1:3] for r in label_qa.unmasked_labels(gt[i], rects[i])] == [(0.8, 0.8)]     # 오른쪽 아래 차는 모양 밖
    with store.connect() as con:
        as_old_db(con)
        con.execute("ALTER TABLE masks DROP COLUMN poly")                       # 옛 DB 꼴
    _, images, gt, old = label_qa.load_db(cfg.db)
    assert old[i] == [(0.0, 0.0, 1.0, 1.0), MASK]                               # 다각형 행은 바깥 사각형으로 읽힌다
    assert label_qa.unmasked_labels(gt[i], label_qa.applied_rects(images, old)[i]) == []   # 그렇게 재면 둘 다 빠진다


# ---------------------------------------------------- 모델이 모르는 클래스 (2026-11-16)

RESPONDER, CONE = CLASSES.index("responder"), CLASSES.index("cone")


def found(gt_rows, preds, known=None) -> list[tuple]:
    rec = {"w": 1280, "h": 720, "preds": preds}
    return sorted((kind, CLASSES[g] if g >= 0 else "", CLASSES[p] if p >= 0 else "")
                  for kind, g, p, *_ in label_qa.analyze_image(gt_rows, rec, 0.5, 24, known))


def test_labels_of_classes_the_model_does_not_know_are_not_compared():
    """8클래스 운영 모델은 responder·cone 을 모른다 — 그 라벨을 '클래스가 틀렸다'·'모델이 못 본다' 로 띄우지 않는다.

    고치기 전에는 responder 라벨마다 'responder → car' 가, cone 라벨마다 unseen 이 나왔다(2026-11-16 의 실제 DB: 후보 81건
    가운데 28건). 검수 화면의 예측 비교(app.js computeFindings)는 처음부터 이 규칙이었다 — 둘이 같은 규칙이어야 한다.
    """
    labels = [(RESPONDER, 0.3, 0.5, 0.2, 0.2),      # 견인차 — 모델은 여기를 car 로 본다
              (CONE, 0.8, 0.8, 0.1, 0.1),           # 라바콘 — 모델은 아무것도 못 본다
              (CAR, 0.6, 0.2, 0.2, 0.2)]            # 모델이 truck 이라고 확신하는 차 — 이것은 진짜 후보
    preds = [[CAR, 0.9, 0.2, 0.4, 0.4, 0.6], [TRUCK, 0.8, 0.5, 0.1, 0.7, 0.3]]
    eight = set(range(len(CLASSES))) - {RESPONDER, CONE}

    assert found(labels, preds) == [("class", "car", "truck"), ("class", "responder", "car"), ("unseen", "cone", "")]
    assert found(labels, preds, eight) == [("class", "car", "truck")]

    # 모르는 클래스의 라벨 자리에서 모델이 찾은 것은 '빠진 박스' 도 아니다 — 그 라벨과 짝이 된다
    assert found([(RESPONDER, 0.3, 0.5, 0.2, 0.2)], [[TRUCK, 0.9, 0.2, 0.4, 0.4, 0.6]], eight) == []
    # 라벨이 없는 자리의 확신 예측은 그대로 missing 이고, 아는 클래스의 못 본 라벨도 그대로 unseen 이다
    assert found([(RESPONDER, 0.3, 0.5, 0.2, 0.2), (CAR, 0.8, 0.8, 0.1, 0.1)], [[CAR, 0.9, 0.5, 0.1, 0.7, 0.3]], eight) == [
        ("missing", "", "car"), ("unseen", "car", "")]


def test_reuse_reads_the_model_classes_left_at_prediction_time(cfg, tmp_path, monkeypatch, data, capsys):
    """예측할 때 `meta.json` 에 남긴 `model_classes` 를 `--reuse` 가 읽는다. 없는 옛 예측 폴더는 전부 아는 것으로 본다."""
    out = tmp_path / "qa"
    out.mkdir()
    (out / "meta.json").write_text(json.dumps({"weights": "x.pt", "model_classes": [PERSON, TRUCK]}), encoding="utf-8")
    rows = run(cfg, tmp_path, monkeypatch, data)
    # 모델이 car 를 모른다 — 덮이지 않은 장(plain)의 차 라벨은 unseen 이 아니다. 사람(missing)은 그대로
    assert kinds(rows, data) == {"train": [], "none": [], "test": [], "plain": ["missing"]}
    assert "모델이 모르는 클래스" in capsys.readouterr().out

    (out / "meta.json").unlink()
    rows = run(cfg, tmp_path, monkeypatch, data)
    assert kinds(rows, data)["plain"] == ["missing", "unseen"]
    assert "모델이 모르는 클래스" not in capsys.readouterr().out


# 같은 자리에 car 라벨(L1)과 모델이 모르는 responder 라벨(L2), 예측은 car(0.95 — L2 와 더 겹침)·truck(0.9 — L1 그대로)
SAME_PLACE_LABELS = [(CLASSES.index("car"), 0.30, 0.50, 0.20, 0.20), (RESPONDER, 0.32, 0.50, 0.20, 0.20)]
SAME_PLACE_PREDS = [[CLASSES.index("car"), 0.95, 0.22, 0.40, 0.42, 0.60], [CLASSES.index("truck"), 0.90, 0.20, 0.40, 0.40, 0.60]]


def test_class_numbers_outside_the_list_are_named_cls_n(tmp_path):
    """목록 밖 번호(음수 포함 — 무결성 검사는 정수인지만 본다)의 라벨은 CSV 에 `cls_<번호>` 로 적는다 (2026-12-09 Gemini 묶음 15 P2-8) —
    전에는 목록으로 바로 집어 -1 은 맨 끝 클래스 이름이 되고, 목록보다 큰 번호는 겹친 라벨 찾기(duplicate_rows)를 IndexError 로 멈췄다."""
    classes = ["person", "car"]
    assert [label_qa.cname(classes, c) for c in (0, 1, 2, -1)] == ["person", "car", "cls_2", "cls_-1"]
    im = {"id": 1, "path": str(tmp_path / "none.jpg"), "width": 100, "height": 100, "split": None, "name": "x.jpg"}
    gt = {1: [(-1, 0.5, 0.5, 0.2, 0.2), (5, 0.5, 0.5, 0.2, 0.2)]}     # 같은 자리의 두 라벨 — 겹침 후보
    (row,) = label_qa.duplicate_rows([im], gt, classes)
    assert (row["gt_cls"], row["pred_cls"]) == ("cls_-1", "cls_5")


def test_a_same_class_label_is_matched_before_an_unknown_class_one():
    """짝짓기는 같은 클래스 라벨을 먼저 찾고, 없을 때만 모르는 클래스 라벨과 짝짓는다 (2026-11-29, Gemini 리뷰) — 더 많이 겹친 모르는
    클래스 라벨이 car 예측을 가로채, car 라벨 위의 truck 예측이 거짓 'car → truck' 후보로 떴다."""
    known = set(range(len(CLASSES))) - {RESPONDER, CONE}
    assert found(SAME_PLACE_LABELS, SAME_PLACE_PREDS, known) == []


def screen_findings(tmp_path, gt_rows, preds, known, cover="() => 0", masks="[]") -> list:
    """검수 화면의 computeFindings 를 node 로 돌린다 — 입력은 analyze_image 와 같은 꼴(라벨 행·정규화 xyxy 예측).
    cover 는 화면 maskCover 의 대역(JS 식), masks 는 S.masks(비어 있지 않아야 가려짐을 본다)."""
    from helpers import WEB, run_node
    from test_js_parity import find_node, js_const, js_const_lines, js_function

    node = find_node()
    if node is None:
        pytest.skip("node 가 없어 화면(JS) 쪽을 돌릴 수 없습니다")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    labels = [{"cls": c, "cx": cx, "cy": cy, "w": w, "h": h} for c, cx, cy, w, h in gt_rows]
    boxes = [{"cls": c, "conf": cf, "cx": (x1 + x2) / 2, "cy": (y1 + y2) / 2, "w": x2 - x1, "h": y2 - y1}
             for c, cf, x1, y1, x2, y2 in preds]
    script = "\n".join([
        js_const(app, "MASK_DROP"), js_const_lines(app, "FIND"), js_function(app, "iouN"), js_function(app, "findKey"),
        js_function(app, "computeFindings"),
        f"const S = {{ pred: {{ preds: {json.dumps(boxes)}, model_classes: {json.dumps(sorted(known))} }},",
        f"  cur: {{ width: 1280, height: 720 }}, boxes: {json.dumps(labels)}, masks: {masks}, predIgnore: new Set() }};",
        f"const maskCover = {cover};",
        "console.log(JSON.stringify(computeFindings()));",
    ])
    out = run_node(node, script, tmp_path)
    return sorted((f["kind"], CLASSES[labels[f["label"]]["cls"]] if f["label"] >= 0 else "",
                   CLASSES[boxes[f["pred"]]["cls"]] if f["pred"] >= 0 else "") for f in out)


def test_the_screen_matches_labels_the_same_way(tmp_path):
    """검수 화면의 예측 비교(app.js computeFindings)도 같은 규칙이다 — 둘이 같아야 한다(analyze_image 머리말)."""
    known = set(range(len(CLASSES))) - {RESPONDER, CONE}
    assert screen_findings(tmp_path, SAME_PLACE_LABELS, SAME_PLACE_PREDS, known) == []


def test_the_screen_leaves_out_masked_boxes_before_matching_too(tmp_path):
    """가릴 영역이 반 이상 덮은 라벨·예측은 label_qa 처럼 짝짓기 **전에** 뺀다 (2026-12-12 리뷰). label_qa 는 analyze_image 앞에서
    둘 다 빼는데(unmasked_labels·unmasked_preds) 화면은 2·3단계에서만 빼서, 가려진 car 라벨이 1단계에서 보이는 car 예측을 짝으로
    가로채 '빠짐' 이 안 떴고, 가려진 예측이 보이는 사람 라벨의 '못 봄' 을 지웠다."""
    labels = [(CAR, 0.48, 0.20, 0.2, 0.2),          # 왼쪽 반에 60% 가려짐
              (PERSON, 0.55, 0.75, 0.2, 0.2)]       # 25% — 보인다
    preds = [[CAR, 0.9, 0.43, 0.10, 0.63, 0.30],      # 35% — 보인다(가려진 car 라벨과 IoU 0.6)
             [PERSON, 0.8, 0.37, 0.65, 0.57, 0.85]]   # 65% 가려짐(보이는 사람 라벨과 IoU 0.43)
    want = [("missing", "", "car"), ("unseen", "person", "")]
    assert found(label_qa.unmasked_labels(labels, [MASK]), label_qa.unmasked_preds(preds, [MASK])) == want
    x1, y1, x2, y2 = MASK
    cover = (f"(b) => Math.max(0, Math.min(b.cx + b.w / 2, {x2}) - Math.max(b.cx - b.w / 2, {x1}))"
             f" * Math.max(0, Math.min(b.cy + b.h / 2, {y2}) - Math.max(b.cy - b.h / 2, {y1})) / (b.w * b.h)")
    assert screen_findings(tmp_path, labels, preds, set(range(len(CLASSES))), cover, "[1]") == want


def test_predictions_stay_with_their_picture_when_ultralytics_skips_an_unreadable_one(cfg, tmp_path, monkeypatch):
    """Ultralytics 는 못 읽는 그림을 경고만 하고 건너뛰어 결과가 그만큼 짧다(8.4.228 `_append_image`). 결과를 차례로 짝지어(zip)
    둘째 장(못 읽음)이 셋째 장의 예측을 받고 셋째 장은 빠졌다(2026-12-18 Gemini 리뷰). 이제 결과의 경로로 짝짓고, 못 읽은 장은
    preds.jsonl 에 넣지 않고 알린다."""
    import types
    from pathlib import Path

    class L(list):
        def tolist(self):
            return list(self)

    class Res:
        def __init__(self, path, x):
            self.path, self.orig_shape = str(Path(path).absolute()), (720, 1280)
            self.boxes = types.SimpleNamespace(xyxyn=L([[x, 0.1, x + 0.1, 0.2]]), cls=L([0]), conf=L([0.9]))

    class FakeYOLO:
        names = {0: "car"}

        def __init__(self, _w):
            pass

        def predict(self, paths, **_k):                     # 'bad' 가 든 그림은 못 읽어 건너뛴다 — 진짜처럼 경로를 절대경로로
            return [Res(p, 0.1 * (i + 1)) for i, p in enumerate(paths) if "bad" not in Path(p).name]

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=FakeYOLO))
    pics = []
    for name in ("a.jpg", "bad.jpg", "c.jpg"):
        (tmp_path / name).write_bytes(b"x")
        pics.append({"id": len(pics) + 1, "path": str(tmp_path / name)})
    out = tmp_path / "qa"
    out.mkdir()
    label_qa.predict_all(cfg, "fake.pt", pics, list(CLASSES), types.SimpleNamespace(batch=8, imgsz=640), out)
    recs = [json.loads(line) for line in (out / "preds.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in recs] == [1, 3]
    assert recs[1]["preds"][0][2] == pytest.approx(0.3)            # 셋째 장의 예측(넣은 차례 3번째 x=0.3)이 셋째 장에


def test_a_model_that_is_not_a_detector_stops_before_predicting(cfg, tmp_path, monkeypatch):
    """검출 모델이 아니면(분류 가중치 — task classify) 예측을 견주기 전에 멈춘다 — 자동 라벨링과 같은 확인(`predictor.require_detector`,
    4차 리뷰: label_qa 는 그 확인 없이 돌아 박스 없는 결과에서 멈추거나 '예측 0개' 로 셌다)."""
    import types

    class Classifier:
        names, task = {0: "car"}, "classify"

        def __init__(self, _w):
            pass

        def predict(self, *_a, **_k):
            pytest.fail("검출 모델이 아닌데 예측했다")

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=Classifier))
    (tmp_path / "a.jpg").write_bytes(b"x")
    out = tmp_path / "qa"
    out.mkdir()
    with pytest.raises(SystemExit, match=r"^\[중단\] cls\.pt 은 검출 모델이 아닙니다\(task classify\)"):
        label_qa.predict_all(cfg, "cls.pt", [{"id": 1, "path": str(tmp_path / "a.jpg")}], list(CLASSES),
                             types.SimpleNamespace(batch=8, imgsz=640), out)
    assert not (out / "preds.jsonl").exists()
