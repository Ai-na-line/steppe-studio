"""Диктор: даты и имена, выбор голоса, старые проекты. Настоящий голос проверяется, если его файлы есть на машине."""
import asyncio
import subprocess
from pathlib import Path

import pytest
from test_studio_resume import wait
from test_studio_v4 import studio  # noqa: F401

from studio import voice


@pytest.mark.parametrize("text,want", [
    ("In 1206, a great", "In twelve oh six, a great"), ("the 1180s.", "the eleven eighties."), ("Samarkand, 1977.", "Samarkand, nineteen seventy-seven."),
    ("In 712, Arab", "In seven twelve, Arab"), ("around 802 AD", "around eight oh two AD"), ("1206–1227", "twelve oh six to twelve twenty-seven"),
    ("12,000 men", "12,000 men"), ("by 300 men", "by 300 men"), ("1000 horses", "1000 horses"), ("in 2004", "in two thousand and four"),
    ("the 1200s", "the twelve hundreds"), ("$1500", "$1500"), ("1.1206", "1.1206")])
def test_dates_are_read_like_a_narrator(text, want):
    assert voice.spoken(text) == want


def test_phrases_and_hints():
    assert voice.phrases("He survived. In 1206, he won! \"Why?\" asked no one.") == ["He survived.", "In 1206, he won!", "\"Why?\" asked no one."]
    s = {"pronounce": {"Otrar": "Oh-trar", "Bukhara": "x"}}
    assert voice.extra(s, "At Otrar, in 1218") == {"Otrar": "Oh-trar"} and voice.extra({}, "Otrar") == {} and voice.extra({"pronounce": "x"}, "Otrar") == {}


def test_short_phrases_are_read_in_one_breath():
    assert voice.breaths("An arrow. A bolt of lightning. A fever. They cannot all be true.") == ["An arrow. A bolt of lightning. A fever.", "They cannot all be true."]
    assert voice.breaths("If he learns the khan is dead, he may fight on. So no one weeps. No one sends word.") == [
        "If he learns the khan is dead, he may fight on.", "So no one weeps. No one sends word."]
    assert voice.breaths("He won.") == ["He won."]


def script(**kw):
    return {"title": "T", "scenes": [{"narration": f"At Otrar number {i} the walls did not stop them." if i == 1 else f"Line {i} has quite enough words in it.",
                                      "image_prompt": "x", "motion_prompt": "y"} for i in (1, 2)], **kw}


