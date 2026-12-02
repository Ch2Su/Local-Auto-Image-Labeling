#!/usr/bin/env bash
# 출발 가중치 → 옛 CCTV 데이터(11-08 운영 가중치와 같은 레시피) → 새 데이터 5-fold 를 한 GPU 에서 차례로 돌린다 (2026-12-02).
#   bash run_chain.sh <GPU> <이름> <출발 가중치>
#     예) bash run_chain.sh 1 op ~/new_env/yolo/runs_cmp/pre014_m640/weights/best.pt   # Obj365 → COCO → 014 → 옛 → 새
#         bash run_chain.sh 0 oc /mnt/c/local_auto_labeling/weights/yolo26m.pt         # Obj365 → COCO → 옛 → 새 (대조 — 운영 가중치 다시 만들기)
# 옛 데이터 세트는 make_old.py 가 C:\datasets\old014_1202\dataset 에 만든 것. 옛 단계는 11-08 학습(runs/compare_1108/y26m_8cls_args.yaml)
# 과 같게 640 · batch 10 · 100 epoch · seed 0 · close_mosaic 10 · cos_lr · cache ram 이고, fold 는 runs/a0b_1128/train_folds.sh(1280 · batch 5 ·
# 100 epoch · seed 0) 에 옛 단계의 best.pt 를 준다 — 운영 m 출발(A0b′)이 운영 가중치 = 그 학습의 best.pt 에서 출발한 것과 같게.
# 결과: ~/new_env/yolo/runs_old014/<이름>_old/ (옛 단계), ~/new_env/yolo/runs_old014/<이름>_f<N>/ (fold). 멈추기: touch ~/new_env/yolo/runs_old014/<이름>/STOP
set -euo pipefail
GPU="$1"; TAG="$2"; START="$3"
REPO=/mnt/c/local_auto_labeling
PY="$HOME/miniconda3/envs/yolo_final/bin/python"
RUNS="$HOME/new_env/yolo/runs_old014/$TAG"     # 이름마다 정지 파일 자리를 가른다
D="$HOME/datasets/old014_$TAG"                 # 두 GPU 가 같은 세트의 라벨 캐시를 함께 쓰지 않게 따로 복사
export CUDA_VISIBLE_DEVICES="$GPU" YOLO_AUTOINSTALL=false
[ -f "$START" ] || { echo "출발 가중치가 없습니다: $START"; exit 1; }
mkdir -p "$RUNS"
bash "$REPO/wsl/sync_dataset.sh" "$(wslpath -u 'C:\datasets\old014_1202\dataset')" "$D" > /dev/null
HYP="epochs=100 batch=10 imgsz=640 patience=120 seed=0 pretrained=true amp=true cos_lr=true box=7.5 cls=1.5 dfl=1.5 close_mosaic=10 hsv_h=0.015 hsv_s=0.7 hsv_v=0.4 fliplr=0.5 flipud=0.0"
echo "옛 단계 시작 (GPU $GPU, $TAG, $(basename "$START")) $(date +%H:%M:%S)"
LOG="$RUNS/${TAG}_old.log"
"$PY" "$REPO/wsl/train_wsl.py" --project "$RUNS" --name "${TAG}_old" --data "$D/data.yaml" \
  --model "$START" --workers 8 --cache ram --bare --hyp $HYP > "$LOG" 2>&1 || { echo "옛 단계 실패 — $LOG"; tail -5 "$LOG"; exit 1; }
grep -q '^STOPPED=1' "$LOG" && { echo "옛 단계가 정지 파일로 멈췄습니다 — fold 는 시작하지 않습니다"; exit 2; }
W="$RUNS/${TAG}_old/weights/best.pt"
[ -f "$W" ] || { echo "옛 단계 best.pt 가 없습니다: $W"; exit 1; }
echo "옛 단계 끝 $(date +%H:%M:%S)"
MODEL="$W" PREFIX="$TAG" SEED=0 RUNS="$RUNS" DST_ROOT="$HOME/datasets/folds_$TAG" \
  bash "$REPO/runs/a0b_1128/train_folds.sh" "$GPU" 0 1 2 3 4
echo "모두 끝 $(date +%H:%M:%S)"
