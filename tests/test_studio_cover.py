"""Обложка: отбор надписей, рисование, выбор и свой текст."""
import numpy as np
import pytest
from PIL import Image

from studio import cover
from tests.test_studio_v4 import studio  # noqa: F401


def test_hooks_are_filtered():
    h = lambda t, s=1: {"text": t, "accent": "x", "scene": s, "why": ""}  # noqa: E731
    got = cover.hooks({"hooks": [h("«The retreat was bait.»"), h("the retreat was bait"), h("One two three four five six"),
                                 h("No such scene", 99), h("  "), h("Walls broke them"), h("Third"), h("Fourth")]}, 12)
    assert [x["text"] for x in got] == ["The retreat was bait", "Walls broke them", "Third"]


def test_fonts_cover_every_voice_language():
    for text in ("ОТСТУПЛЕНИЕ БЫЛО", "ӘҒҚҢӨҰҮҺІ", "İĞŞÇÖÜ", "ÑÁÉ", "ŐŰ", "BAIT 1206?!"):
        for style in cover.STYLES:
            name = next((n for n, _ in cover.STYLES[style]["fonts"] if cover._has(n, text)), "Montserrat")
            assert cover._has(name, text), (style, text)
    assert (cover.FONTS / "LICENSES.txt").read_text("utf-8").count("SIL OPEN FONT LICENSE Version 1.1") >= 8


@pytest.mark.parametrize("busy", ["left", "right"])
@pytest.mark.parametrize("text", ["BAIT", "Отступление было приманкой", "Internationalization everywhere forever", "a b c d e", "One caravan. One empire dead"])
def test_draw_fits_on_the_calm_side(tmp_path, busy, text):
    a = np.full((720, 1280, 3), 60, np.uint8)
    noise = np.random.default_rng(1).integers(0, 255, (720, 560, 3), np.uint8)
    a[:, :560] = noise if busy == "left" else a[:, :560]
    a[:, 720:] = noise if busy == "right" else a[:, 720:]
    Image.fromarray(a).save(tmp_path / "bg.png")
    for style in list(cover.STYLES)[::-1]:                        # последним остаётся «Удар», его и меряем
        cover.draw(tmp_path / "bg.png", text, text.split()[-1], tmp_path / "o.jpg", style)
    im = Image.open(tmp_path / "o.jpg")
    assert im.size == (1280, 720) and (tmp_path / "o.jpg").stat().st_size < 2_000_000
    o = np.asarray(im).astype(int)
    yellow = (o[..., 0] > 220) & (o[..., 1] > 170) & (o[..., 2] < 90)
    calm = yellow[:, 660:] if busy == "left" else yellow[:, :620]
    assert calm.sum() > 1500
    letters = o.min(axis=2) > 235                                # белые слова тоже целиком в кадре
    letters = letters[:, 660:] if busy == "left" else letters[:, :560]
    assert not letters[:70].any() and not letters[-70:].any()
    ys, xs = np.nonzero(calm)
    assert ys.min() > 20 and ys.max() < 700
    assert xs.max() < calm.shape[1] - 20 if busy == "left" else xs.min() > 20


def test_cover_flow(studio):  # noqa: F811
    app, c, tmp = studio
    pid = c.post("/api/projects", json={"name": "Калка", "query": "q"}).json()["id"]
    c.post(f"/api/projects/{pid}/pick", json={"url": "https://www.youtube.com/watch?v=abc", "title": "x"})
    c.post(f"/api/projects/{pid}/summary")
    c.post(f"/api/projects/{pid}/script", json={"minutes": 2, "review": False})
    assert c.post(f"/api/projects/{pid}/covers/en").status_code == 400         # фона ещё нет
    c.post(f"/api/projects/{pid}/thumbnail")
    c.post(f"/api/projects/{pid}/covers/en")
    get = lambda: c.get(f"/api/projects/{pid}").json()  # noqa: E731
    p, out = get(), tmp / "projects" / pid / "output"
    assert len(p["covers"]["en"]["items"]) == 3 and p["covers"]["en"]["pick"] == 0, p["status"]["montage"]
    f = out / p["covers"]["en"]["items"][1]["file"]
    before = f.read_bytes()
    assert c.put(f"/api/projects/{pid}/covers/en/1", json={}).status_code == 200
    assert get()["covers"]["en"]["pick"] == 1 and f.read_bytes() == before
    assert c.put(f"/api/projects/{pid}/covers/en/1", json={"text": "My own hook", "accent": "hook"}).status_code == 200
    assert get()["covers"]["en"]["items"][1]["text"] == "My own hook" and f.read_bytes() != before
    assert c.put(f"/api/projects/{pid}/covers/en/7", json={}).status_code == 404
    assert [x["style"] for x in p["covers"]["en"]["items"]] == list(cover.STYLES)[:3]            # три разных стиля: есть что сравнить
    now = f.read_bytes()
    assert c.put(f"/api/projects/{pid}/covers/en/1", json={"style": "kino"}).status_code == 200 and f.read_bytes() != now
    assert c.put(f"/api/projects/{pid}/covers/en/1", json={"style": "нет"}).status_code == 400
    h = get()["covers"]["en"]["items"][1]
    assert h["style"] == "kino" and h["text"] == "My own hook"
    # новый фон: надписи остаются, обложки перерисованы
    mine = f.stat().st_mtime_ns
    c.post(f"/api/projects/{pid}/thumbnail")
    assert get()["covers"]["en"]["items"][1]["text"] == "My own hook" and f.stat().st_mtime_ns != mine
