"""Steppe Studio — панель конвейера YouTube-роликов.

Этапы: 1 Поиск -> 2 Сводка -> 3 Сценарий -> 4 Кадры (Flow, вручную) -> 5 Озвучка -> 6 Монтаж.
Текстовая работа — Gemini API (бесплатный лимит), озвучка — edge-tts, монтаж — FFmpeg.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import edge_tts
import httpx
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).parent
DATA = Path(os.getenv("DATA_DIR", BASE / "data")) / "projects"
DATA.mkdir(parents=True, exist_ok=True)

YT_KEY = os.getenv("YOUTUBE_API_KEY", "")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Запасные модели: если основная перегружена (503) или недоступна (404), пробуем по очереди
GEMINI_FALLBACKS = [m.strip() for m in os.getenv(
    "GEMINI_FALLBACK_MODELS", "gemini-flash-latest,gemini-3.5-flash").split(",") if m.strip()]
# Кадры: "nano_banana" (Gemini API, платно) или "hermes" (Hermes на Asustor → подписка ChatGPT)
IMAGE_PROVIDER = os.getenv("IMAGE_PROVIDER", "nano_banana").strip().lower()
HERMES_URL = os.getenv("HERMES_URL", "http://192.168.10.241:8642").rstrip("/")
HERMES_API_KEY = os.getenv("HERMES_API_KEY", "")
HERMES_MODEL = os.getenv("HERMES_MODEL", "hermes-agent")
# Адрес Steppe Studio, по которому Hermes отправит готовую картинку
STUDIO_URL = os.getenv("STUDIO_URL", "http://192.168.10.241:8081").rstrip("/")
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gemini-3.1-flash-image")  # Nano Banana 2
VEO_MODEL = os.getenv("VEO_MODEL", "veo-3.1-fast-generate-preview")
VEO_RESOLUTION = os.getenv("VEO_RESOLUTION", "720p")
VEO_PRICE_PER_SEC = float(os.getenv("VEO_PRICE_PER_SEC", "0.10"))  # для оценки стоимости
CHANNEL_ANGLE = os.getenv(
    "CHANNEL_ANGLE",
    "Steppe Chronicles — история Великой степи глазами степняков: кочевники, ханства, "
    "битвы. Кинематографично, точно, с уважением к фактам.",
)

VOICES = {
    "en": ("English", "en-US-ChristopherNeural"),
    "ru": ("Русский", "ru-RU-DmitryNeural"),
    "kk": ("Қазақша", "kk-KZ-DauletNeural"),
    "tr": ("Türkçe", "tr-TR-AhmetNeural"),
    "es": ("Español", "es-ES-AlvaroNeural"),
    "hu": ("Magyar", "hu-HU-TamasNeural"),
}

STAGES = ["search", "summary", "script", "images", "scenes", "voice", "montage"]

app = FastAPI(title="Steppe Studio")

ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "")


@app.middleware("http")
async def basic_auth(request, call_next):
    """Пароль на всю панель, включая файлы. Без ADMIN_PASS — открыто (только для локальной сети)."""
    if ADMIN_PASS and request.url.path != "/healthz" and not request.url.path.startswith("/api/inbox/"):
        import base64
        import secrets
        from fastapi.responses import Response
        h = request.headers.get("authorization", "")
        ok = False
        if h.startswith("Basic "):
            try:
                u, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(u, ADMIN_USER) and secrets.compare_digest(pw, ADMIN_PASS)
            except Exception:
                ok = False
        if not ok:
            return Response("Нужен пароль: откройте страницу в обычном браузере (Chrome, Edge) и войдите.",
                            status_code=401, media_type="text/plain; charset=utf-8",
                            headers={"WWW-Authenticate": 'Basic realm="Steppe Studio", charset="UTF-8"'})
    return await call_next(request)


@app.get("/healthz")
def healthz():
    # только «задано / не задано», сами ключи не показываются
    return {"ok": True, "image_provider": IMAGE_PROVIDER, "hermes_key_set": bool(HERMES_API_KEY),
            "hermes_key_len": len(HERMES_API_KEY), "gemini_key_set": bool(GEMINI_KEY),
            "youtube_key_set": bool(YT_KEY), "studio_url": STUDIO_URL, "hermes_url": HERMES_URL}


app.mount("/files", StaticFiles(directory=str(DATA)), name="files")


# ---------- хранилище ----------
def pdir(pid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{8}", pid):
        raise HTTPException(400, "bad id")
    d = DATA / pid
    if not d.exists():
        raise HTTPException(404, "проект не найден")
    return d


def load(pid: str) -> dict:
    p = json.loads((pdir(pid) / "project.json").read_text("utf-8"))
    for st in STAGES:
        p["status"].setdefault(st, {"state": "todo", "msg": ""})
    return p


def save(p: dict):
    p["updated"] = time.time()
    (DATA / p["id"] / "project.json").write_text(
        json.dumps(p, ensure_ascii=False, indent=2), "utf-8"
    )


def set_status(pid, stage, state, msg=""):
    p = load(pid)
    p["status"][stage] = {"state": state, "msg": msg, "t": time.time()}
    save(p)


def log(pid, text):
    p = load(pid)
    p.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {text}")
    p["log"] = p["log"][-60:]
    save(p)


# ---------- внешние API ----------
RETRY_CODES = {429, 500, 502, 503, 504}


async def post_retry(url: str, body: dict, timeout: int, headers: dict | None = None, tries: int = 5):
    """POST с повторами при перегрузке Google (429/5xx): ждём 5, 10, 20, 40 сек."""
    delay = 5
    for attempt in range(tries):
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.post(url, json=body, headers=headers or {})
        if r.status_code not in RETRY_CODES or attempt == tries - 1:
            return r
        await asyncio.sleep(delay)
        delay *= 2
    return r


async def gemini(parts: list, json_mode=True, timeout=300) -> str:
    if not GEMINI_KEY:
        raise RuntimeError("Не задан GEMINI_API_KEY")
    body = {"contents": [{"parts": parts}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    errors = []
    for i, model in enumerate([GEMINI_MODEL] + [m for m in GEMINI_FALLBACKS if m != GEMINI_MODEL]):
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{model}:generateContent?key={GEMINI_KEY}")
        r = await post_retry(url, body, timeout, tries=4 if i == 0 else 2)
        if r.status_code == 200:
            data = r.json()
            try:
                return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            except (KeyError, IndexError):
                raise RuntimeError(f"Пустой ответ Gemini ({model}): {str(data)[:400]}")
        errors.append(f"{model}: {r.status_code}")
        if r.status_code not in RETRY_CODES and r.status_code != 404:
            raise RuntimeError(f"Gemini {model} {r.status_code}: {r.text[:400]}")
    raise RuntimeError("Все модели Gemini сейчас недоступны/перегружены (" + "; ".join(errors) +
                       "). Попробуйте через несколько минут.")


async def nano_banana(prompt: str, ref_png: bytes | None = None) -> bytes:
    if not GEMINI_KEY:
        raise RuntimeError("Не задан GEMINI_API_KEY в .env")
    import base64
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{IMAGE_MODEL}:generateContent?key={GEMINI_KEY}")
    parts = []
    if ref_png:
        parts.append({"inline_data": {"mime_type": "image/png",
                                      "data": base64.b64encode(ref_png).decode()}})
        prompt = ("Keep the exact same art style, color palette, lighting and character "
                  "design as the reference image. " + prompt)
    parts.append({"text": prompt})
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"],
                                 "imageConfig": {"aspectRatio": "16:9"}}}
    r = await post_retry(url, body, 180)
    if r.status_code != 200:
        raise RuntimeError(f"Nano Banana {r.status_code}: {r.text[:400]}")
    for cand in r.json().get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            d = part.get("inlineData") or part.get("inline_data")
            if d and d.get("data"):
                return base64.b64decode(d["data"])
    raise RuntimeError(f"Nano Banana не вернула картинку: {r.text[:300]}")


async def veo_animate(image_png: bytes, prompt: str, on_wait=None) -> bytes:
    """Image-to-video через Veo (Gemini API). Возвращает mp4 (~8 сек)."""
    if not GEMINI_KEY:
        raise RuntimeError("Не задан GEMINI_API_KEY в .env")
    import base64
    base = "https://generativelanguage.googleapis.com/v1beta"
    hdr = {"x-goog-api-key": GEMINI_KEY}
    body = {"instances": [{"prompt": prompt,
                           "image": {"bytesBase64Encoded": base64.b64encode(image_png).decode(),
                                     "mimeType": "image/png"}}],
            "parameters": {"aspectRatio": "16:9", "resolution": VEO_RESOLUTION}}
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as c:
        r = await c.post(f"{base}/models/{VEO_MODEL}:predictLongRunning", json=body, headers=hdr)
        if r.status_code != 200:
            raise RuntimeError(f"Veo {r.status_code}: {r.text[:400]}")
        op = r.json()["name"]
        for i in range(90):  # до ~15 минут
            await asyncio.sleep(10)
            if on_wait:
                on_wait(i * 10)
            o = (await c.get(f"{base}/{op}", headers=hdr)).json()
            if o.get("error"):
                raise RuntimeError(f"Veo: {o['error'].get('message', o['error'])}")
            if o.get("done"):
                try:
                    uri = o["response"]["generateVideoResponse"]["generatedSamples"][0]["video"]["uri"]
                except (KeyError, IndexError):
                    raise RuntimeError(f"Veo не вернул видео (возможно, фильтр): {str(o)[:400]}")
                v = await c.get(uri, headers=hdr)
                v.raise_for_status()
                return v.content
    raise RuntimeError("Veo: превышено время ожидания")


INBOX: dict[str, asyncio.Future] = {}

HERMES_IMAGE_PROMPT = """Generate ONE image with your image generation tool.
Image description: {prompt}
Requirements: wide landscape format (16:9 or the widest available, e.g. 1536x1024), no text, no captions, no watermark.

