"""Лента роликов, которые сейчас залетают: YouTube Data API, без ИИ и без денег. Один жанр обновляется не чаще раза в 12 часов."""
import json
import re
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
TTL, DAYS = 12 * 3600, 120          # раз в сколько обновлять; за сколько последних дней искать


def hooks(v: dict) -> list[str]:
    """Чем ролик цепляет: только то, что видно по названию и цифрам."""
    t, out = v.get("title", ""), []
    if (v.get("outlier") or 0) >= 3:
        out.append(f"просмотры ×{v['outlier']:g} к числу подписчиков")
    if "?" in t or re.match(r"(?i)\s*(how|why|what|who|when|как|почему|что|кто|зачем)\b", t):
        out.append("вопрос или «как и почему» в названии")
    if re.search(r"\d", t):
        out.append("число в названии")
    if re.search(r"(?i)\b(never|secret|lost|hidden|truth|forgotten|worst|deadliest|nobody|mystery|тайн\w*|секрет\w*|правд\w*|никто|забыт\w*)\b", t):
        out.append("тайна или обещание раскрыть")
    return out


def tidy(found: list[dict]) -> list[dict]:
    """Без повторов и шортсов, не больше двух роликов с канала, сильные сверху."""
    out, seen, per = [], set(), {}
    for v in sorted(found, key=lambda v: -v["score"]):
        ch = v.get("channel_id") or v["channel"]
        if v["id"] in seen or v["is_short"] or per.get(ch, 0) >= 2:
            continue
        seen.add(v["id"])
        per[ch] = per.get(ch, 0) + 1
        out.append({**v, "hooks": hooks(v)})
    return out


async def get(root: Path, genre: str, search, force: bool = False) -> dict:
    """search(query, days) — поиск YouTube. Если он не ответил, отдаём прошлую ленту и говорим об этом."""
    f = Path(root) / "feed" / f"{genre}.json"
    try:
        old = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError):
        old = None
    if old and time.time() - old["at"] < (600 if force else TTL):
        return old
    try:
        found = []
        for q in GENRES[genre][1]:
            found += await search(q, DAYS)
        new = {"at": time.time(), "genre": genre, "items": tidy(found)}
    except Exception as e:
        if old:
            return {**old, "warning": f"Лента не обновилась, показана прошлая: {type(e).__name__}"}
        raise
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_text(json.dumps(new, ensure_ascii=False), "utf-8")
    tmp.replace(f)
    return new
