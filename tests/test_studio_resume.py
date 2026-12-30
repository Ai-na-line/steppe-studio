"""Студия продолжает работу сама: сбой, перезапуск, почта сценариев, запасной художник."""
import asyncio
import importlib
import json
import sys
import time

from test_studio_v4 import fake_script, png_bytes, studio  # noqa: F401


def wait(c, pid, ok, sec=60):
    end = time.time() + sec
    while time.time() < end:
        p = c.get(f"/api/projects/{pid}").json()
        if ok(p):
            return p
        time.sleep(0.2)
    raise AssertionError(p["autopilot"], p["status"])


def film(c):
    pid = c.post("/api/projects", json={"name": "Сбой", "query": "q"}).json()["id"]
    s = fake_script(2)
    for sc in s["scenes"]:
        sc["narration_ru"] = "Моя реплика"
    assert c.post(f"/api/projects/{pid}/script/import", json={"script": s}).status_code == 200
    return pid


BODY = {"minutes": 2, "langs": ["ru"], "paid": True, "maps": False, "thumbnail": False, "seo": False}


def test_autopilot_continues_after_failure(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    pid, good, notes = film(c), app.tts, []
    monkeypatch.setattr(app, "notify", lambda note, tag: notes.append(note))

    async def broken(*a, **k):
        raise RuntimeError("нет сети")
    monkeypatch.setattr(app, "tts", broken)
    c.post(f"/api/projects/{pid}/autopilot", json=BODY)
    p = c.get(f"/api/projects/{pid}").json()
    assert p["autopilot"]["state"] == "error" and p["autopilot"]["retry_at"] > time.time() and notes == [None]
    spent = p["spent_usd"]
    c.portal.call(app.resume_work)                          # время ещё не пришло
    assert c.get(f"/api/projects/{pid}").json()["autopilot"]["state"] == "error"
    monkeypatch.setattr(app, "tts", good)
    app.mutate(pid, lambda p: p["autopilot"].update(retry_at=1))
    c.portal.call(app.resume_work)
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "done")
    assert p["outputs"] == ["video_ru.mp4"] and p["spent_usd"] == spent     # кадры не перерисованы


def test_tries_end_and_stop(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    pid = film(c)
    app.mutate(pid, lambda p: p.update(auto=BODY, autopilot={"state": "error", "msg": "x"}, auto_tries=0))
    for n in range(len(app.RETRY_MIN)):
        app.mutate(pid, lambda p: (p.update(autopilot={"state": "error", "msg": "x"}), app.plan_retry(p)))
        assert app.load(pid)["autopilot"]["retry_at"]
    assert c.post(f"/api/projects/{pid}/autopilot/stop").status_code == 200
    assert c.get(f"/api/projects/{pid}").json()["autopilot"]["state"] == "stopped"
    app.mutate(pid, lambda p: (p.update(autopilot={"state": "error", "msg": "x"}), app.plan_retry(p)))
    p = app.load(pid)
    assert "retry_at" not in p["autopilot"] and app.push.autopilot_note(p)      # попытки кончились: телефон узнает


def test_restart_plans_retry(tmp_path, monkeypatch):
    d = tmp_path / "projects" / "abcdef12"
    d.mkdir(parents=True)
    (d / "project.json").write_text(json.dumps({"id": "abcdef12", "name": "x", "query": "q", "auto": BODY,
        "status": {"montage": {"state": "running", "msg": ""}}, "autopilot": {"state": "running", "msg": "x"}}))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    sys.modules.pop("app", None)
    importlib.import_module("app")
    a = json.loads((d / "project.json").read_text())["autopilot"]
    assert a["state"] == "error" and a["retry_at"] <= time.time()


def test_manual_montage_resumes(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    pid = film(c)
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["ru"]})
    assert "job" not in app.load(pid)
    app.mutate(pid, lambda p: p.update(job={"stage": "voice", "args": [["en"]], "n": 1}))
    c.portal.call(app.resume_work)
    p = wait(c, pid, lambda p: "en" in p["audio_langs"] and not p["running"])
    assert p["status"]["voice"]["state"] == "done" and "job" not in app.load(pid)
    app.mutate(pid, lambda p: p.update(job={"stage": "montage", "args": [["ru"]], "n": 4}))
    c.portal.call(app.resume_work)
    assert "три раза" in app.load(pid)["status"]["montage"]["msg"]


