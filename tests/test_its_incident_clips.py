"""tools/its_incident_clips.py — 돌발 지점 근처 카메라를 고르는 규칙(네트워크·키는 쓰지 않는다)."""
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import its_incident_clips as T  # noqa: E402

DEG_PER_M = 1 / 110_540            # 위도 1m


def cam(i, y, road="ex", x=127.0):
    return {"id": str(i), "road": road, "name": f"cam{i}", "x": x, "y": y, "url": f"https://h/{i}/tok"}


def ev(y, typ="공사", road="고속도로", start="20261124100000", end="", x=127.0):
    return {"road": road, "type": typ, "detail": "", "start": start, "end": end, "lanes": "", "message": "m",
            "road_name": "", "x": x, "y": y}


def test_cam_id_is_first_path_segment():
    assert T.cam_id("https://cctvsec.example/2514/AbC+/x==") == "2514"
    assert T.cam_id("") == "" and T.cam_id(None) == ""


@pytest.mark.parametrize("url", [
    "https://h/..%5C..%5Cx/tok", "https://h/a\\..\\..\\x/tok", "https://h/../tok", "https://h/a:b/tok", "https://h/a b/tok",
    "https://h/" + "9" * 41 + "/tok", "file:///C:/Windows/win.ini", "ftp://h/2514/tok", "//h/2514/tok", "2514/tok",
])
def test_cam_id_takes_only_plain_numbers_and_letters_from_a_web_address(url):
    """번호는 받은 영상의 파일 이름(`its-<번호>_…mp4`)에 들어간다 — API 응답에서 온 글자라, 경로가 될 수 있는 글자가 든
    칸이나 http(s) 가 아닌 주소는 번호 없음으로 본다(2026-11-25, Gemini 리뷰). 그런 줄은 카메라 목록에서 빠진다."""
    assert T.cam_id(url) == ""
    assert T.parse_cams({"response": {"data": [{"cctvurl": url, "coordx": "127.0", "coordy": "37.0"}]}}, "ex") == []


def test_cam_id_keeps_the_ids_seen_so_far():
    assert T.cam_id("http://h/2514/tok") == "2514" and T.cam_id("https://h/E90_0012-a/tok") == "E90_0012-a"


def test_download_opens_only_web_addresses(tmp_path, monkeypatch):
    """urllib 은 `file:` 도 연다 — 주소는 API 응답에서 온 글자라 http(s) 만 받는다. 열어 보지도 않는다."""
    opened: list = []
    monkeypatch.setattr(T._OPENER, "open", lambda req, timeout=0: opened.append(req))
    for url in ("file:///C:/Windows/win.ini", "ftp://h/1/t", "", "h/1/t"):
        with pytest.raises(ValueError):
            T.download(url, tmp_path / "a.mp4")
    assert opened == [] and list(tmp_path.iterdir()) == []


def test_meters_matches_latitude_scale():
    assert T.meters(127, 36, 127, 36 + 500 * DEG_PER_M) == pytest.approx(500, abs=0.5)


def test_nearest_camera_inside_radius_only():
    cams = [cam(1, 36 + 300 * DEG_PER_M), cam(2, 36 + 100 * DEG_PER_M), cam(3, 36 + 900 * DEG_PER_M)]
    got = T.choose([ev(36.0)], cams, radius=500)
    assert [(p["cam"]["id"], p["dist"]) for p in got] == [("2", 100)]
    assert [p["cam"]["id"] for p in T.choose([ev(36.0)], cams, radius=500, per_event=5)] == ["2", "1"]
    assert T.choose([ev(36.0)], [cam(3, 36 + 900 * DEG_PER_M)], radius=500) == []


def test_radius_wider_than_one_grid_cell():
    far = cam(9, 36 + 4000 * DEG_PER_M)          # 칸(약 2km) 둘 건너
    assert [p["cam"]["id"] for p in T.choose([ev(36.0)], [far], radius=5000)] == ["9"]


def test_camera_must_be_on_the_same_kind_of_road():
    cams = [cam(1, 36.0, road="its"), cam(2, 36 + 200 * DEG_PER_M, road="ex")]
    assert [p["cam"]["id"] for p in T.choose([ev(36.0, road="고속도로")], cams, radius=500)] == ["2"]
    assert [p["cam"]["id"] for p in T.choose([ev(36.0, road="국도")], cams)] == ["1"]
    assert T.choose([ev(36.0, road="시군도")], cams) == []


