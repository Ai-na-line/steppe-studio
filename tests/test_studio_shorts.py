"""Shorts: разбор ответа модели, время слов, рисование и весь путь от кнопки до файла."""
import asyncio
import json
import subprocess
import wave

import numpy as np
import pytest
from PIL import Image

from studio import llm, shorts, shorts_draw
from tests.test_studio_v4 import fake_ask, studio  # noqa: F401

SAY = ["One crime brought down an empire.", "A Mongol caravan stops at Otrar.", "The governor seizes it.", "Its merchants are killed.",
       "The war with Khwarazm has begun at last.", "The Shah lost his empire.", "It took the riders only three years.", "Great walled cities did not save him from them.", "Who was to blame?"]


def plan(**kw):
    beats = [{"say": x, "big": x.split()[1], "shot": f"00{i % 6 + 1}"} for i, x in enumerate(SAY)]
    return {"title": "One crime", "why": "w", "question": "Who?", "hashtags": ["#history", "mongol empire"], "beats": beats, **kw}


def test_clean_repairs_and_rejects():
    have = {"001", "001_2", "002", "003", "004", "005", "006"}
    d = plan()
    d["beats"][0]["big"] = "nothing here"
    d["beats"][1]["shot"] = "001-2"
    d["beats"][2]["shot"] = "099"
    got = shorts.clean(d, have)
    assert got["beats"][0]["big"] == [2, 3]                                    # самое длинное слово: brought
    assert got["beats"][1]["shot"] == "001_2" and got["beats"][2]["shot"] in have
    assert all(a["shot"] != b["shot"] for a, b in zip(got["beats"], got["beats"][1:]))
    assert got["hashtags"] == ["history", "mongolempire"] and shorts.describe(got).endswith("#Shorts")
    with pytest.raises(ValueError):
        shorts.clean(plan(beats=d["beats"][:3]), have)
    with pytest.raises(ValueError):
        shorts.clean(plan(beats=[{"say": "word " * 20, "big": "word", "shot": "001"}] * 7), have)


def test_words_follow_the_voice():
    marks = [[.1, .3, "The"], [.35, .6, "Shah's"], [.7, 1., "empire"]]
    assert shorts.times(["The", "Shah's", "empire."], marks, 1.2) == [.1, .35, .7]
    split = [[.1, .3, "The"], [.35, .5, "Shah"], [.5, .6, "s"], [.7, 1., "empire"]]
    assert shorts.times(["The", "Shah's", "empire."], split, 1.2) == [.1, .35, .7]
    odd = shorts.times(["In", "1218,", "war"], [[.1, .2, "In"], [.2, .9, "twelve eighteen"], [1., 1.2, "war"]], 1.4)
    assert odd[0] == .1 and odd == sorted(odd) and odd[-1] < 1.2                # числа прочитаны словами
    got = shorts.clean(plan(), {"001", "002", "003", "004", "005", "006"})["beats"]
    line = shorts.timeline(got, [([], 1.5)] * len(got))
    assert all(abs(a["start"] + a["dur"] - b["start"]) < .01 for a, b in zip(line, line[1:])) and line[-1]["dur"] > line[0]["dur"] + 1


def test_mask_choice():
    a = np.zeros((1024, 1024), np.float32)
    a[300:1024, 300:700] = 1
    assert shorts_draw.good(a) is not None
    assert shorts_draw.good(a * .5) is None                                    # модель не уверена
    two = np.zeros_like(a)
    two[500:1024, :160] = two[500:1024, -160:] = 1
    assert shorts_draw.good(two) is None                                       # люди по краям, в середине пусто
    top = np.zeros_like(a)
    top[:, 200:800] = 1
    assert shorts_draw.good(top) is None                                       # голова срезана краем кадра


@pytest.mark.parametrize("word", ["INTERNATIONALIZATION", "ӘҒҚҢӨҰҮҺІ", "1218,"])
def test_text_stays_clear_of_youtube_buttons(word):
    words = ["When", word, *("the riders came back across the river again".split())]
    for theme in shorts_draw.THEMES:
        got, end = shorts_draw.layout(words, [1, 2], theme)
        assert len(got) == len(words) and end < 1000
        assert all(x + im.shape[1] <= 1000 and x >= 40 and y > 180 for im, x, y, _ in got)


