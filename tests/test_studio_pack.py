"""Название вместе с обложкой и сравнение ролика с обычными просмотрами канала."""
import asyncio

import httpx
import pytest

from studio import feed, pack
from tests.test_studio_feed import vid
from tests.test_studio_v4 import studio  # noqa: F401


def test_title_notes():
    ok = "How the Mongols Fooled Every Army in Europe"
    assert pack.notes(ok, "They ran to win") == []
    has = lambda t, part, th="": any(part in n for n in pack.notes(t, th))  # noqa: E731
    assert has("The Mongol Army That Never Lost", "повторяет", "Mongols never lost") and has("Почему монголы отступали", "повторяет", "Отступление монголов")
    assert has("x" * 101, "не больше 100") and has("How the Mongols Built the Largest Land Empire in World History", "обрезан")
    assert has("The AMAZING Army THAT Beat EVERYONE", "заглавными") and has("An Amazing Empire", "amazing")
    assert has("This is how it was in the Steppe", "первые три") and has(ok, "больше 4", "one two three four five")
    assert has("Who was it that, in the and of the was, Internationalization", "смысл теряется")


def test_compare_uses_the_channels_own_median():
    row = lambda i, n, sec=900, days=60: {"id": f"o{i}", "views": n, "seconds": sec, "days": days}  # noqa: E731
    base = [row(1, 20_000), row(2, 30_000), row(3, 30_000), row(4, 40_000), row(5, 9_000_000, sec=40), row(6, 5, days=1)]
    items = [vid(1, 50, views=60_000), vid(2, 40, views=400_000), vid(3, 45, views=10)]
    got = {v["id"]: v for v in feed.compare(items, {"c1": base, "c2": base + [{**row(9, 400_000), "id": "2"}], "c3": base[:3]})}
    assert (got["2"]["usual"], got["2"]["boost"], got["2"]["hit"]) == (30_000, 13, True)
    assert got["2"]["hooks"][:1] == ["на канале обычно 30 тыс. просмотров, здесь в 13 раз больше"]
    assert got["1"]["boost"] == 2 and not got["1"]["hit"] and got["3"]["boost"] is None and got["3"]["score"] == 45
    assert next(iter(got)) == "2"                                       # удачная тема поднялась наверх
    assert feed.compare([vid(1, 5, views=9)], {"c1": [row(i, 0) for i in range(5)]})[0]["boost"] is None


def test_channel_errors_do_not_break_the_feed(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    real, seen = httpx.AsyncClient, []

    def answer(r):
        seen.append(r.url.path)
        pl = r.url.params.get("playlistId")
        if pl == "UUbad":
            return httpx.Response(403)
        if pl:
            return httpx.Response(200, json={"items": [{"contentDetails": {"videoId": "a"}}]})
        return httpx.Response(200, json={"items": [{"id": "a", "statistics": {"viewCount": "7"}, "contentDetails": {"duration": "PT10M"},
                                                    "snippet": {"publishedAt": "2026-01-01T00:00:00Z"}}]})
    monkeypatch.setattr(app.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(answer), **k))
    got = asyncio.run(app.yt_usual(["UCgood", "UCbad", "odd"]))
    assert list(got) == ["UCgood"] and got["UCgood"][0]["views"] == 7 and got["UCgood"][0]["seconds"] == 600 and got["UCgood"][0]["days"] > 300
    assert len(seen) == 3


def test_choose_title(studio):  # noqa: F811
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "a", "query": "b"}).json()["id"]
    put = lambda t, x=None: c.put(f"/api/projects/{pid}/title/en", json={"title": t})  # noqa: E731
    assert put("Any title").status_code == 400                                             # SEO ещё нет
    (app.pdir(pid) / "output").mkdir(exist_ok=True)
    seo = {"titles": ["One title", "Two title"], "description": "d", "tags": [], "hashtags": [], "pinned_comment": "", "thumbnail_text": [], "chapters": []}
    app.mutate(pid, lambda p: p.update(seo={"en": seo}, covers={"en": {"items": [{"text": "Two walls", "file": "x"}], "pick": 0}}))
    assert put("Two title").status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["seo"]["en"]["titles"] == ["Two title", "One title"] and p["pack"]["en"]["cover"] == "Two walls"
    assert "повторяет" in p["pack"]["en"]["titles"][0]["notes"][0] and p["pack"]["en"]["titles"][1]["notes"] == []
    assert put("  My   own  ").status_code == 200 and c.get(f"/api/projects/{pid}").json()["seo"]["en"]["titles"][0] == "My own"
    assert "1. My own" in (app.pdir(pid) / "output" / "seo_en.txt").read_text("utf-8")
    assert put("a<b>c").status_code == 400 and put("x" * 101).status_code == 422
