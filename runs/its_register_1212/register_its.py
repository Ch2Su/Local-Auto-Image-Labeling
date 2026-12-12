"""ITS 돌발 영상(`tools/its_incident_clips.py` 가 받은 것)의 카메라를 `cameras.yaml` 에 `its-<번호>` 로 등록한다 (2026-12-12, docs/next.md 7번).

받은 날짜 폴더(`data/visible/its/clips/<날짜>/`)의 `manifest.jsonl`(카메라 번호·이름)과 `review_*.tsv`(사람이 본 '현장 보임' O/X)를 읽어,
아직 등록되지 않은 번호를 `provenance.add_camera` 로 하나씩 더한다(검수 화면의 카메라 등록과 같은 함수 — 파일을 통째로 다시 쓰지 않고
덧붙이며, 쓰기 전 파일을 DB 폴더의 `backups/` 에 남긴다). **기본은 보기만**이고 `--apply` 때만 쓴다. 분할(`split:`)은 비워 둔다(자동 —
카메라째 한 분할). 고정은 사용자가 정한다(루트 CLAUDE.md '다음에 할 일'). `add_camera` 가 한 대마다 등록 파일 사본을 뜨니 N대를
더하면 `backups/cameras_<시각>*.yaml` 이 N개 생긴다(맨 앞 것이 등록 전 — 12-12 에 50대를 이것으로 등록했다).

번호가 날마다 같은 카메라를 가리키는지는 12-12 에 봤다 — 세 날(11-24·12-10·12-12) 52개 영상의 번호가 12-12 목록에서도 같은 이름·좌표(5m 안)다.
등록 파일의 place 에는 실제 지명(ITS 의 카메라 이름)이 들어간다 — 그 파일은 git 밖이다. 이 스크립트는 지명을 찍지 않는다(번호·수만).

    .venv\\Scripts\\python.exe runs\\its_register_1212\\register_its.py               # 보기만
    .venv\\Scripts\\python.exe runs\\its_register_1212\\register_its.py --visible     # 현장이 보인 영상의 카메라만
    .venv\\Scripts\\python.exe runs\\its_register_1212\\register_its.py --apply
"""
import argparse
import csv
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from autolabel.config import Config  # noqa: E402
from autolabel.provenance import add_camera, key_problem, load_cameras  # noqa: E402

RIGHTS = "ITS(국가교통정보센터) CCTV Open API — 밖(Runpod·git 등)으로 올리기 전에 물을 것"


def video_size(path: Path) -> str:
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()
    return f"{w}x{h}" if w and h else ""


def collect(clips: Path) -> dict[str, dict]:
    """번호 → {place, road, days, visible(O/X/?), resolution}. 같은 번호가 여러 날이면 날짜를 모으고 하나라도 O 면 O."""
    cams: dict[str, dict] = {}
    for day in sorted(p for p in clips.iterdir() if p.is_dir() and (p / "manifest.jsonl").exists()):
        seen = {}
        for tsv in day.glob("review_*.tsv"):
            with open(tsv, encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f, delimiter="\t"):
                    seen[str(r["its_id"]).removeprefix("its-")] = (r.get("visible") or "?").strip()
        for line in (day / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            num = str(r["its_id"]).removeprefix("its-")
            c = cams.setdefault(num, {"place": r["place"], "road": r["road"], "days": [], "visible": "?", "resolution": ""})
            if c["place"] != r["place"]:
                raise SystemExit(f"[중단] 번호 {num} 의 카메라 이름이 날마다 다릅니다 — 번호가 같은 카메라라고 볼 수 없다")
            c["days"].append(day.name)
            v = seen.get(num, "?")
            if v == "O" or c["visible"] == "?":
                c["visible"] = v if c["visible"] != "O" else "O"
            if not c["resolution"]:
                clip = day / Path(r["file"]).name
                if clip.exists():
                    c["resolution"] = video_size(clip)
    return cams


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(REPO / "config.yaml"))
    ap.add_argument("--clips", default=None, help="기본: <DB 폴더>/its/clips")
    ap.add_argument("--visible", action="store_true", help="사람이 '현장 보임'(O)으로 본 영상의 카메라만")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    cfg = Config.load(args.config)
    clips = Path(args.clips) if args.clips else cfg.db.parent / "its" / "clips"
    cams = collect(clips)
    registered = load_cameras(cfg.cameras)
    todo = []
    for num, c in sorted(cams.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        key = f"its-{num.lower()}"
        if args.visible and c["visible"] != "O":
            continue
        if key_problem(key):
            print(f"[건너뜀] 키 꼴이 안 맞음: {key} — {key_problem(key)}")
            continue
        if key in registered:
            continue
        todo.append((key, c))
    roads = {}
    for _, c in todo:
        roads[c["road"]] = roads.get(c["road"], 0) + 1
    print(f"영상 폴더의 카메라 {len(cams)}대 · 이미 등록 {sum(1 for n in cams if f'its-{n.lower()}' in registered)}대 · "
          f"등록할 것 {len(todo)}대 (현장 보임 {sum(1 for _, c in todo if c['visible'] == 'O')}) · 도로 {roads}")
    for key, c in todo:
        print(f"  {key}  보임 {c['visible']}  {c['resolution'] or '?'}  {c['road']}  {','.join(c['days'])}")
    if not args.apply:
        print("보기만 했다 — 등록하려면 --apply")
        return
    for key, c in todo:
        note = f"ITS 돌발 영상 {','.join(c['days'])} · 현장 보임 {c['visible']} · 도로 {c['road']}"
        add_camera(cfg.cameras, key, {"kind": "cctv", "place": c["place"], "mount": "unknown",
                                      "resolution": c["resolution"], "rights": RIGHTS, "note": note},
                   backup_dir=cfg.db.parent / "backups")
    after = load_cameras(cfg.cameras)
    print(f"등록했다 — {sum(1 for k, _ in todo if k in after)}/{len(todo)}대, 등록 파일의 카메라 {len(registered)} → {len(after)}")


if __name__ == "__main__":
    main()
