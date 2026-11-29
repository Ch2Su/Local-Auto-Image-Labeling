"""SAM·예측 비교 모델은 프로세스에 하나만 (2026-11-29, Gemini 리뷰 — segmenter._SAM_LOCK·predictor._LIVE_LOCK).

프로젝트 탭마다 Segmenter·LiveDetector 가 따로 있는데, 전에는 잠금도 탭마다 따로라 두 탭이 동시에 처음 쓰면 둘 다 '올라간 것
없음' 을 보고 모델을 하나씩 올렸다(VRAM 에 둘). 모델은 돌리지 않는다 — `ultralytics` 를 올리는 데 0.3초 걸리는 가짜로 갈아
끼우고(`sys.modules`), 두 탭이 스레드 둘로 동시에 올린다.
"""
from __future__ import annotations

import sys
import threading
import time
from types import SimpleNamespace

import pytest

from autolabel import predictor as pr
from autolabel import segmenter as sg

SLOW = 0.3


class FakeSAM:
    def __init__(self, name):
        self.predictor = SimpleNamespace(reset_image=lambda: None)

    def __call__(self, **kw):
        time.sleep(SLOW)


class FakeYOLO:
    def __init__(self, weights):
        self.names = {0: "car"}

    def predict(self, *a, **kw):
        time.sleep(SLOW)


@pytest.fixture
def fake_ultralytics(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(SAM=FakeSAM, YOLO=FakeYOLO))
    monkeypatch.setattr(sg, "_active", None)
    monkeypatch.setattr(pr, "_live_active", None)


def both_at_once(work, tabs) -> None:
    ts = [threading.Thread(target=work, args=(t,)) for t in tabs]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in ts), "멈췄다"


def test_two_tabs_loading_sam_at_once_keep_one_in_memory(cfg, fake_ultralytics):
    tabs = [sg.Segmenter(cfg), sg.Segmenter(cfg)]

    def load(s):
        with s._lock:
            s._load("cpu")

    both_at_once(load, tabs)
    assert [s._pred is not None for s in tabs].count(True) == 1
    assert sg._active in tabs and sg._active._pred is not None


def test_releasing_one_tab_while_another_loads_leaves_one_and_the_pointer_right(cfg, fake_ultralytics):
    a, b = sg.Segmenter(cfg), sg.Segmenter(cfg)
    with a._lock:
        a._load("cpu")

    def work(s):
        if s is a:
            s.release()
        else:
            with s._lock:
                s._load("cpu")

    both_at_once(work, [a, b])
    assert a._pred is None and b._pred is not None and sg._active is b


def test_two_tabs_loading_the_live_model_at_once_keep_one_in_memory(cfg, fake_ultralytics):
    tabs = [pr.LiveDetector(cfg), pr.LiveDetector(cfg)]

    def load(d):
        with d._lock:
            d._load("cpu")

    both_at_once(load, tabs)
    assert [d._model is not None for d in tabs].count(True) == 1
    assert pr._live_active in tabs and pr._live_active._model is not None
