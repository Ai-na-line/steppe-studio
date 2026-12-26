"""Раскадровка: сцена разворачивается несколькими планами. Без внешних вызовов.

План 1 сцены — это сама сцена (image_prompt / motion_prompt), поэтому старые проекты и уже
нарисованные кадры остаются в силе. Дополнительные планы лежат в scene["shots"] и получают
ключи 001_2, 001_3… Файлы: images/<ключ>.png и clips/<ключ>.mp4."""
import re

from .smart import S, INT, _obj, words

MAX_SHOTS = 5
MIN_SLOT = 2.2      # план короче этого глаз не успевает прочитать
FAST = 1.6          # быстрый монтаж: sc["min_shot"] разрешает сцене планы короче обычных, но не короче этого
XFADE = 0.4         # наплыв между планами внутри сцены
PAUSE = 4.0         # самая длинная тишина после реплики: sc["pause"]
KEY_RE = re.compile(r"\d{3}(_[2-9])?")

SHOT = _obj({"beat": S, "image_prompt": S, "motion_prompt": S, "sound": S})
STORYBOARD_SCHEMA = _obj({"scenes": {"type": "array", "items": _obj({
    "n": INT, "sound": S, "shots": {"type": "array", "items": SHOT}})}})

STORYBOARD_PROMPT = """Ты — режиссёр монтажа документального канала: {angle}
Разверни каждую сцену в маленькую историю из {per} планов. План 1 уже есть (image_prompt и
motion_prompt сцены) — его НЕ повторяй. Придумай ещё ровно {extra} план(а) на сцену.

Правила:
- Планы идут по смыслу реплики диктора: завязка → действие или деталь → последствие.
- Меняй крупность и ракурс: после общего — средний или деталь, затем реакция или новый общий.
- Непрерывность: те же герои, одежда, погода, время суток и место, что в плане 1. Описывай их
  заново в каждом image_prompt: художник не видит соседних планов.
- Машины и сложные действия описывай по механике: что слева и справа, где цель, кто за что тянет, куда пойдёт
  движение. Камнемёт на верёвках: люди под коротким концом рычага со стороны цели, праща с камнем внизу с другой стороны.
- Соблюдай эпоху и style_bible. Без текста в кадре. Без крови, ран и страданий крупным планом:
  войну показывай через дым, следы, знамёна, лица, брошенные вещи.
- motion_prompt — 1-2 фразы (EN): одно ясное действие и одно движение камеры, выполнимое за 8 секунд.
- beat — что происходит, 3-7 слов по-русски. sound — звуки плана (EN), без музыки и речи.
- sound у сцены — звуки плана 1.
Верни JSON: {{"scenes": [{{"n": 1, "sound": "...", "shots": [{{"beat": "...", "image_prompt": "...",
"motion_prompt": "...", "sound": "..."}}]}}]}} — все сцены из входа, с теми же n.

STYLE: {style}
СЦЕНЫ:
{scenes}
"""


def key(n: int, s: int = 1) -> str:
    return f"{n:03d}" if s == 1 else f"{n:03d}_{s}"


def asset_key(k: str) -> str:
    """Ключ отпечатка: у главного плана — номер сцены, как в версии 4."""
    return k if "_" in k else str(int(k))


def number(v, lo: float, hi: float) -> float | None:
    """Число в границах или None, если это не число."""
    try:
        v = float(v)
    except (ValueError, TypeError):
        return None
    return min(hi, max(lo, v)) if v == v else None


def clean(raw) -> list:
    out = []
    for sh in raw if isinstance(raw, list) else []:
        if not isinstance(sh, dict) or not str(sh.get("image_prompt") or "").strip():
            continue
        out.append({f: str(sh.get(f) or "").strip() for f in ("beat", "image_prompt", "motion_prompt", "sound")})
        if (v := number(sh.get("vol"), 0, 4)) is not None:
            out[-1]["vol"] = v
    return out[:MAX_SHOTS - 1]


