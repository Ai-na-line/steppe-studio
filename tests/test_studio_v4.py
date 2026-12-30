"""Интеграционный тест конвейера v4 без внешних сервисов: модели, картинки и голос подменены,
FFmpeg настоящий. Запуск: python -m pytest tests -q"""
import asyncio
import importlib
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio import cover, llm, quality, smart  # noqa: E402


# ---------- чистая логика ----------
def test_normalize_and_review():
    s = {"title": "T", "scenes": [{"narration": "One two three four five six seven", "image_prompt": "a",
                                   "motion_prompt": "m", "chapter": "Intro"},
                                  {"narration": " ".join(["w"] * 40), "image_prompt": "b", "motion_prompt": "m"}]}
    s = smart.normalize_script(s)
    assert [x["n"] for x in s["scenes"]] == [1, 2]
    assert s["scenes"][1]["chapter"] == "Intro"
    assert any("40 слов" in w for w in s["warnings"])
    s2, changed = smart.apply_review(s, {"revised_scenes": [{"n": 2, "narration": "short now please ok",
                                                              "image_prompt": "", "motion_prompt": "",
                                                              "chapter": ""}], "revised_hook": "H"})
    assert changed == 1 and s2["scenes"][1]["narration"] == "short now please ok" and s2["hook"] == "H"
    with pytest.raises(ValueError):
        smart.normalize_script({"scenes": []})


def test_schema_check_and_parse():
    data = llm.parse_json('```json\n{"lines": ["a", "b"]}\n```')
    assert llm.check(smart.TRANSLATE_SCHEMA, data) == {"lines": ["a", "b"]}
    with pytest.raises(llm.LLMError):
        llm.check(smart.TRANSLATE_SCHEMA, {"lines": [1]})
    with pytest.raises(llm.LLMError):
        llm.check(smart.SUMMARY_SCHEMA, {"topic": "x"})


def test_claude_schemas_are_strict():
    """Структурированный вывод Claude требует: у каждого объекта все поля required и без лишних."""
    def walk(s):
        if s.get("type") == "object":
            assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
            for v in s["properties"].values():
                walk(v)
        if s.get("type") == "array":
            walk(s["items"])
    for sch in (smart.SUMMARY_SCHEMA, smart.SCRIPT_SCHEMA, smart.REVIEW_SCHEMA, smart.TRANSLATE_SCHEMA,
                smart.SEO_SCHEMA, quality.FRAMES_SCHEMA, cover.HOOKS_SCHEMA):
        walk(sch)


def test_chapters_srt_score():
    sc = [{"chapter": "A"}, {"chapter": "A"}, {"chapter": "B"}, {"chapter": "C"}, {"chapter": "D"}]
    chs = smart.chapters(sc, [8, 8, 12, 3, 20])
    assert chs[0]["time"] == "0:00" and [c["chapter"] for c in chs] == ["A", "B", "D"]
    assert smart.chapters(sc[:2], [8, 8]) == []
    srt = smart.make_srt(["Hello there, this is a test. Another sentence follows here!"], [5.0])
    assert srt.startswith("1\n00:00:00,000 --> ")
    vids = [{"views": 1000, "likes": 10, "comments": 1, "published_at": "2020-01-01T00:00:00Z",
             "channel_id": "a", "duration": "PT12M"},
            {"views": 900000, "likes": 5000, "comments": 300, "published_at": "2026-12-01T00:00:00Z",
             "channel_id": "b", "duration": "PT20M"},
            {"views": 5000000, "likes": 1, "comments": 0, "published_at": "2026-12-01T00:00:00Z",
             "channel_id": "c", "duration": "PT45S"}]
    out = smart.score_videos(vids, {"a": 100, "b": 10000, "c": 10_000_000})
    assert out[0]["channel_id"] == "b"
    assert next(v for v in out if v["channel_id"] == "c")["is_short"]


