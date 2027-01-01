"""Steppe Studio v4 — панель конвейера YouTube-роликов.

Этапы: 1 Поиск -> 2 Сводка -> 3 Сценарий (+ редактура) -> 4 Кадры -> 5 Анимация -> 6 Озвучка -> 7 Монтаж.
Текст: Claude (Anthropic) и Gemini — каждый там, где он сильнее, с автоматической подменой при сбое
(studio/llm.py). Озвучка — edge-tts, монтаж — FFmpeg. Автопилот проводит проект через все этапы.
"""
import asyncio
import calendar
import hashlib
import inspect
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

import edge_tts
import httpx
from fastapi import BackgroundTasks, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from studio import voice as narrator
from studio import cite, clipq, cover, cut, facts, feed, helpers, llm, maps, mobile, motion, pack, publish, push, quality, shorts, shots, smart, score
from studio import inbox as mail
from studio import journal as jr
from studio import excerpts
from studio.llm import GEMINI_KEY, post_retry

VERSION = "5.23.0"
BASE = Path(__file__).parent
ROOT_DATA = Path(os.getenv("DATA_DIR", BASE / "data"))
DATA = ROOT_DATA / "projects"
DATA.mkdir(parents=True, exist_ok=True)
JOURNAL = jr.Journal(ROOT_DATA)
CLIPQ = clipq.ClipQueue(ROOT_DATA)

YT_KEY = os.getenv("YOUTUBE_API_KEY", "")
# Кадры: "nano_banana" (Gemini API, платно) или "hermes" (Hermes на Asustor → подписка ChatGPT)
IMAGE_PROVIDER = os.getenv("IMAGE_PROVIDER", "nano_banana").strip().lower()
HERMES_URL = os.getenv("HERMES_URL", "http://192.168.10.241:8642").rstrip("/")
HERMES_API_KEY = os.getenv("HERMES_API_KEY", "")
HERMES_IMAGES_DIR = Path(os.environ["HERMES_IMAGES_DIR"]) if os.getenv("HERMES_IMAGES_DIR") else None
HERMES_MODEL = os.getenv("HERMES_MODEL", "hermes-agent")
# Адрес Steppe Studio, по которому Hermes отправит готовую картинку
STUDIO_URL = os.getenv("STUDIO_URL", "http://192.168.10.241:8081").rstrip("/")
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gemini-3.1-flash-image")  # Nano Banana 2
# Оценка цены одного кадра Nano Banana (для бюджета автопилота и учёта расходов)
IMAGE_PRICE_USD = float(os.getenv("IMAGE_PRICE_USD", "0.05")) if IMAGE_PROVIDER != "hermes" else 0.0
VEO_MODEL = os.getenv("VEO_MODEL", "veo-3.1-fast-generate-preview")
VEO_RESOLUTION = os.getenv("VEO_RESOLUTION", "720p")
VEO_PRICE_PER_SEC = float(os.getenv("VEO_PRICE_PER_SEC", "0.10"))  # для оценки стоимости
CHANNEL_ANGLE = os.getenv(
    "CHANNEL_ANGLE",
    "Steppe Chronicles — история Великой степи глазами степняков: кочевники, ханства, "
    "битвы. Кинематографично, точно, с уважением к фактам.",
)
# Редактура сценария второй моделью сразу после черновика (1 — да, 0 — нет)
SCRIPT_REVIEW = os.getenv("SCRIPT_REVIEW", "1").strip() not in ("0", "false", "no", "")
# 1 — не собирать видео, пока все факты сценария и карт не сверены с источниками
FACT_GATE = os.getenv("FACT_GATE", "1").strip() not in ("0", "false", "no", "")
# Плавный наезд/панорама на статичных кадрах вместо «замороженной» картинки
FLOW_PER_DAY = int(os.getenv("FLOW_PER_DAY", "5"))      # сколько клипов в день советовать: 50 бесплатных бонусов / 10 за клип
KEN_BURNS = os.getenv("KEN_BURNS", "1").strip() not in ("0", "false", "no", "")
# Громкость YouTube: −14 LUFS
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"
VOICE_RATE = os.getenv("VOICE_RATE", "+0%")

VOICES = {
    "en": ("English", "en-US-ChristopherNeural"),
    "ru": ("Русский", "ru-RU-DmitryNeural"),
    "kk": ("Қазақша", "kk-KZ-DauletNeural"),
    "tr": ("Türkçe", "tr-TR-AhmetNeural"),
    "es": ("Español", "es-ES-AlvaroNeural"),
    "hu": ("Magyar", "hu-HU-TamasNeural"),
}

# Чем озвучен английский: george — диктор студии, one — голос № 1 из ролика про Индию, microsoft — прежний голос edge-tts
NARRATORS = {"george": "George, диктор степного ролика", "one": "Голос № 1, низкий американский, близко к микрофону", "microsoft": "Microsoft, прежний голос"}


def voice_of(p: dict, lang: str) -> str:
    """Голос проекта. Старые проекты, уже озвученные прежним голосом, остаются с ним, пока человек не сменит."""
    own = p.get("narrator") or ("microsoft" if (p.get("assets", {}).get("voice") or {}).get("en") else "george")
    return narrator.KEYS.get(own, VOICES[lang][1]) if lang == "en" else VOICES[lang][1]


def voice_fp(p: dict, lang: str, text: str) -> str:
    v = voice_of(p, lang)
    if v not in narrator.WHO:
        return smart.fp(text, v, VOICE_RATE)
    hints = narrator.extra(p.get("script"), text)
    return smart.fp(text, v, json.dumps(hints, sort_keys=True, ensure_ascii=False) if hints else "")


# Адрес службы, которая ждёт от студии знак «я жив» и пишет вам, если его нет (например healthchecks.io)
HEARTBEAT_URL = os.getenv("HEARTBEAT_URL", "").strip()

STAGES = ["search", "summary", "script", "images", "scenes", "voice", "montage"]

app = FastAPI(title="Steppe Studio")

ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "")
MOBILE = mobile.Sessions(ROOT_DATA, ADMIN_USER, ADMIN_PASS)
PUSH = push.Push(ROOT_DATA, lambda: MOBILE.mark())


@app.middleware("http")
async def basic_auth(request, call_next):
    """Пароль на всю панель, включая файлы. Без ADMIN_PASS — открыто (только для локальной сети)."""
    if ADMIN_PASS and request.url.path != "/healthz" and not request.url.path.startswith(("/api/inbox/", "/api/helper/", "/m/")) \
            and request.url.path not in ("/m", "/api/mobile/login") and not MOBILE.valid(request.cookies.get(mobile.COOKIE)):
        import base64
        import secrets
        h = request.headers.get("authorization", "")
        ok = False
        if h.startswith("Basic "):
            try:
                u, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(u, ADMIN_USER) and secrets.compare_digest(pw, ADMIN_PASS)
            except Exception:
                ok = False
        if not ok and request.headers.get("x-studio-app"):   # у мобильной программы свой экран входа, окно браузера не нужно
            return Response('{"detail":"Нужно войти"}', status_code=401, media_type="application/json")
        if not ok:
            return Response("Нужен пароль: откройте страницу в обычном браузере (Chrome, Edge) и войдите.",
                            status_code=401, media_type="text/plain; charset=utf-8",
                            headers={"WWW-Authenticate": 'Basic realm="Steppe Studio", charset="UTF-8"'})
    return await call_next(request)


@app.get("/healthz")
def healthz():
    # только «задано / не задано», сами ключи не показываются
    return {"ok": True, "version": VERSION, "image_provider": IMAGE_PROVIDER,
            "hermes_key_set": bool(HERMES_API_KEY), "gemini_key_set": bool(GEMINI_KEY),
            "claude_key_set": llm.claude_ready(), "youtube_key_set": bool(YT_KEY),
            "text": llm.describe(), "studio_url": STUDIO_URL, "hermes_url": HERMES_URL,
            "active_jobs": len(ACTIVE)}


app.mount("/files", StaticFiles(directory=str(DATA)), name="files")
app.mount("/m", StaticFiles(directory=str(BASE / "mobile"), html=True), name="mobile")   # мобильная программа (PWA)


# ---------- хранилище ----------
# Один замок на проект: фоновые задачи разных этапов больше не затирают записи друг друга,
# а запись через временный файл не оставит битый project.json при сбое питания NAS.
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(pid: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(pid, threading.RLock())


def pdir(pid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{8}", pid or ""):
        raise HTTPException(400, "bad id")
    d = DATA / pid
    if not d.exists():
        raise HTTPException(404, "проект не найден")
    return d


def load(pid: str) -> dict:
    p = json.loads((pdir(pid) / "project.json").read_text("utf-8"))
    for st in STAGES:
        p["status"].setdefault(st, {"state": "todo", "msg": ""})
    p.setdefault("assets", {}).setdefault("images", {})
    p["assets"].setdefault("voice", {})
    return p


def _write(path: Path, data: dict):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, path)


def save(p: dict):
    with _lock(p["id"]):
        p["updated"] = time.time()
        _write(DATA / p["id"] / "project.json", p)


def mutate(pid: str, fn) -> dict:
    """Атомарно: прочитать свежий проект, изменить функцией fn, записать."""
    with _lock(pid):
        p = load(pid)
        fn(p)
        save(p)
        return p


def set_status(pid, stage, state, msg=""):
    def f(p):
        p["status"][stage] = {"state": state, "msg": msg, "t": time.time()}
    p = mutate(pid, f)
    if state == "error" and msg != "остановлено вами":
        e = sys.exc_info()[1]       # вызвали из except: сохраняем и место в коде
        JOURNAL.write("error", jr.STAGE.get(stage, stage), msg, "".join(traceback.format_exception(e)) if e else "", pid, p["name"])


def log(pid, text):
    def f(p):
        p.setdefault("log", []).append(f"{time.strftime('%H:%M:%S')} {text}")
        p["log"] = p["log"][-80:]
    mutate(pid, f)


def add_cost(pid: str, kind: str, provider: str, model: str, usd: float, note: str = ""):
    """Журнал расходов проекта: видно, во что обошёлся ролик и на каком этапе."""
    if not usd and provider not in ("claude", "gemini"):
        return

    def f(p):
        p.setdefault("costs", []).append({"t": time.time(), "kind": kind, "provider": provider,
                                          "model": model, "usd": round(usd or 0, 4), "note": note})
        p["costs"] = p["costs"][-400:]
    mutate(pid, f)


def track(pid: str, kind: str, meta: dict):
    add_cost(pid, kind, meta.get("provider", ""), meta.get("model", ""), meta.get("usd", 0),
             f"{meta.get('tokens', 0)} токенов")
    if meta.get("switched"):
        log(pid, f"Подмена модели: {meta['switched']}")
        JOURNAL.write("warn", "Текст", f"Подмена модели: {meta['switched']}", pid=pid)


def model_label(task: str) -> str:
    prov = (llm.providers_for(task) or ["—"])[0]
    if prov == "claude":
        m = llm.CLAUDE_FAST_MODEL if task == "translate" else llm.CLAUDE_MODEL
        return m.replace("claude-", "Claude ").replace("-", " ").replace(" 5 5", " 5.5").title()
    return "Gemini" if prov == "gemini" else "—"


def notify(note: tuple[str, str, str] | None, tag: str):
    """Уведомление на телефоны. Отдельный поток: медленная сеть не задерживает работу студии."""
    if note:
        threading.Thread(target=PUSH.send, args=(*note, tag), daemon=True).start()


RETRY_MIN = (1, 5, 20, 60, 180)     # через сколько минут автопилот пробует снова после сбоя


def plan_retry(p: dict, minutes: float | None = None):
    """После сбоя назначает следующую попытку. Попытки кончились — остаётся ошибка, и телефон об этом скажет."""
    n = p.get("auto_tries", 0)
    if not p.get("auto") or n >= len(RETRY_MIN):
        return
    m = RETRY_MIN[n] if minutes is None else minutes
    p["auto_tries"] = n + 1
    p["autopilot"].update(retry_at=time.time() + m * 60, msg=p["autopilot"]["msg"] +
                          (f". Продолжу сам через {m} мин" if m else ". Сейчас продолжу сам"))


def _recover_after_restart():
    """После перезапуска контейнера фоновые задачи потеряны: этапы, застрявшие в «работает»,
    честно помечаем ошибкой, чтобы их можно было запустить снова."""
    for f in DATA.glob("*/project.json"):
        try:
            p = json.loads(f.read_text("utf-8"))
            changed = False
            auto = (p.get("autopilot") or {}).get("state") == "running"
            again = bool(p.get("auto") if auto else p.get("job"))
            for st, s in p.get("status", {}).items():
                if s.get("state") == "running":
                    p["status"][st] = {"state": "error", "msg": "прервано перезапуском — " +
                                       ("скоро продолжу" if again else "запустите снова"), "t": time.time()}
                    changed = True
            if auto:
                if p["autopilot"].pop("stop", None):
                    p["autopilot"].update(state="stopped", msg="остановлено вами")
                else:
                    p["autopilot"].update(state="error", msg="прервано перезапуском")
                    plan_retry(p, 0)
                changed = True
                notify(push.autopilot_note(p), p["id"])
            if changed:
                _write(f, p)
        except Exception:
            continue


_recover_after_restart()

# ---------- фоновые задачи ----------
# (pid, этап) → идёт работа. Повторное нажатие кнопки не запускает вторую копию.
ACTIVE: set[tuple[str, str]] = set()
LONG_JOB = 60       # секунд: о более коротких этапах, запущенных вручную, телефон не уведомляем


TASKS: set[asyncio.Task] = set()
RESUME = ("voice", "montage")       # ручные этапы, которые после перезапуска продолжаются сами: бесплатные


def launch(bg: BackgroundTasks | None, pid: str, stage: str, fn, *args, msg="в очереди", key: str | None = None):
    key = key or stage
    if (pid, "autopilot") in ACTIVE and key != "autopilot":
        raise HTTPException(409, "Идёт автопилот — дождитесь его или остановите")
    if ((key in ("montage", "autopilot") and (pid, "excerpts") in ACTIVE)
            or (key == "excerpts" and (pid, "montage") in ACTIVE)):
        raise HTTPException(409, "Дождитесь окончания нарезки или монтажа.")
    if (pid, key) in ACTIVE:
        raise HTTPException(409, "Этот этап уже выполняется")
    ACTIVE.add((pid, key))
    if stage:
        set_status(pid, stage, "running", msg)

    keep = key in RESUME and fn in (run_voice, run_montage)
    if keep:
        def f(p):
            p["job"] = {"stage": key, "args": list(args), "n": (p.get("job") or {}).get("n", 0) + 1}
        mutate(pid, f)
    began = time.monotonic()

    async def runner():
        try:
            if inspect.iscoroutinefunction(fn):
                await fn(pid, *args)
            else:
                await asyncio.to_thread(fn, pid, *args)
        except Exception as e:      # этап сам не записал свою ошибку
            JOURNAL.error(jr.STAGE.get(key, key), e, pid)
            raise
        finally:
            if keep:
                try:
                    mutate(pid, lambda p: p.pop("job", None))
                except Exception:       # проект удалили
                    pass
            ACTIVE.discard((pid, key))
            if key == "autopilot":
                STOP.discard(pid)
            if key == "autopilot" or time.monotonic() - began >= LONG_JOB:
                try:
                    p = load(pid)
                    notify(push.autopilot_note(p) if key == "autopilot" else push.stage_note(p, stage), pid)
                except Exception:       # проект удалили, пока шла работа
                    pass
    if bg:
        bg.add_task(runner)
    else:
        t = asyncio.get_running_loop().create_task(runner())
        TASKS.add(t)
        t.add_done_callback(TASKS.discard)


async def resume_work():
    """Продолжает то, что остановил сбой или перезапуск. Готовые этапы и кадры автопилот пропускает."""
    for f in DATA.glob("*/project.json"):
        pid = f.parent.name
        try:
            p = load(pid)
            if any(i == pid for i, _ in ACTIVE):
                continue
            a, job = p.get("autopilot") or {}, p.get("job")
            if a.get("state") == "error" and 0 < a.get("retry_at", 0) <= time.time():
                mutate(pid, lambda p: p.update(autopilot={"state": "running", "msg": "продолжаю", "t": time.time()}))
                launch(None, pid, "", run_autopilot, AutoReq(**p["auto"]), key="autopilot")
            elif job and job["n"] > 3:      # падает на одном и том же месте: больше не мучаем сервер
                mutate(pid, lambda p: p.pop("job", None))
                set_status(pid, job["stage"], "error", "прервано перезапуском три раза — запустите снова")
            elif job:
                fn = {"voice": run_voice, "montage": run_montage}[job["stage"]]
                launch(None, pid, job["stage"], fn, *job["args"], msg="продолжаю после перезапуска")
        except Exception as e:
            JOURNAL.error("Продолжение работы", e, pid)


async def take_scripts():
    """Сценарии от Claude: новый файл — новый проект и сразу автопилот без платных шагов, с утверждением на телефоне."""
    box = ROOT_DATA / ".script_inbox.json"
    known = json.loads(box.read_text("utf-8")) if box.exists() else {}
    for name, sha, s, why in await mail.fresh({k: v["sha"] for k, v in known.items()}):
        old = known.get(name) or {}
        pid = old.get("pid", "")
        if pid and any(i == pid for i, _ in ACTIVE):
            continue                    # проект занят: заберём в следующий раз
        made = False
        if s is not None:
            try:
                smart.normalize_script(json.loads(json.dumps(s)))
                if not pid or not (DATA / pid / "project.json").exists():
                    title = str(s.get("title_ru") or s.get("title") or name[:-5])
                    pid = create_project(NewProject(name=title[:120], query=str(s.get("title") or title)[:200]))["id"]
                    made = True
                put_script(pid, s)      # переводы из файла сохраняются, но ролик собираем один, английский
                langs = [x for x in s.get("langs") or [] if x in VOICES]        # другие языки озвучки: только если они названы в файле
                if langs and not made:
                    mutate(pid, lambda p: p.get("auto") and p["auto"].update(langs=langs))
            except Exception as e:
                why = str(e)
        known[name] = {"sha": sha, "pid": pid, "why": why}
        _write(box, known)
        if why:
            JOURNAL.write("error", "Почта сценариев", f"Сценарий {name} не принят: {why}", who="Файл сценария", tip="Исправьте файл в ветке scripts.")
            notify(("Сценарий не принят", f"{name}: {why}", "/m/"), "inbox")
        elif made:
            auto = AutoReq(langs=langs or ["en"], paid=False, approve=True).model_dump()
            mutate(pid, lambda p: p.update(auto=auto, auto_tries=0, autopilot={"state": "running", "msg": "запуск", "t": time.time()}))
            launch(None, pid, "", run_autopilot, AutoReq(**auto), key="autopilot")


async def watchdog():
    """Дежурный: раз в 20 секунд продолжает прерванное, раз в 5 минут проверяет почту и подаёт знак «я жив»."""
    n = 0
    while True:
        await asyncio.sleep(20)
        await asyncio.to_thread(JOURNAL.beat, [f"{jr.STAGE.get(k, k)} ({pid})" for pid, k in list(ACTIVE)])
        await resume_work()
        if n % 15 == 0:
            await asyncio.to_thread(JOURNAL.check_dns)
            try:
                if mail.on():
                    await take_scripts()
            except Exception as e:
                JOURNAL.error("Почта сценариев", e)
            try:
                if HEARTBEAT_URL:
                    async with httpx.AsyncClient(timeout=15) as c:
                        await c.get(HEARTBEAT_URL)
            except Exception as e:
                JOURNAL.write("warn", "Сигнал «я жив»", f"Не ушёл: {type(e).__name__}", str(e))
        n += 1


@app.on_event("startup")
async def start_watchdog():
    JOURNAL.start(VERSION)
    t = asyncio.create_task(watchdog())
    TASKS.add(t)


@app.on_event("shutdown")
async def stop_watchdog():
    for t in list(TASKS):
        t.cancel()
    JOURNAL.stop()


@app.exception_handler(Exception)
async def unexpected(request: Request, e: Exception):
    """Непредвиденная ошибка на любой странице: в журнал с местом в коде, человеку — короткий ответ."""
    JOURNAL.error("Страница " + re.sub(r"/[a-f0-9]{8}(?=/|$)", "/…", request.url.path), e)
    return Response('{"detail":"Ошибка студии. Подробности во вкладке «Журнал»."}', status_code=500, media_type="application/json")


@app.get("/api/journal")
def journal_list(level: Literal["", "error", "warn", "info"] = "", limit: int = 200):
    return {"rows": JOURNAL.rows(level, max(1, min(limit, 500))), "health": JOURNAL.health(), "now": time.time()}


# ---------- внешние API: картинки и видео ----------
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


HERMES_FILE_PROMPT = """Generate ONE image with your image generation tool.
Image description: {prompt}
Requirements: wide landscape format (16:9 or the widest available, e.g. 1536x1024), no text, no captions, no watermark.

Do not run any terminal commands and do not upload the file anywhere: it is picked up from your image folder.
Reply with one line: FILE: and the name of the generated file (name only, no folder), otherwise ERROR and the reason."""


def to_png(data: bytes) -> bytes:
    if len(data) < 1000 or not (data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[8:12] == b"WEBP"):
        raise ValueError("not an image")
    if data[:8] != b"\x89PNG\r\n\x1a\n":  # JPEG и WebP приводим к PNG
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "image2", "-vcodec", "png", "pipe:1"],
                           input=data, capture_output=True)
        if r.returncode == 0 and r.stdout:
            data = r.stdout
    return data