def of_scene(sc: dict) -> list:
    """Все планы сцены по порядку, начиная с главного."""
    first = {"beat": "", "image_prompt": sc.get("image_prompt", ""), "motion_prompt": sc.get("motion_prompt", ""),
             "sound": sc.get("sound", ""), **({"vol": sc["vol"]} if "vol" in sc else {})}
    return [{**sh, "n": sc["n"], "s": s, "key": key(sc["n"], s)}
            for s, sh in enumerate([first] + (sc.get("shots") or []), 1)]


def of_script(script: dict | None) -> list:
    return [sh for sc in (script or {}).get("scenes", []) for sh in of_scene(sc)]


def apply_storyboard(script: dict, data: dict) -> int:
    by_n = {r.get("n"): r for r in data.get("scenes") or []}
    added = 0
    for sc in script["scenes"]:
        r = by_n.get(sc["n"])
        if r:
            sc["shots"] = clean(r.get("shots"))
            sc["sound"] = str(r.get("sound") or sc.get("sound") or "")
            added += len(sc["shots"])
    return added


def flow_prompt(sh: dict) -> str:
    move = sh["motion_prompt"].strip().rstrip(".")
    sound = sh.get("sound", "").strip().rstrip(".") or "natural ambient sound"
    return (f"{move}. Single continuous shot, realistic cinematic footage, no text on screen. "
            f"Audio: {sound}. No music, no speech.")


def file_key(name: str) -> str | None:
    """scene-003-2.mp4, 003_2.png, scene_3.mp4 → 003_2 / 003. Иначе None."""
    m = re.fullmatch(r"(?:scene|сцена)?[-_ ]?0*(\d{1,3})(?:[-_ ]([1-9]))?(?:\s*\(\d+\))?",
                     name.rsplit(".", 1)[0].strip().lower())
    return key(int(m[1]), int(m[2] or 1)) if m and int(m[1]) else None


def cuts(text: str, dur: float, count: int, low: float | None = None) -> list:
    """Длины планов. Склейки притягиваются к концу фразы диктора, если он рядом. low — самый короткий план сцены."""
    low = low or MIN_SLOT
    count = max(1, min(count, int(dur / low)))
    total = len(text) or 1
    ends = [m.end() / total * dur for m in re.finditer(r"[.!?;:,—](?=\s)", text)]
    marks = [0.0]
    for i in range(1, count):
        want = dur * i / count
        near = min(ends, key=lambda e: abs(e - want), default=want)
        t = near if abs(near - want) <= 0.9 else want
        left = dur - (count - i) * low
        marks.append(min(max(t, marks[-1] + low), left))
    marks.append(dur)
    return [b - a for a, b in zip(marks, marks[1:])]


def hold(slots: list, pause: float, spare: bool, low: float | None = None) -> list:
    """Тишина после реплики: показываем план, которому не хватило места, а если такого нет — держим последний."""
    if pause <= 0:
        return slots
    return slots + [pause] if spare and pause >= (low or MIN_SLOT) else slots[:-1] + [slots[-1] + pause]


# ---------- титры (ASS: рисует libass внутри FFmpeg) ----------
def _t(sec: float) -> str:
    cs = max(0, int(round(sec * 100)))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(t: str) -> str:
    return re.sub(r"\s+", " ", str(t)).replace("\\", "/").replace("{", "(").replace("}", ")").strip()


ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,DejaVu Serif,82,&H00E6F0F5,&H00FFFFFF,&H00101418,&H90000000,1,0,0,0,100,100,2,0,1,3,3,5,220,220,60,1
Style: Chapter,DejaVu Serif,50,&H0055B4E6,&H00FFFFFF,&H00101418,&H90000000,1,0,0,0,100,100,3,0,1,3,2,7,110,110,90,1
Style: Sub,DejaVu Sans,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,220,220,70,1
Style: End,DejaVu Serif,54,&H00E6F0F5,&H00FFFFFF,&H00101418,&H90000000,0,0,0,0,100,100,1,0,1,2,2,5,200,200,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass(events: list) -> str:
    """events: (начало, конец, стиль, текст или список строк)."""
    rows = []
    for a, b, style, text in events:
        if style == "Raw":                       # готовая разметка: плашка «Подписаться»
            rows.append(f"Dialogue: 1,{_t(a)},{_t(b)},Sub,,0,0,0,,{text}")
            continue
        body = r"\N".join(_esc(x) for x in (text if isinstance(text, list) else [text]))
        fade = "" if style == "Sub" else r"{\fad(500,500)}"
        rows.append(f"Dialogue: 0,{_t(a)},{_t(b)},{style},,0,0,0,,{fade}{body}")
    return ASS_HEAD + "\n".join(rows) + "\n"


