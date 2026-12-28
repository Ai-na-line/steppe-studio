"""Раскадровка, несколько планов в сцене, титры. Модели подменены, FFmpeg настоящий."""
import asyncio
import json
import subprocess

import pytest

from studio import shots, smart
from tests.test_studio_v4 import fake_ask, png_bytes, studio  # noqa: F401


def test_shot_helpers():
    assert shots.key(3) == "003" and shots.key(3, 2) == "003_2"
    for name, want in (("scene-003-2.mp4", "003_2"), ("003_2.png", "003_2"), ("scene_3.mp4", "003"),
                       ("Scene-012 (1).mp4", "012"), ("Rider_7e85.mp4", None), ("scene-000.mp4", None),
                       ("../scene-1.mp4", None)):
        assert shots.file_key(name) == want, name
    text = "First phrase ends here. Then a much longer second phrase goes on, and the third closes it."
    for dur, count in ((12.0, 3), (5.0, 3), (1.5, 3), (30.0, 5)):
        c = shots.cuts(text, dur, count)
        assert abs(sum(c) - dur) < 1e-6 and 1 <= len(c) <= count
        assert len(c) == 1 or min(c) >= shots.MIN_SLOT - 1e-6
    a = shots.ass([(0, 2, "Title", "Степь {\\b1} мир"), (1, 3, "End", ["a", "b"])])
    assert "Степь (/b1) мир" in a and r"a\Nb" in a
    ev = shots.srt_events(smart.make_srt(["Hello there. Another line."], [4.0]))
    assert ev and ev[0][2] == "Sub"


def test_fast_scene_keeps_all_shots():
    from studio import maps
    text = "At first, walls defeated them. Besieging the Tangut capital in 1209, they flooded their own camp. But they learned, and with Chinese engineers they took Zhongdu, today's Beijing, in 1215."
    spec = maps.normalize({"kind": "scroll", "title": "T", "lines": ["1209 | a", "1215 | b"], "share": .42})
    usual, fast = maps.layout(text, 15.28, spec, 5)[0], maps.layout(text, 15.28, spec, 5, 1.9)[0]
    assert len(usual) < 6 and len(fast) == 6 and abs(sum(fast) - 15.28) < 1e-6 and min(fast) >= 1.9 - 1e-6
    s = {"scenes": [{"narration": "one two three four five six", "min_shot": v} for v in (.2, 9, "x")]}
    assert [sc.get("min_shot") for sc in smart.normalize_script(s)["scenes"]] == [shots.FAST, shots.MIN_SLOT, None]


def test_pause_shows_spare_shot():
    assert shots.hold([3, 3], 0, True) == [3, 3]
    assert shots.hold([3, 3], 2.4, True) == [3, 3, 2.4] and shots.hold([3, 3], 2.4, False) == [3, 5.4]
    assert shots.hold([3, 3], 1.0, True) == [3, 4.0]
    s = {"scenes": [{"narration": "one two three four five six", "pause": p, "vol": v, "shots": [{"image_prompt": "x", "vol": v}]}
                    for p, v in ((2, .5), (99, 99), ("x", "nan"))]}
    got = smart.normalize_script(s)["scenes"]
    assert [sc.get("pause") for sc in got] == [2, shots.PAUSE, None] and [sc.get("vol") for sc in got] == [.5, 4, None]
    assert [sc["shots"][0].get("vol") for sc in got] == [.5, 4, None] and shots.of_scene(got[0])[0]["vol"] == .5


def test_insert_in_the_middle():
    from studio import maps
    text = "In 1218, a governor seized a caravan, and its merchants were killed. This time, walls did not stop them. Bukhara fell. Samarkand fell. By 1221, the empire had fallen."
    spec = maps.normalize({"kind": "map", "cities": ["bukhara"], "share": .4, "at": "middle", "start": .4, "before": 1})
    slots, at = maps.layout(text, 14, spec, 3)
    assert at == 1 and len(slots) == 3 and abs(sum(slots) - 14) < 1e-6 and 4.5 < slots[1] < 7
    assert maps.layout(text, 14, spec, 0) == ([14], 0)
    short = maps.normalize({**spec, "share": .25})
    assert short["share"] == .25 and maps.normalize({**spec, "share": .25, "at": "start"})["share"] == .4
    assert 3 <= maps.layout(text, 14, short, 3)[0][1] < 5


