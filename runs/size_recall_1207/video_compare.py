"""DetectView test4.mp4 0~10.5초(차로에 선 덤프트럭 장면)에서 모델·입력 크기별 person 검출 수를 견준다. 읽기만 한다.

DetectView 는 12-06 에 8클래스 640x384 → 10클래스(split1) 1280x736 으로 바꿨다(그쪽 CLAUDE.md). 그래서 모델과 입력 크기를
따로 떼어 본다. 프레임은 0.5초마다. 결과: counts.json + 대조 시트(sheet_*.jpg).
대조 시트에는 영상의 화면 글자(장소 이름)가 찍혀 있어 git 에 넣지 않았다 — counts.json 만 이 폴더의 test4_counts.json 으로 남겼다.

    .venv\\Scripts\\python.exe runs/size_recall_1207/video_compare.py <출력 폴더>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2

ROOT = Path("C:/local_auto_labeling")
VIDEO = Path("C:/DetectView/publish/test4.mp4")
OUT = Path(sys.argv[1])
CONF = 0.25
RUNS = [  # 이름, 가중치, imgsz (h, w)
    ("8cls 640x384 (옛 앱)", "models/best_y26m_8cls.pt", (384, 640)),
    ("8cls 1280x736", "models/best_y26m_8cls.pt", (736, 1280)),
    ("split1 640x384", "models/best_y26m_10cls_split1.pt", (384, 640)),
    ("split1 1280x736 (지금 앱)", "models/best_y26m_10cls_split1.pt", (736, 1280)),
    ("1207 1280x736 (운영)", "models/best_y26m_10cls_1207.pt", (736, 1280)),
]


def frames():
    cap = cv2.VideoCapture(str(VIDEO))
    fps = cap.get(cv2.CAP_PROP_FPS)
    out = []
    t = 0.0
    while t <= 10.4:
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(t * fps))
        ok, f = cap.read()
        if ok:
            out.append((t, f))
        t += 0.5
    cap.release()
    return out, fps


def main():
    from ultralytics import YOLO

    OUT.mkdir(parents=True, exist_ok=True)
    fr, fps = frames()
    h, w = fr[0][1].shape[:2]
    print(f"{VIDEO.name}: {w}x{h} {fps:.1f}fps, 프레임 {len(fr)}장", flush=True)
    res = {}
    for name, wpath, sz in RUNS:
        m = YOLO(str(ROOT / wpath))
        pid = [k for k, v in m.names.items() if v == "person"][0]
        per = []
        for t, f in fr:
            r = m.predict(f, imgsz=list(sz), conf=CONF, iou=0.6, max_det=300, device=0, verbose=False)[0]
            bx = [(b, c) for b, k, c in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist())
                  if int(k) == pid]
            per.append(bx)
        res[name] = per
        n = [len(p) for p in per]
        print(f"{name:26} person/프레임 평균 {sum(n)/len(n):5.2f}  최소 {min(n)} 최대 {max(n)}  합 {sum(n)}", flush=True)
        del m
    # 대조 시트: 옛 앱 대 지금 앱 대 운영, 프레임 0·3·6·9초 + person 이 가장 많이 갈린 프레임
    a, a2, b, c = RUNS[0][0], RUNS[1][0], RUNS[3][0], RUNS[4][0]
    diff = sorted(range(len(fr)), key=lambda i: len(res[a][i]) - len(res[b][i]))[:2]
    pick = sorted(set([0, 6, 12, 18] + diff))
    for i in pick:
        t, f = fr[i]
        tiles = []
        for name, col in ((a, (0, 140, 255)), (a2, (255, 0, 255)), (b, (0, 220, 0)), (c, (255, 160, 0))):
            g = f.copy()
            for (x1, y1, x2, y2), p in res[name][i]:
                cv2.rectangle(g, (int(x1), int(y1)), (int(x2), int(y2)), col, 2)
                cv2.putText(g, f"{p:.2f}", (int(x1), int(y1) - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)
            cv2.rectangle(g, (0, 0), (w, 34), (0, 0, 0), -1)
            label = name.encode("ascii", "ignore").decode().strip()
            cv2.putText(g, f"{label}  t={t:.1f}s  person={len(res[name][i])}", (8, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
            tiles.append(g)
        cv2.imwrite(str(OUT / f"sheet_t{t:04.1f}.jpg"), cv2.vconcat(tiles), [cv2.IMWRITE_JPEG_QUALITY, 88])
    json.dump({k: [[[*bb, p] for bb, p in fl] for fl in v] for k, v in res.items()} | {"times": [t for t, _ in fr]},
              open(OUT / "counts.json", "w", encoding="utf-8"), ensure_ascii=False)


if __name__ == "__main__":
    main()
