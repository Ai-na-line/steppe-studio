"""«Мозги» конвейера без внешних вызовов: схемы ответов, промпты, проверка сценария,
оценка видео в поиске, главы для YouTube, отпечатки (хэши) для поиска устаревших файлов."""
import hashlib
import math
import re
from datetime import datetime, timezone


def _obj(props: dict) -> dict:
    """Объект JSON-схемы: все поля обязательны, лишних нет (так требует структурированный вывод)."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


S = {"type": "string"}
SL = {"type": "array", "items": S}
INT = {"type": "integer"}

SUMMARY_SCHEMA = _obj({
    "topic": S, "summary": S, "structure": SL,
    "key_facts": {"type": "array", "items": _obj({
        "fact": S, "date_or_place": S, "confidence": {"type": "string", "enum": ["high", "medium", "low"]}})},
    "people": SL, "why_it_works": SL, "gaps": SL, "sources_to_verify": SL,
})

SCENE = _obj({"n": INT, "chapter": S, "narration": S, "image_prompt": S, "motion_prompt": S})
SCRIPT_SCHEMA = _obj({
    "title": S, "title_ru": S, "description": S, "tags": SL, "hook": S, "style_bible": S,
    "scenes": {"type": "array", "items": SCENE}, "fact_check": SL,
})

REVIEW_SCHEMA = _obj({
    "score": INT, "hook_score": INT, "verdict": S,
    "issues": {"type": "array", "items": _obj({"scene": INT, "kind": {"type": "string", "enum": [
        "hook", "retention", "fact", "clarity", "length", "visual", "style"]}, "problem": S, "fix": S})},
    "fact_flags": {"type": "array", "items": _obj({"scene": INT, "claim": S, "verdict": {
        "type": "string", "enum": ["supported", "unsupported", "disputed"]}, "note": S})},
    "revised_scenes": {"type": "array", "items": SCENE},
    "revised_hook": S,
})

TRANSLATE_SCHEMA = _obj({"lines": SL})

SEO_SCHEMA = _obj({
    "titles": SL, "description": S, "tags": SL, "hashtags": SL, "pinned_comment": S, "thumbnail_text": SL,
    "chapters": {"type": "array", "items": _obj({"chapter": S, "title": S})},
})

# ---------- промпты ----------
SUMMARY_PROMPT = """Ты — исследователь для документального YouTube-канала.
Посмотри это видео и верни JSON:
{
 "topic": "о чём видео в 1 фразе",
 "summary": "сводка 8-12 предложений на русском",
 "structure": ["как устроен ролик: блоки по порядку с примерными таймкодами"],
 "key_facts": [{"fact": "факт", "date_or_place": "...", "confidence": "high|medium|low"}],
 "people": ["ключевые личности"],
 "why_it_works": ["почему ролик набрал просмотры: хук, подача, визуал"],
 "gaps": ["что в видео упущено или подано спорно — наш шанс сделать лучше"],
 "sources_to_verify": ["какие первоисточники/книги стоит проверить"]
}"""

SCRIPT_PROMPT = """Ты — сценарист канала: {angle}
Ниже исследование чужого ролика. НЕ пересказывай его: сделай ОРИГИНАЛЬНЫЙ сценарий
со своим углом (угол канала и то, что упущено в gaps). Опирайся только на факты
с confidence high/medium; всё сомнительное либо убери, либо подай как версию («по одной из хроник…»)
и внеси в fact_check. Не выдумывай цитаты, числа войск и даты.
Язык озвучки — английский. Длительность ~{minutes} мин. СТРОГО {n_scenes} сцен (±3):
каждая сцена = один клип 6-12 сек, текст диктора на сцену — 15-30 слов (не больше!).

Удержание зрителя:
- Сцены 1-2 — хук: конфликт или загадка в первой же фразе, обещание, что зритель узнает к концу.
- Каждые 5-7 сцен — «открытая петля» (вопрос, который раскроется позже) и смена ракурса/места.
- Сцены группируй в 4-7 глав (поле chapter — короткое название главы на английском, одинаковое у сцен одной главы).
- После первой раскрытой петли (примерно треть ролика) — одна короткая просьба подписаться, вплетённая в рассказ и связанная
  с тем, что будет дальше. Не раньше: сначала зритель должен получить пользу.
- Финал — ответ на вопрос из хука, один конкретный вопрос зрителям, на который хочется ответить в комментариях,
  и короткое приглашение подписаться и включить колокольчик, без клише и без выпрашивания.

Визуал: style_bible — единый стиль (эпоха, палитра, свет, оптика, одежда, оружие, типажи).
image_prompt — детальный кадр (EN), чередуй общие, средние и крупные планы, без текста на кадре.
motion_prompt — 1-2 фразы движения камеры и объектов (EN) для Veo/Flow.

