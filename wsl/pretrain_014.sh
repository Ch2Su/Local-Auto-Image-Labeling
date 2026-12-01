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

TOOL_MARK='"tool": "tools/build_aihub014_pretrain.py"'   # build_info.json 에서 이 세트인지 보는 글자
SYNC_MARK=".pretrain_014_sync"                            # sync 가 DST 에 두는 표식 — rsync 가 지우지 않게 --exclude 한다

# RUN_NAME·PROJECT 는 환경 변수로만 — 인자의 --name·--project 는 train_wsl.py 에서 뒤의 것이 이겨, 아래의 자리 확인과
# resume 이 다른 폴더를 보게 된다
no_name_args() {
  for a in "$@"; do
    case "$a" in --name|--name=*|--project|--project=*)
      echo "--name·--project 는 인자로 주지 말고 RUN_NAME=… PROJECT=… 로 주세요 (train·resume 이 같은 자리를 보게)"; exit 2 ;;
    esac
  done
}

cmd="${1:-}"; shift || true
case "$cmd" in
  sync)
    [ -f "$SRC/build_info.json" ] || { echo "$SRC 에 build_info.json 이 없습니다 — 변환이 안 끝났거나 경로가 다릅니다"; exit 1; }
    grep -qF "$TOOL_MARK" "$SRC/build_info.json" || { echo "$SRC/build_info.json 이 이 세트의 표식이 아닙니다"; exit 1; }
    # 변환 도구는 쓰기 전에 complete false 로 표식을 남긴다(12-01) — 다 쓴 세트만 옮긴다(옛 표식에는 그 칸이 없다 = 다 쓴 것)
    if grep -qF '"complete": false' "$SRC/build_info.json"; then
      echo "$SRC 의 변환이 끝나지 않았습니다(build_info.json complete false) — 변환을 마저 돌린 뒤 sync"; exit 1
    fi
    # rsync --delete 는 DST 를 SRC 와 똑같이 만든다 — DST 에만 있는 것은 지운다. 그래서 DST 는 비었거나 전에 이 세트를 옮겨 둔
    # 자리일 때만 쓴다(2026-12-01, GPT-6.2 Astra 리뷰: DST 를 홈이나 다른 데이터셋으로 잘못 주면 그 안을 지웠다)
    src_real=$(realpath -m -- "$SRC"); dst_real=$(realpath -m -- "$DST"); home_real=$(realpath -m -- "$HOME")
    case "$dst_real" in
      /|"$home_real"|"$src_real"|"$src_real"/*) echo "DST($DST) 로는 옮기지 않습니다 — 루트·홈·원본 세트 자리·그 안"; exit 1 ;;
    esac
    case "$src_real/" in
      "$dst_real"/*) echo "원본 세트($SRC)가 DST($DST) 안에 있습니다 — --delete 가 원본을 지울 수 있어 멈춥니다"; exit 1 ;;
    esac
    if [ -d "$DST" ] && [ -n "$(ls -A -- "$DST")" ] && [ ! -f "$DST/$SYNC_MARK" ] \
        && ! grep -qsF "$TOOL_MARK" "$DST/build_info.json"; then
      echo "$DST 에 이 세트가 아닌 파일이 있습니다 — rsync --delete 가 지울 수 있어 멈춥니다."
      echo "  빈 폴더나 전에 이 세트를 옮겨 둔 자리를 DST=… 로 주세요"; exit 1
    fi
    [ -e "$DST" ] && [ ! -d "$DST" ] && { echo "DST($DST) 가 폴더가 아닙니다"; exit 1; }
    mkdir -p -- "$DST"
    : > "$DST/$SYNC_MARK"                 # 옮기다 끊겨도 다음 sync 가 이 자리를 알아본다
    rsync -a --delete --info=progress2 --exclude 'sheets/' --exclude '*.cache' --exclude "$SYNC_MARK" \
      --exclude 'build_info.json.tmp' "$SRC/" "$DST/"
    # data.yaml 의 path 는 Windows 경로다 — WSL 쪽 자리로 바꾼다. YAML 작은따옴표로 감싸고(안의 ' 는 '') 경로는 환경 변수로
    # awk 에 넘긴다(sync_dataset.sh 와 같다 — 12-01 전에는 sed 의 바꿀 글자에 그대로 넣어 `&`·`#`·`\` 가 든 경로가 깨졌다).
    # 적는 것은 푼 절대경로다 — DST 를 상대경로로 주면 Ultralytics 가 path 를 제 datasets_dir 기준으로 읽는다(같은 날, Gemini 리뷰 묶음 10)
    tmp="$DST/data.yaml.tmp"
    DST_PATH="$dst_real" awk '/^path:/ { d = ENVIRON["DST_PATH"]; gsub(/\047/, "\047\047", d); print "path: \047" d "\047"; next } { print }' \
      "$DST/data.yaml" > "$tmp"
    mv -- "$tmp" "$DST/data.yaml"
    echo "복사 끝: $DST ($(find "$DST/images" -name '*.jpg' | wc -l) 장)"
    echo "  data.yaml $(grep '^path:' "$DST/data.yaml")"
    ;;
  train)
    [ -f "$DST/data.yaml" ] || { echo "$DST/data.yaml 이 없습니다 — 먼저 sync"; exit 1; }
    no_name_args "$@"
    # train_wsl.py 는 같은 이름이 있으면 <이름>2 에 새로 쓰는데(exist_ok False) resume 은 <이름> 을 잇는다 — 같은 RUN_NAME 으로
    # 두 번째 학습을 시작하면 resume 이 첫 학습을 이었다(2026-12-01, GPT-6.2 Astra 리뷰). 그 자리가 있으면 시작하지 않는다
    dry=0
    for a in "$@"; do [ "$a" = "--dry-run" ] && dry=1; done
    if [ "$dry" = 0 ] && [ -e "$PROJECT/$RUN_NAME" ]; then
      echo "$PROJECT/$RUN_NAME 이 이미 있습니다 — 이어 하려면 resume, 새로 하려면 RUN_NAME=<새 이름> (resume 도 같은 RUN_NAME 으로)"
      exit 1
    fi
    # 41만 장이라 ram 캐시는 안 들어간다(cache false). epoch 하나가 길어 close_mosaic 는 끝의 2 epoch.
    CUDA_VISIBLE_DEVICES="$GPU" "$PY" "$REPO/wsl/train_wsl.py" --data "$DST/data.yaml" --model "$REPO/weights/yolo26m.pt" \
      --name "$RUN_NAME" --project "$PROJECT" --epochs 15 --imgsz 640 --batch 20 --cache false --workers 8 --patience 100 --close-mosaic 2 "$@"
    ;;
  resume)
    no_name_args "$@"
    CUDA_VISIBLE_DEVICES="$GPU" "$PY" "$REPO/wsl/train_wsl.py" --name "$RUN_NAME" --project "$PROJECT" --resume "$@"
    ;;
  *)
    sed -n '2,17p' "$0"; exit 2 ;;
esac
