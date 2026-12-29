"""Сверка с историей: каждое утверждение диктора и карты ищется в энциклопедии и подтверждается дословной цитатой.

Модель не судит по памяти: ей дают найденные статьи, а цитату программа сама ищет в тексте статьи.
Цитаты нет в источнике — утверждение считается неподтверждённым. Поиск бесплатный (Википедия)."""
import asyncio
import json
import os
import re
from html.parser import HTMLParser
from urllib.parse import quote

import httpx

from .smart import INT, S, _obj, fp

WIKI = "https://en.wikipedia.org"
CONTACT = os.getenv("FACT_CONTACT", "").strip()     # Википедия просит контакт владельца программы: почта или адрес сайта
AGENT = "fact-check/1.0" + (f" ({CONTACT})" if CONTACT else "") + f" httpx/{httpx.__version__}"
PAUSE = 0.4
VERDICTS = ["confirmed", "imprecise", "wrong", "not_found"]
_L = {"type": "array", "items": S}
PLAN_SCHEMA = _obj({"claims": {"type": "array", "items": _obj({"n": INT, "claim": S, "articles": _L})}})
JUDGE_SCHEMA = _obj({
    "results": {"type": "array", "items": _obj({"id": INT, "verdict": {"type": "string", "enum": VERDICTS}, "source": INT, "quote": S, "note": S})},
    "fixes": {"type": "array", "items": _obj({"n": INT, "narration": S})}})

PLAN_PROMPT = """Ты — научный редактор исторического канала. Выпиши из сцен ВСЕ проверяемые утверждения: даты, имена, должности, числа,
места, порядок и причины событий, итоги битв, «первый», «крупнейший», «никогда», а также данные карт (MAP).
Разбивай сложные фразы: одно утверждение — одна строка. Поэтические образы без фактов пропускай, но если образ внушает неверную
мысль (преувеличение, спорная оценка как факт), выпиши его тоже. Пометку [verified quotation: ...] пропускай: эти слова уже сверены с книгой.
claim — утверждение по-английски, полное, с именами. articles — 1-3 точных названия статей английской Википедии, где это проверяется.
Верни JSON: {{"claims": [{{"n": 1, "claim": "...", "articles": ["..."]}}]}}

СЦЕНЫ:
{scenes}
"""

JUDGE_PROMPT = """Ты — научный редактор. Сверь утверждения ТОЛЬКО с выдержками ниже, не по памяти.
verdict: confirmed — выдержка прямо подтверждает; imprecise — в целом верно, но преувеличено, упрощено или спорно среди историков;
wrong — выдержка противоречит; not_found — в выдержках этого нет.
source — номер выдержки (0, если нет). quote — ДОСЛОВНЫЙ отрывок из неё, 5-30 слов подряд, без изменений (пусто для not_found).
note — по-русски, коротко: что не так или чем подтверждено.
fixes — для каждой сцены, где есть imprecise, wrong или not_found: новая реплика диктора целиком (EN, 15-30 слов, живой язык),
в которой остались только подтверждённые выдержками факты. Спорное подавай как версию. Новых фактов не из выдержек не добавляй.
Верни JSON: {{"results": [{{"id": 1, "verdict": "...", "source": 1, "quote": "...", "note": "..."}}], "fixes": [{{"n": 1, "narration": "..."}}]}}

РЕПЛИКИ:
{lines}

УТВЕРЖДЕНИЯ:
{claims}

ВЫДЕРЖКИ:
{passages}
"""


def scene_fp(sc: dict) -> str:
    return fp(sc.get("narration", ""), json.dumps(sc.get("map") or {}, sort_keys=True, ensure_ascii=False))


def scene_text(sc: dict) -> str:
    m = sc.get("map") or {}
    from .cite import masked
    t = f"[{sc['n']}] {masked(sc)}"
    if m and not (m["kind"] == "quote" and sc.get("cite")):
        keep = {k: m[k] for k in ("title", "realms", "neighbors", "route", "cities", "army", "count", "plan", "winner", "loser", "text", "author", "source", "lines") if m.get(k)}
        t += " MAP: " + json.dumps(keep, ensure_ascii=False)
    return t


def flat(t: str) -> str:
    t = t.lower().replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"[^\w]+", " ", t).strip()


def quoted(words: str, text: str) -> bool:
    q = flat(words)
    return len(q.split()) >= 4 and f" {q} " in f" {flat(text)} "


STOP = set("the a an of in on at to and or was were is are by for with from that this as it its his their had has into not but be been who which under after before".split())


