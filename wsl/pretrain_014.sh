#!/usr/bin/env bash
# AI Hub '객체 분할용 한국형 비전 데이터' 로 사전학습 (2026-11-30 — 세트는 tools/build_aihub014_pretrain.py, 기록은
# docs/provenance.md 의 같은 이름 절). COCO yolo26m 에서 출발해 이 데이터의 클래스 그대로 학습하고, 그 가중치를 우리 데이터
# 미세조정의 출발점으로 견준다.
#
#   bash <저장소>/wsl/pretrain_014.sh sync            # 세트를 WSL 홈으로 복사 (한 번 — 약 35GB, ext4.vhdx 가 그만큼 는다)
#   bash <저장소>/wsl/pretrain_014.sh train [인자…]   # 학습 (인자는 train_wsl.py 로 그대로 — 예: --stop-at 1, --dry-run)
#   bash <저장소>/wsl/pretrain_014.sh resume          # 정지 파일로 멈춘 것을 잇는다
#   touch ~/new_env/yolo/runs_cmp/STOP                # 멈추기 (다음 배치에서 멈추고 resume.pt 를 남긴다)
#
# 결과는 ~/new_env/yolo/runs_cmp/<RUN_NAME> — 웹 UI 'WSL 이어하기' 가 집어 가지 않게 비교 학습 자리에 둔다(CLAUDE.md 'WSL 학습').
#
# GPU 는 GPU=1 처럼 고른다(기본 1 — 집 데스크탑에서 화면이 안 붙은 쪽, CLAUDE.md 'WSL 학습' 의 16GB 표). 다른 작업이 GPU 를
# 쓰는 동안은 돌리지 말 것 — 넘치면 오류 없이 느려진다(함정 9).
#
# AI Hub 그림이다 — 이 세트·가중치를 Runpod·git·Roboflow 로 옮기지 말 것. 가중치로 만든 모델을 남에게 줄 때는 AI Hub 약관
# (NIA 사업 결과임을 밝힘 등, docs/provenance.md)을 먼저 볼 것.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${SRC:-$(wslpath -u 'C:\datasets\aihub014_yolo')}"   # build_aihub014_pretrain.py 의 기본 --out
DST="${DST:-$HOME/datasets/aihub014}"
PY="${PY:-$HOME/miniconda3/envs/yolo_final/bin/python}"
RUN_NAME="${RUN_NAME:-pre014_m640}"   # NAME 은 WSL 이 호스트 이름으로 채워 둔다
PROJECT="${PROJECT:-$HOME/new_env/yolo/runs_cmp}"
GPU="${GPU:-1}"

cmd="${1:-}"; shift || true
case "$cmd" in
  sync)
    [ -f "$SRC/build_info.json" ] || { echo "$SRC 에 build_info.json 이 없습니다 — 변환이 안 끝났거나 경로가 다릅니다"; exit 1; }
    mkdir -p "$DST"
    rsync -a --delete --info=progress2 --exclude 'sheets/' --exclude '*.cache' "$SRC/" "$DST/"
    # data.yaml 의 path 는 Windows 경로다 — WSL 쪽 자리로 바꾼다
    sed -i "s#^path: .*#path: $DST#" "$DST/data.yaml"
    echo "복사 끝: $DST ($(find "$DST/images" -name '*.jpg' | wc -l) 장)"
    ;;
  train)
    [ -f "$DST/data.yaml" ] || { echo "$DST/data.yaml 이 없습니다 — 먼저 sync"; exit 1; }
    # 41만 장이라 ram 캐시는 안 들어간다(cache false). epoch 하나가 길어 close_mosaic 는 끝의 2 epoch.
    CUDA_VISIBLE_DEVICES="$GPU" "$PY" "$REPO/wsl/train_wsl.py" --data "$DST/data.yaml" --model "$REPO/weights/yolo26m.pt" \
      --name "$RUN_NAME" --project "$PROJECT" --epochs 15 --imgsz 640 --batch 20 --cache false --workers 8 --patience 100 --close-mosaic 2 "$@"
    ;;
  resume)
    CUDA_VISIBLE_DEVICES="$GPU" "$PY" "$REPO/wsl/train_wsl.py" --name "$RUN_NAME" --project "$PROJECT" --resume "$@"
    ;;
  *)
    sed -n '2,17p' "$0"; exit 2 ;;
esac
