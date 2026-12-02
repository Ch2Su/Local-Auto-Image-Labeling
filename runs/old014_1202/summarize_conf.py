"""eval_conf.sh 의 결과(eval_conf.jsonl)를 팔 × 입력 크기로 모은다 (2026-12-02).

fold 다섯의 val 은 서로 겹치지 않는 카메라라, 다섯을 더하면 291장을 한 번씩 잰 셈이다(각 장은 그 장을 안 본 모델로). 승인 383장
가운데 test 로 뺀 44장과 차량 크롭이 없어 늘 train 인 48장은 어느 val 에도 없다(runs/a0b_1128/make_folds.py — 12-02 에 고침, 전에는
'383장 전체' 라고 적었다).
conf 0.25 · 짝 IoU 0.45 의 혼동 행렬(eval_test.py `at_conf.matrix` — [예측][정답], 끝 = 배경)을 더해:
  전체: 맞음·놓침·헛 박스·클래스 틀림
  클래스별: 정답 수·맞음·놓침·다른 클래스로·헛 박스·다른 클래스 정답을 이 클래스로
  responder 의 행·열 전체(어느 클래스와 헷갈리나)

  .venv\\Scripts\\python.exe runs\\old014_1202\\summarize_conf.py [eval_conf.jsonl]
"""
import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ["coco_s1", "p014", "oc", "op", "pvis"]
ARM_NAME = {"coco_s1": "COCO 출발(seed 1)", "p014": "014 출발", "oc": "COCO→옛→새", "op": "014→옛→새",
            "pvis": "VisDrone 출발"}   # pvis: 2026-12-03 — eval_conf.sh 머리말의 ARMS 예


def main() -> int:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "eval_conf.jsonl"
    recs = [json.loads(ln) for ln in src.read_text(encoding="utf-8").splitlines() if ln.strip()]
    acc = {}          # (arm, imgsz) → 행렬 합
    folds = collections.defaultdict(set)
    names = None
    for r in recs:
        arm, fold = r["note"].split()
        a = r["at_conf"]
        assert (a["conf"], a["match_iou"]) == (0.25, 0.45), r["note"]
        if names is None:
            names = a["matrix_names"]
        assert a["matrix_names"] == names
        key = (arm, r["imgsz"])
        if fold in folds[key]:
            raise SystemExit(f"같은 fold 가 두 번: {key} {fold}")
        folds[key].add(fold)
        m = a["matrix"]
        if key not in acc:
            acc[key] = [[0] * len(m) for _ in m]
        for i, row in enumerate(m):
            for j, v in enumerate(row):
                acc[key][i][j] += v
    nc = len(names) - 1
    bg = nc
    print("fold:", {f"{k[0]} {k[1]}": len(v) for k, v in folds.items()})
    print("\n## 전체 (fold 다섯 합)\n")
    print("| 팔 | 크기 | 정답 | 맞음 | 놓침 | 클래스 틀림 | 헛 박스 |")
    print("|---|---|---|---|---|---|---|")
    for arm in ARMS:
        for sz in (640, 1280):
            m = acc.get((arm, sz))
            if m is None:
                continue
            gt = sum(m[i][j] for i in range(nc + 1) for j in range(nc))
            hit = sum(m[c][c] for c in range(nc))
            miss = sum(m[bg][c] for c in range(nc))
            wrong = sum(m[i][j] for i in range(nc) for j in range(nc) if i != j)
            false = sum(m[i][bg] for i in range(nc))
            print(f"| {ARM_NAME[arm]} | {sz} | {gt} | {hit} | {miss} | {wrong} | {false} |")
    print("\n## 클래스별 — 정답 / 맞음 / 놓침 / 다른 클래스로 / 헛 박스 / 남의 정답을 이 클래스로\n")
    for c in range(nc):
        print(f"\n### {names[c]}\n")
        print("| 팔 | 크기 | 정답 | 맞음 | 놓침 | 다른 클래스로 | 헛 박스 | 남의 정답을 이것으로 |")
        print("|---|---|---|---|---|---|---|---|")
        for arm in ARMS:
            for sz in (640, 1280):
                m = acc.get((arm, sz))
                if m is None:
                    continue
                gt = sum(m[i][c] for i in range(nc + 1))
                other = {names[k]: m[k][c] for k in range(nc) if k != c and m[k][c]}
                into = {names[k]: m[c][k] for k in range(nc) if k != c and m[c][k]}
                fmt = lambda d: ", ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda kv: -kv[1])) or "0"
                print(f"| {ARM_NAME[arm]} | {sz} | {gt} | {m[c][c]} | {m[bg][c]} | {fmt(other)} | {m[c][bg]} | {fmt(into)} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