def passages(claim: str, text: str, top: int = 2) -> list[str]:
    """Самые близкие к утверждению абзацы статьи. Числа и имена весят больше."""
    want = [w for w in set(flat(claim).split()) if w not in STOP]
    big = {w for w in flat(" ".join(re.findall(r"\b(?:[A-ZÖÜ]\w+|\d+)", claim))).split()}
    out = []
    for i, par in enumerate(p for p in text.split("\n") if len(p) > 60):
        have = set(flat(par).split())
        score = sum(2 if w in big else 1 for w in want if w in have) + (1.5 if i == 0 else 0)
        out.append((score / (1 + len(par) / 4000), par[:1400]))
    return [p for s, p in sorted(out, key=lambda x: -x[0])[:top] if s > 1]


class _Text(HTMLParser):
    """Абзацы и пункты списков статьи без таблиц, сносок и формул."""
    def __init__(self):
        super().__init__()
        self.out, self.buf, self.deep, self.skip = [], [], 0, []

    def handle_starttag(self, tag, attrs):
        if tag in ("table", "style", "sup", "math", "figure"):
            self.skip.append(tag)
        elif tag in ("p", "li", "dd"):
            self.flush()
            self.deep += 1

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()
        elif tag in ("p", "li", "dd"):
            self.flush()
            self.deep = max(0, self.deep - 1)

    def handle_data(self, data):
        if self.deep and not self.skip:
            self.buf.append(data)

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if t:
            self.out.append(t)


def plain(html: str) -> str:
    p = _Text()
    p.feed(html)
    p.flush()
    return "\n".join(p.out)


_cache: dict[str, dict | None] = {}


async def _get(client: httpx.AsyncClient, url: str, **q):
    """По правилам Википедии: один запрос за раз, с паузой, 429 — ждём сколько просят."""
    for k in range(4):
        await asyncio.sleep(PAUSE)
        try:
            r = await client.get(url, params=q or None)
        except httpx.TransportError as e:       # обрыв или молчание: одна статья не должна губить всю проверку
            if k == 3:
                raise RuntimeError(f"Википедия не отвечает ({type(e).__name__}), повторите проверку позже")
            await asyncio.sleep(5 * (k + 1))
            continue
        if r.status_code == 403:
            raise RuntimeError("Википедия не пускает программу без контакта. Впишите FACT_CONTACT (почта или адрес сайта) в настройки стека"
                               if not CONTACT else "Википедия отказала программе: " + r.text[:160])
        if r.status_code != 429:
            return r
        await asyncio.sleep(min(60, int(r.headers.get("retry-after") or 5) if (r.headers.get("retry-after") or "5").isdigit() else 5))
    raise RuntimeError("Википедия просит подождать, повторите проверку позже")


async def article(client: httpx.AsyncClient, name: str) -> dict | None:
    """Статья по названию, а если такой нет — первая из поиска."""
    title = name
    for again in (False, True):
        if again:
            r = await _get(client, f"{WIKI}/w/rest.php/v1/search/page", q=name, limit=1)
            hit = r.json().get("pages") if r.status_code == 200 else None
            if not hit:
                return None
            title = hit[0]["title"]
        r = await _get(client, f"{WIKI}/api/rest_v1/page/html/{quote(title.replace(' ', '_'), safe='')}")
        text = plain(r.text) if r.status_code == 200 else ""
        if len(text) > 300:
            return {"title": title, "url": f"{WIKI}/wiki/{quote(title.replace(' ', '_'))}", "text": text}
    return None