After the image file is created, upload it with your terminal tool using exactly this command
(replace IMAGE_PATH with the real path of the generated file):
curl -s -F "file=@IMAGE_PATH" {upload_url}

Reply with one line: UPLOADED if the command printed {{"ok":true}}, otherwise ERROR and the reason."""


async def hermes_image(prompt: str, timeout: int = 900) -> bytes:
    """Картинка через Hermes (подписка ChatGPT/Codex). Hermes сам заливает файл в /api/inbox/<token>."""
    if not HERMES_API_KEY:
        raise RuntimeError("Не задан HERMES_API_KEY (ключ API_SERVER_KEY от Hermes)")
    token = uuid.uuid4().hex
    fut = asyncio.get_running_loop().create_future()
    INBOX[token] = fut
    body = {"model": HERMES_MODEL, "stream": False, "messages": [{"role": "user", "content":
            HERMES_IMAGE_PROMPT.format(prompt=prompt, upload_url=f"{STUDIO_URL}/api/inbox/{token}")}]}
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            req = asyncio.create_task(c.post(f"{HERMES_URL}/v1/chat/completions", json=body,
                                             headers={"Authorization": f"Bearer {HERMES_API_KEY}"}))
            done, _ = await asyncio.wait({req, fut}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if fut in done:
                req.cancel()
                return fut.result()
            if req in done:
                r = req.result()
                if r.status_code != 200:
                    raise RuntimeError(f"Hermes {r.status_code}: {r.text[:300]}")
                try:  # ответ пришёл — дождёмся файла ещё немного
                    return await asyncio.wait_for(fut, 30)
                except asyncio.TimeoutError:
                    txt = r.json().get("choices", [{}])[0].get("message", {}).get("content", "")
                    raise RuntimeError(f"Hermes не прислал картинку. Ответ: {str(txt)[:300]}")
            raise RuntimeError("Hermes: превышено время ожидания")
    finally:
        INBOX.pop(token, None)


async def make_image(prompt: str, ref_png: bytes | None = None) -> bytes:
    if IMAGE_PROVIDER == "hermes":
        return await hermes_image(prompt)
    return await nano_banana(prompt, ref_png)


async def yt_search(query: str, n: int = 10) -> list:
    if not YT_KEY:
        raise RuntimeError("Не задан YOUTUBE_API_KEY в .env")
    async with httpx.AsyncClient(timeout=30) as c:
        s = await c.get(
            "https://www.googleapis.com/youtube/v3/search",
            params=dict(part="snippet", q=query, type="video", order="viewCount",
                        maxResults=n, key=YT_KEY),
        )
        s.raise_for_status()
        ids = [i["id"]["videoId"] for i in s.json().get("items", [])]
        if not ids:
            return []
        v = await c.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params=dict(part="snippet,statistics,contentDetails", id=",".join(ids), key=YT_KEY),
        )
        v.raise_for_status()
    out = []
    for it in v.json().get("items", []):
        st = it.get("statistics", {})
        out.append({
            "id": it["id"],
            "url": f"https://www.youtube.com/watch?v={it['id']}",
            "title": it["snippet"]["title"],
            "channel": it["snippet"]["channelTitle"],
            "published": it["snippet"]["publishedAt"][:10],
            "views": int(st.get("viewCount", 0)),
            "likes": int(st.get("likeCount", 0)),
            "duration": it["contentDetails"]["duration"],
            "thumb": it["snippet"]["thumbnails"].get("medium", {}).get("url", ""),
        })
    return sorted(out, key=lambda x: -x["views"])


# ---------- промпты ----------
SUMMARY_PROMPT = """Ты — исследователь для исторического YouTube-канала.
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
со своим углом (степная перспектива, то, что упущено в gaps), опираясь на факты
с confidence high/medium. Язык озвучки — английский.
Длительность ~{minutes} мин. СТРОГО {n_scenes} сцен (±3): каждая сцена = один клип Flow длиной 6-12 сек,
текст диктора на сцену — 15-30 слов (не больше!). Длинные мысли разбивай на несколько сцен с разными кадрами.
Верни JSON:
{{
 "title": "кликабельное, но честное название (EN)",
 "title_ru": "перевод названия",
 "description": "описание для YouTube (EN), 3-5 предложений",
 "tags": ["..."],
 "hook": "первые 2 фразы ролика",
 "style_bible": "единый визуальный стиль для всех кадров: эпоха, палитра, свет, камера, ракурсы, одежда, оружие",
 "scenes": [
   {{"n": 1, "narration": "текст диктора EN",
     "image_prompt": "детальный промпт кадра (EN), включает стиль из style_bible, 16:9, без текста на кадре",
     "motion_prompt": "движение камеры и объектов для анимации во Flow (EN), 1-2 фразы"}}
 ],
 "fact_check": ["утверждения сценария, которые надо перепроверить перед публикацией"]
}}