def test_rare_types_first_then_recent_and_camera_once():
    cams = [cam(1, 36.0), cam(2, 37.0)]
    events = [ev(36.0, "공사", start="20261124120000"), ev(36.0, "교통사고", start="20261124090000"),
              ev(37.0, "공사", start="20261124080000"), ev(37.0, "공사", start="20261124110000")]
    got = T.choose(events, cams)
    assert [(p["event"]["type"], p["cam"]["id"]) for p in got] == [("교통사고", "1"), ("공사", "2")]
    assert got[1]["event"]["start"] == "20261124110000"          # 같은 유형은 최근 것이 카메라를 가져간다


def test_default_radius_is_200m():
    cams = [cam(1, 36 + 190 * DEG_PER_M), cam(2, 37 + 260 * DEG_PER_M)]
    assert [p["cam"]["id"] for p in T.choose([ev(36.0), ev(37.0)], cams)] == ["1"]
    assert len(T.choose([ev(36.0), ev(37.0)], cams, radius=500)) == 2


def test_lane_words_do_not_reorder_within_a_type():
    """'차로 먼저' 는 12-10 의 새 20개(차로 0/6·갓길 4/11)로 근거가 없어져 뺐다 — 같은 유형 안은 최근 것부터만."""
    cams = [cam(i, 36 + i) for i in range(4)]
    events = [dict(ev(36.0, "공사", start="20261124120000"), message="(갓길)청소작업중"),
              dict(ev(37.0, "공사", start="20261124080000"), message="(2,3차로)교면재포장 작업중"),
              dict(ev(38.0, "기타돌발", start="20261124070000"), message="(갓길)고장차 처리중"),
              dict(ev(39.0, "공사", start="20261124110000"), message="(진출입로 갓길 1차로) 시설물 점검")]
    got = [p["cam"]["id"] for p in T.choose(events, cams)]
    assert got == ["2", "0", "3", "1"]           # 드문 유형 → 같은 유형은 최근 것부터(차로·갓길 글은 보지 않는다)
    assert [p["cam"]["id"] for p in T.choose(events, cams, limit=2)] == ["2", "0"]


def test_skips_unwanted_types_ended_events_and_respects_limit():
    cams = [cam(i, 36 + i) for i in range(5)]
    events = [ev(36.0, "재난"), ev(37.0, "공사", end="20261124090000"), ev(38.0, "공사", end="20261124230000"),
              ev(39.0, "공사"), ev(40.0, "공사")]
    got = T.choose(events, cams, now="20261124120000")
    assert sorted(p["cam"]["id"] for p in got) == ["2", "3", "4"]
    assert len(T.choose(events, cams, now="20261124120000", limit=2)) == 2


def test_skips_events_with_no_scene_at_the_point():
    cams = [cam(i, 36 + i) for i in range(4)]
    events = [dict(ev(36.0, "기타돌발"), message="", detail="차량증가/정체"),
              dict(ev(37.0, "공사"), message="(차로교대)제설 예비살포 이동 작업중"),
              dict(ev(38.0, "공사"), message="(갓길) 잡목제거 작업중"), dict(ev(39.0, "기타돌발"), message="(갓길)고장차 처리중")]
    assert sorted(p["cam"]["id"] for p in T.choose(events, cams)) == ["2", "3"]
    assert len(T.choose(events, cams, skip="")) == 4


def test_parse_drops_rows_without_coords_or_url():
    cams = T.parse_cams({"response": {"data": [
        {"cctvurl": "https://h/7/t", "coordx": "127.1", "coordy": "36.2", "cctvname": "n"},
        {"cctvurl": "", "coordx": "127.1", "coordy": "36.2"}, {"cctvurl": "https://h/8/t", "coordx": "", "coordy": None}]}}, "ex")
    assert [(c["id"], c["road"], c["x"]) for c in cams] == [("7", "ex", 127.1)]
    evs = T.parse_events({"body": {"items": [
        {"type": "고속도로", "eventType": "공사", "coordX": "127.5", "coordY": "34.9", "startDate": "20261124075753",
         "message": " (2차로)작업중 "}, {"type": "국도", "eventType": "공사", "coordX": None, "coordY": "1"}]}})
    assert len(evs) == 1 and evs[0]["message"] == "(2차로)작업중" and evs[0]["y"] == 34.9
    assert T.parse_cams({"response": {"data": {"cctvurl": "https://h/1/t", "coordx": 1, "coordy": 2}}}, "its")[0]["id"] == "1"


def test_clip_name_carries_camera_and_time():
    assert T.clip_name("999001", datetime(2026, 1, 2, 3, 4, 5)) == "its-999001_20260102_030405.mp4"


def test_scrub_removes_key(monkeypatch):
    monkeypatch.setattr(T, "_KEY", "abc123KEY")
    assert "abc123KEY" not in T.scrub("https://x?apiKey=abc123KEY&type=ex") and "***" in T.scrub("abc123KEY")


