"""도구들의 가장자리 (2026-11-29, Gemini 리뷰 — 중간·낮음 항목).

- build_subset_dataset: --path-map 을 미리 보기와 같은 규칙(줄마다 처음 맞는 규칙 하나)으로 적용하고 rel 도 고친다 — 전에는 규칙마다
  UPDATE 를 차례로 돌려 앞 규칙이 바꾼 경로를 뒤 규칙이 또 바꿨다.
- domain_review.knn_vote: 장수가 k 이하여도 죽지 않는다(argpartition ValueError).
- store.set_work_batch(only_unbatched): 그사이 다른 배치에 든 이미지는 건드리지 않는다(tools/work_batch.py 의 --move 없는 묶기).
- merge_class: 보기만이면 실제 DB 를 Store 로 열지 않는다(열·표 더하기·경로 다시 찾기가 DB 를 바꿀 수 있다).
- label_qa·domain_review: DB 경로에 '#' 가 있어도 읽는다(URI 인코딩 — 전에는 그 뒤를 URI 조각으로 읽어 다른 파일을 열었다).
- probe_vram: --steps 1 은 0 나누기 대신 인자 오류.
- import_proposals·merge_class·auto_capture: 설정의 classes 가 이름 목록이 아니면(숫자·글자·이름 아닌 항목) 무엇이 틀렸는지 말하고
  멈춘다(`ingest.config_classes` — 2026-12-05 3988424 독립 검증 seed-6. 전에는 TypeError 로 죽거나 'abc' 를 한 글자씩 읽었다).
"""

from __future__ import annotations

import sqlite3
import sys

import numpy as np
import pytest

from autolabel.store import Store
from helpers import ROOT, box

sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "wsl"))


def test_path_map_rules_apply_once_like_the_preview():
    import build_subset_dataset as bsd

    rules = [("C:/a", "C:/b"), ("C:/b", "C:/c")]
    assert bsd.map_path("C:/a/x.jpg", rules) == "C:/b/x.jpg"            # 미리 보기 — 첫 규칙 하나만
    assert bsd.map_path("C:/b/y.jpg", rules) == "C:/c/y.jpg"


def test_knn_vote_survives_fewer_rows_than_k():
    import domain_review as dr

    rows = [{"domain": "cctv", "grp": "g1"}, {"domain": "drone", "grp": "g2"}]
    emb = np.eye(2, dtype=np.float32)
    v = dr.knn_vote(rows, emb, k=10)
    assert v.shape == (2, 3)


def test_only_unbatched_leaves_images_another_batch_took(store, add_image):
    i, j = add_image("a.jpg", status="pending"), add_image("b.jpg", status="pending")
    other, mine = store.create_work_batch("manual"), store.create_work_batch("manual")
    store.set_work_batch([j], other)                                         # 읽은 뒤 다른 쪽이 묶었다
    assert store.set_work_batch([i, j], mine, only_unbatched=True) == 1
    assert store.get_image(i)["work_batch"] == mine and store.get_image(j)["work_batch"] == other


def test_merge_class_dry_run_never_opens_the_real_db_for_writing(tmp_path, monkeypatch, capsys):
    import yaml

    import merge_class

    d = tmp_path / "data#1"
    db = d / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "van"])
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA user_version = 2")                               # 옛 DB — Store 로 열면 열을 더하고 번호를 올린다
    before = db.read_bytes()
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": ["car"]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg)])
    merge_class.main()
    from autolabel.store import schema_version

    assert schema_version(db) == 2                                           # 보기만 — 실제 DB 는 열지 않았다(번호 그대로)
    assert before


def test_merge_class_counts_boxes_whose_class_number_is_not_an_integer_apart(tmp_path, monkeypatch, capsys):
    """보기만 해도 '승인 박스 수' 를 찍다 names[2.5]·'car' < 정수 의 TypeError 로 멈췄다 — 앱 밖에서 클래스 번호에 정수가 아닌 값을
    쓴 박스(2026-12-05 5935117 독립 검증 x-1). 이제 그 박스는 한 칸('정수가 아닌 번호')에 모아 센다."""
    import yaml

    import merge_class

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "van"])
    s.ingest_batch([{"path": str(tmp_path / "img" / "a.jpg"), "source": "legacy", "width": 64, "height": 48,
                     "status": "approved", "boxes": [box(0), box(1)], "camera": None}])
    with s.connect() as con:
        for literal in ("2.5", "'car'", "x'01'"):
            con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) SELECT id, {literal}, 0.5, 0.5, 0.2, 0.2,"
                        " 'human' FROM images")
    assert merge_class.approved_counts(s, ["car", "van"]) == {"car": 1, "van": 1, "정수가 아닌 번호": 3}
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": ["car"]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg)])
    assert merge_class.main() == 0
    assert "'정수가 아닌 번호': 3" in capsys.readouterr().out


def _merge_db(tmp_path):
    """merge_class 시험 DB — car·truck·van, a(승인, van) · b(검수 대기, van + car) · c(승인, truck). 설정의 classes 는 van 을 뺀 것.
    (Store, 설정 파일, a, b, c)."""
    import yaml

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "truck", "van"])
    s.ingest_batch([{"path": str(tmp_path / "img" / f"{n}.jpg"), "source": "legacy", "width": 64, "height": 48, "status": st,
                     "boxes": bx, "camera": None}
                    for n, st, bx in (("a", "approved", [box(2)]), ("b", "pending", [box(2), box(0, cx=0.2)]),
                                      ("c", "approved", [box(1)]))])
    with s.connect() as con:
        a, b, c = (int(r[0]) for r in con.execute("SELECT id FROM images ORDER BY id"))
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": ["car", "truck"]}), encoding="utf-8")
    return s, cfg, a, b, c


def _merge_state(s, ids):
    from helpers import keys

    with s.connect() as con:
        hist = con.execute("SELECT COUNT(*) FROM box_history").fetchone()[0]
    return s.get_classes(), {i: keys(s.get_boxes(i)) for i in ids}, hist