def test_providers_routing(monkeypatch):
    monkeypatch.setattr(llm, "ANTHROPIC_KEY", "x")
    monkeypatch.setattr(llm, "GEMINI_KEY", "y")
    monkeypatch.setattr(llm, "TEXT_PROVIDER", "auto")
    assert llm.providers_for("summary") == llm.providers_for("frames") == ["gemini"]
    assert llm.providers_for("script") == ["claude", "gemini"]
    monkeypatch.setattr(llm, "ANTHROPIC_KEY", "")
    assert llm.providers_for("script") == ["gemini"]


def test_ask_json_switches_provider(monkeypatch):
    monkeypatch.setattr(llm, "ANTHROPIC_KEY", "x")
    monkeypatch.setattr(llm, "GEMINI_KEY", "y")

    async def bad(*a, **k):
        raise llm.LLMError("Claude 529: overloaded")

    async def good(parts, schema):
        return {"lines": ["ok"]}, {"provider": "gemini", "model": "g", "usd": 0, "tokens": 5}
    monkeypatch.setattr(llm, "claude_json", bad)
    monkeypatch.setattr(llm, "gemini_json", good)
    data, meta = asyncio.run(llm.ask_json("translate", "p", smart.TRANSLATE_SCHEMA))
    assert data == {"lines": ["ok"]} and "claude" in meta["switched"]


# ---------- весь конвейер ----------
SUMMARY = {"topic": "Kalka", "summary": "s", "structure": [], "key_facts": [
    {"fact": "Battle of Kalka 1223", "date_or_place": "1223", "confidence": "high"}],
    "people": [], "why_it_works": [], "gaps": [], "sources_to_verify": []}


def fake_script(n):
    ch = ["Intro", "Intro", "March", "March", "Battle", "Battle", "Aftermath", "Aftermath"]
    return {"title": "Kalka", "title_ru": "Калка", "description": "d", "tags": ["kalka"], "hook": "h",
            "style_bible": "style", "fact_check": [],
            "scenes": [{"n": i, "chapter": ch[(i - 1) % 8], "narration": f"Scene {i} narration about the steppe riders.",
                        "image_prompt": f"img {i}", "motion_prompt": "slow push"} for i in range(1, n + 1)]}


def frame_keys(prompt):
    return prompt.rsplit("на каждый ключ: ", 1)[1].rstrip(".").split(", ")


async def fake_ask(task, prompt, schema, parts=None, on_switch=None):
    meta = {"provider": "claude", "model": "claude-opus-5-5", "usd": 0.01, "tokens": 100}
    if task == "summary":
        data = SUMMARY
    elif task == "script":
        data = fake_script(6)
    elif task == "review":
        data = {"score": 7, "hook_score": 6, "verdict": "Хук усилен", "issues": [
            {"scene": 1, "kind": "hook", "problem": "weak", "fix": "stronger"}],
            "fact_flags": [{"scene": 5, "claim": "1223", "verdict": "supported", "note": ""}],
            "revised_scenes": [{"n": 1, "chapter": "Intro", "narration": "A stronger opening line for the film.",
                                "image_prompt": "img 1 revised", "motion_prompt": "push"}], "revised_hook": "H2"}
    elif task == "maps":
        data = {"maps": []}
    elif task == "frames":
        data = {"frames": [{"key": k, "seen": "кадр", "problems": [], "fix": ""} for k in frame_keys(prompt)]}
    elif task == "translate":
        src = json.loads(prompt.split("ВХОД:\n", 1)[1])
        data = {"lines": [f"EN {x['now']}" if isinstance(x, dict) else f"RU {x}" for x in src]}
    elif task == "seo" and schema is cover.HOOKS_SCHEMA:
        data = {"hooks": [{"text": f"The retreat was bait {i}", "accent": "bait", "scene": 1, "why": "поворот"} for i in range(4)]}
    elif task == "seo":
        data = {"titles": ["T1", "T2"], "description": "desc", "tags": ["a"], "hashtags": ["Kalka", "history"], "pinned_comment": "q?",
                "thumbnail_text": ["X"], "chapters": [{"chapter": c, "title": c + "!"} for c in
                                                       ("Intro", "March", "Battle", "Aftermath")]}
    llm.check(schema, data)
    return data, meta


def png_bytes(color=(120, 80, 40)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 360), color).save(b, "PNG")
    return b.getvalue()


