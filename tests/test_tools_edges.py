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

import re
import sqlite3
import sys

import numpy as np
from pathlib import Path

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


def test_mask_images_passes_over_a_box_written_after_its_check(tmp_path, monkeypatch, capsys):
    """확인한 뒤(DB 를 뜨는 사이 등)에 그 장의 박스가 바뀌면 편집 버전(rev)이 올라 set_masks 가 그 장을 '도는 사이 바뀐 것' 으로
    건너뛰고 나머지는 넣는다."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    real = Store.set_masks

    def edit_first(self, image_id, masks, **kw):
        if image_id == ids[0]:
            with self.connect() as con:
                con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 1, 0.8, 0.8, 0.1, 0.1, 'human')",
                            (image_id,))
        return real(self, image_id, masks, **kw)

    monkeypatch.setattr(Store, "set_masks", edit_first)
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
    """test_baseline 도 경로의 '#' 에서 읽기 전용이 풀리지 않는다 (2026-12-01) — `file:{as_posix()}` 로 이어 붙이던 때는 '#'
    뒤가 URI 조각으로 잘려 `mode=ro` 가 빠지고, 잘린 이름(`a`)의 빈 DB 를 새로 만들어 열었다(embed_overlap 에서 찾은 것과 같은 버그)."""
    import test_baseline

    from autolabel.config import Config

    db = tmp_path / "a#b" / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "bus"])
    raw = db.read_bytes()
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    assert test_baseline.class_names(cfg) == ["car", "bus"]
    assert not (tmp_path / "a").exists() and db.read_bytes() == raw


def test_baseline_domain_keys_become_plain_file_names():
    """test_baseline 의 카메라·형태·설치 도메인(`cam:<키>`·`kind:dataset`)은 ':' 를 빼고 파일·폴더 이름에 쓴다 (2026-12-06) — 그대로
    쓰던 때 Windows 에서 `--domain kind:dataset` 이 목록·yaml 을 NTFS 대체 스트림으로 조용히 쓰고 결과 폴더를 만들다 멈췄다
    (`--domains` 도 첫 `cam:` 에서). 이름이 서로 겹치지 않는지도 본다."""
    import test_baseline as tb

    keys = list(tb.DOMAINS) + ["cam:ah-0001", "cam:vid-05", "kind:dataset", "kind:cctv", "mount:pole"]
    names = [tb.file_key(k) for k in keys]
    assert all(re.fullmatch(r"[\w.-]+", n) for n in names), names
    assert len(set(names)) == len(keys)
    assert tb.file_key("all") == "all" and tb.file_key("kind:dataset") == "kind_dataset"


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


def test_baseline_with_a_given_dataset_measures_the_split_it_records(tmp_path, monkeypatch):
    """`--data` 로 받은 yaml 은 `--split` 의 분할을 잰다 (2026-12-09, Gemini 리뷰 묶음 15) — 전에는 늘 val 을 재고 기록에는 기본값
    test 로 남겨, 학습 세트의 data.yaml 을 주면 val 점수가 test 기록으로 쌓였다. 그 yaml 에 없는 분할이면 재기 전에 멈춘다.
    모델은 올리지 않는다(가짜 YOLO 가 받은 분할만 적는다)."""
    import json
    import types

    import yaml

    import test_baseline as tb

    cfg = _split_cfg(tmp_path)
    conf = tmp_path / "conf.yaml"
    conf.write_text(yaml.safe_dump({"data": {"db": str(cfg.db)}}), encoding="utf-8")
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"weights")
    data = tmp_path / "set" / "data.yaml"
    data.parent.mkdir()
    spec = {"path": str(data.parent), "train": "images/train", "val": "images/val", "test": "images/test",
            "names": {0: "car"}}
    data.write_text(yaml.safe_dump(spec), encoding="utf-8")
    asked: list = []

    class Res:
        box = types.SimpleNamespace(map=0.5, map50=0.6, mp=0.7, mr=0.8)
        ap_class_index: list = []

    class YOLO:
        names = {0: "car"}

        def __init__(self, w):
            pass

        def val(self, **kw):
            asked.append(kw["split"])
            return Res()

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=YOLO))
    monkeypatch.setattr(tb, "ignore_validator", lambda: None)
    monkeypatch.setattr(tb, "HISTORY", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(tb, "LOCAL_HISTORY", str(tmp_path / "history_local.jsonl"))   # 안 갈면 저장소의 runs/ 에 쓴다

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["test_baseline.py", "--config", str(conf), "--weights", str(weights),
                                          "--data", str(data), "--out", str(tmp_path / "out"), *extra])
        tb.main()

    run()
    run("--split", "val")
    assert asked == ["test", "val"]
    # `--data` 기록(`data:<yaml 이름>`)은 git 밖 기록으로 간다(Gemini 2차 리뷰, 12-19)
    assert not (tmp_path / "history.jsonl").exists()
    recs = [json.loads(ln) for ln in (tmp_path / "history_local.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["split"] for r in recs] == ["test", "val"]
    del spec["test"]
    data.write_text(yaml.safe_dump(spec), encoding="utf-8")
    with pytest.raises(SystemExit, match="'test' 분할이 없습니다"):
        run()
    assert asked == ["test", "val"]                                         # 재지 않았다


def _data_run(tmp_path, monkeypatch, db_classes):
    """`test_baseline --data` 를 가짜 YOLO 로 돌리는 준비 — (돌리기, 잰 분할 목록, 설정 파일). 모델 이름은 DB 와 같다."""
    import types

    import yaml

    import test_baseline as tb
    from autolabel.config import Config

    db = tmp_path / "data" / "labeling.db"
    Store(db).set_classes(list(db_classes))
    Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    conf = tmp_path / "conf.yaml"
    conf.write_text(yaml.safe_dump({"data": {"db": str(db)}}), encoding="utf-8")
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"weights")
    asked: list = []

    class Res:
        box = types.SimpleNamespace(map=0.5, map50=0.6, mp=0.7, mr=0.8)
        ap_class_index: list = []

    class YOLO:
        names = dict(enumerate(db_classes))

        def __init__(self, w):
            pass

        def val(self, **kw):
            asked.append(kw["data"])
            return Res()

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=YOLO))
    monkeypatch.setattr(tb, "ignore_validator", lambda: None)
    monkeypatch.setattr(tb, "HISTORY", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(tb, "LOCAL_HISTORY", str(tmp_path / "history_local.jsonl"))   # 안 갈면 저장소의 runs/ 에 쓴다

    def run(data, *extra):
        monkeypatch.setattr(sys, "argv", ["test_baseline.py", "--config", str(conf), "--weights", str(weights),
                                          "--data", str(data), "--out", str(tmp_path / "out"), *extra])
        tb.main()

    return run, asked


def _make_set(folder, names, labels: dict[str, str]):
    """작은 세트 — images/test 의 그림(바이트만)과 labels/test 의 짝 라벨, data.yaml."""
    import yaml

    for name, text in labels.items():
        (folder / "images" / "test").mkdir(parents=True, exist_ok=True)
        (folder / "labels" / "test").mkdir(parents=True, exist_ok=True)
        (folder / "images" / "test" / f"{name}.jpg").write_bytes(b"jpg-" + name.encode())
        (folder / "labels" / "test" / f"{name}.txt").write_text(text, encoding="utf-8")
    data = folder / "data.yaml"
    data.write_text(yaml.safe_dump({"path": str(folder), "test": "images/test", "names": names}), encoding="utf-8")
    return data


def test_baseline_with_a_given_dataset_stops_when_its_class_order_differs(tmp_path, monkeypatch):
    """`--data` 세트의 data.yaml names 가 DB 클래스 목록의 앞부분과 번호까지 같아야 잰다 (2026-12-19 3차 리뷰 P1-04) — 전에는 모델과 DB
    만 견주고 세트의 names 는 읽지 않아, 순서가 다른 세트(person 이 0번)를 재면 라벨 번호를 다른 클래스로 맞춰 점수가 조용히 틀렸다.
    뒤쪽 클래스를 뺀 세트(부분 세트)·대소문자만 다른 이름·{번호: 이름} 꼴은 괜찮다."""
    import test_baseline as tb

    run, asked = _data_run(tmp_path, monkeypatch, ["car", "person", "bus"])
    lab = {"a": "0 0.5 0.5 0.1 0.1\n"}
    for i, names in enumerate(({0: "person", 1: "car"}, ["car", "person", "bus", "truck"], {0: "car", 2: "bus"}, [], None)):
        data = _make_set(tmp_path / f"bad{i}", names, lab)
        with pytest.raises(SystemExit, match="평가는 번호로 견주므로"):
            run(data)
    assert asked == []                                                     # 하나도 재지 않았다
    for i, names in enumerate((["car", "person"], {0: "Car ", 1: "person", 2: "bus"}, ["car"])):
        run(_make_set(tmp_path / f"ok{i}", names, lab))
    assert len(asked) == 3
    assert tb.yaml_names({"1": "b", "0": "a"}) == ["a", "b"] and tb.yaml_names({"x": "a"}) is None


def test_baseline_compares_a_given_dataset_only_with_records_of_the_same_set(tmp_path, monkeypatch, capsys):
    """`--data` 기록의 키는 yaml 의 자리까지 담고(3차 리뷰 P2-05 — 전에는 `data:data.yaml` 이라 다른 세트끼리 '직전 기록' 으로 견줬다), 그
    분할의 내용 지문이 같을 때만 직전 기록과 견준다(같은 자리의 세트를 다시 만들면 다른 test 다)."""
    import json

    run, asked = _data_run(tmp_path, monkeypatch, ["car", "person"])
    a = _make_set(tmp_path / "set_a", ["car", "person"], {"x": "0 0.5 0.5 0.1 0.1\n"})
    b = _make_set(tmp_path / "set_b", ["car", "person"], {"y": "1 0.5 0.5 0.1 0.1\n"})
    run(a)
    run(b)                                                                 # 이름이 같은 다른 세트 — 견주지 않는다
    assert "직전 기록" not in capsys.readouterr().out
    run(a)                                                                 # 같은 세트 — 견준다
    assert "직전 기록" in capsys.readouterr().out
    (tmp_path / "set_a" / "labels" / "test" / "x.txt").write_text("1 0.5 0.5 0.1 0.1\n", encoding="utf-8")
    run(a)                                                                 # 같은 자리를 다시 만든 세트(라벨이 바뀜) — 견주지 않는다
    assert "직전 기록" not in capsys.readouterr().out
    ign = tmp_path / "set_a" / "ignore" / "test" / "x.png"                # 채점에서 뺄 자리만 생겼다 — 채점이 달라지니 견주지 않는다
    ign.parent.mkdir(parents=True)                                         # (4차 리뷰: 전에는 지문에 ignore 그림이 빠져 견줬다)
    ign.write_bytes(b"mask")
    run(a)
    assert "직전 기록" not in capsys.readouterr().out
    run(a)
    assert "직전 기록" in capsys.readouterr().out
    recs = [json.loads(ln) for ln in (tmp_path / "history_local.jsonl").read_text(encoding="utf-8").splitlines()]
    keys = [r["domain"] for r in recs]
    assert keys[0] == keys[2] == keys[3] == keys[4] != keys[1] and all(k.startswith("data:set_") for k in keys)
    fps = [r["data_fingerprint"] for r in recs]
    assert fps[0] == fps[2] != fps[3] != fps[4] == fps[5] and len(fps[0]) == 16


def test_build_split_reads_one_snapshot_of_the_db(tmp_path, monkeypatch):
    """test 세트는 이미지·박스·영역을 한 읽기 트랜잭션으로 읽는다 (3차 리뷰 P2-01) — 전에는 따로 읽어, 이미지 목록을 읽은 뒤 박스가 지워지면
    그 장이 빈 라벨로 채점됐다. 앞서 읽은 클래스 이름이 그사이 바뀌었으면 멈춘다."""
    import sqlite3

    import test_baseline as tb
    from autolabel.config import Config
    from autolabel.yolo_io import Box
    from PIL import Image

    db = tmp_path / "data" / "labeling.db"
    store = Store(db)
    store.set_classes(["car"])
    pic = tmp_path / "img" / "a.jpg"
    pic.parent.mkdir()
    Image.new("RGB", (32, 24), (90, 20, 20)).save(pic)
    store.ingest_batch([{"path": str(pic), "source": "seed", "width": 32, "height": 24, "status": "approved",
                         "boxes": [Box(0, 0.5, 0.5, 0.25, 0.25)]}])
    with store.connect() as con:
        image_id = int(con.execute("SELECT id FROM images WHERE path=?", (str(pic),)).fetchone()[0])
    store.set_splits([(image_id, "test")])
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    real = tb.open_readonly

    class Racing:
        """이미지 목록을 읽은 바로 뒤에 다른 연결이 그 장의 박스를 지운다."""

        def __init__(self, con):
            object.__setattr__(self, "con", con)

        def __getattr__(self, name):
            return getattr(self.con, name)

        def __setattr__(self, name, value):
            setattr(self.con, name, value)

        def execute(self, sql, *args):
            cur = self.con.execute(sql, *args)
            if sql.startswith("SELECT id, path"):
                rows = cur.fetchall()
                store.set_boxes(image_id, [])

                class Done:
                    def fetchall(self):
                        return rows
                return Done()
            return cur

    monkeypatch.setattr(tb, "open_readonly", lambda path: Racing(real(path)))
    items = tb.build_split(cfg, "test", tmp_path / "out", names=["car"])
    assert [it["id"] for it in items] == [image_id] and sum(items[0]["counts"].values()) == 1
    assert store.get_boxes(image_id) == []                                 # 지우기는 됐다 — 읽은 것은 그 전의 한 때다
    monkeypatch.setattr(tb, "open_readonly", real)
    with pytest.raises(SystemExit, match="클래스 목록이 읽는 사이 바뀌었습니다"):
        tb.build_split(cfg, "test", tmp_path / "out2", names=["truck"])
    assert not (tmp_path / "out2").exists()
    assert isinstance(real(db), sqlite3.Connection)


def test_baseline_yaml_keeps_odd_paths_and_names_as_they_are(tmp_path):
    """이 도구가 쓰는 data yaml 은 yaml.safe_dump 로 (2026-12-09, Gemini 리뷰 묶음 15 P3) — 글자를 이어 붙이던 때는 ': '·'#' 가 든
    경로·클래스 이름이 다른 값으로 읽혔다."""
    import yaml

    import test_baseline as tb

    root = tmp_path / "a: b #c" / ("긴 폴더 " * 12)
    p = tb.write_yaml(tmp_path / "data.yaml", root, "test_all.txt", ["car", "x: y", "#z"])
    got = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert got["path"] == str(root) and got["val"] == got["test"] == "test_all.txt"
    assert got["names"] == {0: "car", 1: "x: y", 2: "#z"}
    assert len(p.read_text(encoding="utf-8").splitlines()) == 8          # path·train·val·test·names + 3 — 긴 경로도 한 줄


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


def outside(db, sql: str, params=()) -> None:
    """앱 밖의 손(sqlite3 셸) — classes 표의 번호를 바꿔 빈 자리를 낸다."""
    con = sqlite3.connect(db)
    try:
        with con:
            con.execute(sql, params)
    finally:
        con.close()


def test_import_proposals_stops_on_a_gap_in_the_class_numbers(cfg, store, capsys):
    """클래스 번호에 빈 자리가 있으면 import_proposals 는 아무것도 붙이지 않고 멈춘다 (2026-12-09 Gemini 묶음 15 P2-13) — 이름 → 번호를 목록의
    자리(get_classes)로 셈해, 빈 자리 뒤에서는 후보 박스가 다른 클래스 번호로 저장됐다(cone 을 9번이 아니라 8번으로)."""
    import import_proposals as ip
    from helpers import CLASSES

    store.set_classes(CLASSES, drop_extra=True)                              # responder(8)·cone(9) 가 이미 있다
    outside(store.db_path, "UPDATE classes SET idx = 11 WHERE idx = 9")     # cone 을 11 로 — 9·10 이 빈다
    for write in (False, True):
        assert ip.class_index(cfg, store, write=write) is None
        assert "[멈춤]" in capsys.readouterr().out
    assert store.class_names_by_idx()[11] == "cone"                         # 아무것도 바꾸지 않았다


def test_merge_class_stops_when_a_class_was_added_after_it_looked(tmp_path, monkeypatch):
    """보기와 쓰기 사이(DB 를 뜨는 동안) 검수 화면이 클래스를 더하면 합칠 클래스는 맨 끝이 아니다 — 쓰기 잠금 안에서 목록을 다시 보고
    아무것도 안 바꾼 채 멈춘다(4차 리뷰: 전에는 그대로 그 번호를 지워 목록 가운데에 빈 번호를 만들었다). 박스·이력도 그대로다."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    before = _merge_state(s, (a, b, c))
    real = merge_class.copy_db

    def copy_then_another_adds(src, dst):
        out = real(src, dst)
        Store(s.db_path).add_class("cone")                                  # 다른 프로세스(검수 화면)
        return out

    monkeypatch.setattr(merge_class, "copy_db", copy_then_another_adds)
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"])
    with pytest.raises(SystemExit) as caught:
        merge_class.main()
    assert str(caught.value.code).startswith("[중단] 앞에서 본 뒤 클래스 목록이 바뀌었습니다"), caught.value.code
    classes, boxes, hist = _merge_state(s, (a, b, c))
    assert classes == ["car", "truck", "van", "cone"] and (boxes, hist) == before[1:], (classes, boxes, hist)
    assert s.class_numbering_problem() in (None, "")                       # 빈 번호를 만들지 않았다