@pytest.mark.parametrize("literal", ["2.5", "'car'", "x'01'"])
def test_merge_class_stops_before_the_backup_when_an_image_it_rewrites_has_an_odd_class_box(tmp_path, monkeypatch, capsys,
                                                                                            literal):
    """합칠 이미지(옮길 박스가 든 이미지 — 상태 무관, 합치기가 그 장의 박스를 모두 다시 쓴다)에 클래스 번호가 정수가 아닌 박스가 있으면,
    보기는 `[경고]`(박스 수·이미지 id·찾는 SQL)로 알리고 `--apply` 는 DB 를 뜨기 전에 합치지 않고 멈춘다(박스·클래스·이력 그대로, 사본
    없음). 다른 이미지의 그런 박스는 막지 않는다 — 합치기가 다시 쓰지 않으니 고친 뒤 합쳐도 그대로 남는다. 2026-12-05 0937f1a 독립 검증
    rv-docs-1 — 전에는 글자·BLOB 이 DB 를 뜬 뒤 `_box_key` 의 int() 에서 ValueError traceback 으로 죽어 합치기 전체가 되돌려지고 사본만
    남았으며, 2.5 는 그대로 다시 쓰고 합쳤다."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    with s.connect() as con:
        for i in (b, c):                                                     # b 는 합칠 이미지, c 는 아니다
            con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.7, 0.7, 0.1, 0.1,"
                        " 'human')", (i,))
    before = _merge_state(s, (a, b, c))

    apply = ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"]
    monkeypatch.setattr(sys, "argv", apply)
    with pytest.raises(SystemExit, match=rf"^합칠 이미지에 클래스 번호가 정수가 아닌 박스가 1개 있어 합치지 않습니다.*id: {b}\."
                                         r".*DB 사본도 뜨지 않았습니다\)$"):
        merge_class.main()
    assert _merge_state(s, (a, b, c)) == before
    assert not list(s.db_path.parent.glob("labeling.db.bak_merge_*"))

    monkeypatch.setattr(sys, "argv", apply[:-1])                             # 보기만 — 같은 것을 [경고] 로
    capsys.readouterr()
    assert merge_class.main() == 0
    out = capsys.readouterr().out
    assert "[경고] 합칠 이미지에 클래스 번호가 정수가 아닌 박스가 1개 있어 합치지 않습니다" in out and f"id: {b}." in out, out
    assert merge_class.ODD_CLASS_SQL in out and "지금 --apply 하면 DB 를 뜨기 전에 멈춥니다" in out

    with s.connect() as con:                                                 # b 의 그 박스만 고치면 합친다
        con.execute("DELETE FROM boxes WHERE image_id = ? AND typeof(cls) <> 'integer'", (b,))
    monkeypatch.setattr(sys, "argv", apply)
    assert merge_class.main() == 0
    assert s.get_classes() == ["car", "truck"]
    assert [x.cls for x in s.get_boxes(a)] == [0] and [x.cls for x in s.get_boxes(b)] == [0, 0]
    assert _merge_state(s, (c,))[1] == {c: before[1][c]}                      # c 의 그 박스는 막지도, 바뀌지도 않는다


@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_merge_class_rechecks_inside_its_write_transaction(tmp_path, monkeypatch, literal):
    """DB 를 뜨는 사이 앱 밖에서 합칠 이미지에 그런 박스를 쓰면, 쓰기 트랜잭션 안의 확인이 아무것도 쓰기 전에 되돌린다 — 박스·클래스·
    이력 그대로, 떠 둔 사본은 남는다(0937f1a 독립 검증 rv-docs-1. 2.5 는 전에 그대로 합쳐졌고 'car' 는 traceback 이었다). 틈은 사본
    뜨기 바로 앞의 '승인 박스 수' 셈에 끼운다."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    real = merge_class.approved_counts

    def then_odd(store, names):
        out = real(store, names)
        with s.connect() as con:
            con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.7, 0.7, 0.1, 0.1, 'human')",
                        (b,))
        return out

    monkeypatch.setattr(merge_class, "approved_counts", then_odd)
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"])
    with pytest.raises(RuntimeError, match=rf"정수가 아닌 박스가 1개 있어 합치지 않습니다.*id: {b}\..*그새 생겼습니다"):
        merge_class.main()
    classes, boxes, hist = _merge_state(s, (a, b, c))
    assert classes == ["car", "truck", "van"] and hist == 0
    assert [x[0] for x in boxes[a]] == [2] and [x[0] for x in boxes[b]][:2] == [2, 0]
    assert len(list(s.db_path.parent.glob("labeling.db.bak_merge_*"))) == 1