@pytest.fixture()
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("IMAGE_PRICE_USD", "0.05")
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    monkeypatch.setattr(app.llm, "ask_json", fake_ask)
    monkeypatch.setattr(app.llm, "ANTHROPIC_KEY", "x")
    monkeypatch.setattr(app.llm, "GEMINI_KEY", "y")
    monkeypatch.setattr(app, "FACT_GATE", False)   # сверку с историей проверяет test_studio_maps

    async def fake_image(prompt, ref=None):
        return png_bytes()

    async def fake_tts(text, voice, out, tries=3, hints=None):
        dur = 5.5
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=300:duration={dur:.2f}",
                        "-ar", "24000", str(out)], check=True)

    async def fake_search(query, n=25):
        return smart.score_videos([{"id": "v1", "url": "https://www.youtube.com/watch?v=v1", "title": "Kalka doc",
                                    "channel": "c", "channel_id": "c", "published": "2026-01-01",
                                    "published_at": "2026-01-01T00:00:00Z", "views": 100000, "likes": 10,
                                    "comments": 1, "duration": "PT15M", "thumb": ""}], {"c": 1000})
    monkeypatch.setattr(app, "make_image", fake_image)
    monkeypatch.setattr(app, "tts", fake_tts)
    monkeypatch.setattr(app, "yt_search", fake_search)
    from fastapi.testclient import TestClient
    with TestClient(app.app) as c:
        yield app, c, tmp_path


def test_full_pipeline(studio):
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Калка", "query": "Battle of Kalka"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/pick", json={"url": "https://evil.example/x"}).status_code == 400
    assert c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"}).status_code == 200
    assert c.post(f"/api/projects/{pid}/summary").status_code == 200
    assert c.post(f"/api/projects/{pid}/script", json={"minutes": 2}).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["status"]["script"]["state"] == "done", p["status"]["script"]
    assert p["review"]["score"] == 7 and p["review"]["changed"] == 1
    assert p["script"]["scenes"][0]["narration"].startswith("A stronger") and p["script_draft"]

    assert c.post(f"/api/projects/{pid}/images").status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert len(p["images"]) == 6 and p["status"]["images"]["state"] == "done"
    assert c.post(f"/api/projects/{pid}/voice", json={"langs": ["en", "ru"]}).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["status"]["voice"]["state"] == "done", p["status"]["voice"]
    assert p["narration"]["ru"][0].startswith("RU ")

    wav = tmp / "bed.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=110:duration=4", str(wav)], check=True)
    with wav.open("rb") as f:
        assert c.post(f"/api/projects/{pid}/music", files={"file": ("bed.wav", f, "audio/wav")}).status_code == 200
    assert c.put(f"/api/projects/{pid}/music", json={"volume": 0.3, "enabled": True}).status_code == 200

    assert c.post(f"/api/projects/{pid}/montage", json={"langs": ["en", "ru"]}).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["status"]["montage"]["state"] == "done", p["status"]["montage"]
    assert p["outputs"] == ["video_en.mp4", "video_ru.mp4"]
    vid = tmp / "projects" / pid / "output" / "video_en.mp4"
    assert app.ffprobe_dur(vid) > 6
    streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width",
                              "-of", "json", str(vid)], capture_output=True, text=True).stdout
    assert '"width": 1920' in streams and "audio" in streams
    assert len(p["chapters"]["en"]) >= 3

    assert c.post(f"/api/projects/{pid}/seo/en").status_code == 200
    txt = (tmp / "projects" / pid / "output" / "seo_en.txt").read_text()
    assert "0:00 Intro!" in txt and "T1" in txt
    z = c.get(f"/api/projects/{pid}/capcut/en")
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "seo_en.txt" in names and "music.wav" in names and "subtitles_en.srt" in names
    assert c.get(f"/api/projects/{pid}/capcut/..%2F..").status_code in (400, 404)

    # правка сценария: устаревают ровно кадр и озвучка изменённой сцены
    s = p["script"]
    s["scenes"][2]["narration"] = "Totally new line for scene three of the film."
    s["scenes"][2]["image_prompt"] = "new image"
    assert c.put(f"/api/projects/{pid}/script", json={"script": s}).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["stale_images"] == [3] and p["stale_voice"]["en"] == [3] and p["stale_voice"]["ru"] == [3]
    c.post(f"/api/projects/{pid}/montage", json={"langs": ["en"]})
    assert "устарела" in c.get(f"/api/projects/{pid}").json()["status"]["montage"]["msg"]
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["en"]})
    assert "новых реплик: 1" in "\n".join(c.get(f"/api/projects/{pid}").json()["log"])
    c.post(f"/api/projects/{pid}/images")
    assert c.get(f"/api/projects/{pid}").json()["stale_images"] == []

    p = c.get(f"/api/projects/{pid}").json()
    assert p["spent_usd"] > 0.3  # 7 кадров по $0.05 + вызовы моделей
    assert c.get("/healthz").json()["version"] == "5.18.0"
    cfg = c.get("/api/config").json()
    assert cfg["keys"]["claude"] and cfg["labels"]["script"].startswith("Claude")


