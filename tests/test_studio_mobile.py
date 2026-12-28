"""Мобильная программа: вход, утверждение сценария и кадров, лёгкие копии кадров."""
import io
import json
import time

from PIL import Image

from studio import mobile
from tests.test_studio_v4 import studio  # noqa: F401

APP = {"X-Studio-App": "1"}


def locked(app, monkeypatch, tmp):
    monkeypatch.setattr(app, "ADMIN_PASS", "тайна")
    monkeypatch.setattr(app, "MOBILE", mobile.Sessions(tmp, "admin", "тайна"))


def test_login(studio, monkeypatch):
    app, c, tmp = studio
    locked(app, monkeypatch, tmp)
    for f in ("", "app.js", "app.css", "sw.js", "manifest.json", "icon-512.png"):
        assert c.get("/m/" + f).status_code == 200, f
    assert c.get("/m", follow_redirects=False).status_code in (307, 401)
    for path in ("/", "/api/projects", "/api/config", "/files/x", "/m/../api/projects", "/m/%2e%2e/app.py"):
        assert c.get(path).status_code in (401, 404), path
    assert "www-authenticate" in c.get("/api/projects").headers
    r = c.get("/api/projects", headers=APP)
    assert r.status_code == 401 and "www-authenticate" not in r.headers
    assert c.post("/api/mobile/login", json={"user": "admin", "password": "нет"}).status_code == 401
    r = c.post("/api/mobile/login", json={"user": "admin", "password": "тайна"})
    cookie = r.headers["set-cookie"].lower()
    assert r.status_code == 200 and "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    assert c.get("/api/projects").status_code == 200
    r = c.post("/api/mobile/login", json={"user": "admin", "password": "тайна"}, headers={"x-forwarded-proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()
    c.cookies.clear()
    assert c.get("/api/projects").status_code == 401
    assert c.get("/api/projects", auth=("admin", "x")).status_code == 401


def test_session_token(tmp_path):
    s = mobile.Sessions(tmp_path, "admin", "a")
    t = s.issue()
    assert s.valid(t) and mobile.Sessions(tmp_path, "admin", "a").valid(t)      # переживает перезапуск
    assert not mobile.Sessions(tmp_path, "admin", "b").valid(t)                 # смена пароля отключает
    old = str(int(time.time()) - 5)
    for bad in (None, "", ".", "x.y", "1.é", "²." + "0" * 64, t + "0", str(int(t.split(".")[0]) + 9) + "." + t.split(".")[1], f"{old}.{s._sign(old)}"):
        assert not s.valid(bad), bad


def test_autopilot_waits_for_approval(studio):
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Калка", "query": "Kalka"}).json()["id"]
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    body = {"minutes": 2, "langs": ["en"], "paid": True, "max_usd": 50, "approve": True, "maps": False}
    assert c.post(f"/api/projects/{pid}/approve", json={"what": "script"}).status_code == 400
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = get()
    assert p["autopilot"]["state"] == "waiting" and p["autopilot"]["need"] == "script" and not p["images"]
    assert p["auto"]["approve"] and p["approval"] == {"script": False, "images": False}
    assert c.post(f"/api/projects/{pid}/approve", json={"what": "images"}).status_code == 400
    assert c.post(f"/api/projects/{pid}/approve", json={"what": "видео"}).status_code == 422
    c.post(f"/api/projects/{pid}/approve", json={"what": "script"})
    assert get()["approval"]["script"]
    # правка текста снимает утверждение
    s = p["script"]
    s["scenes"][0]["narration"] += " And the steppe remembered."
    assert c.put(f"/api/projects/{pid}/script", json={"script": s}).status_code == 200
    assert not get()["approval"]["script"]
    c.post(f"/api/projects/{pid}/approve", json={"what": "script"})
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = get()
    assert p["autopilot"]["need"] == "images" and p["images"] and not p["audio_langs"], p["autopilot"]
    c.post(f"/api/projects/{pid}/approve", json={"what": "images"})
    assert get()["approval"]["images"]

    name = p["images"][0]
    r = c.get(f"/api/projects/{pid}/preview/{name}")
    assert r.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(r.content)).width <= mobile.WIDTH
    src = tmp / "projects" / pid / "images" / name
    Image.new("RGB", (1600, 900), "red").save(src)      # кадр перерисовали: копия новая, утверждение снято
    im = Image.open(io.BytesIO(c.get(f"/api/projects/{pid}/preview/{name}").content))
    assert im.size == (800, 450) and im.getpixel((5, 5))[0] > 200
    assert not get()["approval"]["images"]
    for bad in ("project.json", "..%2fproject.json", "999.png"):
        assert c.get(f"/api/projects/{pid}/preview/{bad}").status_code == 404
    app.ACTIVE.add((pid, "voice"))
    assert c.post(f"/api/projects/{pid}/approve", json={"what": "images"}).status_code == 409
    app.ACTIVE.clear()


def test_stop(studio, monkeypatch):
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Калка", "query": "Kalka"}).json()["id"]
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    body = {"minutes": 2, "langs": ["en"], "paid": True, "max_usd": 50, "maps": False}
    assert c.post(f"/api/projects/{pid}/autopilot/stop").status_code == 409
    draw, n = app.make_image, [0]

    async def slow(prompt, ref=None):
        n[0] += 1
        if n[0] == 2:       # человек нажал «Остановить», пока рисуется второй кадр
            assert app.stop_autopilot(pid) == {"ok": True}
            assert app.get_project(pid)["stopping"]
        return await draw(prompt, ref)
    monkeypatch.setattr(app, "make_image", slow)
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = get()
    assert p["autopilot"]["state"] == "stopped" and len(p["images"]) == n[0] == 2     # начатый кадр сохранён, новых нет
    assert not p["audio_langs"] and not p["stopping"] and not p["running"] and not app.STOP
    assert app.push.autopilot_note(p) is None
    monkeypatch.setattr(app, "run_voice", lambda *a: (_ for _ in ()).throw(RuntimeError("дальше не нужно")))
    c.post(f"/api/projects/{pid}/autopilot", json=body)     # продолжает с того же места
    p = get()
    assert len(p["images"]) == len(p["script"]["scenes"]) == n[0] and "дальше не нужно" in p["autopilot"]["msg"]


def test_own_clip_from_phone(studio, tmp_path):
    import subprocess
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Калка", "query": "Kalka"}).json()["id"]
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://youtu.be/abc", "title": "x"})
    c.post(f"/api/projects/{pid}/summary")
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False})
    assert "Single continuous shot" in c.get(f"/api/projects/{pid}/shots/001/prompt").json()["prompt"]
    assert c.get(f"/api/projects/{pid}/shots/999/prompt").status_code == 404
    clip = tmp_path / "a.mov"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:d=1", str(clip)], check=True)
    r = c.post(f"/api/projects/{pid}/media", files={"files": ("scene-001.mov", clip.read_bytes(), "video/quicktime")})
    assert r.json() == {"placed": [{"file": "scene-001.mov", "key": "001"}], "skipped": []}
    p = c.get(f"/api/projects/{pid}").json()
    assert p["clips"] == ["001.mov"] and p["file_v"]["clips/001.mov"] > 0


def test_manifest():
    from pathlib import Path
    d = Path(__file__).parent.parent / "mobile"
    m = json.loads((d / "manifest.json").read_text("utf-8"))
    for i in m["icons"]:
        assert "x".join(map(str, Image.open(d / i["src"]).size)) == i["sizes"]
