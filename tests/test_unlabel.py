"""검수 대기 → 미라벨로 (2026-12-07 사용자 요청 — '검수 대기 이미지를 라벨을 지우고 미라벨로 옮기는 기능').

사용자 결정: 라벨링 화면 한 장 + 이미지 보기 여러 장, 가릴 영역은 남긴다. 지키는 것:
- `store.unlabel_pending` — 검수 대기만 박스를 모두 지우고 status 를 unlabeled 로(uncertainty 0). 가릴 영역·태그·분할·카메라는
  그대로, 다른 상태(승인·검수 끝·건너뜀·휴지통·미라벨)는 건드리지 않고 skipped 에 지금 상태를 적는다. 지운 박스는 이력
  (source='bulk', 한 batch)에 남는다. expect_revs 가 하나라도 다르면 아무것도 안 쓰고 EditConflict.
- `revert_batch` — 그 묶음을 되돌리면 박스와 함께 검수 대기로 돌아온다. 그 뒤 상태를 바꾼 장(승인 등)은 상태를 그대로 둔다.
  가릴 영역 템플릿 묶음(박스 그대로)을 되돌려도 상태는 그대로다.
- `POST /api/bulk/unlabel` — 한 장이면 rev 를 실어 409(아무것도 안 씀), 여러 장에 rev 는 400, 빈 목록 400, 한 장인데 없는 이미지 404.
  여러 장은 목록(`GET /api/images` 의 rev)이 보인 버전을 revs 로 실어, 하나라도 다르면 409 이고 아무것도 지우지 않는다(2026-12-18
  외부 리뷰 P1-03 — 전에는 견주지 않아 목록을 받은 뒤 다른 탭이 그린 사람 박스까지 지웠다).
  답의 batch 로 일괄 수정 되돌리기를 부를 수 있다.
화면 쪽 연결(단추·처리기)은 `tests/test_js_unlabel.py`.
"""

from __future__ import annotations

import pytest

from autolabel.store import EditConflict
from helpers import box

ORIGIN = "http://127.0.0.1:7860"
MASK = (0.0, 0.0, 0.125, 0.125)


def status_of(store, image_id: int) -> str:
    return store.get_image(image_id)["status"]


def n_boxes(store, image_id: int) -> int:
    with store.connect() as con:
        return int(con.execute("SELECT COUNT(*) FROM boxes WHERE image_id=?", (image_id,)).fetchone()[0])


def rev_of(store, image_id: int) -> int:
    with store.connect() as con:
        return int(con.execute("SELECT rev FROM images WHERE id=?", (image_id,)).fetchone()[0])


@pytest.fixture
def client(cfg, store):
    from fastapi.testclient import TestClient

    from autolabel.server import create_app

    app = create_app(cfg, label="시험", bind_host="127.0.0.1")
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


# ───────────────────────────── store ─────────────────────────────

def test_only_pending_images_lose_their_boxes_and_become_unlabeled(store, add_image):
    pend = add_image("p.jpg", status="pending", boxes=[box(), box(cx=0.2)], camera="cam-1", split="train")
    others = {s: add_image(f"{s}.jpg", status=s, boxes=[box()]) for s in
              ("approved", "reviewed", "skipped", "trashed", "unlabeled")}
    store.set_masks(pend, [MASK])
    tag = store.create_tag("야간")
    store.set_image_tag([pend], tag, True)

    got = store.unlabel_pending([pend, *others.values(), 99999], batch="b1")

    assert got["done"] == [pend] and got["boxes"] == 2
    assert got["skipped"] == {**{i: s for s, i in others.items()}, 99999: "gone"}
    row = store.get_image(pend)
    assert row["status"] == "unlabeled" and row["uncertainty"] == 0.0 and n_boxes(store, pend) == 0
    assert row["camera"] == "cam-1" and row["split"] == "train"                  # 그대로
    assert len(store.get_masks(pend)) == 1                                       # 가릴 영역은 남긴다 (사용자 결정)
    with store.connect() as con:
        assert con.execute("SELECT 1 FROM image_tags WHERE image_id=? AND tag_id=?", (pend, tag)).fetchone()
    for s, i in others.items():                                                  # 다른 상태는 손대지 않는다
        assert status_of(store, i) == s and n_boxes(store, i) == 1
    hist = store.box_history(pend)
    assert hist[0]["source"] == "bulk" and hist[0]["batch"] == "b1" and hist[0]["n_after"] == 0


