"""Shorts: короткий вертикальный ролик-приманка из готового фильма. Текст пишет модель и сама же сверяет его со сценами,
рисует и сводит звук сервер, бесплатно. Рисование — в shorts_draw, отдельным процессом."""
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import edge_tts

from .smart import S, _obj

RATE = os.getenv("SHORTS_RATE", "+8%")
GAP, HOLD = .1, 1.7                 # пауза между репликами и сколько держим последний экран
BOOL = {"type": "boolean"}
SCHEMA = _obj({"title": S, "why": S, "question": S, "hashtags": {"type": "array", "items": S},
               "beats": {"type": "array", "items": _obj({"say": S, "big": S, "shot": S, "alt": S})}})
PROMPT = """Ты делаешь YouTube Shorts для канала: {angle}
Short приводит зрителя на полный фильм «{film}». Язык текста: {lang}.

Возьми ОДНУ историю из сцен ниже: ту, где есть столкновение, ошибка или поворот. Не пересказывай весь фильм.
История может идти через 2-3 соседние сцены: так в ней хватит и событий, и разных кадров.
{used}
Short — это 8-11 экранов по 1-3 секунды, всего 45-75 слов. Диктор читает экран, слова появляются вместе с голосом.
- Экран 1: крючок до 8 слов, странный или страшный факт. Без «знаете ли вы», без приветствий.
- Дальше каждый экран — одна короткая фраза, 3-9 слов, которая тянет к следующей. Простые слова, живая речь, действительный залог.
- Середина: поворот. Предпоследний экран: чем кончилось или что поставлено на кон.
- Последний экран: вопрос зрителю, на который отвечают одним-двумя словами или именем. Он же в question.
  Ответ не должен звучать в самом ролике: спрашивай мнение («Who was to blame?») или то, что раскроет только фильм.
- ТОЛЬКО факты из сцен: ни новых чисел, дат, имён, мотивов, ни преувеличений. Где в сцене «говорят» или «считается», оставь оговорку.
big — самое сильное слово или два подряд из say, буква в букву. У каждого экрана.
shot — ключ кадра из списка, который показывает именно это. На каждом экране НОВЫЙ кадр, повторять нельзя:
  зритель сразу замечает одну и ту же картинку. alt — второй подходящий кадр, другой, на случай повтора.
Первому экрану — кадр с одним крупным героем.
title — до 60 знаков, честный, с интригой. hashtags — 3 штуки, без решётки. why — по-русски, до 15 слов: чем цепляет.

Сцены и их кадры:
{scenes}
Верни JSON: {{"title": "...", "why": "...", "question": "...", "hashtags": ["..."], "beats": [{{"say": "...", "big": "...", "shot": "006_2", "alt": "007"}}]}}"""
CHECK_SCHEMA = _obj({"lines": {"type": "array", "items": _obj({"n": {"type": "integer"}, "ok": BOOL, "why": S})}})
CHECK_PROMPT = """Ты придирчивый историк. Ниже проверенный текст фильма и фразы короткого ролика по нему.
Для каждой фразы реши: всё ли в ней прямо следует из текста фильма? ok=false, если появилось новое число, имя, причина, оценка
или исчезла важная оговорка («говорят», «возможно»). Вопрос зрителю — ok, если в нём нет ложного утверждения
и ответ на него ещё не прозвучал в предыдущих фразах.
why — по-русски, коротко, только для ok=false; иначе пустая строка.

Текст фильма:
{film}

Фразы:
{lines}
Верни JSON: {{"lines": [{{"n": 1, "ok": true, "why": ""}}]}} — все фразы по порядку."""
FULL = {"en": "Full story on the channel", "ru": "Полная история на канале", "kk": "Толық тарихы арнада",
        "tr": "Hikâyenin tamamı kanalda", "es": "La historia completa en el canal", "hu": "A teljes történet a csatornán"}


def norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w).casefold()


def frames(want: list[tuple], have: set) -> list[tuple]:
    """Раздаёт экранам кадры без повторов: [(основной, запасной)] → [(кадр, какой раз он в ролике)].

    Занятый кадр меняем на запасной, потом на свободный из той же сцены. Если их нет, один раз показываем
    прежний кадр другим планом, а дальше берём свободный из сцен этой же истории. Чужие сцены не трогаем: там могут быть
    другой народ и другой год."""
    named = {k[:3] for pair in want for k in pair if k in have}
    order, out, used = sorted(k for k in have if not named or k[:3] in named), [], {}
    for shot, alt in want:
        near = shot if shot in have else alt if alt in have else shot[:3] if shot[:3] in have else out[-1][0] if out else order[0]
        n, prev = int(near[:3]), out[-1][0] if out else ""
        free = [k for k in order if k not in used]
        pick = next((k for k in (shot, alt) if k in free), None) or next((k for k in free if k[:3] == near[:3]), None)
        if not pick and used.get(near) == 1 and near != prev:
            pick = near
        if not pick:
            pick = min(free, key=lambda k: (abs(int(k[:3]) - n), k), default=None) or min((k for k in order if k != prev), key=lambda k: used[k], default=near)
        out.append((pick, used.get(pick, 0)))
        used[pick] = used.get(pick, 0) + 1
    return out