def test_merge_class_stops_on_a_gap_in_the_class_numbers(tmp_path, monkeypatch):
    """merge_class 도 클래스 번호에 빈 자리가 있으면 멈춘다(P2-13) — 목록의 자리를 번호로 써서 빈 자리 뒤의 '맨 끝' 클래스를 그 자리
    번호로 옮기려 했다(DB 번호와 다르다)."""
    import yaml

    import merge_class

    db = tmp_path / "d" / "labeling.db"
    Store(db).set_classes(["car", "truck", "van"])
    outside(db, "UPDATE classes SET idx = 5 WHERE idx = 2")                 # van 을 5 로 — 2·3·4 가 빈다
    c = tmp_path / "c.yaml"
    c.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": ["car", "truck"]}), encoding="utf-8")
    for extra in ([], ["--apply"]):
        monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(c), *extra])
        with pytest.raises(SystemExit) as caught:
            merge_class.main()
        assert str(caught.value.code).startswith("[중단]"), caught.value.code
    assert Store(db).class_names_by_idx() == {0: "car", 1: "truck", 5: "van"}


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


def test_auto_capture_waits_for_a_video_that_vanished_and_came_back(tmp_path, monkeypatch):
    """Gemini 2차 리뷰 — `settled` 는 기다리는 사이 영상이 잠깐 없어지면(옮기는 중) 그 확인 값을 None 으로 두고, 다시 나타나면
    `None[:2]` 로 TypeError 를 내며 멈췄다. 이제 다시 나타난 것을 새 값으로 받아 한 번 더 보고, 그대로면 처리할 영상으로 돌려준다.
    시계는 대역이다(잠자는 동안 파일을 지우고 되살린다)."""
    import os
    import types

    import auto_capture as ac

    v = tmp_path / "c.mp4"
    v.write_bytes(b"x" * 10)
    t0 = 1_000_000.0
    os.utime(v, (t0, t0))                               # 방금 바뀐 영상 — 기다린다
    clock = {"now": t0, "naps": 0}

    def nap(s):
        clock["now"] += s
        clock["naps"] += 1
        if clock["naps"] == 1:
            v.unlink()                                  # 옮기는 중 — 잠깐 없다
        elif clock["naps"] == 2:
            v.write_bytes(b"y" * 12)
            os.utime(v, (t0 - 100, t0 - 100))           # 다 옮겼다(오래된 수정 시각)

    monkeypatch.setattr(ac, "time", types.SimpleNamespace(time=lambda: clock["now"], sleep=nap))
    assert ac.settled([v], fresh=10.0) == [v]
    assert clock["naps"] == 3                            # 없어짐 · 되살아남 · 그대로 — 세 번 보고 끝났다


def test_auto_capture_skips_a_video_that_vanished_after_it_was_listed(tmp_path, monkeypatch, capsys):
    """목록을 본 뒤 영상이 지워지거나(stat) 지문을 세는 사이 사라지면(sha1) 그 영상만 건너뛴다 — 전에는 `run` 의 첫 줄들이 try 밖이라
    OSError 가 묶음·지켜보기(`--watch`)를 통째로 죽였다(4차 리뷰). 지문에서 사라진 것은 '본 것' 에서 빼 다시 나타나면 다시 본다.
    서버·모델은 쓰지 않는다(그 전에 끝난다)."""
    import types

    import auto_capture as ac

    args = types.SimpleNamespace(redo=False, dry_run=False)
    job = ac.Job(args, types.SimpleNamespace(db=tmp_path / "labeling.db"), None, None, ac.Manifest(tmp_path / "v.jsonl"),
                 [], [], {})
    job.run(tmp_path / "gone.mp4", 1, 2)                                   # 처음부터 없다
    assert "gone.mp4 — 읽지 못해 건너뜀" in capsys.readouterr().out and not job.seen

    v = tmp_path / "moving.mp4"
    v.write_bytes(b"x" * 10)

    def vanish(path):
        path.unlink()
        raise FileNotFoundError(2, "없음", str(path))

    monkeypatch.setattr(ac, "sha1_of", vanish)
    job.run(v, 2, 2, watch=True)
    assert "moving.mp4 — 읽지 못해 건너뜀" in capsys.readouterr().out and not job.seen


