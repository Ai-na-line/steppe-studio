"""Текстовые модели Steppe Studio: Claude (Anthropic) и Gemini (Google) за одним вызовом.

ask_json(task, prompt, schema) выбирает провайдера по TEXT_PROVIDER и задаче, при сбое
переключается на второго, всегда возвращает проверенный по схеме dict и цену вызова.

- Claude: официальный SDK `anthropic`, структурированный вывод (JSON по схеме гарантирован),
  адаптивное мышление, effort по задаче, серверный fallback при отказе модели.
- Gemini: REST, JSON-режим, повторы при 429/5xx, запасные модели. Только Gemini «смотрит»
  YouTube-видео, поэтому сводка всегда идёт через него.
"""
import asyncio
import json
import os
import re

import httpx

ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY", "")
# Основная модель Claude. Дешевле: claude-sonnet-5-5 ($2/$10) или claude-haiku-5-5 ($0.10/$0.50)
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5").strip()
# Модель для массовой простой работы (перевод). Пусто = та же, что CLAUDE_MODEL
CLAUDE_FAST_MODEL = os.getenv("CLAUDE_FAST_MODEL", "").strip() or CLAUDE_MODEL

GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_FALLBACKS = [m.strip() for m in os.getenv(
    "GEMINI_FALLBACK_MODELS", "gemini-flash-latest,gemini-3.5-flash").split(",") if m.strip()]
# Цена Gemini за 1М токенов "вход,выход". 0,0 = бесплатный лимит AI Studio
_gp = [float(x) for x in (os.getenv("GEMINI_PRICE_PER_M", "0,0").split(",") + ["0", "0"])[:2]]
GEMINI_PRICE = (_gp[0], _gp[1])

# auto: Claude для сценария/редактуры/перевода/SEO, если есть ключ; иначе Gemini.
# claude / gemini: принудительно один провайдер (второй остаётся запасным).
TEXT_PROVIDER = os.getenv("TEXT_PROVIDER", "auto").strip().lower()

# $ за 1М токенов (вход, выход). Мышление оплачивается как выход.
CLAUDE_PRICES = {
    "claude-fable-5-2": (8.0, 40.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
# Модели, для которых сервер Anthropic умеет повторить запрос на другой модели при отказе
SERVER_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5",
                          "claude-opus-5", "claude-sonnet-5-5"}

# Насколько глубоко думать на каждой задаче (effort): сценарий и редактура — главное
TASK_EFFORT = {"script": "high", "review": "high", "translate": "low", "seo": "medium",
               "summary": "medium", "shots": "medium", "maps": "medium", "facts_plan": "medium", "facts": "high", "cite": "medium"}
# Задачи, которые лучше делает Claude, если ключ есть
CLAUDE_TASKS = {"script", "review", "translate", "seo", "shots", "maps", "facts_plan", "facts", "cite"}

SYSTEM = ("You are the writers' room of a documentary YouTube channel. You write vivid, "
          "accurate narration, respect historical facts, never invent quotes or numbers, and "
          "mark anything uncertain. Follow the requested JSON schema exactly.")

RETRY_CODES = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


def claude_ready() -> bool:
    return bool(ANTHROPIC_KEY)


def gemini_ready() -> bool:
    return bool(GEMINI_KEY)


def providers_for(task: str) -> list[str]:
    """Порядок провайдеров для задачи: первый — основной, второй — запасной."""
    if task in ("summary", "frames"):  # видео и кадры смотрит только Gemini
        return ["gemini"]
    if TEXT_PROVIDER == "gemini":
        order = ["gemini", "claude"]
    elif TEXT_PROVIDER == "claude":
        order = ["claude", "gemini"]
    else:
        order = ["claude", "gemini"] if task in CLAUDE_TASKS else ["gemini", "claude"]
    return [p for p in order if (claude_ready() if p == "claude" else gemini_ready())]


def describe() -> dict:
    """Что сейчас подключено — для /api/config и /healthz (без ключей)."""
    return {"text_provider": TEXT_PROVIDER, "claude": claude_ready(), "claude_model": CLAUDE_MODEL,
            "claude_fast_model": CLAUDE_FAST_MODEL, "gemini": gemini_ready(),
            "gemini_model": GEMINI_MODEL,
            "routes": {t: (providers_for(t) or ["—"])[0] for t in
                       ("summary", "script", "review", "translate", "seo")}}


# ---------- JSON ----------
def parse_json(text: str):
    """Терпимый разбор: снимает ```json-ограду, берёт от первой { до последней }."""
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            return json.loads(t[a:b + 1])
        raise


def unwrap(schema: dict, data):
    """Gemini иногда отдаёт список без обёртки: [...] вместо {"maps": [...]}, или объект внутри списка."""
    if schema.get("type") != "object" or not isinstance(data, list):
        return data
    need = schema.get("required") or list(schema.get("properties", {}))
    if len(data) == 1 and isinstance(data[0], dict) and all(k in data[0] for k in need):
        return data[0]
    lists = [k for k in need if schema["properties"][k].get("type") == "array"]
    return {lists[0]: data} if len(need) == 1 and lists else data


def check(schema: dict, data, path="$"):
    """Мини-проверка по JSON-схеме (type/required/items/enum). Бросает LLMError с путём."""
    typ = schema.get("type")
    py = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
          "boolean": bool}.get(typ)
    if py and not isinstance(data, py) or (typ in ("integer", "number") and isinstance(data, bool)):
        raise LLMError(f"{path}: ожидался {typ}")
    if "enum" in schema and data not in schema["enum"]:
        raise LLMError(f"{path}: значение {data!r} не из {schema['enum']}")
    if typ == "object":
        for k in schema.get("required", []):
            if k not in data:
                raise LLMError(f"{path}: нет поля {k}")
        for k, sub in schema.get("properties", {}).items():
            if k in data:
                check(sub, data[k], f"{path}.{k}")
    if typ == "array" and "items" in schema:
        for i, x in enumerate(data):
            check(schema["items"], x, f"{path}[{i}]")
    return data


