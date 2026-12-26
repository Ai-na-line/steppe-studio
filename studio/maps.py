"""Живые карты и схемы боя. Рисуются на сервере (OpenCV + FFmpeg), без ИИ и без расходов.

Карта сцены — словарь scene["map"], его проверяет normalize(). Рисует отдельный процесс:
    python -m studio.maps задание.json выход.mp4
Основа карты: Natural Earth (общественное достояние), studio/map_data."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import atlas
from .shots import cuts

ENGINE = 1          # поднимите, если рисунок изменился: готовые карты перерисуются
W, H, FPS = 1920, 1080, 30
DATA = Path(__file__).parent / "map_data"
LO0, LO1, LA0, LA1 = -10.0, 145.0, 15.0, 65.0
PLANS = {"feint": "ложное отступление и окружение", "encircle": "окружение", "charge": "лобовой удар"}
KINDS = {"map": "карта", "battle": "схема боя", "quote": "цитата", "scroll": "свиток"}
KEY = re.compile(r"\d{3}(_[2-9])?")
_S = {"type": "string"}
_L = {"type": "array", "items": _S}

MAP_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["maps"], "properties": {"maps": {"type": "array", "items": {
    "type": "object", "additionalProperties": False,
    "required": ["n", "kind", "title", "realms", "neighbors", "cities", "route", "army", "count", "plan", "winner", "loser", "river",
                 "text", "author", "source", "lines", "at"],
    "properties": {"n": {"type": "integer"}, "kind": {"type": "string", "enum": ["map", "battle", "quote", "scroll"]}, "title": _S, "realms": _L, "neighbors": _L,
                   "cities": _L, "route": _L, "army": _S, "count": _S, "plan": {"type": "string", "enum": list(PLANS)},
                   "winner": _S, "loser": _S, "river": {"type": "boolean"},
                   "text": _S, "author": _S, "source": _S, "lines": _L, "at": {"type": "string", "enum": ["start", "end"]}}}}}}

MAP_PROMPT = """Ты — картограф исторического канала. Выбери сцены, где карта или схема боя расскажет больше, чем картинка:
походы, рост державы, расположение городов, торговые пути, битвы. Кроме карт есть цитата с портретом и свиток. Всего вставок — от трети до половины сцен, разных видов.
Для остальных сцен ничего не возвращай.

kind="map":
- realms: одна держава по порядку роста (например mongol_1206, mongol_1221) или несколько соседних улусов одного года.
- neighbors: другие земли того же времени, фоном. cities: города из реплики. route: города похода по порядку, если войско или
  караван идёт. army: кто идёт (EN, заглавными, до 24 знаков). count: численность, ТОЛЬКО если она есть в реплике.
kind="battle": только для конкретной битвы из реплики.
- plan — ТОЛЬКО если такой ход битвы известен из источников; иначе схему боя не делай, дай карту места.
- plan: feint (ложное отступление и окружение), encircle (окружение), charge (лобовой удар). winner и loser: стороны (EN,
  заглавными, до 22 знаков). river: стоит ли поле у реки.
kind="quote": ТОЛЬКО если диктор в этой сцене сам произносит цитату или изречение. text: слова из реплики без изменений. author: кто
  сказал (EN, заглавными; если авторство лишь приписывают — "ATTRIBUTED TO ..."). source: из какого источника известно (EN).
kind="scroll": свиток с короткой сводкой из реплики: порядок событий, состав войска, условия договора. title: заголовок (EN,
  заглавными). lines: 2-5 строк, можно в два столбца через "|", например "1259 | Möngke dies". Только факты из реплики.
at: "start" или "end" — в какой части сцены диктор об этом говорит.
title у карт и битв: место и год (EN, до 32 знаков), например "KALKA RIVER, 1223". Ненужные поля оставляй пустыми.
Используй ТОЛЬКО id из атласа. Нет подходящей земли или города — не добавляй.
Год земли в атласе должен совпадать со временем сцены (разница не больше 15 лет): карта с чужими границами хуже, чем без карты.

{atlas}