def test_merge_class_holds_the_write_lock_while_it_rechecks(tmp_path, monkeypatch):
    """트랜잭션 안의 확인은 쓰기 잠금을 쥔 채 돈다(BEGIN IMMEDIATE) — 확인과 첫 쓰기 사이에 다른 연결이 그런 박스를 끼워 넣지 못한다
    (0937f1a 독립 검증 rv-docs-1). 확인하는 순간 다른 연결의 쓰기가 'database is locked' 로 막히는지 본다."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    real = getattr(merge_class, "odd_boxes", None)     # 이 확인이 없던 코드에서는 아래 대역이 불리지 않아 seen 이 빈 채다
    seen: list[str] = []

    def watch(con, images):
        if con.in_transaction:                                               # 쓰기 트랜잭션 안의 두 번째 확인
            other = sqlite3.connect(s.db_path, timeout=0)
            try:
                other.execute("UPDATE images SET name = name WHERE id = ?", (c,))
                other.commit()
                seen.append("written")
            except sqlite3.OperationalError as exc:
                seen.append(str(exc))
            finally:
                other.close()
        return real(con, images)

    monkeypatch.setattr(merge_class, "odd_boxes", watch, raising=False)
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"])
    assert merge_class.main() == 0
    assert seen == ["database is locked"], seen
    assert s.get_classes() == ["car", "truck"]


def _mask_db(tmp_path):
    """mask_images 시험 DB — 진짜 그림 세 장(색을 달리), 장마다 car 박스 하나. (Store, 설정 파일, [id …])."""
    import yaml
    from PIL import Image

    from helpers import CLASSES

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(CLASSES)
    (tmp_path / "img").mkdir()
    for n, col in (("a", (200, 10, 10)), ("b", (10, 200, 10)), ("c", (10, 10, 200))):
        Image.new("RGB", (100, 60), col).save(tmp_path / "img" / f"{n}.jpg", quality=95)
    s.ingest_batch([{"path": str(tmp_path / "img" / f"{n}.jpg"), "source": "legacy", "width": 100, "height": 60,
                     "status": "approved", "boxes": [box(2)], "camera": None} for n in ("a", "b", "c")])
    with s.connect() as con:
        ids = [int(r[0]) for r in con.execute("SELECT id FROM images ORDER BY id")]
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": CLASSES}), encoding="utf-8")
    return s, cfg, ids


@pytest.mark.parametrize("literal", ["2.5", "'car'", "x'01'"])
def test_mask_images_skips_an_image_with_an_odd_class_box_and_masks_the_rest(tmp_path, monkeypatch, capsys, literal):
    """클래스 번호가 정수가 아닌 박스(앱 밖에서 쓴 2.5·'car'·BLOB)가 든 이미지에는 영역을 넣지 않고 건너뛴다 — 보기부터 `[경고]`(박스 수·
    이미지 id·찾는 SQL)로 알리고, `--apply` 는 다른 장에 넣고 1 로 끝난다. 2026-12-05 0937f1a 독립 검증 고침 리뷰 N1 — 전에는 set_masks 가
    그 장의 박스를 다시 견주다(_box_key 의 int()) 글자·BLOB 에서 DB 를 뜬 뒤 ValueError traceback 으로 멈춰, 앞 장만 넣고 뒤 장은 그대로
    남았다(2.5 는 멈추지 않았지만 그 박스도 어느 클래스도 가리키지 않아 같은 규칙으로 건너뛴다)."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    with s.connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.8, 0.8, 0.1, 0.1, 'human')",
                    (ids[1],))
    run = ["mask_images.py", "--config", str(cfg), "--ids", f"{ids[0]}-{ids[2]}", "--rect", "0,0,10,10"]
    monkeypatch.setattr(sys, "argv", run)                                    # 보기만
    assert mask_images.main() == 0
    out = capsys.readouterr().out
    assert f"{ids[1]} approved 건너뜀 — 클래스 번호가 정수가 아닌 박스 1개" in out and "\n2장 — " in out, out
    assert "[경고] 클래스 번호가 정수가 아닌 박스" in out and f"id: {ids[1]}." in out and mask_images.ODD_CLASS_SQL in out, out
    assert all(s.get_masks(i) == [] for i in ids)

    monkeypatch.setattr(sys, "argv", [*run, "--apply"])
    assert mask_images.main() == 1
    out = capsys.readouterr().out
    assert "넣음 2장" in out and f"클래스 번호가 정수가 아니라 건너뛴 것 [{ids[1]}]" in out, out
    assert [len(s.get_masks(i)) for i in ids] == [1, 0, 1]
    assert len(list(s.db_path.parent.glob("labeling.db.bak_mask_*"))) == 1


def test_mask_images_does_nothing_when_every_image_is_skipped(tmp_path, monkeypatch, capsys):
    """고른 장이 모두 그런 박스로 건너뛰어지면 `--apply` 는 DB 를 뜨지 않고 1 로 끝나고, `--preview` 는 그릴 장이 없다고 말한다(0937f1a 독립
    검증 고침 리뷰 N1 — 빈 목록으로 그리면 max() 에서 멈춘다)."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    with s.connect() as con:
        con.execute("UPDATE boxes SET cls = 'car' WHERE image_id = ?", (ids[0],))
    sheet = tmp_path / "sheet.jpg"
    monkeypatch.setattr(sys, "argv", ["mask_images.py", "--config", str(cfg), "--mask", f"{ids[0]}:0,0,10,10",
                                      "--preview", str(sheet), "--apply"])
    assert mask_images.main() == 1
    out = capsys.readouterr().out
    assert "넣을 이미지가 없다 — 아무것도 바꾸지 않았다(DB 도 뜨지 않았다)" in out and "그리지 않았다" in out, out
    assert not sheet.exists() and not list(s.db_path.parent.glob("labeling.db.bak_mask_*")) and s.get_masks(ids[0]) == []


def test_mask_images_passes_over_a_box_written_after_its_check(tmp_path, monkeypatch, capsys):
    """확인한 뒤(DB 를 뜨는 사이 등)에 그런 박스를 쓰면 편집 버전(rev)이 올라 set_masks 가 그 장을 '도는 사이 바뀐 것' 으로 건너뛴다 —
    traceback 으로 멈추지 않는다(0937f1a 독립 검증 고침 리뷰 N1 의 머리말이 기대는 것)."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    real = Store.set_masks

    def odd_first(self, image_id, masks, **kw):
        if image_id == ids[0]:
            with self.connect() as con:
                con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 'car', 0.8, 0.8, 0.1, 0.1, 'human')",
                            (image_id,))
        return real(self, image_id, masks, **kw)

    monkeypatch.setattr(Store, "set_masks", odd_first)
    monkeypatch.setattr(sys, "argv", ["mask_images.py", "--config", str(cfg), "--ids", f"{ids[0]}-{ids[2]}", "--rect",
                                      "0,0,10,10", "--apply"])
    assert mask_images.main() == 0
    out = capsys.readouterr().out
    assert "넣음 2장" in out and f"도는 사이 바뀌어 건너뛴 것 [{ids[0]}]" in out, out
    assert [len(s.get_masks(i)) for i in ids] == [0, 1, 1]


