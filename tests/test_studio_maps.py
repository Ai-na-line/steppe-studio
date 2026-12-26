"""Карты, схемы боя и сверка с историей. Модели и Википедия подменены, рисование и FFmpeg настоящие."""
import asyncio
import subprocess

import cv2
import numpy as np
import pytest

from studio import atlas, facts, maps, motion, score, smart
from tests.test_studio_v4 import fake_ask, png_bytes, studio  # noqa: F401

# Что точно известно: какие города держава в этот год держала (да) и какие нет.
KNOWN = {
    "mongol_1206": (["karakorum"], ["zhongdu", "samarkand", "kaifeng", "dunhuang"]),
    "mongol_1215": (["karakorum", "zhongdu"], ["kaifeng", "samarkand", "otrar", "dunhuang"]),
    "mongol_1221": (["zhongdu", "otrar", "samarkand", "bukhara", "urgench", "merv", "balasagun", "kashgar"], ["kaifeng", "tbilisi", "kiev", "delhi", "baghdad", "bolgar", "dunhuang"]),
    "mongol_1241": (["kaifeng", "kiev", "vladimir", "bolgar", "samarkand", "tbilisi", "dunhuang"], ["novgorod", "baghdad", "hangzhou", "constantinople", "delhi"]),
    "golden_horde": (["sarai", "bolgar", "urgench", "caffa", "tana"], ["tabriz", "samarkand", "constantinople", "novgorod", "tbilisi"]),
    "ilkhanate": (["tabriz", "baghdad", "rayy", "nishapur", "herat", "merv", "tbilisi"], ["damascus", "samarkand", "sarai", "delhi", "constantinople"]),
    "chagatai": (["samarkand", "bukhara", "kashgar", "balasagun", "otrar", "balkh"], ["tabriz", "sarai", "urgench", "khanbaliq", "karakorum"]),
    "yuan": (["khanbaliq", "shangdu", "karakorum", "hangzhou", "kaifeng", "changan", "dunhuang"], ["samarkand", "kashgar", "delhi"]),
    "khwarazm": (["urgench", "samarkand", "bukhara", "otrar", "merv", "herat", "nishapur", "rayy"], ["baghdad", "kashgar", "tbilisi", "delhi"]),
    "jin": (["zhongdu", "kaifeng", "changan"], ["hangzhou", "karakorum", "xiangyang"]),
    "song": (["hangzhou", "xiangyang"], ["kaifeng", "zhongdu", "changan"]),
    "rus": (["kiev", "vladimir", "ryazan", "novgorod", "moscow"], ["bolgar", "sarai", "krakow", "kalka"]),
    "kazakh_khanate": (["yasi", "syganak"], ["samarkand", "bolgar", "karakorum", "bukhara"]),
}


def test_borders_agree_with_history():
    from studio.maps_draw import spline
    bad = []
    for r, (inside, outside) in KNOWN.items():
        c = spline(atlas.REALMS[r][4], 10, True).astype(np.float32).reshape(-1, 1, 2)
        for city in inside + outside:
            d = cv2.pointPolygonTest(c, [float(v) for v in atlas.CITIES[city][:2]], True)
            if (d < .25) if city in inside else (d > -.45):
                bad.append(f"{r}: {city} {'внутри' if city in inside else 'снаружи'} ожидался, запас {d:.2f}")
    assert not bad, "\n".join(bad)


def test_normalize_map():
    m = maps.normalize({"kind": "map", "realms": ["mongol_1206", "mongol_1206"], "neighbors": ["jin", "mongol_1206"], "route": ["otrar"], "junk": 1})
    assert m["realms"] == ["mongol_1206"] and m["neighbors"] == ["jin"] and m["cities"] == ["otrar"] and not m["route"] and "junk" not in m
    for bad in ({"kind": "x"}, {"kind": "map"}, {"kind": "map", "realms": ["atlantis"]}, {"kind": "battle", "winner": "A"}, {"kind": "map", "route": [[500, 1]]}, []):
        with pytest.raises(ValueError):
            maps.normalize(bad)
    b = maps.normalize({"kind": "battle", "winner": "A", "loser": "B", "insets": ["007_2", "../x"], "portrait": ["007", .5, .5, 9]})
    assert b["insets"] == ["007_2"] and b["portrait"] == ["007", .5, .5, 1.0]
    text = "First phrase of the scene here. The second phrase is a little longer than that."
    t, rest = maps.split(text, 10, .5, 2)
    assert rest.startswith("The second") and 3 < t < 7
    assert maps.split(text, 10, 1, 2) == (10, "") and maps.split(text, 4, .5, 2) == (4, "") and maps.split(text, 10, .5, 0) == (10, "")
    with pytest.raises(ValueError, match="Сцена 1, карта"):
        smart.normalize_script({"title": "T", "scenes": [{"narration": "a b c d e f g", "map": {"kind": "map"}}]})