СЦЕНЫ:
{scenes}
"""


def normalize(raw) -> dict:
    """Проверяет карту и убирает лишнее. Ошибку объясняет словами."""
    if not isinstance(raw, dict):
        raise ValueError("карта должна быть объектом JSON")
    s = lambda k, n: re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()[:n]  # noqa: E731
    kind = raw.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind должен быть одним из: {', '.join(KINDS)}")
    out = {"kind": kind, "title": s("title", 40), "share": min(1.0, max(0.2 if raw.get("at") == "middle" else 0.4, float(raw.get("share") or 1)))}
    if raw.get("at") == "end":
        out["at"] = "end"
    elif raw.get("at") == "middle":        # start — доля реплики до вставки, before — сколько планов её показывают
        out.update(at="middle", start=min(.8, max(.1, float(raw.get("start") or .35))), before=min(3, max(1, int(raw.get("before") or 1))))
    if kind in ("quote", "scroll"):
        if isinstance(raw.get("image"), str) and KEY.fullmatch(raw["image"]):
            out["image"] = raw["image"]
    if kind == "quote":
        out.update(text=s("text", 280).strip("\"“”«» "), author=s("author", 40), source=s("source", 90))
        if not all(out[k] for k in ("text", "author", "source")):
            raise ValueError("у цитаты нужны text, author и source: без источника цитату не показываем")
    elif kind == "scroll":
        rows = raw.get("lines") if isinstance(raw.get("lines"), list) else []
        out["lines"] = [x for x in (re.sub(r"\s+", " ", str(r)).strip()[:70] for r in rows) if x][:6]
        if not out["lines"]:
            raise ValueError("на свитке ничего не написано: добавьте lines")
    elif kind == "battle":
        out.update(plan=raw.get("plan") if raw.get("plan") in PLANS else "feint", winner=s("winner", 26), loser=s("loser", 26),
                   river=bool(raw.get("river")), note=s("note", 60))
        if not out["winner"] or not out["loser"]:
            raise ValueError("у схемы боя нужны обе стороны: winner и loser")
        out["insets"] = [k for k in raw.get("insets") or [] if isinstance(k, str) and KEY.fullmatch(k)][:2]
    else:
        for f, src, cap in (("realms", atlas.REALMS, 6), ("neighbors", atlas.REALMS, 5), ("cities", atlas.CITIES, 10)):
            ids = [x for x in raw.get(f) or [] if isinstance(x, str)]
            bad = [x for x in ids if x not in src]
            if bad:
                raise ValueError(f"{f}: нет в атласе — {', '.join(bad[:5])}")
            out[f] = list(dict.fromkeys(ids))[:cap]
        out["neighbors"] = [x for x in out["neighbors"] if x not in out["realms"]]
        out["route"] = []
        for x in (raw.get("route") or [])[:24]:
            if isinstance(x, str) and x in atlas.CITIES:
                out["route"].append(x)
            elif isinstance(x, (list, tuple)) and len(x) == 2 and LO0 < float(x[0]) < LO1 and LA0 < float(x[1]) < LA1:
                out["route"].append([round(float(x[0]), 2), round(float(x[1]), 2)])
            else:
                raise ValueError(f"route: не понимаю точку {x}")
        if len(out["route"]) == 1:
            out["cities"], out["route"] = list(dict.fromkeys(out["cities"] + [x for x in out["route"] if isinstance(x, str)])), []
        out.update(army=s("army", 26), count=s("count", 14))
        if not (out["realms"] or out["cities"] or out["route"]):
            raise ValueError("на карте ничего нет: добавьте realms, cities или route")
    for f in ("portrait", "portrait2"):   # [ключ кадра, центр x, центр y, радиус] в долях ширины и высоты
        v = raw.get(f)
        if isinstance(v, (list, tuple)) and len(v) == 4 and KEY.fullmatch(str(v[0])):
            out[f] = [v[0]] + [min(1.0, max(0.02, float(q))) for q in v[1:]]
    return out


def split(text: str, dur: float, share: float, count: int) -> tuple[float, str]:
    """Сколько секунд показывать карту и какой текст остаётся кадрам. (dur, "") — карта на всю сцену."""
    if share >= .99 or not count or dur * (1 - share) < 2.6:
        return dur, ""
    ends = [(m.end() / len(text) * dur, m.end()) for m in re.finditer(r"[.!?;:,—](?=\s)", text)]
    want = dur * share
    t, pos = min(ends, key=lambda e: abs(e[0] - want), default=(want, int(len(text) * share)))
    if abs(t - want) > 1.6 or dur - t < 2.4 or t < 3:
        t, pos = want, int(len(text) * share)
    return t, text[pos:].strip() or text


def layout(text: str, dur: float, spec: dict, count: int, low: float | None = None) -> tuple[list, int]:
    """Длины планов сцены и номер вставки среди них. Вставка бывает в начале, в середине и в конце."""
    if spec.get("at") == "middle" and spec["share"] < .99 and count:
        t, rest = split(text, dur, spec["start"], count)
        if rest and dur - t >= 3:
            head = cuts(text[:max(1, len(text) - len(rest))], t, min(count, spec["before"]), low)
            tail, at = layout(rest, dur - t, {"share": min(1.0, spec["share"] / (1 - spec["start"]))}, count - len(head), low)
            return head + tail, len(head) + at
    if spec.get("at") == "end" and spec["share"] < .99 and count and dur * (1 - spec["share"]) >= 2.6:
        t, rest = split(text, dur, 1 - spec["share"], count)
        if rest:
            head = cuts(text[:max(1, len(text) - len(rest))], t, count, low)
            return head + [dur - t], len(head)
    t, rest = split(text, dur, spec["share"], count)
    return [t] + (cuts(rest, dur - t, count, low) if rest else []), 0


def images_of(spec: dict) -> list:
    return [spec[f][0] for f in ("portrait", "portrait2") if spec.get(f)] + spec.get("insets", []) + ([spec["image"]] if spec.get("image") else [])


def fingerprint(spec: dict, dur: float, lang: str, imgdir: Path) -> str:
    st = [(k, int((imgdir / f"{k}.png").stat().st_mtime)) for k in images_of(spec) if (imgdir / f"{k}.png").exists()]
    lang = "ru" if lang == "ru" and spec["kind"] != "battle" else "en"
    return hashlib.sha1(json.dumps([ENGINE, spec, round(dur, 2), lang, st], sort_keys=True).encode()).hexdigest()[:12]


def render(spec: dict, dur: float, lang: str, imgdir: Path, out: Path) -> Path:
    """Запускает рисование отдельным процессом: память возвращается, панель не подвисает."""
    out.parent.mkdir(parents=True, exist_ok=True)
    job, tmp = out.with_suffix(".json"), out.with_suffix(".part.mp4")
    job.write_text(json.dumps({"spec": spec, "dur": dur, "lang": lang, "images": str(imgdir)}, ensure_ascii=False), "utf-8")
    r = subprocess.run([sys.executable, "-m", "studio.maps", str(job), str(tmp)], cwd=Path(__file__).parent.parent,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    job.unlink(missing_ok=True)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"карта: {r.stderr.strip()[-400:]}")
    os.replace(tmp, out)
    return out


# ====================================================================== рисование (только в отдельном процессе)
if __name__ == "__main__":
    from .maps_draw import main
    main(sys.argv[1], sys.argv[2])