# ---------- Claude ----------
_client = None


def _claude():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.AsyncAnthropic(api_key=ANTHROPIC_KEY, max_retries=4, timeout=900)
    return _client


def claude_cost(model: str, usage) -> float:
    pin, pout = CLAUDE_PRICES.get(model, CLAUDE_PRICES["claude-opus-5-5"])
    inp = (getattr(usage, "input_tokens", 0) or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25 \
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1
    return round(inp * pin / 1e6 + (getattr(usage, "output_tokens", 0) or 0) * pout / 1e6, 4)


async def claude_json(prompt: str, schema: dict, task: str, model: str | None = None) -> tuple[dict, dict]:
    import anthropic
    model = model or (CLAUDE_FAST_MODEL if task == "translate" else CLAUDE_MODEL)
    kw = dict(model=model, max_tokens=64000, system=SYSTEM,
              messages=[{"role": "user", "content": prompt}],
              output_config={"effort": TASK_EFFORT.get(task, "medium"),
                             "format": {"type": "json_schema", "schema": schema}})
    if model in SERVER_FALLBACK_MODELS:
        # при отказе классификатора сервер сам повторит запрос на рекомендованной модели
        kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    try:
        async with _claude().beta.messages.stream(**kw) as stream:
            msg = await stream.get_final_message()
    except anthropic.AuthenticationError:
        raise LLMError("Claude: неверный ANTHROPIC_API_KEY")
    except anthropic.RateLimitError:
        raise LLMError("Claude: лимит запросов исчерпан, попробуйте позже")
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude {e.status_code}: {str(e.message)[:300]}")
    except anthropic.APIConnectionError:
        raise LLMError("Claude: нет связи с api.anthropic.com")
    cost = claude_cost(msg.model or model, msg.usage)
    meta = {"provider": "claude", "model": msg.model or model, "usd": cost,
            "tokens": (msg.usage.input_tokens or 0) + (msg.usage.output_tokens or 0)}
    if msg.stop_reason == "refusal":
        raise LLMError("Claude отказался выполнять запрос (фильтр безопасности)")
    if msg.stop_reason == "max_tokens":
        raise LLMError("Claude: ответ не поместился в лимит токенов — уменьшите длительность")
    text = "".join(b.text for b in msg.content if b.type == "text")
    return check(schema, parse_json(text)), meta


# ---------- Gemini ----------
async def post_retry(url: str, body: dict, timeout: int, headers: dict | None = None, tries: int = 5):
    """POST с повторами при перегрузке Google (429/5xx) и обрыве связи: ждём 5, 10, 20, 40 сек."""
    delay, slow = 5, 0
    r = None
    for attempt in range(tries):
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(url, json=body, headers=headers or {})
        except httpx.TransportError as e:                           # у таких ошибок часто нет текста
            slow += isinstance(e, httpx.ReadTimeout)
            if attempt == tries - 1 or slow > 1:
                raise LLMError(f"нет связи с Google ({type(e).__name__}), попробуйте ещё раз")
        else:
            if r.status_code not in RETRY_CODES or attempt == tries - 1:
                return r
        await asyncio.sleep(delay)
        delay *= 2
    return r


async def gemini_raw(parts: list, json_mode=True, timeout=300) -> tuple[str, dict]:
    if not GEMINI_KEY:
        raise LLMError("Не задан GEMINI_API_KEY")
    body = {"contents": [{"parts": parts}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    errors = []
    for i, model in enumerate([GEMINI_MODEL] + [m for m in GEMINI_FALLBACKS if m != GEMINI_MODEL]):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = await post_retry(url, body, timeout, headers={"x-goog-api-key": GEMINI_KEY},
                             tries=4 if i == 0 else 2)
        if r.status_code == 200:
            data = r.json()
            u = data.get("usageMetadata", {})
            tin, tout = u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
            meta = {"provider": "gemini", "model": model, "tokens": tin + tout,
                    "usd": round(tin * GEMINI_PRICE[0] / 1e6 + tout * GEMINI_PRICE[1] / 1e6, 4)}
            try:
                return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]), meta
            except (KeyError, IndexError):
                raise LLMError(f"Пустой ответ Gemini ({model}): {str(data)[:300]}")
        errors.append(f"{model}: {r.status_code}")
        if r.status_code not in RETRY_CODES and r.status_code != 404:
            raise LLMError(f"Gemini {model} {r.status_code}: {r.text[:300]}")
    raise LLMError("Все модели Gemini сейчас недоступны/перегружены (" + "; ".join(errors) +
                   "). Попробуйте через несколько минут.")


async def gemini_json(parts: list, schema: dict | None) -> tuple[dict, dict]:
    """Gemini в JSON-режиме; если ответ не прошёл проверку — один повтор с текстом ошибки."""
    text, meta = await gemini_raw(parts)
    try:
        data = parse_json(text)
        return (check(schema, unwrap(schema, data)) if schema else data), meta
    except (json.JSONDecodeError, LLMError) as e:
        fix = parts + [{"text": f"\n\nТвой прошлый ответ не прошёл проверку ({e}). "
                                "Верни исправленный JSON строго по описанной структуре."}]
        text, meta2 = await gemini_raw(fix)
        meta["usd"] += meta2["usd"]
        meta["tokens"] += meta2["tokens"]
        data = parse_json(text)
        return (check(schema, unwrap(schema, data)) if schema else data), meta


# ---------- общий вход ----------
async def ask_json(task: str, prompt: str, schema: dict, parts: list | None = None,
                   on_switch=None) -> tuple[dict, dict]:
    """Главный вызов. parts — для Gemini с видео/файлом; prompt — текст задания.
    Возвращает (данные, meta{provider, model, usd, tokens, switched?})."""
    order = providers_for(task)
    if not order:
        raise LLMError("Нет ключа ни для Claude (ANTHROPIC_API_KEY), ни для Gemini (GEMINI_API_KEY)")
    errors = []
    for i, prov in enumerate(order):
        try:
            if prov == "claude":
                data, meta = await claude_json(prompt, schema, task)
            else:
                data, meta = await gemini_json((parts or []) + [{"text": prompt}], schema)
            if i:
                meta["switched"] = f"{order[0]} не справился ({errors[0][:120]}), сделал {prov}"
            return data, meta
        except (LLMError, json.JSONDecodeError) as e:
            errors.append(f"{prov}: {e}")
            if on_switch and i + 1 < len(order):
                on_switch(f"{prov} не справился, пробую {order[i + 1]}")
    raise LLMError(" | ".join(errors))