def test_auto_capture_treats_an_empty_frame_reply_as_an_unreadable_frame(monkeypatch):
    """서버가 프레임을 빈 본문으로 주면 `cv2.imdecode` 가 cv2.error 로 멈췄다(파일로 읽는 `read_image` 는 이미 막았다 — Gemini 2차 리뷰).
    이제 못 읽은 프레임(None)이다. 서버는 대역이다."""
    import io
    import types

    import auto_capture as ac

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(ac.urllib.request, "urlopen", lambda url, timeout=0: Reply(b""))
    job = types.SimpleNamespace(srv=types.SimpleNamespace(base="http://127.0.0.1:7860", prefix=""))
    load = ac.Job._loader_http(job, "s1")
    assert load({"i": 3}) is None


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


def test_merge_class_does_not_count_a_negative_class_number_as_the_last_class(tmp_path):
    """승인 박스 수가 앱 밖에서 쓴 -1 을 names[-1] 로 읽어 맨 끝 클래스(van)로 셌다(2026-12-06 ef1a63c 재검증 C)."""
    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    with s.connect() as con:
        con.execute("UPDATE boxes SET cls = -1 WHERE image_id = ?", (c,))       # c 는 승인 — truck 이던 박스
    assert merge_class.approved_counts(s, ["car", "truck", "van"]) == {"van": 1, "cls_-1": 1}


def test_merge_class_warns_instead_of_failing_when_classes_txt_cannot_be_written(tmp_path, monkeypatch, capsys):
    """합친 뒤 classes.txt 를 못 쓰면(다른 프로그램이 쥐었다·경로가 틀렸다) DB 는 이미 바뀌었으니 경고만 한다 — 전에는 그대로 써서
    traceback 으로 끝나 실패처럼 보였다(2026-12-09 Gemini 묶음 15 P3). 서버와 같은 `config.write_classes_txt` 로 쓰고, 쓸 수 있으면
    임시 파일 없이 목록이 그대로 남는다."""
    import yaml

    import merge_class

    s, cfg, a, b, c = _merge_db(tmp_path)
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    raw["data"]["classes_txt"] = str(blocker / "classes.txt")                  # 폴더 자리에 파일 — 쓸 수 없다
    cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg), "--apply"])
    assert merge_class.main() == 0
    said = capsys.readouterr().out
    assert "합쳤습니다" in said and "[경고]" in said and "classes.txt" in said
    assert s.get_classes() == ["car", "truck"]
    # 쓸 수 있는 자리면 그대로 쓴다
    s2, cfg2, *_ = _merge_db(tmp_path / "ok")
    monkeypatch.setattr(sys, "argv", ["merge_class.py", "van", "car", "--config", str(cfg2), "--apply"])
    assert merge_class.main() == 0
    from autolabel.config import Config

    txt = Config.load(cfg2).classes_txt
    assert txt.read_text(encoding="utf-8") == "car\ntruck\n" and not txt.with_name(txt.name + ".tmp").exists()



def draw(store, image_id: int, size=(100, 100), color=(90, 120, 150)) -> str:
    """그 이미지의 그림 파일을 실제로 쓰고 경로를 돌려준다."""
    from PIL import Image

    path = Path(store.get_image(image_id)["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return str(path)


def test_import_proposals_never_puts_boxes_on_another_picture_with_the_same_number(cfg, store, add_image, capsys):
    """후보 파일은 이미지를 DB 번호로 가리킨다 — DB 를 새로 만들면(11-10) 같은 번호가 다른 사진이라, 전에는 남의 후보가 그 사진의 박스로
    들어갔다(2026-12-18 리뷰). 내용이 후보를 만들 때와 같은 장만 쓰고(이름은 정리·카메라 옮기기로 바뀔 수 있다), 나머지는 까닭별 수를
    말한다. 지문이 없는 옛 후보 파일은 이름·화면 크기로 본다. ovd_propose 의 '이미 한 것' 도 번호만 보지 않는다."""
    import json
    from types import SimpleNamespace

    import import_proposals as ip
    import ovd_propose as op
    from helpers import CLASSES

    store.set_classes(CLASSES, drop_extra=True)
    cfg.raw["classes"] = list(CLASSES)
    names = ["other", "old_other", "changed", "cropped", "gone", "old_format", "renamed", "turned"]
    ids = {n: add_image(f"{n}.jpg", status="pending", size=(100, 100)) for n in names}
    paths = {n: draw(store, i) for n, i in ids.items()}
    sha = {n: op.file_sha256(p) for n, p in paths.items()}
    cone = [{"label": "traffic cone", "score": 0.9, "xyxy": [70, 70, 85, 90]}]
    rec = {n: {"id": i, "path": paths[n], "sha256": sha[n], "w": 100, "h": 100, "boxes": cone} for n, i in ids.items()}
    rec["other"].update(path=r"E:\old_db\unlabeled\frame_000001.jpg", sha256="0" * 64)      # 옛 DB 의 같은 번호
    rec["old_other"]["path"] = r"E:\old_db\unlabeled\frame_000002.jpg"       # 지문이 없던 때의 것
    del rec["old_other"]["sha256"]
    draw(store, ids["changed"], color=(1, 2, 3))                              # 크기는 같고 내용이 다르다
    del rec["cropped"]["sha256"], rec["old_format"]["sha256"]
    draw(store, ids["cropped"], size=(100, 60))
    Path(paths["gone"]).unlink()
    rec["renamed"]["path"] = "/elsewhere/cam-b_000001.jpg"                     # 카메라를 옮겨 폴더·이름이 바뀐 같은 그림
    from PIL import Image

    exif = Image.Exif()
    exif[0x0112] = 6                                                          # 화면에서는 세로로 선다 — 후보도 그 크기로 적는다
    Image.new("RGB", (100, 60)).save(paths["turned"], exif=exif)
    rec["turned"].update(sha256=op.file_sha256(paths["turned"]), w=60, h=100, boxes=[{**cone[0], "xyxy": [20, 70, 35, 90]}])
    stale = {**rec["renamed"], "path": "x/old.jpg", "sha256": "1" * 64}       # 같은 번호의 기록이 여럿 — 맞는 것을 쓴다
    props = cfg.db.parent / "owl.jsonl"
    props.write_text("".join(json.dumps(r) + "\n" for r in [*rec.values(), stale]), encoding="utf-8")
    run = SimpleNamespace(proposals=props, min_responder=0.3, min_cone=0.4, show=0, apply=True, adopt_boxes=None)
    assert ip.cmd_apply(cfg, store, run) == 0
    got = {n for n, i in ids.items() if store.get_boxes(i)}
    assert got == {"old_format", "renamed", "turned"}
    out = capsys.readouterr().out
    assert "번호는 같지만 다른 이미지': 3" in out and "그림이 바뀜': 1" in out
    assert "크기가 다름': 1" in out and "열지 못함': 1" in out

    here = paths["old_format"]
    assert op.already_done([rec["old_format"]], here)                         # 지문이 없는 옛 기록 — 이름으로
    assert op.already_done([{**rec["old_format"], "sha256": op.file_sha256(here)}], here)
    assert not op.already_done([{**rec["old_format"], "sha256": "0" * 64}], here)
    assert op.already_done([rec["other"], rec["renamed"]], paths["renamed"])
    assert not op.already_done([rec["other"]], paths["other"]) and not op.already_done([rec["old_other"]], paths["old_other"])
    assert not op.already_done([], here)


def test_import_proposals_scores_without_boxes_the_masks_drop(cfg, store, add_image):
    """OWLv2 후보를 넣은 뒤 매기는 우선순위도 가릴 영역이 학습에서 빼는 박스를 세지 않는다(store.scored_boxes — a0bd31f 와 같은 규칙).
    전에는 덮인 자리에 넣은 낮은 점수의 cone 후보까지 세었다(2026-12-07 Gemini 묶음 13)."""
    import json
    from types import SimpleNamespace

    import import_proposals as ip
    from autolabel.scoring import image_uncertainty
    from helpers import CLASSES

    store.set_classes(CLASSES, drop_extra=True)
    cfg.raw["classes"] = list(CLASSES)
    i = add_image("p.jpg", status="pending", size=(100, 100), boxes=[box(2, 0.2, 0.5, 0.2, 0.2, conf=0.95)])
    draw(store, i)
    store.set_masks(i, [(0.6, 0.6, 0.95, 0.95)])
    props = cfg.db.parent / "owl.jsonl"
    props.write_text(json.dumps({"id": i, "path": "p.jpg", "w": 100, "h": 100,
                                 "boxes": [{"label": "traffic cone", "score": 0.45, "xyxy": [70, 70, 85, 90]}]}) + "\n",
                     encoding="utf-8")
    run = SimpleNamespace(proposals=props, min_responder=0.3, min_cone=0.4, show=0, apply=True, adopt_boxes=None)
    assert ip.cmd_apply(cfg, store, run) == 0
    assert sorted(b.cls for b in store.get_boxes(i)) == [2, 9]                 # cone 은 넣었다 — 박스는 그대로 저장
    assert store.get_image(i)["uncertainty"] == image_uncertainty([0.95]) != image_uncertainty([0.95, 0.45])


def test_import_proposals_never_revives_an_image_trashed_after_it_was_picked(cfg, store, add_image, capsys, monkeypatch):
    """apply 가 고른 뒤 사람이 휴지통에 넣은 승인 장(박스는 그대로)은 그대로 둔다 (2026-12-09, Gemini 리뷰 묶음 15) — 전에는 박스만
    견주고 상태는 따로 써서 그 장을 검수 대기로 되살렸다. restore --apply 도 DB 를 먼저 뜨고, 확인한 뒤 고친 장은 승인으로 돌리지
    않는다. 끼어들기는 DB 를 뜨는 자리(고르기와 쓰기 사이)에서 한다."""
    import json
    from types import SimpleNamespace

    import import_proposals as ip
    from helpers import CLASSES

    store.set_classes(CLASSES, drop_extra=True)
    cfg.raw["classes"] = list(CLASSES)
    ids = [add_image(f"{n}.jpg", status="approved", size=(100, 100), boxes=[box(2, 0.2, 0.5, 0.2, 0.2)]) for n in "ab"]
    props = cfg.db.parent / "owl.jsonl"
    props.write_text("".join(json.dumps({"id": i, "path": draw(store, i), "w": 100, "h": 100, "boxes": [
        {"label": "traffic cone", "score": 0.45, "xyxy": [70, 70, 85, 90]}]}) + "\n" for i in ids), encoding="utf-8")
    real = ip.backup
    meddle: list = []

    def backup_then(cfg_):
        out = real(cfg_)
        for act in meddle:
            act()
        return out

    monkeypatch.setattr(ip, "backup", backup_then)
    trashed, kept = ids
    meddle[:] = [lambda: store.set_status(trashed, "trashed")]
    run = SimpleNamespace(proposals=props, min_responder=0.3, min_cone=0.4, show=0, apply=True, adopt_boxes=None)
    assert ip.cmd_apply(cfg, store, run) == 0
    assert "그 사이 바뀌어 건너뜀 1" in capsys.readouterr().out
    assert store.get_image(trashed)["status"] == "trashed" and [b.cls for b in store.get_boxes(trashed)] == [2]
    assert store.get_image(kept)["status"] == "pending" and sorted(b.cls for b in store.get_boxes(kept)) == [2, 9]

    (log,) = cfg.db.parent.glob("applied_*.tsv")
    store.set_boxes(kept, [box(2, 0.2, 0.5, 0.2, 0.2)])                     # 묶음을 되돌렸다(박스만 — 상태는 검수 대기)
    n_bak = len(list(cfg.db.parent.glob("*.bak_owl_*")))
    meddle[:] = [lambda: store.set_masks(kept, [(0.6, 0.6, 0.9, 0.9)])]     # 확인한 뒤 그 장에 영역을 넣었다
    restore = SimpleNamespace(log=log, apply=True)
    assert ip.cmd_restore(cfg, store, restore) == 0
    assert "그 사이 바뀌어 건너뜀 1" in capsys.readouterr().out
    assert store.get_image(kept)["status"] == "pending"
    assert len(list(cfg.db.parent.glob("*.bak_owl_*"))) == n_bak + 1         # 돌리기 전에 DB 를 떴다
    meddle[:] = []
    assert ip.cmd_restore(cfg, store, restore) == 0
    assert store.get_image(kept)["status"] == "approved"


TOOL_RUNS = {
    "crop_images": lambda c, i, o: ["crop_images.py", "--config", c, "--camera", "x", "--ids", str(i), "--box", "0,0,10,10", "--apply"],
    "mask_images": lambda c, i, o: ["mask_images.py", "--config", c, "--ids", str(i), "--rect", "0,0,10,10", "--apply"],
    "import_proposals": lambda c, i, o: ["import_proposals.py", "--config", c, "apply", str(o / "owl.jsonl"), "--apply"],
    "merge_class": lambda c, i, o: ["merge_class.py", "cone", "car", "--config", c],
    "merge_class --apply": lambda c, i, o: ["merge_class.py", "cone", "car", "--config", c, "--apply"],
    "label_qa": lambda c, i, o: ["label_qa.py", "--config", c, "--weights", "none.pt", "--dup-only", "--out", str(o / "qa")],
    "label_qa_claude": lambda c, i, o: ["label_qa_claude.py", "--config", c, "--qa-dir", str(o / "qa"), "--dry-run"],
    "work_batch": lambda c, i, o: ["work_batch.py", "--config", c, "--ids", str(i)],
    "work_batch --apply": lambda c, i, o: ["work_batch.py", "--config", c, "--ids", str(i), "--apply"],
    "build_vehicle_crops": lambda c, i, o: ["build_vehicle_crops.py", "--config", c],
    # class_names 가 build_split 보다 먼저 DB 를 읽는다 — 그 읽기도 open_readonly 로(2026-12-09 Gemini 묶음 15 P2-11)
    "test_baseline": lambda c, i, o: ["test_baseline.py", "--config", c, "--weights", "none.pt", "--out", str(o / "tb")],
}


def test_track_eval_refuses_a_db_made_by_a_newer_program(tmp_path):
    """track_eval 의 프로젝트 클래스 읽기도 `integrity.open_readonly` 로 연다 (2026-12-09 Gemini 묶음 15 P2-11) — 전에는 sqlite3 로 바로
    열어 더 새 프로그램이 만든 DB 를 지금 꼴로 읽었다. 이제 `[중단]` 으로 멈춘다(가중치·영상 확인 뒤, 모델을 올리기 전)."""
    import track_eval

    from autolabel.config import Config
    from autolabel.store import SCHEMA_VERSION

    db = tmp_path / "labeling.db"
    s = Store(db)
    s.set_classes(["car", "bus"])
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    assert track_eval.project_classes(cfg) == ["car", "bus"]
    with s.connect() as con:
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(SystemExit) as caught:
        track_eval.project_classes(cfg)
    assert str(caught.value.code).startswith("[중단]") and "더 새 프로그램" in str(caught.value.code)


def test_test_baseline_class_names_refuses_a_missing_or_newer_db(tmp_path):
    """test_baseline·test_tiles 는 무결성을 보는 build_split 보다 **먼저** 클래스 이름을 읽는다(P2-11) — 그 읽기가 sqlite3 로 바로
    열어, 없는 DB 는 sqlite3 traceback 이었고 더 새 프로그램이 만든 DB 는 지금 꼴로 읽었다. 이제 둘 다 `[중단]` 으로 멈춘다."""
    import test_baseline as tb

    from autolabel.config import Config
    from autolabel.store import SCHEMA_VERSION

    db = tmp_path / "labeling.db"
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    with pytest.raises(SystemExit) as caught:
        tb.class_names(cfg)
    assert str(caught.value.code).startswith("[중단]") and not db.exists()
    s = Store(db)
    s.set_classes(["car", "bus"])
    assert tb.class_names(cfg) == ["car", "bus"]
    with s.connect() as con:
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(SystemExit) as caught:
        tb.class_names(cfg)
    assert str(caught.value.code).startswith("[중단]") and "더 새 프로그램" in str(caught.value.code)


@pytest.mark.parametrize("tool", sorted(TOOL_RUNS))
def test_tools_refuse_a_damaged_db_before_writing_anything(tmp_path, monkeypatch, tool):
    """DB 를 쓰거나 읽는 도구는 앱 밖에서 쓴 꼴의 줄(무결성 트리거를 지우고 쓴 것 — integrity.py)이 든 DB 를 열지 않고 멈춘다 —
    traceback 없이 무엇이 몇 개인지와 고치는 명령(`labeler.py repair`)을 말하고, DB·사본·결과 폴더 어느 것도 만들거나 바꾸지 않는다."""
    import importlib

    import yaml
    from PIL import Image

    from helpers import CLASSES, as_old_db

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(CLASSES)
    img = tmp_path / "img" / "a.jpg"
    img.parent.mkdir()
    Image.new("RGB", (100, 60), (40, 120, 200)).save(img, quality=95)
    s.ingest_batch([{"path": str(img), "source": "legacy", "width": 100, "height": 60, "status": "approved",
                     "boxes": [box(0)], "camera": None}])
    with s.connect() as con:
        i = int(con.execute("SELECT id FROM images").fetchone()[0])
        as_old_db(con)
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 2.5, 0.5, 0.5, 0.2, 0.2, 'human')", (i,))
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": CLASSES[:-1] if "merge" in tool else CLASSES}),
                   encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "owl.jsonl").write_text("", encoding="utf-8")

    def state():
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            dump = list(con.iterdump())
        finally:
            con.close()
        files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")
                       if p.is_file() and not p.name.startswith("labeling.db"))
        return dump, files, sorted(p.name for p in db.parent.iterdir())

    before = state()
    module = importlib.import_module(tool.split()[0])
    monkeypatch.setattr(sys, "argv", TOOL_RUNS[tool](str(cfg), i, out))
    with pytest.raises(SystemExit) as caught:
        module.main()
    said = str(caught.value.code)
    assert "클래스 번호가 정수가 아니거나 좌표가 유한한 숫자가 아닌 박스 1개" in said and "labeler.py" in said and "repair" in said, said
    assert f": {db}\n" in said, said           # 고칠 DB 를 가리킨다 — 보기만의 임시 사본이 아니라
    assert state() == before


