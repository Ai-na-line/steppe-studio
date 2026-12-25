"""Помощники: просьба о доступе, ключ, добавление клипа без замены готового."""
import subprocess

from tests.test_studio_v4 import studio  # noqa: F401


def pair(c, allow=True):
    a = c.post("/api/helper/ask", json={"name": "Раскладчик"}).json()
    assert c.post("/api/helper/claim", json={"secret": a["secret"]}).json() == {"state": "wait"}
    q = c.get("/api/helpers", auth=("admin", "pw")).json()["asks"][0]
    assert q["code"] == a["code"] and "secret" not in q
    assert c.post(f"/api/helpers/{q['id']}", json={"allow": allow}, auth=("admin", "pw")).status_code == 200
    return c.post("/api/helper/claim", json={"secret": a["secret"]}).json(), a["secret"]


def test_helper_access_and_clip(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "ADMIN_PASS", "pw")
    me = {"auth": ("admin", "pw")}
    pid = c.post("/api/projects", json={"name": "2121", "query": "q"}, **me).json()["id"]
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"}, **me)
    c.post(f"/api/projects/{pid}/summary", **me)
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False}, **me)

    # сам себе помощник доступ не выдаст, отказ ключа не даёт
    assert c.get("/api/helpers").status_code == c.post("/api/helpers/x", json={"allow": True}).status_code == 401
    assert c.get("/api/helper/projects").status_code == 401
    assert pair(c, allow=False)[0] == {"state": "no"}
    got, secret = pair(c)
    k = {"X-Helper-Key": got["key"]}
    assert c.post("/api/helper/claim", json={"secret": secret}).json() == {"state": "gone"}      # ключ выдан один раз
    assert got["key"] not in (tmp / "helpers.json").read_text("utf-8")
    assert c.get("/api/helper/projects", headers=k).json() == [{"id": pid, "name": "2121"}]
    assert c.get(f"/api/projects/{pid}", headers=k).status_code == 401                            # остальное закрыто

    clip = tmp / "c.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=1", "-pix_fmt", "yuv420p", str(clip)], check=True)
    data, url = clip.read_bytes(), f"/api/helper/projects/{pid}/clips/"
    put = lambda name, body=data, h=k: c.put(url + name, content=body, headers=h)  # noqa: E731
    assert put("scene-002.mp4", h={}).status_code == 401
    assert put("scene-099.mp4").status_code == put("x.mp4").status_code == 404
    assert put("scene-002.png").status_code == put("scene-002.mp4", b"broken").status_code == 400
    app.ACTIVE.add((pid, "montage"))
    assert put("scene-002.mp4").status_code == 409
    app.ACTIVE.clear()
    assert put("scene-002.mp4").json() == {"placed": True, "key": "002"}
    f = tmp / "projects" / pid / "clips" / "002.mp4"
    assert f.read_bytes() == data and not put("scene-002.mp4", data + b"1").json()["placed"] and f.read_bytes() == data
    assert [x.name for x in f.parent.iterdir()] == ["002.mp4"]
    assert "прислал помощник" in "\n".join(c.get(f"/api/projects/{pid}", **me).json()["log"])

    hid = c.get("/api/helpers", **me).json()["helpers"][0]["id"]
    assert c.delete(f"/api/helpers/{hid}", **me).status_code == 200
    assert put("scene-003.mp4").status_code == 401


def test_too_many_asks(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app.helpers, "_asks", {})
    codes = [c.post("/api/helper/ask", json={"name": "x"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
