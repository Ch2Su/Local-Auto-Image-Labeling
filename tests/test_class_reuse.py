"""클래스 번호를 다시 쓴 사이의 저장 — 이름까지 견준다 (2026-12-07 리뷰 P1 두 건).

다른 탭(또는 다른 프로세스)이 맨 끝 빈 클래스('oops')를 지우고 같은 번호로 새 클래스('vest')를 더하면, 옛 목록을 든 쪽이 고른 번호는
여전히 '목록에 있다'. 전에는 쓰는 트랜잭션이 번호만 봐서(`UnknownClass` 는 번호가 없을 때만) 그린 박스·자동 라벨링의 예측이 말없이 새
클래스로 저장됐다. 이제 쓰는 쪽이 번호를 고를 때 본 {번호: 이름}을 싣고, 쓰는 트랜잭션이 지금 이름과 견준다 —
- 박스 저장(`PUT /api/images/{id}/boxes` 의 `class_names` → `set_boxes_rev(check_classes={…})`)은 409 `classes_changed`(아무것도 안 씀),
- 같은 자리 일괄 수정(`to_name` → `set_class_bulk(to_name=)`)은 409,
- 자동 라벨링(`apply_prediction(class_names=)`)은 그 장을 '바뀐 장' 으로 건너뛴다.
이름을 안 싣는 옛 화면·도구는 전처럼 번호만 본다. 화면 쪽은 `tests/test_js_conflict.py` 의 reused.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import CLASSES, box, keys
from test_server import ORIGIN

CAR = CLASSES.index("car")
LAST = len(CLASSES)


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def reuse_last(store) -> None:
    """다른 탭이 한 일 — 맨 끝 빈 클래스 'oops' 를 지우고 같은 번호로 'vest' 를 더했다."""
    store.remove_last_class(LAST, "oops")
    assert store.add_class("vest") == LAST


def body(cls, names, rev=None, cx=0.5):
    out = {"boxes": [{"cls": c, "cx": cx, "cy": 0.5, "w": 0.2, "h": 0.2} for c in cls]}
    if names is not None:
        out["class_names"] = names
    if rev is not None:
        out["rev"] = rev
    return out


# ------------------------------------------------------------------ 박스 저장


def test_box_save_with_the_name_the_tab_saw_is_refused_after_the_number_is_reused(client, store, add_image):
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="pending", boxes=[box(CAR)])
    rev = store.get_image(i)["rev"]
    reuse_last(store)                                     # 이 탭은 아직 옛 목록('oops')을 들고 그렸다
    r = client.put(f"/api/images/{i}/boxes", json=body([CAR, LAST], {str(CAR): "car", str(LAST): "oops"}, rev))
    assert r.status_code == 409, r.text
    got = r.json()
    assert got["classes_changed"] == {"indexes": [LAST], "was": {str(LAST): "oops"}, "now": {str(LAST): "vest"}}
    # 사람이 읽는 번호는 클래스 칸과 같은 1부터(classes_changed 의 키는 0부터 그대로 — 화면이 그것으로 다시 그린다)
    assert f"{LAST + 1}번 oops → vest" in got["detail"] and got["classes"][LAST] == "vest"
    assert f"{LAST}번 oops" not in got["detail"]
    assert "conflict" not in got                          # 편집 버전 충돌과 가른다(화면은 classes_changed 를 먼저 본다)
    assert keys(store.get_boxes(i)) == keys([box(CAR)]) and store.history_count(i) == 0
    assert store.get_image(i)["rev"] == rev
    # 새 목록을 받은 화면이 지금 이름으로 다시 보내면 들어간다
    r = client.put(f"/api/images/{i}/boxes", json=body([CAR, LAST], {str(CAR): "car", str(LAST): "vest"}, rev))
    assert r.status_code == 200, r.text
    assert sorted(b.cls for b in store.get_boxes(i)) == [CAR, LAST]


def test_old_clients_without_names_still_save_by_number(client, store, add_image):
    """이름을 안 싣는 옛 화면·도구는 전처럼 번호만 본다(막지 못한다 — docs/rules/classes.md)."""
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="pending", boxes=[box(CAR)])
    reuse_last(store)
    r = client.put(f"/api/images/{i}/boxes", json=body([LAST], None))
    assert r.status_code == 200 and [b.cls for b in store.get_boxes(i)] == [LAST]


def test_a_changed_name_the_save_does_not_use_does_not_block_it(client, store, add_image):
    """화면이 든 목록의 다른 번호가 바뀐 것은 이 저장과 상관없다 — 박스가 쓰는 번호만 견준다."""
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="pending", boxes=[])
    reuse_last(store)
    r = client.put(f"/api/images/{i}/boxes", json=body([CAR], {str(CAR): "car", str(LAST): "oops"}))
    assert r.status_code == 200, r.text
    assert [b.cls for b in store.get_boxes(i)] == [CAR]


def test_store_compares_names_inside_the_write(store, add_image):
    from autolabel.store import ClassesChanged, UnknownClass

    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR)])
    reuse_last(store)
    with pytest.raises(ClassesChanged) as err:
        store.set_boxes_rev(i, [box(LAST)], check_classes={LAST: "oops"})
    assert err.value.indexes == [LAST] and keys(store.get_boxes(i)) == keys([box(CAR)])
    with pytest.raises(UnknownClass):
        store.set_boxes_rev(i, [box(LAST + 1)], check_classes={LAST + 1: "x"})
    store.set_boxes_rev(i, [box(LAST)], check_classes={LAST: "vest"})
    assert [b.cls for b in store.get_boxes(i)] == [LAST]


# ------------------------------------------------------------------ 같은 자리 일괄 수정


def test_same_place_apply_refused_when_the_target_number_now_names_another_class(client, store, add_image, monkeypatch):
    from autolabel.store import Store

    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", boxes=[box(CAR, cx=0.3)])
    j = add_image("b.jpg", boxes=[box(CAR, cx=0.3)])
    with store.connect() as con:
        rows = [{**dict(r), "iou": 1.0}
                for r in con.execute("SELECT b.id, b.image_id, b.cls, b.cx, b.cy, b.w, b.h, i.split, i.status, i.rev FROM boxes b"
                                  " JOIN images i ON i.id = b.image_id WHERE b.image_id=?", (j,))]
    monkeypatch.setattr(Store, "same_place",
                        lambda self, image_id, ref, *, from_cls, iou_min: {"grp": "g1", "group_size": 2, "matches": rows})
    reuse_last(store)
    req = {"box": [0.3, 0.5, 0.25, 0.25], "to_cls": LAST, "expected": 1}
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "to_name": "oops"})
    assert r.status_code == 409 and "oops" in r.json()["detail"], r.text
    assert f"({LAST + 1}번이 'oops'" in r.json()["detail"]          # 클래스 칸과 같은 1부터
    assert [b.cls for b in store.get_boxes(j)] == [CAR] and store.history_count(j) == 0
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "to_name": "vest"})
    assert r.status_code == 200 and [b.cls for b in store.get_boxes(j)] == [LAST], r.text


# ------------------------------------------------------------------ 자동 라벨링


def test_apply_prediction_refuses_when_a_used_number_now_names_another_class(store, add_image):
    store.set_classes([*CLASSES, "oops"])
    i = add_image("a.jpg", status="unlabeled", boxes=[])
    row = store.get_image(i)
    names = dict(enumerate([*CLASSES, "oops"]))
    reuse_last(store)
    pred = [box(LAST, conf=0.9, origin="auto")]
    assert not store.apply_prediction(i, pred, expect=(row["status"], row["rev"]), uncertainty=0.1,
                                      model_version="m", class_names=names)
    assert store.get_boxes(i) == [] and store.get_image(i)["status"] == "unlabeled"
    names[LAST] = "vest"
    assert store.apply_prediction(i, pred, expect=(row["status"], row["rev"]), uncertainty=0.1,
                                  model_version="m", class_names=names)
    assert [b.cls for b in store.get_boxes(i)] == [LAST]


def test_autolabel_skips_an_image_when_the_class_number_is_reused_mid_run(cfg, store, add_image, monkeypatch):
    """다른 프로세스가 자동 라벨링이 도는 사이 맨 끝 클래스를 지우고 같은 번호로 새 클래스를 더했다 — 시작할 때 'cone' 으로 이은 예측을
    'barrier' 로 쓰지 않고 그 장을 건너뛴다. 모델은 가짜(정해 둔 cone 검출), 바꾸기는 지금 박스를 읽는 자리에서 끼워 넣는다."""
    torch = pytest.importorskip("torch")
    results = pytest.importorskip("ultralytics.engine.results")
    from autolabel.predictor import AutoLabeler
    from autolabel.store import Store

    cone = CLASSES.index("cone")
    assert cone == LAST - 1                                # 맨 끝 클래스여야 지울 수 있다
    i = add_image("a.jpg", status="unlabeled", size=(1000, 800))
    path = Path(store.get_image(i)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")

    class Fake:
        names = dict(enumerate(CLASSES))

        def predict(self, source=None, **kw):
            dets = torch.tensor([[100, 100, 300, 260, 0.9, cone]], dtype=torch.float32)
            return [SimpleNamespace(boxes=results.Boxes(dets, orig_shape=(800, 1000)))]

    real = Store.get_boxes
    swapped = []

    def read_then_swap(self, iid):
        got = real(self, iid)
        if not swapped:
            swapped.append(True)
            self.remove_last_class(cone, "cone")           # 다른 프로세스(이 상점 밖의 잠금)
            assert self.add_class("barrier") == cone
        return got

    monkeypatch.setattr(Store, "get_boxes", read_then_swap)
    labeler = AutoLabeler(cfg, store)
    labeler._model = Fake()
    report = labeler.run([i])
    monkeypatch.setattr(Store, "get_boxes", real)
    assert swapped and report.skipped_changed == 1 and report.processed == 0
    assert store.get_boxes(i) == [] and store.get_image(i)["status"] == "unlabeled"
    assert store.get_classes()[cone] == "barrier"


def test_same_place_apply_refused_when_other_boxes_now_match_at_the_same_count(client, store, add_image, monkeypatch):
    """미리 본 뒤 다른 탭이 박스를 옮겨 한 장이 빠지고 다른 장이 들어오면 — 바꿀 수는 같아 전에는 미리 보지 않은 장을 바꿨다
    (2026-12-12 리뷰 03). 적용은 미리 보기가 돌려준 박스 지문(token)과 다시 찾은 박스를 견준다."""
    from autolabel.store import Store

    i = add_image("a.jpg", boxes=[box(CAR, cx=0.3)])
    j = add_image("b.jpg", boxes=[box(CAR, cx=0.3)])
    k = add_image("c.jpg", boxes=[box(CAR, cx=0.3)])

    def rows(image_id):
        with store.connect() as con:
            return [{**dict(r), "iou": 1.0}
                    for r in con.execute("SELECT b.id, b.image_id, b.cls, b.cx, b.cy, b.w, b.h, i.split, i.status, i.rev FROM boxes b"
                                  " JOIN images i ON i.id = b.image_id WHERE b.image_id=?", (image_id,))]

    now = {"matches": rows(j)}
    monkeypatch.setattr(Store, "same_place",
                        lambda self, image_id, ref, *, from_cls, iou_min: {"grp": "g1", "group_size": 3, **now})
    req = {"box": [0.3, 0.5, 0.25, 0.25], "to_cls": CLASSES.index("truck")}
    seen = client.post(f"/api/images/{i}/same-place", json=req).json()
    assert seen["ids"] == [j] and seen["token"]
    now["matches"] = rows(k)                                    # 그사이 j 의 박스는 옮겨져 빠지고 k 가 들어왔다 — 수는 1 그대로
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "expected": 1, "token": seen["token"]})
    assert r.status_code == 409 and "같지만" in r.json()["detail"], r.text
    assert [b.cls for b in store.get_boxes(k)] == [CAR] and store.history_count(k) == 0
    again = client.post(f"/api/images/{i}/same-place", json=req).json()
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "expected": 1, "token": again["token"]})
    assert r.status_code == 200 and [b.cls for b in store.get_boxes(k)] == [CLASSES.index("truck")], r.text
    assert [b.cls for b in store.get_boxes(j)] == [CAR]



@pytest.mark.parametrize("what", ["status", "split"])
def test_same_place_apply_refused_when_a_previewed_image_was_approved_or_moved_to_test(client, store, add_image, what):
    """미리 볼 때 검수 대기·train 이던 장이 그새 승인되거나 test 로 갔다 — 박스는 그대로라 전에는 지문이 같아, 확인창이 경고하지 않은
    승인·test 라벨을 바꿨다(2026-12-20 4차 전체 리뷰 P2-05). 이제 지문에 상태·분할·편집 버전이 들어 409, 아무것도 안 바꾼다. 다시 미리
    보면 적용된다."""
    i = add_image("a.jpg", boxes=[box(CAR, cx=0.3)])
    j = add_image("b.jpg", boxes=[box(CAR, cx=0.3)])
    store.set_groups([(i, "g1"), (j, "g1")])
    store.set_splits([(j, "train")])
    req = {"box": [0.3, 0.5, 0.25, 0.25], "to_cls": CLASSES.index("truck")}
    seen = client.post(f"/api/images/{i}/same-place", json=req).json()
    assert seen["ids"] == [j] and seen["by_split"] == {"train": 1}
    if what == "status":
        store.set_status(j, "approved")
    else:
        store.set_splits([(j, "test")])
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "expected": 1, "token": seen["token"]})
    assert r.status_code == 409 and "상태·분할" in r.json()["detail"], r.text
    assert [b.cls for b in store.get_boxes(j)] == [CAR] and store.history_count(j) == 0
    again = client.post(f"/api/images/{i}/same-place", json=req).json()
    r = client.post(f"/api/images/{i}/same-place/apply", json={**req, "expected": 1, "token": again["token"]})
    assert r.status_code == 200 and [b.cls for b in store.get_boxes(j)] == [CLASSES.index("truck")], r.text


def test_the_bulk_write_itself_rechecks_the_image_it_found(store, add_image):
    """적용이 다시 찾은 뒤 쓰기 전에 그 장이 승인됐다 — 쓰는 트랜잭션이 본 (상태, 분할, 편집 버전)과 견주어 BulkChanged."""
    from autolabel.store import BulkChanged

    j = add_image("b.jpg", boxes=[box(CAR, cx=0.3)])
    row = store.get_image(j)
    with store.connect() as con:
        (bid,) = [b["id"] for b in con.execute("SELECT id FROM boxes WHERE image_id=?", (j,))]
    seen = {j: (row["status"], row["split"], int(row["rev"]))}
    store.set_status(j, "approved")
    with pytest.raises(BulkChanged):
        store.set_class_bulk({j: [bid]}, CLASSES.index("truck"), batch="b #0001", expect_images=seen)
    assert [b.cls for b in store.get_boxes(j)] == [CAR]
