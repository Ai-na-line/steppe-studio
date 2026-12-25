"""Контроль кадров: Gemini смотрит каждый нарисованный кадр и ищет брак до монтажа.

Кадры одной сцены идут одним запросом: так дешевле и видно, если герой между планами изменился.
Решение принимает код, а не модель: переделывать только при грубой ошибке (severe)."""
import base64
import io
from pathlib import Path

from .smart import S, _obj

KINDS = {"history": "эпоха", "body": "анатомия", "text": "текст в кадре", "logic": "механика", "story": "не по сюжету", "style": "стиль"}
FRAMES_SCHEMA = _obj({"frames": {"type": "array", "items": _obj({
    "key": S, "seen": S, "fix": S,
    "problems": {"type": "array", "items": _obj({
        "kind": {"type": "string", "enum": list(KINDS)}, "severe": {"type": "boolean"}, "what": S})}})}})

PROMPT = """Ты — контролёр кадров документального канала и историк материальной культуры.
Канал: {angle}
Ролик: {title}. Стиль и эпоха ролика: {style}

Ниже кадры одной сцены, перед каждым написан его ключ и задание художнику.
Реплика диктора: {narration}

Сначала рассмотри кадр и опиши, что на нём НА САМОМ ДЕЛЕ видно (seen, одна фраза по-русски), и только потом сравнивай.
Ищи ошибки:
- history: вещи не той эпохи или народа (оружие, доспехи, осадные машины, одежда, постройки, флаги, сёдла, современные предметы);
- body: лишние или сросшиеся руки, ноги, пальцы, головы, животные с лишними ногами, оружие сквозь тело;
- text: читаемые буквы, водяные знаки, логотипы (узор и неразборчивые знаки на свитке — не ошибка);
- logic: действие физически невозможно или ведёт не туда. Мысленно продолжи движение на секунду вперёд: куда полетит
  камень или стрела, куда поедет повозка, кто за что тянет. У камнемёта на верёвках (traction trebuchet) люди тянут
  вниз короткий конец рычага и стоят под ним со стороны ЦЕЛИ; длинный конец с пращой до выстрела опущен с
  противоположной стороны. Люди с верёвками по одну сторону машины, а цель по другую — severe;
- story: кадр показывает не то, о чём реплика и задание;
- style: рисунок вместо кино, резко другой цвет или другой герой, чем в соседних кадрах сцены.

severe=true только для ошибки, которую заметит обычный зритель или знаток эпохи и которую ты уверенно видишь.
Мелочь, сомнение, художественная условность — severe=false. Хороший кадр — пустой список problems. Не выдумывай ошибок.
what — что не так и где в кадре, по-русски, до 15 слов.
fix — если есть severe: указание художнику по-английски, 1-2 фразы, что должно быть ВМЕСТО ошибки. Иначе пустая строка.
Верни JSON: {{"frames": [{{"key": "001", "seen": "...", "problems": [{{"kind": "history", "severe": true, "what": "..."}}], "fix": "..."}}]}}
Ровно по одной записи на каждый ключ: {keys}."""


def stamp(f: Path) -> str:
    """Метка файла без чтения: кадр перерисовали или заменили — метка другая, проверка нужна снова."""
    st = f.stat()
    return f"{st.st_size}-{st.st_mtime_ns}"


def small(f: Path) -> dict:
    from PIL import Image
    with Image.open(f) as im:
        im = im.convert("RGB")
        im.thumbnail((1024, 1024))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=85)
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(b.getvalue()).decode()}}


def parts(items: list[tuple[dict, Path]]) -> list:
    out = []
    for sh, f in items:
        out += [{"text": f"Кадр {sh['key']}. Задание художнику: {sh['image_prompt']}"}, small(f)]
    return out


def ask_text(script: dict, sc: dict, keys: list[str], angle: str) -> str:
    return PROMPT.format(angle=angle, title=script.get("title", ""), style=script.get("style_bible", ""),
                         narration=sc.get("narration", ""), keys=", ".join(keys))


def read(data: dict, keys: list[str]) -> dict:
    """Ответ модели → {ключ: запись}. Чужие ключи и пустые замечания отбрасываем."""
    out = {}
    for x in data["frames"]:
        if x["key"] in keys and x["key"] not in out:
            pr = [q for q in x["problems"] if q["what"].strip()]
            out[x["key"]] = {"seen": x["seen"], "problems": pr, "bad": any(q["severe"] for q in pr), "fix": x["fix"].strip()}
    return out


def state(p: dict, folder: Path, keys: list[str]) -> dict:
    """{ключ: запись} только для кадров, которые с проверки не менялись."""
    rec, out = p.get("frames") or {}, {}
    for k in keys:
        f = folder / f"{k}.png"
        if k in rec and f.exists() and rec[k]["img"] == stamp(f):
            out[k] = rec[k]
    return out


def bad_keys(checked: dict) -> list[str]:
    return [k for k, r in checked.items() if r["bad"] and not r.get("accepted")]


def redraw_note(r: dict) -> str:
    what = r["fix"] or "Fix these mistakes: " + "; ".join(q["what"] for q in r["problems"] if q["severe"])
    return f"IMPORTANT, a previous version of this picture was rejected. Correct this: {what}"
