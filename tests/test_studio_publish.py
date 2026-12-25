"""Публикация: вход, загрузка частями, переводы, субтитры, повторы. YouTube подменён, ничего наружу не уходит."""
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from studio import publish, shots, smart
from tests.test_studio_v4 import studio  # noqa: F401


class Tube:
    """Маленький YouTube: помнит всё, что ему прислали, и по просьбе ломается."""
    def __init__(self):
        self.log, self.video, self.meta, self.subs, self.comments, self.cover = [], b"", None, {}, [], 0
        self.drop, self.quota, self.cover_ok = 0, 99, True

    def __call__(self, r: httpx.Request) -> httpx.Response:
        u, q = r.url.path, dict(r.url.params)
        self.log.append((r.method, u))
        ok = lambda d, **k: httpx.Response(200, json=d, **k)  # noqa: E731
        no = lambda c, why: httpx.Response(c, json={"error": {"message": "<b>x</b>", "errors": [{"reason": why}]}})  # noqa: E731
        if u == "/token":
            f = parse_qs(r.content.decode())
            if f["grant_type"] == ["authorization_code"]:
                return ok({"access_token": "a", "refresh_token": "SECRET-R", "expires_in": 3600}) if f["code"] == ["good"] and f["code_verifier"] else no(400, "x")
            return ok({"access_token": "a", "expires_in": 3600}) if f["refresh_token"] == ["SECRET-R"] else httpx.Response(400, json={"error": "invalid_grant"})
        assert r.headers["authorization"] == "Bearer a"
        if u.endswith("/channels"):
            return ok({"items": [{"id": "UC1", "snippet": {"title": "Steppe"}}]})
        if u == "/upload/youtube/v3/videos":
            self.meta, self.size = json.loads(r.content), int(r.headers["x-upload-content-length"])
            return httpx.Response(200, headers={"location": "https://www.googleapis.com/up/1"})
        if u == "/up/1":
            if self.drop and self.video:
                self.drop -= 1
                return httpx.Response(503)
            m = re.match(r"bytes (\d+)-", r.headers["content-range"])
            if m:
                assert int(m[1]) == len(self.video)
                self.video += r.content
            if len(self.video) == self.size:
                return ok({"id": "VID"})
            return httpx.Response(308, headers={"range": f"bytes=0-{len(self.video) - 1}"} if self.video else {})
        if u == "/youtube/v3/videos":
            if r.method == "PUT":
                self.meta = json.loads(r.content)
                return ok({})
            return ok({"items": [{"status": {k: self.meta["status"][k] for k in ("privacyStatus", "publishAt") if k in self.meta["status"]}}]})
        if u.endswith("/thumbnails/set"):
            self.cover += 1
            return ok({}) if self.cover_ok else no(403, "forbidden")
        if u.endswith("/captions"):
            if len(self.subs) >= self.quota:
                return no(403, "quotaExceeded")
            lang = json.loads(re.search(rb"\{.*\}", r.content)[0])["snippet"]["language"]
            assert lang not in self.subs
            self.subs[lang] = r.content.decode()
            return ok({})
        if u.endswith("/commentThreads"):
            self.comments.append(json.loads(r.content)["snippet"]["topLevelComment"]["snippet"]["textOriginal"])
            return ok({"id": "C1"})
        raise AssertionError((r.method, u, q))


@pytest.fixture()
def tube(monkeypatch):
    t, real = Tube(), httpx.Client
    monkeypatch.setattr(publish.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(t)))
    monkeypatch.setattr(publish.time, "sleep", lambda s: None)
    return t


def connect(c):
    assert c.post("/api/youtube/start").status_code == 400                      # ключа ещё нет
    assert c.put("/api/youtube/client", json={"client_id": "x" * 30, "client_secret": "S" * 20}).status_code == 200
    url = c.post("/api/youtube/start").json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["access_type"] == ["offline"] and q["scope"] == [publish.SCOPE] and q["code_challenge"]
    assert c.post("/api/youtube/finish", json={"address": publish.BACK + "/?code=good&state=чужой"}).status_code == 400
    r = c.post("/api/youtube/finish", json={"address": f"{publish.BACK}/?state={q['state'][0]}&code=good&scope=x"})
    assert r.json() == {"id": "UC1", "title": "Steppe"}


def ready(app, c, tmp):
    """Проект, где видео уже собрано: монтаж проверяют другие тесты."""
    pid = c.post("/api/projects", json={"name": "Калка", "query": "q"}).json()["id"]
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"})
    c.post(f"/api/projects/{pid}/summary")
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False})
    out = tmp / "projects" / pid / "output"
    out.mkdir(exist_ok=True)
    assert c.post(f"/api/projects/{pid}/publish", json={"dry": True}).status_code == 400
    (out / "video_en.mp4").write_bytes(b"v" * 700)
    (out / "sources.txt").write_text("Sources:\nJuvayni <1260>\n" + "Long line\n" * 900, "utf-8")
    assert "ещё раз" in c.post(f"/api/projects/{pid}/publish", json={"dry": True}).json()["detail"]      # собрано старой версией
    n = len(app.load(pid)["script"]["scenes"])
    app.mutate(pid, lambda p: p.update(cues={"en": [[True, 5.0], [False, 3.0]] + [[True, 12.0]] * (n - 1)}, chapters={"en": [
        {"chapter": x, "time": t, "start": 0, "len": 12} for x, t in (("Intro", "0:00"), ("March", "0:20"), ("Battle", "0:44"))]}))
    return pid, out