def pick_hermes_file(reply: str, before: set[str]) -> bytes:
    """Готовая картинка из папки Hermes (только чтение): по имени из ответа, и только если файл новый."""
    new = {f.name: f for f in HERMES_IMAGES_DIR.iterdir()
           if f.name not in before and f.is_file() and not f.is_symlink()
           and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")}
    named = [n for n in re.findall(r"[\w.\-]+\.(?:png|jpe?g|webp)", reply, re.I) if n in new]
    if not named and "ERROR" not in reply and len(new) == 1:
        named = list(new)
    if not named:
        raise RuntimeError(f"Hermes не прислал картинку. Ответ: {reply[:300]}")
    try:
        return to_png(new[named[-1]].read_bytes())
    except ValueError:
        raise RuntimeError(f"Hermes: файл {named[-1]} не похож на картинку")


async def hermes_from_folder(prompt: str, timeout: int) -> bytes:
    before = {f.name for f in HERMES_IMAGES_DIR.iterdir()}
    body = {"model": HERMES_MODEL, "stream": False,
            "messages": [{"role": "user", "content": HERMES_FILE_PROMPT.format(prompt=prompt)}]}
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(f"{HERMES_URL}/v1/chat/completions", json=body,
                         headers={"Authorization": f"Bearer {HERMES_API_KEY}"})
    if r.status_code != 200:
        raise RuntimeError(f"Hermes {r.status_code}: {r.text[:300]}")
    txt = str(r.json().get("choices", [{}])[0].get("message", {}).get("content", ""))
    return await asyncio.to_thread(pick_hermes_file, txt, before)


async def hermes_image(prompt: str, timeout: int = 900) -> bytes:
    """Картинка через Hermes (подписка ChatGPT/Codex). Hermes сам заливает файл в /api/inbox/<token>."""
    if not HERMES_API_KEY:
        raise RuntimeError("Не задан HERMES_API_KEY (ключ API_SERVER_KEY от Hermes)")
    if HERMES_IMAGES_DIR and HERMES_IMAGES_DIR.is_dir():
        return await hermes_from_folder(prompt, timeout)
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


DREW: ContextVar[str] = ContextVar("drew", default=IMAGE_PROVIDER)      # кто нарисовал последний кадр


async def make_image(prompt: str, ref_png: bytes | None = None) -> bytes:
    """Кадр. Платный Gemini не ответил — рисует Hermes по подписке. Наоборот нельзя: это трата денег без спроса."""
    DREW.set(IMAGE_PROVIDER)
    if IMAGE_PROVIDER == "hermes":
        return await hermes_image(prompt)
    try:
        return await nano_banana(prompt, ref_png)
    except Exception:
        if not HERMES_API_KEY:
            raise
        png = await hermes_image(prompt)
        DREW.set("hermes")
        return png


def add_image_cost(pid: str, kind: str, note: str = ""):
    who = DREW.get()
    add_cost(pid, kind, who, "hermes" if who == "hermes" else IMAGE_MODEL, 0 if who == "hermes" else IMAGE_PRICE_USD, note)


def yt_ok(r: httpx.Response):
    """Ошибка без адреса запроса: в нём ключ YouTube, а текст ошибки виден на экране."""
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube ответил кодом {r.status_code}" + (": закончилась дневная квота или ключ не подходит" if r.status_code in (400, 403) else ""))


async def yt_search(query: str, n: int = 25, days: int = 0) -> list:
    """Поиск + умная оценка: темп просмотров в день, «выброс» относительно подписчиков канала,
    вовлечённость. Шортсы уходят вниз — нам нужен образец длинного ролика."""
    if not YT_KEY:
        raise RuntimeError("Не задан YOUTUBE_API_KEY в .env")
    async with httpx.AsyncClient(timeout=30) as c:
        s = await c.get(
            "https://www.googleapis.com/youtube/v3/search",
            params=dict(part="snippet", q=query, type="video", order="viewCount",
                        maxResults=n, key=YT_KEY,
                        **({"relevanceLanguage": "en", "publishedAfter": time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - days * 86400))} if days else {})),
        )
        yt_ok(s)
        ids = [i["id"]["videoId"] for i in s.json().get("items", [])]
        if not ids:
            return []
        v = await c.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params=dict(part="snippet,statistics,contentDetails", id=",".join(ids), key=YT_KEY),
        )
        yt_ok(v)
        items = v.json().get("items", [])
        ch_ids = sorted({it["snippet"]["channelId"] for it in items})
        subs = {}
        if ch_ids:
            ch = await c.get("https://www.googleapis.com/youtube/v3/channels",
                             params=dict(part="statistics", id=",".join(ch_ids[:50]), key=YT_KEY))
            if ch.status_code == 200:
                for it in ch.json().get("items", []):
                    st = it.get("statistics", {})
                    if not st.get("hiddenSubscriberCount"):
                        subs[it["id"]] = int(st.get("subscriberCount", 0) or 0)
    out = []
    for it in items:
        st = it.get("statistics", {})
        out.append({
            "id": it["id"],
            "url": f"https://www.youtube.com/watch?v={it['id']}",
            "title": it["snippet"]["title"],
            "channel": it["snippet"]["channelTitle"],
            "channel_id": it["snippet"]["channelId"],
            "published": it["snippet"]["publishedAt"][:10],
            "published_at": it["snippet"]["publishedAt"],
            "views": int(st.get("viewCount", 0)),
            "likes": int(st.get("likeCount", 0)),
            "comments": int(st.get("commentCount", 0)),
            "duration": it["contentDetails"]["duration"],
            "thumb": it["snippet"]["thumbnails"].get("medium", {}).get("url", ""),
        })
    return smart.score_videos(out, subs)


async def yt_usual(channels: list[str]) -> dict:
    """Последние ролики каналов: список загрузок и цифры, 2 единицы квоты на канал (поиск стоит 100).
    Канал не ответил — его просто не с чем сравнивать, лента от этого не ломается."""
    api, gate, out = "https://www.googleapis.com/youtube/v3/", asyncio.Semaphore(5), {}

    async def one(c, ch):
        async with gate:
            try:
                r = await c.get(api + "playlistItems", params=dict(part="contentDetails", playlistId="UU" + ch[2:], maxResults=50, key=YT_KEY))
                yt_ok(r)
                ids = [i["contentDetails"]["videoId"] for i in r.json().get("items", [])]
                if not ids:
                    return
                r = await c.get(api + "videos", params=dict(part="snippet,statistics,contentDetails", id=",".join(ids), key=YT_KEY))
                yt_ok(r)
                out[ch] = [{"id": v["id"], "views": int(v.get("statistics", {}).get("viewCount", 0)),
                            "seconds": smart._iso_dur(v["contentDetails"].get("duration", "")),
                            "days": (time.time() - calendar.timegm(time.strptime(v["snippet"]["publishedAt"][:19], "%Y-%m-%dT%H:%M:%S"))) / 86400}
                           for v in r.json().get("items", [])]
            except (httpx.HTTPError, RuntimeError, KeyError, ValueError):
                return
    async with httpx.AsyncClient(timeout=30) as c:
        await asyncio.gather(*(one(c, ch) for ch in channels if ch.startswith("UC")))
    return out


# ---------- этапы ----------
async def run_search(pid: str):
    p = load(pid)
    try:
        set_status(pid, "search", "running", "Ищу на YouTube…")
        res = await yt_search(p["query"])
        mutate(pid, lambda p: p.update(search_results=res))
        best = next((v for v in res if not v["is_short"]), None)
        set_status(pid, "search", "waiting" if not p.get("video") else "done",
                   f"{len(res)} видео" + (f", лучший: {best['title'][:40]}" if best else ""))
    except Exception as e:
        set_status(pid, "search", "error", str(e))
        log(pid, f"Ошибка поиска: {e}")


async def run_summary(pid: str):
    p = load(pid)
    try:
        set_status(pid, "summary", "running", "Gemini смотрит видео…")
        data, meta = await llm.ask_json("summary", smart.SUMMARY_PROMPT, smart.SUMMARY_SCHEMA,
                                        parts=[{"file_data": {"file_uri": p["video"]["url"]}}])
        track(pid, "сводка", meta)
        mutate(pid, lambda p: p.update(summary=data))
        set_status(pid, "summary", "done", f"{len(data.get('key_facts', []))} фактов")
        log(pid, "Сводка готова")
    except Exception as e:
        set_status(pid, "summary", "error", str(e))
        log(pid, f"Ошибка сводки: {e}")


def angle_of(p: dict) -> str:
    """Чей это ролик: у жанра из ленты свой угол, у истории и старых проектов — угол канала."""
    return feed.ANGLES.get(p.get("genre")) or CHANNEL_ANGLE


def _research(p: dict) -> str:
    return json.dumps(p.get("summary", {}), ensure_ascii=False, indent=1)


async def _review(pid: str, script: dict) -> tuple[dict, dict | None]:
    """Шеф-редактор: оценка, сверка фактов с исследованием, переписывание слабых сцен."""
    p = load(pid)
    set_status(pid, "script", "running", f"{model_label('review')} редактирует и сверяет факты…")
    slim = {k: script[k] for k in ("title", "hook", "style_bible", "scenes")}
    review, meta = await llm.ask_json(
        "review", smart.REVIEW_PROMPT.format(angle=angle_of(load(pid)), research=_research(p),
                                             script=json.dumps(slim, ensure_ascii=False, indent=1)),
        smart.REVIEW_SCHEMA, on_switch=lambda m: log(pid, m))
    track(pid, "редактура", meta)
    before = json.loads(json.dumps(script))
    script, changed = smart.apply_review(script, review)
    script = smart.normalize_script(script)
    review.update(changed=changed, provider=meta["provider"], model=meta["model"], at=time.time(),
                  unsupported=sum(1 for f in review.get("fact_flags", []) if f["verdict"] != "supported"))
    review.pop("revised_scenes", None)
    return script, {"review": review, "draft": before}


async def run_script(pid: str, minutes: int, review: bool = True):
    p = load(pid)
    try:
        set_status(pid, "script", "running", f"{model_label('script')} пишет сценарий…")
        prompt = smart.SCRIPT_PROMPT.format(angle=angle_of(load(pid)), minutes=minutes,
                                            n_scenes=smart.scenes_for(minutes), research=_research(p))
        script, meta = await llm.ask_json("script", prompt, smart.SCRIPT_SCHEMA,
                                          on_switch=lambda m: log(pid, m))
        track(pid, "сценарий", meta)
        script = smart.normalize_script(script)
        script["minutes"] = minutes
        extra = {"review": None, "draft": None}
        if review and SCRIPT_REVIEW and llm.providers_for("review"):
            try:
                script, extra = await _review(pid, script)
            except Exception as e:  # редактура — бонус: без неё сценарий всё равно годится
                log(pid, f"Редактура не удалась, оставляю черновик: {e}")

        def f(p):
            p["script"] = script
            p["review"] = extra["review"]
            p["script_draft"] = extra["draft"]
        mutate(pid, f)
        r = extra["review"]
        set_status(pid, "script", "done", f"{len(script['scenes'])} сцен" +
                   (f", оценка {r['score']}/10, исправлено {r['changed']}" if r else ""))
        if load(pid)["status"]["images"]["state"] in ("todo", "done"):
            set_status(pid, "images", "waiting", "Сгенерируйте кадры")
        log(pid, "Сценарий готов" + (f" и отредактирован ({r['changed']} сцен)" if r else ""))
    except Exception as e:
        set_status(pid, "script", "error", str(e))
        log(pid, f"Ошибка сценария: {e}")


async def run_storyboard(pid: str, per: int = 3, force: bool = False):
    """Разворачивает сцены в несколько планов. Готовые раскадровки не трогает, если не попросили."""
    try:
        p = load(pid)
        s = p["script"]
        todo = [sc for sc in s["scenes"] if force or not sc.get("shots")]
        added = 0
        for k in range(0, len(todo), 8):
            part = todo[k:k + 8]
            set_status(pid, "script", "running", f"Раскадровка: сцены {k + 1}–{k + len(part)} из {len(todo)}")
            src = [{f: sc.get(f, "") for f in ("n", "narration", "image_prompt", "motion_prompt")} for sc in part]
            data, meta = await llm.ask_json("shots", shots.STORYBOARD_PROMPT.format(
                angle=angle_of(load(pid)), per=per, extra=per - 1, style=s.get("style_bible", ""),
                scenes=json.dumps(src, ensure_ascii=False)), shots.STORYBOARD_SCHEMA, on_switch=lambda m: log(pid, m))
            track(pid, "раскадровка", meta)
            want = {sc["n"] for sc in part}
            data["scenes"] = [x for x in data["scenes"] if x["n"] in want]
            for x in data["scenes"]:
                x["shots"] = x["shots"][:per - 1]
            # старые планы этих сцен больше не подходят: клипы и кадры не удаляем, а убираем в архив
            for sc in part:
                archive_shots(pid, sc["n"])
            mutate(pid, lambda p: shots.apply_storyboard(p["script"], data))
            added += sum(len(x["shots"]) for x in data["scenes"])
        total = len(shots.of_script(load(pid)["script"]))
        set_status(pid, "script", "done", f"{len(s['scenes'])} сцен, {total} планов")
        set_status(pid, "images", "waiting", "Нарисуйте кадры новых планов")
        log(pid, f"Раскадровка готова: добавлено планов {added}")
    except Exception as e:
        set_status(pid, "script", "error", str(e))
        log(pid, f"Ошибка раскадровки: {e}")


# ---------- карты и сверка с историей ----------
def _asker(pid: str, note: str):
    async def ask(task, prompt, schema):
        data, meta = await llm.ask_json(task, prompt, schema, on_switch=lambda m: log(pid, m))
        track(pid, note, meta)
        return data
    return ask


def whole_map(sc: dict) -> bool:
    return bool(sc.get("map")) and sc["map"]["share"] >= .99


async def run_maps(pid: str, force: bool = False):
    """ИИ выбирает сцены для карт и схем боя. Готовые карты не трогает, если не попросили."""
    try:
        ask = _asker(pid, "карты")
        todo = [sc for sc in load(pid)["script"]["scenes"] if (force or not sc.get("map")) and not (sc.get("cite") and (sc.get("map") or {}).get("kind") == "quote")]
        made, skipped = {}, []
        for k in range(0, len(todo), 12):
            part = todo[k:k + 12]
            set_status(pid, "script", "running", f"Карты: сцены {part[0]['n']}–{part[-1]['n']}")
            data = await ask("maps", maps.MAP_PROMPT.format(atlas=maps.atlas.describe(), scenes="\n".join(
                f"[{sc['n']}] {sc['narration']}" for sc in part)), maps.MAP_SCHEMA)
            by = {sc["n"]: sc for sc in part}
            for m in data["maps"]:
                if m["n"] not in by:
                    continue
                keys = [sh["key"] for sh in shots.of_scene(by[m["n"]])]
                try:
                    if m["kind"] in ("quote", "scroll"):
                        m["image"] = keys[0]
                    made[m["n"]] = maps.normalize({**m, "share": 1 if m["kind"] == "battle" else .65 if m["kind"] == "map" else .55,
                                                   "insets": keys[:2] if m["kind"] == "battle" else []})
                except (ValueError, TypeError) as e:
                    skipped.append(f"{m['n']}: {e}")

        def f(p):
            for sc in p["script"]["scenes"]:
                if sc["n"] in made:
                    sc["map"] = made[sc["n"]]
        mutate(pid, f)
        set_status(pid, "script", "done", f"{len(made)} карт добавлено, проверьте историю")
        log(pid, f"Карты: добавлено {len(made)}" + (f", пропущено: {'; '.join(skipped)[:300]}" if skipped else ""))
    except Exception as e:
        set_status(pid, "script", "error", str(e))
        log(pid, f"Ошибка карт: {e}")


def live_clip(pid: str, img: Path, sh: dict, dur: float, move: str) -> Path:
    """Живой клип из кадра: объём, небо, огонь, снег. Одинаковый второй раз не рисует. Не вышло — остаётся сам кадр."""
    box, fx = pdir(pid).resolve() / "motion", motion.effects(sh)
    out = box / f"{img.stem}.{motion.fingerprint(img, dur, move, fx)}.mp4"
    try:
        if not out.exists():
            t = time.time()
            motion.render(img, dur, move, fx, out)
            log(pid, f"Ожил план {img.stem}: {dur:.1f} с видео за {time.time() - t:.0f} с")
            for old in sorted(box.glob(f"{img.stem}.*.mp4"), key=lambda f: -f.stat().st_mtime)[3:]:
                old.unlink(missing_ok=True)
        return out
    except Exception as e:
        log(pid, f"План {img.stem} пошёл обычным кадром: {e}")
        return img


def scene_slots(sc: dict, text: str, speech: float, count: int) -> tuple[list, int | None]:
    """Длины планов сцены вместе с тишиной после реплики и номер вставки (карта, свиток, цитата) или None."""
    low, at = sc.get("min_shot"), None
    if sc.get("map"):
        slots, at = maps.layout(text, speech, sc["map"], count, low)
        shown = count if whole_map(sc) else len(slots) - 1
    else:
        slots = shots.cuts(text, speech, count, low)
        shown = len(slots)
    return shots.hold(slots, sc.get("pause") or 0, count > shown, low), at


