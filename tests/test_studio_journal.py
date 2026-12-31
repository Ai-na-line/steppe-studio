"""Журнал: откуда ошибка, счётчик повторов, скрытые ключи, внезапная остановка. И выгрузка голосовой модели."""
import json
import threading
import time

import pytest
from test_studio_resume import film, wait
from test_studio_v4 import studio  # noqa: F401

from studio import journal, voice


@pytest.mark.parametrize("text,who", [
    ("[Errno -3] Temporary failure in name resolution", "DNS"), ("Gemini: 429 RESOURCE_EXHAUSTED", "Gemini"),
    ("Hermes не ответил", "Hermes"), ("onnx: std::bad_alloc", "Память"), ("[Errno 28] No space left on device", "Диск"),
    ("склейка: ffmpeg moov atom not found", "FFmpeg"), ("Нет сценария", "Студия")])
def test_cause(text, who):
    assert who in journal.cause(text)[0]


def test_repeats_are_counted_and_secrets_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "very-secret-value")
    j = journal.Journal(tmp_path)
    for _ in range(3):
        j.write("error", "Кадры", "fail very-secret-value https://x/y?key=abc123&b=1 Bearer abcdefghijkl", pid="a")
    j.write("error", "Кадры", "другая", pid="a")
    rows = journal.Journal(tmp_path).rows("error")          # пережил перезапуск
    assert [r["n"] for r in rows] == [1, 3] and j.rows("warn") == []
    raw = rows[1]["text"]
    assert "secret" not in raw and "abc123" not in raw and "abcdefgh" not in raw and "b=1" in raw


def test_threads_do_not_lose_rows(tmp_path):
    j = journal.Journal(tmp_path)
    ts = [threading.Thread(target=j.write, args=("error", "s", "одно")) for _ in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [r["n"] for r in j.rows()] == [20]


def test_sudden_stop_is_explained(tmp_path):
    j = journal.Journal(tmp_path)
    j.start("1")
    assert j.rows("error") == []
    j.beat(["Озвучка (abc)"])
    d = json.loads(j.pulse_file.read_text())
    j.pulse_file.write_text(json.dumps({**d, "free": 90, "total": 3900}))
    j = journal.Journal(tmp_path)
    j.start("1")
    r = j.rows("error")[0]
    assert "внезапно" in r["text"] and r["who"] == "Память сервера" and "Озвучка (abc)" in r["detail"] and "90 из 3900" in r["detail"]
    j.stop()
    journal.Journal(tmp_path).start("1")                    # остановили по-хорошему: новой ошибки нет
    assert len(j.rows("error")) == 1 and j.rows("error")[0]["n"] == 1


def test_dns_break_and_repair(tmp_path, monkeypatch):
    j = journal.Journal(tmp_path)

    def bad(*a):
        raise OSError(-3, "Temporary failure in name resolution")
    monkeypatch.setattr(journal.socket, "getaddrinfo", bad)
    assert not j.check_dns() and not j.check_dns() and j.rows("error")[0]["n"] == 2
    monkeypatch.setattr(journal.socket, "getaddrinfo", lambda *a: [])
    assert j.check_dns() and j.check_dns() and [r["text"] for r in j.rows("info")] == ["Адреса сайтов снова находятся"]


def test_stage_error_reaches_journal(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    pid = film(c)

    async def broken(*a, **k):
        raise RuntimeError("Gemini: нет сети")
    monkeypatch.setattr(app, "tts", broken)
    c.post(f"/api/projects/{pid}/voice", json={"langs": ["en"]})
    wait(c, pid, lambda p: p["status"]["voice"]["state"] == "error")
    j = c.get("/api/journal?level=error").json()
    r = next(x for x in j["rows"] if x["src"] == "Озвучка")
    assert r["project"] == "Сбой" and r["who"] == "Gemini" and "in broken" in r["detail"] and j["health"]["total"] > 0
    app.set_status(pid, "montage", "error", "остановлено вами")     # решение человека — не ошибка
    assert not any(x["src"] == "Монтаж" for x in c.get("/api/journal").json()["rows"])
    assert c.get("/api/journal?level=x").status_code == 422


def test_journal_needs_password(studio, monkeypatch):  # noqa: F811
    app, c, tmp = studio
    monkeypatch.setattr(app, "ADMIN_PASS", "p")
    assert c.get("/api/journal").status_code == 401


def test_voice_model_leaves_memory(monkeypatch):
    monkeypatch.setattr(voice, "IDLE", .1)
    voice.ENGINE["k"] = object()
    with voice.LOCK:
        voice._rest()
    end = time.time() + 5
    while voice.ENGINE and time.time() < end:
        time.sleep(.05)
    assert not voice.ENGINE
    voice.release()                                         # повторно — ничего не ломает
