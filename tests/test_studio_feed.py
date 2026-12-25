"""Лента популярных роликов и создание проекта из неё. Сеть не нужна."""
import asyncio
import importlib
import json
import re
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
from studio import feed


def vid(i, score=10, **k):
    return {"id": str(i), "title": f"Video {i}", "channel": f"c{i}", "channel_id": f"c{i}", "score": score,
            "is_short": False, "outlier": None, **k}


def test_tidy_and_hooks():
    got = feed.tidy([vid(1, 5), vid(1, 5), vid(2, 9, is_short=True), vid(3, 8, channel_id="x"), vid(4, 7, channel_id="x"),
                     vid(5, 6, channel_id="x"), vid(6, 20)])
    assert [v["id"] for v in got] == ["6", "3", "4", "1"]
    assert feed.hooks({"title": "Why did 300 men vanish? The lost army", "outlier": 12.0}) == [
        "просмотры ×12 к числу подписчиков", "вопрос или «как и почему» в названии", "число в названии", "тайна или обещание раскрыть"]
    assert feed.hooks({"title": "Somehow calm", "outlier": None}) == []


def test_only_long_and_readable():
    ok = [vid(1, title="Монголы и степь: 1206 год"), vid(2, title="Rome 😱", seconds=900)]
    assert len(feed.tidy(ok + [vid(3, title="भारत कैसे बना?"), vid(4, seconds=130)])) == 2


def test_feed_saves_quota(tmp_path):
    calls = []

    async def search(q, days):
        calls.append(q)
        if len(calls) > 2:
            raise httpx.ConnectError("нет сети")
        return [vid(len(calls))]
    run = lambda **k: asyncio.run(feed.get(tmp_path, "history", search, **k))
    first = run()
    assert len(first["items"]) == 2 and run(force=True) == first and len(calls) == 2      # второй раз YouTube не спрашиваем
    f = tmp_path / "feed" / "history.json"
    f.write_text(json.dumps({**first, "at": time.time() - feed.TTL - 1}), "utf-8")
    old = run()
    assert old["items"] == first["items"] and "warning" in old                             # сеть упала — прошлая лента и предупреждение


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    sys.modules.pop("app", None)
    yield importlib.import_module("app")
    sys.modules.pop("app", None)


def test_take_and_errors(app, monkeypatch):
    c = TestClient(app.app)
    p = c.post("/api/take", json={"url": "https://youtu.be/abc", "title": "Why Stars Die", "genre": "science"}).json()
    assert p["status"]["search"]["state"] == "done" and p["video"]["url"] == "https://youtu.be/abc" and p["genre"] == "science"
    assert "науке" in app.angle_of(p) and app.angle_of({}) == app.CHANNEL_ANGLE == app.angle_of({"genre": "steppe"})
    assert c.post("/api/take", json={"url": "https://evil.example/youtu.be/", "title": "x"}).status_code == 400
    assert c.get("/api/feed?genre=../x").status_code == 404

    async def bad(q, n=25, days=0):
        req = httpx.Request("GET", "https://www.googleapis.com/?key=SECRET")
        raise httpx.HTTPStatusError("403 for url https://www.googleapis.com/?key=SECRET", request=req, response=httpx.Response(403, request=req))
    monkeypatch.setattr(app, "yt_search", bad)
    r = c.get("/api/feed?genre=history")
    assert r.status_code == 502 and "SECRET" not in r.text and "403" in r.text


def test_one_window(app):
    html = TestClient(app.app).get("/").text
    assert not re.search(r'href="/(race|shorts|music)/|smTrack', html) and "/city?embed=1" in html and "function team()" in html


def test_key_never_shown(app, monkeypatch):
    monkeypatch.setattr(app, "YT_KEY", "SECRET")
    real = httpx.AsyncClient
    monkeypatch.setattr(app.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(lambda r: httpx.Response(403)), **k))
    c = TestClient(app.app)
    pid = c.post("/api/projects", json={"name": "a", "query": "b"}).json()["id"]
    c.post(f"/api/projects/{pid}/search")
    text = c.get(f"/api/projects/{pid}").text
    assert "SECRET" not in text and "кодом 403" in text


def test_feed_skips_other_languages_and_heavy_modern_topics():
    from studio import feed
    ok = lambda t: feed.fits({"title": t, "seconds": 900, "is_short": False})
    for bad in ("भारत कैसे बना? | Full History of India Documentary", "Ancient Egypt Documentary in Hindi | Cleopatra Aur Rosetta Stone Ki Kahani",
                "9/11 Minute by Minute As It Happened", "The Deadliest Mass Shooting in American History",
                "History of Ganja | The 5,000 Year Old Truth About Cannabis", "Downfall of the Third Reich: UNCENSORED", "Nazi Town, USA (2024) | Full Documentary", "How Hitler Became a DICTATOR? | Full Story"):
        assert not ok(bad), bad
    for good in ("What Did People in Ancient Rome Actually Do All Day?", "How the Mongols Destroyed Baghdad: the Deadliest Siege",
                 "The ENTIRE History of India in 14 Minutes", "Как жили кочевники Великой степи", "Göktürks: Lords of the Steppe"):
        assert ok(good), good