Верни JSON:
{{
 "title": "кликабельное, но честное название (EN, до 70 символов)",
 "title_ru": "перевод названия",
 "description": "описание для YouTube (EN), 3-5 предложений",
 "tags": ["..."],
 "hook": "первые 2 фразы ролика",
 "style_bible": "...",
 "scenes": [{{"n": 1, "chapter": "...", "narration": "...", "image_prompt": "...", "motion_prompt": "..."}}],
 "fact_check": ["утверждения сценария, которые надо перепроверить перед публикацией"]
}}

ИССЛЕДОВАНИЕ:
{research}
"""

REVIEW_PROMPT = """Ты — шеф-редактор документального YouTube-канала: {angle}
Проверь сценарий ниже против исследования и оцени жёстко, как перед публикацией.

1. score (0-10) — общая готовность; hook_score (0-10) — удержит ли первые 15 секунд.
2. issues — конкретные проблемы: слабый хук, провисания удержания, повторы, слишком длинные
   реплики (> 30 слов), однообразные кадры, расхождение со style_bible. У каждой — как исправить.
3. fact_flags — КАЖДОЕ фактическое утверждение (дата, число, имя, событие) сверь с исследованием:
   supported — есть в key_facts с high/medium; unsupported — в исследовании нет; disputed — противоречит
   или low confidence. note — почему.
4. revised_scenes — только сцены, которые надо переписать (с тем же n и всеми полями), чтобы убрать
   проблемы: усилить хук, сократить, убрать или смягчить неподтверждённые факты. Не трогай хорошие сцены.
   Не меняй число сцен.
5. revised_hook — улучшенный hook (или тот же, если он уже сильный).
6. verdict — 1-2 предложения по-русски: что главное было не так и что исправлено.
Все тексты, кроме verdict, problem, fix и note, — на английском.

ИССЛЕДОВАНИЕ:
{research}

СЦЕНАРИЙ:
{script}
"""

TRANSLATE_PROMPT = """Переведи реплики диктора исторического документального ролика на язык: {lang}.
Сохраняй имена и термины в принятой для этого языка форме, стиль — живой дикторский,
длина каждой строки — примерно как у оригинала (под неё уже подогнано видео).
Верни JSON: {{"lines": ["перевод 1", "перевод 2", ...]}} — строго {count} строк, по одной на каждую входную, в том же порядке.
ВХОД:
{lines}"""

TO_ENGLISH_PROMPT = """Сценарий исторического документального ролика читает диктор на английском, а автор правит его на русском.
В каждой записи: english — нынешняя английская реплика, was — её прежний русский текст, now — новый русский текст автора.
Напиши новую английскую реплику, которая говорит ровно то, что now: ничего не добавляй, не смягчай и не исправляй факты.
Где смысл не изменился, сохраняй слова из english. Стиль — живой дикторский, короткие фразы, до 30 слов.
Имена и термины — в принятой в английском форме (Genghis Khan, Jochi, Kazakh Khanate).
Верни JSON: {{"lines": ["реплика 1", "реплика 2", ...]}} — строго {count} строк, в том же порядке.
ВХОД:
{items}"""

SEO_PROMPT = """Ты — специалист по YouTube SEO для канала: {angle}
Подготовь публикацию ролика на языке: {lang}. Всё пиши на этом языке.
- titles: 5 вариантов названия 40-60 символов: честные, с интригой, главный поисковый запрос в первых 40 знаках. Первый — лучший.
- description: 3-4 абзаца, 150-300 слов живым языком. Первые 150 символов видны в поиске: в них обещание ролика и главный запрос.
  Без глав, хэштегов, ссылок и просьб подписаться: их добавит программа.
- tags: 12-20 тегов только по теме ролика, первый — точный главный запрос, дальше от узких к широким.
- hashtags: ровно 3, без пробелов: событие или герой, эпоха, history на языке ролика.
- pinned_comment: комментарий от канала. Сначала один вопрос до 60 знаков, на который можно ответить с ходу и у которого
  нет единственного верного ответа, потом одна фраза, почему спрашиваем. Без вражды между народами и религиями.
- thumbnail_text: 3 варианта крупной надписи на превью, 2-4 слова, не повторяют название.
- chapters: для каждой главы из списка — chapter (как во входе, без изменений) и title (название главы на {lang}, до 40 символов).