def flow_plan(p: dict, exact: bool = True) -> list[dict]:
    """Планы без клипа, которые попадут в ролик, с оценкой: где бонусы Flow нужнее всего. Без ИИ, бесплатно.
    exact=False — длину реплики прикидываем по словам, не запуская ffprobe на каждую сцену."""
    d, out, prev = pdir(p["id"]), [], None
    for sc in (p.get("script") or {}).get("scenes", []):
        new, prev = sc.get("chapter") != prev, sc.get("chapter")
        audio = d / "audio" / "en" / f"{sc['n']:03d}.mp3"
        dur = (ffprobe_dur(audio) if exact and audio.exists() else smart.words(sc["narration"]) / 2.5) + .35
        got = [sh for sh in shots.of_scene(sc) if (d / "images" / f"{sh['key']}.png").exists() or list((d / "clips").glob(f"{sh['key']}.*"))]
        slots, at = scene_slots(sc, sc["narration"], dur, len(got))
        count = len(slots) - (at is not None)
        for sh in got[:count]:
            if (d / "images" / f"{sh['key']}.png").exists() and not list((d / "clips").glob(f"{sh['key']}.*")):
                score_, why = motion.flow_score(sh, sc["n"] == 1 and sh["s"] == 1, new and sh["s"] == 1)
                tough = motion.hard(sh)
                if tough:
                    score_, why = score_ + 3, tough if why == motion.CALM else f"{tough}, {why}"
                out.append({"key": sh["key"], "who": "flow" if tough else "laptop", "n": sc["n"], "s": sh["s"], "beat": sh["beat"], "score": score_, "why": why, "prompt": shots.flow_prompt(sh),
                            "image": f"/files/{p['id']}/images/{sh['key']}.png", "save_as": f"scene-{sh['key'].replace('_', '-')}.mp4"})
    best = motion.pick([c for c in out if c["who"] == "flow"], FLOW_PER_DAY)
    return sorted(({**c, "pick": c["key"] in best} for c in out), key=lambda c: (not c["pick"], c["who"] != "laptop", -c["score"], c["key"]))


CARD_SEC = 3.2      # заставка главы


def map_clip(pid: str, sc: dict, dur: float, lang: str, pre: str = "") -> Path:
    """Готовая карта сцены нужной длины. Одинаковую второй раз не рисует."""
    d = pdir(pid).resolve()
    box, img = d / "maps", d / "images"
    out = box / f"{pre}{sc['n']:03d}_{maps.fingerprint(sc['map'], dur, lang, img)}.mp4"
    if not out.exists():
        maps.render(sc["map"], dur, lang, img, out)
        for old in sorted(box.glob(f"{pre}{sc['n']:03d}_*.mp4"), key=lambda f: -f.stat().st_mtime)[6:]:
            old.unlink(missing_ok=True)
    return out


def run_map_preview(pid: str, n: int):
    try:
        sc = load(pid)["script"]["scenes"][n - 1]
        audio = pdir(pid) / "audio" / "en" / f"{n:03d}.mp3"
        dur = (ffprobe_dur(audio) if audio.exists() else smart.words(sc["narration"]) / 2.5) + .35
        slots, at = scene_slots(sc, sc["narration"], dur, len(scene_media(pdir(pid), sc)))
        map_clip(pid, sc, max(slots[at], 3.0) + (shots.XFADE if at < len(slots) - 1 else 0.1), "en")
        log(pid, f"Карта сцены {n} нарисована")
        mutate(pid, lambda p: p.setdefault("map_errors", {}).pop(str(n), None))
    except Exception as e:
        log(pid, f"Карта сцены {n}: {e}")
        mutate(pid, lambda p: p.setdefault("map_errors", {}).__setitem__(str(n), str(e)[:300]))


async def check_facts(pid: str, force: bool = False):
    """Сверяет с источниками сцены, которые ещё не проверены или изменились."""
    p = load(pid)
    old = p.get("facts") or {}
    seen = dict(old.get("seen") or {})
    todo = [sc for sc in p["script"]["scenes"] if force or seen.get(str(sc["n"])) != facts.scene_fp(sc)]
    if not force:
        todo = [sc for sc in todo if not (sc.get("sources") and sc.get("checked") == facts.scene_fp(sc))]
    if todo:
        res = await facts.check(todo, _asker(pid, "сверка с историей"), lambda m: set_status(pid, "script", "running", m))
        nums = {sc["n"] for sc in todo}
        ok = {c["id"]: c for c in old.get("claims") or [] if c.get("accepted")}
        for c in res["claims"]:
            if c["id"] in ok:
                c.update(accepted=ok[c["id"]]["accepted"])
        total = len(p["script"]["scenes"])

        def f(p):
            p["facts"] = {"at": time.time(), "seen": {**seen, **{str(sc["n"]): facts.scene_fp(sc) for sc in todo}},
                          "claims": sorted([c for c in old.get("claims") or [] if c["n"] not in nums and c["n"] <= total] + res["claims"], key=lambda c: c["n"]),
                          "fixes": {**{k: v for k, v in (old.get("fixes") or {}).items() if int(k) not in nums}, **res["fixes"]}}
        mutate(pid, f)
    p = load(pid)
    bad = facts.problems(p["script"], p.get("facts"))
    n = len((p.get("facts") or {}).get("claims") or [])
    set_status(pid, "script", "done", f"История: проверено {n} фактов" + (f", исправить {len(bad)}" if bad else ", всё подтверждено"))
    log(pid, f"Сверка с историей: фактов {n}, требуют внимания {len(bad)}")


async def run_facts(pid: str, force: bool = False):
    try:
        await check_facts(pid, force)
    except Exception as e:
        set_status(pid, "script", "error", f"проверка истории: {e}")
        log(pid, f"Ошибка проверки истории: {e}")


def fix_facts(pid: str) -> int:
    """Подставляет исправленные реплики. Кадры и планы остаются: меняется только текст диктора."""
    done = []

    def f(p):
        fx = (p.get("facts") or {}).get("fixes") or {}
        bad = {x["n"] for x in facts.problems(p["script"], p.get("facts"))}
        p["script_draft"] = json.loads(json.dumps(p["script"]))
        mine = ru_edits(p)
        for sc in p["script"]["scenes"]:
            if sc["n"] in bad and fx.get(str(sc["n"])) and not sc.get("cite") and sc["n"] not in mine:
                sc["narration"] = fx[str(sc["n"])]
                done.append(sc["n"])
        p["script"] = smart.normalize_script(p["script"])
        if p.get("review") and done:
            p["review"]["stale"] = True
    mutate(pid, f)
    log(pid, f"Реплики исправлены по источникам: сцены {done}")
    return len(done)


async def run_fix_facts(pid: str):
    try:
        fix_facts(pid)
        await check_facts(pid)
    except Exception as e:
        set_status(pid, "script", "error", f"проверка истории: {e}")
        log(pid, f"Ошибка проверки истории: {e}")


def archive_shots(pid: str, n: int):
    d = DATA / pid
    for sub in ("images", "clips"):
        for f in (d / sub).glob(f"{n:03d}_[2-9].*"):
            (d / "archive" / sub).mkdir(parents=True, exist_ok=True)
            os.replace(f, d / "archive" / sub / f"{f.stem}_{int(time.time())}{f.suffix}")


async def run_review(pid: str):
    try:
        script, extra = await _review(pid, load(pid)["script"])

        def f(p):
            p["script"] = script
            p["review"] = extra["review"]
            p["script_draft"] = extra["draft"]
        mutate(pid, f)
        r = extra["review"]
        set_status(pid, "script", "done", f"{len(script['scenes'])} сцен, оценка {r['score']}/10, исправлено {r['changed']}")
        log(pid, f"Повторная редактура: {r['verdict']}")
    except Exception as e:
        set_status(pid, "script", "error", str(e))
        log(pid, f"Ошибка редактуры: {e}")


def stale_keys(p: dict) -> list[str]:
    """Кадры, промпт которых поменялся после генерации (правка сценария, редактура, новый стиль)."""
    d = DATA / p["id"] / "images"
    rec = p.get("assets", {}).get("images", {})
    out = []
    for sh in shots.of_script(p.get("script")):
        ak = shots.asset_key(sh["key"])
        if (d / f"{sh['key']}.png").exists() and ak in rec and rec[ak] != smart.image_fp(p["script"], sh):
            out.append(sh["key"])
    return out


def stale_images(p: dict) -> list[int]:
    return [int(k) for k in stale_keys(p) if "_" not in k]


def not_needed(script: dict) -> set[str]:
    """Кадры сцен, которые целиком занимает карта. Врезки и портреты карт рисовать всё равно надо."""
    used = {k for sc in script["scenes"] if sc.get("map") for k in maps.images_of(sc["map"])}
    return {sh["key"] for sc in script["scenes"] if whole_map(sc) for sh in shots.of_scene(sc)} - used


def missing_images(p: dict) -> list[str]:
    """Планы, для которых нужно рисовать: нет ни кадра, ни клипа, либо кадр устарел."""
    d = DATA / p["id"]
    stale = set(stale_keys(p))
    skip = not_needed(p["script"])
    return [sh["key"] for sh in shots.of_script(p["script"]) if sh["key"] not in skip and (sh["key"] in stale or
            not (d / "images" / f"{sh['key']}.png").exists() and not list((d / "clips").glob(f"{sh['key']}.*")))]


async def run_images(pid: str, only: str | None = None, force: bool = False, notes: dict | None = None):
    """notes — {план: что исправить}: перерисовать только эти планы, прежние кадры уходят в архив."""
    d = pdir(pid)
    imgdir = d / "images"
    imgdir.mkdir(exist_ok=True)
    p = load(pid)
    s = p["script"]
    skip = not_needed(s) - {only}
    plan = [sh for sh in shots.of_script(s) if sh["key"] not in skip]
    style = s.get("style_bible", "")
    stale = set(stale_keys(p))
    failed = []
    try:
        todo = [sh for sh in plan if sh["key"] == only] if only else \
            [sh for sh in plan if sh["key"] in notes] if notes else \
            [sh for sh in plan if force or not (imgdir / f"{sh['key']}.png").exists() or sh["key"] in stale]
        for k, sh in enumerate(todo, 1):
            key = sh["key"]
            if pid in STOP:     # кадры платные: останавливаемся сразу, а не после последнего
                break
            set_status(pid, "images", "running", f"Кадр {key} ({k}/{len(todo)})")
            prompt = (f"{style}\n\nScene: {sh['image_prompt']}\n\n"
                      "Cinematic 16:9 film still, photorealistic, no text, no captions, no watermark.")
            if notes:
                prompt += "\n\n" + notes[key]
            # образец: для плана сцены — её главный кадр (те же герои), для сцены — кадр 1 (стиль ролика)
            ref_path = imgdir / (f"{sh['n']:03d}.png" if sh["s"] > 1 else "001.png")
            ref = ref_path.read_bytes() if key != "001" and ref_path.exists() else None
            try:
                png = await make_image(prompt, ref)
            except Exception as e:  # один отклонённый кадр не должен останавливать остальные
                failed.append(f"{key}: {str(e)[:160]}")
                log(pid, f"Кадр {key} не получился ({IMAGE_PROVIDER}): {e}")
                if len(failed) >= 3 and len(failed) == k:
                    raise RuntimeError(f"три кадра подряд не получились, остановился. {failed[-1]}")
                continue
            if notes and (imgdir / f"{key}.png").exists():
                (d / "archive" / "images").mkdir(parents=True, exist_ok=True)
                os.replace(imgdir / f"{key}.png", d / "archive" / "images" / f"{key}_{int(time.time())}.png")
            (imgdir / f"{key}.png").write_bytes(png)
            fpv = smart.image_fp(s, sh)
            mutate(pid, lambda p: p["assets"]["images"].__setitem__(shots.asset_key(key), fpv))
            add_image_cost(pid, "кадр", f"план {key}")
            log(pid, f"Кадр {key} готов")
        have = sum(1 for sh in plan if (imgdir / f"{sh['key']}.png").exists())
        left = len(set(stale_keys(load(pid))) - skip)
        msg = f"{have}/{len(plan)} кадров" + (f", устарело {left}" if left else "")
        if failed:
            set_status(pid, "images", "error", f"{msg}. Не получились — {'; '.join(failed)}")
        else:
            set_status(pid, "images", "done" if have >= len(plan) and not left else "waiting", msg)
    except Exception as e:
        set_status(pid, "images", "error", str(e))
        log(pid, f"Ошибка кадров ({IMAGE_PROVIDER}): {e}")


def drawn_keys(p: dict) -> list[str]:
    """Кадры, которые есть на диске и нужны ролику."""
    d, skip = DATA / p["id"] / "images", not_needed(p["script"])
    return [sh["key"] for sh in shots.of_script(p["script"]) if sh["key"] not in skip and (d / f"{sh['key']}.png").exists()]


def frames_state(p: dict) -> dict:
    return quality.state(p, DATA / p["id"] / "images", drawn_keys(p))


async def check_frames(pid: str, force: bool = False) -> list[str]:
    """Смотрит непроверенные кадры, сцена за сценой. Возвращает планы с грубыми ошибками."""
    p = load(pid)
    s, d = p["script"], DATA / pid / "images"
    todo = set(drawn_keys(p)) - (set() if force else set(frames_state(p)))
    scenes = [(sc, [sh for sh in shots.of_scene(sc) if sh["key"] in todo]) for sc in s["scenes"]]
    scenes = [(sc, own) for sc, own in scenes if own]
    for i, (sc, own) in enumerate(scenes, 1):
        if pid in STOP:
            break
        set_status(pid, "images", "running", f"Проверяю кадры сцены {sc['n']} ({i}/{len(scenes)})")
        keys = [sh["key"] for sh in own]
        marks = {k: quality.stamp(d / f"{k}.png") for k in keys}
        parts = await asyncio.to_thread(quality.parts, [(sh, d / f"{sh['key']}.png") for sh in own])
        data, meta = await llm.ask_json("frames", quality.ask_text(s, sc, keys, angle_of(p)), quality.FRAMES_SCHEMA, parts=parts)
        track(pid, "контроль кадров", meta)
        got = quality.read(data, keys)

        def f(p):
            rec = p.setdefault("frames", {})
            for k, r in got.items():
                rec[k] = {**r, "img": marks[k], "tries": rec.get(k, {}).get("tries", 0)}
        mutate(pid, f)
    p = load(pid)
    st, total = frames_state(p), len(drawn_keys(p))
    bad, left = quality.bad_keys(st), total - len(st)
    msg = f"Проверено кадров {len(st)} из {total}" + (f", с ошибками {len(bad)}" if bad else "")
    set_status(pid, "images", "waiting" if bad or left or missing_images(p) else "done", msg)
    log(pid, f"Контроль кадров: {msg}" + (f" ({', '.join(bad)})" if bad else ""))
    return bad


async def fix_frames(pid: str, keys: list[str]) -> str:
    """Перерисовывает забракованные кадры с указанием, что исправить, и проверяет их снова.
    Возвращает текст ошибки, если часть кадров нарисовать не удалось: у них остаётся прежний кадр."""
    st = frames_state(load(pid))
    notes = {k: quality.redraw_note(st[k]) for k in keys if k in st}

    def f(p):
        for k in notes:
            p["frames"][k]["tries"] = p["frames"][k].get("tries", 0) + 1
    mutate(pid, f)
    await run_images(pid, notes=notes)
    drew = load(pid)["status"]["images"]
    await check_frames(pid)
    return drew["msg"] if drew["state"] == "error" else ""


async def run_check_frames(pid: str, force: bool = False):
    try:
        await check_frames(pid, force)
    except Exception as e:
        set_status(pid, "images", "error", f"проверка кадров: {e}")
        log(pid, f"Ошибка проверки кадров: {e}")


async def run_fix_frames(pid: str):
    try:
        if err := await fix_frames(pid, quality.bad_keys(frames_state(load(pid)))):
            set_status(pid, "images", "error", err)
    except Exception as e:
        set_status(pid, "images", "error", f"проверка кадров: {e}")
        log(pid, f"Ошибка проверки кадров: {e}")


def clip_count(d: Path, scenes: list) -> int:
    return sum(1 for sc in scenes for sh in shots.of_scene(sc) if list((d / "clips").glob(f"{sh['key']}.*")))


def clips_status(pid: str):
    scenes = (load(pid).get("script") or {}).get("scenes", [])
    have, total = clip_count(pdir(pid), scenes), sum(len(shots.of_scene(sc)) for sc in scenes)
    set_status(pid, "scenes", "done" if have >= total else "waiting", f"{have}/{total} клипов")


async def run_veo(pid: str, nums: list[int]):
    d = pdir(pid)
    p = load(pid)
    scenes = {sc["n"]: sc for sc in p["script"]["scenes"]}
    style = p["script"].get("style_bible", "")
    try:
        for k, n in enumerate(nums, 1):
            img = d / "images" / f"{n:03d}.png"
            if not img.exists():
                raise RuntimeError(f"нет кадра для сцены {n}")
            prefix = f"Veo: сцена {n} ({k}/{len(nums)})"
            set_status(pid, "scenes", "running", prefix)
            prompt = (f"{scenes[n]['motion_prompt']} Keep the style: {style[:300]}. "
                      "Cinematic, smooth camera motion, no text on screen.")
            mp4 = await veo_animate(img.read_bytes(), prompt,
                                    on_wait=lambda t: set_status(pid, "scenes", "running", f"{prefix}, {t} сек"))
            for old in (d / "clips").glob(f"{n:03d}.*"):
                old.unlink()
            (d / "clips" / f"{n:03d}.mp4").write_bytes(mp4)
            add_cost(pid, "клип Veo", "veo", VEO_MODEL, 8 * VEO_PRICE_PER_SEC, f"сцена {n}")
            log(pid, f"Veo: клип сцены {n} готов")
        clips_status(pid)
    except Exception as e:
        set_status(pid, "scenes", "error", str(e))
        log(pid, f"Ошибка Veo: {e}")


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
        add_image_cost(pid, "превью")
        set_status(pid, "montage", "done", "превью готово")
        log(pid, "Фон обложки готов")
        for lang, c in (load(pid).get("covers") or {}).items():      # надписи прежние, фон новый
            await asyncio.to_thread(cover.make, out, lang, c["items"])
    except Exception as e:
        set_status(pid, "montage", "error", str(e))
        log(pid, f"Ошибка превью: {e}")


async def run_covers(pid: str, lang: str):
    """Три обложки с цепляющей надписью: тексты придумывает модель, рисует сервер."""
    try:
        p = load(pid)
        s, out = p["script"], pdir(pid) / "output"
        set_status(pid, "montage", "running", f"Придумываю надписи для обложки ({lang})…")
        title = (((p.get("seo") or {}).get(lang) or {}).get("titles") or [s.get("title", "")])[0]
        data, meta = await llm.ask_json("seo", cover.HOOKS_PROMPT.format(
            angle=angle_of(p), lang=VOICES[lang][0], title=title,
            scenes="\n".join(f"{sc['n']}. {sc['narration']}" for sc in s["scenes"])), cover.HOOKS_SCHEMA, on_switch=lambda m: log(pid, m))
        track(pid, f"надписи обложки {lang}", meta)
        items = cover.hooks(data, len(s["scenes"]))
        if not items:
            raise RuntimeError("модель не дала ни одной годной надписи, попробуйте ещё раз")
        await asyncio.to_thread(cover.make, out, lang, items)
        mutate(pid, lambda p: p.setdefault("covers", {}).__setitem__(lang, {"items": items, "pick": 0}))
        set_status(pid, "montage", "done", f"обложки готовы: {len(items)}")
        log(pid, "Обложки: " + " / ".join(h["text"] for h in items))
    except Exception as e:
        set_status(pid, "montage", "error", f"обложка: {e or type(e).__name__}")
        log(pid, f"Ошибка обложки: {e or type(e).__name__}")