def test_draws_hero_and_card(tmp_path, monkeypatch):
    rng = np.random.default_rng(1)
    Image.fromarray(rng.integers(0, 255, (270, 480, 3), np.uint8)).resize((960, 540)).save(tmp_path / "a.png")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=24:d=1", str(tmp_path / "c.mp4")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=300:d=1.2", str(tmp_path / "v.mp3")], check=True)
    with wave.open(str(tmp_path / "m.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(32000), w.writeframes(bytes(64000 * 4))
    m = np.zeros((1024, 1024), np.float32)
    m[250:, 300:700] = 1
    pic = str(tmp_path / "a.png")
    monkeypatch.setattr(shorts_draw, "masks", lambda paths: {pic: m})
    b = {"words": ["One", "crime"], "big": [1, 2], "at": [0, .3], "cut": 0, "voice": 1., "sound": str(tmp_path / "v.mp3")}
    beats = [{**b, "image": pic, "media": pic, "start": 0, "dur": 1.2}, {**b, "image": "", "media": str(tmp_path / "c.mp4"), "start": 1.2, "dur": 1.3}]
    (tmp_path / "j.json").write_text(json.dumps({"beats": beats, "music": str(tmp_path / "m.wav"), "full": "Full story", "brand": "X"}), "utf-8")
    out = tmp_path / "o.mp4"
    shorts_draw.main(str(tmp_path / "j.json"), str(out))
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(out)], capture_output=True, text=True)
    j = json.loads(r.stdout)
    assert abs(float(j["format"]["duration"]) - 2.5) < .1 and {s["codec_type"] for s in j["streams"]} == {"video", "audio"}
    assert next((s["width"], s["height"]) for s in j["streams"] if s["codec_type"] == "video") == (1080, 1920)
    for t, name in ((1.0, "h"), (2.2, "c")):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1", str(tmp_path / f"{name}.png")], check=True)
    h, c = (np.asarray(Image.open(tmp_path / f"{x}.png").convert("RGB")).astype(int) for x in "hc")
    hero = h[1500:1700, 450:630]
    assert np.abs(hero[..., 0] - hero[..., 2]).mean() < 45                     # герой чёрно-белый
    assert np.ptp(c[1000:1500, 200:880], axis=2).mean() > 60                   # клип в рамке цветной