class R:
    """`_OPENER.open`(urlopen 과 같은 꼴)의 대역 — 연결이 끊겨도 read(n) 가 오류 없이 b"" 를 주는 것까지 진짜와 같다."""
    def __init__(self, data, length=None):
        self.data, self.i = data, 0
        self.headers = {} if length is None else {"Content-Length": str(length)}
    def read(self, n): b = self.data[self.i:self.i + n]; self.i += n; return b
    def __enter__(self): return self
    def __exit__(self, *a): return False


MP4 = b"\x00\x00\x00\x20ftypisom" + b"x" * 100


def test_download_rejects_non_mp4(tmp_path, monkeypatch):
    monkeypatch.setattr(T._OPENER, "open", lambda req, timeout=0: R(b"<html>not found</html>"))
    with pytest.raises(ValueError):
        T.download("https://h/1/t", tmp_path / "a.mp4")
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(T._OPENER, "open", lambda req, timeout=0: R(MP4))
    assert T.download("https://h/1/t", tmp_path / "b.mp4") == 112 and (tmp_path / "b.mp4").is_file()


def test_download_rejects_cut_short_transfer(tmp_path, monkeypatch):
    """12-12: 2 MB 영상이 32 KB 로 끊겨 받아졌는데 오류가 없었다(mp4 머리·길이는 멀쩡해 보였다) — 서버가 알린 길이와 견준다."""
    monkeypatch.setattr(T._OPENER, "open", lambda req, timeout=0: R(MP4, length=2030977))
    with pytest.raises(ValueError, match="덜 받았습니다"):
        T.download("https://h/1/t", tmp_path / "a.mp4")
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr(T._OPENER, "open", lambda req, timeout=0: R(MP4, length=len(MP4)))
    assert T.download("https://h/1/t", tmp_path / "b.mp4") == len(MP4)


def _list_body(*ids: str) -> bytes:
    import json

    rows = [{"cctvurl": f"https://h/{i}/tok", "coordx": 127.0, "coordy": 37.0, "cctvname": f"cam{i}"} for i in ids]
    return json.dumps({"response": {"data": rows}}).encode("utf-8")


@pytest.mark.parametrize("bad", [b"<html>503 Service Unavailable</html>", b"", b"[1, 2]",
                                 b'{"response": {"resultCode": "99", "data": []}}'])
def test_an_error_reply_is_never_cached_as_the_camera_list(tmp_path, monkeypatch, capsys, bad):
    """Gemini 2차 리뷰 — 목록 응답을 읽기 전에 캐시에 써서, 오류 응답(HTML·빈 본문·카메라 없는 JSON)이 20시간 동안 목록으로 쓰였다(그동안
    고를 카메라가 없다). 이제 JSON 이 아니면 어느 API 인지 말하고 멈추고, 카메라가 없으면 알리기만 한다 — 어느 쪽이든 캐시는 쓰지
    않아 다음 실행이 다시 부른다. 카메라 번호는 지어낸 999… 다."""
    calls = []
    monkeypatch.setattr(T, "call", lambda path, **kw: calls.append(path) or bad)
    cache = tmp_path / "cache"
    if bad.startswith(b"{"):
        obj, called = T.load_list("ex", cache, refresh=False)
        assert called is True and T.parse_cams(obj, "ex") == [] and "카메라가 없습니다" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit, match=r"cctvInfo\(ex\) 의 응답이 JSON 사전이 아닙니다"):
            T.load_list("ex", cache, refresh=False)
    assert not (cache / "list_ex_5.json").exists() and not list(cache.glob("*.tmp"))
    # 좋은 응답은 쓰고, 다음 실행은 API 를 부르지 않는다
    monkeypatch.setattr(T, "call", lambda path, **kw: calls.append(path) or _list_body("999001"))
    obj, called = T.load_list("ex", cache, refresh=False)
    assert called is True and [c["id"] for c in T.parse_cams(obj, "ex")] == ["999001"]
    obj, called = T.load_list("ex", cache, refresh=False)
    assert called is False and [c["id"] for c in T.parse_cams(obj, "ex")] == ["999001"]
    assert sorted(p.name for p in cache.iterdir()) == ["list_ex_5.json"]


def test_a_poisoned_cache_left_by_the_old_version_is_fetched_again(tmp_path, monkeypatch):
    """전의 판이 남긴 깨진 캐시(오류 응답 그대로 — 20시간 안이라 그대로 쓰였다)는 버리고 다시 받는다."""
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "list_its_5.json").write_bytes(b"<html>error</html>")
    calls = []
    monkeypatch.setattr(T, "call", lambda path, **kw: calls.append(path) or _list_body("999002"))
    obj, called = T.load_list("its", cache, refresh=False)
    assert called is True and calls == ["cctvInfo"] and [c["id"] for c in T.parse_cams(obj, "its")] == ["999002"]
    assert T.parse_cams(T.json.loads((cache / "list_its_5.json").read_text(encoding="utf-8")), "its")