@pytest.mark.parametrize("tool", sorted(TOOL_RUNS))
def test_tools_refuse_a_db_made_by_a_newer_program(tmp_path, monkeypatch, tool):
    """스키마 번호가 이 프로그램보다 큰 DB — `Store` 는 열지 않는데 `integrity.open_readonly` 는 열어서, 읽기 전용 도구가 새 판의 DB 를
    지금 꼴로 읽었다(2026-12-07 Gemini 묶음 13). 이제 둘 다 `integrity.NewerSchema`(`RefusedDB`)이고 도구는 traceback 없이 멈춘다."""
    import importlib

    import yaml
    from PIL import Image

    from autolabel.store import SCHEMA_VERSION
    from helpers import CLASSES

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(CLASSES)
    img = tmp_path / "img" / "a.jpg"
    img.parent.mkdir()
    Image.new("RGB", (100, 60), (40, 120, 200)).save(img, quality=95)
    s.ingest_batch([{"path": str(img), "source": "legacy", "width": 100, "height": 60, "status": "approved",
                     "boxes": [box(0)], "camera": None}])
    with s.connect() as con:
        i = int(con.execute("SELECT id FROM images").fetchone()[0])
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": CLASSES[:-1] if "merge" in tool else CLASSES}),
                   encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "owl.jsonl").write_text("", encoding="utf-8")

    def state():
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            dump = list(con.iterdump())
        finally:
            con.close()
        return dump, sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")
                            if not p.name.startswith("labeling.db"))

    before = state()
    module = importlib.import_module(tool.split()[0])
    monkeypatch.setattr(sys, "argv", TOOL_RUNS[tool](str(cfg), i, out))
    with pytest.raises(SystemExit) as caught:
        module.main()
    said = str(caught.value.code)
    assert "더 새 프로그램이 만든 것입니다" in said and f"스키마 {SCHEMA_VERSION + 1}" in said and str(db) in said, said
    assert state() == before


PREVIEW_RUNS = {      # 보기만(--apply 없이) — DB 를 만들거나 스키마를 올리지 않는다(store.preview_problem)
    "crop_images": lambda c, i, o: ["crop_images.py", "--config", c, "--camera", "x", "--ids", str(i), "--box", "0,0,10,10"],
    "mask_images": lambda c, i, o: ["mask_images.py", "--config", c, "--ids", str(i), "--rect", "0,0,10,10"],
    "import_proposals apply": lambda c, i, o: ["import_proposals.py", "--config", c, "apply", str(o / "owl.jsonl")],
    "import_proposals list": lambda c, i, o: ["import_proposals.py", "--config", c, "list", str(o / "list.tsv")],
    "import_proposals restore": lambda c, i, o: ["import_proposals.py", "--config", c, "restore", str(o / "log.tsv")],
}