def test_every_clip_sounds_in_its_place(tmp_path):
    """Тихий клип с 0 по 2 с, громкий с 2 по 4, потом тишина диктора: звук слышен там, где его план."""
    import subprocess
    from studio import cut
    def clip(name, hz, vol):
        f = tmp_path / name
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=s=320x180:r=30:d=3", "-f", "lavfi", "-i",
                        f"sine={hz}:d=3,volume={vol}", "-shortest", str(f)], check=True)
        return f
    a, b, voice, out = clip("a.mp4", 300, .1), clip("b.mp4", 3000, 1), tmp_path / "v.wav", tmp_path / "o.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=d=1", str(voice)], check=True)
    def level(t0, hz):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(t0), "-t", "0.8", "-i", str(out), "-af",
                            f"bandpass=f={hz}:w=100,bandpass=f={hz}:w=100,volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(r.split("mean_volume: ")[1].split()[0])
    for vols, insert in ((None, None), (None, 0), ([1, 0], None)):
        cmd, dur = cut.scene_cmd([a, b], [2.0, 4.0], voice, out, zoom=lambda i, n: None, vols=vols, insert=insert, quiet=4.0)
        subprocess.run(cmd, check=True)
        assert abs(cut.probe(out)["dur"] - 6) < .1 and level(.6, 300) > level(2.8, 300) + 20
        if vols:
            assert level(2.8, 3000) < -60
        else:
            assert level(2.8, 3000) > level(.6, 3000) + 20 and level(4.9, 3000) > level(2.8, 3000) + 5


def test_review_drops_old_shots():
    s = {"scenes": [{"n": 1, "narration": "a", "shots": [{"image_prompt": "x"}]}], "hook": ""}
    s, _ = smart.apply_review(s, {"revised_scenes": [{"n": 1, "narration": "b"}]})
    assert "shots" not in s["scenes"][0]


async def ask(task, prompt, schema, parts=None, on_switch=None):
    if task != "shots":
        return await fake_ask(task, prompt, schema, parts, on_switch)
    src = json.loads(prompt.split("СЦЕНЫ:\n", 1)[1])
    data = {"scenes": [{"n": x["n"], "sound": "wind", "shots": [
        {"beat": f"деталь {k}", "image_prompt": f"img {x['n']} {k}" + (" Mongol army" if x['n'] % 2 == 0 else ""), "motion_prompt": "push in.", "sound": "hooves"}
        for k in (2, 3)]} for x in src]}
    shots_schema = shots.STORYBOARD_SCHEMA
    assert schema is shots_schema
    return data, {"provider": "gemini", "model": "g", "usd": 0, "tokens": 1}


def test_storyboard_to_video(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app.llm, "ask_json", ask)
    pid = c.post("/api/projects", json={"name": "Планы", "query": "q"}).json()["id"]
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"})
    c.post(f"/api/projects/{pid}/summary")
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False})
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    assert c.post(f"/api/projects/{pid}/storyboard", json={"per": 3}).status_code == 200
    p = get()
    assert "18 планов" in p["status"]["script"]["msg"], p["status"]["script"]

    # один отклонённый кадр не останавливает остальные
    async def picky(prompt, ref=None):
        if "img 2 3" in prompt:
            raise RuntimeError("safety system")
        return png_bytes()
    monkeypatch.setattr(app, "make_image", picky)
    c.post(f"/api/projects/{pid}/images")
    p = get()
    assert len(p["images"]) == 17 and p["status"]["images"]["state"] == "error"
    assert "002_3" in p["status"]["images"]["msg"]

    # короткая реплика вмещает один план — советуем только то, что попадёт в ролик
    q = c.get(f"/api/projects/{pid}/flow-queue").json()
    assert sorted(x["key"] for x in q["queue"]) == ["001", "002", "003", "004", "005", "006"]
    # длинная реплика вмещает все планы; отобранные стоят первыми, не больше одного со сцены
    with monkeypatch.context() as mp:
        mp.setattr(app.smart, "words", lambda t: 60)
        q = c.get(f"/api/projects/{pid}/flow-queue").json()
    best = [x for x in q["queue"] if x["pick"]]
    assert q["count"] == 17 and q["queue"][:len(best)] == best and 1 <= len(best) <= app.FLOW_PER_DAY
    assert len({x["n"] for x in best}) == len(best) and all(x["who"] == "flow" for x in best)
    extra = next(x for x in q["queue"] if x["key"] == "001_2")
    assert extra["save_as"] == "scene-001-2.mp4" and "Audio: hooves" in extra["prompt"]

    clip = tmp / "c.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:d=2", "-f", "lavfi", "-i",
                    "sine=frequency=200:duration=2", "-pix_fmt", "yuv420p", str(clip)], check=True)
    r = c.post(f"/api/projects/{pid}/media", files=[
        ("files", ("scene-001-2.mp4", clip.read_bytes(), "video/mp4")),
        ("files", ("scene-002-3.png", png_bytes(), "image/png")),
        ("files", ("scene-009.mp4", clip.read_bytes(), "video/mp4")),
        ("files", ("scene-003.mp4", b"broken", "video/mp4"))]).json()
    assert [x["key"] for x in r["placed"]] == ["001_2", "002_3"] and len(r["skipped"]) == 2
    p = get()
    assert p["clips"] == ["001_2.mp4"] and p["stale_shots"] == []

    c.post(f"/api/projects/{pid}/voice", json={"langs": ["en"]})
    assert c.put(f"/api/projects/{pid}/look", json={"credits": "Канал\nИсточники"}).status_code == 200
    c.post(f"/api/projects/{pid}/montage", json={"langs": ["en"]})
    p = get()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    assert "планов 12" in "\n".join(p["log"])  # 5,85 с на сцену: помещается два плана из трёх
    vid = tmp / "projects" / pid / "output" / "video_en.mp4"
    assert abs(app.ffprobe_dur(vid) - (sum(p["timings"]["en"]) + 14)) < 0.5
    work = tmp / "projects" / pid / "work" / "en"
    assert "Канал" in (work / "end.ass").read_text("utf-8") and "Title" in (work / "001.ass").read_text("utf-8")

    # своя запись встаёт вместо синтеза, и повторная озвучка её не трогает
    wav = tmp / "v.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=3.4", str(wav)], check=True)
    def own(name, data):
        return c.post(f"/api/projects/{pid}/media", files=[("files", (name, data, "audio/wav"))]).json()
    assert own("voice-en-002.wav", wav.read_bytes())["placed"][0]["key"] == "голос en 002"
    mp3 = tmp / "projects" / pid / "audio" / "en" / "002.mp3"
    assert abs(app.ffprobe_dur(mp3) - 3.4) < 0.15 and get()["stale_voice"]["en"] == []
    before = mp3.read_bytes()
    for name, data in (("voice-en-099.wav", wav.read_bytes()), ("voice-xx-001.wav", wav.read_bytes()),
                       ("voice-ru-001.wav", wav.read_bytes()), ("voice-en-002.wav", b"broken")):
        assert own(name, data)["placed"] == [], name
    app.ACTIVE.add((pid, "montage"))
    assert "монтаж" in own("voice-en-002.wav", wav.read_bytes())["skipped"][0]
    app.ACTIVE.discard((pid, "montage"))
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["en"]})
    assert mp3.read_bytes() == before and not list(mp3.parent.glob(".*"))

    # новая раскадровка не удаляет старые клипы, а убирает их в архив
    c.post(f"/api/projects/{pid}/storyboard", json={"per": 2, "force": True})
    p = get()
    assert p["clips"] == [] and list((tmp / "projects" / pid / "archive" / "clips").glob("001_2_*.mp4"))
    assert c.post(f"/api/projects/{pid}/shots/001_9/image").status_code == 404