def test_download_follows_redirects_only_to_web_addresses():
    """넘겨주기(3xx)도 http(s) 로만 — urllib 의 기본 처리기는 `ftp:` 로도 따라갔다(4차 리뷰: 처음 주소만 봤다). 받는 길은 이 처리기를 단
    `_OPENER` 다. 연결은 하지 않는다(처리기만 부른다)."""
    import urllib.request

    h = T._HttpOnlyRedirect()
    req = urllib.request.Request("https://h/999003/tok")
    for bad in ("ftp://h/999003/t.mp4", "file:///C:/Windows/win.ini"):
        with pytest.raises(ValueError, match="http\\(s\\) 가 아닌 곳"):
            h.redirect_request(req, None, 302, "Found", {}, bad)
    assert h.redirect_request(req, None, 302, "Found", {}, "https://h2/999003/t.mp4").full_url == "https://h2/999003/t.mp4"
    assert any(isinstance(x, T._HttpOnlyRedirect) for x in T._OPENER.handlers)


@pytest.mark.parametrize("cached", [b'{"response": []}', b'{"response": {"data": [1, "x", null]}}', b'{"response": {"data": 5}}',
                                    "unreadable"])
def test_an_odd_or_unreadable_cache_is_fetched_again(tmp_path, monkeypatch, cached):
    """캐시가 꼴이 다르거나(사전이 아닌 response·줄) 읽지 못하면(OSError) 멈추지 않고 버린 뒤 다시 받는다 — 전에는 JSON 오류만 잡아,
    꼴이 다른 캐시는 AttributeError, 못 읽는 캐시는 OSError 로 멈췄다(4차 리뷰). 카메라 번호는 지어낸 999… 다."""
    cache = tmp_path / "cache"
    cache.mkdir()
    p = cache / "list_ex_5.json"
    if cached == "unreadable":
        p.write_bytes(_list_body("999008"))
        real = T.Path.read_bytes

        def deny(self):
            if self.name == "list_ex_5.json":
                raise PermissionError(13, "막힘", str(self))
            return real(self)

        monkeypatch.setattr(T.Path, "read_bytes", deny)
    else:
        p.write_bytes(cached)
    calls = []
    monkeypatch.setattr(T, "call", lambda path, **kw: calls.append(path) or _list_body("999004"))
    obj, called = T.load_list("ex", cache, refresh=False)
    assert called is True and calls == ["cctvInfo"] and [c["id"] for c in T.parse_cams(obj, "ex")] == ["999004"]


def test_odd_event_and_camera_rows_are_skipped():
    """꼴이 다른 응답(사전 아닌 body·response, 사전 아닌 줄)은 그 줄만 버린다 — 전에는 `.get` 에서 AttributeError 로 멈췄다(4차 리뷰)."""
    assert T.parse_events({"body": []}) == [] and T.parse_events({"body": {"items": 3}}) == []
    good = {"coordX": 127.0, "coordY": 37.0, "eventType": "교통사고"}
    assert [e["type"] for e in T.parse_events({"body": {"items": [1, None, "x", good]}})] == ["교통사고"]
    assert T.parse_cams({"response": "x"}, "ex") == [] and T.parse_cams({"response": {"data": [None]}}, "ex") == []


def test_last_events_are_written_whole(tmp_path, monkeypatch):
    """마지막 돌발 응답(`events_last.json`)은 옆 이름에 다 쓴 뒤 바꿔 놓는다 — 쓰다 멈추면 옛 파일이 그대로고 `.tmp` 도 남지 않는다
    (4차 리뷰: 그 자리에 바로 써서 반쪽 파일이 남았다)."""
    p = tmp_path / "cache" / "events_last.json"
    T.save_atomic(p, b'{"old": 1}')
    real = T.Path.write_bytes

    def full(self, data):
        if self.name.endswith(".tmp"):
            real(self, data[:3])
            raise OSError(28, "디스크가 찼습니다")
        return real(self, data)

    monkeypatch.setattr(T.Path, "write_bytes", full)
    with pytest.raises(OSError):
        T.save_atomic(p, b'{"new": 2}')
    assert p.read_bytes() == b'{"old": 1}' and sorted(x.name for x in p.parent.iterdir()) == ["events_last.json"]
    src = (Path(T.__file__)).read_text(encoding="utf-8")
    assert 'save_atomic(a.cache / "events_last.json", body)' in src
