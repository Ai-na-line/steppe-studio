"""Очередь клипов: порядок, одна сцена одному аккаунту, отказы, лимиты, счёт клипов. Сеть не нужна."""
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio import clipq  # noqa: E402

A, B = "aaaaaaaa", "bbbbbbbb"


def card(n, score=0):
    return {"key": f"{n:03d}", "n": n, "score": score, "why": "", "prompt": "p"}


def film(pid, scores, ready=True, have=()):
    return {"id": pid, "name": pid[0], "ready": ready, "total": len(scores) + len(have), "have": list(have),
            "scenes": [card(n, s) for n, s in scores.items()]}


def names(v):
    return [(c["project"][0], c["n"]) for c in v["line"]]


@pytest.fixture
def q(tmp_path):
    return clipq.ClipQueue(tmp_path)


def test_action_of_all_films_goes_before_calm(q):
    v = q.view([film(A, {1: 8, 2: 0, 3: 3}), film(B, {1: 9, 2: 0}), film("cccccccc", {1: 9}, ready=False)])
    assert names(v) == [("a", 1), ("a", 3), ("b", 1), ("a", 2), ("b", 2)]
    assert [f["on"] for f in v["films"]] == [True, True, False] and v["left"] == 5


def test_reading_changes_nothing(q):
    q.view([film(A, {1: 1})])
    assert not q.file.exists()


def test_one_scene_for_one_account(q):
    fs = [film(A, {1: 8, 2: 5})]
    assert q.take(fs, "one")["scene"]["n"] == 1
    assert q.take(fs, "one")["scene"]["n"] == 1                 # не закончил: та же сцена
    assert q.take(fs, "two")["scene"]["n"] == 2
    assert q.take(fs, "three") == {"scene": None, "why": "empty"}
    assert [c["by"] for c in q.view(fs)["line"]] == ["one", "two"]


def test_lost_worker_returns_scene(q, monkeypatch):
    fs = [film(A, {1: 8})]
    q.take(fs, "one")
    monkeypatch.setattr(clipq, "LEASE", -1)
    q.mark(A, "001", "free")
    q.take(fs, "one")                                           # срок уже вышел
    assert q.take(fs, "two")["scene"]["n"] == 1


def test_done_clip_is_counted_once(q):
    q.take([film(A, {1: 8, 2: 1})], "one")
    done = [film(A, {2: 1}, have=["001"])]
    for _ in range(3):
        v = q.view(done)
    assert v["today"] == 1 and v["accounts"][0]["today"] == 1 and names(v) == [("a", 2)] and v["pace"] == 1
    assert json.loads(q.file.read_text("utf-8"))["marks"] == {}


def test_refused_twice_leaves_and_can_return(q):
    fs = [film(A, {1: 8, 2: 0})]
    q.take(fs, "one")
    q.mark(A, "001", "refused", "крупно  монах")
    v = q.view(fs)
    assert names(v) == [("a", 2), ("a", 1)] and v["line"][1]["tries"] == 1 and v["line"][1]["by"] == ""   # вторая попытка в самом конце
    q.mark(A, "001", "refused")
    v = q.view(fs)
    assert names(v) == [("a", 2)] and v["films"][0]["bad"] == [{"key": "001", "n": 1, "why": "Gemini отказал: крупно монах"}]
    q.mark(A, "001", "back")
    assert names(q.view(fs)) == [("a", 1), ("a", 2)]


def test_errors_are_not_refusals(q):
    fs = [film(A, {1: 8})]
    for i in range(clipq.ERRORS):
        assert len(q.view(fs)["line"]) == 1, i
        q.mark(A, "001", "error")
    assert q.view(fs)["line"] == []
    q.mark(A, "001", "back")
    q.mark(A, "001", "skip")
    assert q.view(fs)["films"][0]["bad"][0]["why"] == "пропущена"


def test_limit_and_stop(q):
    fs = [film(A, {1: 8})]
    back = time.time() + 100
    q.account("one", back)
    assert q.take(fs, "one") == {"scene": None, "why": "limit", "back": back}
    q.account("two", stop="нужно принять условия")
    assert q.take(fs, "two")["why"] == "stop"
    q.account("one", time.time() - 1)                           # лимит уже вернулся
    assert q.view(fs)["accounts"][0]["back"] == 0 and q.take(fs, "one")["scene"]["n"] == 1


def test_film_switch_and_deleted_film(q):
    fs = [film(A, {1: 8}), film(B, {1: 1}, ready=False)]
    q.film(A, False)
    q.film(B, True)
    q.mark(A, "001", "refused")
    assert names(q.view(fs)) == [("b", 1)]
    q.view(fs[1:])
    d = json.loads(q.file.read_text("utf-8"))
    assert d["marks"] == {} and list(d["projects"]) == [B]


def test_broken_file_does_not_stop_the_studio(q):
    q.file.write_text("{", "utf-8")
    assert names(q.view([film(A, {1: 8})])) == [("a", 1)] and q.file.with_suffix(".bad").exists()


def test_api(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from test_studio_v4 import fake_script
    from fastapi.testclient import TestClient
    import importlib
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    sys.modules.pop("app", None)
    app = importlib.import_module("app")
    try:
        with TestClient(app.app) as c:
            pid = c.post("/api/projects", json={"name": "Очередь", "query": "q"}).json()["id"]
            assert c.get("/api/clip-queue").json()["films"] == []                   # сценария нет — ролика в очереди нет
            assert c.post(f"/api/projects/{pid}/script/import", json={"script": fake_script(3)}).status_code == 200
            box = app.DATA / pid / "images"
            box.mkdir(exist_ok=True)
            for n in (1, 2, 3):
                (box / f"{n:03d}.png").write_bytes(b"x")
            assert c.get("/api/clip-queue").json()["films"][0]["on"] is False       # не утверждён
            app.mutate(pid, lambda p: p.update(approved={"script": app.approval_fp(p, "script")}))
            app.mutate(pid, lambda p: p["script"]["scenes"][1].update(map={"kind": "quote", "share": .55}))
            app.mutate(pid, lambda p: p.update(approved={"script": app.approval_fp(p, "script")}))
            q = c.get("/api/clip-queue").json()
            assert sorted(x["n"] for x in q["line"]) == [1, 3]                      # сцена с цитатой не нужна
            got = c.post("/api/clip-queue/take", json={"account": "я"}).json()["scene"]
            assert got["image"].endswith(f"{got['key']}.png") and got["prompt"]
            assert c.post(f"/api/clip-queue/{pid}/{got['key']}", json={"what": "error", "note": "сбой"}).status_code == 200
            assert c.post(f"/api/clip-queue/{pid}/099", json={"what": "error"}).status_code == 404
            assert c.post(f"/api/clip-queue/{pid}/001", json={"what": "delete"}).status_code == 422
            assert c.put(f"/api/clip-queue/{pid}", json={"on": False}).status_code == 200
            assert c.get("/api/clip-queue").json()["line"] == []
            assert c.put("/api/clip-queue/00000000", json={"on": True}).status_code == 404
            monkeypatch.setattr(app, "ADMIN_PASS", "p")
            assert c.get("/api/clip-queue").status_code == 401                      # пароль нужен и здесь
    finally:
        sys.modules.pop("app", None)