def test_hermes_folder(studio, monkeypatch, tmp_path):  # noqa: F811
    app, c, tmp = studio
    box = tmp_path / "hermes"
    box.mkdir()
    (box / "old.png").write_bytes(png_bytes())
    (tmp_path / "secret.png").write_bytes(png_bytes())
    monkeypatch.setattr(app, "HERMES_IMAGES_DIR", box)
    monkeypatch.setattr(app, "HERMES_API_KEY", "test")
    turn = {}

    class Client:
        def __init__(self, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, json, headers):
            assert "curl" not in json["messages"][0]["content"]
            for name, data in turn["files"].items():
                (box / name).write_bytes(data)
            body = {"choices": [{"message": {"content": turn["reply"]}}]}
            return type("R", (), {"status_code": 200, "text": "", "json": lambda self: body})()
    monkeypatch.setattr(app.httpx, "AsyncClient", Client)

    def run(reply, **files):
        turn.update(reply=reply, files={k.replace("__", "."): v for k, v in files.items()})
        return asyncio.run(app.hermes_image("x"))
    assert run("FILE: a.png", a__png=png_bytes()) == png_bytes()
    assert run("MEDIA:/opt/data/cache/images/b.png", b__png=png_bytes()) == png_bytes()
    assert run("done", c__png=png_bytes()) == png_bytes()
    for reply, files in (("FILE: old.png", {}), ("FILE: ../secret.png", {}), ("ERROR rejected by safety system", {}),
                         ("FILE: bad.png", {"bad__png": b"x" * 5000}),
                         ("done", {"d__png": png_bytes(), "e__png": png_bytes()})):
        with pytest.raises(RuntimeError):
            run(reply, **files)


def test_xfade_inputs_have_frame_rate(tmp_path):
    """FFmpeg 7 (на сервере) требует постоянную частоту на входе xfade: fps должен идти после setpts."""
    from studio import cut
    pic = tmp_path / "a.png"
    pic.write_bytes(png_bytes())
    cmd, _ = cut.scene_cmd([pic, pic], [3.0, 3.0], pic, tmp_path / "o.mp4", zoom=lambda i, n: None)
    graph = cmd[cmd.index("-filter_complex") + 1].split(";")
    for part in graph[:2]:
        assert part.rindex("fps=") > part.rindex("setpts=")