def test_label_qa_reads_a_db_whose_path_has_a_hash(tmp_path):
    import label_qa

    db = tmp_path / "a#b" / "labeling.db"           # Windows 는 폴더 이름에 ? 를 못 쓴다
    s = Store(db)
    s.set_classes(["car"])
    classes, images, gt, masks = label_qa.load_db(db)
    assert classes == ["car"] and images == []


def test_other_tools_read_a_db_whose_path_has_a_hash(tmp_path):
    """test_baseline·legacy_groups 도 경로의 '#' 에서 읽기 전용이 풀리지 않는다 (2026-12-01) — `file:{as_posix()}` 로 이어 붙이던 때는 '#'
    뒤가 URI 조각으로 잘려 `mode=ro` 가 빠지고, 잘린 이름(`a`)의 빈 DB 를 새로 만들어 열었다(embed_overlap 에서 찾은 것과 같은 버그)."""
    import legacy_groups
    import test_baseline

    from autolabel.config import Config

    db = tmp_path / "a#b" / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "bus"])
    raw = db.read_bytes()
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    assert test_baseline.class_names(cfg) == ["car", "bus"]
    assert legacy_groups.load_rows(cfg, "1=1") == []
    assert not (tmp_path / "a").exists() and db.read_bytes() == raw


def test_no_tool_builds_a_sqlite_uri_by_pasting_a_path():
    """sqlite 주소를 경로 글자로 이어 붙이지 않는다(`as_uri()` 나 `quote` 로) — 위 테스트가 못 부르는 곳(label_qa_claude 의 build_items 등)까지
    글자로 본다. 주석·문서 글은 빼지 않으니 그 꼴을 예로 적지도 말 것. `runs/max_det_1203` 은 테스트(test_max_det_scripts)가 돌리는
    스크립트라 함께 본다(2026-12-04 리뷰 — tile_vs_plain.py 에 그 꼴이 둘 남아 있었다)."""
    import re

    bad = re.compile(r"""sqlite3\.connect\(\s*f["']file:\{""")
    hits = [f"{p.relative_to(ROOT)}:{i}" for d in ("tools", "src/autolabel", "wsl", "runs/max_det_1203")
            for p in sorted((ROOT / d).rglob("*.py"))
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if bad.search(line)]
    assert hits == []


def _split_cfg(tmp_path):
    from autolabel.config import Config

    db = tmp_path / "data" / "labeling.db"
    Store(db).set_classes(["car"])
    return Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")


def test_build_split_clears_only_folders_it_made(tmp_path, monkeypatch):
    """test_baseline·test_tiles 의 결과 폴더는 없거나 빈 폴더, 기본 자리(runs/test_baseline·runs/test_tiles 의 **아래**), 이 도구의 표식이 있는
    폴더만 비운다 (2026-12-01) — 전에는 있으면 통째로 지워, `--out` 에 다른 폴더를 잘못 주면 그 폴더가 사라졌다. 기본 자리는 임시
    폴더로 갈아 둔다(저장소의 runs/ 를 건드리지 않게)."""
    import test_baseline as tb

    own = tmp_path / "runs_tb"
    monkeypatch.setattr(tb, "OWN_ROOTS", (str(own),))
    cfg = _split_cfg(tmp_path)
    foreign = tmp_path / "mine"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("남의 것", encoding="utf-8")
    other_mark = tmp_path / "other"
    other_mark.mkdir()
    (other_mark / tb.SPLIT_MARK).write_text('{"tool": "something else"}', encoding="utf-8")
    own.mkdir()
    (own / "history.jsonl").write_text("{}\n", encoding="utf-8")         # 기본 자리 그 자체(기록이 있다)
    for out in (foreign, other_mark, own):
        before = sorted(p.name for p in out.iterdir())
        with pytest.raises(SystemExit, match="비우지 않습니다"):
            tb.build_split(cfg, "test", out)
        assert sorted(p.name for p in out.iterdir()) == before, out
    # 비우는 것: 없는 폴더 · 빈 폴더 · 기본 자리 아래 · 표식이 있는 폴더(앞에서 이 도구가 만든 것)
    made = tmp_path / "made"
    assert tb.build_split(cfg, "test", made) == [] and (made / tb.SPLIT_MARK).is_file()
    (made / "stale.txt").write_text("x", encoding="utf-8")
    tb.build_split(cfg, "test", made)
    assert not (made / "stale.txt").exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    tb.build_split(cfg, "test", empty)
    below = own / "20261201_best_test"
    below.mkdir()
    (below / "old.txt").write_text("x", encoding="utf-8")                # 이 기능 전에 만든 기본 자리 폴더(표식 없음)
    tb.build_split(cfg, "test", below)
    assert not (below / "old.txt").exists() and (own / "history.jsonl").is_file()