def test_texts():
    assert publish.short("word " * 60, 100).endswith("…") and len(publish.short("word " * 60, 100)) <= 100
    assert publish.tags(["Khan", "khan", "a,b", "", "x" * 200]) == ["Khan", "ab"]
    assert sum(len(t) + 3 for t in publish.tags([f"long tag number {i}" for i in range(99)])) <= 500
    assert publish.hashtags(["#Golden Horde", "history", "GoldenHorde", "x", "y"]) == ["#GoldenHorde", "#history", "#x"]
    base = {"title": "T", "text": ["д" * 1500, "п" * 900], "more": "m", "ai": "ai", "ask": "q", "chapters": ["A", "B", "C"]}
    chs = [{"time": t} for t in ("0:00", "0:20", "0:44")]
    d = publish.description(base, chs, ["#a"], "Источники <1>\n" + "строка\n" * 900)
    assert len(d.encode()) <= 5000 and "0:20 B" in d and d.endswith("#a") and "<" not in d
    assert publish.unflat(publish.flat(base), base) == base


def test_subtitles_without_spaces():
    srt = smart.make_srt(["草原の騎馬軍は東へ進み、敵を待ち伏せした。" * 4], [20.0])
    assert max(len(b.split("\n")[2]) for b in srt.strip().split("\n\n")) <= 34


def test_question_and_button():
    assert shots.question({"pinned_comment": "Who was right? Tell us why."}, "en") == "Who was right?"
    assert "comments" in shots.question({"pinned_comment": "No question here"}, "en") == shots.CTA["en"][2]
    for lang in shots.CTA:
        text = shots.ass(shots.subscribe(1, lang) + shots.ask(2, shots.question({}, lang)) + shots.outro(lang, ["A", "", "B"], "Q?", 14))
        assert text.count("Dialogue: 1,") == 5 + 2 + 3 + 5 and "A · B" in text
    low = shots.ass(shots.ask(2, "Q?", y=shots.UNDER_LABEL) + shots.subscribe(1, "en", y=shots.UNDER_LABEL))      # на карте: ниже её названия
    assert low.count(",215,") >= 4 and ",130," not in low


def test_publish_flow(studio, tube):  # noqa: F811
    app, c, tmp = studio
    pid, out = ready(app, c, tmp)
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    assert c.post(f"/api/projects/{pid}/publish", json={"langs": ["es", "ja"], "dry": True}).status_code == 200
    p = get()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    assert set(p["youtube"]["preview"]) == {"en", "es", "ja"} and not tube.log
    srt = (out / "subs_en_es.srt").read_text("utf-8")
    assert "RU Scene" in srt and "00:00:08,000 -->" in srt                      # заставка главы сдвигает вторую реплику на 3 секунды

    assert "подключите канал" in c.post(f"/api/projects/{pid}/publish", json={}).json()["detail"]
    connect(c)
    seen = c.get("/api/youtube").text + c.get("/healthz").text + c.get(f"/api/projects/{pid}").text
    assert "SECRET-R" not in seen and "S" * 20 not in seen and c.get("/files/../youtube.json").status_code == 404
    assert c.post(f"/api/projects/{pid}/publish", json={"privacy": "schedule", "at": "2020-01-01T00:00:00Z"}).status_code == 400
    assert c.post(f"/api/projects/{pid}/publish", json={"langs": ["xx"]}).status_code == 400

    # связь оборвалась посередине, субтитрам не хватило квоты, обложка не встала: ролик всё равно один
    from PIL import Image
    Image.new("RGB", (64, 36)).save(out / "cover_en_1.jpg")
    app.mutate(pid, lambda p: p.update(covers={"en": {"pick": 0, "items": [{"file": "cover_en_1.jpg"}]}}))
    publish.CHUNK, old = 256, publish.CHUNK
    tube.drop, tube.quota, tube.cover_ok = 2, 2, False
    try:
        c.post(f"/api/projects/{pid}/publish", json={"langs": ["es", "ja"], "privacy": "schedule", "at": "2099-01-05T17:00:00Z"})
    finally:
        publish.CHUNK = old
    p = get()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    assert tube.video == b"v" * 700 and p["youtube"]["id"] == "VID"
    st = tube.meta["status"]
    assert st == {**st, "privacyStatus": "private", "publishAt": "2099-01-05T17:00:00Z", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    assert set(tube.meta["localizations"]) == {"en", "es", "ja"} and "0:20 March!" in tube.meta["snippet"]["description"]
    assert list(tube.subs) == ["en", "es"] and not tube.comments and len(p["youtube"]["warn"]) == 2

    # второй раз: то же видео, только недостающее, видимость с YouTube не сбивается
    tube.quota, tube.cover_ok = 99, True
    tube.meta["status"] = {"privacyStatus": "public"}
    c.post(f"/api/projects/{pid}/publish", json={"langs": ["es", "ja"], "privacy": "private"})
    p = get()
    assert sum(x == ("POST", "/upload/youtube/v3/videos") for x in tube.log) == 1
    assert tube.meta["id"] == "VID" and tube.meta["status"]["privacyStatus"] == "public" and "publishAt" not in tube.meta["status"]
    assert list(tube.subs) == ["en", "es", "ja"] and tube.comments == ["q?"] and p["youtube"]["warn"] == []
    c.post(f"/api/projects/{pid}/publish", json={"langs": ["es", "ja"]})
    assert len(tube.comments) == 1

    c.delete("/api/youtube")
    assert c.get("/api/youtube").json() == {"client": True, "channel": None}
    assert c.delete(f"/api/projects/{pid}/publish").status_code == 200 and "youtube" not in app.load(pid)