async def run_shorts(pid: str, lang: str):
    """Один Short из готового сценария: история и экраны от модели, сверка с фильмом, голос, рисование."""
    try:
        p, d = load(pid), pdir(pid).resolve()
        s, note = p["script"], lambda m: log(pid, m)
        bad = {x["n"] for x in facts.problems(s, p.get("facts"))} if FACT_GATE else set()
        scenes, have, menu = [sc for sc in s["scenes"] if sc["n"] not in bad], {}, []
        for sc in scenes:
            menu.append(f"Сцена {sc['n']}. {sc['narration']}")
            for sh in shots.of_scene(sc):
                img = d / "images" / f"{sh['key']}.png"
                if img.exists():
                    clip = next(iter(sorted((d / "clips").glob(f"{sh['key']}.*"))), img)
                    have[sh["key"]] = (img, clip if clip.suffix.lower() not in cut.IMG else img)
                    menu.append(f"  {sh['key']}: {sh['image_prompt'][:170]}")
        if len(have) < 6:
            raise RuntimeError("мало проверенных сцен с кадрами, нужно хотя бы 6 кадров")
        old = [x["title"] for x in p.get("shorts") or []]
        used = ("Эти истории уже взяты, выбери другую: " + "; ".join(old) + "\n") if old else ""
        ask = shorts.PROMPT.format(angle=angle_of(p), film=s.get("title", ""), lang=VOICES[lang][0], used=used, scenes="\n".join(menu))
        film, plan, extra = "\n".join(sc["narration"] for sc in scenes), None, ""
        for go in range(5):
            set_status(pid, "montage", "running", "Shorts: придумываю историю" if not go else "Shorts: исправляю текст")
            data, meta = await llm.ask_json("script", ask + extra, shorts.SCHEMA, on_switch=note)
            track(pid, "текст Shorts", meta)
            try:
                got = shorts.clean(data, set(have), strict=go < 3)
            except ValueError as e:
                extra = f"\n\nПрошлый вариант не подошёл: {e}. Сделай заново."
                log(pid, f"Shorts, прошу другой вариант: {e}")
                continue
            set_status(pid, "montage", "running", "Shorts: сверяю каждую фразу с фильмом")
            lines = [got["title"], *(b["say"] for b in got["beats"])]
            data, meta = await llm.ask_json("facts", shorts.CHECK_PROMPT.format(
                film=film, lines="\n".join(f"{i}. {x}" for i, x in enumerate(lines, 1))), shorts.CHECK_SCHEMA, on_switch=note)
            track(pid, "проверка Shorts", meta)
            seen = {x["n"]: x for x in data["lines"]}
            wrong = [f"«{x}» — {(seen.get(i) or {}).get('why') or 'не проверено'}" for i, x in enumerate(lines, 1) if not (seen.get(i) or {}).get("ok")]
            if not wrong:
                plan = got
                break
            log(pid, "Shorts, правлю неточности: " + "; ".join(wrong)[:400])
            extra = "\n\nПрошлый вариант: " + " / ".join(lines) + "\nИсправь неточности и верни весь ролик заново: " + "; ".join(wrong)
        if not plan:
            raise RuntimeError("не получился точный текст за пять попыток, нажмите ещё раз")
        sid = uuid.uuid4().hex[:6]
        work, out = d / "work" / f"short_{sid}", d / "output"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        out.mkdir(exist_ok=True)
        try:
            set_status(pid, "montage", "running", "Shorts: озвучиваю")
            said = []
            for i, b in enumerate(plan["beats"]):
                f = work / f"{i:02d}.mp3"
                for go in range(3):
                    try:
                        if (who := narrator.WHO.get(voice_of(p, lang))):
                            marks = await asyncio.to_thread(narrator.make, b["say"], f, narrator.extra(s, b["say"]), narrator.SPEED * 1.08, .25, who)
                        else:
                            marks = await shorts.speak(b["say"], VOICES[lang][1], f)
                        break
                    except Exception as e:
                        if go == 2:
                            raise RuntimeError(f"голос: {e}")
                        await asyncio.sleep(2 * (go + 1))
                said.append((marks, ffprobe_dur(f)))
            beats = shorts.timeline(plan["beats"], said)
            for i, b in enumerate(beats):
                img, media = have[b["shot"]]
                b.update(image=str(img), media=str(media), sound=str(work / f"{i:02d}.mp3"))
            total = beats[-1]["start"] + beats[-1]["dur"]
            set_status(pid, "montage", "running", f"Shorts: рисую {total:.0f} сек, это несколько минут")
            mood = [{"dur": total * .4, "mood": "tension"}, {"dur": total * .6, "mood": "battle"}]
            await asyncio.to_thread(score.make, mood, total, work / "music.wav", int(sid, 16))
            name = f"short_{lang}_{sid}.mp4"
            await asyncio.to_thread(shorts.render, {"beats": beats, "music": str(work / "music.wav"), "full": shorts.FULL[lang],
                                                    "brand": "STEPPE CHRONICLES"}, out / name)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        item = {"id": sid, "lang": lang, "file": name, "dur": round(total, 1), "title": plan["title"], "why": plan["why"],
                "text": shorts.describe(plan), "lines": [b["say"] for b in plan["beats"]]}
        mutate(pid, lambda p: p.setdefault("shorts", []).insert(0, item))
        set_status(pid, "montage", "done", f"Shorts готов: {plan['title']}")
        log(pid, f"Shorts {lang} готов, {total:.0f} сек, разных кадров {len({b['shot'] for b in beats})} на {len(beats)} экранов: {plan['title']}")
    except Exception as e:
        set_status(pid, "montage", "error", f"Shorts: {e or type(e).__name__}")
        log(pid, f"Ошибка Shorts: {e or type(e).__name__}")


THUMB_PROMPT = """YouTube thumbnail background, 16:9, for a history documentary titled "{title}".
{style}
One bold focal subject, dramatic lighting, high contrast, strong emotion, shallow depth of field,
leave empty space on the {side} third for a big headline. Absolutely no text, letters or logos."""


# ---------- перевод и озвучка ----------
async def translate_lines(pid: str, lang: str, lines: list[str], stage: str = "voice") -> list[str]:
    """Переводит только новые строки: кэш «английская строка → перевод» переживает правки
    сценария, так что после исправления одной сцены переводится одна строка, а не весь ролик."""
    cache = load(pid).get("tcache", {}).get(lang, {})
    need = [(i, ln) for i, ln in enumerate(lines) if smart.fp(ln) not in cache]

    async def chunk(items):
        if not items:
            return {}
        data, meta = await llm.ask_json("translate", smart.TRANSLATE_PROMPT.format(
            lang=publish.LANGS[lang][0], count=len(items), lines=json.dumps([x[1] for x in items], ensure_ascii=False)),
            smart.TRANSLATE_SCHEMA, on_switch=lambda m: log(pid, m))
        track(pid, f"перевод {lang}", meta)
        got = data["lines"]
        if len(got) == len(items):
            return {smart.fp(src): tr.strip() for (_, src), tr in zip(items, got)}
        if len(items) == 1:
            raise RuntimeError(f"{lang}: модель не вернула перевод строки")
        half = len(items) // 2  # не сошлось число строк — делим пополам и пробуем снова
        a = await chunk(items[:half])
        return a | await chunk(items[half:])

    for k in range(0, len(need), 40):
        set_status(pid, stage, "running", f"Перевод {publish.LANGS[lang][0]}: {min(k + 40, len(need))}/{len(need)}")
        done = await chunk(need[k:k + 40])
        mutate(pid, lambda p: p.setdefault("tcache", {}).setdefault(lang, {}).update(done))
    cache = load(pid)["tcache"].get(lang, {}) if need else cache
    return [cache[smart.fp(ln)] for ln in lines]


# ---------- сценарий на русском: человек читает, правит и утверждает его, диктору идёт английский ----------
def ru_edits(p: dict) -> dict[int, str]:
    """Русские правки, которых ещё нет в английском тексте. Правка привязана к английской реплике:
    если ту с тех пор заменили, правка устарела и не действует."""
    e = p.get("ru_edit") or {}
    return {sc["n"]: e[k] for sc in (p.get("script") or {}).get("scenes", []) if (k := smart.fp(sc["narration"])) in e}


def ru_view(p: dict) -> dict:
    """Русский текст для чтения: реплики, названия глав и номера сцен, чью правку ещё предстоит перевести."""
    if not p.get("script"):
        return {"lines": {}, "chapters": {}, "edited": []}
    cache, mine, scenes = (p.get("tcache") or {}).get("ru", {}), ru_edits(p), p["script"]["scenes"]
    return {"lines": {str(sc["n"]): t for sc in scenes if (t := mine.get(sc["n"]) or cache.get(smart.fp(sc["narration"])))},
            "chapters": {sc["chapter"]: t for sc in scenes if (t := cache.get(smart.fp(sc["chapter"])))}, "edited": sorted(mine)}


def ru_lines(p: dict) -> list[str]:
    return list(dict.fromkeys(sc[k] for k in ("narration", "chapter") for sc in p["script"]["scenes"]))


async def to_russian(pid: str):
    """Готовит русский текст к чтению. Не вышло — не беда: человек увидит английский, работа не встанет."""
    p = load(pid)
    was, lines = p["status"]["script"], ru_lines(p)
    try:
        await translate_lines(pid, "ru", lines, "script")
    except Exception as e:
        log(pid, f"Русский текст сценария не готов: {e or type(e).__name__}")
    mutate(pid, lambda p: p["status"].update(script=was))


async def to_english(pid: str):
    """Переносит русские правки в английский текст диктора. Утверждение человека остаётся в силе: смысл он уже одобрил."""
    p = load(pid)
    mine = ru_edits(p)
    if not mine:
        return
    ok, was, cache = approved(p, "script"), p["status"]["script"], (p.get("tcache") or {}).get("ru", {})
    items = [{"english": sc["narration"], "was": cache.get(smart.fp(sc["narration"]), ""), "now": mine[sc["n"]]}
             for sc in p["script"]["scenes"] if sc["n"] in mine]
    new = []
    try:
        for k in range(0, len(items), 20):
            part = items[k:k + 20]
            set_status(pid, "script", "running", f"Перевод правок на английский: {k}/{len(items)}")
            data, meta = await llm.ask_json("translate", smart.TO_ENGLISH_PROMPT.format(count=len(part), items=json.dumps(part, ensure_ascii=False)),
                                            smart.TRANSLATE_SCHEMA, on_switch=lambda m: log(pid, m))
            track(pid, "перевод правок на английский", meta)
            got = [str(x).strip() for x in data["lines"]]
            if len(got) != len(part) or not all(got):
                raise RuntimeError("модель вернула не все реплики перевода, запустите ещё раз")
            new += got
    finally:
        mutate(pid, lambda p: p["status"].update(script=was))
    pairs = {x["english"]: (t, x["now"]) for x, t in zip(items, new)}

    def f(p):
        for sc in p["script"]["scenes"]:
            if sc["n"] in mine and sc["narration"] in pairs:
                sc["narration"], ru = pairs[sc["narration"]]
                p.setdefault("tcache", {}).setdefault("ru", {})[smart.fp(sc["narration"])] = ru
        p["script"] = smart.normalize_script(p["script"])
        p.pop("ru_edit", None)
        if p.get("review"):
            p["review"]["stale"] = True
        if ok:
            p.setdefault("approved", {})["script"] = approval_fp(p, "script")
    mutate(pid, f)
    log(pid, f"Правки переведены на английский: сцены {sorted(mine)}")


async def tts(text: str, voice: str, out: Path, tries: int = 3, hints: dict | None = None):
    if voice in narrator.WHO:           # на другой голос молча не переходим: весь ролик читает один диктор
        await asyncio.to_thread(narrator.make, text, out, hints, who=narrator.WHO[voice])
        return
    for a in range(tries):
        try:
            await edge_tts.Communicate(text, voice, rate=VOICE_RATE).save(str(out))
            if out.exists() and out.stat().st_size > 500:
                return
        except Exception as e:
            if a == tries - 1:
                raise RuntimeError(f"edge-tts: {e}")
        await asyncio.sleep(2 * (a + 1))
    raise RuntimeError("edge-tts вернул пустой звук")


async def run_voice(pid: str, langs: list):
    d = pdir(pid)
    try:
        await to_english(pid)       # озвучка с компьютера: русские правки ещё могли остаться непереведёнными
        p = load(pid)
        en = [s["narration"] for s in p["script"]["scenes"]]
        for lang in langs:
            set_status(pid, "voice", "running", f"Озвучка: {VOICES[lang][0]}")
            lines = en if lang == "en" else await translate_lines(pid, lang, en)
            mutate(pid, lambda p: p.setdefault("narration", {}).__setitem__(lang, lines))
            out = d / "audio" / lang
            out.mkdir(parents=True, exist_ok=True)
            rec = load(pid)["assets"]["voice"].get(lang, {})
            if lang == "en" and not p.get("narrator"):
                p["narrator"] = narrator.WHO.get(voice_of(p, lang), "microsoft")
                mutate(pid, lambda q: q.setdefault("narrator", p["narrator"]))
            voice = voice_of(p, lang)
            todo = [(i, ln) for i, ln in enumerate(lines, 1)
                    if rec.get(str(i)) != voice_fp(p, lang, ln) or not (out / f"{i:03d}.mp3").exists()]
            sem = asyncio.Semaphore(4)
            done = [0]

            async def one(i, ln):
                async with sem:
                    await tts(ln, voice, out / f"{i:03d}.mp3", **({"hints": narrator.extra(p["script"], ln)} if voice in narrator.WHO else {}))
                    done[0] += 1
                    set_status(pid, "voice", "running", f"Озвучка {VOICES[lang][0]}: {done[0]}/{len(todo)}")
                    return i, voice_fp(p, lang, ln)

            res = await asyncio.gather(*(one(i, ln) for i, ln in todo))
            for extra in out.glob("*.mp3"):  # сцен стало меньше — лишняя озвучка не нужна
                if extra.stem.isdigit() and int(extra.stem) > len(lines):
                    extra.unlink()

            def f(p):
                v = p["assets"]["voice"].setdefault(lang, {})
                v.update({str(i): h for i, h in res})
                for k in [k for k in v if int(k) > len(lines)]:
                    v.pop(k)
            mutate(pid, f)
            log(pid, f"Озвучка {lang} готова (новых реплик: {len(todo)})")
        set_status(pid, "voice", "done", ", ".join(langs))
    except Exception as e:
        set_status(pid, "voice", "error", str(e))
        log(pid, f"Ошибка озвучки: {e}")
    finally:
        await asyncio.to_thread(narrator.release)       # дальше монтаж: ему память нужнее


# ---------- монтаж ----------
def ffprobe_dur(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip() or 0)
    except ValueError:
        return 0.0


def ken_burns(i: int, frames: int) -> str:
    """Чередуем 4 движения камеры по сценам: наезд, отъезд, панорама вправо, панорама влево."""
    zi = f"'min(1+0.10*on/{frames},1.10)'"
    zo = f"'max(1.10-0.10*on/{frames},1.0)'"
    cx, cy = "'iw/2-(iw/zoom/2)'", "'ih/2-(ih/zoom/2)'"
    z, x, y = [(zi, cx, cy), (zo, cx, cy),
               ("1.08", f"'(iw-iw/zoom)*on/{frames}'", cy),
               ("1.08", f"'(iw-iw/zoom)*(1-on/{frames})'", cy)][(i - 1) % 4]
    return (f"scale=2880:1620:force_original_aspect_ratio=increase,crop=2880:1620,"
            f"zoompan=z={z}:x={x}:y={y}:d={frames}:s=1920x1080:fps=30,format=yuv420p")


def voice_fresh(p: dict, lang: str) -> list[int]:
    """Сцены, где озвучка не совпадает с текущим текстом (сценарий правили после озвучки)."""
    rec = p.get("assets", {}).get("voice", {}).get(lang)
    if not rec:  # старый проект без отпечатков — не придираемся
        return []
    en = [s["narration"] for s in p["script"]["scenes"]]
    cache = p.get("tcache", {}).get(lang, {})
    bad = []
    for i, ln in enumerate(en, 1):
        cur = ln if lang == "en" else cache.get(smart.fp(ln))
        if cur is None or rec.get(str(i)) != voice_fp(p, lang, cur):
            bad.append(i)
    return bad


def run_ff(cmd: list, what: str, cwd: Path | None = None):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd)
    if r.returncode:
        raise RuntimeError(f"{what}: {r.stderr if len(r.stderr) < 700 else r.stderr[:350] + ' … ' + r.stderr[-300:]}")


def music_file(d: Path, p: dict) -> Path | None:
    m = p.get("music") or {}
    f = d / "music" / m.get("file", "") if m.get("file") and m.get("enabled", True) else None
    return f if f and f.exists() else None


def scene_media(d: Path, sc: dict) -> list[Path]:
    """Файлы планов сцены по порядку: клип, а если его нет — кадр. Пустые планы пропускаем."""
    out = []
    for sh in shots.of_scene(sc):
        m = next(iter(sorted((d / "clips").glob(f"{sh['key']}.*"))), None)
        if m is None and (d / "images" / f"{sh['key']}.png").exists():
            m = d / "images" / f"{sh['key']}.png"
        if m:
            out.append(m)
    return out