@pytest.mark.parametrize("split", ["test", "val"])
@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_build_split_stops_before_clearing_when_a_box_class_number_is_not_an_integer(tmp_path, monkeypatch, literal, split):
    """test 세트도 학습 세트와 같다 — 앱 밖에서 클래스 번호에 정수가 아닌 값을 쓴 박스를, 전에는 결과 폴더를 비운 뒤 2.5 는 test
    라벨에 '2.5 …' 줄로 그대로 쓰고, 글자는 도중의 TypeError 로 반쯤 쓴 폴더를 남겼다(2026-12-05 5935117 독립 검증 x-1). 이제
    비우기 전에 그 이미지 id 와 찾는 SQL 을 말하고 멈춘다. 글은 만드는 분할 그대로다 — --split val 이면 'val 세트'(0937f1a 독립 재검증을
    고친 뒤의 리뷰: 늘 'test 세트' 라고 했다)."""
    from PIL import Image

    import test_baseline as tb

    monkeypatch.setattr(tb, "OWN_ROOTS", (str(tmp_path / "runs_tb"),))
    cfg = _split_cfg(tmp_path)
    s = Store(cfg.db)
    img = tmp_path / "img" / "a.jpg"
    img.parent.mkdir(parents=True)
    Image.new("RGB", (64, 48), (30, 160, 90)).save(img, quality=90)
    s.ingest_batch([{"path": str(img), "source": "legacy", "width": 64, "height": 48, "status": "approved",
                     "boxes": [box(0)], "camera": None}])
    with s.connect() as con:
        i = int(con.execute("SELECT id FROM images").fetchone()[0])
    s.set_splits([(i, split)])
    out = tmp_path / "made"
    assert len(tb.build_split(cfg, split, out)) == 1                       # 지난번 결과 — 이 도구의 표식이 있다
    before = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    with s.connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.5, 0.5, 0.2, 0.2, 'human')", (i,))
    with pytest.raises(SystemExit, match=rf"\[중단\] 클래스 번호가 정수가 아닌 박스가 1개 있어 {split} 세트를 만들지 않고 멈췄습니다.*id: {i}\."):
        tb.build_split(cfg, split, out)
    assert {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()} == before


def test_probe_vram_needs_two_steps(monkeypatch):
    import probe_vram

    monkeypatch.setattr(sys, "argv", ["probe_vram.py", "--steps", "1"])
    with pytest.raises(SystemExit):
        probe_vram.parse_args()


# ----------------------------------------------------------------- 3988424 독립 검증 (2026-12-05) — 설정의 classes 를 읽는 도구


@pytest.mark.parametrize("bad", ["abc", {}, 5, ["responder", None]])
def test_import_proposals_stops_when_the_config_classes_is_not_a_name_list(cfg, tmp_path, capsys, bad):
    """import_proposals 는 새 두 클래스(responder·cone)의 번호를 config.yaml 과 DB 에서 견준다 — 설정의 classes 를 그대로 list() 해 숫자면
    TypeError 로 죽었고, 'abc'·{} 면 견줄 이름이 없어 견주기를 말없이 건너뛰고 --apply 때 두 클래스를 붙였으며, 이름 아닌 항목이 섞인
    목록이면 붙인 뒤에야 멈췄다(2026-12-05 3988424 독립 검증 seed-6). 이제 아무것도 붙이지 않고 멈춘다."""
    import import_proposals as ip
    from helpers import CLASSES

    s = Store(tmp_path / "eight" / "labeling.db")
    s.set_classes(CLASSES[:8])                                               # 두 클래스가 아직 없다 — --apply 면 붙였을 것
    cfg.raw["classes"] = bad
    assert ip.class_index(cfg, s, write=True) is None
    assert "[멈춤] 설정 파일(config.yaml)의 classes" in capsys.readouterr().out
    assert s.get_classes() == CLASSES[:8]


def test_import_proposals_asks_before_the_new_classes_take_boxes_past_the_list(cfg, store, add_image, capsys, monkeypatch):
    """두 클래스(responder·cone)를 붙일 번호(8·9)를 이미 쓰는 박스(목록 밖 번호 — 앱 밖에서 쓴 줄·이름을 잃은 클래스)가 있으면 — 전에는
    store.add_class 의 기본으로 그 박스를 묻지 않고 새 클래스에 넘겼다(2026-12-05 0937f1a 독립 재검증 ce-1). 이제 보기만이 번호별 수·이미지
    id 와 붙일 플래그를 찍고(끝 줄도 '--apply --adopt-boxes … 때 붙인다' — 고친 뒤의 리뷰: 처음에는 플래그를 붙이라고 한 바로 뒤에 '--apply
    때 붙인다' 라고 했다), --apply 는 그 수를 --adopt-boxes 로 그대로 붙였을 때만 붙인다 — 없거나 다르면 DB 를 뜨기도 전에 멈춘다.
    붙이는 쓰기도 번호마다 그 수를 실어, 붙이는 사이 박스가 바뀌면 거기서 멈춘다."""
    import argparse
    from types import SimpleNamespace

    import import_proposals as ip
    from helpers import CLASSES

    store.set_classes(CLASSES[:8], drop_extra=True)                          # 두 클래스가 아직 없다
    cfg.raw["classes"] = list(CLASSES)
    a = add_image("a.jpg", boxes=[box(8), box(8)])
    b = add_image("b.jpg", boxes=[box(9)])
    assert ip.class_index(cfg, store, write=False) is not None               # 보기만 — 알리고 넘어간다
    out = capsys.readouterr().out
    assert ("[알림] 붙일 클래스의 번호를 이미 쓰는 박스가 3개 있다(번호 8 → 'responder' 2개 · 번호 9 → 'cone' 1개" in out
            and f"이미지 2장의 id: {a}, {b}" in out and "--adopt-boxes 8=2,9=1" in out), out
    assert "DB 클래스에 아직 없음: responder, cone — --apply --adopt-boxes 8=2,9=1 때 붙인다" in out, out   # --apply 만으로는 멈춘다
    assert ip.class_index(cfg, store, write=False, adopt={8: 2, 9: 1}) is not None   # 그 수를 붙인 보기만 — --apply 만 더하면 된다
    out = capsys.readouterr().out
    assert "--adopt-boxes 8=2,9=1 — 그 박스를 새 클래스 박스로 두고 붙인다" in out and "cone — --apply 때 붙인다" in out, out
    run = SimpleNamespace(proposals=cfg.db.parent / "owl.jsonl", min_responder=0.3, min_cone=0.4, show=0, apply=True,
                          adopt_boxes=None)
    for adopt, why in ((None, "없어"), ({8: 1, 9: 1}, "지금 센 수(8=2,9=1)와 달라")):
        run.adopt_boxes = adopt
        assert ip.cmd_apply(cfg, store, run) == 2                            # 후보 파일을 읽기도 전에 — 그 파일은 없다
        assert f"[멈춤] --adopt-boxes 가 {why} 아무것도 쓰지 않았다" in capsys.readouterr().out
        assert ip.class_index(cfg, store, write=True, adopt=adopt) is None
        assert store.get_classes() == CLASSES[:8] and not list(cfg.db.parent.glob("*.bak_owl_*"))   # DB 를 뜨지도 않았다
    capsys.readouterr()
    real = Store.add_class

    def add_after_a_scan(self, name, **kw):
        if name == "cone":
            add_image("late.jpg", boxes=[box(9)])                            # 붙이는 사이 폴더 스캔이 9 번 박스를 넣었다
        return real(self, name, **kw)

    monkeypatch.setattr(Store, "add_class", add_after_a_scan)
    assert ip.class_index(cfg, store, write=True, adopt={8: 2, 9: 1}) is None
    assert "[멈춤] 붙이는 사이 새 번호를 쓰는 박스가 바뀌었다" in capsys.readouterr().out
    assert store.get_classes() == [*CLASSES[:8], "responder"]                # responder 만 붙었다(8 번 두 개는 본 그대로)
    monkeypatch.setattr(Store, "add_class", real)
    assert ip.class_index(cfg, store, write=True, adopt={9: 2}) == {n: i for i, n in enumerate(CLASSES)}
    assert store.get_classes() == CLASSES and [x.cls for x in store.get_boxes(b)] == [9]
    assert ip.adopt_arg("8=2, 9=1") == {8: 2, 9: 1}
    with pytest.raises(argparse.ArgumentTypeError):
        ip.adopt_arg("8:2")


