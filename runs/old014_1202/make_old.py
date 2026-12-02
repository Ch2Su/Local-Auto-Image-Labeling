"""옛 CCTV 데이터(운영 가중치가 11-08 에 배운 세트)를 다시 만든다 — 2026-12-02, 사용자 'Objects365 → COCO → AI Hub 014 → 옛 CCTV
데이터 → 새 데이터 의 결과가 보고싶습니다'.

출처는 옛 데이터 검수 사본(`C:\\datasets\\lal_review_old`, README 참고)의 첫 백업 `backups\\labeling_20261123_143708.db` 다 — 사본을 만든
직후(14:37, 사용자가 고치기 전)라 보관 폴더의 `labeling.db.bak_owl_20261109_113205`(OWLv2 후보를 넣기 직전, responder·cone 박스 0)와
라벨이 같고 그림 경로만 이 PC 의 사본 자리로 고쳐져 있다. 승인 5,200장 = train 3,725 · val 729 · test 746 — 11-08 학습 때(5,203장)
보다 파일이 없어 뺀 3장이 적다(README).

그 DB 를 이 폴더 밖(`C:\\datasets\\old014_1202\\`)으로 복사해 프로젝트의 학습 세트 만들기(`trainer.build_dataset`)로 쓴다(원본 백업은
읽기만). 클래스는 DB 의 10개지만 responder·cone 박스가 없으니 data.yaml 의 이름을 앞 8개로 줄여 11-08 학습(nc 8)과 맞춘다.

  .venv\\Scripts\\python.exe runs\\old014_1202\\make_old.py
"""
import collections
import re
import shutil
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from autolabel.config import Config  # noqa: E402
from autolabel.store import Store  # noqa: E402
from autolabel.trainer import build_dataset  # noqa: E402

SRC_DB = Path(r"C:\datasets\lal_review_old\data\backups\labeling_20261123_143708.db")
OUT = Path(r"C:\datasets\old014_1202")
NC = 8


def config_for(out: Path, db: Path) -> Config:
    t = (REPO / "config.yaml").read_text(encoding="utf-8")
    cams = out / "cameras.yaml"
    cams.write_text("cameras: {}\n", encoding="utf-8")
    subs = [(r"(?m)^  db: .*$", "  db: " + db.as_posix()),
            (r"(?m)^  dataset: data/visible/dataset$", "  dataset: " + (out / "dataset").as_posix()),
            (r"(?m)^  keep: \d+", "  keep: 0")]
    for pat, rep in subs:
        t, n = re.subn(pat, rep, t, count=1)
        assert n == 1, pat
    t, n = re.subn(r"(?m)^  cameras: .*$", "  cameras: " + cams.as_posix(), t, count=1)
    if n == 0:
        t, n = re.subn(r"(?m)^data:\n", "data:\n  cameras: " + cams.as_posix() + "\n", t, count=1)
    assert n == 1
    p = out / "config.yaml"
    p.write_text(t, encoding="utf-8")
    c = Config.load(p)
    assert Path(c.db) == db and Path(c.dataset) == out / "dataset"
    return c


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    db = OUT / "labeling.db"
    if db.exists():
        print(f"{db} 가 이미 있습니다 — 지우고 다시 돌리세요"); return 1
    ro = sqlite3.connect(f"file:{SRC_DB.as_posix()}?mode=ro", uri=True)
    n = dict(((s, sp), c) for s, sp, c in ro.execute("SELECT status, split, count(*) FROM images GROUP BY 1, 2"))
    late = ro.execute("SELECT count(*) FROM boxes b JOIN images i ON i.id = b.image_id "
                      "WHERE i.status = 'approved' AND b.cls >= ?", (NC,)).fetchone()[0]
    ro.close()
    assert n[("approved", "train")] == 3725 and n[("approved", "val")] == 729, n
    assert late == 0, f"승인 이미지에 {NC}번 이후 클래스 박스가 {late}개"
    shutil.copy2(SRC_DB, db)
    rep = build_dataset(config_for(OUT, db), Store(db))
    print(rep.summary().split("\n  카메라별")[0])
    y = OUT / "dataset" / "data.yaml"
    lines, out, skip = y.read_text(encoding="utf-8").splitlines(), [], False
    for ln in lines:                                         # names 의 8·9 줄만 뺀다
        m = re.match(r"^\s+(\d+):", ln)
        if m and int(m.group(1)) >= NC:
            continue
        out.append(ln)
    y.write_text("\n".join(out) + "\n", encoding="utf-8")
    cnt = collections.Counter()
    for split in ("train", "val", "test"):
        d = OUT / "dataset" / "labels" / split
        cnt[split] = len(list(d.glob("*.txt"))) if d.is_dir() else 0
    print("라벨 파일:", dict(cnt))
    print(y.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