def run_montage(pid: str, langs: list):
    d = pdir(pid).resolve()
    p = load(pid)
    s = p["script"]
    scenes = s["scenes"]
    n = len(scenes)
    lk = LookReq(**(p.get("look") or {}))
    zoom = ken_burns if KEN_BURNS else (lambda i, frames: None)
    try:
        if FACT_GATE and (bad := sorted({x["n"] for x in facts.problems(s, p.get("facts"))})):
            raise RuntimeError(f"история не сверена или есть ошибки в сценах {bad[:12]} — этап «Сценарий», кнопка «Проверить историю»")
        for lang in langs:
            bad = voice_fresh(p, lang)
            if bad:
                raise RuntimeError(f"озвучка {lang} устарела для сцен {bad[:8]} — нажмите «Озвучить» ещё раз")
            media = [scene_media(d, sc) for sc in scenes]
            empty = [sc["n"] for sc, m in zip(scenes, media) if not m and not sc.get("map")]
            if empty:
                raise RuntimeError(f"нет клипа/кадра для сцен {empty[:12]}")
            work = d / "work" / lang
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            lines = p.get("narration", {}).get(lang) or [sc["narration"] for sc in scenes]
            seo = (p.get("seo") or {}).get(lang) or {}
            names = {c["chapter"]: c["title"] for c in seo.get("chapters", [])}
            title = s.get("title_ru") if lang == "ru" and s.get("title_ru") else s.get("title", "")
            segs, durs, planned, shot_no, parts, chap, moods = [], [], 0, 1, [], 0, []
            # кнопка подписки после первой трети, вопрос зрителям ближе к концу
            push = {} if not lk.cta or n < 4 else {round(n * .4): "sub", max(round(n * .4) + 1, round(n * .75)): "ask"}
            for i, sc in enumerate(scenes, 1):
                if pid in STOP:         # человек нажал «Остановить»: не ждём конца всех языков
                    raise RuntimeError("остановлено вами")
                audio = d / "audio" / lang / f"{i:03d}.mp3"
                if not audio.exists():
                    raise RuntimeError(f"нет озвучки {lang} для сцены {i}")
                whole = ffprobe_dur(audio) + 0.35
                slots, at = scene_slots(sc, lines[i - 1], whole, len(media[i - 1]))
                if at is not None:
                    set_status(pid, "montage", "running", f"Монтаж {lang}: рисую вставку сцены {i}/{n} ({maps.KINDS[sc['map']['kind']]})")
                    clip = map_clip(pid, sc, slots[at] + (shots.XFADE if at < len(slots) - 1 else 0.1), lang)
                    used = media[i - 1][:len(slots) - 1]
                    used.insert(at, clip)
                else:
                    used = media[i - 1][:len(slots)]
                if lk.motion and motion.ready():
                    live = [j for j, m in enumerate(used) if m.parent.name == "images"]
                    if live:
                        set_status(pid, "montage", "running", f"Монтаж {lang}: оживляю кадры сцены {i}/{n}")
                    by_key = {sh["key"]: sh for sh in shots.of_scene(sc)}
                    with ThreadPoolExecutor(1) as pool:
                        jobs = {j: pool.submit(live_clip, pid, used[j], by_key.get(used[j].stem, {}), slots[j] + (shots.XFADE if j < len(used) - 1 else 0.1),
                                               motion.MOVES[(shot_no + j) % len(motion.MOVES)]) for j in live}
                    used = [jobs[j].result() if j in jobs else m for j, m in enumerate(used)]
                level = {sh["key"]: sh.get("vol", 1.0) for sh in shots.of_scene(sc)}
                vols = [level.get(m.stem.split(".")[0], 1.0) for m in used]      # у ожившего кадра имя 001_2.<метка>
                planned += len(used)
                if (lost := len(media[i - 1]) + (at is not None) - len(used)) > 0 and not (sc.get("map") and whole_map(sc)):
                    log(pid, f"Сцена {i}: не поместилось планов с конца: {lost}. Сделайте реплику длиннее, вставку короче или планы быстрее (min_shot)")
                set_status(pid, "montage", "running", f"Монтаж {lang}: сцена {i}/{n}, планов {len(used)}")
                dur = sum(slots)
                new = i == 1 or sc.get("chapter") != scenes[i - 2].get("chapter")
                last = i == n or sc.get("chapter") != scenes[i].get("chapter")
                ev, card, name = [], 0.0, names.get(sc.get("chapter"), sc.get("chapter"))
                chap += bool(new and sc.get("chapter"))
                if lk.cards and new and i > 1 and name:
                    pic = next(iter(shots.of_scene(sc)))["key"]
                    clip = map_clip(pid, {"n": i, "map": {"kind": "chapter", "title": name, "num": chap, "image": pic}}, CARD_SEC, lang, "k")
                    run_ff(cut.card_cmd(clip, work / f"k{i:03d}.mp4", CARD_SEC, lk.look), f"заставка главы {chap}", cwd=work)
                    segs.append(work / f"k{i:03d}.mp4")
                    card = ffprobe_dur(segs[-1])
                    parts.append(("", card))
                if lk.titles and i == 1 and title:
                    ev.append((0.6, min(5.0, dur - 0.2), "Title", title))
                elif lk.titles and new and name and not card:
                    ev.append((0.5, min(4.0, dur - 0.2), "Chapter", name))
                if lk.subs:
                    ev += shots.srt_events(smart.make_srt([lines[i - 1]], [whole]))
                if push.get(i) and dur > 3:
                    late, long = min(1.0, dur - 3), min(5.0, dur - .3)
                    y = shots.UNDER_LABEL if sc.get("map") else 130        # на карте в углу стоит её название
                    ev += shots.subscribe(late, lang, y=y, sec=long - late) if push[i] == "sub" else shots.ask(late, shots.question(seo, lang), long - late, y)
                name = ""
                if ev:
                    name = f"{i:03d}.ass"
                    (work / name).write_text(shots.ass(ev), "utf-8")
                seg = work / f"{i:03d}.mp4"
                cmd, _ = cut.scene_cmd(used, slots, audio, seg, zoom=zoom, first_no=shot_no, ass=name, look=lk.look,
                                       ambience=lk.ambience, fade_in=new, fade_out=last, insert=at, vols=vols,
                                       quiet=whole if sc.get("pause") else None)
                run_ff(cmd, f"сцена {i}", cwd=work)
                shot_no += len(used)
                segs.append(seg)
                durs.append(ffprobe_dur(seg) + card)
                parts.append((lines[i - 1], whole))
                parts.append(("", durs[-1] - card - whole))
                kind = score.mood(sc, i == n)
                if card:
                    moods.append({"dur": card, "mood": kind, "chapter": True})
                moods.append({"dur": durs[-1] - card, "mood": kind, "chapter": new and not card})
            tail = 0.0
            if lk.titles:
                text = [x for x in lk.credits.splitlines() if x.strip()] or \
                    ["Steppe Chronicles", "", "Visuals and narration created with AI"]
                end = 14.0 if lk.cta else 6.0        # под конечную заставку YouTube нужно от 5 до 20 секунд
                (work / "end.ass").write_text(shots.ass(shots.outro(lang, text, shots.question(seo, lang), end) if lk.cta
                                                        else [(0.4, 5.6, "End", text)]), "utf-8")
                pic = next((m for m in reversed(media[-1]) if m.suffix.lower() in cut.IMG), None) or \
                    next(iter(sorted((d / "images").glob("*.png"), reverse=True)), None)
                run_ff(cut.end_cmd(pic, work / "end.mp4", "end.ass", end), "финальные титры", cwd=work)
                segs.append(work / "end.mp4")
                tail = ffprobe_dur(work / "end.mp4")
            lst = work / "list.txt"
            lst.write_text("".join(f"file '{s.name}'\n" for s in segs))
            out = d / "output"
            out.mkdir(exist_ok=True)
            joined = work / "joined.mp4"
            run_ff(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(joined)], "склейка")
            # звук: музыка под голосом с автоприглушением + громкость по стандарту YouTube
            final = out / f"video_{lang}.mp4"
            total = sum(durs) + tail
            mus = music_file(d, p)
            set_status(pid, "montage", "running", f"Монтаж {lang}: звук" + (" и музыка" if mus else ""))
            own = not mus and lk.score and not (p.get("music") or {}).get("file")
            if own:
                set_status(pid, "montage", "running", f"Монтаж {lang}: сочиняю музыку")
                mus = score.make(moods, total, work / "score.wav", seed=int(pid[:6], 16) if re.fullmatch("[0-9a-f]+", pid) else 7)
            if mus:
                vol = lk.score_vol if own else float((p.get("music") or {}).get("volume", 0.25))
                duck = "threshold=0.04:ratio=3:attack=40:release=900" if own else "threshold=0.03:ratio=10:attack=15:release=350"
                fc = (f"[0:a]asplit=2[vo][sc];[1:a]aresample=48000,volume={vol:.2f},afade=t=in:d=2,"
                      f"afade=t=out:st={max(total - 4, 0):.2f}:d=4[m];"
                      f"[m][sc]sidechaincompress={duck}[duck];"
                      f"[vo][duck]amix=inputs=2:duration=first:normalize=0,{LOUDNORM}[a]")
                cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-stream_loop", "-1", "-i", str(mus),
                       "-filter_complex", fc, "-map", "0:v", "-map", "[a]"]
            else:
                cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-af", LOUDNORM, "-map", "0:v", "-map", "0:a"]
            run_ff(cmd + ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                          "-t", f"{total:.2f}", "-movflags", "+faststart", str(final)], "звук")
            joined.unlink(missing_ok=True)
            (out / f"subs_{lang}.srt").write_text(smart.make_srt(*map(list, zip(*parts))), "utf-8")
            (out / "sources.txt").write_text(facts.sources_text(s, p.get("facts")), "utf-8")
            chs = smart.chapters(scenes, durs)

            def f(p):
                p.setdefault("film_meta", {})[lang] = {
                    "source": excerpts.fingerprint(out, lang, durs), "burned": lk.subs}
                p.setdefault("timings", {})[lang] = durs
                p.setdefault("chapters", {})[lang] = chs
                p.setdefault("cues", {})[lang] = [[bool(t), round(x, 3)] for t, x in parts]     # для субтитров на других языках
            mutate(pid, f)
            log(pid, f"Видео {lang} собрано ({ffprobe_dur(final):.0f} сек, планов {planned}), субтитры и {len(chs)} глав готовы")
        set_status(pid, "montage", "done", ", ".join(langs))
    except Exception as e:
        set_status(pid, "montage", "error", str(e))
        log(pid, f"Ошибка монтажа: {e}")


# ---------- SEO-пакет ----------
async def run_seo(pid: str, lang: str):
    p = load(pid)
    s = p["script"]
    try:
        set_status(pid, "montage", "running", f"{model_label('seo')} готовит SEO-пакет ({lang})…")
        durs = (p.get("timings") or {}).get(lang) or (p.get("timings") or {}).get("en") or \
            [smart.words(sc["narration"]) / 2.5 + 0.35 for sc in s["scenes"]]
        chs = smart.chapters(s["scenes"], durs)
        names = list(dict.fromkeys(sc["chapter"] for sc in s["scenes"]))
        gist = " ".join(sc["narration"] for sc in s["scenes"])[:3000]
        seo, meta = await llm.ask_json("seo", smart.SEO_PROMPT.format(
            angle=angle_of(load(pid)), lang=VOICES[lang][0], title=s["title"], description=s["description"],
            tags=", ".join(s["tags"]), chapters=json.dumps(names, ensure_ascii=False), gist=gist),
            smart.SEO_SCHEMA, on_switch=lambda m: log(pid, m))
        track(pid, f"SEO {lang}", meta)
        out = pdir(pid) / "output"
        out.mkdir(exist_ok=True)
        (out / f"seo_{lang}.txt").write_text(smart.seo_text(seo, chs), "utf-8")
        mutate(pid, lambda p: p.setdefault("seo", {}).__setitem__(lang, {**seo, "chapter_times": chs}))
        set_status(pid, "montage", "done", f"SEO-пакет {lang} готов")
        log(pid, f"SEO-пакет {lang}: {len(seo['titles'])} названий, {len(chs)} глав")
    except Exception as e:
        set_status(pid, "montage", "error", str(e))
        log(pid, f"Ошибка SEO: {e}")


# ---------- публикация на YouTube ----------
async def pack_langs(pid: str, lang: str, others: list[str]):
    """Название, описание, главы и субтитры на других языках. Уже переведённые строки берутся из кэша."""
    p = load(pid)
    s, seo, chs = p["script"], p["seo"][lang], (p.get("chapters") or {}).get(lang) or []
    base, out = publish.pieces(seo, chs, lang), pdir(pid) / "output"
    lines = p.get("narration", {}).get(lang) or [sc["narration"] for sc in s["scenes"]]
    cues = p["cues"][lang]
    marks = publish.hashtags(seo.get("hashtags") or [])
    sources = (out / "sources.txt").read_text("utf-8") if (out / "sources.txt").exists() else ""

    def subs(texts):
        it = iter(texts)
        return smart.make_srt([next(it) if spoken else "" for spoken, _ in cues], [d for _, d in cues])
    texts, srt = {lang: {"title": base["title"], "description": publish.description(base, chs, marks, sources), "ask": base["ask"]}}, {lang: subs(lines)}
    for o in others:
        if o == lang:
            continue
        got = await translate_lines(pid, o, publish.flat(base) + lines, "montage")
        loc = publish.unflat(got[:len(got) - len(lines)], base)
        texts[o] = {"title": loc["title"], "description": publish.description(loc, chs, marks, sources), "ask": loc["ask"]}
        srt[o] = subs(got[len(got) - len(lines):])
    for o, t in srt.items():
        (out / f"subs_{lang}_{o}.srt").write_text(t, "utf-8")
    return texts, srt


def _tube(pid: str, **kw):
    mutate(pid, lambda p: p.setdefault("youtube", {}).update(kw))


def send_to_youtube(pid: str, req, texts: dict, srt: dict):
    p, out = load(pid), pdir(pid) / "output"
    y, lang = p.get("youtube") or {}, req.lang
    say = lambda m: set_status(pid, "montage", "running", "YouTube: " + m)  # noqa: E731
    tube, warn = publish.Tube(ROOT_DATA), []
    local = {o: {k: t[k] for k in ("title", "description")} for o, t in texts.items() if o != lang}
    meta = publish.body(texts[lang]["title"], texts[lang]["description"], publish.tags(p["seo"][lang]["tags"]), lang, local, req.privacy, req.at, req.ai)
    vid = y.get("id")
    if vid:
        now = tube.privacy(vid)
        if not now:
            raise RuntimeError("этого ролика на YouTube больше нет. Нажмите «Забыть загрузку», чтобы отправить заново")
        say("обновляю тексты")
        # видимость уже загруженного ролика не трогаем: ею управляет человек в YouTube Studio
        meta["status"].pop("publishAt", None)
        meta["status"].update({k: now[k] for k in ("privacyStatus", "publishAt") if now.get(k)})
        tube.update(vid, meta)
    else:
        say("загружаю видео")
        vid = tube.video(meta, out / f"video_{lang}.mp4", lambda pct: say(f"загружаю видео, {pct}%"))
        _tube(pid, id=vid, lang=lang, privacy=req.privacy, at=req.at, t=time.time(), subs={}, comment="")
        log(pid, f"Ролик загружен на YouTube: https://youtu.be/{vid}")
    c = (p.get("covers") or {}).get(lang)
    jpg = out / c["items"][c["pick"]]["file"] if c else None
    if jpg and jpg.exists():
        say("ставлю обложку")
        try:
            tube.cover(vid, jpg)
        except publish.Refused as e:
            warn.append(f"обложка не встала ({e}). Канал нужно подтвердить по телефону: youtube.com/verify")
    for o, t in srt.items():
        sent = (load(pid)["youtube"].get("subs") or {})
        if o in sent:
            continue
        say(f"субтитры, {publish.LANGS[o][1]}")
        try:
            tube.subs(vid, o, t)
        except publish.Refused as e:
            warn.append(f"субтитры {o}: {e}")
            if e.reason == "quotaExceeded":
                break
            continue
        mutate(pid, lambda p: p["youtube"].setdefault("subs", {}).__setitem__(o, smart.fp(t)))
    if not load(pid)["youtube"].get("comment") and texts[lang]["ask"] and (tube.privacy(vid) or {}).get("privacyStatus") in ("public", "unlisted"):
        say("пишу вопрос зрителям")
        try:
            _tube(pid, comment=tube.comment(vid, texts[lang]["ask"]))
        except publish.Refused as e:
            warn.append(f"комментарий: {e}")
    _tube(pid, warn=warn)
    return vid, warn


async def run_publish(pid: str, req):
    try:
        if not (load(pid).get("seo") or {}).get(req.lang):
            await run_seo(pid, req.lang)
            if load(pid)["status"]["montage"]["state"] == "error":
                return
        texts, srt = await pack_langs(pid, req.lang, req.langs)
        if req.dry:
            _tube(pid, preview=texts)
            set_status(pid, "montage", "done", f"тексты и субтитры готовы: {len(srt)} языков")
            return log(pid, f"Публикация подготовлена на языках: {', '.join(srt)}")
        vid, warn = await asyncio.to_thread(send_to_youtube, pid, req, texts, srt)
        set_status(pid, "montage", "done", "ролик на YouTube" + (f", замечаний: {len(warn)}" if warn else ""))
        for w in warn:
            log(pid, "YouTube: " + w)
    except Exception as e:
        set_status(pid, "montage", "error", f"YouTube: {e}")
        log(pid, f"Ошибка публикации: {e}")


# ---------- автопилот ----------
FRAME_TRIES = 2     # сколько раз автопилот сам перерисовывает один забракованный кадр


class AutoReq(BaseModel):
    minutes: int = Field(8, ge=2, le=30)
    langs: list[str] = ["en"]
    paid: bool = False          # можно ли тратить деньги на кадры и превью
    max_usd: float = Field(5.0, ge=0, le=200)
    thumbnail: bool = True
    seo: bool = True
    shots: int = Field(1, ge=1, le=shots.MAX_SHOTS)  # планов на сцену; 1 — как в версии 4
    maps: bool = True           # карты и схемы боя
    approve: bool = False       # останавливаться, пока человек не утвердит сценарий и кадры


def approval_fp(p: dict, what: str) -> str:
    """Отпечаток того, что утвердил человек: после правки текста или кадра утверждать надо заново."""
    s = p["script"]
    if what == "script":
        data = [s.get("title"), s.get("hook"), [sc["narration"] for sc in s["scenes"]]]
        if mine := ru_edits(p):
            data.append(sorted(mine.items()))
    else:
        d = DATA / p["id"] / "images"
        data = [[k, quality.stamp(d / f"{k}.png")] for k in drawn_keys(p)]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def approved(p: dict, what: str) -> bool:
    return bool(p.get("script")) and (p.get("approved") or {}).get(what) == approval_fp(p, what)


STOP: set[str] = set()      # проекты, где человек нажал «Остановить»


class Stopped(Exception):
    pass


async def run_autopilot(pid: str, o: AutoReq):
    """Проводит проект через все этапы, пропуская уже готовые. Останавливается на первой ошибке
    и перед тратой денег сверх бюджета. Veo не запускает — клипы дорогие, это решение вручную."""
    def put(msg, state, need=""):
        def f(p):
            p["autopilot"] = {"state": state, "msg": msg, "need": need, "t": time.time()}
            if state == "error":
                plan_retry(p)
            elif state != "running":
                p["auto_tries"] = 0
        mutate(pid, f)
        log(pid, f"Автопилот: {msg}")

    def step(msg, state="running", need=""):     # need — чего ждём от человека: по нему программа на телефоне показывает кнопку
        if pid in STOP and state != "done":
            raise Stopped
        put(msg, state, need)

    def failed(stage):
        return load(pid)["status"][stage]["state"] == "error"

    async def russian():        # человек читает сценарий на русском
        p = load(pid)
        if any(smart.fp(x) not in (p.get("tcache") or {}).get("ru", {}) for x in ru_lines(p)):
            step("перевожу сценарий на русский, чтобы вы прочитали")
            await to_russian(pid)

    try:
        p = load(pid)
        if not p.get("video") and not p.get("script"):
            step("ищу образец на YouTube")
            if not p.get("search_results"):
                await run_search(pid)
                if failed("search"):
                    return step("остановлен: поиск не удался", "error")
            best = next((v for v in load(pid).get("search_results", []) if not v.get("is_short")), None)
            if not best:
                return step("остановлен: подходящих видео не найдено", "error")
            mutate(pid, lambda p: p.update(video={"url": best["url"], "title": best["title"]}))
            set_status(pid, "search", "done", f"автовыбор: {best['title'][:50]}")
        if not load(pid).get("summary") and not load(pid).get("script"):
            step("сводка видео")
            await run_summary(pid)
            if failed("summary"):
                return step("остановлен на сводке", "error")
        if not load(pid).get("script"):
            step("сценарий и редактура")
            await run_script(pid, o.minutes)
            if failed("script"):
                return step("остановлен на сценарии", "error")
        if o.shots > 1 and any(not sc.get("shots") for sc in load(pid)["script"]["scenes"]):
            step(f"раскадровка: по {o.shots} плана на сцену")
            await run_storyboard(pid, o.shots)
            if failed("script"):
                return step("остановлен на раскадровке", "error")
        if o.maps and not any(sc.get("map") for sc in load(pid)["script"]["scenes"]):
            step("карты и схемы боя")
            await run_maps(pid)
            if failed("script"):        # карты — украшение: ролик соберётся и без них
                set_status(pid, "script", "done", "карты не получились, продолжаю без них")
                log(pid, "Автопилот: карты не получились, продолжаю без них. Добавить можно кнопкой «Придумать карты и вставки»")
        p = load(pid)
        if ru_edits(p):
            if o.approve and not approved(p, "script"):
                return step("ждёт вас: прочитайте и утвердите сценарий", "waiting", "script")
            step("перевожу ваши правки на английский")
            await to_english(pid)
        if FACT_GATE:
            for k in range(3):
                step("сверяю факты с источниками" + (f", круг {k + 1}" if k else ""))
                await run_facts(pid)
                if failed("script"):
                    return step("остановлен на проверке истории", "error")
                p = load(pid)
                bad = sorted({x["n"] for x in facts.problems(p["script"], p.get("facts"))})
                if not bad or k == 2 or not fix_facts(pid):
                    break
            if bad:
                if o.approve:
                    await russian()
                return step(f"ждёт вас: факты в сценах {bad[:12]} не подтвердились источниками", "waiting", "facts")
        p = load(pid)
        if o.approve and not approved(p, "script"):
            await russian()
            return step("ждёт вас: прочитайте и утвердите сценарий", "waiting", "script")
        d = DATA / pid
        missing = missing_images(p)
        if missing:
            cost = len(missing) * IMAGE_PRICE_USD
            spent = sum(c["usd"] for c in load(pid).get("costs", []))
            if cost and not o.paid:
                set_status(pid, "images", "waiting", f"нужно {len(missing)} кадров ≈ ${cost:.2f}")
                return step(f"ждёт вас: {len(missing)} кадров стоят ≈ ${cost:.2f} — разрешите траты", "waiting", "money")
            if cost and spent + cost > o.max_usd:
                return step(f"ждёт вас: кадры ≈ ${cost:.2f}, а бюджет ${o.max_usd:.2f} (уже потрачено ${spent:.2f})", "waiting", "money")
            step(f"рисую {len(missing)} кадров")
            await run_images(pid)
            p = load(pid)
            bare = [sc["n"] for sc in p["script"]["scenes"] if not scene_media(d, sc) and not sc.get("map")]
            if bare or (failed("images") and len(missing_images(p)) == len(missing)):
                return step(f"остановлен на кадрах: нет ни одного плана у сцен {bare[:12]}", "error")
        if llm.providers_for("frames"):
            step("проверяю кадры")
            await run_check_frames(pid)
            while not failed("images"):
                p = load(pid)
                st = frames_state(p)
                # на перерисовку: до двух попыток на кадр; план, где уже есть клип, решает человек
                again = [k for k in quality.bad_keys(st) if st[k]["tries"] < FRAME_TRIES and not list((d / "clips").glob(f"{k}.*"))]
                cost = len(again) * IMAGE_PRICE_USD
                if not again or cost and (not o.paid or sum(c["usd"] for c in p.get("costs", [])) + cost > o.max_usd):
                    break
                step(f"перерисовываю кадры с ошибками: {', '.join(again)}")
                await fix_frames(pid, again)
            if failed("images"):
                return step("остановлен на проверке кадров", "error")
            p = load(pid)
            st = frames_state(p)
            bad = quality.bad_keys(st)
            if bad:
                return step(f"ждёт вас: посмотрите кадры {', '.join(bad[:12])} — в них осталась ошибка", "waiting", "frames")
            if len(st) < len(drawn_keys(p)):
                return step("остановлен: проверены не все кадры, запустите ещё раз", "error")
        if o.approve and not approved(load(pid), "images"):
            return step("ждёт вас: посмотрите и утвердите кадры", "waiting", "images")
        step("озвучка: " + ", ".join(o.langs))
        await run_voice(pid, o.langs)
        if failed("voice"):
            return step("остановлен на озвучке", "error")
        step("монтаж: " + ", ".join(o.langs))
        await asyncio.to_thread(run_montage, pid, o.langs)
        if failed("montage"):
            return step("остановлен на монтаже", "error")
        if o.thumbnail and not (d / "output" / "thumbnail.png").exists() and (o.paid or not IMAGE_PRICE_USD):
            step("фон превью")
            await run_thumb(pid)
        if o.seo and llm.providers_for("seo"):
            for lang in o.langs:
                step(f"SEO-пакет {lang}")
                await run_seo(pid, lang)
        if o.thumbnail and (d / "output" / "thumbnail.png").exists() and llm.providers_for("seo"):
            for lang in o.langs:
                if lang not in (load(pid).get("covers") or {}):
                    step(f"обложка {lang}")
                    await run_covers(pid, lang)
        spent = sum(c["usd"] for c in load(pid).get("costs", []))
        step(f"готово: видео {', '.join(o.langs)} собрано, расходы проекта ≈ ${spent:.2f}", "done")
    except Stopped:
        put("остановлено вами", "stopped")
    except Exception as e:
        put(f"ошибка: {e}", "error")
        JOURNAL.error("Автопилот", e, pid)


