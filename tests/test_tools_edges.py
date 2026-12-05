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


@pytest.mark.parametrize("literal", ["2.5", "'car'"])
def test_build_split_stops_before_clearing_when_a_box_class_number_is_not_an_integer(tmp_path, monkeypatch, literal):
    """test 세트도 학습 세트와 같다 — 앱 밖에서 클래스 번호에 정수가 아닌 값을 쓴 박스를, 전에는 결과 폴더를 비운 뒤 2.5 는 test
    라벨에 '2.5 …' 줄로 그대로 쓰고, 글자는 도중의 TypeError 로 반쯤 쓴 폴더를 남겼다(2026-12-05 5935117 독립 검증 x-1). 이제
    비우기 전에 그 이미지 id 와 찾는 SQL 을 말하고 멈춘다."""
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
    s.set_splits([(i, "test")])
    out = tmp_path / "made"
    assert len(tb.build_split(cfg, "test", out)) == 1                       # 지난번 결과 — 이 도구의 표식이 있다
    before = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}
    with s.connect() as con:
        con.execute(f"INSERT INTO boxes(image_id, cls, cx, cy, w, h, origin) VALUES (?, {literal}, 0.5, 0.5, 0.2, 0.2, 'human')", (i,))
    with pytest.raises(SystemExit, match=rf"\[중단\] 클래스 번호가 정수가 아닌 박스가 1개 있어 test 세트를 만들지 않고 멈췄습니다.*id: {i}\."):
        tb.build_split(cfg, "test", out)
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