# ---------- призыв подписаться ----------
CTA = {  # язык: (кнопка, после нажатия, просьба о комментарии, строка в конце)
    "en": ("SUBSCRIBE", "SUBSCRIBED", "Your view? Write it in the comments", "Subscribe and hit the bell for the next story"),
    "ru": ("ПОДПИСАТЬСЯ", "ВЫ ПОДПИСАНЫ", "А как думаете вы? Напишите в комментариях", "Подпишитесь и нажмите на колокольчик"),
    "kk": ("ЖАЗЫЛУ", "ЖАЗЫЛДЫҢЫЗ", "Сіз қалай ойлайсыз? Пікір жазыңыз", "Жазылып, қоңырауды басыңыз"),
    "tr": ("ABONE OL", "ABONE OLUNDU", "Siz ne düşünüyorsunuz? Yorumlara yazın", "Abone olun ve zile dokunun"),
    "es": ("SUSCRÍBETE", "SUSCRITO", "¿Qué opinas? Escríbelo en los comentarios", "Suscríbete y activa la campana"),
    "hu": ("FELIRATKOZÁS", "FELIRATKOZVA", "Mit gondolsz? Írd meg kommentben", "Iratkozz fel, és kapcsold be a csengőt"),
}
BELL = ("m 24 2 b 21 2 20 4 20 7 b 12 9 9 16 9 24 l 9 34 l 4 40 l 44 40 l 39 34 l 39 24 b 39 16 36 9 28 7 b 28 4 27 2 24 2 "
        "m 18 43 b 18 47 21 49 24 49 b 27 49 30 47 30 43 l 18 43")
GOLD, INK, CREAM = "&H1ECDFF&", "&H14100C&", "&HE6F0F5&"          # цвета ASS: синий, зелёный, красный


def _box(w: int, h: int, r: int) -> str:
    k = r * .45
    return (f"m {r} 0 l {w - r} 0 b {w - k:.0f} 0 {w} {k:.0f} {w} {r} l {w} {h - r} b {w} {h - k:.0f} {w - k:.0f} {h} {w - r} {h} "
            f"l {r} {h} b {k:.0f} {h} 0 {h - k:.0f} 0 {h - r} l 0 {r} b 0 {k:.0f} {k:.0f} 0 {r} 0")


def _wide(text: str, size: int) -> int:
    return round(len(text) * size * .68)


UNDER_LABEL = 215       # ниже названия карты, которое стоит в верхнем углу