def test_scroll_quote_and_place():
    q = {"kind": "quote", "text": "“Word.”", "author": "A", "source": "B", "at": "end", "share": .5}
    assert maps.normalize(q)["text"] == "Word." and maps.normalize(q)["at"] == "end"
    for bad in ({**q, "source": ""}, {**q, "text": ""}, {"kind": "scroll", "lines": []}, {"kind": "scroll"}):
        with pytest.raises(ValueError):
            maps.normalize(bad)
    text = "First phrase of the scene here. The second phrase is a little longer than that."
    slots, at = maps.layout(text, 12, maps.normalize(q), 1)
    assert at == len(slots) - 1 and len(slots) == 2 and abs(sum(slots) - 12) < .01
    slots, at = maps.layout(text, 12, maps.normalize({**q, "at": "start"}), 1)
    assert at == 0 and len(slots) == 2 and abs(sum(slots) - 12) < .01
    assert maps.layout(text, 12, maps.normalize({**q, "share": 1}), 2) == ([12], 0)
    assert smart.make_srt(["", "Hello there."], [3.2, 2.0]).split("\n")[1].startswith("00:00:03,200")


def test_chapter_card_is_drawn(tmp_path):
    from studio import maps_draw
    sc = maps_draw.scene({"spec": {"kind": "chapter", "title": "Forging an Army", "num": 2, "image": "none"}, "dur": 3.2, "lang": "en", "images": str(tmp_path)})
    assert np.abs(sc.frame(1.6).astype(int) - sc.frame(0)).mean() > 1 and sc.sounds()


def test_score_follows_scenes(tmp_path):
    import wave
    assert score.mood({"narration": "A siege and a battle."}, False) == "tension" and score.mood({"narration": "Quiet grass."}, False) == "calm"
    assert score.mood({"narration": "x", "map": {"kind": "battle"}}, True) == "battle" and score.mood({"narration": "x"}, True) == "final"
    parts = [{"dur": 9, "mood": "calm", "chapter": True}, {"dur": 7, "mood": "battle"}, {"dur": 8, "mood": "tension", "chapter": True}, {"dur": 7, "mood": "final"}]
    out = score.make(parts, 37, tmp_path / "s.wav")
    with wave.open(str(out)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2) / 32768
    assert abs(len(x) / score.SR - 37) < .01 and .2 < np.abs(x).max() < .99
    loud = [np.sqrt((x[k * score.SR:(k + 3) * score.SR] ** 2).mean()) for k in range(1, 34, 3)]
    assert min(loud) > .02                                                   # без провалов в тишину
    assert np.abs(np.diff(x[:, 0])).max() < .2                               # без щелчков на стыках


def test_motion_words_and_flow_choice():
    assert motion.effects({"image_prompt": "Snow falls on the steppe, no fire"}) == ["snow"]
    assert motion.effects({"image_prompt": "Campfire inside a yurt, snow outside"}) == ["fire", "indoor"]
    ride, sit = {"motion_prompt": "Riders gallop across the plain."}, {"motion_prompt": "Slow push in on the map."}
    assert motion.flow_score(ride, False, False)[0] > motion.flow_score(sit, False, False)[0] == 0
    # толпа и стройка — Flow, руки, один герой и пустая улица — ноутбук
    assert motion.hard({"image_prompt": "Wide view of the city under construction, thousands of workers"})
    assert motion.hard({"image_prompt": "Two rival Mongol armies facing each other across a valley"})
    assert not motion.hard({"image_prompt": "Extreme close-up of rough hands sharpening an iron arrowhead, warriors far behind"})
    assert not motion.hard({"image_prompt": "An abandoned bazaar street, distant smoke, no people"})
    c = [{"key": "001", "n": 1, "score": 6}, {"key": "001_2", "n": 1, "score": 9}, {"key": "004", "n": 4, "score": 5}, {"key": "005", "n": 5, "score": 0}]
    assert motion.pick(c, 5) == ["001_2", "004"] and motion.pick(c, 1) == ["001_2"]