def test_import_proposals_stops_when_a_box_lands_on_a_number_that_had_none(cfg, store, add_image, capsys, monkeypatch):
    """보기만 때는 responder 의 번호(8)에만 박스가 있고 cone 의 번호(9)는 비어 있었는데, 두 클래스를 붙이는 사이 폴더 스캔이 9 번 박스를
    넣었다 — 확인한 수가 없는 번호는 False 로 붙여(같은 트랜잭션이 하나라도 있으면 막는다) 그 박스를 cone 에 말없이 넘기지 않는다.
    2026-12-05 0937f1a 독립 재검증 ce-1 을 고친 뒤의 리뷰: 이 갈래를 지키는 테스트가 없어 그 번호를 True 로 붙이는(묻지 않고 넘기는)
    돌연변이가 살아남았다 — 위 테스트의 경합은 이미 박스가 있던 번호에서만 났다."""
    import import_proposals as ip
    from helpers import CLASSES

    store.set_classes(CLASSES[:8], drop_extra=True)                          # 두 클래스가 아직 없다
    cfg.raw["classes"] = list(CLASSES)
    add_image("a.jpg", boxes=[box(8), box(8)])
    real = Store.add_class

    def add_after_a_scan(self, name, **kw):
        if name == "cone":
            add_image("late.jpg", boxes=[box(9)])                            # 붙이는 사이 폴더 스캔이 9 번 박스를 넣었다
        return real(self, name, **kw)

    monkeypatch.setattr(Store, "add_class", add_after_a_scan)
    assert ip.class_index(cfg, store, write=True, adopt={8: 2}) is None
    out = capsys.readouterr().out
    assert "[멈춤] 붙이는 사이 새 번호를 쓰는 박스가 바뀌었다" in out and "붙인 것: responder" in out, out
    assert store.get_classes() == [*CLASSES[:8], "responder"]                # cone 은 붙이지 않았다 — 9 번 박스는 목록 밖 그대로


def test_import_proposals_stops_when_the_db_spells_a_new_class_another_way(cfg, store, capsys, monkeypatch):
    """DB 에 붙일 클래스와 대소문자·앞뒤 빈칸만 다른 이름(화면에서 더한 'Responder')이 있으면 — 전에는 글자 그대로 찾아 그 옆에 'responder'
    를 붙였다(같은 이름으로 읽히는 두 클래스 — 모델 예측·시드가 그 이름의 박스를 뒤의 번호로 보낸다). 이제 보기만·--apply 둘 다 아무것도
    붙이지 않고 멈추고, --apply 는 DB 를 뜨지도 않는다. 확인 뒤 다른 프로세스가 'Cone' 을 더하면 붙이는 쓰기의 store.add_class 가
    ClassNameClash 로 막고 거기서 멈춘다(2026-12-05 0937f1a 독립 재검증 cc-2 를 고친 뒤 — store.add_class 가 글자 그대로 견주었다)."""
    from types import SimpleNamespace

    import import_proposals as ip
    from helpers import CLASSES

    store.set_classes(CLASSES[:8], drop_extra=True)
    store.add_class("Responder")                                             # 검수 화면에서 'Responder' 로 더했다
    for write in (False, True):
        assert ip.class_index(cfg, store, write=write) is None
        out = capsys.readouterr().out
        assert "[멈춤] DB 에 붙일 클래스와 대소문자·앞뒤 빈칸만 다른 이름이 있다(번호 8 'Responder' ↔ 'responder')" in out, out
        assert store.get_classes() == [*CLASSES[:8], "Responder"]
    run = SimpleNamespace(proposals=cfg.db.parent / "owl.jsonl", min_responder=0.3, min_cone=0.4, show=0, apply=True,
                          adopt_boxes=None)
    assert ip.cmd_apply(cfg, store, run) == 2                                # 후보 파일을 읽기도 전에 — 그 파일은 없다
    assert "[멈춤] DB 에 붙일 클래스와" in capsys.readouterr().out
    assert store.get_classes() == [*CLASSES[:8], "Responder"] and not list(cfg.db.parent.glob("*.bak_owl_*"))

    store.set_classes(CLASSES[:8], drop_extra=True)                          # 이제 확인은 지나간다
    real = Store.add_class

    def another_way_first(self, name, **kw):
        if name == "cone":
            real(self, "Cone")                                               # 붙이는 사이 검수 화면이 'Cone' 을 더했다
        return real(self, name, **kw)

    monkeypatch.setattr(Store, "add_class", another_way_first)
    assert ip.class_index(cfg, store, write=True) is None
    out = capsys.readouterr().out
    assert "[멈춤] 붙이는 사이 같은 이름으로 읽히는 클래스가 생겼다" in out and "번호 9 의 'Cone'" in out and "붙인 것: responder" in out, out
    assert store.get_classes() == [*CLASSES[:8], "responder", "Cone"]         # 'cone' 은 붙이지 않았다