def test_a_rev_mismatch_writes_nothing(store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    b = add_image("b.jpg", status="pending", boxes=[box()])
    seen = rev_of(store, b)
    store.set_boxes(b, [box(cx=0.3)])                  # 다른 탭이 그새 바꿨다
    with pytest.raises(EditConflict):
        store.unlabel_pending([a, b], batch="b1", expect_revs={b: seen})
    assert status_of(store, a) == "pending" and n_boxes(store, a) == 1           # 앞의 장도 쓰지 않았다
    assert status_of(store, b) == "pending" and n_boxes(store, b) == 1


def test_reverting_the_batch_brings_boxes_back_as_pending(store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box(), box(cx=0.2)])
    b = add_image("b.jpg", status="pending", boxes=[box()])
    empty = add_image("e.jpg", status="pending")       # 박스가 없던 장 — 이력이 없어 되돌릴 것이 없다
    store.set_masks(a, [MASK])
    store.unlabel_pending([a, b, empty], batch="b1")
    store.set_status(b, "approved")                    # 그 뒤 손으로 승인했다 (박스는 0 그대로)

    reverted, skipped = store.revert_batch("b1")

    assert (reverted, skipped) == (2, 0)
    assert status_of(store, a) == "pending" and n_boxes(store, a) == 2
    assert len(store.get_masks(a)) == 1
    assert status_of(store, b) == "approved" and n_boxes(store, b) == 1          # 상태는 사람이 바꾼 그대로
    assert status_of(store, empty) == "unlabeled"


