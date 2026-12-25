"""Обложка для YouTube: цепляющая надпись поверх фона. Тексты придумывает модель, рисует сервер, бесплатно."""
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import motion
from .smart import INT, S, _obj

W, H = 1280, 720
WHITE, GOLD, BLACK = (255, 255, 255), (255, 205, 30), (8, 6, 4)
FONTS = Path(__file__).parent / "fonts"                       # бесплатные шрифты Google Fonts, лицензия OFL: LICENSES.txt
# Стиль: шрифты по порядку (берётся первый, где есть все буквы надписи; число — жирность), регистр, вид главного слова
STYLES = {
    "udar": {"name": "Удар", "fonts": (("Anton", 0), ("Oswald", 700)), "lead": 1.1},
    "hronika": {"name": "Хроника", "fonts": (("Cinzel", 900), ("PlayfairDisplay", 900)), "lead": 1.12},
    "plashka": {"name": "Плашка", "fonts": (("Montserrat", 900),), "lead": 1.16},
    "afisha": {"name": "Афиша", "fonts": (("AlfaSlabOne", 0), ("RussoOne", 0), ("Oswald", 700)), "lead": 1.14},
    "kino": {"name": "Кино", "fonts": (("BebasNeue", 0), ("Oswald", 600)), "lead": 1.0},
}
HOOKS_SCHEMA = _obj({"hooks": {"type": "array", "items": _obj({"text": S, "accent": S, "scene": INT, "why": S})}})
HOOKS_PROMPT = """Ты делаешь обложки YouTube для канала: {angle}
Придумай 6 надписей на обложку ролика. Язык надписей: {lang}.

Надпись видят полсекунды, на телефоне, рядом с чужими роликами. Она должна открыть вопрос, на который хочется получить ответ.
Правила:
- 2-4 слова, до 24 знаков. Слова короткие и конкретные: стена, приманка, казнь, ошибка, а не «стратегия», «наследие», «сила».
- Приём у каждой свой: столкновение («10 000 против 80 000»), странная деталь, роковая ошибка, неожиданный поворот,
  фраза от лица героя или врага, запретное «не делай этого».
- НЕ повторяй название ролика: надпись и название работают вместе, как вопрос и подсказка.
- Только правда: надпись опирается на одну сцену сценария. Не добавляй чисел, событий и слов «секрет», «шок», «правда о».
  Преувеличение, которое ролик не подтверждает, — обман зрителя.
- Без многоточий, кавычек, эмодзи и точки в конце.
accent — одно слово из надписи, самое сильное, буква в букву. scene — номер сцены, на которую она опирается.
why — по-русски, до 12 слов: чем цепляет. Первая надпись — лучшая.

Название: {title}
Сцены:
{scenes}
Верни JSON: {{"hooks": [{{"text": "...", "accent": "...", "scene": 7, "why": "..."}}]}}"""


def hooks(data: dict, scenes: int, n: int = 3) -> list[dict]:
    """Отбирает годные надписи: короткие, без повторов, с опорой на настоящую сцену."""
    out = []
    for h in data["hooks"]:
        t = tidy(h["text"])
        if t and len(t) <= 30 and len(t.split()) <= 5 and 1 <= h["scene"] <= scenes and t.lower() not in [x["text"].lower() for x in out]:
            out.append({"text": t, "accent": h["accent"].strip(), "scene": h["scene"], "why": h["why"].strip()})
    return out[:n]


def tidy(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[«»\"“”]|\.+$|…", " ", t)).strip(" .,")


def _open(name: str, weight: int, size: int):
    f = ImageFont.truetype(str(FONTS / f"{name}.ttf"), size)
    if weight:
        f.set_variation_by_axes([weight])
    return f


def _has(name: str, text: str) -> bool:
    f = ImageFont.truetype(str(FONTS / f"{name}.ttf"), 40)
    no = bytes(f.getmask("\uFFFE"))
    return all(bytes(f.getmask(c)) != no for c in set(text) if not c.isspace())


def _font(size: int, style: str = "udar", text: str = ""):
    fs = STYLES[style]["fonts"]
    name, weight = next((x for x in fs if _has(x[0], text)), None) or ("Montserrat", 900)
    return _open(name, weight, size)


def side(im: Image.Image) -> str:
    """С какой стороны фон спокойнее: туда и пишем."""
    a = np.asarray(im.convert("L").resize((160, 90)), np.float32)
    e = np.abs(np.diff(a, axis=1))
    return "right" if e[:, 96:].mean() <= e[:, :63].mean() else "left"


def split(words: list[str], width: int, height: int, f=None, lead: float = 1.1) -> tuple[list[list[str]], int]:
    """Разбивка на строки, при которой буквы крупнее всего."""
    best, f = ([words], 0), f or _font(100, "udar", "".join(words))
    for mask in range(1 << (len(words) - 1)):
        rows = [[words[0]]]
        for i, w in enumerate(words[1:]):
            rows.append([w]) if mask >> i & 1 else rows[-1].append(w)
        size = min(2.3, width / max(f.getlength(" ".join(r)) for r in rows), height / (len(rows) * lead * 100)) * 100
        if (size, -len(rows)) > (best[1], -len(best[0])):      # при равном размере строк меньше
            best = rows, size
    return best[0], int(best[1])


def make(folder: Path, lang: str, items: list[dict]) -> list[dict]:
    """Рисует обложки по списку надписей; имена файлов постоянные."""
    near = hero(folder / "thumbnail.png")
    for i, h in enumerate(items, 1):
        h["file"] = f"cover_{lang}_{i}.jpg"
        h.setdefault("style", list(STYLES)[(i - 1) % len(STYLES)])
        draw(folder / "thumbnail.png", h["text"], h["accent"], folder / h["file"], h["style"], near)
    return items