Название (EN): {title}
Описание (EN): {description}
Теги (EN): {tags}
Главы: {chapters}
Сценарий кратко: {gist}
"""


# ---------- сценарий ----------
def words(t: str) -> int:
    return len(re.findall(r"\S+", t or ""))


def scenes_for(minutes: int) -> int:
    return max(6, round(minutes * 60 / 10))


def normalize_script(s: dict) -> dict:
    """Приводит сценарий к рабочему виду: нумерация 1..N, обязательные поля, главы по умолчанию,
    предупреждения о слишком длинных/коротких репликах."""
    if not isinstance(s, dict) or not isinstance(s.get("scenes"), list) or not s["scenes"]:
        raise ValueError("В сценарии нет сцен")
    for k in ("title", "title_ru", "description", "hook", "style_bible"):
        s[k] = str(s.get(k) or "")
    s["tags"] = [str(x) for x in s.get("tags") or []]
    s["fact_check"] = [str(x) for x in s.get("fact_check") or []]
    if "pronounce" in s:                # как читать имена: {"Otrar": "Oh-trar"}
        own = s.pop("pronounce")
        if isinstance(own, dict) and own:
            s["pronounce"] = {str(k).strip()[:60]: str(v).strip()[:120] for k, v in list(own.items())[:200] if str(k).strip() and str(v or "").strip()}
    chapter = "Intro"
    warnings = []
    for i, sc in enumerate(s["scenes"], 1):
        if not isinstance(sc, dict):
            raise ValueError(f"Сцена {i}: ожидался объект")
        sc["n"] = i
        for k in ("narration", "image_prompt", "motion_prompt"):
            sc[k] = str(sc.get(k) or "").strip()
        if not sc["narration"]:
            raise ValueError(f"Сцена {i}: пустой текст диктора")
        if "shots" in sc:
            from .shots import clean
            sc["shots"] = clean(sc["shots"])
        if "min_shot" in sc:
            from .shots import FAST, MIN_SLOT
            try:
                sc["min_shot"] = min(MIN_SLOT, max(FAST, float(sc["min_shot"])))
            except (ValueError, TypeError):
                sc.pop("min_shot")
        from .shots import PAUSE, number
        for k, hi in (("pause", PAUSE), ("vol", 4)):
            if k in sc and (v := number(sc.pop(k), 0, hi)) is not None:
                sc[k] = v
        if sc.get("map"):
            from .maps import normalize
            try:
                sc["map"] = normalize(sc["map"])
            except (ValueError, TypeError) as e:
                raise ValueError(f"Сцена {i}, карта: {e}")
        else:
            sc.pop("map", None)
        if sc.get("cite"):
            from .cite import clean as clean_cite
            try:
                sc["cite"] = clean_cite(sc["cite"])
            except ValueError as e:
                raise ValueError(f"Сцена {i}, цитата: {e}")
        else:
            sc.pop("cite", None)
        if "sources" in sc:
            sc["sources"] = [{k: str(x.get(k) or "")[:600] for k in ("claim", "title", "url", "note")} for x in sc["sources"] or [] if isinstance(x, dict)][:20]
        chapter = str(sc.get("chapter") or chapter).strip() or chapter
        sc["chapter"] = chapter
        w = words(sc["narration"])
        if w > 34:
            warnings.append(f"Сцена {i}: {w} слов — длинновато для одного клипа (лучше ≤ 30)")
        elif w < 6:
            warnings.append(f"Сцена {i}: всего {w} слов")
    s["warnings"] = warnings
    s["est_seconds"] = round(sum(words(sc["narration"]) for sc in s["scenes"]) / 2.5)  # ~150 слов/мин
    return s


def apply_review(script: dict, review: dict) -> tuple[dict, int]:
    """Подставляет переписанные сцены и хук из редактуры. Возвращает (сценарий, сколько сцен изменено)."""
    by_n = {sc["n"]: sc for sc in script["scenes"]}
    changed = 0
    for r in review.get("revised_scenes") or []:
        n = r.get("n")
        if n in by_n and r.get("narration"):
            old = by_n[n]
            if old.get("cite"):     # слова первоисточника редактор не переписывает
                continue
            for k in ("narration", "image_prompt", "motion_prompt", "chapter"):
                if r.get(k):
                    old[k] = r[k]
            old.pop("shots", None)  # планы снимали старый текст — раскадровку надо сделать заново
            changed += 1
    if review.get("revised_hook"):
        script["hook"] = review["revised_hook"]
    return script, changed


# ---------- отпечатки ----------
def fp(*parts) -> str:
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:12]


def take_translations(script: dict, langs: list[str]) -> dict[str, dict[str, str]]:
    """Вынимает из сцен поля narration_<язык> и собирает кэш переводов: отпечаток английской
    реплики → перевод. Из сцен поля убираются, чтобы после правки не остался старый перевод."""
    out: dict[str, dict[str, str]] = {}
    for sc in script["scenes"]:
        for lang in langs:
            for k in ("narration", "chapter"):
                t = sc.pop(f"{k}_{lang}", None)
                if isinstance(t, str) and t.strip():
                    out.setdefault(lang, {})[fp(sc[k])] = t.strip()
    return out


def image_fp(script: dict, sc: dict) -> str:
    return fp(script.get("style_bible", ""), sc.get("image_prompt", ""))


# ---------- поиск ----------
def _iso_dur(d: str) -> int:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def score_videos(items: list, subs: dict, now: datetime | None = None) -> list:
    """Умная сортировка: не просто «больше просмотров», а «быстро набирает и обгоняет свой канал».
    views_per_day — темп; outlier — во сколько раз просмотры больше подписчиков канала
    (видео-«выброс» значит, что зашла тема и подача, а не размер канала)."""
    now = now or datetime.now(timezone.utc)
    for v in items:
        try:
            pub = datetime.fromisoformat(v["published_at"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            pub = now
        days = max((now - pub).days, 1)
        v["days"] = days
        v["views_per_day"] = round(v["views"] / days)
        s = subs.get(v.get("channel_id"), 0)
        v["subs"] = s
        v["outlier"] = round(v["views"] / s, 1) if s else None
        v["seconds"] = _iso_dur(v.get("duration", ""))
        v["is_short"] = v["seconds"] <= 70
        eng = (v.get("likes", 0) + 3 * v.get("comments", 0)) / max(v["views"], 1)
        v["score"] = round(math.log10(v["views_per_day"] + 1) * 10
                           + math.log2(min(v["outlier"] or 1, 50) + 1) * 4
                           + min(eng * 400, 10)
                           - (15 if v["is_short"] else 0), 1)
    return sorted(items, key=lambda x: -x["score"])


# ---------- главы ----------
def _clock(t: float) -> str:
    t = int(t)
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapters(scenes: list, durs: list) -> list:
    """Главы с таймкодами по реальной длине сцен после монтажа. YouTube требует: первая — 0:00,
    минимум 3 главы, каждая ≥ 10 сек. Короткие главы сливаются с предыдущей."""
    out, t = [], 0.0
    for sc, d in zip(scenes, durs):
        ch = sc.get("chapter") or "Intro"
        if not out or out[-1]["chapter"] != ch:
            out.append({"chapter": ch, "start": t, "len": 0.0})
        out[-1]["len"] += d
        t += d
    merged = []
    for c in out:
        if merged and c["len"] < 10:
            merged[-1]["len"] += c["len"]
        else:
            merged.append(c)
    if merged:
        merged[0]["start"] = 0.0
    for c in merged:
        c["time"] = _clock(c["start"])
    return merged if len(merged) >= 3 else []


def seo_text(seo: dict, chs: list) -> str:
    names = {c["chapter"]: c["title"] for c in seo.get("chapters", [])}
    lines = ["НАЗВАНИЕ (варианты, первый — лучший):"] + [f"  {i}. {t}" for i, t in enumerate(seo["titles"], 1)]
    lines += ["", "ОПИСАНИЕ:", seo["description"].strip()]
    if chs:
        lines += [""] + [f"{c['time']} {names.get(c['chapter'], c['chapter'])}" for c in chs]
    lines += ["", "ТЕГИ:", ", ".join(seo["tags"]), "", "ЗАКРЕПЛЁННЫЙ КОММЕНТАРИЙ:", seo["pinned_comment"],
              "", "НАДПИСЬ НА ПРЕВЬЮ (варианты):"] + [f"  - {t}" for t in seo["thumbnail_text"]]
    return "\n".join(lines) + "\n"


# ---------- субтитры ----------
def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def make_srt(lines: list, durs: list, max_chars: int = 84, pad: float = 0.35) -> str:
    """Субтитры по сценам. Реплика режется по фразам (точка, запятая, тире), куски не длиннее
    ~84 символов (2 строки по 42), время делится пропорционально длине куска."""
    out, k, t0 = [], 1, 0.0
    for text, dur in zip(lines, durs):
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", text or ""):       # японский и китайский: знаки шире, пробелов нет
            max_chars = min(max_chars, 34)
        parts = [p.strip() for p in re.split(r"(?<=[.!?;:,—।؟،])\s+|(?<=[。、！？])", text or "") if p.strip()]
        chunks = []
        for p in parts:
            if chunks and len(chunks[-1]) + 1 + len(p) <= max_chars:
                chunks[-1] += " " + p
                continue
            while len(p) > max_chars:  # длинная фраза без знаков — режем по словам
                cut = p.rfind(" ", 0, max_chars)
                cut = cut if cut > 0 else max_chars
                chunks.append(p[:cut].strip())
                p = p[cut:].strip()
            chunks.append(p)
        if not chunks:              # заставка главы: время идёт, слов нет
            t0 += dur
            continue
        speech = max(dur - pad, 0.5)
        total = sum(len(c) for c in chunks) or 1
        t = t0
        for c in chunks:
            d = speech * len(c) / total
            out.append(f"{k}\n{_ts(t)} --> {_ts(t + d)}\n{c}\n")
            k += 1
            t += d
        t0 += dur
    return "\n".join(out)