@pytest.mark.parametrize("old", [False, True], ids=["missing", "old-schema"])
@pytest.mark.parametrize("tool", sorted(PREVIEW_RUNS))
def test_preview_runs_do_not_create_or_upgrade_the_db(tmp_path, monkeypatch, tool, old):
    """보기만 하는 도구는 DB 를 만들거나 스키마를 올리지 않는다 (2026-12-09 Gemini 묶음 15 P2-10) — 전에는 `Store` 로 열어 설정의 data.db
    가 틀렸으면 빈 DB 를 만들고(다음에 켠 서버가 빈 프로젝트를 띄운다), 옛 스키마 DB 는 사본을 뜬 뒤 올렸다. 이제 아무것도 쓰기 전에
    `[중단]` 으로 멈춘다(고친 뒤 서버를 한 번 켜면 올라간다)."""
    import importlib

    import yaml

    from helpers import CLASSES, as_old_db

    db = tmp_path / "data" / "labeling.db"
    i = 1
    if old:
        s = Store(db)
        s.set_classes(CLASSES)
        s.ingest_batch([{"path": str(tmp_path / "img" / "a.jpg"), "source": "legacy", "width": 100, "height": 60,
                         "status": "approved", "boxes": [box(0)], "camera": None}])
        with s.connect() as con:
            i = int(con.execute("SELECT id FROM images").fetchone()[0])
            as_old_db(con)                                    # 무결성 트리거 전(스키마 3)의 DB
            con.execute("PRAGMA user_version = 3")
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"db": str(db)}, "classes": CLASSES}), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    (out / "owl.jsonl").write_text("", encoding="utf-8")
    (out / "log.tsv").write_text("", encoding="utf-8")

    def state():
        # WAL 옆 파일은 빼고 센다 — 이 함수의 읽기 전용 연결이 남긴다(옆 테스트들도 뺀다). DB 파일 자체와 사본(backups/)은 센다
        files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")
                       if not p.name.endswith(("-wal", "-shm")))
        if not db.exists():
            return files, None
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return files, list(con.iterdump())
        finally:
            con.close()

    before = state()
    module = importlib.import_module(tool.split()[0])
    monkeypatch.setattr(sys, "argv", PREVIEW_RUNS[tool](str(cfg), i, out))
    with pytest.raises(SystemExit) as caught:
        module.main()
    said = str(caught.value.code)
    assert said.startswith("[중단]") and ("옛 스키마" if old else "DB 가 없습니다") in said and str(db) in said, said
    assert state() == before


def test_open_readonly_refuses_a_newer_schema_before_counting_damage(tmp_path):
    """새 판에서는 이 판이 손상으로 보는 줄이 정상일 수 있다 — 손상을 세기 전에 스키마 번호로 멈춘다. repair 의 글은 그대로다."""
    from autolabel import integrity
    from autolabel.store import SCHEMA_VERSION
    from helpers import as_old_db

    db = tmp_path / "labeling.db"
    s = Store(db)
    s.set_classes(["car"])
    s.ingest_batch([{"path": str(tmp_path / "a.jpg"), "source": "legacy", "width": 64, "height": 48, "status": "approved",
                     "boxes": [box(0)], "camera": None}])
    with s.connect() as con:
        i = int(con.execute("SELECT id FROM images").fetchone()[0])
        as_old_db(con)
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, 2.5, 0.5, 0.5, 0.2, 0.2, 'human')", (i,))
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 3}")
    with pytest.raises(integrity.NewerSchema) as caught:
        integrity.open_readonly(db)
    assert isinstance(caught.value, integrity.RefusedDB) and "열지 않았습니다" in str(caught.value)
    with pytest.raises(integrity.NewerSchema, match="열지 않았습니다"):
        Store(db)
    with pytest.raises(integrity.NewerSchema, match="고치지 않았습니다"):
        integrity.repair(db)
    with s.connect() as con:                    # 같은 번호로 내리면 손상으로 멈춘다(전과 같다)
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    with pytest.raises(integrity.DamagedDB):
        integrity.open_readonly(db)


def test_import_aihub_and_domain_review_refuse_a_damaged_db(tmp_path):
    """AI Hub 넣기 도구(둘 다 `import_aihub_pm.open_store` 로 연다 — 보기도 넣기도)와 domain_review 도 같은 글로 멈춘다."""
    import domain_review
    import import_aihub_pm

    from autolabel.config import Config
    from helpers import as_old_db

    db = tmp_path / "data" / "labeling.db"
    s = Store(db)
    s.set_classes(["car"])
    s.ingest_batch([{"path": str(tmp_path / "a.jpg"), "source": "legacy", "width": 64, "height": 48, "status": "approved",
                     "boxes": [box(0)], "camera": None}])
    with s.connect() as con:
        as_old_db(con)
        con.execute("INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) SELECT id, 'car', 0.5, 0.5, 0.2, 0.2, 'human' FROM images")
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    for call in (lambda: import_aihub_pm.open_store(cfg, write=False), lambda: import_aihub_pm.open_store(cfg, write=True),
                 lambda: domain_review.load(cfg)):
        with pytest.raises(SystemExit, match=r"(?s)^\[중단\] .*정수가 아니거나 좌표가 유한한 숫자가 아닌 박스 1개.*repair"):
            call()


def test_test_baseline_refuses_a_damaged_db_before_clearing_its_folder(tmp_path, monkeypatch):
    """test 세트도 같다 — 손상된 DB 면 결과 폴더를 비우거나 쓰기 전에 멈춘다(지난번 결과는 그대로)."""
    from PIL import Image

    import test_baseline as tb
    from helpers import as_old_db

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
    s.set_splits([(i, "test")])
    out = tmp_path / "made"
    assert len(tb.build_split(cfg, "test", out)) == 1                       # 지난번 결과 — 이 도구의 표식이 있다
    before = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    con = sqlite3.connect(cfg.db)                                           # foreign_keys 꺼진 sqlite3 — 앱 밖
    try:
        as_old_db(con)
        con.execute("DELETE FROM images WHERE id = ?", (i,))               # 트리거가 없으니 박스가 이미지 없이 남는다
        con.commit()
    finally:
        con.close()
    with pytest.raises(SystemExit, match=r"(?s)\[중단\] .*이미지 행이 없는 박스 1개"):
        tb.build_split(cfg, "test", out)
    assert {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()} == before


def test_domain_review_keeps_the_old_embedding_cache_when_saving_fails(tmp_path, monkeypatch):
    """임베딩 캐시는 옆 이름에 다 쓴 뒤 바꿔 끼운다 — 전에는 그 자리에 바로 써서, 쓰는 도중에 멈추면 이미 잰 임베딩까지 읽을 수 없는
    캐시가 남았다(embed_overlap 과 같은 방식)."""
    import types

    import numpy as np

    import domain_review as dr

    cache = tmp_path / "emb.npz"
    np.savez(cache, ids=np.array([1]), emb=np.ones((1, 4), np.float32))

    class FakeYOLO:
        def __init__(self, _w):
            pass

        def embed(self, paths, **_k):
            class E:                     # torch 텐서의 detach().float().cpu().numpy() 만 흉내
                def detach(self):
                    return self
                float = cpu = detach

                def numpy(self):
                    return np.ones(4, np.float32)
            return [E() for _ in paths]

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=FakeYOLO))

    def broken_savez(f, **_k):
        (f if hasattr(f, "write") else open(f, "wb")).write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(dr.np, "savez", broken_savez)
    rows = [{"id": 1, "path": "a.jpg"}, {"id": 2, "path": "b.jpg"}]
    with pytest.raises(OSError, match="disk full"):
        dr.embeddings(rows, tmp_path / "w.pt", 64, cache)
    with np.load(cache, allow_pickle=False) as z:
        assert z["ids"].tolist() == [1]


def test_domain_review_never_gives_one_picture_the_embedding_of_another(tmp_path, monkeypatch):
    """Ultralytics 는 못 읽는 그림을 경고만 하고 건너뛰어 embed 결과가 짧다 — 차례로 짝지어(zip) 둘째 장(못 읽음)이 셋째 장의 임베딩을
    받아 캐시에 굳었다(2026-12-18 Gemini 리뷰). 이제 그 묶음을 한 장씩 다시 재고, 읽은 장은 캐시에 남긴 뒤 못 읽은 장을 말하며 멈춘다."""
    import types

    import domain_review as dr

    class E:
        def __init__(self, v):
            self.v = v

        def detach(self):
            return self
        float = cpu = detach

        def numpy(self):
            return np.full(4, self.v, np.float32)

    class FakeYOLO:
        def __init__(self, _w):
            pass

        def embed(self, paths, **_k):                   # 'bad' 는 건너뛴다 — 값은 그림 이름의 첫 글자
            return [E(ord(Path(p).name[0])) for p in paths if "bad" not in p]

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=FakeYOLO))
    cache = tmp_path / "emb.npz"
    rows = [{"id": 1, "path": "a.jpg"}, {"id": 2, "path": "bad.jpg"}, {"id": 3, "path": "c.jpg"}]
    with pytest.raises(SystemExit, match=r"\[중단\] 그림을 읽지 못한 1장 — id 2"):
        dr.embeddings(rows, tmp_path / "w.pt", 64, cache)
    with np.load(cache, allow_pickle=False) as z:
        got = dict(zip(z["ids"].tolist(), z["emb"][:, 0].tolist()))
    assert got == {1: ord("a"), 3: ord("c")}                         # 셋째 장은 제 임베딩, 둘째 장은 없다


def test_domain_review_measures_again_when_the_picture_or_the_weights_change(tmp_path, monkeypatch):
    """임베딩 캐시는 장마다 그림의 열쇠(자리·크기·고친 시각)를 함께 두고, 파일 이름에 가중치 내용의 지문을 넣는다 (2026-12-19 3차 리뷰
    P2-06) — 전에는 id 와 가중치 이름만 보아, 그림을 바꿔 끼운 장(crop_images)·새로 만든 DB 의 같은 번호·같은 이름의 다른 가중치가 옛
    임베딩을 그대로 받았다. 열쇠가 없는 옛 캐시의 줄은 쓰지 않는다."""
    import os
    import types

    import domain_review as dr

    calls: list = []

    class E:
        def __init__(self, v):
            self.v = v

        def detach(self):
            return self
        float = cpu = detach

        def numpy(self):
            return np.full(4, self.v, np.float32)

    class FakeYOLO:
        def __init__(self, _w):
            pass

        def embed(self, paths, **_k):                   # 값 = 그 파일의 첫 바이트
            calls.extend(Path(p).name for p in paths)
            return [E(Path(p).read_bytes()[0]) for p in paths]

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=FakeYOLO))
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"\x0a")
    b.write_bytes(b"\x0b")
    w1, w2 = tmp_path / "one" / "best.pt", tmp_path / "two" / "best.pt"
    for w, data in ((w1, b"first"), (w2, b"second")):
        w.parent.mkdir()
        w.write_bytes(data)
    folder = tmp_path / "cache"
    folder.mkdir()
    cache = dr.cache_file(folder, w1, 64)
    assert cache != dr.cache_file(folder, w2, 64)                    # 같은 이름의 다른 가중치는 다른 캐시
    rows = [{"id": 1, "path": str(a)}, {"id": 2, "path": str(b)}]
    np.savez(cache, ids=np.array([1, 2]), emb=np.full((2, 4), 99, np.float32))     # 열쇠가 없는 옛 꼴
    dr.embeddings(rows, w1, 64, cache)
    assert sorted(calls) == ["a.jpg", "b.jpg"]                       # 옛 꼴은 쓰지 않았다
    calls.clear()
    dr.embeddings(rows, w1, 64, cache)
    assert calls == []                                               # 열쇠가 같으면 다시 재지 않는다
    a.write_bytes(b"\x0c\x0c")                                       # 그림을 바꿔 끼웠다(크기가 다르다)
    os.utime(a, ns=(10**18, 10**18))
    dr.embeddings(rows, w1, 64, cache)
    assert calls == ["a.jpg"]
    with np.load(cache, allow_pickle=False) as z:
        got = dict(zip(z["ids"].tolist(), z["emb"][:, 0].tolist()))
    assert got == {1: 0x0c, 2: 0x0b}