# ---------- API ----------
class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    query: str = Field(min_length=1, max_length=200)


class PickVideo(BaseModel):
    url: str
    title: str = ""


class ScriptReq(BaseModel):
    minutes: int = Field(8, ge=2, le=30)
    review: bool = True


class LangsReq(BaseModel):
    langs: list[str] = ["en"]


class ScriptEdit(BaseModel):
    script: dict


class MusicSettings(BaseModel):
    volume: float = Field(0.25, ge=0.02, le=1.0)
    enabled: bool = True


def check_langs(langs: list[str]):
    bad = [l for l in langs if l not in VOICES]
    if bad or not langs:
        raise HTTPException(400, f"Неизвестные языки: {bad}" if bad else "Не выбран язык")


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
    try:
        data = to_png(data)
    except ValueError:
        raise HTTPException(400, "not an image")
    fut.set_result(data)
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"version": VERSION, "voices": {k: v[0] for k, v in VOICES.items()}, "narrators": NARRATORS,
            "keys": {"youtube": bool(YT_KEY), "gemini": bool(GEMINI_KEY), "claude": llm.claude_ready()},
            "text": llm.describe(),
            "labels": {t: model_label(t) for t in ("summary", "script", "review", "translate", "seo")},
            "model": llm.GEMINI_MODEL,
            "image_model": IMAGE_MODEL if IMAGE_PROVIDER != "hermes" else "Hermes → подписка ChatGPT",
            "image_provider": IMAGE_PROVIDER, "image_usd": IMAGE_PRICE_USD,
            "veo_model": VEO_MODEL, "veo_clip_usd": round(8 * VEO_PRICE_PER_SEC, 2),
            "script_review": SCRIPT_REVIEW, "ken_burns": KEN_BURNS, "live": motion.ready(),
            "genres": {k: v[0] for k, v in feed.GENRES.items()}, "cover_styles": {k: v["name"] for k, v in cover.STYLES.items()},
            "tube_langs": {k: v[1] for k, v in publish.LANGS.items()}}


@app.get("/api/projects")
def list_projects():
    out = []
    for f in DATA.glob("*/project.json"):
        try:
            p = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        row = {k: p.get(k) for k in ("id", "name", "query", "updated", "status")}
        row["autopilot"] = p.get("autopilot")
        row["spent_usd"] = round(sum(c.get("usd", 0) for c in p.get("costs", [])), 2)
        out.append(row)
    return sorted(out, key=lambda x: -(x["updated"] or 0))


class TakeReq(BaseModel):
    url: str
    title: str = Field("", max_length=300)
    genre: str = "history"