@pytest.mark.parametrize("move", motion.MOVES)
def test_live_frame(move, tmp_path):
    from studio import motion_draw
    y, x = np.mgrid[:270, :480]
    im = np.stack([x // 2, y // 2, (x + y) // 4], 2).astype(np.uint8)
    im[150:200, 200:240] = (40, 200, 255)                                    # костёр со светлой серединой
    im[165:190, 208:232] = (120, 240, 255)
    depth = np.clip((y - 90) / 180, 0, 1).astype(np.float32)
    sc = motion_draw.Scene(im, 4.0, move, ["fire", "snow", "mist"], depth)
    a, b = sc.frame(0.0), sc.frame(3.9)
    assert a.shape == (1080, 1920, 3) and np.abs(a.astype(int) - b).mean() > 1
    assert np.abs(sc.frame(1.0).astype(int) - sc.frame(1.0 + 1 / 30)).mean() < 12      # без рывков между соседними кадрами
    assert len(sc.flows) == 2
    sc.sound(tmp_path / "a.wav")
    assert (tmp_path / "a.wav").stat().st_size == 44 + 4 * 48000 * 2


@pytest.mark.parametrize("spec", [
    {"kind": "map", "realms": ["mongol_1206", "mongol_1221"], "neighbors": ["jin", "khwarazm"]},
    {"kind": "map", "realms": ["golden_horde", "ilkhanate"], "title": "1300"},
    {"kind": "map", "route": ["samarkand", "tabriz"], "army": "JEBE", "count": "20 000", "cities": ["baghdad"]},
    {"kind": "map", "cities": ["venice"]},
    {"kind": "quote", "text": "A long saying about the steppe. " * 8, "author": "KHAN", "source": "Chronicle", "portrait": ["001", .5, .4, .2]},
    {"kind": "quote", "text": "Short.", "author": "KHAN", "source": "Chronicle"},
    {"kind": "scroll", "title": "ORDER", "lines": ["1259 | Möngke dies", "one plain line", "1264 | " + "x" * 60], "image": "001"},
    *({"kind": "battle", "plan": p, "winner": "A", "loser": "B", "river": p == "feint", "insets": ["001"]} for p in maps.PLANS)])
def test_every_kind_is_drawn(spec, tmp_path):
    from studio import maps_draw
    (tmp_path / "001.png").write_bytes(png_bytes())
    sc = maps_draw.scene({"spec": maps.normalize(spec), "dur": 6.0, "lang": "ru", "images": str(tmp_path)})
    a, b = sc.frame(.0), sc.frame(4.5)
    assert a.shape == b.shape == (1080, 1920, 3) and a.std() > 8 and np.abs(a.astype(int) - b).mean() > 1
    assert all(0 <= e[1] <= 6.5 for e in sc.sounds())


WIKI = {"Battle of the Kalka River": "The Battle of the Kalka River was fought between the Mongol Empire and several Rus' principalities in 1223. "
        "The Mongols won after a feigned retreat drew the pursuing army apart over several days."}


def fake_wiki(monkeypatch):
    async def article(client, name):
        return {"title": name, "url": "https://en.wikipedia.org/wiki/Kalka", "text": WIKI[name]} if name in WIKI else None
    monkeypatch.setattr(facts, "article", article)
    monkeypatch.setattr(facts, "_cache", {})


async def judge(task, prompt, schema, parts=None, on_switch=None):
    """Сцена 1 — верный факт, сцена 2 — вывод с выдуманной цитатой, пока реплику не исправят."""
    meta = {"provider": "gemini", "model": "g", "usd": 0, "tokens": 1}
    if task == "facts_plan":
        import re
        ns = [(int(n), t) for n, t in re.findall(r"^\[(\d+)\] (.*)$", prompt, re.M)]
        return {"claims": [{"n": n, "claim": "Battle of the Kalka River 1223 " + t[:20], "articles": list(WIKI)} for n, t in ns]}, meta
    if task == "facts":
        import re
        res = [{"id": int(i), "verdict": "confirmed", "source": 1, "note": "ок",
                "quote": "won after a feigned retreat drew" if n != "2" or "Fixed" in c else "a million riders came from the east"}
               for i, n, c in re.findall(r"^(\d+)\. \(сцена (\d+)\) (.*)$", prompt, re.M)]
        return {"results": res, "fixes": [{"n": 2, "narration": "Fixed words say what the chronicle says."}]}, meta
    if task == "maps":
        base = {k: [] for k in ("realms", "neighbors", "cities", "route")} | {k: "" for k in ("title", "army", "count", "winner", "loser")} | {"plan": "feint", "river": False}
        return {"maps": [{**base, "n": 1, "kind": "map", "realms": ["mongol_1221"], "neighbors": ["rus"]},
                         {**base, "n": 3, "kind": "battle", "title": "KALKA, 1223", "winner": "MONGOLS", "loser": "RUS", "river": True},
                         {**base, "n": 4, "kind": "map", "realms": ["atlantis"]}, {**base, "n": 99, "kind": "map", "realms": ["rus"]}]}, meta
    return await fake_ask(task, prompt, schema, parts, on_switch)


def test_quotes_must_be_real(monkeypatch):
    fake_wiki(monkeypatch)
    text = WIKI["Battle of the Kalka River"]
    assert facts.quoted("fought between the Mongol Empire, and several Rus principalities", text)
    assert not facts.quoted("fought between the Roman Empire", text) and not facts.quoted("The", text) and not facts.quoted("", text)

    async def ask(task, prompt, schema):
        return (await judge(task, prompt, schema))[0]
    s = {"scenes": [{"n": 1, "narration": "one"}, {"n": 2, "narration": "two"}]}
    r = asyncio.run(facts.check(s["scenes"], ask))
    assert [c["verdict"] for c in r["claims"]] == ["confirmed", "not_found"] and list(r["fixes"]) == ["2"]
    f = {**r, "seen": {str(x["n"]): facts.scene_fp(x) for x in s["scenes"]}}
    assert [p["n"] for p in facts.problems(s, f)] == [2]
    r["claims"][1]["accepted"] = "книга"
    assert not facts.problems(s, f)
    s["scenes"][0]["map"] = {"kind": "map"}                # карта изменилась — проверка устарела
    assert facts.problems(s, f)[0]["why"] == "не проверена"
    s["scenes"][0].update(sources=[{"title": "Книга"}], checked=facts.scene_fp(s["scenes"][0]))
    assert not facts.problems(s, f) and "Книга" in facts.sources_text(s, f)


def test_wikipedia_rules(monkeypatch):
    """Один запрос за раз, ожидание после 429, понятный отказ, поиск, если статьи нет."""
    import httpx
    seen, busy = [], []
    page = "<table><tr><td><p>box</p></td></tr></table><p>The battle<sup>[1]</sup> was fought in <b>1223</b>." + " word" * 80 + "</p><ul><li>item</li></ul>"

    async def serve(req):
        assert not busy and "fact-check" in req.headers["user-agent"]
        busy.append(1)
        await asyncio.sleep(.01)
        busy.pop()
        seen.append(req.url.path)
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        if "search" in req.url.path:
            return httpx.Response(200, json={"pages": [{"title": "Kalka River"}] if req.url.params["q"] == "Kalka fight" else []})
        return httpx.Response(200, text=page) if req.url.path.endswith("Kalka_River") else httpx.Response(404)
    real = httpx.AsyncClient
    monkeypatch.setattr(facts.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(serve), **k))
    monkeypatch.setattr(facts, "PAUSE", 0)
    monkeypatch.setattr(facts, "_cache", {})
    r = asyncio.run(facts.library(["Kalka River", "Kalka fight", "Nothing"]))
    assert r["Nothing"] is None and r["Kalka fight"]["title"] == "Kalka River" and r["Kalka River"]["url"].endswith("/wiki/Kalka_River")
    assert r["Kalka River"]["text"].startswith("The battle was fought in 1223.") and "box" not in r["Kalka River"]["text"]
    n = len(seen)
    asyncio.run(facts.library(["Kalka River"]))
    assert len(seen) == n                                    # из памяти
    serve_403 = lambda req: httpx.Response(403, text="robot policy")  # noqa: E731
    monkeypatch.setattr(facts.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(serve_403), **k))
    monkeypatch.setattr(facts, "CONTACT", "")
    with pytest.raises(RuntimeError, match="FACT_CONTACT"):
        asyncio.run(facts.library(["Other"]))