def test_a_relabelled_image_is_not_reverted(store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    store.unlabel_pending([a], batch="b1")
    store.set_boxes(a, [box(cx=0.7)])                  # 그 뒤 박스를 새로 넣었다(자동 라벨링 등)
    assert store.revert_batch("b1") == (0, 1)
    assert status_of(store, a) == "unlabeled"


def test_reverting_a_mask_template_batch_leaves_status_alone(store, add_image):
    """영역만 바꾼 묶음(박스 전후 같음)은 '박스를 다 지운 줄' 이 아니다 — 박스 없는 미라벨에 영역을 넣고 되돌려도 미라벨 그대로."""
    a = add_image("a.jpg", status="unlabeled", size=(100, 100))
    assert store.apply_mask_template([a], [MASK], mode="add", batch="m1")["changed"] == 1
    assert store.revert_batch("m1") == (1, 0)
    assert status_of(store, a) == "unlabeled" and store.get_masks(a) == []


def test_reverting_masks_is_not_blocked_by_a_box_outside_the_class_list(store, add_image):
    """영역만 되돌리는 장은 박스를 바꾸지 않는다 — 그 장의 지금 박스에 목록 밖 번호가 있어도(앱 밖에서 쓴 줄 등) 영역은 되돌린다
    (2026-12-09 Gemini 묶음 15 P3). 전에는 지금 박스까지 클래스 검사에 넣어 묶음 전체가 ValueError 로 멈췄다. 박스를 되살리는 줄의
    검사는 그대로다(test_store 의 클래스를 뺀 묶음 되돌리기)."""
    n = len(store.get_classes())
    a = add_image("a.jpg", status="pending", size=(100, 100), boxes=[box(cls=n + 3)])
    b = add_image("b.jpg", status="pending", size=(100, 100), boxes=[box()])
    assert store.apply_mask_template([a, b], [MASK], mode="add", batch="m1")["changed"] == 2
    assert store.revert_batch("m1") == (2, 0)
    assert store.get_masks(a) == [] and store.get_masks(b) == []
    assert [x.cls for x in store.get_boxes(a)] == [n + 3]


# ───────────────────────────── server ─────────────────────────────

def test_endpoint_unlabels_one_image_with_its_rev_and_reverts(client, store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box(), box(cx=0.2)])
    nxt = add_image("n.jpg", status="pending", boxes=[box()])
    r = client.post("/api/bulk/unlabel", json={"ids": [a], "rev": rev_of(store, a)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["done"] == [a] and body["boxes"] == 2 and body["skipped"] == {}
    assert body["batch"] and body["next_id"] == nxt
    assert status_of(store, a) == "unlabeled"
    back = client.post("/api/history/batch/revert", json={"batch": body["batch"]})
    assert back.status_code == 200, back.text
    assert status_of(store, a) == "pending" and n_boxes(store, a) == 2


def test_restoring_one_history_entry_brings_an_unlabeled_image_back_to_pending(client, store, add_image):
    """2026-12-18 2차 리뷰 P2-01 — 미라벨로 보낸 뒤 그 장의 '변경 내역' 에서 한 줄을 되돌리면 박스만 돌아오고 상태는 미라벨인 채라, 다음
    자동 라벨링이 되살린 박스를 덮었다(묶음 되돌리기만 검수 대기로 돌렸다). 이제 같은 쓰기에서 검수 대기로 돌리고 답에 상태를 싣는다.
    박스 없이 되돌리는 줄(빈 장으로)은 상태를 그대로 둔다."""
    a = add_image("a.jpg", status="pending", boxes=[box(), box(cx=0.2)])
    r = client.post("/api/bulk/unlabel", json={"ids": [a], "rev": rev_of(store, a)})
    assert r.status_code == 200 and status_of(store, a) == "unlabeled"
    entry = store.box_history(a)[0]
    back = client.post(f"/api/images/{a}/history/{entry['id']}/restore", json={"which": "before", "rev": rev_of(store, a)})
    assert back.status_code == 200, back.text
    assert back.json()["status"] == "pending" and status_of(store, a) == "pending" and n_boxes(store, a) == 2
    assert back.json()["rev"] == rev_of(store, a)

    empty = add_image("e.jpg", status="pending", boxes=[box()])
    assert client.post("/api/bulk/unlabel", json={"ids": [empty], "rev": rev_of(store, empty)}).status_code == 200
    first = store.box_history(empty)[0]
    back = client.post(f"/api/images/{empty}/history/{first['id']}/restore", json={"which": "after"})   # 빈 쪽으로
    assert back.status_code == 200 and back.json()["status"] == "unlabeled" and n_boxes(store, empty) == 0


def test_two_unlabels_in_the_same_second_are_separate_batches(client, store, add_image, monkeypatch):
    """같은 초에 같은 장수를 두 번 미라벨로 보내면(두 탭) 묶음 이름이 같아 변경 기록이 하나로 합치고, 하나를 되돌리면 다른 것까지
    되돌렸다(2026-12-09 Gemini 묶음 15 P3) — 다른 일괄 수정처럼 끝에 #xxxx 를 붙인다. 시각을 못 박아 같은 초를 만든다."""
    from datetime import datetime as real

    class Frozen(real):
        @classmethod
        def now(cls, tz=None):
            return real(2026, 12, 9, 12, 0, 0)

    monkeypatch.setattr("autolabel.server.datetime", Frozen)
    a = add_image("a.jpg", status="pending", boxes=[box()])
    b = add_image("b.jpg", status="pending", boxes=[box(), box(cx=0.2)])
    one = client.post("/api/bulk/unlabel", json={"ids": [a]}).json()["batch"]
    assert client.post("/api/history/batch/revert", json={"batch": one}).status_code == 200
    two = client.post("/api/bulk/unlabel", json={"ids": [a]}).json()["batch"]
    three = client.post("/api/bulk/unlabel", json={"ids": [b]}).json()["batch"]
    assert one != two and len({one, two, three}) == 3
    # 마지막 것만 되돌리면 그 장만 돌아온다 — a 는 미라벨 그대로
    assert client.post("/api/history/batch/revert", json={"batch": three}).status_code == 200
    assert status_of(store, b) == "pending" and n_boxes(store, b) == 2
    assert status_of(store, a) == "unlabeled" and n_boxes(store, a) == 0


def test_endpoint_gives_no_batch_when_no_box_was_removed(client, store, add_image):
    """박스가 없던 검수 대기 장은 이력 줄이 없어 되돌릴 묶음도 없다(2026-12-09 리뷰) — 전에는 그때도 batch 이름을 돌려줘 화면이
    '변경 기록에서 되돌리기' 를 안내했다(그 묶음은 기록에 없다). 박스가 있던 장이 하나라도 섞이면 준다."""
    empty = add_image("e.jpg", status="pending", boxes=[])
    r = client.post("/api/bulk/unlabel", json={"ids": [empty], "rev": rev_of(store, empty)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["done"] == [empty] and body["boxes"] == 0 and body["batch"] is None
    assert status_of(store, empty) == "unlabeled" and store.box_history(empty) == []
    assert not any(b["source"] == "bulk" for b in store.batches())
    empty2 = add_image("e2.jpg", status="pending", boxes=[])
    full = add_image("f.jpg", status="pending", boxes=[box()])
    body = client.post("/api/bulk/unlabel", json={"ids": [empty2, full]}).json()
    assert body["done"] == [empty2, full] and body["boxes"] == 1 and body["batch"]
    assert [b["batch"] for b in store.batches() if b["source"] == "bulk"] == [body["batch"]]


def test_endpoint_rev_conflict_is_409_and_writes_nothing(client, store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    seen = rev_of(store, a)
    store.set_boxes(a, [box(cx=0.3)])
    r = client.post("/api/bulk/unlabel", json={"ids": [a], "rev": seen})
    assert r.status_code == 409 and r.json()["conflict"] is True and r.json()["rev"] == rev_of(store, a)
    assert status_of(store, a) == "pending" and n_boxes(store, a) == 1


def test_endpoint_many_images_skip_what_is_not_pending(client, store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    b = add_image("b.jpg", status="approved", boxes=[box()])
    r = client.post("/api/bulk/unlabel", json={"ids": [a, b, a]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["done"] == [a] and body["skipped"] == {str(b): "approved"} and body["next_id"] is None
    assert status_of(store, b) == "approved" and n_boxes(store, b) == 1


def listed_revs(client, status: str = "pending") -> dict:
    return {im["id"]: im["rev"] for im in client.get("/api/images", params={"status": status}).json()["images"]}


def test_endpoint_many_images_with_a_stale_list_is_409_and_writes_nothing(client, store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    b = add_image("b.jpg", status="pending", boxes=[box()])
    revs = listed_revs(client)
    assert revs == {a: rev_of(store, a), b: rev_of(store, b)}                # 목록이 편집 버전을 싣는다
    store.set_boxes(b, [box(), box(cx=0.3, origin="human")])                  # 목록을 받은 뒤 다른 탭이 박스를 더했다
    r = client.post("/api/bulk/unlabel", json={"ids": [a, b], "revs": revs})
    assert r.status_code == 409 and r.json()["conflict"] is True and r.json()["stale"] == [b], r.text
    assert "1장" in r.json()["detail"]
    assert (status_of(store, a), n_boxes(store, a)) == ("pending", 1)          # 바뀌지 않은 장도 지우지 않았다
    assert (status_of(store, b), n_boxes(store, b)) == ("pending", 2)
    r = client.post("/api/bulk/unlabel", json={"ids": [a, b], "revs": listed_revs(client)})      # 목록을 새로 받은 뒤
    assert r.status_code == 200 and r.json()["done"] == [a, b] and r.json()["boxes"] == 3


def test_a_mask_template_batch_tells_the_versions_it_raised(client, store, add_image):
    """이미지 보기가 제가 넣은 템플릿을 '다른 탭이 바꿨다' 로 보지 않게, 바꾼 장의 [전, 뒤] 버전을 돌려준다(안 바뀐 장은 없다)."""
    a = add_image("a.jpg", status="pending", boxes=[box()], size=(100, 100))
    b = add_image("b.jpg", status="pending", boxes=[box()], size=(100, 100))
    store.set_masks(b, [MASK])
    before = listed_revs(client)
    got = store.apply_mask_template([a, b], [MASK], mode="add", batch="m1")
    assert got["changed"] == 1 and got["unchanged"] == 1
    assert got["revs"] == {a: [before[a], rev_of(store, a)]} and rev_of(store, a) != before[a]


def test_endpoint_rejects_bad_requests(client, store, add_image):
    a = add_image("a.jpg", status="pending", boxes=[box()])
    b = add_image("b.jpg", status="pending", boxes=[box()])
    assert client.post("/api/bulk/unlabel", json={"ids": []}).status_code == 400
    assert client.post("/api/bulk/unlabel", json={"ids": [a, b], "rev": 1}).status_code == 400
    assert client.post("/api/bulk/unlabel", json={"ids": [99999]}).status_code == 404
    assert status_of(store, a) == status_of(store, b) == "pending"
    plain = client.post("/api/bulk/unlabel", json={"ids": [a]})            # rev 없이 한 장 — 견주지 않는다
    assert plain.status_code == 200 and plain.json()["done"] == [a]


def test_reverting_leaves_a_history_row_even_on_an_emptied_image(store, add_image):
    """'미라벨로' 로 비운 장에 박스를 되살리는 되돌리기도 이력('취소: …')에 남는다 — 남지 않으면 변경 기록이 그 묶음을 되돌린
    것으로 그리지 않고(되돌리기 단추가 그대로) 그 장의 변경 내역에도 없다. 빈 이미지의 첫 저장은 그대로 남기지 않는다."""
    a = add_image("a.jpg", status="pending", boxes=[box(), box(cx=0.2)])
    store.unlabel_pending([a], batch="b1")
    assert store.revert_batch("b1") == (1, 0)
    hist = store.box_history(a)
    assert (hist[0]["source"], hist[0]["batch"], hist[0]["n_before"], hist[0]["n_after"]) == ("revert", "취소: b1", 0, 2)
    assert any(b["source"] == "revert" and b["batch"] == "취소: b1" for b in store.batches())
    fresh = add_image("f.jpg", status="unlabeled")
    store.set_boxes(fresh, [box()])
    assert store.history_count(fresh) == 0