@app.get("/api/feed")
async def get_feed(genre: str = "history", force: bool = False):
    if genre not in feed.GENRES:
        raise HTTPException(404, "Нет такого жанра")
    try:
        return await feed.get(ROOT_DATA, genre, lambda q, days: yt_search(q, days=days), force, yt_usual)
    except httpx.HTTPStatusError as e:         # в тексте этой ошибки есть адрес с ключом — наружу только код
        raise HTTPException(502, f"YouTube не отдал список (код {e.response.status_code}). Попробуйте позже.")
    except (httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(502, str(e) if isinstance(e, RuntimeError) else "YouTube не отвечает. Попробуйте позже.")


@app.post("/api/take")
def take_video(req: TakeReq):
    """Ролик из ленты или по ссылке → новый проект, где образец уже выбран."""
    if not re.match(r"^https?://(www\.|m\.)?(youtube\.com|youtu\.be)/", req.url.strip()):
        raise HTTPException(400, "Нужна ссылка YouTube")
    name = req.title.strip() or "Ролик по ссылке"
    p = create_project(NewProject(name=name[:120], query=name[:200]))
    mutate(p["id"], lambda x: x.update(genre=req.genre if req.genre in feed.GENRES else "history"))
    pick(p["id"], PickVideo(url=req.url, title=req.title))
    return load(p["id"])


@app.post("/api/projects")
def create_project(req: NewProject):
    pid = uuid.uuid4().hex[:8]
    (DATA / pid / "clips").mkdir(parents=True)
    p = {"id": pid, "name": req.name.strip(), "query": req.query.strip(), "created": time.time(),
         "status": {s: {"state": "todo", "msg": ""} for s in STAGES}, "log": [],
         "narrator": "george", "assets": {"images": {}, "voice": {}}}
    save(p)
    return p


def file_versions(d: Path, sub: str) -> dict[str, int]:
    """Файл → время изменения: телефон скачивает картинку или видео заново, только если они поменялись."""
    out = {}
    for f in (d / sub).glob("[!.]*"):
        try:
            if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm"):
                out[f"{sub}/{f.name}"] = int(f.stat().st_mtime)
        except OSError:     # временный файл монтажа уже убран
            pass
    return out


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    p = load(pid)
    d = pdir(pid)
    p["clips"] = sorted(f.name for f in (d / "clips").glob("[0-9]*"))
    p["images"] = sorted(f.name for f in (d / "images").glob("*.png")) if (d / "images").exists() else []
    p["outputs"] = sorted(f.name for f in (d / "output").glob("video_*.mp4")) if (d / "output").exists() else []
    p["seo_files"] = sorted(f.name for f in (d / "output").glob("seo_*.txt")) if (d / "output").exists() else []
    p["has_thumb"] = (d / "output" / "thumbnail.png").exists()
    p["audio_langs"] = sorted(x.name for x in (d / "audio").iterdir()) if (d / "audio").exists() else []
    p["stale_images"] = stale_images(p) if p.get("script") else []
    p["stale_shots"] = stale_keys(p) if p.get("script") else []
    p["look"] = LookReq(**(p.get("look") or {})).model_dump()
    p["narrator"] = narrator.WHO.get(voice_of(p, "en"), "microsoft")
    p["fact_problems"] = facts.problems(p.get("script"), p.get("facts"))
    p["fact_gate"] = FACT_GATE
    p["pack"] = {x: pack.pairs(s, (p.get("covers") or {}).get(x)) for x, s in (p.get("seo") or {}).items()}
    p["frames"] = frames_state(p) if p.get("script") else {}
    p["file_v"] = {**file_versions(d, "images"), **file_versions(d, "clips"), **file_versions(d, "output")}
    p["stopping"] = pid in STOP
    p["approval"] = {w: approved(p, w) for w in ("script", "images")}
    p["frame_check"] = bool(llm.providers_for("frames"))
    p["maps"] = {}
    for f in sorted((d / "maps").glob("[0-9][0-9][0-9]_*.mp4"), key=lambda f: f.stat().st_mtime) if (d / "maps").exists() else []:
        if ".part" not in f.name:
            p["maps"][str(int(f.name[:3]))] = f.name
    p["stale_voice"] = {l: voice_fresh(p, l) for l in p["audio_langs"] if l in VOICES} if p.get("script") else {}
    p["spent_usd"] = round(sum(c.get("usd", 0) for c in p.get("costs", [])), 2)
    p["running"] = sorted(k for (i, k) in ACTIVE if i == pid)
    p["ru"] = ru_view(p)
    p.pop("tcache", None)
    p.pop("ru_edit", None)
    return p


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте идёт работа — дождитесь окончания")
    shutil.rmtree(pdir(pid))
    return {"ok": True}


@app.post("/api/projects/{pid}/search")
def search(pid: str, bg: BackgroundTasks):
    load(pid)
    launch(bg, pid, "search", run_search, msg="Ищу на YouTube…")
    return {"ok": True}


@app.post("/api/projects/{pid}/pick")
def pick(pid: str, req: PickVideo):
    if not re.match(r"^https?://(www\.|m\.)?(youtube\.com|youtu\.be)/", req.url.strip()):
        raise HTTPException(400, "Нужна ссылка YouTube")
    mutate(pid, lambda p: p.update(video={"url": req.url.strip(), "title": req.title}))
    set_status(pid, "search", "done", f"выбрано: {req.title or req.url}")
    return {"ok": True}


@app.post("/api/projects/{pid}/summary")
def summary(pid: str, bg: BackgroundTasks):
    if not load(pid).get("video"):
        raise HTTPException(400, "Сначала выберите видео")
    launch(bg, pid, "summary", run_summary)
    return {"ok": True}


@app.post("/api/projects/{pid}/script")
def script(pid: str, req: ScriptReq, bg: BackgroundTasks):
    if not load(pid).get("summary"):
        raise HTTPException(400, "Сначала сделайте сводку")
    launch(bg, pid, "script", run_script, req.minutes, req.review)
    return {"ok": True}


@app.post("/api/projects/{pid}/review")
def review(pid: str, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    if not llm.providers_for("review"):
        raise HTTPException(400, "Нет ключа ни Claude, ни Gemini")
    launch(bg, pid, "script", run_review, msg="редактура в очереди")
    return {"ok": True}


@app.post("/api/projects/{pid}/script/revert")
def revert_script(pid: str):
    def f(p):
        if not p.get("script_draft"):
            raise HTTPException(400, "Черновика нет")
        p["script"], p["script_draft"] = p["script_draft"], p["script"]
        if p.get("review"):
            p["review"]["stale"] = True
    mutate(pid, f)
    log(pid, "Сценарий: переключено между черновиком и редактурой")
    return {"ok": True}


@app.put("/api/projects/{pid}/script")
def edit_script(pid: str, req: ScriptEdit):
    try:
        s = smart.normalize_script(req.script)
    except ValueError as e:
        raise HTTPException(400, str(e))

    def f(p):
        p["script"] = s
        if p.get("review"):
            p["review"]["stale"] = True
    mutate(pid, f)
    log(pid, "Сценарий отредактирован вручную (изменённые кадры и реплики будут переделаны)")
    return {"ok": True, "warnings": s["warnings"]}


class RuEdit(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    was: str = Field(max_length=2000)       # английская реплика, которую видел человек: защита от правки поверх чужой


@app.put("/api/projects/{pid}/ru/{n}")
def edit_russian(pid: str, n: int, req: RuEdit):
    """Правка сцены на русском. В английский текст попадёт после утверждения сценария."""
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте идёт работа — дождитесь окончания")
    text = " ".join(req.text.split())
    if not text:
        raise HTTPException(400, "Текст сцены не может быть пустым")

    def f(p):
        sc = next((x for x in (p.get("script") or {}).get("scenes", []) if x["n"] == n), None)
        if not sc:
            raise HTTPException(404, "Нет такой сцены")
        if sc["narration"] != req.was:
            raise HTTPException(409, "Сцену уже изменили на другом устройстве. Скопируйте свой текст, закройте окно и откройте сцену снова.")
        if sc.get("cite"):
            raise HTTPException(400, "В этой сцене дословная цитата, она меняется в полной версии")
        k, e = smart.fp(sc["narration"]), p.setdefault("ru_edit", {})
        if (p.get("tcache") or {}).get("ru", {}).get(k) == text:
            e.pop(k, None)          # вернули как было
        else:
            e[k] = text
    mutate(pid, f)
    log(pid, f"Сцена {n}: правка на русском")
    return {"ok": True}


def put_script(pid: str, script: dict) -> dict:
    """Готовый сценарий. Переводы из полей narration_<язык> попадают в кэш переводов,
    поэтому озвучка берёт именно их и не тратит вызовы модели."""
    load(pid)
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте идёт работа — дождитесь окончания")
    try:
        s = smart.normalize_script(script)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cache = smart.take_translations(s, [l for l in VOICES if l != "en"])

    def f(p):
        if p.get("script"):
            p["script_draft"] = p["script"]
        p["script"] = s
        if p.get("review"):
            p["review"]["stale"] = True
        for lang, lines in cache.items():
            p.setdefault("tcache", {}).setdefault(lang, {}).update(lines)
        for st in ("search", "summary"):
            if p["status"][st]["state"] != "done":
                p["status"][st] = {"state": "done", "msg": "не нужно: сценарий из файла", "t": time.time()}
        p["status"]["script"] = {"state": "done", "msg": f"{len(s['scenes'])} сцен из файла", "t": time.time()}
        if p["status"]["images"]["state"] in ("todo", "done"):
            p["status"]["images"] = {"state": "waiting", "msg": "Сгенерируйте кадры", "t": time.time()}
    mutate(pid, f)
    langs = {lang: len(lines) for lang, lines in cache.items()}
    log(pid, f"Сценарий импортирован: {len(s['scenes'])} сцен" +
        (", переводы: " + ", ".join(langs) if langs else ""))
    return {"ok": True, "scenes": len(s["scenes"]), "translations": langs, "warnings": s["warnings"]}


@app.post("/api/projects/{pid}/script/import")
def import_script(pid: str, req: ScriptEdit):
    return put_script(pid, req.script)


@app.post("/api/projects/{pid}/clips/{n}")
async def upload_clip(pid: str, n: int, file: UploadFile = File(...)):
    d = pdir(pid)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "Нужен mp4/mov/webm или png/jpg/webp")
    if not 1 <= n <= 999:
        raise HTTPException(400, "bad scene")
    for old in (d / "clips").glob(f"{n:03d}.*"):
        old.unlink()
    with open(d / "clips" / f"{n:03d}{ext}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    clips_status(pid)
    return {"ok": True}


def check_key(pid: str, key: str) -> dict:
    sh = next((x for x in shots.of_script(load(pid).get("script")) if x["key"] == key), None)
    if not shots.KEY_RE.fullmatch(key) or not sh:
        raise HTTPException(404, "Такого плана нет")
    return sh


@app.get("/api/projects/{pid}/shots/{key}/prompt")
def shot_prompt(pid: str, key: str):
    """Промпт, с которым кадр оживляют во Flow."""
    return {"prompt": shots.flow_prompt(check_key(pid, key))}


@app.post("/api/projects/{pid}/shots/{key}/image")
def shot_image(pid: str, key: str, bg: BackgroundTasks):
    check_key(pid, key)
    launch(bg, pid, "images", run_images, key, True, msg=f"рисую кадр {key}")
    return {"ok": True}


OWN_VOICE = re.compile(r"voice-([a-z]{2})-0*(\d{1,3})\.(wav|mp3|m4a|flac)")


async def put_voice(pid: str, f: UploadFile, lang: str, n: int, ext: str) -> str | None:
    """Своя запись реплики вместо синтеза. Возвращает причину отказа или None."""
    p = load(pid)
    lines = [x["narration"] for x in (p.get("script") or {}).get("scenes", [])]
    if lang not in VOICES or not 1 <= n <= len(lines):
        return "нет такого языка или сцены"
    text = lines[n - 1] if lang == "en" else p.get("tcache", {}).get(lang, {}).get(smart.fp(lines[n - 1]))
    if text is None:
        return "сначала нужен перевод реплики"
    if {(pid, "voice"), (pid, "montage"), (pid, "autopilot")} & ACTIVE:
        return "сейчас идёт озвучка или монтаж"
    out = pdir(pid) / "audio" / lang
    out.mkdir(parents=True, exist_ok=True)
    raw, tmp = out / f".{n:03d}.{ext}", out / f".{n:03d}.new.mp3"
    try:
        with open(raw, "wb") as w:
            await asyncio.to_thread(shutil.copyfileobj, f.file, w)
        await asyncio.to_thread(run_ff, ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-vn", "-ar", "48000", "-b:a", "192k", str(tmp)], "озвучка")
        if ffprobe_dur(tmp) < .3:
            return "файл не читается"
        os.replace(tmp, out / f"{n:03d}.mp3")
    except RuntimeError:
        return "файл не читается"
    finally:
        raw.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    # отпечаток как у синтеза: реплика не изменилась — кнопка «Озвучить» запись не перезапишет
    fpv = voice_fp(p, lang, text)
    mutate(pid, lambda q: q["assets"].setdefault("voice", {}).setdefault(lang, {}).__setitem__(str(n), fpv))
    return None


@app.post("/api/projects/{pid}/media")
async def upload_media(pid: str, files: list[UploadFile] = File(...)):
    """Много файлов сразу: клипы и кадры раскладываются по планам по имени (scene-003-2.mp4), своя озвучка — voice-en-003.wav."""
    d = pdir(pid)
    s = load(pid).get("script")
    known = {sh["key"]: sh for sh in shots.of_script(s)}
    placed, skipped = [], []
    for f in files:
        name = Path(f.filename or "").name
        ext = Path(name).suffix.lower()
        if v := OWN_VOICE.fullmatch(name.lower()):
            if why := await put_voice(pid, f, v[1], int(v[2]), v[3]):
                skipped.append(f"{name} ({why})")
            else:
                placed.append({"file": name, "key": f"голос {v[1]} {int(v[2]):03d}"})
            continue
        key = shots.file_key(name)
        if key not in known or ext not in (".mp4", ".mov", ".webm", *cut.IMG):
            skipped.append(name)
            continue
        is_img = ext in cut.IMG
        sub = d / ("images" if is_img else "clips")
        sub.mkdir(exist_ok=True)
        tmp = sub / f".{key}{ext}"
        with open(tmp, "wb") as out:
            await asyncio.to_thread(shutil.copyfileobj, f.file, out)
        info = await asyncio.to_thread(cut.probe, tmp)
        if not info["w"]:
            tmp.unlink()
            skipped.append(f"{name} (файл не читается)")
            continue
        if is_img:
            if ext != ".png":
                await asyncio.to_thread(run_ff, ["ffmpeg", "-y", "-v", "error", "-i", str(tmp),
                                                 str(sub / f"{key}.png")], name)
                tmp.unlink()
            else:
                os.replace(tmp, sub / f"{key}.png")
            fpv = smart.image_fp(s, known[key])
            mutate(pid, lambda p: p["assets"]["images"].__setitem__(shots.asset_key(key), fpv))
        else:
            for old in sub.glob(f"{key}.*"):
                old.unlink()
            os.replace(tmp, sub / f"{key}{ext}")
        placed.append({"file": name, "key": key})
    if placed:
        clips_status(pid)
        log(pid, "Загружено: " + ", ".join(x["key"] for x in placed))
    return {"placed": placed, "skipped": skipped}


# ---------- помощники: раскладчик клипов на компьютере ----------
# /api/helper/… открыт без пароля панели, но без ключа там можно только попросить доступ.
CLIP_EXT, CLIP_MAX = (".mp4", ".mov", ".webm"), 500 * 1024 * 1024


class HelperAsk(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class HelperSecret(BaseModel):
    secret: str = Field(min_length=20, max_length=100)


def _helper(key: str) -> str:
    name = helpers.who(ROOT_DATA, key)
    if not name:
        raise HTTPException(401, "Нет доступа: разрешите помощника в Studio")
    return name


@app.post("/api/helper/ask")
def helper_ask(req: HelperAsk):
    a = helpers.ask(req.name)
    if not a:
        raise HTTPException(429, "Слишком много просьб о доступе, попробуйте позже")
    return a


@app.post("/api/helper/claim")
def helper_claim(req: HelperSecret):
    return helpers.claim(ROOT_DATA, req.secret)


@app.get("/api/helper/projects")
def helper_projects(x_helper_key: str = Header("")):
    _helper(x_helper_key)
    return [{"id": p["id"], "name": p["name"]} for p in list_projects()]


@app.put("/api/helper/projects/{pid}/clips/{name}")
async def helper_clip(pid: str, name: str, request: Request, x_helper_key: str = Header("")):
    """Новый клип от раскладчика (тело запроса — сам файл). Готовый клип никогда не заменяется."""
    who, d = _helper(x_helper_key), pdir(pid)
    key, ext = shots.file_key(name), Path(name).suffix.lower()
    if ext not in CLIP_EXT:
        raise HTTPException(400, "Нужен mp4, mov или webm")
    check_key(pid, key or "")
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте идёт работа, попробуйте позже")
    have = lambda: any((d / "clips").glob(f"{key}.*"))  # noqa: E731
    if have():
        return {"placed": False, "why": "в Studio уже есть клип этого плана"}
    tmp, size = d / "clips" / f".{uuid.uuid4().hex}{ext}", 0
    try:
        with open(tmp, "wb") as f:
            async for part in request.stream():
                size += len(part)
                if size > CLIP_MAX:
                    raise HTTPException(413, "Файл больше 500 МБ")
                await asyncio.to_thread(f.write, part)
        if not (await asyncio.to_thread(cut.probe, tmp))["w"]:
            raise HTTPException(400, "Видео не читается")
        if have():
            return {"placed": False, "why": "в Studio уже есть клип этого плана"}
        os.replace(tmp, d / "clips" / f"{key}{ext}")
    finally:
        tmp.unlink(missing_ok=True)
    clips_status(pid)
    log(pid, f"Клип {key} прислал помощник: {who}")
    return {"placed": True, "key": key}


@app.get("/api/helpers")
def helpers_list():
    return helpers.listing(ROOT_DATA)


class HelperAnswer(BaseModel):
    allow: bool


@app.post("/api/helpers/{hid}")
def helper_answer(hid: str, req: HelperAnswer):
    if not helpers.decide(hid, req.allow):
        raise HTTPException(404, "Просьба устарела, помощник попросит снова")
    return {"ok": True}


@app.delete("/api/helpers/{hid}")
def helper_drop(hid: str):
    if not helpers.drop(ROOT_DATA, hid):
        raise HTTPException(404, "Такого помощника нет")
    return {"ok": True}


class MapsReq(BaseModel):
    force: bool = False


def _need_script(pid: str, task: str = ""):
    p = load(pid)
    if not p.get("script"):
        raise HTTPException(400, "Нет сценария")
    if task and not llm.providers_for(task):
        raise HTTPException(400, "Для проверки кадров нужен ключ Gemini" if task == "frames" else "Нет ключа ни Claude, ни Gemini")
    return p


def _need_scene(pid: str, n: int) -> dict:
    sc = next((x for x in _need_script(pid)["script"]["scenes"] if x["n"] == n), None)
    if not sc:
        raise HTTPException(404, "Нет такой сцены")
    return sc


@app.get("/api/atlas")
def get_atlas():
    return {"cities": {k: v[2:] for k, v in maps.atlas.CITIES.items()}, "realms": {k: v[:3] for k, v in maps.atlas.REALMS.items()},
            "plans": maps.PLANS, "kinds": maps.KINDS}


@app.post("/api/projects/{pid}/maps")
def plan_maps(pid: str, req: MapsReq, bg: BackgroundTasks):
    _need_script(pid, "maps")
    launch(bg, pid, "script", run_maps, req.force, msg="карты в очереди")
    return {"ok": True}


@app.put("/api/projects/{pid}/maps/{n}")
def set_map(pid: str, n: int, spec: dict):
    _need_scene(pid, n)
    try:
        m = maps.normalize(spec)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    mutate(pid, lambda p: p["script"]["scenes"][n - 1].__setitem__("map", m))
    return {"ok": True, "map": m}


@app.delete("/api/projects/{pid}/maps/{n}")
def drop_map(pid: str, n: int):
    _need_scene(pid, n)
    mutate(pid, lambda p: p["script"]["scenes"][n - 1].pop("map", None))
    return {"ok": True}


@app.post("/api/projects/{pid}/maps/{n}/preview")
def preview_map(pid: str, n: int, bg: BackgroundTasks):
    if not _need_scene(pid, n).get("map"):
        raise HTTPException(400, "У сцены нет карты")
    launch(bg, pid, "", run_map_preview, n, key="map")
    return {"ok": True}


@app.post("/api/projects/{pid}/facts")
def check_history(pid: str, req: MapsReq, bg: BackgroundTasks):
    _need_script(pid, "facts")
    launch(bg, pid, "script", run_facts, req.force, msg="проверка истории в очереди")
    return {"ok": True}


@app.post("/api/projects/{pid}/facts/fix")
def fix_history(pid: str, bg: BackgroundTasks):
    if not (_need_script(pid, "facts").get("facts") or {}).get("fixes"):
        raise HTTPException(400, "Исправлений нет: сначала проверьте историю")
    launch(bg, pid, "script", run_fix_facts, msg="исправляю реплики")
    return {"ok": True}


class AcceptReq(BaseModel):
    id: str
    source: str = Field(min_length=3, max_length=300)    # книга, статья или ссылка, где это проверено


@app.post("/api/projects/{pid}/facts/accept")
def accept_fact(pid: str, req: AcceptReq):
    def f(p):
        c = next((c for c in (p.get("facts") or {}).get("claims") or [] if c["id"] == req.id), None)
        if not c:
            raise HTTPException(404, "Нет такого утверждения")
        c["accepted"] = req.source
    mutate(pid, f)
    log(pid, f"Факт принят вручную, источник: {req.source}")
    return {"ok": True}


class CiteReq(BaseModel):
    text: str = Field(min_length=3, max_length=2000)
    author: str = ""
    work: str = ""
    place: str = ""
    translator: str = ""
    url: str = ""
    narration: str = Field("", max_length=1200)      # реплика диктора; пусто — не менять
    show: bool = True                                # экран с цитатой


@app.get("/api/books")
def books():
    return {"books": cite.BOOKS, "hosts": cite.HOSTS}


@app.put("/api/projects/{pid}/cite/{n}")
async def set_cite(pid: str, n: int, req: CiteReq):
    """Цитата сцены. Программа тут же сверяет её с текстом по ссылке."""
    sc = _need_scene(pid, n)
    try:
        c = cite.clean(req.model_dump(include=set(cite.FIELDS)))
        say = req.narration.strip() or sc["narration"]
        if not cite.within(c["text"], say):
            raise ValueError("диктор должен читать цитату слово в слово: вставьте её в реплику")
        old = sc.get("map")
        if req.show and old and old["kind"] != "quote":
            raise ValueError("в этой сцене уже есть карта или свиток: уберите их или снимите галочку «Показать на экране»")
        m = maps.normalize(cite.card(c, old, f"{n:03d}")) if req.show else None
    except ValueError as e:
        raise HTTPException(400, str(e))
    was = sc.get("cite") or {}
    if (was.get("ok") or {}).get("fp") == cite.mark(c):     # ничего не поменялось — отметка остаётся
        c["ok"], why = was["ok"], ""
    else:
        why = await cite.check(c)

    def f(p):
        x = p["script"]["scenes"][n - 1]
        if x["narration"] != sc["narration"]:
            raise HTTPException(409, "Реплика изменилась, пока шла сверка. Откройте цитату заново")
        if say != x["narration"] and p.get("review"):
            p["review"]["stale"] = True
        x.update(cite=c, narration=say)
        if m:
            x["map"] = m
        elif (x.get("map") or {}).get("kind") == "quote":
            x.pop("map")
        p["script"] = smart.normalize_script(p["script"])
    mutate(pid, f)
    log(pid, f"Цитата сцены {n}: {cite.sign(c)}. " + (f"Не проверена: {why}" if why else "Совпала с источником слово в слово"))
    return {"ok": not why, "why": why}


@app.delete("/api/projects/{pid}/cite/{n}")
def drop_cite(pid: str, n: int):
    _need_scene(pid, n)

    def f(p):
        x = p["script"]["scenes"][n - 1]
        x.pop("cite", None)
        if (x.get("map") or {}).get("kind") == "quote":
            x.pop("map")
    mutate(pid, f)
    log(pid, f"Цитата сцены {n} убрана, реплика осталась")
    return {"ok": True}


class HandReq(BaseModel):
    note: str = Field(min_length=5, max_length=300)    # издание и страница, по которым сверил человек


@app.post("/api/projects/{pid}/cite/{n}/accept")
def accept_cite(pid: str, n: int, req: HandReq):
    if not _need_scene(pid, n).get("cite"):
        raise HTTPException(400, "У сцены нет цитаты")

    def f(p):
        c = p["script"]["scenes"][n - 1]["cite"]
        c["ok"] = {"fp": cite.mark(c), "how": "hand", "note": req.note.strip()}
    mutate(pid, f)
    log(pid, f"Цитата сцены {n} сверена вручную: {req.note}")
    return {"ok": True}


class FindReq(BaseModel):
    book: str


@app.post("/api/projects/{pid}/cite/{n}/find")
async def find_cite(pid: str, n: int, req: FindReq):
    """Подбирает цитату к сцене из книги. Ничего не сохраняет: решает человек."""
    sc = _need_scene(pid, n)
    b = next((x for x in cite.BOOKS if x["id"] == req.book), None)
    if not b:
        raise HTTPException(404, "Нет такой книги")
    _need_script(pid, "cite")
    try:
        return await cite.find(sc["narration"], b, _asker(pid, "поиск цитаты"))
    except (ValueError, httpx.HTTPError, RuntimeError) as e:
        raise HTTPException(400, str(e) or "библиотека не ответила, попробуйте позже")


class StoryReq(BaseModel):
    per: int = Field(3, ge=2, le=shots.MAX_SHOTS)
    force: bool = False


@app.post("/api/projects/{pid}/storyboard")
def storyboard(pid: str, req: StoryReq, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    if not llm.providers_for("shots"):
        raise HTTPException(400, "Нет ключа ни Claude, ни Gemini")
    launch(bg, pid, "script", run_storyboard, req.per, req.force, msg="раскадровка в очереди")
    return {"ok": True}


@app.get("/api/projects/{pid}/flow-queue")
def flow_queue(pid: str):
    """Что оживить во Flow: сложные кадры — Flow (pick — на сегодня), простые — свой ноутбук (who)."""
    q = flow_plan(load(pid))
    return {"count": len(q), "queue": q}


# ---------- очередь клипов: одна на все ролики ----------
def clip_films() -> list[dict]:
    """Ролики для очереди: сначала те, где кадры утверждены, потом более новые. Сцены с картой или цитатой на экране не нужны."""
    out = []
    for f in DATA.glob("*/project.json"):
        try:
            p = load(f.parent.name)
        except (HTTPException, OSError, ValueError, KeyError):
            continue
        scenes = (p.get("script") or {}).get("scenes") or []
        if not scenes or not re.fullmatch(r"[a-f0-9]{8}", p.get("id", "")):
            continue
        have = sorted({c.name.split(".")[0] for c in (f.parent / "clips").glob("[0-9]*")})
        covered = {sc["n"] for sc in scenes if sc.get("map")}
        cards = [{"key": c["key"], "n": c["n"], "s": c["s"], "score": c["score"], "why": c["why"], "prompt": c["prompt"], "image": c["image"],
                  "save_as": c["save_as"]} for c in flow_plan(p, exact=False) if c["n"] not in covered]
        out.append(({"id": p["id"], "name": p["name"], "ready": approved(p, "script"), "total": len(shots.of_script(p["script"])),
                     "have": have, "scenes": cards}, (not approved(p, "images"), -(p.get("created") or 0))))
    return [x for x, _ in sorted(out, key=lambda t: t[1])]


class ClipTake(BaseModel):
    account: str = Field(min_length=1, max_length=60)


class ClipMark(BaseModel):
    what: Literal["refused", "error", "skip", "free", "back"]
    note: str = Field("", max_length=300)


class ClipAccount(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    back: float = Field(0, ge=0)
    stop: str = Field("", max_length=300)


class ClipFilm(BaseModel):
    on: bool


@app.get("/api/clip-queue")
def clip_queue():
    return CLIPQ.view(clip_films())


@app.post("/api/clip-queue/take")
def clip_take(req: ClipTake):
    """Следующая сцена. Только отдаёт задание: сама студия в Gemini не ходит и ничего не запускает."""
    return CLIPQ.take(clip_films(), req.account)


@app.put("/api/clip-queue/account")
def clip_account(req: ClipAccount):
    CLIPQ.account(req.name, req.back, req.stop)
    return {"ok": True}


@app.put("/api/clip-queue/{pid}")
def clip_film(pid: str, req: ClipFilm):
    pdir(pid)
    CLIPQ.film(pid, req.on)
    return {"ok": True}


@app.post("/api/clip-queue/{pid}/{key}")
def clip_mark(pid: str, key: str, req: ClipMark):
    check_key(pid, key)
    CLIPQ.mark(pid, key, req.what, req.note)
    return {"ok": True}


class LookReq(BaseModel):
    titles: bool = True                               # название, главы, финальные титры
    cta: bool = True                                  # «Подписаться», колокольчик и вопрос зрителям
    subs: bool = False                                # субтитры прямо в кадре: выключены, на YouTube они идут отдельными дорожками
    cards: bool = True                                # заставка перед каждой новой главой
    motion: bool = True                               # живые кадры: объём, небо, огонь, снег
    look: bool = True                                 # цвет, виньетка, зерно
    score: bool = True                                # своя музыка под голосом, если свой трек не выбран
    score_vol: float = Field(0.25, ge=0.05, le=1)
    ambience: float = Field(0.2, ge=0, le=1)          # звук самих клипов под голосом
    credits: str = Field("", max_length=400)          # строки финальных титров


@app.put("/api/projects/{pid}/look")
def set_look(pid: str, req: LookReq):
    mutate(pid, lambda p: p.update(look=req.model_dump()))
    return {"ok": True}


@app.post("/api/projects/{pid}/images")
def images(pid: str, bg: BackgroundTasks, force: bool = False):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    launch(bg, pid, "images", run_images, None, force)
    return {"ok": True}


@app.post("/api/projects/{pid}/frames/check")
def check_images(pid: str, bg: BackgroundTasks, force: bool = False):
    _need_script(pid, "frames")
    launch(bg, pid, "images", run_check_frames, force, msg="проверка кадров в очереди")
    return {"ok": True}


@app.post("/api/projects/{pid}/frames/fix")
def fix_images(pid: str, bg: BackgroundTasks):
    p = _need_script(pid, "frames")
    if not quality.bad_keys(frames_state(p)):
        raise HTTPException(400, "Кадров с ошибками нет: сначала проверьте кадры")
    launch(bg, pid, "images", run_fix_frames, msg="перерисовываю кадры с ошибками")
    return {"ok": True}


@app.post("/api/projects/{pid}/frames/{key}/accept")
def accept_frame(pid: str, key: str):
    """Человек посмотрел кадр и решил, что он годится."""
    def f(p):
        if key not in (frames_state(p) if p.get("script") else {}):
            raise HTTPException(404, "Этот кадр ещё не проверен")
        p["frames"][key]["accepted"] = True
    mutate(pid, f)
    log(pid, f"Кадр {key} принят вручную")
    return {"ok": True}


@app.post("/api/projects/{pid}/images/{n}")
def image_one(pid: str, n: int, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    launch(bg, pid, "images", run_images, shots.key(n), True, msg=f"перегенерация кадра {n}")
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
    launch(bg, pid, "scenes", run_veo, nums, msg=f"Veo: в очереди {len(nums)} сцен")
    return {"ok": True, "count": len(nums), "est_usd": round(len(nums) * 8 * VEO_PRICE_PER_SEC, 2)}


class NarratorReq(BaseModel):
    narrator: str = Field(pattern="^(george|one|microsoft)$")


@app.put("/api/projects/{pid}/narrator")
def set_narrator(pid: str, req: NarratorReq):
    """Сменить диктора: реплики другого голоса станут устаревшими, кнопка «Озвучить» переделает их."""
    if {(pid, "voice"), (pid, "montage"), (pid, "autopilot")} & ACTIVE:
        raise HTTPException(409, "Сейчас идёт озвучка или монтаж")
    mutate(pid, lambda p: p.update(narrator=req.narrator))
    return {"ok": True}


@app.post("/api/projects/{pid}/voice")
def voice(pid: str, req: LangsReq, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    check_langs(req.langs)
    launch(bg, pid, "voice", run_voice, req.langs)
    return {"ok": True}


@app.post("/api/projects/{pid}/montage")
def montage(pid: str, req: LangsReq, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    check_langs(req.langs)
    launch(bg, pid, "montage", run_montage, req.langs)
    return {"ok": True}


@app.post("/api/projects/{pid}/thumbnail")
def thumbnail(pid: str, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    launch(bg, pid, "montage", run_thumb, msg="превью в очереди")
    return {"ok": True}


@app.post("/api/projects/{pid}/covers/{lang}")
def make_covers(pid: str, lang: str, bg: BackgroundTasks):
    _need_script(pid, "seo")
    check_langs([lang])
    if not (pdir(pid) / "output" / "thumbnail.png").exists():
        raise HTTPException(400, "Сначала нарисуйте фон обложки")
    launch(bg, pid, "montage", run_covers, lang, msg="обложка в очереди")
    return {"ok": True}


def _excerpt_film(pid: str, lang: str):
    check_langs([lang])
    if {(pid, "autopilot"), (pid, "montage")} & ACTIVE:
        raise HTTPException(409, "Дождитесь завершения монтажа.")
    p = load(pid)
    try:
        film = excerpts.timeline(p, pdir(pid) / "output", lang)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return film, p["timings"][lang]


@app.get("/api/projects/{pid}/excerpts/{lang}")
def excerpt_film(pid: str, lang: str):
    film, _ = _excerpt_film(pid, lang)
    return film


def run_excerpts(pid: str, lang: str, req: excerpts.Export, film: dict, durs: list):
    out = pdir(pid) / "output"
    total = len(req.spans)
    try:
        for index, span in enumerate(req.spans, 1):
            mutate(pid, lambda p: p.update(excerpt_job={"state": "running", "index": index, "total": total}))
            item = excerpts.render(out, lang, film, req, span, durs)
            try:
                mutate(pid, lambda p: p.setdefault("excerpts", []).insert(0, item))
            except Exception:
                excerpts.discard(out, item["id"])
                raise
        mutate(pid, lambda p: p.update(excerpt_job={"state": "done", "total": total}))
        log(pid, f"Клипы из фильма {lang} · {req.ratio} · готово {total}")
    except Exception as exc:
        msg = str(exc) if isinstance(exc, ValueError) else "Не удалось собрать клип. Проверьте исходное видео и свободное место."
        JOURNAL.error("Нарезка", exc, pid)
        mutate(pid, lambda p: p.update(excerpt_job={"state": "error", "msg": msg}))


@app.post("/api/projects/{pid}/excerpts/{lang}")
async def export_excerpts(pid: str, lang: str, req: excerpts.Export, bg: BackgroundTasks):
    film, durs = await asyncio.to_thread(_excerpt_film, pid, lang)
    try:
        excerpts.validate(req, film)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    launch(bg, pid, "", run_excerpts, lang, req, film, durs, key="excerpts")
    return {"ok": True, "count": len(req.spans)}


@app.delete("/api/projects/{pid}/excerpts/{uid}")
def delete_excerpt(pid: str, uid: str):
    def remove(p):
        if not re.fullmatch("[0-9a-f]{32}", uid) or not any(x["id"] == uid for x in p.get("excerpts", [])):
            raise HTTPException(404, "Такого клипа нет")
        p["excerpts"] = [x for x in p["excerpts"] if x["id"] != uid]
    mutate(pid, remove)
    excerpts.discard(pdir(pid) / "output", uid)
    return {"ok": True}


@app.post("/api/projects/{pid}/shorts/{lang}")
def make_short(pid: str, lang: str, bg: BackgroundTasks):
    _need_script(pid, "script")
    check_langs([lang])
    launch(bg, pid, "montage", run_shorts, lang, msg="Shorts в очереди")
    return {"ok": True}


@app.delete("/api/projects/{pid}/shorts/{sid}")
def drop_short(pid: str, sid: str):
    it = next((x for x in load(pid).get("shorts") or [] if x["id"] == sid), None)
    if not it:
        raise HTTPException(404, "Нет такого Short")
    mutate(pid, lambda p: p.__setitem__("shorts", [x for x in p["shorts"] if x["id"] != sid]))
    (pdir(pid) / "output" / it["file"]).unlink(missing_ok=True)
    return {"ok": True}


class CoverEdit(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=60)
    accent: str = Field("", max_length=60)
    style: str = ""


@app.put("/api/projects/{pid}/covers/{lang}/{i}")
def edit_cover(pid: str, lang: str, i: int, req: CoverEdit):
    """Выбрать обложку; если прислан текст или стиль — сначала перерисовать её."""
    c = (load(pid).get("covers") or {}).get(lang)
    if not c or not 0 <= i < len(c["items"]):
        raise HTTPException(404, "Такой обложки нет")
    h, out = dict(c["items"][i]), pdir(pid) / "output"
    if req.text:
        h.update(text=cover.tidy(req.text), accent=req.accent.strip(), why="ваш текст")
        if not h["text"]:
            raise HTTPException(400, "Пустая надпись")
    if req.style:
        if req.style not in cover.STYLES:
            raise HTTPException(400, "Нет такого стиля")
        h["style"] = req.style
    if req.text or req.style:
        cover.draw(out / "thumbnail.png", h["text"], h["accent"], out / h["file"], h.get("style", "udar"), cover.hero(out / "thumbnail.png"))

    def f(p):
        c = p["covers"][lang]
        c["pick"] = i
        c["items"][i] = h
    mutate(pid, f)
    return {"ok": True}


class TitleEdit(BaseModel):
    title: str = Field(min_length=3, max_length=pack.HARD)


@app.put("/api/projects/{pid}/title/{lang}")
def edit_title(pid: str, lang: str, req: TitleEdit):
    """Выбрать или вписать название ролика: публикация берёт первое."""
    check_langs([lang])
    title = " ".join(req.title.split())
    if len(title) < 3 or re.search(r"[<>]", title):
        raise HTTPException(400, "Название пустое или со знаками < >: YouTube такое не примет")

    def f(p):
        s = (p.get("seo") or {}).get(lang)
        if not s:
            raise HTTPException(400, "Сначала сделайте SEO-пакет: в нём варианты названия")
        s["titles"] = pack.first(s["titles"], title)
    mutate(pid, f)
    s = load(pid)["seo"][lang]
    (pdir(pid) / "output" / f"seo_{lang}.txt").write_text(smart.seo_text(s, s.get("chapter_times") or []), "utf-8")
    return {"ok": True}


@app.post("/api/projects/{pid}/seo/{lang}")
def seo(pid: str, lang: str, bg: BackgroundTasks):
    if not load(pid).get("script"):
        raise HTTPException(400, "Нет сценария")
    check_langs([lang])
    if not llm.providers_for("seo"):
        raise HTTPException(400, "Нет ключа ни Claude, ни Gemini")
    launch(bg, pid, "montage", run_seo, lang, msg="SEO в очереди")
    return {"ok": True}


class PublishReq(BaseModel):
    lang: str = "en"
    langs: list[str] = []                 # на какие языки перевести название, описание и субтитры
    privacy: str = Field("private", pattern="^(private|unlisted|public|schedule)$")
    at: str = ""                          # время выхода, UTC: 2027-01-05T17:00:00Z
    ai: bool = True                       # пометка «созданный или изменённый контент»
    dry: bool = False                     # только подготовить тексты, ничего не отправлять


@app.post("/api/projects/{pid}/publish")
def publish_video(pid: str, req: PublishReq, bg: BackgroundTasks):
    p = load(pid)
    check_langs([req.lang])
    bad = [x for x in req.langs if x not in publish.LANGS]
    if bad:
        raise HTTPException(400, f"Неизвестные языки: {bad}")
    if not (pdir(pid) / "output" / f"video_{req.lang}.mp4").exists():
        raise HTTPException(400, "Сначала соберите видео на этом языке")
    if not (p.get("cues") or {}).get(req.lang):
        raise HTTPException(400, "Видео собрано старой версией Studio. Соберите его ещё раз, чтобы субтитры совпали по времени")
    if not llm.providers_for("seo"):
        raise HTTPException(400, "Нет ключа ни Claude, ни Gemini")
    if not req.dry:
        if FACT_GATE and facts.problems(p["script"], p.get("facts")):
            raise HTTPException(400, "Не все факты сверены с источниками. Откройте «Проверка истории»")
        if not publish.state(ROOT_DATA)["channel"]:
            raise HTTPException(400, "Сначала подключите канал YouTube")
        if req.privacy == "schedule":
            try:
                t = calendar.timegm(time.strptime(req.at, "%Y-%m-%dT%H:%M:%SZ"))
            except ValueError:
                raise HTTPException(400, "Выберите день и время выхода")
            if t < time.time() + 900:
                raise HTTPException(400, "Время выхода должно быть хотя бы на 15 минут позже текущего")
    launch(bg, pid, "montage", run_publish, req, msg="публикация в очереди")
    return {"ok": True}


@app.delete("/api/projects/{pid}/publish")
def forget_video(pid: str):
    """Забыть загрузку, чтобы отправить ролик заново. На самом YouTube ничего не удаляется."""
    if (pid, "montage") in ACTIVE:
        raise HTTPException(409, "Дождитесь конца публикации")
    mutate(pid, lambda p: p.pop("youtube", None))
    return {"ok": True}


class TubeClient(BaseModel):
    client_id: str = Field(min_length=20, max_length=200)
    client_secret: str = Field(min_length=10, max_length=200)


class TubeBack(BaseModel):
    address: str = Field(min_length=10, max_length=3000)


def _tube_call(fn, *a):
    try:
        return fn(ROOT_DATA, *a)
    except publish.Refused as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError:
        raise HTTPException(502, "Google не отвечает. Попробуйте ещё раз.")


@app.get("/api/youtube")
def tube_state():
    return publish.state(ROOT_DATA)


@app.put("/api/youtube/client")
def tube_client(req: TubeClient):
    publish.save(ROOT_DATA, {"client_id": req.client_id.strip(), "client_secret": req.client_secret.strip()})
    return {"ok": True}


@app.post("/api/youtube/start")
def tube_start():
    return {"url": _tube_call(publish.start)}


@app.post("/api/youtube/finish")
def tube_finish(req: TubeBack):
    return _tube_call(publish.finish, req.address)


@app.delete("/api/youtube")
def tube_off():
    d = publish.load(ROOT_DATA)
    publish.save(ROOT_DATA, {k: d[k] for k in ("client_id", "client_secret") if k in d})
    return {"ok": True}


@app.post("/api/projects/{pid}/autopilot")
def autopilot(pid: str, req: AutoReq, bg: BackgroundTasks):
    load(pid)
    check_langs(req.langs)
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте уже идёт работа")
    mutate(pid, lambda p: p.update(autopilot={"state": "running", "msg": "запуск", "t": time.time()}, auto=req.model_dump(), auto_tries=0))
    launch(bg, pid, "", run_autopilot, req, key="autopilot")
    return {"ok": True}


@app.post("/api/projects/{pid}/autopilot/stop")
def stop_autopilot(pid: str):
    """Рисование и проверка кадров прерываются на текущем кадре, монтаж — на текущей сцене, остальные этапы доходят до конца."""
    load(pid)
    if (pid, "autopilot") not in ACTIVE:
        if not (load(pid).get("autopilot") or {}).get("retry_at"):
            raise HTTPException(409, "Команда сейчас не работает")
        mutate(pid, lambda p: p.update(autopilot={"state": "stopped", "msg": "остановлено вами", "t": time.time()}))
        return {"ok": True}
    STOP.add(pid)
    mutate(pid, lambda p: p["autopilot"].update(stop=True))     # помним и после перезапуска
    if (pid, "autopilot") not in ACTIVE:    # закончил в этот самый миг: просьба не должна остаться на следующий запуск
        STOP.discard(pid)
        return {"ok": True}
    log(pid, "Автопилот: останавливаю по вашей просьбе")
    return {"ok": True}


# ---------- мобильная программа ----------
class ApproveReq(BaseModel):
    what: Literal["script", "images"]


@app.post("/api/projects/{pid}/approve")
def approve(pid: str, req: ApproveReq):
    """Человек прочитал сценарий или посмотрел кадры и согласен. Действует, пока они не изменятся."""
    if any(i == pid for i, _ in ACTIVE):
        raise HTTPException(409, "В проекте идёт работа — дождитесь окончания")

    def f(p):
        if not p.get("script"):
            raise HTTPException(400, "Нет сценария")
        if req.what == "images" and not drawn_keys(p):
            raise HTTPException(400, "Кадров ещё нет")
        p.setdefault("approved", {})[req.what] = approval_fp(p, req.what)
    mutate(pid, f)
    log(pid, "Утверждено: " + ("сценарий" if req.what == "script" else "кадры"))
    return {"ok": True}


@app.get("/api/projects/{pid}/preview/{name}")
def image_preview(pid: str, name: str):
    """Лёгкая копия кадра для телефона: JPEG 800 px вместо PNG в несколько мегабайт."""
    if not re.fullmatch(r"\d{3}(_\d+)?\.png", name) or not (src := pdir(pid) / "images" / name).exists():
        raise HTTPException(404, "Нет такого кадра")
    return FileResponse(mobile.preview(src, pdir(pid) / "previews"), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=2592000"})


class LoginReq(BaseModel):
    user: str = Field(max_length=200)
    password: str = Field(max_length=500)


@app.post("/api/mobile/login")
async def mobile_login(req: LoginReq, request: Request, response: Response):
    if ADMIN_PASS and not MOBILE.check(req.user, req.password):
        await asyncio.sleep(1)      # подбор пароля становится медленным
        raise HTTPException(401, "Неверное имя или пароль")
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto", ""))
    response.set_cookie(mobile.COOKIE, MOBILE.issue(), max_age=mobile.LIFETIME, httponly=True, samesite="strict", secure=https)
    return {"ok": True}


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=80, max_length=100, pattern=r"^[A-Za-z0-9_=-]+$")
    auth: str = Field(min_length=20, max_length=30, pattern=r"^[A-Za-z0-9_=-]+$")


class PushSub(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: PushKeys
    test: bool = False      # прислать пробное уведомление


class PushDrop(BaseModel):
    endpoint: str = Field(max_length=1000)


@app.get("/api/mobile/push")
def push_key():
    return {"key": PUSH.public_key()}


@app.post("/api/mobile/push")
def push_on(req: PushSub):
    if not push.good_endpoint(req.endpoint):
        raise HTTPException(400, "Эта служба уведомлений не поддерживается")
    PUSH.add({"endpoint": req.endpoint, "keys": req.keys.model_dump()})
    if req.test and (bad := PUSH.send("Steppe Studio", "Уведомления включены. Студия сообщит, когда понадобится ваше решение.", only=req.endpoint)):
        PUSH.drop(req.endpoint)
        raise HTTPException(502, "Уведомления не включены: " + bad[0])
    return {"ok": True}


@app.delete("/api/mobile/push")
def push_off(req: PushDrop):
    PUSH.drop(req.endpoint)
    return {"ok": True}


@app.post("/api/mobile/logout")
def mobile_logout(response: Response):
    response.delete_cookie(mobile.COOKIE)
    return {"ok": True}


# ---------- фоновая музыка ----------
MUSIC_EXT = (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac")


def _set_music(pid: str, d: Path, src_name: str, source: str):
    def f(p):
        old = p.get("music") or {}
        p["music"] = {"file": src_name, "source": source, "enabled": True,
                      "volume": old.get("volume", 0.25)}
    mutate(pid, f)
    for x in (d / "music").glob("bed.*"):
        if x.name != src_name:
            x.unlink()


@app.post("/api/projects/{pid}/music")
async def upload_music(pid: str, file: UploadFile = File(...)):
    d = pdir(pid)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in MUSIC_EXT:
        raise HTTPException(400, "Нужен mp3/wav/m4a/ogg/flac")
    (d / "music").mkdir(exist_ok=True)
    with open(d / "music" / f"bed{ext}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    _set_music(pid, d, f"bed{ext}", file.filename or "загрузка")
    log(pid, f"Фоновая музыка: {file.filename}")
    return {"ok": True}


@app.put("/api/projects/{pid}/music")
def music_settings(pid: str, req: MusicSettings):
    def f(p):
        if not p.get("music"):
            raise HTTPException(400, "Музыка не выбрана")
        p["music"].update(volume=req.volume, enabled=req.enabled)
    mutate(pid, f)
    return {"ok": True}


@app.delete("/api/projects/{pid}/music")
def music_off(pid: str):
    d = pdir(pid)
    shutil.rmtree(d / "music", ignore_errors=True)
    mutate(pid, lambda p: p.pop("music", None))
    return {"ok": True}


CAPCUT_README = """КАК СОБРАТЬ В CAPCUT
1. Новый проект, 16:9.
2. Импорт → выделите ВСЕ файлы из папки 01_scenes (они уже по порядку и под длину озвучки)
   → перетащите на таймлайн одним движением: сцены встанут подряд, голос уже внутри.
3. Текст → Автосубтитры, ИЛИ Субтитры → Импорт файла → subtitles_{lang}.srt.
4. Музыка: music.* (если выбрана в студии) на отдельную дорожку, громкость ~15–20%.
5. Переходы, эффекты, правки — как обычно. Экспорт 1080p.
02_voice — чистая озвучка по сценам (если захотите пересобрать сцену).
03_frames — исходные кадры (для превью в Canva или замены сцены).
cover.jpg — готовая обложка для YouTube (если делали). thumbnail.png — её фон без надписи.
seo_{lang}.txt — названия, описание с главами, теги и текст для превью (если делали SEO-пакет).
"""


@app.get("/api/projects/{pid}/capcut/{lang}")
def capcut_pack(pid: str, lang: str):
    import zipfile
    check_langs([lang])
    d = pdir(pid)
    work = d / "work" / lang
    segs = sorted(work.glob("[0-9][0-9][0-9].mp4")) if work.exists() else []
    if not segs:
        raise HTTPException(400, f"Сначала соберите видео на языке {lang} (этап Монтаж)")
    p = load(pid)
    zpath = d / "output" / f"capcut_{lang}.zip"
    cov = (p.get("covers") or {}).get(lang)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
        for f in segs:
            if (work / f"k{f.stem}.mp4").exists():      # заставка главы встаёт перед своей сценой
                z.write(work / f"k{f.stem}.mp4", f"01_scenes/scene_{f.stem}_0_chapter.mp4")
            z.write(f, f"01_scenes/scene_{f.stem}_1.mp4" if (work / f"k{f.stem}.mp4").exists() else f"01_scenes/scene_{f.stem}.mp4")
        for f in sorted((d / "audio" / lang).glob("*.mp3")):
            z.write(f, f"02_voice/voice_{f.stem}.mp3")
        for f in sorted((d / "images").glob("*.png")) if (d / "images").exists() else []:
            z.write(f, f"03_frames/frame_{f.stem}.png")
        for name, arc in ((f"subs_{lang}.srt", f"subtitles_{lang}.srt"), ("thumbnail.png", "thumbnail.png"),
                          (f"seo_{lang}.txt", f"seo_{lang}.txt"), *([(cov["items"][cov["pick"]]["file"], "cover.jpg")] if cov else [])):
            if (d / "output" / name).exists():
                z.write(d / "output" / name, arc)
        mus = music_file(d, p) or (work / "score.wav" if (work / "score.wav").exists() else None)
        if mus:
            z.write(mus, "music" + mus.suffix)
        z.writestr("README_CapCut.txt", CAPCUT_README.format(lang=lang))
    name = re.sub(r"[^\w\- ]", "", p["name"]).strip().replace(" ", "_") or pid
    return FileResponse(zpath, filename=f"{name}_CapCut_{lang}.zip")


@app.get("/api/projects/{pid}/flow-prompts.txt")
def flow_prompts(pid: str):
    p = load(pid)
    s = p.get("script") or {}
    lines = [f"STYLE: {s.get('style_bible', '')}", ""]
    for sc in s.get("scenes", []):
        for sh in shots.of_scene(sc):
            lines += [f"=== ПЛАН {sh['key']} {sh['beat']} ===", f"IMAGE: {sh['image_prompt']}",
                      f"MOTION: {shots.flow_prompt(sh)}", ""]
    path = pdir(pid) / "flow_prompts.txt"
    path.write_text("\n".join(lines), "utf-8")
    return FileResponse(path, filename=f"flow_prompts_{pid}.txt")


