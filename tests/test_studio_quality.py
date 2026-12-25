"""Контроль кадров: проверка, перерисовка брака, принятие вручную. Модели подменены."""
import pytest

from tests.test_studio_v4 import fake_ask, frame_keys, png_bytes, studio  # noqa: F401

BAD = {"kind": "history", "severe": True, "what": "противовес у машины"}
SMALL = {"kind": "style", "severe": False, "what": "чуть теплее цвет"}


@pytest.fixture()
def film(studio, monkeypatch):  # noqa: F811
    """Проект со сценарием; brak — ответы контролёра, drawn — промпты художника."""
    app, c, tmp = studio
    brak, drawn, asked = {}, [], []

    async def ask(task, prompt, schema, parts=None, on_switch=None):
        if task != "frames":
            return await fake_ask(task, prompt, schema, parts, on_switch)
        keys = frame_keys(prompt)
        assert len(parts) == 2 * len(keys) and parts[1]["inline_data"]["mime_type"] == "image/jpeg"
        asked.extend(keys)
        rows = [{"key": k, "seen": "x", "problems": brak[k].pop(0) if brak.get(k) else [], "fix": "ropes, no counterweight"} for k in keys]
        return {"frames": rows + [{"key": "999", "seen": "", "problems": [BAD], "fix": ""}]}, {"provider": "gemini", "model": "g", "usd": 0, "tokens": 1}

    async def draw(prompt, ref=None):
        drawn.append(prompt)
        return png_bytes((len(drawn) * 7 % 255, 80, 40)) + b"\0" * len(drawn)
    monkeypatch.setattr(app.llm, "ask_json", ask)
    monkeypatch.setattr(app, "make_image", draw)
    pid = c.post("/api/projects", json={"name": "Ф", "query": "Kalka"}).json()["id"]
    auto = lambda: (c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "langs": ["en"], "paid": True}),  # noqa: E731
                    c.get(f"/api/projects/{pid}").json())[1]
    return app, c, tmp, pid, brak, drawn, asked, auto


def test_autopilot_redraws_bad_frame(film):
    app, c, tmp, pid, brak, drawn, asked, auto = film
    brak.update({"002": [[BAD]], "003": [[SMALL]]})
    p = auto()
    assert p["autopilot"]["state"] == "done", p["autopilot"]
    fixes = [x for x in drawn if "rejected" in x]
    assert len(fixes) == 1 and "img 2" in fixes[0] and "ropes, no counterweight" in fixes[0]
    assert len(p["frames"]) == 6 and not p["frames"]["002"]["bad"] and p["frames"]["002"]["tries"] == 1
    assert p["frames"]["003"]["problems"] and not p["frames"]["003"]["bad"]
    assert len(list((tmp / "projects" / pid / "archive" / "images").glob("002_*.png"))) == 1
    assert asked.count("002") == 2 and asked.count("001") == 1        # хорошие кадры второй раз не смотрим


def test_autopilot_stops_after_two_tries_and_accept(film):
    app, c, tmp, pid, brak, drawn, asked, auto = film
    brak["002"] = [[BAD]] * 9
    p = auto()
    assert p["autopilot"]["state"] == "waiting" and "002" in p["autopilot"]["msg"] and not p["outputs"]
    assert sum("rejected" in x for x in drawn) == app.FRAME_TRIES
    assert c.post(f"/api/projects/{pid}/frames/009/accept").status_code == 404
    assert c.post(f"/api/projects/{pid}/frames/002/accept").status_code == 200
    assert auto()["autopilot"]["state"] == "done"
    assert c.post(f"/api/projects/{pid}/frames/fix").status_code == 400
    # кадр перерисовали вручную: прежние проверка и «принято» больше не действуют
    c.post(f"/api/projects/{pid}/shots/002/image")
    assert "002" not in c.get(f"/api/projects/{pid}").json()["frames"]


def test_failed_redraw_keeps_old_frame_and_says_why(film, monkeypatch):
    app, c, tmp, pid, brak, drawn, asked, auto = film
    brak["002"] = [[BAD]] * 9
    auto()
    f = tmp / "projects" / pid / "images" / "002.png"
    before = f.read_bytes()

    async def refuse(prompt, ref=None):
        raise RuntimeError("safety system")
    monkeypatch.setattr(app, "make_image", refuse)
    c.post(f"/api/projects/{pid}/frames/fix")
    p = c.get(f"/api/projects/{pid}").json()
    assert f.read_bytes() == before and p["status"]["images"]["state"] == "error" and "safety" in p["status"]["images"]["msg"]


def test_no_check_no_montage(film, monkeypatch):
    """Gemini не ответил: автопилот не собирает видео из непроверенных кадров."""
    app, c, tmp, pid, brak, drawn, asked, auto = film
    ok = app.llm.ask_json

    async def down(task, *a, **k):
        if task == "frames":
            raise app.llm.LLMError("перегружен")
        return await ok(task, *a, **k)
    monkeypatch.setattr(app.llm, "ask_json", down)
    p = auto()
    assert p["autopilot"]["state"] == "error" and "перегружен" in p["status"]["images"]["msg"] and not p["outputs"]


def test_mechanics_error_is_a_known_kind():
    from studio import llm, quality
    row = {"key": "005_3", "seen": "x", "fix": "crew on the target side",
           "problems": [{"kind": "logic", "severe": True, "what": "тянут не с той стороны"}]}
    data = llm.check(quality.FRAMES_SCHEMA, {"frames": [row]})
    assert quality.read(data, ["005_3"])["005_3"]["bad"]
    assert "- logic:" in quality.ask_text({}, {}, ["005_3"], "x")
