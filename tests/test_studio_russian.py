"""Сценарий на русском: читаем, правим и утверждаем по-русски, диктору идёт английский."""
import json

import pytest

from studio import llm, smart
from tests.test_studio_resume import wait
from tests.test_studio_v4 import fake_script, studio  # noqa: F401


@pytest.fixture()
def mail(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    s = fake_script(3)
    for sc in s["scenes"]:
        sc["narration_ru"], sc["chapter_ru"] = f"Сцена {sc['n']} по-русски", "Глава"
    files = {"a.json": ("1", s, "")}

    async def fresh(seen):
        return [(n, *v) for n, v in files.items() if seen.get(n) != v[0]]
    monkeypatch.setattr(app.mail, "fresh", fresh)
    c.portal.call(app.take_scripts)
    pid = c.get("/api/projects").json()[0]["id"]
    return app, c, files, wait(c, pid, lambda p: p["autopilot"]["state"] == "waiting" and not p["running"])


def test_edit_in_russian_then_approve(mail):
    app, c, files, p = mail
    pid, was = p["id"], [sc["narration"] for sc in p["script"]["scenes"]]
    assert p["ru"]["lines"] == {str(n): f"Сцена {n} по-русски" for n in (1, 2, 3)} and set(p["ru"]["chapters"].values()) == {"Глава"}
    assert not any("перевод" in json.dumps(x, ensure_ascii=False) for x in p["costs"]) and "tcache" not in p and "ru_edit" not in p        # перевод из файла, модель не вызывалась
    put = lambda n, text, old: c.put(f"/api/projects/{pid}/ru/{n}", json={"text": text, "was": old})  # noqa: E731
    assert put(2, "Новый текст", "чужая реплика").status_code == 409
    assert put(9, "Новый текст", was[0]).status_code == 404 and put(2, "   ", was[1]).status_code == 400
    assert put(2, "Новый текст", was[1]).status_code == 200
    p = c.get(f"/api/projects/{pid}").json()
    assert p["ru"]["lines"]["2"] == "Новый текст" and p["ru"]["edited"] == [2] and p["script"]["scenes"][1]["narration"] == was[1]
    c.post(f"/api/projects/{pid}/autopilot", json=p["auto"])        # запуск без утверждения правку не трогает
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "waiting" and not p["running"])
    assert p["autopilot"]["need"] == "script" and p["ru"]["edited"] == [2]
    c.post(f"/api/projects/{pid}/approve", json={"what": "script"})
    assert c.get(f"/api/projects/{pid}").json()["approval"]["script"]
    c.post(f"/api/projects/{pid}/autopilot", json=p["auto"])
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "waiting" and not p["running"])
    assert p["autopilot"]["need"] == "money" and p["approval"]["script"]            # утверждать второй раз не нужно
    assert [sc["narration"] for sc in p["script"]["scenes"]] == [was[0], "EN Новый текст", was[2]]
    assert p["ru"]["lines"]["2"] == "Новый текст" and p["ru"]["edited"] == [] and p["status"]["script"]["state"] == "done"


def test_back_to_old_text_and_new_file(mail):
    app, c, files, p = mail
    pid, was = p["id"], p["script"]["scenes"][0]["narration"]
    for text, left in (("Правка", [1]), ("Сцена 1 по-русски", []), ("Правка", [1])):
        assert c.put(f"/api/projects/{pid}/ru/1", json={"text": text, "was": was}).status_code == 200
        assert c.get(f"/api/projects/{pid}").json()["ru"]["edited"] == left
    s = fake_script(3)
    s["scenes"][0]["narration"], s["langs"] = "A brand new first line for the narrator.", ["en", "ru", "xx"]
    files["a.json"] = ("2", s, "")
    c.portal.call(app.take_scripts)
    p = c.get(f"/api/projects/{pid}").json()
    assert p["ru"]["edited"] == [] and "1" not in p["ru"]["lines"] and p["auto"]["langs"] == ["en", "ru"]     # правка к старой реплике не всплывёт


def test_russian_text_for_own_script_and_failures(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "FACT_GATE", False)
    pid = c.post("/api/projects", json={"name": "Калка", "query": "Kalka"}).json()["id"]
    body = {"minutes": 2, "langs": ["en"], "approve": True, "maps": False}
    real = llm.ask_json

    async def broken(task, *a, **k):
        if task == "translate":
            raise RuntimeError("503")
        return await real(task, *a, **k)
    monkeypatch.setattr(llm, "ask_json", broken)
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "waiting" and not p["running"])
    assert p["autopilot"]["need"] == "script" and p["ru"]["lines"] == {} and p["status"]["script"]["state"] == "done"
    monkeypatch.setattr(llm, "ask_json", real)
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "waiting" and not p["running"])
    en = [sc["narration"] for sc in p["script"]["scenes"]]
    assert p["ru"]["lines"] == {str(i): f"RU {t}" for i, t in enumerate(en, 1)}
    c.put(f"/api/projects/{pid}/ru/1", json={"text": "Правка", "was": en[0]})
    c.post(f"/api/projects/{pid}/approve", json={"what": "script"})
    monkeypatch.setattr(llm, "ask_json", broken)
    c.post(f"/api/projects/{pid}/autopilot", json=body)
    p = wait(c, pid, lambda p: p["autopilot"]["state"] == "error" and not p["running"])
    assert p["ru"]["edited"] == [1] and p["approval"]["script"] and p["status"]["script"]["state"] == "done"       # правка цела, можно повторить
    monkeypatch.setattr(llm, "ask_json", real)
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["en"]})            # озвучка с компьютера тоже берёт правку
    p = wait(c, pid, lambda p: p["status"]["voice"]["state"] == "done" and not p["running"])
    assert p["script"]["scenes"][0]["narration"] == "EN Правка" and p["approval"]["script"]


def test_quotes_and_fact_fixes(mail):
    app, c, files, p = mail
    pid, was = p["id"], [sc["narration"] for sc in p["script"]["scenes"]]

    def f(p):
        p["script"]["scenes"][0]["cite"] = {"text": "x"}
        p["facts"] = {"claims": [], "fixes": {"2": "Fixed two.", "3": "Fixed three."}}
    app.mutate(pid, f)
    assert c.put(f"/api/projects/{pid}/ru/1", json={"text": "Правка", "was": was[0]}).status_code == 400
    app.mutate(pid, lambda p: p["script"]["scenes"][0].pop("cite"))
    c.put(f"/api/projects/{pid}/ru/2", json={"text": "Правка", "was": was[1]})
    app.facts.problems, keep = (lambda *a: [{"n": 2}, {"n": 3}]), app.facts.problems
    try:
        assert app.fix_facts(pid) == 1
    finally:
        app.facts.problems = keep
    p = app.load(pid)
    assert [sc["narration"] for sc in p["script"]["scenes"]] == [was[0], was[1], "Fixed three."] and app.ru_edits(p) == {2: "Правка"}


def test_prompt_formats():
    t = smart.TO_ENGLISH_PROMPT.format(count=1, items="[]")
    assert '{"lines"' in t and t.endswith("ВХОД:\n[]")
