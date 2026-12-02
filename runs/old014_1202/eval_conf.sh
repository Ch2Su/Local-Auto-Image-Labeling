#!/usr/bin/env bash
# fold 별 last.pt 를 그 fold 의 val(학습에서 뺀 카메라)에 conf 0.25 로 재서 놓침·헛 박스·오분류(혼동 행렬)를 남긴다 (2026-12-02,
# 사용자 '네. 재주세요' — 640 과 1280 둘 다). mAP 는 학습 로그의 마지막 epoch val 과 같은 것을 다시 재는 셈이고, 여기서 볼 것은 at_conf.
#   bash eval_conf.sh <GPU> [<fold> …]        (기본 fold 0–4)
# 팔: coco_s1 = COCO 출발 seed 1 · p014 = AI Hub 014 사전학습 출발 · oc = COCO → 옛 CCTV → 새 · op = 014 → 옛 CCTV → 새.
# COCO seed 0 과 운영 m 출발(A0b′)의 fold 가중치는 남아 있지 않다.
# 결과: <저장소>/runs/old014_1202/eval_conf.jsonl (한 줄 = 가중치 × 입력 크기, note 에 팔·fold)
# 2026-12-03: ARMS='이름:가중치 폴더 앞머리 …' 로 팔을 바꿀 수 있다(앞머리 뒤에 fold 번호가 붙는다). VisDrone 출발(사용자가 받아 준
#   Hugging Face 가중치를 다시 저장한 models/pre_visdrone_y26m1280.pt — train_folds.sh MODEL=… PREFIX=pvis):
#   ARMS="pvis:$HOME/new_env/yolo/runs_cmp/pvis_f" bash eval_conf.sh 1
set -euo pipefail
GPU="$1"; shift
FOLDS="${*:-0 1 2 3 4}"
REPO="${REPO:-$(cd "$(dirname "$0")/../.." && pwd)}"
PY="${PY:-$HOME/miniconda3/envs/yolo_final/bin/python}"
Y="$HOME/new_env/yolo"
OUT="$REPO/runs/old014_1202/eval_conf.jsonl"
ARMS="${ARMS:-coco_s1:$Y/runs_cmp_g0/a0b_s1_f p014:$Y/runs_cmp_g1/p014_f oc:$Y/runs_old014/oc/oc_f op:$Y/runs_old014/op/op_f}"
export CUDA_VISIBLE_DEVICES="$GPU" YOLO_AUTOINSTALL=false
for f in $FOLDS; do
  D="$HOME/datasets/a0b_f$f/data.yaml"
  for arm in $ARMS; do
    name="${arm%%:*}"; W="${arm#*:}$f/weights/last.pt"
    [ -f "$W" ] || { echo "없음: $W"; exit 1; }
    echo "fold $f $name $(date +%H:%M:%S)"
    "$PY" "$REPO/wsl/eval_test.py" --weights "$W" --data "f$f=$D" --imgsz 640 1280 --split val --conf 0.25 --iou 0.6 \
      --device 0 --project /tmp/eval_conf_1202 --note "$name f$f" --out "$OUT" > "/tmp/eval_conf_${name}_f$f.log" 2>&1 \
      || { echo "실패 — /tmp/eval_conf_${name}_f$f.log"; tail -5 "/tmp/eval_conf_${name}_f$f.log"; exit 1; }
  done
done
echo "끝 $(date +%H:%M:%S) — $OUT"