def test_domain_review_clears_only_its_own_sheets(cfg, store, add_image, monkeypatch):
    """시트 폴더에서는 이 도구가 짓는 이름(`<검사>_NN.jpg`)만 지운다 (3차 리뷰 P2-07) — 전에는 그 폴더의 jpg 를 모두 지웠다."""
    import yaml

    import domain_review as dr

    from PIL import Image

    for k in range(2):
        i = add_image(f"pic{k}.jpg", status="approved", size=(32, 24))
        pic = Path(store.get_image(i)["path"])
        pic.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (32, 24), (40 * k, 90, 20)).save(pic)
    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    out = cfg.db.parent / "dr"
    sheets = out / "sheets"
    sheets.mkdir(parents=True)
    check = next(iter(dr.CHECKS))
    (sheets / f"{check}_01.jpg").write_bytes(b"old sheet")
    (sheets / "holiday.jpg").write_bytes(b"someone else's")
    (sheets / f"{check}_notes.jpg").write_bytes(b"someone else's")
    monkeypatch.setattr(dr, "embeddings", lambda rows, *a: np.eye(len(rows), 4, dtype=np.float32))
    monkeypatch.setattr(sys, "argv", ["domain_review.py", "--config", str(cfg.path), "--out", str(out),
                                      "--emb-cache", str(cfg.db.parent / "emb")])
    dr.main()
    assert (out / "report.md").is_file()                             # 시트 단계까지 갔다
    assert not (sheets / f"{check}_01.jpg").exists() or (sheets / f"{check}_01.jpg").read_bytes() != b"old sheet"
    assert (sheets / "holiday.jpg").read_bytes() == b"someone else's"
    assert (sheets / f"{check}_notes.jpg").exists()


def test_domain_review_with_no_pictures_says_so(cfg, store, monkeypatch, capsys):
    """볼 이미지가 0장이면 임베딩을 쌓다(np.stack 빈 목록) ValueError 로 멈췄다(2026-12-18 Gemini 리뷰) — 이제 그렇게 말하고 끝낸다."""
    import yaml

    import domain_review as dr

    cfg.path.write_text(yaml.safe_dump(cfg.raw, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["domain_review.py", "--config", str(cfg.path), "--out", str(cfg.db.parent / "dr"),
                                      "--emb-cache", str(cfg.db.parent / "emb")])
    dr.main()
    assert "볼 이미지가 없습니다" in capsys.readouterr().out


def test_baseline_history_prints_a_record_measured_with_data(tmp_path, capsys):
    """`test_baseline --data <yaml>` 의 기록은 장·박스 수가 None 이다 — 그런 기록이 하나라도 있으면 `--history` 가 표를 그리다
    TypeError 로 멈췄다 (2026-12-12 리뷰). 모르는 수는 '-' 로 적는다."""
    import json

    import test_baseline

    base = {"weights_name": "best.pt", "sha256": "abcdef0123", "imgsz": 1280, "split": "test", "domain": "all",
            "domain_label": "전체", "map": 0.5, "classes": {"car": {"map": 0.6}}, "note": ""}
    hist = tmp_path / "history.jsonl"
    hist.write_text("\n".join(json.dumps({**base, "at": at, "images": n, "boxes": b})
                              for at, n, b in (("2026-12-01T10:00:00", 77, 900), ("2026-12-12T10:00:00", None, None)))
                    + "\n", encoding="utf-8")
    test_baseline.print_history(hist)
    rows = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("2026-12-")]
    assert len(rows) == 2 and "77" in rows[0] and "900" in rows[0]
    assert rows[1].split()[3:5] == ["-", "-"]


def test_baseline_camera_and_like_records_stay_out_of_the_tracked_history(tmp_path, capsys):
    """`--domains` 의 카메라 도메인(`cam:<키>`, 이름표 '카메라 <키>')과 `--like` 의 기록은 git 밖 파일에 쌓는다 — 12-18 전에는 전부
    runs/ 화이트리스트로 git 에 담기는 history.jsonl 에 써서, 새로 모은 카메라의 키(지명의 줄임말)가 자동 커밋으로 담길 수 있었다
    (Gemini 리뷰 P1). `--history` 는 둘 다 보여 준다."""
    import json

    import test_baseline

    key = "q" + "rs-k-0"                       # 지어낸 키를 이어 붙여 만든다(test_camera_key_privacy 가 이 파일을 본다)
    base = {"weights_name": "best.pt", "sha256": "abcdef0123", "imgsz": 1280, "split": "test", "map": 0.5,
            "classes": {"car": {"map": 0.6}}, "note": "", "images": 3, "boxes": 9, "at": "2026-12-18T10:00:00"}
    recs = [{**base, "domain": "all", "domain_label": "전체"},
            {**base, "domain": "kind:cctv", "domain_label": "형태 cctv"},
            {**base, "domain": f"cam:{key}", "domain_label": f"카메라 {key}"},
            {**base, "domain": "custom", "domain_label": f"조건 like=unlabeled/{key} not_like=None"}]
    shared, local = tmp_path / "history.jsonl", tmp_path / "history_local.jsonl"
    wrote = test_baseline.append_history(recs, shared, local)
    assert wrote == [(shared, 2), (local, 2)]
    assert key not in shared.read_text(encoding="utf-8")
    assert [json.loads(ln)["domain"] for ln in local.read_text(encoding="utf-8").splitlines()] == [f"cam:{key}", "custom"]
    test_baseline.print_history(shared, local)
    out = capsys.readouterr().out
    assert f"카메라 {key}" in out and "전체" in out
    # 두 자리 모두 저장소의 .gitignore 와 맞는다 — git 밖 파일은 무시되고(화이트리스트보다 뒤의 줄), 공유 기록은 담긴다
    assert test_baseline.HISTORY == "runs/test_baseline/history.jsonl"
    assert ignored_by_repo(test_baseline.LOCAL_HISTORY) and not ignored_by_repo(test_baseline.HISTORY)


def test_baseline_records_of_a_given_dataset_stay_out_of_git(tmp_path):
    """`--data <yaml>` 로 잰 기록(도메인 `data:<yaml 이름>`)도 git 밖 파일에 둔다 — 아무 세트나 줄 수 있어 이름표에 무엇이 들지 모르는데,
    전에는 공개 저장소에 담기는 history.jsonl 에 갔다(Gemini 2차 리뷰). 전체·형태·출처 기록은 그대로 공유 기록이다."""
    import json

    import test_baseline

    base = {"weights_name": "best.pt", "split": "test", "map": 0.5, "classes": {}, "at": "2026-12-19T10:00:00"}
    recs = [{**base, "domain": "all", "domain_label": "전체"},
            {**base, "domain": "data:place_subset.yaml", "domain_label": "데이터셋 place_subset.yaml"}]
    shared, local = tmp_path / "history.jsonl", tmp_path / "history_local.jsonl"
    assert test_baseline.append_history(recs, shared, local) == [(shared, 1), (local, 1)]
    assert "place_subset" not in shared.read_text(encoding="utf-8")
    assert json.loads(local.read_text(encoding="utf-8"))["domain"] == "data:place_subset.yaml"
    assert [test_baseline.record_is_local(d) for d in ("all", "kind:cctv", "data:x.yaml", "cam:x", "custom", "database")] \
        == [False, False, True, True, True, False]


def ignored_by_repo(rel: str) -> bool:
    """저장소 .gitignore 가 그 경로(파일)를 빼는가 — git 없이 마지막에 걸린 줄로 본다(`!` 는 되살림, '/' 로 시작하면 루트 기준,
    끝의 '/' 는 그 폴더 아래 전부, `**` 는 여러 단). 이 저장소가 runs/ 에 쓰는 꼴만 다룬다."""
    import fnmatch

    verdict = False
    for raw in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        neg = line.startswith("!")
        pat = line[1:] if neg else line
        if not pat.startswith("/"):
            continue                                            # 이 검사는 루트 기준 줄만 본다(runs/ 의 규칙은 다 그렇다)
        pat = pat[1:]
        if pat.endswith("/"):
            if neg:
                continue                                        # 폴더만 되살린다(`!/runs/**/`) — 그 안의 파일은 그대로
            hit = any(fnmatch.fnmatch("/".join(rel.split("/")[:i]), pat[:-1].replace("**", "*"))
                      for i in range(1, rel.count("/") + 1))
        else:
            hit = fnmatch.fnmatch(rel, pat.replace("**/", "*").replace("**", "*"))
        if hit:
            verdict = not neg
    return verdict


def test_label_qa_results_are_not_committed():
    """label_qa 의 기본 결과 폴더(runs/label_qa/<날짜>_<가중치>)는 이미지 경로 목록(candidates.csv·preds.jsonl)이라 git 에 담지
    않는다 — 12-18 전에는 runs/ 화이트리스트의 `*.csv`·`*.jsonl` 로 자동 커밋될 수 있었다(Gemini 리뷰 P1)."""
    for name in ("candidates.csv", "preds.jsonl", "meta.json", "claude_session/judged.csv"):
        assert ignored_by_repo(f"runs/label_qa/20261218_best/{name}"), name
    assert not ignored_by_repo("runs/a0b_1128/f0_results.csv")         # 다른 학습 기록은 그대로 담긴다


def test_prune_seed_json_puts_every_file_back_when_stopped_with_ctrl_c(tmp_path, monkeypatch):
    """json 을 하나씩 바꿔 넣는 도중 Ctrl+C(KeyboardInterrupt)로 멈춰도 이미 바꾼 json 을 떠 둔 원본으로 되돌리고 `.tmp` 도 지운다 —
    전에는 `except Exception` 이라 Ctrl+C 를 지나쳐 json 몇 개만 바뀐 채 남았다(4차 리뷰). 그림은 작은 진짜 JPEG(색을 달리)."""
    import json

    import yaml
    from PIL import Image

    import prune_seed_json as psj

    root = tmp_path / "seed_coco"
    files = []
    for k, sub in enumerate(("a", "b")):
        d = root / sub
        d.mkdir(parents=True)
        for j in range(2):
            Image.new("RGB", (16, 12), (40 * k + 10, 90 * j, 30)).save(d / f"p{j}.jpg")
        data = {"images": [{"id": i, "file_name": f"p{i}.jpg", "width": 16, "height": 12} for i in range(3)],   # p2 는 없다
                "annotations": [{"id": i, "image_id": i, "category_id": 1, "bbox": [1, 1, 4, 4]} for i in range(3)],
                "categories": [{"id": 1, "name": "car"}]}
        jf = d / "_annotations.coco.json"
        jf.write_text(json.dumps(data), encoding="utf-8")
        files.append(jf)
    before = {f: f.read_bytes() for f in files}
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"seed_coco": str(root)}}), encoding="utf-8")
    real, calls = psj.dump, []

    def stop_on_second(data, style):
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(data, style)

    monkeypatch.setattr(psj, "dump", stop_on_second)
    monkeypatch.setattr(sys, "argv", ["prune_seed_json.py", "--config", str(cfg), "--apply"])
    try:                                       # 새어 나온 KeyboardInterrupt 는 pytest 실행 전체를 멈춘다 — 이 테스트의 실패로 바꾼다
        psj.main()
    except KeyboardInterrupt:
        pytest.fail("Ctrl+C 가 되돌리기를 지나쳐 새어 나왔다")
    except SystemExit as exc:
        code = exc.code
    else:
        pytest.fail("멈추지 않았다")
    assert str(code).startswith("[중단] KeyboardInterrupt"), code
    assert {f: f.read_bytes() for f in files} == before                       # 첫 json 도 되돌렸다
    assert not list(root.rglob("*.tmp"))


