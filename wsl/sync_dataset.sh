#!/usr/bin/env bash
# Windows 프로젝트가 만든 YOLO 데이터셋을 WSL 홈으로 복사한다 (이미지 + 라벨 + test 의 ignore/ 그림만).
#
#   bash <저장소>/wsl/sync_dataset.sh                  # 가시광
#   bash <저장소>/wsl/sync_dataset.sh <원본 dataset> <WSL 폴더>   # 다른 프로젝트
#   bash <저장소>/wsl/sync_dataset.sh <원본> <WSL 폴더> --checksum   # 크기·시각이 같아도 내용까지 견줘 복사(느리다)
#
# 복사하기 전에 sync_guard.py 가 <WSL 폴더> 를 본다 — 이 스크립트가 만든 사본으로 알아볼 수 없거나 원본과 겹치면 아무것도 바꾸지 않고
# 멈춘다(아래 --delete 가 남의 파일을 지우지 않게).
#
# <저장소> 는 이 저장소를 WSL 에서 보는 경로다(예: C: 드라이브의 local_auto_labeling 이면 /mnt/c/local_auto_labeling).
# 인자 없이 돌리면 이 스크립트가 있는 저장소의 data/visible/dataset 을 쓴다(전에는 /mnt/e 로 박혀 있었다).
#
# 왜 복사하나
#   - /mnt/<드라이브> 는 Windows 드라이브를 거쳐 읽어서 느리다. WSL 자체 파일시스템이 빠르다.
#   - **DB 는 가져가지 않는다.** data/labeling.db 는 SQLite 인데 /mnt/<드라이브> 경로로는
#     파일 잠금이 제대로 안 먹는다. Windows 검수 서버가 떠 있는 동안 WSL 이 같은 DB 를
#     쓰면 손상될 수 있다. 학습에는 이미지와 라벨 .txt 만 있으면 된다.
#
# 빼는 것
#   *.npy    Windows 의 cache: disk 산출물(14GB). WSL 은 cache: ram 을 쓴다.
#   *.cache  라벨 캐시. 안에 Windows 절대경로가 들어 있어 WSL 에서는 쓸모없다.
#
# 데이터셋 폴더(data/<프로젝트>/dataset)는 Windows 쪽 학습이 만든다. 한 번도 안 돌렸으면 없다.

set -euo pipefail

# 기본값은 가시광. 다른 프로젝트는 첫 인자로 준다 (웹 UI 의 WSL 학습 버튼은 config 의
# data.dataset 을 그대로 넘긴다). 2026-09-21 에 data/dataset -> data/visible/dataset.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"    # 이 스크립트(<저장소>/wsl/)의 한 단계 위
SRC="${1:-$REPO/data/visible/dataset}"
DST="${2:-$HOME/datasets/visible}"
CHECK="${3:-}"
if [ -n "$CHECK" ] && [ "$CHECK" != "--checksum" ]; then
  echo "모르는 인자입니다: $CHECK (셋째 인자는 --checksum 뿐)"
  exit 2
fi

if [ ! -f "$SRC/data.yaml" ]; then
  echo "데이터셋이 없습니다: $SRC/data.yaml"
  echo "  Windows 에서 labeler.py train 을 한 번 돌리면 만들어집니다."
  exit 1
fi

python3 "$REPO/wsl/sync_guard.py" "$SRC" "$DST"      # 우리 사본이 아니면 여기서 멈춘다(set -e). 되면 폴더와 표식을 만든다

