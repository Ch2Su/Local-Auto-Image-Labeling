#!/usr/bin/env bash
# Stage 1 I 팔 — fold 마다 칠하지 않은 세트(make_sets.py)로 wsl/train_ignore.py 를 돌린다. 레시피는 A0b(P 팔)와 같다:
# COCO yolo26m · 1280 · batch 5 · 100 epoch · save_period 없음. 평가는 last.pt(val 은 11-27 test 그룹 — 보기만).
#   bash train_folds.sh <GPU> <fold> [<fold> …]            예) bash train_folds.sh 1 0 2 4
#   EPOCHS=3 NAME_SUFFIX=_smoke bash train_folds.sh 1 0    연기 시험
# 결과: ~/new_env/yolo/runs_cmp/ign_f<N><접미>/, 로그는 그 옆 .log
set -euo pipefail
GPU="$1"; shift
export CUDA_VISIBLE_DEVICES="$GPU" YOLO_AUTOINSTALL=false
REPO=/mnt/c/local_auto_labeling
PY="$HOME/miniconda3/envs/yolo_final/bin/python"
RUNS="$HOME/new_env/yolo/runs_cmp"
EPOCHS="${EPOCHS:-100}"
SUF="${NAME_SUFFIX:-}"
HYP="epochs=$EPOCHS batch=5 imgsz=1280 patience=120 seed=0 pretrained=true amp=true cos_lr=true box=7.5 cls=1.5 dfl=1.5 close_mosaic=10 hsv_h=0.015 hsv_s=0.7 hsv_v=0.4 fliplr=0.5 flipud=0.0"
mkdir -p "$RUNS"
for f in "$@"; do
  SRC="/mnt/c/datasets/ignore_1128/f$f/dataset"
  D="$HOME/datasets/ign_f$f"
  bash "$REPO/wsl/sync_dataset.sh" "$SRC" "$D" > /dev/null
  mkdir -p "$D/ignore_boxes"                      # sync_dataset.sh 는 images·labels·ignore 만 옮긴다
  rsync -a --delete "$SRC/ignore_boxes"/ "$D/ignore_boxes"/
  echo "fold $f 시작 (GPU $GPU, epochs $EPOCHS) $(date +%H:%M:%S) — 영역 파일 $(find "$D/ignore_boxes/train" -name '*.txt' | wc -l)개"
  if "$PY" "$REPO/wsl/train_ignore.py" --project "$RUNS" --name "ign_f$f$SUF" --data "$D/data.yaml" \
       --model "$REPO/weights/yolo26m.pt" --workers 8 --cache ram --hyp $HYP > "$RUNS/ign_f$f$SUF.log" 2>&1; then
    echo "fold $f 끝 $(date +%H:%M:%S) — $(ls "$RUNS/ign_f$f$SUF/weights/")"
  else
    echo "fold $f 실패 — $RUNS/ign_f$f$SUF.log"; tail -8 "$RUNS/ign_f$f$SUF.log"; exit 1
  fi
done
