"""AI Hub 553 크롭을 학습에 더한 팔과 안 더한 팔을 같은 OOF 로 견준다(2026-12-03 — docs/experiments.md 'AI Hub 553 크롭을 학습에 더하기').

미리 정한 통과 기준(그 절): 같은 씨앗의 없이 → 있이에서 ① responder 맞힘 +6 이상 ② responder 가 아닌 크롭을 responder 로 본 수 증가 5 이하
③ OOF 정확도 하락 1%p 이내. responder 32개는 `our_responder_types.csv`(Claude 의 시트 눈짐작)로 553 이 다루는 차종(in_553=1)과 아닌 것으로
나눠 센다. responder 맞힘의 짝 비교는 정확 McNemar(어긋난 짝만).

인자: 크롭 세트 폴더, 짝들 `없이:있이` (예: b5n_s0:b5n553_s0). 결과는 화면과 `compare_553.json`(이 파일 옆).
"""

from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(crops: Path, name: str) -> dict[str, dict]:
    with open(crops / "runs" / name / "oof.csv", encoding="utf-8", newline="") as f:
        return {r["crop"]: r for r in csv.DictReader(f) if r["fold"] != "test"}


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def stats(oof: dict[str, dict], types: dict[str, dict]) -> dict:
    rows = list(oof.values())
    resp = [r for r in rows if r["cls"] == "responder"]
    hit = {r["crop"] for r in resp if r["pred"] == "responder"}
    fp = [r for r in rows if r["cls"] != "responder" and r["pred"] == "responder"]
    inn = [r for r in resp if types.get(r["crop"], {}).get("in_553") == "1"]
    by_type = {}
    for r in resp:
        t = types.get(r["crop"], {}).get("type", "?")
        by_type.setdefault(t, [0, 0])
        by_type[t][1] += 1
        by_type[t][0] += r["pred"] == "responder"
    wrong_to = {}
    for r in resp:
        if r["pred"] != "responder":
            wrong_to[r["pred"]] = wrong_to.get(r["pred"], 0) + 1
    fp_from = {}
    for r in fp:
        fp_from[r["cls"]] = fp_from.get(r["cls"], 0) + 1
    return {"n": len(rows), "acc": round(sum(r["pred"] == r["cls"] for r in rows) / len(rows), 4),
            "resp_n": len(resp), "resp_hit": len(hit), "hit_set": sorted(hit),
            "in553_hit": sum(r["crop"] in hit for r in inn), "in553_n": len(inn),
            "other_hit": len(hit) - sum(r["crop"] in hit for r in inn), "other_n": len(resp) - len(inn),
            "fp": len(fp), "fp_from": fp_from, "resp_wrong_to": wrong_to, "by_type": by_type}


def main() -> int:
    crops = Path(sys.argv[1])
    with open(HERE / "our_responder_types.csv", encoding="utf-8", newline="") as f:
        types = {r["crop"]: r for r in csv.DictReader(f)}
    out = {}
    for pair in sys.argv[2:]:
        a, b = pair.split(":")
        A, B = read(crops, a), read(crops, b)
        if set(A) != set(B):
            raise SystemExit(f"[중단] {a} 와 {b} 의 OOF 크롭이 다릅니다")
        sa, sb = stats(A, types), stats(B, types)
        only_b = len(set(sb["hit_set"]) - set(sa["hit_set"]))
        only_a = len(set(sa["hit_set"]) - set(sb["hit_set"]))
        d_hit, d_fp, d_acc = sb["resp_hit"] - sa["resp_hit"], sb["fp"] - sa["fp"], sb["acc"] - sa["acc"]
        crit = {"① responder +6 이상": d_hit >= 6, "② 잘못 responder +5 이하": d_fp <= 5, "③ 정확도 −1%p 이내": d_acc >= -0.01}
        out[pair] = {"without": {k: v for k, v in sa.items() if k != "hit_set"}, "with": {k: v for k, v in sb.items() if k != "hit_set"},
                     "d_hit": d_hit, "d_fp": d_fp, "d_acc": round(d_acc, 4), "only_with": only_b, "only_without": only_a,
                     "mcnemar_p": round(mcnemar(only_a, only_b), 4), "criteria": crit, "pass": all(crit.values())}
        print(f"\n== {a} → {b}")
        for tag, s in (("없이", sa), ("있이", sb)):
            print(f"  {tag}: 정확도 {s['acc']:.4f} · responder {s['resp_hit']}/{s['resp_n']}"
                  f" (553 차종 {s['in553_hit']}/{s['in553_n']} · 그 밖 {s['other_hit']}/{s['other_n']})"
                  f" · 잘못 responder {s['fp']} {s['fp_from']} · responder 를 놓친 곳 {s['resp_wrong_to']}")
            print(f"        차종별 맞힘/수 {s['by_type']}")
        print(f"  차: responder {d_hit:+d} (있이만 {only_b} · 없이만 {only_a}, McNemar p = {out[pair]['mcnemar_p']}) · 잘못 responder {d_fp:+d}"
              f" · 정확도 {d_acc:+.4f} → {'통과' if out[pair]['pass'] else '미달'} {crit}")
    (HERE / "compare_553.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
