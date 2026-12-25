import asyncio

import httpx
import pytest

from studio import cite, facts, smart
from tests.test_studio_v4 import studio  # noqa: F401

BOOK = """BOOK I. THE FIRST BOOK OF THE HISTORIES

126. Now there was a certain region of the Persian land which was overgrown with thorns.

127. So the Persians having obtained a leader willingly attempted to set
themselves free, 12 since they had [J: long] been indignant to be ruled by 300 Medes.
"""
Q = {"text": "having obtained a leader willingly attempted to set themselves free", "author": "Herodotus", "work": "The Histories",
     "place": "I, 127", "translator": "G. C. Macaulay", "url": "https://www.gutenberg.org/x.txt"}


def test_words_must_match():
    page = cite.plain(BOOK, False)
    assert cite.within(Q["text"], page) and cite.where(Q["text"], page) == "I, 127"
    assert cite.within("having obtained a leader willingly … indignant to be ruled by 300 Medes", page)
    for bad in ("willingly attempted to make themselves free", "indignant to be ruled by 400 Medes", "indignant to be ruled by Medes",
                "indignant to be ruled … having obtained a leader willingly", "the Persians", ""):
        assert not cite.within(bad, page), bad
    for skip in ("indignant to be ruled by Medes", "set themselves free, since they had"):       # пропущено число: решает человек
        assert not cite.within(skip, page) and cite.within(skip, page, notes=True)
    assert cite.within("since they had been indignant", page)                                        # вставка издателя
    assert cite.within("the second paragraph is here now", cite.plain("<style>x</style><p>First.</p><p>The <b>second</b> paragraph\n is here&nbsp;now</p>", True))


def test_only_open_libraries(monkeypatch):
    assert cite.allowed("https://www.gutenberg.org/a") and cite.allowed("https://en.wikisource.org/wiki/A")
    for u in ("http://www.gutenberg.org/a", "https://192.168.1.1/", "https://evilgutenberg.org/", "https://gutenberg.org@10.0.0.1/",
              "https://gutenberg.org:8443/", "file:///etc/passwd", "https://gutenberg.org.evil.com/"):
        assert not cite.allowed(u), u
    seen = []

    def go(r):
        seen.append(str(r.url))
        return httpx.Response(302, headers={"location": "http://192.168.10.241:19900/"})
    real = httpx.AsyncClient
    monkeypatch.setattr(cite.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(go), **k))
    monkeypatch.setattr(cite, "_books", {})
    with pytest.raises(ValueError, match="только библиотеки"):
        asyncio.run(cite.page("https://www.gutenberg.org/jump"))
    assert seen == ["https://www.gutenberg.org/jump"]       # внутрь домашней сети не пошла


def test_problems_and_mask():
    c = cite.clean(Q)
    sc = {"n": 1, "narration": f"Herodotus wrote: “{Q['text']}.”", "cite": c}
    assert cite.problem(sc) == "цитата не проверена"
    c["ok"] = {"fp": cite.mark(c), "how": "text", "note": ""}
    assert cite.problem(sc) == "" and "[verified quotation: Herodotus" in facts.scene_text(sc) and "obtained" not in facts.scene_text(sc)
    assert cite.verified(cite.clean(c)) and not cite.verified(cite.clean({**c, "place": "I, 128"}))
    assert "не те слова" in cite.problem({**sc, "narration": "The Persians wanted to be free."})
    assert "экране" in cite.problem({"n": 1, "narration": "x", "map": {"kind": "quote", "text": "Some other famous words here"}})
    assert "кавычках" in cite.problem({"n": 1, "narration": "He said: “I shall never leave this steppe.”"})
    assert cite.problem({"n": 1, "narration": "The “Great Yasa” was a law."}) == ""
    s = {"scenes": [sc]}
    assert "QUOTED FROM\n- Herodotus, The Histories, I, 127 (tr. G. C. Macaulay): https" in facts.sources_text(s, None)
    keep = sc["narration"]
    smart.apply_review(s, {"revised_scenes": [{"n": 1, "narration": "Rewritten words."}]})
    assert s["scenes"][0]["narration"] == keep
    for bad in ({**Q, "author": ""}, {**Q, "text": "Too short"}, {**Q, "url": "ftp://x"}, {**Q, "text": "word " * 200}):
        with pytest.raises(ValueError):
            cite.clean(bad)


def test_find_takes_only_real_words(monkeypatch):
    async def page(url):
        return cite.plain(BOOK, False)
    monkeypatch.setattr(cite, "page", page)
    asked = []

    async def ask(task, prompt, schema):
        asked.append(prompt)
        return {"text": "The Persians loved freedom above all things" if len(asked) == 1 else Q["text"], "place": "IX, 9", "why": "к месту"}
    r = asyncio.run(cite.find("The Persians rose against the Medes", cite.BOOKS[0], ask))
    assert len(asked) == 2 and r["cite"]["place"] == "I, 127" and "ok" not in r["cite"]

    async def liar(task, prompt, schema):
        return {"text": "The Persians loved freedom above all things", "place": "", "why": ""}
    with pytest.raises(ValueError, match="не нашлось"):
        asyncio.run(cite.find("The Persians rose against the Medes", cite.BOOKS[0], liar))


def test_cite_api(studio, monkeypatch):  # noqa: F811
    app, c = studio[0], studio[1]

    async def page(url):
        return cite.plain(BOOK, False)
    monkeypatch.setattr(cite, "page", page)
    pid = c.post("/api/projects", json={"name": "Persians", "query": "q"}).json()["id"]
    sc = {"narration": "The Persians rose against the Medes at last.", "image_prompt": "x", "motion_prompt": "y"}
    app.mutate(pid, lambda p: p.update(script=smart.normalize_script({"title": "T", "scenes": [dict(sc), {**sc, "map": {"kind": "scroll", "lines": ["a"]}}]})))
    u = f"/api/projects/{pid}/cite/1"
    assert c.put(u, json=Q).status_code == 400                       # диктор читает другое
    r = c.put(u, json={**Q, "narration": f"Herodotus: “{Q['text']}”"})
    assert r.status_code == 200 and r.json() == {"ok": True, "why": ""}, r.text
    s = c.get(f"/api/projects/{pid}").json()
    one = s["script"]["scenes"][0]
    assert one["map"]["kind"] == "quote" and one["map"]["source"] == "The Histories, I, 127" and not [x for x in s["fact_problems"] if x.get("cite")]
    r = c.put(u, json={**Q, "text": "willingly attempted to win their glory", "narration": "“willingly attempted to win their glory”"})
    assert not r.json()["ok"] and [x for x in c.get(f"/api/projects/{pid}").json()["fact_problems"] if x.get("cite")]
    assert c.post(u + "/accept", json={"note": "Loeb 1920, p. 165"}).status_code == 200
    assert not [x for x in c.get(f"/api/projects/{pid}").json()["fact_problems"] if x.get("cite")]
    q2 = {**Q, "narration": f"“{Q['text']}”"}
    assert c.put(u.replace("/cite/1", "/cite/2"), json=q2).status_code == 400  # свиток не затираем
    assert c.put(u.replace("/cite/1", "/cite/2"), json={**q2, "show": False}).status_code == 200
    assert c.delete(u).status_code == 200 and "map" not in c.get(f"/api/projects/{pid}").json()["script"]["scenes"][0]
    assert c.put(f"/api/projects/{pid}/cite/9", json=q2).status_code == 404