@pytest.mark.parametrize("literal", ["2.5", "'car'", "x'01'"])
def test_import_proposals_skips_an_image_with_an_odd_class_box_and_applies_the_rest(cfg, store, add_image, capsys, literal):
    """바꿀 이미지에 클래스 번호가 정수가 아닌 박스(앱 밖에서 쓴 2.5·'car'·BLOB)가 있으면 그 장은 건너뛰고(박스·상태 그대로) 다른 장은
    넣는다 — 보기에서부터 `[경고]`(박스 수·이미지 id·찾는 SQL)로 알리고, --apply 는 1 로 끝나며, 모두 건너뛰면 DB 를 뜨지도 않는다
    (crop_images·mask_images 와 같은 규칙). 2026-12-05 0937f1a 독립 검증 고침 리뷰 N1 — 전에는 DB 를 뜬 뒤 그 장의 박스 저장
    (Box.is_valid 의 cls >= 0)이 글자·BLOB 에서 TypeError 로 멈춰 앞 장만 넣고 뒤 장은 그대로 남았고, 2.5 는 어느 클래스도 가리키지
    않는 채 그대로 붙였다."""
    import json
    from types import SimpleNamespace

    import import_proposals as ip

    good = add_image("good.jpg", status="pending", boxes=[box(1)])
    bad = add_image("bad.jpg", status="approved", boxes=[box(1), box(1, cx=0.2)])
    with store.connect() as con:
        con.execute(f"UPDATE boxes SET cls = {literal} WHERE image_id = ? AND cx < 0.3", (bad,))

    def rows(i):
        with store.connect() as con:
            return [tuple(r) for r in con.execute("SELECT cls, cx, cy, w, h, conf, origin FROM boxes WHERE image_id=? ORDER BY id", (i,))]

    bad_rows = rows(bad)
    owl = cfg.db.parent / "owl.jsonl"
    cone = {"label": "traffic cone", "score": 0.9, "xyxy": [70, 70, 90, 90]}  # 두 장 모두 박스와 겹치지 않는 자리 — cone 을 더할 것
    owl.write_text("".join(json.dumps({"id": i, "w": 100, "h": 100, "boxes": [cone]}) + "\n" for i in (good, bad)),
                   encoding="utf-8")
    run = SimpleNamespace(proposals=owl, min_responder=0.3, min_cone=0.4, show=5, apply=False, adopt_boxes=None)
    assert ip.cmd_apply(cfg, store, run) == 0                                # 보기만
    out = capsys.readouterr().out
    assert f"id {bad:>6} approved 건너뜀 — 클래스 번호가 정수가 아닌 박스 1개" in out and "바뀔 이미지 1장" in out, out
    assert ("[경고] 클래스 번호가 정수가 아닌 박스(앱 밖(sqlite3 등)에서 쓴 줄 — 1개)가 든 이미지 1장은 바꾸지 않고 건너뜁니다" in out
            and f"id: {bad}." in out and ip.ODD_CLASS_SQL in out), out

    run.apply = True
    assert ip.cmd_apply(cfg, store, run) == 1
    out = capsys.readouterr().out
    assert "넣었다: 1장" in out and f"클래스 번호가 정수가 아니라 건너뛴 것 [{bad}]" in out, out
    assert [b.cls for b in store.get_boxes(good)] == [1, 9]                  # 다른 장에는 cone 을 넣었다
    assert rows(bad) == bad_rows and store.get_image(bad)["status"] == "approved"   # 건너뛴 장은 박스·상태 그대로
    baks = list(cfg.db.parent.glob("*.bak_owl_*"))
    assert len(baks) == 1

    assert ip.cmd_apply(cfg, store, run) == 1                                # 다시 — good 은 이미 cone 이 있어 건너뛸 장만 남았다
    out = capsys.readouterr().out
    assert "넣을 이미지가 없다 — 아무것도 바꾸지 않았다(DB 도 뜨지 않았다)" in out, out
    assert list(cfg.db.parent.glob("*.bak_owl_*")) == baks and rows(bad) == bad_rows


@pytest.mark.parametrize("bad", [5, True, ["car", None]])
def test_merge_class_stops_when_the_config_classes_is_not_a_name_list(tmp_path, monkeypatch, bad):
    """merge_class 는 config.yaml 의 classes 에서 합칠 클래스를 먼저 뺐는지 본다 — 그대로 list() 해 숫자·참이면 TypeError 로 죽었다
    (2026-12-05 3988424 독립 검증 seed-6). 이제 무엇이 틀렸는지와 고칠 것을 말하고 멈춘다."""
    import yaml

    import merge_class

    db = tmp_path / "d" / "labeling.db"
    Store(db).set_classes(["car", "van"])
    c = tmp_path / "c.yaml"
    c.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": bad}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(c)])
    with pytest.raises(SystemExit, match=r"^설정 파일\(c.yaml\)의 classes .*고친 뒤\(classes 를 \['car'\] 로\) 다시 돌리세요"):
        merge_class.main()