def test_import_script(studio, monkeypatch):
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    pid = c.post("/api/projects", json={"name": "Импорт", "query": "chess"}).json()["id"]
    url = f"/api/projects/{pid}/script/import"
    assert c.post(url, json={"script": {"scenes": []}}).status_code == 400
    s = fake_script(4)
    for sc in s["scenes"]:
        sc["narration_ru"], sc["narration_kk"] = f"Моя реплика {sc['n']}", f"Менің сөзім {sc['n']}"
    r = c.post(url, json={"script": s}).json()
    assert r["scenes"] == 4 and r["translations"] == {"ru": 4, "kk": 4}
    p = c.get(f"/api/projects/{pid}").json()
    assert p["status"]["script"]["state"] == p["status"]["summary"]["state"] == "done"
    assert "narration_ru" not in p["script"]["scenes"][0]

    async def no_model(*a, **k):
        raise AssertionError("модель не должна вызываться")
    monkeypatch.setattr(app.llm, "ask_json", no_model)
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["ru", "kk"]})
    p = c.get(f"/api/projects/{pid}").json()
    assert p["status"]["voice"]["state"] == "done", p["status"]["voice"]
    assert p["narration"]["ru"][2] == "Моя реплика 3" and p["narration"]["kk"][0] == "Менің сөзім 1"
    c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "langs": ["ru"], "paid": False, "maps": False})
    assert "разрешите" in c.get(f"/api/projects/{pid}").json()["autopilot"]["msg"]
    assert c.post(url, json={"script": fake_script(2)}).status_code == 200
    assert len(c.get(f"/api/projects/{pid}").json()["script_draft"]["scenes"]) == 4


def test_autopilot_and_budget(studio):
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Авто", "query": "Kalka"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "langs": ["en"], "paid": False}).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["autopilot"]["state"] == "waiting" and "разрешите" in p["autopilot"]["msg"]
    assert p["video"]["url"].endswith("v1") and p["script"]
    c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "langs": ["en"], "paid": True, "max_usd": 0.1})
    assert "бюджет" in c.get(f"/api/projects/{pid}").json()["autopilot"]["msg"]
    c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "langs": ["en"], "paid": True, "max_usd": 5})
    p = c.get(f"/api/projects/{pid}").json()
    assert p["autopilot"]["state"] == "done", p["autopilot"]
    assert p["outputs"] == ["video_en.mp4"] and p["has_thumb"] and p["seo"]["en"]


def test_restart_recovery(tmp_path, monkeypatch):
    d = tmp_path / "projects" / "abcdef12"
    d.mkdir(parents=True)
    (d / "project.json").write_text(json.dumps({"id": "abcdef12", "name": "x", "query": "q", "status": {
        "voice": {"state": "running", "msg": "Озвучка"}}, "autopilot": {"state": "running", "msg": "x"}}))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    sys.modules.pop("app", None)
    importlib.import_module("app")
    p = json.loads((d / "project.json").read_text())
    assert p["status"]["voice"]["state"] == "error" and p["autopilot"]["state"] == "error"