def subscribe(at: float, lang: str, x: int = 0, y: int = 130, sec: float = 5.0) -> list:
    """Кнопка выезжает справа, «нажимается», звонит колокольчик. Своя, без логотипа YouTube. x — центр; 0 — правый верхний угол."""
    word, done, *_ = CTA.get(lang, CTA["en"])
    bw = max(_wide(word, 36), _wide(done, 36)) + 60
    w = bw + 110
    x = x or 1920 - 70 - w // 2
    end, tap = at + sec, 1500
    go = lambda dx: rf"\an5\move({x + dx + w + 200},{y},{x + dx},{y},0,350)\fad(0,300)"      # noqa: E731
    off = r"\bord0\shad0"
    btn, bell = (bw - w) // 2 + 16, w // 2 - 52
    press = rf"\t({tap},{tap + 110},\fscx92\fscy92)\t({tap + 110},{tap + 260},\fscx100\fscy100)"
    ring = "".join(rf"\t({tap + 300 + i * 90},{tap + 390 + i * 90},\frz{a})" for i, a in enumerate((18, -16, 13, -10, 6, 0)))
    row = lambda a, b, tags, body: (a, b, "Raw", "{" + tags + "}" + body)      # noqa: E731
    t = at + tap / 1000 + .18
    still = rf"\an5\pos({x + btn},{y})"
    return [
        row(at, end, go(0) + rf"\bord2\shad0\3c{GOLD}\1c{INK}\1a&H28&\p1", _box(w, 92, 24)),
        row(at, end, go(btn) + off + rf"\1c{GOLD}{press}\t({tap + 110},{tap + 300},\1c&HC8D2D7&)\p1", _box(bw, 64, 16)),
        row(at, t, go(btn).replace(r"\fad(0,300)", "") + off + rf"\b1\fs36\1c{INK}{press}", _esc(word)),
        row(t, end, still + r"\fad(0,300)" + off + rf"\b1\fs36\1c{INK}", _esc(done)),
        row(at, end, go(bell) + off + rf"\1c{GOLD}{ring}\p1", BELL),
    ]


def ask(at: float, text: str, sec: float = 5.0, y: int = 130) -> list:
    """Вопрос зрителям в правом верхнем углу; y — середина плашки по высоте."""
    text = _esc(text)
    size = 34 if len(text) <= 44 else 28
    w = min(_wide(text, size) + 40, 1300)
    x = 1920 - 70 - w // 2
    go = rf"\an5\move({x + w + 200},{y},{x},{y},0,350)\fad(0,300)"
    return [(at, at + sec, "Raw", "{" + go + rf"\bord2\shad0\3c{GOLD}\1c{INK}\1a&H28&\p1" + "}" + _box(w, 84, 22)),
            (at, at + sec, "Raw", "{" + go + rf"\bord0\shad0\fs{size}\1c{CREAM}" + "}" + text)]


def question(seo: dict, lang: str) -> str:
    """Короткий вопрос из закреплённого комментария; длинный не поместится, тогда общий."""
    m = re.search(r"[^.!?\n]*\?", (seo or {}).get("pinned_comment") or "")
    q = m[0].strip() if m else ""
    return q if 10 <= len(q) <= 64 else CTA.get(lang, CTA["en"])[2]


def outro(lang: str, credits: list, ask_text: str, sec: float) -> list:
    """Конец ролика: вопрос и кнопка сверху, середина пустая под подсказки YouTube, титры снизу."""
    say = lambda y, size, col, text: (0.3, sec - .3, "Raw", "{" + rf"\an5\pos(960,{y})\fad(500,500)\bord2\shad0\fs{size}\1c{col}" + "}" + _esc(text))  # noqa: E731
    small = " · ".join(_esc(x) for x in credits if x.strip())
    return [say(110, 50, CREAM, ask_text), say(178, 32, GOLD, CTA.get(lang, CTA["en"])[3]),
            say(1010, 26 if len(small) < 110 else 20, CREAM, small)] + subscribe(0.6, lang, 960, 262, sec - 1.0)


def srt_events(srt: str) -> list:
    def sec(x):
        h, m, s = x.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    out = []
    for block in srt.strip().split("\n\n"):
        ls = block.strip().split("\n")
        if len(ls) >= 3:
            a, b = ls[1].split(" --> ")
            out.append((sec(a), sec(b), "Sub", " ".join(ls[2:])))
    return out


def warn_long(script: dict) -> list:
    """Сцены, где планов меньше, чем нужно на длину реплики (один план тянулся бы дольше 8 секунд)."""
    return [sc["n"] for sc in script["scenes"]
            if words(sc["narration"]) / 2.5 / (1 + len(sc.get("shots") or [])) > 8]