def test_script_mail(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    s = fake_script(2)
    for sc in s["scenes"]:
        sc["narration_kk"] = "Менің сөзім"
    files = {"a.json": ("1", s, ""), "bad.json": ("2", {"scenes": []}, "")}

    async def fresh(seen):
        return [(n, *v) for n, v in files.items() if seen.get(n) != v[0]]
    monkeypatch.setattr(app.mail, "fresh", fresh)
    c.portal.call(app.take_scripts)
    ps = c.get("/api/projects").json()
    assert len(ps) == 1
    p = wait(c, ps[0]["id"], lambda p: p["autopilot"]["state"] == "waiting")
    assert p["autopilot"]["need"] == "script" and p["auto"]["langs"] == ["en"] and not p["look"]["subs"] and not p["auto"]["paid"] and not p["images"]
    c.portal.call(app.take_scripts)
    assert len(c.get("/api/projects").json()) == 1
    files["a.json"] = ("3", {**fake_script(3), "title": "new"}, "")
    c.portal.call(app.take_scripts)
    assert len(c.get("/api/projects").json()) == 1 and len(app.load(p["id"])["script"]["scenes"]) == 3


def test_hermes_replaces_gemini_for_free(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    monkeypatch.setattr(app, "HERMES_API_KEY", "k")
    monkeypatch.setattr(app, "IMAGE_PROVIDER", "nano_banana")

    async def bad(*a):
        raise RuntimeError("503")

    async def good(prompt):
        return png_bytes()
    monkeypatch.setattr(app, "nano_banana", bad)
    monkeypatch.setattr(app, "hermes_image", good)
    seen = []
    monkeypatch.setattr(app, "add_cost", lambda *a: seen.append(a))

    async def go():
        assert await app.make_image("x")
        app.add_image_cost("p", "кадр")
    asyncio.run(go())
    assert seen[0][2] == "hermes" and seen[0][4] == 0


def test_bare_list_and_maps_do_not_stop(studio, monkeypatch):  # noqa: F811
    from studio import llm, maps
    assert llm.unwrap(maps.MAP_SCHEMA, []) == {"maps": []}
    assert llm.unwrap(maps.MAP_SCHEMA, [{"maps": []}]) == {"maps": []}
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    pid = film(c)

    async def broken(pid, force=False):
        app.set_status(pid, "script", "error", "$: ожидался object")
    monkeypatch.setattr(app, "run_maps", broken)
    c.post(f"/api/projects/{pid}/autopilot", json={**BODY, "maps": True})
    p = c.get(f"/api/projects/{pid}").json()
    assert p["autopilot"]["state"] == "done" and p["outputs"], p["autopilot"]


def test_stop_interrupts_montage_and_survives_restart(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    pid = film(c)
    c.post(f"/api/projects/{pid}/autopilot", json=BODY)
    wait(c, pid, lambda p: p["autopilot"]["state"] == "done")
    (tmp / "projects" / pid / "output" / "video_ru.mp4").unlink()
    app.STOP.add(pid)
    app.run_montage(pid, ["ru"])
    app.STOP.discard(pid)
    p = c.get(f"/api/projects/{pid}").json()
    assert p["outputs"] == [] and p["status"]["montage"]["state"] == "error" and p["status"]["montage"]["msg"] == "остановлено вами"
    app.mutate(pid, lambda p: p.update(autopilot={"state": "running", "msg": "монтаж", "stop": True}))
    app._recover_after_restart()
    a = c.get(f"/api/projects/{pid}").json()["autopilot"]
    assert a["state"] == "stopped" and not a.get("retry_at") and "stop" not in a