def clean(data: dict, have: set, strict: bool = False) -> dict:
    """Приводит ответ модели к виду, который можно рисовать. Бросает ValueError, если ролик не получится.
    strict — первые попытки: просим полную историю, а не семь коротких экранов."""
    beats, want = [], []
    for b in data["beats"]:
        say = re.sub(r"\s+", " ", b["say"]).strip()
        words = say.split()
        if not words:
            continue
        if len(words) > 14:
            raise ValueError(f"слишком длинный экран: «{say}»")
        big = [norm(w) for w in b["big"].split() if norm(w)][:3]
        ws = [norm(w) for w in words]
        at = next((i for i in range(len(ws)) if big and ws[i:i + len(big)] == big), None)
        if at is None:                                             # не нашли — выделяем самое длинное слово
            at, big = max(range(len(ws)), key=lambda i: len(ws[i])), [0]
        want.append(tuple(str(b.get(k) or "").strip().replace("-", "_") for k in ("shot", "alt")))
        beats.append({"say": say, "big": [at, at + len(big)]})
    got = frames(want, have)
    if strict and len({k for k, _ in got}) < min(len(beats), len(have)) - 2:
        raise ValueError("мало разных кадров: возьми историю через 2-3 соседние сцены и дай каждому экрану свой кадр")
    for b, (shot, again) in zip(beats, got):
        b.update(shot=shot, again=again)
    n = sum(len(b["say"].split()) for b in beats)
    if not (8 if strict else 6) <= len(beats) <= 13 or not (42 if strict else 30) <= n <= 95:
        raise ValueError(f"не тот размер: экранов {len(beats)}, слов {n}, а нужно 8-11 экранов и 45-75 слов")
    tags = [re.sub(r"[^\w]", "", t) for t in data["hashtags"]]
    return {"title": data["title"].strip()[:95], "why": data["why"].strip(), "question": data["question"].strip(),
            "hashtags": [t for t in tags if t][:4], "beats": beats}


def describe(s: dict) -> str:
    """Описание под Short: вопрос, ссылка на фильм и метки."""
    return "\n".join(x for x in (s["question"], "", " ".join("#" + t for t in [*s["hashtags"], "Shorts"])) if x is not None).strip()


async def speak(text: str, voice: str, out: Path) -> list:
    """Голос и время каждого слова: [[начало, конец, слово]]."""
    kw = {"boundary": "WordBoundary"} if "boundary" in inspect.signature(edge_tts.Communicate.__init__).parameters else {}
    marks, sound = [], b""
    async for c in edge_tts.Communicate(text, voice, rate=RATE, **kw).stream():
        if c["type"] == "audio":
            sound += c["data"]
        elif c["type"] == "WordBoundary":
            marks.append([c["offset"] / 1e7, (c["offset"] + c["duration"]) / 1e7, c["text"]])
    if len(sound) < 500:
        raise RuntimeError("edge-tts вернул пустой звук")
    out.write_bytes(sound)
    return marks


def times(words: list[str], marks: list, dur: float) -> list[float]:
    """Когда появляется каждое слово экрана. Диктор может делить слова иначе, поэтому сверяем по буквам."""
    if not marks:
        total, at, out = sum(len(w) + 1 for w in words), 0, []
        for w in words:
            out.append(round(dur * at / total, 3))
            at += len(w) + 1
        return out
    line = "".join(norm(m[2]) for m in marks)
    if line != "".join(map(norm, words)):                          # числа прочитаны словами и т. п.: делим по длине
        a, b = marks[0][0], marks[-1][1]
        return [round(a + x, 3) for x in times(words, [], b - a)]
    out, pos, i, start = [], 0, 0, 0
    for w in words:
        while i < len(marks) - 1 and start + len(norm(marks[i][2])) <= pos:
            start += len(norm(marks[i][2]))
            i += 1
        out.append(round(marks[i][0], 3))
        pos += len(norm(w))
    return out


def timeline(beats: list, said: list) -> list:
    """said: [(метки слов, длина звука)] → экраны с началом, длиной и временем слов; cut — сколько тишины срезать в начале."""
    out, t = [], 0.
    for i, (b, (marks, dur)) in enumerate(zip(beats, said)):
        words = b["say"].split()
        cut = max(0., marks[0][0] - .06) if marks else 0.
        end = (marks[-1][1] if marks else dur) - cut
        ln = max(1.15, end + GAP) + (HOLD if i == len(beats) - 1 else 0)
        out.append({**b, "words": words, "at": [max(0., round(x - cut, 3)) for x in times(words, marks, dur)],
                    "start": round(t, 3), "dur": round(ln, 3), "cut": round(cut, 3), "voice": round(end + .06, 3)})
        t += ln
    return out


def render(job: dict, out: Path) -> Path:
    path, tmp = out.with_suffix(".json"), out.with_suffix(".part.mp4")
    path.write_text(json.dumps(job), "utf-8")
    low = ["nice", "-n", "15"] if shutil.which("nice") and os.name == "posix" else []
    r = subprocess.run([*low, sys.executable, "-m", "studio.shorts_draw", str(path), str(tmp)], cwd=Path(__file__).parent.parent,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    path.unlink(missing_ok=True)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"рисование Shorts: {r.stderr.strip()[-400:]}")
    os.replace(tmp, out)
    return out