def key(w: str) -> str:
    return re.sub(r"[^\w]", "", w).casefold()


def fit(bg: Path) -> Image.Image:
    im = Image.open(bg).convert("RGB")
    k = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2
    return im.crop((x, y, x + W, y + H))


def hero(bg: Path) -> np.ndarray | None:
    """Где герой: карта ближнего плана 0..1 той же моделью глубины, что оживляет кадры. Нет модели — без выделения."""
    if not motion.ready():
        return None
    try:
        import cv2
        from .motion_draw import depth_of
        d = cv2.resize(depth_of(np.asarray(fit(bg))[..., ::-1]), (W, H), interpolation=cv2.INTER_CUBIC)
        return np.clip((d - .3) / .2, 0, 1)
    except Exception:
        return None


def light(im: Image.Image, where: str, near: np.ndarray | None) -> Image.Image:
    """Герой ярче, фон темнее и холоднее, под текстом тень."""
    a = np.asarray(im, np.float32)
    g = np.clip((np.arange(W) / W - .36) / .34, 0, 1)
    g = (g if where == "right" else g[::-1])[None, :, None]
    if near is None:
        out = a * (1 - .72 * g)
    else:
        m = near[..., None]
        gray = a.mean(axis=2, keepdims=True)
        back = (gray + (a - gray) * .75) * np.array([.72, .76, .84]) * (1 - .62 * g)
        front = np.clip((gray + (a - gray) * 1.12) * 1.22 + 6, 0, 255) * (1 - .35 * g)
        out = back * (1 - m) + front * m
        halo = np.asarray(Image.fromarray((near * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(16)), np.float32) / 255
        out += (halo * (1 - near))[..., None] * np.array([92, 62, 22])      # тёплый контур отделяет героя от фона
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def paint(size: tuple, mask: Image.Image, top, bottom) -> Image.Image:
    """Буквы с переливом сверху вниз."""
    y0, y1 = (mask.getbbox() or (0, 0, 1, 1))[1::2]
    t = np.clip((np.arange(size[1]) - y0) / max(1, y1 - y0), 0, 1)[:, None]
    row = np.asarray(top) * (1 - t) + np.asarray(bottom) * t
    im = Image.fromarray(np.repeat(row[:, None, :], size[0], axis=1).astype(np.uint8)).convert("RGBA")
    im.putalpha(mask)
    return im


def draw(bg: Path, text: str, accent: str, out: Path, style: str = "udar", near: np.ndarray | None = None):
    im = fit(bg)
    where = side(im)
    im = light(im, where, near).convert("RGBA")
    words = tidy(text).upper().split() or ["?"]
    st = STYLES[style]
    bw, bh = 540, 490
    plate = style == "plashka"
    base = _font(100, style, "".join(words))
    rows, size = split(words, bw - (30 if plate else 0), bh, base, st["lead"])
    f, step = _font(size, style, "".join(words)), size * st["lead"]
    x0 = W - 44 - bw if where == "right" else 44
    y = (H - step * len(rows)) / 2 - 14                       # чуть выше середины: внизу справа YouTube ставит длину ролика
    hot = {key(a) for a in accent.split()}
    edge = max(4, size // (30 if style == "hronika" else 22))
    line, plain, main, plates = (Image.new("L", (W, H)) for _ in range(4))
    for r in rows:
        w = f.getlength(" ".join(r))
        cx = x0 + (bw - w) / 2
        for t in r:
            on, wide = key(t) in hot, f.getlength(t)
            at = (cx, y + step / 2)
            # середина заглавных букв ровно на середине строки, какой бы ни был шрифт
            b = f.getbbox("H", anchor="ls")
            at = (at[0], at[1] + (b[3] - b[1]) / 2)
            if on and plate:
                top, low = at[1] + b[1], at[1]
                ImageDraw.Draw(plates).rounded_rectangle((cx - 14, top - size * .12, cx + wide + 14, low + size * .12), 8, fill=255)
            else:
                ImageDraw.Draw(line).text(at, t, font=f, fill=255, anchor="ls", stroke_width=edge, stroke_fill=255)
            ImageDraw.Draw(main if on else plain).text(at, t, font=f, fill=255, anchor="ls")
            cx += f.getlength(t + " ")
        y += step
    shade = Image.new("RGBA", (W, H))
    shade.paste((0, 0, 0, 225), (6, 9), ImageChops.lighter(line, plates))
    im = Image.alpha_composite(im, shade.filter(ImageFilter.GaussianBlur(10)))
    solid = lambda m, c: im.paste(Image.new("RGBA", (W, H), (*c, 255)), (0, 0), m)  # noqa: E731
    solid(line, BLACK)
    solid(plates, GOLD)
    if style == "hronika":
        im = Image.alpha_composite(im, paint((W, H), plain, (255, 250, 236), (226, 206, 168)))
        im = Image.alpha_composite(im, paint((W, H), main, (255, 232, 140), (222, 142, 28)))
    elif plate:
        im.paste(Image.new("RGBA", (W, H), (*WHITE, 255)), (0, 0), plain)
        im.paste(Image.new("RGBA", (W, H), (*BLACK, 255)), (0, 0), main)
    else:
        im.paste(Image.new("RGBA", (W, H), (*WHITE, 255)), (0, 0), plain)
        im = Image.alpha_composite(im, paint((W, H), main, (255, 224, 60), (255, 176, 16)))
    tmp = out.with_suffix(".part")
    im.convert("RGB").save(tmp, "JPEG", quality=92)            # YouTube принимает до 2 МБ
    tmp.replace(out)