def test_button_to_file(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    asked, said = [], []

    async def ask(task, prompt, schema, **kw):
        if schema is shorts.SCHEMA:
            asked.append(prompt)
            return plan(title="Bad 9999" if len(asked) == 1 else f"Story {len(asked)}"), {"provider": "gemini", "model": "g", "usd": 0, "tokens": 1}
        if schema is shorts.CHECK_SCHEMA:
            rows = prompt.split("Фразы:\n")[1].split("\nВерни")[0].splitlines()
            return {"lines": [{"n": i, "ok": "9999" not in x, "why": "нет такого числа"} for i, x in enumerate(rows, 1)]}, {"provider": "gemini", "model": "g", "usd": 0, "tokens": 1}
        return await fake_ask(task, prompt, schema, **kw)

    async def speak(text, voice, out):
        said.append(text)
        out.write_bytes(b"x")
        return [[.1, .9, text]]
    monkeypatch.setattr(app.llm, "ask_json", ask)
    monkeypatch.setattr(shorts, "speak", speak)
    monkeypatch.setattr(app.narrator, "make", lambda text, out, *a: said.append(text) or out.write_bytes(b"x") and [[.1, .9, text]])
    monkeypatch.setattr(app, "ffprobe_dur", lambda p: 1.)
    monkeypatch.setattr(app.score, "make", lambda *a: None)
    monkeypatch.setattr(shorts, "render", lambda job, out: out.write_bytes(b"video") and out)
    pid = c.post("/api/projects", json={"name": "Калка", "query": "q"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/shorts/en").status_code == 400
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"})
    c.post(f"/api/projects/{pid}/summary")
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False})
    monkeypatch.setattr(app, "FACT_GATE", False)
    c.post(f"/api/projects/{pid}/shorts/en")
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    assert "6 кадров" in get()["status"]["montage"]["msg"]                      # кадров ещё нет
    c.post(f"/api/projects/{pid}/images")
    c.post(f"/api/projects/{pid}/shorts/en")
    p = get()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    s = p["shorts"][0]
    assert s["title"] == "Story 2" and "нет такого числа" in asked[1] and len(said) == len(SAY)   # неточный вариант переписан
    f = tmp / "projects" / pid / "output" / s["file"]
    assert f.exists() and p["outputs"] == [] and not list((tmp / "projects" / pid / "work").glob("short_*"))
    c.post(f"/api/projects/{pid}/shorts/en")
    assert "Story 2" in asked[2] and len(get()["shorts"]) == 2                  # вторая история не повторяет первую
    assert c.delete(f"/api/projects/{pid}/shorts/{s['id']}").status_code == 200 and not f.exists()
    assert c.delete(f"/api/projects/{pid}/shorts/{s['id']}").status_code == 404
    monkeypatch.setattr(app, "FACT_GATE", True)                                # несверенная история в Shorts не идёт
    c.post(f"/api/projects/{pid}/shorts/en")
    assert get()["status"]["montage"]["state"] == "error"


def test_lost_connection_is_retried(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, **kw):
            calls.append(url)
            if len(calls) < fail:
                raise llm.httpx.ConnectError("")
            return llm.httpx.Response(200)

    async def nosleep(_): pass
    monkeypatch.setattr(llm.httpx, "AsyncClient", Client)
    monkeypatch.setattr(llm.asyncio, "sleep", nosleep)
    fail = 3
    assert asyncio.run(llm.post_retry("u", {}, 5)).status_code == 200 and len(calls) == 3
    calls.clear()
    fail = 99
    with pytest.raises(llm.LLMError, match="нет связи"):
        asyncio.run(llm.post_retry("u", {}, 5))
    assert len(calls) == 5


def test_frames_do_not_repeat():
    have = {f"{n:03d}{x}" for n in range(1, 13) for x in ("", "_2", "_3")}
    want = [("006", "006_2"), ("006_2", "006_3"), ("006_3", ""), ("006_2", "007"), ("006_3", "006"), ("006_2", ""), ("006_3", "006_2"), ("", "x")]
    got = shorts.frames(want, have)
    keys = [k for k, _ in got]
    assert keys[:4] == ["006", "006_2", "006_3", "007"] and got[4] == ("006", 1) or got[4] == ("006_3", 1)
    assert max(keys.count(k) for k in keys) <= 2 and len(set(keys)) >= 6                      # раньше тут было три кадра на весь ролик
    assert all(a != b for a, b in zip(keys, keys[1:])) and all(n == keys[:i].count(k) for i, (k, n) in enumerate(got))
    assert {k[:3] for k in keys} == {"006", "007"}                                            # чужие сцены в историю не попадают
    few = shorts.frames([("001", "002"), ("001", "003")] * 5, {"001", "002", "003", "009"})[:9]
    assert "009" not in dict(few) and len(few) == 9 and all(a[0] != b[0] for a, b in zip(few, few[1:]))
    assert shorts.frames([("001", "")] * 2, {"001"}) == [("001", 0), ("001", 1)]
    with pytest.raises(ValueError):
        shorts.clean(plan(beats=plan()["beats"][:7]), {"001", "002", "003", "004", "005", "006"}, strict=True)          # семь экранов — просим полнее


def test_second_look_is_another_view(tmp_path):
    a = np.full((360, 640, 3), 90, np.uint8)
    a[200:, 420:] = np.random.default_rng(1).integers(0, 255, (160, 220, 3), np.uint8)
    f = tmp_path / "a.png"
    Image.fromarray(a).save(f)
    one, two = (shorts_draw.Clip(str(f), (936, 700), close=c).at(0) for c in (False, True))
    assert one.shape == two.shape == (700, 936, 3) and np.abs(one - two).mean() > 10 and two.std() > one.std()   # крупно и там, где детали