async def library(names: list[str]) -> dict:
    async with httpx.AsyncClient(headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"}, timeout=30, follow_redirects=True) as client:
        for n in dict.fromkeys(names):
            if n not in _cache:
                _cache[n] = await article(client, n)
    if len(_cache) > 400:
        for k in list(_cache)[:200]:
            if k not in names:
                del _cache[k]
    return {n: _cache[n] for n in names}


async def check(scenes: list, ask, say=lambda m: None) -> dict:
    """ask(task, prompt, schema) → данные. Возвращает {"claims": [...], "fixes": {n: реплика}}."""
    claims, fixes, nums = [], {}, {sc["n"] for sc in scenes}
    for k in range(0, len(scenes), 6):
        part = scenes[k:k + 6]
        say(f"Проверка истории: выписываю факты, сцены {part[0]['n']}–{part[-1]['n']}")
        d = await ask("facts_plan", PLAN_PROMPT.format(scenes="\n".join(map(scene_text, part))), PLAN_SCHEMA)
        claims += [{"n": c["n"], "claim": c["claim"].strip(), "articles": c["articles"][:3]} for c in d["claims"] if c["n"] in nums and c["claim"].strip()]
    say(f"Проверка истории: ищу источники для {len(claims)} утверждений")
    lib = await library([a for c in claims for a in c["articles"]])
    by = {n: [c for c in claims if c["n"] == n] for n in sorted(nums)}
    text = {sc["n"]: sc for sc in scenes}
    order = [n for n in by if by[n]]
    for k in range(0, len(order), 3):
        ns = order[k:k + 3]
        say(f"Проверка истории: сверяю сцены {ns[0]}–{ns[-1]}")
        part, refs = [c for n in ns for c in by[n]], []
        for c in part:
            for a in c.pop("articles"):
                art = lib.get(a)
                for t in passages(c["claim"], art["text"]) if art else []:
                    if not any(r["text"] == t for r in refs):
                        refs.append({"title": art["title"], "url": art["url"], "text": t})
        d = await ask("facts", JUDGE_PROMPT.format(
            lines="\n".join(scene_text(text[n]) for n in ns), claims="\n".join(f"{i}. (сцена {c['n']}) {c['claim']}" for i, c in enumerate(part, 1)),
            passages="\n\n".join(f"[{i}] {r['title']}: {r['text']}" for i, r in enumerate(refs, 1)) or "нет"), JUDGE_SCHEMA)
        res = {r["id"]: r for r in d["results"]}
        for i, c in enumerate(part, 1):
            r = res.get(i) or {"verdict": "not_found", "source": 0, "quote": "", "note": "модель пропустила утверждение"}
            src = refs[r["source"] - 1] if 0 < r["source"] <= len(refs) else None
            if src and not quoted(r["quote"], src["text"]):
                src = next((x for x in refs if quoted(r["quote"], x["text"])), None)
            c.update(verdict=r["verdict"], note=r["note"], quote=r["quote"] if src else "", title=src["title"] if src else "", url=src["url"] if src else "")
            if r["verdict"] != "not_found" and not src:   # нет настоящей цитаты — нет и вывода
                c.update(verdict="not_found", note="цитата не нашлась в источнике. " + r["note"])
        bad = {c["n"] for c in part if c["verdict"] != "confirmed"}
        fixes.update({str(f["n"]): f["narration"].strip() for f in d["fixes"] if f["n"] in bad and f["narration"].strip() and not text[f["n"]].get("cite")})
    for c in claims:
        c["id"] = fp(c["n"], c["claim"])
    return {"claims": claims, "fixes": fixes}


def problems(script: dict | None, facts: dict | None) -> list[dict]:
    """Что мешает публикации: непроверенные сцены и неподтверждённые факты, которые человек не принял."""
    from .cite import problem
    f, out = facts or {}, []
    for sc in (script or {}).get("scenes", []):
        hand = sc.get("checked") == scene_fp(sc) and sc.get("sources")
        if (sc.get("cite") or not hand) and (why := problem(sc)):
            out.append({"n": sc["n"], "why": why, "cite": True})
        if sc.get("checked") == scene_fp(sc) and sc.get("sources"):   # сверено вручную, источники записаны в сцене
            continue
        if (f.get("seen") or {}).get(str(sc["n"])) != scene_fp(sc):
            out.append({"n": sc["n"], "why": "не проверена"})
            continue
        for c in f.get("claims") or []:
            if c["n"] == sc["n"] and c["verdict"] != "confirmed" and not c.get("accepted"):
                out.append({"n": sc["n"], "why": c["verdict"], "id": c["id"]})
    return out


def sources_text(script: dict, facts: dict | None) -> str:
    """Список источников для описания ролика."""
    from .cite import sign, verified
    rows, said = {}, {}
    for sc in script["scenes"]:
        if verified(sc.get("cite")):
            said.setdefault(sign(sc["cite"]), sc["cite"]["url"])
        own = sc.get("sources") if sc.get("checked") == scene_fp(sc) else None
        for s in own or [c for c in (facts or {}).get("claims") or [] if c["n"] == sc["n"] and c.get("url")]:
            rows.setdefault(s.get("url") or s.get("title"), s.get("title") or s.get("url"))
    head = "QUOTED FROM\n" + "\n".join(f"- {t}" + (f": {u}" if u else "") for t, u in said.items()) + "\n\n" if said else ""
    return head + "SOURCES\n" + "\n".join(f"- {t}" + (f": {u}" if u != t else "") for u, t in rows.items()) + "\n"