@pytest.mark.parametrize("stuck", ["copy", "tmp"])
def test_prune_seed_json_keeps_putting_files_back_when_one_cannot_be(tmp_path, monkeypatch, stuck):
    """되돌리다 json 하나를 못 되돌리거나(잠긴 파일 — copy 실패) 임시 파일 하나를 못 지워도 나머지는 마저 되돌리고 치운 뒤, 손으로 고칠
    것을 이름으로 말하고 멈춘다 — 전에는 첫 실패에서 traceback 으로 멈춰 뒤의 json 은 고친 채, `.tmp` 는 남은 채였다(2026-12-21 Gemini
    묶음 21 P2). 그림은 작은 진짜 JPEG(색을 달리)."""
    import json
    import shutil

    import yaml
    from PIL import Image

    import prune_seed_json as psj

    root = tmp_path / "seed_coco"
    files = []
    for k, sub in enumerate(("a", "b", "c")):
        d = root / sub
        d.mkdir(parents=True)
        for j in range(2):
            Image.new("RGB", (16, 12), (40 * k + 10, 90 * j, 30)).save(d / f"p{j}.jpg")
        data = {"images": [{"id": i, "file_name": f"p{i}.jpg", "width": 16, "height": 12} for i in range(3)],   # p2 는 없다
                "annotations": [{"id": i, "image_id": i, "category_id": 1, "bbox": [1, 1, 4, 4]} for i in range(3)],
                "categories": [{"id": 1, "name": "car"}]}
        jf = d / "_annotations.coco.json"
        jf.write_text(json.dumps(data), encoding="utf-8")
        files.append(jf)
    before = {f: f.read_bytes() for f in files}
    cfg = tmp_path / "c.yaml"
    cfg.write_text(yaml.safe_dump({"data": {"seed_coco": str(root)}}), encoding="utf-8")
    real_dump, calls = psj.dump, []

    def stop_on_third(data, style):                   # a·b 를 바꿔 넣고 c 를 쓰는 도중 Ctrl+C — c 의 .tmp 는 만들어졌다
        calls.append(1)
        if len(calls) == 3:
            raise KeyboardInterrupt
        return real_dump(data, style)

    real_copy, real_unlink = shutil.copy2, Path.unlink

    def copy2(src, dst, *a, **k):
        if stuck == "copy" and Path(dst) == files[0]:
            raise PermissionError(13, "다른 프로그램이 연 파일", str(dst))
        return real_copy(src, dst, *a, **k)

    def unlink(self, *a, **k):
        if stuck == "tmp" and self.name.endswith(".tmp") and self.parent.name == "c":
            raise PermissionError(13, "다른 프로그램이 연 파일", str(self))
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(psj, "dump", stop_on_third)
    monkeypatch.setattr(psj.shutil, "copy2", copy2)
    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(sys, "argv", ["prune_seed_json.py", "--config", str(cfg), "--apply"])
    try:
        psj.main()
    except KeyboardInterrupt:
        pytest.fail("Ctrl+C 가 되돌리기를 지나쳐 새어 나왔다")
    except SystemExit as exc:
        said = str(exc.code)
    else:
        pytest.fail("멈추지 않았다")
    assert said.startswith("[중단] KeyboardInterrupt"), said
    assert "손으로 고칠 것" in said, said
    left = sorted(p.parent.name for p in root.rglob("*.tmp"))
    if stuck == "copy":
        assert files[1].read_bytes() == before[files[1]]                     # 뒤의 json 도 되돌렸다 — 전에는 고친 채
        assert files[0].read_bytes() != before[files[0]] and str(files[0]) in said and "1개만 되돌렸다" in said
        assert left == []                                                    # 임시 파일도 치웠다 — 전에는 남았다
    else:
        assert {f: f.read_bytes() for f in files} == before
        assert left == ["c"] and "지우지 못한 임시 파일" in said and ".tmp" in said


def test_baseline_hashes_pictures_without_reading_them_whole(tmp_path, monkeypatch):
    """test 지문(`split_fingerprint`·`data_split_fingerprint`)은 그림을 조각씩 읽어 잰다 — 전에는 `read_bytes()` 로 통째로 메모리에 올렸다
    (2026-12-21 Gemini 묶음 21 P2). 값은 통째로 잰 것과 같다 — 전에 적은 기록의 지문과 그대로 견준다."""
    import hashlib

    import yaml

    import test_baseline as tb

    data = _make_set(tmp_path / "set", ["car"], {"a": "0 0.5 0.5 0.1 0.1\n", "b": ""})
    spec = yaml.safe_load(data.read_text(encoding="utf-8"))
    items = [{"id": 1, "img": str(tmp_path / "set" / "images" / "test" / "a.jpg")},
             {"id": 2, "img": str(tmp_path / "set" / "images" / "test" / "b.jpg")}]
    whole = (tb.data_split_fingerprint(data, spec, "test"), tb.split_fingerprint(items))
    real = Path.read_bytes

    def no_whole_picture(self):
        if self.suffix == ".jpg":
            raise AssertionError(f"그림을 통째로 읽었다: {self.name}")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", no_whole_picture)
    assert (tb.data_split_fingerprint(data, spec, "test"), tb.split_fingerprint(items)) == whole
    pic = tmp_path / "set" / "images" / "test" / "a.jpg"
    assert tb.file_sha256(pic) == hashlib.sha256(real(pic)).digest()