def test_maps_and_history_to_video(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    fake_wiki(monkeypatch)
    monkeypatch.setattr(app.llm, "ask_json", judge)
    monkeypatch.setattr(app, "FACT_GATE", True)
    pid = c.post("/api/projects", json={"name": "Карты", "query": "q"}).json()["id"]
    url = f"/api/projects/{pid}"
    c.post(f"{url}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"})
    c.post(f"{url}/summary")
    c.post(f"{url}/script", json={"minutes": 2, "review": False})
    get = lambda: c.get(url).json()  # noqa: E731
    c.post(f"{url}/maps", json={})
    p = get()
    sc = p["script"]["scenes"]
    assert sc[0]["map"]["share"] == .65 and sc[2]["map"]["insets"] == ["003"] and "map" not in sc[3] and "atlantis" in "\n".join(p["log"])
    assert c.put(f"{url}/maps/4", json={"kind": "map", "realms": ["atlantis"]}).status_code == 400
    assert c.put(f"{url}/maps/4", json={"kind": "map", "cities": ["kiev"]}).status_code == 200
    assert c.delete(f"{url}/maps/4").status_code == 200 and c.put(f"{url}/maps/44", json={}).status_code == 404
    c.post(f"{url}/images")
    assert len(get()["images"]) == 6                       # 003 — врезка в схеме боя, её рисуем
    assert app.not_needed({"scenes": [{"n": 1, "map": {"share": 1.0}}, {"n": 2, "map": {"share": .6}}, {"n": 3}]}) == {"001"}
    c.post(f"{url}/voice", json={"langs": ["en"]})

    c.post(f"{url}/montage", json={"langs": ["en"]})
    assert "история не сверена" in get()["status"]["montage"]["msg"]
    c.post(f"{url}/facts", json={})
    p = get()
    assert [x["n"] for x in p["fact_problems"]] == [2], p["status"]["script"]
    c.post(f"{url}/montage", json={"langs": ["en"]})
    assert "[2]" in get()["status"]["montage"]["msg"]
    c.post(f"{url}/facts/fix")
    p = get()
    assert p["fact_problems"] == [] and p["script"]["scenes"][1]["narration"].startswith("Fixed") and p["script_draft"]
    c.post(f"{url}/voice", json={"langs": ["en"]})
    c.post(f"{url}/montage", json={"langs": ["en"]})
    p = get()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    assert set(p["maps"]) == {"1", "3"}
    out = tmp / "projects" / pid / "output"
    assert "wikipedia.org" in (out / "sources.txt").read_text("utf-8")
    assert abs(app.ffprobe_dur(out / "video_en.mp4") - (sum(p["timings"]["en"]) + 14)) < 0.5
    assert (tmp / "projects" / pid / "work" / "en" / "score.wav").stat().st_size > 32000 * 4 * 10      # своя музыка подложена
    # в начале сцены 3 действительно схема боя (трава), а не чёрный кадр
    png = tmp / "f.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "3", "-i", str(tmp / "projects" / pid / "work" / "en" / "003.mp4"), "-frames:v", "1", str(png)], check=True)
    assert cv2.imdecode(np.fromfile(png, np.uint8), 1).std() > 20
    before = sorted((tmp / "projects" / pid / "maps").iterdir())
    c.post(f"{url}/montage", json={"langs": ["en"]})
    assert sorted((tmp / "projects" / pid / "maps").iterdir()) == before     # второй раз карты не рисуются
