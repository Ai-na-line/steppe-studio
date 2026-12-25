"""Лента роликов, которые сейчас залетают: YouTube Data API, без ИИ и без денег. Один жанр обновляется не чаще раза в 12 часов."""
import json
import math
import re
import statistics
import time
from pathlib import Path

GENRES = {
    "history": ("История", ["history documentary", "ancient empire documentary"]),
    "steppe": ("Степь и кочевники", ["mongol empire documentary", "steppe nomads history"]),
    "mystery": ("Загадки", ["unsolved mystery documentary", "lost civilization"]),
    "science": ("Наука", ["science explained documentary", "space documentary"]),
    "nature": ("Природа", ["wildlife documentary", "nature documentary"]),
}
ANGLES = {       # угол рассказа для жанров вне истории степи
    "history": "документальный канал о мировой истории: драматично, точно, с уважением к фактам.",
    "mystery": "документальный канал о загадках прошлого и природы: интрига без выдумок, версии отделены от фактов.",
    "science": "документальный канал о науке и космосе: сложное простыми словами, только подтверждённые факты.",
    "nature": "документальный канал о природе и животных: живые истории, точная биология.",
}
VERSION, MIN_SEC = 6, 240           # версия отбора: сменилась — старая лента не показывается
# названия латиницей, но ролик на языке, который зритель и команда не поймут
OTHER_LANG = re.compile(r"(?i)\b(hindi|urdu|tamil|telugu|bangla|bengali|malayalam|kannada|marathi|punjabi|kahani|itihas|kaise|kyun|hai|aur)\b")
# современные трагедии, преступления и наркотики: для канала не подходят, YouTube ограничивает на них рекламу
HEAVY = re.compile(r"(?i)\b(9/11|mass shootings?|school shootings?|shooters?|terror(ist|ists|ism)?( attacks?)?|serial killers?|true crime|suicides?|rape|hitler|nazis?|third reich|holocaust|genocide|"
                   r"cannabis|marijuana|cocaine|heroin|porn\w*|epstein|теракт\w*|террорист\w*|маньяк\w*|самоубийств\w*|наркотик\w*|гитлер\w*|нацис\w*|холокост\w*|геноцид\w*)(?!\w)")
HIT = 3                             # во сколько раз больше обычного, чтобы сказать «выстрелил»
TTL, DAYS = 12 * 3600, 120          # раз в сколько обновлять; за сколько последних дней искать


def short(n: float) -> str:
    return f"{n / 1e6:.1f} млн" if n >= 1e6 else f"{n / 1e3:.0f} тыс." if n >= 1e3 else f"{n:.0f}"


def compare(items: list[dict], usual: dict) -> list[dict]:
    """Сравнивает ролик с обычными просмотрами ЕГО канала: так видна удачная тема, а не размер канала.

    usual: {канал: [{id, views, seconds, days}]}. Берём длинные ролики старше недели, кроме самого этого.
    Меньше четырёх таких — сравнивать не с чем, и мы так и считаем. Идея медианы: swipe.py из
    https://github.com/Jakeschincariol/youtube-agent-skill (MIT, Copyright (c) 2026 Jake Schincariol)."""
    out = []
    for v in items:
        base = [x["views"] for x in usual.get(v.get("channel_id"), []) if x["id"] != v["id"] and x["seconds"] >= MIN_SEC and x["days"] >= 7]
        med = statistics.median(base) if len(base) >= 4 else 0
        k = v.get("views", 0) / med if med else None
        k = None if k is None else round(k) if k >= 10 else round(k, 1)
        v = {**v, "usual": round(med) or None, "boost": k, "hit": bool(k and k >= HIT)}
        out.append({**v, "hooks": hooks(v), "score": round(v["score"] + (max(-3, min(math.log2(max(k, .1)), 5)) * 5 if k is not None else 0), 1)})
    return sorted(out, key=lambda v: -v["score"])


def hooks(v: dict) -> list[str]:
    """Чем ролик цепляет: только то, что видно по названию и цифрам."""
    t, out = v.get("title", ""), []
    if (v.get("boost") or 0) >= 1.5:
        out.append(f"на канале обычно {short(v['usual'])} просмотров, здесь в {v['boost']:g} раза больше" if v["boost"] < 5 else
                   f"на канале обычно {short(v['usual'])} просмотров, здесь в {v['boost']:g} раз больше")
    elif v.get("boost") is None and (v.get("outlier") or 0) >= 3:
        out.append(f"просмотры ×{v['outlier']:g} к числу подписчиков")
    if "?" in t or re.match(r"(?i)\s*(how|why|what|who|when|как|почему|что|кто|зачем)\b", t):
        out.append("вопрос или «как и почему» в названии")
    if re.search(r"\d", t):
        out.append("число в названии")
    if re.search(r"(?i)\b(never|secret|lost|hidden|truth|forgotten|worst|deadliest|nobody|mystery|тайн\w*|секрет\w*|правд\w*|никто|забыт\w*)\b", t):
        out.append("тайна или обещание раскрыть")
    return out


def fits(v: dict) -> bool:
    """Образец для длинного ролика: от 4 минут, на понятном языке и без тяжёлых современных тем."""
    if OTHER_LANG.search(v["title"]) or HEAVY.search(v["title"]):
        return False
    letters = [c for c in v["title"] if c.isalpha()]
    known = sum(1 for c in letters if c < "\u0530")
    return v.get("seconds", MIN_SEC) >= MIN_SEC and not v["is_short"] and known >= len(letters) * .95


def tidy(found: list[dict]) -> list[dict]:
    """Без повторов и коротких роликов, не больше двух с одного канала, сильные сверху."""
    out, seen, per = [], set(), {}
    for v in sorted(found, key=lambda v: -v["score"]):
        ch = v.get("channel_id") or v["channel"]
        if v["id"] in seen or not fits(v) or per.get(ch, 0) >= 2:
            continue
        seen.add(v["id"])
        per[ch] = per.get(ch, 0) + 1
        out.append({**v, "hooks": hooks(v)})
    return out


async def get(root: Path, genre: str, search, force: bool = False, usual=None) -> dict:
    """search(query, days) — поиск YouTube, usual(каналы) — их последние ролики для сравнения. Если он не ответил, отдаём прошлую ленту и говорим об этом."""
    f = Path(root) / "feed" / f"{genre}.json"
    try:
        old = json.loads(f.read_text("utf-8"))
        old = old if old.get("v") == VERSION else None
    except (OSError, ValueError):
        old = None
    if old and time.time() - old["at"] < (600 if force else TTL):
        return old
    try:
        found = []
        for q in GENRES[genre][1]:
            found += await search(q, DAYS)
        items = tidy(found)
        if usual:
            items = compare(items, await usual(sorted({v["channel_id"] for v in items if v.get("channel_id")})))
        new = {"v": VERSION, "at": time.time(), "genre": genre, "items": items}
    except Exception as e:
        if old:
            return {**old, "warning": f"Лента не обновилась, показана прошлая: {type(e).__name__}"}
        raise
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_text(json.dumps(new, ensure_ascii=False), "utf-8")
    tmp.replace(f)
    return new
