"""Раскадровка: сцена разворачивается несколькими планами. Без внешних вызовов.

План 1 сцены — это сама сцена (image_prompt / motion_prompt), поэтому старые проекты и уже
нарисованные кадры остаются в силе. Дополнительные планы лежат в scene["shots"] и получают
ключи 001_2, 001_3… Файлы: images/<ключ>.png и clips/<ключ>.mp4."""
import re

from .smart import S, INT, _obj, words

MAX_SHOTS = 5
MIN_SLOT = 2.2      # план короче этого глаз не успевает прочитать
XFADE = 0.4         # наплыв между планами внутри сцены
KEY_RE = re.compile(r"\d{3}(_[2-9])?")

SHOT = _obj({"beat": S, "image_prompt": S, "motion_prompt": S, "sound": S})
STORYBOARD_SCHEMA = _obj({"scenes": {"type": "array", "items": _obj({
    "n": INT, "sound": S, "shots": {"type": "array", "items": SHOT}})}})

STORYBOARD_PROMPT = """Ты — режиссёр монтажа исторического документального канала: {angle}
Разверни каждую сцену в маленькую историю из {per} планов. План 1 уже есть (image_prompt и
motion_prompt сцены) — его НЕ повторяй. Придумай ещё ровно {extra} план(а) на сцену.

Правила:
- Планы идут по смыслу реплики диктора: завязка → действие или деталь → последствие.
- Меняй крупность и ракурс: после общего — средний или деталь, затем реакция или новый общий.
- Непрерывность: те же герои, одежда, погода, время суток и место, что в плане 1. Описывай их
  заново в каждом image_prompt: художник не видит соседних планов.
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


def clean(raw) -> list:
    out = []
    for sh in raw if isinstance(raw, list) else []:
        if not isinstance(sh, dict) or not str(sh.get("image_prompt") or "").strip():
            continue
        out.append({f: str(sh.get(f) or "").strip() for f in ("beat", "image_prompt", "motion_prompt", "sound")})
    return out[:MAX_SHOTS - 1]


def of_scene(sc: dict) -> list:
    """Все планы сцены по порядку, начиная с главного."""
    first = {"beat": "", "image_prompt": sc.get("image_prompt", ""), "motion_prompt": sc.get("motion_prompt", ""),
             "sound": sc.get("sound", "")}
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


def cuts(text: str, dur: float, count: int) -> list:
    """Длины планов. Склейки притягиваются к концу фразы диктора, если он рядом."""
    count = max(1, min(count, int(dur / MIN_SLOT)))
    total = len(text) or 1
    ends = [m.end() / total * dur for m in re.finditer(r"[.!?;:,—](?=\s)", text)]
    marks = [0.0]
    for i in range(1, count):
        want = dur * i / count
        near = min(ends, key=lambda e: abs(e - want), default=want)
        t = near if abs(near - want) <= 0.9 else want
        left = dur - (count - i) * MIN_SLOT
        marks.append(min(max(t, marks[-1] + MIN_SLOT), left))
    marks.append(dur)
    return [b - a for a, b in zip(marks, marks[1:])]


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
        body = r"\N".join(_esc(x) for x in (text if isinstance(text, list) else [text]))
        fade = "" if style == "Sub" else r"{\fad(500,500)}"
        rows.append(f"Dialogue: 0,{_t(a)},{_t(b)},{style},,0,0,0,,{fade}{body}")
    return ASS_HEAD + "\n".join(rows) + "\n"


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
