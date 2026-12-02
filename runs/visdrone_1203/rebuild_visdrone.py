"""남이 올린 VisDrone YOLO26m best.pt 를 제한된 언피클러(weights_only=True — 허용한 클래스만 만든다)로 읽고,
우리 Ultralytics 의 yolo26m.yaml 로 새로 짠 모델에 가중치를 엄격하게 옮겨 우리 코드로 다시 저장한다.
인자: 원본 .pt, 저장할 .pt"""
import collections
import copy
import hashlib
import sys
from datetime import datetime
from pathlib import Path

import torch
import torch.nn as nn
import ultralytics
import ultralytics.nn.modules.block as B
import ultralytics.nn.modules.conv as C
import ultralytics.nn.modules.head as H
from ultralytics.nn.tasks import DetectionModel


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    print("원본", src, src.stat().st_size, "bytes · sha256", sha(src))
    torch.serialization.add_safe_globals([
        DetectionModel, B.Attention, B.Bottleneck, B.C2PSA, B.C3k, B.C3k2, B.PSABlock, B.SPPF,
        C.Concat, C.Conv, C.DWConv, H.Detect,
        nn.SiLU, nn.BatchNorm2d, nn.ModuleList, nn.Sequential, nn.Conv2d, nn.Identity, nn.MaxPool2d, nn.Upsample,
        set, collections.OrderedDict,
    ])
    ck = torch.load(src, map_location="cpu", weights_only=True)
    print("키:", sorted(ck))
    for k in ("version", "date", "epoch", "license", "docs"):
        print(f"  {k}: {ck.get(k)}")
    ta = ck.get("train_args") or {}
    print("  train_args:", {k: ta.get(k) for k in ("model", "imgsz", "epochs", "batch", "optimizer", "lr0", "seed", "pretrained")})
    m = (ck.get("ema") or ck["model"]).float().eval()
    names = dict(m.names)
    print("  names:", names, "· nc", m.yaml.get("nc"), "· end2end", getattr(m, "end2end", None))

    fresh = DetectionModel("yolo26m.yaml", nc=len(names), verbose=False).float().eval()
    missing, unexpected = fresh.load_state_dict(m.state_dict(), strict=True), None
    print("엄격 로드:", missing)
    x = torch.rand(1, 3, 640, 640)
    with torch.no_grad():
        a, b = m(x), fresh(x)
    a0 = a[0] if isinstance(a, (list, tuple)) else a
    b0 = b[0] if isinstance(b, (list, tuple)) else b
    print("같은 입력의 출력 차 최대:", float((a0 - b0).abs().max()), "· 모양", tuple(a0.shape))
    fresh.names = names
    fresh.args = {}
    out = {
        "model": copy.deepcopy(fresh).half(),
        "epoch": -1,
        "date": datetime.now().isoformat(),
        "version": ultralytics.__version__,
        "train_args": {},
        "source": {"repo": "huggingface.co/dronefreak/visdrone-yolo26m", "file": "best.pt", "sha256": sha(src),
                   "note": "VisDrone CC BY-NC-SA 3.0 (모델 카드) — 비상업·재배포 금지, 로컬 측정 전용"},
    }
    dst.parent.mkdir(parents=True, exist_ok=True)
    torch.save(out, dst)
    print("저장", dst, dst.stat().st_size, "bytes · sha256", sha(dst))


if __name__ == "__main__":
    main()