ИССЛЕДОВАНИЕ:
{research}
"""

TRANSLATE_PROMPT = """Переведи реплики диктора исторического документального ролика на язык: {lang}.
Сохраняй имена и термины в принятой для этого языка форме, стиль — живой дикторский.
Верни JSON: {{"lines": ["перевод 1", "перевод 2", ...]}} — строго столько же строк, сколько на входе.
ВХОД:
{lines}"""


# ---------- фоновые задачи ----------
async def run_summary(pid: str):
    p = load(pid)
    try:
        set_status(pid, "summary", "running", "Gemini смотрит видео…")
        url = p["video"]["url"]
        txt = await gemini([{"file_data": {"file_uri": url}}, {"text": SUMMARY_PROMPT}])
        p = load(pid)
        p["summary"] = json.loads(txt)
        save(p)
        set_status(pid, "summary", "done")
        log(pid, "Сводка готова")
    except Exception as e:
        set_status(pid, "summary", "error", str(e))
        log(pid, f"Ошибка сводки: {e}")


async def run_script(pid: str, minutes: int):
    p = load(pid)
    try:
        set_status(pid, "script", "running", "Пишу сценарий…")
        prompt = SCRIPT_PROMPT.format(
            angle=CHANNEL_ANGLE, minutes=minutes, n_scenes=max(6, round(minutes * 60 / 10)),
            research=json.dumps(p.get("summary", {}), ensure_ascii=False, indent=1),
        )
        script = json.loads(await gemini([{"text": prompt}]))
        for i, s in enumerate(script.get("scenes", []), 1):
            s["n"] = i
        p = load(pid)
        p["script"] = script
        save(p)
        set_status(pid, "script", "done", f"{len(script.get('scenes', []))} сцен")
        set_status(pid, "images", "waiting", "Сгенерируйте кадры")
        log(pid, "Сценарий готов")
    except Exception as e:
        set_status(pid, "script", "error", str(e))
        log(pid, f"Ошибка сценария: {e}")


async def run_images(pid: str, only: int | None = None, force: bool = False):
    d = pdir(pid)
    imgdir = d / "images"
    imgdir.mkdir(exist_ok=True)
    p = load(pid)
    s = p["script"]
    scenes = s["scenes"]
    style = s.get("style_bible", "")
    try:
        ref_path = imgdir / "001.png"
        for sc in scenes:
            n = sc["n"]
            if only and n != only:
                continue
            out = imgdir / f"{n:03d}.png"
            if out.exists() and not force and not only:
                continue
            set_status(pid, "images", "running", f"Кадр {n}/{len(scenes)}")
            prompt = (f"{style}\n\nScene: {sc['image_prompt']}\n\n"
                      "Cinematic 16:9 film still, photorealistic, no text, no captions, no watermark.")
            ref = ref_path.read_bytes() if (n != 1 and ref_path.exists()) else None
            out.write_bytes(await make_image(prompt, ref))
            log(pid, f"Кадр {n} готов")
        have = len(list(imgdir.glob("*.png")))
        set_status(pid, "images", "done" if have >= len(scenes) else "waiting",
                   f"{have}/{len(scenes)} кадров")
    except Exception as e:
        set_status(pid, "images", "error", str(e))
        log(pid, f"Ошибка кадров ({IMAGE_PROVIDER}): {e}")


async def run_veo(pid: str, nums: list[int]):
    d = pdir(pid)
    p = load(pid)
    scenes = {sc["n"]: sc for sc in p["script"]["scenes"]}
    style = p["script"].get("style_bible", "")
    try:
        for k, n in enumerate(nums, 1):
            img = d / "images" / f"{n:03d}.png"
            if not img.exists():
                raise RuntimeError(f"нет кадра Nano Banana для сцены {n}")
            prefix = f"Veo: сцена {n} ({k}/{len(nums)})"
            set_status(pid, "scenes", "running", prefix)
            prompt = (f"{scenes[n]['motion_prompt']} Keep the style: {style[:300]}. "
                      "Cinematic, smooth camera motion, no text on screen.")
            mp4 = await veo_animate(img.read_bytes(), prompt,
                                    on_wait=lambda t: set_status(pid, "scenes", "running", f"{prefix}, {t} сек"))
            for old in (d / "clips").glob(f"{n:03d}.*"):
                old.unlink()
            (d / "clips" / f"{n:03d}.mp4").write_bytes(mp4)
            log(pid, f"Veo: клип сцены {n} готов")
        total = len(scenes)
        have = len({x.stem for x in (d / "clips").glob("*")})
        set_status(pid, "scenes", "done" if have >= total else "waiting", f"{have}/{total} клипов")
    except Exception as e:
        set_status(pid, "scenes", "error", str(e))
        log(pid, f"Ошибка Veo: {e}")


THUMB_PROMPT = """YouTube thumbnail background, 16:9, for a history documentary titled "{title}".
{style}
One bold focal subject, dramatic lighting, high contrast, strong emotion, shallow depth of field,
leave empty space on the {side} third for a big headline. Absolutely no text, letters or logos."""


async def run_thumb(pid: str):
    p = load(pid)
    s = p["script"]
    try:
        set_status(pid, "montage", "running", "Рисую превью…")
        png = await make_image(THUMB_PROMPT.format(title=s.get("title", ""),
                                                    style=s.get("style_bible", "")[:500], side="right"))
        out = pdir(pid) / "output"
        out.mkdir(exist_ok=True)
        (out / "thumbnail.png").write_bytes(png)
        set_status(pid, "montage", "done", "превью готово")
        log(pid, "Превью для Canva готово")
    except Exception as e:
        set_status(pid, "montage", "error", str(e))
        log(pid, f"Ошибка превью: {e}")


async def run_voice(pid: str, langs: list):
    d = pdir(pid)
    p = load(pid)
    scenes = p["script"]["scenes"]
    try:
        p.setdefault("narration", {})
        p["narration"]["en"] = [s["narration"] for s in scenes]
        save(p)
        for lang in langs:
            set_status(pid, "voice", "running", f"Озвучка: {VOICES[lang][0]}")
            p = load(pid)
            if lang not in p["narration"]:
                txt = await gemini([{"text": TRANSLATE_PROMPT.format(
                    lang=VOICES[lang][0],
                    lines=json.dumps(p["narration"]["en"], ensure_ascii=False))}])
                lines = json.loads(txt)["lines"]
                if len(lines) != len(scenes):
                    raise RuntimeError(f"{lang}: перевод вернул {len(lines)} строк вместо {len(scenes)}")
                p = load(pid)
                p["narration"][lang] = lines
                save(p)
            out = d / "audio" / lang
            out.mkdir(parents=True, exist_ok=True)
            for i, line in enumerate(load(pid)["narration"][lang], 1):
                await edge_tts.Communicate(line, VOICES[lang][1]).save(str(out / f"{i:03d}.mp3"))
            log(pid, f"Озвучка {lang} готова")
        set_status(pid, "voice", "done", ", ".join(langs))
    except Exception as e:
        set_status(pid, "voice", "error", str(e))
        log(pid, f"Ошибка озвучки: {e}")


def ffprobe_dur(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def make_srt(lines: list, durs: list, max_words: int = 12) -> str:
    """Субтитры по сценам: реплика режется на куски ~12 слов, время делится пропорционально длине."""
    out, k, t0 = [], 1, 0.0
    for text, dur in zip(lines, durs):
        words = text.split()
        chunks = [" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words)] or [""]
        speech = max(dur - 0.35, 0.5)
        total = sum(len(c) for c in chunks) or 1
        t = t0
        for c in chunks:
            d = speech * len(c) / total
            out.append(f"{k}\n{_ts(t)} --> {_ts(t + d)}\n{c}\n")
            k += 1
            t += d
        t0 += dur
    return "\n".join(out)


def run_montage(pid: str, langs: list):
    d = pdir(pid)
    p = load(pid)
    n = len(p["script"]["scenes"])
    vf = ("scale=1920:1080:force_original_aspect_ratio=decrease,"
          "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p")
    try:
        for lang in langs:
            set_status(pid, "montage", "running", f"Монтаж: {lang}")
            work = d / "work" / lang
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            segs = []
            durs = []
            for i in range(1, n + 1):
                audio = d / "audio" / lang / f"{i:03d}.mp3"
                if not audio.exists():
                    raise RuntimeError(f"нет озвучки {lang} для сцены {i}")
                dur = ffprobe_dur(audio) + 0.35
                media = next(iter(sorted((d / "clips").glob(f"{i:03d}.*"))), None)
                if media is None and (d / "images" / f"{i:03d}.png").exists():
                    media = d / "images" / f"{i:03d}.png"
                if media is None:
                    raise RuntimeError(f"нет клипа/кадра для сцены {i}")
                is_img = media.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                src = (["-loop", "1", "-i", str(media)] if is_img
                       else ["-stream_loop", "-1", "-i", str(media)])
                seg = work / f"{i:03d}.mp4"
                cmd = ["ffmpeg", "-y", "-v", "error", *src, "-i", str(audio),
                       "-map", "0:v", "-map", "1:a", "-t", f"{dur:.2f}", "-vf", vf,
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(seg)]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode:
                    raise RuntimeError(f"сцена {i}: {r.stderr[-300:]}")
                segs.append(seg)
                durs.append(ffprobe_dur(seg))
            lst = work / "list.txt"
            lst.write_text("".join(f"file '{s.name}'\n" for s in segs))
            out = d / "output"
            out.mkdir(exist_ok=True)
            final = out / f"video_{lang}.mp4"
            r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                                "-i", str(lst), "-c", "copy", str(final)],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(r.stderr[-300:])
            pp = load(pid)
            lines = pp.get("narration", {}).get(lang) or [sc["narration"] for sc in pp["script"]["scenes"]]
            (out / f"subs_{lang}.srt").write_text(make_srt(lines, durs), "utf-8")
            pp.setdefault("timings", {})[lang] = durs
            save(pp)
            log(pid, f"Видео {lang} собрано ({ffprobe_dur(final):.0f} сек), субтитры готовы")
        set_status(pid, "montage", "done", ", ".join(langs))
    except Exception as e:
        set_status(pid, "montage", "error", str(e))
        log(pid, f"Ошибка монтажа: {e}")


# ---------- API ----------
class NewProject(BaseModel):
    name: str
    query: str


class PickVideo(BaseModel):
    url: str
    title: str = ""


class ScriptReq(BaseModel):
    minutes: int = 8


class LangsReq(BaseModel):
    langs: list[str] = ["en"]


class ScriptEdit(BaseModel):
    script: dict


@app.get("/", response_class=HTMLResponse)
def index():
    return (BASE / "templates" / "index.html").read_text("utf-8")


@app.get("/city", response_class=HTMLResponse)
def city():
    """AI City: 3D-штаб агентов, читает /api/projects."""
    return (BASE / "templates" / "city.html").read_text("utf-8")


@app.post("/api/inbox/{token}")
async def inbox(token: str, file: UploadFile = File(...)):
    fut = INBOX.get(token)
    if not fut or fut.done():
        raise HTTPException(404, "unknown token")
    data = await file.read()
    if len(data) < 1000 or not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[8:12] == b"WEBP"):
        raise HTTPException(400, "not an image")
    if data[:3] == b"\xff\xd8\xff" or data[8:12] == b"WEBP":  # приводим к PNG
        import io, subprocess as sp
        r = sp.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "image2", "-vcodec", "png", "pipe:1"],
                   input=data, capture_output=True)
        if r.returncode == 0 and r.stdout:
            data = r.stdout
    fut.set_result(data)
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"voices": {k: v[0] for k, v in VOICES.items()},
            "keys": {"youtube": bool(YT_KEY), "gemini": bool(GEMINI_KEY)},
            "model": GEMINI_MODEL, "image_model": IMAGE_MODEL if IMAGE_PROVIDER != "hermes" else "Hermes → подписка ChatGPT",
            "image_provider": IMAGE_PROVIDER,
            "veo_model": VEO_MODEL, "veo_clip_usd": round(8 * VEO_PRICE_PER_SEC, 2)}


@app.get("/api/projects")
def list_projects():
    out = []
    for f in DATA.glob("*/project.json"):
        p = json.loads(f.read_text("utf-8"))
        out.append({k: p.get(k) for k in ("id", "name", "query", "updated", "status")})
    return sorted(out, key=lambda x: -(x["updated"] or 0))


@app.post("/api/projects")
def create_project(req: NewProject):
    pid = uuid.uuid4().hex[:8]
    (DATA / pid / "clips").mkdir(parents=True)
    p = {"id": pid, "name": req.name, "query": req.query, "created": time.time(),
         "status": {s: {"state": "todo", "msg": ""} for s in STAGES}, "log": []}
    save(p)
    return p


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    p = load(pid)
    d = pdir(pid)
    p["clips"] = sorted(f.name for f in (d / "clips").glob("*"))
    p["images"] = sorted(f.name for f in (d / "images").glob("*.png")) if (d / "images").exists() else []
    p["outputs"] = sorted(f.name for f in (d / "output").glob("video_*.mp4")) if (d / "output").exists() else []
    p["has_thumb"] = (d / "output" / "thumbnail.png").exists()
    p["audio_langs"] = sorted(x.name for x in (d / "audio").iterdir()) if (d / "audio").exists() else []
    return p


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    shutil.rmtree(pdir(pid))
    return {"ok": True}


@app.post("/api/projects/{pid}/search")
async def search(pid: str):
    p = load(pid)
    try:
        set_status(pid, "search", "running", "Ищу на YouTube…")
        res = await yt_search(p["query"])
        p = load(pid)
        p["search_results"] = res
        save(p)
        set_status(pid, "search", "done", f"{len(res)} видео")
    except Exception as e:
        set_status(pid, "search", "error", str(e))
        raise HTTPException(500, str(e))
    return {"ok": True}


@app.post("/api/projects/{pid}/pick")
def pick(pid: str, req: PickVideo):
    p = load(pid)
    p["video"] = {"url": req.url, "title": req.title}
    save(p)
    set_status(pid, "search", "done", f"выбрано: {req.title or req.url}")
    return {"ok": True}


@app.post("/api/projects/{pid}/summary")
def summary(pid: str, bg: BackgroundTasks):
    if not load(pid).get("video"):
        raise HTTPException(400, "Сначала выберите видео")
    set_status(pid, "summary", "running", "в очереди")
    bg.add_task(run_summary, pid)
    return {"ok": True}


@app.post("/api/projects/{pid}/script")
def script(pid: str, req: ScriptReq, bg: BackgroundTasks):
    if not load(pid).get("summary"):
        raise HTTPException(400, "Сначала сделайте сводку")
    set_status(pid, "script", "running", "в очереди")
    bg.add_task(run_script, pid, req.minutes)
    return {"ok": True}


@app.put("/api/projects/{pid}/script")
def edit_script(pid: str, req: ScriptEdit):
    p = load(pid)
    p["script"] = req.script
    p.pop("narration", None)  # переводы устарели
    save(p)
    log(pid, "Сценарий отредактирован вручную")
    return {"ok": True}


@app.post("/api/projects/{pid}/clips/{n}")
async def upload_clip(pid: str, n: int, file: UploadFile = File(...)):
    d = pdir(pid)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "Нужен mp4/mov/webm или png/jpg/webp")
    for old in (d / "clips").glob(f"{n:03d}.*"):
        old.unlink()
    with open(d / "clips" / f"{n:03d}{ext}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    p = load(pid)
    total = len(p.get("script", {}).get("scenes", []))
    have = len({x.stem for x in (d / "clips").glob("*")})
    set_status(pid, "scenes", "done" if have >= total else "waiting", f"{have}/{total} клипов")
    return {"ok": True}


@app.post("/api/projects/{pid}/images")
def images(pid: str, bg: BackgroundTasks, force: bool = False):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    set_status(pid, "images", "running", "в очереди")
    bg.add_task(run_images, pid, None, force)
    return {"ok": True}


@app.post("/api/projects/{pid}/images/{n}")
def image_one(pid: str, n: int, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    set_status(pid, "images", "running", f"перегенерация кадра {n}")
    bg.add_task(run_images, pid, n, True)
    return {"ok": True}


class VeoReq(BaseModel):
    scenes: list[int] = []  # пусто = все сцены без клипа


@app.post("/api/projects/{pid}/veo")
def veo(pid: str, req: VeoReq, bg: BackgroundTasks):
    p = load(pid)
    if not p.get("script"):
        raise HTTPException(400, "Нет сценария")
    d = pdir(pid)
    nums = req.scenes or [sc["n"] for sc in p["script"]["scenes"]
                          if not list((d / "clips").glob(f"{sc['n']:03d}.*"))]
    if not nums:
        raise HTTPException(400, "Все сцены уже анимированы")
    set_status(pid, "scenes", "running", f"Veo: в очереди {len(nums)} сцен")
    bg.add_task(run_veo, pid, nums)
    return {"ok": True, "count": len(nums), "est_usd": round(len(nums) * 8 * VEO_PRICE_PER_SEC, 2)}


@app.post("/api/projects/{pid}/voice")
def voice(pid: str, req: LangsReq, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    bad = [l for l in req.langs if l not in VOICES]
    if bad:
        raise HTTPException(400, f"Неизвестные языки: {bad}")
    set_status(pid, "voice", "running", "в очереди")
    bg.add_task(run_voice, pid, req.langs)
    return {"ok": True}


@app.post("/api/projects/{pid}/montage")
def montage(pid: str, req: LangsReq, bg: BackgroundTasks):
    set_status(pid, "montage", "running", "в очереди")
    bg.add_task(run_montage, pid, req.langs)
    return {"ok": True}


@app.post("/api/projects/{pid}/thumbnail")
def thumbnail(pid: str, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    set_status(pid, "montage", "running", "превью в очереди")
    bg.add_task(run_thumb, pid)
    return {"ok": True}


CAPCUT_README = """КАК СОБРАТЬ В CAPCUT
1. Новый проект, 16:9.
2. Импорт → выделите ВСЕ файлы из папки 01_scenes (они уже по порядку и под длину озвучки)
   → перетащите на таймлайн одним движением: сцены встанут подряд, голос уже внутри.
