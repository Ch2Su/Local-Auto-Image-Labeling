"""wsl/train_ignore.py 의 처음 실행들이 남긴 체크포인트를 평범한 DetectionModel 로 바꿔 쓴다 (2026-11-28).

그 실행들은 스크립트를 `__main__` 으로 돌려 모델이 `__main__.IgnoreModel` 로 저장됐고, 그 클래스가 없는 곳(eval_test.py·검수 서버)에서는
열리지 않는다. IgnoreModel 은 손실(init_criterion)만 바꾼 것이라 추론 가중치는 같다 — 클래스만 바꾸고 손실 객체를 비운다.
같은 날 train_ignore.py 의 save_model 이 저장 전에 같은 일을 하게 고쳤다(그 뒤 실행은 이것이 필요 없다).

  .venv\\Scripts\\python.exe runs\\ignore_1128\\plain_ckpt.py <원본.pt> <새.pt>
"""
import importlib.util
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
os.environ.setdefault("YOLO_AUTOINSTALL", "false")


def main() -> int:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    spec = importlib.util.spec_from_file_location("train_ignore", REPO / "wsl" / "train_ignore.py")
    ti = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ti)
    main_mod = sys.modules["__main__"]
    for name in ("IgnoreModel", "IgnoreLoss", "IgnoreDataset", "IgnoreTrainer"):
        setattr(main_mod, name, getattr(ti, name))              # 피클이 찾는 자리(__main__)에 잠깐 둔다
    import torch
    from ultralytics.nn.tasks import DetectionModel

    ck = torch.load(src, map_location="cpu", weights_only=False)
    changed = []
    for key in ("model", "ema"):
        m = ck.get(key)
        if m is not None and type(m) is not DetectionModel:
            m.__class__ = DetectionModel
            if getattr(m, "criterion", None) is not None:
                m.criterion = None
            changed.append(key)
    torch.save(ck, dst)
    print(f"{src} -> {dst} (바꾼 것: {', '.join(changed) or '없음'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