# images/ 와 labels/ 를 각각 따로 맞춘다. --delete 를 **그 하위 폴더에만** 걸어서,
# 분할이 바뀌어 사라진 파일은 지우고 그대로인 파일은 건너뛴다. 데이터셋 폴더는
# 원본 수정 시각을 보존해 복사되므로(shutil.copy2) 두 번째부터는 거의 안 옮긴다.
# DST 자체에 --delete 를 걸지 않는 이유: 경로를 잘못 주면 엉뚱한 곳을 지운다.
echo "복사 중: $SRC  ->  $DST"
# 지난번 웹 UI 학습이 사본 옆에 남긴 세트 기록(wsl/dataset_fingerprint.py --save)은 이 복사로 낡는다 — 지운다. 웹 UI 는 복사한 뒤
# 다시 남기고, 손으로 복사하고 학습하면 기록이 없는 학습이 된다(이어 학습이 체크포인트의 클래스로만 견준다). 낡은 기록이 남으면
# train_wsl.py 가 그것을 새 학습 폴더로 옮겨, 이어 학습이 다른 세트의 기록과 견주게 된다(2026-12-13).
rm -f "$DST/dataset_fingerprint.json"
# 지난 학습이 사본에 남긴 그림 캐시(.npy — cache: disk)를 지운다. Ultralytics 의 load_image 는 그림 옆에 .npy 가 있으면 캐시 설정과
# 상관없이(disk·ram·false 모두) 그것을 읽고, 아래 rsync 는 .npy 를 빼고 맞추니(--exclude 는 --delete 로도 안 지운다) 옛 캐시가 남는다.
# 그러면 그림을 바꿔도(가릴 영역을 지움 — 원본 수정 시각은 옛 캐시보다 이를 수 있다) 지문은 같고 학습은 옛 픽셀을 읽었다(2026-12-20
# 4차 전체 리뷰 P1-05). 지우는 것은 사본의 images/ 안 .npy 뿐이다 — cache: disk 면 학습이 다시 만든다.
# 못 지우면(권한·잠김) find 가 그 파일을 알리고 set -e 로 여기서 멈춘다 — 전에는 오류를 버려(2>/dev/null || true) 옛 캐시가 남은 채
# 복사·학습이 이어졌다(2026-12-21 Gemini 묶음 21 P2). 첫 복사에서는 images/ 가 아직 없어 먼저 만든다.
mkdir -p "$DST/images"
find "$DST/images" -type f -name '*.npy' -delete
for sub in images labels; do
  mkdir -p "$DST/$sub"
  rsync -a --delete ${CHECK:+"$CHECK"} --info=progress2 --exclude='*.npy' --exclude='*.cache' \
        "$SRC/$sub"/ "$DST/$sub"/
done
# ignore/ — test 의 가릴 영역(채점에서 뺄 자리 그림, 2026-11-24). wsl/eval_test.py 가 라벨 폴더 옆의 이 폴더를 읽는다.
# 안 가져오면 WSL 사본으로 잰 test 는 그 자리의 예측을 에러 없이 전부 헛 박스로 센다(전에는
# images·labels 만 맞췄다). 원본에 없으면(영역이 있는 test 이미지가 없다) 사본의 것도 비운다 — 옛 그림이 남으면
# 영역을 지운 뒤에도 그 자리를 빼고 잰다. 위와 같이 --delete 는 이 하위 폴더에만 건다.
mkdir -p "$DST/ignore"
if [ -d "$SRC/ignore" ]; then
  rsync -a --delete ${CHECK:+"$CHECK"} "$SRC/ignore"/ "$DST/ignore"/
else
  find "$DST/ignore" -mindepth 1 -delete
fi
cp "$SRC/data.yaml" "$DST/data.yaml"

# data.yaml 의 path 는 Windows 절대경로(E:\...)로 적혀 있다. WSL 경로로 바꾼다 — YAML 작은따옴표로 감싸고(안의 ' 는 '') 경로는
# 환경 변수로 awk 에 넘긴다. 전에는 sed 의 바꿀 글자에 그대로 넣어 `&`·`|`·`\` 가 든 경로에서 다른 글자가 들어가거나 sed 가 깨졌고,
# `:`·`#` 가 든 경로는 YAML 로 다르게 읽혔다. 적는 것은 푼 절대경로다 — DST 를 상대경로로 주면
# Ultralytics 가 path 를 제 datasets_dir 기준으로 읽는다. 상대경로면 지금 폴더를 앞에 붙인다(글자는
# 그대로 — realpath 는 Git Bash 에서 역슬래시를 폴더 구분으로 읽는다).
dst_abs="$DST"
case "$DST" in /*) ;; *) dst_abs="$PWD/$DST" ;; esac
tmp="$DST/data.yaml.tmp"
DST_PATH="$dst_abs" awk '/^path:/ { d = ENVIRON["DST_PATH"]; gsub(/\047/, "\047\047", d); print "path: \047" d "\047"; next } { print }' \
  "$DST/data.yaml" > "$tmp"
mv "$tmp" "$DST/data.yaml"

echo
echo "완료"
for s in train val test; do
  [ -d "$DST/images/$s" ] || continue
  ni=$(find "$DST/images/$s" -type f | wc -l)
  nl=$(find "$DST/labels/$s" -type f -name '*.txt' | wc -l)
  echo "  $s : 이미지 $ni / 라벨 $nl"
done
du -sh "$DST" | awk '{print "  용량 : "$1}'
ng=$(find "$DST/ignore" -type f -name '*.png' | wc -l)
[ "$ng" -gt 0 ] && echo "  ignore : 채점에서 뺄 자리 그림 $ng (test 의 가릴 영역)"
echo "  data.yaml path -> $(grep '^path:' "$DST/data.yaml")"