def test_auto_capture_stops_when_the_config_classes_is_not_a_name_list(tmp_path, monkeypatch, capsys):
    """auto_capture 는 DB 에 클래스가 아직 없으면(첫 스캔 전) 설정의 classes 를 쓴다 — 그대로 돌아 숫자면 TypeError 로 죽었고 'abc' 면
    'a'·'b'·'c' 를 클래스로 읽었다(2026-12-05 3988424 독립 검증 seed-6). 이제 무엇이 틀렸는지 말하고 1 로 끝난다. 서버는 대역이다."""
    import yaml

    import auto_capture as ac

    monkeypatch.setattr(ac.Server, "connect", lambda self, project: None)          # --config 로 하나만 띄운 서버
    monkeypatch.setattr(ac.Server, "api", lambda self, method, path, body=None, **kw: {"classes": [], "class_boxes": []})
    c = tmp_path / "c.yaml"
    for bad in (5, "abc", ["car", None]):
        c.write_text(yaml.safe_dump({"classes": bad}), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["auto_capture.py", str(tmp_path / "videos"), "--config", str(c)])
        assert ac.main() == 1, bad
        out = capsys.readouterr().out
        assert "설정 파일(c.yaml)의 classes" in out and "DB 에 클래스가 아직 없어 설정의 classes 를 쓰려 했습니다" in out, out


def freeze_store_clock(monkeypatch) -> str:
    """같은 초에 두 번 돌린 것처럼 — store 의 시각(사본 이름 `free_backup_path` 도 이것을 읽는다)을 한 초로 묶는다. 묶은 시각 글자."""
    from datetime import datetime

    import autolabel.store as st

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, 1, 2, 3, tzinfo=tz)

    monkeypatch.setattr(st, "datetime", Frozen)
    return "20261206_010203"


def test_free_backup_path_never_names_an_existing_backup(tmp_path, monkeypatch):
    """같은 초에 두 번 뜨면 둘째는 `_2` 를 붙인다 — 뜨는 중의 `.tmp` 가 있는 이름도 피한다(2026-12-06 ef1a63c 재검증 D: 전에는 시각만으로
    지어 같은 초의 둘째 실행이 첫 실행 전 사본을 덮었다)."""
    import autolabel.store as st

    freeze_store_clock(monkeypatch)
    db = tmp_path / "labeling.db"
    first = st.free_backup_path(db, "mask")
    assert first.name == "labeling.db.bak_mask_20261206_010203"
    first.write_bytes(b"1")
    second = st.free_backup_path(db, "mask")
    assert second.name == "labeling.db.bak_mask_20261206_010203_2"
    (tmp_path / (second.name + ".tmp")).write_bytes(b"")
    assert st.free_backup_path(db, "mask").name == "labeling.db.bak_mask_20261206_010203_3"


def test_mask_images_twice_in_one_second_keeps_both_backups(tmp_path, monkeypatch, capsys):
    """같은 초에 mask_images --apply 를 두 번(이미지 1, 이미지 2) 돌리면 둘째가 첫 실행 전 사본을 덮어, 남은 사본에 첫 영역이 이미
    들어 있었다(2026-12-06 ef1a63c 재검증 D). 이제 사본이 둘이고 첫 사본에는 영역이 없다."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    stamp = freeze_store_clock(monkeypatch)
    for i in ids[:2]:
        monkeypatch.setattr(sys, "argv", ["mask_images.py", "--config", str(cfg), "--mask", f"{i}:0,0,10,10", "--apply"])
        assert mask_images.main() == 0
    baks = sorted(p.name for p in s.db_path.parent.glob("labeling.db.bak_mask_*"))
    assert baks == [f"labeling.db.bak_mask_{stamp}", f"labeling.db.bak_mask_{stamp}_2"], baks
    first = Store(s.db_path.parent / baks[0])
    assert [len(first.get_masks(i)) for i in ids] == [0, 0, 0]               # 첫 실행 전 그대로


def test_merge_class_stops_before_the_backup_on_a_box_without_an_image_row(tmp_path, monkeypatch, capsys):
    """앱 밖에서 이미지 행만 지워 src 박스가 이미지 없이 남으면 합치기가 그 박스를 못 옮긴다 — 전에는 보기는 아무 말이 없고, --apply 가
    DB 를 뜬 뒤 'van 박스가 1개 남아 되돌렸습니다' 로 멈춰 쓸모없는 사본만 남겼다(2026-12-06 ef1a63c 재검증 B). 이제 보기가 그 박스
    id 로 `[경고]` 하고 --apply 는 뜨기 전에 멈춘다."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    with sqlite3.connect(s.db_path) as con:                                  # foreign_keys 꺼진 sqlite3 — 앱 밖
        con.execute("DELETE FROM images WHERE id = ?", (b,))
        orphan = con.execute("SELECT id FROM boxes WHERE image_id = ? AND cls = 2", (b,)).fetchone()[0]
    con.close()
    before = s.get_classes()
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg)])
    assert merge_class.main() == 0
    out = capsys.readouterr().out
    assert f"[경고] 이미지 행이 없는 van 박스 1개(박스 id {orphan} " in out and "DB 를 뜨기 전에 멈춥니다" in out, out
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"])
    with pytest.raises(SystemExit, match=rf"박스 id {orphan} .*DB 사본도 뜨지 않았습니다\)$"):
        merge_class.main()
    assert s.get_classes() == before and [x.cls for x in s.get_boxes(a)] == [2]
    assert not list(s.db_path.parent.glob("labeling.db.bak_merge_*"))


def test_merge_class_does_not_count_a_negative_class_number_as_the_last_class(tmp_path):
    """승인 박스 수가 앱 밖에서 쓴 -1 을 names[-1] 로 읽어 맨 끝 클래스(van)로 셌다(2026-12-06 ef1a63c 재검증 C)."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    with s.connect() as con:
        con.execute("UPDATE boxes SET cls = -1 WHERE image_id = ?", (c,))       # c 는 승인 — truck 이던 박스
    assert merge_class.approved_counts(s, ["car", "truck", "van"]) == {"van": 1, "cls_-1": 1}