def test_new_projects_get_george_and_old_ones_keep_their_voice(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    used, good = [], app.tts

    async def tts(text, v, out, **kw):
        used.append((v, kw.get("hints")))
        await good(text, v, out)
    monkeypatch.setattr(app, "tts", tts)
    new = lambda: c.post("/api/projects", json={"name": "Калка", "query": "q"}).json()["id"]  # noqa: E731
    pid = new()
    url = f"/api/projects/{pid}"
    assert c.put(f"{url}/script", json={"script": script(pronounce={"Otrar": "Oh-trar"})}).status_code == 200
    c.post(f"{url}/voice", json={"langs": ["en"]})
    p = wait(c, pid, lambda p: p["status"]["voice"]["state"] == "done")
    assert p["narrator"] == "george" and p["stale_voice"] == {"en": []} and sorted(used, key=str) == sorted([(voice.KEYS["george"], {"Otrar": "Oh-trar"}), (voice.KEYS["george"], {})], key=str)
    app.mutate(pid, lambda p: p["script"].update(pronounce={"Otrar": "Ot-rar"}))        # поправили имя: устарела только реплика с ним
    assert c.get(url).json()["stale_voice"] == {"en": [1]}
    assert c.put(f"{url}/narrator", json={"narrator": "microsoft"}).status_code == 200 and c.get(url).json()["stale_voice"] == {"en": [1, 2]}
    assert c.put(f"{url}/narrator", json={"narrator": "x"}).status_code == 422

    assert c.put(f"{url}/narrator", json={"narrator": "one"}).status_code == 200                  # голос № 1: свой ключ, подсказки работают, соседний ролик не тронут
    assert c.get(url).json()["stale_voice"] == {"en": [1, 2]} and set(c.get("/api/config").json()["narrators"]) == {"george", "one", "microsoft"}
    used.clear()
    c.post(f"{url}/voice", json={"langs": ["en"]})
    p = wait(c, pid, lambda p: p["status"]["voice"]["state"] == "done")
    assert p["narrator"] == "one" and p["stale_voice"] == {"en": []} and sorted(used, key=str) == sorted([(voice.KEYS["one"], {"Otrar": "Ot-rar"}), (voice.KEYS["one"], {})], key=str)
    assert c.get(f"/api/projects/{new()}").json()["narrator"] == "george"

    old = new()                                                                         # озвучен до появления George, поля narrator нет
    c.put(f"/api/projects/{old}/script", json={"script": script()})
    ln = [s["narration"] for s in c.get(f"/api/projects/{old}").json()["script"]["scenes"]]

    def past(p):
        p.pop("narrator")
        p["assets"]["voice"]["en"] = {str(i): app.smart.fp(x, app.VOICES["en"][1], app.VOICE_RATE) for i, x in enumerate(ln, 1)}
    app.mutate(old, past)
    (tmp / "projects" / old / "audio" / "en").mkdir(parents=True)
    p = c.get(f"/api/projects/{old}").json()
    assert p["narrator"] == "microsoft" and p["stale_voice"] == {"en": []}


def test_narrators_have_their_own_keys_and_george_keeps_his():
    assert voice.KEYS["george"] == "kokoro/bm_george/0.97" and set(voice.KEYS) == set(voice.VOICES) and len(voice.WHO) == len(voice.KEYS)
    assert all(abs(sum(mix.values()) - 1) < 1e-9 for mix, _ in voice.VOICES.values()) and set(voice.NAMES) <= set(voice.NAMES_US)


def test_tts_reads_with_the_chosen_narrator(studio, monkeypatch, tmp_path):  # noqa: F811
    app, _, _ = studio
    seen = []
    monkeypatch.undo()          # студия из теста озвучивает понарошку, здесь нужна настоящая развилка
    monkeypatch.setattr(voice, "make", lambda text, out, own=None, *a, who="george": seen.append((text, own, who)))
    for k in ("george", "one"):
        asyncio.run(app.tts("Hi", voice.KEYS[k], tmp_path / "a.mp3", hints={"x": "y"}))
    assert seen == [("Hi", {"x": "y"}, "george"), ("Hi", {"x": "y"}, "one")]


@pytest.mark.skipif(not (voice.MODELS / "kokoro.onnx").exists(), reason="нет файлов голоса")
def test_real_voice(tmp_path):
    out = tmp_path / "a.mp3"
    marks = voice.make("In 1206, he survived. Otrar fell.", out, {"Otrar": "Oh-trar"})
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
    assert [m[2] for m in marks] == "In 1206, he survived. Otrar fell.".split() and abs(marks[-1][1] - dur) < .15 and 2.5 < dur < 6
    assert "ɒtɹ" not in voice.sounds(voice._load().tokenizer, "Otrar fell.", {"Otrar": "Oh-trar"}) and not list(Path(tmp_path).glob(".*"))


@pytest.mark.skipif(not (voice.MODELS / "kokoro.onnx").exists(), reason="нет файлов голоса")
def test_real_voice_number_one(tmp_path):
    k, out = voice._load(), tmp_path / "a.mp3"
    assert voice.style(k, "george") == "bm_george" and voice.style(k, "one").shape == k.get_voice_style("am_onyx").shape
    marks = voice.make("August 1227. The Tangut king asked for one month.", out, who="one")
    assert out.stat().st_size > 20000 and 3 < marks[-1][1] < 8
    line = "Jochi and Yelu Chucai met by the Tong Pass, near Ulytau. Rashid al-Din wrote of Ketbuga and Aqsaq Qulan."
    p, plain = voice.sounds(k.tokenizer, line, {}, "one"), k.tokenizer.phonemize(line, "en-us")
    assert p != plain and all(voice.NAMES_US[w] in p for w in ("Jochi", "Yelu", "Chucai", "Tong Pass", "Ulytau", "al-Din", "Ketbuga", "Aqsaq", "Qulan"))
    assert "dʒˈəʊtʃi" in voice.sounds(k.tokenizer, "Jochi rode on.", {}) and "dʒˈoʊtʃi" in p