3. Текст → Автосубтитры, ИЛИ Субтитры → Импорт файла → subtitles_{lang}.srt.
4. Добавьте музыку (SUNO) на отдельную дорожку, громкость ~15–20%.
5. Переходы, эффекты, правки — как обычно. Экспорт 1080p.
02_voice — чистая озвучка по сценам (если захотите пересобрать сцену).
03_frames — исходные кадры Nano Banana (для превью в Canva или замены сцены).
thumbnail.png — фон для превью: откройте в Canva → шаблон YouTube Thumbnail → добавьте заголовок.
"""


@app.get("/api/projects/{pid}/capcut/{lang}")
def capcut_pack(pid: str, lang: str):
    import zipfile
    d = pdir(pid)
    work = d / "work" / lang
    segs = sorted(work.glob("[0-9][0-9][0-9].mp4")) if work.exists() else []
    if not segs:
        raise HTTPException(400, f"Сначала соберите видео на языке {lang} (этап Монтаж)")
    zpath = d / "output" / f"capcut_{lang}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
        for f in segs:
            z.write(f, f"01_scenes/scene_{f.stem}.mp4")
        for f in sorted((d / "audio" / lang).glob("*.mp3")):
            z.write(f, f"02_voice/voice_{f.stem}.mp3")
        for f in sorted((d / "images").glob("*.png")) if (d / "images").exists() else []:
            z.write(f, f"03_frames/frame_{f.stem}.png")
        srt = d / "output" / f"subs_{lang}.srt"
        if srt.exists():
            z.write(srt, f"subtitles_{lang}.srt")
        th = d / "output" / "thumbnail.png"
        if th.exists():
            z.write(th, "thumbnail.png")
        z.writestr("README_CapCut.txt", CAPCUT_README.format(lang=lang))
    name = re.sub(r"[^\w\- ]", "", load(pid)["name"]).strip().replace(" ", "_") or pid
    return FileResponse(zpath, filename=f"{name}_CapCut_{lang}.zip")


@app.get("/api/projects/{pid}/flow-prompts.txt")
def flow_prompts(pid: str):
    p = load(pid)
    s = p.get("script") or {}
    lines = [f"STYLE: {s.get('style_bible', '')}", ""]
    for sc in s.get("scenes", []):
        lines += [f"=== СЦЕНА {sc['n']:03d} ===", f"IMAGE: {sc['image_prompt']}",
                  f"MOTION: {sc['motion_prompt']}", ""]
    path = pdir(pid) / "flow_prompts.txt"
    path.write_text("\n".join(lines), "utf-8")
    return FileResponse(path, filename=f"flow_prompts_{pid}.txt")

from races.queue_api import install as install_races
install_races(app, DATA.parent / "races")

from shorts.api import install as install_shorts
install_shorts(app, DATA.parent)

from soundlab.api import install as install_music
install_music(app, DATA.parent)