@pytest.mark.parametrize("how", ["gone", "empty", "garbage"])
def test_mask_images_names_a_picture_it_cannot_read(tmp_path, monkeypatch, how):
    """그림이 없거나(np.fromfile 의 OSError) 비었거나(빈 버퍼 — cv2.imdecode 가 cv2.error) 그림이 아니면 traceback 대신 그 장의 id·
    까닭을 말하고 멈춘다 — 아무것도 안 바꾼다(4차 리뷰)."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    pic = tmp_path / "img" / "b.jpg"
    if how == "gone":
        pic.unlink()
    else:
        pic.write_bytes(b"" if how == "empty" else b"not a picture")
    monkeypatch.setattr(sys, "argv", ["mask_images.py", "--config", str(cfg), "--ids", f"{ids[0]}-{ids[2]}", "--rect",
                                      "0,0,10,10", "--apply"])
    with pytest.raises(SystemExit) as caught:
        mask_images.main()
    msg = str(caught.value.code)
    want = {"gone": "파일을 열지 못한다", "empty": "빈 파일이다", "garbage": "그림으로 읽지 못한다"}[how]
    assert msg.startswith(f"{ids[1]}: {want}") and "아무것도 바꾸지 않았다" in msg, msg
    assert [len(s.get_masks(i)) for i in ids] == [0, 0, 0]


def test_mask_images_preview_that_cannot_be_written_stops_before_any_change(tmp_path, monkeypatch):
    """대조 그림을 인코딩하지 못하거나 쓰지 못하면(없는 폴더) 그렇다고 말하고 넣기 전에 멈춘다 — 전에는 imencode 의 ok 를 보지 않았고
    쓰기 실패는 traceback 이었다(4차 리뷰)."""
    import mask_images

    s, cfg, ids = _mask_db(tmp_path)
    args = ["mask_images.py", "--config", str(cfg), "--ids", f"{ids[0]}-{ids[2]}", "--rect", "0,0,10,10", "--apply"]
    monkeypatch.setattr(sys, "argv", [*args, "--preview", str(tmp_path / "no" / "such" / "sheet.jpg")])
    with pytest.raises(SystemExit, match="대조 그림을 쓰지 못했다"):
        mask_images.main()
    monkeypatch.setattr(mask_images.cv2, "imencode", lambda *a, **k: (False, None))
    monkeypatch.setattr(sys, "argv", [*args, "--preview", str(tmp_path / "sheet.jpg")])
    with pytest.raises(SystemExit, match="대조 그림을 만들지 못했다"):
        mask_images.main()
    assert [len(s.get_masks(i)) for i in ids] == [0, 0, 0] and not (tmp_path / "sheet.jpg").exists()


# ------------------------------------------------- test_baseline 의 임시 조건·세트 지문 (2026-12-20 4차 전체 리뷰 P2-09·P2-10·P2-11)

def _approved_test_images(db, names: list[str]) -> dict[str, int]:
    """DB 에 test 로 배정된 승인 이미지를 넣는다 — names 는 그림 폴더 아래 상대 경로(장마다 색을 달리 한다)."""
    from autolabel.yolo_io import Box
    from PIL import Image

    store = Store(db)
    ids = {}
    for k, rel in enumerate(names):
        pic = db.parent.parent / "img" / rel
        pic.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (32, 24), (20 + 30 * k, 90, 200)).save(pic)
        store.ingest_batch([{"path": str(pic), "source": "seed", "width": 32, "height": 24, "status": "approved",
                             "boxes": [Box(0, 0.5, 0.5, 0.25, 0.25)]}])
        with store.connect() as con:
            ids[rel] = int(con.execute("SELECT id FROM images WHERE path=?", (str(pic),)).fetchone()[0])
    store.set_splits([(i, "test") for i in ids.values()])
    return ids


def test_baseline_like_matches_underscores_and_percents_literally(tmp_path):
    """`--like ab_test` 는 글자 그대로 찾는다 — `_` 는 LIKE 에서 아무 글자라 전에는 `abZtest.jpg` 도 골랐다(4차 전체 리뷰 P2-11). `%`·`\\`
    도 글자 그대로. 대소문자는 전처럼 가리지 않는다."""
    import test_baseline as tb
    from autolabel.config import Config

    db = tmp_path / "data" / "labeling.db"
    Store(db).set_classes(["car"])
    ids = _approved_test_images(db, ["ab_test.jpg", "abZtest.jpg", "p100%.jpg", "p1000.jpg", "AB_TEST2.jpg"])
    cfg = Config({"data": {"db": str(db)}}, tmp_path / "c.yaml")
    picked = lambda **kw: sorted(it["id"] for it in tb.build_split(cfg, "test", tmp_path / "out", **kw))   # noqa: E731
    assert picked(like="ab_test") == sorted([ids["ab_test.jpg"], ids["AB_TEST2.jpg"]])
    assert picked(like="100%") == [ids["p100%.jpg"]]
    assert ids["abZtest.jpg"] in picked(not_like="ab_test") and ids["ab_test.jpg"] not in picked(not_like="ab_test")
    assert tb.like_literal(r"a\_%") == r"a\\\_\%"


def test_baseline_like_records_are_compared_only_with_the_same_filter_and_images(tmp_path, monkeypatch, capsys):
    """임시 조건(`--like`·`--not-like`) 기록의 키에 조건·DB 의 해시를 넣고, 고른 이미지·정답의 지문이 같을 때만 '직전 기록' 과 견준다
    (4차 전체 리뷰 P2-10 — 전에는 모든 조건이 `custom` 하나라 `--like cars-A` 뒤의 `--like cars-B` 가 앞의 것과 견줬다). 경로 조각은
    키에 넣지 않는다(이름표에만, git 밖 기록)."""
    import json

    import test_baseline as tb

    run, asked = _data_run(tmp_path, monkeypatch, ["car"])
    db = tmp_path / "data" / "labeling.db"
    ids = _approved_test_images(db, ["cars-A/a.jpg", "cars-B/b.jpg"])

    def like(text):
        monkeypatch.setattr(sys, "argv", ["test_baseline.py", "--config", str(tmp_path / "conf.yaml"), "--weights",
                                          str(tmp_path / "w.pt"), "--like", text, "--out", str(tmp_path / "out")])
        tb.main()
        return "직전 기록" in capsys.readouterr().out

    assert like("cars-A") is False
    assert like("cars-B") is False                     # 다른 조건 — 견주지 않는다(전에는 cars-A 와 견줬다)
    assert like("cars-A") is True                      # 같은 조건·같은 이미지 — 견준다
    Store(db).set_boxes(ids["cars-A/a.jpg"], [])        # 같은 조건이지만 정답이 바뀌었다 — 다른 test 다
    assert like("cars-A") is False
    recs = [json.loads(ln) for ln in (tmp_path / "history_local.jsonl").read_text(encoding="utf-8").splitlines()]
    keys = [r["domain"] for r in recs]
    assert keys[0] == keys[2] == keys[3] != keys[1] and all(k.startswith("custom#") and "cars" not in k for k in keys)
    assert all(tb.record_is_local(k) for k in keys) and not (tmp_path / "history.jsonl").exists()
    fps = [r["data_fingerprint"] for r in recs]
    assert fps[0] == fps[2] != fps[3]


def test_baseline_dataset_fingerprint_reads_picture_bytes_and_labels_beside_pictures(tmp_path):
    """`--data` 세트의 지문 — 크기가 같은 다른 그림(빨강 → 파랑 BMP)과 `images/` 없이 그림 옆에 둔 라벨을 바꾸면 지문이 바뀐다(4차 전체
    리뷰 P2-09 — 전에는 그림을 크기로만 보고, `images/` 가 없으면 라벨을 보지 않았다). 라벨 자리는 Ultralytics `img2label_paths` 와 같다."""
    import test_baseline as tb
    from PIL import Image

    flat = tmp_path / "flat"
    flat.mkdir()
    Image.new("RGB", (8, 8), (255, 0, 0)).save(flat / "x.bmp")
    (flat / "x.txt").write_text("0 0.5 0.5 0.1 0.1\n", encoding="utf-8")
    data = flat / "data.yaml"
    spec = {"path": str(flat), "test": ".", "names": ["car"]}
    first, n = tb.data_split_fingerprint(data, spec, "test")
    assert n == 1
    Image.new("RGB", (8, 8), (0, 0, 255)).save(flat / "x.bmp")              # 크기가 같은 다른 그림
    second, _ = tb.data_split_fingerprint(data, spec, "test")
    (flat / "x.txt").write_text("0 0.4 0.5 0.1 0.1\n", encoding="utf-8")   # 그림 옆 라벨
    third, _ = tb.data_split_fingerprint(data, spec, "test")
    assert len({first, second, third}) == 3
    assert tb.data_split_fingerprint(data, spec, "test")[0] == third


class _Clock:
    """scheduled_stop 의 time 대역 — sleep 은 시계만 앞으로 돌린다(한 시간 기다리기를 바로 끝낸다)."""

    def __init__(self) -> None:
        self.now = 1_766_300_000.0

    def time(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s


@pytest.mark.parametrize("ends, stop_reply, want", [
    ("done", None, 0),
    ("error", None, 3),
    ("never", None, 4),
    ("unreachable", None, 1),
    ("done", 409, 5),
], ids=["done", "error", "timeout", "unreachable", "refused"])
def test_scheduled_stop_says_how_it_ended_in_its_exit_code(tmp_path, monkeypatch, ends, stop_reply, want):
    """2026-12-21 5차 전체 리뷰 P3-02 — 예약 중단은 멈춘 학습이 오류로 끝나도, 한 시간을 기다려도 안 끝나도 0 으로 끝나 작업 스케줄러가
    성공으로 보였다(중단 요청이 거절되면 traceback). 이제 끝 코드가 다르다(머리말의 표)."""
    import io
    import urllib.error

    import scheduled_stop as ss

    monkeypatch.setattr(ss, "LOG", tmp_path / "scheduled_stop.log")
    monkeypatch.setattr(ss, "time", _Clock())
    running = {"id": 7, "kind": "train", "status": "running", "progress": "3/10"}
    monkeypatch.setattr(ss, "current_job", lambda: (("", dict(running)), []))

    def api(path, method="GET"):
        if path.endswith("/stop"):
            if stop_reply:
                raise urllib.error.HTTPError(path, stop_reply, "Conflict", {}, io.BytesIO(b"{}"))
            return {"ok": True}
        raise AssertionError(path)

    def status(prefix, job_id):
        if ends == "unreachable":
            return None
        if ends == "never":
            return dict(running)
        return {**running, "status": ends, "error": "CUDA 오류" if ends == "error" else None}

    monkeypatch.setattr(ss, "api", api)
    monkeypatch.setattr(ss, "job_status", status)
    monkeypatch.setattr(ss.sys, "argv", ["scheduled_stop.py", "2026-01-01T00:00"])       # 지난 시각 — 바로 멈춘다
    assert ss.main() == want
    log = (tmp_path / "scheduled_stop.log").read_text(encoding="utf-8")
    assert "중단 요청" in log


class _Tabs:
    """프로젝트 탭 서버 흉내 — states 는 프로젝트마다 차례로 돌려줄 답(작업 사전·None·예외, 마지막 것은 되풀이)."""

    def __init__(self, states: dict[str, list] | None) -> None:
        self.states, self.stops, self.asked = states, [], 0

    def api(self, path: str, method: str = "GET"):
        import urllib.error

        if path == "/api/projects":
            if self.states is None:
                raise urllib.error.URLError("연결을 거부했습니다")
            return {"projects": [{"base": f"/p/{n}/"} for n in self.states]}
        name = path.split("/")[2]
        if path.endswith("/stop"):
            self.stops.append(path)
            self.states[name] = [{"id": 7, "kind": "train", "status": "done"}]
            return {"ok": True}
        self.asked += 1
        queue = self.states[name]
        got = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(got, Exception):
            raise got
        return got if "/api/jobs/" in path else {"job": got}


def _http_500():
    import io
    import urllib.error

    return urllib.error.HTTPError("/p/a/api/state", 500, "Internal Server Error", {}, io.BytesIO(b"{}"))


TRAINING = {"id": 7, "kind": "train", "status": "running", "progress": "3/10"}
SCANNED = {"id": 3, "kind": "scan", "status": "done"}


@pytest.mark.parametrize("states, want, stopped, said", [
    ({"a": [_http_500()]}, 1, 0, "/p/a (HTTP Error 500"),                          # 전에는 0
    ({"a": [TimeoutError("timed out")]}, 1, 0, "/p/a (timed out)"),                # 전에는 0
    ({"a": [_http_500()], "b": [SCANNED]}, 1, 0, "가장 최근 작업: /p/b scan done"),    # 전에는 '도는 학습이 없습니다' 라고 적고 0
    ({"a": [_http_500(), TimeoutError("timed out"), TRAINING]}, 0, 1, "중단 완료"),  # 잠깐이면 다시 봐서 멈춘다
    ({"a": [_http_500()], "b": [TRAINING]}, 0, 1, "중단 완료"),                     # 도는 학습을 찾았으면 못 읽은 곳은 상관없다
    ({"a": [SCANNED], "b": [None]}, 0, 0, "도는 학습이 없습니다"),
    ({"a": [None]}, 0, 0, "작업이 하나도 없습니다"),
    (None, 1, 0, "http://127.0.0.1:7860"),                                          # 서버가 없다
], ids=["500", "timeout", "500-with-an-idle-project", "recovers", "found-elsewhere", "idle", "no-job", "no-server"])
def test_scheduled_stop_does_not_report_success_when_it_could_not_look(tmp_path, monkeypatch, states, want, stopped, said):
    """2026-12-24 전체 리뷰 — 서버는 답하는데 학습 중인 프로젝트의 상태만 500·시간 초과면, 예약 중단이 그 오류를 버리고 '할 일이 없었다' 로 보아
    학습을 멈추지 못한 채 0(정상)으로 끝났다. 이제 못 읽은 곳이 있으면 몇 번 다시 보고, 그래도 못 읽으면 어디인지 적고 1 이다."""
    import copy

    import scheduled_stop as ss

    clock = _Clock()
    tabs = _Tabs(None if states is None else {k: [v if isinstance(v, Exception) else copy.deepcopy(v) for v in xs] for k, xs in states.items()})
    monkeypatch.setattr(ss, "LOG", tmp_path / "scheduled_stop.log")
    monkeypatch.setattr(ss, "time", clock)
    monkeypatch.setattr(ss, "api", tabs.api)
    monkeypatch.setattr(ss.sys, "argv", ["scheduled_stop.py", "2026-01-01T00:00"])
    began = clock.now
    assert ss.main() == want
    assert len(tabs.stops) == stopped and said in (tmp_path / "scheduled_stop.log").read_text(encoding="utf-8")
    if want == ss.UNREACHABLE:
        assert clock.now - began == sum(ss.RETRY_S)          # 바로 포기하지 않는다
    elif not stopped:
        assert clock.now == began                            # 다 읽었으면 기다리지 않는다


def test_scheduled_stop_refuses_a_time_it_cannot_read(tmp_path, monkeypatch):
    import scheduled_stop as ss

    monkeypatch.setattr(ss.sys, "argv", ["scheduled_stop.py", "내일 아침"])
    assert ss.main() == ss.USAGE
